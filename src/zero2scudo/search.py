import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time
from typing import Literal

from google import genai
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .config import Config
from .rank import canonical_url

log = logging.getLogger(__name__)

URLS_PER_REQUEST = 20
TIMEOUT_SECONDS = 900
# Gemini fails the request if one answer uses too many searches; the second value is for a retry.
SEARCH_BUDGETS = (40, 15)

RUBRIC = """\
Score 0-100 for alignment with the resume: skills and experience match, seniority fit, and
graduation/start-date fit. Be discerning; reserve 90+ for exceptional matches.
matching_skills: up to 5 skills that appear in both the resume and the posting.
start_fit: at most 12 words on how the posting's graduation or start-date requirements fit the resume."""


class Assessment(BaseModel):
    # Validation errors reach public CI logs, so keep model output out of them.
    model_config = ConfigDict(hide_input_in_errors=True)

    score: int = Field(ge=0, le=100)
    matching_skills: list[str]
    start_fit: str


class Candidate(Assessment):
    company: str
    role: str
    url: str = Field(description="Posting link, copied exactly from the search results")


class Candidates(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    jobs: list[Candidate]


class Verdict(Assessment):
    id: int
    state: Literal["open", "closed", "mismatch", "unreadable"]
    posted_on: date | None


class Verdicts(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    verdicts: list[Verdict]


class Job(Candidate):
    verified: bool = False
    posted_at: datetime | None = None


def _log_usage(tool: str, usage) -> None:
    if not usage:
        return
    searches = sum(
        t.count or 0 for t in usage.grounding_tool_count or [] if t.type == "google_search"
    )
    log.info(
        "%s usage: %s input tokens, %s output tokens, %s billed searches",
        tool,
        f"{(usage.total_input_tokens or 0) + (usage.total_tool_use_tokens or 0):,}",
        f"{(usage.total_output_tokens or 0) + (usage.total_thought_tokens or 0):,}",
        searches,
    )


def _ask(client: genai.Client, config: Config, tool: str, schema: type[BaseModel], text: str):
    for _ in range(2):
        log.info("Asking %s with %s, which can take several minutes", config.model, tool)
        interaction = client.interactions.create(
            model=config.model,
            input=text,
            tools=[{"type": tool}],
            response_format={
                "type": "text",
                "mime_type": "application/json",
                "schema": schema.model_json_schema(),
            },
            generation_config={"thinking_level": config.thinking_level},
            store=False,
            timeout=TIMEOUT_SECONDS,
        )
        _log_usage(tool, interaction.usage)
        problem = f"status {interaction.status!r}"
        if interaction.status == "completed":
            try:
                return interaction, schema.model_validate_json(interaction.output_text or "")
            except ValidationError as error:
                problem = f"invalid answer, {error.errors(include_input=False)[0]['type']}"
        log.info("Unusable answer: %s", problem)
    raise RuntimeError(f"Gemini {tool} request failed twice: {problem}")


def _search_prompt(config: Config, resume: str, now: datetime, budget: int) -> str:
    return f"""{config.prompt.strip()}

It is {now:%A, %Y-%m-%d %H:%M %Z}. Prefer roles posted within the last {config.filter.window_hours} hours and leave out any you know are older.
Job boards often hide posting dates, so include open roles whose date you cannot find.
Vary your searches by role, level, location and board. Do not search for date phrases.
Use at most {budget} searches in total, then answer with what you have found.
Aim for {config.filter.max_results * 2} distinct, real, currently open roles, best matches first.
url: copy the posting's link exactly as the search results gave it, even if it is a redirect link. Never
rebuild one from memory; leave the role out if you have no link. Prefer the company's own site or
applicant tracking system over an aggregator.

{RUBRIC}

<resume>
{resume}
</resume>"""


def search(
    client: genai.Client, config: Config, resume: str, now: datetime
) -> tuple[list[Job], list[str]]:
    for budget in SEARCH_BUDGETS:
        try:
            interaction, found = _ask(
                client, config, "google_search", Candidates, _search_prompt(config, resume, now, budget)
            )
            break
        except Exception as error:
            if "too_many_tool_calls" not in str(error) or budget == SEARCH_BUDGETS[-1]:
                raise
            log.info("Too many searches, retrying with a smaller budget")

    for step in interaction.steps or []:
        if step.type == "google_search_call":
            for query in step.arguments.queries or []:
                log.info("Searched: %s", query)
    for job in found.jobs:
        log.info("Found: %s at %s (%s) %s", job.role, job.company, job.score, job.url)

    suggestions = [
        result.search_suggestions
        for step in interaction.steps or []
        if step.type == "google_search_result"
        for result in step.result
        if result.search_suggestions
    ]
    return [Job(**c.model_dump()) for c in found.jobs], list(dict.fromkeys(suggestions))


def verify(
    client: genai.Client, config: Config, resume: str, now: datetime, jobs: list[Job]
) -> list[Job]:
    broken: list[Job] = []

    def check(batch: list[Job], retry: bool = True) -> list[Job]:
        try:
            return _verify_batch(client, config, resume, now, batch)
        except Exception as error:
            # One miscopied link makes Gemini reject the whole batch with a 400.
            if getattr(error, "status_code", None) != 400:
                raise
        if len(batch) > 1:
            middle = len(batch) // 2
            with ThreadPoolExecutor(2) as pool:
                left, right = pool.map(check, (batch[:middle], batch[middle:]))
            return left + right
        if retry:
            return check(batch, retry=False)
        log.info("Dropped, broken link: %s at %s", batch[0].role, batch[0].company)
        broken.extend(batch)
        return []

    checked = [
        job
        for start in range(0, len(jobs), URLS_PER_REQUEST)
        for job in check(jobs[start : start + URLS_PER_REQUEST])
    ]
    if jobs and len(broken) == len(jobs):
        raise RuntimeError("Gemini rejected every posting link")
    return checked


def _verify_batch(
    client: genai.Client, config: Config, resume: str, now: datetime, jobs: list[Job]
) -> list[Job]:
    listing = "\n".join(f"{i}. {j.role} at {j.company}: {j.url}" for i, j in enumerate(jobs))
    interaction, checked = _ask(
        client,
        config,
        "url_context",
        Verdicts,
        f"""Open every URL below and assess each posting from its page content alone.
It is {now:%A, %Y-%m-%d %H:%M %Z}. Return one verdict per id.

state: "open" if the page is this role and it accepts applications; "closed" if the page says the role
is filled, expired or not found; "mismatch" if it is a different role or company; "unreadable" if you
could not see the posting, for example because of a login wall.
posted_on: the date the page says the role was posted, or null if it does not say. Never guess.

{RUBRIC}

<postings>
{listing}
</postings>

<resume>
{resume}
</resume>""",
    )
    opened = {
        canonical_url(result.url)
        for step in interaction.steps or []
        if step.type == "url_context_result"
        for result in step.result
        if result.status == "success" and result.url
    }
    verdicts = {v.id: v for v in checked.verdicts}

    kept = []
    for i, job in enumerate(jobs):
        verdict = verdicts.get(i)
        # Trust a verdict only when the tool, not just the model, reports the page was opened.
        if not verdict or verdict.state == "unreadable" or canonical_url(job.url) not in opened:
            log.info("Unverified: %s at %s", job.role, job.company)
            kept.append(job)
        elif verdict.state == "open":
            log.info(
                "Verified: %s at %s (%s, was %s)", job.role, job.company, verdict.score, job.score
            )
            update = verdict.model_dump(exclude={"id", "state", "posted_on"}) | {"verified": True}
            if verdict.posted_on and not job.posted_at:
                update["posted_at"] = datetime.combine(verdict.posted_on, time(), config.timezone)
            kept.append(job.model_copy(update=update))
        else:
            log.info("Dropped, %s: %s at %s", verdict.state, job.role, job.company)
    return kept

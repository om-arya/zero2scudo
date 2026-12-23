from dataclasses import dataclass
from datetime import datetime

from jinja2 import Environment, PackageLoader

from .config import Filter
from .search import Job

MAX_SUGGESTIONS = 5


@dataclass(frozen=True)
class Tier:
    name: str
    floor: int
    base: str
    sheen: str
    rim: str
    ink: str


TIERS = (
    Tier("gold", 90, "#E2B33C", "#F9E39A", "#B98A1B", "#4A3405"),
    Tier("silver", 80, "#C3C8CE", "#F3F5F7", "#959CA5", "#2E343B"),
    Tier("bronze", 70, "#CF9162", "#F0C8A4", "#9C6237", "#3B1E0A"),
    Tier("neutral", 0, "#EFEAE0", "#F7F4ED", "#DCD5C7", "#655E52"),
)


@dataclass(frozen=True)
class Dispatch:
    subject: str
    html: str
    text: str


def tier(score: int) -> Tier:
    return next(t for t in TIERS if score >= t.floor)


env = Environment(
    loader=PackageLoader("zero2scudo"),
    autoescape=lambda name: name.endswith(".html"),
    trim_blocks=True,
    lstrip_blocks=True,
)
env.globals["tier"] = tier


def _day(value: datetime, now: datetime) -> str:
    year = "" if value.year == now.year else f", {value.year}"
    return f"{value:%b} {value.day}{year}"


env.filters["day"] = _day


def render(
    jobs: list[Job],
    suggestions: list[str],
    rules: Filter,
    now: datetime,
    others: list[Job] | None = None,
) -> Dispatch:
    others = others or []
    if jobs:
        count = f"{len(jobs)} role{'s' * (len(jobs) != 1)}"
        subject = f"zero2scudo: {count} today, top match: {jobs[0].company} ({jobs[0].score}) ☕️"
    elif others:
        subject = f"zero2scudo: no new roles today, {len(others)} older or undated"
    else:
        subject = "zero2scudo: no roles cleared the bar today"
    sections = [(None, jobs)]
    if rules.verbose_mode:
        sections = [(f"Within {rules.window_hours} hours", jobs), ("Older & undated", others)]
    context = {
        "jobs": jobs,
        "others": others,
        "sections": sections,
        "suggestions": suggestions[:MAX_SUGGESTIONS],
        "rules": rules,
        "now": now,
        "date": f"{now:%A}, {now:%B} {now.day}",
    }
    return Dispatch(
        subject=" ".join(subject.split()),
        html=env.get_template("dispatch.html").render(context),
        text=env.get_template("dispatch.txt").render(context),
    )

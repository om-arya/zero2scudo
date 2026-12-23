import smtplib
from datetime import date, datetime, timedelta
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import pytest

from zero2scudo import __main__ as cli
from zero2scudo import deliver as delivery
from zero2scudo import feeds
from zero2scudo.config import Email, Filter, load_config
from zero2scudo.rank import canonical_url, dedupe, drop_old, select
from zero2scudo.render import render, tier
from zero2scudo.search import (
    Candidates,
    Job,
    Verdict,
    Verdicts,
    search,
    verify,
)

NOW = datetime(2026, 12, 23, 8, 47, tzinfo=ZoneInfo("America/New_York"))


def job(**overrides) -> Job:
    fields = {
        "company": "Acme",
        "role": "Software Engineer",
        "url": "https://jobs.ashbyhq.com/acme/1",
        "score": 80,
        "matching_skills": ["Python"],
        "start_fit": "2027 grads welcome",
        "posted_at": NOW - timedelta(hours=2),
    }
    return Job(**fields | overrides)


class FakeClient:
    def __init__(self, output, steps=(), status="completed"):
        self.interactions = self
        self.reply = NS(
            status=status, output_text=output.model_dump_json(), steps=list(steps), usage=None
        )
        self.requests = []

    def create(self, **request):
        self.requests.append(request)
        return self.reply


def verdict(id, state="open", **overrides) -> Verdict:
    fields = {"score": 91, "matching_skills": ["Go"], "start_fit": "Fits", "posted_on": None}
    return Verdict(id=id, state=state, **fields | overrides)


def opened(*urls, status="success"):
    return NS(type="url_context_result", result=[NS(url=u, status=status) for u in urls])


def test_canonical_url_ignores_tracking_but_keeps_job_ids():
    assert canonical_url("https://www.x.com/jobs/?gh_jid=7&utm_source=a&gh_src=b") == (
        canonical_url("http://x.com/jobs?gh_jid=7")
    )
    assert canonical_url("https://x.com/jobs?gh_jid=7") != canonical_url("https://x.com/jobs?gh_jid=8")


def test_dedupe_prefers_direct_links_and_drops_non_http():
    direct = job(score=70)
    jobs = [
        job(url="https://www.linkedin.com/jobs/view/1", score=95, role="Software  engineer"),
        direct,
        job(url="https://jobs.ashbyhq.com/acme/1?utm_source=x", role="SWE", score=60),
        job(company="Evil", url="javascript:alert(1)"),
    ]
    assert dedupe(jobs) == [direct]


OLD = NOW - timedelta(hours=24, minutes=1)


def test_select_keeps_only_confirmed_recent_jobs():
    jobs = [
        job(company="low", score=49),
        job(company="old", posted_at=OLD, score=99),
        job(company="undated", posted_at=None, score=99),
        job(company="unverified"),
        job(company="verified", verified=True, posted_at=NOW - timedelta(hours=24)),
    ]
    picked, others = select(jobs, Filter(), NOW)
    assert [j.company for j in picked] == ["verified", "unverified"]
    assert others == []
    assert len(select(jobs, Filter(max_results=1), NOW)[0]) == 1


def test_verbose_mode_keeps_everything_in_two_groups():
    jobs = [
        job(company="low", score=10),
        job(company="old", posted_at=OLD),
        job(company="undated", posted_at=None, score=90),
        job(company="new"),
    ]
    rules = Filter(verbose_mode=True, max_results=1)
    assert drop_old(jobs, rules, NOW) == jobs
    recent, others = select(jobs, rules, NOW)
    assert [j.company for j in recent] == ["new", "low"]
    assert [j.company for j in others] == ["undated", "old"]


def test_drop_old_keeps_undated_jobs_for_checking():
    jobs = [job(posted_at=OLD), job(posted_at=None), job()]
    assert drop_old(jobs, Filter(), NOW) == jobs[1:]


def test_verify_uses_page_dates_only_when_opened_and_not_already_known():
    names = ["page", "feed", "blocked"]
    jobs = [job(company=n, url=f"https://x.com/{n}", posted_at=None) for n in names]
    jobs[1] = jobs[1].model_copy(update={"posted_at": OLD})
    verdicts = [verdict(i, posted_on=date(2026, 12, 23)) for i in range(3)]
    client = FakeClient(Verdicts(verdicts=verdicts), [opened("https://x.com/page", "https://x.com/feed")])
    kept = verify(client, load_config(), "r", NOW, jobs)
    assert [j.posted_at for j in kept] == [NOW.replace(hour=0, minute=0), OLD, None]


def test_search_sends_resume_and_collects_suggestions():
    step = NS(type="google_search_result", result=[NS(search_suggestions="<b>s</b>")])
    client = FakeClient(Candidates(jobs=[]), [step, step])
    assert search(client, load_config(), "MY RESUME", NOW) == ([], ["<b>s</b>"])
    request = client.requests[0]
    assert "MY RESUME" in request["input"] and request["store"] is False


def test_details_are_logged_only_at_info(caplog):
    call = NS(type="google_search_call", arguments=NS(queries=["new grad nyc"]))
    client = FakeClient(Candidates(jobs=[job()]), [call])
    client.reply.usage = NS(
        grounding_tool_count=[NS(type="google_search", count=12)],
        total_input_tokens=1000,
        total_tool_use_tokens=500,
        total_output_tokens=200,
        total_thought_tokens=100,
    )
    search(client, load_config(), "MY RESUME", NOW)
    assert caplog.text == ""
    with caplog.at_level("INFO", "zero2scudo"):
        search(client, load_config(), "MY RESUME", NOW)
    assert "Searched: new grad nyc" in caplog.text
    assert "1,500 input tokens, 300 output tokens, 12 billed searches" in caplog.text
    assert "MY RESUME" not in caplog.text


def test_verify_trusts_only_pages_the_tool_opened():
    names = ["open", "closed", "mismatch", "login", "blocked", "missing"]
    jobs = [job(company=n, url=f"https://x.com/{n}") for n in names]
    verdicts = [
        verdict(0),
        verdict(1, "closed"),
        verdict(2, "mismatch"),
        verdict(3, "unreadable"),
        verdict(4, "closed"),
    ]
    steps = [
        opened(*(f"https://x.com/{n}" for n in names[:4])),
        opened("https://x.com/blocked", status="error"),
    ]
    kept = verify(FakeClient(Verdicts(verdicts=verdicts), steps), load_config(), "r", NOW, jobs)
    assert [(j.company, j.verified, j.score) for j in kept] == [
        ("open", True, 91),
        ("login", False, 80),
        ("blocked", False, 80),
        ("missing", False, 80),
    ]


def test_verify_batches_requests():
    client = FakeClient(Verdicts(verdicts=[]))
    assert verify(client, load_config(), "r", NOW, []) == []
    assert client.requests == []
    assert len(verify(client, load_config(), "r", NOW, [job()] * 21)) == 21
    assert len(client.requests) == 2


class BadRequest(Exception):
    status_code = 400


class RejectingClient(FakeClient):
    def __init__(self, bad, failures=99):
        super().__init__(Verdicts(verdicts=[]))
        self.bad, self.failures = bad, failures

    def create(self, **request):
        if self.bad in request["input"] and self.failures > 0:
            self.failures -= 1
            raise BadRequest
        return super().create(**request)


def test_verify_drops_only_the_broken_link():
    jobs = [job(company=str(n), url=f"https://x.com/job{n}") for n in range(5)]
    kept = verify(RejectingClient("job3"), load_config(), "r", NOW, jobs)
    assert [j.company for j in kept] == ["0", "1", "2", "4"]


def test_verify_retries_a_single_rejected_link():
    client = RejectingClient("https://x.com", failures=1)
    assert len(verify(client, load_config(), "r", NOW, [job(url="https://x.com/1")])) == 1


def test_verify_fails_when_every_link_is_rejected():
    with pytest.raises(RuntimeError, match="every posting link"):
        verify(RejectingClient("https://"), load_config(), "r", NOW, [job(), job()])


def test_incomplete_interaction_raises():
    with pytest.raises(RuntimeError, match="incomplete"):
        search(FakeClient(Candidates(jobs=[]), status="incomplete"), load_config(), "r", NOW)


@pytest.mark.parametrize(
    ("score", "name"),
    [(100, "gold"), (90, "gold"), (89, "silver"), (80, "silver"), (79, "bronze"), (70, "bronze"), (69, "neutral")],
)
def test_tiers(score, name):
    assert tier(score).name == name


def test_render_escapes_jobs_but_keeps_suggestions():
    out = render([job(company="<script>x")], ["<i>chip</i>"], Filter(), NOW)
    assert "&lt;script&gt;x" in out.html and "<script>" not in out.html
    assert "<i>chip</i>" in out.html
    assert "Posting unverified" in out.html and "Posting unverified" in out.text


def test_subject_names_the_top_match():
    assert render([job()], [], Filter(), NOW).subject == "zero2scudo: 1 role today, top match: Acme (80) ☕️"
    assert render([job()] * 2, [], Filter(), NOW).subject.startswith("zero2scudo: 2 roles today, ")


def test_render_verbose_sections():
    rules = Filter(verbose_mode=True, window_hours=48)
    out = render([job()], [], rules, NOW, [job(company="Later", posted_at=None)])
    for body in (out.html, out.text):
        first, second = body.index("Within 48 hours"), body.index("Later")
        assert first < body.rindex("Older &") < second
    assert "Date unverified" in out.text

    out = render([], [], rules, NOW, [job(posted_at=OLD), job(posted_at=NOW.replace(year=2025))])
    assert "Posted Dec 22 |" in out.text and "Posted Dec 23, 2025" in out.text
    assert out.subject == "zero2scudo: no new roles today, 2 older or undated"
    assert "None found today." in out.html and "None found today." in out.text
    assert "Within" not in render([job()], [], Filter(), NOW).html


def test_render_empty():
    out = render([], [], Filter(), NOW)
    assert out.subject == "zero2scudo: no roles cleared the bar today"
    assert "Nothing cleared the bar today" in out.html


def test_deliver_sends_text_and_html(monkeypatch):
    sent = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            assert (host, port) == ("smtp.gmail.com", 465)

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def login(self, user, password):
            assert (user, password) == ("me@x.com", "pw")

        send_message = sent.append

    monkeypatch.setattr(delivery.smtplib, "SMTP_SSL", FakeSMTP)
    for name, value in {"EMAIL_TO": "you@x.com", "SMTP_USER": "me@x.com", "SMTP_PASSWORD": "pw"}.items():
        monkeypatch.setenv(name, value)
    delivery.deliver(render([job()], [], Filter(), NOW), Email())
    assert sent[0]["To"] == "you@x.com"
    assert [p.get_content_type() for p in sent[0].iter_parts()] == ["text/plain", "text/html"]


@pytest.mark.parametrize(
    "error", [smtplib.SMTPServerDisconnected(), smtplib.SMTPAuthenticationError(535, b"no")]
)
def test_bad_login_stops_before_the_search(monkeypatch, error):
    class RejectingSMTP:
        def __init__(self, *_, **__):
            pass

        def login(self, *_):
            raise error

        def close(self):
            pass

    monkeypatch.setattr(delivery.smtplib, "SMTP_SSL", RejectingSMTP)
    monkeypatch.setattr(cli, "search", lambda *_: pytest.fail("paid search ran"))
    monkeypatch.setattr(cli.sys, "argv", ["zero2scudo"])
    for name in ("GEMINI_API_KEY", "EMAIL_TO", "SMTP_USER", "SMTP_PASSWORD", "RESUME"):
        monkeypatch.setenv(name, "x")
    with pytest.raises(SystemExit, match="16-letter app password"):
        cli.main()


def test_add_dates_matches_titles_in_public_feeds(monkeypatch):
    boards = {
        "https://api.ashbyhq.com/posting-api/job-board/acmelabs": [
            {"title": "Software Engineer (New Grad) ", "publishedAt": "2026-12-23T03:00:00.000+00:00"},
            {"title": "Software Engineer, New Grad", "publishedAt": "2026-11-01T12:00:00.000+00:00"},
        ],
        "https://boards-api.greenhouse.io/v1/boards/acme-labs/jobs": [
            {"title": "Data Engineer", "first_published": None}
        ],
        "https://api.lever.co/v0/postings/beta?mode=json": [
            {"text": "SWE", "createdAt": 1786469891368}
        ],
    }
    monkeypatch.setattr(feeds, "_fetch", lambda url: boards.get(url, []))
    jobs = [
        job(company="Acme Labs", role="Software Engineer, New Grad"),
        job(company="Acme Labs", role="Data Engineer", posted_at=None),
        job(company="Beta", role="SWE"),
        job(company="Unknown", posted_at=None),
    ]
    dated = [j.posted_at for j in feeds.add_dates(jobs, NOW.tzinfo)]
    assert dated[0] == datetime(2026, 12, 22, 22, tzinfo=NOW.tzinfo)
    assert dated[2].date() == date(2026, 8, 11)
    assert dated[1] is None and dated[3] is None


def test_unreachable_feed_is_ignored(monkeypatch):
    def refuse(*_, **__):
        raise OSError

    monkeypatch.setattr(feeds, "urlopen", refuse)
    assert feeds.add_dates([job(posted_at=None)], NOW.tzinfo)[0].posted_at is None


def test_search_retries_with_a_smaller_budget():
    class Overrun(FakeClient):
        def create(self, **request):
            reply = super().create(**request)
            if len(self.requests) <= self.overruns:
                raise RuntimeError("{'code': 'too_many_tool_calls'}")
            return reply

    client = Overrun(Candidates(jobs=[job()]))
    client.overruns = 1
    assert len(search(client, load_config(), "r", NOW)[0]) == 1
    assert "at most 40 searches" in client.requests[0]["input"]
    assert "at most 15 searches" in client.requests[1]["input"]

    client = Overrun(Candidates(jobs=[]))
    client.overruns = 2
    with pytest.raises(RuntimeError, match="too_many"):
        search(client, load_config(), "r", NOW)


def test_malformed_answer_is_retried_once():
    client = FakeClient(Candidates(jobs=[job()]))
    good = client.reply.output_text
    replies = iter(['{"jobs": [', good])
    original = client.create

    def create(**request):
        client.reply.output_text = next(replies)
        return original(**request)

    client.create = create
    assert len(search(client, load_config(), "r", NOW)[0]) == 1
    assert len(client.requests) == 2

    client = FakeClient(Candidates(jobs=[]))
    client.reply.output_text = "SECRET"
    with pytest.raises(RuntimeError, match="failed twice: invalid answer") as failure:
        search(client, load_config(), "r", NOW)
    assert "SECRET" not in str(failure.value)

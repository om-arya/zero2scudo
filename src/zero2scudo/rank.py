from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta
from typing import TYPE_CHECKING
from urllib.parse import parse_qsl, urlencode, urlsplit

if TYPE_CHECKING:
    from .config import Filter
    from .search import Job

log = logging.getLogger(__name__)

AGGREGATORS = ("linkedin.com", "indeed.com", "glassdoor.com", "ziprecruiter.com", "builtin")
TRACKING = re.compile(r"utm_.*|gh_src|lever-source.*|ref|refid|src|source|trk|trackingid", re.IGNORECASE)


def canonical_url(url: str) -> str:
    parts = urlsplit(url.strip())
    query = urlencode(sorted(q for q in parse_qsl(parts.query) if not TRACKING.fullmatch(q[0])))
    host = (parts.hostname or "").removeprefix("www.")
    return f"{host}{parts.path.rstrip('/')}" + (f"?{query}" if query else "")


def _title_key(job: Job) -> str:
    return "|".join(re.sub(r"[\W_]+", "", s.casefold()) for s in (job.company, job.role))


def _is_aggregator(job: Job) -> bool:
    return any(name in (urlsplit(job.url).hostname or "") for name in AGGREGATORS)


def dedupe(jobs: list[Job]) -> list[Job]:
    seen: set[str] = set()
    unique = []
    for job in sorted(jobs, key=lambda j: (_is_aggregator(j), -j.score)):
        keys = {canonical_url(job.url), _title_key(job)}
        if urlsplit(job.url).scheme not in ("http", "https"):
            log.info("Dropped, invalid link: %s at %s", job.role, job.company)
        elif keys & seen:
            log.info("Dropped, duplicate: %s at %s %s", job.role, job.company, job.url)
        else:
            unique.append(job)
            seen |= keys
    return unique


def is_recent(job: Job, rules: Filter, now: datetime) -> bool:
    return bool(job.posted_at) and job.posted_at >= now - timedelta(hours=rules.window_hours)


def drop_old(jobs: list[Job], rules: Filter, now: datetime) -> list[Job]:
    kept = []
    for job in jobs:
        if rules.verbose_mode or not job.posted_at or is_recent(job, rules, now):
            kept.append(job)
        else:
            log.info("Dropped, posted %s: %s at %s", job.posted_at, job.role, job.company)
    return kept


def select(jobs: list[Job], rules: Filter, now: datetime) -> tuple[list[Job], list[Job]]:
    ranked = sorted(jobs, key=lambda j: (-j.score, not j.verified))
    recent = [j for j in ranked if is_recent(j, rules, now)]
    others = [j for j in ranked if not is_recent(j, rules, now)]
    if rules.verbose_mode:
        return recent, others

    for job in others:
        log.info("Dropped, older or undated: %s at %s", job.role, job.company)
    kept = [j for j in recent if j.score >= rules.min_score][: rules.max_results]
    for job in recent:
        if job not in kept:
            log.info("Dropped, low score or over max_results: %s at %s (%s)", job.role, job.company, job.score)
    return kept, []

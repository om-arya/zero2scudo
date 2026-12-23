import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from .search import Job

log = logging.getLogger(__name__)

# url, title field, date field
FEEDS = (
    ("https://api.ashbyhq.com/posting-api/job-board/{}", "title", "publishedAt"),
    ("https://boards-api.greenhouse.io/v1/boards/{}/jobs", "title", "first_published"),
    ("https://api.lever.co/v0/postings/{}?mode=json", "text", "createdAt"),
)
TIMEOUT_SECONDS = 20


def _key(text: str, separator: str = "") -> str:
    return re.sub(r"[\W_]+", separator, text.casefold()).strip(separator or None)


def _fetch(url: str) -> list[dict]:
    try:
        with urlopen(Request(url, headers={"User-Agent": "zero2scudo"}), timeout=TIMEOUT_SECONDS) as r:
            data = json.load(r)
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else data.get("jobs", [])


def _parse(value: str | int, timezone: ZoneInfo) -> datetime:
    if isinstance(value, int):
        return datetime.fromtimestamp(value / 1000, timezone)
    return datetime.fromisoformat(value).astimezone(timezone)


def _board_dates(company: str, timezone: ZoneInfo) -> dict[str, datetime]:
    dates: dict[str, datetime] = {}
    # Search links hide the job board, so guess its name from the company's.
    for board in sorted({_key(company), _key(company, "-")} - {""}):
        for url, title, posted in FEEDS:
            for posting in _fetch(url.format(board)):
                if posting.get(title) and posting.get(posted):
                    key, moment = _key(posting[title]), _parse(posting[posted], timezone)
                    dates[key] = max(moment, dates.get(key, moment))
    return dates


def add_dates(jobs: list[Job], timezone: ZoneInfo) -> list[Job]:
    companies = list({job.company for job in jobs})
    with ThreadPoolExecutor(8) as pool:
        boards = dict(zip(companies, pool.map(lambda c: _board_dates(c, timezone), companies)))
    dated = []
    for job in jobs:
        posted_at = boards[job.company].get(_key(job.role))
        log.info("Posted %s: %s at %s", posted_at or "unknown", job.role, job.company)
        dated.append(job.model_copy(update={"posted_at": posted_at}))
    return dated

import argparse
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from google import genai

from .config import load_config
from .deliver import REQUIRED_ENV, connect, deliver
from .feeds import add_dates
from .rank import dedupe, drop_old, select
from .render import render
from .search import search, verify


def load_resume() -> str:
    path = Path("resume.md")
    resume = os.environ.get("RESUME") or (path.read_text(encoding="utf-8") if path.exists() else "")
    if not resume.strip():
        sys.exit("No resume found: create resume.md or set RESUME.")
    return resume


def main() -> None:
    parser = argparse.ArgumentParser(prog="zero2scudo")
    parser.add_argument(
        "--dry-run", action="store_true", help="log details and write preview.html instead of sending"
    )
    args = parser.parse_args()

    if args.dry_run:
        logging.basicConfig(format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
        logging.getLogger("zero2scudo").setLevel(logging.INFO)

    load_dotenv(".env")
    required = ("GEMINI_API_KEY",) if args.dry_run else ("GEMINI_API_KEY", *REQUIRED_ENV)
    if missing := [name for name in required if not os.environ.get(name)]:
        sys.exit(f"Missing environment variables: {', '.join(missing)}")

    config = load_config()
    resume = load_resume()
    now = datetime.now(config.timezone)
    if not args.dry_run:
        # Catch a bad login before paying for the search.
        connect(config.email).quit()
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

    found, suggestions = search(client, config, resume, now)
    unique = dedupe(found)
    dated = add_dates(unique, config.timezone)
    # Drop known-old roles first, so Gemini is not paid to check them.
    checked = verify(client, config, resume, now, drop_old(dated, config.filter, now))
    jobs, others = select(checked, config.filter, now)
    # CI logs can be public: print counts here and send details to log.info, shown only in dry runs.
    print(
        f"{len(found)} found, {len(unique)} unique, {len(checked)} checked and open, "
        f"{len(jobs)} selected, {len(others)} older or undated"
    )

    dispatch = render(jobs, suggestions, config.filter, now, others)
    if args.dry_run:
        Path("preview.html").write_text(dispatch.html, encoding="utf-8")
        print("Wrote preview.html")
    else:
        deliver(dispatch, config.email)
        print("Dispatch sent")


if __name__ == "__main__":
    main()

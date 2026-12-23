# AGENTS.md

Pipeline, wired in `src/zero2scudo/__main__.py`: `search` → `dedupe` → `add_dates` → `drop_old` → `verify` → `select` → `render` → `deliver`.

## Configure

| What | Where |
| --- | --- |
| Prompt, model, time zone, filters, SMTP server | `config.toml` |
| Schedule | `.github/workflows/dispatch.yml` |
| Secrets and recipient | `.env` locally, Actions secrets in CI |
| Resume | `resume.md` locally, `RESUME` secret in CI |
| Scoring rubric | `RUBRIC` in `search.py` |
| Coin tiers and colors | `TIERS` in `render.py` |
| Email design | `templates/dispatch.html` and `dispatch.txt` |

## Add a channel (Discord, Slack, etc.)

1. Add a function in `deliver.py` that takes a `Dispatch`. Use `dispatch.text`, or add a field in `render.py` for a native format.
2. Call it in `__main__.py`, and add its env vars to `REQUIRED_ENV`, `.env.example` and `dispatch.yml`.

## Rules

- [Google's grounding terms](https://ai.google.dev/gemini-api/terms#grounding-with-google-search) apply: deliver only to the person whose prompt it is (a DM, not a shared channel), include the search suggestions, never store results, and never fetch result links from our own code. `feeds.py` looks up dates by company name and job title only.
- CI logs can be public. Print only counts; send job details to `log.info`, which only `--dry-run` shows. Never log resume text or addresses.
- Email HTML needs tables and inline styles.
- Comment only when the code cannot explain itself.

## Check

`uv run pytest`, then `uv run zero2scudo --dry-run` (calls the paid API).

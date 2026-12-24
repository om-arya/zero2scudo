# zero2scudo ☕️


<p align = "center"> 
  <img src="screenshots/zero2scudo_example_email.png" alt="Screenshot of an example zero2scudo email" width="600">
</p>

A shield against job search noise. Tell zero2scudo what you're looking for in a custom prompt. Every morning, it finds recent postings using Gemini + Google Search, scores it against your resume, and emails you only the ones worth your time.

| Score | Coin |
| --- | --- |
| 90+ | Gold |
| 80+ | Silver |
| 70+ | Bronze |
| Below 70 | Neutral |

[Usage](#usage) covers what you need for a manual dispatch. [Schedule it](#schedule-it) sets up the automated daily workflow.

## Usage

You need [uv](https://docs.astral.sh/uv/), a [Gemini API key](https://aistudio.google.com/api-keys) with billing enabled, and a [Gmail app password](https://myaccount.google.com/apppasswords) (requires 2-step verification).

1. Fork (or [import](https://github.com/new/import), for a private copy) and clone this repo, then run `cp .env.example .env` and fill it in.
2. Convert your PDF resume to Markdown and skim the result for errors:

   ```sh
   uvx 'markitdown[pdf]' resume.pdf > resume.md
   ```

3. Edit the search `prompt` and filters in `config.toml` (see [Prompting tips](#prompting-tips)).
4. Preview without sending, then open `preview.html`:

   ```sh
   uv run zero2scudo --dry-run
   ```

5. Send yourself a real one with `uv run zero2scudo`.

`.env`, `resume.md` and `preview.html` are gitignored.

**Public fork or private import?** Both work!:

| | Public | Private |
| --- | --- | --- |
| **Actions cost** | Free | Uses your plan's [included usage](https://docs.github.com/en/billing/concepts/product-billing/github-actions) |
| **`config.toml` and run logs** | Visible to anyone (logs show counts, never results) | Visible only to people with repo access |
| **Secrets** | Hidden | Hidden |
| **Schedule** | Paused after 60 days without repo activity | No inactivity pause |
| **Setup** | Fork this repo | [Import](https://github.com/new/import) this repo, since its forks are always public |

## Schedule it

1. In your fork/import, go to **Settings > Secrets and variables > Actions** and add `GEMINI_API_KEY`, `EMAIL_TO`, `SMTP_USER`, `SMTP_PASSWORD`, and `RESUME` (the contents of `resume.md`).
2. Push your `config.toml`, enable workflows in the **Actions** tab, and run **dispatch** once to test.

You've set up your automated dispatch. 🎉 It runs daily at 8:47 AM New York time, to arrive around 9. Change `cron` (time) and `timezone` in [`dispatch.yml`](.github/workflows/dispatch.yml).

## Prompting tips

- **Describe only what to find:** role, level, location, and company type. The time window, result count, scoring, and formatting are added for you.
- **Name your boards.** Greenhouse, Lever, and Ashby host the application pages themselves. LinkedIn often blocks automated access, so its roles are more likely to be marked "unverified".
- **State dealbreakers,** such as "skip roles that require 1+ years of experience or a security clearance".
- **Put facts about you in `resume.md`,** such as graduation date, earliest start date, and work authorization. Final scores compare each posting with your resume, not your prompt.
- **Change one thing at a time** and compare with `--dry-run`. Each run uses your Gemini quota, and results vary between runs.

## Good to know

- **Cost:** Gemini 3 and newer include 5,000 free searches a month, then $14 per 1,000. Tokens are [billed separately](https://ai.google.dev/gemini-api/docs/pricing) from the first run.
- **Privacy:** your resume is sent to Google, which keeps grounded prompts for 30 days. zero2scudo itself saves no results, so a role can reappear the next day.
- **Dates:** only roles confirmed as posted within `window_hours` are emailed. Set `verbose_mode = true` in `config.toml` to also see older and undated ones.
- **Accuracy:** roles marked "unverified" could not be opened or dated, so confirm before applying.

## The name

Inspired by the content creator [zero2sudo](https://www.instagram.com/zero2sudo). *Scudo* is the Italian word for "shield", here one against job search noise. It is also a historic Italian coin, hence the gold, silver, and bronze.

## License

[MIT](LICENSE)

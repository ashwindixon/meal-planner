# Meal planner

Every Saturday this repo drafts a Monday–Sunday meal plan for two, with recipes, a store-split grocery
list priced against `data/prices.csv`, and a budget check. It pushes the plan to both phones over
[ntfy](https://ntfy.sh). Each of you approves it, or requests a change, from the notification. Once
everyone has approved, the PDF is emailed. Everything runs on free GitHub Actions in a public repo, and
Claude runs through the Claude Code CLI on a personal Claude subscription (no API key).

See [PLAN.md](PLAN.md) for the full design.

> **Use personal accounts only.** Set this up from a personal machine with a personal GitHub, Claude
> and Gmail account. Don't run `generate` on a work laptop. The code also refuses to call `claude`
> outside GitHub Actions unless `PLANNER_ALLOW_LOCAL=1` is set.
>
> The repo is public, so `config/`, `state/` and `plans/` (names, ZIP code, plans) can be seen by
> anyone. The ntfy topics and Gmail details are secrets and never appear in the repo.

## Weekly flow

1. **Saturday, 15:00 UTC.** `generate` drafts the plan, looks up prices for any new items, writes
   `plans/<monday>/plan-r1.{json,pdf}`, and pushes a notification to `NTFY_TOPIC`.
2. Tap the notification to open the PDF on GitHub. The buttons are **Approve: <name>** and
   **Request change**. Request change opens the reply topic in the browser, where you type something
   like "no fish, swap Thursday for tacos".
3. **Every 30 min.** `check` reads `NTFY_REPLY_TOPIC`:
   - A change request regenerates the plan as revision N+1 with your feedback and clears approvals.
   - An approval counts only for the current revision. Typing `approve <name>` also works.
   - When everyone has approved, the PDF is emailed and a confirmation push is sent.
4. **1st of each month.** `refresh-prices` re-checks the oldest ~60 prices.

## Setup (personal accounts)

1. **Repo.** Push this code to a new **public** repo on your personal GitHub account, then turn on
   Actions in the **Actions** tab. Under *Settings → Actions → General → Workflow permissions*,
   choose "Read and write".
2. **Claude token.** On a machine signed in to your personal Claude account, run
   `claude setup-token` and copy the token.
3. **ntfy.**
   - Install the ntfy app (iOS or Android) on both phones.
   - Pick two long random topic names, e.g. `python -c "import secrets; print('mp-' + secrets.token_urlsafe(24))"`.
     Anyone who knows a topic name can read and post to it, so treat them like passwords.
   - Subscribe both phones to the **first** topic (the notifications). The reply topic doesn't need
     a subscription.
4. **Gmail app password.** Turn on 2-Step Verification on the personal Google account, then create
   an app password at <https://myaccount.google.com/apppasswords>.
5. **Repo secrets** (*Settings → Secrets and variables → Actions*):

   | Secret | Value |
   |---|---|
   | `CLAUDE_CODE_OAUTH_TOKEN` | token from `claude setup-token` |
   | `NTFY_TOPIC` | notification topic (phones subscribe) |
   | `NTFY_REPLY_TOPIC` | reply topic |
   | `GMAIL_ADDRESS` | the Gmail address that sends |
   | `GMAIL_APP_PASSWORD` | the 16-character app password |
   | `EMAIL_TO` | comma-separated recipients |

   Optional repo variables or secrets: `CLAUDE_MODEL` (e.g. `sonnet`) and `NTFY_SERVER` (default
   `https://ntfy.sh`).
6. **Edit `config/preferences.yaml` and `config/pantry.yaml`.** The `people` names are used on the
   approve buttons.
7. **Try it.** Go to *Actions → meal-planner → Run workflow*. Run `render-sample` first (no Claude;
   the PDF is uploaded as an artifact), then `generate`.

## Editing from a phone

Open a file on github.com, tap the pencil and commit. Things you'll edit by hand:

- `config/preferences.yaml`: people, servings, ZIP, stores, budget, meal slots, a free-text
  schedule for each day, diet, allergies, dislikes, likes, prep day, and the weeknight time limit.
- `config/pantry.yaml`: `staples` (never bought) and `items` you already have (`item`, `quantity`,
  `unit`).
- `data/prices.csv`: the price book. Claude fills it with web search; you can correct rows. Units are
  stored as g, ml or count.

## Local development

```sh
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt   # or .venv/bin/pip
python -m pytest
python -m planner render-sample        # writes samples/sample.pdf from fake sample data, no Claude
```

`samples/sample_prices.csv` contains **made-up** prices that are used only for the sample and tests.

## Commands

| Command | What it does |
|---|---|
| `generate [--week YYYY-MM-DD] [--force]` | draft next week's plan (revision 1) and push it; skipped if that week's plan already exists unless forced (the **force** checkbox under Run workflow) |
| `check` | process replies: regenerate, record approvals, or finalise and email |
| `refresh-prices [--limit 60]` | refresh the oldest prices |
| `render-sample [--out file.pdf]` | render the sample plan (no Claude, no network) |

## Notes

- ntfy.sh keeps messages for about 12 hours. Approvals left longer than that may be missed, so
  approve again or type `approve <name>`.
- GitHub may delay `*/30` cron runs, and it pauses schedules in repos with no activity for 60 days.
  The weekly commits from the workflow count as activity.
- If a run fails, a "failed" push is sent and the Actions run shows the error. A change request that
  fails is retried on the next three checks before it is dropped.

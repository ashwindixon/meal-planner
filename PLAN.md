# Meal planner: agreed design

This is a personal project for two people (me and my partner). It is public on GitHub, and it should cost as close to nothing as possible.

## What it produces each week
- A meal plan for Monday to Sunday, covering every meal slot in the preferences, built around meal prep and leftovers.
- Full recipes, each with a photo link (a Google Images search link is fine for v1).
- A grocery list:
  - pantry items subtracted
  - pantry staples skipped
  - split by store (Walmart, H-E-B, Costco), picking the cheapest total cost per item
  - rounded up to whole packages
- An estimated total compared with the budget. The weekly target is the monthly budget × 12 / 52.
- Output is a PDF that is committed to the repo, linked from the push notification, and attached to the final email.

## Inputs (edited by hand, including from a phone through the GitHub web editor)
- `config/preferences.yaml`:
  - people's names
  - servings
  - ZIP code
  - stores
  - monthly grocery budget
  - meal slots
  - schedule for each day (free text)
  - diet, allergies, dislikes, likes
  - meal-prep day and maximum weeknight cooking time
- `config/pantry.yaml`: `staples` (never buy) and `items` (item, quantity, unit) that we already have.
- `data/prices.csv`, the price book, with columns `store,item,package_qty,unit,price,updated,source_url`.
  - Units are normalised to g, ml or count.
  - Claude fills it in using web search. Store sites are never scraped.

## Approval flow (ntfy.sh, free)
1. The Saturday run generates a draft plan.
2. A push goes to the `NTFY_TOPIC` topic, which both phones subscribe to.
   - The push shows the plan summary and the estimated total. Tapping it opens the PDF on GitHub.
   - It has up to 3 action buttons: "Approve: <person>" for each person, which is an http POST to `NTFY_REPLY_TOPIC` with the body `approve|<person>|<plan_id>|r<rev>`, and "Request change", which opens the ntfy web page for the reply topic so we can type the change.
3. A check job runs every 30 minutes and reads the reply topic with `GET {server}/{reply}/json?poll=1&since=<last id or timestamp>`.
   - A change request regenerates the plan with that feedback as revision N+1, clears the approvals and sends a new push.
   - Approvals count only for the current revision. A typed "approve <name>" is also accepted.
   - When everyone has approved, the plan is final: the PDF is emailed to both of us (Gmail SMTP with an app password) and a confirmation push is sent.
4. The state is kept in `state/state.json` and committed back to the repo by the workflow.

## AI
- Claude is called through the Claude Code CLI with `claude -p --output-format json`, with the prompt passed on stdin. This uses **my personal Claude subscription** through `CLAUDE_CODE_OAUTH_TOKEN`, which comes from `claude setup-token` on my personal account. No API key.
- Claude returns JSON in this shape:
  - `summary`
  - `days[].meals[]`, each with `slot`, `recipe_id` and `note`
  - `recipes[]`, each with `id`, `name`, `servings`, `prep_minutes`, `cook_minutes`, `ingredients[]` (`item`, `quantity` as the total for the recipe, `unit` of g, ml or count, and `display`), `steps[]` and `storage`
  - `prep_plan[]`
- The code validates the plan and retries once if it's invalid.
- Item names should reuse the names in the price book.
- Price lookup uses `claude -p --allowedTools "WebSearch,WebFetch"` in batches of about 15 items. It runs:
  - right after a plan is generated, for items with no price
  - as a full refresh monthly, oldest first, capped at about 60 items

## Hosting
- GitHub Actions in a **public repo on my personal GitHub account**. Everything is plain Python 3.12 except the `claude -p` calls.
- One workflow file:
  - cron `0 15 * * 6` → generate (Saturday morning, US Central)
  - cron `0 16 1 * *` → refresh prices
  - cron `*/30 * * * *` → check
  - plus `workflow_dispatch` with a choice of command
- The workflow installs Claude Code with `npm i -g @anthropic-ai/claude-code`, runs `python -m planner <cmd>`, and then commits `state/`, `plans/` and `data/`.
- Secrets:
  - `CLAUDE_CODE_OAUTH_TOKEN`
  - `NTFY_TOPIC` and `NTFY_REPLY_TOPIC` (long random names)
  - `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD` and `EMAIL_TO`
- Optional: `CLAUDE_MODEL`, `NTFY_SERVER`.
- The PDF link is `$GITHUB_SERVER_URL/$GITHUB_REPOSITORY/blob/<branch>/plans/<id>/plan-r<n>.pdf`.

## Code layout (proposed)
- The `planner/` package contains:
  - `settings.py`
  - `units.py`
  - `pricebook.py`
  - `grocery.py`
  - `claude_cli.py`
  - `mealplan.py`
  - `prices.py`
  - `report.py` (fpdf2, core fonts; clean text to latin-1)
  - `notify.py`
  - `approvals.py`
  - `__main__.py` (commands `generate`, `check`, `refresh-prices`, `render-sample`)
- Dependencies are pyyaml, fpdf2 and requests.
- pytest tests cover units, grocery maths, approval parsing, JSON extraction, and PDF rendering from a sample plan.
- A README covers setup on my personal accounts: the ntfy app, Gmail app password, `claude setup-token`, repo secrets and enabling Actions.

## Constraints
- Never host this project, push it, or sign in to anything for it from my work account.
- Don't run `generate` locally on the work laptop, because its `claude` CLI is signed in to the work account.
- No Telegram, Signal or WhatsApp.

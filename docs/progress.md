# Progress

Where the build stands. The plan is in [plan.md](plan.md). Update this file after each piece of work.

Last updated: 2026-12-23.

## Done

- **Day 1:** data model, seed, safety rules, search, ETA, `get_menu` over MCP.
- **Day 2:** accounts, eval token, cart, confirmations, orders, all 8 MCP tools, REST API.
- **Day 3:** Genie (LangGraph, [app/agent](../app/agent)), the chat stream, and the web app (login,
  chat with tool trace, cart panel, profile with MCP token).
- **Day 4:** evals ([evals](../evals)), fixes from what they showed
  ([failures.md](../evals/failures.md)), live order tracking (`GET /api/orders/{id}/events`), and
  [ARCHITECTURE.md](../ARCHITECTURE.md).
- **Faster replies and backup models** (the user found Genie too slow and too dependent on Gemini):
  two model calls per order instead of four, half the database round trips, and
  [fallback.py](../app/agent/fallback.py). What it fixed is in failures.md, 7 to 17.
- **Local check on 2026-12-23:** tests, Ruff, web build and lint; a fresh clone installs, builds and
  passes; a full journey in headless Chrome on the real model; all 8 MCP tools and their refusals
  over HTTP.

## Not deployed yet

- Live at https://twiggy-genie-xp1e.onrender.com is still the day 2 code. `twiggy-genie.onrender.com`
  is not ours. The user wants to deploy only the finished product.
- Days 3 and 4 are on the branch `genie-and-evals`. `main` was left alone because pushing to it may
  make Render redeploy by itself. Merge the branch when it is time to deploy.
- Before deploying, check in the Render dashboard: `GEMINI_API_KEY` and `GROQ_API_KEY` are set, and
  the build and start commands match [render.yaml](../render.yaml) (the `npm` step, and
  `--timeout-graceful-shutdown`).
- After deploying, do the manual run on the live link (brief M3 and M4).

## First: run the evals again

The numbers in the README and in [results.md](../evals/results.md) are from 2026-12-23, 14:25. Later
changes (failures.md 15 to 17, the question about emptying the cart, asking a silent model again,
Groq as first backup) were checked only on the cases they touch: 13 of them, all passed. The day's
free requests were nearly used up. When they are back (1:30 pm India time), run
`uv run python -m evals.run` and update the README's table.

## Next: day 5

1. Hinglish. The model probably reads it already, but these are code and know only English: what
   counts as "yes" (`YES` in graph.py) and the allergy backstop (`ALLERGEN_TAGS` in rules.py). Add
   eval cases, including allergies.
2. Voice (browser speech, Chrome first), then "your usual" if there is time.
3. README: test logins (an account on the live site). Then the brief's "before you submit" list.

## Good to know

- **Models:** `GENIE_MODELS` lists them in order. `gemini-3.1-flash-lite` is first because it was
  faster and more often available than `gemini-3.5-flash-lite` on 2026-12-23. Google may retire it
  from May 2027. The free key allows 15 requests a minute and 500 a day for each model. The day
  starts at 1:30 pm India time. A full eval run uses about 150. `gemini-3.8-flash` and `3.6-flash`
  kept returning 503/504.
- **Eval runs:** one at a time, or they use up each other's requests per minute. Keep the laptop
  awake (`caffeinate -i`) with the lid open. On 2026-12-23 the laptop's disk was full: the local
  database then fails, and Genie says it "couldn't finish that".
- **Groq works** (the user added a key on 2026-12-23). In 37 timed requests it never got stuck and
  never took more than 1.3 seconds. It is second, not first: its free plan allows only 100 requests a day
  and 8,000 tokens a minute, and it reads some messages less well than Gemini (failures.md, 17).
  OpenRouter has never answered for real: there is no key.
- **No paid plan.** The user decided this on 2026-12-23, although plan.md assumed billing. The free
  plans together allow about 1,100 requests a day, enough for roughly 300 messages. So don't run the
  evals on a day when judges may be testing: they use the same requests.
- **Local runs:** prefix commands with the local `DATABASE_URL` (see CLAUDE.md), including
  `alembic check`. Without it they use Neon, which also adds about 3 seconds to each reply from a
  laptop in India. On Render, next to Neon, it adds almost nothing.
- No restaurant in the dataset is called "Spice House 7" (intent 6), so Genie asks "did you mean".
- Real MCP client check (brief M3), on 2026-12-22 against the live server: Claude Code called all 8
  tools and MCP Inspector ran `search_restaurants`. The user decided that is enough: no Cursor check.
- Before submitting: set up a free uptime ping (UptimeRobot or cron-job.org) on `/health` every 10
  minutes. The user chose this over the paid host that plan.md assumes.

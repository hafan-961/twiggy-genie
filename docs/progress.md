# Progress

Where the build stands. The plan is in [plan.md](plan.md). Update this file after each piece of work.

Last updated: 2026-12-24.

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
- **Day 5, Hinglish:** yes and no, allergies, price limits and vague requests are read in code in
  Hinglish and Hindi letters (`YES`, `NO` and `SAYS_NOTHING` in wording.py, `_HINDI` and the patterns
  below it in rules.py). Genie answers in the language of the message, but what code writes (questions,
  lists, previews) is always in English. Three eval cases, all passed.
- **Day 5, voice:** [voice.ts](../frontend/src/voice.ts) uses the browser's own speech, so it needs
  no key and nothing on our server (Chrome sends the sound to Google to recognise it). It needs HTTPS
  or localhost. A spoken message is sent by itself and its reply is read aloud; a typed one stays
  silent. Checked in headless Chrome with a simulated microphone. **Nobody has spoken into a real one
  yet.**
- **Day 5, "my usual":** `_usual_order` in orders.py picks it from past orders, and `track_order`
  returns it (`usual=true`), so there are still 8 tools. `add` in graph.py puts it in the
  cart. If the user is vague and has ordered before, Genie offers it.
- **Clear replies** (the user found the chat vague; failures.md, 19): an empty search says why and
  offers dishes with prices (`_why_nothing` and `_closest` in catalog.py, `_instead` and `_offer` in
  graph.py), "menu" shows one (`menu`), and "2" or "any" picks from a list (`choice` in wording.py).
  If nothing is within the limit, it offers the closest above it. Taking one lifts the limit, and so
  does "no limit" (`limits_taken_back` in rules.py).
  The web app now shows whose food rules apply above the chat, and a diet has to be chosen at sign-up.
- **Local check on 2026-12-23:** tests, Ruff, web build and lint; a fresh clone installs, builds and
  passes; a full journey in headless Chrome on the real model; all 8 MCP tools and their refusals
  over HTTP.
- **"Non veg" means only non-veg** (the user got Idli Sambar for it; failures.md, 20): `wants_nonveg`
  in rules.py reads it in code, in English, Hinglish and Hindi letters. Search, menus, lists and adding
  a dish then keep to non-veg dishes until the user moves on. A non-veg profile can still order veg food.
  The MCP tools are unchanged. The eval case `only-non-veg` passed on the real model.

## Not deployed yet

- Live at https://twiggy-genie-xp1e.onrender.com is still the day 2 code. `twiggy-genie.onrender.com`
  is not ours. The user wants to deploy only the finished product.
- `genie-and-evals` is merged into `main` on GitHub since 2026-12-25, without deploying. Render may
  deploy each push to `main` by itself, so until the final deploy the message of the last commit
  pushed there needs `[skip render]`. To deploy: "Manual Deploy" in the Render dashboard.
- Before deploying, check in the Render dashboard: `GEMINI_API_KEY` and `GROQ_API_KEY` are set, and
  the build and start commands match [render.yaml](../render.yaml) (the `npm` step, and
  `--timeout-graceful-shutdown`).
- After deploying, do the manual run on the live link (brief M3 and M4).

## First: run the evals again

The numbers in the README and in [results.md](../evals/results.md) are from 2026-12-23, 14:25. Much
has changed since (failures.md 15 to 19, Hinglish, "my usual", more backup models), and was checked
only on the cases it touches. Google's free requests for that day were used up by about 4:40 pm. When
they are back (1:30 pm India time), run `uv run python -m evals.run` and update the README's table.

## Photos, restaurant list, bill lines, suggestions (2026-12-23 and 24, committed)

- Dishes show real photos (Wikimedia Commons, one per dish name, `frontend/public/dishes`, credits
  in `CREDITS.md` there and linked from the profile). They replace the emoji.
- "Show restaurants" lists places with rating, cuisine and time; tapping one or typing its number
  shows its menu. No model call.
- The cart and the confirmation show item total, delivery fee, taxes, discount and "to pay". The
  three middle lines are ₹0: the user chose not to invent charges or a minimum order.
- New suggested prompts, including "Track my order" once there is an order.
- Dish cards show cuisine, veg or non-veg, Jain, spice, allergens, price, prep, delivery, rating, city
  and distance. `DishOut` gained `cuisine`, `city` and `distance_km`, so MCP results have them too.
- The `nonveg` diet is labelled "All (veg and non-veg)" in the web app. The API value is unchanged.
- **Opening hours** can be shown and enforced (grey closed restaurants, countdown to closing), but
  `ENFORCE_HOURS` is off while developing. Ask the user before deploying whether to turn it on.
- **Order limit:** the web app's buttons refuse to take the cart over the limit, with "Ignore limit
  this time" in a pop-up. The limit is the budget, or a lower one said for this order (`check_order_limit`
  in rules.py). Ignoring lasts until the cart is ordered or emptied, a new budget is saved, or the
  cart's "Turn it back on" is tapped (`DELETE /api/cart/limit`). MCP and chat adds are not blocked, so
  judges' budget tests still reach the confirmation at `place_order`.
- **Cart:** hangs from the top and lists dishes in the order added (migration `a89e05096e5d`, applied
  to the local database, not to Neon). Each line has a delete button.
- A list of dishes stays opened out after a reload, and always shows what is in the cart.
- One test fails: `test_goes_back_to_the_order_when_there_is_nothing_like_it`. It fails without
  this work too: `_instead` in graph.py no longer says "Your order so far". Decide which is right.

## Web app redesign

Built on top of the mock-ups the user saw on 2026-12-23, together with the work above. It is committed
and pushed on `genie-and-evals`, not deployed: ask the user before deploying.

## Desktop layout: "one question, three dishes" (2026-12-24, committed on 2026-12-25)

The user approved the plan and the mock-up, then asked for it to be built.

- **Start:** one question, the message box, a few ideas and three real dishes (fastest, lowest price,
  top rated). Few, large choices: the user rejected a start page with 16 dishes as cluttered.
- **New pages:** all dishes ("I feel like anything, at any price, with no rush"), one dish compared
  between places, one dish, restaurants, one restaurant. The address is after the `#`
  ([useRoute.ts](../frontend/src/useRoute.ts)), so there is no new library.
- **No holes:** [rows.ts](../frontend/src/food/rows.ts) stretches the cards so that every row is full,
  for any number of dishes.
- **Cart:** closed until something is in it. Below it, more from the same restaurant. "Nothing is
  ordered until you say yes" stays in sight on the start page, in the cart and in the review.
- **Server:** `GET /api/dishes` (`dishes` in catalog.py) lists what someone can have now, with the same
  diet, allergen and closed rules as search. It only reads. The 8 MCP tools are unchanged.
- **Photos:** a new set for all 46 dishes (5.7 MB together), none served in steel. 31 come from Wikimedia
  Commons (light and colour corrected) and 15 from Foodiesfeed (CC0). 11 of those 15 are AI-made, and
  `CREDITS.md` says which.
- **Fixed on the way:** "New chat" also drops a limit said in the old chat, and "Veg Thali (Coastal)"
  has its photo.
- **Checked** in Chrome with the local database and the real model: 375, 768, 1024, 1440 and 1920 px
  without sideways scrolling, keyboard, reduced motion, and axe (no errors). Tests: 493 passed, and the
  one known failure below.
- **Open:** "show me 5 different desserts" is read as a quantity of 5, so each dish offers "+ 5"
  (`quantity` in llm.py). Genie did this before too.

## Next: day 5

- **Commit every day:** the brief wants commits across the 5 days. So far: 22, 23, 24 and 25 December.
  Merge into `main` each time too, because GitHub shows `main` first.

0. Before deploying: fix or update the failing test, and ask about `ENFORCE_HOURS`. `render.yaml`
   runs the new migration on Neon.
1. Try voice with a real microphone, in English, Hinglish and Hindi.
2. The full eval run (see above).
3. Deploy last: the user decided this on 2026-12-23. The bonus counts only if it works on the live
   link, so leave time for the manual run there.
4. README: test logins (an account on the live site). Then the brief's "before you submit" list.

## Good to know

- **Models:** `GENIE_MODELS` lists them in order. `gemini-3.1-flash-lite` is first because it was
  faster and more often available than `gemini-3.5-flash-lite` on 2026-12-23. Google may retire it
  from May 2027. The free key allows 15 requests a minute and 500 a day for each model. The day
  starts at 1:30 pm India time. A full eval run uses about 150. `gemini-3.8-flash` and `3.6-flash`
  kept returning 503/504.
- **Later backups** (added on 2026-12-23, after a day of testing had used up the first three):
  `gemini-3-flash-preview` (about 2 seconds, but only a few requests a minute), `openai/gpt-oss-20b` on
  Groq (about 1 second, 100 a day) and `gemini-4-helium` (about 4 seconds, sometimes stuck). Use that
  name, not `gemini-helium`: for that one the LangChain library leaves out something Google requires
  after a tool call. Not usable: `gemini-2.5-flash-lite` and `gemini-4-argon` (closed to new users),
  Gemma 4 (often busy, 8 seconds), `qwen3.8-27b` (misread the message).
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

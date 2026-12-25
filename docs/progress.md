# Progress

Where the build stands. The plan is in [plan.md](plan.md). Update this file after each piece of work.

Last updated: 2026-12-25.

## One order, several restaurants (2026-12-25)

- **What the user decided:** the rule "one restaurant per cart" goes. The brief never asked for it. "Only your own
  city" and all other rules stay. [plan.md](plan.md) is changed.
- **Now:** a cart can hold dishes from any restaurants, and they are one order: one preview, one yes, one total. So the
  budget and ₹2,000 checks count everything. The slowest dish sets the time.
- **API and MCP tools:** `replace_cart` and `DIFFERENT_RESTAURANT` are gone. `restaurant_id` and `restaurant_name` are
  on each dish of a cart, preview or order, no longer on the whole.
- **Genie** never asks to empty the cart. It searches everywhere and lists the restaurants already in the cart first.
  "My usual" goes next to what is in the cart, "my usual instead" replaces it. If the model leaves out one of several
  dishes, `_forgotten` in graph.py makes it add that one or say why not (failures.md, 22).
- **Web app:** with more than one restaurant the bill says "From 2 restaurants" and each dish names its own. The pop-up
  "One order, one restaurant" is gone. "More from …" below the cart is about the dish added last.
- **Migration** `dda62e45a2f2` drops `restaurant_id` from `carts` and `orders`. No information is lost, because each dish
  knows its restaurant. Applied to the local database, not to Neon (`render.yaml` does that on deploy). This code
  doesn't run without it.
- **Checked** on databases of its own: 572 tests passed, and the one known failure below. The migration there, back and
  there again, with old orders and carts. Chats begun with the old code go on with the new one. In Chrome at 1280 and
  390 px: orders from one, two and three restaurants, the limit pop-up, the second yes and the live status.
- **Evals** on the real models: all 23 of our own cases and one of each of the 13 different sample requests. 35 of 36
  passed. The full set has not been run again.
- **Found, not fixed** (both are older than this work):
  - "What do you recommend?" should show a few dishes (eval case `recommend`), but mostly puts one in the cart. The model
    says that this message narrows the choice.
  - "Do you have a masala dosa and a pizza?" lists only dosas: `menu` in graph.py looks for the first dish only.

## The bill, and a name (2026-12-25)

- **What the user chose:** idea 1, "the bill", of the three for the empty right side on the
  [plan page](https://claude.ai/artifact/CtH9NCas9MvJN3iaQiqYHf), without its list "Fresh from the tiffin". The
  login is on a yellow bill that hangs down on the right, and the wall and the table go on behind it.
- **Create account** is one wide form with everything on it, so it no longer looks like the login. The name is asked
  there. Logo and "Twiggy Genie" stand right above the heading, and the button says "Continue with Google".
- **Under the dish** on the left: only its name and the restaurant's. No price and no city (the user's
  decision). Both stay in `wishes.json`, where `tests/test_wishes.py` checks them.
- **Name:** required at sign-up and in the profile. From Google it is filled in already. Rules in
  `app/core/names.py`: letters only, 40 at most, so nothing in it can read like an instruction. Genie says the first
  name in fixed sentences (greeting, thanks, order placed), written by code: it is never part of the
  instructions to the model. Older accounts
  have no name until they log in with Google or save their profile, and Genie then leaves it out.
- **Code:** `Start.tsx` (the forms), `genieSays.ts` (Genie's line on the bill), `ProfileFields.tsx` (the fields it
  shares with the profile). `play.ts` sets the colours and `--edge`, the edge of the table, on the whole page.
- **Migration** `8694000c4cb6` adds `users.name` and `pending_logins.name`. Applied to the local database, not to
  Neon (`render.yaml` does that on deploy).
- **Checked** in Chrome with a stand-in for Google: login, sign-up, every error, an email that is taken, a new and a
  known user from Google, a cancelled login, profile, greeting, also with a name in Hindi letters. From 360 to 2560 px
  without sideways scrolling, and with reduced motion. Not on a real phone, and not in Safari or Firefox.

## Login page, and Google, Facebook and X (2026-12-25)

- **What the user chose:** number 4, "the mix", of the four mock-ups on the
  [plan page](https://claude.ai/artifact/CtH9NCas9MvJN3iaQiqYHf). Its source is in
  `.playwright-mcp/design/login-v1` (not in git). The version before it, small foods in bubbles on grey with
  the login in the middle, was rejected and is gone.
- **Page** (the login itself has changed since, see above): on the left a wish types itself in huge letters,
  the tiffin of the logo opens, and its steam brings the dish that fits. Rub or click the tiffin for the next
  wish. On a phone the login is below it. It stays quiet while someone types in the form, has a pause button,
  and stands still with reduced motion.
- **Colours:** one hue at a time for the background, the tiffin's trim, the logo and the login button, from
  burnt orange to beet, and no violet or purple: the user asked for that. The colours of the first mock-up
  didn't match the tiffin when they changed.
- **Code:** in `frontend/src/start/`, `Start.tsx` is the login and `Wishes.tsx` the rest, with its looks in
  `wishes.css` and the six wishes in `wishes.json`. Every dish, price and restaurant there is real:
  `tests/test_wishes.py` checks them against the dataset, so a new wish needs a line there too. The pictures
  are in `frontend/public/wishes/`, credits in `dishes/CREDITS.md`.
- **No guest start any more** (the user's decision). Everybody logs in or creates an account. So the README
  needs a test login before submitting.
- **Kept:** email and password, a diet that has to be chosen, values kept when switching.
- **Server:** `app/core/providers.py` asks Google, Facebook or X who someone is, the rules are at the end
  of `app/core/auth.py`, the routes in `app/api/social.py`. Migration `4226ac799f1a` is applied to the
  local database, not to Neon (`render.yaml` does that on deploy). Until then, run this code with the
  local `DATABASE_URL`: on Neon the profile fails, because the table is missing.
- **Rules:** nobody becomes a user before choosing a diet. An email that already has an account never
  opens it by itself, because nobody here checks emails: its password is asked once. No email is fine.
- **Fixed on the way:** the saved chat in the browser belongs to the user's id now, not their email. Two
  users without an email would have shared it.
- **Checked** in Chrome against this server, on 2026-12-25: a wrong password, sign-up, diet missing, login,
  logout, profile, a new user from Google and a cancelled X login (stand-ins). All six wishes at ten sizes from
  360 to 2560 px, nothing cut off and no sideways scrolling. Click, Enter, rubbing, pause, quiet while typing,
  reduced motion, 60 pictures a second. Not on a real phone, and not in Safari or Firefox. In the test browser
  `localhost` is zoomed to 80%: use `127.0.0.1` to check sizes.
- **Checked before the new look:** the server part in Chrome with stand-ins for the three
  (`tests/fake_providers.py`): sign-up, login, logout, profile, and a user trying another's cart, order and
  confirmation id.
- **Google only (the user's choice, 2026-12-25):** Google's keys are set on their computer, the button shows, and
  a real Google account gets through to our sign-up form. Facebook and X get no keys, so their buttons stay hidden.
- **Sign-up form (the user, 2026-12-25):** "City" instead of "Deliver to". Address and budget are required, on the
  server and in the profile too, and can't be emptied later. Older accounts without them still work, and are
  asked when they save their profile. Eval users are as before. "Photo credits" is gone from the login page
  and still in the profile, because many of the photos may only be used with a credit.
- **Not fixed:** `index.html` is sent without `Cache-Control`, so a browser can keep showing the old page
  after a new build or deploy, until it is reloaded.
- **Needs the user:** the two Google keys in Render before going online.
- **Still waiting for the user's answer:** "There's no dessert at any open restaurant in Hyderabad" sounds as
  if others were closed for the night. No restaurant in Hyderabad has dessert at all. Reword it in
  `_why_nothing` (catalog.py)?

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
has changed since (failures.md 15 to 22, Hinglish, "my usual", more backup models, orders from several
restaurants), and was checked only on the cases it touches. Google's free requests for that day were used up by about 4:40 pm. When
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
- **Cart:** closed until something is in it. Below it, more from the restaurant of the last dish. "Nothing is
  ordered until you say yes" stays in sight on the start page, in the cart and in the review.
- **Server:** `GET /api/dishes` (`dishes` in catalog.py) lists what someone can have now, with the same
  diet, allergen and closed rules as search. It only reads. The 8 MCP tools are unchanged.
- **Photos:** a new set for all 46 dishes (5.7 MB together), none served in steel. 31 come from Wikimedia
  Commons (light and colour corrected) and 15 from Foodiesfeed (CC0). 12 of those 15 are AI-made, and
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

# Progress

Where the build stands. The plan is in [plan.md](plan.md). Update this file after each piece of work.

Last updated: 2026-12-27.

## Two more bonuses: group orders, and suggestions by time and weather (2026-12-27)

- **Group orders:** the host shares a link (`#/join/<token>`, 6 hours). Friends join with a first name and add, change or take
  out only their own dishes. Rules in [groups.py](../app/core/groups.py), pages in `frontend/src/group/`. Their changes go
  through `apply_change` in cart.py, so every rule and the limit hold, and a waiting confirmation id stops working. They never
  see the address, budget, distance or delivery time, and their names never reach Genie or MCP. Migration `f4a7d1c96b30`.
- **"I'm done" for friends:** a button under their total. They then see their dishes and total, and can still change them,
  which makes them "still choosing" again. The host sees who is done, and can order without waiting. Migration `a91c4e60d7b2`.
- **Suggestions:** rules in [moment.py](../app/core/moment.py), weather in [weather.py](../app/weather.py) (Open-Meteo, asked for
  all six cities at once, never waited for), messages in [occasions.py](../app/agent/occasions.py). Accounts of
  `POST /api/eval/token` have no moment unless a case sets one, so evals and hidden tests don't depend on the hour.
- **Live since 2026-12-27**, with a test login for the judges at the top of the README.
- **Checked:** all tests, both features together with the real models, and Chrome at 1440 and 390 px. A friend's change while
  the bill waits: "yes" shows the new bill and orders nothing.
- **Not checked:** the full evals since this change, a real phone, Safari.

## Genie understands what people say (2026-12-27)

From the user's own chat and the check of the whole brief below.

- **Several restaurants, menus, counts:** see 29 and 30 in [failures.md](../evals/failures.md). New files in `app/agent`:
  `places.py`, `counting.py`, `labels.py` (allergen questions, answered from the label), `claims.py` (is what the model says
  true?) and `plainly.py`.
- **`plainly.py` reads plain requests without a model**, only if it knows every word. If no model answers, Genie still lists
  the dishes. Nobody waits longer than 20 seconds for the models.
- **Search:** 100 letters at most, more spellings, a dish and its restaurant in one query, and the best price of two dishes
  with one name.
- **Accounts:** two password hashes at a time (64 MB each), and 10 tries a minute for each email as well as each address.
- **Web app:** the cart is looked at every 10 seconds while someone uses the page. A restaurant's page names the other size.
- **What they don't want:** "avoid non veg", "no soy" and "don't need vegan food" are read without a model (31 in
  failures.md). A diet asked for in a chat shows at the top of the page.
- **Taking it back:** each rule said in a chat has an × at the top of the page and in the profile panel ("Only in this chat").
  It sends plain words, such as "Dairy is fine again", which [allowing.py](../app/core/allowing.py) reads without a model. The
  profile is never changed this way. "New chat" clears them too (`DELETE /api/cart/allergens`). MCP can't take one back.
- **Limit turned back on:** what was added while it was off comes out until the cart fits the budget
  (`cart_items.past_limit`, migration `e5b20c9f7a18`), and the page says what went.
- **Logo:** opens the start screen (`#/home`) from everywhere, also in a chat. The chat is kept, behind "Back to chat".
- **"Show less"** follows every "Show all" and "Show more": dishes, a restaurant's page and the chat
  ([More.tsx](../frontend/src/food/More.tsx)).
- **Evals:** a price for gpt-oss-20b, a run waits after a 429 and saves as it goes, and the judge reads the bill's dishes, counts
  and total, and the prices in lists. New cases for the two "every other restaurant is closed" descriptions.
- **Full run of 2026-12-27:** 40 of 40 sample intents, 32 of 33 of our own, no rule broken. The failure was an outdated
  rule in `nothing-twice` (see the end of failures.md); corrected, and the case passed alone.
- **Left as it is:** `place_order` may take both flags in the first call (as approved), unknown MCP inputs are ignored, and an
  allergy said in a chat stays after the cart is emptied, until it is taken back or a new chat starts. There is no page to change a password or end a token.

## Two address lines, a pin code and a phone number (2026-12-27)

- The sign-up forms (email and Google, Facebook, X) and the profile ask for address line 1, line 2 (optional), city, pin code
  (6 digits) and phone number (10 digits, +91 in front). The rules are in [contact.py](../app/core/contact.py).
- Over the API, pin code, phone and line 2 may be left out, as the brief doesn't list them. The test token is unchanged.
- Migration `c3f1a7d2e904` only adds columns. Old accounts keep their address as line 1, and are asked for the rest when they
  next save their profile.
- Bill, preview and orders show one address with the pin code. The phone number is only in the user's own profile, never in MCP
  or Genie. The address is taken out of the chat history before a model reads it.
- Also fixed: "500.50" as a budget was saved as 50050, two sign-ups with one email at the same moment gave a 500, and a refused
  form sent the typed password back.
- **Not checked:** a real phone, Safari, and whether a pin code belongs to the city.

## The address decides the delivery time (2026-12-27)

- [areas.py](../app/core/areas.py) finds the area named in an address in our own list of 517 places
  ([areas.txt](../app/core/areas.txt), from OpenStreetMap, whose licence asks for the credit in the profile). No address goes to
  a map service. `lat` and `lng` sent over the API still win. Eval users count from the middle of the city, as before.
- An area we don't know also counts from the middle of the city, and the profile says so. That includes long roads on their own,
  Hindi letters, most typing mistakes, and Noida, Gurugram, Ghaziabad and Faridabad.
- Accounts from before keep the middle of the city until their profile is saved once more. No migration.
- Least sure points: NIBM, Amanora, Kadubeesanahalli, Bowenpally, Balanagar, Greater Kailash 2.
- `frontend/dist` isn't built with this yet.

## Allergies in anyone's words (2026-12-27)

- "Shell fish", "soybeans", "treenuts", "cheese", "peanut, dairy" as one text, food-law names and small typing mistakes now block
  the same dishes as the labels. The words are in [allergens.py](../app/core/allergens.py), and every way in uses them: profile,
  test token, search, cart and Genie. Allergies are kept and shown by the name on the label.
- A word we don't know, or only guess, still gives the warning that dishes aren't labelled for it.
- **On purpose:** "no cheese" or "no bread" in the chat now hides all dairy or gluten for that order. "Paneer" is only matched by
  name, with the warning, as "no paneer" is mostly a wish.

## Checked against the whole brief (2026-12-27)

Everything but voice, on the code of 2026-12-26 with the uncommitted changes.

- **Passes:** 1,050 tests and Ruff. All 8 tools work in 11 MCP clients. No order went through without a bill first and a
  valid confirmation id. Filters, ETA, lifecycle, users kept apart, live tracking and the tool trace are right.
- **Evals:** 40 of 40 samples, 27 of 29 of our own, 0 violations. Only backup models answered, as the main one had no requests
  left. `yes-and-more` lost a quantity, and in `menu-please` "hu" counts as Hinglish.

Open, the most urgent first:

1. ~~Live site is the old code~~: the user deployed on 2026-12-27.
2. ~~Opening hours~~: the user was told to set `ENFORCE_HOURS=false` on Render.
3. **README:** still no test login. It needs an account on the live site, made by the user. The rest is fixed.
4. ~~Allergies in other words~~: fixed on 2026-12-27, see above.
5. ~~Genie, yes and no~~: fixed on 2026-12-27, see above.
6. ~~Genie, the cart~~: fixed on 2026-12-27, see above.
7. ~~Genie, untrue sentences~~: fixed on 2026-12-27, see above.
8. ~~Search~~: fixed on 2026-12-27, see above.
9. ~~Address and delivery time~~: fixed on 2026-12-27, see above.
10. ~~Web app~~: fixed on 2026-12-27, see above.
11. ~~Smaller~~: fixed on 2026-12-27, but for the two flags in the first `place_order` (left as approved).


## The total, and then one yes (2026-12-26)

- "What's the total?" or "कुल कितना हुआ?" while the bill waits made Genie forget the bill, so the yes after it only showed it
  again. Now that question, and looking at the cart, shows a fresh bill, and one yes orders. `asks_total` in
  [wording.py](../app/agent/wording.py) needs no model. A yes still only counts for the bill just shown, so after any other
  question the bill comes back first.

## A photo of its own for each restaurant (2026-12-26)

- **What the user decided:** the photo suits the name (Sweet Corner: a sweet), also where the menu differs, and no two
  restaurants in a list share one. Names that say nothing, such as Urban, Royal, Desi and Tadka, get a dish they sell.
- **How:** a fixed list in [placePhotos.ts](../frontend/src/food/placePhotos.ts), used in the chat too. Where the photo has
  meat, fish or egg there is a second one for everybody who isn't on "nonveg". Three dosa photos are new (Wikimedia).

## Genie answers in English, Hindi or Hinglish (2026-12-26)

- **What the user decided:** the reply is in the language of each message, and never in a fourth one.
- **How:** the chat itself, its checks and what it remembers stay in English. [hindi.py](../app/agent/hindi.py) turns only what
  leaves it: nearly every sentence written by code has a rule, so that costs no model and no wait. The words of a model
  go to a model once more, with names and prices hidden, for at most 4 seconds. If one of them is missing afterwards, or
  the sentence is about allergies, a total or a yes, it stays in English. A new sentence in graph.py needs a rule there.
- **[hinglish.py](../app/agent/hinglish.py)** tells the languages apart by small words, and writes the Hindi rules in English letters.
  "2", "ok", "Hai" or the name of a dish keep the language of the chat. Any other language gets English. A greeting in
  the wrong language isn't shown; a reply is asked for once more, and then a sentence of our own is used.
- **Web app:** its own words are in [hindi.ts](../frontend/src/hindi.ts). Buttons on the bill, dish cards and the side panels stay in English.

## Menus on the dishes page (2026-12-26)

- The three choices in "I feel like …" open a list in Twiggy's own look: [Pick.tsx](../frontend/src/food/Pick.tsx). It works by keyboard like a `<select>`.

## Next: test everything, then deploy (2026-12-26, the last day)

All work is on GitHub in `main` (pull request 3), with `[skip render]`. The live site still runs the day 2 code.

1. **Full evals** (`evals/`): rerun late on 2026-12-26, but not on the main model. Free limits: Gemini about 500 requests a
   day per model, Whisper about 100 recordings a day.
2. **By hand:** a real phone, Safari, a live microphone, how Hinglish sounds, and interrupting Genie.
3. **Known:** "show me dosa" once listed other dishes when a backup model answered; not looked into.
4. **Offered, not decided:** chat limits per user (15 a minute, 100 a day) and 60 a minute per address, in place of 20 a
   minute per address.
5. **Render, by the user:** the keys in `render.yaml`, and the Google login keys. Then deploy when the user says so (migrations
   run by themselves), and test login, chat, voice and an order on the live site.
6. **Before submitting:** the free ping that keeps Render awake.

## Talking with Genie (2026-12-26)

- **What the user decided:** a conversation without tapping, Whisper to listen, a human voice to answer, only free services.
- **Server:** [voice.py](../app/voice.py) asks Whisper on Groq (`GROQ_API_KEY`, as for the chat) to listen. Sarvam reads
  aloud (`SARVAM_API_KEY`, Hindi and Indian English, Rs 100 free once), and Deepgram (`DEEPGRAM_API_KEY`, English only,
  $200 free once) when Sarvam can't. Not Azure, as it asks for a payment card. Each visitor gets 40 recordings, 5,000
  letters from Sarvam and 12,000 from Deepgram a day. The keys never reach the browser. Recordings aren't kept.
- **Web app:** [useTalk.ts](../frontend/src/talk/useTalk.ts) is the loop, `hearing.ts` tells speech from quiet, `spoken.ts` says a
  reply in short. The browser's own speech takes over if a service is missing; Genie can't be interrupted then, because it
  would hear itself. It stops after 30 quiet seconds, in another tab, or on "stop" and "bye".
- **Orders:** what is said goes through the chat like a typed message. If someone interrupts the total, a "yes" doesn't order:
  the total is read again first.
- **In step:** the voice is asked for sentence by sentence, all at once, and each word shows as it is said (`Voiced` in
  `spoken.ts`). If there is no sound after 2.5 seconds, the text shows anyway.
- **Languages:** Whisper finds out by itself whether it's English or Hindi. For a single word it is told the language of the
  talk, uses the larger model, and drops what it isn't sure of, so that a cough can't be a yes.
- **Second key:** `SARVAM_API_KEY_2` is asked when the first can't, before Deepgram. `GEMINI_API_KEY_2` and
  `GROQ_API_KEY_2` work the same way for Genie's models and for Whisper: same model, second key, then the next model.
- **OpenRouter:** tried with a real key. Its models read "show me rasmalai" as a question about the cart, because the service
  doesn't show them what the fields mean. We now do (`explains` in `llm.py`), and then they answer right.
- **Checked:** in Chrome with recorded sentences and the real Whisper, from "show me rasmalai" to a placed order. Both human
  voices answered with the real keys, and Whisper understood them. Not on a phone, nor in Safari.

## Closer suggestions, in a kinder tone (2026-12-26)

- **Found by the user:** "show me rasamalai" got "There's no rasamalai … You can have:" and two curries. Rasmalai was on the
  menu, only spelled differently.
- **Spelling:** if nothing has the name as typed, the search tries the closest dish we have
  ([likeness.py](../app/core/likeness.py)). This works over MCP too, and `note` says what was searched.
- **Alike:** if nobody sells the dish, the same file knows its kind: jalebi gets other sweets, a burger gets street food.
- **Tone:** "Sorry, there's no jalebi at any restaurant in Bengaluru. I have some sweets you might like:"

## Bonus G2: preferences from past orders (2026-12-26)

- **The usual:** from the second time on, Genie asks "Your usual from … (dishes, price), or something else?". After one order it
  only asks whether they want that again. The start page has the button "My usual from …" (`GET /api/orders/usual`).
- **Habits:** `often_ordered` in orders.py finds the dishes that are in at least two orders. Suggestions start with them, and
  Genie says so. What people say they like counts more, and diet, allergies and dislikes always win. A dessert still comes
  after the meals. Cancelled orders don't count.
- **Order history:** the profile lists the last 20 orders with "Order again". That only fills the cart; the server checks each
  dish and the limit as always.
- **MCP:** `track_order` with `usual=true` also gives `times`, how often they ordered it. No new tool and no migration.
- **Checked:** the tests, and Chrome at 1280 and 390 px.

## Bonus G1: flowing replies and a readable trace (2026-12-26)

- **Trace** ([ToolTrace.tsx](../frontend/src/chat/ToolTrace.tsx)): each step shows while it happens ("Searching restaurants: “butter
  chicken”, under ₹500…"), then folds into one line. Opened, it has every step with its result and time, which AI model
  was asked and how often, or that no AI was needed. Names and arguments of the tools are under "Technical details".
- **Replies** ([Typed.tsx](../frontend/src/chat/Typed.tsx)) flow in word by word. The server sends a text as a whole, once
  code has checked it: a wrong claim ("I've added it") must never show, not even briefly. So the flow is made in the
  web app, not by the model. Without it for people who asked their device for less motion, and for old messages.
- **Checked** in headless Chrome at 1280 and 390 px. Live on the site only after the deploy.

## No repeats, the limit first, a restaurant list (2026-12-26)

- **What the user found** while testing: the same dishes over and over, dishes added although they went over the limit, and
  "list me all restaurents" showing dishes. Why, and what changed: failures.md, 25 to 28.
- **Rules:** `order_limit` in rules.py says what an order may cost without asking. The web app's pop-up and Genie both use
  it. `add_to_cart` has a new optional setting `hold_to_limit`, off by default, so other assistants see no
  difference.
- **Genie:** `_ask_first` and `_too_much` in graph.py ask before adding, `shown` in its state is what the chat has listed,
  and [spelling.py](../app/agent/spelling.py) corrects everyday words. "Menu" is what they can have anywhere; "what else do
  they have?" is about one restaurant.
- **Greetings:** the model writes the line that answers "hi", new and funny each time (the user, 2026-12-26). Code adds the
  dishes or the cart after it, and shows a fixed greeting if the model is slow, fails or says more than hello
  (`_write_hello` in graph.py). The model never gets the person's name; code fills it in.
- **No new migration.**
- **Checked:** 895 tests pass; Ruff, web lint and build are clean. All evals on the real models: 40 of 40 sample intents and
  29 of 29 of our own, no rule broken. Two cases are new, two have a changed step. **Not checked in a browser yet.**

## Only what they ask for, memory, opening hours (2026-12-26)

- **What the user decided:** "show me butter chicken" must not put one in the cart. Genie needs a memory. And
  restaurants refuse orders outside their opening hours. [plan.md](plan.md) is changed.
- **Show, ask or act** (failures.md, 23): the words of the message decide, not the model
  ([asking.py](../app/agent/asking.py)). "Add", "order", "get me" and "I want a dosa" ask for food. "Show me", "do you
  have" and a dish with nothing else get a list. If the model still tries to add something, `call_tools` in graph.py
  refuses it.
- **Lists** ([shown.py](../app/agent/shown.py)): Genie answers questions about the dishes it showed ("is the second one
  spicy?"), and "add it" then takes that one (failures.md, 24). One dish from several places is listed cheapest first, as
  the web app shows it, so "the first one" is the same in both.
- **Memory:** "I love paneer", "I hate mushrooms", "not too spicy" and "I'm vegetarian" count in later chats too, and
  Genie says so. "What do you know about me?" and "forget that" work, and the profile page lists it all with a button to
  delete each. An allergy goes into the profile instead, so it counts over MCP as well. Rules in
  [memory.py](../app/core/memory.py), what Genie does with them in [remembering.py](../app/agent/remembering.py). Only
  food words from our own list are kept, never a sentence. The 8 MCP tools are unchanged.
- **Opening hours:** `ENFORCE_HOURS` is on by default now, and in `render.yaml`. 108 restaurants keep 10:00 to 23:00 and 12
  keep 18:00 to 02:00. So from 11 pm to 2 am only Chennai, Hyderabad and Mumbai have any open (4 each), and from 2 to 10 am
  no city does. **Judges who test at night can't order anything then.** `ENFORCE_HOURS` = `false` in Render's
  environment settings switches the hours off. To develop at night, put it in `.env` or before the command.
- **If nothing is open:** Genie, the start page and the Dishes page say when the first restaurant opens. If only a closed
  place has a dish, Genie and the search tool name it and say when it opens. "Any open restaurant" is only said if a
  closed one has it: that was the open question about desserts in Hyderabad.
- **Migration** `552502eef09e` adds the table `memories`. Applied to the local database, not to Neon (`render.yaml` does
  that on deploy). This code doesn't run without it.
- **Checked:** 852 tests pass, Ruff, web lint and build are clean. In Chrome at 1440 px and at phone size: lists, questions
  about them, memory in the chat and in the profile, and everything closed at 1 am.
- **Evals** on the real models, all of them: 40 of 40 sample intents and 27 of 27 of our own, no rule broken. Four cases are
  new. For 12 sample intents the pass rule changed, because Genie now lists dishes where it used to add one (the end
  of failures.md says why). After this run came the order of the lists and the wording when nothing is found, checked
  on nine cases.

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
- **Checked** on databases of its own: 572 tests passed, and one failed that is fixed since. The migration there, back and
  there again, with old orders and carts. Chats begun with the old code go on with the new one. In Chrome at 1280 and
  390 px: orders from one, two and three restaurants, the limit pop-up, the second yes and the live status.
- **Evals** on the real models: all 23 of our own cases and one of each of the 13 different sample requests. 35 of 36
  passed. The full set was run the day after, see above.
- **Found on the way, fixed on 2026-12-26:** "What do you recommend?" mostly put a dish in the cart, and "do you have a
  masala dosa and a pizza?" listed only dosas.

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
  lists, previews) was in English until 2026-12-26 (see the top). Three eval cases, all passed.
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
- `genie-and-evals` was merged into `main` on GitHub on 2026-12-25, without deploying. Everything from
  the login page on (`bd905ed`) is not merged yet. Render may deploy each push to `main` by itself, so
  until the final deploy the message of the last commit pushed there needs `[skip render]`. To deploy:
  "Manual Deploy" in the Render dashboard.
  On 2026-12-27 the user asked for everything to go live, so that merge has no `[skip render]`.
- Before deploying, check in the Render dashboard: `GEMINI_API_KEY` and `GROQ_API_KEY` are set, and
  the build and start commands match [render.yaml](../render.yaml) (the `npm` step, and
  `--timeout-graceful-shutdown`).
- After deploying, do the manual run on the live link (brief M3 and M4).

## Photos, restaurant list, bill lines, suggestions (2026-12-23 and 24, committed)

- Dishes show real photos (Wikimedia Commons, one per dish name, `frontend/public/dishes`, credits
  in `CREDITS.md` there and linked from the profile). They replace the emoji.
- "Show restaurants" lists places with rating, cuisine and time; tapping one or typing its number
  shows its menu. No model call.
- The cart and the confirmation show item total, delivery fee ("Free") and "to pay": the user chose
  not to invent charges or a minimum order. The ₹0 lines for taxes and discount were taken out on 2026-12-27.
- New suggested prompts, including "Track my order" once there is an order.
- Dish cards show cuisine, veg or non-veg, Jain, spice, allergens, price, prep, delivery, rating, city
  and distance. `DishOut` gained `cuisine`, `city` and `distance_km`, so MCP results have them too.
- The `nonveg` diet is labelled "All (veg and non-veg)" in the web app. The API value is unchanged.
- **Opening hours** are shown (grey closed restaurants, countdown to closing) and enforced. Since
  2026-12-26 they are on by default, see above.
- **Order limit:** the web app's buttons refuse to take the cart over the limit, with "Ignore limit
  this time" in a pop-up. The limit is the budget, or a lower one said for this order (`check_order_limit`
  in rules.py). Ignoring lasts until the cart is ordered or emptied, a new budget is saved, or the
  cart's "Turn it back on" is tapped (`DELETE /api/cart/limit`). MCP and chat adds are not blocked, so
  judges' budget tests still reach the confirmation at `place_order`.
- **Cart:** hangs from the top and lists dishes in the order added (migration `a89e05096e5d`, applied
  to the local database, not to Neon). Each line has a delete button.
- A list of dishes stays opened out after a reload, and always shows what is in the cart.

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
- **18 photos replaced (2026-12-27):** supplied by the project owner, cropped to the food. Their source
  and licence are not known (`frontend/public/dishes/CREDITS.md`); the fruit custard one is marked © Gulp 'n Gone.
- **Fixed on the way:** "New chat" also drops a limit said in the old chat, and "Veg Thali (Coastal)"
  has its photo.
- **Checked** in Chrome with the local database and the real model: 375, 768, 1024, 1440 and 1920 px
  without sideways scrolling, keyboard, reduced motion, and axe (no errors).

## Next: day 5

- **Commit every day:** the brief wants commits across the 5 days. 26 December is the fifth. Merge into
  `main` each time too, because GitHub shows `main` first.

1. Try voice with a real microphone, in English, Hinglish and Hindi.
2. Deploy last: the user decided this on 2026-12-23. The bonus counts only if it works on the live
   link, so leave time for the manual run there. `render.yaml` runs the new migrations on Neon.
3. README: test logins (an account on the live site). Then the brief's "before you submit" list.

## Good to know

- **Models:** `GENIE_MODELS` lists them in order. `gemini-3.1-flash-lite` is first because it was
  faster and more often available than `gemini-3.5-flash-lite` on 2026-12-23. Google may retire it
  from May 2027. The free key allows 15 requests a minute and 500 a day for each model. The day
  starts at 1:30 pm India time. A full eval run uses about 120 to 150. `gemini-3.8-flash` and `3.6-flash`
  kept returning 503/504.
- **Later backups** (added on 2026-12-23, after a day of testing had used up the first three):
  `gemini-3-flash-preview` (about 2 seconds, but only a few requests a minute), `openai/gpt-oss-20b` on
  Groq (about 1 second, 100 a day) and `gemini-4-helium` (about 4 seconds, sometimes stuck). Use that
  name, not `gemini-helium`: for that one the LangChain library leaves out something Google requires
  after a tool call. Not usable: `gemini-2.5-flash-lite` and `gemini-4-argon` (closed to new users),
  Gemma 4 (often busy, 8 seconds), `qwen3.8-27b` (misread the message).
- **Eval runs:** start the server with `ENFORCE_HOURS=false`, or most cases fail at night. One at a
  time, or they use up each other's requests per minute. Keep the laptop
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

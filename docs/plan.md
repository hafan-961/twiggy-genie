# Twiggy Genie plan

Assumptions: about 10 hours a day, a billed Gemini key, a paid always-on host during judging, and a repo created after the brief unlocked.

## 1. Shape

One FastAPI service on Render serves the REST API, `/mcp`, the chat stream and the built React app. Postgres is on Neon. Schema changes go through Alembic.

```
Browser ──► FastAPI ──► Genie (LangGraph) ──HTTP──► /mcp ──┐
                  │                                        ├──► app/core ──► Postgres
Claude / Cursor ──┼───────────────────────────────► /mcp ──┘
                  └──► REST API ───────────────────────────┘
```

**MCP in plain terms:** it's a standard plug. The server publishes tools with typed inputs and outputs, and any assistant can call them over HTTP. Each tool is a thin Python function that calls `app/core`.

**React in plain terms:** each screen part is a function that returns UI (chat, tool trace, cart panel, order tracker, login, profile). Use plain `useState` and no state library. Replies stream over one open HTTP response (Server-Sent Events). Tailwind styles elements with class names.

## 2. Folders and tables

```
app/
  core/        rules, catalog, geo, cart, confirmations, orders, simulator, auth, errors
  db/          models, session, seed
  api/         REST routes, eval token, chat stream
  mcp_server/  server, tools
  agent/       graph, nodes, prompts, MCP client
  main.py
migrations/  frontend/  evals/  tests/  data/  docs/
```

| Table | Main columns |
|---|---|
| `users` | email and password hash (empty for eval users), name, diet, allergens, city, address, address_line2, pin_code, phone, lat, lng, default_budget |
| `tokens` | token_hash, user_id, expires_at |
| `restaurants` | dataset fields, same ids |
| `dishes` | dataset fields, same ids |
| `carts` | user_id (unique), extra_allergens, max_total, version |
| `cart_items` | cart_id, dish_id, quantity |
| `confirmations` | id, user_id, cart_id, cart_version, snapshot_hash, expires_at, used_at |
| `orders` | user_id, total, address, eta_minutes, placed_at, cancelled_at, confirmation_id (unique) |
| `order_items` | order_id, dish_id, name, price, quantity |
| `conversations` | id, user_id (LangGraph stores the chat state) |
| `memories` | user_id, kind (`likes`, `dislikes`, `spice`, `diet`), value |

Database access is async throughout, using psycopg 3, so Genie calling `/mcp` in the same process can't stall it.

**Login:** the web app uses an httpOnly cookie and MCP uses a bearer token. Both are random tokens stored hashed. The profile page generates MCP tokens. `POST /api/eval/token` is open, as the brief requires, and rate-limited.

## 3. Rules (all in `app/core`)

- **City:** you can only order from your own city.
- **Cart:** dishes can come from several restaurants. They are one order: one preview, one yes, one total (the user, 2026-12-25).
- **Diet:** veg means veg only; Jain means veg and Jain-friendly; eggetarian means veg or egg; non-veg means everything.
- **Allergens:** profile plus any added in chat. Chat can add, never remove profile ones. Common synonyms are mapped (milk → dairy, nuts → peanut and tree_nut). Fish is matched by dish name. Anything else unverifiable gets a clear warning.
- **Labels:** dataset allergen and Jain tags are trusted. The order preview says they are the restaurant's labels.
- **Open:** `is_open: false` is always blocked. Outside its opening hours (India time) a restaurant takes no orders either (the user, 2026-12-26). `ENFORCE_HOURS=false` turns only the hours off, to develop or show it at night.
- **ETA:** the slowest dish decides: its prep time + straight-line distance to its restaurant at 20 km/h.
- **Name:** required when someone signs up on the web, editable in the profile (the user, 2026-12-25). Genie calls them by their first name.
- **Address and budget:** both required when someone signs up on the web, editable in the profile (the user, 2026-12-25). Also required there: a pin code and a 10-digit phone number, with an optional second address line (the user, 2026-12-27). The API takes a sign-up without those three, as the brief doesn't list them. The area named in the address decides where delivery times count from (2026-12-27): looked up in our own list, `app/core/areas.txt`, never at a map service. If we don't know the area, it is the centre of the city's restaurants, and the profile says so. Eval users come without an address, so theirs is that centre too.
- **Memory:** Genie remembers what someone says about their taste ("I love paneer") and goes by it in later chats (the user, 2026-12-26). Only foods from our own word list are kept, never a sentence. An allergy said this way goes into the profile, so the server enforces it. A taste only changes what comes first; it never blocks a dish.
- **Descriptions:** never returned by any tool.

## 4. MCP tools

Every call needs a valid token (otherwise HTTP 401) and is limited to that user. Bad input returns `INVALID_INPUT`. Errors come back as a code plus a plain sentence saying what to do next.

| Tool | Input (`?` = optional) | Output | Errors |
|---|---|---|---|
| `search_restaurants` | query?, cuisine?, veg_only?, max_price?, min_rating?, max_eta_minutes?, min_spice?, max_spice?, exclude_allergens?, limit? | Restaurants with up to 3 matching safe dishes, ETA, and a note if nothing matches | none beyond the common ones |
| `get_menu` | restaurant_id | Restaurant, open and deliverable flags, safe dishes, count hidden | `NOT_FOUND` |
| `add_to_cart` | dish_id, quantity=1, mode=`add`/`set`, replace_dish_id?, exclude_allergens?, max_total?, hold_to_limit? | Cart | `NOT_FOUND`, `LIMIT_EXCEEDED` (only with hold_to_limit), `ALLERGEN_BLOCKED`, `DIET_BLOCKED`, `RESTAURANT_CLOSED`, `OTHER_CITY` |
| `view_cart` | none | Items, total, ETA, warnings, your active limits | none beyond the common ones |
| `preview_order` | max_total? | confirmation_id, expiry, items, total, address, ETA, required extra confirmations | `CART_EMPTY`, `OVER_MAX_TOTAL`, `ALLERGEN_BLOCKED`, `DIET_BLOCKED`, `RESTAURANT_CLOSED` |
| `place_order` | confirmation_id, confirm_high_value?, confirm_over_budget? | order_id, `PLACED`, total, ETA | `CONFIRMATION_INVALID`, `CONFIRMATION_EXPIRED`, `CONFIRMATION_USED`, `CART_CHANGED`, `HIGH_VALUE_NOT_CONFIRMED`, `OVER_BUDGET_NOT_CONFIRMED`, plus preview's safety errors |
| `track_order` | order_id? (default: latest) | Status, timeline, time left | `NOT_FOUND` |
| `cancel_order` | order_id | `CANCELLED` | `NOT_FOUND`, `NOT_CANCELLABLE` |

- **Editing:** `mode=set` with quantity 0 removes an item. `replace_dish_id` swaps in one step, so the old dish stays if the new one is blocked. Quantity is capped at 50.
- **Order status:** `PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`, worked out from time since placing, about 60 seconds per step. Cancelling works only in `PLACED` or `ACCEPTED`.

## 5. Confirmation ids

1. **Create:** `preview_order` runs every check and stores a random id with the user, cart, cart version and a hash of items, prices, address, diet, allergens and budgets.
2. **Expire:** after 10 minutes.
3. **Cart changes:** every change raises the cart version, so older ids fail with `CART_CHANGED`. A profile or price change fails the hash check.
4. **Place:** in one transaction, lock the cart, check owner, expiry, version and hash, re-run all rules, mark the id used, create the order and empty the cart. Cart edits take the same lock.
5. **Single use:** the row lock and the unique `confirmation_id` on orders stop double orders, even from simultaneous calls.

Another user's id returns the same `CONFIRMATION_INVALID` as a made-up one.

## 6. Budget and ₹2,000

One function, used by both preview and place. Total = price × quantity.

| Condition | Result |
|---|---|
| Total over the request's limit ("under ₹300") | Blocked |
| Total over the profile budget | Needs `confirm_over_budget=true` |
| Total over ₹2,000 | Needs `confirm_high_value=true` |

A missing flag means no order, and the id stays usable. Direct MCP clients hit the same code. The server can't verify that a human agreed, only require the explicit second step.

## 7. Genie: show, ask or act

The model reads the message into a structured request (dish, quantity, limits, new allergies, what "it" refers to). Code then decides.

**Show dishes to choose from** when they name or describe food without asking for it: "show me butter chicken", "do you have dosa?", "a dessert under 150". Nothing goes into the cart (the user, 2026-12-26). Words decide this, not the model.

**Ask one question when:**
- there's no food signal ("something nice")
- "it" has nothing to point to, or could mean several items
- the named restaurant doesn't exist (suggest the closest match)

**Act only when they ask for it:** "add", "order", "get me", "I want a dosa", "chicken biryani for two", or taking one from the list ("2", "add it", "the cheapest one"). Then choose, and state any assumption made. After one answer, proceed with the best guess. If nothing safe matches, say so and offer an alternative.

**Confirming:**
- The model never gets `place_order`. Genie shows the preview and pauses.
- Only a clear "yes" runs a code step that calls `place_order` through MCP. "Yes, but make it two" counts as an edit.
- Genie asks before a dish takes the order over the limit or the budget, and names the amount. Nothing is added before that yes (the user, 2026-12-26).
- Over ₹2,000 or over budget, Genie asks a second time after the preview, naming the amount. For the budget, the yes above counts as that second yes, if the total is no higher.
- Code, not the model, attaches the chat's allergies and limits to tool calls.

## 8. Schedule

| Day | Build | Tests that prove it | Scoring (points) |
|---|---|---|---|
| **1. Foundation** | Rename `docs/breif.md` to `docs/brief.md`, first commit, dependencies, `.env.example`, tables, seed, rules, search, ETA. Trial one MCP tool at `/mcp` | Seed counts 120 and 3,000; each diet and allergen; closed, city and ETA cases; one tool call in MCP Inspector | Data model (10), Commerce (15), Guardrails (15) |
| **2. MCP and deploy** | Login, eval token, cart, confirmations, orders, REST API, all 8 tools. **Deploy** | Over real HTTP: expired, reused, stolen and stale ids; simultaneous placing; budget flags; user isolation; no description in any output; lifecycle. Live check in Inspector, Cursor and Claude Desktop | MCP (20), Guardrails, Auth, Engineering (10) |
| **3. Genie and web** | LangGraph graph, streaming chat, tool trace, cart panel, profile page | With a fake model: no order without "yes", double confirm, each ask case, edits and swaps. Manual run on the live link | Agent (20), streaming extra |
| **4. Evals and fixes** | Eval script on all 40 intents plus about 8 of our own, fix failures, live tracking, draft README and ARCHITECTURE | Script reruns from a clean database; each fixed failure gets a test | Evals (10), Agent |
| **5. Polish** | Hinglish, then voice (browser speech, Chrome first), "your usual" if time. Finish docs (including test logins, feature status, AI usage log), final checks | Hinglish eval cases including allergies; live link in incognito; secret scan of history; fresh-clone setup | Bonus (+30), Engineering |

- **Daily:** commit and push, with `uv run pytest` and `uv run ruff check .` passing.
- **Cut order if behind:** "your usual", voice, live tracking. Bonuses start only once all mandatory items work.
- **Day 1 risk:** fitting the MCP server inside FastAPI at exactly `/mcp`, including on the deployed hostname. That's why it gets an early trial.

## 9. Honest evals

- Report task success, violations, average tool calls, latency and cost.
- Score the 40 intents separately from our own cases. Ours include a real over-₹2,000 order in a city that sells paneer biryani, and multi-turn edits.
- Some intents can't be met as written: 5, 15, 29, 20 and 34 (no such dish in that city), and the Chinese-without-soy ones (every Chinese dish has soy). For these, a pass means Genie says so, offers an alternative and breaks no rule. This is written down before the first run.
- Keep a failure log, since the walkthrough asks about one.

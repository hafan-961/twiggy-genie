# Twiggy Genie

Order food from any AI assistant over MCP. A food-ordering API, an MCP server at `/mcp`, and
Genie, a web chat agent that uses the same tools.

## Try it live

https://twiggy-genie-xp1e.onrender.com

| Test login | |
|---|---|
| Email | `judges@gmail.com` |
| Password | `12345678` |

The account is in Bengaluru, eats everything and is allergic to shellfish, so Twiggy never offers it a dish
with shellfish. Everyone who tests shares its cart, so sign up for your own account if someone else is testing too.
Nearly all restaurants are closed from 11 pm to 10 am, India time.

## Run it locally

Needs [uv](https://docs.astral.sh/uv/), Node.js 22 or newer, and a local PostgreSQL install (for
`pg_ctl`).

```bash
uv sync
./scripts/dev_db.sh start          # private Postgres on port 5433
uv run alembic upgrade head
uv run python -m app.db.seed       # 120 restaurants, 3,000 dishes
(cd frontend && npm ci && npm run build)   # the web app, served by the server below
uv run uvicorn app.main:app --port 8010    # open http://localhost:8010
```

Genie needs a model key in `.env` or `.env.local`: `GEMINI_API_KEY`, from Google AI Studio. Add
`GROQ_API_KEY`, from console.groq.com, and Genie keeps working when Google is slow or down. Both
have free plans. Without any key there is no chat, and the web app can't order either, as its bill goes
through Genie. The REST API, the MCP server and browsing work without one.

While editing the web app, `npm run dev` in `frontend/` reloads it and forwards `/api` to port 8010.

Settings are listed in [.env.example](.env.example); the defaults work locally.

**At night there is little to order:** restaurants keep their opening hours, India time, and most of
them close at 11 pm and open at 10 am. Put `ENFORCE_HOURS=false` in `.env` to order at any hour.

To use Neon instead, run `neon init`: it writes the connection string to `.env.local`, which the
app reads. To go back to the local database for one command, prefix it with
`DATABASE_URL=postgresql+psycopg://twiggy@127.0.0.1:5433/twiggy`.

## Google, Facebook and X

Email and password work without any of this. Each of the three shows up on the login page once both
its keys are set, in `.env` or in the Render dashboard.

| | Where to make the app | Keys |
|---|---|---|
| Google | [Google Cloud console](https://console.cloud.google.com/auth/clients), a "Web application" client | `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` |
| Facebook | [Meta for Developers](https://developers.facebook.com/apps), with Facebook Login and the `email` permission | `FACEBOOK_CLIENT_ID` (App ID), `FACEBOOK_CLIENT_SECRET` (App secret) |
| X | [X developer console](https://console.x.com), user authentication as a "Web App", with email requested | `X_CLIENT_ID`, `X_CLIENT_SECRET` (OAuth 2.0) |

The callback address is `PUBLIC_URL` followed by `/api/auth/google/callback`, `/api/auth/facebook/callback`
or `/api/auth/x/callback`. It has to match exactly what you fill in there.

- X doesn't accept `localhost`. To try it on your own computer, set `PUBLIC_URL=http://127.0.0.1:8010` and
  open the page at that address.
- X charges for its API: about $0.01 for each login, from credit bought beforehand.

Someone who is new is asked what they eat before they get an account. X and Facebook don't always share an
email, and none is needed: what counts is the provider's own id for a person. If the email already has an
account with a password, that password is asked once to connect the two.

## Get a test token

```bash
curl -s -X POST http://localhost:8010/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

This creates a fresh user with that profile and returns `{"token": "..."}`. Use it as the MCP
bearer token. `diet` is `veg`, `jain`, `eggetarian` or `nonveg`; `budget` is optional.

## Connect an MCP client

Endpoint (Streamable HTTP), with the header `Authorization: Bearer <token>`:

- Live: `https://twiggy-genie-xp1e.onrender.com/mcp`
- On your own computer: `http://localhost:8010/mcp`, as in the examples below

A token only works on the server that made it. For the live one, send the request above to
`https://twiggy-genie-xp1e.onrender.com/api/eval/token`, or copy one from your profile in the web app.

**MCP Inspector**

```bash
npx @modelcontextprotocol/inspector --cli http://localhost:8010/mcp --transport http \
  --header "Authorization: Bearer $TOKEN" --method tools/list
```

**Cursor** (`~/.cursor/mcp.json`)

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "http://localhost:8010/mcp",
      "headers": { "Authorization": "Bearer PASTE_TOKEN" }
    }
  }
}
```

**Claude Desktop** (`claude_desktop_config.json`), through the `mcp-remote` bridge:

```json
{
  "mcpServers": {
    "twiggy": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "http://localhost:8010/mcp",
               "--header", "Authorization:${AUTH_HEADER}"],
      "env": { "AUTH_HEADER": "Bearer PASTE_TOKEN" }
    }
  }
}
```

## MCP tools

| Tool | What it does |
|---|---|
| `search_restaurants` | Restaurants and dishes in your city, filtered by cuisine, price, rating, ETA, spice. If nothing matches, it says why and lists the closest dishes you can have |
| `get_menu` | One restaurant's menu |
| `add_to_cart` | Add, set, remove (`mode=set`, `quantity=0`) or swap (`replace_dish_id`). Dishes can come from several restaurants. `hold_to_limit=true` refuses what would go over the user's limit or budget |
| `view_cart` | Items, total and the limits that apply to you |
| `preview_order` | Checks the cart and returns a confirmation id, valid 10 minutes |
| `place_order` | Needs that id |
| `track_order` | Status (simulated, about a minute per step), timeline and dishes of your latest order. `usual=true` shows the one you place most often |
| `cancel_order` | While `PLACED` or `ACCEPTED` |

## Safety rules

Enforced in [app/core](app/core), so they apply to any client, not only Genie.

- Dishes with your allergens, or that break your diet, are hidden and refused.
- Closed restaurants and other cities can't be ordered from. That includes a restaurant outside its
  opening hours (India time), unless `ENFORCE_HOURS=false`.
- `place_order` needs an unused, unexpired id for your own unchanged cart.
- Over Rs 2,000 it also needs `confirm_high_value=true`; over your budget,
  `confirm_over_budget=true`. The server can't verify that a person said yes, only require the
  extra step.
- A limit given for an order ("under 300") is never exceeded. Only the user can replace it.
- Restaurant descriptions are never returned: some contain prompt injections.
- Allergen data is the dataset's labelling. There are no labels for fish or sesame, so the server
  warns instead of claiming a dish is free of them.

## Genie, the web agent

Open the web page and log in, or create an account: with an email and a password, or with Google, Facebook
or X. The email isn't checked, so nothing has to be confirmed first. Say your name and what you eat, then
ask for food or tap a suggestion. Genie works only through the MCP tools, over this service's own `/mcp`, with your login
token.

The model reads each message and picks dishes. Code (a LangGraph graph in
[app/agent/graph.py](app/agent/graph.py)) decides the rest:

- "Show me butter chicken" lists every place that has it, cheapest first, and puts nothing in your
  cart. Only words that ask for food do: "add", "order", "get me", "I want a dosa". Or take one from the
  list: "2", "the fastest one", "add it". You can ask about the dishes first: "is the second one spicy?"
- It asks one question when a request is unclear, then gets on with it. If you only say "I'm hungry",
  the question comes with three well rated dishes that suit you.
- It remembers what you say you like: "I love paneer", "I hate mushrooms", "I'm vegetarian". That counts
  in later chats too, and Genie says so. An allergy goes into your profile. Ask "what do you know about
  me?", say "forget that", or delete it in the profile.
- The model is never given `preview_order`, `place_order` or `cancel_order`.
- Only a clear "yes" to the preview just shown places an order. Over budget or over Rs 2,000 needs
  a second "yes".
- One order can have dishes from several restaurants: "a masala dosa and a gulab jamun" gets one
  preview, one total and one "yes".
- Allergies, price limits and a request for vegetarian or Jain food typed in chat are applied by
  code to every search and dish added. Code also spots plainly stated allergies and price limits
  itself, in case the model misses them.
- Asking for chicken after asking for vegetarian food takes a "yes" first. The diet in your profile
  can't be lifted in chat.
- If nothing fits, it says why ("it doesn't fit your Jain diet") and lists dishes you can have, with
  prices. If even those are over your limit, it says that too. Answer "2", or name one. Code writes
  these lists and menus, so every dish in them is real.

The bill next to the chat (at the bottom on a phone) is your cart, then the confirmation, then the live
status of your order, which the chat tells too. Its buttons send "checkout", "yes" and "no" to Genie, so
they pass the same checks as typing.

An order takes two model calls at most: one to read the message and one to choose a dish. Code searches in
between. Plain requests need none: "add butter chicken from Dosa Co and Chaat House", "menu of Dosa Co",
"something spicy under 300", "make it two", "checkout" and "yes" are read by code
([plainly.py](app/agent/plainly.py)), so they also work when every free model has run out. If a model fails, Genie asks the next one in
`GENIE_MODELS`. If it says nothing for 1.5 seconds, Genie asks it again and the next one too, and
uses the first answer.

How it all fits together, and why, is in [ARCHITECTURE.md](ARCHITECTURE.md).

## Evals

Start the server with `ENFORCE_HOURS=false`, so that the result doesn't depend on the time of day. Then:

```bash
uv run python -m evals.run --url http://localhost:8010   # about 15 minutes on a free Gemini key
```

This plays the 40 sample intents, and 33 conversations of our own, as new users. A case passes if the
cart, the orders and the reply are right after every message, and no allergy, diet, budget or
confirmation rule was broken. It checks against the dataset, not with the app's own rules, so a bug
in those can't hide itself.

The last full run, on 2026-12-27:

| | Sample intents | Our own cases |
|---|---|---|
| Task success | 40 of 40 | 32 of 33 |
| Constraint violations | 0 | 0 |
| Average tool calls per case | 3.8 | 7.7 |
| Median reply time | 1.1 s | 1.1 s |
| 9 in 10 replies within | 2.0 s | 2.0 s |
| Slowest reply | 2.4 s | 3.1 s |
| Average model cost per case | $0.0002 | $0.0007 |

- Not every intent should end in an order straight away. For 16 of the 40 nothing in the dataset fits,
  so Genie has to say so and suggest a dish this user can have. For 7 it has to ask a question. 12
  describe food without asking for it ("a dessert under 150"), so it has to list dishes that all fit,
  and order the one the user takes.
- We write the pass rules ourselves. Each one that changed after the first run is listed with its reason
  at the end of [failures.md](evals/failures.md).
- The one failure, `nothing-twice`, expected "Menu" to leave out dishes already shown. Genie now shows the
  whole menu on purpose, so we changed that rule after the run. The case passed when we reran it alone.
- The first full run passed 36 of 40, with a median reply of 5.1 s and a slowest of 21.2 s.
- We also played 10 of the cases with Google switched off, so that Groq answered alone: 8 passed. One
  changed the cart on a price question, which code now prevents. One took an extra question.
- Reply times are for replies that used a model, and include waiting for Google's free service. Genie
  answers many plain requests without one. The cost is at its paid prices, for the
  answers Genie used. In an earlier run it sent about 1.5 requests for each of them, so a paid bill may
  be higher.

Every case is in [results.md](evals/results.md), and every message in
[results.json](evals/results.json). What went wrong, why, and what we changed is in
[failures.md](evals/failures.md).

## Tests

```bash
./scripts/dev_db.sh start
uv run pytest
uv run ruff check .
```

## Feature status

| Feature | Status |
|---|---|
| Auth and profiles, commerce API, MCP server, guardrails | Done |
| Login with Google, Facebook and X | Written, and tested against stand-ins for the three. Shown once their keys are set |
| Genie web agent: streaming chat, dish cards, tool trace, live bill, login page, profile | Done |
| Talking with Genie: tap Talk once, then just speak. Whisper (Groq) listens, a human voice from Sarvam (or Deepgram) answers, and you can interrupt. Without their keys, or when a free limit is used up, the browser's own speech takes over | Done |
| Bonus G1: replies flow in word by word. Each tool call shows live, in plain words, with its result, its time and whether AI was used | Done |
| Backup models for Genie | Done: two models on Groq and three more from Google. Two free ones on OpenRouter come last |
| Live order tracking in the chat and on the bill | Done |
| Evals | Done: [results](#evals) |
| Preference memory (bonus G2) | Done: Genie asks "Your usual from Tadka Cafe 73 (1 x Butter Chicken, Rs 341)?", and puts dishes you order often first. Past orders with "Order again" are in the profile. Also "order my usual", "same as last time", and what you say you like, don't like or can't eat. It counts in later chats, and you can see and delete it in your profile |
| Hinglish | Done, also in Hindi letters. Genie answers in the language of the message. Allergies, price limits, yes and no are understood in code too, not only by the model |
| Voice ordering | Done, with the browser's own speech: tap the microphone, speak, and Genie reads its reply aloud. Tested in Chrome with a simulated microphone. Safari and Edge offer the same speech feature but are not tested, and Firefox shows no microphone |
| Group orders | Done: "Order with friends" at the cart gives a link. Friends need no account: they type a first name and add dishes. The host's diet, allergies and limit count for what friends add, everyone sees who added what, and only the host can review and place the order. The link lasts 6 hours |
| Suggestions by time of day and weather | Done: the start screen and Genie put dishes first that suit the hour and the weather in your city, and say why ("It's raining in Mumbai"). "Breakfast ideas" and "barish mein kya khau?" work too. It only changes the order: diet, allergies, limits and dislikes always count. Weather data by [Open-Meteo.com](https://open-meteo.com/) (CC BY 4.0); `WEATHER=false` switches it off |
| Deployment | Live at https://twiggy-genie-xp1e.onrender.com (config in [render.yaml](render.yaml)) |

## AI usage log

- Claude Code (Claude Sonnet 5.6): dataset analysis, planning, and writing the backend, MCP
  server, Genie, the web app and tests.
- Claude Code (Claude Opus 5.6): trying Genie on the real model and fixing what that showed, the
  evals, live order tracking, faster replies, backup models, Hinglish, voice, "my usual", the
  redesign of the web app, the login page, login with Google, Facebook and X, orders from several
  restaurants, what Genie remembers, and ARCHITECTURE.md. Two subagents built group orders and the
  suggestions by time and weather; a main agent reviewed, merged and tested them.
- Genie itself runs on Google's `gemini-3.1-flash-lite`. Its backups are OpenAI's `gpt-oss-120b` and
  `gpt-oss-20b`, running on Groq, and Google's `gemini-3.5-flash-lite`, `gemini-3-flash-preview` and
  `gemini-4-helium`.

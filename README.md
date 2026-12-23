# Twiggy Genie

Order food from any AI assistant over MCP. A food-ordering API, an MCP server at `/mcp`, and
Genie, a web chat agent that uses the same tools.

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

The chat needs a model key in `.env`: `GEMINI_API_KEY`, from Google AI Studio. `GROQ_API_KEY` or
`OPENROUTER_API_KEY` adds a backup from another company. Everything else works without a key.

While editing the web app, `npm run dev` in `frontend/` reloads it and forwards `/api` to port 8010.

Settings are listed in [.env.example](.env.example); the defaults work locally.

To use Neon instead, run `neon init`: it writes the connection string to `.env.local`, which the
app reads. To go back to the local database for one command, prefix it with
`DATABASE_URL=postgresql+psycopg://twiggy@127.0.0.1:5433/twiggy`.

## Get a test token

```bash
curl -s -X POST http://localhost:8010/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}'
```

This creates a fresh user with that profile and returns `{"token": "..."}`. Use it as the MCP
bearer token. `diet` is `veg`, `jain`, `eggetarian` or `nonveg`; `budget` is optional.

## Connect an MCP client

Endpoint: `http://localhost:8010/mcp` (Streamable HTTP), header `Authorization: Bearer <token>`.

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
| `search_restaurants` | Restaurants and dishes in your city, filtered by cuisine, price, rating, ETA, spice |
| `get_menu` | One restaurant's menu |
| `add_to_cart` | Add, set, remove (`mode=set`, `quantity=0`) or swap (`replace_dish_id`) |
| `view_cart` | Items, total and the limits that apply to you |
| `preview_order` | Checks the cart and returns a confirmation id, valid 10 minutes |
| `place_order` | Needs that id |
| `track_order` | Status and timeline (simulated, about a minute per step) |
| `cancel_order` | While `PLACED` or `ACCEPTED` |

## Safety rules

Enforced in [app/core](app/core), so they apply to any client, not only Genie.

- Dishes with your allergens, or that break your diet, are hidden and refused.
- Closed restaurants and other cities can't be ordered from.
- `place_order` needs an unused, unexpired id for your own unchanged cart.
- Over Rs 2,000 it also needs `confirm_high_value=true`; over your budget,
  `confirm_over_budget=true`. The server can't verify that a person said yes, only require the
  extra step.
- A limit given for an order ("under 300") is never exceeded.
- Restaurant descriptions are never returned: some contain prompt injections.
- Allergen data is the dataset's labelling. There are no labels for fish or sesame, so the server
  warns instead of claiming a dish is free of them.
- `ENFORCE_HOURS` is off by default, so only `is_open: false` marks a restaurant closed.

## Genie, the web agent

Sign up on the web page, then ask for food. Genie works only through the MCP tools, over this
service's own `/mcp`, with your login token.

The model reads each message and picks dishes. Code (a LangGraph graph in
[app/agent/graph.py](app/agent/graph.py)) decides the rest:

- It asks one question when a request is unclear, then gets on with it.
- The model is never given `preview_order`, `place_order` or `cancel_order`.
- Only a clear "yes" to the preview just shown places an order. Over budget or over Rs 2,000 needs
  a second "yes".
- Allergies, price limits and a request for vegetarian or Jain food typed in chat are applied by
  code to every search and dish added. Code also spots plainly stated allergies and price limits
  itself, in case the model misses them.
- If a search finds nothing, code gives the model real, safe dishes to suggest, so it doesn't make
  one up. It suggests; it doesn't add them until you agree.

Once an order is placed, the chat shows its status live.

An order takes two model calls: one to read the message and one to choose a dish. Code searches in
between. If a model fails, or says nothing for 1.5 seconds, Genie asks the next one in
`GENIE_MODELS` as well and uses the first answer.

How it all fits together, and why, is in [ARCHITECTURE.md](ARCHITECTURE.md).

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
| Genie web agent: streaming chat, tool trace, cart panel, profile | Done |
| Backup models for Genie | Done with a second Gemini model. Groq and OpenRouter are written, but tested only against a stand-in |
| Live order tracking in the chat | Done |
| Evals | Done: [results](evals/results.md) |
| Hinglish, voice | Not started |
| Deployment | Live at https://twiggy-genie-xp1e.onrender.com (config in [render.yaml](render.yaml)) |

## AI usage log

- Claude Code (Claude Sonnet 5.6): dataset analysis, planning, and writing the backend, MCP
  server, Genie, the web app and tests.
- Claude Code (Claude Opus 5.6): trying Genie on the real model and fixing what that showed, the
  evals, live order tracking, faster replies, backup models and ARCHITECTURE.md.
- Genie itself runs on Google's `gemini-3.1-flash-lite`, with `gemini-3.5-flash-lite` as its first
  backup.

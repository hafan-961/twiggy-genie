# Architecture

One FastAPI service serves everything: the REST API, the MCP server at `/mcp`, the Genie chat and
the built React app. Data is in Postgres (Neon in production).

```
Browser ──────────► /api/* ──────────────────────────┐
   │                                                 │
   └──► /api/chat ──► Genie (LangGraph) ──HTTP──► /mcp ──► app/core ──► Postgres
                        │                            ▲    (all rules)
                        └──► Gemini, or a backup     │
                                                     │
Claude, Cursor, MCP Inspector ───────────────────────┘
```

- **[app/core](app/core)** holds every business rule. The REST API and the MCP tools are thin
  wrappers around it, so a rule can't hold in one and be missing in the other.
- **Genie is an ordinary MCP client.** It calls this service's own `/mcp` with the user's token and
  has no other way to reach the data. Whatever protects Claude's users protects Genie's.

## From a message to an order

1. The browser posts a message to `/api/chat`, which streams events back: tool calls, text, dishes
   to show as cards, cart changes, a new order.
2. The model turns the message into a structured request (dishes, quantity, limits, new allergies).
3. Code decides whether to ask a question or act.
4. To act, code searches for what was asked, through the MCP tools. The model then picks a dish and
   says why, in one answer. It can search again if nothing fits. Code attaches the allergies and
   limits from the chat to each call, and may refuse one.
5. When the cart has changed, code calls `preview_order`, shows the result and stops.
6. Only a plain "yes" in the next message makes code call `place_order`. Over ₹2,000 or over budget
   it asks once more, naming the amount. The buttons on the bill send the same words ("checkout",
   "yes", "no") down the same path, so a tap skips nothing.
7. The web app then follows `/api/orders/{id}/events` and shows each new status as it happens, on the
   bill and in the chat.

## Data model

| Table | Holds | Notes |
|---|---|---|
| `users` | Login, name, diet, allergens, city, address, default budget | The name is letters only. Code puts it in Genie's replies, so it is never part of the instructions to the model. Passwords are hashed with Argon2. Users from `/api/eval/token` have no email, and some from Facebook and X neither |
| `social_logins` | Who logs in with Google, Facebook or X | The provider's own id for a person, not their email: that can change hands. No access tokens are kept |
| `pending_logins` | Someone new from there, for 30 minutes | They become a user once they have said what they eat. Until then they can't order |
| `tokens` | Login and MCP tokens | Only a SHA-256 hash is stored, with an expiry |
| `restaurants`, `dishes` | The dataset, with its own ids | `description` is stored but never returned |
| `carts`, `cart_items` | One cart per user, from any number of restaurants | `version` goes up on every change. Also keeps allergies and the limit given for this order |
| `confirmations` | Ids from `preview_order` | User, cart version, a hash of what was shown, expiry, time used |
| `orders`, `order_items` | Placed orders, with names and prices at that time | `confirmation_id` is unique |
| `conversations` | Which user owns a chat | LangGraph keeps the chat's state in its own tables |

Every cart and order query is limited to the signed-in user. Someone else's order or confirmation
id gets the same answer as one that doesn't exist.

## Where each guarantee is enforced

| Guarantee | Enforced by |
|---|---|
| No dish with the user's allergens or against their diet | `block_reason` in [rules.py](app/core/rules.py): when searching, adding, previewing and placing |
| No order from a closed restaurant or another city | The same function |
| No order without a preview | `place_order` in [orders.py](app/core/orders.py) needs an unused, unexpired id that matches the user, the cart version and the hash |
| No double order | A row lock on the cart, and the unique `confirmation_id` |
| A second yes over ₹2,000 or over budget | `place_order` refuses without the matching flag |
| Hidden instructions in restaurant data do nothing | No tool or route returns a description, and Genie's model can't call `preview_order`, `place_order` or `cancel_order` |

## Decisions and trade-offs

**The confirmation id is checked in code, not by the prompt.** A model can be talked into skipping
a step, and we don't control the prompts of other assistants. The id proves that this user was
shown this exact cart. The server still can't prove that a person said yes. It can only make
skipping the preview impossible.

**Code decides when to ask; the model only reads.** Genie asks one question when nothing narrows
the choice ("something nice"), when "it" could mean several things, or when a named restaurant
doesn't exist. The first of these comes with the three best rated dishes that suit the user, so the
question has an easy answer. It also asks before it adds chicken after a request for vegetarian
food. Otherwise it acts and says what it assumed. This is predictable and can be tested without a
model, but a new kind of ambiguity needs a new rule.

**One order can hold dishes from several restaurants.** "A masala dosa and a gulab jamun" needs two,
because no restaurant sells both. There is still one preview, one yes and one total, so the ₹2,000
and budget checks see the whole amount. The time shown is that of the slowest dish. When Genie adds
to a cart, it looks first at the restaurants already in it. The cost is that an order has one status
and can only be cancelled as a whole, although in real life each restaurant would accept and cook
its own part.

**An order takes two model calls.** Waiting for the model is nearly all of a reply's time. Genie
used to take four calls: read, search, add, answer. Now code does the first search, and the model
sends its words along with its choice. Menus, "nothing fits" and picking from a list take one call or
none. The cost is more code in the graph, which has to guess the right first search.

**Backup models race the main one.** Google's free service sometimes refuses a request, and about
one in six gets stuck. If a model fails, [fallback.py](app/agent/fallback.py) asks the next one. If
it says nothing for 1.5 seconds, both are asked, because a second try at the same model is usually
quick. The first answer counts. A model that failed, or was silent three times in a row, goes to the
back of the queue for a minute. The first backup runs at another company, Groq, so a bad day at
Google doesn't stop Genie. Free limits are counted per model, so the later backups mostly help on a
day when the first ones are used up. The cost is about 1.5 requests for each answer. A backup may also
choose or word things differently, but it can't break a rule, because no rule depends on the model.

**The model speaks through a tool.** Its every answer is a tool call: `add_to_cart` with a sentence
for the user, or `reply`. So code sees the words before the user does, and sends back a reply that
claims a change the cart doesn't show. If the model leaves out one of several dishes without a word,
as a backup model did, code asks it for that one too. The cost is that text appears a sentence or two
at a time, not word by word.

**Dishes are sent twice, as data and as text.** The web app draws the data as cards. The text is the
numbered list that is read aloud after a spoken message. "Add" on a card goes straight to the REST
cart, so it's instant and takes no model call, and it passes the same rules in `app/core`. What was
said in the chat ("no peanuts", "under ₹300") goes along and counts there too. The cost is that Genie
only notices the tap when it looks at the cart for the next message.

**An empty search says why.** Hiding what a user can't eat is safe, but it looks like a small menu.
So when nothing matches, `search_restaurants` returns the reason ("There is butter chicken here, but
it doesn't fit your Jain diet") and the closest dishes this user can have. If none of those is within
their price or time either, it returns the ones just over it, marked as such. Any assistant can use
that. In Genie, code turns it into a numbered list with prices. A limit is lifted only if the user
takes one of the marked dishes, or says so in plain words ("no limit"). When the model wrote these
replies, it once offered a "Fish Curry" that no restaurant sells, and it often said only "not
available". The cost is that they are always in English, even in a Hinglish chat. See the
[failure log](evals/failures.md), 1 and 19.

**"My usual" is worked out, not stored.** Of your orders from the restaurant you use most, it is the
one you placed most often. The brief fixes the tool names, so `track_order` returns it instead of a
new tool. Genie then puts those dishes in the cart with `add_to_cart` like any others, so today's
diet and allergies apply and the order still needs a yes. It only counts whole orders, so it doesn't
learn finer tastes, such as liking everything spicy.

**One service, not three.** It's simpler to run and deploy. The cost is that they can't be scaled
separately, and that rate limits and the one-message-at-a-time lock live in memory. A second server
would need them moved to Postgres or Redis.

**Order status is worked out from the time since ordering.** There is no background worker to run
or restart. The live tracker checks every two seconds, which suits a demo but not thousands of open
orders.

**Search filters in Python, not SQL.** A city has about 500 dishes, so loading them is cheap and
leaves one copy of the rules. A much larger catalogue would need the filters in the query.

**The dataset's labels are trusted.** Previews say the allergen information is the restaurant's
own. Nothing is labelled for fish or sesame, so for those we hide dishes by name and warn that we
can't be sure.

**Opening hours are off for now.** With `ENFORCE_HOURS=true`, a restaurant takes no orders outside
them and the web app shows it greyed with its opening time. It is off while developing, because most
restaurants keep 10:00 to 23:00.

**`POST /api/eval/token` is open to anyone,** as the brief requires. It only creates a new, empty
user, and it's rate-limited.

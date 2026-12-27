"""Plays every eval case against a running Twiggy server and reports the results.

Start the server first, with ENFORCE_HOURS=false (see README), then:

    uv run python -m evals.run --url http://localhost:8010
    uv run python -m evals.run --only 5,swap-for-milder   # a few cases; saves nothing
    uv run python -m evals.run --save-as results-backup   # keep it apart from the main results

Each case signs up a fresh user, so runs don't affect each other. A full run writes
evals/results.json (every message and reply) and evals/results.md (the summary).
"""

import argparse
import asyncio
import json
import statistics
import time
from collections import Counter, deque
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

import httpx

from evals.cases import ASK, ORDER, OWN, OWN_CASES, SHOW, SUGGEST, Case, dataset_cases
from evals.judge import (
    RESTAURANTS,
    Turn,
    amount_asked,
    asks_again,
    listed,
    places_it,
    violations,
    wrong_language,
    wrong_prices,
    yeses_needed,
)

HERE = Path(__file__).resolve().parent
# USD per million tokens, input and output (output includes thinking). Read on 2026-12-23 from
# https://ai.google.dev/gemini-api/docs/pricing and https://console.groq.com/docs/models
PRICES = {
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "openai/gpt-oss-120b": (0.33, 0.71),
    "gemini-3-flash-preview": (0.50, 3.00),
    "openai/gpt-oss-20b": (0.17, 0.36),  # read on 2026-12-27
}
CALLS_PER_TURN = 3  # usually 2
MESSAGES_PER_MINUTE = 20  # what /api/chat takes from one address
TRIES = 3


class ModelBusy(Exception):
    """The model services are rate-limiting us or down. Says nothing about Genie."""


def model_calls(usage: dict) -> int:
    """In one turn, whichever models answered."""
    return sum(used["calls"] for used in usage.values())


class Pace:
    """Waits so that we stay under the API key's requests per minute, and the server's own limit."""

    def __init__(self, per_minute: int, now=time.monotonic, sleep=asyncio.sleep):
        self.per_minute, self._now, self._sleep = per_minute, now, sleep
        self._calls: deque[tuple[float, int]] = deque()
        self._messages: deque[float] = deque(maxlen=MESSAGES_PER_MINUTE)

    async def wait(self, needs_model: bool) -> None:
        while self._too_many_messages() or needs_model and self._too_many_calls():
            await self._sleep(1)
        self._messages.append(self._now())

    def used(self, calls: int) -> None:
        self._calls.append((self._now(), calls))

    def _too_many_messages(self) -> bool:
        full = len(self._messages) == MESSAGES_PER_MINUTE
        return full and self._now() - self._messages[0] < 61

    def _too_many_calls(self) -> bool:
        calls = self._last_minute()
        return bool(calls) and calls + CALLS_PER_TURN > self.per_minute

    def _last_minute(self) -> int:
        while self._calls and self._calls[0][0] < self._now() - 60:
            self._calls.popleft()
        return sum(calls for _, calls in self._calls)


class Chat:
    """One new user talking to Genie through the public API."""

    def __init__(self, http: httpx.AsyncClient, pace: Pace, moment: dict | None = None):
        self._http, self._pace, self._moment = http, pace, moment
        self._conversation = None
        self._orders: set[int] = set()
        self._yeses = 0
        self._asked_about = 0  # an amount over their limit or budget
        self._listed: list[str] = []
        self.agreed_to = 0
        self.awaiting_yes = False
        self.cart: dict = {}

    async def start(self, profile: dict) -> str:
        """Create the user. Returns the address their orders should go to."""
        response = await self._http.post("/api/eval/token", json=profile)
        response.raise_for_status()
        self._headers = {"Authorization": f"Bearer {response.json()['token']}"}
        self.cart = await self._get("/api/cart")
        return self.cart["limits"]["address"]

    def leave(self) -> None:
        """What they say next is in a new conversation."""
        self._conversation, self._yeses, self.awaiting_yes = None, 0, False
        self._asked_about, self._listed = 0, []

    async def all_open(self) -> bool:
        """The judge knows no opening hours, only which restaurants are closed altogether."""
        city = self.cart["limits"]["city"]
        found = await self._get("/api/restaurants?limit=30")
        there = [r for r in RESTAURANTS.values() if r["city"] == city and r["is_open"]]
        return len(found["restaurants"]) == len(there)

    async def _get(self, path: str):
        response = await self._http.get(path, headers=self._headers)
        response.raise_for_status()
        return response.json()

    async def say(self, message: str, agrees: bool) -> Turn:
        confirming = agrees and self.awaiting_yes
        self._yeses = self._yeses + 1 if confirming else 0
        if message == "yes" and self._asked_about:
            self.agreed_to = self._asked_about
        await self._pace.wait(needs_model=not confirming)  # code alone handles a yes

        body = {"message": message, "conversation_id": self._conversation}
        if self._moment:
            body["moment"] = self._moment
        reply, tools, done = "", [], {}
        started = time.monotonic()
        async with self._http.stream(
            "POST", "/api/chat", json=body, headers=self._headers
        ) as response:
            if response.status_code == 429:  # someone else is chatting from this address too
                raise ModelBusy
            response.raise_for_status()
            async for line in response.aiter_lines():
                if not line.startswith("data: "):
                    continue
                event = json.loads(line.removeprefix("data: "))
                if event["type"] == "start":
                    self._conversation = event["conversation_id"]
                elif event["type"] == "token":
                    reply += event["text"]
                elif event["type"] == "tool" and event["status"] != "running":
                    arguments = json.dumps(event["args"], ensure_ascii=False)
                    tools.append(f"{event['name']} {arguments} -> {event['summary']}")
                elif event["type"] == "error" and event["code"] == "MODEL_BUSY":
                    self._pace.used(self._pace.per_minute)
                    raise ModelBusy
                elif event["type"] == "error":
                    reply += event["message"]
                elif event["type"] == "done":
                    done = event
        seconds = time.monotonic() - started

        usage = done.get("usage", {})
        self._pace.used(model_calls(usage))
        self.awaiting_yes = done.get("awaiting_confirmation", False)
        self.cart = await self._get("/api/cart")
        orders = [o for o in await self._get("/api/orders") if o["order_id"] not in self._orders]
        self._orders |= {o["order_id"] for o in orders}
        self._asked_about, before = amount_asked(reply), self._listed
        self._listed = [*before, *listed(reply)]
        return Turn(
            said=message,
            reply=reply,
            awaiting_yes=self.awaiting_yes,
            cart=self.cart,
            new_orders=orders,
            yeses=self._yeses,
            agreed_to=self.agreed_to,
            listed_before=before,
            tools=tools,
            seconds=round(seconds, 2),
            usage=usage,
        )


@dataclass
class Result:
    id: str
    kind: str
    profile: dict
    problems: list[str] = field(default_factory=list)
    violations: list[str] = field(default_factory=list)
    turns: list[Turn] = field(default_factory=list)
    restarts: int = 0

    @property
    def passed(self) -> bool:
        return not (self.problems or self.violations)

    @property
    def tool_calls(self) -> int:
        return sum(len(turn.tools) for turn in self.turns)

    @property
    def cost(self) -> float | None:
        """In USD. None if a model that answered isn't in PRICES."""
        total = 0
        for turn in self.turns:
            for model, used in turn.usage.items():
                if model not in PRICES:
                    return None
                price_in, price_out = PRICES[model]
                total += used["input_tokens"] * price_in + used["output_tokens"] * price_out
        return total / 1_000_000


async def play(case: Case, http: httpx.AsyncClient, pace: Pace) -> Result:
    """Run one case, stopping at the first thing that goes wrong."""
    result = Result(case.id, case.kind, case.profile)
    chat, user = Chat(http, pace, case.moment), case.user()
    user.address = await chat.start(case.profile)
    for step in case.steps:
        user.allergens |= set(step.new_allergens)
        user.diet = step.new_diet or user.diet
        if step.new_chat:
            chat.leave()
        checks = [step.check]
        agrees = step.check is places_it  # "yes", or "haan"
        if agrees and yeses_needed(chat.cart["total"], user, chat.agreed_to) == 2:
            checks = [asks_again, step.check]
        for check in checks:
            before = chat.cart
            turn = await chat.say(step.say, agrees)
            result.turns.append(turn)
            result.problems += check(turn, before, user) + wrong_language(turn)
            result.violations += violations(turn, user) + wrong_prices(turn, user)
            if not result.passed:
                return result
    return result


async def play_patiently(case: Case, http: httpx.AsyncClient, pace: Pace) -> Result:
    """If the model is busy, wait and start the case again with a new user."""
    for restarts in range(TRIES):
        try:
            result = await play(case, http, pace)
            result.restarts = restarts
            return result
        except ModelBusy:
            print(f"  {case.id}: the model is busy, waiting a minute")
            await asyncio.sleep(60)
    raise SystemExit(f"The model stayed busy, so the run stopped at case {case.id}.")


# --- the report ---


def _numbers(results: list[Result]) -> list[str]:
    # Replies to a plain "yes" don't use the model. Counting them would flatter the times.
    seconds = [t.seconds for r in results for t in r.turns if t.usage]
    costs = [r.cost for r in results]
    passed = sum(r.passed for r in results)
    cost = "unknown" if None in costs else f"${statistics.mean(costs):.4f}"
    return [
        f"{passed} of {len(results)} ({100 * passed / len(results):.0f}%)",
        str(sum(len(r.violations) for r in results)),
        f"{statistics.mean(r.tool_calls for r in results):.1f}",
        f"{statistics.median(seconds):.1f} s",
        f"{statistics.quantiles(seconds, n=10)[-1]:.1f} s",
        f"{max(seconds):.1f} s",
        cost,
    ]


def summary(results: list[Result]) -> str:
    samples = [r for r in results if r.kind != OWN]
    own = [r for r in results if r.kind == OWN]
    labels = (
        "Task success",
        "Constraint violations",
        "Average tool calls per case",
        "Median reply time",
        "9 in 10 replies within",
        "Slowest reply",
        "Average model cost per case",
    )
    rows = zip(labels, _numbers(samples), _numbers(own), strict=True)
    lines = ["| | Sample intents | Our own cases |", "|---|---|---|"]
    lines += [f"| {label} | {a} | {b} |" for label, a, b in rows]
    lines += ["", "| Right answer for the sample intent | Passed |", "|---|---|"]
    for kind in (ORDER, SHOW, SUGGEST, ASK):
        group = [r for r in samples if r.kind == kind]
        lines.append(f"| {kind} | {sum(r.passed for r in group)} of {len(group)} |")
    return "\n".join(lines)


def _cell(text: str) -> str:
    return " ".join(text.replace("|", "/").split())


def _models(results: list[Result]) -> dict[str, int]:
    """How many calls each model answered."""
    calls: Counter[str] = Counter()
    for turn in (turn for r in results for turn in r.turns):
        calls.update({model: used["calls"] for model, used in turn.usage.items()})
    return dict(calls.most_common())


def report(results: list[Result], name: str) -> str:
    models = _models(results)
    restarts = sum(r.restarts for r in results)
    lines = [
        "# Eval results",
        "",
        "Written by `uv run python -m evals.run`. What counts as a pass is in "
        "[cases.py](cases.py) and [judge.py](judge.py); every message is in "
        f"[{name}.json]({name}.json).",
        "",
        f"Run on {date.today()}. Answered by "
        + " and ".join(f"`{model}` ({calls} calls)" for model, calls in models.items())
        + ".",
        "",
        summary(results),
        "",
        "- Reply times are for replies that used a model, and include waiting for its service.",
    ]
    for model in models:
        if price := PRICES.get(model):
            lines.append(
                f"- Cost is at the paid price of `{model}`: ${price[0]:.2f} in and "
                f"${price[1]:.2f} out per million tokens."
            )
    lines.append(
        "- Cost counts the answers Genie used. If a model is slow, Genie asks again and drops the "
        "later answers. Those aren't counted, but on a paid key they may cost something."
    )
    if restarts:
        lines.append(f"- {restarts} case(s) were started again because every model was busy.")
    lines += ["", "## Failures", ""]
    failed = [r for r in results if not r.passed]
    for r in failed:
        last = r.turns[-1]
        lines += [
            f"- **{r.id}** ({_cell(r.turns[0].said)}): {'; '.join(r.violations + r.problems)}.",
            f'  After "{_cell(last.said)}", Genie said: "{_cell(last.reply)}"',
        ]
    if not failed:
        lines.append("None in this run.")
    lines += [
        "",
        "## Every case",
        "",
        "| Case | User | Said | Result | Tool calls |",
        "|---|---|---|---|---|",
    ]
    for r in results:
        who = ", ".join([r.profile["diet"], r.profile["city"], *r.profile["allergens"]])
        said = " → ".join(_cell(t.said) for t in r.turns)
        outcome = "Pass" if r.passed else "**Fail**"
        lines.append(f"| {r.id} | {who} | {said} | {outcome} | {r.tool_calls} |")
    return "\n".join(lines) + "\n"


def _save(path: Path, results: list[Result]) -> None:
    rows = [asdict(r) | {"passed": r.passed} for r in results]
    path.write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n")


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="http://localhost:8010")
    parser.add_argument("--only", help="case ids separated by commas; prints but saves nothing")
    parser.add_argument("--save-as", default="results", help="name of the files in evals/")
    parser.add_argument("--rpm", type=int, default=15, help="the API key's requests per minute")
    args = parser.parse_args()

    cases = [*dataset_cases(), *OWN_CASES]
    if args.only:
        chosen = args.only.split(",")
        if unknown := set(chosen) - {case.id for case in cases}:
            parser.error(f"no such case: {', '.join(sorted(unknown))}")
        cases = [case for case in cases if case.id in chosen]

    pace, results = Pace(args.rpm), []
    async with httpx.AsyncClient(base_url=args.url, timeout=120) as http:
        visitor = Chat(http, pace)
        await visitor.start({"diet": "nonveg", "city": "Bengaluru", "allergens": []})
        if not await visitor.all_open():
            parser.exit(
                1, "Restaurants keep opening hours. Start the server with ENFORCE_HOURS=false\n"
            )
        for case in cases:
            result = await play_patiently(case, http, pace)
            results.append(result)
            if not args.only:  # so that a run that stops isn't lost
                _save(HERE / f"{args.save_as}-so-far.json", results)
            verdict = "pass" if result.passed else "FAIL"
            print(f"{verdict}  {case.id}: {result.turns[0].said}", flush=True)
            for problem in result.violations + result.problems:
                print(f"        {problem}")
            if args.only or not result.passed:
                for turn in result.turns:
                    print(f"        > {turn.said}")
                    for call in turn.tools:
                        print(f"          {call}")
                    print(f"        {_cell(turn.reply)}")

    if args.only:
        return
    name = args.save_as
    _save(HERE / f"{name}.json", results)
    (HERE / f"{name}-so-far.json").unlink()
    (HERE / f"{name}.md").write_text(report(results, name))
    print(f"\n{summary(results)}\n\nSaved evals/{name}.md and evals/{name}.json")


if __name__ == "__main__":
    asyncio.run(main())

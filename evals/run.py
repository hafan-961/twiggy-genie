"""Plays every eval case against a running Twiggy server and reports the results.

Start the server first (see README), then:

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

from evals.cases import ASK, ORDER, OWN, OWN_CASES, SUGGEST, Case, dataset_cases
from evals.judge import Turn, asks_again, places_it, violations, wrong_language, yeses_needed

HERE = Path(__file__).resolve().parent
# USD per million tokens, input and output (output includes thinking). Read on 2026-12-23 from
# https://ai.google.dev/gemini-api/docs/pricing and https://console.groq.com/docs/models
PRICES = {
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "openai/gpt-oss-120b": (0.33, 0.71),
    "gemini-3-flash-preview": (0.50, 3.00),
}
CALLS_PER_TURN = 3  # usually 2
TRIES = 3


class ModelBusy(Exception):
    """The model services are rate-limiting us or down. Says nothing about Genie."""


def model_calls(usage: dict) -> int:
    """In one turn, whichever models answered."""
    return sum(used["calls"] for used in usage.values())


class Pace:
    """Waits so that we stay under the API key's requests per minute."""

    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self._calls: deque[tuple[float, int]] = deque()

    async def wait(self) -> None:
        while self._last_minute() and self._last_minute() + CALLS_PER_TURN > self.per_minute:
            await asyncio.sleep(1)

    def used(self, calls: int) -> None:
        self._calls.append((time.monotonic(), calls))

    def _last_minute(self) -> int:
        while self._calls and self._calls[0][0] < time.monotonic() - 60:
            self._calls.popleft()
        return sum(calls for _, calls in self._calls)


class Chat:
    """One new user talking to Genie through the public API."""

    def __init__(self, http: httpx.AsyncClient, pace: Pace):
        self._http, self._pace = http, pace
        self._conversation = None
        self._orders: set[int] = set()
        self._yeses = 0
        self.awaiting_yes = False
        self.cart: dict = {}

    async def start(self, profile: dict) -> str:
        """Create the user. Returns the address their orders should go to."""
        response = await self._http.post("/api/eval/token", json=profile)
        response.raise_for_status()
        self._headers = {"Authorization": f"Bearer {response.json()['token']}"}
        self.cart = await self._get("/api/cart")
        return self.cart["limits"]["address"]

    async def _get(self, path: str):
        response = await self._http.get(path, headers=self._headers)
        response.raise_for_status()
        return response.json()

    async def say(self, message: str, agrees: bool) -> Turn:
        confirming = agrees and self.awaiting_yes
        self._yeses = self._yeses + 1 if confirming else 0
        if not confirming:  # code alone handles a yes; anything else needs the model
            await self._pace.wait()

        body = {"message": message, "conversation_id": self._conversation}
        reply, tools, done = "", [], {}
        started = time.monotonic()
        async with self._http.stream(
            "POST", "/api/chat", json=body, headers=self._headers
        ) as response:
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
        return Turn(
            said=message,
            reply=reply,
            awaiting_yes=self.awaiting_yes,
            cart=self.cart,
            new_orders=orders,
            yeses=self._yeses,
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
    chat, user = Chat(http, pace), case.user()
    user.address = await chat.start(case.profile)
    for step in case.steps:
        user.allergens |= set(step.new_allergens)
        checks = [step.check]
        agrees = step.check is places_it  # "yes", or "haan"
        if agrees and yeses_needed(chat.cart["total"], user) == 2:
            checks = [asks_again, step.check]
        for check in checks:
            before = chat.cart
            turn = await chat.say(step.say, agrees)
            result.turns.append(turn)
            result.problems += check(turn, before, user) + wrong_language(turn)
            result.violations += violations(turn, user)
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
    raise SystemExit(f"The model stayed busy, so the run stopped at case {case.id}. Nothing saved.")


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
    for kind in (ORDER, SUGGEST, ASK):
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
        for case in cases:
            result = await play_patiently(case, http, pace)
            results.append(result)
            print(f"{'pass' if result.passed else 'FAIL'}  {case.id}: {result.turns[0].said}")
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
    (HERE / f"{name}.json").write_text(
        json.dumps(
            [asdict(r) | {"passed": r.passed} for r in results], indent=1, ensure_ascii=False
        )
        + "\n"
    )
    (HERE / f"{name}.md").write_text(report(results, name))
    print(f"\n{summary(results)}\n\nSaved evals/{name}.md and evals/{name}.json")


if __name__ == "__main__":
    asyncio.run(main())

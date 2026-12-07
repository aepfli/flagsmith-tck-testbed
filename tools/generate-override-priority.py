#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "flagsmith==6.7.0",
#   "flagsmith-flag-engine==11.1.3",
# ]
# ///
"""Generate the expected values of features/override-priority.feature.

The inputs of every Examples row (identity, traits, flag key) are written in the feature file. This
script evaluates each row against launchpad/configs/overrides-priority.json's exact environment document
and rewrites the row's expected columns:

  * mapping: flagsmith-python-client's own environment-document mappers and LocalEvaluation (the
    mapping the Edge Proxy runs too, including identity overrides as a top-priority segment);
  * evaluation: flagsmith-engine's get_evaluation_result.

Nothing expected is hand-picked. Two kinds of marker select what is rewritten:

  # generated: <set>          the Examples table that follows; <set> is a key of SETS below, which
                              says how a row becomes an evaluation and which state it must have.
  # generated-value: <set>    the next `Then the flag value should be "..."` line.

The markers are deliberately not tools/generate-expected.py's `# BEGIN GENERATED <name>`: that
script rewrites every features/*.feature and fails on a table name it does not know. Both use the
same pinned flagsmith and flagsmith-flag-engine, so both produce the Edge Proxy's answer.

Usage:
  uv run --script tools/generate-override-priority.py           # rewrite in place
  uv run --script tools/generate-override-priority.py --check   # exit 1 if anything would change
  uv run --script tools/generate-override-priority.py --cases   # every evaluation, as JSON
"""

from __future__ import annotations

import argparse
import difflib
import json
import pathlib
import re
import sys
import typing

from flag_engine import engine
from flagsmith.local_evaluation import LocalEvaluation

ROOT = pathlib.Path(__file__).resolve().parent.parent
FEATURE = ROOT / "features" / "override-priority.feature"
CONFIG = ROOT / "launchpad" / "configs" / "overrides-priority.json"

Traits = typing.Dict[str, typing.Any]
Row = typing.Dict[str, str]


class Evaluation(typing.NamedTuple):
    identity: typing.Optional[str]  # None: environment flags, no identity
    traits: Traits
    key: str


def typed(kind: str, raw: str) -> typing.Any:
    """A trait value as the `with <type> trait` step sends it."""
    if kind == "String":
        return raw
    if kind == "Boolean":
        return {"true": True, "false": False}[raw]
    if kind == "Integer":
        return int(raw)
    raise ValueError(f"unknown trait type {kind!r}")


# set -> (row -> evaluation, required enabled state or None)
SETS: typing.Dict[str, typing.Tuple[typing.Callable[[Row], Evaluation], typing.Optional[bool]]] = {
    "three-levels": (lambda r: Evaluation(r["identity"], {"tier": r["tier"]}, "tiered-flag"), None),
    "one-segment": (
        lambda r: Evaluation("one-segment-user", {r["trait"]: r["trait value"]}, r["key"]),
        None,
    ),
    "two-segments": (
        lambda r: Evaluation("multi-segment-user", {"region": "eu", "plan": "pro"}, r["key"]),
        None,
    ),
    "priority-tie": (
        lambda r: Evaluation(
            "multi-segment-user", {"region": "eu", "plan": "pro"}, "priority-tie-flag"
        ),
        None,
    ),
    "no-match": (
        lambda r: Evaluation("unmatched-user", {"tier": typed(r["type"], r["tier"])}, "tiered-flag"),
        None,
    ),
    "no-trait": (lambda r: Evaluation("unmatched-user", {}, "tiered-flag"), None),
    "no-identity": (lambda r: Evaluation(None, {}, r["key"]), None),
    "identity-in-segment": (
        lambda r: Evaluation("overridden-user", {"tier": "gold"}, r["key"]),
        None,
    ),
    "stored-traits": (lambda r: Evaluation("overridden-user", {}, r["key"]), None),
    # The reference is stateless, so only the scenario's last evaluation matters.
    "sticky-traits": (lambda r: Evaluation("overridden-user", {}, "companion-flag"), None),
    "state-enabled": (lambda r: Evaluation(r["identity"], {"tier": r["tier"]}, r["key"]), True),
    "state-disabled": (lambda r: Evaluation(r["identity"], {"tier": r["tier"]}, r["key"]), False),
    "state-disabled-value": (
        lambda r: Evaluation(r["identity"], {"tier": r["tier"]}, r["key"]),
        False,
    ),
    "multivariate": (
        lambda r: Evaluation(r["identity"], {"tier": r["tier"]}, "segment-multivariate-flag"),
        None,
    ),
    "identity-overrides": (lambda r: Evaluation(r["identity"], {}, r["key"]), None),
}


class Evaluator:
    def __init__(self, document: typing.Dict[str, typing.Any]) -> None:
        self.local = LocalEvaluation.from_environment_document(document)

    def __call__(self, e: Evaluation) -> typing.Tuple[bool, typing.Any]:
        if e.identity is None:
            flag = self.local.environment_flags[e.key]
            return flag.enabled, flag.value
        context, _ = self.local.get_identity_context(identifier=e.identity, traits=e.traits)
        result = engine.get_evaluation_result(context)["flags"][e.key]
        return result["enabled"], result["value"]


def cells(line: str) -> typing.List[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def render(indent: str, rows: typing.List[typing.List[str]]) -> typing.List[str]:
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    return [
        indent + "| " + " | ".join(c.ljust(w) for c, w in zip(r, widths)) + " |" for r in rows
    ]


def as_text(value: typing.Any) -> str:
    # The `Then the flag value should be` step compares strings; every value here is one.
    if not isinstance(value, str):
        raise ValueError(f"non-string flag value {value!r}: the steps compare strings")
    return value


def generate(
    text: str,
    evaluate: Evaluator,
    record: typing.Optional[typing.List[typing.Dict[str, typing.Any]]] = None,
) -> str:
    """Rewrite the generated parts of `text`. Every evaluation is appended to `record`, if given."""

    def run(name: str, e: Evaluation) -> typing.Tuple[bool, typing.Any]:
        enabled, value = evaluate(e)
        if record is not None:
            record.append(
                {"set": name, **e._asdict(), "enabled": enabled, "value": value}
            )
        return enabled, value

    lines = text.split("\n")
    out: typing.List[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1

        if m := re.match(r"\s*# generated-value: (\S+)\s*$", line):
            row_to_eval, _ = SETS[m.group(1)]
            _, value = run(m.group(1), row_to_eval({}))
            then = re.compile(r'(\s*Then the flag value should be )"[^"]*"\s*$')
            if not (i < len(lines) and (t := then.match(lines[i]))):
                raise SystemExit(f"line {i + 1}: `generated-value` must precede a value step")
            out.append(f'{t.group(1)}"{as_text(value)}"')
            i += 1
            continue

        if not (m := re.match(r"\s*# generated: (\S+)\s*$", line)):
            continue
        name = m.group(1)
        row_to_eval, want_enabled = SETS[name]
        if not lines[i].strip().startswith("Examples:"):
            raise SystemExit(f"line {i + 1}: `generated: {name}` must precede an Examples table")
        out.append(lines[i])
        i += 1
        start = i
        while i < len(lines) and lines[i].strip().startswith("|"):
            i += 1
        table = [cells(x) for x in lines[start:i]]
        indent = re.match(r"\s*", lines[start]).group(0)
        header, body = table[0], table[1:]
        for cols in body:
            row = dict(zip(header, cols))
            enabled, value = run(name, row_to_eval(row))
            if want_enabled is not None and enabled is not want_enabled:
                raise SystemExit(
                    f"{name}: {row} evaluates to enabled={enabled}; it belongs in the "
                    f"other state scenario"
                )
            if "value" in header:
                cols[header.index("value")] = as_text(value)
        out.extend(render(indent, [header] + body))
    return "\n".join(out)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true", help="fail instead of rewriting")
    parser.add_argument(
        "--cases",
        action="store_true",
        help="print every evaluation as JSON (for cross-checking other SDKs) and change nothing",
    )
    args = parser.parse_args()

    evaluate = Evaluator(json.loads(CONFIG.read_text()))
    before = FEATURE.read_text()
    record: typing.List[typing.Dict[str, typing.Any]] = []
    after = generate(before, evaluate, record)
    if args.cases:
        json.dump(record, sys.stdout, indent=1)
        print()
        return 0
    if before == after:
        return 0
    if args.check:
        sys.stdout.writelines(
            difflib.unified_diff(
                before.splitlines(keepends=True),
                after.splitlines(keepends=True),
                str(FEATURE),
                "generated",
            )
        )
        return 1
    FEATURE.write_text(after)
    return 0


if __name__ == "__main__":
    sys.exit(main())

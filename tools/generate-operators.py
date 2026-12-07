#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "flagsmith==6.7.0",
#     "flagsmith-flag-engine==11.1.3",
# ]
# ///
"""Generate the expected values in features/operators.feature from the reference engine.

Same approach and pins as tools/generate-expected.py (the bucketing generator), kept separate so
neither has to know the other's tables. The rows -- trait type, trait value, and why the row is
there -- are chosen by hand below; the expected flag value never is. For each row this script

  1. loads launchpad/configs/operators.json, the document the scenarios start with,
  2. turns the row's (type, value) into the Python value the Edge Proxy's request model produces
     from the JSON a client sends: String -> str, Integer -> int, Float -> float, Boolean -> bool,
  3. evaluates the flag for the identity through the Flagsmith Python SDK in offline mode (the
     mapper and flag_engine the Edge Proxy runs), and
  4. rewrites the table between `# BEGIN GENERATED-OPERATORS <name>` and
     `# END GENERATED-OPERATORS <name>`.

The marker differs from the bucketing generator's `# BEGIN GENERATED <name>` on purpose: that
script rewrites every block it finds in features/*.feature and fails on names it does not know.

Rows tagged `integral-float` go into a separate `@integral-float` Examples block: they pass a Float
with an integral value (5.0) and expect it to stay distinct from Integer 5 all the way into the
engine. A runtime with a single number type (JavaScript), or a JSON encoder that writes 5.0 as 5
(Go's encoding/json), cannot express that, so a harness may exclude the tag and say so.

Usage (from the repo root):

    uv run tools/generate-operators.py                       # rewrite the tables
    uv run tools/generate-operators.py --check               # exit 1 if a table is stale
    uv run tools/generate-operators.py --matrix rows.json    # also dump every row as JSON
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from flagsmith import Flagsmith

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "launchpad" / "configs" / "operators.json"
FEATURE = ROOT / "features" / "operators.feature"
IDENTITY = "operators-user"
MARK = "GENERATED-OPERATORS"


class _DocumentHandler:
    def __init__(self, document: dict) -> None:
        self._document = document

    def get_environment(self) -> dict:
        return self._document


DOCUMENT = json.loads(CONFIG.read_text(encoding="utf-8"))
CLIENT = Flagsmith(offline_mode=True, offline_handler=_DocumentHandler(DOCUMENT))


def typed(kind: str, text: str) -> Any:
    """What the Edge Proxy's TraitModel (pydantic, Union[str, int, float, bool]) holds for the JSON
    a client sends for a trait of this type."""
    if kind == "String":
        return text
    if kind == "Integer":
        return int(text)
    if kind == "Float":
        return float(text)
    if kind == "Boolean":
        return {"true": True, "false": False}[text]
    raise ValueError(kind)


def evaluate(flag: str, traits: Optional[dict] = None, identity: str = IDENTITY) -> str:
    return str(CLIENT.get_identity_flags(identity, traits=traits or {}).get_feature_value(flag))


def condition(flag: str) -> dict:
    seg = next(s for s in DOCUMENT["project"]["segments"] if s["name"] == flag)
    return seg["rules"][0]["rules"][0]["conditions"][0]


@dataclass
class Row:
    type: str
    value: str
    why: str
    tag: str = ""
    key: str = ""  # trait key, if not the condition's property


# flag -> rows. Every row is one trait of one type; the expected value is computed, not written.
ROWS: dict[str, list[Row]] = {
    "equal-premium": [
        Row("String", "premium", "plain string match"),
        Row("String", "Premium", "case differs"),
    ],
    "equal-5": [
        Row("Integer", "5", "same number"),
        Row("String", "5", "numeric string is coerced to 5"),
        Row("String", "05", "leading zero: coerced to 5, not compared as text"),
        Row("String", "5.0", "decimal string: coerced to 5.0, compared as float"),
        Row("Float", "5.5", "different number"),
        Row("Integer", "6", "different number"),
        Row("Boolean", "true", "bool: condition cast to bool, any non-false text is true"),
        Row("Float", "5.0", "integral float compares equal to 5", "integral-float"),
    ],
    "equal-true": [
        Row("Boolean", "true", "bool true"),
        Row("String", "true", "the text true"),
        Row("Boolean", "false", "bool false"),
        Row("String", "True", "text comparison is case-sensitive"),
        Row("Integer", "1", "1 is not a boolean here: int('true') fails"),
    ],
    "not-equal-5": [
        Row("Integer", "5", "same number"),
        Row("String", "5", "numeric string is coerced to 5"),
        Row("String", "5.0", "decimal string: coerced to 5.0, equal as float"),
        Row("Integer", "6", "different number"),
        Row("String", "abc", "non-numeric text differs"),
        Row("Boolean", "false", "bool: condition cast to true, false differs"),
        Row("Float", "5.0", "integral float equals 5", "integral-float"),
    ],
    "greater-than-10": [
        Row("Integer", "11", "numeric"),
        Row("Integer", "9", "numeric"),
        Row("String", "9", "numeric string: 9 > 10 is false (as text \"9\" > \"10\")"),
        Row("String", "11", "numeric string"),
        Row("Float", "10.5", "float above"),
        Row("String", "10.5", "decimal string, coerced to float"),
        Row("Boolean", "true", "bool: condition cast to true, true > true is false"),
        Row("Float", "10.0", "integral float, not greater", "integral-float"),
    ],
    "greater-than-inclusive-10": [
        Row("Integer", "10", "equal"),
        Row("String", "10", "numeric string, equal"),
        Row("Integer", "9", "below"),
        Row("String", "9", "numeric string: 9 >= 10 is false (as text \"9\" >= \"10\")"),
        Row("Float", "9.99", "float below"),
        Row("Float", "10.0", "integral float, equal", "integral-float"),
    ],
    "less-than-9": [
        Row("Integer", "8", "numeric"),
        Row("Integer", "10", "numeric"),
        Row("String", "10", "numeric string: 10 < 9 is false (as text \"10\" < \"9\")"),
        Row("String", "8", "numeric string"),
        Row("Float", "8.5", "float below"),
        Row("String", "8.5", "decimal string, coerced to float"),
    ],
    "less-than-inclusive-10": [
        Row("Integer", "10", "equal"),
        Row("String", "10", "numeric string, equal"),
        Row("Float", "10.1", "float above"),
        Row("String", "100", "numeric string above"),
        Row("Float", "10.0", "integral float, equal", "integral-float"),
    ],
    "contains-12": [
        Row("String", "a12b", "substring"),
        Row("String", "ab", "no substring"),
        Row("String", "3123", "numeric string is coerced to an int, and an int contains nothing"),
        Row("Integer", "3123", "an int contains nothing"),
    ],
    "not-contains-12": [
        Row("String", "abc", "no substring"),
        Row("String", "a12b", "substring"),
        Row("String", "345", "numeric string is coerced to an int; NOT_CONTAINS needs a string"),
        Row("Integer", "345", "NOT_CONTAINS needs a string"),
    ],
    "regex-digits": [
        Row("String", "123", "matches"),
        Row("Integer", "123", "an int is matched as its text"),
        Row("String", "12a", "trailing letter"),
        Row("Float", "1.5", "float text has a dot"),
        Row("Float", "5.0", "integral float is matched as \"5.0\", not \"5\"", "integral-float"),
    ],
    "regex-digit": [
        Row("String", "1a", "digit at the start"),
        Row("String", "a1", "digit not at the start: the reference engine matches from the start"),
    ],
    "regex-true": [
        Row("String", "true", "the text true"),
        Row("Boolean", "true", "a bool is matched as the reference engine's text for it"),
    ],
    "in-5-6-7": [
        Row("Integer", "5", "int is compared as its text"),
        Row("String", "5", "the text 5"),
        Row("String", "05", "leading zero: coerced to 5, then compared as \"5\""),
        Row("Integer", "8", "not in the list"),
        Row("Float", "5.0", "a float is never IN a list", "integral-float"),
    ],
    "in-decimal": [
        Row("String", "abc", "the text abc"),
        Row("String", "5.5", "decimal string is coerced to a float, and a float is never IN a list"),
        Row("Float", "5.5", "a float is never IN a list"),
    ],
    "in-true-false": [
        Row("String", "true", "the text true"),
        Row("Boolean", "true", "a bool is never IN a list"),
        Row("Boolean", "false", "a bool is never IN a list"),
    ],
    "modulo-2-0": [
        Row("Integer", "4", "even"),
        Row("Integer", "5", "odd"),
        Row("String", "4", "numeric string is coerced to 4"),
        Row("Float", "4.5", "not integral"),
        Row("String", "four", "not a number"),
        Row("Boolean", "true", "bool is a number to the reference engine: 1 % 2"),
        Row("Boolean", "false", "bool is a number to the reference engine: 0 % 2"),
        Row("Float", "4.0", "integral float", "integral-float"),
    ],
    "is-set-plan": [
        Row("String", "free", "set"),
        Row("String", "", "empty string is set"),
        Row("Integer", "0", "zero is set"),
        Row("Boolean", "false", "false is set"),
        Row("String", "free", "a different trait is set, not plan", key="other"),
    ],
    "is-not-set-plan": [
        Row("String", "free", "set"),
        Row("String", "", "empty string is set"),
        Row("Integer", "0", "zero is set"),
        Row("Boolean", "false", "false is set"),
        Row("String", "free", "a different trait is set, not plan", key="other"),
    ],
    "semver-equal": [
        Row("String", "1.2.3", "same version"),
        Row("String", "1.2.4", "different patch"),
        Row("String", "1.2.3-beta", "pre-release of the same version"),
    ],
    "semver-not-equal": [
        Row("String", "1.2.4", "different version"),
        Row("String", "1.2.3", "same version"),
    ],
    "semver-greater-than": [
        Row("String", "1.10.0", "1.10.0 > 1.2.3 as versions (not as text)"),
        Row("String", "1.2.4", "patch above"),
        Row("String", "1.2.3", "same version"),
        Row("String", "1.2.3-rc.1", "a pre-release sorts below its release"),
        Row("String", "2", "\"2\" is coerced to an int, which is not a version"),
        Row("Integer", "2", "an int is not a version"),
    ],
    "semver-greater-than-inclusive": [
        Row("String", "1.2.3", "same version"),
        Row("String", "1.2.2", "below"),
    ],
    "semver-less-than": [
        Row("String", "1.99.0", "below"),
        Row("String", "2.0.0-alpha", "a pre-release sorts below its release"),
        Row("String", "10.0.0", "10.0.0 > 2.0.0 as versions (as text \"10.0.0\" < \"2.0.0\")"),
    ],
    "semver-less-than-inclusive": [
        Row("String", "2.0.0", "same version"),
        Row("String", "2.0.1", "above"),
    ],
}


def cell(value: str) -> str:
    if "|" in value or "\\" in value or "\n" in value or value != value.strip():
        raise ValueError(f"{value!r} cannot sit in a Gherkin table cell unescaped")
    return value


def table(header: list[str], rows: list[list[str]], indent: str) -> list[str]:
    widths = [max(len(c) for c in col) for col in zip(header, *rows)]
    return [indent + "| " + " | ".join(cell(v).ljust(w) for v, w in zip(r, widths)) + " |" for r in [header, *rows]]


MATRIX: list[dict] = []


def operator_block(flag: str, indent: str) -> list[str]:
    cond = condition(flag)
    with_key = any(r.key for r in ROWS[flag])
    groups: dict[str, list[list[str]]] = {}
    for r in ROWS[flag]:
        key = r.key or cond["property_"]
        expected = evaluate(flag, {key: typed(r.type, r.value)})
        MATRIX.append({"flag": flag, "operator": cond["operator"], "condition": cond["value"],
                       "trait": key, "type": r.type, "value": r.value, "expected": expected,
                       "tag": r.tag, "why": r.why})
        groups.setdefault(r.tag, []).append(([key] if with_key else []) + [r.type, r.value, expected, r.why])
    header = (["key"] if with_key else []) + ["type", "value", "expected", "why"]
    out: list[str] = []
    for tag, rows in groups.items():
        if out:
            out.append("")
        if tag:
            out.append(indent + f"@{tag}")
        out.append(indent + "Examples:")
        out.extend(table(header, rows, indent + "  "))
    return out


def no_traits_block(indent: str) -> list[str]:
    rows = []
    for flag in ("is-set-plan", "is-not-set-plan"):
        expected = evaluate(flag)
        MATRIX.append({"flag": flag, "operator": condition(flag)["operator"], "condition": "",
                       "trait": None, "type": None, "value": None, "expected": expected, "tag": "",
                       "why": "no traits"})
        rows.append([flag, expected])
    return [indent + "Examples:", *table(["flag", "expected"], rows, indent + "  ")]


def split_block(indent: str) -> list[str]:
    """Two identities either side of the 50% split, each with and without an unrelated trait: the
    split hashes the identity, so a trait (of any type) must not move it."""
    from flag_engine.utils.hashing import get_hashed_percentage_for_object_ids as pct

    flag = "percentage-split-50"
    sid = next(s["id"] for s in DOCUMENT["project"]["segments"] if s["name"] == flag)
    api_key = DOCUMENT["api_key"]
    h = lambda i: pct([str(sid), f"{api_key}_{i}"])
    picks = []
    for want_in in (True, False):
        n = 0
        while not ((h(f"split-user-{n}") <= 50) == want_in and (pct([str(sid), f"split-user-{n}"]) <= 50) != want_in):
            n += 1
        picks.append(f"split-user-{n}")
    rows = []
    for identity in picks:
        for kind, text in (("Integer", "5"), ("String", "5")):
            expected = evaluate(flag, {"level": typed(kind, text)}, identity=identity)
            MATRIX.append({"flag": flag, "operator": "PERCENTAGE_SPLIT", "condition": "50",
                           "trait": "level", "type": kind, "value": text, "expected": expected,
                           "tag": "", "why": f"identity {identity}", "identity": identity})
            rows.append([identity, kind, text, expected, f"{h(identity):.4f}"])
    return [indent + "Examples:", *table(["identity", "type", "value", "expected", "hash"], rows, indent + "  ")]


def generator(name: str):
    if name == "no-traits":
        return no_traits_block
    if name == "percentage-split-50":
        return split_block
    return lambda indent: operator_block(name, indent)


def regenerate(text: str) -> str:
    lines, out, i = text.split("\n"), [], 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        stripped = line.strip()
        if stripped.startswith(f"# BEGIN {MARK} "):
            name = stripped.removeprefix(f"# BEGIN {MARK} ").split()[0]
            indent = line[: len(line) - len(line.lstrip())]
            end = next(j for j in range(i + 1, len(lines)) if lines[j].strip() == f"# END {MARK} {name}")
            out.extend(generator(name)(indent))
            out.append(lines[end])
            i = end + 1
            continue
        i += 1
    return "\n".join(out)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true", help="fail if a table is stale; write nothing")
    parser.add_argument("--matrix", type=Path, help="also write every row, with its expectation, as JSON")
    args = parser.parse_args()
    text = FEATURE.read_text(encoding="utf-8")
    new = regenerate(text)
    covered = {m["flag"] for m in MATRIX}
    missing = set(ROWS) - covered
    if missing:
        print(f"no table for: {', '.join(sorted(missing))}", file=sys.stderr)
        return 1
    if args.matrix:
        args.matrix.write_text(json.dumps({"config": "operators", "identity": IDENTITY, "rows": MATRIX}, indent=1) + "\n")
    if new != text:
        if args.check:
            print(f"stale: {FEATURE.relative_to(ROOT)}", file=sys.stderr)
            return 1
        FEATURE.write_text(new, encoding="utf-8")
        print(f"rewrote: {FEATURE.relative_to(ROOT)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

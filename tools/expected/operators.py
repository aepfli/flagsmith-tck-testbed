"""Segment condition operators: how a trait given as a String, Integer, Float or Boolean reaches
the engine (features/operators.feature).

The rows -- trait type, trait value, and why the row is there -- are chosen by hand in ROWS; the
expected flag value never is. Every row is evaluated for one identity against
configs/operators.json through the reference client (common.offline_client), with the
trait typed as the Edge Proxy's request model types the JSON a client sends (common.typed).

Rows tagged `integral-float` go into a separate `@integral-float` Examples block: they pass a Float
with an integral value (5.0) and expect it to stay distinct from Integer 5 all the way into the
engine. A runtime with a single number type (JavaScript), or a JSON encoder that writes 5.0 as 5
(Go's encoding/json), cannot express that, so a harness may exclude the tag and say so.

Rows whose expected value is a type-coercion choice of the Python engine, which
Flagsmith/engine-test-data#44 is still settling for every engine, are tagged
`engine-reference-debated` (see debated()). The tag is computed, never written in ROWS, and a row may
carry both tags. Rows with the same tags share one Examples block.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from typing import Iterator, Optional

import flag_engine.segments.evaluator as _evaluator

from .common import load_document, offline_client, record, table, typed

FEATURES = ("operators.feature",)
CONFIG = "operators"

IDENTITY = "operators-user"


DOCUMENT = load_document(CONFIG)
CLIENT = offline_client(DOCUMENT)


def evaluate(flag: str, traits: Optional[dict] = None, identity: str = IDENTITY, record_it: bool = True) -> str:
    if record_it:
        record(CONFIG, flag, identity, traits)
    return str(CLIENT.get_identity_flags(identity, traits=traits or {}).get_feature_value(flag))


def condition(flag: str) -> dict:
    seg = next(s for s in DOCUMENT["project"]["segments"] if s["name"] == flag)
    return seg["rules"][0]["rules"][0]["conditions"][0]


DEBATED = "engine-reference-debated"
BOOLEAN_TEXT = {"true", "false"}
STRING_OPERATORS = {"CONTAINS", "NOT_CONTAINS"}


@contextlib.contextmanager
def _strings_stay_strings() -> Iterator[None]:
    """The reference engine with one rule switched off: a String trait that looks like a number
    stays a string (flag_engine.context.mappers.map_any_value_to_context_value, "replicate
    pydantic V1"). Only for debated(); never for an expected value."""
    original = _evaluator.map_any_value_to_context_value
    _evaluator.map_any_value_to_context_value = lambda v: v if isinstance(v, str) else original(v)
    try:
        yield
    finally:
        _evaluator.map_any_value_to_context_value = original


def debated(flag: str, kind: str, key: str, text: str, expected: str) -> bool:
    """Whether a row's expected value rests on a coercion question Flagsmith/engine-test-data#44
    has open, so another engine may answer differently without an SDK bug:

      * a String trait that looks like a number is compared as a number, and the answer would differ
        if it stayed text ("3123" CONTAINS "12" is out, "9" > "10" is false);
      * a Boolean trait meets a condition value that is not "true"/"false" (the condition is cast to
        a boolean, or the boolean used as a number), or a number meets "true"/"false";
      * a Float meets IN, or an integral Float meets REGEX: the answer depends on the float's text
        ("5.0", not "5"), which differs between languages (a Boolean's text is covered above);
      * a number meets CONTAINS, NOT_CONTAINS or a :semver value, which need a string.

    IS_SET and IS_NOT_SET only ask whether the trait is there, so no row of theirs is debated.
    """
    cond = condition(flag)
    operator, value = cond["operator"], str(cond["value"])
    if operator in ("IS_SET", "IS_NOT_SET"):
        return False
    if kind == "String":
        with _strings_stay_strings():
            return evaluate(flag, {key: text}, record_it=False) != expected
    if kind == "Boolean":
        return value.lower() not in BOOLEAN_TEXT
    if value.lower() in BOOLEAN_TEXT:
        return True
    if kind == "Float" and (operator == "IN" or operator == "REGEX" and float(text).is_integer()):
        return True
    return operator in STRING_OPERATORS or value.endswith(":semver")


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


CASES: list[dict] = []


def operator_block(flag: str, indent: str) -> list[str]:
    cond = condition(flag)
    with_key = any(r.key for r in ROWS[flag])
    groups: dict[tuple[str, ...], list[list[str]]] = {}
    for r in ROWS[flag]:
        key = r.key or cond["property_"]
        expected = evaluate(flag, {key: typed(r.type, r.value)})
        tags = tuple(t for t in (r.tag, DEBATED if debated(flag, r.type, key, r.value, expected) else "") if t)
        CASES.append({"flag": flag, "operator": cond["operator"], "condition": cond["value"],
                       "trait": key, "type": r.type, "value": r.value, "expected": expected,
                       "tag": " ".join(tags), "why": r.why})
        groups.setdefault(tags, []).append(([key] if with_key else []) + [r.type, r.value, expected, r.why])
    header = (["key"] if with_key else []) + ["type", "value", "expected", "why"]
    out: list[str] = []
    for tags, rows in sorted(groups.items(), key=lambda g: (len(g[0]), g[0])):
        if out:
            out.append("")
        if tags:
            out.append(indent + " ".join(f"@{t}" for t in tags))
        out.append(indent + "Examples:")
        out.extend(table(header, rows, indent + "  "))
    return out


def no_traits_block(indent: str) -> list[str]:
    rows = []
    for flag in ("is-set-plan", "is-not-set-plan"):
        expected = evaluate(flag)
        CASES.append({"flag": flag, "operator": condition(flag)["operator"], "condition": "",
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
            CASES.append({"flag": flag, "operator": "PERCENTAGE_SPLIT", "condition": "50",
                           "trait": "level", "type": kind, "value": text, "expected": expected,
                           "tag": "", "why": f"identity {identity}", "identity": identity})
            rows.append([identity, kind, text, expected, f"{h(identity):.4f}"])
    return [indent + "Examples:", *table(["identity", "type", "value", "expected", "hash"], rows, indent + "  ")]




def _generator(name: str):
    if name == "no-traits":
        return no_traits_block
    if name == "percentage-split-50":
        return split_block
    return lambda indent: operator_block(name, indent)


TABLES = {name: (lambda body, indent, g=_generator(name): g(indent))
          for name in [*ROWS, "no-traits", "percentage-split-50"]}

"""Override priority: identity overrides, segment overrides and environment defaults
(features/override-priority.feature).

The inputs of every Examples row (identity, traits, flag key) are written in the feature file;
this module evaluates each row against configs/overrides-priority.json and rewrites only
the row's `value` column. Each block name is a key of SETS, which says how a row becomes an
evaluation and which enabled state it must have. A block that holds a single
`Then the flag value should be "..."` step instead of a table gets that step's value rewritten.

  * mapping: flagsmith-python-client's own environment-document mappers and LocalEvaluation (the
    mapping the Edge Proxy runs too, including identity overrides as a top-priority segment);
  * evaluation: flagsmith-engine's get_evaluation_result, which also gives the enabled state.
"""

from __future__ import annotations

import re
import typing

from flag_engine import engine
from flagsmith.local_evaluation import LocalEvaluation

from .common import cells, load_document, record, table, typed

FEATURES = ("override-priority.feature",)
CONFIG = "overrides-priority"

Traits = typing.Dict[str, typing.Any]
Row = typing.Dict[str, str]


class Evaluation(typing.NamedTuple):
    identity: typing.Optional[str]  # None: environment flags, no identity
    traits: Traits
    key: str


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
    # The reference is stateless, so only the scenario's last evaluation matters; PRIOR has the one
    # before it.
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


# set -> evaluations a scenario makes before the one it asserts. They are evaluated (and so recorded
# as the block's inputs) but expect nothing.
PRIOR: typing.Dict[str, typing.List[Evaluation]] = {
    "sticky-traits": [Evaluation("overridden-user", {"tier": "gold"}, "companion-flag")],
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


def as_text(value: typing.Any) -> str:
    # The `Then the flag value should be` step compares strings; every value here is one.
    if not isinstance(value, str):
        raise ValueError(f"non-string flag value {value!r}: the steps compare strings")
    return value


CASES: typing.List[typing.Dict[str, typing.Any]] = []
_evaluator: typing.Optional[Evaluator] = None
_THEN = re.compile(r'(\s*Then the flag value should be )"[^"]*"\s*$')


def _run(name: str, e: Evaluation) -> typing.Tuple[bool, typing.Any]:
    global _evaluator
    if _evaluator is None:
        _evaluator = Evaluator(load_document(CONFIG))
    record(CONFIG, e.key, e.identity, e.traits)
    enabled, value = _evaluator(e)
    CASES.append({"set": name, **e._asdict(), "enabled": enabled, "value": value})
    return enabled, value


def _block(name: str) -> typing.Callable[[typing.List[str], str], typing.List[str]]:
    row_to_eval, want_enabled = SETS[name]

    def run(body: typing.List[str], indent: str) -> typing.List[str]:
        for e in PRIOR.get(name, []):
            _run(name, e)
        if len(body) == 1 and (t := _THEN.match(body[0])):
            _, value = _run(name, row_to_eval({}))
            return [f'{t.group(1)}"{as_text(value)}"']
        if not (body and body[0].strip().startswith("Examples:")
                and all(line.strip().startswith("|") for line in body[1:])):
            raise ValueError(f"{name}: a block holds one `Then the flag value` step or one Examples table")
        rows = [cells(line) for line in body[1:]]
        header, data = rows[0], rows[1:]
        for cols in data:
            row = dict(zip(header, cols))
            enabled, value = _run(name, row_to_eval(row))
            if want_enabled is not None and enabled is not want_enabled:
                raise ValueError(f"{name}: {row} evaluates to enabled={enabled}; it belongs in the "
                                 f"other state scenario")
            if "value" in header:
                cols[header.index("value")] = as_text(value)
        row_indent = re.match(r"\s*", body[1]).group(0)
        return [body[0], *table(header, data, row_indent)]

    return run


TABLES = {name: _block(name) for name in SETS}

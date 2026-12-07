"""Override priority: identity overrides, segment overrides and environment defaults
(features/override-priority.feature).

The inputs of every Examples row (identity, traits, flag key) are written in the feature file;
this module evaluates each row against configs/overrides-priority.json and rewrites only
the row's `value` column (tools/expected/rows.py). Each block name is a key of SETS, which says
how a row becomes an evaluation and which enabled state it must have. A block that holds a single
`Then the flag value should be "..."` step instead of a table gets that step's value rewritten.

  * mapping: flagsmith-python-client's own environment-document mappers and LocalEvaluation (the
    library the Edge Proxy runs too, at its own version; identity overrides become a top-priority
    segment);
  * evaluation: flagsmith-engine's get_evaluation_result, which also gives the enabled state.
"""

from __future__ import annotations

import typing

from .common import typed
from .rows import Evaluation, Row, value_tables

FEATURES = ("override-priority.feature",)
CONFIG = "overrides-priority"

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


CASES: typing.List[typing.Dict[str, typing.Any]] = []
TABLES = value_tables(CONFIG, SETS, PRIOR, CASES)

"""Segment rule types and nesting: ANY, NONE and ALL over conditions and over sub-rules
(features/segment-rules.feature).

Every row's inputs (flag, traits) are written in the feature file; each row is evaluated against
configs/segment-rules.json for one identity, and only its `value` column is rewritten
(tools/expected/rows.py). Each segment overrides one flag of the same name from "out" to "in", so
segment membership is the flag value.
"""

from __future__ import annotations

import typing

from .rows import Evaluation, Sets, value_tables

FEATURES = ("segment-rules.feature",)
CONFIG = "segment-rules"
IDENTITY = "rules-user"

SETS: Sets = {
    name: (lambda r: Evaluation(IDENTITY, {"plan": r["plan"], "region": r["region"]}, r["flag"]), None)
    for name in ("conditions", "sub-rules", "top-level-rules")
}
SETS["plan-only"] = (lambda r: Evaluation(IDENTITY, {"plan": r["plan"]}, r["flag"]), None)
SETS["no-traits"] = (lambda r: Evaluation(IDENTITY, {}, r["flag"]), None)

CASES: typing.List[typing.Dict[str, typing.Any]] = []
TABLES = value_tables(CONFIG, SETS, {}, CASES)

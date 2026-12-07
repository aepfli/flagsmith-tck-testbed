"""`project.hide_disabled_flags` in local evaluation (features/hide-disabled-flags.feature).

Every row's inputs (flag key, identity) are written in the feature file; each row is evaluated
against configs/hide-disabled-flags.json (tools/expected/rows.py). The reference SDK ignores the
setting in local evaluation, as every current Flagsmith SDK does, so the disabled flag is present
and disabled: the generator checks that state, and a row that evaluates to the other state fails.
The disabled rows have no `value` column, because an OpenFeature provider resolves a disabled flag
to the caller's default, not to anything the engine computes. Only the control rows get their
`value` column rewritten.
"""

from __future__ import annotations

import typing

from .rows import Evaluation, Sets, value_tables

FEATURES = ("hide-disabled-flags.feature",)
CONFIG = "hide-disabled-flags"

SETS: Sets = {
    "disabled-no-identity": (lambda r: Evaluation(None, {}, r["key"]), False),
    "disabled-identity": (lambda r: Evaluation(r["identity"], {}, r["key"]), False),
    "control-no-identity": (lambda r: Evaluation(None, {}, r["key"]), True),
    "control-identity": (lambda r: Evaluation(r["identity"], {}, r["key"]), True),
}

CASES: typing.List[typing.Dict[str, typing.Any]] = []
TABLES = value_tables(CONFIG, SETS, {}, CASES)

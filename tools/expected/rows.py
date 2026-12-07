"""Hand-written rows, generated values: the machinery override_priority and segment_rules share.

A feature's Examples table names each row's inputs (identity, traits, flag key) by hand; a SETS
entry says how a row becomes an Evaluation and which enabled state it must have. Each row is
evaluated against the config and only its `value` column is rewritten. A block that holds a single
`Then the flag value should be "..."` step instead of a table gets that step's value rewritten.

  * mapping: flagsmith-python-client's own environment-document mappers and LocalEvaluation
    (including identity overrides as a top-priority segment);
  * evaluation: flagsmith-engine's get_evaluation_result, which also gives the enabled state.
"""

from __future__ import annotations

import re
import typing

from flag_engine import engine
from flagsmith.local_evaluation import LocalEvaluation

from .common import cells, load_document, record, table

Traits = typing.Dict[str, typing.Any]
Row = typing.Dict[str, str]


class Evaluation(typing.NamedTuple):
    identity: typing.Optional[str]  # None: environment flags, no identity
    traits: Traits
    key: str


Sets = typing.Dict[str, typing.Tuple[typing.Callable[[Row], Evaluation], typing.Optional[bool]]]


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


_THEN = re.compile(r'(\s*Then the flag value should be )"[^"]*"\s*$')


def value_tables(config: str, sets: Sets, prior: typing.Dict[str, typing.List[Evaluation]],
                 cases: typing.List[typing.Dict[str, typing.Any]]) -> typing.Dict[str, typing.Callable]:
    """TABLES for a module: one block per key of `sets`, evaluated against configs/<config>.json.
    `prior` lists, per set, evaluations a scenario makes before the one it asserts."""
    evaluator: typing.List[Evaluator] = []

    def run_one(name: str, e: Evaluation) -> typing.Tuple[bool, typing.Any]:
        if not evaluator:
            evaluator.append(Evaluator(load_document(config)))
        record(config, e.key, e.identity, e.traits)
        enabled, value = evaluator[0](e)
        cases.append({"set": name, **e._asdict(), "enabled": enabled, "value": value})
        return enabled, value

    return {name: _block(name, *sets[name], prior.get(name, []), run_one) for name in sets}


def _block(name: str, row_to_eval: typing.Callable[[Row], Evaluation], want_enabled: typing.Optional[bool],
           prior: typing.List[Evaluation], _run: typing.Callable) -> typing.Callable[[typing.List[str], str], typing.List[str]]:
    def run(body: typing.List[str], indent: str) -> typing.List[str]:
        for e in prior:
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

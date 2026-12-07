"""Replay every scenario's own steps through the reference client, after the tables are generated.

The table generators know which config, flag, identity and traits they evaluated; the steps around a
table say which ones a harness will evaluate. Nothing else ties the two together, so without this a
step could name another flag, identity, trait key or config and every generated table would still
match. Two checks close that gap. For every pickle (a scenario, or one Examples row of an outline):

  1. Replay. The steps run, in order, against the reference client (common.offline_client) over the
     scenario's own config, with `/change` and config replacement applied to the document. Every
     `Then` must hold. This is a minimal local-mode harness for the step vocabulary in
     features/STEPS.md, and it also covers features with no generated blocks (refresh.feature).
  2. Provenance. In a file with generated blocks, every pickle must belong to exactly one block (its
     Examples row, or its `Then` step, sits inside the block), and every evaluation its steps make
     must be one the block's generator itself made: same config, flag, identity (or none) and
     traits, with the same types. A step edited after generation fails here even when the edited
     evaluation happens to give the same value.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from flagsmith.exceptions import FlagsmithFeatureDoesNotExistError
from gherkin.parser import Parser
from gherkin.pickles.compiler import Compiler

from .common import CONFIGS, EVALUATED, evaluation_key, load_document, offline_client, typed

Q = r'"([^"]*)"'
BEGIN, END = "# BEGIN GENERATED ", "# END GENERATED "


class StepFailure(Exception):
    pass


@dataclass
class Replay:
    config: Optional[str] = None
    document: Optional[dict] = None
    client: Any = None
    key: Optional[str] = None
    default: Optional[str] = None
    last: Optional[tuple] = None  # (identity, traits)
    flag: Any = None  # the Flag, or None when the flag is absent
    evaluated: list = field(default_factory=list)

    def load(self, config: str) -> None:
        if not (CONFIGS / f"{config}.json").is_file():
            raise StepFailure(f"no configs/{config}.json")
        self.config, self.document = config, load_document(config)
        self.client = offline_client(self.document)

    def evaluate(self, identity: Optional[str], traits: dict) -> None:
        if self.client is None or self.key is None:
            raise StepFailure("evaluation before the configuration and flag steps")
        self.last = (identity, traits)
        self.evaluated.append(evaluation_key(self.config, self.key, identity, traits))
        flags = self.client.get_environment_flags() if identity is None else \
            self.client.get_identity_flags(identity, traits=traits)
        try:
            self.flag = flags.get_flag(self.key)
        except FlagsmithFeatureDoesNotExistError:
            self.flag = None

    def asserting(self) -> None:
        if self.last is None:
            raise StepFailure("a Then step before any evaluation")

    def value(self) -> str:
        if self.flag is None:
            return self.default
        if not isinstance(self.flag.value, str):
            raise StepFailure(f"{self.key} has the non-string value {self.flag.value!r}; the steps compare strings")
        return self.flag.value

    def step(self, text: str) -> None:
        if m := re.fullmatch(rf"a stable provider with {Q} configuration", text):
            self.load(m[1])
            self.key = self.default = self.last = self.flag = None
        elif re.fullmatch(r"the Flagsmith client refreshes its environment every \d+ seconds?", text):
            pass
        elif m := re.fullmatch(rf"the Flagsmith environment is replaced by the {Q} configuration", text):
            self.load(m[1])
        elif m := re.fullmatch(rf"the environment value of flag {Q} is changed to {Q}", text):
            document = copy.deepcopy(self.document)
            states = [fs for fs in document["feature_states"] if fs["feature"]["name"] == m[1]]
            if not states:
                raise StepFailure(f"/change of {m[1]!r}, which {self.config} does not have")
            for fs in states:
                fs["feature_state_value"] = m[2]
            self.document, self.client = document, offline_client(document)
        elif m := re.fullmatch(rf"a String-flag with key {Q} and a default value {Q}", text):
            self.key, self.default = m[1], m[2]
        elif m := re.fullmatch(rf"the flag is evaluated for identity {Q}", text):
            self.evaluate(m[1], {})
        elif m := re.fullmatch(rf"the flag is evaluated for identity {Q} with trait {Q} = {Q}", text):
            self.evaluate(m[1], {m[2]: m[3]})
        elif m := re.fullmatch(rf"the flag is evaluated for identity {Q} with traits {Q} = {Q} and {Q} = {Q}", text):
            self.evaluate(m[1], {m[2]: m[3], m[4]: m[5]})
        elif m := re.fullmatch(rf"the flag is evaluated for identity {Q} with trait {Q} of type {Q} = {Q}", text):
            self.evaluate(m[1], {m[2]: typed(m[3], m[4])})
        elif text == "the flag is evaluated without an identity":
            self.evaluate(None, {})
        elif m := re.fullmatch(rf"(within \d+ seconds )?the flag value should (?:be|become) {Q}", text):
            want = m[2]
            self.asserting()
            if m[1]:  # the reference sees a change at once: repeat the last evaluation once
                self.evaluate(*self.last)
            if self.flag is not None and not self.flag.enabled:
                raise StepFailure(f"{self.key} is disabled: an OpenFeature harness reads the default, a plain "
                                  f"SDK the value; assert `the flag should be disabled` instead")
            if self.value() != want:
                raise StepFailure(f"value {self.value()!r}, step expects {want!r}")
        elif text in ("the flag should be enabled", "the flag should be disabled"):
            self.asserting()
            want = text.endswith("enabled")
            if self.flag is None or self.flag.enabled is not want:
                raise StepFailure(f"{self.key} is {'absent' if self.flag is None else ('enabled' if self.flag.enabled else 'disabled')}, step expects {'enabled' if want else 'disabled'}")
        elif m := re.fullmatch(rf"the disabled flag's configured value should be {Q}", text):
            self.asserting()
            if self.flag is None or self.flag.enabled or self.value() != m[1]:
                raise StepFailure(f"{self.key}: {self.flag}, step expects disabled with value {m[1]!r}")
        else:
            raise StepFailure(f"step not in features/STEPS.md: {text!r}")


def blocks(text: str) -> list[tuple[int, int, str]]:
    """(first line, last line, name) of every generated block, 1-based and inclusive."""
    out, start = [], None
    for n, line in enumerate(text.split("\n"), 1):
        s = line.strip()
        if s.startswith(BEGIN):
            start = (n, s.removeprefix(BEGIN).split()[0])
        elif s.startswith(END) and start:
            out.append((start[0], n, start[1]))
            start = None
    return out


def check(path: Path, text: str, root: Path) -> list[str]:
    """Replay every pickle of `text` (the feature as generated); return the errors."""
    rel = path.relative_to(root)
    doc = Parser().parse(text)
    doc["uri"] = str(rel)
    lines: dict[str, int] = {}

    def index(node) -> None:
        if isinstance(node, dict):
            if "id" in node and "location" in node:
                lines[node["id"]] = node["location"]["line"]
            for v in node.values():
                index(v)
        elif isinstance(node, list):
            for v in node:
                index(v)

    index(doc["feature"])
    spans = blocks(text)
    errors = []
    for pickle in Compiler().compile(doc):
        at = lines.get(pickle["astNodeIds"][-1], 0)
        where = f"{rel}:{at}: {pickle['name']!r}"
        run = Replay()
        try:
            for s in pickle["steps"]:
                try:
                    run.step(s["text"])
                except StepFailure as e:
                    raise StepFailure(f"`{s['text']}`: {e}") from None
        except StepFailure as e:
            errors.append(f"{where}: {e}")
            continue
        if not spans:
            continue
        own = {lines.get(i, 0) for i in pickle["astNodeIds"]}
        own |= {lines.get(i, 0) for s in pickle["steps"] for i in s["astNodeIds"]}
        mine = [(a, b, name) for a, b, name in spans if any(a < n < b for n in own)]
        if len(mine) != 1:
            errors.append(f"{where}: belongs to {len(mine)} generated blocks, not one; every expectation in "
                          f"this file must come from the generator")
            continue
        name = mine[0][2]
        evaluated = EVALUATED.get((path.name, name), set())
        for key in dict.fromkeys(run.evaluated):
            if key not in evaluated:
                config, flag, identity, traits = key
                errors.append(f"{where}: evaluates config {config!r}, flag {flag!r}, identity {identity!r}, "
                              f"traits {dict((k, v) for k, _, v in traits)!r}, which the generator of block "
                              f"{name!r} never evaluated: the steps and the generator disagree")
    return errors

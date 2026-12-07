#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "gherkin-official==43.1.0",
# ]
# ///
"""Parse every features/*.feature with the official Gherkin parser and check the conventions.

A file fails if it does not parse or compile to pickles, or if it breaks one of the rules a harness
relies on (all documented in features/STEPS.md):

  * line 1 is the file's one group tag (`@flagsmith-<group>`), line 2 `Feature: Flagsmith: ...`,
    then a comment header naming the config, STEPS.md and where expected values come from;
  * no `Background`: every scenario starts with its configuration step (after the refresh-interval
    step, if it has one);
  * every scenario is tagged `@local`, `@remote` or both, and uses only the tags STEPS.md's Tags
    table lists;
  * every config a step names exists in configs/;
  * every step matches one of STEPS, and every step in STEPS is spelled out in STEPS.md;
  * a scenario that reads a disabled flag's configured value is tagged @disabled-value;
  * a scenario that asserts a flag is disabled in a config whose project hides disabled flags
    (`project.hide_disabled_flags`) is tagged @hide-disabled-flags.

Usage (from the repo root):

    uv run tools/check-features.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from gherkin.parser import Parser
from gherkin.pickles.compiler import Compiler

ROOT = Path(__file__).resolve().parent.parent
FEATURES = ROOT / "features"

Q = r'"[^"]*"'
# (pattern, the step as STEPS.md writes it)
STEPS = [
    (rf"a stable provider with {Q} configuration",
     'Given a stable provider with "<config>" configuration'),
    (r"the Flagsmith client refreshes its environment every [1-9]\d* seconds?",
     "Given the Flagsmith client refreshes its environment every <n> second(s)"),
    (rf"the environment value of flag {Q} is changed to {Q}",
     'When the environment value of flag "<flag>" is changed to "<value>"'),
    (rf"the Flagsmith environment is replaced by the {Q} configuration",
     'When the Flagsmith environment is replaced by the "<config>" configuration'),
    (rf"a String-flag with key {Q} and a default value {Q}",
     'Given a String-flag with key "<key>" and a default value "<default>"'),
    (rf"the flag is evaluated for identity {Q}",
     'When the flag is evaluated for identity "<identifier>"'),
    (rf"the flag is evaluated for identity {Q} with trait {Q} = {Q}",
     'When the flag is evaluated for identity "<identifier>" with trait "<key>" = "<value>"'),
    (rf"the flag is evaluated for identity {Q} with traits {Q} = {Q} and {Q} = {Q}",
     'When the flag is evaluated for identity "<identifier>" with traits "<key1>" = "<value1>" and "<key2>" = "<value2>"'),
    (rf'the flag is evaluated for identity {Q} with trait {Q} of type "(String|Integer|Float|Boolean)" = {Q}',
     'When the flag is evaluated for identity "<identifier>" with trait "<key>" of type "<type>" = "<value>"'),
    (r"the flag is evaluated without an identity",
     "When the flag is evaluated without an identity"),
    (rf"the flag value should be {Q}",
     'Then the flag value should be "<value>"'),
    (rf"within [1-9]\d* seconds the flag value should become {Q}",
     'Then within <n> seconds the flag value should become "<value>"'),
    (r"the flag should be enabled", "Then the flag should be enabled"),
    (r"the flag should be disabled", "Then the flag should be disabled"),
    (rf"the disabled flag's configured value should be {Q}",
     "Then the disabled flag's configured value should be \"<value>\""),
]
CONFIG_STEP = re.compile(STEPS[0][0])
REFRESH_STEP = re.compile(STEPS[1][0])
# The steps that name a config: the configuration step and the replacement step.
CONFIG_NAMES = re.compile(r'(?:a stable provider with|environment is replaced by the) "([^"]*)" configuration')
# Readable only by a plain SDK harness; every scenario using it must carry @disabled-value so an
# OpenFeature harness can exclude it by tag.
DISABLED_VALUE_STEP = re.compile(STEPS[-1][0])
# Only the Flagsmith API (and the Edge Proxy, for client-side keys) hides a disabled flag when the
# project sets hide_disabled_flags; current SDKs ignore it in local evaluation. OpenFeature can
# report DISABLED only for a flag it can see; a hidden one becomes FLAG_NOT_FOUND. A scenario that
# asserts DISABLED under that setting must carry @hide-disabled-flags, so a harness on an SDK that
# still hides the flag sees why it fails, and can only exclude the tag openly.
DISABLED_STEP = re.compile(r"the flag should be disabled")

MODES = {"@local", "@remote"}
GROUP = re.compile(r"@flagsmith-[a-z0-9-]+")
CONFIGS = ROOT / "configs"


def hides_disabled_flags(config: str) -> bool:
    try:
        document = json.loads((CONFIGS / f"{config}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False  # a missing config is reported on its own
    return bool(document.get("project", {}).get("hide_disabled_flags"))


def documented_tags(steps_md: str) -> set[str]:
    """Every tag in the first column of STEPS.md's `## Tags` table: the one list of allowed tags."""
    section = steps_md.split("\n## Tags\n", 1)[1].split("\n## ", 1)[0]
    rows = [line.split("|")[1] for line in section.splitlines() if line.startswith("| `@")]
    return {t for cell in rows for t in re.findall(r"`(@[a-z0-9-]+)`", cell)}


def check(path: Path, errors: list[str], tags: set[str]) -> int:
    def err(line: int, msg: str) -> None:
        errors.append(f"{path.relative_to(ROOT)}:{line}: {msg}")

    text = path.read_text(encoding="utf-8")
    try:
        doc = Parser().parse(text)
    except Exception as e:  # the parser raises a CompositeParserException with every error
        err(0, "does not parse: " + str(e).replace("\n", "; "))
        return 0
    doc["uri"] = str(path.relative_to(ROOT))
    pickles = Compiler().compile(doc)
    feature = doc["feature"]

    lines = text.split("\n")
    if not GROUP.fullmatch(lines[0]):
        err(1, "line 1 must be the group tag alone, e.g. @flagsmith-bucketing")
    if not lines[1].startswith("Feature: Flagsmith: "):
        err(2, "line 2 must be `Feature: Flagsmith: <title>`")
    first = min((node["location"]["line"] for child in feature["children"] for node in child.values()), default=len(lines))
    header = [c["text"].strip() for c in doc["comments"] if c["location"]["line"] < first]
    for needle in ("# Config: configs/", "# Steps and tags: features/STEPS.md", "# Expected values: "):
        if not any(h.startswith(needle) for h in header):
            err(3, f"header comment must have a line starting `{needle}`")

    group = [t["name"] for t in feature["tags"]]
    for child in feature["children"]:
        if "background" in child:
            err(child["background"]["location"]["line"], "no Background: put the configuration step in each scenario")
        if "rule" in child:
            err(child["rule"]["location"]["line"], "no Rule blocks")

    lines_by_id: dict[str, int] = {}

    def index(node) -> None:
        if isinstance(node, dict):
            if "id" in node and "location" in node:
                lines_by_id[node["id"]] = node["location"]["line"]
            for v in node.values():
                index(v)
        elif isinstance(node, list):
            for v in node:
                index(v)

    index(feature)

    for p in pickles:
        at = lines_by_id.get(p["astNodeIds"][-1], 0)  # the Examples row, or the Scenario
        names = {t["name"] for t in p["tags"]} - set(group)
        where = f"{p['name']!r}"
        if not names & MODES:
            err(at, f"{where} has neither @local nor @remote")
        for t in sorted(names - tags):
            err(at, f"{where}: unknown tag {t} (document it in the Tags table of features/STEPS.md)")
        steps = [s["text"] for s in p["steps"]]
        first = 1 if steps and REFRESH_STEP.fullmatch(steps[0]) else 0
        if len(steps) <= first or not CONFIG_STEP.fullmatch(steps[first]):
            err(at, f"{where} must start with the configuration step")
        if any(DISABLED_VALUE_STEP.fullmatch(s) for s in steps) and "@disabled-value" not in names:
            err(at, f"{where} reads a disabled flag's value but is not tagged @disabled-value")
        if (any(DISABLED_STEP.fullmatch(s) for s in steps) and "@hide-disabled-flags" not in names
                and any(hides_disabled_flags(c) for s in steps for c in CONFIG_NAMES.findall(s))):
            err(at, f"{where} asserts a disabled flag under project.hide_disabled_flags but is not tagged "
                    f"@hide-disabled-flags")
        for s in steps:
            if not any(re.fullmatch(pattern, s) for pattern, _ in STEPS):
                err(at, f"{where}: step not in the vocabulary: {s!r}")
            for config in CONFIG_NAMES.findall(s):
                if not (CONFIGS / f"{config}.json").is_file():
                    err(at, f"{where}: no configs/{config}.json for {s!r}")
    return len(pickles)


def main() -> int:
    errors: list[str] = []
    documented = (FEATURES / "STEPS.md").read_text(encoding="utf-8")
    for _, spelled in STEPS:
        if f"`{spelled}`" not in documented:
            errors.append(f"features/STEPS.md: does not document `{spelled}`")
    tags = documented_tags(documented)
    if not MODES <= tags:
        errors.append("features/STEPS.md: the Tags table must list @local and @remote")
    total = 0
    for path in sorted(FEATURES.glob("*.feature")):
        n = check(path, errors, tags)
        print(f"{path.relative_to(ROOT)}: {n} pickles")
        total += n
    for e in errors:
        print(e, file=sys.stderr)
    print(f"{total} pickles, {len(errors)} errors", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())

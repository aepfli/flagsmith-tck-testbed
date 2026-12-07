#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "flagsmith==6.7.0",
#     "flagsmith-flag-engine==11.1.3",
#     "gherkin-official==43.1.0",
# ]
# ///
"""Generate the expected values in features/*.feature from the reference engine.

Nothing expected in a feature is hand-picked. Every generated part sits between

    # BEGIN GENERATED <name>
    ...
    # END GENERATED <name>

and is rewritten from the exact environment document the scenario starts with
(configs/<config>.json), evaluated by the Flagsmith Python SDK and flagsmith-flag-engine pinned
above. These pins are the only place the reference versions are set.

They are the libraries the Edge Proxy runs, but not its versions: the image's Edge Proxy brings its
own (edge-proxy 2.24.0 runs flagsmith 6.2.2 and flagsmith-flag-engine 11.1.1), and Renovate bumps
it apart from these pins. So a generated value is the Python reference engine's answer at these
pins, not by construction the Edge Proxy's. CI's `remote` job prints the versions the built image
runs next to these pins, then checks with tools/verify-remote.py that the Edge Proxy serves every
@remote row as generated, which is what shows the two agree.

The per-area logic lives in tools/expected/ (bucketing, override_priority, operators). A module
owns a block when the block's file matches the module's FEATURES and its name is in the module's
TABLES. Blocks nobody owns are left exactly as they are, with a warning: another tool may own
them. A table a module owns but no feature contains is an error, because it means a feature lost
a table the generator still promises.

The steps around a block are checked too (tools/expected/replay.py): every scenario is replayed
through the reference client, step by step, and every evaluation it makes must be one its block's
generator made (same config, flag, identity and typed traits). A step that names another flag,
identity, trait or config than the generator evaluated is an error, even when the value happens to
stay the same, and so is a scenario whose `Then` the reference does not reproduce.

Usage (from the repo root):

    uv run tools/generate-expected.py                  # rewrite the generated blocks
    uv run tools/generate-expected.py --check          # exit 1 if any block is stale or any scenario
                                                       # disagrees with its block; write nothing
    uv run tools/generate-expected.py --cases out.json # also write every evaluation as JSON
"""

from __future__ import annotations

import argparse
import difflib
import fnmatch
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from expected import MODULES  # noqa: E402
from expected import replay  # noqa: E402
from expected.common import FEATURES, ROOT, begin_block, end_block  # noqa: E402

BEGIN, END = "# BEGIN GENERATED ", "# END GENERATED "


def owner(path: Path, name: str):
    for module in MODULES:
        if name in module.TABLES and any(fnmatch.fnmatch(path.name, p) for p in module.FEATURES):
            return module
    return None


def regenerate(path: Path, text: str, seen: set, warnings: list) -> str:
    lines, out, i = text.split("\n"), [], 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        stripped = line.strip()
        if not stripped.startswith(BEGIN):
            continue
        name = stripped.removeprefix(BEGIN).split()[0]
        try:
            end = next(j for j in range(i, len(lines)) if lines[j].strip().split() == END.split() + [name])
        except StopIteration:
            raise SystemExit(f"{path.relative_to(ROOT)}:{i}: {BEGIN}{name} has no {END}{name}") from None
        body = lines[i:end]
        module = owner(path, name)
        if module is None:
            warnings.append(f"{path.relative_to(ROOT)}:{i}: no module owns {name!r}; left as is")
            out.extend(body)
        else:
            seen.add((module.__name__, name))
            indent = line[: len(line) - len(line.lstrip())]
            begin_block(path.name, name)
            out.extend(module.TABLES[name](body, indent))
            end_block()
        out.append(lines[end])
        i = end + 1
    return "\n".join(out)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true", help="fail if a block is stale; write nothing")
    parser.add_argument("--cases", type=Path, help="also write every evaluation, per module, as JSON")
    args = parser.parse_args()

    stale, seen, warnings, replayed = [], set(), [], []
    for path in sorted(FEATURES.glob("*.feature")):
        text = path.read_text(encoding="utf-8")
        new = regenerate(path, text, seen, warnings)
        replayed += replay.check(path, new, ROOT)
        if new == text:
            continue
        stale.append(path.relative_to(ROOT))
        if args.check:
            sys.stdout.writelines(difflib.unified_diff(
                text.splitlines(keepends=True), new.splitlines(keepends=True),
                str(path.relative_to(ROOT)), "generated"))
        else:
            path.write_text(new, encoding="utf-8")

    missing = [f"{m.__name__.split('.')[-1]}:{n}" for m in MODULES for n in m.TABLES if (m.__name__, n) not in seen]
    for module in MODULES:
        for line in getattr(module, "report", lambda: [])():
            print(line, file=sys.stderr)
    for w in warnings:
        print(f"warning: {w}", file=sys.stderr)
    if args.cases:
        cases = {m.__name__.split(".")[-1]: m.CASES for m in MODULES}
        args.cases.write_text(json.dumps(cases, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    if missing:
        print(f"error: no block for: {', '.join(missing)}", file=sys.stderr)
        return 1
    for e in replayed:
        print(f"error: {e}", file=sys.stderr)
    if replayed:
        print(f"error: {len(replayed)} scenario(s) disagree with the reference or with what their block "
              f"was generated from", file=sys.stderr)
        return 1
    if stale:
        print(("stale: " if args.check else "rewrote: ") + ", ".join(map(str, stale)), file=sys.stderr)
    return 1 if (stale and args.check) else 0


if __name__ == "__main__":
    sys.exit(main())

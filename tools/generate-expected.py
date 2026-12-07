#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "flagsmith==6.7.0",
#     "flagsmith-flag-engine==11.1.3",
# ]
# ///
"""Generate the expected values in features/*.feature from the reference engine.

Nothing in a generated Examples table is hand-picked. For each table this script

  1. loads the exact environment document the scenario starts with
     (launchpad/configs/<config>.json),
  2. finds identifiers that land where the table needs them (a given variant, just inside or
     just outside a boundary) by scanning `<prefix>-<n>` for n = 0, 1, 2, ... -- deterministic,
  3. evaluates every identifier through the Flagsmith Python SDK in offline mode, i.e. the
     environment-document mapper and flag_engine that the Edge Proxy itself runs, and
  4. rewrites the table between `# BEGIN GENERATED <name>` and `# END GENERATED <name>`.

The `hash` column is the percentage flag_engine computes for the bucket: md5 over
"<feature key or segment id>,<environment api_key>_<identifier>", mapped to [0, 100). It is
there so a reader can see why a row is a boundary case; no step reads it.

Searched rows are also chosen so the outcome would be *different* if an SDK hashed the bare
identifier instead of the identity key, so a mapping that gets the hashed value wrong fails
rather than passing by luck. The script prints, per table, how many rows each plausible wrong
mapping would get wrong.

Usage (from the repo root):

    uv run tools/generate-expected.py           # rewrite the tables
    uv run tools/generate-expected.py --check   # exit 1 if any table is stale
"""

from __future__ import annotations

import argparse
import json
import sys
import unicodedata
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from flag_engine.utils.hashing import get_hashed_percentage_for_object_ids
from flagsmith import Flagsmith

ROOT = Path(__file__).resolve().parent.parent
CONFIGS = ROOT / "launchpad" / "configs"
FEATURES = ROOT / "features"

# The server-side key the testbed hands to SDKs. Not in the document; an SDK that hashed with it
# instead of the document's api_key would bucket differently. Used only for the discrimination
# report.
SERVER_SIDE_KEY = "ser.provider-tck-server-key"

SEARCH_LIMIT = 2_000_000


class _DocumentHandler:
    def __init__(self, document: dict) -> None:
        self._document = document

    def get_environment(self) -> dict:
        return self._document


@dataclass
class Config:
    name: str
    document: dict
    client: Flagsmith = field(init=False)

    def __post_init__(self) -> None:
        self.client = Flagsmith(offline_mode=True, offline_handler=_DocumentHandler(self.document))

    @classmethod
    def load(cls, name: str) -> "Config":
        return cls(name, json.loads((CONFIGS / f"{name}.json").read_text(encoding="utf-8")))

    @property
    def api_key(self) -> str:
        return self.document["api_key"]

    def evaluate(self, flag: str, identifier: str, traits: Optional[dict] = None) -> str:
        flags = self.client.get_identity_flags(identifier, traits=traits or {})
        return str(flags.get_feature_value(flag))

    def feature_state(self, flag: str) -> dict:
        return next(fs for fs in self.document["feature_states"] if fs["feature"]["name"] == flag)

    def feature_key(self, flag: str) -> str:
        fs = self.feature_state(flag)
        return str(fs.get("django_id") or fs["featurestate_uuid"])

    def segment_id(self, name: str) -> str:
        return str(next(s["id"] for s in self.document["project"]["segments"] if s["name"] == name))

    # --- what a mapping would compute if it got one detail wrong -----------------------------

    def mv_value_for(self, flag: str, pct: float, order: str = "id") -> str:
        fs = self.feature_state(flag)
        values = fs["multivariate_feature_state_values"]
        if order == "id":
            values = sorted(values, key=lambda v: v["id"])
        start = 0.0
        for v in values:
            limit = start + v["percentage_allocation"]
            if start <= pct < limit:
                return str(v["multivariate_feature_option"]["value"])
            start = limit
        return str(fs["feature_state_value"])


def pct(*ids: str) -> float:
    return get_hashed_percentage_for_object_ids(list(ids))


def cell(value: str) -> str:
    if "|" in value or "\\" in value or "\n" in value or value != value.strip():
        raise ValueError(f"{value!r} cannot sit in a Gherkin table cell unescaped")
    return value


def table(header: list[str], rows: list[list[str]], indent: str) -> list[str]:
    cols = list(zip(header, *rows))
    # Pad by code points; wide glyphs make columns ragged in some editors, which is harmless.
    widths = [min(max(len(c) for c in col), 64) for col in cols]
    out = []
    for r in [header, *rows]:
        out.append(indent + "| " + " | ".join(cell(v).ljust(w) for v, w in zip(r, widths)) + " |")
    return out


# --- searches ------------------------------------------------------------------------------------


def search(prefix: str, accept: Callable[[str], bool], start: int = 0) -> str:
    for n in range(start, SEARCH_LIMIT):
        candidate = f"{prefix}-{n}"
        if accept(candidate):
            return candidate
    raise RuntimeError(f"no {prefix}-<n> below {SEARCH_LIMIT} satisfies the predicate")


def fmt(p: float) -> str:
    return f"{p:.4f}"


# --- tables ----------------------------------------------------------------------------------------


@dataclass
class Report:
    name: str
    rows: int
    wrong: dict[str, int]


REPORTS: list[Report] = []


def mv_rows(cfg: Config, flag: str, identities: list[tuple[str, str]], indent: str, name: str) -> list[str]:
    key = cfg.feature_key(flag)
    rows, wrong = [], {"bare identifier": 0, "server-side key": 0, "document order": 0}
    for identifier, why in identities:
        value = cfg.evaluate(flag, identifier)
        h = pct(key, f"{cfg.api_key}_{identifier}")
        assert cfg.mv_value_for(flag, h) == value, (identifier, value, h)
        wrong["bare identifier"] += cfg.mv_value_for(flag, pct(key, identifier)) != value
        wrong["server-side key"] += cfg.mv_value_for(flag, pct(key, f"{SERVER_SIDE_KEY}_{identifier}")) != value
        wrong["document order"] += cfg.mv_value_for(flag, h, order="document") != value
        rows.append([identifier, value, fmt(h), why])
    REPORTS.append(Report(name, len(rows), wrong))
    return table(["identity", "value", "hash", "why"], rows, indent)


def discriminating_mv(cfg: Config, flag: str, lo: float, hi: float) -> Callable[[str], bool]:
    """Identity key hash in [lo, hi), and the bare identifier would land on another value."""
    key = cfg.feature_key(flag)

    def accept(identifier: str) -> bool:
        h = pct(key, f"{cfg.api_key}_{identifier}")
        if not lo <= h < hi:
            return False
        return cfg.mv_value_for(flag, pct(key, identifier)) != cfg.mv_value_for(flag, h)

    return accept


def exact_mv(cfg: Config, flag: str, target: float) -> Callable[[str], bool]:
    key = cfg.feature_key(flag)
    return lambda i: pct(key, f"{cfg.api_key}_{i}") == target


def gen_mv_allocation(indent: str) -> list[str]:
    cfg = Config.load("bucketing-multivariate")
    flag = "mv-allocation"
    ns = uuid.UUID("6ba7b811-9dad-11d1-80b4-00c04fd430c8")  # RFC 4122 URL namespace
    cafe = "café"
    identities = [
        (str(uuid.uuid5(ns, "flagsmith-tck/identity/1")), "UUID"),
        (str(uuid.uuid5(ns, "flagsmith-tck/identity/2")), "UUID"),
        (str(uuid.uuid5(ns, "flagsmith-tck/identity/3")).upper(), "UUID, upper case"),
        ("alice", "ASCII"),
        ("Alice", "case variant of alice"),
        ("ALICE", "case variant of alice"),
        ("user-42", "ASCII"),
        ("user+tag@example.com", "plus and at sign"),
        ("tom&jerry=friends?", "query-string metacharacters"),
        ("100%", "percent sign"),
        ("john doe", "space inside"),
        ("john  doe", "two spaces inside"),
        (unicodedata.normalize("NFC", cafe), "Latin diacritic, NFC (U+00E9)"),
        (unicodedata.normalize("NFD", cafe), "Latin diacritic, NFD (e + U+0301)"),
        ("Ångström-Øresund", "Latin diacritics"),
        ("山田太郎", "CJK"),
        ("用户-七", "CJK"),
        ("🚀", "emoji, astral plane"),
        ("👩‍💻-dev", "emoji ZWJ sequence"),
        ("0123456789abcdef" * 64, "1 KB ASCII"),
    ]
    assert len(identities[-1][0]) == 1024
    seen = {cfg.evaluate(flag, i) for i, _ in identities}
    for value, (lo, hi) in {"red": (0, 20), "green": (20, 50), "blue": (50, 100)}.items():
        if value not in seen:
            identities.append((search("mv-user", discriminating_mv(cfg, flag, lo, hi)), f"searched: covers {value}"))
    return mv_rows(cfg, flag, identities, indent, "mv-allocation")


def boundary_rows(cfg: Config, flag: str, prefix: str, edges: list[tuple[float, float, str]]) -> list[tuple[str, str]]:
    out = []
    for lo, hi, why in edges:
        out.append((search(prefix, discriminating_mv(cfg, flag, lo, hi)), why))
    return out


def gen_weights(flag: str, edges: list[tuple[float, float, str]]) -> Callable[[str], list[str]]:
    def gen(indent: str) -> list[str]:
        cfg = Config.load("bucketing-weights")
        return mv_rows(cfg, flag, boundary_rows(cfg, flag, flag, edges), indent, flag)

    return gen


def gen_trivial_weights(flag: str) -> Callable[[str], list[str]]:
    """0/100 and 100/0: every identity gets the same value, so search the extremes of the hash."""
    edges = [(0, 0.5, "hash near 0"), (49.5, 50.5, "hash near 50"), (99.5, 100, "hash near 100")]

    def gen(indent: str) -> list[str]:
        cfg = Config.load("bucketing-weights")
        key = cfg.feature_key(flag)
        ids = [(search(flag, lambda i, lo=lo, hi=hi: lo <= pct(key, f"{cfg.api_key}_{i}") < hi), why) for lo, hi, why in edges]
        # Exactly 0 is the one hash a zero-weight first variant could wrongly claim ([0, 0) is empty).
        ids.insert(0, (search(flag, exact_mv(cfg, flag, 0.0)), "exactly 0: a zero-weight range [0, 0) is empty"))
        return mv_rows(cfg, flag, ids, indent, flag)

    return gen


def gen_reweight(indent: str) -> list[str]:
    before, after = Config.load("bucketing-reweight-before"), Config.load("bucketing-reweight-after")
    flag = "mv-reweight"
    key = before.feature_key(flag)
    assert key == after.feature_key(flag), "the reweight pair must keep the feature state's key"
    p = "reweight"
    wanted = [
        (0, 1, "below 30 in both: stays alpha"),
        (29.9, 30, "just below 30: stays alpha"),
        (30, 30.1, "just above 30: moves beta -> alpha"),
        (40, 41, "inside [30, 50): moves beta -> alpha"),
        (49.9, 50, "just below 50: moves beta -> alpha"),
        (50, 50.1, "just above 50: stays beta"),
        (99, 100, "near 100: stays beta"),
    ]
    ids = [(search(p, discriminating_mv(after, flag, lo, hi)), why) for lo, hi, why in wanted]
    ids.insert(5, (search(p, exact_mv(after, flag, 50.0)), "exactly 50: [50, 100) is beta, stays beta"))
    rows, wrong = [], {"bare identifier": 0}
    for identifier, why in ids:
        b, a = before.evaluate(flag, identifier), after.evaluate(flag, identifier)
        h = pct(key, f"{before.api_key}_{identifier}")
        wrong["bare identifier"] += after.mv_value_for(flag, pct(key, identifier)) != a
        rows.append([identifier, b, a, fmt(h), why])
    moved = [r for r in rows if r[1] != r[2]]
    assert all(30 <= float(r[3]) < 50 for r in moved) and len(moved) >= 3
    REPORTS.append(Report("mv-reweight", len(rows), wrong))
    return table(["identity", "before", "after", "hash", "why"], rows, indent)


def gen_split(flag: str, segment: str, wanted: list[tuple[Callable[[float], bool], str]], exact: list[tuple[float, str]] = ()) -> Callable[[str], list[str]]:
    def gen(indent: str) -> list[str]:
        cfg = Config.load("bucketing-percentage-split")
        sid = cfg.segment_id(segment)
        threshold = float(next(c["value"] for s in cfg.document["project"]["segments"] if s["name"] == segment
                               for r in s["rules"] for rr in r["rules"] for c in rr["conditions"]
                               if c["operator"] == "PERCENTAGE_SPLIT"))

        def discriminating(test: Callable[[float], bool]) -> Callable[[str], bool]:
            def accept(i: str) -> bool:
                h = pct(sid, f"{cfg.api_key}_{i}")
                if not test(h):
                    return False
                return 0 < threshold < 100 and (pct(sid, i) <= threshold) != (h <= threshold) or threshold in (0, 100)
            return accept

        ids = [(search(flag, discriminating(t)), why) for t, why in wanted]
        ids += [(search(flag, lambda i, x=x: pct(sid, f"{cfg.api_key}_{i}") == x), why) for x, why in exact]
        ids.sort(key=lambda r: pct(sid, f"{cfg.api_key}_{r[0]}"))
        rows, wrong = [], {"bare identifier": 0, "strict <": 0}
        for identifier, why in ids:
            value = cfg.evaluate(flag, identifier)
            h = pct(sid, f"{cfg.api_key}_{identifier}")
            assert (value == "in") == (h <= threshold), (identifier, value, h)
            wrong["bare identifier"] += (pct(sid, identifier) <= threshold) != (value == "in")
            wrong["strict <"] += (h < threshold) != (value == "in")
            rows.append([identifier, value, fmt(h), why])
        REPORTS.append(Report(flag, len(rows), wrong))
        return table(["identity", "value", "hash", "why"], rows, indent)

    return gen


def gen_split_with_trait(indent: str) -> list[str]:
    cfg = Config.load("bucketing-percentage-split")
    flag, sid = "split-50-premium", cfg.segment_id("split-50-premium")
    h = lambda i: pct(sid, f"{cfg.api_key}_{i}")
    inside = search(flag, lambda i: 49 <= h(i) < 50 and pct(sid, i) > 50)
    outside = search(flag, lambda i: 50 < h(i) <= 51 and pct(sid, i) <= 50)
    rows = []
    for identifier, plan, why in [
        (inside, "premium", "inside the split and premium"),
        (inside, "free", "inside the split, not premium"),
        (outside, "premium", "premium, outside the split"),
        (outside, "free", "neither"),
    ]:
        value = cfg.evaluate(flag, identifier, {"plan": plan})
        rows.append([identifier, plan, value, fmt(h(identifier)), why])
    assert [r[2] for r in rows] == ["in", "out", "out", "out"], rows
    return table(["identity", "plan", "value", "hash", "why"], rows, indent)


GENERATORS: dict[str, Callable[[str], list[str]]] = {
    "mv-allocation": gen_mv_allocation,
    "mv-0-100": gen_trivial_weights("mv-0-100"),
    "mv-100-0": gen_trivial_weights("mv-100-0"),
    "mv-33-33-34": gen_weights("mv-33-33-34", [
        (0, 1, "near 0: a"),
        (32.9, 33, "just below 33: a"),
        (33, 33.1, "just above 33: b"),
        (65.9, 66, "just below 66: b"),
        (66, 66.1, "just above 66: c"),
        (99, 100, "near 100: c"),
    ]),
    "mv-under-100": gen_weights("mv-under-100", [
        (29.9, 30, "just below 30: a"),
        (30, 30.1, "just above 30: b"),
        (59.9, 60, "just below 60: b"),
        (60, 60.1, "just above 60: the unallocated 40% gets the control value"),
        (99, 100, "near 100: control"),
    ]),
    "mv-single": gen_weights("mv-single", [
        (0, 1, "near 0: a"),
        (59.9, 60, "just below 60: a"),
        (60, 60.1, "just above 60: control"),
        (99, 100, "near 100: control"),
    ]),
    "mv-reweight": gen_reweight,
    "split-0": gen_split("split-0", "split-0", [
        (lambda h: 0 < h < 1, "near 0, above it: out"),
        (lambda h: 49 < h < 51, "mid-range: out"),
    ], exact=[(0.0, "exactly 0: the split is hash <= 0, so in")]),
    "split-100": gen_split("split-100", "split-100", [
        (lambda h: h < 1, "near 0: in"),
        (lambda h: 49 < h < 51, "mid-range: in"),
        (lambda h: h > 99.9, "near 100: in"),
    ]),
    "split-50": gen_split("split-50", "split-50", [
        (lambda h: 49.9 < h < 50, "just below 50: in"),
        (lambda h: 50 < h < 50.1, "just above 50: out"),
        (lambda h: h < 1, "near 0: in"),
        (lambda h: h > 99, "near 100: out"),
    ], exact=[(50.0, "exactly 50: the split is hash <= 50, so in")]),
    "split-50-premium": gen_split_with_trait,
}


def regenerate(text: str) -> str:
    lines, out, i = text.split("\n"), [], 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        stripped = line.strip()
        if stripped.startswith("# BEGIN GENERATED "):
            name = stripped.removeprefix("# BEGIN GENERATED ").split()[0]
            indent = line[: len(line) - len(line.lstrip())]
            end = next(j for j in range(i + 1, len(lines)) if lines[j].strip().startswith(f"# END GENERATED {name}"))
            examples = [l for l in lines[i + 1 : end] if l.strip().startswith("Examples:")]
            out.extend(examples or [indent + "Examples:"])
            out.extend(GENERATORS[name](indent + "  "))
            i = end
            continue
        i += 1
    return "\n".join(out)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true", help="fail if a table is stale; write nothing")
    args = parser.parse_args()
    stale = []
    for path in sorted(FEATURES.glob("*.feature")):
        text = path.read_text(encoding="utf-8")
        new = regenerate(text)
        if new != text:
            stale.append(path.relative_to(ROOT))
            if not args.check:
                path.write_text(new, encoding="utf-8")
    for r in REPORTS:
        detail = ", ".join(f"{k} gets {v}/{r.rows} wrong" for k, v in r.wrong.items())
        print(f"{r.name:18} {detail}", file=sys.stderr)
    if stale:
        print(("stale: " if args.check else "rewrote: ") + ", ".join(map(str, stale)), file=sys.stderr)
    return 1 if (stale and args.check) else 0


if __name__ == "__main__":
    sys.exit(main())

"""Bucketing: multivariate allocation, weight edge cases, reweighting and percentage splits.

Nothing in these tables is hand-picked. For each table this module

  1. loads the exact environment document the scenario starts with
     (configs/<config>.json),
  2. finds identifiers that land where the table needs them (a given variant, just inside or
     just outside a boundary) by scanning `<prefix>-<n>` for n = 0, 1, 2, ... -- deterministic,
  3. evaluates every identifier through the reference client (common.offline_client), and
  4. writes the Examples table.

The `hash` column is the percentage flag_engine computes for the bucket: md5 over
"<feature key or segment id>,<environment api_key>_<identifier>", mapped to [0, 100). It is
there so a reader can see why a row is a boundary case; no step reads it.

Searched rows are also chosen so the outcome would be *different* if an SDK hashed the bare
identifier instead of the identity key, so a mapping that gets the hashed value wrong fails
rather than passing by luck. report() prints, per table, how many rows each plausible wrong
mapping would get wrong.
"""

from __future__ import annotations

import hashlib
import struct
import unicodedata
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from flag_engine.utils.hashing import get_hashed_percentage_for_object_ids

from .common import load_document, offline_client, record
from .common import table as _table

FEATURES = ("bucketing-*.feature",)


def table(header: list[str], rows: list[list[str]], indent: str) -> list[str]:
    # Capped at 64 so the 1 KB identity does not widen its whole column; wide glyphs make columns
    # ragged in some editors, which is harmless.
    return _table(header, rows, indent, cap=64)


# The server-side key the testbed hands to SDKs. Not in the document; an SDK that hashed with it
# instead of the document's api_key would bucket differently. Used only for the discrimination
# report.
SERVER_SIDE_KEY = "ser.provider-tck-server-key"

SEARCH_LIMIT = 2_000_000


@dataclass
class Config:
    name: str
    document: dict
    client: Any = field(init=False)

    def __post_init__(self) -> None:
        self.client = offline_client(self.document)

    @classmethod
    def load(cls, name: str) -> "Config":
        return cls(name, load_document(name))

    @property
    def api_key(self) -> str:
        return self.document["api_key"]

    def evaluate(self, flag: str, identifier: str, traits: Optional[dict] = None) -> str:
        record(self.name, flag, identifier, traits)
        flags = self.client.get_identity_flags(identifier, traits=traits or {})
        value = str(flags.get_feature_value(flag))
        case = {"config": self.name, "flag": flag, "identity": identifier, "traits": traits or {}, "value": value}
        if case not in CASES:
            CASES.append(case)
        return value

    def feature_state(self, flag: str) -> dict:
        return next(fs for fs in self.document["feature_states"] if fs["feature"]["name"] == flag)

    def feature_key(self, flag: str) -> str:
        fs = self.feature_state(flag)
        return str(fs.get("django_id") or fs["featurestate_uuid"])

    def segment_id(self, name: str) -> str:
        return str(next(s["id"] for s in self.document["project"]["segments"] if s["name"] == name))

    # --- what a mapping would compute if it got one detail wrong -----------------------------

    def mv_value_for(self, flag: str, pct: float, order: str = "id", f32: bool = False) -> str:
        """The value a variant walk gives for hash `pct`. order: "id" (the reference: the value's id,
        else its UUID as a 128-bit integer), "document", or "java-uuid" (no id: the UUID's most
        significant 64 bits with the top bit masked off, as flagsmith-java-client maps it).
        f32: the walk in float32 (hash, start and limit), as flagsmith-java-client computes it."""
        fs = self.feature_state(flag)
        values = fs["multivariate_feature_state_values"]
        if order == "id":
            values = sorted(values, key=lambda v: v.get("id") or uuid.UUID(v["mv_fs_value_uuid"]).int)
        elif order == "java-uuid":
            values = sorted(values, key=lambda v: v.get("id") or (uuid.UUID(v["mv_fs_value_uuid"]).int >> 64) & (2**63 - 1))
        rnd = _f32 if f32 else (lambda x: x)
        start = 0.0
        for v in values:
            limit = rnd(start + rnd(v["percentage_allocation"]))
            if start <= rnd(pct) < limit:
                return str(v["multivariate_feature_option"]["value"])
            start = limit
        return str(fs["feature_state_value"])


def _f32(x: float) -> float:
    return struct.unpack("f", struct.pack("f", x))[0]


def java_pct(*ids: str) -> float:
    """flagsmith-java-client's hash: the same bucket, divided and scaled in float32."""
    k = int(hashlib.md5(",".join(ids).encode("utf-8")).hexdigest(), 16) % 9999
    return _f32(_f32(_f32(float(k)) / 9998) * 100)


def pct(*ids: str) -> float:
    return get_hashed_percentage_for_object_ids(list(ids))


def bucket(*ids: str) -> int:
    """md5 of the joined ids, mod 9999: the engine's bucket, 0..9998, before scaling."""
    return int(hashlib.md5(",".join(ids).encode("utf-8")).hexdigest(), 16) % 9999


def pct_9999(*ids: str) -> float:
    """An off-by-one scaling: the bucket divided by 9999 instead of 9998."""
    return bucket(*ids) / 9999 * 100


def pct_no_rehash(*ids: str) -> float:
    """The reference scaling, but bucket 9998 (exactly 100) kept instead of re-hashed."""
    return bucket(*ids) / 9998 * 100


def rehashed(*ids: str) -> bool:
    """Whether the engine re-hashes: the first bucket is 9998, which scales to exactly 100."""
    return bucket(*ids) == 9998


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
    rows, wrong = [], {"bare identifier": 0, "server-side key": 0, "document order": 0, "scale /9999": 0, "no re-hash": 0}
    for identifier, why in identities:
        value = cfg.evaluate(flag, identifier)
        h = pct(key, f"{cfg.api_key}_{identifier}")
        assert cfg.mv_value_for(flag, h) == value, (identifier, value, h)
        wrong["bare identifier"] += cfg.mv_value_for(flag, pct(key, identifier)) != value
        wrong["server-side key"] += cfg.mv_value_for(flag, pct(key, f"{SERVER_SIDE_KEY}_{identifier}")) != value
        wrong["document order"] += cfg.mv_value_for(flag, h, order="document") != value
        wrong["scale /9999"] += cfg.mv_value_for(flag, pct_9999(key, f"{cfg.api_key}_{identifier}")) != value
        wrong["no re-hash"] += cfg.mv_value_for(flag, pct_no_rehash(key, f"{cfg.api_key}_{identifier}")) != value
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
    rows, wrong = [], {"bare identifier": 0, "scale /9999": 0}
    for identifier, why in ids:
        b, a = before.evaluate(flag, identifier), after.evaluate(flag, identifier)
        h = pct(key, f"{before.api_key}_{identifier}")
        wrong["bare identifier"] += after.mv_value_for(flag, pct(key, identifier)) != a
        wrong["scale /9999"] += (before.mv_value_for(flag, pct_9999(key, f"{before.api_key}_{identifier}")) != b
                                 or after.mv_value_for(flag, pct_9999(key, f"{after.api_key}_{identifier}")) != a)
        rows.append([identifier, b, a, fmt(h), why])
    moved = [r for r in rows if r[1] != r[2]]
    assert all(30 <= float(r[3]) < 50 for r in moved) and len(moved) >= 3
    REPORTS.append(Report("mv-reweight", len(rows), wrong))
    return table(["identity", "before", "after", "hash", "why"], rows, indent)


def gen_split(flag: str, segment: str, wanted: list[tuple[Callable[[float], bool], str]], exact: list[tuple[float, str]] = (),
              config: str = "bucketing-percentage-split", digits: int = 4) -> Callable[[str], list[str]]:
    def gen(indent: str) -> list[str]:
        cfg = Config.load(config)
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
        rows, wrong = [], {"bare identifier": 0, "strict <": 0, "scale /9999": 0, "no re-hash": 0}
        if threshold != int(threshold):
            wrong["integer threshold"] = 0
        for identifier, why in ids:
            value = cfg.evaluate(flag, identifier)
            h = pct(sid, f"{cfg.api_key}_{identifier}")
            assert (value == "in") == (h <= threshold), (identifier, value, h)
            wrong["bare identifier"] += (pct(sid, identifier) <= threshold) != (value == "in")
            wrong["strict <"] += (h < threshold) != (value == "in")
            wrong["scale /9999"] += (pct_9999(sid, f"{cfg.api_key}_{identifier}") <= threshold) != (value == "in")
            wrong["no re-hash"] += (pct_no_rehash(sid, f"{cfg.api_key}_{identifier}") <= threshold) != (value == "in")
            if "integer threshold" in wrong:
                wrong["integer threshold"] += (h <= int(threshold)) != (value == "in")
            rows.append([identifier, value, f"{h:.{digits}f}", why])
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


# --- precision: what an integer boundary, an id on every variant, or an integer threshold hides ----


def grid(k: int) -> float:
    """The k-th of the 9998 hash values the engine can produce, exactly as it computes it."""
    return ((k % 9999) / 9998) * 100


def gen_mv_float_boundary(indent: str) -> list[str]:
    """mv-99-99: a 99.99 / 0.01 split. The highest hash the engine produces below 100 is
    9997/9998 * 100 = 99.98999800, two millionths below the boundary: variant a. In float32 the hash
    and the boundary round to the same number, so a float32 walk hands that identity b."""
    cfg = Config.load("bucketing-precision")
    flag = "mv-99-99"
    key = cfg.feature_key(flag)
    h = lambda i: pct(key, f"{cfg.api_key}_{i}")
    ids = [
        (search(flag, lambda i: h(i) == grid(9997)), "2e-6 below 99.99: a; float32 says b"),
        (search(flag, lambda i: h(i) == grid(9996)), "the next hash down: a"),
        (search(flag, lambda i: 49 <= h(i) < 51), "mid-range: a"),
    ]
    rows, wrong = [], {"float32": 0, "bare identifier": 0}
    for identifier, why in ids:
        value = cfg.evaluate(flag, identifier)
        hv = h(identifier)
        assert cfg.mv_value_for(flag, hv) == value, (identifier, value, hv)
        wrong["float32"] += cfg.mv_value_for(flag, java_pct(key, f"{cfg.api_key}_{identifier}"), f32=True) != value
        wrong["bare identifier"] += cfg.mv_value_for(flag, pct(key, identifier)) != value
        rows.append([identifier, value, f"{hv:.8f}", why])
    assert wrong["float32"] >= 1, "no row separates a float32 walk from the reference"
    REPORTS.append(Report(flag, len(rows), wrong))
    return table(["identity", "value", "hash", "why"], rows, indent)


def gen_mv_no_id(indent: str) -> list[str]:
    """mv-no-id: two variants without an id, ordered by UUID. x (UUID 2...) owns [0, 30), y (UUID
    9..., listed first) [30, 100). Masking the UUID's top bit (Java) or keeping document order puts
    y first: y [0, 70), x [70, 100)."""
    cfg = Config.load("bucketing-precision")
    flag = "mv-no-id"
    key = cfg.feature_key(flag)
    h = lambda i: pct(key, f"{cfg.api_key}_{i}")
    edges = [(0, 1, "near 0: x"), (29, 30, "just below 30: x"), (30, 31, "just above 30: y"),
             (69, 70, "just below 70: y"), (70, 71, "just above 70: y"), (99, 100, "near 100: y")]
    ids = [(search(flag, lambda i, lo=lo, hi=hi: lo <= h(i) < hi), why) for lo, hi, why in edges]
    rows, wrong = [], {"java uuid priority": 0, "document order": 0, "bare identifier": 0}
    for identifier, why in ids:
        value = cfg.evaluate(flag, identifier)
        hv = h(identifier)
        assert cfg.mv_value_for(flag, hv) == value, (identifier, value, hv)
        wrong["java uuid priority"] += cfg.mv_value_for(flag, hv, order="java-uuid") != value
        wrong["document order"] += cfg.mv_value_for(flag, hv, order="document") != value
        wrong["bare identifier"] += cfg.mv_value_for(flag, pct(key, identifier)) != value
        rows.append([identifier, value, fmt(hv), why])
    assert wrong["java uuid priority"] >= 2
    REPORTS.append(Report(flag, len(rows), wrong))
    return table(["identity", "value", "hash", "why"], rows, indent)


def gen_mv_scaling(indent: str) -> list[str]:
    """mv-75-25: a 75 / 25 split. Bucket 7499 scales to 75.0050 (b), but 74.9975 (a) if an SDK
    divides by 9999 instead of 9998; bucket 7498 is 74.9950 either way (a)."""
    cfg = Config.load("bucketing-precision")
    flag = "mv-75-25"
    key = cfg.feature_key(flag)
    b = lambda i: bucket(key, f"{cfg.api_key}_{i}")
    ids = [
        (search(flag, lambda i: b(i) == 7498), "bucket 7498: 74.9950, a under either scaling"),
        (search(flag, lambda i: b(i) == 7499), "bucket 7499: 75.0050, b; / 9999 gives 74.9975, a"),
        (search(flag, lambda i: 7500 <= b(i) < 7600), "just above 75: b"),
    ]
    rows, wrong = [], {"scale /9999": 0, "bare identifier": 0}
    for identifier, why in ids:
        value = cfg.evaluate(flag, identifier)
        hv = pct(key, f"{cfg.api_key}_{identifier}")
        assert cfg.mv_value_for(flag, hv) == value, (identifier, value, hv)
        wrong["scale /9999"] += cfg.mv_value_for(flag, pct_9999(key, f"{cfg.api_key}_{identifier}")) != value
        wrong["bare identifier"] += cfg.mv_value_for(flag, pct(key, identifier)) != value
        rows.append([identifier, value, f"{hv:.8f}", why])
    assert wrong["scale /9999"] >= 1, "no row separates / 9999 from the reference"
    REPORTS.append(Report(flag, len(rows), wrong))
    return table(["identity", "value", "hash", "why"], rows, indent)


def gen_hash_100(indent: str) -> list[str]:
    """Identities whose first bucket is 9998, which scales to exactly 100. The engine re-hashes them
    with the ids repeated twice; an SDK that keeps 100 puts them past every variant (the control
    value) and outside every split. `first hash` is 100.0000 on every row; `hash` is the re-hash."""
    cfg = Config.load("bucketing-precision")
    rows, wrong = [], {"no re-hash": 0, "scale /9999": 0}

    def add(flag: str, key: str, identifier: str, member: Callable[[float], str], why: str) -> None:
        value = cfg.evaluate(flag, identifier)
        ids = (key, f"{cfg.api_key}_{identifier}")
        assert rehashed(*ids) and member(pct(*ids)) == value, (flag, identifier, value)
        wrong["no re-hash"] += member(pct_no_rehash(*ids)) != value
        wrong["scale /9999"] += member(pct_9999(*ids)) != value
        rows.append([flag, identifier, value, fmt(pct(*ids)), why])

    mv_key = cfg.feature_key("mv-75-25")
    mv = lambda h: cfg.mv_value_for("mv-75-25", h)
    for want, lo, hi in (("a", 0, 75), ("b", 75, 100)):
        identifier = search("hash-100", lambda i: rehashed(mv_key, f"{cfg.api_key}_{i}")
                            and lo <= pct(mv_key, f"{cfg.api_key}_{i}") < hi)
        add("mv-75-25", mv_key, identifier, mv, f"re-hashed into {want}; kept at 100 it is control")

    sid = cfg.segment_id("split-33-33")
    split = lambda h: "in" if h <= 33.33 else "out"
    identifier = search("hash-100", lambda i: rehashed(sid, f"{cfg.api_key}_{i}") and pct(sid, f"{cfg.api_key}_{i}") <= 33.33)
    add("split-33-33", sid, identifier, split, "re-hashed into the split; kept at 100 it is out")
    assert wrong["no re-hash"] == len(rows), "every re-hash row must fail without the re-hash"
    REPORTS.append(Report("hash-100", len(rows), wrong))
    return table(["flag", "identity", "value", "hash", "why"], rows, indent)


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
    "mv-99-99": gen_mv_float_boundary,
    "mv-no-id": gen_mv_no_id,
    "mv-75-25": gen_mv_scaling,
    "hash-100": gen_hash_100,
    "split-33-33": gen_split("split-33-33", "split-33-33", [
        (lambda h: h < 1, "near 0: in"),
        (lambda h: 50 < h < 51, "mid-range: out"),
    ], exact=[
        (grid(3332), "just below 33.33: in; threshold 33 says out"),
        (grid(3333), "just above 33.33: out"),
    ], config="bucketing-precision", digits=8),
}


def _block(generate: Callable[[str], list[str]]) -> Callable[[list[str], str], list[str]]:
    """Keep the block's own `Examples:` line(s); replace the table under them."""

    def run(body: list[str], indent: str) -> list[str]:
        examples = [line for line in body if line.strip().startswith("Examples:")]
        return (examples or [indent + "Examples:"]) + generate(indent + "  ")

    return run


TABLES = {name: _block(gen) for name, gen in GENERATORS.items()}
CASES: list[dict] = []


def report() -> list[str]:
    out = []
    for r in REPORTS:
        detail = ", ".join(f"{k} gets {v}/{r.rows} wrong" for k, v in r.wrong.items())
        out.append(f"{r.name:18} {detail}")
    return out

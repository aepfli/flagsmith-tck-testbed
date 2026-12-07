"""What every expectation module shares: paths, the offline reference client, typed traits, and
the Gherkin table renderer."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from flagsmith import Flagsmith

ROOT = Path(__file__).resolve().parent.parent.parent
CONFIGS = ROOT / "configs"
FEATURES = ROOT / "features"


# (feature file name, block name) -> the evaluations that block's generator made, as
# evaluation_key()s. tools/expected/replay.py checks every scenario's asserted evaluation against it.
EVALUATED: dict[tuple[str, str], set] = {}
_block: Optional[tuple[str, str]] = None


def begin_block(feature: str, name: str) -> None:
    global _block
    _block = (feature, name)
    EVALUATED.setdefault(_block, set())


def end_block() -> None:
    global _block
    _block = None


def evaluation_key(config: str, flag: str, identity: Optional[str], traits: Optional[dict]) -> tuple:
    """What one evaluation is, for comparing a generator's with a scenario's: the trait values keep
    their type (True, 1 and 1.0 differ)."""
    return (config, flag, identity,
            tuple(sorted((k, type(v).__name__, v) for k, v in (traits or {}).items())))


def record(config: str, flag: str, identity: Optional[str], traits: Optional[dict]) -> None:
    """Note an evaluation the block being generated made. Every generator calls it for every
    evaluation it writes an expectation from."""
    if _block is not None:
        EVALUATED[_block].add(evaluation_key(config, flag, identity, traits))


def load_document(config: str) -> dict:
    return json.loads((CONFIGS / f"{config}.json").read_text(encoding="utf-8"))


class _DocumentHandler:
    def __init__(self, document: dict) -> None:
        self._document = document

    def get_environment(self) -> dict:
        return self._document


def offline_client(document: dict) -> Flagsmith:
    """The Flagsmith Python SDK in offline mode over `document`: the environment-document mapper and
    flag_engine, at the versions generate-expected.py pins (the Edge Proxy runs the same libraries,
    at its own versions)."""
    return Flagsmith(offline_mode=True, offline_handler=_DocumentHandler(document))


def typed(kind: str, text: str) -> Any:
    """A trait value of an OpenFeature TCK type, as the Edge Proxy's TraitModel (pydantic,
    Union[str, int, float, bool]) holds it for the JSON a client sends."""
    if kind == "String":
        return text
    if kind == "Integer":
        return int(text)
    if kind == "Float":
        return float(text)
    if kind == "Boolean":
        return {"true": True, "false": False}[text]
    raise ValueError(f"unknown trait type {kind!r}")


def cell(value: str) -> str:
    if "|" in value or "\\" in value or "\n" in value or value != value.strip():
        raise ValueError(f"{value!r} cannot sit in a Gherkin table cell unescaped")
    return value


def table(header: list[str], rows: list[list[str]], indent: str, cap: Optional[int] = None) -> list[str]:
    """A Gherkin table, columns padded to their widest cell (by code points), at most `cap`."""
    widths = [max(len(c) for c in col) for col in zip(header, *rows)]
    if cap is not None:
        widths = [min(w, cap) for w in widths]
    return [indent + "| " + " | ".join(cell(v).ljust(w) for v, w in zip(r, widths)) + " |" for r in [header, *rows]]


def cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]

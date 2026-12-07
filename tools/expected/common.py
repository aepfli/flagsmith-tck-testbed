"""What every expectation module shares: paths, the offline reference client, typed traits, and
the Gherkin table renderer."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Optional

from flagsmith import Flagsmith

ROOT = Path(__file__).resolve().parent.parent.parent
CONFIGS = ROOT / "launchpad" / "configs"
FEATURES = ROOT / "features"


def load_document(config: str) -> dict:
    return json.loads((CONFIGS / f"{config}.json").read_text(encoding="utf-8"))


class _DocumentHandler:
    def __init__(self, document: dict) -> None:
        self._document = document

    def get_environment(self) -> dict:
        return self._document


def offline_client(document: dict) -> Flagsmith:
    """The Flagsmith Python SDK in offline mode over `document`: the environment-document mapper and
    flag_engine the Edge Proxy itself runs."""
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

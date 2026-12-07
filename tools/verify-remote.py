#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "gherkin-official==43.1.0",
# ]
# ///
"""Run every @remote scenario in features/ against a running testbed image, over plain HTTP.

This is the smallest possible remote harness: no SDK, just the Edge Proxy's own endpoints
(`POST /api/v1/identities/`, `GET /api/v1/flags/`) and the control API, driven by the step
vocabulary in features/STEPS.md. It checks the generated expectations, which come from the Python
reference engine, against what the built image actually serves, so a disagreement between the
reference and the Edge Proxy shows up here and not first in an SDK's CI.

Build and start the image first (the features need the configs of this checkout), e.g.

    docker build -t testbed:features .
    docker run -d --name testbed -p 8000:8000 -p 8080:8080 testbed:features
    uv run tools/verify-remote.py --proxy http://localhost:8000 --control http://localhost:8080

Exit 1 if any row disagrees.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Optional

from gherkin.parser import Parser
from gherkin.pickles.compiler import Compiler

ROOT = Path(__file__).resolve().parent.parent
SERVER_KEY = "ser.provider-tck-server-key"
Q = r'"([^"]*)"'


def typed(kind: str, text: str) -> Any:
    return {"String": lambda: text, "Integer": lambda: int(text), "Float": lambda: float(text),
            "Boolean": lambda: {"true": True, "false": False}[text]}[kind]()


def as_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value)


class Failure(Exception):
    pass


class Run:
    """One pickle's state: the flag, the last evaluation, and how to repeat it."""

    def __init__(self, proxy: str, control: str, state: dict) -> None:
        self.proxy, self.control, self.state = proxy, control, state
        self.key = self.default = None
        self.last: Optional[tuple] = None
        self.flag: Optional[dict] = None

    def http(self, url: str, body: Optional[dict] = None, method: Optional[str] = None) -> Any:
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(url, data=data, method=method, headers={
            "X-Environment-Key": SERVER_KEY, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read()
        return json.loads(raw) if raw else None

    def start(self, config: str, keep_if_clean: bool) -> None:
        # /start reloads the document from disk, so starting the configuration that is already
        # loaded and has not been changed since is a no-op; skipping it keeps a full run short.
        if keep_if_clean and self.state.get("clean") == config:
            return
        self.http(f"{self.control}/start?config={urllib.parse.quote(config)}", method="POST")
        self.state["clean"] = config

    def evaluate(self, identity: Optional[str], traits: list[tuple[str, Any]]) -> None:
        self.last = (identity, traits)
        if identity is None:
            flags = self.http(f"{self.proxy}/api/v1/flags/")
        else:
            flags = self.http(f"{self.proxy}/api/v1/identities/", {
                "identifier": identity,
                "traits": [{"trait_key": k, "trait_value": v} for k, v in traits]})["flags"]
        self.flag = next((f for f in flags if f["feature"]["name"] == self.key), None)

    def value(self) -> str:
        return self.default if self.flag is None else as_text(self.flag["feature_state_value"])

    def step(self, text: str) -> None:
        if m := re.fullmatch(rf"a Flagsmith environment with {Q} configuration", text):
            self.start(m[1], keep_if_clean=True)
        elif re.fullmatch(r"the Flagsmith client refreshes its environment every \d+ seconds?", text):
            pass  # local mode only
        elif m := re.fullmatch(rf"the Flagsmith environment is replaced by the {Q} configuration", text):
            self.start(m[1], keep_if_clean=False)
        elif m := re.fullmatch(rf"the environment value of flag {Q} is changed to {Q}", text):
            self.state["clean"] = None
            value = urllib.parse.quote(json.dumps(m[2]))
            self.http(f"{self.control}/change?flag={urllib.parse.quote(m[1])}&value={value}", method="POST")
        elif m := re.fullmatch(rf"a String-flag with key {Q} and a default value {Q}", text):
            self.key, self.default = m[1], m[2]
        elif m := re.fullmatch(rf"the flag is evaluated for identity {Q}", text):
            self.evaluate(m[1], [])
        elif m := re.fullmatch(rf"the flag is evaluated for identity {Q} with trait {Q} = {Q}", text):
            self.evaluate(m[1], [(m[2], m[3])])
        elif m := re.fullmatch(rf"the flag is evaluated for identity {Q} with traits {Q} = {Q} and {Q} = {Q}", text):
            self.evaluate(m[1], [(m[2], m[3]), (m[4], m[5])])
        elif m := re.fullmatch(rf"the flag is evaluated for identity {Q} with trait {Q} of type {Q} = {Q}", text):
            self.evaluate(m[1], [(m[2], typed(m[3], m[4]))])
        elif m := re.fullmatch(rf"the flag is evaluated for identity {Q} with (\w+) trait {Q} = {Q}", text):
            self.evaluate(m[1], [(m[3], typed(m[2], m[4]))])
        elif text == "the flag is evaluated without an identity":
            self.evaluate(None, [])
        elif m := re.fullmatch(rf"the flag value should be {Q}", text):
            if self.value() != m[1]:
                raise Failure(f"value {self.value()!r}, want {m[1]!r}")
        elif m := re.fullmatch(rf"within (\d+) seconds the flag value should become {Q}", text):
            deadline = time.monotonic() + int(m[1])
            while self.value() != m[2]:
                if time.monotonic() > deadline:
                    raise Failure(f"value {self.value()!r} after {m[1]}s, want {m[2]!r}")
                time.sleep(0.25)
                self.evaluate(*self.last)
        elif text in ("the flag should be enabled", "the flag should be disabled"):
            want = text.endswith("enabled")
            if self.flag is None or self.flag["enabled"] is not want:
                raise Failure(f"flag {self.flag and self.flag['enabled']}, want enabled={want}")
        elif m := re.fullmatch(rf"the disabled flag's configured value should be {Q}", text):
            if self.flag is None or self.flag["enabled"] or self.value() != m[1]:
                raise Failure(f"flag {self.flag}, want disabled with value {m[1]!r}")
        else:
            raise Failure(f"step not in features/STEPS.md: {text!r}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--proxy", default="http://localhost:8000")
    parser.add_argument("--control", default="http://localhost:8080")
    parser.add_argument("features", nargs="*", type=Path, help="default: features/*.feature")
    args = parser.parse_args()

    state: dict = {}
    total = failed = 0
    for path in args.features or sorted((ROOT / "features").glob("*.feature")):
        doc = Parser().parse(path.read_text(encoding="utf-8"))
        doc["uri"] = path.name
        ran = bad = 0
        for pickle in Compiler().compile(doc):
            if "@remote" not in {t["name"] for t in pickle["tags"]}:
                continue
            ran += 1
            run = Run(args.proxy.rstrip("/"), args.control.rstrip("/"), state)
            try:
                for s in pickle["steps"]:
                    run.step(s["text"])
            except (Failure, urllib.error.URLError, KeyError, ValueError) as e:
                bad += 1
                state["clean"] = None
                print(f"FAIL {path.name}: {pickle['name']}: {e}", file=sys.stderr)
        print(f"{path.name}: {ran - bad}/{ran} @remote pickles pass")
        total, failed = total + ran, failed + bad
    print(f"total: {total - failed}/{total} pass")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

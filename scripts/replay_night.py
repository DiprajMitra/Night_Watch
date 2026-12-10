#!/usr/bin/env python3
"""Replay a practice night against a running service and diff every answer.

Usage:
    python scripts/replay_night.py [path/to/Night_Watch_Night_0.json] [--base URL] [--order seq|wave]

Default base URL is http://127.0.0.1:8000.

Exit code 0 means every delivery matched the expected status and body.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_NIGHT = REPO_ROOT / "problem_set" / "Night_Watch_Night_0.json"


def request(base: str, method: str, path: str, body: Any = None) -> tuple[int, Any]:
    url = f"{base.rstrip('/')}{path}"
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read()
            status = resp.status
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        status = exc.code
    try:
        return status, json.loads(raw)
    except json.JSONDecodeError:
        return status, raw.decode(errors="replace")


def wave_order(deliveries: list[dict]) -> list[dict]:
    """Order deliveries by their wave order, as the grader sends them."""
    by_seq = {d["event"]["seq"]: d for d in deliveries}
    ordered: list[dict] = []
    seen: set[int] = set()

    for wave in ("seq", "ooo"):
        pass

    # Deliveries carry a "wave" tag and, for out-of-order waves, a "block" plus the
    # night's "waves" list giving the order within the block.
    blocks: dict[tuple[str, int], list[int]] = {}
    for d in deliveries:
        if d.get("wave") == "ooo":
            blocks.setdefault((d["wave"], d.get("block", 0)), []).append(d["event"]["seq"])

    seq_wave = [d for d in deliveries if d.get("wave") == "seq"]
    seq_wave.sort(key=lambda d: d["event"]["seq"])
    ordered.extend(seq_wave)

    night_waves = _night_waves()
    for wave in night_waves:
        if wave.get("kind") != "ooo":
            continue
        for block_index, seq in enumerate(wave.get("order", [])):
            for d in deliveries:
                if d["event"]["seq"] == seq:
                    ordered.append(d)
    return ordered


def _night_waves() -> list[dict]:
    return _NIGHT_WAVES


def compare(expected: Any, actual: Any, path: str = "") -> list[str]:
    """Field-by-field diff, mimicking the grader: only the graded fields count."""
    diffs: list[str] = []
    if isinstance(expected, dict) and isinstance(actual, dict):
        for key in expected:
            if key not in actual:
                diffs.append(f"{path}.{key}: MISSING (expected {expected[key]!r})")
            else:
                diffs.extend(compare(expected[key], actual[key], f"{path}.{key}"))
    elif expected != actual:
        diffs.append(f"{path}: expected {expected!r}, got {actual!r}")
    return diffs


def main() -> int:
    global _NIGHT_WAVES

    ap = argparse.ArgumentParser()
    ap.add_argument("night", nargs="?", default=str(DEFAULT_NIGHT))
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--order", choices=["seq", "wave"], default="wave")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    night = json.loads(Path(args.night).read_text())
    _NIGHT_WAVES = night.get("waves", [])
    deliveries = night["deliveries"]

    if args.order == "seq":
        deliveries = sorted(deliveries, key=lambda d: d["event"]["seq"])

    status, body = request(args.base, "GET", "/health")
    print(f"GET /health -> {status} {body}")
    if status != 200:
        print("health check failed; aborting", file=sys.stderr)
        return 1

    failures = 0
    for delivery in deliveries:
        event = delivery["event"]
        seq = event["seq"]
        want_status = delivery["status"]
        want_body = delivery["body"]

        got_status, got_body = request(args.base, "POST", "/decide", event)

        problems: list[str] = []
        if got_status != want_status:
            problems.append(f"status: expected {want_status}, got {got_status}")
        problems.extend(compare(want_body, got_body, "body"))

        if problems:
            failures += 1
            print(f"\nFAIL seq={seq} type={event['type']}")
            for p in problems:
                print(f"  {p}")
            if args.verbose:
                print(f"  got body: {json.dumps(got_body, indent=2)}")
        else:
            print(f"ok   seq={seq} type={event['type']} -> {got_status}")

    print(f"\n{len(deliveries) - failures}/{len(deliveries)} deliveries matched")
    if failures:
        print("REPLAY FAILED", file=sys.stderr)
    return 1 if failures else 0


_NIGHT_WAVES: list[dict] = []

if __name__ == "__main__":
    raise SystemExit(main())

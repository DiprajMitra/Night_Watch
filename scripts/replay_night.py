#!/usr/bin/env python3
"""Replay a practice night against a running service and diff every answer.

Usage:
    python scripts/replay_night.py [path/to/Night_Watch_Night_0.json] [--base URL]
                                   [--order seq|wave]

Default base URL is http://127.0.0.1:8000.

Exit code 0 means every delivery matched the expected status and body.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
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
    """Order deliveries by their wave order, as the grader sends them.

    Deliveries carry a "wave" tag. The "seq" wave is the in-order stream and is
    delivered in ascending seq. Each "ooo" wave in the night's "waves" list names
    the seqs of a block that arrives out of order, in the order the grader sends
    them.

    The block sits **at the position of its own seqs**, not at the end of the
    night. Night 0's block is seqs 3 and 4, so the grader sends 1, 2, 4, 3,
    5, 6, 7 - the block lands just before seq 5, where its seqs belong.
    """
    by_seq = {d["event"]["seq"]: d for d in deliveries}

    seq_stream = sorted(
        (d for d in deliveries if d.get("wave") != "ooo"),
        key=lambda d: d["event"]["seq"],
    )

    # The out-of-order blocks, in the order the night's "waves" list names them.
    blocks: list[list[int]] = []
    for wave in _night_waves():
        if wave.get("kind") != "ooo":
            continue
        block = [seq for seq in wave.get("order", []) if seq in by_seq]
        if block:
            blocks.append(block)

    ordered: list[dict] = []
    for delivery in seq_stream:
        seq = delivery["event"]["seq"]
        # A block whose seqs all come BEFORE this one goes here.
        for block in list(blocks):
            if max(block) < seq:
                ordered.extend(by_seq[s] for s in block)
                blocks.remove(block)
        ordered.append(delivery)

    # Any block the seq stream did not place.
    for block in blocks:
        ordered.extend(by_seq[s] for s in block)

    # Anything the waves did not name at all.
    for delivery in deliveries:
        if delivery not in ordered:
            ordered.append(delivery)
    return ordered


def ooo_blocks(deliveries: list[dict]) -> list[list[int]]:
    """The out-of-order blocks of the night, each in the grader's order."""
    by_seq = {d["event"]["seq"]: d for d in deliveries}
    blocks: list[list[int]] = []
    for wave in _night_waves():
        if wave.get("kind") != "ooo":
            continue
        block = [seq for seq in wave.get("order", []) if seq in by_seq]
        if block:
            blocks.append(block)
    return blocks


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
    answers: dict[int, tuple[int, Any]] = {}

    # The out-of-order block is sent CONCURRENTLY, the way the grader sends
    # it. The service waits up to gap_timeout_ms for the missing seq, so the
    # late event has to arrive while the early one is still waiting. Send the
    # block one delivery at a time and the service will have given up on the
    # missing seq by the time it arrives.
    blocks = ooo_blocks(deliveries) if args.order == "wave" else []
    block_of: dict[int, list[int]] = {}
    for block in blocks:
        for seq in block:
            block_of[seq] = block

    sent_blocks: set[int] = set()
    for delivery in deliveries:
        seq = delivery["event"]["seq"]
        block = block_of.get(seq)
        if block is None:
            answers[seq] = request(args.base, "POST", "/decide", delivery["event"])
            continue
        if id(block) in sent_blocks:
            continue
        sent_blocks.add(id(block))

        threads: list[threading.Thread] = []
        for member in block:
            member_delivery = next(d for d in deliveries if d["event"]["seq"] == member)
            thread = threading.Thread(
                target=lambda s=member, e=member_delivery["event"]: answers.__setitem__(
                    s, request(args.base, "POST", "/decide", e)
                )
            )
            thread.start()
            threads.append(thread)
        for thread in threads:
            thread.join()

    for delivery in deliveries:
        event = delivery["event"]
        seq = event["seq"]
        want_status = delivery["status"]
        want_body = delivery["body"]

        got_status, got_body = answers[seq]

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

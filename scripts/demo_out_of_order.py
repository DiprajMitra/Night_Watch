#!/usr/bin/env python3
"""Deliver one night against a live service, out of order, and show that the
answers do not change.

Usage:
    python scripts/demo_out_of_order.py [night.json] [--base URL] [--in-order]
                                         [--session ID]

The default is the night's own wave order: the out-of-order block (seqs 3 and
4) is delivered with seq 4 FIRST, exactly as the grader sends it. With
``--in-order`` the same night is sent in ascending seq order instead.

The out-of-order block is delivered CONCURRENTLY, not one after the other.
That is what the grader does, and it matters: the service waits up to
``gap_timeout_ms`` (1500 ms) for the missing seq, so seq 3 has to arrive while
seq 4 is still waiting. Send seq 4 all the way to its answer first and the
service will have given up on seq 3, skipped it, and answered seq 4 alone -
which is the specified behaviour, not a bug, but it does not demo the buffer.

Each run uses a fresh ``session_id`` unless one is given, so the demo can be
repeated without the second run replaying the first run's answers.

Both runs print the same table: one line per delivery, with the decision the
service gave. The point of the demo is that the two tables are identical -
the service buffered the early event, waited for the gap to fill, and then
decided both events in seq order.

Exit code 0 means every delivery was answered 200.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_NIGHT = REPO_ROOT / "problem_set" / "Night_Watch_Night_0.json"


def post(base: str, event: dict[str, Any]) -> tuple[int, Any]:
    """Send one event to /decide.

    Args:
        base: The service's base URL.
        event: The event to send.

    Returns:
        The status and the parsed body.
    """
    url = f"{base.rstrip('/')}/decide"
    data = json.dumps(event).encode()
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            return exc.code, json.loads(raw)
        except json.JSONDecodeError:
            return exc.code, raw.decode(errors="replace")


def wave_order(night: dict[str, Any]) -> list[int]:
    """The seqs in the order the grader sends them.

    A delivery tagged ``wave: "seq"`` is the in-order stream. A delivery
    tagged ``wave: "ooo"`` belongs to an out-of-order block, and the night's
    "waves" list gives the order the grader sends that block in.

    The block sits **at the position of its own seqs**, not at the end of the
    night: the ooo block in Night 0 is seqs 3 and 4, so the grader sends
    1, 2, 4, 3, 5, 6, 7. The seqs before the block go first, then the block
    in its given order, then the rest of the seq stream.

    Args:
        night: The night's JSON.

    Returns:
        The seqs, in delivery order.
    """
    by_seq = {d["event"]["seq"]: d for d in night["deliveries"]}

    seq_stream = sorted(d["event"]["seq"] for d in night["deliveries"] if d.get("wave") != "ooo")

    # The out-of-order blocks, in the order the night's "waves" list names them.
    blocks: list[list[int]] = []
    for wave in night.get("waves", []):
        if wave.get("kind") != "ooo":
            continue
        block = [seq for seq in wave.get("order", []) if seq in by_seq]
        if block:
            blocks.append(block)

    ordered: list[int] = []
    for seq in seq_stream:
        # A block whose seqs all come BEFORE this one goes here, just ahead of
        # the rest of the seq stream. Night 0's block is seqs 3 and 4, so it
        # lands just before seq 5: 1, 2, 4, 3, 5, 6, 7.
        for block in list(blocks):
            if max(block) < seq:
                ordered.extend(block)
                blocks.remove(block)
        ordered.append(seq)

    # Any block the seq stream did not place.
    for block in blocks:
        ordered.extend(block)

    # Anything the waves did not name at all.
    for delivery in night["deliveries"]:
        seq = delivery["event"]["seq"]
        if seq not in ordered:
            ordered.append(seq)
    return ordered


def ooo_blocks(night: dict[str, Any]) -> list[list[int]]:
    """The out-of-order blocks of the night, each in the grader's order.

    Args:
        night: The night's JSON.

    Returns:
        The blocks, as lists of seqs.
    """
    by_seq = {d["event"]["seq"]: d for d in night["deliveries"]}
    blocks: list[list[int]] = []
    for wave in night.get("waves", []):
        if wave.get("kind") != "ooo":
            continue
        block = [seq for seq in wave.get("order", []) if seq in by_seq]
        if block:
            blocks.append(block)
    return blocks


def deliver(
    base: str,
    by_seq: dict[int, dict[str, Any]],
    order: list[int],
    blocks: list[list[int]],
    results: dict[int, tuple[int, Any]],
) -> None:
    """Deliver the night, sending each out-of-order block concurrently.

    Everything outside a block is sent one at a time. A block is sent all at
    once, in the block's order, because that is what the grader does - the
    early event arrives while the late one is still waiting for its turn.

    Args:
        base: The service's base URL.
        by_seq: The events, by seq.
        order: The delivery order.
        blocks: The out-of-order blocks.
        results: Filled in with the answers, by seq.
    """
    block_of: dict[int, list[int]] = {}
    for block in blocks:
        for seq in block:
            block_of[seq] = block

    sent_blocks: set[int] = set()
    for seq in order:
        block = block_of.get(seq)
        if block is None:
            results[seq] = post(base, by_seq[seq])
            continue
        if id(block) in sent_blocks:
            # The rest of this block is already on its way.
            continue
        sent_blocks.add(id(block))

        # Send the whole block at once, each in its own thread.
        threads: list[threading.Thread] = []
        for member in block:
            thread = threading.Thread(
                target=lambda m=member: results.__setitem__(m, post(base, by_seq[m]))
            )
            thread.start()
            threads.append(thread)
        for thread in threads:
            thread.join()


def main() -> int:
    """Run the night once and print the answers.

    Returns:
        0 if every delivery was answered 200, 1 otherwise.
    """
    ap = argparse.ArgumentParser()
    ap.add_argument("night", nargs="?", default=str(DEFAULT_NIGHT))
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--in-order", action="store_true", help="send the night in ascending seq order")
    ap.add_argument("--session", default="", help="the session id to use (default: a fresh one)")
    args = ap.parse_args()

    night = json.loads(Path(args.night).read_text())
    by_seq = {d["event"]["seq"]: d["event"] for d in night["deliveries"]}

    # A fresh session id per run, so the demo can be repeated and the second
    # run is a NEW night rather than a replay of the first one's answers.
    session_id = args.session or f"demo-{int(time.time())}"
    for event in by_seq.values():
        event["session_id"] = session_id

    if args.in_order:
        order = sorted(by_seq)
        blocks: list[list[int]] = []
        label = "in ascending seq order"
    else:
        order = wave_order(night)
        blocks = ooo_blocks(night)
        label = "in the night's wave order"

    print(f"-- session {session_id} --")
    print(f"-- delivering {len(order)} events {label} --")
    print(f"-- delivery order: {order}")
    if blocks:
        print(f"-- out-of-order block(s) sent concurrently: {blocks}")
    print()

    results: dict[int, tuple[int, Any]] = {}
    deliver(args.base, by_seq, order, blocks, results)

    failures = 0
    for seq in order:
        status, body = results[seq]
        if status != 200:
            failures += 1
            print(f"seq {seq}: HTTP {status} {json.dumps(body)}")
            continue
        print(
            f"seq {seq} {by_seq[seq]['type']:<13} -> {body['decision']:<8}"
            f" {json.dumps(body.get('reason_codes'))}"
        )

    print()
    if failures:
        print(f"{failures} delivery/deliveries failed", file=sys.stderr)
        return 1
    print("every delivery was answered 200")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

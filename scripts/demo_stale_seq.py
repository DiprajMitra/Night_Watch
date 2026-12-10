#!/usr/bin/env python3
"""Show the gap timeout and the STALE_SEQ it produces.

Usage:
    python scripts/demo_stale_seq.py [night.json] --base URL [--session ID]

The night opens, and then seq 3 arrives while seq 2 is still missing. The
service buffers seq 3 and waits up to ``gap_timeout_ms`` (1500 ms) for seq 2.
When the wait expires the missing seq is SKIPPED - the night moves on - and a
late seq 2 is a STALE_SEQ, because the night has already moved past it.

This is the specified behaviour (Problem Statement section 9), not a bug: a
skipped event is never processed later.

Exit code 0 if the late event was answered 409 STALE_SEQ.
"""

from __future__ import annotations

import argparse
import json
import sys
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


def main() -> int:
    """Run the scenario.

    Returns:
        0 if the late event was answered 409 STALE_SEQ, 1 otherwise.
    """
    ap = argparse.ArgumentParser()
    ap.add_argument("night", nargs="?", default=str(DEFAULT_NIGHT))
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--session", default="")
    args = ap.parse_args()

    night = json.loads(Path(args.night).read_text())
    by_seq = {d["event"]["seq"]: d["event"] for d in night["deliveries"]}
    session_id = args.session or f"demo-stale-{int(time.time())}"

    def event_of(seq: int) -> dict[str, Any]:
        return {**by_seq[seq], "session_id": session_id}

    print(f"-- session {session_id} --")
    status, _ = post(args.base, event_of(1))
    print(f"seq 1 SESSION_START -> HTTP {status}")
    if status != 200:
        print("could not open the night", file=sys.stderr)
        return 1

    print("seq 3 arrives while seq 2 is still missing; the night buffers it")
    print("and waits up to gap_timeout_ms (1500 ms) for seq 2...")
    status, body = post(args.base, event_of(3))
    print(f"seq 3 LOGIN         -> HTTP {status} {body.get('decision', body)}")

    print("...the wait expired, seq 2 was skipped, and the night moved on.")
    print("seq 2 arrives late, behind the night:")
    status, body = post(args.base, event_of(2))
    print(f"seq 2 LOGIN         -> HTTP {status} {json.dumps(body)}")

    if status != 409 or body.get("error") != "STALE_SEQ":
        print(f"expected 409 STALE_SEQ, got HTTP {status} {body}", file=sys.stderr)
        return 1
    print()
    print("a skipped seq is never processed later - that is the specification")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

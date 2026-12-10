#!/usr/bin/env python3
"""Open a night under a given session id and take it up to a chosen seq.

Usage:
    python scripts/demo_primed_session.py [night.json] --base URL --session ID
                                           [--up-to SEQ]

The demo's idempotency section needs a session where seq 6 has NOT been
answered yet, so that it can answer it, and then answer it AGAIN. This opens
the night, replays the deliveries up to (but not including) ``--up-to``, and
leaves the session ready for that seq.

Exit code 0 means every delivery was answered 200.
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
    """Prime the session.

    Returns:
        0 if every delivery was answered 200, 1 otherwise.
    """
    ap = argparse.ArgumentParser()
    ap.add_argument("night", nargs="?", default=str(DEFAULT_NIGHT))
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--session", required=True)
    ap.add_argument("--up-to", type=int, default=6, help="the seq to leave unanswered")
    args = ap.parse_args()

    night = json.loads(Path(args.night).read_text())
    by_seq = {d["event"]["seq"]: d["event"] for d in night["deliveries"]}

    failures = 0
    for seq in sorted(by_seq):
        if seq >= args.up_to:
            break
        event = dict(by_seq[seq])
        event["session_id"] = args.session
        status, body = post(args.base, event)
        if status != 200:
            failures += 1
            print(f"seq {seq}: HTTP {status} {json.dumps(body)}")
            continue
        print(f"seq {seq} {event['type']:<13} -> {body['decision']}")

    print()
    if failures:
        print(f"{failures} delivery/deliveries failed", file=sys.stderr)
        return 1
    print(f"session {args.session} is ready; seq {args.up_to} is unanswered")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

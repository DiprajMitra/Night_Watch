"""The exact `facts` map expected on Night 0, seq 6 (the TRANSFER).

Source of truth: `problem_set/Night_Watch_Night_0.json`, delivery seq 6, body.facts.
Corroborated by Rule Language PDF section 1.5 (the facts map the live rules read)
and DESIGN.md section 6.

This map is graded value by value. A missing key is a lost check, so it is pinned
here as a separate fixture rather than being re-derived from the JSON at test time:
if the JSON ever changed, this file would still hold what the grader expects.

Why these four keys and no others (live ruleset R-2, both rules enabled):

* R-ATO-02 reads ``f.mins_since_sim_swap``, ``counterparty.is_new``, ``event.amount``
  and ``f.out_count_10m``.
* R-ATO-03 reads ``f.failed_logins_45m`` and ``f.mins_since_sim_swap``.

``event.*`` fields are never echoed. ``counterparty.first_seen_days`` is absent
because no rule reads it (and ``first_seen`` is null anyway). ``txn.hour``,
``txn.geo_is_home``, ``txn.amount_pct_of_monthly_avg`` and ``account.balance`` are
absent because no rule reads them.

Two values are easy to get wrong and are pinned deliberately:

* ``f.out_count_10m`` is **0**, not missing - it is a count feature, and counts
  that find nothing are 0.
* ``counterparty.is_new`` is **true**, because ``counterparty.first_seen`` is null.
"""

from __future__ import annotations

from typing import Any

EXPECTED_FACTS_SEQ6: dict[str, Any] = {
    "f.mins_since_sim_swap": 15,
    "counterparty.is_new": True,
    "f.out_count_10m": 0,
    "f.failed_logins_45m": 2,
}

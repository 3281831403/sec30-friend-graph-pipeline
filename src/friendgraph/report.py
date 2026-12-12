"""Run summary (the incident-ticket footer).

The summary is a flat, fixed shape of exactly eleven columns: intake
acceptance/rejection counters with per-reason buckets, the accepted record
total, the resident cache keys, request and emitted-hit tallies, cache
hit/miss counters, the largest affinity seen among accepted records and the
format version.  Every field is derived from deterministic state and no wall
clock reading or random value is included, so the same batch replayed twice
renders byte identical footer text.  Rendering is canonical sorted JSON.
"""

from __future__ import annotations

import json

from . import VERSION


def build(state):
    """Collect the counters for a run."""
    stats = state.get("stats", {})
    cache = state["cache"]
    records = state["records"]
    return {
        "accepted": int(stats.get("accepted", len(records))),
        "rejected": int(stats.get("rejected", 0)),
        "reject_reasons": dict(sorted(stats.get("reject_reasons", {}).items())),
        "records": len(records),
        "keys": cache.keys(),
        "requests": int(stats.get("requests", 0)),
        "hits": int(stats.get("hits", 0)),
        "cache_hits": int(cache.hits),
        "cache_misses": int(cache.misses),
        "largest_affinity": max(
            (record["affinity"] for record in records), default=0
        ),
        "version": VERSION,
    }


def render(report):
    """Render a summary as canonical JSON text."""
    return json.dumps(report, indent=1, sort_keys=True)

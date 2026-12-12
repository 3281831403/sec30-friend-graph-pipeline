"""Run summary (the footer pasted into incident tickets).

The summary is a flat, deterministic set of eleven counters.  It deliberately
contains no wall-clock or elapsed reading: two runs over the same batch must
render byte-identical footers, and a refused condition must leave every
counter untouched.
"""

from __future__ import annotations

import json

from . import VERSION


def build(state):
    """Collect the eleven footer counters for a run."""
    stats = state["stats"]
    cache_stats = state["cache"].stats()
    records = state["records"]
    largest_affinity = 0
    for record in records:
        affinity = record.get("affinity", 0)
        if affinity > largest_affinity:
            largest_affinity = affinity
    return {
        "accepted": int(stats.get("accepted", 0)),
        "rejected": int(stats.get("rejected", 0)),
        "reject_reasons": dict(stats.get("reject_reasons", {})),
        "records": len(records),
        "keys": state["cache"].keys(),
        "requests": int(stats.get("requests", 0)),
        "hits": int(stats.get("hits", 0)),
        "cache_hits": int(cache_stats.get("hits", 0)),
        "cache_misses": int(cache_stats.get("misses", 0)),
        "largest_affinity": int(largest_affinity),
        "version": VERSION,
    }


def render(report):
    """Render a summary as canonical JSON text."""
    return json.dumps(report, indent=1, sort_keys=True, ensure_ascii=False)

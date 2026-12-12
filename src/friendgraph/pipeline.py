"""End to end wiring.

``build`` turns a batch of raw lines into the state every later call works
against; ``search`` answers one condition; ``summarize`` and ``text`` expose
the run summary.

Two separate meters keep the two ledgers apart, as the data team requires:
the build meter accounts for intake and index work (and is the meter a caller
hands to :func:`build`), while the state's own meter accounts only for
condition answering.  Neither stage can book work onto the other account.

The intake is fed one line at a time so a very large batch never has to be
materialised twice, which keeps peak memory flat when the collector replays a
busy hour.
"""

from __future__ import annotations

from . import Meter
from . import cache as cache_mod
from . import index as index_mod
from . import ingest as ingest_mod
from . import query as query_mod
from . import report as report_mod

DEFAULT_CAPACITY = 8


def build(lines, capacity=DEFAULT_CAPACITY, meter=None):
    """Build the state for a batch of raw lines."""
    build_meter = meter if meter is not None else Meter()
    records, reasons = ingest_mod.parse_lines(lines, meter=build_meter)
    index_obj = index_mod.build(records, meter=build_meter)
    return {
        "capacity": capacity,
        "records": records,
        "index": index_obj,
        "cache": cache_mod.Cache(capacity),
        # Query ledger is always a fresh account, never the build meter.
        "meter": Meter(),
        "stats": {
            "accepted": len(records),
            "rejected": sum(reasons.values()),
            "reject_reasons": reasons,
            "requests": 0,
            "hits": 0,
        },
    }


def search(state, spec):
    """Answer one condition.

    Returns ``{"ok": True, "hits": [...]}`` for a valid condition and
    ``{"ok": False, "reason": code, "hits": []}`` for a refused one.  A
    refused condition touches no counter, cache, meter or exported structure.
    """
    ok, reason = query_mod.validate(spec)
    if not ok:
        return {"ok": False, "reason": reason, "hits": []}
    hits = query_mod.run(
        state["index"], state["cache"], spec, meter=state.get("meter")
    )
    stats = state.get("stats")
    if not isinstance(stats, dict):
        stats = {}
        state["stats"] = stats
    stats["requests"] = int(stats.get("requests", 0)) + 1
    stats["hits"] = int(stats.get("hits", 0)) + len(hits)
    return {"ok": True, "hits": hits}


def summarize(state):
    """Return the run summary for a state."""
    return report_mod.build(state)


def text(state):
    """Return the rendered run summary for a state."""
    return report_mod.render(report_mod.build(state))

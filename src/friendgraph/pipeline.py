"""End to end wiring.

``build`` turns a batch of raw lines into the state every later call works
against; ``search`` answers one condition; ``summarize`` and ``text`` expose
the run summary.

The intake/build ledger (the meter handed to :func:`build`) and the query
ledger (``state["meter"]``) are deliberately separate accounts: work spent
getting edges into the graph is never billed to a lookup, and vice versa.
A malformed condition is refused by :func:`friendgraph.query.validate` before
it reaches the query ledger, the cache or any request/hit counter.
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
    intake_meter = meter if meter is not None else Meter()
    records, reasons = ingest_mod.parse_lines(lines, meter=intake_meter)
    index_obj = index_mod.build(records, meter=intake_meter)
    rejected = sum(reasons.values())
    return {
        "capacity": int(capacity),
        "records": records,
        "index": index_obj,
        "cache": cache_mod.Cache(capacity),
        # Dedicated query ledger, independent of the intake/build meter.
        "meter": Meter(),
        "stats": {
            "seen": len(lines),
            "accepted": len(records),
            "rejected": rejected,
            "reject_reasons": reasons,
            "requests": 0,
            "hits": 0,
        },
    }


def search(state, spec):
    """Answer one condition; ``{"ok": bool, "reason": str, "hits": [...]}``."""
    ok, reason = query_mod.validate(spec)
    if not ok:
        # Whole-condition refusal: no ledger, cache or counter movement.
        return {"ok": False, "reason": reason, "hits": []}
    hits = query_mod.run(
        state["index"], state["cache"], spec, meter=state["meter"]
    )
    state["stats"]["requests"] += 1
    state["stats"]["hits"] += len(hits)
    return {"ok": True, "reason": "", "hits": hits}


def summarize(state):
    """Return the run summary for a state."""
    return report_mod.build(state)


def text(state):
    """Return the rendered run summary for a state."""
    return report_mod.render(report_mod.build(state))

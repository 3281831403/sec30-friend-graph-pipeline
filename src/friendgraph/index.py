"""Lookup structures over accepted records.

Postings are filed under the entity (``node``) and each posting list is kept
in answer order: newest event first (``at`` descending, then ``id``
ascending), which is exactly the order a floor question emits after its
filters.  Every record also carries its numeric ladder rank so a floor question
compares integers instead of strings.  Unknown ladder names rank with the
lowest rung (intake rejects them before they ever reach this module).

Serialisation is a deterministic, compact, lossless columnar JSON envelope
(``magic`` ``FRD1``): repeated entity and ladder names are dictionary coded and
timestamps are delta encoded from the batch minimum.  There is no clock and
no randomness in the bytes, so rebuilding the same batch twice, or rewriting a
restored payload, yields exactly the same bytes.
"""

from __future__ import annotations

import json

from . import PHASES, RANK, Meter

_MAGIC = "FRD1"


def rank_of(name):
    """Numeric rank for a ladder name; unknown names sort with the lowest one."""
    return RANK.get(name, 0)


def _structure(records):
    """Build the in-memory lookup tables for a list of record dicts."""
    postings = {}
    for record in records:
        postings.setdefault(record["node"], []).append(record["id"])
    for ids in postings.values():
        # Same total order as the reference answer assembly.
        ids.sort(key=lambda rid: (-records[rid]["at"], rid))

    ranks = [rank_of(record["tie"]) for record in records]
    by_floor = {rank: [] for rank in range(len(PHASES))}
    for record, rank in zip(records, ranks):
        by_floor[rank].append(record["id"])
    return {
        "records": records,
        "postings": postings,
        "ranks": ranks,
        "by_floor": by_floor,
        "vocab": sorted(postings),
    }


def build(records, meter=None):
    """Build the lookup structures; one unit is charged per record filed."""
    meter = meter if meter is not None else Meter()
    records = list(records)
    for _record in records:
        meter.charge(1)
    return _structure(records)


def serialize(index):
    """Write the lookup structures out as deterministic compact bytes."""
    records = index["records"]
    nodes = sorted({record["node"] for record in records})
    node_index = {name: position for position, name in enumerate(nodes)}
    base = min((record["at"] for record in records), default=0)
    rows = [
        [
            record["id"],
            record["at"] - base,
            node_index[record["node"]],
            record["affinity"],
            RANK.get(record["tie"], 0),
            record["note"],
        ]
        for record in records
    ]
    payload = {
        "magic": _MAGIC,
        "base": base,
        "nodes": nodes,
        "ties": list(PHASES),
        "rows": rows,
    }
    return json.dumps(
        payload, separators=(",", ":"), sort_keys=True, ensure_ascii=False
    ).encode("utf-8")


def deserialize(data):
    """Rebuild lookup structures from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if not isinstance(payload, dict) or payload.get("magic") != _MAGIC:
        raise ValueError("unknown payload")
    nodes = payload["nodes"]
    ties = payload["ties"]
    base = int(payload.get("base", 0))
    records = []
    for row in payload["rows"]:
        record_id, delta, node_pos, affinity, tie_pos, note = row
        records.append(
            {
                "id": int(record_id),
                "at": base + int(delta),
                "node": nodes[int(node_pos)],
                "affinity": int(affinity),
                "tie": ties[int(tie_pos)],
                "note": note,
            }
        )
    return _structure(records)

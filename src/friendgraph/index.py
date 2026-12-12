"""Lookup structures over accepted records.

Postings are filed under the entity and kept newest first (``(-at, id)``
order), so a floor question walks only the one entity it asked about and can
stop as soon as the limit is reached.  Every record also carries a numeric
rank for its ladder name, so a floor never compares strings during a query;
the rank table is the complete four-phase table (an earlier revision dropped
the ``friend`` entry and silently ranked it as acquaintance).

Serialisation is a compact, self-describing and fully deterministic binary
form: a magic and version header, vocabulary tables for the repeated entity
and note strings, fixed slot record rows and varint entity postings.  No wall
clock value and no randomness is written, so two exports of the same index
are byte identical, and :func:`deserialize` rebuilds an index that serialises
back to the identical byte string.

One unit is charged per record filed.
"""

from __future__ import annotations

import struct
import zlib

from . import ENTITY_KEY, PHASE_KEY, PHASES, RANK, Meter

_MAGIC = b"FRD2"
_VERSION = 1
_CRC_SIZE = 4


def rank_of(name):
    """Numeric rank for a ladder name; unknown names sort with the lowest one."""
    return RANK.get(name, 0)


def _best_first(records, identifiers):
    """Sort posting ids in the global answer order: newest at, then id."""
    identifiers.sort(key=lambda identifier: (-records[identifier]["at"], identifier))
    return identifiers


def _structure(records, postings):
    ranks = [rank_of(record[PHASE_KEY]) for record in records]
    by_floor = {rank: [] for rank in range(len(PHASES))}
    for record, rank in zip(records, ranks):
        by_floor[rank].append(record["id"])
    ordered = {
        name: _best_first(records, list(identifiers))
        for name, identifiers in postings.items()
    }
    return {
        # The records list is the authoritative store; sharing it (rather
        # than shallow-copying every dict) keeps the large-batch peak flat.
        "records": records,
        "postings": ordered,
        "ranks": ranks,
        "by_floor": by_floor,
        "vocab": sorted(postings),
    }


def build(records, meter=None):
    """Build the lookup structures; one unit is charged per record filed."""
    meter = meter if meter is not None else Meter()
    postings = {}
    for record in records:
        meter.charge(1)
        postings.setdefault(record[ENTITY_KEY], []).append(record["id"])
    return _structure(records, postings)


# --------------------------------------------------------------------------- #
# Deterministic compact binary codec
# --------------------------------------------------------------------------- #

def _encode_varint(value):
    """Encode a non-negative integer as LEB128 bytes."""
    out = bytearray()
    while value >= 0x80:
        out.append((value & 0x7F) | 0x80)
        value >>= 7
    out.append(value)
    return bytes(out)


class _Reader:
    def __init__(self, data, pos=0):
        self.data = data
        self.pos = pos

    def byte(self):
        value = self.data[self.pos]
        self.pos += 1
        return value

    def varint(self):
        shift = 0
        value = 0
        while True:
            piece = self.byte()
            value |= (piece & 0x7F) << shift
            if not piece & 0x80:
                return value
            shift += 7

    def take(self, size):
        chunk = self.data[self.pos:self.pos + size]
        if len(chunk) != size:
            raise ValueError("truncated payload")
        self.pos += size
        return chunk


def _encode_text(text):
    raw = text.encode("utf-8")
    return _encode_varint(len(raw)) + raw


def serialize(index):
    """Write the lookup structures out as deterministic compact bytes."""
    out = bytearray()
    out += _MAGIC
    out.append(_VERSION)

    records = index["records"]
    entities = sorted({record[ENTITY_KEY] for record in records})
    notes = sorted({record["note"] for record in records})
    entity_pos = {name: pos for pos, name in enumerate(entities)}
    note_pos = {text: pos for pos, text in enumerate(notes)}

    out += _encode_varint(len(entities))
    for name in entities:
        out += _encode_text(name)
    out += _encode_varint(len(notes))
    for text in notes:
        out += _encode_text(text)

    out += _encode_varint(len(records))
    for record in records:
        out += _encode_varint(record["at"])
        out += _encode_varint(entity_pos[record[ENTITY_KEY]])
        out += _encode_varint(record["affinity"])
        out.append(rank_of(record[PHASE_KEY]))
        out += _encode_varint(note_pos[record["note"]])

    postings = sorted(index["postings"].items())
    out += _encode_varint(len(postings))
    for name, identifiers in postings:
        out += _encode_varint(entity_pos[name])
        out += _encode_varint(len(identifiers))
        for identifier in identifiers:
            out += _encode_varint(identifier)
    body = bytes(out)
    # Integrity trailer: any truncated or flipped export is refused on restore.
    return body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)


def deserialize(data):
    """Rebuild lookup structures from :func:`serialize` output.

    Any truncated, corrupted or foreign payload raises ``ValueError`` (or a
    codec error) instead of returning a half-built index.
    """
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError("unknown payload")
    if len(data) < len(_MAGIC) + 1 + _CRC_SIZE:
        raise ValueError("truncated payload")
    body = bytes(data[:-_CRC_SIZE])
    (expected_crc,) = struct.unpack(">I", bytes(data[-_CRC_SIZE:]))
    if zlib.crc32(body) & 0xFFFFFFFF != expected_crc:
        raise ValueError("checksum mismatch")
    reader = _Reader(body)
    if reader.take(len(_MAGIC)) != _MAGIC or reader.byte() != _VERSION:
        raise ValueError("unknown payload")

    entity_count = reader.varint()
    entities = [reader.take(reader.varint()).decode("utf-8") for _ in range(entity_count)]
    note_count = reader.varint()
    notes = [reader.take(reader.varint()).decode("utf-8") for _ in range(note_count)]

    record_count = reader.varint()
    records = []
    for identifier in range(record_count):
        at = reader.varint()
        entity = entities[reader.varint()]
        affinity = reader.varint()
        tie = PHASES[reader.byte()]
        note = notes[reader.varint()]
        records.append(
            {
                "id": identifier,
                "at": at,
                ENTITY_KEY: entity,
                "affinity": affinity,
                PHASE_KEY: tie,
                "note": note,
            }
        )

    postings = {}
    posting_count = reader.varint()
    for _ in range(posting_count):
        entity = entities[reader.varint()]
        count = reader.varint()
        postings[entity] = [reader.varint() for _ in range(count)]

    if reader.pos != len(body):
        raise ValueError("trailing payload")
    return _structure(records, postings)

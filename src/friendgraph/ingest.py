"""Intake for one semicolon separated line per Friend graph event.

Every line is validated against the same contract the reference oracle uses:
exactly five segments, a ten digit timestamp inside the merge window, a
lower-case entity name, a 1..999 affinity, one of the four ladder names and a
non-empty note whose whitespace is folded to single spaces and which is at most
``NOTE_MAX`` characters long.  A line that fails any check is refused and
counted under a stable reason code; it never becomes a record.

Returns ``(records, reasons)``.  ``reasons`` maps a short code to the number
of lines dropped for it; ids are assigned to accepted records in acceptance
order starting at 0, so a record's id is its position in the returned list.
"""

from __future__ import annotations

import re

from . import PHASES, Meter

DELIM = ";"
FIELDS = 5
AT_MIN = 1600000000
AT_MAX = 1900000000
NOTE_MAX = 160
NUM_MIN = 1
NUM_MAX = 999

# Stable refusal codes.  Each refused line contributes to exactly one code:
# the first check it fails, in segment order.
REASON_FIELDS = "bad_fields"
REASON_AT = "bad_at"
REASON_NODE = "bad_node"
REASON_NUM = "bad_num"
REASON_TIE = "bad_tie"
REASON_NOTE = "bad_note"

AT_PATTERN = re.compile(r"[0-9]{10}\Z")
NODE_PATTERN = re.compile(r"[a-z][a-z0-9._-]{2,31}\Z")
NUM_PATTERN = re.compile(r"[1-9][0-9]{0,2}\Z")

_TIE_NAMES = frozenset(PHASES)


def _fold_note(note):
    """Collapse every run of whitespace to one space and trim the ends."""
    return " ".join(note.split())


def parse_lines(lines, meter=None):
    """Split and validate raw lines into records.

    Each input line costs one unit (the stage examines every line).  Validation
    itself is plain field work and is not metered separately: the abstract
    ledger counts items examined, not the predicates evaluated on them.
    """
    meter = meter if meter is not None else Meter()
    records = []
    reasons = {}

    def refuse(code):
        reasons[code] = reasons.get(code, 0) + 1

    for line in lines:
        meter.charge(1)
        if not isinstance(line, str):
            refuse(REASON_FIELDS)
            continue
        text = line.strip()
        parts = text.split(DELIM)
        if len(parts) != FIELDS:
            refuse(REASON_FIELDS)
            continue

        at_text, entity, num_text, ladder, raw_note = parts

        if not AT_PATTERN.match(at_text):
            refuse(REASON_AT)
            continue
        at = int(at_text)
        if at < AT_MIN or at > AT_MAX:
            refuse(REASON_AT)
            continue

        if not NODE_PATTERN.fullmatch(entity):
            refuse(REASON_NODE)
            continue

        if not NUM_PATTERN.match(num_text):
            refuse(REASON_NUM)
            continue
        affinity = int(num_text)
        if affinity < NUM_MIN or affinity > NUM_MAX:
            refuse(REASON_NUM)
            continue

        if ladder not in _TIE_NAMES:
            refuse(REASON_TIE)
            continue

        note = _fold_note(raw_note)
        if not note or len(note) > NOTE_MAX:
            refuse(REASON_NOTE)
            continue

        records.append(
            {
                "id": len(records),
                "at": at,
                "node": entity,
                "affinity": affinity,
                "tie": ladder,
                "note": note,
            }
        )

    return records, reasons

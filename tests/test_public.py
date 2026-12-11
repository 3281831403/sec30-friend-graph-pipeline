"""Public checks for the Friend graph pipeline.

The batch below is generated deterministically, so a failure is reproducible.
Nothing here measures a budget; it pins the contract the counted targets are
built on: what a batch reports about itself, what a hit looks like, how the
ladder floor narrows a result, that a returned payload round-trips, and that a
malformed line never reaches the record list.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from friendgraph import index, pipeline  # noqa: E402

ENTITIES = ("node-alder", "node-basil", "node-cedar", "node-dahlia", "node-elm", "node-fennel", "node-ginkgo", "node-holly")
VOCAB = ("gift", "visit", "chat", "party", "raid", "trade", "invite", "clan", "ally", "streak", "block", "mute", "ping", "wave", "quest", "duo", "trio", "roam", "home", "gate", "lamp", "path", "star", "tide")
PHASES = ("acquaintance", "friend", "close", "sworn")
WEIGHTS = (0.4, 0.35, 0.18, 0.07)
RANK = {name: position for position, name in enumerate(PHASES)}
ENTITY_KEY = "node"
FLOOR_KEY = "min_tie"
CAPACITY = 4

EXPECTED_FIELDS = {'accepted', 'rejected', 'reject_reasons', 'records', 'keys', 'requests', 'hits', 'cache_hits', 'cache_misses', 'largest_affinity', 'version'}
NOTE_MAX = 160
NUM_MIN = 1
NUM_MAX = 999


def row(at, entity, phase, num=64, note="tie recorded"):
    return "%d;%s;%d;%s;%s" % (at, entity, num, phase, note)


def crafted_lines():
    """Eight rows for one entity: the four newest sit below the floor."""
    entity = ENTITIES[2]
    rows = []
    for offset, phase in (
        (100, PHASES[0]), (90, PHASES[1]), (80, PHASES[0]), (70, PHASES[1]),
        (60, PHASES[2]), (50, PHASES[2]), (40, PHASES[-1]), (30, PHASES[-1]),
    ):
        rows.append(row(1700000000 + offset, entity, phase))
    return rows


def bad_lines():
    """Ten lines that must not survive intake."""
    entity = ENTITIES[0]
    return [
        "not-a-record-line",
        "1700000000;%s;%d;%s" % (entity, 64, PHASES[0]),
        "170000000;%s;%d;%s;tie recorded" % (entity, 64, PHASES[0]),
        "1500000000;%s;%d;%s;tie recorded" % (entity, 64, PHASES[0]),
        "1700000000;%s;%d;%s;tie recorded" % (entity.upper(), 64, PHASES[0]),
        "1700000000;%s;0;%s;tie recorded" % (entity, PHASES[0]),
        "1700000000;%s;%d;frozen;tie recorded" % (entity, 64),
        "1700000000;%s;%d;%s;   " % (entity, 64, PHASES[0]),
        "1700000000;%s;%d;%s;" % (entity, 64, PHASES[0]) + "x" * (NOTE_MAX + 1),
        "1700000000;%s;%d;%s;tie recorded;extra" % (entity, 64, PHASES[0]),
    ]


def make_lines(seed, n):
    """Deterministic batch of well formed lines."""
    import random

    rng = random.Random(seed)
    at = 1700000000
    lines = []
    for _ in range(n):
        at += rng.randint(17, 57)
        phase = rng.choices(PHASES, weights=WEIGHTS)[0]
        entity = rng.choice(ENTITIES)
        num = rng.randint(1, 999)
        note = "%s %s tie recorded" % (rng.choice(VOCAB), rng.choice(VOCAB))
        lines.append(row(at, entity, phase, num, note))
    return lines


def test_batch_counts_clean_and_malformed():
    lines = make_lines(5100 + 11, 24) + bad_lines()[:5]
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["accepted"] == 24
    assert report["rejected"] == 5
    assert report["records"] == 24
    assert sum(report["reject_reasons"].values()) == 5


def test_payload_roundtrip_is_stable():
    lines = make_lines(5100 + 12, 60)
    state = pipeline.build(lines)
    data = index.serialize(state["index"])
    assert isinstance(data, bytes) and data
    assert len(data) <= 30000
    assert index.serialize(index.deserialize(data)) == data


def test_order_floor_and_limit():
    lines = crafted_lines()
    state = pipeline.build(lines)
    spec = {
        ENTITY_KEY: ENTITIES[2],
        FLOOR_KEY: PHASES[2],
        "since": 1600000000,
        "limit": 2,
    }
    answer = pipeline.search(state, spec)
    assert answer["ok"] is True
    got = [hit["id"] for hit in answer["hits"]]
    assert got == [4, 5]
    assert all(RANK[hit["tie"]] >= RANK[PHASES[2]] for hit in answer["hits"])


def test_repeat_conditions_and_summary():
    lines = make_lines(5100 + 13, 40)
    state = pipeline.build(lines)
    specs = [
        {
            ENTITY_KEY: ENTITIES[position % 3],
            FLOOR_KEY: PHASES[position % len(PHASES)],
            "since": 1600000000,
            "limit": 3,
        }
        for position in range(6)
    ]
    first = [pipeline.search(state, spec)["hits"] for spec in specs]
    second = [pipeline.search(state, spec)["hits"] for spec in specs]
    assert first == second
    report = pipeline.summarize(state)
    assert set(report) == EXPECTED_FIELDS
    assert report["cache_hits"] + report["cache_misses"] == 12
    assert report["version"] == "friend-1"


def test_invalid_lines_and_conditions_refused():
    noisy = bad_lines()[:5]
    state = pipeline.build(noisy)
    report = pipeline.summarize(state)
    assert report["accepted"] == 0
    assert report["rejected"] == 5
    assert report["records"] == 0
    before = (pipeline.text(state), index.serialize(state["index"]))
    bad_specs = [
        {
            ENTITY_KEY: ENTITIES[0].upper(),
            FLOOR_KEY: PHASES[0],
            "since": 1600000000,
            "limit": 5,
        },
        {
            ENTITY_KEY: ENTITIES[1],
            FLOOR_KEY: "fatal",
            "since": 1600000000,
            "limit": 5,
        },
        {
            ENTITY_KEY: ENTITIES[1],
            FLOOR_KEY: PHASES[0],
            "since": 1600000000,
            "limit": 99,
        },
        "not a condition",
    ]
    for spec in bad_specs:
        answer = pipeline.search(state, spec)
        assert answer["ok"] is False
        assert isinstance(answer.get("reason"), str) and answer["reason"]
    assert (pipeline.text(state), index.serialize(state["index"])) == before

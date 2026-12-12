"""Independent acceptance checks for every clause of the task spec.

Run from the repository root::

    python tools/verify.py

It reuses the deterministic generators and reference oracle in
``tools/bench.py`` and checks the accuracy, budget, accounting, refusal,
hot-zone, mutation, export and determinism clauses from the task statement.
The process exits non-zero if any clause fails.  The package itself uses only
the Python standard library.
"""

from __future__ import annotations

import gc
import json
import random
import sys
import tracemalloc
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

import bench as B  # noqa: E402
from friendgraph import index, pipeline, query as qmod  # noqa: E402

FAILS = []
CHECKS = 0


def check(name, cond, detail=""):
    global CHECKS
    CHECKS += 1
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(detail)))
    if not cond:
        FAILS.append((name, detail))


def ids(answer):
    return [hit["id"] for hit in answer["hits"]]


def want_ids(reference, spec):
    return [hit["id"] for hit in B.reference_hits(reference, spec)]


def main():
    # ------------------------------------------------------------ accuracy
    lines = B.batch_with_rejects(5100 + 41, B.CORPUS, B.BATCH_BAD)
    reference = B.parse_reference(lines)
    state = pipeline.build(lines, capacity=B.CAPACITY)
    specs30 = B.make_specs(5100 + 101, B.QUERIES)
    got = [ids(pipeline.search(state, spec)) for spec in specs30]
    want = [want_ids(reference, spec) for spec in specs30]
    check("30 tier queries match expected sequence position by position", got == want)
    scores = [B.f1(pipeline.search(state, s)["hits"], B.reference_hits(reference, s)) for s in specs30]
    check("mean composite score >= 0.95 (%.4f)" % (sum(scores) / len(scores)), sum(scores) / len(scores) >= B.ACC_MIN)

    one_lines = B.batch_with_rejects(5100 + 21, B.CORPUS, B.BATCH_BAD)
    one_ref = B.parse_reference(one_lines)
    one_state = pipeline.build(one_lines, capacity=B.CAPACITY)
    one_specs = B.make_specs(5100 + 32, B.QUERIES, limit=1)
    check("limit=1 group matches exactly",
          [ids(pipeline.search(one_state, s)) for s in one_specs]
          == [want_ids(one_ref, s) for s in one_specs])

    large_lines = B.batch_with_rejects(5100 + 71, B.LARGE_CORPUS, B.LARGE_BAD)
    large_ref = B.parse_reference(large_lines)
    large_state = pipeline.build(large_lines, capacity=B.CAPACITY)
    large_specs = B.make_specs(5100 + 201, B.LARGE_QUERIES)
    check("3000 edges / 150 bad / 300 queries match exactly",
          [ids(pipeline.search(large_state, s)) for s in large_specs]
          == [want_ids(large_ref, s) for s in large_specs])

    sweep_bad = 0
    for seed in range(1, 13):
        clean = B.make_lines(1000 + seed, 285)
        ref = B.parse_reference(clean)
        st = pipeline.build(clean, capacity=8)
        for spec in B.make_specs(2000 + seed, 30):
            if ids(pipeline.search(st, spec)) != want_ids(ref, spec):
                sweep_bad += 1
        for spec in B.make_specs(3000 + seed, 20, limit=1):
            if ids(pipeline.search(st, spec)) != want_ids(ref, spec):
                sweep_bad += 1
    check("12 extra seeds x 50 questions all exact", sweep_bad == 0, sweep_bad)

    # ------------------------------------------------------------ accounts
    build_meter = B.Meter()
    led = pipeline.build(lines, capacity=B.CAPACITY, meter=build_meter)
    report = pipeline.summarize(led)
    check("ingest+build ops <= 2190 (%d)" % build_meter.ops, build_meter.ops <= B.BUILD_OPS_MAX)
    check("build ledger counts the 300 lines plus 285 filings (585)", build_meter.ops == 585, build_meter.ops)
    check("query ledger is a separate meter", led["meter"] is not build_meter)
    for spec in specs30:
        pipeline.search(led, spec)
    check("build ledger untouched by queries (%d)" % build_meter.ops, build_meter.ops == 585)
    check("30 query ops <= 1221 (%d)" % led["meter"].ops, led["meter"].ops <= B.QUERY_OPS_MAX)

    q_state = pipeline.build(one_lines, capacity=B.CAPACITY)
    for spec in B.make_specs(5100 + 31, B.QUERIES):
        pipeline.search(q_state, spec)
    check("30 query ops (seed31) <= 1221 (%d)" % q_state["meter"].ops, q_state["meter"].ops <= B.QUERY_OPS_MAX)
    q_one = pipeline.build(one_lines, capacity=B.CAPACITY)
    for spec in one_specs:
        pipeline.search(q_one, spec)
    check("limit=1 query ops <= 986 (%d)" % q_one["meter"].ops, q_one["meter"].ops <= B.QUERY_OPS_ONE_MAX)
    check("10x query ops <= 104059 (%d)" % large_state["meter"].ops,
          large_state["meter"].ops <= B.LARGE_QUERY_OPS_MAX)

    check("accepted 285", report["accepted"] == B.ACCEPTED_EXPECT, report["accepted"])
    check("rejected 15", report["rejected"] == B.BATCH_BAD, report["rejected"])
    check("reason counts sum to 15", sum(report["reject_reasons"].values()) == B.BATCH_BAD)
    check("footer reports exactly 11 fields", len(report) == B.FIELD_COUNT, sorted(report))
    expected_keys = {'accepted', 'rejected', 'reject_reasons', 'records', 'keys', 'requests',
                     'hits', 'cache_hits', 'cache_misses', 'largest_affinity', 'version'}
    check("footer key set is the contracted eleven", set(report) == expected_keys, sorted(report))
    check("version is friend-1", report["version"] == "friend-1")
    check("largest_affinity is the batch maximum",
          report["largest_affinity"] == max(r["affinity"] for r in reference))

    large_report = pipeline.summarize(large_state)
    check("10x accepted 2850 / rejected 150 / reasons sum 150",
          large_report["accepted"] == 2850 and large_report["rejected"] == 150
          and sum(large_report["reject_reasons"].values()) == 150,
          (large_report["accepted"], large_report["rejected"]))

    # ------------------------------------------------------------ 24 broken
    broken24 = (
        ["garbage-one", "garbage-two", "1700000000;node-alder;64;acquaintance"]
        + ["1700000" + str(i) + ";node-alder;64;acquaintance;ok" for i in range(4)]
        + ["1500000000;node-alder;64;acquaintance;ok" for _ in range(2)]
        + ["1700000000;NODE-ALDER;64;acquaintance;ok" for _ in range(4)]
        + ["1700000000;node-basil;0;acquaintance;ok" for _ in range(3)]
        + ["1700000000;node-basil;64;frozen;ok" for _ in range(3)]
        + ["1700000000;node-cedar;64;acquaintance;   " for _ in range(2)]
        + ["1700000000;node-cedar;64;acquaintance;" + "z" * 161 for _ in range(2)]
        + ["1700000000;node-elm;64;acquaintance;ok;extra"]
    )
    b24 = pipeline.build(broken24)
    r24 = pipeline.summarize(b24)
    check("24 broken edges all returned", r24["rejected"] == 24 and r24["accepted"] == 0, r24)
    check("24 reason counts sum to 24", sum(r24["reject_reasons"].values()) == 24, r24["reject_reasons"])
    blob24 = index.serialize(b24["index"]).decode("utf-8")
    text24 = pipeline.text(b24)
    check("returned edge content stays out of export and footer",
          not any(marker in blob24 or marker in text24
                  for marker in ("garbage", "frozen", "NODE-ALDER", "z" * 161, "1500000000")))

    # ------------------------------------------------------------ refusals
    probe = pipeline.build(B.make_lines(5100 + 22, 60), capacity=8)
    text_before = pipeline.text(probe)
    blob_before = index.serialize(probe["index"])
    rep_before = pipeline.summarize(probe)
    invalid_specs = [
        {"node": B.ENTITIES[0].upper(), "min_tie": B.PHASES[0], "since": 1600000000, "limit": 5},
        {"node": B.ENTITIES[0], "min_tie": "fatal", "since": 1600000000, "limit": 5},
        {"node": B.ENTITIES[0], "min_tie": B.PHASES[0], "since": 1600000000, "limit": 0},
        {"node": B.ENTITIES[0], "min_tie": B.PHASES[0], "since": 1600000000, "limit": 51},
        {"node": B.ENTITIES[0], "min_tie": B.PHASES[0], "since": 1600000000, "limit": True},
        {"node": B.ENTITIES[0], "min_tie": B.PHASES[0], "since": 1600000000, "limit": "5"},
        {"node": "", "min_tie": B.PHASES[0], "since": 1600000000, "limit": 5},
        {"node": 7, "min_tie": B.PHASES[0], "since": 1600000000, "limit": 5},
        {"node": B.ENTITIES[0], "min_tie": B.PHASES[0], "since": "1600000000", "limit": 5},
        {"node": B.ENTITIES[0], "min_tie": B.PHASES[0], "limit": 5},
        {"node": B.ENTITIES[0], "min_tie": B.PHASES[0], "since": 1600000000, "limit": 5, "extra": 1},
        "not a condition",
    ]
    leaked = 0
    for spec in invalid_specs:
        answer = pipeline.search(probe, spec)
        if answer.get("ok") is not False or not answer.get("reason") or answer.get("hits") != []:
            leaked += 1
    check("all 12 out-of-bounds conditions refused whole", leaked == 0, leaked)
    rep_after = pipeline.summarize(probe)
    check("refusal leaves footer text unchanged", pipeline.text(probe) == text_before)
    check("refusal leaves export bytes unchanged", index.serialize(probe["index"]) == blob_before)
    check("refusal leaves request/hit/reject counters unchanged",
          rep_after["requests"] == rep_before["requests"] == 0
          and rep_after["hits"] == rep_before["hits"] == 0
          and rep_after["rejected"] == rep_before["rejected"] == 0
          and rep_after["cache_hits"] == rep_before["cache_hits"] == 0
          and rep_after["cache_misses"] == rep_before["cache_misses"] == 0)
    check("validator accepts the boundary limit 50",
          qmod.validate({"node": "node-a", "min_tie": "sworn", "since": 0, "limit": 50})[0])
    check("validator rejects float limit",
          not qmod.validate({"node": "node-a", "min_tie": "friend", "since": 1, "limit": 1.0})[0])

    # ------------------------------------------------------------ hot zones
    hot_specs = B.make_specs(5100 + 101, 30) + B.make_specs(5100 + 777, 40)
    hot_specs += [dict(s) for s in hot_specs[:10]]
    for cap in (0, 1, 3, 8):
        hot = pipeline.build(lines, capacity=cap)
        orderings = [list(hot_specs), list(reversed(hot_specs))]
        shuffled = list(hot_specs)
        random.Random(555 + cap).shuffle(shuffled)
        orderings.append(shuffled)
        for label, sequence in (("generated", orderings[0]), ("reversed", orderings[1]), ("shuffled", orderings[2])):
            seen = {}
            bad = 0
            size_violation = 0
            for spec in sequence:
                answer = pipeline.search(hot, spec)
                if hot["cache"].stats()["size"] > cap:
                    size_violation += 1
                got_ids = ids(answer)
                want_ids_list = want_ids(reference, spec)
                if got_ids != want_ids_list:
                    bad += 1
                key = (spec["node"], spec["min_tie"], spec["since"], spec["limit"])
                if key in seen and seen[key] != got_ids:
                    bad += 1
                seen[key] = got_ids
            check("hot zone cap=%d %s: exact, stable, bounded" % (cap, label),
                  bad == 0 and size_violation == 0, (bad, size_violation))

    shuffled_lines = list(lines)
    random.Random(2024).shuffle(shuffled_lines)
    shuffled_ref = B.parse_reference(shuffled_lines)
    shuffled_state = pipeline.build(shuffled_lines, capacity=3)
    shuffled_specs = B.make_specs(5100 + 303, 25)
    check("shuffled arrival arrangement still exact vs its oracle",
          [ids(pipeline.search(shuffled_state, s)) for s in shuffled_specs]
          == [want_ids(shuffled_ref, s) for s in shuffled_specs])

    # ------------------------------------------------------------ mutation
    for cap in (0, 1, 3, 8):
        mutable = pipeline.build(lines, capacity=cap)
        spec_a = {"node": B.ENTITIES[2], "min_tie": "close", "since": 1600000000, "limit": 5}
        handed = pipeline.search(mutable, spec_a)["hits"]
        handed.clear()
        handed.append({"id": 99999, "at": 1, "node": "fake", "affinity": 0, "tie": "sworn"})
        again = pipeline.search(mutable, spec_a)["hits"]
        check("cap=%d returned list mutation cannot poison next query" % cap,
              [h["id"] for h in again] == want_ids(reference, spec_a) and 99999 not in [h["id"] for h in again])
        first = pipeline.search(mutable, spec_a)["hits"][0]
        original_id = first["id"]
        first["id"] = -7
        first["tie"] = "frozen"
        third = pipeline.search(mutable, spec_a)["hits"]
        check("cap=%d returned hit dict mutation cannot poison cache" % cap,
              third[0]["id"] == original_id and third[0]["tie"] != "frozen",
              (third[0]["id"], third[0]["tie"], original_id))

    # ------------------------------------------------------------ export
    blob = index.serialize(state["index"])
    check("whole batch export <= 14643 bytes (%d)" % len(blob), len(blob) <= B.INDEX_BYTES_MAX)
    restored_state = pipeline.build(lines, capacity=8)
    restored_state["index"] = index.deserialize(blob)
    replay20 = B.make_specs(5100 + 404, 20)
    replay_bad = 0
    for spec in replay20:
        original = ids(pipeline.search(state, spec))
        restored = ids(pipeline.search(restored_state, spec))
        if original != restored or restored != want_ids(reference, spec):
            replay_bad += 1
    check("restored bytes re-asked 20 times: ids identical and correct", replay_bad == 0, replay_bad)
    check("rewriting restored bytes has zero diff", index.serialize(index.deserialize(blob)) == blob)
    check("payload keeps FRD1 magic and no clock stamp",
          json.loads(blob.decode("utf-8")).get("magic") == "FRD1"
          and "built_at" not in json.loads(blob.decode("utf-8")))
    twice_a = pipeline.build(B.make_lines(5100 + 23, 200), capacity=8)
    twice_b = pipeline.build(B.make_lines(5100 + 23, 200), capacity=8)
    check("same batch twice: export bytes one-bit identical",
          index.serialize(twice_a["index"]) == index.serialize(twice_b["index"]))
    check("same batch twice: footer text one-bit identical", pipeline.text(twice_a) == pipeline.text(twice_b))
    check("footer parses back to the summary", json.loads(pipeline.text(twice_a)) == pipeline.summarize(twice_a))
    check("ten rebuilds produce one unique blob",
          len({index.serialize(pipeline.build(lines)["index"]) for _ in range(10)}) == 1)

    # ------------------------------------------------------------ memory
    memory_lines = B.batch_with_rejects(5100 + 72, B.LARGE_CORPUS, B.LARGE_BAD)
    memory_specs = B.make_specs(5100 + 202, B.LARGE_QUERIES)
    peaks = []
    for _ in range(3):
        gc.collect()
        tracemalloc.start()
        try:
            memory_state = pipeline.build(memory_lines, capacity=B.CAPACITY)
            for spec in memory_specs[:100]:
                pipeline.search(memory_state, spec)
            peaks.append(tracemalloc.get_traced_memory()[1])
        finally:
            tracemalloc.stop()
    check("10x peak memory <= 2627011 (%s)" % peaks, max(peaks) <= B.LARGE_MEMORY_MAX, peaks)

    # ------------------------------------------------------------ public bench
    bench_failures = []
    for name, value, op, limit in B.rows():
        ok = value <= limit if op == "<=" else (value >= limit if op == ">=" else value == limit)
        if not ok:
            bench_failures.append((name, value, op, limit))
    check("tools/bench.py every target passes", not bench_failures, bench_failures)

    print("\n==== %d checks, %d failures ====" % (CHECKS, len(FAILS)))
    for name, detail in FAILS:
        print("FAILED:", name, "::", detail)
    return 1 if FAILS else 0


if __name__ == "__main__":
    raise SystemExit(main())

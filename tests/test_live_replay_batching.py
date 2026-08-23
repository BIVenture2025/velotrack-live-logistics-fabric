"""Exercise the Session 4 batched Eventstream sink OUTSIDE Fabric.

GENERATOR_SPEC.md section 11b said the batching change "cannot be tested from
outside the tenant". That is true of the THROUGHPUT and false of the LOGIC,
and conflating the two is what left Cell 7 unrun for three sessions. What a
fake producer can settle here, before any tenant time is spent:

  * every live event is emitted exactly once, in event-time order;
  * the FINAL PARTIAL BATCH is sent -- the classic batching bug, which loses
    the tail silently and would have shown up as a reconciliation mismatch
    hours into a dev run;
  * the batched sink and the one-send-per-event sink produce byte-identical
    payload sequences, so batching changes the transport and nothing else;
  * an event too large for an empty batch raises rather than spinning;
  * an empty live window is a no-op, not a crash.

What it CANNOT settle, and what still needs the tenant: events per second
accepted by an Eventstream custom endpoint on a trial FTL64 (section 9 open
question 2), and whether Bronze receives what was posted.

The fake producer mirrors azure-eventhub 5.14.0's contract: create_batch()
returns an EventDataBatch, .add() raises ValueError when the batch is full,
send_batch() transmits it. Reference environment: CPython 3.11.
"""
import json
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pandas as pd
from generator.live_replay import run_live_replay, split_backfill_live


# --------------------------------------------------------------- fake producer
class FakeEventData:
    def __init__(self, body):
        self.body = body
        self.size = len(body.encode("utf-8")) + 16      # crude AMQP overhead


class FakeEventDataBatch:
    def __init__(self, max_bytes):
        self.max_bytes = max_bytes
        self.events = []
        self.size = 0

    def add(self, ev):
        if self.size + ev.size > self.max_bytes:
            raise ValueError("EventDataBatch is full")      # azure-eventhub's own signal
        self.events.append(ev)
        self.size += ev.size


class FakeProducer:
    def __init__(self, max_bytes=8192):
        self.max_bytes = max_bytes
        self.sent_batches = []          # list of list-of-body
        self.send_calls = 0
        self.closed = False

    def create_batch(self):
        return FakeEventDataBatch(self.max_bytes)

    def send_batch(self, batch):
        self.send_calls += 1
        self.sent_batches.append([e.body for e in batch.events])

    def close(self):
        self.closed = True

    @property
    def bodies(self):
        return [b for batch in self.sent_batches for b in batch]


def batched_callables(producer):
    """Exactly the closure Cell 7 installs -- kept here so the test exercises
    the notebook's own adapter shape, not a convenient simplification."""
    state = {"batch": producer.create_batch()}

    def add_fn(payload):
        try:
            state["batch"].add(FakeEventData(json.dumps(payload, default=str)))
            return True
        except ValueError:
            return False

    def flush_fn():
        n = len(state["batch"].events)
        if n:
            producer.send_batch(state["batch"])
        state["batch"] = producer.create_batch()
        return n

    return add_fn, flush_fn


# ------------------------------------------------------------------- fixtures
def make_live_window(n_pings=900, n_scans=120):
    t0 = pd.Timestamp("2026-08-19 00:00:00")
    pings = pd.DataFrame({
        "ping_id": [f"p{i:06d}" for i in range(n_pings)],
        "vehicle_id": [f"V{i % 12:03d}" for i in range(n_pings)],
        "ts": [t0 + pd.Timedelta(seconds=10 * i) for i in range(n_pings)],
        "lat": [3.1 + i * 1e-5 for i in range(n_pings)],
        "lon": [101.6 + i * 1e-5 for i in range(n_pings)],
    })
    scans = pd.DataFrame({
        "scan_id": [f"s{i:06d}" for i in range(n_scans)],
        "shipment_id": [f"SH{i:06d}" for i in range(n_scans)],
        "scan_ts": [t0 + pd.Timedelta(seconds=75 * i) for i in range(n_scans)],
        "scan_type": ["depot_in"] * n_scans,
    })
    return pings, scans


CHECKS = []


def check(name):
    def deco(fn):
        CHECKS.append((name, fn))
        return fn
    return deco


@check("every event reaches the wire exactly once, in event-time order")
def _t1():
    pings, scans = make_live_window()
    prod = FakeProducer()
    add_fn, flush_fn = batched_callables(prod)
    n = run_live_replay(pings, scans, speed_multiplier=0, sink_kind="eventstream_batched",
                        add_fn=add_fn, flush_fn=flush_fn)
    bodies = prod.bodies
    assert n == len(pings) + len(scans) == 1020, (n, len(bodies))
    assert len(bodies) == n, f"emitted {n} but only {len(bodies)} reached the producer"
    ts = [json.loads(b).get("ts") or json.loads(b).get("scan_ts") for b in bodies]
    assert ts == sorted(ts), "events left event-time order"
    return f"{n} events, {prod.send_calls} send_batch calls"


@check("the final PARTIAL batch is sent, not dropped")
def _t2():
    # 1 event: it can never fill a batch, so only the close() flush can send it.
    pings, scans = make_live_window(n_pings=1, n_scans=0)
    prod = FakeProducer()
    add_fn, flush_fn = batched_callables(prod)
    n = run_live_replay(pings, scans, speed_multiplier=0, sink_kind="eventstream_batched",
                        add_fn=add_fn, flush_fn=flush_fn)
    assert n == 1, n
    assert prod.bodies, "the tail batch was never flushed -- the classic silent data loss"
    return f"1 event, {prod.send_calls} send_batch call"


@check("batched and one-per-event sinks agree byte-for-byte")
def _t3():
    pings, scans = make_live_window(n_pings=300, n_scans=40)
    single = []
    run_live_replay(pings, scans, speed_multiplier=0, sink_kind="eventstream",
                    post_fn=lambda p: single.append(json.dumps(p, default=str)))
    prod = FakeProducer()
    add_fn, flush_fn = batched_callables(prod)
    run_live_replay(pings, scans, speed_multiplier=0, sink_kind="eventstream_batched",
                    add_fn=add_fn, flush_fn=flush_fn)
    assert prod.bodies == single, "batching changed the payloads, not just the transport"
    return f"{len(single)} payloads identical"


@check("round-trips cut by the batching (the whole point)")
def _t4():
    pings, scans = make_live_window(n_pings=5000, n_scans=500)
    prod = FakeProducer()
    add_fn, flush_fn = batched_callables(prod)
    n = run_live_replay(pings, scans, speed_multiplier=0, sink_kind="eventstream_batched",
                        add_fn=add_fn, flush_fn=flush_fn)
    ratio = n / prod.send_calls
    assert prod.send_calls < n / 10, f"only {n}/{prod.send_calls} = {ratio:.1f}x fewer calls"
    return f"{n} events in {prod.send_calls} calls = {ratio:.0f}x fewer round-trips"


@check("an event too big for an EMPTY batch raises and says so")
def _t5():
    pings, scans = make_live_window(n_pings=3, n_scans=0)
    prod = FakeProducer(max_bytes=10)       # nothing fits
    add_fn, flush_fn = batched_callables(prod)
    try:
        run_live_replay(pings, scans, speed_multiplier=0, sink_kind="eventstream_batched",
                        add_fn=add_fn, flush_fn=flush_fn)
    except RuntimeError as e:
        assert "does not fit an empty EventDataBatch" in str(e), str(e)
        assert "bytes serialised" in str(e), str(e)
        return f"raised: {str(e)[:60]}..."
    raise AssertionError("an unsendable event was accepted silently")


@check("an empty live window is a no-op, not a crash")
def _t6():
    empty = pd.DataFrame(columns=["ts"])
    prod = FakeProducer()
    add_fn, flush_fn = batched_callables(prod)
    n = run_live_replay(empty, empty, speed_multiplier=0, sink_kind="eventstream_batched",
                        add_fn=add_fn, flush_fn=flush_fn)
    assert n == 0 and prod.send_calls == 0, (n, prod.send_calls)
    return "0 events, 0 calls"


@check("missing add_fn/flush_fn is refused, not silently unbatched")
def _t7():
    pings, scans = make_live_window(n_pings=2, n_scans=0)
    try:
        run_live_replay(pings, scans, speed_multiplier=0, sink_kind="eventstream_batched")
    except ValueError as e:
        assert "add_fn AND flush_fn" in str(e), str(e)
        return "refused"
    raise AssertionError("ran without a producer")


@check("progress_fn reports while it runs, and lands on the true total")
def _t8():
    pings, scans = make_live_window(n_pings=250, n_scans=0)
    prod = FakeProducer()
    add_fn, flush_fn = batched_callables(prod)
    seen = []
    n = run_live_replay(pings, scans, speed_multiplier=0, sink_kind="eventstream_batched",
                        add_fn=add_fn, flush_fn=flush_fn,
                        progress_fn=lambda done, total: seen.append((done, total)),
                        progress_every=100)
    assert seen and seen[-1] == (n, n), seen[-3:]
    return f"{len(seen)} progress callbacks, last {seen[-1]}"


@check("the unchanged split still partitions the window (negative control)")
def _t9():
    pings, scans = make_live_window(n_pings=900, n_scans=120)
    sim_now = pings["ts"].max()
    sp = split_backfill_live(pings, scans, sim_now, live_days=0)
    tot = len(sp["gps_pings_backfill"]) + len(sp["gps_pings_live"])
    assert tot == len(pings), (tot, len(pings))
    assert len(sp["gps_pings_live"]) >= 1, "live_days=0 should still keep the last instant"
    return f"{tot} pings partitioned, cutover {sp['cutover']}"


print(f"[test] live_replay batching -- CPython {sys.version.split()[0]}, pandas {pd.__version__}")
print(f"[test] {len(CHECKS)} checks\n")
fails = 0
for name, fn in CHECKS:
    try:
        detail = fn()
        print(f"  PASS  {name}\n        {detail}")
    except AssertionError as e:
        fails += 1
        print(f"  FAIL  {name}\n        {e}")
    except Exception as e:                                  # noqa: BLE001
        fails += 1
        print(f"  ERROR {name}\n        {type(e).__name__}: {e}")
print()
if not CHECKS:
    raise SystemExit("[test] FATAL: 0 checks defined -- refusing to report a pass")
print(f"[test] {len(CHECKS) - fails}/{len(CHECKS)} passed "
      f"({len(CHECKS)} checks executed, none skipped)")
sys.exit(1 if fails else 0)

"""Backfill/live split, and the live-replay emitter. See GENERATOR_SPEC.md
sections 7 and 9 (open question 3).

Split adopted this session (the spec's own proposal, no better information
available to override it): the final LIVE_DAYS of the window replay through
the Eventstream event-by-event at `replay_speed_multiplier`; everything
earlier batch-writes straight to `LH_VeloTrack.bronze` -- replaying weeks of
history through a stream one row at a time would buy nothing and cost a lot
of wall-clock time for a trial-capacity Spark session.

Sink is pluggable exactly like P25's local live-replay route: `file` (JSONL,
exercised by this session's local test run), `eventstream` (one send_batch per
event) or `eventstream_batched` (SESSION 4 -- many EventData per send_batch).

SESSION 4, GENERATOR_SPEC.md section 11b: `eventstream` costs one network
round-trip PER EVENT -- 324,854 of them at dev, measured at 2.6-5.3 h, which
is why Cell 7 had never been run and why section 9's open question 2
(Eventstream throughput at 60x on a trial FTL64) was still unanswered after
three sessions. `eventstream_batched` fills an EventDataBatch until the SDK
refuses the next event, sends it, and opens a fresh one: ~700 round-trips
instead of ~325,000. What remains after that is the SLEEP budget, which
`replay_speed_multiplier` already controls.

Both Eventstream sinks take their producer as INJECTED CALLABLES rather than
importing azure-eventhub here, for the same reason as before: this module must
stay importable with no Fabric-only dependency, and -- the point of the
Session 4 change -- the batching LOGIC must be testable against a fake
producer outside the tenant. Only the achieved THROUGHPUT needs the tenant;
`tests/test_live_replay_batching.py` covers everything else.
"""

from __future__ import annotations

import json
import time

import pandas as pd

LIVE_DAYS = 2


def split_backfill_live(gps_pings: pd.DataFrame, scan_events: pd.DataFrame, sim_now, live_days: int = LIVE_DAYS):
    cutover = pd.Timestamp(sim_now) - pd.Timedelta(days=live_days)
    pings_backfill = gps_pings[gps_pings["ts"] < cutover].reset_index(drop=True)
    pings_live = gps_pings[gps_pings["ts"] >= cutover].reset_index(drop=True)
    scans_backfill = scan_events[scan_events["scan_ts"] < cutover].reset_index(drop=True)
    scans_live = scan_events[scan_events["scan_ts"] >= cutover].reset_index(drop=True)
    return {
        "cutover": cutover,
        "gps_pings_backfill": pings_backfill,
        "gps_pings_live": pings_live,
        "scan_events_backfill": scans_backfill,
        "scan_events_live": scans_live,
    }


def _sink_file(path: str):
    f = open(path, "a")

    def _emit(event_type: str, row: dict):
        f.write(json.dumps({"event_type": event_type, **row}, default=str) + "\n")
        f.flush()

    return _emit, f.close


def _sink_eventstream(post_fn):
    """post_fn(payload: dict) -> None, provided by the caller (a Fabric
    notebook cell holding the Eventstream custom-endpoint client). Kept as an
    injected callable rather than an SDK import here, so this module has no
    Fabric-only dependency and stays testable locally."""

    def _emit(event_type: str, row: dict):
        post_fn({"event_type": event_type, **row})

    return _emit, (lambda: None)


def _sink_eventstream_batched(add_fn, flush_fn):
    """Batched Eventstream sink (GENERATOR_SPEC.md section 11b fix).

    add_fn(payload: dict) -> bool
        True  = the payload went into the currently-open batch.
        False = the open batch is FULL and the payload was NOT added.
                The caller's add_fn must not raise for a full batch; that is
                what the boolean is for. It mirrors azure-eventhub's
                `EventDataBatch.add()` raising ValueError when full, which the
                notebook cell converts into False.
    flush_fn() -> int
        Sends the open batch, opens a fresh empty one, returns how many events
        it sent. Must be safe to call on an empty batch (returning 0).

    A single event that will not fit an EMPTY batch is a real error, not
    something to retry forever -- it raises, and says how big the event was.
    """

    def _emit(event_type: str, row: dict):
        payload = {"event_type": event_type, **row}
        if add_fn(payload):
            return
        flush_fn()
        if not add_fn(payload):
            raise RuntimeError(
                "a single event does not fit an empty EventDataBatch: "
                f"event_type={event_type!r}, "
                f"{len(json.dumps(payload, default=str))} bytes serialised. "
                "Raise the batch size limit or shrink the event."
            )

    return _emit, flush_fn


def run_live_replay(pings_live: pd.DataFrame, scans_live: pd.DataFrame, speed_multiplier: float,
                     sink_kind: str = "file", sink_path: str = "live_replay_output.jsonl",
                     post_fn=None, max_sleep_s: float = 0.25,
                     add_fn=None, flush_fn=None,
                     progress_fn=None, progress_every: int = 0) -> int:
    """Merges the two live-window streams into event-time order and emits
    each row, sleeping (event_gap_seconds / speed_multiplier) between rows,
    capped at max_sleep_s so a long gap never dominates wall-clock time in a
    dry run. Returns the number of events emitted."""
    p = pings_live.assign(_event_type="gps_ping", _ts=pd.to_datetime(pings_live["ts"])) if len(pings_live) else pd.DataFrame(columns=["_ts", "_event_type"])
    s = scans_live.assign(_event_type="scan_event", _ts=pd.to_datetime(scans_live["scan_ts"])) if len(scans_live) else pd.DataFrame(columns=["_ts", "_event_type"])
    combined = pd.concat([p, s], ignore_index=True).sort_values("_ts") if (len(p) or len(s)) else pd.concat([p, s])
    if len(combined) == 0:
        return 0

    if sink_kind == "file":
        emit, close = _sink_file(sink_path)
    elif sink_kind == "eventstream":
        if post_fn is None:
            raise ValueError("sink_kind='eventstream' requires post_fn")
        emit, close = _sink_eventstream(post_fn)
    elif sink_kind == "eventstream_batched":
        if add_fn is None or flush_fn is None:
            raise ValueError("sink_kind='eventstream_batched' requires add_fn AND flush_fn")
        emit, close = _sink_eventstream_batched(add_fn, flush_fn)
    else:
        raise ValueError(f"unknown sink kind: {sink_kind}")

    prev_ts = None
    emitted = 0
    for _, row in combined.iterrows():
        event_type = row["_event_type"]
        payload = row.drop(labels=["_event_type", "_ts"]).dropna().to_dict()
        if prev_ts is not None and speed_multiplier > 0:
            gap_s = (row["_ts"] - prev_ts).total_seconds()
            sleep_for = min(max(gap_s / speed_multiplier, 0), max_sleep_s)
            time.sleep(sleep_for)
        emit(event_type, payload)
        emitted += 1
        prev_ts = row["_ts"]
        if progress_fn is not None and progress_every and emitted % progress_every == 0:
            # A 325k-event replay must not look like a hung cell for hours
            # (App C 24 in spirit: say how much you have read, while reading).
            progress_fn(emitted, len(combined))
    close()
    if progress_fn is not None and progress_every:
        progress_fn(emitted, len(combined))
    return emitted

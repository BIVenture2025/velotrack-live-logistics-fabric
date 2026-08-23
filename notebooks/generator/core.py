"""Seed handling, deterministic RNG, id minting. See GENERATOR_SPEC.md section 1.

Hard rule enforced by convention across this whole package: no function that
contributes to an output row may call datetime.now(), time.time() or the stdlib
`random` module. The simulation clock (SIM_NOW) is fixed relative to the
Variable Library's `window_days`. Wall-clock provenance belongs only in the
_run_meta sidecar the caller writes outside this package.

MASTER_SEED is read from the Fabric Variable Library (`VL_VeloTrack.generator_seed`,
currently 20260820) and passed into every function here -- it is never
hard-coded as a default that could silently diverge from the deployed value.
"""

from __future__ import annotations

import hashlib
import datetime as _dt

import numpy as np

GENERATOR_VERSION = "1.0.0"

# Entirely synthetic simulation "now" -- the end of the generation window.
# window_start = SIM_NOW - window_days. Both smoke (3 days) and dev (30 days)
# windows end at the same instant, which keeps the fixed episode/estate seeds
# comparable across value sets.
SIM_NOW = _dt.datetime(2026, 8, 20, 0, 0, 0)

PING_INTERVAL_SECONDS = 30


def stream_seed(stream_name: str, master_seed: int) -> int:
    """Stable, deterministic per-stream seed derived from (master_seed, stream_name).

    A hash rather than e.g. master_seed + len(stream_name) means every stream
    is independently reproducible regardless of call order.
    """
    digest = hashlib.sha256(f"{master_seed}:{stream_name}".encode("ascii")).digest()
    return int.from_bytes(digest[:4], "big")


def rng_for(stream_name: str, master_seed: int) -> np.random.Generator:
    """One independent PCG64 Generator per logical stream. Never share a global RNG."""
    return np.random.default_rng(stream_seed(stream_name, master_seed))


def entity_seed(entity_id: str, master_seed: int) -> int:
    """Per-entity deterministic seed (e.g. a vehicle's fixed telemetry jitter profile)."""
    return stream_seed(f"entity:{entity_id}", master_seed)


def coerce_bool(value) -> bool:
    """Variable Library booleans can arrive as native bool OR as a string,
    depending on the read path. `bool("false")` is True in Python -- never use
    it. See GENERATOR_SPEC.md section 9, open question 4."""
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() == "true"

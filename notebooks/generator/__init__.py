"""Project 26 (VeloTrack) synthetic data generator.

Shared by the local test-run route (used to compute GENERATOR_SPEC.md's open
question 1 exactly, not by sketch) and the Fabric notebook
NB_P26_Generate_And_Replay. See ../GENERATOR_SPEC.md for the full design.
Nothing in this package may call datetime.now(), time.time() or the stdlib
`random` module for anything that ends up in an output row -- see core.py.
"""

from .core import GENERATOR_VERSION, SIM_NOW, PING_INTERVAL_SECONDS

__all__ = ["GENERATOR_VERSION", "SIM_NOW", "PING_INTERVAL_SECONDS"]

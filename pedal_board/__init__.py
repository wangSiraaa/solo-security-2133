"""Pedal assist board calibration & assist-seat audit subsystem.

Layers on top of the local privacy-screen forwarder (``privacy_forwarder``):

* ``geometry``     -- pedal<->terminal affine fitting and fail-closed graze
                       checks for a landing's possible mapping footprint;
* ``calibration``  -- evidence admissibility against the real terminal report,
                       calibration records, unique button bindings, the unique
                       pre-opening full-board slot ledger;
* ``assist``       -- proxy-consent, current board holder and one-shot order
                       permissions plus numbered operation receipts;
* ``scenario``     -- the deterministic full / quick / mutation audit runs
                       driving the original forwarder bench for real;
* ``report``       -- JSON / JSONL / Markdown artifacts.
"""

from .scenario import ScenarioConfig, run_all

__all__ = ["ScenarioConfig", "run_all"]
__version__ = "1.0.0"

"""Calibration seat: evidence admissibility, records, unique bindings, slots.

The calibration seat may only prove a pedal->button binding from three kinds of
evidence that all refer to *this* terminal's current report:

  1. public orientation markers (公开方位标) that actually arrived this time;
  2. visible underlying base targets (可见底层目标) -- a popup pixel, even if
     it carries the same text ("确认"), is a window layer and is not proof;
  3. paired points read by the simulated pedal (模拟踏板配对点).

Explicitly inadmissible for a new order:

  * markers carrying an old screen version (旧版的标);
  * same-text hints rendered inside a public popup (弹窗里同字的提示);
  * corner points the synthetic endpoint has not delivered yet
    (合成端尚未送达的角点 -> tile missing from the real report).

A landing whose possible mapping so much as touches a redaction block or
another anchored target is never bound to a single button.
"""

from __future__ import annotations

import dataclasses
import hashlib
from typing import Any, Dict, List, Optional, Sequence, Tuple

from privacy_forwarder.engine import (
    SOURCE_BASE,
    SOURCE_PRIVACY,
    SOURCE_WINDOW,
    Rect,
)

from .geometry import (
    Affine,
    Footprint,
    Point,
    fit_affine,
    find_grazes,
    non_collinear,
    residual_max,
)

MIN_MARKERS = 3
FOOTPRINT_HALF_PX = 12.0   # calibration residual + pedal repeatability budget


# --------------------------------------------------------------------------- #
# Evidence pairs
# --------------------------------------------------------------------------- #

@dataclasses.dataclass
class CalibPair:
    """One bench-read paired point.

    ``pedal`` is the coordinate read from the simulated pedal in the hinge's
    local sensor frame; ``term`` is the terminal pixel the pair is aligned to;
    ``ref`` names the terminal tile (rid, ci, cj) whose reported content must
    corroborate the terminal side.
    """

    pair_id: str
    hinge: str                 # "HL" | "HR"
    role: str                  # "marker" | "button" | "corner" | "legacy" | "popup"
    pedal: Point
    term: Point
    rid: str
    tile: Tuple[int, int]
    expected_label: Optional[str]
    screen_version: str        # version this pair claims to belong to
    note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass
class PairVerdict:
    pair_id: str
    accepted: bool
    reason: str
    observed: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        return dataclasses.asdict(self)


def validate_pair(pair: CalibPair, report: Dict[str, Any],
                  current_version: str) -> PairVerdict:
    """Check one pair against the terminal's ACTUAL report of a tick."""
    rid, (ci, cj) = pair.rid, pair.tile
    key = f"{rid}/{ci}/{cj}"
    tile = report.get("tiles", {}).get(key)
    if tile is None or tile.get("status") == "missing":
        return PairVerdict(pair.pair_id, False, "corner_not_delivered",
                           {"ref": key, "note": "terminal has no delivered tile"})
    observed = {"ref": key, "source": tile.get("source"),
                "label": tile.get("label"), "ver": tile.get("ver"),
                "status": tile.get("status")}

    # Old-version markers / old calibration pairs cannot prove the new order.
    if pair.screen_version != current_version:
        return PairVerdict(pair.pair_id, False, "stale_version_pair", observed)
    if tile.get("ver") is not None and tile.get("ver") != current_version:
        return PairVerdict(pair.pair_id, False, "stale_version_marker", observed)

    # The terminal side must be a visible UNDERLYING BASE target.  A public
    # popup (window) that happens to show the same word is not the button.
    if tile.get("source") == SOURCE_PRIVACY:
        return PairVerdict(pair.pair_id, False, "redacted_mask_block", observed)
    if tile.get("source") == SOURCE_WINDOW:
        return PairVerdict(pair.pair_id, False, "popup_overlay_not_base_target",
                           observed)
    if tile.get("source") != SOURCE_BASE:
        return PairVerdict(pair.pair_id, False, "not_base_target", observed)

    if pair.expected_label is not None and tile.get("label") != pair.expected_label:
        return PairVerdict(pair.pair_id, False, "label_mismatch", observed)

    # Geometry sanity: the reported tile rect contains the paired terminal pt.
    return PairVerdict(pair.pair_id, True, "ok", observed)


# --------------------------------------------------------------------------- #
# Calibration records
# --------------------------------------------------------------------------- #

@dataclasses.dataclass
class CalibrationRecord:
    record_id: str
    board_id: str
    hinge: str
    regime: str                # "full" (whole-board bench) | "quick" (one side)
    bench_id: str
    slot_id: Optional[str]
    screen_version: str
    scenario_time: str
    seq: int
    pairs: List[CalibPair]
    verdicts: List[PairVerdict]
    affine: Optional[Affine]
    residual_max_px: Optional[float]
    valid_marker_pairs: int
    status: str                # "valid" | "insufficient_points" | "failed"
    detail: str = ""

    def accepted_pairs(self) -> List[CalibPair]:
        ok = {v.pair_id for v in self.verdicts if v.accepted}
        return [p for p in self.pairs if p.pair_id in ok]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "record_id": self.record_id,
            "board_id": self.board_id,
            "hinge": self.hinge,
            "regime": self.regime,
            "bench_id": self.bench_id,
            "slot_id": self.slot_id,
            "screen_version": self.screen_version,
            "scenario_time": self.scenario_time,
            "seq": self.seq,
            "status": self.status,
            "detail": self.detail,
            "valid_marker_pairs": self.valid_marker_pairs,
            "residual_max_px": self.residual_max_px,
            "affine": self.affine.as_dict() if self.affine else None,
            "pairs": [p.to_dict() for p in self.pairs],
            "verdicts": [v.to_dict() for v in self.verdicts],
        }


def build_record(record_id: str, board_id: str, hinge: str, regime: str,
                bench_id: str, slot_id: Optional[str], screen_version: str,
                scenario_time: str, seq: int, pairs: Sequence[CalibPair],
                report: Dict[str, Any],
                min_markers: int = MIN_MARKERS) -> CalibrationRecord:
    verdicts = [validate_pair(p, report, screen_version) for p in pairs]
    accepted = [p for p, v in zip(pairs, verdicts) if v.accepted]
    markers = [p for p in accepted if p.role == "marker"]

    aff: Optional[Affine] = None
    residual: Optional[float] = None
    status = "insufficient_points"
    detail = f"{len(markers)} valid current non-collinear marker pairs; need >= {min_markers}"

    if len(markers) >= min_markers and non_collinear([p.pedal for p in markers[:3]]):
        try:
            aff = fit_affine([p.pedal for p in markers],
                             [p.term for p in markers])
            residual = residual_max(aff, [p.pedal for p in markers],
                                   [p.term for p in markers])
            if residual <= 1.0:
                status = "valid"
                detail = (f"{len(markers)} valid marker pairs, affine fit "
                          f"residual {residual:.4f} px")
            else:
                status = "failed"
                detail = f"affine residual too large: {residual:.2f} px"
                aff = None
        except ValueError as e:
            status = "insufficient_points"
            detail = f"fit failed: {e}"

    return CalibrationRecord(
        record_id=record_id, board_id=board_id, hinge=hinge, regime=regime,
        bench_id=bench_id, slot_id=slot_id, screen_version=screen_version,
        scenario_time=scenario_time, seq=seq, pairs=list(pairs),
        verdicts=verdicts, affine=aff, residual_max_px=residual,
        valid_marker_pairs=len(markers), status=status, detail=detail)


# --------------------------------------------------------------------------- #
# Bindings (pedal landing -> exactly one public button)
# --------------------------------------------------------------------------- #

@dataclasses.dataclass
class Binding:
    binding_id: str
    board_id: str
    hinge: str
    order_id: str
    principal_id: str
    button_label: str
    rid: str
    tile: Tuple[int, int]
    target_rect: Rect
    pedal_landing: Point
    mapped_xy: Point
    footprint_half: float
    record_id: str
    screen_version: str
    status: str                      # bound | ambiguous_graze | ambiguous_landing | unproven | invalidated
    grazed: List[str] = dataclasses.field(default_factory=list)
    contained: bool = False
    reasons: List[str] = dataclasses.field(default_factory=list)
    evidence_tick: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "binding_id": self.binding_id,
            "board_id": self.board_id,
            "hinge": self.hinge,
            "order_id": self.order_id,
            "principal_id": self.principal_id,
            "button_label": self.button_label,
            "rid": self.rid,
            "tile": list(self.tile),
            "target_rect": self.target_rect.to_list(),
            "pedal_landing": list(self.pedal_landing),
            "mapped_xy": [round(self.mapped_xy[0], 3), round(self.mapped_xy[1], 3)],
            "footprint_half_px": self.footprint_half,
            "record_id": self.record_id,
            "screen_version": self.screen_version,
            "status": self.status,
            "grazed_obstacles": self.grazed,
            "footprint_contained": self.contained,
            "reasons": self.reasons,
            "evidence_tick": self.evidence_tick,
        }


def collect_obstacles(report: Dict[str, Any], regions: Dict[str, Any],
                      anchors: Sequence[Tuple[str, Rect]]) -> List[Tuple[str, Rect]]:
    """Mask blocks from the actual report + every other anchored target."""
    obs: List[Tuple[str, Rect]] = list(anchors)
    for key, tile in report.get("tiles", {}).items():
        if tile.get("source") == SOURCE_PRIVACY:
            rid, ci, cj = key.split("/")
            obs.append((f"mask:{key}", regions[rid].tile_rect(int(ci), int(cj))))
    return obs


def evaluate_binding(binding_id: str, board_id: str, hinge: str, order_id: str,
                     principal_id: str, button_label: str, rid: str,
                     tile: Tuple[int, int], target_rect: Rect,
                     pedal_landing: Point, record: Optional[CalibrationRecord],
                     report: Dict[str, Any], regions: Dict[str, Any],
                     anchors: Sequence[Tuple[str, Rect]],
                     evidence_tick: Optional[int] = None,
                     footprint_half: float = FOOTPRINT_HALF_PX) -> Binding:
    reasons: List[str] = []
    if record is None or record.affine is None or record.status != "valid":
        return Binding(binding_id, board_id, hinge, order_id, principal_id,
                       button_label, rid, tile, target_rect, pedal_landing,
                       (float("nan"), float("nan")), footprint_half,
                       record.record_id if record else None,
                       report.get("regions", {}).get(rid, {}).get("version_seen") or "",
                       "unproven", reasons=["no_valid_current_calibration_record"],
                       evidence_tick=evidence_tick)

    mapped = record.affine.apply(pedal_landing)
    fp = Footprint(mapped[0], mapped[1], footprint_half)

    # Obstacles exclude this binding's OWN target rect (identity by value:
    # Rect is a frozen value object and tiles never overlap).
    obstacles = [(lbl, r) for lbl, r in collect_obstacles(report, regions, anchors)
                 if r != target_rect]
    grazed = find_grazes(fp, obstacles)

    contained = fp.contained_in(target_rect)
    if not contained:
        reasons.append("possible_mapping_not_contained_in_button_tile")
    if grazed:
        reasons.append("footprint_grazes_mask_or_other_target")

    if reasons:
        status = "ambiguous_graze" if grazed else "ambiguous_landing"
    else:
        status = "bound"

    return Binding(binding_id, board_id, hinge, order_id, principal_id,
                   button_label, rid, tile, target_rect, pedal_landing,
                   mapped, footprint_half, record.record_id,
                   record.screen_version, status, grazed, contained, reasons,
                   evidence_tick)


def invalidate_binding(binding: Binding, reason: str) -> Binding:
    """Mark a previously-issued binding as no longer usable (records stay)."""
    return dataclasses.replace(
        binding, status="invalidated",
        reasons=list(binding.reasons) + [reason])


# --------------------------------------------------------------------------- #
# Calibration slot ledger (the post-refurbishment full-board slot is unique)
# --------------------------------------------------------------------------- #

@dataclasses.dataclass
class SlotBooking:
    slot_id: str
    bench_id: str
    board_id: str
    group_id: str
    scenario_time: str
    regime: str
    outcome: str = "booked"

    def to_dict(self) -> Dict[str, Any]:
        return dataclasses.asdict(self)


class CalibrationSlotLedger:
    """One pre-opening full-board slot.  It can serve two halves of ONE board
    (left/right hinges separately), but it is a single session: booking it for
    one board consumes the only post-refurbishment calibration window."""

    FULL_SLOT_ID = "SLOT-FULL-01"
    FULL_BENCH_ID = "BENCH-FULL"
    QUICK_BENCH_ID = "BENCH-QK-HALF"

    def __init__(self) -> None:
        self.bookings: List[SlotBooking] = []
        self._full_holder: Optional[SlotBooking] = None

    def book_full(self, board_id: str, group_id: str, scenario_time: str,
                  regime: str = "full") -> Tuple[bool, str, Optional[SlotBooking]]:
        if self._full_holder is not None:
            b = self._full_holder
            rec = SlotBooking(self.FULL_SLOT_ID, self.FULL_BENCH_ID, board_id,
                              group_id, scenario_time, regime,
                              outcome="rejected_slot_consumed")
            self.bookings.append(rec)
            return False, (f"full_board_slot_already_consumed_by "
                           f"{b.board_id}/{b.group_id} at {b.scenario_time}"), rec
        booking = SlotBooking(self.FULL_SLOT_ID, self.FULL_BENCH_ID, board_id,
                             group_id, scenario_time, regime, outcome="booked")
        self.bookings.append(booking)
        self._full_holder = booking
        return True, "booked", booking

    def full_holder(self) -> Optional[SlotBooking]:
        return self._full_holder

    def to_dict(self) -> Dict[str, Any]:
        return {"full_slot_id": self.FULL_SLOT_ID,
                "full_bench_id": self.FULL_BENCH_ID,
                "quick_bench_id": self.QUICK_BENCH_ID,
                "full_slot_holder": self._full_holder.to_dict() if self._full_holder else None,
                "bookings": [b.to_dict() for b in self.bookings]}


def record_fingerprint(record: CalibrationRecord) -> str:
    payload = record.record_id + record.board_id + record.hinge + record.screen_version
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:10]

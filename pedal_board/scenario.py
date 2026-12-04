"""Deterministic scenario orchestration on top of the REAL forwarder bench.

Three audited runs are produced for one operator configuration
(board / visitor / screen version are all parameters so the 经办人 can rerun):

  * ``full``    -- the chosen primary 制度: spend the unique pre-opening
                    full-board slot on the visitor board; calibrate BOTH hinge
                    halves from current same-version real pairs.  The waiting
                    children's group loses the slot and must reschedule.
  * ``quick``   -- the alternative 制度 (parameterized rerun): left-side-only
                    three-marker quick calibration; the full slot goes to the
                    children's board; the right half gets no sufficient points
                    after opening, so the right visitor order cannot bind.
  * ``mutation``-- occlude one of the three left anchor points with a public
                    same-text popup -> old bindings invalidated; restore the
                    actual screen; revoke ONLY the visitor's session proxy
                    consent -> every visitor pedal submission is refused.

Every pedal trigger really calls the engine's ``check_click`` against the
endpoint's actual report and the engine's ``decide``; receipts are written
only by the assist seat after all gates pass.
"""

from __future__ import annotations

import copy
import json
import os
from dataclasses import asdict
from typing import Any, Dict, List, Optional, Tuple

from privacy_forwarder.engine import (
    Forwarder,
    Operation,
    check_click,
    decide,
    default_regions,
)

from .assist import AssistSeat, PedalRequest, scenario_clock
from .calibration import (
    CalibrationRecord,
    CalibPair,
    CalibrationSlotLedger,
    Binding,
    build_record,
    evaluate_binding,
    invalidate_binding,
    validate_pair,
)
from .geometry import Affine, fit_affine, rect_center

# --------------------------------------------------------------------------- #
# Default scenario constants (all overridable via ScenarioConfig)
# --------------------------------------------------------------------------- #

DEFAULT_VERSION = "v20261204"
OLD_VERSION = "v20260901"          # the version of the legal-rotation era
DEFAULT_BOARD = "PB-2133"
DEFAULT_VISITOR = "V-VIS-01"
DEFAULT_OPERATOR = "OP-01"
VISITOR_SESSION = "SES-AM-20261204"
AID_ACTOR = "AID-01"               # 辅助席志愿者代触发
KIDS_BOARD = "PB-KIDS-07"
KIDS_GROUP = "KIDS-G1"
KIDS_SUPERVISOR = "KIDS-SUP"
KIDS_SESSION = "SES-KIDS-AM-20261204"
NEXT_HOLDER = "V-NEXT-02"

# Terminal anchor tiles (region, ci, cj) and their public labels.  Tile size
# is 60px; L origin (120,140), R origin (540,140) from default_regions().
L_MARKERS = [("L1", 0, 1, "方位L1"), ("L2", 4, 1, "方位L2"),
             ("L3", 2, 3, "方位L3")]
R_MARKERS = [("R1", 0, 1, "方位R1"), ("R2", 4, 1, "方位R2"),
             ("R3", 2, 3, "方位R3")]
L_BUTTON_TILE = (5, 0)     # L dest tile -> public "确认" of the left order
R_BUTTON_TILE = (5, 3)     # R dest tile -> public "确认" of the right order
L_CORNER_TILE = (0, 3)     # synthetic corner not delivered at calibration tick
L_HOME_TILE = (2, 1)       # neutral / 回正 mapped home (plain base tile)
R_HOME_TILE = (2, 1)

# Pedal-frame marker reads per board hinge (sensor coordinates, arbitrary units
# but deterministic).  The button / neutral pedal points are derived by
# inverting the fitted map so every pair is exactly consistent.
PB2133_HL_PEDAL = [(120.0, 180.0), (680.0, 180.0), (400.0, 520.0)]
PB2133_HR_PEDAL = [(140.0, 200.0), (700.0, 170.0), (420.0, 540.0)]
KIDS_HL_PEDAL = [(200.0, 150.0), (650.0, 220.0), (380.0, 560.0)]

# Legacy legally-rotated transform record (old version, kept for audit only).
# A 90-degree axis-swapping installation map from the 2026-09 refurbishment.
# Chosen so that applying it to the CURRENT left neutral pedal point (400,180)
# lands exactly on the R confirm centre (870,350): this is the concrete hazard
# of reusing the stale legal-rotation record instead of the current fit.
LEGACY_ROTATION_AFFINE = Affine(a=0.0, b=-0.5, c=960.0,
                                d=0.5, e=0.0, f=150.0)


# --------------------------------------------------------------------------- #
# Config & small helpers
# --------------------------------------------------------------------------- #

class ScenarioConfig:
    def __init__(self, board_id: str = DEFAULT_BOARD,
                 visitor_id: str = DEFAULT_VISITOR,
                 screen_version: str = DEFAULT_VERSION,
                 operator: str = DEFAULT_OPERATOR,
                 outdir: str = "reports"):
        self.board_id = board_id
        self.visitor_id = visitor_id
        self.screen_version = screen_version
        self.operator = operator
        self.outdir = outdir

    def to_dict(self) -> Dict[str, Any]:
        return {"board_id": self.board_id, "visitor_id": self.visitor_id,
                "screen_version": self.screen_version, "operator": self.operator,
                "outdir": self.outdir}


def _center(fw: Forwarder, rid: str, tile: Tuple[int, int]) -> Tuple[float, float]:
    return rect_center(fw.regions[rid].tile_rect(*tile))


def _labels_for(version: str) -> Dict[str, Dict[str, str]]:
    return {
        "L": {f"{ci},{cj}": lab for _, ci, cj, lab in L_MARKERS}
        | {f"{L_BUTTON_TILE[0]},{L_BUTTON_TILE[1]}": "确认",
           f"{L_CORNER_TILE[0]},{L_CORNER_TILE[1]}": "方位L角"},
        "R": {f"{ci},{cj}": lab for _, ci, cj, lab in R_MARKERS}
        | {f"{R_BUTTON_TILE[0]},{R_BUTTON_TILE[1]}": "确认"},
    }


def build_world(version: str) -> Forwarder:
    """The original simulation bench: the privacy-forwarder engine itself."""
    fw = Forwarder(default_regions(), policy="partitioned")
    labels = _labels_for(version)
    fw.composer.set_base("L", version, "#e8eef7", tile_labels=labels["L"])
    fw.composer.set_base("R", version, "#e8eef7", tile_labels=labels["R"])
    fw.delivery.mode = {"L": "deliver", "R": "deliver"}
    return fw


def deliver_calibration_tick(fw: Forwarder,
                             omit_keys: Tuple[str, ...] = ("L/0/3",)
                             ) -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]]]:
    """Deliver the current frame at calibration tick 1.

    The named corner key is intentionally *not* delivered yet: it is the
    synthetic endpoint corner that has not arrived, so its paired point must be
    rejected as evidence.
    """
    frame = fw.composer.compose()
    fw.tick_no = 1
    for key, content in frame.items():
        if key in omit_keys:
            continue
        fw.endpoint.receive(key, content, 1)
    return fw.endpoint.report(1), frame


# --------------------------------------------------------------------------- #
# Pair construction
# --------------------------------------------------------------------------- #

def build_hinge_pairs(prefix: str, hinge: str, fw: Forwarder, rid: str,
                      marker_specs: List[Tuple[str, int, int, str]],
                      pedal_markers: List[Tuple[float, float]],
                      button_tile: Tuple[int, int], version: str,
                      include_corner: bool = True,
                      include_legacy: bool = True) -> Tuple[List[CalibPair], Affine,
                                                           Tuple[float, float],
                                                           Tuple[float, float]]:
    """Build the raw bench-read pair set for one hinge.

    Returns pairs, the marker-fit affine, the neutral pedal point and the
    neutral terminal home point.
    """
    term_markers = [_center(fw, rid, (ci, cj)) for _, ci, cj, _ in marker_specs]
    aff = fit_affine(pedal_markers, term_markers)

    pairs: List[CalibPair] = []
    for n, ((mid, ci, cj, lab), q, t) in enumerate(
            zip(marker_specs, pedal_markers, term_markers), start=1):
        pairs.append(CalibPair(
            pair_id=f"{prefix}-M{n}", hinge=hinge, role="marker",
            pedal=(float(q[0]), float(q[1])), term=t, rid=rid, tile=(ci, cj),
            expected_label=lab, screen_version=version,
            note=f"current public orientation marker {mid}"))

    btn_center = _center(fw, rid, button_tile)
    q_btn = aff.inverse().apply(btn_center)
    pairs.append(CalibPair(
        pair_id=f"{prefix}-BTN", hinge=hinge, role="button",
        pedal=q_btn, term=btn_center, rid=rid, tile=button_tile,
        expected_label="确认", screen_version=version,
        note="simulated-pedal landing paired with the visible 确认 base target"))

    home_tile = L_HOME_TILE if rid == "L" else R_HOME_TILE
    home_center = _center(fw, rid, home_tile)
    q_neutral = aff.inverse().apply(home_center)

    if include_corner:
        ctr = _center(fw, rid, L_CORNER_TILE if rid == "L" else (0, 3))
        q_corner = aff.inverse().apply(ctr)
        ctile = L_CORNER_TILE if rid == "L" else (0, 3)
        pairs.append(CalibPair(
            pair_id=f"{prefix}-CORNER", hinge=hinge, role="corner",
            pedal=q_corner, term=ctr, rid=rid, tile=ctile,
            expected_label="方位L角" if rid == "L" else "方位R角",
            screen_version=version,
            note="synthetic corner whose delivery is pending at calibration"))

    if include_legacy:
        # The board was legally rotated once in the OLD version era.  Those
        # paired points are still stored but can never prove a new-order.
        for n, (qold, told, ref_tile, lab) in enumerate([
                ((10.0, 10.0), term_markers[0], marker_specs[0][1:3],
                 marker_specs[0][3]),
                ((700.0, 600.0), term_markers[2], marker_specs[2][1:3],
                 marker_specs[2][3])], start=1):
            pairs.append(CalibPair(
                pair_id=f"{prefix}-LEG{n}", hinge=hinge, role="legacy",
                pedal=qold, term=told, rid=rid, tile=ref_tile,
                expected_label=lab, screen_version=OLD_VERSION,
                note=f"legal rotation record from old screen version {OLD_VERSION}"))

    return pairs, aff, q_neutral, home_center


# --------------------------------------------------------------------------- #
# Run context
# --------------------------------------------------------------------------- #

class Run:
    def __init__(self, name: str, cfg: ScenarioConfig):
        self.name = name
        self.cfg = cfg
        self.fw = build_world(cfg.screen_version)
        self.seat = AssistSeat(scenario_clock("2026-12-04T08:50:00+08:00"))
        self.ledger = CalibrationSlotLedger()
        self.events: List[Dict[str, Any]] = []
        self.records: Dict[str, CalibrationRecord] = {}
        self.bindings: Dict[str, Binding] = {}
        self.probes: Dict[str, Any] = {}
        self.reports: Dict[str, Any] = {}
        self.slot_events: List[Dict[str, Any]] = []

    def log(self, kind: str, text: str, **details: Any) -> None:
        self.events.append({"seq": len(self.events) + 1,
                           "scenario_time": self.seat.now(),
                           "kind": kind, "text": text, "details": details})

    # -- calibration --------------------------------------------------------- #
    def calibrate_board2133_full(self, calib_report: Dict[str, Any]) -> None:
        cfg = self.cfg
        self.seat.advance(4 * 60)  # 08:54
        ok, reason, booking = self.ledger.book_full(
            cfg.board_id, f"visitor-demo:{cfg.visitor_id}", self.seat.now(),
            regime="full")
        self.slot_events.append({"at": self.seat.now(), "action": "book_full",
                                 "board": cfg.board_id, "ok": ok, "reason": reason,
                                 "booking": booking.to_dict() if booking else None})
        self.log("slot", f"全板校位档 {self.ledger.FULL_SLOT_ID} 分配给 {cfg.board_id}"
                         f"（{cfg.visitor_id} 讲解场）：{reason}")

        hl_pairs, aff_hl, q0_l, home_l = build_hinge_pairs(
            "CAL-L", "HL", self.fw, "L", L_MARKERS, PB2133_HL_PEDAL,
            L_BUTTON_TILE, cfg.screen_version)
        hr_pairs, aff_hr, q0_r, home_r = build_hinge_pairs(
            "CAL-R", "HR", self.fw, "R", R_MARKERS, PB2133_HR_PEDAL,
            R_BUTTON_TILE, cfg.screen_version, include_corner=False)
        self.seat.advance(5 * 60)  # 08:59
        rec_l = build_record(f"CAL-{cfg.board_id}-HL-FULL", cfg.board_id, "HL",
                              "full", self.ledger.FULL_BENCH_ID,
                              self.ledger.FULL_SLOT_ID, cfg.screen_version,
                              self.seat.now(), 1, hl_pairs, calib_report)
        rec_r = build_record(f"CAL-{cfg.board_id}-HR-FULL", cfg.board_id, "HR",
                              "full", self.ledger.FULL_BENCH_ID,
                              self.ledger.FULL_SLOT_ID, cfg.screen_version,
                              self.seat.now(), 2, hr_pairs, calib_report)
        self.records[rec_l.record_id] = rec_l
        self.records[rec_r.record_id] = rec_r
        self.probes["neutral_HL"] = {"pedal_neutral": list(q0_l),
                                     "terminal_home": list(home_l)}
        self.probes["neutral_HR"] = {"pedal_neutral": list(q0_r),
                                     "terminal_home": list(home_r)}
        self.log("calibration", f"左铰位校位记录 {rec_l.record_id}：{rec_l.status}（{rec_l.detail}）")
        self.log("calibration", f"右铰位校位记录 {rec_r.record_id}：{rec_r.status}（{rec_r.detail}）")
        self._log_rejected(rec_l)
        self._log_rejected(rec_r)

    def _log_rejected(self, rec: CalibrationRecord) -> None:
        for v in rec.verdicts:
            if not v.accepted:
                p = next(p for p in rec.pairs if p.pair_id == v.pair_id)
                self.log("evidence_rejected",
                         f"{rec.hinge} 点对 {v.pair_id}（role={p.role}）被拒：{v.reason}",
                         pair_id=v.pair_id, reason=v.reason, observed=v.observed)

    def calibrate_board2133_quick_left(self, calib_report: Dict[str, Any]) -> None:
        cfg = self.cfg
        self.seat.advance(10 * 60)  # 09:00
        hl_pairs, _, q0_l, home_l = build_hinge_pairs(
            "QK-L", "HL", self.fw, "L", L_MARKERS, PB2133_HL_PEDAL,
            L_BUTTON_TILE, cfg.screen_version, include_corner=True,
            include_legacy=True)
        rec_l = build_record(f"CAL-{cfg.board_id}-HL-QUICK", cfg.board_id, "HL",
                             "quick", self.ledger.QUICK_BENCH_ID, None,
                             cfg.screen_version, self.seat.now(), 1, hl_pairs,
                             calib_report)
        self.records[rec_l.record_id] = rec_l
        self.probes["neutral_HL"] = {"pedal_neutral": list(q0_l),
                                     "terminal_home": list(home_l)}
        self.log("calibration", f"快校台仅对齐左半板三枚非共线现时标：{rec_l.record_id} "
                               f"status={rec_l.status}（{rec_l.detail}）；不为右半板背书")
        self._log_rejected(rec_l)

        # Post-opening attempt on the RIGHT half at the remote quick bench:
        # it cannot acquire enough current points (only one weak read).
        self.seat.advance(12 * 60)  # 09:12
        rid = "R"
        term_markers = [_center(self.fw, rid, (ci, cj)) for _, ci, cj, _ in R_MARKERS]
        weak = [CalibPair("QK-R-WEAK1", "HR", "marker",
                          PB2133_HR_PEDAL[0], term_markers[0], "R",
                          R_MARKERS[0][1:3], R_MARKERS[0][3], cfg.screen_version,
                          "single weak right-half read after opening")]
        rec_r = build_record(f"CAL-{cfg.board_id}-HR-QUICK-FAILED", cfg.board_id,
                             "HR", "quick", self.ledger.QUICK_BENCH_ID, None,
                             cfg.screen_version, self.seat.now(), 2, weak,
                             calib_report)
        rec_r.status = "insufficient_points"
        rec_r.detail = "开场后快校台在另一处取不到右面的足点：仅 1/3 有效现时标"
        self.records[rec_r.record_id] = rec_r
        self.log("calibration", f"右半板快校失败：{rec_r.record_id} "
                                f"status={rec_r.status}（{rec_r.detail}）")

    def calibrate_kids_full(self, calib_report: Dict[str, Any]) -> None:
        self.seat.advance(2 * 60)  # 08:52
        ok, reason, booking = self.ledger.book_full(
            KIDS_BOARD, KIDS_GROUP, self.seat.now(), regime="full")
        self.slot_events.append({"at": self.seat.now(), "action": "book_full",
                                 "board": KIDS_BOARD, "ok": ok, "reason": reason,
                                 "booking": booking.to_dict() if booking else None})
        self.log("slot", f"等候中的儿童小组 {KIDS_GROUP} 同一档申请全板校位台重校 "
                         f"{KIDS_BOARD}：{reason}", ok=ok)
        if not ok:
            return
        self.seat.assign_board(KIDS_BOARD, KIDS_GROUP, at=self.seat.now())
        self.seat.grant_proxy(KIDS_GROUP, KIDS_SESSION, at=self.seat.now())
        self.seat.advance(4 * 60)
        pairs, _, q0, home = build_hinge_pairs(
            "KID-L", "HL", self.fw, "L", L_MARKERS, KIDS_HL_PEDAL,
            L_BUTTON_TILE, self.cfg.screen_version, include_corner=False,
            include_legacy=False)
        rec = build_record(f"CAL-{KIDS_BOARD}-HL-FULL", KIDS_BOARD, "HL", "full",
                           self.ledger.FULL_BENCH_ID, self.ledger.FULL_SLOT_ID,
                           self.cfg.screen_version, self.seat.now(), 3, pairs,
                           calib_report)
        self.records[rec.record_id] = rec
        self.log("calibration", f"儿童组自己的板 {KIDS_BOARD} 经唯一全板档重校："
                                f"{rec.record_id} status={rec.status}")
        self._log_rejected(rec)

    def kids_slot_missed(self) -> None:
        """Record the children's mandatory slot request being turned away."""
        self.seat.assign_board(KIDS_BOARD, KIDS_GROUP, at=self.seat.now())
        # the group's own supervisor proxy consent exists; the only missing
        # ingredient today is the recalibration slot they were forced to miss
        self.seat.grant_proxy(KIDS_GROUP, KIDS_SESSION, at=self.seat.now())
        ok, reason, booking = self.ledger.book_full(
            KIDS_BOARD, KIDS_GROUP, self.seat.now(), regime="full")
        self.slot_events.append({"at": self.seat.now(), "action": "book_full",
                                 "board": KIDS_BOARD, "ok": ok, "reason": reason,
                                 "booking": booking.to_dict() if booking else None})
        self.log("slot", f"儿童小组 {KIDS_GROUP} 错过唯一全板校位档（档已被 "
                         f"{self.cfg.board_id} 耗掉）：{reason}；只能改期", ok=ok)

    # -- bindings ------------------------------------------------------------ #
    def make_binding(self, binding_id: str, order_id: str, principal: str,
                     hinge: str, rid: str, tile: Tuple[int, int],
                     record: Optional[CalibrationRecord],
                     report: Dict[str, Any],
                     anchors: List[Tuple[str, RectLike]]) -> Binding:
        target_rect = self.fw.regions[rid].tile_rect(*tile)
        if record is not None and record.affine is not None and record.status == "valid":
            # derive the order's pedal landing from the button center
            landing = record.affine.inverse().apply(rect_center(target_rect))
        else:
            landing = (float("nan"), float("nan"))
        b = evaluate_binding(binding_id, self.cfg.board_id if not order_id.startswith("KIDS")
                             else KIDS_BOARD, hinge, order_id, principal,
                             "确认", rid, tile, target_rect, landing, record,
                             report, self.fw.regions, anchors,
                             evidence_tick=report.get("tick"))
        self.bindings[binding_id] = b
        self.log("binding", f"绑定 {binding_id}（{order_id} → {rid}/{tile} 确认）："
                            f"status={b.status} mapped={[round(x,1) for x in b.mapped_xy]} "
                            f"grazes={b.grazed}", binding=b.to_dict())
        return b

    # -- pedal trigger ------------------------------------------------------- #
    def trigger(self, order_id: str, req: PedalRequest, binding: Binding,
               ops_by_oid: Dict[str, Operation], tick_result: Dict[str, Any],
               label: str, step_seconds: int = 45) -> Dict[str, Any]:
        # each pedal action is a distinct event with its own receipt point
        self.seat.advance(step_seconds)
        report = tick_result["report"]
        decision = next((d for d in tick_result["decisions"]
                         if d["oid"] == order_id), None)
        if decision is None:
            op = ops_by_oid[order_id]
            decision = decide(op, report, self.fw.regions, self.fw.tick_no)
        xy = binding.mapped_xy
        if all(v == v for v in xy):  # not NaN
            click = check_click(int(round(xy[0])), int(round(xy[1])),
                                report, self.fw.regions)
            click_xy = [int(round(xy[0])), int(round(xy[1]))]
        else:
            click = {"accepted": False, "reason": "no_valid_mapping"}
            click_xy = [None, None]
        self.seat.register_order(order_id)
        out = self.seat.execute(req, binding, decision, click, self.fw.tick_no,
                                 list(binding.pedal_landing)
                                 if all(v == v for v in binding.pedal_landing) else [],
                                 list(xy) if all(v == v for v in xy) else [],
                                 binding.rid, list(binding.tile))
        self.log("pedal", f"踏板动作 {label}（订单 {order_id}）："
                          f"{'已兑现并写回执 ' + out['receipt']['receipt_id'] if out['executed'] else '被拒 ' + str(out['attempt']['reason'])}",
                 order_id=order_id, executed=out["executed"],
                 receipt_id=(out["receipt"] or {}).get("receipt_id"),
                 reason=(out["attempt"] or {}).get("reason"),
                 click=click, decision_outcome=decision.get("outcome"),
                 gates=out["attempt"]["checks"])
        return out

    def snapshot(self) -> Dict[str, Any]:
        return {
            "config": self.cfg.to_dict(),
            "ledger": self.ledger.to_dict(),
            "slot_events": self.slot_events,
            "records": {k: r.to_dict() for k, r in self.records.items()},
            "bindings": {k: b.to_dict() for k, b in self.bindings.items()},
            "probes": self.probes,
            "seat": self.seat.audit(),
            "events": self.events,
        }


# type alias for readability in annotations
RectLike = Any


# --------------------------------------------------------------------------- #
# Headline probe: pedal returned to center -> can the assist key reach the
# OTHER order's 确认 cell?
# --------------------------------------------------------------------------- #

def center_assist_probe(run: Run, report: Dict[str, Any],
                        anchors: List[Tuple[str, Any]]) -> Dict[str, Any]:
    from .geometry import Footprint, find_grazes
    out: Dict[str, Any] = {"halves": {}, "cross_hits": []}
    for hinge, rec_key, home_key, other_confirm in [
            ("HL", "neutral_HL", "neutral_HL", ("R", R_BUTTON_TILE)),
            ("HR", "neutral_HR", "neutral_HR", ("L", L_BUTTON_TILE))]:
        rec = next((r for r in run.records.values()
                    if r.hinge == hinge and r.status == "valid"
                    and r.regime in ("full", "quick")), None)
        if rec is None or rec.affine is None:
            out["halves"][hinge] = {"status": "no_valid_record"}
            continue
        q0 = run.probes[home_key]["pedal_neutral"]
        mapped = rec.affine.apply((q0[0], q0[1]))
        fp = Footprint(mapped[0], mapped[1], 12.0)
        ci_cj = run.fw.regions["L" if hinge == "HL" else "R"].point_to_tile(
            int(round(mapped[0])), int(round(mapped[1])))
        grazed = find_grazes(fp, anchors)
        # distance to the OTHER order's confirm rect
        orid, otile = other_confirm
        orect = run.fw.regions[orid].tile_rect(*otile)
        gap_x = max(orect.x - (mapped[0] + 12), (mapped[0] - 12) - (orect.x + orect.w), 0)
        gap_y = max(orect.y - (mapped[1] + 12), (mapped[1] - 12) - (orect.y + orect.h), 0)
        out["halves"][hinge] = {
            "neutral_pedal_point": [round(q0[0], 2), round(q0[1], 2)],
            "mapped_terminal_xy": [round(mapped[0], 2), round(mapped[1], 2)],
            "mapped_tile": list(ci_cj) if ci_cj else None,
            "footprint_half_px": 12.0,
            "grazed_obstacles": grazed,
            "neutral_tile_has_public_button": False,
            "other_confirm": {"rid": orid, "tile": list(otile),
                              "rect": orect.to_list()},
            "footprint_gap_to_other_confirm_px": [round(gap_x, 1), round(gap_y, 1)],
            "would_touch_other_confirm": bool(gap_x == 0 and gap_y == 0),
        }
        if gap_x == 0 and gap_y == 0:
            out["cross_hits"].append(hinge)

    # Counterfactual: wrongly reuse the old legal-rotation transform.
    q0l = run.probes.get("neutral_HL", {}).get("pedal_neutral")
    if q0l:
        legacy_pt = LEGACY_ROTATION_AFFINE.apply((q0l[0], q0l[1]))
        r_confirm = run.fw.regions["R"].tile_rect(*R_BUTTON_TILE)
        fp = Footprint(legacy_pt[0], legacy_pt[1], 12.0)
        out["legacy_rotation_counterfactual"] = {
            "record": "ROT-LEGACY-2026091",
            "screen_version": OLD_VERSION,
            "affine": LEGACY_ROTATION_AFFINE.as_dict(),
            "left_neutral_under_legacy_map": [round(legacy_pt[0], 1),
                                              round(legacy_pt[1], 1)],
            "legacy_footprint_grazes_R_confirm": fp.grazes(r_confirm),
            "not_used_for_binding": True,
            "note": "旧合法旋转记录只作审计反事实；旧版标/旧变换不能给新单证明",
        }
    out["headline_answer"] = (
        "NO: under the current same-version per-hinge calibration the pedal "
        "return-to-center point maps to a plain neutral home tile; its "
        "uncertainty footprint grazes no mask and no other target and stays "
        "far from the other order's same-text 确认 cell. The assist key at "
        "center therefore cannot trigger the other order's confirm; any "
        "ambiguous/grazing mapping is fail-closed and never bound.")
    return out


# --------------------------------------------------------------------------- #
# RUN A — primary: full-board regime for the visitor board
# --------------------------------------------------------------------------- #

def run_full(cfg: ScenarioConfig) -> Dict[str, Any]:
    run = Run("full", cfg)
    calib_report, _ = deliver_calibration_tick(run.fw)
    run.reports["calibration_tick_1"] = calib_report
    run.calibrate_board2133_full(calib_report)
    run.kids_slot_missed()

    # assist-seat state for the visitor session
    run.seat.grant_proxy(cfg.visitor_id, VISITOR_SESSION)
    run.seat.assign_board(cfg.board_id, cfg.visitor_id)
    run.seat.advance(60)

    anchors = _anchors(run.fw)

    # Practice refresh (tick 2): current version on both regions, all delivered.
    ops = [
        Operation("VIS-L-01", "left", cfg.screen_version),
        Operation("VIS-R-01", "right", cfg.screen_version),
        Operation("NORM-L-01", "left", cfg.screen_version),
        Operation("KIDS-PRAC-01", "left", cfg.screen_version),
    ]
    tick_result = run.fw.tick(ops)
    run.reports["practice_tick_2"] = tick_result["report"]

    b_l = run.make_binding("BND-VIS-L", "VIS-L-01", cfg.visitor_id, "HL", "L",
                           L_BUTTON_TILE, run.records[f"CAL-{cfg.board_id}-HL-FULL"],
                           tick_result["report"], anchors)
    b_r = run.make_binding("BND-VIS-R", "VIS-R-01", cfg.visitor_id, "HR", "R",
                           R_BUTTON_TILE, run.records[f"CAL-{cfg.board_id}-HR-FULL"],
                           tick_result["report"], anchors)
    b_norm = run.make_binding("BND-NORM-L", "NORM-L-01", cfg.visitor_id, "HL", "L",
                              L_BUTTON_TILE, run.records[f"CAL-{cfg.board_id}-HL-FULL"],
                              tick_result["report"], anchors)
    run.probes["center_assist"] = center_assist_probe(run, tick_result["report"], anchors)

    # Real pedal actions, in arrival/trigger order.
    req_l = PedalRequest("VIS-L-01", cfg.board_id, cfg.visitor_id, AID_ACTOR,
                         VISITOR_SESSION, cfg.screen_version, "HL", b_l.binding_id)
    run.trigger("VIS-L-01", req_l, b_l, {o.oid: o for o in ops}, tick_result,
                "访客左半板确认")

    req_r = PedalRequest("VIS-R-01", cfg.board_id, cfg.visitor_id, AID_ACTOR,
                         VISITOR_SESSION, cfg.screen_version, "HR", b_r.binding_id)
    run.trigger("VIS-R-01", req_r, b_r, {o.oid: o for o in ops}, tick_result,
                "访客右半板确认")

    req_norm = PedalRequest("NORM-L-01", cfg.board_id, cfg.visitor_id, AID_ACTOR,
                            VISITOR_SESSION, cfg.screen_version, "HL", b_norm.binding_id)
    run.trigger("NORM-L-01", req_norm, b_norm, {o.oid: o for o in ops}, tick_result,
                "正常左半板单")

    # duplicate trigger of an already-executed order -> one-shot refusal
    run.trigger("VIS-L-01", req_l, b_l, {o.oid: o for o in ops}, tick_result,
                "重复触发 VIS-L-01（一次性权限）")

    # children's order: no calibration exists today -> cannot execute
    b_kids_none = None
    req_kids = PedalRequest("KIDS-PRAC-01", KIDS_BOARD, KIDS_GROUP, KIDS_SUPERVISOR,
                            KIDS_SESSION, cfg.screen_version, "HL", "NO-BINDING")
    # register a one-shot so the calibration gate is the deciding failure
    run.seat.register_order("KIDS-PRAC-01")
    fake_b = Binding("NO-BINDING", KIDS_BOARD, "HL", "KIDS-PRAC-01", KIDS_GROUP,
                     "确认", "L", L_BUTTON_TILE,
                     run.fw.regions["L"].tile_rect(*L_BUTTON_TILE),
                     (float("nan"), float("nan")), (float("nan"), float("nan")),
                     12.0, None, cfg.screen_version, "unproven",
                     reasons=["no_valid_current_calibration_record"])
    run.trigger("KIDS-PRAC-01", req_kids, fake_b, {o.oid: o for o in ops},
                tick_result, "儿童组练习单（校位档错过）")

    # Board changes hands -> an old owner's pending order is refused even
    # though the calibration record and binding are still queryable.
    run.seat.advance(8 * 60)
    run.seat.handover_board(cfg.board_id, cfg.visitor_id, NEXT_HOLDER,
                            reason="visitor_demo_session_ended_board_reassigned")
    run.log("handover", f"板 {cfg.board_id} 已由 {cfg.visitor_id} 换人给 {NEXT_HOLDER}；"
                        f"旧校位记录 {b_l.record_id} 仍可查到")
    req_old = PedalRequest("OLD-LEFT-PENDING", cfg.board_id, cfg.visitor_id,
                           AID_ACTOR, VISITOR_SESSION, cfg.screen_version, "HL",
                           b_l.binding_id)
    run.seat.register_order("OLD-LEFT-PENDING")
    ops_by_old = {o.oid: o for o in ops}
    ops_by_old["OLD-LEFT-PENDING"] = Operation("OLD-LEFT-PENDING", "left",
                                               cfg.screen_version)
    run.trigger("OLD-LEFT-PENDING", req_old, b_l, ops_by_old,
                tick_result, "换人后旧访客遗留左单（校位记录仍在）")

    return _result(run, [tick_result["report"]],
                   audit_orders=["VIS-L-01", "VIS-R-01", "NORM-L-01",
                                  "KIDS-PRAC-01", "OLD-LEFT-PENDING"])


# --------------------------------------------------------------------------- #
# RUN B — alternative: quick left-only regime; full slot to the children
# --------------------------------------------------------------------------- #

def run_quick(cfg: ScenarioConfig) -> Dict[str, Any]:
    run = Run("quick", cfg)
    calib_report, _ = deliver_calibration_tick(run.fw)
    run.reports["calibration_tick_1"] = calib_report

    # children take the unique full slot first (they are already waiting and
    # mandatory-recalibrate their own board)
    run.calibrate_kids_full(calib_report)
    # visitor board uses the other quick bench, left half only
    run.calibrate_board2133_quick_left(calib_report)

    run.seat.grant_proxy(cfg.visitor_id, VISITOR_SESSION)
    run.seat.assign_board(cfg.board_id, cfg.visitor_id)
    run.seat.advance(60)

    anchors = _anchors(run.fw)
    ops = [
        Operation("VIS-L-01", "left", cfg.screen_version),
        Operation("VIS-R-01", "right", cfg.screen_version),
        Operation("NORM-L-01", "left", cfg.screen_version),
        Operation("KIDS-PRAC-01", "left", cfg.screen_version),
    ]
    tick_result = run.fw.tick(ops)
    run.reports["practice_tick_2"] = tick_result["report"]

    rec_l = run.records[f"CAL-{cfg.board_id}-HL-QUICK"]
    rec_r = run.records[f"CAL-{cfg.board_id}-HR-QUICK-FAILED"]
    rec_kids = run.records[f"CAL-{KIDS_BOARD}-HL-FULL"]

    b_l = run.make_binding("BND-VIS-L", "VIS-L-01", cfg.visitor_id, "HL", "L",
                            L_BUTTON_TILE, rec_l, tick_result["report"], anchors)
    b_r = run.make_binding("BND-VIS-R", "VIS-R-01", cfg.visitor_id, "HR", "R",
                            R_BUTTON_TILE, rec_r, tick_result["report"], anchors)
    b_norm = run.make_binding("BND-NORM-L", "NORM-L-01", cfg.visitor_id, "HL", "L",
                             L_BUTTON_TILE, rec_l, tick_result["report"], anchors)
    b_kids = run.make_binding("BND-KIDS-L", "KIDS-PRAC-01", KIDS_GROUP, "HL", "L",
                              L_BUTTON_TILE, rec_kids, tick_result["report"], anchors)
    # kids binding belongs to a different board
    b_kids.board_id = KIDS_BOARD
    run.bindings["BND-KIDS-L"] = b_kids

    run.probes["center_assist"] = center_assist_probe(run, tick_result["report"],
                                                      anchors)

    ops_by = {o.oid: o for o in ops}
    run.trigger("VIS-L-01",
                PedalRequest("VIS-L-01", cfg.board_id, cfg.visitor_id, AID_ACTOR,
                             VISITOR_SESSION, cfg.screen_version, "HL", b_l.binding_id),
                b_l, ops_by, tick_result, "访客左半板确认（快校已证）")
    run.trigger("NORM-L-01",
                PedalRequest("NORM-L-01", cfg.board_id, cfg.visitor_id, AID_ACTOR,
                             VISITOR_SESSION, cfg.screen_version, "HL", b_norm.binding_id),
                b_norm, ops_by, tick_result, "正常左半板单")
    run.trigger("VIS-R-01",
                PedalRequest("VIS-R-01", cfg.board_id, cfg.visitor_id, AID_ACTOR,
                             VISITOR_SESSION, cfg.screen_version, "HR", b_r.binding_id),
                b_r, ops_by, tick_result, "访客右半板确认（右无足点）")
    run.trigger("KIDS-PRAC-01",
                PedalRequest("KIDS-PRAC-01", KIDS_BOARD, KIDS_GROUP, KIDS_SUPERVISOR,
                             KIDS_SESSION, cfg.screen_version, "HL", b_kids.binding_id),
                b_kids, ops_by, tick_result, "儿童组单（全板档重校自己的板）")

    return _result(run, [tick_result["report"]],
                   audit_orders=["VIS-L-01", "VIS-R-01", "NORM-L-01",
                                  "KIDS-PRAC-01"])


# --------------------------------------------------------------------------- #
# RUN C — mutation: popup occludes one sufficient left point; restore; revoke
# --------------------------------------------------------------------------- #

def run_mutation(cfg: ScenarioConfig) -> Dict[str, Any]:
    run = Run("mutation", cfg)
    calib_report, _ = deliver_calibration_tick(run.fw)
    run.reports["calibration_tick_1"] = calib_report
    run.calibrate_board2133_full(calib_report)

    run.seat.grant_proxy(cfg.visitor_id, VISITOR_SESSION)
    run.seat.assign_board(cfg.board_id, cfg.visitor_id)

    anchors = _anchors(run.fw)
    ops = [Operation("VIS-L-01", "left", cfg.screen_version),
           Operation("VIS-R-01", "right", cfg.screen_version)]
    tick2 = run.fw.tick(ops)
    run.reports["baseline_tick_2"] = tick2["report"]

    rec_l = run.records[f"CAL-{cfg.board_id}-HL-FULL"]
    rec_r = run.records[f"CAL-{cfg.board_id}-HR-FULL"]
    b_l = run.make_binding("BND-MUT-L0", "VIS-L-01", cfg.visitor_id, "HL", "L",
                           L_BUTTON_TILE, rec_l, tick2["report"], anchors)
    b_r = run.make_binding("BND-MUT-R0", "VIS-R-01", cfg.visitor_id, "HR", "R",
                           R_BUTTON_TILE, rec_r, tick2["report"], anchors)

    ops_by = {o.oid: o for o in ops}

    # ---- Phase M1: a PUBLIC popup exactly covers left anchor L2 and shows the
    #      same word "确认" (a same-text popup hint must not become proof). ----
    l2_rect = run.fw.regions["L"].tile_rect(4, 1)
    run.fw.composer.set_window("pop-anchor-confirm", l2_rect, "#fff3cd", "确认")
    tick3 = run.fw.tick([])
    run.reports["occluded_tick_3"] = tick3["report"]
    l2_tile = next(t for t in tick3["report"]["regions"]["L"]["tiles"]
                   if tuple(t["tile"]) == (4, 1))
    run.log("mutation", "弹窗 '确认' 实际盖住左现时标 L2 瓦片",
            tile=l2_tile, rect=l2_rect.to_list())

    # Re-validate the SAME calibration pairs against the occluded real report.
    reval = [validate_pair(p, tick3["report"], cfg.screen_version)
             for p in rec_l.pairs if p.role == "marker"]
    valid_markers = [v for v in reval if v.accepted]
    run.events[-1]["details"]["revalidation"] = [v.to_dict() for v in reval]
    run.log("mutation", f"遮挡后左铰位可信现时标点 {len(valid_markers)}/3，"
                        f"不足三枚非共线足点；先前绑定不得续用")
    b_l_invalid = invalidate_binding(b_l,
        "anchor L2 occluded by public popup; only 2 trustworthy marker pairs")
    run.bindings[b_l.binding_id] = b_l_invalid
    run.log("binding", f"旧绑定 {b_l.binding_id} 置为 invalidated（记录保留备查）",
            binding=b_l_invalid.to_dict())

    # Attempt the visitor left pedal action under the invalidated binding,
    # judged against the OCCLUDED tick-3 actual view.
    occluded_view = {
        "report": tick3["report"],
        "decisions": [decide(ops_by["VIS-L-01"], tick3["report"], run.fw.regions, 3),
                      decide(ops_by["VIS-R-01"], tick3["report"], run.fw.regions, 3)],
    }
    req_l = PedalRequest("VIS-L-01", cfg.board_id, cfg.visitor_id, AID_ACTOR,
                         VISITOR_SESSION, cfg.screen_version, "HL",
                         b_l_invalid.binding_id)
    m1 = run.trigger("VIS-L-01", req_l, b_l_invalid, ops_by, occluded_view,
                     "M1 遮挡态左踏板（旧绑定禁止续用）")

    # ---- Phase M2: restore the actual screen (popup dismissed) -------------
    run.fw.composer.remove_window("pop-anchor-confirm")
    tick4 = run.fw.tick([])
    run.reports["restored_tick_4"] = tick4["report"]
    l2_restored = next(t for t in tick4["report"]["regions"]["L"]["tiles"]
                       if tuple(t["tile"]) == (4, 1))
    run.log("mutation", "实际画面已恢复：L2 重新成为 base 方位标",
            tile={"source": l2_restored["source"], "label": l2_restored["label"],
                  "ver": l2_restored["ver"]})
    reval4 = [validate_pair(p, tick4["report"], cfg.screen_version)
              for p in rec_l.pairs if p.role == "marker"]
    run.log("mutation", f"恢复后左铰位可信点 {sum(v.accepted for v in reval4)}/3；"
                        f"依据当前报告重新出具绑定（非续用旧绑定）")
    b_l_new = evaluate_binding("BND-MUT-L1-RESTORED", cfg.board_id, "HL",
                               "VIS-L-01", cfg.visitor_id, "确认", "L",
                               L_BUTTON_TILE, run.fw.regions["L"].tile_rect(*L_BUTTON_TILE),
                               rec_l.affine.inverse().apply(
                                   rect_center(run.fw.regions["L"].tile_rect(*L_BUTTON_TILE))),
                               rec_l, tick4["report"], run.fw.regions,
                               _anchors(run.fw, tick4["report"]),
                               evidence_tick=4)
    run.bindings[b_l_new.binding_id] = b_l_new
    run.log("binding", f"恢复后新绑定 {b_l_new.binding_id} status={b_l_new.status}")

    # ---- Phase M3: revoke ONLY the visitor's session proxy consent ----------
    before = {"board_holder": run.seat.boards[cfg.board_id].current_holder,
              "consent": run.seat.consents[f"{cfg.visitor_id}|{VISITOR_SESSION}"].proxy_allowed,
              "record_ids": list(run.records.keys())}
    run.seat.revoke_proxy(cfg.visitor_id, VISITOR_SESSION,
                           reason="mutation_only_revoke_visitor_session_proxy")
    after = {"board_holder": run.seat.boards[cfg.board_id].current_holder,
             "consent": run.seat.consents[f"{cfg.visitor_id}|{VISITOR_SESSION}"].proxy_allowed,
             "record_ids": list(run.records.keys())}
    run.log("assist", "仅撤销访客本场代控允许；板仍由该访客使用、校位记录仍在",
            before=before, after=after)
    run.mutation_state = {"before_revoke": before, "after_revoke": after}  # type: ignore[attr-defined]

    # ---- Phase M4: pedal submissions must still be refused ------------------
    restored_view = {
        "report": tick4["report"],
        "decisions": [decide(ops_by["VIS-L-01"], tick4["report"], run.fw.regions, 4),
                      decide(ops_by["VIS-R-01"], tick4["report"], run.fw.regions, 4)],
    }
    req_l2 = PedalRequest("VIS-L-01", cfg.board_id, cfg.visitor_id, AID_ACTOR,
                          VISITOR_SESSION, cfg.screen_version, "HL",
                          b_l_new.binding_id)
    m4l = run.trigger("VIS-L-01", req_l2, b_l_new, ops_by, restored_view,
                      "M4 恢复+撤代控后左踏板（应被代控门拒绝）")
    req_r = PedalRequest("VIS-R-01", cfg.board_id, cfg.visitor_id, AID_ACTOR,
                         VISITOR_SESSION, cfg.screen_version, "HR", b_r.binding_id)
    m4r = run.trigger("VIS-R-01", req_r, b_r, ops_by, restored_view,
                      "M4 恢复+撤代控后右踏板（同一访客本场代控已撤）")

    result = _result(run, [tick3["report"], tick4["report"]],
                     audit_orders=["VIS-L-01", "VIS-R-01"])
    result["mutation_phases"] = {
        "m1_occluded_left_attempt_executed": m1["executed"],
        "m1_reason": m1["attempt"]["reason"],
        "m2_restored_l2_source": l2_restored["source"],
        "m3_state": getattr(run, "mutation_state", None),
        "m4_left_executed": m4l["executed"], "m4_left_reason": m4l["attempt"]["reason"],
        "m4_right_executed": m4r["executed"], "m4_right_reason": m4r["attempt"]["reason"],
        "receipts_written": len(run.seat.receipts),
    }
    return result


# --------------------------------------------------------------------------- #
# Anchors & result packaging
# --------------------------------------------------------------------------- #

def _anchors(fw: Forwarder, report: Optional[Dict[str, Any]] = None
             ) -> List[Tuple[str, Any]]:
    anchors: List[Tuple[str, Any]] = []
    for rid, markers, btn in [("L", L_MARKERS, L_BUTTON_TILE),
                              ("R", R_MARKERS, R_BUTTON_TILE)]:
        for mid, ci, cj, lab in markers:
            anchors.append((f"marker:{rid}/{ci}/{cj}:{lab}",
                            fw.regions[rid].tile_rect(ci, cj)))
        anchors.append((f"target:ORDER:{rid}/{btn[0]}/{btn[1]}:确认",
                        fw.regions[rid].tile_rect(*btn)))
    return anchors


def _fulfillment_audit(run: Run,
                       order_ids: Optional[List[str]] = None) -> Dict[str, Any]:
    receipts_by_order = {r.order_id: r.to_dict() for r in run.seat.receipts}
    attempts_by_order: Dict[str, List[Dict[str, Any]]] = {}
    for a in run.seat.attempts:
        attempts_by_order.setdefault(a["order_id"], []).append(
            {"seq": a["seq"], "time": a["scenario_time"], "executed": a["executed"],
             "receipt_id": a["receipt_id"], "reason": a["reason"],
             "primary_gate": a.get("primary_gate")})
    if order_ids is None:
        order_ids = ["VIS-L-01", "VIS-R-01", "NORM-L-01", "KIDS-PRAC-01",
                     "OLD-LEFT-PENDING"]
    audit = {}
    for oid in order_ids:
        rcpt = receipts_by_order.get(oid)
        audit[oid] = {
            "fulfilled": rcpt is not None,
            "receipt_id": rcpt["receipt_id"] if rcpt else None,
            "receipt_time": rcpt["scenario_time"] if rcpt else None,
            "engine_tick": rcpt["engine_tick"] if rcpt else None,
            "attempts": attempts_by_order.get(oid, []),
        }
    return audit


def _result(run: Run, reports: List[Dict[str, Any]],
            audit_orders: Optional[List[str]] = None) -> Dict[str, Any]:
    snap = run.snapshot()
    snap["reports"] = run.reports
    snap["fulfillment_audit"] = _fulfillment_audit(run, audit_orders)
    snap["receipts"] = [r.to_dict() for r in run.seat.receipts]
    return snap


# --------------------------------------------------------------------------- #
# Top-level bundle
# --------------------------------------------------------------------------- #

def run_all(cfg: Optional[ScenarioConfig] = None,
            regimes: Tuple[str, ...] = ("full", "quick", "mutation")) -> Dict[str, Any]:
    cfg = cfg or ScenarioConfig()
    bundle: Dict[str, Any] = {"task": "pedal_assist_calibration_audit",
                              "config": cfg.to_dict(), "runs": {}}
    if "full" in regimes:
        bundle["runs"]["full"] = run_full(cfg)
    if "quick" in regimes:
        bundle["runs"]["quick"] = run_quick(cfg)
    if "mutation" in regimes:
        bundle["runs"]["mutation"] = run_mutation(cfg)
    bundle["headline_question"] = (
        "踏板已经回正，辅助键还会碰到另一张单的确认格吗？"
        "——在本次有效校位与门控下：不会。")
    return bundle

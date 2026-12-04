"""
Regression tests for the pedal-assist calibration / assist-seat audit.

Run with:
    python3 tests/test_pedal_board.py
# or: python3 -m pytest tests/ -q
"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from privacy_forwarder.engine import (
    SOURCE_BASE,
    SOURCE_PRIVACY,
    SOURCE_WINDOW,
    Forwarder,
    Operation,
    Rect,
    default_regions,
    decide,
)

from pedal_board.geometry import (
    Affine,
    Footprint,
    fit_affine,
    non_collinear,
    rect_center,
)
from pedal_board.calibration import (
    CalibPair,
    CalibrationSlotLedger,
    build_record,
    evaluate_binding,
    invalidate_binding,
    validate_pair,
)
from pedal_board.assist import AssistSeat, PedalRequest, scenario_clock
from pedal_board import scenario as S
from pedal_board.report import write_artifacts


# --------------------------------------------------------------------------- #
# tiny harness
# --------------------------------------------------------------------------- #

def run_test(name, fn):
    try:
        fn()
        print(f"PASS {name}")
        return True
    except AssertionError as e:
        print(f"FAIL {name}: {e}")
        return False
    except Exception as e:  # noqa: BLE001
        print(f"ERROR {name}: {type(e).__name__}: {e}")
        return False


def assert_eq(a, b, msg=""):
    assert a == b, f"{msg}: {a!r} != {b!r}"


# --------------------------------------------------------------------------- #
# 1. geometry
# --------------------------------------------------------------------------- #

def test_affine_fit_roundtrip_and_collinear():
    src = [(0.0, 0.0), (100.0, 0.0), (0.0, 100.0)]
    dst = [(10.0, 20.0), (110.0, 25.0), (5.0, 120.0)]
    aff = fit_affine(src, dst)
    for s, t in zip(src, dst):
        got = aff.apply(s)
        assert abs(got[0] - t[0]) < 1e-9 and abs(got[1] - t[1]) < 1e-9
    inv = aff.inverse()
    assert inv.apply(aff.apply((37.0, 53.0))) == (37.0, 53.0) or \
        all(abs(a - b) < 1e-9 for a, b in zip(inv.apply(aff.apply((37.0, 53.0))),
                                              (37.0, 53.0)))
    assert not non_collinear([(0, 0), (1, 1), (2, 2)])
    try:
        fit_affine([(0, 0), (1, 1), (2, 2)], [(0, 0), (1, 1), (2, 2)])
        raise AssertionError("collinear fit must fail")
    except ValueError:
        pass


def test_footprint_graze_is_inclusive_and_containment():
    target = Rect(420, 140, 60, 60)          # L confirm tile
    inside = Footprint(450, 170, 12)
    assert inside.contained_in(target)
    assert not inside.grazes(Rect(360, 200, 60, 60))  # L2 marker, diagonal gap
    # edge contact counts as a graze (fail-closed)
    edge = Footprint(420 + 30, 170, 30)      # reaches x=480 exactly == tile edge
    assert edge.grazes(target)
    # far away
    far = Footprint(870, 350, 12)
    assert far.grazes(target) is False


# --------------------------------------------------------------------------- #
# 2. evidence admissibility against the REAL report
# --------------------------------------------------------------------------- #

def _world_with_report(popup=False, privacy=False):
    fw = S.build_world(S.DEFAULT_VERSION)
    report, _ = S.deliver_calibration_tick(fw)
    if popup:
        rect = fw.regions["L"].tile_rect(4, 1)
        fw.composer.set_window("pop", rect, "#fff3cd", "确认")
        fw.tick([])
        report = fw.endpoint.report(fw.tick_no)
    if privacy:
        rect = fw.regions["L"].tile_rect(4, 1)
        fw.composer.set_privacy("dm", rect)
        fw.tick([])
        report = fw.endpoint.report(fw.tick_no)
    return fw, report


def _marker_pair(pair_id="T1", version=S.DEFAULT_VERSION, label="方位L2",
                tile=(4, 1), role="marker", pid=None):
    return CalibPair(pair_id, "HL", role, (680.0, 180.0), (390.0, 230.0),
                     "L", tile, label, version)


def test_valid_current_base_marker_accepted():
    _, rep = _world_with_report()
    v = validate_pair(_marker_pair(), rep, S.DEFAULT_VERSION)
    assert v.accepted, v.reason


def test_undelivered_corner_rejected():
    _, rep = _world_with_report()
    p = CalibPair("C", "HL", "corner", (1, 1), (150, 350), "L", (0, 3),
                   "方位L角", S.DEFAULT_VERSION)
    v = validate_pair(p, rep, S.DEFAULT_VERSION)
    assert not v.accepted and v.reason == "corner_not_delivered"


def test_old_version_marker_cannot_prove_new_order():
    _, rep = _world_with_report()
    # pair claims the old version
    v1 = validate_pair(_marker_pair(version=S.OLD_VERSION), rep, S.DEFAULT_VERSION)
    assert not v1.accepted and v1.reason == "stale_version_pair"
    # even a current-version pair whose tile still reports an old ver is rejected
    p = _marker_pair()
    rep2 = {"tiles": {"L/4/1": {"status": "fresh", "source": SOURCE_BASE,
                                "label": "方位L2", "ver": S.OLD_VERSION}}}
    v2 = validate_pair(p, rep2, S.DEFAULT_VERSION)
    assert not v2.accepted and v2.reason == "stale_version_marker"


def test_popup_same_text_label_is_not_base_proof():
    fw, rep = _world_with_report(popup=True)
    p = _marker_pair(label="确认")  # the popup literally says 确认
    v = validate_pair(p, rep, S.DEFAULT_VERSION)
    assert not v.accepted
    assert v.reason == "popup_overlay_not_base_target"
    obs = v.observed
    assert obs["source"] == SOURCE_WINDOW and obs["label"] == "确认"


def test_privacy_mask_tile_rejected():
    _, rep = _world_with_report(privacy=True)
    v = validate_pair(_marker_pair(), rep, S.DEFAULT_VERSION)
    assert not v.accepted and v.reason == "redacted_mask_block"


def test_label_mismatch_rejected():
    _, rep = _world_with_report()
    v = validate_pair(_marker_pair(label="错误标签"), rep, S.DEFAULT_VERSION)
    assert not v.accepted and v.reason == "label_mismatch"


# --------------------------------------------------------------------------- #
# 3. records & bindings
# --------------------------------------------------------------------------- #

def test_record_requires_three_noncollinear_markers():
    fw, rep = _world_with_report()
    pairs, aff, _, _ = S.build_hinge_pairs(
        "T", "HL", fw, "L", S.L_MARKERS, S.PB2133_HL_PEDAL,
        S.L_BUTTON_TILE, S.DEFAULT_VERSION)
    rec = build_record("REC", S.DEFAULT_BOARD, "HL", "full", "BENCH",
                       "SLOT", S.DEFAULT_VERSION, "t", 1, pairs, rep)
    assert rec.status == "valid" and rec.valid_marker_pairs == 3
    assert rec.residual_max_px < 1e-6
    # drop one marker (popup occlusion) -> only 2 trustworthy -> insufficient
    remaining = [p for p in rec.pairs if p.pair_id in ("T-M1", "T-M3")]
    rec2 = build_record("REC2", S.DEFAULT_BOARD, "HL", "full", "BENCH",
                        "SLOT", S.DEFAULT_VERSION, "t", 2, remaining, rep)
    assert rec2.status == "insufficient_points" and rec2.affine is None


def test_binding_bound_unique_and_graze_rules():
    fw, rep = _world_with_report()
    pairs, _, _, _ = S.build_hinge_pairs(
        "B", "HL", fw, "L", S.L_MARKERS, S.PB2133_HL_PEDAL,
        S.L_BUTTON_TILE, S.DEFAULT_VERSION)
    rec = build_record("REC", S.DEFAULT_BOARD, "HL", "full", "BENCH", None,
                       S.DEFAULT_VERSION, "t", 1, pairs, rep)
    anchors = S._anchors(fw, rep)
    tile = S.L_BUTTON_TILE
    rect = fw.regions["L"].tile_rect(*tile)
    landing = rec.affine.inverse().apply(rect_center(rect))
    b = evaluate_binding("BND", S.DEFAULT_BOARD, "HL", "O1", "V1", "确认",
                         "L", tile, rect, landing, rec, rep, fw.regions, anchors)
    assert b.status == "bound" and b.contained and not b.grazed
    # a landing whose footprint grazes another target -> ambiguous, no binding
    bad = evaluate_binding("BND2", S.DEFAULT_BOARD, "HL", "O2", "V1", "确认",
                           "L", tile, rect, (420.0, 170.0), rec, rep,
                           fw.regions, anchors)
    # mapped (420,170) with half 12 straddles the button's left edge and the
    # L2 marker/adjacent area -> must not be a clean unique binding
    assert bad.status in ("ambiguous_graze", "ambiguous_landing")
    # no record -> unproven
    none_b = evaluate_binding("BND3", S.DEFAULT_BOARD, "HL", "O3", "V1", "确认",
                              "L", tile, rect, landing, None, rep,
                              fw.regions, anchors)
    assert none_b.status == "unproven"
    # invalidation preserves the record but retires the binding
    inv = invalidate_binding(b, "occluded")
    assert inv.status == "invalidated" and "occluded" in inv.reasons[-1]


def test_slot_ledger_single_full_slot():
    led = CalibrationSlotLedger()
    ok1, _, b1 = led.book_full("BOARD-A", "GROUP-A", "08:54")
    assert ok1 and b1.outcome == "booked"
    ok2, reason, b2 = led.book_full("BOARD-B", "GROUP-B", "08:55")
    assert not ok2 and b2.outcome == "rejected_slot_consumed"
    assert "already_consumed" in reason
    assert led.full_holder().board_id == "BOARD-A"
    # the quick bench is a different facility and does not consume the slot
    assert led.QUICK_BENCH_ID == "BENCH-QK-HALF"


# --------------------------------------------------------------------------- #
# 4. assist seat gates & receipts
# --------------------------------------------------------------------------- #

def _seat():
    return AssistSeat(scenario_clock("2026-12-04T09:05:00+08:00"))


def _req(order="O1", board="PB-1", principal="V1", actor="AID",
         session="SES1", binding="BND1"):
    return PedalRequest(order, board, principal, actor, session,
                        S.DEFAULT_VERSION, "HL", binding)


def _bound_binding():
    return type("B", (), {"status": "bound", "reasons": [],
                          "pedal_landing": (1.0, 2.0), "mapped_xy": (450.0, 170.0),
                          "rid": "L", "tile": [5, 0], "binding_id": "BND1"})()


def test_happy_path_receipt_and_one_shot_once():
    seat = _seat()
    seat.grant_proxy("V1", "SES1")
    seat.assign_board("PB-1", "V1")
    seat.register_order("O1")
    decision = {"authorized": True, "outcome": "authorized"}
    click = {"accepted": True, "source": SOURCE_BASE, "label": "确认"}
    out = seat.execute(_req(), _bound_binding(), decision, click, 2,
                        [1.0, 2.0], [450.0, 170.0], "L", [5, 0])
    assert out["executed"] and out["receipt"]["receipt_id"].startswith("RCP-")
    assert seat.one_shots["O1"].used
    # second trigger of the same order -> one-shot refusal, no new receipt
    out2 = seat.execute(_req(), _bound_binding(), decision, click, 2,
                         [1.0, 2.0], [450.0, 170.0], "L", [5, 0])
    assert not out2["executed"]
    assert "one_shot_permission_unused" in out2["attempt"]["reason"]
    assert len(seat.receipts) == 1


def test_proxy_consent_required_and_revocation_blocks():
    seat = _seat()
    seat.assign_board("PB-1", "V1")
    seat.register_order("O1")
    b = _bound_binding()
    decision = {"authorized": True, "outcome": "authorized"}
    click = {"accepted": True}
    # no consent for actor AID acting for V1
    out = seat.execute(_req(), b, decision, click, 2, [], [], "L", [5, 0])
    assert not out["executed"] and "proxy_control_allowed" in out["attempt"]["reason"]
    # grant then revoke for this session only
    seat.grant_proxy("V1", "SES1")
    seat.revoke_proxy("V1", "SES1")
    out2 = seat.execute(_req(), b, decision, click, 2, [], [], "L", [5, 0])
    assert not out2["executed"] and "proxy_control_allowed" in out2["attempt"]["reason"]
    # self-operation needs no proxy grant
    out3 = seat.execute(_req(actor="V1"), b, decision, click, 2, [], [], "L", [5, 0])
    assert out3["executed"]


def test_board_handover_blocks_old_owner_even_with_binding():
    seat = _seat()
    seat.grant_proxy("V1", "SES1")
    seat.assign_board("PB-1", "V1")
    seat.register_order("OLD")
    seat.handover_board("PB-1", "V1", "V2")
    out = seat.execute(_req(order="OLD"), _bound_binding(),
                       {"authorized": True}, {"accepted": True}, 2,
                       [], [], "L", [5, 0])
    assert not out["executed"]
    assert "board_currently_used_by_principal" in out["attempt"]["reason"]
    # the failed attempt must not consume the one-shot; after re-assignment the
    # same order can be fulfilled
    seat.handover_board("PB-1", "V2", "V1")
    out2 = seat.execute(_req(order="OLD"), _bound_binding(),
                        {"authorized": True}, {"accepted": True}, 2,
                        [], [], "L", [5, 0])
    assert out2["executed"]


def test_view_or_click_failure_blocks_receipt():
    seat = _seat()
    seat.grant_proxy("V1", "SES1")
    seat.assign_board("PB-1", "V1")
    seat.register_order("O1")
    out = seat.execute(_req(), _bound_binding(),
                       {"authorized": False, "outcome": "wait"},
                       {"accepted": False, "reason": "redacted"}, 2,
                       [], [], "L", [5, 0])
    assert not out["executed"] and "actual_terminal_view_and_click" in out["attempt"]["reason"]
    assert seat.receipts == []


# --------------------------------------------------------------------------- #
# 5. engine extension: symmetric right-only kind
# --------------------------------------------------------------------------- #

def test_right_kind_ignores_left_and_checks_R_confirm():
    fw = Forwarder(default_regions(), policy="partitioned")
    fw.composer.set_base("L", "乙单", "#fdecef",
                         tile_labels={"5,0": "确认"})
    fw.composer.set_base("R", "乙单", "#fdecef",
                         tile_labels={"5,3": "确认"})
    # cover L's affordance with privacy; a right-only op must still be provable
    ldest = fw.regions["L"].tile_rect(*fw.regions["L"].dest_tile())
    fw.composer.set_privacy("dm-l", ldest)
    r = fw.tick([Operation("r", "right", "乙单")])
    d = next(x for x in r["decisions"] if x["oid"] == "r")
    assert d["authorized"] is True, d
    # a public popup over R's confirm blocks the right-only op
    fw2 = Forwarder(default_regions(), policy="partitioned")
    fw2.composer.set_base("L", "乙单", "#fdecef")
    fw2.composer.set_base("R", "乙单", "#fdecef",
                          tile_labels={"5,3": "确认"})
    rdest = fw2.regions["R"].tile_rect(*fw2.regions["R"].dest_tile())
    fw2.composer.set_window("renew", rdest, "#fff3cd", "续费")
    r2 = fw2.tick([Operation("r2", "right", "乙单")])
    d2 = next(x for x in r2["decisions"] if x["oid"] == "r2")
    assert d2["authorized"] is False and d2["reason"] == "right_confirm_hidden"


# --------------------------------------------------------------------------- #
# 6. end-to-end scenario outcomes
# --------------------------------------------------------------------------- #

def test_full_regime_fulfills_visitors_and_normal_left_kids_reschedule():
    cfg = S.ScenarioConfig(outdir=tempfile.mkdtemp())
    run = S.run_full(cfg)
    audit = run["fulfillment_audit"]
    assert audit["VIS-L-01"]["fulfilled"] is True
    assert audit["VIS-R-01"]["fulfilled"] is True
    assert audit["NORM-L-01"]["fulfilled"] is True
    assert audit["KIDS-PRAC-01"]["fulfilled"] is False
    assert "只能改期" in json_dumps(run["events"])
    # the slot ledger shows the unique full slot consumed by the visitor board
    assert run["ledger"]["full_slot_holder"]["board_id"] == cfg.board_id
    # the handover attempt is refused at the board gate despite a live binding
    old = audit["OLD-LEFT-PENDING"]
    assert old["fulfilled"] is False
    reasons = " ".join(x["reason"] or "" for x in old["attempts"])
    assert "board_currently_used_by_principal" in reasons
    # duplicate visitor-left trigger hit the one-shot gate
    dup = [a for a in run["seat"]["attempts"]
           if a["order_id"] == "VIS-L-01"]
    assert len(dup) == 2
    assert any(not a["executed"] and "one_shot_permission_unused" in (a["reason"] or "")
               for a in dup)
    # exactly three receipts, all carrying order numbers and ticks
    assert {r["order_id"] for r in run["receipts"]} == \
        {"VIS-L-01", "VIS-R-01", "NORM-L-01"}
    for r in run["receipts"]:
        assert r["receipt_id"] and r["engine_tick"] == 2 and r["click"]["accepted"]
        assert r["click"]["label"] == "确认"


def test_quick_regime_left_only_and_kids_get_slot():
    cfg = S.ScenarioConfig(outdir=tempfile.mkdtemp())
    run = S.run_quick(cfg)
    audit = run["fulfillment_audit"]
    assert audit["VIS-L-01"]["fulfilled"] is True
    assert audit["NORM-L-01"]["fulfilled"] is True
    assert audit["KIDS-PRAC-01"]["fulfilled"] is True
    assert audit["VIS-R-01"]["fulfilled"] is False
    rvisr = audit["VIS-R-01"]["attempts"][-1]
    assert "calibration_binding_unique_current" in (rvisr["reason"] or "")
    kids_rcpt = next(r for r in run["receipts"] if r["order_id"] == "KIDS-PRAC-01")
    assert kids_rcpt["board_id"] == S.KIDS_BOARD
    # the full slot holder is the children's board
    assert run["ledger"]["full_slot_holder"]["board_id"] == S.KIDS_BOARD
    # the failed right record says insufficient points
    rr = run["records"]["CAL-PB-2133-HR-QUICK-FAILED"]
    assert rr["status"] == "insufficient_points"


def test_mutation_invalidates_binding_then_revokes_only_visitor():
    cfg = S.ScenarioConfig(outdir=tempfile.mkdtemp())
    run = S.run_mutation(cfg)
    mp = run["mutation_phases"]
    assert mp["receipts_written"] == 0
    assert mp["m1_occluded_left_attempt_executed"] is False
    assert "calibration_binding_unique_current" in mp["m1_reason"]
    assert mp["m2_restored_l2_source"] == SOURCE_BASE
    assert mp["m4_left_executed"] is False
    assert "proxy_control_allowed" in mp["m4_left_reason"]
    assert mp["m4_right_executed"] is False
    assert "proxy_control_allowed" in mp["m4_right_reason"]
    st = mp["m3_state"]
    assert st["before_revoke"]["consent"] is True
    assert st["after_revoke"]["consent"] is False
    # board still held by the visitor and records still present
    assert st["after_revoke"]["board_holder"] == cfg.visitor_id
    assert len(st["after_revoke"]["record_ids"]) == 2
    # old binding retired; restored replacement is bound
    assert run["bindings"]["BND-MUT-L0"]["status"] == "invalidated"
    assert run["bindings"]["BND-MUT-L1-RESTORED"]["status"] == "bound"
    # the popup tile was a window with the same text but never became proof
    events_text = json_dumps(run)
    assert "popup_overlay_not_base_target" in events_text


def test_headline_probe_never_crosses_other_confirm_under_current_calib():
    cfg = S.ScenarioConfig(outdir=tempfile.mkdtemp())
    run = S.run_full(cfg)
    probe = run["probes"]["center_assist"]
    assert probe["cross_hits"] == []
    for h, info in probe["halves"].items():
        assert info["would_touch_other_confirm"] is False
        assert info["grazed_obstacles"] == []
    # the stale legacy rotation counterfactual DOES cross the R confirm,
    # proving why old records must not be reused
    assert probe["legacy_rotation_counterfactual"]["legacy_footprint_grazes_R_confirm"] is True


def test_configurable_board_visitor_version_rerun_and_artifacts():
    tmp = tempfile.mkdtemp()
    cfg = S.ScenarioConfig(board_id="PB-9999", visitor_id="V-REN",
                           screen_version="v20261210", outdir=tmp)
    bundle = S.run_all(cfg, regimes=("full",))
    run = bundle["runs"]["full"]
    assert run["config"]["board_id"] == "PB-9999"
    assert all(r["screen_version"] == "v20261210"
               for r in run["records"].values())
    rcpt = run["receipts"][0]
    assert rcpt["board_id"] == "PB-9999" and rcpt["principal_id"] == "V-REN"
    paths = write_artifacts(bundle, tmp)
    assert os.path.exists(paths["terminal_report"])
    assert os.path.exists(paths["bundle"])
    assert os.path.exists(paths["receipts"])
    assert os.path.exists(paths["markdown"])
    tr = json_load(paths["terminal_report"])
    assert "calibration_records" in tr and "bindings" in tr
    md = open(paths["markdown"], encoding="utf-8").read()
    assert "不会碰到另一张单的确认格" in md
    with open(paths["receipts"], encoding="utf-8") as f:
        lines = [ln for ln in f.read().splitlines() if ln.strip()]
    assert len(lines) == 3
    for ln in lines:
        json_loads(ln)


# --------------------------------------------------------------------------- #
# helpers / runner
# --------------------------------------------------------------------------- #

def json_dumps(obj):
    import json
    return json.dumps(obj, ensure_ascii=False, default=str)


def json_load(path):
    import json
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def json_loads(s):
    import json
    return json.loads(s)


ALL = [
    ("affine_fit_roundtrip_and_collinear", test_affine_fit_roundtrip_and_collinear),
    ("footprint_graze_is_inclusive_and_containment", test_footprint_graze_is_inclusive_and_containment),
    ("valid_current_base_marker_accepted", test_valid_current_base_marker_accepted),
    ("undelivered_corner_rejected", test_undelivered_corner_rejected),
    ("old_version_marker_cannot_prove_new_order", test_old_version_marker_cannot_prove_new_order),
    ("popup_same_text_label_is_not_base_proof", test_popup_same_text_label_is_not_base_proof),
    ("privacy_mask_tile_rejected", test_privacy_mask_tile_rejected),
    ("label_mismatch_rejected", test_label_mismatch_rejected),
    ("record_requires_three_noncollinear_markers", test_record_requires_three_noncollinear_markers),
    ("binding_bound_unique_and_graze_rules", test_binding_bound_unique_and_graze_rules),
    ("slot_ledger_single_full_slot", test_slot_ledger_single_full_slot),
    ("happy_path_receipt_and_one_shot_once", test_happy_path_receipt_and_one_shot_once),
    ("proxy_consent_required_and_revocation_blocks", test_proxy_consent_required_and_revocation_blocks),
    ("board_handover_blocks_old_owner_even_with_binding", test_board_handover_blocks_old_owner_even_with_binding),
    ("view_or_click_failure_blocks_receipt", test_view_or_click_failure_blocks_receipt),
    ("right_kind_ignores_left_and_checks_R_confirm", test_right_kind_ignores_left_and_checks_R_confirm),
    ("full_regime_fulfills_visitors_and_normal_left_kids_reschedule", test_full_regime_fulfills_visitors_and_normal_left_kids_reschedule),
    ("quick_regime_left_only_and_kids_get_slot", test_quick_regime_left_only_and_kids_get_slot),
    ("mutation_invalidates_binding_then_revokes_only_visitor", test_mutation_invalidates_binding_then_revokes_only_visitor),
    ("headline_probe_never_crosses_other_confirm_under_current_calib", test_headline_probe_never_crosses_other_confirm_under_current_calib),
    ("configurable_board_visitor_version_rerun_and_artifacts", test_configurable_board_visitor_version_rerun_and_artifacts),
]


def main() -> int:
    fails = 0
    for name, fn in ALL:
        if not run_test(name, fn):
            fails += 1
    print()
    print(f"{len(ALL) - fails}/{len(ALL)} pedal tests passed")
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

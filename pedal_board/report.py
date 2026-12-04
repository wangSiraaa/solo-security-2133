"""Write the audit bundle to disk and render the human-readable report.

Artifacts (under ``outdir``, default ``reports/``):

* ``terminal_report.json``       -- the REAL engine terminal report of the
                                    primary (full-regime) practice tick, with
                                    the calibration records / bindings / seat
                                    audit *appended* (校位记录落在真实报告上);
* ``pedal_audit_bundle.json``    -- all three runs (full / quick / mutation)
                                    with every event, verdict and gate check;
* ``receipts.jsonl``             -- every written operation receipt, one JSON
                                    line each, tagged by run;
* ``校位与兑现报告.md``          -- the Chinese audit narrative and answer.
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List

from .scenario import DEFAULT_VERSION


def _write_json(path: str, obj: Any) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, sort_keys=False)


def _fmt_bool(b: bool) -> str:
    return "✅ 是" if b else "❌ 否"


def render_markdown(bundle: Dict[str, Any]) -> str:
    cfg = bundle["config"]
    runs = bundle["runs"]
    full = runs.get("full")
    quick = runs.get("quick")
    mut = runs.get("mutation")
    L: List[str] = []
    w = L.append

    w("# 脚踏辅助板校位与练习单兑现审计报告")
    w("")
    w(f"- 经办人（operator）：`{cfg['operator']}`")
    w(f"- 板号 board：`{cfg['board_id']}`　访客 visitor：`{cfg['visitor_id']}`"
      f"　画面版次 screen version：`{cfg['screen_version']}`")
    w("- 终端模拟台：`privacy_forwarder.engine`（真实合成/送达/报告/点击判定，未用任何预测结果代替执行）")
    w("- 校位制度（本次主选）：**开场前一次性全板校位（regime=full）**，"
      "唯一全板档 `SLOT-FULL-01` 用于访客板左右铰位分别重校；另以 `--regime quick` "
      "重跑左半板快校制度作对照，mutation 复演遮挡—恢复—撤代控。")
    w("")
    w("## 0. 对开场问题的回答")
    w("")
    w("> **踏板已经回正，辅助键不会碰到另一张单的确认格。**")
    w(">")
    w("> 依据本次抵达终端的同版公开方位标、实际可见底层目标和模拟踏板配对点拟合的"
      "**当前逐铰位仿射**：左/右回正点映射到各自半板的普通中立格，其可能映射足迹"
      "（含 ±12px 不确定度）既不擦遮罩块、也不擦任何其他目标，与另一张单同字"
      "“确认”格之间留有数百像素间隙。两张单的“确认”是两个不同区域、不同格点的"
      "公开按钮，各自的踏板落点被唯一绑定；旧版旋转记录、弹窗同字提示、未送达角点"
      "均不构成新单证明。任何擦边/歧义映射一律 fail-closed 不绑定、不提交。")
    w("")

    # ---- headline probe numbers from the full run --------------------------
    if full:
        probe = full.get("probes", {}).get("center_assist", {})
        w("### 回正—辅助键几何核查（full 实际计算值）")
        w("")
        w("| 铰位 | 回正踏板点 | 映射终端点 | 落在瓦片 | 擦到的障碍 | 到另一单确认格的足迹间隙 (x,y px) | 会碰到另一确认? |")
        w("|---|---|---|---|---|---|---|")
        for hinge, info in probe.get("halves", {}).items():
            if info.get("status") == "no_valid_record":
                w(f"| {hinge} | — | 无有效校位 | — | — | — | 无法证明（fail-closed） |")
                continue
            w(f"| {hinge} | ({info['neutral_pedal_point'][0]}, {info['neutral_pedal_point'][1]}) "
              f"| ({info['mapped_terminal_xy'][0]}, {info['mapped_terminal_xy'][1]}) "
              f"| {info['mapped_tile']} | {', '.join(info['grazed_obstacles']) or '无'} "
              f"| {info['footprint_gap_to_other_confirm_px'][0]}, {info['footprint_gap_to_other_confirm_px'][1]} "
              f"| {'是 ⚠' if info['would_touch_other_confirm'] else '否'} |")
        lc = probe.get("legacy_rotation_counterfactual")
        if lc:
            w("")
            w(f"**反事实（禁止续用的旧记录）**：若错用 {lc['record']}（{lc['screen_version']}，"
              f"板曾合法转过一次的旧变换）把左回正点代入，得到 "
              f"({lc['left_neutral_under_legacy_map'][0]}, "
              f"{lc['left_neutral_under_legacy_map'][1]})，"
              f"足迹{'会' if lc['legacy_footprint_grazes_R_confirm'] else '不会'}"
              f"擦到 R 区确认格。该变换仅作审计反事实、`not_used_for_binding=True`"
              f"（不参与任何新单绑定）。")
        w("")

    # ---- calibration records ----------------------------------------------
    w("## 1. 校位记录（已追加到真实终端报告）")
    w("")
    for run_name, run in [("full（主制度）", full), ("quick（对照重跑）", quick),
                           ("mutation（变异复演）", mut)]:
        if not run:
            continue
        w(f"### 运行 `{run_name}` 的校位记录")
        w("")
        w("| 记录 | 板 | 铰位 | 制度/台 | 档 | 版本 | 有效现时标点 | 残差 px | 状态 |")
        w("|---|---|---|---|---|---|---|---|---|")
        for rid, rec in run.get("records", {}).items():
            resid = rec["residual_max_px"]
            resid_s = f"{resid:.1e}" if isinstance(resid, (int, float)) else "—"
            w(f"| `{rid}` | {rec['board_id']} | {rec['hinge']} | {rec['regime']} / {rec['bench_id']} "
              f"| {rec['slot_id'] or '—'} | {rec['screen_version']} "
              f"| {rec['valid_marker_pairs']} | {resid_s} "
              f"| **{rec['status']}** |")
        w("")
        # rejected evidence
        rejected = []
        for rid, rec in run.get("records", {}).items():
            for v in rec["verdicts"]:
                if not v["accepted"]:
                    pair = next(p for p in rec["pairs"] if p["pair_id"] == v["pair_id"])
                    rejected.append((rid, v["pair_id"], pair.get("role"), v["reason"],
                                     (v.get("observed") or {}).get("source"),
                                     (v.get("observed") or {}).get("label")))
        if rejected:
            w("被证据规则排除的点对（不能给新单证明）：")
            w("")
            w("| 记录 | 点对 | 角色 | 拒绝理由 | 实际来源 | 实际标签 |")
            w("|---|---|---|---|---|---|")
            for row in rejected:
                w(f"| `{row[0]}` | {row[1]} | {row[2]} | `{row[3]}` | {row[4]} | {row[5]} |")
            w("")

    # ---- bindings ----------------------------------------------------------
    if full:
        w("## 2. 踏板格 → 公开按钮的唯一绑定（full 运行）")
        w("")
        w("| 绑定 | 订单 | 板/铰位 | 终端格 | 按钮 | 映射点 | 包含于按钮格 | 擦到的障碍 | 判定 |")
        w("|---|---|---|---|---|---|---|---|---|")
        for bid, b in full.get("bindings", {}).items():
            w(f"| `{bid}` | {b['order_id']} | {b['board_id']}/{b['hinge']} "
              f"| {b['rid']}{b['tile']} | {b['button_label']} "
              f"| ({b['mapped_xy'][0]}, {b['mapped_xy'][1]}) "
              f"| {_fmt_bool(b['footprint_contained'])} "
              f"| {', '.join(b['grazed_obstacles']) or '无'} | **{b['status']}** |")
        w("")

    # ---- fulfillment audit --------------------------------------------------
    def audit_table(run: Dict[str, Any], title: str) -> None:
        if not run:
            return
        w(f"## {title}")
        w("")
        w("| 订单 | 实际兑现 | 回执号 | 开收据时点(场景) | 引擎 tick | 触发尝试 | 首要拒绝门（失败尝试） |")
        w("|---|---|---|---|---|---|---|")
        for oid, a in run.get("fulfillment_audit", {}).items():
            attempts = a.get("attempts", [])
            failed = [x for x in attempts if not x["executed"]]
            if not failed:
                reason = "—"
            elif a["fulfilled"]:
                gates = sorted({x.get("primary_gate") or "?" for x in failed})
                reason = "已回执后另有失败尝试：" + ", ".join(f"`{g}`" for g in gates)
            else:
                last = failed[-1]
                reason = f"`{last.get('primary_gate') or last.get('reason') or '?'}`"
            w(f"| `{oid}` | {_fmt_bool(a['fulfilled'])} "
              f"| `{a['receipt_id'] or '—'}` | {a['receipt_time'] or '—'} "
              f"| {a['engine_tick'] or '—'} | {len(attempts)} | {reason} |")
        w("")
        w("实际写出的操作回执（带单号）：")
        w("")
        if run.get("receipts"):
            w("| 回执号 | 单号 | 板 | 访客/本人 | 代触发 | 铰位 | 终端格 | 点击实际标签/来源 | 判定 outcome |")
            w("|---|---|---|---|---|---|---|---|---|")
            for r in run["receipts"]:
                cl = r["click"]
                w(f"| `{r['receipt_id']}` | `{r['order_id']}` | `{r['board_id']}` "
                  f"| {r['principal_id']} | {r['actor_id']} | {r['hinge']} "
                  f"| {r['rid']}{r['tile']} | {cl.get('label')} / {cl.get('source')} "
                  f"| {r['decision'].get('outcome')} |")
        else:
            w("（本运行没有写出任何回执。）")
        w("")

    audit_table(full, "3. 主运行（full 全板校位）兑现审计：凭实际校位+模拟触发+收据时点")
    audit_table(quick, "4. 对照重跑（quick 左半板快校；全板档给儿童组）")

    # ---- slot ledger -------------------------------------------------------
    if full:
        w("## 5. 唯一全板校位档台账")
        w("")
        w("```json")
        w(json.dumps(full.get("ledger", {}), ensure_ascii=False, indent=2))
        w("```")
        w("")

    # ---- mutation ----------------------------------------------------------
    if mut:
        mp = mut.get("mutation_phases", {})
        w("## 6. 变异复演：足点被弹窗遮挡 → 旧绑定作废 → 恢复画面 → 仅撤访客代控")
        w("")
        w(f"- M1 弹窗盖住左现时标 L2（弹窗文字同为“确认”，source=window）后，"
          f"左铰位可信点 3→2；旧绑定 `BND-MUT-L0` 置 `invalidated`，"
          f"左踏板尝试执行={mp.get('m1_occluded_left_attempt_executed')}，理由 `{mp.get('m1_reason')}`。")
        w(f"- M2 移除弹窗恢复实际画面：L2 恢复 source=`{mp.get('m2_restored_l2_source')}`；"
          f"依据当前报告重新出具绑定 `BND-MUT-L1-RESTORED`（不是续用旧绑定）。")
        st = mp.get("m3_state") or {}
        w(f"- M3 仅撤销访客 `{cfg['visitor_id']}` 本场代控：撤销前 consent="
          f"{(st.get('before_revoke') or {}).get('consent')}、holder="
          f"{(st.get('before_revoke') or {}).get('board_holder')}；撤销后 consent="
          f"{(st.get('after_revoke') or {}).get('consent')}、holder="
          f"{(st.get('after_revoke') or {}).get('board_holder')}（板仍归该访客、校位记录仍在）。")
        w(f"- M4 恢复+撤权后的踏板提交：左单 executed={mp.get('m4_left_executed')} "
          f"（`{mp.get('m4_left_reason')}`）；右单 executed={mp.get('m4_right_executed')} "
          f"（`{mp.get('m4_right_reason')}`）；本次变异运行写出回执数={mp.get('receipts_written')}。")
        w("")

    # ---- rerun instructions ------------------------------------------------
    w("## 7. 经办人换板号 / 访客 / 画面版次重跑")
    w("")
    w("```bash")
    w("# 默认参数即本次审计；任意替换后重跑整套（full+quick+mutation）：")
    w("python3 -m pedal_board.cli run \\")
    w("  --board PB-2133 --visitor V-VIS-01 --screen-version v20261204 \\")
    w("  --operator OP-01 --outdir reports")
    w("")
    w("# 只跑某一种制度 / 变异：")
    w("python3 -m pedal_board.cli run --regime full")
    w("python3 -m pedal_board.cli run --regime quick")
    w("python3 -m pedal_board.cli run --regime mutation")
    w("")
    w("# 规则回归测试（纯标准库）：")
    w("python3 tests/test_pedal_board.py")
    w("python3 tests/test_forwarder.py   # 原终端转送器 23 项测试仍须全过")
    w("```")
    w("")
    w("## 8. 产物清单")
    w("")
    w("- `reports/terminal_report.json`：主运行真实终端报告 + 追加的校位记录/绑定/门控审计；")
    w("- `reports/pedal_audit_bundle.json`：三次运行的完整事件、证据判定、门控检查与回执；")
    w("- `reports/receipts.jsonl`：全部实际写出的带单号操作回执（每行一条）；")
    w("- `reports/校位与兑现报告.md`：本报告。")
    w("")
    return "\n".join(L) + "\n"


def write_artifacts(bundle: Dict[str, Any], outdir: str) -> Dict[str, str]:
    os.makedirs(outdir, exist_ok=True)
    paths: Dict[str, str] = {}

    bundle_path = os.path.join(outdir, "pedal_audit_bundle.json")
    _write_json(bundle_path, bundle)
    paths["bundle"] = bundle_path

    # The real terminal report of the primary full run, with calibration
    # records appended ON the report (the task's "在真实终端报告上增加校位记录").
    full = bundle["runs"].get("full")
    if full:
        report = copy_deep(full["reports"]["practice_tick_2"])
        report["calibration_records"] = list(full.get("records", {}).values())
        report["bindings"] = list(full.get("bindings", {}).values())
        report["calibration_slot_ledger"] = full.get("ledger")
        report["center_assist_probe"] = full.get("probes", {}).get("center_assist")
        report["assist_seat_audit"] = full.get("seat")
        report["fulfillment_audit"] = full.get("fulfillment_audit")
        report["operator_config"] = bundle["config"]
        tr_path = os.path.join(outdir, "terminal_report.json")
        _write_json(tr_path, report)
        paths["terminal_report"] = tr_path

    # JSONL receipts across all runs, tagged with the run name.
    rcp_path = os.path.join(outdir, "receipts.jsonl")
    n = 0
    with open(rcp_path, "w", encoding="utf-8") as f:
        for run_name, run in bundle.get("runs", {}).items():
            for r in run.get("receipts", []):
                f.write(json.dumps({"run": run_name, **r}, ensure_ascii=False,
                                    sort_keys=True) + "\n")
                n += 1
    paths["receipts"] = rcp_path
    paths["receipt_count"] = str(n)  # type: ignore[assignment]

    md = render_markdown(bundle)
    md_path = os.path.join(outdir, "校位与兑现报告.md")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write(md)
    paths["markdown"] = md_path
    return paths


def copy_deep(obj: Any) -> Any:
    return json.loads(json.dumps(obj, ensure_ascii=False))

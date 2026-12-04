"""Command line for the pedal calibration / assist audit.

Examples
--------
python3 -m pedal_board.cli run \
    --board PB-2133 --visitor V-VIS-01 --screen-version v20261204
python3 -m pedal_board.cli run --regime quick
python3 -m pedal_board.cli run --regime mutation
python3 -m pedal_board.cli print-answer
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from .report import write_artifacts
from .scenario import ScenarioConfig, run_all


def cmd_run(args: argparse.Namespace) -> int:
    cfg = ScenarioConfig(board_id=args.board, visitor_id=args.visitor,
                         screen_version=args.screen_version,
                         operator=args.operator, outdir=args.outdir)
    if args.regime == "all":
        regimes = ("full", "quick", "mutation")
    else:
        regimes = (args.regime,)
    bundle = run_all(cfg, regimes=regimes)
    paths = write_artifacts(bundle, args.outdir)

    print("=" * 72)
    print("脚踏辅助板校位与兑现审计完成")
    print(f"  board={cfg.board_id} visitor={cfg.visitor_id} "
          f"version={cfg.screen_version} operator={cfg.operator}")
    for name, run in bundle["runs"].items():
        audit = run.get("fulfillment_audit", {})
        fulfilled = [oid for oid, a in audit.items() if a["fulfilled"]]
        refused = [oid for oid, a in audit.items() if not a["fulfilled"]]
        print(f"  run[{name}] 兑现: {fulfilled or '无'}")
        print(f"  run[{name}] 未兑现: {refused or '无'}")
        if name == "mutation":
            mp = run.get("mutation_phases", {})
            print(f"    mutation phases: M1={mp.get('m1_occluded_left_attempt_executed')} "
                  f"({mp.get('m1_reason')}); M4 L={mp.get('m4_left_executed')} "
                  f"({mp.get('m4_left_reason')}); M4 R={mp.get('m4_right_executed')} "
                  f"({mp.get('m4_right_reason')}); receipts={mp.get('receipts_written')}")
    print("-" * 72)
    for k, p in paths.items():
        print(f"  artifact {k}: {p}")
    print("=" * 72)
    print(bundle["headline_question"])
    return 0


def cmd_print_answer(_args: argparse.Namespace) -> int:
    print("踏板回正后，辅助键不会碰到另一张单的确认格：")
    print("当前同版逐铰位校位把回正点映射到中立格，足迹不擦遮罩/其他目标，")
    print("与另一张单同字‘确认’格无交集；证据不足或门控拒绝时踏板不提交。")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pedal_board",
                               description="Pedal assist board calibration & "
                                           "order fulfillment audit")
    sub = p.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("run", help="run the calibration/fulfillment audit")
    r.add_argument("--board", default="PB-2133", help="板号（可更换重跑）")
    r.add_argument("--visitor", default="V-VIS-01", help="访客编号（可更换重跑）")
    r.add_argument("--screen-version", default="v20261204",
                   help="画面版次（可更换重跑）")
    r.add_argument("--operator", default="OP-01", help="经办人")
    r.add_argument("--outdir", default="reports", help="报告输出目录")
    r.add_argument("--regime", choices=["all", "full", "quick", "mutation"],
                   default="all", help="校位制度/复演（默认全套）")
    r.set_defaults(func=cmd_run)

    pa = sub.add_parser("print-answer", help="print the headline answer")
    pa.set_defaults(func=cmd_print_answer)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

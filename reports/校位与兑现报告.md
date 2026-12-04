# 脚踏辅助板校位与练习单兑现审计报告

- 经办人（operator）：`OP-01`
- 板号 board：`PB-2133`　访客 visitor：`V-VIS-01`　画面版次 screen version：`v20261204`
- 终端模拟台：`privacy_forwarder.engine`（真实合成/送达/报告/点击判定，未用任何预测结果代替执行）
- 校位制度（本次主选）：**开场前一次性全板校位（regime=full）**，唯一全板档 `SLOT-FULL-01` 用于访客板左右铰位分别重校；另以 `--regime quick` 重跑左半板快校制度作对照，mutation 复演遮挡—恢复—撤代控。

## 0. 对开场问题的回答

> **踏板已经回正，辅助键不会碰到另一张单的确认格。**
>
> 依据本次抵达终端的同版公开方位标、实际可见底层目标和模拟踏板配对点拟合的**当前逐铰位仿射**：左/右回正点映射到各自半板的普通中立格，其可能映射足迹（含 ±12px 不确定度）既不擦遮罩块、也不擦任何其他目标，与另一张单同字“确认”格之间留有数百像素间隙。两张单的“确认”是两个不同区域、不同格点的公开按钮，各自的踏板落点被唯一绑定；旧版旋转记录、弹窗同字提示、未送达角点均不构成新单证明。任何擦边/歧义映射一律 fail-closed 不绑定、不提交。

### 回正—辅助键几何核查（full 实际计算值）

| 铰位 | 回正踏板点 | 映射终端点 | 落在瓦片 | 擦到的障碍 | 到另一单确认格的足迹间隙 (x,y px) | 会碰到另一确认? |
|---|---|---|---|---|---|---|
| HL | (400.0, 180.0) | (270.0, 230.0) | [2, 1] | 无 | 558.0, 78.0 | 否 |
| HR | (420.0, 185.0) | (690.0, 230.0) | [2, 1] | 无 | 198.0, 18.0 | 否 |

**反事实（禁止续用的旧记录）**：若错用 ROT-LEGACY-2026091（v20260901，板曾合法转过一次的旧变换）把左回正点代入，得到 (870.0, 350.0)，足迹会擦到 R 区确认格。该变换仅作审计反事实、`not_used_for_binding=True`（不参与任何新单绑定）。

## 1. 校位记录（已追加到真实终端报告）

### 运行 `full（主制度）` 的校位记录

| 记录 | 板 | 铰位 | 制度/台 | 档 | 版本 | 有效现时标点 | 残差 px | 状态 |
|---|---|---|---|---|---|---|---|---|
| `CAL-PB-2133-HL-FULL` | PB-2133 | HL | full / BENCH-FULL | SLOT-FULL-01 | v20261204 | 3 | 5.7e-14 | **valid** |
| `CAL-PB-2133-HR-FULL` | PB-2133 | HR | full / BENCH-FULL | SLOT-FULL-01 | v20261204 | 3 | 1.1e-13 | **valid** |

被证据规则排除的点对（不能给新单证明）：

| 记录 | 点对 | 角色 | 拒绝理由 | 实际来源 | 实际标签 |
|---|---|---|---|---|---|
| `CAL-PB-2133-HL-FULL` | CAL-L-CORNER | corner | `corner_not_delivered` | None | None |
| `CAL-PB-2133-HL-FULL` | CAL-L-LEG1 | legacy | `stale_version_pair` | base | 方位L1 |
| `CAL-PB-2133-HL-FULL` | CAL-L-LEG2 | legacy | `stale_version_pair` | base | 方位L3 |
| `CAL-PB-2133-HR-FULL` | CAL-R-LEG1 | legacy | `stale_version_pair` | base | 方位R1 |
| `CAL-PB-2133-HR-FULL` | CAL-R-LEG2 | legacy | `stale_version_pair` | base | 方位R3 |

### 运行 `quick（对照重跑）` 的校位记录

| 记录 | 板 | 铰位 | 制度/台 | 档 | 版本 | 有效现时标点 | 残差 px | 状态 |
|---|---|---|---|---|---|---|---|---|
| `CAL-PB-KIDS-07-HL-FULL` | PB-KIDS-07 | HL | full / BENCH-FULL | SLOT-FULL-01 | v20261204 | 3 | 0.0e+00 | **valid** |
| `CAL-PB-2133-HL-QUICK` | PB-2133 | HL | quick / BENCH-QK-HALF | — | v20261204 | 3 | 5.7e-14 | **valid** |
| `CAL-PB-2133-HR-QUICK-FAILED` | PB-2133 | HR | quick / BENCH-QK-HALF | — | v20261204 | 1 | — | **insufficient_points** |

被证据规则排除的点对（不能给新单证明）：

| 记录 | 点对 | 角色 | 拒绝理由 | 实际来源 | 实际标签 |
|---|---|---|---|---|---|
| `CAL-PB-2133-HL-QUICK` | QK-L-CORNER | corner | `corner_not_delivered` | None | None |
| `CAL-PB-2133-HL-QUICK` | QK-L-LEG1 | legacy | `stale_version_pair` | base | 方位L1 |
| `CAL-PB-2133-HL-QUICK` | QK-L-LEG2 | legacy | `stale_version_pair` | base | 方位L3 |

### 运行 `mutation（变异复演）` 的校位记录

| 记录 | 板 | 铰位 | 制度/台 | 档 | 版本 | 有效现时标点 | 残差 px | 状态 |
|---|---|---|---|---|---|---|---|---|
| `CAL-PB-2133-HL-FULL` | PB-2133 | HL | full / BENCH-FULL | SLOT-FULL-01 | v20261204 | 3 | 5.7e-14 | **valid** |
| `CAL-PB-2133-HR-FULL` | PB-2133 | HR | full / BENCH-FULL | SLOT-FULL-01 | v20261204 | 3 | 1.1e-13 | **valid** |

被证据规则排除的点对（不能给新单证明）：

| 记录 | 点对 | 角色 | 拒绝理由 | 实际来源 | 实际标签 |
|---|---|---|---|---|---|
| `CAL-PB-2133-HL-FULL` | CAL-L-CORNER | corner | `corner_not_delivered` | None | None |
| `CAL-PB-2133-HL-FULL` | CAL-L-LEG1 | legacy | `stale_version_pair` | base | 方位L1 |
| `CAL-PB-2133-HL-FULL` | CAL-L-LEG2 | legacy | `stale_version_pair` | base | 方位L3 |
| `CAL-PB-2133-HR-FULL` | CAL-R-LEG1 | legacy | `stale_version_pair` | base | 方位R1 |
| `CAL-PB-2133-HR-FULL` | CAL-R-LEG2 | legacy | `stale_version_pair` | base | 方位R3 |

## 2. 踏板格 → 公开按钮的唯一绑定（full 运行）

| 绑定 | 订单 | 板/铰位 | 终端格 | 按钮 | 映射点 | 包含于按钮格 | 擦到的障碍 | 判定 |
|---|---|---|---|---|---|---|---|---|
| `BND-VIS-L` | VIS-L-01 | PB-2133/HL | L[5, 0] | 确认 | (450.0, 170.0) | ✅ 是 | 无 | **bound** |
| `BND-VIS-R` | VIS-R-01 | PB-2133/HR | R[5, 3] | 确认 | (870.0, 350.0) | ✅ 是 | 无 | **bound** |
| `BND-NORM-L` | NORM-L-01 | PB-2133/HL | L[5, 0] | 确认 | (450.0, 170.0) | ✅ 是 | 无 | **bound** |

## 3. 主运行（full 全板校位）兑现审计：凭实际校位+模拟触发+收据时点

| 订单 | 实际兑现 | 回执号 | 开收据时点(场景) | 引擎 tick | 触发尝试 | 首要拒绝门（失败尝试） |
|---|---|---|---|---|---|---|
| `VIS-L-01` | ✅ 是 | `RCP-0001-VIS-L-01` | 2026-12-04T09:00:45+08:00 | 2 | 2 | 已回执后另有失败尝试：`one_shot_permission_unused` |
| `VIS-R-01` | ✅ 是 | `RCP-0002-VIS-R-01` | 2026-12-04T09:01:30+08:00 | 2 | 1 | — |
| `NORM-L-01` | ✅ 是 | `RCP-0003-NORM-L-01` | 2026-12-04T09:02:15+08:00 | 2 | 1 | — |
| `KIDS-PRAC-01` | ❌ 否 | `—` | — | — | 1 | `calibration_binding_unique_current` |
| `OLD-LEFT-PENDING` | ❌ 否 | `—` | — | — | 1 | `board_currently_used_by_principal` |

实际写出的操作回执（带单号）：

| 回执号 | 单号 | 板 | 访客/本人 | 代触发 | 铰位 | 终端格 | 点击实际标签/来源 | 判定 outcome |
|---|---|---|---|---|---|---|---|---|
| `RCP-0001-VIS-L-01` | `VIS-L-01` | `PB-2133` | V-VIS-01 | AID-01 | HL | L[5, 0] | 确认 / base | authorized |
| `RCP-0002-VIS-R-01` | `VIS-R-01` | `PB-2133` | V-VIS-01 | AID-01 | HR | R[5, 3] | 确认 / base | authorized |
| `RCP-0003-NORM-L-01` | `NORM-L-01` | `PB-2133` | V-VIS-01 | AID-01 | HL | L[5, 0] | 确认 / base | authorized |

## 4. 对照重跑（quick 左半板快校；全板档给儿童组）

| 订单 | 实际兑现 | 回执号 | 开收据时点(场景) | 引擎 tick | 触发尝试 | 首要拒绝门（失败尝试） |
|---|---|---|---|---|---|---|
| `VIS-L-01` | ✅ 是 | `RCP-0001-VIS-L-01` | 2026-12-04T09:19:45+08:00 | 2 | 1 | — |
| `VIS-R-01` | ❌ 否 | `—` | — | — | 1 | `calibration_binding_unique_current` |
| `NORM-L-01` | ✅ 是 | `RCP-0002-NORM-L-01` | 2026-12-04T09:20:30+08:00 | 2 | 1 | — |
| `KIDS-PRAC-01` | ✅ 是 | `RCP-0003-KIDS-PRAC-01` | 2026-12-04T09:22:00+08:00 | 2 | 1 | — |

实际写出的操作回执（带单号）：

| 回执号 | 单号 | 板 | 访客/本人 | 代触发 | 铰位 | 终端格 | 点击实际标签/来源 | 判定 outcome |
|---|---|---|---|---|---|---|---|---|
| `RCP-0001-VIS-L-01` | `VIS-L-01` | `PB-2133` | V-VIS-01 | AID-01 | HL | L[5, 0] | 确认 / base | authorized |
| `RCP-0002-NORM-L-01` | `NORM-L-01` | `PB-2133` | V-VIS-01 | AID-01 | HL | L[5, 0] | 确认 / base | authorized |
| `RCP-0003-KIDS-PRAC-01` | `KIDS-PRAC-01` | `PB-KIDS-07` | KIDS-G1 | KIDS-SUP | HL | L[5, 0] | 确认 / base | authorized |

## 5. 唯一全板校位档台账

```json
{
  "full_slot_id": "SLOT-FULL-01",
  "full_bench_id": "BENCH-FULL",
  "quick_bench_id": "BENCH-QK-HALF",
  "full_slot_holder": {
    "slot_id": "SLOT-FULL-01",
    "bench_id": "BENCH-FULL",
    "board_id": "PB-2133",
    "group_id": "visitor-demo:V-VIS-01",
    "scenario_time": "2026-12-04T08:54:00+08:00",
    "regime": "full",
    "outcome": "booked"
  },
  "bookings": [
    {
      "slot_id": "SLOT-FULL-01",
      "bench_id": "BENCH-FULL",
      "board_id": "PB-2133",
      "group_id": "visitor-demo:V-VIS-01",
      "scenario_time": "2026-12-04T08:54:00+08:00",
      "regime": "full",
      "outcome": "booked"
    },
    {
      "slot_id": "SLOT-FULL-01",
      "bench_id": "BENCH-FULL",
      "board_id": "PB-KIDS-07",
      "group_id": "KIDS-G1",
      "scenario_time": "2026-12-04T08:59:00+08:00",
      "regime": "full",
      "outcome": "rejected_slot_consumed"
    }
  ]
}
```

## 6. 变异复演：足点被弹窗遮挡 → 旧绑定作废 → 恢复画面 → 仅撤访客代控

- M1 弹窗盖住左现时标 L2（弹窗文字同为“确认”，source=window）后，左铰位可信点 3→2；旧绑定 `BND-MUT-L0` 置 `invalidated`，左踏板尝试执行=False，理由 `refused:calibration_binding_unique_current`。
- M2 移除弹窗恢复实际画面：L2 恢复 source=`base`；依据当前报告重新出具绑定 `BND-MUT-L1-RESTORED`（不是续用旧绑定）。
- M3 仅撤销访客 `V-VIS-01` 本场代控：撤销前 consent=True、holder=V-VIS-01；撤销后 consent=False、holder=V-VIS-01（板仍归该访客、校位记录仍在）。
- M4 恢复+撤权后的踏板提交：左单 executed=False （`refused:proxy_control_allowed`）；右单 executed=False （`refused:proxy_control_allowed`）；本次变异运行写出回执数=0。

## 7. 经办人换板号 / 访客 / 画面版次重跑

```bash
# 默认参数即本次审计；任意替换后重跑整套（full+quick+mutation）：
python3 -m pedal_board.cli run \
  --board PB-2133 --visitor V-VIS-01 --screen-version v20261204 \
  --operator OP-01 --outdir reports

# 只跑某一种制度 / 变异：
python3 -m pedal_board.cli run --regime full
python3 -m pedal_board.cli run --regime quick
python3 -m pedal_board.cli run --regime mutation

# 规则回归测试（纯标准库）：
python3 tests/test_pedal_board.py
python3 tests/test_forwarder.py   # 原终端转送器 23 项测试仍须全过
```

## 8. 产物清单

- `reports/terminal_report.json`：主运行真实终端报告 + 追加的校位记录/绑定/门控审计；
- `reports/pedal_audit_bundle.json`：三次运行的完整事件、证据判定、门控检查与回执；
- `reports/receipts.jsonl`：全部实际写出的带单号操作回执（每行一条）；
- `reports/校位与兑现报告.md`：本报告。


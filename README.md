# 隐私屏幕转送器（本地）

给远程客服软件做的一套**本地**隐私屏幕转送器。用两个矩形区域、几块带前后层次的
色块和虚构短标签（`甲单` / `乙单` / `前台` / `确认` / `续费` 等）代替真实桌面。
无需图形桌面、无需网络。

---

## 一句话结论

> **客服只能就“客户此刻在接收端实际看见的那一帧”发操作单。**
> 发送端的意图、被扣下的帧、接收端残留的旧块、以及事后存档的历史截屏，
> **都无权**作为签收依据。

这一拍只刷新一次；刷新之后，终端才报告本拍**实际看见什么**，随后受理基于它的操作。
历史图只供事后追查，**从不**参与签收。

---

## 模型

* **两个区域**：`L`（左区，含“送到前台”入口）与 `R`（右区，含“确认”栏）。
  每个区域是固定网格的瓦片（tile），跨区操作要求两区对应**同一版交易**。
* **三层，按 z 序自后向前**：
  * `base` 桌面订单文档（带版本 `甲单`/`乙单`），每块瓦片都带 `ver`；
  * `window` 公开弹窗（如续费框），可上移 / 移位 / 临时盖住底图，像素可正常外发；
  * `privacy` 私密层（私信）。**优先级最高。**
* **失败即封闭（fail-closed）遮挡**：只要私密层**碰到**某块瓦片，该瓦片整块替换为
  不透明遮罩（仅哨兵色），**私信像素与被盖住的底图一律不外发**，也不提供任何可用于
  反推底图的残片 —— 既不能泄露，也不能靠猜补。
* **终端（Endpoint）**：两个固定显示区，只保留“最后实际见到的像素”。它**没有**载入
  历史帧、也没有把某块回退到旧截屏的接口；写入按 tick 单调，旧 tick 的写入被拒
  （已更新的区域不能调回历史）。

---

## 关键这一拍（crux）

左区“送到前台”已从**甲单**切到**乙单**；右区**旧确认栏**恰好被私信挡住一拍。
拍末有两笔到期请求：**甲单跨区**、**乙单左区**。两种交接办法给出不同但都正确的结论：

| 交接办法 | 发什么 | 终端实际显示 | 甲单跨区 | 乙单左区 |
|---|---|---|---|---|
| **整帧（atomic）** | 右区不净 ⇒ **整帧扣留** | 停在旧 `甲/甲`（同版，可查旧甲单） | ✓ 可办（对旧甲/甲） | … 等齐（迟到） |
| **分区（partitioned）** | 先交乙单左区；右区发遮罩/留旧块 | `乙` / `遮罩`或`旧甲` | ✗（被遮/异版） | ✓ 可办 |

两者都**只凭这一拍唯一的实际显示视图**签收，都自洽。接下去：
* 私信**下一拍消失** → 再查当时实际视图（若已 `乙/乙` 则乙单跨区可办）；
* 私信**继续遮挡** → 再查，仍被遮，乙单跨区仍不可办。

> 能证明哪一笔，就应真正办到哪一笔；证明不了的那一笔只能**等齐**或**作废**。

---

## 三态判定（远端最该关心的输出）

`decide()` 对每笔到期请求给出 `outcome`，判定顺序有讲究：

1. **区内撕裂**（一个区里并存两版）⇒ `void`（整区不可信，丢弃）；
2. 需要用的区**不完整**（被遮 / 缺块）⇒ `wait` —— 私信遮罩是**临时**的，
   下一拍可能消失，所以**不**据此整屏作废，而是**等齐**；
3. 两区都完整、却可见**不同版本** ⇒ `void`（`cross_region_disagree`）：
   两区完整却自相矛盾，旧画面必须刷新作废，**绝不取平均或猜测**；
4. 两区完整同版但**尚未到目标版本** ⇒ `wait`（目标版本还没到屏）；
5. 其余可证 ⇒ `authorized`（仍需确认/前台按钮实际可点）。

* `authorized` **可办理** —— 本拍实际视图即可证明；
* `wait` **等齐** —— 临时性缺陷（缺块 / 被遮 / 目标版本尚未到屏），下一拍可能补齐；
* `void` **作废** —— 实际视图**自相矛盾**（区内撕裂成两版，或两区完整却异版）：
  那些旧画面必须丢弃，等待无益，更**绝不取平均或猜测**。

并在每拍额外给出**视图级**结论 `assess_view(report)`，显式回答“哪些旧画面必须作废”：

* `void_regions` 区内自相矛盾、整区作废；
* `incomplete_regions` 本拍未齐、等下一拍；
* `cross_region_same` 各可见区是否同版；异版时列出 `disagreeing_regions`。

---

## 授权规则（只读实际显示视图）

对终端报告的实际视图（逐瓦片 `status/source/label/ver`，按区共识算 `version_seen`）：

* **左区操作**：`L` 完整可见、无遮罩无缺块，可见版本 == 目标版本，且 `L` 的“前台”
  入口是**实际可见的 base 像素**。
* **跨区操作**：在左区条件之外，`R` 也完整可见、版本与 `L` **相同**且 == 目标版本，
  且 `R` 的“确认”栏是**实际可见的 base 像素**。
  * 所以“右区清空”或“留有旧版”都**不能**支持跨区确认；
  * 公开弹窗盖住确认栏时，像素虽正常送达、版本也一致，但确认按钮不可点 ⇒ 仍不签。
* **撕裂/异版**：区内两版并存或两区版本不一致 ⇒ `void`，不猜不补。

**陈旧但不矛盾**是可以签的：整帧法下客户继续看到同版旧 `甲/甲`，甲单跨区就应对这
一实际视图办理（`consistent_stale_view_is_still_signable`）。判断依据是**视图一致
性**，不是新鲜度 —— 这正是题目要的。

---

## 运行

仅依赖 Python 3 标准库。

```bash
# 脚本化演示（含断言，全部通过则退出码 0）
python3 -m privacy_forwarder.cli demo

# 回归测试（23 项，纯标准库，无需 pytest）
python3 tests/test_forwarder.py

# 若环境装了 pytest，测试函数同样兼容（test_* + 断言）
python3 -m pytest tests/ -q    # 可选
```

### 命令行（状态在命令间持久化）

```bash
export PF_STATE=state.json

# 1) 绘层
python3 -m privacy_forwarder.cli draw \
  --base 'L=甲单:#e8eef7' --base 'R=甲单:#e8eef7'

# 2) 传帧（刷新一次）+ 收块：分区交接，两区都送
python3 -m privacy_forwarder.cli send --policy partitioned \
  --delivery L=deliver --delivery R=deliver \
  --due 'x=cross:甲单'

# 3) 改层：左区切乙单，私信盖住右区确认栏（x,y,w,h,#rrggbb 可省色）
python3 -m privacy_forwarder.cli draw \
  --base 'L=乙单:#fdecef' --privacy 'dm=840,320,60,60'

# 4) 再传一帧，到期两笔：甲单跨区 + 乙单左区
python3 -m privacy_forwarder.cli send --policy partitioned \
  --delivery L=deliver --delivery R=deliver \
  --due 'x=cross:甲单' --due 'l=left:乙单'

# 5) 点击：只对“实际显示的非遮罩像素”受理（拒绝时退出码 2）
python3 -m privacy_forwarder.cli click --x 845 --y 325

# 查看实际视图 / 意图帧
python3 -m privacy_forwarder.cli show
python3 -m privacy_forwarder.cli show --frame

# 重置
python3 -m privacy_forwarder.cli reset
```

`send` 的 `--delivery RID=deliver|drop|hold|late` 可模拟：丢块、停在旧块、迟到一拍。
`--policy atomic|partitioned` 在整帧 / 分区交接之间切换。

### HTTP（无外部网络，仅绑定 127.0.0.1）

```bash
python3 -m privacy_forwarder.cli serve --port 8765
```

| 方法 | 路径 | 体 |
|---|---|---|
| GET | `/health` | — |
| POST | `/draw` | `{"base":[...],"window":[...],"privacy":[...],"remove_privacy":["dm"]}` |
| POST | `/send` | `{"policy":"partitioned","delivery":{"L":"deliver","R":"drop"},"ops":[{"oid":"x","kind":"cross","version":"乙单"}]}` |
| POST | `/click` | `{"x":845,"y":325}`（不可点返回 409） |
| GET | `/show` | — 实际视图 |
| POST | `/reset` | — |

---

## 文件

* `privacy_forwarder/engine.py` —— 几何/层/合成/终端/交接/判定/序列化（核心）。
* `privacy_forwarder/cli.py` —— 命令行、脚本化 `demo`、本地 HTTP。
* `tests/test_forwarder.py` —— 23 项安全属性回归测试。

---

## 安全属性（测试钉住）

1. 私密层**失败即封闭**：遮罩只发哨兵色，不发私信色、不发底图、不留可反推残片；
   私密矩形只压住瓦片一部分也整块遮。
2. 授权只读**实际显示视图**；意图、扣留帧、残留旧块、历史截屏均不参与签收。
3. 跨区须两区同版、完整可见、确认/前台按钮可点；清空/旧版/公开弹窗遮挡 ⇒ 不签。
4. 判定分类：**被遮/缺块是临时 ⇒ `wait`（等齐）**；**区内撕裂或两区完整却异版 ⇒
   `void`（作废，不取平均、不猜补）**。同一矛盾屏对两笔跨区单给出一致的 `void`。
5. 终端拒绝旧 tick 写入，更新过的区域**不能回退到历史**。
6. 整帧 dirty ⇒ 全帧扣留，终端保持上一拍**同版**旧画面（可对旧画面签旧单）。
7. 迟到块携带其合成时的版本；它到达前若造成两区异版则判 `void`，到达后才可签。
8. 点击只落在实际显示的非遮罩像素上；遮罩像素点击被拒。
9. 状态序列化往返后签收语义不变。

---

# 脚踏辅助板校位与兑现审计（`pedal_board/`）

在本转送器模拟台之上新增的**踏板校位 / 辅助席**子系统，把“踏板坐标 → 终端格点”
的校位证据、唯一绑定判定、代控权限与带单号回执做成可重跑的真实流程。
它**复用** `privacy_forwarder.engine` 作为原模拟台：每一帧都经 `FrameComposer`
合成、`Endpoint` 送达并由 `Endpoint.report` 产出真实报告，踏板动作真的调用
`check_click()` 与 `decide()`，不允许用预测命中代替执行。

## 题面规则如何落地

* **校位证据三来源**：本次抵达终端的同版公开方位标（`CalibPair(role=marker)`）、
  报告中实际可见的 `source=base` 底层目标（按钮）、模拟踏板读到的配对点。
  `validate_pair()` 逐条对照真实报告：
  * 旧版点对 / 旧版瓦片 → `stale_version_pair` / `stale_version_marker`；
  * 弹窗里同字“确认”（`source=window`）→ `popup_overlay_not_base_target`；
  * 合成端尚未送达的角点（报告中 `missing`）→ `corner_not_delivered`；
  * 私密遮罩瓦片 → `redacted_mask_block`。
* **逐铰位仿射**：左/右铰位（`HL`/`HR`）各自用 ≥3 枚非共线现时标拟合
  `pedal→terminal` 仿射（`geometry.fit_affine`），残差钉到 ~1e-13 px；
  板曾合法转过一次的旧变换（`ROT-LEGACY-2026091`，旧版次）只作审计反事实，
  绝不参与新单绑定。
* **唯一绑定 / 擦边即拒**：`evaluate_binding()` 用落点 + ±12px 不确定度构成
  可能映射足迹；足迹必须完全落在本单“确认”瓦内，且（按 inclusive 接触判定）
  不擦任何遮罩块或其他锚定目标，否则 `ambiguous_graze` / `ambiguous_landing`，
  不绑定单一按钮。
* **校位制度二选一（均实现、可重跑）**：
  * `full`（本次主选）：开场前唯一全板档 `SLOT-FULL-01`（`CalibrationSlotLedger`
    单次占用）由访客板 `PB-2133` 使用，左右铰位分别取得当前同版真实点对并重校，
    覆盖整板、耗掉翻修后唯一时段；已在等候的儿童组 `PB-KIDS-07` 同一档申请被拒
    → 只能改期，其单不兑现。
  * `quick`（对照重跑）：用另一处快校台 `BENCH-QK-HALF` 只对齐左半板三枚非共线
    现时标，绑定限定在有证明的左半板；唯一全板档让给儿童组（其板重校成功并
    兑现）；开场后右半板快校台只能取到 1/3 足点 → `CAL-...-HR-QUICK-FAILED`，
    访客右单无绑定、不提交。
* **辅助席三门 + 一次性**（`assist.AssistSeat`）：① 校位绑定当前且唯一；
  ② 板当前持有人 == 订单本人（换人后旧单即使校位记录仍可查也拒，
  `board_currently_used_by_principal`）；③ 代触发须有本场未撤销的代控允许
  （本人自操免授权；变异中只撤访客本场 consent）；④ 每单一次性令牌，
  只有写出回执才消耗，被拒尝试不消耗；⑤ 真实视图 `decide` 授权且 `check_click`
  受理。全部通过才写 `Receipt`（回执号、单号、板号、访客、版次、tick、
  踏板点、终端点、瓦片、点击/判定结果、场景时点 + 墙钟）。
* **变异复演 `mutation`**：公开弹窗精确盖住左现时标 L2（弹窗文字同为“确认”）
  → 左可信点 3→2，旧绑定置 `invalidated` 且不得续用，左踏板被校位门拒绝；
  移除弹窗恢复实际画面 → 依当前报告重新出具 `BND-MUT-L1-RESTORED`；
  随后**只**撤销访客本场代控（板持有人、校位记录、其他方状态不变）→
  左/右踏板均被 `proxy_control_allowed` 拒绝，零回执。

## 运行

```bash
# 全套：full 主运行 + quick 对照 + mutation 复演，产物写入 reports/
python3 -m pedal_board.cli run

# 经办人更换板号 / 访客 / 画面版次重跑
python3 -m pedal_board.cli run \
  --board PB-2133 --visitor V-VIS-01 --screen-version v20261204 \
  --operator OP-01 --outdir reports

python3 -m pedal_board.cli run --regime full       # 只跑主制度
python3 -m pedal_board.cli run --regime quick      # 只跑左半板快校对照
python3 -m pedal_board.cli run --regime mutation    # 只跑遮挡/恢复/撤权复演

# 测试（纯标准库）
python3 tests/test_pedal_board.py     # 21 项校位/门控/端到端规则
python3 tests/test_forwarder.py       # 原 23 项终端安全属性仍全部通过
```

## 产物

* `reports/terminal_report.json` —— 主运行 **真实终端报告**（tick 2），
  顶层追加 `calibration_records`、`bindings`、`calibration_slot_ledger`、
  `center_assist_probe`、`assist_seat_audit`、`fulfillment_audit`；
* `reports/pedal_audit_bundle.json` —— 三次运行的全部事件、点对证据判定、
  绑定、门控检查、尝试与回执；
* `reports/receipts.jsonl` —— 全部实际写出的带单号操作回执（每行一条，带 `run` 标签）；
* `reports/校位与兑现报告.md` —— 中文审计报告（含开场问题的数值化回答）。

## 对引擎的向后兼容扩展

* `BaseLayer.tile_labels` / `set_base(..., tile_labels=...)`：可为任意底图瓦片
  指定公开锚点文字（支撑“两张单都写‘确认’但在不同半板/不同格点”），默认空，
  旧标签行为不变；序列化往返保留；
* `decide()` 新增 `kind="right"`：与 `left` 对称、只验 R 区实际视图
  （右半板确认单），不读 L 区状态；
* `FrameComposer.remove_window(wid)`：供弹窗移除复演。

原 23 项测试与 `cli demo` 断言在这些扩展后仍全部通过。

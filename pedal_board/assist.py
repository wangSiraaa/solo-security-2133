"""Assist seat: who may proxy-control, who currently holds the board, and the
one-shot execution permission of every order.

The calibration seat answers *where* a pedal landing goes; the assist seat
answers *whether this specific request may be executed right now*.  The two
concerns are enforced independently and both must pass before a receipt is
written.  In particular:

  * revoking a visitor's session proxy consent blocks that visitor's pedal
    submissions even when the calibration record is still valid;
  * after the board changes holder, an old owner's orders are refused even
    though their calibration records remain queryable;
  * each order's single-use permission is consumed only when a receipt is
    actually written -- rejected attempts never consume it.
"""

from __future__ import annotations

import dataclasses
import datetime as _dt
import json
import os
import secrets
from typing import Any, Dict, List, Optional


def scenario_clock(base: str = "2026-12-04T08:40:00+08:00") -> "_dt.datetime":
    return _dt.datetime.fromisoformat(base)


def iso(dt: _dt.datetime) -> str:
    return dt.isoformat(timespec="seconds")


def wall_now() -> str:
    return _dt.datetime.now(_dt.timezone.utc).isoformat(timespec="seconds")


@dataclasses.dataclass
class ProxyConsent:
    principal_id: str
    session_id: str
    proxy_allowed: bool
    granted_at: str
    scope: str = "session"
    revoked_at: Optional[str] = None
    revoke_reason: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass
class BoardUsage:
    board_id: str
    current_holder: str
    in_use: bool
    since: str
    handovers: List[Dict[str, Any]] = dataclasses.field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass
class OneShotPermission:
    order_id: str
    token: str
    used: bool = False
    used_at: Optional[str] = None
    receipt_id: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return dataclasses.asdict(self)


@dataclasses.dataclass
class PedalRequest:
    order_id: str
    board_id: str
    principal_id: str          # the order owner / the person being represented
    actor_id: str               # who actually triggers the pedal
    session_id: str
    screen_version: str
    hinge: str
    binding_id: str

    def key(self) -> str:
        return f"{self.order_id}|{self.board_id}|{self.session_id}"


@dataclasses.dataclass
class Receipt:
    receipt_id: str
    order_id: str
    board_id: str
    principal_id: str
    actor_id: str
    session_id: str
    screen_version: str
    hinge: str
    binding_id: str
    one_shot_token: str
    scenario_time: str
    wall_time: str
    engine_tick: int
    pedal_point: List[float]
    terminal_xy: List[float]
    rid: str
    tile: List[int]
    click: Dict[str, Any]
    decision: Dict[str, Any]
    seq: int

    def to_dict(self) -> Dict[str, Any]:
        return dataclasses.asdict(self)

    def to_jsonl(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, sort_keys=True)


class AssistSeat:
    def __init__(self, clock: _dt.datetime, receipt_path: Optional[str] = None):
        self.clock = clock
        self.receipt_path = receipt_path
        self.consents: Dict[str, ProxyConsent] = {}   # key principal|session
        self.boards: Dict[str, BoardUsage] = {}
        self.one_shots: Dict[str, OneShotPermission] = {}
        self.receipts: List[Receipt] = []
        self.attempts: List[Dict[str, Any]] = []
        self._seq = 0
        self._receipt_seq = 0

    # -- clock --------------------------------------------------------------- #
    def advance(self, seconds: int) -> str:
        self.clock += _dt.timedelta(seconds=seconds)
        return iso(self.clock)

    def now(self) -> str:
        return iso(self.clock)

    # -- consent / board usage ---------------------------------------------- #
    def grant_proxy(self, principal_id: str, session_id: str,
                    at: Optional[str] = None) -> ProxyConsent:
        c = ProxyConsent(principal_id, session_id, True, at or self.now())
        self.consents[f"{principal_id}|{session_id}"] = c
        return c

    def revoke_proxy(self, principal_id: str, session_id: str,
                      reason: str = "operator_revoked_session_proxy",
                      at: Optional[str] = None) -> ProxyConsent:
        key = f"{principal_id}|{session_id}"
        c = self.consents.get(key)
        if c is None:
            c = ProxyConsent(principal_id, session_id, False, at or self.now())
            self.consents[key] = c
        c.proxy_allowed = False
        c.revoked_at = at or self.now()
        c.revoke_reason = reason
        return c

    def assign_board(self, board_id: str, holder: str,
                     at: Optional[str] = None) -> BoardUsage:
        b = BoardUsage(board_id, holder, True, at or self.now())
        self.boards[board_id] = b
        return b

    def handover_board(self, board_id: str, old_holder: str, new_holder: str,
                       at: Optional[str] = None,
                       reason: str = "session_handover") -> BoardUsage:
        b = self.boards[board_id]
        ts = at or self.now()
        b.handovers.append({"at": ts, "from": old_holder, "to": new_holder,
                            "reason": reason})
        b.current_holder = new_holder
        b.since = ts
        return b

    # -- one-shot permissions ------------------------------------------------- #
    def register_order(self, order_id: str) -> OneShotPermission:
        if order_id in self.one_shots:
            return self.one_shots[order_id]
        tok = "OS-" + secrets.token_hex(6)
        self.one_shots[order_id] = OneShotPermission(order_id, tok)
        return self.one_shots[order_id]

    # -- gate chain ----------------------------------------------------------- #
    def gate_checks(self, req: PedalRequest, binding_status: str,
                    binding_reasons: List[str], view_authorized: bool,
                    click_accepted: bool) -> List[Dict[str, Any]]:
        checks: List[Dict[str, Any]] = []

        # 1) calibration binding must be a current, unique single-button proof
        cal_ok = binding_status == "bound"
        checks.append({"gate": "calibration_binding_unique_current",
                       "ok": cal_ok,
                       "detail": binding_status if not cal_ok else "bound",
                       "reasons": binding_reasons})

        # 2) board must currently be in use by the order's principal
        usage = self.boards.get(req.board_id)
        holder_ok = usage is not None and usage.in_use and \
            usage.current_holder == req.principal_id
        checks.append({
            "gate": "board_currently_used_by_principal",
            "ok": holder_ok,
            "detail": (f"holder={usage.current_holder if usage else None} "
                       f"principal={req.principal_id} in_use={usage.in_use if usage else None}"),
        })

        # 3) proxy control: self-operation needs no proxy grant; acting for
        #    another person requires a live session consent.
        if req.actor_id == req.principal_id:
            consent_ok = True
            consent_detail = "self_operated"
        else:
            c = self.consents.get(f"{req.principal_id}|{req.session_id}")
            consent_ok = c is not None and c.proxy_allowed
            consent_detail = (f"consent={c.proxy_allowed if c else None} "
                              f"revoked_at={c.revoked_at if c else None}")
        checks.append({"gate": "proxy_control_allowed",
                       "ok": consent_ok, "detail": consent_detail})

        # 4) each order executes at most once
        os_perm = self.one_shots.get(req.order_id)
        oneshot_ok = os_perm is not None and not os_perm.used
        checks.append({"gate": "one_shot_permission_unused",
                       "ok": oneshot_ok,
                       "detail": f"used={os_perm.used if os_perm else 'unregistered'}"})

        # 5) the actual terminal view / click must be accepted by the bench
        view_ok = bool(view_authorized and click_accepted)
        checks.append({"gate": "actual_terminal_view_and_click",
                       "ok": view_ok,
                       "detail": f"decision_authorized={view_authorized} click_accepted={click_accepted}"})
        return checks

    def execute(self, req: PedalRequest, binding: Any, decision: Dict[str, Any],
                click: Dict[str, Any], engine_tick: int,
                pedal_point: List[float], terminal_xy: List[float],
                rid: str, tile: List[int]) -> Dict[str, Any]:
        """Run the full gate chain; write a receipt only if every gate passes."""
        self._seq += 1
        seq = self._seq
        ts = self.now()
        checks = self.gate_checks(
            req, getattr(binding, "status", "unproven"),
            getattr(binding, "reasons", []),
            bool(decision.get("authorized")), bool(click.get("accepted")))
        passed = all(c["ok"] for c in checks)

        attempt = {
            "seq": seq,
            "scenario_time": ts,
            "order_id": req.order_id,
            "board_id": req.board_id,
            "principal_id": req.principal_id,
            "actor_id": req.actor_id,
            "session_id": req.session_id,
            "hinge": req.hinge,
            "binding_id": req.binding_id,
            "engine_tick": engine_tick,
            "pedal_point": pedal_point,
            "terminal_xy": terminal_xy,
            "checks": checks,
            "executed": passed,
            "receipt_id": None,
            "reason": None,
        }

        if not passed:
            failed = [c["gate"] for c in checks if not c["ok"]]
            attempt["reason"] = "refused:" + ",".join(failed)
            attempt["primary_gate"] = failed[0] if failed else None
            self.attempts.append(attempt)
            return {"executed": False, "attempt": attempt, "receipt": None}

        attempt["primary_gate"] = None

        os_perm = self.one_shots[req.order_id]
        self._receipt_seq += 1

        def _xy2(vals: List[Any], round_ndigits: Optional[int] = None) -> List[Any]:
            if len(vals) >= 2:
                if round_ndigits is not None and all(isinstance(v, (int, float)) for v in vals[:2]):
                    return [round(vals[0], round_ndigits), round(vals[1], round_ndigits)]
                return list(vals[:2])
            return [None, None]

        receipt = Receipt(
            receipt_id=f"RCP-{self._receipt_seq:04d}-{req.order_id}",
            order_id=req.order_id, board_id=req.board_id,
            principal_id=req.principal_id, actor_id=req.actor_id,
            session_id=req.session_id, screen_version=req.screen_version,
            hinge=req.hinge, binding_id=req.binding_id,
            one_shot_token=os_perm.token, scenario_time=ts, wall_time=wall_now(),
            engine_tick=engine_tick,
            pedal_point=_xy2(pedal_point),
            terminal_xy=_xy2(terminal_xy, 2),
            rid=rid, tile=tile, click=click, decision=decision, seq=seq)
        os_perm.used = True
        os_perm.used_at = ts
        os_perm.receipt_id = receipt.receipt_id
        self.receipts.append(receipt)
        attempt["receipt_id"] = receipt.receipt_id
        self.attempts.append(attempt)
        if self.receipt_path:
            with open(self.receipt_path, "a", encoding="utf-8") as f:
                f.write(receipt.to_jsonl() + "\n")
        return {"executed": True, "attempt": attempt, "receipt": receipt.to_dict()}

    # -- serialization -------------------------------------------------------- #
    def audit(self) -> Dict[str, Any]:
        return {
            "consents": {k: c.to_dict() for k, c in self.consents.items()},
            "board_usage": {k: b.to_dict() for k, b in self.boards.items()},
            "one_shot_permissions": {k: v.to_dict() for k, v in self.one_shots.items()},
            "receipts": [r.to_dict() for r in self.receipts],
            "attempts": self.attempts,
        }

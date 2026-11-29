"""值班表：责任片区、班次、交接窗口和出发资格。"""
from __future__ import annotations

from typing import Any

from app.services import rescue_ops
from app.services.base import BaseModuleService


class DutyRosterService(BaseModuleService):
    MODULE = rescue_ops.ROSTER_MODULE
    ENTITY = "值班排班"
    OPERATION_TERM = "交接"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "班次", "责任片区", "值班人", "协助人员", "值班开始", "值班结束",
        "交接开始", "交接结束", "值班状态", "交接角色", "具备出发资格", "车辆", "备注说明",
    ]
    REQUIRED_FIELDS = ["班次", "责任片区", "值班人"]
    STATUS_ORDER = ["值班中", "交接中", "已交班", "已下班"]
    ACTION_RULES = {"开始交接": "交接中", "完成交班": "已交班", "结束值班": "已下班"}
    NEGATIVE_ACTIONS: list[str] = []

    def run_action(
        self, entry_id: int, action: str, context: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        context = context or {}
        if action in ("改派交班", "改派"):
            roster = self.get_entry(entry_id)
            if roster is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            to_shift = str(context.get("to_shift") or context.get("shift") or "")
            if not to_shift:
                return None, "缺少接班班次"
            ok, message, payload = rescue_ops.reassign_roster(
                roster_id=entry_id,
                to_shift=to_shift,
                zone=context.get("zone") or str(roster.get("责任片区") or ""),
                minutes=int(context.get("minutes") or 5),
                now=context.get("now"),
            )
            return (payload.get("from_roster") if ok else None), message
        return super().run_action(entry_id, action, context)

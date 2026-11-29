"""巡护救护移交单：巡护日志发现受伤个体后移交给责任片区。"""
from __future__ import annotations

from typing import Any

from app.services import rescue_ops
from app.services.base import BaseModuleService


class RescueHandoverService(BaseModuleService):
    MODULE = rescue_ops.HANDOVER_MODULE
    ENTITY = "巡护救护移交单"
    OPERATION_TERM = "接单"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "移交单号", "现场编号", "巡护路线", "救护对象", "发现地点", "发现时间",
        "伤病情況", "责任片区", "责任班次", "接单状态", "接单经办人", "有效接单确认号",
        "有效出发人", "出发时间", "备注说明",
    ]
    REQUIRED_FIELDS = ["现场编号", "发现地点", "伤病情況", "责任片区"]
    STATUS_ORDER = rescue_ops.HANDOVER_STATUSES
    ACTION_RULES = {
        "接单": "已接单",
        "提交接单": "接单确认中",
        "确认接单": "已接单",
        "开始救护": "救护中",
        "改派交班": "待接单",
        "完成救护": "已完成",
    }
    NEGATIVE_ACTIONS: list[str] = []

    def run_action(
        self, entry_id: int, action: str, context: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        context = context or {}
        operator = str(context.get("operator") or "")
        role = context.get("role")
        zone = context.get("zone")
        shift = context.get("shift")
        if action in ("接单", "提交接单"):
            ok, message, payload = rescue_ops.accept_handover(
                entry_id,
                operator=operator,
                role=role,
                zone=zone,
                shift=shift,
                confirm=action == "接单",
                now=context.get("now"),
            )
            return (payload.get("handover") if ok else None), message
        if action == "确认接单":
            ok, message, payload = rescue_ops.confirm_handover(
                entry_id, operator=operator, now=context.get("now"))
            return (payload.get("handover") if ok else None), message
        if action == "开始救护":
            ok, message, payload = rescue_ops.start_rescue(
                entry_id,
                operator=operator,
                role=role,
                zone=zone,
                shift=shift,
                now=context.get("now"),
            )
            return (payload.get("handover") if ok else None), message
        if action == "改派交班":
            ok, message, payload = rescue_ops.reassign_roster(
                from_shift=str(context.get("from_shift") or ""),
                to_shift=str(context.get("target_shift") or ""),
                zone=zone,
                handover_id=entry_id,
                minutes=int(context.get("minutes") or 5),
                now=context.get("now"),
            )
            return (payload.get("handovers", [None])[0] if ok else None), message
        return super().run_action(entry_id, action, context)

    def _run_action(
        self, entry_id: int, action: str, context: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action == "完成救护":
            return super()._run_action(entry_id, action, context)
        return None, f"动作「{action}」需要通过接单/出发流程执行"

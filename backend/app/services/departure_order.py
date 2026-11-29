"""出发指令：一次移交只允许一张有效指令。"""
from __future__ import annotations

from app.services import rescue_ops
from app.services.base import BaseModuleService


class DepartureOrderService(BaseModuleService):
    MODULE = rescue_ops.ORDER_MODULE
    ENTITY = "出发指令"
    OPERATION_TERM = "出发"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "指令编号", "移交单号", "班次", "出发人", "责任片区", "出发地点",
        "目的地", "出发时间", "车辆", "行程", "指令状态", "备注说明",
    ]
    REQUIRED_FIELDS = ["移交单号", "班次", "出发人"]
    STATUS_ORDER = ["有效", "已出发", "已完成", "已撤销"]
    ACTION_RULES = {"确认出发": "已出发", "完成行程": "已完成", "撤销指令": "已撤销"}
    NEGATIVE_ACTIONS: list[str] = []

    def _run_action(self, entry_id, action, context=None):
        entry = self.get_entry(entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if entry.get("status") in rescue_ops.VALID_ORDER_STATUSES and action == "撤销指令":
            valid = [
                row for row in self._siblings(entry)
                if row.get("status") in rescue_ops.VALID_ORDER_STATUSES
            ]
            if len(valid) <= 1 and entry.get("status") != "已出发":
                return None, "同一次移交必须保留一张有效出发指令，不能撤销唯一有效指令"
        return super()._run_action(entry_id, action, context)

    def _siblings(self, entry):
        from app.store import store
        return [
            row for row in store.rows(self.MODULE)
            if row.get("handover_id") == entry.get("handover_id")
        ]

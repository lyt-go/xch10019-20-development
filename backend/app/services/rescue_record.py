"""救护记录领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from typing import Any

from app.services import rescue_ops
from app.services.base import BaseModuleService


class RescueRecordService(BaseModuleService):
    MODULE = "rescue_record"
    ENTITY = "救护档案"
    OPERATION_TERM = "开始救护"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "救护对象", "发现地点", "伤病情況", "救护措施", "康复状态", "救护人",
        "救护日期", "移交单号", "接单确认号", "来源类型", "有效标记", "备注说明",
    ]
    REQUIRED_FIELDS = ["救护对象", "发现地点", "伤病情況"]
    STATUS_ORDER = ["待救护", "救护中", "已康复", "已放归"]
    ACTION_RULES = {"开始救护": "救护中", "记录康复": "已康复", "确认放归": "已放归"}
    NEGATIVE_ACTIONS = []

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        """登记时可挂在移交单上；同一移交只对应一份救护档案。"""
        handover_key = values.get("移交单号") or values.get("handover_id")
        if not handover_key:
            return super().create_entry(values)
        with rescue_ops.store.edit_many(
            [rescue_ops.HANDOVER_MODULE, self.MODULE]
        ) as tables:
            handovers = tables[rescue_ops.HANDOVER_MODULE]
            handover = next(
                (
                    row for row in handovers
                    if str(row.get("移交单号") or "") == str(handover_key)
                    or str(row.get("id")) == str(handover_key)
                ),
                None,
            )
            if handover is None:
                return None, ["移交单号"]
            existing = rescue_ops.rescue_for_handover(tables[self.MODULE], handover)
            if existing is not None:
                return existing, []
            values = dict(values)
            values["移交单号"] = rescue_ops.handover_number(handover)
            values["来源类型"] = "巡护救护移交"
            values.setdefault("发现地点", handover.get("发现地点", ""))
            values.setdefault("伤病情況", handover.get("伤病情況", ""))
            return self._create_entry(values)

    def run_action(
        self, entry_id: int, action: str, context: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        context = context or {}
        record = self.get_entry(entry_id)
        if (
            action == "开始救护"
            and record is not None
            and record.get("来源类型") == "巡护救护移交"
        ):
            # 由移交单转入的救护档案只能通过移交单的有效接单确认开始。
            handover = rescue_ops.store.find(
                rescue_ops.HANDOVER_MODULE, record.get("handover_id"))
            if handover is None:
                return None, "该救护档案来自巡护救护移交单，找不到对应移交单，不能直接开始救护"
            ok, message, payload = rescue_ops.start_rescue(
                handover["id"],
                operator=str(context.get("operator") or record.get("救护人") or ""),
                role=context.get("role"),
                zone=context.get("zone"),
                shift=context.get("shift"),
                now=context.get("now"),
            )
            if not ok:
                return None, message
            return payload.get("rescue_record") or self.get_entry(entry_id), message
        return super().run_action(entry_id, action, context)

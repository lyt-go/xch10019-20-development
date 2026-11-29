"""接单确认：记录谁在什么排班下接下了巡护救护移交单。"""
from __future__ import annotations

from app.services import rescue_ops
from app.services.base import BaseModuleService


class RescueAcceptanceService(BaseModuleService):
    MODULE = rescue_ops.ACCEPTANCE_MODULE
    ENTITY = "接单确认"
    OPERATION_TERM = "确认"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "确认编号", "移交单号", "班次", "经办人", "角色", "责任片区",
        "确认状态", "接单时间", "确认时间", "失效原因", "备注说明",
    ]
    REQUIRED_FIELDS = ["移交单号", "经办人"]
    STATUS_ORDER = ["待确认", "已确认", "已失效", "已撤回"]
    ACTION_RULES = {"确认接单": "已确认", "撤回接单": "已撤回", "标记失效": "已失效"}
    NEGATIVE_ACTIONS: list[str] = []

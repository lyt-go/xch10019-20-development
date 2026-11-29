"""后续任务：另一班在别人出发后收到的交接/待命任务。"""
from __future__ import annotations

from app.services import rescue_ops
from app.services.base import BaseModuleService


class FollowUpTaskService(BaseModuleService):
    MODULE = rescue_ops.TASK_MODULE
    ENTITY = "后续任务"
    OPERATION_TERM = "处理"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "任务编号", "来源移交单", "班次", "经办人", "任务类型", "任务内容",
        "任务状态", "创建时间", "备注说明",
    ]
    REQUIRED_FIELDS = ["来源移交单", "班次"]
    STATUS_ORDER = ["待处理", "处理中", "已完成", "已取消"]
    ACTION_RULES = {"接收任务": "处理中", "完成任务": "已完成", "取消任务": "已取消"}
    NEGATIVE_ACTIONS: list[str] = []

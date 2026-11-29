"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None
    detail: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None
    # 经办身份：跨区域拦截、协助人员限制和有效接单人都靠这几项核验。
    operator: str | None = None
    role: str | None = None
    zone: str | None = None
    shift: str | None = None
    now: str | None = None
    from_shift: str | None = None
    to_shift: str | None = None
    minutes: int | None = None


class PatrolHandoverPayload(BaseModel):
    """巡护日志发起移交：现场信息不足时可在这里补齐。"""

    operator: str | None = None
    zone: str | None = None
    shift: str | None = None
    site: str | None = None
    rescue_target: str | None = None
    injury: str | None = None
    remark: str | None = None


class AssignPayload(BaseModel):
    """值班表改派：把某片区某班次的在办移交改给另一班。"""

    from_shift: str
    to_shift: str
    zone: str | None = None
    handover_id: int | None = None
    minutes: int = 5
    operator: str | None = None
    now: str | None = None


class ActorPayload(BaseModel):
    """只有经办身份、没有固定动作名的请求体。"""

    operator: str | None = None
    role: str | None = None
    zone: str | None = None
    shift: str | None = None
    now: str | None = None


class StartPayload(BaseModel):
    operator: str
    role: str | None = None
    zone: str | None = None
    shift: str | None = None
    now: str | None = None

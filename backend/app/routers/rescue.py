"""巡护救护移交接口：移交、接单、改派、出发和回查链路。

路由层只做参数转发，所有状态流转和并发判定都在 app/services/rescue_ops.py。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query, Request

from app.schemas import (
    ActionResult,
    ActorPayload,
    AssignPayload,
    PatrolHandoverPayload,
    StartPayload,
)
from app.services import rescue_ops

router = APIRouter(prefix="/api", tags=["巡护救护移交"])


def _context(payload: ActorPayload | StartPayload | None, request: Request) -> dict[str, Any]:
    def pick(field: str) -> Any:
        value = getattr(payload, field, None) if payload is not None else None
        return value if value not in (None, "") else request.query_params.get(field)

    return {
        "operator": pick("operator"),
        "role": pick("role"),
        "zone": pick("zone"),
        "shift": pick("shift"),
        "now": pick("now"),
    }


@router.get("/rescue_handover/workbench", response_model=dict, include_in_schema=False)
@router.get("/rescue-handover/workbench", response_model=dict)
def rescue_workbench(
    request: Request,
    operator: str | None = Query(default=None),
    role: str | None = Query(default=None),
    zone: str | None = Query(default=None),
    shift: str | None = Query(default=None),
    now: str | None = Query(default=None),
) -> dict[str, Any]:
    """值班工作台：按经办人给出可接单、可开始救护的移交单和后续任务。"""
    return rescue_ops.build_workbench(
        operator=operator, role=role, zone=zone, shift=shift, now=now)


@router.post("/patrol_record/{entry_id}/handover", response_model=ActionResult)
def patrol_handover(
    entry_id: int,
    payload: PatrolHandoverPayload | None = Body(default=None),
) -> ActionResult:
    """巡护日志发现受伤个体后，把现场移交给责任片区。"""
    payload = payload or PatrolHandoverPayload()
    ok, message, result = rescue_ops.create_handover_from_patrol(
        entry_id,
        operator=payload.operator,
        zone=payload.zone,
        shift=payload.shift,
        overrides={
            "现场编号": payload.site,
            "救护对象": payload.rescue_target,
            "伤病情況": payload.injury,
            "责任片区": payload.zone,
            "责任班次": payload.shift,
        },
    )
    return ActionResult(ok=ok, message=message, entry=result.get("handover"), detail=result)


@router.post("/rescue_handover/{entry_id}/accept", response_model=ActionResult, include_in_schema=False)
@router.post("/rescue-handover/{entry_id}/accept", response_model=ActionResult)
def accept_handover(
    entry_id: int,
    request: Request,
    payload: ActorPayload | None = Body(default=None),
    confirm: bool = Query(default=True),
) -> ActionResult:
    """接单。confirm=false 表示只提交接单、等待班队长确认。"""
    context = _context(payload, request)
    ok, message, result = rescue_ops.accept_handover(
        entry_id,
        operator=context["operator"],
        role=context["role"],
        zone=context["zone"],
        shift=context["shift"],
        confirm=confirm,
        now=context["now"],
    )
    return ActionResult(
        ok=ok,
        message=message,
        entry=result.get("handover") if ok else None,
        detail=result if not ok else {
            "handover": result.get("handover"),
            "acceptance": result.get("acceptance"),
            "rescue_record": result.get("rescue_record"),
        },
    )


@router.post("/rescue_handover/{entry_id}/confirm", response_model=ActionResult, include_in_schema=False)
@router.post("/rescue-handover/{entry_id}/confirm", response_model=ActionResult)
def confirm_acceptance(
    entry_id: int,
    request: Request,
    payload: ActorPayload | None = Body(default=None),
) -> ActionResult:
    """班队长确认接单；改派之后旧班的迟到确认会被拒绝。"""
    context = _context(payload, request)
    ok, message, result = rescue_ops.confirm_handover(
        entry_id, operator=context["operator"] or "", now=context["now"])
    return ActionResult(ok=ok, message=message, entry=result.get("handover"), detail=result)


@router.post("/rescue_handover/{entry_id}/start", response_model=ActionResult, include_in_schema=False)
@router.post("/rescue-handover/{entry_id}/start", response_model=ActionResult)
def start_rescue(
    entry_id: int,
    request: Request,
    payload: StartPayload | None = Body(default=None),
) -> ActionResult:
    context = _context(payload, request)
    ok, message, result = rescue_ops.start_rescue(
        entry_id,
        operator=context["operator"],
        role=context["role"],
        zone=context["zone"],
        shift=context["shift"],
        now=context["now"],
    )
    handover = result.get("handover")
    return ActionResult(
        ok=ok,
        message=message,
        entry=handover,
        detail=result,
    )


@router.post("/duty_roster/assign", response_model=ActionResult)
def assign_roster(
    request: Request,
    payload: AssignPayload | None = Body(default=None),
) -> ActionResult:
    """值班表改派：旧班确认未返回时把同一现场交给新班，并开出交接窗口。"""
    if payload is None:
        payload = AssignPayload(
            from_shift=request.query_params.get("from_shift", ""),
            to_shift=request.query_params.get("to_shift", ""),
            zone=request.query_params.get("zone"),
            handover_id=int(request.query_params["handover_id"])
            if request.query_params.get("handover_id") else None,
            minutes=int(request.query_params.get("minutes") or 5),
            operator=request.query_params.get("operator"),
            now=request.query_params.get("now"),
        )
    if not payload.from_shift or not payload.to_shift:
        raise HTTPException(status_code=422, detail="from_shift 和 to_shift 必填")
    ok, message, result = rescue_ops.reassign_roster(
        from_shift=payload.from_shift,
        to_shift=payload.to_shift,
        zone=payload.zone,
        handover_id=payload.handover_id,
        minutes=payload.minutes,
        now=payload.now,
    )
    handover = (result.get("handovers") or [None])[0]
    return ActionResult(ok=ok, message=message, entry=handover, detail=result)


@router.post("/duty_roster/consolidate", response_model=ActionResult)
def consolidate_roster(
    request: Request,
    payload: AssignPayload | None = Body(default=None),
) -> ActionResult:
    """交接结束后把同一片区的值班记录合并成一条，避免两个班同时在线。"""
    if payload is None:
        payload = AssignPayload(
            from_shift=request.query_params.get("from_shift", ""),
            to_shift=request.query_params.get("to_shift", ""),
            zone=request.query_params.get("zone"),
            now=request.query_params.get("now"),
        )
    if not payload.from_shift or not payload.to_shift:
        raise HTTPException(status_code=422, detail="from_shift 和 to_shift 必填")
    ok, message, result = rescue_ops.complete_handover(
        from_shift=payload.from_shift,
        to_shift=payload.to_shift,
        zone=payload.zone,
        now=payload.now or request.query_params.get("now"),
    )
    return ActionResult(ok=ok, message=message, entry=result.get("to_roster"), detail=result)


@router.get("/rescue_handover/{entry_id}/trace", response_model=dict, include_in_schema=False)
@router.get("/rescue-handover/{entry_id}/trace", response_model=dict)
def handover_trace(entry_id: int) -> dict[str, Any]:
    """回查一张移交单的接单确认、唯一有效出发指令、行程和另一班的后续任务。"""
    ok, message, result = rescue_ops.build_trace(entry_id)
    if not ok:
        raise HTTPException(status_code=404, detail=message)
    return result


@router.get("/departure_order/{entry_id}/itinerary", response_model=dict)
def departure_itinerary(entry_id: int) -> dict[str, Any]:
    order = rescue_ops.store.find(rescue_ops.ORDER_MODULE, entry_id)
    if order is None:
        raise HTTPException(status_code=404, detail=f"出发指令 {entry_id} 不存在或已归档")
    return {
        "departure_order": order,
        "itinerary": rescue_ops.itinerary_for(order),
    }

"""巡护救护移交的领域协作逻辑。

这个文件把「巡护日志发现受伤个体 → 移交责任片区 → 值班列表接单 →
生成唯一救护档案 → 签出发指令 → 给另一班派后续任务」串成一次事务。
所有会改变多张业务表的操作都放在 store.edit_many 里，靠 SQLite 的
BEGIN IMMEDIATE 保证同一移交不会并发产生两份有效结果。
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Iterable

from app.store import store

HANDOVER_MODULE = "rescue_handover"
ACCEPTANCE_MODULE = "rescue_acceptance"
ROSTER_MODULE = "duty_roster"
RESCUE_MODULE = "rescue_record"
ORDER_MODULE = "departure_order"
TASK_MODULE = "follow_up_task"

HANDOVER_STATUSES = ["待接单", "接单确认中", "已接单", "救护中", "已完成", "已取消"]
VALID_ORDER_STATUSES = ("有效", "已出发")
ASSISTANT_ROLES = ("协助人员", "协救人员", "观察员")


def parse_time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    text = str(value or "").strip()
    if not text:
        return None
    for pattern in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%Y/%m/%d %H:%M"):
        try:
            return datetime.strptime(text, pattern)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return None


def now_value(now: Any = None) -> datetime:
    return parse_time(now) or datetime.now()


def next_id(rows: Iterable[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


def next_number(rows: Iterable[dict[str, Any]], field: str, prefix: str) -> str:
    """按前缀生成递增编号，避免并发插入时出现重复单号。"""
    largest = 0
    for row in rows:
        text = str(row.get(field) or "")
        if text.startswith(prefix):
            tail = text.rsplit("-", 1)[-1]
            if tail.isdigit():
                largest = max(largest, int(tail))
    return f"{prefix}-{largest + 1:03d}"


def handover_number(row: dict[str, Any]) -> str:
    return str(row.get("移交单号") or row.get("id") or "")


def rescue_for_handover(records: list[dict[str, Any]], handover: dict[str, Any]) -> dict[str, Any] | None:
    number = handover_number(handover)
    for record in records:
        if record.get("handover_id") == handover.get("id"):
            return record
        if number and str(record.get("移交单号") or "") == number:
            return record
    return None


def acceptances_for(rows: list[dict[str, Any]], handover: dict[str, Any]) -> list[dict[str, Any]]:
    number = handover_number(handover)
    return [
        row for row in rows
        if row.get("handover_id") == handover.get("id")
        or (number and str(row.get("移交单号") or "") == number)
    ]


def valid_acceptance(rows: list[dict[str, Any]], handover: dict[str, Any]) -> dict[str, Any] | None:
    number = str(handover.get("有效接单确认号") or "")
    for row in acceptances_for(rows, handover):
        if row.get("status") != "已确认":
            continue
        if str(row.get("确认编号") or "") == number:
            return row
    for row in acceptances_for(rows, handover):
        if row.get("status") == "已确认" and not row.get("失效原因"):
            return row
    return None


def roster_active(roster: dict[str, Any], at: datetime, zone: str | None = None) -> bool:
    """值班人是否在交接/值班窗口内且具备出发资格。"""
    if roster.get("status") not in ("值班中", "交接中"):
        return False
    if zone and str(roster.get("责任片区") or "") != zone:
        return False
    if str(roster.get("具备出发资格") or "").strip() not in ("是", "true", "True", "1"):
        return False
    role = str(roster.get("交接角色") or "")
    in_handover = roster.get("status") == "交接中" or role in ("交班方", "交班")
    if in_handover:
        start = parse_time(roster.get("交接开始"))
        end = parse_time(roster.get("交接结束"))
        if start and at < start:
            return False
        if end and at > end:
            return False
    return True


def roster_for_operator(
    rosters: list[dict[str, Any]],
    operator: str,
    at: datetime,
    zone: str | None = None,
    shift: str | None = None,
) -> dict[str, Any] | None:
    """先找值班人排班，再退到协助人员排班（后者的权限由调用方拒绝）。"""
    for field in ("值班人", "协助人员"):
        candidates = []
        for roster in rosters:
            value = str(roster.get(field) or "")
            members = [part.strip() for part in value.replace("、", ",").split(",") if part.strip()]
            if operator in members:
                candidates.append(roster)
        if shift:
            candidates = [r for r in candidates if str(r.get("班次") or "") == shift]
        if candidates:
            for roster in candidates:
                if roster_active(roster, at, zone):
                    return roster
            return candidates[0]
    return None


def roster_for_shift(rosters: list[dict[str, Any]], shift: str) -> dict[str, Any] | None:
    return next((r for r in rosters if str(r.get("班次") or "") == shift), None)


def operator_is_assistant(roster: dict[str, Any] | None, operator: str, role: str | None) -> bool:
    if roster is not None and str(roster.get("值班人") or "") == operator:
        return False
    if role in ASSISTANT_ROLES:
        return True
    if roster is None:
        return False
    assistants = str(roster.get("协助人员") or "")
    return operator in [part.strip() for part in assistants.replace("、", ",").split(",") if part.strip()]


def ensure_task(
    tasks: list[dict[str, Any]],
    handover: dict[str, Any],
    *,
    shift: str,
    operator: str,
    reason: str,
    task_type: str = "后续任务",
    now: datetime,
) -> dict[str, Any]:
    """同一移交、同一班次只保留一条未完成的后续任务。"""
    number = handover_number(handover)
    for task in tasks:
        if (
            str(task.get("来源移交单") or "") == number
            and str(task.get("班次") or "") == shift
            and task.get("任务状态") != "已完成"
        ):
            return task
    task = {
        "id": next_id(tasks),
        "status": "待处理",
        "pending": True,
        "abnormal": False,
        "任务编号": next_number(tasks, "任务编号", f"RW-{now:%Y%m%d}"),
        "来源移交单": number,
        "handover_id": handover.get("id"),
        "班次": shift,
        "经办人": operator,
        "任务类型": task_type,
        "任务内容": f"{reason}；{shift}转为协助交接/待命，不得重复出发",
        "任务状态": "待处理",
        "创建时间": now.strftime("%Y-%m-%d %H:%M"),
        "备注说明": "同一次移交只允许一条有效出发指令",
    }
    tasks.append(task)
    return task


def _record_defaults(handover: dict[str, Any], operator: str, acceptance_number: str,
                     valid: bool, now: datetime) -> dict[str, Any]:
    return {
        "救护对象": handover.get("救护对象") or "受伤野生动物",
        "发现地点": handover.get("发现地点", ""),
        "伤病情況": handover.get("伤病情況", ""),
        "救护措施": "待出发",
        "康复状态": "待救护",
        "救护人": operator,
        "救护日期": now.strftime("%Y-%m-%d"),
        "备注说明": f"由巡护救护移交单 {handover_number(handover)} 转入",
        "移交单号": handover_number(handover),
        "接单确认号": acceptance_number,
        "来源类型": "巡护救护移交",
        "有效标记": "是" if valid else "否",
        "发现时间": handover.get("发现时间") or "",
        "handover_id": handover.get("id"),
    }


def accept_handover(
    handover_id: int,
    *,
    operator: str,
    role: str | None = None,
    zone: str | None = None,
    shift: str | None = None,
    confirm: bool = True,
    now: Any = None,
) -> tuple[bool, str, dict[str, Any]]:
    at = now_value(now)
    if not str(operator or "").strip():
        return False, "缺少接单经办人", {}
    with store.edit_many([
        HANDOVER_MODULE, ACCEPTANCE_MODULE, RESCUE_MODULE, ROSTER_MODULE,
    ]) as tables:
        handovers = tables[HANDOVER_MODULE]
        acceptance_rows = tables[ACCEPTANCE_MODULE]
        records = tables[RESCUE_MODULE]
        rosters = tables[ROSTER_MODULE]
        handover = next((row for row in handovers if row.get("id") == handover_id), None)
        if handover is None:
            return False, f"巡护救护移交单 {handover_id} 不存在或已归档", {}
        if handover.get("status") in ("已完成", "已取消"):
            return False, f"移交单当前为{handover.get('status')}，不可接单", {}
        existing = valid_acceptance(acceptance_rows, handover)
        if existing is not None:
            if existing.get("经办人") == operator:
                return True, "该移交已由本人接单", _accept_payload(handover, existing, records)
            return False, f"该移交已由{existing.get('经办人')}接单，不能重复接单", {}

        own_pending = next(
            (
                row for row in acceptances_for(acceptance_rows, handover)
                if row.get("status") == "待确认"
                and not row.get("失效原因")
                and str(row.get("经办人") or "") == operator
            ),
            None,
        )
        if own_pending is not None:
            if not confirm:
                return True, "本单已提交接单，仍在等待班队长确认", _accept_payload(
                    handover, own_pending, records)
            # 本人补齐确认：只把已有记录转为有效，不重复插入接单行。
            return _confirm_pending(tables, handover, own_pending, at)

        pending_other = next(
            (
                row for row in acceptances_for(acceptance_rows, handover)
                if row.get("status") == "待确认"
                and not row.get("失效原因")
                and str(row.get("经办人") or "") != operator
            ),
            None,
        )
        if pending_other is not None:
            return False, (
                f"{pending_other.get('经办人')}已提交接单，正在等待班队长确认，"
                "同一伤情只能有一份有效救护档案"
            ), {}

        target_zone = str(handover.get("责任片区") or "")
        if zone and target_zone and str(zone) != target_zone:
            return False, f"跨区域接单被拦截：该移交属于{target_zone}，不在{zone}排班范围", {}

        roster = roster_for_operator(rosters, operator, at, target_zone, shift)
        if roster is None:
            return False, f"{operator}不在{target_zone}当前值班排班中，不能接单", {}
        roster_zone = str(roster.get("责任片区") or "")
        if roster_zone != target_zone:
            return False, (
                f"跨区域接单被拦截：{operator}当前排班在{roster_zone}，"
                f"不能接{target_zone}的移交"
            ), {}
        if operator_is_assistant(roster, operator, role):
            return False, "协助人员只能查看现场情况，不能代替值班人接单", {}
        if str(roster.get("值班人") or "") != operator:
            return False, f"仅值班人{roster.get('值班人') or ''}可以接单，协助人员不能代接", {}
        if not roster_active(roster, at, target_zone):
            return False, f"{roster.get('班次')}当前不在值班或交接窗口内，不能接单", {}
        assigned_shift = str(handover.get("责任班次") or "")
        if assigned_shift and str(roster.get("班次") or "") != assigned_shift:
            return False, f"该移交已改派{assigned_shift}，{roster.get('班次')}不能接单", {}

        status = "接单确认中" if not confirm else "已接单"
        accept_status = "待确认" if not confirm else "已确认"
        acceptance = {
            "id": next_id(acceptance_rows),
            "status": accept_status,
            "pending": not confirm,
            "abnormal": False,
            "确认编号": next_number(acceptance_rows, "确认编号", f"QR-{at:%Y%m%d}"),
            "移交单号": handover_number(handover),
            "handover_id": handover.get("id"),
            "值班记录编号": roster.get("id"),
            "班次": roster.get("班次", ""),
            "经办人": operator,
            "角色": role or "值班人",
            "责任片区": target_zone,
            "确认状态": accept_status,
            "接单时间": at.strftime("%Y-%m-%d %H:%M"),
            "确认时间": at.strftime("%Y-%m-%d %H:%M") if confirm else "",
            "失效原因": "",
            "备注说明": "有效接单确认" if confirm else "等待班队长确认",
        }
        acceptance_rows.append(acceptance)

        record = rescue_for_handover(records, handover)
        if record is None:
            record = {
                "id": next_id(records),
                "status": "待救护",
                "pending": True,
                "abnormal": False,
                **_record_defaults(handover, operator, acceptance["确认编号"], confirm, at),
            }
            records.append(record)
        else:
            record.update({
                "救护人": operator,
                "接单确认号": acceptance["确认编号"],
                "有效标记": "是" if confirm else "否",
                "来源类型": "巡护救护移交",
                "移交单号": handover_number(handover),
                "handover_id": handover.get("id"),
                "status": "待救护",
                "pending": True,
                "abnormal": False,
            })

        handover.update({
            "status": status,
            "pending": True,
            "接单状态": accept_status,
            "接单经办人": operator,
            "接单班次": roster.get("班次", ""),
            "值班记录编号": roster.get("id"),
            "有效接单确认号": acceptance["确认编号"] if confirm else "",
            "救护档案编号": str(record.get("id")),
        })
        handover["pending"] = status != "已完成"
        return True, (
            f"{operator}已接单，接单确认有效" if confirm else f"{operator}已提交接单，等待班队长确认"
        ), _accept_payload(handover, acceptance, records)


def _accept_payload(handover: dict[str, Any], acceptance: dict[str, Any],
                    records: list[dict[str, Any]]) -> dict[str, Any]:
    record = rescue_for_handover(records, handover)
    return {
        "handover": handover,
        "acceptance": acceptance,
        "rescue_record": record,
    }


def _confirm_pending(tables, handover, pending, at):
    pending.update({
        "status": "已确认",
        "pending": False,
        "确认状态": "已确认",
        "确认时间": at.strftime("%Y-%m-%d %H:%M"),
        "失效原因": "",
    })
    handover.update({
        "status": "已接单",
        "pending": True,
        "接单状态": "已确认",
        "有效接单确认号": pending.get("确认编号", ""),
        "接单经办人": pending.get("经办人", ""),
        "接单班次": pending.get("班次", ""),
    })
    record = rescue_for_handover(tables[RESCUE_MODULE], handover)
    if record is not None:
        record.update({
            "接单确认号": pending.get("确认编号", ""),
            "救护人": pending.get("经办人", ""),
            "有效标记": "是",
            "status": "待救护",
            "pending": True,
        })
    return True, "接单确认已生效", _accept_payload(handover, pending, tables[RESCUE_MODULE])


def confirm_handover(
    handover_id: int,
    *,
    operator: str,
    now: Any = None,
) -> tuple[bool, str, dict[str, Any]]:
    at = now_value(now)
    with store.edit_many([HANDOVER_MODULE, ACCEPTANCE_MODULE, RESCUE_MODULE, ROSTER_MODULE]) as tables:
        handover = next((row for row in tables[HANDOVER_MODULE] if row.get("id") == handover_id), None)
        if handover is None:
            return False, f"巡护救护移交单 {handover_id} 不存在或已归档", {}
        rows = acceptances_for(tables[ACCEPTANCE_MODULE], handover)
        pending = next(
            (row for row in rows if row.get("status") == "待确认" and not row.get("失效原因")),
            None,
        )
        if pending is None:
            valid = valid_acceptance(tables[ACCEPTANCE_MODULE], handover)
            if valid:
                return True, "接单确认已有效，无需重复确认", _accept_payload(
                    handover, valid, tables[RESCUE_MODULE])
            return False, "没有待确认的接单记录", {}
        if operator and operator not in (str(pending.get("经办人") or ""), str(handover.get("值班人") or ""), "班队长"):
            # 班队长/值班人均可确认，其它人不能代确认。
            roster = roster_for_shift(tables[ROSTER_MODULE], str(pending.get("班次") or ""))
            if roster is None or operator not in (
                str(roster.get("值班人") or ""), str(roster.get("协助人员") or "")):
                return False, "仅值班人或班队长可以确认接单", {}
        return _confirm_pending(tables, handover, pending, at)


def reassign_roster(
    *,
    roster_id: int | None = None,
    from_shift: str | None = None,
    to_shift: str,
    zone: str | None = None,
    handover_id: int | None = None,
    to_operator: str | None = None,
    minutes: int = 5,
    now: Any = None,
) -> tuple[bool, str, dict[str, Any]]:
    """改派：旧班确认未返回时把在办移交交给新班，并开出一段交接窗口。"""
    at = now_value(now)
    minutes = max(1, int(minutes or 5))
    end = at + timedelta(minutes=minutes)
    with store.edit_many([
        ROSTER_MODULE, HANDOVER_MODULE, ACCEPTANCE_MODULE, RESCUE_MODULE, ORDER_MODULE,
    ]) as tables:
        rosters = tables[ROSTER_MODULE]
        handovers = tables[HANDOVER_MODULE]
        old = None
        if roster_id is not None:
            old = next((r for r in rosters if r.get("id") == roster_id), None)
        if old is None and from_shift:
            old = roster_for_shift(rosters, from_shift)
        if old is None:
            return False, "找不到要交班的值班记录", {}
        target_zone = zone or str(old.get("责任片区") or "")
        if str(old.get("责任片区") or "") != target_zone:
            return False, f"{old.get('班次')}不在{target_zone}，不能在这片交班", {}
        new = roster_for_shift(rosters, to_shift)
        if new is not None and str(new.get("责任片区") or "") != target_zone:
            return False, f"{to_shift}不在{target_zone}责任片区，不能接管", {}

        # 先确定要改派的单，再动值班表；没有目标单就整体不做修改。
        ordered_ids = {
            order.get("handover_id") for order in tables[ORDER_MODULE]
            if order.get("status") != "已撤销"
        }
        if handover_id is not None:
            handover = next((h for h in handovers if h.get("id") == handover_id), None)
            if handover is None:
                return False, f"巡护救护移交单 {handover_id} 不存在或已归档", {}
            if handover.get("id") in ordered_ids:
                return False, "该移交已有有效出发指令，不能再改派", {
                    "from_roster": old, "to_roster": new,
                }
            if str(handover.get("责任片区") or "") != target_zone:
                return False, f"该移交不属于{target_zone}，不能由{from_shift}交班", {}
            targets = [handover]
        else:
            targets = [
                h for h in handovers
                if str(h.get("责任片区") or "") == target_zone
                and h.get("status") in ("待接单", "接单确认中", "已接单")
                and h.get("id") not in ordered_ids
            ]
        if not targets:
            return False, "没有找到需要改派的待救护移交单", {
                "from_roster": old, "to_roster": new,
            }

        if new is None:
            new = {
                "id": next_id(rosters),
                "status": "值班中",
                "pending": True,
                "abnormal": False,
                "班次": to_shift,
                "责任片区": target_zone,
                "值班人": to_operator or f"{to_shift}值班员",
                "协助人员": "",
                "值班开始": at.strftime("%Y-%m-%d %H:%M"),
                "值班结束": "",
                "交接开始": at.strftime("%Y-%m-%d %H:%M"),
                "交接结束": end.strftime("%Y-%m-%d %H:%M"),
                "值班状态": "值班中",
                "交接角色": "接班方",
                "具备出发资格": "是",
                "车辆": "",
                "备注说明": "改派时自动创建",
            }
            rosters.append(new)
        else:
            new.update({
                "status": "值班中",
                "pending": True,
                "值班状态": "值班中",
                "交接角色": "接班方",
                "交接开始": at.strftime("%Y-%m-%d %H:%M"),
                "交接结束": end.strftime("%Y-%m-%d %H:%M"),
            })
        old.update({
            "status": "交接中",
            "pending": True,
            "值班状态": "交接中",
            "交接角色": "交班方",
            "交接开始": at.strftime("%Y-%m-%d %H:%M"),
            "交接结束": end.strftime("%Y-%m-%d %H:%M"),
        })

        for handover in targets:
            handover.update({
                "责任班次": to_shift,
                "值班记录编号": new.get("id"),
                "改派时间": at.strftime("%Y-%m-%d %H:%M"),
                "交接开始": at.strftime("%Y-%m-%d %H:%M"),
                "交接结束": end.strftime("%Y-%m-%d %H:%M"),
            })
            # 旧班的接单（含尚未返回的确认）全部失效，避免旧确认迟到后仍然能开车。
            for acceptance in acceptances_for(tables[ACCEPTANCE_MODULE], handover):
                if acceptance.get("status") in ("待确认", "已确认") and str(
                        acceptance.get("班次") or "") != to_shift:
                    acceptance.update({
                        "status": "已失效",
                        "pending": False,
                        "确认状态": "已失效",
                        "失效原因": f"值班表改派{to_shift}",
                    })
            handover.update({
                "status": "待接单",
                "pending": True,
                "接单状态": "待接单",
                "有效接单确认号": "",
                "接单经办人": "",
                "接单班次": "",
                "备注说明": (
                    f"{str(handover.get('备注说明') or '')}；"
                    f"{at:%H:%M} 起由 {old.get('班次')} 向 {to_shift} 交接 {minutes} 分钟"
                ).strip("；"),
            })
            record = rescue_for_handover(tables[RESCUE_MODULE], handover)
            if record is not None:
                record.update({
                    "有效标记": "否",
                    "备注说明": (
                        f"{str(record.get('备注说明') or '')}；"
                        f"原接单因值班表改派失效，待{to_shift}重新接单"
                    ).strip("；"),
                })
        return True, (
            f"{old.get('班次')}开始向{to_shift}交班，交接窗口 {minutes} 分钟，"
            f"已改派 {len(targets)} 张移交单"
        ), {
            "from_roster": old,
            "to_roster": new,
            "handovers": targets,
            "handover_window": {
                "开始": at.strftime("%Y-%m-%d %H:%M"),
                "结束": end.strftime("%Y-%m-%d %H:%M"),
                "分钟": minutes,
            },
        }


def itinerary_for(order: dict[str, Any]) -> list[dict[str, Any]]:
    origin = str(order.get("出发地点") or "值班点")
    destination = str(order.get("目的地") or "")
    departure = str(order.get("出发时间") or "")
    return [
        {"序号": 1, "时间": departure, "地点": origin, "事项": "领取救护箱，核对出发指令"},
        {"序号": 2, "时间": departure, "地点": origin, "事项": "车辆出发，仅本班次执行"},
        {"序号": 3, "时间": "", "地点": destination, "事项": "到达 S17 现场，开始救护"},
    ]


def start_rescue(
    handover_id: int,
    *,
    operator: str,
    role: str | None = None,
    zone: str | None = None,
    shift: str | None = None,
    now: Any = None,
) -> tuple[bool, str, dict[str, Any]]:
    at = now_value(now)
    if not str(operator or "").strip():
        return False, "缺少出发经办人", {}
    with store.edit_many([
        HANDOVER_MODULE, ACCEPTANCE_MODULE, RESCUE_MODULE, ROSTER_MODULE,
        ORDER_MODULE, TASK_MODULE,
    ]) as tables:
        handovers = tables[HANDOVER_MODULE]
        handover = next((row for row in handovers if row.get("id") == handover_id), None)
        if handover is None:
            return False, f"巡护救护移交单 {handover_id} 不存在或已归档", {}
        if handover.get("status") in ("已完成", "已取消"):
            return False, f"移交单当前为{handover.get('status')}，不可开始救护", {}
        target_zone = str(handover.get("责任片区") or "")
        rosters = tables[ROSTER_MODULE]
        roster = roster_for_operator(rosters, operator, at, target_zone, shift)
        if roster is None:
            return False, f"{operator}当前不在{target_zone}值班或交接排班中，不能出发", {}
        if str(roster.get("责任片区") or "") != target_zone:
            return False, (
                f"跨区域出发被拦截：{operator}当前排班在{roster.get('责任片区')}，"
                f"不能前往{target_zone}现场"
            ), {}
        if operator_is_assistant(roster, operator, role):
            return False, "协助人员不能代替值班人开始救护", {}
        if not roster_active(roster, at, target_zone):
            return False, f"{roster.get('班次')}不在五分钟交接窗口内，不能出发", {}
        acceptance = valid_acceptance(tables[ACCEPTANCE_MODULE], handover)
        if acceptance is None or str(acceptance.get("经办人") or "") != operator:
            # 没有有效接单确认，不能开车；同时给该班留下后续任务。
            assigned = str(handover.get("责任班次") or "")
            reason = (
                f"该移交已改派{assigned}，{str(roster.get('班次') or '')}未获得有效接单确认"
                if assigned and assigned != str(roster.get("班次") or "")
                else f"未获得有效接单确认，{str(roster.get('班次') or '')}不能开始救护"
            )
            task = ensure_task(
                tables[TASK_MODULE], handover,
                shift=str(roster.get("班次") or ""),
                operator=operator,
                reason=reason,
                now=at,
            )
            return False, "只有获得有效接单确认的经办人才能通过这张移交单开始救护", {
                "departure_order": None,
                "follow_up_task": task,
                "handover": handover,
            }
        if str(handover.get("责任班次") or "") and str(roster.get("班次") or "") != str(
                handover.get("责任班次")):
            return False, f"该移交当前由{handover.get('责任班次')}办理，{roster.get('班次')}不能出发", {}
        record = rescue_for_handover(tables[RESCUE_MODULE], handover)

        existing_orders = [
            order for order in tables[ORDER_MODULE]
            if order.get("handover_id") == handover.get("id")
            and order.get("status") in VALID_ORDER_STATUSES
        ]
        if existing_orders:
            order = existing_orders[0]
            if str(order.get("出发人") or "") == operator:
                return True, "本人已有有效出发指令，无需重复出发", {
                    "departure_order": order,
                    "itinerary": itinerary_for(order),
                    "handover": handover,
                    "rescue_record": record,
                    "follow_up_tasks": [
                        t for t in tables[TASK_MODULE]
                        if t.get("handover_id") == handover.get("id")
                    ],
                }
            task = ensure_task(
                tables[TASK_MODULE], handover,
                shift=str(roster.get("班次") or ""),
                operator=operator,
                reason=f"该移交已有有效出发指令，出发人为{order.get('出发人')}",
                now=at,
            )
            return False, f"同一次移交已有有效出发指令（{order.get('指令编号')}），不能重复出发", {
                "departure_order": None,
                "existing_order": order,
                "follow_up_task": task,
                "handover": handover,
            }

        orders = tables[ORDER_MODULE]
        order = {
            "id": next_id(orders),
            "status": "有效",
            "pending": True,
            "abnormal": False,
            "指令编号": next_number(orders, "指令编号", f"CF-{at:%Y%m%d}"),
            "移交单号": handover_number(handover),
            "handover_id": handover.get("id"),
            "救护档案编号": str(record.get("id") if record else handover.get("救护档案编号") or ""),
            "班次": roster.get("班次", ""),
            "出发人": operator,
            "责任片区": target_zone,
            "出发地点": "北线值班点" if target_zone == "北线" else f"{target_zone}值班点",
            "目的地": handover.get("发现地点", ""),
            "出发时间": at.strftime("%Y-%m-%d %H:%M"),
            "车辆": roster.get("车辆", ""),
            "行程": (
                f"{'北线值班点' if target_zone == '北线' else target_zone + '值班点'}"
                f" → {handover.get('发现地点', '')}（救护对象：{handover.get('救护对象') or '受伤野生动物'}）"
            ),
            "指令状态": "有效",
            "备注说明": f"由移交单 {handover_number(handover)} 的唯一有效接单确认签发",
        }
        orders.append(order)

        handover.update({
            "status": "救护中",
            "pending": True,
            "出发指令号": order["指令编号"],
            "有效出发人": operator,
            "出发班次": roster.get("班次", ""),
            "出发时间": order["出发时间"],
            "行程": order["行程"],
        })
        if record is not None:
            record.update({
                "status": "救护中",
                "pending": True,
                "救护措施": f"已由{roster.get('班次')}出发，指令 {order['指令编号']}",
                "有效标记": "是",
            })

        # 同一责任片区、具备出发资格的另一班自动收到后续任务。
        tasks: list[dict[str, Any]] = []
        for other in rosters:
            if str(other.get("责任片区") or "") != target_zone:
                continue
            if str(other.get("值班人") or "") == operator:
                continue
            if not roster_active(other, at, target_zone):
                continue
            tasks.append(ensure_task(
                tables[TASK_MODULE], handover,
                shift=str(other.get("班次") or ""),
                operator=str(other.get("值班人") or ""),
                reason=f"{roster.get('班次')}已凭有效指令 {order['指令编号']} 出发",
                now=at,
            ))
        # 兼容交接窗口刚结束的情况：仍然给原交班班次留一条任务。
        for acceptance_row in acceptances_for(tables[ACCEPTANCE_MODULE], handover):
            if acceptance_row.get("status") == "已失效" and str(
                    acceptance_row.get("班次") or "") != str(roster.get("班次") or ""):
                tasks.append(ensure_task(
                    tables[TASK_MODULE], handover,
                    shift=str(acceptance_row.get("班次") or ""),
                    operator=str(acceptance_row.get("经办人") or ""),
                    reason=f"原接单已因改派失效，{roster.get('班次')}已出发",
                    now=at,
                ))
        deduped = {task.get("id"): task for task in tasks}
        return True, f"{operator}已获得唯一有效出发指令 {order['指令编号']}", {
            "departure_order": order,
            "itinerary": itinerary_for(order),
            "handover": handover,
            "rescue_record": record,
            "follow_up_tasks": list(deduped.values()),
        }


def create_handover_from_patrol(
    patrol_id: int,
    *,
    operator: str | None = None,
    zone: str | None = None,
    shift: str | None = None,
    overrides: dict[str, Any] | None = None,
    now: Any = None,
) -> tuple[bool, str, dict[str, Any]]:
    """巡护日志发现受伤个体后，把现场移交给责任片区。"""
    at = now_value(now)
    with store.edit_many([HANDOVER_MODULE, "patrol_record"]) as tables:
        patrols = tables["patrol_record"]
        patrol = next((row for row in patrols if row.get("id") == patrol_id), None)
        if patrol is None:
            return False, f"巡护日志 {patrol_id} 不存在或已归档", {}
        handovers = tables[HANDOVER_MODULE]
        existing = next(
            (row for row in handovers
             if str(row.get("巡护日志编号") or "") == str(patrol_id)
             and row.get("status") not in ("已取消",)),
            None,
        )
        if existing is not None:
            return True, f"巡护日志 {patrol_id} 已有移交单 {existing.get('移交单号')}", {
                "handover": existing,
            }
        target_zone = str(zone or patrol.get("责任片区") or "").strip()
        if not target_zone:
            return False, "缺少责任片区，无法移交", {}
        site = str(
            (overrides or {}).get("现场编号")
            or patrol.get("现场编号")
            or patrol.get("巡护路线")
            or f"P{patrol_id}"
        )
        # 同一现场（同一伤情）只允许一张在办移交单，避免两个巡护员各报一次。
        same_scene = next(
            (
                row for row in handovers
                if str(row.get("现场编号") or "") == site
                and str(row.get("责任片区") or "") == target_zone
                and row.get("status") not in ("已完成", "已取消")
            ),
            None,
        )
        if same_scene is not None:
            return True, f"现场 {site} 已有在办移交单 {same_scene.get('移交单号')}", {
                "handover": same_scene,
            }
        handover = {
            "id": next_id(handovers),
            "status": "待接单",
            "pending": True,
            "abnormal": False,
            "移交单号": next_number(
                handovers, "移交单号", f"YJ-{at:%Y%m%d}"),
            "现场编号": site,
            "巡护日志编号": str(patrol_id),
            "巡护路线": patrol.get("巡护路线", ""),
            "巡护人员": patrol.get("巡护人员", ""),
            "救护对象": str(patrol.get("救护对象") or "受伤野生动物"),
            "发现地点": str(patrol.get("发现地点") or patrol.get("巡护路线") or ""),
            "发现时间": str(patrol.get("发现时间") or patrol.get("巡护日期") or ""),
            "伤病情況": str(patrol.get("伤病情況") or patrol.get("发现情况") or ""),
            "责任片区": target_zone,
            "责任班次": str(shift or ""),
            "值班记录编号": "",
            "接单状态": "待接单",
            "接单经办人": "",
            "接单班次": "",
            "有效接单确认号": "",
            "救护档案编号": "",
            "出发指令号": "",
            "有效出发人": "",
            "出发班次": "",
            "出发时间": "",
            "行程": "",
            "改派时间": "",
            "交接开始": "",
            "交接结束": "",
            "备注说明": f"由巡护日志 {patrol_id} 发起，经办人 {operator or patrol.get('巡护人员') or ''}".strip(),
        }
        for field, value in (overrides or {}).items():
            if value and field in handover:
                handover[field] = value
        handovers.append(handover)
        patrol["处置措施"] = f"已移交{target_zone}（{handover['移交单号']}）"
        patrol["status"] = "需跟进"
        patrol["pending"] = True
        return True, f"已生成巡护救护移交单 {handover['移交单号']}", {
            "handover": handover,
        }


def complete_handover(
    *,
    from_shift: str,
    to_shift: str,
    zone: str | None = None,
    now: Any = None,
) -> tuple[bool, str, dict[str, Any]]:
    """交接窗口结束后合并同一片区值班记录，只保留新班在线。"""
    at = now_value(now)
    with store.edit(ROSTER_MODULE) as rosters:
        old = roster_for_shift(rosters, from_shift)
        new = roster_for_shift(rosters, to_shift)
        if old is None or new is None:
            return False, "找不到交班或接班的值班记录", {}
        if zone and str(old.get("责任片区") or "") != zone:
            return False, f"{from_shift}不在{zone}，不能合并", {}
        if str(old.get("责任片区") or "") != str(new.get("责任片区") or ""):
            return False, f"{from_shift}与{to_shift}不在同一责任片区，不能合并", {}
        old.update({
            "status": "已交班",
            "pending": False,
            "值班状态": "已交班",
            "交接角色": "",
            "具备出发资格": "否",
            "交接结束": at.strftime("%Y-%m-%d %H:%M"),
        })
        new.update({
            "status": "值班中",
            "pending": True,
            "值班状态": "值班中",
            "交接角色": "",
            "值班开始": at.strftime("%Y-%m-%d %H:%M"),
            "交接结束": at.strftime("%Y-%m-%d %H:%M"),
        })
        return True, f"{from_shift}已交班，{to_shift}单独值班", {
            "from_roster": old,
            "to_roster": new,
        }


def build_trace(handover_id: int) -> tuple[bool, str, dict[str, Any]]:
    handover = store.find(HANDOVER_MODULE, handover_id)
    if handover is None:
        return False, f"巡护救护移交单 {handover_id} 不存在或已归档", {}
    acceptances = acceptances_for(store.rows(ACCEPTANCE_MODULE), handover)
    records = store.rows(RESCUE_MODULE)
    record = rescue_for_handover(records, handover)
    orders = [
        order for order in store.rows(ORDER_MODULE)
        if order.get("handover_id") == handover.get("id")
    ]
    valid_orders = [order for order in orders if order.get("status") in VALID_ORDER_STATUSES]
    tasks = [
        task for task in store.rows(TASK_MODULE)
        if task.get("handover_id") == handover.get("id")
    ]
    return True, "移交链路已读取", {
        "handover": handover,
        "acceptances": acceptances,
        "valid_acceptance": valid_acceptance(acceptances, handover),
        "rescue_record": record,
        "departure_orders": orders,
        "valid_departure_order": valid_orders[0] if valid_orders else None,
        "valid_order_count": len(valid_orders),
        "itinerary": itinerary_for(valid_orders[0]) if valid_orders else [],
        "follow_up_tasks": tasks,
    }


def build_workbench(
    *,
    operator: str | None = None,
    role: str | None = None,
    zone: str | None = None,
    shift: str | None = None,
    now: Any = None,
) -> dict[str, Any]:
    at = now_value(now)
    rosters = store.rows(ROSTER_MODULE)
    handovers = store.rows(HANDOVER_MODULE)
    acceptances = store.rows(ACCEPTANCE_MODULE)
    orders = store.rows(ORDER_MODULE)
    tasks = store.rows(TASK_MODULE)
    records = store.rows(RESCUE_MODULE)

    my_rosters = []
    if operator:
        my_rosters = [
            roster for roster in rosters
            if operator in (
                str(roster.get("值班人") or ""),
                *[part.strip() for part in str(roster.get("协助人员") or "").replace("、", ",").split(",")],
            )
        ]
    if shift:
        my_rosters = [
            roster for roster in my_rosters
            if str(roster.get("班次") or "") == shift
        ]
    my_roster = next(
        (r for r in my_rosters if roster_active(r, at, zone)), my_rosters[0] if my_rosters else None)
    is_assistant = operator_is_assistant(my_roster, operator or "", role)

    decorated: list[dict[str, Any]] = []
    for handover in handovers:
        if zone and str(handover.get("责任片区") or "") != zone:
            continue
        assigned_shift = str(handover.get("责任班次") or "")
        can_accept = bool(
            operator
            and not is_assistant
            and handover.get("status") == "待接单"
            and my_roster is not None
            and roster_active(my_roster, at, str(handover.get("责任片区") or ""))
            and str(my_roster.get("值班人") or "") == operator
            and (not assigned_shift or str(my_roster.get("班次") or "") == assigned_shift)
            and str(handover.get("责任片区") or "") == str(my_roster.get("责任片区") or "")
        )
        valid = valid_acceptance(acceptances, handover)
        order = next(
            (o for o in orders
             if o.get("handover_id") == handover.get("id") and o.get("status") in VALID_ORDER_STATUSES),
            None,
        )
        can_start = bool(
            operator
            and not is_assistant
            and my_roster is not None
            and roster_active(my_roster, at, str(handover.get("责任片区") or ""))
            and str(my_roster.get("班次") or "") == assigned_shift
            and valid is not None
            and str(valid.get("经办人") or "") == operator
            and order is None
        )
        item = dict(handover)
        item.update({
            "可接单": can_accept,
            "可开始救护": can_start,
            "有效接单确认": valid,
            "有效出发指令": order,
        })
        decorated.append(item)
    return {
        "now": at.strftime("%Y-%m-%d %H:%M"),
        "operator": operator,
        "role": role,
        "zone": zone,
        "shift": shift,
        "operator_rosters": my_rosters,
        "active_roster": my_roster,
        "is_assistant": is_assistant,
        "can_accept_any": any(item["可接单"] for item in decorated),
        "rosters": rosters,
        "handovers": decorated,
        "acceptances": acceptances,
        "departure_orders": orders,
        "follow_up_tasks": tasks,
        "rescue_records": [
            record for record in records if record.get("来源类型") == "巡护救护移交"
        ],
    }

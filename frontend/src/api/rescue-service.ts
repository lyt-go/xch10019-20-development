/** 巡护救护移交专用接口：值班工作台、接单、改派和链路回查。 */

import { request } from './client'
import type { ActionResult, EntryRow } from '@/data/types'

export type HandoverRow = EntryRow & {
  可接单?: boolean
  可开始救护?: boolean
  有效接单确认?: Record<string, unknown> | null
  有效出发指令?: Record<string, unknown> | null
  [field: string]: unknown
}

export type RosterRow = EntryRow & {
  班次?: string
  责任片区?: string
  值班人?: string
  协助人员?: string
  值班状态?: string
  交接角色?: string
  交接开始?: string
  交接结束?: string
  具备出发资格?: string
}

export type TaskRow = EntryRow & {
  班次?: string
  经办人?: string
  任务内容?: string
  任务状态?: string
}

export type DepartureOrder = EntryRow & {
  指令编号?: string
  出发人?: string
  班次?: string
  出发时间?: string
  行程?: string
  目的地?: string
}

export type ItineraryStop = {
  序号: number
  时间?: string
  地点?: string
  事项?: string
}

export type DutyWorkbench = {
  now: string
  operator: string | null
  role: string | null
  zone: string | null
  shift: string | null
  is_assistant: boolean
  can_accept_any: boolean
  active_roster: RosterRow | null
  operator_rosters: RosterRow[]
  rosters: RosterRow[]
  handovers: HandoverRow[]
  departure_orders: DepartureOrder[]
  follow_up_tasks: TaskRow[]
}

export type HandoverTrace = {
  handover: HandoverRow
  acceptances: EntryRow[]
  valid_acceptance: EntryRow | null
  rescue_record: EntryRow | null
  departure_orders: DepartureOrder[]
  valid_departure_order: DepartureOrder | null
  valid_order_count: number
  itinerary: ItineraryStop[]
  follow_up_tasks: TaskRow[]
}

export type ActionResultDetail = ActionResult & {
  detail?: Record<string, unknown>
  entry?: EntryRow | null
}

function actorBody(actor: Actor) {
  return {
    operator: actor.operator,
    role: actor.role || undefined,
    zone: actor.zone,
    shift: actor.shift,
    now: actor.now,
  }
}

export type Actor = {
  operator: string
  role?: string
  zone?: string
  shift?: string
  now?: string
}

export async function loadDutyWorkbench(actor: Actor): Promise<DutyWorkbench> {
  const query = new URLSearchParams()
  for (const [key, value] of Object.entries(actorBody(actor))) {
    if (value) query.set(key, String(value))
  }
  const response = await request(`/api/rescue-handover/workbench?${query}`)
  if (!response.ok) throw new Error('值班工作台读取失败')
  return (await response.json()) as DutyWorkbench
}

export async function acceptHandover(
  id: number,
  actor: Actor,
  confirm = true,
): Promise<ActionResultDetail> {
  const response = await request(
    `/api/rescue-handover/${id}/accept?confirm=${confirm ? 'true' : 'false'}`,
    { method: 'POST', body: JSON.stringify(actorBody(actor)) },
  )
  return (await response.json()) as ActionResultDetail
}

export async function startRescue(id: number, actor: Actor): Promise<ActionResultDetail> {
  const response = await request(`/api/rescue-handover/${id}/start`, {
    method: 'POST',
    body: JSON.stringify(actorBody(actor)),
  })
  return (await response.json()) as ActionResultDetail
}

export async function assignHandover(
  payload: {
    from_shift: string
    to_shift: string
    zone?: string
    handover_id?: number
    minutes?: number
  },
  now?: string,
): Promise<ActionResultDetail> {
  const response = await request('/api/duty_roster/assign', {
    method: 'POST',
    body: JSON.stringify({ ...payload, now }),
  })
  return (await response.json()) as ActionResultDetail
}

export async function consolidateRoster(payload: {
  from_shift: string
  to_shift: string
  zone?: string
}): Promise<ActionResultDetail> {
  const response = await request('/api/duty_roster/consolidate', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return (await response.json()) as ActionResultDetail
}

export async function loadHandoverTrace(id: number): Promise<HandoverTrace> {
  const response = await request(`/api/rescue-handover/${id}/trace`)
  if (!response.ok) throw new Error('移交链路读取失败')
  return (await response.json()) as HandoverTrace
}

export async function handoverFromPatrol(
  patrolId: number,
  payload: { operator?: string; zone?: string; shift?: string; site?: string },
): Promise<ActionResultDetail> {
  const response = await request(`/api/patrol_record/${patrolId}/handover`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return (await response.json()) as ActionResultDetail
}

<template>
  <section class="page" data-module="rescue_duty">
    <header class="page-head">
      <div>
        <h2>救护值班工作台</h2>
        <p class="page-desc">
          按值班排班接巡护救护移交单：跨片区请求会被拦截，协助人员只能查看情况，
          同一伤情只产生一份有效救护档案，一次移交只签一张有效出发指令。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="refresh-workbench" type="button" @click="reload">
          刷新值班工作台
        </button>
      </div>
    </header>

    <form class="filter-bar" @submit.prevent="reload">
      <label class="filter-item">
        <span>经办人</span>
        <input v-model="actor.operator" data-testid="actor-operator" placeholder="值班人姓名" />
      </label>
      <label class="filter-item">
        <span>角色</span>
        <input v-model="actor.role" data-testid="actor-role" placeholder="值班人 / 协助人员" />
      </label>
      <label class="filter-item">
        <span>责任片区</span>
        <input v-model="actor.zone" data-testid="actor-zone" placeholder="北线" />
      </label>
      <label class="filter-item">
        <span>班次</span>
        <input v-model="actor.shift" data-testid="actor-shift" placeholder="北线A班" />
      </label>
      <label class="filter-item">
        <span>操作时间</span>
        <input v-model="actor.now" data-testid="actor-now" placeholder="2026-11-29 09:03" />
      </label>
      <button class="btn primary" data-testid="load-workbench" type="submit">读取工作台</button>
    </form>

    <div class="stat-row">
      <article class="stat-card">
        <span class="stat-label">当前身份</span>
        <strong class="stat-value stat-text">{{ actor.operator || '未指定' }}{{ workbench?.is_assistant ? '（协助人员）' : '' }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">值班状态</span>
        <strong class="stat-value stat-text">{{ workbench?.active_roster?.值班状态 || '无排班' }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">交接窗口</span>
        <strong class="stat-value stat-text">{{ handoverWindow }}</strong>
      </article>
      <article class="stat-card">
        <span class="stat-label">待接单</span>
        <strong class="stat-value">{{ pendingCount }}</strong>
      </article>
    </div>

    <h3 class="section-title">待救护移交单</h3>
    <div class="table-scroll"><table class="data-table">
      <thead>
        <tr>
          <th>移交单号</th><th>现场</th><th>发现地点</th><th>伤病情況</th>
          <th>责任片区</th><th>责任班次</th><th>接单状态</th><th>有效出发人</th><th>动作</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="row in workbench?.handovers || []"
          :key="String(row.id)"
          :data-testid="`handover-${row.id}`"
          :data-status="String(row.status)"
        >
          <td>{{ row.移交单号 }}</td>
          <td>{{ row.现场编号 }}</td>
          <td>{{ row.发现地点 }}</td>
          <td>{{ row.伤病情況 }}</td>
          <td>{{ row.责任片区 }}</td>
          <td>{{ row.责任班次 || '—' }}</td>
          <td>{{ row.接单状态 }}</td>
          <td>{{ row.有效出发人 || '—' }}</td>
          <td class="row-actions">
            <button
              class="link"
              type="button"
              :data-testid="`accept-${row.id}`"
              :disabled="!row.可接单"
              @click="accept(row)"
            >
              接单
            </button>
            <button
              class="link"
              type="button"
              :data-testid="`start-${row.id}`"
              :disabled="!row.可开始救护"
              @click="start(row)"
            >
              开始救护
            </button>
            <button class="link" type="button" :data-testid="`trace-${row.id}`" @click="openTrace(row)">
              回查链路
            </button>
          </td>
        </tr>
        <tr v-if="!workbench?.handovers?.length">
          <td colspan="9" class="empty-state">当前片区暂无可接的巡护救护移交单</td>
        </tr>
      </tbody>
    </table></div>

    <h3 class="section-title">五分钟交接改派</h3>
    <form class="filter-bar" @submit.prevent="assign">
      <label class="filter-item">
        <span>交班班次</span>
        <input v-model="assignForm.from_shift" data-testid="assign-from" placeholder="北线A班" />
      </label>
      <label class="filter-item">
        <span>接班班次</span>
        <input v-model="assignForm.to_shift" data-testid="assign-to" placeholder="北线B班" />
      </label>
      <label class="filter-item">
        <span>移交单号</span>
        <input v-model="assignForm.handover_number" data-testid="assign-handover" placeholder="YJ-20261129-001" />
      </label>
      <label class="filter-item">
        <span>交接分钟</span>
        <input v-model.number="assignForm.minutes" data-testid="assign-minutes" type="number" min="1" max="60" />
      </label>
      <button class="btn" data-testid="assign-submit" type="submit">按值班表改派</button>
      <button class="btn ghost" data-testid="consolidate" type="button" @click="consolidate">交接结束合并值班</button>
    </form>

    <h3 class="section-title">本班后续任务</h3>
    <div class="table-scroll"><table class="data-table">
      <thead><tr><th>任务编号</th><th>来源移交单</th><th>班次</th><th>任务内容</th><th>任务状态</th></tr></thead>
      <tbody>
        <tr v-for="task in myTasks" :key="String(task.id)" :data-testid="`task-${task.id}`">
          <td>{{ task.任务编号 }}</td>
          <td>{{ task.来源移交单 }}</td>
          <td>{{ task.班次 }}</td>
          <td>{{ task.任务内容 }}</td>
          <td>{{ task.任务状态 }}</td>
        </tr>
        <tr v-if="!myTasks.length"><td colspan="5" class="empty-state">暂无后续任务</td></tr>
      </tbody>
    </table></div>

    <div v-if="trace" class="modal-backdrop" data-testid="trace-modal">
      <div class="modal">
        <h3>移交链路 · {{ trace.handover.移交单号 }}</h3>
        <dl class="trace-list">
          <dt>移交单状态</dt><dd>{{ trace.handover.status }}</dd>
          <dt>有效接单确认</dt>
          <dd>{{ trace.valid_acceptance ? `${trace.valid_acceptance.确认编号} / ${trace.valid_acceptance.经办人}` : '无' }}</dd>
          <dt>有效出发指令</dt>
          <dd>{{ trace.valid_departure_order ? `${trace.valid_departure_order.指令编号} / ${trace.valid_departure_order.出发人}` : '无' }}</dd>
          <dt>有效指令数量</dt><dd>{{ trace.valid_order_count }}</dd>
          <dt>救护档案</dt>
          <dd>{{ trace.rescue_record ? `#${trace.rescue_record.id} / ${trace.rescue_record.救护人} / ${trace.rescue_record.status}` : '无' }}</dd>
        </dl>
        <h4>出发行程</h4>
        <ol class="trace-itinerary">
          <li v-for="stop in trace.itinerary" :key="stop.序号">
            {{ stop.时间 || '—' }} · {{ stop.地点 }} · {{ stop.事项 }}
          </li>
        </ol>
        <h4>另一班的后续任务</h4>
        <ul class="trace-tasks">
          <li v-for="task in trace.follow_up_tasks" :key="String(task.id)">
            {{ task.班次 }}（{{ task.经办人 }}）：{{ task.任务内容 }} · {{ task.任务状态 }}
          </li>
        </ul>
        <div class="page-actions">
          <button class="btn" data-testid="close-trace" type="button" @click="trace = null">关闭</button>
        </div>
      </div>
    </div>

    <footer class="page-foot">
      <span v-if="message" :class="messageOk ? '' : 'error-text'" data-testid="workbench-message">{{ message }}</span>
      <span v-else>共 {{ workbench?.handovers?.length || 0 }} 张移交单</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import { moduleMeta } from '@/api/backend-service'
import {
  acceptHandover,
  assignHandover,
  consolidateRoster,
  loadDutyWorkbench,
  loadHandoverTrace,
  startRescue,
} from '@/api/rescue-service'
import type { HandoverRow, HandoverTrace, TaskRow } from '@/api/rescue-service'
import { listEntries } from '@/api/backend-service'
import type { EntryRow } from '@/data/types'

// 页面标题和字段说明沿用模块配置，避免两处各写一份。
const meta = moduleMeta('rescue_handover')
document.title = `${meta.name} · 救护值班工作台`
const workbench = ref<Awaited<ReturnType<typeof loadDutyWorkbench>> | null>(null)
const trace = ref<HandoverTrace | null>(null)
const message = ref('')
const messageOk = ref(true)
const allTasks = ref<TaskRow[]>([])
const actor = reactive({ operator: '陈北', role: '', zone: '北线', shift: '北线A班', now: '' })
const assignForm = reactive({
  from_shift: '北线A班',
  to_shift: '北线B班',
  handover_number: 'YJ-20261129-001',
  minutes: 5,
})

const pendingCount = computed(() =>
  (workbench.value?.handovers || []).filter((row) => row.接单状态 === '待接单').length,
)
const handoverWindow = computed(() => {
  const roster = workbench.value?.active_roster
  if (!roster?.交接开始) return '—'
  return `${roster.交接开始} → ${roster.交接结束 || ''}`
})
const myTasks = computed(() =>
  allTasks.value.filter((task) => !actor.shift || task.班次 === actor.shift),
)

function actorPayload() {
  return {
    operator: actor.operator,
    role: actor.role || undefined,
    zone: actor.zone || undefined,
    shift: actor.shift || undefined,
    now: actor.now || undefined,
  }
}

function report(ok: boolean, text: string) {
  message.value = text
  messageOk.value = ok
}

async function reload() {
  message.value = ''
  try {
    workbench.value = await loadDutyWorkbench(actorPayload())
    const page = await listEntries('follow_up_task')
    allTasks.value = page.items as TaskRow[]
  } catch (error) {
    report(false, error instanceof Error ? error.message : '值班工作台读取失败')
  }
}

async function accept(row: HandoverRow) {
  try {
    const result = await acceptHandover(Number(row.id), actorPayload())
    report(result.ok, result.message)
    if (result.ok) await reload()
  } catch (error) {
    report(false, error instanceof Error ? error.message : '接单失败')
  }
}

async function start(row: HandoverRow) {
  try {
    const result = await startRescue(Number(row.id), actorPayload())
    report(result.ok, result.message)
    await reload()
  } catch (error) {
    report(false, error instanceof Error ? error.message : '开始救护失败')
  }
}

async function assign() {
  const row = (workbench.value?.handovers || []).find(
    (item) => item.移交单号 === assignForm.handover_number,
  )
  try {
    const result = await assignHandover(
      {
        from_shift: assignForm.from_shift,
        to_shift: assignForm.to_shift,
        zone: actor.zone || undefined,
        handover_id: row ? Number(row.id) : undefined,
        minutes: assignForm.minutes,
      },
      actor.now || undefined,
    )
    report(result.ok, result.message)
    if (result.ok) await reload()
  } catch (error) {
    report(false, error instanceof Error ? error.message : '改派失败')
  }
}

async function consolidate() {
  try {
    const result = await consolidateRoster({
      from_shift: assignForm.from_shift,
      to_shift: assignForm.to_shift,
      zone: actor.zone || undefined,
    })
    report(result.ok, result.message)
    if (result.ok) await reload()
  } catch (error) {
    report(false, error instanceof Error ? error.message : '合并值班失败')
  }
}

async function openTrace(row: HandoverRow) {
  try {
    trace.value = await loadHandoverTrace(Number(row.id))
  } catch (error) {
    report(false, error instanceof Error ? error.message : '移交链路读取失败')
  }
}

onMounted(reload)
</script>

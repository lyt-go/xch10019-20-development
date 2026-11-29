import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import RescueDutyView from '@/views/RescueDutyView.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    // 救护值班工作台要早于动态模块路由注册，否则会被 /:moduleKey 吃掉。
    { path: '/rescue_duty', name: 'rescue-duty', component: RescueDutyView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router

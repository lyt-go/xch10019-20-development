# 野生动物追踪与研究系统

生态学家、野外考察队员和数据分析师共同追踪野生动物活动轨迹，记录行为观测数据，分析种群迁徙规律后按研究周期汇总报告。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 物种登记 | `species_register` | 物种档案 | 物种名称、保护等级、分布区域 |
| 追踪设备 | `tracking_device` | 设备档案 | 设备编号、设备类型、佩戴对象 |
| 位置记录 | `location_record` | 位置数据 | 设备编号、经纬度、海拔高度 |
| 行为观测 | `behavior_observe` | 观测记录 | 观测对象、行为类型、起止时间 |
| 栖息地调查 | `habitat_survey` | 调查数据 | 调查区域、植被类型、水源距离 |
| 种群普查 | `population_census` | 普查记录 | 普查区域、目标物种、调查方法 |
| 迁徙路线 | `migration_track` | 迁徙路径 | 追踪个体、起点区域、途经区域 |
| 救护记录 | `rescue_record` | 救护档案 | 救护对象、发现地点、伤病情況 |
| 遗传样本 | `genetic_sample` | 样本档案 | 样本编号、来源个体、样本类型 |
| 巡护记录 | `patrol_record` | 巡护日志 | 巡护路线、巡护人员、发现情况 |
| 巡护救护移交 | `rescue_handover` | 巡护救护移交单 | 现场编号、发现地点、伤病情況、责任片区、接单状态 |
| 接单确认 | `rescue_acceptance` | 接单记录 | 确认编号、经办人、班次、确认状态 |
| 值班排班 | `duty_roster` | 值班记录 | 班次、责任片区、值班人、协助人员、交接窗口 |
| 出发指令 | `departure_order` | 出发指令 | 指令编号、移交单号、出发人、行程 |
| 后续任务 | `follow_up_task` | 后续任务 | 来源移交单、班次、任务内容 |
| 影像档案 | `photo_archive` | 影像记录 | 拍摄对象、拍摄地点、影像类型 |
| 研究成果 | `research_output` | 研究产出 | 成果标题、研究主题、作者团队 |
| 威胁评估 | `threat_assessment` | 评估报告 | 评估对象、威胁类别、威胁程度 |
| 装备管理 | `equipment_mgmt` | 装备档案 | 装备名称、装备类型、购入日期 |
| 公众宣教 | `public_education` | 宣教资料 | 资料名称、宣教主题、目标受众 |
| 合作项目 | `cooperation_project` | 项目档案 | 项目名称、合作机构、项目周期 |
| 数据分析 | `data_analysis` | 分析记录 | 分析主题、数据来源、分析方法 |
| 年度总结 | `annual_summary` | 总结报告 | 报告年份、覆盖物种、主要发现 |

## 巡护救护移交

发现受伤个体后的完整链路：

1. 巡护日志 `POST /api/patrol_record/{id}/handover` 生成巡护救护移交单，同一现场只保留一张在办单。
2. 救护员在值班工作台 `GET /api/rescue-handover/workbench?operator=&zone=&shift=` 看到本班可接单的移交单。
3. `POST /api/rescue-handover/{id}/accept` 接单，必须在移交单的责任片区内且是值班人本人；
   跨片区请求、协助人员代接都会被拦截。同一伤情只有一份有效救护档案。
4. 班队长确认未返回时，`POST /api/duty_roster/assign` 可按值班表改派并开出交接窗口，
   旧班的接单确认随之失效。
5. `POST /api/rescue-handover/{id}/start` 只有持有有效接单确认的经办人能签发出发指令；
   交接窗口内两班都在线、都具备出发资格时也只有一班能拿到有效指令，另一班收到后续任务。
6. `GET /api/rescue-handover/{id}/trace` 回查有效出发人、行程、有效指令数量和另一班的后续任务。

既有人工登记的救护档案（没有关联移交单）仍按原发现地点、时间和救护人直接开始救护。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

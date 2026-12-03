# 实验记录协作台

实验室人员协同管理实验方案、试剂配制批次和观测记录，按项目归属核对实验结论。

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
| 实验项目 | `project` | 实验项目 | 项目名称、立项日期、研究目标 |
| 实验方案 | `protocol` | 实验方案 | 方案编号、方案版本、适用范围 |
| 试剂配制 | `reagent` | 试剂配制 | 试剂名称、配制日期、批次编号 |
| 样本登记 | `sample` | 样本 | 样本编号、样本类型、采集日期 |
| 观测记录 | `observation` | 观测记录 | 观测时间、观测指标、测量数值 |
| 仪器校准 | `instrument` | 仪器校准 | 仪器名称、校准日期、校准结果 |
| 实验结论 | `conclusion` | 实验结论 | 结论编号、关联方案、结论摘要 |
| 偏差记录 | `deviation` | 偏差记录 | 偏差描述、发现时间、影响评估 |
| 温控日志 | `temperature` | 温控日志 | 记录时间、设定温度、实际温度 |
| 耗材领用 | `consumable` | 耗材领用 | 耗材名称、领用数量、领用日期 |
| 标本制作 | `specimen` | 标本制作 | 标本编号、来源样本、制作方法 |
| 培养监测 | `culture` | 培养监测 | 培养基批号、接种日期、生长状态 |
| 灭菌记录 | `sterilization` | 灭菌记录 | 灭菌方法、灭菌温度、持续时间 |
| 溶液标定 | `solution` | 溶液标定 | 溶液名称、标定日期、标定浓度 |
| 检测方法 | `method` | 检测方法 | 方法编号、方法来源、适用范围 |
| 方法验证 | `validation` | 方法验证 | 验证方法、验证参数、回收率值 |
| 废液处理 | `waste` | 废液处理 | 废液类型、产生日期、处理方式 |
| 安全巡检 | `safety` | 安全巡检 | 巡检日期、巡检区域、隐患描述 |
| 标准物质 | `reference` | 标准物质 | 物质名称、证书编号、定值日期 |
| 同行评审 | `review` | 同行评审 | 评审编号、评审意见、评审日期 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 样本谱系与标本领用交接（S11）

样本登记新增独立谱系工作台（前端路由 `/lineage`，侧边栏「样本谱系下发」，
样本登记页头部与底部台账面板均可进入），后端领域逻辑集中在
`backend/app/services/lineage.py`，显式路由在 `backend/app/routers/lineage.py`
（注册顺序先于通用资源路由，避免 `/api/lineage` 被 `/{module}` 吞掉）。

核心规则与接口：

- **同名来源分开**：两份简称同为 `S19` 的样本是两条独立 `sample` 记录，谱系按
  样本主键 / `样本编号` / `原采集号` 分组，简称只作展示与同名提示，绝不作为关联键。
- **双向清单**：
  - `GET /api/lineage`：样本分组内嵌标本 + 扁平标本清单 + `same_name_sources`；
    支持 `简称`、`原采集号`、`样本编号`、`标本编号`、`keyword` 查询参数。
  - `GET /api/lineage/samples`（样本→标本，`{items,total}`）、
    `GET /api/lineage/specimens`（标本→样本，含 `当时样本编号` 快照）。
  - 兼容别名：`GET /api/sample/lineage`、`GET /api/specimen/lineage`；
    通用列表 `GET /api/sample?原采集号=...`、`GET /api/specimen?原采集号=...` 同样可用。
- **改号留痕**：`POST /api/sample/{id}/correct-source`
  （`{新来源号, 换号原因, 操作人}`）写入 `改号记录` 与 `lineage_event`，
  事件含 `旧领件号/旧来源号/新来源号/换号原因`；`POST /api/sample/{id}/correct-box`
  更正箱号；`POST /api/specimen/{id}/renumber` 标本改号。
- **移位与去向**：`POST /api/specimen/{id}/relocate`
  （`{新位置, 新收件人, 操作人, 移位原因}`）更新位置/归属、`revision` 递增并留痕；
  `GET /api/specimen/{id}/trace` 汇总当时样本编号、改号/移位/交接历史与当前去向。
- **下发交接（幂等 + 归属冲突保护）**：`POST /api/handovers`
  （别名 `POST /api/lineage/dispatch`、`/api/lineage/handover`、`/api/handover`、
  `/api/sample/{id}/handover`），请求体：
  ```json
  {
    "idempotency_key": "客户端为同次交接生成的键（也可用 Idempotency-Key 头）",
    "operator": "林经办", "recipient": "标本制作室",
    "items": [{"specimen_id": 12, "revision": 3,
               "snapshot": {"保存位置": "柜A", "当前收件人": "…"}}]
  }
  ```
  - 只按显式 `specimen_id` 建单，绝不按样本/简称扩散到另一份标本；
  - 提交时校验 `revision`/归属指纹，选中标本在勾选后被移位/改号则整笔拒绝
    （`ok:false, code:"OWNERSHIP_CHANGED"`，附 `conflicts`），不写交接、不改状态；
  - 相同 `idempotency_key`（或 `batch_no`）重复提交，包括回包断开后的重试，
    只返回原交接记录（`deduped:true`），不重复写交接与台账事件；
  - 交接单保存每份标本「当时使用的样本编号」与来源快照，并在同一事务内更新标本状态、
    追加 `handover_dispatch` 谱系事件与样本 `台账记录`。
- **回包与签收**：`POST /api/handovers/{id}/callback` 标本制作回包（幂等）；
  `POST /api/sample/{id}/receipt` 经办人选 `签收原件` 或 `补报`，
  记录当时来源快照；`GET /api/sample/{id}/ledger` 与
  `GET /api/sample/{id}/handovers` 供样本页回查，`GET /api/handovers` 支持
  `sample_id`/`specimen_id`/`idempotency_key` 过滤。
- 统一动作入口 `POST /api/{module}/{id}/actions` 也分派谱系动作：
  样本的 `改正来源号`/`更正箱号`/`签收原件`/`补报`，标本的 `移位`/`标本改号`，
  结构化参数放在 `values` 或请求体顶层。

验收场景的可执行回归测试在 `backend/tests/test_s11_lineage.py`
（隔离临时库，覆盖同名双样本、原采集号筛选、旧领件号留痕、移位不串交、
断包重试只落一笔、归属冲突不代交、签收/补报）。

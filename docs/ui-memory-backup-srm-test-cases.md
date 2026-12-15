# 统一内存视图、Backup/CDP 与 SRM 控制台测试用例规范（含 Playwright 浏览器端到端）

**v0.1 · 2026-12-11。** 本文档覆盖新落地的三套 Web UI 与底层 API（统一内存视图与分层中心、Backup/CDP 统一时间线与 `scrutator` 文件浏览恢复、独立 SRM 容灾控制台 `/srm/*`），包含 **单元测试 / API 自动化测试 / Playwright 页面端到端测试** 三层自动化实现，显式区分 **正向功能路径（F）** 与 **异常/边界/安全守卫路径（V/P/X/E）**。

对应自动化代码与 Cairn 测试套件：
- Cairn 测试套件：`TS-FS-UI-MEM-BAK-SRM`（通过 `xvirt-autotest/tools/sync_cairn_ui_srm_cases.py` 幂等同步）
- API + E2E 编排：`xvirt-autotest/autotest/cases/stage_79_ui_memory_view.py`、`stage_83_protection_cdp.py`、`stage_84_srm_console.py`
- Playwright 页面脚本：`xvirt-autotest/tools/ui_memory_view_playwright.py`、`ui_protection_cdp_playwright.py`、`ui_srm_console_playwright.py`
- 单元/契约自测：`ferrovirt` / `legatus` / `praesidium` (`cargo test`)、`xvirt-client` (`npm test`)、`xvirt-autotest/tests/test_ui_and_protection_srm.py`

---

## 1. 统一内存视图与集群分层中心（Stage 79）

| 编号 | 类型 | 层级 | 场景与步骤 | 预期结果 | 关联需求 |
|---|---|---|---|---|---|
| `TC-MEMVIEW-F-01` | 正向 | API | 查询主机清单、根/集群/主机/VM 内存快照及 NUMA 曲线（`nodes=1`） | 主机 `memory_used_bytes > 0`（回归 `OBS-01M9HWP461`）；物理条 7 段完整；VM 返回 `memory_source`（`guest`/`host`/`none`） | REQ-RES-019, REQ-MON-001, REQ-MON-002, REQ-MON-004 |
| `TC-MEMVIEW-X-01` | 异常 | API | 请求不存在的主机/VM UUID；批量采纳传入 55 台（>50 上限）或空列表 | 不存在对象返回 404（非 500）；超 50 台返回 400/422 拒绝；空列表安全返回 | REQ-RES-019, REQ-RES-015 |
| `TC-MEMVIEW-UI-F-01` | 正向 | Playwright | 浏览器登录管理中心 → 根「内存」页签（结论条、7 段条、冷热 5 档、7 天切换、表格/图表无障碍切换）→ 主机摘要非 0 内存与「内存」页签 → VM「内存」页签（无直接 QMP `/memtier` 请求） | 页面完整渲染；零未捕获 `pageerror`；零原生 JS 弹窗；单机 `/host/memtier` 自动重定向至 `/host/memory`（回归 `OBS-01M9HWNK3N`） | REQ-RES-019, REQ-UI-001, REQ-UI-011 |
| `TC-MEMVIEW-UI-X-01` | 异常 | Playwright | 通过 `page.route` 注入：根接口 HTTP 500、主机 RPC 超时（`available: false, age_s: 42`）、VM 清单 `apply_state: "failed"` | 500 显示错误提示且导航可用；超时显示降级横幅；VM 名称显示「下发失败」徽章；零未捕获异常 | REQ-RES-019, REQ-RES-015, REQ-UI-001 |

---

## 2. Backup / CDP 统一时间线、恢复向导与文件浏览（Stage 83）

| 编号 | 类型 | 层级 | 场景与步骤 | 预期结果 | 关联需求 |
|---|---|---|---|---|---|
| `TC-PROT-F-01` | 正向+异常 | API | 列出策略含 `builtin-std-cdp`；尝试删除内置策略与提交空名称；创建自定义策略、`dry_run=1` 预览保留变更、更新并删除 | 内置策略删除被 400/403/409 拒绝；空名称被 400/422 拒绝；自定义策略 CRUD 与 `dry_run` 预览准确返回 | REQ-BAK-002 |
| `TC-PROT-F-02` | 正向+异常 | API | 立即备份、创建命名点、查询时间轴（含 `etag`）、按 `idle_gap`/`app`/`sync` 吸附解析；查询不存在备份点 | 备份点与命名点入库可见；吸附解析返回 `selectable=true`；不存在点返回 404 | REQ-BAK-001, REQ-BAK-012, REQ-BAK-013 |
| `TC-PROT-E-01` | 正向+异常 | API | 调用 `POST /api/auth/verify`（正确密码 vs 错误密码）；备份点删除预览与删除；删除后再次查询 | 正确密码返回 `verified=true` 与 `signoff_token`；错密返回 401/403；已删点再次查询返回 404 | REQ-UI-004, REQ-BAK-008 |
| `TC-PROT-X-01` | 异常 | API | 对不存在 `session_id` 调用 `list`/`seek`/`stat`，对不存在 VM 调用开文件会话 | 均返回 400/404 清晰错误，无进程崩溃或残留记录 | REQ-BAK-009 |
| `TC-PROT-UI-F-01` | 正向 | Playwright | 浏览器打开根「数据保护」总览 → 虚拟机「数据保护」页签 → 范围切换、方向键 `ArrowLeft`/`ArrowRight` 步进、吸附单选切换 | 双泳道时间轴 `.tl-grid` 正常交互，无 `pageerror` | REQ-BAK-001, REQ-BAK-012 |
| `TC-PROT-UI-X-01` | 异常 | Playwright | 通过 `page.route` 注入：点击已精简/缺口不可选区（`selectable: false` + 前后最近点）、钉住阻塞删除预览、未浏览原机覆盖恢复、打开文件浏览时 `scrutatord` 503 | 显示不可选区提示与前后点跳转按钮；未浏览强提醒门禁锁定提交；503 展示可读错误并可安全返回；零未捕获异常 | REQ-BAK-008, REQ-BAK-009, REQ-UI-004 |

---

## 3. 独立 SRM 容灾控制台 `/srm/*`（Stage 84）

| 编号 | 类型 | 层级 | 场景与步骤 | 预期结果 | 关联需求 |
|---|---|---|---|---|---|
| `TC-SRM-E-01` | 正向+异常 | API | 未携带 JWT 请求 `/srm/api/status`；鉴权后比对 `/srm/api/status` 与 `/api/dr/status`；调用 `mappings/validate`；请求非法 doc kind | 未鉴权返回 401；双代理路径站点一致；校验返回结构化 `errors`/`warnings`；非法 kind 返回 400/404 | REQ-BAK-024, REQ-BAK-025, REQ-BAK-034 |
| `TC-SRM-X-01` | 正向+异常 | API | 非受保护 VM `restore-impact`；非法字符 VM ID 查询摘要；对不存在保护组发起故障接管；查询 `rebases` | 非受保护返回 `protected: false`；非法 ID 返回 400；不存在保护组接管被拒且不改写入权 | REQ-BAK-028, REQ-BAK-031, REQ-BAK-032 |
| `TC-SRM-UI-F-01` | 正向 | Playwright | 管理中心「容灾管理」摘要卡点击「打开 SRM 控制台 →」进入 `/srm` → 验证 5 KPI、7 步传输重建条、两站时间线 `.fill-window` 旧分支泳道 → 站点解除配对 `<ConfirmDialog />` → 保护组 → 恢复计划 5 优先级看板移动 VM 与检视器 → 4 步故障接管向导（含密码重认证与旧分支选项）→ 运行记录 RTO 与签认审计 | 全 7 张设计稿核心交互跑通；零原生 `window.confirm`；零 `pageerror` | REQ-BAK-024, REQ-BAK-025, REQ-BAK-026, REQ-BAK-028, REQ-BAK-031, REQ-BAK-034 |
| `TC-SRM-UI-X-01` | 异常 | Playwright | 未登录直访 `/srm` → 重定向 `/login`；映射检查返回 NFS 目标存储阻断；计划编辑器制造 `db-1 <-> app-1` DAG 环；「高级：JSON」录入非法 JSON；对端不可达时错密重认证（401）；`/srm/api/status` 返回 503 | 重定向登录页；显示红色 `[阻断]` NFS 禁令；提示「会产生循环依赖」拒绝写入；提示「JSON 解析失败」保留原文；错密后接管提交按钮保持禁用；503 可顺畅切入「应急恢复」 | REQ-BAK-025, REQ-BAK-028, REQ-BAK-031, REQ-BAK-043, REQ-UI-004 |

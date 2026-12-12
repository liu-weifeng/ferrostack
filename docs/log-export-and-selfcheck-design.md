# 日志导出与系统自检（健康度评估及 PDF 报告）设计规范

> 版本 v0.1（2026-12-12）· 关联需求：`REQ-OPS-008`（日志导出与诊断日志包收集）、`REQ-MON-016`（系统自检、健康度评估与 PDF 报告导出）、`REQ-MON-019`（日志归档、单日 20MiB 上限与独立日志分区）、`REQ-MON-010`（系统日志查看）
> 前置文档：[logging-standard.md](logging-standard.md)、[log-retention-and-partition-design.md](log-retention-and-partition-design.md)

---

## 1. 目标概览

在 `REQ-MON-019` 统一落盘归档（独立 `/var/log` 分区、单日单文件 ≤ 20 MiB 循环覆盖、30 天按日压缩归档）的基础上，提供两项面向生产运维与排障的闭环能力：

1. **日志导出功能（`REQ-OPS-008`）**：支持在管理中心（多主机/集群）与单机控制台按主机、组件、日期范围导出实时及历史 30 天归档日志，或一键导出完整诊断日志包（`.tar.gz`），全程脱敏、流式下载并记入审计日志。
2. **系统自检与健康度 PDF 报告（`REQ-MON-016`）**：支持一键发起全局/集群/单机自检，全面采集各组件服务、主机与系统、硬件、存储、网络、虚拟机 6 大维度状态，计算客观可解释的系统健康度总分与分项评分，输出可视化自检报告及修复建议，并支持离线下载排版规范的 **PDF 格式自检报告**（及 JSON 原始报告）。

---

## 2. 日志导出设计（`REQ-OPS-008`）

### 2.1 入口与作用域
- **管理中心（Center）**：
  - 管理中心顶层 / 数据中心 / 集群 → 「运维诊断 / 日志导出」：支持勾选管理中心本机及任意多台主机打包；
  - 单台主机详情 → 「配置 / 运维 → 日志导出」：快捷导出该主机日志。
- **单机主机控制台（Standalone）**：
  - 主机仪表盘 → 「日志导出」：导出本机日志与诊断包。
- **CLI / API**：支持运维人员在 SSH 或自动化脚本中调用等价接口/命令导出。

### 2.2 导出维度与过滤条件
| 维度 | 可选项 | 说明 |
|---|---|---|
| 目标节点 | 管理中心本机 / 单台主机 / 多选主机 / 全部在线主机 | 失联主机跳过并在 `manifest.json` 标注原因，不阻断其余主机导出 |
| 日志类别 / 组件 | 全部组件，或按项勾选：自研组件（`ferrovirt`/`audit`/`legatus`/`lictor`/`fulmar`/`petrel`/`concilium`/`kestrel`/`praesidium`/`scrutator`/`cdp`/`xvirt-init`）、虚拟机日志（QEMU/swtpm，可按 VM 筛选）、系统日志（`journald`/`syslog`/`kern`/`auth`/`dpkg`/`apt`）、第三方服务（`mariadb`/`nginx`/`openvswitch`/`chrony`） | 直接复用 `REQ-MON-019` 统一路径 `/var/log/xvirt/`、`/var/log/nginx/`、`/var/log/mysql/`、`/var/log/libvirt/qemu/` 及对应 `archive/` |
| 时间范围 | 最近 1h / 24h / 7 天 / 30 天，或自定义起止日期（`YYYY-MM-DD`） | 精准选取当日活动日志（含 `.ring1`）及日期命中的 `archive/*-YYYYMMDD.log.gz` |
| 导出模式 | ① **仅日志导出**（轻量快速）；② **完整诊断包**（日志 + 脱敏配置与环境快照：版本、服务状态、网络/存储拓扑、分区与内核参数） | 输出统一 `.tar.gz`，内含 `manifest.json`（清单、SHA-256、采集耗时、跳过项） |

### 2.3 数据流、安全与稳定性约束
1. **异步任务与流式传输**：
   - 发起导出走异步任务（`POST /api/vcenter/logs/export` → 返回 `task_uuid` 与 `export_id`），任务进度实时推送至 TaskDock；
   - `ferrovirt` 并发向各目标节点 `legatus` 发起 `collect_logs` RPC；`legatus` 打包后经既有 HTTP 文件传输通道流式回传 `ferrovirt` 汇总；
   - 下载接口 `GET /api/vcenter/logs/export/{id}/download` 强制采用流式响应（`StreamBody`），不将完整归档读入内存。
2. **脱敏与禁止导出清单**：
   - 严禁打包任何私钥、证书密钥（`*.key`）、密码文件、`.env` 明文凭据、数据库密码、CHAP/IPMI 密钥、JWT secret；
   - 诊断配置快照中所有敏感键值统一替换为 `<redacted>`（与 [logging-standard.md](logging-standard.md) §2.5 一致）。
3. **空间与生命周期保护**：
   - 临时导出包存放在受限临时目录，单次导出包设大小上限（默认 512 MiB，超限按最新优先截断并在 `manifest.json` 提示）；
   - 导出成品保留 TTL（默认 2 小时）到期自动清理，同时限制并发导出任务数（如 ≤ 2），防止重复点击打满磁盘或 IO。
4. **权限与审计**：
   - 仅管理员角色可执行日志导出；
   - 每次导出与下载均写入 `ferrovirt` 独立 `audit` 通道（记录 `actor`、`source_ip`、`hosts`、`components`、`time_range`、`mode`、`size_bytes`、`result`）。

---

## 3. 系统自检与健康度评估设计（`REQ-MON-016`）

### 3.1 巡检范围与 6 大检查维度
系统自检按 6 个独立维度并发采集与评估，管理中心支持「全平台 / 数据中心 / 集群 / 单主机」范围，单机模式针对本机执行：

| 维度 | 默认权重 | 核心检查项 | 典型异常判定（`warning` / `critical`） |
|---|---:|---|---|
| **1. 各组件服务状态** | 25% | `ferrovirt`、`legatus`、`lictord`、`fulmard@*`、`petrel-*`、`conciliumd`、`kestreld`、`praesidium`、`scrutatord`、`cdplog-*`、`mariadb`、`nginx`、`openvswitch`、`systemd-journald` 的运行状态、近期异常重启次数、跨主机组件版本一致性、控制面↔主机 RPC/WS 连通性、DB/Kestrel 健康 | 关键核心服务停止/崩溃或重启风暴（`critical`）；非核心可选服务异常或跨主机版本不一致（`warning`） |
| **2. 主机与操作系统** | 15% | 主机在线与纳管状态、CPU/内存/Load 水位、根分区 `/` 与独立 `/var/log` 分区挂载及使用率、日志归档与 20MiB 规则合规（`REQ-MON-019`）、chrony 时钟偏差、TLS/mTLS 证书剩余有效期、关键内核参数与僵尸进程 | 主机失联、`/` ≥ 90% 或 `/var/log` ≥ 85%、证书已过期或 < 7 天（`critical`）；`/` ≥ 80%、`/var/log` 非独立分区或 ≥ 75%、时钟偏差 > 500ms、证书 < 30 天（`warning`） |
| **3. 硬件状态** | 15% | 物理磁盘 SMART 健康/坏道/媒体错误/NVMe 剩余寿命、物理网卡链路状态与速率、FC HBA 链路/WWN/目标状态、iSCSI 适配器会话状态、PCIe 直通设备、CPU/内存 ECC 错误、温度/风扇/电源传感器（BMC/IPMI/hwmon） | 磁盘 SMART 失败/高坏道、关键网卡/FC 链路全断、硬件严重过温/电源故障（`critical`）；磁盘预警/高磨损、单链路降级、传感器不可读（`warning`） |
| **4. 存储状态** | 20% | 各存储池（本地 Fulmar / 集群 Fulmar / Petrel 裸卷 / ZFS）在线与读写状态、容量使用率、集群存储跨主机挂载一致性、多路径 SAN 冗余路径数、Petrel 集群健康（`HEALTH_OK/WARN/ERR`、OSD up/in、PG degraded/undersized/inactive）、ZFS 池健康 | 任一存储池离线/只读、容量 ≥ 90%、Petrel `HEALTH_ERR` 或 inactive PG（`critical`）；容量 ≥ 80%、多路径退化为单路径、Petrel `HEALTH_WARN` 或个别 OSD down、集群挂载主机缺失（`warning`） |
| **5. 网络状态** | 10% | 标准/分布式虚拟交换机健康、上联物理口与 Bond 聚合冗余度、跨主机 DVS 成员与 VLAN/MTU 一致性、端口组绑定、管理网/存储网/业务网连通性、容灾站点配对通道（如已配对） | 虚拟交换机全部上联口断开、管理/存储关键网桥不可用（`critical`）；Bond 单口降级、DVS 成员主机 MTU/配置偏差、容灾通道告警（`warning`） |
| **6. 虚拟机状态** | 15% | 虚拟机总数/运行/关机/异常（`crashed`/`blocked`/失联）分布、高 CPU/高内存压力、内存分层下发失败（`apply_failed`）、Guest Tools 运行率、存储孤儿盘/缺失引用检查、备份/CDP/SRM 保护任务失败或 RPO 超标 | 存在 `crashed`/`blocked` VM 或缺失主盘、关键保护组复制中断/RPO 严重超标（`critical`）；内存分层下发失败、保护任务近期告警、高资源争用或大量运行中 VM 未装 Tools（`warning`） |

### 3.2 系统健康度评分模型
1. **单维度评分（0–100）**：
   - 每个维度起始 100 分；每条检查项输出状态 `pass`（0 扣分）、`info`（0 扣分）、`warning`（按规则扣分，同类项设封顶避免重复扣至 0）、`critical`（高权重扣分，且单维度只要存在 `critical` 项则该维度封顶 ≤ 60 分）。
2. **总健康度评分（0–100）与等级**：
   - 总分 = $\sum (\text{维度分} \times \text{维度权重})$（四舍五入取整）；
   - **阻断封顶规则**：若任一维度存在 `critical` 项，总健康度封顶 **≤ 69 分**，避免“其余 5 个维度满分掩盖 1 个严重故障”；
   - **健康等级**：
     - `90 – 100`：**健康（Healthy）**
     - `70 – 89`：**亚健康 / 需关注（Warning）**
     - `0 – 69`：**异常 / 需立即处理（Critical）**
3. **可解释输出**：
   - 报告顶层给出：总健康度分数、等级、检查项统计（通过 / 警告 / 严重 / 跳过）、扣分原因汇总及 Top 优先修复建议。

### 3.3 异步执行、持久化与 API 规划
- `POST /api/vcenter/self-check/runs`：触发异步自检任务（参数：`scope: all|datacenter|cluster|host`, `scope_id`, `categories[]`），返回 `run_id` 与 `task_uuid`；单台失联主机独立超时（如 15s）并记入主机维度 `critical` 项，不拖垮整体任务。
- `GET /api/vcenter/self-check/runs`：分页查询历史自检记录（保留最近 30 次报告，支持与上次健康度对比趋势）。
- `GET /api/vcenter/self-check/runs/{id}`：获取完整结构化报告（总健康度、6 维度评分、明细项与建议）。
- `GET /api/vcenter/self-check/runs/{id}/report.pdf`：下载 PDF 格式自检报告。
- `GET /api/vcenter/self-check/runs/{id}/report.json`：下载 JSON 原始自检数据。

### 3.4 PDF 格式自检报告规范（离线无外网依赖）
1. **技术路线（离线约束）**：
   - 严禁依赖外网字体或无头 Chromium（避免 ISO 体积暴涨数百 MB 与内存风险）；
   - 由 `ferrovirt` 后端直接生成标准 PDF（纯 Rust PDF 生成库或零外网本地工具 + 离线内嵌开源中文字体子集如 `Noto Sans CJK SC` / `WenQuanYi`），确保在完全离线、纯最小化安装环境下毫秒至秒级生成，且 Web UI / API / CLI 均可直接下载。
2. **PDF 版面与内容结构**：
   - **封面与摘要页**：平台名称与版本、管理中心/主机标识、巡检范围、执行时间与耗时、操作人、**总体健康度评分与等级徽章**、通过/警告/严重汇总卡、6 大维度得分对比表；
   - **风险与整改建议汇总**：按严重度（`critical` → `warning`）置顶列出所有异常项、受影响对象、实测指标与可执行修复建议；
   - **6 大维度详情章节**：组件服务状态表、主机资源与日志分区状态表、硬件与适配器健康表、存储池与 Petrel/多路径状态表、网络交换机与上联口状态表、虚拟机状态与保护概览表；
   - **排版质量**：中英文混排不乱码、长表格自动跨页并重复表头、统一页眉（报告标题与时间）与页脚（第 X 页 / 共 Y 页）。

### 3.5 Web UI 呈现
- **管理中心**（顶层「运维自检 / 健康巡检」入口 + 主机/集群详情快捷触发）与 **单机控制台** 均提供完整 UI：
  - 一键「开始自检」按钮 + 实时分阶段进度条；
  - 总健康度环形/评分仪表盘 + 6 维度得分卡片；
  - 异常项置顶列表（支持按维度、严重度筛选，展开查看详情与建议）；
  - 历史自检列表（展示时间、范围、健康度得分与变化箭头）；
  - 一键「下载 PDF 报告」与「导出 JSON」按钮。

# 存储池容量保护、告警确认推送、日志归档导出与系统自检测试用例

> 关联需求：`REQ-STO-035`（存储池容量阈值告警、自动暂停与分配限制）、`REQ-MON-009`（告警确认 24 小时抑制与分级重复提醒）、`REQ-MON-008`（多通道外部通知）、`REQ-MON-019`（独立日志分区、20 MiB 同日环形覆盖与 30 天归档）、`REQ-OPS-008`（多节点日志脱敏导出）、`REQ-MON-016`（六维系统健康自检与离线 PDF 报告）
> 自动化实现：`xvirt-autotest` Stage 86（`capacity_alerts`）、Stage 87（`ops_selfcheck`）、`tools/ui_ops_cluster_playwright.py`、`tests/test_packs1_to_4_e2e.py`

---

## 1. 存储池容量阈值保护（`REQ-STO-035`）

| 用例编号 | 类型 | 场景 | 预期结果 |
|---|---|---|---|
| TC-CAP-01 | 正常 | 查询存储池默认容量策略 | 返回 `mode=percent`、`warn_pct=80`、`critical_pct=90`、`auto_pause_vms=false` |
| TC-CAP-02 | 正常 | 修改阈值为百分比自定义值（如 75% / 88%）并开启超二档自动暂停 | HTTP 200 落库；列表与详情返回更新后的 `capacity_policy` |
| TC-CAP-03 | 正常 | 切换阈值为按剩余容量字节数（`mode=free_bytes`，如 200 GiB / 100 GiB） | 保存成功并按 `free_bytes` 实时计算一档/二档状态 |
| TC-CAP-04 | 异常 | 设置 `warn_pct >= critical_pct`（如 90% / 85%）或越界（0% / 105%） | HTTP 400 拒绝并给出清晰中文错误提示 |
| TC-CAP-05 | 异常 | `free_bytes` 模式下 `warn_free_bytes <= critical_free_bytes` | HTTP 400 拒绝，原策略不被破坏 |
| TC-CAP-06 | 正常 | 使用率达到一档（≥ 80% 且 < 90%） | 产生 `warning` 告警；UI 容量条变为红色；新建虚拟机/添加磁盘显示风险提示但仍允许提交 |
| TC-CAP-07 | 正常 | 使用率达到二档（≥ 90%） | 产生 `critical` 告警；UI 容量条为红色；新建虚拟机/新增磁盘/克隆/模板部署时 UI 禁用该存储池，后端直调接口亦返回 HTTP 400 拒绝 |
| TC-CAP-08 | 异常 | 存储池超阈值时为虚拟机创建内存快照 | 拒绝创建并明确提示“存储池已超容量阈值，禁止创建内存快照（内存镜像落于虚拟机目录）” |
| TC-CAP-09 | 正常 | 开启自动暂停且使用率超二档：虚拟机有数据盘落于该存储池 | 自动暂停该运行中虚拟机，记录告警与审计事件 |
| TC-CAP-10 | 正常 | 开启自动暂停且使用率超二档：虚拟机仅目录（owner）在该存储池、所有虚拟磁盘在另一健康存储池 | **不暂停**该虚拟机（仅拦截内存快照） |
| TC-CAP-11 | 正常 | 容量回落至一档阈值 - 5%（迟滞恢复） | 自动解除告警，容量条恢复正常色，恢复分配与内存快照 |
| TC-CAP-12 | UI 异常 | 存储池策略接口返回 500 时页面容错 | 显示内联错误提示，无未捕获 `pageerror` 与原生弹窗 |

---

## 2. 系统告警确认（24h 抑制）、分级推送与通知通道（`REQ-MON-009` / `REQ-MON-008`）

| 用例编号 | 类型 | 场景 | 预期结果 |
|---|---|---|---|
| TC-ALT-01 | 正常 | 确认一条活跃告警 | 状态转为 `acknowledged`，写入 `suppressed_until = now + 24h` |
| TC-ALT-02 | 正常 | 24 小时抑制期内相同 `alert_key` 再次触发 | 被静默抑制，不新建重复活跃告警、不重复推送 |
| TC-ALT-03 | 正常 | 手动点击「解除抑制」（`POST /api/alerts/{id}/unsuppress`） | 清空 `suppressed_until`，后续同一事件可立即重新告警 |
| TC-ALT-04 | 正常 | 查询默认通知策略与通道 | `critical=20 分钟`、`warning=120 分钟`、`info=120 分钟`、`ack_suppress_hours=24`；页面通道默认启用，邮件/Webhook 默认关闭，短信通道显示「暂缓支持」 |
| TC-ALT-05 | 正常 | 更新分级推送周期（如 critical=15m、warning=60m） | 保存成功，未确认严重告警按 15 分钟持续重推，低级别按 60 分钟重推 |
| TC-ALT-06 | 异常 | 提交非法周期（如 critical=0 分钟或 suppress_hours=0） | HTTP 400 拦截，拒绝保存 |
| TC-ALT-07 | 正常 | 配置邮件 SMTP（支持 `none`/`starttls`/`tls`）并保存密码 | 密码加密落盘，GET 接口脱敏为 `has_password=true`，绝不回显明文密码 |
| TC-ALT-08 | 正常 | 配置 Webhook 通道并附带签名密钥 | 请求头携带 `X-Ferrostack-Signature`（HMAC/SHA-256），投递记录写入 `alert_notify_log` |
| TC-ALT-09 | 异常 | 尝试启用短信通道（`PUT /api/alerts/channels/sms` `enabled=true`） | HTTP 400 拒绝并提示“短信推送暂缓支持”；UI 开关保持禁用态 |
| TC-ALT-10 | 异常 | SMTP 不可达或 Webhook 500 失败 | 最多重试 3 次，失败原因记入 `alert_notify_log`，不阻塞告警主循环 |

---

## 3. 日志独立分区、20 MiB 环形覆盖、30 天归档与多节点导出（`REQ-MON-019` / `REQ-OPS-008`）

| 用例编号 | 类型 | 场景 | 预期结果 |
|---|---|---|---|
| TC-LOG-01 | 正常 | 新装节点分区方案（Lycan） | 创建独立 `/var/log`（ext4，标签 `xvirt-log`，`nosuid,nodev,noexec`），按磁盘容量自适应 2G/10G/20G |
| TC-LOG-02 | 正常 | 单日单日志文件写入超过 20 MiB | `xvirt-log-guard` 按 `2 × 10 MiB` 环形轮转覆盖当日 `.ring1`，不撑爆 `/var/log` 且不删除历史归档 |
| TC-LOG-03 | 正常 | 每日 00:05 定时归档（`xvirt-log-archive`） | 合并当日 `.ring1` 与活跃日志为 `.gz` 归档，严格保留 30 天并自动清理 >30 天归档 |
| TC-LOG-04 | 正常 | 系统日志、MariaDB、NGINX 同等受控 | journald `SystemMaxUse ≤ 20%`、rsyslog 10 MiB `$outchannel`、MariaDB/NGINX 纳入 20 MiB 环形与 30 天归档 |
| TC-LOG-05 | 正常 | `/var/log` 使用率达 75% / 85% / 95% 水位保护 | 依次触发日志清理、提前收缩 journal 与紧急告警，不影响根分区 `/` |
| TC-LOG-06 | 正常 | 创建多节点日志导出任务并下载归档 | 异步生成标准 `.tar` 包（含 `manifest.json` 与 SHA-256 校验头），成功流式下载 |
| TC-LOG-07 | 正常 | 导出日志脱敏校验 | 日志中的 `password=`、`token=`、Bearer 凭据与 PEM 私钥自动替换为 `[REDACTED ...]` |
| TC-LOG-08 | 异常 | 导出参数非法（`since > until` 或时间跨度超 31 天） | HTTP 400 拒绝并提示合法范围 |
| TC-LOG-09 | 异常 | 下载未完成或不存在的导出任务 | 未完成返回 HTTP 400，不存在返回 HTTP 404 |

---

## 4. 系统健康自检与离线 PDF 报告（`REQ-MON-016`）

| 用例编号 | 类型 | 场景 | 预期结果 |
|---|---|---|---|
| TC-CHK-01 | 正常 | 触发全量系统自检（`POST /api/ops/self-check/run`） | 覆盖组件、主机、虚拟机、存储、网络、硬件 6 个维度，权重 25/15/15/20/10/15，输出综合健康分（0-100）与等级 |
| TC-CHK-02 | 正常 | 存在严重故障项时评分封顶 | 综合分强制 ≤ 69 且等级为 `critical` |
| TC-CHK-03 | 正常 | 仅存在警告项时评分封顶 | 综合分强制 ≤ 89 且等级为 `warning` |
| TC-CHK-04 | 正常 | 下载离线 PDF 格式自检报告（`GET /api/ops/self-check/{id}/pdf`） | 无需外部网络/浏览器；响应 `Content-Type: application/pdf`，以 `%PDF-1.4` 开头、含 `%%EOF`、包含中文标题与六维评分表 |
| TC-CHK-05 | 正常 | 历史记录持久化（保留最近 30 次） | `GET /api/ops/self-check` 按倒序返回历史摘要，详情可复查与再次下载 PDF |
| TC-CHK-06 | 异常 | 查询或下载不存在的自检报告 ID | 返回 HTTP 404 |
| TC-CHK-07 | UI 正常 | 管理中心 → 配置 → 系统自检 & 日志导出端到端 | 点击「开始自检」渲染健康横幅、六维评分与问题清单，点击「下载 PDF 报告」触发有效下载，无控制台报错 |

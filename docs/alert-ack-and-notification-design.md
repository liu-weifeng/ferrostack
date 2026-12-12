# 系统告警确认、24 小时同事件抑制与分级持续推送设计

> 版本 v0.1（2026-12-12）· 关联需求：`REQ-MON-009`（告警确认与静默）、`REQ-MON-008`（告警通知渠道）、`REQ-MON-018`（企业微信/钉钉/短信，短信暂缓支持）、`REQ-MON-006`/`REQ-MON-007`（告警规则与预置告警）、`REQ-STO-035`（存储池容量两档告警）

---

## 1. 背景与现状缺口

当前 `ferrovirt/src/service/alert.rs` 虽然具备基础的 `active / acknowledged / resolved` 状态字段与确认接口，但存在三处核心缺口：
1. **确认后无法抑制重复告警**：`alert::raise()` 仅查询 `WHERE alert_key=? AND status='active'`；用户点击「确认」把告警置为 `acknowledged` 后，下一轮规则评估（约 60 秒后）会立即为同一 `alert_key` 重新插入一条新的 `active` 告警，确认流于形式。
2. **缺少未确认告警的分级持续提醒与可配置推送周期**：首次升起后缺乏按严重级别（严重崩溃 vs 更低级别）的周期重推调度，既可能遗漏长时间未处理的严重故障，也无法由用户自定义推送频次。
3. **缺少外部通知渠道与默认策略闭环**：尚未实现可开关的邮件（SMTP）推送、发送日志与失败重试，也缺少短信渠道的扩展抽象预留。

---

## 2. 告警确认与 24 小时同事件抑制机制（`REQ-MON-009`）

### 2.1 状态模型与抑制有效期
在 `alert` 表扩展字段（向后兼容自动迁移）：
- `suppressed_until DATETIME(6) NULL`：确认后的同事件静默截止时间；
- `last_notified_at DATETIME(6) NULL`：最近一次推送通知时间；
- `notify_count INT NOT NULL DEFAULT 0`：累计推送次数；
- `ack_note VARCHAR(512) NULL`：可选确认备注（记录处理说明）。

### 2.2 手动确认行为（单条 / 批量）
1. 用户在管理中心或单机控制台点击「确认」（或「批量确认」），标记知晓该告警：
   - 更新 `status = 'acknowledged'`、`acked_by = <user>`、`acked_at = NOW(6)`、`suppressed_until = NOW(6) + INTERVAL 24 HOUR`（默认 **1 天 / 24 小时**）；
   - 立即停止该告警的后续周期推送，并通过 WebSocket 广播 `alert.acknowledged` 刷新所有在线客户端未读角标与列表；
   - 写入 `audit` 审计日志（记录确认人、来源 IP、告警 UUID/Key 与备注）。
2. **24 小时内同事件抑制规则（核心不变量）**：
   - `alert::raise()` 收到同 `alert_key` 的事件时：
     1. 若存在 `status = 'active'` 行：刷新 `occur_count + 1`、`last_seen_at`、最新文案（不直接触发无节制推送，推送统一由分级调度器按周期控制）；
     2. 否则，若存在同一 `alert_key` 且 `status = 'acknowledged' AND suppressed_until > NOW(6)` 的记录：**命中 24 小时抑制窗口**，**不新建 `active` 告警、不触发页面弹窗与邮件推送**，仅在原确认记录上静默累加 `occur_count` 与刷新 `last_seen_at` 留存排障轨迹；
     3. 若 24 小时抑制期已过（`suppressed_until <= NOW(6)`），且故障事件再次上报或持续存在：自动升起新的 `active` 告警并立即恢复首次推送与后续周期推送。
   - **不同级别事件互不误屏蔽**：如存储池 80% 警告（`ds_cap_warn:<uuid>`）与 90% 严重（`ds_cap_crit:<uuid>`）具有不同 `alert_key`，确认了警告不会屏蔽后续升级为严重崩溃的新事件。
   - **手动提前解除抑制**：在「已确认 / 历史告警」列表中展示静默剩余时长，支持管理员点击「取消抑制 / 重新关注」将 `suppressed_until` 置空，下次检测立即恢复告警。

---

## 3. 未确认告警的分级持续推送策略（`REQ-MON-009`）

### 3.1 默认推送周期（按严重级别区分）
| 告警级别 | 对应 `severity` | 首次触发 | 未确认持续推送默认周期 | 用户可配置范围 |
|---|---|---|---|---|
| 严重 / 崩溃级 | `critical` | 立即推送 | **每 20 分钟一次** | `5 ~ 1440` 分钟（默认 `20`） |
| 更低级别（警告） | `warning` | 立即推送 | **每 2 小时（120 分钟）一次** | `10 ~ 1440` 分钟（默认 `120`） |
| 更低级别（提示） | `info` | 立即推送（页面） | **每 2 小时（120 分钟）一次**（支持单独设为关闭重推） | `0`（不重推）或 `10 ~ 1440` 分钟（默认 `120`） |

- 配置持久化表 `alert_notification_policy`（单行全局配置，由管理员修改）：
  - `critical_repeat_minutes INT NOT NULL DEFAULT 20`
  - `warning_repeat_minutes INT NOT NULL DEFAULT 120`
  - `info_repeat_minutes INT NOT NULL DEFAULT 120`
  - `ack_suppress_hours INT NOT NULL DEFAULT 24`（默认 24 小时 / 1 天）
  - `notify_on_resolve TINYINT(1) NOT NULL DEFAULT 1`（故障自动恢复时是否发送恢复通知）
- **统一频次单一事实来源**：页面提醒推送（WS `alert.reminder`）与所有已启用的外部推送渠道（邮件、Webhook 及未来短信）严格共享同一份 `alert_notification_policy` 与调度状态（`last_notified_at`），绝不出现页面和邮件各算一套周期。

### 3.2 后台推送调度器（`alert_dispatcher`）
- 在 `ferrovirt` 后台每 30 秒扫描一次 `status = 'active'` 的未确认告警：
  - **首次推送**：`last_notified_at IS NULL` → 立即分发至页面（WS）及所有满足级别条件的已启用外部渠道，置 `last_notified_at = NOW(6)`、`notify_count = 1`；
  - **周期重推**：`NOW(6) >= last_notified_at + INTERVAL repeat_minutes MINUTE` → 再次推送（标题/正文标注「持续告警第 N 次提醒」与首次发生时间、持续时长），更新 `last_notified_at = NOW(6)`、`notify_count = notify_count + 1`；
  - **已确认（`acknowledged`）或已恢复（`resolved`）**：立即停止一切周期推送；若由 `active` 翻转为 `resolved` 且开启 `notify_on_resolve`，发送一次恢复通知。

---

## 4. 通知渠道管理（`REQ-MON-008` & `REQ-MON-018`）

### 4.1 渠道总览与默认行为
| 渠道 | 默认状态 | 1.0 支持度 | 说明 |
|---|---|---|---|
| **页面展示与实时推送（Web UI / WS）** | **默认开启（始终生效）** | 完整支持 | 告警中心、顶部铃铛角标、未确认告警列表及按分级周期触发页面提醒；未启用任何外部渠道时**默认仅在页面展示** |
| **邮件推送（SMTP）** | 默认关闭（管理员配置并开启） | 完整支持 | 支持配置 SMTP 主机、端口、加密模式（`none`/`starttls`/`tls`）、认证账号与密码、发件人、多收件人、触发最低级别（全部 / `warning+` / 仅 `critical`）；支持「发送测试邮件」验证连通性 |
| **Webhook（HTTP POST）** | 默认关闭（管理员配置并开启） | 完整支持（兼容既有 AC-1） | 保留标准 JSON Webhook 回调能力，复用同一分级频次与重试日志引擎 |
| **短信推送（SMS）** | **禁用（暂缓支持）** | 架构预留，暂缓实现（归口 `REQ-MON-018`） | 后端渠道 Trait/表结构预留 `channel_type = 'sms'` 扩展点；前端渠道列表中以置灰状态明确标注「短信推送（暂缓支持）」，不阻塞 1.0 交付 |

### 4.2 离线构建安全与凭据保护
- **SMTP 实现**：优先使用 `ferrovirt` 既有 `tokio` + `rustls` 实现零新增外网依赖的纯 Rust SMTP 客户端（支持 `PLAIN`/`LOGIN`、STARTTLS、SMTPS 465 及 UTF-8 Base64 编码中文主题与正文），100% 满足离线 CI 构建要求。
- **凭据安全**：
  - SMTP 密码 / Webhook Secret 落库加密存储（复用平台密钥体系），`GET` 接口永不回传明文密码（仅返回 `has_password: true`）；
  - 发送错误日志严禁打印密码或认证头；
  - 修改通知渠道或推送周期仅限管理员，且强制写入 `audit` 审计日志。
- **失败重试与发送历史（`alert_notify_log`）**：
  - 单次外部发送失败（网络抖动/SMTP 临时 4xx）自动指数退避重试（最多 3 次，如 10s / 30s / 60s），不阻塞告警评估主循环；
  - 每次发送结果（成功/失败、耗时、错误摘要、目标渠道、告警 UUID）落库留存（自动保留最近 30 天或最近 5000 条），支持在 Web 端查看发送记录。

---

## 5. API 与 Web UI 规划

### 5.1 控制面接口
- `POST /api/vcenter/alerts/{uuid}/ack`：确认单条告警（可选 `note`），写入 `suppressed_until = NOW() + 24h`。
- `POST /api/vcenter/alerts/ack-all`：批量确认活动告警（支持按 `severity` 过滤），统一写入 24h 抑制期。
- `POST /api/vcenter/alerts/{uuid}/unsuppress`：提前解除 24h 抑制。
- `GET / PUT /api/vcenter/alerts/policy`：读取与修改分级推送周期（默认 `critical=20min`, `warning=120min`, `info=120min`, `ack_suppress_hours=24`, `notify_on_resolve`）。
- `GET / PUT /api/vcenter/alerts/channels`：管理通知渠道（邮件 SMTP、Webhook、预留短信占位状态）。
- `POST /api/vcenter/alerts/channels/{type}/test`：发送测试通知并即时返回诊断结果。
- `GET /api/vcenter/alerts/notify-logs`：分页查询外部通知发送历史与失败原因。

### 5.2 前端交互（管理中心 & 单机控制台）
- **活动告警列表**：展示级别徽章、对象、标题、首次发生时间、已持续时长、已提醒次数，支持单条「确认（24h 内不再告警）」与「全部确认」。
- **历史/已确认告警**：展示确认人、确认时间、静默截止时间（如「距解除抑制还剩 21h」），并提供「解除抑制」操作。
- **告警通知设置页**：
  - 「推送周期配置」卡片：明确列出严重/崩溃告警（默认 20 分钟）、警告/更低级别告警（默认 2 小时）、确认静默时长（默认 24 小时），修改即生效；
  - 「推送渠道」卡片：展示「页面告警（默认开启）」、「邮件推送（SMTP 开关 + 配置表单 + 测试发送）」、「Webhook（开关 + 配置）」、「短信推送（暂缓支持，不可启用）」；
  - 「发送记录」子页签：查看邮件/Webhook 推送成功与失败详情。

# 核心控制面与通信演进专项审计报告（`ferrovirt` / `hyper-agent` / `xvirt-tools`）

版本：v1.2（2026-11-30 再勘误：v1.1 依据修复复核报告把 `compute_client.rs` 改成“仍被引用”，那是复核报告的错误。`host_sync.rs:21` 只有一行未使用的 import，ferrovirt CI 首次编译（JOB-01M8N96G9ZCGP48H0KKTY91HHH）也报了 unused import，`compute_client.rs` 确为死模块，恢复 v1.0 的结论。v1.1 对 `EVO-03`/`EVO-06`/`EVO-11` 与 `SYS-57`/`SYS-50`/`SYS-40` 重叠的标注保留）

范围：针对直接决定平台体验与持续高效演进的核心主干——**`ferrovirt`（L2 控制面）**、**`hyper-agent`（L3 主机代理）**、以及两者经 `lictor` 到 **`xvirt-tools`（L5 Guest 代理）** 的全链路交互——做深度演进能力审计。

依据：[整体架构基线与原则](system-architecture.md)（总则）、[架构审计计划](audit-plan.md)，以及三个组件的 `docs/ARCHITECTURE.md`。本文与 P1（`SYS-*`）、P2（`CTL-*`）、P4（`OT-*`）报告互补：对本次演进专项梳理的问题赋予编号 `EVO-01` 至 `EVO-22`（其中 `EVO-03`、`EVO-06`、`EVO-11` 与已建单的 `SYS-57`、`SYS-50`、`SYS-40` 存在部分重叠，已在第 3 节逐条显式标注关联关系）。

---

## 1. 评审总结论（按 6 个核心问题）

| 评审维度 | 综合评级 | 一句话结论 |
|---|---|---|
| **1. 代码结构是否清晰** | **差（`ferrovirt` / `hyper-agent`） / 良（`xvirt-tools`）** | `ferrovirt` 4 个巨石文件占全仓 29% 代码、8 条 service 循环依赖、94% SQL 散落业务层、`repository.rs` 几乎架空；`hyper-agent` 有 >8,000 行（~22%）从 `lictor` 拆分残留的死代码、69.3% 模块与 `lictor` 重名重复、`setup.cfg` 漏包漏入口。`xvirt-tools` 分层清晰零第三方依赖，但 `handlers/sys` 有 `runtime.GOOS` 分支违背 T-1 |
| **2. 是否有标准的 API 扩展规范** | **部分有形、缺乏约束** | `ferrovirt` 缺少强类型 DTO（49 个 entity 别名 `serde_json::Value`）、响应信封 4 种形态并存、44 处手工 `TaskManager::new`；`hyper-agent` 无入参 Schema 校验、178 个 `@action` 存在 **8 种返回形态**（其中 3 类把失败误报成 `code=0` 成功）；`xvirt-tools` 注册模式简洁，但 Windows 端无条件注册并广播 6 个未实现 RPC |
| **3. 任务管理（进度 / 返回码 / 取消）是否统一完善** | **否（严重断层）** | **进度全链路断裂**（`hyper-agent` 推进度、`ferrovirt` 在 `zmq.rs:218` 静默丢弃，`TaskManager` 只有 `0 → 0 → 100`）；**错误码退化为 `0/1` 与 HTTP `400`**（全链路无统一错误码表，`GET /api/cis/tasks` 甚至丢掉 `code` 字段）；**任务取消完全不可用且存在误报成功隐患**（`ferrovirt` 无取消 API，`hyper-agent` 仅能取消微秒级 `PENDING` 却无条件回 `ack`，`ferrovirt` 又把 `ack` 解析的 `canceled` 当 `Ok()` 返回）；无重启恢复、无对象锁强制、94% 任务丢 `user_id` |
| **4. 是否有冗余与不受控的代码流程** | **严重存在** | 死通道 `:5571` 永久空转、死模块 `compute_client.rs`（`host_sync.rs:21` 只剩一行未使用的 import）、23 个 HTTP 501 桩路由、`hyper-agent` 47 个无调用方 action 与 >8,000 行死代码；`ferrovirt` 7 处无界 channel、18 处无追踪 `tokio::spawn`、219 处 `let _ =`（含 `FOREIGN_KEY_CHECKS=0` 泄漏与 `EditUndo` 长占连接池）；`hyper-agent` `ResourcePlanCollector._evict_stale()` 异常被吞导致已删 VM 永久内存泄漏、空闲 62 次 OS fork/分钟、107 处无超时子进程 |
| **5. `ferrovirt` ↔ `hyper-agent` 交互是否健壮** | **否（高危缺陷集中）** | ZMQ 存在**空闲 5 秒发送卡顿**（`zmq.rs:247-288` 先阻塞收 5 秒再发，短超时调用未发先超时）、**按帧重置超时**（总时长无界）、缺 `LINGER/IMMEDIATE/HEARTBEAT`（重连回放过期破坏指令）、`type="error"` 挂死等待者、每台受管主机建 3 个 `zmq::Context` 耗 **~9 个 OS 线程**；`hyper-agent` 侧 `recv_multipart` 解包与非 dict JSON 在 `try` 外可直接打崩进程，且 `LictorClient` 遇 `lictor` 不可达挂死 30 分钟并重生成 `operation_id` 切断追踪链 |
| **6. 与 `xvirt-tools` 通信是否健壮** | **否（存在启动 DoS 与数据面风险）** | `lictor` 启动时同步串行扫描全部 VM 通道（20 台未装工具 VM 卡启动 200 秒，**1 台畸形 guest 帧直接让 `lictor` 启动崩溃**）；`lictor` 读缓冲默认 64 KiB 而 guest 发 1 MiB；`DeadlineMS` 两端均为死代码；guest 26 处 `exec.Command` 0 处超时、`readLoop` 退出死锁、`metrics.tick` 每 5 秒跨 3 跳广播到全部前端浏览器且无流控可挤占 ZMQ `SNDHWM=1024`；CBT 快照异常绕过 `fs.thaw` 致 guest 永久冻结 |

---

## 2. 六大维度逐项深审与代码证据

### 2.1 代码结构清晰度

#### A. `ferrovirt`（95 个 `.rs` 文件，36,857 行）
- **目录扁平、职责失衡**：前 12 个文件占全仓 47.7%（17,577 行），4 个文件超 1500 行上限：`storage_net.rs`（4,450 行，横跨 7 个子域）、`vm_create.rs`（2,408 行）、`vm_update.rs`（2,001 行）、`host_sync.rs`（1,724 行）。
- **分层被实质击穿**：
  - `src/node_zmq.rs:294`（传输层）反向 `use crate::controller::internal as cli`；`src/error.rs:8` 与 `src/zmq.rs:27` 双向互引。
  - `src/service/` 存在 **8 条已核实循环依赖**（`event↔resource_plan`、`storage_net↔dvs_member`、`vm_create↔vm_mac`、`vm_create↔vm_template`、`vm_template↔write`、`host_sync→vm_sriov→host_bond→host_sync`、`vm_create→vm_template→vm_update→vm_create`、`vm_template→vm_update→vm_autostart→write→vm_template`）。
  - 全仓 847 处 `sqlx::query*` 中，797 处（94.1%）在 `service/`、30 处（3.5%）在 `controller/`（`internal.rs` 占 26 处且兼做文件写入和 `Command::new("hostname")`），`repository.rs` 仅 18 处（2.1%，且 `HostRepo` / `SystemInfoRepo` / 35 个 `placeholders` 全是死代码）。
  - `src/constant.rs:14-22` 的 `HostStatus` 枚举 `SCREAMING_SNAKE_CASE` 与 MariaDB 实际小写 `ENUM` 冲突，未被使用。
  - 表结构无迁移版本控制：启动时在 `main.rs:64-143` 顺序执行 19 个 `ensure_schema()`。

#### B. `hyper-agent`（112 个非 `__init__` 模块，37,373 行）
- **历史拆分残留严重**：与 `lictor` 有 **73 个同名模块（25,910 行，占比 69.3%）**，其中 38 个逐字节一致、23 个相似度 ≥85%。
- **>8,000 行运行时死代码**：
  - 完全不可达（10 模块，4,905 行）：`vm/snapshot.py`（1,644 行）、`vm/save_header.py`（204）、`support/qemubmp.py`（197）、`xvirt_tools_client/*`（1,042）、`network/network_util.py`（968）、`monitor/event_router.py`（200）、`support/disk_util.py`（81）、`host/host.py`（69）。
  - 仅被 `vm/guest.py` 死方法传递引用（~4,227 行）：`vm/guest.py` 中 1,418/2,384 行是废弃 QMP/启动代码，拖着 `monitor/{manager,qmp,event_waiter}.py`（1,055）、`support/qemu_command.py`（1,377）、`support/tpm.py`（189）、`support/cbt.py`（188）；每次 `delete_vm` 在 `vm/guest.py:806` 调用未初始化的 `manager_sync.detach(uuid)` 必然抛异常记 warning。
- **打包配置缺陷（`setup.cfg`）**：漏掉 `hyper_agent.support.petrel` 包（`setup.cfg:27-41`）、漏掉 `xvirt-resource-plan` CLI 入口（`xvirt-resource-plan.service:12` 引用但 `setup.cfg:48-52` 未定义）、漏声明运行时依赖 `lxml` / `pycryptodome` / `libnbd`（`setup.cfg:43-46`）。

#### C. `xvirt-tools`（3,461 行 Go，零第三方依赖）
- 整体结构是三者中最干净的：`cmd → transport → rpc → handlers → platform`（按 `_linux.go` / `_windows.go` 构建标签隔离）。
- 仅两处结构偏差：`handlers/sys/sys.go:72` 与 `handlers/sys/customize.go:84,107` 在 `handlers/` 内直接判断 `runtime.GOOS == "linux"`（违反规则 T-1）；文档 `CLAUDE.md:134-141` 只写了 3 个 RPC，`ARCHITECTURE.md:107` 误写为 18 个，实际注册为 **16 个 RPC + 1 个事件**。

---

### 2.2 API 扩展规范评估

| 维度 | `ferrovirt` | `hyper-agent` | `xvirt-tools` |
|---|---|---|---|
| **注册方式** | Axum `Router<SharedState>`，各资源子路由在 `controller.rs` 合并 | `@action("name")` + `ControllerMetaclass`，`shell.py:34-47` 注册 12 个 controller，**同名后覆盖前无冲突告警**（`operation.py:119-127`） | `r.Register("op", fn)`，**重名直接 `panic` 防冲突**（`router.go:41-43`），`hello.capabilities` 自动汇出 |
| **入参契约** | `entity.rs` 49 个别名 `Value`；`dto.rs` 普遍 `#[serde(flatten)] extra: Value`；service 内靠手工 `osd/i64v/s` 拆包 | **零统一校验层**：混用裸 `params["k"]`（抛 `KeyError`）、`ValueError`、返回 `(1, None, msg)` 或 `False` | 各 handler 自行 `json.Unmarshal` 到强类型 struct，缺参返回 `E_BAD_ARGS`（规范清晰） |
| **响应信封** | 4 种并存：`VcenterResponse { value }`、裸 JSON（`/api/task`、`/api/sys/info`、`/api/account/*`）、纯文本 JWT（`/api/auth/login`）、`204 No Content` | **8 种返回形态**，其中 3 类把失败误报为 `code=0, status="success"`：`delete_vm` 返回 `{"errors":[...]}`（`vm/guest.py:794-935`）、`delete_port`/`configure_bridge` 隐式返回 `None`（`controller/network.py:193-224`）、`join_center` 尾逗号返回 1-tuple `(False,)`（`controller/host.py:73`） | 统一 `proto.Resp { ok, result, error }` |
| **跨端对齐** | `xvirt-client` 调用的 `guest/storage`、`guest/ssh-key`、`guest/ssh-key/generate` 在 `ferrovirt` 为 404；`guest/network`、`guest/password`、`guest/metrics-history` 为 501 | 178 个 `@action` 中 **47 个在 `ferrovirt` 无任何调用方**（含多处已知坏接口如 `configure_bridge` 少传 1 个必参必然 `TypeError`） | Windows 无条件注册并通告 6 个未实现 RPC（`os.shutdown`/`reboot`/`fs.freeze`/`ssh.*`/`storage.topology`/`metrics` 仅核数） |

---

### 2.3 任务管理全链路深审（分发 / 进度 / 返回码 / 取消）

#### A. 任务分发与状态机缺口
```text
ferrovirt TaskManager::create ──► DB task(status='queue', progress=0) + WS task.update(queue, 0)
        │
        ▼ TaskManager::run (untracked tokio::spawn × 2)
        ├── mark("running", 0) ──► 若 DB 失败直接 return：任务永久卡死在 "queue"！（task_manager.rs:286-288）
        ├── worker() ──► dispatch::agent_on ──► ZMQ DEALER:5556 ──► hyper-agent ROUTER:5556
        │                                                            ├── OperationScheduler.submit_operation（无幂等、无冲突锁）
        │                                                            ├── _scheduler_loop 立即翻 RUNNING（PENDING 窗口微秒级）
        │                                                            └── ThreadPoolExecutor(1024) 同步执行
        │                                                                  └── 若转 lictor：LictorClient 新建 uuid4() oid（切断追踪链）
        └── let _ = mark(status, 100, code, msg) ──► 吞掉 DB 错误：任务永久卡死在 "running"！（task_manager.rs:310）
```
- **无重启自愈**：`TaskManager` 不持有内存任务表，启动时不扫描 `status IN ('queue','running')`（`SYS-21`）。
- **对象锁形同虚设**：`task_object.lock_mode`（`None`/`Shared`/`Exclusive`）落库后从不校验，`TaskObjectRepo::find_active_holding`（`repository.rs:242`）无任何调用方。
- **用户审计归属缺失**：~47 处建任务点中仅 `resource_plan.rs` 的 3 处传入 `UserPrincipal`，其余 ~44 处传 `None`，导致 `task.user_id` 为 `NULL`、WS 跳过 `/user/queue/tasks` 仅走全局 `/topic/tasks`。
- **历史表无限膨胀 + N+1 放大**：`GET /api/cis/tasks`（`controller/cis.rs:31-46`）全表无 `LIMIT` 扫描后再逐条查 `task_object`（N+1），且从未清理历史行（与 `mgmt.rs:176` 声称 `task.history.max=200` 矛盾）。

#### B. 任务进度（端到端断链）
1. `lictor` 与 `hyper-agent` 已建好中间进度通路：`lictor_client.py:117-128` 转发 `lictor` 进度 → `operation.py:238-242`（注意 `future.result()` **无超时**）→ `OperationServer._send` 经 `:5556` 发 `update_operation(progress, message)`。
2. **在 `ferrovirt` 入口处被彻底丢弃**：`ferrovirt/src/zmq.rs:218` 注释明写 `// 非终态、非错误：继续等`，所有中间进度帧被丢弃；`TaskManager`（`task_manager.rs:197-313`）根本没有公开 `update_progress()` 方法。结果全系统任务进度只有 `0 → 0 → 100`。
3. 副作用：`ferrovirt` 每次下发 `_task_objects`（`task_manager.rs:136`），`hyper-agent` 随每帧原样回传 `objects`（`operation.py:86`），但 `ferrovirt` 的 `OperationUpdate` 结构体（`zmq.rs:33-54`）漏了 `objects` 字段导致反序列化直接丢弃。

#### C. 任务返回码与错误码机制（无统一标准、跨层失真）
- **四层各说各话**：
  - **`xvirt-tools`**：有较好的 `E_*` 枚举理念，但代码多出 4 个协议未登记码（`E_FREEZE`/`E_THAW`/`E_NO_MEDIA`/`E_UPGRADE`），`RetryAfterMS` 从未填充。
  - **`lictor`**：`controller/xvirt_tools.py:113-124` 把结构化错误压扁成字符串 `"E_xxx: msg"`；**未单独捕获 `TimeoutError`**，Python 3.11+ 下 `str(TimeoutError()) == ""` 变成 **`"E_INTERNAL: "`** 而不是 `E_TIMEOUT`；`KeyError` 带 Python 单引号且无 `E_*` 前缀。
  - **`hyper-agent`**：`Operation.code` 只有 `0`（成功）和 `1`（失败），异常全部折叠为 `code=1, error=str(exc)`，丢失异常类型与是否可重试语义。
  - **`ferrovirt`**：
    - 同步接口：`AppError::Operation` **一律映射 HTTP `400 Bad Request`**（`error.rs:113-116`），下游内部故障/不支持/断连全被标成客户端参数错误；相反 `write.rs:700-782, 810-836` 把一切 agent 错误改写成 HTTP `503 AgentDown` 且硬编码 `127.0.0.1`；`node_zmq.rs:559-567` 只识别 `UNAUTHORIZED`，把 `NOT_FOUND`/`INTERNAL` 全部压成 `AppError::Operation`（HTTP 400）。
    - 异步任务：`TaskManager::run`（`task_manager.rs:295-308`）把所有 `AppError` 统一抹平为 `code = Some(1)` + 4000 字节截断文本；`GET /api/cis/tasks`（`controller/cis.rs:68-80`）更是**漏掉了 `code` 字段**（与 WS 帧和 `/api/task` 不一致）。

#### D. 任务取消（完全缺位 + 协议致命陷阱）
- **`ferrovirt`**：无任何 cancel REST 接口、无 `CancellationToken`/`AbortHandle`、从不向 `hyper-agent` 发 `cancel_operation`；`vm_autostart.rs:115` 和 `vm_template.rs:479` 的轮询终态列表也不认 `"canceled"`。
- **`hyper-agent`**：`cancel_operation`（`operation.py:174-180`）仅对 `PENDING` 生效（但入队微秒级即翻 `RUNNING`），`OperationStatus.CANCELING` 为死代码；**更危险的是 `operation_server.py:349` 无论操作是否真被取消（哪怕正在运行或不存在）都无条件回复 `{"type":"ack","operation_id":id}`**；且 `LictorClient` 无取消转发、Python worker 线程与子进程也无取消信号。
- **叠加致命 Bug（`EVO-01`）**：`ferrovirt/src/zmq.rs:320-329` 收到 `ack` 会合成 `OperationUpdate { status: Some("canceled"), code: None }`，而 `zmq.rs:201-202` 判定失败的条件是 `status == Some("failed") || code.map(|c| c != 0).unwrap_or(false)`——对 `status="canceled", code=None` 判定为 **`false`，直接按 `Ok()`（操作成功）返回！** 一旦将来启用取消，会引发灾难性误判。

---

### 2.4 冗余与不受控代码流程清单

| 类别 | `ferrovirt` | `hyper-agent` | `xvirt-tools` / `lictor` |
|---|---|---|---|
| **死代码 / 双轨残留** | `:5571` PUB 线程全角色自启且 `std::mem::forget` 每 2s 空转（`main.rs:197-203`）；`NodeEventSubscriber`、`HostRepo`/`SystemInfoRepo`、23 个 501 桩路由；死模块 `compute_client.rs`（187 行，`service/host_sync.rs:21` 只剩一行未使用的 import）；HTTP `/api/internal/*` 与 ZMQ `:5570` 双轨并存 | >8,000 行死代码（10 个不可达模块 + `vm/guest.py` 1,418 行）；47 个无调用方 action；`api` 明文凭据文件 | `hyper-agent/xvirt_tools_client/` 整体冗余副本；`proto.Req.DeadlineMS`、`RespError.RetryAfterMS` 死字段 |
| **无界增长 / 内存泄漏** | 7 处 `mpsc::unbounded_channel`；`AgentClient/NodeClient.waiters` 无 Drop guard；`aegis::tickets()` 无 TTL 清理；`state_reconcile` 两个 streak map 只增不减；`StompHub` 空 key 不清理且 `UNSUBSCRIBE` 头错用 `destination` 而非 `id`（`websocket.rs:340-344`） | `OperationScheduler.operations` 永不淘汰（每 60s 存一份完整 `get_host_info`）；**`ResourcePlanCollector._evict_stale()` 调 `dict(labels)` 抛 `ValueError` 被 `except: pass` 吞掉，已删 VM 永久泄漏并每 30s 推 kestrel**（`resource_plan.py:450-455`）；`Pusher._objs`、`placement.cooldown`、`_DEV_CACHE`、`nbd_export` 只增不减；`/var/log/lrm.log` 无轮转 DEBUG 记明文密码 | `lictor` `OperationScheduler.operations` 永不淘汰（`memtier` 每分钟新增 `24M` 条泄漏对象）；`xvirt-tools` 每请求无上限起 goroutine；`awaitHello` 超时可能泄漏读 goroutine |
| **不受控并发 / 阻塞 / 资源锁死** | 18 处无追踪 `tokio::spawn`；`GET /guest/info` 无 singleflight 防击穿（`vm_guest_info.rs:178,197`）；**`EditUndo`/`RowUndo` 跨 ZMQ 占住 MySQL 连接最长 3600s，32 并发即打死全站连接池**（`vm_edit_undo.rs:50-105`）；**`FOREIGN_KEY_CHECKS=0` 遇 `?` 提前返回污染连接池**（`host_admin.rs:568-578`、`host_sync.rs:1594-1597`）；async 线程直接调阻塞 `Command::new("hostname")` 和 `std::fs` | `ThreadPoolExecutor(1024)` 只扩不缩；HTTP `:5557` 每连接一线程无上限；107 处无超时子进程、`utils/process.py` 默认 `shell=True, timeout=None`；`nbd_export.py:102-151` 泄漏 `stderr=PIPE` 且遗留 `<defunct>` 僵尸进程；`cbt_bitmap.py:429-480` 死 `_recv_json()` 后调无超时 `s.recv(65536)`；`placement-controller` 关闭自动放置时仍每 30s 扫全机 `numa_maps` 且与 `kestrel-sink` 无锁竞争 `health_sampler` | `xvirt-tools` 26 处 `exec.Command`、0 处 `CommandContext`；`metrics_linux.go:128-180` 对 NFS/FUSE 调 `Statfs` 可令采集线程永久 D 态挂死；`lictor` 启动及每 5s 串行扫通道（10s/无工具 VM） |

---

### 2.5 `ferrovirt` ↔ `hyper-agent` 交互健壮性深审

1. **空闲 5 秒发送卡顿（`EVO-02`，高危体验杀手）**：`ferrovirt/src/zmq.rs:247-288` 工作线程循环先 `rx_send.try_recv()` 一次，随后立刻阻塞在 `socket.recv_multipart(0)`（`RCVTIMEO=5000ms`）。连接空闲时，任意新发命令会被堵在内存队列最多 **5 秒**才上线路；`NodeClient`（`node_zmq.rs:429-455`）同理卡顿最多 **2 秒**。这直接导致 5 秒超时的 `stop_console_proxy` / `get_host_info` **还没发出就已超时**，10–13 秒短调用白白损失近一半预算。
2. **按帧重置超时导致总超时失效（`EVO-03`）**：`ferrovirt/src/zmq.rs:159-187` 把 `tokio::time::timeout(d, rx.recv())` 写在 `loop` 内，每次收到中间 `update_operation` 都把计时器重设为 `d`，使单次调用没有总截止时间（wall-clock deadline）。
3. **ZMQ Socket 选项严重缺失**：
   - `AgentClient`（`zmq.rs:95-99`）未设 `LINGER=0`（删主机/退出可卡死 `zmq_ctx_term`）、未设 `IMMEDIATE=1`（`CTL-F01`：主机断连期间超时请求滞留队列，重连后延迟投递破坏性命令）、无 `HEARTBEAT_*` / `TCP_KEEPALIVE` / `RECONNECT_IVL_MAX`。
   - `hyper-agent` ROUTER `:5556`（`operation_server.py:96-97`）未设任何保活、水位、最大消息长度与认证。
4. **单帧畸形包远程打崩 `hyper-agent`**：`operation_server.py:357` 的 3 帧解包（`CTL-L09` / D-3）和 L360–366 的非 dict JSON（`[]`/`null` → `AttributeError`）都在 `try` 之外，直接终止守护进程。
5. **`type="error"` 挂死调用方 + 无幂等 `operation_id`**：`hyper-agent` 错误帧不带 `operation_id`，`ferrovirt/src/zmq.rs:334-336` 仅打 `warn` 不唤醒等待者；重复 `operation_id` 在 `hyper-agent` 会覆盖并并发重跑（`operation.py:166`）。
6. **`hyper-agent` ↔ `lictor` 30 分钟挂死与链路断裂**：`lictor_client.py:40,72-89` 每次新建短命 TCP DEALER（无连接复用、`TIME_WAIT` 抖动），`lictor` 宕机或重启时死等到 `1800s`；同时另造 `uuid4()` 覆盖原 `operation_id`，彻底割断 `ferrovirt → hyper-agent → lictor` 的任务关联。
7. **多机 `force-stop` 文件 IPC 架构失效**：`concilium_client.py:64-90` 写本机 `/run/xvirt/force-stop/<uuid>` 给 RA 读，但多节点集群里 `conciliumd` 在 VM 所在节点跑 RA，跨机调用时标记根本不可见。
8. **`node_zmq` 串行阻塞与并发凭据竞争**：`node_zmq.rs:165` 用单线程 Tokio 运行时串行跑 `handle_one_cmd`（`op_sync_vms` 每 VM 13 条 SQL 易超 30s 并队头阻塞）；`NodeClientInner` 把 `auth_token`/`auth_basic` 存在共享可变字段里并发覆写（`host_admin.rs:188,282,341`）。
9. **文件传输 `:5557` 边界缺口**：`datastore_upload.rs:91` 忽略 `settings.agent.file_port`、每次新建无读超时的 `reqwest::Client`、`main.rs:242` 全局 16 GiB 限流覆盖了 `datastore_upload.rs:19` 的 2 TiB 声明；下载端点仍为 501；`file_transfer.py:266` 在 `overwrite=True` 时遇提前错误删掉原文件（`CTL-A02`）。

---

### 2.6 与 `xvirt-tools` 全链路通信健壮性深审

完整四跳链路：`ferrovirt` → `hyper-agent` → `lictor (xvirt_tools_client)` → QEMU `virtio-serial` → `xvirt-tools (Go)`。

1. **启动期同步串行扫描 DoS（`EVO-12`，严重）**：
   - `lictor/lictor/operation_server.py:132` 在 `OperationServer.start()` 里**先同步 `await scan_and_reconcile()` 再启动 ZMQ 收包循环**。
   - 每台 VM 都配了 `xvirt-tools.0` socket，未装工具的 VM `connect` 成功但干等 `HELLO_TIMEOUT = 10s`（`client.py:63`）。20 台未装工具 VM 就让 `lictor` 启动卡死 **200 秒**，期间整台宿主机所有 VM 管理失灵。
   - 若其中 1 台恶意/故障 guest 发非 UTF-8、非对象 JSON、`capabilities: 1` 或 >64 KiB 帧，异常直接逃出 `connect()`（不关 FD）并**直接中止 `lictor` 启动**；运行期则每 5 秒中断扫描并永久饿死排在后面的 VM + 每 5 秒泄漏 1 个 FD（补充深化 `OT-T02`/`OT-T04`）。
2. **帧大小上限不对称（64 KiB vs 1 MiB）**：`lictor/lictor/xvirt_tools_client/client.py:137-139` 调 `asyncio.open_unix_connection` 未传 `limit=MAX_FRAME_BYTES`，L268–270 注释误以为 `readuntil(b"\n")` 绕过了 64 KiB 限制，实则大响应（如 `storage.topology`）必抛 `LimitOverrunError` 断连（`OT-T11`）。
3. **超时与取消全线落空**：`proto.Req.DeadlineMS` 宿主机从不发送、guest 端从不读取；guest 16 个 handler 全部丢弃 `ctx`、26 处 `exec.Command` 全无超时；`lictor` RPC 超时后不发取消、guest 继续跑完回过期帧；`lictor/lictor/controller/xvirt_tools.py:121-123` 未捕 `TimeoutError`，把超时误报为 `"E_INTERNAL: "`（`EVO-13`）。
4. **Guest 端 `readLoop` 退出死锁与退避不复位**：`conn.go:85-86,198-216` 在 `session.run()` 里先等 `readLoop` 退出，返回到 `RunLoop` 才 `dev.Close()`，导致 pong 超时或 `SIGTERM` 时 `readLoop` 永久卡在字符设备读上（`OT-T01` 同类架构风险，`xvirt-tools` D-1 已核实）；且退避时间达 30 秒后永不复位（`conn.go:72-95`）。
5. **冻结安全再发现一条现行漏洞（`EVO-14`）**：除 `OT-T01`（guest 进程重启丢冻结状态）与 `OT-T13`（40s RPC 超时 vs 60s 自动解冻竞态）外，`lictor/lictor/vm/snapshot.py:1262-1294` 中若 CBT 阶段抛 `SnapshotError`，会调 QMP `cont` 后直接 `raise`，**绕过 L1369 的 `try...finally` `_quiesce_thaw()`**，使 guest 文件系统冻结到自动超时或卡死！
6. **`metrics.tick` 5 秒事件风暴放大（`EVO-15`）**：guest 每 5 秒推 `metrics.tick` → `lictor` 不限速进共享 `PUB :5561 (SNDHWM=1024)` → `hyper-agent` 消费后仍原样转发到 `PUB :5558 (SNDHWM=1024)` → `ferrovirt` 不入库却把每一帧克隆并广播到 WebSocket `/topic/vm`（`event.rs:93-102`），而所有前端订阅者都丢弃它！100 台 VM 时每秒产生 20 × 浏览器数 的无效 WS 帧，且单台恶意 guest 可刷爆 `SNDHWM=1024` 挤掉正常 VM 状态事件（`OT-T03`）。
7. **生命周期与安全边界漏洞**：`lictor` `delete_vm` 漏调 `xvirt_tools_client.detach`（`lictor/lictor/vm/guest.py:391-395`，`EVO-16`）；`xvirt-tools` 存在只读 `tools.media` 副作用挂载泄漏（`toolsmedia_linux.go:19-71`，`EVO-17`）、`ssh_linux.go` 符号链接本地提权（`OT-T06`）、无验签 root/SYSTEM 自升级（`OT-T07`）、Windows `os.shutdown` 静默吞错阻断 ACPI 兜底（`OT-T05`）、`XVIRT_TOOLS_PROTOCOL.md:362` 仍错误宣称两端同信任域。

---

## 3. 本次专项审计发现总表（`EVO-01` 至 `EVO-22`，含与 P1–P4 的交叉关联标注）

> 注：与 P1（`SYS-*`）、P2（`CTL-*`）、P4（`OT-*`）完全重合的条目已在上文引用原编号；下表汇总 `EVO-01` 至 `EVO-22`，其中与既有 `SYS-*` 单存在范围重叠的条目（`EVO-03` ↔ `SYS-57`、`EVO-06` ↔ `SYS-50`、`EVO-11` ↔ `SYS-40`）已在发现说明中显式标注。

| 编号 | 级别 | 组件 | 发现 | 违反 | 代码证据 |
|---|---|---|---|---|---|
| EVO-01 | **A0** | ferrovirt + hyper-agent | `cancel_operation` 双重致命陷阱：`hyper-agent` 对正在运行的操作也无条件回 `ack`；`ferrovirt` 把 `ack` 合成 `status="canceled", code=None`，而 `zmq.rs:201-202` 判定 `failed \|\| code!=0` 为假，**把已取消/未取消操作当 `Ok()` 成功返回** | R-C3、R-F5 | `ferrovirt/src/zmq.rs:201-202,320-329`；`hyper-agent/hyper_agent/operation_server.py:334-350` |
| EVO-02 | **A1** | ferrovirt | ZMQ 工作线程空闲发送卡顿最多 **5 秒**（`NodeClient` 最多 **2 秒**）：循环仅 `try_recv` 一次即阻塞在 `RCVTIMEO=5000ms` 的 `recv_multipart` 上，导致 5s 短超时调用未发出就超时、交互延迟骤增 | R-C3、R-R1 | `ferrovirt/src/zmq.rs:98,247-288`；`ferrovirt/src/node_zmq.rs:413,429-455` |
| EVO-03 | **A1** | ferrovirt | （与 `SYS-57` 部分重叠并扩展进度/取消侧）`AgentClient::execute` 把 `tokio::time::timeout` 放在接收 `loop` 内部，每次收到中间进度/状态帧就重置计时器，单次调用无总超时上界；同时丢弃全部非终态进度帧且 `OperationUpdate` 丢失 `objects` | R-C3、R-C1 | `ferrovirt/src/zmq.rs:33-54,159-187,218` |
| EVO-04 | **A1** | ferrovirt | `EditUndo` / `RowUndo` 跨 ZMQ 远程调用长期独占 MySQL 连接池连接（最长 3600s 镜像导入），连接池上限 32，并发编辑即可打死全站 API 与 `TaskManager::mark` | R-R2、R-F3 | `ferrovirt/src/service/vm_edit_undo.rs:50-105`；`row_undo.rs:10-62`；`vm_update.rs:89-91,1837` |
| EVO-05 | **A0** | ferrovirt | `SET FOREIGN_KEY_CHECKS = 0` 后若中间 SQL 遇 `?` 报错返回，跳过 `SET FOREIGN_KEY_CHECKS = 1`（且该恢复语句用 `let _ =` 忽略），将禁用外键检查的连接永久归还连接池 | F-6、F-7 | `ferrovirt/src/service/host_admin.rs:568-578`；`ferrovirt/src/service/host_sync.rs:1594-1597` |
| EVO-06 | **A1** | ferrovirt | （与 `SYS-50` 部分重叠）每台受管主机独立建 3 个 `zmq::Context`（`AgentClient`/`AgentEventSubscriber`/`NodeClient`），耗 **~9 个 OS 线程/主机**（100 主机 ≈ 900 线程）；全角色另起 2 个隐藏 Tokio runtime 与死 `:5571` PUB 线程（`std::mem::forget` 每 2s 空转） | R-R2、F-9 | `ferrovirt/src/zmq.rs:95,242,453,482`；`node_zmq.rs:165,366,411`；`main.rs:197-203` |
| EVO-07 | **A1** | ferrovirt | `hyper-agent` 返回 `type="error"`（不带 `operation_id`）时，`ferrovirt` 仅记 `warn` 不唤醒等待者，调用方必挂到全超时；`AgentClient` 缺 `LINGER=0` 删主机或退出可卡死 `zmq_ctx_term`；`waiters` 缺 Drop guard 遇异步取消永久泄漏 | R-C3、F-10 | `ferrovirt/src/zmq.rs:95-99,140,221,334-336`；`node_zmq.rs:530-555` |
| EVO-08 | **A1** | ferrovirt | `STOMP UNSUBSCRIBE` 按 `"destination"` 而非 STOMP 1.2 `"id"` 查表，客户端取消订阅静默失效；`aegis::tickets()` 无过期清理、泄漏 `qemu-nbd`；`GET /guest/info` 超过 60s 无 singleflight 并发击穿 3 路 `xvt_exec` | F-10、R-R2 | `ferrovirt/src/websocket.rs:340-344`；`service/aegis.rs:43-46,477-506`；`service/vm_guest_info.rs:178,197` |
| EVO-09 | **A1** | hyper-agent | `ResourcePlanCollector._evict_stale()` 对字符串元组 key 调 `dict(labels)` 必抛 `ValueError`，被 `except Exception: pass` 静默吞掉；**每台已停/已删 VM 的 ~16 个指标永久泄漏内存且每 30s 持续推送 kestrel** | A-9、A-11 | `hyper-agent/hyper_agent/metrics_exporter/collectors/resource_plan.py:338-339,443-455`；`registry.py:47` |
| EVO-10 | **A1** | hyper-agent | 非 dict JSON（`[]`/`null`）经 `:5556` 在 `try` 外触发 `AttributeError` 远程打崩进程；转发到 `lictor` 时 `LictorClient` 重新生成 `uuid4()` 切断 `operation_id` 追踪与取消链；`operation_callback` 调 `future.result()` 无超时 | A-12、R-C3 | `hyper-agent/hyper_agent/operation_server.py:360-366`；`lictor_client.py:67`；`operation.py:238-242` |
| EVO-11 | **A1** | hyper-agent | （凭据打日志部分与 `SYS-40` 重叠，另含 `nbd_export`/`cbt_bitmap` 泄漏与阻塞）生产代码明文凭据写日志（`/var/log/lrm.log` 为 DEBUG 级且打印完整 ZMQ 原始载荷，记录 `change_password` 口令与 iSCSI CHAP 密钥）；`nbd_export.py` 泄漏 `stderr=PIPE` FD 并遗留 `<defunct>` 僵尸 `qemu-nbd`；`cbt_bitmap.py` `_qsd_qmp` 调无超时 `s.recv(65536)` | 安全基线、A-9 | `hyper-agent/hyper_agent/support/logger.py:3-6`；`operation_server.py:358`；`nbd_export.py:102-151`；`cbt_bitmap.py:429-480` |
| EVO-12 | **A0** | lictor | `OperationServer.start()` 在开始接 ZMQ 请求前同步 `await scan_and_reconcile()`：20 台无工具 VM 卡启动 **200 秒**，**单台 guest 发畸形帧（非 UTF-8/非对象 JSON/>64KiB）直接导致 `lictor` 启动崩溃**，且运行期每 5 秒泄漏 1 个 FD | R-F3、OT-T02 | `lictor/lictor/operation_server.py:132,228-237`；`xvirt_tools_client/client.py:137-151,185-192`；`manager.py:206-223` |
| EVO-13 | **A1** | lictor | `controller/xvirt_tools.py` 未捕获 `asyncio.TimeoutError`，落入 `except Exception` 返回 `"E_INTERNAL: "`（Python 3.11+ 空消息）而非 `E_TIMEOUT`；`KeyError` 返回带单引号裸串；`ferrovirt` 再将全部 `Operation` 错误压为 HTTP 400 | R-C5 | `lictor/lictor/controller/xvirt_tools.py:113-124`；`ferrovirt/src/error.rs:113-116` |
| EVO-14 | **A0** | lictor | 静默快照中若 CBT 阶段（`_cbt_phase1_add_new` / `_cbt_phase2_export_remove`）抛 `SnapshotError`，代码调 QMP `cont` 后直接 `raise`，**绕过下游 `try...finally` 中的 `_quiesce_thaw()`**，导致 guest 文件系统保持冻结 | R-F1、T-4 | `lictor/lictor/vm/snapshot.py:1262-1294,1369` |
| EVO-15 | **A1** | ferrovirt + hyper-agent | `vm.guest.metrics`（每 VM 每 5 秒）经 `lictor:5561` → `hyper-agent:5558` → `ferrovirt` 后**不入库却原样广播到 WebSocket `/topic/vm` 给所有浏览器**（前端全部忽略），100 VM 即每秒放大 20×浏览器数 无效帧并放大 `SNDHWM=1024` 丢包风险 | R-R1、R-R2 | `hyper-agent/hyper_agent/operation_server.py:218-229`；`ferrovirt/src/service/event.rs:93-102` |
| EVO-16 | **A2** | lictor | `delete_vm` 注释要求清理 QMP 与 `xvirt-tools` 残留连接，实际只调 `monitor.detach` 未调 `xvirt_tools_client.detach`；显式 `detach()` 又置 `_closed=True` 抑制 `publish_disconnect` 事件 | R-F4 | `lictor/lictor/vm/guest.py:391-395`；`lictor/lictor/xvirt_tools_client/client.py:421,454` |
| EVO-17 | **A1** | xvirt-tools | `FindToolsMedia()` 在只读 RPC `tools.media` 或已安装提前返回时仍将 ISO 挂载到 `/run/xvirt-tools-media` 且从不卸载，泄漏挂载点并使后续 `tools.upgrade` 失去 `--umount` 清理；`metrics_linux.go` `skipFSType` 漏掉 NFS/CIFS/FUSE 导致挂死 NFS 永久卡死采集 goroutine | R-F4、T-8 | `xvirt-tools/internal/platform/toolsmedia_linux.go:19-71`；`handlers/tools/tools.go:24,36-38`；`platform/metrics_linux.go:128-180` |
| EVO-18 | **A2** | hyper-agent | `get_host_info` 单次调用触发 **36 次无超时 OS fork**（`get_hardware_info` 与 `get_host_code` 各重复执行 2 次，含 8 次 `sh -c`）；且 `hostid.encode_info` 用随机 IV 导致 `gen_hostid()` 每次返回不同的随机 MD5 | R-R3、R-F2 | `hyper-agent/hyper_agent/support/host_util.py:565-624`；`support/hostid.py:18,27-40,63,94` |
| EVO-19 | **A2** | hyper-agent | `placement-controller` 在 `auto_placement.enabled=False` 时仍每 30s 扫全机 `/proc/<pid>/numa_maps` 与所有 QEMU 线程，且与 `kestrel-sink` 无锁竞争 `health_sampler`；`memtier-controller` 每 5s 重写磁盘 `/var/lib/xvirt/memtier-write-budget.json`（即使预算为 0）并每分钟向 `lictor` 泄漏 `24M` 个 `Operation` | R-R1、R-R4 | `hyper-agent/hyper_agent/support/resource_plan/placement.py:995,1123-1160,1244`；`memtier/write_budget.py:40,203`；`memtier/controller.py:295,324` |
| EVO-20 | **A2** | hyper-agent | `setup.cfg` 漏打 `xvirt-resource-plan` CLI 入口（systemd 单元引用报错）并漏声明 `lxml`/`pycryptodome`/`libnbd`；`controller/network.py:223` `configure_bridge` 4 参数调 5 参数函数必抛 `TypeError`；`concilium_client.py:64-90` 本地文件标记 `force-stop` 在多节点集群失效 | R-M1、R-L4 | `hyper-agent/setup.cfg:27-52`；`controller/network.py:213-224`；`concilium_client.py:64-90` |
| EVO-21 | **A2** | ferrovirt | `GET /api/cis/tasks` 响应省略 `code` 字段（与 WS 帧和 `/api/task` 不一致）；`write.rs:700-782,810-836` 把所有 agent 失败改写成 HTTP 503 `AgentDown` 且硬编码 `127.0.0.1`；`node_zmq` `NodeClientInner` 并发共享可变 `auth_token/auth_basic` 存在凭据竞争；`backfill_machine_id` 每 60s 重复调 `host_identity` | R-C5、R-M1 | `ferrovirt/src/controller/cis.rs:68-80`；`service/write.rs:700-782,810-836`；`node_zmq.rs:403-404`；`host_manager.rs:133,227` |
| EVO-22 | **A2** | ferrovirt + xvirt-tools | `ferrovirt` 缺少 `xvirt-client` 已调用的 3 个 guest 端点（404）且 3 个端点为 501（`net.apply`/`set_password`/`metrics-history`）；`xvirt-tools` `handlers/sys` 直接判 `runtime.GOOS` 违背 T-1，`metrics` `Sampler` 存在初始化数据竞争与 `Bavail > Blocks` 无符号下溢 | R-M1、T-1 | `ferrovirt/src/controller/vcenter/vm.rs:70-88,439-462`；`xvirt-tools/internal/handlers/sys/{sys.go:72,customize.go:84,107}`；`metrics.go:47-53`；`metrics_linux.go:167-168` |

---

## 4. 统一目标演进架构规范（已落入三份 `docs/DEVELOPMENT.md`）

为保障系统能够长期、低摩擦地高效演进，本次已同步制定并写入三个组件的开发文档（[ferrovirt/docs/DEVELOPMENT.md](../../ferrovirt/docs/DEVELOPMENT.md)、[hyper-agent/docs/DEVELOPMENT.md](../../hyper-agent/docs/DEVELOPMENT.md)、[xvirt-tools/docs/DEVELOPMENT.md](../../xvirt-tools/docs/DEVELOPMENT.md)）：

1. **统一跨层错误码规范（`E_<DOMAIN>_<REASON>`）**：
   - 建立全系统唯一错误码语义表（`E_BAD_ARGS`、`E_NOT_FOUND`、`E_CONFLICT`、`E_UNSUPPORTED`、`E_TIMEOUT`、`E_CANCELED`、`E_AGENT_DOWN`、`E_DISCONNECTED`、`E_BUSY`、`E_DENIED`、`E_FREEZE_FAILED`、`E_UPGRADE_FAILED`、`E_INTERNAL`）。
   - `xvirt-tools` → `lictor` → `hyper-agent` → `ferrovirt` 全链路结构化透传 `error_code`、`message`、`retryable`、`detail`，彻底告别"全部折叠成 `code=1` + HTTP 400"。
2. **统一任务进度、取消与生命周期规范**：
   - `ferrovirt` `TaskManager` 暴露 `TaskContext`（`report_progress(pct, phase, msg)` + `CancellationToken`），打通 `AgentClient::execute_with_progress()`，按至少 500ms 节流写库推 WS。
   - 新增 `POST /api/cis/tasks/{uuid}/cancel`：`ferrovirt` 置 `canceling` 并调用 `hyper-agent` `cancel_operation`；`hyper-agent` 透传原 `operation_id` 到 `lictor` 并向 worker 传递 `threading.Event` / 进程组 `SIGTERM`，**真正收到终态 `canceled` 后才标终态**（绝不把 `ack` 当成功）。
   - `TaskManager` 启动时自动清扫孤儿 `queue/running` 行，并强制生效 `task_object.lock_mode`（至少 VM 级互斥）。
3. **统一通信健壮性改造规范**：
   - `ferrovirt` ZMQ：`AgentClient` 与 `NodeClient` 改为 `zmq::poll` / 唤醒 pair（消除 5s/2s 空闲发送卡顿）、全进程共享 1 个 `zmq::Context`（每主机线程从 ~9 降到 ≤1）、改用绝对 `Instant` 总截止时间、设置 `LINGER=0` + `IMMEDIATE=1` + `HEARTBEAT_IVL=10s`、`waiters` 加 RAII `Drop` guard。
   - `hyper-agent` ZMQ：收包解包与 JSON 类型校验全进 `try/except`、`operation_id` 做幂等去重 + TTL 淘汰、`LictorClient` 改长连接复用 + 秒级探活失败 + 透传原 `operation_id`。
   - `xvirt-tools` 链路：`lictor` `open_unix_connection(limit=1<<20)`、`start()` 不再阻塞等待全量扫描、扫描改为按 VM 并发且隔离异常、`xvirt-tools` 引入 `DeadlineMS` + `exec.CommandContext` + `dev.Close()` 先于等 `readLoop` + `metrics.tick` 不再转发至前端 `/topic/vm`。
4. **分阶段落地顺序建议**：
   - **第 1 批（止血，1–2 天，零架构震荡）**：修 `EVO-01`（`canceled` 误判成功）、`EVO-02`（5s 发送卡顿）、`EVO-05`（`FOREIGN_KEY_CHECKS` 泄漏）、`EVO-09`（`_evict_stale` 崩溃）、`EVO-10`（非 dict JSON 崩进程）、`EVO-12`（`lictor` 启动同步扫描与畸形帧崩溃）、`EVO-13`（`E_TIMEOUT` 丢失）、`EVO-14`（CBT 漏解冻）、`EVO-15`（停发无用 WS `vm.guest.metrics`）、`EVO-11`（`lrm.log` 脱敏降 INFO）。
   - **第 2 批（主干健壮与资源收敛，1 周）**：共享 `zmq::Context` + ZMQ socket 选项 + 绝对总超时、`EditUndo` 脱离长连接、统一 `E_*` 错误码透传、`TaskManager` 启动恢复 + `TaskContext` 进度回传 + `cancel` 闭环、`hyper-agent` 删除 >8,000 行死代码并修 `get_host_info` 缓存与 `placement` 门控。
   - **第 3 批（持续演进防线，接入 CI）**：将 `tools/arch-audit/collect.py --check` 接入 CI，按三份 `docs/DEVELOPMENT.md` 的标准模板约束所有新增 API/Action/RPC。

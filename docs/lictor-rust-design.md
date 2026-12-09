# lictor Rust 重构设计方案

> 版本：v0.2（2026-12-09，对照现有代码核对后修订，待评审）  
> 范围：`lictor`（L3 宿主机 QEMU/QMP 执行器）由 Python 重构为 Rust 的整体架构、并发调度、极端场景稳定性保障、libvirt XML 兼容、QMP 重连与分阶段切换方案。  
> 关联文档：
> - 整体架构基线：[`docs/architecture/system-architecture.md`](architecture/system-architecture.md)
> - 主机代理过渡架构：[`docs/architecture/system-architecture-legatus.md`](architecture/system-architecture-legatus.md)
> - 任务并发与取消规范：[`docs/task-concurrency-control.md`](task-concurrency-control.md)
> - 统一错误码规范：[`docs/error-code-design.md`](error-code-design.md)
> - 现行 Python `lictor` 架构：[`lictor/docs/ARCHITECTURE.md`](../lictor/docs/ARCHITECTURE.md)
> - 采集编排方案：[`docs/vm-cdp-capture-design.md`](vm-cdp-capture-design.md)
> - 容灾体系设计（回迁中的磁盘见 §4.12）：[`docs/vm-data-protection-design.md`](vm-data-protection-design.md)

### 修订记录

| 版本 | 日期 | 变更 |
|---|---|---|
| v0.1 | 2026-12-09 | 初稿 |
| v0.2 | 2026-12-09 | 对照 `lictor` / `legatus` / `hyper-agent` 现有代码核对后修订：<br>1) CDP 采集与回迁由“预留”改为正式移植范围，action 名改为现有的 `cdp_capture_set` / `cdp_capture_status`（新增 §5.4）；<br>2) 写明 `legatus-core` 现状与本方案的三处差距，不再写“直接复用”（新增 §3.5）；<br>3) 已由 `legatus` 本地处理的离线与扫描类 action 不再移植，`delete_vm` 移出清单（§2.2、§7）；<br>4) 生产用 `xvirt-vm` RA 脚本从 `hyper-agent` 包迁出（§2.3、§9）；<br>5) S-3 去掉 `waitpid(-1)` 收割器；S-4 的进程身份核验扩到 `petrel-vhost`、`nbdkit`、`cdp-recorder`；<br>6) 补全 `ForcePreempt` 在临界区和宽限期后的行为（§3.3）；<br>7) §6.2 改为保留原始 XML 树、只改已识别节点；<br>8) 新增重构期间 Python 版的改动规则（§9.2），工期按实际移植量重估；<br>9) §10 待确认项更新：原第 2 项已有结论，新增三项。 |

---

## 1. 背景与目标

### 1.1 为什么要重构为 Rust

当前平台 L2–L4 核心组件（`ferrovirt`、`legatus`、`petrel`、`fulmar`、`kestrel`、`cdplog`、`cdp-agent`、`praesidium`、`xvirt-dcui`）已全面采用 Rust，仅剩 `lictor` 仍为 Python 实现（约 3.6 万行，其中约 1 万行为从 `hyper-agent` 拷贝遗留的死代码）。在极端故障与高负载场景下，现有 Python 版暴露出两类叠加问题：

1. **语言与并发模型硬伤**：单线程 `asyncio` + `max_workers=1024` 同步线程池的撕裂架构，GIL 争抢会拖慢 QMP 事件与心跳；`concilium` 每 10 秒按托管 VM 数量 fork Python 解释器调用 `lictor` CLI 带来显著负载放大；进程 RSS 随线程增长且易受 OOM 威胁；运行时仍遗留对 `hyper_agent` 的 import（SYS-36），导致 `hyper-agent` 停服后仍无法卸载。
2. **极端故障设计债**：运行期与启动期全局扫描 `/datastore/*` 导致单个坏存储池把健康 VM 操作及重启流程打进 D 态；QMP / `xvirt-tools` 写路径 `drain()` 无超时、握手失败漏关 fd、行缓冲仅 64 KiB；`subprocess.run(timeout)` 遇 D 态子进程在 `wait()` 处永久挂死；`BLOCK_IO_ERROR` 未对 PUB 限频会顶掉关键状态事件；无准入限流和按 VM 写互斥。

本次重构的目标不是“把 Python 逐行翻译成 Rust”，而是**在保持定位与协议完全兼容的前提下，将上述极端场景稳定性要求内建到 Rust 框架与核心子系统中**。

### 1.2 核心定位（保持不变）

- **`lictor` 仍是 L3 独立的 QEMU/QMP 唯一持有者**，语义为轻量、无 DB 的宿主机虚拟化执行器。
- **保持与 `legatus` 独立进程边界（不合并）**：`legatus` 负责主机资源、存储/网络/容灾/资源规划等高频演进业务；`lictor` 保持极简与高稳，确保升级或重启 `legatus` 不中断任何 QMP 连接与在途虚拟机操作。
- **对外协议 100% 向后兼容**：继续监听 `127.0.0.1:5560`（ZMQ ROUTER 请求）与 `127.0.0.1:5561`（ZMQ PUB 事件），保持 `lictor` CLI 命令行参数、单行 JSON 输出与退出码（`0 / 1 / 2 / 3`）完全一致，对 `legatus`、`concilium`、`ferrovirt` 零感知替换。

### 1.3 量化目标

| 维度 | 现行 Python `lictor` | Rust `lictor` 目标 |
|---|---|---|
| 常驻线程数 | 随负载动态增长，最高 > 1030 | **固定 6–8 线程**（主线程 + Tokio worker + ZMQ 线程 + libzmq 线程），阻塞池硬上限 16 |
| 空闲常驻内存（RSS） | ~60–120 MiB（随负载飙升） | **≤ 20 MiB**；每增 1 台运行中 VM 增量 ≤ 256 KiB、0 线程、2 fd |
| `concilium` CLI 单次探测耗时 | ~40–100 ms（含 Python 启动） | **≤ 5 ms**（静态/轻量 Rust 二进制） |
| 坏盘 / D 态故障隔离 | 单坏盘拖死全机扫盘、重启卡死、子进程 `wait` 挂死 | 零跨存储池扫描；D 态子进程超时后 ≤ 2s 释放任务槽位；启动永远不因坏盘阻塞 |
| 单台 QEMU 卡死影响 | 可锁死通道、拖垮 `list_vm_states` 与全机指标 | 单 VM 熔断隔离，全机其余健康 VM 事件延迟 < 50 ms、查询正常返回 |
| `lictor` 重启接管 | 5s 内重连 QMP，在途复合操作状态丢失 | VM 零中断；< 2s 接管全部存量 QMP/scope/console；在途快照/迁移有明确收口 |

---

## 2. 边界与上下游交互

### 2.1 系统拓扑

```text
                       ┌──────────────────────────────┐
                       │   legatus (L3 主机代理)       │
                       └──┬────────────────────────▲──┘
     ZMQ DEALER→ROUTER    │                        │ ZMQ SUB←PUB
     127.0.0.1:5560       ▼                        │ 127.0.0.1:5561
┌──────────────┐ CLI  ┌────────────────────────────┴───────────────┐
│  concilium   ├─────▶│             lictord (Rust)                 │
│ (集群与 HA)   │      │  分桶准入调度 · KeyLock · QMP/xvt 管理器    │
└──────────────┘      └───┬──────────┬──────────┬──────────┬───────┘
                          │          │          │          │
┌──────────────┐ IPC      │          │          │          └──▶ kestreld (:7410)
│ host-shutdown├──────────┘          │          │               (Rust SDK 直推 VM 指标)
│ (宿主机关机)  │                     │          │
└──────────────┘          QMP / scope│          │ virtio-serial
                          SCM_RIGHTS ▼          ▼
                      ┌──────────────────┐  ┌────────────────┐
                      │ QEMU 11.1 fork   │  │  xvirt-tools   │ (L5 Guest)
                      │ (vm-<uuid>.scope)│  └────────────────┘
                      └────────┬─────────┘
                               │ 配套辅助/数据面
                               ▼
       petrel-vhost · fulmar · snapshot-helper · aegis-img · swtpm · websockify
       nbdkit-cdprestore（回迁中的盘） · cdp-recorder（受保护的盘，每盘一个）
```

### 2.2 职责边界

- **做**：
  1. 解析 libvirt 兼容的 `config.xml` 与 sidecar（`placement.json`、`memtier.json`、`petrel-disks.json`、`<盘>.cdprestore`、`cdp.json`、`cdp-run.json`），构建与现有行为等价的 QEMU 命令行；
  2. VM 全生命周期（启、停、强杀、重启、挂起、恢复、状态探测、宿主机关机并发排空）；
  3. 独占管理本机所有 QEMU 的 QMP Unix socket（含 `SCM_RIGHTS` fd 透传）、事件路由与重启无损重连；
  4. 运行期在线变更（14 类设备热插拔/改配、QoS/带宽限速、链接状态、vCPU/内存热增、放置实时生效、memtier 策略/热度/关闭、console 代理与一次性密码、截图）；
  5. 复合操作单机原语（在线/离线磁盘与内存/分层快照、在线迁移源/目的步骤、存储镜像迁移、Aegis CBT 在线位图、Petrel 卷克隆）；
  6. 管理每台 VM 的 `systemd` transient scope（`vm-<uuid>.scope`）、vCPU 1:1 绑核与 IO 伴随核落位；
  7. 管理 Guest 内 `xvirt-tools` virtio-serial 通道（心跳、RPC、状态与限流事件上报）；
  8. 宿主机侧 VM / 磁盘 / 网卡指标直推 `kestrel`（`vm.v1` / `vmdisk.v1` / `vmnic.v1`）；
  9. 受保护虚拟机的 CDP 采集与回迁中磁盘的接入（现行 Python 版已实现并有调用方，属正式移植范围，见 §5.4）。
- **不做（严格剔除原 Python 仓内 ~1 万行历史死代码）**：
  - 不接 `ferrovirt` 请求，不读写数据库，不做跨主机编排；
  - 不实现已由 `legatus` 本地处理的离线与扫描类 action：`create_vm`、`update_vm`、`delete_vm`、`probe_iso`、`build_answer_file`、`pack_oem_iso`（`legatus` 的 `vm_offline` 模块），`scan_storage_adapters`、`scan_storage_devices`、`scan_device`（`legatus` 的 `device` 模块）。`legatus` 删除虚拟机时只向 `lictor` 查 `list_vm_states` 确认已关机；
  - 不管主机存储池、物理网桥/bond/DVS、硬件拓扑扫描、文件传输（`:5557`）与 Prometheus exporter（均归 `legatus`）；
  - 不引入对 Python 或 `hyper-agent` 的任何运行时依赖（彻底消除 SYS-36，现存两处在 `vm/guest.py` 对 `hyper_agent.support.memtier_backing` 的 import；Petrel ublk 的 setup/teardown 建议收进 `lictor`，见 §10 第 3 项）。

### 2.3 交付二进制清单

| 二进制 | 用途 |
|---|---|
| `/usr/bin/lictord` | 主守护进程（替代 `python3 -m lictor.shell`），由 `xvirt-lictor.service` 托管 |
| `/usr/bin/lictor` | 轻量 CLI 客户端（供 `concilium` RA 与运维排障使用，支持 `start/stop/shutdown/reset/suspend/resume/status/migrate` 与 `host-shutdown` 子命令） |
| `/usr/bin/lictor-qmp` | 独立一次性 QMP 排障工具（替代原 `hyper-qmp`，不依赖 `lictord` 运行） |
| `/usr/libexec/concilium/xvirt-vm/*` | `concilium` 调用的生产 RA 脚本（`start` / `stop` / `status` / `migrate` / `promote` / `demote` + `_impl`）。现在由 `hyper-agent` 包安装（源码在 `hyper-agent/ra/xvirt-vm/`），改由 `xvirt-lictor` 包安装 |

RA 脚本把每个动作转成同机 `lictor` CLI 调用，查找顺序是 `$LICTOR_CMD`、`PATH` 上的 `lictor`、`python3 -m lictor.cli`。Rust CLI 装到 `/usr/bin/lictor` 后 RA 不用改就会用上它；迁包时去掉最后一档 Python 回退。RA 不迁出，`hyper-agent` 包就不能卸载。

---

## 3. 并发架构、任务调度与取消机制

Rust `lictor` 以 `legatus-core` 的骨架（`transport`、`protocol`、`scheduler`、`keylock`、`events`、`periodic`、`process`）为基础，全链路采用异步非阻塞模型。`transport`、`protocol`、`events`、`periodic` 可以原样使用；调度、按键互斥、子进程三块与本方案有差距，要先改框架，见 §3.5。

### 3.1 进程与线程模型

```text
请求方 (legatus / lictor CLI)
  │ ZMQ DEALER → ROUTER (:5560)
  ▼
[lictor-zmq 线程 (1)]  ──有界通道──▶  [Tokio 调度协程]
  ▲                                        │ 1) 准入检查 (分桶配额 + 全局上限 → 超限立即 E_BUSY)
  │                                        │ 2) 对象互斥 (VmKeyLock)
  │ 进度/终态 (有界队列 + 唤醒管道)           ▼
  └──────────────────────────────────  [每任务 1 个 Tokio 协程]
                                           ├─ QMP / xvt / HTTP / 定时器：原生 async (0 线程)
                                           ├─ 外部命令：ManagedProcess (异步子进程 + 进程组)
                                           └─ 极少量同步 syscall：有界 blocking 池 (max=16)

[事件发布]
QMP / xvt / 任务 ──▶ 有界事件总线 ──▶ 限频聚合器 ──▶ [lictor-zmq 线程 PUB :5561 (NOBLOCK)]
```

**线程预算清单（规则 L-R1，新增常驻线程须登记）**：

| 线程 | 数量 | 职责 |
|---|---:|---|
| 主线程 | 1 | 初始化、装配与信号处理 |
| `lictor-worker` | 2–4（可配 `LICTOR_WORKER_THREADS`） | Tokio 多线程运行时，驱动全部协程（QMP、xvt、任务、周期工作） |
| `lictor-zmq` | 1 | 独占 ZMQ ROUTER(`:5560`) 与 PUB(`:5561`)，基于 `zmq::poll` + 唤醒管道，空闲零唤醒 |
| libzmq 内部线程 | 2 | libzmq IO 与 reaper |
| `lictor-blocking` | 上限 16（按需建、空闲回收） | 仅用于极少量不可异步的本地快速 syscall（如 `sched_setaffinity`、本地 tmpfs 读），**严禁执行跨存储池扫描或无限阻塞 wait** |
| 日志写线程 | 1 | `tracing_appender::non_blocking` 后台刷 stderr/journald |

### 3.2 分桶准入控制与任务并发（Bulkhead）

解决原 Python 版 `max_workers=1024` 无准入、慢任务打满队列饿死保命查询的问题。所有 action 注册时必须声明所属 **执行通道（Lane）**、**超时上限**、**锁模式** 与 **是否可取消**：

| Lane（并发通道） | 默认并发上限 | 等待队列上限 | 典型 Action | 设计意图 |
|---|---:|---:|---|---|
| **`Control`（免排队快道）** | 无限制（纯内存） | — | `query_operation`、`cancel_operation`、`sys.health` | 永远在主调度循环毫秒级直返，不被任何慢任务阻塞 |
| **`FastQuery`（高频只读）** | 64 | 128 | `vm_status`、`list_vm_states`、`vm_placement_status`、`memtier_query`、`memtier_query_heat`、`xvt_status`、`cdp_capture_status` | 保障 `concilium` 探活与 `legatus` 60s 对账永远有可用槽位 |
| **`Lifecycle`（启停电源）** | 32 | 64 | `start_vm`、`poweroff_vm`、`stop_vm`、`shutdown_vm`、`reset_vm`、`suspend_vm`、`resume_vm` | 支持批量并发开机/关机，互不拖累 |
| **`MutateLive`（在线改配）** | 32 | 64 | `update_vm_live`、`vm_live_preflight`、14 类热插拔与限速、`vm_placement_set`、`memtier_set_policy`/`disable`、`aegis_cbt_live_*`、`start/stop_console_proxy`、`vm_screenshot`、`xvt_exec`/`attach`/`detach`、`cdp_capture_set`、`release_pci_passthrough` | 防止高频热插拔或截图风暴挤占启停通道 |
| **`HeavyJob`（重 IO/复合操作）** | 12 | 32 | `snapshot_create/revert/delete/reconcile`、`migrate_*`、`storage_mirror_*`、`petrel_clone_disks`、`petrel_delete_vols`、`clone_release` | 严格限制并发重 IO 任务数，保护宿主机与存储带宽 |

- **背压策略**：任一 Lane 的“运行中 + 排队中”达到上限，或请求携带的 `deadline_ms` 已过期（容忍 5 秒时钟偏差），立即返回统一错误码 `E_BUSY` / `E_TIMEOUT`，**绝不无限堆积内存**。
- **幂等去重**：同一 `operation_id` 重复提交（如 `legatus` 重连重发）直接复用已有记录并回放最新状态，绝不重复执行。

### 3.3 按 VM 对象互斥（解决原 D-1 并发交错，同时防止取消死锁）

实现基于异步队列的 `VmKeyLock`（按 `vm_uuid` 分桶），定义四种访问级别：

| 锁级别 | 行为 | 适用 Action |
|---|---|---|
| **`None`（无锁）** | 直接执行 | `vm_status`、`list_vm_states`、`vm_placement_status`、`xvt_status`、`memtier_query`、`memtier_query_heat`、`start/stop_console_proxy`、`vm_screenshot` |
| **`BypassCancel`（中断快道）** | **不排普通写锁**，直接发往 QMP/触发取消 | `cancel_operation`、`migrate_cancel`、`storage_mirror_cancel` |
| **`Write`（单 VM 排他）** | 同一 `vm_uuid` 串行执行，不同 VM 完全并发 | `start_vm`、优雅 `poweroff_vm(force=false)`、热插拔、`snapshot_*`、`migrate_*`、`storage_mirror_*`、`aegis_cbt_*`、`memtier_disable` |
| **`ForcePreempt`（强制断电抢占）** | 不排在同 VM 的 `Write` 任务后面等，按下面的规则抢占，确保 `force=true` 紧急断电不被普通慢任务永久挡死 | `poweroff_vm(force=true)` |

**`ForcePreempt` 的完整规则**：

1. **同 VM 没有 `Write` 任务在跑**：等同 `Write`，直接执行。
2. **持锁任务不在临界区**：向它发取消信号，等一个短宽限（默认 5s）。宽限内它退出了，强制断电拿到锁正常执行。
3. **宽限到期它还没退出**：强制断电不再等锁，直接执行。强制断电只需要 `pidfd` 发信号，不依赖 QMP，也不依赖被抢占任务让出什么。执行前先把该 VM 标为 `killing` 并递增代数（§5.2）。此后被抢占任务的 QMP 调用会以“连接已断”或“代数已变”失败，它必须把这两种失败当作终局：只做本机清理（删临时文件、终止自己起的辅助进程），不再发任何 QMP，不上报 `shutoff`（由强制断电任务上报），以 `failed`（原因 `preempted by force poweroff`）结束。写锁仍由被抢占任务持有到它退出，后来的 `Write` 任务排在它之后，不会和它的清理交错。
4. **持锁任务在不可取消临界区**（`migrate_finish`、`storage_mirror_complete_all` 等）：强制断电**等临界区结束**再执行，不抢占。理由：迁移切换中途杀源端 QEMU，目的端可能还没接手，会丢虚拟机。为此每个临界区必须自带硬超时（默认上限 60s），超时即按失败收口并退出临界区；强制断电最多等这么久。这一条是取舍，列为 §10 第 6 项待确认。
5. 两个 `ForcePreempt` 同时到：第二个发现已是 `killing`，直接等第一个的结果并返回相同结局。

> **关键约束**：`VmKeyLock` 仅锁定内存异步等待队列，绝不与磁盘 IO 锁或 `MonitorManager` 全局锁形成交叉加锁顺序；锁字典随 VM 删除或空闲 GC 回收，杜绝只增不减。

### 3.4 协作式取消与进度汇报（对齐 `docs/task-concurrency-control.md` §4）

- 每个运行中任务绑定 `tokio_util::sync::CancellationToken`：
  - **排队中取消**：直接移出队列，置 `canceled` 并回复 `ack` + 终态 `update_operation`。
  - **运行中取消**：置 `canceling`，触发 `token.cancel()`，**不强杀业务协程**；业务在检查点检测到取消后有序收尾（发 `migrate_cancel` / `block-job-cancel` / 终止 `snapshot-helper` 并回滚临时产物），按真实结局返回 `canceled` / `success`（`cancel arrived too late`）/ `failed`。
  - **不可取消临界区**：`migrate_finish`、`storage_mirror_complete_all` 等切换提交点忽略取消，保证原子一致。
- **进度汇报有界非阻塞**：进度更新通过有界 mpsc 发给 `lictor-zmq` 线程（进度帧采用“最新覆盖”策略，终态帧保证投递），彻底消除原 Python `operation_callback` 无超时 `future.result()` 死等风险。
- **操作记录有界与轻量持久化**：
  - 内存操作表保留最近 2000 条终态记录（LRU + 30 分钟 TTL）；
  - 复合长任务（`snapshot_create`、`migrate_*`、`storage_mirror_*`）的状态元信息写入 `/run/lictor/ops/<op_id>.json`（tmpfs 原子写），`lictord` 崩溃重启后自动核对 QEMU 实际 job 状态并收口，响应 `legatus` 的 `query_operation`。

### 3.5 与 `legatus-core` 现状的差距

`legatus-core` 现有约 6700 行。对照 §3.2–§3.4 与 §4.1 的要求，三块要改框架本身：

| 模块 | 现状 | 本方案需要 | 改法 |
|---|---|---|---|
| `scheduler.rs` / `registry.rs` | 四类固定信号量（`Query` / `Normal` / `Heavy` / `Relay`），已有 `deadline_ms` 检查与 `E_BUSY` | 五条通道，每条有各自的并发上限**和排队上限**；`Control` 在调度循环内直返 | 把“类别”改成由使用方声明的通道表（名字、并发上限、排队上限），`legatus` 用原来四类填表，行为不变 |
| `keylock.rs` | 按键互斥，多键按排序取锁（119 行）；没有访问级别 | `None` / `BypassCancel` / `Write` / `ForcePreempt` 四级，后者要能看到持锁任务、向它发取消、知道它是否在临界区 | 锁槽里记录持锁任务的取消令牌和临界区标记；新增抢占入口。`legatus` 只用 `Write`，不受影响 |
| `process.rs` | 自成进程组、超时后杀整组、`Drop` 时杀；回收是 `child.wait()` 限时 5s，没有 D 态判定 | S-3：有界等待 2s、读 `/proc/<pid>/stat` 判 D 态、移交后台按句柄回收、被移交数量上限 | 直接改 `process.rs`，`legatus` 同样受益（它也会调 `qemu-img`、`zfs` 等会卡在坏盘上的命令） |

另有两项是 `lictor` 自己加的，不进共享框架：进度帧“最新覆盖”、操作记录写 `/run/lictor/ops/`。

**这些改动会同时改到 `legatus`**，所以框架怎么共享必须在 M1 开工前定（§10 第 1 项）。本方案建议把 `legatus-core` 抽成独立共享仓，`legatus` 与 `lictor` 都按版本引用：三处改动里有两处 `legatus` 用不到新能力但要跟着改接口，一处它直接受益，分叉成两份以后只会越离越远。抽仓和三处改动在 M1 的头一周做完，并以 `legatus` 现有单测与 `PIPE-FS-LEGATUS-CI` 全过作为这一步的门禁。

---

## 4. 极端场景稳定性与故障隔离设计（硬性红线）

以下规则为 **架构强约束（S-1 ~ S-14）**，全部纳入代码封装与 CI/混沌验收门禁，业务代码不允许绕过。

### 4.1 出现 D 状态进程（存储挂死）防护

| 编号 | 场景与风险 | 强制设计方案 |
|---|---|---|
| **S-1** | **单个坏存储池通过全局 `glob("/datastore/*")` 拖死健康 VM** | **禁止运行期/清理/指标/关机路径扫 `/datastore/*`**。在 `/run/lictor/vms/<uuid>.json`（tmpfs，不落盘）维护每台运行中 VM 的实时索引（`config_path`、`vm_datastore`、`pid`、`pid_starttime`、`monitor_sock`、`petrel_vols`、`fulmar_segs`、`taps`、`ws_port`、`helpers`）。任何运行期查找、QMP 断连清理、指标采集、宿主机关机均只读 tmpfs 索引。若确实缺失且必须查找，按已知存储池并发隔离探测并带 2s 超时 + 故障存储池熔断黑名单（如 30s 冷却），绝不串行踩坏挂载点。 |
| **S-2** | **`lictord` 在坏盘期间重启卡死在启动阶段** | 启动顺序解耦：先绑定 `:5560` / `:5561` 并启动 `message_loop`，再将 `reconcile_scopes`、QMP 存量接管与 CBT 恢复作为**后台异步任务**并发执行，每台 VM 独立超时隔离，保证坏盘下 `lictord` 秒级启动对外服务。 |
| **S-3** | **子进程进 D 态导致超时后 `waitpid()` 永久卡死 worker** | 全部外部命令（`qemu-img`、`aegis-img`、`zfs`、`ovs-vsctl`、`ip`、`tc`、`snapshot-helper`、`petrel`、`cdplog` 等）统一经 `ManagedProcess` 执行：<br>1) 禁止 `shell=True`，参数数组传递；<br>2) `pre_exec` 中 `setsid()` 独立进程组，强制指定超时；<br>3) 超时或取消时向整个进程组发 `SIGTERM`（短宽限）→ `SIGKILL`；<br>4) **只做有界 `wait`（上限 2s）**。若 2s 后仍未退出，读取 `/proc/<pid>/stat` 与 `/proc/<pid>/wchan`：确认处于 `'D'` 态时，**立即放弃等待、把该子进程的句柄移交后台回收任务，立刻释放当前任务槽位并返回明确的 D 态错误（附 PID 与 `wchan`）**。<br>5) 后台回收任务按句柄逐个等待（每个被移交的子进程一个协程，等它自己的退出），**不得调用 `waitpid(-1, …)`**：那会抢走 Tokio 管理的其他子进程的退出状态，让正常的 `child.wait()` 拿不到结果。被移交而未退出的子进程数计入一个上限（默认 64），到上限后新的外部命令直接拒绝并告警，避免坏盘期间无限积累。 |
| **S-4** | **读 `/proc/<pid>/cmdline` 遇到持 `mmap_lock` 的 D 态进程导致自身进 D 态** | 彻底弃用 `pgrep -f` 和全机遍历 `/proc/*/cmdline`：<br>1) 存活与身份核验改为 **pidfile + `/proc/<pid>/stat`（不拿 `mmap_lock`，一次读出状态 `'D'/'Z'/'R'/'S'` 和字段 22 `starttime` 启动时间戳）+ `/proc/<pid>/comm`**，外加 Linux `pidfd_open(2)`（无 PID 回绕）；<br>2) `start_vm` 拉起 QEMU 时即记录 `(pid, starttime)` 到 `/run/lictor/vms/<uuid>.json`，后续身份核验零 `cmdline` 读取；<br>3) **辅助进程同样适用**：现行代码对 `petrel-vhost`（`vm/guest.py` 的 `_petrel_pgrep`）、`nbdkit`（`support/cdprestore.py`）、`cdp-recorder`（`support/cdpcapture.py`）都用 `pgrep -f` 按 socket 路径找进程。Rust 版在拉起它们时把 `(pid, starttime)` 记进该 VM 的运行索引（`helpers` 字段，按用途和盘区分），判活、停止、重启后接管都按索引核验，不再 `pgrep`；<br>4) 遇到 QEMU 处于 `'D'` 态时，`poweroff_vm` / `vm_status` 明确上报 `state="running"`、`process_state="D"` 与 `wchan`，不伪造 `shutoff` 防止脑裂，同时给出清晰排障依据。 |
| **S-5** | **宿主机关机排空（`host-shutdown`）被 D 态 VM 拖死** | `lictor host-shutdown` 仅从 `lictord`（3s 超时）+ `/run/lictor/vms/` + `/run/libvirt/qemu/*.pid` 发现活 VM，**绝不扫 `/datastore/*/*`**；并发关机使用 Tokio `JoinSet` + 严格总截止时间（`total_deadline`），到期直接输出每台 VM 结果（标明哪些处于不可杀 D 态）并立刻退出进程，绝不阻塞在隐式线程池 `wait=True`。 |

### 4.2 QEMU 卡死（BQL 死锁 / 监控停滞）防护

| 编号 | 场景与风险 | 强制设计方案 |
|---|---|---|
| **S-6** | **QMP / `xvirt-tools` 写缓冲满导致 `drain()` 永久锁死** | `QMPConnection` 与 `XvirtToolsClient` 的连接、握手、写发送（`write_all` + `flush`）与响应等待**全部纳入同一个 `tokio::time::timeout`**。一旦握手失败或写超时，立即 `shutdown` + `drop` Unix socket 释放 fd 并触发连接断开状态机，杜绝 fd 泄漏和占死 QEMU 单客户端 QMP 槽位。 |
| **S-7** | **大包 QMP 响应超 64 KiB 崩断读循环** | QMP 异步行读取器支持动态缓冲至 **`8 MiB`**（`xvirt-tools` 维持 `1 MiB` 协议上限）；单帧超限按协议错误隔离丢弃或重连，不产生无界内存分配。 |
| **S-8** | **单台卡死 VM 拖垮全机查询、接管与监控** | 1) `list_vm_states`、`scan_and_reconcile`、`xvt refresh` 全部并发执行（`Semaphore` 限并发 + 单台短超时 + 总截止时间），单台卡死不影响其他 VM 返回；<br>2) 每台 VM 维护 QMP **熔断器**：连续超时 3 次标记为 `Degraded/Stalled` 并进入指数退避（10s → 30s → 60s），指标采集跳过该 VM 的 QMP 块统计（仍通过 cgroup/sysfs 上报 CPU/内存/网卡），同时发布一次带限频的 `vm.qmp_unresponsive` 告警事件，避免卡死 VM 拖垮全机监控。 |
| **S-9** | **系统时钟跳变引发全机误判超时** | 全部超时、心跳（`xvirt-tools` ping/pong）、熔断退避、限频窗口一律使用单调时钟 `tokio::time::Instant`，绝不用墙上时钟 `SystemTime`。 |

### 4.3 虚拟机事件可靠性保证

| 编号 | 场景与风险 | 强制设计方案 |
|---|---|---|
| **S-10** | **`stderr → journald` 阻塞或跨线程锁冻结主循环** | 日志统一使用 `tracing_appender::non_blocking`（有界缓冲区，满时丢 `DEBUG/INFO` 保留 `WARN/ERROR`）；ZMQ PUB 仅由独立 `lictor-zmq` 线程持有并调用 `NOBLOCK` 发送，业务与事件循环仅通过有界无锁 channel 投递，**彻底消除跨线程 `Mutex` 持锁写日志问题**。 |
| **S-11** | **`BLOCK_IO_ERROR` 等事件洪泛顶爆 PUB `SNDHWM=1024`** | 事件发布器内置按 `(vm_uuid, event_type, device)` 的令牌桶限频与抑制计数器（如 `BLOCK_IO_ERROR` 每 60s 发 1 条并携带 `suppressed` 数），同时将 ZMQ PUB 分为高优通道控制（状态变更/宕机/panic 永不因低优高频指标或 IO 报错风暴被挤丢）；提升 `SNDHWM` 至 4096。 |
| **S-12** | **高负载下 QMP 瞬断误判死亡 → 强拆活 VM 网卡与磁盘后端** | QMP 断连清理严格遵循 **Fail-Closed**：仅当通过 `pidfd` / `kill(pid, 0) == ESRCH` / `/proc/<pid>/stat`（`Z`/`X` 或 `starttime` 变更）**明确证实**原 QEMU 进程已彻底退出时，才执行清理 tap、`petrel-vhost`、`swtpm`、`websockify` 与发布 `vm.state_changed(shutoff)`。探活超时、进程为 `D` 态或系统繁忙无法确认时，保持存活假设并后台退避重连，绝不误拆活 VM 资源。 |

### 4.4 资源不足、OOM 与磁盘满防护

| 编号 | 场景与风险 | 强制设计方案 |
|---|---|---|
| **S-13** | **OOM 误杀、磁盘满破坏配置、僵尸子进程与端口耗尽** | 1) `xvirt-lictor.service` 强制配置 `OOMScoreAdjust=-900`、`MemoryLow=64M`、`KillMode=process`、`LimitNOFILE=65536`；<br>2) 全部 sidecar 与 `config.xml` 写入统一走 `atomic_write`（同目录带随机后缀临时文件 → 写完 `sync_all()` → `rename` → 父目录 `sync_all()`），磁盘满 `ENOSPC` 原文件完好无损；<br>3) 所有脱钩子进程（QEMU、`petrel-vhost`、`swtpm`、`websockify`、`nbdkit`）均通过独立 scope 或双 fork + PID 文件管理，`websockify` 映射持久化至 `/run/lictor/console/<uuid>.json`，重启后可接管和回收 6900–6999 端口，杜绝僵尸与端口泄漏；<br>4) `systemd-run --scope` 超时时先核验 pidfile / scope 是否已建出（防双启），**禁止静默降级裸启进入管理面 cgroup** 导致 VM 反向饿死管理面（降级仅允许在主机确实无 systemd 的环境下显式触发）。 |
| **S-14** | **批量 HA 开机时反调 `legatus` 准入引发自激拥塞** | `placement_admit` 对本机 `legatus` 调用设置严格短超时（如 3s）与并发限制，返回 `E_BUSY` 或超时时按策略快速回退到现有 `placement.json` sidecar 而不持锁长时间等待；并允许 `legatus` 在发 `start_vm` 时直接随 `params` 附带预计算的 `placement` 提示，省去一次反向 RPC 回路。 |

---

## 5. QEMU 管理、QMP 引擎与重启重连设计

### 5.1 异步 QMP 引擎（`crates/lictor-qmp`）

每个运行中的 VM 对应一个 `QmpConnection` 实例，运行在 Tokio 上：

- **全双工拆分**：`UnixStream` 拆分为 `OwnedReadHalf`（独立读协程 `qmp-read-<uuid>`）与 `OwnedWriteHalf`（由异步 `Mutex` 保护并受每次调用的 `timeout` 约束）。
- **命令与响应匹配**：自增 `id` 映射 `HashMap<u64, oneshot::Sender<QmpResponse>>`；调用方取消或超时时自动 `Drop` 清理条目，不泄漏内存。
- **`SCM_RIGHTS` 原生支持**：对 `getfd` 命令提供 `execute_with_fds(cmd, args, &[RawFd], timeout)`，通过 `nix::sys::socket::sendmsg` + `ControlMessage::ScmRights` 发送，先确认写通道空闲并严格遵守调用超时；发送后由调用方 `OwnedFd` RAII 自动关闭本地副本。
- **事件路由与 `EventWaiter`**：
  - 读协程收到无 `id` 且含 `event` 字段的 JSON 后，先同步检查 `EventWaiter`（支持预注册 `register` → 发 QMP → `await` 避免竞态丢事件）；命中则截流唤醒等待任务（如内存快照/迁移等待 `STOP` 或 `BLOCK_JOB_COMPLETED`）。
  - 未命中则交给 `EventRouter`：
    - `STOP` → 异步 `tokio::spawn` 调 `query-status`（3s 超时），若为 `shutdown` 则触发 `finalize_guest_shutdown`（限时导出 CBT、结束 CDP 采集的这一代并写 `END`，然后 `quit`）；否则发布 `vm.state_changed(paused, reason)`；
    - `RESUME` / `WAKEUP` / `SUSPEND` → `vm.state_changed`；
    - `SHUTDOWN` / `RESET` / `POWERDOWN` / `WATCHDOG` / `GUEST_PANICKED` / `DEVICE_TRAY_MOVED` → `vm.event` + 对应严重级别 `alert.raised`；
    - `BLOCK_IO_ERROR` → 经限频聚合后发 `vm.event` + `alert.raised`；
    - `MEMTIER_SWAPIN_ERROR` / `MEMTIER_BACKING_FULL` → 立即发 `vm.state_changed(paused, io-error)` + `critical` 告警。
- **核心 QMP 命令集覆盖**：完整覆盖现有全部 50+ QMP 命令，包括生命周期（`cont`/`stop`/`quit`/`system_powerdown`/`system_reset`/`query-status`）、设备热插拔（`device_add`/`device_del`/`blockdev-add`/`blockdev-del`/`netdev_add`/`netdev_del`/`object-add`/`object-del`/`chardev-add`/`chardev-remove`/`set_link`/`block_resize`/`block_set_io_throttle`/`blockdev-change-medium`/`blockdev-open-tray`/`blockdev-remove-medium`）、快照/迁移/块作业（`migrate`/`migrate_cancel`/`migrate-set-capabilities`/`query-migrate`/`drive-mirror`/`block-job-complete`/`block-job-cancel`/`query-block-jobs`/`getfd`）、查询与控制台（`query-cpus-fast`/`query-iothreads`/`query-hotpluggable-cpus`/`query-memory-devices`/`query-memory-size-summary`/`query-block`/`query-blockstats`/`query-named-block-nodes`/`query-pci`/`qom-list`/`qom-get`/`query-vnc`/`set_password`/`expire_password`/`screendump`）、自研扩展（`x-memtier-enable/disable/query/query-heat/set-policy`、CBT 位图导出导入、CDP 采集用的 `cdp-attach/detach/checkpoint/resume/query-cdp`）。

### 5.2 重启无损重连与代数栅栏（Generation Fence）

**不变量**：任何时刻杀掉或重启 `lictord`，正在运行的 VM 零感知；`lictord` 启动后自动接管全部存量 VM。

1. **进程隔离**：QEMU 在 `exec` 前经 `systemd-run --scope` 放入独立 `vm-<uuid>.scope`（浮动 VM 挂 `machine-shared.slice`，绑核/独占 VM 挂 `machine.slice`）；`xvirt-lictor.service` 设 `KillMode=process`。
2. **代数栅栏（`vm_gen: u64`）**：
   - `begin_launch(uuid)` 递增代数并置 `launching` 标记；
   - 旧连接的 `_on_conn_close` 触发时，若连接携带的 `gen != current_gen` 或处于 `launching`，立即静默放弃清理与 `shutoff` 上报，杜绝重启/快速重拉起时的旧连接误清理新实例。
3. **重启接管流程（非阻塞后台执行）**：
   - **Step 1**：`lictord` 先完成 `:5560` / `:5561` 绑定并投入请求响应；
   - **Step 2**：读取 `/run/lictor/vms/*.json` 与扫描 `/var/lib/libvirt/qemu/domain-*/monitor.sock`（tmpfs / 本地 `/var/lib`，带超时），并发（`Semaphore(16)`）对每台 VM 执行 QMP `attach(connect_timeout=2s)`；
   - **Step 3**：每台重连成功的 VM 独立异步执行对账：
     - `query-status`：若处于 `-no-shutdown` 的 `shutdown` 态，自动完成 CBT 导出并 `quit`；
     - `query-named-block-nodes`：不碰磁盘即可重建内存 CBT 注册表；
     - 读取 `/run/lictor/console/<uuid>.json` 验证并重新接管存量 `websockify` 进程；
     - 校验存量 QEMU 是否在自己的 `vm-<uuid>.scope` 并按需补全关机排序 drop-in；
     - 读取 `/run/lictor/cdp/` 下的采集运行状态，按运行索引核验每块盘的 `cdp-recorder` 是否还在，恢复周期同步点（§5.4）；同样核验回迁中磁盘的 `nbdkit`；
   - **Step 4**：检查 `/run/lictor/ops/*.json` 中被打断的复合任务（在线迁移 / 块镜像 / 内存快照），通过 `query-migrate` / `query-block-jobs` 判定实际状态：已完成的标终态、进行中的继续跟踪或按策略安全取消回滚，避免任务永远悬空；
   - **Step 5**：后台每 5 秒执行增量 `scan_and_reconcile`（并发 + 单台退避），发现外部启动或短暂断连恢复的 VM。

### 5.3 `xvirt-tools` 通道管理与 `kestrel` 指标直推

- **`crates/lictor-xvt`**：
  - 扫描 `/run/libvirt/qemu/channel/<uuid>/xvirt-tools.0`（放异步任务并发探测，`Semaphore(16)`）；
  - 严格对齐 `XVIRT_TOOLS_PROTOCOL` v1（NDJSON、1 MiB 帧上限、`hello` 握手、`10s` ping / `20s` 单调时钟 pong 超时）；
  - `attach` 成功后异步拉取 `agent.ping`、`ip.list`、`os.info` 推 `vm.guest.state`；每 30 秒并发刷新 `ip.list`；`disconnect` 立即推 `tools_running=false`；
  - `evt:metrics.tick` 按每 VM 令牌桶限流（≥ 1s 间隔、burst 10）转发 `vm.guest.metrics`。
- **`crates/lictor-metrics`**：
  - 直接依赖工作区内现有的 Rust `kestrel` SDK（`kestrel/sdk/rust`），每 30 秒热重载 `/etc/xvirt/kestrel.conf`（支持主目标 + 本机镜像目标）；
  - 每 10 秒一拍并发采集全部已 attach VM（受单 VM QMP 熔断保护），直接读取 cgroup v2 (`cpu.stat` / `memory.current`)、`/sys/class/net/tap-*/statistics`、`/run/petrel/vhost/<escaped_vol>.stats` 与异步 QMP `query-blockstats`；
  - 保持 `vm.v1` / `vmdisk.v1` / `vmnic.v1` 字段表与对象键转义规则 100% 不变，保障 `ferrovirt` 查询与告警规则无缝衔接。

### 5.4 CDP 采集与回迁中的磁盘（`lictor-vm/cdp_capture.rs`、`cdp_restore.rs`）

这两块在现行 Python 版里已经实现并有调用方（`support/cdpcapture.py` 1178 行、`support/cdprestore.py`；`legatus` 的 `dr/capture.rs` 调 `cdp_capture_set` / `cdp_capture_status`），Rust 版按等价行为移植，磁盘上的文件格式与路径不变，保证切换前后同一台虚拟机的采集能接上。设计依据见 [`docs/vm-cdp-capture-design.md`](vm-cdp-capture-design.md)。

**采集（`cdp_capture.rs`）**：

- **配置与运行记录**：`cdp_capture_set` 把配置写进虚拟机目录的 `cdp.json`（走 `atomic_write`），虚拟机在运行时立即开启或关闭；每块盘本代的运行记录在 `cdp-run.json`；运行时状态在 `/run/lictor/cdp/`。
- **开机前挂接**：`start_vm` 在 `cont` 之前、位图导入之后，给每块受保护的盘拉起一个 `cdp-recorder`、发 `cdp-attach`、定好这一代的起点（`continue` / `raw` / `chain`，写进 `START`）、打第一个整机同步点。配置为 `refuse` 时挂接失败则拒绝开机，否则不带采集开机并上报降级。
- **周期同步点**：现在是一个后台线程每 5s 一拍。Rust 版改成每台受保护虚拟机一个协程，周期 `cdp-checkpoint`、检查采集是否还在；挂不上或中途丢了的按 30s → 600s 退避重试。受 §4.2 的单 VM QMP 熔断保护，一台卡死不影响其他虚拟机打点。同步点时间戳取“当前时间”与“上次用过的加一秒”中较大的一个（这里用墙上时间当标签是有意的，不属于 S-9 约束的超时类用途）。
- **关机收尾**：客户机关机、QEMU 退出前完整结束这一代并写 `END`（挂在 §5.1 的 `finalize_guest_shutdown`）；QEMU 已经不在的各条路径上，让记录服务把共享内存里剩下的写完再清场，不写 `END`。这一步要纳入 S-12：只有确证 QEMU 已退出才做。
- **拦截**：正在采集的虚拟机拒绝 `migrate_export`、`migrate_out`、`storage_mirror_start`、`vm_disk_detach`、`vm_disk_resize`（第一期未实现交接）。拦截表放在 action 注册处统一检查，不散在各业务函数里。
- **辅助进程**：`cdp-recorder` 经 `ManagedProcess` 脱钩拉起，`(pid, starttime)` 记入运行索引（S-4），停止超时 30s。现行代码未做的“记录服务并入虚拟机的资源组”在 Rust 版一并做掉：拉起时直接放进 `vm-<uuid>.scope`。

**回迁中的磁盘（`cdp_restore.rs`）**：

- `start_vm` 时看每块 raw 文件盘旁边有没有未完成的 `<盘>.cdprestore`，有就先拉起 `nbdkit`（cdprestore 插件），再把这块盘的存储节点换成 NBD，节点名不变。虚拟机停下后停掉 `nbdkit`。读 `.cdprestore` 属于按盘路径的定点读取，不扫目录，符合 S-1。
- 回迁期间拒绝 `snapshot_create`、`snapshot_revert`、`storage_mirror_start`、`migrate_export`、`migrate_out`、`vm_disk_resize`、`vm_disk_detach`，与采集的拦截表合并成一张。

现行实现里标明未做的项（采集的在线迁移与存储迁移交接、降级后自动升级、回迁完成后在线换回直接打开文件等）不在本次重构范围，Rust 版保持同样的边界。

---

## 6. Libvirt Domain XML 兼容层与 QEMU 命令行构建

### 6.1 兼容范围

`crates/lictor-xml` 完整实现现行 `support/guest_config.py`（38 个模型类）与 `support/qemu_command.py` 的解析、修改与命令行生成能力，**保持与现有 `ferrovirt` / `legatus` 生成的 libvirt 风格 `config.xml` 字节级兼容**：

| XML 域 | 必须兼容的元素与语义 |
|---|---|
| **基础与计算** | `<domain type='kvm'>`、`<name>`、`<uuid>`、`<memory>`、`<currentMemory>`、`<maxMemory slots=..>`、`<vcpu current=..>`、`<memoryBacking>`（hugepages 2M/1G、memfd/shared、anon）、`<os>`（BIOS / UEFI `OVMF_CODE` / `nvram` / `<boot dev=..>` 转 `bootindex`）、`<features>`（`acpi`/`apic`/`pae`/`hyperv` 全套 Windows 优化标志）、`<cpu>`（`host-passthrough` / `host-model` / `custom`、`topology`、`feature`、`numa/cell` 及距离表）、`<clock>`（`utc`/`localtime` + `rtc`/`pit`/`hpet`/`hypervclock`/`kvmclock` timers）、`<on_poweroff/reboot/crash>`、`<pm>` |
| **控制器与地址** | `pci`（`pcie-root`、`pcie-root-port`、`pci-bridge`）、`sata`、`scsi`（`virtio-scsi`）、`usb`（`qemu-xhci`）、`virtio-serial`；完整支持 `pci`、`drive`、`usb`、`virtio-serial` 设备地址与 `<alias>` |
| **存储设备** | `<disk>`：`file`/`block`/`network`、`disk`/`cdrom`、`raw`/`qcow2`、`virtio`/`scsi`/`sata`/`ide`、`cache`/`io`/`discard`/`detect_zeroes`、`<iotune>`（IOPS/BPS 基础与突发上限）、`<backingStore>`、`<boot order=..>`；兼容 **Petrel**（`petrel-disks.json` → `vhost-user-blk-pci`）、**Fulmar**（`fulmar:` 驱动）、**CDP 回迁**（检测 `<disk>.cdprestore` 自动拉起 `nbdkit-cdprestore-plugin` 将存储节点切为 `nbd`） |
| **网络设备** | `<interface>`：`bridge`（OVS / Linux Bridge 按主机实际桥类型探测）、`<mac>`、`<model>`（`virtio`/`e1000`/`rtl8139`）、`<virtualport type='openvswitch'/>`、`<vlan>` + xvirt 扩展 `trunk` 范围、`<bandwidth>`（`tc` 限速）、`<link state='down'/>`、多队列 `queues` + `vhost` 数据面记录（`netdp`）、MTU 自动对齐上行桥 |
| **直通与外设** | `<hostdev>`（PCI `vfio-pci` 绑定含 IOMMU 组校验、SR-IOV VF MAC/VLAN 配置、USB 直通）、`<graphics type='vnc'>`、`<video>`（`virtio`/`qxl`/`vga`）、`<serial>`、`<console>`、`<channel>`（`xvirt-tools.0`、`org.qemu.guest_agent.0`）、`<input>`（PS/2 + USB tablet）、`<watchdog>`（`i6300esb`/`itco`）、`<rng>`、`<tpm>`（`swtpm` 1.2 `tpm-tis` / 2.0 `tpm-crb`）、`<iommu>`、`<memballoon>`、`<sound>`/`<audio>`/`<redirdev>`/`<filesystem>` |
| **Sidecar 联动** | `placement.json`（CPU 独占/共享、NUMA 绑定、vNUMA 单元映射、IO 伴随核、内存后端）、`memtier.json`（启动 `-S` 后 `x-memtier-enable` 或恢复态 `x-memtier-set-policy`）、`petrel-disks.json`、`<盘>.cdprestore`（回迁中的盘改经 NBD）、`cdp.json`（开机前挂接采集，§5.4） |

### 6.2 解析与容错原则

- **保留原始 XML 树，只改已识别的节点**。强类型反序列化会丢掉不认识的属性和子节点，不能用来做写回，所以分两层：
  - **读**：用 `quick-xml` 把 `config.xml` 读成一棵保留全部内容的通用树（元素、属性及其顺序、文本、注释），再从树上取出强类型的只读视图（对应现行 38 个模型类）供命令行构建使用。不认识的节点留在树上，视图里看不到，也不报错。
  - **写**：在线改配落盘、迁移导出等要改 `config.xml` 的地方，直接改树上对应的节点再序列化，不经过“强类型结构 → 重新生成整份 XML”。没碰过的节点原样写回。
  - **验收**：黄金样例全部做“读入 → 不改 → 写出”的往返测试，要求与输入逐字节相同；另加带未知扩展标签的样例，验证修改一个已识别节点后其余内容不变。§6.1 说的字节级兼容以这两项测试为准。
- 所有路径字段进入解析器后立即经 `path_guard` 校验（禁止 `..`、NUL、非预期 symlink 逃逸 `/datastore`），与现行 CTL-L03 安全策略一致。

### 6.3 黄金对拍测试（防 QEMU 命令行回归）

`crates/lictor-xml` 设计为**纯函数库（无系统副作用）**：输入 `(config.xml, placement.json, petrel-disks.json, host_facts)` → 输出标准 `QemuArgv` 与宿主准备清单。

- 现行 `QemuLauncher.build()` 是否有系统副作用（建 tap、拉辅助进程）要在 M0 先查清；有的话先在 Python 侧拆出只算命令行的入口，再导基线，否则基线只能在实机上生成。
- 在重构开始前，先用现行 Python `QemuLauncher.build()` 针对 **50+ 覆盖全特性组合的 fixture**（BIOS/UEFI、Linux/Windows Hyper-V、q35/i440fx、多盘厚薄/CDROM/Petrel/Fulmar/CDP 回迁、OVS/Linux 桥/access/trunk/多队列、SR-IOV/PCI/USB 直通、vTPM 2.0、vNUMA/大页/独占绑核、incoming 迁移与内存快照恢复）生成**黄金基线**。
- Rust `lictor-xml` 必须逐项通过参数级语义等价对拍，并接入 CI 门禁，确保跨语言版本的在线迁移（Python 源 ↔ Rust 目的）设备布局、PCI 地址与机器配置 100% 一致。

---

## 7. Action 全景清单与模块映射

覆盖现行 Python `lictor` 已注册的 5 组 Controller（`vm`、`device`、`xvirt_tools`、`snapshot`、`aegis`）中仍有调用方的全部 Action。调用方清单以 `legatus` 的 `modules/vm.rs`（`FORWARDED` 表与三个电源动作）、`device/mod.rs`、`aegis/mod.rs`、`dr/capture.rs`、`memtier_ctrl` 为准，M0 再核一遍 `ferrovirt`、`praesidium` 有没有绕过 `legatus` 的调用：

| 业务域 | Action 清单 | 并发 Lane | VM 锁级别 | 支持取消 |
|---|---|---|---|---|
| **状态与查询** | `vm_status`、`list_vm_states`、`vm_placement_status`、`memtier_query`、`memtier_query_heat`、`xvt_status`、`cdp_capture_status` | `FastQuery` | `None` | 否（短操作） |
| **电源与生命周期** | `start_vm`、`poweroff_vm`、`stop_vm`、`shutdown_vm`、`reset_vm`、`suspend_vm`、`resume_vm` | `Lifecycle` | `Write`（`force=true` 为 `ForcePreempt`） | 排队中可取消 |
| **在线改配与热插拔** | `update_vm_live`、`vm_live_preflight`、`vm_disk_attach`、`vm_disk_detach`、`vm_disk_resize`、`vm_disk_throttle`、`vm_cdrom_change`、`vm_nic_attach`、`vm_nic_detach`、`vm_nic_set_link`、`vm_nic_bandwidth`、`vm_cpu_hotplug`、`vm_mem_hotplug`、`vm_hostdev_attach`、`vm_hostdev_detach` | `MutateLive` | `Write` | 排队中可取消 |
| **放置与内存分层** | `vm_placement_set`、`vm_pin_vcpus`、`vm_unpin_vcpus`、`vm_apply_placement`、`memtier_set_policy`、`memtier_disable` | `MutateLive` | `Write` | 排队中可取消 |
| **控制台与截图** | `start_console_proxy`、`stop_console_proxy`、`vm_screenshot` | `MutateLive` | `None` | 否（短操作） |
| **快照与克隆** | `snapshot_create`、`snapshot_revert`、`snapshot_delete`、`snapshot_reconcile`、`petrel_clone_disks`、`petrel_delete_vols`、`clone_release` | `HeavyJob` | `Write` | `snapshot_create`（内存写盘阶段）支持运行中取消并回滚 |
| **在线迁移** | `migrate_export`、`migrate_incoming`、`migrate_out`、`migrate_finish`、`migrate_cleanup`、`migrate_abort`、`migrate_resume_source` | `HeavyJob` | `Write` | `migrate_out` 支持运行中取消；`migrate_finish` 临界不可取消 |
| **迁移/镜像取消** | `migrate_cancel`、`storage_mirror_cancel` | `MutateLive` | **`BypassCancel`** | — |
| **存储镜像迁移** | `storage_mirror_start`、`storage_mirror_pause_snapshot`、`storage_mirror_complete`、`storage_mirror_complete_all` | `HeavyJob` | `Write` | `storage_mirror_start` 支持运行中取消；`complete_all` 临界不可取消 |
| **Guest 工具** | `xvt_attach`、`xvt_detach`、`xvt_exec` | `MutateLive` | `None` | 支持超时 |
| **备份 CBT** | `aegis_cbt_live_enable`、`aegis_cbt_live_remove`、`aegis_cbt_live_export`、`aegis_cbt_live_clear`、`aegis_cbt_live_checkpoint` | `MutateLive` | `Write`（含 per-VM CBT 序列保护） | 排队中可取消 |
| **直通设备** | `host_passthrough_devices`、`release_pci_passthrough`（`legatus` 的 `device` 模块仍转给 `lictor`；去留见 §10 第 5 项） | `FastQuery` / `MutateLive` | 按设备 | 否（短操作） |
| **容灾 CDP 采集** | `cdp_capture_set`（写配置，运行中立即开启或关闭）、`cdp_capture_status`（§5.4） | `MutateLive` / `FastQuery` | `Write` / `None` | 排队中可取消 |

**不移植的 Action**（Python 版里注册了，但调用方已不经过 `lictor`）：`create_vm`、`update_vm`、`delete_vm`、`probe_iso`、`build_answer_file`、`pack_oem_iso`、`scan_storage_adapters`、`scan_storage_devices`、`scan_device`。它们由 `legatus` 本地处理（§2.2）。Rust `lictord` 收到这些名字按未知 action 返回错误。

**受保护或回迁中虚拟机的拦截**：上表中的 `migrate_export`、`migrate_out`、`storage_mirror_start`、`vm_disk_detach`、`vm_disk_resize`、`snapshot_create`、`snapshot_revert` 在进入业务前先查 §5.4 的拦截表。

---

## 8. 代码结构与 Crate 分层

独立仓库（或沿用 `lictor` 仓库新建 Rust workspace，过渡期共存，切换后归档 Python 源码），以 `legatus-core` 为基础（差距与共享方式见 §3.5）并保持单向依赖：

```text
lictor/
  Cargo.toml
  crates/
    lictor-core/          # 共享框架之上的薄包装（或共享仓本身，见 §3.5）：ZMQ 收发线程、协议信封、分桶调度、
                          # VmKeyLock、CancellationToken、ManagedProcess(抗 D 态)、
                          # 限频 EventBus、atomic_write、tmpfs 运行索引、errcodes.rs
    lictor-xml/           # 纯函数：libvirt Domain XML 解析/写回、QEMU argv 构建、路径守卫、
                          # 黄金对拍测试套件（零系统副作用）
    lictor-qmp/           # 全异步 QMP 客户端、SCM_RIGHTS fd 透传、EventWaiter、
                          # MonitorManager、代数栅栏、熔断器、EventRouter
    lictor-xvt/           # 全异步 xvirt-tools 客户端、单调时钟心跳、管理器与事件桥接
    lictor-vm/            # 核心业务模块：
      ├── lifecycle.rs    #   launch_vm / poweroff / stop / reset / suspend / resume / status / list_vm_states
      ├── live_ops.rs     #   14 种在线热插拔预检、执行与失败原子回滚
      ├── snapshot.rs     #   在线/离线/内存/分层/Petrel/Fulmar 快照与回滚
      ├── migration.rs    #   在线迁移源/目的全步骤
      ├── storage_mig.rs  #   drive-mirror 存储迁移
      ├── cbt.rs          #   Aegis CBT 位图导入/导出/sidecar 校验/在线导出
      ├── memtier.rs      #   memtier QMP 封装与 backing 管理
      ├── placement.rs    #   systemd scope、vCPU 1:1 绑核、IO 伴随核、vNUMA
      ├── console.rs      #   websockify 托管（/run/lictor/console）、一次性 VNC 密码、截图
      ├── net.rs          #   tap 建删、OVS/Linux 桥接入、VLAN/trunk、tc 限速、SR-IOV/VFIO
      ├── cdp_capture.rs  #   CDP 采集：cdp.json、开机前挂接、周期同步点、关机收尾、cdp-recorder 托管（§5.4）
      ├── cdp_restore.rs  #   回迁中的磁盘：.cdprestore 检测、nbdkit 托管、存储节点换 NBD（§5.4）
      ├── guards.rs       #   采集/回迁期间的操作拦截表
      ├── helpers.rs      #   petrel-vhost、swtpm、fulmar 等辅助进程的拉起、索引登记与核验
      └── host_shutdown.rs#   宿主机关机并发排空（抗 D 态）
    lictor-metrics/       # 宿主机侧 VM/盘/网卡采集 + Rust kestrel SDK 直推
  bins/
    lictord/              # 守护进程入口（装配、信号优雅停机、重启接管）
    lictor-cli/           # CLI 二进制 `lictor`（供 concilium RA / 排障 / host-shutdown）
    lictor-qmp-cli/       # 独立 QMP 排障工具 `lictor-qmp`
  ra/
    xvirt-vm/             # concilium 的生产 RA 脚本（从 hyper-agent/ra/xvirt-vm 迁入）
  tests/
    golden/               # 50+ libvirt XML + sidecar → QEMU argv 黄金对拍样例
    chaos/                # 极端故障注入测试（卡死 fake-QEMU、D 态子进程、事件风暴、重连）
```

**分层与工程规范**：
- 依赖严格单向：`bins/*` → `lictor-vm` / `lictor-metrics` → `lictor-qmp` / `lictor-xvt` / `lictor-xml` → `lictor-core`；**`lictor-qmp` 绝不反向依赖 `lictor-vm`**（退出清理通过注册异步回调 trait 注入，彻底解决原 D-7 循环依赖）。
- 错误码接入 `ferrostack/errcodes/gen.py`，直接生成 `crates/lictor-core/src/errcodes.rs`，保证 8 位数字错误码与 `ferrovirt`/`legatus`/`xvirt-client` 单一真源一致。
- 接入 `ferrostack/tools/arch-audit/collect.py` 静态门禁：单文件 ≤ 1500 行、单函数 ≤ 150 行、生产路径禁 `unwrap()`/`expect()`、禁同步 `std::process::Command` 绕过 `ManagedProcess`、无界 channel 为 0。

---

## 9. 分阶段实施、灰度与验收计划

借鉴 `legatus` 替换 `hyper-agent` 的成功节奏，采用**先立标尺、先换外围、再分层替换、最后混沌验证切换**的路线：

| 阶段 | 预计周期 | 交付内容 | 退出门禁 |
|---|---:|---|---|
| **M0：基线与 CLI 先行** | 1–2 周 | 1) 冻结接口契约：按 §7 的调用方清单核对，并查 `ferrovirt`、`praesidium` 有没有绕过 `legatus` 调 `lictor` 的路径；<br>2) 查清 `QemuLauncher.build()` 的副作用，从 Python `lictor` 导出 50+ 黄金 XML→argv 样例；<br>3) 交付独立 Rust **`lictor` CLI**（替代 `lictor/cli.py`）；<br>4) 把 `xvirt-vm` RA 脚本从 `hyper-agent` 包迁到 `xvirt-lictor` 包（§2.3）；<br>5) 定下 §10 第 1 项（框架共享方式） | Rust `lictor` CLI 在实机对接 Python `lictord` 与 `concilium` RA 通过，`concilium` 单次状态探活降至 < 5 ms；RA 由 `xvirt-lictor` 包安装后 HA 启停回归通过 |
| **M1：核心框架与抗故障底座** | 3 周 | 第 1 周：按 §3.5 抽出共享框架并完成调度、按键互斥、子进程三处改动；<br>其后：`lictor-core`（异步日志、tmpfs 运行索引含辅助进程）、`lictor-qmp`（含 `SCM_RIGHTS`、断连重连、熔断、事件限频）、`lictor-xvt`、`lictor-metrics`（Rust `kestrel`） | `legatus` 单测与 `PIPE-FS-LEGATUS-CI` 在框架改动后全过；`lictor` 单元测试全过；用 Mock 卡死 QEMU、64 KiB+ 大帧、事件洪泛、`kill -9` 重连压测全部通过 |
| **M2：XML 兼容与 VM 生命周期** | 4 周 | `lictor-xml`（对应 `guest_config.py` + `qemu_command.py` 约 4600 行）+ `lifecycle` + `placement` + `net` + `console` + `memtier`（含 Petrel 后端）+ `host_shutdown` + `cdp_restore`（开机路径上的回迁盘接入） | 50+ 黄金 XML→argv 对拍 **100% 通过**，往返测试逐字节一致；实机跑通开机/关机/强制断电/绑核/大页/vNUMA/memtier/noVNC/截图/`kestrel` 指标/宿主机关机排空/回迁中磁盘开机 |
| **M3a：热插拔、快照与 CBT** | 3 周 | `live_ops`（14 类热插拔）、`snapshot`（磁盘/内存/分层/Petrel/Fulmar，现行 2340 行）、`cbt` | 覆盖全部失败回滚路径单测；实机跑通热插拔、快照建/回滚/删、Aegis 增量备份 |
| **M3b：迁移与 CDP 采集** | 3 周 | `migration`、`storage_mig`、`cdp_capture`（现行 1178 行）、采集/回迁拦截表；补齐 §9.2 登记的 Python 侧新增改动 | 实机跑通在线迁移、存储迁移、受保护虚拟机开机挂接/周期同步点/关机收尾；`legatus` 的 `dr` 模块对接通过 |
| **M4：混沌验收与灰度切换** | 2 周 | 1) 执行 §9.1 全部极端故障注入验收；<br>2) 跑通 `xvirt-autotest` 全量回归；<br>3) 打新 `xvirt-lictor` deb 包（保留 `xvirt-lictor-py` 一版本回退能力），资源压测对标后默认切换并最终卸载 `hyper-agent` 包 | 混沌验收 100% 通过；全量回归 0 回归；空闲线程 ≤ 8、RSS ≤ 20 MiB；Python ↔ Rust 跨主机在线迁移双向通过；`hyper-agent` 包卸载后 HA 与内存分层回归通过 |

合计 16–17 周（v0.1 估的是 8–11 周）。上调的原因：CDP 采集与回迁原先没算进去；框架要先改；`guest.py`（4130 行）、`snapshot.py`、XML 与命令行三块各自都要实机跑通才算过，每块 2–3 周不够。去掉不移植的离线与扫描类 action 省下的量已经算在内。

### 9.1 极端场景混沌验收清单（M4 必须实机通过）

1. **坏存储池 / D 态隔离测试**：挂载人为卡死（iptables DROP NFS 或 `dm-delay`/`dm-flakey`）的故障 datastore，在其上放 2 台 VM，另在健康本地盘放 5 台 VM：
   - 重启 `lictord` → 3 秒内恢复 `:5560` 服务；
   - 操作健康盘 5 台 VM 启停/热插拔/查状态 → 全部正常成功、无超时；
   - 触发坏盘上的 `qemu-img`/快照超时 → 超时后 ≤ 2s 释放任务槽位并返回含 D 态诊断的错误，进程线程池不泄漏；
   - 宿主机执行 `lictor host-shutdown` → 健康盘 5 台 VM 全部优雅关机，坏盘 VM 超时报告 D 态后按期退出不卡死关机。
2. **QEMU 卡死（`kill -STOP <qemu_pid>`）测试**：
   - 冻结 3 台 QEMU，连续高频调用 `vm_status`、`list_vm_states`、`memtier_query` 5 分钟：
   - 验证无 fd 泄漏（`/proc/<lictord>/fd` 稳定）、无协程堆积、`list_vm_states` 在总预算内返回、其余健康 VM 的 QMP 事件（如重启/暂停）接收延迟 < 50 ms、健康 VM `kestrel` 指标不断流；
   - `kill -CONT <qemu_pid>` 恢复后，被熔断的 VM 在退避周期内自动恢复正常监控与操作。
3. **事件风暴测试**：制造单台 VM 高频 `BLOCK_IO_ERROR`（> 500 条/秒），同时对另一台健康 VM 连续执行暂停/恢复/关机：验证健康 VM 的 `vm.state_changed` 100% 送达 `legatus` 与 `ferrovirt`，无丢帧。
4. **资源高压与准入保护测试**：并发灌入 500 个请求（含慢操作与查询）：验证超限立即返回 `E_BUSY`、`FastQuery` 保命查询仍可正常响应、线程数严格 ≤ 上限、RSS 平稳不 OOM。
5. **高负载假阴防误杀测试**：宿主机施加高 CPU/IO 压力并人为触发 QMP 瞬断：验证 `lictord` 确认 QEMU 存活后自动重连，绝不误发 `shutoff`、绝不误删活 VM 的 tap 或 `petrel-vhost`。
6. **重启重连与跨版本互迁测试**：
   - 运行 10 台 VM（含开启 VNC、开启 CBT、正在进行在线迁移/存储镜像），`kill -9 lictord` 由 systemd 自动拉起：验证所有 VM 零中断、5 秒内全部重连 QMP、存量 `websockify` 可继续管理、在途任务有明确状态收口；
   - 节点 A（Python `lictor`）↔ 节点 B（Rust `lictord`）双向在线迁移成功。

### 9.2 重构期间 Python 版的改动规则

重构期间 Python `lictor` 仍是线上版本，而且还在进功能（采集第一期的 `bee94f6`、`bcc1f8a` 就是 2026-12-09 当天进的）。不加约束，Rust 版会一直追不上。规则：

1. **缺陷修复照常进 Python 版**。每个修复在提交说明里注明是否影响 Rust 侧，并在 Cairn 登记一条“Rust 侧同步”待办，关联到对应阶段。
2. **新功能默认不进 Python 版**，等 Rust 版对应模块完成后直接做在 Rust 版上。确实等不了的（如容灾线上已排期的采集后续几期）可以进 Python 版，但同样登记待办，并在 M3b 的退出门禁里核销。
3. **黄金基线跟着走**：Python 侧任何改动了 QEMU 命令行的提交，必须同时重新导出受影响的黄金样例。
4. **对外契约冻结**：M0 冻结之后，action 的名字、参数、返回与事件格式的改动必须两边同时改，或推迟到切换之后。
5. M4 切换前做一次清点：Python 仓自 M0 冻结点以来的全部提交逐条对照，确认每条都已在 Rust 侧落地或明确不需要。

新功能冻结到什么程度是取舍，列为 §10 第 7 项待确认。

---

## 10. 立项前待确认决策项

1. **仓库组织方式与框架共享**（M1 开工前必须定）：`lictor` 的 Rust 代码放哪（新建 `lictor-rs`，或原 `lictor` 仓的 `rust/` 目录）？`legatus-core` 是否抽成独立共享仓？**建议**：抽成共享仓，理由见 §3.5；`lictor` 代码放原仓 `rust/` 目录，过渡期与 Python 源码共存、同一条流水线出两个包。
2. ~~离线与扫描类 Action 清理边界~~ **已有结论**：核对 `legatus` 代码，`create_vm`、`update_vm`、`delete_vm`、`probe_iso`、`build_answer_file`、`pack_oem_iso` 由 `vm_offline` 模块本地处理，三个 `scan_*` 由 `device` 模块本地处理，Rust `lictor` 不再实现（§2.2、§7）。剩余动作：M0 核一遍 `ferrovirt`、`praesidium` 没有绕过 `legatus` 的调用。
3. **`memtier` Petrel 后端（SYS-36）归属**：收归 `legatus` 在 `start_vm` 前后编排，还是迁入 `lictor-vm/memtier.rs`？**建议**：放进 `lictor`。它和 QEMU 启停严格同步（现行 `vm/guest.py` 两处调用都在启停路径上），交给 `legatus` 会多出一段跨进程时序，`legatus` 重启时还会和在途的开机交错。
4. **`systemd-run --scope` 超时降级策略**：**建议**默认严格失败（保护管理面 cgroup 与防双启），只对确实没有 systemd 的环境保留显式环境变量开关，不做自动降级。
5. **两个直通设备 action 的去留**（新增）：`host_passthrough_devices`、`release_pci_passthrough` 现在仍由 `legatus` 转给 `lictor`。前者是纯主机枚举，和 `scan_*` 同类；后者要解绑 vfio，需要确认设备没被运行中的虚拟机占用。**建议**：枚举迁到 `legatus`，解绑留在 `lictor`（只有它知道哪些设备正被 QEMU 持有）。
6. **强制断电遇到迁移切换临界区**（新增，§3.3 第 4 条）：等临界区结束（上限 60s）再断电，还是无条件立即杀？本方案取前者，代价是紧急断电最坏要等 60s。HA 隔离（fencing）场景如果要求更短，需要另给一个不等待的入口，并接受该虚拟机可能需要人工处置。
7. **重构期间 Python 版新功能冻结到什么程度**（新增，§9.2）：容灾线（采集后续几期、在线切换）与性能线都还有改 `lictor` 的计划。是按 §9.2 第 2 条“默认不进、例外登记”，还是先把这些做完再启动重构？前者工期可控但两边要对账，后者重构起点更稳但整体推后。
8. **工期**（新增）：§9 重估为 16–17 周，是否接受；不接受的话优先砍哪一块（候选：M4 的 Python ↔ Rust 双向互迁改为只保证 Python → Rust 单向）。

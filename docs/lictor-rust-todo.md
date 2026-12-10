# lictor Rust 版待办清单

| 项 | 内容 |
|---|---|
| 版本 | v0.1（2026-12-09） |
| 基线 | lictor 仓 `main`，Rust 代码到 `1f34317`（迁入 `migrate_incoming`）为止 |
| 设计依据 | [`lictor-rust-design.md`](lictor-rust-design.md)（下文写"设计稿 §x"）、[`lictor-vm-config-spec.md`](lictor-vm-config-spec.md) |
| 用途 | 把还没做的工作拆成可以分给多个 agent 并行做的任务，每项写明依据、落点、做法、测试和依赖 |

本文只列"还没做的"。已经做完的见 lictor 仓 `rust/README.md`。

---

## 1. 现状一句话

框架（协议入口、分发层、通道限流、每台虚拟机一个管理协程、状态表、QMP 客户端与熔断、运行索引、事件出口、
配置文件读写与命令行生成、命令行工具）已经有了并在流水线里通过。业务操作只移植了 9 个：
`start_vm`、`poweroff_vm`/`stop_vm`、`shutdown_vm`、`reset_vm`、`suspend_vm`、`resume_vm`、`migrate_incoming`、
`vm_status`、`list_vm_states`。其余 action 调用时返回"尚未实现"。

到目前为止全部是对着冒充的 QEMU、legatus、systemd-run 测的，**没有在真机上跑过**。

---

## 2. 所有任务共同遵守的约定

接手任何一项之前先读完这一节。

### 2.1 工作方式

1. **开发机不编译不测试。** 只改代码，推送后由 Cairn 流水线 `PIPE-FS-LICTOR-CI` 验证
   （`cd <ferrostack 工作区> && cairn ci run PIPE-FS-LICTOR-CI --wait`）。流水线跑 `cargo test --workspace`
   和三个对拍脚本（`rust/tests/{cli,xml,argv}_parity.py`）。
2. **按 ferrostack 仓 `CLAUDE.md` 的 Cairn 流程走**：开工 `cairn brief`、`cairn work start "<任务号 标题>" --agent <名字>`，
   完成 `cairn work update <WI> --status pending_verification -m "<提交号、流水线结果、没验证的部分>"`。
3. **提交前问人。** 每次提交并推送都要先得到明确同意。
4. **只提交自己改的文件**，用显式路径 `git add`。lictor 仓里常有别人未提交的改动。
5. **行为以 Python 版为准。** 每项任务先把对应的 Python 函数读完再写。发现 Python 版的行为像是缺陷时，
   照搬并在交付说明里指出，不要顺手改；确认是缺陷的用 `cairn issue add --kind bug` 登记。
6. **Python 版还在改。** 设计稿 §9.2 规定重构期间 Python 侧的改动要登记。开工前
   `git log -- <对应的 Python 文件>` 看最近的提交，按最新的移植。下文的行号只是定位用，以函数名为准。
7. **与 Python 版不一样的地方必须写进交付说明**，哪怕是更保守的改动。

### 2.2 代码规则（设计稿 §4、§8，违反的不合并）

| 规则 | 说明 |
|---|---|
| 管理协程不做慢事 | `actor.rs` 里每一步都要在毫秒级结束。等 QMP、等外部命令、读写存储上的文件都放在写操作子任务里 |
| 不扫存储目录 | 运行期、清理、指标、关机路径上禁止 `glob("/datastore/*")` 一类操作，只读运行索引（S-1） |
| 断连不等于退出 | 任何清理（删 tap、停辅助进程、发 `shutoff`）之前必须确证 QEMU 进程已退出（S-12），用 `ProcId::probe()` |
| 超时用单调时钟 | `tokio::time::Instant`，不用 `SystemTime`（S-9） |
| 写文件走原子写 | `lictor_core::fsutil` 里的原子写，不直接 `fs::write` 覆盖配置和记录文件（S-13） |
| 外部命令有超时 | 不用同步的 `std::process::Command` 等命令结束；现在的入口是 `lictor-vm/src/net.rs` 的 `run_for`，任务 F-03 会换成统一执行器 |
| 路径要校验 | 来自请求的目录名、文件名先校验（单段、无 `..`、无符号链接逃逸），参考 `migrate.rs` 的 `valid_segment`、`safe_vm_dir` |
| 失败要回滚 | 改配置或热插拔失败时撤回已做的步骤；只删本次新建的文件；测试里要有失败用例 |
| 尺寸上限 | 单文件 ≤ 1500 行，单函数 ≤ 150 行，生产路径不用 `unwrap()`/`expect()`，不用无界通道 |
| 依赖方向 | `bins/*` → `lictor-vm`、`lictor-metrics` → `lictor-qmp`、`lictor-xvt`、`lictor-xml` → `lictor-core`，不许反向 |

### 2.3 已有的接口（写业务操作时用这些）

| 东西 | 位置 | 说明 |
|---|---|---|
| 写操作的签名 | `lictor-vm/src/op.rs` `OpFn = fn(OpHandle, Value) -> BoxFuture<TaskResult<Value>>` | 一个 action 一个函数 |
| 操作句柄 | `op.rs` `OpHandle` | `qmp(cmd, args, timeout)`、`expect_event(name)`（先登记再发命令）、`wait_monitor`、`check_canceled`/`canceled()`、`critical(fut)`（不可取消临界区）、`progress(pct, msg)`、`report(Report)`、`exited()`/`has_exited()`、`config()`、`uuid()` |
| 注册写操作 | `lictor-vm/src/lifecycle.rs` `write_op(name)` 的 `match` | 加一行 `"action 名" => crate::模块::op_xxx` |
| action 声明 | `lictor-vm/src/actions.rs` `ACTIONS` | 通道、到达方式、超时、`creates_vm`、`offline_ok`、`ok_when_stopped` |
| 配置对象 | `lictor-xml`：`Document::parse`、`VmConfig`、`qemu::build(cfg, spec, facts)` | 改配置文件用 `edit.rs`（改树上的节点，不整份重写） |
| 运行索引 | `lictor-core/src/runindex.rs` `RunEntry`、`StopRecord` | `/run/lictor/vms/<uuid>.json` |
| 进程身份 | `lictor-core/src/procid.rs` `ProcId{pid,starttime}`：`of_pid`、`probe`、`signal`、`kill` | |
| 开机流程 | `lictor-vm/src/start.rs`：`prepare` → `launch_once`/`spawn_qemu` → `launch(h, datastore, incoming)` | |
| 放置 | `lictor-vm/src/placement.rs` | 准入、scope、启动后绑核 |
| 测试台 | `lictor-vm/src/start_tests.rs` 的 `Bed`、`FakeLegatus`；`tests/fake_qemu.py`、`tests/fake_systemd_run.py` | 新操作的端到端测试照这个写；冒充 QEMU 不认识的 QMP 命令要在 `fake_qemu.py` 里补 |

### 2.4 并行时会撞车的文件

多个任务都要改下面这些文件。规则：**每个任务的业务代码放进自己的新文件**，对共享文件只做"加一行"式的改动，
推送前 `git pull --rebase`。

| 文件 | 谁会改 | 怎么避免冲突 |
|---|---|---|
| `lictor-vm/src/lifecycle.rs` 的 `write_op` | 所有新增写操作 | 每个 action 一行，按字母序插入 |
| `lictor-vm/src/actions.rs` | 补声明的任务 | 由 F-02 一次补齐，其他任务不动 |
| `lictor-vm/src/start.rs` | 所有"开机路径部件"任务 | 先做 F-01（挂接点），之后各部件只往挂接点里登记 |
| `lictor-vm/src/actor.rs`、`op.rs` | 框架任务 | 只有第 4 节的框架任务可以改；业务任务需要新能力时提给框架任务的负责人 |
| `lictor-core/src/runindex.rs` `RunEntry` | 要登记辅助进程的任务 | 由 F-01 一次加好 `helpers` 等字段 |
| `lictor-vm/tests/fake_qemu.py` | 几乎所有任务 | 每条 QMP 命令一个独立的处理分支，不改已有分支的行为 |
| `rust/README.md` | 所有任务 | 只改自己那一条状态 |

### 2.5 每项任务的交付物

1. 代码与单元测试；有流程的再加对着冒充 QEMU 的端到端测试，**至少一条失败用例**。
2. `rust/README.md` 里对应的状态行。
3. 交付说明：做了什么、与 Python 版的差异、没有验证的部分（真机上才能验的列出来）。
4. 流水线通过的记录。

---

## 3. 任务总表与先后关系

"波次"表示可以同时开工的一组。同一波次内的任务互不依赖。

| 任务 | 内容 | 波次 | 依赖 | 规模 |
|---|---|---:|---|---|
| **F-01** | 开机挂接点与辅助进程登记 | 0 | — | 中 |
| **F-02** | 分发层补齐：控制消息、旁路、主机级、离线路径；补全 action 声明 | 0 | — | 中 |
| **F-03** | 外部命令统一执行器与 D 状态处理 | 0 | — | 中 |
| **F-04** | 接管不在运行索引里的虚拟机 | 1 | — | 中 |
| **F-05** | 复合操作的状态落盘与重启后收口 | 1 | F-02 | 中 |
| **F-06** | QMP 随命令传文件描述符 | 1 | — | 小 |
| **F-07** | 采集与回迁期间的操作拦截表 | 1 | — | 小 |
| **F-08** | 错误码接入统一生成器 | 1 | — | 小 |
| **F-09** | 守护进程收尾：服务单元、打包、主机关机排空、QMP 排障工具 | 2 | F-04 | 中 |
| **M-01** | 迁移目的端：完成与放弃 | 1 | — | 小 |
| **M-02** | 迁移源端：导出 | 1 | F-07 | 中 |
| **M-03** | 迁移源端：迁出与取消 | 2 | F-02、F-05、M-02 | 中 |
| **M-04** | 迁移源端：清理与恢复源端 | 2 | M-03 | 小 |
| **S-01** | 开机部件：虚拟 TPM | 1 | F-01 | 小 |
| **S-02** | 开机部件：Petrel 盘 | 1 | F-01、F-03 | 中 |
| **S-03** | 开机部件：回迁中的磁盘 | 1 | F-01、F-03 | 中 |
| **S-04** | 开机部件：变更位图（CBT）导入与在线操作 | 1 | F-01 | 大 |
| **S-05** | 开机部件：内存分层与四个内存分层 action | 1 | F-01 | 中 |
| **S-06** | 开机部件：PCI 与网卡直通 | 1 | F-01 | 中 |
| **S-07** | 开机部件：临时挂载的安装光盘；已在运行时的开机请求 | 1 | F-01 | 小 |
| **S-08** | 开机部件：CDP 采集 | 2 | F-01、F-03、F-07、S-04 | 大 |
| **P-01** | 放置：状态查询、运行中改放置、接管时补 scope | 1 | — | 中 |
| **L-01** | 在线改配的框架：预检、执行、回滚、配置写回 | 1 | F-02 | 中 |
| **L-02** | 热插拔：磁盘类 | 2 | L-01、F-07 | 大 |
| **L-03** | 热插拔：网卡类 | 2 | L-01、F-06 | 中 |
| **L-04** | 热插拔：CPU、内存 | 2 | L-01、P-01 | 中 |
| **L-05** | 热插拔：直通设备、光盘换盘 | 2 | L-01、S-06 | 小 |
| **N-01** | 快照：磁盘快照（在线与离线） | 2 | F-02、F-03、F-05、F-07 | 大 |
| **N-02** | 快照：带内存的快照与恢复 | 3 | N-01、F-06 | 大 |
| **N-03** | Petrel 克隆与卷删除、克隆释放 | 2 | F-02、F-03 | 中 |
| **G-01** | 存储迁移 | 2 | F-02、F-05、F-07 | 中 |
| **C-01** | 控制台代理与截图 | 2 | F-01、F-02 | 中 |
| **X-01** | 客户机工具通道 `lictor-xvt` | 1 | F-02 | 大 |
| **K-01** | 指标采集与推送 `lictor-metrics` | 1 | — | 大 |
| **V-01** | 真机验证 | 贯穿 | 各项完成后 | — |

建议的人手分配：波次 0 的三项由一到两个 agent 先做完并推送，其余 agent 再从波次 1 各领一项。
波次 0 没完成时可以先做的只有 F-04、F-06、F-07、F-08、M-01、P-01、K-01。

---

## 4. 框架任务

### F-01 开机挂接点与辅助进程登记

**目标**：让后面八个"开机部件"任务各写各的文件，不在 `start.rs` 里互相冲突；让辅助进程
（`swtpm`、`petrel-vhost`、`nbdkit`、`cdp-recorder`、`websockify`）有统一的登记、接管和清理。

**现状**：`start.rs` 的 `unported()` 发现配置里用到未移植的部件就拒绝开机。运行索引 `RunEntry` 只登记了 tap。

**做法**：

1. 在 `lictor-vm/src/` 新建 `helpers.rs`：定义辅助进程记录 `Helper{kind, pid, starttime, sock, extra}`，
   提供"拉起并登记""按记录核验是否还活着""停止（先 TERM 后 KILL，带超时）"三个函数。拉起时放进这台虚拟机的
   scope（设计稿 §5.4 要求记录服务并入虚拟机资源组，其他辅助进程同理）。
2. `RunEntry` 加 `helpers: Vec<Helper>`、`petrel_vols`、`fulmar_segs`、`ws_port`（设计稿 S-1 列的字段），
   带 `#[serde(default)]` 以兼容旧记录。`Report::Launched` 相应带上这些。
3. 管理协程在确证 QEMU 退出后的清理里（`actor.rs` 现在删 tap 的地方）加上停辅助进程。清理顺序照 Python 版
   `GuestManager._finalize_poweroff_cleanup`（`lictor/vm/guest.py`）。
4. 把开机流程整理成固定的几个挂接点，每个部件实现一个 trait 或登记一组函数：

   | 挂接点 | 时机 | 用它的部件 |
   |---|---|---|
   | `plan` | 读完配置、生成命令行之前，可以改 `LaunchSpec` | TPM（`tpm_socket`）、Petrel（`vhost_disks`）、回迁盘（`restore_socks`）、直通、临时光盘 |
   | `before_spawn` | 拉起 QEMU 之前，拉起辅助进程 | TPM、Petrel、回迁盘、直通（解绑驱动） |
   | `before_cont` | 监控口连上之后、放行客户机之前 | 位图导入、CDP 采集挂接（顺序：位图在前，采集在后） |
   | `after_cont` | 放行之后 | 内存分层开启、登记 Petrel 辅助进程 |
   | `rollback` | 任何一步失败 | 所有部件撤回自己做的事 |
   | `on_exit` | QEMU 确证退出后 | 所有部件的收尾 |

   顺序以 Python 版 `_spawn_new_vm_locked`、`_finish_normal_launch`、`_finish_incoming_launch` 为准。
5. `unported()` 改成按"哪些部件还没登记"判断，每完成一个部件就自动放开，不用再改这个函数。

**测试**：一个假部件登记到全部挂接点，验证调用顺序、失败时 `rollback` 被调用、QEMU 退出后 `on_exit` 被调用、
运行索引里有辅助进程记录、重启接管后还能停掉它。

**注意**：`rollback` 和 `on_exit` 里的操作可能读写存储，必须在子任务里做，不能放进管理协程主循环。

---

### F-02 分发层补齐

**目标**：`dispatch.rs` 现在对控制消息、旁路、主机级三种到达方式一律返回"尚未实现"
（`Reach::Control | Reach::Bypass | Reach::Host`），离线路径 `without_manager` 也只有判断没有执行。补齐这四条路。

**做法**：

1. **控制消息**（设计稿 §3.3）：`migrate_cancel`、`storage_mirror_cancel`。在 `op.rs` 的 `Control` 枚举里加
   一种"给当前操作的消息"，管理协程收到后不排队，立刻转给当前正在跑的写操作（`OpHandle` 上加一个接收端），
   当前没有操作时按各自的"空闲时语义"答复。具体语义由 M-03、G-01 实现，这里只搭通道并提供注册表
   `control_op(name)`，形式与 `write_op(name)` 相同。
2. **旁路**：不改虚拟机状态、不进队列。分发层取到这台虚拟机的 QMP 连接（`VmHandle::qmp()`）后直接跑处理函数。
   提供注册表 `bypass_op(name)`。
3. **主机级**：不带虚拟机标识，分发层直接跑。按卷或设备互斥的，用一张 `HashMap<String, Arc<Mutex<()>>>` 做。
   提供注册表 `host_op(name)`。
4. **离线路径**：`offline_ok` 的 action 在本机没有管理协程时作为一次性任务执行。开始前核一次"本机确实没有这台
   虚拟机的 QEMU"（查运行索引和 pidfile，已有 `qemu_alive_unmanaged`）。提供注册表 `offline_op(name)`。
   `lictor` 不负责离线操作之间的互斥（设计稿 §3.3）。
5. **补全声明**：对照设计稿 §7 的表，`actions.rs` 里还缺这些名字，一次补齐：
   `vm_disk_attach`、`vm_disk_detach`、`vm_disk_resize`、`vm_disk_throttle`、`vm_cdrom_change`、`vm_nic_attach`、
   `vm_nic_detach`、`vm_nic_set_link`、`vm_nic_bandwidth`、`vm_cpu_hotplug`、`vm_mem_hotplug`、`vm_hostdev_attach`、
   `vm_hostdev_detach`、`vm_pin_vcpus`、`vm_unpin_vcpus`、`vm_apply_placement`、`storage_mirror_pause_snapshot`、
   `storage_mirror_complete`、`aegis_cbt_live_enable`、`aegis_cbt_live_remove`、`aegis_cbt_live_checkpoint`。
   通道和超时照同组已有的条目。补之前到 legatus 仓核对调用方实际用的名字
   （`modules/vm.rs` 的 `FORWARDED` 表、`device/mod.rs`、`aegis/mod.rs`、`dr/capture.rs`、`memtier_ctrl`），
   以调用方为准。`host_passthrough_devices` 已定不在 Rust 版实现（设计稿 §10 第 5 项），从表里去掉。

**测试**：在 `flow_tests.rs` 里加：长操作进行中控制消息立刻到达；旁路操作不被长操作挡住；离线操作在有管理协程时
走写操作、没有时走一次性任务；虚拟机在本机运行但不归管时离线操作被拒绝。

---

### F-03 外部命令统一执行器与 D 状态处理

**目标**：设计稿 S-3。存储卡死时子进程进入 D 状态，`wait` 会永久卡住。现在 `net.rs` 的 `run_for` 只有超时，
超时后的回收没有处理。

**做法**：

1. 改 **legatus 仓** `crates/legatus-core/src/process.rs`（设计稿 §3.6 说明这是唯一要改 legatus 的地方）：
   - `pre_exec` 里 `setsid()`，强制要求超时；
   - 超时或取消时对整个进程组先 `SIGTERM`、短宽限后 `SIGKILL`；
   - 只做有界等待（上限 2 秒）；到时间还没退出就读 `/proc/<pid>/stat`，确认是 `D` 状态时放弃等待，
     把子进程句柄交给后台回收任务，返回带进程号和 `wchan` 的明确错误；
   - 后台回收**按句柄逐个等**，不许 `waitpid(-1)`；被移交未退出的数量有上限（默认 64），到上限后新命令直接拒绝。
2. 门禁：legatus 现有单测与 `PIPE-FS-LEGATUS-CI` 全过。
3. lictor 侧在 `lictor-core` 加一层薄封装（比如 `exec.rs`），把 `net.rs` 的 `run_for`、`placement.rs` 里调
   `systemd-run`/`systemctl` 的地方换成它。之后所有任务调外部命令都走这里。

**测试**：冒充一个不理会信号的子进程，验证有界等待后返回；验证数量上限；验证正常命令不受影响。
D 状态本身在单测里造不出来，判定逻辑按 `/proc/<pid>/stat` 的文本做成纯函数来测。

**注意**：这项改 legatus 仓，要单独的提交和流水线。lictor 用相对路径引用 `legatus-core`，
legatus 的改动合入后 lictor 的流水线才看得到。

---

### F-04 接管不在运行索引里的虚拟机

**目标**：灰度切换的前提。现在 `registry.rs` 的 `scan_and_adopt` 只读运行索引，Python 版拉起的虚拟机接不过来，
`start_vm` 遇到这种虚拟机只会报"已在运行但不归管"。

**Python 依据**：`lictor/monitor/manager.py` 的扫描与对账；`lictor/vm/guest.py` 的 `_check_already_running`、
`_vm_qemu_alive`、`_probe_vm_alive`、`reconcile_scopes`；`lictor/vm/lifecycle_guard.py` 的
`quit_lingering_shutdown_vm`。

**做法**：

1. 扫描来源加两处（都在本地盘或 tmpfs 上，带超时）：进程号文件目录（配置项 `qemu_state_dir` 下的 `<uuid>.pid`）
   和监控口目录（配置项 `qemu_lib_dir` 下的 `domain-*/monitor.sock`）。
2. 对每个候选：读进程号 → `ProcId::of_pid` → 核对这个进程确实是这台虚拟机的 QEMU（读 `/proc/<pid>/cmdline`，
   找 `-uuid <uuid>` 或 `guest=<name>`，照 Python 版的判法）→ 从命令行或 `/proc/<pid>/fd` 还原出
   `config_path`、`vm_datastore`、tap 名 → 写一条运行索引 → `get_or_create(uuid, Origin::Adopt(entry))`。
   **还原不出配置路径时不许去扫存储目录**（S-1），宁可接管成"信息不全"的状态并打告警。
3. 接管后的对账放在管理协程名下的一次性子任务里（设计稿 §5.2 第 3 步）：
   - `query-status` 是 `shutdown`（带 `-no-shutdown` 的客户机已关机）：做收尾并 `quit`；
   - 核对是否在自己的 scope 里（P-01 提供函数，先留调用点）；
   - 核验辅助进程（F-01 提供）。
4. 全机并发上限 16，单台连接超时 2 秒（设计稿 §5.2）。
5. `start.rs` 的 `prepare` 里"进程号文件指着活进程"那一段改成：先尝试接管，接管成功就按 Python 版返回
   `already_running: true` 的成功结果并发一次 `running` 事件（这部分与 S-07 的第二条重叠，由本任务做）。

**测试**：冒充一个不在运行索引里的 QEMU（用 `fake_qemu.py` 直接起，不经 `start_vm`），验证启动后被接管、
`vm_status` 正确、强制断电可用、退出后 tap 被清理。再加一条：进程号文件指着一个不相干的进程时不接管。

---

### F-05 复合操作的状态落盘与重启后收口

**目标**：设计稿 §3.4、§5.2 第 4 步。迁移、存储迁移、带内存的快照跑到一半时 `lictord` 重启，新进程要能知道
"有一个操作在途"，核对 QEMU 的实际状态后给出终局，供 `query_operation` 查询。

**做法**：

1. 新文件 `lictor-vm/src/oplog.rs`：记录 `{op_id, vm_uuid, action, phase, started_at, proc: ProcId, detail}`，
   原子写到 `<run_dir>/ops/<op_id>.json`。`OpHandle` 加 `checkpoint(phase, detail)` 和结束时自动删除。
2. 管理协程被 `Origin::Adopt` 创建时，读属于这台虚拟机的记录，进程身份对不上的直接标为失败并删除；
   对得上的交给按 action 注册的"收口函数"：
   - `migrate_out`：`query-migrate` 看终态（M-03 提供）；
   - `storage_mirror_*`：`query-block-jobs`（G-01 提供）；
   - `snapshot_create`：看临时产物（N-01、N-02 提供）。
   本任务只做框架和注册表 `reconcile_op(name)`，没有注册收口函数的 action 一律标为"被重启打断，结局未知"。
3. 收口的结果要能被 `query_operation` 查到。入口的已结束记录在 `legatus-core` 的 `scheduler`/`task` 里，
   先读它有没有"从外部补一条已结束记录"的接口；没有就在 lictor 侧另存一份并在 `query_operation` 的处理里合并，
   不为此改 legatus 的调度。
4. `lictord` 正常停止时（`registry.detach_all`）各管理协程把当前操作的状态落盘后再退出。

**测试**：操作中途让管理协程脱离再重新接管，验证记录还在、收口函数被调用、结局可查；进程身份变了的记录被丢弃。

---

### F-06 QMP 随命令传文件描述符

**目标**：设计稿 §5.1。`lictor-qmp/src/client.rs` 加
`execute_with_fds(command, args, &[BorrowedFd], timeout)`，用 `sendmsg` + `SCM_RIGHTS` 发送。

**做法**：命令的 JSON 行和文件描述符要在**同一次** `sendmsg` 里发出，并且在持有写半边的锁期间完成，
不能和别的命令的字节交错。现在写半边是 `OwnedWriteHalf`，要么换成能拿到原始 fd 的写法，要么在写锁内用
`try_io` 发。超时和取消的清理逻辑与 `execute` 相同。Python 依据：`lictor/monitor/qmp.py` 里带 fd 的发送。

**测试**：测试里的假服务端用 `recvmsg` 收，验证收到的 fd 指向同一个文件；验证并发命令不串。

**用到它的任务**：L-03（`getfd` 传 tap）、N-02（迁移到 fd）。

---

### F-07 采集与回迁期间的操作拦截表

**目标**：设计稿 §5.4、§7 末尾。正在采集或有盘在回迁的虚拟机要拒绝一批操作，规则放在一处。

**Python 依据**：`lictor/support/cdpcapture.py` 和 `lictor/support/cdprestore.py` 里的拦截判断
（lictor 提交 `7971528` 加的操作拦截）。

**做法**：新文件 `lictor-vm/src/guards.rs`，一张表：

| 条件 | 拒绝的 action |
|---|---|
| 正在采集 | `migrate_export`、`migrate_out`、`storage_mirror_start`、`vm_disk_detach`、`vm_disk_resize` |
| 有盘在回迁 | `snapshot_create`、`snapshot_revert`、`storage_mirror_start`、`migrate_export`、`migrate_out`、`vm_disk_resize`、`vm_disk_detach` |

表以 Python 版当前的实际判断为准（上面抄自设计稿，开工时核对）。判断"是否在采集""是否在回迁"先按文件做
（虚拟机目录的 `cdp.json`、盘旁边的 `<盘>.cdprestore`，定点读取，不扫目录），S-03、S-08 完成后换成它们的
运行时状态。检查点放在分发层投递写操作之前，错误信息与 Python 版逐字一致。

**测试**：表里每一格一条用例；不在表里的 action 不受影响。

---

### F-08 错误码接入统一生成器

**目标**：设计稿 §8。从 ferrostack 仓 `errcodes/gen.py` 生成 `lictor-core/src/errcodes.rs`，
8 位数字错误码与其他组件同源。

**做法**：读 [`error-code-design.md`](error-code-design.md) 和 legatus 现在是怎么接的
（`legatus-core/src/errcodes.rs`），照同样的方式接。现有代码里用 `TaskError::other`/`external`/`conflict`
带英文文字的地方逐步换成带码的错误；先把生成和映射做好，替换可以分批。

**注意**：`error-code-design.md` 记着"定稿未动代码"，开工前确认生成器是否已经可用；不可用就把本任务标为受阻。

---

### F-09 守护进程收尾

**目标**：让 `lictord` 能作为线上进程运行。

**做法**：

1. **服务单元**（设计稿 S-13）：`OOMScoreAdjust=-900`、`MemoryLow=64M`、`KillMode=process`、
   `LimitNOFILE=65536`。打包成新的 deb，保留 Python 版的包可回退（设计稿 §9 M4）。打包走 Cairn 流水线，
   参考 lictor 仓现有的打包脚本。
2. **日志**（S-10）：现在直接写标准错误。换成有界的非阻塞写出（`tracing_appender::non_blocking`），
   缓冲满时丢低级别保留告警和错误。
3. **主机关机排空**：Python 版 `lictor/vm/host_shutdown.py`（306 行）和命令行的 `host-shutdown` 子命令。
   新文件 `lictor-vm/src/host_shutdown.rs`：只读运行索引，并发优雅关机，
   单台超时后强制断电，坏存储上的虚拟机超时后报告并放过，不卡住关机（设计稿 §9.1 第 1 项）。
4. **QMP 排障工具** `bins/lictor-qmp-cli`：对应 Python 版 `lictor/monitor/cli.py`（151 行）。
5. **静态门禁**：接入 ferrostack 仓 `tools/arch-audit/collect.py`（2.2 节的尺寸上限等）。

---

## 5. 在线迁移

整体流程见设计稿 §3.3 的迁移步骤表。Python 版在 `lictor/vm/migration.py`。已做的 `migrate_incoming` 在
`lictor-vm/src/migrate.rs`，后续各步都加在这个文件里（超过 1500 行时按源端、目的端拆成两个文件）。

迁移标记文件：`<record_dir>/migrating-<uuid>`（迁移中）、`migrating-in-<uuid>`、`migrating-out-<uuid>`（角色）。
`migrate.rs` 里已有 `mark_incoming`，改成通用的 `mark_migrating(uuid, on)`、`mark_role(uuid, "in"|"out", on)`、
`has_role(uuid, role)`。

### M-01 目的端：完成与放弃

**Python 依据**：`migrate_finish`、`_commit_incoming_admission`、`migrate_abort`；
`lictor/support/placement.py` 的 `commit_stashed_admission`。

**`migrate_finish`**（写操作，临界区，不可取消）：

1. 先等 `settle` 秒（参数，默认 0.8）。
2. 每 0.5 秒 `query-migrate`，直到状态进入终态集合（Python 版的 `_TERMINAL`）或超时（参数 `timeout`，默认 600）。
3. 状态不是 `completed`：返回错误 `dest incoming status=<状态>`，**不清标记**（由上层接着调 `migrate_abort`）。
4. 受保护的虚拟机在这里接上采集（`attach_after_handoff`）：S-08 完成前留一个调用点。
5. `cont`（10 秒超时）。失败返回 `dest cont failed: …`。
6. 把暂存的准入结果并进放置文件：在 `placement.rs` 加 `commit_stashed_admission(cfg, uuid, vm_dir)`，
   读 `<record_dir>/placement-incoming-<uuid>.json`，合并进虚拟机目录的 `placement.json`（原子写），删除暂存文件；
   找不到配置路径时丢弃暂存。
7. 清两个标记，发 `vm.state_changed`，`state=running`、`reason=migrated_in`。返回 `{"state":"running"}`。

整个第 2–7 步包在 `h.critical(...)` 里，临界区硬超时取请求的 `timeout`。管理协程现在在"创建虚拟机的操作"期间
压住状态事件、在 `RESUME` 时发 `started`；`migrate_finish` 不是这类操作，要确认它不会多发一条原因不对的事件
（读 `actor.rs` 处理 `RESUME` 的那一段）。

**`migrate_abort`**（写操作；虚拟机不在本机时也要能做）：

1. 探测：QEMU 是否活着、运行状态。状态是 `running` 时拒绝（`E_CONFLICT: refusing migrate_abort on running VM`）。
2. QEMU 不在且虚拟机目录不存在：丢暂存、清标记，返回 `already_gone: true`。
3. 没有 `migrating-in` 标记：拒绝。**这条是防止误删普通关机的虚拟机，不能省。**
4. QEMU 活着：`quit`（5 秒），等 0.5 秒，再强制结束。强制结束走管理协程的强制断电路径，不要在操作里自己发信号。
5. 清理辅助进程（F-01 完成后自动覆盖）。
6. 虚拟机目录：请求没带 `shared_owner` 时才删。**与 Python 版的差异沿用 `migrate_incoming` 的做法**：
   只删迁入时写进去的文件，目录空了才删目录。这要求 `migrate_incoming` 把"这次新建了目录、写了哪些文件"
   落到一个记录里（建议放 `<record_dir>/incoming-files-<uuid>.json`），现在的 `Staged` 只在内存里，要补上。
7. 丢暂存、清标记。返回 `{"aborted": uuid, "killed_pids": [...]}`。

`migrate_abort` 的声明要能在没有管理协程时执行：在 `actions.rs` 里给它加 `offline_ok`，离线路径依赖 F-02；
F-02 没完成时先做在线的一半。

**测试**：完成的正常路径（冒充 QEMU 的 `query-migrate` 返回 `completed`）；状态为 `failed` 时返回错误且标记还在；
放弃时 QEMU 被结束、标记和暂存被清、迁入时写的文件被删而原有文件不动；没有标记时拒绝；运行中拒绝。

---

### M-02 源端：导出

**Python 依据**：`migrate_export`（`migration.py` 约 210–380 行）；`lictor/support/cputopo.py` 的导出一侧
（`MARK_ATTR`、`DIST_ATTR`，Rust 版的导入一侧已在 `migrate.rs` 的 `import_topology`）。

**做法**：导出 `config.xml`（把源端实际用的客户机 CPU 拓扑写进标记属性，目的端据此不重新推算）、
随行文件（`placement.json`、`memtier.json`、NVRAM，base64）、`petrel-disks.json`。返回的字段名和结构与 Python 版
逐字一致，它是 `migrate_incoming` 的输入，**Rust 导出的东西要能被 Python 版的迁入接受，反过来也一样**
（设计稿 §9 M4 要求跨版本双向迁移）。先过 F-07 的拦截表。

**测试**：导出的结果喂给 Rust 的 `import_vm_files`、`import_topology` 能还原；用 Python 版对拍
（照 `rust/tests/xml_parity.py` 的方式加一个脚本，同一份输入比较两边的输出）。

---

### M-03 源端：迁出与取消

**Python 依据**：`migrate_out`、`migrate_cancel`、`_poll_migrate_terminal`、`_clear_memtier_shared_cap`、
`_probe_vm_migration_state`。

**`migrate_out`**（写操作，可取消，要落盘 F-05）：

1. 取消检查点一：还没发命令，直接返回已取消。
2. 置标记（迁移中、`out`）。
3. `migrate-set-capabilities`：`auto-converge` 打开；请求带 `memtier_shared` 时加 `memtier-shared-backing`；
   没带时显式复位它。失败只记日志。
4. `migrate`（`uri` 取 `dest_uri`，30 秒）。失败：复位能力、清标记、返回 `migrate command failed: …`。
5. 每 0.5 秒 `query-migrate`。取消检查点二：收到取消就发 `migrate_cancel` 并等终态（10 秒）；
   终态如果是 `completed`（来不及取消）照常按成功返回。
6. 到超时还没有终态：发 `migrate_cancel`，等 5 秒。
7. `completed`：结束这一代采集（S-08 的调用点），返回 `{"status":"completed"}`。**标记保留**，
   由 `migrate_cleanup` 或 `migrate_resume_source` 清。
8. 其他终态：复位能力；QEMU 运行状态不是 `postmigrate` 时清标记；按"已取消"或"失败"返回，文字与 Python 版一致。

进度：把 `query-migrate` 里的已传输量换算成百分比用 `h.progress` 上报（Python 版没有，属于新增，可选）。

收口函数（F-05）：重启后 `query-migrate`，`completed` 标成功，`active` 继续跟踪，其余标失败并按第 8 步清理。

**`migrate_cancel`**（控制消息，依赖 F-02）：有 `migrate_out` 在跑时触发它的取消并等它的结局；没有时按 Python 版
直接发 `migrate_cancel`、等终态、按结果清标记。返回 `{cancelled, status, qemu_status}`。

**测试**：冒充 QEMU 加 `migrate`、`query-migrate`（可设定几拍后进入哪个终态）、`migrate_cancel`。
覆盖：成功、命令失败、传输中取消、取消来晚了、超时、重启后收口。

---

### M-04 源端：清理与恢复源端

**Python 依据**：`migrate_cleanup`、`migrate_resume_source`。

**`migrate_cleanup`**：运行状态是 `running` 或 `inmigrate` 时拒绝；QEMU 不在且目录不存在时清标记返回
`already_gone`；没有 `migrating-out` 标记时拒绝（防误删，不能省）；`quit` 后强制结束；清辅助进程；
没带 `shared_owner` 时删虚拟机目录；清标记。

删虚拟机目录这一步，Python 版的 `_rmtree_vmdir` 带"目录里有磁盘镜像或 fulmar 盘就不删"的保护，
其中 fulmar 那一项要问 fulmar 的控制口（`lictor/support/fulmar.py`）。**这是源端删数据的地方，保护必须完整移植**，
不能像迁入失败那样用"只删本次写的文件"代替（源端的文件不是本次写的）。没有 fulmar 客户端之前，
遇到配置里有 fulmar 盘的虚拟机一律不删目录并在结果里说明。

**`migrate_resume_source`**：QEMU 不在则报错；已经是 `running` 则清标记返回 `already_running`；
不是 `postmigrate` 则拒绝；清标记、重新接上采集（S-08 调用点）、`cont`、`query-status` 确认是 `running`、
发事件 `reason=migration_source_resumed`。

**测试**：每个分支一条。

---

## 6. 开机路径上的部件

每项的套路相同：实现 F-01 的挂接点 → 填 `LaunchSpec` 里对应的字段（`lictor-xml` 的命令行生成已经支持这些字段，
并且和 Python 版对拍过）→ 登记辅助进程 → 写失败回滚和退出收尾 → 从 `unported()` 里放开。
迁入（`launch(h, seg, Some(incoming))`）走同一条路，每个部件都要想清楚迁入时该不该做（照 `_finish_incoming_launch`）。

### S-01 虚拟 TPM

**Python 依据**：`lictor/support/tpm.py`（189 行）。**Rust 落点**：`lictor-vm/src/tpm.rs`。

拉起 `swtpm socket`（状态目录在虚拟机目录下，TPM 1.2 与 2.0 两种），等控制口出现，把路径填进
`LaunchSpec.tpm_socket`；`swtpm` 登记为辅助进程；QEMU 退出后停掉。状态目录不存在时的初始化
（`swtpm_setup`）照 Python 版。测试用一个冒充的 `swtpm` 脚本（建出套接字后睡眠）。

### S-02 Petrel 盘

**Python 依据**：`guest.py` 的 `_load_petrel_disks`、`_ensure_petrel_vhost`、`_setup_petrel_vhost`、
`_adopt_petrel_helpers`、`_petrel_vhost_stop`、`_cleanup_petrel_vhost_for_vm`、`_cleanup_petrel_vhost_by_uuid`。
**Rust 落点**：`lictor-vm/src/petrel.rs`。

读虚拟机目录的 `petrel-disks.json`，每个卷拉起一个 `petrel-vhost`（已在跑且匹配的复用），等套接字出现，
填 `LaunchSpec.vhost_disks`。卷名记进运行索引的 `petrel_vols`。清理只按运行索引里登记的卷做，
**不能按进程名全机匹配去杀**（Python 版有 `_petrel_pgrep`，移植时改成按登记的进程身份）；这一点与 Python 版
不同，写进交付说明。

### S-03 回迁中的磁盘

**Python 依据**：`lictor/support/cdprestore.py`（296 行）；设计稿 §5.4 后半。**Rust 落点**：
`lictor-vm/src/cdp_restore.rs`。

每块 raw 文件盘看旁边有没有未完成的 `<盘>.cdprestore`（定点读，不扫目录）；有就先拉起 `nbdkit`（cdprestore 插件），
把套接字填进 `LaunchSpec.restore_socks`，命令行生成会把这块盘的存储节点换成 NBD、节点名不变。
`nbdkit` 登记为辅助进程，虚拟机停下后停掉。完成 F-07 里"有盘在回迁"的运行时判断。

### S-04 变更位图（CBT）

**Python 依据**：`lictor/support/cbt.py`（426 行）、`lictor/vm/aegis_cbt.py`（531 行）、
`lictor/support/qemubmp.py`、`lictor/controller/aegis.py`。**Rust 落点**：`lictor-vm/src/cbt.rs`。

两部分，可以拆给两个人：

1. **开机时**：`drop_stale_aegis_blank_pre_spawn`（拉起前）；`register`、`import_on_start`、
   `aegis_reset_on_start`（放行前，顺序在采集挂接之前）；客户机关机收尾时导出位图
   （管理协程的 `finalize_shutdown` 现在只让 QEMU 退出，导出要作为限时的子任务插在 `quit` 之前）；
   接管时用 `query-named-block-nodes` 重建内存里的位图登记（设计稿 §5.2，不碰磁盘）。
2. **五个在线 action**：`aegis_cbt_live_enable`、`remove`、`export`、`clear`、`checkpoint`，都是写操作，
   同一台串行由管理协程保证。旁路文件的格式和校验与 Python 版逐字节一致（备份链依赖它）。

**测试**：位图文件格式用 Python 版生成的样本做对拍。

### S-05 内存分层

**Python 依据**：`guest.py` 的 `_memtier_enable_on_start`、`_sidecar_memtier_enabled`、`_vm_has_memtier_active`、
`GuestManager.memtier_query`、`memtier_query_heat`、`memtier_set_policy`、`memtier_disable`；
需求见 [`memtier-config-requirements.md`](memtier-config-requirements.md)。**Rust 落点**：`lictor-vm/src/memtier.rs`。

开机放行后按 `memtier.json` 发 `x-memtier-enable`（恢复态发 `x-memtier-set-policy`）；后端文件的准备与清理；
迁入时的 `memtier-shared-backing` 已在 `migrate.rs` 里。四个 action：`memtier_query`、`memtier_query_heat`
是只读（走"读状态"，直接用这台虚拟机的 QMP 连接，短超时）；`memtier_set_policy`、`memtier_disable` 是写操作。
事件 `MEMTIER_SWAPIN_ERROR`、`MEMTIER_BACKING_FULL` 要在 `actor.rs` 的事件处理里加上：立即发
`vm.state_changed(paused, io-error)` 和严重告警（设计稿 §5.1）。这是对 `actor.rs` 的改动，和框架任务的负责人对一下。

### S-06 PCI 与网卡直通

**Python 依据**：`lictor/support/passthrough.py`（276 行）、`lictor/support/sriov.py`（111 行）、
`guest.py` 的 `_config_xml_has_passthrough`、`release_pci_passthrough` 的处理。**Rust 落点**：
`lictor-vm/src/passthrough.rs`。

拉起前：核对 IOMMU 组、把设备绑到 `vfio-pci`；SR-IOV 虚拟功能设 MAC 和 VLAN。退出后：解绑还原。
`release_pci_passthrough` 是主机级 action（F-02），执行前核对设备没有被运行中的虚拟机占用（查运行索引）。
全部通过 sysfs 做，写 sysfs 要带超时（放进阻塞线程并限时）。测试用一个假的 sysfs 目录树。

### S-07 临时挂载的安装光盘

**Python 依据**：`guest.py` 的 `_attach_transient_cdrom`、`_pick_free_usb_port`。

`start_vm` 的参数 `extra_cdrom_path`：必须是绝对路径、是普通文件；在配置对象上临时加一个光驱（不落盘），
再生成命令行。Rust 这边在 `VmConfig` 上加设备，注意别名和总线地址的分配规则要与 Python 版一致
（加一组 `argv_parity` 的对拍样例）。

### S-08 CDP 采集

**Python 依据**：`lictor/support/cdpcapture.py`（2155 行，**近期仍在改**，最近一次是 lictor `4ab620a`）；
设计稿 §5.4；[`vm-cdp-capture-design.md`](vm-cdp-capture-design.md)；上机清单
[`vm-cdp-capture-test-checklist.md`](vm-cdp-capture-test-checklist.md)。**Rust 落点**：
`lictor-vm/src/cdp_capture.rs`（会超过 1500 行，按"配置与状态""挂接""周期同步点""收尾"拆成子模块）。

这是最大的一项，建议一个 agent 专做，分四步各自提交：

1. `cdp_capture_set`、`cdp_capture_status`：读写 `cdp.json`、`cdp-run.json`、`/run/lictor/cdp/`。
   文件格式与路径不变，切换前后同一台虚拟机的采集要能接上。
2. 开机前挂接（`attach_before_cont`）：每块受保护的盘拉起 `cdp-recorder`（放进虚拟机的 scope）、发 `cdp-attach`、
   定这一代的起点、打第一个整机同步点。配置为 `refuse` 时挂接失败拒绝开机（`ha_restart` 时照常开机）。
3. 周期同步点：每台受保护虚拟机一个协程，周期 `cdp-checkpoint`，挂不上或中途丢了按 30 秒到 600 秒退避重试，
   受 QMP 熔断保护。同步点时间戳取"当前时间"与"上次用过的加一秒"中较大者（这里用墙上时间是有意的）。
4. 收尾：客户机关机时完整结束这一代并写 `END`；QEMU 已不在的路径上让记录服务写完剩余数据再清场，不写 `END`，
   并且只有确证 QEMU 已退出才做（S-12）。迁移交接的 `end_for_handoff`、`attach_after_handoff`、`after_stop`
   接到 M-01、M-03、M-04 留的调用点上。

Python 版里标明没做的项（采集的在线迁移与存储迁移交接等）不在范围内，保持同样的边界。

---

## 7. 资源放置

### P-01 状态查询、运行中改放置、接管时补 scope

**Python 依据**：`lictor/support/placement.py`（1038 行）里还没移植的部分；`guest.py` 的 `vm_pin_vcpus`、
`vm_unpin_vcpus`、`vm_apply_placement`、`vm_placement_status`、`_placement_set_live`、`reconcile_scopes`、
`_reaffine_vnuma_after_cpu_hotplug`、`_replace_aux_threads_after_hotplug`。设计见
[`resource-planning.md`](resource-planning.md)。**Rust 落点**：加在 `lictor-vm/src/placement.rs`
（已 916 行，新内容放 `placement_live.rs`）。

1. `vm_placement_status`（读状态）：返回当前 scope、各线程的实际亲和性、与放置文件是否一致。
2. `vm_placement_set`、`vm_pin_vcpus`、`vm_unpin_vcpus`、`vm_apply_placement`（写操作）：改放置文件并立即生效；
   生效失败要把文件改回去（先生效再落库，失败回滚）。scope 的属性用 `systemctl set-property` 改，
   线程亲和性用已有的 `lictor_core::affinity::set_affinity`。
3. 接管时补 scope（`reconcile_scopes`）：接管的 QEMU 不在自己的 `vm-<uuid>.scope` 里时的处理，
   以及关机排序 drop-in 的补全。提供一个函数给 F-04 调。
4. 提供"CPU 热插拔后重新落位"的函数给 L-04 调。

**测试**：沿用 `start_tests.rs` 里冒充 `systemd-run` 的办法，再加一个冒充的 `systemctl`。

---

## 8. 在线改配与热插拔

**Python 依据**：`guest.py` 约 2197–3260 行和 3694–3900 行（`run_live_op`、`live_op_action`、
`live_preflight_action`、`preflight_live_ops` 和各个 `_xxx_live`），`GuestManager.update_vm_live`；
`lictor/controller/device.py`。**Rust 落点**：`lictor-vm/src/live/` 目录，每类一个文件。

### L-01 框架

1. 一个 `LiveOp` 枚举（从请求参数解析）和统一入口：预检 → 执行 → 落盘 → 失败回滚。
2. `vm_live_preflight`：`preflight_live_ops` 的移植（空闲的 PCIe 根端口、有无 SCSI 控制器、内存插槽等）。
3. `update_vm_live`：一批操作按顺序做，中途失败把已做的按相反顺序撤回。
4. 配置写回：用 `lictor-xml` 的 `edit.rs` 改树上的节点后原子写。**先让 QEMU 生效，成功后再落盘**；
   落盘失败要把 QEMU 里刚加的设备再拔掉。
5. 公用小函数：`_device_present`、`_wait_device_deleted`（等 `DEVICE_DELETED` 事件，用 `h.expect_event`
   先登记再发 `device_del`）、`_blockdev_del_retry`、`_chardev_remove_retry`、`_find_free_pcie_root_port`、
   `_scsi_bus_ref`、`_free_sata_unit`。

### L-02 磁盘类

`vm_disk_attach`（文件盘 `_disk_attach_file_live`、Petrel 盘 `_disk_attach_petrel_live`，后者依赖 S-02）、
`vm_disk_detach`、`vm_disk_resize`、`vm_disk_throttle`（已有 `start.rs` 的 `throttle_target` 可复用）。
`detach` 和 `resize` 先过 F-07 的拦截表。挂盘的命令序列（`blockdev-add` 的各层节点、`device_add` 的参数）
要与开机时命令行生成的结果等价，优先复用 `lictor-xml` 里生成盘参数的函数，不要另写一套。

### L-03 网卡类

`vm_nic_attach`（建 tap 复用 `net.rs` 的 `setup_taps`；tap 的文件描述符用 F-06 经 `getfd` 传给 QEMU，
或按 Python 版现在的做法，以 Python 版为准）、`vm_nic_detach`（等设备删除后删 tap，更新运行索引里的 tap 列表）、
`vm_nic_set_link`、`vm_nic_bandwidth`（复用 `net.rs` 的 `tc_commands`）。SR-IOV 虚拟功能的热插
（`_vf_attach_live`）依赖 S-06。

### L-04 CPU 与内存

`vm_cpu_hotplug`（`_cpu_set_live`：`query-hotpluggable-cpus` 后逐个 `device_add`，完成后调 P-01 的重新落位）、
`vm_mem_hotplug`（`_mem_add_live`：`object-add` 内存后端加 `device_add` pc-dimm，失败要把后端对象删掉）。

### L-05 直通设备与光盘

`vm_hostdev_attach`、`vm_hostdev_detach`（依赖 S-06）、`vm_cdrom_change`（`blockdev-open-tray`、
`blockdev-remove-medium`、`blockdev-change-medium`）。

**测试（L-02 到 L-05 通用）**：冒充 QEMU 补对应的 QMP 命令并记下收到的命令序列，测试断言序列；
每个操作至少一条"第 N 步失败后前面的步骤被撤回、配置文件没变"的用例。

---

## 9. 快照、克隆、存储迁移

### N-01 磁盘快照

**Python 依据**：`lictor/vm/snapshot.py`（2340 行）里不带内存的部分、`lictor/vm/lifecycle_guard.py`、
`lictor/controller/snapshot.py`；磁盘格式的约定：raw 为主，qcow2 的快照也用 reflink，
带后备镜像的盘优先级低、放到最后。**Rust 落点**：`lictor-vm/src/snapshot/` 目录。

`snapshot_create`、`snapshot_revert`、`snapshot_delete`、`snapshot_reconcile`，每个都有在线（写操作）和离线
（F-02 的离线路径）两条路。外部命令（`qemu-img`、reflink 复制、fulmar 与 Petrel 的快照命令）全部走 F-03 的
执行器。`snapshot-helper` 的调用方式照 Python 版。创建过程要落盘（F-05）并提供收口函数：按临时产物判断
是否完成，没完成的回滚。回滚快照中途断掉留下的 `.revert-bak`，开机时的恢复已在 `start.rs` 的
`recover_revert_backups` 里。先过 F-07 的拦截表。

2340 行不要一次移植完，建议分三次提交：raw 文件盘（reflink）→ fulmar 与 Petrel → qcow2。

### N-02 带内存的快照与恢复

**Python 依据**：`snapshot.py` 里带内存的部分、`lictor/vm/save_header.py`（204 行）。

内存写盘走 QEMU 的迁移机制（迁移到文件或 fd，后者用 F-06），写盘阶段支持取消并回滚。恢复时以
`-incoming` 拉起：复用 `start.rs` 的 `launch(h, seg, Some(Incoming{uri, topology, migration: false}))`，
`migration: false` 表示准入按普通开机处理而不是只问不写。存档头的格式与 Python 版逐字节一致（对拍）。
内存分层虚拟机的快照另见 [`memtier-snapshot-design.md`](memtier-snapshot-design.md)，以 Python 版已实现的范围为限。

### N-03 Petrel 克隆与释放

**Python 依据**：`lictor/vm/petrel_clone.py`（254 行）。`petrel_clone_disks`（写操作，可离线）、
`petrel_delete_vols`、`clone_release`（主机级，按卷互斥，F-02）。

### G-01 存储迁移

**Python 依据**：`lictor/vm/storage_migration.py`（496 行）、`lictor/controller/storage.py`。
**Rust 落点**：`lictor-vm/src/storage_mig.rs`。

`storage_mirror_start`（`drive-mirror`，可取消，落盘 F-05）、`storage_mirror_pause_snapshot`、
`storage_mirror_complete`、`storage_mirror_complete_all`（临界区不可取消，用 `h.critical`，硬超时 60 秒）、
`storage_mirror_cancel`（控制消息，F-02）。收口函数用 `query-block-jobs`。完成切换后要把新路径写回配置文件
（`lictor-xml` 的 `edit.rs`）。先过 F-07 的拦截表。

---

## 10. 控制台、客户机工具、指标

### C-01 控制台代理与截图

**Python 依据**：`guest.py` 的 `start_console_proxy`、`stop_console_proxy`、`screenshot`、`_ppm_to_png`、
`_new_vnc_password`、`_vnc_one_time_password`、`_pick_free_port`、`_wait_listen`。**Rust 落点**：
`lictor-vm/src/console.rs`。

三个都是旁路操作（F-02）。`websockify` 登记为辅助进程（F-01），端口映射落到 `/run/lictor/console/<uuid>.json`，
重启后能接管和回收 6900–6999 的端口（S-13）。一次性 VNC 密码用 `set_password` 加 `expire_password`。
截图：`screendump` 到 tmpfs 上的临时文件，PPM 转 PNG 自己写（Python 版也是手写的，约 50 行，不引图像库）。

### X-01 客户机工具通道

**Python 依据**：`lictor/xvirt_tools_client/`（`client.py` 512 行、`manager.py` 412 行、`event_bridge.py` 204 行）、
`lictor/controller/xvirt_tools.py`；设计稿 §5.3。**Rust 落点**：`crates/lictor-xvt`（现在是空的）。

1. 客户端：协议 v1（按行分隔的 JSON、单帧上限 1 MiB、`hello` 握手、10 秒一次 ping、20 秒收不到 pong 判断线，
   全部用单调时钟）。套接字在 `/run/libvirt/qemu/channel/<uuid>/xvirt-tools.0`。
2. 管理：每台运行中的虚拟机一个连接任务，由管理协程在虚拟机创建时启动、退出时结束（这是对 `actor.rs` 的改动，
   和框架任务的负责人对接口）。连上后拉 `agent.ping`、`ip.list`、`os.info`，发事件 `vm.guest.state`；
   每 30 秒刷新 `ip.list`；断开立即发 `tools_running=false`。
3. 事件桥：`evt:metrics.tick` 按每台虚拟机限流（间隔不小于 1 秒、突发 10）转成 `vm.guest.metrics`。
4. action：`xvt_status`（读状态）、`xvt_attach`、`xvt_detach`、`xvt_exec`（旁路，F-02）。

`lictor-xvt` 不依赖 `lictor-vm`；把"客户端"和"单台的连接任务"放在 `lictor-xvt`，"挂到管理协程上"放在 `lictor-vm`。
前两步不依赖 F-02，可以先做。

### K-01 指标采集与推送

**Python 依据**：`lictor/monitor/vm_metrics.py`（462 行）、`lictor/support/kestrel_push.py`（342 行）、
`lictor/metrics_exporter/`；设计稿 §5.3；kestrel 仓的 Rust SDK（`kestrel/sdk/rust`）。
**Rust 落点**：`crates/lictor-metrics`（现在是空的）。

1. 每 10 秒一拍，只读状态表得到虚拟机列表（不向管理协程发消息）。每台并发采集：cgroup v2 的 `cpu.stat`、
   `memory.current`（scope 路径由 `placement.rs` 的 `cgroup_of_pid` 得到）、`/sys/class/net/<tap>/statistics`、
   Petrel 的 `/run/petrel/vhost/<卷>.stats`、QMP `query-blockstats`。
2. QMP 这一项受熔断保护：虚拟机处于熔断状态时跳过块统计，其余照常上报（S-8）。
3. 用 kestrel 的 Rust SDK 推送；每 30 秒重读 `/etc/xvirt/kestrel.conf`。
4. **`vm.v1`、`vmdisk.v1`、`vmnic.v1` 的字段表和对象键转义规则与 Python 版完全一致**，
   ferrovirt 的查询和告警规则依赖它。把 Python 版对同一组输入产出的结果存成样本做对拍。
5. `lictor-metrics` 需要读状态表和 QMP 连接，接口从 `lictor-vm` 的 `VmRegistry` 取；注意依赖方向是
   `lictor-metrics` 与 `lictor-vm` 平级，都只能依赖下层。需要的类型如果在 `lictor-vm` 里，
   先把它们下沉到 `lictor-core` 或由 `lictord` 在装配时注入一个 trait 对象，不要让 `lictor-metrics` 依赖 `lictor-vm`。
6. 主机级的采集器（`metrics_exporter/collectors/` 的 `host.py`、`zfs.py`、`datastore.py`）先确认调用方是否还
   经过 lictor；已经归 legatus 的不移植。

---

## 11. V-01 真机验证

代码任务完成后都要过这一步，现在一项都没验过。测试机见工作区的记录（单机 10.8.1.197，60 网段集群）。
部署方式：Cairn 流水线出 deb，目标机从制品服务器拉取安装，不从开发机拷贝。

按设计稿 §9 各阶段的退出门禁做，最少包括：

| 已完成的代码 | 真机上要验的 |
|---|---|
| 开机、电源操作 | 真 QEMU 开机、关机、强制断电、暂停恢复；Linux 桥和 OVS 的 tap；VLAN、限速 |
| 准入与 scope | 真 systemd 下 QEMU 进了 `vm-<uuid>.scope`；`memory.oom.group`；各线程的亲和性符合放置文件；legatus 不在时的降级 |
| 重启接管 | `kill -9 lictord` 后虚拟机不受影响，5 秒内重新连上监控口 |
| 迁入（加上 M-01 到 M-04） | 两台主机之间的完整迁移；Python 版与 Rust 版之间双向迁移 |

设计稿 §9.1 的六组混沌验收（坏存储池、QEMU 卡死、事件风暴、高压、假阴防误杀、重启重连）在全部功能完成后做。

---

## 12. 已知的遗留与待确认

| 项 | 说明 |
|---|---|
| 设计稿 §8、§10 第 1 项与现状不符 | 设计稿写的是用 git 依赖引用 `legatus-core`，实际是相对路径。待确认改文档还是改代码 |
| 迁入路径不下发磁盘限速 | Python 版如此，Rust 版照搬。限速是否随迁移流带到目的端没有核实 |
| `rust/README.md` 的一句过时描述 | "迁入时的准入暂存还没做"应改为"迁移成功后的合并还没做"（M-01 做完后删掉） |
| 入口的 `pending`/`running` 状态 | 设计稿 §3.6 末尾要求验证：请求在管理协程队列里等的时候，入口是否已经报 `running`。没有验证记录，归 F-02 顺带核实 |
| 事件的高优先级通道 | 设计稿 S-11 要求状态变更类事件不被高频事件挤掉。`lictor-core/src/events.rs` 已有限频与压制计数，高低优先级分道是否已做需要核对 |

# 整体架构审计报告（P1）

版本：v0.1（2026-11-27）

对应[审计计划](audit-plan.md) §4.1 的 S1 至 S9，依据[整体架构基线与原则](system-architecture.md)（下称"总则"）。

## 0. 方法与可信度

- **只读代码**，没有编译、运行或实测。行为类结论都是从代码推出的。
- 走读了六条关键链路：VM 创建 / 开机 / 关机 / 编辑；快照创建 / 回滚 / 删除；克隆；在线迁移；存储迁移；主机纳管与事件通路；HA 故障转移；guest 写 IO。另外横向清查了组件间接口、部署角色与 systemd 单元、职责重叠。
- 每条发现后面标了可信度：
  - **已复核**：我直接读了相关代码确认；
  - **已读**：走读时读到了代码，有文件行号，但我没有二次核对；
  - **推断**：从代码逻辑推出，要在测试机上验证。
- 没有覆盖：QEMU fork 的自研部分、petrel 内部（见 petrel 组件文档）、cdp-agent、xvirt-autotest、xvirt-dcui（工作区里没有源码）。

## 1. 结论摘要

| 编号 | 检查项 | 结论 |
|---|---|---|
| S1 | 职责边界 | **部分**。控制链路的边界清楚；磁盘工具、hyper-agent 与 lictor、HA 与迁移这三处有实质重叠 |
| S2 | 分层与调用方向 | **部分**。没有发现 ferrovirt 越过 hyper-agent 直连下层；但同层组件之间大量通过对方的文件互相读写，lictor 还直接 import hyper-agent 的代码 |
| S3 | 状态所有权 | **否**。VM 元数据有两个库在写；`placement.json`、`petrel-disks.json`、`cluster.conf` 都有两个写入者；HA 故障转移后数据库永远不知道 VM 换了主机 |
| S4 | 通信方式 | **否**。控制通道全部无认证、无加密、监听所有网卡；节点命令通道明文传 root 口令；多数协议没有版本 |
| S5 | 失败域 | **部分**。管理面进程挂掉都不影响运行中的 VM，这一点成立；但 petrel-vhost 和 petrel 守护进程没有人拉起，挂了就是 VM 的 IO 中断 |
| S6 | 单点 | **否**。center 的 MariaDB 没有备份和复制，而它保存着 center 创建的 VM 的唯一一份定义 |
| S7 | 部署角色 | **部分**。三种角色能装起来；但有四个生产路径上调用的工具没有打包，若干启动顺序只存在于 `xvirtctl` |
| S8 | 演进中的替换 | **否**。fulmar 切到一半：控制面已禁止在 OCFS2 上新建 VM，而打包的 QEMU 里没有 fulmar 驱动 |
| S9 | 组件数量 | **部分**。纯计算节点常驻进程偏多；有一批仓库和工具没有调用方 |

**最需要先看的五件事：**

1. **HA 实际上没有接通，但接通之后现有设计会双启。** 控制面没有任何代码把 VM 注册成 concilium 的资源；一旦注册，迁移、状态检查失败、种子节点的强制法定人数这三条路径都会导致同一台 VM 在两台主机上运行（§4.1）。
2. **在线迁移收尾失败时，VM 在两台主机上都不运行，且没有任何自动恢复。** 补偿代码写了但执行不到（§4.2）。
3. **在 fulmar 数据存储上的 VM 起不来。** 新建 VM 被要求放 fulmar，而出包的 QEMU 没有这个驱动（§4.4）。
4. **控制通道没有认证。** 任何能访问管理网的机器都可以直接控制 lictor 和 hyper-agent，也就是控制所有 VM 和主机（§3.4）。
5. **center 数据库是没有备份的单点**，并且任务、迁移、快照的中间状态都只在内存里，ferrovirt 重启后不恢复（§3.6、§4.3）。

## 2. 发现总表

级别定义见审计计划 §5.4。共 68 条：A0 级 11 条，A1 级 36 条，A2 级 21 条。A3（文档与命名）不单列，见 §3.10。

### 2.1 A0：可能导致 VM 停机、数据丢失或双启

| 编号 | 发现 | 违反 | 可信度 | 详见 |
|---|---|---|---|---|
| SYS-01 | 种子节点的 `--bootstrap` 是永久的：ferrovirt 给第一个成员下发 `bootstrap=true` 并写进 systemd drop-in；concilium 在非活跃状态下见到这个标志就直接进入活跃并宣布有法定人数。被隔离的种子节点永远认为自己是多数派 | K-1 | 已复核 | §4.1 |
| SYS-02 | ferrovirt 生成的集群配置不包含任何 IPMI 项，所以经控制面建的集群永远走"未配置 IPMI，跳过"分支；接管不等 fencing | K-2、K-3 | 已复核 | §4.1 |
| SYS-03 | 状态检查返回非成功（超时、lictor 不可达）就判失败并重新分配；原主机在线时既不被 fencing 也不会被要求停止 | K-2、K-5 | 已读 | §4.1 |
| SYS-04 | 在线迁移、编辑不经过 concilium。VM 一旦被 HA 纳管，迁走后源端状态检查失败，会被重新分配并启动第二份 | R-O1 | 推断（当前因 SYS-12 不触发） | §4.1 |
| SYS-05 | `conc resource start` 在本节点直接执行，不检查资源是否已在别的节点运行 | R-O1、R-F2 | 已读 | §4.1 |
| SYS-06 | HA 故障转移后数据库不会更新 VM 所在主机：新主机发来的运行事件被当作"非当前主机"丢弃，对账只查旧主机。之后对这台 VM 的所有操作都发往已经不在的那台主机 | R-C2、R-O1 | 已读 | §4.1 |
| SYS-07 | 在线迁移 `migrate_finish` 失败或超时：源端停在 postmigrate，目的端未恢复运行，数据库仍指向源端。补偿分支不可达（agent 调用失败时直接返回错误，走不到后面的 `if !op_ok`）；全系统没有让源端恢复运行的代码 | R-F3、R-C3 | 已复核 | §4.2 |
| SYS-08 | ferrovirt 在 `migrate_finish` 成功之后、更新数据库之前退出：VM 在目的端运行，数据库指向源端，源端留一个 postmigrate 的 QEMU；没有对账能改 `host_id` | R-F3 | 已读 | §4.2 |
| SYS-09 | 在线存储迁移的切换是逐盘进行的，不是原子的。第一块盘切换后失败，或 ferrovirt 在改库前退出：QEMU 已经在写新位置，数据库和 `config.xml` 仍指向旧位置，下次冷启动会用旧盘 | R-F1、R-F3 | 已读 | §4.2 |
| SYS-10 | 离线编辑只看数据库里的状态。数据库显示关机而 VM 实际在运行时，hyper-agent 会对运行中的盘做 `qemu-img resize` 并重写配置，它自己不检查 VM 是否在运行 | R-F1、R-O3 | 已读 | §4.3 |
| SYS-11 | 只要 fulmard 的数据 socket 存在，lictor 就对 fulmar 上的 raw 盘生成 `driver=fulmar`（开机和热插都是），不探测 QEMU 是否支持；而打包用的 QEMU 分支 `stable-11.1-dev` 里没有这个驱动（只在未合并的 `fulmar-blockdrv` 分支上）；同时 ferrovirt 已经拒绝在 OCFS2 上新建 VM | R-M1 | 已复核 | §4.4 |

petrel-vhost 与 petrel 守护进程无人拉起（SYS-20）在出现时等同 A0，因为依赖运行时崩溃才触发，列在 A1。

### 2.2 A1：越层、所有权冲突、无界增长、重启后不自愈

**HA 与集群**

| 编号 | 发现 | 违反 | 可信度 |
|---|---|---|---|
| SYS-12 | HA 没有接通：没有任何代码创建 concilium 资源，`cluster.ha_enabled` 入库但不下发，`is_managed()` 实际恒为假。HA 相关代码全部没有被真实路径执行过 | R-O1、R-M5 | 已复核 |
| SYS-13 | 经 concilium 停止 VM 后 `target_role` 仍是 Started，主节点会把它重新调度起来 | R-C2 | 已读 |
| SYS-14 | `cluster.conf` 有两个写入者（hyper-agent 落盘、concilium 在 gossip 采纳时重写）；重写时丢掉 `storage_pools` 和仲裁节点；两边的默认路径不一致 | R-O1 | 已读 |
| SYS-15 | 自我隔离只在"活跃变为不活跃"的边沿触发，10 秒采样一次；守护进程重启后不触发，而每次改集群配置都会重启 conciliumd | K-4 | 已读 |
| SYS-16 | RA 启动 VM 依赖目标主机上已有的东西，但没有检查：VM 目录要在共享且已挂载的数据存储上；RA 不传数据存储，lictor 靠通配查找，匹配到两个就失败；swtpm 状态在主机本地；网桥和端口组须已存在 | R-L2 | 已读 |

**状态所有权**

| 编号 | 发现 | 违反 | 可信度 |
|---|---|---|---|
| SYS-17 | center 和节点各有一个库，都在写 VM 元数据。同步只有"center 从节点拉"，约 240 秒一次，没有版本和冲突检测。纳管前已有的 VM 以节点库为准，center 上对它的编辑会在下次同步时被覆盖（磁盘上的配置却保留了编辑）；center 创建的 VM 只在 center 库里，节点库不知道 | R-O1、R-O2 | 已读 |
| SYS-18 | `placement.json` 的实际写入者是 hyper-agent（总则写的是 lictor）；`petrel-disks.json` 两边都写，lictor 那侧不是原子写；hyper-agent 删除 VM 时直接清理 lictor 的运行期目录 | R-O1、R-L4 | 已读 |
| SYS-19 | 首启脚本 `xvirt-init` 直接用 `mysql` 往 `datastore`、`virtual_switch`、`host` 等表里写 | R-O3 | 已读 |

**失败域与重启恢复**

| 编号 | 发现 | 违反 | 可信度 |
|---|---|---|---|
| SYS-20 | petrel-vhost 由 lictor 拉起、放在 lictor 的 cgroup 里，崩溃后没有重启或重连，该 VM 的磁盘 IO 中断直到 VM 重启。petrel mon / osd 由 hyper-agent 在启动时拉起一次，没有看到周期性的拉起；它们不是 systemd 单元 | R-F3 | 已读（"无周期拉起"为推断） |
| SYS-21 | ferrovirt 重启后不处理进行中的任务和 CREATING / DELETING 状态的快照行。卡住的快照行会阻止该 VM 之后的所有快照 | R-F3 | 已读 |
| SYS-22 | lictor 在"暂停 VM"与"恢复运行"之间退出（快照、petrel 快照删除、存储迁移暂停点），VM 停在暂停状态，没有自动恢复；在启动后、`cont` 之前退出，VM 停在 prelaunch | R-F3 | 已读（影响为推断） |
| SYS-23 | VM 启动等待 20 秒超时后返回错误，但不杀 QEMU、不清理 tap | R-F4 | 已读 |
| SYS-24 | 创建 VM：hyper-agent 中途失败不清理目录和已建的盘；ferrovirt 落库失败时不清理主机上的产物；落库不在事务里 | R-F4、R-F1 | 已读 |
| SYS-25 | 编辑 VM 是"先落库，后生效"，与 R-F1 相反；撤销信息存在连接级临时表里，ferrovirt 退出就丢，留下已提交但未生效的配置 | R-F1、R-F3 | 已读 |
| SYS-26 | 各类残留无人清理：存储迁移后的 `.migbaseline` 和源盘；快照创建失败后的 reflink 副本和内存文件；克隆失败后的目标 VM 目录；`migrate_out` 超时不取消迁移；`/run/xvirt/migrating-<uuid>` 标记泄漏后会让整台主机的放置控制器停摆 | R-F4 | 已读 |
| SYS-27 | 没有任何东西对账快照的数据库记录与磁盘上的实际文件：lictor 有 `snapshot_reconcile`，ferrovirt 从不调用 | R-C2 | 已读 |
| SYS-28 | 对账只覆盖 VM 电源状态和文件系统型数据存储的挂载。不覆盖：告警的清除事件、guest 信息、放置变更、块存储型数据存储、网络 | R-C2 | 已读 |

**超时**

| 编号 | 发现 | 违反 | 可信度 |
|---|---|---|---|
| SYS-29 | 超时普遍倒挂：外层比内层短。ferrovirt 超时后只丢弃等待，不通知下层取消，下层继续执行；ferrovirt 据此回滚，而下层随后成功，两边状态分叉。典型：内存快照（外 300 秒，内 600 秒）、离线克隆（外 300 秒，`aegis-img` 无上限）、`update_vm`（外 60 秒，`qemu-img` 无上限）、hyper-agent 到 lictor 固定 1800 秒上限而与调用方无关 | R-C3 | 已读 |
| SYS-30 | 经 concilium 的正常关机：RA 超时 60 秒，恰好等于 lictor 等待 guest 关机的 60 秒，两者竞争，结果是 FAILED | R-C3 | 已读 |

**通信与暴露面**

| 编号 | 发现 | 违反 | 可信度 |
|---|---|---|---|
| SYS-31 | lictor 的 5560 / 5561 只被本机使用，却监听所有网卡、无认证，且防火墙规则放行。能访问管理网即可完全控制所有 VM | R-L4、总则 §4 | 已读 |
| SYS-32 | hyper-agent 的 5556 / 5558 监听所有网卡、无认证；可完全控制主机，并可签发文件通道的令牌 | 总则 §4 | 已读 |
| SYS-33 | center 到节点的 5570 在消息体里明文携带 root 口令和同步令牌；探测请求不需要凭据；全系统没有 CURVE 或 TLS | R-C3、K-7 | 已读 |
| SYS-34 | concilium 7700 无认证，版本号更高的帧直接被采纳为成员表 | K-7 | 已读 |
| SYS-35 | petrel 的 mon / osd gRPC 无认证；kestreld 出厂令牌为空（空令牌不校验）；Aegis 的 NBD 导出监听所有网卡、无 TLS，只靠随机的导出名 | 总则 §4 | 已读 |

**同层越界**

| 编号 | 发现 | 违反 | 可信度 |
|---|---|---|---|
| SYS-36 | lictor 直接 import hyper-agent 的代码（`from hyper_agent.support import memtier_backing`） | R-L4 | 已读 |
| SYS-37 | 组件之间用文件传递状态：hyper-agent 读 lictor 的 pidfile 和 `/run/xvirt/migrating-*`；lictor 读 hyper-agent 的 `/var/lib/petrel/cluster.json` 和 `/etc/xvirt/resource-plan.json`；hyper-agent 与 RA 之间用 `/run/xvirt/force-stop/<uuid>` 传"强制关机" | R-L4 | 已读 |
| SYS-38 | ferrovirt 直接碰主机文件：读 kestreld 的配置（含令牌）、写 hyper-agent 和 lictor 要读的 kestrel 配置、按数据库里的路径直接删文件 | R-L1、R-O3 | 已读 |

**部署与资源**

| 编号 | 发现 | 违反 | 可信度 |
|---|---|---|---|
| SYS-39 | 生产路径上调用但没有打包：`snapshot-helper`（内存快照）、`xvirt-blockdiff` 和 `xvirt-snapmig`（快照链迁移）、`petrel-snapdiff`。从 ISO 装出来的系统上这些功能会失败 | R-M1 | 已读 |
| SYS-40 | 日志无上限：hyper-agent 和 lictor 以 DEBUG 级别追加写文件；每 VM 的 QEMU 日志、petrel 守护进程日志、初始化日志都只追加；没有任何 logrotate 配置，也没有 journald 上限 | R-R2 | 已读 |
| SYS-41 | 管理面进程没有固定在保留资源里：没有单元设置 `Slice=`；归入保留 slice 要先有资源规划并手动重启；名单里是已退役的监控服务，缺 kestreld、xvirt-dcui、fulmard。全新安装时所有管理进程都在 `system.slice` | R-R6 | 已读 |
| SYS-42 | 升级包只替换文件，不重启也不编排：Python 代码在运行中的守护进程脚下被替换，按需加载的模块会新旧混用。数据库没有结构版本、没有备份、不能回退 | R-F3、R-C4 | 已读（混用为推断） |
| SYS-43 | center 的 MariaDB 没有复制、没有备份。丢了它就丢了所有 center 创建的 VM 的定义和各节点的同步令牌 | R-F3 | 已读 |
| SYS-44 | 启动顺序只在 `xvirtctl` 里：conciliumd 没有 `After=xvirt-lictor`；ferrovirt 对 MariaDB 只有 `After` 没有 `Requires` / `Wants`。conciliumd 的出厂单元在每个节点上都带 `--node=node-a --bootstrap` | R-F3 | 已读 |
| SYS-63 | petrel-osd 的写是带缓冲的（不是 O_DIRECT），每批再做整设备 `sync_all`；宿主机页缓存占用不受限，也不在资源规划里 | R-R5、R-R2 | 已读 |
| SYS-64 | petrel-vhost 每个卷一个进程，各带最多 1 GiB 的回写缓存（实际常驻内存约为其 4 倍），运行在 lictor 的 cgroup 里；资源规划里没有按卷的预留，也没有上限。guest 的写在进入这块内存缓存时就被确认，与 VM 配置的缓存模式无关，只有 guest 发 FLUSH 时才落盘 | R-R2、R-R4、R-R5、R-R6 | 已读 |
| SYS-45 | 事件通路上的队列无界（ferrovirt 的事件通道、每个 WebSocket 会话的发送队列、节点通道），每台主机一个订阅线程 | R-R2 | 已读 |

### 2.3 A2：不一致、重复、可避免的开销

| 编号 | 发现 | 违反 |
|---|---|---|
| SYS-46 | lictor 77.6% 的代码与 hyper-agent 相同；lictor 有 7021 行、hyper-agent 有 4438 行从入口不可达。hyper-agent 仍带着 QMP 代码，并打包了 `hyper-qmp`、`hyper-vm` 两个命令 | R-M4 |
| SYS-47 | 磁盘工具重复实现：qcow2 解析两份（imgtools、cdp recorder），QEMUBMP 解析三份，分配图五份，`.xvdiff` 两份（Python、Rust），整盘拷贝三种做法，`cp --reflink` 四处各写一遍。`imgtools` 和 `cdp/tools` 没有调用方 | R-M4、R-M1 |
| SYS-48 | `xvirt-snapmig` 在数据面做编排（按快照树决定先拷什么后合并什么） | R-L3 |
| SYS-49 | 同一功能两套传输：center 到节点既有 ZMQ 5570，又保留着 HTTP `/api/internal/*` | R-M1 |
| SYS-50 | 事件上行通道 5571 两端都是死代码：节点侧没有生产者，center 侧的订阅者从未实例化。center 实际是直接订阅每个节点 hyper-agent 的 5558。纳管设计文档仍把 5571 描述为上行通道 | R-M1 |
| SYS-51 | 监控旧栈残留：`xvirt/monitoring/` 没有任何包引用；hyper-agent 的采集器同时喂 Prometheus 端点和 kestrel；lictor 的 exporter 是死代码；`kestrel_push.py` 两仓各一份；eBPF 指标在 kestrel 里没有对应 | R-M1、R-M4 |
| SYS-52 | CDP 两代并存且没有退役条件；`cdp` 和 `cdp-agent` 与控制面没有任何对接，QEMU 的 `cdp-*` 命令没有调用方 | R-M1 |
| SYS-53 | 协议没有版本或能力协商：agent 的 action 信封、事件 topic、concilium gossip、fulmar 控制口、petrel gRPC、REST。新版 ferrovirt 调用旧版 agent 没有的 action 时无法探测。`cdplog-shipd` 相反，版本必须严格相等，滚动升级期间无法搬运 | R-C4 |
| SYS-54 | 没有接口清单：hyper-agent 的 `API.md` 只覆盖 179 个 action 中的 23 个；REST 有 157 条路由，没有规格；事件 topic 没有列表 | R-C4 |
| SYS-55 | 端口和路径在各仓里重复写死，没有公共来源（如 `/run/libvirt/qemu` 在 lictor 出现 19 次、hyper-agent 16 次、ferrovirt 2 次） | R-M1 |
| SYS-56 | 任何一层都没有按 VM 的操作串行化；`create_vm`、热插盘不幂等 | R-F2 |
| SYS-57 | 进度在 ferrovirt 被丢弃，任务进度只有 0 和 100；迁移进度靠 0.5 秒轮询 QMP 而不是事件；前端 2 秒轮询快照列表 | R-C1、R-R1 |
| SYS-58 | 错误信息丢失：hyper-agent 创建失败只返回 `False`；RA 的 stderr 丢到 `/dev/null`；数据库错误被报成"未授权"；状态落库的错误被丢弃 | R-C5、R-F5 |
| SYS-59 | 判断 QEMU 是否存活和强杀都只凭 pidfile 里的 PID，不确认它是不是 QEMU | R-F2 |
| SYS-60 | 每次启停 VM 起一个 `conc` 子进程判断是否被纳管 | R-R3 |
| SYS-61 | 纯计算节点上无条件运行 conciliumd（没有资源）、MariaDB 加完整的 ferrovirt（只为纳管与同步）、nginx；计算节点的 ferrovirt 指向本机并不存在的 kestreld | — |
| SYS-65 | 没有 iothread：virtio-blk 的所有队列都由 QEMU 主循环线程处理，且不可配置；独占型 VM 的模拟器线程与 vCPU 共用被绑定的核 | R-R5 |
| SYS-66 | 周期路径上的子进程：ferrovirt 每 60 秒调一次 `get_host_info`，hyper-agent 为此 fork 约 28 次，另加每台已关机 VM 一次 `pgrep`；`smartctl` 每盘每分钟一次；concilium 每个 HA 资源每分钟 18 次 | R-R3 |
| SYS-67 | 空闲唤醒：petrel-vhost 每卷 50 毫秒一次刷写定时器；fulmard 空闲时 10 毫秒轮询；concilium 每 600 毫秒对每个节点新建一次 TCP 连接；kestrel SDK 发送线程 0.2 秒一拍 | R-R1 |
| SYS-68 | 不走 O_DIRECT 的数据路径：`petrel_chain` 里的 `dd`、`snapshot-helper`；`drive-mirror` 的目标和 `aegis-img` 的调用方靠隐式默认值，没有显式指定缓存模式 | R-R5 |
| SYS-62 | `scope` 启动失败时 QEMU 回退到 lictor 自己的 cgroup 里运行，只靠 `KillMode=process` 保护 | R-F3 |

## 3. 逐项结论

### 3.1 S1 职责边界：部分

控制链路的主干是清楚的：ferrovirt 只做编排和落库，hyper-agent 做主机资源，lictor 做运行期。走读的每条链路都符合这个划分。

三处实质重叠：

| 重叠 | 现状 | 判断 |
|---|---|---|
| HA 与迁移的决策权 | concilium 管故障转移；ferrovirt 管在线迁移，且完全不知会 concilium；启停经 concilium，迁移和编辑不经 | 真重叠。两个组件各自认为自己决定 VM 在哪台主机上运行（SYS-04、SYS-06） |
| hyper-agent 与 lictor | 拆分时整仓复制，各自保留对方职责的代码。lictor 还注册着 `create_vm` 等 action，hyper-agent 还带着 QMP 代码 | 真重叠（SYS-46） |
| 虚拟磁盘工具 | 见 SYS-47 | 真重叠 |
| petrel 守护进程管理 | hyper-agent 的 supervisor 在用；petrel 仓里的 `petrel-agent`、`petrel-manager`（1334 行）没有打包也没有调用方 | 重复，后者应删 |

划分干净、不算重叠的：

- **主机内放置**：ferrovirt 存规划和手动绑定，hyper-agent 每 30 秒求解自动放置，lictor 执行 scope 和亲和性。机制与策略分开。但总则 §3 的所有权表写错了两处（决策权威、sidecar 的写入者），需要修正。
- **告警**：ferrovirt 做规则评估和存储，hyper-agent 只发边沿事件（网卡、SMART）。
- **跨主机放置**：用户经 ferrovirt 选；concilium 只在故障转移时选。数据库里有 `drs_enabled` 字段但没有对应的引擎。

### 3.2 S2 分层与调用方向：部分

**符合的**：没有发现 ferrovirt 直连 lictor、QEMU 或 petrel；前端只调相对路径的 `/api`；没有发现 lictor 或 hyper-agent 访问数据库；QMP socket 只有 lictor 在连。

**不符合的**：

- 同层组件之间靠读写对方的文件协作，而不是走接口（SYS-18、SYS-37）。
- lictor import hyper-agent（SYS-36）。
- ferrovirt 直接读写主机上其他组件的文件（SYS-38）。ferrovirt 还写死了 lictor / QEMU 的运行期路径（guest 通道目录由 ferrovirt 决定）。
- 生产用的 RA 在 hyper-agent 仓里，concilium 仓里的是桩。
- `xvirt-snapmig` 在数据面做编排（SYS-48）。

**总则需要修正的两处**：

- 浏览器访问 VNC 是经 nginx 直连 websockify，不经 ferrovirt。这是合理的，但总则 §4 没写。nginx 的这个 location 没有鉴权，只靠 VNC 口令。
- aegis-sdk 被归在 L4，但它要调 ferrovirt 的 REST（申请票据）。它实际是一个面向外部备份软件的客户端库，分层归属要改。

### 3.3 S3 状态所有权：否

逐行核对总则 §3 的所有权表：

| 状态 | 表中的所有者 | 实际 | 结论 |
|---|---|---|---|
| MariaDB `mx` | ferrovirt | 两个 ferrovirt 实例各写各的库，内容重叠（SYS-17）；`xvirt-init` 直接写表（SYS-19） | 不符 |
| 异步任务 | ferrovirt TaskManager | 只在内存（SYS-21） | 符合，但不持久 |
| QEMU 与 QMP | lictor | 只有 lictor 在连 | 符合 |
| VM sidecar | lictor | hyper-agent 写 `placement.json`、`memtier.json`；`petrel-disks.json` 两边写（SYS-18） | 不符 |
| 资源规划落地 | hyper-agent | 单一写入者；lictor 直接读文件 | 写入符合，读取越界 |
| 集群成员与配置 | concilium | `cluster.conf` 两个写入者（SYS-14） | 不符 |
| VM 在哪台主机上 | 表中未列 | ferrovirt（迁移时改库）与 concilium（故障转移时决定）各管一半，互不通知（SYS-04、SYS-06） | **缺失，最严重** |
| 快照的事实来源 | 表中未列 | 数据库为准，磁盘上的文件没有对账（SYS-27） | 缺失 |

"VM 当前在哪台主机上运行"是整个系统最关键的一项状态，现在没有唯一的所有者。这是 SYS-04、SYS-05、SYS-06、SYS-08 的共同根因。

### 3.4 S4 通信方式：否

完整的接口清单见附录 A。要点：

**认证与暴露**（SYS-31 至 SYS-35）。除了 ferrovirt 的 REST（JWT）和 kestrel（令牌，但出厂为空），所有控制通道都没有认证。其中 lictor 的两个端口根本不需要对外，却监听所有网卡并被防火墙放行。

**版本**（SYS-53）。只有三个协议有握手：kestrel 推送、xvirt-tools（带能力列表，做得最好）、cdplog-shipd（但要求严格相等）。

**总则 §4 表外的通信方式**：

- 主机间的对等通信（petrel gRPC、concilium gossip、fulmar DLM、cdplog-shipd、kestrel 推送）在 §4 里没有对应的行，需要补。
- HTTP 文件通道 5557（一次性令牌放在 URL 里，明文）。
- 文件当作进程间通信（SYS-37）。

### 3.5 S5 失败域：部分

"管理面进程挂掉不影响运行中的 VM"这一条成立：QEMU 在独立的 systemd scope 里，lictor 和 hyper-agent 用 `KillMode=process`。

| 进程 | 崩溃后被 systemd 拉起 | 一直不起来 |
|---|---|---|
| nginx | VM 不受影响；界面和控制台断开 | 无界面、无 API |
| ferrovirt（center） | VM 不受影响；内存里的任务全丢，进行中的迁移和存储迁移停在中间态（SYS-07 至 SYS-09、SYS-21） | 无管理、无纳管 |
| ferrovirt（节点） | VM 不受影响 | center 的纳管和同步被拒；center 对该节点 hyper-agent 的操作仍可用 |
| MariaDB | ferrovirt 报错；VM 不受影响 | ferrovirt 启动失败，5 秒一次循环重启 |
| hyper-agent | VM 和 petrel 守护进程存活；重启时重新接管 petrel；期间的事件丢失，电源状态 60 秒内对账修正（关机要 3 拍，约 180 秒） | 无主机操作、无指标、无 petrel 看护 |
| lictor | VM 存活，重启后重连 QMP；但暂停窗口内退出会留下暂停的 VM（SYS-22） | 无 VM 操作、无事件；RA 状态检查失败，若已纳管则触发重新分配（SYS-03） |
| conciliumd | RA 子进程随 cgroup 被杀（15 秒） | 无 HA 决策；VM 继续运行 |
| petrel mon / osd | **不受 systemd 看护**，只在 hyper-agent 启动时拉起 | 存储降级或 VM 的 IO 挂起（SYS-20） |
| petrel-vhost | **没有重启或重连** | 该 VM 的磁盘 IO 中断，直到 VM 重启（SYS-20） |
| kestreld | 生产方缓冲 4 MiB 后丢最旧的 | 无指标、无告警 |
| websockify | 每个控制台一个子进程 | 需重新打开控制台 |

### 3.6 S6 单点：否

| 单点 | 停摆时的影响 | 备用 | 恢复 |
|---|---|---|---|
| center ferrovirt | 界面、API、任务、告警评估 | 无 | systemd 5 秒重启；内存任务丢失 |
| **center MariaDB** | 全部管理功能 | **无复制、无备份** | 手工。丢失即丢失所有 center 创建的 VM 定义（SYS-43） |
| 节点 MariaDB | 节点 ferrovirt 起不来，同步失败 | 无 | 手工；内容可从 center 和主机重建（未验证） |
| hyper-agent、lictor | 见 §3.5 | 无（每主机一个，合理） | systemd 重启 |
| concilium 主节点 | 重新选举期间无调度 | 选举 | 自动；但成员视图和 epoch 只在内存 |
| kestreld、nginx | 监控、界面 | 无 | systemd 重启 |
| petrel mon | 未在本阶段审计 | Raft | 见 petrel 组件文档 |

center 作为单点在产品定位上可以接受（对标 vCenter），前提是它的数据可恢复、且它不在线时各主机能独立运转。前者现在不成立。

### 3.7 S7 部署角色：部分

三种角色安装的包完全相同（都装 `xvirt-meta`），只是启用的服务不同。

| 角色 | 启用的服务 |
|---|---|
| standalone | OVS、xvirt-resource-plan、lictor、hyper-agent、conciliumd、MariaDB、nginx、ferrovirt、kestreld、dcui |
| management | MariaDB、kestreld、nginx、ferrovirt、dcui |
| compute | OVS、xvirt-resource-plan、lictor、hyper-agent、conciliumd、MariaDB、ferrovirt、dcui |

缺口：

- 没打包却被调用的工具（SYS-39）。
- 未声明的运行时依赖：lictor 要执行 `petrel-vhost` 和 `websockify`，包依赖里都没有。
- 启动顺序只在 `xvirtctl`（SYS-44）。
- `xvirtctl install-units` 会重写单元文件，重写后的 lictor 单元丢了资源限制行；`xvirtctl` 里的源码路径已失效。
- hyper-agent 唯一的 `prerm` 停的是错误的单元名（`hyper-agent.service`，应为 `xvirt-hyper-agent.service`）。
- NetworkManager 被声明为依赖，首启时又被屏蔽。
- 被声明为 conffile 的配置在首启时被原地修改，以后升级默认配置时会弹提示或静默保留旧文件。
- xvirt-dcui 的 postinst 自行启用并重启服务，与"只有 xvirt-init 在首启时启用服务"的约定不符。

监控：出包的只有 kestrel。ferrovirt 只读 kestrel。旧栈没有任何包引用（SYS-51）。

### 3.8 S8 演进中的替换：否

| 替换 | 现状 | 终态与计划 | 判断 |
|---|---|---|---|
| OCFS2 → fulmar | fulmar 后端已接入 hyper-agent、lictor、ferrovirt 和打包；ferrovirt 已禁止在 OCFS2 上新建 VM；**QEMU 驱动没合入出包分支**（SYS-11）；`fulmar diff/fiemap` 只有设计；没有 OCFS2 存量迁移路径和退役条件 | 有设计稿，没有切换计划 | 切到一半，当前状态不可用 |
| VictoriaMetrics → kestrel | 消费侧已全部切到 kestrel；旧栈残留（SYS-51） | 有计划（架构总览 §16.3.8，K0 至 K4），各阶段都是"代码已写、未编译未验证" | 方向明确，要清理残留并验证 |
| cdp 旧 recorder → cdplog | 两代并存 | 没有退役条件（SYS-52） | 无计划 |
| qemu-img convert → aegis-img | 调用点已切换；其余 `qemu-img` 子命令按决定保留 | 明确 | 符合，待编译测试 |
| virt-control → ferrovirt | 已完成；文档残留 | — | 完成 |

**文档严重滞后于代码**：仓库索引把 kestrel 写成"尚无生产组件接入"、把 fulmar 写成"未编译未测试的骨架"，而两者都已经接入了 hyper-agent、lictor、ferrovirt 和打包脚本。

### 3.9 S9 组件数量：部分

纯计算节点空闲时的常驻进程：OVS（2 个）、lictor、hyper-agent、conciliumd、MariaDB、ferrovirt、xvirt-dcui，另加 sshd、chrony 等。按需：petrel mon / osd / vhost、fulmard、每个备份票据一个 `qemu-nbd`。

可精简的（SYS-61）：

- 没有加入集群的主机上的 conciliumd。
- 纯计算节点上的 MariaDB 加完整 ferrovirt：只为了纳管握手和被 center 拉取同步。结合 SYS-17（两个库互相覆盖），更合理的是节点上不设库，由 center 直接经 hyper-agent 获取主机事实。这是架构层面的改动，需要单独评估。
- nginx 在计算节点上。

建议保留为独立进程的：lictor 与 hyper-agent 分开是对的（hyper-agent 重启不影响 QMP 的持有），但要共用一个库。

仓库清理建议：

| 类别 | 仓库或目录 |
|---|---|
| 遗留，可归档 | `krait`、`imgtools`、`ocfs2`（fulmar 就绪后）、`xvirt/monitoring`、`xvirt/cicd` |
| 未接入、未打包 | `cdp`、`cdp-agent`、`xdesk-client`、`aegis-cbt`、`petrel-agent`、`petrel-manager` |
| 被调用但未打包 | `snapshot-helper`、`xvirt-blockdiff`、`xvirt-snapmig`、`petrel-snapdiff` |
| 临时检出 | `qemu-fulmar/`、`spdk-analysis` |

### 3.10 文档与代码不一致（A3）

- `xvirt/README.md`、`PACKAGING.md`、`cicd/PIPELINES.md`、`build-deb-xvirt/README.md`：仍是 virt-control、RPM、Rocky、Prometheus 口径。
- `xvirt-repository-index.md`：kestrel、fulmar、监控的状态过时；登记了 xvirt-dcui 但工作区没有源码。
- `ferrovirt/docs/host-enrollment.md`：把 5571 描述为事件上行通道（实际是死代码）。
- `hyper-agent/API.md`：覆盖 23 / 179。
- `ferrovirt/src/service/vm_migrate.rs` 头注释称失败会中止，收尾路径上实际不会。
- `conciliumd.service` 的注释称 lictor 不是 systemd 单元。
- lictor 的 `event_publisher.py`、`shell.py` 里还是 hyper-agent 的端口号。
- 前端 `HostMonitor.jsx` 里还有 VictoriaMetrics 的排障文案。
- `snapshot-helper/src/memtier.o` 是提交进仓库的编译产物；`hyper-agent/snapshot-helper/` 是空目录。
- 总则自身要修正的：§3 所有权表（放置决策权威、sidecar 写入者、缺"VM 所在主机"和"快照事实来源"两行）；§2 的 aegis-sdk 分层；§4 缺主机间对等通信和 VNC 通路。

## 4. 关键链路详述

### 4.1 HA 故障转移

设计上的链路：主机失联 → concilium 判定（心跳 600 毫秒，1800 毫秒无响应判离线）→ 法定人数 → fencing → 主节点把资源改派到另一节点 → 该节点的执行器调 RA `start` → `lictor start <uuid>`。

**现状：这条链路在产品里是断的（SYS-12）。** 在 ferrovirt、hyper-agent、lictor、xvirt 里都找不到创建 concilium 资源的调用；`cluster.ha_enabled` 存了、读了，但没有下发。所以目前 concilium 只是在维持成员关系和选主，没有任何 VM 受它管理。

这也意味着下面这些问题现在不会触发，但 HA 一旦接通就会同时出现：

| 步骤 | 问题 |
|---|---|
| 法定人数 | 种子节点永久强制活跃（SYS-01）；动态法定人数连续分区后可能出现两个活跃分区（concilium 组件文档 D-1，推断） |
| fencing | 控制面建的集群没有 IPMI 配置（SYS-02）；即使配了，STONITH 不看结果就启动 |
| 自我隔离 | 只在边沿触发，守护进程重启后不触发（SYS-15）；只是正常的 RA 停止，没有看门狗 |
| 状态检查 | 失败即改派，不停旧的（SYS-03）；RA 超时 60 秒而 lictor CLI 默认 900 秒 |
| 启动 | 目标主机不一定有启动所需的文件（SYS-16） |
| 之后 | 数据库不知道 VM 换了主机（SYS-06）；用户再做迁移或编辑会和 concilium 冲突（SYS-04） |

所以 HA 不是"接上线就能用"，而是需要先定下"VM 所在主机"的所有权模型（§3.3），再按 concilium 组件文档的 K-1 至 K-8 把安全性规则补齐。

### 4.2 在线迁移与存储迁移

**在线迁移**的步骤序列由 ferrovirt 的一个内存任务持有：

1. 源端 `migrate_export`（60 秒）
2. 目的端 `migrate_incoming`（120 秒）：写 VM 目录，起 `-incoming` 的 QEMU
3. 源端 `migrate_out`（外 660 秒，内 600 秒）：发起迁移，每 0.5 秒查询进度
4. 目的端 `migrate_finish`（外 180 秒，内 120 秒）：`cont`
5. 改库：`UPDATE vm SET host_id`
6. 源端 `migrate_cleanup`（60 秒，结果被忽略）

各步失败后的状态：

| 失败点 | 结果 |
|---|---|
| 第 3 步内层 600 秒超时 | lictor 返回失败但不取消迁移；ferrovirt 杀掉目的端。若迁移恰在这个窗口内完成，源端停在 postmigrate |
| 第 4 步失败或超时 | **两边都不运行**（SYS-07）。代码里的补偿（中止目的端）在 `?` 之后，执行不到；注释写的是"运维介入" |
| 第 4 步之后、第 5 步之前 ferrovirt 退出 | VM 在目的端运行，库指向源端（SYS-08） |
| 第 6 步失败 | 源端留一个占着内存的 postmigrate QEMU；`migrating-<uuid>` 标记残留，使该主机的放置控制器暂停 |

已有的保护：迁移后源端发来的关机事件会被识别为过期而不落库；清理时拒绝删除 fulmar 上的盘。

**在线存储迁移**（SYS-09）：每块盘依次 `storage_mirror_start` → 链迁移 → 暂停点快照，然后逐个 `storage_mirror_complete`，再拷配置、改库、重命名源配置。切换不是原子的，中间任何一步失败或 ferrovirt 退出，运行中的 QEMU、数据库、磁盘上的配置三者就不一致。

共同的根因：**多步编排只存在于 ferrovirt 的内存里，没有持久化的步骤记录，重启后无法续做或回滚**。这与 SYS-21 是同一个问题。

### 4.3 VM 创建、开机、关机、编辑

| 操作 | 顺序 | 是否符合 R-F1 | 主要问题 |
|---|---|---|---|
| 创建 | 主机先建，再落库 | 符合 | 两头都不清理（SYS-24）；ferrovirt 超时后主机留下孤儿目录，没有对账能发现 |
| 开机 | 主机先启，再落库 | 符合 | 幂等（已运行则直接成功）；启动超时不清理（SYS-23）；外层 60 秒可能短于内层各步之和 |
| 关机 | 主机先停，再落库 | 符合 | "停止"的实际语义是先 ACPI、60 秒后静默强杀，文档没写；"关机"不同步落库，只靠事件，丢了要等约 180 秒 |
| 编辑 | **先落库，再生效** | **不符合** | SYS-25；`update_vm` 60 秒超时后 ferrovirt 回滚库并删新盘，而 hyper-agent 可能仍在写配置，结果是主机上的配置引用了已删除的盘；离线路径不验证 VM 确实已关机（SYS-10） |

电源状态回到数据库的路径：QMP 事件 → lictor PUB 5561 → hyper-agent 转发 → PUB 5558 → ferrovirt 订阅 → 落库并推 WebSocket。两处 PUB 的高水位都是 1024，满了丢弃；任一端重启期间的事件丢失。兜底是每 60 秒按主机对账：运行状态 1 拍修正，暂停 2 拍，关机 3 拍。防抖计数只在内存里。

### 4.4 guest 写 IO 与主机资源

**三条写路径**（从 virtio 队列到物理盘）：

| 路径 | 进程数 | 用户态拷贝 | 落盘方式 | 说明 |
|---|---|---|---|---|
| qcow2 / raw 文件 | 1（QEMU） | 0（对齐时，推断） | Linux AIO + O_DIRECT | 缓存默认 `none`、`aio=native`，每盘可配。无 iothread（SYS-65） |
| petrel vhost-user-blk | 3（QEMU、petrel-vhost、petrel-osd） | 约 8 次 | OSD 侧带缓冲写 + 整设备 `sync_all`；64K 以下的写先进 redb 再重写一遍 | 写在 vhost 进程的内存缓存里就确认（SYS-64）；副本扇出在本地提交之后才开始 |
| fulmar | 2（QEMU、fulmard） | 1（拷进共享内存 slab） | io_uring + O_DIRECT | fulmard 默认 1 个 IO 线程，全主机的 VM 共用；QEMU 驱动未合入出包分支（SYS-11） |

petrel 路径与"数据路径少拷贝、缓存模式显式、默认 none"（R-R5）差距最大：拷贝次数最多、两处用了页缓存、VM 上配置的缓存模式对它不起作用。

**缓存模式的一致性**：lictor 的开机与热插、ferrovirt 加盘、`aegis-img`、NBD 导出、cdp、memtier 都是 `none` 或 O_DIRECT。不一致的是 petrel-vhost（恒为回写）、petrel-osd（带缓冲写）、`petrel_chain` 的 `dd`、`snapshot-helper`（SYS-63、SYS-64、SYS-68）。另外，lictor 遇到不认识的缓存模式字符串会静默当作 `none`。

**CPU 归属**：

| 进程 | 实际所在 | 问题 |
|---|---|---|
| QEMU vCPU | `vm-<uuid>.scope`；浮动型在 `machine-shared.slice`，独占型在 `machine.slice` 并 1:1 绑核 | — |
| QEMU 主循环、AIO 线程 | 同一个 scope；独占型 VM 的可用核就是被绑的那几个 | 模拟器线程与 vCPU 抢核（SYS-65）；拆分在设计稿里列为可选项 |
| scope 启动失败时的 QEMU | lictor 的 cgroup | SYS-62 |
| petrel-vhost | 继承 lictor 的服务 cgroup | 数据面进程挂在管理进程名下，资源不单独计量 |
| petrel-osd、mon | 继承 hyper-agent 的服务 cgroup | 同上 |
| lictor、hyper-agent、ferrovirt、MariaDB、conciliumd、OVS、nginx | `virt.slice`，靠 drop-in，重启服务后才生效 | SYS-41 |
| kestreld、fulmard | 不在名单里，落在 `system.slice` | SYS-41 |

在 cpuset 已生效的前提下，没有发现管理进程会跑到独占型 VM 的核上，例外是 scope 回退和尚未重启的服务。fulmard 的忙轮询模式（每个 IO 线程占满一个核）没有和资源规划里的专用核池关联。

**内存是否计入资源规划**：

| 占用方 | 是否计入 |
|---|---|
| 每 VM 的 QEMU 开销（3% + 300 MB） | 是 |
| memtier 常驻下限 | 是 |
| petrel-vhost 每卷缓存 | **否**（SYS-64） |
| petrel-osd：redb 缓存、空闲块集合（随容量增长）、带缓冲写产生的页缓存 | **否**（SYS-63） |
| fulmard：每数据存储 1024 MiB 元数据缓存、每连接约 13 MB | **否** |
| cdp-recorder 两个 512 MiB 内存池 | **否**（目前没有被 lictor 或 hyper-agent 拉起） |

资源规划对管理面只有一个按比例的整体预留（系统 4% 封顶 8 GiB，虚拟化管理 8% 封顶 16 GiB），只设了 `MemoryMin`，没有上限。存储数据面进程的内存随卷数和容量增长，这部分现在既没有预留也没有限制。

**每 VM 的管理开销**（一块盘、一张网卡，读代码估算，待 P5 实测）：约 15 次 QMP / 分钟（其中 lictor 指标采集 14 次），0 次 fork，lictor 侧 2 个 fd，无额外线程。启用 memtier 再加 24 次 QMP / 分钟；用 petrel 盘再加一个 petrel-vhost 进程；若被 HA 纳管再加 18 次 fork / 分钟。

**主机空闲时的周期性 fork**（SYS-66）：0 台 VM 时约 34 次 / 分钟，主要来自 ferrovirt 每分钟一次的 `get_host_info`（约 28 次）。center 和节点的 ferrovirt 都会轮询，所以被纳管的主机上这个数字要乘以 2。

## 5. 整改建议

按"先堵住会出事故的，再修结构"排序。每一项是否做、何时做，由你决定。

### 5.1 现在就该做的（不涉及架构调整）

1. **收紧暴露面**：lictor 的两个端口改绑回环或 unix socket，删掉防火墙放行（SYS-31）。这是改动最小、收益最大的一项。
2. **修在线迁移收尾**：让补偿分支可达；`migrate_finish` 失败时在源端 `cont`；`migrate_out` 超时先 `migrate_cancel`（SYS-07）。
3. **fulmar 驱动**：合入出包分支，或者在 lictor 里探测 QEMU 能力后再生成 `driver=fulmar`；二者未就绪前，ferrovirt 不应禁止 OCFS2（SYS-11）。
4. **打包缺失的四个工具**（SYS-39）。
5. **给 center 数据库加定时备份**（SYS-43）。
6. **日志轮转与 journald 上限**；日志级别降到 INFO（SYS-40）。
7. **离线编辑前在 hyper-agent 侧确认 VM 已关机**（SYS-10）。

### 5.2 需要先定方案的

| 议题 | 要决定什么 | 关联 |
|---|---|---|
| "VM 所在主机"归谁 | 建议：concilium 纳管的 VM 由 concilium 唯一决定，ferrovirt 的迁移改为向 concilium 提交请求，并订阅其放置事件来更新库；未纳管的 VM 由 ferrovirt 决定 | SYS-04 至 SYS-06、SYS-12 |
| HA 的安全性 | 在接通之前按 K-1 至 K-8 补齐：法定人数、fencing 成功才接管、看门狗、状态未知不等于已停止 | SYS-01 至 SYS-03、SYS-15 |
| 多步操作的持久化 | 任务步骤落库，重启后续做或回滚；启动时清扫中间态 | SYS-08、SYS-09、SYS-21、SYS-25 |
| 超时与取消 | 约定外层超时必须不短于内层；超时后发取消；下层支持取消；状态标为"未知，待对账" | SYS-29、SYS-30 |
| center 与节点双库 | 保留双库则要有版本和明确的方向；或节点不设库 | SYS-17、SYS-61 |
| 控制通道认证 | ZMQ CURVE 或限定到管理网加共享密钥；5570 不再传口令 | SYS-32 至 SYS-35 |
| 同层接口 | 把文件当接口的地方改成显式的 action；sidecar 归一个写入者 | SYS-18、SYS-36 至 SYS-38 |
| hyper-agent 与 lictor 共用库 | 抽出服务框架和 VM 定义模型；删掉两边的不可达代码 | SYS-46 |
| 磁盘工具收敛 | `libaegisdisk` 作为唯一的虚拟磁盘 IO 库，`aegis-img` 扩成一族子命令，吸收 blockdiff 和 aegis-cbt；归档 imgtools | SYS-47、SYS-48 |
| 守护进程看护 | petrel 的守护进程和 petrel-vhost 交给 systemd（模板单元），或由 supervisor 周期检查并重启 | SYS-20 |
| 存储数据面的资源归属 | petrel-vhost、petrel-osd、fulmard 各自成 slice，按卷数和容量计入资源规划并设上限；petrel-osd 改 O_DIRECT；评估 iothread | SYS-41、SYS-63 至 SYS-65 |
| `get_host_info` | 改为读 `/proc`、`/sys`，或把不变的硬件信息缓存起来，只周期采集会变的部分 | SYS-66 |

### 5.3 总则与文档要改的

见 §3.10 最后一条。建议在本报告评审后一并修订 `system-architecture.md`。

## 附录 A：组件间接口清单

| 端点 | 服务方 | 调用方 | 监听 | 认证 | 版本 |
|---|---|---|---|---|---|
| 8080 REST + WebSocket | ferrovirt | nginx、aegis-sdk、ferrovirt（节点间） | 所有网卡 | JWT；明文 HTTP | 无 |
| 5570 节点命令 | ferrovirt（节点） | ferrovirt（center） | 所有网卡 | 消息体内带同步令牌或 root 口令，明文 | 可选字段，无握手 |
| 5571 节点事件 | ferrovirt（节点） | —（两端都是死代码） | 所有网卡 | 无 | — |
| 5556 agent 请求 | hyper-agent | ferrovirt | 所有网卡 | 无 | 无 |
| 5557 文件传输 HTTP | hyper-agent | ferrovirt、浏览器 | 所有网卡 | URL 里的一次性令牌；明文 | 无 |
| 5558 agent 事件 | hyper-agent | ferrovirt | 所有网卡 | 无 | 无 |
| 5560 lictor 请求 | lictor | hyper-agent、lictor CLI | 所有网卡（只需本机） | 无 | 无 |
| 5561 lictor 事件 | lictor | hyper-agent | 所有网卡（只需本机） | 无 | 无 |
| 7700 gossip | concilium | concilium | 配置地址，缺省所有网卡 | 无 | 无（`ver` 是配置版本） |
| `/run/conciliumd.sock` | concilium | `conc`、hyper-agent | unix，0660 | 文件权限 | 无 |
| `conc` CLI | — | hyper-agent | — | — | 退出码加 JSON |
| lictor CLI | — | RA（由 concilium 执行） | — | — | 退出码 |
| 6790、6800–6820 | petrel mon、osd | petrel 各进程、lictor | 管理 IP | 无 | 无 |
| `/run/fulmar/<ds>.sock` | fulmard | lictor、hyper-agent、QEMU | unix | 文件权限 | 无 |
| fulmar DLM | fulmard | fulmard | 调用方给定 | 无 | 只有魔数 |
| QMP `monitor.sock` | QEMU | 仅 lictor | unix | 文件权限 | QMP |
| xvirt-tools 通道 | QEMU chardev | lictor；guest 内 xvirt-tools | unix / virtio-serial | 无（设计如此） | 握手、协议版本、能力列表 |
| VNC / websockify 6900–6999 | lictor 拉起 | 浏览器经 nginx | 回环 | VNC 口令；nginx 不鉴权 | RFB |
| Aegis NBD 导出 | hyper-agent 拉起的 qemu-nbd | aegis-sdk | 所有网卡 | 只有随机导出名 | NBD |
| 7410 kestrel 推送 | kestreld | hyper-agent、lictor | 所有网卡 | 令牌，出厂为空 | 魔数、版本、握手 |
| 7411 kestrel 查询 | kestreld | ferrovirt | 打包后为回环 | 无 | 无 |
| 9101 Prometheus | hyper-agent | （旧栈） | 所有网卡，默认关闭 | 无 | — |
| cdplog-shipd | shipd | shipd | 参数给定 | 无 | 版本须严格相等 |
| 迁移 49152–49200 | 目的端 QEMU | 源端 QEMU | 指定地址 | 无 | QEMU 迁移流 |

## 附录 B：超时倒挂清单

| 调用 | 外层（ferrovirt） | 内层 |
|---|---|---|
| 所有转发到 lictor 的 action | 15 至 180 秒 | hyper-agent 到 lictor 固定上限 1800 秒 |
| 内存快照创建 / 回滚 | 300 秒 | lictor 600 秒 |
| petrel 快照回滚 | 300 秒 | 3600 秒 |
| petrel 快照删除 | 120 秒 | ublk 600 秒 |
| `petrel_clone_disks` | 6 小时 | hyper-agent 上限 1800 秒 |
| `storage_mirror_start` | 3660 秒 | lictor 3600 秒；hyper-agent 上限 1800 秒 |
| 离线克隆 `create_vm` | 300 秒 | `aegis-img` 无上限 |
| `update_vm`、`create_vm` | 60 秒、300 秒 | `qemu-img`、`fallocate` 无上限 |
| 开机 | 60 秒 | lictor 各步之和可超过 60 秒 |
| 热插拔 | 60 秒 | 3 至 4 条 QMP，每条 30 秒 |
| 经 concilium 启停 | 60 秒、30 秒 | `conc` 6 + 180 秒；RA 60 秒；lictor CLI 900 秒 |

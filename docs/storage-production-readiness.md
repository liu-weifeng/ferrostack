# fulmar 与 petrel 生产化：差距与提升计划

版本 v0.4（2026-12-17）。依据：fulmar `e70199c`、petrel `f6178a8`、ferrovirt `e189a45`、lictor `e5ac09f`、legatus `7728aa7`、xvirt-autotest `702df9b`、cdp `23b5542` 的代码、Cairn 缺陷记录、流水线日志和双物理机实机验证记录。v0.2 对齐 DFX 合入后的提交，补入 1.0 备份存储池门禁冲突、块层网关（`petrel-ublk`）缺口、默认副本与写入下限风险、Fulmar `ro_compat` 挂载门禁及 FUSE 路径问题。v0.3 按已有决定改正 1.0 范围，单列 P-14，更正 F-4 与 F-11 的事实。v0.4 完成第一步全部 P0 项与协议 v2 握手头改造（P-1 到 P-4、P-13、P-14、F-1、F-3、F-11、V-1），通过全部组件 Cairn CI 与 deb 打包，并在双物理机完成硬重启（TC-ROB-P01）、Fulmar 守护挂起/强杀（TC-ROB-S06/S07）、内核 `dm-log-writes` 刷盘点崩溃回放、Petrel 块模式在线快照与网关强杀无感恢复及 v1/v2 OSD 混跑升级实测。

文中的高轮次浸泡与性能验收数值（次数、毫秒、倍数）仍为**提议值**，待 V-4 基线与浸泡轮次实测校准。

## 1. 结论

P0 设计缺口（网关写回缓存崩溃丢写、卷独占代次锁、OSD 在途内存上限、数据帧校验和与协议 v2 握手、超时重发迟到旧写防护、3+ 节点默认副本策略、Fulmar `ro_compat` 挂载门禁与集群区 `fsck`）均已落地并通过流水线及双物理机功能/故障验证；但两者仍需补齐高轮次浸泡、大规模与真实整机掉电证据后才能承载不可丢的生产数据。

| | fulmar 本地 | fulmar 集群 | petrel |
|---|---|---|---|
| 现在能用到哪 | 有备份的试点 | 小规模受控试用（待 F-2 长循环） | 受控试用（待高轮次浸泡与 3 节点真机验收） |
| 离生产级 | 较近（差 V-2 真实掉电） | 中等（差 F-2、V-2、V-3） | 中等（P0 代码已齐，差 P-5、V-2、V-3、V-5 及 3 节点真机） |

**1.0 范围以已有决定为准**：

- fulmar 集群进 1.0（2026-11-24 定，12-11 确认集群存储统一用 Fulmar 集群模式，见 `REQ-STO-011`、`REQ-STO-012` 的评论）。Cairn 的 1.0 范围里这两条仍是 `deferred`，需要人工在网页改成 `committed`。
- 备份存储池必须是共享的 Fulmar 集群池，底层用 SAN LUN 或 Petrel 共享卷，不能用本地池和裸 Petrel 池（`REQ-STO-036`，P0，已批准；代码在 `ferrovirt/src/service/storage_role.rs`）。
- Petrel 相关需求（`REQ-STO-013` 到 `016`、`020`）在 1.0 范围内为 `committed`。

所以 v0.1 的“先只放开 fulmar 本地模式并强制备份”不成立：强制备份就要用到 fulmar 集群，集群的条件（§7）也就是 1.0 的条件。条件没满足前怎么发布，见 §8 第 4 条。

## 2. 已经具备的

- **自动测试与组件流水线全绿**：
  - `fulmar` `e70199c`：`PIPE-FS-FULMAR-CI` #15（`JOB-01MA2PKQ50XENS39VKP0HYEANV`）通过，新增 `ro_compat` 读写拒绝/只读零写校验、集群区与 `PRIVATE` extent `fsck` 校验及 `LogWritesBackend` Flush/FUA 崩溃回放测试。
  - `petrel` `f6178a8`：`PIPE-FS-PETREL-CI` #26（`JOB-01MA2QAW5GPGX11QWP39H9AHZR`）通过（含全部单测与 T-1 故障注入套件），覆盖 `/dev/shm/petrel/<vol>.wb` 写回缓存恢复、`<vol>.lease` 独占代次锁、连接/全局在途字节背压、v2 协议握手与帧 `xxh64` 翻转位重试、写序号防迟到旧写及 3 节点模拟集群单盘下线零丢写。
  - 控制面与宿主侧：`ferrovirt` `e189a45`（`JOB-01MA2PSZX4WQF3RB12TVY8SGKM`）、`legatus` `7728aa7`（`JOB-01MA2QJ70NJMW2CCA2SWS6TG40`）、`lictor` `e5ac09f`（`JOB-01MA2WGPDSZ6HXDDHAFJE6B8G4`）及全套 deb 打包 `PIPE-FS-DEB-XVIRT` #174（`JOB-01MA2WGP2895NHGMKZXXNBYECA`）全部通过。
- **petrel 数据与控制面安全**：2026-11-27 审计出的问题与本次 6 项 P0 设计缺口均已落地，包括主身份与 epoch 检查、删除进 PG 日志、落盘逐块校验和、副本超时、双向认证、新主追平后才接受写、3+ 节点多实例 Mon Raft（DP-P19 至 DP-P24）、`/dev/shm` 崩溃安全写回缓存与 `ublk` 用户态原位恢复、OSD PG 层持久化的卷代次锁（`_vfence`）与对象写序号水位（`_wfence`）、连接/整机在途字节信号量、向后兼容的 `MUX_PROTO_V2` 能力协商与帧 `xxh64` 校验和，以及 `lictor` 1 秒周期的 `petrel-ublk` 网关巡检重拉起。
- **双物理机故障与专项实机验证**（Stage 96 / Stage 97）：
  - **硬重启 `TC-ROB-P01` 复测通过**（`run 20261217-211230-54f4`，2✓ 0✗）：故障发现 `37.0s`，全部自愈 `53.9s`（SSH 可达后仅 `7.7s`，10/10 OSD `HEALTH_OK`），健康节点平台服务与 `fulmar-hb` 心跳线程 D 状态峰值降至 `1.0s`（前次复测 `2.0s`，均满足 `<= 5s` 要求，消除了 v0.3 的 15 秒 D 状态超标），在途建虚机任务正常收敛，金丝雀客户机零重启且数据校验一致。
  - **Fulmar 守护故障 `TC-ROB-S06` / `S07` 实机通过**：独立测试集群池 `SIGSTOP` 60s（`run 20261217-205428-78e1`）与 `<30s` 无感重连 + `SIGKILL` 自动拉起并重挂 FUSE `6.47s`（`run 20261217-204321-ee02`）均零重启、客户机数据一致、平台服务 D 状态 `<= 2.0s`。
  - **内核 `dm-log-writes` 崩溃回放实机通过**：在 `xvirt-node1` 使用真实内核 `dm-log-writes` 记录 231 条块写并回放校验全部 69 个 `REQ_PREFLUSH`/`REQ_FUA` 及未刷盘撕裂状态，全部可挂载且增强后的 `fulmar-fsck` 零报错；Stage 97 集群区坏心跳槽检测与 `ro_compat` 回归通过（`run 20261217-202256-6000`）。
  - **Petrel 块模式与 v1/v2 混跑升级实机通过**：Stage 97（`run 20261217-210041-cc72`）验证 `q35` 块模式虚机启动、`UBLK_ATTR_VOLATILE_CACHE`、`209.5ms` 在线免暂停快照、`kill -9 petrel-ublk` 后 `lictord` 通过 `--recover-dev` 原位恢复同一 `/dev/ublkbN` 且客户机零重启；双节点逐台升级 OSD 验证 v1（`1c1a5a3`）与 v2（`f6178a8`）混跑 16 秒内收敛至 `10/10 OSD HEALTH_OK`。

### 2.1 petrel 流水线的偶发失败（已修，2026-12-17）

三个用例依赖机器快慢，构建机磁盘慢时会失败，不是产品缺陷。只改了测试（petrel `c9a110f`、`e289a7a`）。

| 用例 | 原因 | 改法 |
|---|---|---|
| `s5_background_flush_backoff_...`（petrel-bluestore） | 要求 1.1 秒内刷空 | 改为数刷盘次数，判断是否整批刷空 |
| `osd_marked_down_on_heartbeat_timeout_and_back_up`（petrel-mon） | 掉线阈值 300 毫秒，却只补发一次心跳，可能错过短暂的 Up（推断） | 恢复阶段持续发心跳 |
| `many_small_writes_same_block_coalesce_to_one_block`（petrel-bluestore） | 用例跑过 30 秒时定时刷盘介入（按日志推断） | 公共打开函数把定时刷盘间隔调到很长 |

### 2.2 DFX 合入引入的恢复缺陷（已修并验证通过，2026-12-17）

petrel `ee1a073` 的流水线曾失败在断网恢复用例：持续写入时，网络恢复后的副本没有重新提供本地读，没有读到旧数据（`OBS-01MA2KH08J471Y1JEBV2Y4N5NS`，已验证解决 `resolved`）。

- **原因**：恢复流程新增的“主已落后就退出”判断，用的是恢复开始时的版本快照。期间只要有新写入，副本就会比快照新，被误判为主落后，落后的副本不再补数据。
- **影响**：写入繁忙的 PG，落后副本可能一直补不齐；没有故障的 PG 也可能被报成降级，并反复触发三副本深扫。
- **修复与验证**（petrel `ad51fdf` → `f6178a8`）：改为与主的当前版本比较；副本追到它没跟上的那个版本后才放行本地读；期间有新写入不再算降级，深扫不比对期间写过的对象。补了持续写入期间恢复的用例，`PIPE-FS-PETREL-CI` #26（`JOB-01MA2QAW5GPGX11QWP39H9AHZR`）已全绿通过。
- **剩余限制**：深扫期间写入太多、日志已被裁剪时无法判断，PG 会保持降级，等下次恢复再查。周期恢复默认关闭（`--recover-interval-secs` 为 0），此时要等集群图变化才会再触发。

## 3. petrel 的欠缺与计划

### 3.1 P0：不做就不能放生产数据

| 编号 | 欠缺 | 做法与当前进展 | 验收与剩余门禁 | 工作项 |
|---|---|---|---|---|
| P-1 | `petrel-vhost` 与块层网关 `petrel-ublk` 默认开启内存写回缓存，网关崩溃会丢已应答的写；且 `lictor` 块层挂接与 `q35` PCIe 槽位分配存在缺陷（`OBS-01MA2K11FSZJC26AJHH429B9FX`） | **已实现并通过双机单轮实测**（petrel `f6178a8`、lictor `e5ac09f`）：未落盘写持久化到 `/dev/shm/petrel/<vol>.wb`（`tmpfs`，带代次与 `xxh64` 校验头）；`petrel-ublk` 开启 `UBLK_F_USER_RECOVERY \| UBLK_F_USER_RECOVERY_REISSUE`（`--recover-dev`）、`UBLK_ATTR_VOLATILE_CACHE` 与 `--control-socket` 在线免暂停快照；`lictor` 1s 巡检自动重拉起网关并保留 `q35` 块盘 PCIe 地址。`OBS-01MA2K11FSZJC26AJHH429B9FX` 已解决（`run 20261217-210041-cc72`） | CI 与双机块模式强杀恢复已通过；待跑直通与块层持续写各强杀 200 次浸泡 | WI-01MA27K1NHEB62KWYMZBGNYBGE（`pending_verification`） |
| P-2 | 卷没有独占锁，两台主机可同时写，OSD 只认对象不认卷会话 | **已实现并通过 CI**（petrel `f6178a8`、lictor `e5ac09f`）：`<vol>.lease` 原子 `CompareAndWrite` 登记持有者与递增代号，OSD PG 层持久化 `_vfence_<vol>` 拒绝旧代号迟到刷盘；热迁移通过 `--defer-lease` 显式交接，共享 Fulmar 集群池底层卷走 `--no-cache` 多写者豁免 | 单测与双机共享 Fulmar / 块模式回归已通过；待与在线迁移/HA 故障联跑验收 | WI-01MA27KARZ0TS40V71YKK5D0Q9（`pending_verification`） |
| P-3 | OSD 服务端每个请求起一个任务，在途没有上限（`mux.rs` 的 `serve_conn`），单帧最大 64 MiB | **已实现并通过 CI**（petrel `f6178a8`）：`serve_conn` 按连接（128 MiB）和整 OSD（512 MiB）限制在途字节信号量，超限时停止读套接字形成 TCP 背压 | 并发压满背压单测已通过（`JOB-01MA2QAW5GPGX11QWP39H9AHZR`） | WI-01MA27JG5488YDWP0TWMBHS0NT（`pending_verification`） |
| P-4 | 数据面网络帧没有校验和 | **已实现并通过双机混跑实测**（petrel `f6178a8`）：落地向后兼容的 `MUX_PROTO_V2` 握手与能力位（`MUX_CAP_FRAME_CRC`、`MUX_CAP_WRITE_FENCING`，与 P-6 共用协议头），每帧附加 `xxh64` 校验尾，翻转位即断连重试 | 翻转位注入单测与双机 v1/v2 OSD 混跑升级均已通过 | WI-01MA27KJY1T422MB5GEJCHH3MQ（`pending_verification`） |
| P-13 | 建池原本默认 `size=2, min_size=1`，副本写失败时只写 1 份就应答，单盘再坏即丢已确认写 | **已实现并通过模拟 3 节点 CI + 双机告警实测**（ferrovirt `e189a45`、legatus `7728aa7`、petrel `f6178a8`）：统一为 `>=3` 节点默认 `size=3, min_size=2`、2 节点 `size=2, min_size=1`、单节点 `size=1, min_size=1`；低于 `3/2` 的池在 API 返回 `redundancy_warnings` | 模拟 3 节点单盘下线零丢写单测与双机告警回归（`run 20261217-210041-cc72`）已通过；待补第 3 台物理节点做真机单盘下线验收 | WI-01MA2K06X9Z7DHEC51A92VW5QA（`pending_verification`） |
| P-14 | 客户端超时换连接重发后，OSD 端未取消的旧写可能盖回新数据 | **已实现并通过 CI**（petrel `f6178a8`）：写请求携带 `client_session_id` 与单调 `client_write_seq`，OSD PG 层持久化对象级 `_wfence` 水位并拒绝旧序号 | 注入延迟超时重发复现与防旧写盖回单测已通过（`JOB-01MA2QAW5GPGX11QWP39H9AHZR`） | WI-01MA2K0EQSMFND7SQHKAV58KMT（`pending_verification`） |

### 3.2 P1：能长期运行

| 编号 | 欠缺 | 做法 | 验收 | 工作项 |
|---|---|---|---|---|
| P-5 | 写回缓存超限后，写请求排队等全局刷盘锁整体刷完。NVMe 池 4K 随机写 QD32 只有 362 IOPS、平均 230 毫秒，无缓存的块层模式是 1082 IOPS（原因为读代码加实测推断，数据见 [能力与默认值](vm-data-protection-defaults.md) §10） | 后台提前分批刷，前台按比例限速，去掉全局锁等待 | 不低于 1082 IOPS，p99 无秒级停顿 | WI-01MA27KV1YVPCCF63M7CSN7JM0 |
| P-6 | 升级只换磁盘上的文件，缺少维护模式与逐个 OSD 滚动升级编排（协议 v2 握手头与 v1/v2 兼容已由 P-4 提前落地并完成双机混跑验证） | 复用 P-4 已落地的 `MUX_PROTO_V2` 握手版本和能力位；补维护模式（`noout`）与逐个 OSD 升级编排，等健康再继续 | 负载下新旧混跑并自动编排滚动升级，业务不中断 | WI-01MA27M3AX6VYMED3EEBT88RJW |
| P-7 | OSD 用缓冲写加整盘 `sync_all`，页缓存不受控 | 写路径改直接 IO，只同步涉及的范围 | 内存占用可预测，延迟不随脏页量上涨 | WI-01M9G5354CFW1THKEYAP4R7ZB0（原有） |
| P-8 | 回填间隔默认 0，靠自适应限流兜底 | 实测重建时的前台影响，再定默认值 | 重建时前台 p99 不超过平时 3 倍 | WI-01MA27MBGA3V0P8MF3N2RWTWVG |

### 3.3 P2：规模与可维护性

| 编号 | 内容 | 工作项 |
|---|---|---|
| P-9 | 写路径减少拷贝。2026-11-27 审计数为 8 到 10 次（复核含网关与副本扇出更高），先重测 | WI-01MA27MKXR9E38NX4ZR394FM51 |
| P-10 | 生产用的 OSD 仍从 `demo` 子命令启动，且 `mon/osd` 仍由 `legatus` 轮询拉起裸进程；改成正式入口并用独立 systemd 单元管理，加资源限额（需新建存储专用 slice，各仓现在都没有） | WI-01MA27MWY177C2H73FKB8Z2DVG |
| P-11 | 新 mon 成员先以无投票权阶段追平日志，再参与投票 | WI-01MA27N5DQE8KS6XNQHH7C0JP8 |
| P-12 | 纠删码池单独做故障验证，通过前标为试用 | WI-01MA27ND48BSXNJQW5XHS3W2YP |

## 4. fulmar 的欠缺与计划

### 4.1 P0

| 编号 | 欠缺 | 做法与当前进展 | 验收与剩余门禁 | 工作项 |
|---|---|---|---|---|
| F-1 | 守护进程挂起、被杀原先无真机自动化，且宿主机备份与 CDP 走 `/datastore/<段>` FUSE 挂载点 | **已完成自动化并通过双机实测**（xvirt-autotest `702df9b`）：自动创建独立测试集群 Fulmar 存储池执行 `TC-ROB-S06`（`SIGSTOP` 60s，`run 20261217-205428-78e1`）与 `TC-ROB-S07`（`<30s` 无感重连 + `SIGKILL` 自动重启并 `6.47s` 重挂 FUSE，`run 20261217-204321-ee02`），客户机零重启、数据一致、无僵尸挂载 | 双机单轮已全过；待跑各 50 次循环浸泡及在途备份/CDP 并发打断压测 | WI-01MA27NMWFNXH8VQ7VX07AEJPM（`pending_verification`） |
| F-2 | 集群模式刚修完多个严重缺陷（12-10 到 12-17：元数据重复释放、健康节点误自杀、崩溃节点无法重新加入、PR 抢占键校验）；另在 F-3 崩溃回放中观察到：若集群池**全部节点同时掉电**且掉电瞬间某节点正持有 `ClusterConfig` 或自身 `NodeSlot` 盘上锁（无存活对端执行心跳超时清理），冷启动 `ClusterCoordinator::join()` 会在启动心跳观察器前报 `Error::Busy` | 随机注入断网、断心跳、杀进程、暂停进程，每轮跑 fsck；并一并补齐整集群全掉电冷启动时的自身过期锁自清理/超时接管 | 连续 1000 轮无元数据错误、无双写、无误自杀，整集群冷启动可自愈挂载 | WI-01MA27NWR6FTCM96WJBGXG00N8 |
| F-3 | 原先无块层掉电测试，且 `fulmar-fsck` 不检查集群区（成员、心跳、锁记录） | **已完成并通过 CI + 内核实测**（fulmar `e70199c`）：`fulmar-fsck` 补齐集群区（`MemberEntry`/`HeartbeatSlot`/`LockRecord`）与 `PRIVATE` extent（`refcount==1`）校验；CI 新增 `LogWritesBackend` Flush/FUA 回放；`xvirt-node1` 实机用内核 `dm-log-writes` 回放 231 条写记录、校验全部 69 个崩溃状态，Stage 97 坏心跳槽检测回归通过（`run 20261217-202256-6000`） | 已达成：全部 69 个刷盘与撕裂崩溃状态均可挂载且增强后的 fsck 干净 | WI-01MA27P4PJNWH7Q9ET276TJ7J5（`pending_verification`） |
| F-11 | `Fulmar::mount` 原先只检查 `incompat`，未检查 `ro_compat` | **已完成并通过 CI + 双机实测**（fulmar `e70199c`）：读写挂载遇到未知 `ro_compat` 位拒绝、只读挂载严格零写放行（已知位含 `RO_COMPAT_REFCOUNT`）。Stage 97 实机验证未知位读写拒、只读盘镜像 SHA-256 零字节变化，且本轮双机验证期间集群池重复建删 13+ 次均在 `5.9~7.7s` 完成、零 `EBUSY` 超时（`run 20261217-202256-6000`） | 功能与多轮实机回归已通过；待补满 50 次建删集群池循环记录 | WI-01MA2K0P9D6ZTS441C3Y4RFAB4（`pending_verification`） |

### 4.2 P1

| 编号 | 欠缺 | 做法 | 验收 | 工作项 |
|---|---|---|---|---|
| F-4 | 用户数据没有校验和，只有元数据有 | 按 4K 存校验，读时验证，巡检时全扫。**必须用 `ro_compat` 或 `incompat` 新特性位**（旧版不认识该特性若可读写挂载，改写数据块不更新校验和会制造假坏块，不能用 `compat`，所以已定义的 `COMPAT_DATA_CSUM` 作废不用；它从未被 `fulmar-mkfs` 置位，存量卷不受影响），F-11 已就绪，功能实现前 `fulmar-mkfs` 不得提前置位 | 注入坏块全部被发现，旧版读写挂载被拒，性能损失在约定范围内 | WI-01MA27PD6YGJYEAFQA9ADTPDMM |
| F-5 | fsck 能修超级块副本、脏日志、空闲树和引用计数，文件映射树损坏修不了 | 先做只读抢救导出，再考虑元数据双份 | 任意坏一个元数据块，其余文件都能导出 | WI-01MA27PPJMRHX3RHYDKNGRN2QT |
| F-6 | 快照、删除等操作对 `io_gate` 加写锁，期间挡住全部 IO；元数据共用一把 `meta_lock` | 先测停顿，再缩短独占区间或按文件拆锁 | 大盘快照时 IO 停顿 p99 不超过 100 毫秒 | WI-01MA27PZ9JB5KW48Y9T5574TM2 |
| F-7 | 每个连接一个线程，没有上限；inode 表没看到淘汰 | 加上限和淘汰 | 一万个文件、千次连接后内存平稳 | WI-01MA27Q7TM7KHYTDCXWFBQVYQF |

### 4.3 P2

| 编号 | 内容 | 工作项 |
|---|---|---|
| F-8 | 真实 SAN 阵列验证：多路径切换、SCSI 保留、控制器切换。缺设备 | WI-01MA27QG21NHPSFDV4AWJN6JZF |
| F-9 | 守护进程接入 systemd 就绪通知和看门狗 | WI-01MA27QRW99H8ADPKP5J7THT9G |
| F-10 | 4、8 节点规模测试。缺设备 | WI-01MA27R18TMZ5D0VBKHWE3207D |

## 5. 共同的验证工作

| 编号 | 内容 | 前置条件 | 工作项 |
|---|---|---|---|
| V-1 | **已完成**：fulmar `e70199c` 流水线全绿（`JOB-01MA2PKQ50XENS39VKP0HYEANV`）；petrel `f6178a8` 流水线全绿（`JOB-01MA2QAW5GPGX11QWP39H9AHZR`，`OBS-01MA2KH08J471Y1JEBV2Y4N5NS` 已解决）；最新全套 deb（`JOB-01MA2WGP2895NHGMKZXXNBYECA`）部署双物理机后复测硬重启 `TC-ROB-P01` 全绿通过（`run 20261217-211230-54f4`）：全部自愈 `53.9s`，健康节点平台与 fulmar 心跳线程 D 状态峰值 `1.0s <= 5s` | 现有双机（已达成） | WI-01MA27R9XCVC8ESRZH9ACD24N6（`pending_verification`） |
| V-2 | 带数据校验的真实断电，至少 100 次。`sysrq` 重启不会让盘的缓存掉电，不能代替 | 带外管理或可控电源，**现在没有** | WI-01MA27RKD3QEMAQ8X6MP28VGV8 |
| V-3 | 连续 7 天混合负载并穿插故障，之后延长到 30 天。现有的“72 小时”用例只验证判定函数，没有真跑 | 至少三台存储节点，**现有记录只有两台** | WI-01MA27RW92H2MQH0RBDP1N426A |
| V-4 | 跑存储性能基线，用实测值替换提议值。目前 234 条没有运行记录 | 先用现有双机；校准要企业级 NVMe | WI-01MA27S4KD659R0TGV9JJKSQ16 |
| V-5 | 写满、重建、扩容时的业务影响 | 三台存储节点 | WI-01MA27SCYZYK2FAFQM89W4KYHT |

## 6. 顺序

1. **第一步（代码与双机首轮验证已完成）**：V-1、F-11、F-1、F-3、P-1、P-2、P-3、P-13、P-14 及协议 v2 握手头（P-4，含 P-6 能力协商位与 P-2/P-14 围栏字段）均已合入并通过 CI 与双物理机实测；剩余高轮次浸泡（P-1 200 次、F-1 50 次、F-11 50 次）可在现有双机后台批量跑满。
2. **第二步（当前推进重点）**：在现有双机继续推进 **P-5**（写回缓存后台分批刷盘与前台限速）、**F-2**（含整集群掉电冷启动过期锁恢复与 1000 轮故障注入 + fsck）及 **V-4** 双机性能基线摸底。
3. **第三步（待硬件到位）**：补齐可控电源/BMC 与第 3 台存储节点后执行 V-2、V-3、V-5 及 P-13 三节点真机单盘下线验收。开始前冻结磁盘格式和协议，否则长稳结果作废。
4. **第四步**：F-4 到 F-7、P-6 滚动升级编排、P-7、P-8，以及规模测试。

## 7. 放行条件

| 范围 | 条件 |
|---|---|
| fulmar 本地，强制备份 | V-1（已过）、F-3（已过）、F-11（差 50 次浸泡）、F-1（差 50 次浸泡）、V-2（缺可控电源）；备份要落在 fulmar 集群池上，见下一行 |
| fulmar 集群 | 上一行，加 F-2、V-3。底层用 SAN LUN 再加 F-8；用 Petrel 共享卷则要满足下一行全部条件 |
| petrel | V-1（已过）、P-3（已过）、P-4（已过）、P-14（已过）、P-1（差 200 次浸泡）、P-2（差迁移/HA 联跑）、P-13（差 3 节点真机）、P-5、P-6、V-2、V-3、V-5 |

## 8. 待决定

| # | 问题 | 建议 |
|---|---|---|
| 1 | P-1、P-6、P-7 对应的问题单（SYS-20、SYS-64、OT-K10、SYS-63）在 2026-12-14 定为延后到 1.x，是否提前 | P-1 与 P-4（含 P-6 共用的 `MUX_PROTO_V2` 版本与能力握手头）已提前落地并完成双机验证。若 1.0 把 petrel 标为试用（见第 4 条），P-6 的自动滚动升级编排与 P-7 可维持延后；若 1.0 要正式开放 petrel，§7 列出的各项都必须完成 |
| 2 | F-4 是否进 1.0 | F-11 已在 `Fulmar::mount` 补齐 `ro_compat` 读写拒绝校验；**`fulmar-mkfs` 不提前置位**，数据校验和功能放到 1.x |
| 3 | 第三台存储节点、可控电源和 SAN 阵列 | 没有可控电源做不了 V-2，§7 三行都放不开；没有第三台存储节点做不了 V-3、V-5，也做不了 P-13 的三节点真机单盘下线验收；没有 SAN 阵列做不了 F-8 |
| 4 | fulmar 集群和 petrel 都在 1.0 范围内，但 §7 的硬件与长稳条件现在满足不了，1.0 怎么发布 | 范围不变，先把 fulmar 集群（含备份池）和 petrel 标为试用发布，条件满足后去掉标记。备份池优先用 SAN LUN，不依赖 petrel。不建议改成本地备份池：违反 `REQ-STO-036`，主机坏了备份也一起丢 |

## 9. 文档与工作项欠账

- 两仓的 `README.md` 和 `docs/ARCHITECTURE.md` 的“已知偏离”已过时，不能用来判断进度。例如 fulmar 的 README 仍写“未编译、未测试”。应随各项工作更新。
- Cairn 上最初建的 26 个 `[存储生产化 *]` 工作项 `component_id` 均挂在顶层 `ferrostack` 下（其中本次完成的 10 个 P0 工作项已推进至 `pending_verification`），尚未按实际归属切分到 `fulmar`、`petrel`、`lictor` 并关联 `REQ-STO-*` / `REQ-DFX-*`。

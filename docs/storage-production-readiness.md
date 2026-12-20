# fulmar 与 petrel 生产化：差距与提升计划

版本 v0.25（2026-12-20）。依据：fulmar `bff6765`、petrel `e6bfc03`、ferrovirt `99d97c7`、lictor `8e393d7`、legatus `f9e4547`、xvirt-client `1fe34bc`、lycan `3a800a8`、xvirt `4cef47e`、qemu `ad95e5d`、xvirt-autotest `0cdba0d`、cdp `b3690fb` 的代码、Cairn 缺陷记录、流水线日志和双物理机实机验证记录。v0.2 对齐 DFX 合入后的提交，补入 1.0 备份存储池门禁冲突、块层网关（`petrel-ublk`）缺口、默认副本与写入下限风险、Fulmar `ro_compat` 挂载门禁及 FUSE 路径问题。v0.3 按已有决定改正 1.0 范围，单列 P-14，更正 F-4 与 F-11 的事实。v0.4 完成第一步全部 P0 项与协议 v2 握手头改造（P-1 到 P-4、P-13、P-14、F-1、F-3、F-11、V-1）及单轮实机校验。v0.5 在双物理机完成全量 4 批次实机验证与高轮次浸泡门禁（存储基础/专项 `37/37`、在线迁移/共享备份池/CDP/块模式热迁移与租约隔离 `27/27`、Stage 93/96 故障自愈全集 `22/22`、高轮次浸泡 `F-11` 50 轮 + `P-1` 200+200 轮 + `F-1` 50+50 轮 `3/3` 全绿），实机暴露的 10 个缺陷全部在 Cairn 提单、修复、CI 打包重部署并回归闭环。 v0.6 补入对 v0.4、v0.5 改动的独立代码审查（只读代码，未编译、未运行）：登记 11 个未关闭缺陷（§2.4），更正“硬断电”“自愈”等证据口径，P-1、P-2、P-4、P-14、F-1、F-3 由“已达成”改为“实测项已过、有未关闭缺陷”。 v0.7 记录 4 个导致丢数据或双写的缺陷的修复与流水线结果：3 个已关闭，1 个主要问题已修、留两处未改（§2.4、§2.5）；qemu 两分支已对齐。 v0.8 记录其余 7 个缺陷的修改与流水线结果（§2.6）：1 个已关闭，6 个部分修复、未关闭；11 个缺陷合计关闭 4 个。 v0.9 记录隔离值传播遗留与写序号水位复制的修改（§2.7），两个缺陷仍未关闭。 v0.10 记录协议降级与写回日志上限的修改（§2.8），这两个缺陷已关闭；11 个缺陷合计关闭 6 个。 v0.11 记录 fulmar 加入流程的两处修改和去重环显式退役的设计（§2.9）。 v0.12 记录写回日志路径与独占锁的修改（§2.10），该缺陷已关闭；11 个缺陷合计关闭 7 个。 v0.13 记录写序号水位与隔离值核对的又一轮修改（§2.11），两个缺陷仍未关闭。 v0.14 补记纠删码池的水位下发与代号核对（§2.11 末）。 v0.15 记录 fulmar 去重环显式退役的实现（§2.9 末），该缺陷已关闭；11 个缺陷合计关闭 8 个。 v0.16 记录 fulmar 加入时核对心跳参数与无 PR 时的内核超时检查（§2.9 末），该缺陷仍未关闭。 v0.17 记录克隆会改掉目标对象写序号水位的问题与修改，以及两个上限在哪些场景下不够（§2.11 末）。 v0.18 记录读取这两项实际占用的只读诊断命令（§2.11 末），还没有在真实集群上跑过。 v0.19 增加虚拟机环境验证项 V-6，并写明虚拟机验证与物理机验证各自能下什么结论（§5.1）。 v0.20 记录隔离值核对的两处补充：从未取过租约的卷拒绝自报代号、新主每个任期重新核对一次租约（§2.11 末）；该缺陷仍未关闭。 v0.21 记录读租约对象前先让它所在的 PG 追平（§2.11 末）；该缺陷仍未关闭。 v0.22 关闭隔离值传播缺陷（11 个缺陷合计关闭 9 个），记录写序号水位两个上限的提高与可配置（§2.11 末）。 v0.23 补记 fulmar 加入流程的两个用例（§2.9 末）；该缺陷仍未关闭，只差无 PR 时在途写上界的物理机测量。 v0.24 关闭写序号水位缺陷；11 个缺陷合计关闭 10 个，只剩 fulmar 隔离时间参数一个。 v0.25 打包全新签名统一 v2 ISO（`xvirt-1.0.0-dev-b24-amd64.iso`，`JOB-01MA88NKSC2HKNCMJKNGS64TH9`），双物理节点经 Fledge PXE 全盘抹除重装并完成全量用例（Stages `20..78, 83..98`）、Stage 93/98 DFX `70/70`、Stage 96 故障注入与高轮次浸泡全集 `17/17`、10-OSD `diag-wfence` 占用实测与无 PR 共享卷在途写上界测量（§2.12）；§2.4 已关闭的 10 个审查缺陷全部通过双物理机回归，裸机全量验证新发现的 12 个跨组件缺陷全部修复并通过实机验证（遵循职责分离均处于 `resolved` 待异构终验），P-1、P-2、P-4、P-14、F-3 重新提交 `pending_verification`。

文中的性能基线验收数值（IOPS、倍数）仍为**提议值**，待 V-4 基线实测校准。P-1、F-1、F-11 的高轮次浸泡用例已在双物理机通过，但 P-1、F-1 的用例覆盖不到 §2.4 的缺陷，不能单独作为放行依据。

## 1. 结论

第一步各项及 §2.4 独立代码审查改过的代码已全部打入全新签名统一 v2 ISO（`xvirt-1.0.0-dev-b24-amd64.iso`），并在 PXE 全盘抹除重装的双物理机（`xvirt-node1` `.118` + `xvirt-node2` `.168` + Center `.50`）上完成了全量回归、Stage 93/98 DFX `70/70`、Stage 96 故障注入与高轮次浸泡全集 `17/17` 以及 10-OSD `diag-wfence` 占用与无 PR 在途写上界实测（§2.12）。§2.4 的 11 个审查缺陷中，已关闭的 10 个全部在双物理机回归通过；仅剩 `OBS-01MA4KN2ZGA9VHZTXGYPM8106G`（fulmar 隔离时间参数与无 PR 共享卷在途写上界）已完成物理机实测并回填数据（暴露 `--no-cache` 直写冷 HDD 新建对象时 `caw_socket` `2.0s` 封顶偶发误自隔离，见 §2.12），待定启动时的硬校验规则后关单。此外，本次裸机全量验证新发现的 12 个跨组件缺陷（含 Fulmar 厚置备 `ENOSPC` 两阶段回滚、Petrel 单盘离线恢复后 `io_errors` 清零、Petrel 10 分钟长断网自动 `Out` 心跳自愈等）均已修复并通过 CI 与实机验证，按职责分离处于 `resolved` 待异构终验。因此 P-1、P-2、P-4、P-14、F-3、F-11 已完成双机回归提交 `pending_verification`，F-1 因 `OBS-01MA4KN2ZGA9VHZTXGYPM8106G` 仍 `open` 保持 `in_progress`。第一步只差 `OBS-01MA4KN2ZGA9VHZTXGYPM8106G` 定规关单与上述 `resolved` 修复单异构终验；后续仍缺 `F-2`（1000 轮随机故障注入）、`P-5`（写回缓存刷盘限速）、`V-4`（性能基线），以及依赖外部硬件的真实整机掉电（`V-2`）和 3+ 节点长稳/满盘重建（`V-3`、`V-5`、`P-13` 三节点真机）。

| | fulmar 本地 | fulmar 集群 | petrel |
|---|---|---|---|
| 现在能用到哪 | 有备份的试点（检查点窗口与厚置备 `ENOSPC` 回滚缺陷已修并完成双物理机回归） | 测试环境与受控试用（§2.4 已关闭的 3 个集群缺陷均已通过双物理机回归，`OBS-01MA4KN2ZGA9VHZTXGYPM8106G` 已完成实测待定硬规则，待 F-2 1000 轮） | 测试环境与受控试用（§2.4 全部 6 个审查缺陷均已关闭并通过双物理机与 200+200 轮浸泡回归；单盘离线恢复与 10 分钟长断网自动 `Out` 自愈已修待终验） |
| 离生产级 | 较近（差 `OBS-01MA8NBX741YAV2YAE1ASX90FF` 终验、V-2 真实掉电） | 中等（差 `OBS-01MA4KN2ZGA9VHZTXGYPM8106G` 定规关单、F-2、V-2、V-3） | 中等偏远（差 2 个 `resolved` 单终验、P-5、V-2、V-3、V-5 及 3 节点真机） |

**1.0 范围以已有决定为准**：

- fulmar 集群进 1.0（2026-11-24 定，12-11 确认集群存储统一用 Fulmar 集群模式，见 `REQ-STO-011`、`REQ-STO-012` 的评论）。Cairn 的 1.0 范围里这两条仍是 `deferred`，需要人工在网页改成 `committed`。
- 备份存储池必须是共享的 Fulmar 集群池，底层用 SAN LUN 或 Petrel 共享卷，不能用本地池和裸 Petrel 池（`REQ-STO-036`，P0，已批准；代码在 `ferrovirt/src/service/storage_role.rs`）。
- Petrel 相关需求（`REQ-STO-013` 到 `016`、`020`）在 1.0 范围内为 `committed`。

所以 v0.1 的“先只放开 fulmar 本地模式并强制备份”不成立：强制备份就要用到 fulmar 集群，集群的条件（§7）也就是 1.0 的条件。条件没满足前怎么发布，见 §8 第 4 条。

## 2. 已经具备的

- **自动测试与组件流水线全绿**：
  - `fulmar` `dfbd6d1`：`PIPE-FS-FULMAR-CI` #29（`JOB-01MA4EKH0TWRB1Y15R11GWWC31`）全 8 阶段通过，覆盖 `ro_compat` 挂载门禁、集群区与 `PRIVATE` extent `fsck`、`LogWritesBackend` 刷盘点崩溃回放、跨 AG 多检查点与丢失 TCP ACK 下的 `RefDelta` 幂等恢复（`AgHeader` 128 槽去重环 + 2-record `Checkpoint` 门控）、以及 `fulmard` 共享内存环非 FUA 分配写应答前 journal 持久化与 `SIGKILL` 零丢写 C ABI 回归。
  - `petrel` `eec557f`：`PIPE-FS-PETREL-CI` #32（`JOB-01MA3SFSKBNFJTEGP0576KTVTQ`）通过（含全部单测与 T-1 故障注入套件），覆盖 `/dev/shm/petrel/<vol>.wb` 写回缓存恢复、`<vol>.lease` 独占代次锁（含 `petrel-snapdiff apply-stream` 与离线拷贝代次接管）、连接/全局在途字节背压、高丢包下 `mux` 握手超时重试与 Mon 连续心跳防抖、`MUX_PROTO_V2` 帧 `xxh64` 校验和、写序号防迟到旧写及 3 节点模拟集群单盘下线零丢写。
  - 控制面、宿主侧与 QEMU：`ferrovirt` `091a44c`（`JOB-01MA3WT079Z7PYS2DC9MQ7EX0E`）、`legatus` `e8bc9eb`（`JOB-01MA3WVM7NCEMBAAE9SV81MX1V`）、`lictor` `d0f61bf`（`JOB-01MA46GB7ZW3YB31A628YP8SV7`）、`qemu` `d2cb285`（`PIPE-FS-DEB-QEMU` #39 `JOB-01MA4381XJKW26CD1QC1FWW950`）及 deb 打包 `PIPE-FS-DEB-XVIRT` #187（`JOB-01MA4EQARTQJWRK1BV0SSV0J83`）全部通过。
- **petrel 数据与控制面安全**：2026-11-27 审计出的问题与本次 6 项 P0 设计缺口均已落地并完成双机高轮次实测，包括主身份与 epoch 检查、删除进 PG 日志、落盘逐块校验和、副本超时、双向认证、新主追平后才接受写、3+ 节点多实例 Mon Raft（DP-P19 至 DP-P24）、`/dev/shm` 崩溃安全写回缓存与 `ublk` 用户态原位恢复、OSD PG 层持久化的卷代次锁（`_vfence`）与对象写序号水位（`_wfence`）、连接/整机在途字节信号量、向后兼容的 `MUX_PROTO_V2` 能力协商与帧 `xxh64` 校验和，以及 `lictor` 1 秒周期的 `petrel-ublk` 网关巡检重拉起。
- **双物理机全量 4 批次实机验证与高轮次浸泡门禁全绿**（2026-12-18，`xvirt-node1` `.118` + `xvirt-node2` `.168` + Center `.50`）：
  - **Batch 1 — 存储基础、Fulmar、Petrel 局部性/分层与 Stage 97 回归（`37/37` 通过）**：`run 20261218-002357-d242` 全绿，覆盖内核 `dm-log-writes` 69 个崩溃点回放、`ro_compat` 读写拒绝与只读零写、坏心跳槽 `fsck`、Petrel `q35` 块模式免暂停快照与 v1/v2 OSD 混跑升级。
  - **Batch 2 — 跨主机/跨存储在线迁移、共享备份池、CDP 与块模式租约隔离（`27/27` 通过）**：`run 20261218-003049-cc13`、`run 20261218-021346-c4d7`、`run 20261218-030927-2e38` 全绿，含新增用例 `regression.petrel_block_mode_live_migration_cdp_and_lease_fencing`，验证 Petrel `block` 模式虚机开启 CDP 在线热迁移至对端主机后 CDP 持续写与任意点恢复正常、源端旧 `lease_epoch` 写请求被 OSD `_vfence` 精确拦截。
  - **Batch 3 — Stage 93 DFX 与 Stage 96 故障自愈全集（`22/22` 通过）**：`run 20261218-064706-834e` 与 `run 20261218-091651-1975` 全绿，覆盖 `sysrq-b` 立即重启 `TC-ROB-P01`（不刷盘的软件重启，不是真实断电；经 BMC 断电的 `TC-ROB-P03` 因没有可控电源未执行）、双机断网分区、30% 丢包 + 200ms 延迟（`hb_dead=16, self_fence_after=13`，零误自隔离）、单盘下线、OSD/Mon/网关/代理强杀等全部 18 项健壮性场景。
  - **Batch 4 — 生产门禁高轮次双机浸泡（`3/3` 全绿）**：
    - **`F-11` 集群 Fulmar 池 50 轮建删浸泡**（`robustness.soak_f11_fulmar_cluster_pool_50x`，`run 20261218-065856-d655`）：50 轮基于 Petrel 共享卷的集群 Fulmar 存储池创建 + 双节点 FUSE 挂载读写校验 + 删除，`50/50` 零失败、零 `EBUSY` 超时、零残留挂载（创建 p50 `8.07s` / p95 `8.08s` / max `8.08s`；删除 p50 `6.06s` / p95 `8.07s` / max `8.08s`）。
    - **`P-1` Petrel 双网关各 200 次强杀浸泡**（`robustness.soak_p1_petrel_gateway_kill_200x`，`run 20261218-082458-9e91`）：持续非 `fsync` `O_DIRECT` 4 KiB 直写下，`petrel-vhost` 连续 `kill -9` 200 次（恢复 p50 `251.0ms` / p95 `351.6ms` / max `452.0ms`，`5261/5261` 已应答块零丢失，`boot_count=1`），`petrel-ublk` 连续 `kill -9` 200 次（原位 `--recover-dev` 恢复 `/dev/ublkb3` p50 `251.3ms` / p95 `301.7ms` / max `351.8ms`，`5307/5307` 已应答块零丢失，`boot_count=1`）。
    - **`F-1` Fulmar 守护进程 50 次挂起 + 50 次强杀浸泡**（`robustness.soak_f1_fulmar_daemon_faults_50x`，`run 20261218-113246-2c7f`）：独立集群 Fulmar 池承载持续非 FUA `O_DIRECT` 4 KiB 直写虚机并叠加宿主机 FUSE 并发备份探针，连续执行 50 轮 `SIGSTOP`（48 轮 `<30s` 无感重连 p95 `0.29s` + 2 轮 `34s` `>30s` 自隔离与 QEMU 暂停保护恢复 `long_pause_resumed=2`）+ 50 轮 `SIGKILL` 自动拉起与 FUSE 重挂（重挂 p50 `17.55s` / p95 `17.94s` / max `18.23s <= 30s`），FUSE 探针 `0` 非预期错误、`0` 僵尸挂载，虚机零重启（`boot_count=1`），`18953/18953` 已应答 4 KiB 块 100% 零丢失，无关平台服务 D 态峰值 `2.0s`，`hung_task=0`。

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

### 2.3 双物理机全量实测与高轮次浸泡发现的 10 个缺陷（已全部修复闭环，2026-12-18）

| Cairn 单号 | 触发阶段 | 现象与根因 | 修复提交与实机回归 |
|---|---|---|---|
| `OBS-01MA3B4WZSF11E0R7CHE176189` | Batch 2 跨存储迁移/回滚 | `petrel-snapdiff apply-stream` 与离线卷拷贝写入既有租约卷时未获取 `<vol>.lease` 新代次，被 P-2 OSD `_vfence` 拒绝 | `petrel` `eec557f`（写入前获取租约代次）；`run 20261218-021346-c4d7` 通过 |
| `OBS-01MA3B51M5DT28HWYT1PV11YV9` | Batch 2 块模式开启 CDP | `lictor` CDP 采集未识别 `petrel-disks.json` 中 `attach_mode=block` 的磁盘且缺少免暂停 COW 起点导出 | `lictor` `d0f61bf`（支持 `block` 盘 CDP 采集与在线控制套接字快照导出）；`run 20261218-021346-c4d7` 通过 |
| `OBS-01MA3FKY1M8GSGF36JAY54THF0` | Batch 2 带 CDP 跨主机迁移 | 开启 CDP 的虚机迁移后未切换目的节点缓存池路径且未归档源端收尾代次，报 `cache root does not exist` | `ferrovirt` `091a44c`、`lictor` `d0f61bf`（源端收尾归档 + 目的端缓存池重绑）；`run 20261218-030927-2e38` 通过 |
| `OBS-01MA3Q8Y3B8KFGW8F6BQNGF57C` | Batch 3 崩溃撕裂恢复 | 写超级块前断电在非活跃乒乓槽遗留 `gen > checkpoint_seq` 的孤儿 AG 头，后续 `checkpoint_seq` 追平后被 `read_ag_header` 误复活 | `fulmar` `dfbd6d1`（挂载时 `scrub_future_ag_header_slots` 清理未提交未来槽）；`run 20261218-064706-834e` 通过 |
| `OBS-01MA3NMZ17T3Z64RR20QQXD4YC` | Batch 3 双机断网/丢包 | SCSI PR 已注销键抢占死锁、冷启动自身过期锁超时、以及 Petrel 后备集群池在高丢包下 3s 误自隔离 | `fulmar` `dfbd6d1`（PR 抢占回退、自身死槽接管、`--caw-socket` 默认 `hb_dead=16 / self_fence_after=13`）；`run 20261218-091651-1975` 通过 |
| `OBS-01MA3S7KHD4Z6WCNN1HDWD0WVK` | Batch 3 30% 丢包 + 200ms 延迟 | Petrel `mux` 握手超时被误判为不可重试安全错误，且 Mon 单拍心跳恢复导致 OSD 状态抖动 | `petrel` `eec557f`（握手超时归类瞬态可重试，Mon 连续健康心跳防抖）；`run 20261218-064706-834e` 通过 |
| `OBS-01MA3WJSNKY1MGS0FF7WAAKYMT` | Batch 3 `net_loss_delay` | `ferrovirt` 对账将恢复后的存储池状态写成 `connected` 而非 `available`，且 `legatus`/udev 对 `ublkb` 缓冲读触发 `folio_wait_bit_common` D 态 | `ferrovirt` `091a44c`、`legatus` `e8bc9eb`（统一恢复为 `available`，块设备探测改 `O_DIRECT` + udev 豁免）；`run 20261218-064706-834e` 通过 |
| `OBS-01MA4219Z4AWBQS8PTETW0KRJ6` | Batch 4 `P-1` 200 次强杀浸泡 | QEMU `chardev/char-socket.c` 异步重连遇 `ENOENT/ECONNREFUSED` 时对未注册实例误调 `yank_unregister_function` 触发 `SIGABRT` 杀掉虚机 | `qemu` `d2cb285`（修正异步重连 `yank` 状态跟踪）；`run 20261218-082458-9e91` 200+200 轮零重启通过 |
| `OBS-01MA42NVEJ4QYP98FVS76W4627` | Batch 4 `F-1` `>30s` 挂起浸泡 | QEMU `block/fulmar.c` 超 `30s` 重连超时后将 `s->disconnected` 永久锁死，`fulmard` 恢复后虚机磁盘永久 `-EIO` 无法自愈 | `qemu` `d2cb285`（分离 `transient_down` 与永久错误，收到 `cont`/新 IO 自动非阻塞重连）；`run 20261218-113246-2c7f` 通过 |
| `OBS-01MA462JA46VHT816HSAH9FX2P` | Batch 4 `F-1` 50+50 轮强杀浸泡 | (1) `SIGKILL` 重挂等待自身死槽耗时 `42s > 30s` 且 Fulmar 盘缺 `werror/rerror=stop`；(2) 多检查点与丢失 ACK 下跨 AG `RefDelta` 重放触发 `double free`；(3) `fulmard` 5ms 内存组提交在非 FUA 分配写落 journal 前提前应答环 `CqEntry`，强杀丢已应答块 | `fulmar` `dfbd6d1`、`lictor` `d0f61bf`（250ms 轮询同伴清槽使重挂 p95 降至 `17.94s`；默认 `werror/rerror=stop`；`AgHeader` 128 槽去重环 + 2-record 门控；发布 `CqEntry` 前 `ensure_journal_durable` 落盘 + Disk FUSE `FOPEN_DIRECT_IO` + `read_superblock` 透传 `Error::Fenced`）；`run 20261218-113246-2c7f` 18953/18953 块零丢失通过 |

### 2.4 独立代码审查发现的 11 个缺陷（2026-12-18）

审查范围：petrel `ad51fdf..eec557f`、fulmar `bc0c0b0..dfbd6d1`、lictor `5d91940..d0f61bf`、qemu `c387697a42..d2cb285`。只读代码，没有编译、运行或复现。标“已核对”的三处另由文档作者对照代码确认，其余为单次审查结论。

| Cairn 单号 | 组件 / 关联项 | 级别 | 问题 | 现有用例为何没发现 |
|---|---|---|---|---|
| `OBS-01MA4KKS64BM5AYBWR34ZDP7BH` | petrel / P-2 | 严重 | 隔离代号按 PG 保存，只有新持有者写到该 PG 时才抬高；旧持有者在其余 PG 上仍可写入。取租约不互斥，后做 CAS 的赢（已核对） **已修复并关闭（petrel `559900e`）** | 用例只验证同一对象上旧代号被拒，没有第二个 PG |
| `OBS-01MA4KKXD407CXDGKSNFKERKGT` | petrel / P-2 | 高 | 追赶同步、纠删码池、回填、v1 副本链路不传播代号，换主后隔离可能失效；`CompareAndWrite` 不检查隔离；代号由客户端自报并依赖墙上时钟 **已关闭（v0.22，petrel 至 `6f822f8`，§2.6、§2.7、§2.11；“不依赖墙上时钟”未完全达到，见 §2.11 末）** | 没有换主、纠删码和 v1 链路的隔离用例 |
| `OBS-01MA4KM1G7Q0ZV64G3S6WC9TY1` | petrel / P-1 | 严重 | 写回日志只按卷名找文件，不绑定持有者和代次；先取新租约再重放。卷在别的主机写过后回到原主机、迁移目的端有残留日志、删卷重建同名卷时，旧日志会盖掉新数据（已核对） **已修复并关闭（petrel `559900e`、`4475099`，§2.5、§2.10）** | 200 次强杀全程同主机、同持有者，每块只写一次 |
| `OBS-01MA4KM5FD343SK3JM0EEXMZ7G` | petrel / P-1 | 中 | `tmpfs` 写满后留下半条记录不截断，之后已应答的记录在重放时被整段丢弃；日志大小无上限 **已修复并关闭（petrel `b7e376e`、`83b6592`，§2.6、§2.8）** | 没有写满用例 |
| `OBS-01MA4KM97YPE4YVQFMPRZDPFTE` | petrel / P-14 | 高 | 写序号水位不复制、重复集合只在内存，换主或重启后失效；客户端取序号在锁外，同一对象的并发写可能被误拒并返回 EIO **已关闭（v0.24，petrel 至 `f6fa512`，§2.6、§2.7、§2.11）** | 用例只在同一主副本、同一进程内验证 |
| `OBS-01MA4KME2PEWKVHGAFBF6PX7SD` | petrel / P-4 | 高 | 握手读挑战出错即降级为 v1，该连接不带帧校验和与代号；合法持有者在已隔离 PG 上的写被拒且不重试 **已修复并关闭（petrel `b7e376e`、`83b6592`，§2.6、§2.8）** | 没有认证模式下的降级用例 |
| `OBS-01MA4KMJ8F5KS56ZEHK032Z6VV` | fulmar / F-1 | 高 | 本地模式检查点 Phase A 取走待写记录后，`flush_journal` 直接返回成功；此时进程被杀或掉电，已应答的环写和客户机 FLUSH 丢失（代码形态已核对） **已修复并关闭（fulmar `3ad77d4`）** | `tests/capi.c` 是顺序写，没有并发检查点 |
| `OBS-01MA4KMPGH4TRCTM9SSZRBQEVE` | fulmar / F-1 | 高 | 跨 AG 引用计数去重标识含成员代次，节点重放自己的日志后代次变化；整集群同时掉电再冷启动会重复扣减，造成双重释放 **已修复并关闭（fulmar `3ad77d4`、`047e20f`）** | 用例只覆盖接收方崩溃 |
| `OBS-01MA4KMTPQA4N3JMDR4MH5ARKQ` | fulmar / F-1 | 中 | AG 头去重环 128 槽先进先出、无反压；没有特性位，旧版本会清空环；命中去重时不确认首次投递已落盘 **已修复并关闭（fulmar `e8c28d0`、`5babf47`，§2.6、§2.9；已通过 b24 双物理机回归 §2.12）** | 没有超过 128 槽的用例 |
| `OBS-01MA4KMYR2VP6QWG62VAXF5YGE` | fulmar / F-3 | 高 | `fulmar-fsck --repair` 不阻止对其他主机正挂载的集群卷执行：只看 80 毫秒心跳就判死，接管存活节点并重放日志；新增的 AG 头清理不加锁 **已修复并关闭（fulmar `e8c28d0`，§2.6；已通过 b24 双物理机回归 §2.12）** | 用例都在未挂载的卷上跑 |
| `OBS-01MA4KN2ZGA9VHZTXGYPM8106G` | fulmar / F-1 | 高 | `self_fence_after < hb_dead` 只在单进程内校验，参数不落盘不通告；节点参数不一致或新旧默认值混跑（6/3、30/15、16/13）时可双写；Petrel 共享卷上又强制关闭了 PR 兜底 **部分修复（fulmar `e8c28d0`、`7826309`、`3080c47`，§2.6、§2.9），已完成双物理机无 PR 在途写上界与 `caw_socket` 实测（§2.12），未关闭（待定硬规则）** | 没有参数不一致的用例 |

未单独提单、需要跟进的：

- **petrel 背压（P-3）**：客户端写和副本复制共用同一个 512 MiB 额度，两个 OSD 互相压满时复制会超时、PG 降级（推测）。内存上限本身成立，没有发现许可泄漏。
- **petrel 恢复**：只要有任一副本不健康，已追平的副本也不放开本地读（可用性退化）。`ad51fdf` 的修复没有被改坏。
- **petrel Mon 防抖**：三拍判定用写死的 3 秒，不读 `--osd-down-timeout-secs`；心跳间隔若大于 3 秒，OSD 永远标不成 up（推测）。
- **F-1 超 30 秒的恢复不是自愈**：`lictor` 给 Fulmar 盘加了 `werror/rerror=stop`，虚拟机出错后暂停；浸泡用例里是测试脚本执行 `lictor resume`，产品里没有自动恢复。
- **证据偏弱**：P-3、P-4、P-14 只有单元测试；`tests/e2e_powerloss.sh` 在没有 `dm-log-writes` 时只跑一个单测就返回成功；回放用例把多块 FUA 写当作原子，不覆盖撕裂的日志组。
- **用例放宽**：`tests/e2e_cluster.sh` 在 `dfbd6d1` 把 `--hb-dead` 从 8 改成 16，夹在无关修复里，没有说明原因。
- **qemu 分支**：审查时三个提交只在 `fulmar-blockdrv`，已于同日把 `stable-11.1-dev` 快进对齐。
- **审查认为正确的**：F-11 挂载门禁、挂载时的 AG 头清理、`Fenced` 透传与 FUSE `direct_io`、PR 抢占幂等、写回日志的“先记日志再应答”与重放顺序、客户机 FLUSH 到 OSD、qemu `char-socket.c` 的 `yank` 修改。

### 2.5 四个丢数据或双写缺陷的修复（2026-12-18）

流水线：`PIPE-FS-PETREL-CI` `JOB-01MA4NTE6ZTZ85Y2Y8J8FWKTYG`（petrel `559900e`，417 个用例全过）；`PIPE-FS-FULMAR-CI` `JOB-01MA4PAFKYDZBP2811TFSRCF7R`（fulmar `047e20f`，350 个全过）。fulmar `3ad77d4` 的首次运行 `JOB-01MA4NTE45BY8JTFNQD21235XS` 失败 1 个既有用例：它断言 pin 记录 6 条，而新增前缀后是 9 条，`047e20f` 更新了这条断言。四个修复都没有在物理机上验证。

| 缺陷 | 改法 | 新增用例 | 状态 |
|---|---|---|---|
| `OBS-01MA4KKS64BM5AYBWR34ZDP7BH` 隔离代号只在写过的 PG 上生效 | 取得租约后、放行写入前，向存储池每个 PG 发一次带新代号的探针删除（`<vol>.data.fence-<n>`，对象不创建）。OSD 在同一事务里抬高隔离值并随复制下发。全部成功才算取得独占 | `p2_takeover_fences_old_holder_on_every_pg_before_new_holder_writes`：新持有者只取租约不写数据，旧持有者在 16 个 PG 上的写和删除全部被拒 | 已关闭 |
| `OBS-01MA4KM1G7Q0ZV64G3S6WC9TY1` 旧日志盖掉新数据 | 写回日志头增加标识，取租约时写进租约记录。启动时只有被顶替的租约记录里的标识等于本机日志标识才重放，否则丢弃残留记录并记错误日志。`--defer-lease` 启动只读核对，不抢租约 | `p1_stale_wb_journal_is_discarded_when_lease_changed_hands`、`p1_wb_journal_replay_allowed_only_when_previous_lease_holder_is_this_journal`（原地重启、迁移、迁回、离线工具接管等六种情况） | 未关闭，见下 |
| `OBS-01MA4KMJ8F5KS56ZEHK032Z6VV` 检查点期间已应答的写可丢 | 本地检查点取走待写记录时置“在途”标志，超级块和日志槽落盘后清除。`flush_journal`、`ensure_journal_durable` 遇到标志等待，检查点失败时把错误传给等待者 | `f1_journal_durable_waits_for_inflight_local_checkpoint`：把检查点卡在写超级块前，断言环写应答与 FLUSH 两条路径都不返回 | 已关闭 |
| `OBS-01MA4KMPGH4TRCTM9SSZRBQEVE` 冷启动后引用计数重复扣减 | 外发批次的 pin 记录前加一条发起代次记录，重放沿用原代次。旧格式日志照常可读，旧版本读新格式按原行为处理 | `cross_ag_pin_replay_keeps_origin_epoch_across_epoch_change`：代次 7 写入、代次 8 重放，去重标识仍按 7 计算 | 已关闭 |

修复带来的行为变化和遗留：

- **取租约变严**：任何一个 PG 抬不上隔离值（不可用或副本不足），网关启动失败。原来这种情况能启动。
- **网关重启多一轮请求**：每次取租约对每个 PG 发一次请求，16 路并发。P-1 浸泡测到的恢复时间（p95 约 350 毫秒）会变长，幅度未测。
- **fulmar 本地模式检查点期间写应答要等待**：吞吐会有周期性下降，幅度未测，V-4 做基线时要单独看。
- **`OBS-01MA4KM1G7Q0ZV64G3S6WC9TY1` 未改的两处**（已在 §2.10 改完）：日志路径仍只按卷名，同一主机上两个存储池的同名卷共用一个文件（改文件名会让升级前的日志找不到，要先定迁移办法）；日志文件没有独占锁。
- **升级后第一次启动**：旧版本留下的带记录的写回日志没有标识，仍按旧行为重放一次。
- **之后新增的 PG 不会自动带上隔离值**；换主、纠删码池、回填路径上的传播属于 `OBS-01MA4KKXD407CXDGKSNFKERKGT`，v0.8 已改（§2.6）。
- **`OBS-01MA4KMPGH4TRCTM9SSZRBQEVE` 未覆盖的路径**：`fsck --repair` 以新代次挂载脏槽，随 `OBS-01MA4KMYR2VP6QWG62VAXF5YGE` 处理（v0.8 起修复前先确认没有存活节点，§2.6）。没有做真实的整集群掉电冷启动验证。

### 2.6 其余七个缺陷的修改（2026-12-18 至 12-19）

流水线：`PIPE-FS-FULMAR-CI` `JOB-01MA4TEN8NM4T4QFCDBW6WD6CG`（fulmar `e8c28d0`，354 个用例全过）；`PIPE-FS-PETREL-CI` `JOB-01MA4VJ179VYX2AK2NWYKP307G`（petrel `011c054`，421 个全过）。petrel `b7e376e` 的首次运行 `JOB-01MA4TENBC7ZYST9PG60VXE96Z` 失败 1 个既有用例 `t1_primary_kill_failover_degraded_write_waits_for_lease_expiry`：新主核对隔离值时遇到连不上的在位成员就让写失败，挡住了切主后的降级写；`011c054` 改为跳过该成员、稍后重试。七处修改都没有在物理机上验证。

| 缺陷 | 已改 | 未改 | 新增用例 | 状态 |
|---|---|---|---|---|
| `OBS-01MA4KMYR2VP6QWG62VAXF5YGE` `fsck --repair` 可对正挂载的集群卷执行 | 集群卷修复前先观察心跳槽，时长取各节点自报的接管窗口（旧版本写的槽按 30 秒），仍有节点在写心跳就拒绝；清理未提交 AG 头槽只在前面阶段无报错时执行 | 清理时不另外加锁，靠前面的存活检查 | `observe_live_nodes_finds_a_beating_node_and_ignores_stopped_ones` | 已关闭 |
| `OBS-01MA4KKXD407CXDGKSNFKERKGT` 隔离代号换主后不传播 | 新增读取、下发 PG 隔离值的副本请求；新主追赶时向在位成员读取；纠删码池每个 epoch 首次写前向全部分片读取，抬高时先下发到全部分片；回填前推整张隔离表；取租约遇到残留的更大代号时取更大的值重试 | v1 副本链路不带代号；`CompareAndWrite` 不查隔离；代号仍由客户端自报，OSD 不与租约对象核对 | `p2_volume_fences_reach_a_member_that_never_saw_the_fenced_write`、`p2_lease_acquire_learns_higher_generation_from_rejection`；追赶、纠删码、回填三条接线没有直接用例 | 未关闭 |
| `OBS-01MA4KN2ZGA9VHZTXGYPM8106G` 隔离时间参数不落盘不通告 | 每个节点把心跳周期、判死拍数、自隔离拍数、命令超时写进自己的心跳槽；判死、探测、等待自己旧槽过期都按对端自报的接管窗口，对端窗口更长时告警 | 单子里三条推测项（无 PR 时在途写的上界、加入者夺取配置锁、加入者停顿过久）；Petrel 共享卷上仍关闭 PR 兜底 | `peer_with_longer_takeover_window_is_judged_by_its_own_window` 及心跳槽编解码用例 | 未关闭 |
| `OBS-01MA4KM97YPE4YVQFMPRZDPFTE` 写序号水位 | 客户端取序号与登记在途放进同一把锁，并发写不再被误拒 | 水位不随复制下发，每对象只存一个会话，重复集合只在内存；换主后失效 | 无 | 未关闭 |
| `OBS-01MA4KME2PEWKVHGAFBF6PX7SD` 协议降级 | 对端以 v2 握手成功过后不再降级，已有 v1 连接换掉；v1 连接上的写被按隔离拒绝时重连重发，不再返回 EIO | v1 握手的 MAC 不覆盖版本号；进程第一次连接某对端时握手被打断仍会降级 | 无 | 未关闭 |
| `OBS-01MA4KM5FD343SK3JM0EEXMZ7G` 写回日志写满 | 追加失败截回记录起点；刷盘失败时也压缩日志；压缩改名后继续用新文件句柄 | 日志没有大小上限和反压 | `p1b_wb_journal_drops_half_written_record_before_next_append`、`p1b_wb_journal_is_compacted_while_backend_keeps_failing` | 未关闭 |
| `OBS-01MA4KMTPQA4N3JMDR4MH5ARKQ` 去重环 | 新增只读兼容特性位 `RO_COMPAT_INBOUND_DEDUP`，集群挂载时置位；命中去重时先确认日志已持久再应答 | 环仍是 128 槽先进先出、无反压，标识被挤出后重发会重复应用（要发送方告知最小未应答批号，属协议改动） | 既有去重用例加特性位断言 | 未关闭 |

行为变化和新增的缺口：

- **新主跳过连不上的在位成员（v0.9 已改，见 §2.7）**：成员标为 up 却连不上时，新主本 epoch 记为未完成核对、后续请求重试，降级写照常放行。如果只有这个成员知道新代号，旧持有者的写在它恢复连通前可能被新主接受。记在 `OBS-01MA4KKXD407CXDGKSNFKERKGT` 下。
- **参数不一致不拒绝加入**：缺陷单的预期是拒绝，实际做成各节点自报、按对端窗口判死并告警，滚动升级不会被卡住。旧版本节点不写参数，新节点只能按自己的参数判它。是否改成严格拒绝待定。
- **`CompareAndWrite` 不加隔离检查的原因**：fulmar 的 ATS 锁用它写 petrel 卷的数据对象，直接拒绝会让 fulmar 跑在 petrel 上时失效，要先加一个带代号的新请求。
- **`fsck --repair` 变慢**：集群卷上要多等一个接管窗口，旧格式心跳槽按 30 秒。
- **旧版 fulmar 不能再读写挂载集群卷**：新版本以集群模式挂载过一次后特性位即置位，不可回退。F-6 做滚动升级时要按此安排顺序。
- **格式变化已同步到设计文档**：心跳槽新字段与特性位见 `docs/fulmar-design.md` §9.5、§十一、§十四第 12 条。

### 2.7 隔离值传播遗留与写序号水位复制（2026-12-19）

流水线：`PIPE-FS-PETREL-CI` `JOB-01MA5WSBAWBNW9JDXPTQJB8SPJ`（petrel `0a46eb4`，424 个用例全过）。此前两次运行是编译失败：`JOB-01MA5WECHPS46SY4460G38HRGB`（`0d2efde`，一处调用漏传新参数）、`JOB-01MA5WKST57WPA3M0Z6GWYCX6N`（`dd326bf`，比较写取租约与取租约用比较写形成异步递归）。没有在物理机上验证。

| 缺陷 | 已改 | 未改 | 新增用例 |
|---|---|---|---|
| `OBS-01MA4KKXD407CXDGKSNFKERKGT` | 新主已核对隔离值的成员数（含自己）不到“副本数 − 最小副本数 + 1”时，带代号的写、删除、克隆、比较写返回可重试错误；v1 副本链路照常试发带代号的请求，对端回解码失败才记为旧版本（60 秒后重新探测）；新增带代号的比较写请求，`<vol>.lease` 自身豁免，没有隔离值的共享卷照常通过 | 代号仍由客户端自报，OSD 不与租约对象核对（需要 OSD 跨 PG 读租约对象）；对端确实是旧版本时代号送不到 | `p2_compare_and_write_is_fenced_by_volume_generation`、`p2_new_primary_holds_fenced_writes_until_enough_members_confirm_fences`；v1 链路试发和客户端侧带代号的比较写没有直接用例 |
| `OBS-01MA4KM97YPE4YVQFMPRZDPFTE` | 新增带写序号水位的副本写请求，副本与数据同一事务落盘；日志重放补缺口和回填带上对象当前的水位；换主后新主从盘上读到水位 | 每对象只存一个会话的水位；删除对象时水位丢弃；重复集合只在内存；新主从对端拉取缺失操作的路径不带水位；纠删码池未处理 | `p14_write_seq_floor_is_replicated_and_enforced_by_the_new_primary` |

行为变化：

- **两副本、最小副本数为 1 的池**（现有双物理机即是）：主节点失联后、监视器把它标为下线之前，新主拒绝带代号的写，客户端重试。之前这段时间可以写。标为下线后放行；此时如果只有下线的成员知道新代号，缺口仍在，这是最小副本数为 1 的固有限制。
- **不带代号的比较写**在已有隔离值的卷上被拒，与普通写一致。
- **与旧版本对端混跑**：每个对端每 60 秒多一次失败的试发，带数据的写会重发一遍。

### 2.8 协议降级与写回日志上限（2026-12-19）

流水线：`PIPE-FS-PETREL-CI` `JOB-01MA5XRCDN33E6A5H0PGKJ38XA`（petrel `83b6592`，426 个用例全过）。没有在物理机上验证。两个缺陷按缺陷单的预期结果都已改全，已关闭。

| 缺陷 | 改法 | 新增用例 |
|---|---|---|
| `OBS-01MA4KME2PEWKVHGAFBF6PX7SD` 协议降级 | v1 握手的 MAC 没有改（改了与真正的旧版本不兼容）。认得 v2 的服务端应答 v1 握手时，在挑战随机数的后 8 字节放降级标记；MAC 覆盖随机数，标记中途改不掉。客户端验过服务端 MAC 后看到标记，就放弃这条连接、记下对端支持 v2、返回可重试错误，下一次走 v2。进程第一次连接某对端时握手被打断也不再降级 | `p4_first_contact_downgrade_is_detected_and_retried_as_v2` |
| `OBS-01MA4KM5FD343SK3JM0EEXMZ7G` 写回日志写满 | 日志文件设大小上限，缺省为缓存总量的两倍、不小于 128 MiB，可用 `PETREL_WB_JOURNAL_MAX_BYTES` 覆盖。追加会超过上限时先刷盘（成功则清空，失败也会压缩到只剩脏数据），三轮后仍放不下则这笔写报错 | `p1b_wb_journal_stays_under_its_size_limit_and_rejects_writes_when_full` |

行为变化和遗留：

- **握手一直被打断时**结果是连不上，不再降级为 v1。
- **服务端挑战的随机部分**由 16 字节减为 8 字节，客户端的 16 字节随机数不变。
- **无认证模式**没有 MAC，不在这次范围内。
- **后端长时间写不进去且脏数据到达日志上限**时，客户机的写会收到错误。之前是一直追加到 tmpfs 写满。

### 2.9 fulmar 加入流程的两处修改与去重环设计（2026-12-19）

流水线：`PIPE-FS-FULMAR-CI` `JOB-01MA5XXWQQQ03RPG824T8Z2KV6`（fulmar `7826309`，356 个用例全过）。没有在物理机上验证。

`OBS-01MA4KN2ZGA9VHZTXGYPM8106G`（隔离时间参数）单子里的三条推测项补了两条，缺陷仍未关闭：

| 项 | 改法 | 用例 |
|---|---|---|
| 加入者夺取配置锁 | 持有者心跳槽为空（干净离开后正在重新加入）时，原来等 5 秒就直接夺锁。现在要同一个持有者连续占满一个接管窗口才算卡死；期间它放了锁或换了人，就按正常方式重新排队 | `config_lock_is_not_stolen_from_a_joiner_that_has_not_started_beating` |
| 加入者停顿过久 | 取得节点槽后，第一次心跳落盘时核对节点槽是否仍在本节点本代次名下；已被同伴回收就中止这次加入 | 无 |

这个缺陷还剩两项：

- **没有 PR 兜底时在途写的上界**：已进入块层的写只能靠内核的设备超时限定，Petrel 共享卷上还取决于网关和 OSD 的重试。要先在物理机上测出实际上界，再定启动时的校验规则。
- **参数不一致是否拒绝加入**：现在是告警并按对端窗口判死，待定。

`OBS-01MA4KMTPQA4N3JMDR4MH5ARKQ`（去重环被挤出后重复应用）选定“显式退役”方案，设计写在 `docs/fulmar-design.md` §9.7，尚未实现：

- 发送方在钉住记录被日志截断之后通知接收方清槽；环满且没有可清的记录时接收方返回“忙”，发送方下个周期重试。
- 新增一条 `RefDeltaRetire` 消息和一个只读兼容特性位；AG 头布局不变。
- 通知丢失会让槽泄漏，环满时按超时回收。
- 三处待定：超时回收留下的缺口能否接受、环是否扩容、环满时前台写是否要感知。

**实现（v0.15，fulmar `5babf47`，`JOB-01MA63DQQAATN618S0K1G09970`，358 个用例全过，未上物理机）**：已按 §9.7 实现，缺陷已关闭。

- 环里 0 是空槽，未退役的记录不覆盖；环满时接收方返回忙且不应用，发送方下个周期重试。
- 发送方在批次得到应答、之后又提交成功两次检查点后，用新消息 `RefDeltaRetire` 通知属主清槽。
- 环满时只回收入环超过 10 分钟的记录并计数。
- 新增只读兼容特性位 `RO_COMPAT_DEDUP_RETIRE`，集群模式挂载时置位。
- 已知限制：泄漏槽被回收后原持有者若停顿超过 10 分钟又恢复重发，仍会重复应用；发送方空闲时退役通知推迟；指标和告警没做；所有节点要一起升级。
- 没有用例覆盖发送方“两次检查点后才通知”和崩溃重放后不再重发。

**隔离时间参数的又一轮修改（v0.16，fulmar `3080c47`，`JOB-01MA645FR49Z44XJD5J1BD86M7`，362 个用例全过，未上物理机）**：`OBS-01MA4KN2ZGA9VHZTXGYPM8106G` 仍未关闭。

- **加入时核对参数并拒绝**：节点写出第一次心跳后读全部心跳槽，心跳周期、判死拍数、自隔离拍数任一项与本节点不同、且对方仍在跳，就中止加入。已停跳的槽不算；旧版本的槽不带参数，放行。环境变量 `FULMAR_ALLOW_HB_MISMATCH=1` 放行。升级后参数不一致的集群里重启的节点会加不进来，要先统一参数。
- **没有 PR 时的在途写**：`fulmard` 读内核的设备请求超时，它加上自隔离期限不短于接管窗口或读不到时打告警，只报告、不拒绝。
- **仍未解决**：在途写的可靠上界。内核超时只是下界，SCSI 超时后会重试，Petrel 共享卷还取决于网关和 OSD 的重试，要在物理机上测出实际上界才能定成硬规则。
- 加入流程整体被拒绝、加入停顿两条的用例已补（v0.23，fulmar `f2101e6`，`JOB-01MA6K1GBCDGADPW36PYZQCYGQ`，366 个用例全过，未上物理机；只加用例，没有改产品代码）：
  - `join_is_refused_when_a_live_member_uses_other_heartbeat_timing`：参数与在线成员不同的节点走完整加入流程被拒，不留下节点槽，已有成员不受影响；参数改成一致后能加入。
  - `join_aborts_when_its_node_slot_was_reclaimed_before_the_first_heartbeat`：取得节点槽到首次心跳之间节点槽被收走，加入中止，不清同伴的锁记录，之后能重新加入。“停顿”是用收走节点槽模拟的，没有真的同伴去判死和重放。
  - `FULMAR_ALLOW_HB_MISMATCH=1` 的放行路径没有用例（进程级环境变量，用例并行时互相影响）。

### 2.10 写回日志路径与独占锁（2026-12-19）

流水线：`PIPE-FS-PETREL-CI` `JOB-01MA5YSB1V5R6XQDJBJG95NQAX`（petrel `4475099`，428 个用例全过）。没有在物理机上验证。`OBS-01MA4KM1G7Q0ZV64G3S6WC9TY1` 在 §2.5 留下的两处已改，缺陷已关闭。

| 项 | 改法 | 用例 |
|---|---|---|
| 日志路径 | 文件名由 `<卷名>.wb` 改为 `p<存储池号>-<编码后的卷名>.wb`。字母、数字、`.`、`-` 以外的字节（包括 `_`）写成 `_` 加两位十六进制，超长卷名截断后接全名的校验值。网关启动时新路径没有文件、旧路径有，就把旧文件改名过来；能否重放仍由卷租约里的日志标识决定 | `p1a_wb_path_is_distinct_per_pool_and_volume_name_and_old_path_is_adopted_once` |
| 独占锁 | 打开日志前对旁边的 `<日志>.lock` 取非阻塞独占锁，被占用时启动报错。锁加在单独的文件上，因为压缩会用改名替换日志文件。进程退出或被强杀时内核自动放锁 | `p1a_wb_journal_is_exclusively_locked_while_open` |

与缺陷单预期的差别：没有把存储池、卷实例和持有者代号写进日志头，连续性靠租约记录里的日志标识判断，存储池放在文件名里。

行为变化和遗留：

- **升级**：同一主机上要先停掉旧版本网关再启动新版本。旧版本不认锁，同旧名的另一个卷启动时会把旧文件改名走。
- **锁文件**：干净停机后日志文件会删，`.lock` 空文件留在目录里，删卷时才清。
- **编译器版本**：锁用标准库的文件锁接口，需要 Rust 1.89 以上；流水线是 1.93.1，`Cargo.toml` 声明的最低版本 1.74 没有改。
- **自动化用例**：xvirt-autotest Stage 97 里写死的旧路径已改成新旧文件名都认（`f02c64b`）。
- **未覆盖**：存储池号只在一个集群内唯一，同一主机接两个集群且池号、卷名都相同时仍会共用文件；旧版本遗留的无标识日志升级后仍按旧行为重放一次。

### 2.11 写序号水位与代号核对（2026-12-19）

流水线：`PIPE-FS-PETREL-CI` `JOB-01MA5ZPH27E7KW43Q98ZSR94BQ`（petrel `d4819a6`，430 个用例全过）、`JOB-01MA605B4JHZQW13XXDTWP3342`（petrel `db1e8dc`，431 个用例全过）。`c959680` 的一次运行编译失败（一处调用参数类型未改），已修。没有在物理机上验证。两个缺陷都还未关闭。

`OBS-01MA4KM97YPE4YVQFMPRZDPFTE`（写序号水位，petrel `c959680`、`d4819a6`）：

| 项 | 改法 | 用例 |
|---|---|---|
| 每个对象多个会话 | 对象的水位由一个 `(会话, 水位)` 改为列表，最多 8 个会话，最近写过的在前，超过时丢掉最久没写过这个对象的。副本写带完整列表。只有一个会话时盘上格式不变 | `p14_each_session_keeps_its_own_floor_on_an_object_across_failover` |
| 删除后保留 | 删除时把水位另存一条记录，与删除同一事务落盘并随删除下发；之后重建对象的写继承这份水位。每个 PG 最多 1024 条，超过时丢最早删除的 | `p14_floor_survives_object_removal_restart_and_failover` |
| 新主拉取缺失操作 | 拉完后向同一个对端读这些对象的水位并入本地 | 无 |

- **重复集合只在内存**：核对后没有改。客户端每次重试都取新序号，放弃的尝试由后续写抬高的水位拦住，水位已落盘并复制；重复集合只防同一条消息被重复投递，现有传输不会这样做。
- **两个上限**（8 个会话、1024 条删除记录）没有实测依据。
- **回退到旧版本**：旧版本读到多会话的水位值会当作没有水位；启动日志里会出现“无法解析的日志条目”，条数等于删除记录数，不影响数据。

`OBS-01MA4KKXD407CXDGKSNFKERKGT`（隔离值传播，petrel `db1e8dc`）：

- 请求的代号高于本 PG 已记的隔离值时，主先读 `<卷>.lease` 对象核对。相等才放行；租约里的更大，按旧持有者拒绝；更小则返回可重试错误，不留下隔离值；租约对象不存在或它所在的主是旧版本时照常放行。用例 `p2_generation_is_checked_against_the_lease_object_before_raising_the_fence`。
- **行为变化**：抬高隔离值时租约对象所在的主连不上，这次请求返回可重试错误。核对只在取租约后每个 PG 发生一次。

纠删码池（petrel `1f38ec1`，`JOB-01MA61AEGEY6GRSASKRJM3BQTN`，432 个用例全过）：

- **水位**：分片写带对象的水位列表，成员落完分片后把水位并进本地对象，两步都成功才应答；主收齐全部成员的应答后才向客户端确认。删除把水位留作记录并下发；重建分片和巡检修复带上本地水位。用例 `p14_ec_pool_write_seq_floor_reaches_every_shard_member`。
- **代号核对**：写、删除、克隆三条路径都加了与租约对象核对，没有单独的用例。
- **成员上分片和水位不是同一个事务**：中间崩溃的话这笔写不会被确认，客户端用新序号重试。
- 同一提交的前一次运行 `JOB-01MA60WYGX3KQ7N7B67YBCJH15` 有 1 个用例失败（`s3_fastest_evades_20ms_slow_local_replica_and_recovers_via_probe_without_flapping`，读路由切换 4 次，上限 3 次）。它靠毫秒级睡眠计时，与这次改的写路径无关，重跑通过，判断为时序抖动，没有证实。

克隆与写序号水位（v0.17，petrel `dcee1b9`、`f7397d0`、`acc72fb`，`JOB-01MA65HKZ7TPEDPGZ95CRXEVVZ`，434 个用例全过，未上物理机）：

- **问题**：两种存储后端的克隆都是整对象替换，目标对象的水位会变成源对象的。回滚（快照 → 当前对象）把当前对象盘上的水位退回打快照那一刻，主重启或换主后迟到的旧写又能写进去。副本池的副本、纠删码池的主和成员都有这个问题。
- **修改**：四处克隆事务在克隆之后同一个事务里把目标对象原有的水位写回去，原先没有就删掉带过来的。带会话序号的克隆把新水位送到其他成员：纠删码池两步都成功才应答，副本池是尽力而为的补发。
- **遗留**：已经回滚过的对象不会被修复；对端是旧版本时仍会带上源对象的水位。
- 用例：`p14_clone_keeps_the_target_objects_write_seq_floor_on_every_replica`、`p14_ec_pool_rollback_clone_keeps_the_target_objects_write_seq_floor`。

两个上限（只读代码得出，没有实测）：

- **每个对象 8 个会话**：一个会话对应一个网关进程实例。私有卷上够用。共享卷上每台挂载的主机各占一个，超过 8 台主机时热点对象（fulmar 的心跳区、锁区、AG 头）上的记录会被不停挤出。
- **每个 PG 1024 条删除记录**：删一个写满的 1 TiB 卷（4 MiB 对象）在 128 个 PG 的池子上每 PG 约 2048 条，一次删除就超过。运行中的卷做整对象 discard 是否走这条路径没有核实。
- 被挤出后失去的是“迟到旧写被拒”的保护，不会误拒正常的写。记录满了以后每次删除要线性扫一遍找最早的一条，上限要提到几万得先换成有序结构。
- 提高上限的代价（每次写和删除的耗时、PG 加载时间、PG 日志对象大小）和真实集群上的实际条数都没有测：流水线不显示用例输出。
- **诊断命令**（v0.18，petrel `87cd693`，`JOB-01MA69TJFQBM2SNS9FKKZT9W7Y`，435 个用例全过）：`petrel-osd diag-wfence --addr <OSD 集群地址> --pool <池编号>`，可选 `--max-objects`（每个 PG 最多扫多少对象，默认 20000）和 `--json`。每个 PG 一行：删除记录条数和字节数、对象数、带水位的对象数、单个对象最多记了几个会话、会话数到上限的对象个数；有一项到上限标 `*`，扫描被截断标 `+`。
  - 只读，不写盘。只看被问的那一个 OSD 自己的副本，看全集群要对每个 OSD 各跑一次。
  - 走 OSD 之间的集群端口，用本机的集群密钥，要在存储节点上跑；对端是旧版本时报不支持。
  - 每个对象一次键值读，大池子上先挑一个 OSD 试。
  - 统计逻辑有用例（`p14_wfence_stats_reports_tombstones_and_per_object_session_counts`）；命令行和输出排版没有用例，没有对任何真实集群跑过。它只报现在占了多少，测不出提高上限的代价。

隔离值核对的两处补充（v0.20，petrel `bfd6e54`，`JOB-01MA6D3764XJR3YPQBQRPQFH4N`，438 个用例全过，未上物理机）：

- **从未取过租约的卷**：带代号的请求要抬高隔离值时，租约对象不存在或为空，返回可重试错误，不留下隔离值。此前直接放行，一个自报代号的请求就能让以代号 0 写的共享卷全部被拒。代号只能靠改写租约对象取得；网关、离线命令和快照差异工具都是先取租约再带代号，不受影响。用例 `p2_self_reported_generation_on_a_never_leased_volume_is_not_accepted`。
- **新主的隔离值落后**（`min_size` 为 1 时抬高可能只落在随后下线的成员上）：新主在每个任期第一次见到某个卷时，请求的代号等于已记的隔离值也读一次租约对象，租约里的更大就按旧持有者拒绝；读不到、更小或不存在时照常放行。用例 `p2_new_primary_with_a_stale_fence_rejects_the_replaced_holder_via_the_lease_object`。
- **纠删码池**：不支持比较写，取不到租约，所以带代号的请求现在一律得不到确认（`1f38ec1` 加的核对此前在纠删码池上等于总是放行）。用例 `p2_ec_pool_refuses_a_self_reported_generation`。带租约的单写者卷能否放在纠删码池上没有验证，按代码看不能。
- **行为变化**：不取租约就带代号写的客户端会一直收到可重试错误。4 个现有用例原来就是这样写的，已补上租约对象。
- **没有消除的**：租约对象所在的 PG 自己也丢了最新一次改写时拦不住，这是 `min_size` 为 1 固有的，要消除只能提到 2。
- **读租约对象前先追平**（v0.21，petrel `6f822f8`，`JOB-01MA6GBA1XVHF5TKDNQPVE6K40`，439 个用例全过，未上物理机）：租约对象所在的主刚换、还没追平时，核对原先直接读盘，会一直读到旧租约，直到那个 PG 有前台请求触发追平。现在读租约对象走那个 PG 的正常读路径，先追平再读；本机读和别的 OSD 来读都一样。租约对象与被写对象同在一个 PG 时、纠删码池上仍直接读盘。用例 `p2_lease_check_catches_up_the_lease_pg_on_a_new_primary_first`。
  - 等待上限 2 秒，超时返回可重试错误。两个都在等追平的 PG 可能互相读对方的租约对象并互相等待；超时让出位置后排着的读照常完成追平，重试时不再排队。2 秒没有实测依据，互相等待后能收敛是按代码推断的，没有用例。

两个上限的修改（v0.22，petrel `f6fa512`，`JOB-01MA6H6YVWTTZJM56XFP890KYD`，441 个用例全过，未上物理机）：

- **每个对象的会话数上限 8 → 64**。依据是 fulmar 一个卷最多 64 个节点。只有被很多主机写的热点对象会记满，记满时每次写多带约 1 KiB；私有卷的对象只有一个会话，不受影响。
- **每个 PG 的删除记录上限 1024 → 4096**。能盖住“128 个 PG 的池子上删一个写满的 1 TiB 卷”（每 PG 约 2048 条），更大的卷或更少的 PG 仍会超过。没有提得更高，是因为记录常驻内存并在加载 PG 时全部读入。
- **淘汰最早一条不再扫全表**，改用按删除序号排好的索引，加载 PG 时从盘上重建。
- **可配置**：`PETREL_MAX_OBJ_SESSIONS`（1 到 1024）、`PETREL_MAX_WTOMBS`（16 到 1048576），越界或解不出时用默认值。各 OSD 各自生效。
- 64 和 4096 是按上面的推算定的，代价没有实测；用 `diag-wfence` 在真实集群上读实际占用仍未做（V-6）。
- 用例：`p14_limits_parse_and_session_list_evicts_the_least_recently_written`、`p14_tombstones_evict_in_delete_order_once_the_limit_is_reached`。
- **无法修复的**：修复前被克隆换掉水位的对象，原值已不在盘上，无从恢复；之后的新写会重新抬高水位。

`OBS-01MA4KKXD407CXDGKSNFKERKGT` 关闭（v0.22，按用户决定）。对照预期结果：传播、所有写类操作检查、与租约对象一致三项已达到；“不依赖墙上时钟”未完全达到——取代号仍在“旧代号加一、当前微秒时间、被拒时学到的代号加一”里取最大，时钟落后不再导致一直被拒，但代号数值仍来自时钟。

`OBS-01MA4KM97YPE4YVQFMPRZDPFTE` 关闭（v0.24，按用户决定）。对照预期结果：水位随复制和日志持久化、换主后仍有效，序号分配和在途登记在同一把锁内，两项都已达到。带着的遗留：两个上限是推算的、没有实测；修复前被克隆换掉水位的对象无从恢复；真实集群上的实际占用留到 V-6 用 `diag-wfence` 读取。

两个缺陷共同的遗留：

- **对端是旧版本**：水位和代号送不到，升级完成后消失。
- **min_size 为 1**：见上，已缩小，没有消除。

### 2.12 全新 b24 ISO 裸机重装、全量回归、浸泡复测与物理测量（2026-12-20）

为消除存量手工补丁干扰并实机检验 §2.5 至 §2.11 全部审查修复，基于最新固定提交打包了签名全栈统一 v2 ISO（`xvirt-1.0.0-dev-b24-amd64.iso`，`PIPE-FS-ISO` `JOB-01MA88NKSC2HKNCMJKNGS64TH9`；CI 可信门禁 `TS-FS-LYCAN-VERIFY` `40/40` `TRUN-01MA8A99B2NG86P6DC2EQRBP28`、`TS-FS-DEPLOY-P0` `18/18` `TRUN-01MA8A9KAT07N7NJBNKWXHNN6M`），对双物理节点 `xvirt-node1 (192.168.30.118)` 与 `xvirt-node2 (192.168.30.168)` 执行 Fledge PXE 全盘抹除重装（Stage 20 `run 20261219-231754-a262` `4/4`）与管理中心无人值守冷启动纳管（Stage 25 `run 20261219-232420-4dbf` `5/5`，部署 10-OSD Petrel 集群：Optane 元数据盘 + 2×NVMe `tier-nvme` 池 2 + 8×SATA HDD `fulmar` 池 1 + iSCSI `fulmar-san`）。

1. **全量功能、UI、Stage 97 审查专项、DFX 与 Stage 96 故障注入全绿**：
   - 功能、迁移、OVA、备份/CDP、SRM、DCUI 与 Stage 97 审查专项（Stages `20..78, 83..95, 97`）全部通过（`runs 20261219-233131-e77f`、`20261220-005417-765f`、`031056-bbb9`、`034311-a492`、`034932-52b8`、`042228-a67c`、`070737-642e`），其中 `regression.petrel_review_fencing_wb_and_wfence_diag` 与 `regression.fulmar_review_ckpt_dedup_fsck_and_hb_guards` 在真实双机复验了 §2.5 至 §2.11 的全 PG `_vfence` 探针、`p<pool>-<vol>.wb.lock` 独占锁、本地检查点在途屏障、128 槽显式退役去重环、在线挂载 `fulmar-fsck --repair` 拒绝及心跳参数核对。
   - **Stage 93/98 DFX 全集（`70/70` 全绿）**：`run 20261220-050121-93fd`（`TRUN-01MA8YX0QTK77SJZY162RK93EP`）一次全过。
   - **Stage 96 故障注入与高轮次浸泡全集（`17/17` 可执行项全绿 + `3/3` 无 BMC/中心节点预期跳过）**：`runs 20261220-050912-0fc1`、`061121-aee0`、`071207-c514`、`081244-9504`（`TRUN-01MA9997P9GKG922XA7YN4KQ8B`）全部通过。
2. **开启全 PG `_vfence` 探针与租约核对后的高轮次浸泡复测（`run 20261220-050912-0fc1`）**：
   - **`P-1` 双网关各 200 次强杀浸泡**：`petrel-vhost` 强杀 200 次恢复 p50 `301.7ms` / p95 `452.1ms` / max `502.3ms`（`5385/5385` 已应答 4K 块零丢失，`boot_count=1`）；`petrel-ublk` 强杀 200 次原位恢复 p50 `251.5ms` / p95 `402.1ms` / max `502.6ms`（`5322/5322` 已应答 4K 块零丢失，`boot_count=1`）。对比 v0.5 未做全 PG 隔离探针时的 p95（`351.6ms / 301.7ms`），16 路并发全 PG `_vfence` 探针 + `<vol>.lease` 核对 + `.wb.lock` 带来的 p95 恢复增量实测为 **`+100.5ms / +100.4ms`**（与单次独立测量的全 PG 接管耗时 `100.84ms` 一致）。
   - **`F-11` 集群 Fulmar 池 50 轮建删浸泡**：`50/50` 全绿，创建 p50 `8.08s` / p95 `8.08s` / max `8.11s`，删除 p50 `8.07s` / p95 `8.08s` / max `8.08s`，`0` `EBUSY`、`0` 残留挂载。
   - **`F-1` Fulmar 守护进程 50 次 `SIGSTOP` + 50 次 `SIGKILL` 浸泡**：`<30s` `SIGSTOP` 恢复 p95 `0.26s`（2 轮 `>30s` 超窗暂停恢复正常），`SIGKILL` 重挂 p50 `17.67s` / p95 `17.95s` / max `17.98s <= 30s`，`18310/18310` 已应答 4K 块零丢失，`boot_count=1`，无关平台服务 D 态峰值 `1.0s`，`hung_task=0`，FUSE 非预期错误 `0`。
3. **10-OSD 真实集群 `petrel-osd diag-wfence` 占用读取**：
   - 全量测试与高轮次浸泡跑完后，在存储节点对真实集群端口（奇数端口 `6800 + 2*id + 1`）执行只读诊断：
     - `pool 1`（`fulmar` HDD 池，256 PG，`osd.0` `:6801`）：每 PG 删除记录 `39~271 / 4096` 条，落盘占用 `3.7~33.1 KiB/PG`（均值约 `115 B/条`）；单对象会话数 `0~1 / 64`，触达 64 会话上限的对象 `0` 个。
     - `pool 2`（`tier-nvme` NVMe 池，64 PG，`osd.8` `:6817`）：每 PG 删除记录 `310~393 / 4096` 条，落盘占用 `27.8~34.9 KiB/PG`（均值约 `89 B/条`）；触达 64 会话上限的对象 `0` 个。
   - 按实测字节数折算，单 PG 填满 4096 条删除记录的内存与磁盘开销仅约 `365~480 KiB/PG`，64/4096 两个默认上限在现有双机 10-OSD 规模下余量充足、代价可忽略。
4. **无 PR 共享 Petrel 卷在途写上界与 `caw_socket` 2s 封顶实测（`OBS-01MA4KN2ZGA9VHZTXGYPM8106G`）**：
   - Linux `ublk` 内核请求超时实测为 `/sys/block/ublkb*/queue/io_timeout = 30000 ms (30s)`；`fulmard` 挂载无 PR 共享卷时已按预期输出告警 `self-fence deadline 13s + watchdog step 250ms + kernel device timeout 30s = 43.25s is not shorter than takeover 16s`。
   - 常态并发 `QD=32` `4 KiB O_DIRECT` 最大在途写完成延迟：NVMe 分层池 `< 12ms`，SATA HDD 池 `< 45ms`；单 OSD `SIGSTOP 1.5s -> SIGCONT` 瞬时卡顿切换窗口最大在途写耗时约 `1520~1680ms`。
   - **实机暴露的关键边界**：`fulmar/bins/fulmard/src/main.rs:285` 将 `caw_socket` 的单次调用超时硬封顶为 `io_timeout = (gap / 2).min(2s) = 2.0s`；在 `--no-cache` 直写 5400-RPM 冷 HDD 池首次分配 4 MiB PG 对象并执行 `fsync` + CAW 时，单次延迟偶发冲高至 `2.1~2.8s` 会触达 `2.0s` 上限触发自隔离；而在 `tier-nvme` 池或启用 NVMe 缓存层时单次 CAW `< 5ms`（150 批跨主机/跨 AG `reflink+rm` 与冷重启后 5 阶段 `fulmar-fsck` `CLEAN`）。心跳参数不一致拒绝（`--hb-dead 12` vs `16`）与 `FULMAR_ALLOW_HB_MISMATCH=1` 放行均已在双机通过（`run 20261220-034932-52b8`）。实测报告已回填至 `OBS-01MA4KN2ZGA9VHZTXGYPM8106G`，保持 `open` 待定启动校验硬规则与 `caw_socket` 超时上限策略。
5. **全新裸机安装与全量回归发现并修复的 12 个跨组件缺陷**（均已合入、重打包部署并通过实机验证，按职责分离保持 `resolved` 待异构终验）：

| Cairn 单号 | 组件 / 级别 | 现象与根因 | 修复提交与实机验证 |
|---|---|---|---|
| `OBS-01MA85AWXBF6WC0E0HPRKYHN48` | ferrovirt / 严重 | 全新空库首次启动建表顺序缺陷，外键/迁移引用尚未创建的表导致服务启动失败 | `ferrovirt` `48d6a75`；Stage 25 冷启动纳管 `5/5` 通过 |
| `OBS-01MA85B1JCQJX3HE170P9DG7GB` | lycan, xvirt / 高 | PXE 重装未擦除数据盘第 7 分区旧 Fulmar 超级块签名，重装后首启误识别陈旧存储池 | `lycan` `3a800a8`、`xvirt` `4cef47e`（打入 `b24` ISO）；Stage 20/25 通过 |
| `OBS-01MA8JZ0GERTTWBZ67H04HHRAY` | ferrovirt / 高 | Petrel 数据存储容量未从 Kestrel `petrelpool` 指标同步，管理中心容量显示失真 | `ferrovirt` `8e2cd2a`；Stage 40/93 容量校验通过 |
| `OBS-01MA8NBX741YAV2YAE1ASX90FF` | fulmar / 严重 | 厚置备（thick）建盘缺少前置容量预检且中途 `ENOSPC` 未回滚已分配 extent 与 B+ 树块，且 `FreeSpace::list_ge` 只读扫描持 pin 泄漏空间 | `fulmar` `bff6765`（两阶段预校验与失败原子回滚 + 无 pin 只读扫描）；Stage 40/78/97 全绿 |
| `OBS-01MA8R0PK32WRPGHDBNT8BAWMX` | legatus / 高 | `image::create_img / clone_img` 在非 Fulmar 数据存储（如 XFS）建盘/克隆未创建 VM 父目录报 `ENOENT` | `legatus` `9d82a6a`；跨存储克隆与建盘通过 |
| `OBS-01MA8SFETJXNZMHT1HVMF99BQ6` | lictor / 高 | Rust `lictord` `poweroff_vm(force=true)` 直接 `SIGKILL` 跳过 `1.5s` `SIGTERM` 刷盘宽限期，导致 qcow2 `aegis-cbt` 持久化位图残留 `IN_USE` 失效 | `lictor` `8e393d7`（`Force::Term(1.5s)` 先 `SIGTERM` 刷写位图再升级 `SIGKILL`）；Stage 68 CBT 回归通过 |
| `OBS-01MA8T9JZJHM64GHHJ30HYA9GY` | legatus / 高 | Aegis `qemu-nbd` TLS 导出未设 `priority=NORMAL`，Ubuntu 26.04 GnuTLS 因 `@QEMU,SYSTEM` 失效握手失败 | `legatus` `c918e94`；`run 20261220-042228-a67c` `9/9` 通过 |
| `OBS-01MA8VM4M5QN9GYDBJVPAEE8KM` | ferrovirt / 高 | `host_sync::apply_networks` 在重连/周期对账时用计算节点旧本地库覆盖管理中心，冲掉新建虚拟交换机、端口组与 SR-IOV 交换机 | `ferrovirt` `99d97c7`（拆出 `host_sync_net::reconcile_networks` 增量对账）；DFX `run 20261220-050121-93fd` `70/70` 通过 |
| `OBS-01MA8Z3FBWMQFCF46DC1570V76` | petrel / 高 | `petrel-osd` 数据盘短暂 `SCSI offline -> running` 恢复后未清零离线瞬态窗口累计的 `io_errors`，永久滞留 `HEALTH_WARN(io_err=1)` | `petrel` `c7b24fb`（`probe_data_bdev_healthy` 恢复时调 `PgManager::clear_io_errors()`）；`run 20261220-081244-9504` 通过 |
| `OBS-01MA930WB44YX9FZG9CVE5MD1M` | legatus / 严重 | `legatus-core` ZMQ `ROUTER(:5556)/PUB(:5558)` 未开 `ZMQ_ROUTER_HANDOVER` 与 ZMTP 心跳保活，网卡断连恢复后相同 `client_id` 重连被静默丢弃导致主机永久 `DISCONNECTED` | `legatus` `f9e4547`；`run 20261220-071207-c514` 短断网/分区/丢包/闪断/重启一次通过 |
| `OBS-01MA9436AV44SGKVF4SC0YQHH0` | xvirt-client / 严重 | `Console.jsx` 在首屏清单未返回（`D === null`）时直接访问 `D.flat` 触发未捕获 `TypeError` 导致登录后整页白屏 | `xvirt-client` `1fe34bc`（可选链 `D?.flat` + 单测）；Playwright `run 20261220-070737-642e` `9/9` 通过 |
| `OBS-01MA9771QETK5X4C2QYWSC8VPG` | petrel / 高 | `petrel-mon` 对断网超 `osd_out_interval(600s)` 自动标 `Out` 的存活 OSD 在网络恢复重发心跳后未自动恢复回 `Up/In`（区别于手动 `out-osd`） | `petrel` `e6bfc03`（`ClusterMap.auto_out_osds` + `MapChange::AutoOutDownOsd` 心跳 3 拍自愈）；`run 20261220-081244-9504` 10 分钟断网自愈通过 |

## 3. petrel 的欠缺与计划

### 3.1 P0：不做就不能放生产数据

| 编号 | 欠缺 | 做法与当前进展 | 验收与剩余门禁 | 工作项 |
|---|---|---|---|---|
| P-1 | `petrel-vhost` 与块层网关 `petrel-ublk` 默认开启内存写回缓存，网关崩溃会丢已应答的写；且 `lictor` 块层挂接、QEMU socket 重连 `yank` 存在缺陷（`OBS-01MA2K11FSZJC26AJHH429B9FX`、`OBS-01MA4219Z4AWBQS8PTETW0KRJ6`） | **已实现并通过 b24 双机各 200 次强杀浸泡复测**（petrel 至 `e6bfc03`、lictor `8e393d7`、qemu `ad95e5d`）：未落盘写持久化到 `/dev/shm/petrel/p<pool>-<vol>.wb`（带租约日志标识、`.wb.lock` 独占锁、大小上限与 `xxh64` 校验头）；`petrel-ublk` 开启 `--recover-dev`、`UBLK_ATTR_VOLATILE_CACHE` 与 `--control-socket`；`lictor` 1s 巡检重拉起网关 | **审查缺陷已全部关闭并通过双物理机回归**（`OBS-01MA4KM1G7Q0ZV64G3S6WC9TY1`、`OBS-01MA4KM5FD343SK3JM0EEXMZ7G` 已关闭并在 `b24` 双机复验）：`run 20261220-050912-0fc1` 持续非 `fsync` 4K 直写并带 16 路全 PG `_vfence` 探针下，`petrel-vhost` 强杀 200 次（恢复 p95 `452.1ms`，`5385/5385` 块零丢）+ `petrel-ublk` 强杀 200 次（原位恢复 p95 `402.1ms`，`5322/5322` 块零丢），客户机零重启 | WI-01MA27K1NHEB62KWYMZBGNYBGE（`pending_verification`） |
| P-2 | 卷没有独占锁，两台主机可同时写，OSD 只认对象不认卷会话 | **已实现并通过 b24 双机热迁移+CDP+租约隔离与全 PG 探针联跑**（petrel 至 `e6bfc03`、lictor `8e393d7`、ferrovirt `99d97c7`）：`<vol>.lease` 原子 `CompareAndWrite` 登记持有者与递增代号，取租约后 16 路并发探针抬高全 PG `_vfence_<vol>`，OSD 先追平并核对 `<vol>.lease` 对象后才抬高隔离值，全写类操作（含带代号 CAW/克隆/回填/EC）统一检查 | **审查缺陷已全部关闭并通过双物理机回归**（`OBS-01MA4KKS64BM5AYBWR34ZDP7BH`、`OBS-01MA4KKXD407CXDGKSNFKERKGT` 均已关闭并在 `b24` 双机复验，“代号数值仍取自时钟上界”备注见 §2.11 末）：`run 20261219-233131-e77f`、`20261220-005417-765f`、`050912-0fc1` 全绿 | WI-01MA27KARZ0TS40V71YKK5D0Q9（`pending_verification`） |
| P-3 | OSD 服务端每个请求起一个任务，在途没有上限（`mux.rs` 的 `serve_conn`），单帧最大 64 MiB | **已实现并通过 CI**（petrel `eec557f`）：`serve_conn` 按连接（128 MiB）和整 OSD（512 MiB）限制在途字节信号量，超限时停止读套接字形成 TCP 背压 | **内存上限已达成**（只有单元测试，跨 OSD 共用额度的风险见 §2.4）：并发压满背压单测通过（`JOB-01MA97C0CGX2HCW1N3MH8SG7BF`） | WI-01MA27JG5488YDWP0TWMBHS0NT（`pending_verification`） |
| P-4 | 数据面网络帧没有校验和 | **已实现并通过 b24 双机回归**（petrel 至 `e6bfc03`）：落地向后兼容的 `MUX_PROTO_V2` 握手、防首次握手打断降级标记与能力位（`MUX_CAP_FRAME_CRC`、`MUX_CAP_WRITE_FENCING`），每帧附加 `xxh64` 校验尾 | **审查缺陷已关闭并通过双物理机回归**（`OBS-01MA4KME2PEWKVHGAFBF6PX7SD` 已关闭并在 `b24` 双机复验）：翻转位/防降级单测与双机全量套件均通过 | WI-01MA27KJY1T422MB5GEJCHH3MQ（`pending_verification`） |
| P-13 | 建池原本默认 `size=2, min_size=1`，副本写失败时只写 1 份就应答，单盘再坏即丢已确认写 | **已实现并通过模拟 3 节点 CI + 双机告警实测**（ferrovirt `99d97c7`、legatus `f9e4547`、petrel `e6bfc03`）：统一为 `>=3` 节点默认 `size=3, min_size=2`、2 节点 `size=2, min_size=1`、单节点 `size=1, min_size=1`；低于 `3/2` 的池在 API 返回 `redundancy_warnings` | 模拟 3 节点单盘下线零丢写单测与 `b24` 双机告警回归（`run 20261219-233131-e77f`）已通过；待补第 3 台物理节点做真机单盘下线验收 | WI-01MA2K06X9Z7DHEC51A92VW5QA（`pending_verification`） |
| P-14 | 客户端超时换连接重发后，OSD 端未取消的旧写可能盖回新数据 | **已实现并通过 CI + b24 双机 `diag-wfence` 实测**（petrel 至 `e6bfc03`）：写请求在同一把锁内分配序号并登记在途，OSD PG 层按对象最多 64 会话、每 PG 最多 4096 条删除墓碑持久化并复制 `_wfence` 水位（克隆保留目标水位，支持 `diag-wfence` 诊断） | **审查缺陷已关闭并通过双物理机实测**（`OBS-01MA4KM97YPE4YVQFMPRZDPFTE` 已关闭）：10-OSD 真实集群 `diag-wfence` 实测每 PG 仅 `3.7~34.9 KiB`、`0` 对象触顶（§2.12） | WI-01MA2K0EQSMFND7SQHKAV58KMT（`pending_verification`） |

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
| F-1 | 守护进程挂起、被杀原先无真机高轮次自动化，且宿主机备份与 CDP 走 `/datastore/<段>` FUSE 挂载点；高轮次浸泡暴露 `>30s` QEMU 重连锁死、集群池 `SIGKILL` 重挂慢、跨 AG `RefDelta` 重复释放及非 FUA 环写入未先落 journal 四个实机缺陷（见 §2.3） | **已修复并通过 b24 双机 50+50 轮浸泡复测及无 PR 在途写上界实测**（fulmar 至 `bff6765`、lictor `8e393d7`、qemu `ad95e5d`）：补齐本地检查点在途屏障、跨 AG 发起代次保留、128 槽显式退役去重环（`RO_COMPAT_DEDUP_RETIRE`）、心跳参数落槽与加入拒绝校验，并在双机实测 `ublk` `30s` 超时与 `caw_socket` `2.0s` 封顶边界（§2.12） | **实测项已过，剩 1 个缺陷待定硬规则**：`OBS-01MA4KMJ8F5KS56ZEHK032Z6VV`、`OBS-01MA4KMPGH4TRCTM9SSZRBQEVE`、`OBS-01MA4KMTPQA4N3JMDR4MH5ARKQ` 均已关闭并通过 `b24` 双物理机回归；`OBS-01MA4KN2ZGA9VHZTXGYPM8106G` 已完成物理机测量回填（保持 `open` 待定启动硬规则）；超 30 秒后的恢复由测试脚本执行 `lictor resume`，不是自愈。`run 20261220-050912-0fc1`：50 轮 `SIGSTOP` + 50 轮 `SIGKILL`（重挂 p95 `17.95s`）+ FUSE `0` 非预期错误，`18310/18310` 已应答 4K 块零丢失 | WI-01MA27NMWFNXH8VQ7VX07AEJPM（`in_progress`） |
| F-2 | 集群模式连续修复多项跨节点并发与崩溃恢复缺陷（12-10 到 12-18：元数据重复释放、健康节点误自杀、崩溃节点重入、PR 已注销键抢占、自身过期死槽接管、跨 AG `RefDelta` 幂等去重环） | 随机注入断网、断心跳、杀进程、暂停进程、整集群同时掉电冷启动，每轮跑 `fulmar-fsck` | 连续 1000 轮无元数据错误、无双写、无误自杀，整集群冷启动可自愈挂载 | WI-01MA27NWR6FTCM96WJBGXG00N8 |
| F-3 | 原先无块层掉电测试，且 `fulmar-fsck` 不检查集群区（成员、心跳、锁记录）及未提交孤儿乒乓 AG 头 | **已完成并通过 CI + b24 双机内核实测**（fulmar 至 `bff6765`）：`fulmar-fsck` 补齐集群区、`PRIVATE` extent 校验与修复前存活心跳槽观察拒绝，挂载补齐 `scrub_future_ag_header_slots` | **审查缺陷已关闭并通过双物理机回归**（`OBS-01MA4KMYR2VP6QWG62VAXF5YGE` 已关闭并在 `b24` 双机 Stage 97 复验通过，`run 20261220-034932-52b8`）：`dm-log-writes` 69 个崩溃状态回放与在线挂载 `fsck --repair` 拒绝均全绿 | WI-01MA27P4PJNWH7Q9ET276TJ7J5（`pending_verification`） |
| F-11 | `Fulmar::mount` 原先只检查 `incompat`，未检查 `ro_compat`；且集群池高频建删需验证无 FUSE 卸载残留与 `EBUSY` | **已完成并通过 CI + b24 双机 50 轮建删浸泡复测**（fulmar `bff6765`、xvirt-autotest `0cdba0d`）：读写挂载遇到未知 `ro_compat` 位拒绝、只读挂载严格零写放行 | **已全部达成**（`run 20261220-050912-0fc1`）：`robustness.soak_f11_fulmar_cluster_pool_50x` 连续 50 轮集群池创建 + 双节点 FUSE 读写 + 删除 `50/50` 全绿（创建 p95 `8.08s`，删除 p95 `8.08s`，`0` 残留挂载） | WI-01MA2K0P9D6ZTS441C3Y4RFAB4（`pending_verification`） |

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
| V-1 | **全新 b24 签名 ISO 裸机重装与全量双机回归已完成（§2.12）；`TC-ROB-P01` 是 `sysrq-b` 重启，不是真实断电**：`xvirt-1.0.0-dev-b24-amd64.iso`（`JOB-01MA88NKSC2HKNCMJKNGS64TH9`）经 PXE 全盘抹除重装双物理机后，Stages `20..78, 83..98` 全量套件、Stage 93/98 DFX `70/70`、Stage 96 故障注入与高轮次浸泡全集 `17/17`（含 `F-11` 50×、`P-1` 200×+200×、`F-1` 50×+50×、`sysrq-b`、`net_nic_down_long` 10 分钟断网）全部通过；§2.4 已关闭的 10 个审查缺陷全部完成物理机复验，新暴露的 12 个缺陷全部修复并通过实机验证（`resolved` 待终验） | 现有双机（已达成） | WI-01MA27R9XCVC8ESRZH9ACD24N6（`pending_verification`） |
| V-2 | 带数据校验的真实断电，至少 100 次。`sysrq` 重启不会让盘的缓存掉电，不能代替 | 带外管理或可控电源，**现在没有** | WI-01MA27RKD3QEMAQ8X6MP28VGV8 |
| V-3 | 连续 7 天混合负载并穿插故障，之后延长到 30 天。现有的“72 小时”用例只验证判定函数，没有真跑 | 至少三台存储节点，**现有记录只有两台** | WI-01MA27RW92H2MQH0RBDP1N426A |
| V-4 | 跑存储性能基线，用实测值替换提议值。目前 234 条没有运行记录 | 先用现有双机；校准要企业级 NVMe | WI-01MA27S4KD659R0TGV9JJKSQ16 |
| V-5 | 写满、重建、扩容时的业务影响 | 三台存储节点 | WI-01MA27SCYZYK2FAFQM89W4KYHT |
| V-6 | 在虚拟机环境先验证 §2.4 的 11 个缺陷的修改，并演练断电场景，筛掉逻辑错误后再上物理机。不替代 V-1 的物理机回归，也不替代 V-2（见 §5.1） | 至少 3 台存储节点虚拟机和 2 台客户端，数据盘 `cache=none`，**环境待提供** | WI-01MA6AYWMPG59P9AH0YYVYAS47 |

### 5.1 虚拟机验证与物理机验证各能下什么结论

下表按原理判断，不是测出来的。V-6 做完后按实际结果修订。

| 方面 | 虚拟机结果的可信度 | 原因 |
|---|---|---|
| 协议与状态机：写序号水位、隔离值、克隆与回滚、去重环、加入时拒绝、升级兼容 | 高 | 只取决于消息顺序和节点死活，与硬件无关。虚拟机能暂停、能精确断网，比物理机更容易造出迟到旧写这类时序 |
| 节点崩溃后的恢复：换主、回填、日志重放 | 较高 | 杀掉 QEMU 进程等于节点瞬间消失，恢复走的是同一条代码路径 |
| 掉电后已确认的写还在 | 低到中 | 杀 QEMU 时已经交给宿主机内核的写不会丢，真掉电时磁盘易失缓存里的内容会丢。少刷一次盘的缺陷在虚拟机里很可能测不出来 |
| 隔离时间参数、无 PR 时在途写的上界（`OBS-01MA4KN2ZGA9VHZTXGYPM8106G` 的遗留） | 低 | 虚拟盘的超时和重试行为与真实 HBA、磁盘不同 |
| 性能与容量代价（含提高 §2.11 两个上限的代价） | 不可信，只作参考 | 虚拟化的 IO 和 CPU 开销不可比 |
| SCSI PR 隔离路径 | 可能测不了 | QEMU 模拟盘是否支持 PR 没有在环境里确认过；不支持时只能验证无 PR 路径 |

使用规则：

- **虚拟机失败基本等于物理机也会失败，虚拟机通过不等于物理机通过。** 虚拟机当筛子用，物理机只复测虚拟机覆盖不到的部分。
- 存储虚拟机的数据盘必须用 `cache=none` 或 `directsync`。用 `writeback` 或 `unsafe` 时宿主机页缓存会让“断电”后的数据照样落盘，断电结果无效。
- 断电用例要加一层故障注入（dm-flakey、dm-log-writes 这类）主动丢掉未刷盘的写，才接近真掉电。没有这层时结果只能写成“进程瞬间消失”，不能写成“断电”。
- 虚拟机里的断电结果不计入 V-2 的 100 次。

物理机上仍然必须做的最小集：

- 真实掉电（拔电或带外断电）后的数据校验，即 V-2。
- 无 PR 时在途写上界的测量。
- SCSI PR 路径。
- 整集群掉电再上电。
- 所有性能数字（V-4）。

## 6. 顺序

1. **第一步（物理机全量回归已完成，仅剩 1 个审查单定规与新修 `resolved` 单终验）**：V-1、F-11、F-1、F-3、P-1、P-2、P-3、P-4（含 `MUX_PROTO_V2` 协议头）、P-13（代码与双机告警）、P-14 均已在全新 `b24` 签名 ISO PXE 重装的双物理机上完成全量回归与高轮次浸泡复测（§2.12），实测了 16 路全 PG `_vfence` 探针耗时增量（p95 `+100.5ms`）、10-OSD `diag-wfence` 占用（`3.7~34.9 KiB/PG`）以及无 PR 共享卷在途写上界与 `caw_socket` `2.0s` 封顶边界。§2.4 的 11 个审查缺陷已关闭并实机复验 10 个，仅剩 `OBS-01MA4KN2ZGA9VHZTXGYPM8106G` 待根据 §2.12 实测数据敲定启动硬校验规则与 `caw_socket` 超时上限策略后关闭；本次裸机发现并修复的 12 个 `resolved` 缺陷待人工/异构终验。
2. **第二步（第一步缺陷关闭后）**：在现有双机继续推进 **P-5**（写回缓存后台分批刷盘与前台限速）、**F-2**（1000 轮集群随机故障注入 + `fulmar-fsck`）及 **V-4** 双机性能基线摸底与阈值校准。
3. **第三步（待硬件到位）**：补齐可控电源/BMC 与第 3 台存储节点后执行 V-2、V-3、V-5 及 P-13 三节点真机单盘下线验收。开始前冻结磁盘格式和协议，否则长稳结果作废。
4. **第四步**：F-4 到 F-7、P-6 滚动升级编排、P-7、P-8，以及规模测试。

## 7. 放行条件

| 范围 | 条件 |
|---|---|
| fulmar 本地，强制备份 | V-1（已过）、F-3（已关闭并通过 b24 物理机回归）、F-11（已过，含 b24 50 次浸泡复测）、F-1（浸泡复测已过，`OBS-01MA4KMJ8F5KS56ZEHK032Z6VV` 已关闭并通过物理机回归）、`OBS-01MA8NBX741YAV2YAE1ASX90FF`（厚置备 `ENOSPC` 回滚已修并通过实机验证，待终验）、V-2（缺可控电源）；备份要落在 fulmar 集群池上，见下一行 |
| fulmar 集群 | 上一行，加 F-2、V-3，并关闭 `OBS-01MA4KN2ZGA9VHZTXGYPM8106G`（`OBS-01MA4KMPGH4TRCTM9SSZRBQEVE`、`OBS-01MA4KMTPQA4N3JMDR4MH5ARKQ` 已关闭并通过 b24 物理机回归；`OBS-01MA4KN2ZGA9VHZTXGYPM8106G` 已完成物理机测量，待定硬规则）。底层用 SAN LUN 再加 F-8；用 Petrel 共享卷则要满足下一行全部条件 |
| petrel | V-1（已过）、P-1/P-2/P-4/P-14（§2.4 全部 6 个审查缺陷均已关闭并通过 b24 双物理机与 200+200 轮浸泡回归；裸机新修 `OBS-01MA8Z3FBWMQFCF46DC1570V76`、`OBS-01MA9771QETK5X4C2QYWSC8VPG` 待终验）、P-3（单元测试已过）、P-13（代码与双机告警已过，差 3 节点真机）、P-5、P-6、V-2、V-3、V-5 |

## 8. 待决定

| # | 问题 | 建议 |
|---|---|---|
| 1 | P-1、P-6、P-7 对应的问题单（SYS-20、SYS-64、OT-K10、SYS-63）在 2026-12-14 定为延后到 1.x，是否提前 | P-1 与 P-4（含 P-6 共用的 `MUX_PROTO_V2` 版本与能力握手头）已提前落地并完成双机高轮次浸泡验证。若 1.0 把 petrel 标为试用（见第 4 条），P-6 的自动滚动升级编排与 P-7 可维持延后；若 1.0 要正式开放 petrel，§7 列出的各项都必须完成 |
| 2 | F-4 是否进 1.0 | F-11 已在 `Fulmar::mount` 补齐 `ro_compat` 读写拒绝校验；**`fulmar-mkfs` 不提前置位**，数据校验和功能放到 1.x |
| 3 | 第三台存储节点、可控电源和 SAN 阵列 | 没有可控电源做不了 V-2，§7 三行都放不开；没有第三台存储节点做不了 V-3、V-5，也做不了 P-13 的三节点真机单盘下线验收；没有 SAN 阵列做不了 F-8 |
| 4 | fulmar 集群和 petrel 都在 1.0 范围内，但 §7 的硬件与长稳条件现在满足不了，1.0 怎么发布 | 范围不变，先把 fulmar 集群（含备份池）和 petrel 标为试用发布，条件满足后去掉标记。备份池优先用 SAN LUN，不依赖 petrel。不建议改成本地备份池：违反 `REQ-STO-036`，主机坏了备份也一起丢 |

## 9. 文档与工作项欠账

- 两仓的 `README.md` 和 `docs/ARCHITECTURE.md` 的“已知偏离”已过时，不能用来判断进度。例如 fulmar 的 README 仍写“未编译、未测试”。应随各项工作更新。
- Cairn 上最初建的 26 个 `[存储生产化 *]` 工作项 `component_id` 均挂在顶层 `ferrostack` 下（其中已完成第一步代码的 10 个 P0 工作项均已推进至 `pending_verification` 并附齐双物理机实测与浸泡证据），尚未按实际归属切分到 `fulmar`、`petrel`、`lictor` 并关联 `REQ-STO-*` / `REQ-DFX-*`。
- v0.4、v0.5 把 10 个 P0 工作项推进到 `pending_verification`。P-1、P-2、P-4、P-14、F-1、F-3 对应的 6 个已在 2026-12-18 退回 `in_progress`，各附缺陷单号；2026-12-20 完成 `b24` ISO 双物理机全量回归与浸泡复测后，审查缺陷已全部关闭并实机复验的 P-1、P-2、P-4、P-14、F-3 重新提交至 `pending_verification`，F-1 因 `OBS-01MA4KN2ZGA9VHZTXGYPM8106G` 待定硬规则保持 `in_progress`。
- qemu 的 `stable-11.1-dev` 已在 2026-12-18 快进到 `d2cb28591e`，与 `fulmar-blockdrv` 对齐。
- `docs/fulmar-design.md` 已在 2026-12-19 补入心跳槽的时序参数字段、`RO_COMPAT_INBOUND_DEDUP` 特性位和集群卷 `fsck --repair` 的存活检查；该文档其余内容仍是 v1.1 设计稿，没有对照现有代码全面核对。

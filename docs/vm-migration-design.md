# 虚拟机迁移架构与实施方案设计

> 版本：v1.0（2026-12-13）；2026-12-24 补充已经不在虚拟机上的磁盘怎么迁（§2.3、§3、§5.3、§7.3），关机迁移中断以后怎么收尾（§5.4），在线存储迁移剩下的文件怎么清理（§5.4 末尾）  
> 范围：`lictor`（QMP 迁移/NBD 导出/`blockdev-mirror`）、`legatus`（本地与跨主机稀疏磁盘传输、VM 目录同步与清理）、`ferrovirt`（候选主机与存储校验、迁移编排状态机、传输主机优选、容量门禁与持久化日志）、`xvirt-client`（三模式迁移向导：计算 / 存储 / 整机，含标准与高级模式）、`xvirt-autotest`（API 与 Playwright UI 自动化验收）。  
> 关联文档：[xvirt-architecture.md](../xvirt-architecture.md) §8.2 / §10.4 / §11.3、[storage-pool-design.md](storage-pool-design.md)、[cluster-scheduling-power-design.md](cluster-scheduling-power-design.md) §4、[datastore-capacity-protection-design.md](datastore-capacity-protection-design.md)、[drive-mirror-sparse-thick-design.md](drive-mirror-sparse-thick-design.md)、[vm-migration-test-cases.md](vm-migration-test-cases.md)。  
> 关联需求：`REQ-CLU-012`（共享存储计算在线迁移）、`REQ-CLU-013`（无共享存储整机在线迁移）、`REQ-CLU-019`（离线迁移）、`REQ-CLU-020`（存储在线迁移）、`REQ-CLU-030`（标准与高级迁移布局：VM 目录与按盘选存储）、`REQ-CLU-017`（CPU 兼容性校验）、`REQ-STO-029`（带快照链的跨存储/跨主机迁移）、`REQ-STO-035`（存储池两档容量准入限制）。

---

## 1. 背景、目标与分期规划

### 1.1 现状差距
结合当前代码基线（`ferrovirt` / `legatus` / `lictor` / `xvirt-client`）核查，现有迁移体系存在以下关键缺口：
1. **缺少整机迁移（计算 + 存储同时迁移）**：`POST /api/vcenter/vm/{vm}/migrate` 明确拒绝 `dest_host + disks[]`，本地存储虚拟机无法在线或离线跨主机迁移；管理界面第三项「同时更改主机和存储」处于置灰禁用状态。
2. **迁移类型与电源态规则不统一**：计算迁移未对目标主机做统一的在线状态 + CPU 兼容 + 共享存储池挂载健康综合过滤；存储迁移缺少标准模式（一键选单池迁整机目录+全盘）与高级模式（分别指定 VM 目录与各盘目标池）的清晰切换。
3. **存储池挂载健康门禁缺失**：`migrate_plan` 查询 `host_datastore` 时未校验 `is_accessible = 1` 与 `datastore.status` 健康态，已断连或未挂载成功的存储池可能被误选。
4. **在线存储迁移未原生走 Fulmar 块驱动**：`lictor` `storage_mirror_start` 仍调用 `drive-mirror mode=absolute-paths`，对 Fulmar 目标路径经 FUSE 创建普通文件而非 Fulmar `disk` inode，切盘后丢失原生 `driver=fulmar` 通道；缺少 QEMU 内置 NBD 导出（`nbd-server-start` / `block-export-add`）与 `blockdev-mirror` 能力。
5. **跨主机离线磁盘与 VM 目录传输缺失**：`legatus` 现有拷贝动作均局限于单主机本地挂载路径，HTTP `:5557` 文件服务不支持稀疏区段帧传输与 Fulmar `disk` inode 创建，无法完成本地池到远端主机本地池的离线整机迁移。
6. **传输执行主机未按挂载拓扑优化**：未根据源/目标存储池在集群主机间的挂载交集优选本地零跳转拷贝节点。

### 1.2 分期交付边界

| 阶段 | 范围 | 状态 |
|---|---|---|
| **一期（本期交付）** | **不带快照**的三种迁移全链路落地（**计算迁移 [仅在线]**、**存储迁移 [在线 + 离线，标准 + 高级]**、**整机迁移 [在线方案一 NBD+mirror+migrate + 离线跨主机稀疏传输，标准 + 高级]**）、目标主机与挂载状态严格门禁、VM 目录与异池同名磁盘目录自动管理、传输主机挂载拓扑优选（离线同源/同目本地直拷 + 在线共享盘零拷贝跳过）、前端三模式迁移向导、API + Playwright UI 自动化测试与双物理机实测。 | **本期实施** |
| **二期（方案定稿、登记需求与待办）** | **带快照链**的同主机与跨主机迁移（离线 + 在线）：基于 Fulmar 控制口 `file-fiemap` 的快照树块级差异提取（替代依赖内核 `FIEMAP` 的旧脚本）、目标端 `reflink` + 增量差异帧同构重建、独立跨主机全量/增量磁盘传输工具 `xvirt-diskxfer` CLI、以及带快照在线迁移的基准快照对齐与切盘闭环。 | **本期完成方案与 Cairn 建单，下期实施** |

> **一期快照保护门禁**：当虚拟机存在任意活跃用户快照（`vm_snapshot.state = 'ACTIVE' AND COALESCE(created_by, '') <> 'aegis-backup'`）时，涉及存储搬迁的存储迁移与整机迁移（以及更换所属存储）在预检与执行入口统一拒绝，并返回清晰中文提示：**「当前版本暂不支持带快照的虚拟机迁移，请先删除或合并虚拟机快照后再执行迁移」**；不涉及目录与磁盘搬迁的纯共享存储计算迁移允许继续（因盘与快照链原地不动）。

---

## 2. 三种迁移模式与前置约束矩阵

### 2.1 模式总览

| 维度 | 1. 计算迁移（`compute`） | 2. 存储迁移（`storage`） | 3. 整机迁移（`full`，计算 + 存储） |
|---|---|---|---|
| **变更对象** | 仅变更运行主机（VM 目录与全部磁盘原地不动） | 主机不变，变更 VM 目录与/或虚拟磁盘所在存储池 | 同时变更主机与存储池（允许源或目标使用本地存储池） |
| **支持电源状态** | **仅运行中（`running`）**；关机/挂起/暂停状态拒绝 | **在线（`running`）+ 离线（`shutoff`/`stopped`）** | **在线（`running`）+ 离线（`shutoff`/`stopped`）** |
| **源存储前置要求** | VM 目录（所属存储）与**全部非光驱虚拟磁盘**均位于共享存储（集群 Fulmar 或 Petrel 裸卷），且目标主机均已健康挂载 | 任意生产存储池（本地 Fulmar、集群 Fulmar、Petrel 裸卷等） | 任意生产存储池（支持本地→本地、本地→共享、共享→本地、共享→共享） |
| **布局模式** | 无需选择存储 | **标准模式**（单目标池：VM 目录 + 全盘） / **高级模式**（VM 目录与每块盘分别选池） | **先选目标主机**，再选目标存储：**标准模式** / **高级模式** |
| **目标存储过滤** | —（要求与源共享存储完全交集） | **当前主机**已挂载、挂载健康（`is_accessible=1`）的 `production` 存储池 | **所选目标主机**已挂载、挂载健康（`is_accessible=1`）的 `production` 存储池 |
| **在线数据面** | QEMU QMP `migrate`（内存/CPU 实时迁移 + Fulmar 所有权交接） | QEMU QMP `blockdev-add` + `blockdev-mirror`（原生 Fulmar 驱动）+ VM 目录同步与原子切盘 | **方案一**：目标端空盘 + `-incoming` QEMU + 内置 QMP NBD 导出 → 源端 `blockdev-mirror` 写 NBD → `migrate` 迁内存 → 收敛切换 |
| **离线数据面** | 不适用（仅支持开机态） | 本地稀疏磁盘拷贝工具 + VM 目录迁移 | 按源/目挂载拓扑优选本地拷贝或跨主机 `XVXFER` 稀疏流式传输 + 跨主机 VM 目录同步 |

### 2.2 可用目标主机判定规则（`eligible_hosts`）

一台主机要成为某虚拟机的可用目标主机，须同时满足全部基础条件，以及按迁移模式区分的附加条件；不满足时接口返回 `eligible: false` 与逐项中文原因 `reasons[]`，UI 将该主机置灰并展示不可选原因。

1. **基础条件（计算迁移与整机迁移共用）**：
   - 非虚拟机当前所在主机（`host.id != vm.host_id`）；
   - 主机状态为在线且启用（`host.status = 'connected'` 且 `host.enabled = 1`），且非维护/进入维护/待机状态（`host.maintenance_state = 'normal'`）；
   - 虚拟机未绑定主机本地直通设备（PCI 直通、USB 直通、SR-IOV VF）；
   - 虚拟机光驱未挂载本地 ISO 介质（若挂有 ISO 则提示先弹出介质）；
   - 满足集群虚拟机亲和/反亲和强制规则（`cluster_rules::check_vm_target_rules`）；
   - **CPU 兼容性校验**（复用 `cpu_compat::check_vm_host_compat`）：
     - 在线迁移（`running`）：按热迁移规则校验（通用 `qemu64` 支持跨 Intel/AMD 厂商迁移；Intel/AMD 命名型号须同厂商且在目标主机 `runnable_cpu_models` 中可运行且 `phys_bits` 满足；`host-passthrough` / `host-model` 须同厂商同 `family/model/stepping` 且 KVM 特性集为子集）；
     - 离线整机迁移（`shutoff`/`stopped`）：按冷启动规则校验（`host-passthrough` / `host-model` 放行；命名型号须目标主机可运行；通用 `qemu64` 跨厂商放行）。
2. **计算迁移附加条件（必须全部满足）**：
   - 虚拟机当前处于 `running` 状态；
   - 虚拟机所属存储（VM 目录所在池）为共享存储，**且目标主机已挂载该存储池且挂载状态正常**（`host_datastore.is_accessible = 1` 且 `datastore.status` 为 `connected`/`available`/`mounted`/`online`）；
   - 虚拟机**每一块非光驱虚拟磁盘**所在的存储池均为共享存储（集群 Fulmar 或 Petrel 裸卷池），**且目标主机已挂载并处于正常挂载状态**（`host_datastore.is_accessible = 1` 且 `datastore.status` 正常）。
3. **整机迁移附加条件**：
   - 目标主机至少存在 1 个挂载状态正常的 `production` 且可作 VM 目录（`owner_capable` = Fulmar）的存储池（用于标准模式，或高级模式下当原 VM 目录在目标主机不可访问时作为新 VM 目录目标）。

### 2.3 目标存储池过滤与容量准入规则

无论标准模式还是高级模式，候选目标存储池必须全部满足：
1. **用途白名单**：`datastore.purpose = 'production'`（严禁选入 `backup` 备份池与 `cache` 缓存池）。
2. **挂载健康门禁**：目标主机（存储迁移 = 当前主机；整机迁移 = 所选目标主机）在 `host_datastore` 中存在记录且 **`is_accessible = 1`**，同时 `datastore.status` 为健康可用态（`connected` / `available` / `mounted` / `online`），且未标记删除（`delete_marked_at IS NULL`）。
3. **角色匹配规则**：
   - **VM 目录（所属存储）目标池**及**标准模式目标池**：仅允许 `owner_capable = true` 的存储池（即本地存储或集群存储，底层均为 **Fulmar**）。Petrel 裸卷存储池与 ZFS 存储池仅能存放虚拟磁盘，不可存放 VM 目录。
   - **高级模式每块虚拟磁盘的目标池**：
     - **在线迁移**：支持任意健康挂载的 Fulmar 文件型生产存储池（本地 Fulmar、集群 Fulmar，以及存量 XFS 迁出场景）。对于 Petrel 裸卷池（`vhost-user-blk` 直通模式无 QEMU 块设备层），在线迁出/迁入 Petrel 裸卷池在一期返回清晰提示（需关机走离线迁移，或保持该 Petrel 盘原地不动仅迁移其他盘与 VM 目录）。
     - **离线迁移**：支持 Fulmar ↔ Fulmar、Fulmar ↔ Petrel 裸卷、Petrel ↔ Fulmar、Petrel 池间迁移（其中 Petrel 池作为目标时，磁盘以 RAW 裸卷落入目标 Petrel 池并更新 `petrel-disks.json`）。
   - **已经不在虚拟机上的磁盘**：磁盘移除以后，快照盘还留在它原来的存储池里；恢复到较早的快照时取下的磁盘，数据也留着。它们不能单独选目标池，两种模式下都搬到迁移之后的 VM 目录所在池，并遵守下面的规则：
     - 没有人在写它们，虚拟机开着也按离线的办法逐份拷贝，先于挂着的磁盘；
     - 已经在目标 VM 目录所在池里的不动。只为搬它们做一次存储迁移是允许的，不算“没有需要迁移的内容”；
     - 源主机读不到它所在的存储池，或者那个池已经不在平台上：留在原处，写进任务结果；
     - VM 目录在 NFS 上（只有存量）放不了快照盘：目标主机还用得了原来的池就留在原处，用不了就拒绝；
     - 计算迁移不搬存储，目标主机用不了它们所在的池时拒绝，提示改用整机迁移。
4. **两档容量阈值准入（联动 `REQ-STO-035`）**：
   - 对每个目标池按待迁入该池的磁盘逻辑/实际大小汇总评估 `ds_capacity::check_allocation`：
     - 仅超过第一档（`warning`，默认 80%）：候选返回 `capacity_warning`，UI 醒目黄色风险提示但允许继续；
     - 超过第二档（`critical`，默认 90%）或剩余物理空间不足：候选返回 `disabled_reason`，UI 禁用该目标池选项，**后端强拦截拒绝**。

---

## 3. 虚拟机目录与异池同名磁盘目录规范

### 3.1 目录布局定义

```text
# 1. VM 目录（始终唯一，位于所属存储 owner_datastore 上，须为 Fulmar）
/datastore/<owner_seg>/<vm-uuid>/
├── config.xml                 # 虚拟机配置（记录各磁盘绝对路径、NVRAM 路径、CPU 型号等）
├── nvram.fd                   # UEFI 固件变量（OVMF_VARS），随 VM 目录整体迁移
├── placement.json             # 资源放置与 NUMA/绑核策略 sidecar
├── memtier.json               # 内存分层配置（启用时）
├── memtier-backing.raw        # 内存分层换出后端（启用时）
├── petrel-disks.json          # Petrel 裸卷映射清单（含 Petrel 盘时）
├── cdp.json                   # CDP 采集配置（启用时）
├── cbt/                       # 持久化/交接 CBT 位图目录
└── <disk-uuid>.raw            # 恰好落在所属存储上的虚拟磁盘文件

# 2. 异池磁盘目录（位于其他文件型存储池上，与 VM 目录同名 <vm-uuid>）
/datastore/<other_seg>/<vm-uuid>/
├── <disk-uuid-1>.raw          # 落在该存储池上的该 VM 虚拟磁盘
├── <disk-uuid-1>.raw.snap.<快照 uuid>   # 它的快照盘；磁盘移除以后只剩快照盘
└── <disk-uuid-2>.raw          # 同一 VM 在该池上的多块磁盘共用此目录
```

### 3.2 迁移中的目录创建、复用与清理规则

1. **目录创建与复用**：
   - **高级存储迁移 / 整机迁移**将磁盘 `D` 迁入目标文件型存储池 `S_dst` 时，目标文件路径统一为：
     `/datastore/<S_dst.seg>/<vm-uuid>/<basename(D)>`。和这台 VM 的其他磁盘重名时改用 `disk-<磁盘编号>.raw`，已经不在 VM 上的磁盘也算在内。目标路径不能是任何一块盘正在用的文件，否则拷贝失败回滚时会把那块盘删掉。目标位置上已经有东西的，和以前的迁移还没删完的，也一样避开。Petrel 卷名按同样的办法避开。
   - 执行前检查 `/datastore/<S_dst.seg>/<vm-uuid>`：
     - 若**不存在**：自动创建该同名目录；
     - 若**已存在**（例如该池原本就是 VM 目录，或该池上已有属于同一 VM 的其他磁盘）：**直接复用该目录**，将新迁入的虚拟磁盘放入其中，绝不破坏目录内已有磁盘或配置文件。
   - **标准模式**将 VM 目录与全部磁盘迁往同一目标池 `S_dst` 时：全部配置文件、NVRAM、以及全部文件型虚拟磁盘统一归集到 `/datastore/<S_dst.seg>/<vm-uuid>/` 目录下。
2. **路径一致性改写**：
   - 更换 VM 目录时：`config.xml` 中 `<os><nvram>` 路径同步改写为 `/datastore/<new_owner_seg>/<vm-uuid>/nvram.fd`；数据库同步更新 `vm_config.owner_datastore_uuid`、`vm_config.owner_datastore_seg`、`vm_config.nvram_path`。
   - 搬迁任意虚拟磁盘时：`config.xml` 中对应 `<disk><source file=...>` 改写为新路径（若迁往/迁出 Petrel 则同步更新 `petrel-disks.json` 与 `<disk>`；搬过去变成 raw 的 qcow2 盘，`<driver type>` 一起改）；数据库同步更新 `vm_disk.file_path`、`vm_disk.datastore_id`（及 Petrel 的 `protocol`/`source_name`/`petrel_pool_*`）。
3. **源端安全清理规则**：
   - 仅在目标端切换完成且数据库事务提交成功（`DB_FLIPPED` / `CLEANING_SOURCE`）后，才清理源端：
     - 删除已迁出的源虚拟磁盘文件（Fulmar 盘必须调 `fulmar_ctl::file_delete` 释放盘对象；Petrel 盘调 `petrel-ublk delete`）；
     - 若源磁盘原所在目录 `/datastore/<src_disk_seg>/<vm-uuid>` **不是**新的 VM 目录且检查已为空目录（无其他磁盘或配置残留），自动删除该空目录；
     - 若 VM 目录本身已更换且原所属存储与目标不同，先清理已迁出的源 VM 目录文件（`config.xml`、`nvram.fd`、`placement.json`、`memtier.json`、`petrel-disks.json` 等），确认目录内无残留磁盘后删除原 VM 目录；
     - **严禁删除共享且未变更的目录或磁盘**；迁移失败或取消时，仅精准删除本次在目标端新建的临时文件、目标磁盘与本次新建的空目录（在线迁移由 `StagedRecord` 精确记录；关机迁移见 §5.4）。

---

## 4. 在线迁移技术路线与整机在线迁移方案选型

### 4.1 整机在线迁移（无共享存储）双方案对比

对于同时迁移计算与存储的在线整机迁移，业界 QEMU/KVM 存在两种经典实现路径：

| 对比维度 | 方案一：目标端内置 NBD + 源端 `blockdev-mirror` + `migrate`（**推荐并采用**） | 方案二：磁盘块内嵌在 QEMU `migrate` 流中（`migrate blk=true`） |
|---|---|---|
| **工作机制** | 目标主机预建空盘并以 `-incoming` 启动 QEMU → QMP `nbd-server-start` + `block-export-add` 导出目标盘 → 源端 `blockdev-add`(NBD) + `blockdev-mirror` 同步磁盘 → 全盘 `READY` 后执行 `migrate` 迁内存 → `block-job-cancel` 收敛刷盘 → 停 NBD → 目标 `cont` | 在单条 `migrate` 指令中开启废弃的 `blk` / `inc` 块迁移选项，由 QEMU 迁移线程将所有块设备内容和 RAM 页混在同一条 TCP 流里传输 |
| **高级模式按盘路由** | **原生支持**：可为每块盘独立指定不同目标存储池；源目共享且不变的盘直接跳过 NBD 与镜像（零磁盘拷贝） | **不支持**：全盘一刀切搬迁，无法跳过共享盘或精细区分单盘目标 |
| **原生 Fulmar 驱动与零区跳过** | **原生支持**：目标端直连 `driver=fulmar` 写入目标 `disk` inode；源端 `blockdev-mirror` 支持 `target-is-zero: true`，自动跳过全部空洞与未写区段 | **不支持零区精细优化**，且在 QEMU 9.x/10.x/11.x 上游中旧 `migrate blk` 已被正式标记废弃/移除 |
| **失败回滚安全性** | **极高**：内存迁移期间源 VM 始终运行在本地源盘上（镜像未 pivot），任一阶段失败或取消只需撤销镜像与目标 QEMU，源 VM 业务零影响 | 传输与内存强耦合，出错后排障与断点观测能力弱 |
| **进度与带宽可观测性** | 磁盘阶段（`query-block-jobs` 按盘进度）与内存阶段（`query-migrate` 剩余脏页）彻底解耦、界面展示清晰 | 磁盘与内存进度混杂，难以单独限速与定位瓶颈 |

**结论**：正式采用**方案一**。

### 4.2 方案一完整执行时序（在线整机迁移）

```mermaid
sequenceDiagram
    participant FV as ferrovirt (编排器)
    participant SRC_L as 源主机 legatus/lictor
    participant DST_L as 目标主机 legatus/lictor
    participant SRC_Q as 源端 QEMU
    participant DST_Q as 目标端 QEMU

    Note over FV: 1. 预检（在线/CPU/目标存储挂载健康/容量/无快照）+ 写 vm_migration(kind="full", phase="PREPARING")
    FV->>SRC_L: migrate_export(allow_local_disks=true)
    SRC_L-->>FV: config.xml + nvram.fd + placement/memtier/petrel-disks + 源磁盘虚拟大小清单

    Note over FV,DST_L: 2. 目标端建目录与空盘 + 改写 config.xml 目标路径 + 拉起 -incoming QEMU
    FV->>DST_L: migrate_prepare_disks(dest_disks=[{path, size_bytes, format, provisioning}])
    DST_L-->>FV: 目标目录与 Fulmar disk inode 创建完成（记录 StagedRecord）
    FV->>DST_L: migrate_incoming(rewritten_config_xml, listen_ip, shared_owner, staged_disks)
    DST_L->>DST_Q: 启动 QEMU (-S -incoming tcp:<mig_ip>:<mig_port>)
    Note right of DST_Q: 目标盘以 BDRV_O_INACTIVE 打开

    Note over FV,DST_Q: 3. 目标端开启内置 NBD Server 并导出待迁移盘（共享不变盘不导出）
    FV->>DST_L: migrate_nbd_start(listen_host=<mig_ip>, exports=[{disk_path, export_name}])
    DST_L->>DST_Q: QMP nbd-server-start(inet <mig_ip>:<nbd_port>)
    DST_L->>DST_Q: QMP block-export-add(type=nbd, node-name=<fmt_node>, name=<exp>, writable=true)
    Note right of DST_Q: block-export-add(无 allow-inactive) 自动调用 bdrv_activate -> fulmar_activate 激活目标盘写权限
    DST_L-->>FV: nbd_port + export 映射

    Note over FV,SRC_Q: 4. 源端 blockdev-add(NBD) + blockdev-mirror 同步全部待迁移盘
    FV->>SRC_L: storage_mirror_start_nbd(disks=[{active_path, nbd_host, nbd_port, export_name, job_id}])
    SRC_L->>SRC_Q: QMP blockdev-add(driver=nbd) + blockdev-mirror(sync=full, target-is-zero=true)
    Note over SRC_Q,DST_Q: 后台流式同步已有数据并实时双写客户机增量 IO；等待全部 job ready=true
    SRC_L-->>FV: 全部磁盘进入 READY 同步态

    Note over FV,DST_Q: 5. 执行内存与 CPU 状态热迁移（mirror 保持 READY 持续同步增量写）
    FV->>SRC_L: migrate_out(dest_uri=tcp:<mig_ip>:<mig_port>)
    SRC_L->>SRC_Q: QMP migrate(uri) -> 迭代拷贝 RAM -> 停源 vCPU -> 刷脏 -> postmigrate
    SRC_L-->>FV: status=completed (源 vCPU 已停止，镜像目标 BB 由 force_allow_inactivate 安全停稳)

    Note over FV,DST_Q: 6. 优雅收敛镜像 -> 关闭目标 NBD -> 目标端恢复运行 -> 原子翻库 -> 清理源端
    FV->>SRC_L: storage_mirror_finish_nbd(jobs=[...])
    SRC_L->>SRC_Q: QMP block-job-cancel(force=false) 刷净尾部增量 -> 等待 BLOCK_JOB_COMPLETED -> blockdev-del(nbd)
    FV->>DST_L: migrate_nbd_stop()
    DST_L->>DST_Q: QMP block-export-del + nbd-server-stop
    FV->>DST_L: migrate_finish()
    DST_L->>DST_Q: 等待 incoming completed -> 导入 CBT/CDP -> QMP cont 恢复业务
    FV->>FV: 单事务翻库 (vm.host_id, owner_datastore_*, nvram_path, vm_disk.file_path & datastore_id)
    FV->>SRC_L: migrate_cleanup(delete_disks=[源已迁出盘], remove_vmdir=!shared_owner)
```

### 4.3 方案一关键工程细节与防坑保障

1. **Fulmar `BDRV_O_INACTIVE` 自动激活机制（已核对 QEMU 11.1 与 Fulmar 源码）**：
   - `-incoming` 启动的目标端 QEMU 会以 `BDRV_O_INACTIVE`（对应 `FULMAR_OPEN_INACTIVE`）打开全部块设备。
   - **不变的共享 Fulmar 盘**：不加入 `block-export-add`，保持 `FULMAR_OPEN_INACTIVE`，直到 `migrate` 完成后源端 `qemu_fulmar_inactivate` 交出所有权、目标端 `cont` 调 `fulmar_activate` 接管，严防双活写。
   - **新建的目标 Fulmar 盘**：目标端 `block-export-add`（不传 `allow-inactive`）时，QEMU `block/export/export.c:193` 自动调用 `bdrv_activate(bs)` → `qemu_fulmar_co_invalidate_cache` → `fulmar_activate(s->file)`，立即放开目标新建盘的写权限供 NBD 接收数据。
2. **源端 `migrate` 完成后优雅收口镜像（已核对 QEMU `block/mirror.c:2025` 与 `iotest 194`）**：
   - `mirror_start_job` 为 mirror 目标设置了 `blk_set_force_allow_inactivate(s->target)`，确保 `migrate` 切入 `postmigrate` 时不会因 NBD 目标阻塞 `bdrv_inactivate_all()`。
   - 必须使用 **`block-job-cancel`（`force: false`）** 而非 `block-job-complete`：既能把停机前最后一批写入刷净到目标 NBD，又保证在 `migrate` 失败/取消时源 VM 仍稳稳跑在本地源盘上（未 pivot 到远端 NBD）。
   - 必须先确认源端所有 `block-job-cancel` 均收到终态事件并 `blockdev-del` 断开 NBD 连接，再调用目标端 `block-export-del` + `nbd-server-stop`，最后才执行目标端 `migrate_finish`（`cont`）。
3. **同主机在线存储迁移同步升级为原生 Fulmar `blockdev-mirror`**：
   - 当目标路径落在 Fulmar 数据存储上时，`lictor` `storage_mirror_start` 先确保目标目录 `/datastore/<dest_seg>/<vm-uuid>` 存在并调用 `fulmar::file_create(..., kind="disk", thick=...)` 预建原生 Fulmar 盘对象，再以 `blockdev-add`（`driver="fulmar"` + `driver="raw"`）与 `blockdev-mirror`（`target-is-zero: true`、`unmap: !thick`）启动镜像，同时在 `verify_active_switched` 中统一用 `cbt::normalize_block_node_filename` 归一化 `fulmar:`/`json:` 路径。切盘完成后 QEMU 继续走零 FUSE 的原生 Fulmar 块驱动，并同时落地 `drive-mirror-sparse-thick-design.md` 的厚/薄盘零区跳过优化。
4. **在线存储迁移更换 VM 目录（`owner_move`）**：
   - 同步搬迁 `config.xml`、`nvram.fd`、`placement.json`、`memtier.json`、`petrel-disks.json`（及更新 `config.xml` 中 `<nvram>` 与已迁移磁盘 `<source>` 路径），更新 `lictor` 运行时 `config_path` / `vm_datastore` 指向新所属存储（避免后续在线操作继续回写旧 `config.xml`），并在 DB 事务提交后清理源 VM 目录旧文件与空目录。
   - UEFI 变量文件 `nvram.fd` 由 QEMU 一直开着，光拷一份过去、删掉旧的，此后客户机改的启动项会丢。所以全部磁盘切完后，`update_vm_owner_path` 再用 `drive-mirror` 把它切到新目录（lictor `nvram_move.rs`）。没切成的（包括主机版本太旧），迁移照样算完成，旧文件留下不删，任务结果里说明下次开机用的是迁移时的那一份（ferrovirt `vm_owner_switch.rs`）。2026-12-24 写成，没有在真 QEMU 上试过。
   - **拷贝时限按磁盘容量算**：每秒 20 MiB，最少 2 小时，最多接近 7 天（ferrovirt `copy_time.rs`），在线、关机迁移和 Petrel 卷换池都一样。时限只防卡死，到了由平台让主机停下；主机自己的上限是 7 天。原来固定 1～2 小时，几 TiB 的盘迁不完。
5. **在线迁移的故障回滚与持久化日志（`vm_migration`）**，关机迁移见 §5.4：
   - `vm_migration.kind` 扩展支持 `"full"`，阶段依次为：`PREPARING` → `STAGING_DEST` → `NBD_MIRRORING` → `TRANSFERRING` → `FINISHING` → `DB_FLIPPING` → `CLEANING_SOURCE` → `COMPLETED`。
   - 任一阶段在 `FINISHING` 之前失败或被用户取消：先取消源端镜像并 `blockdev-del`，再停止目标 NBD、中止目标 QEMU、按 `StagedRecord` 精准清理目标端新建磁盘与空目录，源 VM 全程保持原样运行。

---

## 5. 离线存储/整机迁移与跨主机磁盘传输工具设计

### 5.1 传输主机选择优化（Smart Transfer-Host Selection）

执行离线迁移（存储迁移或整机迁移）搬迁磁盘 `D`（源池 `S_src` → 目标池 `S_dst`）时，不再僵化地假设“必须经网络从源主机推到目标主机”，而是由 `ferrovirt` 根据数据库 `host_datastore`（过滤 `is_accessible = 1` 且对应主机在线非维护）的挂载交集自动决策最优执行路径：

| 优先级 | 挂载拓扑条件 | 选定执行方式 | 收益 |
|---|---|---|---|
| **P1** | **源主机**同时健康挂载 `S_src` 与 `S_dst`（含同主机存储迁移，以及整机迁移中源主机也挂了目标共享池） | 在**源主机**执行本地稀疏拷贝 `disk_copy_local` | 零跨主机网络流量，本地直读直写 |
| **P2** | **目标主机**同时健康挂载 `S_src` 与 `S_dst`（如源在共享池、目标在目标主机本地池或另一共享池） | 在**目标主机**执行本地稀疏拷贝 `disk_copy_local` | 零跨主机网络流量，数据直接落目标盘 |
| **P3** | `S_src` 与 `S_dst` 均为共享存储池（或 Petrel），源/目两机未同时挂载，但集群内存在第三台在线健康主机 `H_mid` 同时挂载两者 | 委派 `H_mid` 执行本地稀疏拷贝 `disk_copy_local` | 避开跨网中转，分担业务节点 IO |
| **P4** | `S_src` 与 `S_dst` 挂载集合完全不相交（如主机 A 本地 Fulmar → 主机 B 本地 Fulmar） | 源主机（或挂载 `S_src` 的在线主机）→ 目标主机执行**跨主机稀疏流式传输 `XVXFER`** | 仅经网络传输已分配非零数据区段，较全量密集拷贝提速 5–20× |

> **共享盘跳过优化**：在整机迁移（在线或离线）中，若某块盘的目标存储池与当前所在存储池相同（且该池为共享池并已健康挂载到目标主机），则该盘被标记为 `unchanged_shared`，**完全跳过磁盘拷贝与 NBD 镜像**。

### 5.2 统一稀疏传输协议 `XVXFER v1` 与跨主机传输能力

在 `legatus` 中实现统一的稀疏磁盘拷贝与跨主机流式传输引擎（同时预留独立 CLI `xvirt-diskxfer` 入口，随 `xvirt-legatus` 一同交付，复用 `modules/backup/sparse.rs` 的 Fulmar `file-fiemap` / `SEEK_DATA` 与 `petrel-ublk` 原语）：

#### 5.2.1 传输通道与安全鉴权
- 复用并扩展 `legatus` 内置文件传输 HTTP 服务（默认端口 `:5557`，可按 `migration_network` 指定目标监听地址连接）：
  - 新增 `PUT /sparse-upload?token=<one_time_token>` 稀疏帧接收端点。
  - Token 由目标主机 `disk_transfer_prepare_recv` 经 ZMQ 签发：32 字节安全随机数、单次消费、严格绑定目标路径（校验 `/datastore/<seg>/<vm-uuid>/<disk>` 或目标 Petrel 卷）、超时自动过期（默认 3600s）、自动清理 `.part` 半成品。
- 源主机通过 `disk_transfer_send` 主动向目标主机 `http://<dest_mig_ip>:5557/sparse-upload?token=<tok>` 发起流式推送（无外部工具依赖，支持 `CancellationToken` 实时中断与任务进度上报）。

#### 5.2.2 `XVXFER v1` 线缆帧格式（同时面向一期全量与二期增量）

```text
+-----------------------------------------------------------------------+
| Stream Header (32 bytes, little-endian)                               |
|   magic[8]        = "XVXFER\x01\x00"                                  |
|   flags: u32      = bit0: FULL(0)/DELTA(1), bit1: THICK(1)            |
|   reserved: u32   = 0                                                 |
|   virtual_size: u64                                                   |
|   chunk_size: u32 = 4194304 (4 MiB)                                   |
|   header_crc32c: u32                                                  |
+-----------------------------------------------------------------------+
| Repeated Frames (0..N):                                               |
|   frame_type: u8  = 0x01 DATA | 0x02 ZERO_PUNCH | 0xFF EOF            |
|   flags: u8       = 0                                                 |
|   reserved: u16   = 0                                                 |
|   offset: u64                                                         |
|   length: u64                                                         |
|   payload_crc32c: u32  (0 for ZERO_PUNCH / EOF)                       |
|   payload[length]      (present only when frame_type == DATA)         |
+-----------------------------------------------------------------------+
| EOF Frame (frame_type == 0xFF):                                       |
|   offset = total_data_bytes_sent                                      |
|   length = total_zero_punched_bytes                                   |
|   payload = 32-byte SHA-256 of stream frame sequence                  |
+-----------------------------------------------------------------------+
```

- **一期全量传输（`flags.DELTA = 0`）**：
  - 发送端按源存储类型枚举已分配区段：Fulmar 调 `file-fiemap`（跳过 `unwritten`/`zero`/`!physical`）；普通文件系统用 `SEEK_DATA`/`SEEK_HOLE`；Petrel 盘经 `serve_ublk` 分片读出并按 8 字节步长跳过全零 4 MiB 块。只将非零数据分片封装为 `DATA` 帧发送。
  - 接收端创建目标同名目录 `/datastore/<dest_seg>/<vm-uuid>`；若目标为 Fulmar，先 `fulmar_ctl::file_create(..., ".xvxfer.<tok>.part", virtual_size, "disk", Some(thick))` 预建原生盘对象（若为普通文件则 `set_len(virtual_size)`；若为 Petrel 则 `petrel-ublk create` + `serve_ublk`），按帧校验 CRC32C 并 `pwrite_all` 至精确 `offset`，收到 `EOF` 核验后 `fsync` 并原子重命名（Fulmar/FS）为最终磁盘文件名；中断或校验失败时立即删除 `.part` 临时对象。
- **二期增量传输（`flags.DELTA = 1`）**：
  - 目标端已通过 `reflink` 克隆父快照生成临时子快照；发送端仅提取 `.xvdiff` 中的脏区段——非零区段发 `DATA` 帧，已归零/打洞区段发 `ZERO_PUNCH` 帧（接收端调 `FALLOC_FL_PUNCH_HOLE` 或写零覆写旧数据）。**无需修改协议版本即可直接承接二期增量迁移！**

### 5.3 跨主机离线 VM 目录同步

新增 `legatus` 离线目录打包/解包原语（复用现有 `safe_datastore_file` 路径校验，不依赖 `lictor` 运行态）：
- **`vm_dir_export_bundle`**：打包源 VM 目录中的核心元数据文件（`config.xml`、`nvram.fd`、`placement.json`、`memtier.json`、`petrel-disks.json`、`cdp.json`，每项 base64 + 大小校验），返回给 `ferrovirt`。
- **`vm_dir_import_bundle`**：在目标主机创建 `/datastore/<dest_owner_seg>/<vm-uuid>/`（验证已挂载），按 `ferrovirt` 计算的新 `owner_datastore` 路径与新磁盘路径映射重写 `config.xml` 中的 `<nvram>` 与 `<disk><source>`，`raw_disks` 里列出的磁盘把格式改成 raw，原子写入所有元数据文件（含 `nvram.fd` `0600` 权限），并返回创建的路径列表用于失败回滚。
- **`vm_path_cleanup`**：迁移落库后精准删除已迁出的源磁盘（Fulmar 走 `fulmar_ctl::file_delete`，Petrel 走 `petrel-ublk delete`）、清理源 VM 目录旧元数据，并尝试删除已为空的源 `<vm-uuid>` 目录（非空绝不误删）。已经不在的跳过，可以重复做。
- **`vm_path_probe`**：只读，返回给出的磁盘文件和 Petrel 卷里已经存在的那些。

### 5.4 关机迁移中断以后怎么收尾

关机迁移时没有人写磁盘；改数据库（磁盘位置、虚拟机目录、所在主机）和把迁移日志的阶段改成 `CLEANING_SOURCE` 在同一个事务里。所以不管断在哪一步，**用哪一份磁盘以平台数据库为准**：

- 没改，就是没迁成：虚拟机原封不动，新拷出来的一份没用了；
- 改了，就是迁成了：虚拟机用新的一份，原来的一份没用了。

平台不用到主机上去探测，也不用人来判断。正常做完、中途出错、取消、平台重启以后接着做，都走同一段收尾代码（ferrovirt `vm_offline_settle`），做到哪一步都可以再来一次。平台重启以后由定期对账接着做。

| 日志阶段 | 做到哪了 | 怎么收尾 | 开机和再次迁移 |
|---|---|---|---|
| `PREPARING` | 还没动手 | 没有要收拾的 | 拦着，马上就结束 |
| `TRANSFERRING` | 在拷贝，虚拟机目录没动过 | 停掉拷贝，删掉新的一份 | 一开始收尾就放开 |
| `DB_FLIPPING` | 可能已经改写了虚拟机目录里的文件 | 停掉拷贝，把文件改回去，删掉新的一份 | 文件改回去以后放开 |
| `CLEANING_SOURCE` | 数据库已经改了 | 做完改数据库之后的几步（高可用、CDP、备份变更点、重写配置），删掉原来的一份 | 这几步做完以后放开 |
| `LEFT_ON_TARGET`、`LEFT_ON_SOURCE` | 虚拟机已经能用，只剩没用的一份还没删 | 接着删，主机没连上就等 | 不拦 |
| `FAILED`、`COMPLETED` | 收完了 | | 不拦 |

几条规则：

1. **动手之前就把清单算好**。要写什么、最后要删什么，包括 Petrel 卷、快照盘和虚拟机目录里的文件，开始拷贝之前全部写进日志。拷到哪一步都按这份清单收拾，没拷到的删的时候跳过。
2. **只删这次写出来的**。动手之前让目标主机看一遍计划写入的位置（`vm_path_probe`），已经有东西的换个名字；拷贝也不覆盖已有的磁盘文件和卷。
3. **先停拷贝再删**。平台重启以后，主机上的拷贝还会接着做。先停掉这个任务在各台主机上的操作和接收（`sys.tasks.stop`、`snap_session_cleanup`），没停下就不删，下一轮再来。请第三台主机代拷的（§5.1 的 P3），那台主机也在动手之前记进日志。
4. **删之前照数据库再核对一遍**，现在用着的留下。主机可能过了很久才连上，这期间虚拟机可能又迁移过，那个文件也可能又当已有磁盘挂了上来。两台主机的本地存储池可以同名，按存储池编号认，不能只看路径。
5. **`petrel-disks.json` 没改回去不能开机**。开机时下发配置只会往里添，不会拿掉，留着没用的卷会多挂一块盘。
6. **没删完的名字不再分给新磁盘**。虚拟机目录里的 `config.xml` 等文件名是固定的，没法避开：上次迁移留在某个存储池里的虚拟机目录还没删掉时，不能把虚拟机目录再搬到那个存储池，等主机连上、清理完就可以了。
7. 原来的主机连不上时，换一台也挂着这些存储池的主机来删。主机已经从平台上移除、别的主机又够不着的，留在那里，记一条日志。

`POST /api/vcenter/vm/{vm}/migration-journal/resolve` 对关机迁移只是让平台马上收一次尾；`strategy` 给了 `commit_dest` 或 `keep_source`、和数据库对不上的拒绝，那一份可能不完整，或者已经删了一部分。

**旧版本平台留下的日志**没有记下 Petrel 卷，也没有记下改写之前的文件，中断以后停在 `NEEDS_MANUAL`，虚拟机开不了机。升级以后平台照数据库把虚拟机目录里的配置理一遍，虚拟机就能开机；日志里写明了的文件照样清理，说不清的 Petrel 卷不删，平台日志里会列出来，下次迁移避开它们的名字。更早的关机整机迁移日志分不出是不是在线的，还要人工核查。

**在线存储迁移**只切换了一部分磁盘，或者平台中途重启，也会在两边多出没用的文件，用同一套办法清理（ferrovirt `vm_online_leftover.rs`，2026-12-24 写成，没有上过真机）：

- 两边各有哪些东西，拷贝开始之前就记进迁移日志。先确认虚拟机实际用的是哪些盘、改好数据库，再把日志转成 `LEFT_ON_TARGET`（一块都没切换）或 `LEFT_ON_SOURCE`（切换了一部分或全部），由上面的收尾接着删，不拦开机，也不拦下一次迁移。
- 删之前除了照数据库核对，还要看运行中的虚拟机打开着哪些文件，打开着的一律留下；问不到就等。
- 只切换了一部分时，虚拟机目录留在原处，目录里 `snapshots/*.json` 记的磁盘位置照数据库改回来。
- 平台重启后补写数据库时，快照盘的后端、格式和类型跟着一起改。原来只改路径，换到另一种存储池以后恢复快照会用错方法。
- 旧版本平台留下的日志没有记下两边的东西，只收口，不清理。

平台和主机要一起升级：主机上的 `legatus` 不认识 `sys.tasks.stop` 时，平台没法确认拷贝停了，没用的一份留到主机升级以后再删。

---

## 6. 带快照链的虚拟机迁移方案设计（二期独立专章）

> 本章明确带快照链的虚拟机迁移技术方案（涵盖同主机存储迁移与跨主机整机迁移、离线与在线场景），并同步在 Cairn 登记为正式需求与待办工作项；一期先用严格门禁保护有快照的 VM，二期按本章方案平滑演进。

### 6.1 问题根因与设计目标
1. FerroStack 生产盘以 **Fulmar RAW + `reflink`（写时复制）快照** 及 **Petrel 卷快照** 为主。与传统外部增量 `qcow2` backing chain 不同，Fulmar 每个快照文件逻辑上都是完整的 RAW 磁盘视图，但在底层块池通过 CoW 共享未修改的物理 extent。
2. 现有 `xvirt-blockdiff` 依赖 Linux 内核 `ioctl(FS_IOC_FIEMAP)`，仅适用于 XFS/OCFS2 等内核文件系统，**无法在 Fulmar 用户态文件系统上工作，也不支持跨主机传输**。
3. 目标：迁移包含任意线性链或分支树的快照虚拟机时，**完整保留全部快照节点与父子关系**、**不发生空间膨胀**（只传输一份根全量 + 每个子节点相对父节点的增量差异）、**支持同主机与跨主机**、**支持离线与在线**。

### 6.2 Fulmar 快照树块级差异提取（`fulmar-diff`）
- Fulmar 控制口已具备 `file-fiemap` JSON 接口，返回每个逻辑区段的 `(logical, physical, length, shared, unwritten, zero)`。
- 算法 `compute_fiemap_diff(parent_extents, child_extents, virtual_size) -> Vec<DiffRange>`：
  1. 将父、子两文件的 extent 列表分别规范化为覆盖 `[0, virtual_size)` 的有序不重叠区间（洞/unwritten/zero 记 `phys = None`，数据区记 `phys = Some(p_start + delta)`）。
  2. 双指针归并扫描所有断点区间 `[a, b)`：
     - 若父与子均为 `None`（均为空洞/零）：跳过；
     - 若父与子均为 `Some` 且物理起始地址完全相等（`parent_phys(a) == child_phys(a)`，即仍共享同一 CoW 物理块）：跳过；
     - 其余任意情况（子有新物理块、或父有数据而子变成空洞/零）：记录为脏区间 `DiffRange { offset: a, len: b - a, kind: Data | Zero }`。
  3. 合并相邻同类型脏区间，输出标准 `.xvdiff`（或直接喂给 `XVXFER DELTA` 发送流）。
- Petrel 卷快照复用 `petrel-snapdiff` 输出相同差异区间列表。

### 6.3 目标端同构快照树重建（离线同机 & 跨主机）

设某磁盘存在快照树 `T`（节点集合含全部历史快照及当前活动盘 `ACTIVE`，按拓扑序 `parent` 先于 `child` 排列）：
1. **根节点 `S_root`**：
   - 同主机：调用本地稀疏全量拷贝写入目标临时文件 `.mig-<id>.tmp`，`fsync` 后原子落位为 `D_root`（Fulmar `disk` inode 或 Petrel 卷）。
   - 跨主机：通过 `XVXFER FULL` 流式传输至目标主机落位 `D_root`。
2. **每个子节点 `S_child`（父节点为 `S_parent`，目标端对应已落位 `D_parent`）**：
   - 在目标端执行 O(1) 克隆：
     - Fulmar 目标：`fulmar_ctl::reflink(dest_seg, D_parent, D_child_tmp)`；
     - Petrel 目标：在 `D_parent` 上拍出快照后 `petrel-ublk clone`（或原地应用差异后逐层打快照）。
   - 在源端计算 `diff = compute_fiemap_diff(S_parent, S_child)`（Petrel 用 `petrel-snapdiff`）：
     - 同主机：直接将 `S_child` 中 `diff` 的 `Data` 区段 `pread/pwrite` 到 `D_child_tmp`，`Zero` 区段打洞/写零；
     - 跨主机：源端将 `diff` 封装为 **`XVXFER DELTA`** 帧推送至目标主机应用到 `D_child_tmp`。
   - `fsync` + 原子重命名为 `D_child`；可选开启按节点 SHA-256 抽样/全量校验（`verify: true`）。
3. **跨异构存储池（Fulmar ↔ Petrel）**：
   - Fulmar → Petrel：根全量写入 Petrel 卷并拍快照，每个子节点应用增量后拍对应 Petrel 卷快照（分支树按 `clone` 分叉）。
   - Petrel → Fulmar：根全量写出 Fulmar `disk` 文件，每个子节点在 Fulmar 上 `reflink` 父文件后应用 `petrel-snapdiff` 增量。
4. **内存快照与元数据随 VM 目录迁移**：
   - `snapshots/<snap>.json`、`snapshots/<snap>.memory` / `.state` / `.memtier.raw` 随 VM 目录经本地稀疏拷贝或 `XVXFER FULL` 同步到新所属存储的 `/datastore/<new_owner_seg>/<vm-uuid>/snapshots/`，单事务重写 `vm_snapshot.{config_file_path, memory_file_path, memtier_artifacts}` 与 `vm_snapshot_disk.{active_disk_path, snapshot_artifact_path}`。

### 6.4 带快照的在线迁移（同主机与跨主机）
1. **阶段 A（搬迁只读历史子树）**：所有历史快照均为只读静止文件，在虚拟机正常运行时后台按 §6.3（本地或跨主机 `XVXFER`）先行重建至目标存储池。
2. **阶段 B（活动盘镜像同步）**：对当前活动叶盘启动 `blockdev-mirror`（同主机原生 Fulmar 目标；跨主机经目标 QEMU 内置 NBD 导出）。
3. **阶段 C（基准对齐与最终切换）**：
   - 同主机：历史快照已指向最终父节点，活动盘 `READY` 后在临界区暂停切盘（`storage_mirror_complete_all`），改写 `config.xml` 与 DB（活动盘 + 全部历史快照路径）。
   - 跨主机：活动盘 `READY` 后执行 `migrate` 迁内存、优雅收敛 NBD 镜像并停止 NBD、目标 `cont`，随后单事务翻库更新主机、VM 目录、活动盘与全部快照路径并清理源端。

### 6.5 独立磁盘传输工具 `xvirt-diskxfer` CLI 规格（二期产品化）
将 `legatus` 内置传输核心同步封装为独立 Rust CLI 二进制 `/usr/local/bin/xvirt-diskxfer`：
- `xvirt-diskxfer copy --src <path|petrel://...> --dst <path|petrel://...> [--thick] [--verify]`
- `xvirt-diskxfer diff --old <path> --new <path> --out <diff.xvdiff>`（支持 Fulmar `file-fiemap` / 内核 `FIEMAP` / Petrel）
- `xvirt-diskxfer send --src <path> [--base <parent_path>] --url <http://host:5557/sparse-upload?token=...>`
- `xvirt-diskxfer recv --dst <path> [--base <parent_path>] --listen <addr:port> --token <tok>`
- `xvirt-diskxfer tree-migrate --spec <tree.json> [--remote <host:port>] [--verify]`

---

## 7. API 契约、任务锁与前端向导设计

### 7.1 `GET /api/vcenter/vm/{vm}/migrate/options`

查询参数（向后兼容）：
- `mode`（可选）：`compute` | `storage` | `full`（省略时返回全量信息，兼容老调用方）
- `dest_host`（可选）：目标主机 UUID（选定目标主机后，返回该主机挂载健康的目标存储池及每块盘的可选目标列表）

核心返回结构：
```json
{
  "vm": "<vm-uuid>",
  "power_state": "running | shutoff",
  "has_snapshots": false,
  "snapshot_count": 0,
  "src_host": { "uuid": "...", "name": "xvirt-node1" },
  "modes": {
    "compute": { "supported": true, "reasons": [] },
    "storage": { "supported": true, "reasons": [] },
    "full":    { "supported": true, "reasons": [] }
  },
  "eligible_hosts": [
    {
      "uuid": "...",
      "name": "xvirt-node2",
      "ip": "192.168.30.168",
      "cluster_id": 1,
      "cluster_name": "default-cluster",
      "status": "connected",
      "cpu_vendor": "GenuineIntel",
      "cpu_model": "Intel(R) Xeon(R) ...",
      "vm_count": 2,
      "compute_eligible": true,
      "compute_reasons": [],
      "full_eligible": true,
      "full_reasons": []
    }
  ],
  "owner": {
    "uuid": "...",
    "name": "fulmar-san",
    "type": "fulmar",
    "segment": "...",
    "shared": true,
    "shared_on_dest": true
  },
  "owner_required": false,
  "owner_candidates": [
    {
      "uuid": "...",
      "name": "local-pool",
      "type": "fulmar",
      "purpose": "production",
      "segment": "...",
      "shared": false,
      "current": false,
      "accessible": true,
      "free_bytes": 123456789,
      "total_bytes": 500000000,
      "used_pct": 12.5,
      "capacity_warning": null,
      "disabled": null
    }
  ],
  "disks": [
    {
      "id": 10,
      "alias": "virtio-disk0",
      "target_dev": "vda",
      "size_bytes": 21474836480,
      "backend": "file | petrel",
      "shared": false,
      "shared_on_dest": false,
      "current": { "uuid": "...", "name": "local-pool", "type": "fulmar", "segment": "..." },
      "candidates": [
        {
          "uuid": "...",
          "name": "fulmar-san",
          "type": "fulmar",
          "purpose": "production",
          "segment": "...",
          "shared": true,
          "current": false,
          "accessible": true,
          "capacity_warning": null,
          "disabled": null
        }
      ],
      "note": null
    }
  ]
}
```

### 7.2 `POST /api/vcenter/vm/{vm}/migrate`

请求体（完全向后兼容老客户端，新增显式字段）：
```json
{
  "mode": "compute | storage | full",
  "layout": "standard | advanced",
  "dest_host": "<host-uuid-or-name-or-ip>",
  "target_datastore": "<datastore-uuid>",
  "owner_datastore": "<datastore-uuid>",
  "disks": [
    { "disk": "vda | <id> | <alias>", "datastore": "<datastore-uuid>" }
  ],
  "online": true,
  "migration_network": "management | 10.10.0.0/24"
}
```
- **推断兼容规则**（当调用方未显式传 `mode`）：
  - 仅传 `dest_host`（无 `target_datastore` / `dest_datastore` / `disks`）：按 `compute` 处理（运行中 VM；如关机态带旧 `force_confirm_powered_off` 参数可兼容 D-17 改挂或提示使用整机迁移）；
  - 不传 `dest_host`：按 `storage` 处理（`target_datastore` 或 `dest_datastore` 走标准模式；`disks` / `owner_datastore` 走高级模式）；
  - 同时传 `dest_host` 与（`target_datastore` / `dest_datastore` / `disks` / `owner_datastore`）：按 `full` 整机迁移处理！
- **任务锁与并发配额**：
  - `compute`：独占 `vm` 锁，共享源/目标 `host`、`cluster`、各关联 `datastore` 锁；占用 `live_migrate_out` / `live_migrate_in` / `live_migrate_cluster` 配额。
  - `storage`：独占 `vm` 锁，共享所在 `host`、全部源/目标 `datastore` 锁；占用 `storage_migrate` 配额。
  - `full`：独占 `vm` 锁，共享源/目标 `host`、`cluster`、全部源/目标 `datastore` 锁；在线同时占用 live migrate + `storage_migrate` 配额，离线占用 `storage_migrate` 配额。

### 7.3 前端三模式迁移向导（`MigrateVMWizard`）

1. **Step 1 — 选择迁移类型**：
   - **计算迁移**：仅变更运行主机（要求虚拟机处于开机状态，且 VM 目录与所有磁盘均在共享存储上）；不满足时置灰并内联显示后端返回的精确禁用原因。
   - **存储迁移**：主机不变，迁移虚拟机目录与/或虚拟磁盘（支持在线与离线；支持标准模式与高级模式）。
   - **整机迁移（计算 + 存储）**：同时迁移主机与存储（支持在线与离线，支持本地存储迁移到另一主机的本地或共享存储；支持标准模式与高级模式）。
2. **Step 2 — 选择目标主机**（仅 `compute` 与 `full` 展示）：
   - 展示所有其他主机，带在线状态、CPU 兼容性、共享存储满足度标签；不可用主机置灰禁选并展示具体原因（如「主机离线」「CPU 型号不兼容」「未挂载共享存储池 xxx」）；下方保留迁移网络选择器（集群默认 / 管理网络 / 自定义 CIDR）。
3. **Step 3 — 选择目标存储**（`storage` 与 `full` 展示；`compute` 跳过）：
   - 顶部提供 **标准模式 / 高级模式** 切换开关：
     - **标准模式**：单选 1 个目标存储池（仅列出目标主机已挂载且挂载状态正常的 `production` Fulmar 池，附带容量条/剩余空间与第一/二档阈值提示），一键迁移 VM 目录 + 全部虚拟磁盘。
     - **高级模式**：上方选择 **VM 目录（所属存储）** 目标池（仅 `owner_capable` Fulmar 池，展示当前所属存储及是否跨主机必选）；下方表格逐行展示每块虚拟磁盘（设备名、容量、当前存储池、目标存储池下拉框），支持将 VM 目录与各磁盘分别迁到不同存储池（未选则保持原池；若整机迁移时该盘原在源主机本地池，则强制要求选择目标主机上的存储池）。
     - 已经不在虚拟机上的磁盘（`migrate/options` 返回的 `removed_disks`）也列出来，写明在哪些快照里、这次搬到哪里或者为什么留在原处，没有存储池可选。
4. **Step 4 — 确认摘要并提交**：
   - 完整展示迁移模式、在线/离线方式、源/目标主机、迁移网络、布局模式、VM 目录目标、逐盘目标存储，以及预估执行策略提示（本地直拷 / 跨主机稀疏传输 / NBD 在线镜像），确认后创建异步任务并在底部任务栏实时追踪进度。

---

## 8. 需求与待办映射（Cairn 跟踪）

| 需求 / 待办 | 定位 | 本期状态 |
|---|---|---|
| `REQ-CLU-012`（共享存储计算在线迁移） | 一期：计算迁移（仅开机态、在线/CPU/挂载健康门禁） | 本期完善并验证 |
| `REQ-CLU-020`（存储在线迁移） | 一期：同主机在线/离线存储迁移（标准 + 高级，原生 Fulmar `blockdev-mirror`） | 建议纳入 1.0，本期实现并验证 |
| `REQ-CLU-013`（无共享存储在线迁移 / 整机迁移） | 一期：整机迁移在线（方案一 NBD+mirror+migrate）与离线（跨主机稀疏传输） | 建议纳入 1.0，本期实现并验证 |
| `REQ-CLU-019`（离线迁移） | 一期：离线存储迁移与离线整机迁移（含 `XVXFER` 与传输主机优选） | 本期实现并验证 |
| `REQ-CLU-030`（迁移高级选项：按盘选存储与 VM 目录） | 一期：标准/高级模式 + 异池同名目录自动创建/复用/清理 | 本期实现并验证 |
| `REQ-STO-029`（跨存储/跨主机带快照链迁移） | 二期：Fulmar `file-fiemap` 差异提取 + `reflink` 同构重建 + 在线带快照迁移 | 本期完成方案设计、修订需求与登记待办工作项 |
| 新增待办：独立跨主机全量/增量磁盘传输工具 `xvirt-diskxfer` | 二期：独立 CLI、增量快照节点跨主机传输与断点续传 | 本期在 Cairn 登记为待办工作项 |

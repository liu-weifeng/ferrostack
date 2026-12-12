# 虚拟机备份体系设计

> 版本：v0.3（2026-12-12）。v0.3 正式定稿：**① 备份前置门禁**（仅存在健康可用的共享 Fulmar 备份存储池时允许创建备份，严禁再用生产池 VM 快照冒充备份）；**② 双位图事务轮转协议**（§4：切点先增新位图 `B_new` 再导出老位图 `B_old` 且双位图并存记脏，备份成功删老留新、失败删新留老不退全量，无论成败均清理临时 reflink 快照，补齐 RAW 盘关机多图持久化、离线备份、热迁移与 Petrel 盘对称双快照方案）；**③ 显式全量/增量与已分配块提取**（首次或手动全量从临时快照提取已分配已写数据生成全量 RAW，增量先 reflink 上一备份盘再写差异）；**④ 已删除源机完整恢复为新机**。v0.2（2026-12-11）统一 CDP 与备份 RAW 点链。v0.1（2026-12-01）初稿。
> 范围：ferrovirt（备份编排、备份池门禁、备份记录、恢复、删除）、lictor（在线双位图增/导/删、关机多图持久化与开机导入、临时 reflink 快照）、legatus（全量已分配块提取、按位图增量写备份池、reflink 克隆、离线备份、恢复拷贝）、cdp（CDP 日志搬运/精简/合并）、xvirt-client（备份树、全量/增量触发、恢复为新机向导）。
> 关联：[存储池按用途分类设计](storage-pool-design.md)（v0.3）、[管理中心备份与 CDP 界面设计](vm-backup-cdp-ui-design.md)、`xvirt-architecture.md` §8.2（VM 目录与快照）、§11.1（CBT 与备份）、§14.2（CDP）、`cdp/docs/log-engine.md`、[任务并发控制](task-concurrency-control.md)、[后台 IO 限速](io-rate-limit-design.md)。

## 0. 备份体系的组成

虚拟机的数据保护由三部分组成，粒度从粗到细：

| | 快照 | 备份 | CDP |
|---|---|---|---|
| 存在哪 | **生产存储池**（源 VM 目录 / 源卷旁） | **共享备份存储池**（与生产存储隔离，严禁裸 Petrel 池） | 先写本机**缓存存储池**，再搬运到**共享备份存储池** |
| 粒度 | 手动或定时的时间点 | 手动或按计划的时间点（小时、天级） | 每一次写（秒级任意时间点） |
| 防什么 | 误操作、升级前留回退点 | 生产存储损坏、虚拟机被删除 | 两次备份之间的数据丢失（勒索、误删） |
| 虚拟机删除后 | 跟着删除 | **完整保留，可恢复为新机** | 已搬到备份存储池的部分**完整保留，可恢复为新机** |
| 恢复方式 | 回滚原虚拟机 | 恢复到原虚拟机或恢复为新虚拟机 | 选时间点，恢复到原虚拟机或恢复为新虚拟机 |

可以把 CDP 看成更细粒度的备份：普通备份与 CDP 在备份存储池上**共用同一条备份链与目录结构**，区别仅在于 CDP 链额外包含两个 RAW 点之间的 IO 日志文件，任意时间点 = 前一个 RAW 点 + 到该时刻为止的 IO 日志。

## 1. 术语与前置门禁

- **备份存储池**：`purpose='backup'` 的共享 Fulmar 集群存储池（详见 [存储池按用途分类设计](storage-pool-design.md) §3）。**只有存在至少一个健康可用的备份存储池时，才能创建备份、绑定定时备份策略或开启 CDP**；无可用备份存储池时后端直接拒绝，绝不允许退化为生产存储池上的普通 VM 快照。
- **备份点**：一台虚拟机在某个时刻的一次独立备份，包含所有非 CD-ROM 磁盘的完整稀疏 RAW 文件、虚拟机完整配置副本（`config.xml`、`vm_config.json`、`nvram.fd`）与元数据（`backup.json`）。
- **备份链**：同一台虚拟机在同一个备份存储池上的全部备份点与（若有）CDP 日志，按时间排列。链的第一个节点必为全量 RAW 盘。
- **全量备份**：创建第一次备份、用户显式选择“创建全量备份”（`mode='full'`）、或位图/上个备份点失效时执行。从本次创建的临时快照中提取所有**已分配且已写过数据的区域**，在备份存储池生成全新的稀疏 RAW 文件。
- **增量备份**：先在备份存储池上对上一个 `complete` 备份点的 RAW 文件执行 O(1) `reflink` 得到新文件，再按导出的变化位图（或 Petrel `snapdiff`）从临时快照提取差异数据覆盖写入新文件。

## 2. 基本原则

1. **备份与生产虚拟机生命周期完全解耦**：备份点落盘在共享备份存储池，并持久化完整配置副本；源虚拟机删除后，备份点状态保持 `complete`，照常可恢复为新虚拟机、可文件级浏览、可独立删除。
2. **每个备份点都是完整的稀疏 RAW 盘**：增量备份通过备份池 reflink 共享未变块，恢复无需沿链回放，删除任意一个（含首节点或中间节点）备份点不影响其余备份点。
3. **备份期间单盘双位图事务保证**：先增新位图、再导老位图，拷贝期间新老位图同时开启记脏；成功删老留新、失败删新留老，**备份失败不破坏增量基线，下次仍可直接增量而不必退回全量**。
4. **临时快照即用即清**：无论全量还是增量、无论备份成功还是失败，都必须清理本次在生产存储池上创建的临时快照（以及失败时的半成品备份点目录）。
5. **备份存储池自描述**：每个备份点具备完整元数据与配置副本，数据库仅为索引；重装管理中心或重新挂载备份池可通过扫描重建索引。
6. **备份不进虚拟机正常 IO 路径**：在线备份仅在切点窗口短暂暂停虚拟机（毫秒级，完成新增位图 + 导出原位图 + 生产盘 reflink 临时快照），数据读取与写入全程在后台对静止临时快照执行。

## 3. 备份存储池上的布局

### 3.1 目录结构

```text
/datastore/<共享备份存储池段>/backups/
  <vm-uuid>/
    vm.json                    虚拟机身份与最近一次完整配置摘要（支持已删源机恢复与扫描导入）
    <备份点 id>/
      backup.json              备份点元数据（见 §3.3）
      config.xml               备份时刻的完整虚拟机 XML 配置
      vm_config.json           备份时刻的结构化 VM 配置（CPU/内存/固件/磁盘/网卡，供新机恢复）
      nvram.fd                 UEFI 变量文件（如有）
      <disk-uuid>.raw          完整磁盘数据（稀疏 RAW）
      <disk-uuid>.bmp          本次增量使用的导出位图归档（可选，排障/独占空间估算用）
    cdp/                       已搬到备份池、尚未合并的 CDP IO 日志（原始或已精简，见 §8）
```

- 备份点 id 采用 UTC 时间戳 + 短随机串，例如 `20261212T143000Z-7f3a`，按字典序即为时间序。
- 磁盘在备份存储池上**一律存成稀疏 RAW**，使备份池 Fulmar O(1) `reflink`、按偏移 ROW 覆盖写、以及与 CDP 日志合并共享完全一致的底层格式。

### 3.2 用 reflink 与稀疏提取组织备份链

- **全量备份（首个节点 / 显式全量 / 位图失效兜底）**：
  1. 在备份池新建 `<point-id>/` 目录（状态标记 `writing`），通过 Fulmar 创建与源盘等逻辑大小的空白稀疏 RAW 文件 `<disk-uuid>.raw`。
  2. 从本次创建的临时快照中查询**已分配且已写过数据的非空洞区间**（Fulmar 生产盘通过 `file-fiemap` / `fulmar_block_status` 跳过 `hole`/`unwritten`/`zero` 区间；Petrel 卷快照跳过未分配/全零块），仅将有数据的区段按原偏移写入 `<disk-uuid>.raw`（配合后台 IO 限速）。
- **增量备份（存在有效的上一个 `complete` 备份点与有效旧位图）**：
  1. 在同一备份存储池内，对上一个 `complete` 备份点的 `<disk-uuid>.raw` 执行 **O(1) `fulmar reflink`** 生成新备份点的 `<disk-uuid>.raw`（零数据拷贝，共享未变数据块）。
  2. 解析本次导出的原位图 `B_old`（QEMUBMP v1 + CRC32C 校验），仅从临时快照读取脏块偏移区间，按原偏移覆盖写入新 `<disk-uuid>.raw`（Fulmar 为 ROW 写，自动分配新块，不改动上一备份点的数据块）。
- **提交**：全部磁盘写完并 `fsync` 后，原子写入 `backup.json`（`state="complete"`）与 `vm.json`，再执行双位图提交与临时快照删除（§4.2）。
- **删除备份点就是删除它的目录**：Fulmar 按引用计数自动释放仅属于该备份点的独占块，其他备份点不受影响，无需合并。

### 3.3 备份点元数据（`backup.json`）

```json
{
  "id": "20261212T143000Z-7f3a",
  "pool_uuid": "17d4b3cc-4b00-47de-bf52-0d25d869cf20",
  "vm": {"uuid": "…", "name": "web-01"},
  "parent": "20261211T020000Z-1b2c",
  "kind": "incremental",
  "origin": "backup",
  "created_at": "2026-12-12T14:30:00Z",
  "consistency": "crash",
  "disks": [
    {
      "uuid": "…",
      "dev": "vda",
      "size": 107374182400,
      "file": "<disk-uuid>.raw",
      "allocated_bytes": 18253611008,
      "changed_bytes": 1342177280,
      "source": "cbt",
      "bitmap_name": "xvirt-bak-20261212T143000Z-7f3a"
    }
  ],
  "state": "complete"
}
```

- `kind`：`full` | `incremental`（CDP 合并点为 `incremental`）。
- `origin`：`backup`（手动/计划备份）| `cdp_merge`（IO 日志合并生成，另记 `merged_from`）。
- `consistency`：`crash`（崩溃一致）| `application`（经 `xvirt-tools` 冻结客户机文件系统，冻结失败按配置回退或报错）。
- `source`：`full`（全量已分配提取）| `cbt`（双位图增量）| `snapdiff`（Petrel 卷双快照比对增量）。
- `bitmap_name`：本次备份成功后留存在源盘上作为**下一轮增量基线**的新位图名称（Petrel 盘则记录保留的基准卷快照名 `petrel_base_snap`）。
- `state`：`writing` | `complete` | `failed`。只有 `complete` 点可用于恢复和作为下一次增量的父节点。

## 4. 备份流程与双位图事务协议（核心）

### 4.1 为什么采用“双位图并存 + 终态二选一删除”

此前 v0.2 沿用“导出位图后立即清零单一位图”的方式存在严重缺陷：一旦数据拷贝中途失败（如网络抖动、备份池空间不足、人工取消、主机重启），原位图已被清零，下一次备份被迫退回全量。

本方案正式采用 **单盘双位图事务轮转协议**：备份开始切点时**先新增新位图 `B_new`、再导出老位图 `B_old`（保持 `B_old` 继续开启记脏、不清零、不删除）**。整个数据拷贝期间，该虚拟磁盘同时存在 **`B_old` 与 `B_new` 两个活跃位图** 并行记录所有新写入；拷贝完成后按结果二选一：
- **备份成功**：删除 `B_old`，保留 `B_new`（记录的是切点之后的新写入，正好作为下一次增量的脏位图）；
- **备份失败 / 取消**：删除 `B_new`，保留 `B_old`（因 `B_old` 全程持续记脏，完整覆盖「上次成功备份 → 本次失败备份期间 → 下次备份」的全部变更，下一次无需退回全量、可直接增量！）。

```mermaid
sequenceDiagram
    participant C as ferrovirt 编排
    participant L as lictor (QEMU/Fulmar)
    participant A as legatus (数据搬运)
    participant P as 共享备份存储池

    C->>C: 校验存在健康共享备份池 & 决策 full/incremental
    Note over C,L: Phase 1：切点冻结窗口（毫秒级，多盘原子）
    C->>L: backup_prepare(vm, disks, B_old, B_new, snap_path, bmp_out)
    L->>L: [可选] guest-fsfreeze-freeze
    L->>L: QMP stop（暂停 VM）
    L->>L: 1. block-dirty-bitmap-add(B_new, enabled=true)
    L->>L: 2. 若增量且存在 B_old：block-dirty-bitmap-export(B_old -> bmp_out)，保持 B_old 启用不删不清零
    L->>L: 3. 生产盘 Fulmar O(1) reflink -> 临时快照 snap_path
    L->>L: QMP cont + [可选] guest-fsfreeze-thaw
    L-->>C: 返回临时快照路径 + 导出位图路径（此时单盘挂 B_old & B_new 双位图）

    Note over C,P: Phase 2：后台数据提取落盘（VM 正常运行，双位图并行记脏）
    C->>A: backup_transfer(mode=full|inc, snap_path, bmp_out, prev_raw, dst_raw)
    alt 全量备份（首次 / 显式全量 / 位图失效）
        A->>P: 创建空白稀疏 RAW 文件 dst_raw
        A->>P: 查 snap_path 已分配已写区间(fiemap)，逐段拷贝至 dst_raw
    else 增量备份
        A->>P: 备份池内 fulmar reflink(prev_raw -> dst_raw)
        A->>P: 解析 bmp_out 脏块范围，从 snap_path 读取差异覆盖写入 dst_raw
    end
    A->>P: fsync dst_raw + 写 config.xml / vm_config.json / nvram.fd

    Note over C,L: Phase 3：终态提交或回滚 + 清理临时快照
    alt 备份成功（Commit）
        C->>P: 原子写入 backup.json(state=complete) & 落库 vm_backup_point
        C->>L: backup_finalize(commit=true, remove=B_old, keep=B_new, rm_snap=snap_path)
        L->>L: block-dirty-bitmap-remove(B_old)（保留 B_new）
        L->>L: 删除临时快照 snap_path 与临时工作文件
    else 备份失败或取消（Rollback）
        C->>L: backup_finalize(commit=false, remove=B_new, keep=B_old, rm_snap=snap_path)
        L->>L: block-dirty-bitmap-remove(B_new)（保留 B_old）
        L->>L: 删除临时快照 snap_path 与临时工作文件
        C->>A: 删除备份池半成品目录 state=writing
    end
```

### 4.2 详细执行步骤（文件型 Fulmar 生产盘）

#### 决策全量或增量（Phase 0）
满足以下任一条件时本次走 **`full`（全量备份）**，否则走 **`incremental`（增量备份）**：
1. 该 VM 在目标备份池上尚无 `state='complete'` 的备份点（链的第一个节点）；
2. 用户或调度器显式指定 `mode = "full"`（强制全量备份）；
3. 上一个 `complete` 备份点记录的基线位图 `B_old` 在当前盘上不存在、标记 `inconsistent`、侧车校验失败，或磁盘经过扩容/恢复/替换（`cbt_epoch` 变更）；
4. 上一个 `complete` 备份点的 RAW 文件在备份池上缺失或校验失败。

#### Phase 1：切点冻结窗口（`lictor` 多盘原子原语 `backup_prepare`）
1. 为本次备份生成唯一新位图名 `B_new = "xvirt-bak-<point_id>"`（粒度默认 `64 KiB`）；若是全量备份但盘上原存在旧位图 `B_old`，同样记录 `B_old` 以便双位图事务提交/回滚（确保用户手动全量失败时原有增量基线也不被破坏！）。
2. 若请求应用一致（`consistency = "application"`），先调用 `xvirt-tools` 执行 `guest-fsfreeze-freeze`。
3. 暂停 VM（QMP `stop`；受 `internal_pause` 守卫保护，无论后续是否异常均保证 `cont`）。
4. **先新增新位图**：对每块参与备份的盘调用 `block-dirty-bitmap-add(node, name=B_new)`（RAW 盘省略 `persistent`，QEMU 默认 `persistent=false`、`enabled=true`）。
   - 若第 $k$ 块盘失败，立即回滚删除前 $k-1$ 块盘新建的 `B_new`，执行 `cont` 并报错退出。
5. **再导出原位图（增量模式）**：对每块存在 `B_old` 的盘调用 `block-dirty-bitmap-export(node, name=B_old, filename=bmp_out)` 并写带 CRC/几何信息的侧车文件；**严禁在此处调用 `block-dirty-bitmap-remove` 或 `block-dirty-bitmap-clear`，且 `B_old` 保持 `enabled=true`**。
   - 若某盘无 `B_old` 且预期为增量，回滚 `B_new` 并通知上层降级为全量重试（或在该盘单独走全量提取）。
6. **创建临时 reflink 快照**：在暂停窗口内对每块生产盘执行 `fulmar reflink(<disk>.raw -> <disk>.raw.bak-snap.<point_id>)`（O(1) 毫秒级完成）。
   - 若某盘 reflink 失败，立即删除已建临时快照、导出文件及所有 `B_new`，执行 `cont` 并报错退出。
7. 立即执行 QMP `cont` 恢复 VM 运行，并解除客户机文件系统冻结（`guest-fsfreeze-thaw`）。

#### Phase 2：后台提取与写入备份存储池（`legatus` 数据面 `backup_transfer`）
1. 在目标共享备份存储池创建 `/datastore/<backup-pool>/backups/<vm-uuid>/<point-id>/` 并写入 `backup.json`（`state="writing"`）、`config.xml`、`vm_config.json`、`nvram.fd`。
2. **全量盘提取**：
   - 调用 `fulmar file-fiemap`（或 `libfulmar` `fulmar_block_status`）枚举临时快照 `<disk>.raw.bak-snap.<point_id>` 中所有 `allocated && !unwritten && !zero` 的物理已写区段；
   - 在备份存储池创建同逻辑大小的空白稀疏 RAW 文件 `<disk-uuid>.raw`，仅读取上述已分配区段按原偏移写入（跳过空洞，保持稀疏，受后台 IO 限速约束）。
3. **增量盘提取**：
   - 在备份存储池内调用 `fulmar reflink(<prev_point>/<disk-uuid>.raw -> <point-id>/<disk-uuid>.raw>)`；
   - 解析 Phase 1 导出的 `B_old` 位图（验证 QEMUBMP v1 魔数、磁盘尺寸、CRC32C），将脏 bit 合并为连续偏移区间；
   - 从临时快照读取脏区间数据，按原偏移覆盖写入新 `<disk-uuid>.raw`（若发现读出全零且目标区间需要打洞，可发 `fallocate(PUNCH_HOLE)` 释放空间）。
4. 全部磁盘写完并 `fsync` 后，将 `backup.json` 原子替换为 `state="complete"`，同步更新 `backups/<vm-uuid>/vm.json`。

#### Phase 3：事务提交或回滚 + 临时快照清理（`backup_finalize`）
1. **备份成功（Commit）**：
   - 数据库落库 `vm_backup_point`（`state='complete'`、`backing_kind='backup_pool'`、`pool_uuid`、`parent_id`、`bitmap_name=B_new`、`vm_config_json`）与 `vm_backup_disk`；
   - 通知当前 VM 所在主机的 `lictor` 对每块盘执行 `block-dirty-bitmap-remove(node, B_old)`（若 `B_old` 存在），**仅保留 `B_new`**；
   - **删除每块盘的生产侧临时快照** `<disk>.raw.bak-snap.<point_id>` 及临时导出位图工作文件（可选将压缩/原始 `.bmp` 副本归档至备份点目录供排障）。
2. **备份失败 / 取消（Rollback）**：
   - 通知当前 VM 所在主机的 `lictor` 对每块盘执行 `block-dirty-bitmap-remove(node, B_new)`，**保留 `B_old`**（首次备份无 `B_old` 则恢复无位图状态）；
   - **删除每块盘的生产侧临时快照** `<disk>.raw.bak-snap.<point_id>` 及临时导出位图工作文件；
   - 删除备份存储池上的半成品目录 `<point-id>/`（`state='writing'`），并将任务标记为失败。

### 4.3 关键边界与容错场景

| 场景 | 处理机制 |
|---|---|
| **RAW 盘关机 / 重启时的双位图持久化** | RAW 磁盘不支持 QEMU `persistent=true`，依赖 `lictor` 生命周期钩子持久保存。改造 `lictor` `cbt::export_on_shutdown`：不再只导出最后一个 `cbt-*` 位图，而是遍历盘上**全部** `xvirt-bak-*`（及历史 `cbt-*`）位图，按 `<disk>.cbt.<bitmap_name>` + 侧车 `.meta.json`（含 `disk_path`、`virtual_size`、`size`、`mtime_ns`、`cbt_epoch`）全部导出；再次开机 `before_cont` 校验侧车后全部通过 `block-dirty-bitmap-import` 导回 QEMU。因此**即使备份中途 VM 关机再开机，双位图仍完整保留**，终态提交/回滚照常生效。 |
| **关机态（离线）虚拟机的双位图备份** | VM 关机时无 QEMU 进程：Phase 1 直接在生产 Fulmar 池对静态磁盘做 O(1) `reflink` 临时快照，读取磁盘旁已导出的 `<disk>.cbt.<B_old>` 作为增量位图（首次/无有效侧车则走全量），并在盘旁写入全 0 的 `<disk>.cbt.<B_new>` 侧车（绑定当前 `mtime_ns`）。若拷贝期间 VM 未开机：成功时删 `B_old` 侧车保留 `B_new` 侧车，失败时删 `B_new` 侧车保留 `B_old` 侧车；若拷贝中途 VM 被启动，开机钩子会把 `B_old` 和 `B_new` 两个侧车同时导入 QEMU，后续提交/回滚与在线路径完全一致。 |
| **备份拷贝期间 VM 发生在线迁移** | 迁移流程启用 QEMU `dirty-bitmaps` 随迁能力（或在迁出暂停窗口导出全部 `xvirt-bak-*` 位图、迁入后恢复导入），确保 `B_old` 与 `B_new` 随 VM 迁移到目标主机。Phase 3 `backup_finalize` 按 VM **当前所在主机**路由删位图指令，并在原共享生产池删除临时快照。 |
| **宿主机异常断电 / QEMU 崩溃 / `ferrovirt` 重启** | ① `ferrovirt` 启动及周期对账扫描 `state='writing'` 的残留备份点：若关联任务已终止，清理半成品备份目录与生产池上遗留的 `*.bak-snap.<point_id>` 临时快照；② 异常断电导致 QEMU 内存态位图未导出时，下次开机检测无有效位图或 `mtime_ns` 不匹配，自动清除失效基线记录，下一次备份安全回退全量，绝不产生静默损坏的增量。 |
| **Petrel 裸卷生产盘（无 QEMU CBT 位图）** | Petrel 盘经 `vhost-user-blk` 直通给客户机，QEMU 块层不可见写入、无 QEMU dirty-bitmap。采用**完全对称的双卷快照事务**：Phase 1 冻结窗口内创建新 Petrel 卷快照 `S_new`；全量备份从 `S_new` 提取已分配非零块写入备份池稀疏 RAW，增量备份调用 `petrel-snapdiff(S_old, S_new)` 提取 4 MiB 粒度差异块写入备份池 reflink 后的新 RAW；**成功时删除旧基准快照 `S_old` 保留 `S_new`**，**失败时删除 `S_new` 保留 `S_old`**（与文件盘双位图语义完全等价）。 |
| **备份过程中删除虚拟机** | 任务并发锁阻止对正在备份中的 VM 执行删除（需等待或先取消备份）；备份完成后即可安全删机，备份池上的独立 RAW 链与配置副本完全不受影响。 |

### 4.4 任务与并发

- 备份任务种类为 `backupVm`（名称“备份虚拟机 {vm}”），主对象为虚拟机，关联对象为目标备份存储池。
- 同一台虚拟机同一时刻只允许运行一个备份或恢复任务；仅在 Phase 1 切点冻结窗口内持有虚拟机排他锁，Phase 2 数据传输阶段释放写锁（允许 VM 正常业务运行）。

## 5. 恢复

### 5.1 恢复到原虚拟机

- 前提：原虚拟机仍在管且**已关机**。
- 将所选备份点目录中的 `<disk-uuid>.raw`（或 CDP 视图）按已分配数据区段写入原虚拟机生产存储池对应磁盘（先清空目标盘，只写有效数据块以保持稀疏）。
- 配置：默认保留原机当前配置，仅恢复磁盘；可选同时按 `config.xml` / `nvram.fd` 恢复备份时刻配置。
- 恢复完成后递增原机磁盘的 `cbt_epoch` 并清除旧位图（原机内容已回到历史点），下一次备份自动执行全量重建基线。

### 5.2 恢复为新虚拟机（全面支持原虚拟机已删除场景）

- **适用场景**：原虚拟机已删除（例如从备份存储池「备份」页签发起）或需保留原虚拟机另起新机。
- **彻底解耦 `vm` 表**：`POST /api/vcenter/vm/restore-new` 不再依赖 `SELECT ... FROM vm WHERE uuid = ?` 或 `vm_snapshot` 表，而是直接从目标备份点读取 `vm_config_json` / `config.xml` 与磁盘清单（CDP 链同理，在 `vm_cdp_policy` / 备份池 `vm.json` 中持久化源 VM 配置快照）。
- **必填目标参数**：新虚拟机名称、目标主机/集群、目标**生产存储池**（校验 `purpose='production'`；所属存储仅限 Fulmar）、网络映射（原端口组不存在时必选）；MAC 地址默认重新生成，仅当源 VM 已删除时允许勾选保留原 MAC。
- **执行流程**：在目标生产存储池上新建占位 VM（新 UUID）→ 将备份点 RAW 盘（或 CDP 时间点视图）仅按已分配区段拷贝至目标生产存储池 → 写 `config.xml` / `nvram.fd` → 注册入库；新 VM 开启独立的新备份链。

### 5.3 即时恢复（后续）

直接以备份存储池上的只读视图作为下层、生产存储池空白 RAW 盘作为上层构建恢复链即时开机并在后台回迁（`REQ-BAK-010`），不违反“备份存储池不放虚拟机可写磁盘”的原则，后续专题演进。

## 6. 删除与保留

- **删除单个备份点**：删除备份池 `<point-id>/` 目录与 `vm_backup_point` / `vm_backup_disk` 记录；因每个点均是独立完整 RAW 盘，删除中间点或首节点不影响其他点恢复。
  - 若删除的是最新一个点，原盘上当前位图基线已失效，清除对应基线记录使下一次备份自动做全量。
  - 若备份点正在恢复、被文件浏览会话钉住、或被未合并 CDP 日志依赖，禁止删除并给出具体原因。
- **删除一台虚拟机的全部备份**：校验无活动任务/钉住会话后删除 `backups/<vm-uuid>/` 及全部索引记录。
- **删除虚拟机时的联动**：删除 VM 时默认保留其在备份存储池上的所有备份链（状态保持 `complete`，可在备份池「备份」页签恢复为新机）；删机确认框可提供“同时删除关联备份”可选项。
- **历史遗留数据清理**：对 v0.3 升级前误以 `backing_kind='snapshot'` 落库且源快照已不存在的旧记录，标记为 `state='orphaned'`（前端明确标识“历史旧式快照备份已失效”，禁止点击恢复，支持一键删除清理）。
- **保留策略**（`REQ-BAK-002`）：计划备份按最近 N 个与最近 N 天自动清理；开启 CDP 时按保留档（任意点 / 每小时 / 每天 / 每周）执行，见 §8.4。

## 7. 界面

界面整体布局与交互由[管理中心备份与 CDP 界面设计](vm-backup-cdp-ui-design.md)承接，补充以下与本稿 v0.3 强约束对齐的交互要点：
- **无备份存储池门禁**：当集群/平台没有健康可用的共享备份存储池时，虚拟机「数据保护」页和全局「数据保护」页明确提示“尚未配置共享备份存储池，暂无法创建备份”，禁用「立即备份」「启用保护策略」「开启 CDP」按钮，并提供直达「存储 → 新建存储池（备份存储池）」的引导入口。
- **手动触发支持显式选择全量/增量**：点击「立即备份」弹窗可选目标备份存储池、一致性（崩溃一致 / 应用一致）、备份方式（自动增量 / 强制全量）与可选标签。
- **备份存储池「备份」页签**：仅展示归属当前备份池（`pool_uuid = ds_uuid`）的虚拟机备份树（含已删除源 VM），「恢复为新虚拟机」弹窗包含新名称、目标主机、目标生产存储池（仅列出 `purpose='production'`）、网络映射选项。

## 8. CDP 与备份统一链

CDP 与普通备份在备份存储池上共用**同一条 RAW 点链**与同一目录 `backups/<vm-uuid>/`：每个 RAW 点都是以上一个点 reflink 复制、再写入变化数据得到的完整稀疏 RAW 盘（§3.2）。普通备份的变化数据来自双位图（或 Petrel `snapdiff`），CDP 的变化数据来自 IO 日志；两者只是增量来源不同，最终沉淀的 RAW 点完全一致，删除、文件级浏览与整机恢复规则统一。

### 8.1 数据流

```text
虚拟机写 ─QEMU 旁路─► cdp-recorder ─► 本机缓存存储池（原始 IO 日志，10 秒一个文件）
                                          │ 搬运（cdplog-shipd / legatus，按运行代次与文件序号）
                                          ▼
                   共享备份存储池 backups/<vm-uuid>/cdp/  原始日志（任意点）
                                          │ 超出任意点保留期
                                          ▼
                                    按保留档精简（段末可恢复，段内不能）
                                          │ 有效数据 ≤ 合并阈值，或进入下一档前
                                          ▼
                   上一个 RAW 点 ─reflink─► 新的 RAW 点 <备份点 id>/，日志文件删除
```

- **顺序固定：先搬、再精简、后合并。** 缓存池只存原始 IO 日志，不精简、不合并；精简与合并均在共享备份存储池完成。

### 8.2 链的起点

开启 CDP 时，先按 §4 流程在共享备份存储池上生成一个全量 RAW 点作为基线起点（若已有可证明连续的最新备份点可直接衔接），随后的 IO 日志均挂接在该点之后。任意时刻 T = 最近不晚于 T 的 RAW 点 + 从该点到 T 的 IO 日志。

### 8.3 精简与合并

- **精简（按保留档）**：备份池上的原始日志超出任意点保留期后，按保留档切段（每小时、每天、每周），通过有效索引将段内被覆盖的历史写打洞释放，保留段末恢复点及微调窗口。
- **合并**：连续已精简日志的有效数据合计不超过合并阈值（默认 10 GiB）时，对上一个 RAW 点执行 `fulmar reflink`，将有效数据按偏移写入新 RAW 文件，原子写 `backup.json`（`origin='cdp_merge'`，对齐共同同步点），再删除对应日志文件。
- **按档强制合并**：单段有效数据长期超过阈值时，在跨入下一保留档前强制合并成 RAW 点，保证每天档与每周档全部为独立 RAW 点。

### 8.4 保留档默认值

| 档 | 默认 | 内容 |
|---|---|---|
| 任意点 | 24 小时 | 备份存储池上的原始 IO 日志 |
| 每小时 | 7 天 | 已精简日志或 RAW 点，每个整点可恢复 |
| 每天 | 30 天 | RAW 点 |
| 每周 | 12 周 | RAW 点，每周最后一个点 |
| 合并阈值 | 10 GiB | 系统级；超阈值在进入下一档前强制合并 |

### 8.5 恢复到任意时间点

- 任意点档内：打开“最近 RAW 点 + 到时刻 T 的 IO 日志”只读视图；
- 精简档内：选段末点，打开“上一 RAW 点 + 已精简日志”只读视图；
- 已合并点：直接读取 RAW 文件；
- 随后统一按 §5.1（原机）或 §5.2（新机，支持原 VM 已删除）执行恢复。

## 9. 数据模型

在现有 `vm_backup_point` 表基础上平滑演进，新增磁盘明细表 `vm_backup_disk`，彻底去掉对 `vm_snapshot` 的依赖：

```sql
-- 演进现有 vm_backup_point（不加 vm 外键：源 VM 删除后保留）
ALTER TABLE vm_backup_point
  ADD COLUMN IF NOT EXISTS parent_id       VARCHAR(64) NULL,
  ADD COLUMN IF NOT EXISTS origin          VARCHAR(16) NOT NULL DEFAULT 'backup',   -- backup | cdp_merge
  ADD COLUMN IF NOT EXISTS backup_mode     VARCHAR(16) NOT NULL DEFAULT 'full',     -- full | incremental
  ADD COLUMN IF NOT EXISTS backup_dir      VARCHAR(512) NULL,                       -- 备份池内绝对目录
  ADD COLUMN IF NOT EXISTS vm_config_json  LONGTEXT NULL,                           -- 源 VM 完整结构化配置（供已删源机恢复）
  ADD COLUMN IF NOT EXISTS task_uuid       VARCHAR(64) NULL;
-- backing_kind 枚举统一为：backup_pool | cdp（历史旧值 snapshot 仅作兼容/失效率展示，禁止新建）

CREATE TABLE IF NOT EXISTS vm_backup_disk (
  backup_id        VARCHAR(64)  NOT NULL,
  disk_uuid        VARCHAR(64)  NOT NULL,
  target_dev       VARCHAR(16)  NULL,
  size_bytes       BIGINT       NOT NULL DEFAULT 0,
  allocated_bytes  BIGINT       NOT NULL DEFAULT 0,
  changed_bytes    BIGINT       NOT NULL DEFAULT 0,
  file_name        VARCHAR(255) NOT NULL,            -- <disk-uuid>.raw
  source           VARCHAR(16)  NOT NULL,            -- full | cbt | snapdiff | cdp_merge
  bitmap_name      VARCHAR(128) NULL,                -- 提交后保留在源盘上的新位图名 B_new（或 Petrel 基准快照名）
  cbt_epoch        BIGINT       NULL,
  PRIMARY KEY (backup_id, disk_uuid),
  KEY idx_bd_disk (disk_uuid)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
```

同时 `vm_cdp_policy` 新增 `vm_config_json LONGTEXT NULL`，在开启 CDP 与 VM 配置变更时刷新，确保 CDP 链在源 VM 删除后同样可独立恢复为新机。

## 10. 与现有实现的差距清点

| 已有能力 | 当前差距（需补齐） |
|---|---|
| QEMU `block-dirty-bitmap-add/export/remove/import`（支持 RAW 节点 `persistent=false`） | 已完备，无需改 QEMU |
| `fulmar` 控制面 `reflink`、`file-fiemap`、`file-create`、`file-delete`、`file-stat` | 底层已完备；`legatus` 需封装基于 `file-fiemap` 的全量已分配区段拷贝与基于 QEMUBMP 的增量区段拷贝 |
| `lictor` `cbt.rs` / `snapshot/disk.rs` | ① 当前 `cbt_phase2_export_remove` 在切点阶段就立刻删除了老位图，需拆分为 `backup_prepare`（只增 `B_new` + 导 `B_old` + 建临时 reflink 快照，保留双位图）与 `backup_finalize`（成功删 `B_old` 留 `B_new`，失败删 `B_new` 留 `B_old`，并删临时快照）；② `export_on_shutdown` 仅导出 `.last()` 一个 `cbt-*` 位图，需改为导出/导入盘上全部 `xvirt-bak-*` 位图 |
| `ferrovirt` `protection.rs` / `protection_sched.rs` / `local_cdp.rs` | ① 缺 `datastore.purpose` 分类与无备份池门禁；② `execute_backed_backup` 仍借用 `snapshot::create_snapshot_task`（未落备份池）；③ `datastore_backups` 使用 `pool_uuid IS NULL` 混显；④ `restore_new` 与 `local_cdp::restore_task` 仍强依赖 `vm` 表在库，不支持已删源机恢复 |
| `xvirt-client` `DatastoreWizard` / `DatastoreProtectionTabs` / `VmProtectionTab` | ① 建池向导缺用途分类与联动收敛；② 无备份池时未拦截引导；③ 「立即备份」缺全量/增量选择；④ 「恢复为新虚拟机」弹窗缺目标主机/目标生产存储池/网络映射选择 |

## 11. 已定事项与剩余待定项

- **已定（v0.3 收口）**：
  1. 存储池分为生产 / 备份 / 缓存三类；备份存储池必须共享且禁止裸 Petrel 池；无备份存储池禁止创建备份。
  2. 备份失败后的位图处理采用**双位图并存 + 终态二选一删除**（成功删老留新，失败删新留老，不退回全量）；临时快照无论成败均删除。
  3. 备份链与 CDP 链统一落在备份存储池，首节点为全量稀疏 RAW，增量先 reflink 上一点再覆盖写入差异。
- **剩余待定（后续迭代）**：
  1. 跨出备份存储池的异地归档导出是否支持压缩、去重与加密（`REQ-BAK-005`；池内 reflink RAW 保持未压缩以保留块共享）。
  2. 单台虚拟机是否同时绑定多个备份存储池（初期每台 VM 绑定 1 个共享备份存储池）。
  3. 恢复到原虚拟机时是否进一步优化为仅写差异块（初期先写全量有效数据块确保简洁可靠）。

## 12. 实施路线图

| 阶段 | 内容 | 涉及组件 |
|---|---|---|
| **P1：存储池三类与门禁** | `datastore.purpose`（`production` / `backup` / `cache`）、备份池共享+禁用裸 Petrel 校验、缓存池单主机唯一校验、无备份池禁止创建备份门禁、4 步建池向导与存储页签按用途分流 | `ferrovirt`、`legatus`、`xvirt-client` |
| **P2：双位图原语与备份数据面** | `lictor` 新增 `backup_prepare` / `backup_finalize` 双位图切点/提交/回滚与关机多图持久化；`legatus` 实现全量已分配区段提取（`fiemap`）、增量位图提取（reflink + 脏块写）、临时快照与半成品清理、离线双位图备份、Petrel 双卷快照对称实现 | `lictor`、`legatus` |
| **P3：独立备份编排与已删源机恢复** | `ferrovirt` 重写 `execute_backed_backup` 落盘共享备份池（持久化 `config.xml`/`vm_config_json`）、新增 `vm_backup_disk`、支持 `mode=full|incremental`、重写 `restore_new` 与 `local_cdp::restore_task` 解耦 `vm` 表支持已删源机恢复、旧式失效快照点标记 `orphaned`、按 `pool_uuid` 隔离备份树 | `ferrovirt`、`xvirt-client` |
| **P4：CDP 链统一合并与端到端回归** | 打通缓存池 + 共享备份池 CDP 搬运/精简/合并成同链 RAW 点、全流程正常/异常自动化测试（含中途失败回滚双位图验证、删机后新机恢复验证、无备份池拦截验证） | `ferrovirt`、`legatus`、`cdp`、`xvirt-autotest` |

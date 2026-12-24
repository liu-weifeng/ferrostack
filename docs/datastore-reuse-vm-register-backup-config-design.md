# 存储池标签与复用、单盘多存储池切片、已有虚拟机注册与备份/CDP 配置文件记录设计

> 版本：v0.1（2026-12-12）
> 关联需求：`REQ-STO-037`、`REQ-STO-038`、`REQ-VM-089`、`REQ-BAK-044`；缺陷：`OBS-01M9P3AZZ08XSB18YXH9VECN42`
> 关联文档：[存储池按用途分类设计](storage-pool-design.md)、[虚拟机备份体系设计](backup-design.md)

## 1. 背景与目标

围绕存储池全生命周期、单盘多池、已存在存储池不格式化复用、虚拟机注册以及备份/CDP 配置文件自描述保存，落地六项能力与一项界面单位修复：

1. **格式化标签规范（`datastore-<UUID>`）**：新建并格式化存储池时，将 `datastore-<UUID>` 写入文件系统 `LABEL` 和/或 GPT `PARTLABEL`（同步写入 `PARTUUID` / 文件系统 `UUID`），确保脱离数据库后仍可唯一识别历史存储池身份与 UUID。
2. **格式化与不格式化创建**：创建存储池支持 `format: true`（重新格式化并挂载）与 `format: false`（不格式化直接挂载原整盘或原分区并复用原 UUID）。
3. **底层存储设备旧信息上报与前端选盘约束**：`legatus` 上报整盘与分区的 `label`、`partlabel`、`filesystem_type`（含对整盘和分区的 Fulmar `FULMAR01` 魔数及 64B superblock `label`/`fsid` 探查）、`uuid`、`partuuid`、`datastore_uuid` 及连续未分配空间；创建向导展示旧信息并对「不格式化」模式下类型不匹配的设备禁选提示，后端强校验返回 HTTP 400。
4. **整盘 / 已有分区 / 单盘多存储池切片 + 系统盘默认 Fulmar 本地池快速初始化 + 容量单位修复**：
   - 支持使用整盘、已有未占用分区、或在磁盘剩余未分配空间新建 GPT 分区（全部剩余空间或自定义大小），允许单盘承载多个存储池；删池 `wipe=true` 时仅擦除/删除该分区，绝不破坏同盘其余分区或系统盘。
   - 单机/计算节点安装后 `xvirt-init` 在系统盘剩余空间自动创建默认名称 `local-pool` 的 Fulmar 存储池（带 `datastore-<UUID>` 标签），并通过去除 `fulmard@.service` 对 `network-online.target` 的阻塞依赖、减少 `fulmar-mkfs` 冗余 FUA 屏障及缩短 `xvirt-init` 轮询/等待，避免增加首次初始化时长。
   - 修复选盘与存储列表强制以 `TB` 显示容量的缺陷（`OBS-01M9P3AZZ08XSB18YXH9VECN42`），统一按容量自适应显示 `MB` / `GB` / `TB`。
5. **已有虚拟机注册（零额外 I/O 浏览区分 + 防重注册）**：
   - 浏览存储池（`GET /api/vcenter/datastore/{ds}/files`）在 `ferrovirt` 层仅做一次按 `vm.uuid` 唯一索引的 SQL 查询即可标注已注册/未注册状态，不增加任何额外主机磁盘 I/O。
   - 提供 `GET /api/vcenter/datastore/{ds}/vm-config` 预览与 `POST /api/vcenter/datastore/{ds}/register-vm` 注册接口，解析 `config.xml` 及侧车文件入库并保留原 UUID 与磁盘路径；若数据库已存在相同 UUID 则强拒绝（HTTP 409）。
6. **备份点配置文件落盘（指向备份盘路径）与 CDP 配置记录方案**：
   - 每次全量或增量备份均在备份点目录生成 `config.xml` 与 `vm_config.json`，将其中的虚拟磁盘路径改写为该备份点目录下实际备份盘路径（`/datastore/<backup_pool>/backups/<vm_uuid>/<point_id>/<disk_uuid>.raw`），并保留原生产盘路径供追溯。
   - 下文 §5 给出 CDP 虚拟机配置文件版本化记录方案，后续基于备份池浏览直接恢复/注册虚拟机已登记为 Cairn 待办。

---

## 2. 标签与 UUID 编码规范

| 存储层次 / 文件系统 | 容量上限 | 写入格式 | 复用 UUID 恢复优先级 |
|---|---|---|---|
| **Fulmar superblock `label`** | 64 字节 UTF-8（偏移 `40..104`） | `datastore-<uuid>`（46 字节，完整保留） | ① `label` 去 `datastore-`/`datastore` 前缀 → ② 历史纯 UUID `label` → ③ GPT `PARTUUID` → ④ `fsid` |
| **GPT 分区 `PARTLABEL` + `PARTUUID`** | `PARTLABEL` 36 UTF-16 字符；`PARTUUID` 16 字节 GUID | `PARTLABEL="datastore-<uuid前26字符>"`（36 字符满宽）；`PARTUUID=<完整uuid>` | `PARTUUID` 完整无损；`PARTLABEL` 提供直观 `datastore-` 标识 |
| **XFS `LABEL` + `UUID`** | `LABEL` 12 字节；`UUID` 16 字节 GUID | `mkfs.xfs -f -m uuid=<完整uuid> -L datastore` | XFS `UUID`（无损）→ GPT `PARTUUID` |

> 说明：不格式化重新挂载时，挂载路径固定为 `/datastore/<复用UUID>`，因此存量虚拟机 `config.xml` 中 `/datastore/<UUID>/<vm_uuid>/<disk>.raw` 路径完全无需修改即可直接注册与开机。

---

## 3. 建池模式与接口契约（`POST /api/vcenter/datastore`）

新增可选参数（完全向后兼容既有调用）：

- `format`: `bool`（缺省 `true`）
  - `true`：按 `allocation_mode` 格式化并写入 `datastore-<uuid>` 标签后挂载。
  - `false`：不格式化直接挂载已有整盘或分区，严格校验目标设备实际文件系统类型与所选池类型一致（如选 `xfs` 但实盘为 `fulmar`/`ext4`/空盘，或选 `fulmar` 但实盘为 `xfs`/`ext4`/空盘，均返回 HTTP 400 + 明确错误详情），复用原 UUID。
- `allocation_mode`: `"whole_disk"` | `"partition_existing"` | `"create_partition"`
  - `create_partition` 仅在 `format: true` 时允许；在目标整盘最大连续未分配空间内新建 1 MiB 对齐 GPT 分区：
    - `use_remaining: true`（或省略 `size_bytes`）：占满全部剩余未分配空间；
    - `size_bytes: <u64>`：按指定容量切片创建分区（最小 1 GiB，不得超过最大连续空闲空间）。
- `DELETE /api/vcenter/datastore/{ds}?wipe=true`：若底层设备为分区（如 `/dev/sdb1`、`/dev/nvme0n1p4`），仅对该分区执行签名擦除与 `sgdisk -d <partnum>` 删除该分区，严禁整盘 `sgdisk -Z`。

---

## 4. 浏览存储池零开销区分与已有虚拟机注册

1. **浏览存储池（`GET /api/vcenter/datastore/{ds}/files`）**：
   - 保持 `legatus` 单层 `readdir + stat` 零变化；
   - `ferrovirt` 收到 `entries` 后，若 `path == ""` 则用单条 `SELECT ... FROM vm WHERE uuid IN (...)` 唯一索引查询（<1 ms）标注每个目录的 `is_registered_vm` / `registered_vm` / `vm_dir_candidate`；若在子目录内看到 `config.xml`，按顶层目录名做单行主键/唯一索引查询标注 `is_vm_config` / `is_registered_vm` / `can_register`。
2. **配置预览与注册**：
   - `GET /api/vcenter/datastore/{ds}/vm-config?path=<rel>`：经 `legatus` `inspect_vm_config` 读取并解析 `config.xml` 及侧车文件（`nvram.fd`/`placement.json`/`memtier.json`/`petrel-disks.json`），校验磁盘存在性与数据库是否已注册。返回里的 `not_kept` 列出平台存不下的设置，对话框在确认前显示。
   - `POST /api/vcenter/datastore/{ds}/register-vm`：强校验 `purpose == "production"`、目标主机已挂载该存储池、UUID 未在 `vm` 表中存在（存在则返回 **409 Conflict**），在单事务内写入 `vm`、`vm_config`、`vm_disk`、`vm_network_interface`、`vm_graphics`、`vm_video`、`vm_controller` 并保持原磁盘路径。入库后立即照主机上的 `config.xml` 补齐其余设置（`service/vm_import.rs`，见 `xvirt-architecture.md` §10.3），补不齐也算注册成功，任务结果里写明。`port_group` 可选，填这台主机上端口组的 uuid 或名字：注册后把网桥网卡都换过去，`config.xml` 一起改；找不到这个端口组时返回 400。

---

## 5. 备份点配置文件落盘与 CDP 配置版本化记录方案

### 5.1 常规全量/增量备份（本期落地）

每次备份（`backup_transfer`）在 `/datastore/<backup_pool>/backups/<vm_uuid>/<point_id>/` 落盘：
- `config.xml`：基于源机 `config.xml`（缺失时按 `vm_config.json` 补建）改写所有已备份虚拟磁盘的 `<source file='...'/>` 为当前备份点实际稀疏 RAW 盘绝对路径 `/datastore/<backup_pool>/backups/<vm_uuid>/<point_id>/<disk_uuid>.raw`（`<driver name='qemu' type='raw'/>`，若备份点含 `nvram.fd` 则同步改写 `<nvram>` 路径），并在 XML 注释/元数据保留原生产路径。
- `vm_config.json`：每个备份盘条目写入 `file_path`（指向备份点 RAW 盘）、`backup_file_path` 与 `original_file_path`（原生产盘路径，保障原机/新机恢复兼容）。
- `backup.json` 与 `backups/<vm_uuid>/vm.json`：保留完整自描述索引。

### 5.2 CDP 虚拟机配置文件版本化记录方案（方案设计，后续随待办落地）

CDP 与离散备份点的核心差异在于：CDP 在两个合并 RAW 点之间通过连续 I/O 日志（`g<G>/` + `manifest.json`）提供秒级任意时间点，而虚拟机硬件配置变更（加/删/扩容磁盘、调 CPU/内存、增删网卡、修改固件）是离散事件。若每次 10 秒日志切分都写一份配置会造成无意义膨胀，而若只在开启 CDP 时写一次又会导致硬件变更后的时间点与磁盘集合错配。

因此推荐采用 **「配置变更事件驱动 + 哈希去重 + 合并点物化」** 的轻量版本化目录结构，直接落盘在共享备份存储池同一虚拟机目录下：

```text
/datastore/<backup_pool>/backups/<vm_uuid>/
  cdp/
    configs/
      index.json                         # 追加式配置版本时间线索引（原子替换写入）
      rev-0001-1734000000000.xml         # 不可变配置快照（libvirt config.xml）
      rev-0001-1734000000000.json        # 不可变结构化快照（vm_config.json）
      rev-0001-1734000000000.nvram.fd    # UEFI NVRAM 快照（如有变化）
```

1. **索引结构（`cdp/configs/index.json`）**：
   ```json
   {
     "schema_version": 1,
     "vm_uuid": "...",
     "revisions": [
       {
         "rev": 1,
         "ts_ms": 1734000000000,
         "epoch": 1,
         "reason": "cdp_enable",
         "sha256": "<canonical-vm-config-sha256>",
         "disk_seqs": { "<disk_id>": 1204 },
         "config_xml": "rev-0001-1734000000000.xml",
         "vm_config_json": "rev-0001-1734000000000.json",
         "nvram_file": "rev-0001-1734000000000.nvram.fd",
         "disks": [
           { "disk_id": "...", "target_dev": "vda", "chain_dir": "backups/<vm_uuid>/<disk_id>", "original_file_path": "..." }
         ]
       }
     ]
   }
   ```
2. **触发时机与零 I/O 放大**：
   - **开启 CDP（`cdp_enable`）**：写入 `rev-0001` 初始配置快照；
   - **配置变更钩子（`vm_update` / `disk_hotplug` / `disk_resize` / `nic_change`）**：在 `ferrovirt` 更新数据库成功后异步触发一次配置快照；先计算规范化 `vm_config_json` 的 SHA-256，与 `index.json` 最新版本相同则跳过（零冗余写入），不同则追加新 `rev` 并记录当前 `epoch` 与各盘最新归档 `seq`；
   - **CDP 日志合并生成 RAW 点（`origin="cdp_merge"`）**：取出合并时刻对应的配置版本，将磁盘路径改写为该合并点目录内的 `<disk_uuid>.raw`，直接物化为 `<point_id>/config.xml` 与 `<point_id>/vm_config.json`，使 CDP 合并点与普通备份点完全同构。
3. **任意时间点恢复与独立浏览恢复对齐**：
   - 恢复至时刻 `T` 时，从 `cdp/configs/index.json` 选取 `ts_ms <= T` 的最新配置版本（若携带同步点则精确匹配 `disk_seqs`），确保恢复出的虚拟机磁盘数量、容量、总线槽位与时刻 `T` 的磁盘镜像严格一致；
   - 保留裁剪随 `retention` 同步清理：早于最老可恢复时间点且不被任何未过期合并点引用的历史 `rev-*` 文件在裁剪周期自动回收；
   - 当后续落地「浏览备份存储池直接选择备份点/配置文件恢复或注册虚拟机」时，浏览器可直接读取 `<point_id>/config.xml` 或 `cdp/configs/index.json` 展示时间点硬件配置并发起一键恢复/注册，即使管理中心数据库已重建亦完全自描述。

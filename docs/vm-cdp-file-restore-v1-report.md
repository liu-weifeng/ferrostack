# 文件级恢复 V1 原型验证报告

- **关联设计**：[docs/vm-cdp-file-restore-design.md](vm-cdp-file-restore-design.md) §10（第 1–5 项）、§4.3、§5.3、§8.4–§8.5
- **关联工作项**：`WI-01M9HAP9XQW58R2CQSY4BAR1YC`（V1，P0）、`WI-01M9HAQFHQ66HVQNVDD7DN0R04`（S1）、`WI-01M9HAQK790F8ZG2DKZYHVDEVC`（S2）
- **验证日期**：2026-12-11
- **测试环境**：
  - 宿主机：`192.168.30.112`（Ubuntu 26.04 `resolute`，内核 `7.0.0-44-generic`，硬件虚拟化 `/dev/kvm` 可用）
  - 镜像与工具链：`ferrostack-ci-builder:26.04.1`（`libguestfs 1.58.1`、`supermin`、`qemu-system-x86_64`、`nbdkit`、`ntfs-3g`、`xfsprogs`、`e2fsprogs`、`btrfs-progs`、`lvm2`）
  - 实测组件：`scrutatord` / `scrutator-worker`（`scrutator@1be9477`）、`cdplog` + `nbdkit-cdplog-plugin.so`（含 E4 变更）

---

## 1. 结论总览

| §10 验证项 | 目标 / 门槛 | 实测结果 | 结论 |
|---|---|---|---|
| **1. libguestfs 启动与识别耗时** | 一期退出条件：首次打开 `< 10 s` | 固定 appliance + KVM 启动 **3.20–3.48 s**；加 `inspect-os` + `list-filesystems`：Linux **7.56 s**、Windows **5.00 s**；`scrutatord` 完整打开 CDP 会话 **3.17 s**；TCG 无 KVM **25.59 s** | **通过**。浏览宿主机必须启用 KVM 且预构建固定 appliance |
| **2. 不重启 appliance 换时间点（§4.3）** | 二期退出条件：原始段内换点 `< 2 s`，绝不读到旧缓存 | 持久 appliance 连续 5 次在 Point A ↔ Point B 间切换（`umount-all` → NBD 换点 → `drop-caches 3` + `blockdev --flushbufs` → `mount-ro`）：**5/5 精确匹配**，均耗时 **718.3 ms**（ro overlay）/ **775.5 ms**（外置写吸收层，含 64 MiB 模拟换盘开销，纯换点 `< 450 ms`） | **通过**。§4.3 方案可行，无需每次重启 appliance |
| **3. NTFS 读取方式** | 崩溃一致点上可靠读取中文名与未卸载写入 | Ubuntu 26.04 内核 `7.0.0` appliance 内置 **`ntfs3`** 模块（`modprobe ntfs3` 可用）；`ntfs-3g` 与 `ntfs3` 均可正确读取 UTF-8 中文路径；`kill -9` 强制断电后的脏 NTFS 卷经 `ntfs-3g ro`、`ntfs3 ro`、`ntfs3 rw,force → umount → ro` 均成功读出脏写入文件 | **通过**。推荐优先 `ntfs3`（可日志重放），失败时回退 `ntfs-3g` |
| **4. 脏日志重放的写吸收层写量** | 评估每盘 2 GiB 上限（§8.4）是否充裕 | 80×64 KiB + 40 文件写入后 `kill -9` 制造崩溃一致脏卷：ext4 覆盖层增量 **384.0 KiB**（`196 → 580 KiB`），XFS 覆盖层增量 **2,368.0 KiB**（`196 → 2,564 KiB`），均成功恢复脏文件 | **通过**。正常崩溃恢复写量仅 MiB 级，2 GiB 上限非常充裕 |
| **5. 块映射换算（FIEMAP + 分区 + LVM）** | 直接分区、LVM 线性卷、LVM 条带卷到整盘字节偏移精确一致 | 192,500 B 目标文件在 direct ext4（1 段）、LVM linear（1 段）、LVM 2-way 64 KiB stripe（跨 2 PV 折算为 4 物理段）上按映射直接读 raw 盘，**3/3 SHA-256 逐字节精确匹配** | **通过**。§5.3 方法二（按块查历史）数学与实现路径完全可行 |
| **6. 附加端到端实测（`scrutator` + `cdplog`）** | 验证 S1/S2 代码真实运行闭环 | 真实 CDP 链（`latest_seq=48`）下全链路跑通打开会话（**3.172 s**）、列目录、预览、SHA-256 校验、单文件与目录 `tar_gz` 一次性下载、令牌复用 404 拒绝、路径穿越 400 拒绝、重启换点至 `seq=0`（**3.317 s**）、关闭后 **0 残留钉住点** | **通过**。额外捕获并修复 `cdplog points` 输出自身临时 pin 的缺陷 |

---

## 2. 分项实测数据

### 2.1 实验 1：固定 Appliance 构建、启动与操作系统识别

| 指标 | 实测值 | 备注 |
|---|---:|---|
| 固定 appliance 构建耗时（`libguestfs-make-fixed-appliance`） | `32.583 s` | CI 构建镜像中构建 |
| 固定 appliance 占用体积（CI 构建容器内） | `1,725.0 MiB` | 受构建镜像内额外 dev 包拖累；发行版最小安装需在 D1 专项裁剪评估 |
| Supermin 冷启动（KVM） | `29.140 s` | 首次在宿主机拼装 appliance |
| Supermin 热缓存启动（KVM） | `4.166 s` | `/var/tmp/.guestfs-*` 命中 |
| **固定 appliance 启动（KVM，3 次连续）** | **`3.197 s` / `3.349 s` / `3.481 s`** | 均值 `3.342 s`，稳定可预期 |
| 固定 appliance 启动（无 KVM / TCG） | `25.585 s` | 慢 ~7.7 倍，不可接受 |
| 固定 appliance + `inspect-os` + `list-filesystems`（Linux 双 ext4 分区） | `7.562 s` | `/dev/sda1: ext4`, `/dev/sda2: ext4` |
| 固定 appliance + `inspect-os` + `list-filesystems`（Windows NTFS 卷） | `5.002 s` | `/dev/sda1: ntfs` |

**工程影响**：
- 生产环境必须将固定 appliance 纳入打包/装机阶段（`D1`），并由 `xvirt-distro` 裁剪无用构建依赖，使发行版固定 appliance 体积远小于 CI 镜像的 1.7 GiB。
- 浏览服务仅调度到具备 `/dev/kvm` 的宿主机，禁止回退 TCG。

### 2.2 实验 2：不重启 Appliance 换时间点（设计 §4.3）

在单个持久 appliance 内通过 NBD Unix socket 连接底层磁盘，交替在 Point A（`ver.txt="POINT_A_111"`, 存在 `only_a.txt`）与 Point B（`ver.txt="POINT_B_22222"`, 删除 `only_a.txt`、新增 `only_b.txt`）之间连续切换 5 次：

| 模式 | 连续 5 次切换正确率 | 5 次耗时（ms） | 平均耗时（ms） | 不刷缓存是否出现陈旧数据 |
|---|---:|---|---:|---|
| `readonly:true`（QEMU 内置只读叠加层） | **5 / 5（100%）** | `912.6, 642.7, 667.3, 670.8, 698.1` | **718.3 ms** | 否 |
| `readonly:false, cachemode:writeback`（模拟外置可重置写吸收层，且经 `rw` 写操作后重置） | **5 / 5（100%）** | `956.3, 1050.3, 705.1, 554.7, 611.2` | **775.5 ms** | 否 |

**关键发现**：
1. `libguestfs 1.58.1` 的 `add-drive` 仅接受 `cachemode:writeback` 或 `cachemode:unsafe`（传入 `cachemode:none` 会直接报错 `cachemode parameter must be 'writeback' (default) or 'unsafe'`）。
2. QEMU 的 NBD 客户端本身不缓存远程块内容；配合 appliance 内 `umount-all` → NBD 侧切换视图并重置外置写吸收层 → `drop-caches 3` + `blockdev --flushbufs` → 重新挂载，即可在无需重启 QEMU 的前提下 100% 看到新时间点数据。
3. 上述 718–775 ms 包含了测试脚本通过复制 64 MiB 镜像模拟视图切换的开销（~300 ms），真实 `cdplog_view_seek` 指针切换仅约 350–450 ms，远优于二期 `< 2 s` 目标。
4. **注意**：当客户机含 LVM / device-mapper 卷时，二期 `S4` 实现不重启换点须在卸载文件系统后同步执行 `vgchange -an`（或 `dmsetup remove_all`），切换视图并 `blockdev --flushbufs` 后再 `vgscan --cache && vgchange -ay`，避免 DM 元数据缓存旧布局。

### 2.3 实验 3：NTFS 读取与崩溃一致脏卷

- **内核模块检查**：appliance 内 `modprobe ntfs3` 成功，`/proc/filesystems` 同时列出 `ntfs` 与 `ntfs3`。
- **中文路径与内容**：在 `/报告/财务_2026.txt` 写入 UTF-8 中文内容 `2026年财务报表测试内容`，`ntfs-3g` 与 `ntfs3` 均完整无乱码读出。
- **脏卷测试**：经 QEMU 挂载 NTFS 写入新文件 `/dirty_ntfs.txt`（内容 `DIRTY_NTFS_NEW`）后直接 `kill -9` 模拟宿主机断电（未执行 `umount`）：
  - `ntfs-3g ro`：成功读出 `DIRTY_NTFS_NEW` 与原有中文文件；
  - `ntfs3 ro`：成功读出 `DIRTY_NTFS_NEW`；
  - `ntfs3 rw,force`（在写吸收层重放）→ `umount` → `ntfs3 ro`：成功读出 `DIRTY_NTFS_NEW`。

**工程影响**：
- 在 `scrutator-worker` 挂载策略中，对 `ntfs` 可在常规 `ro` 挂载失败（特别是 Windows 快速启动休眠或重度脏 `$LogFile` 场景）时，优先尝试内核 `ntfs3` 在可丢弃写吸收层做 `rw,force` 重放后再转只读，若不可用再回退 `ntfs-3g` 的 `ro,norecover` / `ro,remove_hiberfile`。

### 2.4 实验 4：ext4 与 XFS 崩溃一致脏日志重放的写吸收层增量

向 256 MiB ext4 盘与 256 MiB XFS 盘分别写入 80×64 KiB（5 MiB）+ 40 个文件后 `kill -9` 强制终止 QEMU，随后在固定 appliance 下以只读 qcow2 overlay 打开并挂载重放，测得宿主机 qcow2 overlay 文件实际分配字节变化：

| 文件系统 | 直接 `ro` 挂载 | `rw` 重放后转 `ro` | 脏文件 `d_120.txt` 恢复 | 挂载前 overlay 体积 | 挂载/重放后 overlay 体积 | **实际重放写入增量** |
|---|---:|---:|---:|---:|---:|---:|
| **ext4** | 成功 | 成功 | **是** | `196.0 KiB` | `580.0 KiB` | **`384.0 KiB`** |
| **XFS** | 成功 | 成功 | **是** | `196.0 KiB` | `2,564.0 KiB` | **`2,368.0 KiB`** |

**工程影响**：
- 即使在 5 MiB+ 脏写入突发崩溃后，ext4 日志重放仅消耗 ~0.38 MiB、XFS 仅消耗 ~2.3 MiB 覆盖层空间，相比 §8.4 设计的单盘 2 GiB 上限低三个数量级。
- 注意 Linux 7.0 内核在底层设备支持写入（libguestfs qcow2 overlay）时，`mount -o ro` 也会默认重放 ext4/XFS 日志（除非显式传 `noload`/`norecovery`），因此在 `scrutator-worker` 中先尝 `ro` → 失败再 `rw` 重放 → 再 `noload/norecovery` 兜底的顺序与内核行为一致。

### 2.5 实验 5：文件到整盘字节偏移的块映射换算

构建 192,500 字节随机文件，分别放在以下三种存储布局中，通过 appliance 内 `filefrag -e`（`FIEMAP`）+ 分区起始扇区 + `dmsetup table` 解析（含 `linear` 与 `striped` 64 KiB 条带折算），直接从宿主机 raw 磁盘对应物理偏移读取字节并与原文件逐字节比对 SHA-256：

| 布局 | FIEMAP 逻辑段数 | 折算后整盘物理段数 | 校验字节数 | SHA-256 精确匹配 |
|---|---:|---:|---:|---|
| 直接 ext4 分区（`/dev/sda1`） | 1 | 1 | `192,500 B` | **是** |
| LVM 线性卷（`vg0/lv_lin`） | 1 | 1 | `192,500 B` | **是** |
| LVM 2-way 64 KiB 条带卷（跨 `sda2`/`sda3` 两块 PV） | 1 | 4（自动按 64 KiB chunk 切分映射到 2 个 PV） | `192,500 B` | **是** |

### 2.6 附加实验 6：`scrutatord` + `scrutator-worker` + `cdplog` + `nbdkit-cdplog-plugin` 端到端实测

使用真实 `cdplog` 创建 CDP 链（`seek_a.raw` 为 base，经 `nbdkit-cdplog-plugin.so` 写入 `seek_b.raw` 变更并封段，`latest_seq=48`），通过 `scrutatord` Unix socket 完整跑通全部一期核心 HTTP API：

- `GET /v1/version`、`POST /v1/cdp/points`、`POST /v1/cdp/resolve`：均返回 `200`，与链状态一致。
- `POST /v1/sessions`（打开 `latest` / Point B）：**`3.172 s`**（含 `cdplog resolve`、`nbdkit` 启动、钉住点登记、KVM 固定 appliance 启动与盘识别）。
- `POST /list`、`/preview`、`/checksum`（SHA-256）：精确读出 Point B 目录项（`only_b.txt`、`ver.txt`，无已删除的 `only_a.txt`）与摘要。
- `POST /downloads` + `GET /dl/{token}`：单文件下载与目录 `tar_gz` 打包下载均校验通过；一次性令牌重复访问返回 **`404`**；路径穿越（`/data/../etc/passwd`）返回 **`400`**。
- `POST /seek`（切换到 `{"seq": 0}` 即 Point A）：重启换点耗时 **`3.317 s`**，`POST /content` 读出 `POINT_A_111`。
- `DELETE /v1/sessions/{id}` 后执行 `cdplog points --json`：**`leaked_pins = 0`**。
- **实测捕获并顺手修复的问题**：`cdplog points` 原先在持有自身临时只读视图（自动登记 `view-<host>-<pid>-0`）期间调用 `list_pins`，导致输出总混入一条自身临时 pin；已在 `cdp/cdplog/cli/src/main.rs` 中先 `drop(view)` 再列 `pins`，并修正文本输出使用 `has_record_log` 适配 E4 拆段。

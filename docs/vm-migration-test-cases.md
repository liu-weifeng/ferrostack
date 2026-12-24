# 虚拟机迁移测试用例规范（API + Playwright UI + 双物理机实测）

> 版本：v1.0（2026-12-13）  
> 对应设计文档：[vm-migration-design.md](vm-migration-design.md)  
> 覆盖范围：一期无快照三种迁移（计算迁移 / 存储迁移 / 整机迁移，在线 + 离线，标准 + 高级）、目录布局与清理、传输主机挂载拓扑优选、前置与异常门禁（离线主机、CPU 不兼容、挂载异常、容量二档拒绝、快照一期门禁、关机禁计算迁移）、以及前端三模式迁移向导 Playwright 自动化验收。  
> 对应 Cairn 套件：`TS-FS-VM-MIGRATION`（自动化代码：`xvirt-autotest/autotest/cases/stage_92_vm_migration.py`、`stage_92_migration_crash.py` 与 `xvirt-autotest/tools/ui_vm_migration_playwright.py`）。

---

## 1. 测试前置环境（双物理机实测基线）

- 管理中心：`192.168.30.50`（`admin` / `admin@xvirt`）
- 计算节点：`xvirt-node1`（`192.168.30.118`）、`xvirt-node2`（`192.168.30.168`），双机均在线（`connected`）
- 存储池拓扑（覆盖本地 + 共享 + Petrel 混合场景）：
  - `local-pool`（`xvirt-node1` 本地 Fulmar，`production`）
  - `local-pool`（`xvirt-node2` 本地 Fulmar，`production`）
  - 集群共享 Fulmar 池 A（如基于 iSCSI SAN 或 Petrel 共享卷构建，双机均已挂载 `is_accessible=1`，`production`）
  - 集群共享 Fulmar 池 B（可选第二共享池，用于验证同主机共享→共享、标准/高级多池分置与异池同名目录创建）
  - Petrel 裸卷存储池 `fulmar`（双机共享，`production`，用于验证共享盘计算迁移与离线 Fulmar↔Petrel 迁移）

---

## 2. 功能正向测试用例

| 用例编号 | 关联需求 | 场景分类 | 测试步骤与验证要点 | 预期结果 | 自动化映射 |
|---|---|---|---|---|---|
| `TC-MIG-01` | `REQ-CLU-012` AC-1/2 | 计算迁移（在线，全共享存储） | 1. 在 `node1` 创建 VM（VM 目录 + 系统盘在共享 Fulmar 池，或系统盘在 Petrel 裸卷池），开机并在客户机内写入校验文件与记录 `boot_id`；<br>2. 调 `GET /migrate/options` 验证 `modes.compute.supported=true` 且 `node2` 为 `compute_eligible=true`；<br>3. 发起 `mode="compute"` 迁至 `node2`。 | 任务成功；VM 迁至 `node2` 运行，源主机无 QEMU 进程；客户机未重启、数据校验一致；共享 VM 目录与盘路径未搬移、未删除。 | `stage_92` `mig.compute_live_shared` |
| `TC-MIG-02` | `REQ-CLU-019` AC-1 / `REQ-CLU-030` AC-1/2 | 离线存储迁移·标准模式 | 1. 在 `node1` 创建含 2 块盘（系统盘 + 数据盘）的关机 VM（位于本地 Fulmar），写入确定校验数据；<br>2. 发起 `mode="storage", layout="standard"` 迁至目标共享 Fulmar 池；<br>3. 校验源/目标文件系统目录与 DB，随后开机验证数据完整。 | VM 目录（`config.xml`/`nvram.fd`）与两块盘全部迁至目标池同一 `/datastore/<dst_seg>/<vm-uuid>/` 目录；DB `owner_datastore_*`、`nvram_path`、`vm_disk.file_path`/`datastore_id` 全更新；源池原目录清空删除；开机后两块盘数据字节一致。 | `stage_92` `mig.storage_offline_standard` |
| `TC-MIG-03` | `REQ-CLU-019` AC-1 / `REQ-CLU-030` AC-1/2 | 离线存储迁移·高级模式（异池分置与同名目录复用） | 1. 关机 VM 含 2 块盘（初始同在池 A）；<br>2. 发起 `mode="storage", layout="advanced"`：VM 目录迁至池 B，盘 1 迁至池 C（或保留池 A），盘 2 迁至池 B；<br>3. 再次高级迁移把盘 1 也迁至池 B（验证已存在同名目录直接复用）。 | 第一次迁移后池 C（或 A）与池 B 均存在同名 `/datastore/<seg>/<vm-uuid>/` 目录存放各自磁盘，配置/NVRAM 仅在池 B；第二次迁移复用池 B 已存在的 `<vm-uuid>` 目录，不覆盖配置与其他盘，原池空目录自动清理；开机正常且数据一致。 | `stage_92` `mig.storage_offline_advanced_dirs` |
| `TC-MIG-04` | `REQ-CLU-020` AC-1 / `REQ-CLU-030` AC-1/2 | 在线存储迁移·标准模式（原生 Fulmar `blockdev-mirror`） | 1. 在 `node1` 启动双盘 VM（位于本地 Fulmar），持续向盘写校验数据；<br>2. 发起 `mode="storage", layout="standard"` 迁至另一 Fulmar 池；<br>3. 验证 QMP `query-block` 切盘后仍使用原生 `fulmar` 块驱动，非 FUSE `file`；源端旧盘与空目录已删；客户机未重启且持续写入数据一致。 | 在线切换成功，业务不中断；`config.xml`、`nvram.fd` 与两块盘均落入新池；DB 完整更新；源旧盘释放；重启 VM 仍可正常引导。 | `stage_92` `mig.storage_online_standard` |
| `TC-MIG-05` | `REQ-CLU-020` AC-1 / `REQ-CLU-030` AC-1/2 | 在线存储迁移·高级模式（VM 目录与磁盘分离） | 1. 在 `node1` 启动双盘 VM；<br>2. 发起 `mode="storage", layout="advanced"`：仅将盘 2 迁至另一 Fulmar 池（VM 目录与盘 1 不动），验证异池同名目录创建；再单独更换 VM 目录至共享池（两块盘不动）。 | 两步在线迁移均成功，客户机不停机；异池同名目录正确创建并写入盘 2；VM 目录更换后 `lictor` 运行时 `config.xml` 路径同步更新、源目录清理、重启后仍可引导。 | `stage_92` `mig.storage_online_advanced` |
| `TC-MIG-06` | `REQ-CLU-019` AC-1 / `REQ-CLU-013` AC-1 | 离线整机迁移·标准模式（本地 Fulmar → 目标机本地 Fulmar，跨主机 `XVXFER`） | 1. 在 `node1` 本地池创建双盘关机 VM 并写入校验数据；<br>2. 发起 `mode="full", layout="standard", dest_host=node2, target_datastore=node2_local`；<br>3. 验证日志走跨主机稀疏传输 `XVXFER`，传输量显著小于逻辑盘容量；验证目标主机磁盘、VM 目录、`config.xml`、DB 更新及源主机目录清理；<br>4. 在 `node2` 开机校验两盘数据完整。 | 离线跨主机整机迁移成功；源主机 `node1` 磁盘与目录已清理；目标主机 `node2` 本地池创建原生 Fulmar 盘并落盘 `config.xml`/`nvram.fd`；开机成功且数据一致。 | `stage_92` `mig.full_offline_local_to_local` |
| `TC-MIG-07` | `REQ-CLU-019` AC-1 / `REQ-CLU-030` AC-1/2 | 离线整机迁移·高级模式 + 传输主机挂载拓扑优选 | 1. 在 `node1` 创建关机 VM（盘 1 在 `node1` 本地池，盘 2 在共享池 A）；<br>2. 发起 `mode="full", layout="advanced", dest_host=node2`：VM 目录与盘 1 迁往 `node2` 本地池，盘 2 保持共享池 A（或迁往另一共享池 B）；<br>3. 检查任务执行详情：共享池 A→B（或原地不变）优先走同机本地拷贝/零拷贝跳过，本地→本地走跨主机 `XVXFER`。 | 传输主机优选策略生效（不冗余经网络搬运共享盘）；目标主机各池目录与 DB 完全一致；`node2` 开机正常。 | `stage_92` `mig.full_offline_advanced_host_opt` |
| `TC-MIG-08` | `REQ-CLU-013` AC-1 / `REQ-CLU-030` AC-1/2 | 在线整机迁移·标准模式（方案一：NBD + `blockdev-mirror` + `migrate`，本地→本地） | 1. 在 `node1` 本地池启动双盘 VM（记录 PID 与持续写入校验数据）；<br>2. 发起 `mode="full", layout="standard", dest_host=node2, target_datastore=node2_local`；<br>3. 监控阶段推进：目标空盘与 `-incoming` → NBD 导出 → 源 `blockdev-mirror` → `migrate` 内存 → 优雅取消镜像与停 NBD → `migrate_finish` → 翻库与源端清理。 | 全程不停机完成跨主机本地→本地整机在线迁移；`node2` QEMU 接管运行且原生使用 Fulmar 块驱动；目标端 NBD 端口已关闭；`node1` QEMU 退出且旧盘/目录清理干净；重启 VM 数据与引导正常。 | `stage_92` `mig.full_online_standard_nbd` |
| `TC-MIG-09` | `REQ-CLU-013` AC-1 / `REQ-CLU-030` AC-1/2 | 在线整机迁移·高级模式（方案一：异池分置 + 共享盘跳过优化） | 1. 在 `node1` 启动双盘 VM（VM 目录 + 盘 1 在 `node1` 本地池，盘 2 在共享 Fulmar 池）；<br>2. 发起 `mode="full", layout="advanced", dest_host=node2`：VM 目录迁往共享 Fulmar 池，盘 1 迁往 `node2` 本地池（在 `node2` 本地池建同名 `<vm-uuid>` 目录），盘 2 保持共享 Fulmar 池不动。 | 仅盘 1 走 NBD + `blockdev-mirror`，盘 2 自动跳过镜像（零磁盘拷贝，走 Fulmar 所有权交接）；VM 目录搬至共享池；`node2` 无中断运行且源 `node1` 本地残留清理干净。 | `stage_92` `mig.full_online_advanced_mixed` |
| `TC-MIG-10` | `REQ-CLU-019` AC-1 | 离线跨后端迁移（Fulmar ↔ Petrel 裸卷） | 1. 关机 VM 从本地 Fulmar 高级迁移数据盘至 Petrel 裸卷池（VM 目录留 Fulmar）；<br>2. 再将该 Petrel 数据盘离线迁回 Fulmar 池。 | 双向迁移均成功，`petrel-disks.json`、`config.xml` 与 `vm_disk` 记录准确切换，开机数据一致，旧卷/旧盘无残留。 | `stage_92` `mig.offline_fulmar_petrel_roundtrip` |
| `TC-MIG-14` | `REQ-CLU-019` | 关机存储迁移拷贝途中平台服务崩溃（文件 → Petrel、Petrel → 文件） | 1. 关机 VM 的数据盘写入几 GiB 随机数据；<br>2. 发起关机存储迁移，迁移日志到 `TRANSFERRING` 后强杀平台服务再拉起；<br>3. 等自动收尾，核对磁盘位置、VM 目录和 Petrel 卷，开机再关机，然后再迁一次；<br>4. 换成从 Petrel 搬回文件，重做一遍。 | 不停在 `NEEDS_MANUAL`；磁盘位置和迁移前一样，没有残留的文件和卷；能开机；再迁一次成功，数据一致。 | `stage_92` `mig.offline_crash_petrel` |
| `TC-MIG-15` | `REQ-CLU-019` | 关机整机迁移（本地 → 本地，跨主机）拷贝途中平台服务崩溃 | 同上，迁到 `node2` 的本地池。 | 同上；没迁成时 `node2` 上没有虚拟机目录，再迁一次成功后 `node1` 上没有。 | `stage_92` `mig.offline_crash_full` |
| `TC-MIG-16` | `REQ-CLU-019` | 在线更换 UEFI 虚拟机的所属存储，之后客户机改启动项 | 1. UEFI 虚拟机运行中，做一次更换所属存储的在线存储迁移；<br>2. 迁移后在客户机里用 `efibootmgr` 加一个启动项；<br>3. 关机再开机，查看启动项。 | 旧目录里没有 `nvram.fd`；`query-block` 里 `pflash1` 是新目录的文件；新加的启动项还在。 | 手工 |
| `TC-MIG-17` | `REQ-CLU-019` | 大盘在线存储迁移超过 2 小时 | 数据盘写满到拷贝需要 2 小时以上（可以限速），做在线存储迁移。 | 不因超时失败，切盘成功，数据一致；中途取消能停下。 | 手工 |

`TC-MIG-11`～`TC-MIG-13`（带分叉快照树的关机、在线迁移，内存快照跨主机恢复）没有写进这份规范，步骤见 `stage_92_vm_migration.py`。

---

## 3. 异常、前置门禁与回滚测试用例

| 用例编号 | 关联需求 | 场景 | 测试步骤 | 预期结果 | 自动化映射 |
|---|---|---|---|---|---|
| `TC-MIG-N01` | `REQ-CLU-012` | 关机 VM 禁止计算迁移 | 对关机（`shutoff`）VM 调 `GET /migrate/options` 与 `POST /migrate` (`mode="compute"`)。 | `options` 返回 `modes.compute.supported=false`（原因含“仅支持运行中”）；`POST` 返回 400/VM_NOT_RUNNING 拒绝。 | `stage_92` `mig.guards_matrix` |
| `TC-MIG-N02` | `REQ-CLU-012` | 含本地盘/本地 VM 目录的运行中 VM 禁止计算迁移 | VM 目录或任一磁盘在本地 Fulmar 时发起 `mode="compute"`。 | `options` 标明目标主机 `compute_eligible=false` 且给出缺失共享存储名；`POST` 拒绝并提示改用整机迁移或先做存储迁移。 | `stage_92` `mig.guards_matrix` |
| `TC-MIG-N03` | `REQ-CLU-017` | 目标主机 CPU 不兼容拦截 | 配置与目标主机不兼容的命名 CPU 型号（如 Intel 集群配 `EPYC` 或不满足基线）后查询 `options` 与发起迁移。 | `eligible_hosts` 中不兼容主机标 `compute_eligible=false` / `full_eligible=false` 并附具体 CPU 不兼容原因；`POST` 拒绝。 | `stage_92` `mig.guards_matrix` |
| `TC-MIG-N04` | `REQ-CLU-012` / `REQ-CLU-030` | 目标主机离线 / 维护模式 / 存储池挂载异常（`is_accessible=0`）拦截 | 模拟/查询维护或断连主机，以及 `host_datastore.is_accessible=0` 或非 `production`（`backup`/`cache`）存储池。 | 不健康主机不具备迁移资格；挂载异常或备份/缓存存储池不出现在候选列表，直接传其 UUID 调 `POST` 被后端拒绝。 | `stage_92` `mig.guards_matrix` |
| `TC-MIG-N05` | `REQ-STO-035` / `REQ-STO-032` | 非 `owner_capable` 池作 VM 目录 & 容量超第二档阈值拦截 | 1. 尝试将 VM 目录（或标准模式目标池）设为 Petrel 裸卷池；<br>2. 将某目标 Fulmar 池第二档容量阈值临时下调低于当前使用率，查询 `options` 并尝试迁入。 | Petrel 作所属存储被拒绝；超第二档阈值池在 `options` 中带 `disabled` 原因且 `POST` 被强拦截拒绝（测试后恢复阈值）。 | `stage_92` `mig.guards_matrix` |
| `TC-MIG-N06` | `REQ-STO-029` | 一期带快照虚拟机存储/整机迁移门禁 | 为 VM 创建一个用户快照，再分别尝试存储迁移与整机迁移。 | `options` 返回 `has_snapshots=true`；存储迁移与整机迁移在后端清晰拒绝，提示「当前版本暂不支持带快照的虚拟机迁移，请先删除或合并虚拟机快照后再执行迁移」；删除快照后迁移恢复正常。 | `stage_92` `mig.snapshot_phase1_guard` |
| `TC-MIG-N07` | `REQ-CLU-013` / `REQ-CLU-014` | 整机迁移失败/取消回滚不污染源端与目标端 | 传入不可达迁移网段或中途取消整机在线迁移。 | 任务失败/取消；源 VM 保持运行且仍在源主机/源盘；目标主机无残留 QEMU、无残留 NBD 监听、无残留新盘文件或空目录；DB 未发生漂移。 | `stage_92` `mig.full_online_rollback` |

---

## 4. Playwright UI 端到端自动化测试用例

脚本：`xvirt-autotest/tools/ui_vm_migration_playwright.py`（通过 `stage_92_vm_migration.py` 调度执行，启用 `UiGuard` 断言 0 `pageerror`、0 原生弹窗、0 `/api/*` 5xx、0 禁用厂商术语，并留存逐步截图）。

| 用例编号 | UI 验证场景 | 验证断言 |
|---|---|---|
| `TC-MIG-UI-01` | 三模式向导可见性与门禁展示（关机 VM & 带快照 VM） | 1. 对关机 VM 打开迁移向导：「计算迁移」单选框处于禁用态并显示「仅支持运行中虚拟机」原因；「存储迁移」与「整机迁移」可选；<br>2. 对带快照 VM 打开向导：存储迁移/整机迁移显示一期快照拦截提示。 |
| `TC-MIG-UI-02` | 存储迁移向导（标准模式 ↔ 高级模式切换 + 真实执行） | 1. 切换到「存储迁移」，先验证**标准模式**下仅列出本机挂载健康的 `production` Fulmar 池（不出现备份/缓存/Petrel 池）；<br>2. 切换到**高级模式**，分别选择 VM 目录与单块虚拟磁盘的不同目标池，提交任务并在底部任务栏观测完成；<br>3. 刷新后核对 VM 详情所属存储与各磁盘路径与后端实况一致。 |
| `TC-MIG-UI-03` | 整机迁移向导（先选主机 → 再选存储池标准/高级模式 + 在线整机真实执行） | 1. 对运行在本地池的 VM 选择「整机迁移（计算 + 存储）」；<br>2. Step 2 核对候选主机列表展示在线状态与 CPU 兼容性，选中目标主机 `node2`；<br>3. Step 3 验证仅列出 `node2` 挂载且状态正常的存储池，切换标准/高级模式检查交互后提交**在线整机迁移**；<br>4. 底部任务栏跟踪任务成功，刷新库存树确认 VM 已归属 `node2` 且保持运行状态。 |
| `TC-MIG-UI-04` | 计算迁移向导（共享存储运行中 VM 真实执行） | 1. 对全共享存储运行中 VM 选择「计算迁移」；<br>2. Step 2 核对仅满足在线 + CPU 兼容 + 共享存储挂载健康的 `node2` 可选；<br>3. 跳过存储步骤直接确认摘要并提交，验证迁移成功且无报错。 |

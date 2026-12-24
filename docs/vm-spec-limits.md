# 虚拟机硬件规格最大值与边界校验规范（Ferrostack 1.0）

- **状态**：已确认 v1.0（配套 Cairn 需求：`REQ-VM-086`）
- **适用组件**：`ferrovirt`（权威参数校验与 PCI/总线地址分配）、`lictor`（QEMU 启动参数生成与运行期防线）、`legatus`（离线 `config.xml` 生成）、`xvirt-client`（新建向导与编辑表单边界提示）。
- **底层平台基线**：`Ubuntu 26.04 LTS`（Linux 7.0 KVM：`KVM_CAP_MAX_VCPUS = 4096`、`KVM_CAP_MAX_VCPU_ID = 16384`、`KVM_CAP_NR_MEMSLOTS = 32764`）+ 自研 `QEMU 11.1.1`（`pc-q35-10.0/11.1`、`pc-i440fx`）+ `Fulmar` / `Petrel` / `XFS` / `NFS`。

---

## 1. 单虚拟机规格最大值总表

| 规格维度 | vSphere 8.0 U3 参考 | Proxmox VE 8/9 参考 | **Ferrostack 1.0 正式最大值** | 最小值 / 步长 | 机型与前置约束 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **vCPU（常规默认，无 vIOMMU）** | 768 | 受宿主机/QEMU 约束 | **255** | 1 / 1 | `q35` / `pc-i440fx` 通用；使用全内核态 `kernel-irqchip=on`，中断延迟最低 |
| **vCPU（启用 vIOMMU / x2APIC）** | 768 | 受宿主机/QEMU 约束 | **512** | 1 / 1 | **仅 `q35`**；`max_vcpu > 255` 自动启用 `kernel-irqchip=split` + `intel-iommu (intremap=on, eim=on)`；`pc-i440fx` 硬限 ≤ 255 |
| **vCPU 拓扑（Sockets / Threads）** | — | — | `sockets ≤ 16`、`threads ∈ {1, 2}` | 1 | `sockets × dies × cores × threads == max_vcpu`；`vcpu ≤ max_vcpu` |
| **单虚拟机内存容量（含 `max_memory`）** | 24 TiB | 受宿主机物理内存约束 | **16 TiB**（`16,384 GiB` / `16,777,216 MiB`） | BIOS `128 MiB` / UEFI `256 MiB` | `lictor` 对 KVM 虚拟机自动附加 `host-phys-bits=on`，突破 40-bit（1 TiB）物理地址宽度限制 |
| **内存热插槽（`pc-dimm` slots）** | 支持热添加 | 支持热添加 | **32 槽** | 步长 `128 / 256 MiB` | `legatus` 生成 `<maxMemory unit="KiB" slots="32">`，ACPI 上限 255 |
| **虚拟 NUMA 节点（vNUMA `vNodes`）** | 16（`vCPU > 8` 自动对称切分） | 8（手动 `numa0..7`） | **16 个 vNode** | 单节点 `≥ 1 vCPU` 且 `≥ 512 MiB` | `vCPU ≤ 8` 且未超单物理节点默认 1（UMA）；跨物理节点对称切分，各节点 vCPU/内存之和等于总规格 |
| **单 VM 磁盘总数（全部总线合计）** | 256 SCSI + 60 NVMe | 31+16+6+4 | **64 块**（含光驱） | 0 | 1.0 单 `virtio-scsi` 控制器零改造直达 64 块；2.0 扩至 4 控制器可达 256 块 |
| └─ **VirtIO-SCSI 磁盘** | 256（4×64 PVSCSI） | 31（`scsi0..30`） | **64 块** | — | 仅占 1 个 PCIe 槽，支持热插拔、TRIM/Discard、多队列，多盘场景首选 |
| └─ **VirtIO-Blk / Petrel 盘** | — | 16（`virtio0..15`） | **`q35`: 32 块** / **`pc-i440fx`: 16 块** | — | 每盘占 1 个 PCIe/PCI 槽；`pc-i440fx` 需与网卡、直通设备共享 `pci.0` 槽位 |
| └─ **SATA 磁盘（含光驱）** | 120（4×30 AHCI） | 6（`sata0..5`） | **6 块** | — | `q35` 内置单 `ich9-ahci` 控制器硬件固定 6 端口（`ide.0..5`） |
| └─ **IDE 磁盘（含光驱）** | 4 | 4（`ide0..3`） | **`q35`: 0（禁止）** / **`pc-i440fx`: 4 块** | — | 对齐 `REQ-VM-021 AC-2`；`pc-i440fx` PIIX3 固定 2 通道 × 2 单元 |
| └─ **光驱（CD-ROM）** | 4 | 4 | **4 个** | — | 计入对应总线的设备配额 |
| **单块磁盘最大容量** | 62 TiB（VMDK） | 取决于后端（16~64 TiB） | **64 TiB**（`65,536 GiB`） | `1 GiB` / 步长 `1 GiB` | `> 2 TiB` 须客户机 GPT 分区；`Fulmar`（48-bit 4K 块号）/`Petrel`/`XFS`/`qcow2` 均满足；64 KiB CBT 位图仅 128 MiB |
| **虚拟网卡数量（vNIC）** | 10 | 32（`net0..31`） | **`q35`: 32 块** / **`pc-i440fx`: 8 块** | 0 | 每块网卡占 1 个 PCIe/PCI 槽（`virtio`/`e1000e`/`e1000`/`rtl8139`） |
| **PCIe / GPU 直通设备（VFIO）** | 16 | 受 IOMMU 组限制 | **8 个** | 0 | 每个占 1 个独立 `pcie-root-port`；与内存分层（`memtier`）互斥 |
| **单 VM 快照总数** | 32 | — | **32 个** | 0 | 防止快照链过深导致读放大与合并/删除耗时失控 |
| **运行期热插拔预留 `pcie-root-port`** | — | — | **8 个空闲口** | — | `q35` 下运行期热插 VirtIO-Blk/网卡/直通设备必须落入空闲 root port（`SPARE_ROOT_PORTS = 8`） |

---

## 2. QEMU / KVM 关键实现与边界约束

### 2.1 `vCPU > 255` 与 vIOMMU 自动联动
1. 当 `max_vcpu ≤ 255` 且未显式启用 `viommu` 时，维持默认 `kernel-irqchip=on`，不注入 `intel-iommu`，避免给常规虚拟机增加用户态 IOAPIC 路径开销。
2. 当 `max_vcpu ∈ [256, 512]` 时：
   - 必须为 `q35` 机型（`pc-i440fx` 直接拒绝，返回结构化参数错误）；
   - 若调用方显式传 `viommu: false`，控制面直接拒绝；否则自动置 `viommu = true`；
   - `legatus` 在 `config.xml` `<devices>` 中写入 `<iommu model="intel"><driver intremap="on" eim="on"/></iommu>`；
   - `lictor` 启动 QEMU 时（不论由 `<iommu>` 显式触发还是 `vcpus > 255` 防御触发）自动向 `-machine` 追加 `kernel-irqchip=split`，并附加 `-device intel-iommu,intremap=on,eim=on`。

### 2.2 16 TiB 大内存与 `host-phys-bits=on`
- `lictor` 在生成 x86_64 KVM 的 `-cpu` 参数时，若特性列表中未显式指定 `host-phys-bits` 或 `phys-bits`，自动追加 `host-phys-bits=on`，确保 `host-passthrough` 及 `custom` CPU 模型（如 `Haswell-noTSX`）均可使用宿主机完整物理地址位宽，消除默认 40-bit（1 TiB）封顶问题。
- 内存热插拔 `slots` 统一提升至 `32`，兼顾最大 16 TiB 在线扩容粒度与 ACPI 槽位开销。

### 2.3 PCIe / PCI 槽位硬边界防护
- **`q35`（`RootPortPool`）**：`pcie.0` 上 `0x00`（MCH）、`0x01`（主显）、`0x1f`（ICH9 LPC/AHCI/SMBus）为系统保留槽，`pcie-root-port` 仅允许使用 `0x02..0x1e`（29 槽 × 8 function = 最多 **232** 个 root port），满额时显式报错，严禁越界撞入 `0x1f`。
- **`pc-i440fx`（`PciBusZeroPool`）**：`pci.0` 上 `0x00`（Host Bridge）、`0x01`（PIIX3）、`0x02`（主显）为保留槽，其余设备分配严格校验 `slot ≤ 0x1f`，越界时显式拒绝并提示切换至 `q35` 机型。

---

## 3. 权威校验归属与前后端一致性

- **控制面权威校验**：统一收口在 `ferrovirt/src/service/vm_limits.rs`，覆盖创建（`vm_create.rs`）、编辑/热插拔（`vm_update_db.rs`）、vNUMA 放置（`resource_plan.rs`）和快照创建（`snapshot.rs`）。
- **只管新建的虚拟机和这次改动的内容**（2026-12-23，流水线通过，未上真机验证）：随主机纳管进来的、从存储上注册的虚拟机可能本来就超出上限，例如没写 `<topology>` 的 `config.xml` 是每个 vCPU 一个插槽。它们保持原样，照库重新生成配置时不再查上限；编辑时只查这次改的项目。克隆、从快照部署算新建，要在上限之内。
- **拓扑始终和 vCPU 总数对得上**：`sockets × dies × cores × threads` 不等于最大 vCPU 数时 QEMU 不启动。给的拓扑对不上时，先当没有 die 再算一次，还不行就全部算作一个插槽的核。编辑时库里存的就是调整后的值，和 `config.xml` 一致。
- **节点侧防御校验**：`lictor/lictor/support/qemu_command.py` 在生成 QEMU 命令行前兜底校验 `pc-i440fx` 禁止 `> 255 vCPU` 及 `q35` 禁止 IDE 总线。
- **Web 控制台同步**：`xvirt-client/src/constants/vmLimits.js` 集中定义与后端完全一致的上限常量，统一替换 `NewVmWizard.jsx` 与 `EditVmDialog.jsx` 中的分散硬编码数值。

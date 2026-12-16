# OVA 导入导出测试用例

> 对应设计：`docs/vm-ova-import-export-design.md`（DOC-521C414A7F）§9.2 T01–T16；需求 REQ-OVA-001～010。
> 自动化：xvirt-autotest Stage 44（工具层 `aegis.*`）+ Stage 95（平台与界面 `ova.*`）。
> 状态：v0.1，2026-12-15。用例和自动化代码已写，**都没在真机上跑过**。

## 1. 范围与约定

| 维度 | 覆盖 |
|---|---|
| 包的来源 | 本系统导出（QEMU 平台 qcow2、VMware 平台 streamOptimized VMDK）；VMware 风格（ovftool 4.x 各版本习惯）；VirtualBox 风格；真实 VMware 导出样本（可选） |
| 包的形态 | 单盘 / 多盘；OVF 1.0 / 2.0；清单 SHA1 / SHA256 / SHA512 / 无清单；gzip 压缩成员；成员乱序、清单在 OVF 前 |
| 部署位置 | 本机（目标主机能读源池，route=local）；跨节点（route=remote，源主机解码直传）；共享池（另一节点本机读取） |
| 导出目标 | 存储池；浏览器下载 |
| 入口 | 接口；管理中心界面（主机右键导入、虚拟机右键导出、存储浏览器 .ova 行） |
| 异常 | 坏包、计划校验、传输中断重试、取消、幂等与防篡改 |

约定：

- 测试样本都在测试主机上现场生成（`xvirt-autotest/tools/ova_sample_gen.py`），盘内容由种子确定，首尾各 1 MiB + 中间若干块有数据，其余稀疏；每块盘的逻辑 SHA-256 由生成器给出，导入后逐字节核对。
- 生成器自写 streamOptimized VMDK（压缩 grain、GT/GD 标记、页脚），与平台 aegis-img 写出代码无关；主机有 qemu-img 时用它读回自检。
- “无残留”统一指：目标池没有该虚拟机名的目录或盘、没有 `.ova-recv.*` 接收工作文件、没有 `*.ova.part` 临时文件、`/var/lib/legatus/ova/<task>.json` 主机日志已摘除。
- 导入后虚拟机一律关机，网卡只建显式映射的，且默认断开。

## 2. 第三方样本档案

| 档案 | 模拟对象 | 要点 | 预期提示 |
|---|---|---|---|
| `vmware_bios_lsilogic` | ovftool 4.x / vmx-13 | OVF 1.0，LSI Logic SCSI + IDE 光驱，VmxNet3 + E1000 两块网卡两个网络，SHA256 清单，容量单位 `byte * 2^30`，vmw:Config / CoresPerSocket / VMCI / 显卡 | CONTROLLER_REMAP、OPTICAL_EMPTIED |
| `vmware_efi_pvscsi` | vmx-19（老 ovftool 用 SHA1） | `vmw:Config firmware=efi`，PVSCSI + SATA(AHCI) 各挂一盘，SHA1 清单，容量单位 `byte * 2^20`，软驱、串口 | CONTROLLER_REMAP、MANIFEST_WEAK、FLOPPY_DROPPED |
| `vmware_ovf2_sha512` | OVF 2.0 | 2.0 命名空间，SHA512 清单，磁盘成员倒序，容量单位 `byte` | CONTROLLER_REMAP |
| `vmware_gzip` | `ovftool --compress` | 磁盘成员 `ovf:compression="gzip"` | CONTROLLER_REMAP |
| `vmware_no_manifest` | 手工重打包 | 没有 .mf | MANIFEST_ABSENT |
| `vmware_ovf_not_first` | 手工重打包 | 清单排在 OVF 前 | OVF_NOT_FIRST |
| `virtualbox` | VirtualBox 7 | vbox:Machine 可选节，AHCI + PIIX4，清单在最后 | — |
| `bad_digest` | 篡改 | 清单里磁盘摘要改一位 | 拒绝（OVA_INTEGRITY_FAILED） |
| `external_href` | 恶意 | 磁盘 href 为 http:// | 拒绝（OVA_UNSAFE_MEMBER） |
| `traversal` | 恶意 | 成员名 `../x.vmdk` | 拒绝（OVA_UNSAFE_MEMBER） |
| `missing_disk` | 损坏 | References 有、tar 里没有 | 拒绝（DISK_MISSING） |
| `multi_vm` | 不支持 | VirtualSystemCollection 两台 | 拒绝（MULTI_VM） |
| `dup_ref` | 损坏 | 两块 Disk 引用同一 File | 拒绝（DUPLICATE_REFERENCE） |
| `truncated` | 损坏 | 归档在磁盘成员中途截断 | 拒绝 |

提示列是“至少包含”，实际还可能出现 DEVICE_DROPPED、NETWORK_UNMAPPED、NIC_MODEL_REMAP 等。

## 3. 自动化用例（Stage 95）

| 编号 | 用例 ID | 内容 | 设计 | 需求 |
|---|---|---|---|---|
| TC-OVA-01 | `ova.import_contract` | 自产两盘 OVA 本机导入：预览不露宿主路径；route=local；缺幂等键 4xx；篡改 plan_hash → OVA_PLAN_STALE；同键重放同任务；逐盘一致；无主机日志 | T09/T12 | 006/008 |
| TC-OVA-02 | `ova.cross_host_import` | OVA 在 node1 本机池 → node2：route=remote、源主机 node1；逐盘一致；node2 无 OVA 副本与接收工作文件；node1 无中间盘 | T10 | 007 |
| TC-OVA-03 | `ova.cross_host_retry` | 16 MiB/s 限速传 160 MiB 满盘，中途 kill -9 发送进程，整盘重传后成功 | T11 | 007 |
| TC-OVA-04 | `ova.export_pool_roundtrip` | 关机虚拟机导出到池：同键重放、不覆盖已有文件、发布结果可再预览、回导一致 | T08/T09 | 005 |
| TC-OVA-05～11 | `ova.foreign_local.<档案>` | 第 2 节 7 个正常档案逐个本机部署：预览格式 VMDK、容量、提示码、固件识别、网卡数；映射一块网卡（断开）其余不建；导入后 CPU/内存/固件/网卡/逐盘摘要；源包不变 | T16 | 006/008 |
| TC-OVA-12 | `ova.foreign_cross.vmware_efi_pvscsi` | UEFI 两盘 VMware 包跨节点部署 | T16/T10 | 006/007 |
| TC-OVA-13 | `ova.foreign_cross.vmware_gzip` | gzip 压缩成员跨节点部署（源主机解压 + 解码后直传） | T16/T10 | 006/007 |
| TC-OVA-14 | `ova.malformed_rejected` | 第 2 节 7 个坏包逐个：预览 / 计划 / 执行某一步被拒；预览已标阻断项时计划接口必须 HTTP 422，`error_params.item` 为原始阻断项代码、`error_code` 按代码映射（OVA_* 原样，DISK_MISSING/NO_DISK/DUPLICATE_REFERENCE→OVA_SOURCE_INVALID，其余→OVA_UNSUPPORTED）；不留虚拟机与文件；有任务时无主机日志 | T05/T06 | 006/008 |
| TC-OVA-15 | `ova.self_vmware_cross` | 两盘虚拟机以 VMware 平台导出（OVF 第一、带清单、vmx 系统类型、streamOptimized），跨节点部署，逐盘与源一致，CPU/内存/固件往返一致 | T09/T10 | 005/007 |
| TC-OVA-16 | `ova.self_qemu_cross` | 同上，QEMU 平台（qcow2） | T09/T10 | 005/007 |
| TC-OVA-17 | `ova.self_shared_pool_other_node` | 导出到两节点共享池，在 node2 部署走 route=local（不经网络） | T09 | 006/007 |
| TC-OVA-18 | `ova.export_download` | 下载导出：预计算长度；无票据 / 带 Range 被拒；票据只在 Cookie、响应体不含原值；流长度 = 预计算；首成员为 OVF；票据只能用一次；任务 SENT | T07 | 005/008 |
| TC-OVA-19 | `ova.cross_host_cancel` | 跨节点传输中取消：任务非成功结束；无虚拟机、无残留、两端无主机日志；发送进程退出 | T11 | 007/008 |
| TC-OVA-20 | `ova.plan_validation` | 计划拒绝：未知网络、未知网卡、漏盘、多出的盘、q35 上 IDE、非法机型；未确认提示的提交被拒；不建虚拟机 | T12 | 006/008 |
| TC-OVA-21 | `ova.vmware_samples` | 真实 VMware 导出样本（配置 `ova.vmware_samples` 才跑）：本机 + 跨节点部署，核对固件 | T16 | 006/007 |
| TC-OVA-22 | `ova.ui_import_vmware_local` | 界面：主机右键“导入 OVA...”→ 浏览池选文件 → 预览 → 名称为空不能下一步 → 磁盘 VirtIO → 映射网卡（默认断开）→ 确认页 route=local、提示未勾不能导入 → REGISTERED；接口回查名称与逐盘摘要 | T15 | 009/006 |
| TC-OVA-23 | `ova.ui_import_vmware_cross` | 界面：UEFI 两盘 VMware 包导入到 node2，确认页显示“跨主机直传” | T15 | 009/007 |
| TC-OVA-24 | `ova.ui_import_self_cross` | 界面：自产 OVA 跨节点部署 | T15 | 009/007 |
| TC-OVA-25 | `ova.ui_import_blocked` | 界面：路径穿越包预览出阻断项，“下一步”不可用且显示原因；不产生导入任务 | T15 | 009/006 |
| TC-OVA-26 | `ova.ui_export_pool_vmware` | 界面：虚拟机右键“导出 OVA...”，两个平台选项都在；非法路径不能提交；VMware 平台导出到池 → PUBLISHED；接口再导入逐字节一致 | T15 | 009/005 |
| TC-OVA-27 | `ova.ui_export_download_qemu` | 界面：导出到浏览器下载 →“开始下载”→ 浏览器保存 .ova，首成员为 OVF → 任务 SENT | T07/T15 | 009/005 |
| TC-OVA-28 | `ova.export_running_and_busy_guards` | 导出门禁与互斥：运行中 VM `options` 禁导且 POST 4xx；非法路径返回 400 `OVA_BAD_DESTINATION`，Petrel 池返回 422 `OVA_UNSUPPORTED`；同键异参返回冲突；导出持锁期间开机源 VM 被拒或排队，源 VM 保持关机 | T12/M08 | 004/005/008 |
| TC-OVA-29 | `ova.source_replaced_and_arch_guard` | 导入安全门禁：预览后替换源文件旧计划失效；重名 VM 拒绝；Petrel 所属池返回 422 `OVA_UNSUPPORTED`；显式 ARM64 架构预览保留并在 x86_64 主机建计划前以 422 `OVA_UNSUPPORTED` 阻断 | T04/T06 | 001/006/008 |
| TC-OVA-30 | `ova.boot_imported_linux_vm` | 真实可启动 Linux 客户机导出为 QEMU(qcow2) 与 VMware(vmdk) OVA → 本机/跨节点导入 → 真实开机启动递增 `boot_count` 且 ext4 载荷 SHA-256 一致 | T09/T16 | 006/007/010 |
| TC-OVA-31 | `ova.ui_browser_entry_and_taskdock` | 界面：存储浏览器 `.ova` 行“导入 OVA”直达预览步 → 导入至 REGISTERED → “打开虚拟机” → 刷新页面后经底部任务栏 OVA 链接重开任务详情 | T15/M11 | 009/006 |
| TC-OVA-32 | `ova.ui_running_export_guard_and_cancel` | 界面：运行中 VM 打开导出对话框展示禁用原因且按钮禁用；跨主机大盘导入中点击“取消任务”收敛并两端零残留 | T15 | 009/008 |

工具层（Stage 44 `aegis.*`）涵盖：export-ova / import-ova 往返、第三方包构造与恶意包、--verify、限速、中断清理，以及新增的 `aegis.export_ova_qcow2_stream`（QCOW2 v3 顺序流、`--size-fd`、全零/非整簇边界、`qemu-img check/compare`）与 `aegis.import_ova_print_ovf_and_real_gzip`（`--print-ovf` 原文比对、`--list` v2 架构元数据、`--source-fd` 与真实 gzip 压缩成员直接转换）。

运行前提：管理中心 + 至少两台同集群计算主机（Stage 92 的 `_ensure_mig_env`：各自本机 Fulmar 池 + 两节点共享池）；主机装有支持 `full_send/full_recv` 的 aegis-tools（否则跨节点用例跳过）；界面用例需要 Playwright 执行环境（同 Stage 75/92）。

## 4. 人工用例（真机环境，不自动化）

| 编号 | 内容 | 判定 |
|---|---|---|
| TC-OVA-M01 | 用本系统 VMware 平台导出的 OVA 在 vSphere 8 / ESXi 7（“部署 OVF 模板”）和 ovftool 4.6 上部署 | 部署成功无报错；虚拟机能开机进系统；盘数、容量一致 |
| TC-OVA-M02 | vSphere 8 / ESXi 7 / Workstation 17 各导出一个 Linux（BIOS）和一个 Linux（UEFI）虚拟机，本机与跨节点导入 | 导入成功；按提示把盘改成 SATA 后能开机；改 VirtIO（客户机有驱动时）能开机 |
| TC-OVA-M03 | VMware 导出的 Windows Server 2022（UEFI + 安全启动） | 导入后 SATA 盘能启动；安全启动密钥不带入，界面有 SECURE_BOOT_KEYS 提示 |
| TC-OVA-M04 | 带 vApp 属性 / EULA / 签名证书（.cert）的厂商设备包 | 预览显示 OVF_PROPERTIES_IGNORED、EULA_PRESENT、签名未验证提示，确认后能导入 |
| TC-OVA-M05 | 100 GiB 以上大盘、10 块盘的包，跨节点导入 | 完成时间与限速吻合；源 / 目标主机内存不随盘大小增长；无残留 |
| TC-OVA-M06 | 跨节点导入过程中重启管理中心 | 恢复循环把任务收尾为失败或续完；两端无残留 |
| TC-OVA-M07 | 跨节点导入过程中重启目标主机代理 / 断开迁移网络 | 重试 2 次后失败，错误码 OVA_TRANSFER_LOST；目标无接收工作文件 |
| TC-OVA-M08 | 导出期间开机 / 改配置源虚拟机 | 开机、改配置任务被拒或因虚拟机锁排队，导出期间源虚拟机保持关机、配置不变（`OVA_SOURCE_VM_BUSY` 只在导出未关机的虚拟机时返回） |
| TC-OVA-M09 | 非管理员用户查看他人 OVA 作业、领取他人下载票据 | 拒绝 |
| TC-OVA-M10 | Chrome / Firefox / Edge 下载 20 GiB 导出，中途关闭标签页 | 下载中断后任务结束，源主机无残留进程和临时文件 |
| TC-OVA-M11 | 存储浏览器里 .ova 行的“导入 OVA”入口、单机模式虚拟机列表的导入导出入口 | 与管理中心向导行为一致 |
| TC-OVA-M12 | 中 / 英界面切换下的向导、确认项、错误信息 | 文案完整，无未翻译键 |

## 5. 真实 VMware 样本接入

把真实导出的 OVA 上传到 node1 本机池（存储浏览器“上传”），然后在测试配置里加：

```json
"ova": {
  "vmware_samples": [
    {"path": "ova-samples/centos7-esxi7.ova", "firmware": "bios", "cross": true},
    {"path": "ova-samples/win2022-vsphere8.ova", "firmware": "uefi", "cross": false}
  ]
}
```

TC-OVA-21 逐个做本机（和可选的跨节点）部署，核对固件。

## 6. 本版加的前端测试锚点

为界面用例在 xvirt-client 加了 `data-testid`，不改行为：

- 导入向导：`ova-step-<i>`、`ova-pane`、`ova-browse`、`ova-source`、`ova-preview`（data-disks/nics/firmware/blockers/warnings/mapping）、`ova-preview-disk`、`ova-host`、`ova-owner`、`ova-name`、`ova-cpus`、`ova-memory`、`ova-firmware`、`ova-machine`、`ova-unresolved`、`ova-disk-<i>`（-boot/-ds/-bus/-prov）、`ova-nic-<i>`（-net/-model/-connected）、`ova-confirm`（data-route/src-host/dst-host/plan-hash）、`ova-accept-<code>`、`ova-error`、`ova-blocked-reason`、`ova-back`、`ova-next`、`ova-submit`、`ova-close`。
- 导出对话框：`ova-export-platform-<id>`、`ova-export-dest-download|datastore`、`ova-export-ds`、`ova-export-path`、`ova-export-accept-<code>`、`ova-export-error`、`ova-export-submit`、`ova-export-close`。
- 作业面板：`ova-job-panel` 增加 data-operation / data-vm-uuid / data-result-path；`ova-job-download`、`ova-job-open-vm`、`ova-job-error`。
- 存储浏览器：左侧池节点 `data-ds-id` / `data-ds-name`，选择模式确认按钮 `ds-pick-confirm`。

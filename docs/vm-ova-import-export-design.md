# 虚拟机 OVA 导入与导出详细设计

> FerroStack · 评审稿 v1.0 · 2026-12-15 · 上级需求 `REQ-VM-079`
>
> 依据《OVA导出和导入.pptx》第 2～5 页。Cairn 对 1.0 的决定为 deferred，人工评审建议 1.1。本文用于实施评审，未改变版本承诺。第 10 节列出子需求、工作项与交付顺序。

## 1. 用户操作与交付边界

用户从虚拟机选择 **导出 OVA**，先选将在什么平台使用，再选下载到本机或保存到存储池。导入时，从存储池选择一个已有的 OVA 文件，预览配置，指定计算主机、所属存储、每块盘的目标池和网络。成功后得到一台关机的新虚拟机，源文件可重复使用。

| PPT 位置 | 用户可见行为 | 实施约束 | 验收场景 |
|---|---|---|---|
| 第 2、3 页 | 不选平台或选 QEMU 时包内为 QCOW2，选 VMware 时为 VMDK | 源格式与包内格式分离。OVF、清单和所有磁盘共用一个顺序写出器 | T02、T03 |
| 第 2、3 页 | 导入前可查看 OVF 硬件配置、BIOS/UEFI 和架构 | 独立提取原始描述符，按引用关系建模。缺架构按 x86_64 处理，保留 ARM64 扩展 | T01、T04 |
| 第 2、3 页 | 普通和压缩成员都可直接转换 | VMDK/QCOW2 输入，工具可指定多种目标格式，平台强制 RAW。禁止先解包再转换 | T05、T06 |
| 第 4 页 | 可直接下载，或在指定池得到可复用的 OVA | 下载链路不落归档。存池只写目标池的一份文件，完成后发布 | T07、T08 |
| 第 5 页 | 本机或另一台主机可从同一份 OVA 建机 | 目标能读包就本地转换，否则源端读包，向目标端直传逻辑磁盘数据 | T09、T10、T11 |

**示例**。A 的本地池 `pool-a` 里有 `templates/db.ova`，包含 40 GiB 系统盘和 100 GiB 数据盘，B 只能看到自己的 `pool-b`。用户选择 B 和 `pool-b` 后，A 分别读取两块盘，B 直接生成两个 RAW 目标。按 140 GiB 虚拟容量加配置和存储开销做准入，不能按 OVA 文件大小申请空间。只在两盘校验、配置写入和数据库事务全部成功后显示新 VM。即使第二盘失败，A 上的原包仍可复用。

### 1.1 首版取舍

以下是为便于实施提出的范围，PPT 没有指定的行为可在评审时调整。

- **一致性**。先交付关机 VM 的当前磁盘视图。带快照的 VM 可导出可独立读取的当前态，展平受管依赖，不带快照树、内存或备份链。运行、暂停、挂起、未完成快照合并以及不能隔离并发写入的源均拒绝。后续要支持在线导出，先提供全盘同一时刻的不可变视图。
- **包和设备**。每包一个 VirtualSystem，至少一块磁盘。支持磁盘镜像内部压缩和 OVF 声明的 gzip 文件成员。整包 tar.gz、分卷、加密包、外部依赖、多虚拟机 vApp、直接上传后即导入、URL 和散装 OVF 均不走此入口。平台不自动注入驱动或连接 ESXi。单盘镜像导入沿用 `REQ-VM-080`，在线 V2V 见 `REQ-VM-081`。
- **存储**。源归档和存池出口需要健康、可按文件访问且用途为 `production` 的池。存池出口先支持导出主机可写的本地或共享池。新 VM 所属池遵守 `vm_owner::check_owner_type`，当前限本地或集群 Fulmar。首批 RAW 目标验证两类 Fulmar，其他盘后端通过第 7 节适配测试后开放。裸块池不能存放 OVA 或 VM 目录。
- **兼容性**。QEMU 选项生成的 QCOW2 包适用于本平台和理解该 OVF 映射的工具。可将其中的磁盘交给 QEMU，不能据此推断所有 QEMU 管理软件能直接部署 OVA。VMware 选项按 streamOptimized 和 VMware 硬件描述导出，须以真实平台的往返开机结果确定支持版本。

## 2. 组件与现有实现

```text
导出    源 VM 只读视图 → aegis-img → 顺序 OVA 流 ┬→ legatus → ferrovirt → HTTPS → 浏览器文件
                                               └→ 目标池私有文件 → 原子发布
同机    池内 OVA → 成员读视图 → 镜像解码 → 本机 RAW 目标
跨机    A 池内 OVA → 同一读视图和解码器 → 全量数据流 → B 的 RAW 目标
建机    全部盘封存 → create_vm 写配置和固件变量 → persist_vm 事务 → 发布资源事件
```

下载按浏览器已能访问的同源地址转发。跨主机导入的数据不经过管理中心。控制面负责计划、鉴权、任务和提交，不解析大块磁盘数据。

| 组件及核对依据 | 可复用部分 | 本次要做的工作 |
|---|---|---|
| `aegis-tools`，Cairn `DOC-9EAEC970AE`（39074ee），`aegis-sdk/include/aegis.h`（f0fffc3） | `export-ova` 的 VMDK、stdout、文件和 `--size-fd`，`import-ova --list/--disk/--verify`，SDK 的只读区间和 `noBacking` | 补原文、架构、控制器映射，新增 QCOW2 写出、gzip 随机读和直传源适配器，保留旧参数行为 |
| `ferrovirt`（b09cbd1） | `src/service/datastore_upload.rs` 的流式响应，`dispatch.rs` 的主机分发，`vm_snap_tree_exec.rs` 的接收准备与发送，`backup_restore.rs` 的建机前写盘 | 新增 `controller/vcenter/ova.rs`、`service/ova_{plan,export,import,journal}.rs`。在 `vm_create.rs` 抽出同任务建机和事务提交，在调度与重启清扫处加入 OVA 处理 |
| `legatus`、`lictor`、`xvirt`（集成仓 cb8da6c） | 主机操作通道、文件传输服务、VM 运行态和建机执行、`aegis-tools` 软件包 | legatus 解析池对象、持有句柄和子进程、提供流会话及回执。lictor 核验状态并按已有盘创建配置。打包检测能力及依赖，验证反代不缓冲 |
| `xvirt-client`（5932656） | `src/api/vcenter.js`、存储浏览器、任务面板、克隆对话框入口 | 增加共用向导。管理中心 `HostDialogs.jsx` 中的 `DeployOVFWizard` 是模拟数据，`Console.jsx` 已隐藏旧入口。现有 `downloadFile` 在末尾合并 Blob，不能直接用于大包 |
| `xvirt-autotest`（c90f764） | `autotest/cases/stage_44_aegis_img.py` 的工具级范例及 Stage 92 的双机环境 | 保留原工具回归，另做真实 API、反代、浏览器、跨主机和 VMware 的端到端测试 |

本工作区未检出 `aegis-tools` 和 `legatus` 源码。以上工具现状以 Cairn 修订和现有调用、测试为准。开工先在对应仓核对最新命令和传输协议。下文新增的参数、能力位、RPC、表和接口均为拟实现契约，不能当作现网支持证明。

### 2.1 能力发现与调用边界

新增 `aegis-img capabilities --json`，代理在启动和包版本变化时刷新，通过 `ova_capabilities` 返回工具版本、协议版本、`archive_formats`、`member_compressions`、`target_formats`、`ovf_schema`、`export_ready_fd`、`full_send`、`full_recv`、后端可用性及上限。平台取各参与端能力的交集。预检和执行前各核一次，老节点返回具体缺项，禁止偷偷改格式或改为落盘。

所有变更型 RPC 统一携带 `task_uuid, epoch, operation_id, plan_hash`，单盘操作再带 `disk_id, attempt`。同标识同参数查已有进度或回执，异参拒绝。模型中使用的主机和池别名仅作示例，线上为 UUID。客户端无权下发路径前缀、工具参数、任意主机地址或会话凭证。

## 3. 归档约定与虚拟硬件映射

### 3.1 文件结构与校验顺序

输出沿用工具的 OVF 1.x 兼容描述符。按 [DMTF DSP0243 2.1.1 第 5、7 章](https://www.dmtf.org/sites/default/files/standards/documents/DSP0243_2.1.1.pdf) 核对引用、成员顺序、gzip 和清单语义。导入识别 envelope/1 与 envelope/2 的命名空间，按 URI 与本地名解析，不依赖 XML 前缀。只处理通过本节检查的子集。

```text
db.ovf                     第一个有效文件，含 References、DiskSection、NetworkSection、VirtualSystem
db.mf                      对 db.ovf 和每个磁盘成员的原始文件字节做 SHA-256
db-disk1.qcow2             依 References 顺序，可换为 db-disk1.vmdk
db-disk2.qcow2
两个 512 字节零块            tar 结束标记
```

导出默认使用上面的前置清单，导入也接受尾置清单。QCOW2 顺序写出时使用尾置清单，见第 4.2 节。输出短、唯一、安全的 ASCII 文件名，原 VM 名经 XML 转义保留。普通 tar 头沿用 ustar，单条目达到 8 GiB 时沿用工具 GNU base-256 大小扩展，单独验证 VMware 支持性。此扩展超出严格 ustar 约定。对不接受该扩展的版本限制大成员，禁止截断长度。读取 GNU、PAX 长名或大小时对最终有效值再次做路径、重复及边界检查。

- `File@id → href` 定位唯一普通文件，`Disk@fileRef` 关联 File，硬件项的 `HostResource` 关联 `diskId`。再用 `Parent/AddressOnParent` 找控制器与槽位。多盘不能按 tar 排列或文件名字典序猜测对应关系。
- `File@size` 若存在必须等于归档中的成员字节数，gzip 时是压缩长度。`Disk@capacity` 按 `capacityAllocationUnits` 归一到字节，支持 byte、byte × 2^n 等明确单位，对缺省按 byte 处理。与镜像头及 SDK 虚拟容量交叉校验。成员长度、解压后镜像文件长度、客户机容量是三个数。
- 预览报告 `manifest=present|absent`，不提前显示校验通过。执行时有清单就强制校验 OVF 和所有被引用文件在归档内的原始字节，缺项、重复、算法未知或不匹配均失败。输出 SHA-256，读入兼容工具既有 SHA-1、SHA-256、SHA-512，旧 SHA-1 标为弱摘要。无清单或弱摘要需显式确认并记审计。包内摘要只能检查一致性，不能证明发布者身份。未实现证书验证前不得显示“签名可信”。
- VMDK 输出 `http://www.vmware.com/interfaces/specifications/vmdk.html#streamOptimized`。QCOW2 以 `urn:ferrostack:disk:qcow2:v3` 标识第 4.2 节定义的 [QEMU QCOW2 v3](https://www.qemu.org/docs/master/interop/qcow2.html) 子集，列入读写双方白名单。该 URI 是平台约定，需随工具文档发布。第三方缺少声明时只允许已知后缀配合受限头部校验。URI 只作标识，禁止联网取回。

### 3.2 硬件映射与用户确认

| 项目 | 写出 OVF | 导入和建机规则 |
|---|---|---|
| 名称与身份 | `VirtualSystem/Name`，使用稳定的包内 ID | 可改名。重新生成 VM、磁盘、网卡 UUID 和 MAC，客户机内部主机名、静态 IP 和密钥不会自动改变 |
| CPU、内存、OS | 处理器和内存 Item 分别使用 ResourceType 3、4，内存以 MiB 标明单位。写 OS 标识和说明 | 换算 vCPU、MiB，按 `vm_limits.rs` 校验。单位不明或不能精确换算要求用户改配，不复用源 CPU 绑定、NUMA 和宿主路径 |
| 固件 | `bios` 或 `efi` 写入 `vmw:Config` 的 firmware，QEMU 包另写可选 `fs:Firmware` | `efi/uefi → firmware_type=uefi`，`bios → bios`。缺失提示默认 BIOS，冲突须明确选择。UEFI 由目标 OVMF 模板生成独立 NVRAM，不复制源变量或密钥 |
| 架构 | 可选扩展 `fs:Architecture`，值 `x86_64` 或 `aarch64`，扩展命名空间 `urn:ferrostack:ovf:1`，标记 `ovf:required="false"` | `amd64/x86_64` 与 `arm64/aarch64` 分别归一。缺省提示 x86_64。未知、冲突、显式非 x86 不按缺省处理。ARM64 只解析展示，待机型、固件和执行端支持后启用 |
| 磁盘和引导 | 写容量、控制器、槽号。首启动盘排首位，QEMU 扩展记录原总线和 boot_order，VMware 按可用 SCSI/SATA/IDE 控制器重排 | 按 ID 映射每块盘，显式指定启动盘。优先保留支持的总线。源 LSI/PVSCSI 不直接等同 virtio-scsi，优先建议 SATA，超限或需要 VirtIO 时提示驱动要求。q35 禁用 IDE，需用户确认改总线或选合法机型 |
| 网卡 | NetworkSection 和网卡 Item（10）关联逻辑网络。VMware 使用兼容的 e1000/e1000e 或 vmxnet3 | 逐网卡选择可用网络或保持断开。驱动不匹配时显式选目标型号，默认断开。禁止按网络同名自动连接生产网 |
| 附属设备 | 不打包宿主 ISO、PCI 绑定、快照、密钥或运行态 | 可选光驱置空并提示。必须依赖的直通、vTPM、加密、Secure Boot 密钥或未知必需扩展在预检阻断，列出受影响设备 |

扩展放在允许厂商扩展的硬件节中。导入时交叉检查 `fs` 与 `vmw` 提示，平台不识别的非必选扩展只作提示，不原样注入配置。控制器、启动盘等信息缺失时在向导显示推断依据，由用户确认。因驱动、引导项或授权绑定导致的首次启动风险需在提交前展示。

## 4. aegis-tools 实施方案

### 4.1 命令与数据通道

沿用 `aegis-img`。以下第一组是现有调用形式，可用测试夹具复核。第二组是拟新增参数。示例中的路径由代理解析，生产调用通过参数数组和受控句柄传入。

```sh
aegis-img import-ova --list /pool/db.ova
aegis-img import-ova --verify --disk vmdisk1 -O raw /pool/db.ova /pool/new.raw
aegis-img export-ova --disk raw:/pool/root.raw --size-fd 3 - 3>length.txt

aegis-img import-ova --print-ovf /pool/db.ova
aegis-img import-ova --list --schema-version 2 /pool/db.ova
aegis-img export-ova --config-fd 6 --disk raw:/pool/root.raw --archive-format qcow2 --arch x86_64 --size-fd 3 --start-fd 4 --progress-fd 5 -
aegis-img import-ova --source-fd 6 --disk vmdisk1 --verify -O raw --send-fd 7 --progress-fd 5
```

| 契约 | 约定 |
|---|---|
| 配置 | `--config-fd` 输入经过验证的 JSON，包含 name、cpus、memory_mb、firmware、arch、disks、nics 和启动顺序。按顺序与 `--disk` 一一配对。仅生成白名单硬件，禁止把用户 XML 原样塞入输出。显式参数与配置冲突报参数错误 |
| 格式 | `--disk FMT:PATH` 的 FMT 始终指源盘。新增 `--archive-format qcow2\|vmdk` 只控制输出。CLI 缺参数仍走历史 VMDK，平台**总是显式传入**。导入工具保留 `-O raw\|qcow2\|vmdk`，平台拒绝自选目标格式 |
| 预览与原文 | `--print-ovf` 仅把校验过的原始 XML 字节写 stdout。`--list` 默认字段不改，v2 增加 `vm.arch, disks[].compression, controller, slot, boot_order, warnings, blockers` 等。区间只在代理内部使用 |
| 输入与输出 | 新增 `--source-fd` 取代路径，传同一已固定的只读 OVA 句柄。`--send-fd` 与本地目标互斥，是已认证的全量传输会话。发送的是 RAW 逻辑内容，不能把写文件的 `-O raw` 简单替成 stdout |
| 控制 | `--size-fd` 只写一行十进制归档字节数并主动关闭。`--start-fd` 在报长后等一个 GO 字节，EOF、超时或取消即退出。未给 start FD 的旧调用无需握手。进度 FD 输出有界 NDJSON，诊断用 stderr，二进制 stdout 绝不混入文本 |
| 生命周期 | 代理并发读长度、进度、诊断，严格限制 FD 继承，并回收整个进程组。0 为工具成功，1 为运行失败，2 为参数错误，130 为受控中断。SIGKILL、管道异常和未知退出码都要对账，不能只以 EOF 判定成功 |

v2 进度事件样例为 `{"phase":"convert","disk_id":"vmdisk2","logical_done":67108864,"logical_total":107374182400,"wire_bytes":8388608}`。按任务节流上报，进度消费者变慢时合并最新值，不允许堵住输出。SDK 构建必须包含 `aegis-sdk@f0fffc3` 的 FD 清理修复或等效实现，静态链接后重测 `--size-fd` 与 EPIPE。

### 4.2 输出到不可回寻的流

tar 头在成员数据之前，需要先确定每个成员的精确大小。归档总长按 `Σ(512 + ceil(member_bytes/512) × 512) + 1024` 计算，包含描述符、清单和实际写出的所有扩展头条目。固定文件名、时间戳、XML 序列化和摘要编码，预计算与输出必须共用编码器。不能向管道写一个占位长度再回头修正。

**VMware 路径**沿用 VMDK streamOptimized 写出器。默认压缩时先在同一只读视图上压缩计数、计算摘要，再按相同参数写第二遍，比较长度和摘要。平台禁用 `--chunk-size`，避免与长度预告和现有导入限制冲突。VMDK 内部的 grain 压缩不设置 `ovf:compression=gzip`。

**QEMU 路径**新增受限的 QCOW2 v3 顺序编码器。依据 [QEMU 格式规范](https://www.qemu.org/docs/master/interop/qcow2.html) 和本地 `qemu/docs/interop/qcow2.rst`，固定 64 KiB 簇、普通 8 字节 L2 项、16 位引用计数、大端编码。无 backing、外置数据、内部快照、加密、压缩簇或延迟引用计数。读源与回读仍经 SDK/QEMU，只有顺序编码在工具层实现。

1. 按虚拟地址读取稳定源视图，可信的已知零区跳过，未知区域读出判零。逐盘记录非零簇位图摘要、非零簇数 D、至少有一个非零簇的 L2 表数 K 和逻辑内容摘要。最后一簇的有效区以外补零，虚拟容量仍为原始字节数 V。预计算结束释放该盘位图。
2. 设簇长 C=65536，N=ceil(V/C)，L1 的有效项数 E=ceil(N/8192)，L1 占用 L=ceil(E/8192) 簇。迭代求包含引用计数表自身在内的簇数。所有乘加、偏移和向上取整均检查溢出及 QEMU 上限。

```text
base = 1 + L + K + D
H = base
repeat
    R = ceil(H / 32768)          # 引用计数块数
    T = ceil(R / 8192)           # 引用计数表簇数
    next = base + R + T
    if next == H: break
    H = next
member_bytes = H * C
layout = Header | RefcountTable | RefcountBlocks | L1 | L2[非空组] | Data[非零簇]
```

3. 已知成员长度后生成 OVF。QCOW2 使用固定行长的尾置 SHA-256 清单，摘要值未知不影响总长度。输出时逐盘重新建立当前位图并比较预计算结果。按组前缀计数分配连续偏移，所有已分配元数据和数据簇引用计数为 1，未分配项为 0。Header 写 `size=V, l1_size=E, refcount_order=4` 及各表偏移。L1/L2 已独占分配项置 copied 位，未映射的全零区没有父层可透读。
4. 顺序输出元数据，再按逻辑次序输出非零簇，同时计算成员摘要。复核源代次与实际逻辑内容摘要，任何长度漂移或校验差异都中止，不写成功尾标。全程只驻留一盘的位图和少量表页。按 64 TiB 上限位图为 128 MiB。预计算、重建位图与读出可能多次扫源，分别显示进度并计入限速。

**边界算例**。40 GiB 盘只有首尾两个非零簇，N=655360，E=80，L=1，K=2，D=2。base=6，R=T=1，最终成员为 8 个簇即 524288 字节。全零盘仍有头、两级引用计数和 L1，不能把长度报成 0。工具验收同时跑 `qemu-img check` 和 `qemu-img compare`，仅能列出目录不算通过。

### 4.3 普通与 gzip 成员共用只读视图

未经过外层压缩的磁盘成员用 `Aegis_OpenLocalEx` 的 `rangeOffset/rangeSize` 打开 tar 中的精确范围，格式显式指定，`readOnly=true, noBacking=true`。扩展 SDK 使区间来自已固定的 FD，不在二次打开时重新查找可被替换的文件名。VMDK 或 QCOW2 自带的压缩由镜像解码器处理。

gzip 成员需要支持随机读。镜像解析器可能先读尾部再回到头部，单向解压管道无法满足这种访问模式。新增 `MemberReader{size,read_at,close}` 并按下列步骤实现。

1. 先校验受限成员范围和 gzip 头。在该范围内顺序解压，校验 gzip 尾部 CRC32，用 64 位计数器累计真实输出长度，并将低 32 位与 ISIZE 比较，以支持超过 4 GiB 的数据。同步计算压缩字节摘要，不把解压流保存为文件。首版只收单一 gzip 数据流，多余尾部或拼接成员显式拒绝。
2. 参考 [zlib 的 zran 随机访问示例](https://github.com/madler/zlib/blob/develop/examples/zran.c)，在 DEFLATE 块边界保存压缩偏移、位位置、已展开偏移和最多 32 KiB 历史窗口。初始间隔 16 MiB，索引达到 128 MiB 后隔点合并并加倍间隔，保留起点。按需从最近前驱点恢复，复用顺序解压状态和不超过 32 MiB 的热区缓存。对异常回读放大设总解码预算。
3. 通过任务私有 Unix socket 暴露**只读** NBD 字节视图，仅提供该成员的展开长度和受限读操作。SDK 增加以此节点为底层文件的打开方式，QEMU 块层在其上按显式 qcow2/vmdk 解码，禁止打开外部子文件。服务与读取者分开执行，防止互相等待。任何越界访问均失败。
4. 解码结果统一接入 `BlockStatus → Read → DATA/ZERO → sink`。本机 sink 写目标盘，跨机 sink 发第 7.3 节全量流。每盘结束关闭镜像、NBD、索引和缓存。验收记录实际扫描次数与回读量，顺序路径不应反复从头 inflate。

### 4.4 不可信输入的防护

| 检查点 | 拒绝条件与处置 |
|---|---|
| 文件与 tar | 只读池根下的常规文件，以目录 FD 约束逐级解析，禁止符号链接、硬链接成员、设备、绝对路径、路径回退、编码后逃逸、外部 URL、重复规范化名和超范围偏移。检查头校验和、截断和对齐。只读索引，不调用通用解包 |
| XML | 继承 32 MiB 描述符、64 层深度限制，禁 DTD、外部实体和网络解析。新增成员数上限 4096、单个元数据成员上限 32 MiB。只在编码、引用关系与必需节合法后返回预览 |
| 镜像 | 对展开后的头部交叉校验格式和容量。拒绝文本描述符 VMDK、外部 extent、父盘、加密、QCOW2 backing、外置数据和未知强制特性。解析进程只取得受限句柄，不能按包内字符串打开宿主文件 |
| 大小与资源 | 先按平台规格和目标配额约束每盘及全机容量。建议每盘镜像展开上限为 `2 × V + 1 GiB`，累计解压工作量上限为该上限的 8 倍，按实际处理字节强制执行。超预算失败并释放资源，禁止回退到全量解包。阈值由 T14 校准 |
| 内容变化 | 记录池对象 ID、文件代次、字节长度、变更时间、OVF 和索引摘要。执行时重新验证，持有不可变读视图或可排除并发修改的租约直至结束。不能保证稳定读取的池拒绝导入，不能仅凭路径和 mtime 接受重试 |

## 5. 管理接口与界面

### 5.1 接口契约

新增 REST 接口沿用 `VcenterResponse` 的 `{"value":...}` 包装。创建任务返回 HTTP 202 和 `TaskInfo`，以 `value.uuid` 查询。预览和选项是只读操作，返回 HTTP 200。下表省略统一前缀 `/api/vcenter`。权限名是设计中的权限点，实施时登记到服务端接口权限表。

| 方法与路径 | 参数或结果 | 授权范围 |
|---|---|---|
| `GET /vm/{vm}/ova-export/options` | 两种平台、可写池、VM 状态、格式、警告、禁用原因 | 源 VM 导出及磁盘读取，按可见范围过滤池 |
| `POST /vm/{vm}/ova-exports` | `platform` 缺省 qemu，`destination.kind` 为 download 或 datastore。返回 `exportOva` 任务 | 重验 VM 导出权，存池另验目的目录写权 |
| `POST /ova/inspect` | `source={datastore_uuid,path}`。返回短期 `inspection_id`、预览、可选目标、警告与阻断项 | 源池浏览和读文件。仅发起人可用该预览 |
| `POST /ova/import-plans` | 预览 ID、计算主机、VM 配置及盘网映射。返回 `plan_id`、计划摘要、实际路径类型、逐池空间量、到期时间及确认项 | 源读取、目标建机、池分配、主机及网络使用权 |
| `POST /ova/imports` | 仅收 `plan_id, plan_hash, accepted_warnings`。重验后返回 `importOva` 任务 | 按计划逐对象重新授权，不接受前端改写路径、命令或格式 |
| `GET /ova/jobs/{task}` | 返回 phase、当前盘、总量、已处理量、结果、是否能取消和清理进度。结果无秘密 | 任务所有者且仍有资源访问权，或获授权管理员 |
| `POST /ova/jobs/{task}/download-ticket` | 仅在 READY 时凭 Bearer 签发 120 秒一次性票据，响应以受限 Cookie 设置，正文只返回下载相对路径和过期时间 | 仅发起人，重新验源 VM 导出权 |
| `GET /ova/jobs/{task}/download` | 浏览器原生下载，校验并消费专用 Cookie，返回二进制流 | 该路由独立鉴权，票据绑定用户、任务和源视图代次，不允许通用匿名访问 |

沿用 `GET /api/cis/tasks/{task}`、`POST /api/cis/tasks/{task}/cancel` 和任务推送。在通用查询、列表、WebSocket、取消和人工解除入口补齐同一对象权限检查。普通操作走现有 JWT。原生下载导航无法自带自定义 Bearer，调整 `jwt.rs` 使**仅该 GET 路由**走票据认证。Cookie 设 Secure、HttpOnly、SameSite=Strict、无 Domain、Path 限对应下载路径。票据采用随机值，只存散列，登出、取消、权限撤回和再次签发均使旧票失效。拒绝跨站取流。凭证不进入 URL、命令行或日志。

两类提交请求都必须带 `Idempotency-Key`。`rate_bytes_per_sec` 为可选正整数，未设时继承平台预算。下载无需提交目录，保存到池必须给出池 UUID 和以 `.ova` 结尾的相对文件名。未授权的字段和未知枚举返回 400。

**导出请求**。下载时只提交 `{"destination":{"kind":"download"}}` 即可得到默认 QCOW2 包。下例导出到池供 VMware 使用。

```json
{
  "platform": "vmware",
  "destination": {"kind": "datastore", "datastore_uuid": "pool-a", "path": "templates/db.ova"},
  "rate_bytes_per_sec": 52428800,
  "accepted_warnings": ["CONTROLLER_REMAP"]
}
```

**预览响应示例**。源为池内既有的第三方包。预览只读目录和有限头部，完整摘要和压缩索引检查放在任务阶段。大整数统一按字节传输，超过 JS 安全整数范围的累计值用十进制字符串。

```json
{
  "value": {
    "inspection_id": "inspect-31",
    "vm": {"name": "db", "cpus": 4, "memory_mib": 8192, "firmware": "uefi", "arch": "x86_64"},
    "disks": [
      {"disk_id": "d1", "format": "vmdk", "compression": "gzip", "capacity_bytes": 42949672960, "boot_order": 1},
      {"disk_id": "d2", "format": "vmdk", "compression": "identity", "capacity_bytes": 107374182400, "boot_order": 2}
    ],
    "nics": [{"id": "n1", "network": "Prod", "model": "e1000"}],
    "manifest": "present",
    "warnings": ["ARCH_DEFAULTED"],
    "blockers": []
  }
}
```

**导入计划请求**。举例所用别名与第 1 节一致。用户可以显式覆盖名称、计算规格、固件、机型、启动盘和网络。禁止提交自行构造的 `create_vm` 配置对象。

```json
{
  "inspection_id": "inspect-31",
  "host_uuid": "host-b",
  "owner_datastore_uuid": "pool-b",
  "vm": {"name": "db-copy", "machine_type": "q35", "firmware": "uefi", "boot_disk_id": "d1"},
  "disks": [
    {"disk_id": "d1", "datastore_uuid": "pool-b", "bus": "sata"},
    {"disk_id": "d2", "datastore_uuid": "pool-b", "bus": "sata"}
  ],
  "nics": [{"id": "n1", "network_uuid": "net-test", "connected": false}]
}
```

计划返回 `route=local|remote`、源和目的主机、`target_format=raw`、`required_bytes_by_pool`、盘序、控制器及确认项。预览和计划各有效 15 分钟，绑定用户和资源版本。计划摘要覆盖源身份、目标映射、工具能力、规格、格式和确认项，采用服务端规范化序列化后计算 SHA-256。改任一选择须重新规划。执行时逐条匹配警告代码，存在阻断项时不允许确认绕过。

例如上面的计划返回 `{"value":{"plan_id":"plan-31","plan_hash":"<sha256>","route":"remote","target_format":"raw","warnings":["ARCH_DEFAULTED","CONTROLLER_REMAP"],"blockers":[]}}`（省略容量明细和到期字段）。提交 `{"plan_id":"plan-31","plan_hash":"<sha256>","accepted_warnings":["ARCH_DEFAULTED","CONTROLLER_REMAP"]}` 时原样带回服务端摘要。任务完成后从 `result.vm_uuid` 打开新虚拟机。

### 5.2 页面与状态

- **导出**。在单机 `VmsPage.jsx`、`VmDetailPage.jsx` 和管理中心 `Interactions.jsx / Console.jsx` 的虚拟机操作菜单增加“导出 OVA”。明确显示“QEMU（QCOW2，默认）”与“VMware（VMDK）”。选择保存到池才展示目录、文件名和容量。只读状态、运行中或设备不支持时直接显示原因。
- **导入**。主机/集群操作和存储浏览器的 `.ova` 文件菜单进入同一向导。依次选择池内文件、查看预览、选择计算主机和名称、逐盘选池与启动盘、逐网卡映射、确认。移除该入口中的 URL、本地文件和模拟硬件。确认页标出两台主机、传输方向、每池预留和新机保持关机。
- **长任务**。提交按钮防重复，使用同一个幂等键重试。同一任务刷新后从任务 ID 恢复。下载就绪可再次打开任务并点击“开始下载”。导出成功跳转池目录或显示已发送字节数，导入成功跳转新 VM。失败定位到盘和处理阶段，按错误码提示重新预览、释放容量或等待核对。

## 6. 两种导出路径

### 6.1 取得稳定源并准备归档

1. `ferrovirt` 通过 `resolve_vm_target` 选执行主机。读取 VM、当前配置、磁盘和网卡，剔除光驱与非数据对象。核对运行态、HA 期望状态、拓扑、盘映射、所有后端的读取能力与目标硬件兼容性。取锁后再核一次。
2. `legatus.ova_export_prepare` 只接收受管磁盘标识和规范化配置。获得全盘同一状态的只读句柄或只读快照，记录视图代次和释放动作。禁止对仍在写入的活动盘仅用 `-U`。共享可写盘或未受管 backing 链不能保证一致时阻断。
3. 按第 4 节启动一个受控进程。默认 QEMU 传 `--archive-format qcow2`，VMware 传 `--archive-format vmdk`。在 PREPARING 阶段上报进度，报长后记 `expected_bytes`，等下载握手或池空间预留成功才发 GO。输出期间再次发现源变化立即停止。
4. 两种出口都需要工具退出成功、归档长度和摘要核对、资源释放回执。失败处理见第 8 节。下载完成仅表示服务端已交付响应，不能声明浏览器已经把文件持久化。

### 6.2 HTTP 直接下载

```text
浏览器 POST 导出 → 创建任务 → 主机预计算（此时没有长时间空闲的下载请求）
主机上报准确长度 → READY → 浏览器 POST 取票 → 同源 GET
ferrovirt 原子消费票据 → 向主机开受保护的流 → 发 GO
工具 stdout → 主机有界管道 → ferrovirt 响应体 → nginx → 浏览器下载器
工具完成并校验 → 释放保留的响应尾部 → 记录服务端发送结果
```

- 主机流服务复用文件传输通道的端点发现和短期授权模式，新增 `ova_export_open`，按会话读取进程 stdout。原 `/download` 只读现成文件，不能用伪造路径替代。跨节点段按安全基线使用双向认证加密通道，旧明文端口不能直接承载磁盘内容。
- 返回 `Content-Type: application/octet-stream`、安全的 `Content-Disposition: attachment`（ASCII 兜底名和 UTF-8 filename*）、准确的 `Content-Length`、`Cache-Control: no-store, no-transform`、`Accept-Ranges: none`。拒绝 Range 取流，提示重新导出。保持 `xvirt-nginx.conf` 的 `proxy_buffering off`，禁用自动压缩、代理缓存和临时文件。浏览器用原生链接，不经过前端 Blob。
- `ferrovirt` 可用 `Body::from_stream` 加自定义结束校验。每跳队列建议 8 × 1 MiB，慢端使上游暂停。主机先扣住最后 1024 字节，读到预期长度后再确认 EOF、工具退出码、清单与视图一致，全部通过才释放尾块。控制面同样检查源端成功回执及字节数。响应头已发后的错误必须终止 HTTP 流，禁止追加 JSON 或补零凑齐长度。
- READY 等待用户最长 10 分钟，超时撤销进程和视图。票据过期但仍为 READY 可重新签发，已开始的流不可重复消费。流取消或 HTTP body 被丢弃时经 Drop/取消信号通知主机，关闭管道，发 TERM，等待 10 秒仍未退出时发 KILL，等待子进程退出。节点失联由会话租约兜底。重新下载从新任务开始。

### 6.3 保存到存储池

1. 对目标池、规范化相对路径及父目录鉴权。预计算完成后按准确长度加存储开销检查水位并预留。禁止同名覆盖、写入 VM 私有目录和占用内部暂存命名空间。
2. 由代理在**目标文件系统内**排他创建权限受限、对文件浏览和导入不可见的工作对象，记录对象 ID。可用 stdout 直接泵入该 FD。写入中计算整包 SHA-256，完成后核对长度、工具退出、清单和文件刷盘结果。只产生最终文件的前身，不能在主机系统盘再生成一次 OVA。
3. 持久化发布意图，核对任务代次，调用后端的排他原子发布。POSIX 使用 `renameat2(RENAME_NOREPLACE)` 或后端等价能力，随后同步父目录。没有无覆盖保证的池不开放。不能只在开始时做一次 exists 检查。
4. 返回池 UUID、相对路径、总字节数和整包摘要，刷新目录。发布后回执丢失按目标对象 ID、长度和摘要恢复。目标是其他文件则报冲突，绝不覆盖或删除它。

## 7. 导入、跨主机直传与建机

### 7.1 只读预览、选路和容量

1. `ova_inspect` 在有权读取源池的主机上执行。相对路径只用于首次定位。返回脱敏预览、文件身份、警告和逐盘 `supported/reason`。预览不得创建 VM、预建盘或启动全盘解压。任一必需盘缺失都禁止提交，不能默默跳过。
2. `ova_plan` 以目标计算主机 B 能否读取**同一源对象**选路。B 可读就本地转换，包括 B 能挂载的共享池。否则选择健康且能读该文件的 A，走 A→B。两端必须核实池 UUID、对象代次与实际挂载，不能根据同名目录判断共享。目标的所属池、所有磁盘池和网络必须对 B 可用。
3. 逐盘验证容量为正、512 字节对齐，按实际字节保存，不把 MiB、GiB 或成员长度写进 `size_bytes`。建机时按 `vm_limits` 限制字节边界及总线数，规格展示向上取整但不扩盘。每个源磁盘 ID 和网卡 ID 在目标映射中必须恰好出现一次，目标路径、设备名和槽位均唯一，指定唯一的首启动盘。
4. 每池核算 `Σ目标盘虚拟容量 + 配置/NVRAM + 后端元数据 + 必要预留水位`，扣除其他任务已预留的资源。导入首版保守按全量准入，稀疏传输量不作为空间承诺。排队结束后按池 ID 固定顺序加锁预留，任一失败就释放前面已经拿到的预留。
5. 取得源只读租约，再校验 OVF、成员和计划身份。若有清单，先核对配置再校验各盘，允许边验证边写入未发布的目标，但校验通过前严禁封存。建立唯一 `target_vm_uuid` 和按任务归属的目标清单，禁止复用源 UUID 或指定覆盖已有盘。

### 7.2 同主机执行和整机提交

- `ova_prepare_targets` 由 B 按最终路径规划创建私有对象。普通文件可由工具新建，Fulmar 用受管 API 创建独立空 RAW 盘，再调用 `import-ova --disk <ID> -n -O raw` 写入。只有后端能证明全盘读零时才附 `--target-is-zero`。普通目标禁止 `--overwrite`。预建对象由代理负责回收，不能假定工具会删除 `-n` 目标。
- `ova_import_local` 建立第 4.3 节的读视图，按盘串行执行。数据区处理短写至完成。ZERO 仅对证明读零的薄置备空盘跳过，其他目标显式写零。刷盘、关闭、重新打开只读目标，校验容量和全盘逻辑 SHA-256。逻辑摘要对恰好 V 个字节计算，空洞按等长零字节参加，文件头和尾部填充不计入。
- 每盘成功得到 `{disk_id, object_id, generation, capacity_bytes, logical_sha256, state:"SEALED"}`。所有盘通过后，按第 8 节进入 COMMITTING。将工作对象在各自池内无覆盖切换到最终名。此时归属仍为任务，等数据库提交后才将所有权转给 VM。整个过程只有一份盘数据，不跨池 rename。不向浏览器、注册扫描、HA 或其他建机请求暴露准备中的目录。
- 在 `vm_create.rs` 参考 `create_vm_task_from_backup_restore` 和 `execute_backup_restore_disks` 的顺序，抽出只接受内部类型 `PreparedOvaDisks` 的执行函数。复用规格补全、MAC 分配与设备地址分配，逐盘强制 `format=raw, create=false, size_bytes=实际容量`。不设置 `clone_src/import_src`，禁止再次创建空盘或复制。调用 `create_vm` 写 config.xml 和独立 NVRAM。沿用同一父任务，不启动再次争用目标 VM 锁的嵌套任务。
- 将 `persist_vm` 的事务体抽成可接收现有事务的函数。一次请求写入 `vm`、`vm_config`、`vm_disk`、网卡、所属存储和 OVA 提交记录。新机 `shutoff`，自动启动关闭，按角色写 `managed_by_center`。提交后才广播 created、同步 HA 并释放隐藏标记。事件失败由提交记录补发，不反向删除已提交 VM。

### 7.3 跨主机执行

沿用 [带快照树迁移设计第 7 节](vm-snapshot-tree-migration-design.md) 和 `vm_snap_tree_exec.rs` 中 prepare/send 的分工。**新增的是 OVA 成员解码后的全量读端**。不创建迁移快照树，不将 OVA 的 tar 偏移当作目的盘逻辑偏移，也不直接把归档路径交给快照复制命令。

| 序号 | 消息与方向 | 要求和可重放结果 |
|---|---|---|
| 1 | 控制面 → B，`ova_prepare_recv` | 绑定任务、epoch、disk_id、attempt、目标对象、容量、源主机及 FULL 模式。返回受限会话、端点、帧长上限、过期时间或已有封存回执 |
| 2 | 控制面 → A，`ova_send` | 传入源对象代次、成员 ID、期望容量和受保护的会话。A 打开该盘的逻辑读视图，经 `aegis-tools` 发送。网络地址由 `migrate_net.rs` 解析，显式指定网段不可达时拒绝 |
| 3 | A → B，全量传输 | 复用协商通过的 XVXFER FULL 编解码，DATA/ZERO 顺序覆盖 `[0,V)`，接收端只写绑定对象。对端无法协商所需语义则预检失败 |
| 4 | A → B，END | 核对累计字节、帧数、流摘要、逻辑摘要。B 刷盘、关闭并回读校验，持久化 SEALED 后才回复 |
| 5 | 控制面 → B，`ova_status` | 以 B 的持久化回执和 A 的归档校验结果共同判定。校验每盘后复用第 7.2 节建机流程 |

会话只允许指定两台主机在核准网络上通过双向认证加密通道通信。端点按代理返回值连接，票据通过受控 FD 传入。会话握手绑定 `task_uuid/epoch/disk_id/attempt/plan_hash`，默认单盘单流、最大载荷 4 MiB。接收方验证帧完整性、连续序号、期望偏移和 `0 < len ≤ V - offset`。空洞必须有明确 ZERO 语义，结束偏移必须等于 V。优先复用已有帧校验与 ACK 机制，缺少身份、边界或最终摘要的旧协议不得降级使用。

**最小可靠重试单位为一块盘**。连接中断后先查 B，封存回执匹配则跳过该盘。未封存时先停止旧写者并核实租约，增加 attempt，重建该盘空目标后从头传，已验其他盘不用重传。建议传输瞬断自动重试两次，退避 1 秒和 3 秒。源变化、权限错误、摘要不符和容量不足不自动重试。状态查不到进入 unknown，不能假设失败后另起一条写流。首版不承诺压缩流字节级续传。

## 8. 任务、持久化与失败处理

### 8.1 任务与锁

在 `task_kinds.rs` 注册 `exportOva/importOva`，补任务名称、对象、错误域和中英文翻译。沿用 `TaskManager` 的 queue、running、canceling、unknown 和终态。下列大写名是 OVA 内部阶段，不能直接写成通用任务状态。

```text
下载   QUEUED → PREPARING → READY → STREAMING → SENT
存池   QUEUED → PREPARING → WRITING → VERIFYING → COMMITTING → PUBLISHED
导入   QUEUED → VALIDATING → RESERVED → [TRANSFERRING → VERIFYING → SEALED] × 盘数
                                           → COMMITTING → REGISTERED
异常   已确认未提交 → CLEANING → CANCELED / FAILED
       写权或提交结果不明 → RECONCILING（任务 unknown）→ 恢复已提交结果或安全清理
```

- 导出对源 VM 申请排他任务锁，覆盖开机、拓扑变更、迁移、移除和快照操作。主机、参与池加共享锁。存池另对 `(池 UUID,规范化文件名)` 加排他锁。导入对源对象加共享读租约，对新 VM、目标名及每个新目标对象加排他锁。删除、改名、覆盖和注册入口一并遵守。将资源一次性交给 [任务调度器](task-concurrency-control.md)，避免持一把锁等另一把锁。
- 同用户、操作、`Idempotency-Key` 唯一。服务端对规范化请求求摘要。首次请求原子登记幂等记录和任务，同键同参先返回原任务，即使预览已过期。异参返回 409。复查访问权后才返回原结果。保留终态映射至少 24 小时。重复使用 OVA 建第二台 VM 需要新的计划和键。
- 首版每主机建议最多 2 个重 IO 作业、每任务同时 1 盘，跨机同时占用两端名额，池和网络限速取有效预算的较小值。按实际 IO、逻辑完成量、线上字节分开统计。`-r` 限制工具总读写量，不等于用户看到的有效传输速度。建议 1 秒推送一次进度，按阶段与逻辑字节加权，发布完成前不报 100%。

### 8.2 数据结构与恢复顺序

在 `ferrovirt/migrations/ferrovirt-schema.sql` 同步新装库定义，升级路径在 `service/ova_journal.rs` 新增幂等建表检查并接入启动流程。新增表用 InnoDB，任务和资源标识沿用系统 UUID 类型，容量和代次使用非负 BIGINT，摘要 BINARY(32)，JSON 仅存经过白名单过滤的计划。

| 记录 | 关键字段、唯一性与用途 |
|---|---|
| `ova_plan` | `id PK, kind, principal, source_identity, normalized_json, plan_hash, expires_at`，按 expires_at 清理只读预览和待提交计划。任务建立时复制执行快照 |
| `ova_job` | `task_uuid PK, principal, operation, idempotency_key, request_hash, plan_json, plan_hash, epoch, phase, src_host, dst_host, target_vm_uuid, expected_bytes, result_json, cancel_requested, lease_until, version, updated_at`。唯一键为 principal、operation、idempotency_key 的组合。按 phase、lease_until 建恢复索引 |
| `ova_object` | `task_uuid, object_key, attempt` 联合主键。记录 role、池、后端、对象 ID、代次、临时和最终相对名、disk_id、预留量、摘要、状态及清理回执。区分源引用和本任务创建对象，源引用只能释放 |
| 主机作业日志 | 在代理私有持久目录按任务和盘记录 epoch、活跃操作 ID、持有视图、工作对象和封存或发布回执。操作前写意图，完成后写结果并刷盘。会话票据和原始 OVF 不入日志 |

新增 `ova_cancel`、`ova_cleanup` 和 `ova_status` 三个可重放的主机操作。停止写入、释放工作对象和查询权属分开处理。清理使用对象 ID 和预期代次做条件删除，工作对象已转为用户所有时拒绝清理。

建任务时把任务行、资源声明与 `ova_job` 放在同一事务，必要时为 `TaskManager::create` 抽出事务版。开始前用版本条件更新取得租约。建议每 10 秒续租、60 秒失效。流式 RPC 以心跳续期，不照搬迁移单次调用的 7200 秒总超时。接管前须确认上一个主机进程已停或写权已隔离，才可递增 epoch。每次写入和发布都核对持有者，超时本身不能证明旧进程已退出。

**取消与提交互斥**。在同一事务内锁定 task 和 ova_job，按固定顺序比较状态。取消先赢则设置取消标志，停止两个执行端，等待句柄关闭，清单逆序回收。COMMITTING 先赢则返回 `OVA_COMMIT_IN_PROGRESS` 并继续提交或对账。通用 `cancel_one` 必须在改写状态和发送远程取消前检查这一条件。排队取消接入 abandon 回调，清理计划和预留。

**重启恢复**。在 `task_manager.rs` 通用孤儿任务收敛之前识别有 `ova_job` 的任务，交由专用恢复器处理。接入 `task_unknown.rs`，不能因最后一个 RPC 成功就将整个任务判成功。启动时和后台定期按计划、主机回执、实际对象和数据库四方核对。只有完成或确认回收后才释放冲突锁。

| 故障点 | 判定证据 | 处理 |
|---|---|---|
| 下载端中断、代理异常、中心重启 | 未记录 SENT，原连接已消失 | 取消会话并回收进程与只读视图。提示重新导出，不后台补传，不推断用户已保存 |
| 池文件发布回执丢失 | 最终对象与本任务工作对象身份一致，大小和摘要通过 | 补 PUBLISHED。只有私有文件时按意图完成或回收。身份不符保留他人文件 |
| 某盘失败、目的端掉电 | 逐盘查询回执和写租约 | 可恢复的断流按第 7.3 节处理。确定整机失败则只清理本任务的对象和临时配置 |
| 已写配置，数据库未确认 | 查 VM UUID、所属池、所有盘 ID、配置摘要和同事务登记标记 | 未提交且主机配置一致、意图仍有效时幂等补提交。明确失败时先撤销未注册配置，再按归属释放盘。状态矛盾转 unknown |
| 数据库提交后丢回执 | REGISTERED 与 VM、盘映射同事务存在 | 补资源事件、可见标记及任务成功，不重复建机，不删除用户资源 |
| 清理端不可达 | 仍有未收回对象或无法证明旧写者终止 | 保持隔离和待核对状态，重试并告警。展示主机、对象及下一次核对时间，严禁按文件名前缀批量清扫 |

### 8.3 错误与审计

以下符号在 `errcodes` 按 [错误码规范](error-code-design.md) 分配稳定编号。同步请求按表返回 HTTP 语义，异步任务经 `error_code/error_params` 返回同一原因。参数包含阶段、盘 ID、池 UUID、是否可重试和建议操作，不能暴露原始命令、宿主绝对路径、密钥或未过滤的 stderr。

| 错误族 | HTTP | 用户下一步 |
|---|---|---|
| `OVA_SOURCE_INVALID`、`OVA_UNSAFE_MEMBER`、`OVA_INTEGRITY_FAILED` | 422 | 定位成员，换用完整自包含包，禁止忽略清单不符 |
| `OVA_UNSUPPORTED`、`OVA_MAPPING_REQUIRED`、`OVA_DECODE_BUDGET` | 422 | 查看不支持的架构、设备、格式、压缩或解码预算，重新选择配置 |
| `OVA_FORBIDDEN`、`OVA_TICKET_EXPIRED` | 403 / 410 | 恢复访问权或在 READY 期重新领票 |
| `OVA_SOURCE_CHANGED`、`OVA_PLAN_STALE`、`OVA_NAME_EXISTS`、`OVA_IDEMPOTENCY_CONFLICT`、`OVA_COMMIT_IN_PROGRESS` | 409 | 按原因重新预览、改名或查询原任务 |
| `OVA_NO_SPACE`、`OVA_TARGET_UNAVAILABLE`、`OVA_TRANSFER_LOST` | 507 / 503 / 502 | 展示所需和可用容量或故障主机，按回执判断能否重试 |

按 [安全基线](security-baseline.md) SB-API-05、SB-TASK-05/10/18、SB-AUDIT-01 验收。记录发起人、来源地址、请求和任务 ID、源目对象、实际包内格式、授权结果、下载消费、确认项、校验结果、耗时、字节、重试和清理。记录解析拒绝、越权和取消。监控每个阶段耗时、活跃流数、进程组峰值内存、重读放大、待回收字节和最老未决任务年龄。

## 9. 实施验证与发布

### 9.1 验收环境与数据

准备两台物理主机 A、B，各一个仅本机可见的 Fulmar 池和一个双方可读写的共享池，另备真实 VMware 环境。制作 BIOS/Linux 和 UEFI/Windows 两类可启动样本。系统盘与数据盘写入不同的标记，在首尾、簇边界和稀疏区前后写已知模式。关机后保存每盘逻辑容量、SHA-256、控制器、启动顺序与客户机文件校验值。

工具层先在安装了目标软件包的隔离测试环境运行现有基准用例，再以新用例补齐矩阵。以下从 `xvirt-autotest` 目录执行。

```sh
python3 -m autotest.cli run --case aegis.export_stream_size_fd,aegis.export_http_download,aegis.export_import_roundtrip,aegis.import_list_and_select,aegis.import_malicious,aegis.no_leaks --export junit
```

Stage 44 旧 HTTP 用例由测试脚本自建服务，不能替代真实 nginx 和管理中心。旧 `aegis.import_malicious` 的 gzip 负例仅给普通 VMDK 标注 gzip，继续期望失败，另制真实压缩的正例。样本和结果只进测试环境，报告记录构建版本、任务 ID、样本摘要与逐盘结果。

### 9.2 验收矩阵

T 编号是本文的验收场景。实施时将各场景拆为自动化断言或人工互操作用例，按第 10 节关联 Cairn AC。以下全部是待执行条件。

| 场景 | 步骤或注入点 | 必须观察到的结果 |
|---|---|---|
| T01 配置提取 | 用 VMware 多盘、多网卡包，打乱成员顺序，比较 `--print-ovf` 与原文，切换 OVF 1/2 和容量单位 | 合法包原文逐字节相同，CPU、内存、容量、网卡、控制器和 diskId 关联正确。乱序容错不得串盘 |
| T02 平台与出口 | 省略平台、选 QEMU、选 VMware，分别下载及存池。分别使用 RAW、QCOW2、VMDK 源 | 共 18 组组合。格式、后缀、声明、成员长度和清单一致，流可读且容量与内容无差异。旧 CLI 默认仍为 VMDK |
| T03 非回寻写出 | stdout 管道测试全零、首尾非零、非整簇、L2 边界、引用计数块边界及实际成员超过 8 GiB | 预告长度完全相等，QCOW2 经 check 无损坏和泄漏，解码后 compare 无差异，VMware 大盘通过兼容验证 |
| T04 固件与架构 | BIOS、EFI、缺架构、显式 ARM64、固件冲突、q35 配 IDE、依赖密钥的设备 | 正常样本映射和启动正确，缺省带提示，不支持项建盘前阻断，未复制 NVRAM 或秘密 |
| T05 压缩矩阵 | 两种成员格式 × identity/gzip × 三种工具目标格式，含大于 4 GiB 展开数据和随机回读 | 12 组逐字节比对，平台始终 RAW，成员不被整盘解包到任何目录 |
| T06 非法包 | 伪 gzip、截断、CRC 和摘要篡改、超预算、父链、外部文件、重复 ID、越界成员、危险 XML、源替换 | 均明确拒绝，任务无可见结果，无宿主文件读取或网络取回，检查无敏感日志 |
| T07 真正的下载 | 浏览器经 HTTPS 慢读、暂停、提前关闭，模拟工具在最后一个成员失败、过期和重放票据 | 无主机或代理归档文件，无整包 Blob。正常长度一致，异常客户端得到不完整响应且任务不成功，票据不可复用 |
| T08 池内发布 | 两任务同名，并发创建目标文件，注入 ENOSPC、取消、改名前后宕机 | 原文件摘要不变，最多一个完整结果可见。已发布内容可再次预览，私有文件按归属回收 |
| T09 本地路径 | A 读本地池，B 读共享池，分别把两盘映射至同池和不同目标池 | 选 local，无主机间盘传输，配置只指向已验 RAW。新 VM 关机，新 MAC 和 UUID 唯一，源包不变 |
| T10 跨机路径 | A 本地包导入 B 本地池，含 gzip 和普通盘，核对两端网络计数和磁盘写入位置 | 只有 A→B 传全量逻辑块。中心无盘流，A 无中间盘，B 无 OVA 副本。新盘摘要和容量一致 |
| T11 断点与隔离 | 第二盘中途断线、重放旧 epoch、错误偏移、封存回执丢失、目的端重启 | 第一个已封存盘不重写。旧写者被隔离，无错误封存、双写或重复 VM。无法确认时进入 unknown |
| T12 任务收敛 | 同键提交、排队取消、并发开机/删除、注册前后杀进程、提交同时取消 | 同键同参只建一次，异参冲突。恢复后至多一份有效结果，原对象无损。无主进程失联后错误释放锁 |
| T13 权限与审计 | 只读用户、跨用户查看和取消、撤权后取流、查看进程参数和日志 | 越权请求均被拒绝，任务关联、审计具备，票据、密码和原始 XML 不可见 |
| T14 容量与限速 | 20 GiB 与 500 GiB 稀疏盘、实写数据盘，设置 50 MiB/s，采集 RSS、各目录用量、IO 及网络曲线 | 满足第 9.3 节建议阈值。未出现等同归档或被解包盘大小的额外空间增长 |
| T15 页面 | Playwright 在单机和管理中心分别操作，两种出口、从池导入、刷新任务、恢复下载、失败重试 | 字段、确认项和 API 实际映射一致，禁用项有原因，任务详情能定位失败盘和结果 |
| T16 互操作 | 真实 VMware 导出后在本平台导入，本平台导出后在 VMware 部署。QEMU 包回导，检查 Linux 与 Windows 样本 | 实际开机，检查系统盘、数据文件、固件及网络。记录源目产品和版本、驱动条件、包摘要和启动证据，覆盖上级 REQ-VM-079 AC-1 |

### 9.3 验收阈值与灰度

建议首轮采用以下阈值，在双机环境记录原始结果供评审。未经验证的组合保持关闭。

- **资源**。每活动盘的工具进程组峰值 RSS 暂定 ≤ 768 MiB，单路控制面转发新增 RSS ≤ 64 MiB。采集包括 qemu-nbd 和解压服务的进程树、浏览器堆、nginx 临时目录、主机系统盘和工作池。500 GiB 样本不能引发线性整包缓存。仅允许目标文件或盘、必要配置和有界任务元数据。
- **限速与清理**。使用 [后台 IO 限速设计](io-rate-limit-design.md) 的读写口径，在供给充足时排除预热，连续 60 秒窗口的受限 IO 不超过 52.5 MiB/s。连接正常时取消后 60 秒内无活动传输进程、票据及临时对象。设备刷盘或关闭超时需显式显示清理中，超过 5 分钟告警，不能跳过安全核对释放锁。
- **上线**。先升级 SDK、工具包和代理，再滚动部署兼容新增表的控制面，最后开放 UI。按实际能力分别控制下载、存池、本机导入和跨主机导入。先跑工具回归与同机往返，再验证双机和 VMware，保留 JUnit、资源曲线与人工启动证据。
- **回退**。关闭新提交，允许已开始任务收敛或按第 8 节安全取消。确认无存活写者、未决提交和未回收租约后再回退服务。保留日志表、已发布 OVA 和已注册 VM，不能让旧版清扫器接手未决任务。

## 10. Cairn 需求与实施任务

上级 `REQ-VM-079` 已批准且由人工锁定。下列子需求按 P1 提请评审，沿用人工提出的 1.1 规划意向。工作项待排期。依赖列使用 `REQ-OVA-` 后三位，详细验收条件见各子需求 AC-1～AC-3。任务编号用于到 Cairn 查询对应实施说明。

| 子需求 | 工作项 | 牵头组件 | 交付内容 | 依赖 | 验收场景 |
|---|---|---|---|---|---|
| `REQ-OVA-001` | `WI-01M9VR50JKJHTHD4CAPVZ4HDSN` | aegis-tools | 实现 OVF 原文提取、规范化硬件清单和只读预检 | 无 | T01、T04、T06 |
| `REQ-OVA-002` | `WI-01M9VR60RS2YPX3W1HJ52ENBP0` | aegis-tools | 实现 QCOW2 顺序写出、VMDK 兼容和精确长度预告 | 001 | T02、T03、T07 |
| `REQ-OVA-003` | `WI-01M9VR71V0X11X1YM65HFYWDVJ` | aegis-tools | 实现有界 gzip 随机读适配器与统一磁盘转换接口 | 001 | T05、T06、T14 |
| `REQ-OVA-004` | `WI-01M9VR831V9GSN694Y38WSGM1N` | ferrovirt | 接通预计算、一次性下载授权与 HTTP 背压 | 002、008 | T07、T12、T13 |
| `REQ-OVA-005` | `WI-01M9VR947RABXW6MSFZ8Z5XXD6` | legatus | 实现池内归档预留、无覆盖发布与重启对账 | 002、008 | T08、T12 |
| `REQ-OVA-006` | `WI-01M9VRA6ZYM2TJSDNR4S63NA1V` | ferrovirt | 复用建机流程完成逐盘 RAW 写入和整机提交 | 001、003、008 | T09、T11、T12 |
| `REQ-OVA-007` | `WI-01M9VRB9S249G8AN43A2ES3204` | legatus | 扩展全量传输读端和跨主机接收会话 | 003、006、008 | T10、T11、T12 |
| `REQ-OVA-008` | `WI-01M9VRCCMCT8J4SNHNFBS20QRA` | ferrovirt | 建立任务日志、资源锁、幂等提交与恢复机制 | 无 | T08、T11、T12、T13 |
| `REQ-OVA-009` | `WI-01M9VRDERD36K55QVXGHCY91S8` | xvirt-client | 替换模拟向导，接入导出入口、池文件选择和任务详情 | 001、004–008 | T07、T13、T15 |
| `REQ-OVA-010` | `WI-01M9VREGQE8PR1776B5JDY4G5P` | xvirt-autotest | 补齐 Stage 44、双节点、浏览器与 VMware 互操作验收 | 001–009 | T01～T16 |

**实施顺序**。先并行冻结 OVF/工具契约（001）与任务恢复契约（008），用最小样本证明不可回寻 QCOW2 和 gzip 随机读可行。002、003 通过后并行开发两种导出和同机建机。007 复用 006 的目标盘和提交逻辑。009 可提前按接口样例开发，完成条件是接入真实链路。010 从第一批样本开始积累证据，最后执行整体验收。开发期间不得把任务建立、工具单测或本文评审当作版本验证通过。

**评审建议**。优先确认第 1.1 节的关机限制与首批存储范围、第 3 节的 VMware 互操作样本和无清单策略，以及第 9.3 节资源阈值。若需要扩展在线导出或 ARM64 执行，单独增加一致性、固件及宿主能力验收项。

# 虚拟机 CPU 兼容性改进方案

> 版本 v0.4（2026-12-23）· v0.4 补上带内存的快照和运行中不能改 CPU 的限制（§5.1，未编译未验证）。C1～C10 已全部实现并通过四仓 CI 与双机 Intel 物理环境（`118` / `168` / `50`）API + Playwright 回归验证（`TRUN-01MAGEY2NFE28WZ1NGTR2CM45K`）；剩余异构硬件（跨代 / 不同物理地址位数 / Intel 与 AMD 互迁）及多操作系统真机装机项跟踪于 `WI-01MAEQYMSDEDND5A2Q6C5R004P`
> 范围：ferrovirt、lictor、legatus、xvirt-client
> 关联需求：`REQ-CLU-017`（CPU 兼容模式与迁移）、`REQ-VM-012`（x86-64-v2/v3 兼容基线）、`REQ-VM-084`（虚拟硬件兼容版本）
> 上级设计：[cluster-scheduling-power-design.md](cluster-scheduling-power-design.md) §4。本稿第 3.1 节要改动其 §16 第 1 项“跨厂商只用 `qemu64`”，2026-12-22 已确认

## 1. 目标

1. 同一集群内主机 CPU 不同（跨代或跨厂商）时，虚拟机能在集群内迁移；不能迁移的，事先给出原因。
2. 虚拟机看到的 CPU 不能太老，主流操作系统都能启动；所选 CPU 不满足系统要求时，在新建时就提示。

现有机制已经具备：集群三种 CPU 模式、主机可运行型号由 QEMU 实测、开机与迁移前检查、命名型号带 `enforce`。本稿只补缺口。

## 2. 现状与问题

### 2.1 指令集级别与操作系统

| CPU 设置 | x86-64 级别 | RHEL 9 系 | RHEL 10 | Windows 11 24H2 / Server 2025 |
|---|---|---|---|---|
| `qemu64`（当前跨厂商基线） | v1，缺 SSSE3、SSE4.1、SSE4.2、POPCNT | 不行 | 不行 | 不行 |
| Nehalem、Westmere、SandyBridge、IvyBridge、Opteron_G4/G5 | v2 | 可以 | 不行 | 指令集满足 |
| Haswell 及以上、EPYC 及以上 | v3 或 v4 | 可以 | 可以 | 指令集满足 |
| 主机直通 | 跟随主机 | 看主机 | 看主机 | 看主机 |

- 级别取自 QEMU 自带的 `docs/system/cpu-models-x86-abi.csv` 与 11.1 分支 `target/i386/cpu.c` 的型号定义。
- 系统要求：[RHEL 9 要求 v2](https://access.redhat.com/node/6833751)；[RHEL 10 要求 v3](https://access.redhat.com/solutions/7122807)；[Windows 11 24H2](https://www.tomshardware.com/software/windows/microsoft-updates-windows-11-24h2-requirements-cpu-must-support-sse42-or-the-os-will-not-boot) 与 [Windows Server 2025](https://knowledge.broadcom.com/external/article/391911/windows-server-2025-and-windows-11-fail.html) 要求 SSE4.2 和 POPCNT。
- 本表只说明指令集是否满足，不代表已在本平台装过这些系统。Windows 11 还有 TPM、安全启动等要求。

### 2.2 问题清单

| 编号 | 优先级 | 问题 | 代码位置 | 后果 |
|---|---|---|---|---|
| C1 | P0 | 跨厂商基线固定 `qemu64`，没有 v2/v3 通用型号 | ferrovirt `cpu_compat.rs`；xvirt-client `clusterSchedModel.js`、`NewVmWizard.jsx` | 混合集群里跟随基线的新系统起不来；`REQ-VM-012` 未实现 |
| C2 | P0 | 运行中改 CPU 后迁移：检查用开机时的有效定义，目的端却用改过的 `config.xml` 生成 `-cpu` | ferrovirt `vm_update_db.rs`、`cpu_compat.rs`；lictor `migrate/mod.rs` 的 `export_sync` | 目的端 CPU 与客户机正在用的不一致，客户机可能崩溃 |
| C3 | P0 | 没有统一物理地址位数：同厂商基线不写入 `cpu_phys_bits`，虚拟机用 `host-phys-bits=on`；检查只在虚拟机带明确位数时才比较 | ferrovirt `put_cluster_cpu_compat`、`check_vm_host_compat`；lictor `qemu/build.rs` | 46 位与 52 位主机混用时检查不出，迁移后客户机看到的位数变化 |
| C4 | P1 | HA 候选主机 `allowed_nodes` 只看存储与启用状态 | ferrovirt `cluster_ha_sync.rs` | 故障后可能选到启动不了该 CPU 的主机 |
| C5 | P1 | 集群的“新建虚拟机默认 CPU”只存库；向导与接口默认都是主机直通 | ferrovirt `vm_create.rs`；`NewVmWizard.jsx` | 启用了基线，新虚拟机仍绑在同代主机上 |
| C6 | P1 | “跟随集群基线”只在创建时解析一次；编辑界面也没有这个选项 | ferrovirt `vm_create.rs`、`write.rs`；`EditVmDialog.jsx` | 改基线后重启不生效，与原稿 §4.7 不符 |
| C7 | P1 | 机器类型只写 `q35`，不固定版本 | legatus `xml_builder.rs`；lictor `qemu/build.rs` | QEMU 大版本滚动升级期间，新旧主机之间迁移可能失败；升级后冷启动虚拟硬件会变 |
| C8 | P2 | 基线推荐的排序表不含 `-noTSX`、`-IBRS` 等变体；未带版本的型号取第 1 版，Skylake 及更早型号与初代 EPYC 不含 Spectre 防护特性 | ferrovirt `cpu_compat.rs` 的 `INTEL_GEN_RANK`、`AMD_GEN_RANK` | 关闭 TSX 的新主机被推荐到 `Broadwell-noTSX`；客户机缺防护 |
| C9 | P2 | 编辑失败回滚的列清单缺 `cpu_vendor`、`cpu_phys_bits`、`cpu_compat_follow_cluster`；备份恢复与容灾落地也不带这三项 | ferrovirt `vm_edit_undo.rs`、`backup_restore.rs`、`dr_realize.rs` | 编辑失败后库里残留新值；恢复出的虚拟机丢失设置 |
| C10 | P2 | “暴露 VT-x/AMD-V”“CPUID 掩码”两个选项不下发；`host-model` 实际就是主机直通；型号列表写死，没用主机实测结果 | `NewVmWizard.jsx`、`EditVmDialog.jsx`、`cpuModels.js` | 界面误导 |

C9 是写本稿时新发现的，其余与 2026-12-22 的审查结论一致。

## 3. 方案

### 3.1 通用型号分三档（C1）

| 平台型号 | 生成的 `-cpu`（示意） | 用途 |
|---|---|---|
| `x86-64-v2`（混合集群默认） | `qemu64,vendor=GenuineIntel,ssse3=on,sse4.1=on,sse4.2=on,popcnt=on,aes=on,pclmulqdq=on,enforce` | 除 RHEL 10 外的主流系统 |
| `x86-64-v3` | v2 + `avx,avx2,bmi1,bmi2,f16c,fma,abm,movbe,xsave` | 全部主机支持 v3，或要运行 RHEL 10 |
| `qemu64` | 保持不变 | 老系统；已有虚拟机 |

- QEMU 没有名为 `x86-64-v2` 的型号。平台名到参数的展开**只在 lictor 一处**完成，其他组件只传平台名，避免多份清单不一致。
- `aes`、`pclmulqdq` 不属于 v2 标准，加上是为了避免加密明显变慢；代价是主机须为 Westmere / Bulldozer 及以后。
- 厂商字符串仍固定 `GenuineIntel`，理由见原稿 §4.4。
- 主机是否支持某一档，按展开后的特性集合是否包含于主机实测的 `kvm_cpu_features` 判断；没有探测结果时按“未知”拒绝设为基线，不默认放行。
- 推荐规则：两家厂商都有时推荐全部主机都支持的 `x86-64-v2`；全部支持 v3 时提示可选 v3，不自动选；连 v2 都不满足时才退到 `qemu64` 并警告哪些系统起不来。
- 旧版 lictor 不认识新型号，会拒绝启动。主机上报支持该能力后，才允许集群选用。
- 已有 `qemu64` 虚拟机和集群不自动改动。
- 通用型号不含 Spectre 防护特性（两家厂商的特性位不同），界面要写明，安全要求高的场景用同厂商基线。

### 3.2 迁移沿用开机时的定义（C2、C7）
- lictor 启动成功后，把实际 `-cpu` 参数和实际机器类型（如 `pc-q35-11.1`，从 QEMU 查询）写入运行记录，做法同现有的 `cputopo-<uuid>.json`。
- 迁移导出时以运行记录覆盖 `config.xml` 里对应内容；目的端生成同一份参数。集群基线改动后待生效的 CPU 定义仍保留，下次冷启动时使用（虚拟机自己的 CPU 设置运行中不能改，见 §5.1）。
- 升级前已在运行、没有记录的虚拟机，从 QEMU 进程的命令行取得；取不到则拒绝迁移并提示重启。
- 新建虚拟机把机器类型固定为当时的具体版本；升级机器类型由用户在关机后主动操作，对应 `REQ-VM-084`。

### 3.3 物理地址位数（C3）
- 同厂商基线也自动取成员主机最小值并写入集群。位数更小的主机加入时拒绝，提示先降低集群值，并列出需要重启的虚拟机。
- 有效定义增加实际位数：没有指定时，记录开机主机的位数。
- 在线迁移时，没有固定位数的虚拟机要求两端**相同**；固定了位数的要求目的主机不小于该值。

### 3.4 默认值、基线跟随与 HA（C4、C5、C6）
- 请求没有指定 CPU 时，按集群设置取默认值：启用基线则跟随基线，未启用则为主机直通。向导按所选主机的集群预选。
- 跟随基线的虚拟机每次冷启动前重新解析，写回配置后再开机；运行中的不变，界面列出“需重启生效”。
- `allowed_nodes` 增加 CPU 过滤：按冷启动规则判断（重启后是新的开机，不要求与原主机同代）。主机能力、虚拟机 CPU 或集群基线变化时重新同步。过滤后没有候选主机时告警，不能静默退出 HA。

### 3.5 按操作系统提示（C1、C10）
- 平台维护一张系统到最低级别的表，前后端共用一份数据。
- 新建和编辑时比较所选系统与 CPU 级别：已知起不来的拦截，允许用户明确确认后继续；系统未知时不拦。
- 型号列表改用主机实测结果，显示“可运行主机数 / 总数”和对应级别；删除不起作用的两个选项；`host-model` 不再提供新选，旧值按主机直通显示。

### 3.6 其余（C8、C9）
- 排序表补全变体；同代优先选带防护特性且全部主机可运行的变体。
- 三个字段补进回滚清单、备份恢复与容灾落地。

## 4. 验证

以往实测只覆盖两台同代 Intel 主机（原稿 §17）。改完后至少需要：

| 项 | 环境 | 通过标准 |
|---|---|---|
| v2 启动 Rocky 9、Windows 11 24H2、Server 2025；v3 启动 RHEL 10 系 | 一台 Intel 主机 | 能安装、能重启 |
| `qemu64` 配上述系统 | 同上 | 新建时被拦截 |
| 运行中改 CPU 再迁移 | 两台主机 | 目的端 `-cpu` 与源端相同，客户机正常；重启后用新配置 |
| 位数不同的主机间迁移 | 两台位数不同的主机 | 未固定时拒绝，固定后成功 |
| 跨代迁移，跟随基线 | 两台不同代 Intel 主机 | 往返成功 |
| HA 重启 | 两台能力不同的主机加一台可故障主机 | 只在能运行的主机上重启 |
| 新旧 QEMU 之间迁移 | 两个 QEMU 版本 | 旧到新成功 |
| Intel 与 AMD 往返迁移，Linux 与 Windows 各一 | 各一台物理机 | 往返后长稳运行 |

最后一项完成前，不对外承诺支持跨厂商在线迁移：[社区有同类环境迁移后卡死的反馈](https://forum.proxmox.com/threads/live-migration-freezes-between-intel-and-amd.168213/)。

## 5. 确认事项

已确认（2026-12-22）：

1. 混合集群默认基线由 `qemu64` 改为 `x86-64-v2`。
2. v2、v3 带 `aes`、`pclmulqdq`。
3. 启用基线的集群，新建虚拟机默认由主机直通改为跟随基线（由 C5 的工作项实现，本次未做）。

待定：

4. 海光、兆芯主机的厂商标识目前不识别，会被当作“未知”。是否纳入 1.0。

### 5.1 C1～C3 的实现约定

- **升级顺序**：主机升级后才会上报 `x86-64-v2` / `v3`。没上报的主机不能使用这两个型号；有这样的主机时，混合集群默认退到 `qemu64` 并给出警告。
- **已有集群不变**：已经是跨厂商模式的集群保持原基线，要改须在集群设置里选。
- **迁移沿用源端参数**：源端从运行中的 QEMU 进程读出 `-cpu`，随配置带到目的端照用；读不到就拒绝迁移。两端都升级后才生效，任一端是旧版本时仍按配置生成。
- **位数**：两种基线模式都固定为成员主机的最小值。没有固定位数的虚拟机，两端主机位数不同就不能在线迁移。位数小于集群值的主机不能加入，须先调低集群值。
- **AMD 厂商字符串的通用型号只能在 AMD 主机运行**（原稿 §17 第 4 项实测会让客户机崩溃，检查里原先漏了）。
- **带内存的快照（2026-12-23 补上，代码已写，未编译未验证）**：快照存下当时的整份配置、实际的 `-cpu` 和机器类型，恢复时先放回配置再启动。主机跑不了当时的 CPU 时，在动磁盘之前拒绝，可以改为只恢复磁盘和配置。规则见 [架构梳理](../xvirt-architecture.md) §8.2.3。
- **运行中不能改 CPU（同上）**：上限、拓扑、模式、型号这些只能关机后改，平台拒绝，界面禁用。运行中热添加的 vCPU 逐个记在主机的配置文件里，迁移目的端照样重建。

## 6. 工作项

| 工作项 | 优先级 | 状态 | 内容 | 对应问题 |
|---|---|---|---|---|
| WI-01MAEQQ2X3M9B85A6YN2WMQ9MV | P0 | 待验收 | 增加 x86-64-v2 / v3 通用型号，混合集群不再只用 qemu64 | C1 |
| WI-01MAEQR4EF6PWZ5YERN84BMXB6 | P0 | 待验收 | 运行中改 CPU 后迁移，目的端 -cpu 与源端不一致 | C2 |
| WI-01MAEQS2K7R2HBDJ6KCGEB5XXS | P0 | 待验收 | 没有统一物理地址位数，迁移检查发现不了差异 | C3 |
| WI-01MAEQSZFYDDCTKPT0K7H6QJQQ | P1 | 待验收 | HA 候选主机不看 CPU（含过滤为空触发告警与变更自动重算） | C4 |
| WI-01MAEQTXT3TMM6ZR5PWG8ECZRG | P1 | 待验收 | 新建默认值不按集群设置，改基线后重启不生效 | C5、C6 |
| WI-01MAEQVVQYYCKAHQ0KAYHMEBW7 | P1 | 待验收 | 机器类型未固定版本，QEMU 大版本滚动升级时迁移可能失败 | C7 |
| WI-01MAEQWQTHJ7P29TJMYQG0CVXA | P2 | 待验收 | 基线推荐缺型号变体，编辑回滚、备份恢复与容灾落地丢 CPU 字段 | C8、C9 |
| WI-01MAEQXQTZ46ADRRATKX257ZNM | P2 | 待验收 | 按操作系统提示最低 CPU 级别，清理界面误导选项 | C10 |
| WI-01MAEQYMSDEDND5A2Q6C5R004P | P1 | 待异构环境验证 | 真机验证（新系统启动、跨代、位数不同、Intel 与 AMD 互迁） | §4 全部 |

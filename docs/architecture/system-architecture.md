# xvirt 整体架构基线与原则

版本：v0.1（2026-11-27，初稿，待评审）

本文是**规范性**文档：写明整体架构的分层、各层的所有权、组件之间允许的调用关系，以及全系统通用的设计原则。新增功能、新增 API、修 bug 时都要对照本文；与本文冲突的改动，要么改方案，要么先改本文并说明理由。

- 系统现状的详细描述（各链路、各功能怎么实现）在 [`xvirt-architecture.md`](../../xvirt-architecture.md)，本文不重复。
- 各组件内部的代码架构在各子仓的 `docs/ARCHITECTURE.md`，索引见 §8。
- 本文哪些地方现状还没做到，在 §7 单列，由[架构审计计划](audit-plan.md)跟踪。
- L3 主机代理从 `hyper-agent` 替换为 Rust 实现 `legatus` 的目标与过渡安排，见临时过渡文档 [`system-architecture-legatus.md`](system-architecture-legatus.md)（待满足其 §8 条件后并入本文）。

## 1. 目标

架构服务于三个目标，按优先级排序。原则冲突时，靠前的优先。

1. **高可用**：单个组件重启或单台主机故障，不影响正在运行的 VM，不丢已确认的数据。
2. **可维护**：一个功能该改哪个组件、哪一层，有唯一答案；同一类事情全系统只有一种做法。
3. **资源高效**：管理面自身占用的 CPU、内存、IO 有预算，空闲时接近零开销，开销随 VM 数线性增长且斜率已知。

## 2. 分层

系统分五层。**调用只能自上而下，事件只能自下而上**。

```text
L1 展示层      xvirt-client（Web）、xvirt-dcui（本地终端）
                 │ REST / WebSocket
L2 控制面      ferrovirt（center 与每主机各一个实例）
                 │ ZMQ 请求（DEALER→ROUTER）      ▲ ZMQ 事件（PUB→SUB）
L3 主机执行层  hyper-agent（主机资源）、lictor（QEMU/QMP）、concilium（集群与 HA）
                 │ QMP / CLI / unix socket          ▲ QMP 事件
L4 数据面      QEMU fork、petrel、fulmar、cdp、aegis-sdk / aegis-tools、snapshot-helper
                 │ virtio-serial
L5 guest       xvirt-tools、cdp-agent
```

横切部分不属于任何一层，各层都可以用：监控（kestrel，现行为 VictoriaMetrics 栈）、打包与安装（xvirt、build-deb、lycan、fledge、xvirt-distro）、自动化测试（xvirt-autotest）。

规则：

- **R-L1 不跨层调用**。展示层只调 ferrovirt 的 REST / WebSocket；ferrovirt 只连 hyper-agent，不直接连 lictor、QEMU 或数据面守护进程；hyper-agent 要操作运行中的 VM，只能转给 lictor。
- **R-L2 下层不依赖上层**。L3 及以下的组件在 ferrovirt 不可达时必须能独立工作：VM 继续运行，HA 继续判定，主机重启后能按本地缓存恢复。
- **R-L3 数据面不含编排**。L4 组件只提供机制（读写、快照、复制、转换），不决定"何时做、对谁做"。编排放在 L2，单机内的原子组合放在 L3。
- **R-L4 同层之间走显式接口**。hyper-agent 到 lictor 走 ZMQ，concilium 到 lictor 走 CLI。不允许直接读写对方的状态文件或 import 对方的代码。

## 3. 所有权

每一类状态、每一种外部资源有且只有一个所有者。其他组件要读写，必须经所有者的接口。

| 状态或资源 | 唯一所有者 | 其他组件的访问方式 |
|---|---|---|
| MariaDB `mx`（资源模型、任务、快照元数据、资源规划、告警） | ferrovirt | REST API；agent 不连数据库 |
| 异步任务及其状态 | ferrovirt TaskManager | REST 查询，WebSocket 推送 |
| QEMU 进程与 QMP monitor | lictor | hyper-agent 经 ZMQ 转发；concilium 经 lictor CLI |
| VM 运行期 sidecar 文件（`placement.json` 等） | lictor | 只读 |
| 主机存储池、数据存储、网络、设备扫描 | hyper-agent | ferrovirt 经 ZMQ action |
| 主机资源规划的落地与放置控制 | hyper-agent（决策权威在 ferrovirt，主机上 `/etc/xvirt/resource-plan.json` 是缓存） | ferrovirt 下发 |
| 集群成员、选主、fencing 判定 | concilium | 配置由 ferrovirt 编排、hyper-agent 落盘 |
| petrel 集群映射与卷元数据 | petrel mon | hyper-agent 调 petrel 的命令或接口 |
| 虚拟磁盘文件的读写（VM 未运行时） | aegis-sdk（经私有 qemu-nbd） | aegis-img、aegis-cbt 等工具 |
| 时序指标 | kestrel | 各组件用 SDK 推送，ferrovirt 经查询口读 |

规则：

- **R-O1 单一写入者**。上表之外新出现的状态，设计时先指定所有者，写进本表。
- **R-O2 缓存必须标明是缓存**。主机本地保存的上层决策副本，只在上层不可达时使用，上层恢复后以上层为准。
- **R-O3 不绕过所有者**。发现需要绕过（例如直接调 `qemu-img` 改运行中 VM 的盘、直接改数据库），说明所有者缺接口，应补接口而不是绕过。

## 4. 组件间通信

全系统的组件间通信收敛到下面几种，不新增其他方式。

| 场景 | 方式 | 约定 |
|---|---|---|
| 展示层 ↔ 控制面 | REST + WebSocket | 资源一律用 UUID 定位，`name` 只用于显示 |
| 控制面 → 主机执行层 | ZMQ DEALER/ROUTER，action 请求 | 每个请求有超时；响应用统一信封 |
| 主机执行层 → 控制面 | ZMQ PUB/SUB，事件 | 事件允许丢，由周期对账兜底 |
| 主机内组件之间 | ZMQ 或 unix socket | 不走 TCP 回环暴露到外网口 |
| 调用数据面工具 | 子进程 | 必须带超时；失败时取 stderr 作为诊断；见 R-C3 |
| guest ↔ host | virtio-serial | 一条 channel 一种协议 |

规则：

- **R-C1 写操作异步化**。所有会改变资源状态、或耗时不可预估的操作，在 ferrovirt 建任务后立即返回，进度经 WebSocket 推送，前端另有轮询兜底。
- **R-C2 事件为主，对账兜底**。状态变化靠事件传播；每一种靠事件维护的状态，都要有对应的周期对账路径，事件丢失后能在一个对账周期内自愈。
- **R-C3 出站调用必须有界**。任何跨进程调用（ZMQ 请求、HTTP、QMP 命令、子进程）都要有超时。超时后的状态必须明确：要么已回滚，要么标记为"未知，待对账"，不能当作成功或静默忽略。
- **R-C4 接口向后兼容**。action、REST 字段、事件 topic、磁盘和网络格式只增不改；要改语义就新增一个，旧的保留到所有调用方切换完。滚动升级时新旧版本会共存。
- **R-C5 错误可追溯**。错误沿调用链向上传递时保留最底层的原因，不能在中间层吞掉或替换成笼统的"操作失败"。

## 5. 通用设计原则

### 5.1 失败处理

- **R-F1 先生效再落库，失败必回滚**。修改配置类操作，先在执行层生效，成功后再写数据库。中途失败要回滚到操作前的状态，只删除本次新建的文件，不动原有的。
- **R-F2 操作幂等**。同一个请求重复执行，结果一致。重试、对账、重启恢复都依赖这一点。
- **R-F3 重启安全**。任何管理面组件都可以在任意时刻被杀掉并重启：
  - 不影响运行中的 VM（QEMU 在独立的 systemd scope 里）；
  - 重启后能找回自己管理的对象（重连 QMP、重读状态文件）；
  - 被打断的任务有明确结局（失败并回滚，或续跑），不能永远停在"进行中"。
- **R-F4 半成品不留痕**。创建类操作失败或被中断时，删除自己创建的半成品；无法确定归属的不删，记日志。
- **R-F5 不吞异常**。捕获异常后要么处理，要么带上下文重新抛出，要么记日志；不允许空的 `except: pass`、被丢弃的返回值、生产路径上的 `unwrap()`。

### 5.2 资源使用

- **R-R1 空闲零轮询**。能用事件的地方不轮询。必须轮询的，周期写成具名常量，并说明为什么不能用事件。
- **R-R2 一切有界**。队列、缓存、连接池、线程池、重试次数、日志文件都有上限，达到上限时的行为（阻塞、丢弃、报错）要明确。
- **R-R3 周期路径不起子进程**。每隔几秒就跑一次的采集和对账路径，直接读 `/proc`、`/sys`、netlink 或用库，不 fork 外部命令。
- **R-R4 每 VM 开销可计**。每多一台 VM，各管理组件增加多少线程、fd、内存、周期性系统调用，要能说出数字。
- **R-R5 数据路径少拷贝**。数据面的 IO 路径上，每次拷贝和每次分配都要有理由；缓存模式显式指定，默认 `none`（O_DIRECT），不依赖宿主机页缓存。
- **R-R6 管理面让路**。管理面组件运行在资源规划划出的系统保留核和内存里，不与 VM 抢资源。

### 5.3 代码组织

- **R-M1 一类事情一种做法**。每个组件对"加一个接口""跑一个子进程""返回一个错误""写一个状态文件"各有一种标准做法，写在该组件的 `ARCHITECTURE.md` 里。发现第二种做法，要么统一，要么在文档里说明例外。
- **R-M2 层内依赖单向**。组件内部分层（入口 → 业务 → 基础设施），只能上层依赖下层。
- **R-M3 文件和函数有规模上限**。具体数字由各组件文档给出；超限时拆分，不靠折叠注释。
- **R-M4 不复制代码**。两个组件需要同一段逻辑，抽成库或工具，由一方拥有。当前的重复见 §7。
- **R-M5 改动带测试，含失败用例**。新增功能和修 bug 都要带测试，测试要覆盖失败路径（回滚、超时、非法输入）。
- **R-M6 文档与代码同步**。改动了本文或组件 `ARCHITECTURE.md` 描述的结构，同一次提交里更新文档。

## 6. 变更检查单

提交涉及新功能、新 API 或 bug 修复时，逐条自查。任何一条答不上来，先补设计。

1. 这个改动属于哪一层、哪个组件？有没有跨层调用（R-L1）？
2. 新增的状态归谁所有？有没有第二个写入者（R-O1）？
3. 新接口是否沿用该组件的标准做法（R-M1）？是否向后兼容（R-C4）？
4. 所有出站调用有超时吗？超时后状态是什么（R-C3）？
5. 中途失败会留下什么？能回滚吗？重复执行安全吗（R-F1、R-F2、R-F4）？
6. 组件此刻被杀掉重启，会怎样（R-F3）？
7. 新增了轮询、线程、常驻连接或缓存吗？上限是多少（R-R1、R-R2）？
8. 每 VM 开销增加了多少（R-R4）？
9. 测试覆盖失败路径了吗（R-M5）？
10. 文档更新了吗（R-M6）？

## 7. 已知偏离

现状与上述原则不一致的地方。这里只列跨组件的；组件内部的偏离记在各组件文档里。全部由[审计计划](audit-plan.md)核实和跟踪。

| 偏离 | 违反 | 说明 |
|---|---|---|
| center 纳管连的是主机上的 ferrovirt，纯 compute 角色原先不启 ferrovirt | R-L2 | 已在 xvirt `bed0917` 修，待验证 |
| concilium 迁移 RA 是桩，在线迁移由 ferrovirt 直接编排 | R-O1 | HA 与迁移的决策权分在两处，需要明确最终归属 |
| 监控栈新旧并存，全新 ISO 没有时序库 | R-M1 | 1.0 已定切到 kestrel |
| 共享存储 OCFS2 与 fulmar 并存，fulmar 未编译 | R-M1 | 过渡期 |
| 磁盘工具多套：`imgtools`、`aegis-tools`、`xvirt-blockdiff`、`xvirt-snapmig`、`qemu-img` | R-M4 | 职责有重叠，需要划清或合并 |
| hyper-agent 与 lictor 约 78% 的代码逐行相同（服务框架、QEMU 命令行拼装、配置解析等），各自还留着对方职责的死代码 | R-M4 | 见两个组件的文档 |
| concilium 的生产 RA 在 hyper-agent 仓里；concilium 状态检查失败时的处理可能导致双启 | R-L4、R-O1 | 见 concilium 文档 |
| ferrovirt 的任务只在内存里，重启后不恢复 | R-F3 | 见 ferrovirt 文档 |
| conciliumd unit 没有 `After=xvirt-lictor` | R-F3 | 启动顺序只靠 `xvirtctl` |
| 大量能力"已实现未验证" | R-M5 | 见 `xvirt-architecture.md` §19 |

## 8. 组件架构文档索引

| 层 | 组件 | 文档 |
|---|---|---|
| L1 | xvirt-client | `xvirt-client/docs/ARCHITECTURE.md` |
| L1 | xvirt-dcui | `xvirt-dcui/docs/architecture.md`（另见 `xvirt-dcui/README.md`、`xvirt-dcui/packaging/xvirt-dcui.service`、`xvirt-dcui/packaging/dcui.toml.example`） |
| L2 | ferrovirt | `ferrovirt/docs/ARCHITECTURE.md` |
| L3 | hyper-agent | `hyper-agent/docs/ARCHITECTURE.md` |
| L3 | legatus（已替代 hyper-agent 运行，待升级为正式组件） | `legatus/docs/ARCHITECTURE.md`，另见 [`system-architecture-legatus.md`](system-architecture-legatus.md) |
| L3 | lictor | `lictor/docs/ARCHITECTURE.md` |
| L3 | concilium | `concilium/docs/ARCHITECTURE.md` |
| L4 | petrel | `petrel/docs/ARCHITECTURE.md` |
| L4 | fulmar | `fulmar/docs/ARCHITECTURE.md` |
| L4 | cdp | `cdp/docs/ARCHITECTURE.md` |
| L4 | aegis-sdk、aegis-tools | `aegis-sdk/docs/ARCHITECTURE.md` |
| L5 | xvirt-tools | `xvirt-tools/docs/ARCHITECTURE.md` |
| 横切 | kestrel | `kestrel/docs/ARCHITECTURE.md` |

暂不单独成文的：QEMU fork（遵循上游结构，自研部分见各功能设计稿）、cdp-agent、snapshot-helper、imgtools、xvirt-blockdiff、xvirt-snapmig、安装部署链。审计到这些组件时再决定是否补。

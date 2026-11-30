# xvirt 整体架构：引入 legatus 的过渡版

版本：v0.2（2026-11-30）

**这是一份临时文档。** 正式的整体架构基线仍是 [`system-architecture.md`](system-architecture.md)。本文描述主机代理从 hyper-agent 换成 legatus 之后的整体架构，以及换的过程中每个阶段的样子。等 legatus 完成适配（条件见第 8 节），本文的内容并入正式文档，本文删除。

阅读前提：本文只写**与正式文档不同的部分**和**新增的部分**。没有提到的层、所有权、原则都不变，以正式文档为准。

- legatus 的内部结构：`legatus/docs/ARCHITECTURE.md`
- legatus 与上下层的接口细节：`legatus/docs/INTERACTION.md`
- 迁移清单和并存方案：`legatus/docs/MIGRATION.md`

## 1. 为什么要换

hyper-agent 是 Python 写的，执行模型是“每个任务占一个线程，线程里同步等外部命令”。它的问题分两类：

| 问题 | 性质 |
|---|---|
| 一个任务占一个线程；全局解释器锁让同时返回的任务只能串行处理结果；改成全异步等于把 3.5 万行逐个函数改一遍 | 语言和执行模型造成的 |
| 没有准入控制，任务全部接收；运行中的任务不能取消；130 处外部命令没有超时；默认经 shell 执行；没有按对象互斥 | 设计缺口，与语言无关 |

legatus 用 Rust 写，任务是协程，两类问题一起解决。目标是：主机代理的线程数固定、不随虚拟机数增长；能同时接收和等待更多任务；每个任务有超时、可取消；所有队列有上限。

**当前状态（2026-11-30）**：hyper-agent 的 188 个 action 和全部后台工作已迁入 legatus（`git@kairos.xve-vt.com:local/legatus.git`，`43b3b3a`），CI 通过。新装的主机默认只运行 legatus，hyper-agent 的服务停用，安装包保留。已在双物理机上 PXE 重装后跑过全量回归。离升级为正式文档还差的几项见第 8 节。

## 2. 分层

层次不变，仍是五层，调用自上而下，事件自下而上。变化只在 L3 的组成。

### 2.1 目标（迁移完成后）

```text
L1 展示层      xvirt-client（Web）、xvirt-dcui（本地终端）
                 │ REST / WebSocket
L2 控制面      ferrovirt（center 与每主机各一个实例）
                 │ ZMQ 请求（DEALER→ROUTER）      ▲ ZMQ 事件（PUB→SUB）
L3 主机执行层  legatus（主机资源、主机入口）、lictor（QEMU/QMP）、concilium（集群与 HA）
                 │ QMP / CLI / unix socket          ▲ QMP 事件
L4 数据面      QEMU fork、petrel、fulmar、cdp、aegis-sdk / aegis-tools、snapshot-helper
                 │ virtio-serial
L5 guest       xvirt-tools、cdp-agent
```

与正式文档的唯一区别：L3 的 hyper-agent 换成 legatus。lictor 和 concilium 不变。

### 2.2 过渡期

过渡期 L3 里 hyper-agent 和 legatus 同时存在。分三个阶段，对 ferrovirt 都是透明的（它始终只连主机上的 5556 和 5558）。

```text
阶段 0（已完成）：独立验证
  ferrovirt ──▶ hyper-agent（5556 / 5558）──▶ lictor
                legatus（另一组端口，手工启动，不接生产流量）──▶ lictor

阶段 1（已完成，现保留为回退手段）：legatus 在前
  ferrovirt ──▶ legatus（5556 / 5558）─┬─▶ lictor
                                       └─▶ hyper-agent（本机回环）   ← 还没迁的 action 转给它

阶段 2（已完成）：逐族迁移，共 7 个波次

阶段 3（服务已停用，安装包未卸载）：下线 hyper-agent
  ferrovirt ──▶ legatus ──▶ lictor
```

阶段 1 的机制已经实现：legatus 配置兜底对端后把未登记的 action 转给 hyper-agent，hyper-agent 可以只绑回环并关掉对 lictor 事件的转发。现在作为回退手段保留，细节见 `legatus/docs/INTERACTION.md` 第 7 节。

### 2.3 L3 内部的分工

| 组件 | 管什么 | 不管什么 |
|---|---|---|
| legatus | 接收 ferrovirt 的全部请求；主机资源（存储、网络、设备、资源规划）；主机级的周期工作；把虚拟机运行期的操作转交给 lictor；把 lictor 的事件上报 | 不连 QMP，不启动 QEMU，不排虚拟机操作的先后 |
| lictor | QEMU 进程和 QMP；虚拟机运行期的全部操作；同一台虚拟机上操作的先后；把 QEMU 事件包装后发出 | 不接 ferrovirt 的请求，不管主机资源 |
| concilium | 集群成员、选主、隔离、HA 托管的虚拟机的启停决策 | 不执行具体操作，启停经 lictor 的命令行 |

这张表和正式文档里 hyper-agent 的分工相同。换的是实现，不是职责。

## 3. 所有权

正式文档 §3 的所有权表里，所有者是 hyper-agent 的三行，目标状态下所有者换成 legatus：

| 状态或资源 | 现在的所有者 | 目标所有者 | 过渡期 |
|---|---|---|---|
| 主机存储池、数据存储、网络、设备扫描 | hyper-agent | legatus | 一类资源整族迁移，迁完之前归 hyper-agent，迁完之后归 legatus。**同一类资源任何时刻只有一个所有者**，不允许两边各管一部分 |
| 主机资源规划的落地与放置控制 | hyper-agent | legatus | 同上 |
| petrel 守护进程的启动和对账 | hyper-agent | legatus | 同上 |

新增的状态：

| 状态 | 所有者 | 说明 |
|---|---|---|
| 主机上的任务表（任务号、状态、进度） | 主机代理（现在是 hyper-agent，目标是 legatus） | 只在内存里，重启即丢。权威的任务状态在 ferrovirt |
| 本机虚拟机状态表 | legatus | 由 lictor 的事件维护，每 60 秒向 lictor 对账。**是缓存，不是权威**（总则 R-O2）：运行期状态的权威在 lictor，资源模型的权威在 ferrovirt |

不变的：QEMU 进程和 QMP 归 lictor；数据库归 ferrovirt；集群状态归 concilium。

## 4. 组件间通信

通信方式不新增。正式文档 §4 表里涉及主机代理的三行，目标状态下把 hyper-agent 换成 legatus，协议不变：

| 场景 | 方式 | 变化 |
|---|---|---|
| 控制面 → 主机执行层 | ZMQ DEALER/ROUTER，端口 5556 | 协议相同。行为有三处不同，见下 |
| 主机执行层 → 控制面 | ZMQ PUB/SUB，端口 5558 | 帧格式和主题相同 |
| 主机内：主机代理 → lictor | ZMQ，本机回环 5560（请求）和 5561（事件） | hyper-agent 每次调用新建一条连接并占一个线程；legatus 所有调用共用一条连接，不占线程 |
| 调用数据面工具 | 子进程 | legatus 强制：不经 shell、必须有超时、取消时杀整个进程组、全进程子进程数有上限 |

**请求通道上三处行为不同**，ferrovirt 不改也能工作，但应该知道：

| 不同之处 | hyper-agent | legatus |
|---|---|---|
| 取消运行中的任务 | 不支持，回复错误 | 支持 |
| 任务太多 | 全部接收，在线程池里排队 | 超过上限回复 `E_BUSY` |
| 转交 lictor 的任务被取消 | 不适用 | 取消传给 lictor，最终状态以 lictor 的真实结果为准，可能是成功 |

**事件的范围**：主机代理上报的虚拟机事件全部来自 lictor。lictor 目前发出的有电源状态变化、QEMU 事件的包装（复位、关机及原因、看门狗、块设备 IO 错误、客户机崩溃）、客户机工具状态、增量备份位图失效、告警。QEMU 的其他事件（块作业完成、迁移阶段变化等）lictor 没有往外发。这一点不因为换成 legatus 而改变。

## 5. 通用原则的落实

正式文档 §5 的原则不变。区别是：hyper-agent 靠约定和逐处检查来遵守，legatus 把其中一部分做进了框架，业务代码不遵守就写不出来或者过不了登记。

| 原则 | hyper-agent 的现状 | legatus 的做法 |
|---|---|---|
| R-C3 出站调用必须有界 | 130 处外部命令没有超时 | 每个 action 声明超时；外部命令默认 60 秒超时，不能没有；对端调用必须给时间上限 |
| R-C5 错误可追溯 | 约 180 处吞掉异常 | 处理函数必须返回结果或带类别的错误；转交时对方的错误原样上报 |
| R-F3 重启安全 | 重启后任务丢失 | **没有改善**：任务表同样只在内存里。见第 7 节 |
| R-R1 空闲零轮询 | 6 个后台线程各自循环加 sleep | 周期任务统一登记，空闲时没有线程在转 |
| R-R2 一切有界 | 线程池 1024，任务队列无上限 | 任务数、各类别并发、子进程数、事件队列、输出大小都有上限 |
| R-R4 每 VM 开销可计 | 每个在执行的任务一个线程 | 每台虚拟机 0 线程、0 文件描述符、状态表一项 |
| R-M1 一类事情一种做法 | 靠文档约定 | 加 action、跑命令、报错、周期工作、事件处理各只有一个入口 |
| R-M5 改动带测试 | 测试多为 mock | 框架 38 个、业务 54 个单元测试，CI 每次运行；业务部分偏少，正确性主要靠实机回归 |

legatus 自己的规则（G-R1 到 G-R16）见 `legatus/docs/ARCHITECTURE.md` 第 5 节。其中两条是跨组件的约定，这里重复一遍：

- **不替 lictor 排虚拟机操作的先后。** 主机代理对转交给 lictor 的 action 不加按虚拟机的互斥。否则取消迁移的请求会排在迁移后面。
- **转交的任务以对方的真实结果为准。** 主机代理不在 lictor 给出结果之前报“已取消”。

## 6. 对各组件的影响

| 组件 | 要不要改 | 改什么 |
|---|---|---|
| ferrovirt | 协议上不用改 | 建议改三处以用上新能力：把取消下发给主机；把 `E_BUSY` 当作“稍后重试”；取消后以终态为准 |
| lictor | 不用改 | 建议：支持取消运行中的任务（现在只能取消排队中的）；把任务结果保留得更久，供主机代理重启后查询；需要时把更多 QEMU 事件发出来 |
| concilium | 不用改 | 它的资源代理经 lictor 的命令行启停虚拟机，不经过主机代理 |
| hyper-agent | 阶段 1 要改 | 监听地址可配置；可以关掉对 lictor 事件的转发 |
| xvirt（打包） | 要改 | 增加 legatus 的 systemd 单元和安装包；阶段 1 起调整两个单元的端口和启动顺序 |
| xvirt-autotest | 要改 | 阶段 1 之后全量回归跑在 legatus 前置的拓扑上 |
| kestrel | 不用改 | 指标推送随指标采集迁到 legatus 时，改用 Rust 的 SDK |

lictor 运行时 import 了 hyper-agent 的代码（Cairn 上的 SYS-36）。这个依赖解开之前，hyper-agent 的 Python 包要留在主机上，即使它的服务已经不运行。

## 7. 已知偏离和风险

本节是正式文档 §7 的补充，只列与 legatus 有关的。

| 偏离或风险 | 违反 | 说明 |
|---|---|---|
| 阻塞线程池没有上限 | R-R2 | legatus 有 24 处 `spawn_blocking`，运行时没有设上限，tokio 默认最多 512 个线程。线程数“固定、不随负载增长”的目标在阻塞操作多时不成立 |
| 15 处外部命令绕过框架 | R-C3 | 同步执行，没有超时，不能取消。包括快照树迁移的整盘拷贝：任务超时后子进程继续写目的盘，与 OT-U08 同类 |
| 业务代码单元测试偏少 | R-M5 | 约 2.4 万行业务代码 54 个单元测试，正确性主要靠实机回归 |
| 客户机指标没有消费者 | — | hyper-agent 用 `vm.guest.metrics` 喂本机 VM 指标，legatus 收到后不使用。要确认 kestrel 里的 VM 指标是否缺项 |
| 主机代理重启后任务丢失 | R-F3 | hyper-agent 和 legatus 都是如此。转交给 lictor 的操作在 lictor 那边继续执行，但主机代理不再知道结果。要补：未结束的任务落盘，重启后向 lictor 查询 |
| 过渡期同一职责有两个实现 | R-M1 | 不可避免。靠“整族迁移、同一类资源任何时刻只有一个所有者”来约束 |
| hyper-agent 的安装包不能卸载 | R-L4 | lictor 运行时 import 了 hyper-agent 的代码（SYS-36） |
| lictor 只能取消排队中的任务 | R-C3 | 转交类任务取消后要等 lictor 做完 |
| 请求和事件通道没有认证和加密 | — | 与 hyper-agent 现状相同，没有变差也没有变好 |

## 8. 升级为正式文档的条件

下面这些全部满足后，把本文的内容并入 `system-architecture.md`（L3 的组成、所有权表、通信表、组件文档索引），并删除本文。2026-11-30 的核对结果：

| 条件 | 状态 | 依据 |
|---|---|---|
| 1. 编译通过，单元测试全部通过 | 满足 | CI 任务 JOB-01M8MQFE1HR20Q15ZVRNG93SXZ：legatus 54 个、legatus-core 38 个单元测试全过，hyper-agent 并存测试和阶段 1 E2E 通过 |
| 2. 手工验证 lictor 不可达、取消、停机几个场景 | **没有找到记录** | 回归里覆盖了“主机代理离线”的场景（Stage 36、64），但没有看到针对 lictor 不可达、取消运行中的任务、SIGTERM 停机的单独验证 |
| 3. 接管对外端口，现有回归全部通过 | **基本满足，差 4 条** | 见下 |
| 4. 量过资源，并与 hyper-agent 对比 | **部分满足** | 量了空闲和运行期（6 至 8 个线程，常驻内存 8.8–18.4 MiB）；没有量高并发；没有同条件下 hyper-agent 的对比数字 |
| 5. 有 systemd 单元和安装包 | 满足 | xvirt `5acc8f5` 新增 `xvirt-legatus` 安装包和单元，首启自动启用 |

**条件 3 的细节。** 切换后的全量回归（Cairn TRUN-01M8MZEJP8FVRPK4T6YMQ0D3HJ）是 178/189，11 条失败。其中 7 条的原因是测试用例停的是 `xvirt-hyper-agent` 而不是正在运行的 `xvirt-legatus`，测试修正后（xvirt-autotest `507d0dc`）在后续两轮（TRUN #17、#18）里通过。剩下 4 条还没有通过记录：

2026-11-30 重跑（TRUN-01M8N54M6J5WND47T73AGBH0XK），4 条全部复现。逐条查了原因，这 4 条在 11-25 都通过过：

| 用例 | 原因 | 与 legatus 的关系 | Cairn |
|---|---|---|---|
| `stage36.alertrule.petrel_osd_down` | 停掉 OSD 后没有离线告警。数据链路是主机代理推给 kestrel 的 OSD 状态，现在由 legatus 推送；读代码没找到与 hyper-agent 的差异，原因未定位 | **可能有关** | RC-01 |
| `stage62.vm_feat.guest_tools_live_e2e` | ferrovirt 认为构建号不同就可升级，xvirt-tools 的降级检查忽略构建号、判为同版本而拒绝 | 无关（OT-T07 修复带来的不一致） | RC-02 |
| `stage63.vm_bugfix.snapshot_failure_atomic_rollback` | 删除失败的快照现在标 FAILED，用例按旧约定期望恢复为 ACTIVE | 无关（CTL-F11 修复改变了行为，需要定约定） | RC-03 |
| `stage64.edit_rollback.offline_config_write_failure` | 停掉主机代理后任务在关机核验阶段就失败，走不到写配置；产品行为正确，用例过时 | 无关（SYS-10 修复后用例需要改） | RC-04 |

在条件 2、3、4 补齐之前，正式文档里只保留指向本文的说明。

## 9. 组件文档索引（补充）

| 层 | 组件 | 状态 | 文档 |
|---|---|---|---|
| L3 | legatus | 已替代 hyper-agent 运行，待升级为正式组件 | `legatus/docs/ARCHITECTURE.md`、`legatus/docs/INTERACTION.md`、`legatus/docs/MIGRATION.md`、`legatus/README.md` |

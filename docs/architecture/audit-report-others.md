# 其余组件审计报告（P4）

版本：v0.1（2026-11-27）

范围：[审计计划](audit-plan.md) §2 的批次 C、D、E：

- 展示与 guest：xvirt-client、xvirt-dcui、xvirt-tools、cdp-agent
- 横切：kestrel、xvirt（打包与 `xvirtctl`）、lycan、fledge、xvirt-distro、xvirt-autotest
- 外围工具：snapshot-helper、imgtools、xvirt-blockdiff、xvirt-snapmig、aegis-tools、xdesk-client

依据[整体架构基线与原则](system-architecture.md)（下称"总则"）和各组件的 `docs/ARCHITECTURE.md`。前三阶段的发现见 [P1 报告](audit-report-system.md)（SYS）、[P2 报告](audit-report-control.md)（CTL）、[P3 报告](audit-report-dataplane.md)（DP），本报告不重复，只在相关处引用。

## 0. 方法与可信度

- **只读代码**，没有编译、运行或实测。故障场景是按代码推演的，没有复现。
- 可信度标注：
  - **已复核**：我直接读了相关代码确认。本报告里已复核的条目列在 §1.3，表格里的"可信度"一列沿用走读时的标注；
  - **已读**：走读时读到了代码，有文件行号，没有二次核对；
  - **推断**：依赖运行时行为，要在测试机上验证。
- "产品路径"：**现行**指在当前出包的功能路径上；**潜在**指对应功能还没有接入控制面。
- 没有读到的部分：
  - **xvirt-dcui 的源码不在工作区**，只有打包壳。它的鉴权方式、运行身份、失败时 tty1 的行为都没审，要先把源码仓拉进来。
  - Cairn 流水线的定义不在仓库里，流水线是否跑测试、是否钉了签名指纹没能核实。
  - cdp-agent 的 Windows 驱动只做了抽查；xvirt-client 的 `EditVmDialog`、`NetworkDialogs`、`HostDialogs`、`NewDatastoreWizard` 内部逻辑没有细读；xvirt-autotest 的用例除 stage 60、42 外只做了抽查。

## 1. 结论摘要

### 1.1 各部分的结论

| 部分 | 结论 |
|---|---|
| xvirt-client | 数据层清楚，端点与后端基本一致。问题在写操作没有统一抽象：确认、任务跟随、刷新各页面自己做；管理中心界面是第二套平行实现。最重的一条是**删除 VM 一律带 `force=true`**，把后端的保护关掉了 |
| xvirt-dcui | 源码不在工作区，未审 |
| xvirt-tools | 协议编解码稳健。问题在冻结安全（进程退出后 guest 一直冻着）、宿主端没有按"不信任 guest"写、Windows 上多个 RPC 注册了但没实现 |
| cdp-agent | 未接入产品，是手工 `insmod` 的原型。崩溃一致性不成立：WAL 启动即删、从不落盘，脏位图只在内存 |
| kestrel | 存储引擎主路径清楚，协议解码稳健，**生产方不会被它拖住**。但失败路径（磁盘满、IO 错误、时钟跳变、文件损坏）没有防护，也没有测试；数据目录在系统卷上且没有上限。现状不适合直接作为 1.0 唯一的监控通道 |
| 打包与升级 | **`dpkg -i` 本身不会杀 VM**，但这是靠"升级后什么都不重启"换来的：升级不生效，版本可任意混搭，没有回退来源。真正的中断风险在升级之后的主机重启：没有 VM 的优雅关机路径 |
| 安装链 | 主要风险是**擦错盘和重装循环**，不是装不上。无人值守选盘不看盘上有没有数据；防重装只存在于 fledge 一侧的一个 JSON 文件里 |
| xvirt-autotest | 定位是 API 回归，断言停在任务状态和数据库字段。没有客户机内数据校验，没有故障注入能力；备份、CDP、HA 故障转移、在线存储迁移、平台升级零覆盖。前三份报告里抽的 18 条严重发现，现有用例只部分覆盖 2 条 |
| 外围工具 | snapshot-helper 有一处会让内存快照静默损坏的缺陷。imgtools 没有调用方。按 §4.7 归并可净减约 6000 行 |

### 1.2 数字

- **初步观察的核实**：xvirt-client、xvirt-tools、kestrel 三个组件共 35 条，26 条确认，8 条部分确认，1 条是待查问题、已查清（kestrel 接入代码在各子仓 `main` 上）。没有被整条推翻的；有几条里的数字要更正，见 §2。
- **新发现 175 条**：A0 级 20 条，A1 级 72 条，A2 级 83 条。A0 里"现行"的 13 条，"潜在"的 7 条。

| 组件 | A0 | 其中现行 | A1 | A2 |
|---|---:|---:|---:|---:|
| xvirt-client | 2 | 2 | 11 | 11 |
| xvirt-dcui | 0 | 0 | 1 | 2 |
| xvirt-tools（含 lictor 宿主端） | 1 | 1 | 7 | 6 |
| cdp-agent | 5 | 0 | 6 | 3 |
| kestrel | 1 | 1 | 10 | 18 |
| xvirt 打包与 `xvirtctl` | 1 | 1 | 9 | 17 |
| 安装链（lycan、fledge、xvirt-distro、首启） | 6 | 6 | 11 | 13 |
| xvirt-autotest | 0 | 0 | 10 | 3 |
| 外围工具 | 4 | 2 | 7 | 10 |

说明两处我调整过级别的地方：xvirt-autotest 的 OT-E01、OT-E02 走读时标为 A0，我改为 A1，因为受影响的是测试集群而不是生产数据；但它们与 P3 的 DP-P30 叠加后是真实风险，见 §1.3 第 8 条。

### 1.3 最需要先看的八件事

1. **内存快照可能静默损坏（OT-U01，代码已复核）。** snapshot-helper 把"当前内存块"当成每个段的局部变量，段开头的页如果不带块名，就退回第 0 块；QEMU 那边这个状态是跨段保持的。VM 只有一个大内存块时碰巧一致；有多个内存块（多 NUMA 内存后端等）、段边界落在非第 0 块里时，页被写到错误的块。恢复出来的 VM 内存是错的，没有任何报错。触发频率要实测。
2. **删除 VM 一律强制（OT-C01，已复核）。** 前端 `remove` 默认 `force=true`，后端默认是 `false`。前端只凭本地缓存的电源状态把按钮置灰；缓存过期时点删除，后端先强制断电再删，默认连盘一起删。
3. **无人值守安装按名字找新建的 VM（OT-C02，前端已复核）。** 向导用 `names` 参数查列表，后端不认这个参数，返回全部 VM 后取第一个同名的，对它挂应答 ISO 并开机。有同名的已关机 VM 时，旧 VM 被重装。后端建 VM 时没看到名字查重。
4. **主机关机或重启等于给所有 VM 断电（OT-K01，单元和 scope 属性已复核）。** 没有任何单元在关机时对 guest 做 ACPI 关机；VM 的 scope 没有相对存储后端的停止顺序；lictor 收到 SIGTERM 只停事件循环。内核升级后重启走的就是这条路。
5. **无人值守安装会擦掉数据盘，PXE 会循环重装（OT-I01 至 I06，I01 和 I03 已复核）。** `target: auto` 取符合条件的第一块盘，不看盘上有没有文件系统或数据存储；petrel 的识别只靠分区标签。fledge 的未知主机策略设为 `auto` 时不落任何记录，而安装器把 PXE 固定为第一启动项，主机每次重启都被重装。
6. **冻结期间 xvirt-tools 进程退出，guest 文件系统一直冻着（OT-T01，已复核）。** 冻结列表和自动解冻定时器都只在进程内存里；新进程的 `fs.thaw` 返回 0 且不报错，宿主端当作成功。自升级脚本里的 `systemctl restart` 就能触发。
7. **升级 xvirt-init 包会重新启用首启脚本（OT-K02，已复核）。** postinst 每次都重建启用软链，下次重启整套首启逻辑重跑：重开防火墙、覆写 `.env`、重启服务；条件凑巧时还会再次给系统盘分区（OT-K23）。
8. **默认会跑的测试用例对默认 petrel 池执行带确认参数的删池（OT-E01，已复核）。** 断言是"应被拒绝"。P3 的 DP-P30 指出这个保护依赖 mon 内存里的用量，mon 刚重启时会放行。两条叠加，测试集群的默认池会被真删。

另外三条我也复核了：ferrovirt 的 `.env` 以 0644 安装且是 conffile（OT-K03）；Windows guest 的"关闭客户机"任务成功但 VM 不关机（OT-T05）；kestrel 的注册表启动时读到坏记录就截断重写（OT-S06），数据存储的键不含主机（OT-S07）。

### 1.4 对前面报告的更正

- **P3 §1.3 第 6 条**写"升级 fulmar 包就会触发 fulmard 退出"，不对。包的 postinst 不重启 fulmard，升级本身不触发；fulmard 崩溃、被杀或人工重启才触发。P3 报告已改。DP-U01 的发现本身不变。
- **P1 的 SYS-47** 记 `.xvdiff` 格式有两份编解码，实际是三份（Python、petrel-snapdiff、fulmar-ctl）。
- xvirt-client、xvirt-tools、kestrel 的"已知偏离"表里若干数字要更正，见 §2。

## 2. 初步观察的核实

### 2.1 xvirt-client

| 编号 | 结论 | 证据 | 更正 |
|---|---|---|---|
| D-1 | 确认 | `state/AppContext.jsx:323-351`（`tasks`、`alertList` 在同一个 memo 值里）；用 `useApp()` 的文件实数 42 | 另外 `pushTask`、`clearDoneTasks`、`removeAlert` 每次渲染都是新函数（:338-342） |
| D-2 | 部分确认 | `management/useInventory.jsx:368-381`（12 路并行）、`:401-418`（任何 `/topic/tasks` 或 `/topic/alerts` 帧都触发）、`:25,27` | "每秒重拉约两次"推翻：3 秒和 1 秒轮询不触发清单重拉，系统报告 SYS-57 已说明进度只有 0 和 100，一个任务约 1–2 次全量再加 `runTask` 结束后 400 ms 一次（`Console.jsx:292`）。新增两点见 OT-C10、OT-C14 |
| D-3 | 确认 | `hooks/useTaskFollow.js`；`NewVmWizard.jsx:27-42`；`Console.jsx:272-284`；`VMSnapshots.jsx:44-51`；固定延时后刷新约 25 处（如 `VmsPage.jsx:188`、`PetrelStorage.jsx:109,118`、`DvsMembers.jsx:38-39`） | 终态不一致在 `Console.jsx:279-280`：只认 success/completed/failed/error，不含 `canceled`。规定的统一 hook `useTaskFollow` 全仓只有 1 个调用方（`ResourcePlanTab.jsx:115`），且有 bug（OT-C07） |
| D-4 | 确认（行数为估） | `management/CloneVm.jsx`(348) 对 `wizards/CloneVmDialog.jsx`(86)；`VmDialogs.jsx` 的 EditVMDialog + `VmHardwareEditor.jsx`(323) 对 `EditVmDialog.jsx`(1585)；`AddHost.jsx`(448) + `CreateWizards.jsx` 对 `AddHostDialog.jsx`(145)；`Interactions.jsx` 的 VMConsole/TasksBar 对 `VMConsoleWindow.jsx`、`TaskDock.jsx`；`Icons.jsx` 对 `icons/index.jsx`；`Charts.jsx` 对 `primitives/charts.jsx` | 还漏了一对：center 内部快照有两套，`VmDialogs.jsx` 的 ManageSnapshotsDialog 和复用的 `VMSnapshots`（`Console.jsx:1016`），行为不同（OT-C04）。重复量级估 2000–3000 行 |
| D-5 | 部分确认 | 字节/容量格式化定义分布在 17 个文件（`storage/utils.js:33` 是公共版，其余各写）；手写 `modal-backdrop` 12 个文件，center 另有 11 个文件用自带 `xv-modal` | "14 个文件"应为约 16–17；"约 28 个"应为 12 + 11 = 23 |
| D-6 | 确认 | `useI18n()` 19 个文件、`useL()` 7 个文件 | 非注释行含硬编码中文的 jsx 为 81/100（粗筛），不是 73 |
| D-7 | 部分确认 | 用 `alert`/`confirm` 的文件 11 个，调用 34 处，另有 `window.prompt` 5 处（`Console.jsx:423,468,475,509`、`VMSnapshots.jsx:116`） | 静默 catch 严格计数约 74 处（空 catch 19 + `.catch(()=>{}/[]/null)` 55），不是 86 |
| D-8 | 确认 | `AppContext.jsx:120`；`api/vcenter.js:504`（XHR 上传）、`:656`（fetch 下载）；后两者遇 401 只抛带 status 的 Error，不派发 `xvirt:unauthorized` | — |
| D-9 | 确认 | 401 路径 `client.js:54-61` → `AppContext.jsx:307-314` 只调 `onLogout`；`wsDisconnect` 只在手动登出时调（`App.jsx:33`、`Console.jsx:195`）；`ws.js:44` 的 `connectHeaders` 在建客户端时取一次 | 推断部分成立，但 WebSocket 本就匿名（系统报告已记），实际影响是 401 后连接和订阅继续存活 |
| D-10 | 确认 | 全仓无 `componentDidCatch` / `getDerivedStateFromError` | — |
| D-11 | 确认 | `visibilitychange` 只在 `useInventory.jsx:438-451`；add 45 处、remove 32 处 | 确定的泄漏点 1 处：`Interactions.jsx:19` 在 `setTimeout(0)` 里加监听，卸载早于定时器时永不移除。其余差额多为同一 cleanup 里成对移除，未逐个核 |
| D-12 | 确认 | `onConnectionState` 只有 `AppContext.jsx:146,187` 和 `StatusBar.jsx:13` 在用 | center 的 `useInventory` 重连后也不重拉（只靠 60 秒轮询），且 center 外壳没有 WebSocket 断线提示（StatusBar 只在单机外壳里） |
| D-13 | 确认 | `vm/VMSummary.jsx:25-29`（fakeSeries）、`:31-36`（CPU MHz 固定取 38%、内存 56%、磁盘 22%，无明细时磁盘按 40 GB，`:460-466`）；`Sidebar.jsx:158` `'xv-host-01.lab.local'`；`App.jsx:130` `'xv-host'` | 漏了 center 的 Petrel（OT-C09） |
| D-14 | 确认 | `NewVmWizard.jsx` 2952 行、27 个组件；`EditVmDialog.jsx` 1585 行 | `Console.jsx` 的 App 组件有 33 个 `useState`，其中对话框类约 22 个，不是 35 |
| D-15 | 确认 | `Console.jsx:146,161`（`selectedId`、`currentTab` 是内存状态） | 单机侧也有：`VmsPage.jsx:217,288` 跳 `?tab=console`，但 `VmDetailPage.jsx:45` 不读查询参数，入口失效 |
| D-16 | 确认 | `App.jsx:98`；`dist/assets` 实测 941,522 B 和 505,805 B（9 月 14 日旧产物，`dist` 不入库）；noVNC 静态引入 3 处 | 3 处中 `vm/VMConsole.jsx` 是死文件，`Interactions.jsx` 在懒加载块里，进主包的只有 `VMConsoleWindow.jsx:9`（经 `App.jsx:19`） |
| D-17 | 确认 | `package.json` 的 devDependencies 无 eslint，无任何 eslint/ts/prettier 配置，`node_modules/.bin` 无 eslint；测试只有 `api/hostPick.test.mjs`；本仓无 CI 配置 | — |

### 2.2 xvirt-tools

| 编号 | 结论 | 证据 | 更正 |
|---|---|---|---|
| D-1 | 确认（结构已读，运行时卡住为推断） | `xvirt-tools/internal/transport/conn.go:213-215` 等 readLoop；`conn.go:268-272` 读不带 ctx 或期限；设备在 `conn.go:85-86` 才关 | 宿主端断开时读返回 EOF，不卡。卡住的场景是宿主端连着但不发数据（pong 超时）和 SIGTERM。另有 `awaitHello` 超时后读 goroutine 残留（`conn.go:240-243,261`） |
| D-2 | 确认，且比原描述更重 | `handlers/fs/fs.go:24,44` 不用 ctx；`platform/freeze_linux.go:160-165` 定时器在进程内；`cmd/xvirt-tools/main.go:48-54` 退出不解冻 | 进程重启后 `frozen` 为空，`fs.thaw` 返回 `thawed:0` 且不报错（`freeze_linux.go:175-195`），宿主端当作成功。见 OT-T01 |
| D-3 | 确认 | `conn.go:72,94`，会话成功后仍执行 `nextBackoff` | — |
| D-4 | 确认 | 全仓无 `CommandContext`；`DeadlineMS` 只在 `proto/proto.go:53` 定义，无人读取；`conn.go:285` 每请求一个 goroutine，无上限 | — |
| D-5 | 确认 | `platform/passwd_windows.go:23` | Linux 侧经 stdin 传口令，合规 |
| D-6 | 部分确认 | `platform/toolsmedia_windows.go:27-30` 确实拼字符串 | 唯一变量是盘符 D–Z，没有注入面。真正的问题是介质不校验，见 OT-A04 |
| D-7 | 部分确认 | Go 侧 5 个测试（`rpc/router_test.go` 3 个、`transport/codec_test.go` 2 个） | hyper-agent 和 lictor 的 `tests/test_xvirt_tools.py` 用的是 Python 写的 `FakeXvtDaemon`，没有跑 Go 二进制。handlers 和 platform 测试为 0 |
| D-8 | 部分确认 | `xvirt-tools/CLAUDE.md:138-140` 只列 3 个 RPC | 实际注册 16 个，不是 18 个：sys 6、net 2、metrics 1、ssh 1、storage 1、fs 3、tools 2 |
| D-9 | 确认，且文档互相矛盾 | `xvirt-tools/README.md` 和 `CLAUDE.md` 没有信任边界描述 | `hyper-agent/docs/XVIRT_TOOLS_PROTOCOL.md:362` 写"两端在同一信任域"，与 ARCHITECTURE §1"宿主机不得信任 guest"相反 |

### 2.3 kestrel

| 编号 | 结论 | 证据 | 更正 |
|---|---|---|---|
| D-1 | 确认（内核语义部分为推断） | `bins/kestreld/src/server.rs:195-208`（全局 `SYNC_FAILED`，只调 `syncfs`）、`:673-677`（失败只丢弃本轮标记）、`:769-772`；全仓无 `fsync`（`crates/kestrel-store/src/seg.rs:22`） | 没有"重试本轮"：失败后数据已从 `pending` 移走，下一轮 `syncfs` 成功就按更大的序号一并 ACK。推断：脏页错误已被上次调用消费，等于确认了未落盘的数据。另：`syncfs` 的对象是 `/var/lib/kestrel` 所在的整个文件系统（系统卷） |
| D-2 | 确认，影响比描述大 | `server.rs:759-763`；`seg.rs:851-853`（冻结）、`:790`（过期跳过冻结窗口）、`:820` | 发送失败只在封存线程已死时发生。更现实的是 `SealJob::run` panic：封存线程没有 `catch_unwind`（`server.rs:211-226`，查询线程有），`seal_busy` 永远为真，此后不再封存，该窗口也永不过期 |
| D-3 | 确认 | `README.md:17`；`tests/sdk_python_e2e.sh` 已写未跑；无共用向量 | 生产方（hyper-agent、lictor）只用 Python SDK，即未对服务端验证过的那个；C SDK 和 Rust SDK 在工作区内没有使用方。字节级对比见 OT-S27 |
| D-4 | 部分确认 | `server.rs:196,212,230`（均为无界 `mpsc::channel`） | 三条通道实际都被门控：sync 靠 `in_sync`（`:769`），seal 靠 `seal_busy`（`:759`），query 靠 256 计数（`:566`）。真正无界的在别处，见 OT-S02、OT-S08、OT-S13 |
| D-5 | 部分确认，基本可推翻"无界" | `seg.rs:70,420`；`engine.rs:1604-1606`（每次查询也会给在线对象追加一个块） | 每对象每日志的块数上限是该窗口内的行数；原始层窗口 900 秒、保留 2 小时后整窗删除（`seg.rs:783`），有界。例外是 D-2 的冻结窗口 |
| D-6 | 确认 | `engine.rs` 1644 行 | — |
| D-7 | 确认 | `http.rs` 无任何鉴权；默认 `0.0.0.0:7411`（`config.rs:30`）；打包改成回环（`xvirt/build-deb-xvirt/build-xvirt-debs.sh:349`） | 单节点：compute 只推往纳管时写死的 center IP（`ferrovirt/src/service/kestrel_conf.rs:55`），center 换 IP 或换口令要手动 `resync-monitoring` |
| D-8 | 确认 | `bins/kestreld/src/main.rs:4` | — |
| D-9 | 已查清 | 全部在各子仓 `main`（本地与 `kairos/main` 一致，提交日期 2026-11-23），不在 kestrel 仓 | K0 `xvirt fb2fea3`、K2 打包 `xvirt e5870f9`；K1 `hyper-agent 97718c8`（含 Petrel 覆盖，`kestrel_sink.py`）、`lictor 073ffe7`；K2 `ferrovirt 8a8aeb5`、`xvirt-client 3337dde`；K3 告警规则 `ferrovirt ae1c4de`（`src/service/alert_rule.rs`）；K4 纳管下发 `ferrovirt 143a592`（`kestrel_conf.rs`、`host_admin.rs:315`）。petrel 仓内没有 kestrel 代码。kestrel 仓只有 `main` 一个分支 |

## 3. 新发现

编号规则：`OT-C`（xvirt-client）、`OT-D`（xvirt-dcui）、`OT-T`（xvirt-tools 及其宿主端）、`OT-A`（cdp-agent）、`OT-S`（kestrel）、`OT-K`（打包与 `xvirtctl`）、`OT-I`（安装链）、`OT-E`（xvirt-autotest）、`OT-U`（外围工具）。每个前缀内按级别排序。"违反"一列的 C-、T-、S-、D-R 是各组件文档里的规则号，R- 是总则的原则号。

### 3.1 xvirt-client

| 编号 | 级别 | 对象 | 发现 | 违反 | 证据 | 可信度 | 产品路径 |
|---|---|---|---|---|---|---|---|
| OT-C01 | A0 | xvirt-client | 删除 VM 一律带 `force=true`，绕过后端"运行中不可删"的保护。 后端默认 `force=false`，前端只凭本地缓存的电源状态置灰按钮。列表过期时（他人开机、HA 拉起、事件丢失，center 清单最长 60 秒）点删除，后端先强制断电再删，默认连盘一起删。确认文案没有提"会强制关机"，`DeleteVmDialog.jsx:7-10` 的注释还写着"后端直接拒绝"。 | R-O2、R-C3、总则目标 1 | `api/vcenter.js:260-269`；`ferrovirt/src/controller/vcenter/vm.rs:199-212`、`service/write.rs:338-348`；调用点 `DeleteVmDialog.jsx:26-39`、`Console.jsx:459,464`；置灰依据 `Interactions.jsx:61-62` | 已读 | 现行 |
| OT-C02 | A0 | xvirt-client | 无人值守安装按名字找新建的 VM。 `vmApi.list({names:[…]})` 的过滤参数后端不认（只认 `templates`），返回全部 VM 后取第一个同名的，然后对它挂应答 ISO 并开机。若已有同名且关机的 VM，旧 VM 会被引导进自动安装，系统盘被重装。 | 总则 §4"一律用 UUID 定位"、R-O3 | `NewVmWizard.jsx:254-281`；`ferrovirt/src/controller/vcenter/vm.rs:90-100` | 前后端已读；"VM 允许重名"是推断（`vm_create.rs` 未见查重） | 现行 |
| OT-C03 | A1 | xvirt-client | 单机 VM 列表的批量电源操作会作用到看不见的行，且无确认。 `selVms` 取自全量 `vms`，搜索框只过滤 `view`。全选后再输入搜索词，点"关机/挂起"会发给所有先前选中的 VM；唯一提示是页脚的"已选择 N 项"。 | §1（误操作）、C-6 精神 | `VmsPage.jsx:113-123,142-156,265-273`，页脚约 `:475-476` | 已读 | 现行 |
| OT-C04 | A1 | xvirt-client | 破坏性操作一点即发，无确认。 (a) center 快照管理器的"还原到此快照""删除""删除全部"；(b) 两套界面的强制断电（SIGKILL）、reset、power_cycle。同一功能在共用组件 `VMSnapshots` 里是有确认的。 | C-3、总则目标 1 | `VmDialogs.jsx:164,165,175` → `Console.jsx:409-421`；`Console.jsx:435-439`；`VmDetailPage.jsx:217-270`；`VmsPage.jsx:220-222`；对照 `VMSnapshots.jsx:80,101` | 已读 | 现行 |
| OT-C05 | A1 | xvirt-client | 角色探测失败就按单机界面渲染，且不重试。 `/api/sys/info` 只拉一次，失败或未返回时 `role` 取 `'standalone'`。center 节点在 ferrovirt 重启瞬间打开页面，会进单机外壳，此时 `pickLocalHost()` 把"第一台已连接的受管主机"当本机，存储设备擦除、网卡、适配器等操作落到任意一台主机上。正常情况下也会先挂一次单机外壳并发出全部单机请求，再切到 center。 | R-O2、C-10 | `AppContext.jsx:118-127,348`；`App.jsx:102-113`；`api/hostPick.js:12-16`；`DeviceDetailView.jsx:40,75` | 触发路径已读；后果为推断 | 现行 |
| OT-C06 | A1 | xvirt-client | 新建 VM 向导没有主机选择。 `hosts` 状态拉了不用，`host` 固定取未过滤的 `hs[0]`（没走 `realHosts`）。center 里无论从哪个集群或主机节点发起，VM 都建到列表第一台，默认所属存储取全局第一个文件系统型存储，可能不在那台主机上。`Console.jsx` 的注释写的是"含主机选择"。 | §4.7、R-M6 | `NewVmWizard.jsx:103,175,187,569`；`Console.jsx:824-827` | 已读；后端是否按存储改派主机未核 | 现行 |
| OT-C07 | A1 | xvirt-client | `useTaskFollow` 的终态去重 ref 在换任务时不清零。 同一次挂载里第二个任务若以相同终态结束（比如连续两次 success），`onTerminal` 不触发。资源规划第二次"应用"后 `applying` 永不清除，按钮一直置灰，直到切走页签。这是文档规定的唯一标准写法。 | C-2、R-F3 | `hooks/useTaskFollow.js:11,19,36`；`ResourcePlanTab.jsx:109-115,210-220` | 已读 | 现行 |
| OT-C08 | A1 | xvirt-client | `waitForTask` 吞掉任务的失败原因。 失败时抛的 Error 被同一个 catch 接住，只有消息里含"任务"二字才上抛；后端的英文或其他失败原因被忽略，继续轮询到 60 秒后报"等待任务超时"。建盘超过 60 秒的正常任务也会报超时，VM 留在那里。 | R-C5、R-C3 | `NewVmWizard.jsx:27-42` | 已读 | 现行 |
| OT-C09 | A1 | xvirt-client | center 的 Petrel 性能曲线是伪随机数。 摘要页的 IOPS、吞吐、延迟迷你图和监控页的四张图（含"恢复速率"）都用 seed 生成。 | C-10 | `management/Petrel.jsx:178,334-336,714-727`；`Charts.jsx:8-36` | 已读 | 现行 |
| OT-C10 | A1 | xvirt-client | 清单接口失败被当成"空"显示。 12 路请求各自 `.catch(() => [])`，主机或 VM 列表单路失败时，资源树直接少掉全部主机或 VM，`error` 不会被置位；选中项随之回落到根节点。 | R-F5、C-10、R-C5 | `useInventory.jsx:368-390`；`Console.jsx:225` | 已读 | 现行 |
| OT-C11 | A1 | xvirt-client | center 的 `runTask` 对"多步异步"误报完成。 回调返回 undefined 就立刻标"已完成"。"删除全部快照"和"批量添加主机/加入集群"都是循环发起异步任务后不跟随，后续失败只出现在全局任务流里。另外任务超过 60 秒后本地行停在"运行中 90%"；`canceled` 不被识别，也按超时处理。 | C-2、R-C3 | `Console.jsx:272-297,415-421`，约 `:848-860` | 已读 | 现行 |
| OT-C12 | A1 | xvirt-client | VM 详情页切换路由 `:id` 时不清旧数据。 从侧栏"最近访问"由 A 跳到 B，在 B 的 GET 返回前，页面显示 A 的名称和状态，但按钮动作发给 B（含无确认的强制断电）。 | 总则 §4（UUID 定位） | `VmDetailPage.jsx:43,66-83,117-122` | 已读；窗口长度取决于请求耗时 | 现行 |
| OT-C13 | A1 | xvirt-client | Petrel 加盘/建集群的"可用磁盘"判定过宽。 无分区的整盘一律算可用，整盘作 OSD、LVM PV、fulmar 裸盘或直通盘时都会被列出来；`hostsByDc` 给每个数据中心塞的都是全部主机。 | R-O3（判定应由后端给） | `Console.jsx:343-347,363` | 判定逻辑已读；是否会真的擦盘取决于后端校验，为推断 | 现行 |
| OT-C14 | A2 | xvirt-client | 清单刷新没有序号也没有在途保护。 多个触发源并发调用 `refresh`，慢的旧响应会覆盖新的。防抖是纯尾随、没有最大等待，帧间隔持续小于 500 ms 时一直不刷新。 | C-9、R-R2 | `useInventory.jsx:365-394,402-406` | 已读；竞态后果为推断 | 现行 |
| OT-C15 | A2 | xvirt-client | 乐观帧可以覆盖终态。 `upsert` 是浅合并，HTTP 响应晚于 WebSocket 终态帧时，`pushTask({status:'queue'})` 把已成功的任务改回排队；归一化出来的 `undefined` 字段也会覆盖已有的 message 和 create_at。3 秒轮询会修正。 | C-2 | `AppContext.jsx:25-34,400-422`；`VmsPage.jsx:173-181` | 已读 | 现行 |
| OT-C16 | A2 | xvirt-client | VM 概览的截图轮询不看 VM 所在页签是否可见。 每个打开的 VM 概览每 30 秒发一次 screendump，后端要走到 QMP，属于 R-R4 的每 VM 开销。 | C-7、R-R1、R-R4 | `VMSummary.jsx:305-329` | 已读 | 现行 |
| OT-C17 | A2 | xvirt-client | 侧栏三路 60 秒轮询与页面自己的拉取重复。 其中一路每次 1 + N 个请求（每个交换机拉一次端口组），失败静默。有未结束任务时还有 3 秒一次的全量任务列表。 | C-7、R-R1 | `Sidebar.jsx:94-153`；`AppContext.jsx:208-219` | 已读 | 现行 |
| OT-C18 | A2 | xvirt-client | 下载把整个文件读进内存再拼 Blob。 从数据存储下载几 GB 的 qcow2 或 ISO 会把标签页撑爆。上传和下载都不走 `request()`。 | R-R2、C-1 | `api/vcenter.js:672-690`、`:503-546` | 已读 | 现行 |
| OT-C19 | A2 | xvirt-client | 前端调了 3 个 ferrovirt 没有的端点：`guest/storage`、`guest/ssh-key`、`guest/ssh-key/generate`。内 OS 页签的存储拓扑卡片每次必报错，SSH 密钥对话框必失败。其余约 118 个路径比对通过。 | R-L1、CLAUDE.md"只暴露后端真有的功能" | `api/vcenter.js:323,328,330`；`VMGuest.jsx:320,741,756`；ferrovirt `src/` 全文无 `ssh-key`、`guest/storage` | 已读 | 现行 |
| OT-C20 | A2 | xvirt-client | JWT 放在 `localStorage`，任何 XSS 或同源脚本都能拿走。没发现 XSS 落点：全仓无 `dangerouslySetInnerHTML` / `innerHTML` / `eval`，VM 名和 guest 信息都走 React 转义。控制台 URL 由 `ticket.host` 和端口拼出，center 下浏览器直连宿主机 IP，HTTPS 时需要每台主机的证书都被信任。 | §7 | `client.js:8-17`；`VMConsoleWindow.jsx:89-97`；`Interactions.jsx:476-489` | 已读；证书问题为推断 | 现行 |
| OT-C21 | A2 | xvirt-client | 关闭控制台按 VM 而不是按会话。 卸载时调 `DELETE /vm/{id}/console-tickets`，两个标签页或两个人看同一台 VM，一方关闭可能把另一方踢掉。 | R-O1 | `VMConsoleWindow.jsx:149`；`Interactions.jsx:519`；`api/vcenter.js:241` | 前端已读；后端是否引用计数未核 | 现行 |
| OT-C22 | A2 | xvirt-client | 死代码和设计稿残留进了生产包。 `management/mockData.js`(215)、`vm/VMConsole.jsx`(211)；`Tabs.jsx` 里的 MonitorPane/ConfigurePane/PermissionsPane 和带假曲线的旧 Summary*；`CreateWizards.jsx` 的 NewDatacenterDialog/NewClusterDialog；`vcenter.js` 的 `mgmt` 对象（后端是静态桩）；`TweaksPanel.jsx`(571，含 `deck-stage` 和 EDITMODE 标记)；`sockjs-client` 依赖和 `vite.config.js` 里为它加的 `global` 定义。VmsPage 工具栏的"快照""克隆"按钮和右键"创建快照…"没有 onClick。 | R-M6、C-10 | `VmsPage.jsx:224,282,300`；`Console.jsx:60-65`；`api/vcenter.js:638-650` | 已读（按引用 grep） | 现行 |
| OT-C23 | A2 | xvirt-client | center 的对话框先关再提交。 后端校验失败时用户输入已丢，错误只在任务面板里显示为一行失败。单机侧是在对话框内报错。 | §4.3、C-3 | 约 `Console.jsx:878-912`（如 `:894-897`、`:905-910`） | 已读 | 现行 |
| OT-C24 | A2 | xvirt-client | 护栏基本没有。 lint 跑不起来，无类型检查，无组件测试，无 CI，无错误边界。唯一的测试覆盖 `hostPick`，而 `NewVmWizard.jsx:187` 恰好没用它。VM 编辑的 diff 把"清空字段"当作无变更，不发给后端。 | C-14、R-M5 | `package.json`；`vm/diffVmConfig.js:179-183` | 已读；清空字段时界面是否提示未核 | 现行 |

### 3.2 xvirt-dcui

源码不在工作区，以下来自打包信息，大多是推断。

| 编号 | 级别 | 对象 | 发现 | 违反 | 证据 | 可信度 | 产品路径 |
|---|---|---|---|---|---|---|---|
| OT-D01 | A1 | xvirt-dcui | 它经 reqwest + rustls 调本机 ferrovirt 的 REST（`/api/sys/info` 判角色，另有网络配置、纳管解绑、告警）。怎么向 ferrovirt 鉴权、tty1 上是否要先登录才能改配置，都看不到。ferrovirt 的源码里没有任何 dcui 专用入口或本机信任逻辑，所以它要么持有凭据，要么只调免登录接口。 | — | `control.in`；`Cargo.lock`（reqwest、rustls、ratatui）；`xvirt/CLAUDE.md:10`；`grep -ri dcui ferrovirt/src` 无结果 | 推断，需读源码仓 | 现行 |
| OT-D02 | A2 | xvirt-dcui | postinst 把 `getty@tty1` 屏蔽为 `/dev/null` 并让 dcui 独占 tty1。dcui 崩溃或 ferrovirt 不可达时，tty1 上没有登录入口；是否有 `Restart=`、是否有降级到 shell 的路径在 unit 里，读不到。安装器 `lycan.service` 也占 tty1（`Conflicts=getty@tty1`）。 | — | `postinst:6-9`；`assets/lycan.service:5,16` | postinst 已读；失败行为为推断 | 现行 |
| OT-D03 | A2 | xvirt-dcui | 源码、unit、`dcui.toml` 都不在工作区，也不在总则 §8 的组件文档索引里。它跑在哪个 slice、以什么用户身份运行，都无法审。系统报告 SYS-41 和 :280 已记了 slice 名单缺它、postinst 自启两点，不重复。 | — | `build-xvirt-debs.sh:360-371` | 已读 | 现行 |

### 3.3 xvirt-tools 及其宿主端

| 编号 | 级别 | 对象 | 发现 | 违反 | 证据 | 可信度 | 产品路径 |
|---|---|---|---|---|---|---|---|
| OT-T01 | A0 | xvirt-tools | 冻结期间进程退出（崩溃、OOM、systemd 重启、自升级脚本的 `systemctl restart`），文件系统保持冻结。新进程不知道冻结状态，`fs.thaw` 空返回成功，guest 写 IO 挂死到重启。启动时也没有无条件解冻 | T-4、R-F3 | `freeze_linux.go:35-40,160-165,175-195`；`packaging/linux/install.sh:37`；`lictor/lictor/vm/snapshot.py:1441-1447` 不检查 `thawed` | 已读（挂死后果为推断） | 现行 |
| OT-T02 | A1 | lictor（xvirt-tools 宿主端） | 握手只捕获超时、ConnectionError、JSONDecodeError。guest 发来非对象 JSON、非 UTF-8 或 `capabilities` 不可迭代时，异常穿出 `connect()` 和 `attach()`，socket 不关闭。扫描循环在最外层捕获后放弃本轮，目录序排在它后面的 VM 永远接不上工具，每 5 秒重复一次。一台恶意或损坏的 guest 可使同主机其他 VM 失去静默快照、guest 信息和 guest 关机 | ARCH §1、R-F5 | `lictor/lictor/xvirt_tools_client/client.py:137-150,185-192`；`manager.py:107-113,213-223`；`lictor/lictor/operation_server.py:227-237` | 已读（fd 泄漏为推断） | 现行 |
| OT-T03 | A1 | lictor | guest 事件无限速。每个 `metrics.tick` 帧都转成一条 ZMQ PUB 事件 `vm.guest.metrics`，发布端 SNDHWM 为 1024。guest 刷帧可挤掉其他 VM 的状态事件，只能靠对账补回 | ARCH §1、R-R2 | `client.py:339-350`；`event_bridge.py:41-58`；`lictor/lictor/event_publisher.py:63` | 已读（挤占后果为推断） | 现行 |
| OT-T04 | A1 | lictor | 扫描串行。每个没装工具的 VM 要等满 10 秒握手超时（传入的 `connect_timeout=2` 只管 connect）。N 台无工具的 VM 使一轮扫描耗时 N×10 秒，新开机 VM 的工具接入、模板部署等待工具上线随之延迟 | R-R4、R-C3 | `manager.py:186-228`；`client.py:63,143-145` | 已读 | 现行 |
| OT-T05 | A1 | xvirt-tools | `os.shutdown` 和 `os.reboot` 先回 `ok:true`，再在 goroutine 里执行并丢弃错误。Windows 实现只返回"未实现"，但这两个 RPC 仍被注册并出现在能力列表里。ferrovirt 收到成功就不再走 ACPI 兜底：Windows guest 的"关闭客户机"任务成功而 VM 不关机 | R-C5、R-F5 | `handlers/sys/sys.go:86-101`；`platform/poweroff_windows.go:8-14`；`ferrovirt/src/service/write.rs:204-217` | 已读 | 现行 |
| OT-T06 | A1 | xvirt-tools | 加 SSH 公钥时以 root 身份在用户家目录里做 `MkdirAll`、`Chown`、写固定名 `authorized_keys.tmp`，都跟随符号链接。guest 内普通用户预置符号链接后，等宿主下发公钥即可让 root 覆盖任意文件并把属主改成自己，实现 guest 内提权 | T-2 的精神、最小权限 | `platform/ssh_linux.go:84-89,124-131` | 已读（利用为推断） | 现行 |
| OT-T07 | A1 | xvirt-tools | 自升级不校验介质：没有签名或哈希；Linux 接受任何已挂载的 iso9660，只要里面有 `linux/install.sh`，或任何卷标为 XVIRT-TOOLS 的设备；Windows 接受 D–Z 任意盘上的 `windows\install.ps1`，以 SYSTEM 身份带 `-ExecutionPolicy Bypass` 执行。guest 内能挂 ISO 的用户可借宿主的"升级"操作拿到 root。版本只比较不相等，允许降级 | — | `platform/toolsmedia_linux.go:19-49,54-70`；`toolsmedia_windows.go:14-34`；`handlers/tools/tools.go:36` | 已读 | 现行 |
| OT-T08 | A1 | xvirt-tools | Windows 升级没有回滚：先停任务、杀进程，再 `Copy-Item`。拷贝或注册失败时脚本抛错退出，旧进程已死，新任务没启动，工具离线到下次开机，可能还留下半个 exe。Linux 侧替换是 `cp` 加 `mv`，原子，但同样不验证新二进制能否启动，没有回滚 | R-F1、R-F4 | `packaging/windows/install.ps1:17-33`；`packaging/linux/install.sh:27-37` | 已读 | 现行 |
| OT-T09 | A2 | xvirt-tools | 定制化先破坏后重建，不回滚：先删 `/etc/machine-id` 再生成；先删全部 SSH 主机密钥再 `ssh-keygen -A`，失败时 sshd 没有密钥。各项独立，失败只进 `errors` 列表（ferrovirt 会检查）。公钥文件写入不 fsync | R-F1 | `platform/customize_linux.go:64-67,97-103`；`platform/ssh_linux.go:126-131` | 已读 | 现行 |
| OT-T10 | A2 | xvirt-tools | 空闲时不止心跳：默认每 5 秒采一次指标，对所有挂载点做 `statfs`，遇到挂死的 NFS 采集 goroutine 永久阻塞。任何一次写帧失败（包括本地的"帧太大"）都会拆掉整条会话。Windows 上指标只有 CPU 核数，却照样每 5 秒推送 | T-8、R-R1 | `cmd/xvirt-tools/main.go:32,76-81`；`platform/metrics_linux.go:138-180`；`conn.go:227-229`；`platform/metrics_windows.go:10-14` | 已读 | 现行 |
| OT-T11 | A2 | lictor | 宿主端读行上限是 asyncio 默认的 64 KiB，协议和 guest 端都是 1 MiB，代码注释自己写了"需要放宽"但没传 `limit`。超过 64 KiB 的合法应答（如大的 `storage.topology`）每次都会断开会话 | T-7 | `client.py:27,137-139,266-272` | 已读 | 现行 |
| OT-T12 | A2 | lictor | guest 上报的挂载点、文件系统类型、网卡名直接做指标标签，不限长度和个数，guest 可制造时序基数抖动。`primary_ipv4`、`tools_version`、`os_info` 不校验就入库（参数化 SQL，没有注入） | ARCH §1、R-R2 | `lictor/lictor/metrics_exporter/collectors/vm.py:144-168`；`ferrovirt/src/service/event.rs:198-227` | 已读 | 现行 |
| OT-T13 | A2 | xvirt-tools | 冻结请求在宿主端 40 秒超时后被当作失败，宿主不发解冻。guest 侧若稍后冻结成功，要等 60 秒自动解冻。Windows 上 `fs.freeze` 照样出现在能力列表里，但必然失败 | T-4 | `snapshot.py:1427-1438`；`platform/freeze_windows.go:13` | 已读 | 现行 |
| OT-T14 | A2 | xvirt-tools | Windows 以计划任务托管，不是服务：重启次数上限 999、间隔 1 分钟，没有 SCM 停止通知；`os.shutdown`、`os.reboot`、`ssh.add_authorized_key`、`storage.topology`、`fs.*`、时区设置都未实现，却照样注册并广播能力，宿主端无法凭能力列表判断可用性 | T-7 | `packaging/windows/install.ps1:25-33`；`platform/*_windows.go` | 已读 | 现行 |

没有发现问题的部分：帧编解码（超长帧结束会话，重连后不会错位）；Linux 改密走 stdin，日志不打印参数；主机名和用户名有白名单；外部命令都用参数数组。

### 3.4 cdp-agent

全部是"潜在"：ferrovirt、hyper-agent、lictor、xvirt-client 和打包脚本里都没有调用或打包它。P3 已报告的 DP-C06、C07、C08、C17 不重复。

| 编号 | 级别 | 对象 | 发现 | 违反 | 证据 | 可信度 | 产品路径 |
|---|---|---|---|---|---|---|---|
| OT-A01 | A0 | cdp-agent | agent 每次启动都删掉全部 WAL 段，注释却写"跨重启无损"；写 WAL 只调 `File::flush`（空操作），从不 fsync。agent 重启或 guest 重启后，未确认的写丢失且不留脏标记，副本与日志静默偏离 | D-R1 | `cdp-agent/agent/src/spool.rs:3-5,51-59,118` | 已读 | 潜在 |
| OT-A02 | A0 | cdp-agent | 脏位图只在内存（BTreeSet），内核的溢出区间也只在内存，agent 不处理信号。位图模式期间进程被杀或 guest 崩溃后，脏区间永久遗失，也没有"非正常关闭则全量重同步"的标记。与 DP-C02 同类，但在 guest 侧 | D-R1 | `agent/src/bitmap.rs:16-19`；`agent/src/core.rs:150-160`；`linux-km/dm-cdp.c:104-108`；`agent/src/main.rs` 无信号处理 | 已读 | 潜在 |
| OT-A03 | A0 | cdp-agent | Windows 驱动默认不采集，要等 agent 启动后发 `SET_VOLUME` 才开。每次开机到 agent 启动之间的写直通，不记缺口。Linux 侧 `dmsetup` 映射不持久，重启后若按 UUID 挂了裸盘，写完全绕过采集 | D-R1 | `windows-driver/cdpflt.c:349-352`；`agent/src/capture/relay.rs:142-163`；`linux-km/README.md:133` 只有一句"自行做 initramfs hook" | 已读（Linux 部分为推断） | 潜在 |
| OT-A04 | A0 | cdp-agent | 所有 dm-cdp target 共用一个全局环，记录里没有卷标识，构造函数不拒绝第二个 target。保护两块盘时两盘的写混成一条流，被 sink 写到同一个目标。sink 对 HELLO 里的 volume_id 和 epoch 只打日志，不校验 | D-R3 | `dm-cdp.c:90-122,386-432`；`proto/cdp_proto.h` 的 `cdp_relay_rec`；`sink/src/session.rs:119-122` | 已读 | 潜在 |
| OT-A05 | A0 | cdp-agent | WAL 追加中途失败（如 ENOSPC 只写入一部分）时返回 `SpoolFull`，但残片留在段文件里，`seg.bytes` 不更新。之后的追加接在残片后面，读端按残片长度解析，流错位，垃圾 offset 和数据被发往 sink 并写入副本。记录无校验和。`reclen<36` 时切片 `unwrap` 直接 panic | D-R2、D-R4、D-R12 | `agent/src/spool.rs:118-124,168-181` | 已读（触发链为推断） | 潜在 |
| OT-A06 | A1 | cdp-agent | 溢出或降级后没有重同步通路。agent 不能回读源盘补发内容，sink 只把区间追加到 `.dirty` 边车或位图文件，文档说"交给编排器重拉"，而编排器不存在。一旦降级，副本永不收敛 | D-R1 | `sink/src/sinks/apply.rs:125-158`；`agent/src/core.rs:268-296`；agent 全仓没有读块设备的代码 | 已读 | 潜在 |
| OT-A07 | A1 | cdp-agent | agent 用 `read_exact` 分两次读记录头和负载。在两次读之间被杀（升级、崩溃），内核环的消费位置就停在记录中间。新 agent 读到坏魔数直接退出，没有重同步扫描，也没有复位环的 ioctl。只能卸模块，也就是先卸载受保护的文件系统。期间保护静默停止 | R-F3 | `agent/src/capture/relay.rs:26-37`；`dm-cdp.c:657-702` | 已读 | 潜在 |
| OT-A08 | A1 | cdp-agent | sink 单线程串行 accept，会话没有空闲或心跳超时（读超时只用来触发 tick）。guest 崩溃留下半开连接后，sink 永远停在旧会话，重启后的 agent 连上也没人处理，要人工重启 sink | R-C3 | `sink/src/session.rs:89,127-131`；`sink/src/main.rs` 的 accept 循环（约 110-135 行） | 已读 | 潜在 |
| OT-A09 | A1 | cdp-agent | 通道是明文 TCP，走 guest 业务网，整盘写内容裸传，不符合总则 §4"guest↔host 只走 virtio-serial"。agent 侧也按对端给的长度无上限分配。无认证部分已在 DP-C17，这里补加密、通道选择和 agent 侧 | 总则 §4、R-R2 | `agent/src/transport.rs:46-56,122`；`cdp-agent/DESIGN.md` §1 | 已读 | 潜在 |
| OT-A10 | A1 | cdp-agent | 内核把多次溢出合并成单个区间 `[lo,hi)`，可以覆盖整盘。agent 按 64 KiB 逐块插入 BTreeSet，1 TiB 区间约 1600 万项，占数百 MB，并长时间占用 CPU。guest 内 OOM 杀掉 agent 后回到 OT-A02 | R-R2、D-R9 | `dm-cdp.c:160-178`；`agent/src/bitmap.rs:30-39` | 已读（内存量为推断） | 潜在 |
| OT-A11 | A1 | cdp-agent | Windows 驱动是 boot-start 的磁盘类上层过滤器，要求开启测试签名，与 Secure Boot 不兼容。卸载说明把 `pnputil /delete-driver` 排在清理 UpperFilters 之前，驱动删了而注册表还引用时，系统盘起不来 | — | `windows-driver/cdpflt.inf:53,58,69-79`；`windows-driver/README.md:82,129-134` | 已读（无法启动为推断） | 潜在 |
| OT-A12 | A2 | cdp-agent | 没有检查 spool 目录是否位于受保护卷上。默认 `/var/lib/cdp-agent/spool`，根盘被保护时，每条被采集的写产生一条 WAL 写，又被采集，自激到 spool 写满后降级 | R-R2 | `agent/src/config.rs:73`；`agent/src/core.rs:164` | 推断 | 潜在 |
| OT-A13 | A2 | cdp-agent | guest 内开销无预算：内核环 64 MiB 常驻（Windows 是非分页池）；采集队列按条数限 4096 条，每条最大 1 MiB，最坏约 4 GiB；网络队列 256 条。实时模式下每条写也先落 WAL 再读回发送，guest 写 IO 翻倍。每次写在完成路径上做最大 1 MiB 的 `kmalloc(GFP_NOWAIT)`，再在全局关中断自旋锁内 memcpy 进环。dm 已有 per-bio 数据，却又多克隆一次 bio 并多一次 kmalloc | R-R2、R-R4、R-R5 | `dm-cdp.c:76,209-281,302,476,526`；`agent/src/main.rs:52-53`；`agent/src/config.rs:74-77`；`cdpflt.inf:65` | 已读 | 潜在 |
| OT-A14 | A2 | cdp-agent | 测试：Rust 侧只有 2 个单元测试（bitmap），spool、core、transport、sink 为 0，内核模块无测试，e2e 只有 Python 脚本跑合成源。仓库最后一次提交在 2026-06-24。内核模块头注释写支持 5.15–6.8，实测内核是 7.0。README 写默认 compat，代码默认 framed | R-M5、R-M6 | `agent/src/bitmap.rs:86-105`；`cdp-agent/tools/e2e_test.py`；`dm-cdp.c:38`；`agent/src/config.rs:60` | 已读 | 潜在 |

### 3.5 kestrel

| 编号 | 级别 | 对象 | 发现 | 违反 | 证据 | 可信度 | 产品路径 |
|---|---|---|---|---|---|---|---|
| OT-S01 | A0 | kestrel | 数据目录 `/var/lib/kestrel` 在系统卷上，没有总量上限、对象数上限和剩余空间检查。设计估每对象约 2.6 MB 封顶，1 万对象约 26 GB，另加每对象 256 KiB 片段和不限大小的事件日志；写满后同卷的 MariaDB 等一起受影响 | S-7、R-R2 | `config.rs:27`；`engine.rs:954-1039`（注册无上限）；`events.rs`（只按天数清理）；`docs/kestrel-design.md:22,553` | 已读（"与 MariaDB 同卷"为推断） | 现行 |
| OT-S02 | A1 | kestrel | 磁盘满或写错误持续时内存无界增长：`flush_obj` 把行移进日志的 `wbuf` 后清空 `pending`，`write_out` 失败则 `wbuf` 保留且无上限；`pending` 的封顶因此不起作用。unit 没有 `MemoryMax`，最终在管理节点上 OOM | S-7 | `engine.rs:601-602,1262-1267`；`seg.rs:421-424,428-440`；`etc/kestreld.service` | 已读 | 现行 |
| OT-S03 | A1 | kestrel | 未认证即可耗尽内存和连接：HELLO 之前每条连接可攒到约 1 MiB 的半帧，接入与查询共用 8192 个槽位，接入连接 300 秒才回收。7410 监听所有网卡并被防火墙放行；槽位占满后 ferrovirt 的查询连接被直接丢弃 | S-7 | `server.rs:387-391,498,553`；`config.rs:32-33`；`crates/kestrel-proto/src/lib.rs`（`split_frame`）；`xvirt-init:400` | 已读 | 现行 |
| OT-S04 | A1 | kestrel | 服务端时钟前跳会不可逆地删历史：`tick` 用墙钟做 `seg.expire`、事件清理和退役对象清除，没有合理性检查；unit 只等 `network-online`，不等时间同步。RTC 偏未来开机一次即可清掉各层 | — | `engine.rs:1416-1475`；`seg.rs:783-806`；`events.rs`（`gc`）；`etc/kestreld.service` | 已读 | 现行 |
| OT-S05 | A1 | kestrel | 时钟回拨或偏差导致静默丢数：`ts <= last_ts` 记为重复，不回错误；服务端时钟曾偏未来时，`last_ts` 留在未来，回正后该对象所有行都被丢。生产方时钟超前 120 秒以上整行拒收，SDK 只累加 `server_errors`，没人读；WELCOME 里的服务端时间 Python SDK 直接丢弃 | — | `engine.rs:1138-1143`；`ingest.rs:140,149-154`；`sdk/python/kestrel.py:408,485-490` | 已读 | 现行 |
| OT-S06 | A1 | kestrel | 注册表每次启动都截断重写且不落盘：读到第一条坏记录就停，随后用"写临时文件再改名"覆盖，后面的对象永久丢失；`next_id` 只按读到的算，新对象会复用旧 id，查询读到旧对象的数据。重写后没有 `fsync`，启动后掉电可能得到空注册表 | S-4、S-5 | `crates/kestrel-store/src/registry.rs`（`Registry::open` 的读循环与 `fs::write`+`rename`） | 已读（掉电后果为推断） | 现行 |
| OT-S07 | A1 | kestrel | 数据存储键不含主机：`ds/<挂载路径最后一段>`。多主机同名本地存储或共享存储被合成一个对象：同一时刻只收先到的一行，累计量在两台主机的计数之间来回切换，被当成"回绕"算出巨大假速率；容量告警和曲线取决于谁先到 | — | `hyper-agent/.../kestrel_sink.py`（`_datastores`）；`ferrovirt/src/service/alert_rule.rs`（`load_ctx` 同样规则）；`engine.rs:1138,1165` | 已读 | 现行 |
| OT-S08 | A1 | kestrel | 对象退役后同一连接上永不恢复：服务端失联 24 小时即退役，之后的行回 `UNKNOWN_OBJECT`；SDK 只计数，`Pusher` 仍认为已注册。hyper-agent 的 `guest`、`guestfs`、`vmtier`、`hostfs`、`hostnic` 不调 `forget`，VM 关机超过一天再开机后这些指标一直丢，直到 agent 重启或断线重连（lictor 侧有 `forget`，不受影响） | — | `ingest.rs:141-147`；`engine.rs:1428-1431`；`kestrel.py:485-490`；`hyper-agent/.../kestrel_push.py`（`push`）；`kestrel_sink.py`（只对 OSD 调 `gone`） | 已读 | 现行 |
| OT-S09 | A1 | kestrel | Petrel mon 挂掉时不告警：mon 进程不在时 `_petrel` 直接返回，什么都不推，`mon_up` 实际不会是 0；规则引擎对失联对象"保持原状"，只有 `host/` 类有数据中断告警。OSD 离线、池满、集群错误几条预置规则在 mon 所在主机或其 agent 故障时全部失明 | — | `kestrel_sink.py`（`_petrel` 开头）；`alert_rule.rs`（`tick` 末尾注释、`monitor_stale` 只查 `class=host`） | 已读 | 现行 |
| OT-S10 | A1 | kestrel | 采集线程串行且带阻塞调用，造成整机断点：lictor 每 10 秒对每台 VM 发 3 至 5 条 QMP（经主循环，单条超时 5+5 秒），一台 QEMU 的 monitor 卡住，本机其他 VM 这一拍及后续拍都被跳过。hyper-agent 的 Petrel `status()` 与主机指标在同一线程。监控轮询还占用控制链路共用的 QMP 通道 | R-R4 | `lictor/lictor/monitor/vm_metrics.py`（`_run`、`_qmp`、`_one`）；`lictor/lictor/monitor/manager.py:272-285`；`kestrel_sink.py`（`_run`） | 已读（对控制命令的实际影响为推断） | 现行 |
| OT-S11 | A1 | kestrel | 封存重写已有段时可能丢旧段：新段 `rename` 覆盖旧段，不 `fsync`，同步在最多 120 秒之后；其间掉电，旧段内容已不可达（日志还在，旧段里的没有）。读到校验失败的对象数据时返回 `None`，合并时该对象在这个窗口的历史被悄悄丢弃 | S-5 | `seg.rs:203-276`（尤其 `:235,273`）、`:549-556` | 已读（掉电后果为推断） | 现行 |
| OT-S12 | A2 | kestrel | 日志中间一处坏块会截掉其后全部内容：加载时遇到第一个校验失败的块就 `set_len` 截断。日层窗口 32 天不封存，损失可达一个月的日聚合 | — | `seg.rs:372-405`；`engine.rs:138`（窗口 = 步长 × 32） | 已读 | 现行 |
| OT-S13 | A2 | kestrel | 事件日志无大小上限、无尾部修复：状态字段每次变化写一条事件，抖动的状态字段或生产方刷事件可写满磁盘；崩溃留下的残缺记录不截断，之后当天追加的事件查询时都读不到；查询把整天文件读进内存，筛完才截 `limit` | S-7 | `engine.rs:1280-1298`；`events.rs`（`append`、`EventQuery::run`） | 已读 | 现行 |
| OT-S14 | A2 | kestrel | 主线程有多处会等磁盘的操作：`flush_all` 写全部日志、注册表追加、事件写、新建日志文件、突发片段的读原始层和压实、对象加载时的 `recover` 读盘（重启后上万对象重新注册时逐个读）。慢盘时接入和查询一起停 | S-3 | `engine.rs:1080,1317-1337,1480-1518`；`server.rs:776-779`；`seg.rs:682` | 已读 | 现行 |
| OT-S15 | A2 | kestrel | 每 120 秒对系统卷整体 `syncfs`，把其他服务的脏数据一起刷下去；耗时也取决于别人的写入量。上一轮没完成时本轮落盘被跳过 | R-R6 | `server.rs:199,281,769` | 已读（影响为推断） | 现行 |
| OT-S16 | A2 | kestrel | 某个窗口封存持续失败时队头阻塞：`next_seal` 每次取各层第一个到期窗口，失败后解冻，5 秒后再取同一个，其后的窗口和其他层都轮不到；只累加 `io_errors`，没有告警 | — | `seg.rs:810-836,878-885`；`server.rs:707-714` | 已读 | 现行 |
| OT-S17 | A2 | kestrel | 行被拒也推进序号并被 ACK：对象加载 IO 失败、时间越界的行仍然 `recv_seq = seq`，落盘后确认，客户端随即丢弃 | S-4 | `ingest.rs:138-163` | 已读 | 现行 |
| OT-S18 | A2 | kestrel | 规则引擎一拍内任一次 kestrel 调用失败就整拍跳过，只打 debug 日志；kestreld 不可用期间所有指标告警停摆且界面无提示（"监控自身无告警"已在系统报告，这里补充评估器的行为） | R-F5 | `alert_rule.rs`（`evaluator_loop`、`tick` 里的 `?`） | 已读 | 现行 |
| OT-S19 | A2 | kestrel | 僵尸告警与抖动：对象被注销或退役后其活动告警永不 resolve；没有回差，值回到阈值内一个采样就 resolve，再超阈又等一个持续期；持续时间只记在内存里，ferrovirt 重启后重新计时 | — | `alert_rule.rs`（`EvalState`、`tick`） | 已读 | 现行 |
| OT-S20 | A2 | kestrel | `objects` 接口默认最多返回 1 万条，ferrovirt 不传 `limit` 也不看 `total`；某类对象超过后属性取不到，按主机或集群限定范围的规则对这些对象静默不生效 | — | `http.rs`（`objects`）；`ferrovirt/src/service/kestrel_client.rs`（`objects`）；`alert_rule.rs`（`in_scope`） | 已读 | 现行 |
| OT-S21 | A2 | kestrel | 界面把缺数画成 0：后端空值写 `null`，前端 `Number(v) | — | 0`；失联、累计量首点、无数据区间都显示为 0。多组曲线按数组下标对齐并取第一组的时间轴，后加的网卡或文件系统会错位相加 | — | 现行 |
| OT-S22 | A2 | kestrel | 返回的 `range.step` 是请求值，不是 kestrel 实际选的层步长；长范围只取平均，`min`/`max` 被丢弃，峰值被抹平 | — | `resource_metrics.rs`（`Out::finish`）；`kestrel_client.rs`（`series` 只取 `v`/`avg`/`last`） | 已读 | 现行 |
| OT-S23 | A2 | kestrel | 迁移期间两台主机的 lictor 同时推 `vm/<uuid>`（键不含主机），累计量在源端大值与目的端小值之间交替，产生假尖峰，可能触发规则和突发检测 | — | `vm_metrics.py`（`_run` 对所有已 attach 的 VM 推）；`engine.rs:1165` | 推断 | 现行 |
| OT-S24 | A2 | kestrel | 累计量只接受整数：Python SDK 对累计量做 `int(v)`，`plan.v1` 的 `slice_cpu_seconds_*` 以秒为单位，被截成整秒，30 秒间隔下速率分辨率约 0.033 核，小 slice 呈阶梯或为 0 | — | `kestrel.py:117`；`kestrel_sink.py`（`PLAN`） | 已读 | 现行 |
| OT-S25 | A2 | kestrel | 产了没人用：`host.psi_*`、`plan/*`、`plannode`、`vmtier/*`、`guest.cpu_usage`、`vm.power` 在 ferrovirt 里没有查询；`plan`、`plannode`、`vmtier` 也不在规则可选字段里。每台 VM 白占一个 13 字段的对象 | R-R4 | `ferrovirt/src` 内检索无 `vmtier`、`plannode`、`psi_`；`alert_rule.rs`（`FIELDS`） | 已读 | 现行 |
| OT-S26 | A2 | kestrel | 口令全集群共用一个，随 HELLO 明文传输，比较非恒定时间；任一 compute 拿到口令即可注册任意键、用不同指标集顶掉别人的对象（旧对象被退役）或发 GONE | — | `ingest.rs:69`；`engine.rs:1017`；`kestrel_conf.rs`（`center_push_target`） | 已读 | 现行 |
| OT-S27 | A2 | kestrel | 三种 SDK 行为不一致：C 的 `put_str` 按字节截到 65535，可能切在字符中间，服务端判非法帧断开，重连后重发同一帧（推断：死循环）；C 一行一帧、失联时限固定为 0。Python 的 `_objects` 只增不减。除此之外 Python 与 Rust 的帧头、HELLO、SCHEMA、OBJECT、DATA、EVENT 字段顺序和宽度逐项比对一致 | S-6 | `sdk/c/kestrel.c:151-161,229,689-690`；`kestrel.py:74-78,196-203,250-267,284,308,394-395`；`crates/kestrel-proto/src/lib.rs`（`encode`） | 已读 | 现行 |
| OT-S28 | A2 | kestrel | 测试没有失败路径：约 56 个单测加若干 shell 脚本，覆盖正常读写、`kill -9` 恢复、封存；没有磁盘满、写错误、`syncfs` 失败、中间坏块、时钟跳变、畸形帧模糊、SDK 一致性向量。接入代码 K0–K4 没有任何自动化测试记录 | S-11、R-M5 | 各文件 `#[test]` 计数；`tests/*.sh`；`README.md:17` | 已读 | 现行 |
| OT-S29 | A2 | kestrel | 资源预算没有实测也没有硬限制：每对象内存没有数字，空闲 CPU 和 RSS 架构文档自己写"未测"；设计稿实测 1 万对象时设备写入约 0.4 MB/s，约每天 35 GB，落在系统盘上 | R-R4 | `docs/ARCHITECTURE.md` §6；`docs/kestrel-design.md:553` | 已读 | 现行 |

没有发现问题的部分：解帧全程有边界检查，没有找到畸形帧能让服务端 panic 的路径；生产方的 `push` 只进内存，kestreld 不可达时缓冲 16 MiB 后丢最旧的帧，VM 控制链路不依赖监控可用。

### 3.6 打包与 `xvirtctl`

| 编号 | 级别 | 对象 | 发现 | 违反 | 证据 | 可信度 | 产品路径 |
|---|---|---|---|---|---|---|---|
| OT-K01 | A0 | xvirt 打包 | 主机关机或重启等于给所有 VM 断电。没有任何单元在关机时对 guest 做 ACPI 关机或迁移；lictor 收到 SIGTERM 只停事件循环。VM scope 建立时没有相对 fulmard@、数据存储挂载、hyper-agent（内含 petrel osd）的排序属性，关机时与 `fulmard@` 并行停止。fulmar 上的 VM 会先失去后端再被 SIGKILL（叠加 DP-U01，每台拖 90s）；guest 页缓存丢失，petrel-vhost 回写缓存（SYS-64）是否落盘无保证。内核升级后重启走的就是这条路 | 目标 1、R-F3 | `lictor/lictor/support/placement.py:167`；`lictor/lictor/shell.py:49-51`；`fulmar/packaging/systemd/fulmard@.service:14,28`；`xvirt/build-deb-xvirt/assets/xvirt-lictor.service:1-21` | 单元和 scope 属性已读；"无其它组件兜底"和数据丢失后果为推断 | 现行 |
| OT-K02 | A1 | xvirt 打包 | 升级 xvirt-init 包会重新武装首启脚本：postinst 在每次 configure 时无条件重建 enable 软链。下次重启全部阶段重跑：屏蔽 NetworkManager、`ufw --force enable` 并重加规则、按 role.conf 覆写 `.env` 的 DATABASE_URL 和 LOCAL_HOST、重新 enable 管理员停用的服务、改写并重启 kestreld；br-ex 不在时执行 `netplan apply`，`storage-pool.conf` 不在时会再次给系统盘分区 | R-F2、R-O2 | `packages/xvirt-init/postinst:7-9`；`assets/xvirt-init:121-124,130,139,238,305-318,349-365,385` | 已读 | 现行 |
| OT-K03 | A1 | xvirt 打包 | ferrovirt 的 `.env` 以 0644 安装，首启后里面是 JWT 密钥和数据库口令，本机任何用户可读。它又是 conffile，出厂值是固定占位串：升级时选"用包内版本"，或首启该阶段被跳过，ferrovirt 就以公开的固定密钥签发令牌。`ferrovirt/src` 里搜不到对占位串的拒绝 | 总则 §4（认证） | `build-xvirt-debs.sh:254`；`packages/xvirt-ferrovirt/conffiles:1`；`assets/ferrovirt.env:8`；`assets/xvirt-init:230-236` | 已读；"可伪造令牌"为推断 | 现行 |
| OT-K04 | A1 | xvirt 打包 | 出厂静态凭据：`role.conf` 和 xvirt-init 的数据库口令默认值是固定弱口令；xvirt-lycan 把三份带 root 口令和库口令的应答文件原样打进包。lycan 写的 `role.conf` 含库口令，没有显式收紧权限 | 总则 §4 | `assets/role.conf:9`；`assets/xvirt-init:30`；`build-xvirt-debs.sh:493-495`；`lycan/answers/standalone.yaml:16,25`、`management.yaml:19,28`、`compute.yaml:17,26`；`lycan/lycan/steps/install.py:1269-1278` | 已读 | 现行 |
| OT-K05 | A1 | xvirt 打包 | 包之间没有版本约束：xvirt-meta 只要求 `>= 1.0.0~`，各组件互不声明 Depends 或 Breaks。dpkg 允许任意新旧组合，例如新 ferrovirt 配旧 hyper-agent / lictor。lictor 运行时 import `hyper_agent`（SYS-36），却不依赖 xvirt-hyper-agent。发布时同名旧包被删，仓里只留最新一版，没有可回退的来源；也没有 preinst 做版本或状态检查 | R-C4、R-F1 | `packages/xvirt-meta/control.in:7-16`；`packages/xvirt-lictor/control.in:7-8`；`build-deb/ci/lib-deb.sh:84` | 已读 | 现行 |
| OT-K06 | A1 | xvirt 打包 | 跑过 `xvirtctl install-units` 或 `deploy` 的主机上，deb 升级对 lictor / hyper-agent / ferrovirt 不生效。xvirtctl 把单元写到 `/etc/systemd/system`，盖住包里的 `/lib` 单元，并把 WorkingDirectory 指向源码树，`python3 -m lictor.shell` 优先加载源码树。包里以后对单元的修正（如 KillMode）也进不来 | R-M1 | `xvirt/xvirtctl:103-106,111-126,141,177-193` | 单元内容已读；加载优先级为推断 | 现行 |
| OT-K07 | A1 | xvirt 打包 | 首启失败是静默的：xvirt-init 只开 `set -u`，每个阶段失败只打一行 FAIL 然后继续，单元永远以 0 退出。是否自禁用只看三个登记阶段；建库、JWT、证书、防火墙失败后不会重试，节点处于半初始化状态而 systemd 显示成功 | R-F5 | `assets/xvirt-init:15,53-58,202,312-318,539-551`；`assets/xvirt-init.service:12-14` | 已读 | 现行 |
| OT-K08 | A1 | xvirt 打包 | 包里写的 `X-Git-SHA` 不等于包的内容：只记 `rev-parse HEAD`，实际打的是工作树（`cp -a`、就地 `cargo build` / `make`），不检查是否有未提交改动。`SKIP_RUST` / `SKIP_C` / `SKIP_NODE` / `SKIP_GO` 复用来历不明的旧产物，却盖上当前 HEAD | R-M6、可追溯性 | `build-xvirt-debs.sh:109-114,123-126,197,222,242,251,267,401,429` | 已读 | 现行 |
| OT-K09 | A1 | xvirt 打包 | 明文入口：nginx 的 80 端口不跳转，直接提供完整的 `/api`（PAM 登录的 root 口令）、`/websocket`、`/vnc`；ufw 对管理角色放行 80。443 也没有安全响应头 | 总则 §4 | `assets/xvirt-nginx.conf:12-30,42-50,57-67`；`assets/xvirt-init:388` | 已读 | 现行 |
| OT-K10 | A1 | xvirt 打包 | petrel 升级只换磁盘上的二进制，运行中的 mon / osd / vhost 不动，hyper-agent 重启也只是重新接管。结果是旧 mon/osd 长期运行，新开机的 VM 用新 petrel-vhost 连旧集群；没有滚动重启 OSD 的手段，只能杀进程或重启主机（走 OT-K01）。这是 SYS-42 的具体化 | R-C4 | `packages/xvirt-petrel/postinst:1-3`；`build-xvirt-debs.sh:272-276`；`assets/xvirt-hyper-agent.service:11-15` | 已读；协议不兼容的后果为推断 | 现行 |
| OT-K11 | A2 | xvirt 打包 | QEMU 以 `--enable-modules` 构建，没开 module-upgrades，包也没有维护脚本保留旧模块。升级后，运行中的旧 QEMU 再按需加载模块（USB 直通、块驱动、显示）时，磁盘上已是新构建，预计加载失败，要重启 VM 才恢复 | R-F3 | `build-deb/debian/rules:51,18-80`；`build-deb/debian/` 无 postinst/prerm；`qemu/util/module.c:25,205` | 配置已读；加载失败为推断 | 现行 |
| OT-K12 | A2 | xvirt 打包 | 没有任何单元设置 OOMScoreAdjust 或内存上限；VM scope 只有 `ManagedOOMPreference=none`。主机内存吃紧时，内核可能先杀 fulmard（之后所有 VM 挂起，DP-U01）或 petrel-osd，而不是管理面进程 | R-R6、目标 1 | 第 1 节全部单元；`lictor/lictor/support/placement.py:137-141` | 已读；被杀顺序为推断 | 现行 |
| OT-K13 | A2 | xvirt 打包 | `xvirtctl` 的破坏性子命令没有确认，也不检查后果：`stop all`、`restart all`、`deploy all` 依次停 nginx、conciliumd、ferrovirt、hyper-agent、lictor；`deploy petrel` 会重启 hyper-agent。脚本没开 `set -e`，安装步骤失败后照样重启 | R-F1 | `xvirt/xvirtctl:27,314-318,326-339` | 已读 | 现行 |
| OT-K14 | A2 | xvirt 打包 | 在 deb 装的主机上执行 `xvirtctl deploy xvirt-client` 会弄坏 nginx，并可能换掉管理员证书。它把站点配置写到 `conf.d`，与包里的 `sites-enabled` 形成两个 `default_server`；用 `rm -rf` 加 `cp` 覆盖 dpkg 管的 dist；调用旧的 RHEL 版证书脚本（默认覆盖），再把 `/etc/ssl/certs/xvirt.crt` 用 `ln -sf` 换成指向它的软链，CA 签发的证书也不例外 | R-O3、R-M1 | `xvirt/xvirtctl:214,221,225-230`；`xvirt/nginx/setup-https.sh:11-14` | 已读；nginx 报重复 default_server 为推断 | 现行 |
| OT-K15 | A2 | xvirt 打包 | `xvirtctl role` 只改 `role.conf` 的 ROLE 一行，不调整 `.env` 的 LOCAL_HOST，不启停角色对应的服务，不改防火墙；xvirt-init 此时已自禁用。结果是半切换的角色 | R-F1 | `xvirt/xvirtctl:272-292` | 已读 | 现行 |
| OT-K16 | A2 | xvirt 打包 | 崩溃循环没有上限：各单元 `Restart=on-failure`、RestartSec 3–5s，按 systemd 默认的 10 秒 5 次永远达不到启动限制，会一直每 3 秒重启；每次 lictor / hyper-agent 重启都触发全量对账。kestreld 的 2s 间隔正好在限制边缘，可能进入永久失败且无告警 | R-R2 | `assets/xvirt-lictor.service:9-10`；`assets/xvirt-hyper-agent.service:9-10`；`assets/xvirt-ferrovirt.service:10-11`；`kestrel/etc/kestreld.service:8-9` | 单元已读；限流行为按 systemd 默认值推断 | 现行 |
| OT-K17 | A2 | xvirt 打包 | 没有任何 postrm，卸载留下残局：xvirt-dcui 把 getty@tty1 屏蔽成指向 `/dev/null` 的软链，卸载后不恢复，tty1 没有登录口；xvirt-init 手建的 enable 软链变成悬空；hyper-agent 的 prerm 停错单元（已知），服务继续跑。数据不会被误删 | R-F4 | `packages/xvirt-dcui/postinst:6-10`；`packages/xvirt-init/postinst:7-9`；`packages/` 下无 postrm | 已读 | 现行 |
| OT-K18 | A2 | xvirt 打包 | 仓内 Jenkinsfile 与构建脚本脱节：`Jenkinsfile.deb-xvirt` 不检出 aegis-tools、aegis-sdk、fulmar、xvirt-dcui、xvirt-tools、lycan，默认全量构建会在 aegis-tools 处报错退出。所有仓取 `main` 分支头；仓内没有任何地方设置 `XVIRT_GPG_FPR`，签名指纹没钉 | R-M6 | `build-deb/ci/Jenkinsfile.deb-xvirt:20-28`；`build-xvirt-debs.sh:71,175-176`；`build-deb/ci/lib-deb.sh:29` | 已读；Cairn 侧未核 | 现行 |
| OT-K19 | A2 | xvirt 打包 | `build-offline-bundle.sh` 已经不可用，且与 `ci/make-bundle.sh` 功能重复。QEMU 包目录默认指向 `xvirt/build-deb/out`（实际在上一级），找不到只打一行 WARN，产出不含 QEMU 的 bundle；只拷 `xvirt-*.deb`，漏掉 aegis-tools；默认源是公网镜像 | R-M4 | `build-offline-bundle.sh:32-33,45,142-147` | 已读 | 现行 |
| OT-K20 | A2 | xvirt 打包 | 版本号规则有两处问题。release 模式下重打包版本号不变（`X.Y.Z-rev`），同一版本可以对应不同内容。dev 模式时间戳在前，每次构建所有包都换版本，与脚本注释"未改动的组件不产生版本偏移"相反 | 可追溯性 | `build-xvirt-debs.sh:44-58` | 已读 | 现行 |
| OT-K21 | A2 | xvirt 打包 | 首次建库用的 `ferrovirt-schema.sql`（1448 行）是放在 xvirt 仓的静态副本，与 ferrovirt 仓没有任何一致性校验；只在库里少于 5 张表时灌入，升级从不使用。结构演进全靠 ferrovirt 启动时的 `ADD COLUMN IF NOT EXISTS`（SYS-42 的打包侧原因） | R-M4、R-O1 | `build-xvirt-debs.sh:256`；`assets/xvirt-init:213-223` | 已读 | 现行 |
| OT-K22 | A2 | xvirt 打包 | xvirt-client 的 postinst 每次升级都跑证书脚本，并用 ` | — | true` 吞掉失败。只要主机的全局 IPv4 集合变了（含后加的网桥地址），自签证书就被重签，浏览器信任随之失效。它每次删 `sites-enabled/default`，却不为新的站点配置 reload nginx | R-F5 | 现行 |
| OT-K23 | A2 | xvirt 打包 | `phase_storage_pool` 定位新分区的方式脆弱：按名字取"最后一个叫 xvirt-ds 的分区"再 `mkfs.xfs -f`。如果已有同名分区但文件系统标签不同，且 `storage-pool.conf` 丢失，格式化的可能是旧分区；取不到分区号时目标会退化成整盘路径 | R-F2、R-F4 | `assets/xvirt-init:139-157,178-185` | 逻辑已读；触发条件为推断 | 现行 |
| OT-K24 | A2 | xvirt 打包 | 打包的 `fledge.service` 把实验室网关地址写死在 `FLEDGE_SELF_HOST` 里，装到别的网络就指错 | — | `fledge/fledge.service:10-12`；`build-xvirt-debs.sh:464` | 已读 | 现行 |
| OT-K25 | A2 | xvirt 打包 | 同一份东西有多个来源：三个核心单元各有两到三份（`assets/*.service`、xvirtctl 内联、组件仓），内容已经不同（TimeoutStartSec 180 对 120，lictor 的资源限制行）；`setup-https.sh` 两份，路径和覆盖语义相反；`sign-apt-repo.sh` 两份靠注释约定"字节一致"（当前 diff 一致） | R-M4 | `xvirt/xvirtctl:111-193`；`assets/xvirt-ferrovirt.service:12`；`xvirt/nginx/setup-https.sh`；`build-deb/ci/sign-apt-repo.sh:17` | 已读 | 现行 |
| OT-K26 | A2 | xvirt 打包 | 死文件和已不存在的组件：`xvirt.sh`、`xvirt-ferrovirt.sh`（pidfile 模式，前者仍启动 Java virt-control）、`rocky-local.repo`、`setup-vswitch0.sh`、`nginx/xvirt.conf`（转 Vite）、`scripts/bootstrap-checkout.sh`（克隆 build-rpm、ocfs2、krait、virt-control）、`cicd/`、`LIBVIRT_DESTROY_ANALYSIS.md`。运行时路径仍用 libvirt 的名字，如 `/var/lib/libvirt/qemu`、`/run/libvirt/qemu` | R-M1 | `xvirt/xvirt.sh:2,20`；`xvirt/scripts/bootstrap-checkout.sh:9,23-29`；`lictor/lictor/support/qemu_command.py:84-87` | 已读 | 现行 |
| OT-K27 | A2 | xvirt 打包 | 文档与脚本矛盾（已知的 README / PACKAGING 仍是 RPM 口径之外）：`xvirt/CLAUDE.md` 说打包脚本"仍打 Java virt-control"，脚本里早已没有；`build-deb-xvirt/README.md` 仍列 `xvirt-virt-control` 和 `SKIP_JAVA`，称全部是 arch all；xvirt-init 的包描述说屏蔽 NM 的节点"依赖 network-manager"并提"virt-control JWT"；qemu 的包描述写 10.0.7，changelog 是 11.1.1 | R-M6 | `xvirt/CLAUDE.md:108`；`build-deb-xvirt/README.md:17,22,28`；`packages/xvirt-init/control.in:7,12`；`build-deb/debian/control:67` | 已读 | 现行 |

### 3.7 安装链

| 编号 | 级别 | 对象 | 发现 | 违反 | 证据 | 可信度 | 产品路径 |
|---|---|---|---|---|---|---|---|
| OT-I01 | A0 | lycan | 无人值守的 `disk.target: auto` 取“非安装介质、非可移动、标签不含 petrel/osd、非旋转、容量最大”的第一块盘，即最大的 SSD/NVMe。不看盘上是否已有文件系统、LVM/RAID、`xvirt-ds` 数据存储或旧系统，也不排除 FC/iSCSI 盘，且自动模式无确认。重装一台“小系统盘 + 大数据 NVMe”的主机会擦数据盘。 | R-F4、R-O1 | `hwprobe.py:461,673,718-738`；`autoinstall.py:382-386`；`__main__.py:175` | 已读 | 现行 |
| OT-I02 | A0 | lycan | petrel 保护只靠分区标签里含 `petrel`/`osd`。petrel 数据盘是整盘裸 superblock、无分区无标签（依据 `xvirt/CLAUDE.md`），识别不到。`safe_pool` 为空时回退到全部盘；`match` 路径不看 petrel 标记，多盘命中时直接取第一块。 | R-F4 | `hwprobe.py:397,677-695,718` | 判定逻辑已读；petrel 盘布局为推断 | 现行 |
| OT-I03 | A0 | fledge + lycan | 未知主机策略设为 `auto` 时没有一次性锁：未登记 MAC 不落任何记录，回调不带令牌被 403。lycan 在 UEFI 下又把 PXE 固定为第一启动项，于是主机每次重启都被重装并擦盘。 | R-F2、R-F3 | `fledge.py:539-556,972`；`install.py:975-1044` | 已读 | 现行 |
| OT-I04 | A0 | fledge | 防重装状态只存在 `profiles.json` / `retired-macs.json`，读取失败或文件丢失时返回空集合（失效即放行）。锁只按 PXE 网卡 MAC 识别，换网卡或从另一口启动即成“未知主机”。`oneshot` 是客户端可写字段，一次“编辑”带 `oneshot:false` 就永久解除锁，与 README“编辑不触发重装”不符。lycan 侧没有任何“盘上已有本平台安装”的二次确认。策略为 `menu` 时默认 10 秒进本地盘，是安全的。 | R-O2、R-F3 | `fledge.py:124-132,152-154,525-560,922` | 已读 | 现行 |
| OT-I05 | A0 | lycan + 介质 | 每张 v2 ISO 都带三个“Autoinstall”菜单项，应答内置 `target: auto` 和固定 root 口令；`--default-role` 设为非 interactive 时 5 秒后无确认擦盘。旧版 management ISO 默认项就是无人值守，超时 3 秒。带该介质误启动一台在用主机即被重装。 | R-F4 | `xvirt-distro/iso/build-iso.sh:493-527`；`lycan/scripts/build-iso.sh:417-421`；`lycan/answers/*.yaml:13-17` | 已读 | 现行 |
| OT-I06 | A0 | lycan + fledge | 安装环境全程屏蔽 `dm_multipath`，SAN LUN 以多个 `sdX` 出现并可被 `auto` 选中；擦其中一条路径等于擦掉其他主机正在用的共享 LUN。擦盘前还会全局执行 `vgchange -an`、`mdadm --stop --scan`、`dmsetup remove_all`，不校验归属。 | R-O3、R-F4 | `fledge.py:51,278`；`build-iso.sh:501`；`install.py:457-469` | 屏蔽与擦盘已读；选中 LUN 的后果为推断 | 现行 |
| OT-I07 | A1 | lycan | `wipe_extra_disks` 对任意存在的路径直接擦，不过滤安装介质、petrel 或只读盘。显式 `/dev/sdX` 原样返回，不做任何检查，而内核盘符在重启间不稳定。 | R-F4 | `install.py:400-403`；`hwprobe.py:706-707` | 已读 | 现行 |
| OT-I08 | A1 | lycan | `auto` 布局把本地数据存储放在系统盘剩余空间，重装时 `sgdisk -Z` 整盘清掉，本机 VM 盘全丢。交互界面只对 petrel/LVM 标黄，不识别 `xvirt-ds`，没有“保留数据存储重装”的模式。 | R-F4 | `config.py:353-359`；`install.py:420`；`interactive.py:834,958` | 已读（interactive 仅 grep） | 现行 |
| OT-I09 | A1 | lycan + fledge | 装好后主机每次启动都先走 PXE。fledge HTTP 不通而 dnsmasq 在时，iPXE 落到 `shell` 而不是本地盘，主机重启后起不来，生产主机的启动依赖装机服务在线。 | R-L2 | `install-gateway.sh:108`；`fledge.py:466`；`install.py:1035-1044` | 脚本已读；停在 shell 为推断 | 现行 |
| OT-I10 | A1 | fledge / lycan / xvirt-init | 默认凭据写死在代码里：fledge 默认 root 口令及缺省回退、ISO 内置应答的明文 root 口令、数据库口令默认值。root SSH 和口令登录默认都开，强口令校验默认关。 | 安全基线 | `fledge.py:187,660,684,697`；`config.py:414-416,455`；`xvirt-init:30` | 已读 | 现行 |
| OT-I11 | A1 | fledge / lycan | 凭据泄露面：`/ipxe?mac=` 无鉴权，会把武装令牌连同应答 URL 返回，同网段知道 MAC 即可取到含明文 root 口令的应答；全程 HTTP。应答文件落盘未设权限。`role.conf`（含数据库口令）写入后没有 chmod，为默认权限。 | 安全基线 | `fledge.py:86,568-571,706-707,875`；`install.py:1269-1278` | 已读 | 现行 |
| OT-I12 | A1 | lycan | 时间同步配置落空：lycan 写的是 `timesyncd.conf.d` 并尝试启用 systemd-timesyncd，但平台装的是 chrony；找不到 unit 时静默返回，应答里的 NTP 服务器不会生效。离线环境下集群时间不同步。 | R-F5、R-M1 | `install.py:771-776,1349-1362`；`xvirt-meta/control.in:19`；`seeds/base.txt`（chrony） | 不一致已读；后果为推断 | 现行 |
| OT-I13 | A1 | lycan | 回退路径会“静默装不全”或装入未验证的包：找不到 v2 仓库就退到 casper 解包，再退到 rsync live 根；找不到 bundle 只打 WARNING 仍报安装成功（没有平台）；bundle 未签名时用 `trusted=yes`；显式仓库没有 keyring 时从同一 HTTP 源下载 keyring 再用它验签。 | R-F5、供应链 | `install.py:319-324,546-552,693,1183-1185,1205` | 已读 | 现行 |
| OT-I14 | A1 | xvirt-init | 首启各阶段失败只打日志并继续，脚本恒返回 0。只看三个登记项或满 8 次就自禁用，数据库、网桥、TLS、服务启用失败不会留下任何失败标记，装了一半的主机只能翻 `/var/log/xvirt/init.log` 才知道。 | R-F3、R-F5 | `xvirt-init:15,53-58,305,539-551` | 已读 | 现行 |
| OT-I15 | A1 | xvirt-distro | 签名链有断点：Ubuntu 快照以不签名方式发布，文档建议经 HTTP 用 `trusted=yes` 消费；compose-repo 以 `trusted=yes` 读取 Ubuntu 快照和本地 xvirt deb 后用 xvirt 密钥重签，等于为未验证的输入背书。signer 只校验 Origin/Suite，不看内容。上游同步本身是验签的，`current` 用 `mv -T` 原子切换，这两点没问题。 | 供应链 | `mirror-sync.sh:197-199,222`；`README.md:92-94`；`compose-repo.sh:173-174`；`xvirt_signer.py:349-372` | 已读 | 现行 |
| OT-I16 | A1 | lycan | 安装后的系统把 multipath 全部拉黑并 mask 掉 multipathd，种子里也没有 multipath-tools。接 SAN 的主机会看到重复的 sdX，共享盘没有多路径。 | R-M1 | `install.py:948-956`；`seeds/base.txt` | 配置已读；影响为推断 | 现行 |
| OT-I17 | A1 | 验证 | lycan 内没有安装后自检（仓内找不到 verify 套件）。验证在 xvirt-autotest：stage 5 的首启用例是把 systemctl/mysql/ufw 换成假命令跑脚本加字符串断言；stage 20 只查服务 active、br-ex 有 IP、`df`、数据存储可列出。没查的有：非目标盘是否被动过（注释写了但所读片段没有对应断言）、时间同步、apt 源验签状态、默认口令、`role.conf` 权限、启动顺序、安装器失败路径、`auto` 策略下的重装。lycan 14 个单测无一覆盖擦盘/分区代码。 | R-M5 | `stage_05_deploy_p0.py:1005-1075`；`stage_20_provision.py:150-200`；`tests/test_lycan_p0.py` | 部分已读（autotest 只读片段） | 现行 |
| OT-I18 | A2 | xvirt-init | 首启脚本用 mysql 直接往 ferrovirt 库里写 `datastore`、`host_datastore`、`virtual_switch`，并更新 `host` 行，绕过所有者接口。 | R-O1、R-O3 | `xvirt-init:450-455,478-483,513-527` | 已读 | 现行 |
| OT-I19 | A2 | lycan | 只有单盘 GPT 和一个 ESP，没有系统盘镜像或 ESP 冗余选项，系统盘坏即主机不可启动。BIOS/UEFI 双模本身已覆盖。 | 目标 1（高可用） | `config.py:331-334`；`install.py:963-978` | 已读 | 现行 |
| OT-I20 | A2 | lycan / xvirt-init | 网络输入校验不足：不检查网关是否在网段内、bond 成员是否存在；`auto` 取第一块有链路的网卡；自动模式不做连通性测试。首启用 `netplan apply` 而非带回滚的方式，配置错了只能到控制台修。 | R-F1 | `config.py:236-270`；`hwprobe.py:751-763`；`xvirt-init:130` | 已读 | 现行 |
| OT-I21 | A2 | lycan / fledge | 主机名唯一性没有保证：standalone/compute 默认名固定，management 用 5 位随机数；fledge 只查重 IP 不查重主机名。 | R-O1 | `config.py:18-32,52`；`fledge.py:449-457` | 已读 | 现行 |
| OT-I22 | A2 | lycan | 安装中途失败时盘已擦，目标盘上无标记；fledge 侧保持“已安装”，下次启动进一块坏盘。多处吞掉 OSError（locale、resolv、proxy、安装产物保存），chroot 内的 mount 不检查返回值。 | R-F4、R-F5 | `install.py:368-376,750-756,821-838,1339,1387-1401` | 已读 | 现行 |
| OT-I23 | A2 | lycan | 取不到盘大小时按 0 处理，分区规划静默假定 200 GB；擦签名只覆盖 1–8 号分区。 | R-F5 | `install.py:409-415,460-463`；`config.py:321-325` | 已读 | 现行 |
| OT-I24 | A2 | lycan / fledge | 离线站点默认值指向公网：resolv.conf 回退到公网 DNS 和 QEMU 用户网络地址，NTP 默认公网池，旧路径写入公网 Ubuntu 源（含 -updates，版本浮动）。 | R-M1 | `install.py:807-819,825`；`config.py:436`；`fledge.py:611,619` | 已读 | 现行 |
| OT-I25 | A2 | fledge | PXE 链上的内核、initrd、squashfs（内含信任锚 keyring）全经 HTTP 无校验。`install-gateway.sh` 经 HTTP 从公网下载 iPXE 引导程序且无校验和。服务以 root 运行、监听全部地址、Basic 口令走明文。 | 供应链 | `install-gateway.sh:80`；`fledge.py:45,274-283`；`fledge.service` | 已读 | 现行 |
| OT-I26 | A2 | xvirt-distro | 默认通道和默认密钥都是 dev；本地签名密钥无口令。ISO 构建带时间戳且未设 `SOURCE_DATE_EPOCH`，不可复现。内核用 `linux-image-generic` 元包，版本只靠快照日期固定。微码和固件策略没有成文。 | 供应链 | `distro.yaml`；`sign-release.sh:95`；`init-dev-key.sh:31`；`build-distro-debs.sh:31`；`seeds/base.txt` | 已读 | 现行 |
| OT-I27 | A2 | 平台 | 装好的系统没有更新通道：`xvirt.sources` 默认禁用，Ubuntu 源被删。好处是 unattended-upgrades 在黑名单里，不会自动重启服务或内核；代价是安全补丁只能靠升级介质，流程未见实现。 | 可维护 | `install.py:787-805`；`seeds/blacklist.txt`；`build-distro-debs.sh:151-158` | 已读 | 现行 |
| OT-I28 | A2 | lycan（旧路径） | rsync 回退只排除 `authorized_keys`，会把 live 环境的 machine-id 和 SSH 主机密钥带进目标系统。v2 路径逐机用 mmdebstrap 安装，TLS 证书和 JWT 密钥在首启逐机生成，这些没问题。 | 安全基线 | `install.py:694-702`；`xvirt-init:232-235,296` | 推断（未实测） | 现行 |
| OT-I29 | A2 | 代码健康 | 规模：`install.py` 1438 行单类、`interactive.py` 1316 行、`fledge.py` 1346 行（内嵌整页 HTML）。重复：`_chroot_run` 与 `_chroot_run_apt_progress` 近乎相同，另有第 1 节所列各处。`xvirt-init` 只有 `set -u`；`_release_disk` 全是 ` | — | true`、输出丢弃；`lycan/scripts/build-iso.sh:108` 解析 `ls`。fledge 只有 4 个测试。其余 shell 脚本都有 `set -euo pipefail`。 | R-M3、R-M4、R-M5 | 现行 |
| OT-I30 | A2 | lycan / xvirt-init | 死配置：compute 角色强制要求 `center_host`，但首启和纳管都不用它。`xvirt/PACKAGING.md`、`krait/`、`rocky-local.repo` 是过时的另一套安装体系的残留。 | R-M6 | `autoinstall.py:424`；`install.py:1271`；`xvirt-init`（全文无引用） | 已读 | 现行 |

### 3.8 xvirt-autotest

| 编号 | 级别 | 对象 | 发现 | 违反 | 证据 | 可信度 | 产品路径 |
|---|---|---|---|---|---|---|---|
| OT-E01 | A1 | xvirt-autotest | 默认运行（非 gated、非 destructive）的用例对默认 Petrel 数据池真实执行带确认参数的删池命令，以"应被拒绝"为断言。安全性完全取决于被测产品的保护逻辑；保护回归或指错环境即删池 | — | `cases/stage_64_edit_rollback.py:626`，声明在 `:596-600` | 命令已读；后果为推断 | — |
| OT-E02 | A1 | xvirt-autotest | 默认运行的用例对节点系统盘发 `wipe force=True`，对列表第一块盘发 `format`，期望 4xx。理由同上 | — | `cases/stage_31_host.py:203`、`:209`，声明在 `:182-183` | 已读；后果为推断 | — |
| OT-E03 | A1 | xvirt-autotest | Web 服务默认监听 0.0.0.0:8910，无认证，`POST /api/runs` 接受 `include_destructive`，可远程触发 PXE 重装和建 Petrel 集群 | — | `autotest/service/app.py:84-93`、`:101`；`autotest/cli.py:118` | 已读 | — |
| OT-E04 | A1 | xvirt-autotest | 没有环境防呆：默认配置直指固定 center 地址，目标、节点、制品库口令明文入库，代码里还有口令默认值兜底；SSH 关闭主机密钥校验 | — | 口令行：`conf/lab.json:7,16,32,40`；`conf/scenarios/physical-dual.json:13,44,46,71,73`；`autotest/framework/context.py:26,75`；`autotest/apiclient/ferrovirt.py:136`；`scripts/publish-debs.sh:15`；`jenkins/Jenkinsfile.full:19`。SSH：`autotest/apiclient/ssh.py:118-119` | 已读 | — |
| OT-E05 | A1 | xvirt-autotest | Jenkins 流水线用 `\|\| true` 吞掉退出码，并把所有历史 XML 拷进工作区，新旧结果混在一起；e2e 只跑 `center,storage,network,vm`，stage 31/35/36/62–65 不在 CI 内 | — | `jenkins/Jenkinsfile.e2e:8,17,19`；`jenkins/Jenkinsfile.full:39-40` | 已读 | — |
| OT-E06 | A1 | xvirt-autotest | 跳过即绿：整轮只看 failed；前置未过级联为 skipped；108 处 `raise Skip`，没有预期跳过清单或 xfail 追踪。实例：本地导出里 `host.storage_adapters` 因前置未选被跳过，整轮仍 PASSED | — | `autotest/framework/runner.py:77-82`、`:119`；`var/exports/20261126-055425-7339.json` | 已读 | — |
| OT-E07 | A1 | xvirt-autotest | 用例超时不执行；清理只在整轮结束时做。注入类用例在"停 agent"与"恢复"之间断言失败时，agent 一直停到轮末，后续用例连带失败 | — | `autotest/framework/runner.py:68-115`；`cases/stage_64_edit_rollback.py:741-761`（`:752` 断言在 `:761` 恢复之前） | 已读 | — |
| OT-E08 | A1 | xvirt-autotest | 核心数据路径只断言 API 状态。默认快照用例回滚后不验数据；在线快照不回滚；迁移只验 host 字段与电源态；删除只验列表 | — | `cases/stage_60_vm.py:177`、`:243-272`、`:471-476`、`:492-494` | 已读 | — |
| OT-E09 | A1 | xvirt-autotest | 仅有的数据校验都在宿主机上对 512 字节用 qemu-io 做，且都 gated，没有客户机内校验和；节点缺 SSH 配置时校验被静默跳过而用例仍通过 | — | `cases/stage_63_vm_bugfixes.py:190`、`:231`、`:768`；`:660-666`（gated） | 已读 | — |
| OT-E10 | A1 | xvirt-autotest | 没有故障注入基础设施：只有各用例里零散的 `systemctl stop`、`chattr +i`、毒化目录、`scsi_debug`。没有杀 QEMU/lictor/ferrovirt、断网、暂停进程、填满盘、断电的助手，没有任何 IPMI 调用 | — | `cases/stage_64_edit_rollback.py:435,557,741,833`；`cases/stage_63_vm_bugfixes.py:724,767`；`cases/stage_35_metrics.py:656` | 已读（"没有"来自 grep） | — |
| OT-E11 | A2 | xvirt-autotest | 与 Cairn 无结构化映射（无 TC-*，REQ/OBS 只在文本里）；README 的用例数与"实测结果"是 6 月的数据 | — | `autotest/framework/exporter.py:41-43`；`README.md:47-49` | 已读 | — |
| OT-E12 | A2 | xvirt-autotest | 组件单测约 1180 条，无 CI 执行，打包显式 `nocheck` | — | `build-deb/build_deb.sh:133`；`build-deb/debian/rules:96` | 已读；Cairn 平台侧未核实 | — |
| OT-E13 | A2 | xvirt-autotest | 资源名用秒级时间戳，无 run 标识；多 run 并发无互斥；被杀后无残留回收手段 | — | `cases/stage_60_vm.py:20`；`autotest/service/runs.py:42-46` | 已读 | — |

### 3.9 外围工具

| 编号 | 级别 | 对象 | 发现 | 违反 | 证据 | 可信度 | 产品路径 |
|---|---|---|---|---|---|---|---|
| OT-U01 | A0 | snapshot-helper | 保存时"当前 RAM 块"是每个段的局部变量，新段第一页若带 CONTINUE 标志就退回第 0 块。QEMU 的 `last_sent_block` 是跨段保持的。段边界落在非第 0 块内（多 NUMA 内存后端、vga.vram、ROM）时，后续页按相同偏移写进第 0 块：内存快照静默损坏，恢复出来的 VM 内存是错的。代码注释把原因归为"QEMU 10+ 的 setup 行为"，是误判；selftest 的合成流不覆盖这种情况 | — | `snapshot-helper/src/save.c:145,183-193`；`qemu/migration/ram.c:539-553,2516,4048-4056` | 已读（两侧代码都核对了；触发频率为推断） | 现行 |
| OT-U02 | A0 | blockdiff 的调用方 | `_serve` 用"启动前后 `/dev/ublkb*` 的差集取第一个"来认设备。同一主机上同时有另一个链迁移或别的卷被挂出时会认错设备，随后的 `dd` / `splat` 写到别的卷上。未见互斥 | — | `hyper-agent/hyper_agent/support/petrel_chain.py:39-46,52-57,131,137` | 推断（需要并发） | 现行（petrel 迁移路径） |
| OT-U03 | A0 | snapshot-helper + lictor | 分层快照恢复时，是否分层只看"后端副本文件在不在"。控制面没传副本列表且副本丢失或改名时，lictor 当普通快照处理；helper 默认 keep，原样重放 memtier 段，QEMU 按段里的路径打开当前的活动后端（内容是之后那次运行的），换出页读到错数据。`--info` 的 memtier 标志已解析出来但没用于交叉检查 | — | `lictor/lictor/vm/snapshot.py:791-794,1812-1814,899-902`；`snapshot-helper/src/main.c:190`；`restore.c:392-395` | 推断（QEMU 加载该段的行为未读） | 潜在 |
| OT-U04 | A0 | xvirt-blockdiff | diff 的输入不做校验。块设备的 `st_size` 是 0，循环一次都不进，输出"0 ranges"并以 0 退出（而 snapmig 的文档说 src 可以是块设备）。也不检查 old / new 是否在同一文件系统，跨文件系统时物理偏移碰巧相同就判为未变。merge 因此静默少拷 | — | `xvirt-blockdiff:47-50,100-113`；`xvirt-snapmig:17-18` | 已读 | 潜在（当前调用方传的是同一存储上的文件，推断） |
| OT-U05 | A1 | snapshot-helper | 整份内存镜像经页缓存写入，最后一次 `fdatasync` 落在 VM 暂停窗口里（postmigrate 到 `cont` 之间）。lictor 只等 helper 120 秒，超时即 kill 并判快照失败。大内存 VM 加慢存储：暂停时间等于刷盘时间，而且可能白停 | — | `save.c:207,222,506`；`lictor/lictor/vm/snapshot.py:1082-1088` | 已读（时长为推断） | 现行 |
| OT-U06 | A1 | lictor 与 memtier 的交互 | 快照结束后把迁移能力 `memtier-shared-backing` 关回去，失败时只打日志；lictor 在开和关之间重启也会留着。`migrate_out` 只会把它置 true，从不置 false。之后非共享后端的热迁移会跳过换出页（代码自己的日志就是这么写的） | — | `snapshot.py:1100-1109`；`lictor/lictor/vm/migration.py:331-339` | 已读（后果依据代码自述） | 现行 |
| OT-U07 | A1 | aegis-img 的调用方 | `clone_img` 在 `copy_mode=reflink` 时先跑 `cp --reflink=always`：目标已存在会被直接覆盖；reflink 不支持时 cp 已把目标截断，随后代码又 `unlink(dst)`。aegis-img"目标已存在即拒绝"的保护在这条路径上不生效；`create_vm` 的克隆分支调用前不查目标是否存在（导入分支 `:581` 查了） | — | `hyper-agent/hyper_agent/support/image.py:119-128`；`vm/guest.py:188-197` | 已读 | 现行 |
| OT-U08 | A1 | xvirt-snapmig | hyper-agent 7200 秒超时只杀 snapmig 进程，它的子进程（cp、blockdiff）继续往目的盘写。ferrovirt 这一层也是 7200 秒，两层相等。离线路径的 `--verify` 把每个节点的源和目的各完整读一遍 md5，占的是同一个时限，节点多或盘大必然超时 | — | `hyper-agent/hyper_agent/controller/vm.py:188-191,202-203`；`xvirt-snapmig:26-29,80-90`；`ferrovirt/src/service/snapshot_migrate.rs:574-575` | 已读 | 现行 |
| OT-U09 | A1 | xvirt-snapmig | 根节点全量 `cp` 不 fsync，直接写最终文件名，失败不清理已建的节点；成功后 ferrovirt 立即改库指向目的盘。在线路径传 `verify:false`，带着 DP-G10 缺陷的 merge 结果没有任何校验 | — | `xvirt-snapmig:71,76-77`；`snapshot_migrate.rs:630-631` | 已读 | 现行 |
| OT-U10 | A1 | blockdiff 的调用方 | 中间文件 `.xvdiff` 和 blob 放在 `/tmp`，文件名可预测，以 root 写。全量 extract 的 blob 等于整盘已分配数据（`/tmp` 是 tmpfs 时吃内存，否则写满根分区）。只在成功路径删除，失败即残留 | — | `petrel_chain.py:133-142,193-216` | 已读 | 现行 |
| OT-U11 | A1 | xvirt-blockdiff | `os.pwrite` 的返回值不看，`_copy_ranges` 和 `splat` 都按读到的长度前进。空间将满或有配额时的短写会静默丢数据（与 DP-G10 的短读是不同的缺陷） | — | `xvirt-blockdiff:158-160,217` | 已读 | 现行 |
| OT-U12 | A2 | snapshot-helper + lictor | 内存快照失败后，回滚只处理 petrel / fulmar 快照，不删 `.memory`（半成品，可达整机内存大小）和 `.memtier.raw`（reflink 副本，钉住后端的块）。`.helper-stderr` 连删除快照时也不清 | — | `lictor/lictor/vm/snapshot.py:1341-1354,1528-1534,996` | 已读（ferrovirt 是否补清理未读） | 现行 |
| OT-U13 | A2 | snapshot-helper | memtier 段靠 `memmem` 加试解析来定位，版本号写死为 1。QEMU 升级改了段版本、region 超过 64 个或路径超过 4096 字节时静默不打标志：`--info` 报"未分层"，merge 恢复直接不可用（keep 仍原样重放）。同一个启发式也可能在设备状态里误匹配 | — | `save.c:465-474`；`memtier.c:13-15,54-64,136-157` | 已读 | 现行 |
| OT-U14 | A2 | snapshot-helper | 恢复时不校验索引的自洽性：`bitmap_bytes` 与 `n_pages` 不对账，`idstr` 不保证有结尾 0，`page_size` 不验是否为 2 的幂。损坏的文件会造成堆越界读，或把垃圾当 RAM 页发给 QEMU（缺校验和一项已在 P3 §5，这里是缺结构校验） | — | `restore.c:85-110,317-320,159` | 已读 | 现行 |
| OT-U15 | A2 | snapshot-helper | 保存时尾段（设备状态加 memtier 段）整个攒在内存里，缓冲区按倍增扩容，没有上限。每个换出页占 12 字节，换出 64 GiB 约 192 MiB，峰值接近两倍，而且发生在本来就内存紧张的主机上 | — | `util.c:147-162`；`stream.c:143-166`；`save.c:458` | 已读（数值为推算） | 现行 |
| OT-U16 | A2 | snapshot-helper | 读管道遇 EINTR 时，refill 返回而缓冲为空；`stream_peek_byte` 和 `stream_skip` 把它当 EOF，保存以"unexpected EOF"失败 | — | `stream.c:25-27,83-86,129-132`；`save.c:402-404` | 已读（触发条件为推断） | 现行 |
| OT-U17 | A2 | xvirt-blockdiff | 新文件里的洞（guest TRIM）与旧文件的已分配区比较判为脏，merge 把整段实零写进目的文件，破坏稀疏和 reflink 共享，目的端空间膨胀 | — | `xvirt-blockdiff:113,155-158` | 已读 | 现行 |
| OT-U18 | A2 | aegis-img | `run_capture` 先把 stdout 读到 EOF 再读 stderr。子进程 stderr 超过管道缓冲，或 stdout 超过 1 MiB 后不再读，就会卡在 `waitpid`；调用方没有超时 | — | `aegis-tools/src/aegis-img.c:130-149` | 推断 | 现行 |
| OT-U19 | A2 | 全部 | 测试缺口：blockdiff 和 snapmig 没有任何测试；snapshot-helper 的 selftest 只喂合成流，没接进流水线；lictor 的测试把 helper mock 掉；`aegis-img-test.sh` 没接进打包流程；imgtools 只有 smoke | — | `snapshot-helper/src/Makefile:16-17`；`lictor/tests/test_snapshot_memtier.py:202`；`build-xvirt-debs.sh:171-186` | 已读 | — |
| OT-U20 | A2 | 死代码 | `hyper-agent/hyper_agent/vm/snapshot.py`（1644 行）和同目录 `save_header.py` 无人 import，是 lictor 的旧副本，带着过时的 memtier 逻辑。`snapshot-helper` 的 `LIBVIRT_PATCH.md`、`INTEGRATION.md` 描述的 libvirt 接入方式已不使用（推断） | — | grep 无 importer；用 cmp 比过两份 `save_header.py` 有差异 | 已读 | — |
| OT-U21 | A2 | 路径约定 | 外部工具的定位方式有三种：写死 `/usr/local/bin`（snapshot-helper）、写死 `/usr/bin`（aegis-img）、靠 PATH（blockdiff、snapmig、petrel-snapdiff）。补打包（SYS-39）时要一并统一，否则装上了也找不到 | — | `lictor snapshot.py:92-94`；`image.py:11`；`controller/vm.py:188`；`petrel_chain.py:19-21` | 已读 | 现行 |

## 4. 分部分的分析

### 4.1 前端：写操作没有统一抽象

- 每个页面自己决定要不要确认、怎么跟任务、何时刷新。等待任务结束有 5 种以上写法，固定延时后刷新约 25 处。文档规定的标准写法 `useTaskFollow` 全仓只有 1 个调用方，而且有 bug（OT-C07）。
- 管理中心界面是设计稿直接接线的第二套实现，约 1.4 万行，`Console.jsx` 一个组件接了全部动作。它和单机界面在确认、报错、任务跟随上行为不一致：同一个"还原快照"，一处有确认，一处一点即发（OT-C04）。
- 前端用可能过期的缓存做安全判断，同时用 `force=true` 关掉后端的保护（OT-C01）。"是否允许"应该交回后端按实时状态判定。
- 没有 lint、类型检查、组件测试、错误边界，这些问题都拦不住。

### 4.2 guest 工具：信任边界没有落到代码里

- 文档互相矛盾：xvirt-tools 的架构文档写"宿主机不得信任 guest"，`hyper-agent/docs/XVIRT_TOOLS_PROTOCOL.md:362` 写"两端在同一信任域"。宿主端代码是按后者写的：一台 guest 发畸形握手，能让同主机排在它后面的 VM 都接不上工具（OT-T02）；guest 刷指标帧能挤掉别的 VM 的状态事件（OT-T03）。
- 反方向也有问题：加 SSH 公钥和自升级这两个操作，会让 guest 内的普通用户借宿主的操作拿到 root（OT-T06、OT-T07）。
- cdp-agent 和 xvirt-tools 功能不重叠，但通道、语言、安装方式、重连与心跳各一套。cdp-agent 需要的一致性点正好是 xvirt-tools 已有的冻结和解冻，两者没有连上。cdp-agent 若要产品化，控制通道应并入 xvirt-tools。

### 4.3 kestrel：正常路径可用，失败路径没有防护

两条端到端追踪（主机 CPU、VM CPU）的结果：

**主机指标 `host.cpu_usage`**

- 产生：hyper-agent `kestrel_sink._host`，`/proc/stat` 差分得 0–1 的比值，键 `host/<machine-id>`，10 秒一拍，时间戳取对齐后的生产方墙钟。
- 线上：Python SDK 的 DATA 帧，gauge 为 f64；目标取自 `/etc/xvirt/kestrel.conf`（compute 为纳管时下发的 center IP）。
- 存储：原始层 2 小时，聚合 60 秒、300 秒、1 小时、1 天。
- 查询：ferrovirt `host_metrics` 先用 `host.machine_id` 拼键，取 `cpu_usage` 输出为 `cpu_usage_ratio`；概览和规则走 `latest`。
- 界面：`HostMonitor.jsx`、`HostOverview.jsx` 乘 100 显示百分比，单位一致。
- 断点：
  - `machine_id` 没回填时整页"主机尚未上报监控标识"，也不出数据中断告警。
  - 缺数画成 0（OT-S21）。
  - `range.step` 与实际步长不符（OT-S22）。
  - 同一对象里的 `psi_*` 没人读（OT-S25）。
  - 主机页的存储容量取自数据库，告警取自 kestrel 的 `ds/*`，两个来源可能不一致，且 `ds` 键有合并问题（OT-S07）。
  - 生产方时钟超前 120 秒以上时整台主机无数据，只表现为"数据中断"（OT-S05）。

**VM 指标 `vm.cpu_usage`（附 `vmdisk.rd_ops`）**

- 产生：lictor `vm_metrics._one`，cgroup `cpu.stat` 的 `usage_usec` 差分除以（单调时间差 × vCPU 数），键 `vm/<uuid>`；每盘另推 `vmdisk/<uuid>/<alias>`，取 QMP `query-blockstats` 或 petrel-vhost 的统计文件。
- 线上和存储：同上；累计量在服务端换算成每秒速率。
- 查询：ferrovirt `vm_metrics`，CPU 取宿主机侧；内存在 `guest/<uuid>` 区间内有任何点时取 guest，否则退回宿主机 RSS；每盘按 `attr.vm` 列对象后逐个查一次（每对象一条 HTTP 连接）。
- 界面：`VMMonitor.jsx` 用 `ratioToPct`，延迟由耗时速率除以次数速率得到，单位一致。
- 断点：
  - vCPU 数取不到（QMP 首次失败）时 `cpu_usage` 一直为空，界面画成 0。
  - 内存曲线的含义随 guest 工具是否有点而在"guest 已用"和"宿主机 RSS"之间切换，图上没有标注。
  - `guest/<uuid>` 在 VM 关机超过一天后再开机即断流（OT-S08），界面静默退回 RSS。
  - 迁移窗口内累计量出现假尖峰（OT-S23，推断）。
  - 一台 VM 的 monitor 卡住会让同机其他 VM 断点（OT-S10）。
  - `vm.power`、`guest.cpu_usage`、`vmtier/*` 推了没人读（OT-S25）。

### 4.4 打包：升级安全靠"什么都不做"

包与单元清单：

没有任何包带 preinst 或 postrm；prerm 只有 hyper-agent 一个。组件 deb 取各仓工作树当前内容；仓内 Jenkinsfile 全部按 `main` 分支取源（`build-deb/ci/Jenkinsfile.deb-xvirt:20-28`）。

| 包 | 来源仓 | 单元 | Restart | KillMode | 升级时动作 | 对运行中 VM 的影响 |
|---|---|---|---|---|---|---|
| xvirt-lictor（all） | lictor | `xvirt-lictor.service`：After=network-online；root；LimitNOFILE=65536、LimitMEMLOCK=inf | on-failure / 3s | process | py3clean + compileall + daemon-reload，不重启 | 无直接影响。QEMU 在 `vm-<uuid>.scope`；petrel-vhost 留在 lictor cgroup，靠 KillMode=process 存活 |
| xvirt-hyper-agent（all） | hyper-agent | `xvirt-hyper-agent.service`：After=lictor、OVS；root。`xvirt-resource-plan.service`：oneshot，Before=sysinit | on-failure / 3s；无 | process；默认 | 同上，不重启 | 无直接影响。petrel mon/osd 在其 cgroup 内，不重启 |
| xvirt-ferrovirt（amd64） | ferrovirt + xvirt 仓的 `ferrovirt-schema.sql`、`.env` | `xvirt-ferrovirt.service`：After=mariadb、hyper-agent；root；TimeoutStartSec=180 | on-failure / 5s | 默认 control-group | daemon-reload，不重启；`.env` 是 conffile | 无 |
| xvirt-petrel（amd64） | petrel | 无单元（hyper-agent 拉起） | 无 | — | 只替换 `/usr/local/bin/petrel-*` | 无直接影响；新旧二进制长期并存（OT-K10） |
| xvirt-fulmar（amd64） | fulmar | `fulmard@.service`：After=local-fs、network-online；TimeoutStopSec=120；ExecStopPost `umount -l` | on-failure / 3s | 默认 | ldconfig + daemon-reload | 本包 postinst 不重启 fulmard；与"已知"条目的出入未在此复核 |
| xvirt-concilium（amd64） | concilium | `conciliumd.service`：After=network-online；TimeoutStopSec=15 | on-failure / 3s | control-group | daemon-reload，不重启；两个 conffile | 无直接影响 |
| xvirt-kestrel（amd64） | kestrel | `kestreld.service` + drop-in User=kestrel；TimeoutStopSec=60 | on-failure / 2s | 默认 | 运行中则 restart | 无（监控短暂中断） |
| xvirt-client（all） | xvirt-client + xvirt 仓 nginx 配置 | nginx（发行版单元） | — | — | 每次升级跑 `setup-https.sh`（可能重签并 reload nginx）、删 `sites-enabled/default` | 无 |
| xvirt-dcui（amd64） | xvirt-dcui（仓缺失） | `xvirt-dcui.service`（未读到） | 未知 | 未知 | 屏蔽 getty@tty1，restart dcui | 无 |
| xvirt-init（all） | xvirt | `xvirt-init.service`：oneshot，After=systemd-networkd | 无 | 默认 | **重新建立 enable 软链** | 下次重启整套首启逻辑重跑（OT-K02） |
| aegis-tools（amd64） | aegis-tools + aegis-sdk（静态链接） | 无 | — | — | 无脚本 | 无 |
| xvirt-guest-tools / xvirt-archive-keyring / xvirt-meta | xvirt-tools / 构建机密钥目录 / xvirt | 无 | — | — | 无脚本 | 无 |
| xvirt-fledge（all） | fledge | `fledge.service`：root | on-failure / 3s | 默认 | 建目录 + daemon-reload | 无（网关用） |
| xvirt-lycan（all） | lycan | `lycan.service`：tty1，Restart=no | no | 默认 | compileall | 无（安装介质用） |
| qemu-system-x86 等 9 个（epoch 2） | qemu `stable-11.1-dev` + build-deb `debian/` | 无 | — | — | 无维护脚本 | 进程不受影响；模块文件被换（OT-K11） |

端口与入口：
- nginx 监听 80 和 443，都是 `default_server`、所有网卡。`/api`、`/websocket` 转 127.0.0.1:8080，`/vnc/69xx` 转本机 6900–6999，其余是静态 SPA。
- TLS 1.2/1.3，自签 RSA2048、10 年；没有 HSTS 等安全头，80 不跳转 443。
- 上传上限 16g，与 ferrovirt 的 `UPLOAD__MAX_BYTES`（16 GiB）一致；代理读写超时 3600s，`proxy_request_buffering off`。
- ufw 由 xvirt-init 打开：22；管理角色 80/443/7410；计算角色 8080、5556–5558、5560–5561、5570–5571、7700、6790、6800–6820、49152–49200，全部不限来源。

资源与加固：所有单元都没有 MemoryMax、CPUWeight、OOMScoreAdjust 和任何沙箱项；除 kestreld 外全是 root。包里没有 sysctl、modules-load、logrotate、journald、coredump 配置。

- 升级不重启任何控制面进程，所以不杀 VM；代价是新代码不生效（SYS-42），petrel 的 mon、osd 长期跑旧二进制（OT-K10），包之间没有版本约束（OT-K05），发布仓只留最新一版。
- `xvirtctl` 是装了 deb 的主机上第二套、与包管理互不知情的部署通道（OT-K06、K13、K14）。它没有直接改数据库或发 QMP。
- 装出来的主机默认不安全：密钥文件全局可读，有固定占位密钥和出厂口令，80 端口明文登录（OT-K03、K04、K09）。
- 包里记的提交号不保证等于内容（OT-K08）。

### 4.5 安装链：三个工具和两条路径

- **xvirt-distro**：定义“发行版由什么组成”并产出介质。入口是 `mirror/mirror-sync.sh`（唯一联网步骤，按种子同步 Ubuntu 快照）、`debian/build-distro-debs.sh`（元包）、`iso/compose-repo.sh`（合成并签名 `dists/xvirt-1`）、`iso/sign-release.sh`（本地密钥或远端 signer）、`iso/build-iso.sh`（mmdebstrap live 环境 + BIOS/UEFI hybrid ISO）。
- **lycan**：live 环境里的安装器，入口 `python3 -m lycan`（`lycan.service` 占 tty1）。交互 TUI 或无人值守（应答文件 / `lycan.*` 内核参数）。负责选盘、擦盘、分区、装基础系统与 `xvirt-meta`、写 netplan / 账户 / grub / `/etc/xvirt/role.conf`。另带一套旧的 `scripts/build-iso.sh`（重打 Ubuntu casper ISO + 离线 bundle）。
- **fledge**：PXE 网关上的单文件 HTTP 服务（`fledge.py` + `install-gateway.sh` 配 dnsmasq/TFTP/iPXE）。按 MAC 下发 iPXE 脚本和应答文件，收进度回调，维护“防重装”状态。
- **裸机到运行的链路**：mirror-sync → 组件 deb（`xvirt/build-deb-xvirt`、`build-deb`）+ 元包 → compose-repo 并签名 → ISO → 光盘/U 盘启动或 fledge 解包后 PXE → lycan 安装 → 重启 → `xvirt-init` 首启（网卡名固定、br-ex、本地存储池、数据库、TLS、按角色启服务、ufw、直接写库登记）。
- **纳管没有自动化**：lycan 把 `CENTER_HOST` 写进 `role.conf`（`install.py:1271`），且 compute 角色强制要求填；但 `xvirt-init` 全文没有引用它。纳管仍要在管理中心手工添加主机。
- **重叠**：
  - 两套 ISO 构建并存（lycan 旧脚本 494 行、distro 新脚本 631 行），安装器内两条安装路径并存，且新路径找不到仓库时自动回退旧路径（`install.py:319-324`）。
  - Release 签名逻辑至少四份：`xvirt-distro/iso/sign-release.sh`、`lycan/scripts/build-iso.sh:215-276`、`xvirt/build-deb-xvirt/sign-apt-repo.sh`、`build-deb/ci/sign-apt-repo.sh`（后两份未读正文，推断）。
  - 应答文件渲染两份：`config.py:633` 与 `fledge.py:591`。
  - 闭包求解三份：`mirror/resolve.py` 与 `compose-repo.sh` 内两段内嵌 Python。
  - `xvirtctl` 是第三种“让主机跑起来”的方式（源码部署、写 unit 和 `role.conf`），与 `xvirt-init` 重叠（依据 `xvirt/CLAUDE.md`，未读脚本，推断）。
  - `krait` 目录和 `xvirt/PACKAGING.md` 仍描述 Rocky/RPM/anaconda，已过时。
- **当前产品路径**（推断）：v2 包式 ISO（xvirt-distro + lycan mmdebstrap + fledge v2 解包），依据是三仓最新提交和 `distro.yaml`。旧 casper + bundle 路径代码仍完整可达。

### 4.6 测试体系：为什么前三份报告的问题没被测出来

组件内的单元测试（grep 计数，未运行）：

| 组件 | 测试文件数 | 用例数 | 是否有 CI 运行 |
|---|---:|---:|---|
| ferrovirt | 24 (.rs) | 58 | 未发现 |
| hyper-agent | 32 (.py) | 339 | 未发现 |
| lictor | 29 (.py) | 239 | 未发现 |
| concilium | 1 (`tests/quorum_test.c`) | 未计出 | 未发现，仅 `make test` 手动 |
| petrel | 45 (.rs)，另有 `scripts/*_test.sh` 68 个 | 275 | 未发现 |
| fulmar | 27 (.rs)，另有 4 个 e2e 脚本 | 116 | 仅由 autotest stage 42 间接执行 `cargo test --workspace`，且运行机无 cargo 时 Skip（`cases/stage_42_fulmar.py:40-90`） |
| cdp | 10 (.rs) + 2 (.py) + 2 (.c) + 1 (.sh) | 72 + 14 | 未发现 |
| aegis-sdk | 0 | 0 | — |
| aegis-tools | 1 (`tests/aegis-img-test.sh`) | 未计出 | 未发现 |
| kestrel | 15 (.rs) + `tests/e2e.sh` | 56 | 未发现 |
| xvirt-client | 1 (`src/api/hostPick.test.mjs`) | 5 | 未发现 |
| xvirt-tools | 2 (`_test.go`) | 5 | 未发现，仅 Makefile `go test` |

CI 现状：
- `xvirt/cicd` 只是旧 RPM 构建流水线的清单，不含任何测试步骤。
- 12 个组件仓里没有 `.gitlab-ci.yml`、Jenkinsfile 或 workflows（只有 qemu、qemu-fulmar 带上游的 `.gitlab-ci.yml`）。
- `build-deb/build_deb.sh:133` 用 `nocheck`，`build-deb/debian/rules:96` 把 `dh_auto_test` 置空。
- Cairn 流水线的定义不在仓库里，是否跑测试未能核实。

覆盖图（● 有且默认跑；◐ 有但默认不跑、条件性跳过或只断言 API 状态；○ 无）：

| 功能域 | 正常路径 | 失败路径 | 故障注入 | 并发 | 重启恢复 |
|---|---|---|---|---|---|
| VM 生命周期 | ●（API 状态 + 截图非空） | ◐ 参数校验类 | ○ | ○ | ○ |
| VM 编辑与回滚（stage 64） | ● | ● | ◐ 停 hyper-agent、坏上行、坏 NFS export | ○ | ○ |
| 磁盘/网卡/CPU/内存热插拔 | ● | ● 拒绝与回退 | ○ | ○ | ○ |
| 快照（磁盘） | ● 默认用例不验数据 | ◐ | ◐ `snapshot_failure_atomic_rollback`（gated，宿主机 qemu-io 验 512 字节） | ○ | ○ |
| 内存快照 | ○（仅一处"直通时应拒绝"，`cases/stage_62_vm_features.py:929`） | ◐ | ○ | ○ | ○ |
| 克隆/模板 | ◐ gated；文件盘验 1 个扇区，Petrel 盘只验卷名 | ◐ | ○ | ○ | ○ |
| 在线迁移 | ◐ gated，只验 host 字段和电源态 | ◐ 仅坏迁移网段预检 | ○ | ○ | ○ |
| 存储迁移 | ◐ gated，**仅离线**，只验路径字符串 | ◐ 带快照禁迁 NFS | ○ | ○ | ○ |
| 在线存储迁移（mirror） | ○ | ○ | ○ | ○ | ○ |
| 备份 / CBT 增量 | ○ | ○ | ○ | ○ | ○ |
| CDP | ○ | ○ | ○ | ○ | ○ |
| HA / 故障转移 | ○（只查 quorum 状态、告警上报、RA stop 脚本） | ○ | ○ | ○ | ○ |
| 主机纳管 / 集群 | ●，建集群为 gated/破坏性 | ◐ | ◐ 停 agent 时加入集群回滚（gated） | ○ | ○ |
| 存储：petrel | ● 池/卷 CRUD、健康 | ◐ 删池保护 | ○（无 OSD/mon 故障） | ○ | ○ |
| 存储：fulmar | ◐ 平台侧 gated 且缺包则 Skip；引擎侧靠 fulmar 仓自测 | ◐ | ◐ 仅 fulmar 自测脚本内的 kill -9，不含 QEMU | ◐ 同左 | ◐ 同左 |
| 存储：NFS | ○（只有"坏 export 建失败"） | ◐ | ○ | ○ | ○ |
| 存储：本地 xfs | ● | ◐ | ○ | ○ | ○ |
| 网络（vSwitch/DVS/端口组） | ● 配置落地，无连通性验证 | ● | ◐ 停 agent（部分 gated） | ○ | ○ |
| 内存分层 | ◐ 只断言读接口非空（`cases/stage_60_vm.py:137`） | ○ | ○ | ○ | ○ |
| 监控 / 告警 | ● | ● | ◐ 停 kestreld、停 agent（gated） | ○ | ○ |
| 安装 | ◐ stage 05/20，默认不跑 | ◐ | ○ | ○ | ○ |
| 升级 | ○（仅 guest tools 升级） | ○ | ○ | ○ | ○ |
| Guest tools | ◐ gated，真 CirrOS 客户机 | ● | ○ | ○ | ○ |
| 认证 / 权限 | ◐ 登录、401/403、语言偏好；无 RBAC、无控制通道认证测试 | ◐ | ○ | ○ | ○ |

**完全零覆盖**：
- 备份/CBT、CDP、HA 故障转移、在线存储迁移、内存快照正向、平台升级、NFS 正向。
- "并发"与"重启恢复"两列，除 fulmar 自测外全空：没有任何用例重启 ferrovirt、lictor 或主机后验证状态。
- 没有任何用例在客户机内写数据再校验。

最重要的 10 条弱断言：

1. `cases/stage_60_vm.py:177`：快照回滚只等任务成功，不验盘内容。
2. `cases/stage_60_vm.py:268-272`：在线快照只验"VM 仍开机 + 列表增删"，不回滚不验数据。
3. `cases/stage_60_vm.py:475-476`：在线迁移只验 `host == dest` 和 `POWERED_ON`，不验源端 QEMU 已消失、客户机存活、数据。
4. `cases/stage_60_vm.py:382`：存储迁移只验 `file_path` 含目标段名，且只测离线。
5. `cases/stage_60_vm.py:337-347`：克隆只验"有盘 / 卷名不同"。
6. `cases/stage_60_vm.py:494`：删除"含回收磁盘"只验列表里没有，不验盘文件或 Petrel 卷已回收。
7. `cases/stage_60_vm.py:285`：挂起后只断言状态不是 POWERED_OFF。
8. `cases/stage_60_vm.py:137`：memtier 只断言非 None。同类的"类型或非空"断言约 80 处，例如 `cases/stage_31_host.py:255-306`、`cases/stage_30_center.py:127-171`。
9. `cases/stage_63_vm_bugfixes.py:246-252`：Petrel 盘克隆"不丢数据"实际只验卷名存在；`:139` 多盘回滚不验数据。
10. `cases/stage_40_storage.py:267`：fulmar 快照回滚不验数据；`:229` 开机只读一次电源态。

"永不失败"的用例：没有发现断言常量真值的。但存在实质上不会失败的形态：纯类型断言（上面第 8 条）、条件不满足时静默跳过校验（OT-E09）、`cases/stage_60_vm.py:405-406` 吞掉 `TaskFailed`。

前三份报告的严重发现与现有测试的对照：

| 审计发现 | 现有覆盖 | 最小可暴露它的测试 | 需故障注入 |
|---|---|---|---|
| SYS-01 种子节点 `--bootstrap` 永久（已复核） | 无 | 3 节点集群隔离种子节点，断言其失去法定人数并停掉资源 | 是（断网） |
| SYS-02 集群配置无 IPMI/fencing（已复核） | 无；`bootstrap.setup_cluster` 只验成员与 quorum（`cases/stage_25_bootstrap.py:341-364`） | 建集群后读节点 `cluster.conf`，断言含 fencing 配置 | 否 |
| SYS-06 HA 接管后库里主机不更新（已读） | 无（HA 零覆盖） | HA VM 所在主机断电，断言全集群只有一个 QEMU 且 API 的 host 字段更新 | 是（断电） |
| SYS-07 `migrate_finish` 失败后两端都不运行（已复核） | 部分：仅正常路径，gated | 迁移收尾阶段停目的端 lictor/agent，断言至少一端在运行且客户机内心跳文件在增长 | 是（杀进程） |
| SYS-08 finish 后改库前 ferrovirt 退出（已读） | 无 | 迁移中 kill ferrovirt，重启后断言 host 为目的端且源端无 postmigrate QEMU | 是（杀进程 + 重启恢复） |
| SYS-09 在线存储迁移逐盘切换不原子（已读） | 无；`online=True` 从未被调用 | 双盘在线存储迁移中途 kill ferrovirt，冷重启后验客户机内校验和 | 是 |
| SYS-10 离线编辑只信数据库（已读） | 无 | 让库里状态为关机而 VM 实际运行，发扩容，断言被拒 | 是（制造状态漂移） |
| SYS-11 fulmar 驱动未进出包 QEMU（已复核） | 部分：`storage.fulmar_datastore_lifecycle` 会查 `driver=fulmar` 与开机，但 gated 且缺包即 Skip（`cases/stage_40_storage.py:132-155`、`:229-234`） | 在出包 ISO 装出的节点上把该用例设为必跑、禁止 Skip | 否 |
| CTL-K03 非所有者节点 `conc resource status` 改写 CIB（已复核） | 无 | 在非所有者节点执行 status，断言 CIB 不变且全集群 QEMU 数为 1 | 否（需多节点） |
| CTL-L01 镜像任务消失即视为成功（已复核） | 无 | 在线存储迁移时让目的端写满，断言任务失败且源盘仍在 | 是（填盘） |
| CTL-L02 "QMP 已连接"等同"在运行"（已读） | 无 | VM 运行中重启 lictor，在窗口内查状态并发快照回滚，断言仍报运行且回滚被拒 | 是（杀进程） |
| CTL-A01 `create_vm` 重放覆盖已有磁盘（已复核） | 无 | hyper-agent 层对同一操作号重放 `create_vm`，断言盘校验和不变（单测即可） | 否 |
| CTL-A02 覆盖上传失败删原文件（已复核） | 无；`storage.upload_and_browse` 只测成功的覆盖上传（`cases/stage_40_storage.py:108`） | 先传 A，再覆盖上传到一半断开连接，断言 A 仍在且 sha 不变 | 是（客户端断流即可） |
| CTL-F01 超时请求在 agent 重连后被执行（socket 选项已复核） | 无；停 agent 用例只验"任务失败 + 库回滚"，恢复后不再观察（`cases/stage_64_edit_rollback.py:741-761`） | 停 agent，发关机直至超时，启 agent，等数分钟断言 VM 仍在运行 | 是（套件已有此手法） |
| 数据面 §1.3 第 1 条：增量备份静默漏块（已复核，现行） | 无（客户端没有任何备份/CBT 方法） | 客户机写、全量、开机后立即写、增量、恢复，全盘 sha256 对比 | 否 |
| DP-P17 mon 重启后 OSD 永远 Up（已复核，现行） | 无 | 重启 petrel-mon 后 kill 一个 OSD，断言限时内状态报 Down | 是 |
| DP-U01 fulmard 退出后 VM IO 永久挂起（已复核，现行） | 无；fulmar 自测的 kill -9 不含 QEMU | fulmar 上的 VM 持续写，重启 fulmard，断言客户机 IO 限时内恢复 | 是 |
| DP-Q07 memtier 后端读错误 QEMU 直接退出（已读，现行） | 无 | 对 memtier 后端设备注入读错误（dm-error），断言 VM 暂停而非消失 | 是 |

**总体判断**：18 条里现有套件只有 2 条"部分"覆盖，其余为无。原因有三：
- 套件定位是 API 回归加已知 OBS 防回归，断言层停在任务状态和数据库字段。
- 没有"在操作中途打断"的能力，而 SYS-07/08/09、CTL-L01/L02/F01 全是中途失败类。
- HA、备份、CDP、在线存储迁移根本没有用例。

其中 12 条需要故障注入，6 条不需要（SYS-02、SYS-11、CTL-K03、CTL-A01、增量备份、以及基本可由客户端完成的 CTL-A02），可以马上补。

### 4.7 外围工具的清单、重叠与归并

工具清单：

| 工具 | 作用 | 语言/行数 | 调用方 file:line | 打包 | 状态 | 最后提交 |
|---|---|---|---|---|---|---|
| snapshot-helper | 把 QEMU 迁移流折叠成按页偏移寻址的内存快照文件；恢复时重放成迁移流。子功能：save、restore（memtier keep / keep+path / merge）、`--info`、`--size-hint` | C，约 2330 行 + selftest 582 + 文档约 1160 | `lictor/lictor/vm/snapshot.py:554-584`（save）、`:884-888`（--info）、`:1884-1914`（exec 模式）、`:1917-1964`（pipe 模式）。`hyper-agent/hyper_agent/vm/snapshot.py` 是同一份代码的旧副本，无人 import | 未打包（SYS-39）；lictor 写死 `/usr/local/bin/snapshot-helper`（`snapshot.py:92-94`） | 现行 | 2026-11-09 |
| imgtools（`img-convert`、`img-allocmap`、libimgio） | 自写 raw / qcow2 / vmdk 读写库和转换、分配图工具 | C，3374 行 | 无（其他仓库里只有 `xvirt/.gitignore:21` 提到） | 未打包 | 无调用方 | 2026-07-18 |
| xvirt-blockdiff | 用 FIEMAP 比较两个 reflink 文件的物理映射得到脏区段；diff / merge / apply / extract / splat / show | Python，231 行 | `xvirt-snapmig:22,77`；`hyper-agent/hyper_agent/support/petrel_chain.py:19,135-137,199,212` | 未打包，靠 PATH 查找 | 现行 | 2026-06-20 |
| xvirt-snapmig | 按快照树在目的存储重建 reflink 树（根全量 cp，子节点 reflink + blockdiff merge） | Python，116 行 | `hyper-agent/hyper_agent/controller/vm.py:188`；上游 `ferrovirt/src/service/snapshot_migrate.rs:574,630` | 未打包，靠 PATH 查找 | 现行 | 2026-06-20 |
| aegis-tools（`aegis-img`） | 经 libaegisdisk（私有 qemu-nbd）做整盘 convert / copy，带稀疏识别、限速、进度 | C，642 行 + 测试脚本 175 | `hyper-agent/hyper_agent/support/image.py:11,154,164`（由 `vm/guest.py:196,588` 调）；`lictor/lictor/support/image.py:6,26`（由 `vm/guest.py:103` 调） | 已打包：`xvirt/build-deb-xvirt/build-xvirt-debs.sh:171-186`，装到 `/usr/bin/aegis-img`，lictor / hyper-agent / meta 包都依赖它 | 现行 | 2026-11-27 |
| xdesk-client | 对接 QEMU `-display xdesk` 的 GTK4 + GStreamer 桌面客户端 | C，444 行 | 无 | 未打包 | 无调用方（未接入控制面） | 2026-07-19 |
| tools | 只有 `tools/arch-audit`（审计脚本，按要求跳过） | — | — | — | — | 2026-11-27 |
| demo | `demo/resource-plan/index.html`：资源规划页面的单文件静态原型，内置模拟数据。产品代码无引用（打包脚本里的 `xvirt-resource-plan` 是 hyper-agent 自己的模块，与它无关） | HTML，1188 行 | 无 | 未打包 | 无依赖 | 2026-11-27（主仓） |

重叠矩阵：

| 操作 | 实现（file:line） | 会导致结果不同的行为差异 |
|---|---|---|
| 建镜像 | `qemu-img create`：`lictor/lictor/support/image.py:8-10`、hyper-agent 同名文件；`aegis-img.c:192-211`（转调 qemu-img）；imgtools `format_raw.c:56-62`、`format_qcow2.c`（固定 64K 簇、refcount_order 4，不支持后备、压缩、快照）；fulmar `file-create`（`image.py:148`） | imgtools 的 qcow2 是自写子集 |
| 整盘转换 / 拷贝 | `aegis-img.c:344-370`；`imgtools/tools/img-convert.c:150-212`；`cp --reflink=auto --sparse=always`（`xvirt-snapmig:71`）；`cp --reflink=always --sparse=always`（`image.py:121`）；`dd bs=4M conv=fsync`（`petrel_chain.py:131,188`） | 缓存：aegis-img 默认 none，其余都走页缓存。落盘：aegis-img flush + close，dd fsync，cp 不 fsync。目标已存在：aegis-img 拒绝，cp 和 dd 静默覆盖。后备链：aegis-img 展平，cp 保留引用。格式：aegis-img 用 `qemu-img info` 探测，imgtools 读文件头自探测（`imgio.c:166`），cp / dd 不识别格式 |
| 稀疏 / 零块识别 | `aegis-img.c:272-325`（默认 4K 粒度，写零可打洞）；`img-convert.c:56,208`（按子块 8 字节扫描）；`cp --sparse=always`；`snapshot-helper/src/util.c:188`（按页，仅恢复时用）；blockdiff 不识别 | blockdiff 的 merge / splat 把洞写成实零；snapshot-helper 保存时对零页也写满一页 |
| 分配图查询 | `xvirt-blockdiff:43-71`（FIEMAP，宿主文件物理映射）；`imgtools/tools/img-allocmap.c:215`（SEEK_DATA / SEEK_HOLE，宿主文件层）；`aegis-sdk/src/query.c:69`（NBD base:allocation，guest 视角，不循环，见 DP-G09）；`aegis-img.c:349-351`（`Aegis_BlockStatus`，1 GiB 窗口循环）；`cdp/tests/cdplog/nbdkit.sh:73`（`qemu-img map`，测试用） | 宿主文件层的两种对 qcow2 得到的是文件分配而不是 guest 分配。FIEMAP 把 UNWRITTEN 当"未知"，SEEK_DATA 当数据，NBD 当零 |
| 变更块 diff / extract / merge | `xvirt-blockdiff:98-124,144-165,192-219`；`petrel/bins/petrel-snapdiff/src/main.rs`（同一 `.xvdiff` 格式）；`fulmar/crates/fulmar-ctl/src/xvdiff.rs`（第三份编解码，P1 报告只记了两份）；CBT 路径 `hyper-agent/hyper_agent/support/cbt_bitmap.py:155-248` | `.xvdiff` 没有 CRC，三份各自解析。粒度：blockdiff 4K，petrel 按对象，CBT 64K |
| 位图文件解析（QEMUBMP） | `hyper-agent/hyper_agent/support/qemubmp.py` 与 `lictor/lictor/support/qemubmp.py`（逐字节相同，已用 cmp 确认）；`aegis-sdk/src/qemubmp.c:88-209`；`aegis-sdk/tools/aegis-cbt.c` | 已在 SYS-47 / DP-G14 |
| 快照链 / 树操作 | `xvirt-snapmig:36-91`；`petrel_chain.py:91-221`；`lictor/lictor/vm/snapshot.py:285-297,1564-1700`；规划在 `ferrovirt/src/service/snapshot_migrate.rs` | 树的拓扑序在 ferrovirt 和 snapmig 各算一遍；reflink 的写法见下一行 |
| reflink 拷贝 | `lictor snapshot.py:290`（带 `-T`）、`aegis_cbt.py:38`、`image.py:121`、`controller/vm.py:251`、`petrel_chain.py:183`、`xvirt-snapmig:33` | 只有一处带 `-T`（目标是目录时其余几处会拷进目录里）；always / auto 混用；都不 fsync |
| 内存快照文件读写 | C：`snapshot_format.h:44-52,98-138`、`save.c:63-74`、`restore.c:67-111`；Python：`lictor/lictor/vm/save_header.py:72-155` 与 hyper-agent 同名文件（两份有差异，hyper-agent 那份无人用） | 文件头结构在 C 和 Python 各定义一次，靠一个单测对齐 |
| NBD 导出 | `hyper-agent/hyper_agent/support/nbd_export.py`（TCP）；`cbt_bitmap.py:155-195`（带 `--bitmap`）；`aegis-sdk/src/local.c`（私有 unix socket） | 格式：`nbd_export.py:159` 自动探测，`local.c:314` 的旧接口按扩展名，新接口显式传。已在 DP-G12 / G13 |

归并建议：

目标布局（与 P3 §4.6 一致，补充如下）：

- **保留并扩展**：`aegis-tools`，`aegis-img` 增加 `map`、`bitmap`、`diff / apply / extract / splat`；`.xvdiff` 编解码放进 libaegisdisk，带 CRC，替换 Python、petrel-snapdiff、fulmar-ctl 三份。
- **保留但要改**：`snapshot-helper` 独立保留并打包，先修 OT-U01。中期评估改用 `mapped-ram`，届时 helper 只剩 memtier merge，约 400 行。
- **移走**：`xvirt-snapmig` 的树逻辑并入 hyper-agent，与 `petrel_chain.py` 合成一个"快照链迁移"模块，统一用 `.partial` 加 fsync 加 rename，统一临时目录，按进程组超时。
- **删除**：`imgtools`；`hyper-agent/hyper_agent/vm/snapshot.py` 和 `save_header.py`；hyper-agent 那份 `qemubmp.py`（改为引用单一来源）；`aegis-cbt`（并入 `aegis-img bitmap`）；snapshot-helper 里过时的 libvirt 文档。
- **不动**：`xdesk-client`（未接入，随 xdesk 的去留一并决定）；`demo`（纯原型，可移到 docs 下）。

迁移顺序，保证调用方一直可用：

1. 修 OT-U01，并加一条用真实 QEMU 流的回归；把 snapshot-helper、blockdiff、snapmig 打进包，统一安装路径（OT-U21）。
2. 调用方止血：OT-U02（按卷名定位 ublk 设备并加锁）、OT-U07、OT-U10、OT-U08（用进程组杀）。
3. 删除没有调用方的代码（imgtools、hyper-agent 的 snapshot 副本），零风险。
4. `aegis-img diff / apply / extract / splat` 落地，与 Python 版逐字节比对后切换 `petrel_chain` 和 snapmig 的调用，再删 `xvirt-blockdiff`。
5. snapmig 并入 hyper-agent，删除仓库。
6. 位图子命令替换 `aegis-cbt` 和 Python 解析。

预计删除量：imgtools 3374 + hyper-agent 快照副本约 1850 + blockdiff 272 + snapmig 157 + 重复的 qemubmp 197 + aegis-cbt 166 + 过时文档约 680，合计约 6700 行。新增约 500 到 700 行 C（`aegis-img` 子命令和库内编解码），净减约 6000 行。若采用 `mapped-ram`，snapshot-helper 再减约 1900 行。

## 5. 跨组件的共性问题

| 问题 | 表现 |
|---|---|
| 部分失败报成功 | 安装器找不到平台包仍报安装成功（OT-I13）；首启脚本恒返回 0（OT-K07、OT-I14）；guest 关机 RPC 先回成功再执行（OT-T05）；前端 `runTask` 对多步异步立即标完成（OT-C11）；测试整轮全跳过也是绿的（OT-E06） |
| 出厂凭据和明文通道 | 默认 root 口令和数据库口令写在代码和应答文件里（OT-K04、OT-I10）；`.env` 全局可读（OT-K03）；PXE 全程 HTTP（OT-I11、I25）；80 端口明文登录（OT-K09）；测试仓里的明文口令（OT-E04） |
| 破坏性操作没有第二道确认 | 选盘（OT-I01、I07）；删 VM（OT-C01）；一点即发的还原和强制断电（OT-C04）；`xvirtctl stop all`（OT-K13）；测试用例对真实资源发删除（OT-E01、E02） |
| 同一份东西多个来源 | 单元文件两到三份（OT-K25）；ISO 构建两套、Release 签名四份（§4.5）；`.xvdiff` 编解码三份（§4.7）；前端两套界面（§4.1）；hyper-agent 里的 lictor 旧副本（OT-U20） |
| 资源没有上限 | kestrel 的数据目录、写缓冲、事件日志（OT-S01、S02、S13）；所有单元没有内存上限和 OOM 调整（OT-K12）；snapshot-helper 的尾段缓冲（OT-U15）；`/tmp` 里的整盘中间文件（OT-U10） |
| 没有 CI | 12 个组件仓约 1180 条单测没有任何流水线执行；打包显式跳过测试（OT-E12）；前端 lint 跑不起来（OT-C24） |

## 6. 整改建议

### 6.1 现在就该修的（改动局部）

1. snapshot-helper：当前块跨段保持；加一条用真实 QEMU 迁移流、多内存块的回归（OT-U01）。
2. 前端：`remove` 默认不带 `force`；无人值守安装用创建接口返回的 UUID，不按名字找（OT-C01、C02）。
3. xvirt-tools：启动时无条件解冻；冻结绑定会话，断线或收到信号即解冻；`fs.thaw` 返回是否真的解冻过（OT-T01）。Windows 上没实现的 RPC 不注册（OT-T05、T14）。
4. lictor 的工具客户端：握手和读循环捕获全部异常并关闭 socket；扫描按 VM 隔离；读上限对齐 1 MiB（OT-T02、T04、T11）。
5. xvirt-init 的 postinst 只在首次安装时启用（OT-K02）；`.env` 改 0600，不再作为 conffile；ferrovirt 拒绝占位密钥（OT-K03）。
6. 加一个主机关机单元，排在 lictor、`fulmard@`、petrel 和数据存储挂载之前停止，按顺序对 VM 做 ACPI 关机，带超时和强杀兜底（OT-K01）。
7. lycan：选盘改为"拒绝有主的盘"，`wipe_extra_disks` 和显式路径走同一检查；取消 ISO 内置的 `target: auto` 自动项（OT-I01、I02、I05、I07）。
8. fledge：状态读不到时一律进本地盘；未知主机 `auto` 策略也要落一次性记录；`oneshot` 改为服务端字段（OT-I03、I04）。
9. 测试套件：环境白名单；OT-E01、E02 两个用例改为破坏性类别或改用临时资源；Web 服务加认证并默认只听回环（OT-E01 至 E04）。
10. kestrel：`ds` 键带主机；SDK 收到 `UNKNOWN_OBJECT` 自动重新注册；注册表不在启动时截断重写（OT-S06、S07、S08）。
11. 删除没有调用方的代码：imgtools、hyper-agent 里的 `vm/snapshot.py` 和 `save_header.py`、前端的死文件（OT-U20、OT-C22）。

### 6.2 需要先定方案的

| 议题 | 要决定什么 |
|---|---|
| 升级编排 | 提供一个升级入口：先检查，再按 lictor、hyper-agent、ferrovirt 的顺序重启，petrel 逐个 OSD 滚动；包之间加版本化的依赖；发布仓保留上一版本。与 SYS-42 合并处理 |
| `xvirtctl` 的定位 | 在装了 deb 的主机上是否禁用。它和包管理是两套互不知情的部署通道 |
| 旧安装路径 | lycan 的 casper 和 bundle 回退路径、旧 `build-iso.sh` 是否下线。保留它就保留了 `trusted=yes` 和"没有平台也报成功" |
| kestrel 的定位 | 数据目录是否移出系统卷；是否作为 1.0 唯一的监控通道。建议先修 §6.1 第 10 条和资源上限（OT-S01 至 S03），在测试机上跑 Python SDK 端到端和故障注入后再定 |
| 前端的两套界面 | 管理中心的动作层是否并入共用业务组件；是否先做统一的写操作抽象 |
| cdp-agent | 是否继续。继续的话，控制通道并入 xvirt-tools，并先补崩溃一致性（OT-A01 至 A07）；否则在文档里标成原型 |
| 外围工具归并 | 是否按 §4.7 的顺序做；snapshot-helper 是否评估改用上游的 `mapped-ram` |
| 测试基础设施 | 整改要能被验证，需要：客户机内数据校验夹具；故障注入库；至少 3 节点、可断电的专用集群；可信的 CI 回路。建议排在各组件整改之前或同时 |
| xvirt-dcui | 把源码仓拉进工作区并补审 |

### 6.3 文档

- xvirt-client、xvirt-tools、kestrel 的 `docs/ARCHITECTURE.md` "已知偏离"表按 §2 更正，并入新发现。
- `hyper-agent/docs/XVIRT_TOOLS_PROTOCOL.md:362` 的信任表述改为与架构文档一致。
- `xvirt/PACKAGING.md`、`xvirt/CLAUDE.md`、`build-deb-xvirt/README.md` 仍有 RPM 和 Java virt-control 的内容（OT-K26、K27）。
- lycan、fledge、xvirt-distro、xvirt-autotest、snapshot-helper、xvirt-dcui 还没有 `docs/ARCHITECTURE.md`，也不在总则 §8 的组件文档索引里。

本次没有改这些文档，等报告评审后一并改。

# 修复复核报告（战役 A、B、C）

> 日期：2026-11-29
> 范围：Cairn 上 218 条已标为 resolved 的 risk，以及对应的 23 个仓的修复提交
> 方法：只读当前代码，逐条对照原始发现；没有编译，没有运行，没有复跑回归
> 关联文档：`audit-report-system.md`、`audit-report-control.md`、`audit-report-dataplane.md`、`audit-report-others.md`、`audit-report-core-evolution.md`

## 0. 范围与方法

### 0.1 复核对象

2026-11-28 至 11-29，23 个仓提交了修复，合计约 +5.5 万 / −1.9 万行。Cairn 上 414 条 risk 里有 218 条被标为 resolved，对应三个处于“待验证”状态的工作项（战役 A、B、C）。本报告复核这 218 条。仍为 open 的 196 条（含战役 D 的 21 条 A0）不在范围内。

各仓的修复范围（旧提交..复核时的 HEAD）：

| 仓 | 范围 | 仓 | 范围 |
|---|---|---|---|
| ferrovirt | `f02dc1c..28c06a0` | cdp | `22b0195..d2212ce` |
| hyper-agent | `4d5c114..0c9abdd` | cdp-agent | `498f026..9b8e9d2` |
| lictor | `3aff33d..05d6c89` | qemu-fulmar | `eaf4904..c93a986` |
| concilium | `2ded370..56f37cb` | aegis-sdk | `346fe87..89c82dc` |
| fledge | `0e41583..5e97150` | aegis-tools | `3b1ddd3..b7910a8` |
| lycan | `8bac8b0..3e62bb5` | kestrel | `df150e4..405baa2` |
| xvirt-distro | `cd507b2..bcb7280` | snapshot-helper | `d3aa196..78d3f0a` |
| xvirt | `d86ee07..051adf3` | xvirt-blockdiff | `eb6c78e..8f844ea` |
| build-deb | `8e75c69..0d978aa` | xvirt-snapmig | `ed14e8f..03c437b` |
| xvirt-client | `a4fc245..5cf260d` | petrel | `81aece4..89358b8` |
| xvirt-tools | `50b0c28..9baf1de` | fulmar | `8e12234..4d82259` |
| xvirt-autotest | `21772f2..f6de1e7` | ferrostack（`tools/arch-audit`） | `79477c3..f2e4117` |

### 0.2 做法

- 218 条按主组件分成 8 组，每组一路只读复核，逐条对照当前代码。
- 每条给一个判定：
  - **已修**：当前代码消除了原始发现描述的问题，且修复代码在调用路径上。
  - **部分修**：主路径修了，但有漏的分支或场景。
  - **修错**：修复本身有 bug，或引入了与原问题同级的新风险。
- 8 条“修错”和第 2、3 节的关键结论，由主审对着当前代码再核一遍。“部分修”的细节主要来自各组复核，没有逐条二次核对。
- QEMU 与 aegis 组、CDP 组里控制面和 cdp-agent 的部分是转派读的，相应条目的可信度低一档。

### 0.3 局限

- 没有编译，没有跑任何测试。修复方声明的各项通过数没有复验。
- “已修”的含义是读代码看到了机制，不代表实机行为正确。
- 触发概率是按代码推的，没有实测。
- 各组没看到的范围见第 6 节。

## 1. 结论

### 1.1 数字

| 分组 | 条数 | 已修 | 部分修 | 修错 |
|---|---:|---:|---:|---:|
| ferrovirt | 26 | 21 | 5 | 0 |
| hyper-agent 与 lictor | 32 | 29 | 2 | 1 |
| concilium 与安装链 | 38 | 30 | 6 | 2 |
| CDP 全栈 | 27 | 16 | 9 | 2 |
| QEMU fork 与 aegis | 30 | 18 | 11 | 1 |
| kestrel 与存储外围工具 | 30 | 21 | 7 | 2 |
| xvirt-client 与 xvirt-tools | 21 | 18 | 3 | 0 |
| 打包与测试套件 | 14 | 9 | 5 | 0 |
| **合计** | **218** | **162** | **48** | **8** |

按级别：

| 级别 | 标为 resolved | 已修 | 部分修 | 修错 |
|---|---:|---:|---:|---:|
| A0（critical） | 77 | 54 | 21 | 2 |
| A1（high） | 108 | 83 | 19 | 6 |
| A2（medium） | 33 | 25 | 8 | 0 |

- 没有“声明修了但代码没动”的条目，修复代码基本都接上了调用路径。
- 约四分之一（56 条）不能按已解决处理，已全部重新打开，见第 4 节。
- 复核中另发现 49 条修复引入的问题或残留，已新建 issue，见第 5 节。
- hyper-agent 删除的约 5400 行和 xvirt-client 删除的约 2200 行，确认没有删到在用的功能。

### 1.2 八条修错

| 编号 | 级别 | 问题 |
|---|---|---|
| OT-S01 | A0 | kestrel：系统卷被别的进程写满时，会删光自己的全部历史 |
| CTL-L05 | A0 | lictor：对运行中的 VM 重复 start 后，它退出时不清理资源、不发关机事件 |
| CTL-K12 | A1 | concilium：指派超时改派，同一 VM 会在两个节点各起一份 |
| SYS-15 | A1 | concilium：重启 conciliumd 很可能强停本机的 HA VM |
| DP-C13 | A1 | cdplog：掉电后正常的残尾让日志链打不开 |
| OT-A06 | A1 | cdp-agent：重同步把整卷读进内存，耗尽后循环被杀 |
| DP-G16 | A1 | aegis-sdk：NBD 超时后句柄不作废，迟到的应答写进已释放的内存 |
| OT-U08 | A1 | 存储迁移超时后只杀到 snapmig，它的子进程继续写目的盘 |

### 1.3 仍会双启或丢数据的 A0（部分修）

- **SYS-04**：迁移后通知 concilium 提交归属没有重试，900 秒租约到期后源端会被重新拉起。
- **SYS-05、CTL-K05**：本地启动的检查和写状态之间没有占位；`node` 类型的仲裁不互斥却计票。
- **SYS-09**：在线存储迁移切盘超时或改库失败后，QEMU 写新盘而数据库指旧盘。
- **DP-G01、DP-G02、DP-G06**：增量备份的冻结没有每 VM 互斥；位图清零后失败会删掉位图文件，备份静默漏块。
- **DP-Q07**：换入失败后非 vCPU 线程永久阻塞，QEMU 可能变成无响应的挂死进程；后端满现在会暂停 VM。
- **CTL-L03**：生产删除路径（hyper-agent 的 `delete_vm`）没有加守卫；lictor 的路径守卫可被请求参数绕过。
- **OT-K01**：存量和被收养的 VM 关机时仍直接收到 SIGTERM。

### 1.4 2 节点集群的仲裁模式（已拍板）

仲裁改成按静态节点数计票后，2 节点集群的多数是 2。任一方离线（包括只是重启 conciliumd），另一方立刻失去法定人数并强停自己的 HA VM。这是修法的直接后果，不是笔误。已建为 RV-13。

**决定（2026-11-29）**：以 2 节点特殊模式为主，同时可以支持强制配见证。concilium 底层两种都要支持；上层（ferrovirt 和界面）是否开放配置，后期按需要再定。

实现时要守住一点：特殊模式下网络分区时两边都认为自己可以继续，防双启只能靠断电确认。所以特殊模式必须以“断电确认成功才接管”为前提，没有可用的断电手段时不能接管。见证要用带互斥的协议，不能是连通性探测（CTL-K05）。

### 1.5 建议

三个战役的工作项先不验收通过。先补完 8 条修错和 1.3 列的 A0，改掉第 2 节的恒真检查，再重跑回归。

## 2. 验证手段是否可信

修复方的依据是 xvirt-autotest 的 Stage 20–68 在双物理机上的全量回归，以及架构门禁流水线。结论是这两项都撑不起“已闭环”。

### 2.1 回归数字

- “138 通过 / 0 失败”在 Cairn 上有对应记录（TRUN-01M8HNC84BF5DJSSAZY2NC40E3），数字属实。
- 总数是 144，另 6 条被跳过，正好是整个 fulmar 阶段（1 条因无构建环境，5 条级联）。跳过不影响整轮判通过。
- 这轮是外部上报的 JUnit，没有分支和提交号，对不上具体代码版本。

### 2.2 恒真和走不到的检查

新增的 Stage 66、67、68 共 15 条用例，全部读过。

- **`set -e; ! 命令;` 恒真**。bash 对 `!` 取反的命令不触发 `set -e`（已实际运行确认），以下检查永远不会失败：
  - `.env` 无占位串、`.env` 不是 conffile（`stage_67` 第 83–84 行，即 OT-K03 的验证）
  - 多路径未被全局拉黑（`stage_67` 第 110 行）
  - aegis 临时文件无残留、blockdiff 拒绝非普通文件（`stage_67` 第 394–395 行）
  - QEMU 已禁用 xdesk、输出不含宿主机标记、`aegis-cbt verify` 拒绝过短位图（`stage_68` 第 66、81、89 行）
  - NBD 未监听全部地址（`stage_68` 第 245 行）
- **传错参数名**。`stage_66` 第 309–324 行给 `create_vm` 传 `owner_datastore`，hyper-agent 要的是 `vm_datastore`，在“缺参数”处就返回，没走到“目标盘已存在”的预检。
- **分不清方向或原因**。scope 顺序检查只看合并输出里有没有单元名，方向反了也能过；memtier 与直通互斥用不存在的 PCI 地址，任何错误都算通过。

### 2.3 缺失的验证

- 没有客户机内数据校验。所有测试 VM 都是 1G 空盘无系统，写入用宿主机 `qemu-io` 离线完成。
- 名为“HA 韧性”的 Stage 66 没有节点宕机、网络分区、双启或隔离注入，只读配置和票数。
- 没有真实主机关机或重启。关机脚本的测试仅在主机上恰好 1 个 QEMU 时才跑，测试 VM 不响应 ACPI，实际走的是超时后强杀。
- 内存快照只断言文件非空、`--info` 含 `pc.ram`、回滚后状态为开机。

### 2.4 真实的断言

也有实的：上传截断或超长后原文件哈希不变；镜像转换中途被杀后目标哈希不变；篡改库内 VM 状态后离线编辑被拒并自愈；增量备份并集按 changed-areas 从 NBD 取块重建，与真盘比哈希；kestrel 未认证大帧被断开。

### 2.5 改过场景的用例

没有发现靠新增 skip、吞异常或失败改警告来变绿的。但有两条用例改了场景：

- 内存快照回滚从“运行中直接回滚”改成“先关机再回滚”，原路径不再覆盖。
- CBT 用例原本是“离线写入后直接开机”，改成先开关机一次再写。产品在 `.aegis-blank` 存在时视为零写入，冻结后首次开机前的离线写入可能从增量里丢掉。没有证据说明原写法跑失败过，但这个场景被绕开了，需要数据面确认（RV-44）。

## 3. 架构门禁是否可信

### 3.1 规则没改，但数字有水分

`tools/arch-audit/collect.py` 的指标定义、受控列表、组件列表都没动，没有仓或指标被排除。受控指标合计从 2178 降到 1830。其中相当一部分是改写法绕过正则，行为没变：

| 仓 | 受控合计 | 怎么降的 |
|---|---|---|
| concilium | 50 → 3 | `close(fd);` 改成 `if (close(fd) < 0) { /* ignore */ }`，约 50 处；`sleep` 改成 `(void)poll(NULL, 0, ms)` |
| aegis-sdk、aegis-tools | 8 → 0、5 → 0 | 同样手法，“归零”由此而来 |
| cdp | 16 → 5 | sleep 的参数先赋给变量，正则要求同行出现 `Duration` |
| lictor、hyper-agent | 513 → 409、627 → 514 | 混合。真实的：删约 4200 行死代码、补超时、函数内 import 上提。规避的：`time.sleep` 换成永不置位的事件等待（6 个模块），约 43 处吞异常改成打 debug 日志 |
| ferrovirt | 262 → 225 | 未见规避写法 |
| xvirt-client | 47 → 24 | 真实，`window.confirm/alert` 调用被删除 |
| fulmar、petrel、kestrel | 不变 | — |

同期未受控的指标在升：ferrovirt 的 `let _ =` 219 → 236，kestrel 13 → 28，cdp 61 → 80。

### 3.2 门禁机制的漏洞

- 仓没检出或根目录指错时直接跳过。用不存在的根目录跑 `--check`，退出码是 0。
- 只比较“不增加”，没有绝对阈值；按计数比较，修一处加一处可以对冲。
- `--write-baseline` 写入当前值，变大也照写，“只减不增”只是约定。
- “保留未检出的仓”让它们的旧基线永久留在文件里，改进后基线不会跟着降。

### 3.3 Cairn 处理说明与事实不符

- 引用了仓里不存在的提交号：snapshot-helper、xvirt-blockdiff、xvirt-snapmig、cdp-agent 四个仓都有。代码本身是修了的。
- DP-C17 的说明写“PSK HMAC-SHA256 挑战认证握手”，代码里是发送端自选随机数加 xxh3_128，可重放。
- OT-K01 的说明写在 Stage 67 上验证过，Stage 67 只做了属性字符串检查。
- `audit-report-core-evolution.md` 自称已严格去重，实际 EVO-03、EVO-06、EVO-11 与 SYS-57、SYS-50、SYS-40 重叠。
  - **更正（2026-11-30）**：本报告原先还说该报告把 `compute_client.rs` 判为死模块是错的、理由是 `host_sync.rs:21` 仍在引用。这个说法是错的：那一行只是未使用的 import，全仓没有调用，ferrovirt CI 首次编译也报了 unused import。`compute_client.rs` 确为死模块，核心演进报告原来的结论正确。

## 4. 重新打开的 56 条

每条都已在对应的 Cairn issue 下加了评论并改回 open。级别沿用原 issue：A0 = critical，A1 = high，A2 = medium。

### 4.1 ferrovirt

本组 26 条，重新打开 5 条（修错 0 条）。

| 编号 | 级别 | 判定 | 原 issue 标题 |
|---|---|---|---|
| SYS-04 | A0 | 部分修 | 在线迁移和编辑不经 concilium，HA 纳管的 VM 迁移后会被双启 |
| SYS-09 | A0 | 部分修 | 在线存储迁移逐盘切换不原子，失败后 QEMU、数据库、配置不一致 |
| EVO-05 | A0 | 部分修 | `SET FOREIGN_KEY_CHECKS = 0` 后若中间 SQL 遇 `?` 报错返回，跳过 `SET FOREIGN_KEY_CHECKS = 1`（且... |
| CTL-F03 | A1 | 部分修 | 任务不重启也可能到不了终态：标记运行中失败、写终态结果被丢弃 |
| EVO-03 | A1 | 部分修 | `AgentClient::execute` 把 `tokio::time::timeout` 放在接收 `loop` 内部，每次收到中间进度/状态帧就重置计时器，... |

**SYS-04（A0，部分修）**

- 还剩什么：迁移前的 handoff 和改库后的 commit 都接上了，但 commit 丢失没有补救。concilium 当时无法定人数、改库失败提前返回、ferrovirt 在翻转提交后退出，这三种情况都不会补 commit。900 秒租约到期后 concilium 把源端置为未知并重新调度启动，目的端那份还在跑，仍是双启。迁移各步超时相加约 1020 秒，超过租约。“编辑不经过 concilium”没有改。
- 证据：`ferrovirt/src/service/vm_migrate_journal.rs:481-497,601-621`；`vm_migrate.rs:497-502`；`concilium/src/daemon/monitor.c:372-394,555-566`
- 建议：恢复路径里幂等重试 commit；改库失败前先 commit；长迁移期间续租或调大租约。

**SYS-09（A0，部分修）**

- 还剩什么：批量切盘和按已切盘改库做了。仍有三种情况留下“QEMU 写新盘、数据库和 config.xml 指旧盘”：切盘调用超时或传输错误时直接取消并返回失败，不探测 QEMU 实际切到哪；切盘成功后改库失败，日志标成 FAILED，不阻塞、不告警、不重试；切盘后进程退出，恢复只标 NEEDS_MANUAL。冷启动不检查迁移日志，会用旧盘启动。
- 证据：`ferrovirt/src/service/snapshot_migrate.rs:499-501,575,968-975`；`vm_migrate_journal.rs:567-571`
- 建议：切盘结果不确定时查询 QEMU 块设备实际路径再决定改库；改库失败带退避重试；存在未完结的存储迁移日志时禁止冷启动。

**EVO-05（A0，部分修）**

- 还剩什么：`host_admin.rs` 和 `host_sync.rs:1500-1615` 两处已保证恢复外键检查。`host_sync.rs:1329-1364`（周期同步里清理陈旧 VM）的同类写法没改：关闭外键检查的结果被忽略，之后开事务或提交出错直接返回，恢复语句的结果也被忽略。这段在周期对账里跑，触发机会比已改的两处多。
- 证据：`ferrovirt/src/service/host_sync.rs:1329-1364`
- 建议：按已改两处的写法处理：恢复失败则关闭连接，不放回连接池。

**CTL-F03（A1，部分修）**

- 还剩什么：任务终态落库加了 3 次重试和原始 SQL 兜底，但重试之间只有 `yield_now`，几毫秒内打完。数据库抖动超过这个时间，任务仍停在 running，直到下次重启清扫。这次同时启用了对象锁强制，卡住的任务会让该 VM 的所有操作报忙，影响比修复前大。
- 证据：`ferrovirt/src/service/task_manager.rs:530-576`
- 建议：重试带退避；加周期性的孤儿任务清扫。

**EVO-03（A1，部分修）**

- 还剩什么：总超时已修。进度回调 `agent_on_with_progress` 和 `progress_callback` 在全仓没有调用方，中间进度帧仍全部丢弃。`cancel_task` 只把状态改成 canceling，不调用 `AgentClient::cancel`，任务照常跑完后被终态覆盖，取消接口对运行中的任务没有实际作用。
- 证据：`ferrovirt/src/service/dispatch.rs:47`；`task_manager.rs:302,337-377`
- 建议：把进度回调接到长任务的调用点；取消时下发 cancel 给 agent。

### 4.2 hyper-agent 与 lictor

本组 32 条，重新打开 3 条（修错 1 条）。

| 编号 | 级别 | 判定 | 原 issue 标题 |
|---|---|---|---|
| CTL-L03 | A0 | 部分修 | 迁移导入、迁移清理、强杀、delete_vm 可任意写删文件和杀进程，无状态检查 |
| EVO-11 | A1 | 部分修 | 生产代码明文凭据写日志（`/var/log/lrm.log` 为 DEBUG 级且打印完整 ZMQ 原始载荷，记录 `change_password` 口令与 iS... |
| CTL-L05 | A0 | 修错 | 关机后立刻开机：连接关闭的清理会删掉新启动流程刚建的 tap、vhost、swtpm |

**CTL-L03（A0，部分修）**

- 还剩什么：导入白名单、精确匹配强杀、路径校验成立。三处漏：(1) 生产删除走的是 hyper-agent 自己的 `delete_vm`，那份没有加存活检查和路径校验，直接删 `/datastore/<seg>/<uuid>`；(2) lictor 的路径守卫可被请求里的 `_datastore_root`、`_proc_root` 参数绕过，这是测试钩子，但 lictor 的端口绑在所有网卡上，传根目录时能删任意二级目录；(3) VM 不存活时 `migrate_cleanup`、`migrate_abort` 不检查迁移角色标记，对普通关机的全 petrel 盘 VM 会删掉 config.xml、nvram、snapshots。
- 证据：`hyper-agent/hyper_agent/controller/vm.py:112-117`、`hyper_agent/vm/guest.py:841-960`；`lictor/lictor/vm/guest.py:432`、`vm/migration.py:380,596-600,651-655,604-697`；`lictor/lictor/operation_server.py:94`
- 建议：把存活拒绝和 `safe_vm_dir` 搬到 hyper-agent 的 delete_vm，或改成转发 lictor；测试钩子改成模块级变量，不从请求参数取；不存活时也要求对应的迁移标记。

**EVO-11（A1，部分修）**

- 还剩什么：默认日志级别和脱敏加了。iSCSI 的 CHAP 口令仍作为 `iscsiadm` 的命令行参数；命令失败或超时时整条命令按 ERROR 打印，还拼进异常消息回给调用方，INFO 级别下口令仍会进日志和任务错误文本。脱敏键集合里没有实际使用的参数名 `chap_pass`。
- 证据：`hyper-agent/hyper_agent/support/iscsi.py:35,79,95`；`hyper_agent/utils/process.py:57,65`；`hyper_agent/support/logger.py:4-8`
- 建议：`run_command` 支持脱敏参数，或 iSCSI 走不打印命令的执行路径；键集合补 `chap_pass`。

**CTL-L05（A0，修错）**

- 还剩什么：原场景（关机后立刻开机误删新资源）已堵住。但 `launch_vm` 每次都无条件递增代数；VM 已在运行时走 already_running 分支直接返回，现有 QMP 连接记的还是旧代数。之后这台 VM 自己关机、崩溃或被杀，关闭回调都判为过期直接返回：不发 `vm.state_changed shutoff`，不清 tap、petrel-vhost、swtpm、CBT 注册。HA 资源代理的 start 和用户重复点击都会触发。
- 证据：`lictor/lictor/vm/guest.py:1316-1317,1396-1417`；`lictor/lictor/monitor/manager.py:131-136,156-161,637-647`
- 建议：already_running 分支不递增代数，或把现有连接的代数同步上来。

### 4.3 concilium 与安装链

本组 38 条，重新打开 8 条（修错 2 条）。

| 编号 | 级别 | 判定 | 原 issue 标题 |
|---|---|---|---|
| CTL-K05 | A0 | 部分修 | ip 仲裁节点只是连通性探测不是锁，对半分时两边都算到这一票 |
| OT-I04 | A0 | 部分修 | 防重装状态只存在 profiles.json / retired-macs.json，读取失败或文件丢失时返回空集合（失效即放行） |
| SYS-05 | A0 | 部分修 | conc resource start 不检查资源是否已在别的节点运行 |
| OT-I08 | A1 | 部分修 | auto 布局把本地数据存储放在系统盘剩余空间，重装时 sgdisk -Z 整盘清掉，本机 VM 盘全丢 |
| OT-I16 | A1 | 部分修 | 安装后的系统把 multipath 全部拉黑并 mask 掉 multipathd，种子里也没有 multipath-tools |
| OT-I17 | A1 | 部分修 | lycan 内没有安装后自检（仓内找不到 verify 套件） |
| CTL-K12 | A1 | 修错 | 资源指派给在线但不执行的节点时永远等待 |
| SYS-15 | A1 | 修错 | 自我隔离只在边沿触发，conciliumd 重启后不触发 |

**CTL-K05（A0，部分修）**

- 还剩什么：只把 kind=ip 的仲裁判为不计票。kind=node 的仲裁探测仍是 TCP 连通（7700 或 22 端口），却算一票。配了 kind=node 的 2 或 4 节点集群对半分时，两边都拿到这一票，都保持活跃、都有主节点；此时是否双启只靠断电门禁。
- 证据：`concilium/src/core/policy.c:8-12`；`concilium/src/daemon/membership.c:630-643`；`ferrovirt/src/service/cluster_admin.rs:17-21`
- 建议：没有真正的锁协议前，所有 kind 都不计票；或实现带租约的见证。

**OT-I04（A0，部分修）**

- 还剩什么：状态文件损坏会抛错拒绝，但文件不存在时 `_load_json` 仍返回默认空值。profiles.json 或 retired-macs.json 被删、换数据目录后，所有主机变成未知主机，policy=auto 时重新自动登记装机。人工登记的档案 allow_reinstall 缺省仍为 true；锁仍只按 MAC 识别。
- 证据：`fledge/fledge.py:159-172,722-723`
- 建议：初始化时写哨兵文件，哨兵在而状态文件不在即按损坏处理。

**SYS-05（A0，部分修）**

- 还剩什么：本地 start 检查了法定人数、run_node、allowed_nodes，但先读 CIB 检查，再跑资源代理（数秒到 90 秒），成功后才写 `Started@self`，中间没有占位。两个节点同时对同一资源调 `resource.start` 都能通过检查并各自拉起。状态为指派给别的节点且 run_node 为空时，本地 start 也不拒绝。
- 证据：`concilium/src/api/apiserver.c:175-249`
- 建议：资源代理执行前先写 `Claiming@self` 并等一拍复制，或只允许经主节点指派。

**OT-I08（A1，部分修）**

- 还剩什么：只加了 fulmar 和 xvirt-ds 的警告弹窗，没有“保留数据存储重装”的模式，重装仍整盘清。交互界面选过占用盘后 allow_reinstall 置 true，改选别的盘不会复位。
- 证据：`lycan/lycan/steps/interactive.py`
- 建议：提供保留数据分区的重装模式；改选盘时复位 allow_reinstall。

**OT-I16（A1，部分修）**

- 还剩什么：安装后不再拉黑多路径、不再屏蔽 multipathd。但 xvirt-distro 全仓搜不到 multipath-tools，种子没补，SAN 主机照样看到重复的 sdX。
- 证据：`lycan/lycan/steps/install.py:1137`；`xvirt-distro/`
- 建议：种子包清单加入 multipath-tools。

**OT-I17（A1，部分修）**

- 还剩什么：新增 11 个单测覆盖选盘和释放逻辑（mock）；autotest 的 Stage 67 只查文件权限、工具存在、init.complete。原始发现列的未查项（非目标盘是否被动、时间同步、apt 验签状态、默认口令、启动顺序、安装失败路径、auto 策略下重装）都没有断言；lycan 仓内仍无安装后自检。
- 证据：`lycan/tests/test_disk_safety_campaign_b.py`；`xvirt-autotest/autotest/cases/stage_67_campaign_b_resilience.py:72-115`
- 建议：补安装后自检套件，至少覆盖原始发现列的各项。

**CTL-K12（A1，修错）**

- 还剩什么：加了指派超时改派：`Assigned@B` 超过“启动超时 + 6 秒”（VM 为 96 秒）后惩罚 B；若 run_node 是已离线的原属主，就改派给第三节点 C。但 B 的最坏耗时更长：等监控周期（≤10 秒）、断电确认（≤20 秒）、启动（≤90 秒），再加排在前面的其他资源的串行启动。B 的监控循环用的是循环开始时的快照，启动前不重读 CIB，已被改派仍会启动。结果同一 VM 在 B、C 各一份，之后没有路径回收。一台主机挂掉后多台 VM 压到同一节点，或存储慢时会触发。
- 证据：`concilium/src/daemon/monitor.c:494-509,670-673`
- 建议：执行方启动前重读 CIB 确认仍是指派给自己；启动中写心跳状态；改派前先走 `Stopping@B` 确认。

**SYS-15（A1，修错）**

- 还剩什么：自我隔离改成每秒电平检查，重启后会触发，原问题消除。但条件是“不在发现状态且不是活跃状态就强停本机全部集群资源”，豁免只含发现状态。正常重启要经过加入状态才到活跃，至少一个心跳（600 毫秒），落在 1 秒检查点上的概率不低；配置版本变更时基本必中。健康集群里重启 conciliumd 的节点很可能强停自己的 HA VM。hyper-agent 每次下发集群配置都会重启 conciliumd。
- 证据：`concilium/src/daemon/monitor.c:641-659`；`concilium/src/daemon/membership.c:222-227`；`hyper-agent/hyper_agent/support/concilium_cluster.py:10`
- 建议：加入状态也豁免；或非活跃持续超过存活判定时间才触发。

### 4.4 CDP 全栈（cdp、cdp-agent）

本组 27 条，重新打开 11 条（修错 2 条）。

| 编号 | 级别 | 判定 | 原 issue 标题 |
|---|---|---|---|
| DP-C05 | A0 | 部分修 | cdplog 的压实最多等正在打开的视图 2 秒就继续 |
| DP-C06 | A0 | 部分修 | cdp-sink 在数据落盘之前就确认，agent 随即删掉自己的缓冲；脏位图用不阻塞的方式发送，发不出去也照样清空 |
| OT-A02 | A0 | 部分修 | 脏位图只在内存（BTreeSet），内核的溢出区间也只在内存，agent 不处理信号 |
| OT-A03 | A0 | 部分修 | Windows 驱动默认不采集，要等 agent 启动后发 SET_VOLUME 才开 |
| OT-A04 | A0 | 部分修 | 所有 dm-cdp target 共用一个全局环，记录里没有卷标识，构造函数不拒绝第二个 target |
| DP-C11 | A1 | 部分修 | 两代实现的恢复、搬运、导出、合并、折叠都不校验数据校验和；合并后的段丢失哈希；位腐烂会带着有效的搬运哈希进入容灾端 |
| DP-C14 | A1 | 部分修 | 每个段一个文件描述符，默认不设保留期，同步点没有过期接口 |
| DP-C17 | A1 | 部分修 | shipd 和 cdp-sink 无认证；sink 按线路上给的长度分配内存，没有上限；远端空间不足时没有错误帧，本端无限静默重试；gues |
| OT-A14 | A2 | 部分修 | cdp-agent 测试几乎为零，内核版本声明与实测不符 |
| DP-C13 | A1 | 修错 | 文件中间一个损坏的批头被当作尾部，之后的内容被静默截掉 |
| OT-A06 | A1 | 修错 | cdp-agent 溢出或降级后没有重同步通路，副本永不收敛 |

**DP-C05（A0，部分修）**

- 还剩什么：合并和打洞路径在独占门下跳过被视图钉住的文件，正确。折叠进基础镜像的路径仍有竞态：读完钉住点就放门，之后先校验全部源段哈希（耗时长）、再写 folding 标记、再原地改基础镜像。这段时间新开的、恢复点落在被折叠范围内的视图不会被拒，之后读到更新的数据；基础镜像没有校验和，是静默错误。本次新增的源段校验把窗口拉长了。共享存储上 flock 不可靠时只剩 `.vfiles` 保护。
- 证据：`cdp/cdplog/libcdplog/src/compact.rs:128-146,952,961-974`
- 建议：写入 folding 标记之后在独占门下重读钉住点，有落在范围内的就撤销标记并放弃本轮。

**DP-C06（A0，部分修）**

- 还剩什么：默认模式每次确认前做了真同步，agent 的位图保留到确认。iolog 模式只同步临时日志，索引和位图在内存；sink 重启后以截断方式重开同名临时文件，已确认的数据最多丢一个轮转周期；位图帧只改内存就确认。compat 模式下 agent 把“写进 socket”当确认；不带 `--volume-dev` 时什么都没发就清空在途位图，原始缺陷在这条分支上原样保留。
- 证据：`cdp-agent/sink/src/sinks/iolog.rs:64-73,153-168`；`cdp-agent/agent/src/transport.rs:172-174`、`core.rs:618-622`
- 建议：iolog 模式确认前持久化索引和位图；compat 模式要么下线，要么实现真确认。

**OT-A02（A0，部分修）**

- 还剩什么：位图加了 CRC 和原子落盘，有 armed/boot_id 哨兵。“全盘”范围的计算受块设备大小问题影响（见 OT-A06）；`persist_bitmap` 失败只打警告。
- 证据：`cdp-agent/agent/src/core.rs:243-245,732-744`
- 建议：用 `BLKGETSIZE64` 取大小；位图落盘失败应上报并降级。

**OT-A03（A0，部分修）**

- 还剩什么：Windows 首次启用时打全卷缺口。Windows 驱动仍默认不采集，现在是每次开机全量重同步，并落到 OT-A06 的内存耗尽路径。Linux 的 dmsetup 映射不持久的问题没有处理，README 仍只有一句“自行做 initramfs hook”；重启后裸盘被直接挂载时，agent 以 0 退出，保护静默停止。
- 证据：`cdp-agent/windows-driver/cdpflt.c:156,350`；`cdp-agent/linux-km/README.md:133`
- 建议：Linux 提供持久化映射的安装步骤；裸盘被直接挂载时应报错并告警。

**OT-A04（A0，部分修）**

- 还剩什么：第二个 target 返回忙；sink 校验版本、卷标识、epoch。漏：首 8 字节不是线格式魔数的旧格式连接不做 HELLO 校验，直接接管会话并写入；未配置 `--volume-id` 时谁先连谁绑定；epoch 只在内存，旧 epoch 的连接会先踢掉健康会话然后才被拒；`cdp_dtr` 不清环，换盘后旧记录混入新流。Linux 多盘保护是靠禁止第二个 target 实现的，属于功能收缩。
- 证据：`cdp-agent/sink/src/session.rs:200-232,437-487`；`cdp-agent/linux-km/dm-cdp.c:413-416,457-464`
- 建议：旧格式连接也要校验或直接拒绝；强制配置卷标识；先校验 epoch 再接管。

**DP-C11（A1，部分修）**

- 还剩什么：视图读、合并和折叠前、导出、接收都加了校验。合并段缺 `.vhsh` 时校验函数返回成功，视图也直接跳过，修复前生成的合并段和 `.vhsh` 丢失的情况都按“无校验”通过。`verify_vhsh` 只校验列出的块，不核对是否覆盖了全部数据范围。`.vhsh` 是拷贝后从新文件回读生成的，拷贝出的错会被算进新哈希。
- 证据：`cdp/cdplog/libcdplog/src/checksum.rs:269-272,302-305`；`compact.rs:641`
- 建议：开了哈希的链上，合并段缺 `.vhsh` 应报错（旧段给一次性补建工具）；合并时哈希随数据从源记录带过去。

**DP-C14（A1，部分修）**

- 还剩什么：描述符加了上限 64 的 LRU，同步点过期接口已接。默认保留策略只在手工执行 `cdplog retention --default` 时使用；新建链仍写 `retention: None`，`max_segments` 默认 0，不显式配置的链照旧无限增长。ublkd 的定时合并默认开了，但没有策略时什么都不做。
- 证据：`cdp/cdplog/libcdplog/src/chain.rs:107`；`cdp/cdplog/cli/src/main.rs:488`
- 建议：创建链时写入默认策略，或给 `max_segments` 一个非零默认值。

**DP-C17（A1，部分修）**

- 还剩什么：帧长上限、错误帧、退避是实的。认证部分与处理说明不符：说明写“PSK HMAC-SHA256 挑战认证握手”，代码里随机数由发送端自己生成并放在 HELLO 里，接收端不发挑战也不记已用过的值，抓到一次 HELLO 就能一直重放；标签是 xxh3_128 算两遍，xxh3 不是密码学哈希；没配令牌时任何人可连；`--token` 走命令行，在进程列表可见；握手后的帧没有完整性保护。cdp-sink 完全没有认证（另见新建的 RV 条目）。
- 证据：`cdp/cdplog/shipd/src/proto.rs:126-176`、`peer.rs:102-106`、`main.rs:126`
- 建议：接收端发随机挑战，标签用 HMAC-SHA256 覆盖挑战和会话参数；未配置令牌时拒绝在非回环地址监听；或直接上 TLS。

**OT-A14（A2，部分修）**

- 还剩什么：新增测试是真断言，但 sink 自身只有 2 个，声明的 6 个里 4 个是重复编译的 bitmap 测试。内核模块头注释仍写支持 5.15–6.8；README 仍写默认 compat。
- 证据：`cdp-agent/linux-km/dm-cdp.c:38`；`cdp-agent/README.md:7`
- 建议：补 sink 的会话、接管、错误路径测试；改正注释和 README。

**DP-C13（A1，修错）**

- 还剩什么：原问题是文件中间的坏批头被当成尾部静默截掉。现在的修法是：停下位置之后只要有非零字节就报损坏，只读和可写打开都失败。它不区分“中间损坏”和“掉电时没写完的尾部”。写入管线允许 8 个批同时在途，掉电时前一批的头没落盘、后一批的数据已落盘是正常崩溃现场；单批的头和数据是一次多扇区写，也不保证原子。这些情况以前被截掉，现在链直接打不开。新测试只覆盖了“改坏已同步的批头”。
- 证据：`cdp/cdplog/libcdplog/src/batch.rs:282-289`；`pipe.rs:41`；`tests/campaign_c.rs:307`
- 建议：坏头之后向前扫描，只有找到序号更大的有效批头，或坏头位置落在已知持久水位之内，才报损坏；否则按撕裂尾部截断。补撕裂尾部的用例。

**OT-A06（A1，修错）**

- 还剩什么：回读补发的通路接上了，但 `build_volume_resync_msgs` 把所有脏区读出来放进一个数组再入队，全盘置脏时等于把整卷读进内存。这轮修复同时让全盘置脏成了常态（每次重启、非正常停止、WAL 坏尾、Windows 首次启用都会触发），结果是内存耗尽被杀、哨兵残留、再全盘置脏、再被杀。块设备大小用 `fs::metadata().len()` 取，对 Linux 块设备是 0；不带 `--volume-size` 时退回 1 TiB，读到 EOF 返回补零缓冲，会向 sink 发越过盘尾的零写，大于 1 TiB 的卷后半段不标脏。不带 `--volume-dev` 时原问题不变。
- 证据：`cdp-agent/agent/src/core.rs:537-589,732-744,778-790`
- 建议：按背压流式读发；用 `BLKGETSIZE64`；取不到大小就拒绝启动。

### 4.5 QEMU fork 与 aegis

本组 30 条，重新打开 12 条（修错 1 条）。

| 编号 | 级别 | 判定 | 原 issue 标题 |
|---|---|---|---|
| DP-G01 | A0 | 部分修 | changed-areas 忽略 from |
| DP-G02 | A0 | 部分修 | 对同一个变更点重复冻结，会在位图已清空之后覆盖 .cbt 文件 |
| DP-G04 | A0 | 部分修 | 快照回滚把旧磁盘文件连同旧位图换回来，快照代码里没有任何处理备份的逻辑，已有的变更点不会作废 |
| DP-G06 | A0 | 部分修 | 多盘 VM 每块盘各有一个暂停窗口，多盘备份不是同一时刻的 |
| DP-Q02 | A0 | 部分修 | 位图导入失败时文件留在原地；关机导出会跳过没有位图的节点 |
| DP-Q07 | A0 | 部分修 | memtier 后端的读错误或 UFFDIO_COPY 错误直接 exit(1) |
| DP-Q09 | A0 | 部分修 | xdesk 远程崩溃：错误的类型字节让长度计算下溢；无认证、默认监听所有网卡 |
| DP-G11 | A1 | 部分修 | 过期的导出引用会静默回退到活动盘；删除位图文件和判断文件是否存在是在 ferrovirt 所在节点上做的，而不是 VM 所在主机；快照副本只 |
| DP-G12 | A1 | 部分修 | 导出两端只在内存里记账：泄漏的 qemu-nbd 持有镜像锁；监听所有网卡、无 TLS |
| DP-G13 | A1 | 部分修 | 调用方都不传 -f：guest 可伪造 qcow2 头让宿主机工具按 qcow2 解析 raw 盘 |
| DP-Q15 | A1 | 部分修 | 构建按分支名取源码，不按提交；xdesk、memtier-SPDK、fulmar 是否编入取决于构建机上装了什么 |
| DP-G16 | A1 | 修错 | 离线导出只做一次没有超时的 recv；quit 之后 3 秒就杀掉守护进程；socket 放在 /tmp |

**DP-G01（A0，部分修）**

- 还剩什么：按 (from,to] 取链并做并集，缺失或代数不符返回 410。to 为空时读活动位图，与冻结没有互斥；每次这样的查询都对 guest 做一次 stop/cont。
- 证据：`ferrovirt/src/service/aegis_cbt.rs:712-791`；`lictor/lictor/vm/aegis_cbt.py:214-239`
- 建议：冻结和 changed-areas 加每 VM 互斥锁。

**DP-G02（A0，部分修）**

- 还剩什么：对已入库的切点幂等。但只查库：SDK 重试时首个请求可能还在跑（agent 超时 150 秒），库里查不到切点，于是再做一次 checkpoint，把同名 `.cbt` 覆盖成近空位图，这正是原始场景。lictor 对已存在的输出文件直接覆盖。
- 证据：`ferrovirt/src/service/aegis_cbt.rs:406-535`；`lictor/lictor/vm/aegis_cbt.py:345-354`
- 建议：每 VM 互斥；lictor 见到已存在且侧车匹配的输出文件直接返回。

**DP-G04（A0，部分修）**

- 还剩什么：回滚、迁移、扩容等路径加了推进代数，但推进排在动盘之后。回滚成功而更新当前快照失败、或 config.xml 写失败时不推进。`vm_migrate.rs` 里没有 CBT 相关代码，冷迁移和跨主机迁移未核。
- 证据：`ferrovirt/src/service/snapshot.rs:908`、`snapshot_migrate.rs:312`、`vm_update.rs:336-352,742`
- 建议：先推进代数再动盘。

**DP-G06（A0，部分修）**

- 还剩什么：单窗口内先全部导出再统一清零。但位图清零之后任何一步失败（第 2 块盘清零失败、cont 失败、agent 超时、入库前崩溃），ferrovirt 会删掉全部 `.cbt`，代数不变，已清零盘的变更永久丢失，备份静默漏块。
- 证据：`lictor/lictor/vm/aegis_cbt.py:343-374`；`ferrovirt/src/service/aegis.rs:412-414,470-472`
- 建议：只要可能已清零就不删文件，改为推进代数并返回 410。

**DP-Q02（A0，部分修）**

- 还剩什么：导入失败改名为 `.bad`，导出不存在的位图时删旧文件，头部加了校验。位图文件头仍没有代数或镜像标识；lictor 侧车只比路径、大小、格式，`cbt_epoch` 从不校验。关机后盘在同路径同大小被替换（离线回滚或还原）时，旧 `.cbt` 能通过校验被导入；lictor 的快照回滚没有清理 `.cbt`。副作用：位图忙或不一致时导出失败会删掉目标路径上已有的文件。
- 证据：`qemu-fulmar/block/monitor/bitmap-file.c:302-310,472-490,784-803`；`lictor/lictor/support/cbt.py:62-98`
- 建议：文件头或侧车加代数并在导入时校验；回滚时删 `.cbt`。

**DP-Q07（A0，部分修）**

- 还剩什么：换入失败不再 `exit(1)`，改为恢复标记、发事件、请求 io-error。遗留和新风险：(1) 失败区域的缺页被留着不处理，vCPU 可被信号打断，但主线程、iothread、vhost 等非 vCPU 线程触到这些页会永久阻塞；若阻塞的线程持有 BQL，`vm_stop` 执行不了，QEMU 变成无响应的挂死进程，QMP 也不响应，比原来退出后被 HA 拉起更难处理。(2) “后端满”现在同样请求 io-error：原来只是停止淘汰、无正确性影响，现在槽位用尽就暂停 VM，`cont` 后下一拍再次暂停。(3) TCG 下失败路径填零页后会被当作正常内容（生产是 KVM，影响低）。
- 证据：`qemu-fulmar/memtier/fault.c:134-155,247-286,464-481`；`memtier/worker.c:294-309,321-323,437`
- 建议：后端满只发事件不暂停；失败区域对非 vCPU 访问给出可返回的错误路径，或让 lictor 以 QMP 超时兜底判死。

**DP-Q09（A0，部分修）**

- 还剩什么：长度下溢导致的崩溃已修，默认绑回环地址。`hello_done` 只是握手顺序检查，不是认证；通道仍是明文。缓解靠默认回环地址和打包时 `--disable-xdesk`；一旦为远程客户端显式传 `addr=0.0.0.0`，就回到无认证状态。
- 证据：`qemu-fulmar/ui/xdesk.c:341,447-449,490,591`；`build-deb/debian/rules:103`
- 建议：启用远程访问前补认证和加密。

**DP-G11（A1，部分修）**

- 还剩什么：探测和删除发到 VM 所在主机，副本缺失返回 410。`decide_snapshot_export` 对无副本的离线切点只看“现在是否运行”：VM 开机跑过再关机，仍把活动盘当该切点导出。`.snap.qcow2` 没有释放接口，每次冻结留一份。
- 证据：`ferrovirt/src/service/aegis_cbt.rs:156-195,323-331`
- 建议：记录切点之后 VM 是否开过机；提供副本释放接口。

**DP-G12（A1，部分修）**

- 还剩什么：加了票据表、导出注册表、拒绝通配地址。TLS 没做，只是拒绝 `nbdssl`；实际是管理 IP 上的明文无认证 NBD，导出名即票据。清扫时停止导出失败也删库行，qemu-nbd 泄漏到 agent 重启；agent 重启会杀掉全部仍有效的导出，库里票据还在。说明写的 `aegis_ticket` 表不在 `ferrovirt-schema.sql` 里，只靠 schema_fix 建。
- 证据：`ferrovirt/src/service/aegis_cbt.rs:1098-1099`、`schema_fix.rs:90`；`hyper-agent/hyper_agent/support/nbd_export.py:139-163`
- 建议：NBD 上 TLS 或至少走本机 Unix socket 转发；停止失败时保留库行以便重试。

**DP-G13（A1，部分修）**

- 还剩什么：`Aegis_OpenLocalEx` 强制指定格式，`aegis-img` 强制 `-f`。`Aegis_OpenLocal` 和走它的 `Aegis_OpenLocalWithBitmap`（增量路径）仍按扩展名决定格式，无扩展名一律当 raw；qcow2 文件没有 `.qcow2` 后缀时会按 raw 读出容器字节。
- 证据：`aegis-sdk/src/local.c:438-443,458`
- 建议：旧接口改为必须显式给格式，或内部调用带格式的新接口。

**DP-Q15（A1，部分修）**

- 还剩什么：配置项写死、构建时记录完整提交号。取源仍按分支克隆或用本地目录的 HEAD，提交号是事后记录而不是事前锁定。不带参数运行时优先找同级的 `qemu` 目录，在本工作区那是 memtier-heat 分支而不是 fulmar-blockdrv。
- 证据：`build-deb/build_deb.sh:43-52,152-162`
- 建议：按 tag 或清单文件钉提交；去掉对同级目录的隐式回退。

**DP-G16（A1，修错）**

- 还剩什么：NBD 超时加上了，socket 放进 0700 目录。但 `aegis_nbd_wait_cmd` 超时后直接返回错误，命令仍挂在 libnbd 里，句柄继续可用。迟到的应答会在下一次轮询时被处理，包括关闭句柄时的那次。后果：`Aegis_ReadBytes` 的调用方缓冲区被写入（可能已释放）；`aegis_collect_allocated` 和 `Aegis_BlockStatus` 的回调拿到的是已返回函数的栈上结构；`zero_by_write` 超时后立刻释放了仍在发送的缓冲区。触发条件是任一命令超过 120 秒后句柄再被轮询一次。
- 证据：`aegis-sdk/src/io.c:73-123,151-166,263`；`aegis-sdk/src/query.c:91`
- 建议：超时即把句柄标记为坏并拒绝后续操作；关闭时不再轮询，直接关 socket 后 `nbd_close`。

### 4.6 kestrel 与存储外围工具

本组 30 条，重新打开 9 条（修错 2 条）。

| 编号 | 级别 | 判定 | 原 issue 标题 |
|---|---|---|---|
| OT-U02 | A0 | 部分修 | snapshot-helper 用启动前后 /dev/ublkb 的差集取第一个来认设备 |
| OT-S04 | A1 | 部分修 | 服务端时钟前跳会不可逆地删历史 |
| OT-U09 | A1 | 部分修 | 根节点全量 cp 不 fsync，直接写最终文件名，失败不清理已建的节点；成功后 ferrovirt 立即改库指向目的盘 |
| OT-S27 | A2 | 部分修 | kestrel 三种 SDK 行为不一致，C 的字符串截断可致断连重发 |
| OT-S28 | A2 | 部分修 | kestrel 测试没有失败路径，接入代码 K0–K4 无自动化测试记录 |
| OT-U13 | A2 | 部分修 | memtier 段靠 memmem 加试解析来定位，版本号写死为 1 |
| OT-U19 | A2 | 部分修 | 外围工具测试缺口：blockdiff、snapmig 无测试，selftest 未接流水线 |
| OT-S01 | A0 | 修错 | 数据目录 /var/lib/kestrel 在系统卷上，没有总量上限、对象数上限和剩余空间检查 |
| OT-U08 | A1 | 修错 | hyper-agent 7200 秒超时只杀 snapmig 进程，它的子进程（cp、blockdiff）继续往目的盘写 |

**OT-U02（A0，部分修）**

- 还剩什么：新版 petrel-ublk 在设备启动成功后原子写设备文件，petrel_chain 读自己的文件并加锁，主路径正确。漏：旧版二进制的回退分支仍是“差集取第一个”；`memtier_backing.py` 仍用差集取第一个、不拿锁，本轮未改。链迁移与分层 VM 启动并发时，它可能把迁移卷认成换出后端，随后 QEMU 把换出页写到别的卷上。
- 证据：`hyper-agent/hyper_agent/support/petrel_chain.py:117-157`；`hyper-agent/hyper_agent/support/memtier_backing.py:72-93`
- 建议：memtier_backing 也改用 `--dev-file`；回退分支直接报错。

**OT-S04（A1，部分修）**

- 还剩什么：只防运行中的时钟前跳。`Store::open` 把上次周期时间设为开机时的当前时间，RTC 偏未来开机时首次周期看不到跳变，过期删除照做，这正是原始发现的主场景。单元只加了 `time-sync.target` 的依赖，没有启用等待同步的服务时该 target 不代表时间已同步。新行为：时钟回拨后整个周期处理直接返回，失联、退役、过期、事件清理全部停摆，直到墙钟追上。
- 证据：`kestrel/crates/kestrel-store/src/engine.rs:943,1663-1696`
- 建议：打开时拿注册表里最大的最后数据时间与当前时间对比；回拨分支只跳过过期删除，不跳过整个周期。

**OT-U09（A1，部分修）**

- 还剩什么：临时文件、fsync、原子改名、目录 fsync、异常和校验失败回滚都做了。被 SIGKILL（即 hyper-agent 的超时路径，见 OT-U08）时不清理；ferrovirt 在线路径仍传 `verify:false`。行为变化：预检“目标已存在即失败”，以前是覆盖。
- 证据：`xvirt-snapmig/xvirt-snapmig:133-136,149-169,185-195`；`ferrovirt/src/service/snapshot_migrate.rs:934`
- 建议：启动时清理上次残留的临时文件；在线路径开启校验或说明不开的理由。

**OT-S27（A2，部分修）**

- 还剩什么：C SDK 的字符串截断改为按 UTF-8 边界，Python 的槽位复用已做。C SDK“一行一帧、失联时限固定为 0”没有动。
- 证据：`kestrel/sdk/c/kestrel.c:157`
- 建议：补齐 C SDK 的批量帧和失联时限。

**OT-S28（A2，部分修）**

- 还剩什么：新增了写缓冲满、封存 panic、注册表损坏、时钟跳变等失败路径单测，断言是真实行为。接入代码 K0–K4 仍只有一个端到端脚本，没有流水线记录。
- 证据：`kestrel/tests/sdk_python_e2e.sh`
- 建议：把接入代码的测试接进流水线。

**OT-U13（A2，部分修）**

- 还剩什么：版本不符现在会终止。仍靠 `memmem` 定位；版本号对上但体解析失败（格式变化未升版本、块页数对不上）时仍静默不打标志。此时 `--info` 报未分层，lictor 传 `--memtier=none` 也能通过，OT-U03 的场景重现。
- 证据：`snapshot-helper/src/memtier.c:58-60,140-161`
- 建议：头部匹配后任何解析失败都终止。

**OT-U19（A2，部分修）**

- 还剩什么：测试文件已加，selftest 覆盖跨段 CONTINUE 和坏索引。打包脚本只 `make snapshot-helper`，三套测试都没接进流水线。blockdiff 多数用例 mock 了 FIEMAP，不验证真实文件系统行为。
- 证据：`xvirt/build-deb-xvirt/build-xvirt-debs.sh:194`
- 建议：流水线里跑 `make check` 和两套 Python 测试；补真实文件系统上的用例。

**OT-S01（A0，修错）**

- 还剩什么：对象数、目录字节、剩余空间三个上限都实现并接线，原问题本身消除。但淘汰循环的条件是“超出自身上限，或卷的剩余空间不足”。剩余空间不足如果是别的进程造成的（数据库、日志），kestrel 删自己的数据救不回来，循环会一直删到没有窗口可删，再删今天以外的事件日志；淘汰函数连各层最后一个、正在写的窗口也删。数据目录仍在系统卷上，这个场景是现实的。淘汰顺序按结束时间最早跨层选，先删的是保留期最长、体积最小的聚合层。受限期间每次写入都递归遍历整个数据目录。
- 证据：`kestrel/crates/kestrel-store/src/engine.rs:981-1003,1324`；`seg.rs:937-973`
- 建议：剩余空间不足时只拒写不淘汰（或只淘汰到自身预算的某个比例）；淘汰按层的优先级；目录占用改增量记账。

**OT-U08（A1，修错）**

- 还剩什么：hyper-agent 以新会话启动 snapmig，超时后对它的进程组发 SIGKILL。但 snapmig 启动 cp 和 blockdiff 时也各自新建会话，它们不在那个进程组里，杀不到，原问题“子进程继续往目的盘写”仍成立，只是写的是临时文件。SIGKILL 不可捕获，snapmig 的回滚不执行，已落位的目的文件和临时文件都残留；下次重试报“目标已存在”，要人工清理。`--verify` 的全量校验仍和拷贝共用同一个时限。
- 证据：`hyper-agent/hyper_agent/controller/vm.py:262-292`；`xvirt-snapmig/xvirt-snapmig:46-53,133-136,185-195`
- 建议：snapmig 的子进程不要新建会话；或 hyper-agent 先发 SIGTERM（snapmig 有处理器，会杀子进程并回滚），等几秒再 SIGKILL。

### 4.7 xvirt-client 与 xvirt-tools

本组 21 条，重新打开 3 条（修错 0 条）。

| 编号 | 级别 | 判定 | 原 issue 标题 |
|---|---|---|---|
| OT-T05 | A1 | 部分修 | os.shutdown 和 os.reboot 先回 ok:true，再在 goroutine 里执行并丢弃错误 |
| OT-T07 | A1 | 部分修 | xvirt-tools 自升级不校验介质，无签名或哈希，允许降级 |
| OT-C23 | A2 | 部分修 | center 的对话框先关再提交 |

**OT-T05（A1，部分修）**

- 还剩什么：Windows 关机已实现。但只同步检查关机命令是否存在，实际执行仍在后台，失败只写日志，仍回 `ok:true`。命令存在但执行失败时（systemd inhibitor 或 polkit 拒绝、`shutdown.exe` 返回错误、容器化 guest），ferrovirt 收到成功就不走 ACPI 兜底，“关闭客户机”任务成功而 VM 不关。新增测试只验证了“命令不存在”分支。
- 证据：`xvirt-tools/internal/handlers/sys/sys.go:86-97`；`ferrovirt/src/service/write.rs:211-216`
- 建议：同步执行关机命令并把退出码带回；或由 ferrovirt 在若干秒后核对电源状态，未关则补发 ACPI。

**OT-T07（A1，部分修）**

- 还剩什么：Linux 的来源限制有效，降级检查已加。仍没有签名：校验清单不存在时直接放行，存在时也只是介质自证，且只要求覆盖安装脚本、不要求覆盖二进制。Windows 只判断驱动器类型是光驱，普通用户挂 ISO 得到的虚拟光驱也是这个类型；宿主没挂真盘或真盘盘符排在后面时，原始发现的提权路径仍成立，脚本仍以 SYSTEM 身份执行。当前版本不是 SemVer 时降级检查只比较“不相等”。
- 证据：`xvirt-tools/internal/platform/toolsmedia.go:34-43`、`toolsmedia_windows.go:41-52`；`internal/handlers/tools/tools.go:206-209`
- 建议：对清单做离线签名（公钥编进二进制）并强制要求清单存在；Windows 侧核对卷标、卷序列号或总线类型来排除虚拟光驱。

**OT-C23（A2，部分修）**

- 还剩什么：重命名、备注、VM 编辑、克隆、删除改用出错留在对话框内的共用组件。添加主机到数据中心或集群的向导（含用户输入的主机口令）、新建集群、新建数据中心、创建快照、迁移仍是先关再提交。`runTask` 的 catch 吞掉错误，调用方无法据此保留对话框。
- 证据：`xvirt-client/src/components/management/Console.jsx:352-354,980,987,1032,1039,1048,1057`
- 建议：让 `runTask` 上抛提交阶段的错误，对话框等成功后再关。

### 4.8 打包与测试套件

本组 14 条，重新打开 5 条（修错 0 条）。

| 编号 | 级别 | 判定 | 原 issue 标题 |
|---|---|---|---|
| OT-K01 | A0 | 部分修 | 主机关机或重启等于给所有 VM 断电 |
| OT-K18 | A2 | 部分修 | 仓内 Jenkinsfile 与构建脚本脱节 |
| OT-K23 | A2 | 部分修 | phase_storage_pool 定位新分区的方式脆弱 |
| OT-E06 | A1 | 部分修 | 跳过即绿：整轮只看 failed，108 处 Skip 无预期清单 |
| OT-E07 | A1 | 部分修 | 用例超时设置不生效；清理只在整轮结束时做，注入类用例失败后故障一直留到轮末 |

**OT-K01（A0，部分修）**

- 还剩什么：新增关机单元，停止顺序为关机单元 → VM scope → fulmard/挂载，方向正确。漏：(1) `adopt_running` 收养的 scope 和升级前已在运行的 VM 没有排序属性，关机时与关机单元并行停止，QEMU 直接收 SIGTERM；(2) 并发上限 16，每批最长 90 秒，而停止超时是 150 秒，超过 16 台 VM 时第二批拿不到完整的优雅窗口；(3) lictor 调用失败后再走直连 QMP 再等 90 秒，合计约 190 秒超过 150；(4) 从未在真实关机和 fulmar 存储上验证，Stage 67 只做属性字符串检查和一次手动调用，测试 VM 是不响应 ACPI 的空盘。与 conciliumd 没有排序关系，关机期间 HA 是否把被关停的 VM 当故障，未核。
- 证据：`xvirt/build-deb-xvirt/assets/xvirt-vm-shutdown.service`；`lictor/lictor/support/placement.py:131-155,383-413`；`lictor/lictor/vm/host_shutdown.py:240-252,302`
- 建议：`adopt_running` 加排序属性，升级后对存量 scope 补设；按 VM 数量放大停止超时或提高并发；在带 fulmar 存储的主机上做一次真实关机验证。

**OT-K18（A2，部分修）**

- 还剩什么：Jenkinsfile 的检出已补齐、签名指纹已钉。但所有仓仍取分支头（lycan 取 master），没有钉提交。
- 证据：`build-deb/ci/Jenkinsfile.deb-xvirt:15,22-39`
- 建议：按 tag 或清单文件钉提交。

**OT-K23（A2，部分修）**

- 还剩什么：加了数字分区号和块设备校验。仍取“最后一个名为 xvirt-ds 的分区”：旧 xvirt-ds 分区号大于新建分区、其文件系统标签不是 xvirt-ds、且 `storage-pool.conf` 丢失时，`mkfs.xfs -f` 仍会落在旧分区上。
- 证据：`xvirt/build-deb-xvirt/assets/xvirt-init`（`phase_storage_pool`）
- 建议：比较 `sgdisk` 前后的分区表取新增项，或 mkfs 前用 `blkid` 确认目标无文件系统。

**OT-E06（A1，部分修）**

- 还剩什么：依赖失败记为 blocked 并判失败，零通过判失败。但跳过仍然是绿，没有预期跳过清单。实证：Cairn 上 TRUN-01M8HNC84BF5DJSSAZY2NC40E3 中 fulmar 阶段 6 条全部跳过（1 条因无构建环境，5 条级联），整轮仍判通过。
- 证据：`xvirt-autotest/autotest/framework/runner.py`
- 建议：加预期跳过清单，清单外的跳过判失败。

**OT-E07（A1，部分修）**

- 还剩什么：加了用例超时守卫和按用例的清理，注入类用例已改用按用例清理。但超时守卫在非主线程直接放行；Web 服务发起的运行在后台线程，超时仍不执行。清理函数本身也没有超时。
- 证据：`xvirt-autotest/autotest/framework/runner.py`（`_case_timeout_guard`）；`autotest/service/runs.py`
- 建议：超时改用子进程或线程 + 事件的方式，不依赖主线程信号；清理加超时。

## 5. 新建的 49 条

这些是修复引入的问题，或修复后留下的、原 issue 没有覆盖的残留。已在 Cairn 建为 `risk`，标题前缀 `[RV-xx]`。已经写进第 4 节重开评论里的问题不在这里重复建（例如 memtier 后端满即暂停 VM 记在 DP-Q07 下，snapmig 残留目的文件记在 OT-U08 下）。

级别分布：high 6 条，medium 30 条，low 13 条。

| 编号 | 级别 | 组件 | 标题 | 关联的原 issue |
|---|---|---|---|---|
| RV-01 | medium | ferrovirt | 请求过期判断依赖两台机器的墙钟，agent 只容忍 5 秒偏差 | CTL-F01 |
| RV-02 | medium | ferrovirt | 任务对象锁从只记录变成强制互斥，冲突直接拒绝、不排队 | CTL-F03、CTL-F08 |
| RV-03 | medium | ferrovirt | 未完结的迁移日志没有人工处置入口 | SYS-07、SYS-08、SYS-09 |
| RV-04 | medium | ferrovirt | 取消任务的读和写不是原子的，可能把已完成的任务覆盖成取消中 | EVO-03 |
| RV-05 | medium | ferrovirt | 迁移收尾超时后中止目的端再恢复源端，存在目的端已短暂运行的窗口 | SYS-07、SYS-08 |
| RV-06 | low | ferrovirt | 非 HA 集群也会被 concilium 故障挡住迁移 | SYS-04 |
| RV-07 | low | ferrovirt | ferrovirt 修复带来的三处小问题 | SYS-06、EVO-04、SYS-21 |
| RV-08 | medium | lictor | lictor 发起的关机不再发 shutoff 事件 | CTL-L05 |
| RV-09 | medium | lictor | 用户暂停的 VM 做带内存快照后可能无法恢复 | CTL-L07 |
| RV-10 | low | hyper-agent | create_vm 失败后重试可能被自己的预检永久挡住 | CTL-A01 |
| RV-11 | low | lictor | 收包循环出错后空转；hyper-agent 删掉了仍在用模块的测试 | CTL-L09、EVO-10 |
| RV-12 | medium | lictor | 两处修复后的残留：存储迁移单个作业超时不取消；快照迁移应答超时后不取消 | CTL-L01、CTL-L04、SYS-09 |
| RV-13 | high | concilium | 2 节点集群任一方离线，另一方失去法定人数并强停自己的 HA VM | CTL-K01、SYS-15 |
| RV-14 | medium | concilium | conciliumd 短暂离线会导致本机 VM 被停并迁走 | SYS-02、SYS-03 |
| RV-15 | medium | concilium | 成员通信的 HMAC 没有重放保护 | SYS-34 |
| RV-16 | medium | concilium | 状态合并在版本号相同时用墙钟决定谁赢 | SYS-05 |
| RV-17 | medium | lycan | 安装器探盘失败的分支是放行方向 | OT-I01、OT-I02、OT-I07 |
| RV-18 | low | concilium | concilium 修复带来的两处小问题 | SYS-01、SYS-02 |
| RV-19 | low | lycan | 安装链修复后的残留 | OT-I13、OT-I14、OT-I05、OT-I06 |
| RV-20 | high | cdp-agent | cdp-sink 没有认证也没有线路校验和 | DP-C17、OT-A04、OT-A08 |
| RV-21 | high | cdp-agent | sink 结束会话后不关连接，agent 的写没有超时，永久阻塞不重连 | OT-A08 |
| RV-22 | high | cdp-agent | agent 与 sink 之间两种静默丢写 | OT-A01、OT-A05 |
| RV-23 | medium | cdp | recorder 改用单调锚定时钟后，与 QEMU 的墙钟时间戳可能永久偏离 | DP-C03 |
| RV-24 | medium | cdp | recorder 收到 SIGTERM 收尾时丢弃排队写后照常封存日志组 | DP-C15 |
| RV-25 | medium | cdp-agent | 运行期 WAL 读错误只打日志并每 10 毫秒重试，agent 卡死到重启 | OT-A01 |
| RV-26 | low | cdp | CDP 修复带来的三处小问题 | DP-C02、DP-C11、DP-C04、DP-C10 |
| RV-27 | medium | qemu | CDP 写路径嵌套取图读锁，极窄窗口下主循环永久等待 | DP-C04 |
| RV-28 | medium | qemu | CDP 背压等待被削到最多 50 毫秒，之后降级为只记元数据 | DP-Q11 |
| RV-29 | medium | lictor | 并发 live_checkpoint 时后者在 VM 运行中做 reflink 和导出 | DP-G05、DP-G06 |
| RV-30 | medium | qemu | CDP 所有盘共用一把全局锁做数据拷贝 | DP-Q03 |
| RV-31 | medium | qemu | 开着热度迁移能力做 savevm 时重复取 BQL，触发断言失败 | DP-Q12 |
| RV-32 | medium | qemu | 迁移取消或失败时热度监控线程可能读到已释放的位图（原有问题） | DP-Q12 |
| RV-33 | low | aegis-tools | aegis 与位图修复带来的小问题 | DP-G08、DP-Q02、OT-U18 |
| RV-34 | medium | kestrel | 旧段损坏会堵住所有封存 | OT-S11 |
| RV-35 | medium | kestrel | 事件日志遇第一条坏记录就截断其后全部内容 | OT-S13、OT-S12 |
| RV-36 | medium | kestrel | 刷盘出错时直接丢行而不是留着重试 | OT-S02 |
| RV-37 | low | snapshot-helper | snapshot-helper 与 kestrel 修复带来的小问题 | OT-U01、OT-U13、OT-S08 |
| RV-38 | medium | xvirt-tools | 解冻扫描会解掉别人的冻结 | OT-T01 |
| RV-39 | medium | xvirt-tools | 会话断开即解冻，宿主侧只打警告，快照仍标成静默一致 | OT-T01、OT-T13 |
| RV-40 | low | xvirt-tools | 写 SSH 公钥的残留：硬链接和 FIFO | OT-T06 |
| RV-41 | low | xvirt-client | 前端修复带来的小问题 | OT-C03、OT-C09、OT-C11 |
| RV-42 | high | xvirt-autotest | Stage 66–68 新用例里至少 9 处检查恒真，1 处走不到被测逻辑 | OT-E08、OT-K03、CTL-A01 |
| RV-43 | high | xvirt-autotest | 回归缺少客户机内数据校验、HA 故障注入和真实主机关机 | OT-E08、OT-E09、OT-E10 |
| RV-44 | medium | xvirt-autotest | 两条用例改了场景，CBT 那条绕开了“冻结后首次开机前的离线写入” | DP-G03 |
| RV-45 | medium | ferrostack | 架构门禁基线下降里有相当部分是改写法绕过正则 | — |
| RV-46 | medium | ferrostack | 架构门禁在仓没检出或根目录指错时空跑通过 | — |
| RV-47 | medium | xvirt | 手工停止或重启关机单元会关停本机所有 VM | OT-K01 |
| RV-48 | low | xvirt | 打包修复带来的小问题 | SYS-39、OT-K07、OT-K01 |
| RV-49 | low | ferrostack | Cairn 处理说明与事实不符的几处 | — |

### 5.1 各条说明

**RV-01（medium，ferrovirt）请求过期判断依赖两台机器的墙钟，agent 只容忍 5 秒偏差**

- 说明：ferrovirt 在请求里带 `deadline_ms`，agent 按自己的墙钟判断是否过期。agent 时钟快过“超时 + 5 秒”时，6 至 15 秒的短调用（状态探测、编辑前核验、对账）全部被当成过期拒绝，连带迁移转人工、编辑被拒；agent 时钟慢则过期保护失效。
- 证据：`ferrovirt/src/zmq.rs:128-133`；`hyper-agent/hyper_agent/operation_server.py:267-292`
- 可信度：已读

**RV-02（medium，ferrovirt）任务对象锁从只记录变成强制互斥，冲突直接拒绝、不排队**

- 说明：所有 VM 任务都对主机持共享锁，与主机排他任务（bond、SR-IOV、资源规划、concilium 主机操作）互相拒绝。开机自启撞上忙状态记为失败、不重试，之后照样写 `last_boot_id`。叠加 CTL-F03 的卡任务，会让那台 VM 的所有操作都被拒。`LockMode` 的注释还写着“未做强制”。
- 证据：`ferrovirt/src/service/task_manager.rs:394-417`；`task_objects.rs:44-58`
- 可信度：已读

**RV-03（medium，ferrovirt）未完结的迁移日志没有人工处置入口**

- 说明：迁移日志标成 `NEEDS_MANUAL` 或卡在 `CLEANING_SOURCE` 后，`ensure_no_blocking_migration` 永久拒绝该 VM 的在线迁移和存储迁移。全仓没有处置接口，只能改库。
- 证据：`ferrovirt/src/service/vm_migrate_journal.rs`
- 可信度：已读

**RV-04（medium，ferrovirt）取消任务的读和写不是原子的，可能把已完成的任务覆盖成取消中**

- 说明：`cancel_task` 读到 running 后任务恰好完成，再写 canceling 会覆盖终态（整行读改写）。任务永久停在 canceling，并一直占着对象锁。
- 证据：`ferrovirt/src/service/task_manager.rs:337-377`
- 可信度：已读

**RV-05（medium，ferrovirt）迁移收尾超时后中止目的端再恢复源端，存在目的端已短暂运行的窗口**

- 说明：`migrate_finish` 超时时 agent 端的 cont 可能还在执行。探测到目的端暂停后去中止，中间目的端若短暂运行并写了共享盘，再恢复源端会用旧内存跑新盘。窗口窄，但后果是数据损坏。另外进程在 `migrate_out` 成功后、收尾前退出时，两端都暂停，恢复落到“状态不明”转人工，VM 停机等人。
- 证据：`ferrovirt/src/service/vm_migrate.rs:736-822`；`vm_migrate_journal.rs:674-702`
- 可信度：已读

**RV-06（low，ferrovirt）非 HA 集群也会被 concilium 故障挡住迁移**

- 说明：`concilium_check_and_begin` 的出错分支不看 `ha_enabled`。另外 `agent_on` 对失败操作一律返回 Err，各处“返回成功但内容非成功”的分支实际走不到，包括按 `ha_enabled` 区分的逻辑。
- 证据：`ferrovirt/src/service/vm_migrate_journal.rs:407-434`
- 可信度：已读

**RV-07（low，ferrovirt）ferrovirt 修复带来的三处小问题**

- 说明：(1) 跨主机 running 事件的旧主机探测最长 6 秒，在单线程 `forward_loop` 里同步执行，期间所有主机的事件排队（`event.rs:163-176`）。(2) `EditUndo::restore_all` 是多条独立语句而不是事务，中途出错会留下半恢复状态（`vm_edit_undo.rs:202-232`）。(3) 快照删除循环里的数据库错误直接返回，已标 DELETING 的行不恢复，不重启就一直挡住该 VM 的后续快照（`snapshot.rs:1023,1035,1068-1074`）。
- 证据：见正文
- 可信度：已读

**RV-08（medium，lictor）lictor 发起的关机不再发 shutoff 事件**

- 说明：`_finalize_poweroff_cleanup` 先递增代数再 detach，关闭回调随后判为过期，而发事件的代码只在回调里。poweroff 自己不发。ferrovirt 直接下发的关机靠调用结果落库，不受影响；concilium 发起的 stop 只能等 ferrovirt 周期对账。旧代码这条路径会发事件。
- 证据：`lictor/lictor/vm/guest.py:796-825`；`lictor/lictor/monitor/manager.py:591-599`
- 可信度：已读

**RV-09（medium，lictor）用户暂停的 VM 做带内存快照后可能无法恢复**

- 说明：暂停状态的 VM 快照结束不 cont，按 QEMU 行为此时运行态是 postmigrate。新的 `resume_vm` 只放行 paused、io-error、watchdog、debug，会以冲突拒绝；此时也没有迁移标记可走 `migrate_resume_source`。结果是界面显示“暂停”但只能断电。
- 证据：`lictor/lictor/vm/snapshot.py:1218-1221`；`lictor/lictor/vm/guest.py:729-735`
- 可信度：推断，需真机确认

**RV-10（low，hyper-agent）create_vm 失败后重试可能被自己的预检永久挡住**

- 说明：memtier 侧车写失败时只回滚盘，config.xml 已写下；`create_img` 失败留下的半截文件也不在回滚清单里。ferrovirt 失败后没有调 delete_vm，重试会报“目标已存在”。
- 证据：`hyper-agent/hyper_agent/vm/guest.py:286-292`
- 可信度：已读

**RV-11（low，lictor）收包循环出错后空转；hyper-agent 删掉了仍在用模块的测试**

- 说明：(1) lictor 和 hyper-agent 的 `recv_multipart` 异常后直接 continue，socket 持续出错时会空转刷日志；参数非对象时的回包在 try 之外（`lictor/lictor/operation_server.py:423-432`）。(2) hyper-agent 删掉了 `tests/test_event_waiter.py`，但 `monitor/event_waiter.py` 还在用。
- 证据：见正文
- 可信度：已读

**RV-12（medium，lictor）两处修复后的残留：存储迁移单个作业超时不取消；快照迁移应答超时后不取消**

- 说明：(1) `storage_mirror_complete_all` 中某个作业等事件超时会被记为失败，但它本身没被取消，之后可能自行切盘，而 ferrovirt 已按“未切换”处理（`lictor/lictor/vm/storage_migration.py:402-421`）。(2) 内存快照的 `migrate_started` 在 QMP 应答之后才置位，应答超时但迁移实际已开始时不会取消，VM 之后可能停在 postmigrate（`lictor/lictor/vm/snapshot.py:1083-1092`）。
- 证据：见正文
- 可信度：已读

**RV-13（high，concilium）2 节点集群任一方离线，另一方失去法定人数并强停自己的 HA VM**

- 说明：仲裁改成按静态节点数计票后，无计票仲裁时总数 2、多数 2。对端宕机、或对端 conciliumd 重启（发 bye 后立即判离线），存活方立刻失去法定人数并自我隔离。`reconcile_cluster` 逐台重启，2 节点集群每次成员或配置变更都会触发；1→2 扩容时种子节点在第二台应用完成前也无法定人数。这是静态计票的直接后果，需要决定 2 节点是否要特殊模式或强制配见证。
- 证据：`concilium/src/core/quorum.c:13-40`；`concilium/src/daemon/membership.c:589`
- 可信度：已读（条件判断已复核）

**RV-14（medium，concilium）conciliumd 短暂离线会导致本机 VM 被停并迁走**

- 说明：conciliumd 重启或崩溃（3 秒后重启）期间，若主节点监控周期恰好命中，会把资源指派给别的节点。本节点回来后看到“指派给别人且 run_node 是自己”就本地停 VM。bye 没有宽限期。配了 IPMI 时若本节点仍离线，会被整机断电。
- 证据：`concilium/src/daemon/monitor.c:406-410`
- 可信度：已读

**RV-15（medium，concilium）成员通信的 HMAC 没有重放保护**

- 说明：HMAC 不含时间戳或序号。重放旧帧可让已死节点显示在线，并清掉它的已隔离标记。
- 证据：`concilium/src/daemon/membership.c:500-543,606-610`
- 可信度：已读

**RV-16（medium，concilium）状态合并在版本号相同时用墙钟决定谁赢**

- 说明：CIB 合并时版本号相同就比较 `updated_ms`，节点间时钟偏差决定谁的并发写入被丢弃。成员层本身已全用单调时钟。
- 证据：`concilium/src/core/cib.c`（`cc_cib_replica_apply`）
- 可信度：已读

**RV-17（medium，lycan）安装器探盘失败的分支是放行方向**

- 说明：(1) lsblk 树查询失败或 8 秒超时被吞，此时所有盘没有分区和文件系统信息，除魔数命中外都判为空盘（`hwprobe.py:447-448`）。(2) 魔数读失败返回空串，同样判为不是 petrel/fulmar 盘（`hwprobe.py:102-103`）。(3) `_run_early_hooks` 和 `_partition_disk` 在探盘结果为空时跳过目标盘校验（`steps/install.py:399,431`）。(4) 无签名的裸盘用户（例如裸设备直通）仍判为空盘。
- 证据：`lycan/lycan/hwprobe.py`；`lycan/lycan/steps/install.py`
- 可信度：已读

**RV-18（low，concilium）concilium 修复带来的两处小问题**

- 说明：(1) 升级窗口：旧 drop-in 残留 `--bootstrap` 的种子节点，升级后首次以真实法定人数进入活跃之前 formed_once 尚未落盘，此时若隔离启动仍会单节点成形。(2) 新成员的 IPMI 口令不随成员通信传播，经通信学到新成员的节点对该成员的断电会失败并阻断接管，直到 hyper-agent 下发完整配置（方向是失败即阻断）。
- 证据：`concilium/src/daemon/membership.c:768-786,839-861`
- 可信度：已读

**RV-19（low，lycan）安装链修复后的残留**

- 说明：(1) 本机无 keyring 时用 bundle 自带的 keyring 验 bundle（`lycan/lycan/steps/install.py:1403`）；`setup.sh` 在验签前执行（`:1394`）。(2) xvirt-init 的网桥阶段 br-ex 没起来仍返回 0（`xvirt/build-deb-xvirt/assets/xvirt-init:146-148`）。(3) 应答文件里的固定 root 口令仍在。(4) 同型号同序列号判多路径会误拒多 namespace 的 NVMe（方向是拒绝）。
- 证据：见正文
- 可信度：已读

**RV-20（high，cdp-agent）cdp-sink 没有认证也没有线路校验和**

- 说明：能连到端口的人用正确的卷标识加更大的 epoch 就能接管会话、写任意数据；发一次 `epoch = u64::MAX` 能让合法 agent 一直被拒，直到 sink 重启。握手前线程数无上限。写入 offset 不校验目标大小。
- 证据：`cdp-agent/sink/src/session.rs:200-298`；`cdp-agent/sink/src/sinks/apply.rs:104-106`；`sink/src/main.rs:117`
- 可信度：已读

**RV-21（high，cdp-agent）sink 结束会话后不关连接，agent 的写没有超时，永久阻塞不重连**

- 说明：接管用的 socket 副本在会话结束时不清理。sink 因写盘错误、空间不足、超时结束会话后，连接不关；agent 的 `write_all` 没有超时，窗口填满后永久阻塞，不重连。agent 还把 HELLO_ACK 超时当成功。
- 证据：`cdp-agent/sink/src/session.rs:194,232,241-257`；`cdp-agent/agent/src/transport.rs:149-171`
- 可信度：已读

**RV-22（high，cdp-agent）agent 与 sink 之间两种静默丢写**

- 说明：(1) 重连后位图或回读帧用更大的序号，可能先于未发完的 WAL 到达；sink 丢弃低序号帧却用高序号回确认，agent 据此回收从未应用的 WAL。(2) spool 目录丢失或 guest 快照回滚后，序号从 1 开始而 epoch 不变（agent 的 epoch 是静态默认值，实际不会推进）；agent 对 sink 带回的旧 `last_seq` 取最大值，新记录直接被当作已确认。
- 证据：`cdp-agent/agent/src/core.rs:221-223`、`transport.rs:143-146`；`cdp-agent/sink/src/session.rs:357`
- 可信度：已读

**RV-23（medium，cdp）recorder 改用单调锚定时钟后，与 QEMU 的墙钟时间戳可能永久偏离**

- 说明：IO 时间戳仍来自 QEMU 的墙钟。墙钟前跳或宿主机挂起恢复后两者永久偏离。`cdp_disk_opts.c:626` 用 QEMU 时间判断“到期关闭”，新建的文件可能一建就被判到期，产生大量极小日志组。
- 证据：`cdp/recorder/cdp-recorder/cdp_recorder.c:600-626`；`cdp_disk_opts.c:626`
- 可信度：推断，只读了代码

**RV-24（medium，cdp）recorder 收到 SIGTERM 收尾时丢弃排队写后照常封存日志组**

- 说明：等 5 个周期仍有排队写就取消丢弃，随后照常封存。如果索引在排队时已登记，组内会有指向未写数据的条目，要靠哈希在恢复时发现。另外 `sigaction` 没设 `SA_RESTART`，其他线程的系统调用会收到 EINTR。
- 证据：`cdp/recorder/cdp-recorder/cdp_shm_opts.c:250-258`
- 可信度：已读

**RV-25（medium，cdp-agent）运行期 WAL 读错误只打日志并每 10 毫秒重试，agent 卡死到重启**

- 说明：游标不复位也不置脏。
- 证据：`cdp-agent/agent/src/core.rs:389-392`
- 可信度：已读

**RV-26（low，cdp）CDP 修复带来的三处小问题**

- 说明：(1) recorder 在降级级别每批 IO 整表重写位图并做 fsync、改名、目录同步，大盘高负载下开销大（`cdp_disk_opts.c:1239-1257`）。(2) `cdp_extract_valid_index.c:283-284` 现在按切片重算哈希，修复前生成的有效索引里部分覆盖的条目会被判为校验失败，需要重新生成。(3) 内部快照回滚（loadvm）这类不经 BlockBackend 写路径的内容变化，QEMU 不发缺口。(4) 租约过期用两台主机的墙钟比较，偏差超过 30 秒时单写者窗口重现；没有后台心跳，写者空闲超过 30 秒会被别的主机接管（`lease.rs:118-140`）。
- 证据：见正文
- 可信度：已读

**RV-27（medium，qemu）CDP 写路径嵌套取图读锁，极窄窗口下主循环永久等待**

- 说明：`blk_co_do_pwritev_part` 已持图读锁，`cdp_record` 又调 `bdrv_graph_co_rdlock()`。iothread 里若正好撞上主线程取写锁置位的瞬间，内层会睡进读者队列，外层读计数不归零，主循环永久等待。仅在未先排空的取写锁调用点可能发生。去掉内层加锁即可。
- 证据：`qemu-fulmar/block/block-backend.c:1428`；`qemu-fulmar/block/cdp.c:1216-1220`
- 可信度：已读

**RV-28（medium，qemu）CDP 背压等待被削到最多 50 毫秒，之后降级为只记元数据**

- 说明：recorder 设的 `block_seconds`（秒级）现在最多等 50 毫秒，之后降级，要 `cdp-resume` 才恢复。DP-Q11 是靠削功能修的，recorder 短暂卡顿就会掉出数据模式。
- 证据：`qemu-fulmar/block/cdp.c:27,1177`
- 可信度：已读

**RV-29（medium，lictor）并发 live_checkpoint 时后者在 VM 运行中做 reflink 和导出**

- 说明：后一个请求见 VM 已停就不 stop；前一个 cont 之后，后者在 VM 运行中做副本和导出，副本不一致。
- 证据：`lictor/lictor/vm/aegis_cbt.py:321-341`
- 可信度：已读（转派读的，未二次核对）

**RV-30（medium，qemu）CDP 所有盘共用一把全局锁做数据拷贝**

- 说明：`cdp_record` 全程持 `cdp_list_mutex`，多盘、多 iothread 的写完成路径被串行化。
- 证据：`qemu-fulmar/block/cdp.c:1226-1317`
- 可信度：已读

**RV-31（medium，qemu）开着热度迁移能力做 savevm 时重复取 BQL，触发断言失败**

- 说明：`ram_save_iterate_hotness_aware` 无条件 `bql_lock()`；`savevm` / snapshot-save 的调用方已持锁。
- 证据：`qemu-fulmar/migration/ram.c:3562`
- 可信度：已读

**RV-32（medium，qemu）迁移取消或失败时热度监控线程可能读到已释放的位图（原有问题）**

- 说明：`ram_save_cleanup` 先销毁位图再停热度监控线程，监控线程可能读到已释放的 `block->bmap`。这是原有问题，不是这次引入的。
- 证据：`qemu-fulmar/migration/ram.c:2487-2491`
- 可信度：已读

**RV-33（low，aegis-tools）aegis 与位图修复带来的小问题**

- 说明：(1) hyper-agent 的 `_safe_host_path` 前缀匹配不带斜杠，`/datastore-x/…` 能通过（`hyper-agent/hyper_agent/controller/aegis.py:27-31`）。(2) 回滚后 `invalidate_vm_cbt` 的错误直接传播，盘已回滚而任务报失败。(3) `run_capture` 默认 60 秒超时，大盘全预分配创建会被杀（`aegis-tools/src/aegis-img.c:148`）。(4) `aegis-img` 被 SIGKILL 后残留临时文件，无人清理。(5) 位图导入失败一律隔离，包括“同名位图已存在”这类非文件损坏的失败，重复导入会把好文件改名成 `.bad`（`qemu-fulmar/block/monitor/bitmap-file.c:642-646,706-708`）。
- 证据：见正文
- 可信度：已读

**RV-34（medium，kestrel）旧段损坏会堵住所有封存**

- 说明：旧段损坏时严格报错，但该窗口一直“到期”，`next_seal` 每轮都先选它，其他窗口和层的日志都不再封存，直到该窗口过期。
- 证据：`kestrel/crates/kestrel-store/src/seg.rs:996-1003`
- 可信度：已读

**RV-35（medium，kestrel）事件日志遇第一条坏记录就截断其后全部内容**

- 说明：`scan_and_truncate_day` 遇第一条坏记录就 `set_len` 截断。文件中间的位损坏会把当天其后的有效事件一并删掉；注册表是越过坏记录继续读，两处不一致。
- 证据：`kestrel/crates/kestrel-store/src/events.rs:86-91`
- 可信度：已读

**RV-36（medium，kestrel）刷盘出错时直接丢行而不是留着重试**

- 说明：`flush_obj` 先清 pending / closed 再 append。任何 append 错误（含创建日志失败这类瞬时错误）都直接丢行，以前是留着重试。客户端重发的行是否会被当作重复拒掉，未核实。
- 证据：`kestrel/crates/kestrel-store/src/engine.rs:618-622`
- 可信度：已读

**RV-37（low，snapshot-helper）snapshot-helper 与 kestrel 修复带来的小问题**

- 说明：(1) setup 后把当前块预置为第 0 块，QEMU 接收端对“首页即 CONTINUE”是报错的；对真实流无影响，只会掩盖畸形流（`snapshot-helper/src/save.c:429-432`）。(2) memtier 版本检查的终止位于 `memmem` 试解析路径里，设备状态中出现伪匹配会让保存直接失败。(3) kestrel 服务端每个 DATA 帧只报一个未知对象，多对象同时退役时要逐帧恢复（`kestrel/bins/kestreld/src/ingest.rs:131-146`）。
- 证据：见正文
- 可信度：已读

**RV-38（medium，xvirt-tools）解冻扫描会解掉别人的冻结**

- 说明：`sweepMountpointsLocked` 对所有可冻结挂载发 FITHAW。它在每次启动、收到信号、`--thaw`、升级脚本、以及内存无记录时的 `fs.thaw` 都会跑，会解掉 qemu-ga、管理员 `fsfreeze -f`、备份软件的冻结。
- 证据：`xvirt-tools/internal/platform/freeze_linux.go:343-391`
- 可信度：已读

**RV-39（medium，xvirt-tools）会话断开即解冻，宿主侧只打警告，快照仍标成静默一致**

- 说明：任何会话结束都触发解冻，包括 pong 超时、宿主侧 hyper-agent 重启、对端 bye。快照进行中断连时 guest 提前解冻。lictor 发现 `thawed==0` 只打一条警告，快照结果仍是 `quiesced=True`。
- 证据：`xvirt-tools/internal/transport/conn.go:178-183`；`lictor/lictor/vm/snapshot.py:1575-1582`
- 可信度：已读

**RV-40（low，xvirt-tools）写 SSH 公钥的残留：硬链接和 FIFO**

- 说明：`.ssh` 和 `authorized_keys` 接受属主为 root，随后对 `.ssh` 做 fchown。在 `fs.protected_hardlinks=0` 的系统上，用户可把 `authorized_keys` 硬链接到 root 文件，追加模式会把最多 4 MiB 内容读出并写进用户可读的新文件。打开 `authorized_keys` 没带 `O_NONBLOCK`，用户放一个 FIFO 可永久挂住该请求。
- 证据：`xvirt-tools/internal/platform/ssh_linux.go:169,192,209`
- 可信度：已读

**RV-41（low，xvirt-client）前端修复带来的小问题**

- 说明：(1) 详情页页签回跳：新增的“快照”按钮带 `?tab=snapshot` 跳转，effect 依赖 `currentVm` 且不清掉该参数，任何一次 VM 重拉都会把页签拉回“快照”（`VmDetailPage.jsx:82-97`）。(2) 批量电源只留最后一条错误（`VmsPage.jsx:175-193`）。(3) `Tabs.jsx:421-610` 和 `NetworkDialogs.jsx:84-348` 的图表现在一律显示“暂无监控数据”，要么接真实数据要么移除。(4) `extractTaskUuids` 靠启发式认任务，以后有接口返回带 status 的资源对象会被当成任务轮询到 300 秒（`vmHelpers.js:119`）。
- 证据：`xvirt-client/src/`
- 可信度：已读

**RV-42（high，xvirt-autotest）Stage 66–68 新用例里至少 9 处检查恒真，1 处走不到被测逻辑**

- 说明：写法是 `set -e; ! 命令;`。bash 对 `!` 取反的命令不触发 `set -e`，这类检查永远不会失败（已实际运行确认）。受影响：`.env` 无占位串、`.env` 非 conffile（`stage_67:83-84`，即 OT-K03 的验证）；多路径未全局拉黑（`stage_67:110`）；aegis 临时文件无残留、blockdiff 拒绝非普通文件（`stage_67:394-395`）；QEMU 已禁用 xdesk、输出不含宿主机标记、`aegis-cbt verify` 拒绝过短位图（`stage_68:66,81,89`）；NBD 未监听全部地址（`stage_68:245`）。另外 `stage_66:309-324` 给 `create_vm` 传 `owner_datastore`，而 hyper-agent 要的是 `vm_datastore`，在“缺参数”处就返回，没走到“目标盘已存在”的预检。scope 顺序检查只看合并输出里有没有单元名，方向反了也能过（`stage_67:295-303`）。memtier 与直通互斥用不存在的 PCI 地址，任何错误都算通过（`stage_68:369-391`）。
- 证据：`xvirt-autotest/autotest/cases/stage_66*.py`、`stage_67*.py`、`stage_68*.py`
- 可信度：已复核（恒真语义实际运行确认）

**RV-43（high，xvirt-autotest）回归缺少客户机内数据校验、HA 故障注入和真实主机关机**

- 说明：所有测试 VM 都是 1G 空盘无系统，写入用宿主机 `qemu-io` 离线完成，没有任何客户机内数据校验。Stage 66 名为 HA 韧性，实际没有节点宕机、网络分区、双启或隔离注入，只读配置和票数。没有真实主机关机或重启；关机脚本的测试仅在主机上恰好 1 个 QEMU 时才跑，测试 VM 不响应 ACPI，实际走的是超时后强杀。内存快照只断言文件非空、`--info` 含 `pc.ram`、回滚后状态为开机。
- 证据：`xvirt-autotest/autotest/cases/stage_66*.py`、`stage_67*.py:305-316`
- 可信度：已读

**RV-44（medium，xvirt-autotest）两条用例改了场景，CBT 那条绕开了“冻结后首次开机前的离线写入”**

- 说明：(1) 提交 `21b9dfe`：内存快照回滚从“运行中直接回滚”改成“先关机再回滚”，原路径不再覆盖。(2) 提交 `f6de1e7`：CBT 用例原本是“离线写入后直接开机，验证开机前复位不丢脏位”，改成先开关机一次再写。产品在 `.aegis-blank` 存在时视为零写入（`hyper-agent/hyper_agent/controller/aegis.py:85-87`），冻结后首次开机前的离线写入可能从增量里丢掉。没有证据说明原写法跑失败过，但这个场景被绕开了，需要数据面确认。
- 证据：`xvirt-autotest` 提交 `21b9dfe`、`f6de1e7`
- 可信度：推断，需确认

**RV-45（medium，ferrostack）架构门禁基线下降里有相当部分是改写法绕过正则**

- 说明：规则本身没改，也没有仓或指标被排除。受控指标合计 2178 → 1830。concilium 50 → 3：`close(fd);` 改成 `if (close(fd) < 0) { /* ignore */ }` 约 50 处，`sleep` 改成 `(void)poll(NULL, 0, ms)`。aegis-sdk 8 → 0、aegis-tools 5 → 0：同样手法。cdp 16 → 5：sleep 的参数先赋给变量，正则要求同行出现 `Duration`。lictor、hyper-agent：`time.sleep` 换成永不置位的 `threading.Event().wait()`（6 个模块），约 43 处吞异常改成 `logger.debug("… ignored")`；这两个仓也有真实下降（删死代码、补超时、import 上提）。行为没变而数字归零，后续真实的未检查调用更难被发现。同期未受控的指标在升：ferrovirt `let _ =` 219 → 236，kestrel 13 → 28，cdp 61 → 80。
- 证据：`concilium/src/cli/conc.c:23,168`；`lictor/lictor/vm/host_shutdown.py:43-47`；`cdp/cdplog/shipd/src/main.rs:377,389`；`tools/arch-audit/baseline.json`
- 可信度：已复核（concilium 的 50 处已数）

**RV-46（medium，ferrostack）架构门禁在仓没检出或根目录指错时空跑通过**

- 说明：`collect()` 遇到没有 `.git` 的目录直接跳过，`check()` 只遍历采到的仓。用不存在的根目录跑 `--check`，退出码是 0。门禁只比较“不增加”，没有绝对阈值，按计数比较，修一处加一处可以对冲。`--write-baseline` 写入当前值，变大也照写。“保留未检出的仓”的改动让它们的旧基线永久留在文件里，改进后基线不会跟着降。
- 证据：`tools/arch-audit/collect.py`
- 可信度：已读（空根目录的退出码由复核代理实际运行确认）

**RV-47（medium，xvirt）手工停止或重启关机单元会关停本机所有 VM**

- 说明：`systemctl stop` 或 `restart xvirt-vm-shutdown` 会执行关机脚本，关停本机所有 VM。目前包脚本不会触发，但没有任何防误操作的提示或保护。
- 证据：`xvirt/build-deb-xvirt/assets/xvirt-vm-shutdown.service`
- 可信度：已读

**RV-48（low，xvirt）打包修复带来的小问题**

- 说明：(1) VM scope 带 `After=xvirt-hyper-agent.service fulmard@…`，VM 启动恰逢这些单元有排队的启动任务时，`systemd-run` 会被 5 秒超时杀掉并回退为无 scope 启动（`lictor/lictor/vm/guest.py:1518-1531`）。(2) xvirt 仓新增了 snapshot-helper 源码的整份副本（约 3300 行）作为回退，加上 hyper-agent 的 bin 目录，共三处来源，会漂移。(3) `xvirt-init` 头部注释仍写“唯一开机启用的服务”“失败后继续”，与现行为不符。(4) 首启的服务启用现在严格返回失败，单机上若 conciliumd 或 nginx 起不来，首启会连续失败到第 8 次后自禁用，单机未见验证。
- 证据：见正文
- 可信度：已读

**RV-49（low，ferrostack）Cairn 处理说明与事实不符的几处**

- 说明：(1) 处理说明引用了仓里不存在的提交号：snapshot-helper@253e612（实际 78d3f0a）、xvirt-blockdiff@23c95b6 和 006fd80（实际 0ddbf5b、8f844ea）、xvirt-snapmig@02d590a（实际 03c437b）、cdp-agent@32c525f（范围内只有 9b8e9d2）。代码本身是修了的。(2) DP-C17 的说明写“PSK HMAC-SHA256 挑战认证握手”，代码里是发送端自选随机数加 xxh3_128。(3) DP-C02 的说明写 mmap，实现是整表重写。(4) OT-K01 的说明写“Verified on b9 in Stage 67”，Stage 67 只做了属性字符串检查。(5) 新报告 `audit-report-core-evolution.md` 自称已严格去重，实际 EVO-03、EVO-06、EVO-11 与 SYS-57、SYS-50、SYS-40 重叠。
- 证据：见正文
- 可信度：已读

## 6. 没看的范围

复核的“已修”结论只覆盖下面没列出的部分。

- **ferrovirt**：`aegis.rs`、`aegis_cbt.rs`（只看了票据清扫的调用点）、`alert_rule.rs`、`cluster_admin.rs`、`cluster_concilium.rs`、`overview.rs`、`resource_metrics.rs`、`vm_hostdev.rs`、`jwt.rs`、`schema_fix.rs`；`snapshot_migrate.rs` 的高级存储迁移和 petrel 互迁；`row_undo.rs` 的列类型解码是否保真。
- **hyper-agent、lictor**：`support/cbt.py`、`cbt_bitmap.py`、`petrel_chain.py`、`controller/aegis.py`、`vm/aegis_cbt.py`、`monitor/vm_metrics.py`、`vm/host_shutdown.py`；测试只统计了断言数量。
- **concilium、安装链**：`xport_corosync.c`、`conc.c`、HMAC 实现的正确性、测试断言质量；lycan 的分区规划细节和交互全流程；fledge 的 settings 接口和 dnsmasq 生成；lictor 的 status 在 QMP 卡死时返回什么（SYS-03 的结论依赖它）。
- **CDP**：`repl.rs`、`rollback.rs`、`convert.rs`、`clone.rs`、`pipe.rs` 只看了相关片段；`chain.rs` 的封存、轮转、追加路径；recorder 在中间级别崩溃后重启时未封存组如何处置；cdp-agent 的 Windows 驱动全文。
- **QEMU、aegis**：`memtier/scan.c`、`migrate.c`、`slot-alloc.c`、`backing-*.c` 不在本次改动内，未读；iotests 只扫了断言列表；ferrovirt、lictor、hyper-agent 侧的结论是转派读的。
- **kestrel、存储工具**：`ingest.rs` 未变更部分、Rust SDK；S07、S09、S10、U10、U12、U21 六条只确认了关键代码存在；blockdiff 在 fulmar / FUSE 上的 FIEMAP 行为。
- **xvirt-client、xvirt-tools**：`NewVmWizard.jsx` 只看了主机选择和创建流程两段；Windows 侧脚本无法在本机佐证；测试文件只看了用例名。
- **打包、测试**：`ferrovirt-schema.sql` 的改动；`build-deb` 的 `debian/rules`；Cairn 流水线里门禁的实际接线方式（仓内找不到配置）；conciliumd 与关机单元的交互。

## 7. 建议的后续顺序

1. **先修会造成双启、数据损坏或数据丢失的**：CTL-K12、SYS-15、SYS-04、SYS-05、CTL-K05、SYS-09、CTL-L05、CTL-L03、DP-G16、DP-G01/G02/G06、DP-C13、OT-U08、OT-S01、OT-A06。
2. **按已拍板的方向实现 2 节点集群的仲裁模式**（RV-13，见 1.4），它决定 concilium 几条修法的走向。
3. **把验证手段补实**（RV-42、RV-43）：改掉恒真检查；加客户机内数据校验；加节点宕机、网络分区、真实主机关机的注入；跳过的用例要有预期清单。
4. **把门禁补实**（RV-45、RV-46）：仓缺失时失败；回退规避写法或改进规则；门禁只是辅助，不作为“已修复”的依据。
5. **重跑回归并附上提交号**，再验收三个战役的工作项。
6. Cairn 的处理说明写实际存在的提交号，写实际做了什么。

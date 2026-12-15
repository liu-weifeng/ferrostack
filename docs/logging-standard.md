# xvirt 日志规范与现状审查

> 版本 v0.7（2026-12-03，v0.2 加 §3.2 批次 2，v0.3 加 §3.3 批次 3，v0.4 加 §3.4 批次 4，v0.5 加 §3.5 批次 5，v0.6 加 §3.6 批次 6，v0.7 加 §3.7 批次 7）。第一部分是全平台日志现状审查（20 个子仓，只读审查 + 关键结论抽查源码核实）；第二部分是日志规范；第三部分是整改计划与进度。
> 文中行号对应审查时各子仓 HEAD，后续改动可能漂移。

## 1. 审查结论

**总体：不规范。** 全平台没有统一的日志规范，几乎每个仓一套做法：

| 模块 | 语言 | 日志方式 | 评价 | 最要紧的问题 |
|---|---|---|---|---|
| ferrovirt | Rust | tracing fmt | 中 | 生产默认开 `ferrovirt=debug`；无 span / request id；约 92 处数据库写或调用结果被 `let _ =` 丢掉；无独立审计日志 |
| legatus | Rust | tracing fmt，`LEGATUS_LOG` | 中 | 任务失败只记 info “task finished”，不带错误；连不上 kestrel 只打 debug |
| lictor | Python | logging，写 `/var/log/lictor.log` | 差 | 默认 DEBUG、不进 journald、不轮转；泄密（已修）；失败原因只回传上游、本机不记 |
| concilium | C | 自研 log.c | 中 | 节点离线只在 debug 级别出现；STONITH 过程无日志；日志写入不是线程安全的 |
| kestrel | Rust | `eprintln!` | 差 | 没有级别 |
| petrel | Rust | tracing fmt | 中下 | 数据面 12 个 crate 日志为 0；副本写失败 `Err(_) => {}`；ublk 每次 IO 出错一条且不限频 |
| fulmar | Rust | tracing fmt | 内容好但看不到 | `from_default_env()` 无默认值，生产只输出 ERROR |
| cdp-recorder | C | 自写文件日志 | 差 | `trylock` 不检查结果后照样 unlock（未定义行为）；每行打开关闭一次文件；171 条日志不带路径和 errno |
| cdp-agent / cdplog-shipd / ublkd | Rust | `eprintln!` | 中 | 没有级别，“ERROR:” 写在文字里 |
| aegis-tools | C | stderr + `-v/-q`，结果走 stdout | 良 | — |
| aegis-sdk | C | 回调 log_fn | 中 | 未设回调时 info 也写 stderr；`aegis-cbt` 手拼 JSON 不转义 |
| xvirt-tools | Go | slog | 良 | Windows 以计划任务运行，stderr 无人接收；泄密（已修） |
| snapshot-helper | C | stderr die/warn | 良 | `die()` 带上残留 errno |
| fledge | Python | print | 差 | 泄密（已修）；管理员认证失败不留记录；dpkg/cpio 失败不记 |
| lycan | Python | 自写 `_log` + 串口 | 中 | 泄密（已修） |
| xvirt-snapmig / xvirt-blockdiff | Python | print / SystemExit | 中 / 良 | 目录 fsync 失败被 `pass` |
| hyper-agent | Python | logging | — | 已由 legatus 替代，不再整改 |

### 1.1 共性问题

| 问题 | 说明 |
|---|---|
| 不适配 journald | 自带时间戳与 journald 重复；Rust `tracing-subscriber` 默认输出 ANSI 颜色码；没有用 journald 的优先级 |
| 默认级别错误 | ferrovirt 默认 debug（`main.rs:303`，unit 未设 `RUST_LOG`）；lictor 默认 DEBUG；fulmard 无默认值导致只有 ERROR |
| 没有级别 | kestrel、cdp-agent、cdplog-shipd/ublkd、cdp-recorder |
| 失败不进日志 | ferrovirt `let _ =` 168 处；legatus 任务失败不带错误；lictor 142 处宽泛 except 既不记日志也不重抛；petrel 副本写失败被吞；concilium 20 处 `(void)cc_cib_set_state` |
| 没有排障上下文 | Rust 各仓 span 数为 0、无 request id；lictor 日志不带 op_id |
| 刷屏 | ferrovirt 对账、legatus watchdog、petrel ublk 每 IO 错误、concilium HMAC 校验失败每帧一条、kestrel accept 出错空转 |
| 关键事件缺失 | petrel checksum 不一致 / scrub 细节 / peering / Raft 选主；concilium 节点离线、STONITH 发起与耗时；lictor BLOCK_IO_ERROR / GUEST_PANICKED 本地无日志 |
| 语言与字段不统一 | ferrovirt 约 17% 中文；petrel 全中文、fulmar 全英文；`err=` / `error=`、`vm` / `vm_id` / `uuid` 混用；错误码几乎不进日志 |

### 1.2 敏感信息

| 级别 | 位置 | 问题 | 状态 |
|---|---|---|---|
| 高 | `fledge/fledge.py` `H.log_message` | 访问日志写整条请求行，`?t=` 令牌进 journald；`default_answers_token` 长期有效，可取回含 root 口令的应答文件 | 已修 |
| 高 | `lictor/lictor/operation_server.py` `_send` | debug 日志打印整条回包，含 VNC 一次性密码、文件传输 token；默认又是 DEBUG，已落盘 | 已修 |
| 高 | `xvirt-tools/internal/platform/passwd_windows.go` | 用 `net user <name> <password>` 改密码，密码在进程命令行上，开了 4688 审计会被永久记录 | 已修 |
| 中 | `lictor/lictor/support/file_transfer.py` `log_message` | 上传请求行 `?token=` 记在 info | 已修 |
| 中 | `ferrovirt/src/service/datastore_upload.rs` | token 拼在 URL 里，reqwest 错误文本带完整 URL，进日志并回给前端 | 已修 |
| 中 | `lycan/lycan/autoinstall.py` `load_answers` | 打印带 `?t=` 令牌的应答文件 URL，进串口日志 | 已修 |
| 低 | `aegis-sdk/src/disk.c:128/141` | 日志带完整 `nbd://host:port/<export>`；若 export 名等同票据则构成泄密 | 待确认 |
| 隐患 | petrel `AuthConfig`、`OsdMonOpts`，ferrovirt 带 password 字段的 DTO | `derive(Debug)`，今后写 `?opts` 就会泄漏 | 待改 |
| 隐患 | legatus `petrel/cluster.rs:41-46` | 错误信息拼完整 argv | 待改 |

做得好的：concilium 的 IPMI 密码走 `-E` 环境变量；legatus iSCSI CHAP 脱敏、`chpasswd` 走 stdin；kestrel 只记 “bad token”；cdplog-shipd 不鼓励命令行传 `--token`；lycan 的 `verify.py` 检查应答文件是否脱敏。

## 2. 日志规范

### 2.1 输出

1. 守护进程只写 stderr，交给 journald。一事件一行。
2. 不自带时间戳，不输出 ANSI 颜色。用 journald 优先级表达级别：Rust 用 `tracing-journald`，或在 fmt 层关闭时间与颜色后加 `<N>` 前缀（sd-daemon 格式）；Python 用 `%(levelname)s %(name)s: %(message)s` 并在行首加 `<N>`；C 用 `sd_journal_send` 或 `<N>` 前缀。
3. 禁止守护进程自己写日志文件、自己轮转；禁止在守护进程路径用 `print` / `println!` / `printf` 绕过日志框架（Rust 可用 clippy `print_stdout` / `print_stderr` lint 拦截）。
4. 多线程写日志必须整行一次写出。

### 2.2 级别

| 级别 | 用途 |
|---|---|
| error | 需要人处理的服务端真实故障；数据完整性事件 |
| warn | 能自愈或已自动降级；重试中的失败 |
| info | 状态变化、生命周期事件、操作开始与结束 |
| debug | 排障细节；IO 热路径只允许 debug / trace |

1. 默认 info，统一用 `RUST_LOG` 或 `<服务>_LOG` 调整，unit 文件写明级别。生产环境不允许默认开 debug。
2. 客户端参数错误（4xx）不记 error。
3. 以下事件至少记 info，异常时记 error：checksum / digest 不一致、副本分歧、scrub 不一致、元数据 poison、自我隔离、lease 过期、journal replay；节点上下线、仲裁得失、witness 租约、STONITH 发起 / 结果 / 耗时、OSD up/down/in/out、peering / recovery / backfill 开始与结束、Raft leader / term 变化。HA 相关的要带票数、阈值和时间差，保证事后能还原时间线。

### 2.3 上下文与错误

1. 固定字段名：`task_uuid`、`op_id`、`action`、`vm`、`host`、`node`、`peer`、`datastore`、`vol`、`pool`、`pg`、`osd`、`epoch`、`off`、`len`、`error`、`code`。
2. HTTP 请求和任务入口建 span（Rust `info_span!` + `.instrument()`），或用 contextvar 自动注入（Python），保证下层日志带上 request_id / task_uuid / op_id。
3. 错误放在 `error` 字段，不拼进消息文本；保留完整错误链（Rust `{:#}`，Go `%w`，C 带 `strerror(errno)`）；有错误码时写进 `code`。
4. 同一个错误只在一层记录：要么记日志，要么向上返回。
5. 数据库写、回滚、远程调用、持久化、复制操作禁止 `let _ =`、`.ok()`、`(void)`、`except: pass`；确实要忽略的写注释说明，至少记 debug。
6. 操作失败结束时（任务、operation、action）记一条 warn，带原始错误。
7. 外部命令失败时记 rc 和截断的 stderr（≤ 2 KB）；成功时不记完整 stdout。

### 2.4 限频与体积

1. 循环、心跳、轮询里同一个错误只在首次出现和恢复时各记一次，期间汇总为 `suppressed=N`（例如每 60 秒一条）。
2. IO 路径的错误按（卷或设备，操作，错误类型）聚合限频，但不能完全不记：至少保留计数和第一条样本。
3. 不记录大载荷：config.xml、整条 agent / QMP / ZMQ 消息、完整 JSON 响应。需要时只记 type、id、status、字节数，debug 下截断到 512 字节。
4. 落盘归档、单日单文件 20 MiB 循环覆盖、30 天按日保留、系统/数据库/Nginx 统一纳管与独立 `/var/log` 分区隔离规范见 [log-retention-and-partition-design.md](log-retention-and-partition-design.md)（关联需求 `REQ-MON-019`）。

### 2.5 敏感信息

1. 日志里不得出现：密码、token、票据、密钥、PR key、Authorization 头、URL 查询串里的凭据参数、URL userinfo、请求体、带凭据的完整命令行。
2. 凭据只走 stdin、文件或环境变量，不放在 argv 上。
3. 带凭据的结构体手写脱敏的 Debug / `__repr__`；禁止 `?config`、`?args` 整体打印。
4. 外部 HTTP 客户端错误先去掉 URL 再记录（reqwest `without_url()`）。
5. 每种语言提供一个 `redact_url()` / `redact_query()`；CI 加 grep 规则拦截 `(log|print).*(password|token|secret)`。
6. 审计事件（登录、改密码、改凭据、主机纳管 / 移除、权限变更）走独立的 `audit` 通道，记录 who / what / target / result / 来源 IP，与运行日志分开。

### 2.6 命令行工具

1. stdout 只放结果或 `--json` 输出；诊断、进度、警告一律写 stderr。
2. JSON 必须用库生成，不手工拼接。
3. 库代码默认安静，日志经回调交给调用方。

### 2.7 语言

日志消息统一英文；给用户看的提示走错误码和多语言文案。存量中文日志随整改逐步替换，不单独大改。

## 3. 整改计划

| 批次 | 内容 | 状态 |
|---|---|---|
| 1 | 修复 §1.2 六处泄密 | 已改代码，未在测试机验证 |
| 2 | 初始化与默认级别：ferrovirt、lictor、fulmard、petrel、legatus、kestrel 按 §2.1 / §2.2 改，unit 文件写明级别 | 已改代码，未编译、未在测试机验证 |
| 3 | 失败日志：legatus 任务失败、lictor 失败返回与宽泛 except、petrel 副本写失败与 checksum、ferrovirt 回滚与状态写入 | 已改代码，未编译、未在测试机验证；§3.3 列出应改为返回错误的点 |
| 4 | HA 可追溯：concilium 节点离线、STONITH、自隔离判定；日志写入线程安全 | 已改代码，gcc 语法检查通过（json-c 用桩头文件），未编译链接、未在测试机验证 |
| 5 | cdp-recorder 锁与日志重写；cdp-agent / cdplog 引入级别 | 已改代码；recorder 通过 gcc 语法检查（glib/curl/libaio 用桩头文件），Rust 部分未编译；均未在测试机验证 |
| 6 | 上下文：ferrovirt span + request id；lictor op_id contextvar | 已改代码；lictor 本机模拟验证过，ferrovirt 未编译；均未在测试机验证 |
| 7 | 限频、字段统一、审计通道 | 已改代码；C 部分通过 gcc 语法检查，Rust 未编译，fledge 本机模拟验证；均未在测试机验证 |

### 3.1 批次 1 改动

| 仓 | 改动 |
|---|---|
| fledge | `H.log_message` 记录前用 `redact_query()` 把 `t` / `token` / `ticket` / `key` / `sig` / `password` 参数值换成 `***` |
| lictor | `operation_server._send` 的 debug 日志改为只记 type、operation_id、operation_type、status、progress、code 和字节数；`file_transfer.log_message` 对请求行脱敏 |
| lycan | 新增 `redact_url()`（去掉查询串与 userinfo），用于“loading answers from”和取应答文件失败的报错 |
| ferrovirt | 上传失败时用 `reqwest::Error::without_url()` 去掉带 token 的 URL |
| xvirt-tools | Windows 改密码改用 `NetUserSetInfo`（level 1003），密码不进命令行，用完清零 |

**存量清理（需要在现场执行）**：修复前写出的日志里已经有凭据，升级后应处理：

- 各主机 `/var/log/lictor.log`：含 VNC 一次性密码（已过期）与文件传输 token（一次性），建议升级后清空或删除。
- fledge 主机 journald：含 `default_answers_token`，**长期有效**。升级后应轮换令牌：从 `<ROOT>/settings.json` 删掉 `default_answers_token`（fledge 读取时会自动生成新值），重启 fledge 并重新下发 PXE 配置（apply），使旧令牌失效；再按现场策略清理旧 journald 日志（如 `journalctl --rotate` 后 `--vacuum-time`）。
- 装机串口日志：同上，令牌重新生成后旧日志失效。

### 3.2 批次 2 改动

各服务启动时判断 stderr 是否由 systemd 接到 journald（`JOURNAL_STREAM` 与 fd 2 的 dev:ino 相同）：
是则不带时间戳、不带颜色，行首加 `<N>` 优先级（error 3、warn 4、info 6、debug 7）；
否则（终端、管道）保持带时间戳的格式，只有 stderr 是终端时才上色。

| 仓 | 改动 | 级别变量与默认值 |
|---|---|---|
| ferrovirt | 新增 `src/journal_log.rs`；去掉默认的 `ferrovirt=debug`，不再输出线程名 | `RUST_LOG`，默认 `info,sqlx=warn` |
| legatus | 新增 `crates/legatus/src/journal_log.rs`；变量写错时提示并回落默认值 | `LEGATUS_LOG`，默认 `info` |
| petrel | `petrel-common` 新增 `journal_log` 模块，`init_tracing()` 改用它（各 bin 不用改）；OSD unit 生成器加 `Environment=RUST_LOG=info` | `RUST_LOG`，默认 `info` |
| fulmar | fulmard 新增 `journal_log.rs`；原来 `from_default_env()` 无默认值、生产只输出 ERROR，现在默认 info | `RUST_LOG`，默认 `info` |
| kestrel | kestreld 新增 `log.rs`，`log_error!` / `log_warn!` / `log_info!` / `log_debug!` 四级，整行一次写出；原 `log!` 15 处与 `main.rs` 4 处按级别改写 | `KESTREL_LOG`，默认 `info` |
| lictor | `support/logger.py` 改写：写 stderr 交 journald，**不再写 `/var/log/lictor.log`**；traceback 每行都带优先级；`vm/host_shutdown.py` 也改用它 | `LICTOR_LOG`，默认 `INFO`（原来 DEBUG） |

unit 文件写明级别：`xvirt-ferrovirt.service`（`RUST_LOG=info,sqlx=warn`）、`xvirt-lictor.service`（`LICTOR_LOG=info`）、
`kestreld.service`（`KESTREL_LOG=info`）、`fulmard@.service`（`RUST_LOG=info`，放在 `EnvironmentFile=` 前面，配置文件里可覆盖）；
`xvirt-legatus.service` 原来就有 `LEGATUS_LOG=info`。petrel-mon / petrel-agent 的 unit 不在仓库里（按部署文档手写），现场需自行加 `Environment=RUST_LOG=info`。

**现场影响**：

- lictor 日志改看 `journalctl -u xvirt-lictor`。旧的 `/var/log/lictor.log` 不再增长，可以按 §3.1 删除。
- ferrovirt、lictor 默认不再输出 debug，日志量会明显下降；排障时临时改 unit 的级别变量（`systemctl edit`）再重启。
- journald 里各服务的 error / warn 现在有正确优先级，可以用 `journalctl -p warning` 过滤。

**未做（留给后续批次）**：`kestrel-store` 库里还有 5 处 `eprintln!`（库应经调用方记录，§2.6）；cdp-agent / cdplog-shipd / ublkd 的级别属于批次 5。

### 3.3 批次 3 改动

原则：只补日志，不改控制流（唯一例外见 lictor 直通设备一条）。错误放 `error` 字段，消息英文；循环、IO 路径上的失败按“首次 + 每 60 秒汇总（`suppressed`）+ 恢复”记录。

| 仓 | 改动 |
|---|---|
| legatus | 任务失败在调度器统一记一条 warn（`task_uuid`、`action`、`elapsed_ms`、`code`、完整错误链，截断 4 KB），handler panic 记 error；每个任务建 `task` span，handler 内日志自动带 `task_uuid` / `action`。kestrel 连接：首次失败 warn、持续失败每 60 秒一条汇总、恢复 info。`petrel/cluster.rs` 等外部命令报错只带程序名和子命令、rc、截断 2 KB 并遮掉密钥的 stderr，不再带完整 argv。约 120 处被丢弃的回滚、持久化、外部命令结果改为 warn（`.output()` 改 `.run()` 只是让非 0 退出码变成可记录的错误，结果仍被忽略）。periodic 任务、memtier 策略写入、petrel watchdog 改为首次 + 汇总 + 恢复 |
| lictor | operation 以 failed 结束时在调度器统一记一条 warn（`op_id`、`action`、`code`、`error_code`、截断后的错误），不记参数和结果；未预期异常带 traceback 记一次。`BLOCK_IO_ERROR` 按 (vm, device) 限频记 warning，`GUEST_PANICKED` 记 error。18 处静默的宽泛 except 补日志（热插拔回滚失败为 warning，其余 debug），迁移中 petrel-vhost 清理与镜像任务取消失败由 debug 升为 warning。**行为修复**：直通设备热移除只在 QEMU 明确返回 `DeviceNotFound` 时才认为设备已释放并解绑 PCI；超时、断连继续轮询，30 秒仍无法确认则报错且不解绑（原来任何异常都当作已删除，可能把客户机仍在用的设备还给主机） |
| petrel | 新增 `petrel_common::log_limit::LOG_LIMITER`（按 key 首次 + 每 60 秒一条，带 `suppressed`）。副本写失败、EC 分片写失败、clone 失败记 warn；checksum / digest 不一致、scrub 不一致（逐条带期望与实际摘要、哪个副本、是否修复）、EC 有效分片不足 k、读路径 BlueStore 块校验失败记 error；OSD 租约过期自我隔离记 error、续上记 info；PG 健康变化、log replay、backfill 开始 / 结束 / 中断、Raft term / leader 变化记 info；ublk 每 IO 一条错误改为按（卷，操作，错误类型）限频；vhost 卷 IO 错误原来完全吞掉，现在限频记录。petrel-pg、petrel-bluestore、petrel-client 新增 `tracing` 依赖（`Cargo.lock` 手改，`--locked` 失败时执行 `cargo update -w`） |
| ferrovirt | 新增 `src/log_ext.rs`（`LogExt::log_warn`）与 `dispatch::warn_if_failed`；98 处被丢弃的数据库写、回滚、主机调用改为记录：回滚失败与关键数据写入失败为 error，用户触发路径为 warn，对账循环每轮执行的写入暂为 debug（批次 7 改为首次 + 恢复） |

**应改为返回错误的点（批次 3 未改；2026-12-03 已全部改为返回错误，未编译未实机验证）**：

| 仓 | 位置 | 问题 |
|---|---|---|
| legatus | `ensure_auth_key` / `gen_token` / `gen_uuid_v4` / hostid IV | 读 `/dev/urandom` 失败时生成全零或可预测的密钥 / token，**安全问题**，应直接失败。**已改**：统一走 `modules/secrand::fill`，失败即返回错误（周期主机信息里 machine_code 置 null，ferrovirt 保留原值） |
| legatus | `aegis/nbd_export.rs` `persist` | 写失败后仍 rename，发布残缺文件。**已改**（2026-12-03） |
| legatus | fulmar conf、cbt bitmap / sidecar、concilium `write_atomic`、`write_secret_file` | fsync 失败被忽略。**已改**（2026-12-03） |
| legatus | memtier / petrel sidecar 删除、`remove_fstab_entry` | 删除失败导致 memtier 仍启用；fstab 非原子写。**已改**（2026-12-03） |
| legatus | resource_plan apply | workqueue / irqbalance 写失败仍报告 applied。**已改**（2026-12-03） |
| legatus | create_vm nvram 复制、memtier backing `volume_create` | 失败被忽略。**已改**（2026-12-03） |
| ferrovirt | `host_admin.rs` host_membership upsert | 失败后 sync_token 没存，之后每次对账都失败。**已改**（2026-12-03） |
| ferrovirt | `enrollment.rs` `__self__` 行插入 | 失败后每次重启换一个 mgmt uuid。**已改**（2026-12-03） |
| ferrovirt | `storage_net.rs` 卷迁移后写 `petrel_pool_id` | 库里仍指向旧池，任务报成功。**已改**（2026-12-03） |
| ferrovirt | `storage_net.rs` 建存储事务内的 zpool / LUN 关联 | 关联写失败事务照样提交。**已改**（2026-12-03） |
| ferrovirt | `cluster_concilium.rs` assign_host 回滚、`vm_template.rs` is_template 回滚、`dvs_member.rs` uplink 重写 | 回滚 / 写入失败后库与实际不一致。**已改**（2026-12-03） |
| lictor | `storage_migration.py` 失败路径 `block-job-cancel` | 取消失败时镜像任务可能还在写目标，operation 却报失败。**已改**（2026-12-03） |
| lictor | `guest.py` 内存热加 `query-memory-devices` 失败 | 默认槽位 0，可能冲突。**已改**（2026-12-03） |

改法要点：legatus nbd 导出状态、fstab、各类 sidecar / 配置 / 密钥文件统一为“写临时文件 → fsync → rename，失败删临时文件并返回错误”；nbd 导出持久化失败会停掉刚起的 qemu-nbd 并报错；`remove_fstab_entry` 失败让 destroy 失败（重试安全）；resource_plan 的 workqueue / irqbalance 失败项标 failed。ferrovirt 管理节点 `__self__` 行写不进库时**启动失败**（原为告警后继续）；iSCSI / zfs 建存储的关联写入失败整体回滚；dvs 上行重写放进一个事务。lictor 镜像任务取消未确认时在错误里说明目标可能仍被写入；内存热加查询失败直接报错，dimm 编号取最小空号。
范围外遗留项（2026-12-03 已改，未编译未实机验证）：
- legatus `vm_offline/guest.rs` 本地 `write_atomic` 改用 `concilium::cluster::write_atomic`（fsync，失败删临时文件）。
- `spdk:irq`：写 `smp_affinity_list` 返回 EIO 的算 managed IRQ（内核管理，预期），其他错误或读不了 `/proc/irq` 标 failed。
- sysctl drop-in 原子写，失败记 `sysctl:dropin` failed 项。
- memtier teardown 删 swap 链接失败（NotFound 除外）返回错误。
- ferrovirt 卷迁移：读源池或取默认池失败直接报错，不再回落池 1；建 petrel 存储查 `cluster_id` / 同集群节点失败回滚事务（cluster_id 为 NULL 仍绑定全部在线节点）。

**其他发现**：legatus iSCSI 的 CHAP 密码在 argv 上（未进日志，但 `/proc` 可见，§2.5.2）；petrel `cluster_multi` 动作在任务结果里返回 `auth_key`；lictor `network_util.py` 在 except 里 print（守护进程未加载该模块）。

### 3.4 批次 4 改动（concilium）

| 位置 | 改动 |
|---|---|
| `src/core/log.c` | 每条日志先拼成整行（上限 2 KB，超长截断加 `...`），再一次 `write(2)` 写出，多线程不再交错；消息里的换行换成空格。stderr 接 journald 时不带时间戳、行首加 `<N>` 优先级；写文件或终端时保留时间戳。日志文件打不开时提示并回落 stderr |
| `src/daemon/stonith.c` | STONITH 全过程留痕：发起（node、BMC 地址、接口、超时）记 warn；关电指令被接受记 info（耗时）；确认断电记 warn（耗时、轮询次数）；指令失败或超时未确认记 error（耗时、最后一次电源状态）；无 IPMI 配置、找不到 ipmitool 也记录。不记 IPMI 用户口令 |
| `src/daemon/membership.c` | 节点上线记 info、离线记 warn（原因 timeout / left / restarting、距上次心跳毫秒数、liveness 阈值）；witness 租约获得 / 丢失各记一条；自我隔离只在进入（状态、是否有法定人数、票数 / 多数派、持续无法定人数时长、dead_timeout）和解除时各记一条；cluster_meta（epoch、formed_once、cluster_id 等）持久化失败记 error；gossip 副本写入 CIB 失败记 error 并按 60 秒限频 |
| `src/daemon/monitor.c` | 17 处资源状态写入、2 处本地隔离写入、fenced 标记读写、资源属性写入失败记 error；节点恢复在线清除 fenced 标记时记 info；自我隔离中强停资源失败原来每 250 ms 一条，改为首条 + 每 60 秒一条（带 `suppressed`） |
| `src/daemon/witness.c` | witness 服务端把租约授予新持有者时记 warn（cluster、holder、term、上一个持有者、ttl）；租约状态持久化失败记 error |
| `src/api/apiserver.c` | 资源写入、状态写入失败记 error |

原有 `statemachine:`、`失去静态 quorum`、`STONITH: 已确认…/阻断接管` 等日志保留，与新日志一起可以还原“节点失联 → 失去法定人数 → 自我隔离 / STONITH → 接管”的时间线。

**留给批次 7**：gossip / witness 帧 HMAC 校验失败仍是每帧一条（`membership.c`、`witness.c`）；concilium 既有日志为中文，未改。

### 3.5 批次 5 改动

**cdp-recorder（C）**

- `cdp_log.c` 重写：日志文件在 `loginit` 时以 `O_APPEND` 打开一次，每条日志拼成整行后一次 `write(2)`，不再每行 open/close，也不再加锁——原 `printflogtry` 先 `trylock` 再无条件 `unlock`（未拿到锁时解锁属未定义行为）的问题随之消失。新增 `cdp_log(level, …)` 与 `CDP_LOGD/I/W/E`（带 printf 格式检查，行尾换行可有可无，保留 errno）；级别由 `CDP_RECORDER_LOG` 控制，默认 info，socket 命令打开的调试开关仍然有效；stderr 接 journald 时 WARN / ERROR 额外以 `<N>` 优先级写到 stderr。日志文件位置与保留策略不变（`/var/log/ics/…/cdplog<时间>`，保留 20 个）。
- 原 379 处 `printflog`、8 处 `printflogtry`、21 处 `printfdebuglog` 全部按级别改写（约 E 207 / W 64 / I 99 / D 27）；客户端参数错误记 W，自动降级与回退记 W，GAP（丢记录）记 E。
- 失败日志补 errno（`strerror`，在可能改写 errno 的调用之前先保存）和文件路径 / fd；修正约 64 处格式符与参数类型不符（指针用 `%d`、`uint64_t` 用 `%d` / `%lld` 等，新宏开启格式检查后才暴露）；修正拼写（faile、esay 等）。

**cdp-agent、cdp-sink、cdplog-shipd、cdplog-ublkd（Rust，不引入新依赖）**

- 各自新增 `log.rs`（仿 kestreld）：四级宏、整行一次写出、接 journald 时 `<N>` 优先级；附 `Throttle`（首次 + 每 60 秒一条带 `suppressed` + 恢复一条）。级别变量：`CDP_AGENT_LOG`、`CDP_SINK_LOG`、`CDPLOG_SHIPD_LOG`、`CDPLOG_UBLKD_LOG`，默认 info。
- `eprintln!` 全部按级别改写（agent 31、sink 16、shipd 13、ublkd 13），去掉文字里的 “ERROR:” 前缀；参数错误和 `--help` 输出不变；被测试脚本读取的 stdout 结果（如 `/dev/ublkbN`）不变，shipd 的进度信息从 stdout 移到日志。
- 重试循环限频：shipd 发送重试与 accept、ublkd 紧急回收 / 压缩失败与控制 socket accept、agent 传输重连 / relay 失步 / 位图持久化（原每 10 ms 一条）/ resync 读失败、sink accept 与认证前连接数超限、apply 的“脏区无内容”。agent 每 10 秒的统计改为 debug。
- 这几个守护进程在仓库里没有 systemd unit，级别变量需在部署处的 unit 里写明。

**留给后续批次 / 待决定**

- 批次 7 限频：recorder 中 AIO 完成、位图 / 索引更新、级别切换、qcow2 写错误（尤其空间不足）、raw 内存池满、备份发送等每 IO 路径上的 error 日志（清单见代码审查记录）。
- `libcdplog`（库）在 `view.rs` 删除文件失败、`lease.rs` 探测文件失败时仍直接 `eprintln!`，守护进程会走到；库应把错误交回调用方。
- 改写时发现的既有缺陷（本批未修）：`cdp_reflink_finish` 在 curl 失败后仍记“reflink success”；`create_*_indexfile` / `create_*_bitmapfile` 文件已存在时 `close(-1)`；`qcow2.c` mmap 结果与 `NULL` 而非 `MAP_FAILED` 比较（已修）；`qcow2_write` 中 `!q->flag & ICS_WO` 运算符优先级错误（已修，原写法碰巧行为正确）；`raw_open` 打开失败泄漏句柄；`cdp_socket.c` `inet_pton` 返回 0 时打印过期 errno。

### 3.6 批次 6 改动

**ferrovirt**

- 新增最外层中间件 `request_context_middleware`（`src/main.rs`）：沿用请求头里合法的 `X-Request-Id`（≤64 字节，仅 `[A-Za-z0-9._-]`），否则生成 uuid；整个请求在 `http` span（`request_id`、`method`、`path`，path 不含查询串）里执行，下层日志自动带上；响应头回写 `X-Request-Id`。
- 去掉 `TraceLayer`（它的 span 记完整 URI，含查询串里的 token）。请求开始 / 结束改为 debug 各一条（带 `status`、`latency_ms`），5xx 记 warn。不再记录响应体流式发送中途的错误。
- 任务：`task_manager::spawn_admitted` 给每个任务建 `task` span（`task_uuid`，查到任务行后补 `kind`），执行协程与进度回调都带上；排队中被取消的清理也在同名 span 里。请求与任务之间靠请求内已有的 “task queued”（带 uuid）一行关联。
- websocket 会话在 `ws` span 里（继承握手请求的 request_id）；节点间 ZMQ 命令在 `node_cmd` span 里（`request_id`、`op` 取自对端，校验不过显示为 `-` / `?`）。
- 请求 / 任务内另起的协程（sched、ACPI 关机兜底、迁移租约续期、主机纳管、guest info 刷新、DVS 成员变更、主机连接）改为 `.in_current_span()`，日志不再丢上下文。

**lictor**

- 新增 `support/logctx.py`：operation 执行期间把 `op_id`、`action` 放进 contextvar；日志 Filter 自动在每条日志末尾加 ` op_id=… action=…`。
- `OperationScheduler._execute_operation` 设置上下文；handler 在线程池执行时用 `contextvars.copy_context().run` 带过去（`run_in_executor` 不会自动复制）。本机模拟两个并发 operation，各自日志带各自 op_id、互不串。handler 自己另开的 `threading.Thread` 不带上下文。

**待处理**：ferrovirt `websocket.rs` sockjs 帧解析失败的 debug 日志带整帧内容（`body=`），应截断；ferrovirt 调用其他节点时信封里的 `request_id` 仍是新 uuid，未沿用 HTTP 请求的 request_id。

### 3.7 批次 7 改动

**审计通道**

- ferrovirt 新增 `src/audit.rs`：`audit::record` / `record_req` 以 `target: "audit"` 记录 `actor`、`action`、`object`、`result`（ok / denied / failed）、`source_ip`、`detail`；成功记 info，拒绝 / 失败记 warn。`init_tracing` 固定加 `audit=info`，不受 `RUST_LOG` 影响。查看：`journalctl -u xvirt-ferrovirt -g ' audit'`。
- 来源 IP：服务改用 `into_make_service_with_connect_info`；对端是回环地址（本机 nginx 反代）时采信 `X-Real-IP`，外部直连时用 TCP 对端地址。ZMQ 节点命令没有对端 IP，记为空。
- 覆盖：登录（成功 / 拒绝 / 失败，不记口令）、改密码、主机添加（记提交的任务号）/ 删除、IPMI 凭据设置、节点内部认证登录、节点纳管 / 解除纳管（HTTP 与 ZMQ 两条路径）、强制解除纳管、数据存储 CHAP 凭据设置、VM 控制台票据签发、guest 改密码、guest SSH 公钥添加 / 生成、磁盘访问票据签发 / 吊销。票据、口令、密钥本身不进日志。
- 未覆盖：系统没有账户增删改与权限修改接口（用户走 PAM，权限只读）；定期同步的 Bearer sync_token 校验失败未审计（避免每轮对账刷屏）；petrel 节点增删、主机启停 / 改集群、经 VM 更新设置 VNC 密码。
- fledge：带了凭据但管理员认证失败时记 `audit: admin auth failed ip=… method=… path=…`（路径里的令牌脱敏），按来源 IP 每 60 秒最多一条。成功的管理操作已由访问日志记录。

**限频**

- ferrovirt `log_ext::loop_track`：对账循环里的写失败首条 warn、持续失败每 60 秒一条（带 `suppressed`）、恢复记 info（带失败次数与时长）；用于 `host_sync` 写入、`set_connected`、`apply_host_info`、guest tools 版本、告警计数刷新、对账取主机信息与 HTTP 同步。`sync_one_host` 每轮的 “reconcile sync failed / ok” 仍未限频。
- cdp-recorder：日志核心新增 `cdp_log_rl` / `CDP_LOG_RL` / `CDP_LOGE_RL` / `CDP_LOGW_RL`（按调用点或显式 key，256 槽哈希表，锁只包查表），113 处每 IO / 轮询路径的错误改为限频（AIO 完成、位图 / 索引、级别切换、共享内存 FIFO 与自检、记录解析、备份发送、raw 内存池满与 AIO 提交阻塞、qcow2 读写与空间不足等）。“level changed” 按目标级别分别限频，不同级别的切换各有一条。
- concilium：新增 `cc_log_ratelimit` 与 `LOGW_RL` / `LOGE_RL`；gossip 帧未签名 / HMAC 失败 / 缺 boot_id / 重放、witness 帧 HMAC 失败、非成员 IP 连接按调用点限频。
- kestreld：新增 `log_rl!`；accept 出错、连接数超限、ingest 帧解析错误限频（accept 出错时 epoll 空转的 CPU 问题本身未改）。

**字段统一**

- ferrovirt 25 处 tracing 字段改名（`err` → `error`，`vm_id` / `vm_uuid` → `vm`，`host_id` / `host_uuid` → `host`）；legatus、petrel 各 1 处 `err` → `error`；fulmar 无需改。
- ferrovirt sockjs 帧解析失败的 debug 日志只记长度和前 128 个字符，含 authorization / token / passcode / password 时整段替换为 `<redacted>`。

## 4. 整改后仍待处理

- §3.3 “应改为返回错误”的点已全部改完；同节末尾列出的范围外遗留项未改。
- §3.5 列出的 cdp-recorder 既有缺陷：qcow2 两项已修（同时修了 `dirname` 改写 `q->path` 导致空间检查逐次上移到 `/`、写时复制读 backing 失败仍把未初始化缓冲区写进新簇、backing 文件名长度未校验可溢出 1024 字节数组、L2 表 / 缓冲区 / backing 句柄 / 打开失败的结构体泄漏）；其余四项也已修：`cdp_reflink_finish` curl 失败或 HTTP 非 2xx 时记 error 并返回 -1；`create_*` 标记文件已存在时直接返回 0，不再 `close(-1)`；`raw_open` 失败释放句柄并置 NULL；`backup_addr_init` 区分 `inet_pton` 返回 0 / -1，socket 创建失败或地址无效时直接返回，不再对 -1 调 `connect`。
- `qcow2_open` 以 `ICS_WO` 打开时用 `O_WRONLY`，随后 `PROT_WRITE` mmap 必然失败（EACCES）；目前无调用方使用 `ICS_WO` 打开 qcow2，未改。
- ~~`libcdplog` 库内 2 处、kestrel-store 库内 5 处 `eprintln!`~~：已改（2026-12-03）。两库各加 `diag` 模块（`set_sink` + 无宿主时整行写 stderr），kestreld / cdplog-shipd / cdplog-ublkd 启动时接到各自日志；时钟跳变为 warn，注册表 / 段损坏为 error；隔离损坏段时 rename 失败也会记录。
- ~~legatus iSCSI CHAP 密码在 argv 上~~：已改（2026-12-03），直接改写 open-iscsi 记录文件（0600 原子写），找不到记录文件时才退回 iscsiadm 并记 warn。~~petrel `cluster_multi` 任务结果返回 `auth_key`~~：已去掉（ferrovirt 走 `petrel_auth_key_sync` 取密钥）。aegis-sdk 日志中的 NBD 导出名是否等同票据待确认。
- ~~ferrovirt 跨节点调用未沿用 HTTP 请求的 request_id~~：已改（2026-12-03）。请求 id 放进 task-local，`ComputeClient`、kestrel 客户端、上传到 legatus 的 HTTP 请求带 `X-Request-Id`；由请求提交的任务与 `spawn_in_current_task` 带过去。ZMQ 命令与裸 `tokio::spawn` 不带；legatus 不读该头（关联仍靠 `operation_id`）。
- 存量中文日志：2026-12-03 已整体替换为英文——ferrovirt 52、petrel 124、concilium 73、lictor 27、cdp 3 处。保留中文的：CLI / REPL / `println!` 输出（petrel 守护进程状态行被测试脚本等待）、用户可见错误文案、（concilium 的 STONITH 报错、成员变更 / 配置重载报错、`daemon.config.reload` API 错误与 `conc` CLI 输出已于 2026-12-03 全部改为英文，concilium 源码中不再有中文字符串）。petrel `scripts/*.sh` 中匹配这些日志的 grep / 等待 / awk 模式已同步为英文（34 个脚本）。另有一批脚本等待的 scrub 降级 / 预测 / 阻尼日志早在 petrel 311cbc1 精简日志时被删或改写（脚本早已失配）：2026-12-03 在 petrel-osd 以英文恢复这些日志（`scrub adaptive degrade: throttling` / `lifted`、`scrub predictive early degrade`、`scrub prediction window adapted: a→bs`、`auto-damping: …`、启动时 `scrub adaptive degrade enabled: ETA threshold=…s (predict …s)`），13 个脚本同步；`bench_multi_hdd.sh` 改为匹配 petrel-bench 的英文输出 `AGG:` / `PER_DISK` / `VS_CEILING`。
- 全部批次均需在测试机编译并验证。

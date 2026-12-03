# xvirt 日志规范与现状审查

> 版本 v0.2（2026-12-03，v0.2 加 §3.2 批次 2）。第一部分是全平台日志现状审查（20 个子仓，只读审查 + 关键结论抽查源码核实）；第二部分是日志规范；第三部分是整改计划与进度。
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
| 3 | 失败日志：legatus 任务失败、lictor 失败返回与宽泛 except、petrel 副本写失败与 checksum、ferrovirt 回滚与状态写入 | 未开始 |
| 4 | HA 可追溯：concilium 节点离线、STONITH、自隔离判定；日志写入线程安全 | 未开始 |
| 5 | cdp-recorder 锁与日志重写；cdp-agent / cdplog 引入级别 | 未开始 |
| 6 | 上下文：ferrovirt span + request id；lictor op_id contextvar | 未开始 |
| 7 | 限频、字段统一、审计通道 | 未开始 |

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

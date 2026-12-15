# 平台与系统日志归档、容量上限与独立日志分区设计

> 版本 v0.1（2026-12-12）· 关联需求：`REQ-MON-019`（稳定性 NFR）、`REQ-INS-008`（分区布局方案）、`REQ-OPS-008`（诊断日志包收集）、`REQ-MON-010`（系统日志查看）、`REQ-SEC-014`（主机安全加固基线）
> 前置文档：[logging-standard.md](logging-standard.md)（日志格式、级别、上下文、脱敏与限频规范）

---

## 1. 背景与目标

虚拟化主机与管理中心长期运行时，异常循环报错、恶意请求或高频 IO/网络故障极易在短时间内产生数 GB 日志。若日志直接写入根分区 `/` 且缺少当日体积上限，将迅速耗尽根文件系统空间，引发 MariaDB 锁死、QEMU/Fulmar/Petrel 状态写入失败、SSH 无法登录等系统级雪崩。

现有配置（`xvirt/build-deb-xvirt/assets/xvirt.logrotate` 与 `xvirt-journald.conf`）存在四处明显缺口：
1. **无独立日志分区**：`lycan` 当前布局为 `ef02 / EFI / swap / root`，`/var/log` 与根分区 `/` 共用空间。
2. **轮转策略不达标且存在“挤掉历史归档”缺陷**：现行 `xvirt.logrotate` 仅保留 7 天、单文件 100 MiB、每日执行一次；单靠高频 `logrotate + rotate 30` 在某天刷屏时会连续轮转 30 次并**清空过去 29 天的历史归档**。
3. **覆盖不全**：`nginx`、`mariadb`、`openvswitch`、`chrony`、`scrutator`、`cdp-recorder`（`/var/log/ics/*`）、系统 `syslog`/`dpkg`/`apt`/`wtmp`/`btmp` 等日志各自沿用发行版默认规则，大多无单日体积上限。
4. **缺少单组件隔离与水位保护**：`journald` 仅有全局 `SystemMaxUse=2G`，单组件刷屏会挤出其他关键组件日志，且缺少 `/var/log` 水位告警与野日志兜底清理。

### 核心目标（硬约束）
- **独立日志分区**：全新装机强制将 `/var/log` 挂载在独立分区（故障隔离，`/var/log` 写满不影响 `/`、数据库数据目录及虚拟机运行）。
- **按日归档、最多 30 天**：每天自动将前一日日志压缩归档，最多保留最近 30 天，超期自动删除。
- **单日单文件最大 20 MiB、超出循环覆盖当日日志**：任意单个日志文件当日占用严格不超过 **20 MiB**；超出时仅循环覆盖当日最旧内容，**绝不挤占过去 29 天的历史归档名额**。
- **全覆盖**：涵盖所有 FerroStack 自研组件、系统日志（`journald` / `syslog` / 内核 / `apt` / `dpkg` / 审计）、以及全部第三方与基础设施服务（MariaDB、Nginx、QEMU/libvirt、swtpm、Open vSwitch、Chrony、UFW 等）。

---

## 2. 独立日志分区设计（`lycan` / `REQ-INS-008`）

### 2.1 分区布局变更
在现有 GPT 布局中增加独立 `/var/log` 分区（文件系统默认 `ext4`，与根分区一致）：

| 分区 | 挂载点 | 大小策略（自动模式） | 挂载选项 | 说明 |
|---|---|---|---|---|
| p1 | —（`ef02`） | 1 MiB | — | BIOS Boot |
| p2 | `/boot/efi` | 512 MiB | `umask=0077` | EFI 系统分区 |
| p3 | `swap` | 既有策略 | — | 交换分区 |
| **p4（新增）** | **`/var/log`** | **按系统盘容量自适应（见下表）** | **`defaults,nosuid,nodev,noexec`** | **独立日志分区（防写爆影响根分区，兼顾 CIS 安全基线）** |
| p5 | `/` | 既有策略 | `defaults` | 根分区 |
| p6（可选） | 本地存储池 | 剩余空间 | — | Fulmar 本地存储池 |

### 2.2 自适应容量与可配置项
| 系统盘总容量 | 自动模式 `/var/log` 默认大小 | 允许自定义下限 |
|---|---|---|
| `< 64 GiB`（测试/小型虚机） | `2 GiB` | `1 GiB` |
| `64 GiB ~ < 256 GiB` | `10 GiB` | `2 GiB` |
| `≥ 256 GiB`（生产物理机） | `20 GiB` | `2 GiB` |

- **交互安装（TUI）**：在「自定义分区」中暴露 `log_size` 配置项（默认采用上述自适应值，允许用户调大或在不低于下限范围内调整）。
- **无人值守应答文件（`answers.yaml`）**：新增可选字段 `disk.log_size_gb`（缺省时按上表自适应，完全向后兼容存量应答文件）。
- **升级兼容（已安装旧主机）**：
  - 升级不强制在线重分区（避免风险）；
  - `xvirt-init` 与健康巡检检测 `mountpoint -q /var/log`，若未独立挂载则在主机告警/诊断中给出 `warn` 提示（建议重装或维护窗口迁移至独立盘/LVM LV），但仍**无条件生效**全部 20 MiB/日循环覆盖、30 天归档与 journald 配额规则。

### 2.3 容量预算校核（10 GiB `/var/log` 基准）
- 全平台约 25–30 个日志流 × 单日峰值 20 MiB ≈ **500–600 MiB**（活动日空间）；
- 30 天历史日归档（文本日志 gzip 压缩率通常 7:1–10:1，单日归档约 2–3 MiB）× 30 日志流 ≈ **1.8–2.7 GiB**（即使全部压缩率仅 2:1，也 ≤ 9 GiB，再配水位告警与紧急裁剪兜底）；
- `systemd-journald` 持久化（`/var/log/journal`）：按 `/var/log` 分区总容量动态封顶 `min(2G, 分区容量 × 20%)`，并强制 `SystemKeepFree=15%`。

---

## 3. “单日 20 MiB 循环覆盖 + 30 天按日归档”核心机制

### 3.1 为何不能仅用传统 `logrotate`
传统 `logrotate` 存在两个致命缺陷：
1. `daily` 模式下每天仅触发一次，突发性日志风暴可在几分钟内写出数 GB；
2. 若缩短 `logrotate.timer` 为分钟级并配合 `maxsize 20M` + `rotate 30`，单日内触发 30 次轮转就会**瞬间挤掉全部 29 天历史归档**。

### 3.2 双层解耦设计：当日环形槽 × 跨天日归档
将**当日体积控制**与**跨天 30 天归档**彻底解耦为两套独立状态：

```
/var/log/<service>/
├── <name>.log                  # 当日活动写入文件（单槽上限 10 MiB）
├── <name>.log.ring1            # 当日循环覆盖槽（单槽上限 10 MiB，满即覆写）
└── archive/
    ├── <name>-20261211.log.gz  # 按日归档（合并 ring1 + active 后 gzip，最多保留 30 份）
    ├── <name>-20261210.log.gz
    └── ...（≤ 30 天，超期自动删除）
```

1. **当日循环覆盖（严格 ≤ 20 MiB/天/文件）**：
   - 每个受控日志文件由「活动槽 `<name>.log`（≤ 10 MiB）+ 当日上一片 `<name>.log.ring1`（≤ 10 MiB）」组成两段当日环形缓冲，当日总占用严格 **≤ 20 MiB**，始终完整保留当日**最新 10–20 MiB** 的连续日志。
   - **即时触发（针对高吞吐流）**：所有经 `rsyslog` 分发的组件/系统日志通过 `rsyslog` `$outchannel`（阈值 `10485760` 字节）在写入超过 10 MiB 时**同步触发**环形切换脚本（`mv <name>.log <name>.log.ring1` 并重置活动文件），零延迟拦截日志风暴。
   - **高频守护（针对直接写文件的外部服务）**：`xvirt-log-guard.timer` 每 **1 分钟** 扫描全部登记日志文件及 `/var/log` 下的兜底规则：
     - 若活动文件 ≥ 10 MiB：按服务类型安全切换至 `.ring1`（覆盖当日旧 `.ring1`），并通过信号重开句柄（Nginx `USR1`、MariaDB `FLUSH ERROR LOGS` / `SIGHUP`、rsyslog `HUP`、OVS `vlog/reopen`）或 `copytruncate`（QEMU、swtpm、外部无重开信号进程）；
     - 若极端暴涨导致活动文件在单分钟内超过 20 MiB：立即截断仅保留末尾 10 MiB 到 `.ring1` 并清空活动文件，确保瞬间回落到 20 MiB 以内。
2. **每日自动归档与 30 天保留（`xvirt-log-archive.timer`，每日 00:05 执行）**：
   - 将当日 `ring1`（若存在）与活动文件按时间顺序合并（合并前总大小 ≤ 20 MiB），以 `gzip` 压缩落盘至同级 `archive/<name>-YYYYMMDD.log.gz`（使用昨日日期），再清空/重开活动文件并删除 `ring1`。
   - 清理 `archive/` 下超过 **30 天**（或按日期排序超过 30 个）的归档文件。
   - **关键不变量**：当日无论循环覆盖多少次，永远只覆写 `.ring1`，**绝对不会删除 `archive/` 中的任何历史日归档**。

### 3.3 与既有 `logging-standard.md` 的协同
- FerroStack 自研守护进程**继续遵循** [logging-standard.md](logging-standard.md) §2.1：进程只写 `stderr -> systemd-journald`（保持线程安全、无自写轮转 bug、保留 `<N>` 优先级与 `journalctl` 排障体验）。
- 在系统层通过统一的 **`rsyslog`（`imjournal` + `_SYSTEMD_UNIT` 路由 + `$outchannel` 10 MiB 环形触发）** 将各组件日志实时落地至 `/var/log/xvirt/<component>.log`，统一纳入上述「20 MiB/日循环覆盖 + 30 天按日压缩归档」体系。
- `systemd-journald` 自身配置同步收紧（`/etc/systemd/journald.conf.d/xvirt.conf`）：
  ```ini
  [Journal]
  Storage=persistent
  Compress=yes
  SystemMaxUse=2G          # xvirt-init 按 /var/log 分区容量动态写为 min(2G, 分区×20%)
  SystemKeepFree=15%
  SystemMaxFileSize=20M
  MaxFileSec=1day
  MaxRetentionSec=30day
  RuntimeMaxUse=128M
  RateLimitIntervalSec=30s
  RateLimitBurst=10000
  ```
  - 既满足 `journald` 自身按日切分、单文件 20 MiB、最多保留 30 天、超限自动循环覆盖，又防止单一刷屏组件挤占全部 journal 配额。

---

## 4. 全量日志纳管清单

所有日志均统一执行「**单文件当日最大 20 MiB（超出循环覆盖当日日志）+ 按日自动压缩归档 + 最多保留 30 天**」策略：

### 4.1 FerroStack 自研组件
| 组件 / 服务 | 来源 | 落盘路径 | 切换方式 |
|---|---|---|---|
| `ferrovirt`（含独立 `audit` 通道） | journald (`xvirt-ferrovirt.service`) | `/var/log/xvirt/ferrovirt.log`、`/var/log/xvirt/audit.log` | rsyslog outchannel + 每日归档 |
| `legatus` | journald (`xvirt-legatus.service`) | `/var/log/xvirt/legatus.log` | rsyslog outchannel + 每日归档 |
| `lictor` (`lictord`) | journald (`xvirt-lictor.service`) | `/var/log/xvirt/lictor.log` | rsyslog outchannel + 每日归档 |
| `praesidium` / `praesidium-arbiter` | journald | `/var/log/xvirt/praesidium.log`、`/var/log/xvirt/praesidium-arbiter.log` | rsyslog outchannel + 每日归档 |
| `fulmar` (`fulmard@*`) | journald | `/var/log/xvirt/fulmar.log` | rsyslog outchannel + 每日归档 |
| `petrel` (`mon`/`osd`/`agent`) | journald + 文件 | `/var/log/xvirt/petrel.log`、`/var/log/petrel-*.log` | rsyslog outchannel / copytruncate |
| `concilium` (`conciliumd`) | journald | `/var/log/xvirt/concilium.log` | rsyslog outchannel + 每日归档 |
| `kestrel` (`kestreld`) | journald | `/var/log/xvirt/kestrel.log` | rsyslog outchannel + 每日归档 |
| `scrutator` (`scrutatord`) | journald + 目录 | `/var/log/scrutator/*.log` | rsyslog outchannel / copytruncate |
| `cdp`（`cdp-recorder`/`shipd`/`ublkd`/`sink`） | journald + `/var/log/ics/*` | `/var/log/xvirt/cdp.log`、`/var/log/ics/**/*.log`（整改 `cdp-recorder` 落盘路径与 20M/30d 规则） | rsyslog outchannel / 原生或 guard |
| `xvirt-init` / `xvirt-dcui` / `fledge` / `vm-shutdown` | journald + 文件 | `/var/log/xvirt/init.log`、`/var/log/xvirt/dcui.log`、`/var/log/xvirt/fledge.log` | rsyslog outchannel / copytruncate |
| 历史遗留 `hyper-agent`（如存在） | 文件 | `/var/log/lrm.log` | copytruncate |

### 4.2 虚拟机运行时日志
| 组件 | 路径 | 切换方式 | 说明 |
|---|---|---|---|
| QEMU 每台 VM 日志 | `/var/log/libvirt/qemu/*.log`、`/var/log/lictor/*.log` | `copytruncate`（`xvirt-log-guard`） | 单 VM 单日 ≤ 20 MiB，防单个异常客户机串口/QEMU stderr 刷爆 |
| swtpm | `/var/log/xvirt/swtpm/*.log` | `copytruncate` | 单实例单日 ≤ 20 MiB |

### 4.3 操作系统基础日志
| 日志类型 | 路径 | 切换方式 | 说明 |
|---|---|---|---|
| `systemd-journald` | `/var/log/journal/` | 原生 `journald.conf.d/xvirt.conf` | `MaxFileSec=1day`、`SystemMaxFileSize=20M`、`MaxRetentionSec=30day`、`SystemMaxUse≤20%` |
| 系统 syslog / 内核 / 认证 / 防火墙 | `/var/log/syslog`、`/var/log/kern.log`、`/var/log/auth.log`、`/var/log/ufw.log`、`/var/log/daemon.log` | `rsyslog` outchannel + 每日归档 | 统一 20 MiB/日循环覆盖 + 30 天归档，覆盖发行版默认 `/etc/logrotate.d/rsyslog` |
| 包管理与系统审计 | `/var/log/dpkg.log`、`/var/log/apt/*.log`、`/var/log/unattended-upgrades/*.log`、`/var/log/audit/audit.log` | guard / `auditd` `max_log_file=20` + 每日归档 | 覆盖默认配置，统一 30 天上限 |
| 登录二进制日志 | `/var/log/wtmp`、`/var/log/btmp`、`/var/log/lastlog` | 每日归档 + 20 MiB 上限 | 防止暴力破解写爆 `btmp` |

### 4.4 数据库、Web 与其他系统服务
| 服务 | 路径 | 切换方式 | 特别注意 |
|---|---|---|---|
| **MariaDB / MySQL** | `/var/log/mysql/error.log`、`/var/log/mysql/mariadb-slow.log`、`/var/log/mysql/general.log` | `xvirt-log-guard` + `mariadb-admin flush-logs`（或 `SIGHUP`） | **强制检查 binlog**：在 `/etc/mysql/mariadb.conf.d/90-xvirt-log.cnf` 中默认关闭非必要 `general_log`；若启用 `log_bin`，必须配置 `max_binlog_size=100M`、`binlog_expire_logs_seconds=604800`（7 天），防止 `/var/lib/mysql/` 绕过 `/var/log` 写爆根分区 |
| **Nginx** | `/var/log/nginx/access.log`、`/var/log/nginx/error.log` | `xvirt-log-guard` + `kill -USR1 $(cat /run/nginx.pid)` | 接管/覆盖发行版默认 `/etc/logrotate.d/nginx`（默认无 `maxsize` 且仅 14 天） |
| **Open vSwitch** | `/var/log/openvswitch/*.log` | `xvirt-log-guard` + `ovs-appctl vlog/reopen` | 覆盖默认配置，防止高频流表/网桥事件刷爆 |
| **Chrony / Dnsmasq / 其他** | `/var/log/chrony/*.log`、`/var/log/dnsmasq*.log` 及 `/var/log/**/*.log` 兜底规则 | 服务重开信号或 `copytruncate` | 兜底扫描 `/var/log` 下任何未显式登记但体积超 20 MiB 的普通 `.log` 文件，一律触发环形截断并记告警 |

---

## 5. 水位保护、监控告警与诊断协同

1. **`/var/log` 分区水位监控与自动应急保护**：
   - `xvirt-log-guard.timer`（每分钟）检查 `/var/log` 挂载点使用率并上报 Kestrel 指标：
     - **≥ 75%**：产生 `warning` 告警（接入现有主机告警体系）；
     - **≥ 85%**：产生 `critical` 告警，自动触发应急回收：按最旧优先清理 `archive/` 中超出最近 7 天的归档 + `journalctl --vacuum-size` 收缩至 `SystemMaxUse` 的 50%，直至水位回落至 75% 以下；
     - **≥ 95%**：对所有非审计活动日志执行强制保留末尾 2 MiB 截断，并记录应急事件。
2. **与 `REQ-OPS-008`（诊断日志包收集）协同**：
   - 诊断包收集工具按统一目录 `/var/log/xvirt/`、`/var/log/nginx/`、`/var/log/mysql/`、`/var/log/libvirt/qemu/` 及对应 `archive/` 自动按时间窗口打包，不再散落猜测路径。
3. **与发行版原生 `logrotate` 冲突规避**：
   - 所有纳管服务的既有 `/etc/logrotate.d/<svc>` 由 `xvirt-init` 统一接管（或由统一归档器替代），避免 `logrotate` 与 `xvirt-log-archive` 双重轮转导致丢日志或文件名冲突。

---

## 6. 验证与测试要点（对应 `REQ-MON-019` AC）

1. **独立分区验证**：新装机（含自动安装、全盘、自定义与应答文件）重启后，`findmnt -n /var/log` 为独立块设备分区且带 `nosuid,nodev,noexec`；向 `/var/log` 灌满至 100% 时，根分区 `/` 写入、MariaDB 读写、Nginx 登录与虚拟机运行完全不受影响。
2. **当日 20 MiB 循环覆盖验证**：向任一组件日志、系统日志、Nginx access.log、MariaDB error.log 连续注入 60 MiB 测试日志，验证当日该日志总占用（活动文件 + `.ring1`）始终 ≤ 20 MiB，且保留最新尾部记录；同时预先存在的 30 天历史归档文件**零丢失**。
3. **按日归档与 30 天清理验证**：模拟跨日触发归档任务 35 次，验证每日自动生成 `.gz` 归档，第 31 天起最旧归档自动删除，目录中始终 ≤ 30 份。
4. **journald 与 MariaDB binlog 验证**：验证 `journald` `MaxFileSec=1day`、`SystemMaxFileSize=20M`、`MaxRetentionSec=30day`、`SystemMaxUse` 生效；验证 MariaDB 默认不产生无界 `general_log` / `binlog`。
5. **水位告警与应急清理验证**：将独立 `/var/log` 填充至 86%，验证触发告警且应急清理自动释放旧归档使水位回落。
6. **存量主机升级兼容验证**：在无独立 `/var/log` 分区的既有节点安装升级包，验证升级不中断服务、全部 20 MiB/日 + 30 天归档规则生效，且巡检明确提示 `/var/log` 非独立分区。

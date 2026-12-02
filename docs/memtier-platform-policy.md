# 内存分层的平台实现：谁来决定换出、换多少、什么时候换回

> 日期：2026-11-29
> 读者：已经读过 `memtier-how-it-works.md`、知道 QEMU 这一层怎么工作的人
> 范围：平台（ferrovirt、hyper-agent、lictor）怎么把 QEMU 的分层能力自动用起来
> 依据：`hyper-agent/hyper_agent/support/memtier/controller.py`、`write_budget.py`、`hyper_agent/vm/guest.py`、`lictor/lictor/vm/guest.py`、`ferrovirt/src/service/resource_plan.rs` 的当前代码
> 说明：全部来自读代码，没有在测试机上运行。第 8 节列的问题是读代码得出的，需要实测确认

## 0. 一页结论

- **平台上不是 QEMU 自己看 PSI 决定换不换，而是 hyper-agent 里的一个主机级总控统一决定。** 总控每 5 秒算一次，把结果经 lictor 用 `x-memtier-set-policy` 下发给每台 VM 的 QEMU。
- **总控看三个信号，取最严重的一个作为压力值**：宿主机 PSI、宿主机可用内存占比、VM 池内存占预算的比例。
- **总控有三个状态**：
  - 有压力 → **换出**：把每台 VM 的 `psi-trigger` 设成 0（现在就换），并按压力和优先级算出常驻下限。
  - 很宽裕 → **回血**：停止换出，抬高目标常驻量，让 QEMU 主动换回。
  - 两者之间 → **死区**：停止换出，也不主动换回，只有客户机访问时的被动换入。
- **换出比例不是人工设的**，是总控按“压力 × VM 优先级”算出来的。人能设的是每台 VM 的优先级（高、普通、低）和主机的几条水位线。
- **换入**：被动换入始终有效；“回血”状态下的主动换回按代码只能拉回最近约 25 秒换出的页，实际作用很有限（见 8.1）。

```
             可用内存 < 低水位，或 PSI 高，或 VM 池超预算 80%
                    ┌───────────────────────┐
                    ▼                       │
  ┌────────┐   ┌────────┐   可用内存 > 高水位   ┌────────┐
  │  换出  │◀──│  死区  │────────────────────▶│  回血  │
  └────────┘──▶└────────┘◀────────────────────└────────┘
       压力消失                可用内存回落到高水位以下
```

## 1. 组成和数据流

| 组件 | 在分层里做什么 |
|---|---|
| 前端、ferrovirt | 创建或编辑 VM 时接收分层开关、预设、优先级；做互斥校验；把配置落库并下发给主机 |
| hyper-agent（建 VM 时） | 准备后端（卷或文件），写 VM 目录下的 `memtier.json` |
| lictor（VM 启动时） | VM 启动后读 `memtier.json`，发 `x-memtier-enable` 开启分层 |
| hyper-agent 总控线程 | 每 5 秒：读宿主机信号 → 算每台 VM 的参数 → 经 lictor 下发 |
| lictor（运行中） | 持有 QMP 连接，提供 `memtier_query`、`memtier_set_policy`、`memtier_disable` 三个动作 |
| QEMU | 在总控给定的边界内执行换出和换入 |

一次完整的流程：

```
创建 VM（带 memtier 配置）
   │  ferrovirt：校验互斥 → 落库 → 下发
   ▼
hyper-agent：准备后端 → 写 /datastore/<存储>/<uuid>/memtier.json
   │
   ▼  VM 开机
lictor：启动 QEMU → 读 memtier.json → x-memtier-enable(path, policy, tunables)
   │
   ▼  之后每 5 秒
hyper-agent 总控：读 PSI、可用内存、VM 池占用
   │                → 算出状态（换出 / 死区 / 回血）
   │                → 对每台开了分层的 VM 算一组参数
   ▼
lictor：x-memtier-set-policy(tunables)  →  QEMU 按新参数换出或换回
```

## 2. 一台 VM 怎么开启分层

### 2.1 配置项

创建或编辑 VM 时在请求里带 `memtier` 对象，ferrovirt 落到 `vm_config` 表的四列：

| 请求字段 | 库里的列 | 意思 |
|---|---|---|
| `enabled` | `memtier_enabled` | 是否开启 |
| `policy` | `memtier_policy` | 预设：`conservative`、`balanced`（默认）、`aggressive` |
| `priority` | `memtier_priority` | 优先级：`high`、`normal`、`low`。不给时按预设推：保守 → 高，均衡 → 普通，激进 → 低 |
| `path` | `memtier_backing_path` | 后端路径。不给时自动准备，见 2.3 |

### 2.2 互斥校验

分层要求客户机内存是普通的 4K 匿名内存，所以下面这些组合在创建和编辑时会被拒绝：

- 分层 + petrel 盘（petrel 盘走 vhost-user，要求内存是共享 memfd）；
- 分层 + VFIO / PCI / SR-IOV 直通设备；
- 分层 + 大页内存后端。

运行中给开了分层的 VM 热插直通设备也会被拒绝。

### 2.3 后端怎么准备

没有显式给路径时，hyper-agent 按下面的顺序选（`hyper_agent/vm/guest.py:384-428`）：

1. **本机有 petrel 集群**：建一个和 VM 内存一样大的 petrel 卷。VM 启动时 lictor 把它挂成本机的 `/dev/ublkbN` 并建一个固定名字的软链，QEMU 用软链当后端。好处是在线迁移时冷页留在共享卷上不用传。
2. **否则**：在 VM 目录里建一个和 VM 内存一样大的文件 `memtier-backing.raw`。在 fulmar 上经控制接口建成厚置备的固定文件，在其他文件系统上用 `fallocate`。

注意 1 和 2.2 不矛盾：VM 自己的磁盘不能是 petrel 盘，但分层的后端可以是 petrel 卷。

### 2.4 `memtier.json`

写在 VM 目录下，是 lictor 和总控的共同依据：

```json
{
  "enabled": true,
  "policy": "balanced",
  "priority": "normal",
  "path": "/datastore/ds1/<uuid>/memtier-backing.raw",
  "tunables": {}
}
```

后端是 petrel 卷时多三个字段：`backing_kind`、`backing_vol`、`backing_size`。

### 2.5 VM 启动时

lictor 在 QEMU 起来之后读这个文件，发 `x-memtier-enable`，参数是路径、预设和文件里的 `tunables`。失败只记日志，不影响开机：VM 照常运行，只是没有分层。

从内存快照恢复的 VM，QEMU 加载快照时已经自己开启了分层，lictor 这时只用 `x-memtier-set-policy` 重放一遍预设和参数。

## 3. 总控读哪些信号

总控是 hyper-agent 里的一个后台线程，每 5 秒跑一次（`XVIRT_MEMTIER_INTERVAL`）。它不依赖集群状态，节点和集群失联时照常工作。

### 3.1 三个压力来源

| 来源 | 从哪读 | 怎么折成 0 到 1 |
|---|---|---|
| 宿主机 PSI | `/proc/pressure/memory` 的 `some avg10` | `PSI ÷ psi_high`。`psi_high` 默认 10，即 PSI 到 10 就算满压力 |
| 宿主机可用内存 | `/proc/meminfo` 的 `MemAvailable ÷ MemTotal` | 可用占比低于低水位才计压：`(低水位 − 可用占比) ÷ 低水位`。低水位默认 10% |
| VM 池占用 | `machine.slice` 的 `memory.current ÷ 资源规划里的 VM 内存预算` | 占到预算的 80% 开始计压，100% 时为 1：`(占比 − 0.8) ÷ 0.2`。没有资源规划时不计 |

**压力值 = 三者里最大的那个**，再限制在 0 到 1 之间。

几个例子（默认水位）：

| 宿主机情况 | 三个分量 | 压力值 |
|---|---|---:|
| 可用内存 30%，PSI 0 | 0、0、0 | 0 |
| 可用内存 5%，PSI 0 | 0、0.5、0 | 0.5 |
| 可用内存 20%，PSI 5 | 0.5、0、0 | 0.5 |
| 可用内存 2%，PSI 12 | 1（封顶）、0.8、0 | 1 |
| 可用内存 40%，VM 池占预算 90% | 0、0、0.5 | 0.5 |

### 3.2 富余值

用于判断能不能回血：

```
可用占比 > 高水位 时：富余值 = (可用占比 − 高水位) ÷ (100 − 高水位)
否则：富余值 = 0
```

高水位默认 50%。例如可用内存 75% 时，富余值 = (75 − 50) ÷ 50 = 0.5。

VM 池已经超预算（上表第三个来源大于 0）时，富余值强制为 0，即使可用内存很多也不回血。

### 3.3 水位线从哪来

| 参数 | 默认 | 环境变量 | 资源规划字段（优先） |
|---|---:|---|---|
| 低水位（换出水位） | 10% | `XVIRT_MEMTIER_FREE_LOW_PCT` | `memory_tiering.evict_watermark_pct` |
| 高水位（回血水位） | 50% | `XVIRT_MEMTIER_FREE_HIGH_PCT` | `memory_tiering.swapback_watermark_pct` |
| PSI 满刻度 | 10 | `XVIRT_MEMTIER_PSI_HIGH` | `memory_tiering.psi_high` |
| VM 内存预算 | 无 | — | `memory.vm_budget_mb` |
| 每天写入预算 | 0（不限） | `XVIRT_MEMTIER_WRITE_BUDGET_GB_PER_DAY` | `memory_tiering.write_budget_gb_per_day` |

主机有资源规划时用规划里的值，否则用环境变量或默认值。高水位必须大于低水位，否则总控自动取“低水位 + 5”。

低水位和高水位之间是死区。它的作用是防止“刚换出就回血、刚回血又换出”地来回抖动。

## 4. 总控怎么决定：三个状态

压力值和富余值不会同时大于 0（中间隔着死区），所以每一拍恰好处于一个状态。**同一台主机上所有开了分层的 VM 处于同一个状态**，区别只在各自的优先级。

### 4.1 按优先级的基准值

| 优先级 | 基准常驻占比 | 换出速率上限 | 回血权重 | 回血速率上限 |
|---|---:|---:|---:|---:|
| 高 | 75% | 256 MB/s | 1.0 | 512 MB/s |
| 普通 | 50% | 512 MB/s | 0.6 | 256 MB/s |
| 低 | 25% | 1024 MB/s | 0.3 | 128 MB/s |

思路是：优先级越低，越先被换出、换得越深、换得越快，回血时回得越少越慢。

### 4.2 状态一：换出（压力值 > 0）

对每台 VM 下发：

| 参数 | 值 | 意思 |
|---|---|---|
| `psi-trigger` | 0 | 让 QEMU 不再看 PSI，现在就换 |
| `min-resident-mb` | `内存 × 基准占比 × (1 − 0.8 × 压力值)`，不低于 64 | 压力越大，下限压得越低 |
| `max-evict-mbps` | 按优先级，见上表（可能再被写入预算压低） | |
| `target-resident-mb` | 等于下限 | 关掉主动换回 |
| `swapin-watermark` | 0 | 关掉主动换回 |

也就是说，**“换出比例”是这样算出来的**：

```
常驻下限占比 = 基准占比 × (1 − 0.8 × 压力值)
最大换出比例 = 1 − 常驻下限占比
```

| 压力值 | 高优先级的常驻下限 | 普通 | 低 |
|---:|---:|---:|---:|
| 刚大于 0 | 75% | 50% | 25% |
| 0.25 | 60% | 40% | 20% |
| 0.5 | 45% | 30% | 15% |
| 0.75 | 30% | 20% | 10% |
| 1.0 | 15% | 10% | 5% |

以一台 16 GB、普通优先级的 VM 为例：压力值 0.5 时下限是 16384 × 0.5 × 0.6 ≈ 4915 MB，最多换出约 70%；压力值 1 时下限约 1638 MB，最多换出约 90%。

注意一个不连续的地方：压力值从 0 变成任意正数的一瞬间，下限就从“不换”直接跳到基准占比（普通优先级是 50%）。压力是逐步加深下限的，但第一步就是一大步。

### 4.3 状态二：回血（富余值 > 0）

| 参数 | 值 | 意思 |
|---|---|---|
| `psi-trigger` | 100 | 停止换出 |
| `min-resident-mb` | `内存 × 基准占比` | 恢复成基准下限 |
| `target-resident-mb` | `基准下限 + (内存 − 基准下限) × 富余值 × 回血权重` | 让 QEMU 主动换回到这个量 |
| `swapin-watermark` | 50 | 宿主机 PSI 低于 50 就允许主动换回 |
| `max-swapin-mbps` | 按优先级，见上表 | |

例子：16 GB 普通优先级，可用内存 75%（富余值 0.5）：目标 = 8192 + 8192 × 0.5 × 0.6 ≈ 10650 MB。

### 4.4 状态三：死区（两者都是 0）

| 参数 | 值 |
|---|---|
| `psi-trigger` | 100（停止换出） |
| `min-resident-mb` | `内存 × 基准占比` |
| `target-resident-mb` | 等于下限（不主动换回） |

这时只有被动换入：客户机访问到哪一页，哪一页回来。

### 4.5 和 QEMU 预设的关系

在平台上，总控每 5 秒都会覆盖 `psi-trigger`、`min-resident-mb`、`max-evict-mbps`、`target-resident-mb`、`swapin-watermark`、`max-swapin-mbps` 这六项。所以：

- 预设里的 PSI 门槛（20 / 10 / 2）和常驻下限（75% / 50% / 25%）**在平台上不生效**，只在总控下发第一拍之前的几秒内有效。
- 预设仍然起作用的是冷页判定的参数：`cold-runs`、`cooldown-ms`。
- 预设还决定没有显式设优先级时的默认优先级。
- `memtier.json` 里 `tunables` 写的这六项同样会被覆盖；写其他项（如 `idle-streak`、`hysteresis-mb`）会保留。

## 5. 换入在平台上怎么发生

| 方式 | 什么时候发生 | 平台上的实际效果 |
|---|---|---|
| 被动换入 | 客户机访问到已换出的页 | 始终有效，是内存回来的主要途径 |
| 主动换回 | 总控处于回血状态 | 按代码只能拉回最近约 25.6 秒内换出的页，见 8.1 |
| 全部读回 | lictor 的 `memtier_disable` 动作 | 全部回来，耗时和已换出量成正比。ferrovirt 目前没有调用这个动作的入口；在界面上关闭分层开关是编辑 VM 配置，要关机后才能改，下次开机不再开启分层 |

**把水位调低或压力消失，不会让已换出的页自动回来。** 压力消失后状态变成死区，换出停止，已换出的页留在后端，直到客户机访问。

## 6. 盘的写入预算

换出的每个字节都消耗后端盘的写入寿命。总控可以按盘设每天的写入预算（`write_budget_gb_per_day`，0 表示不限）：

- 按后端所在的整块盘记账，读的是 `/sys/block/<盘>/stat` 的累计写入量，所以同一块盘上其他写入也算在内。
- 允许的平均速率 = 当天剩余预算 ÷ 当天剩余秒数，再按优先级分给这块盘上的各台 VM，作为各自 `max-evict-mbps` 的上限。
- 预算用完后仍保留一个最低速率（默认 8 MB/s），不会把换出完全卡死。
- **压力值达到 0.9 时忽略预算**：宁可多磨损盘，也不让宿主机内存耗尽。

详见 `memtier-nvme-wear.md`。

## 7. 在平台上怎么看、怎么验证

### 7.1 看状态

| 想看什么 | 接口 |
|---|---|
| 一台主机的总控状态和每台 VM 的档位 | `GET /api/vcenter/host/{host}/memory-tiering` |
| 一台 VM 的分层统计 | `GET /api/vcenter/vm/{vm}/memtier` |

主机接口返回的 `controller` 里有：

| 字段 | 意思 |
|---|---|
| `state` | 当前状态：`evict`（换出）、`swapback`（回血）、`idle`（死区） |
| `pressure`、`headroom` | 压力值和富余值 |
| `psi`、`free_pct` | 宿主机 PSI 和可用内存占比 |
| `budget_pressure` | VM 池占预算折算的压力分量 |
| `watermarks` | 当前生效的水位线，以及是否来自资源规划 |
| `vms.<uuid>.priority`、`.tunables` | 这台 VM 的优先级和本拍下发的参数 |
| `vms.<uuid>.regions` | QEMU 返回的统计（常驻、已换出等） |
| `write_budget` | 写入预算和每块盘的记账 |

监控里每台开了分层的 VM 有一个 `vmtier/<uuid>` 对象，带常驻量、已换出量、后端用量、换出速率、被动换入次数。

主机上也可以直接看原始信号：

```bash
cat /proc/pressure/memory
grep -E 'MemTotal|MemAvailable' /proc/meminfo
cat /sys/fs/cgroup/machine.slice/memory.current
cat /datastore/*/<uuid>/memtier.json
journalctl -u xvirt-hyper-agent | grep -i memtier      # 总控启动日志和告警
```

### 7.2 验证步骤

在测试集群的一台主机上做。前提：主机上有一台开了分层的 VM 在运行，客户机里按 `memtier-how-it-works.md` 6.3 的方法造好一块冷数据并记下校验和。

**步骤一：确认分层已开启，总控在跑。**

- 查主机接口，`controller.vms` 里应有这台 VM，`regions` 非空。
- 宿主机空闲时 `state` 应为 `idle`（可用内存在 10% 到 50% 之间）或 `swapback`（高于 50%），下发的 `psi-trigger` 应为 100。
- VM 的“已换出”应为 0 或不增长。

**步骤二：制造压力，看进入换出状态。**

在主机上占内存，让可用内存降到 10% 以下（只在测试机上做）：

```bash
stress-ng --vm 4 --vm-bytes 92% --vm-keep --timeout 180s
```

每 5 秒查一次主机接口。预期：

- `free_pct` 降到 10 以下后，`state` 变成 `evict`，`pressure` 大于 0。
- 这台 VM 的 `tunables` 里 `psi-trigger` 变成 0，`min-resident-mb` 等于 `内存 × 基准占比 × (1 − 0.8 × pressure)`。用 4.2 的公式手算一遍，应该对得上。
- VM 的“已换出”开始增长，“常驻”向下限靠近。

**步骤三：比较优先级。**

同一台主机上放三台内存相同、优先级分别为高、普通、低的 VM，重复步骤二。预期同一时刻下发的 `min-resident-mb` 之比约为 3 : 2 : 1，低优先级的换出速率上限最高。

**步骤四：撤掉压力，看进入死区。**

`stress-ng` 结束后，预期：

- `state` 回到 `idle` 或 `swapback`，`psi-trigger` 变回 100。
- “已换出”停止增长，**但不会自己下降**。

**步骤五：被动换入和数据正确性。**

在客户机里读那块冷数据并比较校验和。预期校验和一致；VM 的“被动换入”次数增长，“常驻”回升。

**步骤六：回血。**

让主机可用内存高于 50%（例如关掉其他 VM）。预期 `state` 变成 `swapback`，`target-resident-mb` 高于 `min-resident-mb`。然后观察 VM 的“主动换回”计数是否增长。按 8.1 的分析，如果距离上次换出已经超过约 25 秒，它基本不会增长。**这一步的实测结果请记下来**，它决定 8.1 是不是需要改。

**步骤七：改水位线。**

在资源规划里把换出水位从 10% 改成 30%，应用后查主机接口的 `watermarks`，确认生效且 `from_plan` 为真。此时可用内存低于 30% 就应进入换出状态。

**步骤八：总控停掉时的行为。**

在换出状态下停掉 hyper-agent，观察 VM 是否继续按最后一次下发的参数换出（按 8.3 的分析会）。恢复 hyper-agent 后确认总控重新接管。

## 8. 读代码发现的问题和待定事项

这些都没有实测，列出来供验证和决定。

### 8.1 回血基本拉不回东西

> 2026-12-03 已闭环（MT-01）：QEMU `memtier_swapback_tick` 在近期 `recall` 环（25.6 秒窗口）扫完仍有剩余额度且常驻低于 `target-resident-mb` 时，新增第二阶段 `swapback_cursor` 轮询扫描已换出页并主动读回，不再受 25.6 秒时间窗限制。

QEMU 的主动换回原实现只处理最近 256 个 100 毫秒周期（约 25.6 秒）内换出的页（`qemu-fulmar/memtier/memtier-int.h:50-51`、`worker.c:818-820`）。

平台从“换出”进入“回血”需要可用内存从 10% 以下涨到 50% 以上。这通常是因为关掉了一些 VM，距离上一次换出往往已经不止 25 秒。此时总控虽然下发了更高的目标常驻量，QEMU 找不到“最近换出”的页，什么也拉不回来。

### 8.2 换出比例不能按 VM 直接指定

> 2026-12-02 已闭环（MT-02）：REQ-RES-015 分层模板已实现，可以按模板（含固定比例模式 `fixed`）或 VM 覆盖设最大换出比例和常驻保底，见 `memtier-config-requirements.md` §8。总控已从 hyper-agent 移到 legatus（`legatus/crates/legatus/src/modules/memtier_ctrl/`）。

人能设的只有优先级（三档）和主机水位线。没有“这台 VM 最多换出 30%”或“这台 VM 至少保留 8 GB”这样的设置。基准占比（75% / 50% / 25%）和压力加深系数（0.8）是写死在代码里的常量。

### 8.3 总控停掉后 QEMU 保持最后一次的参数

> 2026-12-03 已闭环（MT-03）：QEMU 新增 `policy-lease-sec` 租约与 `lease-expired` 状态，legatus 下发参数时附带租约并周期续期；总控停掉或失联超时后，QEMU 自动将动态下发目标退回 `policy` 预设的自主 PSI 水位线策略，总控恢复后自动接管。

QEMU 原实现只执行最后一次收到的参数。总控停掉或卡住时：

- 如果最后一拍是换出状态（`psi-trigger` 为 0），QEMU 会继续换出到当时的下限，之后即使压力消失也不会停止换出冷页；
- 如果最后一拍是死区或回血状态（`psi-trigger` 为 100），之后宿主机再有压力也不会换出。

### 8.4 进入换出状态的第一步很大

> 2026-12-03 已闭环（MT-04）：legatus `evict_floor_frac` 改为从 100% 常驻出发的两段连续斜坡（`0 -> 0.25` 平滑过渡到优先级基准，`0.25 -> 1.0` 过渡到最深下限），消除跨过 0 点时的突变跳变。

原实现压力值一旦大于 0，普通优先级的 VM 下限立刻变成 50%，低优先级变成 25%（见 4.2）。可用内存刚跌破 10% 一点点，就可能触发大量换出。

### 8.5 同一主机的 VM 一起换出

> 2026-12-03 已闭环（MT-05）：应急预留（REQ-RES-016）与非预留模式下的低水位 / VM 池预算 / PSI 均统一经 `allocate_gap` 计算整机缺口并按低优先级优先分配，腾够即停。

原实现所有开了分层的 VM 同时进入换出状态，各自换到各自的下限，总控不计算“一共需要腾出多少内存”。

### 8.6 其他已知问题

- 后端满时 VM 会被暂停（`MEMTIER_BACKING_FULL`）。这是近期修改带来的行为，复核时记为问题，见 `architecture/audit-fix-review.md` 的 DP-Q07。
- 用 petrel 卷做后端时，识别本机块设备的方式有并发误认的风险，见同一份报告的 OT-U02。
- **（2026-12-03 已闭环 MT-07）** 总控下发已做 `needs_send` 去重，且 QEMU `tier_query_one` 改为原子维护 `resident_cold_pages` 位图，查询复杂度降为 O(1)，不再在 BQL 下遍历页元数据。
- **（2026-12-03 已闭环 MT-06）** 新增 `POST /api/vcenter/vm/{vm}/memtier/disable` → legatus `memtier_disable_live` 与前端入口，支持运行中核验主机余量后全量读回换出页并关闭分层。
- **（2026-12-02 已闭环）** 监控里的 `vmtier/*` 对象已由 `memtier_view` 查询供虚拟机分层页使用。

## 9. 常量和文件速查

| 项 | 值 | 位置 |
|---|---|---|
| 总控周期 | 5 秒 | `controller.py`，`XVIRT_MEMTIER_INTERVAL` |
| 基准常驻占比 | 高 0.75，普通 0.5，低 0.25 | `controller.py`，`FLOOR_FRAC` |
| 压力加深系数 | 0.8 | `controller.py`，`EVICT_DEPTH` |
| 最低常驻下限 | 64 MB | `controller.py`，`MIN_FLOOR_MB` |
| 换出速率上限 | 高 256，普通 512，低 1024 MB/s | `controller.py`，`EVICT_MBPS` |
| 回血权重 | 高 1.0，普通 0.6，低 0.3 | `controller.py`，`SWAPBACK_WEIGHT` |
| 回血速率上限 | 高 512，普通 256，低 128 MB/s | `controller.py`，`SWAPIN_MBPS` |
| 回血时的 PSI 水位 | 50 | `controller.py`，`SWAPBACK_WATERMARK` |
| VM 池计压起点 | 预算的 80% | `controller.py`，`_vm_pool_budget_pressure` |
| 写入预算最低速率 | 8 MB/s | `write_budget.py`，`MIN_MBPS` |
| 忽略写入预算的压力值 | 0.9 | `write_budget.py`，`OVERRIDE_PRESSURE` |
| 主动换回的时间窗 | 约 25.6 秒 | `qemu-fulmar/memtier/memtier-int.h` |

| 文件 | 内容 |
|---|---|
| `hyper-agent/hyper_agent/support/memtier/controller.py` | 总控：信号、状态、参数计算 |
| `hyper-agent/hyper_agent/support/memtier/write_budget.py` | 写入预算 |
| `hyper-agent/hyper_agent/support/memtier_backing.py` | petrel 卷后端的挂载和卸载 |
| `hyper-agent/hyper_agent/vm/guest.py`（`_write_memtier_sidecar`） | 准备后端，写 `memtier.json` |
| `lictor/lictor/vm/guest.py`（`_memtier_enable_on_start`） | VM 启动时开启分层 |
| `ferrovirt/src/service/resource_plan.rs`（`memory_tiering`） | 主机分层状态接口 |
| `ferrovirt/src/service/write.rs`（`memtier_query`） | VM 分层统计接口 |
| `qemu-fulmar/memtier/worker.c` | QEMU 里换出和主动换回的判断 |

## 10. 相关文档

- `memtier-how-it-works.md`：QEMU 这一层的机制和手工验证（本文的配套文档）
- `resource-planning.md`：主机资源规划，分层水位线是其中的字段
- `memtier-nvme-wear.md`：盘寿命和写入预算
- `memory-tiering.md`：早期的整体架构说明

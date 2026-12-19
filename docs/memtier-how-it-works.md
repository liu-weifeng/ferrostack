# 内存分层入门：怎么触发、怎么定比例、怎么换回，以及手工验证步骤

> 日期：2026-11-29
> 读者：没有接触过内存分层的人
> 范围：QEMU 这一层的机制和接口，以及可以照着做的手工验证。平台怎么自动调度见配套文档 `memtier-platform-policy.md`
> 依据：`qemu-fulmar/memtier/`（`worker.c`、`memtier.c`、`memtier-int.h`）和 `qemu-fulmar/qapi/memtier.json` 的当前代码
> 说明：本文的机制描述来自读代码。第 6 节的验证步骤是按接口定义和已有实测文档（`qemu-memtier-usage.md` §10）整理的，写这篇文档时没有重新跑一遍，数值以你实测为准

## 0. 先回答五个问题

| 问题 | 答案 |
|---|---|
| 分层是怎么触发的？ | 每台 VM 的 QEMU 里有一个后台线程，约每 200 毫秒检查一次。**同时满足三个条件才换出**：宿主机内存压力达到门槛、当前常驻内存高于下限、扫描到了冷页。 |
| 是按 PSI 触发，还是上层主动设置？ | **两种都有，是两层。** QEMU 这一层自己看 PSI。平台那一层另有一个总控，每 5 秒算一次，再把结果下发给 QEMU。在平台上实际起作用的是总控，见配套文档。 |
| PSI 触发的门槛是多少？ | 看的是宿主机 `/proc/pressure/memory` 里 `some` 行的 `avg10`。它的意思是“最近 10 秒里，有百分之几的时间存在任务因为内存不足而卡住”。QEMU 的三档预设门槛是 20、10、2。平台总控不用这三档，它把门槛直接设成 0（现在就换）或 100（暂停）。 |
| 换出比例怎么设？ | **没有“比例”这个参数。** 设的是“常驻下限”，单位是 MB：换出最多把常驻内存压到这个数，不会再低。想换出最多 75%，就把下限设成内存的 25%。 |
| 换入怎么发生？把比例调低会自动换回来吗？ | **不会。** 把下限调高只是让换出停下来，已经换出去的页留在盘上。换回有三条路：客户机访问到那一页时按需读回（始终有效）；主动换回（要另外设“目标常驻量”，而且只拉回最近约 25 秒内换出的页）；关闭分层（全部读回）。 |

下面按顺序把这些讲清楚。

## 1. 内存分层是什么

一台 VM 分到 16 GB 内存，通常只有一部分在频繁使用，其余的页很久没人碰。内存分层把这些长期没人碰的页（冷页）写到一块快盘上，然后把它们占的宿主机物理内存还给宿主机。客户机以后再访问这些页时，QEMU 把它们从盘上读回来。

- **对客户机**：完全无感知，不需要装任何驱动。它看到的内存大小不变，只是访问冷页时那一次会慢一些（要读一次盘）。
- **对宿主机**：同样的物理内存可以放下更多 VM，也就是内存超分。
- **在哪里做**：全部在 QEMU 进程里，不改内核，不改 KVM。

几个名词，后面一直用：

| 名词 | 意思 |
|---|---|
| 常驻（resident） | 这一页现在在宿主机物理内存里 |
| 已换出（swapped） | 这一页的内容现在在后端盘上，物理内存已释放 |
| 后端（backing） | 存放换出页的地方：一块裸盘、一个分区，或一个预分配好的文件 |
| 换出（evict） | 把冷页写到后端，释放物理内存 |
| 换入（swap-in） | 把页从后端读回物理内存 |
| 常驻下限（min-resident） | 换出的底线。常驻内存降到这个数就不再换出 |
| PSI | 内核提供的压力指标，见第 3 节 |

还有一种情况要知道：客户机从没碰过的内存，既不算常驻也不算已换出，它根本没占物理内存。所以“常驻 + 已换出”通常小于 VM 的内存总量。

## 2. 一页内存的一生

```
            ①扫描发现它是冷的，且允许换出
  常驻 ─────────────────────────────────────▶ 已换出
   ▲                                            │
   │     ②客户机访问到它（被动换入）             │
   │     ③主动换回把它拉回来                     │
   └──── ④关闭分层，全部读回 ◀───────────────────┘
```

- ① 是换出，第 3、4 节讲什么时候发生、换多少。
- ②③④ 是换入的三条路，第 5 节讲。
- 没有别的路。特别是：**改参数本身不会搬动任何一页**，它只改变 ① 和 ③ 之后是否发生。

## 3. 什么时候换出：三个条件

QEMU 给每台开了分层的 VM 起一个后台线程。空闲时它每 200 毫秒左右醒一次，读一次宿主机的 PSI，然后判断“现在允不允许换出”。代码里是这一行（`worker.c:1094`）：

```
允许换出 = 能扫描冷热 && 宿主机压力 >= psi-trigger && 已进入换出状态 && 常驻 > 停止点
```

拆开说是三个条件，**必须同时满足**。

### 3.1 条件一：宿主机内存压力达到门槛

**PSI 是什么。** 内核在 `/proc/pressure/memory` 里报告内存压力：

```
some avg10=0.00 avg60=0.00 avg300=0.00 total=0
full avg10=0.00 avg60=0.00 avg300=0.00 total=0
```

QEMU 只看 `some` 行的 `avg10`。它的意思是：最近 10 秒里，有百分之几的时间，系统中至少有一个任务因为等内存（回收、换页）而卡住。

- `0`：没有任何任务在等内存，宿主机内存宽裕。
- `10`：最近 10 秒里有 1 秒存在任务被内存卡住。
- 数值越高，宿主机越缺内存。

**门槛是 `psi-trigger`。** 压力值大于等于它，才允许换出。

| `psi-trigger` 的值 | 效果 |
|---|---|
| `0` | 压力永远“达标”，等于不看压力，现在就换 |
| `2` / `10` / `20` | 三档预设的值，压力到了才换 |
| `100` | 压力不可能到 100，等于暂停换出 |

**要注意的一点**：PSI 是整台宿主机的指标，不是这台 VM 自己的。宿主机一有压力，所有门槛相同的 VM 会同时开始换出。平台为了避免这种“大家一起抢着换”，另做了一个总控来统一决定，见配套文档。

### 3.2 条件二：常驻内存高于下限

`min-resident-mb` 是常驻下限。常驻内存降到下限，换出就停。

还有一个可选的 `hysteresis-mb`（回差带），默认是 0。设了以后：

- 常驻内存涨过“下限 + 回差带”才开始换出；
- 一直换到“下限 + 回差带的一半”停下；
- 然后要再涨过“下限 + 回差带”才会重新开始。

它的用途是防抖：工作集刚好卡在下限附近时，避免一直“换出一点、读回一点”地来回折腾。默认 0 时就是“高于下限就换，换到下限为止”。

### 3.3 条件三：扫描到了冷页

允许换出之后，线程才去扫描哪些页是冷的。**不允许换出时它不扫描**，所以平时没有扫描开销。

判断一页是不是冷的，要过三关：

| 关 | 参数 | 默认 | 意思 |
|---|---|---|---|
| 连续多次扫描都没被访问 | `idle-streak` | 2 | 每次扫描看“自上次扫描以来有没有被读或写过”。连续 2 次都没有才算候选。任何一次访问都清零重算 |
| 所在的 2 MB 小块连续多轮都有冷页 | `cold-runs` | 见下表 | 再去一次抖，避免偶尔一次没访问就被换出 |
| 刚换入的页有冷却期 | `cooldown-ms` | 见下表 | 一页被读回来之后的这段时间内不会再被选中 |

识别冷热靠的是内核的 page_idle 机制，客户机的读和写都看得见。这需要 QEMU 进程有 `CAP_SYS_ADMIN` 权限（以 root 运行即可）。没有这个权限就不会换出。

### 3.4 换多快

`max-evict-mbps` 是换出的速率上限，单位 MB/s。达到上限线程会主动睡一会儿。

### 3.5 三档预设

开启分层时可以选一档预设，它一次定下面这些值（`memtier.c:80-94`）：

| 预设 | `psi-trigger` | 常驻下限 | `max-evict-mbps` | `cold-runs` | `cooldown-ms` |
|---|---:|---:|---:|---:|---:|
| `conservative`（保守） | 20 | 内存的 75% | 200 | 8 | 2000 |
| `balanced`（均衡，默认） | 10 | 内存的 50% | 500 | 5 | 1000 |
| `aggressive`（激进） | 2 | 内存的 25% | 1000 | 2 | 500 |

每一项都可以用 `tunables` 单独覆盖。运行中也可以随时改，用 `x-memtier-set-policy`，只改你给的那几项。

## 4. 换出比例怎么设

接口里没有“换出百分之多少”这个参数。能设的是常驻下限 `min-resident-mb`，是一个绝对的 MB 数。换算很简单：

```
常驻下限(MB) = VM 内存(MB) × (1 − 你愿意换出的最大比例)
```

例子，16 GB（16384 MB）的 VM：

| 想要的效果 | `min-resident-mb` |
|---|---:|
| 最多换出 25% | 12288 |
| 最多换出 50% | 8192 |
| 最多换出 75% | 4096 |
| 尽量都换出 | 64（留一点底） |

三点要记住：

1. **下限是“最多换到这里”，不是“一定换到这里”。** 实际换出多少还取决于有多少冷页。客户机一直在用的页不会被换出，哪怕常驻内存还高于下限。
2. **下限只管换出，不管换入。** 把下限从 4096 改回 12288，换出会停，但已经在盘上的页不会因此回来。
3. **后端要够大。** 后端满了会发 `MEMTIER_BACKING_FULL` 事件。按当前代码，这时 VM 会被暂停进入 io-error 状态（这是近期修改带来的行为，复核时已记为问题，见 `architecture/audit-fix-review.md` 的 DP-Q07）。所以后端容量建议等于 VM 内存大小。

## 5. 换入：三条路

### 5.1 被动换入：客户机访问时按需读回

这条路**始终有效，不需要任何设置，也关不掉**。

客户机访问到一页已换出的内存时，CPU 触发缺页，QEMU 的缺页线程把这一页从后端读回来，客户机继续执行。客户机感觉到的只是这一次访问慢了，量级是几十到一百多微秒，取决于后端盘。

读回来的页有冷却期（`cooldown-ms`），不会马上又被换出。

查询结果里的 `swapin-faults` 是这条路的累计次数。

### 5.2 主动换回：宿主机空闲时提前拉回一部分

这条路**默认是关的**。它的目的是在宿主机又有空闲内存时，提前把刚换出的页拉回来，省掉客户机以后访问时的等待。

开启要同时满足两个条件（`worker.c:788-795`）：

| 条件 | 参数 | 说明 |
|---|---|---|
| 常驻内存低于目标 | `target-resident-mb` | 默认等于 `min-resident-mb`，所以默认不会触发。设得比下限高才会开始拉 |
| 宿主机足够空闲 | `swapin-watermark` | 宿主机 PSI 低于它才拉。它必须小于 `psi-trigger`，否则会被自动压到 `psi-trigger` 的 0.9 倍 |

速率由 `max-swapin-mbps` 限制。

**一个重要限制：它只拉回最近约 25.6 秒内换出的页。** 代码里换出的页会记进一个“最近换出”的环，主动换回从最新的往回找，遇到换出时间超过 256 个 100 毫秒周期的就停（`memtier-int.h:50-51`、`worker.c:818-820`）。更早换出的页它不管，只能等客户机访问时走被动换入。

所以主动换回的定位是“撤销刚才那一小段换出”，**不是**“把内存全部拿回来”。

`min-resident-mb` 和 `target-resident-mb` 合起来是一个工作区间：

```
0 ────── min-resident ─────────── target-resident ────── VM 内存总量
   换出不会低于这里      中间只有被动换入      主动换回不会高于这里
```

查询结果里的 `active-swapins` 是这条路的累计页数。

### 5.3 关闭分层：全部读回

`x-memtier-disable` 会先把所有已换出的页强制读回物理内存，然后停掉线程、关闭后端。耗时和已换出的量成正比。执行前要确认宿主机放得下这些内存。

### 5.4 小结：想让内存回来该怎么做

| 你想要的 | 该怎么做 |
|---|---|
| 不再继续换出 | 把 `psi-trigger` 设成 100，或把 `min-resident-mb` 调高 |
| 刚换出的那一批马上回来 | 把 `target-resident-mb` 调高，并保证 `swapin-watermark` 高于当前 PSI |
| 全部回来 | `x-memtier-disable`；或者让客户机自己把内存都访问一遍 |
| 调高下限就自动回来 | **做不到**，没有这个机制 |

## 6. 手工验证步骤

这一节在一台测试机上用一台单独启动的 QEMU 来验证上面说的每一条。

**为什么不直接用平台上的 VM**：平台上 VM 的 QMP 连接由 lictor 独占，手工连不进去；而且平台总控每 5 秒会重新下发一次参数，你手工设的值会被覆盖。平台上的验证方法见配套文档第 7 节。

**不要在有业务的主机上做**。实验 6.9 会真的把宿主机内存压满。

### 6.1 环境检查

在测试机上以 root 执行：

```bash
# 1. 内核有 PSI
cat /proc/pressure/memory

# 2. 内核有 page_idle（识别冷热用）
ls -l /sys/kernel/mm/page_idle/bitmap

# 3. QEMU 带内存分层
strings /usr/bin/qemu-system-x86_64 | grep -c MEMTIER_BACKING_FULL    # 应大于 0

# 4. 有 KVM
ls -l /dev/kvm
```

任何一项不满足，后面的实验都做不了。

还需要：

- 一个能登录的 Linux 客户机镜像，下文记为 `/root/mt/guest.qcow2`；
- 一个支持 O_DIRECT 的文件系统（XFS 或 ext4）上至少 4 GB 的空闲空间，放后端文件。

### 6.2 准备后端和 QMP 小工具

```bash
mkdir -p /root/mt && cd /root/mt

# 后端文件：和客户机内存一样大（4 GB）
fallocate -l 4G /root/mt/backing.raw
```

把下面的内容存成 `/root/mt/qmp.py`，后面每个实验都用它发命令：

```python
#!/usr/bin/env python3
# 用法：qmp.py <命令> ['<JSON 参数>']
import json, socket, sys

def qmp(cmd, args=None, path="/root/mt/qmp.sock"):
    s = socket.socket(socket.AF_UNIX)
    s.connect(path)
    f = s.makefile("rwb", buffering=0)
    f.readline()                                    # 问候语
    f.write(b'{"execute":"qmp_capabilities"}\n')
    f.readline()
    msg = {"execute": cmd}
    if args:
        msg["arguments"] = args
    f.write((json.dumps(msg) + "\n").encode())
    while True:
        r = json.loads(f.readline())
        if "event" not in r:                        # 跳过异步事件
            return r

if __name__ == "__main__":
    a = json.loads(sys.argv[2]) if len(sys.argv) > 2 else None
    print(json.dumps(qmp(sys.argv[1], a), indent=1, ensure_ascii=False))
```

再存一个看状态的脚本 `/root/mt/watch.sh`，每 2 秒打印一行关键数字：

```bash
#!/bin/bash
# 列：时间 常驻MB 已换出MB 宿主机PSI 换出速率MB/s 被动换入累计 主动换回累计 psi-trigger 下限MB 目标MB
while :; do
  python3 /root/mt/qmp.py x-memtier-query | python3 -c '
import json,sys,time
r=json.load(sys.stdin)["return"]
if not r: print("分层未开启"); sys.exit()
r=r[0]; t=r["tunables"]; M=1048576
print(time.strftime("%H:%M:%S"),
      "常驻=%d" % (r["resident-bytes"]//M),
      "换出=%d" % (r["swapped-bytes"]//M),
      "psi=%.1f" % r["psi-some-avg10"],
      "速率=%d" % r["evict-mbps"],
      "被动换入=%d" % r["swapin-faults"],
      "主动换回=%d" % r["active-swapins"],
      "| trig=%s 下限=%s 目标=%s" % (t.get("psi-trigger"), t.get("min-resident-mb"), t.get("target-resident-mb")))'
  sleep 2
done
```

### 6.3 启动客户机并造出冷内存

```bash
qemu-system-x86_64 \
  -machine q35,accel=kvm -cpu host -m 4096 -smp 2 \
  -drive file=/root/mt/guest.qcow2,if=virtio,format=qcow2 \
  -netdev user,id=n0,hostfwd=tcp:127.0.0.1:2222-:22 \
  -device virtio-net-pci,netdev=n0 \
  -qmp unix:/root/mt/qmp.sock,server,nowait \
  -display none -daemonize -pidfile /root/mt/qemu.pid
```

三点要求：内存必须是普通的 `-m`（匿名内存），不能用大页、memfd 或文件后端；不能挂 vhost-user 设备；不能挂直通设备。

登录客户机（`ssh -p 2222 root@127.0.0.1`），在客户机里造一块 2.5 GB 的冷数据：

```bash
# 以下在客户机内执行
mkdir -p /mnt/cold && mount -t tmpfs -o size=3G tmpfs /mnt/cold
dd if=/dev/urandom of=/mnt/cold/data bs=1M count=2500
sha256sum /mnt/cold/data | tee /root/before.sha
```

说明：

- 放在 tmpfs 里的文件占的是客户机内存，写完以后没人再碰，就是标准的冷页。
- 用随机数而不是全零：全零的页换出时不写盘，直接丢弃，看不出效果。
- 记下校验和，最后用来证明数据没坏。

回到宿主机，记下 QEMU 进程现在占的物理内存：

```bash
grep VmRSS /proc/$(cat /root/mt/qemu.pid)/status
```

应该在 2.5 GB 以上。

### 6.4 实验一：开启分层，宿主机没压力时不换出

验证“PSI 没到门槛就不换”。

```bash
python3 /root/mt/qmp.py x-memtier-enable \
  '{"path":"/root/mt/backing.raw","policy":"balanced"}'

bash /root/mt/watch.sh        # 另开一个终端一直看着
```

**预期**：`trig=10.0`，`下限=2048`（4096 的 50%）。宿主机空闲时 `psi=0.0`，低于门槛，所以“换出”一直是 0，“常驻”不变。等 1 分钟确认。

如果 `x-memtier-enable` 报错，常见原因是：后端文件所在文件系统不支持 O_DIRECT；QEMU 不是 root；客户机内存不是匿名内存。

### 6.5 实验二：把门槛设成 0，立即换出到下限

验证“三个条件满足就换，换到下限为止”。

```bash
python3 /root/mt/qmp.py x-memtier-set-policy \
  '{"tunables":{"psi-trigger":0,"min-resident-mb":1024,"max-evict-mbps":500}}'
```

**预期**：

- 几秒后“换出”开始上涨，“常驻”下降，“速率”不超过 500。
- “常驻”降到 1024 附近停住。停在略高于 1024 是正常的：客户机自己在用的页不冷，不会被换出。
- 再看 QEMU 进程的物理内存，应该明显下降：

```bash
grep VmRSS /proc/$(cat /root/mt/qemu.pid)/status
```

- 后端文件确实被写了：

```bash
python3 /root/mt/qmp.py x-memtier-query | grep -E 'backing-used-bytes|evicted-pages'
```

### 6.6 实验三：改下限，验证“调低会继续换，调高不会换回”

**先调低**，把下限从 1024 降到 512：

```bash
python3 /root/mt/qmp.py x-memtier-set-policy '{"tunables":{"min-resident-mb":512}}'
```

**预期**：“常驻”继续下降，向 512 靠近。

**再调高**，把下限升到 3072：

```bash
python3 /root/mt/qmp.py x-memtier-set-policy '{"tunables":{"min-resident-mb":3072}}'
```

**预期**：“常驻”**不变**，“换出”**不变**，“被动换入”和“主动换回”都不增长。等 1 分钟确认。

这一步证明：调高下限只是让换出停下，不会把页拿回来。

### 6.7 实验四：被动换入

验证“客户机一访问，页就回来”。

先暂停换出，免得一边读回一边又被换出，看不清：

```bash
python3 /root/mt/qmp.py x-memtier-set-policy '{"tunables":{"psi-trigger":100}}'
```

在客户机里把那块冷数据读一遍，并和之前的校验和比较：

```bash
# 客户机内执行
time sha256sum /mnt/cold/data
cat /root/before.sha
```

**预期**：

- 两个校验和**完全一致**。这是最重要的一条：数据经过换出再读回没有损坏。
- 这次 `sha256sum` 比第一次慢，因为每一页都要从盘上读回。
- 宿主机上“被动换入”大幅增长，“常驻”回升到 2.5 GB 以上，“换出”下降。
- “主动换回”不变，因为这是被动换入。

### 6.8 实验五：主动换回，以及它的 25 秒限制

**第一步：让它生效。** 先重新换出，然后**马上**抬高目标常驻量。

```bash
# 重新换出到 1024
python3 /root/mt/qmp.py x-memtier-set-policy \
  '{"tunables":{"psi-trigger":0,"min-resident-mb":1024,"max-evict-mbps":500}}'

# 看着 watch.sh，等“换出”开始上涨约 10 秒后，立即执行下面这条
python3 /root/mt/qmp.py x-memtier-set-policy \
  '{"tunables":{"psi-trigger":100,"min-resident-mb":1024,
                "target-resident-mb":4096,"swapin-watermark":50,"max-swapin-mbps":512}}'
```

**预期**：“主动换回”开始增长，“常驻”回升。回升的量大约是最近 25 秒内换出的那一部分，更早换出的不回来。

**第二步：验证 25 秒限制。** 把目标降回去，重新换出，然后等久一点再抬高目标。

```bash
# 关掉主动换回并重新换出
python3 /root/mt/qmp.py x-memtier-set-policy \
  '{"tunables":{"psi-trigger":0,"min-resident-mb":1024,"target-resident-mb":1024}}'

# 等“常驻”稳定在 1024 附近之后，再多等 60 秒，然后执行
python3 /root/mt/qmp.py x-memtier-set-policy \
  '{"tunables":{"psi-trigger":100,"target-resident-mb":4096,
                "swapin-watermark":50,"max-swapin-mbps":512}}'
```

**预期**：“主动换回”**基本不增长**，“常驻”不回升。因为这些页都是 25 秒以前换出的，主动换回不管它们。

这两步合起来证明：主动换回只撤销最近一小段换出。

顺带可以验证水位的限制：把 `swapin-watermark` 设成比 `psi-trigger` 大的值再查询，会看到它被自动压到 `psi-trigger` 的 0.9 倍。

### 6.9 实验六：真正由宿主机压力触发

前面用 `psi-trigger=0` 跳过了压力判断。这一步用真实压力触发。**会把测试机内存压满，只能在测试机上做。**

```bash
# 恢复成“压力到 10 才换”，下限 1024，关掉主动换回
python3 /root/mt/qmp.py x-memtier-set-policy \
  '{"tunables":{"psi-trigger":10,"min-resident-mb":1024,"target-resident-mb":1024}}'

# 先让客户机把数据读回来，保证有东西可换（客户机内：sha256sum /mnt/cold/data）
# 等 1 分钟，确认“换出”不增长（此时 psi 接近 0）

# 另开一个终端观察宿主机压力
watch -n1 cat /proc/pressure/memory

# 制造压力：占掉宿主机约 95% 的可用内存并持续读写（需要 stress-ng）
stress-ng --vm 4 --vm-bytes 95% --vm-keep --timeout 120s
```

**预期**：

- `/proc/pressure/memory` 的 `some avg10` 逐渐升高。
- `watch.sh` 里的 `psi=` 跟着升高。它一旦达到 10，“换出”开始增长。
- `stress-ng` 结束后 `psi` 回落到 10 以下，换出停止。已换出的页留在盘上，不会自己回来。

如果压力一直升不到 10，把 `--vm-bytes` 调大，或把 `psi-trigger` 调成 2 再试。压力能升到多高和机器内存大小、有没有 swap 有关，这一步的具体数值我没有实测过。

### 6.10 实验七：关闭分层，全部读回

```bash
python3 /root/mt/qmp.py x-memtier-disable
python3 /root/mt/qmp.py x-memtier-query
```

**预期**：命令返回前会等所有页读回。之后查询显示分层已关闭。QEMU 进程的物理内存回到换出之前的水平。

最后在客户机里再校验一次：

```bash
# 客户机内执行
sha256sum /mnt/cold/data ; cat /root/before.sha
```

两个值必须一致。

### 6.11 清理

```bash
kill $(cat /root/mt/qemu.pid)
rm -rf /root/mt/backing.raw /root/mt/qmp.sock /root/mt/qemu.pid
```

### 6.12 验证结果对照表

| 实验 | 验证的结论 | 判断标准 |
|---|---|---|
| 一 | 压力没到门槛不换出 | “换出”保持 0 |
| 二 | 条件满足就换出，到下限为止 | “常驻”降到下限附近，进程物理内存下降 |
| 三 | 调低下限继续换；调高下限不换回 | 调高后“常驻”“换出”都不变 |
| 四 | 客户机访问触发被动换入，数据不损坏 | 校验和一致，“被动换入”增长 |
| 五 | 主动换回只拉回最近约 25 秒换出的页 | 第一步“主动换回”增长，第二步基本不增长 |
| 六 | 真实压力达到门槛才换出 | `psi` 过 10 后“换出”才增长 |
| 七 | 关闭分层全部读回，数据不损坏 | 校验和一致，进程物理内存恢复 |

## 7. 参数速查

只列和“触发、比例、换入”有关的。完整列表见 `qemu-fulmar/qapi/memtier.json`。

| 参数 | 管什么 | 默认 | 调大的效果 |
|---|---|---|---|
| `psi-trigger` | 宿主机压力到多少才换出 | 随预设 20 / 10 / 2 | 更晚开始换出；100 等于暂停 |
| `min-resident-mb` | 换出的底线 | 随预设，内存的 75% / 50% / 25% | 换出得更少 |
| `hysteresis-mb` | 换出的回差带 | 0 | 更不容易来回抖动 |
| `max-evict-mbps` | 换出速率上限 | 随预设 200 / 500 / 1000 | 换出更快，盘写入更多 |
| `idle-streak` | 连续几次扫描没访问才算冷 | 2 | 更不容易误判为冷 |
| `cold-runs` | 2 MB 小块连续几轮有冷页才换 | 随预设 8 / 5 / 2 | 更保守 |
| `cooldown-ms` | 换入后多久内不再换出 | 随预设 2000 / 1000 / 500 | 更不容易来回抖动 |
| `target-resident-mb` | 主动换回拉到多少为止 | 等于下限（即关闭） | 拉回得更多 |
| `swapin-watermark` | 宿主机压力低于多少才主动换回 | `psi-trigger` 的一半 | 更容易触发主动换回 |
| `max-swapin-mbps` | 主动换回速率上限 | 256 | 拉回更快 |

四条命令：

| 命令 | 作用 |
|---|---|
| `x-memtier-enable` | 开启分层，必须给后端路径 |
| `x-memtier-set-policy` | 运行中改预设或参数，只改给出的项 |
| `x-memtier-query` | 查状态和统计 |
| `x-memtier-disable` | 全部读回后关闭分层 |

查询结果里最常看的字段：

| 字段 | 意思 |
|---|---|
| `resident-bytes` | 现在常驻的字节数 |
| `swapped-bytes` | 现在在后端上的字节数 |
| `psi-some-avg10` | 线程最近一次读到的宿主机 PSI |
| `evict-mbps` | 最近的换出速率 |
| `swapin-faults` | 被动换入累计次数 |
| `active-swapins` | 主动换回累计页数 |
| `resident-cold-bytes` | 常驻但已被判定为冷、还没换出的字节数 |
| `backing-used-bytes` / `backing-total-bytes` | 后端已用和总容量 |
| `tunables` | 当前实际生效的参数 |

## 8. 常见疑问

**宿主机没压力，但我就是想让某台 VM 换出，怎么办？**
把它的 `psi-trigger` 设成 0，再设一个你想要的 `min-resident-mb`。这正是平台总控的做法。

**为什么常驻内存停在下限上面降不下去？**
剩下的页不冷。客户机在用的页不会被换出。可以看 `resident-cold-bytes`，它是 0 就说明没有冷页可换了。

**为什么“常驻 + 已换出”小于 VM 内存？**
客户机从没碰过的内存不占物理页，两边都不算。全零的页换出时也不写盘，直接丢弃。

**换出会不会让客户机变慢？**
换出本身不会，常驻页的访问路径没有额外开销。变慢发生在访问已换出的页时，每页要读一次盘。所以下限压得太低、把还在用的页换出去，客户机才会明显变慢。看 `swapin-faults` 的增长速度可以判断。

**分层和大页、直通设备能一起用吗？**
不能。分层要求客户机内存是普通的 4K 匿名内存，和大页、memfd、vhost-user 设备、VFIO/SR-IOV 直通都互斥。

**为什么分层和 vhost-user（包括 SPDK vhost）互斥？**
2026-12-19 补充。代码上的结论来自读 `memtier/memtier.c`，其余是 virtio 和 SPDK 的通用机制，都没有实测，也没有对照 `spdk-analysis` 里那份 SPDK 代码核对。

同一台虚拟机二选一：用 vhost-user 设备就不能开分层，开分层就不能用 vhost-user 设备。

- **vhost-user 要求客户机的全部内存是共享的**（memfd，或 `share=on` 的文件后端）。客户机驱动发 I/O 时给后端的是数据缓冲区的客户机物理地址，后端直接读写这些页。缓冲区可能是程序做直接 I/O 的页、页缓存、文件系统元数据，队列本身也分配在普通内存里，所以后端要把全部内存映射进自己的进程，不是其中一段。
- **分层在共享内存上不成立**：
  - 换出靠 `MADV_DONTNEED` 释放主机页。共享映射上这一步只拆掉 QEMU 自己的页表，页还留在 memfd 里，主机内存没有省下来。
  - 换入靠 QEMU 的 userfaultfd 接住缺页。后端进程有自己的映射，它访问已换出的页不经过 QEMU，读到空页或旧内容，客户机数据损坏。写保护同样只管 QEMU 这一侧。
- **SPDK 还会把客户机内存钉住**：用户态 NVMe 驱动直接对客户机页做 DMA，页的物理地址不能变，钉住的页不能换出。
- **不用大页也不行**。vhost-user 协议本身不要求大页，大页是 SPDK 用户态 NVMe 在主机没开 IOMMU 时的要求；挡住分层的是“共享”，换成 4K 页的 memfd 一样互斥。

代码现状（qemu `ad95e5d3ff`，`stable-11.1-dev` 与 `fulmar-blockdrv` 两个分支；12-19 打包流水线编译通过并已发布到本地 APT 源，未上机测试）：

- 开分层时，`tier_check_vm_compat` 发现内存块是共享的或大页就拒绝；当前有任何设备在用 vhost-user 后端也拒绝。后一条按后端类型判断，不按设备型号，磁盘、SCSI、文件系统、网卡都算。
- 分层已开时，再初始化 vhost-user 设备（热插或启动时）直接失败，做法与 VFIO 直通那条一致。
- 没覆盖：vhost-user 设备存在但后端没连上时，开分层这一步查不到它；之后后端重连会被第二条挡住，设备保持断开。
- 平台侧（管理中心）：建虚拟机时同时要分层和 Petrel 盘会被拒绝（原有）。编辑虚拟机时，开分层换出而仍有 Petrel 盘、或给开着分层换出的虚拟机加 Petrel 盘，会被拒绝；把开着分层换出的虚拟机的文件盘迁到 Petrel 存储池也会被拒绝（这两条新增，ferrovirt `94ebb28`，编译和单元测试通过，拒绝路径未实测）。
- 平台侧没做的：开机时不拦，历史上已经冲突的虚拟机照常开机，由主机代理跳过分层并记下原因；仅观察模式不拦；不区分 Petrel 盘的直通与块层两种接入模式，一律按互斥处理；vhost-user 网卡管理中心不会生成，没加检查。

不冲突的用法：

- **SPDK 作为分层的后备盘**（路径写 `spdk:<PCI 地址>`，`memtier/backing-spdk.c`）。SPDK 跑在 QEMU 进程内，经中转缓冲区读写，客户机内存仍是匿名内存。
- **按虚拟机二选一**：要 vhost-user 磁盘的虚拟机不开分层；开分层的虚拟机磁盘走 QEMU 进程内的块驱动。

要让两者共存有两条路，都没有做，也都不划算：

- 让客户机把所有设备 I/O 先拷到一块固定的中转区（swiotlb 强制模式或受限 DMA 内存池），只共享这块中转区，其余内存照常分层。每次 I/O 多一次拷贝，要客户机内核配合，Windows 客户机基本做不到，分层代码也要改成允许部分内存共享。
- 换出改成对 memfd 打洞，后端把缺页交给 QEMU 处理（vhost-user 协议为后拷贝迁移留了这种机制），并且后端不再钉住客户机内存。这等于放弃 SPDK 的零拷贝。

## 9. 相关文档

- `memtier-platform-policy.md`：平台怎么自动决定谁换出、换多少、什么时候换回（本文的配套文档）
- `memory-tiering-explained.md`：冷热识别方法的对比、换出换入的内部实现、迁移优化
- `qemu-memtier-usage.md`：QEMU 接口的使用说明和实测曲线
- `memtier-heat-and-swapback.md`：主动换回的设计
- `memtier-nvme-wear.md`：换出对盘寿命的影响和写入预算

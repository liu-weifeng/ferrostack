# 内存分层：内核内换入（kswapin）设计

> 版本 v0.1（2026-12-19）。状态：第一版代码已写，**未编译、未运行**。
> 内核仓库 `kernel/`（Linux 7.0，分支 `memtier-kswapin`），QEMU 仓库 `qemu/` 的 `memtier/`。
> 背景评估见 `memtier-bpf-fault-assessment.md` §8、§9。

## 1. 目标与边界

**目标**：换入不再经过 QEMU 的缺页线程。发生缺页的线程（vCPU 线程，或 KVM 的异步缺页工作线程）在内核里直接读后端盘、装页、返回。

**保留**：现有 QMP 接口、策略、统计、换出、槽位整理、主动换回、干净页复用、迁移、关闭收敛，全部不变。内核路径不可用时自动走原来的 userfaultfd 路径。

**不做**：

- SPDK 后端不走内核路径（内核读不到用户态驱动的盘），仍走原路径。
- 从未写过的页（零页填充）仍走原路径。
- 不改 KVM。

## 2. 为什么挂在 userfaultfd 而不是 KVM 模块里

| | 挂在 KVM 缺页路径 | 挂在 userfaultfd 缺页入口（采用） |
|---|---|---|
| vCPU 访问 | 能接住 | 能接住（KVM 取页最终走到这里） |
| QEMU 自己、vhost 内核线程访问客户机内存 | 接不住，还得靠 userfaultfd | 能接住 |
| 装页 | KVM 是模块，内核没有导出装页接口，仍要改 mm | 直接复用 `mfill_atomic_install_pte` |
| 改动面 | KVM + mm 两处 | mm/fs 一处，KVM 不动 |

缺页的 userfaultfd 注册仍然保留：它是回退路径，也是内核路径的挂载点。

## 3. 总体流程

```
客户机访问已换出的页
  └─ 缺页 → handle_userfault()
       ├─ 该 uffd 没开 kswapin / 页不在“可内核换入”状态 / 被暂停 / 事件环满
       │     └─ 原路径：排队 → QEMU 缺页线程 → io_uring 读 → UFFDIO_COPY
       └─ 快路径（在缺页线程里完成）
             1. 状态表 CAS：ARMED → KBUSY
             2. 分配页，放掉缺页锁
             3. 直接把后端盘的槽位读进这个页（不经过中转缓冲）
             4. 算指纹（供干净页复用）
             5. 装页（与 UFFDIO_COPY 同一条装页代码）
             6. 状态表 → KDONE，往事件环写一条完成记录
             7. 唤醒同地址上排队的其它缺页线程，返回重试
QEMU 缺页线程（事后、不在关键路径上）
  └─ 读事件环 → 做原来 swapin_finish 的记账 → 状态表 → NONE
```

相对原路径省掉的：两次线程唤醒、uffd 读消息和 `UFFDIO_COPY` 两次系统调用、一次 4K 拷贝、uffd 等待队列的自旋锁。

## 4. 内核接口

### 4.1 新增 ioctl

`UFFDIO_KRESOLVE`（uffd 上，编号 0x09）：

```c
struct uffdio_kresolve {
    __u64 start, len;      /* 已用 MISSING 注册的匿名私有范围；len=0 表示关闭 */
    __u64 area, area_len;  /* 用户态提供的共享区（页对齐），内核长期钉住并映射 */
    __s32 backing_fd;      /* 后端盘或文件，页号即槽位号 */
    __u32 flags;           /* UFFD_KRES_F_FP：要内核算指纹 */
    __u32 ring_entries;    /* 事件环条数，2 的幂 */
    __u32 pad;
    __u64 fp_seed[2];      /* MurmurHash3 x64_128 的两个种子 */
};
```

一个 uffd 只能开一个。QEMU 每个缺页分片本来就是一个 uffd，正好一一对应。

### 4.2 共享区布局

共享区由用户态分配（匿名内存），内核钉住。三段：

1. **头（1 页）**：魔数、版本、事件环 `head`（内核写）/`tail`（用户写）、`flags`（用户写：暂停、需要唤醒）、`inflight`（内核写：正在内核里换入的页数）、统计计数。
2. **事件环**：每条 64 字节——页号、槽位、标志、指纹、总耗时、读盘耗时。
3. **状态表**：每页一个 32 位字，低 29 位是槽位，高 3 位是状态。

| 状态 | 含义 | 谁能改 |
|---|---|---|
| NONE | 内核不碰 | QEMU：→ ARMED |
| ARMED | 已换出，内核可以换入 | 内核 CAS → KBUSY；QEMU CAS → NONE（认领） |
| KBUSY | 内核正在换入 | 内核 → KDONE / KFAIL / ARMED |
| KDONE | 内核已装页，事件待处理 | QEMU 处理完事件 → NONE |
| KFAIL | 内核读盘失败 | QEMU CAS → NONE（认领后走原路径） |

内核不信任共享区里的任何内容：下标都做掩码或边界检查，槽位越界只会读失败。用户态写坏共享区只会害到自己这台虚拟机。

### 4.3 poll

事件环非空时 uffd 的 `poll` 返回可读。QEMU 缺页线程睡眠前置“需要唤醒”标志，内核写完事件后看到标志才唤醒它。

### 4.4 Kconfig

`CONFIG_USERFAULTFD_KRESOLVE`，依赖 `USERFAULTFD && 64BIT`，默认关。

## 5. 并发与正确性

- **同一页多个线程同时缺页**：第一个拿到 KBUSY，其余走原路径去排队。内核装页后做一次与 `UFFDIO_COPY` 相同的唤醒；晚到的线程排队前会复查页表，页已在就不睡。用户态收到这些消息时看到状态表不是 ARMED，认领失败，不处理。
- **内核读盘失败**：状态置 KFAIL 并唤醒排队者。重试的缺页走原路径，QEMU 认领后自己再读一次，失败则按原逻辑标记坏页并暂停虚拟机。
- **装页时映射在变**（`mremap` 等）：恢复 ARMED，返回重试。
- **KVM 的不等待取页**（`FAULT_FLAG_RETRY_NOWAIT`）：不做 I/O，直接返回重试，行为与原来一致；随后 KVM 在异步工作线程或 vCPU 线程里再取一次，那时走快路径。
- **事件环满**：快路径不接，走原路径。不会丢事件。
- **关闭**：`len=0` 或关闭 uffd 时摘掉；正在进行的换入持有引用，做完才释放。

## 6. QEMU 侧

### 6.1 两个基本操作

- `mt_kswap_arm(r, gfn, slot)`：页进入“已换出”状态且已经从内存里摘掉之后调用。
- `mt_kswap_claim(r, gfn)`：QEMU 自己要把页带离“已换出”状态之前调用。返回失败表示内核正在处理或已处理完，调用方按“别人正在换入”对待。

调用点：

| 位置 | 操作 |
|---|---|
| 换出完成（`evict_finish`） | 摘页之后 arm |
| 原缺页路径（`handle_fault`） | claim，失败则不处理 |
| 主动换回（`memtier_active_swapback`） | claim；读失败恢复时 arm |
| 槽位整理 | claim；搬完后按新槽位 arm |

### 6.2 暂停

迁移、关闭收敛这些流程直接读写状态和槽位，逐处加认领改动大、风险高。做法是进入这些流程前**暂停**内核路径：

1. 置暂停标志；
2. 等 `inflight` 归零；
3. 等缺页线程把事件环处理完（事件只由该分片的缺页线程处理，和其它换入完成一样，记账不需要额外加锁；线程已停时由调用方直接处理）。

此后一切与没有内核路径时完全相同。流程结束后**恢复**：按当前页状态重建整张状态表，再清暂停标志。

暂停点：迁移开始；关闭分层（收敛失败、线程重启后保持暂停，只走原路径）。恢复点：迁移结束或取消；开启时也走一次恢复，用来给迁入后已经处于“已换出”的页建表。

共享区在缺页线程和工作线程都退出之后才解除映射。

### 6.3 事件处理

缺页线程每轮循环先处理事件环，对每条事件做原 `swapin_finish` 在装页之后做的事：记指纹、热度记账、迁移脏页标记、状态改为“在内存且干净”（保留槽位）或“在内存”（释放槽位）、统计、延迟直方图。然后状态表置 NONE。

统计口径：`swapin_faults` 和延迟直方图继续累加；内核路径的“排队等待”一段记 0，另加 `kernel_swapins` 等计数。

### 6.4 开关

可调项 `kernel-swapin`（布尔，默认关，开分层时指定）。指定了但内核不支持、或后端是 SPDK 时，打一条提示，退回原路径，不报错。查询接口里这一项报告的是实际是否生效。

### 6.4.1 平台侧下发

| 环节 | 做法 |
|---|---|
| ferrovirt | 分层模板加参数 `kernel_swapin`（布尔，默认关，内置模板都不开）。随模板参数一起下发到主机，写进虚拟机目录下 `memtier.json` 的 `profile` |
| legatus | 不用改：模板参数原样写进 `memtier.json` |
| lictor（Rust） | 发 `x-memtier-enable` 时看 `profile.kernel_swapin`，为真就在可调项里加 `kernel-swapin: true` |

lictor 里四处开分层都走这一条：开机、内存快照恢复后、观察转分层、迁移目的端的迁入准备。`x-memtier-set-policy` 不带这一项。

QEMU 不认识 `kernel-swapin`（没有这项功能的版本）时，lictor 去掉这一项重发一次并记一条警告，分层照常开。

模板里改这一项不影响已经开着分层的虚拟机，下次开分层（重启、迁移到目的端）才生效。

没有做的：Python 版 lictor 没有改；管理界面没有加这一项，目前只能通过模板接口设置。

### 6.5 代码位置

| 仓库 | 文件 | 内容 |
|---|---|---|
| kernel | `fs/userfaultfd_kres.c`、`fs/userfaultfd_kres.h` | 缺页快路径、共享区、开关 ioctl |
| kernel | `fs/userfaultfd.c` | 挂钩、poll、释放、ioctl 分发 |
| kernel | `mm/userfaultfd.c` | `uffd_kres_install()` 装页 |
| kernel | `include/uapi/linux/userfaultfd.h`、`mm/Kconfig` | 接口定义、配置项 |
| qemu | `memtier/kswapin.c`、`memtier/kswapin.h` | 共享区、arm/claim、暂停/恢复 |
| qemu | `memtier/fault.c` | 事件处理、缺页路径认领 |
| qemu | `memtier/worker.c`、`memtier.c`、`migrate.c` | 换出后 arm、整理、开关、迁移暂停 |
| qemu | `qapi/memtier.json` | `kernel-swapin` 可调项 |

## 7. 已知限制与未验证项

- **没有编译，没有运行过。** 内核代码写错的后果是宿主机崩溃，上机前必须先在虚拟机里跑。
- 钉住共享区没有计入进程的锁定内存限额。
- 快路径里读盘是同步的，一个线程一次只读一页；没有邻页预取。
- 内核路径下，页装好到 QEMU 处理事件之间，QEMU 的统计会短暂滞后。
- 性能收益是估算（见评估文档 §8.2），没有实测。

## 8. 验证计划（待环境）

1. 内核编译通过，开 `CONFIG_USERFAULTFD_KRESOLVE` 和不开各一次。
2. 内核自带的 userfaultfd 自测不回归。
3. 单虚拟机：开 `kernel-swapin`，换出后读回，校验数据一致。
4. 读盘失败注入：确认退回原路径并按原逻辑处理。
5. 并发：多 vCPU 同时访问同一页和不同页。
6. 迁移、关闭分层、槽位整理、主动换回各跑一遍。
7. 与原路径对比单次换入延迟和高并发吞吐。

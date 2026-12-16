# 内存分层虚拟机的内存快照与后端文件：测试用例

> 需求：REQ-VM-072（内存分层快照）、REQ-VM-068（恢复快照）、REQ-VM-018（内存分层）。
> 缺陷：OBS-01M9ZAT5TZW8ST931WE0KJAZN1。
> 设计：[memtier-snapshot-design.md](./memtier-snapshot-design.md) §3、[memtier-heat-observe-design.md](./memtier-heat-observe-design.md) §11.9。
> 自动化：xvirt-autotest Stage 77（`stage_77_memtier_snapshot.py`、`tools/ui_memtier_snapshot_playwright.py`）。
> 状态：v0.1，2026-12-16。用例和代码已写，**都没在真机上跑过**。

## 1. 快照拍法怎么定

| 后端文件 | 拍法 | 快照里有什么 |
|---|---|---|
| 能直接 reflink 到快照目录 | 分层（tiered） | 快照文件只含 DRAM 里的页，另有后端副本 `<快照>.memtier.raw` |
| 与虚拟机目录不在同一文件系统，自身支持 reflink | 分层（tiered） | 同上；先在原地 reflink，虚拟机恢复运行后再复制到虚拟机目录，复制完快照才成功 |
| 不支持 reflink（ext4、Fulmar、裸设备、Petrel 卷） | 全部内存页（converged） | 只有快照文件，含全部内存页 |

## 2. 端到端用例（Stage 77）

| 编号 | 用例 ID | 内容 | 需求 |
|---|---|---|---|
| TC-MTS-01 | `memtier.snapshot_cross_filesystem` | 后端在另一个 XFS 上：分层快照成功，虚拟机继续运行，后端旁边不留临时文件；keep 恢复后直接处于分层状态；merge 恢复成功；快照副本前后 SHA-256 不变；删除快照无残留 | REQ-VM-072 AC-1/2/3 |
| TC-MTS-02 | `memtier.snapshot_without_reflink` | 后端在 ext4 上：快照成功，没有后端副本，快照文件实际占用不少于客户机写过的内存量；默认恢复成功 | REQ-VM-072、068 |
| TC-MTS-03 | `memtier.snapshot_on_fulmar` | Fulmar 存储、平台自建后端：快照成功（全部内存页）、恢复成功、两次停机后后端文件都删除。没有 Fulmar 存储时跳过 | REQ-VM-072、018 |
| TC-MTS-04 | `memtier.backing_deleted_when_vm_stops` | 未开机时没有后端文件；强制断电、QEMU 被杀、lictor 停止期间退出（启动后补删）、客户机自己关机，四种情况后端都删除 | REQ-VM-018 |
| TC-MTS-05 | `memtier.ui_memory_snapshot_playwright` | 界面：勾选内存创建快照（静默选项随之不可用）→ 管理快照显示“包含内存”→ 关机后“还原到此快照”，确认框写明快照名 → 虚拟机运行且处于分层状态；页面无脚本错误 | REQ-VM-072、068 |

## 3. 单元与组件测试（lictor，随流水线跑）

| 测试 | 内容 |
|---|---|
| `memtier_snapshot_mode_follows_the_backing_filesystem` | 同一文件系统、跨文件系统、不支持 reflink、Fulmar 四种后端的拍法；旧临时文件清理；复制失败时快照失败、半成品清掉、虚拟机继续运行；恢复时反向复制 |
| `restored_memtier_backing_is_deleted_when_revert_fails_or_vm_stops` | keep 恢复后停机、恢复失败，放回来的后端都删除，快照副本保留 |
| `s05_memtier_backing_exists_only_while_running` | 开关机两轮、客户机自己关机、lictor 停着时退出后的补删 |

## 4. 没覆盖的

- 恢复后客户机内存内容逐字节比对：测试客户机只是引导扇区，没有对外输出通道。需要带 Linux 客户机时补。
- 复制期间虚拟机关机、lictor 重启：只有代码处理，没有用例。
- 大内存（≥ 64 GiB）下的耗时。
- 虚拟机休眠：功能还没做。

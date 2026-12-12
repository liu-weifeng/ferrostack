# 存储池容量阈值告警、自动暂停虚拟机与准入/快照保护设计

> 版本 v0.1（2026-12-12）· 关联需求：`REQ-STO-035`、`REQ-STO-001`（数据存储总览）、`REQ-STO-032`（虚拟机所属存储与目录布局）、`REQ-MON-006`/`REQ-MON-007`（告警规则与预置告警）
> 前置文档：[storage-pool-design.md](storage-pool-design.md)

---

## 1. 背景与目标

存储池空间耗尽是虚拟化平台最危险的稳定性事故之一：一旦池满，正在写入的虚拟机磁盘会触发 I/O 错误甚至客户机文件系统损坏，内存快照写入会直接拖垮所属存储池，继续分配新盘会雪上加霜。

当前现状存在五处缺口：
1. 预置告警 `builtin-ds-full-warning` / `builtin-ds-full-critical` 硬编码为全局 `85% / 95%`，无法按存储池独立自定义，也不支持按「指定剩余容量（GiB）」触发告警；
2. 无「容量不足时自动暂停使用该存储池的虚拟机」保护机制；
3. 创建内存快照时未拦截所属存储池超阈值情况；
4. 新建虚拟机、添加磁盘、编辑虚拟机加盘/扩盘时，UI 与后端均无按两档阈值分级提示/拦截的准入保护；
5. 前端多处存储池容量条硬编码 `>85%` 标红、`>70%` 标黄，与存储池实际配置的一档告警阈值脱节。

---

## 2. 容量阈值配置模型（支持百分比与绝对可用容量）

### 2.1 存储池级配置字段（`datastore` 表扩展）
为每个存储池支持独立容量保护配置（未显式设置时继承系统默认值）：

| 字段 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `capacity_threshold_mode` | `VARCHAR(16)` | `'percent'` | 阈值计量模式：`percent`（已用百分比）或 `free_bytes`（剩余可用容量） |
| `warn_threshold_pct` | `TINYINT UNSIGNED` | `80` | 第一档警告阈值（已用百分比，`1..99`） |
| `crit_threshold_pct` | `TINYINT UNSIGNED` | `90` | 第二档严重阈值（已用百分比，`warn < crit <= 99`） |
| `warn_free_bytes` | `BIGINT UNSIGNED NULL` | `NULL` | `free_bytes` 模式下的第一档剩余可用容量告警阈值（字节，UI 按 GiB/TiB 配置） |
| `crit_free_bytes` | `BIGINT UNSIGNED NULL` | `NULL` | `free_bytes` 模式下的第二档剩余可用容量严重阈值（`crit_free_bytes < warn_free_bytes`） |
| `auto_pause_enabled` | `TINYINT(1)` | `0` | 是否启用「超阈值自动暂停使用该存储池的虚拟机」 |
| `auto_pause_threshold_pct` | `TINYINT UNSIGNED NULL` | `95` | `percent` 模式下自动暂停阈值（约束 `>= crit_threshold_pct` 且 `<= 99`） |
| `auto_pause_free_bytes` | `BIGINT UNSIGNED NULL` | `NULL` | `free_bytes` 模式下自动暂停剩余容量阈值（约束 `<= crit_free_bytes`） |

> 校验约束：
> - `percent` 模式：`1 <= warn_threshold_pct < crit_threshold_pct <= 99`；启用自动暂停时 `crit_threshold_pct <= auto_pause_threshold_pct <= 99`。
> - `free_bytes` 模式：`warn_free_bytes > crit_free_bytes > 0`；启用自动暂停时 `0 < auto_pause_free_bytes <= crit_free_bytes`。
> - 同时在系统默认配置中将平台默认预置告警基线由 `85% / 95%` 统一调整为 **`80% / 90%`**（与 `builtin-ds-full-*` / `builtin-petrelpool-full-*` 保持一致）。

### 2.2 状态判定函数（前后端统一口径）
对任意有效 `total_bytes > 0` 的存储池，实时计算：
- `used_pct = (total_bytes - free_bytes) * 100.0 / total_bytes`
- **容量级别 `capacity_level`**：
  - `normal`：未达第一档；
  - `warning`（超第一档，未达第二档）：
    - `percent` 模式：`used_pct >= warn_threshold_pct && used_pct < crit_threshold_pct`
    - `free_bytes` 模式：`free_bytes <= warn_free_bytes && free_bytes > crit_free_bytes`
  - `critical`（达到或超过第二档）：
    - `percent` 模式：`used_pct >= crit_threshold_pct`
    - `free_bytes` 模式：`free_bytes <= crit_free_bytes`
- **是否触发自动暂停 `auto_pause_triggered`**：
  - 仅当 `auto_pause_enabled == true` 且满足 `used_pct >= auto_pause_threshold_pct`（或 `free_bytes <= auto_pause_free_bytes`）时触发。

### 2.3 API 与响应扩展
- `GET /api/vcenter/datastore` 与 `GET /api/vcenter/datastore/{id}` 统一返回容量阈值配置与实时计算状态：
  - `capacity_policy`: `{ threshold_mode, warn_threshold_pct, crit_threshold_pct, warn_free_bytes, crit_free_bytes, auto_pause_enabled, auto_pause_threshold_pct, auto_pause_free_bytes }`
  - `capacity_state`: `{ used_pct, capacity_level: "normal"|"warning"|"critical", auto_pause_triggered, deny_new_allocation, warn_new_allocation, deny_memory_snapshot, reason }`
- 新增 `PUT /api/vcenter/datastore/{id}/capacity-policy`：修改指定存储池的两档阈值与自动暂停策略，管理员可操作并记录独立 `audit` 审计日志。

---

## 3. 两档阈值告警联动

1. **告警评估**：在 `ferrovirt` 告警对账与存储容量同步周期（每次 `host_sync` 刷新容量及定时评估）按各存储池自身 `capacity_policy` 判定：
   - 达到第一档 → 触发 `warning` 告警（`alert_key = ds_cap_warn:<ds_uuid>`），消息包含存储池名、当前已用百分比、剩余容量与设定一档阈值；
   - 达到第二档 → 触发 `critical` 告警（`alert_key = ds_cap_crit:<ds_uuid>`），消息明确提示已禁止新建 VM/新增磁盘与内存快照；
   - 容量释放并低于对应阈值（带 2% 或适当回滞防抖）时自动 `resolve`。
2. **与原预置规则协调**：避免同一存储池同时产生“全局硬编码 85%/95%”与“存储池自定义 80%/90%”两条重复告警，统一以存储池生效策略作为单一事实来源（Single Source of Truth）。

---

## 4. 超阈值自动暂停虚拟机（精准作用域）

### 4.1 影响虚拟机判定规则（严格区分“数据盘”与“仅目录”）
当存储池 `DS` 开启 `auto_pause_enabled` 且触发自动暂停阈值时：
- **必须暂停**：所有当前处于 `running` 状态、且**至少有一块虚拟磁盘（系统盘或数据盘）位于 `DS` 上**的虚拟机（以 `vm_disk.datastore_id = DS.id` 为主，兼顾挂载路径前缀与 `petrel_pool_id` 精确匹配）；
- **不得暂停**：**仅虚拟机目录（`owner_datastore_id = DS.id`）位于 `DS` 上、但所有虚拟磁盘均在其他存储池上的虚拟机**（因其正常运行时不会向 `DS` 持续写入磁盘数据块）。

### 4.2 暂停执行、状态标记与恢复策略
1. **暂停方式**：控制面通过现有 `suspend`（QEMU `stop` / pause）任务暂停目标 VM，保留内存与 CPU 现场避免数据损坏；按 VM 并发/去重避免重复下发。
2. **状态标记与可见性**：
   - 在 VM 状态或扩展元数据记录 `pause_reason = "datastore_capacity_exhausted"` 及触发存储池名/UUID；
   - 触发 `critical` 告警与审计/系统事件，在管理中心与单机 UI 的虚拟机列表/详情明确提示「因存储池 <名称> 可用容量不足已自动暂停」。
3. **恢复安全原则**：
   - 当存储池空间未释放回安全线以下时，手动“恢复运行（resume）”给出明确风险提示或阻断（待确认）；
   - 当存储池扩容或清理后容量恢复到安全线以下时，**默认不自动拉起 VM**（防止未确认业务一致性或瞬间再度写爆），而是解除告警并提示运维人员手动确认恢复。

---

## 5. 内存快照保护（基于虚拟机所属目录存储池）

1. **原理**：虚拟机内存快照保存在所属存储池目录 `{vm_dir}/snapshots/{snap_uuid}.memory`（`REQ-STO-032`）。
2. **后端强制拦截（`ferrovirt/src/service/snapshot.rs`）**：
   - 创建快照且 `include_memory == true` 时，查询虚拟机所属存储池 `owner_ds` 的最新容量状态：
     - 若 `owner_ds.capacity_level` 为 `warning` 或 `critical`（即已达到/超过第一档阈值），**直接拒绝创建内存快照**；
     - 即使未达第一档阈值，若预估内存镜像体积（VM 内存大小）导致写入后剩余空间不足或直接触及第二档阈值，也应拒绝并给出原因。
   - 返回明确错误码与可读原因（包含存储池名、当前已用比例/剩余容量与阈值，以及“请释放空间或取消勾选包含内存创建仅磁盘快照”建议）。
   - 不包含内存的纯磁盘快照按磁盘所在存储池做第二档容量保护检查，不因仅目录超一档而误拦（但磁盘所在池超第二档时仍应提示或拒绝以防 COW 写爆）。
3. **前端提前提示与限制（`TakeSnapshotDialog` / `VMSnapshots`）**：
   - 打开创建快照弹窗时读取 VM 所属存储池的 `capacity_state`；
   - 当 `deny_memory_snapshot == true` 时，直接禁用「包含虚拟机内存」勾选框并在下方展示明确原因提示。

---

## 6. 新建虚拟机、添加磁盘与编辑虚拟机加盘的两档准入限制

| 场景 | 仅超第一档（`warning`，默认 80%） | 超过第二档（`critical`，默认 90%） |
|---|---|---|
| **新建虚拟机**（选所属存储 / 选系统盘或数据盘存储） | UI 显示醒目风险提示（含已用%/剩余容量与阈值），允许继续 | UI 禁用该存储池选项（或禁止提交）并展示拒绝原因；**后端强制拒绝** |
| **编辑虚拟机 → 新增磁盘 / 磁盘扩容** | UI 显示醒目风险提示，允许继续 | UI 禁用/拦截并展示拒绝原因；**后端强制拒绝** |
| **从模板部署 / 克隆虚拟机 / 磁盘迁移至目标池** | UI 显示风险提示，允许继续 | UI 禁用/拦截；**后端强制拒绝** |

- 后端校验落点：`ferrovirt` 统一封装 `datastore_capacity::check_allocation(pool, ds_uuid, extra_bytes)`，在 `create_vm`、`deploy_from_template`、`clone_vm`、`update_vm`（新增磁盘或扩大磁盘）、`migrate_disk`、`create_volume` 入口全部生效，杜绝绕过 UI 写入。

---

## 7. 容量条视觉规范（红线与第一档阈值一致）

- **统一规则**：当存储池可用容量少于**第一档设置的阈值**（即 `capacity_level == "warning"` 或 `capacity_level == "critical"`，如默认已用 ≥ 80%，或剩余可用容量 ≤ 用户设定的第一档剩余容量）时，容量条与百分比数值一律使用**红色（`var(--xv-error)`）**！
- 未达到第一档阈值时使用正常色（如默认主题蓝/绿色；可在接近一档前如 ≥ 70% 时保持正常色或中性色，避免与第一档红线混淆）。
- **全 UI 覆盖点**（抽取共用辅助函数 `datastoreBarTone(ds)`，消除全部硬编码 `pct > 85` / `pct > 70`）：
  1. 管理中心数据存储列表（`Tabs.jsx` `DatastoreTable`）
  2. 管理中心数据存储摘要页与主机/集群容量条（`TabsV2.jsx` `SummaryDatastore` / `Meter`）
  3. 单机存储池列表与详情页（`DatastoresView.jsx`、`DatastoreDetail.jsx`）
  4. 新建虚拟机、编辑虚拟机、模板部署、克隆向导中的存储池选择器（内嵌容量条 + 警告/禁用标签）
  5. 存储池详情 → 「配置 / 容量阈值」编辑表单（管理中心与单机控制台双端支持设置两档阈值与自动暂停策略）

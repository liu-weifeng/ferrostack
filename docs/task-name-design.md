# 任务名称设计

> 版本：v0.5（2026-12-01，已实施）。v0.5：4.1 节 `name_params` 列改为 `LONGTEXT`。v0.4：取消 N5（xvirtctl 没有任务命令），4.3 节改为只有日志。v0.3：3.3 节缺失参数改为前端省略。v0.2：第 9 节三项已定
> 范围：ferrovirt（任务的产生与存储）、xvirt-client（任务栏、任务列表、事件页按语言显示）。
> 关联：[错误码设计](error-code-design.md)（共用语言配置、登记表与生成脚本）、[任务并发控制](task-concurrency-control.md)（父子任务）。

## 0. 要解决的问题

每个任务需要一个**简短的名字**，显示在任务栏、任务列表、虚拟机的“任务”页和事件页上，例如“迁移虚拟机 web-01”。名字要求：

- 一眼看出**做什么、对谁做**；
- 支持**英文、中文、日文、韩文**四种语言，按用户的语言显示，以后可以再加语言；
- 和失败信息分开：名字说“这是什么任务”，失败信息（错误码）说“为什么失败”。

## 1. 现状

已经有一半机制：

| 位置 | 现在的做法 |
|---|---|
| ferrovirt | `task.kind` 列存任务种类（`createVm`、`migrateVm`…，`TaskManager::create(object_type, action, …)` 的 `action`）；`TaskInfo.object` 带主对象的 `{type, uuid, name}` |
| xvirt-client | `i18n/index.js` 的 `taskName(task, lang)`：查 `task.<kind>` 模板，用 `object.name` 填 `{name}`；查不到退回 `task.message`、再退回 uuid。`zh.js`、`en.js` 各 47 条 |

问题：

1. **种类对不上。** ferrovirt 实际产生 60 种 kind（不少是用变量传进 `create` 的，如电源操作、存储迁移、petrel 操作），其中 13 种前端没有模板：`deployFromTemplate`、`bindDistributedSwitchCluster`、`migrateStorageOnline/Offline/ToPetrel/FromPetrel`、`petrelNodeAdd`、`petrelNodeRemove`、`petrelDisksAdd`、`petrelMonPromote`、`petrelOsdReplace`、`petrelOsdIn`、`petrelVolumeMigrate`。两边各写各的，没有检查。
2. **名字在显示时才拼。** 用的是**当前**的 `object.name`：对象改名后，历史任务的名字跟着变；对象删掉后（删除虚拟机、删除快照）名字里的对象名变空。
3. **只有一个参数 `{name}`。** “迁移虚拟机 web-01 到 host-3”“克隆 tpl-a 为 web-02”这类名字拼不出来；建 Bond、设置 SR-IOV 等主机操作连主机名都没有。
4. **只有中文、英文**，回退语言是中文。
5. **前端以外看不到名字。** 命令行、接口调用方、日志里只有 kind。
6. **部分调用没传语言。** `TaskDock.jsx` 调 `taskName(t)` 没传语言，任务栏总显示默认语言。

## 2. 名字的组成

```
任务名 = 模板(kind, 语言) 填入 参数(name_params)
```

- **kind**：任务种类，小驼峰英文，稳定不变（已有）。一个 kind 对应一条名字模板。
- **name_params**：建任务时确定的参数快照，JSON 对象，例如 `{"vm":"web-01","host":"host-3"}`。
- **模板**：每种语言一份，参数写 `{名字}`。

例：

```toml
[[task]]
kind   = "migrateVm"
params = ["vm", "host"]
en     = "Migrate VM {vm} to {host}"
zh     = "迁移虚拟机 {vm} 到 {host}"
ja     = "仮想マシン {vm} を {host} に移行"
ko     = "가상 머신 {vm}을(를) {host}(으)로 마이그레이션"
```

### 2.1 参数在建任务时定下

`name_params` 在 `TaskManager::create` 时写入任务表，之后不再变化：

- 对象改名不影响已有任务的名字（任务名记录的是“当时对谁做的”）；
- 对象删除后名字照样完整；
- 显示时不需要再查对象表。

参数值是**对象名**，不是 uuid。对象没有名字时（如主机）用界面上显示的那个标识（主机用主机名，没有就用 IP）。uuid 仍在 `object` / `related` 里，前端可以做成链接。

### 2.2 简短

名字显示在任务栏里，要短：

- 模板写成“动词 + 对象类型 + 对象名”，只放**区分任务所必需**的参数（目的主机、新名字之类），细节（盘数、大小、选项）不放进名字，放在任务详情里；
- 模板本身（不含参数）显示宽度不超过 32：ASCII 字符算 1，中日韩全角字符算 2，即英文不超过 32 个字符、中日韩不超过 16 个字（混写时按宽度合计）；CI 检查；
- 参数值由前端截断显示（单个参数超过 24 个字符时截断加省略号），完整名字放在鼠标悬停提示里；
- 一个模板最多 3 个参数。

### 2.3 枚举参数

和错误码模板相同：`{mode:migrate_mode}` 表示参数值是枚举，显示时先按 `enum.migrate_mode.<值>` 翻译再填入。例如“迁移虚拟机 web-01（在线）”。

### 2.4 批量与子任务

- 批量操作在父任务名里写数量：`batchStartVm` → “启动 {count} 台虚拟机”；每台的子任务各用自己的名字（“启动虚拟机 web-01”）。
- 子任务（并发控制 3.5 节）按自己的 kind 起名，不加父任务前缀；任务列表按 `parent_uuid` 缩进显示归属。

### 2.5 名字与失败信息

任务栏一行显示：**名字 + 状态 + 进度**。失败时，名字不变，在下面一行或详情里按错误码显示失败原因（错误码设计 4.2 节）。`task.message` 不再兼作名字。

## 3. 多语言

### 3.1 语言

首批英文 `en`、中文 `zh`、日文 `ja`、韩文 `ko`。语言列表**与错误码共用**登记表里的 `[languages]` 配置（错误码设计 4.1.1 节）：`required` 中的语言每个 kind 都必须有模板，缺一种 CI 失败；`optional` 中的语言可以只翻一部分；回退语言 `en`。加新语言的步骤与错误码相同，不改业务代码。

### 3.2 用户语言

和界面语言一致：前端用当前选择的界面语言；接口按请求头 `Accept-Language` 选（取第一个支持的语言，没有就用英文）。

### 3.3 查找顺序

前端显示：

1. 当前语言的 `task.<kind>` 模板；
2. 英文模板；
3. 服务端渲染好的英文名字 `task.name`（第 4.1 节）；
4. kind 原文；
5. 都没有时显示“任务”加 uuid 前 8 位。

参数缺失时（例如创建快照时没填名字，快照名要到执行时才生成）前端直接省略该参数，不显示 `{snapshot}`，不报错；服务端存的英文 `task.name` 和日志里保留 `{参数}` 原样，便于发现漏传。旧任务（没有 `name_params`）按参数类型从任务的主对象、关联对象取对象名填入。

## 4. 存储与接口

### 4.1 任务表

| 列 | 说明 |
|---|---|
| `kind VARCHAR(64)` | 已有 |
| `name_params LONGTEXT NULL` | 新增，参数快照（JSON 文本）。字符集 `utf8mb4`、排序规则 `utf8mb4_unicode_ci`；不用 `JSON` 类型：MariaDB 把它存成二进制排序的 `LONGTEXT`，ferrovirt（sqlx）按字符串读取时报类型不匹配（ferrovirt `565d13d` 修正，启动时自动改已有的列） |
| `name VARCHAR(255) NULL` | 新增，建任务时用**英文**模板渲染好的名字；给日志、命令行、旧前端、第三方调用方用，不随服务端地区变化 |

旧任务没有 `name_params`：前端仍按现在的办法用 `object.name` 填 `{name}`（兼容），这些任务的 `name` 留空。

### 4.2 TaskInfo

`TaskInfo` 加两个字段，接口返回、WebSocket `task.update` 推送都带上：

```json
{
  "uuid": "…",
  "kind": "migrateVm",
  "name": "Migrate VM web-01 to host-3",
  "name_params": {"vm": "web-01", "host": "host-3"},
  "status": "running",
  "object": {"type": "vm", "uuid": "…", "name": "web-01"},
  …
}
```

接口带 `Accept-Language` 时，`name` 按该语言渲染（服务端也有生成的模板表）；不带时为英文。数据库里存的始终是英文。

### 4.3 日志

- ferrovirt 任务排队、开始、成功、失败的日志带 `task_name`（英文），用 `xvirtctl logs ferrovirt` 可以看到。
- 命令行不另做：xvirtctl 是服务管理和部署脚本，没有任务列表或等待任务的命令，也没有别的命令行工具查任务。

## 5. 登记表与代码生成

### 5.1 登记表

kind 和名字模板放在 `ferrostack/errcodes/` 目录下单独一个文件 `tasks.toml`，语言列表读错误码 `registry.toml` 的 `[languages]`，不重复配置。生成脚本是同目录的 `gen_tasks.py`（与错误码的 `gen.py` 分开，两边可以独立改）。`tasks.toml` 另有一个 `[unknown]` 表，给未知 kind 的通用名字（“任务”）。字段：

| 字段 | 必填 | 说明 |
|---|---|---|
| `kind` | 是 | 小驼峰，全局唯一，一经发布不改、不复用 |
| `object` | 是 | 主对象类型（`vm`、`host`、`datastore`、`network`、`petrel`、`cluster`、`vm_snapshot`…），与 `TaskManager::create` 的 `object_type` 一致 |
| `params` | 是 | 参数名列表（可空） |
| `en`/`zh`/`ja`/`ko`… | 按语言配置 | 各语言模板 |
| `deprecated` | 否 | 不再产生的 kind 标记为 `true`，保留模板以显示历史任务 |

### 5.2 生成

- **Rust**：`ferrovirt/src/task_kinds.rs`：`enum TaskKind`（每个 kind 一个成员，带 `as_str()`、`object_type()`、`params()`、`from_kind()`、`template(lang)`），以及 `render`、`render_kind`、`pick_lang`（解析 `Accept-Language`）、`unknown_name`。`TaskManager::create` 的 `action: &str` 改为 `kind: TaskKind`，并加参数 `name_params`；写不存在的 kind 编译不过。
- **JS**：`xvirt-client/src/i18n/tasks.<lang>.js`（每种语言一份，含 `task.unknown`），由各语言包引入，取代现在手写的 47 条 `task.*`；`tasks.meta.js` 给出每个 kind 的对象类型、参数名和是否已废弃。
- **Python**（lictor 不建任务，暂不生成）。

用法：`python3 errcodes/gen_tasks.py` 只校验；`--write` 写入生成文件；`--check` 检查生成文件是否与登记表一致；`--scan ferrovirt` 列出登记了但代码里找不到的 kind（警告）。CI 流水线 `PIPE-FS-ERRCODES-CI`（`ci/cairn-pipeline-errcodes.json`）跑校验和 `test_gen_tasks.py`。

### 5.3 CI 检查

- 每个 kind 的 `required` 语言模板齐全；
- 模板里的 `{参数}` 与 `params` 一致，所有语言用的参数集合相同；
- 模板长度不超过第 2.2 节的上限；
- 生成的文件与登记表一致（没手改生成文件）；
- 没有标 `deprecated` 却在代码里找不到使用处的 kind 给出警告。

## 6. 迁移

1. 按 ferrovirt 现有 `create` 调用整理出全部 kind（60 种，含变量传入的电源操作、资源规划、存储迁移、petrel 等），与前端现有 47 条合并（已完成，N1）；
2. 现有中英模板搬进登记表，补参数（如 `migrateVm` 加 `{host}`）、补日文和韩文（已完成，N1）；
3. 改 `TaskManager::create` 签名，各调用处传 `TaskKind` 和参数；存储迁移、资源规划等用变量传 kind 的地方改为枚举；
4. 前端改用生成的模板表，回退语言改为英文，`TaskDock` 等调用处补传语言；
5. 旧任务（无 `name_params`）按第 4.1 节兼容显示。

## 7. 测试

- 生成脚本：缺语言、参数不一致、超长、重复 kind 各有一个失败用例；
- ferrovirt：建任务后 `name`、`name_params` 正确；对象改名、删除后任务名不变；`Accept-Language: ja` 时接口返回日文名字；
- 前端：四种语言各显示一遍任务栏；旧任务（无参数）、未知 kind、缺语言模板的回退。

## 8. 实施顺序

| 步骤 | 内容 | 依赖 |
|---|---|---|
| N1 | 登记表 `tasks.toml` + 生成脚本（与错误码 C1 共用），整理全部 kind、补齐四种语言 | 错误码 C1 的生成脚本；没做时先单独实现，C1 再合并 |
| N2 | ferrovirt：任务表加列、`TaskKind` 枚举、`create` 改签名、各调用处传参数 | N1 |
| N3 | 接口与推送带 `name`/`name_params`，`Accept-Language` 渲染，日志带任务名 | N2 |
| N4 | xvirt-client：生成的模板表接入，加 `ja.js`、`ko.js` 语言包（与错误码共用），英文回退，修 `TaskDock` 未传语言 | N1 |
| ~~N5~~ | ~~xvirtctl 显示任务名~~：已取消，xvirtctl 没有任务命令（4.3 节） | — |

## 9. 已定事项

1. 模板长度上限：英文 32 字符、中日韩 16 字（不含参数）；
2. 主机作为参数时用主机名，没有主机名时用 IP；
3. REQ-UI-007（中/英/日界面）由需求负责人另行调整，本设计按英文、中文、日文、韩文四种实施。

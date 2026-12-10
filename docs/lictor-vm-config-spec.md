# 虚拟机配置文件规范：配置文件到配置对象的映射

- 版本：v0.1（2026-12-09）
- 状态：初稿，待评审
- 适用范围：主机上的虚拟机执行服务 lictor（Rust 版）。Python 版的现有行为是这份规范的出发点，差异见第 7 节。
- 相关文档：`docs/lictor-rust-design.md`（lictor Rust 重构设计方案）

## 1. 这份规范管什么

每台虚拟机有一份配置文件，lictor 开机、热插拔、迁移时都要先把它读成内存里的一个配置对象，后面的环节只看这个对象。这份规范规定的就是这一步：配置文件里的每一项对应对象里的哪个字段、是什么类型、没写时取什么值、写错了怎么办。

规范的正本是一张表，放在代码仓库里：`lictor/rust/crates/lictor-xml/mapping.tsv`，一行一个字段，共 298 行。本文第 5 节是这张表的可读版本，由表生成；两者不一致时以仓库里的表为准。

本版只覆盖"读"。把对象写回配置文件、从对象生成 QEMU 命令行，是后续两版要补的内容（第 8 节）。

## 2. 配置文件

- 位置：`/datastore/<存储>/<虚拟机 UUID>/config.xml`。
- 格式：libvirt 域 XML 的一个子集，根元素是 `<domain>`，另有几项平台扩展（第 6 节）。
- 写入方：主机代理 legatus 根据管理面下发的配置生成整份文件（`vm_offline/xml_builder.rs`）；lictor 只在个别场景改写其中的局部。
- 读取方：lictor。

对 XML 本身的要求：

| 项 | 规定 |
|---|---|
| 编码 | UTF-8 |
| 大小 | 不超过 4 MiB |
| 嵌套 | 不超过 64 层 |
| 文档类型声明（`<!DOCTYPE>`） | 不允许，遇到即拒绝。因此也不存在自定义实体和外部实体 |
| 实体 | 只认 `&lt;` `&gt;` `&amp;` `&quot;` `&apos;` 和数字字符引用 |
| 注释、XML 声明、处理指令 | 允许，读取时跳过 |
| 同一元素上重复的属性 | 不允许 |
| 命名空间 | 不解析。带前缀的名字整体当作名字，只会出现在原样保留的 `<metadata>` 里 |

## 3. 配置对象

配置对象叫 `VmConfig`，定义在 `lictor-xml/src/model.rs`。结构上分三层：

- 顶层字段：名称、内存、vCPU、引导、开关机策略等；
- 三个可选的子对象：`cpu`、`clock`、`pm`；
- 设备列表 `devices`：每项是 20 类设备之一，保持配置文件里的先后顺序（顺序会影响 QEMU 命令行），并带一个 `xml_index` 记下它是 `<devices>` 下的第几个子元素（从 0 数，不认识的元素也占号），用来把对象里的设备对回文件里的位置。

字段取值的约定：

- 没写的可选项是"无"，不用空字符串代替；
- 要参与计算的数值是整数；只是原样转交给 QEMU 的值（地址、端口、队列深度等）保留为字符串，不改写大小写和进制；
- `yes`/`no`、`on`/`off` 读成布尔。

## 4. 通用规则

映射表里每一行都遵守下面的规则，表里只写各行特有的部分。

1. **不认识的内容跳过。** 表里没有的元素和属性一律忽略，不报错。这保证新版本写入方加了字段，旧版本读取方仍能读。
2. **重复出现取后者。** 只应出现一次的元素写了多次时，后面的覆盖前面的；表里注明"第一个"的除外。
3. **字符串原样取用。** 不去首尾空白，不改大小写。
4. **整数必须是整数。** 去掉首尾空白后按十进制读；读不出来是错误，报出位置（第 4.1 节）。表里注明"不是纯数字的当没写"的除外。
5. **布尔只认一个值。** 表里写"yes 为真"的，只有 `yes` 为真，`Yes`、`true`、`1` 都算假；"元素出现即为真"的不看内容。
6. **CPU 集合。** 形如 `1-4,^3,6`：逗号分隔，每项是一个编号、一个 `起-止` 范围，或以 `^` 开头表示排除；空项忽略；编号必须小于 65536。读出来是升序、无重复的编号列表。
7. **地址。** 设备的 `<address>` 按 `type` 分四种（第 5.3 节），其他 `type` 当没写。各项原样保留为字符串。
8. **原样保留的内容。** `<metadata>` 的各个子元素和 `<seclabel>` 不解释，以去掉排版空白的 XML 片段保留在对象里，供写回时原样放回。

### 4.1 出错时

读取要么得到完整的对象，要么失败，不返回读了一半的对象。失败分两种：

| 种类 | 含义 | 带的信息 |
|---|---|---|
| 语法错误 | 不是合法的 XML，或违反第 2 节的要求 | 行号、列号、原因 |
| 取值错误 | XML 合法，但某一项的值不符合映射表 | 位置和原因，位置形如 `/domain/devices/disk[2]/driver/@queues`（方括号里是同名设备中的第几个，从 1 数） |

## 5. 映射表

位置的写法：`a/b` 是子元素，`@x` 是属性，`text()` 是元素的文本。顶层字段的位置相对 `<domain>`；设备字段的位置相对该设备的元素。

### 5.1 顶层

| 对象字段 | 配置文件里的位置 | 类型 | 缺省 | 规则 |
|---|---|---|---|---|
| `virt_type` | `@type` | 字符串 | 无 | — |
| `id` | `@id` | 字符串 | 无 | — |
| `uuid` | `uuid/text()` | 字符串 | 无 | — |
| `name` | `name/text()` | 字符串 | 无 | — |
| `memory` | `memory/text()` | 整数 | 524288000 | 必须是整数 |
| `memory_unit` | `memory/@unit` | 字符串 | KiB | — |
| `current_memory` | `currentMemory/text()` | 整数 | 无 | 必须是整数 |
| `current_memory_unit` | `currentMemory/@unit` | 字符串 | KiB | — |
| `max_memory_size` | `maxMemory/text()` | 整数 | 无 | 必须是整数；单位同 memory_unit |
| `max_memory_slots` | `maxMemory/@slots` | 整数 | 0 | — |
| `vcpus` | `vcpu/text()` | 整数 | 1 | 必须是整数 |
| `vcpu_placement` | `vcpu/@placement` | 字符串 | 无 | — |
| `current_vcpus` | `vcpu/@current` | 整数 | 无 | — |
| `cpuset` | `vcpu/@cpuset` | CPU 集合 | 无 | 表达式见通用规则；结果升序 |
| `resource_partition` | `resource/partition/text()` | 字符串 | 无 | — |
| `cpu` | `cpu` | 对象 | 无 | 有 <cpu> 元素才有 |
| `features` | `features/*` | 名字列表 | 空 | 每个子元素的元素名，按出现顺序 |
| `clock` | `clock` | 对象 | 无 | 有 <clock> 元素才有 |
| `pm` | `pm` | 对象 | 无 | 有 <pm> 元素才有 |
| `on_poweroff` | `on_poweroff/text()` | 字符串 | 无 | — |
| `on_reboot` | `on_reboot/text()` | 字符串 | 无 | — |
| `on_crash` | `on_crash/text()` | 字符串 | 无 | — |
| `os_type` | `os/type/text()` | 字符串 | 无 | — |
| `os_arch` | `os/type/@arch` | 字符串 | 无 | — |
| `os_mach_type` | `os/type/@machine` | 字符串 | 无 | — |
| `os_firmware` | `os/@firmware` | 字符串 | 无 | 空串当没写 |
| `os_loader` | `os/loader/text()` | 字符串 | 无 | — |
| `os_loader_type` | `os/loader/@type` | 字符串 | 无 | 只认 pflash，其余当没写 |
| `os_loader_secure` | `os/loader/@secure` | 布尔 | 无 | yes 为真；其余当没写 |
| `os_loader_stateless` | `os/loader/@stateless` | 布尔 | 无 | yes 为真；其余当没写 |
| `os_nvram` | `os/nvram/text()` | 字符串 | 无 | — |
| `os_nvram_template` | `os/nvram/@template` | 字符串 | 无 | 空串当没写 |
| `os_kernel` | `os/kernel/text()` | 字符串 | 无 | — |
| `os_initrd` | `os/initrd/text()` | 字符串 | 无 | — |
| `os_cmdline` | `os/cmdline/text()` | 字符串 | 无 | — |
| `os_root` | `os/root/text()` | 字符串 | 无 | — |
| `os_init_path` | `os/init/text()` | 字符串 | 无 | — |
| `os_init_env` | `os/initenv/@name + text()` | 名值列表 | 空 | 同名的后者覆盖前者；没有 name 的跳过 |
| `os_boot_dev` | `os/boot/@dev` | 字符串列表 | 空 | 按出现顺序 |
| `os_bootmenu` | `os/bootmenu/@enable` | 布尔 | 否 | yes 为真 |
| `perf_events` | `perf/event/@name` | 字符串列表 | 空 | 只收 enabled=yes 的 |
| `metadata` | `metadata/*` | XML 片段列表 | 空 | 各子元素原样保留，不解释 |
| `seclabels` | `seclabel` | XML 片段列表 | 空 | 原样保留，不解释 |
| `devices` | `devices/*` | 设备列表 | 空 | 按出现顺序；不认识的设备跳过 |

### 5.2 处理器、时钟、电源管理

| 对象字段 | 配置文件里的位置 | 类型 | 缺省 | 规则 |
|---|---|---|---|---|
| `cpu.mode` | `cpu/@mode` | 字符串 | 无 | — |
| `cpu.match` | `cpu/@match` | 字符串 | exact | — |
| `cpu.check` | `cpu/@check` | 字符串 | 无 | — |
| `cpu.arch` | `cpu/arch/text()` | 字符串 | 无 | — |
| `cpu.model` | `cpu/model/text()` | 字符串 | 无 | — |
| `cpu.model_fallback` | `cpu/model/@fallback` | 字符串 | 无 | — |
| `cpu.vendor` | `cpu/vendor/text()` | 字符串 | 无 | — |
| `cpu.sockets` | `cpu/topology/@sockets` | 整数 | 无 | — |
| `cpu.dies` | `cpu/topology/@dies` | 整数 | 无 | — |
| `cpu.clusters` | `cpu/topology/@clusters` | 整数 | 无 | — |
| `cpu.cores` | `cpu/topology/@cores` | 整数 | 无 | — |
| `cpu.threads` | `cpu/topology/@threads` | 整数 | 无 | — |
| `cpu.features` | `cpu/feature` | 对象列表 | 空 | policy=disable 的不收；同名只收第一个 |
| `cpu.features.name` | `cpu/feature/@name` | 字符串 | 无 | — |
| `cpu.features.policy` | `cpu/feature/@policy` | 字符串 | require | — |
| `cpu.numa` | `cpu/numa/cell` | 对象列表 | 无 | 有 <numa> 元素才有 |
| `cpu.numa.id` | `cpu/numa/cell/@id` | 整数 | 无 | — |
| `cpu.numa.cpus` | `cpu/numa/cell/@cpus` | CPU 集合 | 无 | — |
| `cpu.numa.memory` | `cpu/numa/cell/@memory` | 整数 | 无 | — |
| `cpu.numa.memAccess` | `cpu/numa/cell/@memAccess` | 字符串 | 无 | — |
| `clock.offset` | `clock/@offset` | 字符串 | 无 | — |
| `clock.timers` | `clock/timer` | 对象列表 | 空 | — |
| `clock.timers.name` | `clock/timer/@name` | 字符串 | 无 | — |
| `clock.timers.tickpolicy` | `clock/timer/@tickpolicy` | 字符串 | 无 | — |
| `clock.timers.present` | `clock/timer/@present` | 布尔 | 无 | yes 为真，其余为假 |
| `pm.suspend_to_mem` | `pm/suspend-to-mem/@enabled` | 布尔 | 否 | yes 为真 |
| `pm.suspend_to_disk` | `pm/suspend-to-disk/@enabled` | 布尔 | 否 | yes 为真 |

### 5.3 设备地址

出现在各设备的 `device_addr` 字段里。位置相对所在的设备元素。

| 对象字段 | 配置文件里的位置 | 类型 | 缺省 | 规则 |
|---|---|---|---|---|
| `address.pci.domain` | `address[@type='pci']/@domain` | 字符串 | 无 | 原样保留 |
| `address.pci.bus` | `address[@type='pci']/@bus` | 字符串 | 无 | 原样保留 |
| `address.pci.slot` | `address[@type='pci']/@slot` | 字符串 | 无 | 原样保留 |
| `address.pci.function` | `address[@type='pci']/@function` | 字符串 | 无 | 原样保留 |
| `address.pci.multifunction` | `address[@type='pci']/@multifunction` | 字符串 | 无 | 原样保留 |
| `address.drive.controller` | `address[@type='drive']/@controller` | 字符串 | 无 | 原样保留 |
| `address.drive.bus` | `address[@type='drive']/@bus` | 字符串 | 无 | 原样保留 |
| `address.drive.target` | `address[@type='drive']/@target` | 字符串 | 无 | 原样保留 |
| `address.drive.unit` | `address[@type='drive']/@unit` | 字符串 | 无 | 原样保留 |
| `address.usb.bus` | `address[@type='usb']/@bus` | 字符串 | 无 | 原样保留 |
| `address.usb.port` | `address[@type='usb']/@port` | 字符串 | 无 | 原样保留 |
| `address.virtio-serial.controller` | `address[@type='virtio-serial']/@controller` | 字符串 | 无 | 原样保留 |
| `address.virtio-serial.bus` | `address[@type='virtio-serial']/@bus` | 字符串 | 无 | 原样保留 |
| `address.virtio-serial.port` | `address[@type='virtio-serial']/@port` | 字符串 | 无 | 原样保留 |

### 5.4 磁盘的后备链

出现在磁盘的 `backing_store` 字段里，逐层嵌套。位置相对所在的磁盘元素（或上一层 `<backingStore>`）。

| 对象字段 | 配置文件里的位置 | 类型 | 缺省 | 规则 |
|---|---|---|---|---|
| `backing_store.index` | `backingStore/@index` | 字符串 | 无 | — |
| `backing_store.source_type` | `backingStore/@type` | 字符串 | 无 | — |
| `backing_store.source_file` | `backingStore/source/@file` | 字符串 | 无 | — |
| `backing_store.source_protocol` | `backingStore/source/@protocol` | 字符串 | 无 | — |
| `backing_store.source_name` | `backingStore/source/@name` | 字符串 | 无 | — |
| `backing_store.source_hosts` | `backingStore/source/host/@name` | 字符串列表 | 空 | — |
| `backing_store.source_ports` | `backingStore/source/host/@port` | 字符串列表 | 空 | 与 source_hosts 一一对应 |
| `backing_store.driver_name` | `backingStore/driver/@name` | 字符串 | 无 | — |
| `backing_store.driver_format` | `backingStore/driver/@type` | 字符串 | 无 | — |
| `backing_store.backing_store` | `backingStore/backingStore` | 对象 | 无 | 有子元素才有；逐层嵌套 |

### 5.5 设备

`<devices>` 下认得的元素共 20 类。`<hostdev>` 的 `type` 既不是 `pci` 也不是 `usb` 的、以及其他元素名，都跳过。

#### 模拟器程序 `<emulator>`

对象里的类别名：`emulator`。

| 对象字段 | 配置文件里的位置 | 类型 | 缺省 | 规则 |
|---|---|---|---|---|
| `emulator` | `text()` | 字符串 | 无 | — |

#### 磁盘 `<disk>`

对象里的类别名：`disk`。

| 对象字段 | 配置文件里的位置 | 类型 | 缺省 | 规则 |
|---|---|---|---|---|
| `source_type` | `@type` | 字符串 | 无 | — |
| `source_device` | `@device` | 字符串 | disk | — |
| `snapshot` | `@snapshot` | 字符串 | 无 | — |
| `driver_name` | `driver/@name` | 字符串 | 无 | — |
| `driver_format` | `driver/@type` | 字符串 | 无 | — |
| `driver_cache` | `driver/@cache` | 字符串 | 无 | — |
| `driver_discard` | `driver/@discard` | 字符串 | 无 | — |
| `driver_io` | `driver/@io` | 字符串 | 无 | — |
| `driver_iommu` | `driver/@iommu` | 布尔 | 否 | on 为真 |
| `driver_perf` | `driver/@perf` | 布尔 | 否 | on 为真；平台扩展 |
| `driver_iothreads` | `driver/@iothreads` | 整数 | 无 | 平台扩展 |
| `driver_queues` | `driver/@queues` | 整数 | 无 | 平台扩展 |
| `source_path` | `source/@file \| @dev \| @dir` | 字符串 | 无 | type=file 取 file，block 取 dev，mount 取 dir |
| `source_protocol` | `source/@protocol` | 字符串 | 无 | 仅 type=network |
| `source_name` | `source/@name` | 字符串 | 无 | 仅 type=network |
| `source_hosts` | `source/host/@name` | 字符串列表 | 空 | 仅 type=network |
| `source_ports` | `source/host/@port` | 字符串列表 | 空 | 仅 type=network；与 source_hosts 一一对应 |
| `target_dev` | `target/@dev` | 字符串 | 无 | type=mount 时不取 |
| `target_path` | `target/@dir` | 字符串 | 无 | 仅 type=mount |
| `target_bus` | `target/@bus` | 字符串 | 无 | — |
| `serial` | `serial/text()` | 字符串 | 无 | — |
| `disk_read_bytes_sec` | `iotune/read_bytes_sec/text()` | 整数 | 无 | 不是纯数字的当没写 |
| `disk_read_iops_sec` | `iotune/read_iops_sec/text()` | 整数 | 无 | 不是纯数字的当没写 |
| `disk_write_bytes_sec` | `iotune/write_bytes_sec/text()` | 整数 | 无 | 不是纯数字的当没写 |
| `disk_write_iops_sec` | `iotune/write_iops_sec/text()` | 整数 | 无 | 不是纯数字的当没写 |
| `disk_total_bytes_sec` | `iotune/total_bytes_sec/text()` | 整数 | 无 | 不是纯数字的当没写 |
| `disk_total_iops_sec` | `iotune/total_iops_sec/text()` | 整数 | 无 | 不是纯数字的当没写 |
| `disk_read_bytes_sec_max` | `iotune/read_bytes_sec_max/text()` | 整数 | 无 | 不是纯数字的当没写 |
| `disk_write_bytes_sec_max` | `iotune/write_bytes_sec_max/text()` | 整数 | 无 | 不是纯数字的当没写 |
| `disk_total_bytes_sec_max` | `iotune/total_bytes_sec_max/text()` | 整数 | 无 | 不是纯数字的当没写 |
| `disk_read_iops_sec_max` | `iotune/read_iops_sec_max/text()` | 整数 | 无 | 不是纯数字的当没写 |
| `disk_write_iops_sec_max` | `iotune/write_iops_sec_max/text()` | 整数 | 无 | 不是纯数字的当没写 |
| `disk_total_iops_sec_max` | `iotune/total_iops_sec_max/text()` | 整数 | 无 | 不是纯数字的当没写 |
| `disk_size_iops_sec` | `iotune/size_iops_sec/text()` | 整数 | 无 | 不是纯数字的当没写 |
| `disk_max_length_sec` | `iotune/*_max_length/text()` | 整数 | 无 | 任何以 _max_length 结尾的子元素；不是纯数字的当没写 |
| `readonly` | `readonly` | 布尔 | 否 | 元素出现即为真 |
| `shareable` | `shareable` | 布尔 | 否 | 元素出现即为真 |
| `has_backing_store` | `backingStore` | 布尔 | 否 | 元素出现即为真 |
| `backing_store` | `backingStore` | 对象 | 无 | 有子元素才有 |
| `boot_order` | `boot/@order` | 字符串 | 无 | — |
| `alias` | `alias/@name` | 字符串 | 无 | — |
| `device_addr` | `address` | 地址 | 无 | type 不是 pci/drive/usb/virtio-serial 的当没写 |

#### 控制器 `<controller>`

对象里的类别名：`controller`。

| 对象字段 | 配置文件里的位置 | 类型 | 缺省 | 规则 |
|---|---|---|---|---|
| `type` | `@type` | 字符串 | 无 | — |
| `index` | `@index` | 字符串 | 无 | — |
| `model` | `@model` | 字符串 | 无 | — |
| `ports` | `@ports` | 字符串 | 无 | — |
| `driver_iommu` | `driver/@iommu` | 布尔 | 否 | on 为真 |
| `model_name` | `model/@name` | 字符串 | 无 | — |
| `target_chassis` | `target/@chassis` | 字符串 | 无 | — |
| `target_port` | `target/@port` | 字符串 | 无 | — |
| `alias` | `alias/@name` | 字符串 | 无 | — |
| `device_addr` | `address` | 地址 | 无 | type 不是 pci/drive/usb/virtio-serial 的当没写 |

#### PCI 直通 `<hostdev type="pci">`

对象里的类别名：`hostdev_pci`。

| 对象字段 | 配置文件里的位置 | 类型 | 缺省 | 规则 |
|---|---|---|---|---|
| `mode` | `@mode` | 字符串 | 无 | — |
| `type` | `@type` | 字符串 | 无 | type=pci 才归入这一类 |
| `managed` | `@managed` | 字符串 | 无 | — |
| `domain` | `source/address/@domain` | 字符串 | 无 | 宿主机地址，原样保留 |
| `bus` | `source/address/@bus` | 字符串 | 无 | 宿主机地址，原样保留 |
| `slot` | `source/address/@slot` | 字符串 | 无 | 宿主机地址，原样保留 |
| `function` | `source/address/@function` | 字符串 | 无 | 宿主机地址，原样保留 |
| `boot_order` | `boot/@order` | 字符串 | 无 | — |
| `rom_bar` | `rom/@bar` | 字符串 | 无 | — |
| `alias` | `alias/@name` | 字符串 | 无 | — |
| `device_addr` | `address` | 地址 | 无 | type 不是 pci/drive/usb/virtio-serial 的当没写 |

#### USB 直通 `<hostdev type="usb">`

对象里的类别名：`hostdev_usb`。

| 对象字段 | 配置文件里的位置 | 类型 | 缺省 | 规则 |
|---|---|---|---|---|
| `mode` | `@mode` | 字符串 | 无 | — |
| `type` | `@type` | 字符串 | 无 | type=usb 才归入这一类 |
| `managed` | `@managed` | 字符串 | 无 | — |
| `source_vendor_id` | `source/vendor/@id` | 字符串 | 无 | — |
| `source_product_id` | `source/product/@id` | 字符串 | 无 | — |
| `source_bus` | `source/address/@bus` | 字符串 | 无 | — |
| `source_device` | `source/address/@device` | 字符串 | 无 | — |
| `source_port` | `source/address/@port` | 字符串 | 无 | 按宿主机端口直通；平台扩展 |
| `boot_order` | `boot/@order` | 字符串 | 无 | — |
| `alias` | `alias/@name` | 字符串 | 无 | — |
| `device_addr` | `address` | 地址 | 无 | type 不是 pci/drive/usb/virtio-serial 的当没写 |

#### 网卡 `<interface>`

对象里的类别名：`interface`。

| 对象字段 | 配置文件里的位置 | 类型 | 缺省 | 规则 |
|---|---|---|---|---|
| `net_type` | `@type` | 字符串 | 无 | — |
| `mac_addr` | `mac/@address` | 字符串 | 无 | — |
| `model` | `model/@type` | 字符串 | 无 | — |
| `driver_name` | `driver/@name` | 字符串 | 无 | — |
| `driver_iommu` | `driver/@iommu` | 布尔 | 否 | on 为真 |
| `driver_packed` | `driver/@packed` | 布尔 | 否 | on 为真 |
| `vhost_queues` | `driver/@queues` | 字符串 | 无 | — |
| `vhost_rx_queue_size` | `driver/@rx_queue_size` | 字符串 | 无 | — |
| `vhost_tx_queue_size` | `driver/@tx_queue_size` | 字符串 | 无 | — |
| `source_dev` | `source/@bridge \| @network \| @dev \| address` | 字符串 | 无 | type=network 取 network；direct、vdpa 取 dev；hostdev 取 address 四项去掉 0x 拼成 域:总线:槽.功能（四项必须齐全）；vhostuser 不取；其余取 bridge |
| `source_mode` | `source/@mode` | 字符串 | private | 仅 type=direct |
| `vhostuser_type` | `source/@type` | 字符串 | 无 | 仅 type=vhostuser |
| `vhostuser_mode` | `source/@mode` | 字符串 | 无 | 仅 type=vhostuser |
| `vhostuser_path` | `source/@path` | 字符串 | 无 | 仅 type=vhostuser |
| `target_dev` | `target/@dev` | 字符串 | 无 | — |
| `script` | `script/@path` | 字符串 | 无 | — |
| `vlan` | `vlan/tag/@id` | 整数 | 无 | 第一个带 id 的 <tag> |
| `vlan_trunk` | `vlan/@range` | 字符串 | 无 | 仅当 vlan/@trunk=yes 且 range 非空；平台扩展 |
| `vporttype` | `virtualport/@type` | 字符串 | 无 | — |
| `vportparams` | `virtualport/parameters/@*` | 名值列表 | 空 | 每个属性一项 |
| `filtername` | `filterref/@filter` | 字符串 | 无 | — |
| `filterparams` | `filterref/parameter/@name + @value` | 名值列表 | 空 | — |
| `vif_inbound_average` | `bandwidth/inbound/@average` | 整数 | 无 | 有 <inbound> 时必须写 |
| `vif_inbound_peak` | `bandwidth/inbound/@peak` | 整数 | 无 | 空串当没写 |
| `vif_inbound_burst` | `bandwidth/inbound/@burst` | 整数 | 无 | 空串当没写 |
| `vif_outbound_average` | `bandwidth/outbound/@average` | 整数 | 无 | 有 <outbound> 时必须写 |
| `vif_outbound_peak` | `bandwidth/outbound/@peak` | 整数 | 无 | 空串当没写 |
| `vif_outbound_burst` | `bandwidth/outbound/@burst` | 整数 | 无 | 空串当没写 |
| `link_state` | `link/@state` | 字符串 | 无 | — |
| `mtu` | `mtu/@size` | 整数 | 无 | 有 <mtu> 时必须写 |
| `alias` | `alias/@name` | 字符串 | 无 | — |
| `device_addr` | `address` | 地址 | 无 | type 不是 pci/drive/usb/virtio-serial 的当没写 |

#### 图形控制台 `<graphics>`

对象里的类别名：`graphics`。

| 对象字段 | 配置文件里的位置 | 类型 | 缺省 | 规则 |
|---|---|---|---|---|
| `type` | `@type` | 字符串 | 无 | — |
| `port` | `@port` | 字符串 | 无 | — |
| `tls_port` | `@tlsPort` | 字符串 | 无 | — |
| `autoport` | `@autoport` | 布尔 | 否 | yes 为真 |
| `listen_address` | `@listen；listen[@type='address']/@address` | 字符串 | 无 | 子元素的值优先 |
| `listen_type` | `listen/@type` | 字符串 | address | — |
| `socket_path` | `listen[@type='socket']/@socket` | 字符串 | 无 | — |
| `password` | `@passwd` | 字符串 | 无 | — |
| `keymap` | `@keymap` | 字符串 | 无 | — |

#### 显卡 `<video>`

对象里的类别名：`video`。

| 对象字段 | 配置文件里的位置 | 类型 | 缺省 | 规则 |
|---|---|---|---|---|
| `model` | `model/@type` | 字符串 | 无 | — |
| `ram` | `model/@ram` | 字符串 | 无 | — |
| `vram` | `model/@vram` | 字符串 | 无 | — |
| `vgamem` | `model/@vgamem` | 字符串 | 无 | — |
| `heads` | `model/@heads` | 字符串 | 无 | — |
| `primary` | `model/@primary` | 布尔 | 无 | yes 为真，其余为假；空串当没写 |
| `accel3d` | `model/acceleration/@accel3d` | 布尔 | 无 | yes 为真，其余为假 |
| `alias` | `alias/@name` | 字符串 | 无 | — |
| `device_addr` | `address` | 地址 | 无 | type 不是 pci/drive/usb/virtio-serial 的当没写 |

#### 串口与控制台 `<serial>` / `<console>`

对象里的类别名：`serial`。

| 对象字段 | 配置文件里的位置 | 类型 | 缺省 | 规则 |
|---|---|---|---|---|
| `is_console` | `元素名` | 布尔 | 否 | 元素是 <console> 为真，<serial> 为假 |
| `type` | `@type` | 字符串 | 无 | — |
| `tty` | `@tty` | 字符串 | 无 | — |
| `target_type` | `target/@type` | 字符串 | 无 | — |
| `target_port` | `target/@port` | 字符串 | 无 | — |
| `target_model_name` | `target/model/@name` | 字符串 | 无 | — |
| `source_path` | `source/@path` | 字符串 | 无 | — |
| `source_mode` | `source/@mode` | 字符串 | 无 | — |
| `source_host` | `source/@host` | 字符串 | 无 | — |
| `source_service` | `source/@service` | 字符串 | 无 | — |
| `log_file` | `log/@file` | 字符串 | 无 | — |
| `log_append` | `log/@append` | 字符串 | 无 | — |
| `alias` | `alias/@name` | 字符串 | 无 | — |
| `device_addr` | `address` | 地址 | 无 | type 不是 pci/drive/usb/virtio-serial 的当没写 |

#### 通道 `<channel>`

对象里的类别名：`channel`。

| 对象字段 | 配置文件里的位置 | 类型 | 缺省 | 规则 |
|---|---|---|---|---|
| `type` | `@type` | 字符串 | 无 | — |
| `target_type` | `target/@type` | 字符串 | 无 | — |
| `target_name` | `target/@name` | 字符串 | 无 | — |
| `target_state` | `target/@state` | 字符串 | 无 | — |
| `guestfwd_address` | `target/@address` | 字符串 | 无 | — |
| `guestfwd_port` | `target/@port` | 字符串 | 无 | — |
| `source_path` | `source/@path` | 字符串 | 无 | — |
| `source_mode` | `source/@mode` | 字符串 | 无 | — |
| `alias` | `alias/@name` | 字符串 | 无 | — |
| `device_addr` | `address` | 地址 | 无 | type 不是 pci/drive/usb/virtio-serial 的当没写 |

#### 输入设备 `<input>`

对象里的类别名：`input`。

| 对象字段 | 配置文件里的位置 | 类型 | 缺省 | 规则 |
|---|---|---|---|---|
| `type` | `@type` | 字符串 | 无 | — |
| `bus` | `@bus` | 字符串 | 无 | — |
| `source_dev` | `source/@dev` | 字符串 | 无 | — |
| `alias` | `alias/@name` | 字符串 | 无 | — |
| `device_addr` | `address` | 地址 | 无 | type 不是 pci/drive/usb/virtio-serial 的当没写 |

#### 声卡 `<sound>`

对象里的类别名：`sound`。

| 对象字段 | 配置文件里的位置 | 类型 | 缺省 | 规则 |
|---|---|---|---|---|
| `model` | `@model` | 字符串 | 无 | — |
| `codec_type` | `codec/@type` | 字符串 | 无 | — |
| `alias` | `alias/@name` | 字符串 | 无 | — |
| `device_addr` | `address` | 地址 | 无 | type 不是 pci/drive/usb/virtio-serial 的当没写 |

#### 音频后端 `<audio>`

对象里的类别名：`audio`。

| 对象字段 | 配置文件里的位置 | 类型 | 缺省 | 规则 |
|---|---|---|---|---|
| `id` | `@id` | 字符串 | 无 | — |
| `type` | `@type` | 字符串 | 无 | — |

#### 看门狗 `<watchdog>`

对象里的类别名：`watchdog`。

| 对象字段 | 配置文件里的位置 | 类型 | 缺省 | 规则 |
|---|---|---|---|---|
| `model` | `@model` | 字符串 | 无 | — |
| `action` | `@action` | 字符串 | 无 | — |
| `alias` | `alias/@name` | 字符串 | 无 | — |
| `device_addr` | `address` | 地址 | 无 | type 不是 pci/drive/usb/virtio-serial 的当没写 |

#### 随机数设备 `<rng>`

对象里的类别名：`rng`。

| 对象字段 | 配置文件里的位置 | 类型 | 缺省 | 规则 |
|---|---|---|---|---|
| `model` | `@model` | 字符串 | 无 | — |
| `backend_model` | `backend/@model` | 字符串 | 无 | — |
| `backend_source` | `backend/text()` | 字符串 | 无 | — |
| `rate_bytes` | `rate/@bytes` | 字符串 | 无 | — |
| `rate_period` | `rate/@period` | 字符串 | 无 | — |
| `alias` | `alias/@name` | 字符串 | 无 | — |
| `device_addr` | `address` | 地址 | 无 | type 不是 pci/drive/usb/virtio-serial 的当没写 |

#### 可信平台模块 `<tpm>`

对象里的类别名：`tpm`。

| 对象字段 | 配置文件里的位置 | 类型 | 缺省 | 规则 |
|---|---|---|---|---|
| `model` | `@model` | 字符串 | 无 | — |
| `backend_type` | `backend/@type` | 字符串 | 无 | — |
| `backend_version` | `backend/@version` | 字符串 | 无 | — |
| `device_path` | `backend/device/@path` | 字符串 | 无 | — |
| `encryption_secret` | `backend/encryption/@secret` | 字符串 | 无 | — |
| `alias` | `alias/@name` | 字符串 | 无 | — |

#### 虚拟 IOMMU `<iommu>`

对象里的类别名：`iommu`。

| 对象字段 | 配置文件里的位置 | 类型 | 缺省 | 规则 |
|---|---|---|---|---|
| `model` | `@model` | 字符串 | intel | 空串当没写 |
| `intremap` | `driver/@intremap` | 字符串 | on | — |
| `eim` | `driver/@eim` | 字符串 | on | — |
| `caching_mode` | `driver/@caching_mode` | 字符串 | 无 | — |
| `aw_bits` | `driver/@aw_bits` | 字符串 | 无 | — |

#### 共享目录 `<filesystem>`

对象里的类别名：`filesystem`。

| 对象字段 | 配置文件里的位置 | 类型 | 缺省 | 规则 |
|---|---|---|---|---|
| `type` | `@type` | 字符串 | 无 | — |
| `access_mode` | `@accessmode` | 字符串 | 无 | — |
| `driver_type` | `driver/@type` | 字符串 | 无 | — |
| `driver_queue` | `driver/@queue` | 字符串 | 无 | — |
| `source_dir` | `source/@dir \| @socket \| @name` | 字符串 | 无 | 按这个顺序取第一个非空的 |
| `target_dir` | `target/@dir` | 字符串 | 无 | — |
| `readonly` | `readonly` | 布尔 | 否 | 元素出现即为真 |
| `alias` | `alias/@name` | 字符串 | 无 | — |
| `device_addr` | `address` | 地址 | 无 | type 不是 pci/drive/usb/virtio-serial 的当没写 |

#### 内存气球 `<memballoon>`

对象里的类别名：`memballoon`。

| 对象字段 | 配置文件里的位置 | 类型 | 缺省 | 规则 |
|---|---|---|---|---|
| `model` | `@model` | 字符串 | 无 | — |
| `autodeflate` | `@autodeflate` | 字符串 | 无 | — |
| `free_page_reporting` | `@freePageReporting` | 字符串 | 无 | — |
| `stats_period` | `stats/@period` | 字符串 | 无 | — |
| `alias` | `alias/@name` | 字符串 | 无 | — |
| `device_addr` | `address` | 地址 | 无 | type 不是 pci/drive/usb/virtio-serial 的当没写 |

#### USB 重定向 `<redirdev>`

对象里的类别名：`redirdev`。

| 对象字段 | 配置文件里的位置 | 类型 | 缺省 | 规则 |
|---|---|---|---|---|
| `bus` | `@bus` | 字符串 | 无 | — |
| `type` | `@type` | 字符串 | 无 | — |
| `source_host` | `source/@host` | 字符串 | 无 | — |
| `source_service` | `source/@service` | 字符串 | 无 | — |
| `alias` | `alias/@name` | 字符串 | 无 | — |
| `device_addr` | `address` | 地址 | 无 | type 不是 pci/drive/usb/virtio-serial 的当没写 |

## 6. 平台扩展

下面几项不在 libvirt 的格式里，是本平台加的，只有 lictor 读：

| 位置 | 含义 |
|---|---|
| `disk/driver/@perf`、`@iothreads`、`@queues` | 磁盘高性能模式：独立 IO 线程与多队列 |
| `interface/vlan/@trunk` + `@range` | 中继端口放行的 VLAN 范围，不展开成逐个 `<tag>` |
| `interface/link/@state` | 网卡链路状态；`down` 时开机后断开链路 |
| `hostdev[@type='usb']/source/address/@port` | 按宿主机 USB 端口直通 |
| `hostdev/rom/@bar` | 直通设备的 ROM 开关 |

## 7. 与 Python 版的差异

Rust 版读出来的对象，字段名和取值与 Python 版（`lictor/support/guest_config.py`）一致，下面几处是有意不同的：

| 项 | Python 版 | Rust 版 | 原因 |
|---|---|---|---|
| 整数写错 | 抛出不带位置的异常 | 返回带位置的取值错误 | 便于定位 |
| 磁盘 `driver_perf` | `"on"` 或无 | 布尔 | 只有开和关两种状态 |
| 磁盘 `driver_iothreads`、`driver_queues` | 字符串 | 整数，写错报错 | 要参与计算 |
| `cpuset`、NUMA 节点的 `cpus` | 集合 | 升序列表 | 结果确定，便于比较 |
| `features` | 对象列表 | 名字列表 | 对象里只有名字 |
| 控制器 `driver_iommu` | 读控制器元素上的 `driver-iommu` 属性（写出时却是 `driver/@iommu`，所以读不回来） | 读 `driver/@iommu`，布尔 | Python 版的缺陷，已登记 |
| `perf_events` | 读到启用的事件即崩溃 | 正常读取 | Python 版的缺陷，已登记 |
| 控制器 | 按类型分成几个类 | 一个结构，靠 `type`、`model` 区分 | 字段完全相同 |
| 直通网卡的宿主机地址缺项 | 运行时异常 | 取值错误 | 同第一行 |
| 没有 `name` 的 `<initenv>` | 以空名收下 | 跳过 | 空名没有意义 |
| `<metadata>`、`<seclabel>` | 元素树 | XML 片段字符串 | 对象不依赖 XML 库 |
| 文档类型声明、超大或超深的文件 | 交给 XML 库处理 | 拒绝 | 读不可信输入时更稳妥 |

两版都**不读**的内容（Python 版有字段但没有读取逻辑，Rust 版本版照旧）：`memoryBacking`、`memtune`、`numatune`、`cputune`、`sysinfo`、`os/smbios`、`idmap`、`launchSecurity`，磁盘的 `blockio`、`mirror`、`encryption`、`auth`。这些项如果以后要由配置文件驱动，需要先在映射表里加行。

## 8. 怎样保证规范和代码不走样

| 手段 | 位置 | 保证什么 |
|---|---|---|
| 表与对象互查 | `lictor-xml/tests/mapping.rs` | 对象里的每个字段在表里都有一行，表里的每一行在对象里都有字段；多一项少一项测试都不过 |
| 全字段样例 | `lictor-xml/tests/full.xml` | 表里的每一行在样例里都有取值，读出来的值按表核对 |
| 与 Python 版对拍 | `rust/tests/xml_parity.py` | 同一份文件，两版读出的对象逐字段比较（第 7 节列出的差异除外） |

三项都在流水线 PIPE-FS-LICTOR-CI 里执行。改规范的步骤：先改 `mapping.tsv`，再改 `model.rs` 和 `parse.rs`，在 `full.xml` 里补上取值，最后重新生成本文第 5 节。

## 9. 尚未覆盖

- 把配置对象写回配置文件（含"只改动的部分变、其余逐字节不变"的要求）；
- 配置里出现的路径的合法性检查；
- 从配置对象生成 QEMU 命令行；
- 用真实环境里的配置文件（legatus 生成的各种形态）做对拍，目前只有全字段样例一份。

## 10. 当前状态

代码已在流水线 PIPE-FS-LICTOR-CI 里编译并通过测试；与 Python 版的对拍已执行，全字段样例上除第 7 节列出的差异外逐字段一致。对拍过程中发现 Python 版的两个缺陷（见第 7 节），已登记为 OBS-01M9DFTR3H44KS0JXG778F3YM0 和 OBS-01M9DG47408VEREKVHTQBMT6SM。尚未用真实环境里的配置文件验证。

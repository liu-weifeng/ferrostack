# arch-audit：架构审计指标采集

对应 `docs/architecture/audit-plan.md` §5.1（静态指标）和 §8（守护机制）。

`collect.py` 只读源码、只用 Python 标准库，在开发机上跑一遍约几秒。它统计各组件里可以机检的架构指标：超长文件和函数、分层违反、子进程无超时、被吞的异常、`unwrap`、被丢弃的数据库结果、无界通道、定时器位置等。

## 用法

```bash
# 采集并打印汇总表
tools/arch-audit/collect.py

# 只看几个组件
tools/arch-audit/collect.py ferrovirt lictor

# 列出某个指标的每一处位置
tools/arch-audit/collect.py lictor --sites subprocess_no_timeout

# 写出完整结果（含逐条位置）
tools/arch-audit/collect.py --json /tmp/metrics.json

# 与基线比较：任何受控指标高于基线，打印新增位置并以退出码 1 结束
tools/arch-audit/collect.py --check tools/arch-audit/baseline.json

# 整改后刷新基线（只应让数字变小）
tools/arch-audit/collect.py --write-baseline tools/arch-audit/baseline.json
```

## 基线

`baseline.json` 是 2026-11-27 各仓当时的状态。存量问题都在基线里，`--check` 只拦新增。规则是**基线只减不增**：整改之后刷新基线把数字降下来；不允许为了让检查通过而把数字调高。

接入流水线时，在各组件的构建之前跑一次 `--check` 即可。

## 指标的精度

计数是静态近似，用来看趋势和拦新增，不能替代人工走读。

- Python 用 `ast` 解析，较准。`subprocess_no_timeout` 把调用处没有显式传 `timeout` 的都算上，包括各模块私有的 `_run` 封装；封装内部若自带超时，这里会多算，所以它是上界。
- Rust、C、JS 用文本匹配。Rust 会先去掉 `#[cfg(test)]` 的模块再统计；函数长度按花括号配对估算。
- `layer_violation`：Python 按 `collect.py` 里 `PY_LAYERS` 定义的层次判断下层 import 上层；Rust 统计 controller 里的 `sqlx` 和非 controller 对 `crate::controller` 的引用。

## 增加组件或指标

- 组件：在 `COMPONENTS` 里加一行（语言、源码子目录、Python 包名）。
- Python 组件的分层：在 `PY_LAYERS` 里按"数字小的是上层"列出顶层模块。
- 新指标：在对应语言的 `scan_*` 函数里 `res.add("键", 位置)`；要进汇总表就加到 `SUMMARY`，要被 `--check` 拦就加到 `GATED`。

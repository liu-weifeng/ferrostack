# 设计稿：内存分层与数据保护

线上画布（亮色、暗色两页，共 31 个画板）：
https://claude.ai/artifact/SdwJvCcZh4ppNgU1Cv8bwK

本目录是画布的存档，跟随设计文档一起做版本管理。画布上的版本：1796977075-cf0e（2026-12-11）。

## 依据的文档

- `docs/memory-view-design.md`：统一内存视图（取代 `memtier-center-ui-design.md` 的集群页签）
- `docs/memtier-center-ui-design.md`：主机概览、NUMA 子视图、虚拟机内存页签
- `docs/vm-backup-cdp-ui-design.md`：CDP 时间线、恢复、浏览文件、数据保护概览
- `docs/srm-system-design.md`、`docs/vm-data-protection-design.md` §4.2：SRM 各页面、资源映射、站点与配对

颜色变量已写进代码：`xvirt-client/src/styles/tokens-data.css`（亮色、暗色）。

## 目录

```
canvas/project/      画布上发布的文件，原样保存
  canvas.json        画板位置、标题、分页（亮色 / 暗色）
  Main.dc.html       设计系统（亮色），直接在这里维护
  DesignDark.dc.html 设计系统 · 暗色 tokens，直接在这里维护
  *.dc.html          各页面（亮色），由 src/ 生成
  *-dark.dc.html     各页面（暗色），由 darkify.py 生成
src/*.dc.html        15 个页面的源文件，<helmet> 处是占位符 @@HELMET@@
helmet.txt           各页面共用的 <helmet>（字体与样式类）
build.py             src/ + helmet.txt → canvas/project/
darkify.py           亮色画板 → 暗色画板（按颜色用途替换为暗色 tokens，链接改到暗色画板）
```

## 改动流程

在本目录下运行：

```bash
python3 build.py Srm.dc.html               # 改了 src/Srm.dc.html 后重新生成亮色版
python3 darkify.py Srm.dc.html             # 再生成对应的暗色版
```

改了亮色页面后一定要重新生成暗色版，否则两边会不一致。画板高度写在两处：页面里的 `$preview` 和 `canvas.json`，改动时一起改。

## 注意

- `.dc.html` 依赖画布运行时提供的 `support.js`，直接用浏览器打开不能渲染；查看请用上面的画布链接。
- 页面里的数据是示例场景（host-05 NUMA 不均衡、web-01 恢复到 09:12:40、SRM 运行 RUN-20261211-07 等），各画板之间保持一致，不是真实数据。

---
name: unslop
disable-model-invocation: true
description: 显式调用 pstack 的 unslop 精简指定文字，保留事实、风险和必要限定。
---

将 ENTRY 设为宿主提供的本文件绝对路径。执行 `KIT=$(python3 -I -B "${ENTRY%/*}/kit.py") || exit 1`，换 Shell 时重新赋值，缺路径或定位失败时停用依赖项，不猜路径。

运行 `python3 -I -B "$KIT/tools/upstream.py" method unslop` 读取锁定原文并应用于指定文字。读取失败时说明缺口。保留原意、项目格式和证据边界，未经委托不改文件。

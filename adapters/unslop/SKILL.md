---
name: unslop
disable-model-invocation: true
description: 显式调用 pstack 的 unslop 精简指定文字，保留事实、风险和必要限定。
---

解析本文件软链接后，从所在目录上两级取得 KIT。运行 `python3 -I -B "$KIT/tools/upstream.py" method unslop` 读取锁定原文并应用于指定文字。读取失败时说明缺口。保留原意、项目格式和证据边界，未经委托不改文件。

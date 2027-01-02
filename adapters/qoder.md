# Qoder

使用 /delivery-mode 或 /automate-delivery。用 /skills 检查来源和状态。尊重当前用户规则、项目规则、技能覆盖及命令审批。不继承其他工具的 AGENTS 授权。查明当前可用的提问、计划和委派能力，不能委派时说明自审限制。复盘只接收可确认项目与会话的受支持事件。无法读取外部链接时报告具体缺口，不复制或自动降级授权。

代码审核先按宿主可见信息区分子 Agent 和 Skill。CLI 可用时用 `/agents` 核实角色与模型，`/skills` 核实依赖状态。按[只读契约](../skills/delivery-mode/worker.md)分别委派，角色名称不能证明模型不同。仅手动或已关闭的 Skill 不自动调用，不改设置或绕过限制。自主审查员可选其他获准方法。若角色强制依赖不可替代，换兼容审查员或按契约报告缺口。DeliveryKit 锁定方法独立于宿主同名 Skill。

在 zsh 中，即使 `--requirement` 含中文，也可直接用 `--options "$OPTS"` 复用 `review_scope.py options` 生成的 JSON。查看或通过管道传递原文时用 `printf '%s' "$OPTS"`。避免用 `echo "$OPTS"`，它可能解释 `\uXXXX` 转义，在非 UTF-8 环境下触发 `character not in range`。

在交付模式下，Edit、Write 或 MultiEdit 明确提示未读取或文件已变化时，先核对同目标在途写入，再用 Read 读取当前文件并确认结果。按最新内容核对每处改动，跳过已生效部分，仅在能保留其他改动时重建并执行剩余编辑，随后验证。读取失败、存在冲突或再次失败时按[工具失败恢复](../skills/delivery-mode/playbooks/investigate.md#工具失败恢复)诊断。仅发生压缩不要求重读全部文件。

不同 Bash 命令连续返回同类模式提示时，先核对当前模式是否提供 Bash 及其调用条件。没有进程回执时不推断命令已经运行，不将提示直接归为工程失败，不自行切换权限或换工具绕过限制。

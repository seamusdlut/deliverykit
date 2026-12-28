# 原则路由

情境命中后先判断适用条件，按需读对应原文。没有信号不加载。别名和中文名可用于纠偏。信号用逗号分隔。保留受限行动的核对或建议，授权以 gates.md 为准。

| 别名 | 中文名 | 信号 | 判断条件 | 上游路径 |
|---|---|---|---|---|
| premise | 质疑前提 | repeated-failure | 同一前提下两种修复实败 | skills/principle-attack-the-premise/SKILL.md |
| boundary | 边界纪律 | validation,adapter | 校验或错误处理侵入业务 | skills/principle-boundary-discipline/SKILL.md |
| lever | 构建工具 | repeated-work | 可重复的批处理或证明过程 | skills/principle-build-the-lever/SKILL.md |
| structure | 结构化经验 | correction,call-order | 反复提醒同一规则，或调用顺序仅靠注释约定 | skills/principle-encode-lessons-in-structure/SKILL.md |
| alternatives | 穷尽设计空间 | novel,prototype | 缺乏先例且可以廉价比较 | skills/principle-exhaust-the-design-space/SKILL.md |
| experience | 体验优先 | ux,tradeoff | 用户结果与实现方便冲突 | skills/principle-experience-first/SKILL.md |
| number | 解释数字 | measurement | 测量、解释或采用指标 | skills/principle-explain-the-number/SKILL.md |
| causes | 根因分析 | bug,failure,workaround | 追踪首次偏差，或注释指出仍在生效的临时绕过措施 | skills/principle-fix-root-causes/SKILL.md |
| foundations | 基础优先 | architecture,concurrency | 写逻辑前厘清数据与共享边界 | skills/principle-foundational-thinking/SKILL.md |
| context | 保护上下文 | large-context | 大量输出或重复阅读 | skills/principle-guard-the-context-window/SKILL.md |
| lazy | 最小改动 | refactor,abstraction | 新抽象或变更范围过大 | skills/principle-laziness-protocol/SKILL.md |
| idempotent | 幂等 | retry | 重试或崩溃后恢复 | skills/principle-make-operations-idempotent/SKILL.md |
| migrate | 迁移调用方 | api-migration | 新旧内部接口共存 | skills/principle-migrate-callers-then-delete-legacy-apis/SKILL.md |
| reader | 降低阅读负担 | complexity,narration | 层次或隐藏状态过多，或需逐步注释才能看懂内部流程 | skills/principle-minimize-reader-load/SKILL.md |
| domain | 领域建模 | state,branching | 状态逻辑或判断分散 | skills/principle-model-the-domain/SKILL.md |
| autonomy | 自主推进 | reversible | 已获授权的可逆步骤 | skills/principle-never-block-on-the-human/SKILL.md |
| outcome | 结果导向 | migration | 多阶段迁移保留临时状态 | skills/principle-outcome-oriented-execution/SKILL.md |
| prove | 验证结果 | completion | 声明完成前核对实物 | skills/principle-prove-it-works/SKILL.md |
| redesign | 重新设计 | redesign | 新要求改变原假设 | skills/principle-redesign-from-first-principles/SKILL.md |
| separate | 拆分共享状态 | state,concurrency | 多个参与者写入同一资源 | skills/principle-separate-before-serializing-shared-state/SKILL.md |
| sequence | 分步验证 | multi-step | 多步骤变更或批量操作 | skills/principle-sequence-verifiable-units/SKILL.md |
| subtract | 做减法 | addition,refactor | 增加逻辑前检查冗余 | skills/principle-subtract-before-you-add/SKILL.md |
| behavior | 验证行为 | test | 测试耦合实现细节 | skills/principle-test-behavior-not-implementation/SKILL.md |
| types | 类型纪律 | type,implicit-constraint | 设计类型或签名，或非空、取值范围等约束仅靠注释提醒 | skills/principle-type-system-discipline/SKILL.md |

# pstack 在 DeliveryKit 中的使用核查

**建议恢复 unslop，补充 technical-writing 和 blast-radius。** 三项分别减少空话、帮助读者找到执行条件、暴露跨模块风险。保留现有六个剧本。其余建议用于完善已有步骤，不额外启动流程。

基准为本地 pstack 镜像 `8b6f0a1f7f2bb11009816b76701f03ed5ebb56c7`。下文源码链接固定到该提交。复核历史版本请从该提交读取。本文记录静态检查和拟采用的裁剪，未安装或运行上游工作流，未验证远端最新性。

原生入口的安装建议与内部方法引用分别维护。选择独立命令时，请看[安装分级、依赖与冲突](../../../docs/guides/installation.md#可选的-pstack-原生入口)。

## 1. 上游实际怎么用

1. [README](https://github.com/backnotprop/pstack/blob/8b6f0a1f7f2bb11009816b76701f03ed5ebb56c7/README.md) 与 [使用指南](https://github.com/backnotprop/pstack/blob/8b6f0a1f7f2bb11009816b76701f03ed5ebb56c7/docs/guide/02-poteto-mode.md) 把 poteto-mode 作为复杂任务入口。给目标、约束和完成判据，由入口选剧本。单独技能适合明确点名的窄任务。Cursor 的持续模式快捷键不作为 Codex 的使用承诺。
2. [主入口](https://github.com/backnotprop/pstack/blob/8b6f0a1f7f2bb11009816b76701f03ed5ebb56c7/skills/poteto-mode/SKILL.md) 同时负责原则触发、委派、工具映射、写作和权限。将其整体加载会带入可逆外部操作、默认模型和 PR 流程。DeliveryKit 只复用选定内容，自身负责这几类决策。
3. [个人模式指南](https://github.com/backnotprop/pstack/blob/8b6f0a1f7f2bb11009816b76701f03ed5ebb56c7/docs/guide/09-make-it-yours.md) 建议从小范围开始，用重复失败决定如何补充。主入口引用的每个原则都应读对应原文。原版要求回复列出原则和决策，个人模式只在用户点名、纠偏或需要解释时展示，内部保留依据。
4. [Codex 配置生成器](https://github.com/backnotprop/pstack/blob/8b6f0a1f7f2bb11009816b76701f03ed5ebb56c7/mirror-assets/codex-policy.py) 为标记手动调用的技能生成 agents/openai.yaml。检查了 skills 下 60 个直接入口的名称和手动标记，其中 24 个原则、36 个其他入口。59 个有禁止隐式调用的适配文件，setup-pstack 是例外。另有 22 个 poteto-mode 剧本和 automations/benny 下的三个独立自动化技能，后者不计入 60。仅设计两个个人入口，无须整体安装或调用 setup-pstack。
5. README 的独立安装列表不能当作运行时依赖清单。例如 [interrogate](https://github.com/backnotprop/pstack/blob/8b6f0a1f7f2bb11009816b76701f03ed5ebb56c7/skills/interrogate/SKILL.md) 还引用了 in-your-own-words 和 arena 的具体阶段。升级要看正文、引用文件及可能执行的动作。读取原文不等于授权执行引用中的命令。

## 2. 三项新增引用

| 方法 | 仓库相对路径 | 起止字节锚点 | 使用方式 |
|---|---|---|---|
| unslop | `skills/unslop/SKILL.md` | `# Unslop` → `EOF` | 正式文稿、长审核报告或明确要求精简时读，后续复用。中文采用语义规则，保留不确定性、风险与具体证据 |
| technical-writing | `skills/technical-writing/SKILL.md` | `# Technical writing` → `## Make statements load one at a time` | 面向读者的文档区分解释、操作、查阅和教程。项目固定模板优先，PR 与提交信息只取通用表达要求 |
| blast-radius | `skills/blast-radius/SKILL.md` | `2. Find the one fact` → `5. Prove the one fact` | 仅在跨边界变更或高后果小补丁时寻找关键前提与隐性消费者。如何取证由当前权限和项目决定 |

起点包含，终点不含。EOF 表示文件末尾。technical-writing 需要 unslop，两者同一委托去重。blast-radius 只读风险识别段，省略原版自动写脚本、运行与多模型派工。原有 13 项见[版本比较](upstream-comparison-2026-12-26.md)。该轮合计 pstack 10 项、Superpowers 4 项、Matt 2 项，原则另计。当前锁另增 interrogate、plan-scope、grilling、correct-proof、history-mining 并扩大 prototype 和 correct，另引入 builder-check、code-quality、plan-deviation、review-standards、review-spec 和 codebase-design，分批时还引用 multi-phase-plan 与 task-reviewer，规则审计和评估另用 no-prose 与 eval，界面任务按需引用 ui-verification、visual-parity、visual-companion、ui-prototype 和 ui-reproduction，合计 18 + 10 + 8 段。下文历史比较仍按当时的样本统计。

**任务示例。** “审核一个字段由可空改成必填的 PR”。双轴审核确认规格和项目标准。影响分析再问“旧客户端或历史记录是否仍会缺这个字段”。查旧请求样本、接口反序列化、历史数据和上线顺序。在获准范围用缺字段样例验证。若只看到新版调用者传值，就只报告新版路径已查，不能宣布所有旧版本兼容。项目已有影响分析工具时，复用其结果，再补查跨语言调用、历史数据和部署顺序。全程算同一轮。

**表达示例。** “分支编译通过；旧客户端未验证；当前不建议推送”可直接汇报为“先别推送。分支已编译通过，旧客户端缺少该字段时会不会被拒绝，还没验证。”保留已证、未证和建议。提交前去除多余代码属于另一个外部工具 deslop，未安装时检查本次差异，不通过 unslop 进行代码改写。

## 3. 22 个剧本如何处理

| 上游剧本 | 在个人模式中的位置 | 边界 |
|---|---|---|
| investigation、session-pickup、pause-safely | 调查和交接 | 恢复决定、证据、当前候选和下一步。暂停不默认 WIP 提交，恢复不继承写权限 |
| feature、multi-phase-plan、prototype | 设计、计划与原型 | 依赖和可验证单元保留，按实际风险选择验证，原型隔离 |
| bug-fix、refactoring | 实施的两种情况 | 前者证明症状消失，后者证明行为没有变化。两者不能共用“构建通过”作为完成标准 |
| perf-issue、runtime-forensics、trace-forensics、hillclimb | 调查中按证据选择 | 已有 trace 先分析采样，现场插桩另看权限。性能比较先核对工作量和错误数。持续优化循环暂缓 |
| authoring-a-skill、eval | DeliveryKit 维护 | 结构检查加正反用例。仅影响实际行为的改动做配对回放，不为每句措辞启动评委 |
| opening-a-pr、babysit、shipping | 交付 | 创建、查询、持续跟进与合并分别判断。查询 PR 不启动自动修复，提 CR 不合并 |
| autonomous-run、autopilot-full、autopilot-stack | 不自动接入 | 长任务沿用授权和停止条件。即使禁止合并的 stack 也可能推送与建 PR |
| ui-verification、visual-parity | 界面验证 | 按需选验证入口，明确要求等价时查基线，保留项目人工验收 |
| worktree-cleanup | 另行任务 | 空间清理不随任务结束执行 |

## 4. 值得留在已有步骤中的经验

- [缺陷修复](https://github.com/backnotprop/pstack/blob/8b6f0a1f7f2bb11009816b76701f03ed5ebb56c7/skills/poteto-mode/playbooks/bug-fix.md) 与 [tdd](https://github.com/backnotprop/pstack/blob/8b6f0a1f7f2bb11009816b76701f03ed5ebb56c7/skills/tdd/SKILL.md) 要求尽量在相同路径重验。低成本时先做失败回归。无法重现时区分已证的局部行为和未证的原故障，项目强制测试仍须满足。
- [重构](https://github.com/backnotprop/pstack/blob/8b6f0a1f7f2bb11009816b76701f03ed5ebb56c7/skills/poteto-mode/playbooks/refactoring.md) 先用现有用例、特征测试或同输入输出固定行为。发现真实缺陷时独立归因。不能把行为变化描述为纯重构。
- [worker](https://github.com/backnotprop/pstack/blob/8b6f0a1f7f2bb11009816b76701f03ed5ebb56c7/skills/poteto-mode/worker.md) 中最有价值的是不擅加验收门槛。委派明确目标、候选、必要证据和排除项。旧问题不自动阻塞当前补丁，但保留项目硬要求和新触发的旧问题。
- [暂停](https://github.com/backnotprop/pstack/blob/8b6f0a1f7f2bb11009816b76701f03ed5ebb56c7/skills/poteto-mode/playbooks/pause-safely.md) 和 [恢复](https://github.com/backnotprop/pstack/blob/8b6f0a1f7f2bb11009816b76701f03ed5ebb56c7/skills/poteto-mode/playbooks/session-pickup.md) 都依赖可定位证据。优先沿用已有报告。上次已验证且候选未变的工作不机械重跑，候选、环境或依据改变时仅重验受影响部分。
- [评测](https://github.com/backnotprop/pstack/blob/8b6f0a1f7f2bb11009816b76701f03ed5ebb56c7/skills/poteto-mode/playbooks/eval.md) 先固定成功判据，再用相同输入对照。加一个不该触发的任务。主观比较隐藏版本身份并交换展示顺序，避免把更长当作更好。没有独立判断条件时标自检。
- [自动改进](https://github.com/backnotprop/pstack/blob/8b6f0a1f7f2bb11009816b76701f03ed5ebb56c7/skills/automate-me/SKILL.md) 的 Guardrails 与个人设计一致。避免重复粘贴已有规则。个性偏好由用户评价，可重复的操作行为才做机器检查。

## 5. 条件使用与明确排除

| 情境 | 可以借鉴 | 先不接入的原因 |
|---|---|---|
| 用户反复问行业叫法或相邻领域做法 | reframe 从症状提出不同问题定义和鉴别信号 | 不固定列一批术语，不强制每次调研 |
| 同一项目反复漏验 | create-verification-skill 和 maintain-verification-skill 建议把真实入口、样例与通过条件编成项目验证方法 | 应先找现有测试和命令，确认缺口后再建设，遵守人工 UI 边界 |
| 要发布性能数字 | benchmark-checklist 补足 explain-the-number | 性能对比触发，普通进度计数不做完整跑分 |
| 多方案竞争、分片执行、独立复现 | arena、swarm、interrogate 各有不同职责 | 原生执行可能写入、派工和运行代码。interrogate 不能作为纯只读快捷键 |
| 帮用户复述或调整提问 | in-your-own-words、sharpen、bro | 可以单独点名，不放进每次任务流程 |
| 超长任务、会话找回 | figure-it-out、show-me-your-work、recall | 不自动创建 TSV、扫描历史或扩大数据访问 |
| 规则优化 | no-prose、eval | 仅显式调用 [automate-delivery 的规则优化入口](../../../skills/automate-delivery/rules.md)，只交候选 |
| 项目工程习惯 | no-comments、typescript-best-practices | 由项目规范决定，不引入自动删评论和额外审核门槛 |
| 自动修复和证明工具 | Benny、statechart、形式化验证工具 | 部分依赖外部工具、环境安装和持续执行，待有具体需求再评估 |

## 6. 升级时要查什么

正文不变仍可能出现行为差异。比较 poteto-mode 的触发表与 Harness、worker、涉及的 playbook、引用文件、手动调用策略和脚本副作用。逐项判断这些变化是否影响所选片段，避免不相关变更阻塞正常维护。主入口和原则文件分开检查，尤其是仅更改触发条件的提交。脚本仅作静态检查，bootstrap.ts 可能装依赖，show-me-your-work 的 log.sh 会写入文件。离线读取器不能启动它们。

建议验收包含四个反例。精简报告后仍保留未验证项。只读核查不创建工作树。跨版本接口缺证据不判通过。纯重构在输出变化时不能判等价。未实际跑过的行为用例均保持待验证。

## 7. 历史更新演练

使用本地镜像历史，对每个提交与第一父提交分别读取 10 个 pstack 方法，按设计中的同一组字节锚点定位，比较结果及 24 个原则文件。这是对历史对象的静态比较，不代表实际执行升级或模型行为验收。

| 镜像提交 | 观察 | 对升级机制的要求 |
|---|---|---|
| 1505cb5 | 当前选择器在两侧均能定位 8 项，其中 blast-radius、investigation、why 所选内容变化 | 锚点仍然有效也须检查语义 |
| d164e47 | 原则数量前后都是 24，14 个原则文件发生变化。当时的选择器在父版本只能定位 8 项，在该版本能定位 10 项。architect、reflect 的旧写法无法按当时边界提取，unslop 和 technical-writing 已选内容也有变化 | 不能用数量代替逐文件比较。回退时应恢复匹配的选择器 |
| d164eec | 新增或变更 57 个 agents/openai.yaml，10 个所选片段均未变化 | 检查 Codex 发现策略和直接安装入口。没有直接安装时不需要照搬配置 |
| 177a8c0 | 宿主模型映射调整，plugin.json 版本仍为 0.15.51，10 个片段未变 | 版本号和片段摘要都不能发现这类变化，检查主入口和适配层 |
| 8b6f0a1f | 只有 SYNC-LOG.md 更新 | 记录检查结果即可，不必激活新锁 |

最值得保留的回归样例是 d164e47。要复核该例，可在 DeliveryKit 根目录执行以下只读命令。

```bash
git -C ../pstack diff --name-only d164e47^1 d164e47 -- 'skills/principle-*/SKILL.md'
git -C ../pstack diff d164e47^1 d164e47 -- skills/architect/SKILL.md skills/reflect/SKILL.md
git -C ../pstack diff --stat d164eec^1 d164eec -- 'skills/*/agents/openai.yaml'
git -C ../pstack diff 177a8c0^1 177a8c0 -- plugin.json skills/poteto-mode/SKILL.md
```

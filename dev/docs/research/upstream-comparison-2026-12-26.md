# 三个上游的源码比较与升级演练

本文保留当时的 13 段样本，当前已接入 unslop、grilling 等，范围以 [当前设计](../design/design.md) 和 [锁文件](../../../upstream.lock) 为准。

核验日期为 2026-12-26，时间采用 Asia/Shanghai。本文是本机 Git 对象的版本证据，运行设计见 [跨宿主融合方案](../design/design.md)。没有使用用户目录中可能过期的已安装技能作为源码基准。

## 1. 更新状态与稳定性判断

三个工作区都在 main，干净且 HEAD 与本地 origin/main 相同。Git 远端查询无法连接 127.0.0.1:7897，当前权限策略拒绝提升联网权限。公开提交页面返回的记录早于本地快照。**本次没有完成 fetch 或快进，远端最新性未证实。** 下表的时间来自本机 HEAD reflog，只证明当时的克隆或快进。选择发布对象用于比较不需要切换或回退用户工作区。

| 仓库 | 今天已有的同步记录 | 本地 main | 建议运行基准和依据 |
|---|---|---|---|
| [pstack](https://github.com/backnotprop/pstack) | 20:41 克隆 | 8b6f0a1f | MIRROR.md 指明 main 含宿主适配，upstream 保留 Cursor 原文。未见发布标签，使用验证过的 main 快照 |
| [Superpowers](https://github.com/obra/superpowers) | 20:37 快进 | 522986da | main 与本地最高正式标签 v7.1.0 解引用到同一提交。旧 release/v6.4.x 分支不作为更新来源 |
| [Matt Skills](https://github.com/mattpocock/skills) | 20:39 克隆 | 688f28b1 | .github/workflows/release.yml 以 main 为发布来源。最新可见正式标签 v1.3.2 比 main 少 72 个提交，仍比 release/v1.3 多 58 个提交。工作区跟踪 main，运行优先取正式标签，main 只作前瞻比较 |

这里的 main 是已核实的默认集成分支，不能推断其每个提交都被上游称为稳定版。重新联网后，查询 HEAD、全部分支和正式标签，核对仓库策略与 release 元数据。若出现新的稳定线、预发布标记或移动过的标签，暂停自动选版并重新检查。远端查询成功前不宣称当前版本为最新版。

## 2. 是否值得引入另外两家

| 任务 | pstack 已有能力 | 另外两家的实质增量 | 取舍 |
|---|---|---|---|
| 意图尚不明确 | sharpen 帮助补足专业方法，experience-first 比较体验，architect 比较技术结构 | Superpowers brainstorming 区分动机未明和选项已知，能引出“技术上成功但业务上失败”的情形 | 仅取对话部分。清楚的技术委托跳过 |
| 术语和状态混乱 | model-the-domain 指导用结构排除非法状态 | Matt domain-modeling 用术语冲突、反例和代码对照澄清业务含义 | 先明确业务词义，再选状态机或类型。无需新建词汇库 |
| 计划和验收 | multi-phase-plan 给出依赖、变更单元和验证，sequence-verifiable-units 要求逐步证明 | Superpowers writing-plans 自检反查遗漏需求、跨任务类型冲突和未测输入 | 多模块计划才读自检，不采用固定五项配额和执行菜单 |
| 独立发现 | interrogate 要求实际复现并交叉复核，适合可运行的故障 | Matt code-review 区分项目标准与规格，能发现尚无运行入口的漏做项。Superpowers task-reviewer 也有两轴，但绑定单项实施任务 | 分支审核采用 Matt 的两轴语义，复现是证据手段。静态证明与未复现风险分开 |
| 核实外部意见 | poteto-mode 要求独立判断，why 可追回原设计理由 | receiving-code-review 明确检查适用性、回归、旧方案原因、版本与上下文 | 取五项核对，不接受“冲突就重新问用户”的默认动作 |
| 修复复验 | premise 规定两次同前提失败后停止，prove-it-works 检查真实结果 | Superpowers re-review-prompt 要求逐条判定原缺陷是否消失，以及新引入的破坏 | 用裁决段替换 fix-loop 编排段。后者的五轮、换模型、账本与脚本均无必要 |
| 产品分歧与原型 | prototype 已有隔离实验、比较与推荐 | Matt 的同名入口会增加第二种原型流程 | 只取 pstack 的决策定义，运行许可与实验边界由本地剧本控制 |
| 纠正和复盘 | reflect 提供长期价值与去重判断，correct 提供工程化改进顺序 | 本项目需要严格控制数据来源和采纳动作 | 去掉上游 automate-me 运行依赖，保留自有复盘入口 |

另外两处删减有直接源码依据。Matt 的 grill-with-docs 只串联 grilling 和 domain-modeling。grilling 要求穷尽决策树、整批提问和委派查事实，与个人减负目标冲突。pstack 的 unslop 处理文字表达，原设计表格把它描述成识别多余实现，现纠正并移出运行引用。代码减法用 subtract-before-you-add。

## 3. 锁定片段的双版本实测

从每个提交用 git cat-file 读取原始字节，逐一断言起点和终点各出现一次、顺序正确、结果非空，再比较文件和截取字节。含起点、不含终点，EOF 表示读到文件末尾。下表是本次验证过的建锁输入，实施后只维护 upstream.lock，不更新这份历史快照。

- pstack 比较 240423f → 8b6f0a1f，仅 SYNC-LOG.md 改动。24 个原则文件逐一相同。
- Superpowers 比较 v7.0.2 → v7.1.0。新版新增单文件快速处理、细化小改动的确认方式。不能让上游决定本地 G1。
- Matt Skills 比较 v1.3.2 → 688f28b1。新增通用名词消歧，code-review 改变 Git 比较口径，取消部分报告长度约束。

| 方法 | 仓库相对路径 | 起止字节锚点 | 对比结果 |
|---|---|---|---|
| investigation | `skills/poteto-mode/playbooks/investigation.md` | `Investigation requests` → `2. Throughput` | 无变化 |
| why | `skills/why/SKILL.md` | `# Why` → `EOF` | 无变化 |
| architect | `skills/architect/SKILL.md` | `Before writing code` → `For a large` | 无变化 |
| feature | `skills/poteto-mode/playbooks/feature.md` | `3. Write the throughput checkpoint` → `4. Delegate code-writing` | 无变化 |
| prototype | `skills/poteto-mode/playbooks/prototype.md` | `1. Scope the decision` → `2. Gather references` | 无变化 |
| reflect | `skills/reflect/SKILL.md` | `Keep a finding only` → `Present Accepted` | 无变化 |
| correct | `skills/correct/SKILL.md` | `## Fix each class` → `## Fix and prove` | 无变化 |
| brainstorming | `skills/brainstorming/SKILL.md` | `**Get them describing.**` → `**Do recon.**` | 仅片段外变化 |
| writing-plans | `skills/writing-plans/SKILL.md` | `## Self-Review` → `## Execution Handoff` | 仅片段外变化 |
| receiving-code-review | `skills/receiving-code-review/SKILL.md` | `BEFORE implementing:` → `IF suggestion seems wrong:` | 无变化 |
| re-review | `skills/subagent-driven-development/re-review-prompt.md` | `### Finding Verdicts` → `### Out-of-Scope Observations` | 无变化 |
| domain-modeling | `skills/engineering/domain-modeling/SKILL.md` | `### Challenge against` → `### Update GLOSSARY.md inline` | 片段变化 |
| code-review | `skills/engineering/code-review/SKILL.md` | `## Why two axes` → `EOF` | 仅片段外变化 |

共 13 项，9 项文件相同，3 项只有片段外改动，1 项片段发生变化。这里验证的是读取边界与差异。未执行模型行为回放、权限拦截测试或真实项目交付。

### 为什么片段外变动也要看

Matt v1.3.2 的 code-review 用三点差异对比基线与 HEAD，main 改为 merge-base 到工作区并另列未跟踪文件。假设 HEAD 缺一个校验，本地有尚未提交的修复，在工作区运行测试可能通过，实际 PR 仍有缺陷。只读取末段两轴说明能隔离默认命令变化，但仍要在升级摘要中提示审核范围变化，并用上述反例回放。

### 复核方法

在 DeliveryKit 根目录执行以下只读命令，可用本地已存在的 Git 对象复核关键差异。它们不会联系远端。

```bash
git -C ../pstack diff --stat 240423f 8b6f0a1f
git -C ../superpowers diff v7.0.2 v7.1.0 -- skills/brainstorming/SKILL.md skills/writing-plans/SKILL.md
git -C ../mattpocock-skills diff v1.3.2 688f28b1 -- skills/engineering/code-review/SKILL.md skills/engineering/domain-modeling/SKILL.md
git -C ../mattpocock-skills rev-list --left-right --count v1.3.2...688f28b1
```

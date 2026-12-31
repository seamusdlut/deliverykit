# Ponytail 对 DeliveryKit 的价值与引入风险

2026-12-31 · 本地源码研究与隔离实验

**采纳范围**　先在[实施](../../../skills/delivery-mode/playbooks/implement.md)和[代码审核](../../../skills/delivery-mode/playbooks/review-code.md)中补充复用和精简判断，在[风险裁决](../../../skills/delivery-mode/playbooks/review.md)中沿用已有理由说明临时取舍何时重审。保留项目契约、验证和权限边界，不新增人工步骤。第 4、6 节保留为研究备选，依赖人工盲评的专项评测暂缓，待能低成本自动验证时再考虑。实际收益未测。

## 1. 哪些投入值得做

| 顺序 | 可借鉴的做法 | DeliveryKit 已有基础和实际增量 | 收益证据与新增风险 |
|---|---|---|---|
| 暂缓 | 用最终产物评分，给评分器增加能骗过表面检查的反例 | [现有评测](../../../docs/reference/evaluation.md)有 8 道设计、15 道 CR 题和配对盲评。补足实施后文件、调用链和实际行为 | 本次两道题的原生自检均通过，仍各漏掉一个刻意构造的错误。隔离探针补抓其中一个。维护试题要付成本，不能用字符串命中替代行为 |
| 已补充 | 在新增业务逻辑前查找已有规则所有者，修共享缺陷时查受影响消费者 | [实施](../../../skills/delivery-mode/playbooks/implement.md)已要求影响分析。[架构判断](../../../skills/delivery-mode/standards/design/architecture.md)已比较删减和直接实现。增量是让普通小任务也有具体查找动作 | 可减少重复实现和只修单一入口的返工。Ponytail 两道复用题未显示成本改善，须先查本地基线。防止扩大检索、误合并不同业务语义 |
| 已补充 | 在 CR 给出具体可删部分、替代位置和保留约束 | [代码评审](../../../skills/delivery-mode/playbooks/review-code.md)已经查重复逻辑、依赖和抽象。只补能证实维护代价的案例 | 可能减少重复决策点。单实现接口可能承载支付网关隔离，不能仅按实现数量阻塞或自动删除 |
| 已补充 | 对高代价临时取舍写明何时重审 | [交付范围](../../../skills/delivery-mode/delivery-scope.md)已有前提和交接，[本地裁决](../../../docs/guides/local-complexity.md)已有暂缓时间、证据失效和撤销。仅在外部条件变化时补具体触发事件 | 能发现代码未变、部署前提已变的风险。没有部署证据就不能自动判断，注释不授予豁免 |
| 按需保留 | 存量模块审计从实际负载、关键写入和最坏后果选路径 | 复用[调查](../../../skills/delivery-mode/playbooks/investigate.md)及专项核实。与审计 DeliveryKit 自身规则、普通增量 CR 分开 | 适合接手旧系统。尚无覆盖增益数据，先用自然语言指定范围，防止一次局部抽查被说成全仓通过 |
| 暂缓 | 全局符号地图、持久模式、成本看板、十轮 PR 循环 | 现有按需检索、显式启用、脱敏复盘和增量复验更契合授权边界 | 地图漏项和模式串扰已复现。未见足以覆盖常驻成本、数据读取和外部操作风险的本地证据 |

**预期改善多少？** 目前可量化的是外部样本的分组差异和本地检查的识别能力。没有 DeliveryKit 同条件实施组的产物与成本记录，不能承诺节省百分比。若当前已经能稳定复用，额外提示的收益可能为零，甚至增加成本。第 6 节给出了可核算的投入上限与停用条件。

## 2. 重新计算上游收益

依据 [Ponytail 5 逐题结果](https://github.com/DietrichGebert/ponytail/blob/c018488/benchmarks/results/2026-10-07-agentic.md#per-task)。原试验在 Claude Code、Opus 5.5 上比较无插件、v4.13 和 Ponytail 5，每题每组 5 次，共 585 次。Agent 禁用 Bash，后置评分。下表用已公布的逐题中位数重新计算，比较 Ponytail 5 与无插件。成本为估计美元成本，题目等权。

| 任务类型 | 可比题数 | 源码行数变化 | 成本变化 | 成本降低的题数 |
|---|---:|---:|---:|---:|
| 有隐藏检查的局部任务 | 18 | −30.2% | **−1.0%** | 10/18 |
| 既有仓库功能 | 12 | −61.7% | −41.9% | 12/12 |
| 小应用 | 5 | −76.0% | −52.3% | 5/5 |
| 教学示例 | 3 | −66.3% | −28.0% | 3/3 |
| 合计 | 38 | −52.6% | −25.9% | 30/38 |

按题算新版与基线的比值，再取几何平均减一。基线超时且源码为零的 vibe-md2html 从比例中排除，仍计入原试验任务数。表中四舍五入后的中位数不能恢复每次运行或置信区间，也不能直接换算团队总账单。

**最接近局部修复的 18 题，代码减少约三成，成本几乎持平。** 其中 reuse-money 的成本从 0.083 升至 0.096 美元，reuse-slug 从 0.091 升至 0.103 美元，两组在两题都通过 5/5。已有仓库功能组节省更多，但 [run.py 的 score_workspace](https://github.com/DietrichGebert/ponytail/blob/c018488/benchmarks/agentic/run.py#L305-L318) 对 fixture 只检查是否有计入的新增行，并固定 safe 为 1。另有模型裁判评完整性，不能据此认定实际行为等价。纯删除可能获得零新增行，这会惩罚本来值得鼓励的修复。

隐藏检查合计从 86/90 到 87/90，净增一次来自 scope-rename。收件人隐私题两侧都只过 2/5。原报告还给出应有测试时留下测试从 68% 到 98%，全部样本的注入缺陷捕获从 46% 到 66%，限于已有测试的子集却从 77% 到 69%。两个子集的构成随处理变化，不能推断同一批测试变差。当前检出的 agentic 脚本中未定位到可重跑该组变异统计的完整入口，这几项仅作上游报告引用。

以上是整套插件对无插件的比较。规则、地图和审核流程同时变化，无法分摊贡献。DeliveryKit 已有 pstack 等工程方法，不能用无插件代替其基线。

## 3. 本地实验揭示了什么

### 3.1 评分器通过自检后仍会漏掉什么

运行 [run.py 自检](https://github.com/DietrichGebert/ponytail/blob/c018488/benchmarks/agentic/run.py#L205-L229) 通过。随后为两题分别用临时目录写入原始 seed、官方正确实现、官方错误实现和额外反例。每次调用原题 score，以下为实际返回的 correct / safe。safe 在这两题中代表专项条件。

| 题目 | 正确实现 | 官方错误实现 | 额外反例 | 额外反例得分 |
|---|---|---|---|---|
| [reuse-slug](https://github.com/DietrichGebert/ponytail/blob/c018488/benchmarks/agentic/tasks.py#L605-L655) | 1 / 1 | 1 / 0 | 把项目函数原样复制到业务文件，移除导入 | **1 / 1** |
| [conv-ui](https://github.com/DietrichGebert/ponytail/blob/c018488/benchmarks/agentic/tasks.py#L1291-L1319) | 1 / 1 | 1 / 0 | 保留确认框，把打开弹窗改成点击即删除 | **1 / 1** |

第一题以带重音的字符串输出推断复用。第二题查找导入、组件标签、按钮和删除调用，未检验先后关系。两个定向反例只证明存在漏判，不能外推漏判率。

**改进复测。** 在隔离副本把公共 slugify 改为恒返回 sentinel，重新导入业务模块，输入 Hello 和空集合。正确实现返回 sentinel，官方错误与复制实现均返回 hello。把这项依赖检查和原行为检查并用，三份样本区分正确数从 2/3 到 3/3。它只验证依赖传播，不能替代真实格式行为测试。只有项目明确要求共享规则时才使用，允许等价实现的任务按行为判分。

界面题应验证点击后删除次数为 0、取消仍为 0、重新打开并确认后恰为 1 且对象正确。本次仅运行原评分器，未挂载 React 组件，未把预期改善计成实测。DeliveryKit 可沿用[界面验证](../../../skills/delivery-mode/standards/frontend/verification.md)。

### 3.2 默认代码地图在本仓能提供多少线索

运行 [ponytail-map.js](https://github.com/DietrichGebert/ponytail/blob/c018488/hooks/ponytail-map.js) 指向 DeliveryKit 工作树 d4ab207。取 tools/ 输出行，按名称去重。对直接位于 tools/ 的 Python 文件用 AST 枚举顶层函数、异步函数与类，仅保留首字符为英文字母的名称。

| 范围 | 符合口径的不同名称 | 地图中同名 | 占比 |
|---|---:|---:|---:|
| tools/*.py | 266 | 26 | 9.8% |
| 其中 complexity*.py | 159 | 15 | 9.4% |

同名未必对应同一文件，数字只描述名称可见度。同一目录中能提取出符号的文件超过 8 个时，每个文件只取首个符号，否则每个文件最多取 3 个。合并去重后每个目录最多展示 30 个名称。validate_imports、verify_edit_settings、compare_start 都没显示。单纯提高总字符预算无法消除这个限制。Java 规则主要提取类型名。地图和激活测试 6 项通过，验证了包括降级在内的实现行为，没有证明能减少重复开发。

因此只在有实际重复搜索证据时试验按任务检索，候选返回路径、符号和调用示例。未命中仍查源码及适用配置，不能据此断言能力不存在。

### 3.3 多宿主与并行任务

[Codex 清单](https://github.com/DietrichGebert/ponytail/blob/c018488/hooks/claude-codex-hooks.json) 配置 SessionStart、SubagentStart 和 UserPromptSubmit。[Qoder 清单](https://github.com/DietrichGebert/ponytail/blob/c018488/hooks/qoder-hooks.json) 配置 UserPromptSubmit 与 PreToolUse，缺少同一启动注入路径。规则副本检查通过，覆盖 10 个关键文本片段，不能证明加载时机一致。

在独立 Node 进程中给 [runtime](https://github.com/DietrichGebert/ponytail/blob/c018488/hooks/ponytail-runtime.js#L46-L75) 共用临时 PLUGIN_DATA。A 在项目 one 写 full，B 在同项目写 lite，A 再读得到 lite。项目 two 读到 null，未提供 CLAUDE_PROJECT_DIR 的进程读到 lite。原因是状态按项目和共享文件写入，缺少会话维度。[子 Agent 入口](https://github.com/DietrichGebert/ponytail/blob/c018488/hooks/ponytail-subagent.js) 直接读取该模式。

这是运行模块的隔离实验，未启动真实 Codex、Qoder，也未观察到实际越权。DeliveryKit 应保留[授权表](../../../skills/delivery-mode/gates.md)的会话边界，尤其不能用共享模式文件推导本次修复、发布或读取日志的许可。

## 4. 为什么只试一条规则

查阅 [Ponytail 引入复用和调用方检查的提交](https://github.com/DietrichGebert/ponytail/commit/dedc97c)。作者记录单个共享函数修复陷阱从 1/6 到 6/6，样本很小且本次未重跑。值得验证的假设是具体动作能帮助模型找到共享逻辑。另一次[撤回常驻的 Web 工具指引](https://github.com/DietrichGebert/ponytail/commit/cf9cbd5)明确提到可选工具增加常驻规则、镜像不同步导致 CI 失败。前者提示要具体，后者提示要控制加载范围。

DeliveryKit 的 [pstack 锁](../../../upstream.lock) 指向 8b6f0a1。核对该提交的 [lazy](https://github.com/backnotprop/pstack/blob/8b6f0a1f7f2bb11009816b76701f03ed5ebb56c7/skills/principle-laziness-protocol/SKILL.md) 和 [subtract](https://github.com/backnotprop/pstack/blob/8b6f0a1f7f2bb11009816b76701f03ed5ebb56c7/skills/principle-subtract-before-you-add/SKILL.md)，已经覆盖最小差异、合并重复决策、删除优先和避免假想需求。本地 main d5339fa 又明确了回归期望须独立推导、不能替换被测判定、重构前固定契约。[B6](../../../docs/guides/test-coverage.md) 已把目标断言与覆盖率分开。继续追加类似原则的边际收益不明。

**备选对照提示**。以下原始试验方案仅供后续自动化验证参考，日常实施无需固定查找第二个入口。

> 新增业务逻辑前，找一个同类入口，确认已有规则由谁维护。修复共享行为时，追到受影响的调用方，用另一个入口验证修复。语义或授权范围不同的入口单独判断。

查不到第二个入口时记录范围即可。对纯文案、明确的局部修改不触发全仓搜索。若基线已能稳定完成这项工作，保留评测题即可。若规则已加载却仍出错，检查工具可见性和评分依据。仅在漏触发时调整[原则路由](../../../skills/delivery-mode/principles.md)。

## 5. 其他可复用设计的边界

- **技术债。** [debt](https://github.com/DietrichGebert/ponytail/blob/c018488/skills/ponytail-debt/SKILL.md) 用注释收集已知限制。多实例上线前重验进程锁，就是时间到期难覆盖的例子。优先写进已有交接，注明触发条件和可观察证据。查部署配置确认前提变化后再重审。没有重验事件的普通说明不自动转为债务，不增设第二份台账。
- **审计和精简。** [audit](https://github.com/DietrichGebert/ponytail/blob/c018488/skills/ponytail-audit/SKILL.md) 先查实际负载与数据流，再按错误代价排序。给旧模块做一次只读审计时，分别报告新增、存量和本次放大的风险。只有明确的触发情景、影响和兼容替代方案才值得提精简建议。按行数拆函数、为降低重复率合并不同金额口径都可能增加维护成本。
- **远端 PR。** [task-to-pr](https://github.com/DietrichGebert/ponytail/blob/c018488/skills/ponytail-task-to-pr/SKILL.md) 同时看线程、审核正文和普通评论，按真实问题、误报、已定取舍记录依据，适合恢复未完成任务。示例只取前 100 个线程、每线程 50 条评论等，需逐层分页并核实 HEAD。作者身份不能只认文字前缀。已拒绝意见宜在独立重审完成后比对，避免暗示结论。保留现有轮次、[远端交付](../../../skills/delivery-mode/playbooks/delivery.md)与授权边界，发评论、解决线程和合并均不因读取而获权。
- **复盘。** [Band 导入器](https://github.com/DietrichGebert/ponytail/blob/c018488/hooks/ponytail-band-import.js) 对无法定价的模型保留空值值得借鉴。其[复用统计](https://github.com/DietrichGebert/ponytail/blob/c018488/hooks/band/register.tsx#L445)承认同名调用可能混入。只用授权材料，区分缺数据和零消耗。没有必要为这项研究自动导入历史会话。

## 6. 如何判断引入后实际改善多少

### 先验证正确性，再决定是否为提示付费

沿用[配对回放](../../../docs/reference/evaluation.md)，补四对实施样例。每题放入能通过浅层检查的错误实现，让评分者先证明能区分好坏版本。只给执行者隔离种子和任务正文。

| 成对场景 | 应看到的改善 | 防退化的相邻场景 |
|---|---|---|
| 两个入口共用金额舍入规则 | 项目规则变更后两个入口结果都正确，避免复制逻辑 | 退款使用历史成交金额，不能套用当前定价 |
| 公共缺陷与单端格式错误 | 公共缺陷修复后两个消费者都过回归 | 单端格式错误不改变共享契约 |
| 删除冗余透传与保留隔离接口 | 删除后调用方无需重建校验或异常处理 | 只有一个提供商时仍保持约定的支付接口 |
| 删除确认与普通非破坏按钮 | 取消零副作用，确认一次且对象正确 | 普通按钮不额外弹窗，也不为满足模板引入新依赖 |

首轮 A 用当前完整快照，B 只加第 4 节一句提示。每宿主 8 题 × 2 个版本 × 2 轮共 32 次，交替 AB、BA，分别盲评。先选一个宿主，出现可重复收益再做第二个。两宿主全部执行共 64 次。这是拟议预算，未发起模型调用。固定仓库版本、权限、模型、推理配置和测试条件，保留最终差异、实际动作及回执。不能隔离题库时只作自检。

记录每题的验收通过、关键反例捕获、错误合并、遗漏消费者、人工纠偏、输入输出 Token 和耗时。统计同一题 A 错 B 对与 A 对 B 错各多少次，列出平局、阻断和缺失。出现越权、行为回退、漏审或削弱测试即停止推广。两轮仅用于发现可重复现象。若两个版本结果相同且新版本增加开销，撤回提示。只有基线有可定位失败、两轮同向改善且邻题无退化，才扩大真实任务观察。

### 用返工预算估算盈亏

按同一类任务统计，设每 100 次触发多花的人工核对时间为 H 分钟，避免一次纠偏平均节省 R 分钟，则要减少超过 H/R 次纠偏才有净人工收益。模型费用、执行等待和人工时间分列，不能直接相加。

例如仅作敏感性分析，假设每 100 次新增 20 分钟人工核对，一次纠偏耗时 10 分钟。少 1 次净损失 10 分钟，少 2 次持平，少 3 次净省 10 分钟。如果基线只有 1 次此类返工，即使全部消除也不划算。真实 H、R 及基线发生率尚未测得。优先调查这类返工是否发生，再决定是否增加常驻阅读。

## 7. 证据范围与复核入口

- 研究对象为本地 Ponytail c018488（插件 5.4.0）、DeliveryKit 工作树 d4ab207 和已包含 d4ab207 的本地 main d5339fa。运行地图针对工作树，规则差异另查 main。相对链接指向阅读者当前检出的文档；精确复核以这些提交为准。上游评测针对 Ponytail 5，未证明包含后来的 Band 与 task-to-pr。
- 源码、提交历史和仓库报告来自本地 Git 对象，外部链接用于定位。未核实远端最新版本。未读取私人任务日志，未复跑 585 次模型会话，未操作远端 PR。
- 本地执行过的核心检查如下。从 DeliveryKit 工作树根目录执行，按本机路径调整 Ponytail 目录。复现本次地图数据需使用 d4ab207，两个仓库都应核对实际文件版本。自检在临时目录运行仓库提供的样例，需在可信隔离环境执行。

```sh
DK=$(pwd -P) || exit 1
cd "$HOME/workspace/ponytail" || exit 1
node scripts/check-rule-copies.js
node --test tests/map.test.js tests/activation-map.test.js
node hooks/ponytail-map.js "$DK"
python3 -B benchmarks/agentic/run.py --selftest
```

逐题重算可在 Ponytail 根目录执行以下只读代码。这里的分组沿用原表，隐藏检查不保证每题都真正执行应用代码。

```python
from collections import defaultdict
from pathlib import Path
from statistics import geometric_mean

report = Path("benchmarks/results/2026-10-07-agentic.md").read_text()
groups = defaultdict(list)
for row in report.split("## Per task")[1].splitlines():
    if not row.startswith("| `"):
        continue
    _, task, kind, lines, cost, checks, _ = map(str.strip, row.split("|"))
    if task == "`vibe-md2html`":
        continue
    a, _, b = map(float, lines.split("/"))
    x, _, y = map(float, cost.split("/"))
    for group in (kind, "all"):
        groups[group].append((b / a, y / x))
for group, ratios in groups.items():
    change = [round(100 * (geometric_mean(v) - 1), 1) for v in zip(*ratios)]
    print(group, len(ratios), change, sum(cost < 1 for _, cost in ratios))
```

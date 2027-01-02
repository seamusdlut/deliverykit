# DeliveryKit

DeliveryKit 以 [pstack](https://github.com/backnotprop/pstack) 的工程理念为基础，按需引入 [Superpowers](https://github.com/obra/superpowers) 的需求探索和实施规划方法，以及 [Matt Skills](https://github.com/mattpocock/skills) 的领域建模和业务规格审核方法。你可以在 Codex、Qoder 等 AI 编程工具中沿用同一套流程做方案、改代码、审核和复盘。

换机器时可同步工作流和个人偏好。项目规则、操作权限和日志访问范围以当前环境为准。

[首次安装](#新机器开始使用) · [常用指令](#日常使用) · [设计目标与原则](docs/guides/principles.md#设计目标) · [流程图](docs/guides/playbooks.md) · [CR 快捷指令](#当前分支快捷指令) · [分批验收](#分批交付) · [中途纠偏](#任务中途纠偏) · [复盘](#从复盘到修复) · [规则审计](#规则审计和效果评估)

[交付规范索引](skills/delivery-mode/standards/README.md) · [产品文档](docs/README.md)

## 日常使用

在要开发的项目里打开对话，直接发送下面的指令。Codex 用 `$delivery-mode`，Qoder 用 `/delivery-mode`。尚未安装时，也可以在对话中指定[主入口文件](skills/delivery-mode/SKILL.md)。

**想审当前分支？** 只看结论用 `cr`，希望 AI 同时修复并复验用 `cr-fix`。[查看完整写法](#当前分支快捷指令)。

**想在本地检查 Python 或 Java？** [检查工作区、分支、存量模块或 AI 写完的代码](docs/guides/local-complexity.md#检查范围与执行时机)。支持[按需安装工具和按项目设置规则](docs/guides/local-complexity.md#工具安装和项目规范)，可选[读取已有覆盖率报告、检查测试代码及变化](docs/guides/test-coverage.md)。delivery-mode 仅在本人明确开启后执行[生成后检查](docs/guides/local-complexity.md#生成后检查)。可按项目启用，手动扫描独立使用。

### 从想法到交付

除了快捷指令，直接说目标、范围和限制即可。下面以“订单金额看不懂”为例，按当前阶段选一行发送。在 Qoder 中把开头的 `$` 换成 `/`。

| 我想做什么 | 可以直接发送 |
|---|---|
| 了解现状 | `$delivery-mode 梳理订单金额从计算到页面展示的流程，先不改文件。` |
| 一起想方案 | `$delivery-mode 用户看不懂订单金额。帮我找原因，比较可选方案并给出推荐，先不实施。` |
| 审核已有方案 | `$delivery-mode 审核这份方案，检查能否解决用户的问题、遗漏了哪些场景、有哪些地方需要实施者猜测。` |
| 拆分实施计划 | `$delivery-mode 把方案拆成可独立验收的批次，列出每批做什么、不做什么、怎么验证。` |
| 开始实施 | `$delivery-mode 方案确认，开始实施 B1。允许修改本批代码、测试和相关文档，完成验证，不推送。` |
| 恢复上次进度 | `$delivery-mode 根据方案和交接记录，告诉我已完成什么、还缺哪些证据、下一步做什么。先不修改。` |
| 提交前检查 | `$delivery-mode 核对准备提交的改动、测试结果和未解决的问题，先不提交或推送。` |

**设计完成后会停下。** 只说“方案通过”不会开始实施。需要开工时，明确说“方案确认，开始实施”，并说明范围。获准实施后，默认在改代码前把能单独提交的已确认方案和计划提交到本地。没有正式文档时无需补写。换会话后可沿用有出处且前提未变的业务决定，操作授权需重新确认。

### 界面开发和评审

沿用现有指令。界面任务按需进入[交互设计与实施](skills/delivery-mode/standards/frontend/interaction.md)、[界面审核](skills/delivery-mode/standards/frontend/review.md)和[验证](skills/delivery-mode/standards/frontend/verification.md)。例如，审核编辑器时会追踪逐次输入、焦点与刷新后的草稿，区分代码可证的结果和实际操作证据。

适用于网页、移动端和桌面应用。沿用各项目自己的组件、测试工具和验收约束。无需安装指定浏览器或新增技能入口。视觉方案比较和像素等价验证按任务分别启用。

## 当前分支快捷指令

| 目标 | Codex | Qoder |
|---|---|---|
| 只审核，核实问题后给结论 | `$delivery-mode cr` | `/delivery-mode cr` |
| 审核、修复值得处理的问题并复验 | `$delivery-mode cr-fix` | `/delivery-mode cr-fix` |
| 由新子 Agent 独立重审，只给结论 | `$delivery-mode re cr` | `/delivery-mode re cr` |
| 独立重审后由主审修复并复验 | `$delivery-mode re cr-fix` | `/delivery-mode re cr-fix` |

**同一会话已显式启用 `delivery-mode` 后，直接发短指令即可。** 想修复可以直接发 `cr-fix`。也可以先发 `cr` 看结果，再发 `cr-fix`，仍有效的审核证据会复用。

四条指令默认只审**共同祖先到当前工作区的最终净变化**，含未被忽略的未跟踪文件。一个文件改过多次又恢复原状，就跳过。暂存后又修改，只审最终内容。只想看已提交内容时，直接说“只审当前 PR 的 HEAD”。

无需先合并目标分支。分支分叉涉及代码或构建配置时，主审会按[合并结果验证](skills/delivery-mode/playbooks/review-verification.md#合并结果验证)检查合并后的构建和测试，高风险变化还要验证关键行为。脚本根据双方变化判定最低验证级别，批量运行主审核准的命令，并列出缺项。复用前会核对版本和检查计划。临时合并只覆盖已提交内容。必需检查无法完成时标为未证，不能判定可合入。无法确认远端最新版本时，会说明实际使用的本地版本和限制。

普通 `cr` 和 `cr-fix` 首审按风险选人。轻量由主审自审，标准默认一名独立审查员，深度默认两名互不交流的审查员。深度审核中，一人按 DeliveryKit 指定方法检查，另一人自主选择获准的 Skill 或直接分析。两人都查业务规格和工程标准，主审核实分歧与关键路径。优先使用不同模型。普通审核缺人时会说明谁实际审了哪些内容，强制独立要求不能用自审替代。

需要第二意见时用 `re cr develop` 或 `re cr-fix develop --batch B1`。新子 Agent 不看上轮结论。普通 `cr` 和 `cr-fix` 共用首审和两次增量复验。即使普通轮次已用完，你仍可主动发起 `re cr` 做一次只读重审，或用 `re cr-fix` 独立重审并最多增量复验两次。两者都不消耗或重置普通轮次，同一根因的失败记录继续累计。宿主无法提供独立上下文时会标明缺口并暂停修复。

| 想限定的范围 | 同一会话短指令 | 新会话完整示例 |
|---|---|---|
| 与 `develop` 比较，只审核 | `cr develop` | `$delivery-mode cr develop` |
| 与 `develop` 比较，修复并复验 | `cr-fix develop` | `$delivery-mode cr-fix develop` |
| 只验收 B1 | `cr --batch B1` | `$delivery-mode cr --batch B1` |
| 与 `develop` 比较，只修 B1 | `cr-fix develop --batch B1` | `$delivery-mode cr-fix develop --batch B1` |
| 只读核对整套方案及集成结果 | `cr --all` | `$delivery-mode cr --all` |

将 `develop` 换成目标分支，`B1` 换成计划里的批次编号。省略分支时，优先查已核实的 PR 目标、同一交付的决定或交接记录，再查项目约定。仍无法确定时才询问。

**会改哪些东西？**

- `cr` 不改项目文件。主审可运行确认安全的离线单测、编译、类型检查和只检查的 Lint，按[授权表](skills/delivery-mode/gates.md)可在项目外隔离运行最小临时回归测试和 Git 冲突检查。副作用不明时只做静态核实。
- `cr-fix` 只修已证实、值得修且在授权范围内的问题，可修改必要测试和文档，也可按项目规范做本地检查点提交。遇到新业务取舍时暂停相关修改。
- 普通指令按审核深度委派只读审核，可明确要求不派工。四条指令均不授权推送、创建 PR、合并或部署。“提 CR 合并到 develop”是单独的交付请求，受项目 Git 约定和[授权表](skills/delivery-mode/gates.md)约束。

### 一句话提交、推送和提 PR

新会话输入 `$delivery-mode commit push pr`（Qoder 用 `/delivery-mode commit push pr`）。本会话启用后可直接用短指令，连续空格也可以。

| 指令 | 本次操作 |
|---|---|
| `commit` | 仅提交本任务改动 |
| `push` | 仅推当前分支已有提交 |
| `commit-push` 或 `commit push` | 提交并推送当前分支 |
| `commit-push main` | 当前分支为 main 时明确授权直推 main |
| `pr` 或 `commit push pr` | 按需提交、推送来源，向当前项目基准分支提 PR |
| `commit push pr develop` | 同上，明确以 develop 为 PR 目标 |
| `push pr` | 仅用已有提交推送并提 PR |

例如在 feature/order 上输入 `commit push  pr`，项目基准为 develop 时，只推 feature/order，PR 目标为 develop。未约定基准时核实远端默认分支。若当前就在目标分支上，整条暂停。重复请求复用已完成的步骤和打开的 PR，不自动合并。详见[交付预检](docs/guides/playbooks.md#交付预检)和[授权边界](skills/delivery-mode/gates.md)。

### 分批交付

已明确本次只做 B1 时，直接用 `cr` 或 `cr-fix` 即可。**批次限定验收和修复范围，实际变更仍全部检查。** 例如，B1 只承诺金额计算，B2 才做页面展示。B1 审核不会把缺少新页面当成缺陷，但仍会检查改动是否破坏旧页面。

批次归属不明时先核实，不修争议项。`--batch` 与 `--all` 不能同时用。`--all` 只用于 `cr` 和 `re cr`，不支持 `cr-fix --all` 或 `re cr-fix --all`。详见[分批验收示例](docs/guides/principles.md#分批验收与范围控制)。

## 选择审核范围

要审工作区、核实已有意见或限制验证方式，直接说明范围。

| 场景 | 可以直接发送 |
|---|---|
| 只审尚未提交的改动 | `$delivery-mode 只审核当前工作区的已暂存、未暂存和未跟踪改动，不修复。` |
| 只看代码，不跑验证 | `$delivery-mode 静态审核当前分支相对 develop 的改动，不运行测试、构建或 Lint，不修改文件。` |
| 核实别人提出的 CR 意见 | `$delivery-mode 只核实下面这些 CR 意见，区分误报、值得修和可延期的问题，先不修改。` |
| 只复验上轮修复 | `$delivery-mode 复验上轮修复，检查原问题是否消失、是否引入新问题。` |

审核分别核对业务目标和工程规范。完整读取候选版本的适用项目规约，逐份记录依据。仅有关键词检索结果时工程审核不能通过。发现方案、实现或测试不一致时，先判断应改哪一方。详见[双向核实规则](skills/delivery-mode/playbooks/review-deviation.md)、[架构判断](skills/delivery-mode/standards/design/architecture.md)和[审核范围与证据复用](docs/reference/review-scope.md)。

重构直接用 `cr`。纯重构核对原有行为是否保持。新增功能同时改写旧路径时，分别验证获准的变化和旧调用方仍依赖的行为。例如新增批量排序，还要检查旧入口是否仍保留输入顺序。

### 任务中途纠偏

已启用 `delivery-mode` 时，可直接发送[原则别名](skills/delivery-mode/principles.md)。这会让 AI 重新检查当前判断，不会扩大权限或重置评审轮次。

| 遇到的情况 | 发送 | AI 会重新检查什么 |
|---|---|---|
| 同一个问题反复修不好 | `premise` | 几次修复是否依赖同一个错误前提 |
| 简单改动越做越复杂 | `subtract` | 能否先删除过时逻辑，减少新增代码 |
| 两个方案听起来都合理 | `experience` | 用相同输入比较用户实际看到的结果 |

## 从复盘到修复

`automate-delivery` 用 `reflect` 筛选经验，用 `correct` 分析重复问题。单任务复盘、跨会话复盘和规则审计都会列出**全部有效建议**，按改进价值分级，不设数量上限。

| 改进价值 | 例子 | 建议 |
|---|---|---|
| 高 | 漏审、越权、反复返工造成交付错误 | 优先处理，即使只发生一次也要看后果 |
| 中 | 跨会话反复询问已定事项、重复验证同一证据 | 建议实施 |
| 低 | 精简少量重复措辞 | 可暂缓，仍会列出 |

复盘先说明范围及对交付质量、返工和用户负担的影响，再列值得处理的问题、上次改进的实际效果和本次无需修改的事项。每项都有编号、理由和预期收益。想了解细节，可以说“展开第 3 项的证据和验收方法”。已有机制能解决或暂不建议改的事项会合并说明，尚未证实的重大风险会单列。

```text
$automate-delivery 复盘这次任务，找出反复返修的原因，只给建议，不改文件。
```

确认要采纳第一项后，再明确允许修改的范围。

```text
$delivery-mode 采纳候选 1，允许修改对应模块和回归测试。用历史反例和合法样本验证，不推送。
```

[实施剧本](skills/delivery-mode/playbooks/implement.md)按需读取 `correct` 和 `correct-proof`，无需另装命令。缺少历史案例时，报告会标明哪些结论尚未验证。合成样本不能替代历史证据。

采纳时在现有交接中说明历史反例、预期改善和不能退化的结果。后续可按[改进效果核对](docs/reference/evaluation.md#改进效果核对)追踪收益。没有可比样本时只报告已验证的行为。

```text
$automate-delivery 结合本次任务和已提供的上次交接，复盘路径定位改动是否减少返工，检查跨宿主兼容性。没有证据就列出缺口。
```

## 规则审计和效果评估

在 Codex 用以下指令，Qoder 把 `$` 换成 `/`。它们是技能委托，日常开发和普通复盘不会自动执行。

| 指令 | 用途 |
|---|---|
| `$automate-delivery audit` | 检查 DeliveryKit 自有规则的重复、冲突、加载成本和可用代码替代的约束 |
| `$automate-delivery audit delivery-mode` | 限定交付技能及共用说明，也可指定 `automate-delivery` |
| `$automate-delivery eval` | 对照原规则评估审计候选，缺少独立回放时标明未证 |
| `$automate-delivery eval design` | 准备 15 个方案案例，核对已有的独立裁决 |
| `$automate-delivery eval cr` | 准备 15 个 CR 案例，检查已知漏报与干扰项 |
| `$automate-delivery eval compare` | 对照两版同条件记录，列出退化项和成本变化 |

[标准案例与离线评分](docs/reference/evaluation.md#标准案例与离线评分)提供题目、判据和命令。没有独立结果时只准备材料，不自动调用模型。

审计和评测均不读取会话日志。审计按[改进价值](#从复盘到修复)列出全部有效建议，采纳另行授权。只想看文件大小、重复句位置和失效链接时，在仓库根目录执行 `python3 -I -B tools/rule_audit.py`。脚本只提供线索，语义裁决由[规则审计](skills/automate-delivery/rules.md)完成。

### 环境规则检查

在 Codex 直接发送 `$automate-delivery audit environment`，在 Qoder 发送 `/automate-delivery audit environment`。默认只读比较当前项目中可见且获准访问的指令、Rules、DeliveryKit 和已安装的 Skill。可在命令后限定范围，例如 `$automate-delivery audit environment 只比较 A 和 B 在代码审核时的要求`。

只有本次直接请求才按需读取[独立提示词](docs/prompts/rule-conflict.md)，报告后结束，不修改规则或卸载技能。普通复盘、单独的 `audit` 和 `eval` 不触发。未安装时也可直接复制提示词使用。

## 新机器开始使用

在 macOS 或 Linux 准备 Python 3.9+、时区数据和 Git。解压 DeliveryKit 产品包后进入根目录运行以下命令。

```bash
python3 -I -B tools/bootstrap.py
```

安装程序优先复用同级目录下来源匹配的仓库，通过 HTTPS 下载缺少的托管依赖。校验通过后，在 `~/.agents/skills` 创建软链接。

- 离线安装加 `--offline`。
- 只装到 Qoder 专用目录加 `--host qoder`。
- 在 macOS 上也可双击 `Install-DeliveryKit.command`。

| 维护任务 | 在 DeliveryKit 根目录执行 |
|---|---|
| 检查环境 | `python3 -I -B tools/bootstrap.py doctor` |
| 更新 DeliveryKit 文件后恢复锁定依赖 | `python3 -I -B tools/bootstrap.py sync` |
| 评估新上游，保留当前锁 | `python3 -I -B tools/bootstrap.py upgrade` |
| 运行离线检查 | `python3 -I -B tools/bootstrap.py check` |
| 卸载共享入口 | `python3 -I -B tools/bootstrap.py uninstall` |

[安装与迁移](docs/guides/installation.md) · [可选的 pstack 入口](docs/guides/installation.md#可选的-pstack-原生入口) · [宿主兼容](docs/guides/host-compatibility.md)

## 入口选择

| 你想做什么 | 入口 | 安装方式 |
|---|---|---|
| 调查、设计、实施、审核或交付 | `delivery-mode` | 默认安装 |
| 复盘交付过程，找出值得改进的问题 | `automate-delivery` | 默认安装 |
| 从工作习惯起草或更新个人模式 | `automate-me` | [可选安装](docs/guides/installation.md#个人模式与文字校对) |
| 单独精简一段文字 | `unslop` | 同上 |

运行 `python3 -I -B tools/install.py install pstack` 可同时添加后两个入口。使用 `delivery-mode` 校对文档无需另装 `unslop`。

其他辅助入口见[推荐安装](docs/guides/installation.md#推荐安装)、[按需安装](docs/guides/installation.md#按需安装)、[暂不建议独立安装](docs/guides/installation.md#暂不建议独立安装)和[手动添加与移除](docs/guides/installation.md#手动添加与移除)。

## 实验性复盘

需要分析指定日志时再用以下终端命令。只复盘当前对话可直接用[复盘指令](#从复盘到修复)。

| 复盘方式 | 适用场景 |
|---|---|
| 快速 | 回看一次任务，解释为什么返修 |
| 标准 | 比较多个会话中的重试、重复写入和交付结果 |
| 深度 | 核实某个问题是否反复发生，查找反例 |

### 默认只看统计

在目标项目根目录运行命令。`KIT` 由技能入口旁的 kit.py 输出。将 `ENTRY` 设为实际加载的 SKILL.md 绝对路径（可经过安装软链接），在同一 Shell 中运行以下命令。

```bash
KIT=$(python3 -I -B "${ENTRY%/*}/kit.py") || exit 1
python3 -I -B "$KIT/tools/paths.py" --links "$ENTRY"
python3 -I -B "$KIT/tools/paths.py" adapters/codex.md tools/observe.py
python3 -I -B "$KIT/tools/paths.py" --from "$ENTRY" rules.md  # automate-delivery 入口
```

`--links` 列出 KIT 文档正文的行内本地文件链接，不加载目标内容。默认从 KIT 根目录定位文件，`--from` 按引用文档的真实目录解析相对链接。业务项目中的日志、规格和规则仍按项目路径传入。

`LOG` 指向一份主日志，`LOG1` 和 `LOG2` 指向同一项目的两份日志。请用真实文件路径。脚本拒绝软链接、项目归属不明或跨项目的日志。

```bash
python3 -I -B "$KIT/tools/observe.py" "$LOG"
python3 -I -B "$KIT/skills/automate-delivery/signals.py" --days 7 "$LOG1" "$LOG2"
```

两条命令都支持 `.jsonl.zst`，需本机已有 `zstd`。额外工作树须逐个指定 `--worktree 目录`，工具核对 Git 登记和公共仓库。已删除的工作树无法凭目录名恢复归属。

仅在明确授权按工程、宿主和时间查找主日志时，用下面的命令代替文件列表。可只选一个宿主。发现模式仅返回统计，不能与短句分析、显示技能名称或指定文件混用。候选来源及限制见[日志适配约定](docs/guides/host-compatibility.md#复盘的兼容范围)。

```bash
python3 -I -B "$KIT/skills/automate-delivery/signals.py" --days 7 --discover codex --discover qoder
```

查看每个会话用过哪些 Skill，单会话看 `workflow.skills`，多会话看 `summaries[].workflow.skills`。外部技能默认编号，需显示名称时加 `--skill-names`。选择、调用、读取分别统计，判断是否重复加载时请核对方式和结果。

两条命令默认输出 [流程观测](docs/guides/host-compatibility.md#流程观测)。单会话看 `workflow.steps` 和 `workflow.reviews`，跨会话先看 `workflow` 汇总，再查 `summaries` 里对应的会话。比如 V1 下的 C1 有完整回执，C2 没有回执，只能确认 C1 的记录完整。不要把 C1 的结论套到 C2 上。普通会话保留通用统计，中途启用或多技能协作时只按有依据的任务阶段判断，不计算全会话流程缺失率。

将 `--days 7` 换成 `--since-update`，可从本机当前快照的启用时间开始统计。缺少启用记录时，先运行 `sync` 或指定固定窗口。

比较调整前后的统计时，把 `CHANGE_TIME` 设为带时区的实际调整时间。`--days` 指每侧天数，可选 1 至 45 天。两个窗口都必须完整落在最近 90 天内。

```bash
SIG="$KIT/skills/automate-delivery/signals.py"
python3 -I -B "$SIG" --compare-at "$CHANGE_TIME" --days 7 "$LOG1" "$LOG2"
```

### 授权后分析用户短句

要找出预设信号以外的问题，需明确允许当前模型读取指定日志中过滤后的用户短句。过滤可能遗漏姓名或业务信息。只选可交给当前模型的材料。脚本不另存日志，也不调用其他模型。

```bash
SIG="$KIT/skills/automate-delivery/signals.py"
python3 -I -B "$SIG" --days 7 --semantic --limit 24 "$LOG1" "$LOG2"
python3 -I -B "$SIG" --days 7 --semantic --focus S1:E3 "$LOG1" "$LOG2"
```

第二条命令只取一条短句及相邻事件类型。用首次取样返回的编号替换 `S1:E3`，保持文件、顺序、版本和时间窗口一致。

Qoder CLI 可传入明确指定的原生主日志或流式记录。原生格式已核对一份授权样本，其他版本仍需验证。统计无法证明所有操作都符合授权。参见[日志格式](docs/guides/host-compatibility.md)和[复盘指标与限制](docs/guides/principles.md#复盘与数据边界)。

[交付原则](docs/guides/principles.md) · [融合效果评估与记录表](docs/reference/evaluation.md)

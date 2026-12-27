# DeliveryKit

DeliveryKit 以 pstack 的工程理念为基础，按需融合 Superpowers 的需求探索与实施规划能力，以及 Matt Skills 的领域建模与业务规格审核能力。你可以在不同的 AI 编程工具（如 Codex、Qoder）中用同一套流程做方案、改代码、审核和复盘。

换机器时可以同步工作流和个人偏好。项目规则、操作权限和日志访问范围以当前环境为准。

## 新机器开始使用

在 macOS 或 Linux 准备 Python 3.9+、时区数据和 Git。取得 DeliveryKit 源码后进入根目录运行以下命令。

```bash
python3 -I -B tools/bootstrap.py
```

安装程序优先复用同级目录下来源匹配的仓库，通过 HTTPS 下载缺少的托管依赖。校验通过后，在 `~/.agents/skills` 创建软链接。

- 离线安装加 `--offline`。
- 只装到 Qoder 专用目录加 `--host qoder`。
- 在 macOS 上也可双击 `Install-DeliveryKit.command`。

| 日常目标 | 命令 |
|---|---|
| 检查环境 | `python3 -I -B tools/bootstrap.py doctor` |
| 更新 DeliveryKit 源码后恢复锁定依赖 | `python3 -I -B tools/bootstrap.py sync` |
| 评估新上游，保留当前锁 | `python3 -I -B tools/bootstrap.py upgrade` |
| 运行离线检查 | `python3 -I -B tests/check.py` |
| 卸载共享入口 | `python3 -I -B tools/bootstrap.py uninstall` |

[安装与迁移](docs/installation.md) · [可选的 pstack 入口](docs/installation.md#可选的-pstack-原生入口) · [宿主兼容](docs/host-compatibility.md) · [上游维护](docs/upstream-maintenance.md) · [行为验收](tests/scenarios.md)

## 入口选择

| 你想做什么 | 入口 | 安装方式 |
|---|---|---|
| 调查、设计、实施、审核或交付 | `delivery-mode` | 默认安装 |
| 复盘交付过程，找出值得改进的问题 | `automate-delivery` | 默认安装 |
| 从工作习惯起草或更新个人模式 | `automate-me` | [可选安装](docs/installation.md#个人模式与文字校对) |
| 单独精简一段文字 | `unslop` | 同上 |

运行 `python3 -I -B tools/install.py install pstack` 可同时添加后两个入口。使用 `delivery-mode` 校对文档无需另装 `unslop`。

其他辅助入口见[推荐安装](docs/installation.md#推荐安装)、[按需安装](docs/installation.md#按需安装)、[暂不建议独立安装](docs/installation.md#暂不建议独立安装)和[手动添加与移除](docs/installation.md#手动添加与移除)。

## 日常使用

Codex 用 `$`，Qoder 用 `/`。尚未安装时，可在对话中指定[主入口文件](skills/delivery-mode/SKILL.md)。

```text
$delivery-mode 梳理模块数据流，先不改代码。
/delivery-mode 核实这些 CR 意见，按专业建议修复并复验。
$automate-delivery 只复盘我指定的这份主日志。
```

[授权表](skills/delivery-mode/gates.md) 约束 AI 的操作，不能绕过宿主权限。换机器或工具后需重新确认操作授权。

设计、实施和审核共用[架构判断](skills/delivery-mode/architecture.md)。优先让业务规则归属清楚、依赖单向、修改集中。引入抽象前，先说明它能消除什么复杂度或隔离哪种真实变化。

## 当前分支快捷指令

| 目标 | Codex | Qoder |
|---|---|---|
| 只读审核、核实并裁决 | `$delivery-mode cr` | `/delivery-mode cr` |
| 审核、修复值得处理的问题并复验 | `$delivery-mode cr-fix` | `/delivery-mode cr-fix` |

可以直接用 `cr-fix`。先用 `cr` 看结果再用 `cr-fix` 时，沿用仍有效的审核结论。两者都是技能内的短指令，已明确启用本模式的同一会话可直接发 `cr` 或 `cr-fix`。

要指定比较目标，可用 `$delivery-mode cr-fix develop`。省略目标时优先查当前分支的已知 PR 目标、有效交接和项目约定。无法确定时才询问。分支审核到 HEAD，既有未提交改动单列。

`cr` 可按需运行已有的安全本地单测、编译、类型检查和不带自动修复的 Lint，无需逐条批准。允许常规临时构建产物和测试报告。不会自动联网、安装依赖或改动项目材料。副作用不明时先做静态核实。只想看代码时可说 `$delivery-mode 只做静态代码审核，不运行测试或构建`。

`cr-fix` 只处理已证实、值得修且在范围内的问题。按 G2 可做本地检查点。两个指令都不自动派工、推送、创建 PR、合并或部署。

### 分批交付

已明确本次只做 B1 时，继续用 `cr` 或 `cr-fix` 即可。需要指定范围时可用以下写法。

```text
$delivery-mode cr --batch B1
$delivery-mode cr-fix develop --batch B1
$delivery-mode cr --all
```

前两条按本批到期要求、阶段结果和持续约束验收，仍检查全部实际变更。后续功能未实现不算本批缺陷。归属不明时先取证，争议项不修。最后一条只读核对整套方案和集成结果，不授权补做后续功能。详见[分批示例](docs/design.md#分批验收与范围控制)。

## 选择审核范围

```text
$delivery-mode 审核这份方案，重点看能否达到目标、实施时还需要猜什么。
$delivery-mode 审核当前分支相对 develop 的改动，按已确认方案和项目架构规范核对，先不修复。
$delivery-mode 复验上轮修复，检查原问题和新增影响。
```

发现方案、实现或测试不一致时，先按[双向核实规则](skills/delivery-mode/playbooks/review.md#方案与实现双向核实)定位偏差。即使三者一致，也会用业务目标检查关键结果。涉及新业务取舍时只暂停相关修改。

代码审核按风险选择轻量、标准或深度，按容量决定是否分组。复验先核实旧证据是否仍适用，进入交付时另查待推历史。查看[审核范围与证据复用](docs/review-scope.md)。

## 从复盘到修复

`automate-delivery` 用 `reflect` 筛选经验，用 `correct` 分析重复问题，最多提出两项建议。选定建议后，在同一会话中明确允许修改的范围。

```text
$delivery-mode 采纳候选 1，允许修改对应模块和回归测试。用历史反例和合法样本验证，不推送。
```

[实施剧本](skills/delivery-mode/playbooks/implement.md)按需读取 `correct` 和 `correct-proof`，无需另装命令。缺少历史案例时，报告会标明哪些结论尚未验证。合成样本不能替代历史证据。

## 实验性复盘

| 复盘方式 | 适用场景 |
|---|---|
| 快速 | 回看一次任务，解释为什么返修 |
| 标准 | 比较多个会话中的重试、重复写入和交付结果 |
| 深度 | 核实某个问题是否反复发生，查找反例 |

### 默认只看统计

在目标项目根目录运行命令。`KIT` 是 DeliveryKit 的绝对路径。`LOG` 指向一份主日志，`LOG1` 和 `LOG2` 指向同一项目的两份日志。请用真实文件路径。脚本拒绝软链接、项目归属不明或跨项目的日志。

```bash
python3 -I -B "$KIT/tools/observe.py" "$LOG"
python3 -I -B "$KIT/skills/automate-delivery/signals.py" --days 7 "$LOG1" "$LOG2"
```

将 `--days 7` 换成 `--since-update`，可从本机当前快照的启用时间开始统计。缺少启用记录时，先运行 `sync` 或指定固定窗口。

比较调整前后的统计时，把 `CHANGE_TIME` 设为带时区的实际调整时间。`--days` 指每侧天数，可选 1 至 45 天。两个窗口都必须完整落在最近 90 天内。

```bash
SIG="$KIT/skills/automate-delivery/signals.py"
python3 -I -B "$SIG" --compare-at "$CHANGE_TIME" --days 7 "$LOG1" "$LOG2"
```

### 授权后分析用户短句

要找出九类预设信号以外的问题，需明确允许当前模型读取指定日志中过滤后的用户短句。过滤可能遗漏姓名或业务信息。只选可交给当前模型的材料。脚本不另存日志，也不调用其他模型。

```bash
SIG="$KIT/skills/automate-delivery/signals.py"
python3 -I -B "$SIG" --days 7 --semantic --limit 24 "$LOG1" "$LOG2"
python3 -I -B "$SIG" --days 7 --semantic --focus S1:E3 "$LOG1" "$LOG2"
```

第二条命令只取一条短句及相邻事件类型。用首次取样返回的编号替换 `S1:E3`，保持文件、顺序、版本和时间窗口一致。

日志解析只用合成样例验证过。统计无法证明所有操作都符合授权。参见[日志格式](docs/host-compatibility.md)和[复盘指标与限制](docs/design.md#8-复盘与数据边界)。

## 延伸阅读

[详细设计](docs/design.md) · [源码比较](docs/upstream-comparison-2026-12-26.md) · [pstack 核查](docs/pstack-audit.md)

[融合效果评估与记录表](docs/evaluation.md) · [新会话验收场景](tests/scenarios.md)

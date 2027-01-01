# Better Harness 对 DeliveryKit 的启发

2027-01-01 · DeliveryKit `1187d72` · [Qoder 使用说明](https://docs.qoder.com/zh/qoder/better-harness) · [开源快照 c6240a8](https://github.com/QoderAI/better-harness/blob/c6240a808923630db9d6397ced789eab509f0f66/.qoder-plugin/plugin.json) · [MIT](https://github.com/QoderAI/better-harness/blob/c6240a808923630db9d6397ced789eab509f0f66/LICENSE)

**建议在现有复盘中试验项目工程体检和三类证据交叉核实。** 先用 DeliveryKit 自身验证增量价值。保留两个默认技能、按需取证和现有授权边界，暂不增加运行时上游。另见[同类开源项目比较](harness-projects-2027-01-01.md)。

本次静态检查 GitHub 源码包。插件清单标为 0.7.0-alpha2，市场版本是否一致未核实。官方文档提到 init，所查快照的顶层 skills 目录包含 better-harness 和 intent-correlation-analysis，不能据此推断市场功能。未安装插件、读取个人会话或测量提效。

## 从一次漏检追溯原因

[主技能](https://github.com/QoderAI/better-harness/blob/c6240a808923630db9d6397ced789eab509f0f66/skills/better-harness/SKILL.md)先限定项目、宿主、权限和观察窗口，再分开检查会话、项目和 Agent 配置。[采集实现](https://github.com/QoderAI/better-harness/blob/c6240a808923630db9d6397ced789eab509f0f66/scripts/harness-analysis/evidence-bundle/index.mjs)区分可用、部分可用和不可用，采集失败保留来源。资产数量用于定位检查方向，数量本身无法证明质量。可借鉴分开取证的方式，按风险决定是否分工，无需每次固定三个审查员。

以“生成代码后没有扫描”为例，以下为推演。先查[生成后检查约定](../../../docs/guides/local-complexity.md#生成后检查)，分清项目要求与个人偏好。

| 证据 | 核实问题 | 容易误判的地方 |
|---|---|---|
| 会话行为 | 在获准查看的范围内，有执行结果、跳过说明或失败回执吗？ | 日志不完整时，没看到不等于没运行 |
| 项目工程 | 该变更适用哪些必需检查，有可用的验证入口吗？ | 有工具配置不代表交付时强制执行 |
| Agent 配置 | 当时的宿主是否加载规则，个人检查是否开启，本次是否跳过？ | 当前设置不能证明历史设置 |

若项目无要求且个人开关关闭，正常跳过，无需新增规则。若项目强制检查，个人开关不能豁免。若工具启动失败，先定位环境。若检查已运行却漏掉错误，查测试能否区分错误与合法行为。证据缺失时明确缺哪一项，不自动扩大日志访问范围。

## 项目体检可以补什么

[项目检查方法](https://github.com/QoderAI/better-harness/blob/c6240a808923630db9d6397ced789eab509f0f66/skills/better-harness/references/project-harness.md)提供五个维度。[现有诊断工具](../../../tools/doctor.py)侧重安装、依赖和锁定对象，[审核验证](../../../skills/delivery-mode/playbooks/verification-selection.md)围绕具体改动选择命令。建议试验在接手项目或反复返工时，沿一条真实交付路径查下列问题。

| 维度 | 可核实的问题 |
|---|---|
| 上下文 | 能否从任务入口找到模块边界、业务约束和维护位置？ |
| 环境 | 能否找到版本要求、启动、隔离、重置和失败诊断方法？ |
| 快速反馈 | 改一个模块后，能否找到覆盖该风险的最小检查？ |
| 质量门禁 | 哪些是书面建议，哪些有自动检查，哪些实际阻止错误交付？ |
| 变更安全 | 谁能批准共享操作，如何验收、定位副作用和恢复？ |

**本仓样例。** [发布说明](../../README.md)要求先跑检查再打包。[打包脚本](../../scripts/package.py)检查文件和链接，允许直接创建归档，未核对测试回执。因此可证有发布约定和打包入口，单看归档无法证明该版本通过测试。外部发布流程是否另行拦截未证。先找同一候选的测试结果，无需仅凭这一点给打包脚本增加强制测试。

## 建议顺序与验收

| 顺序 | 在哪里尝试 | 如何判断值得保留 |
|---|---|---|
| P0 | [复盘](../../../skills/automate-delivery/SKILL.md)按需做项目体检，分开记录三类证据 | 与原流程盲比，能识别上述发布证据边界，并正确区分正常跳过、环境失败和真实遗漏 |
| P1 | [重复工作发现](https://github.com/QoderAI/better-harness/blob/c6240a808923630db9d6397ced789eab509f0f66/skills/better-harness/references/session-repeated-workflows.md)也看多次正确但费时的操作 | 以重复定位模块命令为例，先排除正常复验和授权确认，再看后续同类任务是否少了人工介入 |
| P1 | [采纳建议](https://github.com/QoderAI/better-harness/blob/c6240a808923630db9d6397ced789eab509f0f66/skills/better-harness/references/finding-bound-fix.md)时将编号与来源、项目、版本和目标关联 | 两份报告均有候选 1 或问题已修复时不会误改。[实施流程](../../../skills/delivery-mode/playbooks/implement.md)已有基线复核，先用现有交接承载 |
| P2 | 参考[组件差异](https://github.com/QoderAI/better-harness/blob/c6240a808923630db9d6397ced789eab509f0f66/scripts/harness-component-snapshot/diff.mjs)和[实验比较设计](https://github.com/QoderAI/better-harness/blob/c6240a808923630db9d6397ced789eab509f0f66/docs/adrs/harness-checkpoint-experiment-compare.md)，减少[配对回放](../../../docs/reference/evaluation.md)的准备成本 | 检查误报、漏报、越权和验证遗漏，再比较人工投入。多项同时变化时不拆分归因 |

首轮只在对话中报告发现、证据缺口和最小建议。若现有 audit、复盘和审核已经得到相同结论，直接复用。若要试验 `$automate-delivery project`，先用自然语言复盘验证需求，该短命令尚未实现。暂缓综合评分、默认生成报告、全局会话扫描和独立实验平台。

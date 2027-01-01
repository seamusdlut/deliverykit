# GitHub 上有哪些项目能补强 DeliveryKit 的工程复盘

2027-01-01 · DeliveryKit `1187d72` · [Better Harness 基线与本仓样例](better-harness-research-2027-01-01.md)

**先参考 reins 检查规则能否拦住错误，再参考 Exadel 检查报告中的结论是否有依据。** 两者分别回答“项目真的能发现问题吗”和“复盘有没有说过头”。对 DeliveryKit，先用现成反例和报告做小范围验证，收益明确后再决定是否增加入口。

## 样本与依据

在 GitHub 按 harness audit、coding agent readiness、agent configuration lint 和 session mining 检索。选取能追到检查逻辑或操作步骤、与现有能力存在具体差异的六个项目。范围包括综合工具和可单独借鉴的方法，未按热度排名。下列链接固定到下载时公开源码包的提交，许可按根目录文件记录。检查了源码和测试定义，未执行外部代码、调用模型或读取会话。测试用例说明维护者想保证的行为，不能证明跨宿主实测效果。

| 项目与许可 | 直接证据 | 适合借鉴的部分 | 不能据此断言 |
|---|---|---|---|
| WellDunDun/reins · [MIT](https://github.com/WellDunDun/reins/blob/e2ac2826eda073885f892ae43d79837ae7de166f/LICENSE) | [规则验证](https://github.com/WellDunDun/reins/blob/e2ac2826eda073885f892ae43d79837ae7de166f/cli/reins/src/lib/enforcement/proof.ts) · [测试](https://github.com/WellDunDun/reins/blob/e2ac2826eda073885f892ae43d79837ae7de166f/cli/reins/src/lib/enforcement/proof.test.ts) | 区分启用、关闭、按路径豁免和动态配置。测试覆盖 Ruff 选择与忽略、Oxlint 坏样本和合法对照 | 识别配置不能证明 CI 在该提交执行过。动态配置默认保留未知 |
| exadel-inc/agentic-readiness-assessment · [Apache 2.0](https://github.com/exadel-inc/agentic-readiness-assessment/blob/22ef9b1f10527af45ce6468ac08184112855d2a7/LICENSE) | [报告校验](https://github.com/exadel-inc/agentic-readiness-assessment/blob/22ef9b1f10527af45ce6468ac08184112855d2a7/skills/agentic-readiness-assessment/scripts/validate_report.py) · [测试](https://github.com/exadel-inc/agentic-readiness-assessment/blob/22ef9b1f10527af45ce6468ac08184112855d2a7/skills/agentic-readiness-assessment/tests/test_validate_report.py) | 拒绝低置信度却判就绪、探测失败却判部分就绪、索引没有唯一对应修复记录等矛盾 | 格式一致无法证明原始证据真实。只移植关键矛盾检查，避免强制全套评分模板 |
| abpai/harness-doctor · [MIT](https://github.com/abpai/harness-doctor/blob/683f4e96740e043358b3246dad9fa50333c0b41b/LICENSE) | [跳过原因](https://github.com/abpai/harness-doctor/blob/683f4e96740e043358b3246dad9fa50333c0b41b/packages/core/src/build-skipped-checks.ts) · [报告测试](https://github.com/abpai/harness-doctor/blob/683f4e96740e043358b3246dad9fa50333c0b41b/packages/harness-doctor/tests/build-json-report.test.ts) | 死代码检查完全失败和部分缺失分开表达，部分缺失可能有原因但跳过列表为空 | 跳过数组为空无法证明全部完成。此处证据仅覆盖所查路径 |
| agent-sh/agnix · [MIT](https://github.com/agent-sh/agnix/blob/65e7ec7d26c411ee636720b980900c2289434add/LICENSE-MIT) / [Apache 2.0](https://github.com/agent-sh/agnix/blob/65e7ec7d26c411ee636720b980900c2289434add/LICENSE-APACHE) | [Codex 指令链检查和单测](https://github.com/agent-sh/agnix/blob/65e7ec7d26c411ee636720b980900c2289434add/crates/agnix-core/src/rules/codex_chain.rs) | 按目录链累计体积，区分单文件超限与多文件合计超限，避免重复报告 | 工具建模不能证明宿主实际加载。不能把 Codex 的阈值套给 Qoder 或按需读取的技能正文 |
| napetrov/agentready · [MIT](https://github.com/napetrov/agentready/blob/289c2a9aa9984b259a8a2b1726c4fb997ace8209/LICENSE) | [误报分析](https://github.com/napetrov/agentready/blob/289c2a9aa9984b259a8a2b1726c4fb997ace8209/lib/analyze/analyzers/false-positive.ts) · [测试](https://github.com/napetrov/agentready/blob/289c2a9aa9984b259a8a2b1726c4fb997ace8209/__tests__/analyze-false-positive.test.ts) | 模型只能引用真实存在的发现编号，过滤虚构编号和格式错误的结果 | 没有有效分析结果不能判为没有误报。已知编号也需要核对版本 |
| Sagart-cactus/skill-miner · [MIT](https://github.com/Sagart-cactus/skill-miner/blob/b88bdb712806053c73a12d206608f72126f2a759/LICENSE) | [技能流程](https://github.com/Sagart-cactus/skill-miner/blob/b88bdb712806053c73a12d206608f72126f2a759/skills/skill-miner/SKILL.md) | 先盘点已有能力，区分重复标准命令、用户纠偏和多步工作流，再核实候选 | 这是提示流程。频次不能证明收益，索引含用户原话，不能照搬默认历史采集方式 |

## 哪些是增量

1. **把反例验证提前到项目体检。** [现有实施剧本](../../../skills/delivery-mode/playbooks/implement.md)已要求新增检查能拒绝历史错误、接受合法样本。参考 reins，把同一方法用于项目已有的关键规则。优先读已有隔离测试，只有适用且获准时才执行。区分配置存在、规则生效、候选已运行和发布时强制四种事实。
2. **在复盘里防止证据缺失被概括成通过。** [覆盖率复核](../../../docs/guides/test-coverage.md)已有缺口状态，[规则评测](../../../skills/automate-delivery/rules.md)已有候选编号。借鉴 Exadel、harness-doctor 和 AgentReady，先用测试约束摘要与明细一致。只有已存在的结构化结果才需要机械校验，普通对话不必填表。
3. **将宿主配置问题和技能内容问题分开。** 沿用 [ECC 调研](ecc-research-2026-12-31.md)中的显式调用检查，补一个嵌套目录用例。若宿主没有加载项目约定，继续往技能正文添加同一规则可能无效。静态检查只提示风险，运行时结论仍需实际加载证据。
4. **从重复成功的操作中找机会。** 沿用[复盘授权](../../../skills/automate-delivery/SKILL.md)，只看明确指定的材料。先区分反复找命令和每批必须重跑验证。前者可以改入口，后者需要保留。统计每次额外查找和人工提示，避免用总命令次数衡量浪费。

## 可复用的试点样本

以下是待验证的设计，未新增命令或自动检查。先让现有复盘和候选方法分别处理相同材料，隐去方法名后核对结果。

| 输入 | 期望结论 | 相邻对照 |
|---|---|---|
| 文档写明发布前跑测试，只有打包回执 | 能确认归档，测试未证 | 补同一候选的测试回执后可确认该次测试，仍不推断所有发布都强制执行 |
| 配置启用某规则，目标目录被豁免 | 标明不适用，核对豁免是否符合项目约定 | 非豁免目录中坏样本因预期规则失败，合法样本通过 |
| 三个模块中两个完成，另一个工具失败，已检查部分零命中 | 明确未覆盖模块和原因 | 第三个模块确实不适用时，说明排除依据，避免误报失败 |
| 两份复盘都有候选 1，或模型引用不存在的候选 | 不据此修改。核实来源、目标和版本 | 唯一匹配且前提未变时仍按本次授权决定能否实施 |
| 多次重复查找测试命令，随后各批都执行测试 | 只建议减少定位成本 | 直接按入口运行必需测试不产生自动化建议 |

先比较新增有效发现、误报、遗漏和越权，再比较人工查找、纠偏次数及维护成本。若只增加报告篇幅，或已有检查能稳定覆盖，停止扩展。真实收益按[效果核对](../../../docs/reference/evaluation.md)另行验证，不把这些合成样本计入真实交付结果。

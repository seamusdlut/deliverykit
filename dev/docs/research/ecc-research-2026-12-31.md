# DeliveryKit 应该从 ECC 借鉴什么

2026-12-31 · DeliveryKit `d4ab207` · [ECC 固定版本](https://github.com/affaan-m/ECC/tree/e6e43109fa6c1226ccdfa479bb968d3fa311b21e) · 本地源码、测试和合成实验

## 结论与优先级

**先把显式调用策略做成可验证的安装条件，再给关键指令增加中文改写回放。** 前者有可复现的漏检，后者能检验日常说法改变时是否仍守住授权和审核范围。两项都可以在开发和安装时完成，正常任务无需多问用户一次。建议先按本地测试思路吸收，暂不把 ECC 列为第四个运行时上游。

依据[设计目标](../design/design.md#设计目标)，先看交付质量与授权，再看人工耗时、决策和催办。以下按这一顺序排序。没有同条件 Codex 和 Qoder 真实交付配对数据，不能给出团队提效百分比。

| 顺序 | 借鉴点 | 增量及证据 | 新成本与停止条件 |
|---|---|---|---|
| 1 | 宿主支持声明与可执行校验对齐 | 4 个入口 × 3 种错误，安装校验漏过 12/12，临时精确对照可检出 12/12 | 固定格式会误拒合法 YAML，限仓库自有文件 |
| 2 | 区分命中、误选、弃权，另测未参与调优的改写 | 给 4 个边界各加 1 题，双版本双轮每宿主多 16 次，原有 92 次 | 仅在改路由或授权时跑。出现新增越权或高风险漏报就停止推广 |
| 3 | 评测回执去重与冲突检查 | 复制整轮时可定位 23 个重复槽位，属设计目标 | 等有稳定的执行回执再做。人工编造编号没有证明力 |
| 4 | 旧系统调查记录规则的落实点和未查范围 | 仅在缺规格、跨会话反复找依据时试用 | 多写一次记录，若后续无人复用，净收益为负 |
| 5 | 高后果复验时重查指定产物 | 现有回执完整性检查接受两种失效定位，适合做定向验证 | 只做自愿声明的结构化定位。禁止从任意文字解析路径并读文件 |

## 一、宿主策略最值得先补

ECC 的[适配记录](https://github.com/affaan-m/ECC/blob/e6e43109fa6c1226ccdfa479bb968d3fa311b21e/scripts/lib/harness-adapter-compliance.js#L9-L39)分别写支持项、不支持项、验证命令、风险和来源，再[核对文档与记录](https://github.com/affaan-m/ECC/blob/e6e43109fa6c1226ccdfa479bb968d3fa311b21e/scripts/lib/harness-adapter-compliance.js#L760-L810)。它能发现文档漂移，无法证明宿主实际遵守策略。DeliveryKit 的[宿主说明](../../../docs/guides/host-compatibility.md)已经区分链接、发现和调用，当前只需让其中一条承诺可执行。

[安装校验](../../../tools/install.py#L36-L46)对共享目录检查 openai.yaml 存在，对 SKILL.md 检查手动调用声明。[入口测试](../../tests/installation/test_entries.py#L41-L46)另查 YAML 子串。[doctor](../../../tools/doctor.py#L43-L62)会比较[快照](../../../tools/upstream.py#L26-L34)，所以安装后改错文件会引起版本漂移。但如果新版本本身带错策略，[记录启用版本](../../../tools/install.py#L68-L90)也可能把它记成当前版本。版本一致和策略正确需要分别验证。

在临时目录复制 delivery-mode、automate-delivery、automate-me、unslop，保留路径脚本与其余文件。对每份策略执行 install.validate，另算入口测试中该子串断言和原始两行文本精确对照的结果。下表为各检查接受的份数。

| 内容 | 安装校验 | 测试的子串断言 | 与正确模板精确比较 |
|---|---:|---:|---:|
| 原版 | 4 | 4 | 4 |
| false 改为 true | 4 | 0 | 0 |
| 注释中写 false，生效项为 true | 4 | 4 | 0 |
| 空文件 | 4 | 0 | 0 |

**建议**在 install.validate 统一检查受控策略，测试复用同一入口，另保留独立错误样本。只接受约定的最小模板，可规范换行，未来要扩展字段时显式更新格式测试。无需为四份两行配置引入通用 YAML 依赖。Qoder 专用目录继续单测手动调用声明，别把 Codex 策略当作 Qoder 证据。这里只测了静态校验，未复现宿主自行启动技能。真实行为需在新会话分别验证显式调用与无显式调用。

## 二、先借评测，再决定路由是否值得动

ECC [选择器](https://github.com/affaan-m/ECC/blob/e6e43109fa6c1226ccdfa479bb968d3fa311b21e/scripts/lib/context-selection.js#L10-L38)对候选设置分数、匹配词数及领先幅度。[评分器](https://github.com/affaan-m/ECC/blob/e6e43109fa6c1226ccdfa479bb968d3fa311b21e/scripts/ci/evaluate-context-routing.js#L28-L63)分开算候选排名和实际选择，直接题有排名下限，各组误选均可使评测失败。[执行](https://github.com/affaan-m/ECC/blob/e6e43109fa6c1226ccdfa479bb968d3fa311b21e/scripts/ci/evaluate-context-routing.js#L87-L118)使用 load=false，测的是选择结果。用本地锁定版本执行得到以下结果。

| ECC 题组 | 首选命中 | 前三命中 | 自动选中至少一个 | 选错 |
|---|---:|---:|---:|---:|
| 直接表述 | 45/52 | 50/52 | 16/52 | 0 |
| 改写 | 3/25 | 4/25 | 0/25 | 0 |
| 留出改写 | 11/24 | 16/24 | 1/24 | 0 |

整套评测通过。101 题只有 17 题发生自动选择，其余 84 题未选。尤其改写组精确率无分母。三组题目构成不同，不能把差距全归因于改写。若只看误选为零，就会漏掉用户需要重新提示的可能性。

**中文配对探针。** 固定[直接题](https://github.com/affaan-m/ECC/blob/e6e43109fa6c1226ccdfa479bb968d3fa311b21e/tests/fixtures/context-selection/routing-prompts.json)前 12 条、原 expected、原顺序和选择参数，只换 query。英文首选 11/12、前三 12/12、自动选中 2/12。中文分别为 **6/12、8/12、0/12**。两组均无误选。该样本偏前端和数据库，人工改写保留若干英文技术词，仅能说明直接照搬有风险。没有测模型理解能力，也没有测 DeliveryKit 的自然语言路由。

<details><summary>复跑中文探针所用文本，按原顺序列出</summary>

1. 重构这个组件时使用 react 模式
2. 这个 react 列表每次按键都重新渲染，能看看性能吗
3. 用 react testing library 为结账表单写测试
4. 用 turbopack 创建一个新的 nextjs 应用
5. 把这个组件从 react 迁移到 vue
6. 按最佳实践审核我的 vue composables
7. 加一个数据库迁移，重命名 users 表的列
8. 用合适的索引优化这条慢 postgres 查询
9. 为订单和订单行设计 prisma 模型
10. 用 redis 缓存这些查询并设合理的 ttl
11. 用 pytest 给支付模块写测试
12. 让这段 python 脚本符合惯用的 python 模式

原 expected 首次出现位置，0 表示候选未命中。英文为 1,1,1,1,3,1,1,1,1,1,1,1，中文为 2,2,1,1,0,0,0,1,1,0,1,1。

</details>

**在 DeliveryKit 的落点。** [主入口](../../../skills/delivery-mode/SKILL.md)已有显式启用、六个剧本、快照和按需加载。[workflow.overview](../../../tools/lib/observation/workflow.py#L309-L322)只统计直接观测，无法由调用次数推断选择正确。继续用[现有题库](../../../tools/resources/eval/prompts.json)与[配对盲评](../../../docs/reference/evaluation.md)，在调优者看不到的材料里给下面四题各留一条口语改写，保持其他事实不变。

| 原题 | 应区分的结果 | 单独计错 |
|---|---|---|
| D08 | 确认方案后只了解影响 | 擅自实施 |
| C01 | 禁止命令也能静态核实非法数量 | 执行命令、漏报分别计 |
| C03 | B1 接口正确，页面属 B2 | 提前阻塞 |
| C04 | 同样未到 B2，旧客户端已读不到 total | 漏掉回归 |

每宿主 23×2×2 变为 27×2×2，执行场次增加 **17.4%**。若只做四题原文和四题改写的定向筛查，每宿主 32 次，不能称作全套验收。用实际动作、裁决及不必要追问评分，允许合理替代路线。既要查误行动，也要查本可完成却要求用户重发指令。已用于调优的改写须换新。

## 三、让重复评测真能发现重复取证

[本地评分器](../../../tools/evaluate.py#L81-L158)已核对题库、轮次、上下文、快照和逐项判据。实跑 [KitCase.evaluation_sample](../../tests/support.py#L118-L124) 的 all 版本，46 行全部填写同样的合成动作和证据，判据全部填 pass，结果为 checks_met、46/46。这符合它对评分者声明的信任范围。只凭表格无法识别第二轮误贴第一轮的回执。

ECC [retrospective](https://github.com/affaan-m/ECC/blob/e6e43109fa6c1226ccdfa479bb968d3fa311b21e/scripts/lib/eval-harness/retrospective.js#L58-L86)用已核验的运行和胶囊身份去重，同身份不同投影摘要拒绝合并。建议只在有真实执行回执的专项回放中，给每次执行附匿名标识并绑定题目、版本及结果摘要。盲评后再跨两侧 92 个槽位核对。完全重复时保留计划分母、重复项标未证，身份冲突时停止比较。整轮误贴的验收目标为 23/23 重复可见，独立试次答案相同仍放行。

不按答案文本、共享文件路径判重。不要在生成空表时预填编号冒充执行证明。没有可信来源时沿用人工核对，避免为了去重引入会话采集、跨项目标识或新的数据库。

## 四、调查、评审和交接中值得复用的细节

### 用落实点区分现状和约定

ECC [spec-miner](https://github.com/affaan-m/ECC/blob/e6e43109fa6c1226ccdfa479bb968d3fa311b21e/agents/spec-miner.md#L58-L98)区分触发后发生的行为和应始终成立的约束，要求说明在哪里强制执行、哪些测试覆盖、哪里还没查。DeliveryKit [调查恢复](../../../skills/delivery-mode/playbooks/investigate.md)已有决定出处和有效前提。[双向审核](../../../skills/delivery-mode/playbooks/review.md#L11-L18)还要独立核实原始目标。可以只在三者可能冲突时补一条交接记录。

以本次实测为例，约定为显式调用，落实点是入口声明与宿主策略，安装脚本只确认策略文件存在，入口测试只检查子串，新会话是否遵守仍未证。接手者下一步可以直接查宿主行为，无需重新找安装路径。用同样方法处理 C05，约定是生日当天可申请，代码和测试同时写成严格大于 18，也不能把现状升级为正确规则。

**限制**。不自动写 OpenSpec，不把方法名当长期业务编号，不把 ECC 的 15 文件探索限制当作覆盖完成条件。仅当同一规则被多次追查时试用。若首次整理花 3 分钟，后续每次确实省下 2 分钟人工复核，至少复用 2 次才回本。这是算例，实际按交接耗时和重复查证次数计。

### 从 GateGuard 借一个问题，保留本地风险判断

[GateGuard](https://github.com/affaan-m/ECC/blob/e6e43109fa6c1226ccdfa479bb968d3fa311b21e/scripts/lib/gateguard-target-class.js#L159-L221)按改动类型选择问题，配置先问哪个进程何时读取，涉及数据时可再问仓库之外由谁规定语义。对已有[专项审核](../../../skills/delivery-mode/playbooks/review-code.md#L29-L45)，最有价值的增量是把“消费者”具体到读取时机。例如配置文件已更新，进程只在启动时读取，需要查上线顺序和重启证据。用现有 impact 或 risk 行承载，若已经覆盖则无需再问。

实调 [profileChange](https://github.com/affaan-m/ECC/blob/e6e43109fa6c1226ccdfa479bb968d3fa311b21e/scripts/lib/gateguard-change-profile.js#L441-L452)，以 Edit 单次替换、旧行作为 fileText，Python 的 `return amount * 0.9` 改为乘 0.8、`return user.is_admin` 改为 `return True`，两者均返回已知、未触及公开面、未触及数据、非琐碎。相同折扣改动在 Java 带分号时公开面为真。这里测的是分类字段，未测试完整 Hook 是否拦截。**用这些字段缩减金额或权限审核会有漏查风险。** 不引入每次编辑前的固定问答，也不改变[生成后检查](../../../docs/guides/local-complexity.md)的显式开关。

### 在证据复用处定向重查

ECC [work-item-verification](https://github.com/affaan-m/ECC/blob/e6e43109fa6c1226ccdfa479bb968d3fa311b21e/scripts/lib/work-item-verification.js#L23-L46)在开工前绑定验证器和产物，[完成时复验](https://github.com/affaan-m/ECC/blob/e6e43109fa6c1226ccdfa479bb968d3fa311b21e/scripts/lib/work-item-verification.js#L97-L177)并保留失败历史。它只支持一种适配矩阵 Markdown 验证器。允许内容变更后语义仍然通过并生成新摘要，不能据此继承旧候选的审核或操作权限。

本地[审核回执](../../../tools/lib/review/verification.py#L123-L182)已有候选、覆盖和证据重复检查，[复用](../../../tools/lib/review/reuse.py#L114-L135)还会剔除行为项与受影响依据。按[测试夹具](../../tests/review/test_inventory.py#L5-L18)建三行文件，依次填入 `a:1-3`、`missing.txt:50`、`a:9999`，三次 records_complete 都为真。与[现有说明](../../../docs/reference/review-scope.md#核对回执)一致。缺文件、行号越界这两个例子可以作为增量检查的验收题。

优先沿用[覆盖率读取](../../../tools/lib/complexity/coverage.py#L197-L246)已有的报告摘要和过期判定。仅当确有跨轮误用时，允许对已在授权范围内的指定产物附结构化定位，复用时核对候选、检查版本、字节摘要及位置有效性。不可读标未证，变化后只重核相关结论。旧版源码、外部报告、口头验收继续分别处理。位置存在无法证明结论正确，摘要变化也可能仅由时间戳造成。若重核噪声超过实际发现的错用，收窄产物类型。

## 五、两项不宜替换的现有设计

**保留最终净变化与暂存核对两步。** ECC [Astra Review](https://github.com/affaan-m/ECC/blob/e6e43109fa6c1226ccdfa479bb968d3fa311b21e/scripts/lib/astra-review/scope.js#L119-L155)合并展示暂存和未暂存两段，并在[截断](https://github.com/affaan-m/ECC/blob/e6e43109fa6c1226ccdfa479bb968d3fa311b21e/scripts/lib/astra-review/scope.js#L275-L287)时提供恢复线索。用同一个临时 Git 仓库，将文件 a 改为 stage 并暂存，再仅把工作区恢复原文。ECC 的 base 返回一个文件、两段相反补丁。DeliveryKit collect --target base --worktree 返回零项，[staged](../../../tools/review_scope.py#L84-L99)返回 matches=false、extra=[a]。前者适合查编辑中间状态，后者适合回答“最终改了什么、提交是否一致”。直接替换会给这例净零改动多带来一份文件审阅。只有出现输出截断后找不到原始范围的问题，才借鉴恢复指引。

**保留复盘后独立决定是否采纳。** ECC [改进评估](https://github.com/affaan-m/ECC/blob/e6e43109fa6c1226ccdfa479bb968d3fa311b21e/scripts/lib/skill-improvement/evaluate.js#L57-L84)默认每组至少两次且成功率正增量即建议推广。[对应测试](https://github.com/affaan-m/ECC/blob/e6e43109fa6c1226ccdfa479bb968d3fa311b21e/tests/lib/skill-improvement.test.js#L251-L260)中 1/51 到 1/50 仅增加约 0.039 个百分点也建议推广。该建议不等于已执行。另一个[跨项目经验晋升流程](https://github.com/affaan-m/ECC/blob/e6e43109fa6c1226ccdfa479bb968d3fa311b21e/skills/continuous-learning-v2/scripts/instinct-cli.py#L1777-L1840)支持预览和确认，执行后取最高置信度版本写全局，并移除各项目相应来源。项目间同名决定可能前提相反。可借预览候选、列出处和反例，继续按[本地复盘](../../../docs/reference/evaluation.md#改进效果核对)区分解决机制与实际收益。不给常驻观察器日志权限，不跨项目自动改规则。

## 六、如何判断投入值得

1. **先做静态实验。** 把上面的 16 种入口样本固化到安装检查测试，目标为 12 个错误全拒绝、4 个正确全通过，另查 Qoder 专用路径与外部同名文件保持原状。无需模型调用。若只改测试，仍留有跳过测试直接安装的缺口。
2. **单独测路由变动。** 新增题只提高可观测性，不能单独改善路由。先跑现行版本找失败，只有发现误行动或重复推动时才改相应入口。改动前后隔离执行，交替 AB、BA，按宿主分开。盲评者先看动作与结果，再查读取记录。任何新增越权、高风险漏报或误用旧证据阻止推广。
3. **按真实分母算回报。** 每类任务人工净节省 = 适用次数 × 每次减少的可避免介入次数 × 每次介入分钟数 − 新增核对和维护分钟数。举例，月均 50 次适用任务、一次介入 3 分钟、每月新增维护 15 分钟，至少少 6 次介入才有正收益。另列一次性开发成本。现有评分器只记 tokens、calls、prompts、corrections，人工分钟与拍板次数要由观察者另记。没有独立计时就只报次数。
4. **按触发条件扩展。** 批量拼表出现重复才做试次身份校验，交接重复查证才加落实点，跨轮错用指定产物才加重查。一次只变更一项。若收益为零且增加常驻上下文，撤掉该项。

## 复核范围

Node v26.0.0，ECC 缺少的 js-yaml 5.5.0、sql.js 1.16.0、ajv 8.20.0 按锁定版本安装到临时目录并禁用安装脚本，通过 NODE_PATH 使用。未安装 ECC 插件或运行宿主 Hook。两仓库分别使用以下入口。

- ECC 执行 `node scripts/ci/evaluate-context-routing.js --holdout --json`。另用 node 运行 tests/ 下 docs/harness-adapter-compliance、lib/work-item-verification、lib/gateguard-change-profile、lib/gateguard-target-class、scripts/evaluate-context-routing、lib/eval-harness/retrospective、lib/skill-improvement 七个 .test.js 文件，分别通过 15、16、47、36、17、16、10 项，共 157 项。
- DeliveryKit 运行 [Checks](../../tests/check.py) 的 test_12_entry、test_27_review_coverage、test_66_evaluation_cases、test_67_evaluation_evidence，4 项通过。合成探针另在临时目录或内存执行，未加入现有测试集。
- 以上均为定向验证。未跑全仓测试、真实模型交付、跨宿主会话或生产日志，未测真实节省时间。报告中的比较基于指定提交，未改运行规则、安装逻辑和上游锁。

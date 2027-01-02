# 宿主适配与验证边界

| 运行工具 | 链接目录 | 手动调用 | 当前证据 |
|---|---|---|---|
| Codex CLI 与 IDE | ~/.agents/skills | $delivery-mode、$automate-delivery | 按[官方说明](https://learn.chatgpt.com/docs/build-skills)配置 agents/openai.yaml，离线检查已覆盖文件与链接，新会话行为待验 |
| Qoder CLI | ~/.qoder/skills，或已验证的共享目录 | /delivery-mode、/automate-delivery | 隔离 HOME 中 skills list 同时识别两个交付入口和 pstack 的 automate-me。实际调用与 IDE 发现待验证 |
| 其他宿主 | 手动指定真实 SKILL.md | 依工具能力决定 | generic 只提供降级说明，尚未提供自动安装和原生日志解析 |

[Qoder CLI 技能说明](https://docs.qoder.com/cli/Skills)记录了专用目录、手动调用声明与状态覆盖。两个入口同时保留 disable-model-invocation 和 Codex 的显式调用策略。不凭列表里的 Enabled 判断已验证隐式调用行为。优先只装 shared，Qoder 看不到时再装专用入口。

宿主识别取决于此次实际运行工具，不能靠机器安装了哪些 CLI 推断。入口定位从真实 SKILL.md 出发，业务路径从用户工作区出发。更换宿主后重新读取项目约束和操作权限。同一业务决定只有来源和适用条件仍有效时才继承。自审不能替代要求独立复核的任务。

## 复盘的兼容范围

[Codex CLI](https://learn.chatgpt.com/docs/non-interactive-mode) 和 [Qoder CLI](https://docs.qoder.com/cli/run-in-scripts) 都有流式输出。以下适配仍属实验性。Qoder CLI 原生主日志已用一份获准的 1.2.2-hotfix.2 样本核对，回归测试仅使用合成数据。

两个入口可从普通文件或 `.jsonl.zst` 读取。压缩输入通过本机 zstd 流式解码，不另存解压文件。缺解码器、解码失败或归属冲突时排除整份。跨会话统计把拒收原因汇总到 `rejection_reasons`，路径缺失无法证明历史归属。默认只接受当前工程。额外传入的 `--worktree` 必须仍已登记、存在且与当前工程共用 Git 仓库。其他嵌套仓库仍拒收。

`signals.py --discover` 只在用户明确授权后使用。Codex 只读查询 `~/.codex/state_5.sqlite` 的 threads，按项目目录和窗口筛选，排除已标记的子会话，在 sessions 和 archived_sessions 下定位索引记录及对应压缩文件。Qoder 仅检查 `~/.qoder/projects` 对应工程目录的顶层主日志，按修改时间排除早于窗口的候选。两者均重新核实日志归属和事件时间。索引、文件修改时间或宿主布局变化可能导致漏选，空结果不能证明没有会话。不会扫描其他目录或回退到全局历史。发现模式仅供统计，分析短句仍需另行授权并提供明确的文件列表。

- Codex 使用 session_meta 头，CLI 也可使用采集时可信包装的 deliverykit.capture 头。后者 payload 有 id、绝对 cwd，可显式标 host 为 codex。裸 CLI 数据缺项目归属则拒绝。
- Qoder IDE 按[官方 Transcript 说明](https://docs.qoder.com/extensions/hooks)识别 session_meta、sessionId、data.meta_type=session_info。使用已确认的 transcript_path，不从目录名推断项目。头部无 cwd 时须有可核实的首条事件，每条记录都要求同一 sessionId 和项目内 cwd。缺少必要字段、身份冲突或混合会话时整份拒绝。无需安装 Hook。
- Qoder CLI 流式记录接受含 session_id 与绝对 cwd 的 system/init，或可信封装且 payload.host 为 qoder 的 capture。只映射结构匹配的 user、assistant 工具调用、结果与结束状态。其他版本格式不猜测。
- Qoder CLI 原生主日志取用户指定的 `~/.qoder/projects/<项目>/<会话>.jsonl`。首行须为 `workspace-directories`。逐次检查 directories 全部归属当前项目，逐行核对 sessionId。仅 file-history-snapshot 可缺 sessionId，其 messageId 必须唯一匹配本文件中已验证主消息的 uuid，允许快照先出现。快照不计事件，显式归属冲突仍拒绝。消息须有项目内 cwd、entrypoint=cli、isSidechain=false。混入其他项目、会话或子会话时整份拒绝。路径名不能代替归属证据。
- 统一层按宿主和会话 ID 去重。通过归属检查的多份记录按行比较，完全一致只计一次，前缀一致取最长版本。若内容分叉，整组排除并增加 conflicts。duplicate 记录重复份数。只有带时区时间戳的用户输入可以提供跨天信号。缺少调用结果不推断成功。跨宿主比较须先确认输入、采集覆盖和指标口径一致，无法比较的字段留空。
- 启用时间仅表示当前链接和规则快照在本机记录过，不能证明使用了该版本。跨目录选择较晚匹配时间，避免把新机器未启用时的历史当作效果证据。

### Codex 会话统计

已用一份指定的 Codex 会话核对 `event_msg.item_completed`。UserMessage 只取文本块和显式技能选择。技能的 `status=selected` 只说明用户选中了它。模型收到的上下文和压缩摘要不计作用户输入。

UserMessage、CommandExecution 和 FileChange 按条目 ID 去重，短句统计沿用相同口径。一个变更事件可含多个文件。旧版命令工具参数中的 `workdir`、`cwd` 和命令完成事件里的本地 `file://` 工作目录也须通过项目归属校验。明确给出目录时须能定位到项目内的绝对路径。外层 `exec` 只负责转发，不重复计为操作。没有子事件时无法还原其中的命令。

命令完成事件同时提供调用和结果时，event 与 result 相同。多行脚本只接受末尾直接调用审核脚本或能核对参数转发的简单辅助函数，须同时有对应格式的 JSON 输出、候选和快照。不会执行脚本或从输入材料提取回执。

### Qoder CLI 原生统计

只将 origin.kind=human、humanInput.mode=prompt 的用户文本消息计为输入，取 humanInput.text。跳过运行配置、工作区声明、活动节点、末次提示缓存和附件。思考块和普通回复正文不计缺口。时间接受带时区的 ISO 字符串和 13 位 Unix 毫秒。窗口内的 events 统计保留的事件，和日志行数可以不同。

WebSearch、WebFetch、Bash 分别计入 web_searches、web_fetches、shell_calls。按调用 ID 配对，activity.results 统计配对回执，unknown_results 表示有回执但无法确定成败，pending 表示没有收到回执。明确的 is_error=true 计失败。单条回执的 toolUseResult 还可识别 HTTP 4xx/5xx、非零退出码、中断、信号终止或进程未启动。错误只计一次。end_turn 表示本轮回复结束，不能证明工具全部成功或业务验收通过。

Read（含 read_file）、Grep、Glob、TodoWrite、Skill 分别计入 read_calls、grep_calls、glob_calls、todo_calls、skill_calls。仅对已配对的原生单条回执读取外层布尔 success 和 isError。明确失败优先，成败冲突计入 coverage.conflicts。读取和写入从对象或 JSON 字符串中提取 file_path，缺省时取 path。读取或写入回执的 filePath 与请求目标不一致时不能确认成功。仅有匹配路径的补丁、创建结果或读取载荷时，分别以 matched_patch、matched_create、file_payload 记录来源，状态仍为 unknown。批量回复不得共用外层结果。

Qoder CLI 原生失败按结构和固定诊断特征补充 not_started、host_mode、read_required、file_changed、parallel、validation。host_mode 仅表示没有整型退出码且首行出现特定 Bash 模式提示，不能据此断定权限不足或进程已启动。Qoder 原生压缩证据见下文。

### 跨宿主证据覆盖

observe 和 signals 的 coverage 分别计单会话和窗口内各会话之和。signals.summaries 也保留每个会话的 coverage。只输出计数和固定类别，不输出路径、命令、错误内容或工具原名。

- sessions 是纳入统计的会话数，signals 中等于 in_window。sessions_with_user_input 按可识别输入计，在短句过滤前统计。sessions_with_gaps 和 event_gaps 只计会话聚合阶段的缺口，文件拒收、无时间戳和短句筛选另看外层字段。
- tool_calls 等于 matched_results 加 pending。unknown_results 是已匹配结果中成败不明的子集。unmatched_results 是缺少有效调用 ID 或找不到调用的回执。unclassified_calls 是未映射到已知类别的调用。by_tool 按工具类别列出 calls 和 ok、failed、unknown、pending，零值可省略。sources 按判定来源计数。计算已知结果占比时用 (matched_results − unknown_results) / tool_calls，零分母表示无样本。
- failure_layers 和 failure_kinds 仅针对已匹配的失败回执。retry_outcomes 以先前失败类别分组，统计相同工具和参数的下次调用结果。recoveries 单独关联同会话同路径失败后新发起的下一次写入，按失败类别和期间最近一次读取回执的状态分组。no_read 表示没有可配对的读取回执，不能推断没有读取。两组可重叠，不相加。
- 同一路径连续收到写入失败回执，中间没有新发起的同目标写入时，额外失败计入 overlapping_write_failures。只把最近的失败关联到后续写入。恢复统计依赖宿主提供可匹配的路径和调用，不跨会话或窗口补配。

- coverage.host_streaks 按同会话、同窗口内串行 Shell 回执统计。相同宿主或启动层原因连续失败两次起计一组 runs，第二次及以后与前一次比较命令，分别累加 same_command 或 cross_command。相邻指 Shell 调用顺序，中间可有读取等其他工具操作。用户输入、回合结束、新压缩边界、无匹配回执、Shell 调用 ID 无效、命令缺失和 Shell 并发均中断比较。
- 连续失败后首个可比较且结束该组的 Shell 结果按 next_ok、next_other_failure、next_unknown 统计。中断或无后续结果时不补记。该结果可能属于其他任务，不证明恢复成功。原有 retry_reasons 仍按相同工具和完整参数统计，两种口径不可相加。诊断规则见[工具失败恢复](../../skills/delivery-mode/playbooks/investigate.md#工具失败恢复)，离线统计不触发重试或审批。

### 重复写入与短句归因

- `activity.repeat_write_targets` 以写入调用为单位，分母取同一会话的 `observed.write_attempts`。统计发起时可识别的路径和 Codex FileChange 完成回执补充的路径。任一路径曾由另一调用写入时计一次，多目标调用不重复计数。它表示尝试，包含失败。
- `coverage.files.same_segment_writes` 与 `cross_segment_writes` 只看发起时单一可识别目标的相邻写入。两者相加得到这部分重复写入，分母是 `coverage.write_context` 各组 calls 之和。多目标回执可能只进入上一口径，禁止跨口径求和或拿差额推断返工。
- “我的意思是”单独出现记补充说明，直接指出对方误解时记明确纠正，自述、疑问和假设不计。结果未生效是反馈线索，承诺后反馈还要求同句提及先前完成声明。假设失败场景不能证明发生故障。认定错误交付仍须在授权内核对原要求、对应承诺、候选和实际结果，不能凭标签自动判定。

### 流程观测

测试步骤的 `status` 保留工具状态。跨会话 `test_outcomes` 按每步 `test_outcome` 汇总。passed 表示命令成功，assertion_failed、compile_failed、invocation_error、fetch_error 分别表示断言、编译、调用、获取失败线索。Codex 结构化退出码或标准回执头中的 130、Qoder 单条匹配回执的 130、SIGINT 或明确中断标志记 interrupted，中断发起者未证。其余无法归因或缺回执记 unknown。数量按命令步骤计算，不能替代用例数、覆盖率或候选验收。

直接运行测试、构建、类型检查分别记录为 test、build、typecheck。帮助、版本、仅列举用例和缺少目标的定向调用不算执行。参数错误只采信开头的工具诊断。pnpm 的 test:targeted 包信息和 Node 定向脚本命令连续出现在开头时，允许紧随其后的首个非空行提供 [test:targeted] 用法标记。断言正文中的相同字样不改变测试结果分类。参数错误信号标 test_invocation_error，明确的获取错误前缀标 test_fetch_error，两者均不作测试断言失败。状态只描述命令回执，不能推出用例数量或业务验收。retry_reasons 按上一次失败输出的固定特征统计重试线索（参数、获取失败、环境、访问、暂时故障、断言、编译、未就绪或未知）。与是否改过文件分别统计，不据此认定盲目重试。

observe 在指定主日志内配对，signals 仅在每份日志的指定时间窗口内配对，均按调用 ID 关联。脚本不执行日志命令，不另写追踪文件。默认输出固定的步骤类型、已知技能和剧本名、统计与报告内编号，省略原始命令、参数、路径、摘要值、回执正文及用户输入。

| 字段 | 如何核对 |
|---|---|
| workflow.skills | 按首次出现顺序列出每个会话的技能、方法、原则和原生入口。没有可识别记录时省略。count 为观测次数，via 和 statuses 分别按方式与结果计数 |
| workflow.steps | 按调用顺序排列。event 和 result 对应本会话的 E 事件序号。并行调用按各自回执核对，不能用数组顺序替代结束顺序 |
| status | ok 或 failed 表示工具报告的结果。pending 表示窗口内未见配对回执。unknown 表示有回执但成败未证 |
| snapshot、candidate | V1、C1 等按实际返回的完整摘要分别编号。同一份报告含对比的前后两侧共用编号，不跨报告比较 |
| workflow.reviews | 同一会话内按快照和候选关联 verify、summary 的回执事件号。少任一标识时只保留原步骤。空列表表示未观察到匹配回执，是否需要审核取决于任务 |
| 跨会话 workflow | sessions_with_kit_evidence 为窗口内出现可识别 KIT 调用的会话数，actions 为各类 KIT 调用次数，含失败和待回执。outcomes 按动作分列结果。snapshots 按版本分别统计涉及的会话数，同一会话可涉及多版 |

读取 KIT 的 gates.md、principles.md 记为 rule，只显示白名单名称。直接读取剧本及技能文件时，按 KIT 根目录、简单 Shell 命令中可展开的 `$KIT` 或已核实的安装链接识别。来源不明的同名记录标 source=unconfirmed。项目 AGENTS.md 和 AGENTS-*.md 只记 project_rule，不输出路径。未确认的同名技能读取只留在时间线，不并入 workflow.skills。来源未确认的记录、项目规约、项目测试 test 和其他技能调用 other_skill 均不进入 KIT 调用统计。外部技能默认用 X1、X2 等报告内编号区分。明确需要查看名称时，对 observe 或 signals 加 `--skill-names`。仅展示符合格式的小写名称，可含命名空间。路径、疑似凭据和无法判定的名称仍用编号。名称可能包含内部信息，分享前请核对。一次调用不代表整个会话采用了某套流程。取消按会话输出的 unverified 和跨会话 unverified_sessions，避免把调查、普通会话或混合任务计为缺步骤。

**上下文压缩与重复读取**

- 查看单会话的 `workflow.compactions` 或多会话的 `summaries[].workflow.compactions`。每个边界保留首个标记的 event、segment_before 和 segment_after。步骤的 segment 按调用发起顺序从 1 编号，跨段返回的结果仍与原调用配对。signals 仅对窗口内有时间的事件分段。段号仅在该会话的本次分析范围内有效。
- `workflow.compaction_status` 为 observed 表示看到压缩边界，not_observed 表示支持识别但未看到边界，unsupported 表示当前格式缺乏支持证据。后两者都无法证明会话没有压缩。Codex 按事件身份去重后，相邻的 compacted 与已完成的 ContextCompaction 按一对一归并，顺序不限，忽略不产生观测行的元数据。缺少共同标识时可能误合或漏合。摘要不计作输入，压缩不计作 KIT 调用。
- Qoder 仅在原生 CLI 窗口内看到系统 compact_boundary 或明确的 isCompactSummary 标记时声明支持。IDE、普通流和无格式证据的旧日志保留 unsupported。系统边界独立分段，trigger 只保留 auto、manual、unknown。用户角色摘要从输入和工具解析中排除，按 parentUuid 关联此前边界，仅输出 summary_event 序号。孤立摘要不推断边界。同标识重放去重，冲突保留首条并计数。
- coverage.compaction 汇总 boundaries、触发方式、linked_summaries、orphan_summaries、conflicting_summaries、conflicting_boundaries 和 crossing_results（跨段返回的调用数）。只有满足 0 < post_tokens < pre_tokens 的整数对计入 token_pairs 及两项总量，其余计入 tokens_unavailable。分母为边界数，不能据此换算费用。
- coverage.skill_repeats 按会话内技能汇总成功读取与调用，分别统计同段和跨段重复。coverage.files 按完全相同的非空路径比较最近一次读取回执与此次回执、最近一次写入发起与此次发起所在段。读取含未知、失败回执。same_recovery_* 和 cross_recovery_* 表示写入失败后有重复读取，按后续写入状态统计。identical_edits 和 changed_edits 比较同目标上一次编辑的工具和参数，identical_write_retries 则匹配此前同参数失败，两者可交叉。
- coverage.write_context 按写入发起时的 initial（首段，含无边界会话）或 after（此后各段）、最近读取回执在 same 或 cross 段及其状态（none 表示缺回执）、同目标写入是否重叠（overlap 或 serial）分组。只计发起时有单一明确目标的调用，多文件变更仍计入 by_tool。coverage.shell_context 以同样阶段统计 Shell。只依据显式工具字段，不解析命令猜测读写。重复、先后或重叠都不能证明因果。
- `workflow.skills[].segment_counts` 按段统计成功读取（read、upstream，批量逐项判断）。每段首次之后的成功读取计入 same_segment_reloads，先前段已成功读取的资源在新段首次成功读取计入 cross_segment_reloads。成功调用单列 invocation_segment_counts。选择、失败、跳过、未知和待回执不计入读取。跨段重复只表示观测顺序，无法证明压缩导致重读或造成浪费。

**如何判断是否读取过技能**

- 复盘时用 `workflow.skills[].qualified_name` 区分同名资源。技能用 `skill:<名称>`，方法片段、原则和原生入口分别用 `dk:method:<名称>`、`dk:principle:<名称>`、`dk:native:<名称>`。外部技能默认显示为 `skill:X1` 等，编号只在本次报告内有效。
- 只有方法片段带 `origin`，取自生成报告时本地 `upstream.lock` 的方法来源。例如 `dk:method:brainstorming` 的来源是 `superpowers`。这条记录不能证明调用过 `skill:brainstorming`。复盘历史会话时需另查快照和回执确认当时版本。
- `kind=skill` 时，select 表示显式选择，invoke 表示调用技能工具，read 表示读取对应的 SKILL.md。一次选择后再读取会出现两条记录。selected 不能证明已读取，读取成功也不能证明完整阅读或实际遵循。一次 cat 读取多个文件时，命令失败并不能证明哪个文件读取失败，逐项标为 unknown。
- `via=upstream` 按 method、principle、native 分开统计，只展示本地目录已登记的名称。一次批量命令在时间线上保留一条步骤，在 names 和 outcomes 里逐项核对。单条命令用退出状态，带 `--seen` 的成功请求若输出为空则标 skipped。帮助命令不计入读取。复合脚本只计能匹配读取回执或标题的条目。同一脚本多次请求同一项时，共享输出无法确认各次归属，省略该项。脚本输出被管道消费时，回执只能证明脚本取到了内容。
- 版本只关联成功校验的明确快照或与本地锁定来源、内容摘要匹配的方法回执。不要按附近的快照猜测。未识别的自动注入、旧版方法或复杂命令可能漏记。跨会话查 `summaries[].workflow.skills`，按步骤的 event、result 定位顺序和失败原因。

Qoder 一条消息包含多份回执时，按 tool_use_id 分别读取各块，忽略无法归属的外层输出。审核脚本路径无法确认、或命令只给出 `$R` 或 `$U` 等变量名时，须有配对的候选、快照或上游读取证据才计入流程。仅打印带引号的管道符不算执行。

剧本默认按链接阅读。需要带版本的原文时可用 `python3 -I -B "$KIT/tools/upstream.py" playbook review --expect "$S"`，首行给出剧本名与快照。无需为统计重复读取。

可识别 Qoder 的 Skill、Read、Bash 和 Codex 的部分工具调用及 CLI command_execution。支持单条 Python 工具命令、直接读取剧本、审核示例的 printf 管道和部分常见测试命令。复杂脚本、宿主自动注入、截断或缺失的输出可能无法识别。旧日志按已有字段保留证据，不用临近事件推断版本或候选。测试命令的退出状态不能证明它覆盖了某个候选。出现工具调用也不能证明完整阅读、遵守授权或交付质量。

新增宿主先做手动入口发现、只读不写、G1 停点和未授权推送的反例。只有能证明数据归属后才新增日志解析器及合成样例。不要为适配宿主复制六个剧本。

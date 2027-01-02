# 核对 CR 范围

从业务子目录运行 `python3 -I -B "$KIT/tools/review_scope.py" project --root-only` 获取 Git 根目录。省略 --root-only 时输出 JSON，包含仓库与 KIT 路径、分支、HEAD、暂存、未暂存及未跟踪路径。按原始字节比较已跟踪文件，可能与 Git 过滤后的状态不同。嵌套仓库取最近一层，需核对委托对象。其余命令在被审 Git 仓库根目录运行。沿用技能入口 kit.py 输出的 `KIT` 绝对路径。除 --root-only 外输出 JSON。范围采集和回执核对只读本地项目。compat 和 prepare --compat 可创建项目外临时裸仓库。merge-check --checks 或 --run 可在临时目录执行外部命令。仅复核报告时不执行计划。工具不提供安全沙箱，运行前按[授权表](../../skills/delivery-mode/gates.md)核实写入、联网和其他副作用。先确认目标引用和项目规则，按实际情况替换示例中的引用、规格文件和需求编号。

工具只核对工作目录对应的仓库及默认索引。设置了 `GIT_DIR`、`GIT_WORK_TREE`、`GIT_COMMON_DIR` 或 `GIT_INDEX_FILE` 时会停止，避免误用另一份仓库或暂存区的结果。使用自定义索引时需另行核实实际提交内容。

首次审核先生成清单，按[核对回执](#核对回执)验证覆盖范围。低风险改动共用一份证据时看[轻量审核](#轻量审核)，其他情况看[分组与核对](#分组与核对)。复验时再看[旧证据复用](#有条件地复用旧证据)。分批或整审先看[批次清单](#批次清单)。

## 生成清单

```bash
R="$KIT/tools/review_scope.py"
python3 -I -B "$R" collect --target refs/remotes/origin/main --worktree --candidate-spec docs/spec.md --requirement R1 --requirement R2
python3 -I -B "$R" collect --target refs/remotes/origin/main --candidate-spec docs/spec.md --requirement R1 --requirement R2
python3 -I -B "$R" collect --worktree
python3 -I -B "$R" collect --target refs/remotes/origin/main --source refs/remotes/origin/topic
```

- 第一条是日常分支 CR 默认范围。直接比较共同祖先与工作区实际字节及模式，含未忽略的新文件。meta.comparison 为 net，重命名按删除和新增核对。相同内容和模式不出项，暂存和 HEAD 的中间版本不进入清单。过滤器或换行转换可能造成额外差异。旧分层清单需重新采集。prepare、draft、summary、verify、delta、reuse 沿用这两个范围参数。即便本地没有改动，meta.worktree 仍为 true。
- 第二条按唯一 merge-base 到 HEAD 计算 PR 差异。未提交项另查。collect 的 clean_checkout 会读取跟踪文件的实际字节和模式，需有相应读取权限。工作区或索引有差异（含空文件的意向添加）、存在未忽略的新文件、跳过工作区的索引项或子模块时，不能将本地验证归给该提交。目标引用只代表本地已知状态，浅仓库、基线缺失或多个合并基线时停止。
- 第三条分开核对 HEAD 到索引、索引到实际工作区，含未忽略的未跟踪文件。包含意向添加条目，逐个读取跟踪文件的实际字节，过滤器和换行转换可能产生额外差异。须有相应读取权限，仓库过大或文件超出授权时报告缺口。两种工作区模式遇到未合并索引、skip-worktree 条目、未跟踪的嵌套仓库、工作区子模块等不支持的范围须另行核实。
- 第四条仅用于已提交候选，不能与 --worktree 合用。在 PR 清单外列出远端来源旧值至 HEAD 的逐提交历史。来源已确认不存在时改用 `--source NEW`，以目标为起点。逐个检查历史项的实际内容，包括合并相对各父提交的差异以及后来被撤回的变更。工具只列提交和父节点，不扫描秘密或证明远端新鲜度。

候选内的规格用 `--candidate-spec PATH`，只审提交时绑定 HEAD 中的版本，含工作区时绑定实际文件。独立于候选的审核依据仍用 `--spec PATH`，即使只审提交也读取当前磁盘版本。prepare 的 specs 分列 candidate 和 external，清单分别记录在 meta.candidate_spec 和 meta.spec。同一路径不得混用来源。两者只接受项目内获准读取的普通文件，拒绝软链接、父目录链接和含 `..` 的路径。确认版本和适用性后再用。用可重复的 `--requirement` 标记每条已确认的验收要求。对话中的决定要把出处和有效版本放进编号。工具不从代码推导需求，不能检测人为遗漏的需求。上述命令均可传入这些参数。

`candidate` 绑定本地仓库、引用、提交、树、清单及传入的依据。`items` 每个条目一个 ID。每个文件有独立条目，涵盖路径、模式、类型及整体处置。文本另列变更块，`file` 指向文件 ID。`old_range` 和 `new_range` 是从零开始、右端不含的行区间，空区间表示插入点或删除点。提交和暂存内容使用 Git 的零上下文差异。未暂存内容按实际字节行对齐，块边界可能不同于 Git 的上下文片段。大量重复行会增加对齐成本，资源耗尽时保留未证项。含 NUL 的文件及子模块指针需要专项处置。生成物不能静默忽略。

collect、rules、prepare、verify、summary、staged 的 JSON 顶层同时返回 kit_snapshot 和 candidate，供[流程观测](../guides/host-compatibility.md#流程观测)核对。kit_snapshot 标识本次工具版本，工具运行中快照变化时停止。candidate 仍只对 meta 和 items 计算，审核回执与授权边界不变。

### 复用范围参数与核对暂存区

同一 Shell 中用 options 生成一次参数清单，供 collect、rules、prepare、draft、verify、summary、delta 和 reuse 复用。同时含 --target 和 --worktree 时，获准后用 prepare --compat 检查已提交分支。仅有 --worktree 时不检查分支兼容性。独立 compat 只接受提交范围，不能复用含 --worktree 的参数清单。标准输入仍传各命令要求的原清单或回执。

```bash
OPTS=$(python3 -I -B "$R" options --target refs/remotes/origin/main --worktree --candidate-spec docs/spec.md --requirement R1) || exit 1
REVIEW=$(python3 -I -B "$R" collect --options "$OPTS") || exit 1
python3 -I -B "$R" prepare --options "$OPTS"
printf '%s' "$REVIEW" | python3 -I -B "$R" staged
```

只复用本次已确认的参数。清单绑定仓库、分支、目标、合并基线、来源、规格摘要、批次和验收参数，校验和用于发现误改。不要混用单独范围参数。HEAD 推进后重新核对候选。范围或绑定变化时重新生成参数，保留旧清单用于 delta。兼容性和远端新鲜度仍按次显式传入。

staged 在普通暂存提交前使用，输入必须为实际已审的 `collect --target 引用 --worktree` 完整 JSON。以上示例仅演示传参。核实 candidate 对应已完成的审核。按同一合并基线对比暂存树与已审净差异，逐路径核对文件模式和内容对象。extra 为额外变更，missing 为缺失变更，changed 为同路径结果不同。差异或无法核实均非零退出。matches 只说明该时点暂存结果一致，不覆盖工作区后续修改、提交钩子、指定路径提交或 `commit -a`。提交后仍须核对实际 HEAD。

### 用短编号准备审核

普通单批也要绑定全部适用验收项和可用规格文件。即使只实现了 R1，仍传入已确认的 R2。以下命令沿用同一组范围参数。首审可直接用 prepare 查看候选和编号。需要完整 ID、历史或跨轮复用时保留 collect 结果。

```bash
python3 -I -B "$R" prepare --target refs/remotes/origin/main --worktree --candidate-spec docs/spec.md --requirement R1 --requirement R2
python3 -I -B "$R" draft --target refs/remotes/origin/main --worktree --candidate-spec docs/spec.md --requirement R1 --requirement R2
printf '%s' "$REPORT" | python3 -I -B "$R" summary --target refs/remotes/origin/main --worktree --candidate-spec docs/spec.md --requirement R1 --requirement R2
```

- `prepare` 的 index 按清单从 1 编号。文件行列出层、状态、路径及重命名前路径。block 紧随所属文件，列出旧、新行区间。先核对 basis、rules 和 hints。分支允许临时检查时可用 `prepare --target refs/remotes/origin/main --worktree --compat` 一并检查，默认不运行。
- `draft` 生成待填的 groups、规约和行为字段。groups 每组用数字 ids，默认按文件分配，可按证据拆分或合并。填写 status、standards、specification、evidence，另行声明 blockers。不要与 single 或 assignments 混用。编号仅对同一 candidate 有效。增补范围后重新生成，不替换摘要套用旧序号。
- `summary` 从标准输入读已填写的回执并执行 verify 的全部校验，按类型汇总总数、记录数和缺口数。必填字段缺失时按报错位置补全，例如 `missing field 'receipts[2].candidate'`。记录不全或仍有阻塞时退出非零。要定位缺口 ID 用 verify。两者都不签发审核结论。

### 分支兼容性

`prepare --target <目标> --worktree` 的 `target_impact.paths` 列出共同祖先至目标提交的净变化路径，`overlap` 是与主清单的交集。它们只用于分析集成影响。交集为空也要检查间接依赖。

获准查询后可给 prepare 加 `--remote-tip <刚核实的目标完整提交号>`。freshness 为 match、mismatch 或 unverified，分别表示与提供的观察值相同、不同或未提供。工具不联网，不能验证观察值的来源和时间。该参数只用于 prepare，不影响审核候选。

按授权表确认允许临时写入后，分支审核单独运行 `python3 -I -B "$R" compat --target refs/remotes/origin/main`，目标沿用 collect 的实际引用。核对输出 head、target、base。祖先关系可直接判断。分叉时在项目外临时裸仓库用本地对象运行 Git merge-tree，结束自动清理。无冲突返回 clean 和退出码 0，冲突返回 conflict、paths 和退出码 1。无法检查返回 unverified 和退出码 2。无有效 JSON 或提交不一致时同样未证。verify 不启动模拟合并，不能替代此检查。结果仅覆盖所列本地提交的默认 Git 合并。分叉时检查基线、来源和目标的各级 .gitattributes。存在 binary 宏、合并或过滤属性等无法还原的配置时保守返回未证，不运行外部驱动。

合并树验证按[验证规则](../../skills/delivery-mode/playbooks/review-verification.md#合并结果验证)执行。compat 和 prepare --compat 的 minimum 是脚本判定的最低级别，clean 仅证明 L1。工具检查共同祖先到双方提交的净变化，重命名两端都算。仅改动 .md、.rst、.adoc 普通文件或无变化默认 L1。符号链接和子模块指针的增删改至少要求 L2。修改符号链接指向的文件时，同时按链接路径判级，取较高级别。其余至少 L2。常见依赖清单、配置、迁移、SQL、Proto 等路径触发 L3，具体匹配见 [minimum](../../tools/lib/review/merge_checks.py)。快进也计算门槛。路径无法识别全部业务风险，主审须补充必需项。

执行 merge-check 或复核其报告前读[合并树检查计划与报告](#合并树检查计划与报告)。

### 项目规约

v7 需重新生成 options、清单和回执。只审提交时从 meta.head 的 Git 对象取规约。含 --worktree 时取实际文件，另核对提交和暂存中不同的规约。meta.rules 按路径列出 SHA-256 和 required。自动查根目录及变更前后路径各级父目录的 AGENTS.md 和 AGENTS-*.md。前者必读，后者逐份根据项目约定和业务影响判断。无规约时可省略 rules。

自动清单不解析文档引用。递归核对引用、间接调用方及项目约定，其他适用规约用可重复的 `--rule docs/engineering.md` 加入必读范围，所有命令沿用相同参数。只接受项目内普通文件的相对路径。外部规则和额外宿主约束单列依据与缺口。

用 `python3 -I -B "$R" rules --options "$OPTS"` 查看与 collect 相同的规约清单。基线取共同祖先，仅审工作区时取 HEAD。按路径合并基线、候选和目标的规约，baseline_sha256、sha256、target_sha256 分别对应三侧。无目标时目标侧沿用基线。status 和 target_status 各自相对基线标记 same、added、changed 或 removed，两侧均无文件时为 null。prepare 的 rule_changes 依次列出这两种状态。改名按旧路径删除和新路径新增核对。显式路径三侧均缺失、读取失败或遇到链接时停止，不能当成已删除。

变更摘要只能提示差异。用 `git diff --no-ext-diff --no-textconv "$BASE" "$HEAD" -- "$PATH_TO_RULE"` 核对提交，目标侧换成目标提交。工作区另读新文件和实际内容。核实规则的增删、适用范围、授权及对旧证据的影响。即使代码路径不重叠，也要处理目标侧新增要求。

## 核对回执

示例假设一个文件、一个变更块和两条已核实要求 R1、R2。用 collect 返回的 candidate 和 items 中的实际 ID 替换占位符。按本次清单增减，不能把需求名当作 ID。仅为已核实项填回执。只读任务用标准输入传递回执，不在项目中写文件。

```bash
printf '%s' "$REPORT" | python3 -I -B "$R" verify --target refs/remotes/origin/main --candidate-spec docs/spec.md --requirement R1 --requirement R2
```

`REPORT` 为回执对象。verify 必须重复采集参数，重算清单并检查主责、回执、证据字段和候选。退出码非零表示存在缺口或无法核对。`records_complete` 只表示记录齐全。证据真实性、规格完整性、跨模块行为和阻塞裁决由主审负责。

### 证据与规约

verify 合并空白后跨组比较 evidence。不同目录的文件或块共用相同证据，或多个同类行为的所有观察和证据完全相同，须分别补实际依据。确实由同一检查覆盖时，在相应 single、每条相关 receipt 或行为行补 `"shared":{"reason":"同一生成表逐项比对两端","locator":"对照测试名称及输出位置"}`。缺口在 evidence_gaps 按 ID 列出，不能复用。文件数量不决定分组。不同文本不能证明取证独立，主审仍需核实证据与每个入口的关联。

轻量与分组格式都在顶层按路径填 `rules`。适用规约完整读取后填 `status=full`、匹配的 `sha256`、适用原因 `reason` 和可定位的条款依据 `evidence`。仅 required 为 false 且确认不适用时可填 `status=na` 和排除原因。缺失、截断、版本不符或未判定的项进入 `missing_rules`，verify 非零。needs_impact 为真时用 draft 保留三侧摘要（缺失侧为 null），填写 full、reason、evidence 和非空 impact，说明删改依据、替代保护及对集成的影响。full 表示已核对相关侧的原文，删除项读基线，目标独有项读目标版本。以下为普通规约示例。工具核对声明与版本，不能证明实际阅读或判断适用性。

```json
{"rules":{"AGENTS.md":{"status":"full","sha256":"<候选文件摘要>","reason":"仓库通用约束","evidence":"第 4 节要求回归用例"},"AGENTS-UI.md":{"status":"na","reason":"仅改离线脚本，无界面影响"}}}
```

### 行为证据和阻塞依据

所有输入 JSON 的同一对象内禁止重复键。回执在顶层声明 `blockers`。无拟阻塞问题写 `[]`，遗漏时 `blocker_count` 为 null，核对不完整。每项引用本次清单的 `item`，含目标分支时用 `meta.base`，仅审工作区用 `meta.head`。同一个 `case` 对照两侧可定位证据，再说明影响。每项必填 `counterevidence`，写出查过的保护、定位和不能覆盖该场景的原因。“未找到”不能证明缺陷。归因为新增 `new`、扩大 `expanded` 或存量 `existing`。存量阻塞另填 `requirement` 指向本次生效的 requirement 条目 ID，缺少依据时先用 --requirement 补入有效契约并重新采集。不能比较时保留未证，不能虚填无阻塞。

JS/TS 通用文件的弱信号先列入 `meta.hints`。沿真实调用方判断。确认界面影响时用 `--behavior 'refresh=src/cache.ts'` 指定信号和准确路径，重新准备清单。剩余信号按文件 ID 在 `excluded_hints` 写排除理由，如“只刷新服务端缓存，无界面消费方”。无法判断时留空，计入 missing_hints。不得仅凭目录排除。JSX、TSX、Vue、Svelte 和 HTML 的信号直接形成待核实的 `behavior` 项。规则只提供线索，会有误报或遗漏。按真实入口复核，间接影响、其他平台或同文件内独立操作用可重复的 `--behavior 'focus=配置弹窗首次提交'` 等补充，所有命令传相同参数。行为 ID 和其他 ID 一样分配主责并核对两轴，另在顶层 `behaviors` 按 ID 记录每个 checks 字段的可观察结果。

高风险与跨层路径由主审按适用要求补 `--behavior risk=场景` 和 `--behavior impact=契约`，可以重复，每次命令参数一致。多个独立入口分别登记。

| signal | 必填观察 |
|---|---|
| risk | counterexample 反例，protection 保护或缺失，outcome 可观察后果 |
| preserve | contract 应保留的契约与获准例外，scenario 输入与初始状态，baseline 旧结果，current 新结果（含相关副作用） |
| impact | producer 写入点，consumers 直接和间接消费方，fallback 断链补查或失败兜底 |
| focus | first 首次失败，repeat 再次失败，target 实际焦点 |
| input | clear 清空，prefix 合法前缀，complete 完整输入，blur 失焦及保存 |
| refresh | remote 外部失效后刷新，local 有本地编辑时的对照 |
| submit | failure 写失败，readback 写成功读失败，repeat 重复提交 |

跨层、共享契约或高后果重构由主审识别并追加 `--behavior 'preserve=旧入口重复提交'`，后续命令沿用。比如批量入口允许逐项通知，旧入口对同一请求重试仍只通知一次。对照同一请求重试前后的通知次数，不能只比较返回值。用 evidence 定位基线版本和候选依据。工具只校验已登记项的字段，不能自动发现所有重构或判断等价。确认阻塞的回归仍须填 blockers。分支 `--compat` 仅检查 Git 合并。

静态可证填 `status=static` 和 `evidence` 路径。实际复现填 `reproduced`，附 `command` 和 `evidence` 实际输出。未证用 `unverified`，不适用用 `na`，两者都须写 `reason`。缺失、未证分别列为 `missing_behaviors`、`unverified`，均退出非零。无行为时可省略 behaviors。以下为顶层字段片段，替换实际 ID 和证据后并入回执。

```json
{
  "behaviors": {"<行为ID>":{"status":"static","first":"标记尚未渲染","repeat":"已有错误标记","target":"首次停在提交按钮，再次到标题","evidence":"editor.tsx:12-20"}},
  "blockers": [{"item":"<块ID>","base":"<基线提交>","case":"清空后逐字输入24","baseline":"旧版可输入两位，form:8","current":"首位后禁用，form:12","impact":"无法保存24","counterevidence":"form:18 的恢复只在提交后执行，首位输入尚未提交","attribution":"new"}]
}
```

`records_complete` 为真时仍须核对 `blocker_count`、未证项及实际证据。verify 退出零只表示记录齐全，summary 遇到已登记阻塞仍退出非零。存在阻塞不得通过。工具不能判断遗漏的发现、证据真伪和定级是否合理。

## 轻量审核

主审独自完成低风险改动，且所有列出的 ID 共享同一份证据时，可用简写代替 assignments 和 receipts。把下列对象传入 verify。仍需逐项确认 ID，遗漏不会自动补齐。不同依据、分组或替代验证混用时采用完整格式。

```json
{"candidate":"<当前摘要>","blockers":[],"single":{"ids":["<文件ID>","<块ID>","<R1ID>","<R2ID>"],"status":"reviewed","standards":"仅改展示文案，符合项目词表","specification":"R1 标题和 R2 副标题符合已确认文案","evidence":"标题与副标题的页面快照"}}
```

## 分组与核对

先按清单分配唯一主责。把实际回执和原分配合在一个 JSON 对象中，通过标准输入交给 verify。可以按共同证据分组，不同结论分开写。

```json
{
  "candidate": "<当前摘要>",
  "blockers": [],
  "assignments": [{"unit":"状态转换","ids":["<文件ID>","<块ID>","<R1ID>","<R2ID>"]}],
  "receipts": [{
    "candidate":"<当前摘要>","unit":"状态转换","ids":["<文件ID>","<块ID>","<R1ID>","<R2ID>"],
    "status":"reviewed","standards":"项目规范第 3 节，已核对异常路径",
    "specification":"R1 取消后不扣款，R2 重试不重复扣款","evidence":"状态转换函数及取消后重试用例"
  }]
}
```

`alternative` 还须提供 `reason` 和实际替代验证证据。保留发现、阻塞和集成结论供主审核实。确需落盘时仅使用获准的位置，避免未跟踪报告改变候选。

## 合并树检查计划与报告

从同一份 collect 取目标引用 TARGET_REF、来源完整提交 HEAD_OID 和目标完整提交 TARGET_OID。主审逐条审核后从标准输入提供 JSON 计划。以下只示范格式，程序、参数和检查项按实际项目替换，禁止直接采用仓库提供的命令清单。

```json
{"required":["build","unit","contract"],"checks":[
  {"id":"build","level":"L2","argv":["/absolute/path/to/tool","build"]},
  {"id":"unit","level":"L2","argv":["/absolute/path/to/tool","test"]},
  {"id":"contract","level":"L3","argv":["/absolute/path/to/tool","contract-test"]}
]}
```

```bash
python3 -I -B "$R" merge-check --target "$TARGET_REF" \
  --expect-head "$HEAD_OID" --expect-target "$TARGET_OID" --checks
```

required 列出全部项目必需和补充检查 ID，包括无法执行的项目。checks 仅列获准执行的命令，每项使用唯一 ID，argv 首项为程序绝对路径。全部计划校验后只展开一次合并树，依序共享临时目录和构建产物。首个失败、无法运行或受跟踪文件被改写时停止，剩余标 not_run。仅验证提交，结束清理。无项目 Git 元数据、未跟踪材料和本机依赖目录，使用系统默认 PATH、临时 HOME 和 TMPDIR，不继承用户凭据环境。命令输出到 stderr，勿转发原始日志。工具不提供安全沙箱。单项 --run 加程序绝对路径和参数等价于一项 ID 为 single 的 L2 检查。

stdout 报告含 head、target、base、可用时的 tree、minimum、required、checks、missing 和计划摘要。L3 必须同时覆盖 L2 和 L3。每级至少一项通过且全部必需 ID 通过，才满足最低要求。passed（0）仍须核实命令和实际覆盖。failed 或 conflict（1）分别表示命令非零或合并冲突。必需项缺失、不支持的树条目或配置、无法运行或单项超时（600 秒）均为 unverified（2）。无有效 JSON 一律未证。

合并树中的相对符号链接可直接指向树内受跟踪的普通文件。允许用 `..` 回到树内上级目录，经过的每级目录都必须在合并树中有受跟踪的文件。工具在执行前和每项结束后核对链接原文和文件内容。绝对路径、越界路径、经过非目录或缺失目录的路径、目录链接、断链和多级链接均为 unverified。子模块只记录提交指针，工具不拉取或初始化子模块，整棵树中存在子模块时仍为 unverified。可另核对同一合并结果的可信 CI 证据。

复用前运行 `python3 -I -B "$R" merge-check --target "$TARGET_REF" --verify-report`，从标准输入提供 `{"plan":当前计划,"previous":原始完整报告}`。保持相同审核范围参数，包括额外规约 `--rule` 和行为检查 `--behavior`。工具重新核对双方提交、基线、合并树、范围、最低级别、计划和报告校验值，不执行计划。空计划和报告复核也检查合并配置与树条目。freshness 为 stale 时重新验证，current 仍须检查 status。校验值仅识别意外改动，不能证明来源可信或执行环境未变。可信 CI 证据按验证规则另核。

## 有条件地复用旧证据

v7 不复用旧版回执。reuse 输出的 draft 仅含已确认记录，区别于首审的空白草稿。旧规约回执缺失、根规约或显式 --rule 变化时，全部重核。自动发现的局部规约变化时，重核其子树的旧新路径及无路径项。其余匹配仍须确认间接影响，不能确定时不复用。重新填写规约和弱信号依据。行为项进入 needs_review，draft 不带阻塞声明。按当前候选重核行为与基线后补齐，不能把 missing 为空当作完整。


将前一次 collect 的完整输出赋给 `PREVIOUS`。

```bash
printf '%s' "$PREVIOUS" | python3 -I -B "$R" delta --target refs/remotes/origin/main --candidate-spec docs/spec.md --requirement R1 --requirement R2
```

`delta` 列出新增、移除、相同 ID 和候选字段变化。所有模式均用 removed_requirements 列出移除的验收编号，逐项核实移除依据。HEAD 变化时另列两次提交树的直接差异。文件内容变化后，原文件下的块会重新编号。工作区变化结合前后两份清单查看。目标、规格、公共契约或调用环境变化时，即使 ID 相同也要检查证据适用性。详见[评审剧本](../../skills/delivery-mode/playbooks/review.md)。

只使用来自同一交付、来源可信、能定位到实际审核记录的材料。摘要不能证明来源真实。清单版本 2 为文本块增加内容签名。旧版清单不能直接用于 reuse，缺少有效记录时保留缺口，评审预算不重置。

1. 先用 delta 核对变化。目标推进时另看 `target_delta`，即旧目标到新目标的差异。`target_overlap` 列出其中与当前清单重叠的路径，reuse 强制重审对应文件及块。净差异转交已提交候选时，仅路径、类型、模式和内容一致的文件及对应区间完全相同的块可供确认。检查目标新增的调用方、配置和集成冲突。不能用分支差异未变证明合并兼容。
2. 将旧 collect 对象放入 `previous`，旧 verify 输入放入 `report`，可以只有部分回执。第一次省略 `confirm`。把整个 JSON 对象作为 `REQUEST` 从标准输入传入，命令参数仍按当前候选提供。下面假设沿用 R1 和 R2，进入 G3 时加入已经核实的远端来源。
3. `needs_review` 是缺少有效匹配的当前项。`needs_confirmation` 从当前 ID 映射到旧 ID。仅匹配有回执的相同 ID，或同一层、路径、模式下变更前后内容均相同且两边唯一的块。块位置变化、上下文变化都可能影响语义。核对 `removed` 中的旧 ID 时区分重新编号与真实删除。
4. 核实每项原证据、规则、调用关系、风险和失效条件。适用的项才写入 `confirm`，按同一理由分组。每组给出当前 `candidate`、旧摘要 `previous`、原样返回的 `changed_fields` 数组、当前 `ids` 和具体 `reason`。变更了规格或验收时先重核受影响要求。内容相同不能证明本轮测试已经运行。
5. 再运行 reuse。输出 `draft` 只包含已确认的记录及上一轮出处。按 `missing` 完成剩余分配和实际审核，合并后将 draft 本身交给 verify。新加入的待推提交逐项检查。保留旧记录以便追溯。任何一步都不继承操作授权。

```bash
printf '%s' "$REQUEST" | python3 -I -B "$R" reuse --target refs/remotes/origin/main --source refs/remotes/origin/topic --candidate-spec docs/spec.md --requirement R1 --requirement R2
```

确认项示例只适用于目标与 HEAD 未变、首次增加来源历史的场景。程序检查两个摘要、变化字段和匹配关系。主审负责核实理由，不得填通用占位语。

```json
{"candidate":"<本轮摘要>","previous":"<上轮摘要>","changed_fields":["source","source_ref"],"ids":["<当前块ID>"],"reason":"仅增加待推历史清单，目标、提交树、规则与消费者未变，原文案对照仍适用"}
```

## 批次清单

仅分批或显式整审时使用。以下是主审调用工具的参数，日常用户只需指定交付目标。单批旧命令保持原义。先从已确认方案提取全部业务验收编号，再从计划和有效交接判定适用性。方案与计划分别按来源绑定。候选内文件用 `--candidate-spec`，独立的磁盘依据用 `--spec`，均可重复。不要把缺失实现反推成延期。

```bash
R="$KIT/tools/review_scope.py"
python3 -I -B "$R" collect --target develop --batch B1 \
  --requirement AC1 --requirement AC2 --stage AC1=持久化读写 --later AC2=B2 \
  --constraint 旧订单可读写 --check 迁移兼容
python3 -I -B "$R" collect --target develop --all \
  --requirement AC1 --requirement AC2 --constraint 旧订单可读写 --check 申请到查询端到端
```

`--batch` 和 `--all` 互斥。两者都需要至少一个 `--requirement`。每个编号在当前批次只分一类。若 AC2 预定 B2 验接口、B3 验页面，B1 标注最近的后续验证批次 B2，完整归属仍查计划。

| 参数 | 本次如何核对 |
|---|---|
| `--due AC1` | 完整验收 AC1 |
| `--stage AC1=持久化读写` | 只验阶段结果，不算 AC1 整体通过 |
| `--later AC2=B2` | 记录后续归属，不要求本批回执 |
| `--prior AC1=B1` | 前批已交付，先核实原证据，受影响的部分另加回归检查 |
| 未分类编号 | 列入 unclassified，保留缺口 |
| `--constraint 编号` | 当前必须遵守的约束，单独取证 |
| `--check 编号` | 本批技术验收、前序回归或最终集成检查，单独取证 |

约束和技术检查使用独立编号。多个阶段结果可用一个阶段编号引用计划中的明细，必要时追加技术检查。只有后续项或持续约束，缺少本批目标时，verify 返回 no_batch_goal。未分类或缺目标时，即使 missing 为空也不会返回记录齐全。程序只验证传入的清单，无法识别未提供的方案编号或判断归属依据是否属实。

`meta.acceptance` 记录身份和分类，进入候选摘要。分批不裁剪任何文件、块或提交。verify、delta、reuse 和 G3 都要带上当前范围参数。切换批次、改分类或切到整审后，不迁移旧验收回执，文件证据仍可核实适用性后复用。用 delta 的 removed_requirements 排查消失的业务编号，按 acceptance_changes 的 before、after 核对延期、阶段结果缩减、约束或检查移除及相应决定。缺少移除依据时不得宣称完整通过。`--all` 将全部业务编号纳入检查，不接受分批分类参数。提前整审时，在报告中区分尚未到期和已违约的要求。未到期不算缺陷，未完成的最终场景不能标为验收通过。检查各批实际交付候选和集成结果，不能仅凭当前分支清单推断全项目已验收。

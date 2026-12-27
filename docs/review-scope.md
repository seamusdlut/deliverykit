# 核对 CR 范围

在被审 Git 仓库根目录运行。把 `KIT` 设为 DeliveryKit 的绝对路径。所有子命令只读本地数据，输出 JSON，不申请权限、不访问远端、不写审核文件。先确认目标引用和项目规则，按实际情况替换示例中的引用、规格文件和需求编号。

首次审核先生成清单，按[核对回执](#核对回执)验证覆盖范围。低风险改动共用一份证据时看[轻量审核](#轻量审核)，其他情况看[分组与核对](#分组与核对)。复验时再看[旧证据复用](#有条件地复用旧证据)。分批或整审先看[批次清单](#批次清单)。

## 生成清单

```bash
R="$KIT/tools/review_scope.py"
python3 -I -B "$R" collect --target refs/remotes/origin/main --spec docs/spec.md --requirement R1 --requirement R2
python3 -I -B "$R" collect --worktree
python3 -I -B "$R" collect --target refs/remotes/origin/main --source refs/remotes/origin/topic
```

- 第一条按唯一 merge-base 到 HEAD 计算 PR 差异。未提交项另查。目标引用只代表本地已知状态，浅仓库、基线缺失或多个合并基线时停止。
- 第二条分开核对 HEAD 到索引、索引到实际工作区，含未忽略的未跟踪文件。包含意向添加条目，逐个读取跟踪文件的实际字节，过滤器和换行转换可能产生额外差异。须有相应读取权限，仓库过大或文件超出授权时报告缺口。未合并索引、工作区子模块等不支持的范围须另行核实。
- 第三条在 PR 清单外列出远端来源旧值至 HEAD 的逐提交历史。来源已确认不存在时改用 `--source NEW`，以目标为起点。逐个检查历史项的实际内容，包括合并相对各父提交的差异以及后来被撤回的变更。工具只列提交和父节点，不扫描秘密或证明远端新鲜度。

`--spec` 只接受项目内获准读取的普通文件，拒绝软链接、父目录链接和含 `..` 的路径。它读取当前实际内容并绑定摘要，确认它适用于候选后再用。用可重复的 `--requirement` 标记每条已确认的验收要求。对话中的决定要把出处和有效版本放进编号。工具不从代码推导需求，不能检测人为遗漏的需求。三个命令均可传入这些参数。

`candidate` 绑定本地仓库、引用、提交、树、清单及传入的依据。`items` 每个条目一个 ID。每个文件有独立条目，涵盖路径、模式、类型及整体处置。文本另列变更块，`file` 指向文件 ID。`old_range` 和 `new_range` 是从零开始、右端不含的行区间，空区间表示插入点或删除点。提交和暂存内容使用 Git 的零上下文差异。未暂存内容按实际字节行对齐，块边界可能不同于 Git 的上下文片段。大量重复行会增加对齐成本，资源耗尽时保留未证项。含 NUL 的文件及子模块指针需要专项处置。生成物不能静默忽略。

## 核对回执

示例假设一个文件、一个变更块和两条已核实要求 R1、R2。用 collect 返回的 candidate 和 items 中的实际 ID 替换占位符。按本次清单增减，不能把需求名当作 ID。仅为已核实项填回执。只读任务用标准输入传递回执，不在项目中写文件。

```bash
printf '%s' "$REPORT" | python3 -I -B "$R" verify --target refs/remotes/origin/main --spec docs/spec.md --requirement R1 --requirement R2
```

`REPORT` 为回执对象。verify 必须重复采集参数，重算清单并检查主责、回执、证据字段和候选。退出码非零表示存在缺口或无法核对。`records_complete` 只表示记录齐全。证据真实性、规格完整性、跨模块行为和阻塞裁决由主审负责。

## 轻量审核

主审独自完成低风险改动，且所有列出的 ID 共享同一份证据时，可用简写代替 assignments 和 receipts。把下列对象传入 verify。仍需逐项确认 ID，遗漏不会自动补齐。不同依据、分组或替代验证混用时采用完整格式。

```json
{"candidate":"<当前摘要>","single":{"ids":["<文件ID>","<块ID>","<R1ID>","<R2ID>"],"status":"reviewed","standards":"仅改展示文案，符合项目词表","specification":"R1 标题和 R2 副标题符合已确认文案","evidence":"标题与副标题的页面快照"}}
```

## 分组与核对

先按清单分配唯一主责。把实际回执和原分配合在一个 JSON 对象中，通过标准输入交给 verify。可以按共同证据分组，不同结论分开写。

```json
{
  "candidate": "<当前摘要>",
  "assignments": [{"unit":"状态转换","ids":["<文件ID>","<块ID>","<R1ID>","<R2ID>"]}],
  "receipts": [{
    "candidate":"<当前摘要>","unit":"状态转换","ids":["<文件ID>","<块ID>","<R1ID>","<R2ID>"],
    "status":"reviewed","standards":"项目规范第 3 节，已核对异常路径",
    "specification":"R1 取消后不扣款，R2 重试不重复扣款","evidence":"状态转换函数及取消后重试用例"
  }]
}
```

`alternative` 还须提供 `reason` 和实际替代验证证据。保留发现、阻塞和集成结论供主审核实。确需落盘时仅使用获准的位置，避免未跟踪报告改变候选。

## 有条件地复用旧证据

将前一次 collect 的完整输出赋给 `PREVIOUS`。

```bash
printf '%s' "$PREVIOUS" | python3 -I -B "$R" delta --target refs/remotes/origin/main --spec docs/spec.md --requirement R1 --requirement R2
```

`delta` 列出新增、移除、相同 ID 和候选字段变化。HEAD 变化时另列两次提交树的直接差异。文件内容变化后，原文件下的块会重新编号。工作区变化结合前后两份清单查看。目标、规格、公共契约或调用环境变化时，即使 ID 相同也要检查证据适用性。详见[评审剧本](../skills/delivery-mode/playbooks/review.md)。

只使用来自同一交付、来源可信、能定位到实际审核记录的材料。摘要不能证明来源真实。清单版本 2 为文本块增加内容签名。旧版清单不能直接用于 reuse，缺少有效记录时保留缺口，评审预算不重置。

1. 先用 delta 核对变化。目标推进时另看 `target_delta`，即旧目标到新目标的差异。检查目标新增的调用方、配置和集成冲突。不能用分支差异未变证明合并兼容。
2. 将旧 collect 对象放入 `previous`，旧 verify 输入放入 `report`，可以只有部分回执。第一次省略 `confirm`。把整个 JSON 对象作为 `REQUEST` 从标准输入传入，命令参数仍按当前候选提供。下面假设沿用 R1 和 R2，进入 G3 时加入已经核实的远端来源。
3. `needs_review` 是缺少有效匹配的当前项。`needs_confirmation` 从当前 ID 映射到旧 ID。仅匹配有回执的相同 ID，或同一层、路径、模式下变更前后内容均相同且两边唯一的块。块位置变化、上下文变化都可能影响语义。核对 `removed` 中的旧 ID 时区分重新编号与真实删除。
4. 核实每项原证据、规则、调用关系、风险和失效条件。适用的项才写入 `confirm`，按同一理由分组。每组给出当前 `candidate`、旧摘要 `previous`、原样返回的 `changed_fields` 数组、当前 `ids` 和具体 `reason`。变更了规格或验收时先重核受影响要求。内容相同不能证明本轮测试已经运行。
5. 再运行 reuse。输出 `draft` 只包含已确认的记录及上一轮出处。按 `missing` 完成剩余分配和实际审核，合并后将 draft 本身交给 verify。新加入的待推提交逐项检查。保留旧记录以便追溯。任何一步都不继承操作授权。

```bash
printf '%s' "$REQUEST" | python3 -I -B "$R" reuse --target refs/remotes/origin/main --source refs/remotes/origin/topic --spec docs/spec.md --requirement R1 --requirement R2
```

确认项示例只适用于目标与 HEAD 未变、首次增加来源历史的场景。程序检查两个摘要、变化字段和匹配关系。主审负责核实理由，不得填通用占位语。

```json
{"candidate":"<本轮摘要>","previous":"<上轮摘要>","changed_fields":["source","source_ref"],"ids":["<当前块ID>"],"reason":"仅增加待推历史清单，目标、提交树、规则与消费者未变，原文案对照仍适用"}
```

## 批次清单

仅分批或显式整审时使用。以下是主审调用工具的参数，日常用户只需指定交付目标。单批旧命令保持原义。先从已确认方案提取全部业务验收编号，再从计划和有效交接判定适用性。可用重复的 `--spec` 同时绑定方案与计划。不要把缺失实现反推成延期。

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

`meta.acceptance` 记录身份和分类，进入候选摘要。分批不裁剪任何文件、块或提交。verify、delta、reuse 和 G3 都要带上当前范围参数。切换批次、改分类或切到整审后，不迁移旧验收回执，文件证据仍可核实适用性后复用。用 delta 的 removed_requirements 排查消失的业务编号。缺少移除依据时不得宣称完整通过。`--all` 将全部业务编号纳入检查，不接受分批分类参数。提前整审时，在报告中区分尚未到期和已违约的要求。未到期不算缺陷，未完成的最终场景不能标为验收通过。检查各批实际交付候选和集成结果，不能仅凭当前分支清单推断全项目已验收。

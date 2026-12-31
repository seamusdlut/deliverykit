# 多机器安装与迁移

## 首次使用

准备 macOS 或 Linux、Python 3.9 及以上版本、系统时区库和 Git。把 DeliveryKit 放在长期保留的位置，技能软链接会指向这里。在 DeliveryKit 根目录运行安装命令。

```bash
python3 -I -B tools/bootstrap.py
```

macOS 也可双击 `Install-DeliveryKit.command`。安装程序先查找上游仓库，按需下载依赖，再校验版本锁并离线检查技能入口、产品文档引用与评测资源。通过后，它会在 `~/.agents/skills` 创建两个手动入口，记录本机启用时间并检查安装结果。

- 只用 Qoder 专用目录时，运行 `python3 -I -B tools/bootstrap.py --host qoder`。
- 安装到多个目录时，重复指定 `--host`。`shared` 和 `codex` 指向同一目录，只安装一次。
- 遇到同名文件或其他工具创建的链接时，先核实来源。安装程序不会覆盖或接管它们，也不会修改其他项目、全局权限或 Hook。
- 网络中断后可重试。已下载完整的依赖会继续使用。

## 本机差异

默认无需配置。要调整路径、时区或安装目录，把[示例配置](../../deliverykit.example.json)复制为根目录下的 `.deliverykit.local.json`，再修改对应字段。

```json
{
  "hosts": ["shared"],
  "timezone": "Asia/Shanghai",
  "upstreams": {"pstack": "../pstack"},
  "tools": {"git": "auto", "python": "auto"}
}
```

- 每个上游独立查找，先看显式路径，再查同级同名且 origin 匹配的 Git 仓库，最后查 .upstreams 下的托管裸仓库。相对路径从 DeliveryKit 根解析。显式路径错误直接报错，不悄悄换来源。
- 可选的 [Python 和 Java 自查设置](local-complexity.md#保存个人偏好和复核结论)由 complexity.py configure 写入同一文件的 complexity 字段。doctor 只检查已配置路径是否可执行，失效路径不影响其他功能。迁移包不含设置和处置记录。
- 外部仓库只读，必须已有锁定提交。若缺对象，在获准后单独更新该仓库，或配置到另一份完整的同源仓库。仅接受指定 GitHub 仓库的标准 HTTPS 或 git@github.com 地址。托管下载使用固定 HTTPS 地址，不继承个人 Git 配置。
- Git 默认从系统标准搜索路径解析。需要其他位置时填写可信可执行文件的绝对路径。Python 默认使用启动解释器，配置值用于测试子进程。首次启动仍需手动使用可用的 Python。不要使用他人提供的本机配置。
- 离线环境先准备完整的上游 Git 对象和正确 origin，然后运行 `python3 -I -B tools/bootstrap.py --offline`。缺对象时直接报错。只有源文件的压缩包不能代替 Git 对象。
- 不同步 .deliverykit.local.json、.upstreams、.deliverykit、凭据和原始日志。真实会话保留在业务项目授权的本机位置，不放进此仓库。迁移时通过 Git 同步源文件或使用产品包，不整目录拷贝本机状态。

## 后续维护

下表中的子命令接在 `python3 -I -B tools/bootstrap.py` 后面。

| 子命令 | 作用 |
|---|---|
| check | 离线核对上游、技能、文档和评测题库，不安装或修改链接 |
| doctor | 只读检查 CLI、Git、时区、上游校验、软链接及重复入口。找不到 CLI 不代表没装 IDE |
| install | 对已有依赖校验后安装。重复执行不重置相同快照的启用时间 |
| sync | 在另一台机器更新 DeliveryKit 后执行。按已确认的锁补齐托管依赖，完成产品自检后刷新现有安装记录，不改锁或新增技能链接 |
| upgrade | 刷新托管来源并比较，查询远端引用。加 --offline 仅比较本地。候选制作和激活必须另行执行 |
| uninstall | 只删除目标目录中指向当前仓库的自有绝对软链接。移除共享链接会同时影响读取它的所有工具 |

单入口仍可用 `python3 -I -B tools/install.py install delivery-mode --host shared`。移除时把 install 改成 remove。如果移动仓库，先从原位置卸载，再移动并重新安装。旧位置不可用时先核实失效链接的所有者，工具不会代删。

共享链接会直接反映工作树里的内容。升级前结束或暂停旧任务，在独立目录验证候选后再更新常用目录。sync 不负责拉取 DeliveryKit 自身或发布变更。Git 无法访问或没有远端时，也可以离线运行现成版本。

## 迁移包

首次使用时将可信的 deliverykit.tar.gz 解压到空目录，再按首次使用步骤初始化。产品包不含个人设置和上游 Git 对象，完全离线安装需事先准备锁定对象。

更新已有安装时，先暂停使用这些技能的任务，备份旧目录。将新版解压到单独的空目录，核对来源和内容后，在原安装路径替换产品目录 tools、skills、adapters、docs 和包内根文件。整目录替换可清除旧版遗留的脚本。原地保留 `.deliverykit.local.json`、`.deliverykit/` 和 `.upstreams/`，不要把另一台机器的本地状态覆盖进来。

在原安装路径执行同步和诊断。以下命令适用于默认共享目录或本机配置已保存正确 `hosts` 的安装。已有全部锁定对象时可给 sync 加 `--offline`。

```bash
python3 -I -B tools/bootstrap.py sync
python3 -I -B tools/bootstrap.py doctor
```

如果安装时用命令行指定了宿主，更新时沿用相同的 `--host` 参数。多个目录可重复指定。只安装到 Qoder 专用目录时执行以下两条命令。

```bash
python3 -I -B tools/bootstrap.py sync --host qoder
python3 -I -B tools/bootstrap.py doctor --host qoder
```

若提示缺少入口，先核对诊断的宿主与安装目录是否一致。确认更新失败后暂停使用，恢复备份并按原版本重新同步。

## 可选的 pstack 原生入口

**日常交付保留默认安装即可。** `bootstrap` 只注册 `delivery-mode` 和 `automate-delivery`。需要在普通对话中直接调用 pstack 时，再选独立入口。这里的“开启”指注册为可手动调用的技能，不改变自动触发设置，也不授予操作权限。

| 选择 | 适合谁 | 怎么装 |
|---|---|---|
| [推荐安装](#推荐安装) | 经常打磨需求、确认理解或简化表达 | [手动添加](#手动添加与移除)前三个入口。`unslop` 可选下方适配组 |
| [按需安装](#按需安装) | 有明确的专项任务，且能满足依赖和权限要求 | 偶尔用时直接指向上游 `SKILL.md`，高频使用再建立链接 |
| [暂不建议独立安装](#暂不建议独立安装) | 已用 DeliveryKit 管理流程、审核和复盘 | 保留现有入口，避免同一任务重复执行两套流程 |

从旧版升级时，在原安装目录运行 `python3 -I -B tools/bootstrap.py install --offline`（专用目录加 `--host qoder`）。安装器只清理指向本仓库旧路径的失效链接，保留 pstack 和其他来源的同名入口。重新打开会话后使用新名称。

以下清单按 [pstack 锁定提交 `8b6f0a1f`](https://github.com/backnotprop/pstack/tree/8b6f0a1f7f2bb11009816b76701f03ed5ebb56c7/skills) 的 36 个非原则入口和 24 个原则入口整理。DeliveryKit 内部按需读取 19 段 pstack 方法和 24 条原则，无需注册对应入口。更新 [upstream.lock](../../upstream.lock) 时，按新提交中的 `skills/*/SKILL.md` 复核清单与依赖。

**怎么看融合标记**　36 个非原则入口中，有 13 个已融入 DeliveryKit。表中的“交付”指 `delivery-mode`，“复盘”指 `automate-delivery`。点击名称可查看触发规则。

- **已融入**表示默认入口已引用表中列出的方法。只需这部分能力就不用另装。要直接运行原生技能的其他步骤，再按安装建议选择。
- **未引用**表示默认入口没有直接读取该技能的原文。即使已有相似能力，如流程调查与 `how`，也按未引用标记。
- `unslop` 和 `automate-me` 另有[独立适配入口](#个人模式与文字校对)。例如，复盘会借用 `automate-me` 的历史分析方法，起草个人模式仍需单独调用它。

### 个人模式与文字校对

`install pstack` 只安装 `automate-me` 和 `unslop` 两个适配入口，不能单选。只想在交付流程中润色文档时无需安装。准备好锁定依赖后，在 DeliveryKit 根目录执行。macOS 也可双击 Install-Pstack-Entries.command。默认使用共享目录，只有 Qoder 无法发现共享入口时才改用 `--host qoder`，避免重复注册。

```bash
python3 -I -B tools/install.py install pstack
python3 -I -B tools/install.py doctor pstack
```

两条链接分别指向 adapters/automate-me 和 adapters/unslop，入口显式加载锁定原文，无须安装 poteto-mode。已有同名原生链接时停止、不覆盖。移除本组用 `python3 -I -B tools/install.py remove pstack`，与 bootstrap 的两个交付入口分开管理。迁移前移除旧链接，新机器重新安装。

- Codex 输入 `$automate-me 只通过访谈起草我的个人模式，不写文件`。
- Qoder 输入 `/automate-me 基于我指定的本项目会话分析工作习惯，目标是 delivery-mode，只给建议差异`。如需分析原文，请明确文件、时间窗口和允许读取用户原文的范围。无日志时可直接访谈。
- 润色用 `/unslop` 或 `$unslop`。量化交付复盘仍选 automate-delivery。查看[日志格式与边界](host-compatibility.md#复盘的兼容范围)。

直接软链接上游同名技能会跳过此适配，且跟随工作树更新。两种安装方式选其一。

### 推荐安装

| 原生入口 | DeliveryKit 融合情况 | 什么时候用 | 为什么值得单独保留 |
|---|---|---|---|
| `sharpen` | 未引用 | 有了想法，准备发出任务 | 补齐专业方法、证据和验收条件，只改写提示词，不执行任务 |
| `in-your-own-words` | 未引用 | 需求复杂，担心 AI 理解有偏差 | 先复述目标与问题，方便在实施前发现误读 |
| `bro` | 未引用 | 上一条回复术语多、难理解 | 用日常语言重述上条回复，适合快速理解 |
| `unslop` | **已融入** · [交付](../../skills/delivery-mode/SKILL.md) · 正式文稿、长报告及点名润色 | 方案、报告或说明有空话和重复 | 可在交付流程之外单独润色指定文本，保留原意和风险限定 |

### 按需安装

**理解需求、代码与历史**

| 原生入口 | DeliveryKit 融合情况 | 什么时候用 | 使用条件与边界 |
|---|---|---|---|
| `reframe` | 未引用 | 找到专业术语，借鉴相邻领域的做法 | 需要联网核实来源，先确认哪些材料可以用于外部查询 |
| `how` | 未引用 | 解释模块职责、调用链和分层 | 可能委派调查。普通流程查询用 `delivery-mode` 即可 |
| `why` | **已融入** · [交付](../../skills/delivery-mode/playbooks/investigate.md) · 追溯设计动机 | 追溯设计取舍和回归原因 | 需要提交历史或 PR 讨论 |
| `teach` | 未引用 | 将运行方式和设计原因合成一份讲解 | 会结合 `how` 和 `why`，只查单点时用对应入口 |
| `ketchup` | 未引用 | 汇总本轮进度和等你拍板的事项 | 依赖 `bro`，查询 PR 或 CI 还需对应权限 |
| `recall` | 未引用 | 从历史对话、当前状态和既有记录恢复工作背景 | 先限定项目、历史材料和访问范围。已有交接时优先用交付调查 |
| `poteto-help` | 未引用 | 查询 pstack 用法、选择技能或剧本 | 只问用法。直接委托工作可能转入 `poteto-mode` |

**设计、开发与审核**

| 原生入口 | DeliveryKit 融合情况 | 什么时候用 | 使用条件与边界 |
|---|---|---|---|
| `architect` | **已融入** · [交付](../../skills/delivery-mode/standards/design/architecture.md) · 跨模块设计与状态归属 | 比较模块划分、接口与状态归属 | 大型设计可能转入 `arena`，先核对委派条件 |
| `tdd` | 未引用 | 用失败测试驱动实现或缺陷修复 | 需要明确的测试路径和写入授权。已有同名技能时只选一个来源 |
| `typescript-best-practices` | 未引用 | 专项检查 TypeScript 或 TSX 代码 | 先与项目规范和现有静态检查核对，避免重复约束 |
| `interrogate` | **已融入** · [交付](../../skills/delivery-mode/playbooks/review.md) · 评审时判定问题是否已复现 | 对争议设计或补丁寻求独立反例 | 原版引用 `in-your-own-words` 和 `arena`，可能创建工作树、派工和运行代码。只读分支审核用 `delivery-mode cr` |
| `blast-radius` | **已融入** · [交付](../../skills/delivery-mode/playbooks/review.md) · 跨边界或高风险变更的影响分析 | 验证改动对其他模块和消费者的影响 | 可能编写并运行验证脚本，涉及 `arena`、`how`、`why`、`unslop` |
| `benchmark-checklist` | 未引用 | 判断性能对比是否可信 | 需要可重复的基线、相同工作量和真实测量 |
| `statechart` | 未引用 | 检查 TLA+ 模型或 Lean 4 证明，生成 Mermaid 图 | 需要对应模型、证明文件与本地验证工具 |

**写作、个人模式与项目维护**

| 原生入口 | DeliveryKit 融合情况 | 什么时候用 | 使用条件与边界 |
|---|---|---|---|
| `technical-writing` | **已融入** · [交付](../../skills/delivery-mode/documentation.md) · 技术文档、方案、PR 与提交说明 | 独立编写或审核指南、RFC、README 和 PR 说明 | 只改表达可用 `unslop` |
| `automate-me` | **已融入** · [复盘](../../skills/automate-delivery/SKILL.md) · 仅提取历史行为线索 | 通过访谈或指定历史材料起草个人模式 | 优先用[适配入口](#个人模式与文字校对)。只复盘交付用 `automate-delivery` |
| `correct` | **已融入** · [复盘](../../skills/automate-delivery/SKILL.md) · 重复错误归因；[交付](../../skills/delivery-mode/playbooks/implement.md) · 采纳后验证防护 | 独立排查反复出现的工程错误并建立防护 | 原版涉及修复、提交和规则表维护。只要候选时用 `automate-delivery` |
| `show-me-your-work` | 未引用 | 长任务需要逐条保存决策、理由和证据 | 会写 TSV 文件，先确认保存位置和提交范围 |
| `create-verification-skill` | **已融入** · [交付](../../skills/delivery-mode/standards/frontend/verification.md) · 仅复用验证入口调查 | 为项目建立按用户路径操作应用的验证技能 | 需写入项目并运行应用，先准备隔离数据 |
| `maintain-verification-skill` | 未引用 | 更新已有验证技能和功能清单 | 涉及并行检查、实际操作应用，可能创建 PR，逐项核对授权 |
| `create-formal-verification-skill` | 未引用 | 为高风险且难用普通测试覆盖的逻辑创建形式化验证技能 | 先选定验证目标、工具和允许写入的目录 |
| `maintain-formal-verification-skill` | 未引用 | 代码变化后更新模型、验证程序或性质并重跑 | 依赖已有验证资产，核对原契约，避免跟着错误实现改预期 |

### 暂不建议独立安装

以下建议针对日常使用 DeliveryKit 的环境。确有专项需求时，先确认与现有流程的分工、执行成本和操作权限。

| 原生入口 | DeliveryKit 融合情况 | 功能与不建议常驻的原因 | 建议做法 |
|---|---|---|---|
| `poteto-mode` | **已融入** · [交付](../../skills/delivery-mode/SKILL.md) · 调查、实施拆分、原型、分批计划、视觉等价验证；[复盘](../../skills/automate-delivery/rules.md) · `eval` 对照评估 | 完整个人研发模式，会引入另一套任务路由与交付流程 | 用 `delivery-mode` 统一编排 |
| `setup-pstack` | 未引用 | 为各角色配置模型和推理预算，会写入持续生效的规则 | 仅在独立使用 pstack 时配置 |
| `figure-it-out` | 未引用 | 为复杂迁移等任务另建执行计划、实验循环与决策记录 | 优先用现有设计、分批计划与验收流程 |
| `reflect` | **已融入** · [复盘](../../skills/automate-delivery/SKILL.md) · 筛选长期有效的改进建议 | 从当前会话提炼技能修改，原版涉及读取完整记录和修改副本 | 用 `automate-delivery` 先提出候选 |
| `no-prose` | **已融入** · [复盘](../../skills/automate-delivery/rules.md) · `audit` 清点并分类规则 | 审计并删减规则，原版包含改代码、删除文本和多轮盲测 | 用 `automate-delivery audit` 审计，另用 `automate-delivery eval` 评估 |
| `no-comments` | **已融入** · [交付](../../skills/delivery-mode/playbooks/implement.md) · 把已核实的注释约束落实到类型、校验或测试 | 原生入口会派工清理注释 | DeliveryKit 仅取约束表达建议，遵守项目注释规范 |
| `arena` | 未引用 | 并行产生多个候选，再择优组合，增加模型和隔离环境成本 | 只在高价值方案确需竞争时评估 |
| `swarm` | 未引用 | 批量派发并行任务并汇总结果 | 先明确分工、授权和资源预算，避免重复审核 |
| `ketchup-video` | 未引用 | 将进度制成字幕视频，需要处理截图、录屏等材料 | 日常使用 `ketchup` 或文字进度摘要 |
| `make-bot-ui` | 未引用 | 为 Grok Bot 构建 Webhook 界面，涉及密钥与网络访问 | 仅在对应集成项目中评估 |
| 24 个 `principle-*` 入口 | **已融入** · [交付](../../skills/delivery-mode/principles.md)按情境读取全部 24 条原则 | 单独注册会增加选择负担 | 任务中直接说 `premise`、`subtract`、`experience` 等[原则别名](../../skills/delivery-mode/principles.md) |

### 手动添加与移除

偶尔使用时，可以直接指定已核对的上游 SKILL.md。需要常驻命令时，从 DeliveryKit 根目录运行以下示例。示例默认使用同级 pstack 工作树，也可把 PSTACK 设为其他工作树的绝对路径。如果本机只有托管裸仓库，先执行下面这段命令建立独立检出，无需修改现有上游分支。

```bash
export PSTACK="$PWD/.deliverykit/pstack-native"
git clone --no-checkout "$PWD/.upstreams/pstack" "$PSTACK" &&
git -C "$PSTACK" checkout --detach "$(python3 -c 'import json; print(json.load(open("upstream.lock"))["sources"]["pstack"]["commit"])')"
```

下面的脚本只添加三个推荐的文字辅助入口。单用原生版本时可自行在列表中补上 unslop。只装部分时，删去 `set --` 行中不需要的名称，至少保留一个。按需安装其他入口时，先按上表核对依赖和许可，再将该行换成所选名称及必要依赖。脚本只创建链接，不自动解析依赖。Qoder 专用目录可先执行 `export SKILLS_DIR="$HOME/.qoder/skills"`。

```bash
(
  set -eu
  src="$(cd "${PSTACK:-../pstack}" && pwd -P)"
  dst="${SKILLS_DIR:-$HOME/.agents/skills}"
  set -- sharpen in-your-own-words bro
  expected="$(python3 -c 'import json; print(json.load(open("upstream.lock"))["sources"]["pstack"]["commit"])')"
  test "$(git -C "$src" rev-parse HEAD)" = "$expected" || { echo "工作树版本与锁不符"; exit 1; }
  test -z "$(git -C "$src" status --porcelain -- skills)" || { echo "上游技能有本地改动"; exit 1; }
  for name in "$@"; do
    test -f "$src/skills/$name/SKILL.md"
    if test -e "$dst/$name" || test -L "$dst/$name"; then
      test "$(readlink "$dst/$name" || true)" = "$src/skills/$name" || { echo "已有同名入口 $name"; exit 1; }
    fi
  done
  mkdir -p "$dst"
  for name in "$@"; do
    test -L "$dst/$name" || ln -s "$src/skills/$name" "$dst/$name"
  done
)
```

以上脚本可用 Bash 或 Zsh 执行。Codex 用 `$sharpen` 或 `$in-your-own-words`，Qoder 用 `/sharpen` 或 `/in-your-own-words`。新会话检查入口，Qoder CLI 还可运行 `qodercli skills list`。直接调用上游入口不自动加载 DeliveryKit 的授权表或评审流程。

安装时检查版本，之后软链接随该工作树变化。使用独立检出时，sync 不会自动改变其版本。换机器需另行添加。bootstrap 的卸载只处理两个自有入口。卸载辅助入口前用 readlink 核对目标，确认是自己建立的链接再用 unlink 删除该链接，保留源目录。

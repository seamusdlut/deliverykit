# 多机器安装与迁移

## 首次使用

准备 macOS 或 Linux、Python 3.9 及以上版本、系统时区库和 Git。把 DeliveryKit 放在长期保留的位置，技能软链接会指向这里。在 DeliveryKit 根目录运行安装命令。

```bash
python3 -I -B tools/bootstrap.py
```

macOS 也可双击 `Install-DeliveryKit.command`。安装程序先查找上游仓库，按需下载依赖，再校验版本锁并运行离线测试。通过后，它会在 `~/.agents/skills` 创建两个手动入口，记录本机启用时间并检查安装结果。

- 只用 Qoder 专用目录时，运行 `python3 -I -B tools/bootstrap.py --host qoder`。
- 安装到多个目录时，重复指定 `--host`。`shared` 和 `codex` 指向同一目录，只安装一次。
- 遇到同名文件或其他工具创建的链接时，先核实来源。安装程序不会覆盖或接管它们，也不会修改其他项目、全局权限或 Hook。
- 网络中断后可重试。已下载完整的依赖会继续使用。

## 本机差异

默认无需配置。要调整路径、时区或安装目录，把[示例配置](../deliverykit.example.json)复制为根目录下的 `.deliverykit.local.json`，再修改对应字段。

```json
{
  "hosts": ["shared"],
  "timezone": "Asia/Shanghai",
  "upstreams": {"pstack": "../pstack"},
  "tools": {"git": "auto", "python": "auto"}
}
```

- 每个上游独立查找，先看显式路径，再查同级同名且 origin 匹配的 Git 仓库，最后查 .upstreams 下的托管裸仓库。相对路径从 DeliveryKit 根解析。显式路径错误直接报错，不悄悄换来源。
- 外部仓库只读，必须已有锁定提交。若缺对象，在获准后单独更新该仓库，或配置到另一份完整的同源仓库。仅接受指定 GitHub 仓库的标准 HTTPS 或 git@github.com 地址。托管下载使用固定 HTTPS 地址，不继承个人 Git 配置。
- Git 默认从系统标准搜索路径解析。需要其他位置时填写可信可执行文件的绝对路径。Python 默认使用启动解释器，配置值用于测试子进程。首次启动仍需手动使用可用的 Python。不要使用他人提供的本机配置。
- 离线环境先准备完整的上游 Git 对象和正确 origin，然后运行 `python3 -I -B tools/bootstrap.py --offline`。缺对象时直接报错。只有源文件的压缩包不能代替 Git 对象。
- 不同步 .deliverykit.local.json、.upstreams、.deliverykit、凭据和原始日志。真实会话保留在业务项目授权的本机位置，不放进此仓库。迁移时通过 Git 同步源文件或使用干净的源码包，不整目录拷贝本机状态。

## 后续维护

下表中的子命令接在 `python3 -I -B tools/bootstrap.py` 后面。

| 子命令 | 作用 |
|---|---|
| doctor | 只读检查 CLI、Git、时区、上游校验、软链接及重复入口。找不到 CLI 不代表没装 IDE |
| install | 对已有依赖校验后安装。重复执行不重置相同快照的启用时间 |
| sync | 在另一台机器更新 DeliveryKit 后执行。按已确认的锁补齐托管依赖、测试并刷新现有安装记录，不改锁或新增技能链接 |
| upgrade | 刷新托管来源并比较，查询远端引用。加 --offline 仅比较本地。候选制作和激活必须另行执行 |
| uninstall | 只删除目标目录中指向当前仓库的自有绝对软链接。移除共享链接会同时影响读取它的所有工具 |

单入口仍可用 `python3 -I -B tools/install.py install delivery-mode --host shared`。移除时把 install 改成 remove。如果移动仓库，先从原位置卸载，再移动并重新安装。旧位置不可用时先核实失效链接的所有者，工具不会代删。

共享链接会直接反映工作树里的内容。升级前结束或暂停旧任务，在独立目录验证候选后再更新常用目录。sync 不负责拉取 DeliveryKit 自身或发布变更。Git 无法访问或没有远端时，也可以离线运行现成版本。

## 迁移包

运行 `python3 -I -B tools/package.py` 生成 dist/deliverykit.tar.gz。包含工作流、适配器、工具、锁文件、说明和指定的合成测试样例。只适合传递经过核查的源码，打包前确保代码和文档中没有本机私密信息。解压后进入 deliverykit，按首次使用步骤初始化。迁移包不含上游 Git 对象，不能单独满足完全离线的新机器。

## 可选的 pstack 原生入口

**默认只安装两个交付入口。** `bootstrap` 只安装 DeliveryKit 自有的 `delivery-mode` 和 `automate-delivery`。需要在普通对话中单独调用辅助能力时，再按需添加下列入口。只使用交付流程时，保留默认安装即可。

从旧版升级时，在原安装目录运行 `python3 -I -B tools/bootstrap.py install --offline`（专用目录加 `--host qoder`）。安装器只清理指向本仓库旧路径的失效链接，保留 pstack 和其他来源的同名入口。重新打开会话后使用新名称。

DeliveryKit 已从 pstack 的 9 个技能和 3 个剧本中选取 13 段方法引用，并按需读取 24 条原则。内部引用不会注册独立命令。下面按使用场景列出常用入口，完整技能清单以锁定提交的 pstack README 为准。

### 个人模式与文字校对

准备好锁定依赖后，在 DeliveryKit 根目录执行。macOS 也可双击 Install-Pstack-Entries.command。默认使用共享目录，只有 Qoder 无法发现共享入口时才改用 `--host qoder`，避免重复注册。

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

| 原生入口 | 什么时候用 | 为什么值得单独保留 |
|---|---|---|
| `sharpen` | 有了想法，准备发出任务 | 补齐专业方法、证据和验收条件，只改写提示词，不执行任务 |
| `in-your-own-words` | 需求复杂，担心 AI 理解有偏差 | 先复述目标与问题，方便在实施前发现误读 |
| `bro` | 上一条回复术语多、难理解 | 用日常语言重述上条回复，适合快速理解 |
| `unslop` | 方案、报告或说明有空话和重复 | 可在交付流程之外单独润色指定文本，保留原意和风险限定 |
| `reframe` | 不确定问题的专业叫法，想借鉴其他领域 | 给出候选概念、区别和可核查来源。原生流程需要联网查证，离线或涉及敏感材料时可跳过 |

### 按需安装

| 原生入口 | 适用场景 | 安装前检查 |
|---|---|---|
| `automate-me` | 创建或更新个人 `-mode` 技能，可与交付复盘 `automate-delivery` 共存 | 核对技能编写工具、unslop 和日志访问范围，写入前确认目标，避免覆盖现有模式 |
| `correct` | 独立排查仓库内反复出现的错误，可按需安装。交付流程已内置归类与验证方法 | 原生流程包含实际修复、提交和规则表维护。先核对写入与提交范围，同一任务不重复运行两套流程 |
| `how` | 解释模块如何运行、职责归属和调用路径 | 原生流程可能委派只读调查。日常查询可直接用 delivery-mode 的调查剧本 |
| `why` | 追溯设计原因和历史取舍 | 需要提交记录或 PR 讨论。交付流程已按需读取，频繁独立追溯时再装 |
| `interrogate` | 对有争议的设计或补丁做独立复现。内置评审已引用运行结果判据，无需为此安装原生入口 | 核对 `in-your-own-words` 和 `arena` 引用。可能创建工作树、派工、写入并运行代码。不能当纯只读入口或绕开评审预算 |
| `blast-radius` | 检查跨模块改动会破坏什么 | 原版配合 `arena`、`how`、`why`、`unslop`，可能编写和执行验证脚本。常规 CR 优先用内置影响分析 |
| `architect` | 独立比较架构设计和状态归属 | 大型或争议设计可能转入 `arena`，先核对委派条件 |
| `ketchup` | 长任务中途查看进展与待决定事项 | 依赖 `bro`，查询 PR 或 CI 状态需具备对应读取权限 |
| `benchmark-checklist` | 比较性能方案或发布性能数字 | 需要可重复的基线和实际测量，普通状态查询无需安装 |

### 暂不建议独立安装

| 原生入口 | 原因 | 建议做法 |
|---|---|---|
| `poteto-mode` | 会引入另一套任务路由、授权和交付流程 | 用 `delivery-mode` 统一编排 |
| `reflect` | 复盘已引用所需方法，原生流程还可能进入实际修改 | 用自有 `automate-delivery` 先产出候选，另行授权采纳 |
| `arena`、`swarm` | 多方案竞争或分片派工会增加成本和协调要求 | 仅在明确需要并行任务或上表依赖时评估，安装不代表授权执行 |
| 24 个 `principle-*` 入口 | 已由个人模式按信号读取，逐项注册会增加选择负担 | 任务中直接说 `premise`、`subtract`、`experience` 等[原则别名](../skills/delivery-mode/principles.md) |

### 手动添加与移除

偶尔使用时，可以直接指定已核对的上游 SKILL.md。需要常驻命令时，从 DeliveryKit 根目录运行以下示例。示例默认使用同级 pstack 工作树，也可把 PSTACK 设为其他工作树的绝对路径。如果本机只有托管裸仓库，先执行下面这段命令建立独立检出，无需修改现有上游分支。

```bash
export PSTACK="$PWD/.deliverykit/pstack-native"
git clone --no-checkout "$PWD/.upstreams/pstack" "$PSTACK" &&
git -C "$PSTACK" checkout --detach "$(python3 -c 'import json; print(json.load(open("upstream.lock"))["sources"]["pstack"]["commit"])')"
```

下面的脚本添加四个辅助入口，假定 unslop 已通过适配组安装。单用原生版本时可自行在列表中补上 unslop。只装部分时，删去 `set --` 行中不需要的名称，至少保留一个。按需安装其他入口时，先按上表核对依赖和许可，再将该行换成所选名称及必要依赖。脚本只创建链接，不自动解析依赖。Qoder 专用目录可先执行 `export SKILLS_DIR="$HOME/.qoder/skills"`。

```bash
(
  set -eu
  src="$(cd "${PSTACK:-../pstack}" && pwd -P)"
  dst="${SKILLS_DIR:-$HOME/.agents/skills}"
  set -- sharpen in-your-own-words bro reframe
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

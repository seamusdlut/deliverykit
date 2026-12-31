# B1 本地工具验证

2026-12-30，macOS。结论为可进入 B2 受限实现。能复用现有扫描工具，尚不能承诺完整函数覆盖或任意版本间的自动配对。这里只记录合成输入及可复用结论。独立工程的版本、路径、性能与复核结果留在本机。

## 复验入口

使用临时虚拟环境中的 Python 3.9.6、Lizard 1.26.2、Ruff 0.17.8，以及 JDK 25.0.3、PMD / CPD 7.23.0。对照工具为 Python 3.13 的 ast 和 JDK 自带 JavacTask.parse（-proc:none、--release 17，只解析，不编译或执行项目）。工具均从项目外启动。PMD 发行包 SHA-256 与官方附件列表一致。

以下在隔离副本根目录执行，四个变量指向可信可执行文件或固定规则文件的绝对路径。py 和 java 仅含本次入选的普通源码。Lizard 命令示例只传两个文件，多文件用参数数组按系统长度分批。Ruff 目标版本随输入确定，Java 使用 17。

```bash
"$LIZARD" --csv --no-gitignore py/A.py py/B.py
"$LIZARD" --csv --no-gitignore java/A.java java/B.java
"$RUFF" check --isolated --no-cache --target-version py311 --select F821,F823,B006,B012 --output-format json py
"$PMD" check --no-cache -R "$RULES" --use-version java-17 -f json -d java
"$PMD" cpd --minimum-tokens 100 --language python --format xml --dir py
"$PMD" cpd --minimum-tokens 100 --language java --format xml --dir java
```

RULES 内容如下。B1 只在临时目录生成，B2 再验证打包。

```xml
<ruleset name="B1" xmlns="http://pmd.sourceforge.net/ruleset/2.0.0">
  <description>B1</description>
  <rule ref="category/java/errorprone.xml/EqualsNull"/>
  <rule ref="category/java/errorprone.xml/ReturnFromFinallyBlock"/>
  <rule ref="category/java/errorprone.xml/EmptyCatchBlock"/>
</ruleset>
```

## 实测矩阵

| 输入 | 观察 | B2 处理 |
|---|---|---|
| Python 静态方法带装饰器、async、内嵌函数和顶层函数 | Ruff 退出 0。Lizard 报 outer、outer.inner、simple，CC 分别 2、2、1。outer 从 def 行开始，未含上一行装饰器 | 装饰器单独改动不能只依赖函数行区间，无法映射时报告缺口 |
| 同一文件两个类各定义 save(self) | 两条 CSV 均为 save( self )，不带类名 | 相同长名不能证明身份，无法区分则不自动配对或静默 |
| Python 泛型函数 ident[T] | Ruff 用 py311 返回 invalid-syntax，py312 退出 0 | 记录目标版本，不把版本不匹配自动当作代码缺陷 |
| Java 普通构造器、f(int)、f(String)、含 lambda 和 switch 表达式的方法 | PMD 退出 0。Lizard 记录 4 条，参数类型可区分重载，末项 CC 3，无单独 lambda 行 | 可展示方法度量，不能声称单独测过 lambda |
| Java record 含紧凑构造器和普通方法 | JavacTask 找到两处有方法体的声明。Lizard 只报普通方法，PMD 退出 0 | 紧凑构造器不纳入已支持范围。已知含此结构且未测时记缺口 |
| Python 可变默认值、未定义名、局部赋值前读、finally 返回 | Ruff 退出 1。无同名全局绑定的样例为 B006、两条 F821、B012。另设同名全局绑定时得到 F823 | 按诊断代码分类，不能仅凭退出码判断解析失败 |
| Java equals(null)、空 catch、finally 返回 | PMD 退出 4，三条预设规则各命中一次 | 读取 violations，另查 processingErrors 和 configurationErrors |
| 两种语言均在有效函数后追加残缺声明 | Lizard 均退出 0 且各留一条正常函数。Ruff 退出 1，两个 invalid-syntax。PMD 退出 5，processingErrors 非空 | 保留已测事实，相关文件标覆盖不完整，不能用残缺的一侧判新增或删除 |
| 两个文件各包含相同的 40 次加法赋值 | 两种语言的 CPD 均退出 4，XML 各一组。Python 两个文件内容完全相同，Lizard 传目录仅一条，显式传文件恢复两条 | 按路径保留结果。CPD 仅提取位置及计数，丢弃 XML 中的源码 |
| Git 临时仓库内并存 inside[1] 和 inside1，另有不可读目录外文件 | git --literal-pathspecs 配合 ls-tree、ls-files 仅列目标目录，未跟踪列表同时列出新文件和链接 | 读取前检查文件类型，排除链接。这里只验证 Git 枚举，完整隔离仍需 B2 回归 |

复现 Java 漏识别只需以下文件。解析器能看见构造器中的分支，当前 Lizard 无对应记录。

```java
record Item(int x) {
    Item { if (x < 0) throw new IllegalArgumentException(); }
    int value() { return x; }
}
```

## 实施边界

- Lizard 只负责度量。用 CSV 解析器读取完整记录，签名可跨物理行。遇到解析缺口、同名歧义或工具版本变化，保留原始位置和测量值，停止不可靠的自动结论。
- Ruff / PMD 可用于独立诊断。语法通过不证明 Lizard 找到了所有函数。首版报告写明实测支持范围，避免把工具未报错误解释为完整覆盖。对照解析器只用于验证，不在日常自查中新增编译步骤。
- CPD 保持存量按需启用。各工具退出状态由调用方分别解释，工具原始日志、JSON、XML 不直接进入模型上下文。
- B1 验证的是工具和范围读取的可行性。统一 CLI、自动执行、处置持久化、实际摘要预算和完整隔离分别在[后续批次](local-complexity.md#实施顺序与验收)验收。

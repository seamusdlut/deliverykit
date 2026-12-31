# 工程目录与维护

[日常入口](../../README.md) · [交付规范](../../skills/delivery-mode/standards/README.md) · [设计目标](../design.md#设计目标)

## 文件放在哪里

| 变更 | 维护位置 | 对应验证 |
|---|---|---|
| 交付阶段、授权、专业判断 | skills/delivery-mode 下的 playbooks、gates.md、standards | tests/review、tests/upstream、tests/integration |
| 复盘方法与用户入口 | skills/automate-delivery | tests/observation、tests/evaluation |
| 宿主使用说明、兼容技能 | adapters | tests/installation |
| 宿主日志格式 | tools/lib/observation/adapters | tests/observation，合成日志放 tests/fixtures |
| 质量检查、规则导入、覆盖率 | tools/lib/complexity | tests/complexity |
| 审核清单、证据核对、复用、兼容性 | tools/lib/review | tests/review |
| 源码打包与上游升级 | scripts | tests/integration、tests/upstream |
| 评测问题与盲评判据 | tests/eval | tests/evaluation |
| 使用和安装指南、设计依据 | docs 根目录 | 检查 README、剧本与文档引用 |
| 工程维护与外部调研 | docs/engineering、docs/research | 核对适用版本与证据 |

## 依赖和规范

命令从 tools 进入，保留从其他工作目录执行的能力。内部实现从 tools/lib 按职责导入。审核与复杂度检查分别依赖 git_ops、diff 和 validation，不相互导入命令脚本。业务工作目录与工具包资源根目录分开解析。单一用途的逻辑先放在使用方。

Java、Python 的通用实施与审核建议放在 standards/languages。跨语言设计判断放在 standards/design。界面交互、评审和验收放在 standards/frontend。相应剧本只链接适用条目。项目强制规则、编译参数和验收命令由项目维护。个人检查开关及工具路径只保留在本机。新增规范时同步索引、适用剧本和路由验证，避免在剧本里复制完整规则。

## 如何验证

在仓库根目录使用 Python 3.11 或更新版本跑完整离线测试，TOML 导入需要标准库 tomllib。完整测试需要已定位的锁定上游对象。可单独传入表中的测试目录名，不带 tests/ 前缀。升级候选仍使用原有 --lock 参数。

```bash
python3 -I -B tests/check.py review
python3 -I -B tests/check.py integration
python3 -I -B tests/check.py
python3 -I -B tools/rule_audit.py delivery-mode
python3 -I -B scripts/package.py
```

新测试放入带 __init__.py 的测试包，以 test_ 开头。测试包分发 __init__.py、support.py 和 test_*.py，另含统一入口与指定合成材料。缺少包标记、模块路径含无效 Python 标识符或同一目录下的测试模块与包同名时，测试入口报错，避免漏跑用例。新增维护脚本时同步 tools/paths.py 中的 MAINTENANCE_SCRIPTS，该清单同时用于打包和快照。tests/check.py 统一发现，tests/support.py 维护共享夹具。tests/eval 和 tests/fixtures 只存放数据，不发现或分发其中的 Python 模块。集成测试从临时副本打包并解包，核对快照、入口和测试发现，不覆盖开发目录的 dist。

旧的 tools/package.py、tools/update_upstream.py 和编辑前采集导入继续可用。脚本与规范的路径、内容参与快照，迁移后旧回执无法声明新版本已读。之前已安装的机器按[同步说明](../installation.md)更新启用记录。同步不会自动变更上游锁或代替宿主验收。

## 研究记录

[上游比较](../research/upstream-comparison-2026-12-26.md) · [pstack 核查](../research/pstack-audit.md) · [ECC](../research/ecc-research-2026-12-31.md) · [Ponytail](../research/ponytail-research-2026-12-31.md)

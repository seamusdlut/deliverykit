# 工程目录与维护

[日常入口](../../../README.md) · [交付规范](../../../skills/delivery-mode/standards/README.md) · [设计目标](../design/design.md#设计目标)

## 文件放在哪里

| 变更 | 维护位置 | 对应验证 |
|---|---|---|
| 交付阶段、授权、专业判断 | skills/delivery-mode 下的 playbooks、gates.md、standards | dev/tests/review、dev/tests/upstream、dev/tests/integration |
| 复盘方法与用户入口 | skills/automate-delivery | dev/tests/observation、dev/tests/evaluation |
| 宿主使用说明、兼容技能 | adapters | dev/tests/installation |
| 宿主日志格式 | tools/lib/observation/adapters | dev/tests/observation，合成日志放 dev/tests/fixtures |
| 质量检查、规则导入、覆盖率 | tools/lib/complexity | dev/tests/complexity |
| 审核清单、证据核对、复用、兼容性 | tools/lib/review | dev/tests/review |
| 源码打包与上游升级 | dev/scripts | dev/tests/integration、dev/tests/upstream |
| 评测问题与盲评判据 | tools/resources/eval | dev/tests/evaluation |
| 使用和安装指南、参考规范 | docs/guides、docs/reference | 检查 README、剧本与文档引用 |
| 工程维护与外部调研 | dev/docs/maintenance、dev/docs/research | 核对适用版本与证据 |

## 依赖和规范

命令从 tools 进入，保留从其他工作目录执行的能力。内部实现从 tools/lib 按职责导入。审核与复杂度检查分别依赖 git_ops、diff 和 validation，不相互导入命令脚本。业务工作目录与工具包资源根目录分开解析。单一用途的逻辑先放在使用方。

Java、Python 的通用实施与审核建议放在 standards/languages。跨语言设计判断放在 standards/design。界面交互、评审和验收放在 standards/frontend。相应剧本只链接适用条目。项目强制规则、编译参数和验收命令由项目维护。个人检查开关及工具路径只保留在本机。新增规范时同步索引、适用剧本和路由验证，避免在剧本里复制完整规则。

## 如何验证

在仓库根目录使用 Python 3.11 或更新版本跑完整离线测试，TOML 导入需要标准库 tomllib。完整测试需要已定位的锁定上游对象。可单独传入表中的测试目录名，不带 dev/tests/ 前缀。升级候选仍使用原有 --lock 参数。

```bash
python3 -I -B dev/tests/check.py review
python3 -I -B dev/tests/check.py integration
python3 -I -B dev/tests/check.py
python3 -I -B tools/rule_audit.py delivery-mode
python3 -I -B dev/scripts/package.py
```

新测试放入 dev/tests 下带 __init__.py 的测试包，以 test_ 开头。统一入口拒绝缺包标记、模块名无效或同名包遮蔽测试模块的情况。合成数据放在 dev/tests/fixtures。题库与判据由产品直接读取，随产品包交付。

规则快照包含版本锁、产品文档、工具代码、评测资源、技能和适配器。研发文件不参与快照。迁移后按[同步说明](../../../docs/guides/installation.md)更新启用记录。上游候选审核与激活见[维护说明](upstream-maintenance.md)。

## 研究记录

[试查与效果验证](../design/rule-conflict-validation.md)

[规则与 Skill 冲突审计方案](../design/harness-adoption.md)说明用户主动发起的条件、检查范围和移除方式。

[上游比较](../research/upstream-comparison-2026-12-26.md) · [pstack 核查](../research/pstack-audit.md) · [ECC](../research/ecc-research-2026-12-31.md) · [Ponytail](../research/ponytail-research-2026-12-31.md) · [Better Harness](../research/better-harness-research-2027-01-01.md) · [GitHub 同类项目](../research/harness-projects-2027-01-01.md)

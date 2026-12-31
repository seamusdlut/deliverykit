# DeliveryKit 开发与发布

从仓库根目录运行命令。使用 Python 3.11 或更高版本，按[安装说明](../docs/guides/installation.md)准备锁定上游对象。在独立工作树中可用本机配置指定三个仓库的绝对路径。

## 发布产品包

```bash
python3 -IB dev/tests/check.py
python3 -IB dev/scripts/package.py
```

测试通过后交付 `dev/dist/deliverykit.tar.gz`。归档顶层为 deliverykit，保留安装脚本、产品文档、技能、适配器、工具、评测资源、配置示例和版本锁。不要分发个人配置、上游对象库或工作目录。产品使用者按[更新说明](../docs/guides/installation.md#迁移包)安装新版。

## 维护边界

- 移除整个 dev 后，产品仍应通过 `python3 -IB tools/bootstrap.py check`，并产生相同的规则快照。
- 产品文件只能引用其他产品资源。新增文件类型需同时检查打包清单、快照范围和独立安装测试。
- 只跑交付验收可用 `python3 -IB dev/tests/check.py integration`。测试使用临时 HOME，验证打包、安装、模拟升级、重复同步、诊断和卸载。

[目录与验证](docs/maintenance/layout.md) · [设计依据](docs/design/design.md) · [上游维护](docs/maintenance/upstream-maintenance.md) · [人工验收](tests/scenarios.md)

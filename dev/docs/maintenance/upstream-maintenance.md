# 上游维护

日常任务只读 `upstream.lock` 指定的提交。更新上游工作树不会改变锁定入口的行为。

## 检查上游

```bash
python3 -I -B tools/update_upstream.py check
```

默认只比较本地主分支。需要联网查询远端引用时加 `--remote`。查询不会拉取提交、变基或处理分叉。若本地缺少目标分支或标签，先在授权范围内用 Git 获取。

## 准备并审核候选版本

每次只更新一个上游。以 pstack 的本地 `main` 为例。

```bash
python3 -I -B dev/scripts/update_upstream.py prepare --source pstack --ref main
python3 -I -B dev/tests/check.py --lock upstream.candidate.lock
```

Superpowers 和 Matt Skills 使用本地正式标签，例如 `--source superpowers --ref v7.1.0`。工具拒绝覆盖已有候选文件。先处理并移走旧候选，再生成新文件。

核对原文差异、依赖、授权要求和入口，回放受影响的行为场景。更新 pstack 时，重点核对触发条件和宿主映射。

可选入口 `automate-me` 通过 `upstream.py native` 读取锁定的原文，并按需读取 `poteto-mode`。检查这两份文件中的日志路径、工具、委派和发布步骤。`unslop` 复用已有方法引用。

## 激活并同步

没有变化时跳过激活。确认采纳后，将获批候选的 SHA-256 赋给 `APPROVED_SHA256`。摘要只能核对文件内容，不能证明已获授权或行为兼容。

```bash
python3 -I -B dev/scripts/update_upstream.py activate --lock upstream.candidate.lock --approved-sha256 "$APPROVED_SHA256"
```

激活时，工具会重建候选并复验。保留旧锁的 `.upgrade-<摘要>` 备份和对应的上游提交。激活成功后运行以下命令，核对新快照和本机启用时间。

```bash
python3 -I -B tools/bootstrap.py sync --offline
```

将审定的锁与配套规则同步到其他机器。不要把候选文件或备份纳入业务提交。

## 回退

1. 暂停启动新任务，确认项目规则仍与备份兼容。
2. 计算备份文件的 SHA-256，与文件名中的摘要核对。若不一致，停止回退。
3. 用备份还原 `upstream.lock`。如果选择器、原则表或剧本也有改动，一起恢复到对应版本。
4. 运行 `python3 -I -B dev/tests/check.py`，通过后再次执行离线同步。

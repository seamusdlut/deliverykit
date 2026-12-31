"""Personal, read-only Python and Java quality checks."""
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib.validation import require
from lib.git_ops import commit
from lib.complexity import decisions
from lib.complexity.edit import MissingEditTools
from lib.complexity.settings import auto_enabled, configure, preferences, project
from lib.complexity.arguments import options
from lib.complexity.report import report
from lib.complexity.display import render, interactive, settings, short


def main():
    argv = sys.argv[1:]
    if argv == ['auto-status']:
        print('on' if auto_enabled(*preferences()) else 'off')
        return 0
    if argv[:1] == ['install']:
        from lib.complexity.install import install
        return install(argv[1:])
    if argv[:1] == ['project']:
        return project(argv[1:])
    if argv[:1] == ['configure']:
        return configure(argv[1:])
    args = options(argv)
    if args.action:
        return handle_decision(args)
    if args.settings:
        return settings(args)
    if args.after_edit and not args.auto:
        print(json.dumps({'skipped': 'disabled'}) if args.json else '自动检查关闭，未扫描')
        return 0
    try:
        data, _ = report(args)
    except MissingEditTools as error:
        print(json.dumps({'skipped': 'missing-tools'}) if args.json else str(error))
        return 1
    print(render(args, data), flush=True)
    if args.interactive:
        interactive(args, data)
    return int(bool(data['counts'].get('gap')) or data['decisions'] == 'incomplete')


def handle_decision(args):
    if args.action == 'list':
        for row in decisions.entries(args):
            print(short(row, 1000))
        return 0
    if args.action == 'revoke':
        decisions.change(args, decisions.read(decisions.storage()))
        return 0
    data, original = report(args)
    require(args.result == data['result'], '结果已变化，请重新获取摘要')
    require(data['decisions'] == 'checked', '请先修复个人处置记录')
    require(commit('HEAD') == data['head'] and (not args.target or commit(args.target) == data['target'])
            and decisions.scope(data, args) == data['scope'], '引用已变化，请重新扫描')
    decisions.change(args, original, data)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except subprocess.CalledProcessError:
        if sys.argv[1:2] == ['install']:
            sys.exit('工具安装失败，请检查下载源、Python venv 和 JDK')
        print('Git 范围不可用，请核对仓库、引用与共同基线')
        sys.exit(2)
    except (ValueError, OSError, RuntimeError) as error:
        print(short(error, 200))
        sys.exit(2)

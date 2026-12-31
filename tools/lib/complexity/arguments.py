import argparse
from pathlib import Path
import re
import sys

from lib.validation import require
from lib.git_ops import git
from lib.complexity.scope import select_paths
from lib.complexity import decisions
from lib.complexity.settings import apply_settings, TOOLS
from lib.complexity.result import LIMITS, DIAGNOSTICS


def options(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    decision = argv[:1] == ['decision']
    p = scan_parser(decision)
    args = p.parse_args(argv[1:] if decision else argv)
    return validate_options(args, decision)


def scan_parser(decision):
    p = argparse.ArgumentParser(
        description='本地 Python / Java 质量自查',
        epilog='生成后开关 auto-status，工具安装 install，项目规范 project，本机设置 configure，记录管理 decision。各命令支持 --help。',
        allow_abbrev=False,
    )
    if decision:
        p.add_argument('action', choices=('set', 'list', 'revoke', 'resolve'))
        p.add_argument('identifier', nargs='?')
        p.add_argument('--state', choices=decisions.STATES)
        p.add_argument('--reason')
        p.add_argument('--until')
        p.add_argument('--write', action='store_true', help='明确授权写入个人记录')
    else:
        p.set_defaults(action=None)
    mode = p.add_mutually_exclusive_group(required=not decision)
    mode.add_argument('--snapshot', action='store_true', help='检查 HEAD 全量')
    mode.add_argument('--target', help='比较本地目标共同基线与 HEAD')
    mode.add_argument('--worktree', action='store_true', help='比较 HEAD 与实际工作区')
    p.add_argument('--path', action='append', default=[], help='仓库相对路径，可重复')
    for metric in LIMITS:
        p.add_argument('--max-' + metric.lower(), type=int)
    p.add_argument('--config', help='仓库外个人 JSON')
    p.add_argument('--ignore-decisions', action='store_true')
    p.add_argument('--no-personal', action='store_true', help='不读个人扫描偏好和处置')
    for tool in TOOLS:
        p.add_argument('--' + tool, help='仓库外可信可执行文件绝对路径')
    p.add_argument('--duplicates', action='store_true', help='仅存量，使用 PMD CPD')
    p.add_argument('--python-version', default='py311')
    p.add_argument('--java-version', default='17')
    if not decision:
        mode.add_argument('--settings', action='store_true', help='查看生效设置，不读取源码')
        p.add_argument('--probe', action='store_true', help='查看设置时执行已配置工具的版本命令')
        p.add_argument('--interactive', action='store_true', help='保留一次测量，逐行查询，exit 结束')
    p.add_argument('--after-edit', choices=['auto', 'once'], help='仅显式开启后检查写入文件，once 为兼容别名')
    from lib.complexity.options import add_inputs
    add_inputs(p)
    p.add_argument('--confirm-coverage', action='store_true', help='已核实本轮报告与候选、源根及范围一致')
    p.add_argument('--no-coverage', action='store_true')
    p.add_argument('--no-test-checks', action='store_true')
    add_queries(p)
    return p


def validate_options(args, decision):
    require(not args.after_edit or (args.worktree and args.path), '--after-edit 需要 --worktree 和 --path')
    args.written = [str(Path(p)) for p in args.path]
    if decision:
        check_action(args)
    else:
        check_scan(args)
    require(not (args.no_personal and args.config is not None), '--no-personal 与 --config 冲突')
    args.ignore_decisions |= args.no_personal
    apply_settings(args)
    require(not args.duplicates or args.snapshot, '--duplicates 仅限 --snapshot')
    require(
        re.fullmatch('py3[0-9]{1,2}', args.python_version)
        and re.fullmatch('[0-9]{1,2}', args.java_version),
        '请使用 py311、17 等语言版本',
    )
    check_view(args)
    return args


def check_scan(args):
    require(not args.probe or args.settings, '--probe 需要 --settings')
    if args.settings or args.interactive:
        require(not (args.json or args.detail is not None or args.top is not None
                     or args.limit is not None or args.offset is not None), '请先请求摘要')
    if args.settings:
        require(not (args.interactive or args.rule or args.result or args.show_all or args.summary),
                '--settings 不接受查询参数')


def add_queries(p, interactive=False):
    p.add_argument('--show-all', action='store_true', help='列表包含静默项')
    p.add_argument('--rule', choices=[*LIMITS, *DIAGNOSTICS, 'CPD', 'GAP', 'COVERAGE', 'TEST_CHANGE'])
    p.add_argument('--result', help='续页或详情对应的结果标识')
    view = p.add_mutually_exclusive_group()
    if not interactive:
        view.add_argument('--json', action='store_true')
    else:
        p.set_defaults(json=False)
    view.add_argument('--summary', action='store_true')
    view.add_argument('--detail')
    view.add_argument('--top', type=int)
    p.add_argument('--offset', type=int)
    p.add_argument('--limit', type=int)


def check_action(args):
    scan = args.snapshot or args.worktree or args.target is not None
    require(not (args.ignore_decisions or args.no_personal or args.show_all or args.json
                 or args.summary or args.detail or args.top or args.offset or args.limit),
            '处置命令不能附加查询参数或跳过处置')
    if args.action != 'set':
        require(args.reason is args.state is args.until is None, '仅 set 支持状态、理由和截止时间')
    if args.action in ('list', 'revoke'):
        require(not scan and args.config is None and args.result is None and not args.duplicates,
                'list / revoke 不接受扫描范围或结果标识')
        require(git('rev-parse', '--show-prefix') == b'\n', '请在仓库根目录执行')
        args.path = select_paths(args.path, False)
    else:
        require(scan and args.result, '请带原扫描参数和 --result')
    if args.action == 'revoke':
        require(not args.path, '撤销只按记录 ID 操作，不接受 --path')
    if args.action == 'list':
        require(not args.identifier and not args.write, 'list 只读，无需 ID')
    else:
        require(args.identifier and args.write and not args.rule, '请指定 ID 并授权 --write')


def check_view(args):
    paging = args.offset is not None or args.limit is not None
    require(
        not paging or not (args.json or args.summary or args.detail is not None or args.top is not None),
        '分页参数与输出模式冲突',
    )
    require(
        not (args.rule or args.show_all) or not (args.json or args.detail is not None), '规则筛选不能与完整 JSON 或详情组合'
    )
    require(
        args.detail != ''
        and all(n is None or n > 0 for n in [args.top, args.limit])
        and (args.offset or 0) >= 0,
        '请核对 ID、偏移和条数',
    )
    require(not (args.detail or args.offset) or args.result, '续页或详情需要 --result')

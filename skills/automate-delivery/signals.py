"""Summarize explicitly supplied project logs, with optional bounded user excerpts."""
import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path
import subprocess
import sqlite3
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'tools'))
from lib.observation.session_events import TZ, baseline, signals, timestamp, window
from lib.observation.workflow import Labels
from lib.observation.sources import roots
from lib.observation.discovery import discover


def report(args, project, now):
    project = roots(project,args.worktree)
    labels = Labels(skill_names=args.skill_names)
    if args.discover and (args.files or args.semantic or args.focus or args.skill_names):
        raise ValueError('discovery is aggregate only')
    if not args.discover and not args.files:
        raise ValueError('missing logs')

    def files(start,end):
        return args.files or discover(Path.home(),project,start,end,args.discover)

    if args.compare_at:
        if args.since_update or args.semantic or args.focus:
            raise ValueError('comparison is aggregate only')
        pivot = timestamp(args.compare_at)
        width = timedelta(days=args.days)
        if not 1 <= args.days <= 45 or pivot+width > now or pivot-width < now-timedelta(days=90):
            raise ValueError('incomplete window')
        logs = files(pivot-width,pivot+width)
        return dict(before=signals(logs,project,pivot-width,pivot,labels=labels),
                    after=signals(logs,project,pivot,pivot+width,labels=labels))
    start, truncated = window(90 if args.since_update else args.days, now,
                              baseline() if args.since_update else None)
    result = signals(files(start,now),project,start,now,semantic=args.semantic,labels=labels,
                     focus=args.focus,limit=args.limit)
    result['truncated'] = truncated
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser(allow_abbrev=False)
    group = p.add_mutually_exclusive_group()
    group.add_argument('--days', type=int, default=7)
    group.add_argument('--since-update', action='store_true')
    p.add_argument('--compare-at', help='带时区的分界时间，前后各取 days 天，仅聚合')
    p.add_argument('--worktree',type=Path,action='append',default=[],help='额外纳入指定的同仓工作树，可重复')
    p.add_argument('--skill-names',action='store_true',help='显示外部技能名称，可能包含项目内部信息')
    p.add_argument('--semantic', action='store_true', help='经授权输出过滤后的用户短句，可能包含敏感信息')
    p.add_argument('--focus', help='仅展开指定短句及相邻事件类别，如 S1:E3，须配合 --semantic')
    p.add_argument('--limit',type=int,default=24,help='最多 1–100 条短句')
    p.add_argument('--discover', action='append', choices=['codex','qoder'],
                   help='经明确授权按当前工程和窗口查找主日志，仅统计，可重复')
    p.add_argument('files', type=Path, nargs='*')
    args = p.parse_args()
    try:
        result = report(args,Path.cwd().resolve(),datetime.now(TZ))
        print(json.dumps(result,ensure_ascii=False))
    except (ValueError, OSError, KeyError, AttributeError, TypeError, RuntimeError,
            OverflowError, sqlite3.Error, subprocess.SubprocessError):
        sys.exit('不可判定，请检查授权文件、证据编号、启用记录或时间窗口')

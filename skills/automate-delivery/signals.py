"""Summarize explicitly supplied project logs, with optional bounded user excerpts."""
import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path
import subprocess
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'tools'))
from lib.observation.session_events import TZ, baseline, signals, timestamp, window
from lib.observation.workflow import Labels


def report(args, project, now):
    labels = Labels(skill_names=args.skill_names)
    if args.compare_at:
        if args.since_update or args.semantic or args.focus:
            raise ValueError('comparison is aggregate only')
        pivot = timestamp(args.compare_at)
        width = timedelta(days=args.days)
        if not 1 <= args.days <= 45 or pivot+width > now or pivot-width < now-timedelta(days=90):
            raise ValueError('incomplete window')
        return dict(before=signals(args.files,project,pivot-width,pivot,labels=labels),
                    after=signals(args.files,project,pivot,pivot+width,labels=labels))
    start, truncated = window(90 if args.since_update else args.days, now,
                              baseline() if args.since_update else None)
    result = signals(args.files,project,start,now,semantic=args.semantic,labels=labels,
                     focus=args.focus,limit=args.limit)
    result['truncated'] = truncated
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser(allow_abbrev=False)
    group = p.add_mutually_exclusive_group()
    group.add_argument('--days', type=int, default=7)
    group.add_argument('--since-update', action='store_true')
    p.add_argument('--compare-at', help='带时区的分界时间，前后各取 days 天，仅聚合')
    p.add_argument('--skill-names',action='store_true',help='显示外部技能名称，可能包含项目内部信息')
    p.add_argument('--semantic', action='store_true', help='经授权输出过滤后的用户短句，可能包含敏感信息')
    p.add_argument('--focus', help='仅展开指定短句及相邻事件类别，如 S1:E3，须配合 --semantic')
    p.add_argument('--limit',type=int,default=24,help='最多 1–100 条短句')
    p.add_argument('files', type=Path, nargs='+')
    args = p.parse_args()
    try:
        result = report(args,Path.cwd().resolve(),datetime.now(TZ))
        print(json.dumps(result,ensure_ascii=False))
    except (ValueError, OSError, KeyError, AttributeError, TypeError, RuntimeError,
            OverflowError, subprocess.SubprocessError):
        sys.exit('不可判定，请检查授权文件、证据编号、启用记录或时间窗口')

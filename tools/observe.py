import argparse
import subprocess
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib.observation.session_events import aggregate, session
from lib.observation.workflow import Labels
from lib.observation.sources import roots
import json

if __name__ == '__main__':
    try:
        parser = argparse.ArgumentParser(allow_abbrev=False)
        parser.add_argument('--worktree',type=Path,action='append',default=[],help='额外纳入指定的同仓工作树，可重复')
        parser.add_argument('--skill-names',action='store_true',help='显示外部技能名称，可能包含项目内部信息')
        parser.add_argument('log',type=Path)
        args = parser.parse_args()
        sid, records, gaps = session(args.log, roots(Path.cwd().resolve(), args.worktree))
        stats = aggregate(records,gaps,host=sid[0],labels=Labels(skill_names=args.skill_names))
        print(json.dumps(dict(host=sid[0], **stats), ensure_ascii=False))
    except (ValueError, OSError, KeyError, TypeError, AttributeError, RuntimeError, OverflowError, subprocess.SubprocessError):
        sys.exit('不可判定，请在项目根目录指定一份可归属的主日志')

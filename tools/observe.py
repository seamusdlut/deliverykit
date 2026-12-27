import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from session_events import aggregate, session
import json

if __name__ == '__main__':
    try:
        if len(sys.argv) != 2:
            raise ValueError()
        sid, records, gaps = session(Path(sys.argv[1]), Path.cwd().resolve())
        print(json.dumps(dict(host=sid[0], **aggregate(records, gaps)), ensure_ascii=False))
    except (ValueError, OSError, KeyError, TypeError, AttributeError, RuntimeError, OverflowError):
        sys.exit('不可判定，请在项目根目录指定一份可归属的主日志')

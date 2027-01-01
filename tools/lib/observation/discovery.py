"""Explicit project-local candidates, always subject to full session validation."""
from contextlib import closing
from pathlib import Path
import sqlite3


def codex_logs(home, roots, start, end):
    base = home/'.codex'
    index = base/'state_5.sqlite'
    if base.is_symlink() or index.is_symlink() or not index.is_file():
        raise ValueError('unavailable Codex index')
    query = """SELECT rollout_path FROM threads
               WHERE (cwd = ? OR instr(cwd, ?) = 1)
                 AND updated_at >= ? AND created_at <= ?
                 AND source NOT LIKE '%subagent%'"""
    with closing(sqlite3.connect(index.as_uri()+'?mode=ro',uri=True)) as db:
        db.execute('PRAGMA trusted_schema=OFF')
        db.execute('PRAGMA query_only=ON')
        for root in roots:
            params = str(root),str(root)+'/',int(start.timestamp()),end.timestamp()
            for (value,) in db.execute(query,params):
                path = Path(value)
                if ('..' in path.parts or path.suffix not in ('.jsonl','.zst') or
                        not any(path.is_relative_to(base/d) for d in ('sessions','archived_sessions'))):
                    raise ValueError('unexpected Codex index path')
                if path.suffix == '.jsonl' and not path.exists():
                    packed = path.with_suffix('.jsonl.zst')
                    if packed.is_file():
                        path = packed
                yield path


def qoder_logs(home, roots, start):
    base = home/'.qoder/projects'
    if base.is_symlink() or base.parent.is_symlink() or not base.is_dir():
        raise ValueError('unavailable Qoder projects')
    for root in roots:
        key = str(root).replace('/','-')
        for folder in {base/key,base/key.replace('.','-')}:
            if folder.is_symlink() or not folder.is_dir():
                continue
            for path in folder.iterdir():
                if (path.name.endswith(('.jsonl','.jsonl.zst')) and not path.is_symlink()
                        and path.is_file() and path.stat().st_mtime > start.timestamp()):
                    yield path


def discover(home, roots, start, end, hosts):
    files = {}
    if 'codex' in hosts:
        files.update((path,'codex') for path in codex_logs(home,roots,start,end))
    if 'qoder' in hosts:
        files.update((path,'qoder') for path in qoder_logs(home,roots,start))
    return dict(sorted(files.items()))

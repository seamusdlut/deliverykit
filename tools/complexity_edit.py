"""Task-local comparison for hosts that can keep pre-edit bytes in memory."""

import hashlib
from pathlib import Path

from complexity_scan import configured_tool
from complexity_settings import auto_enabled, preferences
from complexity_scope import collect, tree, validate
from review_scope import require, digest


class MissingEditTools(ValueError):
    pass


def require_enabled(args):
    # In-memory hosts can keep args across edits. Honour a later opt-out.
    require(args.after_edit and args.auto and auto_enabled(*preferences()), '未启用生成后检查')
    tools = {'lizard'}
    for path in args.written:
        tools.add('ruff' if path.endswith('.py') else 'pmd')
    if not any(configured_tool(args, name) for name in tools):
        raise MissingEditTools('无可用的扫描工具，未扫描')


def written_paths(args, meta):
    requested = set(args.written)
    require(requested and all(p.endswith(('.py', '.java')) and not Path(p).is_dir()
                              for p in requested), '请逐个指定写入的 Python 和 Java 文件')
    require(set(meta['paths']) == requested, '写入清单超出范围，请拆分并单列未覆盖文件')
    require(tree(meta['head'], meta['paths']).keys() <= requested, '写入路径在 HEAD 中包含目录，请分别核对')
    return requested


def capture(args):
    """Call before first write. Use a fresh namespace for each added file."""
    require_enabled(args)
    meta = validate(args)
    selected = written_paths(args, meta)
    if args.test_configs:
        from complexity_tests import extend_scope
        extend_scope(args, meta)
        selected = selected | set(args.test_configs)
    pairs, gaps, _, _ = collect(meta, selected)
    require(not gaps, '起点有缺口，本次归因未核实')
    return {p: (Path.cwd(), meta['head'], pairs.get(p)) for p in selected}


def compare_start(meta, pairs, gaps, start):
    # Absence from the net diff means the final bytes equal HEAD, including
    # when an edit reverted an existing uncommitted change.
    changes = {}
    blocked = {name for name, _ in gaps}
    for name in meta['paths']:
        if name in blocked:
            continue
        entry = start.get(name)
        if not entry or entry[:2] != (Path.cwd(), meta['head']):
            gaps.add((name, '缺少可靠起点，本次归因未核实'))
            continue
        dirty = entry[2]
        if dirty is None:
            continue
        head, before = dirty
        after = pairs[name][1] if name in pairs else head
        if before != after:
            changes[name] = (before, after)
    meta['mode'] = 'edit'
    meta['base'] = digest({p: hashlib.sha256(a).hexdigest() if a is not None else None
                           for p, (a, _) in changes.items()})
    return changes

"""Collect literal, repository-relative source pairs without running a checkout."""

from collections import defaultdict
import hashlib
import os
from pathlib import Path
import stat
import subprocess

import environment as env
from lib.validation import digest, require
from lib.git_ops import commit, git, paths


def validate(args):
    for key in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_INDEX_FILE'):
        require(key not in os.environ, '不支持自定义 Git 环境 ' + key)
    require(git('rev-parse', '--show-prefix') == b'\n', '请从 Git 仓库根目录执行')
    require(not git('ls-files', '-u', '-z'), '索引有冲突，请先解决')
    args.path = select_paths(args.path, args.worktree)
    allowed = select_paths(args.restrictions, args.worktree)
    if allowed:
        args.path = intersect(args.path, allowed)
    require(not any(excluded(p, args.exclude) for p in args.path), '指定路径已被项目排除')
    head = commit('HEAD')
    target = base = None
    if args.target is not None:
        require(
            args.target and git('rev-parse', '--is-shallow-repository').strip() == b'false',
            '目标引用为空或历史不完整',
        )
        target = commit(args.target)
        bases = git('merge-base', '--all', target, head).decode().split()
        require(len(bases) == 1, '需要唯一共同基线')
        base = bases[0]
    elif args.worktree:
        base = head
    return dict(
        head=head,
        target=target,
        base=base,
        paths=args.path,
        exclude=args.exclude,
        mode='snapshot' if args.snapshot else 'worktree' if args.worktree else 'target',
    )


def tree(ref, selected, exclusions=()):
    result = {}
    for row in paths(git('ls-tree', '-rz', ref, '--', *selected)):
        meta, name = row.split('\t', 1)
        mode, _, oid = meta.split()
        if not excluded(name, exclusions):
            result[name] = mode, oid
    return result


def blobs(ids):
    if not ids:
        return {}
    raw = subprocess.run(
        [env.GIT, '--no-replace-objects', 'cat-file', '--batch'],
        input=('\n'.join(sorted(ids)) + '\n').encode(),
        env=env.ENV,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    ).stdout
    result = {}
    pos = 0
    for oid in sorted(ids):
        end = raw.index(b'\n', pos)
        actual, kind, size = raw[pos:end].decode().split()
        require(actual == oid and kind == 'blob', '无法核对 Git 对象')
        pos = end + 1
        result[oid] = raw[pos : pos + int(size)]
        pos += int(size) + 1
    return result


def working_file(name, limit=None):
    # Anchor each component to its parent descriptor. A concurrent rename
    # cannot redirect the next open through a replacement symlink.
    path = Path(name)
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    directory = os.open('.', flags | os.O_DIRECTORY)
    try:
        for part in path.parts[:-1]:
            child = os.open(part, flags | os.O_DIRECTORY, dir_fd=directory)
            os.close(directory)
            directory = child
            try:
                os.stat('.git', dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError:
                continue
            raise OSError('nested repository')
        mode = os.stat(path.name, dir_fd=directory, follow_symlinks=False).st_mode
        if stat.S_ISDIR(mode):
            return None
        if not stat.S_ISREG(mode):
            raise OSError('not regular')
        with os.fdopen(os.open(path.name, flags, dir_fd=directory), 'rb') as src:
            if not stat.S_ISREG(os.fstat(src.fileno()).st_mode):
                raise OSError('not regular')
            return src.read() if limit is None else src.read(limit + 1)
    except FileNotFoundError:
        return None
    finally:
        os.close(directory)


def untracked_paths(selected):
    # Ask Git for just the effective ignore path. Keep the actual file listing
    # isolated from global hooks, filters and fsmonitor settings.
    home = Path.home()
    config = Path(os.environ.get('XDG_CONFIG_HOME') or home / '.config')
    settings = dict(env.ENV, HOME=str(home), XDG_CONFIG_HOME=str(config))
    del settings['GIT_CONFIG_GLOBAL']
    result = subprocess.run(
        [env.GIT, 'config', '--path', '--get', 'core.excludesFile'], env=settings, capture_output=True
    )
    require(result.returncode in (0, 1), '无法核对 Git 忽略设置')
    ignore = os.fsdecode(result.stdout.removesuffix(b'\n')) if not result.returncode else str(config / 'git/ignore')
    return paths(git('-c', 'core.excludesFile=' + ignore, 'ls-files', '--others',
                     '--exclude-standard', '-z', '--', *selected))


def excluded(name, exclusions):
    return any(Path(name).is_relative_to(p) for p in exclusions)


def workspace(selected, left, gaps, algo, written, exclusions, configs=()):
    names = set(left)
    indexed = {}
    for row in paths(git('ls-files', '-t', '--stage', '-z', '--', *selected)):
        meta, name = row.split('\t', 1)
        if excluded(name, exclusions):
            continue
        tag, mode, oid, stage = meta.split()
        require(tag != 'S' and stage == '0', '索引条目无法可靠读取')
        if mode == '160000':
            gaps.add((name, '子模块未扫描'))
        names.add(name)
        indexed[name] = oid
    extra = [p for p in untracked_paths(selected) if not excluded(p, exclusions)]
    names.update(extra)
    # Only metadata is needed to distinguish unrelated edits from an empty diff.
    dirty = set(paths(git('diff-files','--name-only','--no-ext-diff','--no-textconv',
                          '--ignore-submodules=all','-z','--',*selected)))
    dirty.update(extra)
    dirty.update(n for n in names if indexed.get(n)!=left.get(n,('',None))[1])
    sources = {n for n in names if n in configs or n.endswith(('.py','.java','/'))}
    visible = indexed.keys() | set(extra)
    check_excluded((sources | set(written) | set(configs)) - visible, gaps)
    right, contents = read_files(sources & visible, left, gaps, algo)
    return right, contents, any(not excluded(p, exclusions) for p in dirty - sources), bool(names)


def check_excluded(excluded, gaps):
    # A former HEAD path may be untracked and ignored after git rm --cached.
    # Distinguish an actual deletion without opening excluded file contents.
    for name in excluded:
        try:
            os.lstat(name)
        except FileNotFoundError:
            continue
        except OSError:
            gaps.add((name, '无法核对工作区路径'))
        else:
            gaps.add((name, '被忽略或未入选，未扫描'))


def read_files(names, left, gaps, algo):
    result, contents = {}, {}
    for name in sorted(names):
        if name.endswith('/'):
            gaps.add((name, '嵌套仓库未扫描'))
            continue
        try:
            data = working_file(name)
        except OSError:
            gaps.add((name, '无法读取普通文件或路径含链接'))
            continue
        if data is not None:
            h = hashlib.new(algo, b'blob %d\0' % len(data))
            h.update(data)
            oid = h.hexdigest()
            result[name] = ('100644', oid)
            if oid != left.get(name, ('', None))[1]:
                contents[oid] = data
    return result, contents


def moves(pairs):
    by_content = defaultdict(lambda: [[], []])
    for name, (a, b) in pairs.items():
        if (a is None) != (b is None):
            by_content[Path(name).suffix, b if a is None else a][int(a is None)].append(name)
    moved, ambiguous = {}, set()
    for old, new in by_content.values():
        if len(old) == len(new) == 1:
            moved[old[0]] = new[0]
        elif old and new:
            ambiguous.update(old + new)
    return moved, ambiguous


def intersect(requested, allowed):
    if not requested:
        return allowed
    common = {str(a) for a in map(Path, requested) for b in map(Path, allowed) if a.is_relative_to(b)}
    common.update(str(b) for b in map(Path, allowed) for a in map(Path, requested) if b.is_relative_to(a))
    require(common, 'paths 与 --path 无交集，请核对范围')
    return sorted(common)


def select_paths(values, worktree):
    for value in values:
        path = Path(value)
        require(
            value and '\0' not in value and not path.is_absolute() and '..' not in path.parts and '.git' not in path.parts,
            '请使用仓库内字面相对路径',
        )
        if worktree:
            for parent in [*reversed(path.parents), path]:
                require(not parent.is_symlink(), '路径含链接')
                require(parent == Path('.') or not (parent / '.git').exists(), '路径包含嵌套仓库')
    selected = {str(Path(p)) for p in values}
    return sorted(selected) if '.' not in selected else []


def candidates(meta, left, right, gaps):
    names = left.keys() | right.keys()
    if meta['mode'] == 'target':
        names = set(
            paths(
                git(
                    'diff',
                    '--no-ext-diff',
                    '--no-textconv',
                    '--no-renames',
                    '--name-only',
                    '-z',
                    meta['base'],
                    meta['head'],
                    '--',
                    *meta['paths'],
                )
            )
        )
        names.intersection_update(left.keys() | right.keys())
    changes = {}
    for name in sorted(names):
        modes = [side[name][0] for side in (left, right) if name in side]
        if any(mode not in ('100644', '100755') for mode in modes):
            gaps.add((name, '链接或子模块未扫描'))
            continue
        pair = tuple(side.get(name, ('', None))[1] for side in (left, right))
        if pair[0] != pair[1]:
            changes[name] = pair
    for path, _ in gaps:
        changes.pop(path, None)
    return changes


def load_pairs(changes, contents, gaps, configs=()):
    sources = {n: pair for n, pair in changes.items() if n in configs or n.endswith(('.py', '.java'))}
    needed = {oid for pair in sources.values() for oid in pair if oid}
    contents.update(blobs(needed - contents.keys()))
    result = {}
    for name, ids in sources.items():
        pair = tuple(contents.get(oid) for oid in ids)
        if any(b'\0' in data for data in pair if data is not None):
            gaps.add((name, '二进制内容未测量'))
        else:
            result[name] = pair
    return result


def collect(meta, written=()):
    configs = meta.get('config_files', ())
    selected = meta['paths']
    gaps = set()
    exclusions = meta['exclude']
    left = tree(meta['base'], selected, exclusions) if meta['base'] else {}
    work = meta['mode'] == 'worktree'
    unrelated = False
    if work:
        algo = 'sha1' if len(meta['head']) == 40 else 'sha256'
        right, contents, unrelated, matched = workspace(selected, left, gaps, algo, written, exclusions, configs)
        left = {k:v for k,v in left.items() if k in configs or k.endswith(('.py','.java'))}
    else:
        right, contents = tree(meta['head'], selected, exclusions), {}
        matched = bool(left or right)
    changes = candidates(meta, left, right, gaps)
    pairs = load_pairs(changes, contents, gaps, configs)
    empty = (
        '路径无匹配，请核对目录'
        if selected and not matched
        else '没有适用的 Python 或 Java 源码'
        if changes or unrelated or meta['mode'] == 'snapshot'
        else '所选路径无净变化'
        if selected
        else '无净变化'
    )
    return pairs, gaps, digest(changes) if work else meta['head'], empty

"""Local sources for explicitly scoped session reports."""
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import subprocess

import environment as env


class SourceError(ValueError):
    """Only fixed codes may leave the process."""


def roots(project, worktrees):
    if not worktrees:
        return (project,)
    listing = env.local_git(project, 'worktree', 'list', '--porcelain', '-z')
    registered = {Path(os.fsdecode(field[9:])) for field in listing.split(b'\0')
                  if field.startswith(b'worktree ')}
    if project not in registered:
        raise ValueError('expected project root')
    common = env.local_git(project,'rev-parse','--path-format=absolute','--git-common-dir')
    allowed = [project]
    for tree in worktrees:
        tree = tree.resolve(strict=True)
        if (tree not in registered or not tree.is_dir() or not (tree/'.git').exists() or
                (tree/'.git').is_symlink() or
                env.local_git(tree,'rev-parse','--path-format=absolute','--git-common-dir') != common):
            raise ValueError('unverified worktree')
        if tree not in allowed:
            allowed.append(tree)
    return tuple(allowed)


@contextmanager
def open_log(path, header_only):
    if any(p.is_symlink() for p in (path, *path.parents)) or not path.is_file():
        raise SourceError('unsupported_file')
    with path.open('rb') as raw:
        if path.suffix != '.zst':
            yield raw
            return
        decoder = shutil.which('zstd')
        if not decoder:
            raise SourceError('decoder_unavailable')
        with subprocess.Popen([decoder, '-dcq'], stdin=raw, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, env={}) as process:
            try:
                yield process.stdout
                if not header_only and process.wait() != 0:
                    raise SourceError('invalid_compression')
            finally:
                # Header discovery stops early. Full validation always reads to EOF.
                if process.poll() is None:
                    process.kill()


def rejection(exc):
    if isinstance(exc, SourceError):
        return str(exc)
    if isinstance(exc, FileNotFoundError):
        return 'missing_path'
    if isinstance(exc, OSError):
        return 'unreadable'
    if isinstance(exc, ValueError) and str(exc) in {
        'mixed project','mixed command project','mixed Qoder workspace','invalid attribution'
    }:
        return 'outside_project'
    return 'invalid_session'

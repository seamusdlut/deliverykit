import difflib
import re

from lib.validation import require
from lib.git_ops import git


def lines(data):
    parts = data.split(b'\n')
    return [s+b'\n' for s in parts[:-1]] + ([parts[-1]] if parts[-1] else [])


def ranges(layer, before, after, left, right):
    if not left or not right:
        yield 0, len(left), 0, len(right)
        return
    if layer not in ('worktree','net'):
        # Blob IDs avoid path quoting, filters and rename-dependent hunk headers.
        patch = git('diff','--no-ext-diff','--no-textconv','--no-color','--text',
                    '--unified=0','--inter-hunk-context=0',before[1],after[1])
        headers = re.findall(rb'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@',patch,re.M)
        require(headers, 'cannot identify changed blocks')
        for a, x, b, y in headers:
            n, m = int(x or 1), int(y or 1)
            i, k = int(a)-int(n>0), int(b)-int(m>0)
            yield i, i+n, k, k+m
        return

    for tag, i, j, k, m in difflib.SequenceMatcher(None,left,right,autojunk=False).get_opcodes():
        if tag != 'equal':
            yield i, j, k, m

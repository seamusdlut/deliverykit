import os

import environment as env


def git(*args):
    return env.local_git('.', '-c', 'core.fsmonitor=false', '--literal-pathspecs', *args)


def commit(ref):
    return git('rev-parse', '--verify', '--end-of-options', ref+'^{commit}').decode().strip()


def paths(raw):
    return [os.fsdecode(p) for p in raw.split(b'\0') if p]

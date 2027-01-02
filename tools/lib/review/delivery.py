"""Offline delivery preflight. No mutations, remote queries or authorization decisions."""
import os
import re
import subprocess

from lib.git_ops import git
from lib.review.inventory import spec_digest
from lib.validation import digest, require


CHAINS = {
    ('commit',): ('commit',),
    ('push',): ('push',),
    ('commit','push'): ('commit','push'),
    ('pr',): ('commit','push','pr'),
    ('commit','pr'): ('commit','push','pr'),
    ('push','pr'): ('push','pr'),
    ('commit','push','pr'): ('commit','push','pr'),
}


def branch_name(name):
    require(re.fullmatch(r'[\w][\w./-]*',name) and name != 'HEAD'
            and not name.startswith('refs/'), 'expected a short branch name')
    git('check-ref-format', 'refs/heads/'+name)
    return name


def parse(text):
    require(not re.search(r'[^\S \t]',text), 'expected one delivery command line')
    words = text.split()
    if words[:1] == ['commit-push']:
        words[:1] = ['commit','push']
    argument = None
    if words and words[-1] not in ('commit','push','pr','commit-push'):
        argument = branch_name(words.pop())
    steps = CHAINS.get(tuple(words))
    require(steps and (argument is None or 'push' in steps), 'invalid delivery command')
    return steps, argument


def project_base():
    try:
        values = git('config','--local','--null','--get-all','deliverykit.baseBranch')
    except subprocess.CalledProcessError as error:
        if error.returncode == 1:
            return None
        raise
    names = values.removesuffix(b'\0').split(b'\0')
    require(len(names)==1, 'ambiguous deliverykit.baseBranch')
    return branch_name(os.fsdecode(names[0]))


def remote_refs(remote):
    prefix = 'refs/remotes/'+remote+'/'
    rows = git('for-each-ref','--format=%(refname)%00%(objectname)%00%(symref)',prefix)
    refs = {}
    default = None
    for row in os.fsdecode(rows).splitlines():
        ref, oid, link = row.split('\0')
        if ref == prefix+'HEAD' and link.startswith(prefix):
            default = link[len(prefix):]
        elif not link:
            refs[ref[len(prefix):]] = oid
    return refs, default if default in refs else None


def plan(text, branch, head, remote=None, base=None, remote_head=None):
    steps, argument = parse(text)
    blockers = []
    result = dict(steps=steps, blockers=blockers)
    if not branch:
        blockers.append('detached_head')
    if not head:
        blockers.append('missing_head')
    if 'push' not in steps:
        require(remote is None and base is None and remote_head is None,
                'commit does not take remote or base options')
        return result

    remotes = os.fsdecode(git('remote')).splitlines()
    if remote is None and len(remotes)==1:
        remote = remotes[0]
    refs, default = {}, None
    if remote is None:
        blockers.append('remote_unknown')
    else:
        require(remote in remotes and re.fullmatch(r'[\w][\w.-]*',remote), 'invalid project remote')
        refs, default = remote_refs(remote)

    if remote_head is not None:
        default = branch_name(remote_head)
    configured = project_base()
    if base is not None:
        base, source = branch_name(base), 'provided_base'
    elif configured:
        base, source = configured, 'project_config'
    else:
        base = default
        source = 'verified_remote_head' if remote_head else 'remote_head_cache'
        if not default:
            source = None

    pr = 'pr' in steps
    direct = not pr and argument is not None
    destination = argument if direct else branch
    target = argument or base
    if direct and destination != branch:
        blockers.append('destination_mismatch')
    if not direct:
        if not base:
            blockers.append('base_unknown')
        elif not default:
            blockers.append('remote_head_unknown')
        if branch and branch in (base, configured, default):
            blockers.append('explicit_destination_required')
    if pr and branch and branch == target:
        blockers.append('same_branch')
    published = refs.get(branch)
    result.update(remote=remote, destination=destination, base=base, remote_head=default,
                  target=target, target_source='explicit' if argument else source,
                  published=published, target_tip=refs.get(target))
    if published and head:
        ahead, behind = map(int, git('rev-list','--left-right','--count',head+'...'+published).split())
        result.update(ahead=ahead, behind=behind)
        if behind:
            blockers.append('not_fast_forward')
    return result


def freeze(plan, inventory, branch, head, action):
    """Bind the reviewed push range. A PR follows the verified publication of HEAD."""
    require(not plan['blockers'] and 'push' in plan['steps'], 'blocked or local-only delivery')
    meta = inventory['meta']
    candidate = digest(dict(meta=meta, items=inventory['items']))
    require(candidate == inventory['candidate'] and meta['version'] == 7 and not meta.get('worktree')
            and meta['repo'] == os.getcwd() and meta['branch'] == branch and meta['head'] == head
            and meta['source_ref'], 'expected reviewed committed delivery inventory')
    require(isinstance(meta['spec'], dict) and all(spec_digest(path) == value for path,value in meta['spec'].items()),
            'delivery specification changed')
    old = None if meta['source_ref'] == 'NEW' else meta['source']
    target = plan['target_tip']
    if not target and plan['target'] == branch and old is None:
        # A new explicit push destination has no old tip. Review against the base.
        target = remote_refs(plan['remote'])[0].get(plan['base'])
    require(target and target == meta['target'], 'delivery target changed or unavailable')
    expected = head if action and action.get('action') == 'pr' else old
    require(plan['published'] == expected, 'delivery source changed or not published')
    remote = plan['remote']
    urls = [git('remote','get-url',*flags,'--all',remote).hex() for flags in ((),('--push',))]
    return digest([candidate, remote, urls, plan['steps'], plan['target'], plan['base'], plan['remote_head']])


def check_action(plan, action, branch, head):
    """Check the proposed shared step against a fresh preflight, without executing it."""
    require(not plan['blockers'] and isinstance(action, dict), 'blocked or invalid delivery action')
    name = action.get('action')
    require(name in ('push', 'pr') and name in plan['steps'], 'action outside delivery plan')
    target = plan['destination'] if name == 'push' else plan['target']
    expected = dict(action=name, remote=plan['remote'], source=branch, target=target, head=head, frozen=plan['frozen'])
    require(action == expected, 'delivery action or candidate mismatch')

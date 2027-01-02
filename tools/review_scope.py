"""Read-only review inventory. Completeness of records is not CR approval."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

import environment as env
from upstream import snapshot
from lib.validation import require, digest, unique
from lib.git_ops import git, commit, paths, current_branch
from lib.review.delivery import freeze, check_action, plan as delivery_plan
from lib.review.inventory import untracked_paths, workspace, identity, collect, binding
from lib.review.verification import verify
from lib.review.reuse import target_impact, delta, reuse, clean_checkout, validation
from lib.review.compatibility import COMPAT_EXIT, checked_compatibility
from lib.review.reporting import prepare, draft, summary


def merge_target(name, head):
    ref = 'refs/heads/'+name
    git('check-ref-format', ref)
    tip = commit(ref)
    occupied = git('for-each-ref','--format=%(refname)%00%(worktreepath)%00',ref)
    worktree = occupied.split(b'\0', 2)[1]
    ahead, behind = map(int, git('rev-list','--left-right','--count',head+'...'+tip).split())
    require(commit(ref)==tip and commit('HEAD')==head, 'branch moved during inspection')
    return dict(branch=name, tip=tip, worktree=os.fsdecode(worktree) or None,
                ahead=ahead, behind=behind)


def project(args):
    root = os.fsdecode(git('rev-parse', '--show-toplevel').removesuffix(b'\n'))
    if args.root_only:
        print(root)
        return
    os.chdir(root)  # Only this child process changes directories.
    try:
        head = git('rev-parse', '--verify', '--quiet', 'HEAD^{commit}').decode().strip()
    except subprocess.CalledProcessError as error:
        if error.returncode != 1:
            raise
        head = None  # A newly initialized branch has no commit yet.
    branch = current_branch()
    require(branch or head, 'missing branch and HEAD')

    target = args.merge_target
    if target is not None:
        require(head and target.strip(), 'merge inspection requires HEAD and target')
        print(json.dumps(dict(root=root, branch=branch, head=head, target=merge_target(target, head))))
        return

    def cached(flag):
        return set(paths(git('diff', '--cached', '--no-renames', '--no-ext-diff', '--no-textconv',
                             flag, '--name-only', '-z', '--')))

    staged = cached('--ita-invisible-in-index')
    # An empty intent-to-add file has the same blob as its index placeholder.
    intent = cached('--ita-visible-in-index') - staged
    untracked = untracked_paths()
    modified = intent.union(workspace(head, status_only=True))
    report = dict(root=root, kit=str(env.ROOT), branch=branch, head=head,
                  staged=sorted(staged), unstaged=sorted(modified), untracked=sorted(untracked))
    if args.delivery is not None:
        checking = args.freeze or args.check_action is not None
        if checking:
            action = None if args.freeze else json.loads(args.check_action, object_pairs_hook=unique)
            if not args.freeze:
                require(isinstance(action, dict) and 'frozen' in action, 'expected frozen delivery action')
            inventory = json.load(sys.stdin, object_pairs_hook=unique)
            require(isinstance(inventory, dict) and inventory.get('kit_snapshot') == snapshot(),
                    'expected current collect inventory')
        report['delivery'] = delivery_plan(args.delivery, branch, head, args.remote, args.base_branch,
                                           args.remote_head)
        if checking:
            plan = report['delivery']
            plan['frozen'] = freeze(plan, inventory, branch, head, action)
            if not args.freeze:
                check_action(plan, action, branch, head)
            require(inventory['kit_snapshot'] == snapshot(), 'kit changed during inspection')
            require(current_branch()==branch and commit('HEAD')==head, 'branch moved during inspection')
    print(json.dumps(report))


def index_delta(base):
    require(not git('ls-files', '-u', '-z'), 'unmerged index')
    raw = iter(paths(git('diff', '--cached', '--raw', '--no-abbrev', '--no-renames',
                         '--no-ext-diff', '--no-textconv', '--ignore-submodules=none',
                         '--ita-invisible-in-index', '-z', base, '--')))
    result = {}
    for header in raw:
        _, mode, _, oid, status = header[1:].split()
        require(status in 'ADMT', 'unsupported index entry')
        result[next(raw)] = [mode, oid]
    return result


def staged(previous):
    """Compare the proposed tree to a frozen net review, never to today's working files."""
    meta, items = previous['meta'], previous['items']
    require(previous['candidate'] == digest(dict(meta=meta, items=items)), 'invalid review inventory')
    require(meta['version']==7 and meta.get('comparison')=='net' and meta.get('worktree'),
            'provide collect --target REF --worktree inventory')
    require(meta['repo']==os.getcwd(), 'different repository')
    expected = {item['path']:item['after'] for item in items if 'path' in item}
    def checked_index():
        require(commit('HEAD')==meta['head'] and commit(meta['target_ref'])==meta['target']
                and (current_branch() or 'HEAD')==meta['branch'],
                'review branch, HEAD or target changed')
        require(git('merge-base','--all',meta['target'],meta['head']).decode().split()==[meta['base']],
                'review base changed')
        return index_delta(meta['base'])
    actual = checked_index()
    require(actual == checked_index(), 'index changed during comparison')
    extra = sorted(actual.keys()-expected.keys())
    missing = sorted(expected.keys()-actual.keys())
    changed = sorted(k for k in expected.keys() & actual.keys() if expected[k]!=actual[k])
    return dict(candidate=previous['candidate'], matches=actual==expected,
                extra=extra, missing=missing, changed=changed)


def scope_parser():
    p = argparse.ArgumentParser(add_help=False, allow_abbrev=False)

    p.add_argument('--target', help='review changes from merge base to HEAD')
    p.add_argument('--worktree',action='store_true',help='include local changes, alone or with --target')
    p.add_argument('--source', help='old remote source ref, or NEW for a confirmed new branch')
    p.add_argument('--behavior',action='append',default=[],metavar='SIGNAL=subject')
    p.add_argument('--rule',action='append',default=[],metavar='PATH',
                   help='additional applicable rule in the candidate; repeat for each file')
    p.add_argument('--spec',action='append',default=[],help='independent specification from disk')
    p.add_argument('--candidate-spec',action='append',default=[],help='specification from reviewed candidate')
    p.add_argument('--requirement',action='append',default=[])
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--batch',metavar='ID',action='append')
    mode.add_argument('--all',action='store_true',help='final acceptance of every supplied requirement')
    for flag in ('due','stage','later','prior','constraint','check'):
        p.add_argument('--'+flag,action='append',default=[],
                       metavar='ID=detail' if flag in ('stage','later','prior') else 'ID')
    return p


class Once(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest) is not None:
            parser.error(f'duplicate {option_string}')
        setattr(namespace, self.dest, values)


def main():
    options = scope_parser()
    p = argparse.ArgumentParser(parents=[options], allow_abbrev=False)
    p.add_argument('action', choices=['project','staged','options','collect','verify','delta','reuse',
                                      'compat','merge-check','prepare','draft','summary','validation','rules'])
    delivery = p.add_mutually_exclusive_group()
    delivery.add_argument('--freeze', action='store_true', help='bind reviewed collect JSON from stdin')
    delivery.add_argument('--check-action', action=Once, help='validate one proposed push or open PR (JSON)')
    p.add_argument('--delivery', action=Once, help='project only: preview one complete Git delivery instruction')
    p.add_argument('--base-branch', action=Once, help='verified project base for delivery preflight')
    p.add_argument('--remote', action=Once, help='verified project remote for delivery preflight')
    p.add_argument('--remote-head', action=Once, help='verified remote default branch name')
    p.add_argument('--merge-target')
    p.add_argument('--root-only', action='store_true')
    p.add_argument('--options', help='JSON returned by options, instead of individual scope flags')
    p.add_argument('--compat',action='store_true',help='opt in to isolated branch check during prepare')
    p.add_argument('--remote-tip',help='observed target commit for prepare, no network access')
    p.add_argument('--expect-head')
    p.add_argument('--expect-target')
    commands = p.add_mutually_exclusive_group()
    commands.add_argument('--checks', action='store_true', help='read approved check plan from stdin')
    commands.add_argument('--verify-report', action='store_true', help='recheck previous report without execution')
    commands.add_argument('--run', nargs=argparse.REMAINDER, help='merge-check only, explicit executable and arguments')
    args = p.parse_args()
    if args.action != 'merge-check':
        require(not args.checks and not args.verify_report and args.run is None and args.expect_head is None and args.expect_target is None,
                'execution options require merge-check')
    # local_git deliberately strips ambient Git settings. Never report a match
    # for the default repository/index when the caller selected another one.
    for key in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_INDEX_FILE'):
        require(key not in os.environ, 'unsupported Git override: '+key)
    defaults = vars(options.parse_args([]))
    explicit = any(getattr(args,k)!=v for k,v in defaults.items())
    require(not args.root_only or args.action=='project', '--root-only requires project')
    require(args.merge_target is None or (args.action=='project' and not args.root_only), 'use project --merge-target')
    if args.delivery is not None:
        require(args.action=='project' and not args.root_only and args.merge_target is None,
                'use project --delivery without --root-only or --merge-target')
    else:
        require(not args.freeze and args.check_action is None and args.remote is None and args.base_branch is None and args.remote_head is None,
                'delivery options require --delivery')
    if args.action in ('project','staged'):
        require(not explicit and args.options is None and not args.compat and args.remote_tip is None,
                'unexpected scope flags')
        if args.action=='project':
            return project(args)
        version = snapshot()
        result = staged(json.load(sys.stdin,object_pairs_hook=unique))
        require(version==snapshot(), 'kit changed during staging check')
        result['kit_snapshot'] = version
        print(json.dumps(result))
        return 0 if result['matches'] else 1
    if args.options is not None:
        require(args.action!='options' and not explicit,
                'do not mix --options with individual scope flags')
        saved = json.loads(args.options, object_pairs_hook=unique)
        params = saved['params']
        require(saved['checksum']==digest([params,saved['binding']]), 'invalid options checksum')
        require(isinstance(params,list) and all(isinstance(v,str) for v in params), 'invalid parameters')
        vars(args).update(vars(options.parse_args(params)))
    if args.action=='options':
        params = []
        for k, default in defaults.items():
            value = getattr(args,k)
            if value!=default:
                flag = '--'+k.replace('_','-')
                if value is True:
                    params.append(flag)
                else:
                    params.extend(flag+'='+v for v in (value if isinstance(value,list) else [value]))
    if args.batch is not None:
        require(len(args.batch)==1, 'choose a single batch')
        args.batch = args.batch[0]
    require(args.source is None or args.source.strip(), 'empty source')
    require(all(name.strip() for name in args.requirement), 'empty requirement')
    require(not args.source or args.target, 'source requires target')
    require(args.worktree or args.target, 'provide --target or --worktree')
    require(args.target is None or args.target.strip(), 'missing target')
    require(not args.worktree or not args.source, 'push history requires a committed candidate')
    require(not args.compat or (args.action=='prepare' and args.target), '--compat requires prepare --target')
    require(args.remote_tip is None or (args.action=='prepare' and args.target), '--remote-tip requires prepare --target')
    if args.action=='options':
        bound = binding(identity(args))
        print(json.dumps(dict(params=params, binding=bound, checksum=digest([params,bound])),separators=(',',':')))
        return
    if args.options is not None:
        require(isinstance(saved['binding'], dict), 'invalid options binding')
        args.bound = saved['binding']
    if args.action in ('compat','merge-check'):
        require(args.target and not args.worktree,'compat checks committed branches only')
        if args.action == 'merge-check':
            # Bind the same rules, behaviors and acceptance items as the review.
            scope = collect(args)
            meta = dict(scope['meta'], candidate=scope['candidate'])
        else:
            meta = identity(args)
        plan = previous = None
        if args.verify_report:
            data = json.load(sys.stdin,object_pairs_hook=unique)
            plan, previous = data['plan'], data['previous']
            require(isinstance(previous,dict) and isinstance(plan,dict), 'expected plan and previous report')
        elif args.action=='merge-check':
            require((args.expect_head,args.expect_target)==(meta['head'],meta['target']),
                    'missing or stale --expect-head / --expect-target')
            if args.checks:
                plan = json.load(sys.stdin,object_pairs_hook=unique)
                require(isinstance(plan,dict), 'expected check plan')
            else:
                require(args.run, 'provide --run, --checks or --verify-report')
                plan = dict(checks=[dict(id='single',level='L2',argv=args.run)])
        result = checked_compatibility(args,meta,plan,previous)
        print(json.dumps(result))
        return COMPAT_EXIT[result['status']]
    version = snapshot() if args.action in ('collect','prepare','summary','verify','validation','rules') else None
    scope = collect(args)
    if args.action=='prepare':
        result = prepare(scope)
        if args.target:
            result['target_impact'] = target_impact(scope,args.remote_tip)
        if args.compat:
            result['compatibility'] = checked_compatibility(args,scope['meta'])
    elif args.action=='rules':
        meta = scope['meta']
        result = dict(rules=meta['rules'],baseline=meta.get('base',meta['head']),
                      target=meta.get('target'),source='worktree' if args.worktree else meta['head'])
    elif args.action=='draft':
        result = draft(scope)
    elif args.action=='collect':
        result = scope
        if not args.worktree:
            result['clean_checkout'] = clean_checkout(scope['meta']['head'])
    elif args.action=='validation':
        request = json.load(sys.stdin, object_pairs_hook=unique)
        if not args.worktree:
            require(request['previous'].get('clean_checkout') is True and clean_checkout(scope['meta']['head']),
                    'commit validation requires clean snapshots before and after, use --worktree')
        result = validation(scope, request)
    else:
        result = {'verify':verify,'delta':delta,'reuse':reuse,'summary':summary}[args.action](
            scope,json.load(sys.stdin,object_pairs_hook=unique))
    if version:
        require(version==snapshot(), 'kit changed during review')
        result.update(kit_snapshot=version,candidate=scope['candidate'])
    print(json.dumps(result,separators=(',',':')) if args.action in ('summary','prepare','draft') else json.dumps(result))
    if args.compat:
        return COMPAT_EXIT[result['compatibility']['status']]
    if args.action=='summary' and result['blocker_count']:
        return 1
    return 0 if result.get('records_complete',True) else 1


if __name__=='__main__':
    try:
        sys.exit(main())
    except KeyError as error:
        sys.exit(f"review scope unavailable: missing field {error}")
    except (ValueError, OSError, TypeError, RuntimeError, subprocess.CalledProcessError) as error:
        sys.exit('review scope unavailable: '+str(error))

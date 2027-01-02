from collections import defaultdict
import re
from pathlib import Path

from upstream import snapshot
from lib.validation import require, digest
from lib.git_ops import git, commit, paths
from lib.review.inventory import changes, untracked_paths, ids, workspace
from lib.review.verification import expand, field, verify


def target_paths(start, end):
    if start == end:
        return set()
    return set(paths(git('diff','--name-only','--no-renames','--no-ext-diff','--no-textconv',
                         '--ignore-submodules=none','-z',start,end,'--')))


def overlap(scope, changed):
    return {i[k] for i in scope['items'] if 'path' in i for k in ('old','path') if i[k] in changed}


def target_impact(scope, remote_tip):
    meta = scope['meta']
    changed = target_paths(meta['base'],meta['target'])
    freshness = 'unverified'
    if remote_tip is not None:
        require(len(remote_tip)==len(meta['target']) and re.fullmatch('[0-9a-f]+',remote_tip),
                'expected a full remote target commit ID')
        freshness = 'match' if remote_tip==meta['target'] else 'mismatch'
    return dict(paths=sorted(changed),overlap=sorted(overlap(scope,changed)),freshness=freshness)


def inventory_delta(scope, previous):
    require(previous['candidate']==digest(dict(meta=previous['meta'],items=previous['items'])), 'invalid prior inventory')
    old, new = previous['meta'],scope['meta']
    require(old['repo']==new['repo'] and bool(old['target_ref'])==bool(new['target_ref']), 'different review scope')
    changed = sorted(k for k in set(old)|set(new) if old.get(k)!=new.get(k))
    result = dict(candidate=scope['candidate'], changed_fields=changed,
                  added=sorted(ids(scope)-ids(previous)), removed=sorted(ids(previous)-ids(scope)),
                  unchanged_ids=sorted(ids(previous)&ids(scope)))
    if 'acceptance' in old or 'acceptance' in new:
        before, after = (m.get('acceptance',{}).get('mapping',{}) for m in (old,new))
        result['acceptance_changes'] = {k:dict(before=before.get(k),after=after.get(k))
                                        for k in sorted(before.keys()|after.keys()) if before.get(k)!=after.get(k)}
    result['removed_requirements'] = sorted(set(old['requirements'])-set(new['requirements']))
    require(re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}',old['head']) and commit(old['head'])==old['head'],
            'expected a full previous commit ID')
    if old.get('target') != new.get('target'):
        require(re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}',old['target']) and commit(old['target'])==old['target'],
                'expected a full previous target ID')
        result['target_overlap'] = sorted(overlap(scope,target_paths(old['target'],new['target'])))
    return result


def delta(scope, previous):
    result = inventory_delta(scope,previous)
    old, new = previous['meta'],scope['meta']
    if old.get('target') != new.get('target'):
        result['target_delta'] = list(changes('target',old['target'],new['target']))
    if old['head']!=new['head']:
        result['commit_delta'] = list(changes('revision',old['head'],new['head']))
    return result


def unique_blocks(scope):
    groups = defaultdict(list)
    for item in scope['items']:
        if item['kind']=='block':
            groups[item['signature']].append(item['id'])
    return {sig:keys[0] for sig,keys in groups.items() if len(keys)==1}


def rule_impact(previous, scope, missing):
    """Only implicitly discovered subtree rules have a known local boundary."""
    old, new = (s['meta']['rules'] for s in (previous,scope))
    changed = {k for k in old.keys() | new.keys() if old.get(k)!=new.get(k)}
    if missing or any(Path(k).parent == Path('.') or any(
            rules.get(k,{}).get('explicit') for rules in (old,new)) for k in changed):
        return ids(previous)
    if not changed:
        return set()
    roots = {Path(k).parent for k in changed}
    affected = {i['id'] for i in previous['items'] if 'path' in i
                and any(roots.intersection(Path(i[k]).parents) for k in ('old','path'))}
    return affected | {i['id'] for i in previous['items'] if 'path' not in i
                       and ('file' not in i or i['file'] in affected)}


def committed_matches(previous, scope, available):
    """Carry a net review to a commit only for byte-identical files and exact block ranges."""
    if previous['meta'].get('comparison')!='net' or scope['meta'].get('worktree'):
        return {}
    files = {}
    blocks = {}
    for item in previous['items']:
        if item.get('layer')=='net':
            files[item['path']] = item
        elif item['kind']=='block':
            blocks[(item['file'],*item['old_range'],*item['new_range'])] = item['id']
    pairs = {}
    for item in scope['items']:
        if item.get('layer')=='branch':
            old = files.get(item['path'])
            if old and all(old[k]==item[k] for k in ('old','before','after','kind','status')):
                pairs[item['id']] = old['id']
        elif item['kind']=='block' and item['file'] in pairs:
            key = (pairs[item['file']],*item['old_range'],*item['new_range'])
            if key in blocks:
                pairs[item['id']] = blocks[key]
    return {k:v for k,v in pairs.items() if v in available}


def reuse(scope, request):
    """Suggest evidence matches. Never infer unchanged intent or issue approvals."""
    previous = request['previous']
    report = expand(previous, request['report'])
    diff = inventory_delta(scope,previous)
    require(previous['meta']['version']==scope['meta']['version'], 'recollect after schema change')
    require(len(previous['items'])==len(ids(previous)), 'duplicate previous ID')
    checked = verify(previous,report)
    available = ids(previous)-set(checked['missing'])-set(checked['evidence_gaps'])
    available -= rule_impact(previous,scope,checked['missing_rules'])
    pending = set(checked['missing_hints'])
    available -= pending | {i['id'] for i in previous['items'] if i.get('file') in pending}
    # Behavior observations and baseline comparisons require a fresh decision.
    available -= {i['id'] for i in previous['items'] if i['kind']=='behavior'}
    # Scope changes can preserve code evidence, never a batch acceptance verdict.
    if 'acceptance' in diff['changed_fields']:
        available -= {i['id'] for i in previous['items'] if i['kind']=='requirement'}
    matches = {k:k for k in diff['unchanged_ids'] if k in available}
    matches.update(committed_matches(previous,scope,available))
    old = unique_blocks(previous)
    for sig,key in unique_blocks(scope).items():
        if old.get(sig) in available and key not in matches:
            matches[key] = old[sig]
    # Same-path changes on the target require new integration evidence, even for identical IDs.
    touched = set(diff.get('target_overlap',[]))
    affected = {i['id'] for i in scope['items'] if 'path' in i and touched.intersection((i['old'],i['path']))}
    for item in scope['items']:
        if item['id'] in affected or item.get('file') in affected:
            matches.pop(item['id'],None)
    reasons = {}
    for group in request.get('confirm',[]):
        reason = group['reason']
        require(isinstance(reason,str) and reason.strip(), 'missing applicability evidence')
        require(group['candidate']==scope['candidate'], 'stale applicability decision')
        require(group['previous']==previous['candidate'], 'wrong evidence source')
        require(group['changed_fields']==diff['changed_fields'], 'unacknowledged change of basis')
        for key in group['ids']:
            require(key in matches and key not in reasons, 'unmatched or duplicate confirmation')
            reasons[key] = reason

    # A partial report is never a pass. Keep the original evidence and its source.
    draft = dict(candidate=scope['candidate'], assignments=[], receipts=[])
    reverse = {matches[k]:k for k in reasons}
    for row in report['receipts']:
        groups = defaultdict(list)
        for key in row['ids']:
            if key in reverse:
                groups[reasons[reverse[key]]].append(key)
        for reason, keys in groups.items():
            current = [reverse[k] for k in keys]
            draft['assignments'].append(dict(unit=row['unit'],ids=current))
            receipt = {k:row[k] for k in ('unit','status','standards','specification','evidence')}
            if 'shared' in row:
                receipt['shared'] = row['shared']
            if row['status']=='alternative':
                receipt['reason'] = row['reason']
            receipt.update(candidate=scope['candidate'],ids=current,
                           origin=dict(candidate=previous['candidate'],ids=keys,reason=reason))
            draft['receipts'].append(receipt)
    return dict(candidate=scope['candidate'],changed_fields=diff['changed_fields'],
                needs_confirmation={k:v for k,v in matches.items() if k not in reasons},
                needs_review=sorted(ids(scope)-set(matches)),removed=diff['removed'],
                draft=draft, missing_rules=list(scope['meta']['rules']), missing=verify(scope,draft)['missing'])


def clean_checkout(head):
    # No global filters or external diff drivers. Fail closed on ambiguous state.
    flags = ('--no-ext-diff', '--no-textconv', '--name-only', '-z')
    # An intent-to-add placeholder can match either an absent path or an empty HEAD blob.
    for view in ('--ita-invisible-in-index', '--ita-visible-in-index'):
        if git('diff', '--cached', *flags, view, '--ignore-submodules=none', head, '--'):
            return False
    if untracked_paths():
        return False
    try:
        return not any(workspace(head, status_only=True)) and commit('HEAD') == head
    except (OSError, ValueError):
        # Unsupported or unreadable checkouts can still be reviewed as Git objects.
        return False


def coverage_prefixes(values):
    require(isinstance(values, list), 'invalid coverage paths')
    prefixes = []
    for value in values:
        require(isinstance(value, str), 'invalid coverage paths')
        prefix = value.removesuffix('/')
        require(prefix.strip() and not prefix.startswith('/') and '..' not in prefix.split('/')
                and str(Path(prefix)) == prefix and prefix != '.' and not set('*?[]').intersection(prefix),
                'invalid coverage paths')
        prefixes.append(prefix)
    return prefixes


def validation(scope, request):
    """Classify reported results, never grant coverage or approval."""
    previous = request['previous']
    diff = inventory_delta(scope, previous)
    changes = set(diff['added'] + diff['removed'])
    files = {item[key] for inventory in (scope, previous) for item in inventory['items']
             if item['id'] in changes and 'path' in item for key in ('old', 'path') if key in item}
    require(previous.get('kit_snapshot') == snapshot(), 'validation tool version changed')
    require(isinstance(request['checks'], list) and request['checks'], 'missing validation checks')
    same = scope['candidate'] == previous['candidate']
    stable = not set(diff['changed_fields']).difference({'hints'}) and bool(files)
    results = []
    for check in request['checks']:
        require(check['candidate'] == previous['candidate'], 'wrong validation candidate')
        status = check['result']
        require(status in ('passed', 'failed', 'blocked', 'skipped', 'not_run'), 'invalid validation result')
        field(check, 'command')
        field(check, 'evidence')
        prefixes = coverage_prefixes(check.get('paths', []))
        if status == 'passed':
            affected = any(f == x or f.startswith(x+'/') for x in prefixes for f in files)
            status = ('current' if same else 'prior_paths_unchanged'
                      if stable and prefixes and not affected else 'needs_rerun')
        result = dict(check, classification=status)
        if 'paths' in check:
            result['paths'] = prefixes
        results.append(result)
    return dict(candidate=scope['candidate'], checks=results)

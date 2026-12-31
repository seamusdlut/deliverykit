from collections import Counter, defaultdict

from lib.review.verification import verify


def prepare(scope):
    """Short working index. Numbering is local to this exact candidate."""
    meta = scope['meta']
    index = []
    for number,item in enumerate(scope['items'],1):
        if item['kind']=='block':
            index.append([number,'block',item['old_range'],item['new_range']])
        elif 'path' in item:
            index.append([number,item['layer'],item['status'],item['path']]+
                         ([item['old']] if item['old']!=item['path'] else []))
        elif item['kind']=='behavior':
            index.append([number,item['kind'],item['signal'],item['subject'],item['id']])
        elif item['kind']=='requirement':
            index.append([number,item['kind'],item['name'],item.get('role')])
        else:
            index.append([number,'history',item['commit']])
    return dict(candidate=scope['candidate'],index=index,
                counts=Counter(i['kind'] for i in scope['items']),
                basis={k:meta[k] for k in ('branch','head','base','target','source','worktree','acceptance') if k in meta},
                rules={k:v['required'] for k,v in meta['rules'].items()},
                rule_changes={k:[v['status'],v['target_status']] for k,v in meta['rules'].items()
                              if v['needs_impact'] or v['status']=='added'},
                specs=dict(candidate=meta['candidate_spec'],external=meta['spec']),
                hints={i['path']+'@'+i['layer']:dict(file=i['id'],signals=meta['hints'][i['id']])
                       for i in scope['items'] if i['id'] in meta['hints']})


def draft(scope):
    """Leave all professional judgments and the blocker declaration unset."""
    groups, observations = {}, {}
    for number,item in enumerate(scope['items'],1):
        owner = item.get('file',item['id'])
        if owner not in groups:
            groups[owner] = dict(unit='u'+str(number),ids=[],status='pending',
                                 standards='',specification='',evidence='')
        groups[owner]['ids'].append(number)
        if item['kind']=='behavior':
            observations[item['id']] = dict.fromkeys(item['checks'],'')
            observations[item['id']].update(status='pending', evidence='')
    result = dict(candidate=scope['candidate'],groups=list(groups.values()))
    if observations:
        result['behaviors'] = observations
    if scope['meta']['hints']:
        result['excluded_hints'] = dict.fromkeys(scope['meta']['hints'],'')
    if scope['meta']['rules']:
        result['rules'] = {k:dict(sha256=v['sha256'],status='pending',reason='',evidence='')
                           for k,v in scope['meta']['rules'].items()}
        for name,rule in scope['meta']['rules'].items():
            if rule['needs_impact']:
                result['rules'][name].update(baseline_sha256=rule['baseline_sha256'],
                                             target_sha256=rule['target_sha256'],impact='')
    return result


def summary(scope, report):
    checked = verify(scope,report)
    missing = set(checked['missing'])
    coverage = defaultdict(lambda:dict(total=0,recorded=0))
    for item in scope['items']:
        counts = coverage[item['kind']]
        counts['total'] += 1
        counts['recorded'] += int(item['id'] not in missing)
    result = {k:len(v) if isinstance(v,list) else v for k,v in checked.items()}
    result.update(candidate=scope['candidate'],coverage=coverage,
                  behavior_status=Counter(row['status'] for row in report.get('behaviors',{}).values()))
    return result

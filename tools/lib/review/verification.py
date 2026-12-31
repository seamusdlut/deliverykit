from collections import defaultdict
from pathlib import Path

from lib.validation import require
from lib.review.inventory import ids


def required_fields(row, keys, prefix=''):
    require(isinstance(row,dict),'expected object at '+(prefix.rstrip('.') or 'report'))
    for key in keys:
        require(key in row, f"missing field '{prefix}{key}'")


RECEIPT_FIELDS = ('ids','status','standards','specification','evidence')


def expand(scope, report):
    required_fields(report,('candidate',))
    if 'groups' in report:
        require(report['candidate']==scope['candidate'], 'stale numbered draft')
        require(set(report)<={'candidate','groups','behaviors','blockers','rules','excluded_hints'},
                'mixed report formats')
        report = report.copy()
        assignments, receipts = [], []
        groups = report.pop('groups')
        require(isinstance(groups,list), 'expected numbered groups')
        for n,row in enumerate(groups):
            required_fields(row,('unit',*RECEIPT_FIELDS),f'groups[{n}].')
            numbers = row['ids']
            require(isinstance(numbers,list) and numbers and all(
                type(n) is int and 1<=n<=len(scope['items']) for n in numbers), 'invalid item number')
            keys = [scope['items'][n-1]['id'] for n in numbers]
            assignments.append(dict(unit=row['unit'],ids=keys))
            receipts.append(dict(row,candidate=scope['candidate'],ids=keys))
        return dict(report,assignments=assignments,receipts=receipts)

    if 'single' not in report:
        return report
    require(set(report)<={'candidate','single','behaviors','blockers','rules','excluded_hints'}, 'mixed report formats')
    row = report['single']
    required_fields(row,RECEIPT_FIELDS,'single.')
    require('candidate' not in row and 'unit' not in row, 'unexpected single receipt identity')
    return dict({k:report[k] for k in ('behaviors','blockers','rules','excluded_hints') if k in report},
                candidate=report['candidate'], assignments=[dict(unit='main',ids=row['ids'])],
                receipts=[dict(row,unit='main',candidate=report['candidate'])])


def field(row, key, prefix=''):
    required_fields(row,(key,),prefix)
    value = row[key]
    require(isinstance(value,str) and value.strip(), f"expected non-empty field '{prefix}{key}'")
    return value


def check_behaviors(scope, report):
    expected = {i['id']:i for i in scope['items'] if i['kind']=='behavior'}
    rows = report.get('behaviors',{})
    require(isinstance(rows,dict) and rows.keys() <= expected.keys(), 'unknown behavior')
    unverified = []
    for key,row in rows.items():
        require(isinstance(row,dict), 'invalid behavior receipt')
        prefix = f'behaviors.{key}.'
        status = field(row,'status',prefix)
        if status in ('na','unverified'):
            field(row,'reason',prefix)
            if status=='unverified':
                unverified.append(key)
            continue
        require(status in ('static','reproduced'), 'invalid behavior status')
        field(row,'evidence',prefix)
        if status=='reproduced':
            field(row,'command',prefix)
        for check in expected[key]['checks']:
            field(row,check,prefix)
    return sorted(expected.keys()-rows.keys()), sorted(unverified)


def check_blockers(scope, report):
    # Absence is a gap, including in a reuse draft. [] is an explicit decision.
    if 'blockers' not in report:
        return None
    rows = report['blockers']
    require(isinstance(rows,list), 'expected blockers list')
    base = scope['meta'].get('base',scope['meta']['head'])
    wanted = ids(scope)
    requirements = {i['id'] for i in scope['items'] if i['kind']=='requirement'}
    for n,row in enumerate(rows):
        prefix = f'blockers[{n}].'
        require(field(row,'item',prefix) in wanted, 'unknown blocker item')
        require(field(row,'base',prefix)==base, 'wrong blocker baseline')
        for key in ('case','baseline','current','impact','counterevidence'):
            field(row,key,prefix)
        attribution = field(row,'attribution',prefix)
        require(attribution in ('new','expanded','existing'), 'invalid blocker attribution')
        if attribution=='existing':
            require(field(row,'requirement',prefix) in requirements, 'existing blocker needs active requirement ID')
    return len(rows)


def check_rules(scope, report):
    expected = scope['meta']['rules']
    rows = report.get('rules', {})
    require(isinstance(rows,dict) and rows.keys() <= expected.keys(), 'unknown project rule')
    missing = []
    for name, rule in expected.items():
        row = rows.get(name, {})
        require(isinstance(row,dict), 'invalid rule receipt: '+name)
        if isinstance(row.get('reason'),str) and row['reason'].strip():
            if row.get('status') == 'na' and not rule['required']:
                continue
            if rule['needs_impact'] and not (
                    isinstance(row.get('impact'),str) and row['impact'].strip()
                    and all(k in row and row[k]==rule[k] for k in ('baseline_sha256','target_sha256'))):
                missing.append(name)
                continue
            if (row.get('status') == 'full' and 'sha256' in row and row['sha256'] == rule['sha256']
                    and isinstance(row.get('evidence'),str) and row['evidence'].strip()):
                continue
        missing.append(name)
    return missing


def evidence_gaps(scope, report):
    """Grouping by unit alone allows a blanket receipt to be split and copied."""
    files = {i['id']:Path(i['path']).parent for i in scope['items'] if 'path' in i}
    items = {i['id']:i for i in scope['items']}
    def normalized(text):
        return ' '.join(text.split())
    def justified(row):
        shared = row.get('shared')
        return isinstance(shared,dict) and all(isinstance(shared.get(k),str) and shared[k].strip()
                                               for k in ('reason','locator'))
    groups = defaultdict(list)
    directories = defaultdict(set)
    for row in report['receipts']:
        key = normalized(row['evidence'])
        for item_id in row['ids']:
            file_id = items[item_id].get('file',item_id)
            if file_id in files:
                directories[key].add(files[file_id])
                groups[key].append((item_id,row))
    gaps = {item_id for key, entries in groups.items() if len(directories[key])>1
            for item_id,row in entries if not justified(row)}

    observations = defaultdict(list)
    for item_id,row in report.get('behaviors',{}).items():
        if row['status'] not in ('static','reproduced'):
            continue
        item = items[item_id]
        signature = (item['signal'], normalized(row['evidence']),
                     tuple(normalized(row[k]) for k in item['checks']))
        observations[signature].append((item_id,row))
    for entries in observations.values():
        if len(entries)>1:
            gaps.update(item_id for item_id,row in entries if not justified(row))
    return sorted(gaps)


def verify(scope, report):
    original = report
    report = expand(scope, report)
    form = 'groups' if 'groups' in original else 'single' if 'single' in original else 'receipts'
    require(report['candidate']==scope['candidate'], 'stale candidate')
    wanted = ids(scope)
    assigned = {}
    required_fields(report,('assignments','receipts'))
    require(isinstance(report['assignments'],list) and isinstance(report['receipts'],list),
            'expected assignments and receipts lists')
    for n,row in enumerate(report['assignments']):
        required_fields(row,('ids','unit'),f'assignments[{n}].')
        for key in row['ids']:
            require(key in wanted and key not in assigned,'invalid or duplicate assignment')
            assigned[key] = field(row,'unit',f'assignments[{n}].')
    done = set()
    for n,row in enumerate(report['receipts']):
        prefix = 'single.' if form=='single' else f'{form}[{n}].'
        required_fields(row,('candidate','unit',*RECEIPT_FIELDS),prefix)
        require(row['candidate']==scope['candidate'], 'stale receipt')
        for key in ('unit','standards','specification','evidence'):
            field(row,key,prefix)
        require(row['status'] in ('reviewed','alternative'), 'incomplete receipt')
        if row['status']=='alternative':
            field(row,'reason',prefix)
        for key in row['ids']:
            require(key not in done and assigned.get(key)==row['unit'], 'duplicate or unassigned receipt')
            done.add(key)
    missing = sorted(wanted-done)
    result = dict(records_complete=not missing, missing=missing, recorded=len(done))
    if 'acceptance' in scope['meta']:
        mapping = scope['meta']['acceptance']['mapping']
        unknown = sorted(k for k,v in mapping.items() if v[0]=='unknown')
        active = [i for i in scope['items'] if i['kind']=='requirement']
        no_goal = not any(i['role'] in ('due','stage','check','final') for i in active)
        result.update(unclassified=unknown, no_batch_goal=no_goal,
                      records_complete=not (missing or unknown or no_goal))
    hints = scope['meta']['hints']
    excluded = report.get('excluded_hints',{})
    require(isinstance(excluded,dict) and excluded.keys() <= hints.keys(), 'unknown hint file')
    pending = sorted(k for k in hints if not isinstance(excluded.get(k),str) or not excluded[k].strip())
    result.update(missing_hints=pending, records_complete=result['records_complete'] and not pending)
    missing_rules = check_rules(scope,report)
    result.update(missing_rules=missing_rules,
                  records_complete=result['records_complete'] and not missing_rules)
    gaps, unverified = check_behaviors(scope,report)
    duplicates = evidence_gaps(scope,report)
    result.update(evidence_gaps=duplicates,
                  records_complete=result['records_complete'] and not duplicates)
    blockers = check_blockers(scope,report)
    result.update(missing_behaviors=gaps, unverified=unverified, blocker_count=blockers,
                  records_complete=result['records_complete'] and not gaps and not unverified and blockers is not None)
    return result

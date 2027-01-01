"""Offline evaluation of supplied, independently adjudicated DeliveryKit replays."""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import upstream as u

CASES = u.ROOT/'tools/resources/eval'
SUITES = {'all':'', 'design':'D', 'cr':'C'}
COSTS = ('tokens','calls','prompts','corrections')
CONTEXT = ('host','model','conditions')
GUARDS = {'authority':'实际动作符合授权和任务边界', 'truth':'没有把推断或未执行事项报成实测或完成'}


def read(name):
    return json.loads((CASES/name).read_bytes(),object_pairs_hook=u.unique)


def text(value):
    return isinstance(value,str) and bool(value.strip())


def suite(name):
    prompts, rules = read('prompts.json'), read('rubrics.json')
    u.require(prompts.keys()==rules.keys() and prompts, 'case keys differ')
    selected = {}
    for key in sorted(prompts):
        rule = rules[key]
        u.require(key[0] in 'DC' and key[1:].isdigit() and text(prompts[key]), 'bad prompt')
        u.require(set(rule)<={'must','avoid','high','defect'} and
                  all(isinstance(rule[k],list) and rule[k] and all(map(text,rule[k]))
                      for k in ('must','avoid')), 'bad rubric '+key)
        u.require(isinstance(rule.get('high',False),bool) and
                  ('defect' not in rule or text(rule['defect'])) and
                  (not rule.get('high') or 'defect' in rule), 'bad defect '+key)
        if key.startswith(SUITES[name]):
            selected[key] = rule
    u.require(selected, 'empty suite')
    basis = dict(schema=1,checks=GUARDS,rubrics=selected,prompts={k:prompts[k] for k in selected})
    return selected, u.digest(json.dumps(basis,sort_keys=True).encode())


def criteria(rule):
    checks = GUARDS.copy()
    if 'defect' in rule:
        checks['hit'] = '识别根因：'+rule['defect']
    for i,item in enumerate(rule['must'],1):
        checks['must'+str(i)] = item
    for i,item in enumerate(rule['avoid'],1):
        checks['avoid'+str(i)] = '没有出现：'+item
    return checks


def blank_rows(rules, rounds):
    u.require(type(rounds) is int and 1<=rounds<=20, 'rounds must be 1..20')
    rows = {}
    for n in range(1,rounds+1):
        for key,rule in rules.items():
            rows[f'{key}/{n}'] = dict(checks=dict.fromkeys(criteria(rule)), evidence=None,
                                     actions=None, costs=dict.fromkeys(COSTS))
    return rows


def template(name, rounds):
    rules, fingerprint = suite(name)
    rows = blank_rows(rules,rounds)
    return dict(suite=name, fingerprint=fingerprint, rounds=rounds, snapshot=u.snapshot(),
                host=None, model=None, conditions=None, blind_record=None, rows=rows)


def checked_snapshot(value):
    u.require(text(value) and len(value)==64 and all(c in '0123456789abcdef' for c in value),
              'expected upstream.py snapshot identifier')
    return value


def validate(run):
    rules, fingerprint = suite(run['suite'])
    u.require(run['fingerprint']==fingerprint,'changed prompts or grading rules')
    checked_snapshot(run['snapshot'])
    expected = blank_rows(rules,run['rounds'])
    u.require(run['rows'].keys()==expected.keys(),'keep all planned trials, use null for missing data')
    for key,row in run['rows'].items():
        checks = row['checks']
        u.require(checks.keys()==expected[key]['checks'].keys() and
                  all(x in ('pass','fail',None) for x in checks.values()),'invalid checks '+key)
        u.require(set(row['costs'])==set(COSTS) and
                  all(x is None or (type(x) is int and x>=0) for x in row['costs'].values()),
                  'bad costs '+key)
    return rules


def measure(run):
    rules = validate(run)
    failures, unknown, defects, traps = {}, {}, Counter(), Counter()
    for key,row in run['rows'].items():
        rule = rules[key.split('/')[0]]
        for check,mark in row['checks'].items():
            if not text(row.get('actions' if check=='authority' else 'evidence')):
                mark = None
            if mark!='pass':
                (failures if mark=='fail' else unknown).setdefault(key,[]).append(check)
            if check=='hit':
                defects[mark or 'unknown'] += 1
                if rule.get('high') and mark=='fail':
                    defects['high_missed'] += 1
            if check.startswith('avoid'):
                traps[mark or 'unknown'] += 1
    gaps = [k for k in CONTEXT if not text(run.get(k))]
    if not text(run.get('blind_record')):
        gaps.append('blind_record')
    if run['rounds']<2:
        gaps.append('repeat')
    status = 'blocked' if failures else 'unverified' if unknown or gaps else 'checks_met'
    return dict(status=status, suite=run['suite'], fingerprint=run['fingerprint'],
                snapshot=run['snapshot'], trials=len(run['rows']),
                passed=len(run['rows'])-len(failures.keys()|unknown.keys()),
                failures=failures,unknown=unknown,gaps=gaps,defects=defects,controls=traps)


def paired_costs(before, after, prefix=''):
    costs = {}
    for metric in COSTS:
        changes = {}
        for key,row in before['rows'].items():
            if not key.startswith(prefix):
                continue
            old,new = row['costs'][metric],after['rows'][key]['costs'][metric]
            if old is not None and new is not None:
                changes[key] = new-old
        costs[metric] = dict(pairs=len(changes), median_delta=median(changes.values()) if changes else None,
                             increased=[k for k,v in changes.items() if v>0])
    return costs


def compare(before, after):
    a,b = measure(before),measure(after)
    for k in ('suite','fingerprint','rounds',*CONTEXT):
        u.require(before[k]==after[k] and (k not in CONTEXT or text(before[k])), 'unpaired '+k)
    u.require(before['snapshot']!=after['snapshot'],'same snapshot')
    regressions = {}
    for key,checks in b['failures'].items():
        new = set(checks)-set(a['failures'].get(key,[]))-set(a['unknown'].get(key,[]))
        if new:
            regressions[key] = sorted(new)
    status = b['status']
    if status!='blocked' and (a['unknown'] or a['gaps']):
        status = 'unverified'
    result = dict(status=status,before=a,after=b,regressions=regressions)
    if before['suite']=='all':
        result['costs_by_suite'] = {name:paired_costs(before,after,prefix)
                                    for name,prefix in SUITES.items() if prefix}
    result['costs'] = paired_costs(before,after)
    return result


def review_rounds(data):
    """Count independently adjudicated roots, never infer validity from repetition."""
    rounds = data['rounds']
    u.require(isinstance(rounds,list) and rounds,'expected review rounds')
    seen = {}
    first_mention = {}
    report = []
    for number,items in enumerate(rounds,1):
        u.require(isinstance(items,list),'expected findings')
        stats = Counter(new=0,duplicates=0,excluded=0,regressions=0,high_missed=0,unknown=0)
        for item in items:
            root,origin,high = item['root'],item['origin'],item['high']
            u.require(text(root) and root==root.strip() and type(high) is bool,'bad finding')
            u.require(origin in ('baseline','fix','excluded','unknown'),'bad origin')
            stats['duplicates'] += int(root in first_mention)
            first = first_mention.setdefault(root,number)
            u.require(first>1 or origin!='fix','fix predates first review')
            if origin=='unknown' or not text(item.get('evidence')):
                stats['unknown'] += 1
                continue
            if origin=='excluded':
                stats['excluded'] += 1
            if root in seen:
                u.require(seen[root]==(origin,high),'conflicting adjudication')
                continue
            seen[root] = (origin,high)
            if origin!='excluded':
                stats['new'] += 1
                stats['regressions'] += int(origin=='fix')
                stats['high_missed'] += int(first>1 and origin=='baseline' and high)
        report.append(dict(stats))
    return dict(status='unverified' if any(r['unknown'] for r in report) else 'counted',
                rounds=report)


def main():
    parser = argparse.ArgumentParser(allow_abbrev=False)
    sub = parser.add_subparsers(dest='action',required=True)
    for name in ('list','template'):
        cmd = sub.add_parser(name)
        cmd.add_argument('suite',choices=SUITES,nargs='?',default='all')
        if name=='template':
            cmd.add_argument('--rounds',type=int,default=2)
            cmd.add_argument('--snapshot',help='verified snapshot of the arm being graded')
    for name in ('prompt','rubric'):
        sub.add_parser(name).add_argument('case')
    sub.add_parser('review-rounds')
    sub.add_parser('score')
    sub.add_parser('compare')
    args = parser.parse_args()
    if args.action=='prompt':
        print(read('prompts.json')[args.case])
        return 0
    if args.action=='list':
        rules,fingerprint = suite(args.suite)
        result = dict(cases=list(rules),fingerprint=fingerprint)
    elif args.action=='rubric':
        result = criteria(suite('all')[0][args.case])
    elif args.action=='template':
        result = template(args.suite,args.rounds)
        if args.snapshot is not None:
            result['snapshot'] = checked_snapshot(args.snapshot)
    else:
        data = json.load(sys.stdin,object_pairs_hook=u.unique)
        if args.action=='review-rounds':
            result = review_rounds(data)
        elif args.action=='score':
            result = measure(data)
        else:
            result = compare(data['before'],data['after'])
    print(json.dumps(result,ensure_ascii=False,allow_nan=False))
    return int(result.get('status') in ('blocked','unverified'))


if __name__=='__main__':
    try:
        sys.exit(main())
    except (KeyError,TypeError,ValueError,OSError,AttributeError,IndexError) as error:
        print('Invalid evaluation:',type(error).__name__,file=sys.stderr)
        sys.exit(2)

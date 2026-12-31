"""Minimum merge verification policy and command-free evidence comparison."""
import os
from pathlib import Path
import re

from lib.git_ops import git, paths
from lib.validation import digest, require


MANIFESTS = {'pom.xml', 'package.json', 'pyproject.toml', 'requirements.txt', 'go.mod',
             'cargo.toml', 'build.gradle', 'build.gradle.kts', 'dockerfile', 'package-lock.json'}
LEVELS = ('L1', 'L2', 'L3')


def minimum(meta):
    level = 'L1'
    for tip in {meta['head'], meta['target']} - {meta['base']}:
        # Include both names of renames, including code renamed to documentation.
        names = git('diff', '--no-ext-diff', '--no-renames', '--ignore-submodules=none',
                    '--name-only', '-z', meta['base'], tip, '--')
        for name in paths(names):
            path = Path(name.lower())
            if (path.name in MANIFESTS or path.suffix in {'.sql','.proto','.graphql','.lock','.yaml',
                    '.yml','.toml','.ini','.properties','.json','.xml','.conf','.env'}
                    or {'migrations','migration','config'} & set(path.parts)):
                return 'L3'
            if path.suffix not in {'.md','.rst','.adoc'}:
                level = 'L2'
    return level


def validate_plan(plan):
    require(isinstance(plan,dict) and set(plan) <= {'required','checks'}, 'invalid check plan')
    checks, required = plan.get('checks'), plan.get('required',[])
    require(isinstance(checks,list) and isinstance(required,list), 'expected check and requirement lists')
    def valid(name):
        return isinstance(name,str) and re.fullmatch(r'[A-Za-z0-9_.-]{1,80}',name) and name not in LEVELS
    require(all(map(valid,required)) and len(set(required))==len(required), 'invalid required IDs')
    seen = set()
    for step in checks:
        require(isinstance(step,dict) and set(step)=={'id','argv','level'}, 'invalid check fields')
        require(valid(step['id']) and step['id'] not in seen, 'invalid or duplicate check ID')
        seen.add(step['id'])
        require(step['level'] in ('L2','L3'), 'expected L2 or L3')
        argv = step['argv']
        require(isinstance(argv,list) and argv and all(isinstance(v,str) and '\0' not in v for v in argv)
                and os.path.isabs(argv[0]), 'expected absolute executable and arguments')
    return checks


def report(result, plan, meta):
    checks = plan['checks']
    outcomes = result.pop('outcomes', [])
    rows = [dict(id=step['id'],level=step['level'],
                 **(outcomes[i] if i<len(outcomes) else dict(status='not_run')))
            for i,step in enumerate(checks)]
    needed = list(LEVELS[:LEVELS.index(result['minimum'])+1]) + plan.get('required',[])
    covered = {'L1'} if result.get('tree') else set()
    for row in rows:
        if row['status']=='passed':
            covered.update((row['level'],row['id']))
    missing = [key for key in needed if key not in covered]
    if result['status'] in ('clean','passed'):
        result['status']='unverified' if missing else 'passed'
    if len(rows)==1 and 'exit_code' in rows[0]:
        result['exit_code']=rows[0]['exit_code']
    result.update(checks=rows,required=needed,missing=missing,plan_digest=digest(plan),
                  scope_digest=digest(meta),version=1)
    result['checksum']=digest(result)
    return result


def compare(current, plan, meta, previous):
    require(isinstance(previous,dict), 'expected previous merge report')
    expected = dict(plan_digest=digest(plan),scope_digest=digest(meta),version=1,
                    **{k:current.get(k) for k in ('head','base','target','tree','minimum')})
    same = (current['status']=='clean' and previous.get('freshness')!='stale'
            and current.get('tree') and all(previous.get(k)==v for k,v in expected.items())
            and previous.get('checksum')==digest({k:v for k,v in previous.items() if k not in ('checksum','freshness')}))
    if not same:
        current['status']='unverified'
        return dict(report(current,plan,meta),freshness='stale')
    return dict(previous,freshness='current')

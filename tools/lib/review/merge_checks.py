"""Minimum merge verification policy and command-free evidence comparison."""
import os
from pathlib import Path
import re

from lib.git_ops import git, paths
from lib.validation import digest, require


MANIFESTS = {'pom.xml', 'package.json', 'pyproject.toml', 'requirements.txt', 'go.mod',
             'cargo.toml', 'build.gradle', 'build.gradle.kts', 'dockerfile', 'package-lock.json'}
LEVELS = ('L1', 'L2', 'L3')


def path_level(name):
    path = Path(name.lower())
    if (path.name in MANIFESTS or path.suffix in {'.sql','.proto','.graphql','.lock','.yaml',
            '.yml','.toml','.ini','.properties','.json','.xml','.conf','.env'}
            or {'migrations','migration','config'} & set(path.parts)):
        return 'L3'
    return 'L1' if path.suffix in {'.md','.rst','.adoc'} else 'L2'


def minimum(meta):
    level = 'L1'
    changed = set()
    for tip in {meta['head'], meta['target']} - {meta['base']}:
        # Include both names of renames, including code renamed to documentation.
        diff = git('diff', '--no-ext-diff', '--no-renames', '--ignore-submodules=none',
                   '--raw', '-z', meta['base'], tip, '--')
        records = iter(paths(diff))
        for header in records:
            before, after = header[1:].split()[:2]
            name = next(records)
            changed.add(name)
            level = max(level, path_level(name))
            if {before, after} & {'120000', '160000'}:
                level = max(level, 'L2')
            if level == 'L3':
                return level

    # Changed links were classified above. Unchanged links can expose a
    # documentation file as code or a build manifest on either side.
    if changed:
        for row in paths(git('ls-tree', '-rz', meta['base'])):
            if not row.startswith('120000 '):
                continue
            header, name = row.split('\t', 1)
            consumer = path_level(name)
            if consumer <= level:
                continue
            target = os.fsdecode(git('cat-file', 'blob', header.split()[2]))
            # Lexical matching only raises the floor. Checkout independently
            # validates each directory and rejects indirect or external links.
            if os.path.normpath(os.path.join(os.path.dirname(name), target)) in changed:
                level = consumer
                if level == 'L3':
                    break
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

"""Read-only inventory of DeliveryKit's own agent-facing Markdown."""
import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'))
import upstream as u


def files(scope):
    if scope == 'all':
        yield from (ROOT/'skills').rglob('*.md')
    else:
        yield from (ROOT/'skills'/scope).rglob('*.md')
    yield from (ROOT/'adapters').glob('**/*.md' if scope == 'all' else '*.md')
    if scope != 'automate-delivery':
        yield ROOT/u.GUIDE


def inventory(paths):
    sizes, sentences, broken = {}, {}, []
    for path in sorted(paths):
        key = str(path.relative_to(ROOT))
        u.require(path.resolve() == path and path.is_file(), 'invalid rule file: '+key)
        raw = path.read_bytes()
        sizes[key] = len(raw)
        body = raw.decode('utf-8')
        # Only inspect literal relative links. Never follow them to load more text.
        for link in re.findall(r'\]\(([^)]+)\)', body):
            target = link.partition('#')[0]
            if not target or '://' in target:
                continue
            absolute = (path.parent/target).resolve()
            if not absolute.is_relative_to(ROOT) or not absolute.is_file():
                broken.append([key,link])
        for n,line in enumerate(body.splitlines(),1):
            if line.startswith(('#','|','---')):
                continue
            for part in re.split('[。！？]',line):
                claim = re.sub(r'^(?:- |\d+\. )','',part.strip())
                if len(claim) >= 12:
                    sentences.setdefault(claim, []).append(f'{key}:{n}')
    return dict(files=sizes, bytes=sum(sizes.values()), broken_links=broken,
                duplicates=[refs for refs in sentences.values() if len(refs)>1])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scope',nargs='?',choices=('all','delivery-mode','automate-delivery'),default='all')
    parser.add_argument('--expect')
    args=parser.parse_args()
    snap=u.snapshot()
    u.require(not args.expect or snap==args.expect,'task snapshot changed')
    result=inventory(files(args.scope))
    required = ('delivery-mode','automate-delivery') if args.scope == 'all' else (args.scope,)
    for name in required:
        u.require(f'skills/{name}/SKILL.md' in result['files'], 'missing skill: '+name)
    u.require(u.snapshot()==snap,'task snapshot changed during audit')
    print(json.dumps(dict(snapshot=snap, scope=args.scope, **result),ensure_ascii=False))


if __name__=='__main__':
    try:
        main()
    except (ValueError,OSError,RuntimeError) as error:
        sys.exit('rule audit: '+str(error))

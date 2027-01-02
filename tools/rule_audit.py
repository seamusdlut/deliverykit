"""Read-only inventory of DeliveryKit's own agent-facing Markdown."""
import argparse
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'))
import upstream as u
from paths import local_links, resolve_link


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
    headings, broken_anchors = {}, []
    for path in sorted(paths):
        key = str(path.relative_to(ROOT))
        u.require(path.resolve() == path and path.is_file(), 'invalid rule file: '+key)
        raw = path.read_bytes()
        sizes[key] = len(raw)
        body = raw.decode('utf-8')
        # Only read anchor targets after checking that they resolve inside KIT.
        for _, link in local_links(body, anchors=True):
            try:
                target = resolve_link(path, link, ROOT)
                anchor = link.partition('#')[2]
                if anchor and target.suffix == '.md':
                    if target not in headings:
                        text = re.sub(r'^```.*?^```[ \t]*$', '', target.read_text(encoding='utf-8'),
                                      flags=re.M | re.S)
                        headings[target] = set(re.findall(r'^#{1,6} (.+)$', text, re.M))
                    if anchor not in headings[target]:
                        broken_anchors.append([key,link])
            except (OSError, RuntimeError, ValueError):
                broken.append([key,link])
        for n,line in enumerate(body.splitlines(),1):
            if line.startswith(('#','|','---')):
                continue
            for part in re.split('[。！？]',line):
                claim = re.sub(r'^(?:- |\d+\. )','',part.strip())
                if len(claim) >= 12:
                    sentences.setdefault(claim, []).append(f'{key}:{n}')
    groups = {}
    for refs in sentences.values():
        if len(refs) > 1:
            locations = tuple(refs)
            groups[locations] = groups.get(locations, 0) + 1
    return dict(files=sizes, bytes=sum(sizes.values()), broken_links=broken, broken_anchors=broken_anchors,
                duplicates=[list(refs) for refs in groups], duplicate_counts=list(groups.values()))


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

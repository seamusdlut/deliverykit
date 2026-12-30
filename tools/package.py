"""Create a portable source bundle without machine state or Git object stores."""
from pathlib import Path
import tarfile

ROOT = Path(__file__).resolve().parents[1]


def sources():
    for name in ('.gitignore','README.md','deliverykit.example.json','upstream.lock','Install-DeliveryKit.command','Install-Pstack-Entries.command'):
        yield ROOT/name
    for folder, pattern in [('tools','*.py'),('adapters','*.md'),('adapters','*.py'),('adapters','openai.yaml'),('skills','*.md'),
                            ('skills','*.py'),('skills','openai.yaml'),('docs','*.md')]:
        yield from sorted((ROOT/folder).rglob(pattern))
    for name in ('check.py','complexity_cases.py','scenarios.md','eval/prompts.json','eval/rubrics.json','fixtures/codex/cli.jsonl','fixtures/qoder/stream.jsonl'):
        yield ROOT/'tests'/name


if __name__ == '__main__':
    target = ROOT/'dist/deliverykit.tar.gz'
    if target.is_symlink() or target.parent.is_symlink():
        raise SystemExit('unexpected output symlink')
    target.parent.mkdir(exist_ok=True)
    with tarfile.open(target,'w:gz') as bundle:
        for p in sources():
            if p.resolve() != p or not p.is_file():
                raise SystemExit('missing or linked source: '+str(p))
            info = bundle.gettarinfo(str(p), 'deliverykit/'+str(p.relative_to(ROOT)))
            info.uid = info.gid = 0
            info.uname = info.gname = ''
            with p.open('rb') as source:
                bundle.addfile(info,source)
    print(target)

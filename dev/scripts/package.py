"""Create a product bundle without machine state or Git object stores."""
from pathlib import Path
import tarfile

ROOT = Path(__file__).resolve().parents[2]


def sources():
    for name in ('README.md','deliverykit.example.json','upstream.lock','Install-DeliveryKit.command','Install-Pstack-Entries.command'):
        yield ROOT/name
    for folder in ('tools', 'adapters', 'skills'):
        yield from sorted((ROOT/folder).rglob('*.py'))
    for folder in ('adapters', 'skills'):
        yield from sorted((ROOT/folder).rglob('openai.yaml'))
    for folder in ('adapters', 'skills', 'docs'):
        yield from sorted((ROOT/folder).rglob('*.md'))
    for name in ('prompts.json', 'rubrics.json'):
        yield ROOT/'tools/resources/eval'/name


def main():
    target = ROOT/'dev/dist/deliverykit.tar.gz'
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


if __name__ == '__main__':
    main()

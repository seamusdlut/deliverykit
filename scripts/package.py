"""Create a portable source bundle without machine state or Git object stores."""
from pathlib import Path
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tools'))
from paths import MAINTENANCE_SCRIPTS, TEST_DATA_DIRS


def sources():
    for name in ('.gitignore','README.md','deliverykit.example.json','upstream.lock','Install-DeliveryKit.command','Install-Pstack-Entries.command'):
        yield ROOT/name
    for name in MAINTENANCE_SCRIPTS:
        yield ROOT/'scripts'/name
    yield ROOT/'tests/check.py'
    for pattern in ('__init__.py', 'support.py', 'test_*.py'):
        for path in sorted((ROOT/'tests').rglob(pattern)):
            if path.relative_to(ROOT/'tests').parts[0] not in TEST_DATA_DIRS:
                yield path
    for folder in ('tools', 'adapters', 'skills'):
        yield from sorted((ROOT/folder).rglob('*.py'))
    for folder in ('adapters', 'skills'):
        yield from sorted((ROOT/folder).rglob('openai.yaml'))
    for folder in ('adapters', 'skills', 'docs'):
        yield from sorted((ROOT/folder).rglob('*.md'))
    for name in ('scenarios.md','eval/prompts.json','eval/rubrics.json','fixtures/codex/cli.jsonl','fixtures/qoder/stream.jsonl'):
        yield ROOT/'tests'/name


def main():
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


if __name__ == '__main__':
    main()

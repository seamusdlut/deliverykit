"""Resolve DeliveryKit files independently of the business working directory."""
import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAINTENANCE_SCRIPTS = ('__init__.py', 'package.py', 'update_upstream.py')
TEST_DATA_DIRS = ('fixtures', 'eval')


def kit_file(path, root=ROOT):
    path = path.resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f'不是 KIT 内的文件：{path}')
    return path


def resolve_link(source, link, root=ROOT):
    target = Path(link.partition('#')[0])
    if target.is_absolute() or '://' in link:
        raise ValueError(f'需要相对链接：{link}')
    if source is None:
        return kit_file(root / target, root)
    source = kit_file(root / source, root)
    return kit_file(source.parent / target, root) if target.parts else source


def local_links(body):
    """Literal inline links in KIT rules, excluding examples and external URLs."""
    body = re.sub(r'^```.*?^```[ \t]*$', '', body, flags=re.M | re.S)
    # Consume standalone code spans without stripping code inside a link label.
    tokens = re.compile(r'`[^`\n]*`|\[([^\]\n]*)\]\(')
    for line in body.splitlines():
        for match in tokens.finditer(line):
            if match[1] is None:
                continue
            start = match.end()
            depth = 1
            for end in range(start, len(line)):
                if line[end] == '(':
                    depth += 1
                elif line[end] == ')':
                    depth -= 1
                    if not depth:
                        link = line[start:end]
                        if link and not re.match(r'(?:[a-zA-Z][\w+.-]*:|//|#)', link):
                            yield match[1].replace('`', ''), link
                        break


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--from', dest='source', type=Path, help='引用链接的文档，绝对路径或 KIT 相对路径')
    parser.add_argument('--links', type=Path, help='列出文档内的本地文件链接')
    parser.add_argument('paths', nargs='*', help='相对文件路径，默认从 KIT 根目录解析')
    args = parser.parse_args()
    try:
        if args.links:
            if args.paths or args.source:
                parser.error('--links 单独使用')
            source = kit_file(ROOT / args.links)
            if source.suffix != '.md':
                parser.error('需要 Markdown 文档')
            rows = [dict(name=name, link=link, path=str(resolve_link(source, link)))
                    for name, link in local_links(source.read_text(encoding='utf-8'))]
            print(json.dumps(rows, ensure_ascii=False))
            return
        if not args.paths:
            parser.error('请提供相对文件路径')
        files = [resolve_link(args.source, link) for link in args.paths]
    except (OSError, RuntimeError, ValueError) as error:
        parser.error(str(error))
    for path in files:
        print(path)


if __name__ == '__main__':
    main()

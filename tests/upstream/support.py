import re

import upstream as u
from tests.support import LOCK


def reference_names():
    return {'方法':set(u.load(LOCK)['methods']),
            '原则':{name for row in u.principles().values() for name in row[:2]},
            '原生技能':set(u.NATIVE), '指南':set(u.guide_sections())}


def reading_references(body, names):
    """Validate typed reading instructions in prose, skipping Markdown code examples."""
    references = []
    registered = set().union(*names.values())
    # Match code spans first, so a quoted instruction cannot satisfy a route assertion.
    tokens = re.compile(r'(?P<ticks>`+).*?(?P=ticks)'
                        r'|读(?P<kind>'+'|'.join(names)+r')(?=\s|[a-zA-Z`])'
                        r'|(?P<verb>读|用)\s+(?P<quote>`?)(?P<name>[a-z][a-z0-9-]*)(?P=quote)(?=[\s，。、]|$)')
    item = re.compile(r'\s*`([^`\n]+)`')
    joins = ('和','、','与','及','或')
    separator = re.compile(r'\s*['+''.join(joins)+r'](?=\s*(?:`(?!-|HEAD`)|[a-z]))')
    fence = None
    lines = body.splitlines()
    for number,line in enumerate(lines,1):
        if fence:
            closing = line.strip()
            if closing.startswith(fence) and not closing.strip(fence[0]):
                fence = None
            continue
        if opening := re.match(r'\s*(`{3,}|~{3,})',line):
            fence = opening[1]
            continue

        def error(reason):
            raise ValueError(f'line {number}: {reason}: {line}')

        for start in tokens.finditer(line):
            if start['ticks']:
                continue
            if start['verb']:
                name = start['name']
                if start['verb']=='读' and name in registered:
                    error('missing reading type')
                if (start['verb']=='用' and not start['quote'] and name in names['方法']
                        and not line[start.end():].lstrip().startswith('命令')):
                    error('expected 读方法')
                continue
            kind, pos = start['kind'], start.end()
            negative = line[:start.start()].endswith(('不','无需','禁止','不必','不得'))
            text, following = line, number
            while True:
                match = item.match(text,pos)
                if not match:
                    error(f'expected backticks after 读{kind}')
                if match[1] not in names[kind]:
                    error(f'unknown {kind} {match[1]}')
                if not negative:
                    references.append((kind,match[1]))
                if following<len(lines) and text[match.end():].strip() in joins:
                    text += '\n'+lines[following]
                    following += 1
                more = separator.match(text,match.end())
                if not more:
                    break
                pos = more.end()
    return references

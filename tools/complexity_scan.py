"""Offline adapters. Only staged source copies and trusted tools enter the subprocess."""

from contextlib import contextmanager
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from xml.etree import ElementTree

from review_scope import env, require

RUFF = {'F821': '未定义名称', 'F823': '局部变量赋值前引用', 'B006': '可变默认值', 'B012': 'finally 中跳出'}
PMD = {
    'EqualsNull': '使用 equals(null)',
    'ReturnFromFinallyBlock': 'finally 中返回',
    'EmptyCatchBlock': '空异常处理',
}
RULES = (
    '<ruleset name="quality" xmlns="http://pmd.sourceforge.net/ruleset/2.0.0">'
    '<description>DeliveryKit</description>'
    + ''.join('<rule ref="category/java/errorprone.xml/' + name + '"/>' for name in PMD)
    + '</ruleset>'
)


def invoke(tool, cwd, *params):
    settings = dict(
        PATH=os.defpath,
        HOME=str(cwd),
        TMPDIR=str(cwd),
        LC_ALL='en_US.UTF-8',
        PYTHONNOUSERSITE='1',
        PYTHONDONTWRITEBYTECODE='1',
    )
    return subprocess.run(
        [tool, *params], cwd=cwd, env=settings, timeout=120, stdin=subprocess.DEVNULL, capture_output=True
    )


def versions(args, needed, cwd, gaps):
    tools, result = {}, {}
    for name in sorted(needed):
        value = getattr(args, name)
        try:
            require(value, 'missing')
            tool = Path(env.executable(name, None, {'tools': {name: value}}))
            require(
                Path.cwd() not in tool.resolve().parents and Path.cwd() not in tool.absolute().parents,
                'unsafe',
            )
            proc = invoke(tool, cwd, '--version')
            match = re.search(
                rb'(?im)^(?:(?:ruff|pmd|lizard)\s+)?(\d+\.\d+(?:\.\d+)?[^\s]*)',
                proc.stdout + b'\n' + proc.stderr,
            )
            require(proc.returncode == 0 and match, 'version')
            result[name] = match[1].decode()
            tools[name] = tool
        except (OSError, ValueError, subprocess.SubprocessError):
            gaps.add(('', name + ' 不可用，请检查 --' + name + ' 的仓库外可信绝对路径'))
    return tools, result


def measures(tool, cwd, files, records):
    for i in range(0, len(files), 200):
        proc = invoke(tool, cwd, '--csv', '--no-gitignore', *files[i : i + 200])
        require(proc.returncode == 0, 'lizard')
        for row in csv.reader(io.StringIO(proc.stdout.decode()), strict=True):
            require(len(row) == 11, 'csv')
            data = records[Path(row[6]).name]
            start, end = int(row[9]), int(row[10])
            require(0 < start <= end and row[7] and row[8], 'range')
            data['functions'].append(
                dict(
                    name=row[7],
                    signature=hashlib.sha256(row[8].encode()).hexdigest(),
                    line=start,
                    end=end,
                    CC=int(row[1]),
                    NLOC=int(row[0]),
                    PARAM=int(row[3]),
                )
            )
    for data in records.values():
        unique = {tuple(f.items()):f for f in data['functions']}
        data['functions'] = list(unique.values())
        data['functions'].sort(
            key=lambda f: (f['line'], f['end'], f['signature'], f['CC'], f['NLOC'], f['PARAM'])
        )


def diagnostics(tool, cwd, folder, records, language, args, gaps):
    if language == 'python':
        proc = invoke(
            tool,
            cwd,
            'check',
            '--isolated',
            '--no-cache',
            '--target-version',
            args.python_version,
            '--select',
            ','.join(RUFF),
            '--output-format',
            'json',
            folder,
        )
        require(proc.returncode in (0, 1), 'ruff')
        hits = json.loads(proc.stdout)
        require(isinstance(hits, list) and (hits or not proc.returncode), 'ruff')
        for hit in hits:
            data = records[Path(hit['filename']).name]
            line, col = (int(hit['location'][k]) for k in ('row', 'column'))
            if hit['code'] not in RUFF:
                gaps.add((data['path'], 'Ruff 解析异常，请核对语法和 Python 版本'))
            else:
                data['diagnostics'].add((hit['code'], line, col, hit.get('message','')))
    else:
        java_diagnostics(tool, cwd, folder, records, args.java_version, gaps)


def java_diagnostics(tool, cwd, folder, records, version, gaps):
    proc = invoke(
        tool,
        cwd,
        'check',
        '--no-cache',
        '-R',
        cwd / 'rules.xml',
        '--use-version',
        'java-' + version,
        '-f',
        'json',
        '-d',
        folder,
    )
    require(proc.returncode in (0, 4, 5), 'pmd')
    report = json.loads(proc.stdout)
    for error in report['processingErrors']:
        gaps.add((records[Path(error['filename']).name]['path'], 'PMD 解析异常，请核对 Java 版本'))
    for file in report['files']:
        for hit in file['violations']:
            require(hit['rule'] in PMD, 'unexpected rule')
            records[Path(file['filename']).name]['diagnostics'].add(
                (hit['rule'], int(hit['beginline']), int(hit['begincolumn']), hit.get('description',''))
            )
    require(
        not report['configurationErrors']
        and (proc.returncode != 5 or report['processingErrors'])
        and (proc.returncode != 4 or report['files']),
        'pmd',
    )


def duplicates(tool, cwd, folder, records, language):
    proc = invoke(
        tool,
        cwd,
        'cpd',
        '--minimum-tokens',
        '100',
        '--language',
        language,
        '--format',
        'xml',
        '--dir',
        folder,
    )
    require(proc.returncode in (0, 4), 'cpd')
    root = ElementTree.fromstring(proc.stdout)
    require(
        {Path(f.attrib['path']).name for f in root.findall('{*}file')} == set(records)
        and not root.findall('{*}error'),
        'cpd',
    )
    groups = []
    for group in root.findall('{*}duplication'):
        members = sorted(
            (records[Path(f.attrib['path']).name]['path'], int(f.attrib['line']))
            for f in group.findall('{*}file')
        )
        require(len(members) >= 2, 'cpd')
        groups.append((int(group.attrib['tokens']), members))
    require(groups or not proc.returncode, 'cpd')
    return groups


def inputs(args, pairs):
    batches = {}
    for name, pair in pairs.items():
        lang = 'python' if name.endswith('.py') else 'java'
        for side, content in enumerate(pair):
            if content is not None:
                batches.setdefault((side, lang), []).append(name)
    needed = {'lizard'} if batches else set()
    for _, lang in batches:
        needed.add('ruff' if lang == 'python' else 'pmd')
    if batches and args.duplicates:
        needed.add('pmd')
    return batches, needed


def stage_sources(folder, names, pairs, side, results):
    folder.mkdir()
    records = {}
    for i, name in enumerate(names):
        # Keep repository paths out of command arguments and tool logs.
        file = folder / ('Input%d' % i + Path(name).suffix)
        file.write_bytes(pairs[name][side])
        records[file.name] = results[name, side] = dict(path=name, functions=[], diagnostics=set())
    return records


@contextmanager
def isolated_directory():
    # gettempdir() writes a probe before returning. Validate before any write.
    tmpbase = Path(os.environ.get('TMPDIR') or '/tmp').resolve()
    require(not tmpbase.is_relative_to(Path.cwd()), '临时目录必须在仓库外')
    with tempfile.TemporaryDirectory(prefix='deliverykit-quality-', dir=str(tmpbase)) as tmp:
        cwd = Path(tmp).resolve()
        require(Path.cwd() not in cwd.parents, '临时目录必须在仓库外')
        yield cwd


def scan(args, pairs, gaps):
    results, groups = {}, []
    batches, needed = inputs(args, pairs)
    if not batches:
        return {}, [], {}
    with isolated_directory() as cwd:
        tools, versions_used = versions(args, needed, cwd, gaps)
        (cwd / 'rules.xml').write_text(RULES, encoding='utf8')
        for (side, lang), names in batches.items():
            folder = cwd / (lang + str(side))
            records = stage_sources(folder, names, pairs, side, results)
            files = [folder / name for name in records]
            lint = 'ruff' if lang == 'python' else 'pmd'
            for task in ['lizard', lint] + (['cpd'] if args.duplicates else []):
                tool = tools.get('pmd' if task == 'cpd' else task)
                if not tool:
                    for data in records.values():
                        data.setdefault('failed', []).append(task)
                    continue
                try:
                    if task == 'lizard':
                        measures(tool, cwd, files, records)
                    elif task == 'cpd':
                        groups.extend(duplicates(tool, cwd, folder, records, lang))
                    else:
                        diagnostics(tool, cwd, folder, records, lang, args, gaps)
                except (
                    ValueError,
                    TypeError,
                    KeyError,
                    IndexError,
                    AttributeError,
                    OSError,
                    csv.Error,
                    ElementTree.ParseError,
                    subprocess.SubprocessError,
                ):
                    for data in records.values():
                        data.setdefault('failed', []).append(task)
                    gaps.add(('', lang + ' ' + task + ' 执行或解析失败，请核对版本和输入'))
    return results, sorted(groups), versions_used

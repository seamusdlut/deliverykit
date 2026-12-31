"""Preview literal coverage settings without evaluating builds, plugins or environment variables."""

import configparser
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
from xml.etree import ElementTree as XML

from lib.complexity.options import MINIMUMS, REPORTS, path, percentage
from lib.complexity.scope import blobs, select_paths, tree, working_file
from lib.validation import require
from lib.git_ops import git

PYTHON = ('.coveragerc', '.coveragerc.toml', 'setup.cfg', 'tox.ini', 'pyproject.toml')
JAVA = ('pom.xml', 'build.gradle', 'build.gradle.kts')
MAX_CONFIG = 1024 * 1024


def literal(base, value):
    require(isinstance(value, str) and value.strip() and not re.search(r'[$*?\[\]\\~\x00-\x1f]', value),
            '动态或无效路径，请手动绑定报告和源根')
    return path(str(base / value.strip()), True)


def percent(value, ratio=False):
    text = str(value).strip()
    if not re.fullmatch(r'[0-9]{1,3}(?:\.[0-9]+)?%?', text):
        return None
    if len(text) > 24:
        return None
    n = Decimal(text.rstrip('%')) * (100 if ratio and not text.endswith('%') else 1)
    return int(n) if 0 <= n <= 100 and n == int(n) else None


def exclusions(base, patterns, spec, java=False):
    for pattern in patterns:
        # Only whole literal subtrees and exact Python files map to path prefixes.
        if isinstance(pattern, str) and re.fullmatch(r'[^*?$\[\]]+/(?:\*\*|\*)', pattern):
            if java and not pattern.endswith('/**'):
                spec['notes'].append('部分排除规则需手动核对')
                continue
            folder = literal(base, pattern.rsplit('/', 1)[0])
            require(folder != str(base), '排除范围覆盖整个源根')
            spec['exclude'].append(folder)
        elif not java and isinstance(pattern, str) and pattern.endswith('.py') and not re.search(r'[*?$\[]', pattern):
            spec['exclude'].append(literal(base, pattern))
        else:
            spec['notes'].append('部分排除规则需手动核对')


def python_settings(name, raw):
    if name.endswith('.toml'):
        try:
            import tomllib
        except ImportError:
            raise RuntimeError('首次导入 TOML 请用 Python 3.11+')
        tool = tomllib.loads(raw.decode('utf8')).get('tool', {})
        require(isinstance(tool, dict), '无效 TOML')
        return tool.get('coverage')
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(raw.decode('utf8'))
    prefix = '' if name.endswith('.coveragerc') else 'coverage:'
    return {k: dict(parser[prefix + k]) for k in ('run', 'report', 'json') if prefix + k in parser}


def values(value):
    if isinstance(value, str):
        return [s.strip() for s in re.split('[,\n]', value) if s.strip()]
    require(isinstance(value, list) and all(isinstance(s, str) for s in value), '无效路径列表')
    return value


def python_binding(name, raw, spec):
    config = python_settings(name, raw)
    if config is None or config == {}:
        return None
    require(isinstance(config, dict), '无效 coverage.py 配置')
    run, report, output = (config.get(k, {}) for k in ('run', 'report', 'json'))
    require(all(isinstance(s, dict) for s in (run, report, output)), '无效 coverage.py 分组')
    base = Path(name).parent
    for source in values(run.get('source', [])) + values(run.get('source_dirs', [])):
        folder = literal(base, source)
        select_paths([folder], True)
        require(Path(folder).is_dir(), 'source 不是已有目录，请手动绑定源根')
        spec['include'].append(folder)
    for section in (run, report):
        exclusions(base, values(section.get('omit', [])), spec)
    if run.get('source_pkgs') or run.get('include') or report.get('include'):
        spec['notes'].append('包名或 include 需手动核对')
    if 'fail_under' in report:
        limit = percent(report['fail_under'])
        if limit is not None and str(run.get('branch', False)).lower() in ('false', 'off', '0', 'no'):
            spec['limits']['min_line'] = limit
            spec['notes'].append('fail_under 仅用于未采集分支的存量行指标')
        else:
            spec['notes'].append(f'fail_under {limit if limit is not None else "非整数或动态值"} 沿用原项目检查')
    return literal(base, output.get('output', 'coverage.json')), str(base)


def check_limits(configs, spec):
    # Check scope at both levels. Leave Maven's rule merging to the project.
    rules = [node for config in configs for node in config.findall('rules')]
    if not rules:
        return
    if len(rules) != 1 or any(config.find(k) is not None for config in configs for k in ('includes', 'excludes')):
        spec['notes'].append('多层规则或过滤阈值沿用项目检查')
        return
    if any(config.findtext('skip', 'false').strip().lower() != 'false' for config in configs):
        spec['notes'].append('check 可能跳过，阈值沿用项目检查')
        return
    for rule in rules[0].findall('rule'):
        if (rule.findtext('element', 'BUNDLE').strip() != 'BUNDLE'
                or any(rule.find(k) is not None for k in ('includes', 'excludes'))):
            spec['notes'].append('分组或过滤阈值沿用项目检查')
            continue
        for limit in rule.findall('limits/limit'):
            counter = limit.findtext('counter', 'INSTRUCTION').strip()
            key = {'LINE': 'min_line', 'BRANCH': 'min_branch'}.get(counter)
            minimum = percent(limit.findtext('minimum', ''), ratio=True)
            if key and minimum is not None and limit.findtext('value', 'COVEREDRATIO').strip() == 'COVEREDRATIO':
                spec['limits'][key] = max(minimum, spec['limits'].get(key, 0))
            else:
                label = counter if counter in ('LINE', 'BRANCH', 'INSTRUCTION', 'CLASS', 'METHOD', 'COMPLEXITY') else '其他'
                spec['notes'].append(label + ' 非等价规则沿用项目检查')


def maven_binding(name, raw, spec):
    text = raw.decode('utf8')
    require('\0' not in text and '<!ENTITY' not in text and '<!DOCTYPE' not in text, '不支持外部声明')
    pom = XML.fromstring(text)
    for node in pom.iter():
        node.tag = node.tag.split('}')[-1]
    plugins = [p for p in pom.findall('build/plugins/plugin')
               if p.findtext('artifactId', '').strip() == 'jacoco-maven-plugin'
               and p.findtext('groupId', '').strip() == 'org.jacoco']
    if not plugins:
        return None
    require(len(plugins) == 1, '多个 JaCoCo 插件，请手动绑定')
    base = Path(name).parent
    build = pom.findtext('build/directory', 'target').strip()
    root = literal(base, pom.findtext('build/sourceDirectory', 'src/main/java'))
    plugin = plugins[0]
    configs = plugin.findall('configuration')
    executions = [(e, {g.text.strip() for g in e.findall('goals/goal') if g.text})
                  for e in plugin.findall('executions/execution')]
    reports = [e for e, goals in executions if 'report' in goals]
    require(len(reports) <= 1, '多个 JaCoCo 报告，请手动绑定')
    if reports:
        configs += reports[0].findall('configuration')
    output = pom.findtext('reporting/outputDirectory', build + '/site').strip() + '/jacoco'
    for config in configs:
        output = config.findtext('outputDirectory', output)
        exclusions(Path(root), [e.text for e in config.findall('excludes/exclude')], spec, java=True)
        if config.find('includes') is not None:
            spec['notes'].append('includes 需手动核对')
    for execution, goals in executions:
        if 'check' in goals:
            check_limits(plugin.findall('configuration') + execution.findall('configuration'), spec)
    spec['notes'].append('仅当前 POM 字面值，继承和 profile 请核对')
    folder = literal(base, output.replace('${project.build.directory}', build))
    return str(Path(folder) / 'jacoco.xml'), root


def gradle_binding(name, spec):
    base = Path(name).parent
    report = str(base / 'build/reports/jacoco/test/jacocoTestReport.xml')
    select_paths([report], True)
    if not Path(report).is_file():
        return None
    spec['notes'].append('Gradle 常规路径，未执行脚本，阈值沿用原项目检查')
    return report, str(base / 'src/main/java')


def discover(name):
    select_paths([name], True)
    raw = working_file(name, MAX_CONFIG)
    if raw is None:
        return None
    require(len(raw) <= MAX_CONFIG, '覆盖率配置超过 1 MiB')
    spec = dict(path=name, sha256=hashlib.sha256(raw).hexdigest(), include=[], exclude=[], limits={}, notes=[])
    try:
        if Path(name).name in PYTHON:
            binding = python_binding(name, raw, spec)
        elif Path(name).name == 'pom.xml':
            binding = maven_binding(name, raw, spec)
        else:
            binding = gradle_binding(name, spec)
    except (configparser.Error, XML.ParseError, RecursionError, ValueError) as error:
        raise ValueError('无法安全导入 ' + name + '，请检查格式和字面路径，或手动绑定报告与源根') from error
    if not binding:
        return None
    select_paths(binding, True)
    require(not Path(binding[0]).is_dir(), '报告路径不能是目录')
    spec['notes'] = sorted(set(spec['notes']))
    return binding, spec


def preview(key, data, prefs):
    spec = data['coverage_imports'][key]
    root = data[REPORTS[key]]
    print('配置', json.dumps(spec['path'], ensure_ascii=False), '报告', json.dumps(data[key], ensure_ascii=False),
          '源根', json.dumps(root, ensure_ascii=False))
    print('覆盖率范围', json.dumps(spec['include'] or [root], ensure_ascii=False),
          '排除', json.dumps(spec['exclude'], ensure_ascii=False))
    for field, default in MINIMUMS.items():
        value = data.get(field, prefs.get(field, default))
        origin = '项目设置' if field in data else '本机' if field in prefs else '内置'
        if field in spec['limits']:
            floor = spec['limits'][field]
            value = max(floor, data.get(field, prefs.get(field, floor)))
            origin = f'配置下限 {floor}%' + ('，个人收紧' if value > floor else '')
        print(field, str(value) + '%', origin)
    for note in spec['notes']:
        print(note)


def import_settings(source, data, prefs):
    if source:
        source = path(source)
        require(Path(source).name in PYTHON + JAVA, '请指定支持的覆盖率配置文件')
    found = False
    for key, names in [('coverage_json', PYTHON), ('jacoco', JAVA)]:
        for name in names:
            if source and Path(source).name != name:
                continue
            result = discover(source or name)
            if not result:
                continue
            (report, root), spec = result
            found = True
            data[key], data[REPORTS[key]] = report, root
            data.setdefault('coverage_imports', {})[key] = spec
            preview(key, data, prefs)
            break
    require(found, '未找到可复用配置，Gradle 需已有常规 XML。请指定配置文件或手动绑定报告和源根')


def validate_imports(data):
    imports = data.get('coverage_imports', {})
    require(isinstance(imports, dict) and imports.keys() <= REPORTS.keys() & data.keys(), '无效报告导入')
    for key, spec in imports.items():
        require(isinstance(spec, dict) and set(spec) == {'path','sha256','include','exclude','limits','notes'}
                and isinstance(spec['sha256'], str) and re.fullmatch('[a-f0-9]{64}', spec['sha256'])
                and isinstance(spec['limits'], dict) and spec['limits'].keys() <= {'min_line','min_branch'}
                and isinstance(spec['notes'], list) and all(isinstance(v, str) for v in spec['notes']), '无效导入配置')
        require(Path(path(spec['path'])).name in (PYTHON if key == 'coverage_json' else JAVA), '无效配置来源')
        for group in ('include', 'exclude'):
            require(isinstance(spec[group], list), '无效覆盖范围')
            for value in spec[group]:
                path(value, True)
        for value in spec['limits'].values():
            percentage(value)


def current(spec, meta):
    name = spec['path']
    try:
        if meta['mode'] in ('worktree', 'edit'):
            raw = working_file(name, MAX_CONFIG)
        else:
            mode, oid = tree(meta['head'], [name]).get(name, (None, None))
            if mode not in ('100644', '100755') or int(git('cat-file', '-s', oid)) > MAX_CONFIG:
                return False
            raw = blobs({oid})[oid]
        return bool(raw and hashlib.sha256(raw).hexdigest() == spec['sha256'])
    except (ValueError, OSError):
        return False

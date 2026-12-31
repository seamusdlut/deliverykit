"""Opt-in, per-checkout profiles. Never pass a repository config to a tool."""

import hashlib
import json
from pathlib import Path
import re
from xml.etree import ElementTree as ET

from lib.complexity.scan import PMD
from lib.complexity.scope import select_paths, working_file, tree, blobs
from lib.validation import require, unique

METRICS = {'CC': 'maxCC', 'NLOC': 'maxNLOC', 'PARAM': 'maxParam'}
SELECTORS = ('select', 'extend-select', 'ignore', 'extend-ignore')
PER_FILE = ('per-file-ignores', 'extend-per-file-ignores')
CATEGORY = 'category/java/errorprone.xml'


def ruff_options(raw, name):
    try:
        import tomllib
    except ImportError:
        raise ValueError('首次导入 Ruff 配置请用 Python 3.11+，日常扫描仍支持 3.9')
    config = tomllib.loads(raw.decode())
    if Path(name).name == 'pyproject.toml':
        tool = config.get('tool')
        config = tool.get('ruff') if isinstance(tool, dict) else None
    require(isinstance(config, dict) and 'extend' not in config, '缺少 Ruff 配置或包含外部继承')
    lint = config.get('lint', {})
    require(isinstance(lint, dict), '无效 Ruff lint 配置')
    return {k: lint.get(k, config.get(k)) for k in SELECTORS + PER_FILE if k in lint or k in config}


def ruff_toml(options):
    # Project paths are used only as literal TOML keys for Ruff glob matching.
    def selectors(values):
        require(isinstance(values, list) and all(isinstance(s, str) and re.fullmatch('[A-Z]+[0-9]*', s)
                                                 for s in values), '无效 Ruff 规则选择器')
        return json.dumps(values)

    require(isinstance(options, dict) and options.keys() <= set(SELECTORS + PER_FILE), '无效 Ruff 配置')
    lines = ['[lint]']
    for key in SELECTORS:
        if key in options:
            lines.append(key + ' = ' + selectors(options[key]))
    for key in PER_FILE:
        patterns = options.get(key, {})
        require(isinstance(patterns, dict), '无效 Ruff 文件规则')
        lines.append('[lint.' + key + ']')
        for pattern, values in patterns.items():
            lines.append(json.dumps(pattern, ensure_ascii=False) + ' = ' + selectors(values))
    return '\n'.join(lines) + '\n'


def pmd_options(raw):
    text = raw.decode('utf8')
    require('\0' not in text and '<!' not in text.replace('<!--', ''), '请移除 XML 实体或外部声明')
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        raise ValueError('无效 PMD XML')
    require(root.tag.split('}')[-1] == 'ruleset', '需要 PMD ruleset')
    selected = set()
    for node in root:
        tag = node.tag.split('}')[-1]
        if tag == 'description':
            continue
        ref = node.get('ref', '')
        require(tag == 'rule' and set(node.attrib) == {'ref'}, '不支持自定义 PMD 规则或过滤器')
        if ref == CATEGORY:
            excluded = set()
            for child in node:
                require(child.tag.split('}')[-1] == 'exclude' and child.get('name'), '不支持 PMD 规则参数')
                excluded.add(child.get('name'))
            selected.update(PMD.keys() - excluded)
        else:
            require(not len(node) and ref in {CATEGORY + '/' + k for k in PMD}, '仅支持内置 PMD Error Prone 规则')
            selected.add(ref.split('/')[-1])
    require(selected, '没有适用的 PMD 规则')
    return sorted(selected)


def import_rules(tool, name):
    require(select_paths([name], True), '需要配置文件相对路径')
    require(name.endswith('.toml' if tool == 'ruff' else '.xml'), '请指定 TOML 或 XML 规则文件')
    name = str(Path(name))
    require(tool != 'ruff' or name in ('pyproject.toml', 'ruff.toml', '.ruff.toml'),
            '请指定仓库根目录 pyproject.toml、ruff.toml 或 .ruff.toml')
    raw = working_file(name)
    require(raw and len(raw) <= 1024 * 1024, '配置文件不存在或超过 1 MiB')
    options = ruff_options(raw, name) if tool == 'ruff' else pmd_options(raw)
    return dict(path=name, sha256=hashlib.sha256(raw).hexdigest(), options=options)


def check_rules(profiles, meta):
    for spec in profiles.values():
        name = spec['path']
        if meta['mode'] == 'worktree':
            raw = working_file(name)
        else:
            mode, oid = tree(meta['head'], [name]).get(name, (None, None))
            raw = blobs({oid})[oid] if mode in ('100644', '100755') else None
        require(raw and hashlib.sha256(raw).hexdigest() == spec['sha256'],
                '项目规则文件已变化或缺失，请核对当前版本并重新导入')


def validate_rules(profiles):
    require(isinstance(profiles, dict) and profiles.keys() <= {'ruff', 'pmd'}, '无效项目规则')
    for tool, spec in profiles.items():
        require(isinstance(spec, dict) and isinstance(spec.get('path'), str)
                and select_paths([spec['path']], False) and isinstance(spec.get('sha256'), str)
                and 'options' in spec, '无效项目规则来源')
        if tool == 'ruff':
            ruff_toml(spec['options'])
        else:
            rules = spec['options']
            require(isinstance(rules, list) and rules and all(isinstance(k, str) and k in PMD for k in rules),
                    '无效 PMD 规则')


def validate_profile(data):
    from lib.complexity import options as extra
    require(isinstance(data, dict) and data.get('root') == str(Path.cwd()), 'root 必须为当前仓库规范绝对路径')
    require(data.keys() <= {'root', 'paths', 'exclude', 'profiles', 'auto', 'coverage_imports', *METRICS.values(), *extra.FIELDS}, '未知项目配置字段')
    from lib.complexity.imports import validate_imports
    extra.validate(data)
    validate_imports(data)
    require(type(data.get('auto', False)) is bool, '项目 auto 需要布尔值')
    for key in METRICS.values():
        if key in data:
            require(type(data[key]) is int and data[key] > 0, key + ' 请使用正整数')
    for key in ('paths', 'exclude'):
        if key in data:
            values = data[key]
            require(isinstance(values, list) and values and all(isinstance(p, str) for p in values)
                    and select_paths(values, False), key + ' 请使用非空仓库相对路径列表')
    validate_rules(data.get('profiles', {}))
    return data


def load(path):
    if not path.exists():
        return {'root': str(Path.cwd())}
    require(path.is_file(), '需要普通项目配置文件')
    return validate_profile(json.loads(path.read_text(encoding='utf8'), object_pairs_hook=unique))

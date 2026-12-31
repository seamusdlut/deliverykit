"""Explicit installation of the tested tool versions outside target repositories."""

import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

import environment as env
from lib.complexity.scan import isolated_directory, versions
from lib.complexity.settings import configure, private_folder, TOOLS
from lib.validation import require

RELEASES = {'lizard': '1.26.2', 'ruff': '0.17.8', 'pmd': '7.23.0'}
PMD_SHA256 = 'd099c3b46e0cc6564d3dfeae02449b8e0f75ea2fb061f072273b39927204e1be'


def unpack_pmd(folder, version):
    name = f'pmd-dist-{version}-bin.zip'
    url = f'https://github.com/pmd/pmd/releases/download/pmd_releases%2F{version}/{name}'
    with tempfile.TemporaryFile(dir=folder) as archive:
        with urllib.request.urlopen(url, timeout=90) as response:
            shutil.copyfileobj(response, archive)
        archive.seek(0)
        require(hashlib.sha256(archive.read()).hexdigest() == PMD_SHA256, 'PMD 下载校验失败')
        with zipfile.ZipFile(archive) as release:
            release.extractall(folder)
    tool = folder / f'pmd-bin-{version}/bin/pmd'
    tool.chmod(0o755)
    return tool


def provision(folder, name, version):
    if name == 'pmd':
        return unpack_pmd(folder, version)
    settings = dict(PATH=os.defpath, HOME=str(folder), PIP_CONFIG_FILE=os.devnull, TMPDIR=str(folder))
    subprocess.run([sys.executable, '-I', '-m', 'venv', folder], cwd=folder, env=settings, check=True)
    subprocess.run([folder / 'bin/python', '-I', '-m', 'pip', 'install', '--disable-pip-version-check',
                    '--no-cache-dir', f'{name}=={version}'], cwd=folder, env=settings, check=True)
    return folder / 'bin' / name


def probe(name, path):
    with isolated_directory() as cwd:
        _, detected = versions(argparse.Namespace(**{name: path}), [name], cwd, set())
    return detected.get(name)


def reusable(found, version, upgrade):
    if not found or not upgrade or found == version:
        return bool(found)
    # Avoid downgrading an existing stable release.
    return bool(re.fullmatch(r'\d+\.\d+\.\d+', found)
                and tuple(map(int, found.split('.'))) > tuple(map(int, version.split('.'))))


def install(argv):
    parser = argparse.ArgumentParser(description='安装或升级至 KIT 验证版本，复用已配置工具', allow_abbrev=False)
    parser.add_argument('names', nargs='+', choices=TOOLS)
    parser.add_argument('--upgrade', action='store_true', help='切换到 KIT 验证版本，保留原工具')
    parser.add_argument('--write', action='store_true', help='允许联网安装和保存路径')
    args = parser.parse_args(argv)
    require(args.write, '请明确授权 --write 联网安装和保存工具路径')
    require(not env.ROOT.is_relative_to(Path.cwd()), '请使用目标仓库外的 KIT')
    require(not env.CONFIG.is_symlink(), '本机配置不能是链接')
    root = private_folder('tools')
    settings = env.config().get('complexity', {})
    changes = []
    created = []
    try:
        for name in dict.fromkeys(args.names):
            version = RELEASES[name]
            current = settings.get(name)
            found = probe(name, current) if current else None
            if reusable(found, version, args.upgrade):
                print('复用', name, found)
                continue
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            folder = Path(tempfile.mkdtemp(prefix=f'{name}-{version}-', dir=root))
            created.append(folder)
            tool = provision(folder, name, version)
            require(probe(name, tool) == version, name + ' 版本检查失败，请核对运行环境')
            changes.extend(['--' + name, str(tool)])
        if changes:
            configure([*changes, '--write'])
    except BaseException:
        for folder in created:
            shutil.rmtree(folder, ignore_errors=True)
        raise

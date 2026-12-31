from datetime import timedelta
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import call, patch
import environment as env
import bootstrap
import install
import upstream as u
from lib.observation import session_events as events
from tests.support import KitCase, ROOT, UP, OBS, NOW, cli, message


class InstallationHostsTests(KitCase):
    def test_offline_upgrade_checks_every_local_source(self):
        with patch.object(sys, 'argv', ['bootstrap.py', 'upgrade', '--offline']), \
                patch.object(bootstrap.env, 'exclusive'), \
                patch.object(bootstrap, 'sync') as sync, \
                patch('update_upstream.check') as check:
            self.assertEqual(bootstrap.main(), 0)
        sync.assert_called_once_with(True, False)
        self.assertEqual(check.call_args_list, [call(repo, False) for repo in env.ORIGINS])

    def test_14_paths(self):
        spec = self.project/'local.json'
        spec.write_text('{"hosts":["unexpected"]}')
        with self.assertRaises(ValueError):
            env.config(spec)
        self.assertEqual(env.config(ROOT/'deliverykit.example.json')['hosts'],['shared'])
        for repo in env.ORIGINS:
            real = env.locate(repo)
            override = {'upstreams':{repo:str(real)}}
            self.assertEqual(env.locate(repo,self.project,override),real)
            self.assertEqual(env.locate(repo,self.project,{}),self.project/'.upstreams'/repo)
        with self.assertRaises(ValueError):
            env.locate('pstack',self.project,{'upstreams':{'pstack':str(env.locate('superpowers'))}})
        (self.project/'.upstreams').symlink_to(self.base)
        with self.assertRaises(ValueError):
            env.locate('pstack',self.project,{})

    def test_15_hosts(self):
        home = self.base/'home'
        self.assertEqual(len(install.folders(['shared','codex','qoder'],home)),2)
        for name in env.SKILLS:
            self.assertIn('disable-model-invocation: true',(ROOT/'skills'/name/'SKILL.md').read_text())
        for name in ('codex','qoder','generic'):
            self.assertTrue((ROOT/'adapters'/f'{name}.md').is_file())
        folder = home/'.qoder/skills'
        folder.mkdir(parents=True)
        conflict = folder/'automate-delivery'
        conflict.touch()
        with self.assertRaises(ValueError):
            install.manage('install',['shared','qoder'],home=home)
        self.assertFalse((home/'.agents/skills/delivery-mode').is_symlink())
        self.assertTrue(conflict.exists())

    def test_20_rename(self):
        home = self.base/'home'
        shared, qoder = install.folders(['shared','qoder'],home)
        for folder in (shared,qoder):
            folder.mkdir(parents=True)
        legacy = shared/'automate-me'
        legacy.symlink_to(ROOT/'skills/automate-me')
        native = qoder/'automate-me'
        target = self.base/'pstack/skills/automate-me'
        target.mkdir(parents=True)
        native.symlink_to(target)
        with patch.object(install,'record'):
            install.manage('install',['shared','qoder'],home=home)
            self.assertFalse(legacy.is_symlink())
            self.assertEqual(native.readlink(),target)
            for folder in (shared,qoder):
                self.assertIn('name: automate-delivery',(folder/'automate-delivery/SKILL.md').read_text())
            install.manage('remove',['shared','qoder'],home=home)
            self.assertEqual(native.readlink(),target)

    def test_16_activation(self):
        home = self.base/'home'
        folder = home/'.agents/skills'
        folder.mkdir(parents=True)
        dest = folder/'delivery-mode'
        dest.symlink_to(self.project/'skills/delivery-mode')
        (self.project/'skills/delivery-mode').mkdir(parents=True)
        with patch.object(install,'ROOT',self.project),patch.object(Path,'home',return_value=home):
            install.record(home)
            stamp = events.baseline(self.project)
            install.record(home)
            self.assertEqual(stamp,events.baseline(self.project))
            with patch.object(u,'snapshot',return_value='new'):
                with self.assertRaises(ValueError):
                    events.baseline(self.project)
            dest.unlink()
            with self.assertRaises(ValueError):
                events.baseline(self.project)

    def test_17_adapter(self):
        q = self.base/'q.jsonl'
        payload = (ROOT/'dev/tests/fixtures/qoder/stream.jsonl').read_text()
        head = dict(type='system',subtype='init',session_id='demo',cwd=str(self.project))
        q.write_text(json.dumps(head)+'\n'+payload)
        result = json.loads(cli(OBS,q,cwd=self.project).stdout)
        self.assertEqual(result['host'],'qoder')
        self.assertEqual(result['observed'],dict(inputs=1,write_attempts=1,write_ok=1))
        c = self.log(message())
        stats = events.signals([c,q],self.project,NOW-timedelta(days=3),NOW)
        self.assertEqual(stats['hosts'],{'codex':1,'qoder':1})
        self.assertTrue(stats['signals']['摘要优先']['repeated'])
        q.write_text(json.dumps(head)+'\n'+payload.replace('"demo"','"foreign"'))
        cli(OBS,q,cwd=self.project,fail=True)

    def test_18_sync_boundary(self):
        with patch.object(u,'tree',side_effect=subprocess.CalledProcessError(1,'git')), \
                patch.object(bootstrap,'fetch') as fetch:
            with self.assertRaises(ValueError):
                bootstrap.sync(offline=True)
            fetch.assert_not_called()
        with self.assertRaises(ValueError):
            bootstrap.fetch(self.project,'pstack',u.load()['sources']['pstack'])
        self.assertEqual(u.snapshot(),cli(UP,'snapshot').stdout.decode().strip())

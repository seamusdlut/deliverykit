import re
from unittest.mock import patch
import install
import upstream as u
from tests.support import KitCase, ROOT, UP, SIG, MODE, LOCK, cli


class InstallationEntriesTests(KitCase):
    def test_installed_paths(self):
        from scripts import package
        from paths import resolve_link
        shipped = set(package.sources())
        locator = ROOT/'tools/paths.py'
        self.assertIn(locator, shipped)
        folder = self.base/'技能 links'
        for name in ('delivery-mode', 'automate-delivery', *install.PSTACK):
            install.link('install', name, folder)
            entry = folder/name/'SKILL.md'
            self.assertIn(install.source(name)/'kit.py', shipped)
            self.assertIn('kit.py', entry.read_text())
            self.assertEqual(cli(entry.parent/'kit.py', cwd=self.project).stdout.decode(), str(ROOT)+'\n')
            for doc in install.source(name).rglob('*.md'):
                for link in re.findall(r'\]\(([^)]+)\)', doc.read_text()):
                    self.assertIn(resolve_link(doc, link), shipped)
        entry = folder/'automate-me/SKILL.md'
        result = cli(locator, '--from', entry, '../../skills/delivery-mode/gates.md#授权', '#本页',
                     cwd=self.project)
        self.assertEqual(result.stdout.decode().splitlines(), [str(MODE/'gates.md'), str(entry.resolve())])
        result = cli(locator, 'adapters/qoder.md', 'tools/upstream.py', cwd=self.project)
        self.assertEqual(result.stdout.decode().splitlines(), [str(ROOT/'adapters/qoder.md'), str(UP)])
        for args in [('missing.md',), ('/etc/hosts',), ('--from', self.project/'fake.md', 'rules.md'),
                     ('tools/upstream.py', '../deliverykit-missing')]:
            self.assertFalse(cli(locator, *args, cwd=self.project, fail=True).stdout)
        outside = self.base/'outside.md'
        outside.touch()
        (self.project/'escape.md').symlink_to(outside)
        for link in ('../outside.md', 'escape.md'):
            with self.assertRaises(ValueError):
                resolve_link(None, link, self.project)

    def test_12_entry(self):
        from paths import resolve_link
        for folder in [MODE,SIG.parent,*(install.source(n) for n in install.PSTACK)]:
            self.assertTrue((folder/'SKILL.md').read_text().startswith('---\nname: '+folder.name+'\n'))
            self.assertIn('allow_implicit_invocation: false',(folder/'agents/openai.yaml').read_text())
            for path in folder.rglob('*.md'):
                t=path.read_text()
                self.assertNotIn('/Users/',t)
                for link in re.findall(r'\]\(([^)]+)\)',t):
                    target = resolve_link(path,link)
                    anchor = link.partition('#')[2]
                    if anchor:
                        self.assertRegex(target.read_text(),r'(?m)^#{1,6} '+re.escape(anchor)+r'$',link)
        main={'investigate','design','prototype','implement','review','delivery'}
        entry=(MODE/'SKILL.md').read_text()
        self.assertEqual(set(re.findall(r'playbooks/([a-z-]+)\.md',entry)),main)
        self.assertEqual({p.stem for p in (MODE/'playbooks').glob('*.md')},
                         main|{'review-design','review-code','review-shortcuts','review-verification','review-deviation','verification-selection'})
        for name in ('review-design','review-code'):
            self.assertIn(name+'.md',(MODE/'playbooks/review.md').read_text())
        for name in ('delivery-mode','automate-delivery'):
            install.link('install',name,self.base)
            install.link('install',name,self.base)
            self.assertEqual((self.base/name).resolve(),ROOT/'skills'/name)
            install.link('remove',name,self.base)
            self.assertFalse((self.base/name).is_symlink())
            (self.base/name).symlink_to(self.base/'missing')
            for action in ('install','remove'):
                with self.assertRaises(ValueError):
                    install.link(action,name,self.base)
        link=self.base/'upstream.py'
        link.symlink_to(UP)
        self.assertEqual(cli(link,'snapshot',cwd=self.base).stdout.decode().strip(),u.snapshot())

    def test_22_pstack_entries(self):
        home = self.base/'home'
        hosts = ['shared','qoder']
        for name in install.PSTACK:
            self.assertEqual(install.source(name),ROOT/'adapters'/name)
        path = home/'.qoder/skills/unslop'
        path.parent.mkdir(parents=True)
        path.touch()
        with self.assertRaises(ValueError):
            install.manage('install',hosts,install.PSTACK,home)
        self.assertFalse((home/'.agents/skills/automate-me').is_symlink())
        path.unlink()
        install.manage('install',hosts,install.PSTACK,home)
        with patch.object(install,'record'):
            install.manage('install',hosts,home=home)
            install.manage('remove',hosts,home=home)
        for folder in install.folders(hosts,home):
            for name in install.PSTACK:
                self.assertEqual(install.status(name,folder),'owned')
        install.manage('remove',hosts,install.PSTACK,home)
        self.assertFalse(path.is_symlink())
        if LOCK == u.LOCK:
            snapshot = u.snapshot()
            for name,path in u.NATIVE.items():
                raw = u.git('pstack','show',u.load()['sources']['pstack']['commit']+':'+path)
                self.assertEqual(cli(UP,'native',name,'--expect',snapshot).stdout,raw)
            cli(UP,'native','automate-me','--expect','changed',fail=True)
            cli(UP,'native','../other',fail=True)

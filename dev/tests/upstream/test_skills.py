from tests.upstream.support import reading_references, reference_names
import hashlib
import re
import subprocess
import upstream as u
from tests.support import KitCase, LOCK, MODE, ROOT, UP, cli


class UpstreamSkillsTests(KitCase):
    def test_05_methods(self):
        data = u.load(LOCK)
        u.verify(data)
        self.assertEqual(len(data['methods']),37)
        for name,item in data['methods'].items():
            repo = item['source']
            ref = data['sources'][repo]['commit']
            raw = u.git(repo,'show',ref+':'+item['path'])
            a,b = [item['selector'][k].encode() for k in ('start','end')]
            expected = raw[raw.index(a):None if b==b'EOF' else raw.index(b)]
            self.assertEqual(hashlib.sha256(expected).hexdigest(),item['sha256'])
            if LOCK == u.LOCK:
                self.assertEqual(cli(UP,'method',name).stdout,expected)
        with self.assertRaises(ValueError):
            u.select(b'xx',dict(version=1,start='x',end='EOF'))
        with self.assertRaises(ValueError):
            u.select(b'x',dict(version=1,start='x',end='y'))
        with self.assertRaises(ValueError):
            u.read('pstack',{},'../bad')
        with self.assertRaises(subprocess.CalledProcessError):
            u.tree('pstack','0'*40)

    def test_06_principles(self):
        data = u.load(LOCK)
        sha = data['sources']['pstack']['commit']
        files = u.tree('pstack',sha)
        self.assertEqual(data['principles'],u.principle_hash(files))
        for path,(alias,zh,signals,condition) in u.principles().items():
            self.assertTrue(zh and signals and condition)
            if LOCK == u.LOCK:
                self.assertEqual(cli(UP,'principle',alias).stdout,u.git('pstack','show',sha+':'+path))
        files['skills/principle-new/SKILL.md']='0'*40
        with self.assertRaises(ValueError):
            u.principle_hash(files)

    def test_comment_routing(self):
        cases = {'narration': ['reader'], 'call-order': ['structure'],
                 'implicit-constraint': ['types'], 'workaround': ['causes'],
                 'comment': []}
        for signal, expected in cases.items():
            with self.subTest(signal=signal):
                lines = cli(UP, 'route', '--signal', signal).stdout.decode().splitlines()
                self.assertEqual([line.split()[0] for line in lines], expected)

    def test_07_routing(self):
        self.assertFalse(cli(UP,'route','--signal','none').stdout)
        self.assertEqual(len(cli(UP,'route','--signal','retry','--signal','retry').stdout.splitlines()),1)
        result = cli(UP,'principle','premise')
        self.assertFalse(cli(UP,'principle','质疑前提','--seen',result.stderr.decode().strip()).stdout)
        self.assertTrue(cli(UP,'principle','premise','--seen','old').stdout)
        self.assertFalse(cli(UP,'principle','unknown',fail=True).stdout)
        cli(UP,'snapshot','--expect','stale',fail=True)

    def test_08_docs(self):
        for name in ['review','implement','design']:
            self.assertIn('../documentation.md',(MODE/'playbooks'/f'{name}.md').read_text())
        doc = (MODE/'documentation.md').read_text()
        for text in ('不得按代码重写需求','无写权限','失效条件'):
            self.assertIn(text,doc)

    def test_09_limits(self):
        proto=(MODE/'playbooks/prototype.md').read_text()
        for text in ['隔离目录','本地运行许可','只读不建','新授权','永不混入']:
            self.assertIn(text,proto)
        self.assertIn('不重置预算',(MODE/'SKILL.md').read_text())
        self.assertIn('不派第四轮',(MODE/'playbooks/review.md').read_text())
        self.assertIn('各需明确单独授权',(MODE/'gates.md').read_text())

    def test_19_fusion(self):
        data = u.load(LOCK)
        methods = data['methods']
        cases = [
            ('delivery-scope','multi-phase-plan','pstack','one change with its own evidence','perf boxes'),
            ('delivery-scope','task-reviewer','superpowers','Global constraints','Diff Under Review'),
            ('implement','no-comments','pstack','runtime, test, or CI lint','delete'),
            ('design','grilling','mattpocock-skills','**design tree**','Ask the whole frontier'),
            ('design','plan-scope','superpowers','## Task Right-Sizing','## Step Granularity'),
            ('design','writing-plans','superpowers','## Self-Review','fix them inline'),
            ('review-design','builder-check','superpowers','wrong guess','Dispatch a fresh'),
            ('review-code','code-quality','superpowers','**Architecture:**','## Calibration'),
            ('review-code','review-standards','mattpocock-skills','The repo overrides','Spawn both'),
            ('review-code','review-spec','mattpocock-skills','scope creep','Under 400'),
            ('review-deviation','plan-deviation','superpowers','issues with the plan itself','## Output Format'),
            ('review','interrogate','pstack','failure breaks the intent','Leave out anything'),
            ('prototype','prototype','pstack','5. Verify on the matching surface','**Reply:**'),
        ]
        for book,name,repo,include,exclude in cases:
            with self.subTest(method=name):
                item = methods[name]
                self.assertEqual(item['source'],repo)
                raw = u.git(repo,'show',data['sources'][repo]['commit']+':'+item['path'])
                excerpt = u.select(raw,item['selector']).decode()
                self.assertIn(include,excerpt)
                self.assertNotIn(exclude,excerpt)
                folder = MODE if book=='delivery-scope' else MODE/'playbooks'
                body = (folder/(book+'.md')).read_text()
                if name == 'plan-deviation':
                    self.assertIn('whether the deviation was intentional',excerpt)
                    self.assertNotIn('Acknowledge what was done well',excerpt)
                    self.assertEqual(item['path'],methods['code-quality']['path'])
                if name == 'interrogate':
                    for unsafe in ('run a prototype','rerunning its command','Drop the rest'):
                        self.assertNotIn(unsafe,excerpt)
                self.assertIn(('方法',name),reading_references(body,reference_names()))
        entry = (MODE/'SKILL.md').read_text()
        self.assertIn('生成实施计划或自查计划用 [设计]',entry)
        self.assertIn('独立审核（含既有计划）',entry)
        design = (MODE/'playbooks/design.md').read_text()
        self.assertLess(design.index('读方法 `plan-scope`'),design.index('读方法 `writing-plans`'))

    def test_65_documented_upstreams(self):
        data=u.load(LOCK)
        methods=data['methods']
        labels={'pstack':'pstack','superpowers':'Superpowers','mattpocock-skills':'Matt'}
        design=(ROOT/'dev/docs/design/design.md').read_text()
        routes=design.split('### 7.2 ')[1].split('\n\n同一个问题')[0]
        self.assertCountEqual(re.findall(r'^\| (\w+) ([a-z0-9-]+)',routes,re.M),
                              [(labels[m['source']],key) for key,m in methods.items()])
        self.assertIn(f"{len(methods)} 段上游方法引用",design)
        install_doc=(ROOT/'docs/guides/installation.md').read_text()
        fragments=[m for m in methods.values() if m['source']=='pstack']
        entries={m['path'].split('/')[1] for m in fragments}
        self.assertIn(f"{len(fragments)} 段 pstack 方法",install_doc)
        self.assertIn(f"{len(entries)} 个已融入",install_doc)
        self.assertCountEqual(re.findall(r'^\| `([a-z0-9-]+)` \| \*\*已融入\*\*',install_doc,re.M),entries)
        self.assertIn(data['sources']['pstack']['commit'],install_doc)

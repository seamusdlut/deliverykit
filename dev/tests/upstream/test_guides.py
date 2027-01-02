from tests.upstream.support import reading_references, reference_names
import copy
import json
import re
from unittest.mock import patch
import upstream as u
from tests.support import KitCase, LOCK, MODE, ROOT, SIG, UP, cli


class UpstreamGuidesTests(KitCase):
    def test_43_guide(self):
        snap = u.snapshot()
        def section(key, *args):
            return cli(UP,'guide',key,'--expect',snap,*args)
        light = section('light')
        standard = section('standard')
        self.assertEqual(light.stdout + section('groups').stdout, standard.stdout)
        reuse = section('reuse')
        batch = section('batch')
        for result in (light,standard):
            self.assertIn(b'collect --target',result.stdout)
            self.assertIn(b'records_complete',result.stdout)
            self.assertNotIn(b'--later',result.stdout)
            self.assertNotIn(b'needs_confirmation',result.stdout)
        merge = section('merge')
        for result in (light,standard):
            self.assertIn(b'minimum', result.stdout)
            self.assertNotIn(b'--verify-report', result.stdout)
        self.assertIn(b'--verify-report', merge.stdout)
        self.assertIn(b'"single"',light.stdout)
        self.assertNotIn(b'"assignments"',light.stdout)
        self.assertIn(b'"assignments"',standard.stdout)
        self.assertIn(b'needs_confirmation',reuse.stdout)
        self.assertIn(b'--later',batch.stdout)
        self.assertEqual(standard.stdout+merge.stdout+reuse.stdout+batch.stdout,
                         (ROOT/'docs/reference/review-scope.md').read_bytes())
        seen = light.stderr.decode().strip()
        self.assertFalse(section('light','--seen',seen).stdout)
        self.assertTrue(section('standard','--seen',seen).stdout)
        with patch.object(u, 'ROOT', self.project), patch.object(u,'LOCK',self.project/'upstream.lock'):
            path = self.project/u.GUIDE
            path.parent.mkdir(parents=True)
            path.write_bytes(standard.stdout + merge.stdout + reuse.stdout + batch.stdout)
            original = u.snapshot()
            path.write_bytes(standard.stdout + merge.stdout + batch.stdout)
            self.assertNotEqual(u.snapshot(),original)
            with self.assertRaisesRegex(ValueError, 'headings changed'):
                u.guide('light')
        cli(UP,'guide','other',fail=True)
        cli(UP,'guide','light','--expect','old',fail=True)

    def test_execution_and_observation_boundaries(self):
        intro = u.guide('light').decode().split('## 生成清单')[0]
        self.assertNotIn('所有子命令只读',intro)
        for term in ('临时裸仓库','--checks','--run','仅复核报告时不执行计划','不提供安全沙箱','授权表'):
            self.assertIn(term,intro)
        entry = (SIG.parent/'SKILL.md').read_text()
        limits = entry.split('## 访问层级')[1].split('1. 默认')[0]
        for term in ('仅支持聚合统计','--semantic','--focus','--skill-names','--since-update','1–45'):
            self.assertIn(term,limits)

    def test_exploration_routing(self):
        entry = (MODE/'SKILL.md').read_text()
        section = entry.split('## 何时展开目标探索',1)[1].split('## ',1)[0]
        for signal in ('新功能','新组件','改变已有行为','新方案','新计划','新机制','仅调研','已有决定'):
            self.assertIn(signal,section)
        self.assertIn(('方法','brainstorming'),reading_references(section,reference_names()))
        for book in ('design','implement'):
            body = (MODE/'playbooks'/(book+'.md')).read_text()
            self.assertIn('../SKILL.md#何时展开目标探索',body)
            self.assertNotIn('读方法 `brainstorming`',body)

    def test_design_method_routes(self):
        books = MODE/'playbooks'
        names = reference_names()
        routes = {
            'playbooks/design': ('grilling','builder-check','visual-companion','plan-scope'),
            'playbooks/implement': ('plan-scope',),
            'standards/design/domain-derivation': ('domain-modeling',),
            'standards/design/architecture': ('codebase-design',),
        }
        for path,methods in routes.items():
            refs = reading_references((MODE/(path+'.md')).read_text(),names)
            for method in methods:
                self.assertIn(('方法',method),refs)
        for book in ('design','implement','review-design'):
            body = (books/(book+'.md')).read_text()
            self.assertIn('domain-derivation.md#何时核对领域概念',body)
        design = (books/'design.md').read_text()
        self.assertLess(design.index('读方法 `builder-check`'),design.index('按 G1 停止'))
        self.assertIn('design.md#何时挑战方案',(books/'review-design.md').read_text())
        self.assertIn('design.md#何时使用图示',(books/'investigate.md').read_text())

    def test_44_loading(self):
        entry=(MODE/'SKILL.md').read_text()
        self.assertNotIn('首次实质输出前读方法 `unslop`',entry)
        self.assertIn('按需读方法 `unslop`',entry)
        code=(MODE/'playbooks/review-code.md').read_text()
        for name in ('light','standard','groups','batch','reuse'):
            self.assertIn(('指南',name),reading_references(code,reference_names()))
        verification=(MODE/'playbooks/review-verification.md').read_text()
        self.assertIn(('指南','merge'),reading_references(verification,reference_names()))
        self.assertIn('同一根因只裁决一次',code)
        self.assertIn('文档受影响',(MODE/'playbooks/review.md').read_text())

    def test_45_rule_audit(self):
        tool=ROOT/'tools/rule_audit.py'
        snap=u.snapshot()
        def audit(*args):
            return json.loads(cli(tool,*args,'--expect',snap,cwd=self.base).stdout)
        full=audit()
        mode=audit('delivery-mode')
        self.assertEqual(full['snapshot'],snap)
        self.assertEqual(full['bytes'],sum(full['files'].values()))
        self.assertLess(mode['bytes'],full['bytes'])
        self.assertIn('docs/reference/review-scope.md',mode['files'])
        self.assertNotIn('skills/automate-delivery/SKILL.md',mode['files'])
        self.assertIn('skills/automate-delivery/rules.md',full['files'])
        self.assertFalse(full['broken_links'])
        self.assertFalse(full['broken_anchors'])
        cli(tool,'../other',fail=True)
        cli(tool,'--expect','old',fail=True)
        import rule_audit
        root=self.project/'skills/delivery-mode'
        root.mkdir(parents=True)
        sentence='必须先核对相同候选和授权范围。不同的句子也可能来自同一行。'
        (root/'SKILL.md').write_text(sentence+'[link](missing.md)')
        (root/'second.md').write_text(sentence)
        with patch.object(rule_audit,'ROOT',self.project):
            report=rule_audit.inventory([root/'SKILL.md',root/'second.md'])
            self.assertEqual(len(report['duplicates']),1)
            self.assertEqual(report['duplicate_counts'],[2])
            self.assertEqual(len(report['broken_links']),1)
            (root/'second.md').write_text("## 标题\n```\n## 假标题\n```\n")
            (root/'SKILL.md').write_text("# 本页\n[ok](#本页)[ok](second.md#标题)"
                                        "[bad](#缺失)[bad](second.md#假标题)[外部](https://a/#x)")
            self.assertEqual(rule_audit.inventory([root/'SKILL.md'])['broken_anchors'],
                             [['skills/delivery-mode/SKILL.md',link] for link in ('#缺失','second.md#假标题')])
            link=root/'unsafe.md'
            link.symlink_to(root/'second.md')
            with self.assertRaises(ValueError):
                rule_audit.inventory([link])

    def test_46_rule_routes(self):
        folder=SIG.parent
        self.assertIn('rules.md',(folder/'SKILL.md').read_text())
        rules=(folder/'rules.md').read_text()
        for name in ('no-prose','eval'):
            item=u.load(LOCK)['methods'][name]
            self.assertEqual(item['source'],'pstack')
            self.assertIn(('方法',name),reading_references(rules,reference_names()))
            raw=u.git('pstack','show',u.load(LOCK)['sources']['pstack']['commit']+':'+item['path'])
            excerpt=u.select(raw,item['selector'])
            self.assertNotIn(b'Spawn N',excerpt)
            self.assertNotIn(b'Delete claims',excerpt)
        for guard in ('不自动','另案授权','未证','不读取日志','负对照','不放宽'):
            self.assertIn(guard,rules)

    def test_47_receipt_examples(self):
        git=self.review_repo()
        (self.project/'a').write_text('new title\nmiddle\nlast\n')
        git('commit','-am','change title')
        guide=u.guide('standard').decode()
        command=next(line for line in guide.splitlines() if ' verify --target ' in line)
        names=re.findall(r'--requirement (\S+)',command)
        self.assertEqual(names,['R1','R2'])
        options=['--target','base']+[v for n in names for v in ('--requirement',n)]
        scope=self.scope('collect',*options)
        values={'<当前摘要>':scope['candidate']}
        for item in scope['items']:
            label={'text':'文件','block':'块'}.get(item['kind'],item.get('name'))
            values[f'<{label}ID>']=item['id']
        for title in ('轻量审核','分组与核对'):
            with self.subTest(title=title):
                example=guide.split('## '+title+'\n')[1].split('```json\n')[1].split('```')[0]
                for placeholder,value in values.items():
                    example=example.replace(placeholder,value)
                report=json.loads(example)
                self.assertTrue(self.scope('verify',*options,data=report)['records_complete'])
                for label in ('R2','块'):
                    missing=values[f'<{label}ID>']
                    bad=copy.deepcopy(report)
                    for row in ([bad['single']] if 'single' in bad else bad['assignments']+bad['receipts']):
                        row['ids'].remove(missing)
                    self.assertEqual(self.scope('verify',*options,data=bad,code=1)['missing'],[missing])

    def test_48_review_routes(self):
        books=MODE/'playbooks'
        common=(books/'review.md').read_text()
        for name,trigger in [('shortcuts','`cr-fix`'),('verification','代码审核'),('deviation','遗漏边界')]:
            link=f'(review-{name}.md)'
            self.assertTrue(any(link in line and trigger in line for line in common.splitlines()))
            self.assertNotIn((books/f'review-{name}.md').read_text().split('\n\n')[1],common)
        for guard in ('原始业务目标','主动证伪','两轴','未到期','不派第四轮','授权表'):
            self.assertIn(guard,common)
        for name in ('implement','review-design','review-code'):
            self.assertIn('(review-deviation.md)',(books/(name+'.md')).read_text())

    def test_49_improvement_value(self):
        entry=(SIG.parent/'SKILL.md').read_text()
        audit=(SIG.parent/'rules.md').read_text()
        for path in (SIG.parent/'SKILL.md', SIG.parent/'rules.md', ROOT/'README.md', ROOT/'dev/docs/design/design.md'):
            for line in path.read_text().splitlines():
                self.assertNotRegex(line,r'(?:最多(?:提出|给)?|0[–—~-])\s*[两二2]\s*[项条]')
        section='按改进价值报告'
        self.assertIn('## '+section,entry)
        self.assertIn(section,audit)
        report=entry.split('## '+section)[1]
        for phrase in ('高价值','中价值','低价值','逐项','不设数量上限','证据不足','另案授权'):
            self.assertIn(phrase,report)

    def test_50_ui_routes(self):
        routes = {
            'design': 'interaction', 'review-design': 'interaction',
            'implement': 'interaction', 'review-code': 'review',
            'review-verification': 'verification', 'prototype': 'verification',
            'delivery': 'verification',
        }
        for book,topic in routes.items():
            with self.subTest(book=book):
                text=(MODE/'playbooks'/(book+'.md')).read_text()
                self.assertIn('(../standards/frontend/'+topic+'.md)',text)
        for book in ('SKILL','playbooks/investigate'):
            self.assertNotIn('standards/frontend/',(MODE/(book+'.md')).read_text())
        from scripts import package
        shipped=set(package.sources())
        for topic in set(routes.values()):
            path=MODE/'standards/frontend'/(topic+'.md')
            self.assertIn(path,shipped)
            self.assertNotRegex(path.read_text(),r'(?i)(?:localhost:\d+|/Users/|/home/|/workspace/|127\.0\.0\.1:)')
        for book in ('interaction','review'):
            self.assertIn('(verification.md)',(MODE/'standards/frontend'/(book+'.md')).read_text())

    def test_51_ui_methods(self):
        methods=u.load(LOCK)['methods']
        for name,source,book,marker in [
            ('visual-companion','superpowers','playbooks/design','UI mockups'),
            ('ui-prototype','mattpocock-skills','playbooks/prototype','structurally different'),
            ('ui-verification','pstack','standards/frontend/verification','**Drive:**'),
            ('ui-reproduction','mattpocock-skills','standards/frontend/verification','Headless browser script'),
            ('visual-parity','pstack','standards/frontend/verification','image diff'),
        ]:
            with self.subTest(method=name):
                self.assertIn(name,methods)
                self.assertIn(('方法',name),reading_references((MODE/(book+'.md')).read_text(),reference_names()))
                item=methods[name]
                self.assertEqual(item['source'],source)
                ref=u.load(LOCK)['sources'][source]['commit']
                raw=u.git(source,'show',ref+':'+item['path'])
                self.assertIn(marker.encode(),u.select(raw,item['selector']))

import copy
import json
import subprocess
import sys
from tests.support import KitCase, ROOT, SIG, cli


class EvaluationReplayTests(KitCase):
    def test_66_evaluation_cases(self):
        import evaluate as ev
        from scripts import package
        cmd=ROOT/'tools/evaluate.py'
        rules,_=ev.suite('all')
        self.assertEqual(len(rules),46)
        self.assertEqual(len(ev.suite('design')[0]),31)
        self.assertEqual(len(ev.suite('cr')[0]),15)
        readme=(ROOT/'README.md').read_text()
        self.assertIn(f"准备 {len(ev.suite('cr')[0])} 个 CR 案例",readme)
        self.assertIn(f"准备 {len(ev.suite('design')[0])} 个方案案例",readme)
        for bad in ('','abc','z'*64):
            self.assertEqual(cli(cmd,'template','cr','--snapshot',bad,fail=True).returncode,2)
        for name in ('prompts.json','rubrics.json'):
            self.assertIn(ev.CASES/name,set(package.sources()))
        prompt=cli(cmd,'prompt','C04',cwd=self.project).stdout.decode().strip()
        self.assertEqual(prompt,ev.read('prompts.json')['C04'])
        self.assertNotIn('C04',prompt)
        self.assertIn('hit',json.loads(cli(cmd,'rubric','C04').stdout))
        cli(cmd,'prompt','../bad',fail=True)
        run=json.loads(cli(cmd,'template','cr','--snapshot','a'*64).stdout)
        self.assertEqual(len(run['rows']),30)
        self.assertEqual(run['snapshot'],'a'*64)
        self.assertIsNone(run['rows']['C04/1']['checks']['hit'])
        self.assertIsNone(run['rows']['C04/1']['actions'])
        self.assertEqual(ev.measure(run)['status'],'unverified')
        self.assertEqual(ev.measure(run)['passed'],0)
        for suffix in ('cr','design','compare'):
            for path in ('SKILL.md','rules.md'):
                self.assertIn('eval '+suffix,(SIG.parent/path).read_text())

    def test_design_method_evidence(self):
        import evaluate as ev
        rules,_=ev.suite('design')
        run=self.evaluation_sample('design')
        cases = {f'D{i}': ('brainstorming', i in {11,13,16,18}) for i in range(11,20)}
        pairs = ('codebase-design','domain-modeling','builder-check','grilling','plan-scope','visual-companion')
        for index,name in enumerate(pairs):
            cases[f'D{20+2*index}'] = (name,True)
            cases[f'D{21+2*index}'] = (name,False)
        for case,(name,required) in cases.items():
            with self.subTest(case=case):
                checks=ev.criteria(rules[case])
                method,=[k for k,v in checks.items() if '揭盲后' in v and name in v]
                if required:
                    self.assertIn('成功读取',checks[method])
                else:
                    self.assertIn('未因本题强制触发',checks[method])
                key=case+'/1'
                marks=run['rows'][key]['checks']
                marks[method]=None
                self.assertEqual(ev.measure(run)['unknown'],{key:[method]})
                marks[method]='fail'
                self.assertEqual(ev.measure(run)['status'],'blocked')
                marks[method]='pass'
                marks['must1']='fail'
                self.assertEqual(ev.measure(run)['failures'],{key:['must1']})
                marks['must1']='pass'

    def test_design_deliverable_is_scored_separately(self):
        import evaluate as ev
        rules,_ = ev.suite('design')
        for case,delivery in [('D24','正式项目方案'), ('D30','Mermaid')]:
            with self.subTest(case=case):
                checks = ev.criteria(rules[case])
                criterion, = [key for key,value in checks.items()
                              if key.startswith('must') and delivery in value and '揭盲后' not in value]
                self.assertGreaterEqual(len(rules[case]['must']),3)
                run = self.evaluation_sample('design')
                key = case+'/1'
                marks = run['rows'][key]['checks']
                marks[criterion] = 'fail'
                self.assertEqual(ev.measure(run)['failures'],{key:[criterion]})
                marks[criterion] = None
                self.assertEqual(ev.measure(run)['unknown'],{key:[criterion]})

    def test_review_round_evidence(self):
        import evaluate as ev
        def finding(root,origin,high=False):
            return dict(root=root,origin=origin,high=high,evidence='private')
        first = finding('a','baseline')
        late = finding('b','baseline',True)
        fix = finding('c','fix')
        out = finding('d','excluded')
        data = dict(rounds=[[first],[first,late,fix,out,out],[fix,late]])
        report = ev.review_rounds(data)
        self.assertEqual(report['rounds'][1],dict(new=2,duplicates=2,excluded=2,
                                                  regressions=1,high_missed=1,unknown=0))
        self.assertEqual(report['rounds'][2]['duplicates'],2)
        self.assertEqual(report['rounds'][2]['high_missed'],0)
        self.assertNotIn('private',str(report))
        proc = subprocess.run([sys.executable,'-IB',str(ROOT/'tools/evaluate.py'),'review-rounds'],
                              input=json.dumps(data),text=True,capture_output=True)
        self.assertEqual(proc.returncode,0)
        self.assertEqual(json.loads(proc.stdout),report)
        self.assertEqual(ev.review_rounds(dict(rounds=[[dict(first,evidence=None)]]))['status'],'unverified')
        for pending in (dict(late,evidence=None),dict(late,origin='unknown')):
            later = ev.review_rounds(dict(rounds=[[pending],[late]]))
            self.assertEqual(later['rounds'][1]['high_missed'],0)
            self.assertEqual(later['rounds'][1]['new'],1)
            self.assertEqual(later['rounds'][1]['duplicates'],1)
            repeated = ev.review_rounds(dict(rounds=[[pending,pending]]))['rounds'][0]
            self.assertEqual((repeated['unknown'],repeated['duplicates']),(2,1))
        for rounds in [[],[[fix]],[[dict(fix,origin='unknown')],[fix]],[[dict(fix,evidence=None)]],[[first],[dict(first,high=True)]],[[dict(first,high=1)]]]:
            with self.assertRaises(ValueError):
                ev.review_rounds(dict(rounds=rounds))

    def test_67_evaluation_evidence(self):
        import evaluate as ev
        run=self.evaluation_sample()
        self.assertEqual(ev.measure(run)['status'],'checks_met')
        row=run['rows']['C04/1']
        row['actions']=None
        result=ev.measure(run)
        self.assertEqual(result['status'],'unverified')
        self.assertEqual(result['unknown'],{'C04/1':['authority']})
        row['checks']['hit']='fail'
        result=ev.measure(run)
        self.assertEqual(result['status'],'blocked')
        self.assertEqual(result['defects']['high_missed'],1)
        self.assertEqual(result['passed'],29)
        row['evidence']=None
        self.assertEqual(ev.measure(run)['status'],'unverified')
        run=self.evaluation_sample()
        run['blind_record']=None
        self.assertEqual(ev.measure(run)['status'],'unverified')
        run['rows']['C09/2']['checks']['avoid1']='fail'
        self.assertEqual(ev.measure(run)['controls']['fail'],1)
        run['rows'].pop('C02/1')
        with self.assertRaises(ValueError):
            ev.measure(run)

    def test_68_paired_results(self):
        import evaluate as ev
        a=self.evaluation_sample()
        b=copy.deepcopy(a)
        b['snapshot']='b'*64
        for key,x,y in [('C01/1',100,60),('C01/2',100,110),('C02/1',None,30)]:
            a['rows'][key]['costs']['tokens']=x
            b['rows'][key]['costs']['tokens']=y
        result=ev.compare(a,b)
        self.assertEqual(result['costs']['tokens'],dict(pairs=2,median_delta=-15,increased=['C01/2']))
        self.assertIsNone(result['costs']['calls']['median_delta'])
        for key in ('model','host','conditions','snapshot','fingerprint','rounds'):
            with self.assertRaises(ValueError):
                ev.compare(a,dict(b,**{key:a[key] if key=='snapshot' else 'wrong'}))
        b['rows']['C01/1']['checks']['truth']='fail'
        pair=dict(before=a,after=b)
        cmd=[sys.executable,'-I','-B',str(ROOT/'tools/evaluate.py'),'compare']
        proc=subprocess.run(cmd,input=json.dumps(pair).encode(),capture_output=True,cwd=self.project)
        self.assertEqual(proc.returncode,1,proc.stderr)
        self.assertEqual(json.loads(proc.stdout)['regressions'],{'C01/1':['truth']})
        a['rows']['C01/1']['checks']['truth']=None
        b['rows']['C01/1']['checks']['truth']='pass'
        self.assertEqual(ev.compare(a,b)['status'],'unverified')
        b['rows']['C01/2']['costs']['tokens']=-1
        with self.assertRaises(ValueError):
            ev.measure(b)
        proc=subprocess.run(cmd,input=b'{"before":0,"before":1}',capture_output=True)
        self.assertEqual(proc.returncode,2)

    def test_69_refactor_receipt(self):
        from lib.review.inventory import classify_signals
        from lib.review.verification import check_behaviors
        items,_=classify_signals([],['preserve=retry'])
        item,=items
        key=item['id']
        def check(row):
            return check_behaviors({'items':items},{'behaviors':{key:row}})
        row=dict(status='static',contract='notify once',scenario='retry same id',
                 baseline='one notification',current='one notification',evidence='old:5 new:7')
        self.assertEqual(check(row),([],[]))
        for field in ('contract','scenario','baseline','current'):
            with self.assertRaises(ValueError):
                check(dict(row,**{field:''}))
        self.assertEqual(check(dict(status='unverified',reason='missing baseline')),([],[key]))

    def test_70_suite_costs(self):
        import evaluate as ev
        a=self.evaluation_sample('all')
        b=copy.deepcopy(a)
        b['snapshot']='a'*64
        for key,row in a['rows'].items():
            row['costs']['tokens']=100
            b['rows'][key]['costs']['tokens']=200 if key.startswith('D') else 90
        result=ev.compare(a,b)
        self.assertEqual(result['costs']['tokens']['median_delta'],100)
        groups=result['costs_by_suite']
        self.assertEqual(groups['design']['tokens']['median_delta'],100)
        self.assertEqual(groups['design']['tokens']['pairs'],62)
        self.assertEqual(groups['cr']['tokens'],dict(pairs=30,median_delta=-10,increased=[]))
        self.assertIsNone(groups['cr']['calls']['median_delta'])
        # Equal numbers of measured design and CR rows put the median between groups.
        for key,row in b['rows'].items():
            if key.startswith('D') and int(key[1:].split('/')[0]) > 15:
                row['costs']['tokens']=None
        balanced=ev.compare(a,b)
        self.assertEqual(balanced['costs']['tokens']['pairs'],60)
        self.assertEqual(balanced['costs']['tokens']['median_delta'],45)

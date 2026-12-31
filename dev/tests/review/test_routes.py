from tests.upstream.support import reading_references, reference_names
import upstream as u
from tests.support import KitCase, LOCK, MODE, ROOT


class ReviewRoutesTests(KitCase):
    def test_35_architecture(self):
        for name in ('design','implement','review-design','review-code'):
            body=(MODE/'playbooks'/(name+'.md')).read_text()
            self.assertIn('(../standards/design/architecture.md)',body)
        rules=(MODE/'standards/design/architecture.md').read_text()
        data=u.load(LOCK)
        for name in ('architect','codebase-design'):
            self.assertIn(('方法',name),reading_references(rules,reference_names()))
            self.assertIn(name,data['methods'])
        item=data['methods']['codebase-design']
        self.assertEqual(item['source'],'mattpocock-skills')
        ref=data['sources'][item['source']]['commit']
        text=u.select(u.git(item['source'],'show',ref+':'+item['path']),item['selector'])
        for fragment in (b'The deletion test',b'The interface is the test surface'):
            self.assertIn(fragment,text)
        for excluded in (b'One adapter means',b'Use these terms exactly'):
            self.assertNotIn(excluded,text)

    def test_36_review_shortcuts(self):
        entry=(MODE/'SKILL.md').read_text()
        gates=(MODE/'gates.md').read_text()
        review=(MODE/'playbooks/review.md').read_text()
        readme=(ROOT/'README.md').read_text()
        shortcuts=(MODE/'playbooks/review-shortcuts.md').read_text()
        for command in ('cr','cr-fix','re cr','re cr-fix'):
            for text in (entry,gates,review,shortcuts):
                self.assertIn(f'`{command}`',text)
            for prefix in ('$', '/'):
                self.assertIn(f'`{prefix}delivery-mode {command}`',readme)
        self.assertIn('单独的 `cr` 只读',gates)
        self.assertIn('均不授权可写派工、推送、创建 PR、合并或部署',gates)
        self.assertIn('提问、举例、引用',entry)
        for rule in ('主动证伪','风险未证','不按缺陷修复','补丁复验'):
            self.assertIn(rule,review)
        for rule in ('复用原证据','不能猜','有剩余复验预算'):
            self.assertIn(rule,shortcuts)
        for rule in ('--target','--worktree','全新上下文','不重置','不修复','不传上轮'):
            self.assertIn(rule,shortcuts)
        for rule in ('不消耗也不重置常规预算','最多两次增量复验','额度不得转给其他委托'):
            self.assertIn(rule,shortcuts)
        for rule in ('AI 不得自行触发','跨委托累计同一根因'):
            self.assertIn(rule,review)
        self.assertIn('方案检查点',(MODE/'playbooks/implement.md').read_text())
        self.assertIn('核查过的反证',(MODE/'worker.md').read_text())

    def test_review_delegation_by_depth(self):
        books = MODE / 'playbooks'
        routes = (books / 'review-shortcuts.md').read_text()
        self.assertIn('普通首审', routes)
        self.assertIn('不冒称独立通过', routes)
        self.assertIn('只读委派', (MODE / 'gates.md').read_text())
        code = (books / 'review-code.md').read_text()
        for rule in ('轻量由主审自审', '标准委派一名', '深度委派两名',
                     '同一候选只计一轮', '主审独立核实高风险关键路径', '../worker.md'):
            self.assertIn(rule, code)
        self.assertNotIn('普通指令不派工', (ROOT / 'README.md').read_text())

    def test_no_delegation_without_loading_worker(self):
        books = MODE / 'playbooks'
        code = (books / 'review-code.md').read_text()
        ordinary = code.split('## 普通首审与复验')[1].split('## 两轴取证')[0]
        for rule in ('禁止委派', '主审补查', '实际人数', '自审范围', '强制独立', '不修复'):
            self.assertIn(rule, ordinary)
        independent = (books / 'review-shortcuts.md').read_text().split('4. `re cr`')[1]
        self.assertIn('不修复，不冒称独立通过', independent)

    def test_incremental_review_receives_original_counterexample(self):
        worker = (MODE / 'worker.md').read_text()
        self.assertIn('独立发现时每人使用全新上下文', worker)
        incremental = next(line for line in worker.splitlines() if line.startswith('增量复验'))
        for rule in ('原反例', '差量', '新增影响', '不重复全审'):
            self.assertIn(rule, incremental)

    def test_specialist_review_contract(self):
        worker = (MODE / 'worker.md').read_text()
        for rule in ('项目指定', '通用子 Agent', '不同模型', '互不透露',
                     '逐项核对', '不投票', '不得降级',
                     'playbooks/review-code.md', 'playbooks/review-verification.md'):
            self.assertIn(rule, worker)
        assigned = next(line for line in worker.splitlines() if '指定方法的审查员' in line)
        autonomous = next(line for line in worker.splitlines() if '自主选法的审查员' in line)
        self.assertIn('读取锁定方法', assigned)
        self.assertIn('读取回执', assigned)
        self.assertIn('不传方法清单', autonomous)
        self.assertIn('自行选择', autonomous)
        self.assertNotIn('读取锁定方法', autonomous)
        qoder = (ROOT / 'adapters/qoder.md').read_text()
        for rule in ('/agents', '/skills', '仅手动', '不可替代'):
            self.assertIn(rule, qoder)

    def test_37_review_verification_policy(self):
        gates=(MODE/'gates.md').read_text().split('## 交付关口')[0]
        review=(MODE/'playbooks/review-verification.md').read_text()
        for phrase in ('主审执行 `cr`','无需逐条预批准','普通调查、方案审核和只读子 Agent',
                       '禁止任何写入','前后置钩子','更新快照','不得联网','安装或更新依赖',
                       '写共享数据','无法确认副作用时不执行'):
            self.assertIn(phrase,gates)
        for phrase in ('安全本地验证','运行前后核对 HEAD','不擅自回滚',
                       '不得把工作区结果归给 HEAD','环境阻断与真实失败'):
            self.assertIn(phrase,review)
        self.assertIn('只读取证，不写入',(MODE/'worker.md').read_text())

    def test_verification_selection(self):
        books = MODE/'playbooks'
        route = (books/'review-verification.md').read_text()
        self.assertIn('(verification-selection.md)', route.split('## 合并结果验证')[0])
        policy = (books/'verification-selection.md').read_text()
        sources = ['AGENTS.md', 'CI', '构建脚本', '技术栈推导']
        offsets = [policy.index(source) for source in sources]
        self.assertEqual(offsets, sorted(offsets))
        for item in ('间接调用方', '跨技术栈', '零测试', '前后置钩子', '(../gates.md)',
                     'required', 'checks', 'merge-check --checks', 'validation', '未证'):
            self.assertIn(item, policy)

    def test_38_plan_deviation(self):
        books=MODE/'playbooks'
        for name in ('implement','review-design','review-code','review'):
            self.assertIn('方案与实现双向核实',(books/(name+'.md')).read_text())
        review=(books/'review-deviation.md').read_text()
        for case in ('实现违约','保留实现','共同偏离目标','仅技术手段不同',
                     '只有测试预期错误','不改任一方','暂停相关修改','按原预算计轮'):
            self.assertIn(case,review)
        self.assertIn('推荐实现',(books/'design.md').read_text())
        self.assertIn('独立于实现的依据',(MODE/'documentation.md').read_text())

    def test_decision_sources(self):
        for name in ('SKILL', 'worker', 'documentation', 'playbooks/design',
                     'playbooks/review-deviation', 'playbooks/investigate'):
            with self.subTest(name=name):
                self.assertIn('decision-provenance.md)', (MODE/(name+'.md')).read_text())
        rules = (MODE/'decision-provenance.md').read_text()
        for term in ('按建议处理', '采纳范围', '实施细节', '同源', '注解', '测试断言',
                     'AI 总结', '独立证据', '未证'):
            self.assertIn(term, rules)

    def test_document_completion(self):
        rules = (MODE/'documentation.md').read_text()
        for term in ('主要维护位置', '已同步', '无需修改', '待同步', '冲突', '未证'):
            self.assertIn(term, rules)
        for name in ('implement', 'review-code', 'delivery'):
            self.assertIn('documentation.md#同步核对)', (MODE/'playbooks'/(name+'.md')).read_text())
        gate = (MODE/'gates.md').read_text().split('- G2 ')[1].split('- G3 ')[0]
        self.assertIn('documentation.md#同步核对)', gate)

    def test_comment_policy(self):
        policy = (MODE/'playbooks/implement.md').read_text()
        for term in ('默认不新增', '许可证', '工具指令', '装饰器', '存疑', '不扩大'):
            self.assertIn(term, policy)
        self.assertIn(('方法','no-comments'), reading_references(policy,reference_names()))
        self.assertIn('注释必要性', (MODE/'playbooks/review-code.md').read_text())

    def test_document_gate_distinguishes_plan_checkpoint_from_delivery(self):
        gate = (MODE/'gates.md').read_text().split('- G2 ')[1].split('- G3 ')[0]
        self.assertIn('本检查点到期', gate)
        self.assertNotIn('缺本批必需文档', gate)
        sync = (MODE/'documentation.md').read_text().split('## 同步核对')[1]
        self.assertIn('方案检查点', sync)
        self.assertIn('随本次行为变化生效', sync)
        self.assertIn('本批必需文档未同步', sync)
        self.assertIn('不能判实施完成、审核通过或交付', sync)

from tests.upstream.support import reading_references, reference_names
from tests.support import KitCase, ROOT


class ReadingTests(KitCase):
    def test_reading_references(self):
        import rule_audit
        names=reference_names()
        found=set()
        for path in rule_audit.files('all'):
            with self.subTest(path=path.relative_to(ROOT)):
                found.update(reading_references(path.read_text(),names))
        self.assertEqual({n for k,n in found if k=='方法'},names['方法'])
        self.assertEqual({n for k,n in found if k=='指南'},names['指南'])

    def test_reading_syntax(self):
        names=reference_names()
        text='读方法 `technical-writing` 和 `unslop`。读原则 `causes`。读原生技能 `automate-me`。读指南 `standard`、`batch`。'
        self.assertEqual(reading_references(text,names),[
            ('方法','technical-writing'),('方法','unslop'),('原则','causes'),
            ('原生技能','automate-me'),('指南','standard'),('指南','batch')])
        self.assertFalse(reading_references('不读方法 `eval`。举例 `eval`、`HEAD`、`--worktree`。读[设计](design.md)。',names))
        self.assertFalse(reading_references('```md\n读方法 invalid\n```\n用 `eval` 命令。',names))
        for bad in ('读方法 `eval` 或 `typo`','读方法 `eval` 和 `Correct`','读指南 `standard` 或 batch',
                    '读方法 `eval`、\n`typo`','```md\nexample\n````\n读方法 `bad`',
                    '读 causes','读 brainstorming','用 re-review','读 `grilling`','读方法 grilling',
                    '读方法 `griling`','读方法 `causes`','读原则 `prototype`','读原生技能 `eval`',
                    '读指南 `missing`','读方法 `technical-writing` 和 unslop','读指南 `standard`、batch'):
            with self.subTest(bad=bad),self.assertRaises(ValueError):
                reading_references(bad,names)

    def test_reading_context(self):
        names=reference_names()
        for text in ('无需读方法 `grilling`','禁止读方法 `eval`','示例 `读方法 wrong`。',
                     '用 eval 命令评估候选','`echo 读方法 bad`'):
            with self.subTest(text=text):
                self.assertEqual(reading_references(text,names),[])
        for text in ('读方法 `eval` 或 `correct`','读方法 `eval`、\n  `correct`'):
            with self.subTest(text=text):
                self.assertEqual(reading_references(text,names),[('方法','eval'),('方法','correct')])
        self.assertEqual(reading_references('读方法 `eval` 和 `--worktree` 参数。',names),[('方法','eval')])
        self.assertEqual(reading_references('读方法 `eval` 和 `HEAD` 差异。',names),[('方法','eval')])

import json
import sys
import unittest
from pathlib import Path
from tests.complexity.support import ScannerCase, function


class ComplexityImportsTests(ScannerCase):
    def test_b66_python_import(self):
        self.write('src/quota.py', 'n=1\n'*5)
        self.write('src/generated/a.py', function('ignored', 22))
        self.write('other.py', 'n=1\n')
        self.write('.coveragerc', '[run]\nsource = src\nbranch = true\n[report]\nomit = src/generated/*\n'
                   'fail_under = 97\n[json]\noutput = reports/cov.json\n')
        self.commit()
        self.python_report()
        self.write('reports/cov.json', (self.repo/'report.json').read_text().replace('quota.py', 'src/quota.py'))
        args = ['project', '--import-coverage']
        profile = Path(self.cli('project').strip())
        preview = self.cli(*args)
        for label in ('reports/cov.json', 'src/generated', 'fail_under', '97', '90%'):
            self.assertIn(label, preview)
        self.assertFalse(profile.exists())
        self.cli(*args, '--write')
        self.assertEqual(self.cli('auto-status').strip(), 'off')
        data = self.data('--snapshot', '--confirm-coverage')
        result = data['coverage']['python']
        self.assertEqual((result['files'], result['line']['threshold']), (1, 80))
        self.assertTrue(any(r['rule'] == 'CC' for r in data['items']))
        self.write('.coveragerc', '[run]\nsource = src\n')
        self.assertIn('重新导入', self.cli('--worktree', status=1))
        self.write('src/quota.py', 'n=2\n'*5)
        changed = self.data('--worktree', '--confirm-coverage', status=1)['coverage']['python']
        self.assertEqual(changed['line']['status'], 'unknown')
        self.assertIn('重新导入', ''.join(changed['reasons']))
        self.data('--snapshot', '--confirm-coverage')
        self.assertNotIn('coverage', self.data('--worktree', '--no-coverage'))
        self.cli('project', '--coverage-json', '-', '--write')
        self.assertNotIn('.coveragerc', self.cli('--settings'))

    def test_b66_maven_import(self):
        pom = """<project xmlns="http://maven.apache.org/POM/4.0.0"><build><plugins><plugin>
        <groupId>org.jacoco</groupId><artifactId>jacoco-maven-plugin</artifactId><executions>
        <execution><goals><goal>report</goal></goals><configuration>
        <outputDirectory>${project.build.directory}/custom</outputDirectory>
        <excludes><exclude>dto/**</exclude></excludes></configuration></execution>
        <execution><goals><goal>check</goal></goals><configuration><rules><rule><element>BUNDLE</element>
        <limits><limit><counter>LINE</counter><minimum>0.85</minimum></limit>
        <limit><counter>BRANCH</counter><minimum>75%</minimum></limit>
        <limit><counter>INSTRUCTION</counter><minimum>0.99</minimum></limit></limits></rule></rules>
        </configuration></execution></executions></plugin></plugins></build></project>"""
        self.write('app/pom.xml', pom)
        self.write('app/src/main/java/A.java', 'class A {}\n')
        self.write('app/src/main/java/dto/B.java', 'class B {}\n')
        self.commit()
        self.write('app/target/custom/jacoco.xml', '<report><package name=""><sourcefile name="A.java">'
                   '<line nr="1" ci="1"/><counter type="LINE" covered="1" missed="0"/>'
                   '</sourcefile></package></report>')
        args = ['project', '--import-coverage', 'app/pom.xml']
        preview = self.cli(*args)
        for label in ('85%', '75%', 'INSTRUCTION', 'app/target/custom/jacoco.xml', 'app/src/main/java/dto'):
            self.assertIn(label, preview)
        self.cli(*args, '--write')
        result = self.data('--snapshot', '--confirm-coverage', '--min-line', '10')['coverage']['java']
        self.assertEqual((result['files'], result['line']['threshold'], result['branch']['threshold']), (1, 85, 75))
        self.assertEqual(self.data('--worktree')['coverage']['java']['line']['threshold'], 90)
        self.cli('project', '--jacoco', 'custom.xml', '--java-root', 'app', '--write')
        self.assertNotIn('pom.xml', self.cli('--settings'))

    def test_b66_import_safety(self):
        self.write('build.gradle.kts', 'error("never run")')
        args = ['project', '--import-coverage']
        self.cli(*args, '--write', status=2)
        self.write('build/reports/jacoco/test/jacocoTestReport.xml', '<report/>')
        self.assertIn('Gradle', self.cli(*args, '--write'))
        profile = Path(self.cli('project').strip())
        before = profile.read_bytes()
        for name, content in [('pom.xml', '<!DOCTYPE project><project/>'),
                              ('setup.cfg', '[coverage:json]\noutput = ../outside.json'),
                              ('tox.ini', '[coverage:json]\noutput = $HOME/result.json')]:
            self.write(name, content)
            self.cli(*args, name, '--write', status=2)
            self.assertEqual(profile.read_bytes(), before)
        (self.repo/'.coveragerc').symlink_to(self.root/'scanner')
        self.cli(*args, '.coveragerc', '--write', status=2)
        self.cli(*args, '../pom.xml', '--write', status=2)
        self.assertEqual(profile.read_bytes(), before)

    def test_b66_ini_threshold_and_override(self):
        self.write('src/quota.py', 'n=1\n'*5)
        self.write('setup.cfg', '[metadata]\nname = example\n')
        self.write('tox.ini', '[coverage:run]\nsource = src\n[coverage:report]\nfail_under = 87\n'
                   '[coverage:json]\noutput = report.json\n')
        self.commit()
        self.cli('project', '--import-coverage', '--write')
        for branches, expected in [(False, 87), (True, 80)]:
            self.python_report(branches)
            self.write('report.json', (self.repo/'report.json').read_text().replace('quota.py', 'src/quota.py'))
            args = ['--snapshot', '--confirm-coverage']
            data = self.data(*args, status=0 if branches else 1)
            self.assertEqual(data['coverage']['python']['line']['threshold'], expected)
            self.assertEqual(self.data(*args, '--min-line', '95', status=0 if branches else 1)
                             ['coverage']['python']['line']['threshold'], 95)
        self.assertNotIn('coverage', self.data('--snapshot', '--no-personal'))
        self.assertNotIn('coverage', self.data('--snapshot', '--path', 'src'))
        self.assertNotIn('coverage', self.data('--worktree', '--test-path', 'tests'))

    @unittest.skipIf(sys.version_info < (3, 11), 'TOML import requires Python 3.11+')
    def test_b66_toml_and_concurrent_drift(self):
        self.write('src/quota.py', 'n=1\n'*5)
        self.write('pyproject.toml', '[tool.coverage.run]\nsource = ["src"]\nbranch = true\n'
                   '[tool.coverage.json]\noutput = "report.json"\n')
        self.commit()
        self.python_report()
        self.write('report.json', (self.repo/'report.json').read_text().replace('quota.py', 'src/quota.py'))
        self.write('src/quota.py', 'n=3\n'*5)
        self.cli('project', '--import-coverage', '--write')
        args = ['--worktree', '--confirm-coverage']
        self.assertEqual(self.data(*args)['coverage']['python']['line']['total'], 5)
        self.tool.write_text(self.tool.read_text().replace('args=sys.argv[1:]', """
(Path(__file__).parent/'repo'/'pyproject.toml').write_text('[tool.coverage.run]')
args=sys.argv[1:]"""))
        data = self.data(*args, status=1)
        self.assertFalse(data['coverage']['python']['confirmed'])
        self.assertFalse(any(i['rule'] == 'COVERAGE' for i in data['items']))
        self.assertIn('重新导入', str(data['coverage']))

    def test_branch_review_maven_check_scope(self):
        rules = ('<rules><rule><limits><limit><counter>LINE</counter><minimum>0.95</minimum>'
                 '</limit></limits></rule></rules>')
        filters = '<excludes><exclude>dto/**</exclude></excludes>'
        other = '<haltOnFailure>true</haltOnFailure>'
        for plugin, local, expected in [(filters, rules, 80), (rules, filters, 80), (rules, other, 95),
                                        (other, rules, 95), (rules, rules, 80), (rules, '<skip>true</skip>', 80)]:
            with self.subTest(plugin=plugin, local=local):
                self.write('pom.xml', f"""<project><build><plugins><plugin>
                <groupId>org.jacoco</groupId><artifactId>jacoco-maven-plugin</artifactId>
                <configuration>{plugin}</configuration><executions><execution><goals><goal>check</goal></goals>
                <configuration>{local}</configuration></execution></executions></plugin></plugins></build></project>""")
                preview = self.cli('project', '--import-coverage', '--write')
                self.assertIn(f'min_line {expected}%', preview)
                profile = json.loads(Path(self.cli('project').strip()).read_text())
                limits = profile['coverage_imports']['jacoco']['limits']
                self.assertEqual(limits, {'min_line': 95} if expected == 95 else {})

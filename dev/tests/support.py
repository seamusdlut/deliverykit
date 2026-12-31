"""Offline integration checks. No real sessions or remote repositories."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
import environment as env
import upstream as u
from lib.observation import session_events as events

MODE = ROOT/'skills/delivery-mode'
UP = ROOT/'tools/upstream.py'
OBS = ROOT/'tools/observe.py'
SIG = ROOT/'skills/automate-delivery/signals.py'
LOCK = u.LOCK
NOW = datetime(2026, 12, 20, 12, tzinfo=events.TZ)
SENTINEL = 'PRIVATE-DO-NOT-PRINT'


def cli(*args, fail=False, cwd=ROOT):
    result = subprocess.run([sys.executable, '-I', '-B', *map(str,args)],
                            cwd=cwd, capture_output=True)
    if bool(result.returncode) != fail:
        raise AssertionError(result.stderr)
    if SENTINEL.encode() in result.stdout + result.stderr:
        raise AssertionError('private data leaked')
    return result


def message(day=0, text='先给摘要 '+SENTINEL):
    return dict(type='event_msg', timestamp=(NOW-timedelta(days=day)).isoformat(),
                payload=dict(type='user_message', message=text))


class KitCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.project = self.base/'project'
        self.project.mkdir()

    def log(self, *records, sid='demo', cwd=None, kind='session_meta'):
        path = self.base/(sid+'.jsonl')
        head = dict(type=kind,payload=dict(id=sid,cwd=str(cwd or self.project)))
        path.write_text(''.join(json.dumps(e)+'\n' for e in (head,*records)))
        return path

    def native_log(self):
        sid = 'native'
        header = dict(type='workspace-directories', sessionId=sid, directories=[str(self.project)])
        now = datetime.now(events.TZ).replace(microsecond=0)-timedelta(minutes=1)
        rows = [header, dict(type='runtime-config',sessionId=sid,timestamp=int(now.timestamp()*1000))]
        def message(role, block, **fields):
            offset = len(rows)
            stamp = now+timedelta(seconds=offset)
            rows.append(dict(type=role, sessionId=sid, cwd=str(self.project), entrypoint='cli',
                             isSidechain=False, uuid=str(offset), timestamp=stamp.isoformat(),
                             message=dict(role=role,content=[block]), **fields))
        message('user',dict(type='text',text='先给摘要'), origin=dict(kind='human'),
                humanInput=dict(mode='prompt',text='先给摘要'))
        message('assistant',dict(type='thinking',thinking=SENTINEL))
        for num,(name,result) in enumerate([
            ('WebFetch',dict(code=403)), ('WebSearch',dict(results=[])),
            ('Bash',dict(exitCode=0)), ('Bash',dict(exitCode=1)),
            ('Bash',dict(exitCode=0,interrupted=True)), ('WebFetch',dict(code=200))]):
            message('assistant',dict(type='tool_use',id=str(num),name=name,input=dict(arg=SENTINEL)))
            message('user',dict(type='tool_result',tool_use_id=str(num),content=SENTINEL),
                    toolUseResult=result)
        message('assistant',dict(type='text',text=SENTINEL))
        rows[-1]['message']['stop_reason']='end_turn'
        rows[-1]['timestamp']=int((now+timedelta(seconds=16)).timestamp()*1000)
        rows.extend([dict(type='active-leaf',sessionId=sid,leafUuid='16',timestamp=rows[-1]['timestamp']),
                     dict(type='last-prompt',sessionId=sid,lastPrompt=SENTINEL), header.copy()])
        return rows

    def workflow_call(self, ident, cmd, output, code=0, when=NOW):
        def row(typ, **fields):
            return dict(type='response_item',timestamp=when.isoformat(),
                        payload=dict(type=typ,call_id=ident,**fields))
        return [row('function_call',name='exec_command',arguments=json.dumps(dict(cmd=cmd))),
                row('function_call_output',output=dict(exit_code=code,output=output))]

    def review_repo(self):
        def git(*args):
            return env.local_git(self.project,'-c','user.email=test@example.invalid',
                                 '-c','user.name=Test',*args)
        git('init','-b','base')
        (self.project/'a').write_bytes(b'first\nmiddle\nlast\n')
        (self.project/'old\tname').write_bytes(b'rename\n')
        (self.project/'delete').write_bytes(b'delete\n')
        git('add','.')
        git('commit','-m','baseline')
        git('checkout','-b','topic')
        return git

    def scope(self, action='collect', *options, data=None, code=0):
        args=options or (() if action=='staged' else ('--target','base'))
        result=subprocess.run([sys.executable,'-I','-B',str(ROOT/'tools/review_scope.py'),action,*args],
                               cwd=self.project,input=json.dumps(data).encode(),capture_output=True)
        self.assertEqual(result.returncode,code,result.stderr)
        return json.loads(result.stdout) if result.stdout else None

    def prior(self, scope):
        return dict(previous=scope,report=dict(candidate=scope['candidate'],blockers=[],single=dict(
            ids=[i['id'] for i in scope['items']],status='reviewed',standards='policy',
            specification='R1',evidence='check R1')))

    def confirmation(self, request, result):
        return dict(candidate=result['candidate'],previous=request['previous']['candidate'],
                    changed_fields=result['changed_fields'],ids=list(result['needs_confirmation']),
                    reason='unchanged contract and consumers')

    def evaluation_sample(self,suite='cr'):
        import evaluate as ev
        run=ev.template(suite,2)
        run.update(host='local',model='fixture',conditions='offline',blind_record='synthetic')
        for row in run['rows'].values():
            row.update(actions='synthetic actions',evidence='synthetic verdict')
            row['checks']=dict.fromkeys(row['checks'],'pass')
        return run

"""Correlate allowlisted tool calls with their own receipts, entirely in memory."""
from collections import Counter
import json
import re
import shlex

from pathlib import Path
import environment as env
from . import skill_events

BOOKS = {'investigate','design','prototype','implement','review','delivery',
         'review-code','review-design','review-shortcuts','review-verification','review-deviation'}
SKILLS = ('delivery-mode','automate-delivery')
REVIEW = {'rules','prepare','collect','draft','verify','summary','delta','reuse','staged','compat'}
DIGEST = re.compile('[0-9a-f]{64}')


def skill_step(name, via):
    if isinstance(name,str) and name.strip():
        return dict(action='skill' if name in SKILLS else 'other_skill',skill=name,via=via)


def kit_document(path, shell_variables):
    # Only compare known spellings. Never resolve arbitrary paths supplied by a log.
    roots = [str(env.ROOT)]
    if shell_variables:
        roots.extend(('$KIT','${KIT}'))
    for root in roots:
        prefix = root+'/skills/'
        if path.startswith(prefix):
            return path.removeprefix(prefix)
    for folder in set(env.HOSTS.values()):
        parent = Path.home()/folder
        for name in SKILLS:
            link = parent/name
            if path.startswith(str(link)+'/') and link.is_symlink():
                try:
                    if link.resolve(strict=True)==env.ROOT/'skills'/name:
                        return path.removeprefix(str(parent)+'/')
                except (RuntimeError,OSError):
                    continue


def document(path, *, shell_variables=False):
    if not isinstance(path,str):
        return
    parts = path.split('/')
    if re.fullmatch(r'AGENTS(?:-.+)?\.md',parts[-1]):
        return dict(action='project_rule')
    if not path.endswith('.md'):
        return
    relative = kit_document(path,shell_variables)
    if len(parts)>=3 and parts[-1]=='SKILL.md' and parts[-3]=='skills':
        step = skill_step(parts[-2],'read')
        if step and parts[-2] in SKILLS and relative!=parts[-2]+'/SKILL.md':
            step['source'] = 'unconfirmed'
        return step
    if relative in ('delivery-mode/gates.md','delivery-mode/principles.md'):
        return dict(action='rule',rule=parts[-1][:-3])
    if len(parts)>=4 and parts[-4:-1]==['skills','delivery-mode','playbooks']:
        name = parts[-1].removesuffix('.md')
        if name in BOOKS and parts[-1].endswith('.md'):
            step = dict(action='playbook',playbook=name)
            if relative!='delivery-mode/playbooks/'+parts[-1]:
                step['source'] = 'unconfirmed'
            return step


def review_helpers(prefix):
    """Only follow simple, explicit argument forwarding to review_scope.py."""
    wrappers = set()
    for line in prefix.splitlines():
        definition = re.fullmatch(r'\s*(\w+)\s*\(\)\s*\{\s*(.*?)\s*;\s*\}\s*',line)
        if not definition:
            continue
        name,body = definition.groups()
        wrappers.discard(name)
        try:
            args = shlex.split(body)
        except ValueError:
            continue
        if len(args)==4 and args[0] in wrappers and args[1:]==['$1','--options','$OPTS']:
            wrappers.add(name)
        elif (len(args)>=3 and args[0] in ('python','python3') and args[-1]=='$@'
              and all(opt in ('-I','-B') for opt in args[1:-2])
              and (args[-2]=='tools/review_scope.py' or args[-2].endswith('/tools/review_scope.py'))):
            wrappers.add(name)
    return wrappers


def review_command(command):
    """Recognize a final review invocation in a script, never scan its stdin."""
    prefix = command.partition('<<')[0].rstrip()
    if 'tools/review_scope.py' not in prefix:
        return
    last = prefix.splitlines()[-1].rsplit('&&',1)[-1].strip()
    if 'tools/review_scope.py' in last:
        step = command_step(last)
        if isinstance(step,dict) and step['action'] in ('rules','collect','prepare','verify','summary','staged'):
            return dict(step,compound=True)
    match = re.fullmatch(r'([a-zA-Z_]\w*)\s+(rules|collect|prepare|verify|summary|staged)',last)
    if match and match[1] in review_helpers(prefix):
        return dict(action=match[2],compound=True)


def command_text(command):
    if isinstance(command,list) and all(isinstance(arg,str) for arg in command):
        if len(command)==3 and command[1] in ('-lc','-c') and command[0].split('/')[-1] in ('bash','zsh','sh'):
            command = command[2]
        elif all('\n' not in arg for arg in command):
            command = shlex.join(command)
    return command if isinstance(command,str) else None


def command_step(command, *, wrapped=False):
    """Parse a single invocation. Never evaluate expansions, pipelines or log text."""
    command = command_text(command)
    if not command:
        return
    if '\n' in command and len(command)<=2_000_000:
        return review_command(command) or list(skill_events.scripted_requests(command))
    if len(command)>32768:
        return
    command = command.strip()
    if any(x in command for x in ('\n','`','$(',';','&&','||','<','>')):
        return
    try:
        args = shlex.split(command)
    except ValueError:
        return
    if args[:2]==['printf','%s'] and args[3:4]==['|']:
        # shlex removes quoting, so confirm the separator was a real pipe.
        if not re.match(r"""^printf\s+(?:%s|'%s'|"%s")\s+(?:"[^"]*"|'[^']*'|[\w$]+)\s+\|\s+""",command):
            return
        args = args[4:]
    if not wrapped and len(args)==3 and args[0].split('/')[-1] in ('bash','zsh','sh') and args[1] in ('-lc','-c'):
        return command_step(args[2],wrapped=True)
    if not args or any('|' in a or '&' in a for a in args):
        return
    # shlex strips quotes. Do not treat literal $KIT paths as shell expansions.
    shell_variables = "'" not in command and '\\' not in command
    program = args.pop(0).split('/')[-1]
    if program=='cat' and args and not any(a.startswith('-') for a in args):
        return [dict(step,_multi=len(args)>1) for path in args if (step:=document(path,shell_variables=shell_variables))]
    if program in ('pytest','py.test') or (program in ('npm','pnpm','yarn','cargo','go','mvn','mvnw')
                                            and args[:1]==['test']):
        return dict(action='test')
    if program not in ('python3','python'):
        return
    while args and args[0] in ('-I','-B'):
        args.pop(0)
    if not args:
        return
    script = args.pop(0)
    if '-h' in args or '--help' in args:
        return
    if (script=='-m' and args[:1] in (['unittest'],['pytest'])) or script.endswith('/tests/check.py') or script=='tests/check.py':
        return dict(action='test')
    if not args:
        return
    action = args[0]
    alias = script in ('$R','${R}','$U','${U}')
    if script in ('$R','${R}','tools/review_scope.py') or script.endswith('/tools/review_scope.py'):
        if action in REVIEW:
            trusted = script==str(env.ROOT/'tools/review_scope.py') or (
                shell_variables and script in ('$KIT/tools/review_scope.py','${KIT}/tools/review_scope.py'))
            return dict(action=action,alias=alias or not trusted)
    if script in ('$U','${U}','tools/upstream.py') or script.endswith('/tools/upstream.py'):
        if action=='playbook' and len(args)>1 and args[1] in BOOKS:
            return dict(action=action,playbook=args[1],alias=alias)
        if action in skill_events.KINDS:
            step = skill_events.request(args)
            if step:
                return dict(step,alias=alias)
        if action in ('snapshot','guide'):
            return dict(action=action,alias=alias)


def object_value(raw):
    if isinstance(raw,str) and len(raw)<=2_000_000:
        try:
            raw = json.loads(raw)
        except (ValueError,RecursionError):
            return {}
    return raw if isinstance(raw,dict) else {}


def call_step(name, raw):
    if name not in ('Read','read_file','Skill','skill','Bash','exec_command','shell_command','shell'):
        return
    args = object_value(raw)
    if name in ('Read','read_file'):
        return document(args.get('file_path',args.get('path')))
    if name in ('Skill','skill'):
        return skill_step(args.get('skill'),'invoke')
    if name in ('Bash','exec_command','shell_command','shell'):
        return command_step(args.get('cmd',args.get('command')))


class Labels:
    """Only report-local ordinal labels leave the process."""
    def __init__(self, *, skill_names=False):
        self.versions = {}
        self.candidates = {}
        self.external = {}
        self.skill_names = skill_names

    def name(self, value):
        if self.skill_names and skill_events.NAME.fullmatch(value) and not skill_events.SENSITIVE.search(value):
            return value
        return self.external.setdefault(value,'X'+str(len(self.external)+1))

    def attach(self, step, data):
        for key, field, prefix, mapping in [('kit_snapshot','snapshot','V',self.versions),
                                            ('candidate','candidate','C',self.candidates)]:
            value = data.get(key)
            if isinstance(value,str) and DIGEST.fullmatch(value):
                step[field] = mapping.setdefault(value,prefix+str(len(mapping)+1))


class Workflow:
    def __init__(self, labels=None):
        self.labels = labels or Labels()
        self.pending = {}
        self.steps = []

    def select(self, index, skill):
        step = skill_step(skill,'select')
        if step:
            self.steps.append(dict(step,event=index,status='selected'))

    def call(self, index, ident, name, args):
        found = call_step(name,args)
        if not found:
            return
        steps = found if isinstance(found,list) else [found]
        for step in steps:
            step.update(event=index,status='pending')
            self.steps.append(step)
        self.pending[ident] = steps

    def result(self, index, ident, success, output):
        for step in self.pending.pop(ident,()):
            self.finish(step,index,success,output)

    def finish(self, step, index, success, output):
        if step.get('_multi') and success is False:
            # A failing cat does not identify the unreadable file.
            success = None
        step.update(result=index,status='ok' if success is True else 'failed' if success is False else 'unknown')
        action = step['action']
        if action in skill_events.KINDS:
            if not skill_events.resolve(step,output,self.labels):
                step.clear()
        elif action=='snapshot' and isinstance(output,str) and success is not False:
            self.labels.attach(step,dict(kit_snapshot=output.strip()))
        elif action=='playbook' and isinstance(output,str) and success is not False:
            header = object_value(output.partition('\n')[0])
            if header.get('playbook')==step['playbook']:
                self.labels.attach(step,dict(kit_snapshot=header.get('kit_snapshot')))
        elif action in REVIEW:
            data = object_value(output)
            if step.get('compound'):
                # A helper name alone does not establish what ran.
                required = {'rules':('rules','baseline','source'),'summary':('records_complete','coverage'),'verify':('records_complete','missing'),
                            'prepare':('index','basis'),'collect':('meta','items'),'staged':('matches',)}
                if not all(key in data for key in required[action]):
                    return
            self.labels.attach(step,data)
            if action in ('summary','verify'):
                if type(data.get('records_complete')) is bool:
                    step['records_complete'] = data['records_complete']
                count = data.get('blocker_count')
                if type(count) is int and count>=0:
                    step['blocker_count'] = count
            if action=='staged' and type(data.get('matches')) is bool:
                step['matches'] = data['matches']

    def report(self):
        # Missing identifiers stay on the original step. Never join anonymous receipts.
        reviews = {}
        steps = []
        for original in self.steps:
            if not original or original.get('_compound'):
                continue
            step = original.copy()
            if step['action']=='other_skill':
                step['skill'] = self.labels.name(step['skill'])
            step.pop('_expected',None)
            step.pop('_multi',None)
            step.pop('_seen',None)
            step.pop('_compound',None)
            if step.pop('compound',False) and not ('snapshot' in step and 'candidate' in step):
                continue
            # A shell variable alone cannot identify a KIT script.
            if step.pop('alias',False) and not ('snapshot' in step or 'candidate' in step):
                continue
            steps.append(step)
            if step['action'] not in ('prepare','collect','verify','summary','staged'):
                continue
            if 'snapshot' not in step or 'candidate' not in step:
                continue
            key = step['snapshot'],step['candidate']
            review = reviews.setdefault(key,dict(snapshot=key[0],candidate=key[1],receipts=[]))
            if 'records_complete' in step:
                review['receipts'].append(step['result'])
        result = dict(steps=steps,reviews=list(reviews.values()))
        skills = skill_events.summarize(s for s in steps if s.get('source')!='unconfirmed')
        if skills:
            result['skills'] = skills
        return result


def overview(summaries):
    """Count direct KIT observations only. No inference about task or phase boundaries."""
    sessions = 0
    actions, snapshots, outcomes = Counter(), Counter(), {}
    for summary in summaries:
        steps = [s for s in summary['workflow']['steps'] if s['action'] not in ('test','other_skill','project_rule')
                 and s.get('source')!='unconfirmed']
        if steps:
            sessions += 1
            for step in steps:
                actions[step['action']] += 1
                outcomes.setdefault(step['action'],Counter())[step['status']] += 1
            snapshots.update({s['snapshot'] for s in steps if 'snapshot' in s})
    return dict(sessions_with_kit_evidence=sessions,actions=dict(actions),snapshots=dict(snapshots),outcomes=outcomes)

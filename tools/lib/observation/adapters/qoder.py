"""Qoder IDE, captured streams and explicitly attributed CLI main logs."""
import re

from ..coverage import Result
from ..segments import Boundary
from ..workflow import failure_kind

METADATA = {'workspace-directories', 'runtime-config', 'active-leaf', 'last-prompt'}
TOOLS = {'Read':'read_calls','read_file':'read_calls','Grep':'grep_calls','Glob':'glob_calls',
         'TodoWrite':'todo_calls','Skill':'skill_calls','Edit':'write_attempts', 'Write':'write_attempts', 'MultiEdit':'write_attempts',
         'Task':'subtasks', 'AskUserQuestion':'questions', 'WebSearch':'web_searches',
         'WebFetch':'web_fetches', 'Bash':'shell_calls'}


def diagnostic(category, text):
    if not isinstance(text,str):
        return ''
    text = text[:2048].strip()
    if category=='shell_calls':
        known = failure_kind(text)
        if known!='unknown':
            return known
        # A command's own exit diagnostic is not a host refusal.
        first = text.partition('\n')[0][:512].lower()
        if not re.search(r'\b(?:exit(?:ed with)? (?:code|status)|returned code)\b',first):
            if re.search(r'\bbash\b.{0,100}\bnot\b.{0,60}\bcode mode\b',first):
                return 'host_mode'
    if re.search(r'(?i)\b(?:inputvalidationerror|(?:input |parameter )?validation failed|missing required parameter)\b',text):
        return 'validation'
    if category=='write_attempts':
        if re.search(r'(?i)\bparallel\b',text) and re.search(r'(?i)\bmust\b',text):
            return 'parallel'
        if re.search(r'(?i)\b(?:has not been read|not read yet)\b',text):
            return 'read_required'
        if re.search(r'(?i)\bfile has been modified\b',text):
            return 'file_changed'
    if re.search(r'(?i)\b(?:sibling tool|parallel tool call)\b',text):
        return 'parallel'
    return ''


def structured_source(category, result, target):
    # A matching payload is evidence of a response, not a durable write.
    if category=='write_attempts' and target and target==result.get('filePath'):
        patch = result.get('structuredPatch')
        if isinstance(patch,list) and patch and all(isinstance(h,dict) for h in patch):
            return 'matched_patch'
        if result.get('type')=='create' and isinstance(result.get('content'),str):
            return 'matched_create'
    if category=='read_calls' and isinstance(result.get('file'),dict):
        return 'file_payload'
    return 'missing_status'


def native_result(event, category, success, target, output):
    """Never attach outer evidence to a batch or an unmatched result."""
    content = event['message']['content']
    outer = event.get('toolUseResult')
    result = outer if len(content)==1 and isinstance(outer,dict) else {}
    votes = {}
    if success is not None:
        votes['is_error'] = success
    for field,positive in (('success',True),('isError',False)):
        if isinstance(result.get(field),bool):
            votes[field] = result[field] is positive
    reason = ''
    if category=='web_fetches':
        code = result.get('code')
        if type(code) is int and 200<=code<=599 and not 300<=code<400:
            votes['http'] = code<300
    if category=='shell_calls':
        if result.get('interrupted') is True or result.get('processStarted') is False or result.get('signal'):
            votes['process'] = False
            if result.get('processStarted') is False:
                reason = 'not_started'
            elif result.get('interrupted') is True or result.get('signal')=='SIGINT':
                reason = 'interrupted'
        if type(result.get('exitCode')) is int:
            votes['exit_code'] = result['exitCode']==0
            if not reason and result['exitCode']==130:
                reason = 'interrupted'
    if False in votes.values():
        source = next(k for k,v in votes.items() if not v)
        detail = result.get('stderr') or (content[0].get('content') if len(content)==1 else output)
        if not reason and type(result.get('exitCode')) is not int:
            reason = diagnostic(category,detail)
        if reason:
            layer = {'host_mode':'host','not_started':'launch','interrupted':'command'}.get(reason,'tool')
        else:
            layer = 'unknown'
            if votes.get('exit_code') is False:
                layer = 'command'
            elif votes.get('http') is False:
                layer = 'network'
            if result.get('stderr'):
                reason = failure_kind(result['stderr'])
                if reason=='unknown':
                    reason = ''
        return Result(False,source,reason,True in votes.values(),layer)
    if category in ('read_calls','write_attempts') and target:
        for payload in (result,result.get('file')):
            if isinstance(payload,dict) and 'filePath' in payload and payload['filePath']!=target:
                return Result(None,'target_mismatch',conflict=True)
    if votes:
        return Result(True,next(iter(votes)))
    if len(content)!=1:
        return Result(None,'batch_without_status')
    return Result(None,structured_source(category,result,target))


def user_text(event, text):
    """Native message text may include injected context. Only use a human prompt."""
    if 'toolUseResult' in event:
        return [('gap',)]
    if event.get('_native_cli'):
        prompt = event.get('humanInput')
        if (event.get('origin',{}).get('kind') != 'human' or not isinstance(prompt,dict)
                or prompt.get('mode') != 'prompt'):
            return [('gap',)]
        text = prompt.get('text')
    return [('input',text)] if isinstance(text,str) and text.strip() else [('gap',)]


def supports_compaction(event):
    return bool(event.get('_native_cli') and (
        event.get('isCompactSummary') is True or
        (event.get('type')=='system' and event.get('subtype')=='compact_boundary')))


def identifier(value):
    return value if isinstance(value,str) and value.strip() else ''


def normalize(event):
    kind = event.get('type')
    native = event.get('_native_cli')
    if native and kind=='system' and event.get('subtype')=='compact_boundary':
        meta = event.get('compactMetadata')
        meta = meta if isinstance(meta,dict) else {}
        trigger = meta.get('trigger')
        marker = Boundary(identity=identifier(event.get('uuid')),
                          trigger=trigger if trigger in ('auto','manual') else 'unknown',
                          before=meta.get('preTokens'),after=meta.get('postTokens'))
        return [('compaction',marker)]
    if kind=='user' and event.get('isCompactSummary') is True:
        if not native:
            return [('gap',)]
        return [('compact_summary',identifier(event.get('parentUuid')),identifier(event.get('uuid')))]
    if kind == 'result' and isinstance(event.get('is_error'),bool):
        return [('end', not event['is_error'])]
    if kind == 'error':
        return [('error',)]
    if kind not in ('assistant','user'):
        return [('gap',)]
    if event['message'].get('role',kind) != kind or event.get('isMeta'):
        return [('gap',)]
    content = event['message']['content']
    if kind == 'user' and isinstance(content,str):
        return user_text(event,content)
    if not isinstance(content,list):
        return [('gap',)]
    rows = []
    for item in content:
        typ = item.get('type')
        if kind == 'user' and typ == 'text' and len(content)==1:
            return user_text(event,item.get('text'))
        elif kind == 'assistant' and typ == 'tool_use':
            name = item.get('name')
            key = TOOLS.get(name,'unclassified_calls')
            rows.append(('call',item.get('id'),key,name,item.get('input')))
        elif kind == 'user' and typ == 'tool_result':
            error = item.get('is_error')
            output = item.get('content')
            result = event.get('toolUseResult')
            if len(content)==1 and isinstance(result,dict):
                output = result.get('stdout',output)
            success = not error if isinstance(error,bool) else None
            rows.append(('result',item.get('tool_use_id'),success,output))
        elif native and kind == 'assistant' and typ in ('thinking','text'):
            continue
        else:
            rows.append(('gap',))
    if native and kind == 'assistant' and event['message'].get('stop_reason') == 'end_turn':
        rows.append(('end', True))
    return rows

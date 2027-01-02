"""Normalize recognized Codex events. Never infer shell side effects."""
import re
from urllib.parse import unquote, urlsplit


from ..segments import Boundary


def supports_compaction(event):
    return True


def is_subagent(source):
    return source == 'subagent' or (isinstance(source,dict) and 'subagent' in source)


def completed_item(event):
    body = event.get('payload',{})
    if event.get('type')=='event_msg' and body.get('type')=='item_completed':
        return body['item']
    return {}


def local_path(value):
    if not isinstance(value,str) or not value.startswith('file:'):
        return value
    uri = urlsplit(value)
    if uri.netloc not in ('','localhost') or uri.query or uri.fragment:
        raise ValueError('invalid local workspace')
    return unquote(uri.path,errors='strict')


def user_rows(content):
    # Never use model-facing response_item messages as a source of user text.
    texts, skills = [], []
    for part in content:
        if part.get('type')=='text' and isinstance(part.get('text'),str):
            texts.append(part['text'])
        elif part.get('type')=='skill' and isinstance(part.get('name'),str):
            skills.append(('selection',part['name']))
    return ([('input','\n'.join(texts))] if texts or skills else [('gap',)]) + skills


EXIT_HEADER = re.compile(r'(?:Chunk ID: [^\n]*\n)?Wall time: [^\n]*\nProcess exited with code (\d+)\n'
                         r'(?:Original token count: \d+\n)?Output:\n')


def interrupted(event):
    item = completed_item(event) or event.get('item',{})
    if isinstance(item,dict) and item.get('type') in ('CommandExecution','command_execution'):
        code = item.get('exit_code')
    else:
        value = event.get('payload',{}).get('output')
        if isinstance(value,str):
            match = EXIT_HEADER.match(value)
            return bool(match and match[1]=='130')
        code = value.get('exit_code') if isinstance(value,dict) else None
    return type(code) is int and code==130


def output(event):
    value = event.get('payload',{}).get('output')
    if isinstance(value,dict):
        code = value.get('exit_code')
        success = value.get('success') if isinstance(value.get('success'),bool) else None
        if type(code) is int:
            success = code==0 and success is not False
        return success, value.get('stdout',value.get('output',value))
    if isinstance(value,str):
        match = EXIT_HEADER.match(value)
        if match:
            return match[1]=='0', value[match.end():]
    return None, value


def item_rows(item, finished):
    if not isinstance(item.get('id'),str) or not item['id']:
        return [('other',)]
    ident = ('item',item['id'])
    status = item.get('status')
    if item.get('type') in ('CommandExecution','command_execution'):
        args = {key:item[key] for key in ('command','cwd') if key in item}
        rows = [('call',ident,'shell_calls','shell',args)]
        if finished:
            code = item.get('exit_code')
            success = code==0 if type(code) is int else None
            rows.append(('result',ident,False if status=='failed' else success,item.get('aggregated_output')))
        return rows
    if item.get('type') in ('FileChange','file_change'):
        changes = item.get('changes')
        if isinstance(changes,dict):
            targets = tuple(changes)
        elif isinstance(changes,list):
            targets = tuple(change.get('path') for change in changes if isinstance(change,dict))
        else:
            targets = ()
        rows = [('call',ident,'write_attempts',targets)]
        if finished:
            rows.append(('result',ident,{'completed':True,'failed':False}.get(status),None))
        return rows
    return [('other',)]


def normalize(event):
    kind = event.get('type')
    body = event.get('payload', {})
    typ = body.get('type')
    if kind=='event_msg' and typ=='item_completed':
        item = completed_item(event)
        category = item.get('type')
        if category=='UserMessage':
            return user_rows(item['content'])
        if category=='ContextCompaction':
            return [('compaction',Boundary(representation='item'))]
        if category in ('Reasoning','AgentMessage'):
            return []
        if category in ('CommandExecution','FileChange'):
            return item_rows(item,True)
        return [('gap',)]
    if kind=='compacted':
        return [('compaction',Boundary(representation='record'))]
    if (kind in ('token_usage_record','world_state') or
            (kind=='event_msg' and typ in ('token_count','thread_settings_applied','raw_response_completed')) or
            (kind=='response_item' and typ in ('reasoning','message','additional_tools'))):
        return []
    if kind == 'event_msg' and typ == 'user_message':
        return [('input', body.get('message'))]
    if kind in ('turn.completed','turn.failed') or (kind=='event_msg' and typ in ('task_complete','turn_aborted')):
        return [('end', kind == 'turn.completed' or typ == 'task_complete')]
    if kind == 'error' or typ == 'error':
        return [('error',)]
    if kind == 'response_item' and typ in ('function_call','custom_tool_call'):
        if typ=='custom_tool_call' and body.get('name')=='exec':
            return [('wrapper',body.get('call_id'))]
        key = {'apply_patch':'write_attempts','spawn_agent':'subtasks',
               'request_user_input':'questions','request_user_input_async':'questions',
               'exec_command':'shell_calls','shell':'shell_calls','shell_command':'shell_calls'}
        return [('call',body.get('call_id'),key.get(body.get('name'),'unclassified_calls'),
                 body.get('name'), body.get('arguments',body.get('input')))]
    if kind == 'response_item' and typ in ('function_call_output','custom_tool_call_output'):
        return [('result',body.get('call_id'),*output(event))]
    if kind in ('item.started','item.completed'):
        return item_rows(event['item'],kind=='item.completed')
    if kind == 'turn.started' or typ == 'task_started':
        return [('start',)]
    return [] if kind in ('thread.started','turn_context') else [('gap',)]

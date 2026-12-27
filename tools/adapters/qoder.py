"""Experimental subset of explicitly attributed Qoder stream records."""
def normalize(event):
    kind = event.get('type')
    if kind == 'result' and isinstance(event.get('is_error'),bool):
        return [('end', not event['is_error'])]
    if kind == 'error':
        return [('error',)]
    if kind not in ('assistant','user'):
        return [('gap',)]
    if event['message'].get('role',kind) != kind or event.get('isMeta'):
        return [('gap',)]
    content = event['message']['content']
    if kind == 'user' and isinstance(content,str) and 'toolUseResult' not in event:
        return [('input',content)]
    if not isinstance(content,list):
        return [('gap',)]
    rows = []
    for item in content:
        typ = item.get('type')
        if kind == 'user' and typ == 'text' and len(content)==1 and 'toolUseResult' not in event:
            rows.append(('input',item.get('text')))
        elif kind == 'assistant' and typ == 'tool_use':
            name = item.get('name')
            key = {'Edit':'write_attempts','Write':'write_attempts','MultiEdit':'write_attempts',
                   'Task':'subtasks','AskUserQuestion':'questions'}.get(name,'unclassified_calls')
            rows.append(('call',item.get('id'),key,name,item.get('input')))
        elif kind == 'user' and typ == 'tool_result':
            error = item.get('is_error')
            rows.append(('result',item.get('tool_use_id'),not error if isinstance(error,bool) else None))
        else:
            rows.append(('gap',))
    return rows

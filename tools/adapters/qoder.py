"""Qoder IDE, captured streams and explicitly attributed CLI main logs."""
METADATA = {'workspace-directories', 'runtime-config', 'active-leaf', 'last-prompt'}
TOOLS = {'Edit':'write_attempts', 'Write':'write_attempts', 'MultiEdit':'write_attempts',
         'Task':'subtasks', 'AskUserQuestion':'questions', 'WebSearch':'web_searches',
         'WebFetch':'web_fetches', 'Bash':'shell_calls'}


def native_result(event, category, success):
    """Only associate the outer result with a single matched tool response."""
    result = event.get('toolUseResult')
    if success is False or not isinstance(result, dict) or len(event['message']['content']) != 1:
        return success
    if category == 'web_fetches':
        code = result.get('code')
        if type(code) is int and 400 <= code <= 599:
            return False
        if type(code) is int and 200 <= code < 300:
            return True
    if category == 'shell_calls':
        if result.get('interrupted') is True or result.get('processStarted') is False or result.get('signal'):
            return False
        if type(result.get('exitCode')) is int:
            return result['exitCode'] == 0
    return success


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


def normalize(event):
    kind = event.get('type')
    native = event.get('_native_cli')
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

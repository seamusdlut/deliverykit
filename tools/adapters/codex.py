"""Normalize recognized Codex events. Never infer shell side effects."""
def normalize(event):
    kind = event.get('type')
    body = event.get('payload', {})
    typ = body.get('type')
    if kind == 'event_msg' and typ == 'user_message':
        return [('input', body.get('message'))]
    if kind in ('turn.completed','turn.failed') or (kind=='event_msg' and typ in ('task_complete','turn_aborted')):
        return [('end', kind == 'turn.completed' or typ == 'task_complete')]
    if kind == 'error' or typ == 'error':
        return [('error',)]
    if kind == 'response_item' and typ in ('function_call','custom_tool_call'):
        key = {'apply_patch':'write_attempts','spawn_agent':'subtasks',
               'request_user_input':'questions','request_user_input_async':'questions'}
        return [('call',body.get('call_id'),key.get(body.get('name'),'unclassified_calls'),
                 body.get('name'), body.get('arguments',body.get('input')))]
    if kind == 'response_item' and typ in ('function_call_output','custom_tool_call_output'):
        output = body.get('output')
        return [('result',body.get('call_id'),output.get('success') if isinstance(output,dict) else None)]
    if kind in ('item.started','item.completed'):
        item = event['item']
        if item.get('type') != 'file_change' or not isinstance(item.get('id'),str) or not item['id']:
            return [('other',)]
        ident = ('item',item['id'])
        rows = [('call',ident,'write_attempts')]
        if kind == 'item.completed':
            rows.append(('result',ident,{'completed':True,'failed':False}.get(item.get('status'))))
        return rows
    if kind == 'turn.started' or typ == 'task_started':
        return [('start',)]
    return [] if kind in ('thread.started','turn_context') else [('gap',)]

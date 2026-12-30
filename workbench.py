"""Same-source management view for the existing popup and business managers."""
import json
import time
from pathlib import Path


ROOT = Path(__file__).resolve().parent


def version():
    return json.loads((ROOT / 'extension/manifest.json').read_text('utf-8'))['version']


def ui_state(service):
    s = service.state
    with s.lock:
        connected = bool(s.binding and s.last_poll and time.time() - s.last_poll < 8)
        binding = dict(s.binding) if connected else None
        busy = any(c['status'] in ('pending', 'sent') and c['expires'] > time.time() for c in s.commands.values())
        workflow = bool(s.workflow_owner) or s.background_active()
    try:
        page = json.loads((s.directory / 'latest.json').read_text('utf-8'))['page']
    except (OSError, ValueError, KeyError):
        page = None
    run = service.assistant.decorate(service.search.view())
    return {'version': version(), 'paired': True, 'binding': binding, 'connected': connected,
            'busy': busy, 'workflow_active': workflow, 'snapshot': page, 'ui_warning': '',
            'message': '连接由扩展明确控制；本机管理页不会改绑标签页。',
            'search': {'run': run, 'filters': s.filter_catalog},
            'assistant': {'assistant': service.assistant.view(), 'inquiries': service.inquiries.view(),
                          'outreach': service.outreach.view(), 'workflow_active': workflow}}


def status(service):
    s = service.state
    with s.lock:
        connected = bool(s.binding and s.last_poll and time.time() - s.last_poll < 8)
        tasks = [{'id': c['id'], 'state': c['status'], 'summary': c['action']}
                 for c in list(s.commands.values())[-30:]]
        busy = bool(s.workflow_owner) or s.background_active() or any(t['state'] in ('pending', 'sent') for t in tasks)
    for label, manager in [('查找', service.search), ('问询', service.outreach)]:
        run = manager.view()
        if run.get('id'):
            tasks.append({'id': run['id'], 'state': run['status'], 'summary': label})
            busy = busy or run['status'] in ('running', 'stopping')
    return {'version': version(), 'connected': connected, 'busy': busy, 'tasks': tasks}


def action(service, name, args, stop_task, stop_all):
    if not isinstance(args, dict):
        raise ValueError('操作参数须为对象')
    if name in ('state', 'search_state', 'assistant_state') and not args:
        pass
    elif name == 'outreach_start' and {'profile'} <= set(args) <= {'profile', 'question_focus'}:
        service.outreach.start(args['profile'], args.get('question_focus', ''))
    elif name == 'search_start':
        values = dict(args)
        if values.pop('analyze', False) is not False:
            raise ValueError('本界面只查找不会自动调用模型')
        service.search.start(values)
    elif name == 'stop_task' and not args:
        result = stop_task(service)
        if not result['stopped']:
            raise ValueError('部分组件未停止，请核对诊断')
    elif name == 'stop' and not args:
        stop_all(service)
        with service.state.lock:
            service.state.poll({'binding': None, 'busy': True})
    else:
        raise ValueError('请在扩展明确连接或配对Boss；本机页面不能隐式接管或执行普通发送指令')
    return ui_state(service)

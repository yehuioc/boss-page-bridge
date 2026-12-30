"""Allowlisted support report, with no page, draft, grant or chat content."""
import json
import time
from pathlib import Path


def component_summary(name, value):
    result={k:value[k] for k in ('status','message','error_code','completed','model_error_code','model_message','persistence_error') if k in value}
    if name=='search':result['candidate_count']=len(value.get('candidates',{}))
    if name=='assistant':result['result_count']=len(value.get('results',{}))
    if name=='inquiries':
        result['batches']=[{'id':b['id'],'status':b['status'],'error_code':b.get('error_code'),
            'items':[{k:i[k] for k in ('id','status','stage','error_code') if k in i} for i in b['items']]}
            for b in value.get('batches',[])[-12:]]
    return result


def report(directory, browser=None, components=None):
    directory=Path(directory)
    result={'generated_at':time.time(),'source':'live_service' if components is not None else 'last_saved_files',
            'browser':browser or {'connected':None,'error_code':'BRIDGE_UNREACHABLE'},'components':{}}
    for name,relative in [('search','search/latest.json'),('assistant','assistant/state.json'),('inquiries','inquiries/state.json')]:
        try:
            value=components[name]() if components is not None else json.loads((directory/relative).read_text('utf-8'))
            result['components'][name]=component_summary(name,value)
        except Exception:
            result['components'][name]={'status':'unavailable','error_code':'DIAGNOSTIC_COMPONENT_FAILED'}
    try:
        entries=json.loads((directory/'diagnostics.json').read_text('utf-8'))[-30:]
        result['diagnostics']=[{k:e[k] for k in ('code','phase','message','time','persistence_error') if k in e} for e in entries]
    except (OSError,ValueError,TypeError):
        result['diagnostics']=[]
        if (directory/'diagnostics.json').exists():result['diagnostics_error_code']='DIAGNOSTIC_READ_FAILED'
    return result

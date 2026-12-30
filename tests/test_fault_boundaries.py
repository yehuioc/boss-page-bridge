"""Failure injection at module handoffs; no Boss or external model requests."""
import json
import tempfile
import unittest
import io
import threading
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from assistant import AssistantManager, DEFAULT_TEMPLATE, SubscriptionModel
from assistant import material,validate_result
from diagnostics import report
from errors import BridgeError
from outreach import validate_greeting
from inquiries import InquiryManager
from job_search import SearchManager
from storage import write_json
from test_assistant_inquiries import Search, Transport, CANDIDATE, model_result
from test_search import Fake, DEFAULT_PROFILE
import control

ROOT=Path(__file__).resolve().parents[1]


class LeaseFake(Fake):
    def __init__(self):super().__init__();self.owner=False
    def acquire(self):
        if self.owner:raise ValueError('busy')
        self.owner=True
    def release(self):super().release();self.owner=False


class FaultBoundaryTests(unittest.TestCase):
    def setUp(self):
        (ROOT/'private').mkdir(exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=ROOT/'private');self.root=Path(self.temp.name)
    def tearDown(self):self.temp.cleanup()

    def test_atomic_write_failure_preserves_previous_record_and_has_stable_error_code(self):
        path=self.root/'original.json';write_json(path,{'original':True})
        with patch.object(Path,'replace',side_effect=OSError('synthetic disk full')):
            with self.assertRaises(BridgeError) as found:write_json(path,{'new':True})
        self.assertEqual(found.exception.code,'STORAGE_WRITE_FAILED')
        self.assertEqual(json.loads(path.read_text('utf-8')),{'original':True})

    def test_search_initial_save_failure_releases_lease_without_starting_browser_work(self):
        transport=LeaseFake();manager=SearchManager(self.root,transport)
        with patch.object(manager,'_save',side_effect=BridgeError('STORAGE_WRITE_FAILED','合成写入失败')):
            with self.assertRaises(BridgeError):manager.start(DEFAULT_PROFILE)
        self.assertFalse(transport.owner);self.assertEqual(transport.calls,[])
        self.assertEqual(manager.view()['error_code'],'STORAGE_WRITE_FAILED')

    def test_search_runtime_save_failure_still_releases_lease_and_does_not_start_model(self):
        transport=LeaseFake();manager=SearchManager(self.root,transport);original=transport.command;models=[]
        def broken(*args):
            manager._save=lambda:(_ for _ in ()).throw(BridgeError('STORAGE_WRITE_FAILED','合成运行写入失败'))
            return original(*args)
        transport.command=broken;manager.start(DEFAULT_PROFILE,on_complete=lambda run:models.append(run));manager.thread.join(3)
        self.assertFalse(manager.thread.is_alive());self.assertFalse(transport.owner);self.assertEqual(models,[])
        self.assertEqual(manager.view()['error_code'],'STORAGE_WRITE_FAILED')

    def inquiry(self):
        transport=Transport();assistant=AssistantManager(self.root,Search())
        manager=InquiryManager(self.root,Search(),transport,assistant);transport.manager=manager
        manager.prepare([],DEFAULT_TEMPLATE,True);manager.thread.join(2)
        return transport,manager,manager.data['batches'][-1]

    def test_approval_save_failure_releases_lease_and_never_dispatches_a_send(self):
        transport,manager,batch=self.inquiry()
        with patch.object(manager,'_save',side_effect=BridgeError('STORAGE_WRITE_FAILED','合成写入失败')):
            with self.assertRaises(BridgeError):manager.approve(batch['id'],batch['revision'])
        self.assertIsNone(transport.owner);self.assertNotIn('inquiry_send',transport.calls)
        self.assertEqual(batch['status'],'paused')

    def test_attempt_log_failure_never_creates_a_send_permit_or_blocks_future_browsing(self):
        transport,manager,batch=self.inquiry();original=manager._save
        def fail_attempts():
            if batch['items'][0]['attempts']:raise BridgeError('STORAGE_WRITE_FAILED','合成尝试记录失败')
            original()
        manager._save=fail_attempts;manager.approve(batch['id'],batch['revision']);manager.thread.join(3)
        item=batch['items'][0]
        self.assertEqual(item['status'],'not_sent');self.assertEqual(item['attempts'][-1]['status'],'not_dispatched')
        self.assertEqual(item['error_code'],'STORAGE_WRITE_FAILED');self.assertIsNone(transport.owner)
        self.assertEqual(manager.grants,{});self.assertNotIn('inquiry_send',transport.calls)

    def test_support_report_excludes_all_content_and_credentials_even_when_another_component_breaks(self):
        marker='MUST_NOT_EXPORT_PRIVATE_CONTENT'
        search={'status':'done','candidates':{'url':{'description':marker}},'profile':{'secret':marker}}
        inquiry={'status':'paused','template':marker,'batches':[{'id':'batch','status':'paused','items':[
            {'id':'item','status':'uncertain','stage':'question','text':marker,'identity':{'hr':marker},'attempts':[{'grant':marker}]}]}]}
        def broken():raise ValueError(marker)
        value=report(self.root,{'connected':True},{'search':lambda:search,'assistant':broken,'inquiries':lambda:inquiry})
        self.assertNotIn(marker,json.dumps(value));self.assertEqual(value['components']['search']['candidate_count'],1)
        self.assertEqual(value['components']['assistant']['error_code'],'DIAGNOSTIC_COMPONENT_FAILED')
        write_json(self.root/'search/latest.json',search);write_json(self.root/'inquiries/state.json',inquiry)
        offline=report(self.root);self.assertEqual(offline['source'],'last_saved_files')
        self.assertIsNone(offline['browser']['connected']);self.assertNotIn(marker,json.dumps(offline))

    def test_subscription_environment_cannot_silently_use_api_keys(self):
        with patch.dict('os.environ',{'OPENAI_API_KEY':'synthetic-secret','CODEX_API_KEY':'synthetic-secret','OPENAI_BASE_URL':'https://example.invalid'}):
            env=SubscriptionModel.environment()
        for key in ('OPENAI_API_KEY','CODEX_API_KEY','OPENAI_BASE_URL'):self.assertNotIn(key,env)

    def test_stop_during_subscription_auth_never_starts_the_model_process(self):
        model=SubscriptionModel(self.root);cancel=threading.Event()
        def auth():cancel.set();return {'ready':True}
        with patch.object(model,'auth',side_effect=auth),patch('subprocess.Popen') as process:
            with self.assertRaises(BridgeError) as found:model.analyze([material(CANDIDATE)],cancel)
        self.assertEqual(found.exception.code,'USER_STOPPED');process.assert_not_called()

    def test_subscription_429_stops_the_still_running_process_without_retry(self):
        model=SubscriptionModel(self.root);cancel=threading.Event()
        class Process:
            def __init__(self):self.stdin=io.BytesIO();self.returncode=None;self.killed=False
            def poll(self):return self.returncode
            def kill(self):self.killed=True;self.returncode=-1
            def wait(self,timeout):return self.returncode
        process=Process()
        def spawn(*args,**kwargs):
            kwargs['stdout'].write(b'{"type":"error","message":"last status 429 Too Many Requests"}\n')
            kwargs['stdout'].flush();return process
        with patch.object(model,'auth',return_value={'ready':True}),patch('subprocess.Popen',side_effect=spawn) as spawn_mock:
            with self.assertRaises(BridgeError) as found:model.analyze([material(CANDIDATE)],cancel)
        self.assertEqual(found.exception.code,'MODEL_RATE_LIMITED');self.assertTrue(process.killed)
        self.assertEqual(spawn_mock.call_count,1)

    def test_rate_limit_parser_ignores_content_and_incomplete_events(self):
        path=self.root/'events.jsonl'
        path.write_text('{"type":"item.completed","text":"HTTP 429"}\n{"type":"error","message":',encoding='utf-8')
        SubscriptionModel.check_rate_limit(path)

    def test_greeting_file_alone_or_another_accounts_proof_cannot_authorize_outreach(self):
        path=self.root/'greeting-confirmed.json';write_json(path,{})
        with self.assertRaises(BridgeError):validate_greeting(self.root,'合成账号')
        proof={'account':'合成账号','text':'您好[愉快]','source':'current_greeting_after_reload','confirmed_at':1}
        write_json(path,proof);validate_greeting(self.root,'合成账号')
        for account in ('其他合成账号',None):
            with self.assertRaises(BridgeError):validate_greeting(self.root,account)
        write_json(path,{**proof,'text':'我是28年毕业生'})
        with self.assertRaises(BridgeError):validate_greeting(self.root,'合成账号')

    def test_typed_preclick_refusal_survives_error_prefixes_and_keeps_send_definitely_unsent(self):
        transport,manager,batch=self.inquiry();original=transport.command
        def fail(action,args,cancel):
            if action=='inquiry_send':raise BridgeError('INQUIRY_NOT_CLICKED','[INQUIRY_NOT_CLICKED] 发送前未点击：合成按钮不可用')
            return original(action,args,cancel)
        transport.command=fail;manager.approve(batch['id'],batch['revision']);manager.thread.join(2)
        self.assertEqual(batch['items'][0]['status'],'not_sent')
        self.assertEqual(batch['items'][0]['attempts'][-1]['outcome'],'not_clicked')
        self.assertEqual(transport.messages,[]);self.assertIsNone(transport.owner)

    def test_a_later_model_group_failure_preserves_previous_valid_results(self):
        sources=[]
        for n in range(5):
            source=material(CANDIDATE);source['url']=f'https://www.zhipin.com/job_detail/synthetic{n}.html';sources.append(source)
        class Partial:
            def analyze(self,group,cancel):
                if group[0]['url'].endswith('synthetic4.html'):raise BridgeError('MODEL_FAILED','合成后续分组失败')
                return validate_result({'items':[model_result(s)['items'][0] for s in group]},group)
        manager=AssistantManager(self.root,Search(),Partial());manager.start_sources(sources);manager.thread.join(2)
        value=manager.view();self.assertEqual(value['error_code'],'MODEL_FAILED');self.assertEqual(len(value['results']),4)
        self.assertNotIn(sources[4]['url'],value['results'])

    def test_offline_diagnostic_command_writes_a_bounded_report_without_starting_services(self):
        write_json(self.root/'private/search/latest.json',{'status':'paused','candidates':{'job':{'description':'PRIVATE_JD_SENTINEL'}}})
        output=io.StringIO()
        with (patch.object(control,'ROOT',self.root),patch.object(control,'call',side_effect=OSError('offline')),
              patch('sys.argv',['control.py','diagnose']),redirect_stdout(output)):
            control.main()
        path=self.root/'private/diagnostic-report.json';self.assertIn(str(path),output.getvalue())
        value=json.loads(path.read_text('utf-8'));self.assertEqual(value['source'],'last_saved_files')
        self.assertNotIn('PRIVATE_JD_SENTINEL',json.dumps(value));self.assertIsNone(value['browser']['connected'])


if __name__=='__main__':unittest.main()

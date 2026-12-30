"""Synthetic multi-recipient acceptance through real HTTP, leases and grants.

The browser simulator supplies page observations, not a live Boss account. The
search, persistence, model validation, approval and inquiry managers are real.
"""
import copy
import http.client
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

from assistant import validate_result
from inquiries import InquiryManager
from errors import BridgeError
import server

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = 'chrome-extension://' + 'b' * 32
PROFILE = {'keywords': ['合成内容运营'], 'city': '全国', 'remote': True, 'part_time': True,
           'education': '本科', 'experience_years': 0, 'limit': 3, 'filters': {}}
TEXT = '您好，请问支持远程兼职吗，是否接受无经验新人？'
URLS = [f'https://www.zhipin.com/job_detail/synthetic{i}.html' for i in range(3)]


class Model:
    def analyze(self, sources, cancel):
        return validate_result({'items': [
            {'url': s['url'], 'decision': 'keep' if s['hr_replies'] else 'ask_hr',
             'summary': '整理内容资料；办公安排需核对。', 'reason': '以原文和对应 HR 回复判断。',
             'evidence': [{'source': 'hr' if s['hr_replies'] else 'jd',
                           'quote': s['hr_replies'][0]['text'] if s['hr_replies'] else s['jd']['description'],
                           'meaning': '已知工作内容或安排'}], 'unknowns': [], 'questions': ['是否支持远程兼职？']}
            for s in sources]}, sources)


class BatchWorkflowTests(unittest.TestCase):
    def setUp(self):
        (ROOT/'private').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT/'private')
        self.service = server.make_server(0, self.temp.name)
        self.service.assistant.model = Model()
        self.http = threading.Thread(target=self.service.serve_forever, daemon=True); self.http.start()
        self.token = self.request('/pair', {'code': self.service.state.code}, token=False)['token']
        self.binding = {'tab_id': 7, 'session': 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb', 'url': 'https://www.zhipin.com/web/geek/jobs'}
        self.poll = {'binding': self.binding, 'busy': False, 'version': server.workbench.version(), 'server_id': self.service.state.server_id}
        self.request('/poll', self.poll)
        self.url = self.binding['url']; self.history = []; self.selected = 0; self.mode = 'list'
        self.messages = {i: [] for i in range(3)}
        self.contacts = []; self.sends = []; self.fail_index = None; self.stop_index = None; self.duplicate = False
        self.change_jd = False; self.changed_index = None; self.errors = []; self.finished = threading.Event()
        self.browser = threading.Thread(target=self.pump, daemon=True); self.browser.start()

    def tearDown(self):
        self.finished.set(); self.browser.join(3)
        if self.service.inquiries.thread and self.service.inquiries.thread.is_alive():
            self.service.inquiries.stop(); self.service.inquiries.thread.join(3)
        self.service.shutdown(); self.service.server_close(); self.http.join(2); self.temp.cleanup()
        self.assertEqual(self.errors, [])

    def request(self, path, body, token=True, controller=False, code=200):
        c = http.client.HTTPConnection('127.0.0.1', self.service.server_port, timeout=3)
        headers = {'Content-Type': 'application/json'}
        if controller:
            headers['Authorization'] = 'Bearer ' + self.service.state.control_key
        else:
            headers['Origin'] = ORIGIN
            if token: headers['Authorization'] = 'Bearer ' + self.token
        try:
            c.request('POST', path, json.dumps(body), headers); r = c.getresponse(); value = json.loads(r.read())
            self.assertEqual(r.status, code, (path, value)); return value
        finally:
            c.close()

    def identity(self, i):
        person = 0 if self.duplicate else i
        return {'hr': f'合成 HR {person}', 'company': '合成公司',
                'avatar': f'https://img.bosszhipin.com/avatar/synthetic{person}.jpeg',
                'job_title': f'合成内容运营 {i}', 'job_url': URLS[i]}

    def job(self, i):
        return {'url': URLS[i], 'layout': 'detail_page', 'title': f'合成内容运营 {i}', 'company': '合成公司',
                'salary_raw': None, 'salary': None, 'salary_status': 'unknown', 'location': '全国',
                'education': '本科', 'experience': '经验不限', 'duties': None, 'requirements': None,
                'description': '负责整理内容资料。' + ('工作地点变更。' if self.change_jd or self.changed_index == i else ''),
                'warnings': [], 'captured_at': '2020-01-01T00:00:00Z'}

    def page(self):
        convo = None; recruiter = None
        if self.mode == 'chat':
            convo = {'identity': self.identity(self.selected), 'identity_complete': True,
                     'messages': copy.deepcopy(self.messages[self.selected]), 'composer_empty': True,
                     'editor_available': True, 'send_available': True, 'truncated': False}
        if self.mode in ('detail', 'greeting'):
            recruiter = {'identity': self.identity(self.selected), 'contact_label': '立即沟通', 'default_greeting': True}
        return {'url': self.url, 'navigation_url': self.url, 'title': '合成页面', 'text': '合成职位描述', 'truncated': False,
                'links': [], 'frames': 0, 'ready': 'complete', 'captured_at': '2020-01-01T00:00:00Z', 'scope': 'top_frame_rendered_dom',
                'job': self.job(self.selected) if self.mode == 'detail' else None,
                'browser': {'key': 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb',
                            'controls': [{'ref': 'c0', 'kind': 'filter', 'label': '城市：全国', 'href': None, 'value': None}]},
                'jobs': [{'url': u, 'text': f'合成内容运营 {i}'} for i, u in enumerate(URLS)] if self.mode == 'list' else [],
                'interaction': {'conversation': convo, 'recruiter': recruiter, 'greeting_visible': self.mode == 'greeting'}}

    def pump(self):
        try:
            while not self.finished.wait(.01):
                with self.service.state.lock:
                    if self.service.state.binding is None: continue
                command = self.request('/poll', self.poll)['command']
                if not command: continue
                a, args = command['action'], command['args']; error = None
                if a in ('open_job', 'navigate'):
                    self.history.append(self.url); self.url = args['url']
                    self.mode = 'detail' if '/job_detail/' in self.url else 'list'
                    if self.mode == 'detail': self.selected = URLS.index(self.url)
                    elif 'city' not in parse_qs(urlsplit(self.url).query): self.url += '?city=100010000'
                elif a == 'back':
                    self.url = self.history.pop(); self.mode = 'list'
                elif a.startswith('inquiry_'):
                    self.request('/inquiries/permit', {'id': command['id'], 'session': command['session']})
                    # Every action has a durable attempt and exactly one permit.
                    self.request('/inquiries/permit', {'id': command['id'], 'session': command['session']}, code=400)
                    if a == 'inquiry_contact':
                        self.contacts.append(self.selected); self.mode = 'greeting'
                        self.messages[self.selected].append({'id': f'greet-{self.selected}', 'direction': 'me', 'text': '合成默认招呼', 'failed': False})
                    elif a == 'inquiry_continue':
                        self.mode = 'chat'; self.url = 'https://www.zhipin.com/web/geek/chat'
                    elif a == 'inquiry_send':
                        self.sends.append(self.selected)
                        self.messages[self.selected].append({'id': f'question-{self.selected}', 'direction': 'me', 'text': args['text'], 'failed': False})
                        if self.selected == self.fail_index: error = '发送后连接异常，结果不确定'
                        if self.selected == self.stop_index:
                            self.service.inquiries.stop(); continue
                if not error:
                    self.request('/snapshot', {**self.page(), 'binding_session': command['session'], 'command_id': command['id']})
                self.request('/result', {'id': command['id'], 'session': command['session'], 'error': error})
        except Exception as e:
            self.errors.append(repr(e))

    def join(self, manager):
        manager.thread.join(10); self.assertFalse(manager.thread.is_alive(), manager.view())
        self.assertEqual(self.errors, [])

    def collect_analyze_prepare(self):
        self.request('/search/start', {**PROFILE, 'analyze': True}, controller=True)
        # A rejected concurrent start must not replace the running task's
        # model-completion callback or silently disable its model request.
        self.request('/search/start', {**PROFILE, 'analyze': False}, controller=True, code=400)
        self.join(self.service.search); self.join(self.service.assistant)
        run = self.request('/search/state', {}, controller=True)['run']
        self.assertEqual(len(run['candidates']), 3)
        self.assertTrue(all(c['ai']['decision'] == 'ask_hr' for c in run['candidates'].values()))
        # Sparse JD is retained despite the absence of remote/part-time words.
        self.request('/inquiries/prepare', {'urls': URLS, 'text': TEXT, 'profile': PROFILE}, controller=True)
        self.join(self.service.inquiries)
        batch = self.service.inquiries.view()['batches'][-1]
        self.assertEqual(batch['status'], 'preview', batch['message'])
        self.assertEqual(self.sends, []); self.assertEqual(self.contacts, [])
        return batch

    def approve(self, batch):
        self.request('/inquiries/approve', {'batch_id': batch['id'], 'revision': batch['revision']}, controller=True)
        self.join(self.service.inquiries)
        return self.service.inquiries.view()['batches'][-1]

    def test_three_hr_from_collection_through_confirmation_sending_and_reply_judgment(self):
        batch = self.approve(self.collect_analyze_prepare())
        self.assertEqual(batch['status'], 'done'); self.assertEqual(batch['summary']['sent'], 3)
        self.assertEqual(self.contacts, [0, 1, 2]); self.assertEqual(self.sends, [0, 1, 2])
        self.assertTrue(all(i['pre_send_ids'] == [f'greet-{n}'] for n, i in enumerate(batch['items'])))
        self.request('/inquiries/approve', {'batch_id': batch['id'], 'revision': batch['revision']}, controller=True, code=400)
        item = batch['items'][-1]
        self.messages[2].append({'id': 'reply-2', 'direction': 'hr', 'text': '支持远程兼职，接受新人。', 'failed': False})
        self.request('/inquiries/replies', {'batch_id': batch['id'], 'item_id': item['id']}, controller=True)
        self.join(self.service.inquiries)
        self.request('/inquiries/analyze-replies', {'batch_id': batch['id'], 'item_id': item['id']}, controller=True)
        self.join(self.service.assistant)
        result = self.service.assistant.view()['results'][URLS[2]]
        self.assertEqual(result['decision'], 'keep'); self.assertTrue(result['used_hr_replies'])
        self.assertEqual(result['evidence'][0]['source'], 'hr')
        restarted = InquiryManager(self.temp.name, self.service.search, self.service.inquiries.transport, self.service.assistant)
        self.assertEqual(restarted.view()['batches'][-1]['summary']['sent'], 3)
        self.assertEqual(self.sends, [0, 1, 2]); self.assertIsNone(self.service.state.workflow_owner)

    def test_partial_send_preserves_success_stops_remaining_and_reconciles_only_new_id(self):
        batch = self.collect_analyze_prepare(); self.fail_index = 1
        batch = self.approve(batch)
        self.assertEqual([i['status'] for i in batch['items']], ['sent', 'uncertain', 'cancelled'])
        self.assertEqual(self.contacts, [0, 1]); self.assertEqual(self.sends, [0, 1])
        item = batch['items'][1]
        self.request('/inquiries/replies', {'batch_id': batch['id'], 'item_id': item['id']}, controller=True)
        self.join(self.service.inquiries)
        reconciled = self.service.inquiries.view()['batches'][-1]
        self.assertEqual([i['status'] for i in reconciled['items']], ['sent', 'sent', 'cancelled'])
        self.assertEqual(reconciled['status'], 'paused'); self.assertEqual(self.sends, [0, 1])

    def test_same_hr_multiple_jobs_become_one_recipient_and_history_blocks_recontact(self):
        self.duplicate = True
        batch = self.collect_analyze_prepare()
        self.assertEqual(len(batch['items']), 1); self.assertEqual(len(batch['skipped']), 2)
        self.approve(batch)
        self.request('/inquiries/prepare', {'urls': [URLS[2]], 'text': TEXT, 'profile': PROFILE}, controller=True)
        self.join(self.service.inquiries)
        self.assertEqual(self.service.inquiries.view()['batches'][-1]['status'], 'failed')
        self.assertEqual(self.sends, [0])

    def test_jd_drift_after_approval_preview_sends_nothing_and_leaves_remaining_unexecuted(self):
        batch = self.collect_analyze_prepare(); self.change_jd = True
        batch = self.approve(batch)
        self.assertEqual([i['status'] for i in batch['items']], ['not_sent', 'cancelled', 'cancelled'])
        self.assertIn('JD 已变化', batch['message']); self.assertEqual(self.contacts, []); self.assertEqual(self.sends, [])

    def test_already_contacted_hr_is_reported_as_skipped_without_losing_new_recipients(self):
        initial=self.collect_analyze_prepare()
        # Only approve the actual first recipient through a separately prepared
        # immutable batch; do not edit a preview after its revision is computed.
        self.request('/inquiries/prepare', {'urls':[URLS[0]],'text':TEXT,'profile':PROFILE},controller=True)
        self.join(self.service.inquiries);single=self.service.inquiries.view()['batches'][-1]
        self.approve(single)
        self.request('/inquiries/prepare', {'urls':URLS,'text':TEXT,'profile':PROFILE},controller=True)
        self.join(self.service.inquiries);batch=self.service.inquiries.view()['batches'][-1]
        self.assertEqual(batch['status'],'preview');self.assertEqual(len(batch['skipped']),1)
        self.assertEqual([i['identity']['job_url'] for i in batch['items']],URLS[1:])
        self.approve(batch);self.assertEqual(self.sends,[0,1,2])
        # An older overlapping preview still cannot be used for another send.
        self.request('/inquiries/approve',{'batch_id':initial['id'],'revision':initial['revision']},controller=True,code=400)

    def test_user_stop_mid_batch_does_not_contact_later_people_or_replay(self):
        batch = self.collect_analyze_prepare(); self.stop_index = 1
        batch = self.approve(batch)
        self.assertEqual([i['status'] for i in batch['items']], ['sent', 'uncertain', 'cancelled'])
        self.assertEqual(self.sends, [0, 1]); self.assertIsNone(self.service.state.binding)
        self.assertIsNone(self.service.state.workflow_owner)

    def test_preparation_failure_revokes_earlier_items_and_never_sends_greetings(self):
        self.collect_analyze_prepare(); self.changed_index=1
        self.request('/inquiries/prepare',{'urls':URLS,'text':TEXT,'profile':PROFILE},controller=True)
        self.join(self.service.inquiries);batch=self.service.inquiries.view()['batches'][-1]
        self.assertEqual(batch['status'],'failed');self.assertIn('JD 已变化',batch['message'])
        self.assertEqual([i['status'] for i in batch['items']],['cancelled'])
        self.assertEqual(self.contacts,[]);self.assertEqual(self.sends,[])
        self.request('/inquiries/approve',{'batch_id':batch['id'],'revision':batch['revision']},controller=True,code=400)

    def test_model_failure_does_not_destroy_collection_or_hold_the_browser_lease(self):
        class Broken:
            def analyze(self,sources,cancel):raise BridgeError('MODEL_FAILED','合成模型断线')
        self.service.assistant.model=Broken()
        self.request('/search/start',{**PROFILE,'analyze':True},controller=True)
        self.join(self.service.search);self.join(self.service.assistant)
        self.assertEqual(self.service.search.view()['status'],'done')
        self.assertEqual(len(self.service.search.library()['candidates']),3)
        self.assertEqual(self.service.assistant.view()['error_code'],'MODEL_FAILED')
        self.assertIsNone(self.service.state.workflow_owner)
        self.request('/inquiries/prepare',{'urls':[URLS[0]],'text':TEXT,'profile':PROFILE},controller=True)
        self.join(self.service.inquiries)
        self.assertEqual(self.service.inquiries.view()['batches'][-1]['status'],'preview')
        self.assertEqual(self.contacts,[])

    def test_global_stop_between_collection_and_model_handoff_cannot_start_a_late_model(self):
        released=threading.Event();resume=threading.Event();calls=[]
        original=self.service.search.transport.release
        def held_release():
            original();released.set();resume.wait(3)
        self.service.search.transport.release=held_release
        self.service.assistant.model.analyze=lambda sources,cancel:calls.append(sources)
        self.request('/search/start',{**PROFILE,'analyze':True},controller=True)
        self.assertTrue(released.wait(5))
        self.request('/assistant/stop',{},controller=True)
        resume.set();self.join(self.service.search)
        self.assertEqual(calls,[]);self.assertIsNone(self.service.assistant.thread)
        self.assertIsNone(self.service.state.workflow_owner)


if __name__ == '__main__':
    unittest.main()

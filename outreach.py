"""逐岗找工作、读 JD、定制首次问询；一次开始对应一次有上限的外发授权。"""
from __future__ import annotations
import copy
import json
import re
import secrets
import threading
import time
from pathlib import Path
from assistant import material, digest
from job_search import profile_value
from errors import BridgeError, error_code
from storage import write_json


def validate_greeting(directory, account):
    try:
        proof = json.loads((Path(directory) / 'greeting-confirmed.json').read_text('utf-8'))
    except (OSError, ValueError):
        raise BridgeError('GREETING_NOT_CONFIGURED', '通用招呼尚未核对，暂未发送任何消息') from None
    if (not account or proof.get('account') != account
            or proof.get('source') != 'current_greeting_after_reload'
            or proof.get('text') not in ('您好[愉快]', '您好，想了解这个岗位。')
            or not isinstance(proof.get('confirmed_at'), (int, float))):
        raise BridgeError('GREETING_NOT_CONFIGURED', '当前账号的通用招呼尚未核对，暂未发送任何消息')


def opener(result):
    questions = result.get('questions', [])
    if not questions:
        raise BridgeError('OUTREACH_NO_QUESTION', '模型没有给出可发送的具体问题')
    text = ''.join(q.strip().rstrip('；;') + ('' if q.strip().endswith(('？','?','。','！','!')) else '？')
                   for q in questions)
    if len(text) > 500 or any(w in text for w in ('建议问询', '建议问：', '作为AI', '作为语言模型')):
        raise BridgeError('OUTREACH_TEXT_INVALID', '模型问询文本不符合发送要求')
    return text


class OutreachManager:
    def __init__(self, directory, search, assistant, inquiries):
        self.directory = Path(directory) / 'outreach'
        self.search, self.assistant, self.inquiries = search, assistant, inquiries
        self.lock = threading.RLock()
        self.preflight = lambda: None
        self.path = self.directory / 'latest.json'
        import json
        self.data = json.loads(self.path.read_text('utf-8')) if self.path.exists() else {'status':'idle', 'items':[], 'message':'设置条件后开始'}
        if self.data['status'] == 'running':
            self.data.update(status='paused', message='服务已重启，已发结果保留')
            self._save()

    def _save(self):
        self.data['updated_at'] = time.time()
        write_json(self.path, self.data)
        if self.data.get('id'):
            write_json(self.directory / 'runs' / (self.data['id']+'.json'), self.data)

    def view(self):
        with self.lock:
            data = copy.deepcopy(self.data)
            data['sent'] = sum(i['status']=='sent' for i in data['items'])
            data['skipped'] = sum(i['status']=='skipped' for i in data['items'])
            return data

    def start(self, profile, question_focus=''):
        profile = profile_value(profile)
        self.preflight()
        if not isinstance(question_focus, str) or len(question_focus)>500:
            raise ValueError('额外问询要求最多500字')
        with self.lock:
            if self.data['status']=='running':
                raise BridgeError('OUTREACH_BUSY', '本轮还在执行')
            self.data = {'id':secrets.token_hex(12), 'status':'running', 'profile':profile,
                         'target':profile['limit'], 'question_focus':question_focus, 'items':[], 'message':'正在查找岗位',
                         'started_at':time.time(), 'authorization':{'new_contacts_only':True,
                         'default_greeting_then_custom_question':True, 'handle_replies':False}}
            self._save()
        try:
            search_run=self.search.start(profile, on_candidate=self._candidate, on_finish=self._finish)
            with self.lock:
                self.data['search_id']=search_run['id']
                self._save()
        except Exception as error:
            with self.lock:
                self.data.update(status='paused', message=str(error), error_code=error_code(error,'OUTREACH_START_FAILED'))
                self._save()
            raise
        return self.view()

    def _candidate(self, candidate, page):
        job = candidate['job']
        entry = {'url':job['url'], 'title':job['title'], 'company':job.get('company'),
                 'status':'reading', 'hr':None, 'text':None, 'message':'正在读JD'}
        with self.lock:
            self.data['items'].append(entry)
            self.data['message'] = '正在核对：'+job['title']
            self._save()
        try:
            recruiter = (page.get('interaction') or {}).get('recruiter')
            if not recruiter:
                raise BridgeError('OUTREACH_NO_RECRUITER', '未找到明确的职位联系人')
            entry['hr'] = recruiter['identity']['hr']
            if recruiter['contact_label'] != '立即沟通' or self.inquiries.was_contacted(recruiter['identity']):
                entry.update(status='skipped', message='已联系过此HR')
                return False
            # Only explicit conflict excludes. Missing words never do.
            source = material(candidate)
            source['inquiry_focus'] = self.data.get('question_focus', '')
            result = self.assistant.model.analyze([source], self.search.cancel)[job['url']]
            self.search._check()
            with self.assistant.lock:
                result.update(jd_hash=digest(source['jd']), profile=candidate['profile'], used_hr_replies=False)
                self.assistant.data['results'][job['url']] = result
                self.assistant._save()
            if result['decision']=='conflict':
                entry.update(status='skipped', message=result['reason'][:180])
                return False
            text = opener(result)
            with self.lock:
                entry.update(text=text, status='sending', message='正在发送问询')
                self.data['message'] = '正在联系：'+entry['hr']+' · '+job['title']
                self._save()
            sent = self.inquiries.send_one(candidate, recruiter, text, self.search.transport,
                                           self.search.cancel, self.data['id'])
            entry.update(status='sent', message='已发送', sent_message_id=sent['sent_message_id'],
                         sent_at=sent['sent_at'], identity=sent['identity'], capture=sent.get('capture'))
            return sum(i['status']=='sent' for i in self.data['items']) >= self.data['target']
        except Exception as error:
            entry.update(status='paused', message=str(error)[:600], error_code=error_code(error,'OUTREACH_PAUSED'))
            raise
        finally:
            with self.lock:
                self._save()

    def _finish(self, search_run):
        with self.lock:
            sent = sum(i['status']=='sent' for i in self.data['items'])
            complete = sent >= self.data['target']
            self.data.update(status='done' if complete else 'paused', ended_at=time.time(),
                             message=f'已联系{sent}位新HR' if complete else
                             f'已联系{sent}/{self.data["target"]}位。'+(search_run.get('message') if search_run['status']!='done' else '当前已加载结果没有更多新岗位'),
                             error_code=search_run.get('error_code'))
            self._save()

    def stop(self, keep_connection=False):
        self.search.stop(keep_connection=keep_connection)
        with self.lock:
            if self.data['status']=='running':
                self.data.update(status='paused', message='已停止，已发结果保留')
                self._save()
        return self.view()

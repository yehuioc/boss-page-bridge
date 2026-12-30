"""HTTP/browser-fixture tests of streaming inquiry. No real account or network model."""
import copy
import unittest
import test_batch_workflow as fixture
from outreach import opener, OutreachManager


class OutreachTests(unittest.TestCase):
    setUp = fixture.BatchWorkflowTests.setUp
    tearDown = fixture.BatchWorkflowTests.tearDown
    request = fixture.BatchWorkflowTests.request
    identity = fixture.BatchWorkflowTests.identity
    job = fixture.BatchWorkflowTests.job
    page = fixture.BatchWorkflowTests.page
    pump = fixture.BatchWorkflowTests.pump
    join = fixture.BatchWorkflowTests.join

    def run_task(self, count=3):
        self.service.outreach.preflight=lambda:None
        self.request('/outreach/start', {'profile':{**fixture.PROFILE,'limit':count}}, controller=True)
        self.join(self.service.search)
        return self.service.outreach.view()

    def test_each_jd_is_followed_by_one_verified_send_before_next_model_call(self):
        base=fixture.Model(); owner=self
        class Model:
            def analyze(self,sources,cancel):
                owner.assertEqual(len(owner.sends),len(owner.contacts))
                owner.assertEqual(len(owner.sends),len(owner.service.assistant.data['results']))
                owner.assertEqual(sources[0]['hr_replies'],[])
                result=base.analyze(sources,cancel)
                result[sources[0]['url']]['questions']=['这个岗位每天发布几篇？'+str(len(owner.sends))]
                return result
        self.service.assistant.model=Model()
        run=self.run_task()
        self.assertEqual(run['status'],'done',run)
        self.assertEqual(run['sent'],3)
        self.assertEqual(self.sends,[0,1,2])
        self.assertEqual(len({i['text'] for i in run['items']}),3)
        self.assertTrue(all(i['sent_message_id'] for i in run['items']))
        self.assertIsNone(self.service.state.workflow_owner)
        restarted=OutreachManager(self.temp.name,self.service.search,self.service.assistant,self.service.inquiries)
        self.assertEqual(restarted.view()['sent'],3)
        self.assertEqual(self.sends,[0,1,2])

    def test_same_hr_is_not_recontacted_even_with_different_generated_text(self):
        self.duplicate=True
        run=self.run_task()
        self.assertEqual(run['sent'],1);self.assertEqual(run['skipped'],2)
        self.assertEqual(run['status'],'paused');self.assertEqual(self.sends,[0])

    def test_stop_task_cancels_commands_without_revoking_browser_binding(self):
        self.finished.set();self.browser.join(2)
        command=self.service.state.enqueue({'action':'read','args':{}})
        before=copy.deepcopy(self.service.state.binding)
        result=self.request('/assistant/stop-task',{},controller=True)
        self.assertTrue(result['stopped'])
        self.assertEqual(self.service.state.binding,before)
        self.assertEqual(command['status'],'cancelled')
        self.assertTrue(self.service.search.cancel.is_set())
        self.assertTrue(self.service.inquiries.cancel.is_set())
        self.assertEqual(self.sends,[])

    def test_uncertain_send_stops_without_contacting_next_or_replaying(self):
        self.fail_index=1
        run=self.run_task()
        self.assertEqual(run['status'],'paused');self.assertEqual(run['sent'],1)
        self.assertEqual(self.sends,[0,1]);self.assertEqual(self.contacts,[0,1])
        self.assertIsNone(self.service.state.workflow_owner)

    def test_conflict_does_not_count_toward_target_but_unknown_remote_is_contacted(self):
        base=fixture.Model()
        class Model:
            def analyze(self,sources,cancel):
                result=base.analyze(sources,cancel)
                if sources[0]['url']==fixture.URLS[0]:result[fixture.URLS[0]]['decision']='conflict'
                return result
        self.service.assistant.model=Model()
        run=self.run_task(2)
        self.assertEqual(run['status'],'done');self.assertEqual(run['sent'],2)
        self.assertEqual(self.sends,[1,2]);self.assertEqual(run['skipped'],1)

    def test_invalid_generated_question_cannot_reach_external_sender(self):
        base=fixture.Model()
        class Model:
            def analyze(self,sources,cancel):
                result=base.analyze(sources,cancel);result[sources[0]['url']]['questions']=['建议问询：'+('长'*501)];return result
        self.service.assistant.model=Model()
        run=self.run_task();self.assertEqual(run['sent'],0);self.assertEqual(self.contacts,[])
        self.assertIn('OUTREACH_TEXT_INVALID',run['error_code'])

    def test_twenty_successful_distinct_recipients_not_twenty_scanned_or_greeted(self):
        original=fixture.URLS[:]
        fixture.URLS.extend(f'https://www.zhipin.com/job_detail/synthetic{i}.html' for i in range(3,20))
        self.messages.update({i:[] for i in range(3,20)})
        try:
            self.service.outreach.preflight=lambda:None
            self.request('/outreach/start',{'profile':{**fixture.PROFILE,'limit':20}},controller=True)
            self.service.search.thread.join(25)
            self.assertFalse(self.service.search.thread.is_alive())
            run=self.service.outreach.view()
            self.assertEqual(run['status'],'done',run['message'])
            self.assertEqual(run['sent'],20)
            self.assertEqual(self.contacts,list(range(20)));self.assertEqual(self.sends,list(range(20)))
            self.assertTrue(all(i['sent_message_id'] for i in run['items']))
        finally:
            fixture.URLS[:]=original


if __name__=='__main__':unittest.main()

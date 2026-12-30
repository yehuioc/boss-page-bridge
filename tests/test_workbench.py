import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path

import server


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        private = Path(__file__).resolve().parents[1] / 'private'
        private.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=private)
        self.service = server.make_server(0, self.temp.name)
        self.thread = threading.Thread(target=self.service.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.service.shutdown()
        self.service.server_close()
        self.thread.join(2)
        self.temp.cleanup()

    def call(self, path, body=None, headers=None):
        connection = http.client.HTTPConnection('127.0.0.1', self.service.server_port, timeout=3)
        values = {'Content-Type': 'application/json', **(headers or {})}
        connection.request('GET' if body is None else 'POST', path, None if body is None else json.dumps(body), values)
        response = connection.getresponse()
        code, data, received = response.status, response.read(), dict(response.getheaders())
        connection.close()
        return code, data, received

    def test_same_popup_source_is_embedded_but_ui_token_cannot_create_a_binding_or_send(self):
        code, body, headers = self.call('/workbench')
        self.assertEqual(code, 200)
        self.assertIn(b'web-transport.js', body)
        self.assertIn(self.service.state.ui_token.encode(), body)
        self.assertNotIn(self.service.state.control_key.encode(), body)
        self.assertIn("frame-ancestors 'self' http://127.0.0.1:8930", headers['Content-Security-Policy'])
        for asset in ('popup.js', 'popup.css', 'web-transport.js'):
            self.assertEqual(self.call('/workbench/' + asset)[0], 200)
        request = {'action': 'state', 'args': {}}
        self.assertEqual(self.call('/workbench/action', request)[0], 403)
        auth = {'X-Boss-UI-Token': self.service.state.ui_token}
        self.assertEqual(self.call('/workbench/action', request, auth)[0], 200)
        for action in ('bind', 'pair', 'send_message', 'inquiry_send'):
            self.assertEqual(self.call('/workbench/action', {'action': action, 'args': {}}, auth)[0], 400)
        self.assertIsNone(self.service.state.binding)
        self.assertEqual(self.call('/workbench/action', request, {**auth, 'Origin': 'https://evil.invalid'})[0], 403)

    def test_cancel_retains_target_disconnect_revokes_and_status_omits_private_text(self):
        s = self.service.state
        binding = {'tab_id': 12, 'session': '12345678-1234-1234-1234-123456789abc',
                   'url': 'https://www.zhipin.com/web/geek/jobs'}
        s.poll({'binding': binding, 'busy': False, 'version': '0.7.9', 'server_id': s.server_id})
        key = {'Authorization': 'Bearer ' + s.control_key}
        self.assertEqual(self.call('/workbench/status', {})[0], 403)
        code, body, _ = self.call('/workbench/status', {}, key)
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)['connected'])
        self.assertNotIn(b'snapshot', body)
        command = s.enqueue({'action': 'read', 'args': {}})
        self.assertEqual(s.poll({'binding': binding, 'busy': False})['command']['id'], command['id'])
        self.assertEqual(self.call('/assistant/stop-task', {}, key)[0], 200)
        self.assertEqual(s.binding, binding)
        cancellation = s.poll({'binding': binding, 'busy': True, 'executing': {'id': command['id'], 'session': binding['session']}})
        self.assertEqual(cancellation['cancel_reason'], 'USER_STOPPED')
        auth = {'X-Boss-UI-Token': s.ui_token}
        self.assertEqual(self.call('/workbench/action', {'action': 'stop', 'args': {}}, auth)[0], 200)
        self.assertIsNone(s.binding)
        self.assertIn(binding['session'], s.stopped)

    def test_existing_poll_keeps_model_only_phase_visible_after_browser_lease_release(self):
        release = threading.Event()
        thread = threading.Thread(target=lambda: release.wait(3), daemon=True)
        self.service.assistant.thread = thread
        thread.start()
        try:
            self.assertIsNone(self.service.state.workflow_owner)
            reply = self.service.state.poll({'binding': None, 'busy': False})
            self.assertTrue(reply['workflow_active'])
            self.assertIsNone(reply['command'])
            s = self.service.state
            s.binding = {'tab_id': 43, 'session': '12345678-1234-1234-1234-123456789abc', 'url': 'https://www.zhipin.com/web/geek/jobs'}
            s.last_poll = 1
            before = dict(s.binding)
            reply = s.poll({'status_only': True, 'version': '0.7.9'})
            self.assertTrue(reply['workflow_active'])
            self.assertIsNone(reply['command'])
            self.assertEqual(s.binding, before)
            self.assertEqual(s.last_poll, 1, 'status-only heartbeat cannot renew a stale grant')
            with self.assertRaises(ValueError):
                s.poll({'status_only': True, 'version': '0.7.9', 'binding': before})
            auth = {'X-Boss-UI-Token': self.service.state.ui_token}
            _, body, _ = self.call('/workbench/action', {'action': 'state', 'args': {}}, auth)
            self.assertTrue(json.loads(body)['workflow_active'])
        finally:
            release.set()
            thread.join(2)

    def test_old_http_worker_is_rejected_but_pairing_and_current_capability_rules_remain(self):
        origin = 'chrome-extension://' + 'a' * 32
        _, body, _ = self.call('/pair', {'code': self.service.state.code}, {'Origin': origin})
        auth = {'Origin': origin, 'Authorization': 'Bearer ' + json.loads(body)['token']}
        for version in ('0.7.9', '0.7.3', '0.6.0'):
            code, body, _ = self.call('/poll', {'status_only': True, 'version': version}, auth)
            self.assertEqual(code, 400)
            self.assertEqual(json.loads(body)['error_code'], 'WORKER_VERSION_MISMATCH')
        self.assertEqual(self.call('/poll', {'status_only': True, 'version': server.workbench.version()}, auth)[0], 200)
        self.assertIsNone(self.service.state.binding)
        self.assertTrue(server.worker_version(server.workbench.version()))
        self.assertTrue(server.capture_version(server.workbench.version()))


if __name__ == '__main__':
    unittest.main()

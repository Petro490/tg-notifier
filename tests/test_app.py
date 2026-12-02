# -*- coding: utf-8 -*-
import hashlib
import hmac
import json
import os
import tempfile
import unittest

from app import create_app


def build_app(**overrides):
    tmp = tempfile.NamedTemporaryFile(suffix='.sqlite3', delete=False)
    tmp.close()
    env = {
        'TG_TOKEN': '',
        'TG_CHANNEL': '@finanalysthub',
        'WEBHOOK_SECRET': 'test-secret',
        'OUTBOX_PATH': tmp.name,
        'ENABLE_WORKER': '0',
        'ALLOW_UNSIGNED': '0',
    }
    env.update(overrides)
    return create_app(env), tmp.name


def sign(body, secret='test-secret'):
    return hmac.new(secret.encode('utf-8'), body, hashlib.sha256).hexdigest()


class NotifierTest(unittest.TestCase):
    def setUp(self):
        self.app, self.db_path = build_app()
        self.client = self.app.test_client()

    def tearDown(self):
        for suffix in ('', '-wal', '-shm'):
            path = self.db_path + suffix
            if os.path.exists(path):
                os.unlink(path)

    def test_healthz(self):
        resp = self.client.get('/healthz')
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json()['queue'], 0)

    def test_unsigned_rejected(self):
        resp = self.client.post('/event', json={'type': 'test', 'title': 'x'})
        self.assertEqual(resp.status_code, 401)

    def test_bad_type_rejected(self):
        body = json.dumps({'type': 'hack', 'title': 'x'}).encode('utf-8')
        resp = self.client.post(
            '/event', data=body, content_type='application/json',
            headers={'X-Signature': sign(body)},
        )
        self.assertEqual(resp.status_code, 400)

    def test_queue_when_telegram_unavailable(self):
        body = json.dumps({'type': 'order_paid', 'title': 'Заказ', 'text': '1 990 ₽'}).encode('utf-8')
        resp = self.client.post(
            '/event', data=body, content_type='application/json',
            headers={'X-Signature': sign(body)},
        )
        self.assertEqual(resp.status_code, 202)
        self.assertEqual(resp.get_json()['queued'], 1)
        self.assertEqual(self.client.get('/healthz').get_json()['queue'], 1)

    def test_worker_present_in_config(self):
        app, path = build_app(ENABLE_WORKER='1')
        self.assertIn('ENV_CFG', app.config)
        os.unlink(path)


if __name__ == '__main__':
    unittest.main()

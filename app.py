# -*- coding: utf-8 -*-
"""Сервис уведомлений сайта в Telegram-канал.

Принимает события от сайта (POST /event) и публикует их в канале.
Если Telegram недоступен, сообщение остаётся в SQLite-очереди и уходит позже.
"""
import hashlib
import hmac
import logging
import os
import threading
import time
from html import escape

import requests
from flask import Flask, jsonify, request

from outbox import Outbox

LOG = logging.getLogger('tg-notifier')

DEFAULTS = {
    'TG_API_BASE': 'https://api.telegram.org',
    'TG_TOKEN': '',
    'TG_CHANNEL': '@finanalysthub',
    'WEBHOOK_SECRET': '',
    'OUTBOX_PATH': 'outbox.sqlite3',
    'ENABLE_WORKER': '1',
    'WORKER_INTERVAL': '20',
    'MAX_ATTEMPTS': '12',
    'ALLOW_UNSIGNED': '0',
    'SITE_URL': '',
    'SITE_SECRET': '',
    'MODE': 'auto',
    'PULL_INTERVAL': '30',
}

ALLOWED_TYPES = {'order_paid', 'product_new', 'service_request', 'test'}


def load_dotenv(path='.env'):
    """Читает .env без внешних зависимостей."""
    if not os.path.exists(path):
        return
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            key, value = line.split('=', 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def render(event):
    """Собирает текст сообщения из полей события."""
    title = (event.get('title') or '').strip()
    text = (event.get('text') or '').strip()
    url = (event.get('url') or '').strip()
    parts = []
    if title:
        parts.append('<b>%s</b>' % escape(title))
    if text:
        parts.append(escape(text))
    if url:
        parts.append(url)
    return '\n\n'.join(parts)


def create_app(environ=None):
    env = dict(DEFAULTS)
    env.update({k: v for k, v in (environ or os.environ).items() if k in DEFAULTS})
    if environ is None and not env['TG_TOKEN']:
        env['TG_TOKEN'] = (os.environ.get('BOT_TOKEN')
                           or os.environ.get('TELEGRAM_BOT_TOKEN')
                           or os.environ.get('TOKEN') or '')

    outbox = Outbox(env['OUTBOX_PATH'])
    max_attempts = int(env['MAX_ATTEMPTS'])

    app = Flask(__name__)
    app.config['OUTBOX'] = outbox
    app.config['ENV_CFG'] = env

    def send(body):
        if not env['TG_TOKEN'] or not env['TG_CHANNEL']:
            return False, 'TG_TOKEN или TG_CHANNEL не заданы'
        url = '%s/bot%s/sendMessage' % (env['TG_API_BASE'].rstrip('/'), env['TG_TOKEN'])
        payload = {
            'chat_id': env['TG_CHANNEL'],
            'text': body,
            'parse_mode': 'HTML',
            'disable_web_page_preview': True,
        }
        try:
            resp = requests.post(url, json=payload, timeout=15)
            data = resp.json()
        except Exception as exc:
            return False, '%s: %s' % (type(exc).__name__, exc)
        if data.get('ok'):
            return True, ''
        return False, data.get('description', 'unknown error')

    def check_signature(raw, signature):
        secret = env['WEBHOOK_SECRET']
        if not secret:
            return env['ALLOW_UNSIGNED'] == '1'
        expected = hmac.new(secret.encode('utf-8'), raw, hashlib.sha256).hexdigest()
        return bool(signature) and hmac.compare_digest(expected, signature)

    def site_headers():
        return {'X-Telegram-Secret': env['SITE_SECRET']}

    def fetch_pending(limit=20):
        url = '%s/api/telegram/pending' % env['SITE_URL'].rstrip('/')
        resp = requests.get(url, params={'limit': limit},
                            headers=site_headers(), timeout=20)
        resp.raise_for_status()
        return resp.json().get('items') or []

    def ack_events(ids):
        url = '%s/api/telegram/ack' % env['SITE_URL'].rstrip('/')
        requests.post(url, json={'ids': ids}, headers=site_headers(), timeout=20)

    def pull_once():
        """Забирает события с сайта, отправляет в канал и подтверждает доставку."""
        items = fetch_pending()
        sent = []
        for item in items:
            ok, error = send(render(item))
            if not ok:
                LOG.warning('pull send failed: %s', error)
                break
            if item.get('id') is not None:
                sent.append(item['id'])
        if sent:
            ack_events(sent)
        return len(items), len(sent)

    def worker():
        interval = int(env['WORKER_INTERVAL'])
        mode = env['MODE']
        if mode == 'auto':
            mode = 'pull' if env['SITE_URL'] else 'http'

        if mode == 'pull':
            pause = int(env['PULL_INTERVAL'])
            while True:
                try:
                    total, sent = pull_once()
                    if total:
                        LOG.info('pull: %s событий, отправлено %s', total, sent)
                except Exception as exc:
                    LOG.warning('pull error: %s', exc)
                time.sleep(pause)

        while True:
            try:
                for item_id, body, attempts in outbox.due():
                    if attempts >= max_attempts:
                        outbox.purge_failed(max_attempts)
                        continue
                    ok, error = send(body)
                    if ok:
                        outbox.remove(item_id)
                    else:
                        outbox.bump(item_id, error)
                        if '429' in error or 'retry' in error.lower():
                            break
            except Exception as exc:
                LOG.warning('worker error: %s', exc)
            time.sleep(interval)

    @app.get('/healthz')
    def healthz():
        mode = env['MODE']
        if mode == 'auto':
            mode = 'pull' if env['SITE_URL'] else 'http'
        return jsonify({
            'ok': True,
            'mode': mode,
            'site': bool(env['SITE_URL']),
            'queue': outbox.count(),
            'token': bool(env['TG_TOKEN']),
            'channel': env['TG_CHANNEL'],
        })

    @app.post('/event')
    def event():
        raw = request.get_data() or b''
        if not check_signature(raw, request.headers.get('X-Signature', '')):
            return jsonify({'ok': False, 'error': 'bad signature'}), 401

        try:
            payload = request.get_json(force=True) or {}
        except Exception:
            return jsonify({'ok': False, 'error': 'bad json'}), 400

        kind = (payload.get('type') or '').strip()
        if kind not in ALLOWED_TYPES:
            return jsonify({'ok': False, 'error': 'unknown type'}), 400

        body = render(payload)
        if not body:
            return jsonify({'ok': False, 'error': 'empty message'}), 400

        ok, error = send(body)
        if ok:
            return jsonify({'ok': True, 'sent': True})

        item_id = outbox.add(body)
        LOG.warning('queued #%s: %s', item_id, error)
        return jsonify({'ok': True, 'sent': False, 'queued': item_id}), 202

    if env['ENABLE_WORKER'] == '1':
        threading.Thread(target=worker, name='outbox-worker', daemon=True).start()

    return app


if __name__ == '__main__':
    load_dotenv()
    logging.basicConfig(level=logging.INFO)
    create_app().run(host=os.environ.get('HOST', '0.0.0.0'),
                     port=int(os.environ.get('PORT', 8091)))

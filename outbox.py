# -*- coding: utf-8 -*-
"""Очередь исходящих сообщений: переживает недоступность Telegram API."""
import sqlite3
import threading
from contextlib import closing


class Outbox:
    """Простая надёжная очередь на SQLite."""

    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self._init()

    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.execute('PRAGMA journal_mode=WAL')
        return conn

    def _run(self, sql, params=(), fetch=False):
        with self._lock, closing(self._connect()) as conn, conn:
            cur = conn.execute(sql, params)
            return cur.fetchall() if fetch else cur.lastrowid

    def _init(self):
        self._run(
            '''CREATE TABLE IF NOT EXISTS outbox (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   body TEXT NOT NULL,
                   attempts INTEGER NOT NULL DEFAULT 0,
                   last_error TEXT NOT NULL DEFAULT '',
                   created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
               )'''
        )

    def add(self, body):
        return self._run('INSERT INTO outbox (body) VALUES (?)', (body,))

    def due(self, limit=20):
        return self._run(
            'SELECT id, body, attempts FROM outbox ORDER BY id LIMIT ?',
            (limit,),
            fetch=True,
        )

    def remove(self, item_id):
        self._run('DELETE FROM outbox WHERE id = ?', (item_id,))

    def bump(self, item_id, error):
        self._run(
            'UPDATE outbox SET attempts = attempts + 1, last_error = ? WHERE id = ?',
            ((error or '')[:500], item_id),
        )

    def count(self):
        return self._run('SELECT COUNT(*) FROM outbox', fetch=True)[0][0]

    def purge_failed(self, max_attempts=12):
        self._run('DELETE FROM outbox WHERE attempts >= ?', (max_attempts,))

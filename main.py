# -*- coding: utf-8 -*-
"""Точка входа для хостинга: python main.py.

Работает на любом хостинге, который запускает Python-скрипт и даёт порт в PORT.
"""
import logging
import os

from app import create_app, load_dotenv

load_dotenv()

app = create_app()

if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    port = int(os.environ.get('PORT', 8091))
    host = os.environ.get('HOST', '0.0.0.0')
    print(f'tg-notifier: слушаю {host}:{port}', flush=True)
    app.run(host=host, port=port)

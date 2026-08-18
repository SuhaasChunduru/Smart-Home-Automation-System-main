"""Production entry point.

    gunicorn -k geventwebsocket.gunicorn.workers.GeventWebSocketWorker -w 1 wsgi:app

One worker only: device state and Socket.IO sessions live in this process, so a
second worker would serve a different view of the house. Scaling past one worker
requires a Redis message queue (see the roadmap in README.md).
"""

from app import create_app, socketio  # noqa: F401  (socketio used by gunicorn)

app = create_app()

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault('DATABASE_URL', 'sqlite://')  # in-memory for the import-time app

from app import create_app, socketio  # noqa: E402
from models import db  # noqa: E402

DEMO_USER = 'tester'
DEMO_PASSWORD = 'test-password'


@pytest.fixture
def app():
    application = create_app({
        'TESTING': True,
        'SQLALCHEMY_DATABASE_URI': 'sqlite://',   # in-memory, per test
        'WTF_CSRF_ENABLED': False,
        'SOCKETIO_ASYNC_MODE': 'threading',
        'DEMO_USERNAME': DEMO_USER,
        'DEMO_PASSWORD': DEMO_PASSWORD,
    })
    yield application
    with application.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def auth_client(client):
    """A logged-in HTTP client."""
    response = client.post('/login',
                           data={'username': DEMO_USER, 'password': DEMO_PASSWORD})
    assert response.status_code == 302, 'login should redirect on success'
    return client


@pytest.fixture
def sio(app, auth_client):
    """A Socket.IO client sharing the logged-in session."""
    test_client = socketio.test_client(app, flask_test_client=auth_client)
    assert test_client.is_connected()
    test_client.get_received()   # drain the initial state burst
    return test_client


def events(received, name):
    return [packet['args'][0] for packet in received if packet['name'] == name]

"""Authentication: the house should not be controllable by strangers."""

from conftest import DEMO_PASSWORD, DEMO_USER

from models import User, db


def test_dashboard_requires_login(client):
    response = client.get('/')
    assert response.status_code == 302
    assert '/login' in response.headers['Location']


def test_api_requires_login(client):
    for path in ('/api/devices', '/api/activity'):
        assert client.get(path).status_code == 302


def test_health_endpoint_is_public(client):
    response = client.get('/healthz')
    assert response.status_code == 200
    assert response.get_json()['status'] == 'ok'


def test_login_with_valid_credentials(client):
    response = client.post('/login',
                           data={'username': DEMO_USER, 'password': DEMO_PASSWORD})
    assert response.status_code == 302
    assert client.get('/').status_code == 200


def test_login_with_wrong_password(client):
    response = client.post('/login',
                           data={'username': DEMO_USER, 'password': 'nope'})
    assert response.status_code == 200
    assert b'Incorrect username or password' in response.data
    assert client.get('/').status_code == 302   # still signed out


def test_login_error_does_not_reveal_whether_the_user_exists(client):
    missing = client.post('/login', data={'username': 'ghost', 'password': 'x'})
    wrong = client.post('/login',
                        data={'username': DEMO_USER, 'password': 'x'})
    assert missing.data == wrong.data


def test_password_is_hashed_not_stored(app):
    with app.app_context():
        user = User.query.filter_by(username=DEMO_USER).first()
        assert DEMO_PASSWORD not in user.password_hash
        assert user.password_hash.startswith('pbkdf2:sha256')
        assert user.check_password(DEMO_PASSWORD)
        assert not user.check_password('wrong')


def test_logout(auth_client):
    assert auth_client.post('/logout').status_code == 302
    assert auth_client.get('/').status_code == 302


def test_demo_user_is_seeded_once(app):
    with app.app_context():
        from app import _seed_demo_user
        _seed_demo_user(app)
        assert User.query.filter_by(username=DEMO_USER).count() == 1
        db.session.remove()


def test_login_page_hides_demo_hint_when_disabled(app):
    app.config['DEMO_MODE'] = False
    response = app.test_client().get('/login')
    assert b'Demo account' not in response.data

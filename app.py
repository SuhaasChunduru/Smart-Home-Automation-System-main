"""NexusHome - Flask + Socket.IO server.

Transport and auth only. Device state lives in store.py (database-backed) and
command parsing lives in voice_assistant.py (pure). Nothing here mutates state
directly, which is why the socket API, the REST API and voice control can never
disagree about what a device is doing.
"""

import os

from flask import (Blueprint, Flask, current_app, jsonify, redirect,
                   render_template, request, url_for)
from flask_login import (LoginManager, current_user, login_required, login_user,
                         logout_user)
from flask_socketio import SocketIO, emit

import store
from models import User, db
from voice_assistant import DEFAULT_ROOM, DEVICE_REGISTRY, process_command

login_manager = LoginManager()
login_manager.login_view = 'main.login'
login_manager.login_message = 'Please sign in to control the house.'

socketio = SocketIO()
main = Blueprint('main', __name__)


# --- application factory -----------------------------------------------------

def _database_url():
    url = os.environ.get('DATABASE_URL', 'sqlite:///nexushome.db')
    # Render and Heroku hand out postgres://, which SQLAlchemy 2 rejects.
    if url.startswith('postgres://'):
        url = url.replace('postgres://', 'postgresql://', 1)
    return url


def create_app(config=None):
    app = Flask(__name__)

    secret_key = os.environ.get('SECRET_KEY')
    if not secret_key:
        if os.environ.get('FLASK_ENV') == 'production':
            raise RuntimeError('SECRET_KEY must be set in production')
        secret_key = 'dev-only-insecure-key'

    app.config.update(
        SECRET_KEY=secret_key,
        SQLALCHEMY_DATABASE_URI=_database_url(),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SOCKETIO_ASYNC_MODE=os.environ.get('SOCKETIO_ASYNC_MODE') or None,
        DEMO_MODE=os.environ.get('DEMO_MODE', '1') == '1',
        DEMO_USERNAME=os.environ.get('DEMO_USERNAME', 'demo'),
        DEMO_PASSWORD=os.environ.get('DEMO_PASSWORD', 'demo1234'),
    )
    if config:
        app.config.update(config)

    db.init_app(app)
    login_manager.init_app(app)
    app.register_blueprint(main)
    socketio.init_app(app, cors_allowed_origins='*',
                      async_mode=app.config['SOCKETIO_ASYNC_MODE'])

    with app.app_context():
        db.create_all()
        store.seed_devices()
        _seed_demo_user(app)

    return app


def _seed_demo_user(app):
    """Create the demo account once so a fresh deploy is usable immediately."""
    username = app.config['DEMO_USERNAME']
    if User.query.filter_by(username=username).first():
        return
    user = User(username=username)
    user.set_password(app.config['DEMO_PASSWORD'])
    db.session.add(user)
    db.session.commit()


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


# --- HTTP routes -------------------------------------------------------------

@main.route('/')
@login_required
def index():
    return render_template('index.html', username=current_user.username)


@main.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('main.index'))

    error = None
    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''
        user = User.query.filter_by(username=username).first()

        if user and user.check_password(password):
            login_user(user)
            store.log_activity(f'{user.username} signed in', 'system',
                               user.username)
            return redirect(url_for('main.index'))
        # Deliberately vague: do not reveal whether the username exists.
        error = 'Incorrect username or password.'

    return render_template(
        'login.html',
        error=error,
        demo_mode=current_app.config['DEMO_MODE'],
        demo_username=current_app.config['DEMO_USERNAME'],
        demo_password=current_app.config['DEMO_PASSWORD'],
    )


@main.route('/logout', methods=['POST'])
@login_required
def logout():
    logout_user()
    return redirect(url_for('main.login'))


@main.route('/api/devices')
@login_required
def api_devices():
    return jsonify(store.all_states())


@main.route('/api/activity')
@login_required
def api_activity():
    return jsonify(store.recent_activity(20))


@main.route('/healthz')
def healthz():
    """Unauthenticated liveness probe for the host's health checks."""
    return jsonify({'status': 'ok',
                    'devices': sum(len(d) for d in DEVICE_REGISTRY.values())})


# --- broadcast helpers -------------------------------------------------------

def broadcast_update(update):
    """Push one state change to every connected client.

    The payload carries both naming conventions (`device`/`device_id`,
    `value`/`state`) because the two front-end modules read different keys.
    """
    if not update:
        return

    activity = update.pop('activity', None)

    if update['type'] == 'temperature':
        payload = {
            'room': update['room'],
            'device': update['device'],
            'device_id': update['device'],
            'temperature': update['temperature'],
            'value': update['temperature'],
            'type': 'temperature',
        }
        emit('temperature_update', payload, broadcast=True)
    else:
        payload = {
            'room': update['room'],
            'device': update['device'],
            'device_id': update['device'],
            'value': update['value'],
            'state': update['value'],
            'type': 'toggle',
            'device_type': update.get('device_type'),
        }
        emit('device_update', payload, broadcast=True)

    if activity:
        emit('activity_log', activity, broadcast=True)


def _device_id_from(data):
    """Clients send the device id as `device_id`, `device` or `id`."""
    return (data or {}).get('device_id') or (data or {}).get('device') \
        or (data or {}).get('id')


def _actor():
    return current_user.username if current_user.is_authenticated else None


# --- socket events -----------------------------------------------------------

@socketio.on('connect')
def handle_connect():
    if not current_user.is_authenticated:
        return False   # refuse the connection outright

    emit('device_states', store.all_states())
    emit('device_registry', DEVICE_REGISTRY)
    for activity in store.recent_activity(10):
        emit('activity_log', activity)
    return None


@socketio.on('disconnect')
def handle_disconnect():
    pass


@socketio.on('device_control')
def handle_device_control(data):
    if not current_user.is_authenticated:
        return

    data = data or {}
    device_id = _device_id_from(data)
    update = store.set_device(data.get('room'), device_id,
                              data.get('state', data.get('value')),
                              source='manual', actor=_actor())
    if update is None:
        emit('error_message',
             {'message': f"Unknown device: {data.get('room')}/{device_id}"})
        return
    broadcast_update(update)


@socketio.on('temperature_control')
def handle_temperature_control(data):
    if not current_user.is_authenticated:
        return

    data = data or {}
    room = data.get('room')
    device_id = _device_id_from(data) or 'ac'
    # Older clients send "living-room-ac" instead of "ac".
    if device_id not in DEVICE_REGISTRY.get(room, {}):
        device_id = 'ac'

    update = store.set_temperature(room, device_id, data.get('temperature'),
                                   source='manual', actor=_actor())
    if update is None:
        emit('error_message', {'message': f'No temperature control in {room}'})
        return
    broadcast_update(update)


@socketio.on('device_update')
def handle_device_update(data):
    """Backwards-compatible alias for `device_control`."""
    handle_device_control(data)


@socketio.on('voice_command')
def handle_voice_command(data):
    if not current_user.is_authenticated:
        return

    data = data or {}
    command = data.get('command', '')
    result = process_command(command, data.get('room', DEFAULT_ROOM))

    emit('voice_response', {'response': result['response'], 'command': command},
         broadcast=True)

    for intent in result['intents']:
        if intent['action'] == 'switch_room':
            emit('room_changed', {'room': intent['room']}, broadcast=True)
            continue
        broadcast_update(store.apply_intent(intent, source='voice',
                                            actor=_actor()))


@socketio.on('room_change')
def handle_room_change(data):
    if not current_user.is_authenticated:
        return
    room = (data or {}).get('room')
    if room in DEVICE_REGISTRY:
        emit('room_changed', {'room': room}, broadcast=True)


@socketio.on('room_changed')
def handle_room_changed(data):
    handle_room_change(data)


if __name__ == '__main__':
    app = create_app()
    port = int(os.environ.get('PORT', 8080))
    debug = os.environ.get('FLASK_DEBUG', '1') == '1'
    print(f'NexusHome on http://127.0.0.1:{port} '
          f'({sum(len(d) for d in DEVICE_REGISTRY.values())} devices)')
    socketio.run(app, host='0.0.0.0', port=port, debug=debug,
                 allow_unsafe_werkzeug=True)

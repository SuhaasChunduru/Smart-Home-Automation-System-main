"""Persistence: state must survive a restart, which is the point of the DB."""

import store
from models import Activity, Device, db
from voice_assistant import DEVICE_REGISTRY, MAX_ACTIVITY_ENTRIES


def test_seed_creates_every_catalogue_device(app):
    with app.app_context():
        expected = sum(len(devices) for devices in DEVICE_REGISTRY.values())
        assert Device.query.count() == expected


def test_seed_is_idempotent(app):
    with app.app_context():
        before = Device.query.count()
        assert store.seed_devices() == 0
        assert Device.query.count() == before


def test_seed_preserves_existing_state(app):
    with app.app_context():
        store.set_device('kitchen', 'microwave', True)
        store.seed_devices()
        assert store.get_device('kitchen', 'microwave').value is True


def test_set_device_persists_and_logs(app):
    with app.app_context():
        update = store.set_device('kitchen', 'microwave', True, actor='tester')
        assert update['value'] is True
        assert store.get_device('kitchen', 'microwave').value is True

        activity = Activity.query.order_by(Activity.id.desc()).first()
        assert 'Microwave turned ON' in activity.message
        assert activity.actor == 'tester'


def test_set_device_rejects_unknown_devices(app):
    with app.app_context():
        assert store.set_device('kitchen', 'jacuzzi', True) is None
        assert store.set_device('garage', 'main-light', True) is None


def test_set_temperature_clamps_and_turns_the_unit_on(app):
    with app.app_context():
        assert store.set_temperature('bedroom', 'ac', 99)['temperature'] == 30
        assert store.set_temperature('bedroom', 'ac', 1)['temperature'] == 16

        device = store.get_device('bedroom', 'ac')
        assert device.temperature == 16
        assert device.value is True


def test_set_temperature_rejects_devices_without_it(app):
    with app.app_context():
        assert store.set_temperature('kitchen', 'microwave', 22) is None
        assert store.set_temperature('kitchen', 'ac', 22) is None


def test_set_temperature_rejects_junk(app):
    with app.app_context():
        assert store.set_temperature('bedroom', 'ac', 'warm') is None
        assert store.set_temperature('bedroom', 'ac', None) is None


def test_all_states_is_grouped_by_room(app):
    with app.app_context():
        store.set_device('living-room', 'tv', True)
        states = store.all_states()
        assert set(states) == set(DEVICE_REGISTRY)
        assert states['living-room']['tv'] == {'value': True, 'type': 'tv'}
        assert states['bedroom']['ac']['temperature'] == 22
        # Same device id in another room is untouched.
        assert states['kitchen']['main-light']['value'] is False


def test_restart_file_db(tmp_path):
    """The real restart test: write with one app, read with another."""
    from app import create_app

    uri = f'sqlite:///{tmp_path}/restart.db'
    first = create_app({'SQLALCHEMY_DATABASE_URI': uri, 'TESTING': True})
    with first.app_context():
        store.set_device('bedroom', 'ceiling-fan', True)
        store.set_temperature('living-room', 'ac', 27)

    second = create_app({'SQLALCHEMY_DATABASE_URI': uri, 'TESTING': True})
    with second.app_context():
        assert store.get_device('bedroom', 'ceiling-fan').value is True
        assert store.get_device('living-room', 'ac').temperature == 27
        db.session.remove()


def test_activity_log_is_trimmed(app):
    with app.app_context():
        for i in range(MAX_ACTIVITY_ENTRIES + 10):
            store.log_activity(f'event {i}')
        assert Activity.query.count() == MAX_ACTIVITY_ENTRIES
        # The newest entries are the ones kept.
        assert 'event 59' in store.recent_activity(1)[0]['message']


def test_recent_activity_is_oldest_first(app):
    with app.app_context():
        store.log_activity('first')
        store.log_activity('second')
        messages = [a['message'] for a in store.recent_activity(2)]
        assert messages == ['first', 'second']


def test_apply_intent_dispatches(app):
    with app.app_context():
        toggle = store.apply_intent({'action': 'set_device', 'room': 'kitchen',
                                     'device': 'microwave', 'value': True})
        assert toggle['value'] is True

        temp = store.apply_intent({'action': 'set_temperature', 'room': 'bedroom',
                                   'device': 'ac', 'temperature': 25})
        assert temp['temperature'] == 25

        assert store.apply_intent({'action': 'explode'}) is None

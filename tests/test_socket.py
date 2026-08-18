"""Socket.IO contract: the payload keys the front end actually reads."""

from conftest import events

import store
from app import socketio


def test_unauthenticated_connection_is_refused(app):
    client = socketio.test_client(app)
    assert not client.is_connected()


def test_connect_sends_state_registry_and_activity(app, auth_client):
    with app.app_context():
        store.set_device('kitchen', 'microwave', True)

    client = socketio.test_client(app, flask_test_client=auth_client)
    received = client.get_received()

    states = events(received, 'device_states')[0]
    assert states['kitchen']['microwave']['value'] is True
    assert 'living-room' in events(received, 'device_registry')[0]
    assert events(received, 'activity_log')


def test_device_control_updates_state_and_broadcasts(sio, app):
    sio.emit('device_control',
             {'room': 'kitchen', 'device_id': 'counter-light', 'state': True})
    received = sio.get_received()

    update = events(received, 'device_update')[0]
    # Both naming conventions must be present: the two JS modules read different keys.
    assert update['device'] == update['device_id'] == 'counter-light'
    assert update['value'] is update['state'] is True
    assert update['type'] == 'toggle'
    assert update['room'] == 'kitchen'

    assert events(received, 'activity_log')[0]['source'] == 'manual'
    with app.app_context():
        assert store.get_device('kitchen', 'counter-light').value is True


def test_device_control_accepts_the_legacy_device_key(sio, app):
    sio.emit('device_control',
             {'room': 'living-room', 'device': 'tv', 'state': True})
    assert events(sio.get_received(), 'device_update')[0]['device'] == 'tv'


def test_device_update_alias_still_works(sio, app):
    sio.emit('device_update',
             {'room': 'bedroom', 'device_id': 'bedside-lamp', 'state': True})
    assert events(sio.get_received(), 'device_update')[0]['value'] is True


def test_unknown_device_reports_an_error_and_changes_nothing(sio, app):
    sio.emit('device_control',
             {'room': 'kitchen', 'device_id': 'jacuzzi', 'state': True})
    received = sio.get_received()
    assert 'Unknown device' in events(received, 'error_message')[0]['message']
    assert not events(received, 'device_update')


def test_temperature_control(sio, app):
    sio.emit('temperature_control',
             {'room': 'bedroom', 'device_id': 'ac', 'temperature': 26})
    update = events(sio.get_received(), 'temperature_update')[0]
    assert update['temperature'] == 26
    assert update['value'] == 26          # RoomControl reads `value`
    assert update['type'] == 'temperature'

    with app.app_context():
        assert store.get_device('bedroom', 'ac').temperature == 26


def test_temperature_control_accepts_the_legacy_room_prefixed_id(sio):
    sio.emit('temperature_control',
             {'room': 'living-room', 'device': 'living-room-ac', 'temperature': 25})
    assert events(sio.get_received(), 'temperature_update')[0]['temperature'] == 25


def test_temperature_control_in_a_room_without_ac(sio):
    sio.emit('temperature_control', {'room': 'kitchen', 'temperature': 25})
    received = sio.get_received()
    assert events(received, 'error_message')
    assert not events(received, 'temperature_update')


def test_voice_command_applies_and_answers(sio, app):
    sio.emit('voice_command',
             {'command': 'turn on the exhaust fan in the kitchen',
              'room': 'living-room'})
    received = sio.get_received()

    assert 'Exhaust Fan' in events(received, 'voice_response')[0]['response']
    update = events(received, 'device_update')[0]
    assert (update['room'], update['device'], update['value']) == \
        ('kitchen', 'exhaust-fan', True)
    assert events(received, 'activity_log')[0]['source'] == 'voice'

    with app.app_context():
        assert store.get_device('kitchen', 'exhaust-fan').value is True


def test_voice_command_room_switch_does_not_touch_devices(sio):
    sio.emit('voice_command', {'command': 'switch to the bedroom',
                               'room': 'kitchen'})
    received = sio.get_received()
    assert events(received, 'room_changed')[0]['room'] == 'bedroom'
    assert not events(received, 'device_update')


def test_unrecognised_voice_command_changes_nothing(sio):
    sio.emit('voice_command', {'command': 'make me a sandwich', 'room': 'kitchen'})
    received = sio.get_received()
    assert events(received, 'voice_response')
    assert not events(received, 'device_update')


def test_room_change_is_broadcast(sio):
    sio.emit('room_change', {'room': 'kitchen'})
    assert events(sio.get_received(), 'room_changed')[0]['room'] == 'kitchen'


def test_unknown_room_is_ignored(sio):
    sio.emit('room_change', {'room': 'garage'})
    assert not events(sio.get_received(), 'room_changed')


def test_updates_reach_a_second_client(app, auth_client):
    """The headline feature: two browsers stay in sync."""
    first = socketio.test_client(app, flask_test_client=auth_client)
    second = socketio.test_client(app, flask_test_client=auth_client)
    first.get_received()
    second.get_received()

    first.emit('device_control',
               {'room': 'living-room', 'device_id': 'floor-lamp', 'state': True})

    update = events(second.get_received(), 'device_update')[0]
    assert (update['room'], update['device'], update['value']) == \
        ('living-room', 'floor-lamp', True)


def test_malformed_payloads_do_not_crash_the_server(sio):
    for payload in (None, {}, {'room': None}, {'room': 'kitchen'}):
        sio.emit('device_control', payload)
        sio.emit('temperature_control', payload)
        sio.emit('voice_command', payload)
    assert sio.is_connected()

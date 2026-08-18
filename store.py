"""Device state, backed by the database.

Every mutation goes through here, so the socket API, the REST API and the voice
parser can never drift apart. Each setter returns a broadcast-ready dict, or
None when the request referred to something that does not exist.
"""

from models import Activity, Device, db
from voice_assistant import (
    DEFAULT_TEMPERATURE,
    DEVICE_REGISTRY,
    MAX_ACTIVITY_ENTRIES,
    clamp_temperature,
    device_name,
    iter_devices,
    room_name,
    supports_temperature,
)


def seed_devices():
    """Insert any catalogue device missing from the database.

    Safe to call on every boot: existing rows keep their state.
    """
    existing = {(d.room, d.device_id) for d in Device.query.all()}
    added = 0
    for room, device_id, spec in iter_devices():
        if (room, device_id) in existing:
            continue
        db.session.add(Device(
            room=room,
            device_id=device_id,
            device_type=spec['type'],
            value=False,
            temperature=DEFAULT_TEMPERATURE if spec.get('temperature') else None,
        ))
        added += 1
    if added:
        db.session.commit()
    return added


def get_device(room, device_id):
    return Device.query.filter_by(room=room, device_id=device_id).first()


def all_states():
    """{room: {device_id: {value, type, temperature?}}}"""
    states = {room: {} for room in DEVICE_REGISTRY}
    for device in Device.query.all():
        states.setdefault(device.room, {})[device.device_id] = device.to_dict()
    return states


def recent_activity(limit=20):
    rows = (Activity.query.order_by(Activity.timestamp.desc(), Activity.id.desc())
            .limit(limit).all())
    return [row.to_dict() for row in reversed(rows)]


def log_activity(message, source='system', actor=None):
    activity = Activity(message=message, source=source, actor=actor)
    db.session.add(activity)
    db.session.commit()
    _trim_activity()
    return activity.to_dict()


def _trim_activity():
    """Keep the table bounded - this is a demo, not an audit log."""
    total = Activity.query.count()
    if total <= MAX_ACTIVITY_ENTRIES:
        return
    stale = (Activity.query.order_by(Activity.timestamp.asc(), Activity.id.asc())
             .limit(total - MAX_ACTIVITY_ENTRIES).all())
    for row in stale:
        db.session.delete(row)
    db.session.commit()


def set_device(room, device_id, value, source='manual', actor=None):
    device = get_device(room, device_id)
    if device is None:
        return None

    device.value = bool(value)
    db.session.commit()

    activity = log_activity(
        f"{room_name(room)} {device_name(room, device_id)} turned "
        f"{'ON' if device.value else 'OFF'}",
        source, actor)
    return {
        'room': room,
        'device': device_id,
        'value': device.value,
        'type': 'toggle',
        'device_type': device.device_type,
        'activity': activity,
    }


def set_temperature(room, device_id, temperature, source='manual', actor=None):
    if not supports_temperature(room, device_id):
        return None
    device = get_device(room, device_id)
    if device is None:
        return None

    try:
        temperature = clamp_temperature(temperature)
    except (TypeError, ValueError):
        return None

    device.temperature = temperature
    device.value = True   # setting a temperature implies the unit is running
    db.session.commit()

    activity = log_activity(
        f"{room_name(room)} {device_name(room, device_id)} set to {temperature}°C",
        source, actor)
    return {
        'room': room,
        'device': device_id,
        'temperature': temperature,
        'type': 'temperature',
        'activity': activity,
    }


def apply_intent(intent, source='voice', actor=None):
    """Apply one intent from voice_assistant.process_command."""
    action = intent.get('action')
    if action == 'set_device':
        return set_device(intent['room'], intent['device'], intent['value'],
                          source, actor)
    if action == 'set_temperature':
        return set_temperature(intent['room'], intent['device'],
                               intent['temperature'], source, actor)
    return None

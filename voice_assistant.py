"""Device catalogue and command parsing for NexusHome.

Pure logic: no Flask, no database, no I/O. `process_command` turns a sentence
into a list of *intents*; `store.py` is what actually applies them. Keeping the
parser side-effect free is what makes tests/test_parser.py fast and exhaustive.
"""

import re
from datetime import datetime

# Device registry. Keys must match the `data-room` / `data-device-id`
# attributes in templates/index.html - that is the contract with the UI.
DEVICE_REGISTRY = {
    'living-room': {
        'main-light': {'name': 'Main Light', 'type': 'light'},
        'floor-lamp': {'name': 'Floor Lamp', 'type': 'light'},
        'tv': {'name': 'TV', 'type': 'tv'},
        'ac': {'name': 'Air Conditioner', 'type': 'ac', 'temperature': True},
    },
    'bedroom': {
        'main-light': {'name': 'Main Light', 'type': 'light'},
        'bedside-lamp': {'name': 'Bedside Lamp', 'type': 'light'},
        'ceiling-fan': {'name': 'Ceiling Fan', 'type': 'fan'},
        'ac': {'name': 'Air Conditioner', 'type': 'ac', 'temperature': True},
    },
    'kitchen': {
        'main-light': {'name': 'Main Light', 'type': 'light'},
        'counter-light': {'name': 'Counter Light', 'type': 'light'},
        'exhaust-fan': {'name': 'Exhaust Fan', 'type': 'fan'},
        'refrigerator': {'name': 'Refrigerator', 'type': 'appliance'},
        'microwave': {'name': 'Microwave', 'type': 'appliance'},
    },
}

DEFAULT_TEMPERATURE = 22
MIN_TEMPERATURE = 16
MAX_TEMPERATURE = 30
MAX_ACTIVITY_ENTRIES = 50
DEFAULT_ROOM = 'living-room'


# --- naming helpers ----------------------------------------------------------

def room_name(room):
    return room.replace('-', ' ').title()


def device_name(room, device_id):
    spec = DEVICE_REGISTRY.get(room, {}).get(device_id)
    return spec['name'] if spec else device_id.replace('-', ' ').title()


def device_exists(room, device_id):
    return device_id in DEVICE_REGISTRY.get(room, {})


def supports_temperature(room, device_id):
    return bool(DEVICE_REGISTRY.get(room, {}).get(device_id, {}).get('temperature'))


def clamp_temperature(value):
    return max(MIN_TEMPERATURE, min(MAX_TEMPERATURE, int(value)))


def iter_devices():
    """Yield (room, device_id, spec) for every device in the catalogue."""
    for room, devices in DEVICE_REGISTRY.items():
        for device_id, spec in devices.items():
            yield room, device_id, spec


# --- command parsing ---------------------------------------------------------

# Longest phrases first so "living room" wins over "room".
ROOM_ALIASES = [
    ('living room', 'living-room'),
    ('livingroom', 'living-room'),
    ('living-room', 'living-room'),
    ('lounge', 'living-room'),
    ('bed room', 'bedroom'),
    ('bedroom', 'bedroom'),
    ('kitchen', 'kitchen'),
]

# (spoken phrase, candidate device ids in priority order)
DEVICE_ALIASES = [
    ('air conditioner', ['ac']),
    ('air conditioning', ['ac']),
    ('thermostat', ['ac']),
    ('bedside lamp', ['bedside-lamp']),
    ('counter light', ['counter-light']),
    ('ceiling light', ['main-light']),
    ('ceiling fan', ['ceiling-fan']),
    ('exhaust fan', ['exhaust-fan']),
    ('floor lamp', ['floor-lamp']),
    ('main light', ['main-light']),
    ('refrigerator', ['refrigerator']),
    ('television', ['tv']),
    ('microwave', ['microwave']),
    ('fridge', ['refrigerator']),
    ('lights', ['main-light']),
    ('light', ['main-light']),
    ('lamps', ['floor-lamp', 'bedside-lamp']),
    ('lamp', ['floor-lamp', 'bedside-lamp']),
    ('fans', ['ceiling-fan', 'exhaust-fan']),
    ('fan', ['ceiling-fan', 'exhaust-fan']),
    ('ac', ['ac']),
    ('tv', ['tv']),
]

ON_WORDS = ('turn on', 'switch on', 'activate', 'start')
OFF_WORDS = ('turn off', 'switch off', 'deactivate', 'stop')


def find_room(command):
    for phrase, room in ROOM_ALIASES:
        if phrase in command:
            return room
    return None


def find_device(command, room):
    """Resolve a device id mentioned in `command` within `room`."""
    available = DEVICE_REGISTRY.get(room, {})
    for phrase, candidates in DEVICE_ALIASES:
        if re.search(rf'\b{re.escape(phrase)}\b', command):
            for device_id in candidates:
                if device_id in available:
                    return device_id
    return None


def process_command(command, current_room=DEFAULT_ROOM):
    """Parse a sentence into intents. Applies nothing.

    Returns {'response': str, 'intents': [...]} where each intent is one of:
        {'action': 'set_device', 'room', 'device', 'value'}
        {'action': 'set_temperature', 'room', 'device', 'temperature'}
        {'action': 'switch_room', 'room'}
    """
    command = (command or '').lower().strip()
    result = {'response': "Sorry, I didn't understand that command.", 'intents': []}

    if not command:
        return result

    if current_room not in DEVICE_REGISTRY:
        current_room = DEFAULT_ROOM

    # "switch to the bedroom" / "go to kitchen"
    if re.search(r'\b(switch|go|move|navigate)\s+to\b', command):
        room = find_room(command)
        if room:
            result['intents'].append({'action': 'switch_room', 'room': room})
            result['response'] = f"Switched to {room_name(room)}"
        else:
            result['response'] = "I couldn't find that room."
        return result

    if 'list devices' in command or 'what devices' in command:
        room = find_room(command) or current_room
        names = [device_name(room, d) for d in DEVICE_REGISTRY.get(room, {})]
        result['response'] = f"{room_name(room)} has: {', '.join(names)}"
        return result

    if 'list rooms' in command or 'what rooms' in command:
        result['response'] = "Rooms: " + ', '.join(
            room_name(r) for r in DEVICE_REGISTRY)
        return result

    room = find_room(command) or current_room
    device_id = find_device(command, room)

    # Temperature: "set the ac to 24", "set temperature to 24 degrees"
    if 'temperature' in command or 'degrees' in command or (
            device_id == 'ac' and re.search(r'\bset\b', command)):
        match = re.search(r'(\d+)', command)
        if not match:
            result['response'] = "What temperature should I set?"
            return result
        if not supports_temperature(room, 'ac'):
            result['response'] = f"{room_name(room)} has no temperature control."
            return result

        temperature = clamp_temperature(match.group(1))
        result['intents'].append({'action': 'set_temperature', 'room': room,
                                  'device': 'ac', 'temperature': temperature})
        result['response'] = f"Set {room_name(room)} AC to {temperature}°C"
        return result

    if not device_id:
        result['response'] = f"I couldn't find that device in the {room_name(room)}."
        return result

    if any(word in command for word in ON_WORDS):
        value = True
    elif any(word in command for word in OFF_WORDS):
        value = False
    else:
        result['response'] = (
            f"Should I turn the {device_name(room, device_id)} on or off?")
        return result

    result['intents'].append({'action': 'set_device', 'room': room,
                              'device': device_id, 'value': value})
    result['response'] = (
        f"Turned {'on' if value else 'off'} the "
        f"{device_name(room, device_id)} in the {room_name(room)}")
    return result

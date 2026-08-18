"""The parser is pure, so these tests need no app, database or socket."""

import pytest

from voice_assistant import (DEVICE_REGISTRY, MAX_TEMPERATURE, MIN_TEMPERATURE,
                             find_device, find_room, process_command)


@pytest.mark.parametrize('command,room', [
    ('turn on the light in the living room', 'living-room'),
    ('turn on the light in the livingroom', 'living-room'),
    ('lights in the bedroom', 'bedroom'),
    ('kitchen lights', 'kitchen'),
    ('turn on the lounge tv', 'living-room'),
])
def test_find_room(command, room):
    assert find_room(command) == room


def test_find_room_returns_none_when_absent():
    assert find_room('turn on the lights') is None


@pytest.mark.parametrize('command,room,device', [
    ('turn on the main light', 'kitchen', 'main-light'),
    ('turn on the counter light', 'kitchen', 'counter-light'),
    ('turn on the lamp', 'bedroom', 'bedside-lamp'),
    ('turn on the lamp', 'living-room', 'floor-lamp'),
    ('turn on the fan', 'bedroom', 'ceiling-fan'),
    ('turn on the fan', 'kitchen', 'exhaust-fan'),
    ('turn on the television', 'living-room', 'tv'),
    ('turn on the fridge', 'kitchen', 'refrigerator'),
    ('turn on the air conditioner', 'living-room', 'ac'),
])
def test_find_device_resolves_per_room(command, room, device):
    assert find_device(command, room) == device


def test_find_device_ignores_devices_the_room_does_not_have():
    # The kitchen has no AC and no TV.
    assert find_device('turn on the ac', 'kitchen') is None
    assert find_device('turn on the tv', 'kitchen') is None


def test_turn_on_produces_a_set_device_intent():
    result = process_command('turn on the floor lamp', 'living-room')
    assert result['intents'] == [{'action': 'set_device', 'room': 'living-room',
                                  'device': 'floor-lamp', 'value': True}]
    assert 'Floor Lamp' in result['response']


def test_named_room_overrides_the_current_room():
    result = process_command('turn off the lights in the kitchen', 'bedroom')
    assert result['intents'][0]['room'] == 'kitchen'
    assert result['intents'][0]['value'] is False


def test_temperature_intent():
    result = process_command('set temperature to 24', 'bedroom')
    assert result['intents'] == [{'action': 'set_temperature', 'room': 'bedroom',
                                  'device': 'ac', 'temperature': 24}]


@pytest.mark.parametrize('spoken,expected', [
    ('set temperature to 5', MIN_TEMPERATURE),
    ('set temperature to 99', MAX_TEMPERATURE),
])
def test_temperature_is_clamped(spoken, expected):
    result = process_command(spoken, 'bedroom')
    assert result['intents'][0]['temperature'] == expected


def test_temperature_in_a_room_without_ac():
    result = process_command('set temperature to 24', 'kitchen')
    assert result['intents'] == []
    assert 'no temperature control' in result['response'].lower()


def test_switch_room_intent():
    result = process_command('switch to the kitchen', 'living-room')
    assert result['intents'] == [{'action': 'switch_room', 'room': 'kitchen'}]


def test_switch_on_is_not_mistaken_for_switch_to():
    result = process_command('switch on the tv', 'living-room')
    assert result['intents'][0]['action'] == 'set_device'
    assert result['intents'][0]['value'] is True


def test_unknown_command_changes_nothing():
    result = process_command('make me a sandwich', 'kitchen')
    assert result['intents'] == []


def test_missing_on_or_off_asks_instead_of_guessing():
    result = process_command('the main light', 'kitchen')
    assert result['intents'] == []
    assert 'on or off' in result['response']


def test_empty_command_is_safe():
    assert process_command('', 'kitchen')['intents'] == []
    assert process_command(None, 'kitchen')['intents'] == []


def test_unknown_current_room_falls_back_to_the_default():
    result = process_command('turn on the tv', 'garage')
    assert result['intents'][0]['room'] == 'living-room'


def test_list_commands_report_the_catalogue():
    assert 'Exhaust Fan' in process_command('list devices in the kitchen')['response']
    assert 'Bedroom' in process_command('list rooms')['response']


def test_every_registry_device_is_reachable_by_voice():
    """A device nobody can say the name of is a device nobody can use."""
    unreachable = []
    for room, devices in DEVICE_REGISTRY.items():
        for device_id in devices:
            spoken = device_id.replace('-', ' ')
            if find_device(f'turn on the {spoken}', room) != device_id:
                unreachable.append(f'{room}/{device_id}')
    assert unreachable == []

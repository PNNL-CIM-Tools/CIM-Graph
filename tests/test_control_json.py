"""Control value streams (cimgraph.updaters.control_json).

The writer builds the message from {control: value} with each control's interpreting
attributes, and the reader gives back {control mRID: value} in the control's unit.
"""
import json

import cimprofiles.cim18.cim18v17 as cim
import pytest

from cimgraph.updaters.control_json import read_control_stream, write_control_stream

CIM = 'http://cim.ucaiug.io/cim101/draft#'
SET_POINT = '4a1f0c2e-1111-4222-8333-444455556666'
MACHINE = '9c2e0c2e-1111-4222-8333-444455556666'
COMMAND = '0d7c2f54-3d0b-4b41-9a8e-6f1c2b3a4d5e'
BREAKER = '9e8d7c6b-5a49-4382-a1b0-c9d8e7f6a5b4'
ALIASES = '1b359f1a-ba3a-499a-ab1c-570b2837e429'
RAISE_LOWER = '7f3e2d1c-0b9a-4876-8543-210fedcba987'
TAP = '5a4b3c2d-1e0f-4a9b-8c7d-6e5f4a3b2c1d'
TIME = '2026-12-07T10:00:00Z'


@pytest.fixture
def register():
    """A MW SetPoint on a machine, a switch position Command and a tap RaiseLowerCommand."""
    set_point = cim.SetPoint(mRID=SET_POINT, name='G1 MW', controlType='ThreePhaseActivePower',
                             unitMultiplier=cim.UnitMultiplier.M, unitSymbol=cim.UnitSymbol.W,
                             PowerSystemResource=cim.SynchronousMachine(mRID=MACHINE))
    command = cim.Command(mRID=COMMAND, controlType='SwitchPosition',
                          PowerSystemResource=cim.Breaker(mRID=BREAKER),
                          ValueAliasSet=cim.ValueAliasSet(mRID=ALIASES))
    raise_lower = cim.RaiseLowerCommand(mRID=RAISE_LOWER, controlType='TapPosition',
                                        PowerSystemResource=cim.RatioTapChanger(mRID=TAP))
    return set_point, command, raise_lower


def test_writes_each_control_with_its_attributes_value_and_time(register):
    set_point, command, raise_lower = register
    message = write_control_stream({set_point: -150, command: 1, raise_lower: -2}, timestamp=TIME)
    assert message == {
        'SetPoint': [{'mRID': SET_POINT, 'name': 'G1 MW', 'controlType': 'ThreePhaseActivePower',
                      'unitMultiplier': f'{CIM}UnitMultiplier.M', 'unitSymbol': f'{CIM}UnitSymbol.W',
                      'PowerSystemResources': {'mRID': MACHINE}, 'value': -150.0, 'timeStamp': TIME}],
        'Command': [{'mRID': COMMAND, 'controlType': 'SwitchPosition',
                     'PowerSystemResources': {'mRID': BREAKER}, 'ValueAliasSet': {'mRID': ALIASES},
                     'value': 1, 'timeStamp': TIME}],
        'RaiseLowerCommand': [{'mRID': RAISE_LOWER, 'controlType': 'TapPosition',
                               'PowerSystemResources': {'mRID': TAP}, 'value': -2, 'timeStamp': TIME}],
    }


def test_reads_back_control_values(register):
    set_point, command, raise_lower = register
    message = write_control_stream({set_point: -150, command: 1, raise_lower: -2}, timestamp=TIME)
    assert read_control_stream(json.loads(json.dumps(message))) == {SET_POINT: -150.0, COMMAND: 1,
                                                                    RAISE_LOWER: -2}


def test_a_unit_value_is_converted_to_its_set_points_unit(register):
    set_point, _, _ = register
    message = write_control_stream({set_point: cim.ActivePower(-150, 'kW')}, timestamp=TIME)
    assert message['SetPoint'][0]['value'] == pytest.approx(-0.15)

    set_point.unitSymbol = None
    with pytest.raises(ValueError, match='no unitSymbol'):
        write_control_stream({set_point: cim.ActivePower(-150, 'kW')}, timestamp=TIME)


@pytest.mark.parametrize('index, value, error', [
    (0, float('inf'), 'finite number'),
    (0, True, 'finite number'),
    (0, '1', 'finite number'),
    (1, 0.5, 'Command value is an integer'),
    (1, True, 'Command value is an integer'),
    (2, 1.0, 'RaiseLowerCommand value is an integer'),
])
def test_a_value_not_of_its_class_kind_is_refused(register, index, value, error):
    control = register[index]
    with pytest.raises(ValueError, match=error):
        write_control_stream({control: value}, timestamp=TIME)
    class_name = type(control).__name__
    message = {class_name: [{'mRID': control.uri(), 'value': value, 'timeStamp': TIME}]}
    with pytest.raises(ValueError, match=error):
        read_control_stream(message)


def test_write_raises_on_no_values_or_another_class():
    with pytest.raises(ValueError, match='No control values'):
        write_control_stream({}, timestamp=TIME)
    with pytest.raises(TypeError, match='not a SetPoint'):
        write_control_stream({cim.AccumulatorReset(): 1}, timestamp=TIME)


@pytest.mark.parametrize('message, error', [
    ([], 'is an object'),
    ({}, 'No SetPoint'),
    ({'Analog': []}, 'Unknown keys'),
    ({'Command': {}}, 'not a list'),
    ({'Command': [{'value': 1, 'timeStamp': TIME}]}, "no 'mRID'"),
    ({'Command': [{'mRID': COMMAND, 'timeStamp': TIME}]}, "no 'value'"),
    ({'Command': [{'mRID': COMMAND, 'value': 1}]}, "no 'timeStamp'"),
    ({'Command': [{'mRID': COMMAND, 'value': 1, 'timeStamp': TIME},
                  {'mRID': COMMAND, 'value': 0, 'timeStamp': TIME}]}, 'again'),
])
def test_read_raises_on_a_message_it_cannot_read(message, error):
    with pytest.raises(ValueError, match=error):
        read_control_stream(message)

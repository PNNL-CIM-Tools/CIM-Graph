"""Control values as a JSON stream, as the pair to ``measurement_json``'s measurement values.

A measurement stream says what a sensor read; a control stream says what a control is
commanded to: "set this control to this value at this time", keyed by the control's mRID.

**Payload.** ``measurement_json``'s shape, one list per control class, each control with the
attributes that interpret its value, and its ``value`` and ``timeStamp``::

    {"SetPoint": [{"mRID": "4a1f...", "name": "G1 MW", "controlType": "ThreePhaseActivePower",
                   "unitMultiplier": "http://iec.ch/TC57/CIM100#UnitMultiplier.M",
                   "unitSymbol": "http://iec.ch/TC57/CIM100#UnitSymbol.W",
                   "PowerSystemResources": {"mRID": "9c2e..."},
                   "value": -150.0, "timeStamp": "2026-12-07T10:00:00Z"}],
     "Command": [{..., "controlType": "SwitchPosition", "ValueAliasSet": {"mRID": "..."},
                  "value": 1, "timeStamp": "..."}],
     "RaiseLowerCommand": [{..., "controlType": "TapPosition", "value": -2, "timeStamp": "..."}]}

Enumeration IRIs are in the profile's namespace, as in ``measurement_json`` (the example is
cim17's; cim18v17 writes ``http://cim.ucaiug.io/cim101/draft#``).
A control carries one value per message, so ``value`` and ``timeStamp`` sit on the control
itself, not in a list. Keys and references are written as in ``measurement_json``: every
``mRID`` holds the object's identifier (``uri()``), and ``PowerSystemResource`` is written as
``PowerSystemResources``, so a control and the sensor on its resource name it alike.

**Values.**

- ``SetPoint``: a number (``SetPoint.value`` is a Float) in the control's ``unitMultiplier``
  and ``unitSymbol``. A ``CIMUnit`` is converted to that unit with ``.to()``.
- ``Command``: an integer (``Command.value``), read through its ``ValueAliasSet``.
- ``RaiseLowerCommand``: a signed integer count of steps, positive to raise and negative to
  lower. CIM gives it no ``value``; it moves its set point by pulses of one step each.

Booleans are refused as integers, and a ``SetPoint`` value must be finite.
"""

from __future__ import annotations

import math

from cimprofiles.units import CIMUnit

from cimgraph.updaters.measurement_json import (
    _entry,
    _list,
    _measurement_unit,
    _required,
)

__all__ = [
    'read_control_stream',
    'write_control_stream',
]

CONTROL_CLASSES = ('SetPoint', 'Command', 'RaiseLowerCommand')

# Written with each control, when its class has the attribute and it is set
CONTROL_ATTRIBUTES = ('name', 'controlType', 'unitMultiplier', 'unitSymbol',
                      'maxValue', 'minValue', 'normalValue',
                      'PowerSystemResource', 'ValueAliasSet')


def _control_class(control) -> str:
    """'SetPoint', 'Command' or 'RaiseLowerCommand': the control class control is or specializes."""
    for parent in type(control).__mro__:
        if parent.__name__ in CONTROL_CLASSES:
            return parent.__name__
    raise TypeError(f'{type(control).__name__} is not a {", ".join(CONTROL_CLASSES)}; '
                    f'a control stream carries only those')


def _checked_value(class_name: str, value: object, where: str) -> int | float:
    """value as the payload carries it for a class_name control, or a ValueError."""
    is_integer = isinstance(value, int) and not isinstance(value, bool)
    if class_name == 'SetPoint':
        is_number = is_integer or isinstance(value, float)
        if not is_number or not math.isfinite(value):
            raise ValueError(f'{where} has value {value!r}; a SetPoint value is a finite number')
        return float(value)
    if not is_integer:
        raise ValueError(f'{where} has value {value!r}; a {class_name} value is an integer')
    return value


# -------------------------------------------------------------------------
# Writing
# -------------------------------------------------------------------------

def write_control_stream(values: dict, *, timestamp: str) -> dict:
    """Build a control stream message from control values.

    Args:
        values: ``{control: value}``, each control a ``SetPoint``, ``Command`` or
            ``RaiseLowerCommand`` and each value as the module notes give it. Controls are
            listed in the order given; the controls themselves are not changed.
        timestamp: the ISO 8601 ``timeStamp`` of every value in the message.

    Returns:
        The message, with a ``SetPoint``, ``Command`` and/or ``RaiseLowerCommand`` list.

    Raises:
        TypeError: for a control that is not one of those classes.
        ValueError: if there are no values, a value is not of its class's kind, or a
            ``CIMUnit`` is given for a SetPoint with no unitSymbol.
    """
    if not values:
        raise ValueError('No control values to write')
    message: dict[str, list[dict]] = {}
    for control, value in values.items():
        class_name = _control_class(control)
        where = f'{class_name} {control.uri()}'
        if class_name == 'SetPoint' and isinstance(value, CIMUnit):
            value = value.to(_measurement_unit(control))
        entry = {'mRID': control.uri(), **_entry(control, CONTROL_ATTRIBUTES),
                 'value': _checked_value(class_name, value, where), 'timeStamp': timestamp}
        message.setdefault(class_name, []).append(entry)
    return message


# -------------------------------------------------------------------------
# Reading
# -------------------------------------------------------------------------

def read_control_stream(message: dict) -> dict:
    """Read a control stream message into its values, keyed by control identifier.

    The message is the shape :func:`write_control_stream` builds, and the result is what a
    dispatcher takes: ``{control mRID: value}``, each value in its control's unit, a
    ``SetPoint`` value as a float and a ``Command`` or ``RaiseLowerCommand`` value as an
    integer. The other attributes and the ``timeStamp`` are checked for presence, not returned.

    Raises:
        ValueError: if the message has none of the control lists, has any other key, lists a
            control twice, or a control misses ``mRID``, ``value`` or ``timeStamp`` or has a
            value not of its class's kind. A message that cannot be read is never one that
            read nothing.
    """
    if not isinstance(message, dict):
        raise ValueError(f'A control stream message is an object, not {type(message).__name__}')
    unknown = sorted(set(message) - set(CONTROL_CLASSES))
    if unknown:
        raise ValueError(f'Unknown keys {unknown} in the message; a control stream has '
                         f'only {list(CONTROL_CLASSES)} lists')
    if not message:
        raise ValueError(f'No {", ".join(CONTROL_CLASSES)} list in the message')

    control_values: dict[str, int | float] = {}
    for class_name in CONTROL_CLASSES:
        for index, entry in enumerate(_list(message.get(class_name, []), class_name)):
            where = f'{class_name}[{index}]'
            mrid = _required(entry, 'mRID', where)
            _required(entry, 'timeStamp', where)
            value = _checked_value(class_name, _required(entry, 'value', where), where)
            if mrid in control_values:
                raise ValueError(f'{where} lists control {mrid} again; a message commands a '
                                 f'control once')
            control_values[mrid] = value
    return control_values

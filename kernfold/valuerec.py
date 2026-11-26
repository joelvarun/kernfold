"""ValueRecord handling.

A pair adjustment is represented as an 8-tuple of integers:

    (xp1, yp1, xa1, ya1, xp2, yp2, xa2, ya2)

Value1 fields come first, Value2 fields second. The all-zero tuple means
"no adjustment", which is behaviourally identical to the pair being absent.
Lookups that carry Device or VariationIndex tables are out of scope and are
reported as such by the extractor rather than silently flattened.
"""

from fontTools.ttLib.tables.otBase import ValueRecord

FIELDS = ("XPlacement", "YPlacement", "XAdvance", "YAdvance")
MASKS = (0x0001, 0x0002, 0x0004, 0x0008)
DEVICE_FIELDS = ("XPlaDevice", "YPlaDevice", "XAdvDevice", "YAdvDevice")

ZERO = (0,) * 8


class DeviceTablePresent(Exception):
    """Raised when a ValueRecord carries a Device or VariationIndex table."""


def read_value(v):
    """Turn an otBase.ValueRecord into a 4-tuple of ints."""
    if v is None:
        return (0, 0, 0, 0)
    for name in DEVICE_FIELDS:
        if getattr(v, name, None) is not None:
            raise DeviceTablePresent(name)
    return tuple(int(getattr(v, name, 0) or 0) for name in FIELDS)


def read_pair(v1, v2):
    return read_value(v1) + read_value(v2)


def value_format(tuples, half):
    """Smallest ValueFormat mask covering `half` (0 for Value1, 1 for Value2)."""
    fmt = 0
    base = 4 * half
    for t in tuples:
        for i, mask in enumerate(MASKS):
            if t[base + i]:
                fmt |= mask
    return fmt


def format_size(fmt):
    return 2 * bin(fmt).count("1")


def pair_size(fmt1, fmt2):
    """Bytes occupied by one (Value1, Value2) pair under the given formats."""
    return format_size(fmt1) + format_size(fmt2)


def make_record(t, half, fmt):
    """Build a ValueRecord with exactly the fields required by `fmt`."""
    if not fmt:
        return None
    rec = ValueRecord()
    base = 4 * half
    for i, (name, mask) in enumerate(zip(FIELDS, MASKS)):
        if fmt & mask:
            setattr(rec, name, int(t[base + i]))
    return rec


def make_minimal_records(t):
    """Per-pair records that carry only their non-zero fields.

    This is what a compiler emits when it has nothing but a pair list, and is
    what `fontTools.otlLib.builder.buildPairPosGlyphs` groups subtables by.
    """
    rec1 = ValueRecord()
    rec2 = ValueRecord()
    for i, name in enumerate(FIELDS):
        if t[i]:
            setattr(rec1, name, int(t[i]))
        if t[4 + i]:
            setattr(rec2, name, int(t[4 + i]))
    return rec1, (rec2 if rec2.getFormat() else None)

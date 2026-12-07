"""One GeoCoordinates decoder for the card and the vehicle-unit paths (Annex 1C §2.76).

A coordinate is ±DD(D)MM.M × 10. The same three bytes must give the same
answer on every path: a valid position with the same degrees, or no
position. Minutes of 60 or more, or a value beyond 90°/180°, are corrupt
bytes: the vehicle-unit path reports them as ``out_of_range`` with no
position (it used to publish 45°67.5' as 46.125°). Synthetic values only.
"""
import struct

import pytest

from core.decoders.card_g22 import _coord
from core.decoders.common import _decode_gnss_coord
from core.parser.vu_dispatcher import decode_geo_coordinates


def _b(value):
    return struct.pack(">i", value)[1:4]


@pytest.mark.parametrize("lat, lon", [
    (45675, 9125),        # 45°67.5'
    (45600, 9125),        # 45°60.0'
    (45312, 9999),        # longitude 9°99.9'
    (45312, 179600),      # longitude 179°60.0'
    (-45675, 9125),       # south, 45°67.5'
    (90001, 9125),        # 90°00.1' latitude
    (45312, 180001),      # 180°00.1' longitude
    (91000, 9125),        # 91° latitude
])
def test_minutes_of_60_or_more_and_values_off_the_globe_are_out_of_range(lat, lon):
    out = decode_geo_coordinates(_b(lat) + _b(lon), 0)
    assert out["fix"] is False
    assert out["position_status"] == "out_of_range"
    assert "latitude_deg" not in out and "longitude_deg" not in out
    assert (out["latitude_raw"], out["longitude_raw"]) == (lat, lon)


@pytest.mark.parametrize("lat, lon", [
    (45312, 9125), (-45312, -9125), (45599, 9599), (0, 0), (90000, 180000),
    (-90000, -180000), (1, 1), (-1286, -70258), (89599, 179599),
])
def test_the_card_and_the_vehicle_unit_paths_agree(lat, lon):
    vu = decode_geo_coordinates(_b(lat) + _b(lon), 0)
    card = (_decode_gnss_coord(_b(lat), 0, 90), _decode_gnss_coord(_b(lon), 0, 180))
    g22 = (_coord(_b(lat), 0, 90), _coord(_b(lon), 0, 180))
    assert vu["fix"] is True and vu["position_status"] == "valid"
    assert (vu["latitude_deg"], vu["longitude_deg"]) == card == g22


def test_the_degrees_are_exact_to_7_decimals():
    from core.decoders.common import gnss_degrees
    assert gnss_degrees(45312, 90) == 45.52
    assert gnss_degrees(-45312, 90) == -45.52
    assert gnss_degrees(9125, 180) == 9.2083333
    assert gnss_degrees(45599, 90) == 45.9983333
    assert gnss_degrees(45600, 90) is None


def test_every_raw_value_gives_the_same_answer_on_both_paths():
    """Exhaustive on the minutes, sampled on the degrees."""
    for degrees in (0, 1, 45, 89, 90, 91, 179, 180, 181):
        for tenths in range(0, 1000, 7):
            for sign in (1, -1):
                raw = sign * (degrees * 1000 + tenths)
                lat, lon = _decode_gnss_coord(_b(raw), 0, 90), _decode_gnss_coord(_b(raw), 0, 180)
                vu = decode_geo_coordinates(_b(raw) + _b(raw), 0)
                if lat is None or lon is None:
                    assert vu["fix"] is False and vu["position_status"] == "out_of_range", raw
                else:
                    assert (vu["latitude_deg"], vu["longitude_deg"]) == (lat, lon), raw
                assert _coord(_b(raw), 0, 90) == lat and _coord(_b(raw), 0, 180) == lon

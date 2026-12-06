"""Day records shared by the Daily Activities dashboard tests.

They used to live in ``test_gui_driving_rules.py``, the tests of the older
per-day driving check, which the window no longer uses (P-5).
"""

#: 10 h 15 min of unbroken driving.
FLAGGED_DAY = {
    "date": "01/05/2025",
    "changes": [
        {"activity": "DRIVE", "time": "00:00", "slot": "First"},
        {"activity": "REST", "time": "10:15", "slot": "First"},
    ],
}

#: 8 h of driving in two 4 h stretches.
CLEAN_DAY = {
    "date": "02/05/2025",
    "changes": [
        {"activity": "DRIVE", "time": "00:00", "slot": "First"},
        {"activity": "REST", "time": "04:00", "slot": "First"},
        {"activity": "DRIVE", "time": "04:45", "slot": "First"},
        {"activity": "REST", "time": "08:45", "slot": "First"},
    ],
}

#: A card-file payload with the bits the row tooltips are built from: a vehicle
#: plate (the "# Vehicles" cell tooltip) and one event on the first day (the
#: "Ev" cell tooltip).
CARD_DATA = {
    "metadata": {"is_vu": False},
    "vehicle": {"plate": "AB123CD", "registration_nation": "I", "vin": "WVWZZZ1J"},
    "events": [{"begin": "2025-05-01T09:30:00", "description": "Overspeed"}],
}

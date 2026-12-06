from datetime import datetime

from app.services.booking_service import book_slot, generate_request_token
from app.services.schedule_service import add_slot, create_day, transition_day


FUTURE_DATE = "2099-07-20"
BOOKING_NOW = datetime(2099, 7, 19, 10, 0, 0)


def create_open_day(connection, date=FUTURE_DATE, capacity=8, slots=None):
    create_day(connection, date, capacity)
    slot_rows = []
    for sequence, pair in enumerate(slots or [("08:00", "08:30")], 1):
        slot_rows.append(add_slot(connection, date, pair[0], pair[1], sequence=sequence))
    transition_day(connection, date, "OPEN", now=BOOKING_NOW)
    return slot_rows


def booking_data(index=1):
    return {
        "patient_name": "测试人员%d" % index,
        "patient_identifier": "ID-%04d" % index,
        "department": "测试部门",
        "phone": "020-12345678",
        "remarks": "自动化测试",
    }


def create_booking(paths, connection, index=1):
    slot = create_open_day(connection)[0]
    return book_slot(
        paths["database"],
        slot["id"],
        generate_request_token(),
        booking_data(index),
        "192.168.100.20",
        now=BOOKING_NOW,
    )


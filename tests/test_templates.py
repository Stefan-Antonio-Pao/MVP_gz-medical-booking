import pytest

from app.errors import ConflictError
from app.services.booking_service import book_slot, generate_request_token
from app.services.schedule_service import add_slot, create_day
from app.services.template_service import (
    add_template_item,
    apply_template,
    copy_day_slots,
    create_template,
)
from tests.helpers import BOOKING_NOW, booking_data, create_open_day


def test_template_overlap_append_and_atomic_rollback(connection):
    template = create_template(connection, "上午模板")
    add_template_item(connection, template["id"], "08:00", "08:30")
    add_template_item(connection, template["id"], "08:30", "09:00")
    with pytest.raises(ConflictError):
        add_template_item(connection, template["id"], "08:20", "08:40")
    create_day(connection, "2099-08-10", 3)
    add_slot(connection, "2099-08-10", "09:00", "09:30")
    assert apply_template(connection, template["id"], "2099-08-10", "append") == 2
    assert connection.execute(
        "SELECT COUNT(*) FROM time_slot s JOIN schedule_day d ON d.id=s.schedule_day_id WHERE d.date='2099-08-10'"
    ).fetchone()[0] == 3

    create_day(connection, "2099-08-11", 3)
    add_slot(connection, "2099-08-11", "08:15", "08:45")
    with pytest.raises(ConflictError):
        apply_template(connection, template["id"], "2099-08-11", "append")
    assert connection.execute(
        "SELECT COUNT(*) FROM time_slot s JOIN schedule_day d ON d.id=s.schedule_day_id WHERE d.date='2099-08-11'"
    ).fetchone()[0] == 1


def test_replace_rejects_any_booking_history(paths, connection):
    source_slots = create_open_day(connection, date="2099-08-12", slots=[("10:00", "10:30")])
    target_slots = create_open_day(connection, date="2099-08-13", slots=[("11:00", "11:30")])
    booking = book_slot(
        paths["database"],
        target_slots[0]["id"],
        generate_request_token(),
        booking_data(),
        "127.0.0.1",
        now=BOOKING_NOW,
    )
    assert booking["id"]
    with pytest.raises(ConflictError):
        copy_day_slots(connection, "2099-08-12", "2099-08-13", "replace")
    assert source_slots[0]["start_time"] == "10:00"


def test_replace_without_history_creates_independent_records(connection):
    create_day(connection, "2099-08-14", 2)
    source = add_slot(connection, "2099-08-14", "14:00", "14:45")
    create_day(connection, "2099-08-15", 2)
    add_slot(connection, "2099-08-15", "09:00", "09:15")
    assert copy_day_slots(connection, "2099-08-14", "2099-08-15", "replace") == 1
    target = connection.execute(
        "SELECT s.* FROM time_slot s JOIN schedule_day d ON d.id=s.schedule_day_id WHERE d.date='2099-08-15'"
    ).fetchone()
    assert target["id"] != source["id"]
    assert target["start_time"] == source["start_time"]


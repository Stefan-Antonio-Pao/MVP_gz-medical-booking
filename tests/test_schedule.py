from datetime import datetime

import pytest

from app.errors import ConflictError, ValidationError
from app.services.schedule_service import (
    add_slot,
    change_slot_status,
    create_day,
    edit_slot,
    transition_day,
    update_day,
)


def test_day_capacity_and_state_machine(connection):
    day = create_day(connection, "2099-08-01", 2)
    assert day["status"] == "DRAFT"
    with pytest.raises(ConflictError):
        transition_day(connection, day["date"], "OPEN")
    add_slot(connection, day["date"], "08:10", "08:35")
    opened = transition_day(connection, day["date"], "OPEN")
    assert opened["status"] == "OPEN"
    closed = transition_day(connection, day["date"], "CLOSED")
    assert closed["status"] == "CLOSED"
    assert transition_day(connection, day["date"], "OPEN")["status"] == "OPEN"
    assert transition_day(connection, day["date"], "FINISHED")["status"] == "FINISHED"
    with pytest.raises(ConflictError):
        transition_day(connection, day["date"], "OPEN")


@pytest.mark.parametrize(
    "start,end",
    [
        ("08:15", "08:45"),
        ("07:45", "08:15"),
        ("07:30", "09:30"),
        ("08:10", "08:20"),
        ("08:00", "09:00"),
    ],
)
def test_all_overlap_types_are_rejected(connection, start, end):
    create_day(connection, "2099-08-02", 8)
    add_slot(connection, "2099-08-02", "08:00", "09:00")
    with pytest.raises(ConflictError):
        add_slot(connection, "2099-08-02", start, end)


def test_touching_arbitrary_slots_and_capacity(connection):
    create_day(connection, "2099-08-03", 2)
    first = add_slot(connection, "2099-08-03", "08:10", "08:35")
    second = add_slot(connection, "2099-08-03", "08:35", "09:05")
    assert second["start_time"] == first["end_time"]
    with pytest.raises(ConflictError):
        add_slot(connection, "2099-08-03", "09:30", "10:10")
    with pytest.raises(ConflictError):
        update_day(connection, "2099-08-03", 1)


def test_slot_validation_disable_restore_and_cancel(connection):
    create_day(connection, "2099-08-04", 2)
    slot = add_slot(connection, "2099-08-04", "13:20", "13:50")
    with pytest.raises(ValidationError):
        add_slot(connection, "2099-08-04", "14:00", "14:00")
    disabled = change_slot_status(connection, slot["id"], "DISABLED")
    assert disabled["status"] == "DISABLED"
    add_slot(connection, "2099-08-04", "13:20", "14:20")
    with pytest.raises(ConflictError):
        change_slot_status(connection, slot["id"], "AVAILABLE")
    edited = edit_slot(connection, slot["id"], "14:20", "14:45", sequence=9)
    assert edited["sequence"] == 9
    restored = change_slot_status(connection, slot["id"], "AVAILABLE")
    assert restored["status"] == "AVAILABLE"
    cancelled = change_slot_status(connection, slot["id"], "CANCELLED")
    assert cancelled["status"] == "CANCELLED"
    with pytest.raises(ConflictError):
        change_slot_status(connection, slot["id"], "AVAILABLE")


def test_cancelled_history_does_not_block_replacement_slot(connection):
    create_day(connection, "2099-08-05", 1)
    old_slot = add_slot(connection, "2099-08-05", "14:00", "14:30")
    change_slot_status(connection, old_slot["id"], "CANCELLED")
    replacement = add_slot(connection, "2099-08-05", "14:00", "14:30")
    assert replacement["id"] != old_slot["id"]
    assert replacement["status"] == "AVAILABLE"


def test_past_date_and_cancellation_reason(connection):
    create_day(connection, "2000-01-01", 1)
    add_slot(connection, "2000-01-01", "08:00", "08:30")
    with pytest.raises(ConflictError):
        transition_day(connection, "2000-01-01", "OPEN")
    with pytest.raises(ValidationError):
        transition_day(connection, "2000-01-01", "CANCELLED", reason="x")
    cancelled = transition_day(connection, "2000-01-01", "CANCELLED", reason="日期取消")
    assert cancelled["status"] == "CANCELLED"


def test_registration_window_validation(connection):
    with pytest.raises(ValidationError):
        create_day(
            connection,
            "2099-09-01",
            8,
            "2099-09-01 12:00:00",
            "2099-09-01 11:00:00",
        )
    create_day(
        connection,
        "2099-09-01",
        8,
        "2099-08-01 08:00:00",
        "2099-08-31 18:00:00",
    )

from datetime import datetime

import pytest

from app.errors import ConflictError, IdempotencyConflictError, NotFoundError, ValidationError
from app.services.booking_service import book_slot, generate_request_token, void_booking
from app.services.schedule_service import add_slot, create_day, edit_slot, transition_day
from tests.helpers import BOOKING_NOW, booking_data, create_open_day


def test_booking_success_and_idempotent_retry(paths, connection):
    slot = create_open_day(connection)[0]
    token = generate_request_token()
    first = book_slot(
        paths["database"], slot["id"], token, booking_data(), "192.168.100.20", now=BOOKING_NOW
    )
    second = book_slot(
        paths["database"], slot["id"], token, booking_data(), "192.168.100.20", now=BOOKING_NOW
    )
    assert first["id"] == second["id"]
    assert first["confirmation_number"] == second["confirmation_number"]
    assert connection.execute("SELECT COUNT(*) FROM booking").fetchone()[0] == 1
    assert connection.execute("SELECT status FROM time_slot WHERE id = ?", (slot["id"],)).fetchone()[0] == "BOOKED"
    with pytest.raises(IdempotencyConflictError):
        book_slot(
            paths["database"], slot["id"], token, booking_data(2), "192.168.100.20", now=BOOKING_NOW
        )


def test_booking_validation_and_day_checks(paths, connection):
    slot = create_open_day(connection)[0]
    bad = booking_data()
    bad["patient_name"] = ""
    with pytest.raises(ValidationError) as exc:
        book_slot(
            paths["database"], slot["id"], generate_request_token(), bad, "127.0.0.1", now=BOOKING_NOW
        )
    assert "patient_name" in exc.value.field_errors
    with pytest.raises(ConflictError):
        book_slot(
            paths["database"],
            slot["id"],
            generate_request_token(),
            booking_data(),
            "127.0.0.1",
            now=datetime(2100, 1, 1),
        )


def test_void_preserves_data_and_cancels_slot(paths, connection):
    slot = create_open_day(connection)[0]
    booking = book_slot(
        paths["database"],
        slot["id"],
        generate_request_token(),
        booking_data(),
        "127.0.0.1",
        now=BOOKING_NOW,
    )
    original_name = booking["patient_name"]
    with pytest.raises(ValidationError):
        void_booking(connection, booking["id"], "x", "admin")
    voided = void_booking(connection, booking["id"], "录入信息异常", "admin", now=BOOKING_NOW)
    assert voided["status"] == "VOIDED"
    assert voided["patient_name"] == original_name
    assert connection.execute("SELECT status FROM time_slot WHERE id = ?", (slot["id"],)).fetchone()[0] == "CANCELLED"
    with pytest.raises(ConflictError):
        void_booking(connection, booking["id"], "再次作废", "admin", now=BOOKING_NOW)


def test_void_rolls_back_when_slot_state_is_inconsistent(paths, connection):
    slot = create_open_day(connection)[0]
    booking = book_slot(
        paths["database"], slot["id"], generate_request_token(), booking_data(), "127.0.0.1", now=BOOKING_NOW
    )
    connection.execute("UPDATE time_slot SET status='CANCELLED' WHERE id=?", (slot["id"],))
    connection.commit()
    with pytest.raises(ConflictError, match="状态不一致"):
        void_booking(connection, booking["id"], "尝试作废异常记录", "admin", now=BOOKING_NOW)
    assert connection.execute("SELECT status FROM booking WHERE id=?", (booking["id"],)).fetchone()[0] == "CONFIRMED"


def test_booked_slot_cannot_be_edited(paths, connection):
    slot = create_open_day(connection)[0]
    book_slot(
        paths["database"],
        slot["id"],
        generate_request_token(),
        booking_data(),
        "127.0.0.1",
        now=BOOKING_NOW,
    )
    with pytest.raises(ConflictError):
        edit_slot(connection, slot["id"], "09:00", "09:30")


def test_booking_rejects_unopened_missing_and_bad_parameters(paths, connection):
    create_day(connection, "2099-11-01", 1)
    slot = add_slot(connection, "2099-11-01", "08:00", "08:30")
    with pytest.raises(ConflictError):
        book_slot(
            paths["database"], slot["id"], generate_request_token(), booking_data(), "127.0.0.1", now=BOOKING_NOW
        )
    with pytest.raises(NotFoundError):
        book_slot(
            paths["database"], 99999, generate_request_token(), booking_data(), "127.0.0.1", now=BOOKING_NOW
        )
    with pytest.raises(ValidationError):
        book_slot(paths["database"], "bad", generate_request_token(), booking_data(), "127.0.0.1")
    with pytest.raises(ValidationError):
        book_slot(paths["database"], slot["id"], "short", booking_data(), "127.0.0.1")


def test_booking_enforces_open_and_close_windows(paths, connection):
    create_day(
        connection,
        "2099-11-02",
        2,
        "2099-11-01 09:00:00",
        "2099-11-01 17:00:00",
    )
    first = add_slot(connection, "2099-11-02", "08:00", "08:30")
    second = add_slot(connection, "2099-11-02", "08:30", "09:00")
    transition_day(connection, "2099-11-02", "OPEN", now=datetime(2099, 11, 1, 10, 0, 0))
    with pytest.raises(ConflictError, match="尚未"):
        book_slot(
            paths["database"], first["id"], generate_request_token(), booking_data(), "127.0.0.1", now=datetime(2099, 11, 1, 8, 59, 59)
        )
    with pytest.raises(ConflictError, match="截止"):
        book_slot(
            paths["database"], second["id"], generate_request_token(), booking_data(2), "127.0.0.1", now=datetime(2099, 11, 1, 17, 0, 1)
        )


def test_confirmation_collision_retries_with_new_value(paths, connection, monkeypatch):
    slots = create_open_day(
        connection,
        date="2099-11-03",
        capacity=2,
        slots=[("08:00", "08:30"), ("08:30", "09:00")],
    )
    values = iter(["MB-20991103-COLLIDE", "MB-20991103-COLLIDE", "MB-20991103-UNIQUE"])
    monkeypatch.setattr("app.services.booking_service._generate_confirmation", lambda date: next(values))
    first = book_slot(
        paths["database"], slots[0]["id"], generate_request_token(), booking_data(), "127.0.0.1", now=BOOKING_NOW
    )
    second = book_slot(
        paths["database"], slots[1]["id"], generate_request_token(), booking_data(2), "127.0.0.1", now=BOOKING_NOW
    )
    assert first["confirmation_number"].endswith("COLLIDE")
    assert second["confirmation_number"].endswith("UNIQUE")


def test_confirmation_collision_stops_after_five_retries(paths, connection, monkeypatch):
    slots = create_open_day(
        connection,
        date="2099-11-04",
        capacity=2,
        slots=[("08:00", "08:30"), ("08:30", "09:00")],
    )
    monkeypatch.setattr(
        "app.services.booking_service._generate_confirmation",
        lambda date: "MB-20991104-ALWAYS",
    )
    book_slot(
        paths["database"], slots[0]["id"], generate_request_token(), booking_data(), "127.0.0.1", now=BOOKING_NOW
    )
    with pytest.raises(ConflictError, match="生成确认号失败"):
        book_slot(
            paths["database"], slots[1]["id"], generate_request_token(), booking_data(2), "127.0.0.1", now=BOOKING_NOW
        )
    assert connection.execute("SELECT COUNT(*) FROM booking").fetchone()[0] == 1
    assert connection.execute("SELECT status FROM time_slot WHERE id = ?", (slots[1]["id"],)).fetchone()[0] == "AVAILABLE"

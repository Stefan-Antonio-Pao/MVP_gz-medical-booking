from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from app.database import connect_database
from app.errors import ConflictError
from app.services.booking_service import book_slot, generate_request_token
from tests.helpers import BOOKING_NOW, booking_data, create_open_day


def test_twenty_tokens_compete_for_one_slot(paths, connection):
    slot = create_open_day(connection)[0]
    barrier = Barrier(20)

    def compete(index):
        barrier.wait()
        try:
            result = book_slot(
                paths["database"],
                slot["id"],
                generate_request_token(),
                booking_data(index),
                "192.168.100.%d" % (index + 10),
                now=BOOKING_NOW,
            )
            return ("success", result["confirmation_number"])
        except ConflictError:
            return ("conflict", None)

    with ThreadPoolExecutor(max_workers=20) as executor:
        results = list(executor.map(compete, range(20)))
    assert [item[0] for item in results].count("success") == 1
    assert [item[0] for item in results].count("conflict") == 19
    check = connect_database(paths["database"])
    try:
        assert check.execute("SELECT COUNT(*) FROM booking WHERE slot_id = ?", (slot["id"],)).fetchone()[0] == 1
        assert check.execute("SELECT status FROM time_slot WHERE id = ?", (slot["id"],)).fetchone()[0] == "BOOKED"
        assert check.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert check.execute("SELECT 1").fetchone()[0] == 1
    finally:
        check.close()


def test_same_token_concurrently_is_idempotent(paths, connection):
    slot = create_open_day(connection)[0]
    token = generate_request_token()
    barrier = Barrier(10)

    def submit(index):
        barrier.wait()
        return book_slot(
            paths["database"],
            slot["id"],
            token,
            booking_data(),
            "192.168.100.%d" % (index + 30),
            now=BOOKING_NOW,
        )["confirmation_number"]

    with ThreadPoolExecutor(max_workers=10) as executor:
        confirmations = list(executor.map(submit, range(10)))
    assert len(set(confirmations)) == 1
    assert connection.execute("SELECT COUNT(*) FROM booking").fetchone()[0] == 1


def test_different_slots_can_all_succeed(paths, connection):
    pairs = [("08:%02d" % (index * 10), "08:%02d" % ((index + 1) * 10)) for index in range(5)]
    slots = create_open_day(connection, capacity=5, slots=pairs)
    barrier = Barrier(5)

    def submit(index):
        barrier.wait()
        return book_slot(
            paths["database"],
            slots[index]["id"],
            generate_request_token(),
            booking_data(index + 1),
            "192.168.100.%d" % (index + 50),
            now=BOOKING_NOW,
        )["id"]

    with ThreadPoolExecutor(max_workers=5) as executor:
        identifiers = list(executor.map(submit, range(5)))
    assert len(set(identifiers)) == 5
    assert connection.execute("SELECT COUNT(*) FROM booking").fetchone()[0] == 5


"""Tests for the appointments FastMCP server: tool functions called directly and over MCP."""

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from fastmcp import Client
from fastmcp.utilities.tests import asgi_client

from services.appointments.server import (
    book_appointment,
    cancel_appointment,
    list_my_appointments,
    mcp,
)
from shared.auth import create_token

SECRET = "appointments-test-secret-at-least-32-bytes"
OTHER_SECRET = "a-different-secret-that-is-also-32-bytes"


@pytest.fixture(autouse=True)
def set_jwt_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JWT_SECRET", SECRET)


def token_for(sub: str, scopes: list[str] | None = None) -> str:
    return create_token(sub=sub, email=f"{sub}@example.com", scopes=scopes)


# Every way a token can be wrong; each must give exactly {"error": "unauthorized"}.
BAD_TOKENS = {
    "missing": lambda: None,
    "empty": lambda: "",
    "malformed": lambda: "not-a-jwt",
    "bad_signature": lambda: create_token("user-a", "a@example.com", secret=OTHER_SECRET),
    "expired": lambda: create_token("user-a", "a@example.com", exp_seconds=-60),
    "missing_scope": lambda: token_for("user-a", scopes=["docs:read"]),
}


@pytest.mark.parametrize("kind", BAD_TOKENS)
def test_every_tool_rejects_bad_tokens(kind: str) -> None:
    token = BAD_TOKENS[kind]()
    unauthorized = {"error": "unauthorized"}

    assert list_my_appointments(token=token) == unauthorized
    assert book_appointment("Dr. John Doe", "2026-12-10", "10:00", token=token) == unauthorized
    assert cancel_appointment("apt-a1", token=token) == unauthorized


def test_direct_call_without_token_argument_is_unauthorized() -> None:
    unauthorized = {"error": "unauthorized"}

    assert list_my_appointments() == unauthorized
    assert book_appointment("Dr. John Doe", "2026-12-10", "10:00") == unauthorized
    assert cancel_appointment("apt-a1") == unauthorized


def test_read_scope_cannot_write() -> None:
    read_only = token_for("user-a", scopes=["appointments:read"])

    assert isinstance(list_my_appointments(token=read_only), list)
    assert book_appointment("Dr. John Doe", "2026-12-10", "10:00", token=read_only) == {
        "error": "unauthorized"
    }
    assert cancel_appointment("apt-a1", token=read_only) == {"error": "unauthorized"}


def test_write_scope_cannot_read() -> None:
    write_only = token_for("user-a", scopes=["appointments:write"])

    assert list_my_appointments(token=write_only) == {"error": "unauthorized"}


def test_seeded_users_see_only_their_own_appointments() -> None:
    user_a = list_my_appointments(token=token_for("user-a"))
    user_b = list_my_appointments(token=token_for("user-b"))

    assert [a["doctor"] for a in user_a] == ["Dr. Sarah Smith"]
    assert [a["doctor"] for a in user_b] == ["Dr. John Doe"]


def test_bearer_header_form_is_accepted() -> None:
    appointments = list_my_appointments(token=f"Bearer {token_for('user-a')}")

    assert appointments[0]["id"] == "apt-a1"


def test_book_then_list_then_cancel() -> None:
    token = token_for("user-a")

    booked = book_appointment("Dr. John Doe", "2026-12-10", "10:00", "Chest check", token=token)

    assert booked["status"] == "success"
    appointment = booked["appointment"]
    assert appointment["doctor"] == "Dr. John Doe"
    assert appointment["date"] == "2026-12-10"
    assert appointment["time"] == "10:00"
    assert appointment["notes"] == "Chest check"
    assert appointment["status"] == "confirmed"
    assert appointment["id"] in [a["id"] for a in list_my_appointments(token=token)]

    cancelled = cancel_appointment(appointment["id"], token=token)

    assert cancelled["status"] == "success"
    statuses = {a["id"]: a["status"] for a in list_my_appointments(token=token)}
    assert statuses[appointment["id"]] == "cancelled"


def test_booking_is_stored_under_the_token_sub_only() -> None:
    book_appointment("Dr. Omar Haddad", "2026-12-11", "08:30", token=token_for("user-b"))

    user_a_doctors = [a["doctor"] for a in list_my_appointments(token=token_for("user-a"))]
    assert "Dr. Omar Haddad" not in user_a_doctors


def test_cannot_cancel_another_users_appointment() -> None:
    result = cancel_appointment("apt-b1", token=token_for("user-a"))

    assert result == {"error": "appointment not found"}
    user_b = list_my_appointments(token=token_for("user-b"))
    assert user_b[0]["status"] == "confirmed"


def test_unknown_id_gives_the_same_error_as_another_users_id() -> None:
    token = token_for("user-a")

    assert cancel_appointment("apt-does-not-exist", token=token) == cancel_appointment(
        "apt-b1", token=token
    )


def test_new_user_starts_with_no_appointments() -> None:
    assert list_my_appointments(token=token_for("user-c")) == []


def test_booking_a_taken_slot_is_refused_for_another_patient() -> None:
    first = book_appointment("Dr. John Doe", "2026-12-10", "10:00", token=token_for("user-a"))
    second = book_appointment("Dr. John Doe", "2026-12-10", "10:00", token=token_for("user-b"))

    assert first["status"] == "success"
    assert second == {"error": "slot already booked"}
    user_b_slots = [(a["date"], a["time"]) for a in list_my_appointments(token=token_for("user-b"))]
    assert ("2026-12-10", "10:00") not in user_b_slots


def test_booking_the_same_slot_twice_is_refused_for_the_same_patient() -> None:
    token = token_for("user-a")
    book_appointment("Dr. John Doe", "2026-12-10", "10:00", token=token)

    assert book_appointment("Dr. John Doe", "2026-12-10", "10:00", token=token) == {
        "error": "slot already booked"
    }


def test_seeded_slot_clashes_whatever_the_spelling() -> None:
    # The seed has Dr. Sarah Smith on 2026-12-01 at 09:30 (user-a).
    result = book_appointment("dr. sarah smith ", "2026-12-1", "9:30", token=token_for("user-b"))

    assert result == {"error": "slot already booked"}


def test_same_time_with_another_doctor_or_day_is_allowed() -> None:
    token = token_for("user-b")

    other_doctor = book_appointment("Dr. John Doe", "2026-12-01", "09:30", token=token)
    other_day = book_appointment("Dr. Sarah Smith", "2026-12-02", "09:30", token=token)

    assert other_doctor["status"] == "success"
    assert other_day["status"] == "success"


def test_cancelled_slot_can_be_booked_again() -> None:
    cancel_appointment("apt-a1", token=token_for("user-a"))

    rebooked = book_appointment("Dr. Sarah Smith", "2026-12-01", "09:30", token=token_for("user-b"))

    assert rebooked["status"] == "success"


def test_concurrent_bookings_of_one_slot_give_exactly_one_success() -> None:
    tokens = [token_for(f"user-{number}") for number in range(20)]

    def book(token: str) -> dict[str, Any]:
        return book_appointment("Dr. Omar Haddad", "2026-12-15", "11:00", token=token)

    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(book, tokens))

    assert [result.get("status") for result in results].count("success") == 1
    assert [result.get("error") for result in results].count("slot already booked") == 19


@pytest.mark.parametrize("date", ["10-12-2026", "2026-13-01", "2026-02-30", "tomorrow", ""])
def test_booking_rejects_a_bad_date(date: str) -> None:
    result = book_appointment("Dr. John Doe", date, "10:00", token=token_for("user-a"))

    assert result == {"error": "date must be YYYY-MM-DD"}


@pytest.mark.parametrize("time", ["25:00", "10:60", "9am", "10:00:00", ""])
def test_booking_rejects_a_bad_time(time: str) -> None:
    result = book_appointment("Dr. John Doe", "2026-12-10", time, token=token_for("user-a"))

    assert result == {"error": "time must be HH:MM (24-hour clock)"}


def test_booking_stores_date_and_time_zero_padded() -> None:
    booked = book_appointment("Dr. John Doe", "2026-12-9", "9:05", token=token_for("user-a"))

    assert booked["appointment"]["date"] == "2026-12-09"
    assert booked["appointment"]["time"] == "09:05"


def test_cancelling_twice_is_an_error() -> None:
    token = token_for("user-a")

    assert cancel_appointment("apt-a1", token=token)["status"] == "success"
    assert cancel_appointment("apt-a1", token=token) == {"error": "appointment already cancelled"}


async def test_mcp_tools_have_issue_signatures_and_no_identity_argument() -> None:
    async with Client(mcp) as client:
        tools = {tool.name: tool for tool in await client.list_tools()}

    assert set(tools) == {"book_appointment", "list_my_appointments", "cancel_appointment"}
    assert tools["book_appointment"].input_schema["properties"].keys() == {
        "doctor",
        "date",
        "time",
        "notes",
    }
    assert tools["book_appointment"].input_schema["required"] == ["doctor", "date", "time"]
    assert tools["list_my_appointments"].input_schema["properties"] == {}
    assert tools["cancel_appointment"].input_schema["properties"].keys() == {"appointment_id"}
    for tool in tools.values():
        assert tool.description


async def test_mcp_call_rejects_token_passed_as_argument() -> None:
    async with Client(mcp) as client:
        result = await client.call_tool(
            "list_my_appointments", {"token": token_for("user-a")}, raise_on_error=False
        )

    assert result.is_error


async def test_http_call_reads_identity_from_authorization_header() -> None:
    async with asgi_client(mcp, auth=token_for("user-b")) as client:
        result = await client.call_tool("list_my_appointments", {})

    assert [a["doctor"] for a in result.data] == ["Dr. John Doe"]


async def test_http_call_without_authorization_header_is_unauthorized() -> None:
    async with asgi_client(mcp) as client:
        result = await client.call_tool("list_my_appointments", {})

    assert result.data == {"error": "unauthorized"}

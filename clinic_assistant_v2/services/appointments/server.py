"""Appointments FastMCP server (port 8001).

Books, lists and cancels clinic appointments held in memory. No tool takes a
user ID: the patient is always the `sub` claim of the verified Bearer JWT.
"""

from __future__ import annotations

import copy
import os
import threading
import uuid
from datetime import datetime
from typing import Any

from fastmcp import FastMCP
from fastmcp.dependencies import Depends
from fastmcp.server.dependencies import get_http_headers

from shared.auth import verify_token

SERVER_NAME = "Appointments MCP"
DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 8001
READ_SCOPE = "appointments:read"
WRITE_SCOPE = "appointments:write"
DATE_FORMAT = "%Y-%m-%d"
TIME_FORMAT = "%H:%M"

SEED_APPOINTMENTS: dict[str, list[dict[str, str]]] = {
    "user-a": [
        {
            "id": "apt-a1",
            "doctor": "Dr. Sarah Smith",
            "date": "2026-12-01",
            "time": "09:30",
            "notes": "Eczema follow-up",
            "status": "confirmed",
        }
    ],
    "user-b": [
        {
            "id": "apt-b1",
            "doctor": "Dr. John Doe",
            "date": "2026-12-03",
            "time": "14:00",
            "notes": "Blood pressure check",
            "status": "confirmed",
        }
    ],
}

# Appointments per patient, keyed by the JWT `sub` claim.
appointments: dict[str, list[dict[str, str]]] = {}
# FastMCP runs these tools in a thread pool, so every read and write of
# `appointments` holds this lock. It makes "is the slot free?" and "book it" one step.
appointments_lock = threading.Lock()

mcp = FastMCP(SERVER_NAME)


def reset_appointments() -> None:
    """Replace the in-memory appointments with a fresh copy of the seed data."""
    with appointments_lock:
        appointments.clear()
        appointments.update(copy.deepcopy(SEED_APPOINTMENTS))


def slot_is_taken(doctor: str, date: str, time: str) -> bool:
    """Return True if any patient has a confirmed appointment in this slot.

    The caller must hold appointments_lock. Doctor names are compared without
    regard to upper or lower case; cancelled appointments do not block a slot.
    """
    for patient_appointments in appointments.values():
        for appointment in patient_appointments:
            if (
                appointment["status"] == "confirmed"
                and appointment["doctor"].casefold() == doctor.casefold()
                and appointment["date"] == date
                and appointment["time"] == time
            ):
                return True
    return False


def request_authorization() -> str | None:
    """Return the Authorization header of the current MCP HTTP request, or None.

    FastMCP drops the Authorization header by default, so it is asked for by name.
    """
    return get_http_headers(include={"authorization"}).get("authorization")


def authorize(token: object, scope: str) -> dict[str, Any]:
    """Return the verified JWT claims, or {"error": "unauthorized"}.

    A direct Python call that leaves `token` out receives FastMCP's Depends
    placeholder instead of a string, so anything that is not a string counts
    as a missing token.
    """
    if not isinstance(token, str):
        return {"error": "unauthorized"}
    return verify_token(token, required_scope=scope)


@mcp.tool()
def book_appointment(
    doctor: str,
    date: str,
    time: str,
    notes: str = "",
    token: str | None = Depends(request_authorization),
) -> dict[str, Any]:
    """Book an appointment for the signed-in patient.

    A doctor can have only one confirmed appointment per date and time, across
    all patients; a second booking of the same slot is refused.

    Args:
        doctor: Doctor's name, for example "Dr. Sarah Smith".
        date: Appointment date as YYYY-MM-DD.
        time: Appointment time as HH:MM (24-hour clock).
        notes: Optional reason for the visit.
    """
    claims = authorize(token, WRITE_SCOPE)
    if "error" in claims:
        return {"error": "unauthorized"}

    # Parsing checks the format and rewrites "2026-12-5" / "9:30" as "2026-12-05" /
    # "09:30", so the same slot is always stored and compared in one spelling.
    try:
        slot_date = datetime.strptime(date, DATE_FORMAT).strftime(DATE_FORMAT)
    except ValueError:
        return {"error": "date must be YYYY-MM-DD"}
    try:
        slot_time = datetime.strptime(time, TIME_FORMAT).strftime(TIME_FORMAT)
    except ValueError:
        return {"error": "time must be HH:MM (24-hour clock)"}

    appointment = {
        "id": f"apt-{uuid.uuid4().hex[:8]}",
        "doctor": doctor.strip(),
        "date": slot_date,
        "time": slot_time,
        "notes": notes,
        "status": "confirmed",
    }
    with appointments_lock:
        if slot_is_taken(appointment["doctor"], slot_date, slot_time):
            return {"error": "slot already booked"}
        appointments.setdefault(claims["sub"], []).append(appointment)
    return {"status": "success", "appointment": dict(appointment)}


@mcp.tool()
def list_my_appointments(
    token: str | None = Depends(request_authorization),
) -> list[dict[str, str]] | dict[str, str]:
    """List the signed-in patient's appointments, including cancelled ones."""
    claims = authorize(token, READ_SCOPE)
    if "error" in claims:
        return {"error": "unauthorized"}

    with appointments_lock:
        return [dict(appointment) for appointment in appointments.get(claims["sub"], [])]


@mcp.tool()
def cancel_appointment(
    appointment_id: str,
    token: str | None = Depends(request_authorization),
) -> dict[str, str]:
    """Cancel one of the signed-in patient's appointments.

    Args:
        appointment_id: ID returned by book_appointment or list_my_appointments.
    """
    claims = authorize(token, WRITE_SCOPE)
    if "error" in claims:
        return {"error": "unauthorized"}

    with appointments_lock:
        for appointment in appointments.get(claims["sub"], []):
            if appointment["id"] == appointment_id:
                if appointment["status"] == "cancelled":
                    return {"error": "appointment already cancelled"}
                appointment["status"] = "cancelled"
                return {"status": "success", "message": f"Appointment {appointment_id} cancelled"}

    # Same answer for an unknown ID and another patient's ID, so IDs cannot be probed.
    return {"error": "appointment not found"}


reset_appointments()

if __name__ == "__main__":
    mcp.run(
        transport="http",
        host=os.environ.get("HOST", DEFAULT_HOST),
        port=int(os.environ.get("PORT", str(DEFAULT_PORT))),
    )

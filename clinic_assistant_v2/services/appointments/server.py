"""Appointments FastMCP server (port 8001).

Books, lists and cancels clinic appointments held in memory. No tool takes a
user ID: the patient is always the `sub` claim of the verified Bearer JWT.
"""

from __future__ import annotations

import copy
import os
import uuid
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

mcp = FastMCP(SERVER_NAME)


def reset_appointments() -> None:
    """Replace the in-memory appointments with a fresh copy of the seed data."""
    appointments.clear()
    appointments.update(copy.deepcopy(SEED_APPOINTMENTS))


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

    Args:
        doctor: Doctor's name, for example "Dr. Sarah Smith".
        date: Appointment date as YYYY-MM-DD.
        time: Appointment time as HH:MM (24-hour clock).
        notes: Optional reason for the visit.
    """
    claims = authorize(token, WRITE_SCOPE)
    if "error" in claims:
        return {"error": "unauthorized"}

    appointment = {
        "id": f"apt-{uuid.uuid4().hex[:8]}",
        "doctor": doctor,
        "date": date,
        "time": time,
        "notes": notes,
        "status": "confirmed",
    }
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

    for appointment in appointments.get(claims["sub"], []):
        if appointment["id"] == appointment_id:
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

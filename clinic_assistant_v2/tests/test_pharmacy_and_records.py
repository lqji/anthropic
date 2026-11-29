"""Tests for Item 2 (Pharmacy Inventory MCP) and Item 3 (Medical Records MCP).

Owner: Mohammed Alkahali (#74).
"""

import pytest

from services.pharmacy import server as pharmacy_server
from services.pharmacy.server import add_inventory, view_inventory
from services.records import server as records_server
from services.records.server import get_my_last_medical_record, get_my_medical_records
from shared.auth import create_token

SECRET = "test-secret-for-pharmacy-and-records"
UNAUTHORIZED = {"error": "unauthorized"}


@pytest.fixture(autouse=True)
def set_env(monkeypatch):
    # Every test uses the same known secret, like the real servers share JWT_SECRET.
    monkeypatch.setenv("JWT_SECRET", SECRET)


@pytest.fixture(autouse=True)
def fresh_inventory(monkeypatch):
    # Give every test its own shelf, so one test's additions don't leak into another.
    monkeypatch.setattr(pharmacy_server, "INVENTORY", {"Paracetamol": 120, "Ibuprofen": 40})


def token_for(sub, scopes):
    return create_token(sub=sub, email=f"{sub}@clinic.com", scopes=scopes)


# ---------- Medical Records: each user sees only their own data ----------


def test_user_a_sees_only_user_a_records():
    records = get_my_medical_records(token=token_for("user-a", ["records:read"]))
    diagnoses = [record["diagnosis"] for record in records]
    assert "Flu" in diagnoses
    assert "Hypertension" not in diagnoses  # this belongs to user-b


def test_user_b_sees_only_user_b_records():
    records = get_my_medical_records(token=token_for("user-b", ["records:read"]))
    diagnoses = [record["diagnosis"] for record in records]
    assert "Hypertension" in diagnoses
    assert "Flu" not in diagnoses  # this belongs to user-a


def test_last_record_is_the_newest_by_date(monkeypatch):
    # The newest record is NOT at the end of the list on purpose:
    # the tool must pick by date, not by position.
    monkeypatch.setattr(
        records_server,
        "SEED_RECORDS",
        {
            "user-a": [
                {"date": "2026-11-20", "diagnosis": "Cough", "notes": "Newest"},
                {"date": "2026-01-05", "diagnosis": "Checkup", "notes": "Oldest"},
            ]
        },
    )
    last = get_my_last_medical_record(token=token_for("user-a", ["records:read"]))
    assert last["date"] == "2026-11-20"


def test_unknown_user_gets_no_records():
    token = token_for("user-z", ["records:read"])
    assert get_my_medical_records(token=token) == []
    assert get_my_last_medical_record(token=token) == {"message": "No medical records found"}


# ---------- Medical Records: bad tokens are rejected ----------


def test_records_reject_missing_token():
    assert get_my_medical_records() == UNAUTHORIZED
    assert get_my_last_medical_record() == UNAUTHORIZED


def test_records_reject_forged_token():
    # Signed with a different secret, so the signature check must fail.
    forged = create_token(
        sub="user-a",
        email="a@clinic.com",
        scopes=["records:read"],
        secret="this-is-a-wrong-secret-used-only-for-forged-tokens",
    )
    assert get_my_medical_records(token=forged) == UNAUTHORIZED


def test_records_reject_expired_token():
    expired = create_token(
        sub="user-a", email="a@clinic.com", scopes=["records:read"], exp_seconds=-10
    )
    assert get_my_medical_records(token=expired) == UNAUTHORIZED


def test_records_reject_token_without_records_scope():
    # A valid token, but it only allows pharmacy, not records.
    assert get_my_medical_records(token=token_for("user-a", ["pharmacy:read"])) == UNAUTHORIZED


# ---------- Pharmacy Inventory ----------


def test_view_inventory_returns_the_shelf():
    stock = view_inventory(token=token_for("user-a", ["pharmacy:read"]))
    assert stock == {"Paracetamol": 120, "Ibuprofen": 40}


def test_add_inventory_increases_existing_stock():
    result = add_inventory("Ibuprofen", 10, token=token_for("user-a", ["pharmacy:write"]))
    assert result == {"medicine": "Ibuprofen", "stock": 50}


def test_add_inventory_adds_a_new_medicine_with_a_clean_name():
    result = add_inventory("  cetirizine ", 5, token=token_for("user-a", ["pharmacy:write"]))
    assert result == {"medicine": "Cetirizine", "stock": 5}


@pytest.mark.parametrize("quantity", [0, -5])
def test_add_inventory_rejects_zero_or_negative_quantity(quantity):
    result = add_inventory("Ibuprofen", quantity, token=token_for("user-a", ["pharmacy:write"]))
    assert result == {"error": "Quantity must be positive"}


def test_add_inventory_rejects_empty_medicine_name():
    result = add_inventory("   ", 5, token=token_for("user-a", ["pharmacy:write"]))
    assert result == {"error": "Medicine name is required"}
    assert "" not in pharmacy_server.INVENTORY


def test_pharmacy_rejects_missing_token():
    assert view_inventory() == UNAUTHORIZED
    assert add_inventory("Ibuprofen", 10) == UNAUTHORIZED


def test_read_only_token_cannot_add_stock():
    # pharmacy:read lets you look at the shelf, but not change it.
    result = add_inventory("Ibuprofen", 10, token=token_for("user-a", ["pharmacy:read"]))
    assert result == UNAUTHORIZED
    assert pharmacy_server.INVENTORY["Ibuprofen"] == 40


def test_authorization_header_wins_over_token_argument(monkeypatch):
    # Over HTTP the real token is in the header. A token passed as an argument
    # (for example by an LLM) must not be able to replace it.
    header_token = token_for("user-b", ["records:read"])
    monkeypatch.setattr(
        "fastmcp.server.dependencies.get_http_headers",
        lambda: {"authorization": f"Bearer {header_token}"},
    )
    records = get_my_medical_records(token=token_for("user-a", ["records:read"]))
    diagnoses = [record["diagnosis"] for record in records]
    assert "Hypertension" in diagnoses  # user-b, from the header
    assert "Flu" not in diagnoses  # not user-a, from the argument

from __future__ import annotations

import sqlite3

import pytest

from app.audit import GENESIS_HASH


def test_audit_chain_appends_and_verifies(context):
    first = context.audit.append(
        actor_type="system",
        actor_id="test",
        action="first",
        target_type="tender",
        target_id="T-001",
        input_summary={"a": 1},
    )
    second = context.audit.append(
        actor_type="agent",
        actor_id="test",
        action="second",
        target_type="tender",
        target_id="T-001",
        input_summary={"b": 2},
    )
    assert first["prev_hash"] == GENESIS_HASH
    assert second["prev_hash"] == first["entry_hash"]
    verification = context.audit.verify()
    assert verification.ok
    assert verification.checked == 2


def test_audit_update_and_delete_are_blocked(context):
    context.audit.append(
        actor_type="system", actor_id="test", action="one", target_id="T-001"
    )
    with pytest.raises(sqlite3.DatabaseError):
        context.db.execute("UPDATE audit_log SET action = 'tampered' WHERE seq = 1")
    with pytest.raises(sqlite3.DatabaseError):
        context.db.execute("DELETE FROM audit_log WHERE seq = 1")


def test_audit_verification_detects_corruption(context):
    context.audit.append(
        actor_type="system", actor_id="test", action="one", target_id="T-001"
    )
    context.audit.append(
        actor_type="system", actor_id="test", action="two", target_id="T-001"
    )
    with context.db.connection() as conn:
        conn.execute("DROP TRIGGER audit_log_no_update")
        conn.execute("UPDATE audit_log SET action = 'tampered' WHERE seq = 1")
    verification = context.audit.verify()
    assert not verification.ok
    assert verification.first_broken_seq == 1
    assert "mismatch" in verification.message

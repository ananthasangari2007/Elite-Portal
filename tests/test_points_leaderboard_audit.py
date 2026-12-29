"""Manual grading keeps the ledger in sync; department leaderboard works; audit logs purge safely."""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app import db
from app.models import Assessment, AssessmentAttempt, AuditLog, PointLedger
from app.services.cache import invalidate_prefix
from app.services.portal import (
    award_points,
    backfill_assessment_points,
    find_ledger_entry,
    leaderboard,
    now_utc,
    purge_audit_logs,
    reverse_points,
    sync_assessment_points,
)
from main import app as fastapi_app
from tests.helpers import domain, login, make_user, seed_domains


@pytest.fixture
def graded(app):
    seed_domains()
    coord_id = make_user("c@pts.test", "coordinator").id
    student_id = make_user("s@pts.test", "student", department="CSE").id
    dsa_id = domain("DSA").id
    a = Assessment(domain_id=dsa_id, title="Manual", assessment_type="coding", total_marks=10, attendance_points=0,
                   status="closed", created_by=coord_id, published_at=now_utc())
    db.session.add(a)
    db.session.flush()
    att = AssessmentAttempt(assessment_id=a.id, student_id=student_id, status="graded", score=6, total_marks=10,
                            started_at=now_utc(), submitted_at=now_utc())
    db.session.add(att)
    db.session.commit()
    return att


def active_total(att):
    rows = PointLedger.query.filter_by(student_id=att.student_id, is_reversed=False).all()
    return sum(r.points for r in rows)


def test_regrade_replaces_entry_without_deleting(graded):
    assert sync_assessment_points(graded) is True
    assert active_total(graded) == 6
    graded.score = 9
    assert sync_assessment_points(graded) is True
    assert active_total(graded) == 9
    assert PointLedger.query.filter_by(student_id=graded.student_id).count() == 2  # old row kept, reversed
    assert sync_assessment_points(graded) is False  # idempotent


def test_award_after_reversal_is_not_skipped(graded):
    kw = dict(student_id=graded.student_id, points=5, transaction_type="assessment",
              reference_type="AssessmentAttempt", reference_id=graded.id, created_by=graded.student_id)
    award_points(**kw)
    reverse_points(find_ledger_entry(graded.student_id, "assessment", "AssessmentAttempt", graded.id), 1)
    award_points(**kw)
    assert active_total(graded) == 5


def test_backfill_dry_run_then_apply(graded):
    stats = backfill_assessment_points()
    assert stats["changed"] == 1 and active_total(graded) == 0  # dry run writes nothing
    assert backfill_assessment_points(apply=True)["changed"] == 1
    assert active_total(graded) == 6
    assert backfill_assessment_points(apply=True)["changed"] == 0


def test_department_leaderboard_returns_rows(graded):
    sync_assessment_points(graded)
    db.session.commit()
    invalidate_prefix("leaderboard")
    assert [r["student_id"] for r in leaderboard(scope="department", department="cse")] == [graded.student_id]
    assert leaderboard(scope="department", department="IT") == []


def test_purge_keeps_recent_and_admin_can_clear(app):
    seed_domains()
    admin_id = make_user("a@pts.test", "admin").id
    db.session.add_all([
        AuditLog(actor_id=admin_id, action="old", created_at=now_utc() - timedelta(days=8)),
        AuditLog(actor_id=admin_id, action="new", created_at=now_utc() - timedelta(days=1)),
    ])
    db.session.commit()
    assert purge_audit_logs() == 1
    assert [r.action for r in AuditLog.query.all()] == ["new"]
    client = TestClient(fastapi_app)
    assert login(client, "a@pts.test", "admin").status_code == 200
    res = client.delete("/api/v1/admin/audit-logs")
    assert res.status_code == 200 and res.json()["data"]["removed"] >= 1  # "new" plus the login row
    assert [r.action for r in AuditLog.query.all()] == ["audit.clear"]

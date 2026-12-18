"""Student domain selection and role-verified login (ported from the Flask test-suite)."""
from app.models import StudentDomainEnrollment
from tests.helpers import assign, domain, login, make_user, seed_domains


def _active_ids(student_id):
    return {e.domain_id for e in StudentDomainEnrollment.query.filter_by(student_id=student_id, is_active=True).all()}


def _setup(client, email="s@test.com"):
    seed_domains()
    student = make_user(email, "student")
    assert login(client, email, "student").status_code == 200
    return student


def test_empty_selection_still_enrolls_compulsory_dsa(client):
    student = _setup(client)
    assert client.post("/api/v1/student/domains", json={"domain_ids": []}).status_code == 200
    assert domain("DSA").id in _active_ids(student.id)


def test_optional_only_payload_auto_includes_dsa(client):
    student = _setup(client)
    res = client.post("/api/v1/student/domains", json={"domain_ids": [domain("FULLSTACK").id]})
    assert res.status_code == 200
    assert _active_ids(student.id) == {domain("DSA").id, domain("FULLSTACK").id}


def test_two_optional_domains_allowed(client):
    student = _setup(client)
    ids = [domain("DSA").id, domain("FULLSTACK").id, domain("AIML").id]
    assert client.post("/api/v1/student/domains", json={"domain_ids": ids}).status_code == 200
    assert _active_ids(student.id) == set(ids)


def test_too_many_optional_domains_rejected(client):
    student = _setup(client)
    ids = [domain(c).id for c in ("DSA", "FULLSTACK", "AIML", "EMBEDDED")]
    res = client.post("/api/v1/student/domains", json={"domain_ids": ids})
    assert res.status_code == 400 and res.json()["error"]["code"] == "too_many_optional"
    assert _active_ids(student.id) == set()


def test_unknown_domain_rejected(client):
    _setup(client)
    res = client.post("/api/v1/student/domains", json={"domain_ids": [domain("DSA").id, 99999]})
    assert res.status_code == 400 and res.json()["error"]["code"] == "invalid_domains"


def test_reselection_is_idempotent(client):
    student = _setup(client)
    payload = {"domain_ids": [domain("DSA").id, domain("AIML").id]}
    for _ in range(2):
        assert client.post("/api/v1/student/domains", json=payload).status_code == 200
    assert StudentDomainEnrollment.query.filter_by(student_id=student.id).count() == 2


def test_optional_change_after_lock_is_blocked(client):
    _setup(client)
    client.post("/api/v1/student/domains", json={"domain_ids": [domain("DSA").id, domain("FULLSTACK").id]})
    res = client.post("/api/v1/student/domains", json={"domain_ids": [domain("DSA").id, domain("AIML").id]})
    assert res.status_code == 403 and res.json()["error"]["code"] == "domain_change_locked"


def test_selected_domains_persist_across_sessions(app, client):
    from fastapi.testclient import TestClient

    _setup(client)
    client.post("/api/v1/student/domains", json={"domain_ids": [domain("FULLSTACK").id]})
    with TestClient(app) as again:
        login(again, "s@test.com", "student")
        codes = {d["code"] for d in again.get("/api/v1/auth/me").json()["data"]["domains"]}
        assert codes == {"DSA", "FULLSTACK"}


def test_faculty_login_requires_faculty_assignment(client):
    seed_domains()
    fac = make_user("f@test.com", "faculty")
    assign(fac, domain("FULLSTACK"), "faculty")
    res = login(client, "f@test.com", "faculty")
    assert res.status_code == 200 and res.json()["data"]["user"]["role"] == "faculty"


def test_student_domains_requires_authentication(client):
    assert client.get("/api/v1/student/domains").status_code == 401


def test_student_domains_empty_when_not_enrolled(client):
    _setup(client)
    res = client.get("/api/v1/student/domains")
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    assert data["enrolled"] == []
    assert len(data["available"]) == 4
    assert data["max_optional"] == 2


def test_student_domains_includes_next_day_and_enrolled_at(client):
    from app.database import db
    from app.models import ContentCompletion, LearningDay

    seed_domains()
    admin_id = make_user("admin@test.com", "admin").id
    student_id = make_user("s@test.com", "student").id
    dsa_id = domain("DSA").id
    fullstack_id = domain("FULLSTACK").id

    fs_day1 = LearningDay(domain_id=fullstack_id, day_number=1, title="REST APIs", status="published", created_by=admin_id)
    dsa_day1 = LearningDay(domain_id=dsa_id, day_number=1, title="Complexity", status="published", created_by=admin_id)
    dsa_day2_draft = LearningDay(domain_id=dsa_id, day_number=2, title="Draft Topic", status="draft", created_by=admin_id)
    dsa_day3 = LearningDay(domain_id=dsa_id, day_number=3, title="Sliding Window", status="published", created_by=admin_id)
    db.session.add_all([fs_day1, dsa_day1, dsa_day2_draft, dsa_day3])
    db.session.flush()
    db.session.add_all(
        [
            ContentCompletion(student_id=student_id, learning_day_id=fs_day1.id, is_day_complete=True),
            ContentCompletion(student_id=student_id, learning_day_id=dsa_day1.id, is_day_complete=True),
        ]
    )
    db.session.commit()

    assert login(client, "s@test.com", "student").status_code == 200
    saved = client.post("/api/v1/student/domains", json={"domain_ids": [dsa_id, fullstack_id]})
    assert saved.status_code == 200, saved.text
    saved_by_code = {item["code"]: item for item in saved.json()["data"]["enrolled"]}
    assert saved_by_code["DSA"]["enrolled_at"] is not None
    assert saved_by_code["DSA"]["progress"]["next_day"] == {"id": dsa_day3.id, "day_number": 3, "title": "Sliding Window"}
    assert saved_by_code["FULLSTACK"]["progress"]["next_day"] is None

    res = client.get("/api/v1/student/domains")
    assert res.status_code == 200, res.text
    data = res.json()["data"]
    by_code = {item["code"]: item for item in data["enrolled"]}
    assert by_code["DSA"]["progress"] == {
        "published_days": 2,
        "completed_days": 1,
        "percent": 50,
        "next_day": {"id": dsa_day3.id, "day_number": 3, "title": "Sliding Window"},
    }
    assert by_code["FULLSTACK"]["progress"] == {
        "published_days": 1,
        "completed_days": 1,
        "percent": 100,
        "next_day": None,
    }
    assert by_code["DSA"]["enrolled_at"] is not None
    assert {item["code"] for item in data["available"]} == {"AIML", "EMBEDDED"}


def test_pre_enrolled_compulsory_dsa_student_can_complete_first_selection(client):
    from app.database import db

    seed_domains()
    student = make_user("firstlogin@test.com", "student")
    dsa_id = domain("DSA").id
    fs_id = domain("FULLSTACK").id
    aiml_id = domain("AIML").id

    # Simulate onboarding (_ensure_compulsory_enrollments) before first domain save.
    db.session.add(StudentDomainEnrollment(student_id=student.id, domain_id=dsa_id, is_active=True))
    db.session.commit()

    assert login(client, "firstlogin@test.com", "student").status_code == 200

    initial = client.get("/api/v1/student/domains")
    assert initial.status_code == 200
    init_data = initial.json()["data"]
    assert init_data["is_locked"] is False
    assert init_data["domain_selection_completed"] is False
    assert [d["code"] for d in init_data["enrolled"]] == ["DSA"]

    saved = client.post("/api/v1/student/domains", json={"domain_ids": [dsa_id, fs_id, aiml_id]})
    assert saved.status_code == 200, saved.text
    saved_data = saved.json()["data"]
    assert saved_data["is_locked"] is True
    assert saved_data["domain_selection_completed"] is True
    assert {d["code"] for d in saved_data["enrolled"]} == {"DSA", "FULLSTACK", "AIML"}

    after = client.get("/api/v1/student/domains").json()["data"]
    assert after["is_locked"] is True
    assert after["domain_selection_completed"] is True
    assert {d["code"] for d in after["enrolled"]} == {"DSA", "FULLSTACK", "AIML"}
    assert client.get("/api/v1/auth/me").json()["data"]["user"]["domain_selection_completed"] is True


def test_dsa_only_first_selection_locks_permanently(client):
    student = _setup(client, "dsaonly@test.com")
    dsa_id = domain("DSA").id
    fs_id = domain("FULLSTACK").id

    res = client.post("/api/v1/student/domains", json={"domain_ids": [dsa_id]})
    assert res.status_code == 200
    assert res.json()["data"]["is_locked"] is True
    assert _active_ids(student.id) == {dsa_id}

    blocked = client.post("/api/v1/student/domains", json={"domain_ids": [dsa_id, fs_id]})
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "domain_change_locked"
    assert _active_ids(student.id) == {dsa_id}


def test_cannot_add_remove_or_replace_after_finalization(client):
    student = _setup(client, "locked@test.com")
    dsa_id = domain("DSA").id
    fs_id = domain("FULLSTACK").id
    aiml_id = domain("AIML").id

    assert client.post("/api/v1/student/domains", json={"domain_ids": [dsa_id, fs_id]}).status_code == 200

    # Add
    r_add = client.post("/api/v1/student/domains", json={"domain_ids": [dsa_id, fs_id, aiml_id]})
    assert r_add.status_code == 403 and r_add.json()["error"]["code"] == "domain_change_locked"
    # Remove
    r_rem = client.post("/api/v1/student/domains", json={"domain_ids": [dsa_id]})
    assert r_rem.status_code == 403 and r_rem.json()["error"]["code"] == "domain_change_locked"
    # Replace
    r_rep = client.post("/api/v1/student/domains", json={"domain_ids": [dsa_id, aiml_id]})
    assert r_rep.status_code == 403 and r_rep.json()["error"]["code"] == "domain_change_locked"

    assert _active_ids(student.id) == {dsa_id, fs_id}


def test_duplicate_domain_ids_deduplicated_without_duplicate_rows(client):
    student = _setup(client, "dups@test.com")
    dsa_id = domain("DSA").id
    fs_id = domain("FULLSTACK").id

    res = client.post("/api/v1/student/domains", json={"domain_ids": [fs_id, fs_id, dsa_id, dsa_id]})
    assert res.status_code == 200
    assert _active_ids(student.id) == {dsa_id, fs_id}
    assert StudentDomainEnrollment.query.filter_by(student_id=student.id).count() == 2


def test_migration_domain_selection_completed_backfill(tmp_path):
    from alembic import command
    from sqlalchemy import create_engine, inspect, text

    from app.cli import _alembic_config
    import app.database as db_mod

    db_file = tmp_path / "domain_mig.sqlite3"
    test_url = f"sqlite:///{db_file.as_posix()}"

    orig_engine = db_mod.engine
    orig_session = db_mod.SessionLocal
    temp_engine = create_engine(test_url)
    db_mod.engine = temp_engine
    db_mod.db.engine = temp_engine
    try:
        cfg = _alembic_config()
        command.upgrade(cfg, "e5f7a9b1c3d5")
        with temp_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO domain (code, name, is_compulsory, is_active, created_at) "
                    "VALUES ('DSA', 'DSA', 1, 1, CURRENT_TIMESTAMP), ('FULLSTACK', 'Full Stack', 0, 1, CURRENT_TIMESTAMP)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO \"user\" (name, email, role, approval_status, password_hash, is_active_account, has_active_sprint_penalty, profile_completed, created_at) "
                    "VALUES "
                    "('Only DSA', 'onlydsa@test.com', 'student', 'approved', 'h', 1, 0, 1, CURRENT_TIMESTAMP), "
                    "('Has Opt', 'hasopt@test.com', 'student', 'approved', 'h', 1, 0, 1, CURRENT_TIMESTAMP)"
                )
            )
            dsa_id = conn.execute(text("SELECT id FROM domain WHERE code='DSA'")).scalar()
            fs_id = conn.execute(text("SELECT id FROM domain WHERE code='FULLSTACK'")).scalar()
            u1 = conn.execute(text("SELECT id FROM \"user\" WHERE email='onlydsa@test.com'")).scalar()
            u2 = conn.execute(text("SELECT id FROM \"user\" WHERE email='hasopt@test.com'")).scalar()
            conn.execute(
                text(
                    "INSERT INTO student_domain_enrollment (student_id, domain_id, is_active, enrolled_at) "
                    "VALUES (:u1, :dsa, 1, CURRENT_TIMESTAMP), (:u2, :dsa, 1, CURRENT_TIMESTAMP), (:u2, :fs, 1, CURRENT_TIMESTAMP)"
                ),
                {"u1": u1, "u2": u2, "dsa": dsa_id, "fs": fs_id},
            )

        command.upgrade(cfg, "head")
        cols = {c["name"] for c in inspect(temp_engine).get_columns("user")}
        assert "domain_selection_completed" in cols
        with temp_engine.connect() as conn:
            u1_done = conn.execute(text("SELECT domain_selection_completed FROM \"user\" WHERE email='onlydsa@test.com'")).scalar()
            u2_done = conn.execute(text("SELECT domain_selection_completed FROM \"user\" WHERE email='hasopt@test.com'")).scalar()
            assert bool(u1_done) is False
            assert bool(u2_done) is True

        command.downgrade(cfg, "e5f7a9b1c3d5")
        cols_after = {c["name"] for c in inspect(temp_engine).get_columns("user")}
        assert "domain_selection_completed" not in cols_after
    finally:
        temp_engine.dispose()
        db_mod.engine = orig_engine
        db_mod.db.engine = orig_engine
        db_mod.SessionLocal = orig_session

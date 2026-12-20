"""Admin student directory export (xlsx + names-only)."""
import io

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.database import db
from app.models import PointLedger
from tests.helpers import login, make_user, seed_domains

URL = "/api/v1/admin/students/export"


def _seed():
    seed_domains()
    admin_id = make_user("admin@test.com", "admin").id
    for name, pts in [("Bob", 50), ("Alice", 10), ("=SUM(A1)", 99)]:
        sid = make_user(f"s{pts}@college.edu", "student", name=name).id
        db.session.add(PointLedger(student_id=sid, points=pts, transaction_type="bonus", created_by=admin_id))
    db.session.commit()


def _rows(res):
    ws = load_workbook(io.BytesIO(res.content)).active
    return [list(r) for r in ws.iter_rows(values_only=True)]


def test_export_follows_sort_and_escapes_formulas(app):
    _seed()
    with TestClient(app) as c:
        assert login(c, "admin@test.com", "admin").status_code == 200
        res = c.get(URL, params={"sort": "points_desc"})
        assert res.status_code == 200
        assert "spreadsheetml" in res.headers["content-type"]
        assert "students_points_desc_" in res.headers["content-disposition"]
        rows = _rows(res)
        names = [r[1] for r in rows[1:]]
        assert names == ["'=SUM(A1)", "Bob", "Alice"]

        asc = _rows(c.get(URL, params={"sort": "name_asc"}))
        assert [r[1] for r in asc[1:]][1:] == ["Alice", "Bob"]


def test_export_names_only_and_guards(app):
    _seed()
    with TestClient(app) as c:
        assert c.get(URL).status_code == 401
        assert login(c, "admin@test.com", "admin").status_code == 200
        assert c.get(URL, params={"sort": "bogus"}).status_code == 400
        res = c.get(URL, params={"format": "names", "sort": "name_asc", "search": "Bo"})
        assert res.json()["data"] == ["Bob"]

    with TestClient(app) as sc:
        assert login(sc, "s50@college.edu", "student").status_code == 200
        assert sc.get(URL).status_code == 403

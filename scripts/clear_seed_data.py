"""Remove seeded/demo data but keep the app bootable.

Kept: domains, system settings, point rules, alembic_version, every admin account, and every
non-seed user (seed users = emails ending @elite.edu or @example.com) with their
domain assignments and enrollments.
Removed: seed users, plus all content and activity (learning days, materials,
assessments, tasks, evidence, points, announcements, notifications, audit log...).

Usage (uses DATABASE_URL, same as the app):
    python scripts/clear_seed_data.py          # dry run, prints row counts
    python scripts/clear_seed_data.py --yes    # actually delete

Uploaded files in R2 are not touched.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import sqlalchemy as sa  # noqa: E402

from app.database import db, engine  # noqa: E402
import app.models  # noqa: E402,F401  (registers every table on the metadata)

SEED_SUFFIXES = ("@elite.edu", "@example.com")
# Tables whose rows survive; user-scoped ones are filtered below.
KEEP = {"alembic_version", "domain", "system_setting", "point_rule", "user", "domain_assignment",
        "student_domain_enrollment", "password_reset_token"}


def main(apply: bool):
    md = db.metadata
    user = md.tables["user"]
    with engine.begin() as conn:
        rows = conn.execute(sa.select(user.c.id, user.c.email, user.c.role)).all()
        doomed = [r.id for r in rows if r.role != "admin" and r.email.lower().endswith(SEED_SUFFIXES)]
        if not any(r.role == "admin" for r in rows):
            sys.exit("No admin user exists; refusing to continue.")
        print(f"Users: {len(rows)} total, {len(doomed)} seed users to delete, "
              f"{len(rows) - len(doomed)} kept.")

        # 1. Wipe content/activity tables wholesale (children before parents).
        for table in reversed(md.sorted_tables):
            if table.name in KEEP:
                continue
            n = conn.execute(sa.select(sa.func.count()).select_from(table)).scalar()
            print(f"  wipe {table.name}: {n}")
            if apply:
                conn.execute(table.delete())

        # 2. In kept tables, drop rows tied to doomed users (or null the link if optional).
        for name in ("password_reset_token", "student_domain_enrollment", "domain_assignment", "domain", "user"):
            table = md.tables[name]
            for col in table.c:
                if not any(fk.column.table is user for fk in col.foreign_keys):
                    continue
                cond = col.in_(doomed)
                if col.nullable:
                    n = conn.execute(sa.select(sa.func.count()).select_from(table).where(cond)).scalar()
                    if n:
                        print(f"  null {name}.{col.name}: {n}")
                        if apply:
                            conn.execute(table.update().where(cond).values({col.name: None}))
                else:
                    n = conn.execute(sa.select(sa.func.count()).select_from(table).where(cond)).scalar()
                    if n:
                        print(f"  delete {name} where {col.name} is seed user: {n}")
                        if apply:
                            conn.execute(table.delete().where(cond))
        if apply and doomed:
            conn.execute(user.delete().where(user.c.id.in_(doomed)))
        print("Done." if apply else "Dry run only. Re-run with --yes to delete.")


if __name__ == "__main__":
    main("--yes" in sys.argv)

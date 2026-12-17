"""Student profile extras: handle, headline, skills, education, visibility and strength."""
from __future__ import annotations

import json
import re

from app import db
from app.fastapi.auth import ApiError
from app.models.user import User
from app.services.rewards import student_rewards

VISIBILITIES = ("everyone", "signed_in", "only_me")
HANDLE_RE = re.compile(r"^[a-z0-9_]{3,30}$")
MAX_SKILLS = 15
MAX_EDUCATION = 5


def load_list(raw) -> list:
    """Skills and education are stored as JSON text; a bad value reads as empty."""
    if not raw:
        return []
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return value if isinstance(value, list) else []


def _clean_skills(value) -> list[str]:
    if not isinstance(value, list):
        raise ApiError("Skills must be a list.", 400, "invalid_skills")
    seen, out = set(), []
    for item in value:
        skill = str(item).strip()[:40]
        if skill and skill.lower() not in seen:
            seen.add(skill.lower())
            out.append(skill)
    if len(out) > MAX_SKILLS:
        raise ApiError(f"You can list up to {MAX_SKILLS} skills.", 400, "too_many_skills")
    return out


def _clean_education(value) -> list[dict]:
    if not isinstance(value, list):
        raise ApiError("Education must be a list.", 400, "invalid_education")
    out = []
    for item in value:
        if not isinstance(item, dict):
            raise ApiError("Education entries must be objects.", 400, "invalid_education")
        entry = {k: str(item.get(k) or "").strip()[:120] for k in ("institution", "degree", "years")}
        if entry["institution"]:
            out.append(entry)
    if len(out) > MAX_EDUCATION:
        raise ApiError(f"You can list up to {MAX_EDUCATION} education entries.", 400, "too_many_education")
    return out


def apply_profile_extras(user: User, data: dict) -> None:
    """Validate and set the F29 fields present in a profile PATCH body."""
    if "handle" in data:
        raw = data["handle"]
        handle = str(raw).strip().lower().lstrip("@") if raw else ""
        if handle:
            if not HANDLE_RE.match(handle):
                raise ApiError("Handle must be 3 to 30 letters, numbers or underscores.", 400, "invalid_handle")
            taken = User.query.filter(User.handle == handle, User.id != user.id).first()
            if taken:
                raise ApiError("This handle is already taken.", 409, "handle_taken")
        user.handle = handle or None
    if "headline" in data:
        text = str(data["headline"] or "").strip()
        if len(text) > 160:
            raise ApiError("Headline must be 160 characters or fewer.", 400, "invalid_headline")
        user.headline = text or None
    if "skills" in data:
        user.skills = json.dumps(_clean_skills(data["skills"]))
    if "education" in data:
        user.education = json.dumps(_clean_education(data["education"]))
    if "profile_visibility" in data:
        if data["profile_visibility"] not in VISIBILITIES:
            raise ApiError("Visibility must be everyone, signed_in or only_me.", 400, "invalid_visibility")
        user.profile_visibility = data["profile_visibility"]


def profile_strength(user: User) -> dict:
    checks = [
        ("photo", "Add a profile photo", bool(user.avatar_url)),
        ("handle", "Pick a handle", bool(user.handle)),
        ("headline", "Write a headline", bool(user.headline)),
        ("bio", "Write a short bio", bool(user.bio)),
        ("skills", "List at least 3 skills", len(load_list(user.skills)) >= 3),
        ("education", "Add your education", len(load_list(user.education)) >= 1),
        ("links", "Link GitHub, LinkedIn or LeetCode", bool(user.github_url or user.linkedin_url or user.leetcode_url)),
    ]
    done = sum(1 for _, _, ok_ in checks if ok_)
    return {
        "percent": round(done * 100 / len(checks)),
        "items": [{"key": k, "label": label, "done": ok_} for k, label, ok_ in checks],
    }


def _standing(student_id: int) -> dict:
    rewards = student_rewards(student_id)
    tier = rewards["tier"]["current"]
    return {
        "tier": {"code": tier["code"], "name": tier["name"]},
        "rank": rewards["rank"]["overall"],
        "ranked_of": rewards["rank"]["of"],
        "points": rewards["wallet"]["balance"],
    }


def own_profile(user: User) -> dict:
    return {
        **_standing(user.id),
        "strength": profile_strength(user),
        "handle": user.handle,
        "profile_visibility": user.profile_visibility,
    }


def public_profile(handle: str, viewer: User | None) -> dict:
    """Public view of a student; hidden profiles look identical to missing ones."""
    target = User.query.filter(User.handle == handle.strip().lower(), User.role == "student").first()
    if not target or not target.is_active_account:
        raise ApiError("Profile not found.", 404, "not_found")
    is_owner = viewer is not None and viewer.id == target.id
    if not is_owner:
        if target.profile_visibility == "only_me":
            raise ApiError("Profile not found.", 404, "not_found")
        if target.profile_visibility == "signed_in" and viewer is None:
            raise ApiError("Sign in to view this profile.", 401, "sign_in_required")
    return {
        "handle": target.handle,
        "name": target.name,
        "headline": target.headline,
        "bio": target.bio,
        "avatar_url": target.avatar_url,
        "department": target.department,
        "year": target.year,
        "skills": load_list(target.skills),
        "education": load_list(target.education),
        "linkedin_url": target.linkedin_url,
        "github_url": target.github_url,
        "leetcode_url": target.leetcode_url,
        "is_owner": is_owner,
        **_standing(target.id),
    }

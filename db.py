"""PostgreSQL database layer for the Chhabra Family Tree & Lineage Portal."""

from __future__ import annotations

import os
import secrets
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

from seed_data import DEFAULT_ORIGIN, SEED_MEMBERS

load_dotenv()

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

# In-memory fallback store used ONLY when PostgreSQL is unavailable (e.g. cold Vercel preview without DATABASE_URL)
_MEM_MEMBERS: dict[str, dict[str, Any]] = {}
_MEM_OTPS: list[dict[str, Any]] = []
_MEM_SETTINGS: dict[str, str] = {}


def _ensure_mem_initialized() -> None:
    if not _MEM_SETTINGS:
        _MEM_SETTINGS.update(_default_settings())
    if not _MEM_MEMBERS:
        for idx, item in enumerate(SEED_MEMBERS, start=1):
            row = {
                "id": idx,
                "email": "",
                "current_city": "",
                "current_address": "",
                "occupation": "",
                "date_of_birth": "",
                "bio_notes": "",
                "mother_name": "",
                "spouse_name": "",
                "spouse_father_name": "",
                "spouse_mother_name": "",
                "spouse_origin": "",
                "marriage_date": "",
                "updated_at": datetime.now(timezone.utc).isoformat(),
                **deepcopy(item),
            }
            _MEM_MEMBERS[row["member_code"]] = row


def _is_db_available() -> bool:
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
        return True
    except Exception:
        return False

GENERATION_TITLES = {
    0: "मूल पुरुष (Patriarch)",
    1: "प्रथम पीढ़ी (Gen 1)",
    2: "द्वितीय पीढ़ी (Gen 2)",
    3: "तृतीय पीढ़ी (Gen 3)",
    4: "चतुर्थ पीढ़ी (Gen 4)",
    5: "पंचम पीढ़ी (Gen 5)",
    6: "षष्ठ पीढ़ी (Gen 6)",
    7: "सप्तम पीढ़ी (Gen 7)",
}


def get_database_url() -> str:
    """Resolve the PostgreSQL connection string from environment."""
    return os.getenv(
        "DATABASE_URL",
        "postgresql://postgres:postgres@localhost:5432/chhabrafamily",
    )


@contextmanager
def get_connection() -> Iterator[psycopg.Connection[dict[str, Any]]]:
    """Yield a psycopg v3 connection inside a managed transaction."""
    conn = psycopg.connect(get_database_url(), row_factory=dict_row, connect_timeout=3)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def _default_settings() -> dict[str, str]:
    return {
        "admin_mobile": os.getenv("ADMIN_MOBILE", "8946919241"),
        "admin_pin": os.getenv("ADMIN_PIN", "8946"),
        "ollama_base_url": os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
        "ollama_model": os.getenv("OLLAMA_MODEL", "llama3.1:latest"),
        "default_language": os.getenv("DEFAULT_LANGUAGE", "en"),
        "voice_gender": os.getenv("DEFAULT_VOICE_GENDER", "female"),
        "voice_rate": "+0%",
        "github_repo": os.getenv("GITHUB_REPO", ""),
        "vercel_project": os.getenv("VERCEL_PROJECT", ""),
    }


def init_schema() -> None:
    """Create tables, additive columns, indexes, and default admin settings."""
    sql = SCHEMA_PATH.read_text(encoding="utf-8")
    defaults = _default_settings()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
            for key, value in defaults.items():
                cur.execute(
                    """
                    INSERT INTO app_settings (setting_key, setting_value)
                    VALUES (%s, %s)
                    ON CONFLICT (setting_key) DO NOTHING
                    """,
                    (key, value),
                )


def check_db_health() -> dict[str, Any]:
    """Verify PostgreSQL connectivity and return member counts."""
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) AS cnt FROM family_members")
                row = cur.fetchone()
                return {
                    "connected": True,
                    "mode": "postgresql",
                    "member_count": int(row["cnt"]) if row else 0,
                }
    except Exception as exc:
        _ensure_mem_initialized()
        return {
            "connected": False,
            "mode": "cloud_demo_fallback",
            "error": str(exc),
            "member_count": len(_MEM_MEMBERS),
        }


def get_settings() -> dict[str, str]:
    """Fetch all application settings merged over defaults."""
    settings = _default_settings()
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT setting_key, setting_value FROM app_settings")
                for row in cur.fetchall():
                    settings[row["setting_key"]] = row["setting_value"]
        return settings
    except Exception:
        _ensure_mem_initialized()
        return {**settings, **_MEM_SETTINGS}


def update_settings(updates: dict[str, str]) -> dict[str, str]:
    """Persist backend admin settings into app_settings."""
    allowed_keys = set(_default_settings().keys())
    if not _is_db_available():
        _ensure_mem_initialized()
        for key, val in updates.items():
            if key not in allowed_keys or val is None:
                continue
            if key == "default_language" and val not in ("en", "hi"):
                val = "en"
            if key == "voice_gender" and val not in ("male", "female"):
                val = "female"
            _MEM_SETTINGS[key] = str(val).strip()
        return get_settings()

    with get_connection() as conn:
        with conn.cursor() as cur:
            for key, val in updates.items():
                if key not in allowed_keys or val is None:
                    continue
                if key == "default_language" and val not in ("en", "hi"):
                    val = "en"
                if key == "voice_gender" and val not in ("male", "female"):
                    val = "female"
                cur.execute(
                    """
                    INSERT INTO app_settings (setting_key, setting_value, updated_at)
                    VALUES (%s, %s, NOW())
                    ON CONFLICT (setting_key) DO UPDATE SET
                        setting_value = EXCLUDED.setting_value,
                        updated_at = NOW()
                    """,
                    (key, str(val).strip()),
                )
    return get_settings()


def _normalize_mobile(mobile: str | None) -> str | None:
    if mobile is None:
        return None
    cleaned = "".join(ch for ch in mobile.strip() if ch.isdigit() or ch == "+")
    return cleaned or None


def _recompute_offspring_counts(conn: psycopg.Connection[dict[str, Any]]) -> None:
    """Synchronize offspring_count for all members based on parent_code."""
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE family_members fm
            SET offspring_count = COALESCE(child_counts.cnt, 0)
            FROM (
                SELECT m.member_code, COUNT(c.member_code) AS cnt
                FROM family_members m
                LEFT JOIN family_members c ON c.parent_code = m.member_code
                GROUP BY m.member_code
            ) AS child_counts
            WHERE fm.member_code = child_counts.member_code
            """
        )


def _refresh_subtree_lineage(
    conn: psycopg.Connection[dict[str, Any]],
    start_code: str,
) -> None:
    """Recompute generation, father_name, and lineage_path for start_code and descendants."""
    with conn.cursor() as cur:
        cur.execute(
            """
            WITH RECURSIVE tree AS (
                SELECT
                    m.member_code,
                    m.member_name,
                    m.parent_code,
                    COALESCE(p.member_name, m.father_name, 'Root Ancestor') AS computed_father,
                    CASE WHEN m.parent_code IS NULL THEN 0 ELSE COALESCE(p.generation, 0) + 1 END AS computed_gen,
                    CASE
                        WHEN m.parent_code IS NULL THEN m.member_name
                        ELSE COALESCE(p.lineage_path, '') || ' > ' || m.member_name
                    END AS computed_path
                FROM family_members m
                LEFT JOIN family_members p ON p.member_code = m.parent_code
                WHERE m.member_code = %s

                UNION ALL

                SELECT
                    c.member_code,
                    c.member_name,
                    c.parent_code,
                    t.member_name AS computed_father,
                    t.computed_gen + 1 AS computed_gen,
                    t.computed_path || ' > ' || c.member_name AS computed_path
                FROM family_members c
                INNER JOIN tree t ON c.parent_code = t.member_code
            )
            UPDATE family_members fm
            SET
                generation = tree.computed_gen,
                father_name = tree.computed_father,
                lineage_path = tree.computed_path,
                updated_at = NOW()
            FROM tree
            WHERE fm.member_code = tree.member_code
            """,
            (start_code,),
        )


def seed_family_tree(overwrite_structure: bool = False) -> dict[str, Any]:
    """Seed CHB-01 through CHB-22 idempotently in parent-first order.

    When overwrite_structure is False, existing members are left untouched.
    When overwrite_structure is True, tree-structure columns are refreshed
    while preserving customized mobile numbers and profile/spouse details.
    """
    if not _is_db_available():
        _MEM_MEMBERS.clear()
        _ensure_mem_initialized()
        return {
            "inserted": len(_MEM_MEMBERS),
            "updated": 0,
            "skipped": 0,
            "total_seed_records": len(SEED_MEMBERS),
            "overwrite_structure": overwrite_structure,
        }

    init_schema()
    inserted = 0
    updated = 0
    skipped = 0

    with get_connection() as conn:
        with conn.cursor() as cur:
            for item in SEED_MEMBERS:
                cur.execute(
                    "SELECT member_code, mobile_number FROM family_members WHERE member_code = %s",
                    (item["member_code"],),
                )
                existing = cur.fetchone()

                candidate_mobile = item["mobile_number"]
                if not existing and candidate_mobile:
                    cur.execute(
                        "SELECT member_code FROM family_members WHERE mobile_number = %s",
                        (candidate_mobile,),
                    )
                    if cur.fetchone():
                        candidate_mobile = None

                if not existing:
                    cur.execute(
                        """
                        INSERT INTO family_members (
                            member_code, member_name, generation, generation_title,
                            father_name, parent_code, primary_branch, sub_branch,
                            offspring_count, ancestral_origin, lineage_path,
                            mobile_number, relationship, gender, display_order
                        ) VALUES (
                            %s, %s, %s, %s,
                            %s, %s, %s, %s,
                            %s, %s, %s,
                            %s, %s, %s, %s
                        )
                        ON CONFLICT (member_code) DO NOTHING
                        """,
                        (
                            item["member_code"],
                            item["member_name"],
                            item["generation"],
                            item["generation_title"],
                            item["father_name"],
                            item["parent_code"],
                            item["primary_branch"],
                            item["sub_branch"],
                            item["offspring_count"],
                            item["ancestral_origin"],
                            item["lineage_path"],
                            candidate_mobile,
                            item.get("relationship", "Lineage Member"),
                            item.get("gender", "Male"),
                            item.get("display_order", 0),
                        ),
                    )
                    inserted += 1
                elif overwrite_structure:
                    cur.execute(
                        """
                        UPDATE family_members SET
                            member_name = %s,
                            generation = %s,
                            generation_title = %s,
                            father_name = %s,
                            parent_code = %s,
                            primary_branch = %s,
                            sub_branch = %s,
                            offspring_count = %s,
                            ancestral_origin = %s,
                            lineage_path = %s,
                            relationship = COALESCE(NULLIF(relationship, ''), %s),
                            gender = COALESCE(NULLIF(gender, ''), %s),
                            display_order = %s,
                            mobile_number = COALESCE(mobile_number, %s),
                            updated_at = NOW()
                        WHERE member_code = %s
                        """,
                        (
                            item["member_name"],
                            item["generation"],
                            item["generation_title"],
                            item["father_name"],
                            item["parent_code"],
                            item["primary_branch"],
                            item["sub_branch"],
                            item["offspring_count"],
                            item["ancestral_origin"],
                            item["lineage_path"],
                            item.get("relationship", "Lineage Member"),
                            item.get("gender", "Male"),
                            item.get("display_order", 0),
                            candidate_mobile,
                            item["member_code"],
                        ),
                    )
                    updated += 1
                else:
                    skipped += 1

        _recompute_offspring_counts(conn)

    return {
        "inserted": inserted,
        "updated": updated,
        "skipped": skipped,
        "total_seed_records": len(SEED_MEMBERS),
        "overwrite_structure": overwrite_structure,
    }


def next_member_code() -> str:
    """Return the next sequential CHB-XX member code."""
    if not _is_db_available():
        _ensure_mem_initialized()
        codes = list(_MEM_MEMBERS.keys())
    else:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT member_code FROM family_members")
                codes = [r["member_code"] for r in cur.fetchall()]
    max_num = 22 if not codes else 0
    for code in codes:
        if code.upper().startswith("CHB-"):
            tail = code.split("-", 1)[1]
            if tail.isdigit():
                max_num = max(max_num, int(tail))
    return f"CHB-{max_num + 1:02d}"


def list_members(
    generation: int | None = None,
    primary_branch: str | None = None,
    search: str | None = None,
) -> list[dict[str, Any]]:
    """Return filtered family members ordered by generation and display order."""
    if not _is_db_available():
        _ensure_mem_initialized()
        rows = list(_MEM_MEMBERS.values())
        if generation is not None:
            rows = [r for r in rows if r["generation"] == generation]
        if primary_branch and primary_branch != "All":
            rows = [r for r in rows if r["primary_branch"] == primary_branch]
        if search and search.strip():
            q = search.strip().lower()
            rows = [
                r
                for r in rows
                if any(
                    q in str(r.get(f) or "").lower()
                    for f in (
                        "member_code",
                        "member_name",
                        "father_name",
                        "spouse_name",
                        "current_city",
                        "mobile_number",
                    )
                )
            ]
        return sorted(rows, key=lambda x: (x["generation"], x.get("display_order", 0), x["member_code"]))

    clauses: list[str] = []
    params: list[Any] = []

    if generation is not None:
        clauses.append("generation = %s")
        params.append(generation)

    if primary_branch and primary_branch != "All":
        clauses.append("primary_branch = %s")
        params.append(primary_branch)

    if search and search.strip():
        like = f"%{search.strip()}%"
        clauses.append(
            "("
            "member_code ILIKE %s OR "
            "member_name ILIKE %s OR "
            "father_name ILIKE %s OR "
            "spouse_name ILIKE %s OR "
            "current_city ILIKE %s OR "
            "COALESCE(mobile_number, '') ILIKE %s"
            ")"
        )
        params.extend([like, like, like, like, like, like])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    query = f"""
        SELECT *
        FROM family_members
        {where_sql}
        ORDER BY generation ASC, display_order ASC, member_code ASC
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, tuple(params))
            return list(cur.fetchall())


def get_member_by_code(member_code: str) -> dict[str, Any] | None:
    """Fetch one member by member_code."""
    if not _is_db_available():
        _ensure_mem_initialized()
        return deepcopy(_MEM_MEMBERS.get(member_code.strip().upper()))
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM family_members WHERE member_code = %s",
                (member_code.strip().upper(),),
            )
            return cur.fetchone()


def get_member_by_mobile(mobile_number: str) -> dict[str, Any] | None:
    """Fetch one member by normalized mobile_number."""
    mobile = _normalize_mobile(mobile_number)
    if not mobile:
        return None
    if not _is_db_available():
        _ensure_mem_initialized()
        for m in _MEM_MEMBERS.values():
            if m.get("mobile_number") == mobile:
                return deepcopy(m)
        return None
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM family_members WHERE mobile_number = %s",
                (mobile,),
            )
            return cur.fetchone()


def _mem_recompute() -> None:
    """Recompute generation, father_name, lineage_path, and offspring_count in memory."""
    by_code = _MEM_MEMBERS
    children_map: dict[str | None, list[dict[str, Any]]] = {}
    for m in by_code.values():
        children_map.setdefault(m.get("parent_code"), []).append(m)
    for m in by_code.values():
        m["offspring_count"] = len(children_map.get(m["member_code"], []))

    def _walk(node: dict[str, Any], parent: dict[str, Any] | None, depth: int) -> None:
        node["generation"] = depth
        node["father_name"] = parent["member_name"] if parent else "Root Ancestor"
        node["lineage_path"] = (
            f"{parent['lineage_path']} > {node['member_name']}" if parent else node["member_name"]
        )
        for ch in children_map.get(node["member_code"], []):
            _walk(ch, node, depth + 1)

    for root in children_map.get(None, []):
        _walk(root, None, 0)


def upsert_member(data: dict[str, Any]) -> dict[str, Any]:
    """Create or update a family member with full hierarchy & spouse/in-law info."""
    member_code = (data.get("member_code") or next_member_code()).strip().upper()
    member_name = data["member_name"].strip()
    parent_code_raw = data.get("parent_code")
    parent_code = parent_code_raw.strip().upper() if parent_code_raw else None
    if parent_code == member_code:
        raise ValueError("A member cannot be their own parent.")

    mobile = _normalize_mobile(data.get("mobile_number"))

    if not _is_db_available():
        _ensure_mem_initialized()
        parent_row = _MEM_MEMBERS.get(parent_code) if parent_code else None
        if parent_code and not parent_row:
            raise ValueError(f"Parent code '{parent_code}' does not exist.")
        existing = _MEM_MEMBERS.get(member_code, {})
        gen = data.get("generation")
        if gen is None:
            gen = (parent_row["generation"] + 1) if parent_row else 0
        row = {
            "id": existing.get("id", len(_MEM_MEMBERS) + 1),
            "member_code": member_code,
            "member_name": member_name,
            "generation": int(gen),
            "generation_title": (data.get("generation_title") or "").strip()
            or GENERATION_TITLES.get(int(gen), f"पीढ़ी {gen} (Gen {gen})"),
            "father_name": (data.get("father_name") or "").strip()
            or (parent_row["member_name"] if parent_row else "Root Ancestor"),
            "parent_code": parent_code,
            "primary_branch": (data.get("primary_branch") or "").strip()
            or (parent_row["primary_branch"] if parent_row and parent_row["primary_branch"] != "Patriarch Line" else "Patriarch Line"),
            "sub_branch": (data.get("sub_branch") or "").strip()
            or (parent_row["sub_branch"] if parent_row else "Direct Ancestor"),
            "offspring_count": int(data.get("offspring_count") or 0),
            "ancestral_origin": (data.get("ancestral_origin") or DEFAULT_ORIGIN).strip(),
            "lineage_path": (data.get("lineage_path") or "").strip() or member_name,
            "mobile_number": mobile,
            "email": (data.get("email") or "").strip(),
            "current_city": (data.get("current_city") or "").strip(),
            "current_address": (data.get("current_address") or "").strip(),
            "occupation": (data.get("occupation") or "").strip(),
            "date_of_birth": (data.get("date_of_birth") or "").strip(),
            "bio_notes": (data.get("bio_notes") or "").strip(),
            "relationship": (data.get("relationship") or "Lineage Member").strip(),
            "gender": (data.get("gender") or "Male").strip(),
            "mother_name": (data.get("mother_name") or "").strip(),
            "spouse_name": (data.get("spouse_name") or "").strip(),
            "spouse_father_name": (data.get("spouse_father_name") or "").strip(),
            "spouse_mother_name": (data.get("spouse_mother_name") or "").strip(),
            "spouse_origin": (data.get("spouse_origin") or "").strip(),
            "marriage_date": (data.get("marriage_date") or "").strip(),
            "display_order": int(data.get("display_order") or existing.get("display_order", 0)),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        _MEM_MEMBERS[member_code] = row
        _mem_recompute()
        return deepcopy(_MEM_MEMBERS[member_code])

    with get_connection() as conn:
        with conn.cursor() as cur:
            parent_row = None
            if parent_code:
                cur.execute(
                    "SELECT * FROM family_members WHERE member_code = %s",
                    (parent_code,),
                )
                parent_row = cur.fetchone()
                if not parent_row:
                    raise ValueError(f"Parent code '{parent_code}' does not exist.")

            generation = data.get("generation")
            if generation is None:
                generation = (parent_row["generation"] + 1) if parent_row else 0

            generation_title = (data.get("generation_title") or "").strip()
            if not generation_title:
                generation_title = GENERATION_TITLES.get(generation, f"पीढ़ी {generation} (Gen {generation})")

            father_name = (data.get("father_name") or "").strip()
            if not father_name:
                father_name = parent_row["member_name"] if parent_row else "Root Ancestor"

            primary_branch = (data.get("primary_branch") or "").strip()
            if not primary_branch:
                if parent_row and parent_row["primary_branch"] != "Patriarch Line":
                    primary_branch = parent_row["primary_branch"]
                elif generation == 1:
                    primary_branch = f"{member_name.replace(' Ji', '').strip()} Branch"
                else:
                    primary_branch = parent_row["primary_branch"] if parent_row else "Patriarch Line"

            sub_branch = (data.get("sub_branch") or "").strip()
            if not sub_branch:
                sub_branch = parent_row["sub_branch"] if parent_row else "Direct Ancestor"

            lineage_path = (data.get("lineage_path") or "").strip()
            if not lineage_path:
                lineage_path = (
                    f"{parent_row['lineage_path']} > {member_name}"
                    if parent_row
                    else member_name
                )

            ancestral_origin = (data.get("ancestral_origin") or DEFAULT_ORIGIN).strip()

            cur.execute(
                """
                INSERT INTO family_members (
                    member_code, member_name, generation, generation_title,
                    father_name, parent_code, primary_branch, sub_branch,
                    offspring_count, ancestral_origin, lineage_path,
                    mobile_number, email, current_city, current_address,
                    occupation, date_of_birth, bio_notes,
                    relationship, gender, mother_name,
                    spouse_name, spouse_father_name, spouse_mother_name,
                    spouse_origin, marriage_date, display_order, updated_at
                ) VALUES (
                    %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, %s,
                    %s, %s, %s, NOW()
                )
                ON CONFLICT (member_code) DO UPDATE SET
                    member_name = EXCLUDED.member_name,
                    generation = EXCLUDED.generation,
                    generation_title = EXCLUDED.generation_title,
                    father_name = EXCLUDED.father_name,
                    parent_code = EXCLUDED.parent_code,
                    primary_branch = EXCLUDED.primary_branch,
                    sub_branch = EXCLUDED.sub_branch,
                    ancestral_origin = EXCLUDED.ancestral_origin,
                    lineage_path = EXCLUDED.lineage_path,
                    mobile_number = EXCLUDED.mobile_number,
                    email = EXCLUDED.email,
                    current_city = EXCLUDED.current_city,
                    current_address = EXCLUDED.current_address,
                    occupation = EXCLUDED.occupation,
                    date_of_birth = EXCLUDED.date_of_birth,
                    bio_notes = EXCLUDED.bio_notes,
                    relationship = EXCLUDED.relationship,
                    gender = EXCLUDED.gender,
                    mother_name = EXCLUDED.mother_name,
                    spouse_name = EXCLUDED.spouse_name,
                    spouse_father_name = EXCLUDED.spouse_father_name,
                    spouse_mother_name = EXCLUDED.spouse_mother_name,
                    spouse_origin = EXCLUDED.spouse_origin,
                    marriage_date = EXCLUDED.marriage_date,
                    display_order = EXCLUDED.display_order,
                    updated_at = NOW()
                RETURNING *
                """,
                (
                    member_code,
                    member_name,
                    int(generation),
                    generation_title,
                    father_name,
                    parent_code,
                    primary_branch,
                    sub_branch,
                    int(data.get("offspring_count") or 0),
                    ancestral_origin,
                    lineage_path,
                    mobile,
                    (data.get("email") or "").strip(),
                    (data.get("current_city") or "").strip(),
                    (data.get("current_address") or "").strip(),
                    (data.get("occupation") or "").strip(),
                    (data.get("date_of_birth") or "").strip(),
                    (data.get("bio_notes") or "").strip(),
                    (data.get("relationship") or "Lineage Member").strip(),
                    (data.get("gender") or "Male").strip(),
                    (data.get("mother_name") or "").strip(),
                    (data.get("spouse_name") or "").strip(),
                    (data.get("spouse_father_name") or "").strip(),
                    (data.get("spouse_mother_name") or "").strip(),
                    (data.get("spouse_origin") or "").strip(),
                    (data.get("marriage_date") or "").strip(),
                    int(data.get("display_order") or 0),
                ),
            )
            saved = cur.fetchone()
        _refresh_subtree_lineage(conn, member_code)
        _recompute_offspring_counts(conn)
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM family_members WHERE member_code = %s", (member_code,))
            return dict(cur.fetchone() or saved)


def reparent_member(
    member_code: str,
    new_parent_code: str | None,
    display_order: int | None = None,
) -> dict[str, Any]:
    """Reparent a member (used by drag-and-drop tree editor) with cycle protection."""
    code = member_code.strip().upper()
    target_parent = new_parent_code.strip().upper() if new_parent_code else None
    if target_parent == code:
        raise ValueError("Cannot drop a member onto themselves.")

    if not _is_db_available():
        _ensure_mem_initialized()
        member = _MEM_MEMBERS.get(code)
        if not member:
            raise ValueError(f"Member '{code}' not found.")
        parent_row = _MEM_MEMBERS.get(target_parent) if target_parent else None
        if target_parent and not parent_row:
            raise ValueError(f"Target parent '{target_parent}' not found.")
        # Cycle check
        cursor = target_parent
        while cursor:
            if cursor == code:
                raise ValueError(f"Invalid move: '{target_parent}' is a descendant of '{code}'.")
            cursor = (_MEM_MEMBERS.get(cursor) or {}).get("parent_code")
        member["parent_code"] = target_parent
        if parent_row and parent_row["primary_branch"] != "Patriarch Line":
            member["primary_branch"] = parent_row["primary_branch"]
        if parent_row and parent_row["sub_branch"] != "Direct Ancestor":
            member["sub_branch"] = parent_row["sub_branch"]
        if display_order is not None:
            member["display_order"] = display_order
        _mem_recompute()
        return deepcopy(_MEM_MEMBERS[code])

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM family_members WHERE member_code = %s", (code,))
            member = cur.fetchone()
            if not member:
                raise ValueError(f"Member '{code}' not found.")

            parent_row = None
            if target_parent:
                cur.execute(
                    "SELECT * FROM family_members WHERE member_code = %s",
                    (target_parent,),
                )
                parent_row = cur.fetchone()
                if not parent_row:
                    raise ValueError(f"Target parent '{target_parent}' not found.")

                # Cycle check: make sure target_parent is NOT a descendant of code
                cur.execute(
                    """
                    WITH RECURSIVE sub AS (
                        SELECT member_code FROM family_members WHERE member_code = %s
                        UNION ALL
                        SELECT fm.member_code
                        FROM family_members fm
                        INNER JOIN sub s ON fm.parent_code = s.member_code
                    )
                    SELECT 1 FROM sub WHERE member_code = %s
                    """,
                    (code, target_parent),
                )
                if cur.fetchone():
                    raise ValueError(
                        f"Invalid move: '{target_parent}' is a descendant of '{code}'."
                    )

            new_branch = (
                parent_row["primary_branch"]
                if parent_row and parent_row["primary_branch"] != "Patriarch Line"
                else member["primary_branch"]
            )
            new_sub = (
                parent_row["sub_branch"]
                if parent_row and parent_row["sub_branch"] != "Direct Ancestor"
                else member["sub_branch"]
            )

            cur.execute(
                """
                UPDATE family_members
                SET parent_code = %s,
                    primary_branch = %s,
                    sub_branch = %s,
                    display_order = COALESCE(%s, display_order),
                    updated_at = NOW()
                WHERE member_code = %s
                """,
                (target_parent, new_branch, new_sub, display_order, code),
            )

        _refresh_subtree_lineage(conn, code)
        _recompute_offspring_counts(conn)

        with conn.cursor() as cur:
            cur.execute("SELECT * FROM family_members WHERE member_code = %s", (code,))
            return dict(cur.fetchone())


def delete_member(member_code: str, promote_children_to_parent: bool = True) -> dict[str, Any]:
    """Delete a member from the tree and cleanly reassign or detach children."""
    code = member_code.strip().upper()
    if not _is_db_available():
        _ensure_mem_initialized()
        existing = _MEM_MEMBERS.get(code)
        if not existing:
            raise ValueError(f"Member '{code}' not found.")
        replacement_parent = existing["parent_code"] if promote_children_to_parent else None
        children = [m["member_code"] for m in _MEM_MEMBERS.values() if m.get("parent_code") == code]
        for ch_code in children:
            _MEM_MEMBERS[ch_code]["parent_code"] = replacement_parent
        del _MEM_MEMBERS[code]
        _mem_recompute()
        return {
            "deleted": code,
            "reassigned_children": children,
            "new_parent_for_children": replacement_parent,
        }

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM family_members WHERE member_code = %s", (code,))
            existing = cur.fetchone()
            if not existing:
                raise ValueError(f"Member '{code}' not found.")

            replacement_parent = existing["parent_code"] if promote_children_to_parent else None
            cur.execute(
                "SELECT member_code FROM family_members WHERE parent_code = %s",
                (code,),
            )
            children = [r["member_code"] for r in cur.fetchall()]

            cur.execute(
                """
                UPDATE family_members
                SET parent_code = %s, updated_at = NOW()
                WHERE parent_code = %s
                """,
                (replacement_parent, code),
            )
            cur.execute("DELETE FROM family_members WHERE member_code = %s", (code,))

        for child_code in children:
            _refresh_subtree_lineage(conn, child_code)
        _recompute_offspring_counts(conn)

    return {
        "deleted": code,
        "reassigned_children": children,
        "new_parent_for_children": replacement_parent,
    }


def request_otp(mobile_number: str) -> dict[str, Any]:
    """Generate and store a 6-digit OTP for a registered member or admin mobile."""
    mobile = _normalize_mobile(mobile_number)
    if not mobile:
        raise ValueError("Please enter a valid mobile number.")

    settings = get_settings()
    admin_mobile = _normalize_mobile(settings.get("admin_mobile", "8946919241"))
    member = get_member_by_mobile(mobile)
    is_admin = mobile == admin_mobile

    if not member and not is_admin:
        raise ValueError(
            f"Mobile number '{mobile}' is not registered in the Chhabra family directory."
        )

    otp_code = f"{secrets.randbelow(900000) + 100000}"
    if not _is_db_available():
        now_iso = datetime.now(timezone.utc).isoformat()
        session_row = {
            "id": len(_MEM_OTPS) + 1,
            "mobile_number": mobile,
            "otp_code": otp_code,
            "verified": False,
            "created_at": now_iso,
        }
        _MEM_OTPS.append(session_row)
        return {
            "session_id": session_row["id"],
            "mobile_number": mobile,
            "otp_code": otp_code,
            "is_admin": is_admin,
            "member_code": member["member_code"] if member else "ADMIN",
            "member_name": member["member_name"] if member else "Superadmin",
            "created_at": now_iso,
        }

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO otp_sessions (mobile_number, otp_code, verified)
                VALUES (%s, %s, FALSE)
                RETURNING id, mobile_number, otp_code, created_at
                """,
                (mobile, otp_code),
            )
            session_row = dict(cur.fetchone())

    return {
        "session_id": session_row["id"],
        "mobile_number": mobile,
        "otp_code": otp_code,
        "is_admin": is_admin,
        "member_code": member["member_code"] if member else "ADMIN",
        "member_name": member["member_name"] if member else "Superadmin",
        "created_at": session_row["created_at"].isoformat(),
    }


def verify_otp(mobile_number: str, otp_code: str) -> dict[str, Any]:
    """Verify the latest OTP session for mobile_number."""
    mobile = _normalize_mobile(mobile_number)
    code = (otp_code or "").strip()
    if not mobile or not code:
        raise ValueError("Mobile number and OTP code are required.")

    settings = get_settings()
    admin_mobile = _normalize_mobile(settings.get("admin_mobile", "8946919241"))
    is_admin = mobile == admin_mobile

    if not _is_db_available():
        matching = [
            o for o in reversed(_MEM_OTPS)
            if o["mobile_number"] == mobile and not o["verified"]
        ]
        if not matching or matching[0]["otp_code"] != code:
            raise ValueError("Invalid or expired OTP code.")
        matching[0]["verified"] = True
        member = get_member_by_mobile(mobile)
        return {
            "verified": True,
            "is_admin": is_admin,
            "mobile_number": mobile,
            "member": dict(member) if member else None,
        }

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT *
                FROM otp_sessions
                WHERE mobile_number = %s
                  AND verified = FALSE
                  AND created_at >= NOW() - INTERVAL '30 minutes'
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (mobile,),
            )
            otp_row = cur.fetchone()
            if not otp_row or otp_row["otp_code"] != code:
                raise ValueError("Invalid or expired OTP code.")

            cur.execute(
                "UPDATE otp_sessions SET verified = TRUE WHERE id = %s",
                (otp_row["id"],),
            )

    member = get_member_by_mobile(mobile)
    return {
        "verified": True,
        "is_admin": is_admin,
        "mobile_number": mobile,
        "member": dict(member) if member else None,
    }


def update_member_profile(member_code: str, profile: dict[str, Any]) -> dict[str, Any]:
    """Allow an authenticated member to update self-service contact & family details."""
    code = member_code.strip().upper()
    mobile = _normalize_mobile(profile.get("mobile_number"))

    if not _is_db_available():
        _ensure_mem_initialized()
        existing = _MEM_MEMBERS.get(code)
        if not existing:
            raise ValueError(f"Member '{code}' not found.")
        if mobile and mobile != existing.get("mobile_number"):
            for m in _MEM_MEMBERS.values():
                if m.get("mobile_number") == mobile and m["member_code"] != code:
                    raise ValueError(f"Mobile '{mobile}' is already linked to {m['member_code']}.")
        for field in (
            "email", "current_city", "current_address", "occupation",
            "date_of_birth", "bio_notes", "relationship", "mother_name",
            "spouse_name", "spouse_father_name", "spouse_mother_name",
            "spouse_origin", "marriage_date",
        ):
            if profile.get(field) is not None:
                existing[field] = profile[field]
        if mobile:
            existing["mobile_number"] = mobile
        existing["updated_at"] = datetime.now(timezone.utc).isoformat()
        return deepcopy(existing)

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM family_members WHERE member_code = %s", (code,))
            existing = cur.fetchone()
            if not existing:
                raise ValueError(f"Member '{code}' not found.")

            if mobile and mobile != existing["mobile_number"]:
                cur.execute(
                    "SELECT member_code FROM family_members WHERE mobile_number = %s AND member_code <> %s",
                    (mobile, code),
                )
                conflict = cur.fetchone()
                if conflict:
                    raise ValueError(
                        f"Mobile '{mobile}' is already linked to {conflict['member_code']}."
                    )

            cur.execute(
                """
                UPDATE family_members SET
                    mobile_number = COALESCE(%s, mobile_number),
                    email = COALESCE(%s, email),
                    current_city = COALESCE(%s, current_city),
                    current_address = COALESCE(%s, current_address),
                    occupation = COALESCE(%s, occupation),
                    date_of_birth = COALESCE(%s, date_of_birth),
                    bio_notes = COALESCE(%s, bio_notes),
                    relationship = COALESCE(%s, relationship),
                    mother_name = COALESCE(%s, mother_name),
                    spouse_name = COALESCE(%s, spouse_name),
                    spouse_father_name = COALESCE(%s, spouse_father_name),
                    spouse_mother_name = COALESCE(%s, spouse_mother_name),
                    spouse_origin = COALESCE(%s, spouse_origin),
                    marriage_date = COALESCE(%s, marriage_date),
                    updated_at = NOW()
                WHERE member_code = %s
                RETURNING *
                """,
                (
                    mobile,
                    profile.get("email"),
                    profile.get("current_city"),
                    profile.get("current_address"),
                    profile.get("occupation"),
                    profile.get("date_of_birth"),
                    profile.get("bio_notes"),
                    profile.get("relationship"),
                    profile.get("mother_name"),
                    profile.get("spouse_name"),
                    profile.get("spouse_father_name"),
                    profile.get("spouse_mother_name"),
                    profile.get("spouse_origin"),
                    profile.get("marriage_date"),
                    code,
                ),
            )
            return dict(cur.fetchone())


RECURSIVE_TREE_SQL = """
WITH RECURSIVE family_tree AS (
    SELECT
        member_code,
        member_name,
        parent_code,
        father_name,
        generation,
        generation_title,
        primary_branch,
        sub_branch,
        offspring_count,
        ancestral_origin,
        lineage_path,
        mobile_number,
        relationship,
        mother_name,
        spouse_name,
        spouse_father_name,
        spouse_mother_name,
        spouse_origin,
        marriage_date,
        current_city,
        occupation,
        display_order,
        0 AS depth,
        ARRAY[display_order, id] AS sort_path,
        member_code::TEXT AS code_path
    FROM family_members
    WHERE parent_code IS NULL

    UNION ALL

    SELECT
        c.member_code,
        c.member_name,
        c.parent_code,
        c.father_name,
        c.generation,
        c.generation_title,
        c.primary_branch,
        c.sub_branch,
        c.offspring_count,
        c.ancestral_origin,
        c.lineage_path,
        c.mobile_number,
        c.relationship,
        c.mother_name,
        c.spouse_name,
        c.spouse_father_name,
        c.spouse_mother_name,
        c.spouse_origin,
        c.marriage_date,
        c.current_city,
        c.occupation,
        c.display_order,
        ft.depth + 1 AS depth,
        ft.sort_path || ARRAY[c.display_order, c.id] AS sort_path,
        ft.code_path || ' -> ' || c.member_code AS code_path
    FROM family_members c
    INNER JOIN family_tree ft ON c.parent_code = ft.member_code
)
SELECT *
FROM family_tree
ORDER BY sort_path ASC;
"""


def get_recursive_tree(root_code: str | None = None) -> list[dict[str, Any]]:
    """Run a PostgreSQL WITH RECURSIVE CTE query for the complete hierarchy."""
    if not _is_db_available():
        _ensure_mem_initialized()
        rows: list[dict[str, Any]] = []
        by_parent: dict[str | None, list[dict[str, Any]]] = {}
        for m in sorted(
            _MEM_MEMBERS.values(),
            key=lambda x: (x.get("display_order", 0), x.get("id", 0), x["member_code"]),
        ):
            by_parent.setdefault(m.get("parent_code"), []).append(m)

        def _dfs(node: dict[str, Any], depth: int, path_codes: str) -> None:
            copy_item = deepcopy(node)
            copy_item["depth"] = depth
            copy_item["code_path"] = path_codes
            rows.append(copy_item)
            for child in by_parent.get(node["member_code"], []):
                _dfs(child, depth + 1, f"{path_codes} -> {child['member_code']}")

        starts = (
            [_MEM_MEMBERS[root_code.strip().upper()]]
            if root_code and root_code.strip().upper() in _MEM_MEMBERS
            else by_parent.get(None, [])
        )
        for st_node in starts:
            _dfs(st_node, 0, st_node["member_code"])
        return rows

    if root_code:
        sql = """
        WITH RECURSIVE family_tree AS (
            SELECT
                member_code, member_name, parent_code, father_name,
                generation, generation_title, primary_branch, sub_branch,
                offspring_count, ancestral_origin, lineage_path, mobile_number,
                relationship, mother_name, spouse_name, spouse_father_name,
                spouse_mother_name, spouse_origin, marriage_date,
                current_city, occupation, display_order,
                0 AS depth,
                ARRAY[display_order, id] AS sort_path,
                member_code::TEXT AS code_path
            FROM family_members
            WHERE member_code = %s

            UNION ALL

            SELECT
                c.member_code, c.member_name, c.parent_code, c.father_name,
                c.generation, c.generation_title, c.primary_branch, c.sub_branch,
                c.offspring_count, c.ancestral_origin, c.lineage_path, c.mobile_number,
                c.relationship, c.mother_name, c.spouse_name, c.spouse_father_name,
                c.spouse_mother_name, c.spouse_origin, c.marriage_date,
                c.current_city, c.occupation, c.display_order,
                ft.depth + 1 AS depth,
                ft.sort_path || ARRAY[c.display_order, c.id] AS sort_path,
                ft.code_path || ' -> ' || c.member_code AS code_path
            FROM family_members c
            INNER JOIN family_tree ft ON c.parent_code = ft.member_code
        )
        SELECT * FROM family_tree ORDER BY sort_path ASC;
        """
        params: tuple[Any, ...] = (root_code.strip().upper(),)
    else:
        sql = RECURSIVE_TREE_SQL
        params = ()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            rows = []
            for row in cur.fetchall():
                item = dict(row)
                item.pop("sort_path", None)
                rows.append(item)
            return rows

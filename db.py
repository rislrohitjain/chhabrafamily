"""PostgreSQL database layer for the Chhabra Family Tree & Lineage Portal."""

from __future__ import annotations

import json
import os
import secrets
import sqlite3
import time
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
LOCAL_SQLITE_PATH = Path(__file__).resolve().parent / "chhabra_local.db"

# Local SQLite-backed store used automatically when PostgreSQL is offline
_MEM_MEMBERS: dict[str, dict[str, Any]] = {}
_MEM_OTPS: list[dict[str, Any]] = []
_MEM_SETTINGS: dict[str, str] = {}
_MEM_ACTIVITY: list[dict[str, Any]] = []
_MEM_SUGGESTIONS: list[dict[str, Any]] = []
_MEM_QUIZ_SCORES: list[dict[str, Any]] = []
_MEM_NUDGES: list[dict[str, Any]] = []
_LOCAL_INITIALIZED = False
_DB_CHECK_CACHE: dict[str, Any] = {"ok": None, "checked_at": 0.0}


def _sqlite_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(LOCAL_SQLITE_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def _save_local_snapshot() -> None:
    """Persist all local fallback stores (members, settings, activity, suggestions, quiz, nudges) to SQLite."""
    try:
        with _sqlite_conn() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS local_kv (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
            payloads = {
                "members": list(_MEM_MEMBERS.values()),
                "settings": _MEM_SETTINGS,
                "activity": _MEM_ACTIVITY[-500:],
                "suggestions": _MEM_SUGGESTIONS,
                "quiz_scores": _MEM_QUIZ_SCORES,
                "nudges": _MEM_NUDGES[-200:],
            }
            for k, v in payloads.items():
                conn.execute(
                    "INSERT OR REPLACE INTO local_kv (k, v) VALUES (?, ?)",
                    (k, json.dumps(v, ensure_ascii=False)),
                )
    except Exception:
        pass


def _ensure_mem_initialized() -> None:
    global _LOCAL_INITIALIZED
    if _LOCAL_INITIALIZED and _MEM_MEMBERS:
        return

    loaded: dict[str, Any] = {}
    try:
        with _sqlite_conn() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS local_kv (k TEXT PRIMARY KEY, v TEXT NOT NULL)")
            for row in conn.execute("SELECT k, v FROM local_kv").fetchall():
                loaded[row["k"]] = json.loads(row["v"])
    except Exception:
        pass

    if not _MEM_SETTINGS:
        _MEM_SETTINGS.update(_default_settings())
        if isinstance(loaded.get("settings"), dict):
            _MEM_SETTINGS.update(loaded["settings"])

    if not _MEM_MEMBERS:
        if isinstance(loaded.get("members"), list) and loaded["members"]:
            for row in loaded["members"]:
                _MEM_MEMBERS[row["member_code"]] = row
        else:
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

    if not _MEM_ACTIVITY and isinstance(loaded.get("activity"), list):
        _MEM_ACTIVITY.extend(loaded["activity"])
    if not _MEM_SUGGESTIONS and isinstance(loaded.get("suggestions"), list):
        _MEM_SUGGESTIONS.extend(loaded["suggestions"])
    if not _MEM_QUIZ_SCORES and isinstance(loaded.get("quiz_scores"), list):
        _MEM_QUIZ_SCORES.extend(loaded["quiz_scores"])
    if not _MEM_NUDGES and isinstance(loaded.get("nudges"), list):
        _MEM_NUDGES.extend(loaded["nudges"])

    if not _MEM_ACTIVITY:
        now_iso = datetime.now(timezone.utc).isoformat()
        _MEM_ACTIVITY.extend([
            {
                "id": 1, "user_id": "CHB-01", "user_name": "Sugan Mal Ji",
                "action_type": "session_start", "target_member_id": "CHB-01",
                "ai_transcript": "Root patriarch lineage portal initialized",
                "metadata_json": "{}", "device": "local", "created_at": now_iso,
            },
            {
                "id": 2, "user_id": "CHB-21", "user_name": "Mithun Chhabra",
                "action_type": "view_member", "target_member_id": "CHB-07",
                "ai_transcript": "Explored 3D Family Galaxy",
                "metadata_json": "{}", "device": "local", "created_at": now_iso,
            },
        ])
    if not _MEM_NUDGES:
        _MEM_NUDGES.append({
            "id": 1, "from_user_id": "CHB-21", "from_name": "Mithun Chhabra",
            "to_member_code": "CHB-01", "to_name": "Sugan Mal Ji",
            "message": "🙏 सादर नमस्ते दादाजी!", "created_at": datetime.now(timezone.utc).isoformat(),
        })

    _LOCAL_INITIALIZED = True
    _save_local_snapshot()


def _is_db_available() -> bool:
    now = time.monotonic()
    if _DB_CHECK_CACHE["ok"] is not None and (now - _DB_CHECK_CACHE["checked_at"]) < 25.0:
        return bool(_DB_CHECK_CACHE["ok"])
    try:
        conn = psycopg.connect(get_database_url(), row_factory=dict_row, connect_timeout=1)
        try:
            with conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
            _DB_CHECK_CACHE["ok"] = True
            _DB_CHECK_CACHE["checked_at"] = now
            return True
        finally:
            conn.close()
    except Exception:
        _DB_CHECK_CACHE["ok"] = False
        _DB_CHECK_CACHE["checked_at"] = now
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
    """Verify PostgreSQL connectivity or report local SQLite persistence."""
    if _is_db_available():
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
            _DB_CHECK_CACHE["ok"] = False
            _ensure_mem_initialized()
            return {
                "connected": True,
                "mode": "local_sqlite",
                "sqlite_path": LOCAL_SQLITE_PATH.name,
                "postgres_note": str(exc),
                "member_count": len(_MEM_MEMBERS),
            }
    _ensure_mem_initialized()
    return {
        "connected": True,
        "mode": "local_sqlite",
        "sqlite_path": LOCAL_SQLITE_PATH.name,
        "member_count": len(_MEM_MEMBERS),
    }


def get_settings() -> dict[str, str]:
    """Fetch all application settings merged over defaults."""
    settings = _default_settings()
    if not _is_db_available():
        _ensure_mem_initialized()
        return {**settings, **_MEM_SETTINGS}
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
            if key == "default_language" and val not in ("en", "hi", "hinglish"):
                val = "en"
            if key == "voice_gender" and val not in ("male", "female"):
                val = "female"
            _MEM_SETTINGS[key] = str(val).strip()
        _save_local_snapshot()
        return get_settings()

    with get_connection() as conn:
        with conn.cursor() as cur:
            for key, val in updates.items():
                if key not in allowed_keys or val is None:
                    continue
                if key == "default_language" and val not in ("en", "hi", "hinglish"):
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
        global _LOCAL_INITIALIZED
        _MEM_MEMBERS.clear()
        _LOCAL_INITIALIZED = False
        try:
            with _sqlite_conn() as conn:
                conn.execute("DELETE FROM local_kv WHERE k = 'members'")
        except Exception:
            pass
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
        _save_local_snapshot()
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
        _save_local_snapshot()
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
        _save_local_snapshot()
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
        _save_local_snapshot()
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


# ---------------------------------------------------------------------------
# User Activity, AI Long-Term Memory, Popularity Heatmap, Suggestions, Quiz & Namaste
# ---------------------------------------------------------------------------


def log_activity(
    user_id: str,
    action_type: str,
    target_member_id: str = "",
    ai_transcript: str = "",
    user_name: str = "Family Guest",
    device: str = "web",
    metadata_json: str = "{}",
) -> dict[str, Any]:
    """Persist any user interaction (click, search, AI chat/voice, quiz, call, WhatsApp, nudge)."""
    uid = (user_id or "guest").strip()[:60]
    uname = (user_name or "Family Guest").strip()[:120]
    target = (target_member_id or "").strip().upper()[:20]

    if not _is_db_available():
        _ensure_mem_initialized()
        entry = {
            "id": len(_MEM_ACTIVITY) + 1,
            "user_id": uid,
            "user_name": uname,
            "action_type": action_type.strip()[:60],
            "target_member_id": target,
            "ai_transcript": ai_transcript or "",
            "metadata_json": metadata_json or "{}",
            "device": (device or "web")[:120],
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        _MEM_ACTIVITY.append(entry)
        _save_local_snapshot()
        return deepcopy(entry)

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO user_activity (
                    user_id, user_name, action_type, target_member_id,
                    ai_transcript, metadata_json, device
                ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING *
                """,
                (uid, uname, action_type.strip()[:60], target, ai_transcript or "", metadata_json or "{}", (device or "web")[:120]),
            )
            row = dict(cur.fetchone())
            row["created_at"] = row["created_at"].isoformat()
            return row


def list_activity(user_id: str | None = None, limit: int = 40) -> list[dict[str, Any]]:
    """Return recent activity events globally or filtered by user_id."""
    if not _is_db_available():
        _ensure_mem_initialized()
        items = _MEM_ACTIVITY
        if user_id:
            items = [x for x in items if x["user_id"] == user_id]
        return list(reversed(items[-limit:]))

    with get_connection() as conn:
        with conn.cursor() as cur:
            if user_id:
                cur.execute(
                    """
                    SELECT * FROM user_activity
                    WHERE user_id = %s
                    ORDER BY created_at DESC
                    LIMIT %s
                    """,
                    (user_id, limit),
                )
            else:
                cur.execute(
                    """
                    SELECT * FROM user_activity
                    ORDER BY created_at DESC
                    LIMIT %s
                    """,
                    (limit,),
                )
            out = []
            for row in cur.fetchall():
                d = dict(row)
                d["created_at"] = d["created_at"].isoformat()
                out.append(d)
            return out


def get_popularity_map(days: int = 7) -> dict[str, int]:
    """Compute activity heat score per member_code for the 3D Popularity Glow Heatmap."""
    if not _is_db_available():
        _ensure_mem_initialized()
        counts: dict[str, int] = {}
        for act in _MEM_ACTIVITY:
            code = act.get("target_member_id")
            if code:
                counts[code] = counts.get(code, 0) + 1
        return counts

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT target_member_id, COUNT(*) AS cnt
                FROM user_activity
                WHERE target_member_id <> ''
                  AND created_at >= NOW() - (%s || ' days')::INTERVAL
                GROUP BY target_member_id
                """,
                (str(int(days)),),
            )
            return {r["target_member_id"]: int(r["cnt"]) for r in cur.fetchall()}


def get_user_memory_context(user_id: str, language: str = "hinglish") -> dict[str, Any]:
    """Build context-aware greeting, explored %, unexplored relative, and memory summary."""
    members = list_members()
    by_code = {m["member_code"]: m for m in members}
    history = list_activity(user_id=user_id, limit=25)

    explored_codes = {
        h["target_member_id"]
        for h in history
        if h.get("target_member_id") and h["target_member_id"] in by_code
    }
    total = max(len(members), 1)
    explored_pct = round((len(explored_codes) / total) * 100)
    unexplored = [m for m in members if m["member_code"] not in explored_codes]
    suggested_member = unexplored[0] if unexplored else (members[-1] if members else None)

    last_target = next(
        (by_code[h["target_member_id"]] for h in history if h.get("target_member_id") in by_code),
        None,
    )
    last_question = next(
        (h["ai_transcript"] for h in history if h.get("action_type") in ("ai_chat", "ai_voice") and h.get("ai_transcript")),
        "",
    )

    if language == "hi":
        greeting = (
            f"वापसी पर स्वागत है! पिछली बार आप {last_target['member_name']} ({last_target['member_code']}) की जानकारी देख रहे थे — क्या आपकी उनसे बात हुई?"
            if last_target
            else "नमस्ते! छाबड़ा 3D परिवार गैलेक्सी में आपका स्वागत है।"
        )
        icebreaker = (
            f"आपने अब तक परिवार वृक्ष का {explored_pct}% हिस्सा देखा है! आज {suggested_member['member_name']} ({suggested_member['member_code']}) को AI शुभकामना भेजें या रिश्ता क्विज़ खेलें।"
            if suggested_member
            else "आपने पूरा परिवार वृक्ष देख लिया है! अब रिश्ता क्विज़ में नंबर 1 बनें।"
        )
    elif language == "hinglish":
        greeting = (
            f"Welcome back! Last time aap {last_target['member_name']} ({last_target['member_code']}) ka profile dekh rahe the — kya unse baat hui?"
            if last_target
            else "Namaste! Chhabra 3D Family Galaxy mein aapka swagat hai!"
        )
        icebreaker = (
            f"Aapne abhi tak tree ka {explored_pct}% explore kiya hai! Aaj {suggested_member['member_name']} ({suggested_member['member_code']}) ko ek AI Namaste/Wish bhejein ya Rishta Quiz khelein!"
            if suggested_member
            else "Wah! Aapne 100% family tree explore kar liya hai! Chaliye Rishta Quiz khelte hain."
        )
    else:
        greeting = (
            f"Welcome back! Last time you explored {last_target['member_name']} ({last_target['member_code']}) — did you get to connect with them?"
            if last_target
            else "Welcome to the Chhabra 3D Family Galaxy!"
        )
        icebreaker = (
            f"You've explored {explored_pct}% of the family tree! Tap here to send an AI wish to {suggested_member['member_name']} ({suggested_member['member_code']}) or play the Rishta Quiz."
            if suggested_member
            else "You've explored 100% of the tree! Challenge the family in the Rishta Quiz."
        )

    return {
        "user_id": user_id,
        "explored_count": len(explored_codes),
        "total_members": len(members),
        "explored_percent": explored_pct,
        "last_target_member": last_target,
        "last_question": last_question,
        "suggested_member": suggested_member,
        "greeting": greeting,
        "icebreaker": icebreaker,
        "recent_history": history[:15],
    }


def create_suggestion(data: dict[str, Any]) -> dict[str, Any]:
    """Log a Quick Suggest / Add Relative or mobile update request for admin approval."""
    if not _is_db_available():
        _ensure_mem_initialized()
        row = {
            "id": len(_MEM_SUGGESTIONS) + 1,
            "submitted_by_user_id": data.get("submitted_by_user_id", "guest"),
            "submitted_by_name": data.get("submitted_by_name", "Family Member"),
            "parent_code": (data.get("parent_code") or "").strip().upper() or None,
            "suggested_name": data["suggested_name"].strip(),
            "relationship": data.get("relationship", "Relative"),
            "mobile_number": data.get("mobile_number", ""),
            "spouse_name": data.get("spouse_name", ""),
            "spouse_father_name": data.get("spouse_father_name", ""),
            "spouse_mother_name": data.get("spouse_mother_name", ""),
            "current_city": data.get("current_city", ""),
            "notes": data.get("notes", ""),
            "status": "pending",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        _MEM_SUGGESTIONS.append(row)
        _save_local_snapshot()
        return deepcopy(row)

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO relative_suggestions (
                    submitted_by_user_id, submitted_by_name, parent_code,
                    suggested_name, relationship, mobile_number,
                    spouse_name, spouse_father_name, spouse_mother_name,
                    current_city, notes, status
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'pending')
                RETURNING *
                """,
                (
                    data.get("submitted_by_user_id", "guest"),
                    data.get("submitted_by_name", "Family Member"),
                    (data.get("parent_code") or "").strip().upper() or None,
                    data["suggested_name"].strip(),
                    data.get("relationship", "Relative"),
                    data.get("mobile_number", ""),
                    data.get("spouse_name", ""),
                    data.get("spouse_father_name", ""),
                    data.get("spouse_mother_name", ""),
                    data.get("current_city", ""),
                    data.get("notes", ""),
                ),
            )
            row = dict(cur.fetchone())
            row["created_at"] = row["created_at"].isoformat()
            return row


def list_suggestions(status: str | None = None) -> list[dict[str, Any]]:
    """List pending/approved/rejected relative suggestions."""
    if not _is_db_available():
        _ensure_mem_initialized()
        items = _MEM_SUGGESTIONS
        if status:
            items = [s for s in items if s["status"] == status]
        return list(reversed(items))

    with get_connection() as conn:
        with conn.cursor() as cur:
            if status:
                cur.execute(
                    "SELECT * FROM relative_suggestions WHERE status = %s ORDER BY created_at DESC",
                    (status,),
                )
            else:
                cur.execute("SELECT * FROM relative_suggestions ORDER BY created_at DESC")
            out = []
            for row in cur.fetchall():
                d = dict(row)
                d["created_at"] = d["created_at"].isoformat()
                out.append(d)
            return out


def review_suggestion(suggestion_id: int, approve: bool = True) -> dict[str, Any]:
    """Approve (auto-adds to family_members) or reject a relative suggestion."""
    target_status = "approved" if approve else "rejected"
    if not _is_db_available():
        _ensure_mem_initialized()
        found = next((s for s in _MEM_SUGGESTIONS if s["id"] == suggestion_id), None)
        if not found:
            raise ValueError(f"Suggestion #{suggestion_id} not found.")
        found["status"] = target_status
        created_member = None
        if approve:
            created_member = upsert_member(
                {
                    "member_name": found["suggested_name"],
                    "parent_code": found.get("parent_code"),
                    "relationship": found.get("relationship") or "Son",
                    "mobile_number": found.get("mobile_number") or None,
                    "spouse_name": found.get("spouse_name") or "",
                    "spouse_father_name": found.get("spouse_father_name") or "",
                    "spouse_mother_name": found.get("spouse_mother_name") or "",
                    "current_city": found.get("current_city") or "",
                    "bio_notes": found.get("notes") or "",
                }
            )
        _save_local_snapshot()
        return {"suggestion": deepcopy(found), "created_member": created_member}

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM relative_suggestions WHERE id = %s", (suggestion_id,))
            found = cur.fetchone()
            if not found:
                raise ValueError(f"Suggestion #{suggestion_id} not found.")
            cur.execute(
                "UPDATE relative_suggestions SET status = %s WHERE id = %s RETURNING *",
                (target_status, suggestion_id),
            )
            updated = dict(cur.fetchone())
            updated["created_at"] = updated["created_at"].isoformat()

    created_member = None
    if approve:
        created_member = upsert_member(
            {
                "member_name": updated["suggested_name"],
                "parent_code": updated.get("parent_code"),
                "relationship": updated.get("relationship") or "Son",
                "mobile_number": updated.get("mobile_number") or None,
                "spouse_name": updated.get("spouse_name") or "",
                "spouse_father_name": updated.get("spouse_father_name") or "",
                "spouse_mother_name": updated.get("spouse_mother_name") or "",
                "current_city": updated.get("current_city") or "",
                "bio_notes": updated.get("notes") or "",
            }
        )
    return {"suggestion": updated, "created_member": created_member}


def save_quiz_score(user_id: str, user_name: str, score: int, total_questions: int, streak: int) -> dict[str, Any]:
    """Store Rishta Quiz score for the live family leaderboard."""
    if not _is_db_available():
        _ensure_mem_initialized()
        row = {
            "id": len(_MEM_QUIZ_SCORES) + 1,
            "user_id": user_id,
            "user_name": user_name,
            "score": score,
            "total_questions": total_questions,
            "streak": streak,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        _MEM_QUIZ_SCORES.append(row)
        _save_local_snapshot()
        return deepcopy(row)

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO quiz_scores (user_id, user_name, score, total_questions, streak)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING *
                """,
                (user_id, user_name, score, total_questions, streak),
            )
            row = dict(cur.fetchone())
            row["created_at"] = row["created_at"].isoformat()
            return row


def get_quiz_leaderboard(limit: int = 10) -> list[dict[str, Any]]:
    """Return top quiz scores."""
    if not _is_db_available():
        _ensure_mem_initialized()
        return sorted(_MEM_QUIZ_SCORES, key=lambda x: (x["score"], x["streak"]), reverse=True)[:limit]

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT user_id, user_name, MAX(score) AS score, MAX(streak) AS streak, MAX(created_at) AS created_at
                FROM quiz_scores
                GROUP BY user_id, user_name
                ORDER BY score DESC, streak DESC
                LIMIT %s
                """,
                (limit,),
            )
            out = []
            for row in cur.fetchall():
                d = dict(row)
                d["created_at"] = d["created_at"].isoformat()
                out.append(d)
            return out


def send_namaste_nudge(from_user_id: str, from_name: str, to_member_code: str, message: str = "🙏 सादर नमस्ते!") -> dict[str, Any]:
    """Send a playful live Namaste Nudge to a family member."""
    target = get_member_by_code(to_member_code)
    if not target:
        raise ValueError(f"Member '{to_member_code}' not found.")

    if not _is_db_available():
        _ensure_mem_initialized()
        row = {
            "id": len(_MEM_NUDGES) + 1,
            "from_user_id": from_user_id,
            "from_name": from_name,
            "to_member_code": target["member_code"],
            "to_name": target["member_name"],
            "message": message,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        _MEM_NUDGES.append(row)
        _save_local_snapshot()
        return deepcopy(row)

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO namaste_nudges (from_user_id, from_name, to_member_code, to_name, message)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING *
                """,
                (from_user_id, from_name, target["member_code"], target["member_name"], message),
            )
            row = dict(cur.fetchone())
            row["created_at"] = row["created_at"].isoformat()
            return row


def list_namaste_nudges(limit: int = 15) -> list[dict[str, Any]]:
    """Return latest Namaste Nudges."""
    if not _is_db_available():
        _ensure_mem_initialized()
        return list(reversed(_MEM_NUDGES[-limit:]))

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM namaste_nudges ORDER BY created_at DESC LIMIT %s", (limit,))
            out = []
            for row in cur.fetchall():
                d = dict(row)
                d["created_at"] = d["created_at"].isoformat()
                out.append(d)
            return out


def compute_relation_path(from_code: str, to_code: str, language: str = "hinglish") -> dict[str, Any]:
    """Compute LCA path and step-by-step relationship between any two members."""
    members = list_members()
    by_code = {m["member_code"]: m for m in members}
    a = by_code.get(from_code.strip().upper())
    b = by_code.get(to_code.strip().upper())
    if not a or not b:
        raise ValueError("Both member codes must exist in the family tree.")

    def _ancestors(node: dict[str, Any]) -> list[str]:
        chain = [node["member_code"]]
        cur_code = node.get("parent_code")
        seen = {node["member_code"]}
        while cur_code and cur_code in by_code and cur_code not in seen:
            seen.add(cur_code)
            chain.append(cur_code)
            cur_code = by_code[cur_code].get("parent_code")
        return chain

    anc_a = _ancestors(a)
    anc_b = _ancestors(b)
    set_b = set(anc_b)
    lca = next((c for c in anc_a if c in set_b), None)

    if lca is None:
        path_codes = [a["member_code"], b["member_code"]]
        up_steps, down_steps = 0, 0
    else:
        up_part = anc_a[: anc_a.index(lca) + 1]
        down_part = list(reversed(anc_b[: anc_b.index(lca)]))
        path_codes = up_part + down_part
        up_steps = anc_a.index(lca)
        down_steps = anc_b.index(lca)

    # Human-readable Indian relationship label
    if a["member_code"] == b["member_code"]:
        rel_en, rel_hi, rel_hg = "Same Person", "स्वयं (Same Person)", "Same Person (Khud)"
    elif up_steps == 0 and down_steps == 1:
        rel_en, rel_hi, rel_hg = "Son / Child", "पुत्र / संतान", "Beta / Child"
    elif up_steps == 1 and down_steps == 0:
        rel_en, rel_hi, rel_hg = "Father / Parent", "पिताजी", "Pitaji / Father"
    elif up_steps == 0 and down_steps == 2:
        rel_en, rel_hi, rel_hg = "Grandson / Pota", "पोता / पौत्र", "Pota / Grandson"
    elif up_steps == 2 and down_steps == 0:
        rel_en, rel_hi, rel_hg = "Grandfather / Dadaji", "दादाजी", "Dadaji / Grandfather"
    elif up_steps == 1 and down_steps == 1:
        rel_en, rel_hi, rel_hg = "Brother / Sibling", "सगे भाई", "Sage Bhai (Brother)"
    elif up_steps == 2 and down_steps == 1:
        rel_en, rel_hi, rel_hg = "Uncle (Chacha / Tau Ji)", "चाचाजी / ताऊजी", "Chachaji / Tauji"
    elif up_steps == 1 and down_steps == 2:
        rel_en, rel_hi, rel_hg = "Nephew (Bhatija)", "भतीजा", "Bhatija (Nephew)"
    elif up_steps == down_steps and up_steps >= 2:
        rel_en, rel_hi, rel_hg = f"Cousin ({up_steps - 1}x removed)", "चचेरे भाई / कज़िन", "Cousin Bhai (Chachere)"
    else:
        rel_en = f"Lineage Relative ({up_steps} up, {down_steps} down)"
        rel_hi = f"पारिवारिक वंशज ({up_steps} पीढ़ी ऊपर, {down_steps} नीचे)"
        rel_hg = f"Family Rishta ({up_steps} up, {down_steps} down via {by_code[lca]['member_name'] if lca else 'Root'})"

    steps = [
        {
            "member_code": c,
            "member_name": by_code[c]["member_name"],
            "generation": by_code[c]["generation"],
        }
        for c in path_codes
    ]
    label = rel_hi if language == "hi" else (rel_hg if language == "hinglish" else rel_en)
    chain_str = " → ".join(s["member_name"] for s in steps)
    return {
        "from_code": a["member_code"],
        "to_code": b["member_code"],
        "lca_code": lca,
        "lca_name": by_code[lca]["member_name"] if lca else None,
        "relation_label": label,
        "path_codes": path_codes,
        "steps": steps,
        "summary": f"{a['member_name']} ↔ {b['member_name']}: {label} ({chain_str})",
    }

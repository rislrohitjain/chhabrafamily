"""FastAPI REST API & Interactive Portal for the Chhabra Family Tree."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Query, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import db
import services

load_dotenv()

PORTAL_HTML_PATH = Path(__file__).resolve().parent / "templates" / "portal.html"
BHAT_HTML_PATH = Path(__file__).resolve().parent / "templates" / "bhat.html"
TREE_HTML_PATH = Path(__file__).resolve().parent / "templates" / "tree.html"
SUPERADMIN_TREE_HTML_PATH = Path(__file__).resolve().parent / "templates" / "superadmin_tree.html"
STATIC_DIR = Path(__file__).resolve().parent / "static"
try:
    STATIC_DIR.mkdir(exist_ok=True)
except OSError:
    pass


@asynccontextmanager
async def lifespan(_: FastAPI):
    try:
        db.init_schema()
    except Exception as exc:
        print(f"[startup warning] PostgreSQL init skipped: {exc}")
    yield


app = FastAPI(
    title="Chhabra Family Tree & Lineage API",
    description="PostgreSQL + FastAPI backend for Chhabra family tree, OTP login, drag-and-drop reparenting, Ollama bilingual AI, and Indian TTS.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR), check_dir=False), name="static")


# ---------------------------------------------------------------------------
# Pydantic Models
# ---------------------------------------------------------------------------


LangLiteral = Literal["en", "hi", "hinglish", "raj", "mwr"]


class SeedRequest(BaseModel):
    overwrite_structure: bool = False
    replace_all: bool = False


class MemberUpsertRequest(BaseModel):
    member_code: str | None = Field(default=None, max_length=20)
    member_name: str = Field(..., min_length=1, max_length=150)
    member_name_hi: str = ""
    generation: int | None = None
    generation_title: str | None = None
    father_name: str | None = None
    father_name_hi: str = ""
    parent_code: str | None = None
    primary_branch: str | None = None
    sub_branch: str | None = None
    offspring_count: int = 0
    ancestral_origin: str = "हरसोली (राजस्थान)"
    lineage_path: str | None = None
    mobile_number: str | None = None
    email: str = ""
    current_city: str = ""
    current_address: str = ""
    occupation: str = ""
    date_of_birth: str = ""
    bio_notes: str = ""
    relationship: str = "Son"
    gender: str = "Male"
    mother_name: str = ""
    spouse_name: str = ""
    spouse_name_hi: str = ""
    spouse_father_name: str = ""
    spouse_mother_name: str = ""
    spouse_origin: str = ""
    marriage_date: str = ""
    approval_status: str = "approved"
    profile_pic_url: str = ""
    latitude: float | None = None
    longitude: float | None = None
    map_place_name: str = ""
    display_order: int = 0


class MemberRegisterRequest(BaseModel):
    member_name: str = Field(..., min_length=1, max_length=150)
    member_name_hi: str = ""
    mobile_number: str = Field(..., min_length=6, max_length=20)
    parent_code: str | None = "CHB-01"
    relationship: str = "Son"
    gender: str = "Male"
    spouse_name: str = ""
    spouse_name_hi: str = ""
    current_city: str = ""
    date_of_birth: str = ""
    occupation: str = ""
    profile_pic_url: str = ""
    bio_notes: str = ""


class ReparentRequest(BaseModel):
    member_code: str
    new_parent_code: str | None = None
    display_order: int | None = None


class OtpRequest(BaseModel):
    mobile_number: str = Field(..., min_length=6, max_length=20)


class OtpVerifyRequest(BaseModel):
    mobile_number: str
    otp_code: str


class AdminLoginRequest(BaseModel):
    mobile_number: str
    code: str


class ProfileUpdateRequest(BaseModel):
    mobile_number: str | None = None
    member_name_hi: str | None = None
    email: str | None = None
    current_city: str | None = None
    current_address: str | None = None
    occupation: str | None = None
    date_of_birth: str | None = None
    bio_notes: str | None = None
    relationship: str | None = None
    gender: str | None = None
    mother_name: str | None = None
    spouse_name: str | None = None
    spouse_name_hi: str | None = None
    spouse_father_name: str | None = None
    spouse_mother_name: str | None = None
    spouse_origin: str | None = None
    marriage_date: str | None = None
    profile_pic_url: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    map_place_name: str | None = None


class ManageRelationshipRequest(BaseModel):
    prompt: str = Field(..., min_length=2)
    language: LangLiteral = "hi"


class PhotoUploadRequest(BaseModel):
    profile_pic_url: str = Field(..., min_length=5)


class SettingsUpdateRequest(BaseModel):
    admin_mobile: str | None = None
    admin_pin: str | None = None
    llm_provider: Literal["auto", "ollama", "gemini", "openai", "bahi_only"] | None = None
    ollama_base_url: str | None = None
    ollama_model: str | None = None
    gemini_api_key: str | None = None
    openai_api_key: str | None = None
    llm_temperature: str | None = None
    llm_max_tokens: str | None = None
    llm_system_prompt: str | None = None
    guardrails_enabled: str | None = None
    llm_guardrails: str | None = None
    bhat_greeting_prefix: str | None = None
    response_style: Literal["concise", "detailed", "traditional_bahi"] | None = None
    response_overrides_json: str | None = None
    default_language: LangLiteral | None = None
    voice_gender: Literal["male", "female"] | None = None
    voice_rate: str | None = None
    github_repo: str | None = None
    vercel_project: str | None = None
    under_engineer_supervision: str | None = None
    engineer_supervision_text: str | None = None
    google_maps_api_key: str | None = None


class AiChatRequest(BaseModel):
    question: str = Field(..., min_length=1)
    language: LangLiteral = "hi"
    model: str | None = None
    user_id: str = "guest"
    user_name: str = "Family Guest"
    action_type: str = "ai_chat"
    last_member_code: str | None = None
    history: list[dict[str, str]] = Field(default_factory=list)


class ShayariRequest(BaseModel):
    member_code: str
    language: LangLiteral = "hi"


class TtsRequest(BaseModel):
    text: str = Field(..., min_length=1)
    language: LangLiteral = "hi"
    voice_gender: Literal["male", "female"] = "male"
    rate: str = "+0%"


class ActivityLogRequest(BaseModel):
    user_id: str = "guest"
    user_name: str = "Family Guest"
    action_type: str
    target_member_id: str = ""
    ai_transcript: str = ""
    metadata_json: str = "{}"
    device: str = "web"


class TalkToUpdateRequest(BaseModel):
    command: str = Field(..., min_length=2)
    user_id: str = "guest"
    user_name: str = "Family Member"
    language: LangLiteral = "hi"
    is_admin: bool = False


class SuggestionRequest(BaseModel):
    submitted_by_user_id: str = "guest"
    submitted_by_name: str = "Family Member"
    parent_code: str | None = None
    suggested_name: str = Field(..., min_length=1)
    relationship: str = "Relative"
    mobile_number: str = ""
    spouse_name: str = ""
    spouse_father_name: str = ""
    spouse_mother_name: str = ""
    current_city: str = ""
    notes: str = ""


class QuizScoreRequest(BaseModel):
    user_id: str = "guest"
    user_name: str = "Family Star"
    score: int
    total_questions: int
    streak: int = 0


class NamasteRequest(BaseModel):
    from_user_id: str = "guest"
    from_name: str = "Family Member"
    to_member_code: str
    message: str = "🙏 जय जिनेन्द्र!"


class CsvImportRequest(BaseModel):
    csv_text: str = Field(..., min_length=2)
    default_parent_code: str = "CHB-01"
    user_id: str = "guest"
    user_name: str = "Family Admin"


class GitHubPushRequest(BaseModel):
    commit_message: str = "Update Chhabra Family Tree portal"
    remote_url: str | None = None
    branch: str = "main"


class VercelDeployRequest(BaseModel):
    prod: bool = True


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


FAVICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <defs>
    <linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#f59e0b"/>
      <stop offset="55%" stop-color="#ea580c"/>
      <stop offset="100%" stop-color="#2563eb"/>
    </linearGradient>
  </defs>
  <rect width="64" height="64" rx="16" fill="url(#g)"/>
  <circle cx="32" cy="32" r="27" fill="none" stroke="#fef3c7" stroke-opacity="0.45" stroke-width="2"/>
  <text x="32" y="43" text-anchor="middle" font-size="34" font-weight="800" fill="#ffffff" font-family="Noto Sans Devanagari, sans-serif">छ</text>
</svg>"""


@app.get("/favicon.svg", include_in_schema=False)
@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> Response:
    return Response(content=FAVICON_SVG, media_type="image/svg+xml")


@app.get("/", response_class=HTMLResponse)
def serve_portal() -> HTMLResponse:
    """Serve the dark-mode interactive FastAPI Family Tree Portal UI."""
    if not PORTAL_HTML_PATH.exists():
        return HTMLResponse("<h1>Chhabra Family API is running. See /docs.</h1>")
    return HTMLResponse(
        PORTAL_HTML_PATH.read_text(encoding="utf-8"),
        headers={"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache"},
    )


@app.get("/bhat", response_class=HTMLResponse)
@app.get("/bhatji", response_class=HTMLResponse)
@app.get("/avatar", response_class=HTMLResponse)
def serve_bhat_standalone() -> HTMLResponse:
    """Serve the dedicated, fully responsive standalone 3D BhatJi Avatar page."""
    if not BHAT_HTML_PATH.exists():
        return HTMLResponse("<h1>BhatJi 3D Avatar UI missing.</h1>", status_code=404)
    return HTMLResponse(
        BHAT_HTML_PATH.read_text(encoding="utf-8"),
        headers={"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache"},
    )


@app.get("/tree", response_class=HTMLResponse)
@app.get("/family-tree", response_class=HTMLResponse)
def serve_interactive_tree() -> HTMLResponse:
    """Serve the interactive collapsible family hierarchy tree viewer in a dedicated tab."""
    if not TREE_HTML_PATH.exists():
        return HTMLResponse("<h1>Tree viewer missing.</h1>", status_code=404)
    return HTMLResponse(
        TREE_HTML_PATH.read_text(encoding="utf-8"),
        headers={"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache"},
    )


@app.get("/superadmin_tree", response_class=HTMLResponse)
@app.get("/superamdin_tree", response_class=HTMLResponse)
def superadmin_tree_page() -> HTMLResponse:
    if not SUPERADMIN_TREE_HTML_PATH.exists():
        return HTMLResponse("<h1>Superadmin tree missing.</h1>", status_code=404)
    return HTMLResponse(
        SUPERADMIN_TREE_HTML_PATH.read_text(encoding="utf-8"),
        headers={"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache"},
    )


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "chhabrafamily-api",
        "database": db.check_db_health(),
    }


@app.get("/api/members")
def get_members(
    generation: int | None = Query(default=None),
    primary_branch: str | None = Query(default=None),
    search: str | None = Query(default=None),
    include_unapproved: bool = Query(default=False),
) -> dict[str, Any]:
    members = db.list_members(
        generation=generation,
        primary_branch=primary_branch,
        search=search,
        include_unapproved=include_unapproved,
    )
    return {"count": len(members), "members": members}


@app.get("/api/members/{member_code}")
def get_member(member_code: str) -> dict[str, Any]:
    member = db.get_member_by_code(member_code)
    if not member:
        raise HTTPException(status_code=404, detail=f"Member '{member_code}' not found")
    return {"member": member}


@app.get("/api/tree/recursive")
def get_recursive_tree(root_code: str | None = Query(default=None)) -> dict[str, Any]:
    rows = db.get_recursive_tree(root_code=root_code)
    return {"count": len(rows), "tree": rows}


@app.post("/api/admin/seed")
def seed_tree(payload: SeedRequest) -> dict[str, Any]:
    try:
        return db.seed_family_tree(
            overwrite_structure=payload.overwrite_structure,
            replace_all=payload.replace_all,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/admin/members/template.csv")
def download_bulk_template() -> Response:
    csv_text = db.generate_bulk_template_csv()
    return Response(
        content=csv_text.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="chhabra_bulk_template.csv"'},
    )


@app.post("/api/admin/members/bulk-upload")
async def bulk_upload_members(
    file: UploadFile = File(...),
    default_parent_code: str = Form(default="CHB-01"),
) -> dict[str, Any]:
    """Bulk upload members from a .csv or .xlsx file in Superadmin console."""
    import csv
    import io

    content = await file.read()
    fname = (file.filename or "").lower()
    rows: list[dict[str, Any]] = []

    if fname.endswith(".xlsx") or fname.endswith(".xlsm"):
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(content), data_only=True)
        ws = wb.active
        all_vals = list(ws.iter_rows(values_only=True))
        if not all_vals:
            raise HTTPException(status_code=400, detail="Excel sheet is empty.")
        headers = [str(h or "").strip() for h in all_vals[0]]
        for r in all_vals[1:]:
            if not any(v is not None and str(v).strip() for v in r):
                continue
            rows.append({headers[i]: r[i] for i in range(min(len(headers), len(r)))})
    else:
        text = content.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        rows = list(reader)

    if not rows:
        raise HTTPException(status_code=400, detail="No valid rows found in uploaded file.")
    return db.bulk_import_rows(rows, default_parent_code=default_parent_code)


@app.post("/api/auth/register")
def register_member(payload: MemberRegisterRequest) -> dict[str, Any]:
    """Public member registration; awaits Superadmin approval."""
    try:
        saved = db.register_member(payload.model_dump())
        return {
            "registered": True,
            "approval_status": saved.get("approval_status", "pending"),
            "member": saved,
            "message": "Registration submitted! Waiting for Superadmin approval.",
        }
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/admin/registrations")
def get_registrations(status: str | None = Query(default=None)) -> dict[str, Any]:
    rows = db.list_registrations(status=status)
    return {"count": len(rows), "registrations": rows}


@app.post("/api/admin/registrations/{member_code}/approve")
def approve_registration(member_code: str) -> dict[str, Any]:
    try:
        member = db.review_registration(member_code, approve=True)
        return {"approved": True, "member": member}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/admin/registrations/{member_code}/reject")
def reject_registration(member_code: str) -> dict[str, Any]:
    try:
        member = db.review_registration(member_code, approve=False)
        return {"approved": False, "member": member}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/admin/endpoints")
def list_api_endpoints() -> dict[str, Any]:
    """Expose all active API endpoints so Superadmin login can inspect and test them."""
    endpoints: list[dict[str, Any]] = []
    for route in app.routes:
        path = getattr(route, "path", "")
        methods = sorted(m for m in (getattr(route, "methods", None) or []) if m not in ("HEAD", "OPTIONS"))
        if not path or not methods:
            continue
        endpoints.append(
            {
                "path": path,
                "methods": methods,
                "name": getattr(route, "name", ""),
                "summary": (getattr(route, "summary", None) or getattr(route, "description", "") or "").strip(),
            }
        )
    endpoints.sort(key=lambda x: (x["path"], ",".join(x["methods"])))
    return {"count": len(endpoints), "endpoints": endpoints}


@app.post("/api/admin/members")
def upsert_member(payload: MemberUpsertRequest) -> dict[str, Any]:
    try:
        saved = db.upsert_member(payload.model_dump())
        return {"member": saved}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/members/import-csv")
def import_members_csv(payload: CsvImportRequest) -> dict[str, Any]:
    """Import simple 3-column 'Name, Relation, Mobile' lines into the tree."""
    import csv
    import io

    reader = csv.reader(io.StringIO(payload.csv_text.strip()))
    added: list[dict[str, Any]] = []
    skipped: list[str] = []
    parent_code = (payload.default_parent_code or "CHB-01").strip().upper()
    if not db.get_member_by_code(parent_code):
        parent_code = "CHB-01"

    for row in reader:
        cols = [c.strip() for c in row if c is not None]
        if not cols or not cols[0]:
            continue
        if cols[0].lower() in ("name", "member_name", "नाम"):
            continue
        name = cols[0]
        relation = cols[1] if len(cols) > 1 and cols[1] else "Relative"
        mobile = cols[2] if len(cols) > 2 and cols[2] else None
        try:
            saved = db.upsert_member(
                {
                    "member_name": name,
                    "relationship": relation,
                    "mobile_number": mobile,
                    "parent_code": parent_code,
                    "bio_notes": f"Imported ({relation})",
                }
            )
            added.append(saved)
        except Exception as exc:
            skipped.append(f"{name}: {exc}")

    if added:
        db.log_activity(
            user_id=payload.user_id,
            user_name=payload.user_name,
            action_type="csv_import",
            target_member_id=added[0]["member_code"],
            ai_transcript=f"Imported {len(added)} members via Name,Relation,Mobile list",
        )
    return {"imported_count": len(added), "members": added, "skipped": skipped}


@app.put("/api/admin/members/{member_code}")
def update_member_admin(member_code: str, payload: MemberUpsertRequest) -> dict[str, Any]:
    data = payload.model_dump()
    data["member_code"] = member_code
    try:
        saved = db.upsert_member(data)
        return {"member": saved}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/admin/members/{member_code}")
def remove_member(member_code: str, promote_children: bool = True) -> dict[str, Any]:
    try:
        return db.delete_member(member_code, promote_children_to_parent=promote_children)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/tree/reparent")
def reparent_member(payload: ReparentRequest) -> dict[str, Any]:
    try:
        updated = db.reparent_member(
            payload.member_code,
            payload.new_parent_code,
            display_order=payload.display_order,
        )
        return {"member": updated}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/auth/request-otp")
def auth_request_otp(payload: OtpRequest) -> dict[str, Any]:
    try:
        return db.request_otp(payload.mobile_number)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/auth/verify-otp")
def auth_verify_otp(payload: OtpVerifyRequest) -> dict[str, Any]:
    try:
        return db.verify_otp(payload.mobile_number, payload.otp_code)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


@app.post("/api/auth/admin-login")
def auth_admin_login(payload: AdminLoginRequest) -> dict[str, Any]:
    settings = db.get_settings()
    admin_mobile = "".join(c for c in settings.get("admin_mobile", "8946919241") if c.isdigit())
    entered_mobile = "".join(c for c in payload.mobile_number if c.isdigit())
    if entered_mobile != admin_mobile:
        raise HTTPException(status_code=403, detail="Unauthorized mobile number for superadmin.")
    if payload.code.strip() == settings.get("admin_pin", "8946"):
        return {"verified": True, "is_admin": True, "mobile_number": entered_mobile}
    try:
        return db.verify_otp(entered_mobile, payload.code)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


@app.put("/api/members/{member_code}/profile")
def update_profile(member_code: str, payload: ProfileUpdateRequest) -> dict[str, Any]:
    try:
        updated = db.update_member_profile(
            member_code,
            payload.model_dump(exclude_none=True),
        )
        return {"member": updated}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/members/{member_code}/manage-relationship")
def manage_relationship(member_code: str, payload: ManageRelationshipRequest) -> dict[str, Any]:
    try:
        return services.manage_relationship_prompt(
            member_code=member_code,
            prompt_text=payload.prompt,
            language=payload.language,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/members/{member_code}/profile-pic")
def upload_profile_pic(member_code: str, payload: PhotoUploadRequest) -> dict[str, Any]:
    try:
        updated = db.update_member_photo(member_code, payload.profile_pic_url)
        return {"member": updated}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/admin/settings")
def get_admin_settings() -> dict[str, str]:
    return db.get_settings()


@app.put("/api/admin/settings")
def put_admin_settings(payload: SettingsUpdateRequest) -> dict[str, str]:
    return db.update_settings(payload.model_dump(exclude_none=True))


@app.get("/api/ollama/models")
def get_ollama_models(base_url: str | None = Query(default=None)) -> dict[str, Any]:
    models = services.list_ollama_models(base_url=base_url)
    return {"models": models}


@app.get("/api/admin/responses")
def get_admin_ai_responses(limit: int = Query(default=30, le=100)) -> dict[str, Any]:
    items = db.list_ai_responses(limit=limit)
    return {"count": len(items), "responses": items}


@app.get("/api/mcp/tools")
def list_mcp_tools() -> dict[str, Any]:
    return {"server": "chhabrafamily-lineage", "tools": services.MCP_TOOL_REGISTRY}


@app.post("/api/mcp/call")
def call_mcp_tool(payload: dict[str, Any]) -> dict[str, Any]:
    tool_name = str(payload.get("name") or payload.get("tool") or "").strip()
    args = payload.get("arguments") or payload.get("args") or {}
    if not tool_name:
        raise HTTPException(status_code=400, detail="Tool name is required.")
    try:
        return {"name": tool_name, "result": services.dispatch_mcp_tool(tool_name, args)}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/mcp")
def mcp_json_rpc(payload: dict[str, Any]) -> dict[str, Any]:
    """Lightweight MCP JSON-RPC 2.0 endpoint over HTTP (initialize, tools/list, tools/call)."""
    req_id = payload.get("id")
    method = str(payload.get("method") or "")
    params = payload.get("params") or {}
    if method == "initialize":
        result: Any = {
            "protocolVersion": "2024-11-05",
            "serverInfo": {"name": "chhabrafamily-lineage", "version": "1.0.0"},
            "capabilities": {"tools": {}},
        }
    elif method == "tools/list":
        result = {
            "tools": [
                {
                    "name": t["name"],
                    "description": t["description"],
                    "inputSchema": {
                        "type": "object",
                        "properties": {p: {"type": "string"} for p in t["parameters"]},
                    },
                }
                for t in services.MCP_TOOL_REGISTRY
            ]
        }
    elif method == "tools/call":
        tname = str(params.get("name") or "")
        targs = params.get("arguments") or {}
        try:
            out = services.dispatch_mcp_tool(tname, targs)
        except ValueError as exc:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": str(exc)}}
        import json as _json
        result = {"content": [{"type": "text", "text": _json.dumps(out, ensure_ascii=False, default=str)}], "structuredContent": out}
    else:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unsupported method: {method}"}}
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


@app.post("/api/admin/llm/test")
def test_admin_llm(payload: AiChatRequest) -> dict[str, Any]:
    return services.ask_bhat_assistant(
        question=payload.question,
        language=payload.language,
        model_override=payload.model,
        user_id="ADMIN",
        user_name="Superadmin",
        action_type="ai_chat",
    )


@app.post("/api/ai/chat")
def ai_chat(payload: AiChatRequest) -> dict[str, Any]:
    return services.ask_ollama_family_assistant(
        question=payload.question,
        language=payload.language,
        model_override=payload.model,
        user_id=payload.user_id,
        user_name=payload.user_name,
        action_type=payload.action_type,
    )


@app.post("/api/ai/bhat")
def ai_bhat(payload: AiChatRequest) -> dict[str, Any]:
    return services.ask_bhat_assistant(
        question=payload.question,
        language=payload.language,
        model_override=payload.model,
        user_id=payload.user_id,
        user_name=payload.user_name,
        action_type=payload.action_type or "ai_voice",
        last_member_code=payload.last_member_code,
        history=payload.history,
    )


@app.post("/api/ai/bhat/stream")
def ai_bhat_stream(payload: AiChatRequest) -> StreamingResponse:
    return StreamingResponse(
        services.ask_bhat_assistant_stream(
            question=payload.question,
            language=payload.language,
            model_override=payload.model,
            user_id=payload.user_id,
            user_name=payload.user_name,
            action_type=payload.action_type or "ai_voice",
            last_member_code=payload.last_member_code,
            history=payload.history,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/ai/sutradhar")
def ai_sutradhar(payload: AiChatRequest) -> dict[str, Any]:
    return services.ask_bhat_assistant(
        question=payload.question,
        language=payload.language,
        model_override=payload.model,
        user_id=payload.user_id,
        user_name=payload.user_name,
        action_type="ai_voice",
    )


@app.post("/api/ai/talk-to-update")
def ai_talk_to_update(payload: TalkToUpdateRequest) -> dict[str, Any]:
    return services.talk_to_update_receptionist(
        command=payload.command,
        user_id=payload.user_id,
        user_name=payload.user_name,
        language=payload.language,
        is_admin=payload.is_admin,
    )


@app.get("/api/ai/context/{user_id}")
def ai_user_context(
    user_id: str,
    language: LangLiteral = Query(default="hi"),
) -> dict[str, Any]:
    return db.get_user_memory_context(user_id=user_id, language="hi" if language in ("raj", "mwr") else language)


@app.post("/api/activity")
def post_activity(payload: ActivityLogRequest) -> dict[str, Any]:
    return {"activity": db.log_activity(**payload.model_dump())}


@app.get("/api/activity")
def get_activity(
    user_id: str | None = Query(default=None),
    limit: int = Query(default=40, le=200),
) -> dict[str, Any]:
    items = db.list_activity(user_id=user_id, limit=limit)
    return {"count": len(items), "activities": items}


@app.get("/api/analytics/popularity")
def get_popularity(days: int = Query(default=7)) -> dict[str, Any]:
    return {"popularity": db.get_popularity_map(days=days)}


@app.get("/api/analytics/breakdown")
def get_analytics_breakdown() -> dict[str, Any]:
    return db.get_lineage_analytics()


@app.get("/api/tree/relation-path")
def get_relation_path(
    from_code: str = Query(...),
    to_code: str = Query(...),
    language: LangLiteral = Query(default="hi"),
) -> dict[str, Any]:
    try:
        return db.compute_relation_path(from_code=from_code, to_code=to_code, language=language)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/quiz/questions")
def quiz_questions(
    count: int = Query(default=5, ge=1, le=15),
    language: LangLiteral = Query(default="hi"),
) -> dict[str, Any]:
    return {"questions": services.generate_rishta_quiz(count=count, language=language)}


@app.post("/api/quiz/score")
def quiz_score(payload: QuizScoreRequest) -> dict[str, Any]:
    saved = db.save_quiz_score(**payload.model_dump())
    db.log_activity(
        user_id=payload.user_id,
        user_name=payload.user_name,
        action_type="quiz_answer",
        ai_transcript=f"Scored {payload.score}/{payload.total_questions} (streak {payload.streak})",
    )
    return {"saved": saved}


@app.get("/api/quiz/leaderboard")
def quiz_leaderboard(limit: int = Query(default=10, le=50)) -> dict[str, Any]:
    return {"leaderboard": db.get_quiz_leaderboard(limit=limit)}


@app.post("/api/suggestions")
def post_suggestion(payload: SuggestionRequest) -> dict[str, Any]:
    row = db.create_suggestion(payload.model_dump())
    db.log_activity(
        user_id=payload.submitted_by_user_id,
        user_name=payload.submitted_by_name,
        action_type="suggest_relative",
        target_member_id=payload.parent_code or "",
        ai_transcript=f"Suggested {payload.suggested_name} ({payload.relationship})",
    )
    return {"suggestion": row}


@app.get("/api/suggestions")
def get_suggestions(status: str | None = Query(default=None)) -> dict[str, Any]:
    rows = db.list_suggestions(status=status)
    return {"count": len(rows), "suggestions": rows}


@app.post("/api/suggestions/{suggestion_id}/approve")
def approve_suggestion(suggestion_id: int) -> dict[str, Any]:
    try:
        return db.review_suggestion(suggestion_id, approve=True)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/suggestions/{suggestion_id}/reject")
def reject_suggestion(suggestion_id: int) -> dict[str, Any]:
    try:
        return db.review_suggestion(suggestion_id, approve=False)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/namaste")
def post_namaste(payload: NamasteRequest) -> dict[str, Any]:
    try:
        nudge = db.send_namaste_nudge(**payload.model_dump())
        db.log_activity(
            user_id=payload.from_user_id,
            user_name=payload.from_name,
            action_type="namaste_nudge",
            target_member_id=payload.to_member_code,
            ai_transcript=payload.message,
        )
        return {"nudge": nudge}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/namaste")
def get_namaste(limit: int = Query(default=15, le=50)) -> dict[str, Any]:
    return {"nudges": db.list_namaste_nudges(limit=limit)}


@app.post("/api/ai/shayari")
def ai_shayari(payload: ShayariRequest) -> dict[str, Any]:
    try:
        return services.generate_member_shayari_and_title(
            member_code=payload.member_code,
            language=payload.language,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/ai/birthday-wish")
def ai_birthday_wish(payload: ShayariRequest) -> dict[str, Any]:
    try:
        return services.generate_birthday_wish(
            member_code=payload.member_code,
            language=payload.language,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/tts")
async def tts_audio(payload: TtsRequest) -> Response:
    try:
        audio, media_type = await services.synthesize_indian_speech(
            text=payload.text,
            language=payload.language,
            voice_gender=payload.voice_gender,
            rate=payload.rate,
        )
        return Response(content=audio, media_type=media_type)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@app.get("/api/deploy/status")
def deploy_status() -> dict[str, Any]:
    return services.get_deploy_status()


@app.post("/api/deploy/github")
def deploy_github(payload: GitHubPushRequest) -> dict[str, Any]:
    return services.push_to_github(
        commit_message=payload.commit_message,
        remote_url=payload.remote_url,
        branch=payload.branch,
    )


@app.post("/api/deploy/vercel")
def deploy_vercel(payload: VercelDeployRequest) -> dict[str, Any]:
    return services.deploy_to_vercel(prod=payload.prod)


@app.get("/api/export/excel")
def export_excel() -> Response:
    """Download all family members in the Excel Matrix + Directory .xlsx format."""
    xlsx_bytes = services.export_family_excel_bytes()
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="chhabra_family_excel.xlsx"'},
    )


if __name__ == "__main__":
    uvicorn.run(
        "api:app",
        host=os.getenv("API_HOST", "0.0.0.0"),
        port=int(os.getenv("API_PORT", "7006")),
        reload=True,
    )

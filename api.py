"""FastAPI REST API & Interactive Portal for the Chhabra Family Tree."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

import db
import services

load_dotenv()

PORTAL_HTML_PATH = Path(__file__).resolve().parent / "templates" / "portal.html"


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


# ---------------------------------------------------------------------------
# Pydantic Models
# ---------------------------------------------------------------------------


class SeedRequest(BaseModel):
    overwrite_structure: bool = False


class MemberUpsertRequest(BaseModel):
    member_code: str | None = Field(default=None, max_length=20)
    member_name: str = Field(..., min_length=1, max_length=150)
    generation: int | None = None
    generation_title: str | None = None
    father_name: str | None = None
    parent_code: str | None = None
    primary_branch: str | None = None
    sub_branch: str | None = None
    offspring_count: int = 0
    ancestral_origin: str = "खण्डेला (सीकर, राजस्थान)"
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
    spouse_father_name: str = ""
    spouse_mother_name: str = ""
    spouse_origin: str = ""
    marriage_date: str = ""
    display_order: int = 0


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
    email: str | None = None
    current_city: str | None = None
    current_address: str | None = None
    occupation: str | None = None
    date_of_birth: str | None = None
    bio_notes: str | None = None
    relationship: str | None = None
    mother_name: str | None = None
    spouse_name: str | None = None
    spouse_father_name: str | None = None
    spouse_mother_name: str | None = None
    spouse_origin: str | None = None
    marriage_date: str | None = None


class SettingsUpdateRequest(BaseModel):
    admin_mobile: str | None = None
    admin_pin: str | None = None
    ollama_base_url: str | None = None
    ollama_model: str | None = None
    default_language: Literal["en", "hi"] | None = None
    voice_gender: Literal["male", "female"] | None = None
    voice_rate: str | None = None
    github_repo: str | None = None
    vercel_project: str | None = None


class AiChatRequest(BaseModel):
    question: str = Field(..., min_length=1)
    language: Literal["en", "hi"] = "en"
    model: str | None = None


class ShayariRequest(BaseModel):
    member_code: str
    language: Literal["en", "hi"] = "hi"


class TtsRequest(BaseModel):
    text: str = Field(..., min_length=1)
    language: Literal["en", "hi"] = "en"
    voice_gender: Literal["male", "female"] = "female"
    rate: str = "+0%"


class GitHubPushRequest(BaseModel):
    commit_message: str = "Update Chhabra Family Tree portal"
    remote_url: str | None = None
    branch: str = "main"


class VercelDeployRequest(BaseModel):
    prod: bool = True


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------


@app.get("/", response_class=HTMLResponse)
def serve_portal() -> HTMLResponse:
    """Serve the dark-mode interactive FastAPI Family Tree Portal UI."""
    if not PORTAL_HTML_PATH.exists():
        return HTMLResponse("<h1>Chhabra Family API is running. See /docs.</h1>")
    return HTMLResponse(PORTAL_HTML_PATH.read_text(encoding="utf-8"))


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
) -> dict[str, Any]:
    members = db.list_members(
        generation=generation,
        primary_branch=primary_branch,
        search=search,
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
        return db.seed_family_tree(overwrite_structure=payload.overwrite_structure)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/admin/members")
def upsert_member(payload: MemberUpsertRequest) -> dict[str, Any]:
    try:
        saved = db.upsert_member(payload.model_dump())
        return {"member": saved}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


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


@app.post("/api/ai/chat")
def ai_chat(payload: AiChatRequest) -> dict[str, Any]:
    return services.ask_ollama_family_assistant(
        question=payload.question,
        language=payload.language,
        model_override=payload.model,
    )


@app.post("/api/ai/shayari")
def ai_shayari(payload: ShayariRequest) -> dict[str, Any]:
    try:
        return services.generate_member_shayari_and_title(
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


if __name__ == "__main__":
    uvicorn.run(
        "api:app",
        host=os.getenv("API_HOST", "0.0.0.0"),
        port=int(os.getenv("API_PORT", "7006")),
        reload=True,
    )

"""Service integrations: Ollama bilingual AI (Hindi/English), Indian TTS voices, and Git/Vercel helpers."""

from __future__ import annotations

import asyncio
import io
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import edge_tts
import httpx
from gtts import gTTS

import db

PROJECT_ROOT = Path(__file__).resolve().parent

# Indian neural voices (Hindi & Indian English, Male & Female)
INDIAN_VOICES = {
    ("en", "female"): "en-IN-NeerjaNeural",
    ("en", "male"): "en-IN-PrabhatNeural",
    ("hi", "female"): "hi-IN-SwaraNeural",
    ("hi", "male"): "hi-IN-MadhurNeural",
}


def resolve_indian_voice(language: str, voice_gender: str) -> str:
    """Return the Microsoft Edge neural Indian voice ID for language ('en'|'hi') and gender."""
    lang = "hi" if language == "hi" else "en"
    gender = "male" if voice_gender == "male" else "female"
    return INDIAN_VOICES[(lang, gender)]


def _gtts_indian_bytes(text: str, language: str) -> bytes:
    """Generate Indian-accented MP3 audio via gTTS (co.in for English, hi for Hindi)."""
    lang = "hi" if language == "hi" else "en"
    tld = "co.in"
    tts = gTTS(text=text, lang=lang, tld=tld)
    buf = io.BytesIO()
    tts.write_to_fp(buf)
    return buf.getvalue()


def _windows_sapi_wav_bytes(text: str, voice_gender: str) -> bytes:
    """Offline Windows SAPI WAV fallback when internet TTS endpoints are unavailable."""
    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
        wav_path = tmp.name
    try:
        escaped_text = text.replace("'", "''")
        escaped_path = wav_path.replace("'", "''")
        gender_hint = "Male" if voice_gender == "male" else "Female"
        ps_script = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            f"try {{ $s.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::{gender_hint}) }} catch {{}}; "
            f"$s.SetOutputToWaveFile('{escaped_path}'); "
            f"$s.Speak('{escaped_text}'); "
            "$s.Dispose();"
        )
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_script],
            check=True,
            capture_output=True,
            timeout=15,
        )
        return Path(wav_path).read_bytes()
    finally:
        if os.path.exists(wav_path):
            os.remove(wav_path)


async def synthesize_indian_speech(
    text: str,
    language: str = "en",
    voice_gender: str = "female",
    rate: str = "+0%",
) -> tuple[bytes, str]:
    """Generate audio in an Indian Male/Female voice with multi-tier fallback.

    Returns (audio_bytes, media_type).
    """
    clean_text = (text or "").strip()
    if not clean_text:
        raise ValueError("Text is required for speech synthesis.")

    voice = resolve_indian_voice(language, voice_gender)

    # Tier 1: edge-tts neural Indian Male/Female voices (6s timeout)
    try:
        async def _edge_stream() -> bytes:
            communicate = edge_tts.Communicate(clean_text, voice=voice, rate=rate)
            buffer = io.BytesIO()
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    buffer.write(chunk["data"])
            return buffer.getvalue()

        audio_bytes = await asyncio.wait_for(_edge_stream(), timeout=6.0)
        if audio_bytes:
            return audio_bytes, "audio/mpeg"
    except Exception:
        pass

    # Tier 2: gTTS Indian accent (tld='co.in' / lang='hi')
    try:
        gtts_bytes = await asyncio.to_thread(_gtts_indian_bytes, clean_text, language)
        if gtts_bytes:
            return gtts_bytes, "audio/mpeg"
    except Exception:
        pass

    # Tier 3: Offline Windows SAPI WAV fallback
    wav_bytes = await asyncio.to_thread(_windows_sapi_wav_bytes, clean_text, voice_gender)
    return wav_bytes, "audio/wav"


def list_ollama_models(base_url: str | None = None) -> list[str]:
    """Query Ollama /api/tags for available local/cloud models."""
    settings = db.get_settings()
    url = (base_url or settings.get("ollama_base_url") or "http://localhost:11434").rstrip("/")
    try:
        resp = httpx.get(f"{url}/api/tags", timeout=5.0)
        resp.raise_for_status()
        models = [m["name"] for m in resp.json().get("models", []) if m.get("name")]
        return models
    except Exception:
        return []


def _build_family_context(members: list[dict[str, Any]]) -> str:
    """Build a compact factual context block of all family members from PostgreSQL."""
    lines = []
    for m in members:
        spouse_part = ""
        if m.get("spouse_name"):
            spouse_part = f" | Spouse: {m['spouse_name']}"
            if m.get("spouse_father_name"):
                spouse_part += f" (D/o {m['spouse_father_name']}"
                if m.get("spouse_mother_name"):
                    spouse_part += f" & {m['spouse_mother_name']}"
                spouse_part += ")"
        city_part = f" | City: {m['current_city']}" if m.get("current_city") else ""
        occ_part = f" | Occupation: {m['occupation']}" if m.get("occupation") else ""
        lines.append(
            f"{m['member_code']} | {m['member_name']} | Gen {m['generation']} ({m['generation_title']}) | "
            f"Father: {m['father_name']} (Parent: {m['parent_code']}) | Branch: {m['primary_branch']} / {m['sub_branch']} | "
            f"Mobile: {m.get('mobile_number') or 'N/A'} | Path: {m['lineage_path']}{spouse_part}{city_part}{occ_part}"
        )
    return "\n".join(lines)


def _deterministic_fallback_answer(
    question: str,
    language: str,
    members: list[dict[str, Any]],
) -> str:
    """Provide an accurate PostgreSQL-backed answer if Ollama is unreachable."""
    q = question.lower().strip()
    matches = [
        m
        for m in members
        if m["member_code"].lower() in q
        or m["member_name"].lower().replace(" ji", "") in q
        or (m.get("spouse_name") and m["spouse_name"].lower() in q)
    ]
    if matches:
        m = matches[0]
        if language == "hi":
            spouse_txt = f" जीवनसाथी: {m['spouse_name']}।" if m.get("spouse_name") else ""
            return (
                f"{m['member_name']} ({m['member_code']}) छाबड़ा परिवार की {m['generation_title']} में हैं। "
                f"इनके पिता {m['father_name']} हैं और शाखा {m['primary_branch']} है। "
                f"वंश क्रम: {m['lineage_path']}।{spouse_txt}"
            )
        spouse_txt = f" Spouse: {m['spouse_name']}." if m.get("spouse_name") else ""
        return (
            f"{m['member_name']} ({m['member_code']}) belongs to {m['generation_title']} in {m['primary_branch']}. "
            f"Father: {m['father_name']}. Lineage path: {m['lineage_path']}.{spouse_txt}"
        )

    if language == "hi":
        return (
            f"छाबड़ा परिवार वृक्ष में वर्तमान में {len(members)} सदस्य पंजीकृत हैं, "
            f"जिसके मूल पुरुष सुगन मल जी (CHB-01, खण्डेला, सीकर, राजस्थान) हैं। "
            f"कृपया किसी सदस्य का नाम या कोड (जैसे CHB-21) पूछें।"
        )
    return (
        f"The Chhabra family tree currently has {len(members)} members rooted at "
        f"Sugan Mal Ji (CHB-01) from Khandela (Sikar, Rajasthan). "
        f"Ask about any member name, code (e.g. CHB-21), branch, or lineage."
    )


def ask_ollama_family_assistant(
    question: str,
    language: str = "en",
    model_override: str | None = None,
) -> dict[str, Any]:
    """Answer a family tree question using Ollama strictly in Hindi or English."""
    lang = "hi" if language == "hi" else "en"
    settings = db.get_settings()
    base_url = (settings.get("ollama_base_url") or "http://localhost:11434").rstrip("/")
    model = (model_override or settings.get("ollama_model") or "llama3.1:latest").strip()
    members = db.list_members()
    context = _build_family_context(members)

    if lang == "hi":
        lang_instruction = (
            "आप छाबड़ा परिवार के आधिकारिक डिजिटल सहायक हैं। "
            "केवल शुद्ध और सरल हिंदी (देवनागरी लिपि) में उत्तर दें। "
            "किसी अन्य भाषा का उपयोग न करें। नीचे दिए गए डेटाबेस तथ्यों के आधार पर सटीक, संक्षिप्त और सम्मानजनक उत्तर दें।"
        )
    else:
        lang_instruction = (
            "You are the official Chhabra Family Tree AI assistant. "
            "Respond ONLY in clear, polite English. Do not use any other language except proper nouns from the records. "
            "Answer accurately and concisely based strictly on the family database below."
        )

    system_prompt = (
        f"{lang_instruction}\n\n"
        f"CHHABRA FAMILY DATABASE ({len(members)} members):\n"
        f"{context}"
    )

    try:
        resp = httpx.post(
            f"{base_url}/api/chat",
            json={
                "model": model,
                "stream": False,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": question.strip()},
                ],
            },
            timeout=45.0,
        )
        resp.raise_for_status()
        payload = resp.json()
        answer = (payload.get("message") or {}).get("content", "").strip()
        if not answer:
            answer = _deterministic_fallback_answer(question, lang, members)
        return {
            "answer": answer,
            "language": lang,
            "model": model,
            "source": "ollama",
        }
    except Exception as exc:
        return {
            "answer": _deterministic_fallback_answer(question, lang, members),
            "language": lang,
            "model": model,
            "source": "database_fallback",
            "ollama_error": str(exc),
        }


def generate_member_shayari_and_title(
    member_code: str,
    language: str = "hi",
) -> dict[str, Any]:
    """Generate a personalized Hindi/English Shayari & Cool Title for WhatsApp Status."""
    member = db.get_member_by_code(member_code)
    if not member:
        raise ValueError(f"Member '{member_code}' not found.")

    lang = "hi" if language == "hi" else "en"
    name = member["member_name"]
    gen = int(member.get("generation", 0))
    rel = member.get("relationship") or "Family Star"
    father = member.get("father_name") or "Chhabra Elders"
    spouse = member.get("spouse_name") or ""
    city = member.get("current_city") or "खण्डेला (सीकर)"

    settings = db.get_settings()
    base_url = (settings.get("ollama_base_url") or "http://localhost:11434").rstrip("/")
    model = (settings.get("ollama_model") or "llama3.1:latest").strip()

    if lang == "hi":
        prompt = (
            f"छाबड़ा परिवार के सदस्य '{name}' (पीढ़ी {gen}, पिता: {father}, रिश्ता: {rel}, "
            f"शहर: {city}{', जीवनसाथी: ' + spouse if spouse else ''}) के लिए:\n"
            f"1) एक मज़ेदार व प्यारी हिंदी उपाधि (जैसे 'परिवार के सबसे स्टाइलिश...' या 'छाबड़ा वंश के गौरव...')\n"
            f"2) 2 से 4 पंक्तियों की सुंदर, दिल को छूने वाली हिंदी शायरी (देवनागरी में)।\n"
            f"केवल JSON में उत्तर दें: {{\"title\": \"...\", \"shayari\": \"...\"}}"
        )
    else:
        prompt = (
            f"Create for Chhabra family member '{name}' (Gen {gen}, Father: {father}, Relationship: {rel}, City: {city}):\n"
            f"1) A cool affectionate family title\n"
            f"2) A warm 2-4 line poetic verse/shayari in English.\n"
            f"Return ONLY JSON: {{\"title\": \"...\", \"shayari\": \"...\"}}"
        )

    try:
        resp = httpx.post(
            f"{base_url}/api/chat",
            json={
                "model": model,
                "stream": False,
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=12.0,
        )
        resp.raise_for_status()
        raw = ((resp.json().get("message") or {}).get("content") or "").strip()
        import json as _json
        start = raw.find("{")
        end = raw.rfind("}")
        if start != -1 and end > start:
            parsed = _json.loads(raw[start : end + 1])
            if parsed.get("title") and parsed.get("shayari"):
                return {
                    "member_code": member["member_code"],
                    "member_name": name,
                    "title": parsed["title"],
                    "shayari": parsed["shayari"],
                    "language": lang,
                    "source": "ollama",
                }
    except Exception:
        pass

    # Rich curated fallback so Vercel cloud works instantly
    if lang == "hi":
        if gen == 0:
            title = "👑 छाबड़ा वंश के आदि गौरव व वटवृक्ष"
            shayari = (
                f"खण्डेला की मिट्टी से निकली जो पावन धारा,\n"
                f"{name} के आशीष से रोशन है छाबड़ा परिवार सारा।\n"
                f"जड़ों में संस्कार, शाखाओं में प्यार अपार,\n"
                f"पीढ़ियों तक गूंजेगा इनका यश और सत्कार!"
            )
        elif gen <= 2:
            title = "🌟 परिवार के अनमोल मार्गदर्शक स्तंभ"
            shayari = (
                f"{father} की परंपरा को आगे बढ़ाया है,\n"
                f"{name} ने हर रिश्ते को दिल से निभाया है।\n"
                f"मुस्कान इनकी घर की सबसे बड़ी दौलत है,\n"
                f"इनके साए में ही सारा परिवार मुस्कुराया है!"
            )
        elif gen == 3:
            title = "✨ परिवार के सबसे कूल व दिलदार सितारे"
            shayari = (
                f"संस्कार और स्टाइल का अद्भुत संगम हैं {name},\n"
                f"हर महफ़िल की रौनक और सबके हमदम हैं {name}।\n"
                f"{spouse + ' संग जीवन की बगिया महके सदा, ' if spouse else ''}"
                f"छाबड़ा परिवार के गौरवशाली कदम हैं {name}!"
            )
        else:
            title = "🚀 नई पीढ़ी के सुपरस्टार व डिजिटल रत्न"
            shayari = (
                f"{father} का मान और पुरखों का अभिमान हैं {name},\n"
                f"छाबड़ा कुल के भविष्य की सबसे चमकती पहचान हैं {name}।\n"
                f"ख्वाब बड़े, दिल सच्चा और हौसलों की उड़ान है,\n"
                f"{city} से खण्डेला तक इनकी अपनी अलग ही शान है!"
            )
    else:
        if gen == 0:
            title = "👑 Eternal Patriarch & Golden Root of Chhabra Lineage"
            shayari = (
                f"From the sacred soil of Khandela rose a timeless flame,\n"
                f"{name} blessed every branch that carries the Chhabra name.\n"
                f"Deep in heritage, radiant across generations untold,\n"
                f"Your legacy shines forever in memories of gold."
            )
        elif gen <= 2:
            title = "🌟 Pillar of Grace & Family Wisdom"
            shayari = (
                f"Carrying forward the grace of {father},\n"
                f"{name} binds our family closer together.\n"
                f"With warmth in heart and wisdom in stride,\n"
                f"You remain the Chhabra family's shining pride."
            )
        else:
            title = "✨ The Most Stylish & Beloved Family Star"
            shayari = (
                f"Rooted in Khandela values, soaring toward the skies,\n"
                f"{name} brings joy wherever our family ties.\n"
                f"With {father}'s blessings and laughter bright and true,\n"
                f"Every Chhabra gathering sparkles because of you!"
            )

    return {
        "member_code": member["member_code"],
        "member_name": name,
        "title": title,
        "shayari": shayari,
        "language": lang,
        "source": "curated",
    }


def _run_cli(args: list[str], timeout: int = 20) -> dict[str, Any]:
    try:
        proc = subprocess.run(
            args,
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout": proc.stdout.strip(),
            "stderr": proc.stderr.strip(),
        }
    except Exception as exc:
        return {"ok": False, "returncode": -1, "stdout": "", "stderr": str(exc)}


def get_deploy_status() -> dict[str, Any]:
    """Inspect local Git and Vercel CLI readiness."""
    git_ver = _run_cli(["git", "--version"], timeout=5)
    is_repo = (PROJECT_ROOT / ".git").exists()
    branch = _run_cli(["git", "branch", "--show-current"], timeout=5) if is_repo else {"stdout": ""}
    remote = _run_cli(["git", "remote", "-v"], timeout=5) if is_repo else {"stdout": ""}
    status = _run_cli(["git", "status", "--short"], timeout=5) if is_repo else {"stdout": ""}
    vercel_ver = _run_cli(["vercel", "--version"], timeout=5)
    settings = db.get_settings()
    return {
        "git_installed": git_ver["ok"],
        "is_git_repo": is_repo,
        "git_branch": branch.get("stdout", ""),
        "git_remote": remote.get("stdout", ""),
        "git_status": status.get("stdout", ""),
        "vercel_installed": vercel_ver["ok"],
        "vercel_version": vercel_ver.get("stdout", ""),
        "github_repo_setting": settings.get("github_repo", ""),
        "vercel_project_setting": settings.get("vercel_project", ""),
    }


def push_to_github(
    commit_message: str = "Update Chhabra Family Tree portal",
    remote_url: str | None = None,
    branch: str = "main",
) -> dict[str, Any]:
    """Initialize git if needed, commit changes, and push to configured GitHub remote."""
    logs: list[str] = []
    if not (PROJECT_ROOT / ".git").exists():
        init_res = _run_cli(["git", "init", "-b", branch])
        logs.append(f"git init: {init_res['stdout'] or init_res['stderr']}")
        if not init_res["ok"]:
            return {"ok": False, "logs": logs}

    if remote_url and remote_url.strip():
        clean_remote = remote_url.strip()
        existing = _run_cli(["git", "remote", "get-url", "origin"])
        if existing["ok"]:
            _run_cli(["git", "remote", "set-url", "origin", clean_remote])
        else:
            _run_cli(["git", "remote", "add", "origin", clean_remote])
        db.update_settings({"github_repo": clean_remote})
        logs.append(f"Remote origin set to {clean_remote}")

    add_res = _run_cli(["git", "add", "-A"])
    logs.append(f"git add: {'ok' if add_res['ok'] else add_res['stderr']}")

    commit_res = _run_cli(["git", "commit", "-m", commit_message])
    logs.append(f"git commit: {commit_res['stdout'] or commit_res['stderr']}")

    has_remote = _run_cli(["git", "remote", "get-url", "origin"])
    if not has_remote["ok"]:
        return {
            "ok": False,
            "logs": logs + ["No GitHub remote URL configured. Enter your GitHub repo URL and try again."],
        }

    push_res = _run_cli(["git", "push", "-u", "origin", branch], timeout=45)
    logs.append(f"git push: {push_res['stdout'] or push_res['stderr']}")
    return {"ok": push_res["ok"], "logs": logs}


def deploy_to_vercel(prod: bool = True) -> dict[str, Any]:
    """Run Vercel CLI deployment."""
    args = ["vercel", "--yes"]
    if prod:
        args.append("--prod")
    res = _run_cli(args, timeout=90)
    return {
        "ok": res["ok"],
        "stdout": res["stdout"],
        "stderr": res["stderr"],
    }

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


def _has_devanagari(text: str) -> bool:
    return any("\u0900" <= ch <= "\u097f" for ch in text)


def resolve_indian_voice(language: str, voice_gender: str, text: str = "") -> str:
    """Return Microsoft Edge neural Indian voice ID for 'en'|'hi'|'hinglish' and gender."""
    if language == "hi" or (language == "hinglish" and _has_devanagari(text)):
        lang = "hi"
    else:
        lang = "en"
    gender = "male" if voice_gender == "male" else "female"
    return INDIAN_VOICES[(lang, gender)]


def _gtts_indian_bytes(text: str, language: str) -> bytes:
    """Generate Indian-accented MP3 audio via gTTS (co.in for English/Hinglish, hi for Hindi)."""
    lang = "hi" if (language == "hi" or _has_devanagari(text)) else "en"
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

    voice = resolve_indian_voice(language, voice_gender, clean_text)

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


def _detect_mentioned_members(text: str, members: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Find all family members mentioned in a query or answer, ordered by appearance."""
    q = (text or "").lower()
    hits: list[tuple[int, dict[str, Any]]] = []
    seen: set[str] = set()
    for m in members:
        code = m["member_code"].lower()
        short = m["member_name"].lower().replace(" ji", "").strip()
        pos = -1
        if code in q:
            pos = q.find(code)
        elif short and short in q:
            pos = q.find(short)
        if pos != -1 and m["member_code"] not in seen:
            seen.add(m["member_code"])
            hits.append((pos, m))
    hits.sort(key=lambda x: x[0])
    return [m for _, m in hits]


def _detect_focus_member(text: str, members: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Find the best matching family member mentioned in a query or answer."""
    matches = _detect_mentioned_members(text, members)
    return matches[0] if matches else None


def _deterministic_fallback_answer(
    question: str,
    language: str,
    members: list[dict[str, Any]],
    mem_ctx: dict[str, Any] | None = None,
) -> tuple[str, list[str]]:
    """Provide a smart, conversational, database-backed answer in Hindi, English, or Hinglish."""
    q = (question or "").lower().strip()
    mentioned = _detect_mentioned_members(question, members)
    highlight_path: list[str] = []

    # 1) Relationship question between two members
    if len(mentioned) >= 2 and any(k in q for k in ("rishta", "relation", "related", "connect", "path", "kadi", "लगते", "रिश्ता")):
        a, b = mentioned[0], mentioned[1]
        try:
            rel = db.compute_relation_path(a["member_code"], b["member_code"], language=language)
            highlight_path = rel.get("path_codes", [])
            return rel["summary"], highlight_path
        except Exception:
            pass

    # 2) Single member lookup (mobile, spouse, father, branch, city)
    if mentioned:
        m = mentioned[0]
        mob = m.get("mobile_number") or "Not saved"
        wants_phone = any(k in q for k in ("number", "mobile", "phone", "call", "whatsapp", "नंबर", "मोबाइल", "कॉल"))
        spouse_info = f" (Spouse: {m['spouse_name']})" if m.get("spouse_name") else ""
        if wants_phone:
            if language == "hi":
                return f"{m['member_name']} ({m['member_code']}) का मोबाइल नंबर {mob} है। आप नीचे दिए बटन से सीधे कॉल या WhatsApp कर सकते हैं।", [m["member_code"]]
            if language == "hinglish":
                return f"{m['member_name']} ({m['member_code']}) ka mobile number {mob} hai! Aap directly Call ya WhatsApp kar sakte hain.", [m["member_code"]]
            return f"{m['member_name']}'s ({m['member_code']}) mobile number is {mob}. You can call or message them directly from their card.", [m["member_code"]]

        if language == "hi":
            spouse_txt = f" जीवनसाथी: {m['spouse_name']}।" if m.get("spouse_name") else ""
            return (
                f"{m['member_name']} ({m['member_code']}) छाबड़ा परिवार की {m['generation_title']} में हैं। "
                f"इनके पिता {m['father_name']} हैं, शाखा {m['primary_branch']} है और मोबाइल नंबर {mob} है। "
                f"वंश क्रम: {m['lineage_path']}।{spouse_txt}"
            ), [m["member_code"]]
        if language == "hinglish":
            return (
                f"{m['member_name']} ({m['member_code']}) Chhabra family ki {m['generation_title']} se hain! "
                f"Inke pitaji {m['father_name']} hain, branch {m['primary_branch']} hai aur mobile {mob} hai. "
                f"Lineage: {m['lineage_path']}{spouse_info}."
            ), [m["member_code"]]
        return (
            f"{m['member_name']} ({m['member_code']}) belongs to {m['generation_title']} in {m['primary_branch']}. "
            f"Father: {m['father_name']}, Mobile: {mob}. Lineage path: {m['lineage_path']}{spouse_info}."
        ), [m["member_code"]]

    # 3) Greetings & memory-aware recall
    if any(k in q for k in ("namaste", "hello", "hi ", "hey", "नमस्ते", "kaise ho", "memory", "history", "activity")):
        if mem_ctx and mem_ctx.get("greeting"):
            return f"{mem_ctx['greeting']} {mem_ctx.get('icebreaker', '')}".strip(), []

    # 4) Elders / Gen 0-1 / Total count
    if any(k in q for k in ("elder", "buzurg", "बुजुर्ग", "dadaji", "root", "gen 0", "gen 1")):
        elders = [m for m in members if int(m.get("generation", 9)) <= 1]
        names = ", ".join(f"{e['member_name']} ({e['member_code']})" for e in elders[:6])
        if language == "hi":
            return f"छाबड़ा परिवार के मुख्य बुजुर्ग: {names}।", [e["member_code"] for e in elders[:3]]
        if language == "hinglish":
            return f"Chhabra parivaar ke mukhya buzurg hain: {names}.", [e["member_code"] for e in elders[:3]]
        return f"The founding elders of the Chhabra family are: {names}.", [e["member_code"] for e in elders[:3]]

    if language == "hi":
        return (
            f"छाबड़ा परिवार वृक्ष में वर्तमान में {len(members)} सदस्य पंजीकृत हैं, "
            f"जिसके मूल पुरुष सुगन मल जी (CHB-01, खण्डेला, सीकर, राजस्थान) हैं। "
            f"आप किसी का नाम, मोबाइल नंबर, या दो लोगों का रिश्ता पूछ सकते हैं!"
        ), []
    if language == "hinglish":
        return (
            f"Chhabra family tree mein abhi {len(members)} members registered hain, "
            f"aur root patriarch Sugan Mal Ji (CHB-01, Khandela, Sikar) hain! "
            f"Aap kisi ka number, lineage, ya do logon ka rishta pooch sakte hain!"
        ), []
    return (
        f"The Chhabra family tree currently has {len(members)} members rooted at "
        f"Sugan Mal Ji (CHB-01) from Khandela (Sikar, Rajasthan). "
        f"Ask me for anyone's mobile number, lineage, or how two relatives are connected!"
    ), []


def _try_cloud_llm(system_prompt: str, question: str) -> tuple[str | None, str | None]:
    """Optionally call Gemini or OpenAI if API keys are set in .env."""
    gemini_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if gemini_key:
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={gemini_key}"
            r = httpx.post(
                url,
                json={
                    "contents": [{"parts": [{"text": f"{system_prompt}\n\nUser: {question}"}]}],
                    "generationConfig": {"temperature": 0.6, "maxOutputTokens": 320},
                },
                timeout=12.0,
            )
            r.raise_for_status()
            data = r.json()
            text = (
                (((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or [{}])[0].get("text")
                or ""
            ).strip()
            if text:
                return text, "gemini"
        except Exception:
            pass

    openai_key = (os.getenv("OPENAI_API_KEY") or "").strip()
    if openai_key:
        try:
            r = httpx.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {openai_key}"},
                json={
                    "model": "gpt-4o-mini",
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": question},
                    ],
                    "temperature": 0.6,
                    "max_tokens": 320,
                },
                timeout=12.0,
            )
            r.raise_for_status()
            text = (((r.json().get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
            if text:
                return text, "openai"
        except Exception:
            pass
    return None, None


def ask_ollama_family_assistant(
    question: str,
    language: str = "hinglish",
    model_override: str | None = None,
    user_id: str = "guest",
    user_name: str = "Family Guest",
    action_type: str = "ai_chat",
) -> dict[str, Any]:
    """Memory-aware Family Sutradhar AI responding in Hindi, English, or Hinglish."""
    lang = language if language in ("en", "hi", "hinglish") else "hinglish"
    settings = db.get_settings()
    base_url = (settings.get("ollama_base_url") or "http://localhost:11434").rstrip("/")
    model = (model_override or settings.get("ollama_model") or "llama3.1:latest").strip()
    members = db.list_members()
    context = _build_family_context(members)
    mem_ctx = db.get_user_memory_context(user_id=user_id, language=lang)
    recent_lines = "\n".join(
        f"- {h['action_type']} -> {h.get('target_member_id') or '-'} | {h.get('ai_transcript', '')[:80]}"
        for h in mem_ctx.get("recent_history", [])[:6]
    )

    if lang == "hi":
        lang_instruction = (
            "आप 'परिवार सूत्रधार' हैं — छाबड़ा परिवार के एक आत्मीय, बुद्धिमान बुजुर्ग व डिजिटल साथी। "
            "केवल शुद्ध और सरल हिंदी (देवनागरी लिपि) में उत्तर दें। "
            "नीचे दी गई उपयोगकर्ता की पिछली गतिविधि (मेमोरी) और परिवार डेटाबेस के आधार पर आत्मीय और सटीक उत्तर दें।"
        )
    elif lang == "hinglish":
        lang_instruction = (
            "Aap 'Family Sutradhar' hain — Chhabra parivaar ke ek warm, friendly aur respectful family companion! "
            "Sirf natural Hinglish (Hindi words written in Roman/English letters + warm Indian expressions like Namaste, Ji, Chachaji) mein jawab dein. "
            "User ki recent activity memory aur family database use karke smart, personal aur accurate jawab dein."
        )
    else:
        lang_instruction = (
            "You are the 'Family Sutradhar' — a warm, wise Chhabra family elder & AI companion. "
            "Respond ONLY in clear, warm English. Use the user's past activity memory and family database below."
        )

    system_prompt = (
        f"{lang_instruction}\n\n"
        f"USER MEMORY ({user_name}, explored {mem_ctx['explored_percent']}% of tree):\n"
        f"{recent_lines or 'First visit'}\n\n"
        f"CHHABRA FAMILY DATABASE ({len(members)} members):\n"
        f"{context}"
    )

    source = "ollama"
    ollama_error = None
    highlight_path: list[str] = []
    answer = ""

    # 1) Try local Ollama quickly (1.5s connect timeout so local fallback is instant if Ollama isn't running)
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
            timeout=httpx.Timeout(12.0, connect=1.5),
        )
        resp.raise_for_status()
        payload = resp.json()
        answer = (payload.get("message") or {}).get("content", "").strip()
    except Exception as exc:
        ollama_error = str(exc)

    # 2) Optional Gemini / OpenAI if configured in .env
    if not answer:
        cloud_ans, cloud_src = _try_cloud_llm(system_prompt, question.strip())
        if cloud_ans:
            answer = cloud_ans
            source = cloud_src or "cloud"

    # 3) Smart offline database + graph engine fallback
    if not answer:
        answer, highlight_path = _deterministic_fallback_answer(question, lang, members, mem_ctx=mem_ctx)
        source = "database_fallback"

    focus_member = _detect_focus_member(question + " " + answer, members)
    focus_code = focus_member["member_code"] if focus_member else ""

    try:
        db.log_activity(
            user_id=user_id,
            user_name=user_name,
            action_type=action_type,
            target_member_id=focus_code,
            ai_transcript=f"Q: {question.strip()} | A: {answer[:280]}",
        )
    except Exception:
        pass

    result: dict[str, Any] = {
        "answer": answer,
        "language": lang,
        "model": model,
        "source": source,
        "focus_member_code": focus_code,
        "focus_member": focus_member,
        "highlight_path": highlight_path,
    }
    if ollama_error and source == "database_fallback":
        result["ollama_error"] = ollama_error
    return result


def generate_member_shayari_and_title(
    member_code: str,
    language: str = "hinglish",
) -> dict[str, Any]:
    """Generate personalized Hindi/English/Hinglish Shayari, Fun Title Badge & Name Meaning."""
    member = db.get_member_by_code(member_code)
    if not member:
        raise ValueError(f"Member '{member_code}' not found.")

    lang = language if language in ("en", "hi", "hinglish") else "hinglish"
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
            f"1) एक मज़ेदार व प्यारी हिंदी उपाधि\n"
            f"2) नाम का सुंदर अर्थ (1 वाक्य)\n"
            f"3) 2 से 4 पंक्तियों की सुंदर हिंदी शायरी।\n"
            f"केवल JSON में उत्तर दें: {{\"title\": \"...\", \"name_meaning\": \"...\", \"shayari\": \"...\"}}"
        )
    elif lang == "hinglish":
        prompt = (
            f"Chhabra family member '{name}' (Gen {gen}, Father: {father}, Relation: {rel}, City: {city}) ke liye:\n"
            f"1) Ek cool affectionate Hinglish title (jaise 'Sabse Stylish Chachaji' ya 'Family Rockstar')\n"
            f"2) Unke naam ka pyara matlab (1 line Hinglish)\n"
            f"3) 2-4 lines ki dil chhoo lene wali Hinglish shayari.\n"
            f"Return ONLY JSON: {{\"title\": \"...\", \"name_meaning\": \"...\", \"shayari\": \"...\"}}"
        )
    else:
        prompt = (
            f"Create for Chhabra family member '{name}' (Gen {gen}, Father: {father}, Relationship: {rel}, City: {city}):\n"
            f"1) A cool affectionate family title badge\n"
            f"2) A warm 1-sentence name meaning / character tribute\n"
            f"3) A warm 2-4 line poetic verse/shayari in English.\n"
            f"Return ONLY JSON: {{\"title\": \"...\", \"name_meaning\": \"...\", \"shayari\": \"...\"}}"
        )

    try:
        resp = httpx.post(
            f"{base_url}/api/chat",
            json={
                "model": model,
                "stream": False,
                "messages": [{"role": "user", "content": prompt}],
            },
            timeout=10.0,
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
                    "name_meaning": parsed.get("name_meaning") or "",
                    "shayari": parsed["shayari"],
                    "language": lang,
                    "source": "ollama",
                }
    except Exception:
        pass

    if lang == "hi":
        if gen == 0:
            title = "👑 छाबड़ा वंश के आदि गौरव व वटवृक्ष"
            meaning = f"{name} — शुद्ध संस्कार, नेतृत्व और अटूट पारिवारिक एकता के प्रतीक।"
            shayari = (
                f"खण्डेला की मिट्टी से निकली जो पावन धारा,\n"
                f"{name} के आशीष से रोशन है छाबड़ा परिवार सारा।\n"
                f"जड़ों में संस्कार, शाखाओं में प्यार अपार,\n"
                f"पीढ़ियों तक गूंजेगा इनका यश और सत्कार!"
            )
        elif gen <= 2:
            title = "🌟 परिवार के अनमोल मार्गदर्शक स्तंभ"
            meaning = f"{name} — धैर्य, स्नेह और कुल की परंपरा को संजोने वाले मार्गदर्शक।"
            shayari = (
                f"{father} की परंपरा को आगे बढ़ाया है,\n"
                f"{name} ने हर रिश्ते को दिल से निभाया है।\n"
                f"मुस्कान इनकी घर की सबसे बड़ी दौलत है,\n"
                f"इनके साए में ही सारा परिवार मुस्कुराया है!"
            )
        elif gen == 3:
            title = "✨ परिवार के सबसे कूल व दिलदार सितारे"
            meaning = f"{name} — हर महफ़िल में खुशियां बिखेरने वाले ऊर्जावान व्यक्तित्व।"
            shayari = (
                f"संस्कार और स्टाइल का अद्भुत संगम हैं {name},\n"
                f"हर महफ़िल की रौनक और सबके हमदम हैं {name}।\n"
                f"{spouse + ' संग जीवन की बगिया महके सदा, ' if spouse else ''}"
                f"छाबड़ा परिवार के गौरवशाली कदम हैं {name}!"
            )
        else:
            title = "🚀 नई पीढ़ी के सुपरस्टार व डिजिटल रत्न"
            meaning = f"{name} — आधुनिक सोच और पारिवारिक संस्कारों की चमकती मिसाल।"
            shayari = (
                f"{father} का मान और पुरखों का अभिमान हैं {name},\n"
                f"छाबड़ा कुल के भविष्य की सबसे चमकती पहचान हैं {name}।\n"
                f"ख्वाब बड़े, दिल सच्चा और हौसलों की उड़ान है,\n"
                f"{city} से खण्डेला तक इनकी अपनी अलग ही शान है!"
            )
    elif lang == "hinglish":
        if gen == 0:
            title = "👑 Chhabra Vansh ke Royal Patriarch"
            meaning = f"{name} ka matlab hai shuddh sanskar, wisdom aur parivaar ko ek sutr mein bandhne wali shakti."
            shayari = (
                f"Khandela ki mitti se nikli ek paawan kahani,\n"
                f"{name} ke aashirwad se chamki har peedhi purani.\n"
                f"Jadon mein sanskar aur shakhon mein pyaar,\n"
                f"Inhi ke naam se roshan hai poora Chhabra parivaar!"
            )
        elif gen <= 2:
            title = "🌟 Sabse Pyaare & Wise Guiding Star"
            meaning = f"{name} — bharose, pyaar aur family traditions ko aage le jaane wale strong pillar."
            shayari = (
                f"{father} ke aadarshon ko dil se nibhaya hai,\n"
                f"{name} ne har rishte ko pyaar se sajaya hai.\n"
                f"Inki ek muskaan se khil jaata hai poora ghar,\n"
                f"Family ki sabse badi shaan aur sabke humsafar!"
            )
        elif gen == 3:
            title = "😎 Coolest & Most Stylish Chhabra Star"
            meaning = f"{name} — positivity, style aur sabka dil jeet lene wali smile ke symbol!"
            shayari = (
                f"Style aur sanskar ka perfect combo hain {name},\n"
                f"Har family gathering ki asli jaan hain {name}.\n"
                f"{spouse + ' ke saath hamesha khushiyan barsen, ' if spouse else ''}"
                f"Chhabra parivaar ke sabse dil-azeez shaan hain {name}!"
            )
        else:
            title = "🚀 Future Superstar & Gen-Next Shining Gem"
            meaning = f"{name} — naye sapne, bright energy aur Chhabra heritage ke modern torchbearer."
            shayari = (
                f"{father} ki muskaan aur dada-pardada ki shaan hain {name},\n"
                f"Chhabra family ke aane wale kal ki pehchaan hain {name}.\n"
                f"Dil mein sanskar aur aankhon mein bade khwab hain,\n"
                f"{city} se Khandela tak sabse lajawab hain!"
            )
    else:
        if gen == 0:
            title = "👑 Eternal Patriarch & Golden Root"
            meaning = f"{name} symbolizes timeless wisdom, unity, and the founding heritage of Khandela."
            shayari = (
                f"From the sacred soil of Khandela rose a timeless flame,\n"
                f"{name} blessed every branch that carries the Chhabra name.\n"
                f"Deep in heritage, radiant across generations untold,\n"
                f"Your legacy shines forever in memories of gold."
            )
        elif gen <= 2:
            title = "🌟 Pillar of Grace & Family Wisdom"
            meaning = f"{name} stands for steady guidance, warmth, and devotion to family bonds."
            shayari = (
                f"Carrying forward the grace of {father},\n"
                f"{name} binds our family closer together.\n"
                f"With warmth in heart and wisdom in stride,\n"
                f"You remain the Chhabra family's shining pride."
            )
        else:
            title = "✨ The Most Stylish & Beloved Family Star"
            meaning = f"{name} radiates energy, kindness, and pride in the Chhabra lineage."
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
        "name_meaning": meaning,
        "shayari": shayari,
        "language": lang,
        "source": "curated",
    }


def talk_to_update_receptionist(
    command: str,
    user_id: str = "guest",
    user_name: str = "Family Member",
    language: str = "hinglish",
    is_admin: bool = False,
) -> dict[str, Any]:
    """Conversational AI Receptionist that parses natural Hindi/English/Hinglish update requests."""
    import json as _json
    import re

    lang = language if language in ("en", "hi", "hinglish") else "hinglish"
    members = db.list_members()
    settings = db.get_settings()
    base_url = (settings.get("ollama_base_url") or "http://localhost:11434").rstrip("/")
    model = (settings.get("ollama_model") or "llama3.1:latest").strip()

    parsed: dict[str, Any] = {}
    # 1) Try Ollama structured extraction
    try:
        member_list_str = ", ".join(f"{m['member_code']}:{m['member_name']}" for m in members)
        extract_prompt = (
            f"Extract a family tree update from this message: '{command}'.\n"
            f"Existing members: {member_list_str}\n"
            "Return ONLY JSON with keys: "
            "{\"intent\":\"add|update|unclear\", \"suggested_name\":\"\", \"parent_code\":\"\", "
            "\"relationship\":\"\", \"mobile_number\":\"\", \"spouse_name\":\"\", "
            "\"current_city\":\"\", \"clarifying_question\":\"\"}"
        )
        resp = httpx.post(
            f"{base_url}/api/chat",
            json={"model": model, "stream": False, "messages": [{"role": "user", "content": extract_prompt}]},
            timeout=10.0,
        )
        resp.raise_for_status()
        raw = ((resp.json().get("message") or {}).get("content") or "").strip()
        s_idx, e_idx = raw.find("{"), raw.rfind("}")
        if s_idx != -1 and e_idx > s_idx:
            parsed = _json.loads(raw[s_idx : e_idx + 1])
    except Exception:
        parsed = {}

    # 2) Deterministic fallback parser so cloud/Vercel works seamlessly
    if not parsed.get("suggested_name"):
        low = command.lower()
        mob_m = re.search(r"\b(\d{10})\b", command)
        mobile_found = mob_m.group(1) if mob_m else ""
        parent_found = None
        for m in members:
            short = m["member_name"].lower().replace(" ji", "").strip()
            if m["member_code"].lower() in low or (short and short in low):
                parent_found = m
                break
        name_m = re.search(
            r"(?:add|jodo|jodna|cousin|son|daughter|beta|beti|relative|name)\s+([A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+)?)",
            command,
            re.IGNORECASE,
        )
        suggested_name = ""
        if name_m:
            cand = name_m.group(1).strip()
            if parent_found and cand.lower() not in parent_found["member_name"].lower():
                suggested_name = cand.title()
        if not suggested_name:
            # Look for capitalized words not matching existing parent
            words = re.findall(r"\b[A-Za-z]{3,}\b", command)
            stop = {"add", "under", "mobile", "number", "cousin", "son", "daughter", "sister", "brother", "wife", "city", "ke", "niche", "jodo", "naam", "bua", "chacha", "uncle", "please", "update", "relative", "family"}
            for w in words:
                if w.lower() in stop:
                    continue
                if parent_found and w.lower() in parent_found["member_name"].lower():
                    continue
                suggested_name = w.title()
                break
        parsed = {
            "intent": "add" if suggested_name else "unclear",
            "suggested_name": suggested_name,
            "parent_code": parent_found["member_code"] if parent_found else "",
            "relationship": "Cousin" if "cousin" in low else ("Daughter" if "daughter" in low or "beti" in low else "Son"),
            "mobile_number": mobile_found,
            "spouse_name": "",
            "current_city": "",
            "clarifying_question": "",
        }

    name_val = (parsed.get("suggested_name") or "").strip()
    parent_code = (parsed.get("parent_code") or "").strip().upper() or None

    if not name_val:
        if lang == "hi":
            q_msg = "कृपया बताएं कि किस नए सदस्य को जोड़ना है, उनके पिता/अभिभावक कौन हैं, और मोबाइल नंबर क्या है?"
        elif lang == "hinglish":
            q_msg = "Ji zaroor! Bas yeh bata dein ki naye member ka naam kya hai, kis parent ke niche add karna hai, aur unka mobile number kya hai?"
        else:
            q_msg = "Sure! Please tell me the new relative's name, which parent they belong under, and their mobile number."
        db.log_activity(user_id=user_id, user_name=user_name, action_type="talk_to_update", ai_transcript=f"User: {command} | AI: {q_msg}")
        return {"status": "needs_clarification", "reply": q_msg, "created_member": None, "suggestion": None}

    created_member = None
    suggestion = None
    if is_admin:
        created_member = db.upsert_member(
            {
                "member_name": name_val,
                "parent_code": parent_code or "CHB-01",
                "relationship": parsed.get("relationship") or "Son",
                "mobile_number": parsed.get("mobile_number") or None,
                "spouse_name": parsed.get("spouse_name") or "",
                "current_city": parsed.get("current_city") or "",
                "bio_notes": f"Added via Talk-to-Update AI by {user_name}",
            }
        )
        if lang == "hi":
            reply = f"बधाई हो! {created_member['member_name']} ({created_member['member_code']}) को {created_member['father_name']} के अंतर्गत 3D ट्री में जोड़ दिया गया है।"
        elif lang == "hinglish":
            reply = f"Done ji! {created_member['member_name']} ({created_member['member_code']}) ko {created_member['father_name']} ke niche 3D tree mein live add kar diya gaya hai!"
        else:
            reply = f"Done! Added {created_member['member_name']} ({created_member['member_code']}) under {created_member['father_name']} on the live 3D tree."
    else:
        suggestion = db.create_suggestion(
            {
                "submitted_by_user_id": user_id,
                "submitted_by_name": user_name,
                "parent_code": parent_code or "CHB-01",
                "suggested_name": name_val,
                "relationship": parsed.get("relationship") or "Relative",
                "mobile_number": parsed.get("mobile_number") or "",
                "current_city": parsed.get("current_city") or "",
                "notes": f"Talk-to-Update command: {command}",
            }
        )
        parent_label = parent_code or "CHB-01"
        if lang == "hi":
            reply = f"धन्यवाद! '{name_val}' (माता-पिता: {parent_label}) को जोड़ने का अनुरोध सुपरएडमिन स्वीकृति के लिए दर्ज हो गया है।"
        elif lang == "hinglish":
            reply = f"Shukriya! '{name_val}' (under {parent_label}) ko add karne ki request superadmin approval ke liye save ho gayi hai, aur aapka 3D tree preview ready hai!"
        else:
            reply = f"Thank you! Your request to add '{name_val}' under {parent_label} has been logged for superadmin approval."

    db.log_activity(
        user_id=user_id,
        user_name=user_name,
        action_type="talk_to_update",
        target_member_id=(created_member or {}).get("member_code") or (parent_code or ""),
        ai_transcript=f"User: {command} | AI: {reply}",
    )
    return {
        "status": "applied" if created_member else "suggested",
        "reply": reply,
        "created_member": created_member,
        "suggestion": suggestion,
    }


def generate_rishta_quiz(count: int = 5, language: str = "hinglish") -> list[dict[str, Any]]:
    """Generate dynamic trivia questions directly from the Chhabra family tree."""
    import random

    lang = language if language in ("en", "hi", "hinglish") else "hinglish"
    members = db.list_members()
    by_code = {m["member_code"]: m for m in members}
    all_names = [m["member_name"] for m in members]
    questions: list[dict[str, Any]] = []

    candidates = [m for m in members if m.get("parent_code") and m["parent_code"] in by_code]
    random.shuffle(candidates)

    for m in candidates:
        if len(questions) >= count:
            break
        parent = by_code[m["parent_code"]]
        grandparent = by_code.get(parent.get("parent_code") or "")

        if grandparent and len(questions) % 2 == 0:
            correct = grandparent["member_name"]
            if lang == "hi":
                q_text = f"{m['member_name']} के दादाजी कौन हैं?"
            elif lang == "hinglish":
                q_text = f"{m['member_name']} ke Dadaji (Grandfather) kaun hain?"
            else:
                q_text = f"Who is {m['member_name']}'s grandfather?"
        else:
            correct = parent["member_name"]
            if lang == "hi":
                q_text = f"{m['member_name']} के पिताजी कौन हैं?"
            elif lang == "hinglish":
                q_text = f"{m['member_name']} ke Pitaji (Father) kaun hain?"
            else:
                q_text = f"Who is {m['member_name']}'s father?"

        distractors = [n for n in all_names if n != correct]
        random.shuffle(distractors)
        options = [correct] + distractors[:3]
        random.shuffle(options)
        questions.append(
            {
                "id": f"q_{m['member_code']}",
                "member_code": m["member_code"],
                "question": q_text,
                "options": options,
                "correct_answer": correct,
                "explanation": f"{m['member_name']}: {m['lineage_path']}",
            }
        )

    return questions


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

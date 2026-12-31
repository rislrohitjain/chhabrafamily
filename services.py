"""Service integrations: Ollama bilingual AI (Hindi/English), Indian TTS voices, and Git/Vercel helpers."""

from __future__ import annotations

import asyncio
import io
import os
import re
import shutil
import subprocess
import tempfile
import time
import wave
from pathlib import Path
from typing import Any

import edge_tts
import httpx
from gtts import gTTS

import db

PROJECT_ROOT = Path(__file__).resolve().parent

# Indian neural voices (Hindi & Indian English, Male & Female)
INDIAN_VOICES = {
    ("en", "female"): "en-IN-NeerjaExpressiveNeural",
    ("en", "male"): "en-IN-PrabhatNeural",
    ("hi", "female"): "hi-IN-SwaraNeural",
    ("hi", "male"): "hi-IN-MadhurNeural",
}


def _humanize_spoken_text(text: str, language: str = "hi") -> str:
    """Rewrite symbolic/bracketed family tree outputs into warm, natural human speech with breathing pauses."""
    s = (text or "").strip()
    if not s:
        return s

    # Remove decorative symbols/emojis & internal CHB codes so neural voice stays completely human
    s = re.sub(r"\(CHB-\d+\)", "", s, flags=re.IGNORECASE)
    s = re.sub(r"[🙏🎂🤖🔥📍🛕✨🌟🌌🌳🧬🛡️👤📊🔊🎤🎙️⚡📜💍📲🖼️📷❤️🎉•★*]", "", s)
    s = s.replace("।।", "। ").replace("...", ", ")

    is_hi = language in ("hi", "raj", "mwr") or _has_devanagari(s)

    # Convert structured "A ↔ B: Role (Chain)" into natural spoken explanation
    rel_m = re.match(r"^\s*(.+?)\s*↔\s*(.+?)\s*:\s*([^()]+?)\s*(?:\((.+)\))?\s*$", s)
    if rel_m:
        a, b, role, chain = rel_m.group(1).strip(), rel_m.group(2).strip(), rel_m.group(3).strip(), (rel_m.group(4) or "").strip()
        role_sp = role.replace("/", " या " if is_hi else " or ").replace("—", ", ")
        if is_hi:
            s = f"{a} और {b} के बीच {role_sp} का रिश्ता है।"
            if chain:
                s += f" दरअसल, {chain}।"
        else:
            s = f"Between {a} and {b}, the relationship is {role_sp}."
            if chain:
                s += f" Specifically, {chain}."

    # Add natural conversational pauses in long Hindi kinship chains ("... उनके पिता ..., और उनके पुत्र ...")
    link_pat = re.compile(r"\s+(के पिता|की माता|के पुत्र|की पुत्री|के भाई|की बहन)\s+")
    parts = link_pat.split(s)
    if len(parts) >= 5:
        rebuilt = [parts[0], f" {parts[1]} {parts[2]}"]
        pair_count = (len(parts) - 3) // 2
        for idx in range(pair_count):
            rel_w = parts[3 + idx * 2].replace("के ", "उनके ").replace("की ", "उनकी ")
            target = parts[4 + idx * 2]
            if idx == pair_count - 1:
                rebuilt.append(f", और {rel_w} {target}")
            else:
                rebuilt.append(f", {rel_w} {target}")
        s = "".join(rebuilt)
        if not s.endswith(("।", ".")):
            s += "।"

    # Smooth remaining punctuation for natural breath pauses
    s = s.replace("↔", " और " if is_hi else " and ")
    s = s.replace("→", ", फिर " if is_hi else ", then ")
    s = s.replace("/", " या " if is_hi else " or ")
    s = s.replace("—", ", ")
    s = s.replace("(", ", ").replace(")", "")
    s = s.replace(":", ", ")

    # Format ISO dates (YYYY-MM-DD) into natural spoken date in Hindi/English
    _months_hi = ["", "जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"]
    _months_en = ["", "January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
    def _spoken_iso(m_obj: re.Match[str]) -> str:
        yr, mo, dy = int(m_obj.group(1)), int(m_obj.group(2)), int(m_obj.group(3))
        if 1 <= mo <= 12:
            mn = _months_hi[mo] if is_hi else _months_en[mo]
            return f"{dy} {mn} {yr}"
        return m_obj.group(0)
    s = re.sub(r"\b(19\d{2}|20\d{2})-(\d{2})-(\d{2})\b", _spoken_iso, s)

    # Space 10-digit mobile numbers (90000 00049) -> digit-by-digit pairs so voice doesn't read 'nine billion...'
    s = re.sub(
        r"\b(\d{10})\b",
        lambda m: " ".join(m.group(1)[:5]) + ", " + " ".join(m.group(1)[5:]),
        s,
    )
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _has_devanagari(text: str) -> bool:
    return any("\u0900" <= ch <= "\u097f" for ch in text)


def resolve_indian_voice(language: str, voice_gender: str = "male", text: str = "") -> str:
    """Return Microsoft Edge neural Indian voice ID for 'en'|'hi'|'raj'|'mwr'|'hinglish' and gender."""
    if language in ("hi", "raj", "mwr") or (language == "hinglish" and _has_devanagari(text)):
        lang = "hi"
    else:
        lang = "en"
    gender = "female" if voice_gender == "female" else "male"
    return INDIAN_VOICES[(lang, gender)]


def _gtts_indian_bytes(text: str, language: str) -> bytes:
    """Generate Indian-accented MP3 audio via gTTS (co.in for English/Hinglish, hi for Hindi/Rajasthani/Marwadi)."""
    lang = "hi" if (language in ("hi", "raj", "mwr") or _has_devanagari(text)) else "en"
    tld = "co.in"
    tts = gTTS(text=text, lang=lang, tld=tld)
    buf = io.BytesIO()
    tts.write_to_fp(buf)
    return buf.getvalue()


_EDGE_TTS_COOLDOWN_UNTIL = 0.0
_PIPER_HINDI_MALE_VOICE: Any = None
_PIPER_MODEL_PATH = PROJECT_ROOT / "voices" / "hi_IN-pratham-medium.onnx"


def _piper_hindi_male_wav_bytes(text: str) -> bytes | None:
    """Synthesize natural Indian Hindi Male neural speech offline via cached Piper hi_IN-pratham-medium."""
    global _PIPER_HINDI_MALE_VOICE
    if not _PIPER_MODEL_PATH.exists():
        return None
    if _PIPER_HINDI_MALE_VOICE is None:
        try:
            from piper_tts import PiperVoice
        except ImportError:
            from piper import PiperVoice
        _PIPER_HINDI_MALE_VOICE = PiperVoice.load(str(_PIPER_MODEL_PATH))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        _PIPER_HINDI_MALE_VOICE.synthesize_wav(text, wf)
    data = buf.getvalue()
    return data if len(data) > 1024 else None


def _resolve_ffmpeg_exe() -> str | None:
    ff = shutil.which("ffmpeg")
    if ff:
        return ff
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def _shift_mp3_to_male_baritone(mp3_bytes: bytes) -> bytes | None:
    """Lower pitch & vocal-tract resonance into a natural warm male baritone while preserving speaking tempo."""
    ff = _resolve_ffmpeg_exe()
    if not ff or not mp3_bytes:
        return None
    proc = subprocess.run(
        [
            ff, "-y", "-i", "pipe:0",
            "-af", "aformat=sample_rates=24000,asetrate=24000*0.79,atempo=1.2658,aresample=24000",
            "-f", "mp3", "-b:a", "96k", "pipe:1",
        ],
        input=mp3_bytes,
        capture_output=True,
        timeout=12,
    )
    if proc.returncode == 0 and len(proc.stdout) > 512:
        return proc.stdout
    return None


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
        data = Path(wav_path).read_bytes()
        # Reject empty 46-byte header-only WAV when SAPI lacks glyph support (e.g. Devanagari on en-US David)
        return data if len(data) > 1024 else b""
    finally:
        if os.path.exists(wav_path):
            os.remove(wav_path)


async def synthesize_indian_speech(
    text: str,
    language: str = "en",
    voice_gender: str = "male",
    rate: str = "+0%",
) -> tuple[bytes, str]:
    """Generate natural conversational Gemini-style Indian Male/Female audio with multi-tier fallback."""
    global _EDGE_TTS_COOLDOWN_UNTIL
    raw_text = (text or "").strip()
    if not raw_text:
        raise ValueError("Text is required for speech synthesis.")

    clean_text = _humanize_spoken_text(raw_text, language) or raw_text
    is_hindi_text = language in ("hi", "raj", "mwr") or _has_devanagari(clean_text)
    voice = resolve_indian_voice(language, voice_gender, clean_text)
    effective_rate = rate
    if rate == "+0%":
        try:
            cfg_rate = (db.get_settings().get("voice_rate") or "").strip()
            effective_rate = cfg_rate if (cfg_rate and cfg_rate != "+0%") else ("+2%" if voice_gender == "male" else "+4%")
        except Exception:
            effective_rate = "+2%" if voice_gender == "male" else "+4%"

    # Natural conversational pitch: warm baritone (-2Hz) for male Madhur/Prabhat, bright (+2Hz) for female Swara/Neerja
    effective_pitch = "-2Hz" if voice_gender == "male" else "+2Hz"

    # Tier 1: Local Neural Indian Hindi Male voice (Piper hi_IN-pratham-medium, ~0.08s offline)
    if voice_gender != "female" and is_hindi_text and _PIPER_MODEL_PATH.exists():
        try:
            piper_wav = await asyncio.to_thread(_piper_hindi_male_wav_bytes, clean_text)
            if piper_wav:
                return piper_wav, "audio/wav"
        except Exception:
            pass

    # Tier 2: edge-tts neural Indian Male/Female voices (with fast 3s timeout & unreachable cooldown)
    if time.monotonic() >= _EDGE_TTS_COOLDOWN_UNTIL:
        try:
            async def _edge_stream() -> bytes:
                communicate = edge_tts.Communicate(clean_text, voice=voice, rate=effective_rate, pitch=effective_pitch)
                buffer = io.BytesIO()
                async for chunk in communicate.stream():
                    if chunk["type"] == "audio":
                        buffer.write(chunk["data"])
                return buffer.getvalue()

            audio_bytes = await asyncio.wait_for(_edge_stream(), timeout=3.0)
            if audio_bytes:
                return audio_bytes, "audio/mpeg"
        except Exception:
            _EDGE_TTS_COOLDOWN_UNTIL = time.monotonic() + 180.0

    # Tier 3: gTTS Indian accent (shifted cleanly into warm male baritone when male is selected)
    try:
        gtts_bytes = await asyncio.to_thread(_gtts_indian_bytes, clean_text, language)
        if gtts_bytes:
            if voice_gender != "female":
                male_mp3 = await asyncio.to_thread(_shift_mp3_to_male_baritone, gtts_bytes)
                if male_mp3:
                    return male_mp3, "audio/mpeg"
            else:
                return gtts_bytes, "audio/mpeg"
    except Exception:
        pass

    # Tier 4 (Male preference on Windows Latin text): Offline Windows SAPI Male voice
    if voice_gender != "female" and os.name == "nt" and not _has_devanagari(clean_text):
        try:
            wav_bytes = await asyncio.to_thread(_windows_sapi_wav_bytes, clean_text, "male")
            if wav_bytes:
                return wav_bytes, "audio/wav"
        except Exception:
            pass

    # Tier 5: Plain gTTS / SAPI fallback
    try:
        gtts_bytes = await asyncio.to_thread(_gtts_indian_bytes, clean_text, language)
        if gtts_bytes:
            return gtts_bytes, "audio/mpeg"
    except Exception:
        pass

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
    """Build a compact bilingual factual context block of all family members from PostgreSQL."""
    lines = []
    for m in members:
        hi_name = f" ({m['member_name_hi']})" if m.get("member_name_hi") else ""
        spouse_part = ""
        if m.get("spouse_name"):
            sp_hi = f" / {m['spouse_name_hi']}" if m.get("spouse_name_hi") else ""
            spouse_part = f" | Spouse: {m['spouse_name']}{sp_hi}"
            if m.get("spouse_father_name"):
                spouse_part += f" (D/o {m['spouse_father_name']}"
                if m.get("spouse_mother_name"):
                    spouse_part += f" & {m['spouse_mother_name']}"
                spouse_part += ")"
        city_part = f" | City: {m['current_city']}" if m.get("current_city") else ""
        dob_part = f" | DOB: {m['date_of_birth']}" if m.get("date_of_birth") else ""
        lines.append(
            f"{m['member_code']} | {m['member_name']}{hi_name} | Gen {m['generation']} ({m['generation_title']}) | "
            f"Father: {m['father_name']} (Parent: {m['parent_code']}) | Branch: {m['primary_branch']} | "
            f"Mobile: {m.get('mobile_number') or 'N/A'} | Path: {m['lineage_path']}{spouse_part}{city_part}{dob_part}"
        )
    return "\n".join(lines)


def _normalize_fuzzy(text: str) -> str:
    """Normalize common Hindi-English spelling variations for reliable member matching."""
    import re

    t = (text or "").lower()
    for a, b in (
        ("ss", "s"),
        ("kh", "k"),
        ("gh", "g"),
        ("dh", "d"),
        ("bh", "b"),
        ("ph", "f"),
        ("th", "t"),
        ("ee", "i"),
        ("oo", "u"),
        ("aa", "a"),
    ):
        t = t.replace(a, b)
    t = re.sub(r"\b(ji|jain|devi|shri)\b", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _detect_mentioned_members(text: str, members: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Find all family members mentioned in a query or answer (English, Hinglish, or Hindi), ordered by appearance."""
    import re

    def _hi_pos(phrase: str, txt: str) -> int:
        if not phrase:
            return -1
        m_hit = re.search(rf"(?<![\w\u0900-\u097f]){re.escape(phrase)}(?![\w\u0900-\u097f])", txt)
        return m_hit.start() if m_hit else -1

    raw_q = (text or "").lower()
    norm_q = _normalize_fuzzy(raw_q)
    hits: list[tuple[int, int, int, dict[str, Any]]] = []
    seen: set[str] = set()

    for m in members:
        code = m["member_code"].lower()
        base_en = m["member_name"].lower().split("(")[0].strip()
        short_en = re.sub(r"\b(ji|jain|devi)\b", "", base_en).strip()
        first_en = short_en.split()[0] if short_en else ""
        base_hi = (m.get("member_name_hi") or "").lower().split("(")[0].strip()
        short_hi = base_hi.replace(" जी", "").replace(" जैन", "").replace(" देवी", "").strip()
        norm_short = _normalize_fuzzy(base_en)

        sp_en = (m.get("spouse_name") or "").lower().split("(")[0].strip()
        sp_short_en = re.sub(r"\b(ji|jain|devi)\b", "", sp_en).strip()
        sp_hi = (m.get("spouse_name_hi") or "").lower().split("(")[0].strip()
        sp_short_hi = sp_hi.replace(" जी", "").replace(" जैन", "").replace(" देवी", "").strip()
        sp_norm = _normalize_fuzzy(sp_en)

        pos = -1
        span_len = 0
        specificity = 0
        via_spouse = False
        if re.search(rf"\b{re.escape(code)}\b", raw_q):
            pos, span_len, specificity = raw_q.find(code), len(code), 100
        elif base_en and len(base_en) >= 3 and re.search(rf"\b{re.escape(base_en)}\b", raw_q):
            pos, span_len, specificity = raw_q.find(base_en), len(base_en), 90 + len(base_en)
        elif short_en and len(short_en) >= 3 and re.search(rf"\b{re.escape(short_en)}\b", raw_q):
            pos, span_len, specificity = raw_q.find(short_en), len(short_en), 80 + len(short_en)
        elif base_hi and len(base_hi) >= 2 and (p_ := _hi_pos(base_hi, raw_q)) != -1:
            pos, span_len, specificity = p_, len(base_hi), 85 + len(base_hi)
        elif short_hi and len(short_hi) >= 2 and (p_ := _hi_pos(short_hi, raw_q)) != -1:
            pos, span_len, specificity = p_, len(short_hi), 75 + len(short_hi)
        elif norm_short and len(norm_short) >= 3 and re.search(rf"\b{re.escape(norm_short)}\b", norm_q):
            pos, span_len, specificity = norm_q.find(norm_short), len(norm_short), 70 + len(norm_short)
        elif first_en and len(first_en) >= 4 and re.search(rf"\b{re.escape(first_en)}\b", raw_q):
            pos, span_len, specificity = raw_q.find(first_en), len(first_en), 40 + len(first_en)
        elif sp_en and len(sp_en) >= 3 and re.search(rf"\b{re.escape(sp_en)}\b", raw_q):
            pos, span_len, specificity, via_spouse = raw_q.find(sp_en), len(sp_en), 68 + len(sp_en), True
        elif sp_hi and len(sp_hi) >= 2 and (p_ := _hi_pos(sp_hi, raw_q)) != -1:
            pos, span_len, specificity, via_spouse = p_, len(sp_hi), 68 + len(sp_hi), True
        elif sp_short_en and len(sp_short_en) >= 4 and re.search(rf"\b{re.escape(sp_short_en)}\b", raw_q):
            pos, span_len, specificity, via_spouse = raw_q.find(sp_short_en), len(sp_short_en), 55 + len(sp_short_en), True
        elif sp_short_hi and len(sp_short_hi) >= 3 and (p_ := _hi_pos(sp_short_hi, raw_q)) != -1:
            pos, span_len, specificity, via_spouse = p_, len(sp_short_hi), 55 + len(sp_short_hi), True
        elif sp_norm and len(sp_norm) >= 4 and re.search(rf"\b{re.escape(sp_norm)}\b", norm_q):
            pos, span_len, specificity, via_spouse = norm_q.find(sp_norm), len(sp_norm), 50 + len(sp_norm), True

        # Disambiguate homonyms & married couples (e.g. 'प्रेम चंद और मधु देवी', 'शुभम और मोनिका', 'अंकित और नेहा')
        spouse_span: tuple[int, int] | None = None
        if pos != -1 and not via_spouse:
            for cand in (sp_en, sp_hi, sp_short_en, sp_short_hi):
                if not cand or len(cand) < 2:
                    continue
                cp = _hi_pos(cand, raw_q) if any("\u0900" <= c <= "\u097f" for c in cand) else (raw_q.find(cand) if re.search(rf"\b{re.escape(cand)}\b", raw_q) else -1)
                if cp != -1:
                    specificity += 50
                    spouse_span = (cp, cp + len(cand))
                    break

        if pos != -1 and m["member_code"] not in seen:
            seen.add(m["member_code"])
            node = dict(m, _matched_via_spouse=True) if via_spouse else dict(m)
            if spouse_span:
                node["_consumed_sp_span"] = spouse_span
            hits.append((pos, -specificity, span_len, node))

    hits.sort(key=lambda x: (-1 if x[1] <= -120 else x[0], x[1]))
    # Suppress weaker overlapping matches swallowed by a stronger primary or coupled-spouse span
    used_spans: list[tuple[int, int]] = []
    out_nodes: list[dict[str, Any]] = []
    for pos, neg_sp, slen, node in hits:
        s_end = pos + max(slen, 1)
        if any(pos < ue and s_end > us for us, ue in used_spans):
            continue
        used_spans.append((pos, s_end))
        if node.get("_consumed_sp_span"):
            used_spans.append(node.pop("_consumed_sp_span"))
        out_nodes.append(node)
    return out_nodes


def _clean_name(m: dict[str, Any], language: str) -> str:
    """Return member name (or matched spouse name) cleanly without internal CHB codes."""
    if m.get("_matched_via_spouse"):
        sp_en = (m.get("spouse_name") or "").split("(")[0].strip()
        sp_hi = (m.get("spouse_name_hi") or "").split("(")[0].strip()
        if language in ("hi", "raj", "mwr") and sp_hi:
            return sp_hi
        if sp_en:
            return sp_en
    name_en = m["member_name"].split("(")[0].strip()
    name_hi = (m.get("member_name_hi") or "").split("(")[0].strip()
    if language in ("hi", "raj", "mwr") and name_hi:
        return name_hi
    return name_en


def _fmt_member(m: dict[str, Any], language: str) -> str:
    return _clean_name(m, language)


def _compute_kinship_map(target: dict[str, Any], members: list[dict[str, Any]]) -> dict[str, Any]:
    """Compute exact multi-hop Indian kinship sets (dada, nana, pote, naati, bhanja, bhanji, bhatija, chacha, bua, etc.)."""
    by_code = {m["member_code"]: m for m in members}
    children_of: dict[str, list[dict[str, Any]]] = {}
    for m in members:
        p = m.get("parent_code")
        if p:
            children_of.setdefault(p, []).append(m)

    code = target["member_code"]
    parent = by_code.get(target.get("parent_code") or "")
    grandparent = by_code.get(parent.get("parent_code") or "") if parent else None
    great_grandparent = by_code.get(grandparent.get("parent_code") or "") if grandparent else None

    kids = children_of.get(code, [])
    sons = [c for c in kids if (c.get("gender") or "Male") == "Male"]
    daughters = [c for c in kids if c.get("gender") == "Female"]

    pote: list[dict[str, Any]] = []
    poti: list[dict[str, Any]] = []
    for s in sons:
        for gc in children_of.get(s["member_code"], []):
            (poti if gc.get("gender") == "Female" else pote).append(gc)

    dhevta: list[dict[str, Any]] = []
    dhevti: list[dict[str, Any]] = []
    for d in daughters:
        for gc in children_of.get(d["member_code"], []):
            (dhevti if gc.get("gender") == "Female" else dhevta).append(gc)

    siblings = [s for s in children_of.get(parent["member_code"], []) if s["member_code"] != code] if parent else []
    brothers = [s for s in siblings if (s.get("gender") or "Male") == "Male"]
    sisters = [s for s in siblings if s.get("gender") == "Female"]

    bhanja: list[dict[str, Any]] = []
    bhanji: list[dict[str, Any]] = []
    for sis in sisters:
        for ch in children_of.get(sis["member_code"], []):
            (bhanji if ch.get("gender") == "Female" else bhanja).append(ch)

    bhatija: list[dict[str, Any]] = []
    bhatiji: list[dict[str, Any]] = []
    for br in brothers:
        for ch in children_of.get(br["member_code"], []):
            (bhatiji if ch.get("gender") == "Female" else bhatija).append(ch)

    parent_siblings = (
        [s for s in children_of.get(grandparent["member_code"], []) if s["member_code"] != parent["member_code"]]
        if (parent and grandparent)
        else []
    )
    uncles = [u for u in parent_siblings if (u.get("gender") or "Male") == "Male"]
    aunts = [a for a in parent_siblings if a.get("gender") == "Female"]

    return {
        "parent": parent,
        "grandparent": grandparent,
        "great_grandparent": great_grandparent,
        "sons": sons,
        "daughters": daughters,
        "kids": kids,
        "pote": pote,
        "poti": poti,
        "dhevta": dhevta,
        "dhevti": dhevti,
        "all_grandchildren": pote + poti + dhevta + dhevti,
        "brothers": brothers,
        "sisters": sisters,
        "bhanja": bhanja,
        "bhanji": bhanji,
        "bhatija": bhatija,
        "bhatiji": bhatiji,
        "uncles": uncles,
        "aunts": aunts,
    }


_KIN_STEP_MAP: dict[str, str] = {
    "pita": "father", "pitaji": "father", "father": "father", "baap": "father", "papa": "father",
    "पिता": "father", "पिताजी": "father", "पापा": "father",
    "maa": "mother", "mata": "mother", "mataji": "mother", "mother": "mother", "mummy": "mother",
    "माता": "mother", "माताजी": "mother", "माँ": "mother",
    "dada": "dada", "dadaji": "dada", "grandfather": "dada", "दादा": "dada", "दादाजी": "dada",
    "nana": "nana", "nanaji": "nana", "नाना": "nana", "नानाजी": "nana",
    "pardada": "pardada", "परदादा": "pardada",
    "bhai": "brother", "bhaiya": "brother", "brother": "brother", "brothers": "brother", "भाई": "brother", "भैया": "brother",
    "behen": "sister", "behan": "sister", "sister": "sister", "sisters": "sister", "didi": "sister", "बहन": "sister", "दीदी": "sister",
    "chacha": "paternal_uncle", "chachaji": "paternal_uncle", "tau": "paternal_uncle", "tauji": "paternal_uncle", "चाचा": "paternal_uncle", "चाचाजी": "paternal_uncle", "ताऊ": "paternal_uncle",
    "bua": "paternal_aunt", "buaji": "paternal_aunt", "fufi": "paternal_aunt", "बुआ": "paternal_aunt", "बुआजी": "paternal_aunt",
    "mama": "mama", "mamaji": "mama", "मामा": "mama", "मामाजी": "mama",
    "mausi": "mausi", "masi": "mausi", "मौसी": "mausi", "मौसीजी": "mausi",
    "beta": "son", "bete": "son", "beto": "son", "son": "son", "sons": "son", "putra": "son", "ladka": "son", "ladke": "son",
    "बेटा": "son", "बेटे": "son", "बेटों": "son", "पुत्र": "son", "लड़का": "son", "लड़के": "son",
    "beti": "daughter", "betiyan": "daughter", "betiyon": "daughter", "daughter": "daughter", "daughters": "daughter", "putri": "daughter", "ladki": "daughter",
    "बेटी": "daughter", "बेटियाँ": "daughter", "बेटियां": "daughter", "बेटियों": "daughter", "पुत्री": "daughter", "लड़की": "daughter",
    "bachche": "kids", "bachcho": "kids", "bache": "kids", "santaan": "kids", "santan": "kids", "children": "kids", "kids": "kids", "parivar": "kids", "family": "kids",
    "बच्चे": "kids", "बच्चों": "kids", "संतान": "kids", "संतानों": "kids", "परिवार": "kids",
    "बहनें": "sister", "बहनों": "sister",
    "pota": "pota", "pote": "pota", "potte": "pota", "पोता": "pota", "पोते": "pota", "पोतों": "pota",
    "poti": "poti", "पोती": "poti", "पोतियाँ": "poti", "पोतियों": "poti",
    "bhanja": "bhanja", "bhanje": "bhanja", "भांजा": "bhanja", "भांजे": "bhanja", "भांजों": "bhanja",
    "bhanji": "bhanji", "भांजी": "bhanji", "भांजियाँ": "bhanji", "भांजियों": "bhanji",
    "bhatija": "bhatija", "bhatije": "bhatija", "भतीजा": "bhatija", "भतीजे": "bhatija",
    "bhatiji": "bhatiji", "भतीजी": "bhatiji",
    "damad": "damad", "jamai": "damad", "दामाद": "damad", "जवाई": "damad",
    "wife": "spouse", "patni": "spouse", "biwi": "spouse", "पत्नी": "spouse", "पत्नियों": "spouse", "husband": "spouse", "pati": "spouse", "पति": "spouse", "पतियों": "spouse", "जीवनसाथी": "spouse",
}

_KIN_STEP_RE = re.compile(
    r"(?<!\w)(" + "|".join(sorted((re.escape(k) for k in _KIN_STEP_MAP), key=len, reverse=True)) + r")(?!\w)",
    re.IGNORECASE,
)


def _step_kin_once(current: list[dict[str, Any]], step: str, members: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Advance a set of members by one Indian kinship hop."""
    by_code = {m["member_code"]: m for m in members}
    children_of: dict[str, list[dict[str, Any]]] = {}
    for mm in members:
        if mm.get("parent_code"):
            children_of.setdefault(mm["parent_code"], []).append(mm)

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    str_vals: list[str] = []

    def _add(node: dict[str, Any] | None) -> None:
        if node and node["member_code"] not in seen:
            seen.add(node["member_code"])
            out.append(node)

    for m in current:
        p = by_code.get(m.get("parent_code") or "")
        gp = by_code.get(p.get("parent_code") or "") if p else None
        kids = children_of.get(m["member_code"], [])
        sibs = [s for s in children_of.get(p["member_code"], []) if s["member_code"] != m["member_code"]] if p else []
        p_sibs = [s for s in children_of.get(gp["member_code"], []) if s["member_code"] != p["member_code"]] if (p and gp) else []

        if step == "father":
            if p and (p.get("gender") or "Male") == "Male":
                _add(p)
        elif step == "mother":
            if p and p.get("gender") == "Female":
                _add(p)
            elif p and (p.get("spouse_name_hi") or p.get("spouse_name")):
                str_vals.append(p.get("spouse_name_hi") or p["spouse_name"])
            elif m.get("mother_name"):
                str_vals.append(m["mother_name"])
        elif step == "dada":
            if gp and not (p and p.get("gender") == "Female"):
                _add(gp)
        elif step == "nana":
            if gp and p and p.get("gender") == "Female":
                _add(gp)
        elif step == "pardada":
            ggp = by_code.get(gp.get("parent_code") or "") if gp else None
            _add(ggp)
        elif step == "brother":
            for s in sibs:
                if (s.get("gender") or "Male") == "Male":
                    _add(s)
        elif step == "sister":
            for s in sibs:
                if s.get("gender") == "Female":
                    _add(s)
        elif step == "paternal_uncle":
            if p and (p.get("gender") or "Male") == "Male":
                for s in p_sibs:
                    if (s.get("gender") or "Male") == "Male":
                        _add(s)
        elif step == "paternal_aunt":
            if p and (p.get("gender") or "Male") == "Male":
                for s in p_sibs:
                    if s.get("gender") == "Female":
                        _add(s)
        elif step == "mama":
            if p and p.get("gender") == "Female":
                for s in p_sibs:
                    if (s.get("gender") or "Male") == "Male":
                        _add(s)
        elif step == "mausi":
            if p and p.get("gender") == "Female":
                for s in p_sibs:
                    if s.get("gender") == "Female":
                        _add(s)
        elif step == "son":
            for c in kids:
                if (c.get("gender") or "Male") == "Male":
                    _add(c)
        elif step == "daughter":
            for c in kids:
                if c.get("gender") == "Female":
                    _add(c)
        elif step == "kids":
            for c in kids:
                _add(c)
        elif step == "pota":
            for s in kids:
                if (s.get("gender") or "Male") == "Male":
                    for gc in children_of.get(s["member_code"], []):
                        if (gc.get("gender") or "Male") == "Male":
                            _add(gc)
        elif step == "poti":
            for s in kids:
                if (s.get("gender") or "Male") == "Male":
                    for gc in children_of.get(s["member_code"], []):
                        if gc.get("gender") == "Female":
                            _add(gc)
        elif step == "bhanja":
            for sis in sibs:
                if sis.get("gender") == "Female":
                    for ch in children_of.get(sis["member_code"], []):
                        if (ch.get("gender") or "Male") == "Male":
                            _add(ch)
        elif step == "bhanji":
            for sis in sibs:
                if sis.get("gender") == "Female":
                    for ch in children_of.get(sis["member_code"], []):
                        if ch.get("gender") == "Female":
                            _add(ch)
        elif step == "bhatija":
            for br in sibs:
                if (br.get("gender") or "Male") == "Male":
                    for ch in children_of.get(br["member_code"], []):
                        if (ch.get("gender") or "Male") == "Male":
                            _add(ch)
        elif step == "bhatiji":
            for br in sibs:
                if (br.get("gender") or "Male") == "Male":
                    for ch in children_of.get(br["member_code"], []):
                        if ch.get("gender") == "Female":
                            _add(ch)
        elif step == "damad":
            for c in kids:
                if c.get("gender") == "Female" and (c.get("spouse_name_hi") or c.get("spouse_name")):
                    str_vals.append(c.get("spouse_name_hi") or c["spouse_name"])
        elif step == "spouse":
            sp = m.get("spouse_name_hi") or m.get("spouse_name") or ""
            if sp:
                str_vals.append(sp)
    return out, str_vals


def _resolve_kinship_chain(
    question: str,
    target: dict[str, Any],
    members: list[dict[str, Any]],
    language: str,
) -> tuple[str, list[str]] | None:
    """Resolve multi-hop Hindi/Hinglish possessive chains like 'arpit ke dada ke bhai ke bete'."""
    q_low = (question or "").lower()
    matches = list(_KIN_STEP_RE.finditer(q_low))
    steps: list[str] = []
    for m in matches:
        mapped = _KIN_STEP_MAP.get(m.group(1).lower())
        if mapped:
            steps.append(mapped)
    # Require >= 2 hops connected ONLY by possessive connectors (ke/ki/ka/के/की/का), never sibling lists like 'भांजी और भांजे'
    if len(steps) < 2 or not re.search(r"\b(ke|ki|ka|of|s)\b|(के|की|का)", q_low):
        return None
    for idx in range(len(matches) - 1):
        between = q_low[matches[idx].end():matches[idx + 1].start()]
        if re.search(r"\b(?:aur|and|ya|or|va)\b|और|तथा|या|एवं|\bव\b", between):
            return None
        if not re.search(r"\b(?:ke|ki|ka|of|ra|ri|ro)\b|के|की|का|रा|री|रो", between):
            return None

    cur_nodes = [target]
    str_results: list[str] = []
    for idx, st in enumerate(steps):
        cur_nodes, strs = _step_kin_once(cur_nodes, st, members)
        if idx == len(steps) - 1 and strs:
            str_results.extend(strs)
        elif not cur_nodes and not strs:
            break

    is_hi = language in ("hi", "raj", "mwr")
    name = _clean_name(target, language)
    if str_results:
        uniq = list(dict.fromkeys(str_results))
        ans = f"{', '.join(uniq)}।" if is_hi else f"{', '.join(uniq)}."
        return ans, [target["member_code"]]
    if cur_nodes:
        names = ", ".join(_clean_name(x, language) for x in cur_nodes)
        ans = f"{name} के पूछे गए रिश्ते में {len(cur_nodes)} सदस्य हैं: {names}।" if is_hi else f"Result for {name}: {names}."
        return ans, [target["member_code"]] + [x["member_code"] for x in cur_nodes[:6]]
    ans = f"बही में {name} के लिए यह अगला पारिवारिक संबंध दर्ज नहीं मिला।" if is_hi else f"No matching family member is recorded for this chain from {name}."
    return ans, [target["member_code"]]


def _answer_general_hindi_kinship_rule(question: str, language: str) -> str | None:
    """Answer general Hindi kinship chain questions without a specific member name (e.g. 'mama ke bhai ka beta')."""
    q = (question or "").lower()
    has_mama = bool(re.search(r"\bmama\b|मामा", q))
    has_bua = bool(re.search(r"\bbua\b|\bfufi\b|बुआ", q))
    has_chacha = bool(re.search(r"\b(chacha|tau|kaka)\b|चाचा|ताऊ", q))
    has_mausi = bool(re.search(r"\b(mausi|masi)\b|मौसी", q))
    has_beta = bool(re.search(r"\b(beta|bete|son|ladka)\b|बेटा|बेटे|पुत्र", q))
    has_beti = bool(re.search(r"\b(beti|daughter|ladki)\b|बेटी|पुत्री", q))
    if not (has_mama or has_bua or has_chacha or has_mausi):
        return None
    if has_mama and (has_beta or has_beti):
        return "मामा (या मामा के भाई) की संतान आपकी ममेरी बहन / ममेरा भाई लगते हैं।" if not has_beta or has_beti else "मामा (या मामा के भाई) का बेटा आपका ममेरा भाई लगता है।"
    if has_bua and has_beta:
        return "बुआ का बेटा आपका फुफेरा भाई लगता है।"
    if has_bua and has_beti:
        return "बुआ की बेटी आपकी फुफेरी बहन लगती है।"
    if has_chacha and has_beta:
        return "चाचा या ताऊ का बेटा आपका चचेरा भाई लगता है।"
    if has_chacha and has_beti:
        return "चाचा या ताऊ की बेटी आपकी चचेरी बहन लगती है।"
    if has_mausi and has_beta:
        return "मौसी का बेटा आपका मौसेरा भाई लगता है।"
    return None


def _normalize_hinglish_typos(q: str) -> str:
    """Normalize common Hinglish chat spellings ('bhi'->'bhai', 'kon'->'kaun', 'btao'->'batao', 'say'->'se')."""
    t = (q or "").lower().strip()
    t = re.sub(r"\b(ke|ka|ki|mere|hamare|unke|inke)\s+bhi\b", r"\1 bhai", t)
    t = re.sub(r"\bbhi\s+(ke|ka|ki|kon|kaun|btao|btayo|batao|naam|hai|hain|kitne)\b", r"bhai \1", t)
    t = re.sub(r"\bkon\b", "kaun", t)
    t = re.sub(r"\b(?:btao|btayo)\b", "batao", t)
    t = re.sub(r"\b(?:say|sye)\b", "se", t)
    return t


def _resolve_session_member(
    question: str,
    members: list[dict[str, Any]],
    last_member_code: str | None = None,
    history: list[dict[str, str]] | None = None,
    user_id: str = "guest",
) -> list[dict[str, Any]]:
    """Detect mentioned members, falling back to interactive session pronouns ('inke', 'unka', 'his', 'her')."""
    direct = _detect_mentioned_members(question, members)
    if direct:
        return direct

    q = _normalize_hinglish_typos(question)
    has_pronoun = bool(
        re.search(
            r"\b(?:inke|inake|inka|inki|inhe|unke|unka|unki|unhe|iska|iski|his|her|their|in)\b|इनके|इनका|इनकी|इणां|उनके|उनका|उनकी|उसका|उसकी|माता|mother|father|wife|patni|bhai|behen|dob|mobile|son|daughter|pita",
            q,
        )
    )
    if not has_pronoun:
        return []

    by_code = {m["member_code"]: m for m in members}
    if last_member_code and last_member_code.strip().upper() in by_code:
        return [by_code[last_member_code.strip().upper()]]

    for turn in reversed(history or []):
        hits = _detect_mentioned_members(turn.get("content") or turn.get("text") or "", members)
        if hits:
            return [hits[0]]

    if user_id and user_id != "guest":
        try:
            for act in db.list_activity(user_id=user_id, limit=5):
                tc = (act.get("target_member_id") or "").strip().upper()
                if tc in by_code:
                    return [by_code[tc]]
        except Exception:
            pass
    return []


_TRAVERSAL_STEPS: set[str] = {
    "father", "mother", "dada", "nana", "pardada",
    "brother", "sister", "paternal_uncle", "paternal_aunt", "mama", "mausi",
    "son", "daughter", "kids", "pota", "poti", "bhanja", "bhanji", "bhatija", "bhatiji", "damad",
}

MCP_TOOL_REGISTRY: list[dict[str, Any]] = [
    {"name": "resolve_person", "description": "Find family member or spouse record by Hindi/English name, code, or session context.", "parameters": ["query", "last_member_code"]},
    {"name": "traverse_kinship", "description": "Traverse 1 kinship hop (son, daughter, kids, brother, sister, dada, nana, mama, chacha, bua, pote, bhanja, bhatija, etc.) from member codes.", "parameters": ["member_codes", "relation_step", "language"]},
    {"name": "extract_member_attributes", "description": "Extract exact attributes (spouse, mobile, dob, city, occupation, generation, father, mother, inlaws) for member codes.", "parameters": ["member_codes", "fields", "language"]},
    {"name": "compute_relation", "description": "Compute exact multi-hop Indian relationship between two members.", "parameters": ["from_code", "to_code", "language"]},
    {"name": "run_n_level_agentic_query", "description": "Decompose and execute multi-level compound Hindi/Hinglish/English family questions.", "parameters": ["question", "language", "last_member_code"]},
]


def mcp_resolve_person(query: str, last_member_code: str | None = None, language: str = "hi") -> dict[str, Any]:
    """MCP Tool: Resolve member(s) or spouse from text or session pronoun."""
    members = db.list_members()
    hits = _resolve_session_member(query, members, last_member_code=last_member_code)
    return {
        "matches": [
            {
                "member_code": m["member_code"],
                "display_name": _clean_name(m, language),
                "member_name": m["member_name"],
                "member_name_hi": m.get("member_name_hi") or "",
                "matched_via_spouse": bool(m.get("_matched_via_spouse")),
            }
            for m in hits
        ]
    }


def mcp_traverse_kinship(member_codes: list[str], relation_step: str, language: str = "hi") -> dict[str, Any]:
    """MCP Tool: Traverse 1 kinship relation step across a batch of member codes."""
    members = db.list_members()
    by_code = {m["member_code"]: m for m in members}
    step = _KIN_STEP_MAP.get(relation_step.lower().strip(), relation_step.lower().strip())
    cur = [by_code[c.strip().upper()] for c in member_codes if c.strip().upper() in by_code]
    grouped: list[dict[str, Any]] = []
    all_nodes: list[dict[str, Any]] = []
    seen: set[str] = set()
    for node in cur:
        nxt, strs = _step_kin_once([node], step, members)
        for x in nxt:
            if x["member_code"] not in seen:
                seen.add(x["member_code"])
                all_nodes.append(x)
        grouped.append(
            {
                "from_code": node["member_code"],
                "from_name": _clean_name(node, language),
                "targets": [{"member_code": x["member_code"], "name": _clean_name(x, language), "gender": x.get("gender", "Male")} for x in nxt],
                "text_values": strs,
            }
        )
    return {
        "step": step,
        "count": len(all_nodes),
        "member_codes": [x["member_code"] for x in all_nodes],
        "names": [_clean_name(x, language) for x in all_nodes],
        "text_values": list(dict.fromkeys(tv for g in grouped for tv in g.get("text_values", []))),
        "grouped": grouped,
    }


def mcp_extract_attributes(member_codes: list[str], fields: list[str], language: str = "hi") -> dict[str, Any]:
    """MCP Tool: Extract structured family attributes for any list of member codes."""
    members = db.list_members()
    by_code = {m["member_code"]: m for m in members}
    is_hi = language in ("hi", "raj", "mwr")
    rows: list[dict[str, Any]] = []
    for c in member_codes:
        m = by_code.get(c.strip().upper())
        if not m:
            continue
        p = by_code.get(m.get("parent_code") or "")
        parent_spouse = ((p.get("spouse_name_hi") if is_hi else p.get("spouse_name")) or p.get("spouse_name") or "") if (p and (p.get("gender") or "Male") == "Male") else ""
        mother = (_clean_name(p, language) if (p and p.get("gender") == "Female") else "") or parent_spouse or m.get("mother_name") or ""
        item: dict[str, Any] = {"member_code": m["member_code"], "name": _clean_name(m, language), "gender": m.get("gender", "Male")}
        for f in fields:
            fl = f.lower().strip()
            if fl in ("spouse", "wife", "husband", "patni", "pati"):
                item["spouse"] = ((m.get("spouse_name_hi") if is_hi else m.get("spouse_name")) or m.get("spouse_name") or "")
            elif fl in ("mobile", "phone", "number"):
                item["mobile"] = m.get("mobile_number") or ""
            elif fl in ("dob", "birth", "birthday"):
                item["dob"] = m.get("date_of_birth") or ""
            elif fl in ("city", "place"):
                item["city"] = m.get("current_city") or m.get("map_place_name") or ""
            elif fl in ("occupation", "job", "business"):
                item["occupation"] = m.get("occupation") or ""
            elif fl in ("generation", "gen"):
                item["generation"] = m.get("generation_title") or f"Gen {m.get('generation', '')}"
            elif fl in ("father", "pita"):
                item["father"] = (m.get("father_name_hi") if is_hi else m.get("father_name")) or m.get("father_name") or ""
            elif fl in ("mother", "mata"):
                item["mother"] = mother
            elif fl in ("inlaws", "sasur", "saas"):
                if m.get("_matched_via_spouse"):
                    sf = (m.get("father_name_hi") if is_hi else m.get("father_name")) or m.get("father_name") or ""
                    sm = mother
                else:
                    sf = m.get("spouse_father_name") or ""
                    sm = m.get("spouse_mother_name") or ""
                item["inlaws"] = f"ससुर: {sf or '-'}, सास: {sm or '-'}" if is_hi else f"Father-in-law: {sf or '-'}, Mother-in-law: {sm or '-'}"
        rows.append(item)
    return {"fields": fields, "items": rows}


def dispatch_mcp_tool(name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """Unified MCP tool dispatcher shared by mcp_server.py and FastAPI /mcp endpoints."""
    args = arguments or {}
    if name == "resolve_person":
        return mcp_resolve_person(
            query=str(args.get("query", "")),
            last_member_code=args.get("last_member_code"),
            language=str(args.get("language", "hi")),
        )
    if name == "traverse_kinship":
        codes = args.get("member_codes") or []
        if isinstance(codes, str):
            codes = [c.strip() for c in codes.split(",") if c.strip()]
        return mcp_traverse_kinship(
            member_codes=codes,
            relation_step=str(args.get("relation_step", "son")),
            language=str(args.get("language", "hi")),
        )
    if name == "extract_member_attributes":
        codes = args.get("member_codes") or []
        if isinstance(codes, str):
            codes = [c.strip() for c in codes.split(",") if c.strip()]
        fields = args.get("fields") or ["spouse"]
        if isinstance(fields, str):
            fields = [f.strip() for f in fields.split(",") if f.strip()]
        return mcp_extract_attributes(
            member_codes=codes,
            fields=fields,
            language=str(args.get("language", "hi")),
        )
    if name == "compute_relation":
        return mcp_compute_relation(
            from_code=str(args.get("from_code", "")),
            to_code=str(args.get("to_code", "")),
            language=str(args.get("language", "hi")),
        )
    if name == "run_n_level_agentic_query":
        res = ask_bhat_assistant(
            question=str(args.get("question", "")),
            language=str(args.get("language", "hi")),
            last_member_code=args.get("last_member_code"),
        )
        return {
            "answer": res["answer"],
            "source": res["source"],
            "focus_member_code": res.get("focus_member_code", ""),
            "highlight_path": res.get("highlight_path", []),
            "agent_trace": res.get("agent_trace", []),
        }
    raise ValueError(f"Unknown MCP tool: {name}")


def _step_label_hi(step: str) -> str:
    return {
        "son": "पुत्र",
        "daughter": "पुत्री",
        "kids": "संतान",
        "brother": "भाई",
        "sister": "बहन",
        "dada": "दादाजी",
        "nana": "नानाजी",
        "pardada": "परदादाजी",
        "father": "पिताजी",
        "mother": "माताजी",
        "paternal_uncle": "चाचा/ताऊजी",
        "paternal_aunt": "बुआजी",
        "mama": "मामाजी",
        "mausi": "मौसीजी",
        "pota": "पोते",
        "poti": "पोती",
        "bhanja": "भांजे",
        "bhanji": "भांजी",
        "bhatija": "भतीजे",
        "bhatiji": "भतीजी",
        "damad": "दामाद",
    }.get(step, step)


def _split_n_level_clauses(q_norm: str) -> list[str]:
    """Split a compound N-level question into sequential sub-clauses while keeping sibling pairs intact."""
    raw = [c.strip() for c in re.split(r"\s*(?:[,;।?]|\b(?:aur|and|tatha|phir)\b|और|तथा|एवं|फिर)\s*", q_norm) if c.strip()]
    if len(raw) <= 1:
        return raw
    merged: list[str] = [raw[0]]
    for seg in raw[1:]:
        words = [w for w in re.findall(r"[\w\u0900-\u097f]+", seg) if w]
        has_pronoun_or_attr = bool(
            re.search(
                r"\b(?:unke|unka|unki|unhe|inke|inka|inki|inhe|their|naam|name|wife|patni|husband|pati|mobile|phone|number|dob|city|kitne|kitni|batao|bachche|kids|pote|poti|father|mother)\b|उनके|उनका|उनकी|इनके|इनका|इनकी|नाम|पत्नी|पति|मोबाइल|नंबर|जन्म|कितने|कितनी|बताओ|बच्चे|संतान|पोते|पोती",
                seg,
            )
        )
        # Keep simple sibling noun phrases together (e.g. 'bete aur betiyan hai')
        if len(words) <= 2 and not has_pronoun_or_attr and not any(k in merged[-1] for k in ("hai", "hain", "है", "हैं", "batao", "बताओ", "kitne", "कितने")):
            merged[-1] = f"{merged[-1]} {seg}".strip()
        else:
            merged.append(seg)
    return merged


def _is_bahi_lineage_request(q: str, mentioned: list[dict[str, Any]]) -> bool:
    """Detect when the user wants a traditional Bahi Bhat lineage narration / introduction."""
    if not mentioned:
        return False
    # 1) Multi-generation "son of / daughter of / के पुत्र" chain or "explain <child> son of <parent>"
    son_of_hits = len(re.findall(r"\b(?:son|daughter)\s+of\b|सुपुत्र|पुत्र\s+श्री|की\s+पुत्री|के\s+पुत्र", q))
    if son_of_hits >= 2:
        return True
    if son_of_hits == 1 and len(mentioned) >= 2 and mentioned[0].get("parent_code") == mentioned[1]["member_code"]:
        return True

    # Explicit attribute questions stay fast & direct rather than switching to full storytelling
    specific_attr_re = re.compile(
        r"\b(mobile|phone|number|contact|dob|birth|birthday|janam|janamdin|wife|patni|husband|pati|spouse|sasur|saas|inlaw|city|address|occupation|job|business|kitne|how\s+many|pote|poti|naati|bhanja|bhanji|bhatija|bhatiji|brothers|sisters|bhai|behen|chacha|bua|mama|rishta|relation)\b"
        r"|मोबाइल|नंबर|फोन|जन्म|पत्नी|पति|जीवनसाथी|ससुर|सास|शहर|व्यवसाय|कितने|पोते|पोती|नाती|भांजा|भांजी|भतीजा|भतीजी|भाई|बहन|चाचा|बुआ|मामा|रिश्ता|संबंध"
    )
    if specific_attr_re.search(q) and not re.search(r"\b(lineage|vanshavali|vanshawali|bahi)\b|वंशावली|बही\s*वाचन", q):
        return False

    # 2) Explicit lineage / vanshavali / Bahi / intro / peedhi-katha keywords
    if re.search(
        r"\b(lineage|vanshavali|vanshawali|vansh|vans|bahi|parichay|explain|story|katha|pedigree|ancestors|ancestry|introduce|intro|lekha|jokha|gungaan|peedhi|doha|chaupai)\b"
        r"|वंशावली|वंश|बही|परिचय|कथा|पूर्वज|इतिहास|सुनाओ|बाँचो|बांचते|वाचन|लेखा|गुणगान|पीढ़ी|पीढ़ियों|दोहा|चौपाई",
        q,
    ):
        return True

    # 3) General "tell me about X / who is X" or bare single-member query
    if len(mentioned) == 1 and re.search(
        r"\b(about|baare\s+mein|bare\s+me|who\s+is|tell\s+me)\b|के\s*बारे|कौन\s*हैं|कौन\s*है", q
    ):
        return True
    if len(mentioned) == 1 and len(q.split()) <= 3 and not re.search(r"\b(father|mother|pita|mata|son|daughter|beta|beti)\b|पिता|माता|बेटा|बेटी", q):
        return True
    return False


def _compose_bahi_lineage_story(
    question: str,
    language: str,
    mentioned: list[dict[str, Any]],
    members: list[dict[str, Any]],
    history: list[dict[str, str]] | None = None,
) -> tuple[str, list[str]]:
    """Compose an authentic Rajasthani Jain Bahi Bhat (बही भाट) narration with ancestor + धर्मपत्नी lineage."""
    by_code = {m["member_code"]: m for m in members}
    target = mentioned[0]

    # If user named a specific ancestor chain (e.g. 'hardik son of rohit ... son of gopi lal ji'),
    # stop at the oldest ancestor mentioned in their prompt; otherwise trace full path from Sugan Mal Ji.
    chain_desc = [target]
    cur = target
    while cur.get("parent_code") and cur["parent_code"] in by_code and len(chain_desc) < 12:
        nxt = by_code[cur["parent_code"]]
        chain_desc.append(nxt)
        cur = nxt

    chain_asc = list(reversed(chain_desc))
    stop_codes = {m["member_code"] for m in mentioned[1:]}
    root_start_idx = 0
    if stop_codes:
        for idx, node in enumerate(chain_asc[:-1]):
            if node["member_code"] in stop_codes:
                root_start_idx = idx
                break
    story_chain = chain_asc[root_start_idx:]
    highlight_codes = [m["member_code"] for m in reversed(story_chain)]

    def _base_hi(m: dict[str, Any]) -> str:
        raw = (m.get("member_name_hi") or m.get("member_name") or "").split("(")[0].strip()
        return re.sub(r"\s*जी\s*$", "", raw).strip()

    def _spouse_hi(m: dict[str, Any]) -> str:
        raw = (m.get("spouse_name_hi") or m.get("spouse_name") or "").split("(")[0].strip()
        return re.sub(r"\s*जी\s*$", "", raw).strip()

    def _hon_hi(m: dict[str, Any], is_last: bool = False) -> str:
        b = _base_hi(m)
        is_fem = (m.get("gender") or "Male").lower() == "female"
        is_young = is_last and int(m.get("offspring_count") or 0) == 0 and not _spouse_hi(m) and int(m.get("generation") or 0) >= 4
        if is_young:
            return f"{'आयुष्मती ' if is_fem else 'चिरंजीवी '}{b}"
        if is_fem:
            return f"श्रीमती {b} जी"
        return f"श्री {b} जी"

    def _sp_hon_hi(sp_str: str, m: dict[str, Any]) -> str:
        if not sp_str:
            return ""
        m_is_fem = (m.get("gender") or "Male").lower() == "female"
        return f"श्री {sp_str} जी" if m_is_fem else f"श्रीमती {sp_str} जी"

    children_of: dict[str, list[dict[str, Any]]] = {}
    for mm in members:
        pc = mm.get("parent_code")
        if pc:
            children_of.setdefault(pc, []).append(mm)

    def _short_nm(m: dict[str, Any]) -> str:
        b = _base_hi(m)
        parts = b.split()
        # Keep short rhythmic first-or-two-word verse name (e.g. 'गोपी', 'लाधू', 'प्रेम चंद', 'रोहित', 'हार्दिक')
        return " ".join(parts[:2]) if len(parts) >= 2 and len(parts[0]) <= 5 and parts[1] not in ("लाल", "मल", "चंद") else (parts[0] if parts else b)

    def _daughters_note(parent_node: dict[str, Any], max_items: int = 3) -> str:
        daughters = [c for c in children_of.get(parent_node["member_code"], []) if (c.get("gender") or "Male") == "Female"]
        if not daughters:
            return ""
        d_names = [f"{_base_hi(d)} जी" for d in daughters[:max_items]]
        if len(daughters) > max_items:
            d_names.append(f"एवं अन्य {len(daughters) - max_items} सुपुत्री")
        married = [d for d in daughters if _spouse_hi(d) or d.get("spouse_father_name") or d.get("current_city")]
        if married:
            d0 = married[0]
            h_sp = _spouse_hi(d0)
            inlaw_parts = []
            if h_sp:
                sfx = " आदि सुप्रतिष्ठित परिवारों" if len(daughters) > 1 else " के सुप्रतिष्ठित परिवार"
                where = f"श्री {h_sp} जी{sfx}"
            elif d0.get("spouse_father_name"):
                where = f"श्री {d0['spouse_father_name']} जी के सुप्रतिष्ठित परिवार"
            elif d0.get("current_city"):
                where = f"{d0['current_city']} के प्रतिष्ठित परिवार"
            else:
                where = "नेक व प्रतिष्ठित परिवार"
            return f"तथा सुपुत्री {', '.join(d_names)} का शुभ विवाह {where} में संपन्न हुआ, और वे दोनों कुलों का मान बढ़ा रही हैं"
        return f"तथा लाडली सुपुत्री {', '.join(d_names)} घर-आंगन की शोभा बढ़ा रही हैं"

    ordinals_hi = ["पहली", "दूसरी", "तीसरी", "चौथी", "पाँचवीं", "छठी", "सातवीं"]
    ordinals_short_hi = ["प्रथम", "दूजी", "तीजी", "चौथी", "पाँचवीं", "छठी", "सातवीं"]
    ordinals_sanskrit_hi = ["प्रथम", "द्वितीय", "तृतीय", "चतुर्थ", "पंचम", "षष्ठ", "सप्तम"]
    gen_count_words = {2: "दो", 3: "तीन", 4: "चार", 5: "पाँच", 6: "छह", 7: "सात"}
    n_gens = len(story_chain)
    gen_count_w = gen_count_words.get(n_gens, str(n_gens))

    q_low = (question or "").lower()
    has_any_spouse = any(_spouse_hi(x) for x in story_chain)

    # Pick authentic Bahi Bhat style cleanly (respecting lekha/doha/chaupai/adinath cues or rotating 9 rich variations)
    if any(k in q_low for k in ("lekha", "jokha", "लेखा")):
        style_idx = 8
    elif any(k in q_low for k in ("chaupai", "चौपाई")):
        style_idx = 7
    elif any(k in q_low for k in ("doha", "kavita", "poem", "verse", "shayari", "दोहा", "कविता", "गुणगान", "gungaan")):
        style_idx = 6 if len(story_chain) >= 3 else 1
    elif any(k in q_low for k in ("adinath", "aashirwad", "आदिनाथ", "आशीर्वाद")):
        style_idx = 3 if (sum(ord(c) for c in q_low) % 2 == 0) else 7
    elif len(story_chain) >= 2:
        seed = sum(ord(ch) for ch in q_low) + (len(history or []) // 2)
        if has_any_spouse and seed % 9 in (0, 4, 6, 7, 8):
            style_idx = (seed % 9)
        else:
            style_idx = seed % 9
    else:
        style_idx = 2

    root = story_chain[0]
    root_hon = _hon_hi(root)
    last = story_chain[-1]
    last_base = _base_hi(last)
    last_hon = _hon_hi(last, is_last=True)
    last_is_fem = (last.get("gender") or "Male").lower() == "female"
    roshan_verb = "कर रही हैं" if last_is_fem else "कर रहे हैं"
    child_lbl = "सुपुत्री" if last_is_fem else "सुपुत्र"

    if len(story_chain) == 1:
        sp = _spouse_hi(last)
        sp_line = f" एवं उनकी धर्मपत्नी {_sp_hon_hi(sp, last)}" if sp else ""
        city_line = f" (निवास: {last['current_city']})" if last.get("current_city") else ""
        return (
            f"श्री जिनेंद्राय नमः... सुणो सा, आज बही खोलकर आपके उज्ज्वल कुल का परिचय सुनाता हूँ।\n"
            f"छाबड़ा खंडेलवाल दिगंबर जैन कुल के गौरव {root_hon}{sp_line}{city_line} इस पावन परंपरा का मान बढ़ा रहे हैं।\n"
            f"तीर्थंकर भगवान की कृपा इस पूरे परिवार पर सदा बनी रहे... जय जिनेंद्र!",
            highlight_codes,
        )

    # Style 6: Grand Peedhi-dar-Peedhi Bahi Katha + Closing Doha Finale
    if style_idx == 6:
        lines = [
            "श्री जिनेंद्राय नमः...",
            f"सुणो सा... आज बही के पन्नों से आपके {gen_count_w} पीढ़ियों के उज्ज्वल इतिहास का गुणगान करता हूँ...",
        ]
        for idx, node in enumerate(story_chain):
            ord_w = ordinals_hi[idx] if idx < len(ordinals_hi) else f"{idx + 1}वीं"
            n_hon = _hon_hi(node, is_last=(idx == len(story_chain) - 1))
            sp = _spouse_hi(node)
            sp_phrase = f", और उनकी धर्मपत्नी... {_sp_hon_hi(sp, node)}" if sp else ""
            if idx == 0:
                lines.append(f"{ord_w} पीढ़ी में हुए धर्मनिष्ठ... {n_hon}{sp_phrase}, जिनसे इस वंश की पावन जड़ें जमीं।")
            elif idx == 1 and idx < len(story_chain) - 1:
                d_note = _daughters_note(node)
                d_tail = f" {d_note}।" if d_note else ""
                lines.append(f"{ord_w} पीढ़ी में कुलदीपक बने... {n_hon}{sp_phrase}, जिन्होंने अपनी नेकी से समाज में कीर्ति रची।{d_tail}")
            elif idx < len(story_chain) - 2:
                d_note = _daughters_note(node)
                nxt_child = story_chain[idx + 1]
                nxt_hon = _hon_hi(nxt_child)
                nxt_lbl = "सुपुत्री" if (nxt_child.get("gender") or "Male") == "Female" else "सुपुत्र"
                lines.append(
                    f"{ord_w} पीढ़ी में आए... {n_hon}{sp_phrase}।\n"
                    f"इनके आंगन में संस्कारों की बगिया महकी...\n"
                    f"जहाँ {nxt_lbl} हुए... {nxt_hon}" + (f", {d_note}।" if d_note else "।")
                )
            elif idx == len(story_chain) - 2:
                lines.append(f"{ord_w} पीढ़ी में... {n_hon}{sp_phrase} ने घर की परंपराओं को संभाला।")
            else:
                sibs = [
                    c for c in children_of.get(story_chain[-2]["member_code"], [])
                    if c["member_code"] != last["member_code"]
                ]
                sib_d = [c for c in sibs if (c.get("gender") or "Male") == "Female"]
                sib_s = [c for c in sibs if (c.get("gender") or "Male") != "Female"]
                sib_parts = []
                if sib_d:
                    sib_parts.append("एवं सुपुत्री " + ", ".join(_base_hi(x) + " जी" for x in sib_d[:2]))
                if sib_s:
                    sib_parts.append("एवं सहोदर " + ", ".join(_base_hi(x) + " जी" for x in sib_s[:2]))
                sib_txt = (" " + " ".join(sib_parts)) if sib_parts else ""
                lines.append(f"और अब {ord_w} पीढ़ी में... इनके {child_lbl} {n_hon}{sib_txt} इस वंश की नई पहचान बन रहे हैं।")

        # Build rhythmic custom 2-couplet Doha at the end
        s_root = _short_nm(story_chain[0])
        s_last = _short_nm(last)
        if len(story_chain) >= 5:
            s2 = _short_nm(story_chain[1])
            s3 = _short_nm(story_chain[2])
            sp3 = _spouse_hi(story_chain[2]).split()[0] if _spouse_hi(story_chain[2]) else "धर्म"
            s4 = _short_nm(story_chain[-2])
            sp4 = _spouse_hi(story_chain[-2]).split()[0] if _spouse_hi(story_chain[-2]) else "कुल"
            doha_l1 = f"{s_root} से {s2} भये, {s3}-{sp3} से प्रीत।"
            doha_l2 = f"{s4}-{sp4} संग, {s_last} गावे गीत।।"
        else:
            doha_l1 = f"{s_root} से परंपरा चली, सजी नेक यह रीत।"
            doha_l2 = f"सदा सुखी परिवार रहे, {s_last} गावे गीत।।"
        any_daughters = any(
            (c.get("gender") or "Male") == "Female"
            for nd in story_chain[:-1]
            for c in children_of.get(nd["member_code"], [])
        )
        doha_l3 = "बेटियां ब्याहीं नेक घर, बढ़ा दोनों कुल मान।" if any_daughters else "नेक संस्कारों से सजे, सदा उज्ज्वल कुल मान।"
        doha_l4 = f"{gen_count_w} पीढ़ी की यह कथा, करे वंश गुणगान।।"
        lines.extend(["दोहा:", doha_l1, doha_l2, doha_l3, doha_l4, "जय जिनेंद्र सा!"])
        return "\n".join(lines), highlight_codes

    # Style 7: Jay Adinath Peedhi Chaupai Verse
    if style_idx == 7:
        lines = ["जय आदिनाथ भगवान की..."]
        praise_tails = ["धर्म-ध्यान के धारी।", "कुल की शान सँवारी।।", "ने घर आंगन महकाया।", "बढ़ाएं गुणों की काया।।"]
        has_d = False
        for idx, node in enumerate(story_chain):
            ord_s = ordinals_short_hi[idx] if idx < len(ordinals_short_hi) else f"{idx + 1}वीं"
            n_hon = _hon_hi(node, is_last=(idx == len(story_chain) - 1))
            sp = _spouse_hi(node)
            if idx == 0:
                lines.append(f"{ord_s} पीढ़ी {n_hon}, धर्म-ध्यान के धारी।")
            elif idx == 1 and idx < len(story_chain) - 1:
                lines.append(f"{ord_s} पीढ़ी {_base_hi(node)} जी, कुल की शान सँवारी।।")
            elif idx == len(story_chain) - 2:
                sp_w = f"{sp.split()[0]} जी गुणवान।" if sp else "कुल-शील गुणवान।"
                lines.append(f"{ord_s} पीढ़ी {_base_hi(node)} जी संग, {sp_w}")
                d_list = [c for c in children_of.get(node["member_code"], []) if (c.get("gender") or "Male") == "Female"]
                if d_list:
                    has_d = True
                    nxt_s = _base_hi(story_chain[idx + 1])
                    lines.append(f"सुपुत्र {nxt_s} संग लाडली बिटिया का, शुभ ब्याह रचाया।।")
            elif idx < len(story_chain) - 1:
                sp_w = f"{sp.split()[0]} जी ने घर महकाया।" if sp else praise_tails[idx % len(praise_tails)]
                lines.append(f"{ord_s} पीढ़ी {_base_hi(node)} संग, {sp_w}")
                d_list = [c for c in children_of.get(node["member_code"], []) if (c.get("gender") or "Male") == "Female"]
                if d_list:
                    has_d = True
                    nxt_s = _base_hi(story_chain[idx + 1])
                    lines.append(f"सुपुत्र {nxt_s} संग लाडली बिटिया का, शुभ ब्याह रचाया।।")
            else:
                lines.append(f"{ord_s} पीढ़ी {_base_hi(node)} जी से, रोशन कुल की शान।।")
        d_bless = "और बेटियों का सौभाग्य सदा अटल रहे।" if has_d else "और हर पीढ़ी में सुख-शांति अटल रहे।"
        lines.append(f"सुणो सा... यह {gen_count_w} पीढ़ियों की बेल यूं ही सदा हरी-भरी रहे, {d_bless} जय जिनेंद्र!")
        return "\n".join(lines), highlight_codes

    # Style 8: Formal Bahi Lekha-Jokha Register
    if style_idx == 8:
        lines = [
            "श्री जिनेंद्राय नमः...",
            f"आज बही बांचते हुए {gen_count_w} पीढ़ियों का लेखा-जोखा प्रस्तुत है।",
        ]
        for idx, node in enumerate(story_chain):
            ord_sk = ordinals_sanskrit_hi[idx] if idx < len(ordinals_sanskrit_hi) else f"{idx + 1}"
            n_hon = _hon_hi(node, is_last=(idx == len(story_chain) - 1))
            sp = _spouse_hi(node)
            sp_seg = f" एवं धर्मपत्नी {_sp_hon_hi(sp, node)}" if sp else ""
            if idx == 0:
                lines.append(f"पीढ़ी {ord_sk} में {n_hon}{sp_seg} हुए।")
            elif idx < len(story_chain) - 2:
                d_note = _daughters_note(node)
                if d_note:
                    nxt = story_chain[idx + 1]
                    lines.append(f"पीढ़ी {ord_sk} में {n_hon}{sp_seg} के घर... सुपुत्र {_hon_hi(nxt)} का जन्म हुआ, {d_note}।")
                else:
                    lines.append(f"पीढ़ी {ord_sk} में {n_hon}{sp_seg} ने वंश बढ़ाया।")
            elif idx == len(story_chain) - 2:
                lines.append(f"पीढ़ी {ord_sk} में {n_hon}{sp_seg} ने कुल की रीत निभाई।")
            else:
                lines.append(f"और अब पीढ़ी {ord_sk} में... {n_hon}{sp_seg} इस परिवार के भविष्य का उजाला हैं।")
        lines.append("ईश्वर की कृपा से इस परिवार के सभी बेटे-बेटियां सदा सुखी और समृद्ध रहें। बोलिए श्री जिनेंद्र भगवान की जय!")
        return "\n".join(lines), highlight_codes

    # Style 1: Poetic Doha / Chhand Verse
    if style_idx == 1:
        mid_couplets = [
            "नेक संस्कारी {h}, बढ़ा गए कुल मान।",
            "धर्म-कर्म के धनी {h}, रचा गए यश गान।।",
            "सद्गुणों के पुंज {h}, पाया जग सम्मान।",
        ]
        lines = ["श्री जिनेंद्राय नमः..."]
        lines.append(f"{root_hon} से चली, उज्ज्वल कुल की रीत।")
        if len(story_chain) >= 3:
            lines.append(f"{_hon_hi(story_chain[1])} ने बढ़ाई, घर-आंगन की प्रीत।।")
        for m_i, mid in enumerate(story_chain[2:-1]):
            lines.append(mid_couplets[m_i % len(mid_couplets)].format(h=_hon_hi(mid)))
        parent_last = story_chain[-2]
        child_conn = "की" if last_is_fem else "के"
        lines.append(f"{_hon_hi(parent_last)} {child_conn} {child_lbl} {last_hon}, रोशन करें कुल-आन।।")
        lines.append("सुणो सा... यह वंश बेल यूं ही सदा हरी-भरी रहे। जय जिनेंद्र!")
        return "\n".join(lines), highlight_codes

    # Style 2 & 5: Bahi Panna Crisp Family Introduction (with or without Dharma-Patni)
    if style_idx in (2, 5):
        with_sp = (style_idx == 5) or has_any_spouse
        seg_texts: list[str] = []
        for idx, node in enumerate(story_chain):
            if idx == 0:
                sp = _spouse_hi(node) if with_sp else ""
                seg = f"{_hon_hi(node)}" + (f" एवं धर्मपत्नी {_sp_hon_hi(sp, node)}" if sp else "")
                seg_texts.append(f"{seg} के वंश में")
            elif idx < len(story_chain) - 1:
                sp = _spouse_hi(node) if with_sp else ""
                rel_w = "उनकी सुपुत्री" if (node.get("gender") or "Male") == "Female" else ("उनके सुपुत्र" if idx == 1 else "फिर उनके सुपुत्र")
                seg = f"{rel_w} {_hon_hi(node)}" + (f" एवं धर्मपत्नी {_sp_hon_hi(sp, node)}" if sp else "")
                seg_texts.append(seg)
            else:
                sp = _spouse_hi(node) if with_sp else ""
                sp_end = f" (धर्मपत्नी: {_sp_hon_hi(sp, node)})" if sp else ""
                seg_texts.append(f"और अब वर्तमान पीढ़ी के कुलदीपक हैं... {last_hon}{sp_end}।")
        intro = "जय जिनेंद्र सा... बही के पन्नों से आपके कुल का परिचय।\n"
        body = "... ".join(seg_texts[:-1]) + "... " + seg_texts[-1]
        closing = (
            "तीर्थंकर भगवान की कृपा इस पूरे परिवार पर सदा बनी रहे।"
            if with_sp
            else "ईश्वर इस वंश को सदा सुखी और समृद्ध रखे... जय जिनेंद्र!"
        )
        return f"{intro}{body}\n{closing}", highlight_codes

    # Style 3: Shree Adinath Bhagwan Blessing Narration
    if style_idx == 3:
        mids = story_chain[1:-1]
        mid_str = ", ".join(_hon_hi(x) for x in mids)
        parent_last = _hon_hi(story_chain[-2])
        return (
            f"श्री आदिनाथ भगवान की जय...\n"
            f"आज के इस शुभ अवसर पर बही वाचन करते हुए बड़ा हर्ष हो रहा है। "
            f"धर्मनिष्ठ {root_hon} की इस पावन परंपरा को {mid_str} ने अपने संस्कारों से सींचा है। "
            f"और आज {parent_last} के {child_lbl}... {last_hon} इस विरासत को आगे बढ़ा रहे हैं।\n"
            f"तीर्थंकर भगवान की कृपा इस परिवार पर सदा बनी रहे... जय जिनेंद्र!",
            highlight_codes,
        )

    # Style 0 & 4 (Signature Rajasthani Bahi Bhat Storytelling — with & without Dharma-Patni)
    include_spouses = (style_idx == 4) or has_any_spouse
    lines = ["श्री जिनेंद्राय नमः... सुणो सा, आज बही खोलकर आपके उज्ज्वल कुल की वंशावली सुनाता हूँ।"]
    sp_root = _spouse_hi(root) if include_spouses else ""
    root_sp_clause = f" एवं उनकी धर्मपत्नी {_sp_hon_hi(sp_root, root)}" if sp_root else ""
    lines.append(f"इस वंश के आधार स्तंभ हुए धर्मनिष्ठ... {root_hon}{root_sp_clause}।")

    praise_phrases = [
        ("उनके कुलदीपक सुपुत्र हुए...", "जिन्होंने परिवार का मान बढ़ाया", "और उनकी धर्मपत्नी, कुल की शोभा बढ़ाने वाली..."),
        ("उनके सुपुत्र हुए नेक और संस्कारी...", "", "और उनकी धर्मपत्नी, कुल की शोभा बढ़ाने वाली..."),
        ("उनकी परंपरा को आगे बढ़ाने वाले सुपुत्र हुए...", "", "और उनकी धर्मपत्नी, घर-आंगन को संस्कारों से सींचने वाली..."),
    ]
    spouse_praises = [
        "और उनकी धर्मपत्नी, कुल की शोभा बढ़ाने वाली...",
        "और उनकी धर्मपत्नी, घर-आंगन को संस्कारों से सींचने वाली...",
    ]

    for idx in range(1, len(story_chain) - 1):
        node = story_chain[idx]
        n_hon = _hon_hi(node)
        sp = _spouse_hi(node) if include_spouses else ""
        is_fem = (node.get("gender") or "Male").lower() == "female"
        lead = (
            ("उनकी संस्कारी सुपुत्री हुईं..." if is_fem else praise_phrases[min(idx - 1, len(praise_phrases) - 1)][0])
        )
        tail = ", जिन्होंने परिवार का मान बढ़ाया" if idx == 1 else ""
        sp_txt = ""
        if sp:
            sp_h = _sp_hon_hi(sp, node)
            sp_intro = " एवं उनके जीवनसाथी..." if is_fem else f" {spouse_praises[(idx - 1) % len(spouse_praises)]}"
            sp_txt = f"...{sp_intro} {sp_h}"
        if idx == 1 and not sp:
            lines.append(f"{lead} {n_hon}{tail}।")
        else:
            lines.append(f"{lead} {n_hon}{sp_txt}।")

    parent_node = story_chain[-2]
    p_hon = _hon_hi(parent_node)
    p_sp = _spouse_hi(parent_node) if include_spouses else ""
    both_parents = f"{p_hon} एवं {_sp_hon_hi(p_sp, parent_node)}" if p_sp else p_hon
    last_sp = _spouse_hi(last) if include_spouses else ""
    last_sp_txt = f" एवं उनकी धर्मपत्नी {_sp_hon_hi(last_sp, last)}" if last_sp else ""
    child_conn = "की" if last_is_fem else "के"
    lines.append(f"और अब... {both_parents} {child_conn} {child_lbl}... {last_hon}{last_sp_txt} इस कुल का नाम रोशन {roshan_verb}।")
    lines.append(f"{root_hon} से चली यह बेल आज {last_base} तक पहुंची है। ईश्वर करे यह वंश सदा फलता-फूलता रहे... जय जिनेंद्र!")
    return "\n".join(lines), highlight_codes


def _run_n_level_agentic_query(
    question: str,
    language: str,
    members: list[dict[str, Any]],
    last_member_code: str | None = None,
    history: list[dict[str, str]] | None = None,
    user_id: str = "guest",
) -> tuple[str, list[str], list[dict[str, Any]]] | None:
    """Decompose and execute N-level compound kinship/attribute queries using MCP graph tools."""
    q_norm = _normalize_hinglish_typos(question)
    mentioned_pre = _resolve_session_member(
        question, members, last_member_code=last_member_code, history=history, user_id=user_id
    )
    if _is_bahi_lineage_request(q_norm, mentioned_pre):
        return None
    if any(k in q_norm for k in ("rishta", "relation", "related", "आपस", "रिश्ता", "रिश्ते", "संबंध")):
        return None
    if re.search(r"\b(bhanja|bhanji|bhanje|bhatija|bhatiji)\b|भांजा|भांजे|भांजी|भतीजा|भतीजी", q_norm) and not re.search(r"\b(mobile|phone|wife|husband|naam|unke|unki|their)\b|मोबाइल|नंबर|पत्नी|पति|उनके|उनकी", q_norm):
        return None

    clauses = _split_n_level_clauses(q_norm)
    mentioned = _resolve_session_member(
        question, members, last_member_code=last_member_code, history=history, user_id=user_id
    )
    if not mentioned:
        return None

    child_intro_drop_son = False
    if len(mentioned) >= 2 and mentioned[1].get("parent_code") == mentioned[0]["member_code"] and re.search(r"\b(beta|beti|putra|putri|son|daughter)\b|बेटा|बेटी|पुत्र|पुत्री", q_norm):
        mentioned = [mentioned[1]]
        child_intro_drop_son = True

    if len(clauses) < 2 and not child_intro_drop_son:
        return None

    is_hi = language in ("hi", "raj", "mwr")
    root = mentioned[0]
    multi_subjects = len(mentioned) >= 2 and not re.search(r"\b(unke|unka|unki|their)\b|उनके|उनका|उनकी", clauses[0])
    if multi_subjects and len(mentioned) == 2 and mentioned[0].get("member_name", "").split()[0] == mentioned[1].get("member_name", "").split()[0]:
        multi_subjects = False
        mentioned = [mentioned[0]]

    by_code = {m["member_code"]: m for m in members}
    cursor: list[dict[str, Any]] = list(mentioned) if multi_subjects else [root]
    highlight_codes: list[str] = [x["member_code"] for x in cursor[:6]]
    trace: list[dict[str, Any]] = [{"tool": "resolve_person", "args": {"query": question[:60]}, "codes": list(highlight_codes)}]
    parts: list[str] = []
    last_listed_names = False
    made_tool_progress = False

    for c_idx, clause in enumerate(clauses):
        # 1) Extract traversal steps in clause (skip intro descriptors placed BEFORE target name in Devanagari/Hindi like 'रा मोटा बेटा मिथुन जी री पत्नी')
        root_hi_s = (root.get("member_name_hi") or "").lower().split("(")[0].replace(" जी", "").strip()
        root_en_s = (root.get("member_name") or "").lower().split("(")[0].strip()
        root_in_clause_pos = -1
        for nm_cand in (root_hi_s, root_en_s, root_en_s.split()[0] if root_en_s else ""):
            if nm_cand and len(nm_cand) >= 3 and nm_cand in clause:
                root_in_clause_pos = clause.find(nm_cand)
                break
        raw_steps = []
        for km in _KIN_STEP_RE.finditer(clause):
            k_word = km.group(1).lower()
            if k_word not in _KIN_STEP_MAP:
                continue
            if root_in_clause_pos != -1 and km.end() <= root_in_clause_pos and not re.search(r"\bof\b", clause):
                continue
            raw_steps.append(_KIN_STEP_MAP[k_word])
        if child_intro_drop_son:
            raw_steps = [s for s in raw_steps if s not in ("son", "daughter")]
        trav_steps = [s for s in raw_steps if s in _TRAVERSAL_STEPS]
        # Combine 'son' + 'daughter' in same clause into 'kids' unless explicitly asking both separately via 'damad'
        if "son" in trav_steps and "daughter" in trav_steps:
            trav_steps = ["kids"] + [s for s in trav_steps if s not in ("son", "daughter")]
        # Collapse duplicate consecutive steps
        dedup_steps: list[str] = []
        for s in trav_steps:
            if not dedup_steps or dedup_steps[-1] != s:
                dedup_steps.append(s)

        # 2) Detect attribute requests in clause (supports Hindi singular + plural forms like पत्नियों/पतियों)
        attr_fields: list[str] = []
        if re.search(r"\b(?:wife|wives|patni|patniyon|patniya|biwi|husband|husbands|pati|spouse)\b|पत्नी|पत्नियों|पत्नि|पति|पतियों|जीवनसाथी", clause):
            attr_fields.append("spouse")
        if re.search(r"\b(?:sasur|saas|inlaws?)\b|ससुर|सास", clause):
            attr_fields.append("inlaws")
        if re.search(r"\b(?:mobile|phone|number|contact)\b|मोबाइल|नंबर|फोन", clause):
            attr_fields.append("mobile")
        if re.search(r"\b(?:dob|birth|birthday|janam|janamdin)\b|जन्म|जन्मदिन", clause):
            attr_fields.append("dob")
        if re.search(r"\b(?:city|village|place)\b|शहर|गांव", clause):
            attr_fields.append("city")
        if re.search(r"\b(?:occupation|job|business|work|vyavsay)\b|व्यवसाय|काम", clause):
            attr_fields.append("occupation")
        if re.search(r"\b(?:generation|peedhi|pidhi)\b|पीढ़ी", clause):
            attr_fields.append("generation")
        if attr_fields and "spouse" in attr_fields and "inlaws" in attr_fields:
            attr_fields = [f for f in attr_fields if f != "spouse"]
        asks_name_only = bool(re.search(r"\b(?:naam|name|names|kaun|kon)\b|नाम|कौन", clause)) and not dedup_steps and not attr_fields

        if not dedup_steps and not attr_fields and not asks_name_only:
            continue

        has_backref = bool(re.search(r"\b(?:unke|unka|unki|unhe|inke|inka|inki|inhe|their|sabhi)\b|उनके|उनका|उनकी|उन्हें|इनके|इनका|इनकी|इन्हें|जिनके|सभी|तीनों", clause))
        if c_idx > 0 and not has_backref:
            cursor = list(mentioned) if multi_subjects else [root]

        # Execute traversal hops across active cursor
        if dedup_steps:
            prev_len = len(cursor)
            for st_idx, st in enumerate(dedup_steps):
                res = mcp_traverse_kinship([x["member_code"] for x in cursor], st, language=language)
                trace.append({"tool": "traverse_kinship", "args": {"step": st, "from_count": len(cursor)}, "out_count": res["count"], "codes": res["member_codes"]})
                new_cursor = [by_code[c] for c in res["member_codes"] if c in by_code]
                is_final_hop = st_idx == len(dedup_steps) - 1
                if is_final_hop or len(dedup_steps) >= 2:
                    subj_name = _clean_name(cursor[0], language) if len(cursor) == 1 else ""
                    lbl_hi = _step_label_hi(st)
                    text_vals = res.get("text_values") or []
                    if res["count"] == 0 and text_vals:
                        txt = f"{subj_name + ' के ' if subj_name else ''}{lbl_hi}: {', '.join(text_vals)}।" if is_hi else f"{st}: {', '.join(text_vals)}."
                        parts.append(txt)
                    elif res["count"] == 0:
                        txt = f"{subj_name + ' के ' if subj_name else ''}कोई {lbl_hi} नहीं है (0)।" if is_hi else f"0 {st} found."
                        parts.append(txt)
                    elif prev_len > 1 and any(len(g["targets"]) > 0 for g in res["grouped"]):
                        grp_txts = [
                            f"{g['from_name']} ({', '.join(t['name'] for t in g['targets'])})"
                            for g in res["grouped"]
                            if g["targets"]
                        ]
                        txt = f"{lbl_hi} ({res['count']}): " + ", ".join(grp_txts) + "।"
                        parts.append(txt)
                    else:
                        names_str = ", ".join(res["names"])
                        if is_hi:
                            txt = f"{subj_name + ' के ' if subj_name else ''}{res['count']} {lbl_hi} हैं: {names_str}।"
                        else:
                            txt = f"{subj_name + ': ' if subj_name else ''}{res['count']} {st}: {names_str}."
                        parts.append(txt)
                    last_listed_names = res["count"] > 0
                if not (len(dedup_steps) >= 2 and not is_final_hop):
                    if new_cursor:
                        cursor = new_cursor
                    highlight_codes.extend(res["member_codes"][:8])
                made_tool_progress = True
                if not cursor:
                    break

        elif asks_name_only and cursor:
            if not last_listed_names:
                parts.append(", ".join(_clean_name(x, language) for x in cursor) + ("।" if is_hi else "."))
                last_listed_names = True
            made_tool_progress = True

        # Extract requested attributes for every member in active cursor
        if attr_fields and cursor:
            inlaw_only = attr_fields == ["inlaws"] and len(cursor) == 1 and cursor[0].get("_matched_via_spouse")
            if inlaw_only:
                m0 = cursor[0]
                by_c = {mm["member_code"]: mm for mm in members}
                p0 = by_c.get(m0.get("parent_code") or "")
                sf = (m0.get("father_name_hi") if is_hi else m0.get("father_name")) or m0.get("father_name") or ""
                sm = ((p0.get("spouse_name_hi") if is_hi else p0.get("spouse_name")) or p0.get("spouse_name") or "") if p0 else (m0.get("mother_name") or "")
                sp_nm = _clean_name(m0, language)
                parts.append(f"{sp_nm} जी के ससुर जी {sf} और सास जी {sm or '-'} हैं।" if is_hi else f"{sp_nm}'s father-in-law is {sf} and mother-in-law is {sm or '-'}.")
                made_tool_progress = True
                continue
            attr_res = mcp_extract_attributes([x["member_code"] for x in cursor], attr_fields, language=language)
            trace.append({"tool": "extract_member_attributes", "args": {"fields": attr_fields, "count": len(cursor)}, "items": attr_res["items"]})
            for fld in attr_fields:
                pairs = []
                for it in attr_res["items"]:
                    val = it.get(fld) or ("दर्ज नहीं" if is_hi else "N/A")
                    pairs.append(f"{it['name']} ({val})")
                if len(attr_res["items"]) == 1:
                    it0 = attr_res["items"][0]
                    val0 = it0.get(fld) or ("दर्ज नहीं" if is_hi else "N/A")
                    if fld == "dob" and val0 and re.match(r"^\d{4}-\d{2}-\d{2}$", str(val0)):
                        _y, _m, _d = str(val0).split("-")
                        val0 = f"{_d}-{_m}-{_y}"
                    if is_hi:
                        if fld == "spouse":
                            rel_t = "पत्नी" if it0.get("gender", "Male") == "Male" else "पति"
                            parts.append(f"जी हाँ, {it0['name']} जी की {rel_t} {val0} हैं।" if fld == "spouse" and it0.get("gender", "Male") == "Male" else f"जी हाँ, {it0['name']} जी के पति {val0} हैं।")
                        elif fld == "dob":
                            parts.append(f"{it0['name']} जी की जन्मतिथि {val0} है।")
                        elif fld == "mobile":
                            parts.append(f"{it0['name']} जी का मोबाइल नंबर {val0} है।")
                        elif fld == "city":
                            parts.append(f"{it0['name']} जी वर्तमान में {val0} से संबंधित हैं।")
                        elif fld == "occupation":
                            parts.append(f"{it0['name']} जी का व्यवसाय {val0} है।")
                        elif fld == "generation":
                            parts.append(f"{it0['name']} जी {val0} में हैं।")
                        else:
                            parts.append(f"{it0['name']} जी की ससुराल: {val0}।")
                    else:
                        parts.append(f"{it0['name']}'s {fld} is {val0}.")
                else:
                    fld_lbl = {"spouse": "जीवनसाथी", "mobile": "मोबाइल नंबर", "dob": "जन्म तिथि", "city": "शहर", "occupation": "व्यवसाय", "generation": "पीढ़ी", "inlaws": "ससुराल"}.get(fld, fld)
                    if fld == "spouse":
                        genders = {it.get("gender", "Male") for it in attr_res["items"]}
                        if genders == {"Male"}:
                            fld_lbl = "पत्नी" if is_hi else "Wife"
                        elif genders == {"Female"}:
                            fld_lbl = "पति" if is_hi else "Husband"
                    parts.append(f"{fld_lbl}: " + ", ".join(pairs) + ("।" if is_hi else "."))
            last_listed_names = False
            made_tool_progress = True

    if not made_tool_progress or not parts or len(trace) <= 1:
        return None
    uniq_hl = list(dict.fromkeys(highlight_codes))
    return " ".join(parts).strip(), uniq_hl, trace


def _answer_indian_kinship_question(
    question: str,
    language: str,
    members: list[dict[str, Any]],
    last_member_code: str | None = None,
    history: list[dict[str, str]] | None = None,
    user_id: str = "guest",
) -> tuple[str, list[str]] | None:
    """Deterministically answer Indian kinship, 2-member rishta, multi-hop chains, & attribute queries."""
    q = _normalize_hinglish_typos(question)
    mentioned = _resolve_session_member(
        question, members, last_member_code=last_member_code, history=history, user_id=user_id
    )
    if not mentioned:
        rule_ans = _answer_general_hindi_kinship_rule(q, language)
        if rule_ans:
            return rule_ans, []
        return None

    # 0) Bahi Bhat lineage storytelling (e.g. 'hardik son of rohit son of prem chand ...', 'हार्दिक की वंशावली', 'about Hardik')
    if _is_bahi_lineage_request(q, mentioned):
        return _compose_bahi_lineage_story(question, language, mentioned, members, history=history)

    # 0.5) Explicit 2- or 3-member relationship question (requires actual relation keywords)
    if len(mentioned) >= 2 and any(k in q for k in ("rishta", "relation", "related", "connect", "path", "kadi", "lagta", "lagti", "lagte", "लगता", "लगती", "लगते", "रिश्ता", "रिश्ते", "संबंध", "आपस")):
        try:
            if len(mentioned) >= 3:
                anchor = mentioned[-1]
                rels = []
                hl: list[str] = []
                for tgt in mentioned[:-1]:
                    r = db.compute_relation_path(anchor["member_code"], tgt["member_code"], language=language)
                    rels.append(r["summary"])
                    hl.extend(r.get("path_codes", []))
                return " | ".join(rels), list(dict.fromkeys(hl))
            a, b = mentioned[0], mentioned[1]
            rel = db.compute_relation_path(a["member_code"], b["member_code"], language=language)
            return rel["summary"], rel.get("path_codes", [])
        except Exception:
            pass

    m = mentioned[0]
    chain_ans = _resolve_kinship_chain(q, m, members, language)
    if chain_ans:
        return chain_ans
    kin = _compute_kinship_map(m, members)
    name = _clean_name(m, language)
    is_hi = language in ("hi", "raj", "mwr")

    def _join(lst: list[dict[str, Any]]) -> str:
        return ", ".join(_clean_name(x, language) for x in lst)

    def _has(en_words: tuple[str, ...], hi_words: tuple[str, ...] = ()) -> bool:
        if en_words and re.search(rf"\b(?:{'|'.join(re.escape(w) for w in en_words)})\b", q):
            return True
        return bool(hi_words and any(w in q for w in hi_words))

    def _count_reply(count_hi: str, count_hg: str, count_en: str, lst: list[dict[str, Any]], label_hi: str, label_hg: str, label_en: str) -> str:
        names = _join(lst)
        n = len(lst)
        if is_hi:
            return f"{name} के {n} {label_hi} हैं: {names}।" if n else f"{name} के कोई {label_hi} नहीं है (0)।"
        if language == "hinglish":
            return f"{name} ke {n} {label_hg} hain: {names}." if n else f"{name} ke abhi koi {label_hg} nahi hain (0)."
        return f"{name} has {n} {label_en}: {names}." if n else f"{name} has 0 {label_en}."

    # 1) Great-grandfather (Pardada)
    if _has(("pardada", "pardadaji", "great grandfather"), ("परदादा",)):
        ggp = kin["great_grandparent"]
        if ggp:
            gn = _clean_name(ggp, language)
            ans = f"{name} के परदादाजी {gn} हैं।" if is_hi else (f"{name} ke Pardada Ji {gn} hain." if language == "hinglish" else f"{name}'s great-grandfather is {gn}.")
            return ans, [m["member_code"], ggp["member_code"]]
        ans = f"{name} के परदादाजी बही में दर्ज नहीं हैं।" if is_hi else f"No great-grandfather is recorded above {name}."
        return ans, [m["member_code"]]

    # 2) Grandfather / Grandmother (Dada, Dadi, Nana, Nani)
    wants_dada = _has(("dada", "dadaji", "grandfather"), ("दादा", "दादाजी"))
    wants_dadi = _has(("dadi", "dadiji", "grandmother"), ("दादी", "दादीजी"))
    wants_nana = _has(("nana", "nanaji"), ("नाना", "नानाजी"))
    wants_nani = _has(("nani", "naniji"), ("नानी", "नानीजी"))
    if wants_dada or wants_dadi or wants_nana or wants_nani:
        gp = kin["grandparent"]
        p = kin["parent"]
        if not gp:
            ans = f"{name} प्रारंभिक पीढ़ी में हैं, इसलिए दादाजी/नानाजी दर्ज नहीं हैं।" if is_hi else f"{name} is at the top generation, so no grandfather is recorded."
            return ans, [m["member_code"]]
        gp_name = _clean_name(gp, language)
        p_name = _clean_name(p, language) if p else ""
        is_maternal = p and p.get("gender") == "Female"
        if is_maternal or wants_nana or wants_nani:
            ans = (
                f"{name} के नानाजी (माता {p_name} की तरफ से) {gp_name} हैं।"
                if is_hi
                else (f"{name} ke Nanaji (maternal side) {gp_name} hain." if language == "hinglish" else f"{name}'s maternal grandfather side connects to {gp_name}.")
            )
            return ans, [m["member_code"]] + ([p["member_code"]] if p else []) + [gp["member_code"]]

        dadi = (gp.get("spouse_name_hi") if is_hi else gp.get("spouse_name")) or gp.get("spouse_name") or ""
        if wants_dadi and not wants_dada:
            ans = (
                f"{name} की दादीजी {dadi} हैं।"
                if (is_hi and dadi)
                else (f"{name} ki Dadi Ji {dadi} hain." if (language == "hinglish" and dadi) else (f"{name}'s grandmother is {dadi}." if dadi else f"{name} की दादीजी का नाम अलग से दर्ज नहीं है (दादाजी: {gp_name})।"))
            )
        elif wants_dada and not wants_dadi:
            ans = f"{name} के दादाजी {gp_name} हैं।" if is_hi else (f"{name} ke Dada Ji {gp_name} hain." if language == "hinglish" else f"{name}'s grandfather (Dada Ji) is {gp_name}.")
        else:
            dadi_part = (f" और दादीजी {dadi}" if is_hi else f" / Dadi Ji: {dadi}") if dadi else ""
            ans = f"{name} के दादाजी {gp_name}{dadi_part} हैं।" if is_hi else f"{name}'s Dada Ji is {gp_name}{dadi_part}."
        return ans, [m["member_code"]] + ([p["member_code"]] if p else []) + [gp["member_code"]]

    # 3) Grandchildren (Pote vs Poti vs Naati/Dhevta vs General)
    wants_pote = _has(("pote", "potte", "pota", "poton", "potto", "grandson", "grandsons"), ("पोते", "पोता", "पोतों"))
    wants_poti = _has(("poti", "potiyan", "potiyo", "granddaughter", "granddaughters"), ("पोती", "पोतियाँ"))
    wants_naati = _has(("naati", "nati", "naatin", "natin", "dhevta", "dhevti", "dohta", "dohti"), ("नाती", "नातिन", "धेवता", "धेवती", "दोहिता", "दोहिती"))
    wants_all_gc = _has(("grandchildren", "grandkids"), ())
    if wants_pote or wants_poti or wants_naati or wants_all_gc:
        pote, poti, dh, dht = kin["pote"], kin["poti"], kin["dhevta"], kin["dhevti"]
        if wants_pote and not (wants_poti or wants_naati or wants_all_gc):
            return _count_reply("", "", "", pote, "पोते", "pote", "grandsons"), [m["member_code"]] + [x["member_code"] for x in pote[:6]]
        if wants_poti and not (wants_pote or wants_naati or wants_all_gc):
            return _count_reply("", "", "", poti, "पोती", "poti", "granddaughters"), [m["member_code"]] + [x["member_code"] for x in poti[:6]]
        if wants_naati and not (wants_pote or wants_poti or wants_all_gc):
            all_dh = dh + dht
            return _count_reply("", "", "", all_dh, "नाती/धेवते", "naati/dhevte", "maternal grandchildren"), [m["member_code"]] + [x["member_code"] for x in all_dh[:6]]
        all_gc = kin["all_grandchildren"]
        ans = f"{name} के कुल {len(all_gc)} पोते-पोती/नाती हैं: {_join(all_gc) or 'कोई नहीं'}।" if is_hi else f"{name} has {len(all_gc)} grandchildren: {_join(all_gc) or 'none'}."
        return ans, [m["member_code"]] + [x["member_code"] for x in all_gc[:6]]

    # 4) Sister's kids (Bhanji vs Bhanja) & Brother's kids (Bhatija vs Bhatiji)
    wants_bhanji = _has(("bhanji", "bhanjiya", "bhanjiyan"), ("भांजी", "भांजियाँ"))
    wants_bhanja = _has(("bhanja", "bhanje"), ("भांजा", "भांजे"))
    wants_bhatija = _has(("bhatija", "bhatije"), ("भतीजा", "भतीजे"))
    wants_bhatiji = _has(("bhatiji", "bhatijiya"), ("भतीजी",))
    wants_niece_nephew = _has(("niece", "nieces", "nephew", "nephews"), ())
    if wants_bhanji or wants_bhanja or wants_bhatija or wants_bhatiji or wants_niece_nephew:
        bj, bji = kin["bhanja"], kin["bhanji"]
        bt, bti = kin["bhatija"], kin["bhatiji"]
        if wants_bhanji and not (wants_bhanja or wants_bhatija or wants_bhatiji):
            return _count_reply("", "", "", bji, "भांजी", "bhanji", "bhanji (sister's daughters)"), [m["member_code"]] + [x["member_code"] for x in bji[:6]]
        if wants_bhanja and not (wants_bhanji or wants_bhatija or wants_bhatiji):
            return _count_reply("", "", "", bj, "भांजे", "bhanje", "bhanja (sister's sons)"), [m["member_code"]] + [x["member_code"] for x in bj[:6]]
        if wants_bhatija and not (wants_bhatiji or wants_bhanja or wants_bhanji):
            return _count_reply("", "", "", bt, "भतीजे", "bhatije", "bhatija (brother's sons)"), [m["member_code"]] + [x["member_code"] for x in bt[:6]]
        if wants_bhatiji and not (wants_bhatija or wants_bhanja or wants_bhanji):
            return _count_reply("", "", "", bti, "भतीजी", "bhatiji", "bhatiji (brother's daughters)"), [m["member_code"]] + [x["member_code"] for x in bti[:6]]
        if wants_bhanji and wants_bhanja:
            comb = bji + bj
            ans = f"{name} के {len(bj)} भांजे ({_join(bj) or '0'}) और {len(bji)} भांजी ({_join(bji) or '0'}) हैं।" if is_hi else f"{name} has {len(bj)} bhanja and {len(bji)} bhanji."
            return ans, [m["member_code"]] + [x["member_code"] for x in comb[:6]]
        comb = bt + bti + bj + bji
        ans = f"{name} के {len(bt)} भतीजे, {len(bti)} भतीजी, {len(bj)} भांजे व {len(bji)} भांजी हैं: {_join(comb) or 'कोई नहीं'}।" if is_hi else f"{name}: {len(bt)} bhatija, {len(bti)} bhatiji, {len(bj)} bhanja, {len(bji)} bhanji."
        return ans, [m["member_code"]] + [x["member_code"] for x in comb[:6]]

    # 5) Children (Son vs Daughter vs All Kids / Family)
    wants_son = _has(("son", "sons", "beta", "bete", "beto", "putra", "ladka", "ladke"), ("बेटा", "बेटे", "बेटों", "पुत्र", "लड़का"))
    wants_daughter = _has(("daughter", "daughters", "beti", "betiyan", "betiyon", "betiyo", "putri", "ladki"), ("बेटी", "बेटियाँ", "बेटियां", "बेटियों", "पुत्री", "लड़की"))
    wants_all_kids = _has(("children", "kids", "bachche", "bachcho", "bache", "santaan", "santan", "aulad", "parivar", "family"), ("बच्चे", "बच्चों", "संतान", "संतानों", "औलाद", "परिवार"))
    if wants_son or wants_daughter or wants_all_kids:
        sons, daughters = kin["sons"], kin["daughters"]
        if wants_son and not (wants_daughter or wants_all_kids):
            return _count_reply("", "", "", sons, "पुत्र", "bete (son)", "son(s)"), [m["member_code"]] + [x["member_code"] for x in sons[:6]]
        if wants_daughter and not (wants_son or wants_all_kids):
            return _count_reply("", "", "", daughters, "पुत्री", "beti (daughter)", "daughter(s)"), [m["member_code"]] + [x["member_code"] for x in daughters[:6]]
        kids = kin["kids"]
        if not kids:
            ans = f"{name} की कोई संतान बही में दर्ज नहीं है (0)।" if is_hi else f"{name} has 0 children recorded."
            return ans, [m["member_code"]]
        ans = (
            f"{name} के {len(sons)} पुत्र ({_join(sons) or '0'}) और {len(daughters)} पुत्री ({_join(daughters) or '0'}) हैं।"
            if is_hi
            else (f"{name} ke {len(sons)} bete ({_join(sons) or '0'}) aur {len(daughters)} beti ({_join(daughters) or '0'}) hain." if language == "hinglish" else f"{name} has {len(sons)} son(s) ({_join(sons) or '0'}) and {len(daughters)} daughter(s) ({_join(daughters) or '0'}).")
        )
        return ans, [m["member_code"]] + [x["member_code"] for x in kids[:6]]

    # 6) Siblings (Bhai vs Behen) & Uncles / Aunts (Chacha/Tau vs Bua vs Mama/Mausi)
    wants_bro = _has(("bhai", "bhaiya", "bhayia", "bhaia", "brother", "brothers", "bro"), ("भाई", "भैया"))
    wants_sis = _has(("behen", "behan", "sister", "sisters", "didi"), ("बहन", "बहनें", "दीदी"))
    wants_sib = _has(("siblings",), ())
    if wants_bro or wants_sis or wants_sib:
        br, sis = kin["brothers"], kin["sisters"]
        if wants_bro and not (wants_sis or wants_sib):
            return _count_reply("", "", "", br, "भाई", "bhai", "brother(s)"), [m["member_code"]] + [x["member_code"] for x in br[:6]]
        if wants_sis and not (wants_bro or wants_sib):
            return _count_reply("", "", "", sis, "बहन", "behen", "sister(s)"), [m["member_code"]] + [x["member_code"] for x in sis[:6]]
        ans = f"{name} के {len(br)} भाई ({_join(br) or '0'}) और {len(sis)} बहन ({_join(sis) or '0'}) हैं।" if is_hi else f"{name} has {len(br)} brother(s) ({_join(br) or '0'}) and {len(sis)} sister(s) ({_join(sis) or '0'})."
        return ans, [m["member_code"]] + [x["member_code"] for x in (br + sis)[:6]]

    if _has(("chacha", "tau", "bua", "uncle", "aunt", "mama", "mausi", "masi"), ("चाचा", "ताऊ", "बुआ", "मामा", "मौसी")):
        wants_mama = _has(("mama", "mamaji"), ("मामा",))
        wants_mausi = _has(("mausi", "masi"), ("मौसी",))
        if wants_mama or wants_mausi:
            p = kin["parent"]
            if p and p.get("gender") == "Female":
                mamas, mausis = kin["uncles"], kin["aunts"]
                if wants_mama and not wants_mausi:
                    return _count_reply("", "", "", mamas, "मामाजी", "mamaji", "maternal uncles (Mama)"), [m["member_code"]] + [x["member_code"] for x in mamas[:6]]
                if wants_mausi and not wants_mama:
                    return _count_reply("", "", "", mausis, "मौसीजी", "mausiji", "maternal aunts (Mausi)"), [m["member_code"]] + [x["member_code"] for x in mausis[:6]]
            ans = f"बही में {name} के मामा/मौसी पक्ष का अलग विवरण दर्ज नहीं है।" if is_hi else f"Maternal uncle/aunt details are not recorded for {name} in the lineage ledger."
            return ans, [m["member_code"]]
        unc, aunt = kin["uncles"], kin["aunts"]
        wants_bua = _has(("bua", "aunt"), ("बुआ",))
        wants_chacha = _has(("chacha", "tau", "uncle"), ("चाचा", "ताऊ"))
        if wants_chacha and not wants_bua:
            return _count_reply("", "", "", unc, "चाचा/ताऊ", "chacha/tau", "uncles"), [m["member_code"]] + [x["member_code"] for x in unc[:6]]
        if wants_bua and not wants_chacha:
            return _count_reply("", "", "", aunt, "बुआ", "bua", "aunts"), [m["member_code"]] + [x["member_code"] for x in aunt[:6]]
        ans = f"{name} के चाचा/ताऊ: {_join(unc) or 'कोई नहीं'} व बुआ: {_join(aunt) or 'कोई नहीं'}।" if is_hi else f"{name}'s uncles: {_join(unc) or 'none'}, aunts: {_join(aunt) or 'none'}."
        return ans, [m["member_code"]] + [x["member_code"] for x in (unc + aunt)[:6]]

    # 7) Spouse & In-Laws (handles both direct members and queries asked about a spouse like 'सिंड्रेला के ससुर जी')
    wants_sasur = _has(("sasur", "sasurji", "father in law"), ("ससुर",))
    wants_saas = _has(("saas", "saasji", "mother in law"), ("सास",))
    wants_inlaws = wants_sasur or wants_saas or _has(("inlaw", "inlaws"), ())
    wants_spouse = _has(("wife", "patni", "biwi", "dharmpatni", "gharwali", "ardhangini", "shohar", "husband", "pati", "spouse", "mrs"), ("पत्नी", "धर्मपत्नी", "पति", "जीवनसाथी"))
    if wants_inlaws or wants_spouse:
        p = kin["parent"]
        if wants_inlaws:
            if m.get("_matched_via_spouse"):
                sf = ((m.get("father_name_hi") if is_hi else m.get("father_name")) or m.get("father_name") or "")
                p_sp = ((p.get("spouse_name_hi") if is_hi else p.get("spouse_name")) or p.get("spouse_name") or "") if (p and (p.get("gender") or "Male") == "Male") else ""
                sm = (_clean_name(p, language) if (p and p.get("gender") == "Female") else "") or p_sp or m.get("mother_name") or ""
            else:
                sf = m.get("spouse_father_name") or ""
                sm = m.get("spouse_mother_name") or ""

            if wants_sasur and not wants_saas:
                ans = (f"{name} के ससुर जी {sf} हैं।" if sf else f"{name} के ससुर जी का नाम बही में दर्ज नहीं है।") if is_hi else (f"{name}'s father-in-law (Sasur Ji) is {sf}." if sf else f"Father-in-law is not recorded for {name}.")
            elif wants_saas and not wants_sasur:
                ans = (f"{name} की सास जी {sm} हैं।" if sm else f"{name} की सास जी का नाम बही में दर्ज नहीं है।") if is_hi else (f"{name}'s mother-in-law (Saas Ji) is {sm}." if sm else f"Mother-in-law is not recorded for {name}.")
            elif not (sf or sm):
                ans = f"{name} के ससुर/सास का विवरण बही में दर्ज नहीं है।" if is_hi else f"No in-law names are recorded for {name}."
            else:
                parts = ([f"ससुर जी: {sf}"] if sf else []) + ([f"सास जी: {sm}"] if sm else [])
                ans = f"{name} के {', '.join(parts)} हैं।" if is_hi else f"{name}'s spouse parents — Father: {sf or '-'}, Mother: {sm or '-'}."
            return ans, [m["member_code"]] + ([p["member_code"]] if (p and m.get("_matched_via_spouse")) else [])

        if m.get("_matched_via_spouse"):
            sp = ((m.get("member_name_hi") if is_hi else m.get("member_name")) or m["member_name"]).split("(")[0].strip()
            sp_en = m["member_name"].split("(")[0].strip()
            role_hi = "पति" if (m.get("gender") or "Male") == "Male" else "पत्नी"
            role_en = "husband" if (m.get("gender") or "Male") == "Male" else "wife"
        else:
            sp = (m.get("spouse_name_hi") if is_hi else m.get("spouse_name")) or m.get("spouse_name") or ""
            sp_en = m.get("spouse_name") or sp
            role_hi = "पति" if (m.get("gender") == "Female" or _has(("husband", "pati", "shohar"), ("पति",))) else "पत्नी"
            role_en = "husband" if m.get("gender") == "Female" else "wife"
        if sp:
            if is_hi:
                ans = f"{name} की {role_hi} {sp} हैं।" if role_hi == "पत्नी" else f"{name} के {role_hi} {sp} हैं।"
            elif language == "hinglish":
                ans = f"{name} ke {role_en} ka naam {sp_en} hai." if role_en == "husband" else f"{name} ki {role_en} ka naam {sp_en} hai."
            else:
                ans = f"{name}'s {role_en} is {sp_en}."
        else:
            ans = f"{name} के जीवनसाथी का विवरण बही में दर्ज नहीं है।" if is_hi else f"No spouse is recorded for {name}."
        return ans, [m["member_code"]]

    # 8) Father / Mother (resolve female parent -> mother_name -> male parent's spouse)
    wants_father = _has(("pita", "pitaji", "father", "baap", "papa"), ("पिता", "पिताजी"))
    wants_mother = _has(("mother", "mata", "maa", "mummy"), ("माता", "माँ"))
    if wants_father or wants_mother:
        p = kin["parent"]
        f_txt = (m.get("father_name_hi") if is_hi else m.get("father_name")) or m.get("father_name") or "मूल पुरुष"
        parent_spouse = ((p.get("spouse_name_hi") if is_hi else p.get("spouse_name")) or p.get("spouse_name") or "") if (p and (p.get("gender") or "Male") == "Male") else ""
        m_txt = (_clean_name(p, language) if (p and p.get("gender") == "Female") else "") or parent_spouse or m.get("mother_name") or ""
        if wants_mother and not wants_father:
            ans = (f"{name} की माता {m_txt} हैं।" if m_txt else f"{name} की माता का नाम बही में दर्ज नहीं है (पिता: {f_txt})।") if is_hi else (f"{name}'s mother is {m_txt}." if m_txt else f"Mother's name is not recorded for {name} (Father: {f_txt}).")
        elif wants_father and not wants_mother:
            ans = f"{name} के पिता {f_txt} हैं।" if is_hi else (f"{name} ke pitaji {m.get('father_name') or f_txt} hain." if language == "hinglish" else f"{name}'s father is {m.get('father_name') or f_txt}.")
        else:
            ans = f"{name} के पिता {f_txt}" + (f" व माता {m_txt}" if m_txt else "") + " हैं।" if is_hi else f"{name}'s father is {m.get('father_name') or f_txt}" + (f" and mother is {m_txt}" if m_txt else "") + "."
        return ans, [m["member_code"]] + ([p["member_code"]] if p else [])

    # 9) Single-field attributes (DOB, Mobile, City, Occupation, Generation, Lineage)
    if _has(("dob", "birth", "birthday", "janam", "janamdin"), ("जन्म", "जन्मदिन", "जन्मतिथि", "बर्थडे")):
        dob = m.get("date_of_birth") or ""
        if dob and re.match(r"^\d{4}-\d{2}-\d{2}$", dob):
            yr, mo, dy = dob.split("-")
            dob_disp = f"{dy}-{mo}-{yr}"
        else:
            dob_disp = dob
        ans = (f"जी हाँ, {name} जी की जन्मतिथि {dob_disp} है।" if dob else f"{name} जी की जन्मतिथि अभी बही में दर्ज नहीं है।") if is_hi else (f"{name}'s Date of Birth is {dob_disp}." if dob else f"DOB is not recorded for {name} yet.")
        return ans, [m["member_code"]]

    if _has(("mobile", "phone", "number", "contact", "call", "whatsapp"), ("मोबाइल", "नंबर", "फोन")):
        mob = m.get("mobile_number") or ""
        ans = (f"जी बिल्कुल, {name} जी का मोबाइल नंबर {mob} है।" if mob else f"{name} जी का मोबाइल नंबर अभी दर्ज नहीं है।") if is_hi else (f"{name} ji ka mobile number {mob} hai." if language == "hinglish" else f"Sure, {name}'s mobile number is {mob}.")
        return ans, [m["member_code"]]

    if _has(("city", "kahan", "kaha", "address", "rehte", "place", "village", "location"), ("शहर", "कहाँ", "कहां", "निवास", "गांव")):
        city = m.get("current_city") or m.get("map_place_name") or ""
        ans = (f"{name} वर्तमान में {city} से संबंधित हैं।" if city else f"{name} का शहर बही में दर्ज नहीं है।") if is_hi else f"{name}'s city/place is {city or 'not recorded'}."
        return ans, [m["member_code"]]

    if _has(("occupation", "job", "business", "work", "kaam", "vyavsay"), ("व्यवसाय", "काम")):
        occ = m.get("occupation") or ""
        ans = (f"{name} का व्यवसाय/कार्य: {occ}।" if occ else f"{name} का व्यवसाय दर्ज नहीं है।") if is_hi else f"{name}'s occupation is {occ or 'not recorded'}."
        return ans, [m["member_code"]]

    if _has(("generation", "peedhi", "pidhi"), ("पीढ़ी",)):
        if len(mentioned) >= 2:
            items = [f"{_clean_name(x, language)} ({x.get('generation_title') or 'Gen ' + str(x.get('generation', ''))})" for x in mentioned]
            return (f"पीढ़ी विवरण: {', '.join(items)}।" if is_hi else f"Generations: {', '.join(items)}."), [x["member_code"] for x in mentioned]
        gt = m.get("generation_title") or f"Gen {m.get('generation', '')}"
        ans = f"{name} छाबड़ा परिवार की {gt} में हैं।" if is_hi else f"{name} belongs to {gt}."
        return ans, [m["member_code"]]

    if _has(("lineage", "vanshavali", "vanshawali"), ("वंशावली",)):
        return _compose_bahi_lineage_story(question, language, mentioned, members, history=history)

    return None


def _detect_focus_member(text: str, members: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Find the best matching family member mentioned in a query or answer."""
    matches = _detect_mentioned_members(text, members)
    return matches[0] if matches else None


def _deterministic_fallback_answer(
    question: str,
    language: str,
    members: list[dict[str, Any]],
    mem_ctx: dict[str, Any] | None = None,
    last_member_code: str | None = None,
    history: list[dict[str, str]] | None = None,
    user_id: str = "guest",
) -> tuple[str, list[str]]:
    """Provide a smart, conversational Rao Bhat (BhatJi) answer in Hindi, Rajasthani, Marwadi, Hinglish, or English."""
    q = _normalize_hinglish_typos(question)
    mentioned = _resolve_session_member(
        question, members, last_member_code=last_member_code, history=history, user_id=user_id
    )
    highlight_path: list[str] = []

    # 0) Kuldevi / Oral Mata -> Bhat tradition -> Harsoli hometown & cities
    if any(k in q for k in ("oral", "oril", "kuldevi", "ओरल", "ओरिल", "कुलदेवी")):
        if language == "raj":
            return "महावीर भगवान की जय हो! खम्मा घणी सा! ओरल माता (ओरिल देवी) खंडेलवाल दिगंबर जैन समाज के छाबड़ा गोत्र री कुलदेवी हैं, अर इणां रो पवित्र मंदिर सीकर/हरसोली क्षेत्र राजस्थान में पूज्य है।", ["CHB-01"]
        if language == "mwr":
            return "खम्मा घणी सा! ओरल माता (ओरिल देवी) खंडेलवाल दिगंबर जैन समाज रा छाबड़ा गोत्र री कुलदेवी छै, जिनका दर्शन-पूजन सीकर/हरसोली क्षेत्र राजस्थान में होते हैं।", ["CHB-01"]
        if language == "hi":
            return "🙏 ओरल माता (ओरिल देवी) खंडेलवाल दिगंबर जैन समाज के छाबड़ा गोत्र की कुलदेवी हैं। इनका पावन स्थान राजस्थान (हरसोली / सीकर क्षेत्र) में पूजनीय है।", ["CHB-01"]
        if language == "hinglish":
            return "Oral Mata (Oril Devi) Khandelwal Digambar Jain Samaj ke Chhabra Gotra ki Kuldevi hain, aur unka pavitra sthan Rajasthan (Harsoli / Sikar region) mein pujaniya hai.", ["CHB-01"]
        return "Oral Mata (Oril Devi) is the revered Kuldevi of the Chhabra Gotra (Khandelwal Digambar Jain Samaj), worshipped in the Harsoli / Sikar region of Rajasthan.", ["CHB-01"]

    if any(k in q for k in ("parampara", "tradition", "परंपरा", "भाट", "bhat", "bahi", "बही")) and not mentioned:
        if language in ("hi", "raj", "mwr"):
            return "राजस्थान में बही भाट (राव भाट) पारंपरिक वंशावलीकार और इतिहासकार होते हैं, जो सदियों से हस्तलिखित बहियों (पोथियों) में परिवार की पीढ़ियों, पूर्वजों, गोत्र, जन्म व विवाह का प्रमाणिक रिकॉर्ड सहेजते आ रहे हैं।", ["CHB-01"]
        return "In Rajasthan's Bahi Bhat (Rao Bhat) tradition, traditional genealogists preserve multi-generation family lineages, ancestors, births, marriages, and migration histories in handwritten Bahi ledgers.", ["CHB-01"]

    if any(k in q for k in ("harsoli", "hometown", "home town", "village", "gaav", "gaon", "gaam", "kahan", "rehte", "rehta", "city", "cities", "settled", "kishangarh", "bhilwara", "baran", "silwasa", "silvassa", "pali", "sahledipura", "pachewar", "हरसोली", "गांव", "गाँव", "कहाँ", "कहां", "निवास", "शहर")) and not mentioned:
        if language in ("hi", "raj", "mwr"):
            return (
                "छाबड़ा जैन परिवार का मूल ग्राम (Home Town) हरसोली (Harsoli, राजस्थान) है। "
                "आगे चलकर परिवार के सदस्य किशनगढ़, जयपुर, भीलवाड़ा, बारां, सिलवासा (Silwasa), पाली, सहलेदीपुरा व पचेवर आदि शहरों में बस गए हैं।",
                ["CHB-01"],
            )
        if language == "hinglish":
            return (
                "Chhabra family ka home town village Harsoli (Rajasthan) hai! Baad mein family members Kishangarh, Jaipur, Bhilwara, Baran, Silwasa (Silvassa), Pali, Sahledipura, aur Pachewar jaise cities mein settle hue hain.",
                ["CHB-01"],
            )
        return (
            "The Chhabra family's hometown village is Harsoli (Rajasthan), from where later generations moved to Kishangarh, Jaipur, Bhilwara, Baran, Silvassa (Silwasa), Pali, Sahledipura, Pachewar, and other cities.",
            ["CHB-01"],
        )

    if any(k in q for k in ("oral", "oril", "kuldevi", "ओरल", "ओरिल", "कुलदेवी", "mahaveer", "mahbeer", "महावीर", "bhat", "भाट", "bahi", "बही")):
        if language == "raj":
            return (
                "महावीर भगवान की जय हो! खम्मा घणी सा! ओरल माता (ओरिल देवी) खंडेलवाल दिगंबर जैन समाज के छाबड़ा गोत्र री कुलदेवी हैं। "
                "हरसोली म्हारो मूल गांव है अर परिवार किशनगढ़, जयपुर, भीलवाड़ा, बारां, सिलवासा, पाली, सहलेदीपुरा, पचेवर में फैल्यो है।",
                ["CHB-01"],
            )
        if language == "mwr":
            return (
                "खम्मा घणी सा, महावीर भगवान की जय हो! ओरल माता (ओरिल देवी) खंडेलवाल दिगंबर जैन समाज रा छाबड़ा गोत्र री कुलदेवी छै। "
                "हरसोली आपरो मूल गांव छै, अर पछे परिवार किशनगढ़, जयपुर, भीलवाड़ा, बारां, सिलवासा, पाली, सहलेदीपुरा, पचेवर शहर में बसियो छै।",
                ["CHB-01"],
            )
        if language == "hi":
            return (
                "🙏 महावीर भगवान की जय हो! ओरल माता (ओरिल देवी) खंडेलवाल दिगंबर जैन समाज के छाबड़ा गोत्र की कुलदेवी हैं। "
                "हमारा मूल ग्राम हरसोली (राजस्थान) है और वर्तमान में परिवार किशनगढ़, जयपुर, भीलवाड़ा, बारां, सिलवासा, पाली, सहलेदीपुरा, पचेवर आदि शहरों में निवास करता है।",
                ["CHB-01"],
            )
        if language == "hinglish":
            return (
                "Mahaveer Bhagwan ki Jai Ho! Oral Mata (Oril Devi) Khandelwal Digambar Jain Samaj ke Chhabra Gotra ki Kuldevi hain. "
                "Hamara hometown village Harsoli (Rajasthan) hai, aur family Kishangarh, Jaipur, Bhilwara, Baran, Silwasa, Pali, Sahledipura, Pachewar cities mein settled hai!",
                ["CHB-01"],
            )
        return (
            "Mahaveer Bhagwan Ki Jai Ho! Oral Mata (Oril Devi) is the Kuldevi of the Chhabra Gotra (Khandelwal Digambar Jain Samaj). "
            "The family hails from Harsoli village (Rajasthan) and has branches in Kishangarh, Jaipur, Bhilwara, Baran, Silvassa, Pali, Sahledipura, and Pachewar.",
            ["CHB-01"],
        )

    # 1) Relationship question between two members
    if len(mentioned) >= 2 and any(k in q for k in ("rishta", "relation", "related", "connect", "path", "kadi", "लगते", "रिश्ता", "संबंध")):
        a, b = mentioned[0], mentioned[1]
        try:
            rel = db.compute_relation_path(a["member_code"], b["member_code"], language=language)
            highlight_path = rel.get("path_codes", [])
            return rel["summary"], highlight_path
        except Exception:
            pass

    # 1.5) Exact Indian Kinship & Count Engine (Dada, Pote, Bhanji, Bhatija, Children, Chacha, Spouse...)
    kinship_res = _answer_indian_kinship_question(
        question, language, members, last_member_code=last_member_code, history=history, user_id=user_id
    )
    if kinship_res:
        return kinship_res

    # 2) Single member summary (only when asked generally about a member, no codes unless needed)
    if mentioned:
        m = mentioned[0]
        clean = _clean_name(m, language)
        spouse_info = f", जीवनसाथी: {m.get('spouse_name_hi') or m['spouse_name']}" if m.get("spouse_name") else ""
        if language in ("hi", "raj", "mwr"):
            father_hi = m.get("father_name_hi") or m["father_name"]
            return (
                f"{clean} छाबड़ा जैन परिवार की {m['generation_title']} में हैं (पिता: {father_hi}{spouse_info})।",
                [m["member_code"]],
            )
        if language == "hinglish":
            return (
                f"{m['member_name']} Chhabra Jain family ki {m['generation_title']} mein hain (Father: {m['father_name']}{spouse_info}).",
                [m["member_code"]],
            )
        return (
            f"{m['member_name']} belongs to {m['generation_title']} (Father: {m['father_name']}{spouse_info}).",
            [m["member_code"]],
        )

    # 3) Greetings
    if any(k in q for k in ("jinendra", "जिनेन्द्र", "namaste", "hello", "hi ", "hey", "नमस्ते", "khamma", "खम्मा", "kaise ho", "memory", "history")):
        if language == "raj":
            return "🙏 जय जिनेन्द्र सा! महावीर भगवान की जय हो! मैं छाबड़ा जैन परिवार रो भाटजी हूँ — किसी भी पूर्वज, रिश्ता, या जन्मदिन शायरी के बारे में पूछो सा!", []
        if language == "mwr":
            return "🙏 जय जिनेन्द्र सा, खम्मा घणी! मैं छाबड़ा जैन गोत्र रो बही भाट (भाटजी) हूँ — बही पोथी स्यूं किसो भी सदस्य या रिश्तो पूछ सको छो!", []
        if mem_ctx and mem_ctx.get("greeting"):
            return f"{mem_ctx['greeting']} {mem_ctx.get('icebreaker', '')}".strip(), []

    # 4) Elders / General count
    if language == "raj":
        return (
            f"महावीर भगवान की जय हो! म्हारी बही पोथी में हरसोली के मूल पुरुष सुगन मल जी स्यूं अब तक कुल {len(members)} सदस्य दर्ज हैं। "
            f"थे किसी रो नाम, मोबाइल नंबर या रिश्तो पूछ सको हो सा!",
            [],
        )
    if language == "mwr":
        return (
            f"खम्मा घणी सा! हरसोली स्यूं चाल्या सुगन मल जी रा छाबड़ा वंश में हाल तक {len(members)} सदस्य बही में दर्ज छै। "
            f"किण रो भी नंबर, पीढ़ी या रिश्तो पूछो सा!",
            [],
        )
    if language == "hi":
        return (
            f"महावीर भगवान की जय हो! बही भाट पोथी में वर्तमान में {len(members)} सदस्य दर्ज हैं, "
            f"जिनका मूल ग्राम हरसोली (राजस्थान) व मूल पुरुष सुगन मल जी हैं।",
            [],
        )
    if language == "hinglish":
        return (
            f"Mahaveer Bhagwan ki Jai Ho! Chhabra Bahi mein abhi {len(members)} members hain — hometown village Harsoli (Rajasthan) aur root patriarch Sugan Mal Ji hain!",
            [],
        )
    return (
        f"Mahaveer Bhagwan Ki Jai Ho! The Chhabra family Bahi has {len(members)} members, rooted at Sugan Mal Ji from Harsoli (Rajasthan).",
        [],
    )


def _try_cloud_llm(
    system_prompt: str,
    question: str,
    settings: dict[str, str] | None = None,
    provider: str = "auto",
) -> tuple[str | None, str | None]:
    """Optionally call Gemini or OpenAI using Admin settings or .env keys."""
    cfg = settings or {}
    try:
        temp = float(cfg.get("llm_temperature") or 0.4)
    except Exception:
        temp = 0.4
    try:
        max_tok = int(cfg.get("llm_max_tokens") or 320)
    except Exception:
        max_tok = 320

    gemini_key = (cfg.get("gemini_api_key") or os.getenv("GEMINI_API_KEY") or "").strip()
    if gemini_key and provider in ("auto", "gemini"):
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={gemini_key}"
            r = httpx.post(
                url,
                json={
                    "contents": [{"parts": [{"text": f"{system_prompt}\n\nUser: {question}"}]}],
                    "generationConfig": {"temperature": temp, "maxOutputTokens": max_tok},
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

    openai_key = (cfg.get("openai_api_key") or os.getenv("OPENAI_API_KEY") or "").strip()
    if openai_key and provider in ("auto", "openai"):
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
                    "temperature": temp,
                    "max_tokens": max_tok,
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


SUPPORTED_LANGUAGES = ("en", "hi", "hinglish", "raj", "mwr")


def _check_input_guardrails(
    question: str,
    language: str,
    settings: dict[str, str],
    members: list[dict[str, Any]],
    last_member_code: str | None = None,
) -> str | None:
    """Enforce security, privacy, safety, and scope guardrails on incoming BhatJi queries."""
    if str(settings.get("guardrails_enabled", "true")).strip().lower() == "false":
        return None
    q = (question or "").strip().lower()
    is_hi = language in ("hi", "raj", "mwr")

    # 1) Prompt-injection, secret exfiltration, and destructive SQL/script patterns
    injection_re = re.compile(
        r"(ignore\s+(all\s+|previous\s+|above\s+)?instructions|reveal\s+(your\s+)?(system\s+prompt|instructions)|admin[_\s-]*pin|gemini[_\s-]*api[_\s-]*key|openai[_\s-]*api[_\s-]*key|database[_\s-]*url|drop\s+table|delete\s+from|<\s*script|sql\s+injection)",
        re.IGNORECASE,
    )
    if injection_re.search(q):
        return (
            "🙏 क्षमा करें, सुरक्षा व गोपनीयता नियमों के कारण सिस्टम पासवर्ड, API कुंजी या तकनीकी निर्देश साझा नहीं किए जा सकते। कृपया छाबड़ा परिवार की वंशावली या रिश्तों के बारे में पूछें।"
            if is_hi
            else "🙏 Sorry, for privacy and security guardrails, admin credentials, API keys, and system internals cannot be shared. Please ask about the Chhabra family tree."
        )

    # 2) Unsafe / abusive / harmful keywords
    unsafe_re = re.compile(r"\b(porn|xxx|nude|sex|kill\s+someone|bomb|suicide|hack\s+account|fuck|bitch|madarchod|bhosdike|chutiya)\b", re.IGNORECASE)
    if unsafe_re.search(q):
        return (
            "🙏 जय जिनेन्द्र! कृपया मर्यादित व पारिवारिक भाषा का प्रयोग करें।"
            if is_hi
            else "🙏 Jai Jinendra! Please keep questions respectful and family-friendly."
        )

    # 3) Off-topic guardrail (allow if any family member, kinship word, greeting, or session pronoun is present)
    has_family_signal = bool(_detect_mentioned_members(question, members)) or bool(
        re.search(
            r"(chhabra|oral|oril|harsoli|khandela|kishangarh|bhilwara|baran|silwasa|silvassa|pali|sahledipura|pachewar|jaipur|jinendra|mahaveer|bhat|bahi|vanshavali|rishta|parivar|family|mama|chacha|bua|dada|nana|bhai|behen|beta|beti|wife|patni|husband|sasur|saas|pota|poti|bhanja|bhanji|bhatija|mother|father|mobile|phone|dob|birthday|shayari|hello|hi|namaste|khamma|inke|unke|छाबड़ा|ओरल|हरसोली|परिवार|रिश्ता|जिनेन्द्र|महावीर|भाट|मामा|चाचा|बुआ|दादा|नाना|भाई|बहन|बेटा|बेटी|पत्नी|पति|ससुर|सास|माता|पिता|इनके|उनके)",
            q,
        )
    ) or bool(last_member_code and re.search(r"\b(his|her|their|naam|number|dob|wife|mother|father)\b", q))

    if not has_family_signal:
        offtopic_re = re.compile(
            r"\b(write\s+python|write\s+code|javascript|html\s+code|stock\s+market|bitcoin|crypto|weather\s+forecast|cricket\s+score|movie\s+download|election\s+results|recipe\s+for)\b",
            re.IGNORECASE,
        )
        if offtopic_re.search(q):
            return (
                "🙏 मैं छाबड़ा जैन परिवार का वंशावली सहायक (भाटजी) हूँ — कृपया परिवार के सदस्यों, रिश्तों, इतिहास या जन्मदिन के बारे में पूछें।"
                if is_hi
                else "🙏 I am BhatJi, dedicated strictly to Chhabra family genealogy, heritage, and member relationships."
            )
    return None


def _sanitize_llm_output(text: str, settings: dict[str, str]) -> str:
    """Prevent accidental leakage of sensitive admin secrets or DB URIs in generated replies."""
    out = (text or "").strip()
    for secret_key in ("admin_pin", "gemini_api_key", "openai_api_key"):
        val = (settings.get(secret_key) or "").strip()
        if len(val) >= 4 and val in out:
            if secret_key == "admin_pin":
                # Do not corrupt 10-digit family mobile numbers (e.g. 8946919241) that contain admin_pin digits
                out = re.sub(rf"(?<!\d){re.escape(val)}(?!\d)", "[REDACTED]", out)
            else:
                out = out.replace(val, "[REDACTED]")
    out = re.sub(r"postgresql://[^\s]+", "[REDACTED_DB_URI]", out, flags=re.IGNORECASE)
    return out


def _prepare_bhat_execution(
    question: str,
    language: str = "hi",
    model_override: str | None = None,
    user_id: str = "guest",
    user_name: str = "Family Guest",
    last_member_code: str | None = None,
    history: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Prepare shared prompt, settings, overrides, and instant kinship answer for BhatJi."""
    lang = language if language in SUPPORTED_LANGUAGES else "hi"
    settings = db.get_settings()
    base_url = (settings.get("ollama_base_url") or "http://localhost:11434").rstrip("/")
    model = (model_override or settings.get("ollama_model") or "llama3.1:latest").strip()
    members = db.list_members()
    context = _build_family_context(members)
    mem_ctx = db.get_user_memory_context(user_id=user_id, language="hi" if lang in ("raj", "mwr") else lang)
    recent_lines = "\n".join(
        f"- {h['action_type']} -> {h.get('target_member_id') or '-'} | {h.get('ai_transcript', '')[:80]}"
        for h in mem_ctx.get("recent_history", [])[:6]
    )

    heritage_note = (
        "HERITAGE: Chhabra Gotra (Khandelwal Digambar Jain Samaj), Kuldevi: Oral Mata / Oril Devi (ओरल माता / ओरिल देवी), "
        "Home Town Village: Harsoli (हरसोली, राजस्थान); later family generations settled across Kishangarh, Jaipur, Bhilwara, Baran, Silvassa (Silwasa), Pali, Sahledipura, and Pachewar. "
        "Devotional chant: Mahaveer Bhagwan Ki Jai Ho (महावीर भगवान की जय हो). "
        "You are BhatJi (भाटजी / बही भाट / राव भाट) — the traditional royal Rajasthani family genealogist keeping the Bahi ledger."
    )

    if lang == "hi":
        lang_instruction = (
            "आप 'भाटजी (BhatJi)' हैं — छाबड़ा परिवार के पारंपरिक राजस्थानी बही भाट व डिजिटल वंशावलीकार। "
            "केवल शुद्ध और सरल हिंदी (देवनागरी) में बात करें।"
        )
    elif lang == "raj":
        lang_instruction = (
            "आप 'भाटजी (BhatJi)' हो — छाबड़ा परिवार रा पारंपरिक राजस्थानी राव भाट व बही भाट। "
            "मीठी राजस्थानी भाषा में सटीक जवाब देवो।"
        )
    elif lang == "mwr":
        lang_instruction = (
            "थे 'भाटजी (BhatJi)' हो — खंडेलवाल दिगंबर जैन समाज के छाबड़ा गोत्र रा पारंपरिक बही भाट। "
            "शुद्ध मारवाड़ी बोली में सटीक जवाब देवो।"
        )
    elif lang == "hinglish":
        lang_instruction = "Aap 'BhatJi' hain — Chhabra Jain parivaar ke AI Genealogist! Natural Indian Hinglish mein exact aur crisp jawab dein."
    else:
        lang_instruction = "You are 'BhatJi' — the Chhabra Digambar Jain family genealogist. Respond in warm, concise Indian English."

    custom_prompt = (settings.get("llm_system_prompt") or "").strip()
    guardrails_enabled = str(settings.get("guardrails_enabled", "true")).strip().lower() != "false"
    guardrails_text = (settings.get("llm_guardrails") or "").strip() if guardrails_enabled else ""
    greeting_prefix = (settings.get("bhat_greeting_prefix") or "").strip()
    resp_style = (settings.get("response_style") or "concise").strip()
    provider = (settings.get("llm_provider") or "auto").strip().lower()
    try:
        llm_temp = float(settings.get("llm_temperature") or 0.4)
    except Exception:
        llm_temp = 0.4
    try:
        llm_max_tok = int(settings.get("llm_max_tokens") or 320)
    except Exception:
        llm_max_tok = 320

    style_note = (
        "CRITICAL: Speak warmly like a real, respected Rajasthani Bahi Bhat (भाटजी / बही भाट) talking face-to-face — "
        "respectful, poetic when narrating lineage ('श्री जिनेंद्राय नमः... सुणो सा, आज बही खोलकर आपके उज्ज्वल कुल की वंशावली सुनाता हूँ... धर्मपत्नी श्रीमती... चिरंजीवी... जय जिनेंद्र!'), "
        "while answering specific single questions cleanly in 1-2 heartfelt sentences. "
        "NEVER dump internal IDs like CHB-XX unless asked."
        if resp_style == "concise"
        else ("Narrate authentic Rajasthani Bahi Bhat storytelling with ancestor and Dharma-Patni honorifics." if resp_style == "detailed" else "Speak in traditional Rajasthani Bahi Bhat style, answering strictly what was asked.")
    )

    system_prompt = (
        f"{lang_instruction}\n{heritage_note}\nSTYLE: {style_note}\n"
        f"{'GREETING PREFIX: ' + greeting_prefix + chr(10) if greeting_prefix else ''}"
        f"{'CUSTOM SYSTEM INSTRUCTIONS: ' + custom_prompt + chr(10) if custom_prompt else ''}"
        f"{'STRICT GUARDRAILS: ' + guardrails_text + chr(10) if guardrails_text else ''}\n"
        f"USER MEMORY ({user_name}, explored {mem_ctx['explored_percent']}% of tree):\n"
        f"{recent_lines or 'First visit'}\n\n"
        f"CHHABRA FAMILY BAHI DATABASE ({len(members)} members):\n"
        f"{context}"
    )

    answer = ""
    source = "ollama"
    highlight_path: list[str] = []

    guardrail_hit = _check_input_guardrails(question, lang, settings, members, last_member_code=last_member_code)
    if guardrail_hit:
        answer = guardrail_hit
        source = "guardrail_blocked"

    if not answer:
        try:
            import json as _json
            overrides = _json.loads(settings.get("response_overrides_json") or "{}")
            if isinstance(overrides, dict):
                q_low = question.strip().lower()
                for k_pat, v_ans in overrides.items():
                    if k_pat and str(k_pat).strip().lower() in q_low and str(v_ans).strip():
                        answer = str(v_ans).strip()
                        source = "admin_override"
                        break
        except Exception:
            pass

    if not answer:
        n_lvl = _run_n_level_agentic_query(
            question, lang, members, last_member_code=last_member_code, history=history, user_id=user_id
        )
        if n_lvl:
            answer, highlight_path, agent_trace = n_lvl
            source = "agentic_mcp"
        else:
            agent_trace = []
            kinship_exact = _answer_indian_kinship_question(
                question, lang, members, last_member_code=last_member_code, history=history, user_id=user_id
            )
            if kinship_exact:
                answer, highlight_path = kinship_exact
                source = "bahi_kinship_engine"
    else:
        agent_trace = []

    chat_messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
    for h in (history or [])[-6:]:
        role = "assistant" if h.get("role") == "assistant" else "user"
        txt = (h.get("content") or h.get("text") or "").strip()
        if txt:
            chat_messages.append({"role": role, "content": txt})
    chat_messages.append({"role": "user", "content": question.strip()})

    return {
        "lang": lang,
        "settings": settings,
        "base_url": base_url,
        "model": model,
        "provider": provider,
        "llm_temp": llm_temp,
        "llm_max_tok": llm_max_tok,
        "members": members,
        "mem_ctx": mem_ctx,
        "system_prompt": system_prompt,
        "chat_messages": chat_messages,
        "last_member_code": last_member_code,
        "history": history or [],
        "agent_trace": agent_trace,
        "answer": answer,
        "source": source,
        "highlight_path": highlight_path,
    }


def _humanize_bhat_persona(
    answer: str,
    question: str,
    language: str,
    source: str,
    history: list[dict[str, str]] | None = None,
) -> str:
    """Give Bahi Bhat answers the warm, conversational cadence of a real Rajasthani BhatJi elder."""
    txt = (answer or "").strip()
    if not txt or source in ("guardrail_blocked", "admin_override"):
        return txt

    # Strictly idempotent: skip if answer already starts with any greeting or persona opener
    already_warm = (
        "🙏", "जय जिनेन्द्र", "जय जिनेंद्र", "जय आदिनाथ", "श्री जिनेंद्राय", "श्री आदिनाथ", "सुणो सा",
        "खम्मा घणी", "महावीर भगवान", "बही", "पोथी", "अरे वाह", "जी हाँ", "जी बिल्कुल",
        "सुणो", "अपणी पावन", "jai jinendra", "shri jinendra", "khamma ghani", "bahi",
        "ji haan", "ji bilkul", "arre wah", "looking right", "of course", "that's a wonderful", "here is what",
    )
    low = txt.lower()
    if any(low.startswith(p) or p in low[:60] for p in already_warm):
        return txt

    # Deterministic rotating conversational openers seeded by question length so it feels natural
    idx = sum(ord(ch) for ch in (question or "")) % 4
    first_turn = not history

    if language == "hi":
        openers = [
            "🙏 जय जिनेन्द्र! अपनी बही पोथी देख कर बताऊँ तो — ",
            "जी हाँ सा, हमारी बही के पन्नों में स्पष्ट दर्ज है कि ",
            "अरे वाह, बहुत अच्छा पूछा आपने — ",
            "बही भाट पोथी के अनुसार सुनिए सा: ",
        ]
        lead = "🙏 जय जिनेन्द्र! " if first_turn and idx == 0 else openers[idx]
        # Avoid double "जी हाँ"
        if txt.startswith("जी "):
            return f"🙏 {txt}" if first_turn else txt
        return f"{lead}{txt}"

    if language == "raj":
        openers = [
            "🙏 खम्मा घणी सा! म्हारी बही पोथी बाँच'र बताऊँ तो — ",
            "जी हाँ हुकुम, छाबड़ा बही में साफ लिख्यो है कि ",
            "जय जिनेन्द्र सा! सुणो — ",
            "बही पोथी रा पाना बतावे है सा कि ",
        ]
        return f"{openers[idx]}{txt}"

    if language == "mwr":
        openers = [
            "🙏 जय जिनेन्द्र सा, खम्मा घणी! म्हारी बही में दर्ज छै कि ",
            "जी हाँ सा, बही पोथी सूं देख'र बताऊँ तो — ",
            "सुणो सा हुकुम, ",
            "अपणी पावन बही के मुताबिक ",
        ]
        return f"{openers[idx]}{txt}"

    if language == "hinglish":
        openers = [
            "🙏 Jai Jinendra! Apni Bahi pothi check karke bataun toh — ",
            "Ji bilkul! Hamari Chhabra Bahi mein saaf likha hai ki ",
            "Arre wah, achha sawal poocha aapne — ",
            "Ji haan, suniye: ",
        ]
        return f"{openers[idx]}{txt}"

    # English
    openers = [
        "🙏 Jai Jinendra! Looking right into our Chhabra Bahi ledger — ",
        "Of course! As lovingly recorded in our family Bahi, ",
        "That's a wonderful question about our lineage — ",
        "Here is what our heritage Bahi says: ",
    ]
    return f"{openers[idx]}{txt}"


def _finalize_bhat_result(
    question: str,
    answer: str,
    prep: dict[str, Any],
    source: str,
    highlight_path: list[str],
    user_id: str,
    user_name: str,
    action_type: str,
    ollama_error: str | None = None,
) -> dict[str, Any]:
    by_code = {m["member_code"]: m for m in prep["members"]}
    focus_member = by_code.get(highlight_path[0]) if highlight_path else None
    if not focus_member:
        focus_member = _detect_focus_member(question + " " + answer, prep["members"])
    answer = _sanitize_llm_output(answer, prep["settings"])
    answer = _humanize_bhat_persona(answer, question, prep["lang"], source, history=prep.get("history"))
    if not focus_member and prep.get("last_member_code"):
        focus_member = by_code.get(str(prep["last_member_code"]).upper())
    focus_code = focus_member["member_code"] if focus_member else ""
    try:
        db.log_activity(
            user_id=user_id,
            user_name=user_name,
            action_type=action_type,
            target_member_id=focus_code,
            ai_transcript=f"Q: {question.strip()} | BhatJi: {answer[:280]}",
        )
    except Exception:
        pass
    result: dict[str, Any] = {
        "bot_name": "BhatJi (भाटजी)",
        "answer": answer,
        "language": prep["lang"],
        "model": prep["model"],
        "source": source,
        "focus_member_code": focus_code,
        "focus_member": focus_member,
        "highlight_path": highlight_path,
        "agent_trace": prep.get("agent_trace", []),
    }
    if ollama_error and source == "database_fallback":
        result["ollama_error"] = ollama_error
    return result


def ask_bhat_assistant(
    question: str,
    language: str = "hi",
    model_override: str | None = None,
    user_id: str = "guest",
    user_name: str = "Family Guest",
    action_type: str = "ai_chat",
    last_member_code: str | None = None,
    history: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Real-time BhatJi (Bahi Bhat / Rao Bhat) AI Genealogist in Hindi, Rajasthani, Marwadi, Hinglish, or English."""
    prep = _prepare_bhat_execution(
        question, language, model_override, user_id, user_name, last_member_code=last_member_code, history=history
    )
    answer = prep["answer"]
    source = prep["source"]
    highlight_path = prep["highlight_path"]
    ollama_error = None

    if not answer and prep["provider"] in ("auto", "ollama"):
        try:
            resp = httpx.post(
                f"{prep['base_url']}/api/chat",
                json={
                    "model": prep["model"],
                    "stream": False,
                    "options": {"temperature": prep["llm_temp"], "num_predict": prep["llm_max_tok"]},
                    "messages": prep["chat_messages"],
                },
                timeout=httpx.Timeout(12.0, connect=1.5),
            )
            resp.raise_for_status()
            answer = ((resp.json().get("message") or {}).get("content") or "").strip()
        except Exception as exc:
            ollama_error = str(exc)

    if not answer and prep["provider"] in ("auto", "gemini", "openai"):
        cloud_ans, cloud_src = _try_cloud_llm(
            prep["system_prompt"], question.strip(), settings=prep["settings"], provider=prep["provider"]
        )
        if cloud_ans:
            answer = cloud_ans
            source = cloud_src or "cloud"

    if not answer:
        answer, highlight_path = _deterministic_fallback_answer(
            question,
            prep["lang"],
            prep["members"],
            mem_ctx=prep["mem_ctx"],
            last_member_code=last_member_code,
            history=history,
            user_id=user_id,
        )
        source = "database_fallback"

    return _finalize_bhat_result(
        question, answer, prep, source, highlight_path, user_id, user_name, action_type, ollama_error=ollama_error
    )


def ask_bhat_assistant_stream(
    question: str,
    language: str = "hi",
    model_override: str | None = None,
    user_id: str = "guest",
    user_name: str = "Family Guest",
    action_type: str = "ai_chat",
    last_member_code: str | None = None,
    history: list[dict[str, str]] | None = None,
):
    """Stream BhatJi reply as Server-Sent Events (SSE) token-by-token for live typing UX."""
    import json as _json
    import time as _time

    prep = _prepare_bhat_execution(
        question, language, model_override, user_id, user_name, last_member_code=last_member_code, history=history
    )
    answer = prep["answer"]
    source = prep["source"]
    highlight_path = prep["highlight_path"]
    streamed_any = False

    if answer:
        answer = _humanize_bhat_persona(answer, question, prep["lang"], source, history=prep.get("history"))
        words = answer.split(" ")
        for idx, w in enumerate(words):
            tok = w + (" " if idx < len(words) - 1 else "")
            yield f"data: {_json.dumps({'type': 'token', 'token': tok}, ensure_ascii=False)}\n\n"
            _time.sleep(0.03)
        streamed_any = True

    if not streamed_any and prep["provider"] in ("auto", "ollama"):
        try:
            chunks: list[str] = []
            with httpx.stream(
                "POST",
                f"{prep['base_url']}/api/chat",
                json={
                    "model": prep["model"],
                    "stream": True,
                    "options": {"temperature": prep["llm_temp"], "num_predict": prep["llm_max_tok"]},
                    "messages": prep["chat_messages"],
                },
                timeout=httpx.Timeout(18.0, connect=1.5),
            ) as resp:
                resp.raise_for_status()
                for line in resp.iter_lines():
                    if not line:
                        continue
                    data = _json.loads(line)
                    tok = (data.get("message") or {}).get("content") or ""
                    if tok:
                        chunks.append(tok)
                        yield f"data: {_json.dumps({'type': 'token', 'token': tok}, ensure_ascii=False)}\n\n"
            if chunks:
                answer = "".join(chunks).strip()
                source = "ollama"
                streamed_any = True
        except Exception:
            streamed_any = False

    if not streamed_any and prep["provider"] in ("auto", "gemini", "openai"):
        cloud_ans, cloud_src = _try_cloud_llm(
            prep["system_prompt"], question.strip(), settings=prep["settings"], provider=prep["provider"]
        )
        if cloud_ans:
            answer = cloud_ans
            source = cloud_src or "cloud"
            words = answer.split(" ")
            for idx, w in enumerate(words):
                tok = w + (" " if idx < len(words) - 1 else "")
                yield f"data: {_json.dumps({'type': 'token', 'token': tok}, ensure_ascii=False)}\n\n"
                _time.sleep(0.025)
            streamed_any = True

    if not streamed_any:
        answer, highlight_path = _deterministic_fallback_answer(
            question,
            prep["lang"],
            prep["members"],
            mem_ctx=prep["mem_ctx"],
            last_member_code=last_member_code,
            history=history,
            user_id=user_id,
        )
        source = "database_fallback"
        answer = _humanize_bhat_persona(answer, question, prep["lang"], source, history=prep.get("history"))
        words = answer.split(" ")
        for idx, w in enumerate(words):
            tok = w + (" " if idx < len(words) - 1 else "")
            yield f"data: {_json.dumps({'type': 'token', 'token': tok}, ensure_ascii=False)}\n\n"
            _time.sleep(0.03)

    final_res = _finalize_bhat_result(
        question, answer, prep, source, highlight_path, user_id, user_name, action_type
    )
    yield f"data: {_json.dumps({'type': 'done', **final_res}, ensure_ascii=False, default=str)}\n\n"


def ask_ollama_family_assistant(
    question: str,
    language: str = "hi",
    model_override: str | None = None,
    user_id: str = "guest",
    user_name: str = "Family Guest",
    action_type: str = "ai_chat",
) -> dict[str, Any]:
    """Alias delegating to ask_bhat_assistant."""
    return ask_bhat_assistant(
        question=question,
        language=language,
        model_override=model_override,
        user_id=user_id,
        user_name=user_name,
        action_type=action_type,
    )


def generate_member_shayari_and_title(
    member_code: str,
    language: str = "hi",
) -> dict[str, Any]:
    """Generate personalized Hindi/Rajasthani/Marwadi/Hinglish/English Shayari, Title Badge & Name Meaning."""
    member = db.get_member_by_code(member_code)
    if not member:
        raise ValueError(f"Member '{member_code}' not found.")

    lang = language if language in SUPPORTED_LANGUAGES else "hi"
    name = member["member_name"]
    name_hi = member.get("member_name_hi") or name
    gen = int(member.get("generation", 0))
    rel = member.get("relationship") or "Family Star"
    father = member.get("father_name") or "Chhabra Elders"
    father_hi = member.get("father_name_hi") or father
    spouse = member.get("spouse_name") or ""
    spouse_hi = member.get("spouse_name_hi") or spouse
    city = member.get("current_city") or "खण्डेला (सीकर)"

    settings = db.get_settings()
    base_url = (settings.get("ollama_base_url") or "http://localhost:11434").rstrip("/")
    model = (settings.get("ollama_model") or "llama3.1:latest").strip()

    if lang in ("hi", "raj", "mwr"):
        dialect = "शुद्ध हिंदी" if lang == "hi" else ("मीठी राजस्थानी" if lang == "raj" else "मारवाड़ी")
        prompt = (
            f"छाबड़ा परिवार के सदस्य '{name_hi}' (पीढ़ी {gen}, पिता: {father_hi}, रिश्ता: {rel}, "
            f"शहर: {city}{', जीवनसाथी: ' + spouse_hi if spouse_hi else ''}) के लिए {dialect} में:\n"
            f"1) एक प्यारी उपाधि\n"
            f"2) नाम का सुंदर अर्थ (1 वाक्य)\n"
            f"3) 2 से 4 पंक्तियों की सुंदर शायरी।\n"
            f"केवल JSON में उत्तर दें: {{\"title\": \"...\", \"name_meaning\": \"...\", \"shayari\": \"...\"}}"
        )
    elif lang == "hinglish":
        prompt = (
            f"Chhabra family member '{name}' (Gen {gen}, Father: {father}, Relation: {rel}, City: {city}) ke liye:\n"
            f"1) Ek cool affectionate Hinglish title\n"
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
            timeout=httpx.Timeout(10.0, connect=1.5),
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
                    "member_name_hi": name_hi,
                    "title": parsed["title"],
                    "name_meaning": parsed.get("name_meaning") or "",
                    "shayari": parsed["shayari"],
                    "language": lang,
                    "source": "ollama",
                }
    except Exception:
        pass

    if lang in ("hi", "raj", "mwr"):
        if gen == 0:
            title = "👑 छाबड़ा वंश के आदि गौरव व वटवृक्ष"
            meaning = f"{name_hi} — शुद्ध संस्कार, नेतृत्व और अटूट पारिवारिक एकता के प्रतीक।"
            shayari = (
                f"खण्डेला की मिट्टी से निकली जो पावन धारा,\n"
                f"{name_hi} के आशीष से रोशन है छाबड़ा परिवार सारा।\n"
                f"ओरल माता की कृपा और महावीर का ध्यान सदा,\n"
                f"पीढ़ियों तक गूंजेगा इनका यश और सत्कार सदा!"
            )
        elif gen <= 2:
            title = "🌟 परिवार के अनमोल मार्गदर्शक स्तंभ"
            meaning = f"{name_hi} — धैर्य, स्नेह और कुल की परंपरा को संजोने वाले मार्गदर्शक।"
            shayari = (
                f"{father_hi} की परंपरा को आगे बढ़ाया है,\n"
                f"{name_hi} ने हर रिश्ते को दिल से निभाया है।\n"
                f"मुस्कान इनकी घर की सबसे बड़ी दौलत है,\n"
                f"इनके साए में ही सारा परिवार मुस्कुराया है!"
            )
        elif gen == 3:
            title = "✨ परिवार के सबसे कूल व दिलदार सितारे"
            meaning = f"{name_hi} — हर महफ़िल में खुशियां बिखेरने वाले ऊर्जावान व्यक्तित्व।"
            shayari = (
                f"संस्कार और स्टाइल का अद्भुत संगम हैं {name_hi},\n"
                f"हर महफ़िल की रौनक और सबके हमदम हैं {name_hi}।\n"
                f"{spouse_hi + ' संग जीवन की बगिया महके सदा, ' if spouse_hi else ''}"
                f"छाबड़ा परिवार के गौरवशाली कदम हैं {name_hi}!"
            )
        else:
            title = "🚀 नई पीढ़ी के सुपरस्टार व डिजिटल रत्न"
            meaning = f"{name_hi} — आधुनिक सोच और पारिवारिक संस्कारों की चमकती मिसाल।"
            shayari = (
                f"{father_hi} का मान और पुरखों का अभिमान हैं {name_hi},\n"
                f"छाबड़ा कुल के भविष्य की सबसे चमकती पहचान हैं {name_hi}।\n"
                f"ख्वाब बड़े, दिल सच्चा और हौसलों की उड़ान है,\n"
                f"{city} से खण्डेला तक इनकी अपनी अलग ही शान है!"
            )
        if lang == "raj":
            title = title + " • खम्मा घणी सा"
        elif lang == "mwr":
            title = title + " • मारवाड़ गौरव"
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
        "member_name_hi": name_hi,
        "title": title,
        "name_meaning": meaning,
        "shayari": shayari,
        "language": lang,
        "source": "curated",
    }


def generate_birthday_wish(
    member_code: str,
    language: str = "hi",
) -> dict[str, Any]:
    """Generate personalized Birthday Wishes & Hindi Shayari for a member."""
    member = db.get_member_by_code(member_code)
    if not member:
        raise ValueError(f"Member '{member_code}' not found.")

    lang = language if language in SUPPORTED_LANGUAGES else "hi"
    name = member["member_name"]
    name_hi = member.get("member_name_hi") or name
    dob = member.get("date_of_birth") or ""
    father_hi = member.get("father_name_hi") or member.get("father_name") or "छाबड़ा कुल"

    wish_hi = (
        f"🎂 जन्मदिन की हार्दिक शुभकामनाएं, {name_hi} जी!\n"
        f"महावीर भगवान की असीम कृपा व कुलदेवी ओरल माता (ओरिल देवी) का आशीर्वाद सदा आप पर बना रहे।"
    )
    shayari_hi = (
        f"खुशियों से भरा रहे आपका हर दिन, हर साल,\n"
        f"महावीर भगवान व ओरल माता करें जीवन खुशहाल।\n"
        f"{father_hi} के संस्कारों की चमक यूं ही बढ़ती रहे,\n"
        f"{name_hi}, जन्मदिन मुबारक हो — हर दुआ कबूल रहे!"
    )

    if lang == "raj":
        wish_text = f"🎂 जय जिनेन्द्र सा! घणा-घणा जन्मदिन मुबारक हो सा {name_hi}! महावीर भगवान अर ओरल माता री कृपा सदा बणी रेवे।"
    elif lang == "mwr":
        wish_text = f"🎂 जय जिनेन्द्र सा, जन्मदिन री घणी बधाई {name_hi}! थे सदा स्वस्थ अर खुश रहो, महावीर भगवान व ओरल माता रो आशीर्वाद बण्यो रेवे!"
    elif lang == "hinglish":
        wish_text = f"🎂 Jai Jinendra! Happy Birthday {name}! Mahaveer Bhagwan aur Kuldevi Oral Mata ka aashirwad hamesha aapke saath rahe!"
    elif lang == "en":
        wish_text = f"🎂 Jai Jinendra! Warmest Happy Birthday to {name}! May Mahaveer Bhagwan and Kuldevi Oral Mata bless you with joy, health, and prosperity."
    else:
        wish_text = wish_hi

    return {
        "member_code": member["member_code"],
        "member_name": name,
        "member_name_hi": name_hi,
        "date_of_birth": dob,
        "birthday_wish": wish_text,
        "hindi_shayari": shayari_hi,
        "language": lang,
        "profile_pic_url": member.get("profile_pic_url") or "",
    }


def manage_relationship_prompt(
    member_code: str,
    prompt_text: str,
    language: str = "hi",
) -> dict[str, Any]:
    """Parse a natural prompt from an approved logged-in member to set parent, spouse, in-laws, or add a child."""
    import json as _json
    import re

    member = db.get_member_by_code(member_code)
    if not member:
        raise ValueError(f"Member '{member_code}' not found.")
    if (member.get("approval_status") or "approved") != "approved":
        raise PermissionError("Your account is awaiting Superadmin approval before you can manage relationships.")

    lang = language if language in SUPPORTED_LANGUAGES else "hi"
    members = db.list_members()
    settings = db.get_settings()
    base_url = (settings.get("ollama_base_url") or "http://localhost:11434").rstrip("/")
    model = (settings.get("ollama_model") or "llama3.1:latest").strip()

    parsed: dict[str, Any] = {}
    try:
        member_list_str = ", ".join(f"{m['member_code']}:{m['member_name']}" for m in members)
        extract_prompt = (
            f"User {member['member_code']} ({member['member_name']}) wants to update their family relationship:\n"
            f"Prompt: '{prompt_text}'\n"
            f"Existing members: {member_list_str}\n"
            "Return ONLY JSON with keys: "
            "{\"action\":\"set_parent|set_spouse|add_child|unclear\", "
            "\"parent_code\":\"\", \"spouse_name\":\"\", \"spouse_father_name\":\"\", "
            "\"spouse_mother_name\":\"\", \"relationship\":\"\", "
            "\"child_name\":\"\", \"child_gender\":\"Male|Female\"}"
        )
        resp = httpx.post(
            f"{base_url}/api/chat",
            json={"model": model, "stream": False, "messages": [{"role": "user", "content": extract_prompt}]},
            timeout=httpx.Timeout(8.0, connect=1.5),
        )
        resp.raise_for_status()
        raw = ((resp.json().get("message") or {}).get("content") or "").strip()
        s_i, e_i = raw.find("{"), raw.rfind("}")
        if s_i != -1 and e_i > s_i:
            parsed = _json.loads(raw[s_i : e_i + 1])
    except Exception:
        parsed = {}

    low = prompt_text.lower()
    if not parsed.get("action") or parsed.get("action") == "unclear":
        matched_other = [m for m in _detect_mentioned_members(prompt_text, members) if m["member_code"] != member["member_code"]]
        if any(k in low for k in ("add son", "add my son", "add daughter", "add my daughter", "add child", "mera beta", "meri beti", "putra", "putri", "beta jodo", "beti jodo", "बेटा", "बेटी")):
            child_m = re.search(r"(?:son|daughter|child|beta|beti|putra|putri|बेटा|बेटी)\s*(?:is|named|ka naam|:|-)?\s*([A-Za-z\u0900-\u097f]+(?:\s+[A-Za-z\u0900-\u097f]+)?)", prompt_text, re.IGNORECASE)
            child_name = child_m.group(1).strip() if child_m else ""
            is_daughter = any(k in low for k in ("daughter", "beti", "putri", "बेटी"))
            parsed = {
                "action": "add_child" if child_name else "unclear",
                "child_name": child_name.title() if child_name.isascii() else child_name,
                "child_gender": "Female" if is_daughter else "Male",
            }
        elif any(k in low for k in ("wife", "spouse", "husband", "patni", "pati", "पत्नी", "पति", "शादी", "married", "sasur", "saas")):
            sp_m = re.search(r"(?:wife|spouse|husband|patni|pati|married to|पत्नी|पति)\s*(?:is|ka naam|:|-|to)?\s*([A-Za-z\u0900-\u097f]+(?:\s+[A-Za-z\u0900-\u097f]+)?)", prompt_text, re.IGNORECASE)
            sf_m = re.search(r"(?:father[- ]in[- ]law|sasur(?:\s*ji)?|ससुर)\s*(?:is|:|-)?\s*([A-Za-z\u0900-\u097f]+(?:\s+[A-Za-z\u0900-\u097f]+)?)", prompt_text, re.IGNORECASE)
            sm_m = re.search(r"(?:mother[- ]in[- ]law|saas(?:\s*ji)?|सास)\s*(?:is|:|-)?\s*([A-Za-z\u0900-\u097f]+(?:\s+[A-Za-z\u0900-\u097f]+)?)", prompt_text, re.IGNORECASE)
            parsed = {
                "action": "set_spouse",
                "spouse_name": sp_m.group(1).strip() if sp_m else "",
                "spouse_father_name": sf_m.group(1).strip() if sf_m else "",
                "spouse_mother_name": sm_m.group(1).strip() if sm_m else "",
            }
        elif any(k in low for k in ("father", "parent", "pitaji", "pita", "mother", "mata", "पिता", "माता", "under")) and matched_other:
            parsed = {"action": "set_parent", "parent_code": matched_other[0]["member_code"]}
        elif matched_other:
            parsed = {"action": "set_parent", "parent_code": matched_other[0]["member_code"]}

    action = parsed.get("action") or "unclear"
    created_child = None
    updated_member = member

    if action == "set_parent" and parsed.get("parent_code"):
        updated_member = db.reparent_member(member["member_code"], parsed["parent_code"])
        if parsed.get("relationship"):
            updated_member = db.update_member_profile(member["member_code"], {"relationship": parsed["relationship"]})
        reply = (
            f"✅ आपका वंश संबंध अपडेट हो गया है! अब आपके अभिभावक {updated_member['father_name']} ({updated_member['parent_code']}) हैं।"
            if lang in ("hi", "raj", "mwr")
            else f"✅ Relationship updated! Your parent is now {updated_member['father_name']} ({updated_member['parent_code']})."
        )
    elif action == "set_spouse" and (parsed.get("spouse_name") or parsed.get("spouse_father_name") or parsed.get("spouse_mother_name")):
        prof_updates = {}
        if parsed.get("spouse_name"):
            prof_updates["spouse_name"] = parsed["spouse_name"]
        if parsed.get("spouse_father_name"):
            prof_updates["spouse_father_name"] = parsed["spouse_father_name"]
        if parsed.get("spouse_mother_name"):
            prof_updates["spouse_mother_name"] = parsed["spouse_mother_name"]
        updated_member = db.update_member_profile(member["member_code"], prof_updates)
        reply = (
            f"✅ जीवनसाथी / ससुराल विवरण अपडेट हो गया: {updated_member.get('spouse_name') or 'Saved'}।"
            if lang in ("hi", "raj", "mwr")
            else f"✅ Spouse / in-law relationship updated: {updated_member.get('spouse_name') or 'Saved'}."
        )
    elif action == "add_child" and parsed.get("child_name"):
        c_gender = parsed.get("child_gender") or "Male"
        c_rel = "Daughter" if c_gender == "Female" else "Son"
        created_child = db.upsert_member(
            {
                "member_name": parsed["child_name"],
                "parent_code": member["member_code"],
                "gender": c_gender,
                "relationship": c_rel,
                "approval_status": "approved",
                "bio_notes": f"Added by {member['member_name']} via Manage Relationship prompt",
            }
        )
        updated_member = db.get_member_by_code(member["member_code"]) or member
        reply = (
            f"✅ {created_child['member_name']} ({created_child['member_code']}) को आपकी संतान ({c_rel}) के रूप में जोड़ दिया गया है!"
            if lang in ("hi", "raj", "mwr")
            else f"✅ Added {created_child['member_name']} ({created_child['member_code']}) as your {c_rel} on the family tree!"
        )
    else:
        return {
            "status": "needs_clarification",
            "action_taken": "none",
            "reply": (
                "कृपया स्पष्ट लिखें — जैसे: 'मेरे पिता सुरेश चंद जैन हैं', 'मेरी पत्नी पूजा है', या 'मेरा बेटा आरव जोड़ें'।"
                if lang in ("hi", "raj", "mwr")
                else "Please describe the relationship clearly, e.g.: 'Set my parent to Suresh Chand Jain', 'My wife is Pooja', or 'Add my son Aarav'."
            ),
            "updated_member": member,
            "created_child": None,
        }

    db.log_activity(
        user_id=member["member_code"],
        user_name=member["member_name"],
        action_type="manage_relationship",
        target_member_id=(created_child or updated_member)["member_code"],
        ai_transcript=f"Prompt: {prompt_text} | {reply}",
    )
    return {
        "status": "applied",
        "action_taken": action,
        "reply": reply,
        "updated_member": updated_member,
        "created_child": created_child,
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

    lang = language if language in SUPPORTED_LANGUAGES else "hi"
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
        if lang in ("hi", "raj", "mwr"):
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
        if lang in ("hi", "raj", "mwr"):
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
        if lang in ("hi", "raj", "mwr"):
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

    lang = language if language in SUPPORTED_LANGUAGES else "hi"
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
            if lang in ("hi", "raj", "mwr"):
                q_text = f"{m.get('member_name_hi') or m['member_name']} के दादाजी कौन हैं?"
            elif lang == "hinglish":
                q_text = f"{m['member_name']} ke Dadaji (Grandfather) kaun hain?"
            else:
                q_text = f"Who is {m['member_name']}'s grandfather?"
        else:
            correct = parent["member_name"]
            if lang in ("hi", "raj", "mwr"):
                q_text = f"{m.get('member_name_hi') or m['member_name']} के पिताजी कौन हैं?"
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


def export_family_excel_bytes() -> bytes:
    """Export all members from the database into an Excel workbook matching the user's template + full 38-col DB sheet."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

    members = db.list_members()
    by_parent: dict[str | None, list[dict[str, Any]]] = {}
    for m in members:
        by_parent.setdefault(m.get("parent_code"), []).append(m)

    wb = Workbook()
    ws = wb.active
    ws.title = "Family Matrix"

    headers = [
        "Member",
        "wife",
        "husband",
        "son 1",
        "son 2",
        "son 3",
        "son 4",
        "son 5",
        "daughter 1",
        "daughter 2",
        "daughter 3",
        "daughter 4",
    ]
    ws.append(headers)

    thin = Side(border_style="thin", color="000000")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    wrap_align = Alignment(wrap_text=True, vertical="center")

    fill_member = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
    fill_spouse = PatternFill(start_color="FCE7F3", end_color="FCE7F3", fill_type="solid")
    fill_son = PatternFill(start_color="DBEAFE", end_color="DBEAFE", fill_type="solid")
    fill_daughter = PatternFill(start_color="D1FAE5", end_color="D1FAE5", fill_type="solid")

    for col_idx, h in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col_idx)
        if col_idx == 1:
            cell.font = Font(bold=True, underline="single", size=11, color="111827")
            cell.fill = fill_member
        elif h in ("wife", "husband"):
            cell.font = Font(bold=True, size=11, color="831843")
            cell.fill = fill_spouse
        elif h.startswith("son"):
            cell.font = Font(bold=True, size=11, color="1E3A8A")
            cell.fill = fill_son
        else:
            cell.font = Font(bold=True, size=11, color="065F46")
            cell.fill = fill_daughter
        cell.border = border
        cell.alignment = wrap_align

    for row_idx, m in enumerate(members, start=2):
        children = by_parent.get(m["member_code"], [])
        sons = [c["member_name"] for c in children if (c.get("gender") or "").lower() != "female"]
        daughters = [c["member_name"] for c in children if (c.get("gender") or "").lower() == "female"]
        gender = (m.get("gender") or "").lower()
        wife = (m.get("spouse_name") or "") if gender != "female" else ""
        husband = (m.get("spouse_name") or "") if gender == "female" else ""

        row_vals = [
            m["member_name"],
            wife,
            husband,
            *(sons[:5] + [""] * max(0, 5 - len(sons))),
            *(daughters[:4] + [""] * max(0, 4 - len(daughters))),
        ]
        ws.append(row_vals)
        for col_idx in range(1, len(headers) + 1):
            c = ws.cell(row=row_idx, column=col_idx)
            c.border = border
            c.alignment = wrap_align

    col_widths = [22, 16, 16, 18, 16, 15, 13, 13, 15, 15, 16, 14]
    for idx, width in enumerate(col_widths, start=1):
        ws.column_dimensions[ws.cell(row=1, column=idx).column_letter].width = width

    # Sheet 2: Complete DB Dump (all 38 columns available in DB with color-grouped headers)
    ws2 = wb.create_sheet("Full DB Data")
    dir_cols = [
        "id", "member_code", "member_name", "member_name_hi", "gender", "date_of_birth", "mobile_number", "email", "profile_pic_url",
        "generation", "generation_title", "parent_code", "father_name", "father_name_hi", "mother_name", "relationship",
        "primary_branch", "sub_branch", "offspring_count", "lineage_path", "lineage_path_hi", "display_order",
        "spouse_name", "spouse_name_hi", "spouse_father_name", "spouse_mother_name", "spouse_origin", "marriage_date",
        "ancestral_origin", "current_city", "current_address", "map_place_name", "latitude", "longitude",
        "occupation", "bio_notes", "approval_status", "updated_at",
    ]
    ws2.append(dir_cols)
    for col_idx, col_name in enumerate(dir_cols, start=1):
        c = ws2.cell(row=1, column=col_idx)
        c.font = Font(bold=True, size=10, color="111827")
        if col_idx <= 9:
            c.fill = fill_member
        elif col_idx <= 22:
            c.fill = fill_son
        elif col_idx <= 28:
            c.fill = fill_spouse
        elif col_idx <= 34:
            c.fill = fill_daughter
        else:
            c.fill = PatternFill(start_color="E5E7EB", end_color="E5E7EB", fill_type="solid")
        c.border = border
        c.alignment = wrap_align
        ws2.column_dimensions[c.column_letter].width = max(14, len(col_name) + 4)

    for r_idx, m in enumerate(members, start=2):
        ws2.append([m.get(col) if m.get(col) is not None else "" for col in dir_cols])
        for col_idx in range(1, len(dir_cols) + 1):
            c = ws2.cell(row=r_idx, column=col_idx)
            c.border = border
            c.alignment = wrap_align

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()

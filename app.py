"""Interactive dark-mode Streamlit UI for the Chhabra Family Tree & Lineage Portal."""

from __future__ import annotations

import asyncio
import os
from typing import Any

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

import db
import services
from dnd_tree_component import render_dnd_tree

load_dotenv()

st.set_page_config(
    page_title="Chhabra Family Tree & Lineage Portal",
    page_icon=":material/account_tree:",
    layout="wide",
)

# Ensure schema & default settings exist on startup
if "schema_initialized" not in st.session_state:
    try:
        db.init_schema()
        st.session_state["schema_initialized"] = True
        st.session_state["db_error"] = None
    except Exception as exc:
        st.session_state["schema_initialized"] = False
        st.session_state["db_error"] = str(exc)

# Initialize session state defaults
_settings = db.get_settings() if st.session_state.get("schema_initialized") else {
    "admin_mobile": "8946919241",
    "ollama_base_url": "http://localhost:11434",
    "ollama_model": "llama3.1:latest",
    "default_language": "en",
    "voice_gender": "female",
    "voice_rate": "+0%",
    "github_repo": "",
    "vercel_project": "",
}

for k, v in {
    "lang": _settings.get("default_language", "en"),
    "voice_gender": _settings.get("voice_gender", "female"),
    "admin_authenticated": False,
    "admin_otp_preview": "",
    "member_auth": None,
    "member_otp_preview": "",
    "edit_target_code": "",
    "add_parent_code": "",
    "chat_history": [],
    "last_tts_audio": None,
    "last_tts_caption": "",
}.items():
    if k not in st.session_state:
        st.session_state[k] = v


TEXT = {
    "en": {
        "title": "Chhabra Family Tree & Lineage Portal",
        "subtitle": "Khandela (Sikar, Rajasthan) • PostgreSQL + FastAPI (:7006) + Ollama AI + Indian Voice",
        "tab_admin": "Superadmin Tree Setup & Manager",
        "tab_member": "Member Mobile Login & Profile Editor",
        "tab_dir": "Family Tree & Directory",
        "seed_btn": "Seed 22 Chhabra Family Members (CHB-01 to CHB-22)",
        "overwrite_lbl": "Overwrite tree-structure columns on re-seed (preserves custom mobiles & profiles)",
        "dnd_title": "Interactive Drag & Drop Family Tree",
        "dnd_desc": "Drag any member card onto another member card to change their parent and recalculate lineage in PostgreSQL.",
        "add_edit_title": "Add, Edit or Delete Family Member (with Wife & In-Laws)",
        "settings_title": "Backend Admin Settings (Ollama, Indian Voice, GitHub & Vercel)",
        "login_title": "Mobile Number OTP Login",
        "profile_title": "My Lineage & Self-Service Profile Editor",
        "dir_title": "Filterable Family Directory",
        "hier_title": "Indented Parent-Child Hierarchy",
        "cte_title": "PostgreSQL Recursive CTE (WITH RECURSIVE) View",
        "ai_title": "Bilingual Family AI Assistant (English / Hindi) & Indian Voice",
    },
    "hi": {
        "title": "छाबड़ा परिवार वंश वृक्ष एवं सदस्य पोर्टल",
        "subtitle": "खण्डेला (सीकर, राजस्थान) • PostgreSQL + FastAPI (:7006) + Ollama AI + भारतीय आवाज़",
        "tab_admin": "सुपरएडमिन ट्री सेटअप व प्रबंधन",
        "tab_member": "सदस्य मोबाइल लॉगिन व प्रोफ़ाइल संपादक",
        "tab_dir": "परिवार वृक्ष एवं निर्देशिका",
        "seed_btn": "सभी 22 छाबड़ा परिवार सदस्य सीड करें (CHB-01 से CHB-22)",
        "overwrite_lbl": "री-सीड पर ट्री संरचना अपडेट करें (कस्टम मोबाइल व प्रोफ़ाइल सुरक्षित रहेंगे)",
        "dnd_title": "इंटरैक्टिव ड्रैग एंड ड्रॉप परिवार वृक्ष",
        "dnd_desc": "किसी भी सदस्य कार्ड को खींचकर दूसरे सदस्य पर छोड़ें — डेटाबेस में माता-पिता व पीढ़ी स्वतः अपडेट होगी।",
        "add_edit_title": "सदस्य जोड़ें, संपादित करें या हटाएं (पत्नी व ससुराल विवरण सहित)",
        "settings_title": "बैकएंड एडमिन सेटिंग्स (Ollama, भारतीय आवाज़, GitHub व Vercel)",
        "login_title": "मोबाइल नंबर OTP लॉगिन",
        "profile_title": "मेरा वंश क्रम व स्वयं-सेवा प्रोफ़ाइल संपादक",
        "dir_title": "फ़िल्टर करने योग्य परिवार निर्देशिका",
        "hier_title": "इंडेंटेड माता-पिता-संतान वंश क्रम",
        "cte_title": "PostgreSQL रिकर्सिव CTE (WITH RECURSIVE) दृश्य",
        "ai_title": "द्विभाषी परिवार AI सहायक (हिंदी / अंग्रेज़ी) व भारतीय आवाज़",
    },
}


def run_async_tts(text: str, lang: str, voice_gender: str, rate: str = "+0%") -> tuple[bytes, str] | None:
    try:
        return asyncio.run(
            services.synthesize_indian_speech(
                text=text,
                language=lang,
                voice_gender=voice_gender,
                rate=rate,
            )
        )
    except Exception:
        return None


def t(key: str) -> str:
    lang = st.session_state["lang"]
    if lang == "hi":
        return TEXT["hi"][key]
    return TEXT["en"][key]


# ---------------------------------------------------------------------------
# Sidebar Controls (Language, Indian Voice, Live DB Status, FastAPI Link)
# ---------------------------------------------------------------------------

with st.sidebar:
    st.markdown("### :material/translate: Language / भाषा")
    selected_lang = st.segmented_control(
        "Interface & AI Language",
        options=["en", "hi", "hinglish"],
        format_func=lambda x: "English" if x == "en" else ("हिंदी" if x == "hi" else "Hinglish"),
        default=st.session_state["lang"] if st.session_state["lang"] in ("en", "hi", "hinglish") else "hinglish",
        key="sidebar_lang_ctrl",
    )
    if selected_lang and selected_lang != st.session_state["lang"]:
        st.session_state["lang"] = selected_lang
        st.rerun()

    st.markdown("### :material/record_voice_over: Indian Voice / भारतीय आवाज़")
    selected_voice = st.segmented_control(
        "Indian TTS Voice Gender",
        options=["female", "male"],
        format_func=lambda x: "Indian Female" if x == "female" else "Indian Male",
        default=st.session_state["voice_gender"],
        key="sidebar_voice_ctrl",
    )
    if selected_voice and selected_voice != st.session_state["voice_gender"]:
        st.session_state["voice_gender"] = selected_voice
        st.rerun()

    st.divider()
    api_port = os.getenv("API_PORT", "7006")
    st.link_button(
        f"Open FastAPI Portal (:{api_port})",
        f"http://localhost:{api_port}",
        icon=":material/open_in_new:",
        width="stretch",
    )
    st.link_button(
        "FastAPI Swagger Docs",
        f"http://localhost:{api_port}/docs",
        icon=":material/api:",
        width="stretch",
    )

    if st.session_state.get("db_error"):
        st.error(
            st.session_state["db_error"],
            title="PostgreSQL Connection Error",
        )
    else:
        health = db.check_db_health()
        if health["connected"]:
            st.success(f"Connected • {health['member_count']} members", title="PostgreSQL Ready")
        else:
            st.error(health.get("error", "Unavailable"), title="PostgreSQL Offline")


# ---------------------------------------------------------------------------
# Page Header & KPI Strip
# ---------------------------------------------------------------------------

st.title(f":material/account_tree: {t('title')}")
st.caption(t("subtitle"))

if st.session_state.get("db_error"):
    st.error(
        "Configure `DATABASE_URL` in `.env` and ensure PostgreSQL is running, then reload.",
        title="Database Not Connected",
    )
    st.stop()

members = db.list_members()

kpi_cols = st.columns(4)
with kpi_cols[0]:
    with st.container(border=True):
        st.metric("Total Members", len(members))
with kpi_cols[1]:
    with st.container(border=True):
        gens = len({m["generation"] for m in members}) if members else 0
        st.metric("Generations", gens)
with kpi_cols[2]:
    with st.container(border=True):
        spouses = sum(1 for m in members if (m.get("spouse_name") or "").strip())
        st.metric("Spouse / In-Laws Recorded", spouses)
with kpi_cols[3]:
    with st.container(border=True):
        branches = len({m["primary_branch"] for m in members if m["primary_branch"] != "Patriarch Line"})
        st.metric("Primary Branches", branches)

tab_admin, tab_member, tab_directory = st.tabs(
    [
        f":material/admin_panel_settings: {t('tab_admin')}",
        f":material/smartphone: {t('tab_member')}",
        f":material/groups: {t('tab_dir')}",
    ]
)

# ===========================================================================
# TAB 1: SUPERADMIN TREE SETUP & MANAGER
# ===========================================================================

with tab_admin:
    settings = db.get_settings()
    admin_mobile_cfg = settings.get("admin_mobile", "8946919241")

    with st.container(border=True):
        st.subheader(f":material/verified_user: Superadmin Access (Admin Mobile: {admin_mobile_cfg})")
        if not st.session_state["admin_authenticated"]:
            c1, c2, c3, c4 = st.columns([2, 2, 1.5, 1.5], vertical_alignment="bottom")
            adm_mob = c1.text_input("Admin Mobile Number", value=admin_mobile_cfg, key="adm_mob_in")
            adm_code = c2.text_input(
                "OTP or Admin PIN",
                type="password",
                placeholder="Enter OTP or PIN (8946)",
                key="adm_code_in",
            )
            if c3.button("Send Admin OTP", width="stretch", icon=":material/sms:"):
                try:
                    otp_res = db.request_otp(adm_mob)
                    st.session_state["admin_otp_preview"] = f"Demo Admin OTP: {otp_res['otp_code']}"
                except Exception as exc:
                    st.error(str(exc))
            if c4.button("Unlock Admin", type="primary", width="stretch", icon=":material/lock_open:"):
                clean_mob = "".join(ch for ch in adm_mob if ch.isdigit())
                clean_cfg = "".join(ch for ch in admin_mobile_cfg if ch.isdigit())
                if clean_mob != clean_cfg:
                    st.error("Only configured superadmin mobile is authorized.")
                elif adm_code.strip() == settings.get("admin_pin", "8946"):
                    st.session_state["admin_authenticated"] = True
                    st.rerun()
                else:
                    try:
                        res = db.verify_otp(clean_mob, adm_code.strip())
                        if res["verified"]:
                            st.session_state["admin_authenticated"] = True
                            st.rerun()
                    except Exception as exc:
                        st.error(str(exc))
            if st.session_state["admin_otp_preview"]:
                st.info(st.session_state["admin_otp_preview"])
        else:
            col_ok, col_out = st.columns([4, 1], vertical_alignment="center")
            col_ok.success(f"Superadmin authenticated ({admin_mobile_cfg})")
            if col_out.button("Lock Admin", icon=":material/lock:", width="stretch"):
                st.session_state["admin_authenticated"] = False
                st.rerun()

    if st.session_state["admin_authenticated"]:
        # 1A. One-click Seed
        with st.container(border=True):
            st.subheader(f":material/database: {t('seed_btn')}")
            sc1, sc2 = st.columns([3, 1.5], vertical_alignment="center")
            overwrite_opt = sc1.checkbox(t("overwrite_lbl"), value=False, key="seed_overwrite_cb")
            if sc2.button("Seed Family Tree", type="primary", width="stretch", icon=":material/forest:"):
                res = db.seed_family_tree(overwrite_structure=overwrite_opt)
                st.success(
                    f"Seed complete: {res['inserted']} inserted, {res['updated']} updated, {res['skipped']} skipped."
                )
                st.rerun()

        # 1B. Interactive Drag & Drop Tree
        with st.container(border=True):
            st.subheader(f":material/drag_indicator: {t('dnd_title')}")
            st.caption(t("dnd_desc"))
            dnd_res = render_dnd_tree(
                members,
                language=st.session_state["lang"],
                key="admin_dnd_tree",
            )
            if dnd_res and getattr(dnd_res, "move", None):
                mv = dnd_res.move
                try:
                    moved = db.reparent_member(mv["member_code"], mv.get("new_parent_code"))
                    st.toast(f"Moved {moved['member_code']} -> Parent: {moved.get('parent_code') or 'Root'}")
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))
            if dnd_res and getattr(dnd_res, "select", None):
                sel = dnd_res.select
                if sel.get("action") == "edit":
                    st.session_state["edit_target_code"] = sel["member_code"]
                    st.session_state["add_parent_code"] = ""
                    st.rerun()
                elif sel.get("action") == "add_child":
                    st.session_state["edit_target_code"] = ""
                    st.session_state["add_parent_code"] = sel["member_code"]
                    st.rerun()

        # 1C. Add / Edit / Delete Member Form (with Wife & In-laws)
        with st.container(border=True):
            st.subheader(f":material/person_add: {t('add_edit_title')}")
            code_options = ["+ New Member"] + [f"{m['member_code']} — {m['member_name']}" for m in members]
            default_idx = 0
            if st.session_state["edit_target_code"]:
                for idx, opt in enumerate(code_options):
                    if opt.startswith(st.session_state["edit_target_code"] + " "):
                        default_idx = idx
                        break

            chosen = st.selectbox(
                "Select existing member to Edit/Delete, or choose '+ New Member'",
                options=code_options,
                index=default_idx,
                key="admin_member_selector",
            )
            editing_member: dict[str, Any] | None = None
            if chosen != "+ New Member":
                chosen_code = chosen.split(" — ", 1)[0]
                editing_member = db.get_member_by_code(chosen_code)

            parent_choices = ["(Root / No Parent)"] + [f"{m['member_code']} — {m['member_name']}" for m in members]
            default_parent_idx = 0
            target_parent_code = (
                (editing_member or {}).get("parent_code")
                or st.session_state.get("add_parent_code")
                or ""
            )
            if target_parent_code:
                for idx, opt in enumerate(parent_choices):
                    if opt.startswith(target_parent_code + " "):
                        default_parent_idx = idx
                        break

            with st.form("admin_member_form"):
                r1c1, r1c2, r1c3, r1c4 = st.columns(4)
                f_code = r1c1.text_input(
                    "Member Code",
                    value=(editing_member or {}).get("member_code") or db.next_member_code(),
                    disabled=editing_member is not None,
                )
                f_name = r1c2.text_input(
                    "Member Name *",
                    value=(editing_member or {}).get("member_name") or "",
                )
                f_mobile = r1c3.text_input(
                    "Mobile Number",
                    value=(editing_member or {}).get("mobile_number") or "",
                )
                f_rel = r1c4.text_input(
                    "Relationship",
                    value=(editing_member or {}).get("relationship") or "Son",
                )

                r2c1, r2c2, r2c3, r2c4 = st.columns(4)
                f_parent_choice = r2c1.selectbox("Parent Member", options=parent_choices, index=default_parent_idx)
                f_gender = r2c2.selectbox(
                    "Gender",
                    options=["Male", "Female", "Other"],
                    index=["Male", "Female", "Other"].index((editing_member or {}).get("gender") or "Male"),
                )
                f_branch = r2c3.text_input(
                    "Primary Branch (blank = inherit)",
                    value=(editing_member or {}).get("primary_branch") or "",
                )
                f_sub = r2c4.text_input(
                    "Sub Branch (blank = inherit)",
                    value=(editing_member or {}).get("sub_branch") or "",
                )

                st.markdown("**Family, Wife & In-Laws Details (पत्नी व ससुराल विवरण)**")
                r3c1, r3c2, r3c3, r3c4 = st.columns(4)
                f_mother = r3c1.text_input(
                    "Mother's Name (माता का नाम)",
                    value=(editing_member or {}).get("mother_name") or "",
                )
                f_spouse = r3c2.text_input(
                    "Wife / Spouse Name (पत्नी का नाम)",
                    value=(editing_member or {}).get("spouse_name") or "",
                )
                f_sp_father = r3c3.text_input(
                    "Wife's Father's Name (ससुर जी)",
                    value=(editing_member or {}).get("spouse_father_name") or "",
                )
                f_sp_mother = r3c4.text_input(
                    "Wife's Mother's Name (सास जी)",
                    value=(editing_member or {}).get("spouse_mother_name") or "",
                )

                r4c1, r4c2, r4c3, r4c4 = st.columns(4)
                f_sp_origin = r4c1.text_input(
                    "Wife's Parental City (मायका)",
                    value=(editing_member or {}).get("spouse_origin") or "",
                )
                f_marriage = r4c2.text_input(
                    "Marriage Date",
                    value=(editing_member or {}).get("marriage_date") or "",
                )
                f_city = r4c3.text_input(
                    "Current City",
                    value=(editing_member or {}).get("current_city") or "",
                )
                f_occ = r4c4.text_input(
                    "Occupation",
                    value=(editing_member or {}).get("occupation") or "",
                )

                f_origin = st.text_input(
                    "Ancestral Origin",
                    value=(editing_member or {}).get("ancestral_origin") or "खण्डेला (सीकर, राजस्थान)",
                )
                f_bio = st.text_area(
                    "Bio / Family Notes",
                    value=(editing_member or {}).get("bio_notes") or "",
                    height=68,
                )

                btn_col1, btn_col2 = st.columns(2)
                save_clicked = btn_col1.form_submit_button(
                    "Save Member to PostgreSQL",
                    type="primary",
                    width="stretch",
                    icon=":material/save:",
                )
                del_clicked = btn_col2.form_submit_button(
                    "Delete Selected Member",
                    width="stretch",
                    icon=":material/delete:",
                    disabled=editing_member is None,
                )

                if save_clicked:
                    if not f_name.strip():
                        st.error("Member Name is required.")
                    else:
                        p_code = None if f_parent_choice.startswith("(") else f_parent_choice.split(" — ", 1)[0]
                        try:
                            saved = db.upsert_member(
                                {
                                    "member_code": f_code.strip().upper(),
                                    "member_name": f_name.strip(),
                                    "mobile_number": f_mobile.strip() or None,
                                    "relationship": f_rel.strip(),
                                    "parent_code": p_code,
                                    "gender": f_gender,
                                    "primary_branch": f_branch.strip(),
                                    "sub_branch": f_sub.strip(),
                                    "mother_name": f_mother.strip(),
                                    "spouse_name": f_spouse.strip(),
                                    "spouse_father_name": f_sp_father.strip(),
                                    "spouse_mother_name": f_sp_mother.strip(),
                                    "spouse_origin": f_sp_origin.strip(),
                                    "marriage_date": f_marriage.strip(),
                                    "current_city": f_city.strip(),
                                    "occupation": f_occ.strip(),
                                    "ancestral_origin": f_origin.strip(),
                                    "bio_notes": f_bio.strip(),
                                }
                            )
                            st.session_state["edit_target_code"] = ""
                            st.session_state["add_parent_code"] = ""
                            st.success(f"Saved {saved['member_code']} — {saved['member_name']}")
                            st.rerun()
                        except Exception as exc:
                            st.error(str(exc))

                if del_clicked and editing_member:
                    try:
                        res = db.delete_member(editing_member["member_code"], promote_children_to_parent=True)
                        st.session_state["edit_target_code"] = ""
                        st.warning(f"Deleted {res['deleted']}. Reassigned children: {res['reassigned_children']}")
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))

        # 1D. Backend Admin Settings (Ollama, Voice, GitHub, Vercel)
        with st.container(border=True):
            st.subheader(f":material/tune: {t('settings_title')}")
            available_models = services.list_ollama_models(settings.get("ollama_base_url"))
            cur_model = settings.get("ollama_model", "llama3.1:latest")
            if cur_model not in available_models:
                available_models = [cur_model] + available_models

            with st.form("backend_settings_form"):
                sc1, sc2, sc3 = st.columns(3)
                s_adm_mob = sc1.text_input("Admin Mobile", value=settings.get("admin_mobile", "8946919241"))
                s_adm_pin = sc2.text_input("Admin PIN", value=settings.get("admin_pin", "8946"), type="password")
                s_ollama_url = sc3.text_input("Ollama Base URL", value=settings.get("ollama_base_url", "http://localhost:11434"))

                sc4, sc5, sc6 = st.columns(3)
                s_ollama_model = sc4.selectbox(
                    "Ollama Model",
                    options=available_models,
                    index=available_models.index(cur_model),
                )
                s_def_lang = sc5.selectbox(
                    "Default Language (English / Hindi / Hinglish)",
                    options=["en", "hi", "hinglish"],
                    format_func=lambda x: "English (en)" if x == "en" else ("Hindi / हिंदी (hi)" if x == "hi" else "Hinglish"),
                    index=["en", "hi", "hinglish"].index(settings.get("default_language", "en") if settings.get("default_language", "en") in ("en", "hi", "hinglish") else "en"),
                )
                s_voice_gender = sc6.selectbox(
                    "Default Indian Voice Gender",
                    options=["female", "male"],
                    format_func=lambda x: "Indian Female (Neerja / Swara)" if x == "female" else "Indian Male (Prabhat / Madhur)",
                    index=0 if settings.get("voice_gender", "female") == "female" else 1,
                )

                sc7, sc8, sc9 = st.columns(3)
                s_voice_rate = sc7.text_input("Voice Speed Rate", value=settings.get("voice_rate", "+0%"))
                s_github_repo = sc8.text_input("GitHub Repository URL", value=settings.get("github_repo", ""))
                s_vercel_proj = sc9.text_input("Vercel Project Name", value=settings.get("vercel_project", ""))

                if st.form_submit_button("Save Backend Admin Settings", type="primary", icon=":material/save:"):
                    updated_cfg = db.update_settings(
                        {
                            "admin_mobile": s_adm_mob,
                            "admin_pin": s_adm_pin,
                            "ollama_base_url": s_ollama_url,
                            "ollama_model": s_ollama_model,
                            "default_language": s_def_lang,
                            "voice_gender": s_voice_gender,
                            "voice_rate": s_voice_rate,
                            "github_repo": s_github_repo,
                            "vercel_project": s_vercel_proj,
                        }
                    )
                    st.session_state["lang"] = updated_cfg["default_language"]
                    st.session_state["voice_gender"] = updated_cfg["voice_gender"]
                    st.success("Backend admin settings updated in PostgreSQL.")

            dep = services.get_deploy_status()
            dc1, dc2, dc3 = st.columns([2, 1, 1], vertical_alignment="bottom")
            commit_msg = dc1.text_input("Git Commit Message", value="Update Chhabra Family Tree portal")
            if dc2.button("Push to GitHub", width="stretch", icon=":material/upload:"):
                gh_res = services.push_to_github(
                    commit_message=commit_msg,
                    remote_url=settings.get("github_repo") or None,
                )
                st.code("\n".join(gh_res.get("logs", [])), language="text")
            if dc3.button("Deploy to Vercel", width="stretch", icon=":material/cloud_upload:"):
                vc_res = services.deploy_to_vercel(prod=True)
                st.code(vc_res.get("stdout") or vc_res.get("stderr") or "Done", language="text")
            st.caption(
                f"Git installed: {dep['git_installed']} | Repo initialized: {dep['is_git_repo']} | "
                f"Vercel CLI: {dep['vercel_version'] or 'not found'}"
            )


# ===========================================================================
# TAB 2: MEMBER MOBILE LOGIN & PROFILE EDITOR
# ===========================================================================

with tab_member:
    with st.container(border=True):
        st.subheader(f":material/sms: {t('login_title')}")
        lc1, lc2, lc3, lc4 = st.columns([2, 1.3, 1.5, 1.5], vertical_alignment="bottom")
        login_mob = lc1.text_input(
            "Registered Mobile Number",
            placeholder="e.g. 9000000021 or 8946919241",
            key="member_login_mob",
        )
        if lc2.button("Request OTP", width="stretch", icon=":material/send:"):
            try:
                otp_info = db.request_otp(login_mob)
                st.session_state["member_otp_preview"] = (
                    f"OTP for {otp_info['member_name']} ({otp_info['member_code']}): **{otp_info['otp_code']}**"
                )
            except Exception as exc:
                st.error(str(exc))
        otp_in = lc3.text_input("Enter 6-Digit OTP", placeholder="6-digit OTP", key="member_login_otp")
        if lc4.button("Verify & Login", type="primary", width="stretch", icon=":material/login:"):
            try:
                auth = db.verify_otp(login_mob, otp_in)
                st.session_state["member_auth"] = auth
                st.success("OTP verified successfully.")
            except Exception as exc:
                st.error(str(exc))

        if st.session_state["member_otp_preview"]:
            st.info(st.session_state["member_otp_preview"])

    auth_state = st.session_state.get("member_auth")
    if auth_state and auth_state.get("member"):
        me = db.get_member_by_code(auth_state["member"]["member_code"]) or auth_state["member"]
        with st.container(border=True):
            st.subheader(f":material/badge: {t('profile_title')}")
            st.markdown(
                f"**{me['member_code']} — {me['member_name']}** | `{me['generation_title']}` | Branch: `{me['primary_branch']} / {me['sub_branch']}`"
            )
            st.info(f"**Lineage Path:** {me['lineage_path']}  \n**Ancestral Origin:** {me['ancestral_origin']}")

            if st.button("Listen Lineage in Indian Voice", icon=":material/volume_up:", key="speak_member_btn"):
                if st.session_state["lang"] == "hi":
                    spoken = f"{me['member_name']} का वंश क्रम है: {me['lineage_path'].replace('>', 'के पुत्र')}।"
                else:
                    spoken = f"{me['member_name']} belongs to {me['primary_branch']}. Lineage path: {me['lineage_path'].replace('>', 'to')}."
                tts_res = run_async_tts(
                    spoken,
                    st.session_state["lang"],
                    st.session_state["voice_gender"],
                    settings.get("voice_rate", "+0%"),
                )
                if tts_res:
                    audio_bytes, audio_fmt = tts_res
                    st.audio(audio_bytes, format=audio_fmt, alt=f"Lineage narration for {me['member_name']}")
                else:
                    st.warning("Could not synthesize audio right now.")

            with st.form("member_self_profile_form"):
                pc1, pc2, pc3 = st.columns(3)
                p_mobile = pc1.text_input("Mobile Number", value=me.get("mobile_number") or "")
                p_email = pc2.text_input("Email", value=me.get("email") or "")
                p_city = pc3.text_input("Current City", value=me.get("current_city") or "")

                pc4, pc5, pc6 = st.columns(3)
                p_occ = pc4.text_input("Occupation", value=me.get("occupation") or "")
                p_dob = pc5.text_input("Date of Birth", value=me.get("date_of_birth") or "")
                p_rel = pc6.text_input("Relationship", value=me.get("relationship") or "")

                pc7, pc8, pc9 = st.columns(3)
                p_mother = pc7.text_input("Mother's Name (माता का नाम)", value=me.get("mother_name") or "")
                p_spouse = pc8.text_input("Wife / Spouse Name (पत्नी)", value=me.get("spouse_name") or "")
                p_sp_father = pc9.text_input("Wife's Father's Name (ससुर जी)", value=me.get("spouse_father_name") or "")

                pc10, pc11, pc12 = st.columns(3)
                p_sp_mother = pc10.text_input("Wife's Mother's Name (सास जी)", value=me.get("spouse_mother_name") or "")
                p_sp_origin = pc11.text_input("Wife's Origin / मायका", value=me.get("spouse_origin") or "")
                p_marriage = pc12.text_input("Marriage Date", value=me.get("marriage_date") or "")

                p_addr = st.text_input("Current Address", value=me.get("current_address") or "")
                p_bio = st.text_area("Bio Notes", value=me.get("bio_notes") or "", height=80)

                if st.form_submit_button("Save My Profile in PostgreSQL", type="primary", icon=":material/save:"):
                    try:
                        updated = db.update_member_profile(
                            me["member_code"],
                            {
                                "mobile_number": p_mobile,
                                "email": p_email,
                                "current_city": p_city,
                                "current_address": p_addr,
                                "occupation": p_occ,
                                "date_of_birth": p_dob,
                                "bio_notes": p_bio,
                                "relationship": p_rel,
                                "mother_name": p_mother,
                                "spouse_name": p_spouse,
                                "spouse_father_name": p_sp_father,
                                "spouse_mother_name": p_sp_mother,
                                "spouse_origin": p_sp_origin,
                                "marriage_date": p_marriage,
                            },
                        )
                        st.session_state["member_auth"]["member"] = updated
                        st.success("Profile updated in PostgreSQL.")
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))
    elif auth_state and auth_state.get("is_admin"):
        st.info("Logged in as Superadmin (8946919241). Switch to Tab 1 to manage the entire family tree.")


# ===========================================================================
# TAB 3: FAMILY TREE, DIRECTORY, RECURSIVE CTE & BILINGUAL OLLAMA AI
# ===========================================================================

with tab_directory:
    with st.container(border=True):
        st.subheader(f":material/table_view: {t('dir_title')}")
        fc1, fc2, fc3 = st.columns(3)
        gen_options = ["All"] + sorted({m["generation"] for m in members})
        sel_gen = fc1.selectbox("Filter by Generation", options=gen_options, key="dir_gen_filter")
        branch_options = ["All"] + sorted({m["primary_branch"] for m in members})
        sel_branch = fc2.selectbox("Filter by Primary Branch", options=branch_options, key="dir_branch_filter")
        search_txt = fc3.text_input(
            "Search (Code, Name, Father, Wife, City)",
            placeholder="e.g. CHB-21, Mithun, Suresh...",
            key="dir_search_filter",
        )

        filtered = db.list_members(
            generation=None if sel_gen == "All" else int(sel_gen),
            primary_branch=None if sel_branch == "All" else sel_branch,
            search=search_txt,
        )
        if filtered:
            df = pd.DataFrame(filtered)[
                [
                    "member_code",
                    "member_name",
                    "generation",
                    "generation_title",
                    "father_name",
                    "relationship",
                    "spouse_name",
                    "spouse_father_name",
                    "spouse_mother_name",
                    "primary_branch",
                    "sub_branch",
                    "mobile_number",
                    "current_city",
                ]
            ]
            st.dataframe(
                df,
                width="stretch",
                hide_index=True,
                alt="Filterable Chhabra family member directory table",
            )
        else:
            st.info("No members match the selected filters.")

    col_hier, col_cte = st.columns(2)
    with col_hier:
        with st.container(border=True):
            st.subheader(f":material/account_tree: {t('hier_title')}")
            cte_rows = db.get_recursive_tree()
            if cte_rows:
                lines = []
                for row in cte_rows:
                    indent = "　" * int(row["depth"])
                    branch_icon = "👑" if row["depth"] == 0 else "↳"
                    spouse_bit = f" • 💍 {row['spouse_name']}" if row.get("spouse_name") else ""
                    inlaw_bit = (
                        f" (D/o {row['spouse_father_name']})"
                        if row.get("spouse_father_name")
                        else ""
                    )
                    lines.append(
                        f"{indent}{branch_icon} **{row['member_code']}** {row['member_name']} "
                        f"*(Gen {row['generation']} • {row.get('relationship') or 'Member'})*{spouse_bit}{inlaw_bit}"
                    )
                st.markdown("\n\n".join(lines))
            else:
                st.info("Tree is empty. Seed members in Tab 1.")

    with col_cte:
        with st.container(border=True):
            st.subheader(f":material/schema: {t('cte_title')}")
            cte_rows = db.get_recursive_tree()
            if cte_rows:
                cte_df = pd.DataFrame(cte_rows)[
                    ["depth", "member_code", "member_name", "parent_code", "code_path", "offspring_count"]
                ]
                st.dataframe(
                    cte_df,
                    width="stretch",
                    hide_index=True,
                    alt="PostgreSQL WITH RECURSIVE family lineage traversal results",
                )
            with st.expander("View PostgreSQL WITH RECURSIVE SQL", on_change="rerun"):
                st.code(db.RECURSIVE_TREE_SQL, language="sql")

    # Bilingual Hindi/English Ollama AI Assistant + Indian Voice
    with st.container(border=True):
        st.subheader(f":material/smart_toy: {t('ai_title')}")
        st.caption(
            f"Active Ollama Model: `{settings.get('ollama_model')}` | "
            f"Language: `{'हिंदी (hi)' if st.session_state['lang'] == 'hi' else 'English (en)'}` | "
            f"Indian Voice: `{st.session_state['voice_gender'].title()}`"
        )

        for idx, msg in enumerate(st.session_state["chat_history"]):
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])
                if msg.get("audio"):
                    st.audio(
                        msg["audio"],
                        format=msg.get("audio_format", "audio/mpeg"),
                        alt=f"Indian voice response audio {idx + 1}",
                    )

        prompt_placeholder = (
            "छाबड़ा परिवार के बारे में हिंदी या अंग्रेज़ी में पूछें..."
            if st.session_state["lang"] == "hi"
            else "Ask about the Chhabra family tree in English or Hindi..."
        )
        user_q = st.chat_input(placeholder=prompt_placeholder, key="family_ai_chat_input")
        if user_q:
            st.session_state["chat_history"].append({"role": "user", "content": user_q})
            ai_res = services.ask_ollama_family_assistant(
                question=user_q,
                language=st.session_state["lang"],
            )
            tts_res = run_async_tts(
                ai_res["answer"],
                st.session_state["lang"],
                st.session_state["voice_gender"],
                settings.get("voice_rate", "+0%"),
            )
            audio_bytes, audio_fmt = tts_res if tts_res else (None, "audio/mpeg")
            st.session_state["chat_history"].append(
                {
                    "role": "assistant",
                    "content": ai_res["answer"],
                    "audio": audio_bytes,
                    "audio_format": audio_fmt,
                }
            )
            st.rerun()

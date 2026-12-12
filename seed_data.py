"""Bilingual (English + Hindi) seed data for the 71-member Chhabra Family Tree (CHB-01 to CHB-71) from Excel Main Data / Tree_Data."""

from __future__ import annotations

DEFAULT_ORIGIN = "हरसोली (राजस्थान)"
DEFAULT_ORIGIN_EN = "Harsoli (Rajasthan)"
DEFAULT_LAT = 27.6012
DEFAULT_LNG = 75.4978

GENERATION_TITLES = {
    0: "मूल पुरुष (Patriarch)",
    1: "प्रथम पीढ़ी (Gen 1)",
    2: "द्वितीय पीढ़ी (Gen 2)",
    3: "तृतीय पीढ़ी (Next Gen)",
    4: "चतुर्थ पीढ़ी (Gen 4)",
    5: "पंचम पीढ़ी (Gen 5)",
}

# (code, name_en, name_hi, parent_code, spouse_en, spouse_hi, gender, rel, gen_title_override, branch_override, sub_branch_override)
_RAW_MEMBERS: list[tuple[str, str, str, str | None, str, str, str, str, str | None, str | None, str | None]] = [
    # Gen 0 — Patriarch (1)
    ("CHB-01", "Sugan Mal Ji", "सुगन मल जी", None, "", "", "Male", "मूल पुरुष (Patriarch)", "मूल पुरुष (Patriarch)", "Patriarch Line", "Direct Ancestor"),
    # Gen 1 — Branch Heads (2)
    ("CHB-02", "Gopi Lal Ji", "गोपी लाल जी", "CHB-01", "", "", "Male", "Elder Son (Branch Head 1)", "प्रथम पीढ़ी (Branch Head 1)", "Gopi Lal Ji Branch", "Gopi Lal Ji Lineage"),
    ("CHB-03", "Ghessa Lal Ji", "घेसा लाल जी", "CHB-01", "Panchi Devi Ji", "पांची देवी जी", "Male", "Younger Son (Branch Head 2)", "प्रथम पीढ़ी (Branch Head 2)", "Ghessa Lal Ji Branch", "Ghessa Lal Ji Lineage"),
    # Gen 2 — Sub-Branches & Daughters (9)
    ("CHB-04", "Ladhu Lal Ji", "लाधु लाल जी", "CHB-02", "Kokal Devi Ji", "कोकल देवी जी", "Male", "Son (Sub-Branch 1A)", "द्वितीय पीढ़ी (Sub-Branch 1A)", "Gopi Lal Ji Branch", "Ladhu Lal Ji Lineage"),
    ("CHB-05", "Mool Chand Ji", "मूल चंद जी", "CHB-02", "Narangi Devi", "नारंगी देवी", "Male", "Son (Sub-Branch 1B)", "द्वितीय पीढ़ी (Sub-Branch 1B)", "Gopi Lal Ji Branch", "Mool Chand Ji Lineage"),
    ("CHB-06", "Sohan Lal", "सोहन लाल", "CHB-03", "", "", "Male", "Son (Sub-Branch 2A)", "द्वितीय पीढ़ी (Sub-Branch 2A)", "Ghessa Lal Ji Branch", "Sohan Lal Lineage"),
    ("CHB-07", "Pawan", "पवन", "CHB-03", "", "", "Male", "Son (Sub-Branch 2B)", "द्वितीय पीढ़ी (Sub-Branch 2B)", "Ghessa Lal Ji Branch", "Pawan Lineage"),
    ("CHB-08", "Pukraj", "पुखराज", "CHB-03", "", "", "Male", "Son (Sub-Branch 2C)", "द्वितीय पीढ़ी (Sub-Branch 2C)", "Ghessa Lal Ji Branch", "Pukraj Lineage"),
    ("CHB-09", "Vimla Devi", "विमला देवी", "CHB-04", "Dharam Chand Ji", "धरम चंद जी", "Female", "Daughter", None, None, None),
    ("CHB-10", "Shimla Devi", "शिमला देवी", "CHB-04", "Bhagchand Ji", "भागचंद जी", "Female", "Daughter", None, None, None),
    ("CHB-11", "Prem Devi", "प्रेम देवी", "CHB-04", "Deepak Ji", "दीपक जी", "Female", "Daughter", None, None, None),
    ("CHB-12", "Manju Devi", "मंजू देवी", "CHB-04", "Dilip Ji", "दिलीप जी", "Female", "Daughter", None, None, None),
    # Gen 3 — Next Gen (30)
    ("CHB-13", "Suresh Chand Jain", "सुरेश चंद जैन", "CHB-04", "Asha Devi", "आशा देवी", "Male", "Son", "तृतीय पीढ़ी (Next Gen)", None, None),
    ("CHB-14", "Padam", "पदम", "CHB-04", "Champa", "चंपा", "Male", "Son", "तृतीय पीढ़ी (Next Gen)", None, None),
    ("CHB-15", "Prem Chand", "प्रेम चंद", "CHB-04", "Madhu Devi", "मधु देवी", "Male", "Son", "तृतीय पीढ़ी (Next Gen)", None, None),
    ("CHB-16", "Gyan Chand", "ज्ञान चंद", "CHB-04", "Uma", "उमा", "Male", "Son", "तृतीय पीढ़ी (Next Gen)", None, None),
    ("CHB-17", "Babu Lal", "बाबू लाल", "CHB-04", "Mamta", "ममता", "Male", "Son", "तृतीय पीढ़ी (Next Gen)", None, None),
    ("CHB-18", "Munna Devi", "मुन्ना देवी", "CHB-05", "", "", "Female", "Daughter", "तृतीय पीढ़ी (Next Gen)", None, None),
    ("CHB-19", "Tanya Devi", "तन्या देवी", "CHB-05", "Prem chand Ji", "प्रेम चंद जी", "Female", "Daughter", "तृतीय पीढ़ी (Next Gen)", None, None),
    ("CHB-20", "Paras Mal", "पारस मल", "CHB-05", "Mahdu", "मधु", "Male", "Son", "तृतीय पीढ़ी (Next Gen)", None, None),
    ("CHB-21", "Kamal", "कमल", "CHB-05", "Anita", "अनीता", "Male", "Son", "तृतीय पीढ़ी (Next Gen)", None, None),
    ("CHB-22", "Vinod", "विनोद", "CHB-05", "Seema", "सीमा", "Male", "Son", "तृतीय पीढ़ी (Next Gen)", None, None),
    ("CHB-23", "Naveen", "नवीन", "CHB-06", "", "", "Male", "Son", "तृतीय पीढ़ी (Next Gen)", None, None),
    ("CHB-24", "Ankit (s/o Pawan)", "अंकित (पवन पुत्र)", "CHB-07", "", "", "Male", "Son", "तृतीय पीढ़ी (Next Gen)", None, None),
    ("CHB-25", "Boy2", "बॉय 2 (पवन पुत्र)", "CHB-07", "", "", "Male", "Son", "तृतीय पीढ़ी (Next Gen)", None, None),
    ("CHB-26", "PKaGirl1", "पी. के. पुत्री 1", "CHB-07", "", "", "Female", "Daughter", "तृतीय पीढ़ी (Next Gen)", None, None),
    ("CHB-27", "Parshant", "प्रशांत", "CHB-08", "", "", "Male", "Son", "तृतीय पीढ़ी (Next Gen)", None, None),
    ("CHB-28", "Girl1 (d/o Pukraj)", "पुत्री 1 (पुखराज)", "CHB-08", "", "", "Female", "Daughter", "तृतीय पीढ़ी (Next Gen)", None, None),
    ("CHB-29", "Jitendra", "जितेंद्र", "CHB-09", "", "", "Male", "Son", None, None, None),
    ("CHB-30", "Mahendra", "महेंद्र", "CHB-09", "", "", "Male", "Son", None, None, None),
    ("CHB-31", "Anita", "अनीता", "CHB-09", "", "", "Female", "Daughter", None, None, None),
    ("CHB-32", "Seema", "सीमा", "CHB-09", "", "", "Female", "Daughter", None, None, None),
    ("CHB-33", "Mukesh Ji", "मुकेश जी", "CHB-10", "", "", "Male", "Son", None, None, None),
    ("CHB-34", "Manoj Ji", "मनोज जी", "CHB-10", "", "", "Male", "Son", None, None, None),
    ("CHB-35", "Ghanshyam Ji", "घनश्याम जी", "CHB-10", "", "", "Male", "Son", None, None, None),
    ("CHB-36", "Saroj", "सरोज", "CHB-10", "", "", "Female", "Daughter", None, None, None),
    ("CHB-37", "Sushil", "सुशील", "CHB-10", "", "", "Female", "Daughter", None, None, None),
    ("CHB-38", "Kiran (d/o Shimla)", "किरण (शिमला पुत्री)", "CHB-10", "", "", "Female", "Daughter", None, None, None),
    ("CHB-39", "Shanu", "शानू", "CHB-11", "", "", "Female", "Daughter", None, None, None),
    ("CHB-40", "Ankit (s/o Manju)", "अंकित (मंजू पुत्र)", "CHB-12", "", "", "Male", "Son", None, None, None),
    ("CHB-41", "Shubham (s/o Manju)", "शुभम (मंजू पुत्र)", "CHB-12", "", "", "Male", "Son", None, None, None),
    ("CHB-42", "Deepali", "दीपाली", "CHB-12", "", "", "Female", "Daughter", None, None, None),
    # Gen 4 (18)
    ("CHB-43", "Mithun", "मिथुन", "CHB-13", "Pooja", "पूजा", "Male", "Son", "चतुर्थ पीढ़ी (Gen 4)", None, None),
    ("CHB-44", "Rekha", "रेखा", "CHB-13", "Dhreej Ji", "धीरज जी", "Female", "Daughter", "चतुर्थ पीढ़ी (Gen 4)", None, None),
    ("CHB-45", "Shweta", "श्वेता", "CHB-13", "Aashish Ji", "आशीष जी", "Female", "Daughter", "चतुर्थ पीढ़ी (Gen 4)", None, None),
    ("CHB-46", "Rahul", "राहुल", "CHB-14", "Ankita", "अंकिता", "Male", "Son", "चतुर्थ पीढ़ी (Gen 4)", None, None),
    ("CHB-47", "Ankit", "अंकित", "CHB-14", "Neha", "नेहा", "Male", "Son", "चतुर्थ पीढ़ी (Gen 4)", None, None),
    ("CHB-48", "Shilpa", "शिल्पा", "CHB-14", "Vinay Ji", "विनय जी", "Female", "Daughter", "चतुर्थ पीढ़ी (Gen 4)", None, None),
    ("CHB-49", "Rohit", "रोहित", "CHB-15", "Sindrela", "सिंड्रेला", "Male", "Son", "चतुर्थ पीढ़ी (Gen 4)", None, None),
    ("CHB-50", "Arpit", "अर्पित", "CHB-15", "", "", "Male", "Son", "चतुर्थ पीढ़ी (Gen 4)", None, None),
    ("CHB-51", "Shubham", "शुभम", "CHB-15", "Monika", "मोनिका", "Male", "Son", "चतुर्थ पीढ़ी (Gen 4)", None, None),
    ("CHB-52", "Gunna", "गुन्ना", "CHB-16", "", "", "Female", "Daughter", "चतुर्थ पीढ़ी (Gen 4)", None, None),
    ("CHB-53", "Sneha", "स्नेहा", "CHB-17", "", "", "Female", "Daughter", "चतुर्थ पीढ़ी (Gen 4)", None, None),
    ("CHB-54", "Rajesh", "राजेश", "CHB-18", "", "", "Male", "Son", "चतुर्थ पीढ़ी (Gen 4)", None, None),
    ("CHB-55", "Mahveer", "महावीर", "CHB-19", "", "", "Male", "Son", "चतुर्थ पीढ़ी (Gen 4)", None, None),
    ("CHB-56", "Namokar", "णमोकार", "CHB-19", "", "", "Male", "Son", "चतुर्थ पीढ़ी (Gen 4)", None, None),
    ("CHB-57", "Vijay", "विजय", "CHB-20", "Riya", "रिया", "Male", "Son", "चतुर्थ पीढ़ी (Gen 4)", None, None),
    ("CHB-58", "Kiran", "किरण", "CHB-20", "", "", "Female", "Daughter", "चतुर्थ पीढ़ी (Gen 4)", None, None),
    ("CHB-59", "Nanu", "नानू", "CHB-21", "", "", "Male", "Son", "चतुर्थ पीढ़ी (Gen 4)", None, None),
    ("CHB-60", "Nidhi", "निधि", "CHB-22", "Vinay Ji", "विनय जी", "Female", "Daughter", "चतुर्थ पीढ़ी (Gen 4)", None, None),
    # Gen 5 (11)
    ("CHB-61", "Taksh", "तक्ष", "CHB-43", "", "", "Male", "Son", "पंचम पीढ़ी (Gen 5)", None, None),
    ("CHB-62", "Arna", "अर्णा", "CHB-43", "", "", "Female", "Daughter", "पंचम पीढ़ी (Gen 5)", None, None),
    ("CHB-63", "Anyra", "अनायरा", "CHB-46", "", "", "Female", "Daughter", "पंचम पीढ़ी (Gen 5)", None, None),
    ("CHB-64", "BabyBoy1", "बेबी बॉय 1", "CHB-47", "", "", "Male", "Son", "पंचम पीढ़ी (Gen 5)", None, None),
    ("CHB-65", "BabyGirl1", "बेबी गर्ल 1", "CHB-47", "", "", "Female", "Daughter", "पंचम पीढ़ी (Gen 5)", None, None),
    ("CHB-66", "Hardik", "हार्दिक", "CHB-49", "", "", "Male", "Son", "पंचम पीढ़ी (Gen 5)", None, None),
    ("CHB-67", "BabyBoyVij1", "बेबी बॉय (विजय पुत्र)", "CHB-57", "", "", "Male", "Son", "पंचम पीढ़ी (Gen 5)", None, None),
    ("CHB-68", "Kalpit", "कल्पित", "CHB-44", "", "", "Male", "Son", "पंचम पीढ़ी (Gen 5)", None, None),
    ("CHB-69", "Girl1 (d/o Rekha)", "पुत्री 1 (रेखा)", "CHB-44", "", "", "Female", "Daughter", "पंचम पीढ़ी (Gen 5)", None, None),
    ("CHB-70", "Granth", "ग्रंथ", "CHB-45", "", "", "Male", "Son", "पंचम पीढ़ी (Gen 5)", None, None),
    ("CHB-71", "Puru", "पुरू", "CHB-48", "", "", "Male", "Son", "पंचम पीढ़ी (Gen 5)", None, None),
]


def _default_dob_for(gen: int, idx: int) -> str:
    """Return a deterministic YYYY-MM-DD date of birth appropriate for the member's generation."""
    base_years = {0: 1920, 1: 1945, 2: 1965, 3: 1983, 4: 2002, 5: 2018}
    year = base_years.get(gen, 1995) + (idx % 7)
    month = ((idx * 3) % 12) + 1
    day = ((idx * 5) % 27) + 1
    return f"{year:04d}-{month:02d}-{day:02d}"


def _build_seed_members() -> list[dict]:
    by_code: dict[str, dict] = {}
    out: list[dict] = []
    child_counts: dict[str, int] = {}
    for _, _, _, parent_code, *_ in _RAW_MEMBERS:
        if parent_code:
            child_counts[parent_code] = child_counts.get(parent_code, 0) + 1

    for idx, (code, name_en, name_hi, parent_code, spouse_en, spouse_hi, gender, rel, gen_title, branch_ov, sub_ov) in enumerate(_RAW_MEMBERS, start=1):
        parent = by_code.get(parent_code) if parent_code else None
        gen = (parent["generation"] + 1) if parent else 0
        father_en = parent["member_name"] if parent else "Root Ancestor"
        father_hi = parent["member_name_hi"] if parent else "मूल पूर्वज"
        mother_name = ""
        if parent:
            if parent.get("gender") == "Female":
                mother_name = parent["member_name"]
                if parent.get("spouse_name"):
                    father_en = parent["spouse_name"]
                    father_hi = parent.get("spouse_name_hi") or parent["spouse_name"]
            elif parent.get("spouse_name"):
                mother_name = parent["spouse_name"]

        primary_branch = branch_ov or (parent["primary_branch"] if parent else "Patriarch Line")
        sub_branch = sub_ov or (parent["sub_branch"] if parent else "Direct Ancestor")
        lineage_en = f"{parent['lineage_path']} > {name_en}" if parent else name_en
        lineage_hi = f"{parent['lineage_path_hi']} > {name_hi}" if parent else name_hi

        rec = {
            "member_code": code,
            "member_name": name_en,
            "member_name_hi": name_hi,
            "generation": gen,
            "generation_title": gen_title or GENERATION_TITLES.get(gen, f"पीढ़ी {gen} (Gen {gen})"),
            "father_name": father_en,
            "father_name_hi": father_hi,
            "mother_name": mother_name,
            "parent_code": parent_code,
            "primary_branch": primary_branch,
            "sub_branch": sub_branch,
            "offspring_count": child_counts.get(code, 0),
            "ancestral_origin": DEFAULT_ORIGIN,
            "lineage_path": lineage_en,
            "lineage_path_hi": lineage_hi,
            "mobile_number": "8946919241" if code == "CHB-49" else ("8385942824" if code == "CHB-50" else f"90000000{idx:02d}"),
            "date_of_birth": "1990-10-25" if code == "CHB-49" else ("1992-12-20" if code == "CHB-50" else _default_dob_for(gen, idx)),
            "relationship": rel,
            "gender": gender,
            "spouse_name": spouse_en,
            "spouse_name_hi": spouse_hi,
            "approval_status": "approved",
            "profile_pic_url": "/static/rohit-jain-profile.webp" if code == "CHB-49" else "",
            "current_city": "Harsoli (Rajasthan)" if gen <= 2 else "",
            "latitude": DEFAULT_LAT,
            "longitude": DEFAULT_LNG,
            "map_place_name": DEFAULT_ORIGIN,
            "display_order": idx,
        }
        by_code[code] = rec
        out.append(rec)
    return out


SEED_MEMBERS: list[dict] = _build_seed_members()

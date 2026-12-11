# Chhabra Family Tree & Lineage Portal (`छाबड़ा परिवार`)

A complete PostgreSQL + FastAPI + Dark-Mode Streamlit application for managing the Chhabra family tree (`CHB-01` through `CHB-22`), mobile OTP login, self-service profile updates (including spouse/wife & in-law details), drag-and-drop parent-child editing, Ollama bilingual (Hindi/English) AI assistant, Indian Male/Female voice audio (`edge-tts`), and GitHub/Vercel deployment.

## Architecture
- **Package Manager:** `uv` (`pyproject.toml`, Python 3.12+ / 3.14 compatible)
- **Database:** PostgreSQL (`schema.sql`, `db.py`, `seed_data.py`) via `psycopg` v3
- **FastAPI Backend & Interactive Web Portal (`api.py` + `templates/portal.html`):** Port `7006`
- **Dark-Mode Streamlit UI (`app.py` + `dnd_tree_component.py` + `.streamlit/config.toml`):** Port `7007`
- **Admin Login:** Mobile `8946919241` (OTP or default PIN `8946`, configurable in backend admin settings)

## Setup & Run Commands

### 1. Create the PostgreSQL Database & Schema
```bash
psql -U postgres -h localhost -c "CREATE DATABASE chhabrafamily;"
psql -U postgres -h localhost -d chhabrafamily -f schema.sql
```

### 2. Configure Environment
```bash
cp .env.example .env
# Edit .env with your PostgreSQL DATABASE_URL (local or Aiven)
```

### 3. Install Dependencies & Seed via `uv`
```bash
uv sync
uv run python -c "import db; db.init_schema(); print(db.seed_family_tree(overwrite_structure=False))"
```

### 4. Start FastAPI Backend & Portal (Port 7006)
```bash
uv run uvicorn api:app --host 0.0.0.0 --port 7006 --reload
```

### 5. Start Dark-Mode Streamlit UI (Port 7007)
```bash
uv run streamlit run app.py --server.port 7007
```

## GitHub & Vercel Deployment
```bash
git init -b main
git add -A
git commit -m "Initial Chhabra Family Tree Portal"
git remote add origin https://github.com/<your-user>/chhabrafamily.git
git push -u origin main

# Deploy FastAPI + Portal UI to Vercel
vercel --prod
```

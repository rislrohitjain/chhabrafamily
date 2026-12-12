(() => {
  if (document.getElementById('rohit-tech-footer')) return;

  const style = document.createElement('style');
  style.textContent = `
    .app-tech-footer {
      flex-shrink: 0;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      padding: 5px 14px calc(5px + env(safe-area-inset-bottom));
      background: rgba(5, 9, 20, 0.96);
      border-top: 1px solid rgba(148, 163, 184, 0.22);
      font-size: 0.74rem;
      z-index: 45;
      backdrop-filter: blur(12px);
    }
    .tech-trigger-btn {
      display: inline-flex; align-items: center; gap: 6px;
      background: linear-gradient(135deg, rgba(37, 99, 235, 0.28), rgba(245, 158, 11, 0.24));
      border: 1px solid rgba(245, 158, 11, 0.55);
      color: #fde68a; border-radius: 999px; padding: 4px 12px;
      font-size: 0.74rem; font-weight: 700; cursor: pointer; font-family: inherit;
      transition: transform 0.12s, border-color 0.15s;
    }
    .tech-trigger-btn:hover { transform: translateY(-1px); border-color: #60a5fa; color: #fff; }
    .eng-resume-link {
      display: inline-flex; align-items: center; gap: 5px;
      color: #93c5fd; text-decoration: none; font-weight: 600; font-size: 0.73rem;
      white-space: nowrap;
    }
    .eng-resume-link:hover { color: #fcd34d; text-decoration: underline; }
    .tech-modal-bg {
      position: fixed; inset: 0; background: rgba(2, 6, 23, 0.82); backdrop-filter: blur(8px);
      display: none; place-items: center; z-index: 120; padding: 14px;
    }
    .tech-modal-bg.open { display: grid; }
    .tech-modal {
      width: min(760px, 100%); max-height: 86dvh; overflow-y: auto;
      background: rgba(10, 16, 30, 0.98); border: 1.5px solid rgba(96, 165, 250, 0.45);
      border-radius: 18px; padding: 16px 18px; color: #f8fafc;
      box-shadow: 0 24px 60px rgba(0, 0, 0, 0.75);
      font-family: 'Noto Sans Devanagari', 'Outfit', system-ui, sans-serif;
    }
    .tech-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px; margin-top: 10px; }
    .tech-box {
      background: rgba(15, 23, 42, 0.9); border: 1px solid rgba(148, 163, 184, 0.22);
      border-radius: 12px; padding: 10px 12px; font-size: 0.78rem; line-height: 1.55;
    }
    .tech-box h4 { margin: 0 0 6px; color: #fcd34d; font-size: 0.84rem; }
    .t-pill {
      display: inline-block; margin: 2px 3px 2px 0; padding: 2px 8px; border-radius: 999px;
      font-size: 0.7rem; font-weight: 600; background: rgba(37, 99, 235, 0.24);
      border: 1px solid rgba(96, 165, 250, 0.4); color: #bfdbfe;
    }
    .eng-card {
      display: flex; align-items: center; gap: 14px; flex-wrap: wrap;
      margin-top: 12px; padding: 12px 14px; border-radius: 14px;
      background: linear-gradient(135deg, rgba(30, 58, 138, 0.36), rgba(120, 53, 15, 0.26));
      border: 1.5px solid rgba(245, 158, 11, 0.48);
    }
    .eng-card img {
      width: 66px; height: 66px; border-radius: 50%; object-fit: cover;
      border: 2px solid #fcd34d; flex-shrink: 0;
    }
    @media (max-width: 600px) {
      .app-tech-footer { padding: 4px 10px calc(4px + env(safe-area-inset-bottom)); gap: 6px; }
      .eng-resume-link span.hide-sm { display: none; }
      .tech-modal { padding: 13px; border-radius: 14px; }
      .tech-grid { grid-template-columns: 1fr; }
      .eng-card { padding: 10px; gap: 10px; }
    }
    @media (max-width: 400px) {
      .tech-trigger-btn { font-size: 0.68rem; padding: 4px 8px; }
      .eng-resume-link { font-size: 0.68rem; }
    }
  `;
  document.head.appendChild(style);

  const footer = document.createElement('footer');
  footer.id = 'rohit-tech-footer';
  footer.className = 'app-tech-footer';
  footer.innerHTML = `
    <button class="tech-trigger-btn" onclick="document.getElementById('tech-engineer-modal').classList.add('open')">
      ⚙️ Tech Stack &amp; AI Engineer
    </button>
    <a class="eng-resume-link" href="https://rohitjain-resume.vercel.app/" target="_blank" rel="noopener">
      👨‍💻 <span class="hide-sm">Built by </span><strong>Rohit Jain (AI Software Engineer)</strong> ↗
    </a>
  `;
  document.body.appendChild(footer);

  const modal = document.createElement('div');
  modal.id = 'tech-engineer-modal';
  modal.className = 'tech-modal-bg';
  modal.onclick = (e) => { if (e.target === modal) modal.classList.remove('open'); };
  modal.innerHTML = `
    <div class="tech-modal">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
        <h3 style="margin:0;color:#fcd34d;font-size:1.02rem;">⚡ Chhabra Family AI Portal — Tech Stack &amp; Engineer</h3>
        <button onclick="document.getElementById('tech-engineer-modal').classList.remove('open')" style="border:1px solid rgba(148,163,184,0.35);background:#1e293b;color:#fff;border-radius:8px;padding:4px 10px;cursor:pointer;font-weight:700;">✕</button>
      </div>

      <div class="eng-card">
        <img src="/static/rohit-jain-profile.webp" alt="Rohit Jain" onerror="this.style.display='none'" />
        <div style="flex:1;min-width:210px;">
          <div style="font-size:0.98rem;font-weight:800;color:#fff;">Rohit Jain — <span style="color:#fcd34d;">AI Software Engineer</span></div>
          <div style="font-size:0.78rem;color:#cbd5e1;margin-top:2px;">Agentic AI, LLM / SLM Orchestration, MCP Architecture, Full-Stack Python &amp; Interactive 3D Web Systems</div>
          <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:8px;">
            <a href="https://rohitjain-resume.vercel.app/" target="_blank" rel="noopener" style="background:linear-gradient(135deg,#f59e0b,#d97706);color:#070b14;padding:6px 12px;border-radius:9px;font-weight:800;font-size:0.78rem;text-decoration:none;">🌐 Portfolio &amp; Resume (rohitjain-resume.vercel.app) ↗</a>
            <a href="tel:8946919241" style="background:#1e293b;border:1px solid rgba(96,165,250,0.45);color:#93c5fd;padding:6px 10px;border-radius:9px;font-weight:700;font-size:0.76rem;text-decoration:none;">📞 +91 8946919241</a>
          </div>
        </div>
      </div>

      <div class="tech-grid">
        <div class="tech-box">
          <h4>🤖 LLM, SLM &amp; Agentic MCP</h4>
          <span class="t-pill">MCP Server (mcp 2.x)</span>
          <span class="t-pill">Ollama SLM (llama3.1:latest)</span>
          <span class="t-pill">Gemini (gemini-2.0-flash)</span>
          <span class="t-pill">OpenAI (gpt-4o-mini)</span>
          <span class="t-pill">Bahi Kinship Graph Engine</span>
          <span class="t-pill">N-Level Clause Planner</span>
          <span class="t-pill">Custom System Guardrails</span>
        </div>
        <div class="tech-box">
          <h4>⚙️ Backend, DB &amp; Servers</h4>
          <span class="t-pill">Python 3</span>
          <span class="t-pill">FastAPI + Pydantic v2</span>
          <span class="t-pill">Uvicorn ASGI (:7006)</span>
          <span class="t-pill">Streamlit Dashboard (:7007)</span>
          <span class="t-pill">PostgreSQL (psycopg3 + Recursive CTE)</span>
          <span class="t-pill">Vercel Serverless</span>
          <span class="t-pill">OpenPyXL (.xlsx / .csv)</span>
        </div>
        <div class="tech-box">
          <h4>🎙️ Real-Time Voice &amp; Vision</h4>
          <span class="t-pill">Edge Neural TTS (Madhur/Prabhat Male)</span>
          <span class="t-pill">gTTS (co.in / hi)</span>
          <span class="t-pill">Web Audio API Analyser</span>
          <span class="t-pill">Web SpeechRecognition Live</span>
          <span class="t-pill">Pillow + NumPy Cutout PNG</span>
        </div>
        <div class="tech-box">
          <h4>🎨 Frontend &amp; 3D UI</h4>
          <span class="t-pill">HTML5 Single-Screen (100dvh)</span>
          <span class="t-pill">CSS3 Glassmorphism</span>
          <span class="t-pill">Vanilla ES6+ (Zero jQuery/Bootstrap)</span>
          <span class="t-pill">Three.js + OrbitControls</span>
          <span class="t-pill">Google Maps Embed</span>
          <span class="t-pill">Responsive Tree &amp; SuperTree</span>
        </div>
      </div>
    </div>
  `;
  document.body.appendChild(modal);
})();

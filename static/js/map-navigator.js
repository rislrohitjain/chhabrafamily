/**
 * Google Maps–Style Drill-Down Family Tree Navigator + Voice/Chat Controller
 * Supports level-by-level drill-down (like World -> State -> City -> Street),
 * clickable ancestor breadcrumbs, cluster count pills, drag pan, cursor wheel zoom,
 * mobile pinch zoom, Minimap radar, animated GPS Route, and BhatJi voice commands.
 */
(() => {
  const NODE_W = 182;
  const NODE_H = 104;
  const GAP_X = 28;
  const LEVEL_H = 166;

  let posMap = {};       // member_code -> { x, y, m }
  let worldW = 1200;
  let worldH = 900;
  let panX = 40;
  let panY = 40;
  let zoom = 0.92;
  let animFrame = null;
  let routeCodes = [];
  let routeStepIdx = 0;
  let booted = false;

  // Drill-down state
  let drillMode = true;
  let focusRootCode = 'CHB-01';

  function getMembers() {
    return window.allMembers || (typeof allMembers !== 'undefined' ? allMembers : []);
  }

  function buildIndex(members) {
    const byCode = {};
    const childrenOf = {};
    members.forEach((m) => { byCode[m.member_code] = m; });
    members.forEach((m) => {
      if (m.parent_code && byCode[m.parent_code]) {
        (childrenOf[m.parent_code] = childrenOf[m.parent_code] || []).push(m);
      }
    });
    const descCount = {};
    function countDesc(code) {
      if (descCount[code] !== undefined) return descCount[code];
      const kids = childrenOf[code] || [];
      let total = kids.length;
      kids.forEach((k) => { total += countDesc(k.member_code); });
      descCount[code] = total;
      return total;
    }
    members.forEach((m) => countDesc(m.member_code));
    return { byCode, childrenOf, descCount };
  }

  function getVisibleTree(members) {
    const { byCode, childrenOf, descCount } = buildIndex(members);
    if (!drillMode || routeCodes.length >= 2) {
      return { visibleMembers: members, byCode, childrenOf, descCount };
    }
    const focus = byCode[focusRootCode] || members.find((m) => !m.parent_code) || members[0];
    if (!focus) return { visibleMembers: members, byCode, childrenOf, descCount };

    // Show: focus node's ancestor path (compressed) + focus node + direct children + grandchildren preview (1 level)
    const visibleSet = new Set();
    let cur = focus;
    while (cur) {
      visibleSet.add(cur.member_code);
      cur = cur.parent_code ? byCode[cur.parent_code] : null;
    }
    const directKids = childrenOf[focus.member_code] || [];
    directKids.forEach((k) => {
      visibleSet.add(k.member_code);
      // Also include 1-hop grandchildren when directKids <= 5 for rich visual context
      if (directKids.length <= 5) {
        (childrenOf[k.member_code] || []).forEach((gk) => visibleSet.add(gk.member_code));
      }
    });

    const visibleMembers = members.filter((m) => visibleSet.has(m.member_code));
    return { visibleMembers, byCode, childrenOf, descCount };
  }

  function renderBreadcrumbs(byCode) {
    const trailEl = document.getElementById('mn-crumb-trail');
    const modeBtn = document.getElementById('mn-mode-toggle');
    if (modeBtn) {
      modeBtn.textContent = drillMode ? '🔍 Drill-Down: ON' : '🌍 Full Map (71)';
      modeBtn.className = `btn btn-sm ${drillMode ? 'btn-emerald' : 'btn-gold'}`;
    }
    if (!trailEl) return;

    const chain = [];
    let cur = byCode[focusRootCode];
    while (cur) {
      chain.unshift(cur);
      cur = cur.parent_code ? byCode[cur.parent_code] : null;
    }
    if (!chain.length && Object.keys(byCode).length) {
      const root = Object.values(byCode).find((m) => !m.parent_code);
      if (root) chain.push(root);
    }

    trailEl.innerHTML = chain.map((m, idx) => {
      const isLast = idx === chain.length - 1;
      const sep = idx > 0 ? '<span style="color:#64748b;">›</span>' : '';
      const label = idx === 0 ? `🏠 ${m.member_name_hi || m.member_name}` : (m.member_name_hi || m.member_name);
      return `${sep}<button class="crumb-btn ${isLast ? 'active' : ''}" onclick="window.drillToNode('${m.member_code}')">${label}</button>`;
    }).join('');
  }

  function applyTransform() {
    const world = document.getElementById('mapnav-world');
    const pill = document.getElementById('mn-zoom-pill');
    if (world) world.style.transform = `translate(${panX}px, ${panY}px) scale(${zoom})`;
    if (pill) pill.textContent = `${Math.round(zoom * 100)}%`;
    drawMinimap();
  }

  function animateCamera(targetX, targetY, targetZoom, ms = 460) {
    if (animFrame) cancelAnimationFrame(animFrame);
    const sx = panX, sy = panY, sz = zoom;
    const t0 = performance.now();
    const step = (now) => {
      const p = Math.min(1, (now - t0) / ms);
      const ease = 1 - Math.pow(1 - p, 3);
      panX = sx + (targetX - sx) * ease;
      panY = sy + (targetY - sy) * ease;
      zoom = sz + (targetZoom - sz) * ease;
      applyTransform();
      if (p < 1) animFrame = requestAnimationFrame(step);
    };
    animFrame = requestAnimationFrame(step);
  }

  function computeTreeLayout(visibleMembers, allByCode) {
    const vByCode = {};
    const vChildren = {};
    visibleMembers.forEach((m) => { vByCode[m.member_code] = m; });
    visibleMembers.forEach((m) => {
      if (m.parent_code && vByCode[m.parent_code]) {
        (vChildren[m.parent_code] = vChildren[m.parent_code] || []).push(m);
      }
    });
    const roots = visibleMembers.filter((m) => !m.parent_code || !vByCode[m.parent_code]);

    const widths = {};
    function calcWidth(code) {
      const kids = vChildren[code] || [];
      if (!kids.length) { widths[code] = NODE_W + GAP_X; return widths[code]; }
      const sum = kids.reduce((acc, k) => acc + calcWidth(k.member_code), 0);
      widths[code] = Math.max(NODE_W + GAP_X, sum);
      return widths[code];
    }
    roots.forEach((r) => calcWidth(r.member_code));

    posMap = {};
    let maxX = 400, maxY = 400;
    function assign(code, leftX, depth) {
      const kids = vChildren[code] || [];
      const totalW = widths[code] || (NODE_W + GAP_X);
      const cx = leftX + totalW / 2 - NODE_W / 2;
      const cy = 42 + depth * LEVEL_H;
      posMap[code] = { x: cx, y: cy, m: vByCode[code] || allByCode[code] };
      maxX = Math.max(maxX, cx + NODE_W + 80);
      maxY = Math.max(maxY, cy + NODE_H + 90);
      let cursor = leftX;
      kids.forEach((k) => {
        assign(k.member_code, cursor, depth + 1);
        cursor += widths[k.member_code] || (NODE_W + GAP_X);
      });
    }

    let rootX = 40;
    roots.forEach((r) => {
      assign(r.member_code, rootX, 0);
      rootX += widths[r.member_code] || (NODE_W + GAP_X);
    });
    worldW = maxX;
    worldH = maxY;
  }

  function renderMapNavTree() {
    const members = getMembers();
    if (!members.length) return;
    const { visibleMembers, byCode, childrenOf, descCount } = getVisibleTree(members);
    renderBreadcrumbs(byCode);
    computeTreeLayout(visibleMembers, byCode);

    const nodesEl = document.getElementById('mapnav-nodes');
    const svgEl = document.getElementById('mapnav-svg');
    if (!nodesEl || !svgEl) return;

    svgEl.setAttribute('width', String(worldW));
    svgEl.setAttribute('height', String(worldH));

    let paths = '';
    Object.values(posMap).forEach(({ x, y, m }) => {
      if (m.parent_code && posMap[m.parent_code]) {
        const p = posMap[m.parent_code];
        const x1 = p.x + NODE_W / 2, y1 = p.y + NODE_H;
        const x2 = x + NODE_W / 2, y2 = y;
        const midY = (y1 + y2) / 2;
        paths += `<path d="M ${x1} ${y1} C ${x1} ${midY}, ${x2} ${midY}, ${x2} ${y2}" stroke="rgba(96,165,250,0.52)" stroke-width="2.4" fill="none" />`;
      }
    });

    if (routeCodes.length >= 2) {
      const pts = routeCodes.map((c) => posMap[c]).filter(Boolean);
      if (pts.length >= 2) {
        const d = pts.map((pt, i) => `${i === 0 ? 'M' : 'L'} ${pt.x + NODE_W / 2} ${pt.y + NODE_H / 2}`).join(' ');
        paths += `<path class="gmap-route-line" d="${d}" />`;
      }
    }
    svgEl.innerHTML = paths;

    const selCode = typeof selectedCode !== 'undefined' ? selectedCode : 'CHB-01';
    const routeSet = new Set(routeCodes);

    nodesEl.innerHTML = Object.values(posMap).map(({ x, y, m }) => {
      const isFem = (m.gender || '').toLowerCase() === 'female' || (m.relationship || '').toLowerCase().includes('daughter');
      const totalKids = (childrenOf[m.member_code] || []).length;
      const totalDesc = descCount[m.member_code] || 0;
      const isFocus = drillMode && m.member_code === focusRootCode;
      const cls = [
        'mapnav-node',
        isFem ? 'female' : '',
        m.generation === 0 ? 'gen0' : '',
        (m.member_code === selCode || isFocus) ? 'active-pin' : '',
        routeSet.has(m.member_code) ? 'on-route' : '',
      ].filter(Boolean).join(' ');
      const spTxt = m.spouse_name ? `<div style="font-size:0.68rem;color:#f9a8d4;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">💍 ${m.spouse_name_hi || m.spouse_name}</div>` : '';
      const drillBtn = totalKids > 0
        ? `<button class="mn-drill-pill" onclick="event.stopPropagation(); window.drillToNode('${m.member_code}')">${isFocus ? `📂 ${totalKids} संतान (${totalDesc} कुल)` : `🔽 Drill (${totalKids} संतान • ${totalDesc})`}</button>`
        : `<div style="margin-top:4px;font-size:0.66rem;color:#64748b;">🌿 Gen ${m.generation}</div>`;

      return `
        <div class="${cls}" data-code="${m.member_code}" style="left:${x}px;top:${y}px;" onclick="window.onMapNodeTap('${m.member_code}', event)" ondblclick="event.stopPropagation(); window.drillToNode('${m.member_code}')">
          <span class="mapnav-pin">📍</span>
          <div style="display:flex;justify-content:space-between;align-items:center;gap:4px;">
            <span class="badge" style="font-size:0.62rem;padding:1px 6px;">${m.member_code}</span>
            <span style="font-size:0.64rem;color:#94a3b8;">Gen ${m.generation}</span>
          </div>
          <div style="font-weight:700;font-size:0.8rem;color:#fff;margin-top:3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${m.member_name}</div>
          <div style="font-size:0.74rem;color:#fcd34d;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">${m.member_name_hi || ''}</div>
          ${spTxt}
          ${drillBtn}
        </div>`;
    }).join('');

    drawMinimap();
  }

  function drawMinimap() {
    const canvas = document.getElementById('mapnav-minimap');
    const stage = document.getElementById('mapnav-stage');
    if (!canvas || !stage || !worldW || !worldH) return;
    const ctx = canvas.getContext('2d');
    const mw = canvas.width, mh = canvas.height;
    ctx.clearRect(0, 0, mw, mh);
    const scale = Math.min(mw / worldW, mh / worldH);
    const ox = (mw - worldW * scale) / 2;
    const oy = (mh - worldH * scale) / 2;

    const selCode = typeof selectedCode !== 'undefined' ? selectedCode : 'CHB-01';
    Object.values(posMap).forEach(({ x, y, m }) => {
      ctx.fillStyle = m.member_code === selCode ? '#fbbf24' : (routeCodes.includes(m.member_code) ? '#34d399' : '#60a5fa');
      ctx.fillRect(ox + x * scale, oy + y * scale, Math.max(3, NODE_W * scale), Math.max(2, NODE_H * scale));
    });

    const vx = (-panX / zoom) * scale + ox;
    const vy = (-panY / zoom) * scale + oy;
    const vw = (stage.clientWidth / zoom) * scale;
    const vh = (stage.clientHeight / zoom) * scale;
    ctx.strokeStyle = '#fcd34d';
    ctx.lineWidth = 1.5;
    ctx.strokeRect(vx, vy, vw, vh);
  }

  function openPlaceCard(m) {
    if (!m) return;
    const card = document.getElementById('mn-place-card');
    if (!card) return;
    const mob = m.mobile_number || '9000000001';
    document.getElementById('mn-pc-code').textContent = `${m.member_code} • Gen ${m.generation}`;
    document.getElementById('mn-pc-name').textContent = m.member_name;
    document.getElementById('mn-pc-hi').textContent = m.member_name_hi || '';
    document.getElementById('mn-pc-meta').innerHTML =
      `<div><strong>पिता:</strong> ${m.father_name_hi || m.father_name}</div>` +
      (m.spouse_name ? `<div><strong>जीवनसाथी:</strong> 💍 ${m.spouse_name_hi || m.spouse_name}</div>` : '') +
      `<div><strong>मोबाइल:</strong> ${mob} • <strong>शहर:</strong> ${m.current_city || m.ancestral_origin || '—'}</div>`;
    if (typeof updatePhotoBadge === 'function') updatePhotoBadge('mn-pc-img', 'mn-pc-fb', m);
    document.getElementById('mn-pc-call').href = `tel:${mob}`;
    if (typeof waDigits === 'function') {
      document.getElementById('mn-pc-wa').href = `https://wa.me/${waDigits(mob)}?text=${encodeURIComponent('🙏 जय जिनेन्द्र! ' + (m.member_name_hi || m.member_name))}`;
    }
    card.classList.add('open');
  }

  window.drillToNode = (code) => {
    const members = getMembers();
    const { byCode, childrenOf } = buildIndex(members);
    const target = byCode[code];
    if (!target) return;
    // If leaf node with no children, drill to its parent while highlighting the leaf!
    const kids = childrenOf[code] || [];
    focusRootCode = kids.length ? code : (target.parent_code || code);
    drillMode = true;
    if (typeof selectMemberEverywhere === 'function') selectMemberEverywhere(code, true);
    renderMapNavTree();
    window.fitMapNav();
    openPlaceCard(target);
  };

  window.drillUpOneLevel = () => {
    const members = getMembers();
    const { byCode } = buildIndex(members);
    const cur = byCode[focusRootCode];
    if (cur && cur.parent_code) {
      window.drillToNode(cur.parent_code);
    } else {
      drillMode = false;
      renderMapNavTree();
      window.fitMapNav();
    }
  };

  window.toggleMapDrillMode = () => {
    drillMode = !drillMode;
    renderMapNavTree();
    window.fitMapNav();
  };

  window.drillIntoSelectedMapNode = () => {
    const sel = typeof selectedCode !== 'undefined' ? selectedCode : focusRootCode;
    window.drillToNode(sel);
  };

  window.onMapNodeTap = (code, ev) => {
    if (ev) ev.stopPropagation();
    window.flyToMapNode(code, true);
  };

  window.flyToMapNode = (code, openCard = true) => {
    const members = getMembers();
    const { byCode, childrenOf } = buildIndex(members);
    const m = byCode[code];
    if (!m) return;
    if (drillMode) {
      const kids = childrenOf[code] || [];
      focusRootCode = kids.length ? code : (m.parent_code || code);
      renderMapNavTree();
    }
    const pos = posMap[code];
    const stage = document.getElementById('mapnav-stage');
    if (!pos || !stage) return;
    if (typeof selectMemberEverywhere === 'function') selectMemberEverywhere(code, true);
    const flyEl = document.getElementById('mn-fly-select');
    if (flyEl) flyEl.value = code;
    renderMapNavTree();
    const targetZoom = Math.max(zoom, 0.96);
    const tx = stage.clientWidth / 2 - (pos.x + NODE_W / 2) * targetZoom;
    const ty = stage.clientHeight / 2 - (pos.y + NODE_H / 2) * targetZoom;
    animateCamera(tx, ty, targetZoom, 460);
    if (openCard) openPlaceCard(pos.m);
  };

  window.mapZoomBy = (factor, cx = null, cy = null) => {
    const stage = document.getElementById('mapnav-stage');
    if (!stage) return;
    const centerX = cx !== null ? cx : stage.clientWidth / 2;
    const centerY = cy !== null ? cy : stage.clientHeight / 2;
    const newZoom = Math.max(0.22, Math.min(2.2, zoom * factor));
    const ratio = newZoom / zoom;
    panX = centerX - (centerX - panX) * ratio;
    panY = centerY - (centerY - panY) * ratio;
    zoom = newZoom;
    applyTransform();
  };

  window.fitMapNav = () => {
    const stage = document.getElementById('mapnav-stage');
    if (!stage || !worldW || !worldH) return;
    const fitZ = Math.max(0.24, Math.min(1.05, Math.min((stage.clientWidth - 44) / worldW, (stage.clientHeight - 44) / worldH)));
    const tx = (stage.clientWidth - worldW * fitZ) / 2;
    const ty = Math.max(16, (stage.clientHeight - worldH * fitZ) / 2);
    animateCamera(tx, ty, fitZ, 420);
  };

  window.traceMapRoute = async () => {
    const fromCode = document.getElementById('mn-route-from')?.value;
    const toCode = document.getElementById('mn-route-to')?.value;
    if (!fromCode || !toCode) return;
    try {
      const lang = typeof currentLang !== 'undefined' ? currentLang : 'hi';
      const res = await apiFetch(`/api/tree/relation-path?from_code=${fromCode}&to_code=${toCode}&language=${lang}`);
      routeCodes = res.path_codes || [];
      routeStepIdx = 0;
      document.getElementById('mn-route-title').textContent = `🧭 ${res.relation_label} (${routeCodes.length} steps)`;
      document.getElementById('mn-route-summary').textContent = res.summary;
      document.getElementById('mn-route-bar').classList.add('open');
      renderMapNavTree();
      if (routeCodes.length) window.flyToMapNode(routeCodes[0], true);
      if (typeof playIndianVoice === 'function') playIndianVoice(res.summary, false);
    } catch (e) {
      if (typeof showToast === 'function') showToast(e.message);
    }
  };

  window.stepMapRoute = (delta) => {
    if (!routeCodes.length) return;
    routeStepIdx = (routeStepIdx + delta + routeCodes.length) % routeCodes.length;
    window.flyToMapNode(routeCodes[routeStepIdx], true);
  };

  window.clearMapRoute = () => {
    routeCodes = [];
    document.getElementById('mn-route-bar').classList.remove('open');
    renderMapNavTree();
    window.fitMapNav();
  };

  window.setMapRouteStart = () => {
    const sel = typeof selectedCode !== 'undefined' ? selectedCode : 'CHB-01';
    const el = document.getElementById('mn-route-from');
    if (el) el.value = sel;
    if (typeof showToast === 'function') showToast(`Route start set to ${sel}`);
  };

  window.askBhatAboutMapSelected = () => {
    const sel = typeof selectedCode !== 'undefined' ? selectedCode : 'CHB-01';
    const m = posMap[sel]?.m;
    if (!m) return;
    document.getElementById('mn-talk-in').value = `${m.member_name} के बारे में बताइए`;
    window.sendMapNavCommand();
  };

  window.sendMapNavCommand = async () => {
    const inp = document.getElementById('mn-talk-in');
    const txt = (inp?.value || '').trim();
    if (!txt) return;
    inp.value = '';
    const low = txt.toLowerCase();

    if (/zoom\s*in|बड़ा|पास|ज़ूम इन/.test(low)) { window.mapZoomBy(1.3); return; }
    if (/zoom\s*out|छोटा|दूर|ज़ूम आउट/.test(low)) { window.mapZoomBy(0.75); return; }
    if (/back|up|ऊपर|पीछे/.test(low)) { window.drillUpOneLevel(); return; }
    if (/all|पूरा|sabhi/.test(low) && /show|dikhao|fit/.test(low)) { drillMode = false; renderMapNavTree(); window.fitMapNav(); return; }
    if (/fit|reset/.test(low)) { window.fitMapNav(); return; }

    try {
      const lang = typeof currentLang !== 'undefined' ? currentLang : 'hi';
      const res = await apiFetch('/api/ai/bhat', {
        method: 'POST',
        body: JSON.stringify({
          question: txt,
          language: lang,
          user_id: typeof currentUserId === 'function' ? currentUserId() : 'map_nav',
          user_name: typeof currentUserName === 'function' ? currentUserName() : 'Visitor',
          last_member_code: typeof selectedCode !== 'undefined' ? selectedCode : null,
        }),
      });
      if (res.focus_member_code) {
        window.flyToMapNode(res.focus_member_code, true);
      }
      if (typeof showToast === 'function') showToast(res.answer);
      if (typeof playIndianVoice === 'function') playIndianVoice(res.answer, true);
    } catch (e) {
      if (typeof showToast === 'function') showToast(e.message);
    }
  };

  function bindStageEvents() {
    const stage = document.getElementById('mapnav-stage');
    const minimap = document.getElementById('mapnav-minimap');
    if (!stage || stage._bound) return;
    stage._bound = true;

    let dragging = false, sx = 0, sy = 0, spx = 0, spy = 0;
    let pinchDist = 0;

    stage.addEventListener('wheel', (e) => {
      e.preventDefault();
      const rect = stage.getBoundingClientRect();
      const factor = e.deltaY < 0 ? 1.14 : 0.88;
      window.mapZoomBy(factor, e.clientX - rect.left, e.clientY - rect.top);
    }, { passive: false });

    stage.addEventListener('pointerdown', (e) => {
      if (e.target.closest('.mapnav-node, .gmap-controls, .gmap-place-card, .gmap-route-bar, .gmap-minimap, button')) return;
      dragging = true; sx = e.clientX; sy = e.clientY; spx = panX; spy = panY;
    });
    window.addEventListener('pointermove', (e) => {
      if (!dragging) return;
      panX = spx + (e.clientX - sx);
      panY = spy + (e.clientY - sy);
      applyTransform();
    });
    window.addEventListener('pointerup', () => { dragging = false; });

    stage.addEventListener('touchstart', (e) => {
      if (e.touches.length === 2) {
        pinchDist = Math.hypot(e.touches[0].clientX - e.touches[1].clientX, e.touches[0].clientY - e.touches[1].clientY);
      }
    }, { passive: true });
    stage.addEventListener('touchmove', (e) => {
      if (e.touches.length === 2 && pinchDist > 0) {
        e.preventDefault();
        const d = Math.hypot(e.touches[0].clientX - e.touches[1].clientX, e.touches[0].clientY - e.touches[1].clientY);
        const rect = stage.getBoundingClientRect();
        const cx = (e.touches[0].clientX + e.touches[1].clientX) / 2 - rect.left;
        const cy = (e.touches[0].clientY + e.touches[1].clientY) / 2 - rect.top;
        window.mapZoomBy(d / pinchDist, cx, cy);
        pinchDist = d;
      }
    }, { passive: false });

    if (minimap) {
      minimap.addEventListener('click', (e) => {
        const rect = minimap.getBoundingClientRect();
        const mx = e.clientX - rect.left, my = e.clientY - rect.top;
        const scale = Math.min(minimap.width / worldW, minimap.height / worldH);
        const ox = (minimap.width - worldW * scale) / 2;
        const oy = (minimap.height - worldH * scale) / 2;
        const wx = (mx - ox) / scale, wy = (my - oy) / scale;
        animateCamera(stage.clientWidth / 2 - wx * zoom, stage.clientHeight / 2 - wy * zoom, zoom, 320);
      });
    }
  }

  window.rebuildMapNav = () => {
    renderMapNavTree();
    bindStageEvents();
  };

  window.initMapNavIfNeeded = () => {
    renderMapNavTree();
    bindStageEvents();
    if (!booted) {
      booted = true;
      window.fitMapNav();
    } else {
      applyTransform();
    }
  };
})();

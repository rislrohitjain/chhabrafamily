/**
 * BhatJi Rajasthani Royal Humanoid Robot Renderer
 * Composes /static/rajrobot-*.png layers cleanly at 60 FPS with human-like motion:
 * - Natural chest/Bandhgala breathing expansion & left-chest cyan AI brooch pulse
 * - Visible human-like shoulder lift, outward roll & conversational engagement
 * - Neck-pivoted head inside Rajasthani Safa with moving eyes, blinks, nose flare & elastic lips
 * - Elbow-hinged gold-cuffed maroon sleeves & articulated 5-finger titanium robot hands
 */
(() => {
  const S = 800;

  // Measured exact anatomical pivots on normalized 800x800 rajrobot layers
  const PIV_NECK = { x: 400, y: 302 };
  const PIV_BROOCH = { x: 500.4, y: 466.0 };
  const PIV_CHEST = { x: 400, y: 455 };
  const PIV_SH_L = { x: 222, y: 356 };
  const PIV_SH_R = { x: 578, y: 356 };
  const PIV_EL_L = { x: 205, y: 560 };
  const PIV_EL_R = { x: 595, y: 560 };

  function lerp(a, b, t) {
    return a + (b - a) * t;
  }

  function clamp(v, lo, hi) {
    return Math.max(lo, Math.min(hi, v));
  }

  function loadImg(url) {
    const im = new Image();
    im.crossOrigin = 'anonymous';
    im._ok = false;
    im.onload = () => { im._ok = true; };
    im.src = url;
    return im;
  }

  function rotateAround(px, py, ox, oy, angRad) {
    const dx = px - ox;
    const dy = py - oy;
    const c = Math.cos(angRad);
    const s = Math.sin(angRad);
    return {
      x: ox + dx * c - dy * s,
      y: oy + dx * s + dy * c,
    };
  }

  function mountBhat3DAvatar({
    container,
    lipSync,
    fallbackEl = null,
    lipPillEl = null,
    eqEl = null,
    getState = () => ({ talking: false, listening: false, thinking: false, waveUntil: 0, audioEnergy: 0 }),
  }) {
    if (!container) return null;

    const canvas = document.createElement('canvas');
    canvas.style.position = 'absolute';
    canvas.style.inset = '0';
    canvas.style.zIndex = '2';
    canvas.style.width = '100%';
    canvas.style.height = '100%';
    canvas.style.display = 'block';
    container.appendChild(canvas);
    const ctx = canvas.getContext('2d');

    const imgs = {
      torso: loadImg('/static/rajrobot-torso.png?v=9'),
      uarmL: loadImg('/static/rajrobot-uarm-l.png?v=9'),
      uarmR: loadImg('/static/rajrobot-uarm-r.png?v=9'),
      farmL: loadImg('/static/rajrobot-farm-l.png?v=9'),
      farmR: loadImg('/static/rajrobot-farm-r.png?v=9'),
      fallback: loadImg('/static/rajrobot-full.png?v=9'),
    };

    const motes = Array.from({ length: 24 }, () => ({
      x: Math.random() * S,
      y: Math.random() * S,
      vy: 0.25 + Math.random() * 0.42,
      r: 1.1 + Math.random() * 2.0,
      a: 0.18 + Math.random() * 0.42,
    }));

    let dpr = 1;
    let cw = 520;
    let ch = 420;
    function resize() {
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      cw = Math.max(container.clientWidth || 520, 200);
      ch = Math.max(container.clientHeight || 420, 180);
      canvas.width = Math.round(cw * dpr);
      canvas.height = Math.round(ch * dpr);
    }
    resize();
    if (window.ResizeObserver) new ResizeObserver(resize).observe(container);
    window.addEventListener('resize', resize);

    let targetPtrX = 0;
    let targetPtrY = 0;
    container.addEventListener('pointermove', (ev) => {
      const r = container.getBoundingClientRect();
      if (!r.width || !r.height) return;
      targetPtrX = clamp(((ev.clientX - r.left) / r.width) * 2 - 1, -1, 1);
      targetPtrY = clamp(((ev.clientY - r.top) / r.height) * 2 - 1, -1, 1);
      if (lipSync) lipSync.setGazeTarget(targetPtrX, targetPtrY);
    });
    container.addEventListener('pointerleave', () => {
      targetPtrX = 0;
      targetPtrY = 0;
      if (lipSync) lipSync.setGazeTarget(0, 0);
    });

    const pose = {
      headTilt: 0, headX: 0, headY: 0,
      shL: 0, shLiftL: 0, elL: 0, fwdL: 1.0,
      shR: 0, shLiftR: 0, elR: 0, fwdR: 1.0,
    };

    function animLoop() {
      requestAnimationFrame(animLoop);
      const now = performance.now();
      const st = getState();
      const isTalking = !!st.talking;
      const isListening = !!st.listening;
      const isThinking = !!st.thinking;
      const isWaving = now < (st.waveUntil || 0);
      const en = isTalking ? (st.audioEnergy || 0) : 0;

      if (lipSync) {
        if (isWaving) lipSync.setMood('namaste');
        else if (isTalking) lipSync.setMood('talking');
        else if (isThinking) lipSync.setMood('thinking');
        else if (isListening) lipSync.setMood('listening');
        else lipSync.setMood('idle');

        lipSync.drawFrame(now, isTalking, en);
        if (lipPillEl) {
          if (isTalking && (lipSync.currentWord || lipSync.currentVisemeLabel)) {
            lipPillEl.style.display = 'inline-block';
            lipPillEl.textContent = `🗣️ ${lipSync.currentWord || 'बोल रहे हैं'} • ${lipSync.currentVisemeLabel}`;
          } else {
            lipPillEl.style.display = 'none';
          }
        }
      }

      const breath = lipSync ? lipSync.breathLevel : (0.5 + 0.5 * Math.sin(now * 0.0016));
      const allReady = imgs.torso._ok && imgs.uarmL._ok && imgs.uarmR._ok && imgs.farmL._ok && imgs.farmR._ok;
      if (allReady && fallbackEl && fallbackEl.style.display !== 'none') {
        fallbackEl.style.display = 'none';
      }

      ctx.save();
      ctx.scale(dpr, dpr);
      ctx.clearRect(0, 0, cw, ch);

      const scale = Math.min((cw * 0.96) / S, (ch * 0.95) / 765);
      const offX = (cw - S * scale) * 0.5;
      const offY = (ch - 765 * scale) * 0.52;

      ctx.save();
      ctx.translate(offX, offY);
      ctx.scale(scale, scale);

      // 1) ROYAL RAJASTHANI GOLD-CYAN STUDIO AURA & PARTICLES
      const auraCol = isTalking ? '52, 211, 153' : (isListening ? '251, 191, 36' : '245, 158, 11');
      const backGlow = ctx.createRadialGradient(400, 350, 36, 400, 360, 345);
      backGlow.addColorStop(0.0, `rgba(${auraCol}, ${0.18 + breath * 0.06 + en * 0.12})`);
      backGlow.addColorStop(0.55, 'rgba(56, 189, 248, 0.09)');
      backGlow.addColorStop(1.0, 'rgba(5, 8, 17, 0)');
      ctx.fillStyle = backGlow;
      ctx.beginPath();
      ctx.arc(400, 360, 345, 0, Math.PI * 2);
      ctx.fill();

      // Royal subtle rotating mandalic telemetry halo behind shoulders
      ctx.save();
      ctx.translate(400, 320);
      ctx.rotate(now * 0.00025);
      ctx.strokeStyle = `rgba(${auraCol}, 0.28)`;
      ctx.lineWidth = 2.2;
      ctx.setLineDash([28, 14, 8, 14]);
      ctx.beginPath();
      ctx.arc(0, 0, 250, 0, Math.PI * 2);
      ctx.stroke();
      ctx.restore();

      motes.forEach((m) => {
        m.y -= m.vy * (isTalking ? 1.7 : 1.0);
        if (m.y < 20) { m.y = 755; m.x = Math.random() * S; }
        ctx.fillStyle = `rgba(${auraCol}, ${m.a})`;
        ctx.beginPath();
        ctx.arc(m.x, m.y, m.r, 0, Math.PI * 2);
        ctx.fill();
      });

      if (!allReady) {
        if (imgs.fallback._ok) ctx.drawImage(imgs.fallback, 0, 0, S, S);
        ctx.restore();
        ctx.restore();
        return;
      }

      // Compute natural human-like body, shoulder, arm, hand & head kinematics
      let tHeadTilt = targetPtrX * 0.045 + Math.sin(now * 0.0009) * 0.02;
      let tHeadX = targetPtrX * 3.5;
      let tHeadY = -breath * 5.0 + targetPtrY * 2.5;

      let tShL = 0.014 + breath * 0.026;
      let tShLiftL = -breath * 5.0;
      let tElL = -0.02 - breath * 0.04;
      let tFwdL = 1.0;

      let tShR = -0.014 - breath * 0.026;
      let tShLiftR = -breath * 5.0;
      let tElR = 0.02 + breath * 0.04;
      let tFwdR = 1.0;

      if (isWaving) {
        // 🙏 Namaste / Jay Jinendra — shoulders engage, forearms & robot hands join gracefully inward!
        tHeadTilt = 0.025 * Math.sin(now * 0.004);
        tHeadY += 5.0;
        tShL = -0.08; tShLiftL = -4.0; tElL = -0.32; tFwdL = 1.05;
        tShR = 0.08;  tShLiftR = -4.0; tElR = 0.32;  tFwdR = 1.05;
      } else if (isThinking) {
        // Contemplative thinking — right shoulder & forearm lift hand gently upward
        tHeadTilt = -0.055;
        tHeadX = -4;
        tHeadY -= 3;
        tShL = 0.01; tShLiftL = -breath * 4; tElL = -0.04; tFwdL = 1.0;
        tShR = 0.10; tShLiftR = -6.5;        tElR = 0.36;  tFwdR = 1.05;
      } else if (isTalking) {
        // Human-like animated shoulders + asymmetric conversational hands synced to voice rhythm!
        const bL = Math.sin(now * 0.0043);
        const bR = Math.cos(now * 0.0036 + 0.65);
        const amp = 0.11 + en * 0.18;
        tHeadTilt = Math.sin(now * 0.0026) * (0.04 + en * 0.03);
        tHeadY += Math.sin(now * 0.0068) * (2.6 + en * 3.5);

        tShL = -0.03 - Math.max(0, bL) * 0.045;
        tShLiftL = -breath * 4.5 - Math.max(0, bL) * 4.5;
        tElL = -0.14 - bL * amp;
        tFwdL = 1.02 + Math.max(0, bL) * 0.045;

        tShR = 0.03 + Math.max(0, bR) * 0.045;
        tShLiftR = -breath * 4.5 - Math.max(0, bR) * 4.5;
        tElR = 0.14 + bR * amp;
        tFwdR = 1.02 + Math.max(0, bR) * 0.045;
      } else if (isListening) {
        tHeadTilt = 0.028 * Math.sin(now * 0.002);
        tShL = -0.025; tShLiftL = -3 - breath * 3; tElL = -0.09 - breath * 0.03; tFwdL = 1.02;
        tShR = 0.025;  tShLiftR = -3 - breath * 3; tElR = 0.09 + breath * 0.03;  tFwdR = 1.02;
      }

      pose.headTilt = lerp(pose.headTilt, tHeadTilt, 0.10);
      pose.headX = lerp(pose.headX, tHeadX, 0.10);
      pose.headY = lerp(pose.headY, tHeadY, 0.12);
      pose.shL = lerp(pose.shL, tShL, 0.11);
      pose.shLiftL = lerp(pose.shLiftL, tShLiftL, 0.11);
      pose.elL = lerp(pose.elL, tElL, 0.11);
      pose.fwdL = lerp(pose.fwdL, tFwdL, 0.11);
      pose.shR = lerp(pose.shR, tShR, 0.11);
      pose.shLiftR = lerp(pose.shLiftR, tShLiftR, 0.11);
      pose.elR = lerp(pose.elR, tElR, 0.11);
      pose.fwdR = lerp(pose.fwdR, tFwdR, 0.11);

      // 2) TORSO LAYER — Maroon Bandhgala Chest Breathing Expansion
      const torsoLiftY = -breath * 4.4;
      const torsoScaleX = 1.0 + breath * 0.024;
      const torsoScaleY = 1.0 + breath * 0.018;
      ctx.save();
      ctx.translate(PIV_CHEST.x, PIV_CHEST.y + torsoLiftY);
      ctx.scale(torsoScaleX, torsoScaleY);
      ctx.drawImage(imgs.torso, -PIV_CHEST.x, -PIV_CHEST.y, S, S);
      ctx.restore();

      // Subtle glowing cyan AI Brooch Emblem pulse at chest (500.4, 466.0)
      const brR = 30 + breath * 8 + (isTalking ? en * 14 : 0);
      const brA = isTalking ? (0.42 + en * 0.42) : (0.20 + breath * 0.24);
      const bg = ctx.createRadialGradient(PIV_BROOCH.x, PIV_BROOCH.y + torsoLiftY, 3, PIV_BROOCH.x, PIV_BROOCH.y + torsoLiftY, brR);
      bg.addColorStop(0.0, `rgba(186, 230, 253, ${brA})`);
      bg.addColorStop(0.5, `rgba(56, 189, 248, ${brA * 0.5})`);
      bg.addColorStop(1.0, 'rgba(56, 189, 248, 0)');
      ctx.save();
      ctx.globalCompositeOperation = 'lighter';
      ctx.fillStyle = bg;
      ctx.beginPath();
      ctx.arc(PIV_BROOCH.x, PIV_BROOCH.y + torsoLiftY, brR, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();

      // 3) LEFT & RIGHT SHOULDERS, MAROON SLEEVES & REAL 5-FINGER ROBOT HANDS
      const drawArm = (uarm, farm, sh, el, shAng, shLiftY, elAng, fwdScale) => {
        const shX = sh.x + (sh.x < 400 ? -breath * 3.2 : breath * 3.2);
        const shY = sh.y + shLiftY;

        ctx.save();
        ctx.translate(shX, shY);
        ctx.rotate(shAng);
        ctx.drawImage(uarm, -sh.x, -sh.y, S, S);
        ctx.restore();

        const elWorld = rotateAround(el.x, el.y, sh.x, sh.y, shAng);
        const elX = elWorld.x + (shX - sh.x);
        const elY = elWorld.y + (shY - sh.y);

        ctx.save();
        ctx.translate(elX, elY);
        ctx.rotate(shAng + elAng);
        ctx.scale(fwdScale, fwdScale);
        ctx.drawImage(farm, -el.x, -el.y, S, S);
        ctx.restore();
      };

      drawArm(imgs.uarmL, imgs.farmL, PIV_SH_L, PIV_EL_L, pose.shL, pose.shLiftL, pose.elL, pose.fwdL);
      drawArm(imgs.uarmR, imgs.farmR, PIV_SH_R, PIV_EL_R, pose.shR, pose.shLiftR, pose.elR, pose.fwdR);

      // 4) NECK-PIVOTED HEAD (Rajasthani Safa + Living Robot Face)
      const headSrc = (lipSync && lipSync.loaded) ? lipSync.canvas : null;
      if (headSrc) {
        ctx.save();
        ctx.translate(PIV_NECK.x + pose.headX, PIV_NECK.y + pose.headY);
        ctx.rotate(pose.headTilt);
        ctx.drawImage(headSrc, -PIV_NECK.x, -PIV_NECK.y, S, S);
        ctx.restore();
      }

      ctx.restore();
      ctx.restore();

      // 5) LIVE VOICE EQUALIZER BARS
      if (eqEl && eqEl.children.length) {
        const bars = eqEl.children;
        for (let i = 0; i < bars.length; i++) {
          let h = 4;
          if (isTalking) {
            const wave = Math.abs(Math.sin(now * 0.015 + i * 0.72));
            h = Math.round(6 + (en > 0.03 ? en * 28 : 16) * wave);
          } else if (isListening) {
            h = Math.round(5 + 10 * Math.abs(Math.sin(now * 0.008 + i * 0.6)));
          } else {
            h = Math.round(4 + breath * 5 * (0.5 + 0.5 * Math.sin(i * 0.8 + now * 0.002)));
          }
          bars[i].style.height = h + 'px';
          bars[i].style.opacity = isTalking ? '0.95' : (isListening ? '0.85' : '0.45');
          bars[i].style.background = isTalking ? '#34d399' : (isListening ? '#fbbf24' : '#38bdf8');
        }
      }
    }
    animLoop();

    return { resize };
  }

  window.Bhat3DAvatar = { mount: mountBhat3DAvatar };
})();

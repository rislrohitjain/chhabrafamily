/**
 * BhatJi Rajasthani Robot Facial & Breathing Animator (800x800 Head Engine)
 * Drives /static/rajrobot-head.png with glowing cyan eye tracking, curved metallic
 * eyelids for blinks & double-blinks, subtle nostril breath flare, and elastic
 * brushed-titanium lip/chin speech over shaded oral cavity & ivory teeth.
 */
(() => {
  const W = 800;
  const H = 800;

  // Measured exact landmarks on static/rajrobot-head.png (800x800)
  const EYE_L = { x: 366.3, y: 211.0, rx: 16.0, ry: 6.2 };
  const EYE_R = { x: 433.0, y: 210.5, rx: 16.0, ry: 6.2 };
  const NOSE_TIP = { x: 399, y: 236 };
  const NOS_L = { x: 390, y: 250 };
  const NOS_R = { x: 408, y: 250 };
  const MOUTH_X = 400;
  const MOUTH_Y = 273;

  const VISEME_SHAPES = {
    REST: { open: 0.00, width: 1.00, round: 0.05, teeth: 0.00, smile: 0.26, label: 'READY' },
    AA:   { open: 0.90, width: 0.98, round: 0.22, teeth: 0.78, smile: 0.14, label: 'आ / AA' },
    EE:   { open: 0.44, width: 1.12, round: 0.04, teeth: 0.90, smile: 0.50, label: 'ई / EE' },
    OO:   { open: 0.65, width: 0.80, round: 0.92, teeth: 0.16, smile: 0.02, label: 'ओ / OO' },
    BMP:  { open: 0.02, width: 0.94, round: 0.10, teeth: 0.00, smile: 0.10, label: 'प-म / MBP' },
    FV:   { open: 0.24, width: 1.02, round: 0.10, teeth: 0.72, smile: 0.18, label: 'व-फ / FV' },
    LTH:  { open: 0.52, width: 1.04, round: 0.18, teeth: 0.75, smile: 0.22, label: 'त-न / TH' },
  };

  function classifyCharViseme(ch) {
    if (!ch || /[\s,।.!?;:\-—()]/.test(ch)) return 'REST';
    if ('आअएऐaAeE'.includes(ch) || ch === '\u093e' || ch === '\u0947' || ch === '\u0948') return 'AA';
    if ('इईiIyY'.includes(ch) || ch === '\u093f' || ch === '\u0940') return 'EE';
    if ('उऊओऔoOuUwW'.includes(ch) || ch === '\u0941' || ch === '\u0942' || ch === '\u094b' || ch === '\u094c') return 'OO';
    if ('पफबभमpPbBmM'.includes(ch)) return 'BMP';
    if ('वफfFvV'.includes(ch)) return 'FV';
    return 'LTH';
  }

  function buildTimeline(text) {
    const clean = String(text || '').trim();
    if (!clean) return [];
    const words = clean.split(/\s+/).filter(Boolean);
    const frames = [];
    for (const word of words) {
      for (const ch of Array.from(word)) {
        frames.push({ word, viseme: classifyCharViseme(ch) });
      }
      frames.push({ word, viseme: 'REST' });
    }
    return frames;
  }

  function lerp(a, b, t) {
    return a + (b - a) * t;
  }

  function clamp(v, lo, hi) {
    return Math.max(lo, Math.min(hi, v));
  }

  function sampleHumanBreath(nowMs, rateMult = 1.0) {
    const period = 4200 / rateMult;
    const p = (((nowMs % period) + period) % period) / period;
    if (p < 0.36) {
      const t = p / 0.36;
      return 0.5 - 0.5 * Math.cos(Math.PI * t);
    }
    if (p < 0.88) {
      const t = (p - 0.36) / 0.52;
      return 0.5 + 0.5 * Math.cos(Math.PI * t);
    }
    return 0.0;
  }

  function makeFeatheredPatch(img, sx, sy, sw, sh, rxFrac = 0.48, ryFrac = 0.46) {
    const c = document.createElement('canvas');
    c.width = sw;
    c.height = sh;
    const ctx = c.getContext('2d');
    ctx.drawImage(img, sx, sy, sw, sh, 0, 0, sw, sh);
    ctx.globalCompositeOperation = 'destination-in';
    const g = ctx.createRadialGradient(
      sw * 0.5, sh * 0.5, Math.min(sw, sh) * 0.18,
      sw * 0.5, sh * 0.5, Math.max(sw * rxFrac, sh * ryFrac)
    );
    g.addColorStop(0.0, 'rgba(0,0,0,1)');
    g.addColorStop(0.72, 'rgba(0,0,0,0.92)');
    g.addColorStop(1.0, 'rgba(0,0,0,0)');
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, sw, sh);
    ctx.globalCompositeOperation = 'source-over';
    return c;
  }

  class BhatLipSyncEngine {
    constructor(imageUrl = '/static/rajrobot-head.png') {
      this.canvas = document.createElement('canvas');
      this.canvas.width = W;
      this.canvas.height = H;
      this.ctx = this.canvas.getContext('2d');

      this.img = new Image();
      this.img.crossOrigin = 'anonymous';
      this.loaded = false;
      this.img.onload = () => {
        this.loaded = true;
        this._extractPatches();
        this.drawFrame(performance.now(), false, 0);
      };
      this.img.src = imageUrl;

      this.timeline = [];
      this.speechStart = 0;
      this.estDurationMs = 3000;
      this.currentOpen = 0;
      this.currentWidth = 1.0;
      this.currentRound = 0.05;
      this.currentTeeth = 0;
      this.currentSmile = 0.26;
      this.currentWord = '';
      this.currentVisemeLabel = 'READY';

      this.pointerGazeX = 0;
      this.pointerGazeY = 0;
      this.saccadeX = 0;
      this.saccadeY = 0;
      this.nextSaccadeAt = performance.now() + 1400;
      this.gazeX = 0;
      this.gazeY = 0;
      this.nextBlinkAt = performance.now() + 2000;
      this.blinkProgress = 0;
      this.doubleBlinkQueued = false;
      this.squint = 0.05;
      this.browLift = 0;

      this.breathLevel = 0;
      this.mood = 'idle';
      this.audioEl = null;
      this.patches = null;
    }

    _extractPatches() {
      const makeIris = (eye) => {
        const sz = 20;
        const c = document.createElement('canvas');
        c.width = sz;
        c.height = sz;
        const ctx = c.getContext('2d');
        ctx.drawImage(this.img, eye.x - sz * 0.5, eye.y - sz * 0.5, sz, sz, 0, 0, sz, sz);
        ctx.globalCompositeOperation = 'destination-in';
        const g = ctx.createRadialGradient(sz * 0.5, sz * 0.5, 3, sz * 0.5, sz * 0.5, 8.6);
        g.addColorStop(0.0, 'rgba(0,0,0,1)');
        g.addColorStop(0.75, 'rgba(0,0,0,0.94)');
        g.addColorStop(1.0, 'rgba(0,0,0,0)');
        ctx.fillStyle = g;
        ctx.fillRect(0, 0, sz, sz);
        ctx.globalCompositeOperation = 'source-over';
        return c;
      };

      const sampleTone = (sx, sy) => {
        try {
          const p = document.createElement('canvas');
          p.width = 4; p.height = 4;
          const pc = p.getContext('2d');
          pc.drawImage(this.img, sx - 2, sy - 2, 4, 4, 0, 0, 4, 4);
          const d = pc.getImageData(1, 1, 1, 1).data;
          return [d[0], d[1], d[2]];
        } catch (_) {
          return [168, 120, 90];
        }
      };

      this.lidL = sampleTone(EYE_L.x, EYE_L.y - 14);
      this.lidR = sampleTone(EYE_R.x, EYE_R.y - 14);

      this.patches = {
        irisL: makeIris(EYE_L),
        irisR: makeIris(EYE_R),
        browL: makeFeatheredPatch(this.img, EYE_L.x - 22, EYE_L.y - 23, 44, 12),
        browR: makeFeatheredPatch(this.img, EYE_R.x - 22, EYE_R.y - 23, 44, 12),
        nosL: makeFeatheredPatch(this.img, NOS_L.x - 9, NOS_L.y - 7, 16, 13),
        nosR: makeFeatheredPatch(this.img, NOS_R.x - 7, NOS_R.y - 7, 16, 13),
      };
    }

    setGazeTarget(nx, ny) {
      this.pointerGazeX = clamp(nx || 0, -1, 1);
      this.pointerGazeY = clamp(ny || 0, -1, 1);
    }

    setMood(mood) {
      this.mood = mood || 'idle';
    }

    startSpeech(text, audioEl = null) {
      this.timeline = buildTimeline(text);
      this.speechStart = performance.now();
      const wordCount = Math.max(1, String(text || '').trim().split(/\s+/).length);
      this.estDurationMs = Math.max(1400, wordCount * 380);
      this.audioEl = audioEl;
      this.mood = 'talking';
    }

    stopSpeech() {
      this.timeline = [];
      this.currentWord = '';
      this.currentVisemeLabel = 'READY';
      if (this.mood === 'talking') this.mood = 'idle';
    }

    _sampleTargetViseme(now, isTalking, audioEnergy) {
      if (!isTalking) {
        this.currentWord = '';
        this.currentVisemeLabel = 'READY';
        return { ...VISEME_SHAPES.REST, smile: this.mood === 'listening' ? 0.34 : 0.26 };
      }

      let progress = 0;
      if (this.audioEl && Number.isFinite(this.audioEl.duration) && this.audioEl.duration > 0.2) {
        progress = clamp(this.audioEl.currentTime / this.audioEl.duration, 0, 0.999);
      } else {
        progress = clamp((now - this.speechStart) / Math.max(1200, this.estDurationMs), 0, 0.999);
      }

      let base = VISEME_SHAPES.AA;
      if (this.timeline.length > 0) {
        const idx = Math.min(this.timeline.length - 1, Math.floor(progress * this.timeline.length));
        const item = this.timeline[idx];
        base = VISEME_SHAPES[item.viseme] || VISEME_SHAPES.AA;
        this.currentWord = item.word;
        this.currentVisemeLabel = base.label;
      } else {
        const wave = Math.abs(Math.sin(now * 0.017));
        base = wave > 0.6 ? VISEME_SHAPES.AA : (wave > 0.3 ? VISEME_SHAPES.EE : VISEME_SHAPES.LTH);
        this.currentVisemeLabel = base.label;
      }

      const syllabicMod = 0.78 + 0.24 * Math.sin(now * 0.021) + 0.10 * Math.cos(now * 0.037);
      const energyBoost = audioEnergy > 0.03
        ? Math.min(1.24, 0.56 + audioEnergy * 1.15)
        : syllabicMod;

      return {
        open: Math.min(1.0, base.open * energyBoost),
        width: base.width,
        round: base.round,
        teeth: base.teeth,
        smile: base.smile,
      };
    }

    _drawEyes(ctx, now, isTalking, gx, gy, blinkAmt) {
      if (!this.patches) return;

      const tBrow = isTalking
        ? (0.25 + this.currentOpen * 0.44 + 0.15 * Math.sin(now * 0.005))
        : (this.mood === 'thinking' ? 0.5 : (this.mood === 'listening' ? 0.24 : 0.06 * Math.sin(now * 0.0018)));
      this.browLift = lerp(this.browLift, tBrow, 0.12);

      const tSquint = isTalking ? (0.10 + this.currentSmile * 0.20) : (this.mood === 'namaste' ? 0.30 : 0.04);
      this.squint = lerp(this.squint, tSquint, 0.10);

      const eyes = [
        { eye: EYE_L, iris: this.patches.irisL, brow: this.patches.browL, tone: this.lidL || [186, 138, 108], isL: true },
        { eye: EYE_R, iris: this.patches.irisR, brow: this.patches.browR, tone: this.lidR || [186, 138, 108], isL: false },
      ];

      eyes.forEach(({ eye, iris, brow, tone, isL }) => {
        ctx.drawImage(brow, eye.x - 22, eye.y - 23 - this.browLift * 2.0);

        const px = eye.x + gx * 4.2 + (isL ? 0.4 : -0.4);
        const py = eye.y + gy * 1.8;

        ctx.save();
        ctx.beginPath();
        ctx.moveTo(eye.x - eye.rx, eye.y + 0.6);
        ctx.quadraticCurveTo(eye.x, eye.y - eye.ry * 1.24, eye.x + eye.rx, eye.y + 0.4);
        ctx.quadraticCurveTo(eye.x, eye.y + eye.ry * 1.12, eye.x - eye.rx, eye.y + 0.6);
        ctx.closePath();
        ctx.clip();

        // Warm natural white sclera matching Indian complexion makeup
        const scl = ctx.createRadialGradient(eye.x, eye.y, 2, eye.x, eye.y, eye.rx);
        scl.addColorStop(0.0, '#fbf8f5');
        scl.addColorStop(0.68, '#ebe2dc');
        scl.addColorStop(1.0, '#c0aba0');
        ctx.fillStyle = scl;
        ctx.fillRect(eye.x - eye.rx - 2, eye.y - eye.ry - 2, eye.rx * 2 + 4, eye.ry * 2 + 4);

        // Moving crisp glowing sapphire iris + glossy catchlight
        ctx.drawImage(iris, px - 10, py - 10);
        ctx.fillStyle = 'rgba(255, 255, 255, 0.72)';
        ctx.beginPath();
        ctx.arc(px - 2.0, py - 1.8, 1.2, 0, Math.PI * 2);
        ctx.fill();

        const uSh = ctx.createLinearGradient(0, eye.y - eye.ry, 0, eye.y);
        uSh.addColorStop(0, 'rgba(42, 22, 16, 0.36)');
        uSh.addColorStop(1, 'rgba(42, 22, 16, 0)');
        ctx.fillStyle = uSh;
        ctx.fillRect(eye.x - eye.rx, eye.y - eye.ry, eye.rx * 2, eye.ry);

        // Curved warm-toned eyelids for realistic blink
        const uCover = clamp(blinkAmt * 1.05 + this.squint * 0.16, 0, 1.14);
        const lCover = clamp(this.squint * 0.35 + blinkAmt * 0.32, 0, 0.68);
        const [r, g, b] = tone;

        if (uCover > 0.02) {
          const rimY = eye.y - eye.ry + uCover * (eye.ry * 1.86);
          const lg = ctx.createLinearGradient(eye.x - eye.rx, 0, eye.x + eye.rx, 0);
          lg.addColorStop(0.0, `rgb(${Math.max(20, r - 28)},${Math.max(15, g - 24)},${Math.max(12, b - 20)})`);
          lg.addColorStop(0.45, `rgb(${Math.min(255, r + 10)},${Math.min(255, g + 8)},${Math.min(255, b + 6)})`);
          lg.addColorStop(1.0, `rgb(${Math.max(20, r - 30)},${Math.max(15, g - 26)},${Math.max(12, b - 22)})`);
          ctx.fillStyle = lg;
          ctx.beginPath();
          ctx.moveTo(eye.x - eye.rx - 2, eye.y - eye.ry - 3);
          ctx.lineTo(eye.x + eye.rx + 2, eye.y - eye.ry - 3);
          ctx.lineTo(eye.x + eye.rx + 2, eye.y + 1);
          ctx.quadraticCurveTo(eye.x, rimY, eye.x - eye.rx - 2, eye.y + 1);
          ctx.closePath();
          ctx.fill();

          ctx.strokeStyle = 'rgba(30, 18, 14, 0.80)';
          ctx.lineWidth = 1.4;
          ctx.beginPath();
          ctx.moveTo(eye.x - eye.rx, eye.y + 0.6);
          ctx.quadraticCurveTo(eye.x, rimY, eye.x + eye.rx, eye.y + 0.4);
          ctx.stroke();
        }

        if (lCover > 0.02) {
          const rimBotY = eye.y + eye.ry - lCover * (eye.ry * 1.32);
          ctx.fillStyle = `rgb(${Math.max(20, r - 14)},${Math.max(15, g - 12)},${Math.max(12, b - 10)})`;
          ctx.beginPath();
          ctx.moveTo(eye.x - eye.rx - 2, eye.y + eye.ry + 3);
          ctx.lineTo(eye.x + eye.rx + 2, eye.y + eye.ry + 3);
          ctx.lineTo(eye.x + eye.rx + 2, eye.y + 1);
          ctx.quadraticCurveTo(eye.x, rimBotY, eye.x - eye.rx - 2, eye.y + 1);
          ctx.closePath();
          ctx.fill();
        }
        ctx.restore();
      });
    }

    _drawNose(ctx, breath, gx, gy) {
      if (!this.patches) return;
      const flare = clamp(breath * 0.85 + this.currentOpen * 0.35, 0, 1.15);
      const dx = flare * 1.15;
      const dy = flare * 0.45;
      ctx.drawImage(
        this.patches.nosL,
        0, 0, this.patches.nosL.width, this.patches.nosL.height,
        NOS_L.x - 9 - dx, NOS_L.y - 7 + dy,
        this.patches.nosL.width + flare * 0.9, this.patches.nosL.height + flare * 0.45
      );
      ctx.drawImage(
        this.patches.nosR,
        0, 0, this.patches.nosR.width, this.patches.nosR.height,
        NOS_R.x - 7 + dx * 0.3, NOS_R.y - 7 + dy,
        this.patches.nosR.width + flare * 0.9, this.patches.nosR.height + flare * 0.45
      );

      const bx = NOSE_TIP.x + gx * 1.6;
      const by = NOSE_TIP.y - 4 + gy * 0.8;
      const bg = ctx.createRadialGradient(bx, by, 1, bx, by, 9);
      bg.addColorStop(0, `rgba(255, 240, 224, ${0.09 + breath * 0.05})`);
      bg.addColorStop(1, 'rgba(255, 240, 224, 0)');
      ctx.fillStyle = bg;
      ctx.beginPath();
      ctx.ellipse(bx, by, 3.5, 10, 0, 0, Math.PI * 2);
      ctx.fill();
    }

    _drawElasticLipsAndChin(ctx, isTalking) {
      const jawDrop = this.currentOpen * 10.5;
      if (jawDrop < 0.35) return;

      const cornerW = 25 * this.currentWidth;
      const openH = Math.max(0.8, jawDrop * 0.94);

      // Elastic lower-jaw & chin compression (y=273..305 inside chin)
      const startY = MOUTH_Y;
      const endY = 306;
      const bands = 10;
      const bandH = (endY - startY) / bands;
      const jScaleX = lerp(1.0, this.currentWidth, 0.20);
      const srcX = MOUTH_X - 52;
      const srcW = 104;
      const dstX = MOUTH_X - 52 * jScaleX;
      const dstW = srcW * jScaleX;

      for (let i = 0; i < bands; i++) {
        const sy = startY + i * bandH;
        const nextSy = sy + bandH;
        const t0 = i / bands;
        const t1 = (i + 1) / bands;
        const off0 = jawDrop * Math.pow(1 - t0, 1.45) + 0.8 * (1 - t0);
        const off1 = jawDrop * Math.pow(1 - t1, 1.45) + 0.8 * (1 - t1);
        const dy0 = sy + off0;
        const dy1 = nextSy + off1;
        ctx.drawImage(this.img, srcX, sy, srcW, bandH + 0.6, dstX, dy0, dstW, Math.max(1, dy1 - dy0 + 0.6));
      }

      // Subtle upper lip elastic lift (y=258..273)
      const uLift = this.currentOpen * 1.7;
      const uScaleX = lerp(1.0, this.currentWidth, 0.26);
      ctx.drawImage(
        this.img,
        MOUTH_X - 40, 258, 80, 15,
        MOUTH_X - 40 * uScaleX, 258 - uLift, 80 * uScaleX, 15
      );

      // Recessed oral cavity & upper ivory teeth
      const topY = MOUTH_Y - uLift * 0.85;
      const botY = MOUTH_Y + jawDrop;
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(MOUTH_X - cornerW, MOUTH_Y);
      ctx.quadraticCurveTo(MOUTH_X, topY - 1.3, MOUTH_X + cornerW, MOUTH_Y);
      ctx.quadraticCurveTo(MOUTH_X, botY + 1.3, MOUTH_X - cornerW, MOUTH_Y);
      ctx.closePath();
      ctx.fillStyle = '#090d16';
      ctx.fill();
      ctx.clip();

      const cav = ctx.createRadialGradient(MOUTH_X, (topY + botY) * 0.5, 1, MOUTH_X, (topY + botY) * 0.5, cornerW * 0.9);
      cav.addColorStop(0, isTalking ? `rgba(56, 189, 248, ${0.14 + this.currentOpen * 0.16})` : 'rgba(28, 14, 16, 0.94)');
      cav.addColorStop(1, 'rgba(12, 8, 10, 0.98)');
      ctx.fillStyle = cav;
      ctx.fillRect(MOUTH_X - cornerW - 2, topY - 4, cornerW * 2 + 4, openH + 12);

      if (this.currentTeeth > 0.2 && openH > 2.0) {
        ctx.fillStyle = `rgba(242, 236, 228, ${0.84 * this.currentTeeth})`;
        ctx.beginPath();
        ctx.ellipse(MOUTH_X, topY + openH * 0.22, cornerW * 0.62, Math.min(4.0, openH * 0.34), 0, 0, Math.PI);
        ctx.fill();
      }
      ctx.restore();
    }

    drawFrame(now, isTalking, audioEnergy = 0) {
      const ctx = this.ctx;
      ctx.clearRect(0, 0, W, H);
      if (!this.loaded) return;

      const rate = isTalking ? 1.24 : (this.mood === 'listening' ? 1.08 : 1.0);
      this.breathLevel = lerp(this.breathLevel, sampleHumanBreath(now, rate), 0.24);

      if (now >= this.nextSaccadeAt) {
        this.saccadeX = (Math.random() - 0.5) * 0.36;
        this.saccadeY = (Math.random() - 0.5) * 0.22;
        this.nextSaccadeAt = now + (isTalking ? 1100 : 1800) + Math.random() * 1900;
      }

      let tGX = this.pointerGazeX * 0.72 + this.saccadeX;
      let tGY = this.pointerGazeY * 0.62 + this.saccadeY;
      if (this.mood === 'thinking') {
        tGX = 0.56 + this.saccadeX * 0.3;
        tGY = -0.50 + this.saccadeY * 0.24;
      } else if (isTalking) {
        tGX = this.pointerGazeX * 0.45 + this.saccadeX * 0.52;
        tGY = this.pointerGazeY * 0.45 + this.saccadeY * 0.42;
      }
      this.gazeX = lerp(this.gazeX, clamp(tGX, -1, 1), 0.14);
      this.gazeY = lerp(this.gazeY, clamp(tGY, -1, 1), 0.14);

      if (now >= this.nextBlinkAt) {
        this.blinkProgress = 1.0;
        if (!this.doubleBlinkQueued && Math.random() < 0.24) {
          this.doubleBlinkQueued = true;
          this.nextBlinkAt = now + 260;
        } else {
          this.doubleBlinkQueued = false;
          this.nextBlinkAt = now + 2400 + Math.random() * 2500;
        }
      }
      const blinkAmt = this.blinkProgress > 0.01 ? Math.sin(this.blinkProgress * Math.PI) : 0;
      this.blinkProgress = Math.max(0, this.blinkProgress - 0.18);

      const target = this._sampleTargetViseme(now, isTalking, audioEnergy);
      const smooth = isTalking ? 0.46 : 0.20;
      this.currentOpen = lerp(this.currentOpen, target.open, smooth);
      this.currentWidth = lerp(this.currentWidth, target.width, 0.36);
      this.currentRound = lerp(this.currentRound, target.round, 0.36);
      this.currentTeeth = lerp(this.currentTeeth, target.teeth, 0.36);
      this.currentSmile = lerp(this.currentSmile, target.smile ?? 0.26, 0.18);

      ctx.drawImage(this.img, 0, 0, W, H);
      this._drawEyes(ctx, now, isTalking, this.gazeX, this.gazeY, blinkAmt);
      this._drawNose(ctx, this.breathLevel, this.gazeX, this.gazeY);
      this._drawElasticLipsAndChin(ctx, isTalking);
    }
  }

  window.BhatLipSyncEngine = BhatLipSyncEngine;
})();

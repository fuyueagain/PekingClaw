(() => {
  const $ = (id) => document.getElementById(id);

  const STAGE_ORDER = ['stationary', 'lifting', 'scanning', 'locking', 'picking', 'returning'];

  const TRIGGER_TEXT = {
    stationary: 'START RANDOM PICK',
    lifting: 'LIFTING FROM PARK…',
    scanning: 'SCANNING TARGETS…',
    locking: 'LOCKING TARGET…',
    picking: 'EXECUTING PICK…',
    returning: 'RETURNING HOME…',
  };

  let latestState = null;
  let lastStage = 'stationary';
  let triggerPending = false;
  let streamAttachedUrl = null;
  let audioCtx = null;

  // Smoothly interpolated visual state for 60fps canvas + radar
  const smooth = {
    povX: 0,
    povY: 0.22,
    panDeg: 0,
    reachPct: 18,
    tapPulse: 0,
  };

  // ==================== Subtle Web Audio Cues ====================
  function unlockAudio() {
    const AudioCtor = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtor) return;
    if (!audioCtx) {
      try {
        audioCtx = new AudioCtor();
      } catch {
        return;
      }
    }
    if (audioCtx.state === 'suspended') {
      audioCtx.resume().catch(() => {});
    }
  }

  function playTone(notes) {
    if (!audioCtx || audioCtx.state !== 'running') return;
    notes.forEach(([hz, offset, dur], idx) => {
      const t0 = audioCtx.currentTime + offset;
      const osc = audioCtx.createOscillator();
      const gain = audioCtx.createGain();
      osc.type = idx % 2 === 0 ? 'triangle' : 'sine';
      osc.frequency.setValueAtTime(hz, t0);
      gain.gain.setValueAtTime(0.001, t0);
      gain.gain.exponentialRampToValueAtTime(0.065, t0 + 0.015);
      gain.gain.exponentialRampToValueAtTime(0.001, t0 + dur);
      osc.connect(gain).connect(audioCtx.destination);
      osc.start(t0);
      osc.stop(t0 + dur + 0.02);
    });
  }

  // ==================== Joint Row DOM Builder ====================
  let jointDomMap = null;

  function ensureJointRows(joints) {
    if (jointDomMap) return;
    const container = $('joint-list');
    container.innerHTML = '';
    jointDomMap = new Map();

    for (const j of joints) {
      const row = document.createElement('div');
      row.className = 'joint-row';
      row.innerHTML = `
        <div class="joint-top">
          <span class="joint-name">
            <span class="joint-id">J${j.id}</span>
            <span>${j.label}</span>
          </span>
          <span class="joint-nums">
            <span class="joint-deg" data-role="deg">+0.0°</span>
            <span class="joint-counts" data-role="cnt">${j.home_counts}</span>
          </span>
        </div>
        <div class="joint-track">
          <div class="joint-center-tick"></div>
          <div class="joint-fill" data-role="fill" style="left:50%;width:0%"></div>
        </div>
        <div class="joint-foot">
          <span data-role="vel">0.0 °/s</span>
          <span data-role="load">LOAD 0%</span>
        </div>
      `;
      container.appendChild(row);
      jointDomMap.set(j.id, {
        deg: row.querySelector('[data-role="deg"]'),
        cnt: row.querySelector('[data-role="cnt"]'),
        fill: row.querySelector('[data-role="fill"]'),
        vel: row.querySelector('[data-role="vel"]'),
        load: row.querySelector('[data-role="load"]'),
      });
    }
  }

  function formatSigned(num, decimals = 1) {
    const fixed = Math.abs(num).toFixed(decimals);
    return (num >= 0 ? '+' : '-') + fixed;
  }

  // ==================== Render UI From /state ====================
  function renderState(data) {
    latestState = data;
    const hw = data.hardware;
    const seq = data.sequence;
    const tel = data.telemetry;
    const ee = tel.end_effector;

    // Audio transitions
    if (seq.status !== lastStage) {
      if (seq.status === 'lifting') playTone([[392, 0, 0.11], [523.25, 0.08, 0.14]]);
      else if (seq.status === 'locking') playTone([[587.33, 0, 0.1]]);
      else if (seq.status === 'picking') playTone([[523.25, 0, 0.11], [659.25, 0.09, 0.14], [783.99, 0.18, 0.22]]);
      else if (seq.status === 'stationary' && lastStage === 'returning') playTone([[440, 0, 0.12]]);
      lastStage = seq.status;
    }

    // 1. Topbar link pills
    const armOnline = Boolean(hw.arm.connected);
    const camOnline = Boolean(hw.camera.connected);

    $('pill-arm').dataset.state = armOnline ? 'online' : 'offline';
    $('arm-link-text').textContent = armOnline ? 'LINKED' : (hw.arm.port_present ? 'STANDBY' : 'DISCONNECTED');

    $('pill-cam').dataset.state = camOnline ? 'online' : 'offline';
    $('cam-link-text').textContent = camOnline ? `LIVE · ${hw.camera.fps || 30} FPS` : 'NO SIGNAL';

    $('pill-seq').dataset.state = seq.active ? 'active' : 'idle';
    $('seq-pill-text').textContent = seq.label.toUpperCase();

    $('runs-pill-text').textContent = String(data.stats.total_runs).padStart(2, '0');

    // 2. Left Rail: 6-DOF Joints
    ensureJointRows(tel.joints);
    const sourceTag = $('telemetry-source-tag');
    sourceTag.dataset.mode = tel.source === 'live' ? 'live' : 'sim';
    sourceTag.textContent = tel.source === 'live' ? 'LIVE BUS' : 'SIMULATED';

    for (const j of tel.joints) {
      const refs = jointDomMap.get(j.id);
      if (!refs) continue;
      refs.deg.textContent = `${formatSigned(j.offset_deg)}°`;
      refs.cnt.textContent = String(j.counts);
      refs.vel.textContent = `${formatSigned(j.velocity_dps)} °/s`;
      refs.load.textContent = `LOAD ${Math.round(j.load_pct)}%`;

      const span = Math.max(1, (j.max_deg - j.min_deg) / 2);
      const norm = Math.max(-1, Math.min(1, j.offset_deg / span));
      const pct = Math.abs(norm) * 50;
      refs.fill.style.left = norm >= 0 ? '50%' : `${50 - pct}%`;
      refs.fill.style.width = `${pct}%`;
    }

    // Bus health
    $('bus-voltage').textContent = tel.bus.voltage_v != null ? `${tel.bus.voltage_v.toFixed(1)} V` : '--.- V';
    $('bus-temp').textContent = tel.bus.temp_c != null ? `${Math.round(tel.bus.temp_c)} °C` : '-- °C';
    $('bus-torque').textContent = tel.bus.torque_state;
    $('bus-baud').textContent = `${(tel.bus.baud / 1_000_000).toFixed(1)} Mbps`;
    $('arm-port-label').textContent = hw.arm.driver;

    const diag = $('arm-diag-note');
    diag.dataset.ok = String(armOnline);
    diag.textContent = hw.arm.reason;

    // 3. Centre-Stage POV Camera & Placeholder Banner
    const povFrame = $('pov-frame');
    povFrame.dataset.camera = camOnline ? 'online' : 'offline';
    povFrame.dataset.stage = seq.status;

    const videoEl = $('pov-video');
    if (camOnline && hw.camera.stream_url) {
      if (streamAttachedUrl !== hw.camera.stream_url) {
        videoEl.src = hw.camera.stream_url;
        streamAttachedUrl = hw.camera.stream_url;
      }
      videoEl.hidden = false;
    } else {
      if (streamAttachedUrl !== null) {
        videoEl.removeAttribute('src');
        streamAttachedUrl = null;
      }
      videoEl.hidden = true;
    }

    const banner = $('placeholder-banner');
    const bothConnected = armOnline && camOnline;
    banner.hidden = bothConnected;
    if (!bothConnected) {
      if (!armOnline && !camOnline) {
        $('placeholder-title').textContent = 'ROBOTIC ARM & POV CAMERA NOT DETECTED';
        $('placeholder-sub').textContent =
          'Temporary POV placeholder active. Press Spacebar to preview the full stationary → random left/right pick sequence.';
      } else if (!camOnline) {
        $('placeholder-title').textContent = 'POV CAMERA FEED NOT DETECTED';
        $('placeholder-sub').textContent =
          'Arm controller detected, but no camera stream is linked. Showing live kinematic POV overlay.';
      } else {
        $('placeholder-title').textContent = 'ARM CONTROLLER NOT LINKED';
        $('placeholder-sub').textContent =
          'Camera feed online. Arm controller disconnected — running simulated kinematics.';
      }
    }

    $('hud-cam-label').textContent = camOnline
      ? 'LIVE ARM POV FEED'
      : 'POV PLACEHOLDER · NO LINK';
    $('hud-res').textContent = camOnline ? (hw.camera.resolution || '1280×720') : '1280×720 SIM';
    $('hud-fps').textContent = camOnline ? `${(hw.camera.fps || 30).toFixed(1)} FPS` : '0.0 FPS';

    $('hud-pan').textContent = `${formatSigned(ee.pan_deg)}°`;
    $('hud-reach').textContent = `${Math.round(ee.reach_pct)}%`;
    $('hud-height').textContent = `${Math.round(ee.height_pct)}%`;
    $('hud-stage-label').textContent = seq.label.toUpperCase();
    $('hud-stage-detail').textContent = seq.headline;

    // Pick announcement overlay inside POV viewport during locking/picking
    const callout = $('pov-callout');
    if ((seq.status === 'picking' || seq.status === 'locking') && seq.target) {
      callout.hidden = false;
      $('pov-callout-text').textContent = `PLAYER'S ${seq.target.toUpperCase()} HAND`;
    } else {
      callout.hidden = true;
    }

    // 4. Single Button & Sequence Progress Strip
    const progressPct = seq.active ? Math.round(seq.progress * 100) : 0;
    $('sequence-progress-fill').style.width = `${progressPct}%`;

    const currentIdx = STAGE_ORDER.indexOf(seq.status);
    document.querySelectorAll('.seq-step').forEach((el) => {
      const idx = STAGE_ORDER.indexOf(el.dataset.s);
      el.dataset.current = String(idx === currentIdx);
      el.dataset.done = String(seq.active && idx > 0 && idx < currentIdx);
    });

    const btn = $('trigger-btn');
    btn.disabled = Boolean(seq.active || triggerPending);
    $('trigger-label').textContent = TRIGGER_TEXT[seq.status] || 'START RANDOM PICK';

    // 5. Right Rail: Decision Card & Belief Bar
    const decCard = $('decision-card');
    const activeChoice = seq.target || seq.last_choice;
    decCard.dataset.choice = activeChoice || 'none';

    if (seq.status === 'scanning' || seq.status === 'lifting') {
      $('decision-kicker').textContent = 'EVALUATING HANDS…';
      $('decision-main').textContent = 'SCANNING';
      $('decision-sub').textContent = 'Sweeping player right ↔ player left';
      $('confidence-readout').textContent = `CONF ${Math.round(seq.confidence * 100)}%`;
    } else if (activeChoice) {
      $('decision-kicker').textContent = seq.active ? 'LOCKED SELECTION' : 'LAST RANDOM PICK';
      $('decision-main').textContent = `PLAYER'S ${activeChoice.toUpperCase()}`;
      $('decision-sub').textContent = activeChoice === 'left'
        ? 'Located on camera RIGHT (+pan axis)'
        : 'Located on camera LEFT (-pan axis)';
      $('confidence-readout').textContent = `CONF ${Math.round(seq.confidence * 100)}%`;
    } else {
      $('decision-kicker').textContent = 'AWAITING TRIGGER';
      $('decision-main').textContent = 'STATIONARY';
      $('decision-sub').textContent = 'Press Spacebar to start random left/right pick';
      $('confidence-readout').textContent = 'CONF --%';
    }

    // belief_left: 0 = player right (bar left), 1 = player left (bar right)
    const markerPct = Math.max(6, Math.min(94, seq.belief_left * 100));
    $('belief-marker').style.left = `${markerPct}%`;

    // Radar zone highlight
    $('radar-zone-left').classList.toggle('is-locked', seq.target === 'left' && seq.active);
    $('radar-zone-right').classList.toggle('is-locked', seq.target === 'right' && seq.active);
    $('radar-pan-readout').textContent = `${formatSigned(ee.pan_deg)}°`;

    // Split bar & run log
    const leftCount = data.stats.left_picks;
    const rightCount = data.stats.right_picks;
    const total = leftCount + rightCount;
    $('split-readout').textContent = `R ${rightCount} · L ${leftCount}`;
    if (total > 0) {
      $('split-right').style.width = `${(rightCount / total) * 100}%`;
      $('split-left').style.width = `${(leftCount / total) * 100}%`;
    }

    const histEl = $('history-list');
    if (!data.history.length) {
      histEl.innerHTML = '<div class="history-empty">No sequences executed yet.</div>';
    } else {
      histEl.innerHTML = data.history
        .map(
          (item) => `
          <div class="history-item">
            <span class="history-id">#${String(item.run_id).padStart(2, '0')}</span>
            <span class="history-choice" data-side="${item.choice}">PLAYER ${item.choice.toUpperCase()}</span>
            <span class="history-meta">${item.duration_s.toFixed(1)}s · ${item.timestamp}</span>
          </div>`
        )
        .join('');
    }
  }

  // ==================== 60FPS POV Canvas & Radar Animation ====================
  const canvas = $('pov-canvas');
  const ctx = canvas.getContext('2d');

  function resizeCanvas() {
    const rect = canvas.getBoundingClientRect();
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.max(1, Math.round(rect.width * dpr));
    const h = Math.max(1, Math.round(rect.height * dpr));
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
  }

  function updateRadar() {
    const rad = (smooth.panDeg * Math.PI) / 180;
    const length = 26 + (smooth.reachPct / 100) * 76;
    const x2 = 120 + Math.sin(rad) * length;
    const y2 = 128 - Math.cos(rad) * length;

    const link = $('radar-arm-link');
    const tip = $('radar-tip');
    const ring = $('radar-tip-ring');

    link.setAttribute('x2', x2.toFixed(1));
    link.setAttribute('y2', y2.toFixed(1));
    tip.setAttribute('cx', x2.toFixed(1));
    tip.setAttribute('cy', y2.toFixed(1));
    ring.setAttribute('cx', x2.toFixed(1));
    ring.setAttribute('cy', y2.toFixed(1));
    ring.setAttribute('opacity', smooth.tapPulse > 0.05 ? String(Math.min(0.95, smooth.tapPulse)) : '0');
    ring.setAttribute('r', (9 + smooth.tapPulse * 10).toFixed(1));
  }

  function drawPovFrame(nowMs) {
    resizeCanvas();
    const w = canvas.width;
    const h = canvas.height;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);

    const data = latestState;
    const camOnline = Boolean(data?.hardware?.camera?.connected);
    const seq = data?.sequence;
    const ee = data?.telemetry?.end_effector;

    // Smooth interpolation toward latest backend kinematics
    if (ee) {
      smooth.povX += (ee.pov_x - smooth.povX) * 0.24;
      smooth.povY += (ee.pov_y - smooth.povY) * 0.24;
      smooth.panDeg += (ee.pan_deg - smooth.panDeg) * 0.24;
      smooth.reachPct += (ee.reach_pct - smooth.reachPct) * 0.24;
      const tapGoal = ee.tapping ? 1 : 0;
      smooth.tapPulse += (tapGoal - smooth.tapPulse) * 0.2;
    }

    updateRadar();

    // Update live HUD clock
    const now = new Date();
    $('hud-clock').textContent = now.toTimeString().slice(0, 8);

    ctx.clearRect(0, 0, w, h);

    // 1. Offline optical placeholder backdrop (skipped when real camera video is shown)
    if (!camOnline) {
      const bgGrad = ctx.createRadialGradient(w * 0.5, h * 0.52, w * 0.06, w * 0.5, h * 0.5, w * 0.72);
      bgGrad.addColorStop(0, '#101923');
      bgGrad.addColorStop(0.65, '#090e14');
      bgGrad.addColorStop(1, '#040608');
      ctx.fillStyle = bgGrad;
      ctx.fillRect(0, 0, w, h);

      // Subtle perspective tabletop grid
      ctx.save();
      ctx.strokeStyle = 'rgba(148, 163, 184, 0.075)';
      ctx.lineWidth = 1 * dpr;

      const horizonY = h * 0.38;
      // Horizontal depth lines
      for (let i = 0; i <= 7; i++) {
        const frac = i / 7;
        const y = horizonY + Math.pow(frac, 1.55) * (h - horizonY);
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(w, y);
        ctx.stroke();
      }
      // Radial perspective lines from horizon center
      for (let i = -6; i <= 6; i++) {
        ctx.beginPath();
        ctx.moveTo(w * 0.5 + i * w * 0.045, horizonY);
        ctx.lineTo(w * 0.5 + i * w * 0.16, h);
        ctx.stroke();
      }

      // Gentle optical sweep line when scanning
      if (seq?.status === 'scanning') {
        const sweepX = ((Math.sin(nowMs * 0.004) * 0.5 + 0.5) * 0.76 + 0.12) * w;
        const scanGrad = ctx.createLinearGradient(sweepX - 55 * dpr, 0, sweepX + 55 * dpr, 0);
        scanGrad.addColorStop(0, 'rgba(56, 189, 248, 0)');
        scanGrad.addColorStop(0.5, 'rgba(56, 189, 248, 0.14)');
        scanGrad.addColorStop(1, 'rgba(56, 189, 248, 0)');
        ctx.fillStyle = scanGrad;
        ctx.fillRect(sweepX - 55 * dpr, 0, 110 * dpr, h);
      }
      ctx.restore();
    }

    // 2. Corner optical framing brackets (always rendered on top of placeholder or live video)
    ctx.save();
    const pad = 20 * dpr;
    const br = 22 * dpr;
    ctx.strokeStyle = 'rgba(241, 245, 249, 0.24)';
    ctx.lineWidth = 1.6 * dpr;
    const corners = [
      [pad, pad, 1, 1],
      [w - pad, pad, -1, 1],
      [pad, h - pad, 1, -1],
      [w - pad, h - pad, -1, -1],
    ];
    for (const [cx, cy, dx, dy] of corners) {
      ctx.beginPath();
      ctx.moveTo(cx + dx * br, cy);
      ctx.lineTo(cx, cy);
      ctx.lineTo(cx, cy + dy * br);
      ctx.stroke();
    }
    ctx.restore();

    // 3. Player Hand Target Zones (Arm POV: Player RIGHT = image left, Player LEFT = image right)
    const zones = [
      { side: 'right', label: 'PLAYER RIGHT HAND', sub: 'CAMERA LEFT', cx: w * 0.22, cy: h * 0.58 },
      { side: 'left', label: 'PLAYER LEFT HAND', sub: 'CAMERA RIGHT', cx: w * 0.78, cy: h * 0.58 },
    ];

    const boxW = Math.min(w * 0.26, 210 * dpr);
    const boxH = Math.min(h * 0.34, 155 * dpr);

    for (const z of zones) {
      const isLocked = seq?.target === z.side && (seq.status === 'locking' || seq.status === 'picking');
      const isLast = !seq?.active && seq?.last_choice === z.side;

      const x0 = z.cx - boxW / 2;
      const y0 = z.cy - boxH / 2;

      ctx.save();
      ctx.fillStyle = isLocked
        ? 'rgba(245, 196, 81, 0.14)'
        : isLast
        ? 'rgba(245, 196, 81, 0.06)'
        : 'rgba(15, 23, 32, 0.28)';
      ctx.strokeStyle = isLocked
        ? 'rgba(245, 196, 81, 0.92)'
        : isLast
        ? 'rgba(245, 196, 81, 0.45)'
        : 'rgba(148, 163, 184, 0.26)';
      ctx.lineWidth = (isLocked ? 2.2 : 1.2) * dpr;
      ctx.setLineDash(isLocked ? [] : [6 * dpr, 5 * dpr]);
      ctx.beginPath();
      ctx.roundRect(x0, y0, boxW, boxH, 12 * dpr);
      ctx.fill();
      ctx.stroke();
      ctx.setLineDash([]);

      // Zone label
      ctx.font = `700 ${10.5 * dpr}px ui-monospace, Menlo, monospace`;
      ctx.textAlign = 'center';
      ctx.fillStyle = isLocked ? '#fde08d' : 'rgba(226, 232, 240, 0.76)';
      ctx.fillText(z.label, z.cx, y0 - 10 * dpr);

      ctx.font = `500 ${9 * dpr}px ui-monospace, Menlo, monospace`;
      ctx.fillStyle = 'rgba(148, 163, 184, 0.58)';
      ctx.fillText(z.sub, z.cx, y0 + boxH + 15 * dpr);

      // Subtle fist silhouette placeholder inside zone when camera offline
      if (!camOnline) {
        ctx.strokeStyle = isLocked ? 'rgba(253, 224, 141, 0.75)' : 'rgba(148, 163, 184, 0.24)';
        ctx.lineWidth = 1.6 * dpr;
        ctx.beginPath();
        ctx.arc(z.cx, z.cy, 22 * dpr, 0, Math.PI * 2);
        ctx.stroke();
        ctx.beginPath();
        ctx.moveTo(z.cx - 8 * dpr, z.cy);
        ctx.lineTo(z.cx + 8 * dpr, z.cy);
        ctx.moveTo(z.cx, z.cy - 8 * dpr);
        ctx.lineTo(z.cx, z.cy + 8 * dpr);
        ctx.stroke();
      }
      ctx.restore();
    }

    // 4. Live Robotic End-Effector Targeting Reticle (driven by backend kinematics)
    const rx = w * (0.5 + smooth.povX * 0.5);
    const ry = h * (0.54 + smooth.povY * 0.42);
    const active = Boolean(seq?.active);

    ctx.save();
    // Guide line from bottom-center (robotic arm shoulder base in POV) to end-effector reticle
    const armGrad = ctx.createLinearGradient(w * 0.5, h, rx, ry);
    armGrad.addColorStop(0, 'rgba(245, 196, 81, 0.08)');
    armGrad.addColorStop(1, active ? 'rgba(245, 196, 81, 0.65)' : 'rgba(56, 189, 248, 0.28)');
    ctx.strokeStyle = armGrad;
    ctx.lineWidth = (active ? 2.5 : 1.5) * dpr;
    ctx.setLineDash([5 * dpr, 5 * dpr]);
    ctx.beginPath();
    ctx.moveTo(w * 0.5, h - 46 * dpr);
    ctx.lineTo(rx, ry);
    ctx.stroke();
    ctx.setLineDash([]);

    // Tap pulse wave
    if (smooth.tapPulse > 0.04) {
      const pulseR = (26 + ((nowMs * 0.05) % 30)) * dpr;
      ctx.strokeStyle = `rgba(245, 196, 81, ${0.75 * smooth.tapPulse})`;
      ctx.lineWidth = 2.4 * dpr;
      ctx.beginPath();
      ctx.arc(rx, ry, pulseR, 0, Math.PI * 2);
      ctx.stroke();
    }

    // Outer reticle ring
    const ringRadius = (active ? 24 : 18) * dpr;
    ctx.strokeStyle = active ? '#f5c451' : '#38bdf8';
    ctx.lineWidth = 2 * dpr;
    ctx.beginPath();
    ctx.arc(rx, ry, ringRadius, 0, Math.PI * 2);
    ctx.stroke();

    // Crosshair ticks
    const tick = 8 * dpr;
    ctx.beginPath();
    ctx.moveTo(rx - ringRadius - tick, ry);
    ctx.lineTo(rx - ringRadius + 4 * dpr, ry);
    ctx.moveTo(rx + ringRadius - 4 * dpr, ry);
    ctx.lineTo(rx + ringRadius + tick, ry);
    ctx.moveTo(rx, ry - ringRadius - tick);
    ctx.lineTo(rx, ry - ringRadius + 4 * dpr);
    ctx.moveTo(rx, ry + ringRadius - 4 * dpr);
    ctx.lineTo(rx, ry + ringRadius + tick);
    ctx.stroke();

    // Center dot
    ctx.fillStyle = active ? '#fde08d' : '#38bdf8';
    ctx.beginPath();
    ctx.arc(rx, ry, 3.5 * dpr, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();

    requestAnimationFrame(drawPovFrame);
  }

  // ==================== ONE Interaction Trigger (Button + Spacebar) ====================
  async function invokePickSequence() {
    unlockAudio();
    if (triggerPending || latestState?.sequence?.active) return;

    triggerPending = true;
    $('trigger-btn').disabled = true;

    try {
      const resp = await fetch('/trigger', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: '{}',
      });
      const payload = await resp.json();
      if (!resp.ok) throw new Error(payload.error || 'Could not start sequence.');
      hideToast();
      renderState(payload);
    } catch (err) {
      showToast(err.message || 'Trigger request failed.');
    } finally {
      triggerPending = false;
      if (!latestState?.sequence?.active) {
        $('trigger-btn').disabled = false;
      }
    }
  }

  $('trigger-btn').addEventListener('click', () => {
    invokePickSequence();
  });

  document.addEventListener('keydown', (event) => {
    if (event.code !== 'Space' && event.key !== ' ') return;
    if (event.altKey || event.ctrlKey || event.metaKey) return;
    event.preventDefault();
    if (event.repeat) return;
    $('trigger-btn').classList.add('is-pressed');
    invokePickSequence();
  });

  document.addEventListener('keyup', (event) => {
    if (event.code === 'Space' || event.key === ' ') {
      $('trigger-btn').classList.remove('is-pressed');
    }
  });

  // ==================== Adaptive State Polling ====================
  function showToast(msg) {
    const el = $('server-toast');
    el.textContent = msg;
    el.hidden = false;
  }

  function hideToast() {
    $('server-toast').hidden = true;
  }

  async function poll() {
    let nextDelay = 350;
    try {
      const resp = await fetch('/state', { cache: 'no-store' });
      if (!resp.ok) throw new Error(`Server returned HTTP ${resp.status}`);
      const data = await resp.json();
      hideToast();
      renderState(data);
      nextDelay = data.sequence?.active ? 50 : 350;
    } catch {
      showToast('Telemetry server disconnected — reconnecting…');
      nextDelay = 800;
    }
    setTimeout(poll, nextDelay);
  }

  requestAnimationFrame(drawPovFrame);
  poll();
})();

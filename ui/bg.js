// Shared ambient background: slow PS-style light ribbons, drifting dust, breathing glows. ~30 fps, pausable.
const bg = (() => {
  const c = document.getElementById('bg'), x = c.getContext('2d');
  let W, H, paused = false, last = 0, t0 = performance.now(), style = 'ribbons', A = [122,162,247], V = [157,124,216];
  const dust = [];
  function size() {
    W = c.width = innerWidth; H = c.height = innerHeight;
    dust.length = 0;
    const n = Math.round(W * H / 26000);
    for (let i = 0; i < n; i++) dust.push({ x: Math.random() * W, y: Math.random() * H, r: Math.random() * 1.3 + .3,
      v: Math.random() * .12 + .03, p: Math.random() * 6.28, s: Math.random() * .8 + .4, big: Math.random() < .04 });
  }
  const ribbons = [
    { y: .64, amp: .12, len: 1.1, speed: .045, lines: 48, spread: 120, hue: A, a: .11 },
    { y: .72, amp: .09, len: 1.7, speed: -.03, lines: 36, spread: 150, hue: V, a: .08 },
    { y: .52, amp: .06, len: .7, speed: .02, lines: 24, spread: 70, hue: [125,207,255], a: .05 },
  ];
  function wave(r, u, t, k) {
    const ph = t * r.speed;
    return Math.sin(u * 6.28 * r.len + ph * 6.28 + k * .045) * .6 + Math.sin(u * 6.28 * r.len * .53 - ph * 4.1 + k * .02) * .4;
  }
  function frame(now) {
    if (paused) return;  // loop stops while hidden; pause(false) restarts it
    if (style === 'off') { x.fillStyle = '#07080c'; x.fillRect(0, 0, W, H); return; }  // plain: one frame, no loop
    requestAnimationFrame(frame);
    if (now - last < 33) return;
    last = now;
    const t = (now - t0) / 1000;
    x.globalCompositeOperation = 'source-over';
    x.fillStyle = '#07080c'; x.fillRect(0, 0, W, H);
    if (style !== 'stars') {
    const g1 = x.createRadialGradient(W * .15, H * .1, 0, W * .15, H * .1, W * .55);
    g1.addColorStop(0, `rgba(${V},${.10 + Math.sin(t * .15) * .025})`); g1.addColorStop(1, `rgba(${V},0)`);
    x.fillStyle = g1; x.fillRect(0, 0, W, H);
    const g2 = x.createRadialGradient(W * .88, H * .95, 0, W * .88, H * .95, W * .6);
    g2.addColorStop(0, `rgba(${A},${.13 + Math.cos(t * .12) * .03})`); g2.addColorStop(1, `rgba(${A},0)`);
    x.fillStyle = g2; x.fillRect(0, 0, W, H);
    }
    x.globalCompositeOperation = 'lighter'; x.lineWidth = 1;
    const step = Math.max(12, W / 160);
    if (style === 'ribbons') for (const r of ribbons) for (let k = 0; k < r.lines; k++) {
      const off = (k - r.lines / 2) / r.lines, fade = 1 - Math.abs(off) * 1.6;
      x.strokeStyle = `rgba(${r.hue},${r.a * Math.max(fade, .15)})`;
      x.beginPath();
      for (let px = -step; px <= W + step; px += step) {
        const u = px / W;
        const y = H * r.y + wave(r, u, t, k) * H * r.amp + off * r.spread * (1 + Math.sin(u * 3.14 + t * .1) * .8);
        px < 0 ? x.moveTo(px, y) : x.lineTo(px, y);
      }
      x.stroke();
    }
    for (const d of dust) {
      d.y -= d.v; d.x += Math.sin(t * .2 + d.p) * .05;
      if (d.y < -4) { d.y = H + 4; d.x = Math.random() * W; }
      const tw = .35 + .65 * (.5 + .5 * Math.sin(t * d.s + d.p));
      if (d.big) {
        const g = x.createRadialGradient(d.x, d.y, 0, d.x, d.y, 14);
        g.addColorStop(0, `rgba(170,195,255,${.10 * tw})`); g.addColorStop(1, 'rgba(170,195,255,0)');
        x.fillStyle = g; x.fillRect(d.x - 14, d.y - 14, 28, 28);
      } else { x.fillStyle = `rgba(200,215,255,${.45 * tw})`; x.beginPath(); x.arc(d.x, d.y, d.r, 0, 6.28); x.fill(); }
    }
  }
  addEventListener('resize', size); size(); requestAnimationFrame(frame);
  const look = (a, v, s) => { A.splice(0, 3, ...a); V.splice(0, 3, ...v); style = s; if (!paused) requestAnimationFrame(frame); };
  return { pause: v => { const was = paused; paused = v; if (was && !v) requestAnimationFrame(frame); }, look };
})();

// Quick menu > Look. Both pages call applyLook with the saved config values.
const LOOKS = { blue: ['#7aa2f7', '#9d7cd8'], violet: ['#b48ef0', '#7aa2f7'], teal: ['#5fd4c4', '#7aa2f7'],
                rose: ['#f28fad', '#9d7cd8'], amber: ['#f0b45a', '#f7768e'], green: ['#8fd18a', '#5fd4c4'] };
const BACKGROUNDS = { ribbons: 'Light ribbons', calm: 'Soft glow', stars: 'Stars', off: 'Plain' };
function applyLook(accent, background) {
  const [a, v] = LOOKS[accent] || LOOKS.blue, rgb = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
  document.documentElement.style.setProperty('--accent', a); document.documentElement.style.setProperty('--violet', v);
  bg.look(rgb(a), rgb(v), background in BACKGROUNDS ? background : 'ribbons');
}

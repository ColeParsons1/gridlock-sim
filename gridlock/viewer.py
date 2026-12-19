"""Self-contained ``viewer.html`` replay of a recorded simulation.

The page embeds a compact JSON payload (static network geometry plus one
record per frame: time, flat ``[x, y, speed, ...]`` vehicle triples,
per-link vehicle counts and a one-character-per-node signal phase string)
and draws it on a ``<canvas>`` with play/pause, speed, scrubbing and a
link-heat overlay (live density or run-average density).
"""

import json

from .metrics import jam_density, link_heat, summarize


def build_payload(sim):
    net = sim.network
    width, height = net.world_extent()
    links = []
    for link in net.links:
        (x1, y1), (x2, y2) = net.link_geometry(link.lid)
        links.append([round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1),
                      1 if link.axis == "ns" else 0])
    return {
        "width": width,
        "height": height,
        "cols": net.cols,
        "rows": net.rows,
        "nodes": [[n.x, n.y] for n in net.nodes],
        "links": links,
        "linkLength": net.block,
        "jam": round(jam_density(sim.params), 2),
        "v0": sim.params.v0,
        "interval": sim.record_interval,
        "frames": [[t, pos, counts, phases]
                   for (t, pos, counts, phases) in sim.frames],
        "avgHeat": [round(h["heat"], 3) for h in link_heat(sim)],
        "avgDensity": [round(h["density"], 1) for h in link_heat(sim)],
        "linkEnds": [[l.from_node.i, l.from_node.j, l.to_node.i, l.to_node.j]
                     for l in net.links],
        "summary": summarize(sim),
    }


PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>gridlock-sim replay</title>
<style>
  :root { --bg:#12151c; --panel:#1b2029; --fg:#d9dee7; --dim:#8892a3; --acc:#5fb3ff; }
  * { box-sizing: border-box; }
  body { margin:0; background:var(--bg); color:var(--fg);
         font:14px/1.4 -apple-system, "Segoe UI", Helvetica, Arial, sans-serif; }
  header { padding:12px 18px; border-bottom:1px solid #2a3140; }
  header h1 { margin:0; font-size:18px; font-weight:600; }
  header p { margin:2px 0 0; color:var(--dim); font-size:12px; }
  main { display:flex; gap:16px; padding:16px; flex-wrap:wrap; }
  #stage { background:#0c0f14; border-radius:8px; }
  aside { flex:1; min-width:260px; max-width:360px; }
  .card { background:var(--panel); border-radius:8px; padding:12px 14px; margin-bottom:12px; }
  .card h2 { margin:0 0 8px; font-size:13px; text-transform:uppercase; letter-spacing:.06em; color:var(--dim); }
  .controls { display:flex; gap:8px; align-items:center; flex-wrap:wrap; }
  button, select { background:#2a3243; color:var(--fg); border:1px solid #39435a;
                   border-radius:6px; padding:5px 10px; font:inherit; cursor:pointer; }
  button:hover { border-color:var(--acc); }
  input[type=range] { width:100%; }
  table { width:100%; border-collapse:collapse; font-size:13px; }
  td { padding:2px 0; } td:last-child { text-align:right; font-variant-numeric:tabular-nums; }
  .legend div { display:flex; align-items:center; gap:8px; margin:4px 0; font-size:13px; }
  .sw { width:22px; height:10px; border-radius:3px; display:inline-block; }
  .grad { width:120px; height:10px; border-radius:3px; display:inline-block; }
  #clock { font-variant-numeric:tabular-nums; color:var(--acc); }
</style>
</head>
<body>
<header>
  <h1>gridlock-sim &middot; signalized grid replay</h1>
  <p id="subtitle"></p>
</header>
<main>
  <canvas id="stage" width="720" height="720"></canvas>
  <aside>
    <div class="card">
      <h2>Playback</h2>
      <div class="controls">
        <button id="play">Pause</button>
        <button id="back" title="previous frame (left arrow)">&larr;</button>
        <button id="step" title="next frame (right arrow)">Step</button>
        <label>Speed <select id="speed">
          <option value="1">1x</option><option value="2">2x</option>
          <option value="4" selected>4x</option><option value="8">8x</option>
          <option value="16">16x</option></select></label>
        <label>Heat <select id="heat">
          <option value="live" selected>live density</option>
          <option value="avg">run average</option>
          <option value="off">off</option></select></label>
      </div>
      <p style="margin:10px 0 4px">t = <span id="clock">0</span> s &middot;
         <span id="vcount">0</span> vehicles</p>
      <input id="scrub" type="range" min="0" value="0">
      <p style="margin:6px 0 0;color:var(--dim);font-size:12px">Keys: space play/pause,
         &larr;/&rarr; step, Shift+&larr;/&rarr; jump 10 frames, +/&minus; speed, Home/End</p>
    </div>
    <div class="card">
      <h2>Street under cursor</h2>
      <p id="inspect" style="margin:0;color:var(--dim)">Hover a street to inspect it.</p>
    </div>
    <div class="card">
      <h2>Run summary</h2>
      <table id="summary"></table>
    </div>
    <div class="card legend">
      <h2>Legend</h2>
      <div><span class="grad" style="background:linear-gradient(90deg,#ff4d4d,#ffd24d,#4dff88)"></span> vehicle speed (stopped &rarr; free flow)</div>
      <div><span class="grad" style="background:linear-gradient(90deg,#2b3242,#ffb000,#ff2a2a)"></span> link density (empty &rarr; jam)</div>
      <div><span class="sw" style="background:#3ddc84"></span> green for that approach axis</div>
      <div><span class="sw" style="background:#ffcc33"></span> yellow</div>
      <div><span class="sw" style="background:#ff4444"></span> red</div>
      <div style="color:var(--dim)">Traffic drives on the right; each street carries one lane per direction.</div>
    </div>
  </aside>
</main>
<script>
const DATA = __DATA__;
const cv = document.getElementById('stage');
const ctx = cv.getContext('2d');
const pad = 20;
const scale = Math.min((cv.width - 2*pad) / DATA.width, (cv.height - 2*pad) / DATA.height);
const X = x => pad + x * scale, Y = y => pad + y * scale;
let frame = 0, playing = true, acc = 0, last = performance.now(), hover = -1;
// nearest directed link (drawn 3 m to its right-hand side) to a canvas point
function linkAt(px, py) {
  let best = -1, bestD = 8;
  DATA.links.forEach((L, i) => {
    const [x1, y1, x2, y2] = L;
    const len = Math.hypot(x2-x1, y2-y1), ux = (x2-x1)/len, uy = (y2-y1)/len;
    const ax = X(x1 - uy*3), ay = Y(y1 + ux*3), bx = X(x2 - uy*3), by = Y(y2 + ux*3);
    const dx = bx - ax, dy = by - ay;
    const t = Math.max(0, Math.min(1, ((px-ax)*dx + (py-ay)*dy) / (dx*dx + dy*dy)));
    const d = Math.hypot(px - (ax + t*dx), py - (ay + t*dy));
    if (d < bestD) { bestD = d; best = i; }
  });
  return best;
}
const scrub = document.getElementById('scrub');
scrub.max = DATA.frames.length - 1;

const S = DATA.summary;
document.getElementById('subtitle').textContent =
  DATA.cols + 'x' + DATA.rows + ' grid, ' + Math.round(S.sim_seconds/60) + ' simulated minutes, ' +
  DATA.frames.length + ' frames every ' + DATA.interval + ' s';
const rows = [
  ['Vehicles spawned', S.spawned], ['Trips completed', S.completed],
  ['Throughput', S.throughput_vph + ' veh/h'], ['Mean trip time', S.mean_trip_s + ' s'],
  ['p95 trip time', S.p95_trip_s + ' s'], ['Mean delay', S.mean_delay_s + ' s'],
  ['Mean entry wait', S.mean_entry_wait_s + ' s'],
  ['Peak vehicles in network', S.active_peak], ['Peak entry queue', S.queued_peak]];
if (S.gridlock_at_s !== null && S.gridlock_at_s !== undefined)
  rows.push(['Gridlock from', 't = ' + S.gridlock_at_s + ' s (' + S.longest_standstill_s + ' s frozen)']);
document.getElementById('summary').innerHTML =
  rows.map(r => '<tr><td>' + r[0] + '</td><td>' + r[1] + '</td></tr>').join('');

function lerp(a, b, t) { return a + (b - a) * t; }
function mix(c1, c2, t) {
  return 'rgb(' + [0,1,2].map(i => Math.round(lerp(c1[i], c2[i], t))).join(',') + ')';
}
function heatColor(h) {
  h = Math.max(0, Math.min(1, h));
  return h < 0.5 ? mix([43,50,66], [255,176,0], h*2) : mix([255,176,0], [255,42,42], (h-0.5)*2);
}
function speedColor(v) {
  const t = Math.max(0, Math.min(1, v / DATA.v0));
  return t < 0.5 ? mix([255,77,77], [255,210,77], t*2) : mix([255,210,77], [77,255,136], (t-0.5)*2);
}
const PH = { G:['g','r'], Y:['y','r'], g:['r','g'], y:['r','y'] }; // [ns, ew]
const PC = { g:'#3ddc84', y:'#ffcc33', r:'#ff4444' };

function draw() {
  const f = DATA.frames[frame];
  const [t, pos, counts, phases] = f;
  ctx.fillStyle = '#0c0f14'; ctx.fillRect(0, 0, cv.width, cv.height);
  const mode = document.getElementById('heat').value;
  const jamPerLink = DATA.jam * DATA.linkLength / 1000;
  // streets: one stroke per directed link, offset to its right-hand side
  DATA.links.forEach((L, i) => {
    const [x1, y1, x2, y2] = L;
    const len = Math.hypot(x2-x1, y2-y1), ux = (x2-x1)/len, uy = (y2-y1)/len;
    const ox = -uy * 3, oy = ux * 3;
    let h = 0;
    if (mode === 'live') h = counts[i] / jamPerLink;
    else if (mode === 'avg') h = DATA.avgHeat[i];
    ctx.strokeStyle = i === hover ? '#5fb3ff' : (mode === 'off' ? '#2b3242' : heatColor(h));
    ctx.lineWidth = Math.max(3, 5.5 * scale) * (i === hover ? 1.6 : 1);
    ctx.beginPath(); ctx.moveTo(X(x1+ox), Y(y1+oy)); ctx.lineTo(X(x2+ox), Y(y2+oy)); ctx.stroke();
  });
  // intersections + signal heads (N/S bars above/below, E/W bars left/right)
  DATA.nodes.forEach((n, i) => {
    const cx = X(n[0]), cy = Y(n[1]), r = 7;
    ctx.fillStyle = '#1e2430'; ctx.fillRect(cx - r, cy - r, 2*r, 2*r);
    const [ns, ew] = PH[phases[i]];
    ctx.fillStyle = PC[ns]; ctx.fillRect(cx - 3, cy - r - 3, 6, 3); ctx.fillRect(cx - 3, cy + r, 6, 3);
    ctx.fillStyle = PC[ew]; ctx.fillRect(cx - r - 3, cy - 3, 3, 6); ctx.fillRect(cx + r, cy - 3, 3, 6);
  });
  // vehicles
  const rad = Math.max(1.8, 2.6 * scale);
  for (let k = 0; k < pos.length; k += 3) {
    ctx.fillStyle = speedColor(pos[k+2]);
    ctx.beginPath(); ctx.arc(X(pos[k]), Y(pos[k+1]), rad, 0, 2*Math.PI); ctx.fill();
  }
  if (hover >= 0) {
    const e = DATA.linkEnds[hover];
    document.getElementById('inspect').innerHTML =
      'link ' + hover + ' &middot; (' + e[0] + ',' + e[1] + ') &rarr; (' + e[2] + ',' + e[3] + ')<br>' +
      counts[hover] + ' vehicles now (' + (counts[hover] / (DATA.linkLength / 1000)).toFixed(1) +
      ' veh/km)<br>run average ' + DATA.avgDensity[hover] + ' veh/km, heat ' + DATA.avgHeat[hover];
  }
  document.getElementById('clock').textContent = t.toFixed(0);
  document.getElementById('vcount').textContent = pos.length / 3;
  scrub.value = frame;
}

function tick(now) {
  const dt = (now - last) / 1000; last = now;
  if (playing) {
    acc += dt * Number(document.getElementById('speed').value);
    while (acc >= DATA.interval) {
      acc -= DATA.interval;
      frame = (frame + 1) % DATA.frames.length;
    }
  }
  draw();
  requestAnimationFrame(tick);
}
const playBtn = document.getElementById('play');
playBtn.onclick = () => { playing = !playing; playBtn.textContent = playing ? 'Pause' : 'Play'; };
document.getElementById('step').onclick = () => {
  playing = false; playBtn.textContent = 'Play'; frame = (frame + 1) % DATA.frames.length; };
scrub.oninput = () => { frame = Number(scrub.value); };
const N = DATA.frames.length;
function pause() { playing = false; playBtn.textContent = 'Play'; }
function go(k) { pause(); frame = ((frame + k) % N + N) % N; }
document.getElementById('back').onclick = () => go(-1);
const speedSel = document.getElementById('speed');
function bumpSpeed(dir) {
  const i = speedSel.selectedIndex + dir;
  if (i >= 0 && i < speedSel.options.length) speedSel.selectedIndex = i;
}
document.addEventListener('keydown', e => {
  if (e.target.tagName === 'SELECT' || e.target.tagName === 'INPUT' && e.target.type !== 'range') return;
  const big = e.shiftKey ? 10 : 1;
  if (e.key === ' ') { playBtn.onclick(); }
  else if (e.key === 'ArrowRight') { go(big); }
  else if (e.key === 'ArrowLeft') { go(-big); }
  else if (e.key === '+' || e.key === '=') { bumpSpeed(1); }
  else if (e.key === '-' || e.key === '_') { bumpSpeed(-1); }
  else if (e.key === 'Home') { pause(); frame = 0; }
  else if (e.key === 'End') { pause(); frame = N - 1; }
  else return;
  e.preventDefault();
});
cv.addEventListener('mousemove', ev => {
  const r = cv.getBoundingClientRect();
  hover = linkAt((ev.clientX - r.left) * cv.width / r.width,
                 (ev.clientY - r.top) * cv.height / r.height);
  if (hover < 0) document.getElementById('inspect').textContent = 'Hover a street to inspect it.';
});
cv.addEventListener('mouseleave', () => {
  hover = -1; document.getElementById('inspect').textContent = 'Hover a street to inspect it.';
});
requestAnimationFrame(tick);
</script>
</body>
</html>
"""


def render_html(sim):
    payload = json.dumps(build_payload(sim), separators=(",", ":"))
    return PAGE.replace("__DATA__", payload)


def write_viewer(sim, path):
    html = render_html(sim)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(html)
    return len(html.encode("utf-8"))

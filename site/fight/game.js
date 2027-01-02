/* BAKSI Fight: файтинг в мини-аппе. Бойцы: Fantasy Martial Characters 3 (LuizMelo, CC0).
   Режимы: карьера (5 ботов по нарастающей), быстрый бой, бой с другом (хозяин считает бой, второй шлёт нажатия). */
(function () {
'use strict';
var tg = window.Telegram && Telegram.WebApp;
if (tg) { tg.ready(); tg.expand(); try { tg.disableVerticalSwipes && tg.disableVerticalSwipes(); } catch (e) {} }
var INIT = (tg && tg.initData) || '';
function $(id) { return document.getElementById(id); }
function show(id) { document.querySelectorAll('.scr').forEach(function (s) { s.classList.toggle('on', s.id === id); }); }
function haptic(k) { try { if (tg && tg.HapticFeedback) tg.HapticFeedback.impactOccurred(k || 'light'); } catch (e) {} }
function store(k, v) { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { return null; } }

// ---------- бойцы ----------
var META = [
  {frames: {idle: 4, run: 8, jump: 2, fall: 2, a1: 4, a2: 4, hit: 4, flash: 4, death: 4}, cx: 50, feet: 65},
  {frames: {idle: 4, run: 8, jump: 2, fall: 2, a1: 4, a2: 4, hit: 4, flash: 4, death: 4}, cx: 54, feet: 65},
  {frames: {idle: 4, run: 8, jump: 2, fall: 2, a1: 4, a2: 4, hit: 4, flash: 4, death: 4}, cx: 58, feet: 64},
  {frames: {idle: 4, run: 8, jump: 2, fall: 2, a1: 4, a2: 4, hit: 4, flash: 4, death: 4}, cx: 50, feet: 63},
  {frames: {idle: 4, run: 8, jump: 2, fall: 2, a1: 4, a2: 4, hit: 4, flash: 4, death: 4}, cx: 42, feet: 68},
  {frames: {idle: 4, run: 8, jump: 2, fall: 2, a1: 4, a2: 4, hit: 4, flash: 4, death: 4}, cx: 54, feet: 74}];
var CH = [
  {name: 'Странник', sub: 'ровный во всём', spd: 1.0, pow: 1.0, hp: 100, reach: 41},
  {name: 'Тень', sub: 'быстрый, хрупкий', spd: 1.25, pow: .85, hp: 88, reach: 32},
  {name: 'Ронин', sub: 'длинный клинок', spd: .95, pow: 1.1, hp: 96, reach: 35},
  {name: 'Голем', sub: 'медленный танк', spd: .78, pow: 1.2, hp: 124, reach: 41},
  {name: 'Призрак', sub: 'дальний удар', spd: 1.05, pow: .95, hp: 94, reach: 52},
  {name: 'Демон', sub: 'бьёт больнее всех', spd: .85, pow: 1.3, hp: 110, reach: 45}];
var IMG = [];
function loadChars(done) {
  var left = 0;
  META.forEach(function (m, i) {
    IMG[i] = {};
    Object.keys(m.frames).forEach(function (k) {
      left++; var im = new Image(); im.onload = im.onerror = function () { if (--left === 0) done(); };
      im.src = 'chars/c' + (i + 1) + '/' + k + '.png'; IMG[i][k] = im;
    });
  });
}
var FS = 400, UP = 4;   // кадры сглажены Scale2x дважды: 100 → 400 точек, края без ступенек
function drawSprite(ctx, c, anim, frame, x, y, face, scale, alpha, squash) {
  var im = IMG[c][anim]; if (!im || !im.complete) return;
  var m = META[c]; frame = Math.max(0, Math.min(m.frames[anim] - 1, frame));
  ctx.save(); ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = 'high'; ctx.globalAlpha = alpha == null ? 1 : alpha;
  ctx.translate(x, y); ctx.scale(face * scale / UP, scale / UP * (squash || 1));
  ctx.drawImage(im, frame * FS, 0, FS, FS, -m.cx * UP, -m.feet * UP, FS, FS);
  ctx.restore();
}
function miniCanvas(c, size) {   // анимированная иконка бойца для меню
  var cv = document.createElement('canvas'); cv.width = size; cv.height = size;
  var ctx = cv.getContext('2d'), f = 0;
  (function tick() { if (!cv.isConnected && f > 2) return; ctx.clearRect(0, 0, size, size);
    drawSprite(ctx, c, 'idle', f % 4, size / 2, size * .92, 1, size / 44); f++; setTimeout(tick, 140); })();
  return cv;
}

// ---------- звук ----------
var AC = null, sfxOn = store('fx_snd') !== '0', musOn = store('fx_mus') !== '0', musTimer = null, musStep = 0, musNext = 0;
function ac() { if (!AC) { try { AC = new (window.AudioContext || window.webkitAudioContext)(); } catch (e) {} } if (AC && AC.state === 'suspended') AC.resume(); return AC; }
function noise(dur) { var a = ac(), b = a.createBuffer(1, a.sampleRate * dur, a.sampleRate), d = b.getChannelData(0);
  for (var i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1; var s = a.createBufferSource(); s.buffer = b; return s; }
function env(node, t, peak, dur) { var g = ac().createGain(); g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(peak, t + .005);
  g.gain.exponentialRampToValueAtTime(0.0001, t + dur); node.connect(g); return g; }
function sfx(kind) {
  if (!sfxOn || !ac()) return; var a = AC, t = a.currentTime, out = a.destination;
  if (kind === 'whoosh') { var n = noise(.18), f = a.createBiquadFilter(); f.type = 'bandpass'; f.Q.value = 1.2;
    f.frequency.setValueAtTime(600, t); f.frequency.exponentialRampToValueAtTime(2400, t + .15); n.connect(f); env(f, t, .12, .17).connect(out); n.start(t); return; }
  if (kind === 'hit' || kind === 'heavy' || kind === 'super') {
    var big = kind !== 'hit', o = a.createOscillator(); o.type = 'sine'; o.frequency.setValueAtTime(big ? 140 : 190, t); o.frequency.exponentialRampToValueAtTime(45, t + .16);
    env(o, t, big ? .55 : .4, big ? .26 : .16).connect(out); o.start(t); o.stop(t + .3);
    var n2 = noise(.12), lp = a.createBiquadFilter(); lp.type = 'lowpass'; lp.frequency.value = big ? 1400 : 2600; n2.connect(lp); env(lp, t, big ? .5 : .35, .1).connect(out); n2.start(t);
    if (kind === 'super') { var o2 = a.createOscillator(); o2.type = 'sawtooth'; o2.frequency.setValueAtTime(880, t); o2.frequency.exponentialRampToValueAtTime(110, t + .5); env(o2, t, .15, .5).connect(out); o2.start(t); o2.stop(t + .55); }
    return; }
  if (kind === 'block') { var o3 = a.createOscillator(); o3.type = 'square'; o3.frequency.value = 1900; env(o3, t, .08, .07).connect(out); o3.start(t); o3.stop(t + .08);
    var n3 = noise(.05), hp = a.createBiquadFilter(); hp.type = 'highpass'; hp.frequency.value = 3000; n3.connect(hp); env(hp, t, .2, .05).connect(out); n3.start(t); return; }
  if (kind === 'ko') { var o4 = a.createOscillator(); o4.type = 'triangle'; o4.frequency.setValueAtTime(220, t); o4.frequency.exponentialRampToValueAtTime(40, t + 1.1); env(o4, t, .5, 1.1).connect(out); o4.start(t); o4.stop(t + 1.2); return; }
  if (kind === 'bell') { [523, 659, 784].forEach(function (fq, i) { var o5 = a.createOscillator(); o5.type = 'triangle'; o5.frequency.value = fq; env(o5, t + i * .1, .18, .4).connect(out); o5.start(t + i * .1); o5.stop(t + i * .1 + .45); }); return; }
  if (kind === 'click') { var o6 = a.createOscillator(); o6.type = 'square'; o6.frequency.value = 900; env(o6, t, .05, .04).connect(out); o6.start(t); o6.stop(t + .05); }
}
var BASS = [45, 45, 48, 45, 43, 43, 40, 43], LEAD = [69, 72, 76, 72, 74, 71, 67, 71];
function mtof(m) { return 440 * Math.pow(2, (m - 69) / 12); }
function musicTick() {   // 104 удара в минуту, восьмые: бочка, тарелки, бас, мелодия
  var a = AC; if (!a) return; var spb = 60 / 104 / 2;
  while (musNext < a.currentTime + .12) {
    var t = musNext, st = musStep % 16, out = a.destination;
    if (st % 4 === 0) { var k = a.createOscillator(); k.frequency.setValueAtTime(120, t); k.frequency.exponentialRampToValueAtTime(40, t + .12); env(k, t, .35, .14).connect(out); k.start(t); k.stop(t + .15); }
    if (st % 2 === 1) { var h = noise(.03), hf = a.createBiquadFilter(); hf.type = 'highpass'; hf.frequency.value = 7000; h.connect(hf); env(hf, t, .05, .03).connect(out); h.start(t); }
    if (st % 8 === 4) { var s = noise(.12), sf = a.createBiquadFilter(); sf.type = 'bandpass'; sf.frequency.value = 1800; s.connect(sf); env(sf, t, .12, .12).connect(out); s.start(t); }
    var b = a.createOscillator(); b.type = 'sawtooth'; b.frequency.value = mtof(BASS[Math.floor(st / 2)] - 12 + (Math.floor(musStep / 16) % 2 ? 0 : 0));
    var bl = a.createBiquadFilter(); bl.type = 'lowpass'; bl.frequency.value = 500; b.connect(bl); env(bl, t, .08, spb * .9).connect(out); b.start(t); b.stop(t + spb);
    if (Math.floor(musStep / 16) % 2 === 1 && st % 2 === 0) { var l = a.createOscillator(); l.type = 'square'; l.frequency.value = mtof(LEAD[st / 2]); env(l, t, .025, spb * 1.6).connect(out); l.start(t); l.stop(t + spb * 1.7); }
    musStep++; musNext += spb;
  }
}
function music(on) {
  if (musTimer) { clearInterval(musTimer); musTimer = null; }
  if (!on || !musOn || !ac()) return; musNext = AC.currentTime + .05; musTimer = setInterval(musicTick, 40);
}
function syncToggles() { ['sndMenu', 'tSnd'].forEach(function (id) { $(id).textContent = (id === 'sndMenu' ? '' : '') + (sfxOn ? '🔊' : '🔇') + (id === 'sndMenu' ? ' Звук' : ''); });
  ['musMenu', 'tMus'].forEach(function (id) { $(id).textContent = (musOn ? '🎵' : '🚫') + (id === 'musMenu' ? ' Музыка' : ''); }); }
function toggleSnd() { sfxOn = !sfxOn; store('fx_snd', sfxOn ? '1' : '0'); syncToggles(); sfx('click'); }
function toggleMus() { musOn = !musOn; store('fx_mus', musOn ? '1' : '0'); syncToggles(); music(G && G.run); }

// ---------- бой ----------
var W = 400, H = 330, GROUND = 298, SPR = 3.1, G = null;   // H, GROUND и SPR пересчитывает resize()
var FD = {a1: .075, a2: .1, sup: .12};   // длительность кадра атаки
var DMG = {a1: 7, a2: 12, sup: 24};
var BODY = [20, 20, 22, 26, 22, 28];   // ширина тела бойца в точках исходного кадра
function reachOf(f) { return CH[f.c].reach * SPR * .9; }   // reach: докуда достаёт удар от центра, в точках кадра
function fighter(c, x, face, name) {
  var s = CH[c];
  return {c: c, name: name, x: x, y: 0, vx: 0, vy: 0, face: face, hp: s.hp, maxhp: s.hp, meter: 0, st: 'idle', t: 0,
          hitDone: false, combo: 0, lastHit: -9, inp: {}, prev: {}, flash: 0, wins: 0, ai: null};
}
function newMatch(opts) {   // opts: {c0,c1,n0,n1,mode:'bot'|'host'|'guest', lvl}
  G = {opts: opts, f: [fighter(opts.c0, 120, 1, opts.n0), fighter(opts.c1, 280, -1, opts.n1)], round: 1, timer: 60, phase: 'intro', pt: 0,
       shake: 0, sparks: [], events: [], run: true, last: performance.now(), acc: 0, snapT: 0, frame: 0, netF: null};
  G.f[1].ai = opts.mode === 'bot' ? aiState(opts.lvl || 1) : null;
  banner('РАУНД 1'); show('sFight'); resize(); music(true); hud(true);
  requestAnimationFrame(loop);
}
function resetRound() {
  G.f.forEach(function (f, i) { f.x = i ? 280 : 120; f.y = 0; f.vx = f.vy = 0; f.hp = f.maxhp; f.st = 'idle'; f.t = 0; f.combo = 0; f.face = i ? -1 : 1; });
  G.timer = 60; G.phase = 'intro'; G.pt = 0; banner('РАУНД ' + G.round);
}
function setSt(f, st) { f.st = st; f.t = 0; f.hitDone = false; }
function busy(f) { return f.st === 'a1' || f.st === 'a2' || f.st === 'sup' || f.st === 'hit' || f.st === 'dead' || f.st === 'win'; }
function event(e) { G.events.push(e); playEvent(e); }
function playEvent(e) {
  if (e[0] === 's') sfx(e[1]);
  if (e[0] === 'k') { G.sparks.push({x: e[1], y: e[2], t: 0, big: e[3]}); G.shake = e[3] ? 7 : 4; if (e[4]) haptic(e[3] ? 'heavy' : 'medium'); }
}
function step(dt) {
  var f0 = G.f[0], f1 = G.f[1];
  G.pt += dt;
  if (G.phase === 'intro') { if (G.pt > 1.1 && $('banner').textContent !== 'БОЙ!') { banner('БОЙ!'); event(['s', 'bell']); } if (G.pt > 1.7) { G.phase = 'fight'; G.pt = 0; banner(''); } }
  if (G.phase === 'fight') { G.timer -= dt; if (G.timer <= 0) { G.timer = 0; endRound(f0.hp === f1.hp ? -1 : (f0.hp > f1.hp ? 0 : 1)); } }
  if (G.f[1].ai && G.phase === 'fight') aiThink(G.f[1], G.f[0], dt);
  G.f.forEach(function (f, i) { update(f, G.f[1 - i], dt, i); });
  // не проходят друг сквозь друга
  // не проходят друг сквозь друга: расстояние по ширине тел, у стены толкаем того, кто не у стены
  var minD = (BODY[f0.c] + BODY[f1.c]) / 2 * SPR, dx = f1.x - f0.x;
  if (Math.abs(dx) < minD && Math.abs(f0.y - f1.y) < 50) { var push = (minD - Math.abs(dx)) / 2 * (dx >= 0 ? 1 : -1); f0.x -= push; f1.x += push; }
  var lo = 26, hi = W - 26;
  G.f.forEach(function (f) { f.x = Math.max(lo, Math.min(hi, f.x)); });
  dx = f1.x - f0.x;
  if (Math.abs(dx) < minD && Math.abs(f0.y - f1.y) < 50) {
    var side = dx >= 0 ? 1 : -1, a = f0, b = f1;
    if (a.x <= lo + 1 || a.x >= hi - 1) b.x = a.x + side * minD; else if (b.x <= lo + 1 || b.x >= hi - 1) a.x = b.x - side * minD;
  }
  G.sparks.forEach(function (s) { s.t += dt; }); G.sparks = G.sparks.filter(function (s) { return s.t < .35; });
  G.shake = Math.max(0, G.shake - dt * 30);
  if (G.phase === 'ko' && G.pt > 2.6) nextRound();
}
function update(f, o, dt, i) {
  var s = CH[f.c], inp = (G.phase === 'fight') ? f.inp : {}, pr = f.prev, grounded = f.y <= 0;
  f.t += dt; if (f.flash > 0) f.flash -= dt;
  if (f.st === 'dead' || f.st === 'win') { f.vx *= .9; f.x += f.vx * dt; gravity(f, dt); return; }
  if (f.st === 'hit') { f.vx *= .88; if (f.t > .32) setSt(f, 'idle'); }
  else if (f.st === 'a1' || f.st === 'a2' || f.st === 'sup') {
    var fd = FD[f.st], n = 4, idx = Math.floor(f.t / fd);
    if (f.st === 'sup') f.vx = f.face * 260 * Math.max(0, 1 - f.t / (fd * 3));
    else f.vx *= .8;
    if (idx === 2 && !f.hitDone) { f.hitDone = true; tryHit(f, o, f.st); }
    if (f.t >= fd * n) setSt(f, 'idle');
  } else {
    var blk = inp.blk && grounded;
    if (inp.sup && !pr.sup && f.meter >= 100 && grounded) { f.meter = 0; setSt(f, 'sup'); event(['s', 'whoosh']); event(['s', 'super']); }
    else if (inp.a1 && !pr.a1) { setSt(f, 'a1'); event(['s', 'whoosh']); }
    else if (inp.a2 && !pr.a2) { setSt(f, 'a2'); event(['s', 'whoosh']); }
    else if (blk) { if (f.st !== 'block') setSt(f, 'block'); f.vx = 0; }
    else if (inp.dn && grounded) { if (f.st !== 'crouch') setSt(f, 'crouch'); f.vx = 0; }
    else {
      var dir = (inp.r ? 1 : 0) - (inp.l ? 1 : 0);
      f.vx = dir * 150 * s.spd;
      if (inp.up && !pr.up && grounded) { f.vy = 430; event(['s', 'whoosh']); }
      var want = !grounded ? (f.vy > 0 ? 'jump' : 'fall') : (dir ? 'run' : 'idle');
      if (f.st !== want) setSt(f, want);
    }
    f.face = o.x >= f.x ? 1 : -1;
  }
  f.x += f.vx * dt; gravity(f, dt);
  f.prev = {a1: inp.a1, a2: inp.a2, up: inp.up, sup: inp.sup};
}
function gravity(f, dt) { f.vy -= 1300 * dt; f.y += f.vy * dt; if (f.y <= 0) { f.y = 0; f.vy = 0; } }
function tryHit(f, o, kind) {
  var s = CH[f.c], reach = reachOf(f) * (kind === 'a2' ? 1.08 : kind === 'sup' ? 1.2 : 1), dx = (o.x - f.x) * f.face;
  if (dx < -6 || dx > reach || Math.abs(o.y - f.y) > 46 || o.st === 'dead') return;
  if (o.st === 'crouch' && kind === 'a1') { event(['s', 'whoosh']); return; }   // присел: быстрый удар проходит выше
  var dmg = DMG[kind] * s.pow, blocked = o.st === 'block' && o.face === -f.face;
  var hx = (f.x + o.x) / 2 + f.face * 8, hy = GROUND - 54 - o.y;
  if (blocked) { dmg *= kind === 'sup' ? .5 : .18; o.vx = f.face * 110; event(['s', 'block']); event(['k', hx, hy, 0, 1]); }
  else {
    o.hp -= dmg; setSt(o, 'hit'); o.flash = .09; o.vx = f.face * (kind === 'a1' ? 130 : 230); if (kind !== 'a1') o.vy = 160;
    f.combo = (G.pt - f.lastHit < 1.1) ? f.combo + 1 : 1; f.lastHit = G.pt;
    event(['s', kind === 'a1' ? 'hit' : kind === 'a2' ? 'heavy' : 'super']); event(['k', hx, hy, kind !== 'a1' ? 1 : 0, 1]);
    if (f.combo >= 2) event(['c', G.f.indexOf(f), f.combo]);
  }
  f.meter = Math.min(100, f.meter + (blocked ? 5 : 14)); o.meter = Math.min(100, o.meter + (blocked ? 6 : 9));
  o.hp = Math.max(0, o.hp);
  if (o.hp <= 0) { setSt(o, 'dead'); o.vx = f.face * 180; endRound(G.f.indexOf(f)); }
}
function endRound(w) {
  if (G.phase !== 'fight') return;
  G.phase = 'ko'; G.pt = 0;
  if (w >= 0) { G.f[w].wins++; setSt(G.f[w], 'win'); if (G.f[1 - w].st !== 'dead') setSt(G.f[1 - w], 'dead'); }
  banner(w < 0 ? 'НИЧЬЯ' : (G.f[1 - w].hp <= 0 ? 'K.O.!' : 'ВРЕМЯ!')); event(['s', 'ko']);
}
function nextRound() {
  var a = G.f[0].wins, b = G.f[1].wins;
  if (a >= 2 || b >= 2 || G.round >= 5) return finish(a > b ? 0 : b > a ? 1 : -1);
  G.round++; resetRound();
}
function finish(w) { G.run = false; music(false); G.phase = 'done'; if (G.opts.onEnd) G.opts.onEnd(w); }

// ---------- бот ----------
function aiState(l) { return {lvl: l, t: 0, react: [.55, .42, .32, .24, .17, .12][l - 1] || .3, blk: [.08, .18, .3, .42, .55, .65][l - 1] || .3,
  aggr: [.35, .45, .55, .65, .75, .85][l - 1] || .5, hold: 0, plan: {}}; }
function aiThink(f, o, dt) {
  var a = f.ai; a.t -= dt; a.hold -= dt;
  if (a.hold <= 0) f.inp = {l: a.plan.l, r: a.plan.r};
  if (a.t > 0) return; a.t = a.react * (.7 + Math.random() * .6);
  var d = Math.abs(o.x - f.x), reach = reachOf(f), towards = o.x > f.x ? 'r' : 'l', away = towards === 'r' ? 'l' : 'r';
  var attacking = o.st === 'a1' || o.st === 'a2' || o.st === 'sup';
  a.plan = {};
  if (attacking && d < reach + 20 && Math.random() < a.blk) { f.inp = o.st === 'a1' && Math.random() < .4 ? {dn: true} : {blk: true}; a.hold = .35; return; }
  if (f.meter >= 100 && d < reach + 30 && Math.random() < .6) { f.inp = {sup: true}; a.hold = .1; return; }
  if (d <= reach - 4) {
    if (Math.random() < a.aggr) { f.inp = Math.random() < .65 ? {a1: true} : {a2: true}; a.hold = .08; }
    else if (Math.random() < .5) { a.plan[away] = true; f.inp = {}; f.inp[away] = true; a.hold = .25; }
    else if (Math.random() < .3) { f.inp = {up: true}; f.inp[towards] = true; a.hold = .1; }
    return;
  }
  a.plan[towards] = true; f.inp = {}; f.inp[towards] = true;
  if (a.lvl >= 3 && d > 90 && Math.random() < .12) { f.inp.up = true; a.hold = .1; }
}

// ---------- рисунок ----------
var cv = $('cv'), ctx = cv.getContext('2d'), SC = 1, DPR = Math.min(2, window.devicePixelRatio || 1);
var BG = null;
function resize() {   // арена почти две трети экрана, под ней кнопки
  var w = window.innerWidth, h = Math.max(Math.round(w * .8), Math.round(window.innerHeight * .62));
  $('arena').style.height = h + 'px'; cv.width = w * DPR; cv.height = h * DPR; SC = cv.width / W;
  H = W * h / w; GROUND = H - 34; SPR = 3; BG = null;   // размер бойца от ширины арены, а не от высоты
}
function background() {   // рисуем один раз: закат, луна, город, пол
  var c = document.createElement('canvas'); c.width = cv.width; c.height = cv.height; var g = c.getContext('2d');
  g.scale(SC, SC); var my = GROUND * .22;
  var sky = g.createLinearGradient(0, 0, 0, GROUND); sky.addColorStop(0, '#1b0f3a'); sky.addColorStop(.6, '#4a1a4f'); sky.addColorStop(1, '#ff7a45');
  g.fillStyle = sky; g.fillRect(0, 0, W, GROUND);
  var mg = g.createRadialGradient(320, my, 4, 320, my, 34); mg.addColorStop(0, '#fff7d6'); mg.addColorStop(.6, '#ffd166'); mg.addColorStop(1, 'rgba(255,183,3,0)');
  g.fillStyle = mg; g.beginPath(); g.arc(320, my, 34, 0, 7); g.fill();
  g.fillStyle = '#170b2acc'; var x = 0; var hs = [60, 90, 40, 110, 70, 130, 55, 95, 75, 120, 50, 85];
  for (var i = 0; x < W; i++) { var bw = 26 + (i * 13) % 20, bh = hs[i % hs.length]; g.fillRect(x, GROUND - 20 - bh, bw, bh + 20);
    g.fillStyle = '#ffd16655'; for (var yy = GROUND - bh; yy < GROUND - 24; yy += 12) for (var xx = x + 5; xx < x + bw - 5; xx += 9) if ((xx * yy) % 7 < 3) g.fillRect(xx, yy, 3, 4);
    g.fillStyle = '#170b2acc'; x += bw + 4; }
  var fl = g.createLinearGradient(0, GROUND, 0, H); fl.addColorStop(0, '#2a1633'); fl.addColorStop(1, '#0d0818'); g.fillStyle = fl; g.fillRect(0, GROUND, W, H - GROUND);
  g.fillStyle = '#ff9a5a66'; g.fillRect(0, GROUND, W, 1.5);
  BG = c;
}
function frameOf(f) {
  var m = META[f.c].frames, st = f.st;
  if (st === 'a1' || st === 'a2') return [st, Math.floor(f.t / FD[st])];
  if (st === 'sup') return ['a2', Math.floor(f.t / FD.sup)];
  if (st === 'hit') return ['hit', Math.floor(f.t / .08)];
  if (st === 'dead') return ['death', Math.min(m.death - 1, Math.floor(f.t / .14))];
  if (st === 'run') return ['run', Math.floor(f.t / .08) % m.run];
  if (st === 'jump' || st === 'fall') return [st, Math.floor(f.t / .12) % 2];
  if (st === 'win') return ['idle', Math.floor(f.t / .1) % 4];
  if (st === 'crouch') return ['idle', 0];
  return ['idle', Math.floor(f.t / .15) % 4];
}
function render() {
  if (!BG) background();
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  var sx = G.shake ? (Math.random() - .5) * G.shake * SC : 0, sy = G.shake ? (Math.random() - .5) * G.shake * SC : 0;
  ctx.drawImage(BG, sx, sy);
  ctx.setTransform(SC, 0, 0, SC, sx, sy);
  G.f.forEach(function (f) {   // тени
    ctx.fillStyle = 'rgba(0,0,0,.35)'; ctx.beginPath(); ctx.ellipse(f.x, GROUND + 2, 22 - Math.min(10, f.y / 12), 4, 0, 0, 7); ctx.fill(); });
  var meI = G.opts.mode === 'guest' ? 1 : 0;
  [1 - meI, meI].forEach(function (i) {   // свой боец рисуется поверх: всегда видно, что делаешь
    var f = G.f[i], fr = frameOf(f), y = GROUND - f.y;
    if (f.st === 'sup') { ctx.save(); ctx.globalAlpha = .35; drawSprite(ctx, f.c, 'a2', fr[1], f.x - f.face * 16, y, f.face, SPR); ctx.restore(); }
    drawSprite(ctx, f.c, fr[0], fr[1], f.x, y, f.face, SPR, 1, f.st === 'crouch' ? .68 : 1);
    if (f.flash > 0) drawSprite(ctx, f.c, 'flash', fr[1], f.x, y, f.face, SPR, .85);
    if (f.st === 'block') { ctx.strokeStyle = 'rgba(76,201,240,.85)'; ctx.lineWidth = 3; ctx.beginPath();
      if (f.face > 0) ctx.arc(f.x + 12, y - 54, 36, -1.1, 1.1); else ctx.arc(f.x - 12, y - 54, 36, Math.PI - 1.1, Math.PI + 1.1); ctx.stroke(); }
    if (f.meter >= 100 && f.st !== 'dead') { ctx.fillStyle = 'rgba(241,7,163,' + (.25 + .2 * Math.sin(G.pt * 10)) + ')'; ctx.beginPath(); ctx.ellipse(f.x, GROUND, 26, 6, 0, 0, 7); ctx.fill(); }
  });
  G.sparks.forEach(function (s) {
    var p = s.t / .35, r = (s.big ? 26 : 16) * (0.5 + p);
    var g = ctx.createRadialGradient(s.x, s.y, 0, s.x, s.y, r); g.addColorStop(0, 'rgba(255,255,255,' + (1 - p) + ')'); g.addColorStop(.4, 'rgba(255,209,102,' + (1 - p) + ')'); g.addColorStop(1, 'rgba(255,106,0,0)');
    ctx.fillStyle = g; ctx.beginPath(); ctx.arc(s.x, s.y, r, 0, 7); ctx.fill();
    ctx.strokeStyle = 'rgba(255,255,255,' + (1 - p) + ')'; ctx.lineWidth = 1.5;
    for (var k = 0; k < 6; k++) { var a = k * 1.05 + s.x; ctx.beginPath(); ctx.moveTo(s.x + Math.cos(a) * r * .5, s.y + Math.sin(a) * r * .5); ctx.lineTo(s.x + Math.cos(a) * r * 1.1, s.y + Math.sin(a) * r * 1.1); ctx.stroke(); }
  });
}
var lastCombo = [0, 0];
function hud(force) {
  G.f.forEach(function (f, i) {
    var w = Math.max(0, f.hp / f.maxhp * 100) + '%';
    $('h' + i).style.width = w; $('l' + i).style.width = w;
    $('h' + i).style.background = f.hp / f.maxhp > .5 ? 'linear-gradient(90deg,#5ef0a0,#c6ff6a)' : f.hp / f.maxhp > .25 ? 'linear-gradient(90deg,#ffd166,#ffb703)' : 'linear-gradient(90deg,#ff3b3b,#ff6a3d)';
    $('m' + i).style.width = f.meter + '%';
    if (force) { $('n' + i).textContent = f.name === CH[f.c].name ? f.name : f.name + ' · ' + CH[f.c].name; }
    $('d' + i).textContent = '🏅'.repeat(f.wins) + '⚪'.repeat(Math.max(0, 2 - f.wins));
  });
  $('tm').textContent = Math.ceil(G.timer);
  var me = G.opts.mode === 'guest' ? G.f[1] : G.f[0];
  $('bS').classList.toggle('rdy', me.meter >= 100);
}
function banner(t) { var b = $('banner'); b.textContent = t; b.style.transform = 'scale(1.25)'; setTimeout(function () { b.style.transform = 'scale(1)'; }, 120); }
function comboShow(i, n) { var c = $('c' + i); c.textContent = 'КОМБО x' + n + '!'; c.style.opacity = 1; clearTimeout(c._t); c._t = setTimeout(function () { c.style.opacity = 0; }, 900); }

// ---------- цикл ----------
var STEP = 1 / 60;
function loop(now) {
  if (!G || !G.run) return;
  var dt = Math.min(.1, (now - G.last) / 1000); G.last = now;
  if (G.opts.mode === 'guest') { guestFrame(dt); }
  else {
    readLocal(G.f[0]);
    G.acc += dt; while (G.acc >= STEP) { step(STEP); G.acc -= STEP; }
    G.events.forEach(function (e) { if (e[0] === 'c') comboShow(e[1], e[2]); });
    if (G.opts.mode === 'host') { G.snapT += dt; if (G.snapT > .05) { G.snapT = 0; net.send(snapshot()); G.events = []; } } else G.events = [];
  }
  render(); hud(); requestAnimationFrame(loop);
}

// ---------- управление ----------
var K = {}, TOUCH = {};
function readLocal(f) {
  f.inp = {l: K.l || TOUCH.l, r: K.r || TOUCH.r, up: K.up || TOUCH.up, dn: K.dn || TOUCH.dn, a1: K.a1 || TOUCH.a1, a2: K.a2 || TOUCH.a2, blk: K.blk || TOUCH.blk, sup: K.sup || TOUCH.sup};
  if (G.opts.mode === 'guest') return;
  var fl = f.face;   // зеркально не надо: джойстик всегда как на экране
}
var KEYS = {a: 'l', arrowleft: 'l', d: 'r', arrowright: 'r', w: 'up', arrowup: 'up', ' ': 'up', s: 'dn', arrowdown: 'dn', j: 'a1', k: 'a2', l: 'blk', i: 'sup'};
document.addEventListener('keydown', function (e) { var k = KEYS[e.key.toLowerCase()]; if (k) { K[k] = true; e.preventDefault(); } });
document.addEventListener('keyup', function (e) { var k = KEYS[e.key.toLowerCase()]; if (k) K[k] = false; });
function bindBtn(id, key) {
  var b = $(id);
  function on(e) { e.preventDefault(); TOUCH[key] = true; b.classList.add('dn'); haptic('light'); ac(); }
  function off(e) { e.preventDefault(); TOUCH[key] = false; b.classList.remove('dn'); }
  b.addEventListener('pointerdown', on); b.addEventListener('pointerup', off); b.addEventListener('pointercancel', off); b.addEventListener('pointerleave', off);
}
bindBtn('bA', 'a1'); bindBtn('bB', 'a2'); bindBtn('bG', 'blk'); bindBtn('bS', 'sup');
(function joystick() {
  var j = $('joy'), s = $('stick'), id = null, cx = 0, cy = 0;
  function set(dx, dy) { var d = Math.hypot(dx, dy), m = 44; if (d > m) { dx = dx / d * m; dy = dy / d * m; }
    s.style.transform = 'translate(' + dx + 'px,' + dy + 'px)'; TOUCH.l = dx < -14; TOUCH.r = dx > 14; TOUCH.up = dy < -26; TOUCH.dn = dy > 26 && Math.abs(dx) < 30; }
  j.addEventListener('pointerdown', function (e) { e.preventDefault(); id = e.pointerId; var r = j.getBoundingClientRect(); cx = r.left + r.width / 2; cy = r.top + r.height / 2;
    j.setPointerCapture(id); set(e.clientX - cx, e.clientY - cy); ac(); });
  j.addEventListener('pointermove', function (e) { if (e.pointerId === id) set(e.clientX - cx, e.clientY - cy); });
  function end(e) { if (e.pointerId !== id) return; id = null; set(0, 0); }
  j.addEventListener('pointerup', end); j.addEventListener('pointercancel', end);
})();
window.addEventListener('resize', function () { if (G && G.run) resize(); });

// ---------- бой с другом ----------
var net = {ws: null, role: null, send: function (o) { if (net.ws && net.ws.readyState === 1) net.ws.send(JSON.stringify(o)); }};
function snapshot() {
  return {t: 's', f: G.f.map(function (f) { return [Math.round(f.x), Math.round(f.y), f.face, f.st, +f.t.toFixed(3), +f.hp.toFixed(1), Math.round(f.meter), f.wins, f.flash > 0 ? 1 : 0]; }),
          g: [G.round, +G.timer.toFixed(1), G.phase, $('banner').textContent], e: G.events};
}
function wsUrl(q) { return (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/api/fight/ws?' + q + '&a=' + encodeURIComponent(INIT); }
function openWs(q, onMsg) {
  if (net.ws) try { net.ws.close(); } catch (e) {}
  var ws = new WebSocket(wsUrl(q)); net.ws = ws;
  ws.onmessage = function (m) { var d; try { d = JSON.parse(m.data); } catch (e) { return; } onMsg(d); };
  ws.onclose = function () { if (PRE) { clearInterval(preTimer); PRE = null; resultScreen('📡', 'Соперник вышел', 'Бой не начался', false); return; }
    if (G && G.run && G.opts.mode !== 'bot') { G.run = false; music(false); resultScreen('📡', 'Связь пропала', 'Соперник вышел или пропал интернет', false); } };
  return ws;
}
function hostRoom() {
  $('roomBox').style.display = 'block'; $('roomCode').textContent = '····'; $('roomNote').textContent = 'Создаю комнату…';
  openWs('role=host&char=' + (ME.char + 1), function (d) {
    if (d.t === 'code') { $('roomCode').textContent = d.code; $('roomNote').textContent = 'Ждём соперника… Он вводит этот код у себя'; }
    if (d.t === 'err') $('roomNote').textContent = d.why;
    if (d.t === 'join') { PRE = {c0: ME.char, c1: Math.max(0, Math.min(5, (+d.char || 1) - 1)), n0: ME.name, n1: d.name, r: [false, false], left: PREP}; prepHost(); }
    if (d.t === 'rdy' && PRE) { PRE.r[1] = true; }
    if (d.t === 'i' && G && G.opts.mode === 'host') G.f[1].inp = d.i;
    if (d.t === 'left' && G && G.run) { G.run = false; music(false); resultScreen('🏃', 'Соперник вышел', 'Победа засчитана тебе', true); }
  });
}
function joinRoom() {
  var code = $('codeIn').value.replace(/\D/g, ''); if (code.length !== 4) { $('lobNote').textContent = 'Введи 4 цифры'; return; }
  $('lobNote').textContent = 'Подключаюсь…';
  openWs('role=guest&code=' + code + '&char=' + (ME.char + 1), function (d) {
    if (d.t === 'err') $('lobNote').textContent = d.why;
    if (d.t === 'pre') { PRE = d.p; prepShow(1); }
    if (d.t === 'start') { PRE = null; newMatch({c0: d.c0, c1: d.c1, n0: d.n0, n1: d.n1, mode: 'guest'}); }
    if (d.t === 's' && G) G.netF = d;
    if (d.t === 'end' && G) { G.run = false; music(false); friendEnd(d.w, 1); }
    if (d.t === 'left' && G && G.run) { G.run = false; music(false); resultScreen('🏃', 'Соперник вышел', 'Бой прерван', false); }
  });
}
var guestSendT = 0, lastSent = '';
function guestFrame(dt) {
  var me = {}; readLocal(me); var s = JSON.stringify(me.inp); guestSendT += dt;
  if (s !== lastSent || guestSendT > .1) { net.send({t: 'i', i: me.inp}); lastSent = s; guestSendT = 0; }
  var d = G.netF; if (!d) return;
  d.f.forEach(function (a, i) { var f = G.f[i];
    f.x += (a[0] - f.x) * Math.min(1, dt * 18); f.y += (a[1] - f.y) * Math.min(1, dt * 18);
    f.face = a[2]; if (f.st !== a[3]) { f.st = a[3]; f.t = a[4]; } else f.t = Math.max(f.t + dt, a[4]);
    f.hp = a[5]; f.meter = a[6]; f.wins = a[7]; f.flash = a[8] ? .05 : 0; });
  G.round = d.g[0]; G.timer = d.g[1]; G.phase = d.g[2]; if ($('banner').textContent !== d.g[3]) banner(d.g[3]);
  (d.e || []).forEach(function (e) { if (e[0] === 'c') comboShow(e[1], e[2]); else playEvent(e); }); d.e = [];
  G.sparks.forEach(function (s) { s.t += dt; }); G.sparks = G.sparks.filter(function (s) { return s.t < .35; }); G.shake = Math.max(0, G.shake - dt * 30);
}
var PREP = 15, PRE = null, preTimer = null;
function prepHost() {   // хозяин ведёт отсчёт: 15 секунд или пока оба не нажмут Готов
  clearInterval(preTimer); prepShow(0); net.send({t: 'pre', p: PRE}); sfx('bell');
  preTimer = setInterval(function () {
    if (!PRE) return clearInterval(preTimer);
    PRE.left--; net.send({t: 'pre', p: PRE}); prepShow(0);
    if (PRE.left <= 0 || (PRE.r[0] && PRE.r[1])) {
      clearInterval(preTimer); var p = PRE; PRE = null;
      net.send({t: 'start', c0: p.c0, c1: p.c1, n0: p.n0, n1: p.n1});
      newMatch({c0: p.c0, c1: p.c1, n0: p.n0, n1: p.n1, mode: 'host', onEnd: function (w) { net.send({t: 'end', w: w}); friendEnd(w, 0); }});
    }
  }, 1000);
}
function prepShow(me) {
  var p = PRE; if (!p) return;
  if (!$('sPrep').classList.contains('on')) {
    [0, 1].forEach(function (i) { var b = $('pv' + i); b.innerHTML = ''; b.appendChild(miniCanvas(i ? p.c1 : p.c0, 120)); });
    $('prepMe').value = me; show('sPrep'); }
  $('pn0').textContent = p.n0 + ' · ' + CH[p.c0].name; $('pn1').textContent = p.n1 + ' · ' + CH[p.c1].name;
  $('ps0').textContent = p.r[0] ? '✅ Готов' : '⏳ Готовится'; $('ps1').textContent = p.r[1] ? '✅ Готов' : '⏳ Готовится';
  $('prepLeft').textContent = Math.max(0, p.left);
  var mine = p.r[me]; $('prepGo').disabled = mine; $('prepGo').textContent = mine ? '⏳ Ждём соперника…' : '✅ Готов';
}
$('prepGo').onclick = function () {
  var me = +$('prepMe').value; sfx('click'); haptic('medium');
  if (!PRE) return; PRE.r[me] = true; prepShow(me);
  if (me === 1) net.send({t: 'rdy'});
};
function friendEnd(w, meIdx) {
  if (net.ws) try { net.ws.close(); } catch (e) {}
  var won = w === meIdx; resultScreen(w < 0 ? '🤝' : won ? '🏆' : '💀', w < 0 ? 'Ничья' : won ? 'Победа!' : 'Поражение', 'Бой с другом', false);
}

// ---------- карьера ----------
var ME = {name: 'Боец', char: +(store('fx_char') || 0), stage: 0, champ: 0};
var LADDER = [{t: 'Уличная драка', lvl: 1}, {t: 'Подпольный клуб', lvl: 2}, {t: 'Четвертьфинал', lvl: 3}, {t: 'Полуфинал', lvl: 4}, {t: 'Финал', lvl: 5}];
function rivals() { var r = [], k = 0; for (var i = 0; r.length < 5; i++) { var c = (ME.char + 1 + i) % 6; if (c !== ME.char) r.push(c); k++; } return r; }
function api(path, body) { return fetch('/api/fight/' + path, {method: body ? 'POST' : 'GET', headers: {'X-Init-Data': INIT, 'Content-Type': 'application/json'}, body: body ? JSON.stringify(body) : undefined}); }
function saveCareer() { store('fx_char', ME.char); api('career', {char: ME.char + 1, stage: ME.stage}).catch(function () {}); }
function careerScreen() {
  var lad = $('ladder'); lad.innerHTML = ''; var rv = rivals();
  LADDER.forEach(function (s, i) {
    var d = document.createElement('div'); d.className = 'step' + (i < ME.stage ? ' done' : i === ME.stage ? ' cur' : '');
    d.appendChild(miniCanvas(rv[i], 92)); var b = document.createElement('b');
    b.innerHTML = (i < ME.stage ? '✅ ' : i === ME.stage ? '🥊 ' : '🔒 ') + s.t + '<small>' + CH[rv[i]].name + ' · сложность ' + '★'.repeat(s.lvl) + '</small>'; d.appendChild(b); lad.appendChild(d);
  });
  $('carNote').textContent = ME.stage >= 5 ? '👑 Ты чемпион! Можно пройти турнир заново' : 'Победи 5 соперников подряд. Проиграл: попробуй этот бой ещё раз';
  $('carGo').textContent = ME.stage >= 5 ? '🔁 Заново' : '🥊 В бой';
  show('sCareer');
}
function careerFight() {
  if (ME.stage >= 5) { ME.stage = 0; saveCareer(); return careerScreen(); }
  var rv = rivals(), s = LADDER[ME.stage];
  newMatch({c0: ME.char, c1: rv[ME.stage], n0: ME.name, n1: CH[rv[ME.stage]].name, mode: 'bot', lvl: s.lvl, onEnd: function (w) {
    if (w === 0) { ME.stage++; if (ME.stage >= 5) ME.champ++; saveCareer();
      resultScreen(ME.stage >= 5 ? '👑' : '🏆', ME.stage >= 5 ? 'Чемпион!' : 'Победа!', ME.stage >= 5 ? 'Ты выиграл турнир BAKSI' : 'Следующий: ' + LADDER[ME.stage].t, 'career'); }
    else resultScreen('💀', 'Поражение', s.t + ': попробуй ещё раз', 'career');
  }});
}
function quickFight() {
  var c1 = (ME.char + 1 + Math.floor(Math.random() * 5)) % 6;
  newMatch({c0: ME.char, c1: c1, n0: ME.name, n1: CH[c1].name, mode: 'bot', lvl: 3, onEnd: function (w) {
    resultScreen(w === 0 ? '🏆' : w < 0 ? '🤝' : '💀', w === 0 ? 'Победа!' : w < 0 ? 'Ничья' : 'Поражение', 'Быстрый бой', 'quick'); }});
}
var resNext = null;
function resultScreen(icon, title, sub, next) {
  $('resIcon').textContent = icon; $('resTitle').textContent = title; $('resSub').textContent = sub;
  resNext = next; $('resNext').style.display = next ? '' : 'none';
  $('resNext').textContent = next === 'career' ? '🏆 К турниру' : next === 'quick' ? '🔁 Ещё бой' : '▶️ Дальше';
  if (icon === '🏆' || icon === '👑') sfx('bell'); show('sRes');
}

// ---------- меню и выбор бойца ----------
var selPick = ME.char;
function selScreen() {
  var g = $('grid'); g.innerHTML = '';
  CH.forEach(function (c, i) {
    var d = document.createElement('div'); d.className = 'ch' + (i === selPick ? ' on' : '');
    d.appendChild(miniCanvas(i, 96)); var b = document.createElement('b'); b.textContent = c.name; d.appendChild(b);
    var s = document.createElement('small'); s.textContent = c.sub; d.appendChild(s);
    d.onclick = function () { selPick = i; sfx('click'); haptic('light'); selScreen(); }; g.appendChild(d);
  });
  var c = CH[selPick];
  function bar(v, col) { return '<span class="bar"><i style="width:' + Math.round(v * 100) + '%;background:' + col + '"></i></span>'; }
  $('info').innerHTML = '<b>' + c.name + '</b> · ' + c.sub + '<br>💪 Сила ' + bar(c.pow / 1.35, '#ff5a7a') + '<br>⚡ Скорость ' + bar(c.spd / 1.3, '#ffd166') +
    '<br>❤️ Здоровье ' + bar(c.hp / 130, '#5ef0a0') + '<br>📏 Дальность ' + bar(c.reach / 54, '#4cc9f0');
  show('sSel');
}
function hero() { var h = $('heroBox'); h.innerHTML = ''; h.appendChild(miniCanvas(ME.char, 170)); $('careerSub').textContent = ME.stage >= 5 ? '👑 Чемпион! Пройти заново' : 'Этап ' + (ME.stage + 1) + ' из 5: ' + LADDER[ME.stage].t; }
function menu() { if (net.ws) try { net.ws.close(); } catch (e) {} clearInterval(preTimer); PRE = null; G && (G.run = false); music(false); hero(); show('sMenu'); }
$('goCareer').onclick = function () { sfx('click'); careerScreen(); };
$('goQuick').onclick = function () { sfx('click'); quickFight(); };
$('goFriend').onclick = function () { sfx('click'); $('roomBox').style.display = 'none'; $('lobNote').textContent = ''; show('sLobby'); };
$('goChar').onclick = function () { sfx('click'); selPick = ME.char; selScreen(); };
$('selBack').onclick = menu;
$('selOk').onclick = function () { if (selPick !== ME.char) { ME.char = selPick; ME.stage = 0; saveCareer(); } menu(); };
$('carBack').onclick = menu; $('carGo').onclick = careerFight;
$('lobBack').onclick = menu; $('mkRoom').onclick = hostRoom; $('joinRoom').onclick = joinRoom;
$('resMenu').onclick = menu;
$('resNext').onclick = function () { if (resNext === 'career') careerScreen(); else if (resNext === 'quick') quickFight(); else menu(); };
$('tQuit').onclick = function () { if (G) { G.run = false; } menu(); };
$('sndMenu').onclick = toggleSnd; $('tSnd').onclick = toggleSnd; $('musMenu').onclick = toggleMus; $('tMus').onclick = toggleMus;
syncToggles();

// ---------- старт ----------
loadChars(function () {
  api('me').then(function (r) { return r.json(); }).then(function (d) {
    if (!d.ok) { show('sLock'); return; }
    ME.name = d.name || 'Боец'; var c = d.career || {};
    if (c.char) ME.char = c.char - 1; ME.stage = Math.min(5, c.stage || 0); ME.champ = c.champ || 0;
    menu();
  }).catch(function () { show('sLock'); });
});
window.__fight = {get G() { return G; }, newMatch: newMatch, TOUCH: TOUCH, ME: ME};   // для проверки
})();

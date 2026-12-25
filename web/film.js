"use strict";
// The opening film: a short pre-made 3D clip of the inbox whose last picture turns into the real page.
// Everything it adds is removed when it ends or when anyone clicks, scrolls or presses a key. It never plays for people who asked for less motion.
const film = (() => {
  // The card's words are part of the clip, so each clip only plays when the card on the page says exactly the same.
  const CLIPS = {
    "bank-changed:AC-612": { file: "alder", words: "DuetodayAlderCleaning$480.00ThisbillhasanewbankaccountLast5billswentto4417→Thisoneasksfor9032Callthemon555-0142,thenumberontheirNovemberemail.Don’treplytothisone." },
    "double-bill:CL-884": { file: "copper", words: "DuetodayCopperlineOffice$1,260.00TwoofficesgotthesamebillMainStreetgotCL-880=RiversidegotCL-884Payonlyone.Samething,sameamount:Printerlease,December." },
  };
  const RECT = { computer: { W: 1600, H: 900, x: 300.16, y: 143.97, w: 999.69, h: 612.05 }, phone: { W: 720, H: 1440, x: 64.78, y: 325.32, w: 590.44, h: 789.35 } };                                   // where the card is in the last picture of the clip
  const LAND = 720, END = 2800, MADE_AT = { computer: 784, phone: 374 };   // MADE_AT: the card's width when the clip was made
  const $ = (q, r = document) => r.querySelector(q), $$ = (q, r = document) => [...r.querySelectorAll(q)];
  const clamp = (x) => Math.min(1, Math.max(0, x)), seg = (t, a, b) => clamp((t - a) / (b - a)), mix = (a, b, x) => a + (b - a) * x;
  const out = (x) => 1 - Math.pow(1 - x, 3), quint = (x) => 1 - Math.pow(1 - x, 5), io = (x) => (x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2);
  const spring = (x) => (x <= 0 ? 0 : x >= 1 ? 1 : 1 - Math.exp(-6.2 * x) * Math.cos(9 * x) * (1 - x));
  const still = matchMedia("(prefers-reduced-motion: reduce)"), words = (node) => node.textContent.replace(/\s+/g, "");
  const div = (cls, css) => { const d = document.createElement("div"); d.className = cls; if (css) d.style.cssText = css; return d; };
  let S = null, box = null, video = null, raf = 0, wait = 0;

  function stop() {
    cancelAnimationFrame(raf); clearTimeout(wait);
    if (video) { video.onended = video.onerror = video.onplaying = video.onwaiting = null; video.pause(); video = null; }
    document.documentElement.classList.remove("pre", "first");
    $$(".film, .hero, .under, .hl, .dg").forEach((e) => e.remove());
    if (S) $$(".top, .notes, mark, .alarm .swap p > b, .mail, .case, .stand, .alarm, .decide, .list h1, .list .sum, .group, .row, .done, .quiet").forEach((e) => e.removeAttribute("style"));
    S = box = null;
  }

  // Part 2: the last picture of the clip becomes the real card.
  function build(kind) {
    const R = RECT[kind], b = box.getBoundingClientRect(), k = Math.max(b.width / R.W, b.height / R.H);      // the same maths as object-fit: cover
    const from = { x: b.left + (b.width - R.W * k) / 2 + R.x * k, y: b.top + (b.height - R.H * k) / 2 + R.y * k, w: R.w * k };
    const alarm = $(".alarm"), A = alarm.getBoundingClientRect(), tall = Math.max(A.height, A.width * R.h / R.w);
    const hero = div("hero", `left:0;top:0;width:${A.width}px;height:${tall}px;border-radius:14px`), shine = div("shine");
    hero.append(alarm.cloneNode(true), shine); document.body.append(hero);
    const cased = $(".case"); cased.style.position = "relative";
    const under = div("under", `top:${A.top - cased.getBoundingClientRect().top}px;height:${tall}px`); cased.prepend(under);

    // the second number rolls up from the first one, when both are plain numbers of the same length
    const [old, to] = $$(".swap p > b", alarm), cols = [];
    if (/^\d+$/.test(old.textContent) && /^\d+$/.test(to.textContent) && old.textContent.length === to.textContent.length) {
      $$(".swap p > b", hero)[1].textContent = old.textContent;
      const range = document.createRange(); range.selectNodeContents(to);
      const w = range.getBoundingClientRect().width / to.textContent.length, digits = [...to.textContent];
      to.style.position = "relative"; to.style.webkitTextFillColor = "transparent";
      digits.forEach((d, i) => {
        const start = +old.textContent[i], steps = ((+d - start + 10) % 10) + 10, col = div("dg", `left:${i * w}px;width:${w + 2}px;-webkit-text-fill-color:#fff`), strip = div("");
        for (let n = 0; n <= steps; n++) { const x = document.createElement("span"); x.textContent = (start + n) % 10; strip.append(x); }
        col.append(strip); cols.push({ strip, steps });
      });
      to.append(...cols.map((c) => c.strip.parentNode));
    }

    // a marker pen draws the marked lines
    const mail = $(".mail"), mr = mail.getBoundingClientRect(), pens = [];
    mail.style.isolation = "isolate"; if (getComputedStyle(mail).position === "static") mail.style.position = "relative";
    for (const m of $$("mark", mail)) {
      const was = m.classList.contains("was");
      for (const r of m.getClientRects()) {
        const h = div("hl", `left:${r.left - mr.left}px;top:${r.top - mr.top + mail.scrollTop}px;width:${r.width}px;height:${r.height}px;background:${was ? "#e4e7ea" : "var(--mark)"};box-shadow:inset 0 -2px 0 ${was ? "#6c737c" : "var(--hot)"};transform:scaleX(0)`);
        mail.append(h); pens.push({ h, d: 70 + r.width * 0.6 });
      }
      m.style.background = "none"; m.style.boxShadow = "none";
    }
    S = { from, A, hero, shine, under, alarm, mail, pens, cols, num: to, soft: Math.abs(A.width - MADE_AT[kind]) > 2, bar: $(".decide"), tops: [$(".top"), $(".notes")], stands: $$(".stand").filter((e) => e.offsetParent), rows: $$(".list > h1, .list > .sum, .list .group, .list .row, .list .done, .list > .quiet") };
    document.documentElement.classList.remove("pre");
  }
  function frame(t) {
    const { from, A } = S, x = seg(t, 110, LAND), e = io(x), hop = Math.sin(Math.PI * x), land = t >= LAND, dip = Math.sin(Math.PI * seg(t, LAND, LAND + 260)) * (1 - seg(t, LAND, LAND + 260));
    const put = (node, o, tr) => { node.style.opacity = o; node.style.transform = tr; };
    const scale = mix(from.w / A.width, 1, e) + hop * 0.05, cx = mix(from.x + from.w / 2, A.left + A.width / 2, e), top = mix(from.y, A.top, e) - hop * 14;
    S.hero.style.transform = `translate(${cx - A.width * scale / 2}px,${top}px) scale(${scale})`;
    S.hero.style.boxShadow = `0 ${mix(10, 46, hop)}px ${mix(20, 90, hop)}px -20px rgba(90,24,0,.5)`;
    S.hero.style.opacity = S.soft ? seg(t, 0, 110) : 1;                       // another window size wraps the words differently: blend instead of jumping
    S.hero.style.display = land ? "none" : "block";
    S.alarm.style.visibility = land ? "visible" : "hidden"; S.under.style.visibility = land && t < 1390 ? "visible" : "hidden";
    S.shine.style.transform = `translateX(${mix(-75, 75, seg(t, 120, 820))}%)`;
    box.style.opacity = 1 - (S.soft ? seg(t, 60, 190) : seg(t, 0, 130)); box.style.display = t > 200 ? "none" : "block";
    for (const el of S.tops) put(el, out(seg(t, 420, 800)), "none");
    S.alarm.style.transform = `translateY(${dip * 7}px) scale(${1 - dip * 0.012})`;
    S.stands.forEach((el, i) => { const from = LAND - 40 + (1 - i) * 45; put(el, seg(t, 640, 720), `translateY(${(1 - spring(seg(t, from, from + 680))) * 86}px)`); });
    S.rows.forEach((el, i) => { const k = seg(t, 600 + i * 42, 1120 + i * 42), left = 1 - quint(k); put(el, out(clamp(k * 1.7)), `perspective(900px) translate3d(0,${left * 26}px,0) rotateX(${left * -64}deg)`); el.style.transformOrigin = "50% 0"; });
    put(S.mail, t < 740 ? 0 : 1, `translateY(${(1 - quint(seg(t, 740, 1400))) * (innerHeight - A.top) * 0.8}px)`);
    put(S.bar, t < 860 ? 0 : 1, `translateY(${(1 - quint(seg(t, 860, 1460))) * 150}px)`);
    S.cols.forEach((c, i) => { const k = seg(t, 1080 + i * 130, 1720 + i * 170) - 1; c.strip.style.transform = `translateY(${-c.steps * (k >= 0 ? 1 : 1 + 1.9 * k * k * k + 0.9 * k * k) * 1.2}em)`; });
    const pop = S.cols.length ? seg(t, 2170, 2250) * (1 - seg(t, 2250, 2650)) : 0; S.num.style.transformOrigin = "30% 60%"; S.num.style.transform = `scale(${1 + pop * 0.1})`;
    let at = 1620; for (const p of S.pens) { p.h.style.transform = `scaleX(${out(seg(t, at, at + p.d))})`; at += p.d * 0.62; }
  }
  function land(kind) {
    clearTimeout(wait); build(kind); frame(0);
    const t0 = performance.now(), step = (now) => { if (!S) return; if (now - t0 >= END) return stop(); frame(Math.max(0, now - t0)); raf = requestAnimationFrame(step); };
    raf = requestAnimationFrame(step);
  }

  /** Plays this problem's clip, if it has one. `started` is called when the first picture really moves. */
  function play(key, started) {
    stop();
    if (document.hidden) { document.addEventListener("visibilitychange", () => play(key, started), { once: true }); return; }      // opened in a background tab: wait until someone looks
    const net = navigator.connection || {};
    if (net.saveData || /2g/.test(net.effectiveType)) return;      // not "3g": browsers also say that about fast internet that is far from the server
    const clip = CLIPS[key], alarm = $(".alarm"), kind = innerWidth < 761 ? "phone" : "computer";
    if (!clip || !alarm || still.matches || words(alarm) !== clip.words) return;
    scrollTo(0, 0); document.documentElement.classList.add("pre");
    box = div("film"); box.style.top = ($("#demo").hidden ? 0 : $("#demo").getBoundingClientRect().bottom) + "px";
    const name = `${clip.file}-${kind}`, begun = typeof opening === "undefined" ? {} : opening, early = begun.name === name ? begun.video : null;      // the online copy starts loading the first film before this file is here
    begun.late = true; begun.video = null;
    video = early || document.createElement("video"); video.poster = `static/media/${name}.webp`;
    video.muted = video.defaultMuted = video.playsInline = video.autoplay = true; video.preload = "auto";      // autoplay starts by itself once the browser expects no pauses
    if (!early) video.src = `static/media/${name}${begun.light ? ".av1" : ""}.mp4`;
    box.append(video); document.body.append(box);
    if (early && early.readyState === 4) early.play().catch(stop);
    video.onended = () => land(kind); video.onerror = stop;
    let patience = 500, stuck = 0;
    wait = setTimeout(stop, 2000);                      // a slow connection gets the page, not a wait
    video.onplaying = () => { clearTimeout(wait); if (stuck) patience -= performance.now() - stuck; stuck = 0; if (started) started(); started = null; };
    video.onwaiting = () => { if (stuck || !video.currentTime) return; stuck = performance.now(); clearTimeout(wait); wait = setTimeout(stop, Math.max(0, patience)); };      // half a second of stutter in all, then the page
  }
  for (const type of ["pointerdown", "keydown", "wheel"]) addEventListener(type, (e) => { if (box && !(e.target.closest && e.target.closest(".demo"))) stop(); }, { passive: true });
  let wide = innerWidth;
  addEventListener("resize", () => { if (box && innerWidth !== wide) stop(); wide = innerWidth; });      // phones also send this when the address bar moves
  return { play, stop, build, frame, get active() { return Boolean(box); } };
})();

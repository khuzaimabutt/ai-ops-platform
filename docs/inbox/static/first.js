"use strict";
// Runs before the page is drawn. If the opening film is going to play, its first picture stands there from the first moment and
// the film starts loading at once, not after the page's own files. film.js then plays the film that is already on its way.
const opening = (() => {
  const net = navigator.connection || {}, kind = matchMedia("(max-width: 760px)").matches ? "phone" : "computer";
  const it = { name: `alder-${kind}`, light: false, video: null, late: false }, [width, height] = kind === "phone" ? [720, 1440] : [1600, 900];
  let seen = null;
  try { seen = localStorage.getItem("film-seen"); } catch { /* storage is blocked: the film plays each time */ }
  const plays = !seen && !net.saveData && !/2g/.test(net.effectiveType) && !matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (plays) document.documentElement.classList.add("first");
  const load = () => {
    if (!plays || it.late || navigator.vendor.startsWith("Apple")) return;      // Safari only loads a video once it is on the page
    const v = it.video = document.createElement("video");
    v.muted = v.defaultMuted = v.playsInline = true; v.preload = "auto"; v.src = `static/media/${it.name}${it.light ? ".av1" : ""}.mp4`;
  };
  // the light file has half the size and looks the same, but older devices cannot play it, or not smoothly
  const asked = navigator.mediaCapabilities && navigator.mediaCapabilities.decodingInfo({ type: "file", video: { contentType: 'video/mp4; codecs="av01.0.09M.08"', width, height, bitrate: 1600000, framerate: 60 } });
  Promise.resolve(asked).then((a) => { it.light = Boolean(a && a.supported && a.smooth); }, () => {}).then(load);
  return it;
})();

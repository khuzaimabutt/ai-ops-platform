"use strict";
// The phone's camera opened this page with a code after the #. It is only used when the button is pressed, so a preview of the link cannot use it up.
const go = document.getElementById("go"), text = document.getElementById("text"), code = location.hash.slice(1);
const stop = (why) => { text.textContent = why; text.className = "problem"; text.setAttribute("role", "alert"); go.hidden = true; };
history.replaceState(null, "", "pair");
if (!code) stop("Scan the code on your computer’s screen with this phone’s camera.");
go.addEventListener("click", async () => {
  go.disabled = true;
  try {
    const r = await fetch("api/pair", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code }) });
    if (r.ok) return location.replace("report");
    stop((await r.json().catch(() => ({}))).detail || "Something went wrong. Make a new code on the computer.");
  } catch { text.textContent = "No connection to the computer. Check that this phone is on the same Wi-Fi, then press the button again."; go.disabled = false; }
});

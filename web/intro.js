// The intro: three beats that say what the site is for, shown once per visit on the start page.
//   1. a phone writes thousands of lines   2. one of them is a failure   3. Sluice turns it into a record
// The record is the start page's own example, copied from the page, so the intro can never show another answer.
// Any click or key ends it.  Visitors who ask their system for less motion never see it.
const BEATS = [
  [0, "s1", "A phone writes thousands of lines like these."],
  [1900, "s2", "One of them is a failure."],
  [3500, "s3", "Sluice turns it into a record."],
];
const END = 6800;
const START_RECORD = document.getElementById("h-rec")?.innerHTML || "";   // as the page ships it, before any other example is shown
let timers = [];

function finish(box) {
  timers.forEach(clearTimeout); timers = [];
  try { sessionStorage.setItem("sluice-intro", "1"); } catch { /* private mode: it may play again on the next visit */ }
  box.classList.add("out");
  setTimeout(() => { box.hidden = true; box.classList.remove("out", "s1", "s2", "s3"); }, 460);
  document.removeEventListener("keydown", box._key);
}

// by: the author's name from config.js, shown small beside the title
export function playIntro({ by = "", force = false } = {}) {
  const box = document.getElementById("intro");
  if (!box || (box.hidden && !force)) return;
  const cap = document.getElementById("intro-cap"), rec = document.getElementById("intro-rec");
  rec.innerHTML = START_RECORD;
  [...rec.children].forEach((e, i) => { e.removeAttribute("data-info"); e.style.setProperty("--i", String(i >> 1)); });
  document.getElementById("intro-by").textContent = by ? `by ${by}` : "";
  box.classList.remove("out", "s1", "s2", "s3");
  box.hidden = false;
  for (const [at, cls, text] of BEATS) timers.push(setTimeout(() => {
    box.classList.add(cls);
    cap.textContent = text;
    cap.classList.remove("in"); void cap.offsetWidth; cap.classList.add("in");
  }, at + 60));
  timers.push(setTimeout(() => finish(box), END));
  box.onclick = () => finish(box);
  box._key = (e) => { if (!box.hidden && ["Escape", "Enter", " "].includes(e.key)) { e.preventDefault(); finish(box); } };
  document.addEventListener("keydown", box._key);
  document.getElementById("intro-skip").focus({ preventScroll: true });
}

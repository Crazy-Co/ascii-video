const $ = (id) => document.getElementById(id);
const screens = ["form", "working", "finished"];
const SAVED = "ascii-video-job";
let limits = { max_seconds: 20, max_mb: 50, photo_seconds: 10, keep_minutes: 30 };
let file = null;
let media = null; // the <img> or <video> behind the live preview
let busy = false;

function show(name, heading) {
  for (const id of screens) $(id).hidden = id !== name;
  $("result").hidden = name !== "finished";
  $("preview").hidden = name === "finished";
  $("badge").hidden = name === "finished";
  Preview.play(name !== "finished");
  if (heading) $(heading).focus({ preventScroll: true });
}

function fail(message) {
  $("error").textContent = message;
  $("error").hidden = !message;
  if (message) $("error").scrollIntoView({ block: "nearest" });
}

// --- choosing a file --------------------------------------------------------

function clearFile() {
  if (media) {
    URL.revokeObjectURL(media.src);
    media.onload = media.onloadeddata = media.onerror = null;
    if (media.pause) media.pause();
  }
  media = file = null;
  $("file").value = "";
  $("convert").disabled = true;
  $("motions").hidden = true;
  matchOpening();
  $("pick").classList.remove("filled");
  $("pick-title").textContent = "Choose a photo or video";
  $("pick-hint").textContent = `Photos become a ${limits.photo_seconds}-second video`;
  $("badge").textContent = "Example";
  Preview.set(chosen());
  Preview.demo();
}

function choose(picked) {
  if (!picked || busy) return;
  clearFile();
  fail("");
  if (picked.size > limits.max_mb * 1024 * 1024) {
    fail(`That file is ${Math.ceil(picked.size / 1024 / 1024)} MB. The limit is ${limits.max_mb} MB, so try a smaller one.`);
    return;
  }
  file = picked;
  $("convert").disabled = false;
  $("pick").classList.add("filled");
  $("pick-title").textContent = picked.name;
  $("pick-hint").textContent = "Change file";

  // Browsers can't open every format the server accepts, so a failed preview is
  // fine. The server makes the final decision.
  const noPreview = () => { $("badge").textContent = "Example. Your browser can't preview this file, but we'll still try to convert it."; };
  const url = URL.createObjectURL(picked);
  if (picked.type.startsWith("image/")) {
    $("motions").hidden = false;
    matchOpening();
    Preview.set(chosen());
    media = new Image();
    media.onload = () => { Preview.photo(media); $("badge").textContent = "Live preview"; };
  } else {
    media = document.createElement("video");
    Object.assign(media, { muted: true, playsInline: true, preload: "auto" });
    media.onloadeddata = () => {
      if (Number.isFinite(media.duration) && media.duration > limits.max_seconds + 0.5) {
        const seconds = Math.round(media.duration);
        clearFile();
        fail(`This video is ${seconds} seconds long. The limit is ${limits.max_seconds} seconds, so trim it and try again.`);
        return;
      }
      if (!media.videoWidth) return noPreview();
      Preview.video(media);
      $("badge").textContent = "Live preview";
    };
  }
  media.onerror = noPreview;
  media.src = url;
}

$("file").addEventListener("change", (event) => choose(event.target.files[0]));
for (const type of ["dragenter", "dragover"]) {
  addEventListener(type, (event) => { event.preventDefault(); $("stage").classList.add("over"); });
}
addEventListener("dragleave", (event) => { if (!event.relatedTarget) $("stage").classList.remove("over"); });
addEventListener("drop", (event) => {
  event.preventDefault();
  $("stage").classList.remove("over");
  if (!$("form").hidden) choose(event.dataTransfer.files[0]);
});
addEventListener("paste", (event) => { if (!$("form").hidden) choose(event.clipboardData.files[0]); });

// --- options ----------------------------------------------------------------

function chosen() {
  const data = new FormData($("form"));
  const set = data.get("set");
  return {
    look: data.get("look"), detail: data.get("detail"), motion: data.get("motion"), message: $("message").value,
    // "Type" builds the photo from nothing by itself, so it has no separate opening.
    opening: !$("motions").hidden && data.get("motion") === "type" ? "none" : data.get("opening"),
    chars: set === "own" ? $("own").value : set,
  };
}

$("options").addEventListener("input", (event) => {
  if (event.target.name === "set") {
    $("own").hidden = event.target.value !== "own";
    if (!$("own").hidden) $("own").focus();
  }
  matchOpening();
  if (event.target.value === "name") $("message").focus();
  Preview.set(chosen());
});

function matchOpening() {
  const data = new FormData($("form")), named = data.get("opening") === "name";
  $("openings").hidden = !$("motions").hidden && data.get("motion") === "type";
  $("message").hidden = !named;
  $("message").required = named && !$("openings").hidden;
}

// --- progress ---------------------------------------------------------------

function progress(stage, fraction, note) {
  if ($("step").textContent !== stage) $("step").textContent = stage;
  if ($("note").textContent !== note) $("note").textContent = note;
  const percent = Math.round(fraction * 100);
  $("bar").setAttribute("aria-valuenow", percent);
  const width = 20;
  const filled = Math.round(fraction * width);
  $("bar").firstElementChild.textContent =
    `[${"#".repeat(filled)}${".".repeat(width - filled)}] ${String(percent).padStart(3)}%`;
}

function upload(url, body) {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("POST", url);
    request.responseType = "json";
    request.upload.onprogress = (event) => {
      if (event.lengthComputable) progress("Uploading", event.loaded / event.total, "Keep this page open.");
    };
    request.onload = () => {
      if (request.status === 202) resolve(request.response);
      else reject(new Error(typeof request.response?.detail === "string"
        ? request.response.detail
        : "The upload didn't work. Please try again in a minute."));
    };
    request.onerror = () => reject(new Error("The upload was interrupted. Check your connection and try again."));
    request.send(body);
  });
}

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function follow(id) {
  let misses = 0;
  let started = null;
  for (;;) {
    let job = null;
    try {
      const reply = await fetch(`/api/jobs/${id}`, { cache: "no-store" });
      if (reply.status === 404) {
        throw Object.assign(new Error("The server restarted and lost this file. Please upload it again."), { final: true });
      }
      if (reply.ok) job = await reply.json();
    } catch (error) {
      if (error.final) throw error;
    }
    if (!job) {
      if (++misses > 30) throw new Error("We lost contact with the server. Please try again.");
      await wait(3000);
      continue;
    }
    misses = 0;
    if (job.status === "done") return;
    if (job.status === "error") throw new Error(job.error);
    if (job.status === "working") {
      started ??= { at: Date.now(), progress: job.progress };
      progress("Making your video", job.progress, timeLeft(started, job.progress));
    } else {
      const others = job.ahead === 1 ? "1 file is" : `${job.ahead} files are`;
      progress("Waiting in line", 0, job.ahead ? `${others} ahead of yours. Keep this page open.` : "Yours is next.");
    }
    await wait(1500);
  }
}

function timeLeft(started, now) {
  const done = now - started.progress;
  const elapsed = (Date.now() - started.at) / 1000;
  if (done < 0.05 || elapsed < 5) return "This runs on a small free server, so it can take a few minutes.";
  const seconds = (elapsed / done) * (1 - now);
  if (seconds < 50) return "Less than a minute left.";
  const minutes = Math.ceil(seconds / 60);
  return `About ${minutes} ${minutes === 1 ? "minute" : "minutes"} left.`;
}

// --- the whole trip ---------------------------------------------------------

let finished = null; // { url, share } for the video on screen

async function present(id) {
  let url = `/api/jobs/${id}/video`;
  let share = null;
  try {
    // Fetch once and reuse it for playing, saving and sharing.
    const reply = await fetch(url);
    if (!reply.ok) throw new Error();
    const blob = await reply.blob();
    share = new File([blob], "ascii-video.mp4", { type: "video/mp4" });
    url = URL.createObjectURL(blob);
  } catch { /* fall back to the server's address */ }
  finished = { url, share };
  $("result").src = url;
  $("download").href = url;
  $("share").hidden = !(share && navigator.canShare?.({ files: [share] }));
  $("keep").textContent = `Save it before you leave. It's deleted from the server after ${limits.keep_minutes} minutes.`;
  show("finished", "finished-title");
  if (!matchMedia("(prefers-reduced-motion: reduce)").matches) $("result").play().catch(() => {});
}

async function run(start) {
  if (busy) return;
  busy = true;
  fail("");
  try {
    const id = await start();
    sessionStorage.setItem(SAVED, id); // survives an accidental refresh
    await follow(id);
    await present(id);
  } catch (error) {
    sessionStorage.removeItem(SAVED);
    show("form");
    fail(error.message);
  } finally {
    busy = false;
  }
}

$("form").addEventListener("submit", (event) => {
  event.preventDefault();
  if (!file) return;
  progress("Uploading", 0, "Keep this page open.");
  show("working", "step");
  run(async () => (await upload(`/api/jobs?${new URLSearchParams(chosen())}`, file)).id);
});

$("share").addEventListener("click", () => {
  navigator.share({ files: [finished.share] }).catch(() => {}); // closing the sheet is not an error
});

$("again").addEventListener("click", () => {
  sessionStorage.removeItem(SAVED);
  $("result").removeAttribute("src");
  $("result").load();
  if (finished?.share) URL.revokeObjectURL(finished.url);
  finished = null;
  clearFile();
  show("form");
  $("file").focus();
});

fetch("/api/config").then((reply) => reply.json()).then((config) => {
  limits = config;
  if (!file) $("pick-hint").textContent = `Photos become a ${config.photo_seconds}-second video`;
  $("limits").textContent = `Free, no sign-up. Videos up to ${config.max_seconds} seconds, files up to ${config.max_mb} MB. Your file is deleted as soon as it's converted.`;
}).catch(() => {});

matchOpening(); // browsers can restore earlier choices after a refresh
Preview.set(chosen());
$("own").hidden = new FormData($("form")).get("set") !== "own";
Preview.demo();
const saved = sessionStorage.getItem(SAVED);
if (saved) {
  progress("Checking on your video", 0, "");
  show("working");
  run(async () => saved);
}

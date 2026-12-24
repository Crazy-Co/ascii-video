const $ = (id) => document.getElementById(id);
const screens = ["form", "working", "finished"];
const SAVED = "ascii-video-job";
let limits = { max_seconds: 20, max_mb: 50, keep_minutes: 30 };
let file = null;
let busy = false;

function show(name, heading) {
  for (const id of screens) $(id).hidden = id !== name;
  if (heading) $(heading).focus({ preventScroll: true });
  scrollTo(0, 0);
}

function fail(message) {
  $("error").textContent = message;
  $("error").hidden = !message;
  if (message) scrollTo(0, 0);
}

// --- choosing a file --------------------------------------------------------

function clearFile() {
  const video = $("chosen");
  if (video.src) URL.revokeObjectURL(video.src);
  video.removeAttribute("src");
  video.load();
  video.hidden = true;
  file = null;
  $("file").value = "";
  $("convert").disabled = true;
  $("drop").classList.remove("filled");
  $("drop-text").querySelector("strong").textContent = "Choose a video";
  $("drop-text").querySelector(".only-mouse").hidden = false;
}

function choose(picked) {
  if (!picked) return;
  clearFile();
  fail("");
  if (picked.size > limits.max_mb * 1024 * 1024) {
    fail(`That file is ${Math.ceil(picked.size / 1024 / 1024)} MB. The limit is ${limits.max_mb} MB, so try a shorter or smaller video.`);
    return;
  }
  file = picked;
  $("convert").disabled = false;
  $("drop").classList.add("filled");
  $("drop-text").querySelector("strong").textContent = picked.name;
  $("drop-text").querySelector(".only-mouse").hidden = true;

  // Browsers can't play every format the server accepts, so a failure to
  // preview is fine. The server makes the final decision.
  const video = $("chosen");
  video.onloadedmetadata = () => {
    if (Number.isFinite(video.duration) && video.duration > limits.max_seconds + 0.5) {
      const seconds = Math.round(video.duration);
      clearFile();
      fail(`This video is ${seconds} seconds long. The limit is ${limits.max_seconds} seconds, so trim it and try again.`);
      return;
    }
    video.hidden = !video.videoWidth;
    if (!matchMedia("(prefers-reduced-motion: reduce)").matches) video.play().catch(() => {});
  };
  video.src = URL.createObjectURL(picked);
}

$("file").addEventListener("change", (event) => choose(event.target.files[0]));
for (const type of ["dragenter", "dragover"]) {
  addEventListener(type, (event) => { event.preventDefault(); $("drop").classList.add("over"); });
}
addEventListener("dragleave", (event) => { if (!event.relatedTarget) $("drop").classList.remove("over"); });
addEventListener("drop", (event) => {
  event.preventDefault();
  $("drop").classList.remove("over");
  if (!$("form").hidden) choose(event.dataTransfer.files[0]);
});

// --- progress ---------------------------------------------------------------

function progress(stage, fraction, note) {
  if ($("stage").textContent !== stage) $("stage").textContent = stage;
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
        throw Object.assign(new Error("The server restarted and lost this video. Please upload it again."), { final: true });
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
      progress("Converting", job.progress, timeLeft(started, job.progress));
    } else {
      const others = job.ahead === 1 ? "1 video is" : `${job.ahead} videos are`;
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

async function run(start) {
  if (busy) return;
  busy = true;
  fail("");
  try {
    const id = await start();
    sessionStorage.setItem(SAVED, id); // survives an accidental refresh
    await follow(id);
    $("result").src = `/api/jobs/${id}/video`;
    $("download").href = `/api/jobs/${id}/video?download=1`;
    $("keep").textContent = `Download it within ${limits.keep_minutes} minutes. After that it's deleted.`;
    show("finished", "finished-title");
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
  const choices = new FormData($("form"));
  const query = new URLSearchParams({
    look: choices.get("look"), detail: choices.get("detail"), chars: $("chars").value,
  });
  $("chosen").pause();
  progress("Uploading", 0, "Keep this page open.");
  show("working", "stage");
  run(async () => (await upload(`/api/jobs?${query}`, file)).id);
});

$("again").addEventListener("click", () => {
  sessionStorage.removeItem(SAVED);
  $("result").removeAttribute("src");
  $("result").load();
  clearFile();
  show("form");
  $("file").focus();
});

fetch("/api/config").then((reply) => reply.json()).then((config) => {
  limits = config;
  $("limits").textContent = `Up to ${config.max_seconds} seconds and ${config.max_mb} MB. MP4, MOV, WebM, MKV or AVI.`;
}).catch(() => {});

const saved = sessionStorage.getItem(SAVED);
if (saved) {
  progress("Checking on your video", 0, "");
  show("working");
  run(async () => saved);
}

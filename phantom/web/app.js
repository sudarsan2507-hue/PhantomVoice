/* Phantom Voice — phone client.
   Talks to the laptop over the local network. The token arrives once in the
   URL and is kept in localStorage so the home-screen icon just works. */

const $ = (id) => document.getElementById(id);

const token = (() => {
  const fromUrl = new URLSearchParams(location.search).get("token");
  if (fromUrl) {
    localStorage.setItem("phantom-token", fromUrl);
    history.replaceState({}, "", location.pathname);
    return fromUrl;
  }
  return localStorage.getItem("phantom-token") || "";
})();

async function api(path, options = {}) {
  const response = await fetch(`/api${path}`, {
    ...options,
    headers: { "X-Phantom-Token": token, ...(options.headers || {}) },
  });
  if (!response.ok) {
    const detail = await response.json().catch(() => ({}));
    throw new Error(detail.detail || `${response.status} ${response.statusText}`);
  }
  return response.json();
}

/* ---------- small UI helpers ---------- */

let toastTimer;
function toast(message) {
  const el = $("toast");
  el.textContent = message;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (el.hidden = true), 3200);
}

function setStatus(ok) {
  $("status").className = `status ${ok ? "on" : "off"}`;
}

function banner(html) {
  const el = $("banner");
  el.innerHTML = html;
  el.hidden = false;
}

function whenText(iso) {
  if (!iso) return "";
  const when = new Date(iso.replace(" ", "T"));
  const days = Math.round((when - new Date()) / 86400000);
  const clock = when.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  if (days === 0) return `today ${clock}`;
  if (days === 1) return `tomorrow ${clock}`;
  if (days === -1) return `yesterday ${clock}`;
  return `${when.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" })} ${clock}`;
}

/* ---------- the list ---------- */

async function refresh() {
  try {
    const { items } = await api("/items");
    setStatus(true);
    render(items);
  } catch (err) {
    setStatus(false);
    if (String(err.message).includes("token")) {
      banner("This device isn't paired. Re-open the link your laptop printed, including the <code>?token=</code> part.");
    }
  }
}

function render(items) {
  const list = $("items");
  list.innerHTML = "";
  $("count").textContent = items.length ? items.length : "";
  $("empty").hidden = items.length > 0;

  const soon = Date.now() + 24 * 3600 * 1000;
  for (const item of items) {
    const due = item.due_at ? new Date(item.due_at.replace(" ", "T")) : null;
    const li = document.createElement("li");
    if (item.overdue) li.className = "overdue";
    else if (due && due.getTime() < soon) li.className = "soon";

    const meta = [item.kind.toUpperCase()];
    if (item.due_at) meta.push(`due ${whenText(item.due_at)}`);
    else if (item.remind_at) meta.push(`nudge ${whenText(item.remind_at)}`);

    li.innerHTML = `
      <div class="subject"></div>
      <div class="meta"><span class="kind">${meta[0]}</span><span>${meta[1] || ""}</span></div>
      <div class="actions">
        <button class="done">Done</button>
        <button class="later">Later</button>
      </div>`;
    li.querySelector(".subject").textContent = item.subject;
    li.querySelector(".done").onclick = () => act(`/items/${item.id}/done`, {}, "Done");
    li.querySelector(".later").onclick = () =>
      act(`/items/${item.id}/snooze`, { minutes: 60 }, "Pushed back an hour");
    list.appendChild(li);
  }
}

async function act(path, body, message) {
  try {
    await api(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    toast(message);
    refresh();
  } catch (err) {
    toast(err.message);
  }
}

/* ---------- capture ---------- */

function showResult(data) {
  const el = $("result");
  el.hidden = false;
  const stored = data.items.length
    ? `<ul class="stored">${data.items.map((i) => `<li>${escapeHtml(i.label)}</li>`).join("")}</ul>`
    : "";
  el.innerHTML =
    `<p class="said">“${escapeHtml(data.transcript)}”</p>` +
    `<p class="reply">${escapeHtml(data.reply)}</p>${stored}`;
  refresh();
}

function escapeHtml(value) {
  const div = document.createElement("div");
  div.textContent = value ?? "";
  return div.innerHTML;
}

$("typed").onsubmit = async (event) => {
  event.preventDefault();
  const input = $("text");
  const text = input.value.trim();
  if (!text) return;
  input.value = "";
  $("hint").textContent = "Thinking…";
  try {
    showResult(await api("/capture", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    }));
  } catch (err) {
    toast(err.message);
  } finally {
    $("hint").textContent = idleHint;
  }
};

/* ---------- voice ----------

   Two ways to turn speech into text:

   "phone"  — the browser's own recogniser. Instant, uploads nothing, costs the
              server no memory. Note that Chrome does the recognition on Google's
              servers, so the audio leaves the device either way.
   "server" — record here, upload the audio, let Whisper on the laptop do it.
              Slower and heavier, but the audio only ever reaches your machine.

   The server says which it prefers; we fall back if this browser can't oblige. */

const Recogniser = window.SpeechRecognition || window.webkitSpeechRecognition;

let mode = "server";
let recogniser = null;
let recorder = null;
let chunks = [];
let idleHint = "Hold to talk";

const mic = $("mic");

async function chooseMode() {
  let preferred = "phone";
  try {
    preferred = (await api("/health")).stt || "phone";
  } catch {
    /* offline — the default is fine */
  }
  mode = preferred === "phone" && Recogniser ? "phone" : "server";

  if (mode === "server" && (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia)) {
    mic.disabled = true;
    idleHint = "Typing only on this connection";
    banner(
      "Your browser only allows the microphone on a secure connection. " +
      "Typing works fine here — see the README for how to unlock voice on the phone."
    );
  }
  $("hint").textContent = idleHint;
}

/* --- phone-side recognition --- */

function startListening() {
  if (recogniser) return;
  recogniser = new Recogniser();
  recogniser.lang = navigator.language || "en-IN";
  recogniser.interimResults = true;
  recogniser.continuous = false;

  let finalText = "";
  recogniser.onresult = (event) => {
    let interim = "";
    for (const result of event.results) {
      if (result.isFinal) finalText += result[0].transcript;
      else interim += result[0].transcript;
    }
    $("hint").textContent = (finalText + interim).trim() || "Listening…";
  };
  recogniser.onerror = (event) => {
    toast(event.error === "not-allowed" ? "Microphone blocked" : `Speech error: ${event.error}`);
  };
  recogniser.onend = () => {
    recogniser = null;
    mic.classList.remove("recording");
    const text = finalText.trim();
    if (!text) {
      $("hint").textContent = idleHint;
      return;
    }
    sendText(text);
  };

  recogniser.start();
  mic.classList.add("recording");
  $("hint").textContent = "Listening…";
  navigator.vibrate?.(15);
}

function stopListening() {
  if (!recogniser) return;
  $("hint").textContent = "Thinking…";
  recogniser.stop();
}

async function sendText(text) {
  mic.classList.add("busy");
  try {
    showResult(await api("/capture", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    }));
  } catch (err) {
    toast(err.message);
  } finally {
    mic.classList.remove("busy");
    $("hint").textContent = idleHint;
  }
}

/* --- server-side recognition --- */

async function startRecording() {
  if (recorder || mic.disabled) return;
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    chunks = [];
    recorder = new MediaRecorder(stream);
    recorder.ondataavailable = (event) => event.data.size && chunks.push(event.data);
    recorder.onstop = () => {
      stream.getTracks().forEach((track) => track.stop());
      send(new Blob(chunks, { type: recorder.mimeType }));
      recorder = null;
    };
    recorder.start();
    mic.classList.add("recording");
    $("hint").textContent = "Listening… release to send";
    navigator.vibrate?.(15);
  } catch (err) {
    toast("No microphone: " + err.message);
  }
}

function stopRecording() {
  if (!recorder) return;
  mic.classList.remove("recording");
  $("hint").textContent = "Thinking…";
  recorder.stop();
}

async function send(blob) {
  if (blob.size < 2000) {
    $("hint").textContent = idleHint;
    toast("Too short — hold the button while you talk.");
    return;
  }
  mic.classList.add("busy");
  const ext = (blob.type.split("/")[1] || "webm").split(";")[0];
  try {
    const response = await fetch(`/api/capture/audio?ext=${ext}`, {
      method: "POST",
      headers: { "X-Phantom-Token": token, "Content-Type": "application/octet-stream" },
      body: blob,
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "upload failed");
    showResult(data);
  } catch (err) {
    toast(err.message);
  } finally {
    mic.classList.remove("busy");
    $("hint").textContent = idleHint;
  }
}

mic.addEventListener("pointerdown", (event) => {
  event.preventDefault();
  if (mic.disabled) return;
  if (mode === "phone") startListening();
  else startRecording();
});
["pointerup", "pointercancel", "pointerleave"].forEach((name) =>
  mic.addEventListener(name, () => (mode === "phone" ? stopListening() : stopRecording()))
);

/* ---------- boot ---------- */

if ("serviceWorker" in navigator && window.isSecureContext) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}

chooseMode();
refresh();
setInterval(refresh, 30000);
document.addEventListener("visibilitychange", () => !document.hidden && refresh());

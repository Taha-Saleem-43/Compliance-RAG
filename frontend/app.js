// Policy Assistant: a static chat UI for the RAG query API.
// Talks to the gateway on the same origin: POST /query, POST /ingest/upload, GET /ingest/jobs/{id}.
// All model output is inserted as text nodes (never innerHTML), so answers cannot inject markup.

const SAMPLE_QUESTIONS = [
  "Does motor insurance cover damage caused by flooding?",
  "What risks are covered under the motor insurance policy?",
  "What are the major exclusions under the home insurance policy?",
  "Does international travel insurance cover medical emergencies?",
  "What documents are required to submit a motor insurance claim?",
  "What is the difference between domestic and international travel insurance coverage?",
  "Under what circumstances can an insurance claim be rejected?",
  "Does home insurance cover theft? What conditions apply?",
  "Does travel insurance cover damage to a spacecraft?",
  "What is the price of Bitcoin today?",
];
const MAX_LEN = 2000;
const POLL_MS = 2000;
const FINAL_JOB_STATES = new Set(["indexed", "duplicate", "failed"]);

const $ = (id) => document.getElementById(id);
const messages = $("messages");
const empty = $("empty");
const form = $("ask-form");
const input = $("question");
const sendBtn = $("send");
const counter = $("counter");

const uploadIds = new Set();
let busy = false;
let msgSeq = 0;

// ----------------------------------------------------------------- helpers
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === "class") node.className = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c == null || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

function scrollToBottom() {
  messages.scrollTop = messages.scrollHeight;
}

function pages(c) {
  return c.page_start === c.page_end ? `p. ${c.page_start}` : `pp. ${c.page_start}–${c.page_end}`;
}

// --------------------------------------------------------- answer rendering
// Inline tokens: **bold** and [n] citation markers. Everything else stays plain text.
function renderInline(text, citeTarget) {
  const out = [];
  const re = /\*\*([^*]+)\*\*|\[(\d{1,2})\]/g;
  let last = 0;
  let m;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    if (m[1] != null) {
      out.push(el("strong", {}, m[1]));
    } else {
      const ref = Number(m[2]);
      const target = citeTarget(ref);
      out.push(target
        ? el("button", { type: "button", class: "cite", title: `Source ${ref}`, onclick: () => target() }, ref)
        : m[0]);
    }
    last = re.lastIndex;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

// Paragraphs split on blank lines; lines starting with "- ", "* " or "• " become list items.
function renderAnswer(text, citeTarget) {
  const frag = document.createDocumentFragment();
  let list = null;
  let para = [];
  const flushPara = () => {
    if (para.length) {
      const p = el("p");
      para.forEach((line, i) => {
        if (i) p.append(el("br"));
        p.append(...renderInline(line, citeTarget));
      });
      frag.append(p);
      para = [];
    }
  };
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    const bullet = line.match(/^(?:[-*•])\s+(.*)$/);
    if (bullet) {
      flushPara();
      if (!list) { list = el("ul"); frag.append(list); }
      list.append(el("li", {}, renderInline(bullet[1], citeTarget)));
    } else if (!line) {
      flushPara();
      list = null;
    } else {
      list = null;
      para.push(line);
    }
  }
  flushPara();
  return frag;
}

function renderSources(citations, msgId) {
  const items = citations.map((c) =>
    el("li", { class: "source", id: `${msgId}-src-${c.ref}` },
      el("span", { class: "ref" }, `[${c.ref}]`),
      el("span", { class: "policy" }, c.policy || c.file),
      el("span", { class: "score", title: "Retrieval similarity" }, Number.isFinite(c.score) ? c.score.toFixed(2) : ""),
      el("span", { class: "where" }, [pages(c), c.section].filter(Boolean).join(" · ")),
      ...(c.quotes || []).map(quote => el("blockquote", { class: "quote" }, quote)),
    ));
  return el("details", { class: "sources" },
    el("summary", {}, `Sources (${citations.length})`),
    el("ul", { class: "source-list" }, items));
}

// ------------------------------------------------------------------ messages
function addUser(text) {
  empty.hidden = true;
  $("chat-tools").hidden = false;
  messages.append(el("div", { class: "msg user" }, el("div", { class: "bubble" }, text)));
  scrollToBottom();
}

function addThinking() {
  const node = el("div", { class: "msg bot thinking" },
    el("div", { class: "bubble" }, el("span", { class: "dots" }, el("i"), el("i"), el("i")),
      "Searching the policy documents…"));
  messages.append(node);
  scrollToBottom();
  return node;
}

function metaRow(parts) {
  return el("div", { class: "meta" }, parts.filter(Boolean));
}

function addAnswer(data, requestId) {
  const msgId = `m${++msgSeq}`;
  const rid = data.request_id || requestId;

  if (data.abstained) {
    return el("div", { class: "msg bot abstained", id: msgId },
      el("div", { class: "bubble" },
        el("div", { class: "abstain-title" }, "Not found in the policy documents"),
        el("p", {}, data.answer)),
      metaRow([data.cached && el("span", { class: "badge" }, "cached"),
               rid && el("span", { class: "rid", title: "Request ID (search logs in Grafana/Loki)" }, rid)]));
  }

  const citations = (data.citations || []).map(c => ({...c, ref: c.number, file: c.source, page_start: c.page, page_end: c.page}));
  const byRef = new Map(citations.map((c) => [c.ref, c]));
  let details = null;
  const citeTarget = (ref) => byRef.has(ref) && (() => {
    details.open = true;
    const row = document.getElementById(`${msgId}-src-${ref}`);
    if (!row) return;
    row.scrollIntoView({ behavior: "smooth", block: "nearest" });
    row.classList.add("flash");
    setTimeout(() => row.classList.remove("flash"), 1400);
  });

  const bubble = el("div", { class: "bubble" }, renderAnswer(data.answer, citeTarget));
  const node = el("div", { class: "msg bot", id: msgId }, bubble);
  if (citations.length) {
    details = renderSources(citations, msgId);
    node.append(details);
  }
  const total = data.latency_seconds;
  node.append(metaRow([
    data.cached && el("span", { class: "badge" }, "cached"),
    total != null && el("span", {}, `${total.toFixed(1)} s`),
    rid && el("span", { class: "rid", title: "Request ID (search logs in Grafana/Loki)" }, rid),
  ]));
  return node;
}

function addError(title, detail, requestId) {
  return el("div", { class: "msg bot error" },
    el("div", { class: "bubble" },
      el("div", { class: "error-title" }, title),
      detail && el("p", {}, detail)),
    requestId && metaRow([el("span", { class: "rid", title: "Request ID" }, requestId)]));
}

function describeError(status, body, retryAfter) {
  const detail = body && typeof body.detail === "string" ? body.detail : null;
  // 503 means either backpressure ("server busy", or nginx's connection cap with no JSON body)
  // or a downstream service outage ("<service> unavailable"): only the first is worth retrying soon.
  const outage = detail && /unavailable/i.test(detail);
  if (status === 429 || (status === 503 && !outage)) {
    const wait = Number(retryAfter) > 0 ? `${retryAfter} seconds` : "a few seconds";
    return ["The service is busy", `Too many questions are being answered right now. Please try again in ${wait}.`];
  }
  if (status === 400 || status === 404 || status === 409 || status === 422) {
    return ["The question could not be processed", detail || "Please rephrase it and try again."];
  }
  return ["The service is unavailable", "Part of the system did not respond. Please try again shortly."];
}

// --------------------------------------------------------------------- ask
async function ask(question) {
  question = question.trim();
  if (!question || busy) return;
  if (question.length > MAX_LEN) question = question.slice(0, MAX_LEN);
  setBusy(true);
  addUser(question);
  const thinking = addThinking();
  const uploads = $("scope").value === "uploads" ? [...uploadIds] : [];
  let node;
  try {
    const res = await fetch("/query", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ question, uploads }),
    });
    // gateway and query-api both set X-Request-ID (same value), so fetch joins them as "a, a"
    const rid = (res.headers.get("x-request-id") || "").split(",")[0].trim() || null;
    let body = null;
    try { body = await res.json(); } catch { /* non-JSON error page */ }
    if (res.ok && body) {
      node = addAnswer(body, rid);
    } else {
      if (res.status === 404 && uploads.length) {
        const states = await Promise.allSettled(uploads.map(id => fetch("/ingest/jobs/" + encodeURIComponent(id))));
        states.forEach((state, i) => {
          if (state.status === "fulfilled" && state.value.status === 404) uploadIds.delete(uploads[i]);
        });
        refreshScope();
      }
      const [title, detail] = describeError(res.status, body, res.headers.get("retry-after"));
      node = addError(title, detail, rid);
    }
  } catch {
    node = addError("Cannot reach the server", "Check that the stack is running (docker compose ps) and try again.");
  }
  thinking.replaceWith(node);
  scrollToBottom();
  setBusy(false);
  if (!$("panel-chat").hidden) input.focus();
}

function refreshScope() {
  const option = $("scope").querySelector('[value="uploads"]');
  option.disabled = uploadIds.size === 0;
  option.textContent = uploadIds.size ? `My uploads (${uploadIds.size})` : "My uploads";
  if (option.disabled) $("scope").value = "catalog";
}

function setBusy(on) {
  busy = on;
  $("new-chat").disabled = on;
  $("scope").disabled = on;
  sendBtn.disabled = on || !input.value.trim();
  input.readOnly = on;
  document.querySelectorAll(".chip").forEach((c) => (c.disabled = on));
}

function autosize() {
  input.style.height = "auto";
  input.style.height = `${Math.min(input.scrollHeight, 180)}px`;
  const n = input.value.length;
  counter.hidden = n < MAX_LEN * 0.8;
  counter.textContent = `${n}/${MAX_LEN}`;
  sendBtn.disabled = busy || !input.value.trim();
}

form.addEventListener("submit", (e) => {
  e.preventDefault();
  const q = input.value;
  input.value = "";
  autosize();
  ask(q);
});
input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    form.requestSubmit();
  }
});
input.addEventListener("input", autosize);

$("new-chat").addEventListener("click", () => {
  if (busy) return;
  messages.querySelectorAll(".msg").forEach((m) => m.remove());
  empty.hidden = false;
  $("chat-tools").hidden = true;
  messages.scrollTop = 0;
  input.value = "";
  autosize();
  input.focus();
});

const topics = [
  ["Motor", 0], ["Home", 2], ["Travel", 3], ["Claims", 4],
  ["Motor", 1], ["Travel", 5], ["Claims", 6], ["Home", 7],
  ["Travel", 8], ["General", 9],
];
const topicIcons = {
  Motor: "M3 15v-4l2-5h14l2 5v4H3Zm1-4h16M6 15v3m12-3v3M6 13h2m8 0h2",
  Home: "m2 11 10-8 10 8M5 10v11h14V10M10 21v-7h4v7",
  Travel: "m2 14 8-4V5q2-6 4 0v5l8 4v2l-8-2v4l3 2v1l-5-1-5 1v-1l3-2v-4l-8 2Z",
  Claims: "M5 3h10l4 4v14H5ZM14 3v5h5M8 12h8m-8 4h6",
  General: "M4 4h16v13H9l-5 4Z",
};
function topicIcon(topic) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(ns, "path");
  path.setAttribute("d", topicIcons[topic]);
  svg.append(path);
  return svg;
}
for (const [index, [topic, questionId]] of topics.entries()) {
  const question = SAMPLE_QUESTIONS[questionId];
  const card = el("button", { type: "button", class: "chip", "data-topic": topic, onclick: () => {
    input.value = question;
    autosize();
    input.focus();
  } }, el("span", { class: "topic-icon" }, topicIcon(topic)),
  el("span", { class: "card-copy" }, el("strong", {}, topic), el("span", {}, question)),
  el("span", { class: "card-arrow", "aria-hidden": "true" }, "↗"));
  card.hidden = index >= 4;
  $("chips").append(card);
}
$("more").addEventListener("click", () => {
  const expanded = $("more").getAttribute("aria-expanded") === "false";
  $("more").setAttribute("aria-expanded", String(expanded));
  $("more").textContent = expanded ? "Show fewer ↑" : "View all ↗";
  Array.from($("chips").children).slice(4).forEach(card => { card.hidden = !expanded; });
});

// -------------------------------------------------------------------- tabs
const tabs = [["tab-chat", "panel-chat"], ["tab-upload", "panel-upload"]];
tabs.forEach(([tabId]) => $(tabId).addEventListener("click", () => {
  for (const [t, p] of tabs) {
    const on = t === tabId;
    $(t).setAttribute("aria-selected", String(on));
    $(t).tabIndex = on ? 0 : -1;
    $(p).hidden = !on;
  }
  $("location").textContent = tabId === "tab-chat" ? "Ask Atlas" : "Documents";
  if (tabId === "tab-chat") autosize();
}));
$("tab-upload").tabIndex = -1;
$("attach").addEventListener("click", () => {
  $("tab-upload").click();
  $("pick").focus();
});
document.querySelector(".tabs").addEventListener("keydown", event => {
  if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown", "Home", "End"].includes(event.key)) return;
  event.preventDefault();
  const next = event.key === "Home" || (event.key !== "End" && event.target.id === "tab-upload") ? "tab-chat" : "tab-upload";
  $(next).click();
  $(next).focus();
});

// ------------------------------------------------------------------ upload
const fileInput = $("file");
const drop = $("upload-form");
const jobsList = $("jobs");

function jobRow(name) {
  const pill = el("span", { class: "pill uploading" }, "uploading");
  const detail = el("div", { class: "detail" }, "Sending file…");
  const row = el("li", { class: "job" }, el("div", {}, el("div", { class: "name" }, name), detail), pill);
  $("no-jobs")?.remove();
  jobsList.prepend(row);
  return {
    set(status, text) {
      pill.className = `pill ${status}`;
      pill.textContent = status;
      detail.textContent = text;
    },
  };
}

function jobText(job) {
  switch (job.status) {
    case "queued": return "Waiting for an ingestion worker…";
    case "running": return `Parsing and indexing${job.worker ? ` on ${job.worker}` : ""}…`;
    case "indexed": return [job.chunks && `${job.chunks} chunks`, job.seconds && `${job.seconds.toFixed(1)} s`,
                            job.replaced_doc_id && "replaced the previous version", "now searchable"]
      .filter(Boolean).join(" · ");
    case "duplicate": return "This document is already in the index.";
    case "failed": return job.error || "Ingestion failed.";
    default: return "";
  }
}

async function upload(file) {
  if (!file) return;
  const row = jobRow(file.name);
  if (!/\.pdf$/i.test(file.name)) {
    row.set("failed", "Only PDF files are accepted.");
    return;
  }
  if (file.size > 60 * 1024 * 1024) {
    row.set("failed", "Choose a PDF smaller than 60 MB.");
    return;
  }

  let job;
  try {
    const res = await fetch("/ingest/upload?name=" + encodeURIComponent(file.name), { method: "POST", body: file });
    const body = await res.json().catch(() => null);
    if (!res.ok || !body) {
      row.set("failed", res.status === 413 ? "File is too large (max 60 MB)." : (body?.detail || `Upload failed (HTTP ${res.status}).`));
      return;
    }
    job = body;
  } catch {
    row.set("failed", "Cannot reach the server.");
    return;
  }
  row.set("queued", "Waiting for an ingestion worker…");
  while (true) {
    await new Promise((r) => setTimeout(r, POLL_MS));
    try {
      const res = await fetch(`/ingest/jobs/${encodeURIComponent(job.job_id)}`);
      if (res.status === 404) { row.set("failed", "Upload expired."); return; }
      if (!res.ok) continue;
      const state = await res.json();
      row.set(state.status, jobText(state));
      if (state.status === "indexed") {
        const first = uploadIds.size === 0;
        uploadIds.add(job.job_id);
        refreshScope();
        if (first) $("scope").value = "uploads";
      }
      if (FINAL_JOB_STATES.has(state.status)) return;
    } catch { /* transient: keep polling */ }
  }
}

$("pick").addEventListener("click", () => fileInput.click());
fileInput.addEventListener("change", () => {
  [...fileInput.files].forEach(upload);
  fileInput.value = "";
});
["dragenter", "dragover"].forEach((t) => drop.addEventListener(t, (e) => {
  e.preventDefault();
  drop.classList.add("over");
}));
["dragleave", "drop"].forEach((t) => drop.addEventListener(t, () => drop.classList.remove("over")));
drop.addEventListener("drop", (e) => {
  e.preventDefault();
  [...e.dataTransfer.files].forEach(upload);
});

autosize();

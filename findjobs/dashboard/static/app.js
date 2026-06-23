const summary = document.querySelector("#summary");
const content = document.querySelector("#content");

async function json(path, options = {}) {
  const res = await fetch(path, {
    headers: { "content-type": "application/json" },
    ...options,
  });
  if (!res.ok) throw new Error(await res.text());
  return res.json();
}

async function loadSummary() {
  const data = await json("/api/summary");
  summary.innerHTML = `
    <div class="metric"><strong>${data.applied_today}</strong><div class="muted">applied today</div></div>
    <div class="metric"><strong>${data.pending_reviews}</strong><div class="muted">pending reviews</div></div>
    <div class="metric"><strong>${Object.values(data.stats).reduce((a, b) => a + b, 0)}</strong><div class="muted">tracked jobs</div></div>
  `;
}

async function loadReview() {
  const rows = await json("/api/applications?status=previewed&limit=100");
  content.innerHTML = rows.map((row) => `
    <article class="row">
      <div>
        <strong>${row.title || "(untitled)"}</strong>
        <div class="muted">${row.company || ""} · ${row.platform} · score ${row.score ?? "-"}</div>
        <p>${row.greeting || ""}</p>
      </div>
      <div>
        <button class="primary" onclick="approve('${row.key}')">Approve</button>
        <button onclick="rejectJob('${row.key}')">Reject</button>
      </div>
    </article>
  `).join("") || `<div class="panel">No previewed applications.</div>`;
}

async function loadCrm() {
  const rows = await json("/api/applications?limit=100");
  content.innerHTML = rows.map((row) => `
    <article class="row">
      <div>
        <strong>${row.title || "(untitled)"}</strong>
        <div class="muted">${row.company || ""} · ${row.status}</div>
        <textarea id="notes-${row.key}" rows="2">${row.crm?.notes || ""}</textarea>
      </div>
      <div><button onclick="saveCrm('${row.key}')">Save</button></div>
    </article>
  `).join("");
}

async function loadSettings() {
  const prefs = await json("/api/preferences");
  content.innerHTML = `
    <section class="panel">
      <label>Notification preset</label>
      <input id="preset" value="${prefs.notification_preset}" />
      <button class="primary" onclick="saveSettings()">Save</button>
    </section>
  `;
}

async function approve(key) {
  await json(`/api/applications/${encodeURIComponent(key)}/approve`, { method: "POST" });
  await loadSummary();
  await loadReview();
}

async function rejectJob(key) {
  await json(`/api/applications/${encodeURIComponent(key)}/reject`, {
    method: "POST",
    body: JSON.stringify({ reason: "rejected in dashboard" }),
  });
  await loadSummary();
  await loadReview();
}

async function saveCrm(key) {
  const notes = document.getElementById(`notes-${key}`).value;
  await json(`/api/applications/${encodeURIComponent(key)}/crm`, {
    method: "PATCH",
    body: JSON.stringify({ notes }),
  });
}

async function saveSettings() {
  await json("/api/preferences", {
    method: "PATCH",
    body: JSON.stringify({ notification_preset: document.querySelector("#preset").value }),
  });
}

document.querySelectorAll("nav button").forEach((button) => {
  button.addEventListener("click", () => {
    const tab = button.dataset.tab;
    if (tab === "crm") loadCrm();
    else if (tab === "settings") loadSettings();
    else loadReview();
  });
});

loadSummary();
loadReview();

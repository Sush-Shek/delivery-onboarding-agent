/* Thin client over /api/v1. No framework, no external requests. */
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const state = { sessionId: null, publishAvailable: false };

  const show = (id, on = true) => $(id).classList.toggle("hidden", !on);
  const text = (id, value) => { $(id).textContent = value; };
  const busy = (on) => document.querySelectorAll("button").forEach((b) => { b.disabled = on; });

  async function api(path, options = {}) {
    show("error", false);
    busy(true);
    try {
      const res = await fetch(`/api/v1${path}`, {
        method: options.method || "GET",
        headers: { "content-type": "application/json" },
        body: options.body ? JSON.stringify(options.body) : undefined,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || `request failed (${res.status})`);
      return data;
    } catch (err) {
      text("error-text", err.message);
      show("error");
      throw err;
    } finally {
      busy(false);
    }
  }

  function render(session) {
    state.sessionId = session.id;
    state.publishAvailable = session.publish_available;
    text("session-id", session.id);
    show("questions", session.state === "clarifying");
    show("plan", session.state === "proposed");
    show("result", ["generated", "published", "rejected", "failed"].includes(session.state));
    text("intent-status", `state: ${session.state}` + (session.revision ? ` · revision ${session.revision}` : ""));

    if (session.state === "clarifying") renderQuestions(session.questions);
    if (session.state === "proposed") renderPlan(session.plan);
    if (session.state === "generated" || session.state === "published") renderResult(session);
    if (session.state === "rejected") { text("result-text", session.error || "Plan rejected. Nothing was created."); show("download", false); show("publish", false); }
    if (session.state === "failed") { text("result-text", session.error || "Generation failed."); show("download", false); show("publish", false); }
  }

  function renderQuestions(questions) {
    const form = $("questions-form");
    form.replaceChildren();
    for (const q of questions) {
      const fs = document.createElement("fieldset");
      const legend = document.createElement("legend");
      legend.textContent = q.text;
      fs.appendChild(legend);
      for (const opt of q.options) {
        const label = document.createElement("label");
        const input = document.createElement("input");
        input.type = "radio"; input.name = q.key; input.value = opt;
        label.append(input, ` ${opt}`);
        fs.appendChild(label);
      }
      if (q.allow_free_text) {
        const input = document.createElement("input");
        input.type = "text"; input.name = `${q.key}__text`; input.placeholder = "or type your own"; input.maxLength = 500;
        fs.appendChild(input);
      }
      form.appendChild(fs);
    }
  }

  function renderPlan(plan) {
    text("plan-summary", plan.summary);
    text("plan-source", plan.source === "claude" ? "planned by Claude" : plan.source === "cache" ? "from cache" : "offline planner");
    text("plan-count", String(plan.items.length));
    const tbody = $("plan-items").querySelector("tbody");
    tbody.replaceChildren(...plan.items.map((i) => {
      const tr = document.createElement("tr");
      for (const v of [i.path, i.category, i.purpose]) { const td = document.createElement("td"); td.textContent = v; tr.appendChild(td); }
      return tr;
    }));
    const fill = (id, items) => $(id).replaceChildren(...items.map((t) => { const li = document.createElement("li"); li.textContent = t; return li; }));
    fill("plan-tools", plan.tools); fill("plan-standards", plan.standards); fill("plan-stages", plan.pipeline_stages); fill("plan-risks", plan.risks);
  }

  function renderResult(session) {
    const a = session.artifact;
    const base = `${a.file_count} files generated for ${session.plan.spec.name} (sha256 ${a.sha256.slice(0, 12)}…).`;
    text("result-text", a.repository_url
      ? `${base} Repository created: ${a.repository_url} — clone it with git clone ${a.repository_url}.git`
      : session.error ? `${base} ${session.error}` : base);
    $("download").href = `/api/v1/sessions/${session.id}/download`;
    show("download");
    show("publish", state.publishAvailable && session.state === "generated");
    show("repo-link", Boolean(a.repository_url));
    if (a.repository_url) $("repo-link").href = a.repository_url;
  }

  $("start").addEventListener("click", async () => {
    const prompt = $("prompt").value.trim();
    if (!prompt) return;
    render(await api("/sessions", { method: "POST", body: { prompt } }));
  });

  $("answer").addEventListener("click", async () => {
    const data = new FormData($("questions-form"));
    const answers = {};
    for (const [k, v] of data.entries()) {
      if (k.endsWith("__text")) { if (v.trim()) answers[k.replace("__text", "")] = v.trim(); }
      else if (!(k in answers)) answers[k] = v;
    }
    if (!Object.keys(answers).length) return;
    render(await api(`/sessions/${state.sessionId}/answers`, { method: "POST", body: { answers } }));
  });

  const decide = (verdict) => async () => {
    const comment = $("comment").value.trim();
    render(await api(`/sessions/${state.sessionId}/decision`, { method: "POST", body: { verdict, comment, changes: {} } }));
    $("comment").value = "";
  };
  $("accept").addEventListener("click", decide("accept"));
  $("revise").addEventListener("click", decide("revise"));
  $("reject").addEventListener("click", decide("reject"));
  $("publish").addEventListener("click", async () => render(await api(`/sessions/${state.sessionId}/publish`, { method: "POST" })));
})();

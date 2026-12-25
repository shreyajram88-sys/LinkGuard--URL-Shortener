const LINKS_KEY = "linkguard.links";
const BLOCKED_KEY = "linkguard.blocked";
const EXAMPLE = "https://paypal.com@login.example.net/verify?id=8841";
const POLL_MS = 3000;
const SUMMARY_LIMIT = 100;

const $ = (selector, root = document) => root.querySelector(selector);
const form = $("#shorten");
const urlInput = $("#url");
const rows = new Map();
let filter = "active";

function read(key, fallback) {
  try {
    return JSON.parse(localStorage.getItem(key)) ?? fallback;
  } catch {
    return fallback;
  }
}

const write = (key, value) => localStorage.setItem(key, JSON.stringify(value));

async function api(path, { token, body, ...options } = {}) {
  const headers = { "Content-Type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  let response;
  try {
    response = await fetch(`/api/${path}`, { ...options, headers, body: body && JSON.stringify(body) });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error("Could not reach the server.");
  }
  if (response.status === 204) return null;
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error(data?.error?.message ?? "Something went wrong. Please try again.");
    error.status = response.status;
    error.code = data?.error?.code;
    error.reasons = data?.error?.risk?.reasons ?? [];
    throw error;
  }
  return data;
}

function make(tag, text, className) {
  const element = document.createElement(tag);
  element.textContent = text;
  if (className) element.className = className;
  return element;
}

// URL breakdown

const fullUrl = () => (urlInput.value.trim() ? $("#scheme").textContent + urlInput.value.trim() : "");

function splitScheme() {
  const match = urlInput.value.trim().match(/^(https?:\/\/)(.*)$/i);
  if (match) {
    $("#scheme").textContent = match[1].toLowerCase();
    urlInput.value = match[2];
  } else if (!urlInput.value) {
    $("#scheme").textContent = "https://";
  }
}

function parse(text) {
  try {
    return new URL(text);
  } catch {
    return null;
  }
}

function urlParts(url) {
  const secure = url.protocol === "https:";
  const parts = [[`${url.protocol}//`, secure ? "Encrypted" : "Not encrypted", secure ? "" : "bad"]];
  if (url.username) parts.push([`${url.username}${url.password && ":…"}@`, "Decoy, not the site", "bad"]);
  parts.push([url.host, "Actual host", "host"]);
  if (url.pathname !== "/") parts.push([url.pathname, "Page path", ""]);
  if (url.search) parts.push([url.search, "Parameters", ""]);
  return parts;
}

function showAnalysis(text, tone) {
  $("#analysis").className = `analysis ${tone}`;
  $("#analysis span").textContent = text;
}

let scanTimer;
let scanRequest;

function inspect() {
  clearTimeout(scanTimer);
  scanRequest?.abort();
  const text = fullUrl();
  const url = parse(text || EXAMPLE);
  $("#breakdown-title").textContent = text ? "URL breakdown" : "Example: a link in disguise";
  $("#parts").replaceChildren(...(url ? urlParts(url) : []).map(([value, meaning, tone]) => {
    const part = make("li", "", `part ${tone}`);
    const code = make("code", value);
    code.title = value;
    part.append(code, make("span", meaning));
    return part;
  }));

  if (!url) return showAnalysis("This isn't a complete link yet.", "");
  if (url.username) {
    return showAnalysis(
      `Everything before the @ is a decoy (${url.username}). The link really opens ${url.host}.`
      + (text ? " LinkGuard won't shorten it." : ""), "warn");
  }
  showAnalysis(`Opens ${url.host}. Checking for phishing…`, "");
  scanTimer = setTimeout(() => scan(text, url.host), 400);
}

async function scan(text, host) {
  scanRequest = new AbortController();
  try {
    const risk = await api("inspect", { method: "POST", body: { original_url: text }, signal: scanRequest.signal });
    const reason = risk.reasons[0] ?? "";
    if (risk.score === null) {
      showAnalysis(`Opens ${host}. ${reason || "The phishing model isn't installed, so it wasn't scored."}`, "");
    } else if (risk.action === "allow") {
      showAnalysis(`Opens ${host}. No phishing signs in the domain name (risk ${percent(risk.score)}).`, "ok");
    } else {
      const outcome = risk.action === "block" ? "It will be blocked." : "Visitors will see a warning first.";
      showAnalysis(`Risk ${percent(risk.score)}. ${reason}. ${outcome}`, risk.action === "block" ? "bad" : "warn");
    }
  } catch (error) {
    if (error.name !== "AbortError") showAnalysis(error.message, "warn");
  }
}

const percent = (score) => `${Math.round(score * 100)}/100`;

// Links table

function pill(risk) {
  if (risk.score === null) return ["Not scored", ""];
  return risk.action === "warn" ? ["Warning", "warn"] : ["Low risk", "ok"];
}

function age(iso) {
  const minutes = Math.floor((Date.now() - new Date(iso)) / 60_000);
  if (Number.isNaN(minutes)) return "–";
  if (minutes < 1) return "Just now";
  if (minutes < 60) return `${minutes}m ago`;
  if (minutes < 1440) return `${Math.floor(minutes / 60)}h ago`;
  return `${Math.floor(minutes / 1440)}d ago`;
}

function renderBreakdown(list, counts) {
  const items = Object.entries(counts).map(([name, count]) => {
    const item = document.createElement("li");
    item.append(make("span", name), make("span", count));
    return item;
  });
  list.replaceChildren(...(items.length ? items : [make("li", "No clicks yet")]));
}

function renderStats(details, stats, tracked) {
  for (const cell of details.querySelectorAll("[data-stat]")) {
    cell.textContent = stats[cell.dataset.stat].toLocaleString();
  }
  const peak = Math.max(1, ...stats.by_day.map((day) => day.clicks));
  $(".chart", details).replaceChildren(...stats.by_day.map(({ date, clicks }) => {
    const bar = make("div", "", "bar-day");
    bar.style.height = `${(clicks / peak) * 100}%`;
    bar.title = `${date}: ${clicks}`;
    return bar;
  }));
  $(".chart", details).setAttribute("aria-label", `Clicks per day, highest ${peak}, total ${stats.clicks}`);
  $(".from", details).textContent = stats.by_day[0].date;
  $(".to", details).textContent = stats.by_day.at(-1).date;
  renderBreakdown($(".devices", details), stats.devices);
  renderBreakdown($(".referrers", details), stats.referrers);

  const expires = stats.expires_at && new Date(stats.expires_at).toLocaleString();
  const state = {
    active: expires ? `Active until ${expires}` : "Active",
    expired: `Expired ${expires}`,
    disabled: "Disabled",
  }[stats.status];
  $(".state", details).textContent = tracked ? state : `${state}. Click tracking is off.`;
  $(".disable", details).hidden = stats.status === "disabled";
}

function showQr(link) {
  const dialog = $("#qr-dialog");
  const source = `/api/links/${link.code}/qr`;
  $("#qr-title").textContent = link.short_url.replace(/^https?:\/\//, "");
  $("img", dialog).src = source;
  $("img", dialog).alt = `QR code for ${link.short_url}`;
  $("#qr-save").href = source;
  $("#qr-save").download = `${link.code}.svg`;
  dialog.showModal();
}

function setIcon(button, name) {
  $("use", button).setAttribute("href", `/static/icons.svg#${name}`);
}

function createRow(link) {
  const [row, details] = $("#row-template").content.cloneNode(true).children;
  const entry = { link, row, details, status: "active", clicks: 0, tracked: link.track_clicks ?? true };
  $(".short", row).href = link.short_url;
  $(".short", row).textContent = link.short_url.replace(/^https?:\/\//, "");
  $(".short", row).title = link.short_url;
  $(".target", row).textContent = link.original_url;
  $(".target", row).title = link.original_url;
  const [label, tone] = pill(link.risk);
  $(".pill", row).textContent = label;
  if (tone) $(".pill", row).classList.add(tone);
  $(".reasons", details).append(...link.risk.reasons.map((reason) => make("li", reason)));

  $(".qr", row).addEventListener("click", () => showQr(link));

  const copy = $(".copy", row);
  copy.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(link.short_url);
      setIcon(copy, "check");
      copy.title = "Copied";
    } catch {
      copy.title = "Copy failed";
    }
    setTimeout(() => {
      setIcon(copy, "copy");
      copy.title = "Copy";
    }, 1500);
  });

  const toggle = $(".toggle", row);
  toggle.addEventListener("click", () => {
    details.hidden = !details.hidden;
    toggle.setAttribute("aria-expanded", String(!details.hidden));
    refreshDetails(entry);
  });

  $(".disable", details).addEventListener("click", async () => {
    if (!confirm("Disable this link? This cannot be undone.")) return;
    try {
      await api(`links/${link.code}`, { method: "DELETE", token: link.manage_token });
      await refresh();
    } catch (error) {
      $(".state", details).textContent = error.message;
    }
  });

  rows.set(link.code, entry);
  return [row, details];
}

async function refreshDetails({ link, details, tracked }) {
  if (details.hidden) return;
  try {
    renderStats(details, await api(`links/${link.code}/stats`, { token: link.manage_token }), tracked);
  } catch (error) {
    $(".state", details).textContent = error.message;
  }
}

function renderTable() {
  const query = $("#search").value.trim().toLowerCase();
  let visible = 0;
  for (const { link, row, details, status, clicks, tracked } of rows.values()) {
    const text = `${link.short_url} ${link.original_url}`.toLowerCase();
    const show = (status === "active") === (filter === "active") && text.includes(query);
    row.hidden = !show;
    if (!show) {
      details.hidden = true;
      $(".toggle", row).setAttribute("aria-expanded", "false");
    }
    visible += show;
    row.classList.toggle("inactive", status !== "active");
    $(".clicks", row).textContent = tracked ? clicks.toLocaleString() : "Off";
    $(".created", row).textContent = age(link.created_at);
  }
  $("#empty").textContent = visible ? ""
    : query ? "No links match your search."
    : filter === "active" ? "Links you shorten in this browser will show up here." : "No expired or disabled links.";

  const entries = [...rows.values()];
  $("#total-clicks").textContent = entries.reduce((sum, entry) => sum + entry.clicks, 0).toLocaleString();
  $("#active-links").textContent = entries.filter((entry) => entry.status === "active").length;
  $("#threats").textContent = entries.filter((entry) => entry.link.risk.action === "warn").length + read(BLOCKED_KEY, 0);
}

async function refresh() {
  try {
    const status = await api("status");
    $("#version").textContent = `v${status.version}`;
    $("#version").hidden = false;
    const modelReady = status.model_version !== null;
    $("#scan-state").classList.toggle("on", modelReady);
    $("#scan-state span").textContent = modelReady ? "Phishing scan on" : "Phishing scan unavailable";
    $("#redirect-time").textContent = status.average_redirect_ms === null ? "–" : `${status.average_redirect_ms} ms`;

    const keys = [...rows.values()].map(({ link }) => ({ code: link.code, manage_token: link.manage_token }));
    for (let start = 0; start < keys.length; start += SUMMARY_LIMIT) {
      const batch = keys.slice(start, start + SUMMARY_LIMIT);
      const { links } = await api("links/summary", { method: "POST", body: { links: batch } });
      for (const { code, status: linkStatus, clicks, track_clicks: tracked } of links) {
        Object.assign(rows.get(code), { status: linkStatus, clicks, tracked });
      }
    }
  } catch {
    // keep the last known numbers, the next poll tries again
  }
  renderTable();
  await Promise.all([...rows.values()].map(refreshDetails));
}

async function poll() {
  if (!document.hidden) await refresh();
  setTimeout(poll, POLL_MS);
}

// Form

function showError(error) {
  $("#error").replaceChildren(error.message);
  if (error.reasons?.length) {
    const list = document.createElement("ul");
    list.append(...error.reasons.map((reason) => make("li", reason)));
    $("#error").append(list);
  }
  $("#error").hidden = false;
}

function expiryValue() {
  const choice = $("#expiry").value;
  if (!choice) return null;
  if (choice !== "custom") return new Date(Date.now() + choice * 3600_000).toISOString();
  if (!$("#expires-at").value) throw new Error("Choose an expiry date and time.");
  return new Date($("#expires-at").value).toISOString();
}

function passwordValue() {
  if (!$("#use-password").checked) return null;
  if ($("#password").value.length < 4) throw new Error("Use a password of at least 4 characters.");
  return $("#password").value;
}

function syncOptions() {
  $("#expires-at").hidden = $("#expiry").value !== "custom";
  $("#password").hidden = !$("#use-password").checked;
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  $("#error").hidden = true;
  const submit = $(".submit");
  submit.disabled = true;
  try {
    if (!fullUrl()) throw new Error("Enter a link to shorten.");
    const link = await api("links", {
      method: "POST",
      body: {
        original_url: fullUrl(),
        alias: $("#alias").value.trim() || null,
        expires_at: expiryValue(),
        password: passwordValue(),
        track_clicks: $("#track").checked,
      },
    });
    write(LINKS_KEY, [link, ...read(LINKS_KEY, [])]);
    $("#links").prepend(...createRow(link));
    form.reset();
    syncOptions();
    splitScheme();
    inspect();
    setFilter("active");
    $("#links-title").scrollIntoView({ block: "start" });
  } catch (error) {
    if (error.code === "url_blocked") write(BLOCKED_KEY, read(BLOCKED_KEY, 0) + 1);
    showError(error);
    renderTable();
  } finally {
    submit.disabled = false;
  }
});

function setFilter(value) {
  filter = value;
  for (const button of document.querySelectorAll("[data-filter]")) {
    button.setAttribute("aria-pressed", String(button.dataset.filter === value));
  }
  renderTable();
}

for (const button of document.querySelectorAll("[data-filter]")) {
  button.addEventListener("click", () => setFilter(button.dataset.filter));
}
$("#search").addEventListener("input", renderTable);
$("#expiry").addEventListener("change", syncOptions);
$("#use-password").addEventListener("change", syncOptions);
urlInput.addEventListener("input", () => {
  splitScheme();
  inspect();
});
$("#paste").addEventListener("click", async () => {
  try {
    urlInput.value = await navigator.clipboard.readText();
    splitScheme();
    inspect();
  } catch {
    // clipboard access was refused, typing or Ctrl+V still works
  }
  urlInput.focus();
});

$("#alias-host").textContent = `${location.host}/`;
for (const link of read(LINKS_KEY, [])) $("#links").append(...createRow(link));
syncOptions();
splitScheme();
inspect();
renderTable();
poll();

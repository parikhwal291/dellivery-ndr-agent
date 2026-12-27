"use strict";
const el = id => document.getElementById(id);
const reasons = {
  CUSTOMER_NOT_REACHABLE: "Customer unreachable",
  ADDRESS_ISSUE: "Address issue",
  FUTURE_DELIVERY_REQUESTED: "Future delivery requested",
  CUSTOMER_REFUSED: "Customer refused",
  COD_NOT_READY: "Cash on delivery unavailable",
};
const states = {
  new: "Imported", waiting: "Waiting", confirming: "Confirming", pending: "Verifying with TMS",
  handoff: "Desk review", resolved: "Resolved", closed: "Closed", blocked: "Opted out",
};
const senders = { customer: "Customer", agent: "Assistant", operator: "Delivery desk" };
const when = new Intl.DateTimeFormat("en-IN", {dateStyle: "short", timeStyle: "short", timeZone: "Asia/Kolkata"});
let page = 1, selected = null, selectedCase = null, timer = null, signedIn = false;
let refreshRequest = null, mutating = false;
let demoToken = null;

function node(tag, text, className) {
  const item = document.createElement(tag);
  if (text !== undefined) item.textContent = text;
  if (className) item.className = className;
  return item;
}
function notice(text, error = false) {
  el("notice").textContent = text;
  el("notice").toggleAttribute("data-error", error);
}
for (const [key, label] of Object.entries(reasons)) {
  const option = node("option", label);
  option.value = key;
  el("reason").append(option);
}

async function api(path, options = {}) {
  const demo = options.startDemo || Boolean(demoToken);
  const headers = {"X-Desk-Request": "1"};
  if (options.method) headers["Content-Type"] = "application/json";
  if (demoToken) headers["X-Demo-Desk"] = demoToken;
  const response = await fetch((demo ? "/api/demo-desk/" : "/api/ops/") + path, {
    credentials: demo ? "omit" : "same-origin", cache: "no-store", method: options.method || "GET",
    signal: options.signal, headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
  });
  if (response.status === 204) return null;
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(typeof data.detail === "string" ? data.detail : "Could not complete the request.");
    error.status = response.status;
    throw error;
  }
  return data;
}

function view(active) {
  if (!active) demoToken = null;
  el("demo-info").hidden = !demoToken;
  signedIn = active;
  el("login").hidden = active;
  el("logout").hidden = !active;
  el("desk").hidden = !active;
  if (!active) {
    cancelRefresh();
    selected = null;
    selectedCase = null;
    page = 1;
    el("reply-text").value = "";
    for (const id of ["cases", "metrics", "messages", "events"]) el(id).replaceChildren();
    drawCase(null);
  }
}

function drawList(data) {
  const metrics = data.metrics;
  const labels = [
    ["Contacted", metrics.contacted], ["Replied", metrics.replied], ["Resolved", metrics.resolved],
    ["Provisional rescue", metrics.rescued_pct === null ? "—" : metrics.rescued_pct + "%"],
    ["Median resolution", metrics.median_minutes === null ? "—" : Math.round(metrics.median_minutes) + " min"],
  ];
  el("metrics").replaceChildren(...labels.map(([label, value]) => {
    const tile = node("div");
    tile.append(node("dt", label), node("dd", value));
    return tile;
  }));
  el("period").textContent = "Last " + (el("days").value === "1" ? "24 hours" : el("days").value + " days") +
    " · metrics across all reasons and statuses";
  const list = el("cases");
  const focused = document.activeElement?.dataset.case;
  list.replaceChildren();
  for (const item of data.cases) {
    const row = node("tr", undefined, item.id === selected ? "current" : "");
    const tracking = node("td");
    const button = node("button", item.awb);
    button.dataset.case = item.id;
    button.setAttribute("aria-pressed", item.id === selected);
    button.addEventListener("click", () => {
      if (mutating) return;
      if (selected !== item.id) {
        selected = item.id;
        el("reply-text").value = "";
        drawCase(null);
      }
      if (!selectedCase) el("case-summary").textContent = "Loading conversation…";
      refresh({showConversation: true});
    });
    tracking.append(button, node("small", item.brand + " · " + when.format(new Date(item.attempted_at))));
    row.append(tracking, node("td", reasons[item.reason_code] || item.reason_code),
      node("td", (states[item.state] || item.state) + (item.owned && item.state === "pending" ? " · Desk" : "")));
    list.append(row);
    if (focused === item.id) button.focus({preventScroll: true});
  }
  if (!data.cases.length) {
    const row = node("tr"), message = node("td", "No cases match these filters.");
    message.colSpan = 3;
    row.append(message);
    list.append(row);
  }
  el("page").textContent = "Page " + page;
  el("previous").disabled = page <= 1;
  el("next").disabled = !data.more;
}

function drawCase(data) {
  selectedCase = data;
  el("case-summary").textContent = data
    ? data.awb + " · " + (states[data.state] || data.state) + (data.language ? " · " + data.language : "")
    : "Select a shipment to see its messages and timeline.";
  el("actions").hidden = !data?.active;
  el("takeover").hidden = Boolean(data?.owned);
  el("copy").hidden = !data?.chat_path;
  el("simulate-stop").hidden = !demoToken || !data?.active;
  el("owned").hidden = !(data?.active && data.owned);
  el("reply").hidden = !(data?.active && data.owned);
  if (data && el("reply").hidden) el("reply-text").value = "";
  el("case-content").hidden = !data;
  if (!data) return;
  el("messages").replaceChildren(...data.messages.map(message => {
    const bubble = node("article", undefined, "message " + message.sender);
    const meta = node("div");
    meta.append(node("strong", senders[message.sender]), node("time", when.format(new Date(message.created_at))));
    bubble.append(meta, node("div", message.text));
    return bubble;
  }));
  if (!data.messages.length) el("messages").append(node("p", "No messages yet."));
  el("events").replaceChildren(...data.events.map(event => node("li",
    when.format(new Date(event.occurred_at)) + " · Attempt " + event.attempt_no + " · " +
    event.event_code.replaceAll("_", " "))));
}

function cancelRefresh() {
  clearTimeout(timer);
  refreshRequest?.abort();
  refreshRequest = null;
}
async function refresh({announcement = "", showConversation = false} = {}) {
  cancelRefresh();
  if (!signedIn || document.hidden || mutating) return;
  const request = refreshRequest = new AbortController();
  const target = selected;
  const params = new URLSearchParams({
    state: el("state").value, reason: el("reason").value, days: el("days").value, page,
  });
  try {
    const [list, detail] = await Promise.all([
      api("cases?" + params, {signal: request.signal}),
      target ? api("cases/" + target, {signal: request.signal}) : null,
    ]);
    if (refreshRequest !== request || document.hidden) return;
    drawList(list);
    drawCase(detail);
    notice(announcement);
    if (showConversation && detail && matchMedia("(max-width: 900px)").matches) {
      el("detail-title").focus();
    }
  } catch (error) {
    if (error.name === "AbortError" || refreshRequest !== request) return;
    if (error.status === 401) view(false);
    if (error.status === 404) { selected = null; drawCase(null); }
    if (showConversation && selected && !selectedCase) {
      el("case-summary").textContent = "Could not load the conversation. Select the shipment to retry.";
    }
    notice(error.message, true);
  } finally {
    if (refreshRequest === request) {
      refreshRequest = null;
      if (signedIn && !document.hidden) timer = setTimeout(refresh, 30000);
    }
  }
}

async function mutate(button, action) {
  if (mutating) return;
  mutating = true;
  cancelRefresh();
  button.disabled = true;
  try {
    await action();
  } catch (error) {
    if (error.status === 401 && signedIn) view(false);
    notice(error.message, true);
  } finally {
    mutating = false;
    button.disabled = false;
    if (signedIn && !document.hidden) timer = setTimeout(refresh, 30000);
  }
}

el("try-demo").addEventListener("click", async event => {
  await mutate(event.currentTarget, async () => {
    const session = await api("start", {method: "POST", startDemo: true});
    demoToken = session.token;
    el("password").value = "";
    view(true);
  });
  if (signedIn) refresh();
});
el("login").addEventListener("submit", async event => {
  event.preventDefault();
  await mutate(event.submitter, async () => {
    await api("login", {method: "POST", body: {password: el("password").value}});
    view(true);
  });
  el("password").value = "";
  if (signedIn) refresh();
});
el("logout").addEventListener("click", event => mutate(event.currentTarget, async () => {
  await api("logout", {method: "POST"});
  view(false);
  notice("Signed out.");
}));
el("refresh").addEventListener("click", () => refresh({announcement: "Cases refreshed."}));
for (const id of ["state", "reason", "days"]) el(id).addEventListener("change", () => { page = 1; refresh(); });
el("previous").addEventListener("click", () => { page--; refresh(); });
el("next").addEventListener("click", () => { page++; refresh(); });

function sendAction(button, verb, body) {
  const target = selected;
  if (!target || !selectedCase?.active || mutating) return;
  let sent = false;
  return mutate(button, async () => {
    await api("cases/" + target + "/" + verb, {method: "POST", body});
    sent = true;
  }).then(() => {
    if (sent) refresh({announcement: verb === "stop" ? "Customer opted out. Replies blocked." :
      verb === "reply" ? (demoToken ? "Demo reply saved." : "Reply sent.") : "You took over this case."});
    return sent;
  });
}
el("takeover").addEventListener("click", event => sendAction(event.currentTarget, "takeover"));
el("simulate-stop").addEventListener("click", event => {
  if (demoToken) sendAction(event.currentTarget, "stop");
});
el("template").addEventListener("change", () => {
  const writing = el("template").value === "";
  el("reply-field").hidden = !writing;
  el("reply-text").required = writing;
});
el("reply").addEventListener("submit", async event => {
  event.preventDefault();
  const template = el("template").value;
  const field = el("reply-text");
  const message = field.value;
  if (await sendAction(event.submitter, "reply", template ? {template} : {text: message})) {
    if (!template && field.value === message) field.value = "";
  }
});
el("copy").addEventListener("click", async () => {
  try {
    if (!selectedCase?.chat_path) return;
    await navigator.clipboard.writeText(new URL(selectedCase.chat_path, location.origin).href);
    notice("Private link copied.");
  } catch {
    notice("Clipboard unavailable. Allow clipboard access and try again.", true);
  }
});
document.addEventListener("visibilitychange", () => document.hidden ? cancelRefresh() : refresh());
api("session").then(() => { view(true); refresh(); }).catch(error => {
  view(false);
  notice(error.status === 401 ? "" : error.message, error.status !== 401);
});

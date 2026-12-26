"use strict";
const el = id => document.getElementById(id);
const reason = el("reason"), language = el("language"), input = el("message"), brand = el("demo-brand");
const scenarios = {
  CUSTOMER_NOT_REACHABLE: ["Delivery attempted", "We couldn't reach you. Tell us when to try again."],
  FUTURE_DELIVERY_REQUESTED: ["Choose another day", "Pick a date and time for your next delivery."],
  COD_NOT_READY: ["Payment options", "Change the payment method or choose a different time."],
  ADDRESS_ISSUE: ["Check your address", "Help the courier find the right place."],
  CUSTOMER_REFUSED: ["Check your order", "Tell us if you still want to receive this parcel."]
};
const words = {
  en: ["Yes", "No", "Pay online", "Return it", "Morning", "Afternoon", "Evening", "Type a message…", "Ask a person", "Human please", "Today", "Type STOP to opt out", "Private detail hidden", "Yes, I want it"],
  hi: ["हाँ", "नहीं", "ऑनलाइन भुगतान", "वापस ले जाइए", "सुबह", "दोपहर", "शाम", "संदेश लिखें…", "टीम से बात करें", "एजेंट से बात करें", "आज", "संदेश रोकने के लिए STOP लिखें", "निजी जानकारी छिपाई गई", "हाँ चाहिए"],
  hinglish: ["Haan", "Nahi", "UPI link bhej do", "Wapas le jao", "Subah", "Dopahar", "Shaam", "Message likhein…", "Team se baat karein", "Agent se baat karni hai", "Aaj", "Messages rokne ke liye STOP likhein", "Private detail chhupayi gayi", "Haan chahiye"],
  ta: ["ஆம்", "இல்லை", "ஆன்லைனில் செலுத்தலாமா?", "திருப்பி அனுப்புங்கள்", "காலை", "மதியம்", "மாலை", "செய்தி எழுதவும்…", "குழுவிடம் பேசவும்", "மனிதரிடம் பேச வேண்டும்", "இன்று", "நிறுத்த STOP என அனுப்பவும்", "தனிப்பட்ட தகவல் மறைக்கப்பட்டது", "பார்சல் வேண்டும்"]
};
const states = {waiting:"Delivery support", confirming:"Awaiting confirmation", resolved:"Update verified",
  pending:"Checking your update", handoff:"With the delivery desk", closed:"Chat closed", blocked:"Opted out"};
const activity = {
  en: {loading: "Loading conversation…", sending: "Sending message…"},
  hi: {loading: "बातचीत लोड हो रही है…", sending: "संदेश भेजा जा रहा है…"},
  hinglish: {loading: "Chat load ho rahi hai…", sending: "Message bheja ja raha hai…"},
  ta: {loading: "உரையாடல் ஏற்றப்படுகிறது…", sending: "செய்தி அனுப்பப்படுகிறது…"},
};
const fragment = location.hash.slice(1);
if (fragment) {
  sessionStorage.removeItem("delivery.chat");
  history.replaceState(null, "", location.pathname);
}
let token = fragment || sessionStorage.getItem("delivery.chat") || "";
const privateChat = Boolean(fragment) || token.startsWith("private.");
let data, busy = false, timer, local = new Map();
el("settings").hidden = el("restart").hidden = privateChat;
el("mode").textContent = privateChat ? "Private chat" : "Demo · fictional details only";
if (privateChat) {
  el("title").textContent = "Your parcel";
  el("description").textContent = "Checking your private link…";
}
function updateControls() {
  const ended = !data || ["blocked","closed","resolved"].includes(data.state);
  for (const control of document.querySelectorAll("button,select,input")) control.disabled = busy;
  input.disabled = el("send").disabled = busy || ended;
  el("desk").disabled = busy || ended || ["pending","handoff"].includes(data.state);
  language.disabled = busy || ended || ["pending","handoff"].includes(data.state);
  el("refresh").disabled = busy;
  el("stop").hidden = ended;
}
async function request(path, body) {
  const headers = {"Content-Type":"application/json"};
  if (token) headers["X-Chat-Token"] = token;
  const response = await fetch("/api/chat/" + path, {
    method: body ? "POST" : "GET", body: JSON.stringify(body), headers, cache:"no-store", redirect:"error"
  });
  if (!response.ok) throw new Error(String(response.status));
  return response.json();
}
function quickReplies(w) {
  if (data.state === "confirming") return [w[0], w[1]];
  if (data.state !== "waiting") return [];
  if (data.topic === "reattempt") return data.needs_slot ? w.slice(4,7) : data.dates;
  if (data.topic === "address" || data.reason === "ADDRESS_ISSUE")
    return !privateChat && data.messages.length === 1 ? ["600001"] : [];
  if (data.reason === "CUSTOMER_REFUSED") return [w[13], w[3]];
  if (data.reason === "COD_NOT_READY") return data.prepaid === false ? data.dates : [w[2], ...data.dates];
  if (data.reason === "FUTURE_DELIVERY_REQUESTED") return data.dates;
  return [w[13], w[3]];
}
function node(tag, cls, text) {
  const n = document.createElement(tag);
  n.className = cls;
  n.textContent = text;
  return n;
}
function render({followLatest = false} = {}) {
  const w = words[data.language], thread = el("thread");
  const scrollTop = thread.scrollTop;
  const nearLatest = thread.scrollHeight - thread.clientHeight - scrollTop <= 24;
  language.value = data.language;
  for (const option of language.options) option.disabled = data.languages ? !data.languages.includes(option.value) : false;
  if (data.brand) brand.value = data.brand;
  reason.value = data.reason;
  [el("title").textContent, el("description").textContent] = scenarios[data.reason];
  el("status").textContent = states[data.state] || "Delivery support";
  el("stop").textContent = w[11];
  el("desk").querySelector("span").textContent = w[8];
  input.placeholder = w[7];
  thread.lang = data.language === "hinglish" ? "hi-Latn" : data.language;
  thread.replaceChildren();
  let previousDay;
  for (const m of data.messages) {
    const date = new Date(m.time);
    const day = date.toLocaleDateString();
    if (day !== previousDay) {
      thread.append(node("div","date",day === new Date().toLocaleDateString() ? w[10] : day));
      previousDay = day;
    }
    const shown = local.get(m.id) ?? (m.sender !== "operator" && m.text.startsWith("[") ? w[12] : m.text);
    const bubble = node("div", "bubble" + (m.sender === "customer" ? " mine" : ""), shown);
    const time = node("time", "", date.toLocaleTimeString([], {hour:"2-digit",minute:"2-digit"}));
    time.dateTime = m.time;
    if (m.sender === "operator") time.prepend("Delivery desk · ");
    bubble.append(time);
    thread.append(bubble);
  }
  el("actions").replaceChildren();
  for (const value of quickReplies(w)) {
    const button = node("button", "", value);
    button.onclick = () => send(value);
    el("actions").append(button);
  }
  thread.scrollTop = followLatest || nearLatest ? thread.scrollHeight : scrollTop;
}
function schedule() {
  clearTimeout(timer);
  if (document.hidden || !data || !token || !data.next_check) return;
  // Wake only for a known deadline. The manual refresh also retrieves desk replies.
  const due = Date.parse(data.next_check) - Date.now();
  if (due > -5000) timer = setTimeout(refresh, Math.max(1000, due + 2500));
}
async function run(action, {sending = false} = {}) {
  if (busy) return;
  busy = true;
  clearTimeout(timer);
  updateControls();
  const labels = activity[data?.language || language.value] || activity.en;
  el("feedback").textContent = sending ? labels.sending : labels.loading;
  try {
    await action();
    el("feedback").textContent = "";
    render({followLatest: sending});
  } catch (error) {
    const unavailable = ["403","410"].includes(error.message);
    const stale = error.message === "409";
    el("feedback").textContent = unavailable ? "This link is invalid or expired. Please request a new chat." :
      stale ? "This chat changed. Refresh and check the latest question." :
      error.message === "429" ? "Too many demo chats. Try again in a minute." :
      "Connection interrupted. Refresh to check the chat before trying again.";
    data = null;
    el("actions").replaceChildren();
  } finally {
    busy = false;
    updateControls();
    schedule();
  }
}
function remember() {
  sessionStorage.setItem("delivery.chat", token);
}
function refresh() {
  return run(async () => {
    if (!token) {
      const args = new URLSearchParams({reason:reason.value, language:language.value, brand:brand.value});
      const preview = await request("preview?" + args);
      data = {reason:reason.value, language:preview.language, brand:brand.value, state:"waiting", dates:preview.dates,
        languages:preview.languages, prepaid:preview.prepaid,
        messages:[{text:preview.opening, time:new Date().toISOString(), sender:"agent"}]};
    } else {
      data = await request("history", {});
      remember();
    }
  });
}
async function send(text) {
  if (!text.trim() || !data || busy) return;
  await run(async () => {
    if (!token) {
      data = await request("demo", {reason:data.reason, language:data.language, brand:data.brand});
      token = data.token;
      remember();
    }
    const last = data.messages.at(-1)?.id;
    data = await request("messages", {text, version:data.version});
    const added = data.messages.slice(data.messages.findIndex(m => m.id === last) + 1);
    const own = added.filter(m => m.sender === "customer");
    if (own.length === 1) local.set(own[0].id, text);
    input.value = "";
    if (data.state === "blocked") local.clear();
  }, {sending: true});
  if (!input.disabled && matchMedia("(pointer:fine)").matches) input.focus();
}
function reset() {
  sessionStorage.removeItem("delivery.chat");
  token = "";
  data = null;
  local.clear();
  input.value = "";
  el("thread").replaceChildren();
  el("actions").replaceChildren();
  refresh();
}
el("composer").onsubmit = e => {e.preventDefault(); send(input.value.trim());};
el("desk").onclick = () => send(words[data.language][9]);
el("refresh").onclick = refresh;
el("restart").onclick = reset;
reason.onchange = reset;
brand.onchange = reset;
language.onchange = () => token ? send(({en:"English",hi:"Hindi",hinglish:"Hinglish",ta:"Tamil"})[language.value]) : refresh();
document.addEventListener("visibilitychange", () => {
  if (document.hidden) clearTimeout(timer);
  else if (token && !busy && data && !["blocked","closed","resolved"].includes(data.state)) refresh();
});
refresh();

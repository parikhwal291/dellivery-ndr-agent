"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");

const settle = () => new Promise(resolve => setImmediate(resolve));
const response = data => ({ok: true, json: async () => data});

function browser(script, mocks) {
  const elements = new Map();
  const create = () => ({
    value: "", options: [], children: [], dataset: {}, events: new Map(),
    scrollTop: 0, scrollHeight: 0, clientHeight: 100, focusCount: 0,
    append(...children) { this.children.push(...children); },
    replaceChildren(...children) { this.children = children; },
    prepend() {}, setAttribute() {}, toggleAttribute() {},
    querySelector() { return create(); },
    addEventListener(event, handler) { this.events.set(event, handler); },
    focus() { this.focusCount++; },
  });
  const element = id => {
    if (!elements.has(id)) elements.set(id, create());
    return elements.get(id);
  };
  vm.runInNewContext(fs.readFileSync(script, "utf8"), {
    document: {
      getElementById: element, createElement: create, querySelectorAll: () => [], addEventListener() {},
      hidden: false,
    },
    AbortController, URLSearchParams, setTimeout() {}, clearTimeout() {},
    matchMedia: () => ({matches: true}), ...mocks,
  });
  return element;
}

test("chat keeps the reading position on refresh and follows the latest message on send", async () => {
  const snapshot = {
    reason: "FUTURE_DELIVERY_REQUESTED", language: "en", state: "waiting",
    messages: [{id: "1", sender: "agent", text: "Choose a date", time: "2026-12-26T08:00:00Z"}],
    dates: ["26/12"], version: 1,
  };
  let finishSend;
  const element = browser("web/chat.js", {
    location: {hash: ""}, sessionStorage: {getItem: () => "demo.example", setItem() {}},
    fetch(path) {
      if (path.endsWith("/messages")) return new Promise(resolve => { finishSend = resolve; });
      return Promise.resolve(response(snapshot));
    },
  });
  await settle();
  const thread = element("thread");
  thread.scrollHeight = 500;
  thread.scrollTop = 80;
  await element("refresh").onclick();
  assert.equal(thread.scrollTop, 80);

  element("actions").children[0].onclick();
  assert.equal(element("feedback").textContent, "Sending message…");
  finishSend(response({...snapshot, messages: [...snapshot.messages,
    {id: "2", sender: "customer", text: "26/12", time: "2026-12-26T08:01:00Z"}]}));
  await settle();
  assert.equal(thread.scrollTop, thread.scrollHeight);
});

test("switching the demo brand updates language options and hides disallowed prepaid", async () => {
  const brands = [];
  const element = browser("web/chat.js", {
    location: {hash: ""}, sessionStorage: {getItem: () => "", removeItem() {}},
    async fetch(path) {
      const profile = new URL(path, "http://localhost").searchParams.get("brand");
      brands.push(profile);
      const formal = profile === "formal";
      return response({opening: "Choose another time", language: "en", dates: ["26/12"],
                       languages: formal ? ["en", "hi"] : ["en", "hi", "ta"], prepaid: !formal});
    },
  });
  element("reason").value = "COD_NOT_READY";
  element("language").options = [{value: "en"}, {value: "hi"}, {value: "ta"}];
  await settle();
  assert.deepEqual(element("actions").children.map(button => button.textContent), ["Pay online", "26/12"]);

  element("demo-brand").value = "formal";
  element("demo-brand").onchange();
  await settle();
  assert.equal(brands.at(-1), "formal");
  assert.equal(element("language").options[2].disabled, true);
  assert.deepEqual(element("actions").children.map(button => button.textContent), ["26/12"]);
});

test("selecting a desk case on a narrow screen opens its detail and preserves a draft on reselection", async () => {
  const fixture = {id: "case-1", awb: "DEMO", brand: "Example", attempted_at: "2026-12-26T08:00:00Z",
                   reason_code: "FUTURE_DELIVERY_REQUESTED", state: "handoff"};
  const detail = {...fixture, owned: true, active: true, events: [], messages: []};
  const element = browser("web/ops.js", {
    async fetch(path) {
      if (path.endsWith("/session")) return response({signed_in: true});
      if (path.includes("/cases?")) return response({cases: [fixture], metrics: {}});
      assert.ok(path.endsWith("/cases/case-1"));
      return response(detail);
    },
  });
  const chooseCase = () => element("cases").children[0].children[0].children[0].events.get("click")();
  await settle();
  assert.equal(element("detail-title").focusCount, 0);
  chooseCase();
  assert.equal(element("case-summary").textContent, "Loading conversation…");
  await settle();
  assert.equal(element("detail-title").focusCount, 1);
  assert.match(element("case-summary").textContent, /DEMO/);

  element("reply-text").value = "I’m checking the address.";
  chooseCase();
  await settle();
  assert.equal(element("reply-text").value, "I’m checking the address.");
});

"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");

test("the desk cancels refresh while hidden and refreshes when visible", async () => {
  const calls = [];
  const timers = new Map();
  const elements = new Map();
  const events = new Map();
  const element = () => ({
    value: "7", append() {}, replaceChildren() {}, toggleAttribute() {}, addEventListener() {},
  });
  const document = {
    hidden: false,
    createElement: element,
    getElementById(id) {
      if (!elements.has(id)) elements.set(id, element());
      return elements.get(id);
    },
    addEventListener(name, callback) { events.set(name, callback); },
  };
  let sequence = 0;
  const response = data => ({ok: true, json: async () => data});
  let pending = null;
  let blockNextList = false;
  const context = {
    document, AbortController, URLSearchParams,
    setTimeout(fn, ms) { assert.equal(ms, 30000); timers.set(++sequence, fn); return sequence; },
    clearTimeout(id) { timers.delete(id); },
    async fetch(path, options) {
      calls.push(path);
      if (path.endsWith("/session")) return response({signed_in: true});
      if (blockNextList) {
        pending = options.signal;
        await new Promise((resolve, reject) => pending.addEventListener("abort", () => {
          reject(Object.assign(new Error("Aborted"), {name: "AbortError"}));
        }));
      }
      return response({cases: [], metrics: {rescued_pct: null, median_minutes: null}});
    },
  };
  vm.runInNewContext(fs.readFileSync("web/ops.js", "utf8"), context);
  const settle = () => new Promise(resolve => setImmediate(resolve));
  await settle();
  assert.equal(calls.length, 2);
  assert.equal(timers.size, 1);

  document.hidden = true;
  events.get("visibilitychange")();
  assert.equal(timers.size, 0);
  await settle();
  assert.equal(calls.length, 2);

  blockNextList = true;
  document.hidden = false;
  events.get("visibilitychange")();
  assert.equal(calls.length, 3);
  document.hidden = true;
  events.get("visibilitychange")();
  assert.equal(pending.aborted, true);
  await settle();
  assert.equal(timers.size, 0);

  blockNextList = false;
  document.hidden = false;
  events.get("visibilitychange")();
  await settle();
  assert.equal(calls.length, 4);
  assert.equal(timers.size, 1);
});

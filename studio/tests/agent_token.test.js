const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const { test } = require("node:test");

const source = fs.readFileSync("studio/static/agent-token.js", "utf8");

function boot({ href = "http://studio.local/", stored = null } = {}) {
  const storage = new Map(stored ? [["h3-studio-token", stored]] : []);
  const calls = [];
  const replaced = [];
  const context = {
    URL,
    Headers,
    sessionStorage: {
      getItem: (key) => (storage.has(key) ? storage.get(key) : null),
      setItem: (key, value) => storage.set(key, value),
    },
    window: {
      location: { href, origin: new URL(href).origin },
      history: { replaceState: (_state, _title, url) => replaced.push(url) },
      fetch: async (input, init) => {
        calls.push({ input, init });
        return { ok: true, json: async () => ({}) };
      },
    },
  };
  context.window.fetch = context.window.fetch.bind(context.window);
  vm.runInNewContext(source, context);
  return { calls, storage, replaced, fetch: context.window.fetch };
}

const authOf = (call) => new Headers(call.init?.headers || {}).get("Authorization");

test("a token in the address is stored for this tab and removed from the address bar", () => {
  const { storage, replaced } = boot({ href: "http://studio.local/?token=abc123&keep=1" });
  assert.equal(storage.get("h3-studio-token"), "abc123");
  assert.equal(replaced.length, 1);
  assert.equal(replaced[0], "http://studio.local/?keep=1");
});

test("same-origin API calls carry the stored token", async () => {
  const { fetch, calls } = boot({ stored: "abc123" });
  await fetch("/api/jobs");
  await fetch("http://studio.local/api/gallery");
  assert.equal(calls.length, 2);
  assert.equal(authOf(calls[0]), "Bearer abc123");
  assert.equal(authOf(calls[1]), "Bearer abc123");
});

test("other origins and non-API paths are left alone", async () => {
  const { fetch, calls } = boot({ stored: "abc123" });
  await fetch("http://elsewhere.example/api/jobs");
  await fetch("/static/app.css");
  assert.equal(calls.length, 2);
  for (const call of calls) assert.equal(authOf(call), null);
});

test("without a token nothing is added to the request", async () => {
  const { fetch, calls } = boot();
  await fetch("/api/jobs");
  assert.equal(authOf(calls[0]), null);
});

test("an existing Authorization header is never overwritten", async () => {
  const { fetch, calls } = boot({ stored: "abc123" });
  await fetch("/api/jobs", { headers: { Authorization: "Bearer mine" } });
  assert.equal(authOf(calls[0]), "Bearer mine");
});

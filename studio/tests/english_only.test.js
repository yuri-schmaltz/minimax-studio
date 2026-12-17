const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const { test } = require("node:test");

const STATIC = "studio/static";
const source = fs.readFileSync(`${STATIC}/i18n.js`, "utf8");

function boot() {
  const window = {};
  const document = {
    addEventListener() {},
    querySelectorAll: () => [],
    querySelector: () => null,
    getElementById: () => null,
    documentElement: {},
    dispatchEvent() {},
  };
  const context = {
    window,
    document,
    // A Turkish preference must not change anything: the Studio ships English only.
    localStorage: { getItem: () => "tr", setItem() {} },
    navigator: { languages: ["tr-TR"], language: "tr-TR" },
    CustomEvent: function CustomEvent() {},
  };
  vm.runInNewContext(source, context);
  return window;
}

test("the Studio ships one language and ignores stored or browser preferences", () => {
  const window = boot();
  assert.deepEqual(Object.keys(window.H3_I18N), ["en"]);
  assert.equal(window.h3Lang(), "en");
  assert.equal(typeof window.setH3Lang, "undefined");
});

test("strings resolve in English and an unknown key falls back to the key", () => {
  const window = boot();
  assert.equal(window.t("prod.ready"), "Ready");
  assert.equal(window.t("sec"), "s");
  assert.equal(window.t("nope.missing"), "nope.missing");
});

test("no English string carries Turkish characters", () => {
  const { en } = boot().H3_I18N;
  for (const [key, value] of Object.entries(en)) {
    assert.doesNotMatch(String(value), /[çğıöşüÇĞİÖŞÜ]/, key);
  }
});

test("no language packs, switch or pack loader are shipped", () => {
  assert.equal(fs.existsSync(`${STATIC}/i18n`), false, "the pack folder must be gone");
  const html = fs.readFileSync(`${STATIC}/index.html`, "utf8");
  assert.doesNotMatch(html, /id="lang-switch"/);
  assert.doesNotMatch(html, /data-lang="/);
  assert.doesNotMatch(source, /\/static\/i18n\//);
  assert.doesNotMatch(source, /localStorage/);
});

test("every bound key in the pages exists in English", () => {
  const { en } = boot().H3_I18N;
  for (const page of ["index.html", "editor.html"]) {
    const html = fs.readFileSync(`${STATIC}/${page}`, "utf8");
    const keys = [...html.matchAll(/data-i18n(?:-placeholder|-title|-aria-label|-empty)?="([^"]+)"/g)].map((m) => m[1]);
    for (const key of keys) assert.ok(en[key], `${page}: ${key}`);
  }
});

test("the panels read the shared table instead of hard-coded text", () => {
  for (const file of ["autotune.js", "editor.js"]) {
    const code = fs.readFileSync(`${STATIC}/${file}`, "utf8");
    assert.match(code, /window\.t\(/, `${file} must read window.t`);
    assert.doesNotMatch(code, /setH3Lang|h3-lang/, `${file} must not react to a language change`);
  }
});

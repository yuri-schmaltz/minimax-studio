const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const { test } = require("node:test");

const STATIC = "studio/static";
const source = fs.readFileSync(`${STATIC}/i18n.js`, "utf8");

function dictionary() {
  const window = {};
  vm.runInNewContext(source, {
    window,
    document: { addEventListener() {} },
    localStorage: { getItem: () => "en" },
    navigator: { languages: [] },
    CustomEvent: function CustomEvent() {},
  });
  return window.H3_I18N;
}

const pack = (lang) => JSON.parse(fs.readFileSync(`${STATIC}/i18n/${lang}.json`, "utf8"));

const NEW_KEYS = [
  "autotune.button", "autotune.title", "autotune.goal", "autotune.mode", "autotune.reading",
  "autotune.apply", "autotune.applied", "autotune.applyMissing", "autotune.failed",
  "autotune.gpu", "autotune.vram", "autotune.ram", "autotune.tier", "autotune.notDetected",
  "agent.button", "agent.title", "agent.intro", "agent.loading", "agent.protocol", "agent.failed",
  "panel.close", "editor.link", "editor.linkTitle", "editor.export", "editor.back",
];

test("Auto-Tune, Agent Access and editor entry strings exist in every language", () => {
  const dict = dictionary();
  for (const key of NEW_KEYS) {
    for (const lang of ["tr", "en"]) assert.ok(dict[lang][key], `${lang}: ${key}`);
    for (const lang of ["fr", "es", "de"]) assert.ok(pack(lang)[key], `${lang}: ${key}`);
  }
});

test("editor.html binds only keys that exist in Turkish and English", () => {
  const dict = dictionary();
  const html = fs.readFileSync(`${STATIC}/editor.html`, "utf8");
  const keys = [...html.matchAll(/data-i18n(?:-placeholder|-title)?="([^"]+)"/g)].map((match) => match[1]);
  assert.ok(keys.length >= 12, `expected the page to be localized, found ${keys.length} keys`);
  for (const key of keys) {
    for (const lang of ["tr", "en"]) assert.ok(dict[lang][key], `${lang}: ${key}`);
  }
});

test("the editor page loads the shared dictionary before its own script", () => {
  const html = fs.readFileSync(`${STATIC}/editor.html`, "utf8");
  assert.ok(html.includes("/static/i18n.js"));
  assert.ok(html.indexOf("/static/i18n.js") < html.indexOf("/static/editor.js"));
});

test("the panels translate through the shared dictionary instead of hard-coded text", () => {
  for (const file of ["autotune.js", "editor.js"]) {
    const code = fs.readFileSync(`${STATIC}/${file}`, "utf8");
    assert.match(code, /window\.t\(/, `${file} must read window.t`);
    assert.match(code, /h3-lang/, `${file} must repaint on a language change`);
  }
});

const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const test = require('node:test');

const translations = fs.readFileSync('studio/static/i18n.js', 'utf8');
const source = fs.readFileSync('studio/static/app.js', 'utf8');

function dictionary() {
  const window = {};
  vm.runInNewContext(translations, {
    window,
    document: { addEventListener() {} },
    localStorage: { getItem: () => 'en' },
    navigator: { languages: [] },
    CustomEvent: function CustomEvent() {},
  });
  return window.H3_I18N;
}

test('system status labels from the server read in English while scene text stays intact', () => {
  const dict = dictionary();
  const start = source.indexOf('  function localizeSystemLabel(');
  const end = source.indexOf('  function errDetail(', start);
  const context = {
    tt: (k) => dict.en[k] || k,
    tf: (k, args) => Object.entries(args).reduce((s, [name, val]) => s.replace('{' + name + '}', val), dict.en[k] || k),
  };
  vm.createContext(context);
  vm.runInContext(source.slice(start, end), context);
  assert.equal(context.localizeSystemLabel('örnekleme 4/20 · 12s'), 'Sampling 4/20 · 12s');
  assert.equal(context.localizeSystemLabel('Comfy kuyruğunda · 2m03s'), 'In Comfy queue · 2m03s');
  const scene = 'NEA boş metroda yürür.';
  assert.equal(context.localizeSystemLabel(scene), scene);
});

test('LoRA selection errors use the English table', () => {
  const dict = dictionary();
  const start = source.indexOf('  function errDetail(');
  const end = source.indexOf('  function formatStreamError(', start);
  const context = { tt: (k) => dict.en[k] || k };
  vm.createContext(context);
  vm.runInContext(source.slice(start, end), context);
  for (const code of ['lora.selectionUnavailable', 'lora.stackLimit', 'lora.noCompatibleSelection']) {
    assert.equal(context.errDetail({ detail: { code } }), dict.en[code]);
  }
  assert.equal(context.errDetail({ detail: 'A user-authored error' }), 'A user-authored error');
});

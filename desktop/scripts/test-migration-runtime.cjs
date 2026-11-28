'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const os = require('node:os');
const { createRequire } = require('node:module');
const runtime = path.resolve(process.argv[2]);
const file = path.join(runtime, 'resources/app/dist/main/config.js');
const realRequire = createRequire(file);
function load(profile) {
  const exports = {};
  vm.runInNewContext(fs.readFileSync(file, 'utf8'), {
    exports, require: name => name === 'electron' ? { app: { getPath: () => profile } } : realRequire(name),
  }, { filename: file });
  return exports;
}
const root = fs.mkdtempSync(path.join(os.tmpdir(), 'oa-migration-test-'));
try {
  for (const [name, old, expected] of [
    ['old', 'https://zhongqinoa.zeabur.app', 'https://zhongqinoa01.com'],
    ['custom', 'https://custom.example.com/api', 'https://custom.example.com/api'],
  ]) {
    const profile = path.join(root, name);
    fs.mkdirSync(profile);
    const original = { backendUrl: old, desktopAccounts: [{ id: 'fixture', token: 'test-only' }], downloadDefaultDir: 'D:/saved', autoStartEnabled: false, activeAccountId: 'fixture' };
    const saved = path.join(profile, 'config.json');
    fs.writeFileSync(saved, JSON.stringify(original));
    const config = load(profile);
    assert.equal(config.getConfig().backendUrl, expected);
    const persisted = JSON.parse(fs.readFileSync(saved));
    assert.deepEqual(persisted, { ...original, backendUrl: expected });
    assert.equal(load(profile).getConfig().backendUrl, expected);
  }
  const fresh = load(path.join(root, 'fresh'));
  assert.equal(fresh.getConfig().backendUrl, 'https://zhongqinoa01.com');
  const update = fs.readFileSync(path.join(runtime, 'resources/app-update.yml'), 'utf8');
  assert.ok(update.includes('https://zhongqinoa01.com/desktop-updates/win/stable/'));
  assert.ok(!update.includes('zeabur.app'));
  console.log('PASS: persisted upgrade, custom endpoint, fresh install, restart, updater feed');
} finally {
  fs.rmSync(root, { recursive: true });
}

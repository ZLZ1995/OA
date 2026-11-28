'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { TARGET, migrateServiceEndpoint } = require('./service-endpoint-migration.cjs');

test('migrates old default while preserving account and local preferences', () => {
  const before = { backendUrl: 'https://zhongqinoa.zeabur.app/', desktopAccounts: [{ id: 'test' }], downloadDefaultDir: 'D:/downloads', autoStartEnabled: false };
  const result = migrateServiceEndpoint(before);
  assert.equal(result.backendUrl, TARGET);
  assert.equal(before.backendUrl, 'https://zhongqinoa.zeabur.app/');
  assert.deepEqual({ ...result, backendUrl: before.backendUrl }, before);
  assert.equal(migrateServiceEndpoint(result), result);
});

test('preserves custom endpoints including custom paths and credentials', () => {
  for (const backendUrl of [TARGET, 'https://example.com', 'http://zhongqinoa.zeabur.app', 'https://zhongqinoa.zeabur.app:8443', 'https://zhongqinoa.zeabur.app/api', 'https://zhongqinoa.zeabur.app/?x=1', 'https://zhongqinoa.zeabur.app/#x', 'https://user:pass@zhongqinoa.zeabur.app', 'not a URL', '']) {
    const before = { backendUrl };
    assert.equal(migrateServiceEndpoint(before), before, backendUrl);
  }
  const missing = { autoStartEnabled: false };
  assert.equal(migrateServiceEndpoint(missing), missing);
});

test('rejects malformed configuration containers', () => {
  for (const value of [null, [], 'text', 1]) assert.throws(() => migrateServiceEndpoint(value), TypeError);
});

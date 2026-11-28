'use strict';

const TARGET = 'https://zhongqinoa01.com';

function migrateServiceEndpoint(config) {
  if (!config || typeof config !== 'object' || Array.isArray(config)) {
    throw new TypeError('Desktop configuration must be an object');
  }
  if (typeof config.backendUrl !== 'string') return config;
  let url;
  try { url = new URL(config.backendUrl); } catch { return config; }
  if (url.protocol !== 'https:' || url.hostname !== 'zhongqinoa.zeabur.app' ||
      url.port || url.username || url.password || url.search || url.hash ||
      !/^\/*$/.test(url.pathname)) return config;
  return { ...config, backendUrl: TARGET };
}

module.exports = { TARGET, migrateServiceEndpoint };

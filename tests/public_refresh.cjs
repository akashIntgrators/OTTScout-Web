const {test} = require('node:test');
const assert = require('node:assert/strict');

const {harness,flush,minute}=require('./helpers/public_refresh_harness.cjs');

test('revalidates public JSON at 30 minutes, hides idle work, and catches up on resume',async()=>{
  const h=harness();h.responses.push(h.response({schemaVersion:1,head:1}));const controller=h.start();await flush();
  await h.advance(29*minute);assert.equal(h.requests.length,1);
  h.document.visibilityState='hidden';await h.advance(10*minute);assert.equal(h.requests.length,1);
  h.responses.push(h.response(null,{status:304}));h.document.visibilityState='visible';h.document.emit('visibilitychange');h.window.emit('online');await flush();
  assert.equal(h.requests.length,2,'resume and online coalesce into one due request');
  assert.equal(h.requests[1].url,'/data/catalog.json');
  assert.equal(h.requests[1].options.headers['If-None-Match'],'"head-1"');
  assert.equal(h.requests[1].options.cache,'no-cache');
  assert.equal(h.values[1].changed,false);assert.equal(h.values[1].data,h.values[0].data);
  h.window.emit('online');await flush();assert.equal(h.requests.length,2,'online does not bypass TTL');controller.stop();
});

test('admits changed heads with unchanged full-update date and avoids unchanged data replacement',async()=>{
  const h=harness();const first={schemaVersion:1,updatedAt:'2026-11-18',latestNewCheck:1};
  h.responses.push(h.response(first));const controller=h.start();await flush();
  h.responses.push(h.response(first));await h.advance(30*minute);
  assert.equal(h.values[1].changed,false);assert.equal(h.values[1].data,h.values[0].data);
  h.responses.push(h.response({...first,latestNewCheck:2},{etag:'"head-2"'}));await h.advance(30*minute);
  assert.equal(h.values[2].changed,true);assert.equal(h.values[2].data.latestNewCheck,2);controller.stop();
});

test('invalid candidates and 503 keep valid data and validators, then retry in five minutes',async()=>{
  const h=harness();h.responses.push(h.response({schemaVersion:1,head:1}));const controller=h.start();await flush();
  h.responses.push(h.response({schemaVersion:0,head:2},{etag:'"bad"'}));await h.advance(30*minute);
  assert.equal(h.errors.length,1);assert.equal(h.values.length,1);
  h.responses.push(h.response(null,{status:503}));await h.advance(5*minute);assert.equal(h.errors.length,2);
  h.responses.push(h.response({schemaVersion:1,head:3},{etag:'"head-3"'}));await h.advance(5*minute);
  assert.equal(h.requests[3].options.headers['If-None-Match'],'"head-1"');assert.equal(h.values.at(-1).data.head,3);controller.stop();
});

test('304 requires a validated snapshot; Last-Modified works when ETag is absent',async()=>{
  const h=harness();h.responses.push(h.response(null,{status:304}));const controller=h.start();await flush();
  assert.equal(h.values.length,0);assert.equal(h.errors.length,1);
  const modified='Sun, 06 Dec 2026 12:00:00 GMT';
  h.responses.push(h.response({schemaVersion:1},{etag:null,modified}));await h.advance(5*minute);
  h.responses.push(h.response(null,{status:304}));await h.advance(30*minute);
  assert.equal(h.requests[2].options.headers['If-Modified-Since'],modified);assert.equal(h.values.at(-1).changed,false);controller.stop();
});

test('one-flight deadline covers a hung body and late data cannot replace a recovered snapshot',async()=>{
  const h=harness();let finishBody;
  const stalled=h.response(null);stalled.text=()=>new Promise(resolve=>{finishBody=resolve;});h.responses.push(stalled);
  const controller=h.start();await flush();
  h.document.emit('visibilitychange');h.window.emit('online');await flush();assert.equal(h.requests.length,1);
  await h.advance(minute);assert.equal(h.errors.length,1);assert.equal(h.requests[0].options.signal.aborted,true);
  h.responses.push(h.response({schemaVersion:1,head:2}));await h.advance(5*minute);assert.equal(h.values.at(-1).data.head,2);
  finishBody(JSON.stringify({schemaVersion:1,head:1}));await flush();assert.equal(h.values.length,1);assert.equal(h.values[0].data.head,2);
  controller.stop();assert.equal(h.timers.size,0);
});

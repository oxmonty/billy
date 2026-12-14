import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { webcrypto } from 'node:crypto';
if (!globalThis.crypto) globalThis.crypto = webcrypto;
const { createRecorder } = await import('data:text/javascript;base64,' + Buffer.from(await readFile(new URL('../extension/recording.js', import.meta.url))).toString('base64'));
const tick = () => new Promise(resolve => setImmediate(resolve));
const frame = (data = '/9j/' + Buffer.from(String(Date.now())).toString('base64')) => ({ mimeType: 'image/jpeg', data, timestamp: Date.now() });
const options = { tabId: 1, origin: 'https://example.com' };
const clock = t => t.mock.timers.enable({ apis: ['Date', 'setTimeout'], now: 1000 });

test('recording excludes pauses from playback time and stops without extending wall deadline', async t => {
  clock(t);
  let releases = 0;
  const recorder = createRecorder({ capture: async () => frame() });
  const started = await recorder.start({ ...options, durationMs: 1000, release: async () => { releases++; } });
  assert.equal(started.frameCount, 1);
  t.mock.timers.tick(100);
  assert.equal(recorder.pause(started.recordingId).durationMs, 100);
  t.mock.timers.tick(300);
  assert.equal(recorder.list()[0].durationMs, 100);
  recorder.resume(started.recordingId);
  await tick();
  assert.equal(recorder.list()[0].frameCount, 2);
  t.mock.timers.tick(600);
  await tick();
  assert.equal(recorder.list()[0].state, 'stopped');
  assert.equal(releases, 1);
  const result = await recorder.stop(started.recordingId);
  assert.equal(result.durationMs, 700);
  assert.deepEqual(result.frames.map(item => item.timestamp), [0, 100]);
  assert.equal(result.reason, 'Duration limit reached.');
  assert.equal(recorder.list()[0].state, 'stopped');
  assert.equal(recorder.get(started.recordingId).frames.length, 2);
});

test('pause suppresses an in-flight frame even when resumed before it resolves', async t => {
  clock(t);
  let complete;
  let attempts = 0;
  const recorder = createRecorder({ capture: async () => ++attempts === 1 ? frame() : new Promise(resolve => { complete = resolve; }) });
  const started = await recorder.start(options);
  t.mock.timers.tick(200);
  await tick();
  recorder.pause(started.recordingId);
  t.mock.timers.tick(100);
  recorder.resume(started.recordingId);
  complete(frame());
  await tick();
  const result = await recorder.stop(started.recordingId);
  assert.equal(result.frameCount, 1);
  assert.equal(result.durationMs, 200);
  assert.equal(attempts, 2);
});

test('stop waits for pending capture, drops its result, and releases the debugger once', async t => {
  clock(t);
  let complete;
  let releases = 0;
  const recorder = createRecorder({ capture: () => new Promise(resolve => { complete = resolve; }) });
  const starting = recorder.start({ ...options, release: async () => { releases++; } });
  await tick();
  const id = recorder.list()[0].recordingId;
  const stopping = recorder.stop(id);
  assert.equal(releases, 0);
  complete(frame());
  const stopped = await stopping;
  await starting;
  assert.deepEqual(stopped.frames, []);
  assert.equal(releases, 1);
  assert.equal(recorder.list()[0].state, 'stopped');
  assert.deepEqual(await recorder.stop(id), stopped);
  assert.equal(releases, 1);
});

test('stopped recordings can be retrieved again without extending their retention', async t => {
  clock(t);
  let releases = 0;
  const recorder = createRecorder({ capture: async () => frame() });
  const started = await recorder.start({ ...options, release: async () => { releases++; } });
  t.mock.timers.tick(100);
  const stopped = await recorder.stop(started.recordingId);
  t.mock.timers.tick(59000);
  assert.deepEqual(await recorder.stop(started.recordingId), stopped);
  assert.equal(releases, 1);
  assert.equal(recorder.get(started.recordingId).frames.length, 1);
  t.mock.timers.tick(1000);
  assert.equal(recorder.get(started.recordingId), undefined);
  await assert.rejects(recorder.stop(started.recordingId), /Unknown recording/);
});

test('discard immediately invalidates pending frames and frees all sessions', async t => {
  clock(t);
  let complete;
  let releases = 0;
  const recorder = createRecorder({ capture: () => new Promise(resolve => { complete = resolve; }) });
  const starting = recorder.start({ ...options, release: async () => { releases++; } });
  await tick();
  const discarded = recorder.discard(session => session.origin === options.origin);
  assert.deepEqual(recorder.list(), []);
  complete(frame());
  await discarded;
  assert.equal((await starting).frameCount, 0);
  assert.equal(releases, 1);
});

test('deadline while paused or capturing cannot be extended or admit a late frame', async t => {
  clock(t);
  let complete;
  const recorder = createRecorder({ capture: () => new Promise(resolve => { complete = resolve; }) });
  const starting = recorder.start({ ...options, durationMs: 1000 });
  await tick();
  const id = recorder.list()[0].recordingId;
  recorder.pause(id);
  t.mock.timers.tick(1000);
  assert.throws(() => recorder.resume(id), /stopped/);
  complete(frame());
  await starting;
  const result = await recorder.stop(id);
  assert.equal(result.state, 'stopped');
  assert.equal(result.frameCount, 0);
});

test('capture failure preserves prior frames, releases resources and expires retained results', async t => {
  clock(t);
  let attempts = 0;
  let releases = 0;
  const recorder = createRecorder({ capture: async () => { if (++attempts === 2) throw new Error('Permission revoked'); return frame(); } });
  const started = await recorder.start({ ...options, release: async () => { releases++; } });
  t.mock.timers.tick(200);
  await tick();
  assert.equal(recorder.list()[0].reason, 'Permission revoked');
  assert.equal(recorder.list()[0].frameCount, 1);
  assert.equal(releases, 1);
  t.mock.timers.tick(60000);
  assert.equal(recorder.get(started.recordingId), undefined);
  assert.deepEqual(recorder.list(), []);
});

test('capture can skip an unsettled navigation without ending the recording', async t => {
  clock(t);
  let attempts = 0;
  const recorder = createRecorder({ capture: async () => ++attempts === 1 ? null : frame() });
  const started = await recorder.start(options);
  assert.equal(started.frameCount, 0);
  assert.equal(started.state, 'recording');
  t.mock.timers.tick(200);
  await tick();
  assert.equal((await recorder.stop(started.recordingId)).frameCount, 1);
});

test('frame storage stops before the native transport budget is exceeded', async t => {
  clock(t);
  let attempts = 0;
  const recorder = createRecorder({ capture: async () => frame('/9j/' + String.fromCharCode(65 + attempts++).repeat(249996)) });
  const started = await recorder.start(options);
  for (let i = 0; i < 6; i++) { t.mock.timers.tick(200); await tick(); }
  const result = await recorder.stop(started.recordingId);
  assert.equal(result.truncated, true);
  assert.equal(result.frameCount, 6);
  assert.equal(result.frames.reduce((size, item) => size + item.data.length, 0), 1500000);
});

test('unchanged frames share storage while retaining the full playback duration', async t => {
  clock(t);
  const recorder = createRecorder({ capture: async () => frame('/9j/YQ==') });
  const started = await recorder.start(options);
  for (let i = 0; i < 3; i++) { t.mock.timers.tick(200); await tick(); }
  const result = await recorder.stop(started.recordingId);
  assert.equal(result.frameCount, 1);
  assert.equal(result.durationMs, 600);
});

test('recording validates input and limits retained sessions and duplicate active tabs', async t => {
  clock(t);
  const recorder = createRecorder({ capture: async () => frame() });
  for (const invalid of [{ tabId: true }, { durationMs: 999 }, { durationMs: 60001 }, { fps: 11 }, { fps: 1.5 }, { origin: 'file:///secret' }, { origin: 'https://example.com/path' }]) {
    await assert.rejects(recorder.start({ ...options, ...invalid }), { code: 'INVALID_ARGUMENT' });
  }
  await recorder.start(options);
  await assert.rejects(recorder.start(options), /already recording/);
  await recorder.start({ ...options, tabId: 2 });
  await recorder.start({ ...options, tabId: 3 });
  await assert.rejects(recorder.start({ ...options, tabId: 4 }), { code: 'CAPTURE_LIMIT_EXCEEDED' });
  for (const recording of recorder.list()) await recorder.stop(recording.recordingId);
  await assert.rejects(recorder.start({ ...options, tabId: 4 }), { code: 'CAPTURE_LIMIT_EXCEEDED' });
  await recorder.discard();
  assert.deepEqual(recorder.list(), []);
});

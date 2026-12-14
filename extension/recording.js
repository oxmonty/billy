// Bounded screenshot samples; capture() owns tab and origin permission checks.
export function createRecorder({ capture, onChange = () => {} }) {
  const sessions = new Map();
  const fail = (code, message) => { throw Object.assign(new Error(message), { code }); };
  const elapsed = session => Math.max(0, Math.min(session.maxDurationMs, (session.endedAt ?? session.pausedAt ?? Date.now()) - session.startedAt - session.pausedMs));
  const state = session => ({ recordingId: session.id, tabId: session.tabId, state: session.state, durationMs: elapsed(session), frameCount: session.frames.length, truncated: session.truncated, ...(session.reason ? { reason: session.reason } : {}) });
  const requireSession = id => {
    const session = sessions.get(id);
    if (!session) fail('INVALID_ARGUMENT', 'Unknown recording.');
    return session;
  };
  function release(session) {
    if (!session.releasing) session.releasing = Promise.resolve(session.pending).then(() => session.release?.()).catch(() => { session.reason = 'Debugger release failed.'; onChange(); });
    return session.releasing;
  }
  function finish(session, reason) {
    if (session.state === 'stopped') return;
    session.endedAt = session.pausedAt ?? Date.now();
    session.state = 'stopped'; session.version++;
    if (reason) session.reason = reason;
    clearTimeout(session.timer); clearTimeout(session.sampleTimer);
    session.cleanupTimer = setTimeout(() => {
      sessions.delete(session.id); session.frames = []; onChange();
    }, 60000);
    void release(session);
    onChange();
  }
  function sample(session) {
    if (session.state !== 'recording' || session.pending || !sessions.has(session.id)) return session.pending;
    if (Date.now() >= session.deadline) { finish(session, 'Duration limit reached.'); return; }
    const version = session.version;
    session.pending = Promise.resolve().then(() => capture(session)).then(frame => {
      if (session.state !== 'recording' || session.version !== version || !sessions.has(session.id)) return;
      if (Date.now() >= session.deadline) { finish(session, 'Duration limit reached.'); return; }
      if (frame === null) return;
      if (!frame || frame.mimeType !== 'image/jpeg' || typeof frame.data !== 'string' || !frame.data.startsWith('/9j/') || frame.data.length > 250000 || frame.data.length % 4 || !/^[A-Za-z0-9+/]+={0,2}$/.test(frame.data) || !Number.isFinite(frame.timestamp)) fail('INTERNAL_ERROR', 'Invalid recording frame.');
      if (session.frames.at(-1)?.data === frame.data) return;
      if (session.bytes + frame.data.length > 1500000 || session.frames.length >= 600) {
        session.truncated = true; finish(session, 'Recording storage limit reached.'); return;
      }
      const timestamp = Math.max(session.frames.at(-1)?.timestamp ?? 0, Math.min(elapsed(session), frame.timestamp - session.startedAt - session.pausedMs));
      session.frames.push({ mimeType: frame.mimeType, data: frame.data, timestamp });
      session.bytes += frame.data.length;
    }).catch(error => {
      if (sessions.has(session.id) && session.version === version && session.state !== 'stopped') finish(session, error.message || 'Frame capture failed.');
    }).finally(() => {
      session.pending = null;
      if (session.state === 'recording' && sessions.has(session.id)) session.sampleTimer = setTimeout(() => { void sample(session); }, 1000 / session.fps);
    });
    return session.pending;
  }
  return {
    async start({ tabId, origin, durationMs = 30000, fps = 5, release: releaseLease }) {
      if (!Number.isInteger(tabId) || tabId < 0 || !Number.isInteger(durationMs) || durationMs < 1000 || durationMs > 60000 || !Number.isInteger(fps) || fps < 1 || fps > 10) fail('INVALID_ARGUMENT', 'Recording requires a tabId, durationMs from 1000 to 60000, and fps from 1 to 10.');
      let url;
      try { url = new URL(origin); } catch { fail('INVALID_ARGUMENT', 'Recording requires an HTTP(S) origin.'); }
      if (!['http:', 'https:'].includes(url.protocol) || url.origin !== origin) fail('INVALID_ARGUMENT', 'Recording requires an exact HTTP(S) origin.');
      if (sessions.size >= 3) fail('CAPTURE_LIMIT_EXCEEDED', 'At most three recordings may be retained. Discard a recording or wait for stopped recordings to expire.');
      if ([...sessions.values()].some(session => session.tabId === tabId && session.state !== 'stopped')) fail('INVALID_ARGUMENT', 'This tab is already recording.');
      const startedAt = Date.now();
      const session = { id: crypto.randomUUID(), tabId, origin, startedAt, deadline: startedAt + durationMs, maxDurationMs: durationMs, fps, state: 'recording', pausedAt: null, pausedMs: 0, endedAt: null, version: 0, frames: [], bytes: 0, truncated: false, release: releaseLease };
      sessions.set(session.id, session);
      session.timer = setTimeout(() => finish(session, 'Duration limit reached.'), durationMs);
      onChange();
      await sample(session);
      return state(session);
    },
    get(id) { return sessions.get(id); },
    list() { return [...sessions.values()].map(state); },
    pause(id) {
      const session = requireSession(id);
      if (Date.now() >= session.deadline) finish(session, 'Duration limit reached.');
      if (session.state === 'stopped') fail('INVALID_ARGUMENT', 'Recording has stopped.');
      if (session.state === 'recording') {
        session.pausedAt = Date.now(); session.state = 'paused'; session.version++;
        clearTimeout(session.sampleTimer); onChange();
      }
      return state(session);
    },
    resume(id) {
      const session = requireSession(id);
      if (Date.now() >= session.deadline) finish(session, 'Duration limit reached.');
      if (session.state === 'stopped') fail('INVALID_ARGUMENT', 'Recording has stopped.');
      if (session.state === 'paused') {
        session.pausedMs += Date.now() - session.pausedAt; session.pausedAt = null;
        session.state = 'recording'; session.version++; onChange();
        void sample(session);
      }
      return state(session);
    },
    async stop(id) {
      const session = requireSession(id);
      finish(session);
      await release(session);
      return { ...state(session), frames: session.frames };
    },
    async discard(predicate = () => true) {
      const released = [];
      for (const session of sessions.values()) if (predicate(session)) {
        finish(session); sessions.delete(session.id); clearTimeout(session.cleanupTimer);
        session.frames = []; released.push(release(session));
      }
      onChange();
      await Promise.all(released);
    },
  };
}

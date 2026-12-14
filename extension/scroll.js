// Serialized into the extension's isolated world; keep dependencies inside this function.
export function scrollPage(args, expectedURL, expiresAt) {
  const fail = (code, message) => { throw Object.assign(new Error(message), { code }); };
  const check = () => {
    if (location.href !== expectedURL) fail('PAGE_CHANGED', 'Page changed before scrolling.');
    if (!Number.isFinite(expiresAt) || Date.now() >= expiresAt) fail('REQUEST_TIMEOUT', 'Scroll request deadline expired.');
  };
  check();
  const deltaY = args.deltaY === undefined ? 600 : args.deltaY;
  const deltaX = args.deltaX === undefined ? 0 : args.deltaX;
  const behavior = args.behavior === undefined ? 'smooth' : args.behavior;
  if (![deltaX, deltaY].every(value => typeof value === 'number' && Number.isFinite(value) && Math.abs(value) <= 10000)) fail('INVALID_ARGUMENT', 'Scroll deltas must be finite numbers between -10000 and 10000.');
  if (!['smooth', 'instant'].includes(behavior)) fail('INVALID_ARGUMENT', 'Scroll behavior must be smooth or instant.');
  const scrolling = document.scrollingElement || document.documentElement;
  const targetX = Math.max(0, Math.min(scrollX + deltaX, scrolling.scrollWidth - scrolling.clientWidth));
  const targetY = Math.max(0, Math.min(scrollY + deltaY, scrolling.scrollHeight - scrolling.clientHeight));
  const reached = () => Math.abs(scrollX - targetX) < 1 && Math.abs(scrollY - targetY) < 1;
  const result = completed => ({ scrollX, scrollY, completed });
  if (reached()) return result(true);
  if (behavior === 'instant' || matchMedia('(prefers-reduced-motion: reduce)').matches) {
    check();
    window.scrollBy({ top: deltaY, left: deltaX, behavior: 'instant' });
    return result(reached());
  }
  return new Promise((resolve, reject) => {
    let timer;
    const finish = event => {
      // A preceding instant scroll may dispatch its scrollend after this request begins.
      if (event && (event.target !== document || !reached())) return;
      clearTimeout(timer);
      document.removeEventListener('scrollend', finish);
      window.removeEventListener('pagehide', changed);
      if (location.href !== expectedURL) { reject(Object.assign(new Error('Page changed while scrolling.'), { code: 'PAGE_CHANGED' })); return; }
      resolve(result(reached()));
    };
    const changed = () => {
      clearTimeout(timer);
      document.removeEventListener('scrollend', finish);
      window.removeEventListener('pagehide', changed);
      reject(Object.assign(new Error('Page changed while scrolling.'), { code: 'PAGE_CHANGED' }));
    };
    document.addEventListener('scrollend', finish);
    window.addEventListener('pagehide', changed, { once: true });
    timer = setTimeout(finish, Math.max(0, Math.min(1500, expiresAt - Date.now())));
    try {
      check();
      window.scrollBy({ top: deltaY, left: deltaX, behavior: 'smooth' });
    } catch (error) {
      clearTimeout(timer);
      document.removeEventListener('scrollend', finish);
      window.removeEventListener('pagehide', changed);
      reject(error);
    }
  });
}

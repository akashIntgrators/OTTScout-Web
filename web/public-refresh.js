// Revalidate published JSON only. This never calls a streaming/metadata API.
(() => {
  const intervalMs = 30 * 60 * 1000;
  const retryMs = 5 * 60 * 1000;

  function create({url, validate, onData, onError, onTick = () => {}, timeoutMs = 60000}) {
    let accepted = null, body = null, etag = null, modified = null;
    let nextCheck = 0, inFlight = null, stopped = false, controller = null;

    async function request() {
      controller = new AbortController();
      const headers = {};
      if (accepted && etag) headers['If-None-Match'] = etag;
      else if (accepted && modified) headers['If-Modified-Since'] = modified;
      let timer;
      try {
        const responseJob = (async () => {
          const response = await fetch(url, {cache: 'no-cache', headers, signal: controller.signal});
          if (response.status === 304) {
            if (!accepted) throw new Error('Uncached public snapshot');
            validate(accepted, accepted);
            return {data: accepted, text: body, changed: false, etag, modified};
          }
          if (!response.ok) throw new Error('Public snapshot unavailable');
          const text = await response.text();
          const data = JSON.parse(text);
          validate(data, accepted);
          const changed = text !== body;
          return {data: changed ? data : accepted, text, changed,
            etag: response.headers.get('ETag'), modified: response.headers.get('Last-Modified')};
        })();
        // The deadline includes reading the body, even if a fetch implementation
        // fails to reject promptly after abort. Late results cannot be admitted.
        const deadline = new Promise((resolve, reject) => {
          timer = setTimeout(() => { controller.abort(); reject(new Error('Public snapshot timed out')); }, timeoutMs);
        });
        const result = await Promise.race([responseJob, deadline]);
        if (stopped) return;
        accepted = result.data; body = result.text; etag = result.etag; modified = result.modified;
        nextCheck = Date.now() + intervalMs;
        onData(accepted, {changed: result.changed});
      } catch (error) {
        if (!stopped) { nextCheck = Date.now() + retryMs; onError(error); }
      } finally {
        clearTimeout(timer);
        controller = null;
      }
    }

    function check() {
      if (stopped) return Promise.resolve();
      onTick();
      if (document.visibilityState === 'hidden' || Date.now() < nextCheck) return inFlight || Promise.resolve();
      if (!inFlight) inFlight = request().finally(() => { inFlight = null; });
      return inFlight;
    }
    const heartbeat = setInterval(check, 60000);
    document.addEventListener('visibilitychange', check);
    window.addEventListener('online', check);
    check();
    return {check, stop() {
      stopped = true; clearInterval(heartbeat); controller?.abort();
      document.removeEventListener('visibilitychange', check);
      window.removeEventListener('online', check);
    }};
  }
  globalThis.OTTScoutPublicRefresh = {create};
})();

const apiPaths = new Set(['/api/rounds', '/api/games', '/api/matchup']);

export default {
  async fetch(request, env) {
    const incoming = new URL(request.url);
    if (request.method !== 'GET') return new Response(null, { status: 405, headers: { Allow: 'GET' } });
    if (incoming.pathname !== '/' && !apiPaths.has(incoming.pathname)) {
      return new Response(null, { status: 404 });
    }
    if (!env.NATIVE_BACKEND_ORIGIN || !env.NATIVE_BACKEND_TOKEN) {
      return new Response('The prediction backend is being configured.', { status: 503 });
    }
    try {
      const origin = new URL(env.NATIVE_BACKEND_ORIGIN);
      if (origin.protocol !== 'https:' || origin.username || origin.password ||
          origin.origin === incoming.origin) throw new Error('Invalid backend origin');
      const upstream = new URL(incoming.pathname, origin);
      if (apiPaths.has(incoming.pathname)) upstream.search = incoming.search;
      const response = await fetch(upstream, {
        headers: { Authorization: 'Bearer ' + env.NATIVE_BACKEND_TOKEN },
        redirect: 'error',
        signal: AbortSignal.timeout(25000),
      });
      if (response.status >= 500 || [401, 403].includes(response.status)) {
        return new Response('The prediction backend is temporarily unavailable.', { status: 503 });
      }
      const headers = new Headers({
        'Cache-Control': 'no-store',
        'X-Content-Type-Options': 'nosniff',
      });
      const contentType = response.headers.get('Content-Type');
      if (contentType) headers.set('Content-Type', contentType);
      return new Response(response.body, { status: response.status, headers });
    } catch {
      return new Response('The prediction backend is temporarily unavailable.', { status: 503 });
    }
  },
};

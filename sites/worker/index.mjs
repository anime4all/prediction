import {centralDay, gamesFor, leagueSlugs, rounds} from './schedule.mjs';

const json = (body, status = 200) => Response.json(body, {
  status, headers: {'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'}
});

export default {
  async fetch(request) {
    const url = new URL(request.url);
    if (request.method !== 'GET') return json({detail: 'Method not allowed'}, 405);
    if (!['/api/rounds', '/api/games'].includes(url.pathname)) {
      return json({detail: 'Route unavailable in the current Worker build'}, 404);
    }
    const league = url.searchParams.get('league') ??
      (url.pathname === '/api/rounds' ? 'College Football' : '');
    if (!leagueSlugs.has(league)) return json({detail: 'Unsupported league'}, 400);
    const windows = rounds(league);
    if (url.pathname === '/api/rounds') {
      const today = centralDay(new Date());
      return json({rounds: windows.map(([name]) => name),
        default: (windows.find(([, , end]) => today <= end) ?? windows.at(-1))[0]});
    }
    const window = windows.find(([name]) => name === url.searchParams.get('week'));
    if (!window) return json({detail: 'Unknown schedule week'}, 400);
    try {
      return json({games: await gamesFor(league, window), issues: []});
    } catch {
      return json({detail: 'Schedule feed is unavailable'}, 503);
    }
  }
};

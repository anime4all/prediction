import {matchup} from './matchup.mjs';
import {centralDay, gamesFor, leagueSlugs, rounds} from './schedule.mjs';

const json = (body, status = 200) => Response.json(body, {
  status, headers: {'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'}
});

export default {
  async fetch(request, env = {}) {
    const url = new URL(request.url);
    if (request.method !== 'GET') return json({detail: 'Method not allowed'}, 405);
    if (!['/api/rounds', '/api/games', '/api/matchup'].includes(url.pathname)) {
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
    const gameId = url.searchParams.get('game_id');
    if (url.pathname === '/api/matchup' && !/^\d+$/.test(gameId ?? '')) {
      return json({detail: 'Invalid game ID'}, 400);
    }
    let games;
    try {
      games = await gamesFor(league, window);
    } catch {
      return json({detail: 'Schedule feed is unavailable'}, 503);
    }
    if (url.pathname === '/api/games') return json({games, issues: []});
    const game = games.find(entry => entry.id === gameId);
    if (!game) return json({detail: 'Matchup not found in this schedule'}, 404);
    try {
      return json(await matchup(league, game, env));
    } catch {
      return json({detail: 'Matchup feeds are unavailable'}, 503);
    }
  }
};

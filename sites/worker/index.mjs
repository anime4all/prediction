import html from '../../native/index.html';
import {matchup} from './matchup.mjs';
import {centralDay, gamesFor, leagueSlugs, publishedSchedule, rounds} from './schedule.mjs';

const json = (body, status = 200) => Response.json(body, {
  status, headers: {'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'}
});

export default {
  async fetch(request, env = {}) {
    const url = new URL(request.url);
    if (request.method !== 'GET') return json({detail: 'Method not allowed'}, 405);
    if (url.pathname === '/') return new Response(html,{headers:{
      'Content-Type':'text/html; charset=utf-8',
      'Content-Security-Policy':"default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' https://a.espncdn.com https://a1.espncdn.com https://sports.cbsimg.net; base-uri 'none'; frame-ancestors 'self'",
      'X-Content-Type-Options':'nosniff',
    }});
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
    if (url.pathname === '/api/matchup' && !/^(?:\d+|published-\d+|odds-[a-z0-9]+|cbs-[0-9]{8}-[A-Z0-9]+-[A-Z0-9]+)$/.test(gameId ?? '')) {
      return json({detail: 'Invalid game ID'}, 400);
    }
    let games;
    const issues = [];
    try {
      games = await gamesFor(league, window, env.ODDS_API_KEY);
    } catch (error) {
      console.warn('ESPN schedule unavailable', league, String(error?.message ?? error).slice(0,400));
      games = publishedSchedule(league,window);
      if (!games.length) return json({detail:'Live schedule unavailable for this week. Try again or select a different week.'},503);
      issues.push('Live schedule unavailable. Showing dated previews from published sources.');
    }
    if (games.some(game => game.cbs_schedule)) issues.push('Schedule from CBS Sports.');
    if (games.some(game => game.odds_schedule)) issues.push('ESPN schedule unavailable. Showing matchups listed by The Odds API.');
    if (url.pathname === '/api/games') return json({games, issues});
    const game = games.find(entry => entry.id === gameId);
    if (!game) return json({detail: 'Matchup not found in this schedule'}, 404);
    try {
      return json(await matchup(league, game, env));
    } catch {
      return json({detail: 'Matchup feeds are unavailable'}, 503);
    }
  }
};

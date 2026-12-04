import {fetchWithTimeout} from './fetch.mjs';
const normalize = name => String(name ?? '').toLowerCase()
  .replace(/\bmiami\s*\((fl|oh)\)\s+/g,'miami ')
  .replace(/[^a-z0-9]/g, '');
const price = value => value > 0 ? '+' + value : String(value);
const formatSpread = value => value === 0 ? 'PK' : price(value);
const feedName = 'The Odds API';
const feedUrl = 'https://the-odds-api.com/';
const feeds = new Map();

export async function getOdds(league, key) {
  const sport = league === 'NFL' ? 'americanfootball_nfl' : 'americanfootball_ncaaf';
  const cached = feeds.get(sport);
  if (cached?.key === key && cached.expires > Date.now()) return cached.promise;
  const url = new URL('/v4/sports/' + sport + '/odds', 'https://api.the-odds-api.com');
  url.search = new URLSearchParams({apiKey:key, regions:'us', markets:'spreads,h2h,totals', oddsFormat:'american'});
  const promise = (async () => {
    const response = await fetchWithTimeout(url, {}, 8000);
    if (!response.ok) throw new Error('Odds feed unavailable');
    const result = await response.json();
    if (!Array.isArray(result)) throw new Error('Unexpected odds response');
    return result;
  })();
  feeds.set(sport, {key, promise, expires:Date.now() + 5 * 60 * 1000});
  try {
    return await promise;
  } catch (error) {
    if (feeds.get(sport)?.promise === promise) feeds.delete(sport);
    throw error;
  }
}

export function marketRows(feed, game) {
  const awayName = normalize(game.away), homeName = normalize(game.home);
  const matches = feed.filter(event => {
    const away = normalize(event.away_team), home = normalize(event.home_team);
    return ((away === awayName && home === homeName) || (away === homeName && home === awayName)) &&
      Math.abs(Date.parse(event.commence_time)-Date.parse(game.date)) < 86400000;
  });
  if (matches.length !== 1) return {books:[], observations:[]};
  const [event] = matches;
  const flipped = normalize(event.away_team) === homeName;
  const awayTeam = flipped ? event.home_team : event.away_team;
  const homeTeam = flipped ? event.away_team : event.home_team;
  const books = [], observations = [];
  for (const bookmaker of event.bookmakers ?? []) {
    if (typeof bookmaker.title !== 'string') continue;
    const book = {'Sportsbook':bookmaker.title, Feed:feedName, Source:feedUrl};
    const updated = {};
    for (const {key, outcomes, last_update} of bookmaker.markets ?? []) {
      const timestamp = last_update ?? bookmaker.last_update;
      for (const outcome of outcomes ?? []) {
        if (!Number.isFinite(outcome.price)) continue;
        const away = outcome.name === awayTeam;
        const home = outcome.name === homeTeam;
        if (key === 'spreads' && (away || home) && Number.isFinite(outcome.point)) {
          book[away ? game.away : game.home] = formatSpread(outcome.point) + ' (' + price(outcome.price) + ')';
          updated[away ? game.away : game.home] = timestamp;
          if (home) observations.push({book:bookmaker.title, feed:feedName, line:outcome.point});
        } else if (key === 'h2h' && (away || home)) {
          book[away ? 'Away ML' : 'Home ML'] = price(outcome.price);
          updated[away ? 'Away ML' : 'Home ML'] = timestamp;
        } else if (key === 'totals' && ['Over','Under'].includes(outcome.name) && Number.isFinite(outcome.point)) {
          book[outcome.name] = outcome.point + ' (' + price(outcome.price) + ')';
          updated[outcome.name] = timestamp;
        }
      }
    }
    if (Object.keys(book).length > 3) books.push({...book,quote_updated:updated});
  }
  return {books, observations};
}

import {fetchWithTimeout} from './fetch.mjs';
const normalize = name => String(name ?? '').toLowerCase().replace(/[^a-z0-9]/g, '');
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
    const response = await fetchWithTimeout(url, {redirect:'error'}, 8000);
    if (!response.ok) throw new Error('Odds feed unavailable');
    const result = await response.json();
    if (!Array.isArray(result)) throw new Error('Unexpected odds response');
    return result;
  })();
  feeds.set(sport, {key, promise, expires:Date.now() + 5 * 60 * 1000});
  return promise;
}

export function marketRows(feed, game) {
  const matches = feed.filter(event =>
    normalize(event.away_team) === normalize(game.away) &&
    normalize(event.home_team) === normalize(game.home) &&
    Math.abs(Date.parse(event.commence_time) - Date.parse(game.date)) < 86400000);
  if (matches.length !== 1) return {books:[], observations:[]};
  const [event] = matches;
  const books = [], observations = [];
  for (const bookmaker of event.bookmakers ?? []) {
    if (typeof bookmaker.title !== 'string') continue;
    const book = {'Sportsbook':bookmaker.title, Feed:feedName, Source:feedUrl};
    for (const {key, outcomes} of bookmaker.markets ?? []) {
      for (const outcome of outcomes ?? []) {
        if (!Number.isFinite(outcome.price)) continue;
        const away = outcome.name === event.away_team;
        const home = outcome.name === event.home_team;
        if (key === 'spreads' && (away || home) && Number.isFinite(outcome.point)) {
          book[away ? game.away : game.home] = formatSpread(outcome.point) + ' (' + price(outcome.price) + ')';
          if (home) observations.push({book:bookmaker.title, feed:feedName, line:outcome.point});
        } else if (key === 'h2h' && (away || home)) {
          book[away ? 'Away ML' : 'Home ML'] = price(outcome.price);
        } else if (key === 'totals' && ['Over','Under'].includes(outcome.name) && Number.isFinite(outcome.point)) {
          book[outcome.name] = outcome.point + ' (' + price(outcome.price) + ')';
        }
      }
    }
    if (Object.keys(book).length > 3) books.push(book);
  }
  return {books, observations};
}

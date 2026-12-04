import {probabilities, published, ranked} from './analysis.mjs';
import {bettingSplits} from './splits.mjs';
import {espn, parseEvents} from './schedule.mjs';
import {getOdds, marketRows} from './odds.mjs';
import {recordSpreads} from './history.mjs';

function record(rows) {
  const wins = rows.filter(row => row.points > row.allowed).length;
  const losses = rows.filter(row => row.points < row.allowed).length;
  return rows.length ? [wins, losses, rows.length-wins-losses].join('-') : '—';
}

function history(events, team, cutoff) {
  return parseEvents(events).filter(game => game.final &&
    Date.parse(game.date) < cutoff && [game.aid, game.hid].includes(team) &&
    Number.isFinite(game.a) && Number.isFinite(game.h))
    .sort((a,b) => Date.parse(a.date) - Date.parse(b.date))
    .map(game => {
      const home = game.hid === team;
      return {game, home, points:home ? game.h : game.a, allowed:home ? game.a : game.h};
    });
}

function teamStats(rows) {
  const average = key => rows.length ? rows.reduce((sum,row) => sum+row[key],0)/rows.length : null;
  return {Games:rows.length, Record:record(rows), 'Last five':record(rows.slice(-5)),
    Home:record(rows.filter(row => row.home)), Away:record(rows.filter(row => !row.home)),
    'Points/game':average('points'), 'Allowed/game':average('allowed')};
}

function projection([away,home], game, league) {
  if (Math.min(away.Games,home.Games) < 4) return null;
  const advantage = game.neutral ? 0 : league === 'NFL' ? 1.5 : 2;
  return [(away['Points/game']+home['Allowed/game']-advantage)/2,
    (home['Points/game']+away['Allowed/game']+advantage)/2];
}

export async function matchup(league, game, env) {
  const warnings = game.schedule_snapshot
    ? ['Live schedule unavailable. Matchup and archived lines are shown from published snapshots.'] : game.cbs_schedule ? ['Schedule from CBS Sports. Sportsbook lines from The Odds API when available.'] :
    game.odds_schedule ? ['ESPN schedule unavailable. Matchup and sportsbook lines come from The Odds API.'] : [];
  const year = game.season ?? Number(game.date.slice(0,4)) - Number(Number(game.date.slice(5,7)) < 3);
  const sources = await Promise.allSettled([
    game.schedule_snapshot || game.odds_schedule || game.cbs_schedule ? {} : espn(league,'/summary',{event:game.id}),
    ...[game.aid,game.hid].map(id => id ? espn(league,'/teams/'+id+'/schedule',{season:year}) : {}),
    env.ODDS_API_KEY && !game.final && !game.date_only ? getOdds(league,env.ODDS_API_KEY) : [],
    bettingSplits({...game,final:game.final || game.date_only},league),
  ]);
  const data = (index, warning, fallback) => {
    if (sources[index].status === 'fulfilled') return sources[index].value;
    warnings.push(warning);
    return fallback;
  };
  const detail = data(0,'ESPN matchup details unavailable.',{});
  const logs = [game.aid,game.hid].map((id,i) => history(
    data(i+1,'One team history feed is unavailable.',{}).events ?? [],id,Date.parse(game.date)));
  const teams = logs.map(teamStats);
  const recent = logs.flatMap((rows,i) => rows.slice(-5).reverse().map(row => ({
    Team:i === 0 ? game.away : game.home, Opponent:row.home ? row.game.away : row.game.home,
    Date:row.game.date.slice(0,10), Score:row.points + '–' + row.allowed,
    Result:row.points > row.allowed ? 'Win' : row.points < row.allowed ? 'Loss' : 'Tie',
  })));
  if (!env.ODDS_API_KEY) warnings.push('Odds API is not configured on this server.');
  const {books, observations} = marketRows(data(3,'Odds API feed unavailable.',[]),game);
  let spreadHistory = [];
  try {
    spreadHistory = await recordSpreads(env.DB,game,observations);
  } catch {
    warnings.push('Spread history storage unavailable.');
  }
  const injuries = (detail.injuries ?? []).flatMap(group => (group.injuries ?? []).map(item => ({
    Team:group.team?.displayName, Player:item.athlete?.displayName, Status:item.status,
  })));
  const snapshot = published(game);
  books.push(...snapshot.books.filter(row => !books.some(book => book.Sportsbook === row.Sportsbook)));
  const score = projection(teams,game,league);
  return {game, score, analysts:snapshot.analysts, analyst_records:snapshot.records,
    probabilities:probabilities(game,books,score,logs), ranked:ranked(books,game,detail,snapshot),
    ...data(4,'Betting splits unavailable.',{splits:[],splits_live:false}),
    score_source:'Gridiron scoring baseline using season scoring and points allowed.',
    books, teams, recent, injuries, history:spreadHistory, warnings,
    retrieved:new Date().toISOString()};
}

import {cbsTeamPage,parseCbsResults,parseCbsRoster} from './cbs.mjs';
import {probabilities, published, ranked} from './analysis.mjs';
import {bettingSplits} from './splits.mjs';
import {centralDay, espn, parseEvents} from './schedule.mjs';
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

function espnRoster(data) {
  function players(items) {
    return items.flatMap(item => item.items ? players(item.items) :
      item.displayName || item.fullName ? [{
        '#':item.jersey, Player:item.displayName || item.fullName,
        Position:item.position?.abbreviation, Status:item.status?.type,
      }] : []);
  }
  return players(data.athletes ?? []);
}

export async function matchup(league, game, env) {
  const warnings = game.schedule_snapshot
    ? ['Live schedule unavailable. Matchup and archived lines are shown from published snapshots.'] : game.cbs_schedule ? ['Schedule from CBS Sports. Sportsbook lines from The Odds API when available.'] :
    game.odds_schedule ? ['ESPN schedule unavailable. Matchup and sportsbook lines come from The Odds API.'] : [];
  const year = game.season ?? Number(game.date.slice(0,4)) - Number(Number(game.date.slice(5,7)) < 3);
  const ids = [game.aid,game.hid];
  const cbsTeams = [game.away_cbs,game.home_cbs];
  const cutoff = game.date_only ? game.date : centralDay(new Date(game.date));
  const sources = await Promise.allSettled([
    game.schedule_snapshot || game.odds_schedule || game.cbs_schedule ? {} : espn(league,'/summary',{event:game.id}),
    ...ids.map((id,i) => cbsTeams[i]
      ? cbsTeamPage(cbsTeams[i],'schedule').then(html=>parseCbsResults(html,league,cutoff))
      : id ? espn(league,'/teams/'+id+'/schedule',{season:year})
        .then(data=>history(data.events ?? [],id,Date.parse(game.date))) : []),
    env.ODDS_API_KEY && !game.final && !game.date_only ? getOdds(league,env.ODDS_API_KEY) : [],
    bettingSplits({...game,final:game.final || game.date_only},league),
    ...ids.map((id,i) => cbsTeams[i]
      ? cbsTeamPage(cbsTeams[i],'roster').then(html=>parseCbsRoster(html,league))
      : id ? espn(league,'/teams/'+id+'/roster',{}).then(espnRoster) : []),
  ]);
  const data = (index, warning, fallback) => {
    if (sources[index].status === 'fulfilled') return sources[index].value;
    warnings.push(warning);
    return fallback;
  };
  const detail = data(0,'ESPN matchup details unavailable.',{});
  const logs = ids.map((_,i) => data(i+1,'One team history feed is unavailable.',[]));
  const rosters = ids.map((_,i) => data(i+5,'One team roster feed is unavailable.',[]));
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
    score_source:score ? 'Projected from each team’s completed games, scoring and points allowed. Results: '+
      (game.cbs_schedule ? 'CBS Sports.' : 'ESPN.') :
      'A projection needs at least four completed games for each team.',
    roster_source:game.cbs_schedule ? 'CBS Sports' : 'ESPN',
    books, teams, recent, injuries, rosters, history:spreadHistory, warnings,
    retrieved:new Date().toISOString()};
}

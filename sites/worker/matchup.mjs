import {splitMovement} from './split-history.mjs';
import {displayInjury,gameActives,supplementalInjuries} from './availability.mjs';
import {cbsTeamPage,parseCbsResults} from './cbs.mjs';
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
    supplementalInjuries(league,game),
  ]);
  const data = (index, warning, fallback) => {
    if (sources[index].status === 'fulfilled') return sources[index].value;
    warnings.push(warning);
    return fallback;
  };
  const detail = data(0,'ESPN matchup details unavailable.',{});
  const logs = ids.map((_,i) => data(i+1,'One team history feed is unavailable.',[]));
  const rosters = gameActives(detail,ids);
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
    Team:group.team?.displayName, Player:item.athlete?.displayName, Position:item.athlete?.position?.abbreviation,
    Injury:item.details?.type ?? item.details?.location ?? item.type?.description, Status:item.status,
  })));
  const supplemental = data(5,'Supplemental injury report unavailable.',[]);
  const names = new Set(supplemental.map(row=>row.Team+'|'+row.Player));
  const reports = [...supplemental,...injuries.filter(row=>!names.has(row.Team+'|'+row.Player))];
  const splitFeed = data(4,'Betting splits unavailable.',{splits:[],splits_live:false});
  let split_changes = [];
  try {
    split_changes = await splitMovement(env.DB,game,splitFeed);
  } catch {
    warnings.push('DraftKings split movement history is unavailable.');
  }
  if (!split_changes.some(row=>row.Market==='Spread')) split_changes.push(...(splitFeed.split_snapshots ?? []));
  const injuryReport = reports.map(row=>displayInjury(row,
    rosters[row.Team===game.away ? 0 : row.Team===game.home ? 1 : -1]?.map(player=>player.Player) ?? []));
  const snapshot = published(game);
  const latestQuote = books.flatMap(book=>Object.values(book.quote_updated ?? {}))
    .filter(value=>Number.isFinite(Date.parse(value))).sort().at(-1);
  const injuryReports = [...new Set(injuryReport.map(row=>row.Source ?
    new URL(row.Source).hostname.replace(/^www\./,'') : 'ESPN'))];
  const source_status = [
    {Source:game.source, Data:'Schedule', Status:game.schedule_snapshot ? 'Saved snapshot' : 'Loaded',
      Website:game.source_url},
    {Source:game.cbs_schedule ? 'CBS Sports' : 'ESPN', Data:'Team results',
      Status:logs.every(log=>log.length) ? 'Loaded' : logs.some(log=>log.length) ? 'One team loaded' : 'No results available'},
    {Source:'The Odds API',Data:'Sportsbook lines',
      Status:books.length ? 'Quotes available' : sources[3].status === 'rejected' ? 'Feed unavailable' :
        game.final ? 'Game final' : 'No current quotes', Updated:latestQuote, Website:'https://the-odds-api.com/'},
    {Source:'DraftKings Network',Data:'Betting splits',
      Status:splitFeed.splits_live ? 'Loaded' : splitFeed.splits.length || split_changes.some(row=>row.archived) ?
        'Saved snapshot available' : 'No current splits', Updated:splitFeed.splits_observed, Website:splitFeed.splits_source},
    ...injuryReports.map(Source=>({Source,Data:'Injury report',Status:'Report available',
      Website:injuryReport.find(row=>row.Source && new URL(row.Source).hostname.replace(/^www\./,'')===Source)?.Source})),
  ];
  if (injuryReports.length===0) source_status.push({Source:'Injury feeds',Data:'Injury report',
    Status:sources[5].status==='rejected' ? 'Feed unavailable' : 'No matchup report available'});
  books.push(...snapshot.books.filter(row => !books.some(book => book.Sportsbook === row.Sportsbook)));
  const score = projection(teams,game,league);
  return {game, score, analysts:snapshot.analysts, analyst_records:snapshot.records,
    probabilities:probabilities(game,books,score,logs), ranked:ranked(books,game,detail,snapshot,score,logs),
    ...splitFeed, split_changes, source_status,
    score_source:score ? 'Projected from each team’s completed games, scoring and points allowed. Results: '+
      (game.cbs_schedule ? 'CBS Sports.' : 'ESPN.') :
      'A projection needs at least four completed games for each team.',
    roster_source:'ESPN game roster',
    books, teams, recent, injuries:injuryReport, rosters, history:spreadHistory, warnings,
    retrieved:new Date().toISOString()};
}

import {fetchWithTimeout} from './fetch.mjs';
import {cbsSchedule} from './cbs.mjs';
import {getOdds} from './odds.mjs';
import snapshots from './snapshots.mjs';
const central = new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Chicago', dateStyle: 'short' });
export const leagueSlugs = new Map([['NFL', 'nfl'], ['College Football', 'college-football']]);

export function centralDay(date) {
  const parts = Object.fromEntries(central.formatToParts(date).map(({type,value}) => [type,value]));
  return [parts.year, parts.month.padStart(2,'0'), parts.day.padStart(2,'0')].join('-');
}

function offset(day, count) {
  const date = new Date(day + 'T00:00:00Z');
  date.setUTCDate(date.getUTCDate() + count);
  return date.toISOString().slice(0, 10);
}

const playoffs = [
  ['Wild Card', '2027-01-16', '2027-01-18'],
  ['Divisional Round', '2027-01-23', '2027-01-24'],
  ['AFC & NFC Championships', '2027-01-31', '2027-01-31'],
  ['Super Bowl LXI', '2027-02-14', '2027-02-14'],
];
const postseason = [
  ['Week 14 · Conference Championships', '2026-12-01', '2026-12-07'],
  ['Week 15', '2026-12-08', '2026-12-14'],
  ['CFP First Round', '2026-12-18', '2026-12-19', /(?:CFP|College Football Playoff).*first round|first round.*(?:CFP|College Football Playoff)/i],
  ['CFP Quarterfinals', '2026-12-30', '2027-01-01', /quarterfinal|Fiesta Bowl|Cotton Bowl|Peach Bowl|Rose Bowl/i],
  ['CFP Semifinals', '2027-01-14', '2027-01-15', /semifinal|Orange Bowl|Sugar Bowl/i],
  ['CFP National Championship', '2027-01-25', '2027-01-25', /national championship|national title/i],
];

export function rounds(league) {
  const pro = league === 'NFL';
  const opener = pro ? '2026-09-09' : '2026-08-25';
  const regular = Array.from({length: pro ? 18 : 14}, (_, index) => [
    'Week ' + (index + Number(pro)), offset(opener, index * 7), offset(opener, index * 7 + 6)
  ]);
  return [...regular, ...(pro ? playoffs : postseason)];
}

export function parseEvents(events) {
  return events.flatMap(event => {
    const competition = event.competitions?.[0];
    const away = competition?.competitors?.find(team => team.homeAway === 'away');
    const home = competition?.competitors?.find(team => team.homeAway === 'home');
    if (!away?.team?.id || !home?.team?.id || !/^\d+$/.test(event.id) ||
        !Number.isFinite(Date.parse(event.date))) return [];
    const status = (event.status || competition.status)?.type;
    return [{
      id: String(event.id), date: event.date, season: event.season?.year,
      away: away.team.displayName, home: home.team.displayName,
      aid: String(away.team.id), hid: String(home.team.id),
      away_aliases: [away.team.shortDisplayName, away.team.location].filter(Boolean),
      home_aliases: [home.team.shortDisplayName, home.team.location].filter(Boolean),
      away_logo: away.team.logo, home_logo: home.team.logo,
      a: Number(away.score?.value ?? away.score ?? 0),
      h: Number(home.score?.value ?? home.score ?? 0),
      venue: competition.venue?.fullName ?? 'Unknown',
      status: status?.description || status?.shortDetail || 'Scheduled',
      final: Boolean(status?.completed && ['STATUS_FINAL', 'STATUS_FINAL_OVERTIME'].includes(status.name)),
      neutral: Boolean(competition.neutralSite),
      event_label: [event.name, ...(competition.notes ?? []).map(note => note.headline)].join(' '),
      source: 'ESPN scoreboard',
    }];
  });
}

export async function espn(league, route, params) {
  const failures = [];
  for (const host of ['site.api.espn.com', 'site.web.api.espn.com']) {
    const url = new URL('/apis/site/v2/sports/football/' + leagueSlugs.get(league) + route, 'https://' + host);
    url.search = new URLSearchParams(params);
    try {
      const response = await fetchWithTimeout(url, {headers:{Accept:'application/json'}}, 6000);
      if (response.ok) return await response.json();
      failures.push(host + ' HTTP ' + response.status);
    } catch (error) {
      failures.push(host + ' ' + String(error?.message ?? 'request failed').slice(0,180));
    }
  }
  throw new Error(failures.join('; '));
}

export async function gamesFor(league, [label, start, end, filter], key) {
  const dates = value => value.replaceAll('-', '');
  const params = {dates: dates(start) + '-' + dates(end), limit:'400'};
  if (league === 'College Football') params.groups = '80';
  const inWindow = game => {
    const day = game.date_only ? game.date : centralDay(new Date(game.date));
    return start <= day && day <= end && (!filter || filter.test(game.event_label));
  };
  const sort = games => games.sort((left, right) => Date.parse(left.date) - Date.parse(right.date));
  try {
    const result = await espn(league, '/scoreboard', params);
    if (!Array.isArray(result.events)) throw new Error('Scoreboard response missing events');
    return sort(parseEvents(result.events).filter(inWindow));
  } catch (error) {
    if (!filter) {
      try {
        const cbsGames = (await cbsSchedule(league,label,'2026')).filter(inWindow);
        if (cbsGames.length) return sort(cbsGames);
      } catch (failure) {
        console.warn('CBS Sports schedule unavailable', league,
          String(failure?.message ?? failure).slice(0,180));
      }
    }
    if (key && !filter) {
      try {
        const odds = await getOdds(league,key);
        const games = odds.flatMap(event => {
          if (!/^[a-z0-9]+$/i.test(event.id) || !event.away_team || !event.home_team ||
              !Number.isFinite(Date.parse(event.commence_time))) return [];
          return [{id:'odds-'+event.id, date:event.commence_time, away:event.away_team, home:event.home_team,
            status:'Sportsbook schedule', source:'The Odds API', odds_schedule:true}];
        }).filter(inWindow);
        if (games.length) return sort(games);
      } catch {
        // Preserve the ESPN error for diagnostics without exposing the odds request URL.
      }
    }
    throw error;
  }
}

export function publishedSchedule(league, [, start, end, filter]) {
  if (filter) return [];
  if (league === 'NFL') {
    if (start > '2026-12-03' || end < '2026-12-07') return [];
    return snapshots.flatMap((row,index) => row.type !== 'nfl' ? [] : [{
      id:'published-'+index, date:'2026-12-06', date_only:true, period:'Dec 3–7',
      away:row.away.replace(/^Team /,''), home:row.home.replace(/^Team /,''),
      status:'Published Week 13 preview', source:'Published analyst preview', schedule_snapshot:true,
    }]);
  }
  return snapshots.flatMap((row, index) => {
    if (row.type === 'nfl' || row.date < start || row.date > end) return [];
    return [{id:row.id || 'published-' + index, date:row.date,
      date_only:true, away:row.away, home:row.home, status:'Published schedule snapshot',
      source:'Published analyst preview', schedule_snapshot:true}];
  }).sort((left,right) => left.date.localeCompare(right.date));
}

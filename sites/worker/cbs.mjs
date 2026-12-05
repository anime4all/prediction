import {fetchWithTimeout} from './fetch.mjs';

const origin = 'https://www.cbssports.com';
const eastern = new Intl.DateTimeFormat('en-US', {timeZone:'America/New_York', hour:'numeric', hourCycle:'h23'});
const plain = html => html.replace(/<[^>]+>/g,' ').replace(/&nbsp;|&#160;/gi,' ')
  .replace(/&amp;/gi,'&').replace(/\s+/g,' ').trim();
const name = slug => slug.replace(/-fla-/, '-').split('-').map(word =>
  ['utsa','ucla','lsu','tcu','smu','usc','unlv','uab','ucf','utep','utsa','byu','fiu','fau'].includes(word)
    ? word.toUpperCase() : word[0].toUpperCase()+word.slice(1)).join(' ');

function tableRows(html) {
  return [...html.matchAll(/<tr\b[^>]*\bTableBase-bodyTr\b[^>]*>[\s\S]*?<\/tr>/gi)]
    .map(([row]) => [...row.matchAll(/<td\b[^>]*>([\s\S]*?)<\/td>/gi)].map(match=>match[1]));
}

function kickoff(day, clock) {
  const [, hours, minutes, period] = clock;
  const hour = Number(hours)%12 + (period.toLowerCase() === 'pm' ? 12 : 0);
  const date = new Date(day+'T00:00:00Z');
  // At noon UTC the Eastern offset is unambiguous, including DST transition dates.
  const noon = new Date(date.getTime()+12*3600000);
  const offset = 12-Number(eastern.format(noon));
  date.setUTCHours(hour+offset,Number(minutes));
  return date.toISOString();
}

export function parseCbsSchedule(html) {
  const games = [];
  for (const cells of tableRows(html)) {
    if (cells.length < 3) continue;
    const teams = cells.slice(0,2).map(cell=>/\/teams\/([A-Z0-9]+)\/([a-z0-9-]+)\//.exec(cell));
    const link = /href="(\/(?:nfl|college-football)\/gametracker\/(preview|live|recap)\/(?:NFL|NCAAF)_(\d{4})(\d{2})(\d{2})_([A-Z0-9]+)@([A-Z0-9]+)\/)"/.exec(cells[2]);
    if (!link || teams.some(team=>!team)) continue;
    const [, path, phase, year, month, day, awayCode, homeCode] = link;
    const date = [year,month,day].join('-');
    const clock = /\b(\d{1,2}):(\d{2})\s*(am|pm)\b/i.exec(plain(cells[2]));
    const eventId = [year+month+day,awayCode,homeCode].join('-');
    const final = phase === 'recap';
    const teamPath = team => team.input.match(/href="(\/(?:nfl|college-football)\/teams\/[A-Z0-9]+\/[a-z0-9-]+\/)"/)?.[1];
    const logo = cell => /src="(https:\/\/sports\.cbsimg\.net\/fly\/images\/team-logos\/\d+\.svg)"/.exec(cell)?.[1];
    games.push({
      id:'cbs-'+eventId, date:clock ? kickoff(date,clock) : date, date_only:!clock,
      away:name(teams[0][2]), home:name(teams[1][2]),
      away_aliases:[plain(cells[0]).replace(/^\d+\s+/, '')],
      home_aliases:[plain(cells[1]).replace(/^\d+\s+/, '')],
      away_logo:logo(cells[0]), home_logo:logo(cells[1]),
      away_cbs:teamPath(teams[0]), home_cbs:teamPath(teams[1]),
      venue:cells.length >= 5 ? plain(cells[4]) : undefined,
      status:final ? 'Final' : clock ? 'Scheduled' : 'Time unavailable',
      final, event_label:plain(cells[2]), cbs_schedule:true,
      source:'CBS Sports', source_url:origin+path,
    });
  }
  return [...new Map(games.map(game=>[game.id,game])).values()];
}

export async function cbsSchedule(league, label, season) {
  const week = /^Week (\d+)/.exec(label)?.[1];
  if (!week || Number(week) < 1) return [];
  const route = league === 'NFL' ? '/nfl/schedule/' : '/college-football/schedule/FBS/';
  const url = new URL(route+season+'/regular/'+week+'/', origin);
  const response = await fetchWithTimeout(url,{headers:{Accept:'text/html'}},6500);
  if (!response.ok) throw new Error('CBS Sports HTTP '+response.status);
  return parseCbsSchedule(await response.text());
}


export function parseCbsResults(html, league, cutoff) {
  const dateColumn = league === 'NFL' ? 1 : 0;
  const regular = league === 'NFL' ? html.split(/<h2\b[^>]*>\s*Regular season\s*<\/h2>/i)[1] : html;
  if (!regular) return [];
  return tableRows(regular).flatMap(cells => {
    const date = /\b([A-Za-z]{3} \d{1,2}, \d{4})\b/.exec(plain(cells[dateColumn] ?? ''))?.[1];
    const opponentCell = cells[dateColumn+1] ?? '';
    const opponent = /\/teams\/[A-Z0-9]+\/([a-z0-9-]+)\//.exec(opponentCell)?.[1];
    const result = /^([WLT])\s+(\d+)\s*[-–]\s*(\d+)\b/.exec(plain(cells[dateColumn+2] ?? ''));
    if (!date || !opponent || !result) return [];
    const day = new Date(date+' UTC');
    if (!Number.isFinite(day.getTime()) || day.toISOString().slice(0,10) >= cutoff) return [];
    const [, outcome, a, b] = result;
    const high = Math.max(Number(a),Number(b)), low = Math.min(Number(a),Number(b));
    const home = /^vs\b/i.test(plain(opponentCell));
    return [{
      game:{date:day.toISOString(), ...(home ? {away:name(opponent)} : {home:name(opponent)})},
      home, points:outcome === 'L' ? low : high, allowed:outcome === 'W' ? low : high,
    }];
  }).sort((left,right)=>left.game.date.localeCompare(right.game.date));
}

export function parseCbsRoster(html, league) {
  const rows = tableRows(html).flatMap(cells => {
    const player = /class="CellPlayerName--long"[\s\S]*?<a\b[^>]*>([^<]+)<\/a>/i.exec(cells[1] ?? '')?.[1];
    const position = plain(cells[2] ?? '');
    if (!player || !position) return [];
    return [{
      '#':plain(cells[0]), Player:plain(player), Position:position,
      Height:plain(cells[3] ?? ''), Weight:plain(cells[4] ?? ''),
      ...(league === 'NFL' ? {Experience:plain(cells[6] ?? ''), College:plain(cells[7] ?? '')} :
        {Class:plain(cells[5] ?? ''), Hometown:plain(cells[6] ?? '')}),
    }];
  });
  return [...new Map(rows.map(row=>[row.Player+'|'+row['#']+'|'+row.Position,row])).values()];
}

const teamPages = new Map();
export async function cbsTeamPage(team, section) {
  if (!/^\/(?:nfl|college-football)\/teams\/[A-Z0-9]+\/[a-z0-9-]+\/$/.test(team) ||
      !['schedule','roster'].includes(section)) return '';
  const url = new URL(team+section+'/',origin);
  let cached = teamPages.get(url.href);
  if (!cached || cached.expires <= Date.now()) {
    if (teamPages.size >= 160) teamPages.delete(teamPages.keys().next().value);
    const promise = fetchWithTimeout(url,{headers:{Accept:'text/html'}},7000).then(response => {
      if (!response.ok) throw new Error('CBS Sports team page HTTP '+response.status);
      return response.text();
    });
    cached = {promise,expires:Date.now()+300000};
    teamPages.set(url.href,cached);
  }
  try {
    return await cached.promise;
  } catch (error) {
    if (teamPages.get(url.href) === cached) teamPages.delete(url.href);
    throw error;
  }
}

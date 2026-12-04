import {fetchWithTimeout} from './fetch.mjs';

const origin = 'https://www.cbssports.com';
const eastern = new Intl.DateTimeFormat('en-US', {timeZone:'America/New_York', hour:'numeric', hourCycle:'h23'});
const plain = html => html.replace(/<[^>]+>/g,' ').replace(/&nbsp;|&#160;/gi,' ')
  .replace(/&amp;/gi,'&').replace(/\s+/g,' ').trim();
const name = slug => slug.replace(/-fla-/, '-').split('-').map(word =>
  ['utsa','ucla','lsu','tcu','smu','usc','unlv','uab','ucf','utep','utsa','byu','fiu','fau'].includes(word)
    ? word.toUpperCase() : word[0].toUpperCase()+word.slice(1)).join(' ');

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
  for (const [row] of html.matchAll(/<tr\b[^>]*\bTableBase-bodyTr\b[^>]*>[\s\S]*?<\/tr>/gi)) {
    const cells = [...row.matchAll(/<td\b[^>]*>([\s\S]*?)<\/td>/gi)].map(match=>match[1]);
    if (cells.length < 3) continue;
    const teams = cells.slice(0,2).map(cell=>/\/teams\/([A-Z0-9]+)\/([a-z0-9-]+)\//.exec(cell));
    const link = /href="(\/(?:nfl|college-football)\/gametracker\/(preview|live|recap)\/(?:NFL|NCAAF)_(\d{4})(\d{2})(\d{2})_([A-Z0-9]+)@([A-Z0-9]+)\/)"/.exec(cells[2]);
    if (!link || teams.some(team=>!team)) continue;
    const [, path, phase, year, month, day, awayCode, homeCode] = link;
    const date = [year,month,day].join('-');
    const clock = /\b(\d{1,2}):(\d{2})\s*(am|pm)\b/i.exec(plain(cells[2]));
    const eventId = [year+month+day,awayCode,homeCode].join('-');
    const final = phase === 'recap';
    games.push({
      id:'cbs-'+eventId, date:clock ? kickoff(date,clock) : date, date_only:!clock,
      away:name(teams[0][2]), home:name(teams[1][2]),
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

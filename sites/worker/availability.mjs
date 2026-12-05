import {centralDay} from './schedule.mjs';
import {fetchWithTimeout} from './fetch.mjs';

const cbs = 'https://www.cbssports.com/nfl/injuries/';
const collegeReports = new Map([
  ['cbs-20261204-JAXST-LIB','https://www.lines.com/ncaaf/game/gamecocks-vs-flames/17405'],
  ['401869535','https://www.lines.com/ncaaf/game/gamecocks-vs-flames/17405'],
]);
const reports = new Map();
const clean = html => html.replace(/<[^>]+>/g,' ').replace(/&nbsp;|&#160;/gi,' ')
  .replace(/&#0*39;|&apos;/gi,"'").replace(/&amp;/gi,'&').replace(/\s+/g,' ').trim();
const rows = table => [...table.matchAll(/<tr\b[^>]*>([\s\S]*?)<\/tr>/gi)]
  .map(([,row])=>[...row.matchAll(/<td\b[^>]*>([\s\S]*?)<\/td>/gi)].map(([,cell])=>cell));
const key = value => String(value ?? '').toLowerCase().replace(/[^a-z0-9]/g,'');

async function loadReport(url) {
  let cached = reports.get(url);
  if (!cached || cached.expires < Date.now()) {
    const promise = fetchWithTimeout(url,{headers:{Accept:'text/html'}},6500).then(response=>{
      if (!response.ok) throw new Error('Injury report HTTP '+response.status);
      return response.text();
    });
    cached = {promise,expires:Date.now()+5*60000};
    reports.set(url,cached);
  }
  return cached.promise;
}

export function cbsInjuries(html, game) {
  const sections = [...html.matchAll(/<h4\b[^>]*>([\s\S]*?)<\/h4>(?:(?!<h4\b)[\s\S])*?(<table\b[\s\S]*?<\/table>)/gi)];
  return sections.flatMap(([,heading,table])=>{
    const team = /\/nfl\/teams\/[A-Z0-9]+\/([a-z0-9-]+)\//.exec(heading)?.[1];
    const name = [game.away,game.home].find(candidate=>team && key(candidate)===key(team));
    if (!name) return [];
    return rows(table).flatMap(cells=>{
      const player = /class="CellPlayerName--long"[\s\S]*?<a\b[^>]*>([^<]+)<\/a>/i.exec(cells[0] ?? '')?.[1];
      if (!player || cells.length < 5) return [];
      return [{Team:name, Player:clean(player), Position:clean(cells[1]), Updated:clean(cells[2]),
        Injury:clean(cells[3]), Status:clean(cells[4]), Source:cbs}];
    });
  });
}

export function linesInjuries(html, game, url) {
  const tables = [...html.matchAll(/<table\b[^>]*class="[^"]*\binjuries-table\b[^"]*"[^>]*>([\s\S]*?)<\/table>/gi)];
  const gamecocks = [game.away,game.home].find(team=>team.startsWith('Jacksonville State'));
  const liberty = [game.away,game.home].find(team=>team.startsWith('Liberty'));
  if (tables.length !== 2 || !gamecocks || !liberty) return [];
  return tables.flatMap(([,table],i)=>rows(table).flatMap(cells=>{
    if (cells.length < 4) return [];
    const [player,position,status,injury]=cells.map(cell=>clean(cell.replace(/<div class="table-hidden-title">[\s\S]*?<\/div>/gi,'')));
    return player && status ? [{Team:i===0 ? gamecocks : liberty,Player:player,Position:position,
      Injury:injury,Status:status,Source:url}] : [];
  }));
}

const conferenceGames = [
  ['Wake Forest','Miami','2026-12-05-wake-forest-at-miami'],
  ['Toledo','Buffalo','2026-12-05-toledo-at-buffalo'],
  ['Texas','Georgia','2026-12-05-texas-at-georgia'],
  ['Indiana','UCLA','2026-12-05-indiana-at-ucla'],
  ['North Texas','UTSA','2026-12-05-north-texas-at-utsa'],
];

export function conferenceInjuries(html, game, url) {
  const updated = /Latest:\s*([^<]{1,100})/i.exec(html)?.[1]?.trim();
  const sections = [...html.matchAll(/<h3\b[^>]*>\s*<a\b[^>]*>([^<]+)<\/a>[\s\S]*?<\/h3>(?:(?!<h[23]\b)[\s\S])*?(<table\b[\s\S]*?<\/table>)/gi)];
  return sections.flatMap(([,heading,table])=>{
    const school = clean(heading);
    const team = [game.away,game.home].find(name=>name===school || name.startsWith(school+' '));
    if (!team || !table.includes('Report history')) return [];
    return rows(table).flatMap(cells=>{
      if (cells.length !== 4) return [];
      const [player,Position,Status] = cells.map(clean);
      const Player = player.replace(/\s+#\d+$/, '');
      return Player && Status ? [{Team:team,Player,Position,Status,Injury:'Not disclosed',
        Updated:updated,Source:url}] : [];
    });
  });
}

export async function supplementalInjuries(league, game) {
  if (league === 'NFL') {
    // This feed is current team reporting, so do not attach it to old games.
    if (Math.abs(Date.parse(game.date)-Date.now()) > 7*86400000) return [];
    return cbsInjuries(await loadReport(cbs),game);
  }
  const day = game.date_only ? game.date : centralDay(new Date(game.date));
  const match = day === '2026-12-05' && conferenceGames.find(([a,b])=>
    (game.away.startsWith(a) && game.home.startsWith(b)) || (game.home.startsWith(a) && game.away.startsWith(b)));
  if (match) {
    const url = 'https://kickoffstatus.com/games/'+match[2]+'/';
    return conferenceInjuries(await loadReport(url),game,url);
  }
  const url = collegeReports.get(game.id);
  return url ? linesInjuries(await loadReport(url),game,url) : [];
}

export function gameActives(detail, ids) {
  return ids.map(id=>{
    if (!id) return [];
    const roster = (detail.rosters ?? []).find(team=>String(team.team?.id)===String(id));
    return (roster?.roster ?? []).flatMap(entry=>{
      const player = entry.athlete;
      if (!player || entry.active !== true || entry.didNotPlay === true) return [];
      const name=player.displayName ?? player.fullName;
      return name ? [{'#':entry.jersey ?? player.jersey,Player:name,Position:entry.position?.abbreviation ?? player.position?.abbreviation}] : [];
    });
  });
}

export function injuryStatus(value) {
  const text = String(value ?? '').trim();
  if (/\b(?:will not play|ruled out|inactive|out for (?:the )?(?:game|season)|injured reserve|reserve\/pup|reserve\/nfi)\b/i.test(text) ||
      /(?:^|[.;]\s*)out(?:\s*[.:-]|$)|^ir\b/i.test(text)) return 'Out';
  if (/\bdoubtful\b/i.test(text)) return 'Doubtful';
  if (/\b(?:questionable|game[- ]time decision|uncertain)\b/i.test(text)) return 'Questionable';
  if (/\b(?:probable|expected to play|likely to play|should play|good to go)\b/i.test(text)) return 'Expected to play';
  if (/\b(?:cleared to play|will play|available for|active for)\b|^(?:active|available|cleared)$/i.test(text)) return 'Available';
  return 'Unconfirmed';
}

export function displayInjury(row, activePlayers) {
  const match = activePlayers.some(player=>key(player)===key(row.Player));
  const report = row.Status ?? '';
  return {...row, Injury:row.Injury?.trim() || 'Not disclosed',
    Status:match ? 'Available' : injuryStatus(report), 'Report detail':report};
}

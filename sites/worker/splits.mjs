import {fetchWithTimeout} from './fetch.mjs';
const source = 'https://dknetwork.draftkings.com/draftkings-sportsbook-betting-splits/';
const collegeQuery = '?tb_edate=n7days&tb_eg=87637&tb_emt=0';
const teamKey = name => name.toLowerCase().replace(/[^a-z0-9]/g,'');
const easternDate = new Intl.DateTimeFormat('en-US',{timeZone:'America/New_York',month:'numeric',day:'numeric'});
const pageCache = new Map();

export function parseSplits(html, game) {
  const tag = /<[^>]+>/g;
  const text = value => value.replace(tag,' ').replace(/&nbsp;|&#160;/gi,' ')
    .replace(/&minus;|&#8722;|−/g,'-').replace(/\s+/g,' ').trim();
  const stripped = html.replace(/<(script|style)\b[^>]*>[\s\S]*?<\/\1>/gi,'');
  const sections = [...stripped.matchAll(/<h([3-6])\b[^>]*>([\s\S]*?)<\/h\1>([\s\S]*?)(?=<h[3-6]\b|$)/gi)];
  const sideFor = value => {
    const key = teamKey(value);
    for (const side of ['away','home']) {
      const names = [game[side],...(game[side+'_aliases'] ?? [])].map(teamKey);
      if (key && names.includes(key)) return side === 'home' ? 'Home' : 'Away';
    }
    return null;
  };
  const dateKey = easternDate.format(new Date(game.date));
  const matches = sections.filter(([, ,heading,content]) => {
    const sides = text(heading).split(/\s+(?:@|vs\.?)\s+/i).map(sideFor);
    const date = /\b(\d{1,2})\/(\d{1,2})\b/.exec(text(content).slice(0,70));
    return sides.length === 2 && sides.includes('Home') && sides.includes('Away') &&
      date && [Number(date[1]),Number(date[2])].join('/') === dateKey;
  });
  if (matches.length !== 1) return [];
  const markets = text(matches[0][3]).split(/\b(Moneyline|Spread|Total)\b/);
  const rows = [];
  for (let i=1;i<markets.length;i+=2) {
    const market=markets[i];
    const offers=[...markets[i+1].matchAll(/(.+?)\s+([+-]\d{3,4})\s+(\d{1,3})\s*%\s+(\d{1,3})\s*%/g)];
    const pair=offers.flatMap(([,label,odds,handle,bets])=>{
      const quoted=/^(.+?)\s+([+-]?\d+(?:\.\d+)?)$/.exec(label.trim());
      const team=market === 'Moneyline' ? label.trim() : quoted?.[1];
      if (!team) return [];
      const side=market === 'Total' ? ({over:'Over',under:'Under'})[team.toLowerCase()] : sideFor(team);
      if (!side || Number(handle)>100 || Number(bets)>100) return [];
      return [{Market:market,Side:side,Line:quoted && market !== 'Moneyline' ? Number(quoted[2]) : null,
        Odds:Number(odds),Handle:Number(handle),Bets:Number(bets)}];
    });
    if(pair.length===2 && pair[0].Side!==pair[1].Side &&
      ['Handle','Bets'].every(field=>Math.abs(pair[0][field]+pair[1][field]-100)<=1)) rows.push(...pair);
  }
  return rows;
}

export async function bettingSplits(game, league) {
  const url = source + (league === 'College Football' ? collegeQuery : '');
  const distance = Date.parse(game.date)-Date.now();
  if (!game.final && distance > 0 && distance <= 7*86400000) {
    try {
      let cached = pageCache.get(url);
      if (!cached || cached.expires <= Date.now()) {
        const promise = fetchWithTimeout(url,{redirect:'error'},5000).then(response => {
          if (!response.ok) throw new Error('DraftKings splits unavailable');
          return response.text();
        });
        cached = {promise,expires:Date.now()+300000};
        pageCache.set(url,cached);
      }
      const rows = parseSplits(await cached.promise,game);
      if (rows.length) return {splits:rows,splits_source:url,splits_live:true};
    } catch {
      // Fall back to the published snapshot, where one exists.
    }
  }
  const rows = game.id === '401858318' ? [
    ['Spread','Away',3,-110,46,59],['Spread','Home',-3,-110,54,41],
    ['Moneyline','Away',null,136,61,30],['Moneyline','Home',null,-162,39,70],
    ['Total','Over',57.5,-105,84,91],['Total','Under',57.5,-115,16,9],
  ] : [];
  return {splits:rows.map(([Market,Side,Line,Odds,Handle,Bets])=>({Market,Side,Line,Odds,Handle,Bets})),
    splits_source:url,splits_live:false};
}

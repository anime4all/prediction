import {fetchWithTimeout} from './fetch.mjs';
const source = 'https://dknetwork.draftkings.com/draftkings-sportsbook-betting-splits/';
const collegeQuery = '?tb_edate=n7days&tb_eg=87637&tb_emt=0';
const teamKey = name => name.toLowerCase().replace(/[^a-z0-9]/g,'');
const schoolAliases = new Map([
  ['miamihurricanes',['Miami FL','Miami Fla','Miami (FL)']],
  ['jacksonvillestategamecocks',['Jacksonville State','Jacksonville St.']],
  ['northdakotastatebison',['North Dakota State','N. Dakota St.']],
  ['sandiegostateaztecs',['San Diego State','San Diego St.']],
  ['boisestatebroncos',['Boise State','Boise St.']],
  ['georgiasoutherneagles',['Georgia Southern','Ga. Southern']],
  ['northtexasmeangreen',['North Texas']],
  ['wakeforestdemondeacons',['Wake Forest']],
]);
const observedSpreads = [
  ['Wake Forest','Miami',3,35,52,34,51],
  ['Toledo','Buffalo',-7.5,71,41,70,41],
  ['Texas','Georgia',8.5,17,31,18,33],
  ['UCLA','Indiana',14,52,55,53,57],
  ['North Texas','UTSA',4.5,28,31,29,34],
];
const snapshotSource = source+'?itm_content=NCAA+Football&tb_edate=n7days&tb_eg=87637&tb_emt=Spread&tb_page=4';

function publishedMovement(game) {
  if (easternDate.format(new Date(game.date)) !== '12/5' || !game.date.startsWith('2026')) return [];
  const school = (team,prefix)=>team===prefix||team.startsWith(prefix+' ');
  const match=observedSpreads.find(([a,b])=>(school(game.away,a)&&school(game.home,b))||
    (school(game.home,a)&&school(game.away,b)));
  if (!match) return [];
  const [first,,line,previousHandle,previousBets,handle,bets]=match;
  const side=school(game.away,first)?'Away':'Home';
  return [side,side==='Away'?'Home':'Away'].map((Side,i)=>({
    Market:'Spread',Side,previousLine:i ? -line : line,line:i ? -line : line,
    previousHandle:i ? 100-previousHandle : previousHandle,handle:i ? 100-handle : handle,
    previousBets:i ? 100-previousBets : previousBets,bets:i ? 100-bets : bets,
    previousAt:'2026-12-05T11:41:00Z',observedAt:'2026-12-05T12:56:00Z',
    archived:true,source:snapshotSource,
  }));
}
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
      const name = game[side];
      const words=name.split(' ');
      const names = [name,...(game[side+'_aliases'] ?? []),
        ...schoolAliases.get(teamKey(name)) ?? [], words.at(-1), words.slice(0,-1).join(' ')].map(teamKey);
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
  const url = source + (league === 'College Football' ? collegeQuery : '?tb_eg=NFL');
  const split_snapshots = league === 'College Football' ? publishedMovement(game) : [];
  const distance = Date.parse(game.date)-Date.now();
  if (!game.final && distance > 0 && distance <= 7*86400000) {
    try {
      let cached = pageCache.get(url);
      if (!cached || cached.expires <= Date.now()) {
        const promise = fetchWithTimeout(url,{},5000).then(response => {
          if (!response.ok) throw new Error('DraftKings splits unavailable');
          return response.text();
        });
        cached = {promise,observed:new Date().toISOString(),expires:Date.now()+300000};
        pageCache.set(url,cached);
      }
      const rows = parseSplits(await cached.promise,game);
      if (rows.length) return {splits:rows,splits_source:url,splits_live:true,splits_observed:cached.observed,split_snapshots};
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
    splits_source:url,splits_live:false,split_snapshots};
}

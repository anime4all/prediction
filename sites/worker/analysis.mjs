import snapshots from './snapshots.mjs';
import {centralDay} from './schedule.mjs';

const encode = key => JSON.stringify(key);
const signed = value => value >= 0 ? '+' + value : String(value);
const mean = values => values.reduce((total,value) => total+value,0)/values.length;
const implied = price => price < 0 ? -price/(100-price) : 100/(100+price);
const sideName = (game,side) => ({Away:game.away, Home:game.home})[side] ?? side;
const swap = side => ({Away:'Home',Home:'Away'})[side] ?? side;

export function published(game) {
  const day = game.date_only ? game.date : centralDay(new Date(game.date));
  function match(entry, away, home) {
    if (entry.type === 'nfl') {
      return day >= '2026-12-03' && day <= '2026-12-07' &&
        [away,away.split(' ').at(-1)].includes(entry.away.split(' ').at(-1)) &&
        [home,home.split(' ').at(-1)].includes(entry.home.split(' ').at(-1));
    }
    const school = (team,name) => team === name || team.startsWith(name+' ');
    return day === entry.date && school(away,entry.away) && school(home,entry.home);
  }
  const exact = snapshots.find(row => row.id === game.id);
  const original = exact ?? snapshots.find(row => (row.type !== 'id' || game.cbs_schedule) && match(row,game.away,game.home));
  const reversed = !original && snapshots.find(row => (row.type !== 'id' || game.cbs_schedule) && match(row,game.home,game.away));
  const found = original || reversed;
  if (!found) return {analysts:[], records:[], estimates:[], books:[]};
  const keyFor = ([market,side,line]) => [market,reversed ? swap(side) : side,line];
  return {
    analysts:found.analysts.map(({Side, Line, ...row}) => {
      const label = sideName(game,reversed ? swap(Side) : Side);
      return {...row, Pick: label + (row.Market === 'Spread' ? ' '+signed(Line) :
        row.Market === 'Total' ? ' '+Line : '')};
    }),
    records:found.records.map(row => ({...row,key:keyFor(row.key)})),
    estimates:found.estimates.map(([key,models]) => [keyFor(key),models]),
    books:found.books.map(({[found.away]:away,[found.home]:home,'Away ML':awayMoney,'Home ML':homeMoney,...row}) => ({
      ...row, [game.away]:reversed ? home : away, [game.home]:reversed ? away : home,
      'Away ML':reversed ? homeMoney : awayMoney, 'Home ML':reversed ? awayMoney : homeMoney,
    })),
  };
}

function offer(value) {
  const found = /^(PK|[+-]?\d+(?:\.\d+)?) \(([+-]\d+)\)$/.exec(value ?? '');
  return found ? [found[1] === 'PK' ? 0 : Number(found[1]),Number(found[2])] : [null,null];
}

export function ranked(books, game, detail, published) {
  const modelsByKey = new Map(published.estimates.map(([key,models]) => [encode(key),{...models}]));
  const predictor = detail.predictor;
  const away = Number(predictor?.awayTeam?.gameProjection);
  const home = Number(predictor?.homeTeam?.gameProjection);
  if (away >= 0 && home >= 0 && Math.abs(away+home-100) <= 0.2) {
    for (const [side,value] of [['Away',away],['Home',home]]) {
      const key = encode(['Moneyline',side,null]);
      modelsByKey.set(key,{...modelsByKey.get(key),'ESPN Analytics':[value/(away+home),null]});
    }
  }
  const best = new Map();
  const markets = [['Moneyline','Away','Away ML'],['Moneyline','Home','Home ML'],
    ['Spread','Away',game.away],['Spread','Home',game.home],['Total','Over','Over'],['Total','Under','Under']];
  for (const book of books) {
    for (const [market,side,column] of markets) {
      const [line,price] = market === 'Moneyline' ? [null,Number(book[column])] : offer(book[column]);
      if (!Number.isInteger(price) || Math.abs(price) < 100) continue;
      const key = [market,side,line];
      const id = encode(key);
      const models = modelsByKey.get(id);
      if (!models) continue;
      const break_even = implied(price);
      if (best.has(id) && best.get(id).break_even <= break_even) continue;
      const backing = published.records.filter(row => row.eligible && encode(row.key) === id);
      const chance = mean(Object.values(models).map(([value]) => value));
      const gap = Math.round((chance-break_even)*1e6)/1e6;
      best.set(id,{key,price,book,models,break_even,backing,chance,gap,
        recommended:gap > 0 && Object.keys(models).length >= 2 && backing.length > 0});
    }
  }
  return [...best.values()].sort((a,b) => Number(b.recommended)-Number(a.recommended) ||
    b.gap-a.gap || b.backing.length-a.backing.length || Object.keys(b.models).length-Object.keys(a.models).length);
}

export function probabilities(game, books, score, logs) {
  const percent = value => Math.round(value*100)+'%';
  return [true,false].flatMap(spread => {
    const market = spread ? 'Spread' : 'Full-game total';
    const [first,second] = spread ? [game.home,game.away] : ['Over','Under'];
    let trials = [];
    if (score && logs.every(log => log.length >= 4)) {
      const residuals = logs.map(log => {
        const values = log.map(row => spread ? row.points-row.allowed : row.points+row.allowed);
        const average = mean(values);
        return values.map(value => value-average);
      });
      const base = spread ? score[1]-score[0] : score[0]+score[1];
      trials = residuals[0].flatMap(a => residuals[1].map(h =>
        Math.round(base+(spread ? h-a : h+a)/Math.SQRT2)));
    }
    return books.flatMap(book => {
      const [line,price] = offer(book[first]), [other,secondPrice] = offer(book[second]);
      if (line === null || other !== (spread ? -line : line)) return [];
      const threshold = spread ? -line : line;
      const wins = trials.filter(value => value > threshold).length;
      const losses = trials.filter(value => value < threshold).length;
      const prices = [price,secondPrice].map(implied);
      const fair = [price,secondPrice].every(value => Math.abs(value) >= 100)
        ? prices.map(value => (value/(prices[0]+prices[1])*100).toFixed(1)+'%').join(' / ') : '—';
      return [{'Market':market,'Selection order':spread ? first+' '+signed(line)+' / '+second+' '+signed(other) : 'Over / Under '+line,
        Sportsbook:book.Sportsbook,'Line source':book.Feed,
        'Gridiron estimate':trials.length ? percent(wins/trials.length)+' / '+percent(losses/trials.length) : '—',
        'Push estimate':trials.length ? percent((trials.length-wins-losses)/trials.length) : '—',
        'Market implied (no vig)':fair}];
    });
  });
}

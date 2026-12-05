const markets = ['Spread','Moneyline','Total'];

export async function splitMovement(db, game, feed) {
  if (!db) return [];
  if (feed.splits_live && feed.splits_observed) {
    const writes = markets.flatMap(market=>{
      const selections = feed.splits.filter(row=>row.Market===market)
        .sort((a,b)=>a.Side.localeCompare(b.Side))
        .map(({Side,Line,Handle,Bets})=>({Side,Line,Handle,Bets}));
      if (selections.length !== 2) return [];
      const data = JSON.stringify(selections);
      return [db.prepare(`INSERT INTO betting_split_history (game,market,observed,selections)
        SELECT ?,?,?,? WHERE NOT EXISTS (
          SELECT 1 FROM (
            SELECT observed,selections FROM betting_split_history WHERE game=? AND market=?
            ORDER BY sequence DESC LIMIT 1
          ) WHERE observed >= ? OR selections = ?
        )`).bind(game.id,market,feed.splits_observed,data,game.id,market,feed.splits_observed,data)];
    });
    if (writes.length) await db.batch(writes);
  }
  const comparisons = await db.batch(markets.map(market=>db.prepare(
    `SELECT market,observed,selections FROM betting_split_history
      WHERE game=? AND market=? ORDER BY sequence DESC LIMIT 2`).bind(game.id,market)));
  return comparisons.flatMap(({results})=>{
    if (results.length !== 2) return [];
    const [latest,previous] = results;
    const baseline = JSON.parse(previous.selections);
    return JSON.parse(latest.selections).flatMap(row=>{
      const before = baseline.find(item=>item.Side===row.Side);
      if (!before) return [];
      return [{Market:latest.market,Side:row.Side,previousLine:before.Line,line:row.Line,
        previousHandle:before.Handle,handle:row.Handle,previousBets:before.Bets,bets:row.Bets,
        previousAt:previous.observed,observedAt:latest.observed}];
    });
  });
}

export async function recordSpreads(db, game, observations, time = new Date()) {
  if (!game.final && Date.parse(game.date) > time.getTime() && observations.length) {
    const checked = time.toISOString();
    const writes = observations.flatMap(({book, feed, line}) => [
      db.prepare(`INSERT INTO spread_history (game, book, feed, observed, line)
        SELECT ?, ?, ?, ?, ? WHERE ? IS NOT (
          SELECT line FROM spread_history WHERE game=? AND book=? AND feed=?
          ORDER BY sequence DESC LIMIT 1
        )`).bind(game.id, book, feed, checked, line, line, game.id, book, feed),
      db.prepare(`INSERT INTO spread_checks (game, book, feed, checked) VALUES (?, ?, ?, ?)
        ON CONFLICT (game, book, feed) DO UPDATE SET checked=MAX(checked, excluded.checked)`)
        .bind(game.id, book, feed, checked),
    ]);
    await db.batch(writes);
  }
  const {results} = await db.prepare(`SELECT h.book AS "Book", h.feed AS "Feed",
    h.observed AS "Observed", h.line AS "Home spread", c.checked AS "Last checked"
    FROM spread_history h LEFT JOIN spread_checks c USING (game, book, feed)
    WHERE h.game=? ORDER BY h.sequence`).bind(game.id).all();
  return results;
}

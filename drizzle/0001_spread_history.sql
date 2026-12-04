CREATE TABLE spread_history (
  sequence INTEGER PRIMARY KEY,
  game TEXT NOT NULL,
  book TEXT NOT NULL,
  feed TEXT NOT NULL,
  observed TEXT NOT NULL,
  line REAL NOT NULL
);
--> statement-breakpoint
CREATE INDEX spread_history_game ON spread_history (game, book, feed, sequence);
--> statement-breakpoint
CREATE TABLE spread_checks (
  game TEXT NOT NULL,
  book TEXT NOT NULL,
  feed TEXT NOT NULL,
  checked TEXT NOT NULL,
  PRIMARY KEY (game, book, feed)
);

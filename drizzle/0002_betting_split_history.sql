CREATE TABLE betting_split_history (
  sequence INTEGER PRIMARY KEY,
  game TEXT NOT NULL,
  market TEXT NOT NULL,
  observed TEXT NOT NULL,
  selections TEXT NOT NULL
);
--> statement-breakpoint
CREATE INDEX betting_split_game_market ON betting_split_history (game, market, sequence);

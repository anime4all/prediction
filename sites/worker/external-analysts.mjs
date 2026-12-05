const pickswise = 'Pickswise';
const sportsline = 'SportsLine';
const action = 'Action Network';
const pwCollege = 'https://www.pickswise.com/college-football/news/college-football-best-bets-saturday-december-5-feat-wake-forest-vs-miami-texas-vs-georgia/';
const pwParlay = 'https://www.pickswise.com/college-football/news/college-football-parlay-picks-saturday-december-5/';
const pwNFL = 'https://www.pickswise.com/nfl/news/nfl-week-13-best-bets-top-picks-for-sundays-games/';
const slCollege = 'https://www.sportsline.com/cfb/news/college-football-odds-lines-spreads-picks-predictions-betting-advice-for-championship-week-2026-from-proven-model/';
const slNFL = 'https://www.sportsline.com/nfl/news/nfl-odds-lines-spreads-2026-week-13-picks-predictions-from-proven-model/';
const stuckey = 'https://www.actionnetwork.com/ncaaf/college-football-predictions-picks-best-bets-stuckey-conference-championships-saturday-dec-5';

const reports = [
  ['2026-12-05','Wake Forest','Miami',[
    [pickswise,'Sam Avellone','Spread','Wake Forest +3','-106',pwCollege,'2026-12-04'],
    [pickswise,'Andrew Wilsher','Total','Over 57.5','-110',pwParlay,'2026-12-05','Parlay leg'],
    [sportsline,'SportsLine Projection Model','Spread','Miami -3',null,slCollege,'2026-12-05','Public model forecast'],
    [sportsline,'SportsLine Projection Model','Total','Under 57.5',null,slCollege,'2026-12-05','53% of simulations'],
    [action,'Stuckey','Spread','Wake Forest +3',null,stuckey,'2026-12-05'],
    [action,'Collin Wilson','Spread','Wake Forest +3.5','-116',
      'https://www.actionnetwork.com/ncaaf/wake-forest-demon-deacons-vs-miami-hurricanes-prediction-pick-odds-acc-championship-saturday-dec-5','2026-12-05'],
  ]],
  ['2026-12-05','Toledo','Buffalo',[
    [action,'Stuckey','Spread','Toledo -7.5',null,stuckey,'2026-12-05'],
  ]],
  ['2026-12-05','Texas','Georgia',[
    [pickswise,'Sam Avellone','Spread','Georgia -7.5','-115',pwCollege,'2026-12-04'],
    [pickswise,'Andrew Wilsher','Total','Under 43.5','-110',pwParlay,'2026-12-05','Parlay leg'],
    [action,'Stuckey','Spread','Georgia -8.5',null,stuckey,'2026-12-05','Lean'],
    [action,'Stuckey','Total','Under 44.5',null,stuckey,'2026-12-05'],
  ]],
  ['2026-12-05','UCLA','Indiana',[
    [pickswise,'Andrew Wilsher','Spread','Indiana -13.5','-115',pwParlay,'2026-12-05','Parlay leg'],
    [action,'Stuckey','Spread','Indiana -14',null,stuckey,'2026-12-05'],
  ]],
  ['2026-12-06','Detroit','Atlanta',[
    [pickswise,'Ricky Dimon','Spread','Detroit Lions -4.5','-118',pwNFL,'2026-12-04'],
    [sportsline,'SportsLine Projection Model','Spread','Detroit Lions -6.5',null,slNFL,'2026-12-04','Public model forecast'],
    [action,'Kody Malstrom','Total','Under 55.5','-116','https://www.actionnetwork.com/nfl-game/detroit-lions-atlanta-falcons/291012',null,'Public expert pick'],
  ]],
  ['2026-12-06','Cincinnati','Cleveland',[
    [action,'Stuckey','Spread','Cleveland Browns +8.5','-110','https://www.actionnetwork.com/nfl-game/cincinnati-bengals-cleveland-browns/291011',null,'Public expert pick'],
  ]],
  ['2026-12-06','Washington','Tennessee',[
    [sportsline,'SportsLine Projection Model','Spread','Washington Commanders -3.5',null,slNFL,'2026-12-04','58% of simulations'],
    [sportsline,'SportsLine Projection Model','Total','Over 43',null,slNFL,'2026-12-04','53% of simulations'],
  ]],
  ['2026-12-06','Philadelphia','Arizona',[
    [pickswise,'Aaron Taylor','Spread','Philadelphia Eagles -4.5','-105',pwNFL,'2026-12-04'],
  ]],
  ['2026-12-06','Buffalo Bills','New England',[
    [pickswise,'Sam Avellone','Spread','Buffalo Bills -8.5','-113',pwNFL,'2026-12-04'],
  ]],
  ['2026-12-06','Houston','Pittsburgh',[
    [pickswise,'Chris Farley','Total','Under 37.5','-108',pwNFL,'2026-12-04'],
  ]],
];

export function externalAnalystPicks(game, date) {
  const starts = (team,school)=>team===school || team.startsWith(school+' ');
  const entry=reports.find(([day,a,b])=>date===day &&
    ((starts(game.away,a)&&starts(game.home,b)) || (starts(game.away,b)&&starts(game.home,a))));
  return (entry?.[3] ?? []).map(([Publisher,Analyst,Market,Pick,price,Source,Published,Notes])=>({
    Publisher,Analyst,Market,Pick,'Published odds':price,Published,Source,Notes,
  }));
}

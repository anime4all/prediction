const draftKings = 'DraftKings Network';
const vegasInsider = 'VegasInsider';
const draftBase = 'https://dknetwork.draftkings.com/2026/12/04/';
const draftSaturday = 'https://dknetwork.draftkings.com/2026/12/05/';
const saturdayScript = draftSaturday+'the-saturday-script-college-football-best-bets-picks-predictions-conference-championship-games-on-12-05-26/';
const nflStraight = 'https://dknetwork.draftkings.com/2026/12/02/nfl-week-13-picks-and-predictions-straight-up-picks/';
const nflSpread = draftBase+'nfl-week-13-pickem-picks-and-predictions/';
const vegasBase = 'https://www.vegasinsider.com/college-football/';
const cheatSheet = draftBase+'college-football-predictions-picks-conference-championship-week-cheat-sheet/';

// Published selections, using the price and market reported in the linked article.
const games = [
  ['2026-12-04','Jacksonville State','Liberty',[
    [draftKings,'Blake Krass','Spread','Jacksonville State +13.5','-110',
      draftBase+'liberty-flames-vs-jacksonville-state-gamecocks-prediction-pick-for-2026-conference-usa-championship-game/'],
  ]],
  ['2026-12-04','Texas Tech','Utah',[
    [draftKings,'Bryan Armetta','Total','Under 61.5','-108',
      draftBase+'texas-tech-red-raiders-vs-utah-utes-pick-prediction-for-big-12-championship-game-on-friday-12-4-26/'],
    [draftKings,'Julian Edlow','Total','Over 61.5','-110',cheatSheet],
    [vegasInsider,'Dylan Wilkerson','Spread','Utah -2.5','-115',
      vegasBase+'texas-tech-vs-utah-prediction-odds-december-4-2026/'],
  ]],
  ['2026-12-04','Louisiana Tech','Georgia Southern',[
    [draftKings,'Sam Connon','Spread','Georgia Southern -3','-112',
      draftBase+'louisiana-tech-bulldogs-vs-georgia-southern-eagles-prediction-pick-for-2026-sun-belt-championship/'],
  ]],
  ['2026-12-04','San Diego State','Boise State',[
    [draftKings,'Blake Krass','Team total','San Diego State under 20.5','-120',
      draftBase+'boise-state-broncos-vs-san-diego-state-aztecs-prediction-pick-for-2026-pac-12-championship-game/'],
  ]],
  ['2026-12-04','North Dakota State','New Mexico',[
    [draftKings,'Julian Edlow','Spread','North Dakota State +10.5','-125',cheatSheet],
    [draftKings,'Bryan Armetta','Team total','New Mexico under 24.5','-130',
      draftBase+'north-dakota-state-bison-vs-new-mexico-lobos-pick-prediction-for-mountain-west-conference-championship-game-on-friday-12-4-26/'],
    [vegasInsider,'Dylan Wilkerson','Total','Under 39.5','-106',
      vegasBase+'north-dakota-state-vs-new-mexico-prediction-odds-december-4-2026/'],
  ]],
  ['2026-12-05','Toledo','Buffalo',[
    [draftKings,'Sam Connon','Spread','Toledo -7.5','-112',
      draftSaturday+'toledo-rockets-vs-buffalo-bulls-prediction-pick-for-2026-mac-championship/'],
    [draftKings,'Dan Johnson','Spread','Buffalo +7.5','-110',saturdayScript,'Projected score: Toledo 27, Buffalo 23'],
  ]],
  ['2026-12-05','Texas','Georgia',[
    [draftKings,'Blake Krass','Total','Under 43.5','-105',
      draftSaturday+'georgia-bulldogs-vs-texas-longhorns-prediction-pick-for-2026-sec-championship-game/'],
    [draftKings,'Dan Johnson','Total','Under 43.5','-110',saturdayScript,'Projected score: Georgia 24, Texas 14'],
  ]],
  ['2026-12-05','UCLA','Indiana',[
    [draftKings,'Sam Connon','Spread','Indiana -14','-115',
      draftSaturday+'ucla-bruins-vs-indiana-hoosiers-prediction-pick-for-2026-big-ten-championship/'],
    [draftKings,'Dan Johnson','Spread','Indiana -14','-110',saturdayScript,'Projected score: Indiana 31, UCLA 13'],
  ]],
  ['2026-12-05','Wake Forest','Miami',[
    [draftKings,'Caleb Wilfinger','Spread','Wake Forest +3','-110',
      draftSaturday+'wake-forest-demon-deacons-vs-miami-hurricanes-prediction-pick-for-college-football-on-saturday-12-5-26/'],
    [draftKings,'Dan Johnson','Spread','Miami -3','-108',saturdayScript,'Projected score: Miami 31, Wake Forest 24'],
    [draftKings,'Julian Edlow','Spread','Miami -3','-110',cheatSheet],
    [vegasInsider,'Dylan Wilkerson','Spread','Wake Forest +3.5','-115',
      vegasBase+'wake-forest-vs-miami-prediction-odds-december-5-2026/'],
  ]],
  ['2026-12-05','North Texas','UTSA',[
    [draftKings,'Dan Johnson','Spread','UTSA -4.5','-110',saturdayScript,'Projected score: UTSA 31, North Texas 23'],
    [draftKings,'Julian Edlow','Spread','North Texas +4.5','-105',cheatSheet],
    [vegasInsider,'Dylan Wilkerson','Total','Over 54.5','-106',
      vegasBase+'north-texas-vs-utsa-prediction-odds-december-5-2026/'],
  ]],
  ...[
    ['2026-12-06','Detroit','Atlanta','Detroit Lions'],
    ['2026-12-06','Cincinnati','Cleveland','Cincinnati Bengals','Cleveland Browns +7.5'],
    ['2026-12-06','Jacksonville','Chicago','Chicago Bears','Chicago Bears -3.5'],
    ['2026-12-06','Washington','Tennessee','Washington Commanders','Tennessee Titans +5.5'],
    ['2026-12-06','Houston','Pittsburgh','Houston Texans','Houston Texans -2.5'],
    ['2026-12-06','Philadelphia','Arizona','Philadelphia Eagles'],
    ['2026-12-06','Green Bay','New Orleans','Green Bay Packers'],
    ['2026-12-06','San Francisco','New York Giants','San Francisco 49ers'],
  ].map(([day,a,b,winner,spread])=>[day,a,b,[
    [draftKings,'Blake Krass','Moneyline',winner,null,nflStraight,'Published straight-up prediction'],
    ...(spread ? [[draftKings,'Blake Krass','Spread',spread,null,nflSpread,'Published pick’em selection']] : []),
  ]]),
  ['2026-12-07','Dallas','Seattle',[
    [draftKings,'Blake Krass','Spread','Seattle Seahawks -6.5',null,nflSpread,'Published pick’em selection'],
  ]],
];

export function verifiedPublisherPicks(game, date) {
  const school = (team, prefix) => team === prefix || team.startsWith(prefix+' ');
  const match = games.find(([day,first,second])=>day===date &&
    ((school(game.away,first) && school(game.home,second)) ||
     (school(game.home,first) && school(game.away,second))));
  return (match?.[3] ?? []).map(([Publisher,Analyst,Market,Pick,price,Source,Notes])=>({
    Publisher,Analyst,Market,Pick,'Published odds':price,Source,Notes,
  }));
}

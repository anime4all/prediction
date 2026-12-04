const draftKings = 'DraftKings Network';
const vegasInsider = 'VegasInsider';
const draftBase = 'https://dknetwork.draftkings.com/2026/12/04/';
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
  ['2026-12-05','Wake Forest','Miami',[
    [draftKings,'Julian Edlow','Spread','Miami -3','-110',cheatSheet],
    [vegasInsider,'Dylan Wilkerson','Spread','Wake Forest +3.5','-115',
      vegasBase+'wake-forest-vs-miami-prediction-odds-december-5-2026/'],
  ]],
  ['2026-12-05','North Texas','UTSA',[
    [draftKings,'Julian Edlow','Spread','North Texas +4.5','-105',cheatSheet],
    [vegasInsider,'Dylan Wilkerson','Total','Over 54.5','-106',
      vegasBase+'north-texas-vs-utsa-prediction-odds-december-5-2026/'],
  ]],
];

export function verifiedPublisherPicks(game, date) {
  const school = (team, prefix) => team === prefix || team.startsWith(prefix+' ');
  const match = games.find(([day,first,second])=>day===date &&
    ((school(game.away,first) && school(game.home,second)) ||
     (school(game.home,first) && school(game.away,second))));
  return (match?.[3] ?? []).map(([Publisher,Analyst,Market,Pick,price,Source])=>({
    Publisher,Analyst,Market,Pick,'Published odds':price,Source,
  }));
}

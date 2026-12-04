import streamlit as st
import requests, sqlite3, json, math, os, re
from urllib.parse import urlsplit
from html import escape
from html.parser import HTMLParser
from contextlib import contextmanager, closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import mean
import pandas as pd
from streamlit_autorefresh import st_autorefresh

ROOT=Path(__file__).parent
UTC=timezone.utc
LEAGUES={'NFL':'nfl','College Football':'college-football'}
def now(): return datetime.now(UTC).isoformat(timespec='seconds')
@contextmanager
def db(mode):
    with closing(sqlite3.connect(os.environ.get('PREDICTIONS_DB_PATH') or ROOT/'live.sqlite')) as connection, connection:
        connection.execute('CREATE TABLE IF NOT EXISTS records (kind TEXT, id TEXT, payload TEXT, PRIMARY KEY(kind,id))')
        yield connection
def save(mode,kind,id,data):
    with db(mode) as c: c.execute('INSERT OR REPLACE INTO records VALUES (?,?,?)',(kind,id,json.dumps(data)))
def load(mode,kind):
    with db(mode) as c: return [json.loads(x[0]) for x in c.execute('SELECT payload FROM records WHERE kind=?',(kind,))]
def get(url,params=None):
    errors=[]
    hosts=['site.api.espn.com','site.web.api.espn.com'] if urlsplit(url).hostname=='site.api.espn.com' else [urlsplit(url).hostname]
    for host in hosts:
        endpoint=url.replace(urlsplit(url).hostname,host,1)
        try:
            r=requests.get(endpoint,params=params,timeout=12,headers={'User-Agent':'Mozilla/5.0','Accept':'application/json'})
            r.raise_for_status()
            data=r.json()
            if not isinstance(data,dict): raise ValueError('Unexpected response format')
            return data
        except requests.HTTPError as e: errors.append(f'{host}: HTTP {e.response.status_code}')
        except (requests.RequestException,ValueError) as e: errors.append(f'{host}: {type(e).__name__}')
    raise RuntimeError('; '.join(errors))
def espn(league): return 'https://site.api.espn.com/apis/site/v2/sports/football/'+LEAGUES[league]

def parse_events(data):
    out=[]
    for e in data.get('events',[]):
        try:
            c=e['competitions'][0]; t={x['homeAway']:x for x in c['competitors']}; a,h=t['away'],t['home']
            status = (e.get('status') or c.get('status') or {}).get('type', {})
            def score(team):
                value = team.get('score')
                if isinstance(value, dict):
                    value = value.get('value', value.get('displayValue'))
                return int(float(value or 0))
            def team_aliases(team):
                return [team.get(key) for key in ('shortDisplayName', 'location', 'displayName') if team.get(key)]
            out.append(dict(id=e['id'],date=e['date'],away=a['team']['displayName'],home=h['team']['displayName'],aid=a['team']['id'],hid=h['team']['id'],status=status.get('description') or status.get('shortDetail') or 'Scheduled',final=bool(status.get('completed') and status.get('name') in ('STATUS_FINAL','STATUS_FINAL_OVERTIME')),a=score(a),h=score(h),season=(e.get('season') or {}).get('year'),neutral=c.get('neutralSite', False),away_aliases=team_aliases(a['team']),home_aliases=team_aliases(h['team']),records=[a.get('records',[]),h.get('records',[])],scoreboard_odds=c.get('odds') or [],venue=c.get('venue',{}).get('fullName','Unknown'),away_logo=a['team'].get('logo',''),home_logo=h['team'].get('logo',''),event_label=' '.join([e.get('name') or '', *[n.get('headline') or '' for n in c.get('notes') or []]]),source='ESPN scoreboard',retrieved=now()))
        except (KeyError,ValueError,IndexError,TypeError): continue
    return out
@st.cache_data(ttl=300,show_spinner=False)
def schedule(league,start,end):
    day=datetime.fromisoformat(start).date(); last=datetime.fromisoformat(end).date(); result={}; errors=[]; successes=0
    if (last-day).days>31: raise RuntimeError('Select a date window of 32 days or fewer.')
    params = {'dates': f'{day:%Y%m%d}-{last:%Y%m%d}', 'limit': 400}
    if league == 'College Football':
        params['groups'] = 80
    try:
        data = get(espn(league) + '/scoreboard', params)
        if 'events' in data:
            return parse_events(data), []
    except RuntimeError:
        pass
    while day<=last:
        params={'dates':day.strftime('%Y%m%d'),'limit':100}
        if league=='College Football': params['groups']=80
        try:
            try: data=get(espn(league)+'/scoreboard',params)
            except RuntimeError:
                if league!='College Football': raise
                data=get(espn(league)+'/scoreboard',{'dates':params['dates']})
                errors.append(f'{day}: default college coverage only (FBS filter failed)')
            if 'events' not in data: raise RuntimeError('Missing events field')
            successes+=1
            for g in parse_events(data): result[g['id']]=g
        except RuntimeError as e: errors.append(f'{day}: {e}')
        day+=timedelta(days=1)
    if not successes: raise RuntimeError(' | '.join(errors))
    return list(result.values()),errors
@st.cache_data(ttl=900,show_spinner=False)
def team_games(league,tid,year):
    return parse_events(get(espn(league)+'/teams/'+tid+'/schedule',{'season':year}))
@st.cache_data(ttl=300,show_spinner=False)
def summary(league, id):
    detail = get(espn(league) + '/summary', {'event': id})
    return dict(detail, _retrieved_at=now())
@st.cache_data(ttl=21600,show_spinner=False)
def odds_feed(league,key, include_more=False, refresh_window=None):
    sport='americanfootball_nfl' if league=='NFL' else 'americanfootball_ncaaf'
    r=requests.get('https://api.the-odds-api.com/v4/sports/'+sport+'/odds',params={'apiKey':key,'regions':('us,us2' if include_more else 'us'),'markets':'spreads,h2h,totals','oddsFormat':'american'},timeout=20)
    if not r.ok: raise RuntimeError('Odds provider HTTP '+str(r.status_code))
    return r.json(),r.headers.get('x-requests-remaining','Unknown'),now()
def stats(games,tid,cutoff):
    rows=[]
    for g in sorted(games,key=lambda x:x['date']):
        if not g['final'] or g['date']>=cutoff or tid not in (g['aid'],g['hid']): continue
        home=g['hid']==tid; p,q=(g['h'],g['a']) if home else (g['a'],g['h']); rows.append((p,q,home,g))
    def rec(rs): return f"{sum(p>q for p,q,*_ in rs)}-{sum(p<q for p,q,*_ in rs)}-{sum(p==q for p,q,*_ in rs)}"
    return {'Games':len(rows),'Record':rec(rows) if rows else '—','Last five':rec(rows[-5:]) if rows else '—','Home':rec([r for r in rows if r[2]]) if rows else '—','Away':rec([r for r in rows if not r[2]]) if rows else '—','Points/game':mean([r[0] for r in rows]) if rows else None,'Allowed/game':mean([r[1] for r in rows]) if rows else None},rows

def projection(a,h,league,neutral=False):
    if min(a['Games'],h['Games'])<4: return None
    advantage=0 if neutral else (1.5 if league=='NFL' else 2.0)
    return ((a['Points/game']+h['Allowed/game'])/2-advantage/2,(h['Points/game']+a['Allowed/game'])/2+advantage/2)
def normalize(s): return ''.join(x for x in s.lower() if x.isalnum())
def odds_rows(feed,g):
    matches=[e for e in feed if normalize(e['away_team'])==normalize(g['away']) and normalize(e['home_team'])==normalize(g['home']) and abs((datetime.fromisoformat(e['commence_time'].replace('Z','+00:00'))-datetime.fromisoformat(g['date'].replace('Z','+00:00'))).total_seconds())<86400]
    rows=[]
    if len(matches)!=1: return rows
    for b in matches[0]['bookmakers']:
        for m in b['markets']:
            for o in m['outcomes']:
                side={'Over':'Over','Under':'Under',matches[0]['away_team']:'Away',matches[0]['home_team']:'Home'}.get(o['name'])
                if side: rows.append(dict(Book=b['title'],Market={'spreads':'Spread','h2h':'Moneyline','totals':'Total'}[m['key']],Side=side,Line=o.get('point',0),Odds=o['price'],Updated=m.get('last_update',b.get('last_update','Unknown'))))
    return rows

def espn_spreads(detail, scoreboard):
    """Return paired team lines from ESPN's event-specific odds."""
    pairs = {}
    for offer in (detail.get('pickcenter') or []) + scoreboard:
        book = (offer.get('provider') or {}).get('name') or 'ESPN feed'
        if book in pairs:
            continue
        market = offer.get('pointSpread') or {}
        try:
            away, home = [
                float(str(((market.get(side) or {}).get('close') or {})['line']).replace('−', '-'))
                for side in ('away', 'home')
            ]
        except (KeyError, ValueError):
            spread = offer.get('spread')
            if not isinstance(spread, (int, float)) or isinstance(spread, bool):
                continue
            away_favorite = (offer.get('awayTeamOdds') or {}).get('favorite') is True
            home_favorite = (offer.get('homeTeamOdds') or {}).get('favorite') is True
            if spread and away_favorite == home_favorite:
                continue
            away = -abs(spread) if away_favorite else abs(spread)
            home = -away
        if math.isfinite(away) and math.isclose(away, -home):
            pairs[book] = (away, home)
    return pairs


ACC_TITLE_GAME = '401858318'
COVERS = 'https://www.covers.com/ncaaf/wake-forest-vs-miami-prediction-picks-dec-5-2026'
ODDSCHECKER = 'https://www.oddschecker.com/us/picks-parlays/football/ncaaf/20261203-wake-forest-vs-miami-odds-picks-predictions-acc-championship-preview'
PUBLISHED_PICKS = {
    ACC_TITLE_GAME: [
        ('Rob Paul', 'Spread', 'Away', 3.5, '', COVERS),
        ('Rob Paul', 'Total', 'Over', 56.5, '', COVERS),
        ('Leon Blackman', 'Spread', 'Home', -3, 'Miami 31–27', ODDSCHECKER),
        ('Leon Blackman', 'Total', 'Over', 56.5, '', ODDSCHECKER),
    ],
}


CHAMPIONSHIP_PICKS = [
    ('04', 'Texas Tech', 'Utah', 'Utah', -2.5, 'Utah', 56, 'Over', 60.5),
    ('04', 'North Dakota State', 'New Mexico', 'New Mexico', -7.5, 'New Mexico', 71, 'Under', 39.5),
    ('04', 'Louisiana Tech', 'Georgia Southern', 'Georgia Southern', -2.5, 'Georgia Southern', 56, 'Over', 52.5),
    ('04', 'Jacksonville State', 'Liberty', 'Liberty', -13.5, 'Liberty', 82, 'Under', 51.5),
    ('04', 'San Diego State', 'Boise State', 'Boise State', -16.5, 'Boise State', 86, 'Over', 57.5),
    ('05', 'UCLA', 'Indiana', 'UCLA', 14.5, 'Indiana', 83, 'Under', 38.5),
    ('05', 'Texas', 'Georgia', 'Georgia', -7.5, 'Georgia', 73, 'Under', 44.5),
    ('05', 'Toledo', 'Buffalo', 'Toledo', -7.5, 'Toledo', 72, 'Under', 49.5),
    ('05', 'North Texas', 'UTSA', 'UTSA', -6.5, 'UTSA', 70, 'Over', 55.5),
]
CHAMPIONSHIP_ARTICLE = 'https://www.covers.com/ncaaf/conference-championship-predictions-2026'
CHAMPIONSHIP_MODEL = 'https://www.covers.com/ncaaf/college-football-ai-predictions-week-14-conference-championships-2026'
CHAMPIONSHIP_SCORES = {
    'Texas Tech': (29, 34), 'North Dakota State': (16, 25),
    'Louisiana Tech': (21, 28), 'Jacksonville State': (17, 31),
    'San Diego State': (20, 38), 'UCLA': (16, 24), 'Texas': (17, 27),
    'Toledo': (28, 20), 'North Texas': (33, 35),
}


def championship_match(game):
    central = timezone(timedelta(hours=-6))  # December fixtures in this published slate
    date = local_time(game['date']).astimezone(central).date().isoformat()
    sides = ('Away', 'Home')
    teams = (game['away'], game['home'])
    for day, first, second, selection, spread, winner, chance, total_side, total in CHAMPIONSHIP_PICKS:
        if date != f'2026-12-{day}':
            continue
        for order in (teams, teams[::-1]):
            if all(full == school or full.startswith(f'{school} ') for full, school in zip(order, (first, second))):
                team_side = dict(zip((first, second), sides if order == teams else sides[::-1]))
                return first, order == teams, [
                    ('Rob Paul', 'Spread', team_side[selection], spread, '', CHAMPIONSHIP_ARTICLE),
                    ('Rob Paul', 'Moneyline', team_side[winner], 0, f'{chance}% win forecast', CHAMPIONSHIP_ARTICLE),
                    ('Rob Paul', 'Total', total_side, total, '', CHAMPIONSHIP_ARTICLE),
                ]
    return None, False, []


def analyst_picks(mode, game):
    published = PUBLISHED_PICKS.get(game['id']) or championship_match(game)[2] or nfl_week13_picks(game)
    published = [*published, *extra_picks(game), *draftkings_picks(game), *cbs_college_picks(game), *cbs_nfl_pick(game)]
    picks = {(name, market): (side, line, notes, url)
             for name, market, side, line, notes, url in published}
    for pick in load(mode, 'pick'):
        if pick['game'] == game['id']:
            picks[pick['analyst'], pick['market']] = pick['side'], pick['line'], pick['notes'], pick['url']
    return picks


def show_analyst_picks(game, picks):
    st.subheader('Published analyst picks')
    if not picks:
        st.caption('No published analyst picks have been collected for this matchup.')
        return
    entries = []
    for (name, market), (side, line, notes, url) in picks.items():
        selection = pick_description(game, market, side, line)
        entries.append({'Analyst': name, 'Market': 'Over/Under' if market == 'Total' else market, 'Pick': selection,
                        'Score / notes': notes, 'Publisher': publisher(url)})
    st.dataframe(entries, hide_index=True, width='stretch')


KALSHI_API = 'https://external-api.kalshi.com/trade-api/v2/events'
FANDUEL = 'https://www.fanduel.com/research/miami-fl-vs-wake-forest-acc-championship-college-football-odds-picks-best-bets-12-5-2026'
FANDUEL_ANALYST = 'https://www.fanduel.com/research/miami-vs-wake-forest-prediction-picks-best-bets-acc-championship-dec-5'
ROBINHOOD_ACC = 'https://robinhood.com/us/en/prediction-markets/college-football/events/wake-forest-vs-miami-fl'
KALSHI_ACC = 'https://kalshi.com/markets/kxncaafgame/wake-forest-vs-miami-fl/kxncaafgame-26dec05wakemia'
PUBLISHED_PICKS[ACC_TITLE_GAME].append(('Austan Kas', 'Spread', 'Home', -3.5, '', FANDUEL_ANALYST))


def number(value):
    try:
        result = float(str(value).replace('−', '-'))
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def local_time(value):
    return pd.Timestamp(value).tz_convert('America/Chicago')


def aliases(name, extra=()):
    def canonical(value):
        return normalize(value.replace('(FL)', ' Florida').replace('(OH)', ' Ohio')
                         .replace(' St.', ' State'))
    return {canonical(value) for value in (name, *extra) if value}


def pick_contracts(events, game, series):
    date_code = local_time(game['date']).strftime('%y%b%d').upper()
    if game['id'] == ACC_TITLE_GAME:
        ticker = f'{series}-26DEC05WAKEMIA'
        return next((event for event in events if event.get('event_ticker') == ticker), {})
    names = [aliases(game[side], game.get(side + '_aliases', [])) for side in ('away', 'home')]
    matches = []
    for event in events:
        if not event.get('event_ticker', '').startswith(f'{series}-{date_code}'):
            continue
        title = re.sub(r': (Spread|Total Points|Totals)$', '', event.get('title', ''), flags=re.I)
        teams = re.split(r'\s+(?:vs\.?|at|@)\s+', title, flags=re.I)
        if len(teams) == 2 and any(
            all(aliases(team) & options for team, options in zip(teams, order))
            for order in (names, names[::-1])
        ):
            matches.append(event)
    return matches[0] if len(matches) == 1 else {}


@st.cache_data(ttl=180, show_spinner=False)
def kalshi_events(series):
    params = {'series_ticker': series, 'status': 'open', 'limit': 200, 'with_nested_markets': 'true'}
    events = []
    while True:
        response = requests.get(KALSHI_API, params=params, timeout=4)
        response.raise_for_status()
        data = response.json()
        events.extend(data.get('events', []))
        if not data.get('cursor'):
            return events
        params['cursor'] = data['cursor']


def contract_rows(event, kind):
    output = []
    for market in event.get('markets') or []:
        if market.get('status') not in {'active', 'open'}:
            continue
        ticker = market.get('ticker', '')
        if not re.fullmatch(r'[A-Z0-9-]+', ticker):
            continue
        row = {'Market': kind,
               'Contract': market.get('yes_sub_title') or market.get('title') or ticker}
        for side in ('Yes', 'No'):
            ask = number(market.get(f'{side.lower()}_ask_dollars'))
            size = number(market.get(f'{side.lower()}_ask_size_fp'))
            row[side] = f'{ask * 100:g}¢' if ask is not None and 0 < ask < 1 and size != 0 else '—'
        row['Source'] = f'https://kalshi.com/markets_by_ticker/{ticker.lower()}'
        if row['Yes'] != '—' or row['No'] != '—':
            output.append(row)
    return output


def espn_offers(detail, game):
    return (detail.get('pickcenter') or []) + (game.get('scoreboard_odds') or [])


def sportsbook_table(game, detail, live_rows):
    books = {}
    reference_totals = {}
    for row in live_rows:
        book = row['Book']
        entry = books.setdefault(book, {'Sportsbook': book, 'Feed': row.get('Feed', 'The Odds API'), 'Source': row.get('Source')})
        price = f"{row['Odds']:+g}"
        if row['Market'] == 'Spread':
            side = str(row.get('Side', '')).strip().lower()
            if side not in ('away', 'home') or not game.get(side):
                continue
            entry[game[side]] = f"{row['Line']:+g} ({price})"
        elif row['Market'] == 'Total':
            entry[row['Side']] = f"{row['Line']:g} ({price})"
            if row['Side'] == 'Over':
                reference_totals[book] = row['Line']
        elif row['Market'] == 'Moneyline':
            entry[f"{row['Side']} ML"] = price
    offers = espn_offers(detail, game)
    for book, (away, home) in espn_spreads(detail, game.get('scoreboard_odds') or []).items():
        entry = books.setdefault(book, {'Sportsbook': book, 'Feed': 'ESPN'})
        if entry['Feed'] == 'ESPN':
            entry.update({game['away']: f'{away:+g}', game['home']: f'{home:+g}'})
    for offer in offers:
        book = (offer.get('provider') or {}).get('name') or 'ESPN feed'
        entry = books.setdefault(book, {'Sportsbook': book, 'Feed': 'ESPN'})
        for side in ('away', 'home'):
            quote = (((offer.get('moneyline') or {}).get(side) or {}).get('close') or {})
            price = number(quote.get('odds')) or number((offer.get(side + 'TeamOdds') or {}).get('moneyLine'))
            if price is not None and abs(price) >= 100:
                entry.setdefault(f'{side.title()} ML', f'{price:+g}')
        total = number(offer.get('overUnder'))
        if book in reference_totals:
            continue
        market = offer.get('total') or {}
        outcomes = {}
        for side in ('over', 'under'):
            quote = ((market.get(side) or {}).get('close') or {})
            raw_line = str(quote.get('line') or '')
            line = number(re.sub(r'^\s*[ou]\s*', '', raw_line, flags=re.I)) or total
            if line is None or line <= 0:
                continue
            price = number(quote.get('odds'))
            outcomes[side.title()] = (line, f'{line:g} ({price:+g})' if price else f'{line:g}')
        if not outcomes:
            continue
        if entry['Feed'] == 'ESPN':
            entry.update({side: value for side, (_, value) in outcomes.items()})
            if 'Over' in outcomes:
                reference_totals[book] = outcomes['Over'][0]
    add_published_books(game, books, reference_totals)
    return [row for row in books.values() if any(key in row for key in
            (game['home'], game['away'], 'Over', 'Under', 'Away ML', 'Home ML'))], reference_totals


def show_prediction(game, detail, score, source, source_url=None, team_stats=(), logs=((), ())):
    st.subheader('Overall prediction')
    with st.container(border=True):
        if game['final']:
            st.markdown(f"**Final score:** {game['away']} {game['a']} · {game['home']} {game['h']}")
        prediction = detail.get('predictor') or {}
        away_chance = number((prediction.get('awayTeam') or {}).get('gameProjection'))
        home_chance = number((prediction.get('homeTeam') or {}).get('gameProjection'))
        if None in (away_chance, home_chance) and game['id'] == ACC_TITLE_GAME:
            probability = (game['home'], 55.3, 'numberFire via FanDuel Research', FANDUEL)
        elif None not in (away_chance, home_chance) and all(0 <= chance <= 100 for chance in (away_chance, home_chance)):
            team = 'Even matchup' if away_chance == home_chance else game['away'] if away_chance > home_chance else game['home']
            probability = (team, max(away_chance, home_chance), 'ESPN Analytics', None)
        else:
            probability = None
        if score:
            away, home = score
            winner = game['away'] if away > home else game['home'] if home > away else 'Tie'
            winner_col, away_col, home_col = st.columns([2, 1, 1])
            winner_col.metric(':material/emoji_events: Projected winner', winner)
            away_col.metric(f":material/sports_football: {game['away']}", f'{away:g}')
            home_col.metric(f":material/sports_football: {game['home']}", f'{home:g}')
            combined = away + home
            st.write(f'**Projected combined score:** {combined:g} points')
            if source_url:
                st.markdown(f'[{source}]({source_url})')
            else:
                st.caption(source)
            explain_projection(game, detail, score, team_stats, logs, source_url)
        elif not probability:
            st.info('A forecast needs a source-provided prediction or at least four completed games per team.')
        if score is None and probability:
            st.caption('The source provides a straight-up win forecast. A score projection is unavailable.')
            explain_projection(game, detail, None, team_stats, logs, source_url)
        if probability:
            team, chance, provider, link = probability
            label = f'{provider} win forecast · {team} {chance:g}%'
            if link:
                st.markdown(f'[{label}]({link})')
            else:
                st.caption(label)


        show_weather(detail)


def show_markets(game, league, book_rows, odds_enabled):
    st.subheader('Spreads & full-game over/under')
    if book_rows:
        columns = ['Sportsbook', game['away'], game['home'], 'Away ML', 'Home ML', 'Over', 'Under', 'Feed', 'Source']
        frame = pd.DataFrame(book_rows).reindex(columns=columns).rename(columns={
            'Away ML': f"{game['away']} ML", 'Home ML': f"{game['home']} ML"})
        st.dataframe(frame, hide_index=True, width='stretch',
                     column_config={'Source': st.column_config.LinkColumn(display_text='Published lines')})
        st.caption('Over and Under refer to the combined score for both teams. Prices in parentheses are American odds.')
    else:
        st.info('The connected sources have no sportsbook lines for this matchup.')
    if not odds_enabled:
        st.caption('Add an Odds API key in Data settings for more sportsbooks when covered.')
    espn_odds = f'https://www.espn.com/{LEAGUES[league]}/odds'
    cbs_odds = 'https://www.cbssports.com/nfl/odds/' if league == 'NFL' else 'https://www.cbssports.com/college-football/odds/'
    st.markdown(f'[FanDuel Sportsbook](https://sportsbook.fanduel.com) · [ESPN odds]({espn_odds}) · [CBS Sports odds]({cbs_odds})')
def show_prediction_markets(game, league):
    st.markdown('#### Prediction markets')
    st.caption('Kalshi and Robinhood use Yes/No contracts. Prices are cents per $1 contract.')
    kalshi, robinhood = st.columns(2)
    with kalshi:
        st.markdown('**Kalshi**')
        rows = []
        unavailable = False
        if not game['final']:
            prefix = 'KXNFL' if league == 'NFL' else 'KXNCAAF'
            for kind, suffix in [('Point spread', 'SPREAD'), ('Full-game total', 'TOTAL')]:
                series = prefix + suffix
                try:
                    rows.extend(contract_rows(pick_contracts(kalshi_events(series), game, series), kind))
                except (requests.RequestException, ValueError):
                    unavailable = True
        if rows:
            st.dataframe(rows, height=265, hide_index=True, width='stretch',
                         column_config={'Source': st.column_config.LinkColumn(display_text='Open')})
        elif game['id'] == ACC_TITLE_GAME:
            st.markdown(f'[Spread contracts · Miami by more than 3.5]({KALSHI_ACC})')
            st.markdown('[Total contracts · Over 56.5 and other thresholds](https://kalshi.com/markets/kxncaaftotal/game/kxncaaftotal-26dec05wakemia)')
        else:
            st.caption('Kalshi quotes are temporarily unavailable.' if unavailable else 'No open contracts matched this game.')
        st.markdown('[Browse Kalshi football markets](https://kalshi.com/category/sports/football)')
    with robinhood:
        st.markdown('**Robinhood**')
        if game['id'] == ACC_TITLE_GAME:
            st.markdown(f'[Open full-game totals on Robinhood]({ROBINHOOD_ACC}-totals-dec-05-2026/)')
            st.markdown(f'[Open matchup on Robinhood]({ROBINHOOD_ACC}-dec-05-2026-854b92c2/)')
        else:
            category = 'nfl' if league == 'NFL' else 'college-football'
            st.markdown(f'[Browse Robinhood football markets](https://robinhood.com/us/en/prediction-markets/{category}/)')
        st.caption('Robinhood quotes are available on its market pages.')


def show_weather(detail):
    st.markdown('**:material/partly_cloudy_day: Game weather**')
    weather = (detail.get('gameInfo') or {}).get('weather') or {}
    values = [
        ('Temperature', weather.get('temperature'), '°F'),
        ('Precipitation', weather.get('precipitation'), '%'),
        ('Wind gusts', weather.get('gust'), ' mph'),
    ]
    if any(value is not None for _, value, _ in values):
        for column, (label, value, unit) in zip(st.columns(3), values):
            column.metric(label, '—' if value is None else f'{value}{unit}')
        st.caption('Source: ESPN game weather')
    else:
        st.caption('ESPN has no weather report for this matchup.')


DIMERS_ACC = 'https://www.dimers.com/cfb/news/wake-forest-vs-miami-florida-prediction-12-05-2026-ac'
CBS_ACC = 'https://www.cbssports.com/college-football/news/miami-wake-forest-prediction-pick-odds-spread-where-to-watch-live-acc-championship-game-2026/'
VEGAS_ACC = 'https://www.vegasinsider.com/college-football/wake-forest-vs-miami-prediction-odds-december-5-2026/'
VEGAS_LINES = 'https://www.vegasinsider.com/college-football/college-football-odds-week-14-2026/'
DK_SPLITS = 'https://dknetwork.draftkings.com/draftkings-sportsbook-betting-splits/'
DK_COLLEGE_SPLITS = DK_SPLITS + '?tb_edate=n7days&tb_eg=87637&tb_emt=0'
PUBLISHED_PICKS[ACC_TITLE_GAME].extend([
    ('Dylan Wilkerson', 'Spread', 'Away', 3.5, 'VegasInsider', VEGAS_ACC),
    ('Chip Patterson', 'Total', 'Under', 57.5, 'CBS Sports', CBS_ACC),
    ('Tom Fornelli', 'Spread', 'Away', 3.5, 'CBS Sports', CBS_ACC),
    ('Dimers model', 'Moneyline', 'Home', 0, '58.4% win forecast · Miami 29–27', DIMERS_ACC),
])

NFL_WEEK13 = [
    ('Dolphins', 'Broncos', 89.2), ('Patriots', 'Bills', 78.4),
    ('Browns', 'Bengals', 75.7), ('Chargers', 'Buccaneers', 73.1),
    ('Giants', '49ers', 72.0), ('Falcons', 'Lions', 71.2), ('Panthers', 'Vikings', 71.2),
    ('Cowboys', 'Seahawks', 70.0), ('Saints', 'Packers', 69.8), ('Cardinals', 'Eagles', 65.0),
    ('Titans', 'Commanders', 64.7), ('Steelers', 'Texans', 60.4), ('Jaguars', 'Bears', 59.4),
    ('Rams', 'Chiefs', 53.3),
]
NFL_WEEK13_PANEL = {
    'Lions': [(30, 20), (28, 21), (38, 20), (26, 20), (32, 24)],
    'Seahawks': [(21, 20), (27, 23), (33, 20), (35, 30), (30, 24)],
    'Bears': [(16, 20), (26, 20), (24, 17), (28, 27), (27, 23)],
    'Bengals': [(24, 16), (25, 19), (19, 13), (24, 16), (25, 17)],
    'Packers': [(31, 17), (27, 16), (31, 14), (20, 17), (23, 14)],
    '49ers': [(23, 14), (24, 20), (26, 23), (23, 17), (26, 18)],
    'Buccaneers': [(30, 16), (29, 18), (17, 12), (14, 10), (24, 13)],
    'Commanders': [(33, 24), (24, 17), (23, 24), (21, 20), (26, 20)],
    'Eagles': [(20, 13), (22, 20), (19, 9), (17, 13), (22, 16)],
    'Broncos': [(23, 3), (23, 16), (23, 7), (24, 13), (24, 6)],
    'Vikings': [(20, 17), (30, 20), (22, 17), (23, 26), (27, 21)],
    'Bills': [(29, 16), (28, 22), (35, 13), (28, 15), (31, 20)],
    'Texans': [(16, 18), (21, 23), (24, 16), (17, 16), (20, 21)],
    'Chiefs': [(20, 16), (25, 23), (16, 20), (24, 20), (21, 23)],
}
NFL_PANEL_NAMES = ['Jeremy Bergman', 'Brooke Cersosimo', 'Gennaro Filice', 'Bobby Kownack', 'Dan Parr']


def nfl_week13_picks(game):
    date = pd.Timestamp(game['date']).tz_convert('America/Chicago').date().isoformat()
    if not '2026-12-03' <= date <= '2026-12-07':
        return []
    for opponent, winner, chance in NFL_WEEK13:
        for side, other in [('away', 'home'), ('home', 'away')]:
            if not (game[side].endswith(' ' + winner) and game[other].endswith(' ' + opponent)):
                continue
            picks = [('Dimers model', 'Moneyline', side.title(), 0, f'{chance:g}% win forecast',
                      'https://www.dimers.com/nfl/news/nfl-picks-straight-up-week-13-2026-ac')]
            krass_side = other if winner == 'Chiefs' else side
            picks.append(('Blake Krass', 'Moneyline', krass_side.title(), 0, 'Week 13 straight-up pick',
                          'https://dknetwork.draftkings.com/2026/12/02/nfl-week-13-picks-and-predictions-straight-up-picks/'))
            picks.extend((name, 'Moneyline', side.title() if points > allowed else other.title(), 0,
                          f'{winner} {points}–{allowed} {opponent}',
                          'https://www.nfl.com/news/nfl-picks-week-13-2026-nfl-season')
                         for name, (points, allowed) in zip(NFL_PANEL_NAMES, NFL_WEEK13_PANEL.get(winner, [])))
            return picks
    return []

ACC_RECENT = [
    [('11-28', 'Duke', 31, 7), ('11-21', 'Georgia Tech', 50, 29), ('11-14', 'SMU', 49, 7)],
    [('11-28', 'Boston College', 45, 11), ('11-21', 'Virginia Tech', 28, 20), ('11-14', 'Duke', 36, 25)],
]


@st.cache_data(ttl=900, show_spinner=False)
def roster(league, team):
    def players(items):
        for item in items:
            if item.get('items'):
                yield from players(item['items'])
            elif item.get('displayName') or item.get('fullName'):
                yield {'Player': item.get('displayName') or item['fullName'],
                       'Position': (item.get('position') or {}).get('abbreviation'),
                       'Jersey': item.get('jersey'),
                       'Status': (item.get('status') or {}).get('type')}
    data = get(espn(league) + f'/teams/{team}/roster')
    return list(players(data.get('athletes') or []))


class PageText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {'script', 'style'}:
            self.hidden += 1
        if tag in {'h3', 'h4', 'h5', 'h6'}:
            self.parts.append('\n# ')

    def handle_endtag(self, tag):
        if tag in {'script', 'style'}:
            self.hidden = max(0, self.hidden - 1)
        if tag in {'h3', 'h4', 'h5', 'h6'}:
            self.parts.append('\n')

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.parts.append(' '.join(data.split()) + ' ')


@st.cache_data(ttl=300, show_spinner=False)
def splits_page(url):
    response = requests.get(url, timeout=5)
    response.raise_for_status()
    parser = PageText()
    parser.feed(response.text)
    return ''.join(parser.parts).replace('−', '-')


def split_team(value, game):
    for side in ('away', 'home'):
        extras = game.get(side + '_aliases', [])
        known = aliases(game[side], extras)
        if game['id'] == ACC_TITLE_GAME:
            known |= {'miamifl', 'miamiflorida'} if side == 'home' else {'wakeforest'}
        if aliases(value) & known:
            return side.title()
        if extras and value.lower().endswith(' ' + extras[0].lower()):
            return side.title()
    return None


def parse_splits(page, game):
    kickoff = datetime.fromisoformat(game['date'].replace('Z', '+00:00'))
    eastern = pd.Timestamp(kickoff).tz_convert('America/New_York')
    sections = re.split(r'\n# ', page)
    candidates = []
    for section in sections:
        title, _, content = section.partition('\n')
        teams = re.split(r'\s+(?:@|vs\.?)\s+', title.strip(), flags=re.I)
        if len(teams) != 2 or {split_team(team, game) for team in teams} != {'Away', 'Home'}:
            continue
        date = re.search(r'\b(\d{1,2})/(\d{1,2})\b', content[:70])
        if not date or tuple(map(int, date.groups())) != (eastern.month, eastern.day):
            continue
        candidates.append(content)
    if len(candidates) != 1:
        return []
    content = candidates[0]
    quote = r'([+-]\d{3,4})\s+(\d{1,3})\s*%\s+(\d{1,3})\s*%'
    groups = re.split(r'\b(Moneyline|Spread|Total)\b', content)
    result = []
    for market, values in zip(groups[1::2], groups[2::2]):
        rows = []
        for selection, odds, handle, bets in re.findall(r'(.+?)\s+' + quote, values, re.S):
            selection = selection.strip()
            label, line = selection, None
            if market != 'Moneyline':
                found = re.fullmatch(r'(.+?)\s+([+-]?\d+(?:\.\d+)?)', selection)
                if not found:
                    continue
                label, value = found.groups()
                line = float(value)
            side = label.title() if market == 'Total' else split_team(label, game)
            if side not in ({'Over', 'Under'} if market == 'Total' else {'Away', 'Home'}):
                continue
            if max(int(handle), int(bets)) <= 100:
                rows.append(dict(Market=market, Side=side, Line=line, Odds=int(odds), Handle=int(handle), Bets=int(bets)))
        if len(rows) == 2 and len({row['Side'] for row in rows}) == 2 and all(
            abs(sum(row[field] for row in rows) - 100) <= 1 for field in ('Handle', 'Bets')
        ):
            result.extend(rows)
    return result


def betting_splits(game, league):
    source = DK_COLLEGE_SPLITS if league == 'College Football' else DK_SPLITS
    kickoff = datetime.fromisoformat(game['date'].replace('Z', '+00:00'))
    if not game['final'] and datetime.now(UTC) < kickoff:
        try:
            rows = parse_splits(splits_page(source), game)
            if abs((kickoff - datetime.now(UTC)).days) <= 7 and rows:
                return rows, source, True
        except (requests.RequestException, ValueError):
            pass
    if game['id'] == ACC_TITLE_GAME:
        values = [
            ('Spread', 'Away', 3, -110, 46, 59), ('Spread', 'Home', -3, -110, 54, 41),
            ('Moneyline', 'Away', None, 136, 61, 30), ('Moneyline', 'Home', None, -162, 39, 70),
            ('Total', 'Over', 57.5, -105, 84, 91), ('Total', 'Under', 57.5, -115, 16, 9),
        ]
        fields = ('Market', 'Side', 'Line', 'Odds', 'Handle', 'Bets')
        return [dict(zip(fields, row)) for row in values], source, False
    return [], source, False


def show_splits(game, rows, url, live):
    st.subheader('Where the money is going')
    if rows:
        names = {'Away': game['away'], 'Home': game['home'], 'Over': 'Over', 'Under': 'Under'}
        spread = sorted((row for row in rows if row['Market'] == 'Spread'), key=lambda row: row['Handle'], reverse=True)
        if len(spread) == 2 and spread[0]['Handle'] > spread[1]['Handle']:
            leader = spread[0]
            st.write(f"**{names[leader['Side']]}** has **{leader['Handle']}%** of DraftKings spread dollars and **{leader['Bets']}%** of spread tickets.")
        st.dataframe([
            {'Market': row['Market'], 'Selection': names[row['Side']],
             'Line': '—' if row['Line'] is None else f"{row['Line']:+g}" if row['Market'] == 'Spread' else f"{row['Line']:g}",
             'Money wagered': f"{row['Handle']}%", 'Tickets': f"{row['Bets']}%"}
            for row in rows
        ], hide_index=True, width='stretch')
        st.caption('DraftKings Sportsbook only · ' + ('Latest available published splits' if live else 'Dec. 4, 2026 snapshot'))
    else:
        st.info('No sportsbook has supplied confirmed betting splits for this matchup in the app.')
    st.markdown(f'[DraftKings betting splits]({url})')


def spread_observations(game, detail, live_rows):
    quotes = {(name, 'ESPN scoreboard'): home for name, (_, home) in
              espn_spreads({}, game.get('scoreboard_odds') or []).items()}
    quotes.update({(name, 'ESPN'): home for name, (_, home) in espn_spreads(detail, []).items()})
    for row in live_rows:
        if row['Market'] == 'Spread' and row['Side'] in {'Away', 'Home'}:
            line = number(row.get('Line'))
            if line is None:
                continue
            pair = (row['Book'], row.get('Feed', 'The Odds API'))
            if row['Side'] == 'Home' or pair not in quotes:
                quotes[pair] = line if row['Side'] == 'Home' else -line
    return quotes


def record_spreads(game, detail, live_rows, other_observations=()):
    """Record changes by book and feed, retaining first observations and last checks."""
    observations = [(game, spread_observations(game, detail, live_rows)), *other_observations]
    observed_at = datetime.now(UTC)
    timestamp = observed_at.isoformat(timespec='seconds')
    with db('Live') as connection:
        connection.execute('''CREATE TABLE IF NOT EXISTS spread_history (
            sequence INTEGER PRIMARY KEY, game TEXT, book TEXT, feed TEXT, observed TEXT, line REAL
        )''')
        connection.execute('CREATE INDEX IF NOT EXISTS spread_history_game ON spread_history (game, book, feed, sequence)')
        connection.execute('''CREATE TABLE IF NOT EXISTS spread_checks (
            game TEXT, book TEXT, feed TEXT, checked TEXT, PRIMARY KEY (game, book, feed)
        )''')
        connection.execute('BEGIN IMMEDIATE')
        for event, quotes in observations:
            if event['final'] or local_time(event['date']) <= observed_at:
                continue
            for (book, feed), line in quotes.items():
                previous = connection.execute(
                    'SELECT line FROM spread_history WHERE game=? AND book=? AND feed=? ORDER BY sequence DESC LIMIT 1',
                    (event['id'], book, feed)).fetchone()
                if previous is None or previous[0] != line:
                    connection.execute('INSERT INTO spread_history (game,book,feed,observed,line) VALUES (?,?,?,?,?)',
                                       (event['id'], book, feed, timestamp, line))
                connection.execute(
                    '''INSERT INTO spread_checks VALUES (?,?,?,?)
                       ON CONFLICT(game,book,feed) DO UPDATE SET checked=MAX(checked,excluded.checked)''',
                    (event['id'], book, feed, timestamp))
        return connection.execute(
            '''SELECT h.book,h.feed,h.observed,h.line,c.checked
               FROM spread_history h LEFT JOIN spread_checks c
               ON (c.game,c.book,c.feed)=(h.game,h.book,h.feed)
               WHERE h.game=? ORDER BY h.sequence''', (game['id'],)
        ).fetchall()


def spread_text(line):
    return 'PK' if line == 0 else f'{line:+g}'


def quoted_spread(offer, phase):
    market = offer.get('pointSpread') or {}
    for side in ('home', 'away'):
        quote = (market.get(side) or {}).get(phase) or {}
        value = quote.get('line')
        raw = str(value if value is not None else '').strip()
        line = 0.0 if raw.upper() in {'PK', 'PICK', 'PICKEM', "PICK'EM", 'EVEN'} else number(raw)
        if line is not None:
            return line if side == 'home' else -line
    return None


def published_spread_moves(game, detail):
    moves = {}
    for offer in espn_offers(detail, game):
        book = (offer.get('provider') or {}).get('name')
        if not book or book in moves:
            continue
        opened, latest = (quoted_spread(offer, phase) for phase in ('open', 'close'))
        if opened is not None and latest is not None and opened != latest:
            moves[book] = (opened, latest, 'ESPN book opener → latest quote',
                           f"https://www.espn.com/{game.get('sport_slug','college-football')}/game/_/gameId/{game['id']}")
    if game['id'] == ACC_TITLE_GAME:
        moves.setdefault('Hard Rock Bet', (-2.5, -3.5, 'VegasInsider · Dec. 3 report', VEGAS_LINES))
    elif game['id'] == LIBERTY_GAME:
        moves.setdefault('Market consensus', (-12.5, -13.5, 'VegasInsider · Dec. 4 snapshot',
                                             'https://www.vegasinsider.com/college-football/matchups/'))
    elif (game['away'], game['home']) == ('Dallas Cowboys', 'Seattle Seahawks') and local_time(game['date']).date() == date(2026, 12, 7):
        moves.setdefault('DraftKings', (-6, -6.5, 'DraftKings Network · Dec. 4 report',
                                       'https://dknetwork.draftkings.com/moneyline-total-spread/?tb_eg=88808'))
    return moves


def movement_label(game, old, new):
    toward = game['home'] if new < old else game['away']
    points = abs(new - old)
    return f"{points:g} {'pt' if points == 1 else 'pts'} toward {toward}"


def show_movement(game, history, detail, has_snapshot):
    st.subheader('Spread movement')
    first, previous, checked = {}, {}, {}
    moves = []
    for book, feed, timestamp, line, last_checked in history:
        key = (book, feed)
        if key in previous:
            old = previous[key][1]
            if old != line:
                moves.append({'Observed (CT)': local_time(timestamp).strftime('%b %d, %I:%M %p %Z'),
                              'Book': book, 'Feed': feed, 'Home spread': f'{spread_text(old)} → {spread_text(line)}',
                              'Move': movement_label(game, old, line)})
        first.setdefault(key, (timestamp, line))
        previous[key] = (timestamp, line)
        checked[key] = last_checked or timestamp
    if moves:
        st.dataframe(moves[::-1], hide_index=True, width='stretch')
    if first:
        st.dataframe([
            {'Book': book, 'Feed': feed, 'First seen': spread_text(line),
             'Latest tracked': spread_text(previous[(book, feed)][1]),
             'Last read (CT)': local_time(checked[(book, feed)]).strftime('%b %d, %I:%M %p %Z')}
            for (book, feed), (_, line) in first.items()
        ], hide_index=True, width='stretch')
        if not moves:
            st.caption('A baseline is saved. No change in spread points has been observed at the same book and feed yet.')
    elif has_snapshot:
        st.caption('The odds table includes published snapshots. Tracking starts when a live or recent feed supplies a pregame spread.')
    else:
        st.caption('No trackable pregame spread has been received for this matchup yet.')
    reported = published_spread_moves(game, detail)
    if reported:
        st.markdown('**Published line moves**')
        st.dataframe([
            {'Book': book, 'Home spread': f'{spread_text(old)} → {spread_text(new)}',
             'Move': movement_label(game, old, new), 'Report': source, 'Source': url}
            for book, (old, new, source, url) in reported.items()
        ], hide_index=True, width='stretch',
           column_config={'Source': st.column_config.LinkColumn(display_text='View source')})
    st.caption('Spreads are shown from the home team’s perspective. Changes in price alone do not move the point spread.')


LIBERTY_GAME = '401869535'
CBS_LIBERTY = 'https://www.cbssports.com/college-football/news/liberty-jacksonville-state-prediction-pick-odds-spread-where-to-watch-live-conference-usa-championship-game-2026/'
DIMERS_LIBERTY = 'https://www.dimers.com/cfb/news/jacksonville-state-vs-liberty-prediction-12-04-2026-ac'
LIBERTY_PANEL = [
    ('Tom Fornelli', 'Home'), ('Chip Patterson', 'Home'), ('Brandon Marcello', 'Home'),
    ('John Talty', 'Away'), ('Richard Johnson', 'Away'), ('Shehan Jeyarajah', 'Home'),
    ('David Cobb', 'Away'), ('Brad Crawford', 'Away'), ('Chris Hummer', 'Away'),
]
# Snapshot order: away/home moneyline, away/home spread prices, over/under.
BOOK_SNAPSHOTS = {
    LIBERTY_GAME: ('jacksonville-state-gamecocks-at-liberty-flames-2026-12-04', [
        ('BetMGM', '+400', '-500', '+11.5 (-108)', '-11.5 (-110)', '51.5 (-102)', '51.5 (-115)'),
        ('BetRivers', '+400', '-590', '+13 (-113)', '-13 (-109)', '50.5 (-120)', '50.5 (-104)'),
        ('Caesars', '+390', '-530', '+12.5 (-108)', '-12.5 (-112)', '51 (-109)', '51 (-112)'),
        ('DraftKings', '+380', '-500', '+12.5 (-110)', '-12.5 (-110)', '50.5 (-120)', '50.5 (+100)'),
        ('Fanatics', '+390', '-525', '+11.5 (-110)', '-11.5 (-110)', '51 (-110)', '51 (-110)'),
        ('FanDuel', '+430', '-580', '+12.5 (-110)', '-12.5 (-110)', '51.5 (+100)', '51.5 (-120)'),
        ('Hard Rock Bet', '+400', '-600', '+12.5 (-105)', '-12.5 (-110)', '50.5 (-120)', '50.5 (-105)'),
        ('theScore Bet', '+425', '-650', '+12.5 (-110)', '-12.5 (-110)', '51.5 (-105)', '51.5 (-115)'),
    ]),
    ACC_TITLE_GAME: ('wake-forest-demon-deacons-at-miami-hurricanes-2026-12-05', [
        ('BetMGM', '+130', '-155', '+3 (-108)', '-3 (-110)', '56.5 (-112)', '56.5 (-105)'),
        ('BetRivers', '+140', '-175', '+3.5 (-120)', '-3.5 (-105)', '57.5 (-115)', '57.5 (-108)'),
        ('Caesars', '+137', '-162', '+3 (-106)', '-3 (-114)', '58 (-110)', '58 (-110)'),
        ('DraftKings', '+136', '-162', '+3 (-108)', '-3 (-112)', '57.5 (-105)', '57.5 (-115)'),
        ('Fanatics', '+135', '-160', '+3 (-105)', '-3 (-115)', '57 (-110)', '57 (-110)'),
        ('FanDuel', '+130', '-156', '+3.5 (-120)', '-3.5 (+100)', '57.5 (-105)', '57.5 (-115)'),
        ('Bally Bet', '+140', '-175', '+3 (+100)', '-3 (-121)', '57.5 (-114)', '57.5 (-107)'),
    ]),
}


def extra_picks(game):
    if game['id'] != LIBERTY_GAME and championship_match(game)[0] != 'Jacksonville State':
        return []
    return [
        ('Austin Nivison', 'Spread', 'Away', 13.5, 'Game preview', CBS_LIBERTY),
        ('Dimers model', 'Moneyline', 'Home', 0, '85.1% win forecast · Liberty 32–19', DIMERS_LIBERTY),
        *((analyst, 'Spread', side, -13.5 if side == 'Home' else 13.5, 'Expert panel', CBS_LIBERTY)
          for analyst, side in LIBERTY_PANEL),
    ]


def draftkings_picks(game):
    parlay_url = 'https://dknetwork.draftkings.com/draftkings-sportsbook-parlays/'
    matchup, same_order, _ = championship_match(game)
    if matchup == 'Jacksonville State' or game['id'] == LIBERTY_GAME:
        liberty = 'Home' if game['home'].startswith('Liberty ') else 'Away'
        return [
            ('DraftKings featured parlay', 'Spread', liberty, -12.5, 'Friday Favs · parlay leg', parlay_url),
            ('DraftKings featured parlay', 'Moneyline', liberty, 0, 'Record Watch · parlay leg', parlay_url),
            ('DraftKings featured parlay', 'Total', 'Over', 50.5, 'Championship Mindset · parlay leg', parlay_url),
        ]
    if matchup == 'Texas Tech':
        return [('Bryan Armetta', 'Total', 'Under', 61.5, 'Published full-game total pick',
                 'https://dknetwork.draftkings.com/2026/12/04/texas-tech-red-raiders-vs-utah-utes-pick-prediction-for-big-12-championship-game-on-friday-12-4-26/')]
    if game['id'] == ACC_TITLE_GAME:
        return [('Steve Coughlin', 'Moneyline', 'Home', 0, 'ESPN guest analyst · parlay leg', parlay_url)]
    if not nfl_week13_picks(game):
        return []
    spreads = {'Seahawks': -6.5, 'Texans': -2.5, 'Titans': 5.5, 'Browns': 7.5}
    picks = []
    for side in ('away', 'home'):
        nickname = game[side].split()[-1]
        if nickname in spreads:
            picks.append(('Blake Krass', 'Spread', side.title(), spreads[nickname], 'Published spread pick',
                          'https://dknetwork.draftkings.com/2026/12/04/nfl-week-13-pickem-picks-and-predictions/'))
        if nickname in {'Seahawks', 'Vikings'}:
            picks.append(('Julian Edlow', 'Moneyline', side.title(), 0, 'Vikings/Seahawks parlay leg',
                          'https://dknetwork.draftkings.com/2026/12/03/nfl-week-13-predictions-picks-best-bets-cheat-sheet/'))
    return picks


def publisher(url):
    host = (urlsplit(url).hostname or '').removeprefix('www.')
    for domain, name in {
        'cbssports.com': 'CBS Sports', 'nfl.com': 'NFL', 'draftkings.com': 'DraftKings Network',
        'covers.com': 'Covers', 'vegasinsider.com': 'VegasInsider', 'dimers.com': 'Dimers',
        'oddschecker.com': 'Oddschecker', 'fanduel.com': 'FanDuel Research',
    }.items():
        if host == domain or host.endswith('.' + domain):
            return name
    return host or '—'


def add_published_books(game, books, totals):
    matchup = nfl_week13_match(game)
    if matchup and matchup[0] == 'Seahawks' and 'DraftKings' not in books:
        favorite = game[matchup[1].lower()]
        opponent = game[matchup[2].lower()]
        away_ml, home_ml = ('+237', '-290') if matchup[1] == 'Home' else ('-290', '+237')
        books['DraftKings'] = {'Sportsbook': 'DraftKings', favorite: '-6.5 (-115)',
                              opponent: '+6.5 (-105)', 'Away ML': away_ml, 'Home ML': home_ml,
                              'Over': '51.5 (-114)', 'Under': '51.5 (-105)',
                              'Feed': 'DraftKings Network snapshot · Dec. 4, 2026', 'Source': DK_SEATTLE_ODDS}
        totals.setdefault('DraftKings (Dec. 4 snapshot)', 51.5)
    snapshot = BOOK_SNAPSHOTS.get(game['id'])
    if not snapshot and championship_match(game)[0] == 'Jacksonville State':
        snapshot = BOOK_SNAPSHOTS[LIBERTY_GAME]
    if not snapshot:
        return
    slug, quotes = snapshot
    source = f'https://www.tempoodds.com/games/{slug}'
    for name, away_ml, home_ml, away_spread, home_spread, over, under in quotes:
        if name in books and any(key in books[name] for key in (game['home'], game['away'], 'Over', 'Under')):
            continue
        books[name] = {'Sportsbook': name, game['away']: away_spread, game['home']: home_spread,
                       'Away ML': away_ml, 'Home ML': home_ml, 'Over': over, 'Under': under,
                       'Feed': 'Tempo Odds snapshot · Dec. 4, 2026', 'Source': source}
        totals.setdefault(f'{name} (Dec. 4 snapshot)', float(over.split()[0]))


def quote_parts(value):
    match = re.fullmatch(r'([+-]?\d+(?:\.\d+)?)(?: \(([+-]\d+)\))?', (value or '').replace('−', '-'))
    if not match:
        return None, None
    line, price = match.groups()
    return float(line), int(price) if price else None


def fair_prices(first, second):
    if any(price is None or abs(price) < 100 for price in (first, second)):
        return '—'
    implied = [abs(price) / (abs(price) + 100) if price < 0 else 100 / (price + 100)
               for price in (first, second)]
    return ' / '.join(f'{value / sum(implied):.1%}' for value in implied)


def probability_rows(game, score, logs, book_rows):
    forecasts = {}
    if score is not None and min(map(len, logs)) >= 4:
        for market, spread in [('Spread', True), ('Full-game total', False)]:
            residuals = []
            for log in logs:
                values = [p - q if spread else p + q for p, q, _, _ in log]
                center = mean(values)
                residuals.append([value - center for value in values])
            difference = score[1] - score[0] if spread else sum(score)
            forecasts[market] = [round(difference + (h - a if spread else h + a) / math.sqrt(2))
                                 for a in residuals[0] for h in residuals[1]]

    output = []
    for book in book_rows:
        for market, first, second in [
            ('Spread', game['home'], game['away']), ('Full-game total', 'Over', 'Under')
        ]:
            line, first_price = quote_parts(book.get(first))
            other, second_price = quote_parts(book.get(second))
            if line is None or other != (-line if market == 'Spread' else line):
                continue
            trials = forecasts.get(market)
            threshold = -line if market == 'Spread' else line
            model, push = '—', '—'
            if trials:
                model = f'{sum(value > threshold for value in trials)/len(trials):.0%} / {sum(value < threshold for value in trials)/len(trials):.0%}'
                push = f'{trials.count(threshold)/len(trials):.0%}'
            selection = f'{first} {line:+g} / {second} {other:+g}' if market == 'Spread' else f'Over / Under {line:g}'
            output.append({'Market': market, 'Selection order': selection, 'Sportsbook': book['Sportsbook'],
                           'Line source': book['Feed'], 'Gridiron estimate': model, 'Push estimate': push,
                           'Market implied (no vig)': fair_prices(first_price, second_price)})
    return output


def show_cover(game, score, logs, book_rows):
    st.markdown('#### Cover & total probabilities')
    if game['id'] == ACC_TITLE_GAME:
        st.write('**Dimers:** Wake Forest +3.5 **54.3%** · Miami −3.5 **45.7%** · Over 57.5 **49.6%** · Under 57.5 **50.4%**.')
        st.markdown(f'[Dimers model snapshot · Dec. 4, 9:16 a.m. CT]({DIMERS_ACC})')
    elif game['id'] == LIBERTY_GAME or championship_match(game)[0] == 'Jacksonville State':
        st.write('**Dimers:** Liberty −11.5 **54.2%** · Jacksonville State +11.5 **45.8%** · Over 51.5 **52.4%** · Under 51.5 **47.6%**.')
        st.markdown(f'[Dimers model snapshot · Dec. 4, 10:00 a.m. CT]({DIMERS_LIBERTY})')
    output = probability_rows(game, score, logs, book_rows)
    if output:
        st.dataframe(output, hide_index=True, width='stretch',
                     column_order=['Sportsbook', 'Market', 'Selection order', 'Gridiron estimate', 'Market implied (no vig)', 'Push estimate', 'Line source'])
        st.caption('Percentages follow the selection order. Market-implied percentages remove the sportsbook margin from its two prices. Gridiron estimates use completed games and are uncalibrated.')
    else:
        st.caption('Sportsbook comparisons appear when both sides of the same line are available.')


def show_team_details(game, league, detail, team_stats, logs):
    st.subheader('Team stats & recent scores')
    if game['id'] == ACC_TITLE_GAME:
        team_stats = [row if log else dict(row, Games=12, Record='11-1-0', **{'Points/game': scored, 'Allowed/game': allowed})
                      for row, log, (scored, allowed) in zip(team_stats, logs, [(43.3, 15.5), (42.8, 19.1)])]
    st.dataframe(pd.DataFrame(team_stats, index=[game['away'], game['home']]),
                 width='stretch', column_config={field: st.column_config.NumberColumn(format='%.1f')
                                                 for field in ('Points/game', 'Allowed/game')})
    matchups = []
    for index, side in enumerate(('away', 'home')):
        recent = [(local_time(g['date']).strftime('%b %d'), g['away'] if home else g['home'], p, q)
                  for p, q, home, g in reversed(logs[index][-5:])]
        if not recent and game['id'] == ACC_TITLE_GAME:
            recent = [(datetime.strptime(day, '%m-%d').strftime('%b %d'), opponent, p, q)
                      for day, opponent, p, q in ACC_RECENT[index]]
        matchups.extend({'Team': game[side], 'Date': day, 'Opponent': opponent,
                         'Result': 'Win' if p > q else 'Loss' if p < q else 'Tie',
                         'Team score': p, 'Opponent score': q, 'Combined points': p+q}
                        for day, opponent, p, q in recent)
    if matchups:
        frame = pd.DataFrame(matchups)
        colors = {'Win': '#26d99b', 'Loss': '#ff806e', 'Tie': '#f3c76c'}
        styled = frame.style.apply(
            lambda rows: pd.DataFrame({
                column: [f"color: {colors[result]}; font-weight: bold" for result in rows['Result']]
                for column in ('Result', 'Team score')
            }, index=rows.index), axis=None
        )
        st.dataframe(styled, hide_index=True, width='stretch')
    else:
        st.caption('No completed games were available for the selected teams.')
    head_to_head = [row for row in logs[0] if game['hid'] in (row[3]['aid'], row[3]['hid'])]
    if head_to_head:
        p, q, _, previous = head_to_head[-1]
        st.write(f"**Last meeting this season:** {game['away']} {p}–{q} {game['home']} · {p+q} total points")
    elif game['id'] == ACC_TITLE_GAME:
        st.markdown('[Last meeting: Miami 33–20 Wake Forest · 53 total points](https://godeacs.com/sports/football/stats/2026/miami/boxscore/14637)')
    if game['id'] == ACC_TITLE_GAME and not all(logs):
        st.markdown(f'[Season scoring averages]({FANDUEL}) · [Wake Forest results](https://theacc.com/schedule.aspx?schedule=4611) · [Miami results](https://theacc.com/schedule.aspx?schedule=4615)')
    with st.expander('Player lists & injuries'):
        side = st.radio('Team roster', ('away', 'home'), format_func=lambda side: game[side], horizontal=True, key=f"roster_{game['id']}")
        try:
            players = roster(league, game['aid'] if side == 'away' else game['hid'])
        except RuntimeError:
            players = []
        if players:
            st.dataframe(players, hide_index=True, width='stretch')
        else:
            team_id = game['aid'] if side == 'away' else game['hid']
            st.markdown(f'[Open ESPN roster](https://www.espn.com/{LEAGUES[league]}/team/roster/_/id/{team_id})')
        st.caption('ESPN current roster')
        injuries = [
            {'Team': group.get('team', {}).get('displayName'),
             'Player': (item.get('athlete') or {}).get('displayName'), 'Status': item.get('status')}
            for group in detail.get('injuries') or [] for item in group.get('injuries') or []
        ]
        if injuries:
            st.dataframe(injuries, hide_index=True, width='stretch')
        else:
            st.caption('No injury records were returned by ESPN.')



CENTRAL = 'America/Chicago'


def schedule_rounds(league):
    season = 2026
    rounds = {}
    if league == 'NFL':
        opener = date(season, 9, 9)
        for week in range(1, 19):
            start = opener + timedelta(weeks=week - 1)
            rounds[f'Week {week}'] = (start, start + timedelta(days=6))
        specials = [
            ('Wild Card', '2027-01-16', '2027-01-18'),
            ('Divisional Round', '2027-01-23', '2027-01-24'),
            ('AFC & NFC Championships', '2027-01-31', '2027-01-31'),
            ('Super Bowl LXI', '2027-02-14', '2027-02-14'),
        ]
    else:
        opener = date(season, 8, 25)
        for week in range(14):
            start = opener + timedelta(weeks=week)
            rounds[f'Week {week}'] = (start, start + timedelta(days=6))
        specials = [
            ('Week 14 · Conference Championships', '2026-12-01', '2026-12-07'),
            ('Week 15', '2026-12-08', '2026-12-14'),
            ('CFP First Round', '2026-12-18', '2026-12-19'),
            ('CFP Quarterfinals', '2026-12-30', '2027-01-01'),
            ('CFP Semifinals', '2027-01-14', '2027-01-15'),
            ('CFP National Championship', '2027-01-25', '2027-01-25'),
        ]
    rounds.update({name: (date.fromisoformat(start), date.fromisoformat(end)) for name, start, end in specials})
    return rounds


def round_games(games, window, label):
    start, end = window
    names = {
        'CFP First Round': r'(?:CFP|College Football Playoff).*first round|first round.*(?:CFP|College Football Playoff)',
        'CFP Quarterfinals': r'quarterfinal|Fiesta Bowl|Cotton Bowl|Peach Bowl|Rose Bowl',
        'CFP Semifinals': r'semifinal|Orange Bowl|Sugar Bowl',
        'CFP National Championship': r'national championship|national title',
    }
    return [
        game for game in games
        if start <= pd.Timestamp(game['date']).tz_convert(CENTRAL).date() <= end
        and (label not in names or re.search(names[label], game.get('event_label', ''), re.I))
    ]


def matchup_banner(game, kickoff, cached):
    badges = [kickoff, game['venue'], game['status']]
    if cached:
        badges.append('Saved schedule')
    title = f"{game['away']} vs. {game['home']}"
    logos = ''.join(
        f'<img src="{escape(url, quote=True)}" alt="">'
        for url in (game.get('away_logo', ''), game.get('home_logo', ''))
        if urlsplit(url).scheme == 'https' and urlsplit(url).hostname in {'a.espncdn.com', 'a1.espncdn.com'}
    )
    pills = ''.join(f'<span>{escape(value)}</span>' for value in badges)
    st.markdown(f'<div class="matchup-banner"><div class="matchup-logos">{logos}</div>'
                f'<h2>{escape(title)}</h2><div class="matchup-pills">{pills}</div></div>',
                unsafe_allow_html=True)


def pick_description(game, market, side, line):
    name = {'Away': game['away'], 'Home': game['home'], 'Over': 'Over', 'Under': 'Under'}[side]
    if market == 'Spread':
        return f'{name} {line:+g}'
    if market == 'Total':
        return f'{name} {line:g}'
    return name


CBS_COLLEGE_ATS = 'https://www.cbssports.com/college-football/picks/experts/against-the-spread/14/'
CBS_COLLEGE_SU = 'https://www.cbssports.com/college-football/picks/experts/straight-up/14/'
NFL_RECORDS_SOURCE = 'https://www.nfl.com/news/nfl-picks-week-13-2026-nfl-season'
CBS_NFL_ATS = 'https://www.cbssports.com/nfl/picks/experts/'
CBS_COLLEGE_PANEL = [
    ('Tom Fornelli', (208, 47, 0), (124, 125, 5)),
    ('Chip Patterson', (194, 61, 0), (114, 135, 5)),
    ('Brandon Marcello', (204, 51, 0), (127, 122, 5)),
    ('John Talty', (182, 50, 0), (125, 103, 3)),
    ('Richard Johnson', (194, 61, 0), (123, 127, 5)),
    ('Shehan Jeyarajah', (202, 52, 0), (125, 123, 5)),
    ('David Cobb', (201, 53, 0), (123, 125, 5)),
    ('Brad Crawford', (203, 52, 0), (125, 124, 5)),
    ('Chris Hummer', (206, 48, 0), (129, 119, 5)),
]
# A/B refer to the first/second school in championship_match, not the venue designation.
CBS_COLLEGE_PICKS = {
    'Jacksonville State': ('BBBBBBBBB', 'BBBAABAAA', 13.5, 'B'),
    'Louisiana Tech': ('AABAABBBA', 'AABAABBBA', 3, 'B'),
    'San Diego State': ('BBBBBBBBB', 'BBBAABBAA', 16.5, 'B'),
    'Texas Tech': ('ABBBBBBBB', 'ABBBABBBB', 2.5, 'B'),
    'North Dakota State': ('BABBABBBB', 'AAABBABBA', 7, 'B'),
    'Toledo': ('ABAABAABA', 'ABAABAABA', 7.5, 'A'),
    'Wake Forest': ('BABBBABBB', 'AAABAABBB', 3.5, 'B'),
    'Texas': ('BBBBBBBBB', 'BBABBBABA', 9.5, 'B'),
    'North Texas': ('BBBBBBBBB', 'ABBBBABAA', 7.5, 'B'),
    'UCLA': ('BBBBBBBBB', 'ABABBABAA', 14, 'B'),
}
# NFL.com Week 13 records exclude pushes from the percentage.
NFL_TRACK_RECORDS = {
    'Jeremy Bergman': ((113, 65, 1), (89, 88, 2)),
    'Brooke Cersosimo': ((110, 68, 1), (84, 93, 2)),
    'Gennaro Filice': ((115, 63, 1), (81, 96, 2)),
    'Bobby Kownack': ((112, 66, 1), (84, 93, 2)),
    'Dan Parr': ((119, 59, 1), (82, 95, 2)),
}
CBS_NFL_SU = 'https://www.cbssports.com/nfl/picks/experts/straight-up/13/'
CBS_NFL_PANEL = [
    ('Pete Prisco', (114, 64, 1), (80, 94, 5)),
    ('Jared Dubin', (115, 62, 1), (90, 84, 5)),
    ('Ryan Wilson', (117, 61, 1), (84, 90, 5)),
    ('John Breech', (112, 66, 1), (84, 90, 5)),
    ('Tyler Sullivan', (119, 59, 1), (86, 88, 5)),
    ('Dave Richard', (118, 60, 1), (91, 83, 5)),
    ('Jamey Eisenberg', (123, 55, 1), (99, 75, 5)),
]
# A is the Dimers Week 13 favorite, B is its opponent. Columns follow the CBS panel.
CBS_NFL_PICKS = {
    'Chiefs': ('AABBBBB', 'AABBBBB', 2.5),
    'Bengals': ('AAAAAAA', 'AAABBBB', 7),
    'Lions': ('AAAAAAA', 'BAAAAAA', 5.5),
    'Packers': ('AAAAAAA', 'AAAAAAB', 7),
    'Bears': ('AAAAAAA', 'AAAAAAB', 3.5),
    'Buccaneers': ('AAAAAAA', 'BBBAAAB', 7),
    '49ers': ('AAAAAAA', 'BABBABB', 6.5),
    'Commanders': ('AAAABAA', 'BBABBBB', 5.5),
    'Broncos': ('AAAAAAA', 'ABBBABB', 15),
    'Eagles': ('AAAAAAA', 'AAAAAAA', 4.5),
    'Bills': ('AAAAAAA', 'AABABAB', 9.5),
    'Vikings': ('AAAAAAA', 'BBBAABB', 6.5),
    'Texans': ('BABABBB', 'BABABBB', 2.5),
    'Seahawks': ('AAAAAAA', 'ABAAAAB', 6.5),
}
# Dimers pregame snapshot: favorite's spread, cover chance, total line, over chance.
NFL_WEEK13_MARKETS = {
    'Commanders': (-3.5, .51, 42.5, .46), 'Packers': (-5.5, .52, 43.5, .53),
    '49ers': (-6.5, .50, 46.5, .53), 'Bears': (-2.5, .50, 44.5, .44),
    'Buccaneers': (-6, .55, 41.5, .47), 'Lions': (-4.5, .57, 54.5, .48),
    'Bengals': (-7.5, .51, 42.5, .42), 'Eagles': (-5, .47, 38.5, .49),
    'Broncos': (-16.5, .47, 36.5, .48), 'Bills': (-9.5, .50, 44.5, .46),
    'Vikings': (-6.5, .50, 44.5, .52), 'Texans': (-2.5, .55, 38.5, .42),
    'Seahawks': (-6.5, .476, 51.5, .475),
}
DIMERS_NFL_MARKETS = 'https://www.dimers.com/nfl/live-bets'
DIMERS_SEATTLE = 'https://www.dimers.com/nfl/predictions/2026_13_sea_dal'
STATZ_SEATTLE = 'https://statz.ai/nfl/news/cowboys-vs-seahawks-prediction-picks-odds-december-7-2026'
DK_SEATTLE_ODDS = 'https://dknetwork.draftkings.com/moneyline-total-spread/?tb_eg=88808'


def nfl_week13_match(game):
    if not date(2026, 12, 3) <= local_time(game['date']).date() <= date(2026, 12, 7):
        return None
    for opponent, favorite, chance in NFL_WEEK13:
        for side, other in [('Away', 'Home'), ('Home', 'Away')]:
            if (game[side.lower()].endswith(' ' + favorite)
                    and game[other.lower()].endswith(' ' + opponent)):
                return favorite, side, other, chance
    return None


def cbs_college_picks(game):
    matchup, same_order, _ = championship_match(game)
    if game['id'] == ACC_TITLE_GAME:
        matchup, same_order = 'Wake Forest', True
    if matchup not in CBS_COLLEGE_PICKS:
        return []
    straight, spreads, points, favorite = CBS_COLLEGE_PICKS[matchup]
    sides = dict(zip('AB', ('Away', 'Home') if same_order else ('Home', 'Away')))
    return [
        pick
        for (name, _, _), winner, ats in zip(CBS_COLLEGE_PANEL, straight, spreads)
        for pick in [(name, 'Moneyline', sides[winner], 0, 'CBS Week 14 panel', CBS_COLLEGE_SU),
                     (name, 'Spread', sides[ats], -points if ats == favorite else points,
                      'CBS Week 14 panel', CBS_COLLEGE_ATS)]
    ]


def cbs_nfl_pick(game):
    matchup = nfl_week13_match(game)
    if not matchup:
        return []
    favorite, side, other, _ = matchup
    straight, spreads, points = CBS_NFL_PICKS[favorite]
    sides = {'A': side, 'B': other}
    return [
        pick
        for (name, _, _), winner, ats in zip(CBS_NFL_PANEL, straight, spreads)
        for pick in [(name, 'Moneyline', sides[winner], 0, 'CBS Week 13 panel', CBS_NFL_SU),
                     (name, 'Spread', sides[ats], -points if ats == 'A' else points,
                      'CBS Week 13 panel', CBS_NFL_ATS)]
    ]

def analyst_track_records(game):
    if game['id'] == ACC_TITLE_GAME or championship_match(game)[0] in CBS_COLLEGE_PICKS:
        return {(name, market): (record, source)
                for name, straight, spread in CBS_COLLEGE_PANEL
                for market, record, source in [('Moneyline', straight, CBS_COLLEGE_SU), ('Spread', spread, CBS_COLLEGE_ATS)]}
    if nfl_week13_picks(game):
        records = {(name, market): (record, NFL_RECORDS_SOURCE)
                   for name, (straight, spread) in NFL_TRACK_RECORDS.items()
                   for market, record in [('Moneyline', straight), ('Spread', spread)]}
        records.update({(name, market): (record, source)
                        for name, straight, spread in CBS_NFL_PANEL
                        for market, record, source in [('Moneyline', straight, CBS_NFL_SU),
                                                       ('Spread', spread, CBS_NFL_ATS)]})
        return records
    return {}


def reviewed_analysts(game, picks):
    records = analyst_track_records(game)
    rows = []
    for (name, market), (side, line, notes, url) in picks.items():
        if ' model' in name.casefold():
            continue
        if name == 'DraftKings featured parlay' or 'parlay leg' in notes.casefold():
            rows.append(dict(name=name, publisher=publisher(url),
                             key=(market, side, None if market == 'Moneyline' else line),
                             record=None, rate=None, source=None, eligible=False, status='Parlay reference'))
            continue
        record, source = records.get((name, market), (None, None))
        if record:
            wins, losses, _ = record
            decisions = wins + losses
            rate = wins / decisions
            eligible = decisions >= 30 and rate >= (.60 if market == 'Moneyline' else .53)
            status = 'Included' if eligible else 'Below cutoff'
        else:
            rate = None
            eligible = False
            status = 'No verified record for this market'
        rows.append(dict(name=name, publisher=publisher(url), key=(market, side, None if market == 'Moneyline' else line),
                         record=record, rate=rate, source=source, eligible=eligible, status=status))
    return rows


def researched_probabilities(game, detail):
    # Each tuple contains the full-game spread/total threshold or None for moneyline.
    sources = []
    if game['id'] == ACC_TITLE_GAME:
        sources.extend([
            ([(None, .584), (-3.5, .457), (57.5, .496)], 'Dimers', DIMERS_ACC),
            ([(None, .553)], 'numberFire', FANDUEL),
            ([(None, .59), (-4.5, .50), (57.5, .57)], 'StatVector',
             'https://statvector.app/ncaaf/predictions?date=2026-12-05'),
        ])
    elif game['id'] == LIBERTY_GAME or championship_match(game)[0] == 'Jacksonville State':
        sources.extend([
            ([(None, .851), (-11.5, .542), (51.5, .524)], 'Dimers', DIMERS_LIBERTY),
            ([(-12.5, .535)], 'Dimers', 'https://www.dimers.com/cfb/news/college-football-best-bets-12-04-2026-ac'),
            ([(None, .806), (-13.5, .484), (50.5, .492)], 'AccuScore',
             'https://www.accuscore.com/game/cmwrnhiqlxgxjro01qdqxp3wi'),
            ([(None, .72), (-11.5, .50), (51.5, .46)], 'StatVector',
             'https://statvector.app/ncaaf/predictions?date=2026-12-04'),
        ])
    for name, market, side, _, notes, url in nfl_week13_picks(game):
        if name == 'Dimers model' and market == 'Moneyline':
            chance = float(notes.split('%')[0]) / 100
            sources.append(([(None, chance if side == 'Home' else 1 - chance)], 'Dimers', url))
    predictor = detail.get('predictor') or {}
    away, home = [number((predictor.get(f'{side}Team') or {}).get('gameProjection'))
                  for side in ('away', 'home')]
    if None not in (away, home) and min(away, home) >= 0 and abs(away + home - 100) <= .2:
        sources.append(([(None, home / (away + home))], 'ESPN Analytics', None))
    estimates = {}
    for markets, source, url in sources:
        for line, chance in markets:
            if line is None:
                first, second = ('Moneyline', 'Home', None), ('Moneyline', 'Away', None)
            elif line < 0:
                first, second = ('Spread', 'Home', line), ('Spread', 'Away', -line)
            else:
                first, second = ('Total', 'Over', line), ('Total', 'Under', line)
            estimates.setdefault(first, {})[source] = (chance, url)
            estimates.setdefault(second, {})[source] = (1 - chance, url)
    matchup = nfl_week13_match(game)
    if matchup and matchup[0] in NFL_WEEK13_MARKETS:
        favorite, side, other, _ = matchup
        spread, cover, total, over = NFL_WEEK13_MARKETS[favorite]
        projections = [('Dimers', DIMERS_SEATTLE if favorite == 'Seahawks' else DIMERS_NFL_MARKETS,
                        [('Spread', side, spread, cover), ('Spread', other, -spread, 1 - cover),
                         ('Total', 'Over', total, over), ('Total', 'Under', total, 1 - over)])]
        if favorite == 'Seahawks':
            projections.append(('Statz', STATZ_SEATTLE, [
                ('Moneyline', side, None, .65), ('Moneyline', other, None, .35),
                ('Spread', side, -6.5, .46), ('Spread', other, 6.5, .54),
                ('Total', 'Over', 51.5, .43), ('Total', 'Under', 51.5, .57),
            ]))
        for name, url, values in projections:
            for market, selection, line, chance in values:
                estimates.setdefault((market, selection, line), {})[name] = (chance, url)
    return estimates


def ranked_picks(game, detail, book_rows, picks):
    estimates = researched_probabilities(game, detail)
    reviewed = reviewed_analysts(game, picks)
    offers = {}
    for book in book_rows:
        selections = [
            ('Moneyline', 'Away', 'Away ML'), ('Moneyline', 'Home', 'Home ML'),
            ('Spread', 'Away', game['away']), ('Spread', 'Home', game['home']),
            ('Total', 'Over', 'Over'), ('Total', 'Under', 'Under'),
        ]
        for market, side, column in selections:
            if market == 'Moneyline':
                raw = number(book.get(column))
                line, price = None, int(raw) if raw is not None and raw.is_integer() else None
            else:
                line, price = quote_parts(book.get(column))
            key = (market, side, line)
            if key not in estimates or price is None or abs(price) < 100:
                continue
            models = estimates[key]
            chance = mean(value for value, _ in models.values())
            break_even = -price / (100 - price) if price < 0 else 100 / (100 + price)
            if key in offers and offers[key]['break_even'] <= break_even:
                continue
            backing = [row for row in reviewed if row['eligible'] and row['key'] == key]
            gap = round(chance - break_even, 6)
            offers[key] = dict(key=key, chance=chance, break_even=break_even, gap=gap,
                               models=models, backing=backing, recommended=gap > 0 and len(models) >= 2 and bool(backing),
                               price=price, book=book)
    return sorted(offers.values(), key=lambda offer: (
        offer['recommended'], offer['gap'], len(offer['backing']), len(offer['models'])
    ), reverse=True)


def show_best_pick(game, detail, book_rows, picks):
    st.subheader('Best picks by market')
    st.caption('A best pick needs a positive gap over break-even, two independent forecasts, and at least one qualified analyst on the exact selection.')
    offers = ranked_picks(game, detail, book_rows, picks)
    forecasts = researched_probabilities(game, detail)
    if game['final'] or pd.Timestamp(game['date']) <= pd.Timestamp.now(tz='UTC'):
        st.info('This game has started. The rankings below are pregame references.')
    market_names = {'Moneyline': 'Moneyline', 'Spread': 'Spread', 'Total': 'Over/Under'}
    for column, (market, heading) in zip(st.columns(3), market_names.items()):
        with column, st.container(border=True):
            st.markdown(f'#### {heading}')
            best = next((offer for offer in offers if offer['key'][0] == market), None)
            if best is None:
                unpriced = [(key, models) for key, models in forecasts.items() if key[0] == market]
                if unpriced:
                    (_, side, line), models = max(unpriced, key=lambda row: mean(p for p, _ in row[1].values()))
                    st.markdown('**Forecast available**')
                    st.write(pick_description(game, market, side, line))
                    st.metric('Estimated chance to win', f'{mean(p for p, _ in models.values()):.1%}')
                    for model, (chance, url) in models.items():
                        st.markdown(f'[{model}]({url}) · {chance:.1%}' if url else f'{model} · {chance:.1%}')
                    st.caption('No sportsbook quote matches this selection and line.')
                else:
                    st.caption('No published forecast is available for this market.')
                continue
            _, side, line = best['key']
            st.markdown(f"**{'Best pick' if best['recommended'] else 'No qualified pick · top comparison'}**")
            st.write(pick_description(game, market, side, line))
            st.metric('Estimated chance to win', f"{best['chance']:.1%}")
            st.caption(f"{best['book']['Sportsbook']} {best['price']:+d} · break-even {best['break_even']:.1%} · gap {100*best['gap']:+.1f} pts")
            st.caption(best['book']['Feed'])
            st.write(f"**Qualified analysts:** {', '.join(row['name'] for row in best['backing']) or 'None at this line'}")
            if not best['recommended']:
                reasons = []
                if best['gap'] <= 0:
                    reasons.append('estimate does not clear break-even')
                if len(best['models']) < 2:
                    reasons.append('one model available at this line')
                if not best['backing']:
                    reasons.append('no qualified analyst at this line')
                st.caption(' · '.join(reasons).capitalize())
            for model, (chance, url) in best['models'].items():
                st.markdown(f'[{model}]({url}) · {chance:.1%}' if url else f'{model} · {chance:.1%}')
    st.caption('The win estimate is the simple average of the exact-match forecasts shown. Models can disagree. Historical analyst accuracy is tracked separately from the model probability.')
    if offers:
        with st.expander('All priced comparisons'):
            st.dataframe([
                {'Market': market_names[market], 'Selection': pick_description(game, market, side, line),
                 'Book': offer['book']['Sportsbook'], 'Odds': f"{offer['price']:+d}",
                 'Win estimate': f"{offer['chance']:.1%}", 'Break-even': f"{offer['break_even']:.1%}",
                 'Gap': f"{100*offer['gap']:+.1f} pts", 'Qualified analysts': len(offer['backing']),
                 'Forecasts': ' · '.join(f'{name} {value:.1%}' for name, (value, _) in offer['models'].items()),
                 'Price source': offer['book']['Feed']}
                for offer in offers for market, side, line in [offer['key']]
            ], hide_index=True, width='stretch')
    with st.expander('Analyst picks & accuracy records', expanded=True):
        reviewed = reviewed_analysts(game, picks)
        if reviewed:
            st.dataframe([
                {'Analyst': row['name'], 'Publisher': row['publisher'], 'Market': market_names[market],
                 'Selection': pick_description(game, market, side, line),
                 'Prior W–L–P': '–'.join(map(str, row['record'])) if row['record'] else '—',
                 'Hit rate': f"{row['rate']:.1%}" if row['rate'] is not None else '—',
                 'Status': row['status'], 'Record source': row['source']}
                for row in reviewed for market, side, line in [row['key']]
            ], hide_index=True, width='stretch',
               column_config={'Record source': st.column_config.LinkColumn(display_text='View record')})
        else:
            st.caption('No named analysts’ standalone picks are available for this matchup.')
        st.caption('Eligibility uses a published record in the same league and market, at least 30 decided picks, and a hit rate of at least 60% for moneyline or 53% for spread and totals. Pushes are excluded from hit rate.')


def explain_projection(game, detail, score, team_stats, logs, source_url):
    st.markdown('#### Why this projection?')
    if team_stats and all(row['Games'] >= 4 for row in team_stats):
        away, home = team_stats
        st.write(f"**Offense versus defense.** {game['away']} scores {away['Points/game']:.1f} per game and "
                 f"faces a defense allowing {home['Allowed/game']:.1f}. {game['home']} scores "
                 f"{home['Points/game']:.1f} and faces a defense allowing {away['Allowed/game']:.1f}. "
                 + ("The baseline averages those pairs to estimate each team's score."
                    if not source_url else "These season averages give context for the published score forecast."))
    for side, history in zip(('away', 'home'), logs):
        recent = history[-5:]
        if recent:
            wins = sum(scored > allowed for scored, allowed, _, _ in recent)
            st.write(f"**{game[side]} recent form.** Won {wins} of the last {len(recent)}, averaging "
                     f"{mean(p for p, _, _, _ in recent):.1f} points scored and "
                     f"{mean(q for _, q, _, _ in recent):.1f} allowed.")
    meetings = [(p, q, event) for p, q, _, event in logs[0]
                if game['hid'] in (event['aid'], event['hid'])]
    if meetings:
        p, q, event = meetings[-1]
        st.write(f"**Previous meeting.** On {local_time(event['date']):%b %d}, "
                 f"{game['away']} scored {p} and {game['home']} scored {q}.")
    if game['id'] == LIBERTY_GAME:
        st.write('**Liberty’s case.** The Flames entered 11–1 after winning 11 straight. Deshawn Purdie and '
                 'Kam Davis give Liberty both a passing and a rushing route to sustained drives.')
        st.write('**What could keep it close.** Jacksonville State quarterback Caden Creel can extend drives '
                 'with his legs, and CBS Sports questioned how well Liberty’s earlier blowouts translate to '
                 'this opponent. A few longer Jacksonville State possessions would give Liberty fewer chances to build a margin.')
        st.markdown(f'[CBS Sports matchup analysis]({CBS_LIBERTY})')
    elif game['id'] == ACC_TITLE_GAME:
        st.write('**Miami’s case.** The Hurricanes won the first game 33–20. CBS Sports reported Malachi Toney was '
                 'expected to return, giving Darian Mensah another option downfield.')
        st.write('**Wake Forest’s case.** Gio Lopez leads a Wake offense that averaged 43.3 points. '
                 'Miami can limit those possessions by leaning on the run, while quick Wake Forest scores '
                 'would make that plan harder to maintain.')
        st.markdown(f'[CBS Sports matchup analysis]({CBS_ACC})')
    else:
        injuries = [(item.get('athlete') or {}).get('displayName') for group in detail.get('injuries') or []
                    for item in group.get('injuries') or [] if (item.get('athlete') or {}).get('displayName')]
        if injuries:
            st.write(f"**Availability to watch.** ESPN lists {', '.join(injuries[:4])} on the injury report. "
                     "Player availability can change the scoring outlook.")
        if not source_url and (team_stats and all(row['Games'] >= 4 for row in team_stats)):
            st.caption('The scoring baseline uses season averages and venue. It does not adjust for opponent strength or injuries.')
    if score:
        away_score, home_score = score
        margin = abs(home_score - away_score)
        shape = ('A turnover or a single scoring drive can change a close forecast.' if margin <= 7 else
                 'The projected leader needs to sustain drives to build that margin.')
        st.write(f'**Projected game shape.** The estimated margin is {margin:.1f} points, '
                 f'with {home_score+away_score:.1f} combined. {shape}')


def render_header(slot, timestamps):
    valid = [local_time(value) for value in timestamps if value]
    last = max(valid).strftime('%b %d · %I:%M %p CT') if valid else '—'
    slot.markdown(f"""
        <div class="gridiron-header">
            <div class="gridiron-brand">
                <div class="gridiron-mark" aria-hidden="true">GA</div>
                <div>
                    <div class="game-analysis-title" role="heading" aria-level="1">Game Analysis</div>
                    <p class="gridiron-note">Football forecasts, sportsbook markets and analyst insights</p>
                </div>
            </div>
            <div class="gridiron-tag">Last refreshed · {last}</div>
        </div>
    """, unsafe_allow_html=True)


def main():
    st.set_page_config(page_title='Game Analysis', layout='wide', page_icon='🏈')
    st.markdown("""<style>
    :root {
        --grid-bg: #101326;
        --grid-panel: #1B2038;
        --grid-panel-raised: #222944;
        --grid-edge: #303957;
        --grid-text: #E8EDF8;
        --grid-muted: #A6B2CA;
        --grid-accent: #38BDF8;
        --grid-focus: #7DD3FC;
        --grid-font: "Inter", "Segoe UI", system-ui, -apple-system, BlinkMacSystemFont, sans-serif;
    }
    .stApp {
        background: radial-gradient(ellipse at 15% 0%, #202B50 0%, #151932 35%, #101326 70%);
        color: var(--grid-text);
    }
    [data-testid="stAppViewContainer"] .main .block-container,
    [data-testid="stMainBlockContainer"], .block-container {
        max-width: 1480px;
        padding: 3.8rem 2.2rem 3rem;
    }
    [data-testid="stHeader"] {background: #101326E6; border-bottom: 1px solid #303957;}
    [data-testid="stSidebar"] {
        background: #14182D;
        border-right: 1px solid var(--grid-edge);
    }
    [data-testid="stSidebar"] [data-testid="stSidebarContent"] {padding-top: 1.1rem;}
    .stApp h1, .stApp h2, .stApp h3, .stApp h4, .stApp h5,
    .stApp p, .stApp li, .stApp label,
    .stApp input, .stApp textarea, .stApp button:not([data-testid="stBaseButton-headerNoPadding"]),
    [data-testid="stMetricValue"], [data-testid="stMetricLabel"],
    [data-baseweb="select"] [role="combobox"], [data-baseweb="popover"] [role="option"] {
        font-family: var(--grid-font);
    }
    .stApp h1, .stApp h2, .stApp h3, .stApp h4 {color: #F4F7FF; letter-spacing: -.025em;}
    .stApp h2 {font-size: 1.32rem; font-weight: 700;}
    .stApp h3 {font-size: 1.12rem; font-weight: 650;}
    .stApp p, .stApp li {font-size: .92rem; line-height: 1.6;}
    .stApp a {color: var(--grid-focus);}
    .stApp a:hover {color: #BAE6FD;}
    [data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p,
    [data-testid="stCaptionContainer"] span {color: var(--grid-muted); font-size: .79rem; line-height: 1.5;}
    [data-testid="stWidgetLabel"] p {font-size: .82rem; color: #B9C5DC; font-weight: 600;}
    .gridiron-header {
        display: flex; align-items: center; gap: 1rem; justify-content: space-between;
        padding: 0 0 1.05rem; margin: 0 0 .65rem; border-bottom: 1px solid var(--grid-edge);
    }
    .gridiron-brand {display: flex; align-items: center; gap: .9rem; min-width: 0;}
    .gridiron-mark {
        width: 48px; height: 48px; flex: 0 0 48px; border-radius: 13px;
        background: linear-gradient(145deg, #1D4ED8, #0EA5E9); color: white;
        display: grid; place-items: center; box-shadow: 0 5px 24px #0EA5E933;
        font-family: var(--grid-font); font-size: 1.05rem; font-weight: 800; letter-spacing: -.06em;
    }
    .gridiron-header .game-analysis-title {
        color: #F4F7FF; margin: 0; font: 750 clamp(1.6rem, 3vw, 2.25rem)/1.1 var(--grid-font);
        letter-spacing: -.025em;
    }
    .gridiron-header .gridiron-note {margin: .3rem 0 0; color: var(--grid-muted); font-size: .82rem;}
    a[href$="#game-analysis"][aria-label="Link to heading"] {display: none;}
    .gridiron-header .gridiron-tag {
        color: #BAE6FD; background: #172B45; border: 1px solid #31547B; border-radius: 7px;
        padding: .48rem .75rem; white-space: nowrap; font: 600 .73rem var(--grid-font); letter-spacing: .03em;
    }
    .matchup-banner {
        position: relative; overflow: hidden; padding: 1.55rem 1.6rem; margin: .45rem 0 .85rem;
        border: 1px solid #3A4B76; border-radius: 15px;
        background: linear-gradient(115deg, #232B53 0%, #222749 45%, #1B3153 100%);
        box-shadow: 0 8px 26px #080A1755;
    }
    .matchup-banner h2 {margin: .2rem 0 .8rem; padding: 0; color: #F4F7FF; font-size: clamp(1.25rem, 2.7vw, 1.9rem); font-weight: 750; line-height: 1.25;}
    .matchup-logos {float: right; display: flex; align-items: center; gap: .6rem; margin-left: 1rem;}
    .matchup-logos img {
        width: clamp(36px, 6vw, 68px); height: clamp(36px, 6vw, 68px); object-fit: contain;
        padding: 6px; border-radius: 12px; border: 1px solid #FFFFFF20; background: #11162B99;
    }
    .matchup-pills {display: flex; flex-wrap: wrap; gap: .4rem;}
    .matchup-pills span {
        color: #C5D2E9; background: #12182E99; border: 1px solid #FFFFFF1C; border-radius: 6px;
        padding: .3rem .6rem; font: 500 .77rem var(--grid-font);
    }
    [data-testid="stMetric"] {
        min-width: 0; padding: .9rem 1rem; background: var(--grid-panel);
        border: 1px solid var(--grid-edge); border-radius: 11px;
    }
    [data-testid="stMetricValue"] {
        color: #F1F5FF; font-size: clamp(1.25rem, 2.5vw, 2.05rem); font-weight: 730;
        letter-spacing: -.04em; font-variant-numeric: tabular-nums; white-space: normal; overflow-wrap: anywhere;
    }
    [data-testid="stMetricLabel"] p {font-size: .78rem; color: #ACBAD2; font-weight: 600;}
    [data-testid="stVerticalBlockBorderWrapper"],
    [data-testid="stVerticalBlock"][data-border="true"] {
        border-color: var(--grid-edge); background: #171C33; border-radius: 12px;
    }
    [data-testid="stHeadingWithActionElements"] h2 {padding-top: .75rem;}
    [data-testid="stDataFrame"], [data-testid="stTable"] {
        border: 1px solid var(--grid-edge); border-radius: 10px; overflow: hidden;
        background: var(--grid-panel);
    }
    [data-testid="stTable"] th {background: var(--grid-panel-raised); color: #C0CDE4;}
    [data-testid="stTable"] td {border-color: var(--grid-edge); font-variant-numeric: tabular-nums;}
    [data-baseweb="select"] > div, [data-baseweb="input"], [data-baseweb="textarea"] {
        background: var(--grid-panel); border-color: var(--grid-edge); border-radius: 9px;
    }
    [data-baseweb="select"] > div:focus-within, [data-baseweb="input"]:focus-within,
    [data-baseweb="textarea"]:focus-within {border-color: var(--grid-focus);}
    [data-baseweb="popover"] [role="listbox"] {background: var(--grid-panel-raised);}
    [data-baseweb="popover"] [role="option"] {color: var(--grid-text);}
    [data-testid="stButton"] button, [data-testid="stFormSubmitButton"] button {
        min-height: 2.5rem; border-radius: 8px; font-weight: 650;
        color: #BAE6FD; border: 1px solid #3B719B; background: #1B3150;
        transition: background .15s ease, border-color .15s ease;
    }
    [data-testid="stButton"] button:hover, [data-testid="stFormSubmitButton"] button:hover {
        background: #25466A; border-color: var(--grid-focus); color: white;
    }
    [data-testid="stButton"] button[kind="primary"] {
        background: #26577F; border-color: var(--grid-focus); color: #F4F7FF;
    }
    [data-testid="stButton"] button:focus-visible, [data-testid="stFormSubmitButton"] button:focus-visible {
        outline: 2px solid var(--grid-focus); outline-offset: 2px;
    }
    [data-testid="stButton"] button:disabled {opacity: .55; cursor: not-allowed;}
    [data-testid="stTabs"] [role="tablist"] {
        background: #171C33; border: 1px solid var(--grid-edge); border-radius: 10px;
        padding: .3rem; gap: .25rem; flex-wrap: wrap;
    }
    [data-testid="stTabs"] [role="tab"] {
        min-height: 2.6rem; border-radius: 7px; padding: .35rem 1rem; color: #B1BDD5;
        font-weight: 650;
    }
    [data-testid="stTabs"] [role="tab"][aria-selected="true"] {background: #263A5C; color: #D4F0FF;}
    [data-testid="stTabs"] [data-baseweb="tab-highlight"] {background: var(--grid-accent);}
    [data-testid="stExpander"] details {background: #181E35; border: 1px solid var(--grid-edge); border-radius: 10px;}
    [data-testid="stExpander"] summary {color: #DDE7F8;}
    @media (max-width: 800px) {
        [data-testid="stAppViewContainer"] .main .block-container,
        [data-testid="stMainBlockContainer"], .block-container {padding: 3.35rem 1.15rem 2rem;}
        .gridiron-header .gridiron-tag {white-space: normal; text-align: right;}
        .matchup-banner {padding: 1.1rem;}
        [data-testid="stMetric"] {padding: .75rem;}
    }
    @media (max-width: 480px) {
        .gridiron-header {gap: .5rem;}
        .gridiron-brand {gap: .65rem;}
        .gridiron-mark {width: 40px; height: 40px; flex-basis: 40px;}
        .matchup-logos {float: none; margin: 0 0 .65rem;}
        [data-testid="stTabs"] [role="tab"] {padding: .3rem .6rem; font-size: .83rem;}
    }
    @media (prefers-reduced-motion: reduce) {
        [data-testid="stButton"] button, [data-testid="stFormSubmitButton"] button {transition: none;}
    }
    /* Hide native Streamlit viewer chrome, keeping the sidebar toggle and app widgets. */
    #GithubIcon,
    #MainMenu,
    [data-testid="stToolbarActions"],
    [data-testid="stMainMenu"],
    [data-testid="stAppDeployButton"],
    [data-testid="stAppViewerBadge"],
    [data-testid="stHeader"] a[href*="github.com/anime4all"],
    [data-testid="stHeader"] button[aria-label="Fork"],
    [data-testid="stHeader"] [title="Fork"],
    [class*="viewerBadge_container"],
    [class*="viewerBadge_link"],
    [class*="viewerBadge_text"],
    [class*="styles_viewerBadge"],
    [class*="viewerBadge_profile"],
    [class*="viewerBadge_avatar"] {
        display: none !important;
    }
    /* Do not hide the header or sidebar itself: mobile users need the sidebar toggle. */
    [data-testid="stHeader"] {background: transparent; border-bottom: 0;}
    </style>""", unsafe_allow_html=True)
    header = st.empty()
    render_header(header, ())
    st.session_state.setdefault('league_tile', 'College Football')
    for column, (name, icon) in zip(st.columns(2), [('NFL', '🏈'), ('College Football', '🎓')]):
        column.button(f'{icon} {name}', type='primary' if st.session_state.league_tile == name else 'secondary',
                      width='stretch', key=f'league_tile_{name}',
                      on_click=st.session_state.update, args=({'league_tile': name},))
    league = st.session_state.league_tile
    today = pd.Timestamp.now(tz=CENTRAL).date()
    rounds = schedule_rounds(league)
    labels = list(rounds)
    current = next((i for i, (_, end) in enumerate(rounds.values()) if today <= end), len(labels) - 1)
    label = st.selectbox('Schedule week · 2026 season', labels, index=current, key=f'round_{league}')
    start, end = rounds[label]
    st.caption(f'{start:%b %d, %Y} – {end:%b %d, %Y}')
    with st.sidebar:
        st.header('Data settings')
        key = os.getenv('ODDS_API_KEY', '')
        if key:
            st.caption('Odds API configured on the server.')
        else:
            key = st.text_input('Odds API key', type='password')
        include_more = st.checkbox('Include more US sportsbooks (uses extra Odds API credits)', disabled=not key)
        auto_refresh = st.checkbox('Auto-refresh every 5 minutes')
        if auto_refresh:
            st_autorefresh(interval=300000, key='refresh')
            if key:
                st.caption('Auto-refresh can use Odds API credits every five minutes.')
        if st.button('Refresh data'):
            for feed in (schedule, team_games, summary, odds_feed, kalshi_events, roster, splits_page):
                feed.clear()
    cached = False
    try:
        with st.spinner('Loading games…'):
            games, issues = schedule(league, str(start), str(end))
        for game in games:
            save('Live', 'game', game['id'], dict(game, league=league))
        if issues:
            st.caption('Schedule coverage is partial for the selected dates.')
    except RuntimeError:
        cached = True
        games = [game for game in load('Live', 'game')
                 if game.get('league') == league and start <= local_time(game['date']).date() <= end]
    games = round_games(games, (start, end), label)
    refresh_times = [game.get('retrieved') for game in games]
    render_header(header, refresh_times)
    if not games:
        st.info('No games have been listed for this week or round yet.' if not cached
                else 'ESPN could not be reached and no saved games match these dates.')
        return
    games.sort(key=lambda item: (local_time(item['date']), item['away'], item['home']))
    by_id = {game['id']: game for game in games}
    def matchup_option(event):
        game = by_id[event]
        kickoff = local_time(game['date']).strftime('%a %b %d · %I:%M %p CT')
        return f"{kickoff} — {game['away']} vs. {game['home']}"

    first_upcoming = next((i for i, game in enumerate(games) if not game['final']), 0)
    game_id = st.selectbox('Matchup', list(by_id), index=first_upcoming,
                           key=f'matchup_{league}_{label}', format_func=matchup_option)
    g = dict(by_id[game_id], sport_slug=LEAGUES[league])
    kickoff = local_time(g['date']).strftime('%a, %b %d · %I:%M %p %Z')
    matchup_banner(g, kickoff, cached)
    if st.button('Refresh spreads'):
        for feed in (schedule, summary, odds_feed, splits_page):
            feed.clear()
        st.rerun()
    with st.spinner('Loading matchup analysis…'):
        try:
            detail = summary(league, g['id'])
        except RuntimeError:
            detail = {}
        refresh_times.append(detail.get('_retrieved_at'))
        year = g.get('season') or (int(g['date'][:4]) - (int(g['date'][5:7]) < 3))
        team_stats, logs = [], []
        for team_id in (g['aid'], g['hid']):
            try:
                data, results = stats(team_games(league, team_id, year), team_id, g['date'])
            except RuntimeError:
                data, results = stats([], team_id, g['date'])
            team_stats.append(data)
            logs.append(results)
        score = projection(*team_stats, league, neutral=g.get('neutral') or g['id'] == ACC_TITLE_GAME)
        source = 'Gridiron scoring baseline using season scoring and points allowed.'
        source_url = None
        if score is None and g['id'] == ACC_TITLE_GAME:
            score = (27, 31)
            source = 'Published score forecast by Leon Blackman, Oddschecker'
            source_url = ODDSCHECKER
        elif score is None and league == 'College Football':
            school, same_order, _ = championship_match(g)
            if school:
                published_score = CHAMPIONSHIP_SCORES[school]
                score = published_score if same_order else published_score[::-1]
                source = 'Published Covers model score projection'
                source_url = CHAMPIONSHIP_MODEL
        live_rows = []
        odds = []
        if key:
            try:
                odds, credits, fetched = odds_feed(league, key, include_more,
                                                  int(datetime.now(UTC).timestamp() // 300) if auto_refresh else None)
                live_rows = odds_rows(odds, g)
                refresh_times.append(fetched)
                st.sidebar.caption(f'Odds API credits remaining: {credits} · Retrieved {fetched}')
            except (RuntimeError, requests.RequestException, ValueError):
                st.sidebar.warning('The Odds API could not return lines. Check your key or try again later.')
        splits, splits_url, splits_live = betting_splits(g, league)
        existing_dk_markets = {row['Market'] for row in live_rows if row['Book'] == 'DraftKings'}
        dk_rows = [dict(row, Book='DraftKings', Feed='DraftKings Network', Source=splits_url)
                   for row in splits] if splits_live else []
        odds_history_rows = [*live_rows, *dk_rows]
        live_rows.extend(row for row in dk_rows if row['Market'] not in existing_dk_markets)
        book_rows, _ = sportsbook_table(g, detail, live_rows)
        history_game = dict(g, scoreboard_odds=[]) if cached else g
        other_observations = [
            (event, spread_observations(dict(event, scoreboard_odds=[]) if cached else event,
                                        {}, odds_rows(odds, event)))
            for event in games if event['id'] != g['id'] and not event['final']
        ]
        history = record_spreads(history_game, detail, odds_history_rows, other_observations)
    render_header(header, refresh_times)
    picks = analyst_picks('Live', g)
    analysis_tab, best_pick_tab = st.tabs(['Game forecast', 'Best pick dashboard'])
    with analysis_tab:
        show_prediction(g, detail, score, source, source_url, team_stats, logs)
        show_cover(g, score, logs, book_rows)
        show_analyst_picks(g, picks)
        show_markets(g, league, book_rows, bool(key))
        show_movement(g, history, detail, any('snapshot' in row['Feed'].lower() for row in book_rows))
        show_team_details(g, league, detail, team_stats, logs)
        show_splits(g, splits, splits_url, splits_live)
        show_prediction_markets(g, league)
    with best_pick_tab:
        show_best_pick(g, detail, book_rows, picks)

if __name__ == '__main__':
    main()


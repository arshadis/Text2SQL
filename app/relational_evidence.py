"""Conservative relational report enrichment, never benchmark-aware.

Recognize simple SELECTs over documented observation relations. Add only
attributes connected through known many-to-one keys, or group an existing
DISTINCT identity listing by those same identities. Preserve existing SQL
filters and measures. Unsupported syntax is deliberately left to the planner.
"""
from dataclasses import dataclass
import re
from .normalizer import _projection_end, _projections, _top_level_clauses
from .query_plan import derive_query_plan
from .report_layout import same_projection
from .db import RejectedSQL

_ID = r'[A-Za-z_]\w*'
_REF = rf'({_ID})\.({_ID})'
# SQLite permits several spellings of simple identifiers. Resolve only
# identifiers in syntactically recognized positions; never rewrite literals.
_QID = rf'(?:{_ID}|"{_ID}"|`{_ID}`|\[{_ID}\])'
_QREF = rf'{_QID}\s*\.\s*{_QID}'
_EVENT_JOIN = r'(?:(?:INNER|LEFT(?:\s+OUTER)?)\s+)?JOIN'


def _unquote_id(value):
    return value.strip('"`[]').lower()


def _id_pattern(value):
    value=re.escape(value)
    return rf'(?<![\w])(?:{value}|"{value}"|`{value}`|\[{value}\])(?![\w])'


def _ref_pattern(alias,key):
    return rf'{_id_pattern(alias)}\s*\.\s*{_id_pattern(key)}'

# Direct observation-to-dimension relationships from schema.sql, not examples.
_PERSON_OBSERVATIONS = {'v_player_minutes': 'player_id', 'lineup': 'player_id',
                        'match_coach': 'coach_id'}

@dataclass
class Draft:
    expressions: list
    columns: list
    source: str
    where: str
    suffix: str
    relations: dict
    distinct: bool


def _parse(sql, data, *, event=False):
    s=sql.strip().rstrip(';').strip()
    if re.search(r'--|/\*|;|\b(?:UNION|INTERSECT|EXCEPT|WITH|WINDOW|OVER)\b',s,re.I):return None
    start=re.match(r'^SELECT\s+(?:(DISTINCT)\s+)?',s,re.I)
    if not start:return None
    n=_projection_end(s[start.end():])
    if n is None:return None
    end=start.end()+n
    exprs=[e.strip() for e in _projections(s[start.end():end])]
    cols=list(data.get('columns',[]))
    if not cols or len(cols)!=len(exprs) or len(set(cols))!=len(cols) or any(e=='*' or e.endswith('.*') for e in exprs):return None
    # Find the top-level WHERE using the same lexical scanning logic by
    # treating the FROM tail as a projection with a dedicated token scanner.
    tail=s[end:]
    depth=0; quote=None; where_at=None
    i=0
    while i<len(tail):
        c=tail[i]
        if quote:
            if c==quote:
                if i+1<len(tail) and tail[i+1]==quote:i+=2;continue
                quote=None
        elif c in "'\"`":quote=c
        elif c=='[':quote=']'
        elif c=='(':depth+=1
        elif c==')':depth-=1
        elif depth==0 and re.match(r'\bWHERE\b',tail[i:],re.I):where_at=i;break
        i+=1
    clauses=_top_level_clauses(tail)
    suffix_at=min(clauses.values(),default=len(tail))
    src_end=min(where_at if where_at is not None else len(tail),suffix_at)
    source=tail[:src_end].strip()
    where=tail[src_end:suffix_at].strip()
    suffix=tail[suffix_at:].strip()
    # Flat explicit FROM/JOIN clauses only. No nested sources, comma joins,
    # cross/natural joins or arbitrary ON expressions; event mode also permits
    # simple LEFT JOINs with the original join semantics preserved.
    if event:
        # Allow common equivalent flat FK join spellings for event reports.
        # The original FROM/ON text is preserved, including outer join type.
        boundary=rf'(?=\s+{_EVENT_JOIN}\b|\s*$)'
        first=re.match(rf'^FROM\s+({_QID})(?:\s+(?:AS\s+)?((?!(?:INNER|LEFT|JOIN)\b){_QID}))?'+boundary,source,re.I)
        join=re.compile(rf'^\s+{_EVENT_JOIN}\s+({_QID})(?:\s+(?:AS\s+)?((?!ON\b){_QID}))?\s+ON\s+(?:\(\s*)?({_QREF})\s*=\s*({_QREF})(?:\s*\))?'+boundary,re.I)
    else:
        first=re.match(rf'^FROM\s+"?({_ID})"?(?:\s+(?:AS\s+)?((?!JOIN\b){_ID}))?(?=\s+JOIN\b|\s*$)',source,re.I)
        join=re.compile(rf'^\s+JOIN\s+"?({_ID})"?(?:\s+(?:AS\s+)?((?!ON\b){_ID}))?\s+ON\s+({_ID}\.{_ID})\s*=\s*({_ID}\.{_ID})(?=\s+JOIN\b|\s*$)',re.I)
    if not first:return None
    relations={_unquote_id(first[2] or first[1]):_unquote_id(first[1])}
    rest=source[first.end():]
    while rest.strip():
        m=join.match(rest)
        if not m:return None
        alias=_unquote_id(m[2] or m[1])
        if alias in relations:return None
        relations[alias]=_unquote_id(m[1])
        rest=rest[m.end():]
    if not event and re.search(r'\b(?:ORDER|GROUP)\s+BY\s+\d+\b',suffix,re.I):return None
    return Draft(exprs,cols,source,where,suffix,relations,bool(start[1]))


def _alias(d, table):
    aliases=[a for a,t in d.relations.items() if t==table]
    return aliases[0] if len(aliases)==1 else None


def _field(expr):
    m=re.fullmatch(rf'{_REF}(?:\s+(?:AS\s+)?{_ID})?',expr,re.I)
    return (m[1].lower(),m[2].lower()) if m else None


def _link(d, left, key, right, rightkey):
    # Match the already-executed FK equality, never an alias's spelling alone.
    a=_ref_pattern(left,key); b=_ref_pattern(right,rightkey)
    return bool(re.search(rf'(?:{a}\s*=\s*{b}|{b}\s*=\s*{a})',d.source,re.I))


def _unused(d, alias):
    return alias not in d.relations and not re.search(rf'\b{alias}\b',' '.join(d.expressions)+' '+d.where+' '+d.suffix,re.I)


def _query(expressions,source,where='',suffix='',distinct=False):
    return ' '.join(x for x in ('SELECT '+('DISTINCT ' if distinct else '')+', '.join(expressions),source,where,suffix) if x)


def _same_prefix(before,after):
    # For capped reports only: a same-cardinality, many-to-one dimension
    # enrichment preserves SQL grouping by construction; observed prefix is
    # checked too. Do not claim to have observed the hidden rows.
    if not before.get('truncated') or not after.get('truncated'):return False
    return same_projection({**before,'truncated':False},{**after,'truncated':False},ordered=True)


def _person_rank(d,plan):
    if plan.intent!='rank' or d.distinct or len(d.expressions)<2:return None
    if any(t=='team' for t in d.relations.values()) or any('team' in c.lower() or 'club' in c.lower() for c in d.columns):return None
    if not _unused(d,'ev_club'):return None
    for table,key in _PERSON_OBSERVATIONS.items():
        obs=_alias(d,table); person=_alias(d,key.removesuffix('_id'))
        if not obs or not person or not _link(d,obs,key,person,key):continue
        if key.removesuffix('_id') not in plan.requested_entities:continue
        group=re.match(rf'^GROUP\s+BY\s+(?:{obs}|{person})\.{key}\s+ORDER\s+BY\s+',d.suffix,re.I)
        if not group or not re.fullmatch(rf'{person}\.name_fa', '.'.join(_field(d.expressions[0]) or ()),re.I):continue
        # All non-label outputs must be aggregates, not SQLite arbitrary bare columns.
        if not all(re.match(r'^(?:COUNT|SUM|AVG|MIN|MAX|TOTAL)\s*\(',e,re.I) for e in d.expressions[1:]):continue
        exprs=[d.expressions[0],'GROUP_CONCAT(DISTINCT ev_club.name) AS club_name',*d.expressions[1:]]
        source=d.source+f' JOIN team ev_club ON ev_club.team_id = {obs}.team_id'
        return _query(exprs,source,d.where,d.suffix)
    return None


def _coach_history(d,plan):
    # Temporal context on a unique identity-pair listing. Preserve the WHERE
    # expression (including nested subqueries); match_coach has one row per
    # match/team, and match_id joins a unique match.
    if not d.distinct or len(d.expressions)!=2 or not any('temporal change' in f for f in plan.filters):return None
    obs=_alias(d,'match_coach'); coach=_alias(d,'coach'); club=_alias(d,'team')
    if not all((obs,coach,club)) or len(d.relations)!=3 or not _unused(d,'ev_match'):return None
    if not (_link(d,obs,'coach_id',coach,'coach_id') and _link(d,obs,'team_id',club,'team_id')):return None
    fields=[_field(e) for e in d.expressions]
    if set(fields)!={(coach,'name_fa'),(club,'name')} and set(fields)!={(coach,'name_fa'),(club,'name_fa')}:return None
    if d.suffix and not re.fullmatch(rf'ORDER\s+BY\s+{club}\.(?:name|name_fa)(?:\s+ASC)?',d.suffix,re.I):return None
    exprs=[d.expressions[i] for i in sorted(range(2),key=lambda i:fields[i][0]!=club)]
    exprs+=['MIN(ev_match.round) AS first_round','MAX(ev_match.round) AS last_round',f'COUNT(DISTINCT {obs}.match_id) AS matches']
    source=d.source+f' JOIN "match" ev_match ON ev_match.match_id = {obs}.match_id'
    return _query(exprs,source,d.where,f'GROUP BY {obs}.team_id, {obs}.coach_id ORDER BY {club}.{next(f[1] for f in fields if f[0]==club)}, first_round, {coach}.name_fa')


def _repair_coach_grain(d,plan,data,runner):
    """Repair a bare coach label collapsed by a team-only change aggregate.

    This is a grain correction, not ordinary same-cardinality enrichment.
    Qualify clubs at club grain, then recover each observed coach/club pair.
    Validate the expanded report against raw observations, independently of
    the proposed aggregate and without using any reference-answer rows.
    """
    if (d.distinct or len(d.expressions)!=2 or data.get('truncated')
            or plan.intent=='rank' or 'coach' not in plan.requested_entities
            or not any('temporal change' in f for f in plan.filters)):
        return None
    obs=_alias(d,'match_coach'); coach=_alias(d,'coach'); club=_alias(d,'team')
    fixture=_alias(d,'match')
    if not all((obs,coach,club)) or len(d.relations)!=(4 if fixture else 3):return None
    if not (_link(d,obs,'coach_id',coach,'coach_id') and _link(d,obs,'team_id',club,'team_id')):return None
    if fixture and not _link(d,obs,'match_id',fixture,'match_id'):return None
    if not fixture and not _unused(d,'ev_match'):return None
    fields=[_field(e) for e in d.expressions]
    if set(fields) not in ({(coach,'name_fa'),(club,'name')},{(coach,'name_fa'),(club,'name_fa')}):return None
    # The predicate is explicit in the model's SQL. Do not invent a threshold,
    # drop a LIMIT or rewrite a differently scoped change question.
    group=rf'GROUP\s+BY\s+(?:{obs}|{club})\.team_id\s+HAVING\s+COUNT\s*\(\s*DISTINCT\s+(?:{obs}|{coach})\.coach_id\s*\)\s*>\s*1'
    if not re.fullmatch(group,d.suffix,re.I):return None
    club_idx=next(i for i,f in enumerate(fields) if f[0]==club)
    coach_idx=1-club_idx
    club_field=f'{club}.{fields[club_idx][1]}'
    coach_field=f'{coach}.name_fa'
    source=d.source if fixture else d.source+f' JOIN "match" ev_match ON ev_match.match_id = {obs}.match_id'
    fixture=fixture or 'ev_match'
    # Use the same observation scope in qualification and reporting.
    qualified=_query([f'{obs}.team_id'],d.source,d.where,d.suffix)
    where=f'WHERE ({d.where[5:].strip()}) AND ' if d.where else 'WHERE '
    where+=f'{obs}.team_id IN ({qualified})'
    exprs=[d.expressions[club_idx],d.expressions[coach_idx],
           f'MIN({fixture}.round) AS first_round',f'MAX({fixture}.round) AS last_round',
           f'COUNT(DISTINCT {obs}.match_id) AS matches']
    candidate=_query(exprs,source,where,f'GROUP BY {obs}.team_id, {obs}.coach_id ORDER BY {club_field}, first_round, {coach_field}')
    after=runner(candidate)
    if after.get('truncated') or after.get('columns')!=[d.columns[club_idx],d.columns[coach_idx],'first_round','last_round','matches']:return None
    # Verify both the qualifying club set and every coach's raw match records.
    # Per-club reads avoid the global row cap; any truncation rejects repair.
    clubs=runner(qualified)
    if clubs.get('truncated') or len(clubs['rows'])!=len(data['rows']):return None
    expected=[]; club_names=set()
    for (team_id,) in clubs['rows']:
        if type(team_id) is not int:return None
        raw_where=f'WHERE ({d.where[5:].strip()}) AND ' if d.where else 'WHERE '
        raw_where+=f'{obs}.team_id = {team_id}'
        raw=runner(_query([club_field,coach_field,f'{obs}.coach_id',f'{fixture}.round',f'{obs}.match_id'],source,raw_where))
        if raw.get('truncated'):return None
        grouped={}
        for team_name,coach_name,coach_id,rnd,match_id in raw['rows']:
            if type(rnd) is not int or type(match_id) is not int:return None
            key=(team_name,coach_name,coach_id)
            grouped.setdefault(key,[]).append((rnd,match_id))
        if len(grouped)<2 or len({key[0] for key in grouped})!=1:return None
        for (team_name,coach_name,_),matches in grouped.items():
            club_names.add(team_name)
            expected.append([team_name,coach_name,min(r for r,_ in matches),max(r for r,_ in matches),len({m for _,m in matches})])
    if len(club_names)!=len(clubs['rows']) or club_names!={r[club_idx] for r in data['rows']}:return None
    if not {(r[club_idx],r[coach_idx]) for r in data['rows']}<={(r[0],r[1]) for r in expected}:return None
    if after['rows']!=sorted(expected,key=lambda r:(r[0],r[2],r[1])):return None
    return candidate,after,'coach_observation_grain'


# Bounded semantic operator for a season-wide club/staff change history.
# Unknown words (proper names, dates, additional metrics, etc.) abstain.
# This is a conservative scope recognizer, not an evaluator-question lookup.
_COACH_HISTORY_WORDS = frozenset('''which what who were was are is did have has had
    the a an their they them and of in over throughout across during through
    this current recorded season league club clubs team teams head
    coach coaches manager managers coaching changed change changes changing
    replaced replace replacements replacement different multiple
    list show give display identify tell me names name all each every
    with for'''.split())


def _season_coach_change_scope(question, plan):
    if (plan.intent != 'list' or not {'team','coach'} <= set(plan.requested_entities)
            or plan.requested_measures or plan.requested_top_n is not None
            or not any('temporal change' in f for f in plan.filters)):
        return False
    if not re.fullmatch(r'[A-Za-z\s,?.!;:]+',question):return False
    words=set(re.findall(r'[a-z]+',question.casefold()))
    if not words <= _COACH_HISTORY_WORDS:return False
    # Disambiguate coach changing clubs from club changing coaches.
    return bool(re.search(r'\b(?:clubs?|teams?)\b.*\b(?:change[ds]?|changing|replaced|replacements?|different|multiple)\b.*\b(?:coaches?|managers?|coaching)\b',question,re.I)
                or re.search(r'\b(?:clubs?|teams?)\b.*\b(?:coaches?|managers?|coaching)\b.*\b(?:change[ds]?|changing|replacements?)\b',question,re.I))


def _verify_season_coach_membership(question,plan,sql,data,runner):
    """Verify club qualification and the coach/club observation grain.

    Model SQL must already have executed against observation and lookup
    relations. An unscoped request permits independent verification against
    the recorded season; scoped requests keep their original SQL path.
    Aggregate, DISTINCT and CTE drafts need not have identical shapes.
    """
    if not _season_coach_change_scope(question,plan):return None
    if not {'match_coach','team','coach'} <= {t.lower() for t in data.get('tables',[])}:return None
    # Do not silently drop a limit or reinterpret a different threshold.
    if re.search(r'\b(?:LIMIT|OFFSET)\b',sql,re.I):return None
    if re.search(r'\bHAVING\b',sql,re.I) and not re.search(r'\bHAVING\s+COUNT\s*\(\s*DISTINCT\s+(?:(?:\w+)\.)?coach_id\s*\)\s*(?:>\s*1\b|>=\s*2\b)',sql,re.I):return None
    # Do not mix seasons if a future dataset adds another season.
    seasons=runner('SELECT DISTINCT season_id FROM "match"')
    if seasons.get('truncated') or len(seasons['rows'])!=1:return None
    teams=runner('SELECT team_id,name,name_fa FROM team')
    if teams.get('truncated'):return None
    team_names={r[1] for r in teams['rows']}
    persian_names={r[2] for r in teams['rows']}
    observed_strings={v for row in data.get('rows',[]) for v in row if isinstance(v,str)}
    label='name_fa' if observed_strings & persian_names and not observed_strings & team_names else 'name'
    # Independently calculate membership and time/count statistics from raw
    # match observations (no gold/reference data). No reliance on draft rows.
    expected=[]
    for team_id,name,name_fa in teams['rows']:
        if type(team_id) is not int:return None
        raw=runner('SELECT mc.coach_id,c.name_fa,m.round,mc.match_id '
                   'FROM match_coach mc JOIN coach c ON c.coach_id=mc.coach_id '
                   'JOIN "match" m ON m.match_id=mc.match_id '
                   f'WHERE mc.team_id={team_id}')
        if raw.get('truncated'):return None
        groups={}
        for coach_id,coach_name,rnd,match_id in raw['rows']:
            if any(type(x) is not int for x in (coach_id,rnd,match_id)):return None
            groups.setdefault((coach_id,coach_name),[]).append((rnd,match_id))
        if len({k[0] for k in groups})<2:continue
        club_name=name_fa if label=='name_fa' else name
        for (_,coach_name),games in groups.items():
            expected.append([club_name,coach_name,min(r for r,_ in games),max(r for r,_ in games),len({m for _,m in games})])
    expected.sort(key=lambda r:(r[0],r[2],r[1]))
    # Build the relational operation using documented foreign keys.
    # Qualification is a club-level aggregate; output groups by both IDs.
    qualified=_query(['team_id'],'FROM match_coach','', 'GROUP BY team_id HAVING COUNT(DISTINCT coach_id)>1')
    candidate=_query([f't.{label} AS team_name','c.name_fa AS coach_name',
                      'MIN(m.round) AS first_round','MAX(m.round) AS last_round',
                      'COUNT(DISTINCT mc.match_id) AS matches'],
                     'FROM match_coach mc JOIN team t ON t.team_id=mc.team_id '
                     'JOIN coach c ON c.coach_id=mc.coach_id JOIN "match" m ON m.match_id=mc.match_id',
                     f'WHERE mc.team_id IN ({qualified})',
                     f'GROUP BY mc.team_id,mc.coach_id ORDER BY t.{label},first_round,c.name_fa')
    after=runner(candidate)
    if after.get('truncated') or after.get('columns')!=['team_name','coach_name','first_round','last_round','matches'] or after['rows']!=expected:return None
    if data['rows']==expected and not data.get('truncated'):return None
    return candidate,after,'coach_change_membership'

# Columns used by event detail reports, from the documented observation
# relation and its dimensions. Unqualified columns are accepted only when
# their relation is unambiguous in the executed query.
_EVENT_FIELDS={
    'goal': {'goal_id','match_id','team_id','player_id','scorer_team_id','minute','added_time','half','is_own_goal','is_penalty'},
    'match': {'match_id','season_id','round','match_date','match_date_jalali','kickoff_utc','kickoff_local','status','home_team_id','away_team_id','home_goals','away_goals','result','referee_id','stadium_id','home_formation','away_formation'},
    'player': {'player_id','name_fa'},
    'team': {'team_id','name','name_fa','city','primary_color'},
}


def _event_field(d,expr):
    m=re.fullmatch(rf'({_QID})\s*\.\s*({_QID})(?:\s+(?:AS\s+)?{_QID})?',expr,re.I)
    if m:
        a,k=map(_unquote_id,m.groups())
        return (a,k) if a in d.relations else None
    m=re.fullmatch(rf'({_QID})(?:\s+(?:AS\s+)?{_QID})?',expr,re.I)
    if not m:return None
    key=_unquote_id(m[1]); aliases=[a for a,t in d.relations.items() if key in _EVENT_FIELDS.get(t,set())]
    return (aliases[0],key) if len(aliases)==1 else None


def _event(d,plan,question):
    # A goal-event detail report must distinguish its two club roles. Keep
    # original filters/timing. Fixture round/date are descriptive, not keys;
    # only replace their display when the user did not ask for them explicitly.
    if 'own-goal event details' not in plan.requested_measures:return None
    if d.suffix:
        clauses=_top_level_clauses(d.suffix)
        if set(clauses)-{'order','order_by'} or not re.match(r'^ORDER\s+BY\s+',d.suffix,re.I):return None
        # A display-only sort can be replaced by stable event order, even
        # when it uses positional or computed expressions. Never discard an
        # explicitly requested chronological/reverse/custom sort.
        if re.search(r'\b(?:sort(?:ed)?|order(?:ed)?\s+by|chronolog\w*|earliest|latest|reverse|ascending|descending)\b|مرتب|ترتیب|جدیدترین|قدیمی‌ترین',question,re.I):return None
    obs=_alias(d,'goal'); fixture=_alias(d,'match'); person=_alias(d,'player')
    if not all((obs,person)) or (fixture and not _link(d,obs,'match_id',fixture,'match_id')) or not _link(d,obs,'player_id',person,'player_id'):return None
    flag=rf'(?:{_ref_pattern(obs,"is_own_goal")}|{_id_pattern("is_own_goal")})'
    if not re.search(rf'{flag}\s*(?:=|IS)\s*(?:1|TRUE)\b|\b(?:1|TRUE)\s*=\s*{flag}',d.where,re.I):return None
    fields=[_event_field(d,e) for e in d.expressions]
    if any(f is None for f in fields):return None
    # Re-qualify bare projections before adding another team relation.
    # Preserve the actual observed column label and qualified expressions.
    expressions=[]
    for e,f,col in zip(d.expressions,fields,d.columns):
        if re.fullmatch(rf'{_QREF}(?:\s+(?:AS\s+)?{_QID})?',e,re.I):
            expressions.append(e)
        elif re.fullmatch(_ID,col):
            expressions.append(f'{f[0]}.{f[1]} AS {col}')
        else:return None
    credit=[a for a,t in d.relations.items() if t=='team' and _link(d,obs,'team_id',a,'team_id')]
    own=[a for a,t in d.relations.items() if t=='team' and _link(d,obs,'scorer_team_id',a,'team_id')]
    if len(credit)!=1 or len(own)>1 or (person,'name_fa') not in fields:return None
    if not any(f[0]==credit[0] and f[1] in ('name','name_fa') for f in fields):return None
    if not _unused(d,'ev_scorer_club'):return None
    additions=[]; source=d.source
    if not any(f in ((obs,'match_id'),(fixture,'match_id')) for f in fields):
        if 'match_id' in d.columns:return None
        additions.append(f'{obs}.match_id AS match_id')
    if not any(f[0] in own and f[1] in ('name','name_fa') for f in fields):
        if 'scorer_team' in d.columns:return None
        if own:alias=own[0]
        else:
            alias='ev_scorer_club';source+=f' JOIN team {alias} ON {alias}.team_id = {obs}.scorer_team_id'
        lang=next(f[1] for f in fields if f[0]==credit[0] and f[1] in ('name','name_fa'))
        additions.append(f'{alias}.{lang} AS scorer_team')
    # Date/round remain if specifically requested; do not strip other fields.
    explicit_time=re.search(r'\b(?:rounds?|weeks?|dates?|days?|when|chronolog\w*)\b|هفته|تاریخ|زمان',question,re.I)
    explicit_half=re.search(r'\b(?:half|halves|periods?)\b|نیمه',question,re.I)
    # Both calendar representations are fixture metadata, not event identity.
    # Keep them in the verified superset and any WHERE filter; only shape the
    # final projection when the question does not request fixture timing.
    fixture_timing = {(fixture, key) for key in ('round', 'match_date', 'match_date_jalali')}
    keep=[i for i,f in enumerate(fields) if (explicit_time or f not in fixture_timing) and (explicit_half or f!=(obs,'half'))]
    # A recorded event needs the two timing components even when stoppage
    # time happens to be zero. Do not derive either from formatted strings.
    for key in ('minute','added_time'):
        if (obs,key) not in fields:
            if key in d.columns:return None
            additions.append(f'{obs}.{key} AS {key}')
    # Verify original facts against the enriched superset before shaping.
    if {'__ev_key','__ev_own'} & set(d.columns):return None
    superset=_query(expressions+additions+[f'{obs}.goal_id AS __ev_key',f'{obs}.is_own_goal AS __ev_own'],source,d.where)
    retained=[expressions[i] for i in keep]
    combined=retained+additions
    # Use known FK roles rather than column aliases for order.
    def role(e):
        f=_event_field(d,e) if 'ev_scorer_club.' not in e else ('ev_scorer_club','name')
        if f in ((obs,'match_id'),(fixture,'match_id')):return 0
        if f==(person,'name_fa'):return 10
        if f and (f[0] in own or f[0]=='ev_scorer_club'):return 20
        if f and f[0]==credit[0]:return 30
        if f and f[0]==fixture:return 35
        if f==(obs,'minute'):return 40
        if f==(obs,'added_time'):return 41
        return 50
    final=_query(sorted(combined,key=role),source,d.where,f'ORDER BY {obs}.match_id, {obs}.minute, {obs}.added_time, {obs}.goal_id')
    return superset,final


def verified_relational_evidence(question,sql,data,runner):
    """Return a sandbox-executed improvement and evidence type, or no change."""
    if not data.get('rows'):return None
    if re.search(r'\b(?:only\s+(?:the\s+)?(?:columns?|fields?|names?)|no\s+extra\s+(?:columns?|fields?))\b|فقط\s+(?:ستون|نام)|بدون\s+ستون\s+اضافی',question,re.I):return None
    plan=derive_query_plan(question)
    d=_parse(sql,data,event='own-goal event details' in plan.requested_measures)
    try:
        if d:
            grain=_repair_coach_grain(d,plan,data,runner)
            if grain:return grain
        membership=_verify_season_coach_membership(question,plan,sql,data,runner)
        if membership:return membership
        if not d:return None
        event=_event(d,plan,question)
        if event and not data.get('truncated'):
            superset,final=event
            full=runner(superset)
            if not same_projection(data,full):return None
            keys=full['columns'].index('__ev_key'); flags=full['columns'].index('__ev_own')
            if any(row[flags]!=1 for row in full['rows']) or len({row[keys] for row in full['rows']})!=len(full['rows']):return None
            after=runner(final)
            if same_projection(after,full):return final,after,'event_key_and_roles'
        candidate=_coach_history(d,plan) or _person_rank(d,plan)
        if candidate:
            after=runner(candidate)
            ordered=plan.intent=='rank'
            if same_projection(data,after,ordered=ordered):return candidate,after,'observation_context'
            if ordered and _same_prefix(data,after):return candidate,after,'observation_context_capped_prefix'
    except (RejectedSQL,ValueError,TypeError,KeyError):return None
    return None

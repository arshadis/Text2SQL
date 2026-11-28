"""Stable report presentation and evidence enrichment, independent of eval data.

The convention is identity/context first, exposure before measured quantities,
then timing/differentials. SQL is re-executed; never rearrange only JSON rows.
"""
from collections import Counter
import re
from .normalizer import _projection_end, _projections, _top_level_clauses
from .query_plan import derive_query_plan


def _role(col, cols, question):
    c=col.casefold()
    if c in {'match_id','fixture_id','round','matchweek'}: return 0
    if c in {'match_date','fixture_date','date'}:
        # Dates identify a result card, but are attributes in a plain list
        # of named entities. Keep those labels ahead of the optional date.
        fixture_card=bool(set(cols)&{'round','matchweek','home_goals','away_goals','home_score','away_score'})
        return 1 if fixture_card else 35
    if c in {'home','home_team','home_club','home_name','home_team_name'}: return 10
    if c in {'away','away_team','away_club','away_name','away_team_name'}: return 11
    if c in {'played','games_played','matches_played','appearances','sample_size','total_matches','total_games','matches_count'}: return 30
    if c in {'first_round','last_round','first_date','last_date'}: return 35
    if c in {'goal_diff','goal_difference','gd'}: return 50
    if c in {'minute','added_time','stoppage_time','period'}: return 45
    if c in {'home_goals','home_score'}: return 40
    if c in {'away_goals','away_score'}: return 41
    coach_history=bool({'first_round','last_round'}<=set(cols) or (question and any('temporal change' in f for f in derive_query_plan(question).filters)))
    if c in {'scorer','scorer_name','player_name','player','goalkeeper','goalkeeper_name','coach','coach_name','referee','referee_name'}: return 20 if not (coach_history and 'coach' in c) else 25
    if c in {'scorer_team','scorer_team_name','scorer_club','scorer_club_name'}: return 21
    if c in {'credited_team','credited_team_name','benefited_team','beneficiary_team','benefited_team_name'}: return 22
    if c in {'team','club','teams','clubs','team_name','club_name'}: return 15 if coach_history else 25
    if c in {'stadium','name','name_fa','decision'} or re.search(r'(?:^|_)(?:name|team|club)$',c): return 20
    return 40


def canonical_projection(sql, data, question=None):
    """Only a simple explicit SELECT without position-sensitive clauses.

    Stable sort by report roles. Unknown projections are left in their relative
    order. No row-count policy or query-specific layouts are used.
    """
    statement=sql.strip().rstrip(';')
    first=re.match(r'^SELECT\s+(?:(?:DISTINCT|ALL)\s+)?',statement,re.I)
    if not first or re.search(r'--|/\*|\b(?:UNION|INTERSECT|EXCEPT|WINDOW)\b',statement,re.I): return None
    clauses=_top_level_clauses(statement)
    for key in ('order','group_by'):
        if key not in clauses:continue
        start=clauses[key]
        stop=min((x for x in clauses.values() if x>start),default=len(statement))
        clause=re.sub(r'^\s*(?:ORDER|GROUP)\s+BY\s+','',statement[start:stop],flags=re.I)
        if any(re.match(r'\s*\(?\s*[+-]?\d+\b',part) for part in _projections(clause)):return None
    end=_projection_end(statement[first.end():])
    if end is None:return None
    end+=first.end()
    cols=list(data.get('columns') or [])
    exprs=_projections(statement[first.end():end])
    if len(cols)<2 or len(set(cols))!=len(cols) or len(exprs)!=len(cols) or data.get('truncated'):return None
    if any(x.strip()=='*' or x.strip().endswith('.*') for x in exprs):return None
    # Exposure counts precede conditional outcome counts. Determine this
    # from the SQL expression, not from an arbitrary alias or count value.
    # Applicable to any simple report over a single event relation.
    def projection_role(i):
        e=exprs[i].strip()
        if (len(cols)==2 and re.search(r'\b(?:SUM|COUNT)\s*\(\s*(?:CASE\b|[^()]*=)', ', '.join(exprs),re.I) and re.match(r'^COUNT\s*\(\s*(?:\*|(?:[A-Za-z_]\w*\.)?[A-Za-z_]\w*)\s*\)(?:\s|$)',e,re.I)):
            return 30
        return _role(cols[i],[c.casefold() for c in cols],question)
    order=sorted(range(len(cols)),key=projection_role)
    if order==list(range(len(cols))):return None
    return statement[:first.end()]+', '.join(exprs[i].strip() for i in order)+' '+statement[end:]


def same_projection(before,after,*,ordered=False):
    """Every original column/value must still exist in every observed row."""
    a=list(before.get('columns') or []); b=list(after.get('columns') or [])
    if (not a or len(set(a))!=len(a) or len(set(b))!=len(b) or not set(a)<=set(b)
        or before.get('truncated') or after.get('truncated')):return False
    try:
        idx=[b.index(c) for c in a]
        old=[tuple(repr(v) for v in row) for row in before['rows']]
        new=[tuple(repr(row[i]) for i in idx) for row in after['rows']]
        return old==new if ordered else Counter(old)==Counter(new)
    except (IndexError,KeyError,TypeError):return False


def enrichment_hints(question,sql,data):
    """Optional explanatory evidence for general temporal/person reports."""
    p=derive_query_plan(question); cols={str(c).casefold() for c in data.get('columns',[])}
    if not data.get('rows') or data.get('truncated'):return []
    code=sql.casefold(); hints=[]
    if ('coach' in p.requested_entities and any('temporal change' in f for f in p.filters)
            and 'match_coach' in code and not {'first_round','last_round','matches'}<=cols):
        hints.append('For a coach change history, include first_round, last_round, and matches (count of distinct recorded match IDs) for each existing coach/club pair. Derive rounds from actual match records; do not infer tenure dates.')
    if (p.intent=='rank' and {'player','coach'}.intersection(p.requested_entities)
            and re.search(r'\b(?:v_player_minutes|match_coach|lineup|goal)\b',code)
            and not any(re.search(r'(?:^|_)(?:clubs?|teams?)(?:_name)?$',c) for c in cols)):
        hints.append('For individual rankings include the associated club label(s) from the same observation records. Preserve the existing person-level totals and ranking; if multiple clubs occur, aggregate their distinct labels without splitting the person total.')
    return hints


def shared_fixture_status_candidate(question, sql):
    """Apply an already-present status predicate to symmetric fixture alternatives.

    Narrowly recognizes two parenthesized equality-conjunction branches OR-ed
    at the outer WHERE level followed by a single status condition. Do not
    rewrite an explicit asymmetric or mixed-status request, other predicates,
    complex Boolean expressions, or quoted/commented SQL fragments.
    """
    p=derive_query_plan(question)
    if 'match result' not in p.requested_measures or re.search(r'\b(?:scheduled|cancelled|awarded|upcoming|or\s+else)\b|لغو|برنامه',question,re.I):return None
    if not re.match(r'^\s*SELECT\b',sql,re.I) or re.search(r'--|/\*|\b(?:UNION|INTERSECT|EXCEPT|WITH)\b',sql,re.I):return None
    from .db import scrub_noncode
    code=scrub_noncode(sql)
    where=re.search(r'\bWHERE\b',code,re.I)
    if not where:return None
    pattern=r"\s*(?P<a>\([^()]+\))\s+OR\s+(?P<b>\([^()]+\))\s+AND\s+(?P<status>(?:[A-Za-z_]\w*\.)?status\s*=\s*'finished')\s*(?=;?\s*$|\b(?:ORDER\s+BY|LIMIT|GROUP\s+BY)\b)"
    m=re.match(pattern,sql[where.end():],re.I)
    if not m:return None
    # Branches must both consist of the same two column equalities with
    # exchanged values: an unordered pair of sides of one fixture.
    def branch(text):
        pat=r"\s*([A-Za-z_]\w*\.[A-Za-z_]\w*)\s*=\s*('(?:[^']|'')*'|\d+)\s+AND\s+([A-Za-z_]\w*\.[A-Za-z_]\w*)\s*=\s*('(?:[^']|'')*'|\d+)\s*"
        n=re.fullmatch(pat,text[1:-1],re.I)
        return {n[1].casefold():n[2],n[3].casefold():n[4]} if n else None
    a,b=branch(m['a']),branch(m['b'])
    if not a or not b or len(a)!=2 or set(a)!=set(b) or a==b or sorted(a.values())!=sorted(b.values()):return None
    if not (re.search(r'\bhome_team_id\b',code,re.I) and re.search(r'\baway_team_id\b',code,re.I)):return None
    end=where.end()+m.end()
    return sql[:where.end()]+' ('+m['a']+' OR '+m['b']+') AND '+m['status']+' '+sql[end:]


def recorded_extra_projections(sql,before,after):
    """Reject enrichment via constant expressions or opaque SQL projections.

    This is a conservative structural check, not proof of correct new joins.
    """
    first=re.match(r'^\s*SELECT\s+(?:(?:DISTINCT|ALL)\s+)?',sql,re.I)
    if not first or re.search(r'--|/\*|\b(?:UNION|INTERSECT|EXCEPT)\b',sql,re.I):return False
    end=_projection_end(sql[first.end():])
    if end is None:return False
    expressions=_projections(sql[first.end():first.end()+end])
    columns=after.get('columns',[])
    if len(expressions)!=len(columns):return False
    ref=r'[A-Za-z_]\w*\.[A-Za-z_]\w*'
    value=rf'(?:{ref}|(?:MIN|MAX|COUNT|GROUP_CONCAT)\s*\(\s*(?:DISTINCT\s+)?{ref}\s*\)|COUNT\s*\(\s*\*\s*\))'
    for col,expression in zip(columns,expressions):
        if col in before.get('columns',[]):continue
        if not re.fullmatch(value+r'(?:\s+(?:AS\s+)?[A-Za-z_]\w*)?',expression.strip(),re.I):return False
    return True

"""Public compact-leaderboard presentation policy and venue-scoped standings.

No evaluation artifacts are loaded. The preview is optional, never overrides
explicit top-N or requests for all rows, and never modifies a metric or filter.
Keep short tables (up to 12 rows) complete. For longer tables the product
default is three rows for club/staff tables and five for player rankings;
the answer explicitly labels this as a preview, not all leaders.
"""
from __future__ import annotations
import re
from .contract import infer_contract
from .query_plan import derive_query_plan
from .normalizer import _top_level_clauses, _projections, _projection_end
from .db import RejectedSQL


def venue_scoped_standings(question, sql):
    """Substitute a venue-filtered equivalent of the standings relation.

    This is a relational view specialization, not a stored answer query. It
    preserves the model's outer projection, filters, ordering and aliases.
    Only flat, single-reference SELECT statements are eligible.
    """
    p=derive_query_plan(question)
    venue=[v for v in ('home','away') if any(f.startswith(v+' side only') for f in p.filters)]
    if len(venue)!=1 or 'points' not in p.requested_measures:return None
    if not re.match(r'^\s*SELECT\b',sql,re.I) or re.search(r'--|/\*|\b(?:WITH|UNION|INTERSECT|EXCEPT|SELECT\s+DISTINCT)\b',sql,re.I):return None
    pat=r'\bFROM\s+v_standings\b(?:\s+(?:AS\s+)?((?!(?:JOIN|WHERE|ORDER|GROUP|HAVING|LIMIT)\b)[A-Za-z_]\w*))?'
    m=re.search(pat,sql,re.I)
    if not m or len(re.findall(r'\bv_standings\b',sql,re.I))!=1:return None
    # Do not silently substitute scope in an explicit comparison.
    if re.search(r'\b(?:overall|versus|vs\.?|compare|both)\b|مقایسه|در مجموع',question,re.I):return None
    # Same column contract as the catalog's v_standings, but based on the
    # requested per-team venue observations. Standard football scoring.
    view=f'''(SELECT club.team_id, club.name AS team, club.name_fa AS team_fa,
      COUNT(*) AS played, SUM(f.outcome='W') AS won,
      SUM(f.outcome='D') AS drawn, SUM(f.outcome='L') AS lost,
      SUM(f.goals_for) AS goals_for, SUM(f.goals_against) AS goals_against,
      SUM(f.goals_for)-SUM(f.goals_against) AS goal_diff,
      SUM(CASE f.outcome WHEN 'W' THEN 3 WHEN 'D' THEN 1 ELSE 0 END) AS points
      FROM v_team_match f JOIN team club ON f.team_id=club.team_id
      WHERE f.venue='{venue[0]}' GROUP BY club.team_id)'''
    return sql[:m.start()]+'FROM '+view+' AS '+(m[1] or 'v_standings_scoped')+sql[m.end():]


def preview_size(question):
    c=infer_contract(question); p=derive_query_plan(question)
    if c.grain!='ranking' or c.target_rows is not None or p.intent!='rank':return None
    if re.search(r'\b(?:all|every|each|full|complete|entire|ties?|tied|joint|only|single|one|rank\s+the)\b|همه|تمام|کامل|مساوی|فقط|تنها',question,re.I):return None
    if 'player' in p.requested_entities:return 5
    if {'team','coach','referee','stadium'} & set(p.requested_entities):return 3
    return None


def verified_rank_preview(question,sql,data,runner):
    n=preview_size(question)
    if not n or data.get('row_count',0)<=12:return None
    s=sql.strip().rstrip(';').strip()
    if not re.match(r'^SELECT\s+',s,re.I) or re.search(r'--|/\*|\b(?:UNION|INTERSECT|EXCEPT|OFFSET)\b',s,re.I):return None
    clauses=_top_level_clauses(s)
    if 'order' not in clauses:return None
    end=clauses.get('limit',len(s)); order=s[clauses['order']:end]
    if 'limit' in clauses and not re.fullmatch(r'LIMIT\s+\d+\s*',s[end:],re.I):return None
    parts=_projections(re.sub(r'^ORDER\s+BY\s+','',order,flags=re.I))
    first=re.fullmatch(r'(.+?)\s+(ASC|DESC)(?:\s+NULLS\s+(?:FIRST|LAST))?',parts[0].strip(),re.I)
    if not first:return None
    rows=data['rows']; cols=data['columns']; key=first[1].strip()
    # Verify that the primary ORDER BY is a visible numeric metric. Match
    # aliases, qualified source fields, or the actual selected expression.
    start=re.match(r'^SELECT\s+(?:(?:DISTINCT|ALL)\s+)?',s,re.I).end()
    stop=_projection_end(s[start:])
    if stop is None:return None
    expressions=_projections(s[start:start+stop]); metric=None
    if len(expressions)!=len(cols):return None
    for i,(col,expr) in enumerate(zip(cols,expressions)):
        bare=re.sub(r'\s+AS\s+[A-Za-z_]\w*\s*$','',expr.strip(),flags=re.I)
        if key.casefold() in (str(col).casefold(),bare.casefold(),str(i+1)):
            if all(isinstance(r[i],(int,float)) and not isinstance(r[i],bool) for r in rows):metric=i;break
    if metric is None:return None
    candidate=s[:end].rstrip()+f' LIMIT {n}'
    try: result=runner(candidate)
    except RejectedSQL:return None
    if result.get('columns')!=cols or result.get('truncated') or result.get('rows')!=rows[:n]:return None
    return candidate,result,n

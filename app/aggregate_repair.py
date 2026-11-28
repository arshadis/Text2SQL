"""Conservative correction of SQLite COUNT(boolean), never an answer template.

Only simple equality against a literal in a numeric count/points request.
No gold questions, row counts, or SQL are loaded. The caller validates and
executes the replacement through the normal read-only sandbox.
"""
from __future__ import annotations
import re
from .db import scrub_noncode

_METRIC = re.compile(r'\b(?:points?|count|number|how many|total)\b|امتیاز|تعداد|چند', re.I)
_COUNT = re.compile(r"\bCOUNT\s*\(\s*((?:[A-Za-z_]\w*\.)?[A-Za-z_]\w*\s*=\s*(?:'[^']*'|[0-9]+))\s*\)", re.I)


def conditional_count_candidate(question: str, sql: str) -> str | None:
    if not isinstance(sql,str) or not _METRIC.search(question):
        return None
    clean = scrub_noncode(sql)
    edits=[]
    for match in _COUNT.finditer(sql):
        # Do not rewrite examples inside string literals or SQL comments.
        if clean[match.start():match.start()+5].upper() != 'COUNT':
            continue
        edits.append((match.start(),match.end(),f'COUNT(CASE WHEN {match.group(1)} THEN 1 END)'))
    if not edits:
        return None
    for start,end,replacement in reversed(edits):
        sql=sql[:start]+replacement+sql[end:]
    return sql


# Domain truth table: a venue-scoped point contribution is 3 for a win,
# 1 for a draw, 0 otherwise, including every match on the opposite side.
# Parse only a closed subset of CASE expressions. Unknown syntax is left to
# the model, not guessed or executed in the checker.
VENUE_POINTS_ISSUE = ('Venue-specific points violate football scoring: only wins at the requested venue '
                      'earn 3 points and only draws at that venue earn 1; other rows earn 0.')


def venue_points_candidate(question: str, sql: str) -> str | None:
    from .query_plan import derive_query_plan
    from .normalizer import _projection_end, _projections
    p = derive_query_plan(question)
    sides = [v for v in ('home', 'away') if any(f.startswith(v+' side only') for f in p.filters)]
    if len(sides) != 1 or 'points' not in p.requested_measures:
        return None
    if re.search(r'\b(?:overall|versus|vs\.?|compare|both|hypothetical|scoring system|per win|per draw)\b|مقایسه|فرضی|به ازای هر برد', question, re.I):
        return None
    side = sides[0]
    if not isinstance(sql, str) or re.search(r'--|/\*|\b(?:WITH|UNION|INTERSECT|EXCEPT|HAVING)\b', sql, re.I):
        return None
    start = re.match(r'^\s*SELECT\s+', sql, re.I)
    if not start or len(re.findall(r'\bSELECT\b', scrub_noncode(sql), re.I)) != 1:
        return None
    end = _projection_end(sql[start.end():])
    if end is None:
        return None
    end += start.end()
    tail = sql[end:]
    source = re.match(r'FROM\s+"?v_team_match"?\b"?(?:\s+(?:AS\s+)?((?!(?:JOIN|WHERE|GROUP|ORDER|LIMIT|LEFT|INNER|CROSS)\b)[A-Za-z_]\w*))?', tail, re.I)
    if not source or len(re.findall(r'\bv_team_match\b', tail, re.I)) != 1:
        return None
    alias = source.group(1) or 'v_team_match'
    qualifier = rf'(?:{re.escape(alias)}\.)?'
    field = rf'{qualifier}(venue|outcome)'
    field_eq = re.compile(rf"\s*{field}\s*=\s*'([^']*)'\s*", re.I)
    reversed_eq = re.compile(rf"\s*'([^']*)'\s*=\s*{field}\s*", re.I)

    def parse_eq(expr):
        match = field_eq.fullmatch(expr)
        if match:
            name, value = match[1].lower(), match[2]
        else:
            match = reversed_eq.fullmatch(expr)
            if not match:
                return None
            name, value = match[2].lower(), match[1]
        if value not in ({'home','away'} if name == 'venue' else {'W','D','L'}):
            return None
        return name, value

    def parse_predicate(expr):
        # AND binds more tightly than OR, as in SQLite. No arbitrary SQL,
        # extra fields, functions or parentheses in this supported subset.
        alternatives = []
        for disjunct in re.split(r'\bOR\b', expr, flags=re.I):
            conditions = [parse_eq(term) for term in re.split(r'\bAND\b', disjunct, flags=re.I)]
            if any(c is None for c in conditions):
                return None
            alternatives.append(conditions)
        return alternatives

    # A simple top-level WHERE venue=... conjunct already scopes the facts.
    # Never infer a venue filter from a CASE branch, JOIN, or OR alternative.
    allowed_sides = ('home','away')
    where = re.search(r'\bWHERE\b(.*?)(?:\bGROUP\s+BY\b|\bORDER\s+BY\b|\bLIMIT\b|$)', tail, re.I|re.S)
    if where:
        predicate = where[1].strip().rstrip(';')
        if not re.search(r'\bOR\b|[()]', predicate, re.I):
            for conjunct in re.split(r'\bAND\b', predicate, flags=re.I):
                term = parse_eq(conjunct)
                if term and term[0]=='venue':
                    if term[1] != side:
                        # Rewriting the measure alone would not fix a wrong filter.
                        return None
                    allowed_sides = (side,)

    branches_re = re.compile(r'\bWHEN\s+(.+?)\s+THEN\s+([0-9]+)\s*(?=\bWHEN\b|$)', re.I|re.S)
    projections = _projections(sql[start.end():end])
    edits = []
    for i, projection in enumerate(projections):
        match = re.fullmatch(r'\s*SUM\s*\(\s*CASE\s+(.+?)\s+ELSE\s+([0-9]+)\s+END\s*\)\s+AS\s+([A-Za-z_]\w*)\s*', projection, re.I|re.S)
        if not match or not re.search(r'points?', match[3], re.I):
            continue
        body, default, label = match[1], int(match[2]), match[3]
        # Do not silently rewrite an expression used elsewhere in the query.
        # An ORDER BY alias or position is fine and remains unchanged.
        if re.search(r'\bCASE\b', scrub_noncode(tail), re.I):
            continue
        head = re.match(rf'^{field}\s+(?=WHEN\b)', body, re.I)
        simple_field = head[1].lower() if head else None
        if head:
            body = body[head.end():]
        branches = []
        pos = 0
        for branch in branches_re.finditer(body):
            if body[pos:branch.start()].strip():
                break
            if simple_field:
                literal = re.fullmatch(r"'([^']*)'", branch[1].strip())
                if not literal or literal[1] not in ({'home','away'} if simple_field=='venue' else {'W','D','L'}):
                    break
                conditions = [[(simple_field,literal[1])]]
            else:
                conditions = parse_predicate(branch[1])
                if conditions is None:
                    break
            branches.append((conditions,int(branch[2])))
            pos = branch.end()
        if not branches or body[pos:].strip():
            continue

        def actual(venue, outcome):
            values = {'venue':venue,'outcome':outcome}
            for conditions, result in branches:
                if any(all(values[k]==v for k,v in terms) for terms in conditions):
                    return result
            return default

        def expected(venue,outcome):
            return {'W':3,'D':1,'L':0}[outcome] if venue==side else 0

        if all(actual(v,o)==expected(v,o) for v in allowed_sides for o in ('W','D','L')):
            continue
        fixed = (f"SUM(CASE WHEN {alias}.venue = '{side}' AND {alias}.outcome = 'W' THEN 3 "
                 f"WHEN {alias}.venue = '{side}' AND {alias}.outcome = 'D' THEN 1 ELSE 0 END) AS {label}")
        edits.append((i,fixed))
    if len(edits)!=1:
        return None
    i,fixed=edits[0]
    projections[i]=fixed
    return sql[:start.end()]+', '.join(part.strip() for part in projections)+' '+tail

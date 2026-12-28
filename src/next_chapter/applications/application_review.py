"""Outcome cohorts and individually approved search criteria adjustments."""
import copy
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import timedelta

from fastapi import Depends, Request

from next_chapter.jobs import criteria
from next_chapter.applications.application_workflow import local_today
from next_chapter.jobs.job_evaluation import band
from next_chapter.jobs.job_search import in_europe
from next_chapter.jobs.location import country_name, reach
from next_chapter.web.answers import answer, json_body, query, refused

RESPONSES = {'Screening','Interview','Offer'}
DIMENSIONS = ('region','eligibility','level','source','band')
SMALL = 5


def sponsor_query():
    """The search for work permit sponsorship that the review can propose, or nothing without a role and a technology."""
    role=criteria.chosen_role()
    return [f'{role.technologies[0]} {role.titles[0]} work permit sponsorship','{europe:visa}'] if role.technologies else []


def dimensions(application, job, area):
    countries=set(job.get('countries') or [])
    home=country_name(area['country'])
    looked_in=countries & reach(area,'look_in')
    if countries=={area['country']}:
        region=home
    elif in_europe(job | {'countries':list(countries),'location':job.get('location','')}):
        region='Europe'
    elif looked_in:
        region=', '.join(sorted(map(country_name,looked_in)))
    elif job.get('eligibility_tag')=='remote':
        region='International remote'
    else:
        region='Other' if countries else 'Unknown'
    eligibility=job.get('eligibility_tag') or (home if region==home else 'No visa needed' if countries & reach(area,'visa_free') else 'Unknown')
    title=application['role']+' '+(job.get('seniority') or '')
    level=('Unknown' if application['source']=='imported' else 'Stretch' if job.get('level_tag')=='stretch'
           else 'Senior' if re.search(r'\b(?:senior|sr)\b',title,re.I) else 'Unspecified')
    evaluation=job.get('evaluation') or {}
    job_band=evaluation.get('band') or (band(job['score'])+' (rules)' if type(job.get('score')) is int else 'Unknown')
    return dict(region=region,eligibility=eligibility,level=level,
                source=application['source'] or job.get('source') or 'Unrecorded',band=job_band)


def summarize(rows):
    counts=Counter(row['status'] for row in rows)
    replies=sum(counts[status] for status in RESPONSES)
    total=len(rows)
    return dict(applications=total,responses=replies,response_rate=round(100*replies/total,1) if total else None,
                small=total<SMALL,statuses=dict(counts))


def review(conn, scope='all', rules=None, today=None):
    today=today or local_today()
    if scope not in ('all','week'):
        raise ValueError('Choose all applications or the past seven days.')
    where=' WHERE a.date_applied BETWEEN ? AND ?' if scope=='week' else ''
    dates=((today-timedelta(days=6)).isoformat(),today.isoformat()) if scope=='week' else ()
    # Live linked job metadata is preferred. Older records may only have a frozen posting.
    query="""SELECT a.*,COALESCE(
               (SELECT d.data FROM discovered_jobs d WHERE d.application_id=a.id ORDER BY d.id LIMIT 1),
               s.job_snapshot,'{}') AS job
             FROM applications a LEFT JOIN preparation_submissions s ON s.application_id=a.id"""
    rules=criteria.current() if rules is None else rules
    rows=[dict(row) | dimensions(row,json.loads(row['job']),rules['location']) for row in conn.execute(query+where,dates)]
    segments={}
    for dimension in DIMENSIONS:
        groups=defaultdict(list)
        for row in rows:
            groups[row[dimension]].append(row)
        segments[dimension]={key:summarize(items) for key,items in sorted(groups.items())}
    rejected=[row for row in rows if row['status']=='Rejected']
    stages=Counter(row['rejection_stage'] or 'unknown' for row in rejected)
    reasons=Counter(row['rejection_reason'].strip() or 'Unrecorded' for row in rejected)
    proposals=[]
    check_first=[row for row in rows if row['region']=='Europe' and row['eligibility']=='check_first'
                 and row['source']!='imported']
    signal=summarize(check_first)
    query=sponsor_query()
    asked=criteria.placed('linkedin',query,rules['location']) if query else []
    if not signal['small'] and not signal['responses'] and asked and asked[0] not in criteria.queries_for('linkedin',rules):
        proposals.append(dict(id='linkedin-europe-work-permit',category='Queries',
                              title='Add a Europe search for explicit work permit sponsorship',
                              detail=f'Add “{query[0]}” to the P1 LinkedIn searches.',
                              evidence=signal,label='European Check first applications'))
    revision=hashlib.sha256(json.dumps([scope,criteria.revision(rules),proposals],sort_keys=True).encode()).hexdigest()
    return dict(scope=scope,totals=summarize(rows),segments=segments,rejections=dict(stages=dict(stages),reasons=dict(reasons)),
                proposals=proposals,revision=revision)


def approve(conn, scope, proposal_id, revision):
    rules=criteria.current()
    evaluation=review(conn,scope,rules)
    if evaluation['revision']!=revision or not any(item['id']==proposal_id for item in evaluation['proposals']):
        raise ValueError('This proposal changed or was already applied. Refresh the review.')
    approved=copy.deepcopy(rules)
    queries=approved['search_queries']
    if 'linkedin' in queries:
        queries['linkedin'].append(sponsor_query())
    else:
        queries.setdefault('p1',{}).setdefault('linkedin',[]).append(sponsor_query())
    return criteria.save(approved)


def register_application_review(app, db):
    @app.get('/api/reports/job-search')
    def job_search_review(request: Request,conn=Depends(db)):
        try:
            return answer(review(conn,query(request,'scope','all')))
        except ValueError as exc:
            return refused(str(exc),400)

    @app.post('/api/reports/job-search/approve')
    def approve_proposal(request: Request,conn=Depends(db)):
        payload=json_body(request)
        if not isinstance(payload,dict):
            return refused('Choose a proposal to approve.',400)
        radar=app.state.job_radar
        if not radar.lock.acquire(blocking=False):
            return refused('Wait for the current daily run to finish.',409)
        try:
            try:
                approve(conn,payload.get('scope','all'),payload.get('id'),payload.get('revision'))
            except ValueError as exc:
                return refused(str(exc),400)
            radar.rescore_all()
        finally:
            radar.lock.release()
        return answer(dict(ok=True))

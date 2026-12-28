"""Bounded, public, read-only job-board adapters. No logins or block bypasses.

Every source is asked under the app's own name and only where its robots file allows. The one exception is the
LinkedIn reader in linkedin_reader.py: off until the user switches it on, with its own limits.
"""
import html
import json
import re
import ssl
import unicodedata
import urllib.request
from urllib.error import HTTPError
from urllib.robotparser import RobotFileParser
import certifi
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from html.parser import HTMLParser
from urllib.parse import unquote, urlencode, urljoin, urlsplit

HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; PersonalJobRadar/1.0)', 'Accept': 'text/html,application/json,text/plain'}
from next_chapter.jobs import criteria as criteria_config
from next_chapter.jobs.location import NAMES, countries_in, either, reach, region_holds, regions_in


class _Relevant:
    """Relevance prefilter that follows the editable criteria."""
    def search(self, title, any_case=False):
        return criteria_config.search_title(criteria_config.current()['relevant_pattern'], title, any_case)


RELEVANT = _Relevant()


def download(url, check_redirects=False, headers=HEADERS, handlers=()):
    context = ssl.create_default_context(cafile=certifi.where())
    opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=context), *handlers)
    if check_redirects or urlsplit(url).path == '/robots.txt':
        opener.add_handler(PublicRedirect())
    with opener.open(urllib.request.Request(url, headers=headers), timeout=15) as response:
        body = response.read(8_000_001)
        if len(body) > 8_000_000:
            raise ValueError('Public response exceeds safe size limit.')
        return body.decode('utf-8', errors='replace')


class PublicRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old, new = urlsplit(req.full_url), urlsplit(newurl)
        if (old.netloc != new.netloc or new.scheme != 'https'
                or old.path == '/robots.txt'):
            raise ValueError('Cross-site redirect was skipped.')
        require_public(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


@lru_cache(maxsize=32)
def robots_for_day(origin, utc_day):
    rules = RobotFileParser()
    try:
        rules.parse(download(origin + '/robots.txt').splitlines())
    except HTTPError as exc:
        if exc.code not in (404, 410):
            raise
    return rules


def require_public(url):
    parts = urlsplit(url)
    if parts.scheme != 'https' or not parts.hostname or parts.username or parts.password:
        raise ValueError('Only public HTTPS sources are queried.')
    origin = 'https://' + parts.netloc
    rules = robots_for_day(origin, datetime.now(timezone.utc).date())
    entries = [entry for entry in rules.entries if entry.applies_to('PersonalJobRadar')]
    if not entries and rules.default_entry:
        entries = [rules.default_entry]
    target = unquote((parts.path or '/') + ('?' + parts.query if parts.query else ''))
    matches = [(0, True)]
    for entry in entries:
        for line in entry.rulelines:
            pattern = unquote(line.path)
            path = pattern.removesuffix('$')
            expression = re.escape(path).replace(r'\*', '.*') + ('$' if pattern.endswith('$') else '')
            if re.match(expression, target):
                matches.append((len(path.replace('*', '')), line.allowance))
    if not max(matches)[1]:
        raise ValueError('Source robots.txt disallows this path.')


def asked_host(url):
    """The host as it would be asked: percent-decoded, with the Unicode forms of letters and dots made plain."""
    host = unicodedata.normalize('NFKC', unquote(urlsplit(url).hostname or ''))
    return host.replace('\u3002', '.').lower().rstrip('.')


def fetch(url):
    host = asked_host(url)
    if not re.fullmatch(r'[a-z0-9._:-]*', host):
        raise ValueError('Not a public address.')
    if host == 'linkedin.com' or host.endswith('.linkedin.com'):
        raise ValueError('LinkedIn is read only by its own reader, when you switch it on.')
    require_public(url)
    return download(url, check_redirects=True)


def text(value):
    return re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]*>', ' ', str(value or '')))).strip()


class Page(HTMLParser):
    def __init__(self, body):
        super().__init__(); self.tags = []; self.scripts = []; self.script = None
        self.feed(body)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs); self.tags.append((tag, attrs))
        if tag == 'script': self.script = [attrs, '']

    def handle_data(self, data):
        if self.script is not None: self.script[1] += data

    def handle_endtag(self, tag):
        if tag == 'script' and self.script is not None:
            self.scripts.append(self.script); self.script = None


def description_text(value):
    class Reader(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True);self.parts=[];self.skip=0
        def handle_starttag(self,tag,attrs):
            if tag in ('script','style'):self.skip+=1
            if self.skip:return
            if tag in ('p','div','section','ul','ol','h1','h2','h3','h4','br'):self.parts.append('\n')
            if tag=='li':self.parts.append('\n• ')
            if tag in ('h1','h2','h3','h4'):self.parts.append('## ')
        def handle_endtag(self,tag):
            if tag in ('script','style'):
                self.skip=max(0,self.skip-1);return
            if not self.skip and tag in ('p','div','section','li','ul','ol','h1','h2','h3','h4'):self.parts.append('\n')
        def handle_data(self,data):
            if not self.skip:self.parts.append(data)
    reader=Reader();reader.feed(str(value or ''));reader.close()
    lines=[re.sub(r'[^\S\n]+',' ',line).strip() for line in ''.join(reader.parts).splitlines()]
    return re.sub(r'\n{3,}','\n\n','\n'.join(lines)).strip()[:60000]


def walk(value):
    if isinstance(value, dict):
        yield value
        for child in value.values(): yield from walk(child)
    elif isinstance(value, list):
        for child in value: yield from walk(child)


def schema_jobs(body, url):
    result = []
    for attrs, data in Page(body).scripts:
        if attrs.get('type') != 'application/ld+json': continue
        try: nodes = list(walk(json.loads(data)))
        except ValueError: continue
        for node in nodes:
            kind = node.get('@type', [])
            if 'JobPosting' not in ([kind] if isinstance(kind, str) else kind): continue
            org = node.get('hiringOrganization') or {}
            addresses = [x for x in walk(node.get('jobLocation', {})) if 'addressLocality' in x or 'addressCountry' in x]
            countries = [x['addressCountry'] for x in addresses if isinstance(x.get('addressCountry'), str)]
            location = '; '.join(', '.join(str(x.get(k) or '') for k in ('addressLocality','addressRegion','addressCountry') if x.get(k)) for x in addresses)
            mode = 'remote' if node.get('jobLocationType') == 'TELECOMMUTE' else 'unknown'
            result.append(dict(title=node.get('title'), company=org.get('name') if isinstance(org,dict) else org,
                url=node.get('url') or url, description=node.get('description'), date=node.get('datePosted') or '',
                location=location, countries=countries, work_mode=mode))
    return result


def details(urls, parser, cache):
    rows, errors = [], []
    def one(url):
        if url in cache and cache[url].get('description'):
            return [dict(cache[url], id=cache[url].get('source_id',''), date=cache[url].get('published_at',''))]
        return parser(fetch(url), url)
    with ThreadPoolExecutor(max_workers=2) as pool:
        for url, outcome in zip(urls, pool.map(lambda u: attempt(one, u), urls)):
            if isinstance(outcome, Exception): errors.append(type(outcome).__name__ + ': ' + str(outcome)[:90])
            elif not outcome: errors.append('No supported job data on detail page')
            else: rows.extend(outcome)
    return rows, errors


def attempt(function, *args):
    try: return function(*args)
    except Exception as exc: return exc


def links(body, base, pattern, limit=8):
    return list(dict.fromkeys(urljoin(base, a['href']) for tag,a in Page(body).tags
        if tag == 'a' and a.get('href') and re.search(pattern, a['href'])
        and urlsplit(urljoin(base,a['href'])).hostname == urlsplit(base).hostname))[:limit]


# Sites that serve one country. They run only for a user who lives there or looks there.
NATIONAL_SITES = {'Kariyer.net': 'TR'}


def kariyer_detail(body, url):
    def field(name):
        m = re.search(r'data-test="'+name+r'"[^>]*>(.*?)</(?:div|a|span)>', body, re.S)
        return text(m[1]) if m else ''
    page = Page(body)
    published = next((a['lastpublishdate'] for _,a in page.tags if a.get('lastpublishdate')), '')
    try: published = datetime.strptime(published,'%d.%m.%Y').date().isoformat()
    except ValueError: published = ''
    # Nuxt string literal only, no evaluation of its executable wrapper.
    match = re.search(r'qualifications:("(?:\\.|[^"\\])*")',body)
    description = json.loads(match[1]) if match else ''
    crumbs = [x.get('name','') for attrs,data in page.scripts if attrs.get('type')=='application/ld+json'
              for x in walk(json.loads(data)) if x.get('@type')=='ListItem']
    location = field('company-location') or '; '.join(x for x in crumbs if any(c in x for c in ('İstanbul','Ankara','İzmir','Bursa','Antalya')))
    # Read the primary detail attributes, never recommended-job cards below it.
    primary = next((a for _,a in page.tags if 'positionlevel' in a and 'workmodeltext' in a),{})
    model = primary.get('workmodeltext','').casefold()
    mode = 'remote' if re.search(r'uzaktan|remote',model) else 'hybrid' if 'hibrit' in model else 'onsite' if 'yerinde' in model else 'unknown'
    return [dict(title=field('job-title'),company=field('company-name'),url=url,countries=['TR'],location=location,
        date=published,description=description,work_mode=mode)]


def kariyer_candidates(body, base, window=7):
    candidates = []
    card = None
    for tag, attrs in Page(body).tags:
        if tag == 'div' and attrs.get('data-test') == 'ad-card':
            card = attrs
        if tag != 'a' or attrs.get('data-test') != 'ad-card-item' or not card:
            continue
        url = urljoin(base, attrs.get('href',''))
        age = (card.get('time') or '').casefold()
        days = re.search(r'(\d+)\s*gün', age)
        if urlsplit(url).netloc == urlsplit(base).netloc and '/is-ilani/' in urlsplit(url).path and (
            RELEVANT.search(card.get('positionname',''))
        ) and (not days or int(days[1]) <= window):
            candidates.append((int(days[1]) if days else 0, url))
        card = None
    return [url for _, url in sorted(candidates, key=lambda item:item[0])]


def landing(cache):
    base='https://landing.jobs'; body=fetch(base+'/jobs')
    payload = next((json.loads(data) for attrs,data in Page(body).scripts if attrs.get('id')=='initial-search-results'),None)
    if payload is None: raise ValueError('Public search schema changed')
    offers=payload['offers']; errors=[]; rows=[]
    for j in offers:
        skills=[s['name'] for s in j.get('skills',[])]
        if not (RELEVANT.search(j['title']) or RELEVANT.search(str(skills))): continue
        url=j['url']; description=cache.get(url,{}).get('description','')
        if len(rows)<8 and not description:
            try:
                host=asked_host(url)
                # Only its own pages: an offer may name a site whose switch is off.
                found=schema_jobs(fetch(url),url) if host=='landing.jobs' or host.endswith('.landing.jobs') else []
                if found: description=found[0]['description']
            except Exception as exc:errors.append(str(exc)[:100])
        rows.append(dict(id=j['id'],title=j['title'],company=j['company_name'],url=url,date=j['published_at'],
            location=j.get('location') or '',countries=[j['country_code']] if j.get('country_code') else [],skills=skills,
            description=description,work_mode='remote' if j.get('full_remote') else 'hybrid' if j.get('partial_remote') else 'onsite'))
    return rows,errors,'First 50 board listings; jobs that match your role, up to 8 details. Bounded coverage.'


def wad_detail(body,url):
    markdown = re.search(r'^## (?:About the Role|Description)\s*\n(.+)', body, re.M | re.S)
    if markdown:
        date = re.search(r'^\s*-\s*\*\*Published:\*\* (.+)', body, re.M)
        return [dict(url=url, description=markdown[1].strip(), date=published_date(date[1]) if date else '')]
    found = schema_jobs(body,url)
    if found: return found
    section = re.search(r'Job description\s*</h2>\s*(.*?)</section>',body,re.S)
    if not section: return []
    skills = next((a.get('content','') for tag,a in Page(body).tags if tag=='meta' and a.get('property')=='og:description'),'')
    return [dict(url=url,description=text(section[1])+' '+skills)]


def published_date(value):
    try:
        return datetime.strptime(value.strip(), '%B %d, %Y').date().isoformat()
    except ValueError:
        return ''


def wad(cache):
    rows=[];errors=[]
    for query in criteria_config.queries_for('wearedevelopers')[:2]:
        body=fetch('https://www.wearedevelopers.com/jobs.md?'+urlencode({'country':'all','q':query}))
        for block in re.split(r'^## ',body,flags=re.M)[1:]:
            company=re.search(r'\*\*Company:\*\* (.+)',block);url=re.search(r'\[View job\]\((https://[^)]+)\)',block)
            loc=re.search(r'\*\*Location:\*\* (.+)',block);published=re.search(r'\*\*Published:\*\* (.+)',block)
            if not (company and url):continue
            if urlsplit(url[1]).netloc != 'www.wearedevelopers.com' or not urlsplit(url[1]).path.startswith('/jobs/'):
                continue
            date=''
            if published:
                date=published_date(published[1])
            u=url[1];description=cache.get(u,{}).get('description','')
            rows.append(dict(title=block.splitlines()[0],company=company[1],url=u,location=loc[1] if loc else '',
                date=date,description=description,work_mode='unknown'))
    rows.sort(key=lambda row:row['date'],reverse=True)
    candidates = {j['url']: j for j in reversed(rows)}
    candidates = sorted(candidates.values(), key=lambda job: job['date'], reverse=True)[:4]
    for row in candidates:
        if not row['description']:
            result = attempt(fetch, row['url'] + '.md')
            if isinstance(result, Exception):
                errors.append(str(result)[:100])
                continue
            detail = wad_detail(result, row['url'])
            if detail:
                row['description'] = detail[0]['description']
                row['date'] = detail[0].get('date') or row['date']
    return [row for row in candidates if row['description'] and row['date']],errors,'Public listings and one Markdown detail per selected job.'


def freehire(days):
    rows, errors = [], []
    rules = criteria_config.current()
    area = rules['location']
    queries = [(query, region) for query, region in criteria_config.queries_for('freehire', rules)
               if region == 'eu' or region in reach(area, 'visa_free', 'look_in')]
    # Only six are asked, so every query gets its home and Europe form before the single countries.
    queries.sort(key=lambda query: query[1] not in ('eu', area['country']))
    for query, region in queries[:6]:
        params = {'q': query, 'limit': 50, 'semantic_ratio': 0, 'posted_within_days': days,
                  'include_description': 'true', 'description_format': 'text',
                  'regions' if region == 'eu' else 'countries': region}
        try:
            payload = json.loads(fetch('https://freehire.me/api/v1/agent/jobs/search?' + urlencode(params)))
            jobs = payload['data']
            if not isinstance(jobs, list):
                raise ValueError('Freehire search schema changed.')
        except (HTTPError, OSError, ValueError, KeyError) as exc:
            errors.append(f'{query} / {region}: {str(exc)[:150]}')
            if isinstance(exc, HTTPError) and exc.code in (403, 429):
                break
            continue
        for job in jobs:
            if not isinstance(job, dict) or not RELEVANT.search(str(job.get('title') or '')):
                continue
            slug = job.get('public_slug') or ''
            link = job.get('url') or ''
            try:
                parts = urlsplit(link) if isinstance(link,str) else urlsplit('')
                valid_link = parts.scheme in ('http','https') and parts.hostname and not parts.username and not parts.password
            except ValueError:
                valid_link = False
            if not valid_link and isinstance(slug, str) and re.fullmatch(r'[a-z0-9-]+', slug, re.I):
                link = 'https://freehire.me/jobs/' + slug
            location = job.get('location') or ''
            countries = [code for code in (job.get('countries') or []) if isinstance(code, str)]
            remote_countries = countries if job.get('work_mode') == 'remote' and len(countries) > 1 else []
            if len(countries) > 1 and not (
                area['country'] in countries_in(location) or re.search(r'\bworldwide\b', location, re.I)
                or any(region_holds(region, area['country']) for region in regions_in(location))
            ):
                # Broad aggregator facets are not direct evidence of a work location in the home country.
                countries = [code for code in countries if code.upper() != area['country']]
            enrichment = job.get('enrichment') or {}
            rows.append(dict(id=slug, url=link, title=job.get('title'), company=job.get('company'), location=location,
                             countries=countries, remote_countries=remote_countries,
                             description=job.get('description'), date=job.get('posted_at'),
                             work_mode=job.get('work_mode'), skills=job.get('skills'), seniority=enrichment.get('seniority'),
                             employment_type=enrichment.get('employment_type')))
    if not rows and errors:
        raise RuntimeError('; '.join(errors[:2]))
    return rows, errors, 'Public search API with descriptions. Missing outbound links use the canonical Freehire posting.'


def arbeitnow(pages=1):
    # The documented visa_sponsorship filter supplies the sponsorship flag.
    rows = []
    errors = []
    jobs = []
    for page in range(1,pages+1):
        try:
            payload = json.loads(fetch(f'https://www.arbeitnow.com/api/job-board-api?visa_sponsorship=true&page={page}'))
            jobs.extend(payload['data'])
            if not (payload.get('links') or {}).get('next'):
                break
        except (HTTPError, OSError, ValueError, KeyError) as exc:
            if not jobs:
                raise
            errors.append(str(exc)[:150])
            break
    for job in jobs:
        if not RELEVANT.search(str(job.get('title') or '')):
            continue
        date = job.get('created_at')
        location = (job.get('location') or '').strip()
        rows.append(dict(id=job.get('slug'), title=job.get('title'), company=job.get('company_name'),
                         description=job.get('description'), url=job.get('url'), visa_sponsorship=True,
                         location=', '.join(filter(None, (location,'Europe'))),
                         date=datetime.fromtimestamp(date, timezone.utc).isoformat() if type(date) is int else '',
                         work_mode='remote' if job.get('remote') is True else 'unknown'))
    return rows, errors, 'Bounded pages of the public Arbeitnow feed filtered for visa sponsorship.'


def relocate(cache):
    base = 'https://relocate.me'
    list_url = base + '/search?' + urlencode({'query': ' '.join(criteria_config.chosen_role().words[:1])})
    places = reach(criteria_config.current()['location'], 'visa_free', 'look_in')
    countries = either(name.replace(' ', '-') for name, codes in NAMES.items() if codes & places)
    job_url = rf'/(?:{countries})/[^/]+/[^/]+/[^/?]+-\d+$'
    links_found = links(fetch(list_url), base, job_url, 30)
    # An address is in lower case, so "Go" cannot show its capital there.
    candidates = [url for url in links_found if RELEVANT.search(url.rsplit('/',1)[-1].replace('-', ' '), any_case=True)][:4]
    rows, errors = details(candidates, schema_jobs, cache)
    return [row for row in rows if row.get('description') and row.get('date')], errors, 'Relevant results in the places you look in, with one public detail per candidate. Only explicit posting evidence counts as relocation support.'


def collect(source, cache, days=7):
    if source=='Landing.jobs':return landing(cache)
    if source=='WeAreDevelopers':return wad(cache)
    if source=='Arbeitnow':return arbeitnow(2 if days > 7 else 1)
    if source=='Relocate.me':return relocate(cache)
    if source=='Kariyer.net':
        base='https://www.kariyer.net';urls=[];errors=[]
        for query in criteria_config.queries_for('kariyer')[:4]:
            result = attempt(fetch, base+'/is-ilanlari?'+urlencode({'kw':query}))
            if isinstance(result, Exception):
                errors.append(str(result)[:120])
                if isinstance(result, HTTPError) and result.code in (403, 429):
                    break
                continue
            urls.extend(kariyer_candidates(result, base, days)[:2])
        rows,failures=details(list(dict.fromkeys(urls)),kariyer_detail,cache)
        errors.extend(failures)
        if not rows and errors:
            raise RuntimeError('; '.join(errors[:2]))
        return rows,errors,'Queries for your role. One public detail per selected candidate.'
    raise ValueError('Unknown source: '+source)


def recent(rows, days, instant=None):
    instant = instant or datetime.now(timezone.utc)
    cutoff=instant-timedelta(days=days)
    result=[]
    for row in rows:
        date=row.get('date') or row.get('published_at')
        try:
            parsed=datetime.fromisoformat(str(date).replace('Z','+00:00'))
            if parsed.tzinfo is None:parsed=parsed.replace(tzinfo=timezone.utc)
            if parsed<cutoff or parsed>instant+timedelta(minutes=5):continue
        except (ValueError,TypeError):pass
        result.append(row)
    return result

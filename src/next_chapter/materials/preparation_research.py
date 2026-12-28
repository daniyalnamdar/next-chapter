"""Public employer pages and job-specific drafting rules."""
import ipaddress
import re
import socket
from urllib.parse import urlencode, urljoin, urlsplit

from next_chapter.jobs.job_gates import NO_SUPPORT, matches_any, posting_language, spoken
from next_chapter.jobs.job_sources import Page, fetch, text
from next_chapter.jobs.location import COUNTRIES, DATA, PEOPLES, countries_in, country_name, either, folded, members, reach, region_holds, regions_in

HOST = re.compile(r'(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}')
BOARDS = ('linkedin.com', 'indeed.com', 'glassdoor.com', 'greenhouse.io', 'lever.co',
          'ashbyhq.com', 'workdayjobs.com', 'workable.com', 'bamboohr.com', 'smartrecruiters.com',
          'himalayas.app', 'remoteok.com', 'arbeitnow.com', 'relocate.me', 'kariyer.net',
          'freehire.me', 'wearedevelopers.com', 'landing.jobs', 'ziprecruiter.com', 'builtin.com',
          'monster.com', 'wellfound.com', 'workatastartup.com', 'example.com')
COMMON_SUFFIXES = {'co.uk', 'org.uk', 'com.tr', 'com.au', 'co.nz', 'co.in'}
REGION_NAMES = {'eu': 'the EU', 'eea': 'the EEA', 'europe': 'Europe', 'emea': 'EMEA', 'mena': 'the Middle East and North Africa',
                'africa': 'Africa', 'asia': 'Asia', 'apac': 'Asia-Pacific', 'oceania': 'Oceania', 'americas': 'the Americas',
                'north-america': 'North America', 'latam': 'Latin America'}

INPUT_LABELS = {'salary': 'Salary expectations', 'notice': 'Notice period', 'years': 'Numeric years'}
INPUT_QUESTIONS = {
    'salary': 'What salary range and currency should be used in application forms?',
    'notice': 'What notice period or earliest start date should be used?',
    'years': 'What number should be entered when a form requires numeric total years of experience?',
}


def domain(value):
    if not isinstance(value, str) or len(value) > 300:
        return ''
    try:
        url = urlsplit(value.strip() if '://' in value else 'https://' + value.strip())
        host = (url.hostname or '').removesuffix('.')
        if url.scheme != 'https' or url.username or url.password or url.port is not None or not HOST.fullmatch(host):
            return ''
    except ValueError:
        return ''
    return host if not any(host == board or host.endswith('.'+board) for board in BOARDS) else ''


def trusted_domain(job, supplied=''):
    if supplied:
        return domain(supplied)
    metadata = domain(job.get('ats_company_website', ''))
    if metadata:
        return metadata
    # The job URL itself must carry the employer's identity. Do not synthesize
    # a domain or inspect the description for one.
    employer = re.sub(r'[\W_]+', '', job['company'].casefold())
    if len(employer) < 3:
        return ''
    for url in (job.get('url'), *job.get('source_urls', {}).values()):
        host = domain(url)
        labels = host.split('.')
        suffix = 3 if '.'.join(labels[-2:]) in COMMON_SUFFIXES else 2
        if len(labels) >= suffix and re.sub(r'-', '', labels[-suffix]) == employer:
            return host
    return ''


def public_dns(host):
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(addr[4][0]).is_global for addr in addresses):
        raise ValueError('The company domain must resolve to public addresses.')


def visible(html):
    return text(re.sub(r'<(script|style|template)\b[^>]*>.*?</\1\s*>|<!--.*?-->', '', html, flags=re.I | re.S))


def research_pages(host):
    public_dns(host)
    root = 'https://' + host + '/'
    pages, missing, documents = {}, [], {}

    def read(url):
        try:
            html = fetch(url)
        except (OSError, ValueError):
            missing.append(url)
            return
        documents[url] = html
        if content := visible(html):
            pages[url] = content[:26000]

    read(root)
    paths = {}
    for _, attrs in Page(documents.get(root, '')).tags:
        href = urljoin(root, attrs.get('href') or '')
        url = urlsplit(href)
        if url.scheme != 'https' or url.netloc != host:
            continue
        page = re.fullmatch(r'/(about(?:-us)?|company|careers?|jobs)/?', url.path, re.I)
        if page:
            paths.setdefault('careers' if re.match(r'careers?|jobs', page[1], re.I) else 'about', href)
    about, careers = (paths.get(name, root+name) for name in ('about', 'careers'))
    for url in dict.fromkeys((about, careers)):
        read(url)
    for tag, attrs in Page(documents.get(careers, '')).tags:
        if tag != 'a':
            continue
        url = urljoin(careers, attrs.get('href') or '')
        parts = urlsplit(url)
        if (parts.scheme == 'https' and parts.netloc == host and url not in documents
                and re.search(r'(?:visa|relocat|blue[-_ ]card|immigrat)', parts.path, re.I)):
            read(url)
            break
    return pages, missing


def verify_reference(item, pages):
    url, quote = item.get('url', ''), item.get('quote', '').strip()
    return bool(len(quote.split()) >= 4 and quote in pages.get(url, ''))


def verify_support(item, pages):
    if not verify_reference(item, pages) or not re.search(r'/(?:career|jobs?|visa|relocat|immigrat|blue[-_]card)',
                                                            urlsplit(item['url']).path, re.I):
        return False
    quote = item['quote'].strip()
    source = pages[item['url']]
    start = source.index(quote)
    # Read the whole containing sentence so a selective substring cannot omit
    # a qualification or negation immediately before/after the quote.
    sentence = re.split(r'(?<=[.!?])\s+', source[:start])[-1] + quote + re.split(r'(?<=[.!?])\s+', source[start+len(quote):], maxsplit=1)[0]
    positive = re.search(
        r'\b(?:we|the company)\s+(?:(?:can|will)\s+)?(?:offer|provide|support|sponsor|assist|help)\b.{0,65}'
        r'\b(?:(?:work )?visas?|work permits?|blue card)\b|'
        r'\b(?:visa (?:sponsorship|support)|work permit support)\s+(?:is\s+)?(?:available|offered|provided)\b',
        quote, re.I)
    return bool(positive and not matches_any(NO_SUPPORT, sentence.casefold())
                and not re.search(r"\b(?:no|not|never|cannot|can't|unable|only|case.by.case)\b", sentence, re.I))


def letter_language(description, area):
    """The language of a posting that the user speaks, or '' for a letter in English."""
    language = posting_language(folded(description))
    return language if language != 'english' and language in spoken(area['languages']) else ''


def country_places(codes):
    return {country_name(code): {code} for code in codes if code in COUNTRIES}


def region_places(text):
    # A country that is only partly in a region doesn't count: a posting for Europe may not mean it.
    return {REGION_NAMES[region]: {code for code in members(region) if region_holds(region, code)} for region in regions_in(text)}


def job_places(job):
    """The places of a job, by name, each with its countries. A region counts only when no country is named."""
    return country_places(job.get('countries') or []) or region_places(job.get('location', ''))


# "An EU citizen" or "a US passport" tells who somebody is, not where the work is.
PERSON = re.compile(r'[\w./-]+(?: union| states| kingdom)? (?:citizen|national|passport|resident)\w*'
                    r'(?: of (?:the |an? )?[\w.]+(?: union| states| kingdom)?)?', re.I)
# "German visa sponsorship" and "our German office" name Germany, "fluent German" does not.
ADJECTIVE = re.compile(rf'(?<!\w)({either(PEOPLES)})(?= (?:(?!and |or )[\w-]+ ){{0,2}}'
                       r'(?:visa|permit|sponsor|authori[sz]|(?:office|team|role|position|job|company)\b))')


def asked_places(question):
    question = PERSON.sub(' ', question)
    adjectives = (PEOPLES[word] for word in ADJECTIVE.findall(folded(question)))
    return country_places(countries_in(question).union(*adjectives)) | region_places(question)


def same_answer(places, area):
    """The places in groups that share an answer: no visa needed, needed in a part, needed everywhere."""
    free, groups = reach(area, 'visa_free'), {}
    for name, codes in places.items():
        groups.setdefault((codes <= free, bool(codes & free)), {})[name] = codes
    return [groups[key] for key in sorted(groups, reverse=True)]


def either_of(names):
    *others, last = sorted(names)
    return f"{', '.join(others)} or {last}" if others else last


def visa_free_places(area):
    groups = DATA['groups']
    return ', '.join(dict.fromkeys(groups[entry]['name'] if entry in groups else country_name(entry)
                                   for entry in (area['country'], *area['visa_free'])))


def needs_visa(places, area):
    return bool(places) and not set().union(*places.values()) & reach(area, 'visa_free')


def visa_free_among(places, area):
    """The named places where the user needs no visa anywhere, as words, or ''."""
    names = [name for name, codes in places.items() if codes <= reach(area, 'visa_free')]
    return either_of(names) if names else ''


def open_from_home(job):
    return job.get('work_mode') == 'remote' and job.get('eligibility_tag') == 'remote'


def needs_letter(job, area):
    description = job.get('description', '')
    if needs_visa(job_places(job), area):
        return True
    clauses = re.split(r'[\n.!?]', description)
    return any(re.search(r'cover letter|motivation letter|ön yazı|niyet mektubu', clause, re.I)
               and re.search(r'include|attach|submit|required|send|provide|upload|with (?:a|your)|mandatory|yükle|ekle|gönder|zorunlu|paylaş', clause, re.I)
               and not re.search(r"optional|no (?:cover|motivation) letter|not required|don.t|not (?:include|attach|submit)|zorunlu değil", clause, re.I)
               for clause in clauses)


def words(value):
    return re.findall(r"[^\W_]+(?:[’'][^\W_]+)?", value.casefold())


def echoes(draft, description):
    sequence = words(description)
    phrases = {tuple(sequence[i:i+6]) for i in range(len(sequence)-5)}
    sequence = words(draft)
    return list(dict.fromkeys(' '.join(sequence[i:i+6]) for i in range(len(sequence)-5)
                              if tuple(sequence[i:i+6]) in phrases))[:12]


def right_to_work(places, area):
    """The fact for places that share it. No answer starts with Yes or No, because a form can ask either way round."""
    if needs_visa(places, area):
        return f'I do not have current work authorization in {either_of(places)}.'
    if free := visa_free_among(places, area):
        return f'I may work in {free} without a visa.'
    return f'I may work without a visa in: {visa_free_places(area)}.'


def sponsorship_need(places, area, remote, settled=True):
    """The fact for places that share it. Only when they are all the places of the role is it settled that no sponsorship is needed."""
    home = country_name(area['country'])
    if needs_visa(places, area):
        if remote:
            return (f"I can work remotely from {home} if this role permits it. If relocation to {either_of(places)} is required, "
                    "I'd need an employer-sponsored work visa.")
        return f"I'd need an employer-sponsored work visa for {either_of(places)}; I'm ready to relocate."
    if free := visa_free_among(places, area):
        remotely = f'I can work remotely from {home}, and ' if remote else ''
        return f"{remotely}I may work in {free} without a visa{', so I need no sponsorship' if settled else ''}."
    return f'That depends on the country of the role. I may work without a visa in: {visa_free_places(area)}.'


def form_answers(job, area, inputs):
    home, places = country_name(area['country']), job_places(job)
    sponsorship = (f'No sponsorship is needed to work remotely from {home}.' if open_from_home(job)
                   else sponsorship_need(places, area, job.get('work_mode') == 'remote'))
    answer = {'Sponsorship': sponsorship}
    if places and places.keys() != {home}:
        answer['Right to work in ' + either_of(places)] = right_to_work(places, area)
    answer['Relocation'] = f'I would work remotely from {home}.' if open_from_home(job) else 'I am ready to relocate if required.'
    answer['Right to work in ' + home] = 'Yes.'
    for key, label in INPUT_LABELS.items():
        if inputs.get(key):
            answer[label] = inputs[key]
    return answer


def outreach_title(value):
    title = re.sub(r'\([^()]*(?:\([^()]*\)[^()]*)*\)', ' ', value)
    title = re.split(r'[–—]|\s+-\s*|-\s+', title, maxsplit=1)[0]
    title = re.sub(r'\b(?:senior|junior|sr|jr|staff|principal|lead|mid[- ]level|entry[- ]level)\b\.?', ' ', title, flags=re.I)
    return ' '.join(title.split())


def outreach_draft_title(value):
    title = re.sub(r'\(\s*(?:m\s*/\s*f|m\s*/\s*w|f\s*/\s*m)\s*/\s*[dnx]\s*/?\s*\)', ' ', value, flags=re.I)
    return ' '.join(title.split()).strip(' -–—')


def outreach_links(job):
    base = 'https://www.linkedin.com/search/results/people/?'
    terms = [('Recruiters', '(recruiter OR "talent acquisition")'), ('People in this role', outreach_title(job['title']))]
    return {label:base+urlencode({'keywords':f"{job['company']} {term}".strip()}) for label,term in terms}

"""Posting evidence for location eligibility, language and experience."""
import re
from functools import lru_cache
from types import SimpleNamespace

from next_chapter.jobs.criteria import whole_word
from next_chapter.jobs.location import (COUNTRIES, NAMES, PERSONS, PLACES, REGIONS, country_name, either, folded, members, names, one_word, people_word, reach,
                                        region_holds, spelled_out)


GATES_VERSION = 4
NEGATION = (r"(?:cannot|(?:can|won|don|doesn|isn|aren|didn|couldn|wouldn|shouldn|haven|hasn)['’´]?t|(?:is|are|was|were|will|can|may|do|does|did|must|should|"
            r"shall|would|could|have|has|need)\s+(?:\w+ly\s+)?not|not|never|no longer|unable)")
REFUSED = (NEGATION + r"(?:\s+(?:currently|presently|yet|now|be|been|being|able|set up|in a position|equipped|allowed|permitted|licensed|registered|legally|"
           r"actively|directly|going|looking|planning|willing|ready|at this time|at the moment|at present|unfortunately|also|even|to))*\s+")
DENIES_SUPPORT = r"(?:not able to|unable to|cannot|can['’´]t|(?:will|do|does) not|(?:won|don|doesn)['’´]t)"
SPONSORING = r"(?:sponsor(?:s|ed|ing|ship)?|(?:visas?|work[- ]permits?)(?:\s+(?:or|and)\s+relocation)?\s+(?:sponsor\w*|support|assistance|help))\b"
SPONSOR_WORDS = ('take on|taking on|undertake|facilitate|accommodate|offer|offering|provide|providing|give|support|supporting|arrange|help|assist|come|include|includes|cover|handle|have|any|an?|the|new|with|for|of|to|by|'
                 'your|our|this|these|role|roles|position|positions|job|jobs|time|employment|employer|work|visas?|permits?|transfers?|relocation|package|eligible|'
                 'possibility|option|way|means|capacity|position|licen[cs]ed|registered|currently|unfortunately|either|or|and|nor|h-?1b|something|us')
NO_SUPPORT = (
    # "We do not currently offer visa sponsorship", "in no position to sponsor", "neither relocation nor visa support".
    rf"\b(?:{REFUSED}|(?:no|neither|nor|without|ineligible)\s+)(?:(?:{SPONSOR_WORDS})[\s/]+){{0,7}}?(?:{SPONSORING}|visas\b|visa applications?\b)",
    # "Visa sponsorship for this role is not available", "Sponsorship: no".
    rf"\b{SPONSORING}(?:\s+(?:{SPONSOR_WORDS}))*(?:\s*[:–—-]\s*(?:no|not|none|unavailable)\b|\s+(?:is\s+|are\s+)?(?:unavailable|excluded|{NEGATION})"
    r"(?!\s+(?:be\s+)?(?:an?\s+(?:problem|issue|obstacle)|only|just|limited|restricted|required|needed|necessary|need|require)))",
    # "Candidates who need sponsorship cannot be considered" and the same the other way round.
    rf"\b(?:need|requir)\w*\s+(?:\w+\s+){{0,3}}?sponsorship\b[^,;:]{{0,120}}?\s{REFUSED}(?:considered|accepted|eligible|hired|processed)\b",
    rf"\b{REFUSED}(?:consider|accept|hir)\w*\s[^,;:]{{0,120}}?\b(?:need|requir)\w*\s+(?:\w+\s+){{0,3}}?sponsorship\b",
    r"\b(?:vize sponsorluğu|çalışma izni desteği)\s+(?:yok|sağlanmaz|sunulmaz)\b",
)
VISA_SUPPORT = (
    r"\b(?:visa (?:sponsorship|support|assistance)|work[- ]permit (?:sponsorship|support|assistance)|(?:eu )?blue card|"
    r"vize sponsorluğu|çalışma izni desteği|(?:ab )?mavi kart)\b(?! (?:details|information)\b)",
    r"\b(?:sponsor(?:s|ed|ing)?|(?:we|the employer) (?:can |will )?(?:offer|provide|assist with|help with))"
    r" (?:your |a )?(?:work visas?|work permits?)\b",
    r"\bsponsor(?:s|ed|ing)? (?:your |a |the |all )?(?:employment )?visas?\b",
)
RELOCATION_SUPPORT = (
    r"\b(?:relocation (?:package|support|assistance|available|provided|offered)|taşınma desteği)\b",
    r"\b(?:we|the employer) (?:can |will )?support (?:your )?relocation\b",
)
NO_RELOCATION = (
    r"\bno relocation\b|\brelocation(?: (?:package|assistance|support))?\s+(?:is\s+)?"
    r"(?:not (?:available|provided|offered|supported)|unavailable|excluded)\b"
    rf"|\b{DENIES_SUPPORT}\s+(?:offer|provide)\s+(?:any\s+)?relocation\b"
    r"|\btaşınma desteği\s+(?:yok|sağlanmaz|sunulmaz)\b"
)
APPLICANT_SPONSORSHIP = (r'\b(?:need|needs|require|requires|requiring)\s+(?:(?:a|any|employer|new)\s+)?visa (?:sponsorship|support)\b'
                         r'|\bvisa (?:sponsorship|support) (?:is )?not (?:needed|required|necessary)\b')
EU_RIGHTS = (
    r"\b(?:must|required to|need to) (?:already )?(?:have|hold|possess) (?:(?:an?|the|valid|existing|full) )*"
    r"(?:right to work|work (?:permit|authori[sz]ation)|eu(?:/eea)? citizenship|eea citizenship)\b",
    r"\b(?:must|required to|need to) (?:already )?be (?:legally )?(?:eligible|authori[sz]ed) to work\b",
    r"\b(?:must|required to|need to) be (?:an? )?(?:eu|eea|eu/eea) citizen\b",
    r"\b(?:(?:eu|eea|eu/eea) (?:passport|citizenship|citizens?)|(?:valid |existing )?(?:right to work|work (?:permit|authori[sz]ation)|(?:eu )?blue card))"
    r"(?: in [\w ]{2,40}?)?\s+(?:is |are )?(?:required|mandatory|only)\b",
    r"\b(?:ab vatandaşlığı|çalışma izni)\s+(?:zorunlu|gereklidir)\b",
)
WORLDWIDE = r'world[- ]?wide|anywhere|globally'
NARROWED_SCOPE = re.compile(
    r'\b(?:world[- ]?wide|anywhere|globally)(?:\s+(?!(?:in|within|across)\b)[\w-]+){0,3}'
    r'\s+(?:in|within|across)\s+(?:the\s+)?', re.I,
)
REQUIRED_RESIDENCE = (
    r"\b(?:must|required to|need to) (?:already |currently )?(?:live|reside|be (?:based|located|resident)) in\b",
    r"\b(?:must (?:already |currently )?(?:live|reside|be (?:based|located)) locally|local candidates only)\b",
    r"\b(?:resident|based|living) in\b.{1,80}\b(?:required|mandatory|only)\b",
    r"\b(?:ikamet (?:etmek|ediyor olmak) (?:zorunlu|gereklidir)|ab ülkelerinde ikamet)\b",
)
SENTENCES = re.compile(r'[\n;]+|(?<=[.!?])\s+')
LONGEST_SENTENCE = 1000
REMOTE = r'\b(?:remote|uzaktan)\b'
COUNTRY_WORDS = {one_word(name) for name in NAMES}
# What a refusal does to somebody. "before" shuts out the places before it ("Portugal is not eligible"), the others the places after it.
REFUSAL = re.compile(
    r"\b(?:(?P<listed>(?:restricted|excluded|unsupported|ineligible|prohibited|banned|blocked|sanctioned|non[- ]?eligible)\s+"
    r"(?:countries|locations|regions|places|nationalities|jurisdictions|territories)(?:\s+(?:are|include))?)"
    rf"|(?P<hiring>{REFUSED}(?:hir(?:e|ing)|employ(?:ing)?|recruit(?:ing)?|onboard(?:ing)?|engag(?:e|ing))"
    r"|(?:paus(?:ed|ing)|stopp(?:ed|ing)|suspend(?:ed|ing)|halt(?:ed|ing)|ceased|fro(?:zen|ze)|discontinued)\s+(?:all\s+)?(?:hiring|recruiting|recruitment|applications))"
    rf"|(?P<before>{REFUSED}(?:eligible|accepted|considered|supported|included|available|possible|allowed|permitted|hired|employed|recruited|processed|"
    r"reviewed|welcome|offered|selected|open|apply|qualify)"
    r"|(?:excluded|excepted|ineligible|unavailable|unsupported|rejected|ignored|declined|disqualified|"
    r"disregarded|discarded|barred|banned|prohibited|forbidden|off[- ]limits|out of scope|paused|suspended|on hold|frozen|halted|impossible))"
    r"|(?P<exception>exclud(?:e|es|ing)|except(?:ing)?|(?:with\s+)?the exclusion of|bar(?!\s+(?:in|at|with|and|for|to|is|of)\b)|with the exception of|exceptions?(?:\s+(?:is|are))?|apart from|aside from|other than|save for|but not"
    r"|minus|barring|(?<=where )but|(?<=worldwide )but|(?<=world )but|(?<=country )but|(?<=countries )but)"
    rf"|(?P<opening>{REFUSED}(?:accept(?:ing)?|consider(?:ing)?|offer(?:ing)?|tak(?:e|ing)(?:\s+on)?|process(?:ing)?|review(?:ing)?|(?:look|search)(?:ing)?\s+for|"
    r"seek(?:ing)?|(?:work|proceed|continue)(?:ing)?\s+with|support(?:ing)?|welcom(?:e|ing)|interview(?:ing)?|allow(?:ing)?|permit(?:ting)?|fill(?:ing)?)|closed\s+(?:to|for))"
    rf"|(?P<working>{REFUSED}(?:work(?:ing)?|be\s+(?:done|performed)))"
    r"|(?P<none>no|not|nor|never)|(?P<outside>outside(?:\s+of)?)|(?P<non>non)"
    r"|none|nobody|neither|cannot|unable|instead of|unfortunately|sadly|sorry|regret|sanction\w*|embargo\w*|restricted(?!\s+to)|restrictions?|refus\w+|reject\w*"
    r"|declin\w+|omit\w*|skip\w*|leav\w+ out|left out|ruled? out|rules out|ban|bans|paus\w+|suspen\w+|stopped|freeze|difficult)\b|n['’´]t\b")
VISAS = r'(?:visas?|sponsor\w*|work\s+permits?|relocat\w+)'
# Refusals that shut nobody out, and what a posting refuses to people who need a visa. The sponsorship rules read the latter.
NOT_REFUSED = re.compile(
    rf"(?:\b{NEGATION}|\bno|\bwithout)(?:\s+\w+){{0,2}}\s+exclud\w+|\bno\s+(?:matter|problem|worries|exceptions?|others?|other\s+\w+|c2c|corp\S*|agenc\w+|recruiters)\b"
    rf"|\bno\s+need(?!\s+to\s+apply)\b|\bno\s+(?:(?!(?:{PERSONS})\b)\w+\s+){{1,3}}?(?:needed|required|necessary)\b|\bnot\s+a\s+problem\b|\b{NEGATION}\s+(?:only|just|limited|restricted|elsewhere|hesitate|worry|mind|care|(?:need|have|required)\s+to(?!\s+apply))\b"
    rf"|\b{NEGATION}\s+(?:need|require)(?:\s+\w+){{0,3}}?\s+{VISAS}|\b(?:need|require)s?\s+no\s+{VISAS}")
NO_VISA = re.compile(
    rf"\b(?:{REFUSED}|no\s+)(?:(?:offer|provide|give|support|arrange|help|assist|any|an?|the|new|with|for|of|your|employment|eligible|or|and|in)\s+){{0,6}}?{VISAS}"
    rf"(?:\s+(?:{VISAS}|support|assistance|transfers?|packages?|or|and)\b)*"
    rf"|\b{VISAS}(?:\s+(?!{PERSONS})\w+){{0,6}}?\s+(?:is\s+|are\s+)?(?:{REFUSED}(?:available|offered|provided|possible|supported|included)|unavailable|excluded)\b")
# A right to work in a place, however a posting calls it.
RIGHT = (r"(?:(?:rights?|eligib(?:le|ility)|permission|permitted|authori[sz]ed|authori[sz]ation|entitled|entitlement|allowed|legally\s+able|visas?)\s+(?:to|for)\s+"
         r"(?:\w+\s+){0,4}?(?:work|working|employment)|(?:work(?:ing)?|employment)[\s-]+(?:rights?|permits?|permission|authori[sz]ation|eligibility|visas?)"
         r"|citizenship|green\s+cards?|passports?(?!\s+holders?))")
DEMANDS = re.compile(r"\b(?:must|required?|requires|only|need|needs|mandatory|necessary|have to|has to|should|proof)\b")
PART = re.compile(r'[,:()\[\]–—?]|\s-\s|\b(?:but|while)\b')
ABROAD = re.compile(r'\b(?:there|(?:these|those|this|that)\s+(?:countr(?:y|ies)|locations?|regions?))\b')
# An exclusion counts as clear only when these words, and places, are all that stands around it.
HIRING = {*'hire hiring recruit recruiting recruitment'.split()}
PEOPLE = {*('candidate candidates applicant applicants application applications resident residents citizens nationals people persons individuals folks anyone '
            'anybody everyone everybody those contractors freelancers employees workers professionals developers engineers talent holders profiles resumes cvs').split()}
ABOUT_WORK = {*HIRING, *PEOPLE, *('remote remotely role roles position positions job jobs vacancy vacancies opportunity opportunities opening openings open apply applying '
                                  'employment').split()}
JOINING = {*('a an the and or of from in to for with by at following other countries country regions region locations location nationality citizenship passport '
             'holders holding based located living residing resident within inside live lives reside who is are be re currently any all every if you your we us our it '
             'this these that also please note unfortunately sadly sorry company team employer fully 100 across world wide worldwide anywhere everywhere '
             'globally global currently automatically get been eligible available accept accepting welcome consider can will do only must work working looking time').split()}
QUALIFIES = {*'who if unless without until though although however but only where when as'.split()}
GOES_ON = {*'at due because yet now right since so sorry either legal anymore'.split()}
HEDGES = {*'if when where whether why until did could was were no not never although though'.split()}
OTHER_TOPICS = {*('insurance health healthcare medical dental benefit benefits perks bonus bonuses salary salaries pay paid pension holiday '
                  'holidays vacation leave calendar equity stock options budget allowance stipend equipment laptop laptops travel vat customers clients data '
                  'office offices').split()}
# Help with a visa, a permit or a move, and who gives it.
MOVE_TOPIC = re.compile(
    r'\b(?:relocat\w*(?!\s+(?:our|its|the)\b)|relo|mov(?:e|ing)\s+(?:you|costs?|expenses|here)|you\s+(?:would\s+)?(?:(?:need\s+|have\s+)?to\s+)?move(?!\s+(?:our|its|the|it|fast|\w+ly)\b)|(?:bring|get|fly)(?:s|ing)?\s+you\s+(?:here|over|to)|bring(?:s|ing)?\s+you|'
    r'(?:your|with\s+(?:the|your))\s+mov(?:e|ing)|the\s+move(?!\s+to)|mov(?:e|es|ed|ing)\s+(?:(?:to|from)\s+)?(?:(?:the|another|a\s+new)\s+)?(?:country|abroad|' + either((*PLACES, *REGIONS)) + r')|'
    r'(?:from|come|coming)\s+(?:abroad|overseas)|your\s+flights?|months?\s+(?:of\s+)?rent|(?:temporary|company)\s+(?:housing|flats?|apartments?|accommodation)|mobility\s+(?:team|package|support)|global\s+mobility|'
    r'international\s+(?:candidates|applicants|hires|talent|joiners)|taşınma)\b')
HELP = re.compile(r'\b(?:sponsor\w*|support(?:s|ed|ing)?|help(?:s|ed|ing)?|assist\w*|cover(?:s|ed|ing)?|pa(?:y|ys|id|ying)|provid\w*|offer\w*|arrang\w*|handl\w*|organi[sz]\w*|'
                  r'reimburs\w*|refund\w*|fund(?:s|ed|ing)?|available|possible|included|package|budget|bonus|allowance|tak\w+\s+care|on\s+us|desteği|sponsorluğu)\b')
EMPLOYER_HELPS = re.compile(
    r"\b(?:we|our(?:\s+\w+){1,3}?|us|(?:the|your|this)\s+(?:future\s+)?(?:company|employer|team)|hr|company|employer|lawyers?|i|they)(?:['’´]\w+)?\s+(?:[\w'’´]+\s+){0,6}?"
    r'(?:sponsor\w*|support(?:s|ing)?|help(?:s|ing)?|assist(?:s|ing)?|cover(?:s|ing)?|pay(?:s|ing)?|provid(?:e|es|ing)|(?<!an )(?<!the )(?<!job )(?<!your )offer(?:s|ing)?|arrang(?:e|es|ing)|handl(?:e|es|ing)|'
    r'organi[sz](?:e|es|ing)|obtain(?:s|ing)?|secur(?:e|es|ing)|get(?:s|ting)?|facilitat(?:e|es|ing)|reimburs(?:e|es|ing)|fund(?:s|ing)?|guid(?:e|es|ing)|process(?:es|ing)?|'
    r'sort(?:s|ing)?|apply|applies|fil(?:e|es|ing)|do(?:es)?(?=\s+(?:it|that|this|the|all|everything)\b)|tak(?:e|es|ing)\s+(?:full\s+)?care|tak(?:e|es|ing)\s+over|look(?:s|ing)?\s+after|deal(?:s|ing)?\s+with|mov(?:e|ing)|relocat(?:e|es|ing))\b')
EMPLOYER_ASKS = re.compile(r'\b(?:require|requires|need|needs|ask|asks|expect|expects|want|request|verify|sure)\b')
IS_HANDLED = re.compile(r'\b\w+\s+(?:is|are|will\s+be|can\s+be|gets?)\s+(?:\w+ly\s+)?(?:arranged|sponsored|covered|paid|handled|provided|offered|'
                        r'organi[sz]ed|supported|processed|reimbursed|included|taken\s+care|on\s+us|something\s+we)\b')
IT = re.compile(r'\b(?:it|this|that|which|these|they|them|everything|one|process|paperwork|application)\b')
NEEDS_OBJECT = re.compile(r'\b(?:offer|provid|cover|pay|get|process)\w*$')
# What may follow the help when an earlier part has named the visa or the permit.
ONLY_IT = re.compile(r"(?:\W|\b(?:it|one|this|that|them|these|which|you|your|with|for|to|of|get|getting|obtain|obtaining|secure|receive|apply|applying|arrange|the|all|everything|whole|full|"
                     r'entire|process|paperwork|application|formalities|bureaucracy|costs?|fees?|steps?|step|by|through|along|way|as|well|too|here|gladly|happily|both|and|there|'
                     r"out|up|on|behalf|quickly|before|start|starting|date|day|need|needed|if|necessary|after|signing|join|joining|new|hires?|candidates?|successful|free|charge)\b)*")
# "We provide you with a visa" says the same as "we provide a visa". Without a verb of help directly before "you", "you with a visa" is a demand. MOVE_TOPIC needs "with the move".
GIVES_YOU = re.compile(r'\b((?:provid|offer|support|help|assist)\w*\s+you)\s+with\b(?!\s+the\s+mov)')
# What a sentence asks the applicant to have or to arrange.
DEMAND = re.compile(
    r"\b(?:(?<!\bwe )(?:must(?!\s+not\b)|have\s+to|has\s+to|need\s+to)|needs?(?!\s+to)|needed(?!\s+(?:an?|the|their)\b)|required?|requires|requiring|mandatory|necessary|responsib\w+|valid|existing|proof|evidence|copy|verif\w+|"
    r'hold(?:s|ing)?|holders?|possess\w*|subject\s+to|preferred|yourself|(?:your|their)\s+own|we\s+(?:expect|ask)|(?:expected|asked)\s+to|should\s+(?:\w+\s+)?(?:have|be|bring|obtain|arrange))\b'
    rf'|\b(?:{PERSONS}|those|anyone|someone|who|that|to|you|already)\s+(?:(?:already|currently)\s+)?(?:with|have|has|having)\s+(?:(?!no\b)\w+\s+){{0,3}}?(?:visas?|permits?|cards?)\b'
    r'|\b(?:willing\w*|ready|prepared|able|open)\s+to\s+(?:relocate|relocation|move)\b(?!\s+(?:you|candidates|people)\b)')
# "If required", "for those who need it" and "with or without" say when help applies, and "not required" asks for nothing.
WHEN_NEEDED = re.compile(
    r'\b(?:if|when|where|whenever|wherever|as|should|in\s+case|once)\s+(?:(?:it|one|this|that|these|they|an?|the|any|your?|visas?|work|permits?|sponsorship|relocation|support|help|is|are|be|still)\s+){0,6}?'
    r'(?:required?|requires|needed|needs?|necessary)\b|\b(?:who|that)\s+(?:\w+\s+){0,2}?(?:needs?|requires?|have\s+to|has\s+to)\b|\b(?:needing|requiring)\b|\byou\s+(?:(?:may|might)\s+(?:need|require)\b|(?:will\s+)?(?:need|require)$)|\bwhether\s+(?:\w+\s+){0,4}?(?:has|have|holds?|needs?|requires?)\b|\bwith\s+or\s+without\b')
NOT_ASKED = re.compile(rf'\bno\s+((?:(?!sponsor|support)\w+\s+){{1,4}}?)(?:needed|required|necessary|mandatory)\b|\b{NEGATION}\s+(?:needed|required|necessary|mandatory|a\s+must)\b|\bor\s+not\b')
CONDITION = re.compile(rf'\W*(?:(?:and|but|so|or|even)\s+)?(?:if|when|should|unless|in\s+case|(?:for\s+)?(?:{PERSONS}|those|anyone)\s+(?:who|that)\s+(?:\w+\s+){{0,2}}?(?:needs?|requires?))\b')
ONLY_THOSE = re.compile(rf'\bonly\b(?=.*\b(?:{PERSONS}|those|with|if|when)\b)|\bonly\W*$')
# The words that open a list of demands, and those of a part that is more than an entry in a list.
OPENS_LIST = re.compile(r'\b(?:(?<!\bwe )(?:must(?!\s+not\b)|needs?|have\s+to|has\s+to)|requirements?|proof)\b|^(?:required|mandatory|necessary)$')
SAYS = re.compile(r'\b(?:we|our|us|you|your|is|are|will|can|do|does|has|have|gets?|yes|provided|included|available|offered|covered|possible|paid|free|only)\b')
# "Sponsor" alone may be about a meetup.
VISA_HELP = re.compile(
    r'\b(?:visas?(?!\W+status)|permits?|(?:blue|red|residence|employee)\s+cards?|immigration(?!\s+status)|sponsorship(?!\s+of)|licen[cs]ed\s+sponsors?|sponsor\s+licen[cs]e|'
    rf'sponsor(?:s|ed|ing)?(?:\s+(?:you|them|it|(?:[\w-]+\s+){{0,3}}?(?:{PERSONS}))\b|(?=\W*$))|vize\w*|mavi\s+kart|çalışma\s+izni)(?!\w)')
VISA_TOPIC = re.compile(VISA_HELP.pattern + r'|\b(?:(?:work|residence)[\s-]+authori[sz]ation|green\s+cards?|(?:rights?|permission|eligib\w+|authori[sz]\w+|entitled)\s+to\s+(?:\w+\s+){0,3}?work)\b')
NAMED = re.compile(r'\b(?:visas?|permits?|cards?|relocat\w+|vize\w*|mavi\s+kart|çalışma\s+izni)\b')
REFUSES_IT = re.compile(r'\W*(?:(?:unfortunately|sadly|sorry)\W+)*(?:no|not)\b(?!\s+problem)')
ASKS_YOU = re.compile(r'\W*(?:do|are|have|is|can|will|would)\s+(?:you|your)\b')
CARD_PAYMENTS = re.compile(r'\b(?:mastercard|amex|american\s+express|paypal|payments?)\b')
RELATIVE = re.compile(r'\b(?:who|that|if|when|whose|unless|because|where)\b')
DENIES = rf"\b{NEGATION}\b|\b(?:no|neither|nor|none|unavailable|excluded|ineligible|refus\w*|declin\w*|reject\w*|instead)\b"
HELPS_WITH = re.compile(r'(?:help|support|assist|guid|deal|look|tak|sort)\w*(?:\s+\w+)?$')
HARMLESS = re.compile(r'\b(?:at\s+)?no\s+(?:extra\s+|additional\s+)?(?:costs?|charge|limit|fees?|time|hassle|stress)\b|\bwithout\s+(?:any\s+)?(?:delay|costs?|charge|hassle|stress|fees?)\b')
OFFER_PART = re.compile(PART.pattern + r'|\b(?:and|so|or|because|however|as|since|then|yet)\b(?=\s+(?:we|you|our|the|it|this|they|do|does|will|can|cannot|have|has|never|not|no|there|also|those)\b)'
                        r'|\band\b(?=\s+(?:offer|provide|support|help|pay|cover|sponsor|relocate|arrange|move|bring)\b)')
# A refusal denies help, a permit or the job itself. "The visa will not be a problem" denies nothing.
REFUSES = re.compile(
    rf"\b{NEGATION}\s+(?:(?!wait\b)[\w-]+\s+){{0,6}}?(?:{HELP.pattern}|relocat\w*|hir\w+|employ\w*|consider\w*|accept\w*|process\w*|proceed|come|eligible|qualif\w+|entitled|something|part|"
    r"an\s+option|get\s+you|obtain|welcome|apply|do\s+(?:that|this|it))\b"
    rf"|\b(?:no|neither|nor|without(?!.*\bwelcome\b))\s+(?:[\w-]+\s+){{0,2}}?(?:{VISA_HELP.pattern}|{MOVE_TOPIC.pattern}|support|assistance|help)"
    r"|\b(?:unavailable|excluded|ineligible|refus\w*|declin\w*|reject\w*)\b|\b(?:no|not|none)\W*$")
# An offer for other people, or for some of them, is no promise.
VAGUE = re.compile(r'\b(?:some|certain|select|selected|other|others|may|might|could|possibly|possible|case|exceptional\w*|depend\w*|senior|only|future|later|eventually|usually|sometimes|normally|'
                   r'interns?|internship\w*|students?|graduates|family|spouses?|partners?|users?|clients?|customers?|travell?ers|companies|software|holders)\b')
# "We can only hire in Spain" and "applicants outside Spain": what a sentence may keep hiring to.
KEEPS_HIRING = re.compile(
    rf"(?P<outside>\boutside(?:\s+of)?\b|(?:\bnot|n['’´]t)\s+(?:\w+ly\s+|already\s+)?(?:based|located|living|residing|resident)\s+(?:in|within)\b)"
    rf'|\b(?<!the )(?<!our )(?:only|exclusively|solely)\s+(?:be\s+)?(?:able\s+to\s+|(?:allow|permit|let|enable)s?\s+us\s+(?:to\s+)?|\w+ly\s+|looking\s+(?:for|to)\s+|for\s+|to\s+)*'
    rf'(?:hir\w+|employ\w*|recruit\w*|engag\w+|onboard\w*|consider\w*|accept\w*|open|available|apply|work(?:ing|ed)?|{PERSONS})\b'
    rf'|\b(?:hir\w+|employ\w*|recruit\w*|open|available|{PERSONS}|work(?:ing)?)\s+(?:only|exclusively|solely)\b'
    r'|\b(?:limited|restricted|confined)\s+to\b'
    r'|(?P<people>\b(?<!the )(?<!our )only\b)(?=(?:\s+\w+){1,5}?\s+(?:residents|candidates|applicants)\b)')
# The employer who sits outside a country says nothing about the applicants, and neither does "no better place".
WE_ARE = re.compile(r'\b(?:we|it|company|teams?|offices?|founders?|headquarters)(?:\W*(?:are|is|re|s|sit))?(?:\s+(?:based|located))?\s*$')
KEEPS_OUT = re.compile(
    rf"\b{NEGATION}\s+(?:(?:\w+ly|be|able|to|in|a|position|set|up|yet|allowed|permitted|possible|for|us|you|your|any|new)\s+){{0,6}}?"
    r'(?:hir\w+|employ\w*|recruit\w*|engag\w+|onboard\w*|contract\w*|consider\w*|accept\w*|eligible|apply|process\w*|work|support|offer|tak(?:e|ing)|welcome|interview)\b'
    rf"|\b(?:ineligible|excluded|rejected|declined)\b|\bno\s+(?:(?!(?:for|to)\b)\w+\s+){{0,2}}?(?:hir\w+|{'|'.join(sorted(ABOUT_WORK))})\b")
# Wording that may keep people out, or say the opposite: "we no longer hire only there".
MAY_KEEP_OUT = re.compile(rf"\b(?:{NEGATION}|no|nobody|none|ineligible|excluded|rejected|declined|used\s+to|until)\b")
UP_TO_PLACE = re.compile(rf'^(?:\s*(?!(?:outside|except|excluding|not|beyond|if|unless|with|who|where)\b)(?!\w+_people\b)[\w-]+){{0,8}}?\s+(?=(?:in|from|within|inside|across|to|of)\s)')
ENDS_LIMIT = GOES_ON | {*'will can cannot may must should need needs is are we you moment today please'.split()}
# A limit that blocks speaks about who is hired: not about a perk, a rule for the staff or an office.
STAFF = re.compile(r'\b(?:employees|staff|colleagues|workers|teammates)\b')
HIRED = re.compile(
    r'\b(?:hir(?:e|es|ed|ing)|employ(?:s|ed|ing)?|recruit\w*|onboard|consider(?:ed|ing)?|candidates?|applicants?|apply|residents?|applications?\s+(?:only\s+)?from|cvs|'
    rf'(?:accept|process|review)\w*\s+(?:\w+\s+){{0,2}}?applications?|(?:engag\w+|work(?:ing)?\s+with)\s+(?:only\s+)?(?:{PERSONS})|open\s+(?:only\s+|exclusively\s+)?to(?!\s+(?:\w+\s+){{0,3}}?{STAFF.pattern})|'
    r'(?:remote|roles?|positions?|jobs?(?!\s+(?:board|portal|ad))|vacanc(?:y|ies)|openings?)\b.*\b(?:open|available|limited|restricted|only|exclusively|solely))\b')
NOT_THERE = re.compile(rf"\b{NEGATION}\s+(?:(?!must\b|only\b|so\b)\w+\s+){{0,4}}?(?:based|located|living)\s+in\b")
WORKING = {*'hire hires hired hiring employ employs employing recruit engage onboard consider considering accept accepting work working based located living'.split()}
READ_FIRST = 'Read the posting first: its wording may exclude candidates in {}.'
EXCLUDED = 'The posting excludes candidates in {}.'
RESTRICTED = 'Remote work is restricted to a location outside {}.'
NEEDS_RIGHT = 'The posting requires citizenship or existing work authorization.'
SPONSORED = 'The posting mentions visa, work-permit or Blue Card support.'
OFFERED = '{} It also offers help with a visa, a work permit or a move. Read whether that covers you.'
NO_SPONSOR = 'The posting names no country and offers no visa sponsorship. Confirm that you may work from {}.'
LIMITED = r'\b(?:within|based in|limited to|restricted to)\s+(?:the\s+)?(?:{0})\b|\b(?:{0})[-\s]+only\b'


def matches_any(patterns, text):
    return any(re.search(pattern, text, re.I) for pattern in patterns)


def split_sentences(text):
    """The sentences of a text. A text without sentence ends is cut into pieces, because the wording rules look back and forth in each."""
    return [piece for line in SENTENCES.split(text)
            for piece in ([line] if len(line) <= LONGEST_SENTENCE else re.findall(rf'.{{1,{LONGEST_SENTENCE}}}(?!\w)|.{{1,{LONGEST_SENTENCE}}}', line))]


@lru_cache(maxsize=64)
def refuses_visa(text):
    return bool(re.search(r'sponsor|visa|permit|vize|çalışma', text)) and any(
        matches_any(NO_SUPPORT, NOT_REFUSED.sub(' ', clause)) for clause in split_sentences(text))


def mentions_visa_support(text):
    text = folded(text)
    return not refuses_visa(text) and matches_any(VISA_SUPPORT, re.sub(APPLICANT_SPONSORSHIP, '', NOT_REFUSED.sub(' ', text)))


def allows(place, home, free):
    """Whether the user may live and work in a place that a posting names. None means the name leaves it open."""
    if place not in REGIONS:
        return bool(PLACES.get(place, set()) & free)
    holds = region_holds(REGIONS[place], home)
    return bool(members(REGIONS[place]) & free) if holds is False else holds


def places_after(text):
    """The places that a refusal lists after it, those it may also mean, the words on the way, and the word that ends the list."""
    sure, part, words = set(), set(), set()
    for word in re.findall(r'\w+|[,:()\[\]–—?]|\s-\s', text):
        if word in PLACES or word in REGIONS:
            part.add(word)
        elif word == ',':
            sure, part = sure | part, set()
        elif not re.match(r'\w', word):
            if sure or part:
                break
        elif (sure or part) and word in QUALIFIES:
            return set(), sure | part, words, word
        elif word in ABOUT_WORK or word in JOINING and not (part and word in ('we', 'you', 'is', 'are', 'can', 'will')):
            words.add(word)
        elif part and word not in GOES_ON:
            return sure, part, words, word
        else:
            return sure | part, set(), words, word
    return sure | part, set(), words, ''


def places_before(text):
    """The places in the part right before a refusal, its known words, and whether the rules understand that part."""
    parts = [part for part in (re.findall(r'\w+', part) for part in PART.split(text)) if part]
    places, words = set(), set()
    for word in reversed(parts[-1] if parts else []):
        if word in PLACES or word in REGIONS:
            places.add(word)
        elif word in ABOUT_WORK or word in JOINING:
            words.add(word)
        else:
            return places, words, bool(words & HIRING or 'open' in words and words & PEOPLE) and word not in HEDGES
    # "Spain, Italy and Portugal are not eligible" lists its places over several parts.
    if places:
        for part in reversed(parts[:-1]):
            if words & ABOUT_WORK and part[-1] not in PLACES and part[-1] not in REGIONS:
                break
            listed = {word for word in part if word in PLACES or word in REGIONS}
            others = {*part} - listed - {'the', 'and', 'or'}
            if not listed or others and not (others & PEOPLE and others <= JOINING | PEOPLE):
                break
            places |= listed
    return places, words, True


def condition(text):
    """The places of a part such as "if you live in Portugal" or "for applicants from Portugal" before a refusal."""
    for part in PART.split(text)[:-1]:
        words = re.findall(r'\w+', part)
        places = {word for word in words if word in PLACES or word in REGIONS}
        if places and (words[0] in ('if', 'for', 'when', 'should') or text[text.index(part) + len(part)] in ':?') and {*words} - places <= JOINING | ABOUT_WORK | {'when', 'should'}:
            return places
    return set()


def refusals(text, previous=''):
    """For each refusal: the places it clearly shuts out, those it may shut out, what it refuses, and the words around it."""
    for match in REFUSAL.finditer(text):
        kind, before, after = match.lastgroup, text[:match.start()], text[match.end():]
        begins = not re.search(r'\w', PART.split(before)[-1])
        opens = not re.search(r'\w', before)
        sure, maybe, ahead, stop = places_after(after)
        behind, words, understood = places_before(previous if opens else before)
        clean, people = not stop or stop in GOES_ON, (words | ahead) & PEOPLE
        if kind == 'before' and behind:
            clear = understood and not sure and not maybe and clean
            sure, maybe, ahead = behind, sure | maybe, set()
        elif kind in ('before', 'hiring', 'opening', 'working') and not sure | maybe and condition(before):
            sure, people = condition(before), people or {'you'}
            clear = understood and clean and bool(kind == 'hiring' or people != {'you'} or re.search(r'\b(?:apply|eligible|hired)$', match[0]))
        elif kind == 'listed':
            clear = True
        elif kind == 'hiring':
            clear = not HEDGES & {*re.findall(r'\w+', PART.split(before)[-1])}
        elif kind in ('before', 'opening', 'working') and match[0] != 'excluded':
            clear = (understood or opens and bool(ahead & PEOPLE)) and bool((words | ahead) & ABOUT_WORK or re.search(r'(?:eligible|apply|working|work|done)$', match[0]))
        elif kind == 'none':
            clear = (opens or understood) and bool(ahead & (PEOPLE | HIRING) or match[0] == 'no' and ahead & {'remote'})
        elif kind == 'outside':
            clear = understood and bool(words & (PEOPLE | HIRING)) and (clean or stop == 'only')
            sure, maybe = (maybe, set()) if stop == 'only' else (sure, maybe)
        elif kind == 'non':
            clear = bool(ahead & PEOPLE) and bool(re.search(r'\bonly\b', text))
            sure, maybe = sure | maybe, set()
        else:
            # "Except for Portugal, …" opens a sentence that may be about anything.
            clear = bool(kind) and understood and not (opens and stop)
        own = f'{previous if opens else ""} {text}' if begins else PART.split(before)[-1] + match[0] + PART.split(after)[0]
        # "Global remote role. Not open to residents of Portugal." refuses people, and not only their remote work.
        near = ahead if opens and ahead & PEOPLE else words | ahead
        about = 'remote' if kind == 'working' or near & {'remote', 'remotely'} else 'people' if (
            people or kind == 'hiring' or (words | ahead) & HIRING or re.search(r'(?:hired|employed|recruited|apply)$', match[0])) else 'role'
        yield (sure if clear else set()), (maybe if clear else sure | maybe), about, kind, {*re.findall(r'\w+', own)}


def place_words(job, field):
    """A text of the posting with each place as one word, and "excl." as a word that ends no sentence."""
    return with_place_words(job[field], tuple(job['countries']))


@lru_cache(maxsize=64)
def with_place_words(text, countries):
    return one_word(spelled_out(re.sub(r'\bexcl\b\.?', 'excluding', text, flags=re.I)), countries)


def sentences(text):
    """The sentences of a text. A question keeps its answer, a heading its list, and "we cannot hire there" the sentence before it."""
    joined, listing = [], False
    for line in split_sentences(text):
        words = re.findall(r'\w+', line)
        item = listing and words and all(word in PLACES or word in REGIONS or word in JOINING for word in words)
        if joined and words and (item or joined[-1].rstrip().endswith((':', '?')) or ABROAD.search(line) and REFUSAL.search(line)):
            listing = item or joined[-1].rstrip().endswith(':')
            joined[-1] += ', ' + re.sub(r'^\W+', '', line) if item else ' ' + line
        elif words:
            joined.append(line)
            listing = False
    return joined


def exclusion(text, scope, previous=''):
    """What a sentence refuses to people at home: 'people', 'role' or 'remote' work, 'unclear' when it may, '' when nothing."""
    if not scope.concerned.search(text):
        return ''
    text = NOT_REFUSED.sub(' ', scope.inside.sub(' ', text))
    lacking = scope.lacks_right.search(text) and not re.search(r'\b(?:who|if|without|unless|whether)\b', text)
    text = scope.right_place.sub(' permit ', text)
    if lacking and not scope.concerned.search(text) and len(REFUSAL.findall(text)) == 1:
        return 'unclear'
    visas = [part for part in PART.split(text) if NO_VISA.search(part) and scope.people_at_home.search(part)]
    text = NO_VISA.sub(' ', text)
    verdicts = {'unclear'} if visas else set()
    if not scope.concerned.search(text):
        return ''
    from_home = condition(text + ',')
    for sure, maybe, about, kind, words in refusals(text, previous):
        places = sure | maybe
        if sure & scope.held and (kind != 'outside' or sure & scope.own):
            verdicts.add('unclear' if text.rstrip().endswith('?') else about)
        elif (sure or kind == 'none' and places) and not (places | from_home) & (scope.held | scope.partly):
            continue
        elif kind in ('outside', 'non') and re.search(VISAS, text):
            continue
        # A sentence that names a whole region concerns the user only when it speaks of people or their work.
        elif words & ABOUT_WORK or not words & OTHER_TOPICS and scope.own_words.search(text):
            verdicts.add('unclear')
    return next((verdict for verdict in ('people', 'role', 'remote', 'unclear') if verdict in verdicts), '')


def called_remote(text):
    """Whether a posting calls the job itself remote, and not only some of its days or what it does not offer."""
    return any(re.search(r"\b(?:fully|100 ?%|completely|entirely|permanently)[- ]remote\b|^\W*remote\b|\bremote[- ](?:role|position|job|opportunity|first|only|worldwide|"
                         r"anywhere|globally|across|within|from|in)\b|\b(?:is|work|working)(?: \w+)? remote(?:ly)?\b|\buzaktan\b", part, re.I)
               and not re.search(r"\b(?:days?|hybrid|part(?:ly|ially)|occasional\w*|sometimes|per week|option\w*|possible|flexible|not|no|cannot|non)\b|n['’´]t\b", part, re.I)
               for line in split_sentences(text) for part in PART.split(line))


def shut_out(job, home, free):
    """'closed' when the posting shuts out people at home, 'unclear' when it may, 'on_site' when it only refuses remote work."""
    scope = scope_patterns(home, frozenset(free))
    texts = [sentences(folded(place_words(job, field))) for field in ('location', 'title', 'description')]
    lines = [pair for text in texts for pair in zip(['', *text], text)]
    found = {exclusion(line, scope, before) for before, line in lines}
    if is_remote(job):
        return 'closed' if found & {'people', 'role', 'remote'} else 'unclear' if found - {''} else ''
    # A job on site is not remote work from home, and a role that is not open at home may still be open to someone who moves.
    return 'closed' if 'people' in found else 'unclear' if found & {'role', 'unclear'} else 'on_site' if 'remote' in found else ''


def is_remote(job):
    return job['work_mode'] == 'remote' or job['work_mode'] == 'unknown' and bool(
        called_remote(job['description']) or not job['countries'] and re.search(REMOTE, folded(job['description'])))


@lru_cache(maxsize=8)
def scope_patterns(home, free):
    """How a posting opens remote work to someone at home, and how it closes it."""
    own_words = {one_word(name) for name in names(home)}
    own = either(own_words)
    own_people = {people_word(name) for name in COUNTRIES[home]['people']} if home in COUNTRIES else set()
    held_words = own_words | own_people | {word for word, region in REGIONS.items() if region_holds(region, home)}
    held = either(held_words)
    outside_eu = r'(?!)' if region_holds('eu', home) else r'outside (?:of )?(?:the )?eu'
    allowed = {place: allows(place, home, free) for place in (*PLACES, *REGIONS)}
    closed = either(place for place in (*COUNTRY_WORDS, *REGIONS) if allowed[place] is False)
    unions = either(word for word in ('eu', 'eea') if allowed[word] is False)
    elsewhere = either(place for place in (*COUNTRY_WORDS, *REGIONS) if allowed[place] and place not in held_words)
    # A requirement to have the right to work names the EU when it says Europe.
    entitled = either([place for place, codes in PLACES.items() if codes & free]
                      + [word for word, region in REGIONS.items() if members('eu' if region == 'europe' else region) <= free])
    partly = {word for word, region in REGIONS.items() if region_holds(region, home) is None}
    refused = rf"\b(?:{NEGATION}|no|ineligible|excluded|rejected|declined)\b"
    place = either(word for word in (*PLACES, *REGIONS) if not word.endswith('_people'))
    places = rf'(?:this\s+|our\s+|any\s+)?(?:the\s+)?(?:{place})(?:\s*(?:[,/]|\bor\b|\band\b)+\s*(?:the\s+)?(?:{place}))*(?![\w-])(?!\s+(?:{PERSONS})\b)'
    roles = 'role|position|job|vacancy|opening|opportunity'
    away = rf"(?:\boutside(?: of)?|(?:\bnot|n['’´]t) (?:currently |already )?(?:based|located|living|residing) (?:in|within)) (?:the )?(?:{held})\b"
    between = rf'(?:(?!\b(?:{held})\b)[^,;:(])*?'
    return SimpleNamespace(
        held=held_words,
        partly=partly,
        own=own_words | own_people,
        own_words=re.compile(rf'\b(?:{either(own_words | own_people)})\b'),
        concerned=re.compile(rf'\b(?:{either(held_words | partly)})\b'),
        people_at_home=re.compile(rf'\b(?:{PERSONS})(?:\s+[\w-]+){{0,3}}?\s+(?:the\s+)?(?:{held})\b|\b(?:{held})(?:[\s-]+based)?\s+(?:[\w-]+\s+)?(?:{PERSONS})\b'),
        # The place where somebody has a right to work, or gets a visa for, is not the place that candidates come from.
        right_place=re.compile(
            rf'\b(?:{RIGHT}|{VISAS})(?:\s+(?!(?:{PERSONS})\b)[\w-]+){{0,4}}?\s+(?:in|within|for|across|throughout|to)\s+{places}'
            rf'|(?<!with )(?<!with a )(?<!with an )(?<!with the )(?<!holding )(?<!holding a )(?<!holding an )(?<!holding the )(?<!holders of )(?<!only )\b(?:{place}|{either(own_people)})(?:\s*(?:/|\bor\b)\s*(?:{place}))*[\s-]+'
            r'(?:citizenship|passports?(?!\s+holders?)|(?:work(?:ing)?|residence)\s+(?:permits?|rights?|permission|authori[sz]ation|eligibility|visas?))\b'),
        lacks_right=re.compile(rf'\b{NEGATION}\s+(?:\w+ly\s+)?(?:be\s+)?(?:eligible|permitted|authori[sz]ed|entitled|allowed)\s+to\s+(?:\w+\s+){{0,4}}?work\b'),
        role_at_home=re.compile(rf'\b(?:{own})(?:[\s-]+based)?[\s-]+(?:\w+\s+)?(?:{roles})\b'
                                rf'|\b(?:{roles})(?:\s+(?:is|based|located|available|open|only|remote|fully|here)){{0,4}}\s+(?:in|for|within)\s+(?:the\s+)?(?:{own})\b'),
        # "We cannot hire outside Portugal" keeps home in.
        inside=re.compile(rf'{refused}{between}{away}|\bif\b{between}{away}{between},{between}{refused}|{away}{between}{refused}'),
        open=re.compile(rf'\b(?:{held}|{WORLDWIDE}|{outside_eu})\b'),
        names_home=re.compile(rf'\b(?:{held}|{outside_eu})\b'),
        home_only=re.compile(LIMITED.format(own)),
        entitled=re.compile(rf'\b(?:{entitled})\b'),
        named=re.compile(rf'\b(?:{either((*PLACES, *REGIONS))})\b'),
        contract=re.compile(rf'\b(?:{outside_eu}|{own}|worldwide|anywhere)\b' + ('' if region_holds('eu', home) else r'|\bnon[- ]eu\b')),
        allowed=re.compile(rf"\b(?:{either(place for place, allows_it in allowed.items() if allows_it)}|{WORLDWIDE}|{outside_eu})\b"),
        limited=re.compile(LIMITED.format(closed) + rf'|\b(?:{unions})(?:[- ]based| residents)\b'),
        elsewhere=re.compile(rf'\b(?:{elsewhere})\b'),
        visa_free=re.compile(LIMITED.format(elsewhere)),
    )


def excluded_by_location(job, home, free):
    """Whether the location itself names home to leave it out, as in "Worldwide except Portugal"."""
    return exclusion(folded(place_words(job, 'location')), scope_patterns(home, frozenset(free)))


def remote_scope(line, cities, home, free):
    """Remove broad wording that names a destination and say whether the user may work there. None means unsaid."""
    verdicts = set()

    def remove_broad_scope(match):
        destination = line[match.end():]
        first_words = re.match(r'[\w-]+(?:\s+[\w-]+){0,3}', destination)
        words = first_words[0].casefold().split() if first_words else []
        candidates = [' '.join(words[:n]) for n in range(len(words), 0, -1)]
        place = next((candidate for candidate in candidates
                      if candidate in PLACES or candidate in REGIONS or candidate in cities), '')
        # A capitalized name can name a city outside the original listing location.
        if not place and not destination[:1].isupper():
            return match[0]
        verdicts.add(allows(place, home, free))
        return ' '

    line = NARROWED_SCOPE.sub(remove_broad_scope, line).casefold()
    return line, False if False in verdicts else True if True in verdicts else None


def limits_others(line):
    """Whether a sentence such as "health insurance is only for staff based in Spain" limits something else than who gets the job."""
    others = STAFF.search(line) or OTHER_TOPICS & {*re.findall(r'\w+', line)} or re.search(r'\b(?:limited|restricted)\s+to\s+(?:engineers|developers)\b|\bour\s+(?:\w+\s+){1,3}(?:is|are)\b', line)
    return bool(NOT_THERE.search(line) or others and not HIRED.search(line) and not re.search(r'\b(?:remote|roles?|positions?|jobs?|you|must)\b', line))


def remote_access(job, home, free):
    """Where a posting lets the user work, or '' when unsaid, and whether its own words open remote work to someone at home.

    'open' includes home, 'anywhere' does so without naming it, and 'home' names nothing else. 'visa_free' is limited to another
    place where the user may live and work without a visa. 'closed' leaves out both, and 'residence' also wants candidates to
    live there already. 'excluded' shuts out people at home, and 'unclear' names home next to a refusal that the rules cannot place.
    """
    scope = scope_patterns(home, free)
    # Place-name capitalization is preserved for cities that are absent from the location field.
    description, location = (place_words(job, field) for field in ('description', 'location'))
    clauses = split_sentences(folded(description))
    speaks_of_remote = job['work_mode'] == 'remote' or re.search(REMOTE, folded(description))
    lines = [line for line in split_sentences(description) if re.search(REMOTE, line, re.I) or (
        speaks_of_remote and re.search(r'\b(?:candidates?|applicants?|citizens?|hir(?:e|ing)|work|based)\b', line, re.I)
    )]
    if job['work_mode'] == 'remote' or re.search(REMOTE, folded(location)):
        lines.append(location)
    cities = {part.strip() for part in re.split(r'[,/()]', folded(location))} - {'', 'remote', 'hybrid', 'onsite', *REGIONS}
    cities = {city for city in cities if not allows(city, home, free) and not scope.open.search(city)}
    in_city = re.compile(LIMITED.format(either(cities)))
    scopes = [remote_scope(line, cities, home, free) for line in lines]
    residence = [NARROWED_SCOPE.sub(' ', line) for line in clauses if matches_any(REQUIRED_RESIDENCE, NOT_REFUSED.sub(' ', line))]
    if any(not scope.allowed.search(line) for line in residence):
        return 'residence', False
    limits = [line for line, (text, allowed) in zip(lines, scopes)
              if not scope.open.search(text) and not limits_others(folded(line)) and (allowed is False or scope.limited.search(text) or in_city.search(text))]
    hires = {hires_elsewhere(line, scope) for text in (folded(location), folded(description)) for line in sentences(text)}
    if limits or 'closed' in hires and is_remote(job):
        return 'closed', False
    if hires & {'closed', 'unclear'}:
        # A job on site that hires in its own country says nothing about people who move there.
        return ('unclear', False) if is_remote(job) else ('', False)
    access = ''
    if any(scope.home_only.search(text) for text, _ in scopes):
        access = 'home'
    elif any(scope.names_home.search(text) for text, _ in scopes) or any(
        re.search(r'\b(?:contractors?|b2b)\b', line) and scope.contract.search(NARROWED_SCOPE.sub(' ', line)) for line in clauses
    ) or not job['countries'] and is_remote(job) and any(
        scope.role_at_home.search(line) or refuses_visa(line) and scope.own_words.search(line) for line in clauses):
        access = 'open'
    elif any(scope.open.search(text) for text, _ in scopes):
        access = 'anywhere'
    opens = bool(access)
    if verdict := shut_out(job, home, free):
        return {'closed': 'excluded', 'on_site': ''}.get(verdict, verdict), opens and verdict != 'on_site'
    if access:
        return access, opens
    if any(allowed or scope.visa_free.search(text) for text, allowed in scopes) or any(map(scope.elsewhere.search, residence)):
        return 'visa_free', opens
    return '', opens


def offers_visa(job):
    return job.get('visa_sponsorship') is True or mentions_visa_support(job['description'])


def offer(job):
    """What a posting says about a visa, a permit or a move: 'plain' when the employer offers a visa for this job, 'other' when it only speaks of help, or ''."""
    title, text = ([GIVES_YOU.sub(r'\1', line) for line in split_sentences(folded(place_words(job, field)))] for field in ('title', 'description'))
    found = {'other'} if job.get('visa_sponsorship') is True or job.get('relocation_support') is True or any(map(speaks_of_help, title)) else set()
    about_visas, before = False, ''
    for sentence, answer in zip(text, [*text[1:], '']):
        if speaks_of_help(sentence, answer):
            found.add('other')
        says_visa = bool(VISA_TOPIC.search(sentence)) and not CARD_PAYMENTS.search(sentence)
        # "You need a permit, and we will help you obtain it": the sentence, or the one before, says what "it" is.
        spoken_of = says_visa or about_visas and not refuses_visa(before)
        about_visas, before = says_visa or bool(MOVE_TOPIC.search(sentence)), sentence
        if not spoken_of and not MOVE_TOPIC.search(sentence) or sentence.endswith('?') and not answer.startswith('yes'):
            continue
        for part in offer_parts(sentence):
            visa, move = says_visa and VISA_TOPIC.search(part), MOVE_TOPIC.search(part)
            if helps(part, visa or move, spoken_of):
                elsewhere = [word for word in re.findall(r'\w+', sentence) if PLACES.get(word) and not PLACES[word] & {*job['countries']}]
                # "We are happy to help" may be about anything.
                sure = NAMED.search(sentence) and (visa or not move and (says_visa or IT.search(part)))
                found.add('plain' if sure and not elsewhere and not VAGUE.search(sentence) else 'other')
    return 'plain' if 'plain' in found else 'other' if found else ''


def offer_parts(sentence):
    """The parts of a sentence that say something of their own. "We offer no visa, relocation or flat" refuses all of its list."""
    cleaned = HARMLESS.sub(' ', NOT_REFUSED.sub(' ', NOT_ASKED.sub(r'\1', sentence)))
    # "Visa sponsorship: no" and "Work permit - required" are one part.
    cleaned = re.sub(r'\s*[:–—-]\s*(?=(?:no|not|none|unavailable|required|mandatory|necessary|needed)\b)', ' ', cleaned)
    parts, refusing = [], False
    for part in filter(None, map(str.strip, OFFER_PART.split(cleaned))):
        if refuses(part):
            refusing = any(topic.search(part) for topic in (VISA_HELP, MOVE_TOPIC, HELP))
        elif refusing and not SAYS.search(part):
            continue
        else:
            refusing = False
        parts.append(part)
    return parts


def speaks_of_help(sentence, answer=''):
    """Whether a sentence names a visa, a permit, a sponsorship or a move and neither refuses it nor asks the applicant for it.

    No list of phrases for an offer is complete, so whatever this lets through keeps a job from being blocked.
    """
    def named(part):
        return MOVE_TOPIC.search(part) or not CARD_PAYMENTS.search(sentence) and VISA_HELP.search(part)

    if sentence.endswith('?'):
        # "Do you have a permit?" asks for one, and "visa sponsorship?" is worth what its answer says.
        against = DEMAND.search(sentence) if ASKS_YOU.match(sentence) else REFUSES_IT.match(answer) or any(map(refuses, offer_parts(answer)))
        return bool(named(sentence)) and not against
    parts, listing = offer_parts(sentence), False
    for number, part in enumerate(parts):
        topic, asks = named(part), WHEN_NEEDED.sub(' ', part)
        opens = OPENS_LIST.search(asks)
        asked = opens or DEMAND.search(asks) or ONLY_THOSE.search(asks) and not HELP.search(part)
        if topic and CONDITION.match(part):
            # "If you need a visa, we cannot hire you": the rest of the sentence decides.
            rest = ' , '.join((part[topic.end():], *parts[number + 1:]))
            against = asked and not re.search(NEGATION, part) or refuses(rest) or re.search(r'\b(?:yourself|own|responsib\w+|already|existing|valid)\b', rest)
        elif refuses(asks) or asked:
            against, listing = True, opens or listing and not SAYS.search(part)
        else:
            # "You must have: a visa, a permit" asks for its whole list.
            listing = listing and not SAYS.search(part) and not HELP.search(part)
            # "You only need a passport: visa, flat and flights are arranged" ends the demand before the list.
            against = listing and not any(re.match(r'(?!(?:we|you|it|this|there|our|the)\b)\w.*\b(?:is|are)\b', later) and not refuses(later) and not DEMAND.search(later)
                                          for later in parts[number + 1:])
        if topic and not against:
            return True
    return False


def refuses(part):
    return bool(REFUSES.search(part)) or refuses_visa(part)


def helps(part, topic, spoken_of):
    """Whether the employer does something about the topic in this part of a sentence, or about what was just spoken of."""
    for match in EMPLOYER_HELPS.finditer(part):
        rest = part[match.end():]
        # "We offer contracts to people with a work permit" asks for the permit.
        aside = topic and topic.start() >= match.end() and re.search(
            rf'{DENIES}|\bwithout\b' + ('' if HELPS_WITH.search(match[0]) else r'|\b(?:with|have|has|having|holding|own)\b'),
            RELATIVE.split(part[match.end():topic.start()])[0]) or topic and re.search(DENIES, part[topic.end():match.start()])
        # "What we offer:" opens a list, and "we offer it" does not.
        says_it = ONLY_IT.fullmatch(rest) and not re.match(r'(?:what|how|why)\b', part) and (not NEEDS_OBJECT.search(match[0]) or IT.search(part))
        if not re.search(DENIES, match[0]) and not EMPLOYER_ASKS.search(match[0]) and (not aside if topic else spoken_of and says_it):
            return True
    if any(spoken_of if IT.match(match[0]) else topic and not re.search(DENIES, RELATIVE.split(part[:match.start()])[0]) for match in IS_HANDLED.finditer(part)):
        return True
    # "Visa support", "relocation package available", "help with your work permit".
    return bool(topic and HELP.search(part)) and not EMPLOYER_HELPS.search(part) and not DEMAND.search(part) and not refuses(part)


def unless_offered(job, reason):
    """The label of a posting that a rule wants to block. Every such rule passes here, because an offer of help speaks against all of them."""
    help_offered = offer(job)
    if not help_offered:
        return 'blocked', reason
    answered = reason == NEEDS_RIGHT or reason.startswith(RESTRICTED.split('{')[0]) and not is_remote(job)
    if help_offered == 'plain' and answered:
        return 'sponsorship', SPONSORED
    return 'check_first', OFFERED.format(reason)


def hires_elsewhere(text, scope):
    """'closed' when a sentence keeps hiring to places without the home country, 'unclear' when it may, '' when it does not."""
    found = set()
    for match in KEEPS_HIRING.finditer(text):
        outside, before, after = match.lastgroup == 'outside', text[:match.start()], text[match.end():]
        near = PART.split(before)[-1] + match[0]
        words = {*re.findall(r'\w+', near + PART.split(after)[0])}
        said = NOT_REFUSED.sub(' ', before + ' , ' + after if outside else near)
        doubt = MAY_KEEP_OUT.search(said)
        if match[0] not in said if not outside else WE_ARE.search(PART.split(before)[-1]) or not doubt:
            continue
        rest = after if match.lastgroup else UP_TO_PLACE.sub('', after)
        sure, maybe, _, stop = places_after(rest)
        places = sure | maybe
        if not places or places & scope.held or words & OTHER_TOPICS or re.search(VISAS, text) or not HIRED.search(text):
            continue
        # Only a sentence whose every word is understood blocks a job.
        on_the_way = {*re.findall(r'\w+', after[:len(after) - len(rest)])}
        clear = KEEPS_OUT.search(said) if outside else not doubt and on_the_way <= ABOUT_WORK | JOINING | WORKING | {'full', 'part', 'staff'}
        user_fits = any(map(scope.allowed.fullmatch, places)) or places & scope.partly
        found.add('closed' if clear and not user_fits and (not stop or stop in ENDS_LIMIT) else 'unclear')
    return min(found, default='')


def rights_asked(clauses, scope):
    """For each citizenship or right to work that the clauses ask for, whether the user has it."""
    for clause in (NOT_REFUSED.sub(' ', clause) for clause in clauses):
        for pattern in EU_RIGHTS:
            if match := re.search(pattern, clause, re.I):
                asked = clause[match.start():]
                yield bool(scope.entitled.search(asked if scope.named.search(asked) else clause))
        for match in re.finditer(rf'\b{RIGHT}\b', clause):
            asked = clause[match.start():]
            if scope.named.search(clause):
                met = bool(scope.entitled.search(asked if scope.named.search(asked) else clause))
                # Other wordings only count against the user when the posting insists on them.
                if met or DEMANDS.search(clause):
                    yield met


def sponsorship(job, area, needs_visa, us_phrases):
    """Classify the posting for a candidate who applies from home, and say whether it speaks to people at home at all."""
    # shortcut: wording rules cover explicit evidence, add patterns from reviewed misses.
    home, free = area['country'], frozenset(reach(area, 'visa_free'))
    posting = folded(job['description'])
    clauses = split_sentences(posting)
    access, opens = remote_access(job, home, free)
    countryless = not job['countries'] and is_remote(job)
    has_right = unsponsored = False
    asked = []
    if needs_visa and access not in ('home', 'visa_free'):
        asked = [*rights_asked(split_sentences(folded(place_words(job, 'description'))), scope_patterns(home, free))]
        # Someone who has the right to work that the posting asks for needs no sponsor.
        has_right = bool(asked) and all(asked) and not set(job['countries']) - free
        unsponsored = not has_right and (job.get('visa_sponsorship') is False or refuses_visa(posting))
        if matches_any(us_phrases.get('sponsorship_no', ()), posting):
            return 'blocked', 'The posting states no visa sponsorship or requires existing work authorization.', opens
        if unsponsored and not countryless:
            return 'blocked', 'The posting rules out visa or work-permit sponsorship.', opens
    if access == 'residence':
        return 'blocked', 'The posting requires candidates to already live in the hiring location.', opens
    if access == 'closed':
        return 'blocked', RESTRICTED.format(country_name(home)), opens
    if access == 'excluded':
        return 'blocked', EXCLUDED.format(country_name(home)), opens
    if not all(asked):
        return 'blocked', NEEDS_RIGHT, opens
    if access == 'unclear':
        return 'check_first', READ_FIRST.format(country_name(home)), opens or countryless
    if unsponsored and access in ('', 'anywhere'):
        return 'check_first', NO_SPONSOR.format(country_name(home)), True
    if access in ('open', 'home', 'anywhere'):
        return 'remote', f'The posting describes remote or contract work open to candidates in {country_name(home)}.', opens
    if access == 'visa_free':
        return '', 'The posting limits remote work to a place where you need no visa.', opens
    if has_right:
        return '', 'The posting asks for a right to work that you have.', opens
    if not needs_visa:
        return '', '', opens
    if offers_visa(job) or matches_any(us_phrases.get('sponsorship_yes', ()), posting):
        return 'sponsorship', SPONSORED, opens
    if job.get('relocation_support') is True or any(
        matches_any(RELOCATION_SUPPORT, line) and not re.search(NO_RELOCATION, line) for line in clauses
    ):
        return 'check_first', "The posting offers relocation help but doesn't state visa sponsorship: ask before applying.", opens
    return 'check_first', f'Confirm visa sponsorship or permission to work remotely from {country_name(home)}.', opens


NATIVE_NAMES = {
    'deutsch': 'german', 'deutschkenntnisse': 'german', 'nederlands': 'dutch',
    'français': 'french', 'francais': 'french', 'polski': 'polish', 'español': 'spanish',
    'italiano': 'italian', 'português': 'portuguese', 'svenska': 'swedish', 'farsi': 'persian', 'mandarin': 'chinese',
    'ingilizce': 'english', 'türkçe': 'turkish', 'almanca': 'german', 'felemenkçe': 'dutch', 'flemenkçe': 'dutch',
    'hollandaca': 'dutch', 'fransızca': 'french', 'lehçe': 'polish', 'ispanyolca': 'spanish', 'italyanca': 'italian',
    'portekizce': 'portuguese', 'isveççe': 'swedish', 'norveççe': 'norwegian', 'danca': 'danish', 'fince': 'finnish',
    'çekçe': 'czech', 'slovakça': 'slovak', 'macarca': 'hungarian', 'yunanca': 'greek', 'rumence': 'romanian',
    'romence': 'romanian', 'bulgarca': 'bulgarian', 'hırvatça': 'croatian', 'sırpça': 'serbian', 'slovence': 'slovenian',
    'ukraynaca': 'ukrainian', 'rusça': 'russian', 'estonca': 'estonian', 'letonca': 'latvian', 'litvanca': 'lithuanian',
    'izlandaca': 'icelandic', 'arapça': 'arabic', 'ibranice': 'hebrew', 'japonca': 'japanese', 'korece': 'korean',
    'çince': 'chinese', 'farsça': 'persian',
}
LANGUAGES = re.compile(
    r'\b(english|turkish|german|dutch|french|polish|spanish|italian|portuguese|swedish|norwegian|danish|finnish|'
    r'czech|slovak|hungarian|greek|romanian|bulgarian|croatian|serbian|slovenian|ukrainian|russian|'
    r'estonian|latvian|lithuanian|icelandic|arabic|hebrew|hindi|urdu|cantonese|chinese|'
    r'japanese|korean|vietnamese|indonesian|thai|persian|' + '|'.join(NATIVE_NAMES) + r')\b', re.I,
)
PREFERRED = r'\b(?:nice[- ]to[- ]have|(?:a |an )?(?:plus|bonus|advantage|asset)|preferred|desirable|optional|preferably|not required|tercih\b|tercihen|avantaj|artı(?:dır)?)\b'
LANGUAGE_REQUIRED = (
    r'\b(?:fluen\w*|native|proficien\w*|business[- ]level|professional[- ]level|'
    r'language skills|(?:[abc][12])|required|mandatory|must (?:speak|be able to speak|communicate)|'
    r'akıcı|anadil|ana dil|ileri(?:\s+düzeyde)?|zorunlu\w*|gereklidir|şart\w*)\b'
)
LANGUAGE_CONTEXT = r'\b(?:language|fluency|fluently|fluent|speak\w*|proficien\w*|[abc][12]|akıcı|düzey\w*|bilmek|bilen)\b'
MANDATORY = r'\b(?:required|mandatory|must|zorunlu\w*|gereklidir|şart\w*)\b'
STRONG_LANGUAGE = re.compile(
    r'\b(?:excellent|very good|good command|strong|working knowledge|sehr gute)'
    r'(?:\s+(?:written|spoken|and|command|knowledge|level|of|in))*\s+' + LANGUAGES.pattern, re.I,
)
POSTING_STOPWORDS = {
    'english': 'the and you your our with are for from will have this we who work looking also',
    'turkish': 've bir ile için olan olarak veya iken gibi daha bu bizim biz birlikte arıyoruz çalışacak',
    'german': 'der die das und mit wir eine einen einem uns dem den für ist sie du dich suchen sehr gute',
    'dutch': 'het een en met van voor wij jij zijn deze jouw onze bij naar als heb zoeken',
    'french': 'les des une avec nous vous dans votre notre vos pour sont être aux chez cette',
    'spanish': 'los las una con para como nuestros nuestra somos esta del que podrás trabajar',
    'italian': 'gli delle una con per nel nella della nostri nostra siamo questa come lavoro',
    'portuguese': 'uma para com dos das nosso nossa estamos você trabalhar também pela pelo que',
    'polish': 'oraz jest przez dla pracy jako się będzie nasz nasza nasze szukamy wymagania jeśli',
}


def posting_language(text):
    # shortcut: distinct stopwords identify a clear majority in common ad languages, extend from reviewed postings.
    words = set(re.findall(r'[^\W\d_]+', text))
    (count, language), (runner_up, _) = sorted(
        ((len(words.intersection(markers.split())), name) for name, markers in POSTING_STOPWORDS.items()),
        reverse=True,
    )[:2]
    return language if count >= 4 and count >= runner_up + 2 else ''


def spoken(languages):
    """The user's languages by the names that the posting rules use."""
    return {NATIVE_NAMES.get(name, name) for name in languages}


def language_gate(description, languages):
    languages = spoken(languages)
    required, preferred = [], []
    text = folded(description)
    for line in re.split(r'[\n;!?]+|(?<=\.)\s+|,\s+(?=but\b)|\s+but\s+', text):
        # Split differently qualified clauses while keeping coordinated language lists together.
        parts = re.split(r'\s+and\s+|,\s+', line) if (
            re.search(PREFERRED, line) and re.search(MANDATORY, re.sub(PREFERRED, '', line))
        ) else [line]
        for part in parts:
            names = list(dict.fromkeys(NATIVE_NAMES.get(name, name) for name in LANGUAGES.findall(part)))
            if not names:
                continue
            if re.search(PREFERRED, part):
                preferred.extend(names)
            elif re.search(LANGUAGE_REQUIRED, part) and (
                re.search(LANGUAGE_CONTEXT, part) or len(part) <= 70
            ):
                required.extend(names)
            else:
                required.extend(NATIVE_NAMES.get(name, name) for name in STRONG_LANGUAGE.findall(part))
    inferred = posting_language(text)
    if inferred:
        required.append(inferred)
    blocked = list(dict.fromkeys(name for name in required if name not in languages))
    warnings = list(dict.fromkeys(name for name in preferred if name not in (*blocked, *languages)))
    return blocked, warnings


# Words that give away the working language of a posting whose text is otherwise short or mixed.
LANGUAGE_HINTS = {'vereisten': ('dutch',), 'requisitos': ('spanish', 'portuguese'), 'erfahrung': ('german',),
                  'conoscenza': ('italian',), 'cerchiamo': ('italian',), 'rejoignez': ('french',), 'desarrollador': ('spanish',)}


def hints_other_language(text, languages):
    return any(re.search(rf'\b{word}\b', text) and not spoken(languages).intersection(hints) for word, hints in LANGUAGE_HINTS.items())


YEARS = re.compile(r'\b(?:(?:at least|minimum(?: of)?|en az)\s+)?(\d{1,2})'
                   r'(?:\s*\+|\s*(?:[-–—]|to|ila)\s*\d{1,2})?\s*(?:years?|yıl|yil)\b', re.I)
EXPERIENCE_CONTEXT = (
    r'\b(?:experience[ds]?|deneyim\w*|tecr[üu]be\w*|hands[- ]on|professional|commercial|track record)\b'
    r'|\byears?\s+(?:of|in)\s+(?:software|development|programming|engineering|coding|web|back[- ]?end|front[- ]?end|'
    r'full[- ]?stack|mobile|data|cloud|infrastructure)\b'
)


def required_years(description, technologies=()):
    # The letters before a name are for "ASP.NET", every other name starts a word itself.
    named = rf"\byears?\s+(?:of|in)\s+\w*(?:{'|'.join(map(whole_word, technologies)) or '(?!)'})"
    minimums = []
    for clause in re.split(r'[\n;]+|(?<=[.!?])\s+|\s+but\s+', description, flags=re.I):
        matches = list(YEARS.finditer(clause))
        for index, match in enumerate(matches):
            context = clause[matches[index - 1].end() if index else 0:
                             matches[index + 1].start() if index + 1 < len(matches) else len(clause)]
            # A technology is read in its own spelling, before the case goes.
            asked, context = re.search(named, context, re.I), context.casefold()
            # Ignore employer history, benefits/tenure and explicitly optional experience.
            if not (asked or re.search(EXPERIENCE_CONTEXT, context)) or re.search(PREFERRED, context) or re.search(
                r'\b(?:years? ago|yıl önce|years? old|years? in (?:business|the market)|years? of service|past \d+ years?|'
                r'last \d+ years?|founded|established|anniversary)\b', context
            ):
                continue
            minimums.append(int(match[1]))
    return max(minimums, default=None)

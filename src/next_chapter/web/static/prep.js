const Prep = (() => {
  const base = '/api/prep';
  const tabs = {
    prep: 'Review what is due, learn one new thing, keep it in your notebook.',
    'prep/learn': 'Pick a track, then a section. Open any topic, in any order.',
    'prep/notebook': 'Everything you have learned, in one place. Read it before an interview.',
  };
  const ratings = {again: 'Missed it', hard: 'Shaky', good: 'Got it'};
  // One list for every language. SQL is in capitals, so a variable named left or right stays plain elsewhere.
  const keywords = new Set(('abstract and array as assert async auto autoreleasepool await base begin bool boolean break byte case catch chan char checked ' +
    'class companion const constexpr continue crate debugger decimal declare def default defer deinit del delegate delete do done double dyn ' +
    'dynamic echo elif else elseif elsif empty end ensure enum esac except explicit export extends extension extern false fi fileprivate final ' +
    'finally float fn for foreach friend from fun func function global go goto guard if impl implementation implements implicit import in include init inline ' +
    'inout instanceof instancetype int interface internal is isset lambda late lateinit lazy let local lock long loop map match mixin mod module move mut ' +
    'mutable namespace native new next nil noexcept nonlocal not null nullptr object of operator or out override package params pass private ' +
    'property protected protocol pub public raise range readonly redo ref register repeat require rescue rethrow rethrows retry return sealed select self ' +
    'short signed sizeof static string struct subscript super suspend switch synchronized synthesize template then this throw throws trait transient true ' +
    'try type typealias typedef typename typeof uint ulong undef union unless unsafe unset unsigned until use using val var virtual void ' +
    'volatile when where while with yield None True False Self Any YES NO NA NaN Inf ' +
    'ALL ALTER AND AS ASC BEGIN BETWEEN BY CASE CREATE CROSS DELETE DESC DISTINCT DROP ELSE END EXCEPT EXISTS FALSE FROM FULL FUNCTION GROUP ' +
    'HAVING ILIKE IN INDEX INNER INSERT INTERSECT INTERVAL INTO IS JOIN KEY LATERAL LEFT LIKE LIMIT MATCHED MERGE NOT NULL OFFSET ON OR ORDER OUTER OVER PARTITION PIVOT PRIMARY ' +
    'QUALIFY RECURSIVE REFERENCES RETURN RETURNING RETURNS RIGHT ROWS SELECT SET TABLE THEN TRUE UNION UNIQUE UNNEST UPDATE USING VALUES VIEW WHEN WHERE WITH').split(' '));
  const blockComment = /\/\*[\s\S]*?(?:\*\/|$)/.source;
  const slashComment = /\/\/[^\r\n]*/.source + '|' + blockComment;
  const hashComment = /#[^\r\n]*/.source;
  const anyComment = slashComment + '|' + hashComment;
  const sqlComment = /--[^\r\n]*/.source + '|' + anyComment;
  const strings = /(?<string>'(?:''|\\[\s\S]|[^'\\])*'|"(?:""|\\[\s\S]|[^"\\])*"|`(?:``|\\[\s\S]|[^`\\])*`)/.source;
  const tokens = strings + '|' + /(?<variable>\$(?:\{[^}\r\n]*\}|[a-z_]\w*|[#?@*!$\d]))|\b(?<number>\d[\d_]*(?:\.\d+)?(?:e[+-]?\d+)?\w*)|\b(?<word>[a-z_]\w*(?::\/\/\S*)?)/.source;
  // CSS has properties and at-rules instead of keywords. A name before a colon is a property unless a block follows, as after a:hover.
  const cssTokens = strings + '|' + /(?<variable>--[\w-]+)|(?<property>@[\w-]+|[\w-]+(?=\s*:[^{};]*[;}]))|(?<number>#[\da-f]{3,8}\b|(?:\d*\.\d+|\d+)(?:%|[a-z]+)?)|-*[a-z_][\w-]*/.source;
  // How each language writes a comment. Code in a language that is not here is shown plain. '' is code that does not say its language.
  const comments = new Map([
    [slashComment, ['c', 'c++', 'c#', 'dart', 'go', 'golang', 'java', 'javascript', 'kotlin', 'objective-c', 'rust', 'scala',
      'swift', 'typescript']],
    [anyComment, ['php', '']],
    [hashComment, ['bash', 'python', 'r', 'ruby']],
    [blockComment, ['css']],
    [sqlComment, ['sql', 'postgresql', 'postgres', 'mysql', 'mariadb', 'sql server', 'oracle', 'sqlite', 'snowflake', 'bigquery']],
  ].flatMap(([comment, names]) => names.map(name => [name, comment])));
  let active = null;
  let manual = [];
  let notebook = [];
  let learnTrackId;
  const learnSections = new Map();
  const noteWrites = new Map();

  function node(tag, className, ...children) {
    const result = element(tag, className);
    result.append(...children.filter(child => child != null && child !== ''));
    return result;
  }

  function button(text, action, className = 'btn') {
    const result = node('button', className, text);
    result.type = 'button';
    result.addEventListener('click', action);
    return result;
  }

  function link(text, href, className, external = false) {
    const result = node('a', className, text);
    result.href = href;
    if (external) {
      result.target = '_blank';
      result.rel = 'noopener noreferrer';
    }
    return result;
  }

  const paragraph = (text, className = 'prep-copy') => node('p', className, text);
  const pill = (text, tone = 'mute') => node('span', 'pill plain ' + tone, text);
  const itemHref = id => '#prep/item/' + encodeURIComponent(id);
  const itemPath = id => '/items/' + encodeURIComponent(id);
  const itemLink = (text, id, className) => link(text, itemHref(id), className);
  const list = (entries, className = 'prep-plain', tag = 'ul') =>
    node(tag, className, ...entries.map(entry => node('li', '', entry)));
  const block = (title, ...children) =>
    node('section', 'card prep-block', node('h2', '', title), ...children);
  const card = (title, aside, ...children) =>
    node('section', 'card', node('div', 'card-h', title, aside), ...children);
  const title = (...children) => node('h2', '', ...children);
  const dayNumber = day => Date.parse(day + 'T00:00:00Z') / 86400000;
  const daysUntil = (day, today) => dayNumber(day) - dayNumber(today);
  const shortDate = day => new Date(day + 'T00:00:00Z')
    .toLocaleDateString('en-GB', {day: 'numeric', month: 'short', timeZone: 'UTC'});
  const waiting = lesson => lesson === 'queued' || lesson === 'running';
  const isCoding = item => item.kind === 'coding';

  async function request(path, method, body) {
    const response = await fetch(base + path, method && {
      method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
    });
    if (response.ok) return response.json();
    // Prep's own errors are plain text. Anything else is an error page, not a message for the user.
    const plain = response.headers.get('Content-Type')?.startsWith('text/plain');
    throw new Error(plain && await response.text() || 'Prep could not load. Try again. If it keeps failing, restart the tracker.');
  }

  function error(message = '') {
    const banner = $('#prep-error');
    banner.textContent = message;
    banner.hidden = !message;
  }

  function select(button, selected) {
    button.classList.toggle('on', selected);
    button.setAttribute('aria-pressed', String(selected));
  }

  function updateCount() {
    $('#prep-notebook-count').textContent = notebook.length + manual.length;
  }

  function setActivities(activities) {
    manual = activities.filter(entry => ['leetcode', 'system_design'].includes(entry.kind));
    updateCount();
    active?.refreshNotebook?.();
  }

  function heading(screen) {
    $('#prep-header').hidden = !tabs[screen.route];
    if (!tabs[screen.route]) return;
    $('#prep-subtitle').textContent = tabs[screen.route];
    for (const tab of document.querySelectorAll('#prep-tabs button')) {
      select(tab, tab.dataset.prepTab === screen.route);
    }
    const streak = $('#prep-streak');
    streak.hidden = screen.route !== 'prep' || !screen.overview?.streak;
    streak.textContent = screen.overview?.streak ? screen.overview.streak + '-day streak' : '';
  }

  function learnedAgo(day, today, exact = false) {
    if (!day) return '';
    const count = daysUntil(today, day);
    if (!exact && count <= 1) return count === 0 ? 'learned today' : 'learned yesterday';
    return 'learned ' + count + (count === 1 ? ' day ago' : ' days ago');
  }

  function stateTone(item, today) {
    if (item.state === 'learning' && item.due && item.due <= today) return 'due';
    return item.state;
  }

  function itemStatus(item, today) {
    if (item.state === 'mastered') return 'mastered';
    if (!item.due) return '';
    const days = daysUntil(item.due, today);
    return days <= 0 ? 'due today' : 'review in ' + days + (days === 1 ? ' day' : ' days');
  }

  function weekDots(overview) {
    const today = dayNumber(overview.today);
    const monday = today - (new Date(today * 86400000).getUTCDay() + 6) % 7;
    const names = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
    const dots = names.map((name, index) => {
      const day = new Date((monday + index) * 86400000).toISOString().slice(0, 10);
      const practiced = overview.practiced_days.includes(day);
      const dot = node('span', (practiced ? 'done ' : '') + (day === overview.today ? 'now' : ''),
        name[0], node('i'));
      dot.setAttribute('aria-label', name + (practiced ? ', practiced' : '') + (day === overview.today ? ', today' : ''));
      return dot;
    });
    return node('div', 'prep-week', node('div', 'prep-weekdots', ...dots),
      node('p', '', node('strong', '', String(overview.practiced_days.length)), ' of 5 days this week'));
  }

  function groupFor(overview, item) {
    return overview.tracks.find(track => track.id === item.track)?.groups.find(group => group.id === item.group);
  }

  function trackLabel(item, overview) {
    return overview.tracks.find(track => track.id === item.track)?.name;
  }

  const dot = state => node('i', 'prep-dot ' + state);

  function newRows(overview) {
    return node('div', 'prep-rows', ...overview.next.map(item => {
      const description = [trackLabel(item, overview), groupFor(overview, item)?.name].filter(Boolean).join(' · ');
      const meta = node('small', '', description,
        item.difficulty ? ' · ' : '', item.difficulty ? pill(item.difficulty) : null,
        waiting(item.lesson) ? ' · lesson is being written…' : '');
      const start = itemLink('Start', item.id, 'btn sm');
      start.setAttribute('aria-label', 'Start ' + item.title);
      return node('div', 'prep-row', dot('new'), node('div', '', node('b', '', item.title), meta), start);
    }));
  }

  function startReview(screen, start = 0) {
    const review = {ids: screen.overview.due.slice(start).map(item => item.id), index: 0};
    history.pushState({prepReview: review}, '', '#prep/review');
    return navigate('prep/review');
  }

  const learnedCount = entry => entry.learned + ' of ' + entry.total;

  function trackCard(track, onClick) {
    const learningCount = track.learned - track.mastered;
    const mastered = node('i', 'mastered');
    const learning = node('i', 'learning');
    mastered.style.width = (track.total ? track.mastered / track.total * 100 : 0) + '%';
    learning.style.width = (track.total ? learningCount / track.total * 100 : 0) + '%';
    const bar = node('span', 'prep-track-bar', mastered, learning);
    bar.setAttribute('aria-label', track.mastered + ' mastered, ' + learningCount + ' learning');
    const result = onClick ? button('', onClick, 'card prep-track prep-track-tab') : node('section', 'card prep-track');
    result.append(node(onClick ? 'span' : 'h3', 'prep-track-name', track.name),
      node(onClick ? 'span' : 'p', 'prep-num', String(track.learned),
        node('small', '', ' of ' + track.total, node('span', 'prep-track-word', ' learned'))), bar);
    return result;
  }

  function progressLegend(learn = false) {
    const states = [['mastered', 'Mastered'], ['learning', 'Learning'], ['due', 'Due for review']];
    if (learn) states.push(['new', 'Not started']);
    return node('div', learn ? 'prep-legend prep-learn-legend' : 'prep-legend',
      ...states.map(([state, label]) => node('span', '', learn ? dot(state) : node('i', state), label)));
  }

  function renderToday(screen) {
    const overview = screen.overview;
    const count = overview.due.length;
    const first = overview.next[0];
    const minutes = count * 3 + (first ? 15 : 0);
    let headline = 'You have finished the list.';
    let intro;
    let actions;
    if (count) {
      headline = count + (count === 1 ? ' review' : ' reviews') + (first ? ', then one new lesson' : '');
      intro = paragraph('Reviews come first. They are what makes it stick.', 'subtle');
      actions = node('div', 'actions prep-margin',
        button('Start session', () => startReview(screen), 'btn primary prep-lg'),
        node('span', 'subtle', 'First up: ' + overview.due[0].title));
    } else if (first) {
      headline = 'Nothing to review today. Learn one new thing.';
      actions = node('div', 'actions prep-margin', itemLink('Start: ' + first.title, first.id, 'btn primary prep-lg'));
    }
    const hero = node('section', 'card prep-hero', node('div', '',
      paragraph("TODAY'S SESSION · ABOUT " + minutes + ' MINUTES', 'prep-eyebrow'),
      title(headline), intro, actions), weekDots(overview));

    const learned = new Map(notebook.map(item => [item.id, item.learned_on]));
    const dueRows = overview.due.map((item, index) => {
      const meta = [trackLabel(item, overview), learnedAgo(learned.get(item.id), overview.today)].filter(Boolean).join(' · ');
      const rungs = node('span', 'prep-rungs',
        ...Array.from({length: 5}, (_, rung) => node('i', rung <= item.rung ? 'on' : '')));
      rungs.setAttribute('aria-label', 'Review rung ' + (item.rung + 1) + ' of 5');
      const row = node('button', 'prep-row prep-row-action', dot('due'),
        node('span', '', node('b', '', item.title), node('small', '', meta)), rungs);
      row.type = 'button';
      row.addEventListener('click', () => startReview(screen, index));
      return row;
    });
    const review = card(title('Review', count ? pill(count + ' due', 'warn') : null),
      count ? node('span', 'subtle', 'about 3 minutes each') : null,
      count ? node('div', 'prep-rows', ...dueRows)
        : paragraph('Nothing to review today. Reviews start the day after you learn something.', 'subtle'));
    const next = card(title('New for you'), overview.next.length > 1 ? node('span', 'subtle', 'pick one, or do them all') : null,
      first ? newRows(overview) : null);

    $('#prep-content').replaceChildren(hero, node('div', 'grid2 prep-grid2', review, next),
      node('div', 'prep-tracks prep-margin', ...overview.tracks.map(track => trackCard(track))), progressLegend());
  }

  function searchBox(label, placeholder, update) {
    const search = node('input', 'prep-search');
    search.type = 'search';
    search.placeholder = placeholder;
    search.setAttribute('aria-label', label);
    search.addEventListener('input', () => update(search.value.trim().toLowerCase()));
    return search;
  }

  function renderLearn(screen) {
    const overview = screen.overview;
    const nextIds = new Set(overview.next.map(item => item.id));
    const tracks = overview.tracks;
    const trackTabs = node('div', 'prep-tracks prep-track-tabs');
    trackTabs.setAttribute('role', 'group');
    trackTabs.setAttribute('aria-label', 'Track');
    const blurb = paragraph('', 'prep-learn-blurb');
    const panes = node('div', 'prep-learn-panes');
    const results = node('div');
    results.hidden = true;
    const search = searchBox('Find a topic', 'Find a topic: caching, two sum…', update);
    const tabButtons = tracks.map(track => trackCard(track, () => showTrack(track)));
    trackTabs.append(...tabButtons);

    function topicRow(item, index, where) {
      const isNext = nextIds.has(item.id);
      const number = node('span', 'prep-item-number', String(index + 1));
      number.setAttribute('aria-hidden', 'true');
      const topic = node('span', 'prep-item-title', node('b', '', item.title), where ? node('small', '', where) : null);
      const row = node('a', 'prep-row prep-learn-row prep-row-action' + (isNext ? ' next' : ''),
        number, dot(stateTone(item, overview.today)), topic, item.difficulty ? pill(item.difficulty) : null,
        node('span', 'prep-item-status', isNext ? 'Next up →' : itemStatus(item, overview.today)));
      row.href = itemHref(item.id);
      return row;
    }

    function topicCard(heading, count, aside, rows) {
      const header = node('div', 'prep-topics-head', title(heading), count ? pill(count) : null,
        node('span', 'subtle', aside));
      return node('section', 'card prep-topics', header, rows.length ? node('div', 'prep-rows', ...rows)
        : paragraph('No topics match your search.', 'subtle'));
    }

    function update(query) {
      panes.hidden = Boolean(query);
      results.hidden = !query;
      if (!query) {
        results.replaceChildren();
        return;
      }
      const rows = [];
      for (const track of tracks) {
        for (const group of track.groups) {
          for (const item of group.items) {
            if (item.title.toLowerCase().includes(query)) {
              rows.push(topicRow(item, rows.length, track.name + ' · ' + group.name));
            }
          }
        }
      }
      const heading = rows.length + (rows.length === 1 ? ' topic' : ' topics') + ' with “' + search.value.trim() + '”';
      const aside = 'in ' + tracks.length + (tracks.length === 1 ? ' track' : ' tracks');
      results.replaceChildren(topicCard(heading, null, aside, rows));
    }

    function showTrack(track) {
      learnTrackId = track.id;
      tabButtons.forEach((control, index) => select(control, tracks[index] === track));
      blurb.textContent = track.blurb;
      search.value = '';
      update('');

      const topics = node('div');
      const picker = node('select', 'prep-section-select');
      picker.setAttribute('aria-label', 'Section');
      const groups = track.groups;
      const sections = groups.map(group => {
        const segments = node('span', 'prep-segments',
          ...group.items.map(item => node('i', stateTone(item, overview.today))));
        segments.setAttribute('aria-hidden', 'true');
        const control = button('', () => showSection(group), 'prep-section-button');
        control.append(node('b', '', group.name), node('span', 'prep-section-count', learnedCount(group)), segments);
        return control;
      });
      picker.append(...groups.map(group => {
        const option = node('option', '', group.name + ' · ' + learnedCount(group));
        option.value = group.id;
        return option;
      }));
      picker.addEventListener('change', () => showSection(groups.find(group => group.id === picker.value)));
      const sectionCard = node('div', 'card prep-section-list', ...sections);
      panes.replaceChildren(node('div', '', sectionCard, picker), topics);

      function showSection(group) {
        if (!group) return;
        learnSections.set(track.id, group.id);
        picker.value = group.id;
        sections.forEach((control, index) => select(control, groups[index] === group));
        const aside = group.total === 1 ? '1 topic' : group.total + ' topics, in the order to learn them';
        topics.replaceChildren(topicCard(group.name, learnedCount(group), aside,
          group.items.map((item, index) => topicRow(item, index))));
      }

      const next = overview.next.find(item => item.track === track.id);
      showSection(groups.find(group => group.id === learnSections.get(track.id))
        || groups.find(group => group.id === next?.group) || groups[0]);
    }

    $('#prep-content').replaceChildren(trackTabs, node('div', 'prep-learn-intro', blurb, search), panes, results, progressLegend(true));
    const track = tracks.find(entry => entry.id === learnTrackId)
      || tracks.find(entry => entry.id === overview.next[0]?.track) || tracks[0];
    if (track) showTrack(track);
  }

  function highlight(code, language) {
    const fragment = document.createDocumentFragment();
    // Example code and older lessons do not say their language.
    const name = language ? language.toLowerCase() : /^\s*(?:SELECT|WITH|CREATE|INSERT|UPDATE)\b/i.test(code) ? 'sql' : '';
    const comment = comments.get(name);
    let last = 0;
    const pattern = comment && new RegExp('(?<comment>' + comment + ')|' + (name === 'css' ? cssTokens : tokens), 'gi');
    for (const match of pattern ? code.matchAll(pattern) : []) {
      const [text] = match;
      const {comment: isComment, string, variable, number, property, word} = match.groups;
      const end = match.index + text.length;
      // A name after a dot or an arrow is a member, such as node.val. In R a dot is part of the name, such as is.na.
      const member = /(?:[^.]\.|->)$/.test(code.slice(Math.max(match.index - 2, 0), match.index)) || name === 'r' && code[end] === '.';
      const type = isComment ? 'c' : string ? 's' : number ? 'n' : !name ? '' : variable ? 'v' : property ? 'k'
        : word && !member && keywords.has(comment === sqlComment ? word.toUpperCase() : word) ? 'k' : '';
      if (!type) continue;
      fragment.append(document.createTextNode(code.slice(last, match.index)), node('span', type, text));
      last = end;
    }
    fragment.append(document.createTextNode(code.slice(last)));
    return fragment;
  }

  function codeBlock(code, language) {
    const pre = node('pre', 'prep-code', node('code', '', highlight(code, language)));
    pre.tabIndex = 0;
    return pre;
  }

  function remember(body, heading = 'Remember') {
    const result = block(heading, list(body.key_points), paragraph(body.remember, 'prep-hook'));
    result.classList.add('prep-remember');
    return result;
  }

  function resources(item) {
    const links = item.links.watch.filter(entry => isSafeLink(entry.url))
      .map(entry => link('Watch: ' + entry.label + ' ↗', entry.url, 'btn' + (isCoding(item) ? '' : ' sm'), true));
    if (item.links.leetcode && isSafeLink(item.links.leetcode)) {
      links.unshift(link('Solve it on LeetCode ↗', item.links.leetcode, 'btn primary', true));
    }
    return node('div', 'actions', ...links);
  }

  function codingLesson(item, body) {
    const language = item.lesson.language;
    const task = block('The task', paragraph(body.summary), node('div', 'prep-margin', resources(item)));
    const hints = body.hints.map((hint, index) => {
      const trigger = node('button', 'prep-hint', node('span', '', 'Hint ' + (index + 1)), node('span', '', 'Show hint'));
      trigger.type = 'button';
      trigger.disabled = index !== 0;
      trigger.setAttribute('aria-expanded', 'false');
      return trigger;
    });
    hints.forEach((trigger, index) => trigger.addEventListener('click', () => {
      if (trigger.disabled || trigger.getAttribute('aria-expanded') === 'true') return;
      const revealed = node('div', 'prep-hint revealed',
        node('span', '', 'Hint ' + (index + 1)), paragraph(body.hints[index]));
      trigger.replaceWith(revealed);
      if (hints[index + 1]) {
        hints[index + 1].disabled = false;
        hints[index + 1].focus();
      } else {
        revealed.tabIndex = -1;
        revealed.focus();
      }
    }));
    const hintCard = block('Stuck? Open one hint at a time', node('div', 'prep-hints', ...hints));
    const solutionTitle = title(['Solution', language].filter(Boolean).join(' · '));
    const copy = button('Copy', async () => {
      try {
        await navigator.clipboard.writeText(body.solution);
        copy.textContent = 'Copied';
      } catch (failure) {
        error('Could not copy the solution. ' + failure.message);
      }
    }, 'btn sm ghost');
    const solution = node('section', 'card prep-block', node('div', 'prep-code-head', solutionTitle, copy),
      codeBlock(body.solution, language));
    const fact = (label, value) => node('div', 'prep-fact', node('small', '', label), node('b', '', value));
    const details = [
      block('Approach', paragraph(body.brute_force, 'subtle'), list(body.steps, 'prep-steps prep-margin', 'ol')),
      solution, block('Walkthrough', paragraph(body.walkthrough)),
      block('Cost', node('div', 'prep-facts', fact('Time', body.complexity.time), fact('Space', body.complexity.space)),
        paragraph(body.complexity.why, 'subtle prep-margin')),
      block('Common mistakes', list(body.mistakes)),
      block('Follow-up questions', list(body.variations)),
      block('Say it in the interview', paragraph(body.say_it, 'prep-say prep-copy')),
      remember(body),
    ];
    if (item.progress) return [task, hintCard, ...details];
    const show = button('Show the solution', () => {
      gate.replaceWith(...details);
      const heading = details[0].firstChild;
      heading.tabIndex = -1;
      heading.focus();
    });
    const gate = node('div', 'prep-gate', node('span', '', 'Try it yourself first. The solution stays hidden until you ask for it.'), show);
    return [task, hintCard, gate];
  }

  function conceptLesson(body) {
    const flow = body.flow.map((entry, index) => node('div', 'prep-flow-step',
      node('em', '', String(index + 1)), node('b', '', entry.step), node('small', '', entry.detail)));
    const sections = body.sections.flatMap(entry => [node('h3', '', entry.heading), paragraph(entry.body)]);
    const columns = ['Option', 'Good for', 'Costs'];
    const table = node('table', 'prep-tradeoffs',
      node('thead', '', node('tr', '', ...columns.map(label => node('th', '', label)))),
      node('tbody', '', ...body.tradeoffs.map(entry => node('tr', '',
        ...[entry.option, entry.good, entry.cost].map((value, index) => {
          const cell = node('td', '', value);
          cell.dataset.label = columns[index];
          return cell;
        })))));
    const questions = body.questions.map(entry => node('details', 'prep-qa',
      node('summary', '', entry.q), paragraph(entry.a)));
    const terms = body.terms.flatMap(entry => [node('dt', '', entry.term), node('dd', '', entry.meaning)]);
    const example = body.example;
    return [
      block('Why it matters', paragraph(body.why)),
      block('Picture it', node('div', 'prep-flow', ...flow)),
      block('How it works', node('div', 'prep-sections', ...sections)),
      block('Example', node('div', 'prep-sections', node('h3', '', example.title), paragraph(example.body),
        example.code ? codeBlock(example.code) : null)),
      block('Choices you may have to defend', table),
      block('Common mistakes', list(body.mistakes)),
      block('Interview questions · answer first, then open', ...questions),
      block('Key terms', node('dl', 'prep-terms', ...terms)),
      remember(body),
    ];
  }

  function rewrite(screen, item) {
    return async event => {
      const trigger = event.currentTarget;
      if (trigger.disabled) return;
      trigger.disabled = true;
      error();
      try {
        await request(itemPath(item.id) + '/lesson', 'POST', {});
        if (active === screen) await loadLesson(screen, item.id, false);
      } catch (failure) {
        if (active === screen) error(failure.message);
        trigger.disabled = false;
      }
    };
  }

  function attribution(screen, item) {
    const retry = rewrite(screen, item);
    const control = node('span', 'actions');
    function reset() {
      control.replaceChildren(button('Write this lesson again', confirm, 'btn sm ghost'));
    }
    function confirm() {
      const yes = button('Yes', retry, 'btn sm');
      control.replaceChildren(node('span', 'subtle', 'Write again?'), yes, button('No', reset, 'btn sm ghost'));
      yes.focus();
    }
    reset();
    // The day in the browser's zone: the saved instant's own first ten characters are the day in UTC.
    const written = item.lesson.generated_at && new Date(item.lesson.generated_at);
    const date = written && [written.getFullYear(), written.getMonth() + 1, written.getDate()]
      .map(part => String(part).padStart(2, '0')).join('-');
    const text = 'Written by AI' + (date ? ' on ' + formatDate(date) : '') + '.' +
      (item.links.leetcode ? " LeetCode's judge is the final check." : '');
    return node('div', 'prep-crumbs', paragraph(text, 'subtle'), control);
  }

  function noteEditor(screen, item) {
    const field = node('textarea');
    field.id = 'prep-note';
    field.maxLength = 20000;
    field.value = item.note;
    field.placeholder = 'Write what you want to remember in your own words. Saved to your notebook.';
    const status = node('span', 'subtle');
    status.setAttribute('role', 'status');
    const label = node('label', '', 'My note');
    label.htmlFor = field.id;
    let timer;
    let submitted = item.note;
    let revision = 0;

    function save() {
      clearTimeout(timer);
      const note = field.value;
      if (note === submitted) return;
      submitted = note;
      const version = ++revision;
      const pending = (noteWrites.get(item.id) || Promise.resolve()).then(() =>
        request(itemPath(item.id) + '/note', 'PUT', {note}));
      const settled = pending.then(() => {
        if (version === revision && field.value === note) status.textContent = 'Saved';
      }, () => {
        if (version === revision) {
          submitted = null;
          status.textContent = 'Could not save. Leave the field to retry.';
        }
      });
      noteWrites.set(item.id, settled);
      settled.then(() => {
        if (noteWrites.get(item.id) === settled) noteWrites.delete(item.id);
      });
    }

    field.addEventListener('input', () => {
      status.textContent = '';
      clearTimeout(timer);
      timer = setTimeout(save, 1000);
    });
    field.addEventListener('blur', save);
    screen.flushNote = save;
    return node('section', 'card prep-block', node('div', 'prep-code-head', title(label), status), field);
  }

  function when(due, today) {
    const days = daysUntil(due, today);
    return days === 0 ? 'today' : days === 1 ? 'tomorrow' : 'in ' + days + ' days';
  }

  function rateBar(screen, item, onRated, remaining = null) {
    const review = remaining !== null;
    const bar = node('div', 'prep-ratebar');
    const feedback = paragraph('', 'error');
    feedback.setAttribute('role', 'alert');
    feedback.hidden = true;
    const controls = node('div', 'prep-rate');
    const buttons = [];
    let saving = false;

    async function rate(rating) {
      if (saving) return;
      saving = true;
      feedback.hidden = true;
      for (const control of buttons) control.disabled = true;
      screen.flushNote?.();
      let result;
      try {
        result = await request(itemPath(item.id) + '/rating', 'POST', {rating});
      } catch (failure) {
        feedback.textContent = failure.message;
        feedback.hidden = false;
        saving = false;
        for (const control of buttons) control.disabled = false;
        return;
      }
      if (active !== screen) return;
      if (onRated) {
        await onRated();
      } else {
        const next = result.next;
        const due = result.progress.due;
        bar.replaceChildren(node('p', '', due ? 'Saved. Next review: ' + when(due, screen.overview.today) + '.' : 'Saved. Mastered.'),
          node('div', 'actions', next ? itemLink('Next: ' + next.title, next.id, 'btn primary') : null,
            link('Back to Today', '#prep', 'btn')));
        bar.setAttribute('role', 'status');
        const nextAction = bar.lastChild.firstChild;
        nextAction.focus();
      }
    }

    for (const [rating, label] of Object.entries(ratings)) {
      const outcome = item.outcomes[rating];
      const subtitle = outcome.mastered ? 'mastered' : (rating === 'good' ? 'review ' : 'again ') +
        when(outcome.due, screen.overview.today);
      const control = button(label, () => rate(rating), rating === 'good' ? 'good' : '');
      control.dataset.rating = rating;
      control.append(node('small', '', subtitle));
      buttons.push(control);
      controls.append(control);
    }
    const prompt = review ? 'How well did you remember it?' : 'How did it go?';
    const help = review ? (remaining === 0 ? 'Last review in this session.'
      : remaining + ' more ' + (remaining === 1 ? 'review' : 'reviews') + ' after this one.')
      : 'Your answer decides when you see this again.';
    bar.append(node('div', '', node('b', '', prompt), node('span', 'subtle', help)), controls, feedback);
    if (!item.progress) {
      const skip = button('I already know this: skip it', () => rate('known'), 'prep-skip');
      skip.dataset.rating = 'known';
      buttons.push(skip);
      bar.append(skip);
    }
    return bar;
  }

  function renderLesson(screen, item, focus) {
    screen.flushNote?.();
    screen.flushNote = null;
    const coding = isCoding(item);
    const group = groupFor(screen.overview, item);
    const position = group?.items.findIndex(entry => entry.id === item.id) ?? -1;
    const back = link('← Back', '#' + screen.back, 'btn sm ghost');
    if (history.state?.prepBack) back.addEventListener('click', event => {
      event.preventDefault();
      history.back();
    });
    const crumbs = node('div', 'prep-crumbs', back,
      item.track_name ? node('span', '', item.track_name) : null, item.track_name ? '/' : null,
      node('span', '', item.group_name),
      position >= 0 ? node('span', 'prep-spacer', position + 1 + ' of ' + group.total + ' in this group') : null);
    const body = item.lesson.body;
    const heading = node('h1', '', item.title);
    heading.tabIndex = -1;
    const chips = node('div', 'prep-chips', item.difficulty ? pill(item.difficulty) : null,
      body?.pattern ? pill(body.pattern) : null, item.lesson.language ? pill(item.lesson.language) : null,
      !body && !coding ? pill(item.group_name) : null);
    const header = node('header', 'prep-lesson-title', heading, chips.children.length ? chips : null,
      body?.one_liner ? paragraph(body.one_liner, 'prep-oneliner') : null, !coding || !body ? resources(item) : null);
    const lesson = node('div', 'prep-lesson prep-stack', crumbs, header);
    if (body && item.lesson.error) {
      lesson.append(node('div', 'prep-gate', paragraph('A new version could not be written: ' + item.lesson.error +
        ' This is the earlier version.'), button('Try again', rewrite(screen, item), 'btn sm')));
    }
    if (body) {
      lesson.append(...(coding ? codingLesson(item, body) : conceptLesson(body)), attribution(screen, item));
    } else if (item.lesson.status === 'failed') {
      lesson.append(node('div', 'card actions', paragraph(item.lesson.error || 'Writing failed.'),
        button('Retry', rewrite(screen, item))));
    } else {
      const writing = paragraph('Your AI tool is writing this lesson. It usually takes about a minute.', 'card');
      writing.setAttribute('role', 'status');
      lesson.append(writing);
    }
    if (body || !waiting(item.lesson.status)) {
      lesson.append(noteEditor(screen, item), rateBar(screen, item));
    }
    $('#prep-content').replaceChildren(lesson);
    if (focus) heading.focus();
  }

  async function loadLesson(screen, id, initial, polling = false) {
    try {
      await noteWrites.get(id);
      const item = await request(itemPath(id));
      if (active !== screen) return;
      const pending = waiting(item.lesson.status);
      if (!polling || !pending || !screen.lessonPending) {
        const keepFocus = polling && document.activeElement === $('#prep-content h1');
        renderLesson(screen, item, initial || keepFocus);
      }
      screen.lessonPending = pending;
      if (pending) screen.poll = setTimeout(() => loadLesson(screen, id, false, true), 3000);
      error();
    } catch (failure) {
      if (active !== screen) return;
      if (initial) throw failure;
      screen.poll = setTimeout(() => loadLesson(screen, id, false, true), 3000);
      error(failure.message);
    }
  }

  async function renderReview(screen) {
    const session = screen.session;
    const id = session.ids[session.index];
    if (!id) {
      const overview = await request('/overview');
      if (active !== screen) return;
      const summary = card(title('Session done · ' + session.index + ' reviewed'), null,
        overview.next.length ? node('h3', '', 'Learn something new') : null, newRows(overview),
        link('Back to Today', '#prep', 'btn prep-margin'));
      $('#prep-content').replaceChildren(node('div', 'prep-review', summary));
      const heading = summary.firstChild.firstChild;
      heading.tabIndex = -1;
      heading.focus();
      return;
    }
    const item = await request(itemPath(id));
    if (active !== screen) return;
    const body = item.lesson.status === 'ready' ? item.lesson.body : null;
    const total = session.ids.length;
    const crumbs = node('div', 'prep-crumbs', link('← Stop', '#prep', 'btn sm ghost'),
      node('span', '', 'Review ' + (session.index + 1) + ' of ' + total),
      node('span', 'prep-spacer', [item.title, learnedAgo(item.progress?.learned_on, screen.overview.today, true)].filter(Boolean).join(' · ')));
    const fill = node('i');
    fill.style.width = (session.index + 1) / total * 100 + '%';
    const line = node('div', 'prep-progressline', fill);
    const recall = block('Answer from memory', body?.recall.length ? list(body.recall, 'prep-recall', 'ol')
      : paragraph('Recall what you can about this topic.'));
    const show = button('Show the card', reveal, 'btn primary prep-lg');
    const prompt = node('div', 'prep-center prep-margin', show,
      paragraph('Say your answers aloud first. It works better than reading.', 'subtle prep-margin'));
    recall.append(prompt);
    const review = node('div', 'prep-review prep-stack', crumbs, line, recall);
    const bar = rateBar(screen, item, async () => {
      const next = {ids: session.ids, index: session.index + 1};
      screen.session = next;
      history.replaceState({prepReview: next}, '');
      await showReview(screen);
    }, total - session.index - 1);
    function reveal() {
      const card = body ? remember(body, item.title + ' · your card') : block(item.title + ' · your card');
      const headline = body?.one_liner || body?.pattern;
      if (headline) card.firstChild.after(paragraph(headline, 'prep-card-headline'));
      if (isCoding(item) && body?.solution) card.append(codeBlock(body.solution, item.lesson.language));
      card.append(node('p', 'prep-margin', itemLink('Open the full lesson', item.id)));
      prompt.remove();
      review.append(card, bar);
      const heading = card.firstChild;
      heading.tabIndex = -1;
      heading.focus();
    }
    $('#prep-content').replaceChildren(review);
    const heading = recall.firstChild;
    heading.tabIndex = -1;
    heading.focus();
  }

  async function showReview(screen) {
    error();
    $('#prep-content').replaceChildren(paragraph('Loading review…', 'subtle'));
    try {
      await renderReview(screen);
    } catch (failure) {
      if (active !== screen) return;
      error(failure.message);
      $('#prep-content').replaceChildren(button('Retry', () => showReview(screen)), link('← Stop', '#prep', 'btn sm ghost'));
    }
  }

  function notebookCard(item, overview) {
    const text = itemStatus(item, overview.today);
    const tone = {mastered: 'ok', due: 'warn', learning: 'info'}[stateTone(item, overview.today)];
    const heading = node('h3', '', itemLink(item.title, item.id, 'prep-card-link'));
    const footer = node('footer', '', node('span', '', item.learned_on ? 'Learned ' + shortDate(item.learned_on) : ''),
      text ? pill(text[0].toUpperCase() + text.slice(1), tone) : null);
    return node('article', 'card prep-nb-card',
      node('div', 'prep-chips', pill([trackLabel(item, overview), item.group_name].filter(Boolean).join(' · '))), heading,
      item.headline ? paragraph(item.headline, 'prep-card-headline prep-copy') : null,
      item.key_points.length ? list(item.key_points) : null, item.remember ? paragraph(item.remember, 'prep-hook prep-copy') : null,
      item.code ? codeBlock(item.code, item.language) : null,
      item.note ? paragraph('My note: ' + item.note, 'prep-mine prep-copy') : null, footer);
  }

  function legacyCard(item) {
    const meta = [item.topic, item.difficulty, item.needs_review ? 'Needs review' : '',
      item.confidence ? 'Confidence ' + item.confidence + '/5' : ''].filter(Boolean);
    const links = [['Problem', item.problem_url], ['Solution / notes', item.solution_url], ['Resource', item.resource_url]]
      .filter(([, url]) => url && isSafeLink(url)).map(([label, url]) => link(label, url, '', true));
    const edit = link('Edit', '#prep/notebook', 'prep-legacy-edit');
    edit.setAttribute('aria-label', 'Edit ' + item.name);
    edit.addEventListener('click', event => {
      event.preventDefault();
      openActivity(item.kind, item);
    });
    return node('article', 'card prep-nb-card', node('div', 'prep-chips', pill('My note')),
      node('h3', '', item.name), meta.length ? paragraph(meta.join(' · '), 'prep-card-headline') : null,
      ...[item.note, item.notes, item.reflection].filter(Boolean).map(text => paragraph(text, 'prep-mine prep-copy')),
      links.length ? node('div', 'actions', ...links) : null,
      node('footer', '', node('span', '', formatDate(item.date)), edit));
  }

  function renderNotebook(screen) {
    const overview = screen.overview;
    const filters = [['all', 'All'], ...overview.tracks.map(track => [track.id, track.name]),
      ['manual', 'My notes']];
    const grid = node('div', 'prep-nb-grid');
    const message = node('div');
    let filter = 'all';
    let query = '';
    const controls = filters.map(([key, label]) => button(label, () => {
      filter = key;
      update();
    }, ''));
    function update() {
      const entries = notebook.map(item => ({
        key: item.track, text: [item.title, item.headline, ...item.key_points, item.note],
        render: () => notebookCard(item, overview),
      })).concat(manual.map(item => ({
        key: 'manual', text: [item.name, item.note, item.notes, item.reflection], render: () => legacyCard(item),
      })));
      const matches = entries.filter(entry => entry.text.some(value => value?.toLowerCase().includes(query)));
      filters.forEach(([key, label], index) => {
        const total = matches.filter(entry => key === 'all' || entry.key === key).length;
        controls[index].replaceChildren(label, node('span', 'tab-count', String(total)));
        select(controls[index], key === filter);
      });
      const shown = matches.filter(entry => filter === 'all' || entry.key === filter);
      grid.replaceChildren(...shown.map(entry => entry.render()));
      const empty = entries.length === 0;
      message.replaceChildren(...(shown.length ? [] : [
        paragraph(empty ? 'Your notebook is empty. Finish your first lesson and it lands here.' : 'No cards match your search.', 'subtle'),
        ...(empty ? [link('Back to Today', '#prep', 'btn prep-margin')] : []),
      ]));
    }
    const search = searchBox('Search your notebook', 'Search your notebook', value => {
      query = value;
      update();
    });
    const segment = node('div', 'seg', ...controls);
    segment.setAttribute('role', 'group');
    segment.setAttribute('aria-label', 'Filter notebook cards');
    const tools = node('div', 'prep-tools', search, segment, button('Add a note', () => openActivity('system_design')),
      button('Print', () => window.print()));
    $('#prep-content').replaceChildren(tools, message, grid);
    screen.refreshNotebook = update;
    update();
  }

  async function navigate(route) {
    if ((!active && !route) || active?.route === route) return;
    const previous = active?.route;
    clearTimeout(active?.poll);
    active?.flushNote?.();
    active = null;
    if (!route) return;
    const match = /^prep\/item\/([a-z0-9-]+)$/.exec(route);
    if (!(route in tabs) && !match && route !== 'prep/review') {
      location.replace('#prep');
      return;
    }

    const screen = {route, back: history.state?.prepBack || 'prep'};
    if (match && !history.state?.prepBack && (previous in tabs || previous === 'prep/review')) {
      screen.back = previous;
      history.replaceState({prepBack: previous}, '');
    }
    active = screen;
    heading(screen);
    error();
    const loading = paragraph('Loading Prep…', 'subtle');
    loading.setAttribute('role', 'status');
    $('#prep-content').replaceChildren(loading);
    try {
      const loadCards = route in tabs;
      const [overview, cards] = await Promise.all([
        request('/overview'),
        loadCards ? request('/notebook').catch(failure => {
          if (route === 'prep/notebook') throw failure;
          return null;
        }) : null,
      ]);
      if (active !== screen) return;
      screen.overview = overview;
      if (cards) notebook = cards.cards;
      updateCount();
      heading(screen);
      if (match) {
        await loadLesson(screen, match[1], true);
      } else if (route === 'prep/review') {
        screen.session = history.state?.prepReview || {ids: overview.due.map(item => item.id), index: 0};
        history.replaceState({prepReview: screen.session}, '');
        await showReview(screen);
      } else if (route === 'prep/learn') {
        renderLearn(screen);
      } else if (route === 'prep/notebook') {
        renderNotebook(screen);
      } else {
        renderToday(screen);
      }
    } catch (failure) {
      if (active !== screen) return;
      error(failure.message);
      $('#prep-content').replaceChildren(button('Retry', () => {
        active = null;
        return navigate(route);
      }));
    }
  }

  for (const tab of document.querySelectorAll('#prep-tabs button')) {
    tab.addEventListener('click', () => { location.hash = '#' + tab.dataset.prepTab; });
  }
  return {navigate, setActivities};
})();


/* The set-up page of a new user and the tabs of Settings. Each pane is built once and moves to the page that shows it. */
const Settings = (() => {
  const tabs = [['you', 'You'], ['role', 'Role'], ['where', 'Where'], ['cv', 'Résumé'], ['writing', 'Writing'], ['ai', 'AI'], ['search', 'Job search']];
  const steps = [['ai', 'AI tool'], ['cv', 'Résumé'], ['role', 'Role'], ['where', 'Where'], ['sources', 'Job sites']];
  const taskTexts = [
    ['generation', 'Writing', 'Résumés, letters, answers, the fact sheet'],
    ['audit', 'Checking', 'The fact check of every draft'],
    ['ranking', 'Ranking', "Scoring the day's new jobs"]
  ];
  const levels = [['junior', 'Junior'], ['mid', 'Mid'], ['senior', 'Senior'], ['lead', 'Lead']];
  const efforts = ['low', 'medium', 'high', 'xhigh', 'max'];
  const maxResumeBytes = 1_400_000;
  const maxLinks = 4;
  const maxAccounts = 8;  // The two built-in tools and six more.
  // The built-in tools by kind: the program, and the page that says how to install it.
  const builtIn = {
    claude: ['claude', 'https://code.claude.com/docs/en/setup'],
    codex: ['codex', 'https://developers.openai.com/codex/cli']
  };

  /* Text and rules */

  const listText = items => items.length < 2 ? items.join('') : items.slice(0, -1).join(', ') + ' and ' + items.at(-1);

  // "in the United Kingdom", and "in Portugal".
  const placeText = name => /^(United|Bahamas|Gambia|Maldives|Netherlands|Philippines|Seychelles|Comoros|British|Isle|\w+ (African )?Republic|Democratic)|(Islands|Territor(y|ies))$/.test(name)
    ? 'the ' + name : name;

  // What the search does with the values of the Where pane. A part inside a list is shown in bold.
  function whereSentence(area, places) {
    if (!places.has(area.country)) return ['Choose your home country. The search starts from there.'];
    const name = code => placeText(places.get(code)?.name || code);
    const holds = code => places.get(code)?.countries || [code];
    const free = new Set([area.country, ...area.visa_free.flatMap(holds)]);
    const noVisa = area.visa_free.filter(code => code !== area.country).map(name);
    const visa = area.look_in.filter(code => holds(code).some(country => !free.has(country)))
      .map(code => (holds(code).some(country => free.has(country)) ? 'the rest of ' : '') + name(code));
    return [
      'You live in ', [area.cities.length ? listText(area.cities) + ', ' + places.get(area.country).name : name(area.country)],
      ...(noVisa.length ? [' and can work without a visa in ', [listText(noVisa)]] : []), '. ',
      ...(visa.length ? ['The search also looks in ', [listText(visa)], ' and keeps the jobs there that sponsor a visa.']
        : [noVisa.length ? 'The search stays inside those places.' : 'The search stays inside that country.'])
    ];
  }

  // The résumé fills in what the user left empty and never replaces what they typed.
  function withSuggestions(profile, suggested) {
    const filled = {...profile};
    for (const key of ['name', 'email', 'phone', 'city', 'country']) if (!profile[key]) filled[key] = suggested[key] || '';
    if (!profile.links.length) filled.links = suggested.links || [];
    return filled;
  }

  const same = (one, other) => JSON.stringify(one) === JSON.stringify(other);

  // The server names a language in small letters. The page shows a capital and sends the name back as it is.
  const languageText = name => name.replace(/(^|[ -])\p{L}/gu, letter => letter.toUpperCase());

  function resumeProblem({name, type, size}) {
    if (type !== 'application/pdf' && !/\.pdf$/i.test(name)) return 'The résumé must be a PDF file.';
    if (size > maxResumeBytes) return `The résumé must be at most 1.4 MB. This file has ${(size / 1_000_000).toFixed(1)} MB.`;
    return '';
  }

  const firstOpenStep = setup => ['cv', 'role', 'where'].find(part => !setup[part]) || 'sources';

  // The app runs a custom command without a shell, so the page splits the line into its arguments. Quotes keep a space.
  const commandParts = line => (line.match(/(?:"[^"]*"|'[^']*'|\S)+/g) || []).map(part => part.replace(/"([^"]*)"|'([^']*)'/g, '$1$2'));
  const commandLine = parts => parts.map(part => !/[\s"']/.test(part) && part ? part : part.includes('"') ? `'${part}'` : `"${part}"`).join(' ');

  // The same name that render_materials.py gives a finished résumé.
  const resumeName = name => [name.trim().replace(/ +/g, '-').replace(/[^\p{L}\p{N}-]/gu, ''), 'resume.pdf'].filter(Boolean).join('-');

  function dayText(moment) {
    const date = new Date(moment), today = new Date();
    return date.toDateString() === today.toDateString() ? 'today'
      : 'on ' + date.toLocaleDateString('en-GB', {day: 'numeric', month: 'short', year: 'numeric'});
  }

  /* Building blocks */

  function make(tag, classes, ...children) {
    const node = element(tag, classes);
    node.append(...children);
    return node;
  }

  const note = (text, classes = '') => element('p', ('subtle ' + classes).trim(), text);

  function button(label, classes, action) {
    const node = element('button', classes, label);
    node.type = 'button';
    node.addEventListener('click', action);
    return node;
  }

  function input(options) {
    return Object.assign(element('input', 'set-input'), {type: 'text', autocomplete: 'off'}, options);
  }

  const field = (label, control) => make('label', 'set-field', element('span', '', label), control);

  function group(label, ...controls) {
    const node = make('div', 'set-field', element('span', '', label), ...controls);
    node.setAttribute('role', 'group');
    node.setAttribute('aria-label', label);
    return node;
  }

  function alertLine() {
    const node = element('p', 'error');
    node.setAttribute('role', 'alert');
    node.hidden = true;
    return node;
  }

  function say(node, message) {
    linkSettings(node, message).hidden = !message;
  }

  async function copy(node) {
    try {
      await navigator.clipboard.writeText(node.textContent);
      toast('Copied.');
    } catch {
      getSelection().selectAllChildren(node);
      toast('Press ⌘C to copy.');
    }
  }

  // The arrow of the app's mark. icon() of jobs.js is not there yet when a pane is built at the start.
  function arrow() {
    const [svg, use] = ['svg', 'use'].map(tag => document.createElementNS('http://www.w3.org/2000/svg', tag));
    svg.setAttribute('class', 'i');
    use.setAttribute('href', '#i-arrow');
    svg.append(use);
    return svg;
  }

  function heading(title, ...right) {
    return make('div', 'card-h', element('h2', '', title), ...right);
  }

  // On the set-up page and on the Job search tab. The button of Matches owns the dialog and loads its links.
  function linkedInCard() {
    return make('div', 'card', heading('LinkedIn', element('span', 'pill mute', 'Search links')),
      make('div', 'set-stack',
        element('p', '', 'The app builds LinkedIn searches for your role and your places. Open one, then paste a job you like into the app. These searches open on LinkedIn, and you look through the results yourself.'),
        button('Open LinkedIn searches', 'btn', () => $('#jobs-linkedin-open').click())));
  }

  function segment(label, choices, pick) {
    const items = choices.map(([value, text]) => [value, button(text, '', () => pick(value))]);
    const node = make('div', 'seg', ...items.map(([, item]) => item));
    node.setAttribute('role', 'group');
    node.setAttribute('aria-label', label);
    return {node, show(value) {
      for (const [own, item] of items) {
        item.classList.toggle('on', own === value);
        item.setAttribute('aria-pressed', String(own === value));
      }
    }};
  }

  function toggle(label, change) {
    const node = button('', 'set-switch', () => change(node.getAttribute('aria-checked') !== 'true'));
    node.setAttribute('role', 'switch');
    node.setAttribute('aria-label', label);
    node.setAttribute('aria-checked', 'false');
    return node;
  }

  // Values shown as chips, with the control that adds one at the end. That control stays in the page and keeps the focus.
  function chipRow({add, name = value => value, fixed = () => '', changed}) {
    const node = element('div', 'chips');
    let values = [];
    const draw = () => {
      const focused = document.activeElement === add;
      const chips = values.filter(value => name(value)).map(value => {
        const remove = button('×', '', () => { values = values.filter(other => other !== value); draw(); changed(); add.focus(); });
        remove.setAttribute('aria-label', 'Remove ' + name(value));
        return make('span', 'chip set-chip on', name(value), remove);
      });
      node.replaceChildren(...(fixed() ? [element('span', 'chip set-chip info', fixed())] : []), ...chips, add);
      if (focused) add.focus();
    };
    const has = value => values.some(other => other.toLowerCase() === value.toLowerCase());
    return {
      node, draw, has,
      values: () => values,
      show(next) { values = [...next]; draw(); },
      put(value) { if (value && !has(value)) values = [...values, value]; draw(); changed(); }
    };
  }

  // Chips that the user types. Text that waits for Enter counts as a value too, so a save cannot lose it.
  function typedChips(label, placeholder, changed, maxLength) {
    const add = input({placeholder, maxLength});
    add.setAttribute('aria-label', label);
    const row = chipRow({add, changed});
    add.addEventListener('keydown', event => {
      if (event.key !== 'Enter' || event.isComposing) return;
      event.preventDefault();
      const value = add.value.trim();
      add.value = '';
      if (value) row.put(value);
    });
    return {
      ...row,
      values() { const typed = add.value.trim(); return typed && !row.has(typed) ? [...row.values(), typed] : row.values(); },
      show(next) { add.value = ''; row.show(next); }
    };
  }

  // Chips from a fixed list of [value, text]. `rest` leaves out what makes no sense to add.
  function pickedChips(label, choices, changed, {fixed, rest = () => true} = {}) {
    const names = new Map(choices), add = element('select', 'set-input set-pick');
    add.setAttribute('aria-label', label);
    const offer = () => {
      const open = choices.filter(([value]) => !row.has(value) && rest(value));
      add.replaceChildren(new Option('+ Add', ''), ...open.map(([value, text]) => new Option(text, value)));
      add.value = '';
    };
    const row = chipRow({add, fixed, changed() { offer(); changed(); }, name: value => rest(value) ? names.get(value) || value : ''});
    add.addEventListener('change', () => row.put(add.value));
    return {...row, draw() { offer(); row.draw(); }, show(next) { row.show(next); offer(); }};
  }

  const send = (method, path, body) => api(path, {method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
  const wait = time => new Promise(resolve => setTimeout(resolve, time));

  // A form that shows one saved object. Values that were changed and not saved are never replaced by a newer answer.
  function follow(path, read, fill, draw = () => {}) {
    let kept;
    const now = () => JSON.stringify(read());
    const form = {
      read,
      show(value) { fill(value); kept = now(); draw(); },
      dirty: () => now() !== kept,
      saved: () => JSON.parse(kept),
      update(value) { if (!form.dirty()) form.show(value); },
      async save() {
        const sent = now(), answer = await send('PUT', path, JSON.parse(sent));
        if (now() === sent) form.show(answer);
        else { kept = sent; draw(); }
        await loadSetup();
        if (path === '/api/role' || path === '/api/location') announce();
      }
    };
    return form;
  }

  // Tells the job list and the search criteria that a setting of the search changed.
  const announce = () => document.dispatchEvent(new Event('settings-saved'));

  // The Save button of a Settings tab, with what came of it next to it. The set-up page saves with the button of its own.
  function saveRow(label, save) {
    const saved = element('span', 'set-saved'), problem = alertLine();
    saved.setAttribute('role', 'status');
    const node = button(label, 'btn primary', async () => {
      node.disabled = true;
      saved.textContent = '';
      say(problem, '');
      try {
        await save();
        saved.textContent = 'Saved';
        setTimeout(() => { saved.textContent = ''; }, 3000);
      } catch (error) { say(problem, error.message); }
      finally { node.disabled = false; }
    });
    return make('div', 'set-foot only-settings', node, saved, problem);
  }

  // A link to a Settings tab. The set-up page opens its own step for it instead.
  function tabLink(id, text) {
    const link = element('a', '', text);
    link.href = '#settings/' + id;
    link.addEventListener('click', event => {
      if (host !== 'setup' || !steps.some(([other]) => other === id)) return;
      event.preventDefault();
      showStep(id);
    });
    return link;
  }

  /* What the server said last */

  let setup, unanswered = false, inSetup = false, host = '', step, tab, working = false;
  let presets, aiNames, options;
  let ai, aiStatus, checking, nextCheck, missed = 0, statusProblem = '';
  let sources, sourceSaves = Promise.resolve(), waitingSaves = 0, endedSaves = 0, sourcesSaved = false;
  const panes = {}, switches = [];

  async function loadSetup() {
    try { setup = await api('/api/setup'); }
    catch { return; }  // The ticks and the line on Home stay as they were.
    drawSetup();
    drawHomeLine();
  }

  // True or false when the tool answered, and undefined while that is not known: a check that is running, failed or
  // timed out says nothing about the tool. The answer has no field for it, only these two sentences of providers.py.
  const noAnswer = /(did not respond|could not be checked)\.$/;
  function ready(id) {
    const account = ai?.config.accounts[id], state = aiStatus?.[id];
    if (account && !account.enabled) return false;
    if (!account || !state || noAnswer.test(state.detail)) return undefined;
    return state.found && state.signed_in !== false;
  }

  // A command of the user has no page about installing it, so it is never "not on this computer".
  const notFound = id => ai.config.accounts[id].kind !== 'custom' && aiStatus?.[id]?.found === false && !noAnswer.test(aiStatus[id].detail);
  const signingIn = id => Boolean(aiStatus?.[id]?.signing_in && !aiStatus[id].signed_in);
  const anySigningIn = () => Object.keys(aiStatus || {}).some(signingIn);
  // The tool that the Writing task is set to. It reads the résumé too.
  const writerReady = () => ready(ai?.config.tasks.generation);
  const writerLabel = () => ai ? ai.config.accounts[ai.config.tasks.generation].label : 'Your AI tool';
  // A tool that is ready while the one for Writing is not. The set-up page switches to it, Settings only offers it.
  const readyInstead = () => writerReady() === false ? Object.keys(ai.config.accounts).find(ready) : undefined;

  // One after the other: each save sends the whole object, so two at once would undo each other.
  let lastTurn = Promise.resolve();
  function inTurn(action) {
    const result = lastTurn.then(action);
    lastTurn = result.catch(() => {});
    return result;
  }

  async function putAI(change) {
    const config = structuredClone(ai.config);
    change(config);
    ai = await send('PUT', '/api/ai/providers', config);
    drawAI();
  }
  const saveAI = change => inTurn(() => putAI(change));
  const useForAll = id => config => { for (const task of Object.keys(config.tasks)) config.tasks[task] = id; };

  // On the set-up page a tool that is ready takes the place of one that is not.
  const useReadyTool = () => inTurn(async () => {
    const id = inSetup && host === 'setup' && readyInstead();
    if (id) await putAI(useForAll(id));
  }).catch(error => say($('#setup-error'), error.message));

  // Asks the tools themselves, which can take many seconds. Nothing on the page waits for it.
  // `quiet` keeps the last answer in sight until the new one is there.
  function checkTools(quiet = false) {
    clearTimeout(nextCheck);
    const question = checking = api('/api/ai/status').then(answer => [answer.accounts, ''], error => [undefined, error.message]);
    question.then(([accounts, problem]) => {
      if (checking !== question) return;  // A newer question runs: this answer does not know what was pressed since.
      checking = undefined;
      missed = accounts ? 0 : missed + 1;
      // A request that failed says nothing about a sign-in that runs, so the last answer stays until the fifth in a row.
      if (accounts || missed === 5 || !anySigningIn()) {
        missed = 0;
        aiStatus = accounts;
        statusProblem = problem;
      }
      drawAI();
      useReadyTool();
      if (anySigningIn()) nextCheck = setTimeout(() => checkTools(true), 3000);
    });
    if (!quiet) {
      aiStatus = undefined;
      statusProblem = '';
    }
    drawAI();
  }

  async function loadAI() {
    await inTurn(async () => { ai = await api('/api/ai/providers'); });
    if (!aiStatus && !checking) checkTools();
    else drawAI();
  }

  function drawAI() {
    panes.ai?.draw?.();
    panes.cv?.draw?.();
    drawSetup();
  }

  const loadPresets = async () => presets ||= await api('/api/role/presets');
  const loadAiNames = async () => aiNames ||= await api('/api/role/ai-technologies');

  /* The panes. Each builder loads its values first, so a pane that could not load has no form that could save over them. */

  const builders = {
    async you() {
      let role, links = [];
      const texts = {
        name: input({placeholder: 'Your full name', autocomplete: 'name'}),
        email: input({type: 'email', placeholder: 'you@example.com', autocomplete: 'email'}),
        phone: input({type: 'tel', placeholder: 'Optional', autocomplete: 'tel'}),
        city: input({placeholder: 'Optional', autocomplete: 'address-level2'}),
        country: input({placeholder: 'Optional', autocomplete: 'country-name'})
      };
      const linkBox = element('div', 'set-links');
      const addLink = button('Add a link', 'link', () => { const row = linkRow({label: '', url: ''}); links.push(row); draw(); row.label.focus(); });

      function linkRow(link) {
        const row = {label: input({value: link.label, placeholder: 'Label'}), url: input({type: 'url', value: link.url, placeholder: 'https://'})};
        row.label.setAttribute('aria-label', 'Label of the link');
        row.url.setAttribute('aria-label', 'Address of the link');
        const remove = button('×', 'icon-button', () => { links = links.filter(other => other !== row); draw(); addLink.focus(); });
        remove.setAttribute('aria-label', 'Remove this link');
        row.node = make('div', 'set-linkrow', row.label, row.url, remove);
        return row;
      }

      const read = () => ({
        ...Object.fromEntries(Object.entries(texts).map(([key, node]) => [key, node.value.trim()])),
        links: links.map(row => ({label: row.label.value.trim(), url: row.url.value.trim().replace(/^(?=[^:/\s]+\.)/, 'https://')}))
          .filter(link => link.label || link.url)
      });
      const fill = value => {
        for (const [key, node] of Object.entries(texts)) node.value = value[key];
        links = value.links.map(linkRow);
      };

      const paper = {name: element('b'), headline: element('p'), contact: element('p'), links: element('p', 'set-paper-links')};
      const file = element('code');
      function draw() {
        const rows = links.map(row => row.node);
        if (rows.length !== linkBox.children.length - 1 || rows.some((row, index) => linkBox.children[index] !== row)) linkBox.replaceChildren(...rows, addLink);
        addLink.hidden = links.length >= maxLinks;
        const value = read(), title = presets.find(preset => preset.id === role.role)?.titles[0];
        paper.name.textContent = (value.name || 'Your name').toUpperCase();
        paper.headline.textContent = [title, role.technologies.slice(0, 3).join(', ')].filter(Boolean).join(' | ');
        paper.contact.textContent = [[value.city, value.country].filter(Boolean).join(', '), value.email, value.phone].filter(Boolean).join('  |  ');
        paper.links.textContent = value.links.map(link => link.label).filter(Boolean).join(' | ');
        file.textContent = resumeName(value.name);
        drawSetup();
      }

      const fields = make('div', 'set-stack',
        field('Name', texts.name),
        make('div', 'set-row', field('E-mail', texts.email), field('Phone', texts.phone)),
        make('div', 'set-row', field('City', texts.city), field('Country', texts.country)),
        group(`Links (up to ${maxLinks})`, linkBox));
      fields.addEventListener('input', draw);
      const form = follow('/api/profile', read, fill, draw);
      const card = make('div', 'card', fields, saveRow('Save', form.save));
      const fromResume = {};  // What the résumé filled in, by field.
      // What Home shows. Nothing of it goes into a document, so it has a card of its own and is saved when pressed.
      const verseProblem = alertLine();
      const showVerse = on => verse.setAttribute('aria-checked', String(on));
      let verseSaving = false;
      const verse = toggle('A Persian verse on Home', async on => {
        if (verseSaving) return;  // One save at a time. The switch is not disabled, so that it keeps the focus.
        verseSaving = true;
        say(verseProblem, '');
        try {
          const answer = await send('PUT', '/api/preferences/verse', {on});
          showVerse(answer.on);
          if (typeof chooseVerse === 'function') chooseVerse(answer.on);
        } catch (error) { say(verseProblem, error.message); }
        verseSaving = false;
      });
      const home = make('div', 'card', heading('Home'),
        make('div', 'set-line', make('div', '', element('b', '', 'A Persian verse on Home'),
          note('A couplet by Hafez, Rumi or Saadi beside the quote of the day, from ganjoor.net. Off: Ganjoor is not asked.')), verse),
        verseProblem);
      const load = async () => {
        const [profile, saved, choice] = await Promise.all([api('/api/profile'), api('/api/role'), api('/api/preferences/verse'), loadPresets()]);
        role = saved;
        showVerse(choice.on);
        return profile;
      };
      form.show(await load());
      return {
        form, card, fields,
        // Answers whether a field was filled. A field that the résumé filled before and is empty now was emptied by the user.
        suggest(suggested) {
          const before = read(), next = withSuggestions(before, suggested);
          const filled = Object.keys(next).filter(key => !same(next[key], before[key]) && !(key in fromResume));
          fill({...before, ...Object.fromEntries(filled.map(key => [key, next[key]]))});
          for (const key of filled) fromResume[key] = read()[key];
          draw();
          return filled.length > 0;
        },
        unchecked() {
          const value = read(), saved = form.saved();
          return Object.keys(fromResume).some(key => same(value[key], fromResume[key]) && !same(value[key], saved[key]));
        },
        async refresh() { form.update(await load()); draw(); },
        parts: [
          element('p', 'set-lede', 'Your name and contact details go at the top of every résumé and letter the app writes.'),
          make('div', 'set-two', card, make('div', 'card',
            element('p', 'set-eyebrow', 'Top of your résumé'),
            make('div', 'set-paper', paper.name, paper.headline, paper.contact, paper.links, element('hr'), element('i'), element('i'), element('i')),
            make('p', 'subtle set-gap', 'The line under your name is written for each job. Files are saved as ', file, '.'))),
          home
        ]
      };
    },

    async role() {
      let chosen = '', level = '';
      const previews = {};
      const load = async () => (await Promise.all([api('/api/role'), loadPresets(), loadAiNames()]))[0];
      const value = await load();
      const changed = () => draw();
      const tiles = presets.map(preset => {
        const node = button('', 'set-tile', () => { pick(preset.id); draw(); });
        node.append(element('b', '', preset.label), element('span', '', preset.summary));
        return [preset.id, node];
      });
      const technologies = typedChips('Add a technology', 'Add one, press Enter', changed, 40);
      const suggested = element('div', 'chips'), common = group('Common', suggested);
      const aiSuggested = element('div', 'chips'), ai = group('AI', aiSuggested);
      const years = input({type: 'number', min: 0, max: 60, placeholder: '0'});
      years.classList.add('set-years');
      const levelRow = segment('Level', levels, picked => { level = picked === level ? '' : picked; draw(); });
      const title = element('h2'), hint = note('');
      const gets = Object.fromEntries(['Matches', 'News', 'Connect', 'Prep'].map(label => {
        const text = element('span'), node = make('div', 'set-get', element('b', '', label), text);
        node.hidden = true;
        return [label, {node, text, show(...parts) { text.replaceChildren(...parts); node.hidden = !parts.length; }}];
      }));

      function pick(id) {
        chosen = id;
        // The other lines of the card. Without an answer the card shows the matches only.
        if (id && !previews[id]) api('/api/role/preview?role=' + encodeURIComponent(id)).then(answer => { previews[id] = answer; draw(); }, () => {});
      }

      // The names that are not the user's yet, each as a button that adds it.
      function offer(box, names) {
        const open = names.filter(name => !technologies.has(name));
        box.replaceChildren(...open.map(name => button('+ ' + name, 'chip set-chip more', () => technologies.put(name))));
        if (!open.length) box.append(element('span', 'subtle', 'You have them all.'));
      }

      function draw() {
        const preset = presets.find(({id}) => id === chosen);
        for (const [id, node] of tiles) {
          node.classList.toggle('on', id === chosen);
          node.setAttribute('aria-pressed', String(id === chosen));
        }
        levelRow.show(level);
        common.hidden = ai.hidden = !preset;
        common.setAttribute('aria-label', preset ? 'Common for ' + preset.label : '');
        title.textContent = 'What you get' + (preset ? ' as a ' + preset.titles[0] : '');
        hint.textContent = preset ? 'It changes when you pick another role.' : 'Pick what you do, and what it brings is listed here.';
        if (preset) {
          const mine = technologies.values();
          common.firstElementChild.textContent = 'Common for ' + preset.label;
          offer(suggested, preset.technologies);
          // A name that the role offers is not offered a second time, as an edited list could.
          const theirs = preset.technologies.map(name => name.toLowerCase());
          const others = aiNames.filter(name => !theirs.includes(name.toLowerCase()));
          ai.hidden = !others.length;
          offer(aiSuggested, others);
          gets.Matches.show(`Jobs titled ${preset.titles.join(', ')}${mine.length ? ', ranked by ' + listText(mine.slice(0, 3)) : ''}.`);
        }
        const {news = [], connect = [], prep = []} = previews[chosen] || {};
        gets.News.show(...(news.length ? [news.join(', ')] : []));
        gets.Connect.show(...(connect.length ? [connect.join(', ')] : []));
        gets.Prep.show(...(prep.length ? [make('span', 'chips', ...prep.map(name => element('span', 'chip set-chip', name)))] : []));
        drawSetup();
      }

      const form = follow('/api/role',
        () => ({role: chosen, technologies: technologies.values(), years: Number(years.value), level}),
        saved => {
          level = saved.level;
          years.value = saved.years || '';
          technologies.show(saved.technologies);
          pick(saved.role);
        }, draw);
      const card = make('div', 'card', make('div', 'set-stack',
        group('What do you do?', make('div', 'set-tiles', ...tiles.map(([, node]) => node))),
        group('Your technologies, the most important first', technologies.node),
        common, ai,
        make('div', 'set-row', field('Years of professional experience', years), group('Level', levelRow.node))
      ), saveRow('Save', form.save));
      form.show(value);
      return {
        form, chosen: () => chosen,
        async refresh() { form.update(await load()); },
        parts: [
          make('p', 'set-lede', element('b', '', 'Your role decides what the app shows you:'), ' the jobs, the news, the people to reach and the interview practice.'),
          make('div', 'set-two', card, make('div', 'card', title, hint, ...Object.values(gets).map(({node}) => node)))
        ]
      };
    },

    async where() {
      const [value, offered] = await Promise.all([api('/api/location'), options || api('/api/location/options')]);
      options = offered;
      const places = new Map([...options.groups, ...options.countries].map(place => [place.code, place]));
      const choices = [...places.values()].map(({code, name}) => [code, name.replace(/^the /, '')]);
      let otherCities;
      const home = element('select', 'set-input');
      home.append(new Option('Choose a country', ''), ...options.countries.map(({code, name}) => new Option(name, code)));
      home.addEventListener('change', () => { free.draw(); look.draw(); draw(); });
      const changed = () => draw();
      const abroad = {rest: code => code !== home.value};
      const other = segment('Jobs in other cities there', [['remote_only', 'Remote only'], ['any', 'Any city']], picked => { otherCities = picked; draw(); });
      const cities = typedChips('Add a city', 'Add a city, press Enter', changed, 60);
      const languages = pickedChips('Add a language', options.languages.map(name => [name, languageText(name)]), changed);
      const free = pickedChips('Add a place where you need no visa', choices, changed,
        {...abroad, fixed: () => home.value ? places.get(home.value).name + ' (home)' : ''});
      const look = pickedChips('Add a place to look in', choices, changed, abroad);
      const sentence = element('p', 'set-lede');

      const read = () => ({
        country: home.value, cities: cities.values(), other_cities: otherCities,
        visa_free: free.values(), look_in: look.values(), languages: languages.values()
      });
      function draw() {
        other.show(otherCities);
        sentence.replaceChildren(...whereSentence(read(), places).map(part => Array.isArray(part) ? element('b', '', part[0]) : part));
        drawSetup();
      }
      const form = follow('/api/location', read, saved => {
        home.value = saved.country;
        otherCities = saved.other_cities;
        cities.show(saved.cities);
        languages.show(saved.languages);
        free.show(saved.visa_free);
        look.show(saved.look_in);
      }, draw);
      form.show(value);
      return {
        form, chosen: () => home.value,
        async refresh() { form.update(await api('/api/location')); },
        parts: [sentence, make('div', 'card',
          make('div', 'set-two set-wide',
            make('div', 'set-stack',
              make('div', 'set-row', field('Home country', home), group('Jobs in other cities there', other.node)),
              group('Your cities (on-site and hybrid jobs here are fine)', cities.node),
              group('Languages you can work in', languages.node)),
            make('div', 'set-stack',
              group('You can work without a visa in', free.node),
              group('Also look for jobs in', look.node),
              note('Where you need a visa, a job is kept when the employer says it sponsors one, and marked "check first" when the posting is silent. Everywhere else is left out.'))),
          saveRow('Save', form.save))]
      };
    },

    async cv() {
      let resume, sheet, following = false, sending = false, filledContact = false;
      // `known` is the last answer about a draft that the page dealt with, so an old draft is not taken a second time.
      let draft = {status: 'idle'}, known = '', taken = false, placed = false;
      let round = 0;  // Goes up with a new file or Remove. A wait for the draft of the old file ends then.
      const problem = alertLine();

      /* The file */
      const picker = Object.assign(element('input'), {type: 'file', accept: '.pdf,application/pdf', hidden: true});
      picker.setAttribute('aria-label', 'Your résumé as a PDF');
      picker.addEventListener('change', () => { const [file] = picker.files; picker.value = ''; upload(file); });
      const choose = () => picker.click();
      const dropNote = note('');
      const drop = make('div', 'set-drop', element('b', '', 'Drop your résumé here'), dropNote, button('Choose a file', 'btn', choose));
      const details = element('div', 'subtle');
      const file = make('div', 'set-file', element('span', 'set-doc', 'PDF'), make('div', 'set-grow', element('b', '', 'cv.pdf'), details),
        button('Replace', 'btn sm only-settings', choose), button('Remove', 'btn sm', remove));
      const fileCard = make('div', 'card', element('h2', 'set-title', 'Your résumé'), picker, drop, file);
      fileCard.addEventListener('dragover', event => { event.preventDefault(); fileCard.classList.add('set-over'); });
      fileCard.addEventListener('dragleave', () => fileCard.classList.remove('set-over'));
      fileCard.addEventListener('drop', event => {
        event.preventDefault();
        fileCard.classList.remove('set-over');
        upload(event.dataTransfer.files[0]);
      });

      async function upload(chosen) {
        if (!chosen || sending) return;
        const refused = resumeProblem(chosen);
        say(problem, refused);
        if (refused) return;
        sending = true;
        draw();
        try {
          let bytes = '';
          for (const byte of new Uint8Array(await chosen.arrayBuffer())) bytes += String.fromCharCode(byte);
          if (!bytes.startsWith('%PDF-')) throw new Error('The résumé must be a PDF file.');
          const mine = round;  // A Remove from here on makes the answer of this upload, also an error, count for nothing.
          const stored = await send('PUT', '/api/cv', {content: btoa(bytes)}).catch(error => { if (mine === round) throw error; });
          if (mine === round) {
            resume = stored;
            dropDraft();
            // A new file is read at once, and nothing else starts a reading by itself.
            if (writerReady() !== false) readWithAI();
          }
        } catch (error) { say(problem, error.message); }
        sending = false;
        draw();
      }

      async function remove() {
        if (!confirm('Remove your résumé from the app? Your fact sheet stays.')) return;
        say(problem, '');
        try {
          resume = await send('DELETE', '/api/cv', {});
          dropDraft();
        } catch (error) { say(problem, error.message); }
        draw();
      }

      // The draft was read from the file before, and the server dropped it too, also one that was still being written.
      function dropDraft() {
        round += 1;
        following = false;
        draft = {status: 'idle'};
        say(problem, '');
      }

      /* The draft */
      const readButton = button('Read the résumé', 'link', readWithAI), readNote = note('');
      const toolName = element('span');
      const noTool = make('p', 'subtle', toolName, ' is set to read it and is not ready. ', tabLink('ai', 'Set up your AI tool first'), ', or write the fact sheet yourself.');
      const start = make('div', 'set-stack set-tight', readButton, readNote, noTool);
      const reading = note('', 'set-grow'), sign = make('span', 'mark run', arrow()), busy = make('div', 'set-foot', sign, reading);
      sign.setAttribute('aria-hidden', 'true');
      reading.setAttribute('role', 'status');
      const asksNote = note(''), asks = element('ul', 'set-asks');
      const again = button('Read the résumé again', 'link', readWithAI);
      const offer = button('Replace the text in the box with the AI draft', 'link', () => {
        if (form.dirty() && box.value.trim() && !confirm('Replace the text you have not saved with the AI draft?')) return;
        place();
      });
      const contactNote = make('p', 'subtle only-settings', 'Your contact details were filled in from it. ', tabLink('you', 'Check and save them'), '.');
      const after = make('div', 'set-stack set-tight', asksNote, asks, contactNote, offer, again);
      fileCard.append(start, busy, after, problem);

      async function readWithAI() {
        const last = draft, mine = round;
        say(problem, '');
        draft = {status: 'running'};
        draw();
        let answer, failed;
        try { answer = await send('POST', '/api/fact-sheet/draft', {}); }
        catch (error) {
          // Another tab may have started one already. Then this page follows that one.
          const latest = await api('/api/fact-sheet/draft').catch(() => last);
          answer = latest.status === 'running' ? latest : last;
          if (answer.status !== 'running') failed = error.message;
        }
        if (mine !== round) return;  // A new file or Remove came since the start.
        draft = answer;
        if (failed) say(problem, failed);
        draw();
        if (draft.status === 'running') await followDraft();
      }

      async function followDraft() {
        if (following) return;
        following = true;
        taken = false;
        const mine = round;
        try {
          while (draft.status === 'running') {
            await wait(2000);
            const latest = await api('/api/fact-sheet/draft');
            if (mine !== round) return;
            draft = latest;
          }
          known = JSON.stringify(draft);
          if (draft.status === 'done') await takeDraft();
          else say(problem, draft.error || 'The draft was lost, because the app stopped or the résumé changed. Read the résumé again.');
        } catch (error) {
          if (mine !== round) return;
          draft = {status: 'idle'};
          say(problem, error.message);
        }
        following = false;
        draw();
      }

      function place() {
        taken = placed = true;
        box.value = draft.text;
        draw();
      }

      async function takeDraft() {
        // Text that the user typed and did not save stays. The draft waits behind a button then.
        if (!form.dirty() || !box.value.trim()) place();
        await openPane('you');
        const {you} = panes;
        if (!you.ready) return;
        if (you.suggest(draft.suggested_profile)) filledContact = true;
      }

      /* The fact sheet */
      const box = Object.assign(element('textarea', 'set-input set-sheet'), {
        spellcheck: false, maxLength: 60_000,
        placeholder: 'No fact sheet yet. Upload your résumé and let the AI draft it, or write it here yourself:\n\n'
          + '## Experience\n### Your title, Employer (month year to month year)\n- One thing you did, with its number'
      });
      box.setAttribute('aria-label', 'Your fact sheet');
      box.addEventListener('input', () => draw());
      const pill = element('span', 'pill');
      const banner = make('p', 'set-banner', element('b', '', 'Read every line.'), ' Fix what is wrong and delete what you would not say in an interview. Nothing uses this text until you save it.');
      const form = follow('/api/fact-sheet', () => ({text: box.value}), saved => { sheet = saved; box.value = saved.text; }, draw);

      const contactLine = note('', 'set-title');
      const contact = make('div', 'card only-setup', element('h2', 'set-title', 'Your contact details'), contactLine);
      const sheetCard = make('div', 'card', heading('Your fact sheet', pill), note('One fact per line. The app never writes a claim that is not in here.', 'set-title'),
        banner, box, saveRow('Save fact sheet', form.save));

      function draw() {
        if (!resume || !sheet) return;
        const running = draft.status === 'running', done = draft.status === 'done', questions = draft.questions || [], blocked = writerReady() === false;
        drop.hidden = resume.present;
        file.hidden = !resume.present;
        if (resume.present) details.textContent = [resume.pages && `${resume.pages} page${resume.pages === 1 ? '' : 's'}`, `${Math.ceil(resume.size / 1000)} KB`, 'added ' + dayText(resume.updated)].filter(Boolean).join(' · ');
        start.hidden = !resume.present || running || done;
        busy.hidden = !running;
        after.hidden = !resume.present || !done;
        readButton.disabled = sending || blocked;
        readNote.hidden = again.hidden = blocked;
        noTool.hidden = !blocked;
        toolName.textContent = writerLabel();
        dropNote.textContent = 'PDF, up to 10 pages. The file stays on this computer.'
          + (blocked ? '' : ` The app then sends its text to ${writerLabel()}, which reads it and drafts your fact sheet.`);
        readNote.textContent = `${writerLabel()} reads it and drafts your fact sheet. It takes about a minute.`;
        reading.textContent = `Reading your résumé with ${writerLabel()}…`;
        asksNote.hidden = asks.hidden = !questions.length;
        asksNote.textContent = `The AI could not settle ${questions.length === 1 ? 'one thing. Answer it' : questions.length + ' things. Answer them'} in the fact sheet.`;
        asks.replaceChildren(...questions.map(question => element('li', '', question)));
        contactNote.hidden = !filledContact;
        contactLine.textContent = filledContact ? 'Taken from your résumé. Check them. They go at the top of every document.'
          : 'They go at the top of every document. The AI fills them in from your résumé, or type them yourself.';
        offer.hidden = taken || !done || box.value === draft.text;
        const unsaved = form.dirty();
        pill.hidden = !unsaved && !sheet.updated;
        pill.className = 'pill ' + (unsaved ? 'warn' : 'ok');
        pill.textContent = unsaved ? 'Draft, not saved' : 'Saved ' + dayText(sheet.updated);
        banner.hidden = !(placed && unsaved);
        drawSetup();
      }

      async function load() {
        let latest;
        [resume, sheet, latest] = await Promise.all([api('/api/cv'), api('/api/fact-sheet'), api('/api/fact-sheet/draft'), ai || loadAI()]);
        return latest;
      }
      // A draft that this page did not see arrive: it was started before a reload, or in another tab.
      async function pickUp(latest) {
        if (following || draft.status === 'running' || known === JSON.stringify(latest)) return;
        known = JSON.stringify(latest);
        draft = latest;
        taken = false;
        if (draft.status === 'failed') say(problem, draft.error);
        if (draft.status === 'done' && !box.value.trim()) await takeDraft();
        draw();
        if (draft.status === 'running') followDraft();
      }
      const latest = await load();
      form.show(sheet);
      return {
        form, contact, draw, text: () => box.value.trim(),
        started: () => pickUp(latest),
        async refresh() { const newer = await load(), saved = sheet; form.update(saved); await pickUp(newer); },
        parts: [
          make('p', 'set-lede', element('b', '', 'Upload your full résumé, not a short version.'),
            ' Put in every job, project and skill you have. For each job you apply to, the app picks the parts that fit.'),
          make('div', 'set-two', make('div', 'set-stack', fileCard, contact), sheetCard)
        ]
      };
    },

    async writing() {
      const changed = () => {};
      const rules = Object.assign(element('textarea', 'set-input'), {rows: 7, maxLength: 4000});
      rules.setAttribute('aria-label', 'Your rules');
      const never = typedChips('Add a word or phrase', 'Add a word or phrase, press Enter', changed, 80);
      const form = follow('/api/writing-rules', () => ({rules: rules.value, never_use: never.values()}),
        saved => { rules.value = saved.rules; never.show(saved.never_use); });
      form.show(await api('/api/writing-rules'));
      return {
        form,
        async refresh() { form.update(await api('/api/writing-rules')); },
        parts: [
          element('p', 'set-lede', 'Your own rules for everything the app writes: résumés, letters, answers and messages.'),
          make('div', 'set-two',
            make('div', 'card', element('h2', 'set-title', 'Your rules'),
              note('Plain sentences. A rule can hold something back. It can never add a fact that is not in your fact sheet.', 'set-title'), rules),
            make('div', 'set-stack',
              make('div', 'card', element('h2', 'set-title', 'Never use'),
                note('Words and phrases that must not appear. A draft that holds one is sent back once; after that the app asks you.', 'set-title'), never.node),
              note('Length and layout are fixed by the app: a letter has 250 to 300 words, a résumé one or two pages. A rule about length is not followed.'))),
          saveRow('Save', form.save)
        ]
      };
    },

    async ai() {
      await (ai || loadAI());
      const list = element('div'), result = note(''), problem = alertLine(), problems = [problem];
      result.setAttribute('role', 'status');
      let rows = new Map(), adding = false;
      // Each control outside the list of tools has a line of its own for the save that failed.
      const ownProblem = () => { const line = alertLine(); problems.push(line); return line; };
      function change(edit, line = problem) {
        for (const other of problems) say(other, '');
        result.textContent = '';
        return saveAI(edit).then(() => true, error => { say(line, error.message); return false; });
      }

      const instead = element('p', 'set-grow'), insteadProblem = ownProblem();
      const useInstead = button('', 'btn sm', async () => {
        const id = readyInstead();
        if (id && await change(useForAll(id), insteadProblem)) result.textContent = `Saved. ${ai.config.accounts[id].label} is now used for all tasks.`;
      });
      const offer = make('div', 'set-tool only-settings', instead, useInstead, insteadProblem);
      const first = element('p', 'set-first');
      first.setAttribute('role', 'status');
      const checkAgain = button('Check again', 'btn sm', () => checkTools());

      const models = element('datalist');
      models.id = 'set-models';
      models.append(...['sonnet', 'opus', 'haiku'].map(name => new Option(name, name)));

      function commandField(tool, save) {
        const command = input({placeholder: 'my-tool --json {schema}', spellcheck: false});
        command.setAttribute('aria-label', 'Command of ' + tool);
        command.addEventListener('change', () => save(commandParts(command.value)));
        return command;
      }
      const commandNote = () => make('p', 'subtle', 'It gets the prompt on standard input and prints one JSON object. ', element('code', '', '{schema}'),
        ' becomes the path of a file that describes the answer.');

      function toolRow(id) {
        const {kind, label} = ai.config.accounts[id];
        const edit = values => change(config => { Object.assign(config.accounts[id], values); });
        const row = {
          name: element('b'), dot: element('i', 'set-dot'), state: element('span'), inUse: element('span', 'pill ok only-setup', 'In use'),
          use: button('Use this one', 'btn sm only-setup', () => change(useForAll(id))), test: button('Test', 'btn sm only-settings', () => test(id, row)),
          copy: button('Copy', 'btn sm', () => copy(row.state.firstElementChild)),
          signIn: button('Sign in', 'btn sm primary', () => signIn(id, 'POST')), cancel: button('Cancel', 'btn sm', () => signIn(id, 'DELETE')),
          install: element('a', 'link', 'How to install ↗')
        };
        row.copy.setAttribute('aria-label', 'Copy the command that signs in to ' + label);
        const controls = row.controls = element('div', 'set-tool-options only-settings');
        if (kind === 'custom') {
          row.command = commandField(label, command => edit({command}));
          controls.classList.add('set-command');
          controls.append(row.command, commandNote(), button('Remove this tool', 'link', () => removeTool(id)));
        } else {
          row.model = input({placeholder: "Tool's default", maxLength: 60, spellcheck: false});
          row.model.classList.add('set-model');
          if (kind === 'claude') row.model.setAttribute('list', models.id);
          row.model.setAttribute('aria-label', 'Model of ' + label);
          row.model.addEventListener('change', () => edit({model: row.model.value.trim()}));
          row.effort = element('select', 'set-input');
          row.effort.setAttribute('aria-label', 'Thinking of ' + label);
          row.effort.append(new Option("Tool's default", ''), ...efforts.map(name => new Option(name, name)));
          row.effort.addEventListener('change', () => edit({effort: row.effort.value}));
          controls.append(row.model, row.effort);
          Object.assign(row.install, {href: builtIn[kind][1], target: '_blank', rel: 'noopener noreferrer'});
        }
        row.actions = [row.copy, row.signIn, row.cancel, row.install, row.use, row.test];
        row.node = make('div', 'set-tool', make('div', 'set-grow', row.name, make('span', 'subtle', row.dot, row.state)), controls, make('div', 'set-acts', row.inUse, ...row.actions));
        return row;
      }

      // POST starts the tool's own sign-in, which opens the browser. DELETE stops it.
      async function signIn(id, method) {
        for (const other of problems) say(other, '');
        try {
          await send(method, `/api/ai/providers/${encodeURIComponent(id)}/sign-in`, {});
          if (aiStatus?.[id]) Object.assign(aiStatus[id], {signing_in: method === 'POST', sign_in_failed: false});
          checkTools(true);
        } catch (error) { say(problem, error.message); }
      }

      async function test(id, row) {
        const {label} = ai.config.accounts[id], started = Date.now();
        row.test.disabled = true;
        row.test.textContent = 'Testing…';
        try {
          const answer = await send('POST', `/api/ai/providers/${encodeURIComponent(id)}/test`, {live: true});
          const seconds = Math.max(1, Math.round((Date.now() - started) / 1000));
          result.textContent = answer.ok ? `${label} works. It answered in ${seconds} second${seconds === 1 ? '' : 's'}.` : `${label}: ${answer.detail}`;
        } catch (error) { result.textContent = `${label}: ${error.message}`; }
        row.test.disabled = false;
        row.test.textContent = 'Test';
      }

      function removeTool(id) {
        return change(config => {
          delete config.accounts[id];
          const next = config.fallback.order.find(other => config.accounts[other]?.enabled) || Object.keys(config.accounts)[0];
          for (const task of Object.keys(config.tasks)) if (config.tasks[task] === id) config.tasks[task] = next;
          config.fallback.order = config.fallback.order.filter(other => other !== id);
        });
      }

      const newCommand = commandField('the new tool', async command => {
        if (!command.length) return;
        const added = await change(config => {
          let number = 1;
          while (config.accounts['custom-' + number]) number += 1;
          config.accounts['custom-' + number] = {label: 'Your own command' + (number > 1 ? ' ' + number : ''), kind: 'custom', enabled: true, command};
          config.fallback.order.push('custom-' + number);
        });
        if (!added) return;
        adding = false;
        newCommand.value = '';
        draw();
        checkTools();
      });
      const newRow = make('div', 'set-tool only-settings', make('div', 'set-command', element('b', '', 'Your own command'), newCommand, commandNote()));
      const add = make('div', 'set-tool only-settings', button('Add another tool by its command', 'link', () => { adding = true; draw(); newCommand.focus(); }));

      const who = taskTexts.map(([task, label, text]) => {
        const select = element('select', 'set-input');
        select.setAttribute('aria-label', label);
        const line = ownProblem();
        select.addEventListener('change', async () => {
          const id = select.value;
          if (!await change(config => { config.tasks[task] = id; }, line)) select.value = ai.config.tasks[task];
        });
        return {task, select, nodes: [make('div', 'set-line', make('div', '', element('b', '', label), note(text)), select), line]};
      });
      const fallbackProblem = ownProblem();
      const fallback = toggle('If a tool fails, try the other one', on => change(config => {
        config.fallback.enabled = on;
        config.fallback.order = [...new Set([...config.fallback.order, ...Object.keys(config.accounts)])];
      }, fallbackProblem));

      function stateText(id) {
        const state = aiStatus?.[id];
        if (!state) return [checking ? 'Checking…' : statusProblem ? 'Could not be checked. ' + statusProblem : 'Not checked yet.'];
        if (signingIn(id)) return ['Finish the sign-in in your browser…'];
        if (noAnswer.test(state.detail)) return ['Could not be checked. Press Check again.'];
        const {kind} = ai.config.accounts[id];
        if (kind === 'custom') return [state.detail];
        if (notFound(id)) return ['Not on this computer'];
        if (state.signed_in) return ['Signed in · ', element('code', '', builtIn[kind][0]), state.version && ' ' + state.version];
        if (state.sign_in_failed) return ['The sign-in did not finish. Run ', element('code', '', state.sign_in_command), ' in a terminal, then press Check again.'];
        return ['On this computer, not signed in'];
      }

      function firstLine(working) {
        if (host === 'setup') return writerReady() ? `${writerLabel()} is connected. You are ready.` : working.length ? '' : 'Connect one AI tool to go on.';
        return !working.length ? 'No AI tool is connected yet.' : working.length > 1 ? `${working.length} tools are connected.`
          : `${ai.config.accounts[working[0]].label} is connected.`;
      }

      function draw() {
        const {accounts, tasks} = ai.config, ids = Object.keys(accounts);
        if (ids.join() !== [...rows.keys()].join()) {
          rows = new Map(ids.map(id => [id, rows.get(id) || toolRow(id)]));
          list.replaceChildren(...[...rows.values()].map(row => row.node));
        }
        const working = ids.filter(ready), line = aiStatus ? firstLine(working) : '';
        if (first.textContent !== line) first.textContent = line;
        first.hidden = !line;
        first.classList.toggle('todo', !working.length);
        checkAgain.disabled = Boolean(checking && !aiStatus);
        for (const [id, row] of rows) {
          const account = accounts[id], works = ready(id), gone = notFound(id), waits = signingIn(id), state = aiStatus?.[id];
          const signedOut = account.kind !== 'custom' && state?.found && !state.signed_in && !waits && !noAnswer.test(state.detail);
          const focused = row.actions.includes(document.activeElement);
          row.name.textContent = account.label;
          row.node.classList.toggle('gone', gone);
          row.dot.className = 'set-dot' + (works ? ' on' : waits ? ' off wait' : works === false && !gone ? ' off' : '');
          // Replaced only when it changed: the user may be selecting the command while the page asks again.
          const words = make('span', '', ...stateText(id));
          if (words.textContent !== row.state.textContent) row.state.replaceChildren(...words.childNodes);
          row.signIn.hidden = !signedOut;
          row.copy.hidden = !signedOut || !state.sign_in_failed;
          row.cancel.hidden = !waits;
          row.install.hidden = !gone;
          row.controls.hidden = gone;
          row.test.hidden = !works;
          row.inUse.hidden = !works || tasks.generation !== id;
          row.use.hidden = !works || tasks.generation === id;
          // The pressed button is gone, so its place in the row gets the focus. One that the page does not show ignores it.
          if (focused && document.activeElement?.hidden) for (const action of row.actions) if (!action.hidden) action.focus();
          // The status can arrive while the user types, so the field with the focus keeps its text.
          const put = (control, value) => { if (document.activeElement !== control) control.value = value; };
          if (row.command) put(row.command, commandLine(account.command));
          else { put(row.model, account.model); put(row.effort, account.effort); }
        }
        const other = readyInstead();
        offer.hidden = !other;
        if (other) {
          instead.textContent = `Writing is set to ${writerLabel()}, which is not ready. ${accounts[other].label} is ready.`;
          useInstead.textContent = `Use ${accounts[other].label} for all tasks`;
        }
        newRow.hidden = !adding;
        add.hidden = adding || ids.length >= maxAccounts;
        for (const {task, select} of who) {
          select.replaceChildren(...ids.map(id => {
            const off = ready(id) === false;
            const option = new Option(accounts[id].label + (!accounts[id].enabled ? ' (switched off)' : off ? ' (not ready)' : ''), id);
            option.disabled = id !== tasks[task] && off;
            return option;
          }));
          select.value = tasks[task];
        }
        fallback.setAttribute('aria-checked', String(ai.config.fallback.enabled));
      }
      draw();
      return {
        draw,
        refresh: loadAI,
        parts: [
          make('div', '', first, make('p', 'set-lede', 'The app reads and writes through an AI tool on this computer, with ', element('b', '', 'your own sign-in'), '. No API keys.')),
          make('div', 'set-two',
            make('div', 'card', heading('Your AI tools', checkAgain), models, list, offer, newRow, add, result, problem),
            make('div', 'card only-setup', heading('What the AI does for you'), make('ul', 'set-does',
              ...['Reads your résumé once and lists your facts', 'Writes a résumé and a letter for each job you pick', 'Checks every draft against your facts'].map(text => element('li', '', text)))),
            make('div', 'card only-settings', element('h2', '', 'Who does what'), note('Nothing is sent anywhere except to the tool you pick here.'),
              ...who.flatMap(({nodes}) => nodes),
              make('div', 'set-line', make('div', '', element('b', '', 'If a tool fails, try the other one'), note('Off: the task stops and tells you why')), fallback), fallbackProblem))
        ]
      };
    },

    async sources() {
      await loadSources();
      const count = element('span', 'pill ok'), problem = alertLine();
      const rows = sources.sources.map(({name, notice}) => {
        const places = element('p', 'subtle');
        const words = make('div', '', element('b', '', name), places, ...(notice ? [note(notice, 'source-notice')] : []));
        return {name, places, node: make('div', 'set-line', words, sourceSwitch(name, 'step'))};
      });
      function draw() {
        for (const row of rows) {
          const source = sources.sources.find(({name}) => name === row.name);
          row.node.classList.toggle('off', !source.available);
          row.places.textContent = !source.available ? `Runs only when you live or look for work in ${source.places}.`
            : source.name === 'Company career pages' && !sources.watchlist ? source.places + '. None picked yet.' : source.places;
        }
        count.textContent = sources.sources.filter(source => source.on && source.available).length + ' on';
      }
      draw();
      return {
        draw, problem, refresh: loadSources,
        parts: [
          make('p', 'set-lede', element('b', '', 'The app reads the sites that are switched on once a day'), ' and keeps only the jobs that fit your role and your places. Some are off until you switch them on.'),
          make('div', 'card', heading('Read for you every day', count), make('div', 'set-sources', ...rows.map(({node}) => node)), problem),
          make('div', 'set-two',
            linkedInCard(),
            make('div', 'card', heading('Any other site', element('span', 'pill mute', 'Paste a job')),
              element('p', '', 'Found a job somewhere else? Paste its text and the app scores it like the rest.')))
        ]
      };
    }
  };

  /* The switch of each job source: one list in the set-up page, one in the Job search tab */

  // One node per list and source: the job page builds its rows again after every load, and the switch keeps the focus.
  function sourceSwitch(name, list = 'health') {
    let entry = switches.find(other => other.name === name && other.list === list);
    if (!entry) {
      entry = {name, list, node: toggle('Read ' + name, on => switchSource(name, on))};
      switches.push(entry);
      drawSources();
    }
    return entry.node;
  }

  function drawSources(message) {
    for (const {name, node} of switches) {
      const source = sources?.sources.find(other => other.name === name);
      node.disabled = !source?.available;
      node.setAttribute('aria-checked', String(Boolean(source?.on && source.available)));
    }
    panes.sources?.draw?.();
    if (message !== undefined) for (const node of [$('#jobs-sources-error'), panes.sources?.problem]) if (node) say(node, message);
    drawSetup();
  }

  async function loadSources() {
    const before = endedSaves, answer = await api('/api/sources');
    if (waitingSaves || endedSaves !== before) return;  // A switch that was pressed in the meantime is newer.
    sources = answer;
    drawSources('');
  }

  function switchSource(name, on) {
    const changed = sources.sources.find(source => source.name === name);
    changed.on = on;
    drawSources('');
    // A source with a notice is off until asked for. A save names it only when its own switch was pressed, so that
    // a page that has not seen a newer switch of it cannot undo that.
    const off = sources.sources.filter(source => !source.on && (!source.notice || source === changed)).map(source => source.name);
    const asked = on && changed.notice ? [name] : [];
    waitingSaves += 1;
    sourceSaves = sourceSaves.then(async () => {
      let message;
      try {
        await send('PUT', '/api/sources', asked.length ? {off, opt_in: asked} : {off});
        sourcesSaved = true;
      } catch (error) {
        message = error.message;
        // No later save carries the state of such a source, so its switch goes back here.
        if (changed.notice) changed.on = !on;
        if (waitingSaves === 1) sources = await api('/api/sources').catch(() => sources);
      }
      waitingSaves -= 1;
      endedSaves += 1;
      drawSources(message);
      if (!waitingSaves) announce();
    });
  }

  /* Showing a pane */

  function openPane(id) {
    const pane = panes[id] ||= {node: make('div', 'set-stack', note('Loading…'))};
    return pane.loading ||= (async () => {
      try {
        if (pane.ready) await pane.refresh();
        else {
          Object.assign(pane, await builders[id]());
          pane.node.replaceChildren(...pane.parts);
          pane.ready = true;
          pane.started?.();
        }
      } catch (error) {
        // A pane that is shown already keeps its values. Its next save says what is wrong.
        if (!pane.ready) {
          const problem = alertLine();
          say(problem, error.message);
          pane.node.replaceChildren(problem, button('Try again', 'btn', () => openPane(id)));
        }
      }
      pane.loading = undefined;
      placeContact();
      drawSetup();
    })();
  }

  function putInto(parent, node, first) {
    if (node.parentNode === parent) return;
    if (first) parent.prepend(node);
    else parent.append(node);
  }

  // The contact details are one form. The set-up page shows it next to the résumé, Settings in the You tab.
  function placeContact() {
    const {you, cv} = panes;
    if (!you?.ready) return;
    if (host === 'settings') putInto(you.card, you.fields, true);
    else if (cv?.ready) putInto(cv.contact, you.fields);
  }

  function showIn(parent, id) {
    openPane(id);
    if (parent.firstElementChild !== panes[id].node) parent.replaceChildren(panes[id].node);
    placeContact();
  }

  function tabRow(parent, items, build) {
    if (parent.children.length) return;
    parent.append(...items.map(([id, label]) => {
      const node = build(id, label);
      node.setAttribute('role', 'tab');
      node.setAttribute('aria-controls', parent.id === 'setup-steps' ? 'setup-pane' : id === 'search' ? 'settings-search' : 'settings-pane');
      return node;
    }));
  }

  function select(parent, items, chosen, pane) {
    items.forEach(([id, label], index) => {
      parent.children[index].classList.toggle('on', id === chosen);
      parent.children[index].setAttribute('aria-selected', String(id === chosen));
      if (id === chosen) pane.setAttribute('aria-label', label);
    });
  }

  function showTab(id) {
    host = 'settings';
    tab = tabs.some(([known]) => known === id) ? id : tab || 'you';
    const row = $('#settings-tabs');
    tabRow(row, tabs, (own, label) => button(label, '', () => { location.hash = '#settings/' + own; }));
    select(row, tabs, tab, $('#settings-pane'));
    $('#settings-pane').hidden = tab === 'search';
    $('#settings-search').hidden = tab !== 'search';
    if (tab === 'search') loadSources().catch(error => drawSources(error.message));
    else showIn($('#settings-pane'), tab);
  }

  /* The set-up page */

  function showStep(id) {
    host = 'setup';
    if (step !== id) say($('#setup-error'), '');
    step = id;
    showIn($('#setup-pane'), id);
    if (id === 'cv') openPane('you');
    useReadyTool();
    drawSetup();
  }

  // Whether the button of a step can save it now, and what the line next to the button says.
  function stepState() {
    const pane = panes[step], tool = writerReady();
    if (step === 'ai') return {hint: tool !== false ? '' : readyInstead() ? 'Pick the tool that is ready, or go on and do it later.' : 'Nothing can be written until one tool is signed in.'};
    if (step === 'sources') return {hint: 'The first search takes a few minutes. You can use the app while it runs.'};
    if (!pane?.ready) return {off: true, hint: ''};
    if (step === 'cv') {
      const off = !pane.text() && !pane.form.dirty() && !panes.you?.form?.dirty();
      return {off, hint: !off ? '' : tool === false ? 'Write your fact sheet first, or go on with step 3.' : 'Upload your résumé and let the AI read it first.'};
    }
    return {off: !pane.chosen(), hint: pane.chosen() ? '' : step === 'role' ? 'Pick what you do first.' : 'Choose your home country first.'};
  }

  function drawSetup() {
    if (host !== 'setup' || !setup) return;
    const row = $('#setup-steps');
    tabRow(row, steps, (id, label) => {
      const node = button('', '', () => showStep(id));
      node.append(element('i'), element('span', '', label));
      return node;
    });
    select(row, steps, step, $('#setup-pane'));
    const done = {ai: Boolean(writerReady()), cv: setup.cv, role: setup.role, where: setup.where, sources: sourcesSaved};
    steps.forEach(([id, label], index) => {
      const node = row.children[index];
      node.classList.toggle('done', done[id]);
      node.firstElementChild.textContent = done[id] ? '✓' : String(index + 1);
      // On a phone only the open step shows its name.
      node.setAttribute('aria-label', `${index + 1}. ${label}${done[id] ? ', done' : ''}`);
    });
    const {off = false, hint} = stepState();
    $('#setup-back').hidden = step === steps[0][0];
    $('#setup-next').textContent = step === 'sources' ? 'Finish and run the first search' : step === 'ai' ? 'Continue' : 'Save and continue';
    $('#setup-next').disabled = off || working;
    $('#setup-skip').disabled = working;
    if ($('#setup-hint').textContent !== hint) $('#setup-hint').textContent = hint;
  }

  const saveIfChanged = async form => { if (form?.dirty()) await form.save(); };
  const stepSaves = {
    ai() {},
    async cv() {
      await saveIfChanged(panes.cv.form);  // The server refuses an empty fact sheet with a sentence of its own.
      await saveIfChanged(panes.you?.form);
    },
    role: () => saveIfChanged(panes.role.form),
    where: () => saveIfChanged(panes.where.form)
  };

  async function finish() {
    if (panes.you?.unchecked?.()) {
      showStep('cv');
      throw new Error('Check your contact details, then save.');
    }
    // What was typed in a step that was left by its tab. An AI draft is saved only by the user, in its own step.
    for (const id of ['you', 'role', 'where']) await saveIfChanged(panes[id]?.form);
    await sourceSaves;
    setup = await api('/api/setup');
    const missing = steps.map(([id, label], index) => [id, `${index + 1} (${label})`]).filter(([id]) => ['role', 'where'].includes(id) && !setup[id]);
    if (missing.length) throw new Error(`The search needs step${missing.length > 1 ? 's' : ''} ${listText(missing.map(([, label]) => label))} first.`);
    setup = await send('PUT', '/api/setup', {finished: true});
    await send('POST', '/api/jobs/search', {});
    inSetup = false;
    location.hash = '#jobs';
  }

  async function skip() {
    setup = await send('PUT', '/api/setup', {finished: true});
    inSetup = false;
    showHome();
    announce();  // The side bar says when the daily run starts.
  }

  // One button at a time: the row waits for the server and says next to the button what went wrong.
  async function run(action) {
    if (working) return;
    working = true;
    say($('#setup-error'), '');
    drawSetup();
    try { await action(); }
    catch (error) { say($('#setup-error'), error.message); }
    working = false;
    drawSetup();
  }

  function move(by) {
    const index = steps.findIndex(([id]) => id === step) + by;
    showStep(steps[index][0]);
    $('#setup-steps').children[index].focus();
  }

  async function next() {
    if (step === 'sources') return finish();
    const saving = step;
    await stepSaves[saving]();
    if (step === saving) move(1);
  }

  /* Home */

  function drawHomeLine() {
    const line = $('#setup-line');
    const missing = [['cv', 'Fact sheet'], ['role', 'Role'], ['where', 'Home country']].filter(([part]) => setup?.[part] === false);
    line.hidden = !missing.length;
    line.replaceChildren(element('b', '', 'Finish set-up:'), ...missing.map(([id, text]) => {
      const link = element('a', '', text);
      link.href = '#settings/' + id;
      return link;
    }));
  }

  // The scripts of Home load what they show only while Home is open, and it was closed until now.
  function showHome() {
    if (typeof navigate === 'function') navigate();
    if (typeof loadApplicationDue === 'function') loadApplicationDue();
  }

  // Called by the navigation with the view of the address. Answers which view to show: none while it is not known yet.
  function open(view, hash) {
    if (view === 'settings') showTab(hash.split('/')[1]);
    unanswered = view === 'dashboard' && !setup;
    if (unanswered) return '';
    if (view !== 'dashboard') return view;
    drawHomeLine();
    if (!inSetup) return view;
    showStep(step || firstOpenStep(setup));
    return 'setup';
  }

  if (typeof module !== 'undefined') module.exports = {whereSentence, withSuggestions, resumeProblem, firstOpenStep, commandParts, commandLine, resumeName, placeText, languageText};
  else {
    $('#settings-search-side').prepend(linkedInCard());  // The rest of the Job search tab is written in index.html.
    $('#setup-back').addEventListener('click', () => move(-1));
    $('#setup-next').addEventListener('click', () => run(next));
    $('#setup-skip').addEventListener('click', () => run(skip));
    // Without an answer Home opens: a user who is set up must not meet the set-up page.
    api('/api/setup').catch(() => ({finished: true})).then(answer => {
      setup = answer;
      inSetup = !answer.finished;
      if (inSetup) loadAI().catch(() => {});  // The AI step says so itself when it is opened.
      if (unanswered) showHome();
    });
  }
  return {open, sourceSwitch};
})();

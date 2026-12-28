const Connect = (() => {
  const stages = {invited: 'Invited', connected: 'Connected', messaged: 'Messaged', replied: 'Replied', closed: 'Closed'};
  const stageColors = {invited: 'mute', connected: 'info', messaged: 'violet', replied: 'ok', closed: 'mute'};
  const stageActions = {
    message: [['I sent it', 'message_sent']],
    accepted: [['Accepted', 'accepted'], ['Not yet', 'not_yet']],
    follow_up: [['I sent it', 'follow_up_sent'], ['They replied', 'replied']]
  };
  const topGroup = 'top';
  const targetPageSize = 5;
  const peoplePageSize = 8;
  const noteLimit = 300;
  const shown = new Map();
  let data, activeGroup, openInvite, filter = 'all', showAllPeople = false, useGoogle = false;
  let loading, saving = false;

  function firstName(name) {
    return name.trim().split(/\s+/)[0];
  }

  function fillGreetings(text, name) {
    const first = firstName(name);
    const greetings = {
      hi: first ? `Hi ${first},` : 'Hi,',
      thanks: first ? `Thanks for connecting, ${first}.` : 'Thanks for connecting.'
    };
    return text.replace(/^\{(hi|thanks)\}/, (_, key) => greetings[key]);
  }

  function inviteNote(draft, name) {
    const note = fillGreetings(draft.note, name);
    return note.length > noteLimit ? fillGreetings(draft.short_note, name) : note;
  }

  function weekLine(week) {
    if (week.sent >= week.goal) return 'Goal reached this week.';
    if (week.today >= week.daily) return `${week.today} sent today. Done for today.`;
    return `${week.today} sent today · ${week.daily - week.today} more to stay on pace`;
  }

  function button(label, classes, action) {
    const node = element('button', classes, label);
    node.type = 'button';
    node.addEventListener('click', action);
    return node;
  }

  function external(label, url, classes = '') {
    if (!url || !isSafeLink(url)) return element('span', classes, label);
    const link = element('a', classes, label);
    link.href = url;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    return link;
  }

  function pressed(node, on) {
    node.setAttribute('aria-pressed', String(on));
    node.classList.toggle('on', on);
  }

  // A refresh replaces the pressed button, so a save names where the focus goes next.
  const focusFirst = (...selectors) => () =>
    selectors.map(selector => $(selector)).find(Boolean)?.focus({preventScroll: true});

  function segment(label, choices, selected, onSelect) {
    const group = element('div', 'seg');
    group.setAttribute('role', 'group');
    group.setAttribute('aria-label', label);
    for (const [value, text] of choices) {
      const item = button(text, '', () => {
        for (const peer of group.children) pressed(peer, peer === item);
        onSelect(value);
      });
      pressed(item, value === selected);
      group.append(item);
    }
    return group;
  }

  function field(label, value, {placeholder = '', length = 200, type = 'text', rows = 2} = {}) {
    const node = element(type === 'textarea' ? 'textarea' : 'input', 'connect-field');
    if (type === 'textarea') node.rows = rows;
    else node.type = type;
    node.value = value;
    node.maxLength = length;
    node.placeholder = placeholder;
    node.setAttribute('aria-label', label);
    return node;
  }

  async function copy(text, getField) {
    try {
      await navigator.clipboard.writeText(text);
      toast('Copied.');
    } catch {
      const input = getField();
      input.focus({preventScroll: true});
      input.select();
      toast('Press ⌘C to copy.');
    }
  }

  function dateAge(day, today = localDate()) {
    return Math.round((Date.parse(today) - Date.parse(day)) / 86400000);
  }

  function shortDate(day) {
    return new Date(day + 'T12:00:00').toLocaleDateString('en-GB', {day: 'numeric', month: 'short'});
  }

  function relativeDate(day, today) {
    const days = dateAge(day, today);
    if (days === 0) return 'today';
    if (days === 1) return 'yesterday';
    if (days > 1) return `${days} days ago`;
    return shortDate(day);
  }

  function nextStep(person, today) {
    const due = {accepted: 'Did they accept?', message: 'Send your message', follow_up: 'Send a follow-up'};
    if (due[person.due]) return {text: due[person.due], due: true};
    const {stage, next_check: check, stage_date: day} = person;
    let text = '';
    if (stage === 'invited' && check) text = `Wait until ${shortDate(check)}`;
    if (stage === 'messaged') text = check ? `Wait for a reply until ${shortDate(check)}` : 'Follow-up sent. Wait for a reply.';
    if (stage === 'replied') text = `Replied ${relativeDate(day, today)}`;
    if (stage === 'closed') text = 'Closed';
    return {text, due: false};
  }

  function stageChips(people) {
    const counts = new Map();
    for (const {stage} of people) counts.set(stage, (counts.get(stage) || 0) + 1);
    const chips = Object.entries(stages).filter(([stage]) => counts.has(stage))
      .map(([stage, label]) => [stage, `${label} ${counts.get(stage)}`]);
    return chips.length > 1 ? [['all', `All ${people.length}`], ...chips] : [];
  }

  function topCompanyTargets({companies, people}) {
    const key = name => name.trim().toLowerCase();
    const counts = new Map();
    for (const {company} of people) counts.set(key(company), (counts.get(key(company)) || 0) + 1);
    return companies.map(({name, why, searches}) => ({
      company: name, line: why, searches, contacted: counts.get(key(name)) || 0
    }));
  }

  function companyGroups(page) {
    if (!page.companies.length) return page.groups;
    return [...page.groups, {
      id: topGroup, label: 'Companies to know', total: page.companies.length, targets: topCompanyTargets(page)
    }];
  }

  function showMoreLabel(remaining) {
    return remaining > 0 ? `Show ${Math.min(targetPageSize, remaining)} more` : '';
  }

  function shownLine(listed, total) {
    return total > listed ? `${listed} of ${total} shown. More come up as you invite people or press Not now.` : '';
  }

  function invitePayload(target, {name, audience}, isTop) {
    const person = {name, company: target.company, audience};
    if (isTop) return {...person, reason: 'stack'};
    return {...person, reason: target.reason, application_id: target.application_id, job_id: target.job_id};
  }

  function stagePill(stage) {
    return element('span', `pill plain ${stageColors[stage]}`, stages[stage]);
  }

  function audienceRole(person) {
    return data.audiences.find(audience => audience.id === person.audience).role;
  }

  function roleChoices() {
    return data.audiences.map(({id, role}) => [id, role]);
  }

  function renderWeek() {
    const {week} = data;
    const line = weekLine(week);
    const meter = $('#connect-week');
    meter.setAttribute('aria-label', `${week.sent} of ${week.goal} invites sent this week. ${line}`);
    const progress = element('progress', 'connect-track');
    progress.max = week.goal;
    progress.value = Math.min(week.sent, week.goal);
    const value = element('div', 'connect-week-value');
    value.append(element('b', '', week.sent), element('span', '', `of ${week.goal} invites`));
    meter.replaceChildren(element('span', 'eyebrow', 'This week'), value, progress, element('small', '', line));
    meter.hidden = false;
  }

  function dueLine(person) {
    if (person.due === 'message') return `Accepted ${relativeDate(person.stage_date)}. Send your message.`;
    if (person.due === 'accepted') return `Invited ${dateAge(person.date)} days ago. Did they accept?`;
    return `No reply for ${dateAge(person.stage_date)} days. Send one follow-up, then let it rest.`;
  }

  function renderDue() {
    $('#connect-due').hidden = !data.due.length;
    $('#connect-due-count').textContent = data.due.length;
    const list = $('#connect-due-rows');
    list.replaceChildren();
    for (const person of data.due) {
      const row = element('div', 'connect-due-row');
      const dot = element('i', 'connect-due-dot');
      dot.setAttribute('aria-hidden', 'true');
      const detail = element('div');
      const role = audienceRole(person) + (person.company ? ` at ${person.company}` : '');
      detail.append(element('b', '', person.name), document.createTextNode(` · ${role}`),
        element('small', 'subtle', dueLine(person)));
      const actions = element('div', 'actions');
      if (person.due !== 'accepted') {
        const isMessage = person.due === 'message';
        const text = isMessage ? person.message : person.follow_up;
        const label = isMessage ? 'Copy message' : 'Copy follow-up';
        const fallback = field(label.slice(5), text, {type: 'textarea', length: 5000});
        fallback.readOnly = true;
        fallback.hidden = true;
        detail.append(fallback);
        actions.append(button(label, 'btn sm primary', () => copy(text, () => {
          fallback.hidden = false;
          return fallback;
        })));
      }
      for (const [index, [label, action]] of stageActions[person.due].entries()) {
        actions.append(button(label, index ? 'btn sm ghost' : 'btn sm', event =>
          save(event.currentTarget, `/people/${person.id}/action`, 'POST', {action},
            {afterRefresh: focusFirst('#connect-due-rows button', '#connect-groups .on')})));
      }
      row.append(dot, detail, actions);
      list.append(row);
    }
  }

  function searchAddress(search) {
    return (useGoogle && search.google) || search.linkedin;
  }

  function targetId(company) {
    return 'connect-target-' + encodeURIComponent(company);
  }

  function emptyMessage(title, description) {
    const empty = element('div', 'connect-empty');
    empty.append(element('b', '', title));
    if (description) empty.append(element('p', '', description));
    return empty;
  }

  function inviteForm(target, state, isTop, firstLink) {
    const form = element('form', 'connect-invite-form');
    const line = element('div', 'connect-log-line');
    const placeholder = 'Name of the person you invited';
    const name = field(`${placeholder} at ${target.company}`, state.name, {placeholder});
    name.id = targetId(target.company) + '-name';
    name.required = true;
    name.autocomplete = 'off';
    const submit = element('button', 'btn primary', 'Save');
    submit.type = 'submit';
    const actions = element('div', 'actions');
    actions.append(submit, button('Cancel', 'connect-text-button connect-quiet', () => {
      openInvite = null;
      form.remove();
      firstLink.focus({preventScroll: true});
    }));
    line.append(name, segment('Their role', roleChoices(), state.audience, audience => {
      state.audience = audience;
      update();
    }), actions);
    form.append(line);

    let words, fallback;
    if (target.drafts) {
      const note = element('div', 'connect-note');
      const label = element('b', '', 'Note for the invite ');
      label.append(element('span', '', '· optional, free accounts get about five a month'));
      words = element('p');
      fallback = field('Note for the invite', '', {type: 'textarea', length: 5000});
      fallback.readOnly = true;
      fallback.hidden = true;
      note.append(label, button('Copy note', 'connect-text-button', () => copy(words.textContent, () => {
        words.hidden = true;
        fallback.hidden = false;
        return fallback;
      })), words, fallback);
      form.append(note);
    }
    const error = element('p', 'error');
    error.setAttribute('role', 'alert');
    error.hidden = true;
    form.append(error);

    function update() {
      submit.disabled = !/\p{L}/u.test(state.name);
      if (words) words.textContent = fallback.value = inviteNote(target.drafts[state.audience], state.name);
    }

    name.addEventListener('input', () => {
      state.name = name.value;
      update();
    });
    form.addEventListener('submit', event => {
      event.preventDefault();
      if (submit.disabled) return;
      save(submit, '/people', 'POST', invitePayload(target, state, isTop), {
        error, announcement: 'Saved. The tracker asks again in 7 days.',
        onSaved: () => {
          if (openInvite !== state) return;
          openInvite = null;
          form.remove();
          firstLink.focus({preventScroll: true});
        },
        afterRefresh: () => {
          if (!openInvite) focusFirst(`#${CSS.escape(targetId(target.company))} .connect-find a`, '#connect-groups .on')();
        }
      });
    });
    update();
    return form;
  }

  function targetRow(target, isTop) {
    const row = element('article', 'connect-target');
    row.id = targetId(target.company);
    const logo = element('span', 'connect-logo', [...target.company][0]?.toUpperCase());
    logo.setAttribute('aria-hidden', 'true');
    const text = element('div', 'connect-target-text');
    const title = element('h3', '', target.company);
    if (target.contacted) title.append(' ', element('em', '', `${target.contacted} invited`));
    text.append(title, element('p', '', target.line));
    const searches = element('div', 'connect-find');
    target.searches.forEach((search, index) => {
      const link = external(search.label + ' ↗', searchAddress(search),
        index ? 'btn' : 'btn connect-first-search');
      if (link.tagName === 'A') {
        link.id = row.id + '-' + search.audience;
        link.addEventListener('click', () => {
          // Keep the pressed anchor attached so its new-tab action can finish.
          let form = row.querySelector('.connect-invite-form');
          if (form) {
            const roleIndex = data.audiences.findIndex(audience => audience.id === search.audience);
            form.querySelector('.seg').children[roleIndex].click();
          } else {
            $('#connect-targets .connect-invite-form')?.remove();
            openInvite = {company: target.company, audience: search.audience, name: ''};
            form = inviteForm(target, openInvite, isTop, searches.querySelector('a'));
            row.append(form);
          }
          form.querySelector('input').focus();
        });
      }
      searches.append(link);
    });
    row.append(logo, text, searches);
    if (!isTop) {
      const skip = button('Not now', 'connect-text-button connect-quiet connect-skip', event =>
        save(event.currentTarget, '/skips', 'POST', {company: target.company}, {
          announcement: 'Hidden for 30 days.', refreshShared: false,
          afterRefresh: focusFirst('#connect-targets .connect-find a', '#connect-groups .on')
        }));
      skip.setAttribute('aria-label', `Not now: ${target.company}`);
      row.append(skip);
    }
    if (openInvite?.company === target.company) row.append(inviteForm(target, openInvite, isTop, searches.querySelector('a')));
    return row;
  }

  function renderStanding() {
    const list = $('#connect-standing');
    list.hidden = !data.searches.length;
    list.replaceChildren(element('span', '', 'Or search all of LinkedIn'),
      ...data.searches.map(search => external(search.label + ' ↗', searchAddress(search))));
  }

  function renderTargets(group) {
    const list = $('#connect-targets');
    const limit = shown.get(group.id) || targetPageSize;
    const targets = group.targets.slice(0, limit);
    if (openInvite && !targets.some(target => target.company === openInvite.company)) openInvite = null;
    list.replaceChildren(...targets.map(target => targetRow(target, group.id === topGroup)));
    if (!targets.length) list.append(emptyMessage('Nothing here right now.',
      group.id === 'applied' ? 'Apply to a match first, or pick another tab.' : ''));

    const footer = $('#connect-search-footer');
    const more = showMoreLabel(group.targets.length - limit);
    const limitLine = element('div', 'subtle', useGoogle ? 'The buttons search Google now. ' : 'LinkedIn search limit reached? ');
    const toggle = button(useGoogle ? 'Use LinkedIn' : 'Use Google', 'connect-text-button', () => {
      useGoogle = !useGoogle;
      renderTargets(group);
      renderStanding();
      $('#connect-search-provider').focus({preventScroll: true});
    });
    toggle.id = 'connect-search-provider';
    limitLine.append(toggle);
    const showMore = more ? button(more, 'btn ghost', () => {
      shown.set(group.id, limit + targetPageSize);
      renderTargets(group);
      document.getElementById(targetId(group.targets[limit].company)).querySelector('.connect-find a')?.focus({preventScroll: true});
    }) : element('span', 'subtle', shownLine(group.targets.length, group.total));
    footer.replaceChildren(showMore, limitLine);
  }

  function renderGroups() {
    const groups = companyGroups(data);
    const selected = groups.find(group => group.id === activeGroup) || groups.find(group => group.targets.length) || groups[0];
    activeGroup = selected.id;
    const tabs = $('#connect-groups');
    tabs.replaceChildren();
    for (const group of groups) {
      const item = button(group.label, '', () => {
        if (activeGroup === group.id) return;
        openInvite = null;
        activeGroup = group.id;
        for (const peer of tabs.children) pressed(peer, peer === item);
        renderTargets(group);
      });
      item.id = 'connect-tab-' + group.id;
      item.append(element('span', 'connect-tab-count', ' ' + group.total));
      pressed(item, group.id === activeGroup);
      tabs.append(item);
    }
    renderTargets(selected);
    renderStanding();
  }

  function renderPeople() {
    const list = $('#connect-people-rows');
    const footer = $('#connect-people-footer');
    const people = filter === 'all' ? data.people : data.people.filter(person => person.stage === filter);
    list.replaceChildren();
    footer.hidden = showAllPeople || people.length <= peoplePageSize;
    footer.replaceChildren();
    if (!people.length) list.append(emptyMessage('Nobody yet.',
      'Save the name of the first person you invite. They show up here with what happens next.'));
    const today = localDate();
    for (const person of people.slice(0, showAllPeople ? people.length : peoplePageSize)) {
      const row = element('div', 'connect-person');
      const who = element('div', 'connect-person-name');
      const name = element('b');
      name.append(external(person.name, person.profile_url));
      const detail = [audienceRole(person), person.company].filter(Boolean).join(' · ');
      who.append(name, element('span', 'subtle', detail ? ' · ' + detail : ''));
      const next = nextStep(person, today);
      const edit = button('Edit', 'connect-text-button connect-quiet', () => openPerson(person, edit));
      edit.id = `connect-edit-${person.id}`;
      edit.setAttribute('aria-label', `Edit ${person.name}`);
      row.append(who, stagePill(person.stage),
        element('span', next.due ? 'subtle connect-next-due' : 'subtle', next.text), edit);
      list.append(row);
    }
    if (!footer.hidden) footer.append(button(`Show all ${people.length}`, 'btn ghost', () => {
      showAllPeople = true;
      renderPeople();
      focusFirst(`#connect-edit-${people[peoplePageSize].id}`, '#connect-add')();
    }));
  }

  function renderFilters() {
    const chips = $('#connect-filters');
    const options = stageChips(data.people);
    chips.hidden = !options.length;
    chips.replaceChildren();
    if (!options.some(([value]) => value === filter)) filter = 'all';
    for (const [value, label] of options) {
      const chip = button(label, '', () => {
        if (filter === value) return;
        filter = value;
        showAllPeople = false;
        for (const peer of chips.children) pressed(peer, peer === chip);
        renderPeople();
      });
      chip.id = 'connect-filter-' + value;
      pressed(chip, filter === value);
      chips.append(chip);
    }
    renderPeople();
  }

  function renderPitch() {
    const input = $('#connect-pitch');
    // A refresh after another save leaves a line that is still being written.
    if (input.value === input.defaultValue) input.value = data.pitch;
    input.defaultValue = data.pitch;
    $('#connect-pitch-form').onsubmit = event => {
      event.preventDefault();
      const pitch = input.value;
      save($('#connect-pitch-save'), '/pitch', 'PUT', {pitch}, {
        error: $('#connect-pitch-error'), announcement: 'Saved.', refreshShared: false,
        onSaved: () => { input.defaultValue = pitch; }
      });
    };
  }

  function openPerson(person, trigger) {
    const dialog = $('#connect-person-dialog');
    const form = element('form');
    const head = element('div', 'dialog-heading card-h');
    const title = element('h2', '', person?.name || 'Add a person');
    title.id = 'connect-dialog-title';
    head.append(title);
    if (person) head.append(stagePill(person.stage));
    const grid = element('div', 'form-grid connect-person-form');
    let audience = person?.audience || 'recruiter';
    let stage = person?.stage;
    const inputs = {};
    function input(label, key, options, full = true) {
      const wrapper = element('label', full ? 'full' : '', label);
      inputs[key] = field(label, person?.[key] || '', options);
      wrapper.append(inputs[key]);
      grid.append(wrapper);
    }
    function choices(label, entries, selected, select) {
      const wrapper = element('div', 'full connect-form-choice');
      wrapper.append(element('span', '', label), segment(label, entries, selected, select));
      grid.append(wrapper);
    }
    input('Name', 'name', {}, false);
    input('Company', 'company', {}, false);
    inputs.name.required = inputs.company.required = true;
    choices('Their role', roleChoices(), audience, value => { audience = value; });
    if (person) choices('Where it stands', Object.entries(stages), stage, value => { stage = value; });
    input('Profile link', 'profile_url', {type: 'url', length: 2048});
    if (person) {
      input('Message after they accept', 'message', {type: 'textarea', length: 5000, rows: 4});
      input('Follow-up', 'follow_up', {type: 'textarea', length: 5000, rows: 3});
    }
    input('My note', 'note', {length: 5000, placeholder: 'What you talked about, what to do next'});

    const error = element('p', 'error');
    error.setAttribute('role', 'alert');
    error.hidden = true;
    const footer = element('div', 'dialog-footer');
    const submit = element('button', 'btn primary', 'Save');
    submit.type = 'submit';
    footer.append(button('Cancel', 'btn ghost', () => dialog.close()), submit);
    form.append(head, grid, error, footer);
    form.addEventListener('submit', event => {
      event.preventDefault();
      const payload = Object.fromEntries(Object.entries(inputs).map(([key, node]) => [key, node.value]));
      payload.audience = audience;
      if (person) payload.stage = stage;
      save(submit, person ? `/people/${person.id}` : '/people', person ? 'PUT' : 'POST', payload, {
        error, announcement: person ? 'Saved.' : 'Saved. The tracker asks again in 7 days.',
        onSaved: () => dialog.close(),
        afterRefresh: () => (document.getElementById(trigger.id) || $('#connect-filters .on') || $('#connect-add')).focus({preventScroll: true})
      });
    });
    dialog.addEventListener('close', () => trigger.focus({preventScroll: true}), {once: true});
    dialog.replaceChildren(form);
    dialog.showModal();
    inputs.name.focus();
  }

  async function refresh() {
    if (loading) return loading;
    errorAt('#connect-error', '');
    $('#connect-loading').hidden = Boolean(data);
    loading = (async () => {
      try {
        data = await api('/api/connect');
        const focused = document.activeElement;
        renderWeek();
        renderDue();
        renderGroups();
        renderFilters();
        renderPitch();
        const add = $('#connect-add');
        add.onclick = () => openPerson(null, add);
        $('#connect-content').hidden = false;
        if (!focused.isConnected && !$('#view-connect').hidden) {
          (document.getElementById(focused.id) || $('#connect-groups .on')).focus({preventScroll: true});
        }
      } catch (error) {
        errorAt('#connect-error', error.message);
      } finally {
        $('#connect-loading').hidden = true;
        loading = null;
      }
    })();
    return loading;
  }

  async function save(control, route, method, payload, options = {}) {
    if (saving) return;
    saving = true;
    control.setAttribute('aria-disabled', 'true');
    if (options.error) {
      options.error.hidden = true;
      options.error.textContent = '';
    } else errorAt('#connect-error', '');
    try {
      await api('/api/connect' + route, {
        method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)
      });
      const scroll = window.scrollY;
      options.onSaved?.();
      if (options.announcement) toast(options.announcement);
      if (loading) await loading;
      await refresh();
      if (!$('#view-connect').hidden) {
        window.scrollTo(0, scroll);
        options.afterRefresh?.();
      }
      if (options.refreshShared !== false) {
        await loadActivities();
        loadReport(true);
      }
    } catch (error) {
      if (options.error) {
        options.error.textContent = error.message;
        options.error.hidden = false;
      } else {
        errorAt('#connect-error', error.message);
        toast(error.message);
      }
    } finally {
      saving = false;
      control.removeAttribute('aria-disabled');
      if (document.activeElement === document.body && !$('#view-connect').hidden) {
        (control.isConnected ? control : $('#connect-groups .on'))?.focus({preventScroll: true});
      }
    }
  }

  function navigate(route) {
    if (route === 'connect') refresh();
    else if ($('#connect-person-dialog').open) $('#connect-person-dialog').close();
  }

  if (typeof module !== 'undefined') {
    module.exports = {fillGreetings, inviteNote, weekLine, nextStep, stageChips, topCompanyTargets, companyGroups, showMoreLabel, shownLine, invitePayload};
  }
  return {navigate};
})();

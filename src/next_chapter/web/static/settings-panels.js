/* Search criteria editor (Job matches settings). */
(() => {
  if (!$('#criteria-panel')) return;
  let loaded = {}, filled = '';  // The answer that filled the card last, and the text it put into the box.
  const send = (url, method, body) => api(url, {method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})});

  function say(selector, message, bad) {
    const node = $(selector);
    node.textContent = message || '';
    node.className = bad ? 'error' : 'subtle';
    node.hidden = !message;
  }

  function readCriteria() {
    try { return JSON.parse($('#criteria-json').value); }
    catch { throw new Error('The box under Every rule (JSON) is not valid JSON. Fix it or press Reload.'); }
  }

  function describe(rules) {
    const place = rules.location;
    const stacks = Object.values(rules.stacks), main = stacks.flatMap(stack => stack.primary_terms || []);
    const lines = [
      !stacks.length ? 'Choose your role in Settings first.'
        : main.length ? `Main technologies: ${main.join(', ')}.` : 'No technologies listed, so jobs are matched by their title alone.',
      place.country
        ? `Home: ${place.country}${place.cities.length ? ' (' + place.cities.join(', ') + ')' : ''}; elsewhere at home ${place.other_cities === 'any' ? 'any work mode' : 'only if fully remote'}. ` +
          `No visa needed: ${[...new Set([place.country, ...place.visa_free])].join(', ')}. Also looking in: ${place.look_in.join(', ') || 'nowhere else'}. Languages: ${place.languages.join(', ')}.`
        : 'Set where you live in Settings first.',
      rules.exclude_title_pattern ? 'Internship and trainee titles are hidden.' : 'Internship titles are shown.',
    ];
    return lines;
  }

  function fillCriteria(payload) {
    const criteria = payload.criteria;
    loaded = payload;
    const list = $('#criteria-summary');
    list.replaceChildren(...describe(criteria).map(text => linkSettings(element('li'), text)));
    $('#criteria-json').value = filled = JSON.stringify(criteria, null, 2);
    $('#criteria-interns').checked = !!criteria.exclude_title_pattern;
    $('#criteria-custom').textContent = payload.custom ? 'Using your saved file' : 'Using built-in defaults';
  }

  function quickEdit() {
    try {
      const rules = readCriteria();
      if (!$('#criteria-interns').checked) rules.exclude_title_pattern = '';
      // Without the key the rule follows the role and level again.
      else if (!rules.exclude_title_pattern) delete rules.exclude_title_pattern;
      $('#criteria-json').value = JSON.stringify(rules, null, 2);
      say('#criteria-message', '');
    } catch (error) { say('#criteria-message', error.message, true); }
  }

  async function loadCriteria() {
    try { fillCriteria(await api('/api/jobs/criteria')); say('#criteria-message', ''); }
    catch (error) { say('#criteria-message', error.message, true); }
  }

  async function saveCriteria() {
    try {
      const rules = readCriteria();
      // The box holds every rule, so saving it after a change of role would store the rules of the old role as the user's own.
      const now = await api('/api/jobs/criteria');
      // The revision leaves out the source switches, and the box would switch them back.
      if (now.revision !== loaded.revision
          || ['sources_off', 'sources_on'].some(key => String(now.criteria[key]) !== String(loaded.criteria[key]))) {
        throw new Error('The rules changed after this page loaded them, for example with your role. Press Reload, then edit them again.');
      }
      const result = await send('/api/jobs/criteria', 'PUT', rules);
      fillCriteria(result);
      say('#criteria-message', `Saved. ${result.changed} of ${result.rescored} stored jobs were re-scored. Reload saved results to see them.`);
      if (typeof loadJobs === 'function') loadJobs();
    } catch (error) { say('#criteria-message', error.message, true); }
  }

  async function resetCriteria() {
    if (!confirm('Go back to the built-in criteria? Your saved file is kept as a .bak copy.')) return;
    try {
      const result = await send('/api/jobs/criteria/reset', 'POST');
      fillCriteria(result);
      say('#criteria-message', `Defaults restored. ${result.changed} stored jobs were re-scored.`);
      if (typeof loadJobs === 'function') loadJobs();
    } catch (error) { say('#criteria-message', error.message, true); }
  }

  // A tab only hides the other pane, so what was typed into the box stays.
  const tabs = ['summary', 'json'];
  for (const chosen of tabs) $('#criteria-tab-' + chosen).addEventListener('click', () => {
    for (const id of tabs) {
      $('#criteria-tab-' + id).classList.toggle('on', id === chosen);
      $('#criteria-tab-' + id).setAttribute('aria-selected', String(id === chosen));
      $('#criteria-pane-' + id).hidden = id !== chosen;
    }
  });
  $('#criteria-interns').addEventListener('change', quickEdit);
  $('#criteria-save').addEventListener('click', saveCriteria);
  $('#criteria-reload').addEventListener('click', loadCriteria);
  $('#criteria-reset').addEventListener('click', resetCriteria);
  // The role, the place and the switches change the rules. Rules that were edited here and not saved stay in the box.
  document.addEventListener('settings-saved', () => { if ($('#criteria-json').value === filled) loadCriteria(); });
  loadCriteria();
})();

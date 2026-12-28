const News = (() => {
  const dateFormatter = new Intl.DateTimeFormat('en-GB', {day:'numeric', month:'short'});
  const timeFormatter = new Intl.DateTimeFormat('en-GB', {hour:'2-digit', minute:'2-digit', hourCycle:'h23'});
  const notes = {
    top:'The 12 stories with the most points on the Hacker News front page. A title opens the article, the comment count opens the discussion.',
    stack:'The newest posts of the last 30 days from the feeds that fit your role and technologies. The list is a file you can edit.',
    watch:'The two newest videos of the last 30 days from each channel that fits your role and technologies. A video opens on YouTube. "Quick watch" marks channels that usually post videos under ten minutes: the feed does not give a video\'s length.',
  };
  const topicColors = ['ok', 'info', 'warn', 'violet', 'news-neutral'];
  const all = {label:'All', matches:() => true};
  const quick = {label:'Quick watches', matches:item => item.short || item.quick};
  let data = null, pending = null, active = 'top', selected = 0;
  let requestError = '', savedURLs = new Set();
  const saving = new Set();
  const buttons = new Map();

  function relativeTime(value, now = Date.now()) {
    if (!value || !Number.isFinite(Date.parse(value))) return '';
    const minutes = Math.max(0, Math.floor((now - Date.parse(value)) / 60000));
    if (!minutes) return 'just now';
    if (minutes < 60) return `${minutes} minute${minutes === 1 ? '' : 's'} ago`;
    const hours = Math.floor(minutes / 60);
    if (hours < 24) return `${hours} hour${hours === 1 ? '' : 's'} ago`;
    const days = Math.floor(hours / 24);
    if (days === 1) return 'yesterday';
    return days < 7 ? `${days} days ago` : dateFormatter.format(new Date(value));
  }

  function choices(section, items) {
    const field = section === 'stack' ? 'topic' : 'group';
    const labels = new Set(items.map(item => item[field]).filter(Boolean));
    const options = section === 'watch' ? [all, quick] : [all];
    for (const label of labels) options.push({label, matches:item => item[field] === label});
    return options.map(option => ({...option, count:items.filter(option.matches).length}));
  }

  function topicColor(topic, items) {
    const topics = [...new Set(items.map(item => item.topic))];
    return topicColors[topics.indexOf(topic) % topicColors.length];
  }

  function externalLink(url, text, className = '') {
    if (!isSafeLink(url)) return element('span', className, text);
    const link = element('a', className, text);
    link.href = url;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    return link;
  }

  function isSaved(url, rows) {
    return rows.some(activity => activity.resource_url === url);
  }

  function updateSaveButton(button, url) {
    const saved = savedURLs.has(url) || isSaved(url, activities);
    button.textContent = saved ? 'Saved' : 'Save to Prep';
    button.classList.toggle('done', saved);
    button.disabled = saved || saving.has(url) || !isSafeLink(url);
  }

  function syncSaved() {
    for (const [button, url] of buttons) updateSaveButton(button, url);
  }

  function saveButton(item) {
    const button = element('button', 'btn news-save');
    button.type = 'button';
    buttons.set(button, item.url);
    updateSaveButton(button, item.url);
    button.addEventListener('click', async () => {
      saving.add(item.url);
      syncSaved();
      try {
        await api('/api/activities', {
          method:'POST', headers:{'Content-Type':'application/json'},
          body:JSON.stringify({
            kind:'system_design', name:Array.from(item.title).slice(0, 300).join(''),
            date:localDate(), topic:'From News', resource_url:item.url,
          }),
        });
        savedURLs.add(item.url);
        toast('Saved to Prep.');
        await loadActivities();
        loadReport(true);
      } catch (error) {
        toast(error.message);
      } finally {
        saving.delete(item.url);
        syncSaved();
      }
    });
    return button;
  }

  function titleLink(item) {
    const heading = element('h3');
    heading.append(externalLink(item.url, item.title));
    return heading;
  }

  function storyRow(item, index) {
    const row = element('article', 'news-story');
    const body = element('div');
    const meta = element('p', 'news-meta');
    meta.append([item.source, relativeTime(item.published), ''].join(' · '),
      element('strong', '', item.points), ` point${item.points === 1 ? '' : 's'} · `,
      externalLink(item.discussion, `${item.comments} comment${item.comments === 1 ? '' : 's'}`));
    body.append(titleLink(item), meta);
    const actions = element('div', 'news-story-actions');
    actions.append(saveButton(item));
    row.append(element('span', 'news-rank', index + 1), body, actions);
    return row;
  }

  function itemFooter(item, detail) {
    const footer = element('footer');
    footer.append(element('span', '', detail), saveButton(item));
    return footer;
  }

  function postCard(item, index, items) {
    const card = element('article', 'card news-post');
    const published = Date.parse(item.published);
    const detail = [item.source, Number.isFinite(published) ? dateFormatter.format(published) : ''];
    card.append(element('span', `pill plain ${topicColor(item.topic, items)}`, item.topic), titleLink(item),
      itemFooter(item, detail.filter(Boolean).join(' · ')));
    return card;
  }

  function videoCard(item) {
    const card = element('article', 'card news-video');
    const thumb = externalLink(item.url, undefined, 'news-thumb');
    thumb.setAttribute('aria-label', `Watch on YouTube: ${item.title}`);
    if (/^https:\/\/i\.ytimg\.com\/vi\/[A-Za-z0-9_-]{11}\/mqdefault\.jpg$/.test(item.thumbnail)) {
      const img = element('img');
      img.loading = 'lazy';
      img.decoding = 'async';
      img.referrerPolicy = 'no-referrer';
      img.alt = '';
      img.addEventListener('error', () => img.remove(), {once:true});
      img.src = item.thumbnail;
      thumb.append(img);
    }
    if (item.short || item.quick) thumb.append(element('span', 'pill plain', item.short ? 'Short' : 'Quick watch'));
    const body = element('div', 'news-video-body');
    body.append(titleLink(item), itemFooter(item, [item.channel, relativeTime(item.published)].filter(Boolean).join(' · ')));
    card.append(thumb, body);
    return card;
  }

  function renderItems(section, items, option = all) {
    const list = $('#news-list');
    const shown = items.filter(option.matches);
    buttons.clear();
    list.className = shown.length ? (section === 'top' ? 'card news-stories' : 'news-grid') : '';
    const render = {top:storyRow, stack:postCard, watch:videoCard}[section];
    const empty = section === 'watch' ? 'No videos yet.' : 'Nothing here yet. Press Refresh when you are online.';
    list.replaceChildren(...(shown.length ? shown.map((item, index) => render(item, index, items)) : [element('p', 'subtle news-empty', empty)]));
  }

  function render() {
    const sections = data?.sections || {};
    const section = sections[active] || {};
    const items = section.items || [];
    const date = Date.parse(data?.fetched_at);
    $('#news-updated').textContent = Number.isFinite(date)
      ? `Updated ${dateFormatter.format(date)}, ${timeFormatter.format(date)} · refreshes once a day` : '';
    for (const button of document.querySelectorAll('[data-news-section]')) {
      const name = button.dataset.newsSection;
      const on = name === active;
      button.classList.toggle('on', on);
      button.setAttribute('aria-pressed', on);
      button.querySelector('span').textContent = sections[name]?.items?.length || 0;
    }
    errorAt('#news-status', requestError || section.error || section.note || '');
    $('#news-note').textContent = notes[active];
    const chips = $('#news-chips');
    const options = active !== 'top' && items.length ? choices(active, items) : [];
    if (!options[selected]?.count) selected = 0;
    chips.hidden = !options.length;
    chips.replaceChildren(...options.map((option, index) => {
      const button = element('button', '', `${option.label} ${option.count}`);
      button.type = 'button';
      button.setAttribute('aria-pressed', index === selected);
      button.addEventListener('click', () => {
        selected = index;
        for (const [position, chip] of Array.from(chips.children).entries()) {
          chip.setAttribute('aria-pressed', position === index);
        }
        renderItems(active, items, option);
      });
      return button;
    }));
    renderItems(active, items, options[selected]);

    const channels = $('#news-channels');
    const links = active === 'watch' ? section.channels || [] : [];
    channels.hidden = !links.length;
    channels.replaceChildren(...(links.length ? [
      element('strong', '', 'Channels'),
      ...links.map(channel => externalLink(channel.url, `${channel.name} ↗`)),
    ] : []));
  }

  async function load(force = false) {
    if (pending) return pending;
    $('#news-refresh').disabled = true;
    pending = (async () => {
      try {
        data = await api(force ? '/api/news/refresh' : '/api/news', force ? {method:'POST', headers:{'Content-Type':'application/json'}, body:'{}'} : {});
        requestError = '';
      } catch (error) {
        requestError = `News is unavailable. ${error.message}`;
      } finally {
        $('#news-refresh').disabled = false;
        pending = null;
        if (!$('#view-news').hidden) render();
      }
    })();
    return pending;
  }

  function bind() {
    $('#news-refresh').addEventListener('click', () => load(true));
    for (const button of document.querySelectorAll('[data-news-section]')) {
      button.addEventListener('click', () => {
        if (button.dataset.newsSection === active) return;
        active = button.dataset.newsSection;
        selected = 0;
        render();
      });
    }
    document.addEventListener('news-activities-loaded', syncSaved);
  }

  return {load, bind, relativeTime, choices, externalLink, isSaved, updateSaveButton};
})();

function loadNews(force = false) {
  return News.load(force);
}

News.bind();

/* World chat and scoreboard drawn over the map, shared by the species lab
 * and the world observatory.
 *
 *   chat (bottom left)   new lines float over the map and fade after a few
 *                        seconds; Enter opens the input and the whole log,
 *                        Enter sends, Esc closes. Grey lines are world notices.
 *   scoreboard (top right)  the server's objective (cells, peak, kills or
 *                        alive), ten rows at most, your species highlighted.
 *   player list          hold Tab over the map (or click the scoreboard
 *                        heading) for every species, every column and the
 *                        server's records.
 *
 * new CellMapOverlay.MapOverlay({frame, colorFor, send?, avoid?, isBlocked?})
 *   send(text) -> Promise   omit it for a read-only chat (the observatory).
 *   avoid                  elements at the bottom of the frame (a command
 *                          bar, a notice) the chat should sit above.
 * Names and messages come from players: everything is written with textContent.
 */
(function (root) {
  'use strict';
  const SHOW_MS = 10000;       // how long a new line floats over the map
  const FADE_MS = 1500;        // ...the last part of which it fades out
  const FLOAT_LINES = 8;
  const SCOREBOARD_ROWS = 10;
  const COLOR = /^#[0-9a-f]{6}$/i;

  function el(tag, className, text) {
    const node = root.document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = String(text);
    return node;
  }

  function isField(target) {
    return !!target && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT|BUTTON|A)$/.test(target.tagName));
  }

  class MapOverlay {
    constructor(options) {
      this.frame = options.frame;
      this.colorFor = options.colorFor || (() => '#888');
      this.sendText = options.send || null;
      this.avoid = options.avoid || [];
      this.isBlocked = options.isBlocked || (() => false);
      this.messages = [];
      this.seenAt = new Map();      // message id -> when this page first saw it
      this.primed = false;          // history present at load never floats
      this.isOpen = false;
      this.listHeld = false;
      this.listPinned = false;
      this.over = false;
      this.board = null;
      this.players = [];
      this.ownId = null;
      this.canSend = false;
      this.build();
      this.listen();
      this.timer = root.setInterval(() => this.tick(), 400);
    }

    build() {
      this.chat = el('div', 'overlay-chat');
      this.log = el('ol', 'overlay-log');
      this.log.setAttribute('aria-label', '世界公屏消息');
      this.log.setAttribute('aria-live', 'polite');
      this.chat.append(this.log);
      if (this.sendText) {
        this.form = el('form', 'overlay-compose');
        this.input = el('input');
        Object.assign(this.input, {type: 'text', maxLength: 200, autocomplete: 'off', placeholder: '说点什么，回车发送，Esc 关闭'});
        this.input.setAttribute('aria-label', '输入公屏消息');
        this.status = el('p', 'overlay-status');
        this.status.setAttribute('role', 'status');
        this.form.append(this.input);
        this.chat.append(this.form, this.status);
        this.form.addEventListener('submit', event => { event.preventDefault(); this.submit(); });
        this.input.addEventListener('keydown', event => {
          if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); this.close(); }
        });
      }
      this.hint = el('button', 'overlay-hint', this.sendText ? '回车 聊天' : '公屏');
      this.hint.type = 'button';
      this.hint.title = this.sendText ? '打开公屏（回车）' : '查看公屏记录';
      this.hint.addEventListener('click', () => (this.isOpen ? this.close() : this.open()));
      this.chat.append(this.hint);

      this.score = el('section', 'overlay-score');
      this.score.setAttribute('aria-label', '计分板');
      this.list = el('div', 'overlay-list');
      this.list.setAttribute('role', 'dialog');
      this.list.setAttribute('aria-label', '玩家列表');
      this.list.hidden = true;
      this.frame.append(this.chat, this.score, this.list);
      this.render();
    }

    listen() {
      this.frame.addEventListener('pointerenter', () => { this.over = true; });
      this.frame.addEventListener('pointerleave', () => { this.over = false; });
      root.document.addEventListener('keydown', event => this.keydown(event));
      root.document.addEventListener('keyup', event => {
        if (event.key === 'Tab' && this.listHeld) { this.listHeld = false; this.renderList(); }
      });
      root.addEventListener('blur', () => { if (this.listHeld) { this.listHeld = false; this.renderList(); } });
    }

    mapFocused() {
      const active = root.document.activeElement;
      return this.over || (active && this.frame.contains(active) && active !== this.input);
    }

    keydown(event) {
      if (this.isBlocked() || event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.key === 'Tab' && !this.isOpen && this.mapFocused() && !isField(event.target)) {
        event.preventDefault();
        if (!this.listHeld) { this.listHeld = true; this.renderList(); }
        return;
      }
      if (event.key === 'Enter' && !this.isOpen && this.sendText && !isField(event.target)) {
        event.preventDefault();
        this.open();
      }
    }

    /* ── chat ─────────────────────────────────────────────────────────── */
    open() {
      this.isOpen = true;
      this.chat.classList.add('open');
      this.renderLog();
      this.log.scrollTop = this.log.scrollHeight;
      if (this.input) {
        this.input.disabled = !this.canSend;
        this.input.focus();
      }
    }

    close() {
      if (!this.isOpen) return;
      this.isOpen = false;
      this.chat.classList.remove('open');
      this.renderLog();
      if (this.input && root.document.activeElement === this.input) this.input.blur();
    }

    async submit() {
      const text = this.input.value.trim();
      if (!text) { this.close(); return; }
      if (!this.canSend) return;
      this.input.value = '';
      this.close();
      try {
        await this.sendText(text);
      } catch (error) {
        this.fail(text, error && error.message ? error.message : String(error));
      }
    }

    /* A message did not go through: reopen with it so nothing is lost. */
    fail(text, why) {
      this.open();
      if (this.input && !this.input.value) this.input.value = text;
      this.setStatus('发送失败：' + why, true);
    }

    setStatus(text, isError) {
      if (!this.status) return;
      this.status.textContent = text || '';
      this.status.classList.toggle('error', !!isError);
    }

    /* Whether messages can be sent now, and the line under the input. */
    setComposer(canSend, statusText, isError) {
      this.canSend = !!canSend;
      if (this.input) this.input.disabled = !this.canSend && this.isOpen;
      this.setStatus(statusText, isError);
    }

    setMessages(messages) {
      const list = Array.isArray(messages) ? messages.filter(m => m && Number.isInteger(m.id)
        && typeof m.name === 'string' && typeof m.text === 'string') : [];
      const now = Date.now();
      for (const m of list) if (!this.seenAt.has(m.id)) this.seenAt.set(m.id, this.primed ? now : 0);
      this.primed = true;
      const same = list.length === this.messages.length && list.every((m, i) => m.id === this.messages[i].id);
      this.messages = list;
      if (!same) this.renderLog();
    }

    line(m, withTime) {
      const item = el('li', m.system ? 'overlay-line system' : 'overlay-line');
      if (withTime) {
        const date = new Date(Number(m.timestamp) * 1000);
        if (Number.isFinite(date.getTime())) item.append(el('time', '', date.toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'})));
      }
      if (!m.system) {
        const name = el('strong', '', m.name);
        if (COLOR.test(m.color || '')) name.style.color = m.color;
        item.append(name);
      }
      item.append(el('span', '', m.text));
      return item;
    }

    renderLog() {
      const now = Date.now();
      let shown = this.messages;
      if (!this.isOpen) {
        shown = shown.filter(m => now - (this.seenAt.get(m.id) || 0) < SHOW_MS).slice(-FLOAT_LINES);
      }
      const stick = this.log.scrollHeight - this.log.scrollTop - this.log.clientHeight < 30;
      this.log.replaceChildren(...shown.map(m => {
        const item = this.line(m, this.isOpen);
        if (!this.isOpen && now - this.seenAt.get(m.id) > SHOW_MS - FADE_MS) item.classList.add('fading');
        return item;
      }));
      if (this.isOpen && !shown.length) this.log.append(el('li', 'overlay-line system', '还没有消息。'));
      if (stick || !this.isOpen) this.log.scrollTop = this.log.scrollHeight;
      this.chat.classList.toggle('empty', !shown.length && !this.isOpen);
    }

    /* Keep the chat above whatever else sits at the bottom of the map. */
    layout() {
      const frame = this.frame.getBoundingClientRect();
      let lift = 0;
      for (const node of this.avoid) {
        if (!node || node.hidden) continue;
        const box = node.getBoundingClientRect();
        if (box.height) lift = Math.max(lift, frame.bottom - box.top);
      }
      this.chat.style.bottom = (lift ? lift + 8 : 10) + 'px';
    }

    tick() {
      this.layout();
      if (!this.isOpen && this.log.childElementCount) this.renderLog();
    }

    /* ── scoreboard and player list ───────────────────────────────────── */
    setStandings(board, players, ownId) {
      this.board = board && Array.isArray(board.entries) ? board : null;
      this.players = Array.isArray(players) ? players : [];
      this.ownId = ownId == null ? null : ownId;
      this.render();
    }

    render() {
      this.renderScore();
      this.renderList();
    }

    renderScore() {
      const board = this.board;
      const head = el('button', 'overlay-score-head');
      head.type = 'button';
      head.title = '完整列表（在地图上按住 Tab）';
      head.addEventListener('click', () => { this.listPinned = !this.listPinned; this.renderList(); });
      if (!board) {
        // No scoreboard on this server: just how many species are online.
        head.append(el('span', '', '在线物种'), el('b', '', this.players.length));
        this.score.replaceChildren(head);
        this.score.classList.add('compact');
        return;
      }
      this.score.classList.remove('compact');
      const field = board.field || 'cells';
      head.append(el('span', '', board.title || '细胞数'), el('span', 'key', 'Tab'));
      const rows = el('ol', 'overlay-score-rows');
      const entries = board.entries.slice(0, SCOREBOARD_ROWS);
      const own = board.entries.find(e => e.player_id === this.ownId);
      if (own && !entries.includes(own)) entries.push(own);   // always show where you stand
      for (const entry of entries) {
        const row = el('li', entry.player_id === this.ownId ? 'own' : '');
        if (entry.extinct) row.classList.add('extinct');
        const swatch = el('i', 'swatch');
        swatch.style.background = COLOR.test(entry.color || '') ? entry.color : this.colorFor(entry.player_id);
        row.append(el('span', 'rank', entry.rank), swatch, el('span', 'name', entry.name), el('b', '', entry[field]));
        rows.append(row);
      }
      if (!entries.length) rows.append(el('li', 'empty', '等待物种加入'));
      this.score.replaceChildren(head, rows);
    }

    renderList() {
      const visible = this.listHeld || this.listPinned;
      this.list.hidden = !visible;
      if (!visible) return;
      const head = el('div', 'overlay-list-head');
      head.append(el('strong', '', this.board ? (this.board.title || '排行榜') : '在线物种'));
      const close = el('button', 'btn small', '关闭');
      close.type = 'button';
      close.addEventListener('click', () => { this.listPinned = false; this.listHeld = false; this.renderList(); });
      head.append(close);
      const body = el('div', 'overlay-list-body');
      if (this.board && root.CellLeaderboard) {
        root.CellLeaderboard.render(body, this.board, {ownId: this.ownId, colorFor: this.colorFor});
      } else if (this.players.length) {
        const table = el('table', 'board');
        const tbody = el('tbody');
        for (const p of this.players) {
          const row = el('tr', p.player_id === this.ownId ? 'own' : '');
          const who = el('td', 'who'), label = el('span', 'who-label'), swatch = el('i', 'swatch');
          swatch.style.background = COLOR.test(p.color || '') ? p.color : this.colorFor(p.player_id);
          label.append(swatch, el('span', 'who-name', p.name));
          who.append(label);
          row.append(who, el('td', 'num', p.cells == null ? '—' : p.cells));
          tbody.append(row);
        }
        table.append(tbody);
        body.append(table);
      } else {
        body.append(el('p', 'empty-text', '等待物种加入。'));
      }
      this.list.replaceChildren(head, body);
    }
  }

  root.CellMapOverlay = {MapOverlay};
})(typeof window !== 'undefined' ? window : globalThis);

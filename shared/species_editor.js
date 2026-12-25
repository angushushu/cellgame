/* Cell Tide species lab, "流程图" tab: the species drawn as a flowchart.
 *
 * Presets load a ready flowchart. The tab lists the chart as numbered steps
 * (one line per box and where its exits lead); a step opens the full drag
 * editor (/flow-editor.js) at that box, and its 保存并应用 checks the chart
 * and runs it. Beside
 * the chart are the species settings that are not a per-cell decision: the
 * shape a connected body grows into, budding, bonding newborns, moving as one
 * body and a shared food cue. The client checks everything
 * (/api/compose/check) and turns the design into the Python it runs, which
 * the code tab shows. Served at /species-editor.js.
 */
(function (root) {
  'use strict';
  const GLYPHS = {balanced: '◈', forager: '✳', hunter: '⌁', guardian: '⬡', spider: '✺', cross: '✚', swarm: '⁘'};
  const FORMATIONS = [['free', '自由生长'], ['spider', '蜘蛛'], ['cross', '十字'], ['custom', '自定义']];
  const SWITCHES = [
    ['budding', '长不下去时分出新个体', '形态长成或被挡住后，在旁边繁殖一个不相连的新个体，它再长成同样的形态'],
    ['bond_newborn', '出生时连接', '自由生长时，新生细胞与父细胞相连'],
    ['group_move', '整体移动', '相连的细胞随移动方块一起移动；关掉时相连的细胞不移动'],
    ['collective', '共享线索', '所有细胞朝同一个最强的食物方向移动'],
  ];
  const STARTER_SHAPE = [[0, 0], [-1, 0], [1, 0], [0, -1], [0, 1]];

  function el(tag, className, text) {
    const node = root.document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function clone(value) { return JSON.parse(JSON.stringify(value)); }
  function connected(cells) {
    const keys = new Set(cells.map(p => p.join(',')));
    if (!keys.has('0,0')) return false;
    const seen = new Set(['0,0']), todo = [[0, 0]];
    while (todo.length) {
      const [x, y] = todo.pop();
      for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) {
        const k = (x + dx) + ',' + (y + dy);
        if (keys.has(k) && !seen.has(k)) { seen.add(k); todo.push([x + dx, y + dy]); }
      }
    }
    return seen.size === keys.size;
  }

  class SpeciesEditor {
    /* options: {presets, label, outline, dialog, settings, message, api(path, body), onChange(design), onApplied()} */
    constructor(options) {
      Object.assign(this, options);
      this.library = {};
      this.formations = {};
      this.design = null;
      this.preset = null;
      this.words = {conditions: [], actions: []};
      this.flow = new root.CellFlowEditor.FlowEditor({host: options.dialog, title: '物种流程图', fields: false,
        saveLabel: '保存并应用', freeExit: '原地等待', targets: false,
        save: doc => this.saveDrawn(doc), convert: raw => this.check(raw)});
      this.buildSettings();
    }

    get isOpen() { return this.flow.isOpen; }

    say(text, error) {
      this.message.textContent = text || '';
      this.message.classList.toggle('error', !!error);
    }

    setLibrary(library) {
      this.library = library.presets;
      this.formations = library.formations || {};
      this.words = library.vocabulary;
      this.flow.setWords(library.vocabulary);
      this.renderPresets();
      if (!this.design && this.library.balanced) this.show(this.library.balanced.design, 'balanced');
    }

    renderPresets() {
      this.presets.replaceChildren();
      for (const [name, info] of Object.entries(this.library)) {
        const b = el('button', 'preset' + (name === this.preset ? ' selected' : ''));
        b.type = 'button';
        b.title = info.title;
        b.setAttribute('aria-pressed', String(name === this.preset));
        b.append(el('span', '', GLYPHS[name] || '◇'), info.label);
        b.addEventListener('click', () => this.choose(name));
        this.presets.append(b);
      }
      this.label.textContent = this.preset ? this.library[this.preset].label : '自定义';
    }

    /* Show a design; preset is the name it came from, or null for one of your own. */
    show(design, preset) {
      this.design = clone(design);
      this.preset = preset;
      this.renderOutline();
      this.renderPresets();
      this.renderSettings();
      if (this.onChange) this.onChange(this.current());
    }

    /* The design the client is running, e.g. after a reload of the page. */
    restore(design) {
      const text = JSON.stringify(design);
      const name = Object.keys(this.library).find(n => JSON.stringify(this.library[n].design) === text) || null;
      this.show(design, name);
    }

    choose(name) {
      if (!this.library[name]) return;
      this.show(this.library[name].design, name);
      this.say('已选择' + this.library[name].label + '：点流程图修改，或直接预览、应用到世界。');
    }

    current() { return {flow: this.design.flow, settings: clone(this.design.settings)}; }

    /* Open the drag editor, optionally at one box. */
    edit(nodeId) {
      if (!this.design) return;
      this.flow.open(this.current());
      if (nodeId) this.flow.focusNode(nodeId);
    }

    /* ── the chart as numbered steps ──────────────────────────────────── */
    describe(node) {
      const kind = 'if' in node ? 'conditions' : 'actions';
      const word = this.words[kind].find(w => w.id === (node.if || node.do));
      const text = (word ? word.label : node.if || node.do) + (node.value != null ? ' ' + node.value : '');
      return kind === 'conditions' ? (node.not ? '不是：' : '') + text + '？' : text;
    }

    renderOutline() {
      const flow = this.design.flow, nodes = new Map(flow.nodes.map(n => [n.id, n]));
      const order = [], todo = [flow.start];
      while (todo.length) {   // depth first, 是 before 否, like the generated code
        const id = todo.pop();
        if (!id || order.includes(id) || !nodes.has(id)) continue;
        order.push(id);
        const n = nodes.get(id);
        todo.push(...['else', 'no', 'yes'].map(p => n[p]).filter(Boolean));
      }
      const number = new Map(order.map((id, i) => [id, i + 1]));
      const to = id => (id && number.has(id) ? '→' + number.get(id) : '→等待');
      const list = el('ol', 'flow-outline');
      list.append(el('li', 'flow-start', '开始 ' + to(flow.start)));
      for (const id of order) {
        const n = nodes.get(id), kind = 'if' in n ? 'if' : 'do';
        const item = el('li'), b = el('button', 'flow-step');
        b.type = 'button';
        b.dataset.kind = kind;
        b.title = '在编辑器里打开这一步';
        const then = kind === 'if' ? '是' + to(n.yes) + '  否' + to(n.no) : n.do === 'wait' ? '' : '做不到' + to(n.else);
        b.append(el('span', 'no', String(number.get(id))), el('span', 'what', this.describe(n)), el('span', 'then', then));
        b.addEventListener('click', () => this.edit(id));
        item.append(b);
        list.append(item);
      }
      const loose = flow.nodes.length - order.length;
      if (loose) list.append(el('li', 'flow-loose', '另有 ' + loose + ' 个方块没有从开始连过来，不会执行。'));
      this.outline.replaceChildren(list);
    }

    async check(raw) {
      const reply = await this.api('/api/compose/check', raw && raw.flow ? {design: raw} : {config: raw});
      if (!reply.ok) throw new Error(reply.error);
      return reply.design;
    }

    /* 保存并应用 in the editor: {ok} or {ok: false, error}. */
    async saveDrawn(doc) {
      let design;
      try { design = await this.check(doc); } catch (error) { return {ok: false, error: error.message}; }
      const reply = await this.api('/api/compose/apply', {design});
      if (!reply.ok) return {ok: false, error: reply.error};
      this.show(design, null);
      this.say('流程图已保存并应用，会从下一次决策开始生效。');
      if (this.onApplied) this.onApplied();
      return {ok: true};
    }

    async apply() {
      const reply = await this.api('/api/compose/apply', {design: this.current()});
      if (!reply.ok) throw new Error(reply.error);
      this.say((this.preset ? this.library[this.preset].label : '物种流程图') + '已启用，会从下一次决策开始生效。');
      if (this.onApplied) this.onApplied();
    }

    /* ── settings ─────────────────────────────────────────────────────── */
    buildSettings() {
      const host = this.settings;
      const field = el('div', 'field');
      const label = el('label', '', '形态');
      this.formationSelect = el('select');
      this.formationSelect.id = 'formation';
      label.htmlFor = 'formation';
      for (const [value, text] of FORMATIONS) { const o = el('option', '', text); o.value = value; this.formationSelect.append(o); }
      this.formationSelect.addEventListener('change', () => this.setFormation(this.formationSelect.value));
      field.append(label, this.formationSelect);
      this.shapeRow = el('div', 'shape-row');
      this.shapeGrid = el('div', 'shape-grid');
      this.shapeGrid.setAttribute('role', 'group');
      this.shapeGrid.setAttribute('aria-label', '形态格子：点格子增减细胞，中心格固定');
      this.shapeHint = el('p', 'hint');
      this.shapeRow.append(this.shapeGrid, this.shapeHint);
      host.replaceChildren(field, this.shapeRow);
      this.switches = {};
      for (const [key, text, title] of SWITCHES) {
        const row = el('label', 'behavior');
        row.title = title;
        const input = el('input');
        input.type = 'checkbox';
        input.addEventListener('change', () => this.changeSetting(s => { s[key] = input.checked; }));
        const sw = el('span', 'switch');
        sw.append(input, el('span', 'track'));
        row.append(el('span', 'copy', text), sw);
        host.append(row);
        this.switches[key] = input;
      }
    }

    changeSetting(fn) {
      fn(this.design.settings);
      this.preset = null;
      this.renderPresets();
      this.renderSettings();
      if (this.onChange) this.onChange(this.current());
    }

    shapeOf(settings) {
      return settings.formation === 'custom' ? settings.formation_shape : (this.formations[settings.formation] || []);
    }

    setFormation(name) {
      this.changeSetting(s => {
        if (name === 'custom' && !s.formation_shape.length) s.formation_shape = clone(this.shapeOf(s).length ? this.shapeOf(s) : STARTER_SHAPE);
        s.formation = name;
        if (name !== 'custom') s.formation_shape = [];
      });
    }

    toggleCell(dx, dy) {
      this.changeSetting(s => {
        const cells = clone(this.shapeOf(s)), i = cells.findIndex(([x, y]) => x === dx && y === dy);
        if (i >= 0) cells.splice(i, 1); else cells.push([dx, dy]);
        s.formation = 'custom';
        s.formation_shape = cells.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
      });
    }

    renderSettings() {
      const s = this.design.settings;
      this.formationSelect.value = s.formation;
      for (const [key, input] of Object.entries(this.switches)) input.checked = !!s[key];
      this.switches.bond_newborn.closest('.behavior').hidden = s.formation !== 'free';
      this.switches.budding.closest('.behavior').hidden = s.formation === 'free';
      this.shapeRow.hidden = s.formation === 'free';
      if (s.formation === 'free') return;
      const cells = this.shapeOf(s), on = new Set(cells.map(p => p.join(',')));
      this.shapeGrid.replaceChildren();
      for (let dy = -2; dy <= 2; dy++) for (let dx = -2; dx <= 2; dx++) {
        const key = dx + ',' + dy, b = el('button', 'shape-cell' + (key === '0,0' ? ' core' : ''));
        b.type = 'button';
        b.setAttribute('aria-pressed', String(on.has(key)));
        b.setAttribute('aria-label', (on.has(key) ? '移除' : '加入') + ' ' + key);
        b.disabled = key === '0,0';
        b.addEventListener('click', () => this.toggleCell(dx, dy));
        this.shapeGrid.append(b);
      }
      const ok = cells.length >= 2 && connected(cells);
      this.shapeHint.textContent = ok ? '形态 ' + cells.length + ' 格。点格子就能改成自定义形态；中心格是第一个细胞。' : '格子要连在一起，至少 2 格。';
      this.shapeHint.classList.toggle('error', !ok);
    }
  }

  root.CellSpeciesEditor = {SpeciesEditor};
})(typeof window === 'undefined' ? globalThis : window);

/* Cell Tide flowchart editor, for command macros (the species lab's "指挥宏")
 * and for species themselves (its "流程图" tab).
 *
 * Boxes and arrows: a cell enters at 开始, a question box (判断) leaves by
 * 是 or 否, an action box (动作) is done when possible and otherwise leaves
 * by 做不到. What an exit without an arrow means depends on the use (a macro
 * hands the cell to the species program, a species waits). Boxes come from
 * the palette (drag them onto the canvas, or click one to attach it below the
 * selected box); arrows are dragged from an exit onto another box. Arrows
 * may meet but never loop. The result is the "flow" form of
 * shared/flowgraph.py, checked by the client before saving. The graph itself (layout, loops, conversion) is /flow-model.js. Served at
 * /flow-editor.js.
 */
(function (root) {
  'use strict';
  const {START, W, BOX_H, PORT_DROP, IN_TOP, GRID, GAP_X, GAP_Y, TERMINAL, kindOf, portsOf, heightOf, find, portX, snap,
    fromFlow, toFlow, reachableIds, createsLoop, arrange, route, edgePath} = root.CellFlowModel;
  const MARGIN = 48, MIN_SCALE = .3, MAX_SCALE = 1.6, ZOOM_STEP = 1.15, READABLE = .8;
  const MAX_NODES = 96, HISTORY = 100, DRAG_PX = 4;
  const PORT_LABEL = {next: '↓', yes: '是', no: '否', else: '做不到'};
  const PORT_HELP = {next: '从这里开始', yes: '条件成立时', no: '条件不成立时', else: '这一刻做不到时'};
  const SVG = 'http://www.w3.org/2000/svg';

  /* ── DOM helpers ─────────────────────────────────────────────────────── */
  function el(tag, className, text) {
    const node = root.document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function button(text, className, title, onClick) {
    const b = el('button', className, text);
    b.type = 'button';
    if (title) b.title = title;
    if (onClick) b.addEventListener('click', onClick);
    return b;
  }
  function svg(tag, attrs) {
    const node = root.document.createElementNS(SVG, tag);
    for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
    return node;
  }
  function label(word) { return word.label + (word.target ? '＊' : ''); }

  class FlowEditor {
    /* options: {host, save(doc) -> Promise<{ok, error?}>, convert(raw) -> Promise<doc>,
       keys(current) -> [[value, text]…], title?, fields? (name and hotkey), saveLabel?,
       freeExit? (what an exit with no arrow does), targets? (words may need a target)} */
    constructor(options) {
      Object.assign(this, {title: '流程图宏', fields: true, saveLabel: '保存宏', freeExit: '交给物种程序',
        targets: true, base: {}}, options);
      this.words = {conditions: [], actions: []};
      this.model = null;
      this.view = {x: 0, y: 0, s: 1};
      this.selected = null;     // {node: id} or {from: id, port}
      this.gesture = null;
      this.past = [];
      this.future = [];
      this.note = '';
      this.noteError = false;
      this.build();
      root.addEventListener('pointermove', e => this.onMove(e));
      root.addEventListener('pointerup', e => this.onUp(e));
      root.document.addEventListener('keydown', e => this.onKey(e));
    }

    get isOpen() { return !this.host.hidden; }

    word(kind, id) { return this.words[kind].find(w => w.id === id); }

    build() {
      const host = this.host;
      host.classList.add('flow-dialog');
      const top = el('div', 'flow-top');
      this.nameInput = el('input');
      this.nameInput.maxLength = 24;
      this.nameInput.setAttribute('aria-label', '宏的名字');
      this.keySelect = el('select');
      this.keySelect.setAttribute('aria-label', '快捷键');
      this.cancelButton = button('取消', 'btn small', '不保存，关闭编辑器', () => this.cancel());
      top.append(el('strong', 'flow-title', this.title));
      if (this.fields) top.append(this.labeled('名字', this.nameInput), this.labeled('快捷键', this.keySelect));
      top.append(el('span', 'flow-spacer'),
        button('撤销', 'btn small ghost', 'Ctrl+Z', () => this.undo()), button('重做', 'btn small ghost', 'Ctrl+Y', () => this.redo()),
        button('整理', 'btn small', '自动排列所有方块', () => this.change(() => arrange(this.model), true)),
        button('适应', 'btn small', '让整张图出现在画布里', () => this.fit()),
        this.jsonButton = button('JSON', 'btn small', '查看或粘贴 JSON', () => this.toggleJson()),
        this.cancelButton, button(this.saveLabel, 'btn small primary', '', () => this.saveClick()));
      const main = el('div', 'flow-main');
      this.palette = el('aside', 'flow-palette');
      this.canvas = el('div', 'flow-canvas');
      this.world = el('div', 'flow-world');
      this.edges = svg('svg', {class: 'flow-edges', width: 1, height: 1});
      this.world.append(this.edges);
      this.canvas.append(this.world);
      this.canvas.addEventListener('pointerdown', e => this.onDown(e));
      this.canvas.addEventListener('wheel', e => this.onWheel(e), {passive: false});
      this.jsonPanel = el('aside', 'flow-json');
      this.jsonPanel.hidden = true;
      this.jsonText = el('textarea');
      this.jsonText.spellcheck = false;
      this.jsonText.setAttribute('aria-label', this.title + '的 JSON');
      this.jsonPanel.append(el('strong', '', 'JSON'), this.jsonText, button('从 JSON 读取', 'btn small', '用上面的文本替换整张图', () => this.readJson()));
      main.append(this.palette, this.canvas, this.jsonPanel);
      this.status = el('div', 'flow-status');
      this.status.setAttribute('role', 'status');
      host.replaceChildren(top, main, this.status);
    }

    labeled(text, control) {
      const wrap = el('label', 'flow-field');
      wrap.append(el('span', '', text), control);
      return wrap;
    }

    setWords(words) {
      this.words = words;
      this.palette.replaceChildren();
      for (const [kind, list, title] of [['if', words.conditions, '判断'], ['do', words.actions, '动作']]) {
        this.palette.append(el('div', 'flow-group', title));
        for (const word of list) {
          const item = button(label(word), 'flow-item', '拖到画布上，或单击接在选中的方块下面');
          item.dataset.kind = kind;
          item.dataset.word = word.id;
          item.addEventListener('pointerdown', e => this.paletteDown(e, kind, word));
          this.palette.append(item);
        }
      }
      this.palette.append(el('p', 'flow-help', '从方块下方的“是 / 否 / 做不到”拖出箭头，连到另一个方块。没连线的出口' + this.freeExit + '。' +
        'Delete 删除选中的方块或箭头，Ctrl+Z 撤销，滚轮缩放，拖动空白处平移。' + (this.targets ? '带＊的要在下令时点选目标。' : '')));
    }

    /* ── open / close / save ─────────────────────────────────────────── */
    open(doc) {
      this.model = fromFlow(doc.flow);
      this.base = doc;
      if (this.fields) {
        this.nameInput.value = doc.name || '';
        this.keySelect.replaceChildren(...this.keys(doc.key || '').map(([v, t]) => { const o = el('option', '', t); o.value = v; return o; }));
        this.keySelect.value = doc.key || '';
      }
      this.past = [];
      this.future = [];
      this.selected = null;
      this.dirty = false;
      this.say('');
      this.host.hidden = false;
      root.document.documentElement.classList.add('flow-open');
      this.render();
      this.fit(READABLE);
    }

    /* Select a box and bring it into view, e.g. right after open(). */
    focusNode(id) {
      const node = find(this.model, id);
      if (!node) return;
      this.selected = {node: id};
      this.highlight();
      this.reveal(node);
    }

    close() {
      this.host.hidden = true;
      this.gesture = null;
      root.document.documentElement.classList.remove('flow-open');
    }

    cancel() {
      if (this.dirty && !this.confirming) {
        this.confirming = true;
        this.cancelButton.textContent = '确认放弃修改';
        setTimeout(() => { this.confirming = false; this.cancelButton.textContent = '取消'; }, 3000);
        return;
      }
      this.confirming = false;
      this.cancelButton.textContent = '取消';
      this.close();
    }

    document() {
      const flow = toFlow(this.model);
      return this.fields ? {name: this.nameInput.value, key: this.keySelect.value, flow} : {...this.base, flow};
    }

    async saveClick() {
      this.say('正在检查…');
      let result;
      try { result = await this.save(this.document()); } catch (error) { result = {ok: false, error: '客户端未响应：' + error.message}; }
      if (result.ok) this.close();
      else this.say(result.error, true);
    }

    toggleJson() {
      this.jsonPanel.hidden = !this.jsonPanel.hidden;
      this.jsonButton.setAttribute('aria-pressed', String(!this.jsonPanel.hidden));
      this.renderJson();
    }

    renderJson() { if (!this.jsonPanel.hidden) this.jsonText.value = JSON.stringify(this.document(), null, 2); }

    async readJson() {
      let raw;
      try { raw = JSON.parse(this.jsonText.value); } catch (error) { this.say('JSON 无法读取：' + error.message, true); return; }
      try {
        const doc = await this.convert(raw);
        this.commit();
        this.model = fromFlow(doc.flow);
        this.base = doc;
        if (this.fields) {
          this.nameInput.value = doc.name;
          if ([...this.keySelect.options].some(o => o.value === doc.key)) this.keySelect.value = doc.key;
        }
        this.render();
        this.fit();
        this.say('已从 JSON 读取。');
      } catch (error) { this.say(error.message, true); }
    }

    /* ── history ─────────────────────────────────────────────────────── */
    commit() {
      this.past.push(JSON.stringify(this.model));
      if (this.past.length > HISTORY) this.past.shift();
      this.future = [];
      this.dirty = true;
    }

    change(fn, fitAfter) {
      this.commit();
      this.note = '';   // an old error no longer applies
      fn();
      this.render();
      if (fitAfter) this.fit();
    }

    undo() { this.travel(this.past, this.future); }
    redo() { this.travel(this.future, this.past); }
    travel(from, to) {
      if (!from.length) return;
      to.push(JSON.stringify(this.model));
      this.model = JSON.parse(from.pop());
      this.selected = null;
      this.dirty = true;
      this.render();
    }

    /* ── editing ─────────────────────────────────────────────────────── */
    newId() {
      let i = this.model.nodes.length;
      while (find(this.model, 'n' + i)) i++;
      return 'n' + i;
    }

    makeNode(kind, word, x, y) {
      const node = {id: this.newId()};
      if (kind === 'if') node.if = word.id;
      else node.do = word.id;
      if (word.value) node.value = word.value.default;
      node.x = snap(x);
      node.y = snap(y);
      return node;
    }

    addNode(kind, word, x, y) {
      if (this.model.nodes.length > MAX_NODES) { this.say('最多 ' + MAX_NODES + ' 个方块。', true); return; }
      this.change(() => {
        const node = this.makeNode(kind, word, x - W / 2, y - BOX_H / 2);
        this.model.nodes.push(node);
        this.selected = {node: node.id};
      });
    }

    /* A palette click: the new box hangs from the selected box's first free exit. */
    appendNode(kind, word) {
      if (this.model.nodes.length > MAX_NODES) { this.say('最多 ' + MAX_NODES + ' 个方块。', true); return; }
      const chosen = this.selected && this.selected.node ? find(this.model, this.selected.node) : null;
      const source = [chosen, find(this.model, START)].find(n => n && portsOf(n).some(p => !n[p]));
      this.change(() => {
        let x, y;
        const port = source ? portsOf(source).find(p => !source[p]) : null;
        if (port) { x = portX(source, port) - W / 2; y = source.y + heightOf(source) + GAP_Y; }
        else { x = 0; y = Math.max(...this.model.nodes.map(n => n.y + heightOf(n))) + GAP_Y; }
        while (this.model.nodes.some(n => Math.abs(n.x - x) < W + GAP_X / 2 && Math.abs(n.y - y) < BOX_H)) x += W + GAP_X;
        const node = this.makeNode(kind, word, x, y);
        this.model.nodes.push(node);
        if (port) source[port] = node.id;
        this.selected = {node: node.id};
      });
      this.reveal(find(this.model, this.selected.node));
    }

    removeNode(id) {
      if (id === START) return;
      this.change(() => {
        this.model.nodes = this.model.nodes.filter(n => n.id !== id);
        for (const n of this.model.nodes) for (const p of portsOf(n)) if (n[p] === id) delete n[p];
        this.selected = null;
      });
    }

    removeSelected() {
      const s = this.selected;
      if (!s) return;
      if (s.node) this.removeNode(s.node);
      else this.change(() => { delete find(this.model, s.from)[s.port]; this.selected = null; });
    }

    connect(from, port, to) {
      const source = find(this.model, from);
      if (!source || to === START || to === from) return;
      if (createsLoop(this.model, from, to)) { this.say('不能连成回路：箭头不能连回它前面的方块。', true); return; }
      this.change(() => { source[port] = to; this.selected = {from, port}; });
      this.say('');
    }

    /* ── rendering ───────────────────────────────────────────────────── */
    render() {
      for (const node of [...this.world.querySelectorAll('.flow-node')]) node.remove();
      for (const n of this.model.nodes) this.world.append(this.renderNode(n));
      this.renderEdges();
      this.renderStatus();
      this.renderJson();
    }

    renderNode(n) {
      const kind = kindOf(n), box = el('div', 'flow-node');
      box.dataset.kind = kind;
      box.dataset.id = n.id;
      box.style.left = n.x + 'px';
      box.style.top = n.y + 'px';
      if (this.selected && this.selected.node === n.id) box.classList.add('selected');
      const head = el('div', 'flow-head');
      head.append(el('span', 'flow-tag', kind === 'start' ? '开始' : kind === 'if' ? '判断' : '动作'));
      if (kind !== 'start') head.append(button('✕', 'flow-del', '删除这个方块', () => this.removeNode(n.id)));
      box.append(head);
      if (kind === 'if') box.append(this.conditionBody(n));
      if (kind === 'do') box.append(this.actionBody(n));
      if (kind !== 'start') box.append(el('span', 'flow-in'));
      for (const port of portsOf(n)) {
        const p = button(PORT_LABEL[port], 'flow-port', PORT_HELP[port] + '：拖到另一个方块上连线');
        p.dataset.port = port;
        p.style.left = (portX(n, port) - n.x) + 'px';
        if (!n[port]) p.dataset.free = '';
        box.append(p);
      }
      return box;
    }

    select(list, value, onChange, name) {
      const s = el('select');
      for (const word of list) { const o = el('option', '', label(word)); o.value = word.id; s.append(o); }
      s.value = value;
      s.setAttribute('aria-label', name);
      s.addEventListener('change', () => onChange(s.value));
      return s;
    }

    conditionBody(n) {
      const body = el('div', 'flow-body');
      const not = button('非', 'flow-not', '反转这个条件', () => this.change(() => { if (n.not) delete n.not; else n.not = true; }));
      not.setAttribute('aria-pressed', String(!!n.not));
      body.append(not, this.select(this.words.conditions, n.if, v => this.change(() => {
        const word = this.word('conditions', v);
        n.if = v;
        if (word && word.value) n.value = word.value.default; else delete n.value;
      }), '条件'));
      this.valueInput(body, n, this.word('conditions', n.if));
      return body;
    }

    actionBody(n) {
      const body = el('div', 'flow-body');
      body.append(this.select(this.words.actions, n.do, v => this.change(() => {
        const word = this.word('actions', v);
        n.do = v;
        if (word && word.value) n.value = word.value.default; else delete n.value;
        if (TERMINAL.has(v) || (word && word.terminal)) delete n.else;
      }), '动作'));
      this.valueInput(body, n, this.word('actions', n.do));
      return body;
    }

    valueInput(body, n, word) {
      if (!word || !word.value) return;
      const input = el('input');
      input.type = 'number';
      input.min = word.value.min;
      input.max = word.value.max;
      input.value = n.value != null ? n.value : word.value.default;
      input.setAttribute('aria-label', '数值');
      input.addEventListener('change', () => this.change(() => {
        n.value = Math.max(word.value.min, Math.min(word.value.max, Math.round(Number(input.value) || 0)));
      }));
      body.append(input);
    }

    renderEdges() {
      const layer = this.edges;
      layer.replaceChildren();
      const s = this.selected;
      for (const n of this.model.nodes) {
        for (const port of portsOf(n)) {
          const to = n[port] && find(this.model, n[port]);
          if (!to) continue;
          const g = svg('g', {class: 'flow-edge' + (s && s.from === n.id && s.port === port ? ' selected' : '')});
          g.dataset.from = n.id;
          g.dataset.port = port;
          this.drawArrow(g, route, portX(n, port), n.y + heightOf(n) + PORT_DROP, to.x + W / 2, to.y - IN_TOP);
          layer.append(g);
        }
      }
      const link = this.gesture && this.gesture.type === 'link' && this.gesture.moved ? this.gesture : null;
      if (link) {
        const g = svg('g', {class: 'flow-edge pending'});
        this.drawArrow(g, null, link.px, link.py, link.wx, link.wy);
        layer.append(g);
      }
    }

    drawArrow(g, router, px, py, qx, qy) {
      const ends = [Math.round(px), Math.round(py), Math.round(qx), Math.round(qy) - 6];
      const d = router ? router(this.model, ...ends) : edgePath(...ends);
      g.append(svg('path', {class: 'hit', d}), svg('path', {class: 'line', d}),
        svg('path', {class: 'head', d: `M${Math.round(qx) - 5} ${Math.round(qy) - 7}H${Math.round(qx) + 5}L${Math.round(qx)} ${Math.round(qy)}Z`}));
    }

    renderStatus() {
      const reach = reachableIds(this.model), boxes = this.model.nodes.length - 1;
      let free = 0, needsTarget = false;
      for (const n of this.model.nodes) {
        if (n.id !== START && !reach.has(n.id)) continue;
        free += portsOf(n).filter(p => !n[p]).length;
        if (n.id === START) continue;
        const word = 'if' in n ? this.word('conditions', n.if) : this.word('actions', n.do);
        if (word && word.target) needsTarget = true;
      }
      const parts = [boxes + ' 个方块'];
      if (this.targets) parts.push(needsTarget ? '下令时要在地图上点目标' : '不需要目标');
      if (boxes - reach.size) parts.push((boxes - reach.size) + ' 个方块没有从开始连过来，不会执行');
      if (free) parts.push(free + ' 个出口没有连线：走到那里就' + this.freeExit);
      const items = parts.map(t => el('span', '', t));
      if (this.note) items.unshift(el('strong', this.noteError ? 'error' : '', this.note));
      this.status.replaceChildren(...items);
    }

    say(text, error) {
      this.note = text || '';
      this.noteError = !!error;
      if (this.model) this.renderStatus();
    }

    highlight() {
      for (const box of this.world.querySelectorAll('.flow-node')) {
        box.classList.toggle('selected', !!(this.selected && this.selected.node === box.dataset.id));
      }
      this.renderEdges();
    }

    /* ── view ────────────────────────────────────────────────────────── */
    apply() {
      const {x, y, s} = this.view;
      this.world.style.transform = `translate(${x}px, ${y}px) scale(${s})`;
      this.canvas.style.backgroundSize = `${GRID * 3 * s}px ${GRID * 3 * s}px`;
      this.canvas.style.backgroundPosition = `${x}px ${y}px`;
    }

    bounds() {
      const n = this.model.nodes;
      return {x0: Math.min(...n.map(b => b.x)), y0: Math.min(...n.map(b => b.y)) - IN_TOP,
        x1: Math.max(...n.map(b => b.x + W)), y1: Math.max(...n.map(b => b.y + heightOf(b) + PORT_DROP * 2))};
    }

    /* Show the whole chart, but never smaller than `least`: a big chart then
       starts at its top, centred on 开始. */
    fit(least = MIN_SCALE) {
      const r = this.canvas.getBoundingClientRect(), b = this.bounds();
      const s = Math.max(least, Math.min(1, (r.width - 2 * MARGIN) / (b.x1 - b.x0), (r.height - 2 * MARGIN) / (b.y1 - b.y0)));
      const wide = (b.x1 - b.x0) * s > r.width - 2 * MARGIN, tall = (b.y1 - b.y0) * s > r.height - 2 * MARGIN;
      const start = find(this.model, START);
      this.view = {s, x: wide ? r.width / 2 - (start.x + W / 2) * s : (r.width - (b.x1 + b.x0) * s) / 2,
        y: tall ? MARGIN - b.y0 * s : (r.height - (b.y1 + b.y0) * s) / 2};
      this.apply();
    }

    /* Pan just enough to show a box. */
    reveal(node) {
      if (!node) return;
      const r = this.canvas.getBoundingClientRect(), {x, y, s} = this.view;
      const left = node.x * s + x, top = node.y * s + y, right = left + W * s, bottom = top + (heightOf(node) + PORT_DROP * 2) * s;
      if (right > r.width - MARGIN) this.view.x -= right - r.width + MARGIN;
      if (left < MARGIN) this.view.x += MARGIN - left;
      if (bottom > r.height - MARGIN) this.view.y -= bottom - r.height + MARGIN;
      if (top < MARGIN) this.view.y += MARGIN - top;
      this.apply();
    }

    toWorld(event) {
      const r = this.canvas.getBoundingClientRect(), {x, y, s} = this.view;
      return [(event.clientX - r.left - x) / s, (event.clientY - r.top - y) / s];
    }

    overCanvas(event) {
      const r = this.canvas.getBoundingClientRect();
      return event.clientX >= r.left && event.clientX <= r.right && event.clientY >= r.top && event.clientY <= r.bottom &&
        (!this.jsonPanel.contains(root.document.elementFromPoint(event.clientX, event.clientY)));
    }

    onWheel(event) {
      event.preventDefault();
      const r = this.canvas.getBoundingClientRect(), {x, y, s} = this.view;
      const next = Math.max(MIN_SCALE, Math.min(MAX_SCALE, s * (event.deltaY < 0 ? ZOOM_STEP : 1 / ZOOM_STEP)));
      const px = event.clientX - r.left, py = event.clientY - r.top;
      this.view = {s: next, x: px - (px - x) * next / s, y: py - (py - y) * next / s};
      this.apply();
    }

    /* ── pointer gestures: pan, move a box, draw an arrow, drop from the palette ── */
    onDown(event) {
      if (event.button !== 0) return;
      const target = event.target, [wx, wy] = this.toWorld(event);
      const port = target.closest('.flow-port');
      if (port) {
        const node = find(this.model, port.closest('.flow-node').dataset.id), name = port.dataset.port;
        this.gesture = {type: 'link', from: node.id, port: name, px: portX(node, name), py: node.y + heightOf(node) + PORT_DROP,
          wx, wy, x0: event.clientX, y0: event.clientY, moved: false};
        event.preventDefault();
        return;
      }
      if (target.closest('select,input,button')) return;
      const box = target.closest('.flow-node');
      if (box) {
        const node = find(this.model, box.dataset.id);
        this.selected = {node: node.id};
        this.highlight();
        this.gesture = {type: 'move', node, dx: wx - node.x, dy: wy - node.y, x0: event.clientX, y0: event.clientY, moved: false};
        event.preventDefault();
        return;
      }
      const edge = target.closest('.flow-edge');
      if (edge && edge.dataset.from) {
        this.selected = {from: edge.dataset.from, port: edge.dataset.port};
        this.highlight();
        return;
      }
      if (this.selected) { this.selected = null; this.highlight(); }
      this.gesture = {type: 'pan', x0: event.clientX - this.view.x, y0: event.clientY - this.view.y};
      this.canvas.classList.add('panning');
    }

    paletteDown(event, kind, word) {
      if (event.button !== 0) return;
      event.preventDefault();
      this.gesture = {type: 'palette', kind, word, x0: event.clientX, y0: event.clientY, moved: false, ghost: null};
    }

    onMove(event) {
      const g = this.gesture;
      if (!g) return;
      const far = Math.hypot(event.clientX - g.x0, event.clientY - g.y0) > DRAG_PX;
      if (g.type === 'pan') {
        this.view.x = event.clientX - g.x0;
        this.view.y = event.clientY - g.y0;
        this.apply();
      } else if (g.type === 'move') {
        if (!g.moved && !far) return;
        if (!g.moved) { this.commit(); g.moved = true; }
        const [wx, wy] = this.toWorld(event), box = this.world.querySelector(`.flow-node[data-id="${CSS.escape(g.node.id)}"]`);
        g.node = find(this.model, g.node.id);
        g.node.x = snap(wx - g.dx);
        g.node.y = snap(wy - g.dy);
        if (box) { box.style.left = g.node.x + 'px'; box.style.top = g.node.y + 'px'; }
        this.renderEdges();
      } else if (g.type === 'link') {
        g.moved = g.moved || far;
        [g.wx, g.wy] = this.toWorld(event);
        this.markDrop(event);
        this.renderEdges();
      } else if (g.type === 'palette' && (g.moved || far)) {
        g.moved = true;
        if (!g.ghost) { g.ghost = el('div', 'flow-ghost', label(g.word)); root.document.body.append(g.ghost); }
        g.ghost.style.left = event.clientX + 'px';
        g.ghost.style.top = event.clientY + 'px';
      }
    }

    markDrop(event) {
      const over = root.document.elementFromPoint(event.clientX, event.clientY);
      const box = over && over.closest('.flow-node');
      for (const b of this.world.querySelectorAll('.flow-node.drop')) if (b !== box) b.classList.remove('drop');
      if (box && box.dataset.id !== START && box.dataset.id !== this.gesture.from) box.classList.add('drop');
    }

    onUp(event) {
      const g = this.gesture;
      if (!g) return;
      this.gesture = null;
      this.canvas.classList.remove('panning');
      if (g.type === 'move' && g.moved) this.renderStatus();
      if (g.type === 'link') this.finishLink(g, event);
      if (g.type === 'palette') {
        if (g.ghost) g.ghost.remove();
        if (!g.moved) this.appendNode(g.kind, g.word);
        else if (this.overCanvas(event)) { const [wx, wy] = this.toWorld(event); this.addNode(g.kind, g.word, wx, wy); }
      }
    }

    finishLink(g, event) {
      for (const b of this.world.querySelectorAll('.flow-node.drop')) b.classList.remove('drop');
      const over = root.document.elementFromPoint(event.clientX, event.clientY);
      const box = over && over.closest('.flow-node');
      if (!g.moved) { this.selected = {node: g.from}; this.highlight(); return; }
      if (box && this.world.contains(box)) { this.connect(g.from, g.port, box.dataset.id); return; }
      const source = find(this.model, g.from);
      if (source && source[g.port] && this.overCanvas(event)) {
        this.change(() => { delete source[g.port]; });   // dragged off into empty space: no arrow
      } else this.renderEdges();
    }

    onKey(event) {
      if (!this.isOpen) return;
      const typing = event.target && event.target.closest && event.target.closest('input,select,textarea');
      const key = event.key.toLowerCase(), mod = event.ctrlKey || event.metaKey;
      if (mod && (key === 'z' || key === 'y')) {
        if (typing) return;
        event.preventDefault();
        if (key === 'y' || event.shiftKey) this.redo(); else this.undo();
      } else if (!typing && (event.key === 'Delete' || event.key === 'Backspace')) {
        event.preventDefault();
        this.removeSelected();
      } else if (event.key === 'Escape' && this.selected) {
        this.selected = null;
        this.highlight();
      }
    }
  }

  root.CellFlowEditor = {FlowEditor};
})(typeof window === 'undefined' ? globalThis : window);

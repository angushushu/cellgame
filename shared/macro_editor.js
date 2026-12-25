/* Cell Tide macro library, for the species lab's "指挥宏" tab.
 *
 * Lists the built-in macros and your own. A macro is edited as a flowchart
 * (/flow-editor.js) or as Python (the code dialog here): a built-in one is
 * copied and converted by the client first, so a copy behaves exactly like
 * the original until changed. Flowchart → code is one way: "复制为代码"
 * makes a new code macro and keeps the flowchart.
 * Own macros are kept in this browser (localStorage); the editor's JSON
 * panel copies them elsewhere. The client checks every macro before it is
 * saved. Served at /macro-editor.js.
 */
(function (root) {
  'use strict';
  const STORE = 'celltide.macros';
  const RESERVED = 'S';
  const KEYS = '123456789ABCDEFGHIJKLMNOPQRTUVWXYZ0';
  /* A new macro starts as a small example: attack what you can beat, otherwise march. */
  const STARTER = {start: 'a', nodes: [
    {id: 'a', if: 'weaker_enemy_near', yes: 'b', no: 'c'},
    {id: 'b', do: 'attack', else: 'c'},
    {id: 'c', do: 'move_to_target'}]};
  const STARTER_CODE = [
    'def macro(cell, m):',
    '    # 每个接到命令的细胞每一刻调用一次。返回一个动作，或 m.wait() / m.program() / m.release()',
    '    if m.weaker_enemy_near(cell):',
    '        return m.attack(cell) or m.move_to_target(cell)',
    '    if m.energy_below(cell, 5):',
    '        return m.eat(cell) or m.wait()',
    '    return m.move_to_target(cell)', ''].join('\n');
  const DECISION_HELP = [['m.wait()', '原地等待'], ['m.program()', '交给物种程序'], ['m.release()', '完成，交还程序']];

  function el(tag, className, text) {
    const node = root.document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function button(text, onClick, title, className) {
    const b = el('button', className || 'btn small', text);
    b.type = 'button';
    if (title) b.title = title;
    b.addEventListener('click', onClick);
    return b;
  }

  class MacroEditor {
    /* options: {list, dialog, message, check(macro, as?) -> Promise<{ok, macro|error}>, onChange(macros)} */
    constructor(options) {
      Object.assign(this, options);
      this.builtin = [];
      this.own = this.load();
      this.editing = null;   // id of the own macro being edited, null for a new one
      this.flow = new root.CellFlowEditor.FlowEditor({
        host: options.dialog,
        save: macro => this.save(macro),
        convert: raw => this.convert(raw),
        keys: current => this.freeKeys(current),
      });
      this.code = options.codeDialog ? new CodeDialog(options.codeDialog, this) : null;
    }

    get isOpen() { return this.flow.isOpen || !!(this.code && this.code.isOpen); }

    load() {
      try {
        const raw = JSON.parse((root.localStorage && root.localStorage.getItem(STORE)) || '[]');
        return Array.isArray(raw) ? raw.filter(m => m && typeof m.name === 'string'
          && (Array.isArray(m.steps) || m.flow || typeof m.code === 'string')) : [];
      } catch (_) { return []; }
    }

    store() {
      try { if (root.localStorage) root.localStorage.setItem(STORE, JSON.stringify(this.own)); } catch (_) { /* private mode */ }
    }

    setLibrary(words, builtin) {
      this.builtin = builtin;
      this.flow.setWords(words);
      if (this.code) this.code.setWords(words);
      this.renderList();
      this.onChange(this.all());
    }

    all() { return this.builtin.concat(this.own); }

    renderList() {
      const list = this.list;
      list.replaceChildren();
      for (const macro of this.all()) {
        const own = !this.builtin.includes(macro);
        const row = el('div', 'macro-row');
        row.append(el('kbd', '', macro.key || '—'), el('span', 'macro-name', macro.name),
          el('span', 'macro-meta', (own ? '我的' : '内置') + (macro.code ? ' · 代码' : '') + (macro.needs_target ? ' · 需要目标' : '')));
        const tools = el('span', 'macro-tools');
        const asCode = this.code && !macro.code
          ? button('复制为代码', () => this.copyAsCode(macro), '用“' + macro.name + '”的流程图生成 Python，存成一个新的代码宏') : null;
        if (own) {
          tools.append(button('编辑', () => macro.code ? this.editCode(macro, macro.id) : this.edit(macro, macro.id)));
          if (asCode) tools.append(asCode);
          tools.append(button('删除', () => this.remove(macro.id), '删除“' + macro.name + '”', 'btn small ghost'));
        } else {
          tools.append(button('复制', () => this.edit({...macro, name: macro.name + '（改）', key: ''}, null),
            '把“' + macro.name + '”复制成自己的流程图再修改'));
          if (asCode) tools.append(asCode);
        }
        row.append(tools);
        list.append(row);
      }
    }

    say(text, error) {
      if (!this.message) return;
      this.message.textContent = text || '';
      this.message.classList.toggle('error', !!error);
    }

    remove(id) {
      this.own = this.own.filter(m => m.id !== id);
      this.store();
      this.renderList();
      this.onChange(this.all());
    }

    freeKeys(current) {
      const taken = new Set(this.all().filter(m => m.id !== this.editing).map(m => m.key).filter(Boolean));
      const keys = [['', '无']];
      for (const k of KEYS) if (k !== RESERVED && (!taken.has(k) || k === current)) keys.push([k, k]);
      return keys;
    }

    /* Any macro, as a checked flowchart. */
    async convert(raw) {
      const reply = await this.check(raw, 'flow');
      if (!reply.ok) throw new Error(reply.error);
      return reply.macro;
    }

    async edit(macro, id) {
      this.say('');
      this.editing = id;
      try {
        const {needs_target: _unused, ...raw} = macro;
        this.flow.open(await this.convert(raw));
      } catch (error) { this.say('无法打开这个宏：' + error.message, true); }
    }

    editCode(macro, id) {
      this.say('');
      this.editing = id;
      this.code.open(macro);
    }

    createCode() {
      this.editCode({name: '我的代码宏', key: '', code: STARTER_CODE}, null);
    }

    async copyAsCode(macro) {
      this.say('');
      try {
        const {needs_target: _unused, id: _id, ...raw} = macro;
        const reply = await this.check(raw, 'code');
        if (!reply.ok) throw new Error(reply.error);
        this.editCode({...reply.macro, name: (macro.name + '（代码）').slice(0, 24), key: ''}, null);
      } catch (error) { this.say('无法转成代码：' + error.message, true); }
    }

    create() {
      this.editing = null;
      this.say('');
      this.flow.open({name: '我的宏', key: '', flow: STARTER});
    }

    /* Called by the flowchart editor; {ok} or {ok: false, error}. */
    async save(draft) {
      const reply = await this.check(draft);
      if (!reply.ok) return {ok: false, error: reply.error};
      const macro = {...reply.macro, id: this.editing || 'own' + Date.now().toString(36)};
      if (macro.key && this.all().some(m => m.key === macro.key && m.id !== macro.id)) {
        return {ok: false, error: '快捷键 ' + macro.key + ' 已被占用。'};
      }
      this.own = this.editing ? this.own.map(m => m.id === this.editing ? macro : m) : this.own.concat([macro]);
      this.store();
      this.renderList();
      this.onChange(this.all());
      this.say('已保存“' + macro.name + '”' + (macro.key ? '，快捷键 ' + macro.key : '') + '。');
      return {ok: true};
    }
  }

  /* The code macro editor: name, hotkey, a Python text box and the list of m's methods. */
  class CodeDialog {
    constructor(host, library) {
      this.host = host;
      this.library = library;
      host.classList.add('flow-dialog', 'code-dialog');
      const top = el('div', 'flow-top');
      this.nameInput = el('input');
      this.nameInput.maxLength = 24;
      this.nameInput.setAttribute('aria-label', '宏的名字');
      this.keySelect = el('select');
      this.keySelect.setAttribute('aria-label', '快捷键');
      this.cancelButton = button('取消', () => this.cancel(), '不保存，关闭编辑器');
      const field = (text, control) => { const w = el('label', 'flow-field'); w.append(el('span', '', text), control); return w; };
      top.append(el('strong', 'flow-title', '代码宏'), field('名字', this.nameInput), field('快捷键', this.keySelect),
        el('span', 'flow-spacer'), this.cancelButton, button('保存宏', () => this.saveClick(), 'Ctrl+S', 'btn small primary'));
      const main = el('div', 'code-main');
      this.text = el('textarea', 'code-text');
      this.text.spellcheck = false;
      this.text.setAttribute('aria-label', '宏的 Python 代码');
      this.text.addEventListener('keydown', e => this.onKey(e));
      this.text.addEventListener('input', () => { this.dirty = true; });
      this.help = el('aside', 'flow-palette code-help');
      main.append(this.text, this.help);
      this.status = el('div', 'flow-status');
      this.status.setAttribute('role', 'status');
      host.replaceChildren(top, main, this.status);
      host.hidden = true;
    }

    get isOpen() { return !this.host.hidden; }

    setWords(words) {
      const list = (title, items) => {
        this.help.append(el('div', 'flow-group', title));
        for (const [call, text] of items) {
          const row = el('div', 'code-word');
          row.append(el('code', '', call), el('span', '', text));
          this.help.append(row);
        }
      };
      const call = w => 'm.' + w.id + '(cell' + (w.value ? ', ' + w.value.default : '') + ')';
      this.help.replaceChildren();
      list('判断 → True / False', words.conditions.map(w => [call(w), w.label + (w.target ? '＊' : '')]));
      list('动作 → 做不到时 None', words.actions.filter(w => !w.terminal).map(w => [call(w), w.label + (w.target ? '＊' : '')]));
      list('结束', DECISION_HELP);
      list('其他', [['m.target', '目标格 (x, y) 或 None'], ['m.tick', '当前刻'], ['cell.energy, cell.x …', '和物种代码里的 cell 相同']]);
      this.help.append(el('p', 'flow-help', '用 a or b 表示“做 a，做不到就做 b”。返回 None 交给物种程序。' +
        '带＊的读下令时点选的目标。代码在单独的进程里运行，每刻限时 1 秒，超时的命令会被撤销。只运行你信任的代码。'));
    }

    open(macro) {
      this.nameInput.value = macro.name || '';
      this.keySelect.replaceChildren(...this.library.freeKeys(macro.key || '').map(([v, t]) => {
        const o = el('option', '', t); o.value = v; return o; }));
      this.keySelect.value = macro.key || '';
      this.text.value = macro.code || '';
      this.dirty = false;
      this.say('');
      this.host.hidden = false;
      root.document.documentElement.classList.add('flow-open');
      this.text.focus();
      this.text.setSelectionRange(0, 0);
      this.text.scrollTop = 0;
    }

    close() {
      this.host.hidden = true;
      root.document.documentElement.classList.remove('flow-open');
    }

    say(text, error) {
      this.status.textContent = text || '';
      this.status.classList.toggle('error', !!error);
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

    /* Tab indents with four spaces, Ctrl+S saves, Esc closes. */
    onKey(e) {
      if (e.key === 'Tab' && !e.ctrlKey && !e.altKey) {
        e.preventDefault();
        const t = this.text, start = t.selectionStart;
        t.setRangeText('    ', start, t.selectionEnd, 'end');
        this.dirty = true;
      } else if (e.key === 's' && (e.ctrlKey || e.metaKey)) {
        e.preventDefault();
        this.saveClick();
      } else if (e.key === 'Escape') {
        e.preventDefault();
        this.cancel();
      }
      e.stopPropagation();
    }

    async saveClick() {
      this.say('正在检查…');
      let result;
      try {
        result = await this.library.save({name: this.nameInput.value, key: this.keySelect.value, code: this.text.value});
      } catch (error) { result = {ok: false, error: '客户端未响应：' + error.message}; }
      if (result.ok) this.close();
      else this.say(result.error, true);
    }
  }

  root.CellMacroEditor = {MacroEditor};
})(typeof window === 'undefined' ? globalThis : window);

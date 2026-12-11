/* CellGame macro library, for the species lab's "指挥宏" tab.
 *
 * Lists the built-in macros and your own. Every macro is edited as a
 * flowchart (/flow-editor.js): a built-in one is copied and converted by the
 * client first, so a copy behaves exactly like the original until changed.
 * Own macros are kept in this browser (localStorage); the editor's JSON
 * panel copies them elsewhere. The client checks every macro before it is
 * saved. Served at /macro-editor.js.
 */
(function (root) {
  'use strict';
  const STORE = 'cellgame.macros';
  const RESERVED = 'S';
  const KEYS = '123456789ABCDEFGHIJKLMNOPQRTUVWXYZ0';
  /* A new macro starts as a small example: attack what you can beat, otherwise march. */
  const STARTER = {start: 'a', nodes: [
    {id: 'a', if: 'weaker_enemy_near', yes: 'b', no: 'c'},
    {id: 'b', do: 'attack', else: 'c'},
    {id: 'c', do: 'move_to_target'}]};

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
    }

    get isOpen() { return this.flow.isOpen; }

    load() {
      try {
        const raw = JSON.parse((root.localStorage && root.localStorage.getItem(STORE)) || '[]');
        return Array.isArray(raw) ? raw.filter(m => m && typeof m.name === 'string' && (Array.isArray(m.steps) || m.flow)) : [];
      } catch (_) { return []; }
    }

    store() {
      try { if (root.localStorage) root.localStorage.setItem(STORE, JSON.stringify(this.own)); } catch (_) { /* private mode */ }
    }

    setLibrary(words, builtin) {
      this.builtin = builtin;
      this.flow.setWords(words);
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
          el('span', 'macro-meta', (own ? '我的' : '内置') + (macro.needs_target ? ' · 需要目标' : '')));
        const tools = el('span', 'macro-tools');
        if (own) {
          tools.append(button('编辑', () => this.edit(macro, macro.id)),
            button('删除', () => this.remove(macro.id), '删除“' + macro.name + '”', 'btn small ghost'));
        } else {
          tools.append(button('复制', () => this.edit({...macro, name: macro.name + '（改）', key: ''}, null),
            '把“' + macro.name + '”复制成自己的流程图再修改'));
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

  root.CellMacroEditor = {MacroEditor};
})(typeof window === 'undefined' ? globalThis : window);

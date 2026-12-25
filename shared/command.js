/* Cell Tide real-time command, for the species lab's map.
 *
 * Hold the right button and draw around your own cells to select them: the
 * outline can be any shape. Shift adds to the selection, Alt removes from it,
 * Ctrl switches between single cells and whole entities for that lasso. A
 * short right click orders the selection to that tile (attack when an enemy
 * stands there, otherwise move). Macro hotkeys order the selection; a macro
 * that needs a target waits for a left click on the map. S hands the
 * selection back to the species program, Esc cancels or clears the
 * selection, Ctrl+A selects every own cell.
 *
 * The client (client/orders.py) follows selected and ordered cells from tick
 * to tick; this file only draws and sends requests. The server's game mode
 * (snapshot.mode) can switch commands off ("auto") or keep the species
 * program paused ("manual"). Served at /command.js.
 */
(function (root) {
  'use strict';
  const DRAG_PX = 6;
  const UNIT_KEY = 'celltide.selectUnit';
  const AUTO_NOTE = '这个服务器是自动模式：生物只听物种程序，不能实时指挥。';

  /* Ray casting; poly is [[x, y], …] in world tile coordinates. */
  function pointInPolygon(x, y, poly) {
    let inside = false;
    for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
      const [xi, yi] = poly[i], [xj, yj] = poly[j];
      if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) inside = !inside;
    }
    return inside;
  }

  /* Own tiles whose centres fall inside a world-space outline. */
  function cellsInLasso(owners, width, height, me, poly) {
    if (!me || poly.length < 3) return [];
    const xs = poly.map(p => p[0]), ys = poly.map(p => p[1]);
    const x0 = Math.max(0, Math.floor(Math.min(...xs))), x1 = Math.min(width - 1, Math.ceil(Math.max(...xs)));
    const y0 = Math.max(0, Math.floor(Math.min(...ys))), y1 = Math.min(height - 1, Math.ceil(Math.max(...ys)));
    const out = [];
    for (let y = y0; y <= y1; y++) {
      for (let x = x0; x <= x1; x++) {
        if (owners[y * width + x] === me && pointInPolygon(x + .5, y + .5, poly)) out.push([x, y]);
      }
    }
    return out;
  }

  function el(tag, className, text) {
    const node = root.document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function keyButton(key, label, onClick, title) {
    const button = el('button', 'btn small');
    button.type = 'button';
    if (key) button.append(el('kbd', '', key));
    button.append(root.document.createTextNode(label));
    if (title) button.title = title;
    button.addEventListener('click', onClick);
    return button;
  }

  class Commander {
    /* options: {view, frame, bar, post(path, body) -> Promise<json>, unitButton?, pauseButton?, isBlocked?() -> bool} */
    constructor(options) {
      this.view = options.view;
      this.canvas = options.view.canvas;
      this.bar = options.bar;
      this.post = options.post;
      this.unitButton = options.unitButton || null;
      this.pauseButton = options.pauseButton || null;
      this.isBlocked = options.isBlocked || (() => false);   // e.g. while the flowchart editor covers the page
      this.macros = [];
      this.snapshot = null;
      this.lasso = null;
      this.click = null;
      this.targeting = null;
      this.over = false;
      this.note = '';
      this.noteError = false;
      this.selecting = Promise.resolve();   // the last selection request, so a hotkey right after Ctrl+A waits for it
      let stored = null;
      try { stored = root.localStorage && root.localStorage.getItem(UNIT_KEY); } catch (_) { stored = null; }
      this.unit = stored === 'entity' ? 'entity' : 'cell';
      this.listen(options.frame);
      this.view.setOverlay((ctx, toCanvas, tile) => this.draw(ctx, toCanvas, tile));
      this.syncButtons();
      this.renderBar();
    }

    listen(frame) {
      const canvas = this.canvas;
      canvas.addEventListener('contextmenu', event => event.preventDefault());
      const touchMode = frame?.parentElement.querySelector('[data-touch-mode]');
      if (touchMode) {
        let selecting = false, gesture = null;
        touchMode.addEventListener('click', () => {
          selecting = !selecting;
          touchMode.setAttribute('aria-pressed', String(selecting));
          touchMode.textContent = selecting ? '地图：圈选 / 下令' : '地图：拖动';
        });
        canvas.addEventListener('pointerdown', event => {
          if (event.pointerType !== 'touch' || (!selecting && !this.targeting)) return;
          event.stopImmediatePropagation();
          if (!event.isPrimary) return;
          const point = this.fraction(event);
          gesture = {id: event.pointerId, x: event.clientX, y: event.clientY, targeting: this.targeting};
          if (!gesture.targeting && this.mode !== 'auto') {
            this.lasso = {points: [point], x: event.clientX, y: event.clientY, far: false};
          }
          canvas.setPointerCapture(event.pointerId);
        }, true);
        canvas.addEventListener('pointermove', event => {
          if (event.pointerId !== gesture?.id) return;
          event.stopImmediatePropagation();
          if (this.lasso && Math.hypot(event.clientX - gesture.x, event.clientY - gesture.y) > DRAG_PX) {
            this.lasso.far = true;
            this.lasso.points.push(this.fraction(event));
            this.view.render();
          }
        }, true);
        const finish = event => {
          if (event.pointerId !== gesture?.id) return;
          event.stopImmediatePropagation();
          const {x, y, targeting} = gesture, lasso = this.lasso;
          gesture = this.lasso = null;
          if (event.type === 'pointerup') {
            const tap = Math.hypot(event.clientX - x, event.clientY - y) < DRAG_PX;
            const tile = this.tileAt(event), d = this.view.data;
            if (targeting) {
              if (tap && tile && this.targeting === targeting) this.order(targeting, tile);
            } else if (this.mode === 'auto') this.say(AUTO_NOTE, true);
            else if (lasso?.far) this.selectLasso([...lasso.points, this.fraction(event)], event);
            else if (tap && tile && d?.myPlayer) {
              if (d.owners[tile[1] * d.width + tile[0]] === d.myPlayer) {
                this.send('/api/select', {positions: [tile], mode: 'replace', unit: this.unit});
              } else if (this.selectionCount() || this.selecting) this.smartOrder(tile);
              else this.say('先点选或圈出自己的细胞，再点地图下令。', true);
            }
          }
          this.view.render();
        };
        for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) canvas.addEventListener(type, finish, true);
      }
      canvas.addEventListener('pointerdown', event => {
        if (event.button === 2 && this.mode === 'auto') {
          this.say(AUTO_NOTE, true);
          event.preventDefault();
        } else if (event.button === 2) {
          this.lasso = {points: [this.fraction(event)], x: event.clientX, y: event.clientY, far: false};
          canvas.setPointerCapture(event.pointerId);
          event.preventDefault();
        } else if (event.button === 0 && this.targeting) {
          this.click = {x: event.clientX, y: event.clientY};
        }
      });
      canvas.addEventListener('pointermove', event => {
        if (!this.lasso) return;
        const rect = canvas.getBoundingClientRect(), point = this.fraction(event);
        const last = this.lasso.points[this.lasso.points.length - 1];
        if (Math.hypot(event.clientX - this.lasso.x, event.clientY - this.lasso.y) > DRAG_PX) this.lasso.far = true;
        if (Math.hypot((point[0] - last[0]) * rect.width, (point[1] - last[1]) * rect.height) >= 3) {
          this.lasso.points.push(point);
          this.view.render();
        }
      });
      canvas.addEventListener('pointerup', event => {
        if (event.button === 2 && this.lasso) {
          const lasso = this.lasso;
          this.lasso = null;
          if (lasso.far) this.selectLasso(lasso.points, event);
          else this.smartOrder(this.tileAt(event));
          this.view.render();
        } else if (event.button === 0 && this.targeting && this.click) {
          const moved = Math.hypot(event.clientX - this.click.x, event.clientY - this.click.y);
          this.click = null;
          if (moved < DRAG_PX) this.order(this.targeting, this.tileAt(event));
        }
      });
      canvas.addEventListener('pointercancel', () => { this.lasso = null; this.click = null; this.view.render(); });
      if (frame) {
        frame.addEventListener('pointerenter', () => { this.over = true; });
        frame.addEventListener('pointerleave', () => { this.over = false; });
      }
      root.document.addEventListener('keydown', event => this.key(event));
      if (this.unitButton) this.unitButton.addEventListener('click', () => this.setUnit(this.unit === 'cell' ? 'entity' : 'cell'));
      if (this.pauseButton) this.pauseButton.addEventListener('click', () =>
        this.send('/api/program', {paused: !(this.snapshot && this.snapshot.paused)}));
    }

    fraction(event) {
      const rect = this.canvas.getBoundingClientRect();
      return [(event.clientX - rect.left) / rect.width, (event.clientY - rect.top) / rect.height];
    }

    tileAt(event) {
      const [fx, fy] = this.fraction(event), point = this.view.screenToWorld(fx, fy), d = this.view.data;
      const x = Math.floor(point.x), y = Math.floor(point.y);
      return d && x >= 0 && y >= 0 && x < d.width && y < d.height ? [x, y] : null;
    }

    selectionCount() { return this.snapshot ? this.snapshot.selection.count : 0; }

    get mode() { return (this.snapshot && this.snapshot.mode) || 'mixed'; }

    /* ── requests ─────────────────────────────────────────────────────── */
    send(path, body) {
      const request = this.request(path, body);
      if (path === '/api/select') this.selecting = request;
      return request;
    }

    async request(path, body) {
      try {
        const reply = await this.post(path, body);
        if (!reply.ok) { this.say(reply.error || '指令失败', true); return null; }
        if (reply.command) this.update({command: reply.command});
        return reply;
      } catch (error) {
        this.say('客户端未响应：' + error.message, true);
        return null;
      }
    }

    selectLasso(points, event) {
      const d = this.view.data;
      if (!d || !d.myPlayer) return;
      if (this.snapshot && !this.snapshot.available) { this.say('这个服务器不支持实时指挥，请更新服务端。', true); return; }
      const poly = points.map(([fx, fy]) => { const p = this.view.screenToWorld(fx, fy); return [p.x, p.y]; });
      const positions = cellsInLasso(d.owners, d.width, d.height, d.myPlayer, poly);
      const unit = event.ctrlKey || event.metaKey ? (this.unit === 'cell' ? 'entity' : 'cell') : this.unit;
      const mode = event.shiftKey ? 'add' : event.altKey ? 'remove' : 'replace';
      this.say('');
      if (!positions.length && mode === 'replace') this.send('/api/select', {clear: true});
      else if (positions.length) this.send('/api/select', {positions, mode, unit});
    }

    macroById(id) { return this.macros.find(m => m.id === id); }

    async smartOrder(tile) {
      if (!tile) return;
      await this.selecting;
      if (!this.selectionCount()) { this.say('先按住右键圈出自己的细胞，再右键单击下令。', true); return; }
      const d = this.view.data, owner = d.owners[tile[1] * d.width + tile[0]];
      const macro = owner > 0 && owner !== d.myPlayer ? this.macroById('attack') : this.macroById('move');
      if (macro) this.order(macro, tile);
    }

    async choose(macro) {
      await this.selecting;
      if (!this.selectionCount()) { this.say('先按住右键圈出自己的细胞。', true); return; }
      if (macro.needs_target) this.setTargeting(macro);
      else this.order(macro, null);
    }

    async order(macro, tile) {
      this.setTargeting(null);
      if (macro.needs_target && !tile) return;
      const count = this.selectionCount();
      const reply = await this.send('/api/orders', {macro, target: tile});
      if (reply) this.say('已下令“' + macro.name + '”：' + count + ' 个细胞' + (tile ? '，目标 ' + tile.join(', ') : ''));
    }

    handBack(all) {
      if (!all && !this.selectionCount()) return;
      this.send('/api/orders', {clear: all ? 'all' : 'selection'}).then(reply => {
        if (reply) this.say(all ? '所有细胞已交还物种程序。' : '选中的细胞已交还物种程序。');
      });
    }

    key(event) {
      const target = event.target;
      if (target && (target.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName))) return;
      if (this.isBlocked() || this.mode === 'auto') return;
      if (!this.over && root.document.activeElement !== this.canvas) return;
      if (event.key === 'Escape') {
        if (this.targeting) this.setTargeting(null);
        else if (this.selectionCount()) this.send('/api/select', {clear: true});
        event.preventDefault();
        return;
      }
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'a') {
        event.preventDefault();
        this.send('/api/select', {all: true});
        return;
      }
      if (event.ctrlKey || event.metaKey || event.altKey || event.key.length !== 1) return;
      const key = event.key.toUpperCase();
      if (key === 'S') { event.preventDefault(); this.handBack(false); return; }
      const macro = this.macros.find(m => m.key === key);
      if (!macro) return;
      event.preventDefault();
      this.choose(macro);
    }

    /* ── state ────────────────────────────────────────────────────────── */
    setMacros(macros) { this.macros = macros.slice(); this.renderBar(); }

    setUnit(unit) {
      this.unit = unit;
      try { if (root.localStorage) root.localStorage.setItem(UNIT_KEY, unit); } catch (_) { /* private mode */ }
      this.syncButtons();
    }

    setTargeting(macro) {
      this.targeting = macro;
      this.canvas.style.cursor = macro ? 'crosshair' : '';
      this.renderBar();
    }

    say(text, error) { this.note = text || ''; this.noteError = !!error; this.renderBar(); }

    /* Called with each /api/state, or with a request's reply. */
    update(state) {
      if (!state || !state.command) return;
      this.snapshot = state.command;
      /* A code macro that failed or was withdrawn says so once. */
      const error = state.command.error || null;
      if (error && error !== this.lastError) { this.note = error; this.noteError = true; }
      this.lastError = error;
      this.syncButtons();
      this.renderBar();
      this.view.render();
    }

    syncButtons() {
      if (this.unitButton) {
        this.unitButton.textContent = '圈选：' + (this.unit === 'entity' ? '个体' : '细胞');
        this.unitButton.setAttribute('aria-pressed', String(this.unit === 'entity'));
      }
      const mode = this.mode;
      if (this.unitButton) this.unitButton.hidden = mode === 'auto';
      if (this.pauseButton) {
        const paused = !!(this.snapshot && this.snapshot.paused);
        this.pauseButton.hidden = mode === 'auto';
        this.pauseButton.disabled = mode === 'manual';
        this.pauseButton.textContent = mode === 'manual' ? '纯手动：服务器设定' : '纯手动：' + (paused ? '开' : '关');
        this.pauseButton.title = mode === 'manual' ? '这个服务器是手动模式，物种程序不会运行'
          : '暂停物种程序：没有指令的细胞只在脚下有食物时进食，其余全听你指挥';
        this.pauseButton.setAttribute('aria-pressed', String(paused));
      }
    }

    renderBar() {
      const bar = this.bar, s = this.snapshot;
      if (!bar) return;
      const count = this.selectionCount(), orders = s ? s.orders : [];
      bar.hidden = !(count || orders.length || this.targeting || this.note);
      bar.replaceChildren();
      const info = el('div', 'command-info');
      if (this.targeting) {
        info.append(el('strong', '', '“' + this.targeting.name + '”'), el('span', '', '左键点击地图选择目标'));
        bar.append(info);
        const keys = el('div', 'command-keys');
        keys.append(keyButton('Esc', '取消', () => this.setTargeting(null)));
        bar.append(keys);
      } else {
        if (count) {
          info.append(el('strong', '', '已选 ' + count + ' 个细胞'));
          if (s.selection.entities) info.append(el('span', '', s.selection.entities + ' 个个体'));
        }
        if (orders.length) {
          info.append(el('span', '', '进行中：' + orders.map(o => o.name + ' ' + o.count).join(' · ')));
        }
        bar.append(info);
        const keys = el('div', 'command-keys');
        if (count) {
          for (const macro of this.macros) {
            keys.append(keyButton(macro.key, macro.name, () => this.choose(macro), macro.needs_target ? '需要在地图上点选目标' : ''));
          }
          keys.append(keyButton('S', '交还程序', () => this.handBack(false), '选中的细胞回到物种程序'));
        }
        if (orders.length) keys.append(keyButton('', '全部交还', () => this.handBack(true), '取消所有进行中的指令'));
        if (keys.childNodes.length) bar.append(keys);
      }
      if (this.note) {
        const note = el('p', 'command-note' + (this.noteError ? ' error' : ''), this.note);
        bar.append(note);
      }
    }

    /* ── drawing on the map ───────────────────────────────────────────── */
    draw(ctx, toCanvas, tile) {
      const s = this.snapshot, k = this.canvas.width / (this.canvas.getBoundingClientRect().width || this.canvas.width);
      if (s) {
        ctx.fillStyle = '#fff';
        for (const [x, y] of s.ordered) {
          const [px, py] = toCanvas(x, y);
          ctx.fillRect(Math.round(px) - k, Math.round(py) - k, 2 * k, 2 * k);
        }
        const half = Math.max(2 * k, Math.round(tile * .45));
        for (const [color, inset] of [['#000', -1], ['#fff', 0]]) {
          ctx.strokeStyle = color;
          ctx.lineWidth = k;
          ctx.beginPath();
          for (const [x, y] of s.selection.cells) {
            const [px, py] = toCanvas(x, y), h = half - inset * k;
            ctx.rect(Math.round(px - h) + .5, Math.round(py - h) + .5, Math.round(2 * h), Math.round(2 * h));
          }
          ctx.stroke();
        }
        for (const o of s.orders) if (o.target) this.drawTarget(ctx, toCanvas(o.target[0], o.target[1]), o.key, k);
      }
      if (this.lasso && this.lasso.far) this.drawLasso(ctx, k);
    }

    drawTarget(ctx, point, label, k) {
      const px = Math.round(point[0]), py = Math.round(point[1]), r = 7 * k, gap = 2 * k;
      for (const [color, width] of [['#000', 3 * k], ['#fff', k]]) {
        ctx.strokeStyle = color;
        ctx.lineWidth = width;
        ctx.beginPath();
        ctx.moveTo(px - r, py); ctx.lineTo(px - gap, py);
        ctx.moveTo(px + gap, py); ctx.lineTo(px + r, py);
        ctx.moveTo(px, py - r); ctx.lineTo(px, py - gap);
        ctx.moveTo(px, py + gap); ctx.lineTo(px, py + r);
        ctx.stroke();
      }
      if (!label) return;
      ctx.font = '600 ' + Math.round(10 * k) + 'px "JetBrains Mono", Consolas, monospace';
      const w = ctx.measureText(label).width + 6 * k, h = 13 * k, x = px + r + 2 * k, y = py - r - h / 2;
      ctx.fillStyle = '#000';
      ctx.fillRect(x, y, w, h);
      ctx.fillStyle = '#fff';
      ctx.textBaseline = 'middle';
      ctx.fillText(label, x + 3 * k, y + h / 2 + k / 2);
    }

    drawLasso(ctx, k) {
      const width = this.canvas.width, height = this.canvas.height;
      ctx.beginPath();
      this.lasso.points.forEach(([fx, fy], i) => (i ? ctx.lineTo : ctx.moveTo).call(ctx, fx * width, fy * height));
      ctx.closePath();
      ctx.fillStyle = 'rgba(255,255,255,.1)';
      ctx.fill();
      ctx.setLineDash([4 * k, 3 * k]);
      for (const [color, w] of [['#000', 3 * k], ['#fff', k]]) {
        ctx.strokeStyle = color;
        ctx.lineWidth = w;
        ctx.stroke();
      }
      ctx.setLineDash([]);
    }
  }

  root.CellCommand = {Commander, pointInPolygon, cellsInLasso};
})(typeof window === 'undefined' ? globalThis : window);

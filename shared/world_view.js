/* Shared world-map renderer. Colors identify owners, never cell types.
 *
 * Two drawing modes:
 * - pixel mode (zoomed out, < VECTOR_MIN screen pixels per tile): one pixel per tile;
 * - droplet mode: each cell is a flat round disc, and bonded cells are joined
 *   by rounded bridges, so a bonded entity reads as one body.
 * The style is flat and geometric: plain colour fills, no textures or gloss.
 * Colours around the world (background, fog, grid, outlines) follow the page
 * theme, <html data-theme="dark|light">; a 'cellgame:theme' window event
 * repaints the map. The world itself stays a 2D grid; shapes are visual only.
 * setMode('2.5d') switches to the isometric view in world_view_25d.js (with
 * world_view_models.js), when those scripts are loaded; it reuses the data,
 * effects and controls here.
 */
(function (root) {
  'use strict';
  /* Map colours per UI theme. Terrain keeps its hue in both themes; the canvas
     around it, fog, grid and outlines follow the theme. fade = [r, g, b, t]:
     remembered tiles are mixed by t towards that colour. */
  const THEMES = {
    dark: {bg: '#000000', unseen: [8, 8, 8], empty: [20, 20, 20], fade: [0, 0, 0, .58],
           ground: {1: [34, 46, 35], 2: [24, 40, 31], 3: [52, 46, 35], 4: [40, 46, 52]},
           grid: 'rgba(255,255,255,.05)', ink: 'rgba(255,255,255,.9)', membrane: 'rgba(255,255,255,.32)', boundary: '#ffffff',
           iso: {bg: '#000000', unseen: [26, 26, 28], fog: [0, 0, 0], slab: [46, 46, 50], shadow: 'rgba(0,0,0,.18)'}},
    light: {bg: '#ffffff', unseen: [246, 246, 246], empty: [236, 236, 236], fade: [255, 255, 255, .6],
            ground: {1: [222, 232, 214], 2: [204, 220, 206], 3: [238, 229, 208], 4: [230, 235, 239]},
            grid: 'rgba(0,0,0,.05)', ink: 'rgba(0,0,0,.78)', membrane: 'rgba(0,0,0,.2)', boundary: '#111111',
            iso: {bg: '#ffffff', unseen: [234, 234, 236], fog: [255, 255, 255], slab: [208, 208, 212], shadow: 'rgba(0,0,0,.1)'}},
  };
  const FOOD_COLORS = {plant: [86, 168, 106], berry: [214, 98, 140]};
  const MATERIAL_COLORS = {2: [234, 98, 46], 3: [150, 112, 178]};                     // lava, thorns
  const BLOCK_COLORS = {1: [150, 112, 80], 2: [142, 148, 156], 3: [216, 196, 148]};   // wood, stone, sand
  const FAUNA_COLORS = {1: [216, 202, 178], 2: [178, 128, 88], 3: [112, 118, 134]};   // rabbit, deer, wolf
  function themeName() {
    const el = root.document && root.document.documentElement;
    return el && el.dataset && el.dataset.theme === 'light' ? 'light' : 'dark';
  }
  const rgb = c => 'rgb(' + c[0] + ',' + c[1] + ',' + c[2] + ')';
  const mix = (c, d, t) => [0, 1, 2].map(k => Math.round(c[k] + (d[k] - c[k]) * t));
  const faded = (c, t) => [0, 1, 2].map(k => Math.round(c[k] + (t.fade[k] - c[k]) * t.fade[3]));
  function roundRect(ctx, x, y, w, h, r) {
    if (ctx.roundRect) { ctx.beginPath(); ctx.roundRect(x, y, w, h, r); ctx.fill(); }
    else ctx.fillRect(x, y, w, h);
  }
  const MODES = ['2d', '2.5d'];
  const PALETTE = ['#F4B66A','#B692F6','#67C9EA','#EF87A7','#F2DE82','#9DAEF5','#E9936C','#8CD6C0'];
  const VECTOR_MIN = 3;          // screen pixels per tile before droplets are drawn
  const EFFECT_MS = 800;         // every visual effect ends within this time
  const DIRS = [[-1,-1],[0,-1],[1,-1],[-1,0],[1,0],[-1,1],[0,1],[1,1]];
  const FORWARD = [2, 4, 6, 7];  // bond bits drawn once per pair: (1,-1) (1,0) (0,1) (1,1)
  function defaultColor(id) { return PALETTE[((id - 1) % PALETTE.length + PALETTE.length) % PALETTE.length]; }
  /* The answer of /api/state?format=binary (client/state_frame.py): the state,
     its map layers as typed arrays on the received memory. */
  function readFrame(buffer) {
    const types = {uint8: Uint8Array, int16: Int16Array, int32: Int32Array}, start = 4 + new DataView(buffer).getUint32(0, true);
    const state = JSON.parse(new TextDecoder().decode(new Uint8Array(buffer, 4, start - 4))), area = state.world_w * state.world_h, layers = {};
    for (const [name, [offset, type]] of Object.entries(state.layers)) layers[name] = new types[type](buffer, start + offset, area);
    return {...state, layers};
  }
  function fromHex(hex) {
    if (!/^#[0-9a-fA-F]{6}$/.test(hex || '')) return [244, 182, 106];
    return [parseInt(hex.slice(1, 3), 16), parseInt(hex.slice(3, 5), 16), parseInt(hex.slice(5, 7), 16)];
  }
  function shade(hex, amount) {   // amount > 0 lightens, < 0 darkens
    const [r, g, b] = fromHex(hex), t = amount < 0 ? 0 : 255, p = Math.abs(amount);
    return 'rgb(' + [r, g, b].map(c => Math.round(c + (t - c) * p)).join(',') + ')';
  }
  /* A wild animal seen from above: a flat body and head with a hairline edge. */
  function drawAnimal(ctx, kind, px, py, s) {
    const color = FAUNA_COLORS[kind];
    if (!color) return;
    const body = kind === 1 ? .2 : kind === 2 ? .3 : .27, head = body * .55;
    ctx.fillStyle = rgb(color);
    ctx.strokeStyle = rgb(color.map(c => Math.round(c * .62)));
    ctx.lineWidth = Math.max(1, s * .035);
    ctx.beginPath(); ctx.ellipse(px - s * .05, py + s * .04, s * body, s * body * .72, 0, 0, Math.PI * 2); ctx.fill();
    if (s >= 6) ctx.stroke();
    ctx.beginPath(); ctx.arc(px + s * body * .95, py - s * body * .35, s * head, 0, Math.PI * 2); ctx.fill();
    if (s >= 6) ctx.stroke();
  }
  const ease = {
    inOut: t => t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2,
    out: t => 1 - Math.pow(1 - t, 3),
    back: t => 1 + 2.2 * Math.pow(t - 1, 3) + 1.2 * Math.pow(t - 1, 2),
  };
  class WorldView {
    constructor(canvas, label, options = {}) {
      this.canvas = canvas;
      this.label = label;
      this.context = canvas.getContext('2d');
      this.buffer = document.createElement('canvas');
      this.bufferContext = this.buffer.getContext('2d');
      this.zoom = 1;
      this.width = 0;
      this.height = 0;
      this.centerX = 0;
      this.centerY = 0;
      this.data = null;
      this.drag = null;
      this.hoverHandler = null;
      this.overlay = null;
      this.effectsEnabled = typeof options.effectsEnabled === 'boolean' ? options.effectsEnabled
        : !(root.matchMedia && root.matchMedia('(prefers-reduced-motion: reduce)').matches);
      this.effects = [];
      this.frame = null;
      this.active = false;
      this.hasLiving = false;
      this.lastAmbientDraw = 0;
      this.boundaryMode = "entity";
      this.mode = '2d';
      canvas.style.touchAction = 'none';
      if (root.addEventListener) root.addEventListener('cellgame:theme', () => this.refreshTheme());
      if (root.document && root.document.addEventListener) {
        root.document.addEventListener('visibilitychange', () => {
          if (root.document.hidden) this.cancelFrame();
          else this.scheduleFrame();
        });
      }
      if (root.ResizeObserver) {
        this.resizeObserver = new root.ResizeObserver(() => this.render());
        this.resizeObserver.observe(canvas);
      }
      canvas.addEventListener('wheel', event => {
        event.preventDefault();
        this.wheel(event);
      }, {passive: false});
      this.listenFingers(canvas);
      canvas.addEventListener('pointerdown', event => {
        const turning = this.canTurn() && (event.button === 1 || (event.button === 0 && event.shiftKey));
        if (event.button !== 0 && !turning) return;   // the right button belongs to the lab's lasso
        if (this.hoverHandler) this.hoverHandler(null);
        if (turning) {
          this.turning = {x: event.clientX, y: event.clientY};
          canvas.setPointerCapture(event.pointerId); event.preventDefault();
          return;
        }
        this.drag = {x: event.clientX, y: event.clientY, cx: this.centerX, cy: this.centerY};
        canvas.setPointerCapture(event.pointerId);
      });
      canvas.addEventListener('pointermove', event => {
        if (!this.data) return;
        const rect = canvas.getBoundingClientRect();
        if (this.turning) {
          this.turnBy((event.clientX - this.turning.x) / 200, (event.clientY - this.turning.y) / 300);
          this.turning = {x: event.clientX, y: event.clientY};
          return;
        }
        if (!this.drag) {
          if (this.hoverHandler && event.buttons) { this.hoverHandler(null); return; }   // e.g. a right-button lasso
          if (this.hoverHandler) {
            const point = this.screenToWorld((event.clientX - rect.left) / rect.width, (event.clientY - rect.top) / rect.height);
            const x = Math.floor(point.x), y = Math.floor(point.y);
            this.hoverHandler(x >= 0 && x < this.width && y >= 0 && y < this.height && this.data.owners[y*this.width+x]
              ? {x,y,clientX:event.clientX,clientY:event.clientY} : null);
          }
          return;
        }
        this.dragTo(event, rect);
        this.render();
      });
      canvas.addEventListener('pointerleave', () => { if (this.hoverHandler) this.hoverHandler(null); });
      canvas.addEventListener('pointerup', () => { this.drag = null; this.turning = null; });
      canvas.addEventListener('pointercancel', () => { this.drag = null; this.turning = null; });
      canvas.addEventListener('keydown', event => {
        if (event.key === '+' || event.key === '=') this.setZoom(this.zoom * 2);
        else if (event.key === '-') this.setZoom(this.zoom / 2);
        else {
          const way = {ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1]}[event.key];
          if (!way) return;
          if (event.shiftKey && this.canTurn()) this.turnBy(way[0] * .26, way[1] * .1);
          else {
            const [x, y] = this.isIso() ? this.alongScreen(way) : way;
            this.centerX += x * this.width / this.zoom / 8; this.centerY += y * this.height / this.zoom / 8;
            this.render();
          }
        }
        event.preventDefault();
      });
    }
    /* Two fingers zoom the map and, where it can turn, turn it. */
    listenFingers(canvas) {
      const down = new Map(), spread = () => {
        const [a, b] = down.values();
        return {x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, wide: Math.max(20, Math.hypot(b.x - a.x, b.y - a.y)), angle: Math.atan2(b.y - a.y, b.x - a.x)};
      };
      let last = null, twist = 0;
      canvas.addEventListener('pointerdown', event => {
        if (event.pointerType !== 'touch') return;
        down.set(event.pointerId, {x: event.clientX, y: event.clientY});
        if (down.size < 2) return;
        event.stopImmediatePropagation(); canvas.setPointerCapture(event.pointerId);
        this.drag = this.turning = null; twist = 0; last = down.size === 2 ? spread() : null;
      });
      canvas.addEventListener('pointermove', event => {
        const finger = down.get(event.pointerId);
        if (!finger) return;
        finger.x = event.clientX; finger.y = event.clientY;
        if (!last) return;
        event.stopImmediatePropagation();
        if (!this.data) return;
        const now = spread(), turn = Math.atan2(Math.sin(now.angle - last.angle), Math.cos(now.angle - last.angle)), loose = Math.abs(twist) > .12;
        twist += turn;      // a small twist is only an unsteady hand
        this.pinch(last, now, this.canTurn() && loose ? turn : 0, canvas.getBoundingClientRect()); last = now;
      });
      const lift = event => {
        if (!down.delete(event.pointerId)) return;
        last = down.size === 2 ? spread() : null;
        if (down.size !== 1) return;
        const [rest] = down.values();      // the finger that stays goes on dragging
        this.drag = {x: rest.x, y: rest.y, cx: this.centerX, cy: this.centerY}; event.stopImmediatePropagation();
      };
      for (const type of ['pointerup', 'pointercancel', 'lostpointercapture']) canvas.addEventListener(type, lift);
    }
    /* Zoom and turn so that the land between the fingers stays between them. */
    pinch(from, to, turn, rect) {
      const land = p => this.screenToWorld((p.x - rect.left) / rect.width, (p.y - rect.top) / rect.height), before = land(from);
      this.zoom = Math.max(1, Math.min(16, this.zoom * to.wide / from.wide));
      const after = land(to);
      this.centerX += before.x - after.x; this.centerY += before.y - after.y; this.setZoom(this.zoom);
    }
    setHoverHandler(handler) { this.hoverHandler = handler; }
    /* fn(ctx, toCanvas, tile) runs after every frame; toCanvas(x, y) gives the
       canvas pixel at a tile's centre in either view, tile its size in pixels. */
    setOverlay(fn) { this.overlay = fn; this.render(); }
    drawOverlay(toCanvas, tile) {
      if (!this.overlay) return;
      const ctx = this.context;
      ctx.save();
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      this.overlay(ctx, toCanvas, tile);
      ctx.restore();
    }
    /* Canvas fractions (0..1) to world tile coordinates, for the current mode. */
    screenToWorld(fx, fy) {
      if (this.isIso()) return this.isoScreenToWorld(fx * this.canvas.width, fy * this.canvas.height);
      const {w,h,x0,y0} = this.viewport();
      return {x: x0 + fx * w, y: y0 + fy * h};
    }
    /* The same for a movement that starts at (fromX, fromY). */
    /* Move the view so that the land under the finger stays there. */
    dragTo(event, rect) {
      this.centerX = this.drag.cx; this.centerY = this.drag.cy;
      const delta = this.screenDeltaToWorld((event.clientX - this.drag.x) / rect.width, (event.clientY - this.drag.y) / rect.height,
                                            (this.drag.x - rect.left) / rect.width, (this.drag.y - rect.top) / rect.height);
      this.centerX = this.drag.cx - delta.x;
      this.centerY = this.drag.cy - delta.y;
    }
    screenDeltaToWorld(fx, fy, fromX = 0, fromY = 0) {
      if (this.isIso()) {
        const w = this.canvas.width, h = this.canvas.height;
        const a = this.isoScreenToWorld(fromX * w, fromY * h, true), b = this.isoScreenToWorld((fromX + fx) * w, (fromY + fy) * h, true);
        return {x: b.x - a.x, y: b.y - a.y};
      }
      const {w,h} = this.viewport();
      return {x: fx * w, y: fy * h};
    }
    /* World direction of a direction on the screen (right, down) seen from the corner. */
    alongScreen([right, down], yaw = Math.PI / 4) {
      return [right * Math.sin(yaw) + down * Math.cos(yaw), down * Math.sin(yaw) - right * Math.cos(yaw)];
    }
    canTurn() { return false; }   // the 3D view can (world_view_3d.js)
    isIso() { return this.mode === '2.5d' && typeof this.renderIso === 'function'; }
    setMode(mode) {
      if (!MODES.includes(mode)) throw new Error('unknown view mode');
      this.mode = mode;
      if (this.data) this.update(this.data);
    }
    viewport() {
      const scale = Math.min(this.canvas.width / this.width, this.canvas.height / this.height) * this.zoom;
      const w = this.canvas.width / scale, h = this.canvas.height / scale;
      const clamp = (center, size, world) => size >= world ? world / 2 : Math.max(size / 2, Math.min(world - size / 2, center));
      this.centerX = clamp(this.centerX, w, this.width);
      this.centerY = clamp(this.centerY, h, this.height);
      return {w,h,x0:this.centerX-w/2,y0:this.centerY-h/2};
    }
    setBoundaryMode(mode) {
      if (!['off','entity','unity'].includes(mode)) throw new Error('unknown boundary mode');
      this.boundaryMode = mode;
      this.render();
    }
    colorOf(owner) { return (this.data && this.data.colors[owner]) || defaultColor(owner); }
    theme() { return THEMES[themeName()]; }
    /* Repaint everything theme-coloured after the page theme changes. */
    refreshTheme() {
      if (!this.data) return;
      this.paintBuffer();
      if (this.isIso()) this.updateIsoGround();
      this.isoStaticKey = null;
      this.render();
    }
    /* Tile-edge outlines, used in pixel mode. */
    drawBoundaries(x0, y0, w, h, sx, sy) {
      const d=this.data, mode=this.boundaryMode, ctx=this.context;
      if (mode === 'off' || (mode === 'entity' && !d.organisms) || (mode === 'unity' && !d.myPlayer)) return;
      const group = (x,y) => {
        if (x<0 || y<0 || x>=this.width || y>=this.height) return 0;
        const i=y*this.width+x;
        return mode === 'entity' ? (d.owners[i] ? d.organisms[i] : 0) : (d.owners[i] === d.myPlayer ? 1 : 0);
      };
      ctx.strokeStyle=this.theme().boundary;
      ctx.lineWidth=Math.max(1, Math.min(3, Math.min(sx,sy)*.12));
      ctx.beginPath();
      for (let y=Math.max(0,Math.floor(y0));y<Math.min(this.height,Math.ceil(y0+h));y++) {
        for (let x=Math.max(0,Math.floor(x0));x<Math.min(this.width,Math.ceil(x0+w));x++) {
          const id=group(x,y); if (!id) continue;
          const px=(x-x0)*sx,py=(y-y0)*sy;
          if (group(x,y-1)!==id) {ctx.moveTo(px,py);ctx.lineTo(px+sx,py);}
          if (group(x+1,y)!==id) {ctx.moveTo(px+sx,py);ctx.lineTo(px+sx,py+sy);}
          if (group(x,y+1)!==id) {ctx.moveTo(px,py+sy);ctx.lineTo(px+sx,py+sy);}
          if (group(x-1,y)!==id) {ctx.moveTo(px,py);ctx.lineTo(px,py+sy);}
        }
      }
      ctx.stroke();
    }
    wheel(event) { this.setZoom(this.zoom * (event.deltaY < 0 ? 2 : 0.5)); }
    setZoom(value) {
      this.zoom = Math.max(1, Math.min(16, value));
      if (this.label) this.label.textContent = Math.round(this.zoom * 10) / 10 + '×';
      this.render();
    }
    reset() {
      this.centerX = this.width / 2;
      this.centerY = this.height / 2;
      this.setZoom(1);
    }
    /* Look at your own cells: the one nearest to what is on screen, or with
       fromMiddle the middle of all of them. False when none is in sight. */
    focusOwn(fromMiddle = false) {
      const d = this.data;
      if (!d || !d.myPlayer) return false;
      const own = [];
      for (let i = 0; i < d.owners.length; i++) {
        if (d.owners[i] === d.myPlayer && (!d.seen || d.seen[i] === 1)) own.push([i % this.width, Math.floor(i / this.width)]);
      }
      if (!own.length) return false;
      const mean = k => own.reduce((sum, cell) => sum + cell[k], 0) / own.length;
      const [fx, fy] = fromMiddle ? [mean(0), mean(1)] : [this.centerX, this.centerY];
      const away = ([x, y]) => (x - fx) ** 2 + (y - fy) ** 2;
      const [x, y] = own.reduce((best, cell) => (away(cell) < away(best) ? cell : best));
      this.centerX = x + .5; this.centerY = y + .5;
      this.setZoom(Math.max(4, this.zoom));
      return true;
    }
    setEffectsEnabled(enabled) {
      this.effectsEnabled = !!enabled;
      if (!this.effectsEnabled) {
        this.effects = [];
        this.cancelFrame();
      } else if (this.data) {
        this.active = true;
        this.scheduleFrame();
      }
      this.render();
    }
    cancelFrame() {
      if (this.frame !== null && root.cancelAnimationFrame) root.cancelAnimationFrame(this.frame);
      this.frame = null;
    }
    clearEffects() {
      this.effects = [];
      this.active = false;
      this.cancelFrame();
    }
    now() { return root.performance && root.performance.now ? root.performance.now() : Date.now(); }
    scheduleFrame() {
      if (!this.effectsEnabled || !this.active || this.frame !== null || !root.requestAnimationFrame ||
          (root.document && root.document.hidden) || (!this.hasLiving && !this.effects.length && !this.alwaysMoving())) return;
      this.frame = root.requestAnimationFrame(() => {
        this.frame = null;
        if (!this.active || !this.effectsEnabled || (root.document && root.document.hidden)) return;
        const time = this.now();
        this.effects = this.effects.filter(effect => time - effect.started < EFFECT_MS);
        // Slow breathing does not need a full display-refresh redraw.
        if (this.effects.length || time - this.lastAmbientDraw >= this.ambientPause(time)) {
          this.lastAmbientDraw = time;
          this.render();
        }
        this.scheduleFrame();
      });
    }
    /* What the 3D view (world_view_3d.js) answers differently: whether the picture
       moves without any cells, and how long it may stand still, in ms. */
    alwaysMoving() { return false; }
    ambientPause() { return 100; }
    /* True when the view needs none of the 2D images below. */
    paintsItself() { return false; }
    addEffects(events) {
      if (!this.effectsEnabled || !Array.isArray(events) || !root.requestAnimationFrame) return;
      const started = this.now(), kinds = new Set(['move', 'birth', 'death', 'eat', 'attack', 'share']);
      this.effects = events.slice(0, 256).filter(event => Array.isArray(event) && event.length >= 6 &&
        kinds.has(event[0]) && event.slice(1, 6).every(Number.isInteger) &&
        event[1] >= 0 && event[1] < this.width && event[2] >= 0 && event[2] < this.height &&
        event[3] >= 0 && event[3] < this.width && event[4] >= 0 && event[4] < this.height && event[5] > 0)
        .map(event => ({event, started}));
      this.scheduleFrame();
    }
    breath(index, time) {
      if (!this.effectsEnabled || (this.data.seen && this.data.seen[index] !== 1)) return 1;
      const identity = (this.data.organisms && this.data.organisms[index]) || this.data.owners[index] || 0;
      const phase = ((Math.abs(identity) * 2.399963) % (Math.PI * 2));
      return 1 + .055 * Math.sin(time / 660 + phase);
    }
    update(data, events) {
      if (data.width !== this.width || data.height !== this.height) {
        this.clearEffects();
        this.width = data.width; this.height = data.height;
        this.centerX = this.width / 2; this.centerY = this.height / 2;
      }
      this.data = data;
      this.active = true;
      this.hasLiving = data.owners.some((owner, i) => owner > 0 && (!data.seen || data.seen[i] === 1));
      if (events && events.length) this.addEffects(events);
      if (this.isIso()) this.updateIsoGround(events);
      if (!this.paintsItself()) this.paintBuffer();
      this.render();
      this.scheduleFrame();
    }
    /* Two one-pixel-per-tile images: everything (pixel mode) and bare ground
       (under droplet mode). */
    paintBuffer() {
      const d = this.data, t = this.theme(), W = this.width, H = this.height, colors = {};
      if (!this.groundBuffer) {
        this.groundBuffer = root.document.createElement('canvas');
        this.groundContext = this.groundBuffer.getContext('2d');
      }
      for (const c of [this.buffer, this.groundBuffer]) { c.width = W; c.height = H; }
      const image = this.bufferContext.createImageData(W, H), ground = this.groundContext.createImageData(W, H);
      const put = (target, k, c) => { target.data[k] = c[0]; target.data[k+1] = c[1]; target.data[k+2] = c[2]; target.data[k+3] = 255; };
      for (let i = 0; i < W * H; i++) {
        const owner = d.owners[i], seen = d.seen ? d.seen[i] : 1, material = d.materials ? d.materials[i] : 0;
        let base = (d.biomes && t.ground[d.biomes[i]]) || t.empty, color;
        if (!seen) base = color = t.unseen;
        else if (owner) color = colors[owner] || (colors[owner] = fromHex(d.colors[owner] || defaultColor(owner)));
        else if (d.fauna && FAUNA_COLORS[d.fauna[i]]) color = FAUNA_COLORS[d.fauna[i]];
        else if (d.blocks && BLOCK_COLORS[d.blocks[i]]) color = mix(base, BLOCK_COLORS[d.blocks[i]], .5);
        else if (MATERIAL_COLORS[material]) color = MATERIAL_COLORS[material];
        else if (d.food[i] > 0) {   // a soft tint, so a zoomed-out world reads as areas, not speckle
          const amount = Math.min(1, d.food[i] / (d.foodScale || 1) / 15);
          color = mix(base, material === 1 ? FOOD_COLORS.berry : FOOD_COLORS.plant, .22 + .38 * amount);
        } else color = base;
        // Remembered tiles are drawn faded: they may have changed since.
        if (seen === 2) { color = faded(color, t); base = faded(base, t); }
        put(image, i * 4, color); put(ground, i * 4, base);
      }
      this.bufferContext.putImageData(image, 0, 0);
      this.groundContext.putImageData(ground, 0, 0);
    }
    /* Tiles whose static cell is replaced by an animation this frame. */
    animatedTiles(time) {
      const hidden = new Set();
      for (const {event, started} of this.effects) {
        const [kind, , , tx, ty, owner] = event;
        if ((kind === 'move' || kind === 'birth') && time - started < EFFECT_MS * .7
            && this.data.owners[ty * this.width + tx] === owner) hidden.add(ty * this.width + tx);
      }
      return hidden;
    }
    render() {
      if (!this.data) return;
      const rect = this.canvas.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0) {
        const ratio = Math.min(2, root.devicePixelRatio || 1);
        const width = Math.max(1, Math.round(rect.width * ratio));
        const height = Math.max(1, Math.round(rect.height * ratio));
        if (this.canvas.width !== width) this.canvas.width = width;
        if (this.canvas.height !== height) this.canvas.height = height;
      }
      if (this.isIso()) { this.renderIso(this.now(), this.animatedTiles(this.now())); return; }
      const {w,h,x0,y0} = this.viewport();
      const ctx = this.context, cw = this.canvas.width, ch = this.canvas.height;
      const sx = cw / w, sy = ch / h, time = this.now(), hidden = this.animatedTiles(time);
      ctx.imageSmoothingEnabled = false;
      ctx.fillStyle = this.theme().bg;
      ctx.fillRect(0, 0, cw, ch);
      if (Math.min(sx, sy) < VECTOR_MIN) {
        ctx.drawImage(this.buffer, x0, y0, w, h, 0, 0, cw, ch);
        // Under a moving or newborn cell, show the bare ground.
        for (const index of hidden) {
          const tx = index % this.width, ty = Math.floor(index / this.width);
          ctx.drawImage(this.groundBuffer, tx, ty, 1, 1, (tx - x0) * sx, (ty - y0) * sy, sx, sy);
        }
        this.drawBoundaries(x0, y0, w, h, sx, sy);
        this.drawAmbientPixels(x0, y0, w, h, sx, sy, time);
      } else {
        this.drawDroplets(x0, y0, w, h, sx, sy, hidden, time);
      }
      this.drawEffects((x, y) => [(x - x0 + .5) * sx, (y - y0 + .5) * sy], Math.max(3, Math.min(sx, sy)), time);
      this.drawOverlay((x, y) => [(x - x0 + .5) * sx, (y - y0 + .5) * sy], Math.min(sx, sy));
    }
    drawAmbientPixels(x0, y0, w, h, sx, sy, time) {
      if (!this.effectsEnabled || !this.hasLiving) return;
      const d = this.data, ctx = this.context;
      let drawn = 0;
      for (let y = Math.max(0, Math.floor(y0)); y < Math.min(this.height, Math.ceil(y0+h)) && drawn < 800; y++) {
        for (let x = Math.max(0, Math.floor(x0)); x < Math.min(this.width, Math.ceil(x0+w)) && drawn < 800; x++) {
          const i = y * this.width + x;
          if (d.owners[i] <= 0 || (d.seen && d.seen[i] !== 1)) continue;
          ctx.globalAlpha = .16 + .15 * ((this.breath(i, time) - .945) / .11);
          ctx.fillStyle = this.colorOf(d.owners[i]);
          ctx.fillRect((x-x0)*sx-sx*.3, (y-y0)*sy-sy*.3, sx*1.6, sy*1.6);
          drawn++;
        }
      }
      ctx.globalAlpha = 1;
    }
    /* Droplet mode: ground, hazards, blocks, food, animals, then cells. */
    drawDroplets(x0, y0, w, h, sx, sy, hidden, time) {
      const ctx = this.context, d = this.data, W = this.width, s = Math.min(sx, sy), t = this.theme();
      const xa = Math.max(0, Math.floor(x0)), xb = Math.min(W, Math.ceil(x0 + w));
      const ya = Math.max(0, Math.floor(y0)), yb = Math.min(this.height, Math.ceil(y0 + h));
      const cx = x => (x - x0 + .5) * sx, cy = y => (y - y0 + .5) * sy;
      ctx.drawImage(this.groundBuffer, x0, y0, w, h, 0, 0, this.canvas.width, this.canvas.height);
      if (s >= 12) {   // a hairline grid once tiles are large
        ctx.strokeStyle = t.grid; ctx.lineWidth = 1; ctx.beginPath();
        for (let x = xa; x <= xb; x++) { ctx.moveTo((x - x0) * sx, 0); ctx.lineTo((x - x0) * sx, this.canvas.height); }
        for (let y = ya; y <= yb; y++) { ctx.moveTo(0, (y - y0) * sy); ctx.lineTo(this.canvas.width, (y - y0) * sy); }
        ctx.stroke();
      }
      const cells = [], food = [], animals = [], radius = Math.max(1, s * .12);
      for (let y = ya; y < yb; y++) for (let x = xa; x < xb; x++) {
        const i = y * W + x, seen = d.seen ? d.seen[i] : 1;
        if (!seen) continue;
        const hazard = d.materials && MATERIAL_COLORS[d.materials[i]], block = d.blocks && BLOCK_COLORS[d.blocks[i]];
        if (hazard || block) {
          const color = block || hazard, inset = block ? .08 : .14;
          ctx.fillStyle = rgb(seen === 2 ? faded(color, t) : color);
          roundRect(ctx, (x - x0 + inset) * sx, (y - y0 + inset) * sy, sx * (1 - 2 * inset), sy * (1 - 2 * inset), radius);
        }
        if (d.owners[i]) { if (!hidden.has(i)) cells.push(i); }
        else if (d.fauna && d.fauna[i]) animals.push(i);
        else if (!block && d.food[i] > 0) food.push(i);
      }
      const scale = d.foodScale || 1;
      for (const i of food) {
        const amount = Math.min(1, d.food[i] / scale / 15), x = i % W, y = (i - x) / W;
        ctx.globalAlpha = d.seen && d.seen[i] === 2 ? .35 : .9;
        ctx.fillStyle = rgb(d.materials && d.materials[i] === 1 ? FOOD_COLORS.berry : FOOD_COLORS.plant);
        ctx.beginPath(); ctx.arc(cx(x), cy(y), s * (.1 + .13 * amount), 0, Math.PI * 2); ctx.fill();
      }
      for (const i of animals) {
        const x = i % W, y = (i - x) / W;
        ctx.globalAlpha = d.seen && d.seen[i] === 2 ? .35 : 1;
        drawAnimal(ctx, d.fauna[i], cx(x), cy(y), s);
      }
      ctx.globalAlpha = 1;
      const bonded = (i, bit) => d.bonds && (d.bonds[i] >> bit) & 1;
      const neighbor = (i, bit) => {
        const x = i % W + DIRS[bit][0], y = Math.floor(i / W) + DIRS[bit][1];
        return x >= 0 && y >= 0 && x < W && y < this.height ? y * W + x : -1;
      };
      const pass = (radius, bridge, colorFor, include) => {
        for (const i of cells) {
          if (include && !include(i)) continue;
          const x = i % W, y = (i - x) / W, color = colorFor(i);
          ctx.globalAlpha = d.seen && d.seen[i] === 2 ? .35 : 1;
          ctx.fillStyle = color; ctx.strokeStyle = color;
          const pulse = this.breath(i, time);
          ctx.beginPath(); ctx.arc(cx(x), cy(y), s * radius * pulse, 0, Math.PI * 2); ctx.fill();
          ctx.lineWidth = s * bridge * pulse; ctx.lineCap = 'round';
          for (const bit of FORWARD) {
            const j = neighbor(i, bit);
            if (j < 0 || !bonded(i, bit) || d.owners[j] !== d.owners[i] || hidden.has(j)) continue;
            if (include && !include(j)) continue;
            ctx.beginPath(); ctx.moveTo(cx(x), cy(y)); ctx.lineTo(cx(j % W), cy(Math.floor(j / W))); ctx.stroke();
          }
        }
        ctx.globalAlpha = 1;
      };
      // Membrane: the same shape, larger, behind each body; then a darker rim.
      if (this.boundaryMode === 'entity' && d.organisms) pass(.54, 1, () => t.membrane);
      else if (this.boundaryMode === 'unity' && d.myPlayer) pass(.54, 1, () => t.membrane, i => d.owners[i] === d.myPlayer);
      const rims = new Map(), rim = owner => rims.get(owner) || rims.set(owner, shade(this.colorOf(owner), -.34)).get(owner);
      if (s >= 6) pass(.46, .72, i => rim(d.owners[i]));
      pass(.41, .6, i => this.colorOf(d.owners[i]));
      if (s < 5) return;
      ctx.strokeStyle = t.ink; ctx.lineWidth = Math.max(1, s * .06);
      for (const i of cells) {   // armour: a thin ring
        if (!d.types || d.types[i] !== 1) continue;
        const x = i % W, y = (i - x) / W;
        ctx.globalAlpha = d.seen && d.seen[i] === 2 ? .3 : 1;
        ctx.beginPath(); ctx.arc(cx(x), cy(y), s * .26, 0, Math.PI * 2); ctx.stroke();
      }
      ctx.globalAlpha = 1;
    }
    /* at(x, y) gives a tile centre on screen; s is the on-screen tile size. */
    drawEffects(at, s, time) {
      const ctx = this.context;
      const dot = (x, y, r) => { ctx.beginPath(); ctx.arc(x, y, Math.max(.8, r), 0, Math.PI * 2); ctx.fill(); };
      const ring = (x, y, r) => { ctx.beginPath(); ctx.arc(x, y, Math.max(.8, r), 0, Math.PI * 2); ctx.stroke(); };
      for (const {event, started} of this.effects) {
        const [kind, x, y, tx, ty, owner, type] = event;
        const t = Math.max(0, Math.min(1, (time - started) / EFFECT_MS));
        if (t >= 1) continue;
        const [ax, ay] = at(x, y), [bx, by] = at(tx, ty);
        if (Math.max(ax, bx) < -s * 3 || Math.max(ay, by) < -s * 3
            || Math.min(ax, bx) > this.canvas.width + s * 3 || Math.min(ay, by) > this.canvas.height + s * 3) continue;
        const color = this.colorOf(owner);
        ctx.save();
        ctx.fillStyle = color; ctx.strokeStyle = color; ctx.lineCap = 'round';
        ctx.lineWidth = Math.max(1, s * .08);
        if (kind === 'move') {
          const k = ease.inOut(Math.min(1, t / .7)), mx = ax + (bx - ax) * k, my = ay + (by - ay) * k;
          ctx.globalAlpha = .22 * (1 - t); ctx.lineWidth = s * .5;
          ctx.beginPath(); ctx.moveTo(ax, ay); ctx.lineTo(mx, my); ctx.stroke();
          ctx.globalAlpha = 1; dot(mx, my, s * .44);
          if (type === 1) { ctx.strokeStyle = 'rgba(255,255,255,.85)'; ring(mx, my, s * .34); }
        } else if (kind === 'birth') {
          const k = Math.min(1, t / .7), mx = ax + (bx - ax) * ease.out(k), my = ay + (by - ay) * ease.out(k);
          ctx.globalAlpha = .9 * (1 - k); ctx.lineWidth = s * .55 * (1 - k);
          ctx.beginPath(); ctx.moveTo(ax, ay); ctx.lineTo(mx, my); ctx.stroke();   // pinching off
          ctx.globalAlpha = 1; dot(mx, my, s * .44 * Math.max(.15, ease.back(k)));
        } else if (kind === 'death') {
          ctx.globalAlpha = 1 - t; dot(bx, by, s * .44 * (1 - ease.out(t)));
          ctx.globalAlpha = .7 * (1 - t); ring(bx, by, s * (.45 + t * 1.1));
          for (let k = 0; k < 6; k++) {
            const a = k * Math.PI / 3 + .4, r = s * (.3 + ease.out(t) * .9);
            dot(bx + Math.cos(a) * r, by + Math.sin(a) * r, s * .06 * (1 - t));
          }
        } else if (kind === 'eat') {
          ctx.strokeStyle = rgb(FOOD_COLORS.plant); ctx.globalAlpha = .9 * (1 - t);
          ring(bx, by, s * (.95 - .55 * ease.out(t)));          // absorbed inward
          ctx.fillStyle = rgb(FOOD_COLORS.plant); ctx.globalAlpha = .5 * Math.sin(Math.PI * t);
          dot(bx, by, s * .2);
        } else if (kind === 'attack') {
          const k = ease.out(Math.min(1, t * 2));
          ctx.strokeStyle = '#f0a040'; ctx.globalAlpha = 1 - t; ctx.lineWidth = Math.max(1, s * .1);
          ctx.beginPath(); ctx.moveTo(ax, ay); ctx.lineTo(ax + (bx - ax) * k, ay + (by - ay) * k); ctx.stroke();
          ring(bx, by, s * (.25 + t * .8));
        } else if (kind === 'share') {
          const k = ease.inOut(t);
          ctx.fillStyle = '#4fc3b0'; ctx.globalAlpha = Math.sin(Math.PI * t);
          dot(ax + (bx - ax) * k, ay + (by - ay) * k, s * .13);
        }
        ctx.restore();
      }
    }
  }
  function attachOrganismTooltip(view, tip) {
    let current = null, sequence = 0, lastKey = '';
    const originNames = {founder:'初始个体',birth:'独立繁殖',split:'分裂'};
    function place(hit) {
      tip.style.left = Math.max(8, Math.min(hit.clientX + 15, root.innerWidth - 240)) + 'px';
      tip.style.top = Math.max(8, Math.min(hit.clientY + 15, root.innerHeight - 200)) + 'px';
    }
    async function load() {
      if (!current) return;
      const {x,y} = current, request = ++sequence;
      try {
        const response = await fetch('/api/organism?x=' + x + '&y=' + y);
        const result = await response.json();
        if (request !== sequence || !current || current.x !== x || current.y !== y) return;
        const item = result.organism;
        if (!item) { tip.textContent = '暂无个体信息'; tip.hidden = false; return; }
        const parents = item.parent ? '#' + item.parent : '—';
        const merged = item.merged_from && item.merged_from.length ? '\nmerged  ' + item.merged_from.map(id => '#'+id).join(' ') : '';
        tip.textContent = 'entity  #' + item.id + '\nowner   ' + item.owner_name + '\ncells   ' + item.cells + '\nenergy  ' + item.energy
          + '\nkids    ' + item.children + '\nparent  ' + parents + '\norigin  ' + (originNames[item.origin] || item.origin) + merged;
        tip.hidden = false; place(current);
      } catch (_) { if (request === sequence) tip.hidden = true; }
    }
    view.setHoverHandler(hit => {
      if (!hit) { current = null; lastKey = ''; sequence++; tip.hidden = true; return; }
      current = hit; place(hit);
      const key = hit.x + ',' + hit.y;
      if (key !== lastKey) { lastKey = key; tip.hidden = true; load(); }
    });
    root.setInterval(() => { if (current) load(); }, 1200);
  }
  /* A button that flips the view between 2D and 2.5D and remembers the choice. */
  function attachViewModeButton(view, button, initial = '2d') {
    const key = 'cellgame.viewMode';
    let stored = null;
    try { stored = root.localStorage && root.localStorage.getItem(key); } catch (_) { stored = null; }
    const sync = () => {
      button.textContent = '视角：' + (view.mode === '2.5d' ? '2.5D' : '2D');
      button.setAttribute('aria-pressed', String(view.mode === '2.5d'));
    };
    view.setMode(MODES.includes(stored) ? stored : initial);
    sync();
    button.addEventListener('click', () => {
      view.setMode(view.mode === '2.5d' ? '2d' : '2.5d');
      try { if (root.localStorage) root.localStorage.setItem(key, view.mode); } catch (_) { /* private mode */ }
      sync();
    });
  }
  root.CellWorldView = {WorldView, attachViewModeButton, defaultColor, readFrame, attachOrganismTooltip,
    drawAnimal, shade, fromHex, rgb, themeName, THEMES, FOOD_COLORS, MATERIAL_COLORS, BLOCK_COLORS, FAUNA_COLORS};
})(typeof window === 'undefined' ? globalThis : window);

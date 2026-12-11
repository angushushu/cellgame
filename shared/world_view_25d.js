/* 2.5D (isometric) view for CellWorldView.WorldView, as a clean low-poly model.
 * Load after world_view.js and world_view_models.js.
 *
 * The world is a floating slab of land on a plain background (black or
 * white, following the page theme). Terrain is flat colour per biome, tinted
 * by plants, berries, lava and thorns; trees, stone and sand are flat-shaded
 * boxes from world_view_models.js; close up, food shows as small sprouts.
 * Cells are owner-coloured cubes that breathe and join bonded neighbours;
 * rabbits, deer and wolves are small box animals. Purely visual: the world
 * stays a 2D grid.
 *
 * Terrain and blocks change at most once per tick, so they are painted into a
 * cached layer; each frame redraws only cells, animals and the blocks standing
 * in front of them (to keep the back-to-front order), and effects.
 */
(function (root) {
  'use strict';
  const V = root.CellWorldView;
  if (!V || !V.Models) return;
  const X = V.Models, P = V.WorldView.prototype;
  const Z = 1.1;              // screen height of one tile unit, in half-tile widths
  const SLAB = 2.2;           // depth of the land slab under the surface
  const DETAIL = 4;           // half-tile width (px) before models get trunks, tiers and legs
  const CLOSE = 8;            // ... before hairline outlines and food sprouts
  const GROUND = {1: [146, 186, 122], 2: [106, 156, 106], 3: [226, 208, 160], 4: [226, 232, 238]};
  const LAVA = V.MATERIAL_COLORS[2], THORN = V.MATERIAL_COLORS[3];
  const PLANT = V.FOOD_COLORS.plant, BERRY = V.FOOD_COLORS.berry;
  // Blocks within this offset in front of a cell or animal may cover it.
  const FRONT = [[1,0],[0,1],[1,1],[2,0],[0,2],[2,1],[1,2],[2,2]];

  P.isoGeometry = function () {
    const cw = this.canvas.width, ch = this.canvas.height, span = this.width + this.height;
    const fit = Math.min(cw / span, ch / (span / 2 + SLAB * Z + 4));
    const a = fit * this.zoom * .94;
    this.centerX = Math.max(0, Math.min(this.width, this.centerX));
    this.centerY = Math.max(0, Math.min(this.height, this.centerY));
    const ox = cw / 2 - (this.centerX - this.centerY) * a, oy = ch / 2 - (this.centerX + this.centerY) * a / 2;
    const b = a / 2, z = a * Z;
    return {a, b, z, ox, oy, at: (x, y, h) => [ox + (x - y) * a, oy + (x + y) * b - h * z]};
  };
  /* Screen pixel to world tile coordinates on the ground plane. */
  P.isoScreenToWorld = function (px, py) {
    const g = this.isoGeometry(), u = (px - g.ox) / g.a, v = (py - g.oy) / g.b;
    return {x: (u + v) / 2, y: (v - u) / 2};
  };
  /* One pixel per tile: biome colours greened by plants, reddened by berries,
     lava and thorns; remembered land is fogged, unexplored land plain. */
  P.updateIsoGround = function () {
    const d = this.data, W = this.width, H = this.height, scale = d.foodScale || 1, t = this.theme().iso;
    if (!this.isoGround) {
      this.isoGround = root.document.createElement('canvas');
      this.isoGroundContext = this.isoGround.getContext('2d');
    }
    this.isoGround.width = W; this.isoGround.height = H;
    const image = this.isoGroundContext.createImageData(W, H);
    for (let i = 0; i < W * H; i++) {
      const seen = d.seen ? d.seen[i] : 1, material = d.materials ? d.materials[i] : 0;
      let color = (d.biomes && GROUND[d.biomes[i]]) || GROUND[1];
      if (!seen) color = t.unseen;
      else if (material === 2) color = LAVA;
      else if (material === 3) color = X.mix(color, THORN, .6);
      else if (d.food[i] > 0) color = X.mix(color, material === 1 ? BERRY : PLANT, (material === 1 ? .05 : .12) + (material === 1 ? .15 : .4) * Math.min(1, d.food[i] / scale / 15));
      if (seen === 2) color = X.mix(color, t.fog, .5);
      const k = i * 4;
      image.data[k] = color[0]; image.data[k + 1] = color[1]; image.data[k + 2] = color[2]; image.data[k + 3] = 255;
    }
    this.isoGroundContext.putImageData(image, 0, 0);
    this.isoVersion = (this.isoVersion || 0) + 1;
  };
  P.renderIso = function (time, hidden) {
    if (!this.isoGround || this.isoGround.width !== this.width || this.isoGround.height !== this.height) this.updateIsoGround();
    const ctx = this.context, g = this.isoGeometry(), range = this.isoRange();
    const key = [this.canvas.width, this.canvas.height, g.a, g.ox, g.oy, this.isoVersion].join('|');
    if (this.isoStaticKey !== key) {
      this.paintIsoStatic(g, range);
      this.isoStaticKey = key;
    }
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(this.isoStatic, 0, 0);
    this.paintIsoLiving(ctx, g, range, hidden, time);
    this.drawEffects((x, y) => g.at(x + .5, y + .5, .3), Math.max(3, g.a * 1.1), time);
    this.drawOverlay((x, y) => g.at(x + .5, y + .5, .3), g.a);
  };
  /* Background, the land slab's sides, the terrain, ground details and every block. */
  P.paintIsoStatic = function (g, r) {
    if (!this.isoStatic) {
      this.isoStatic = root.document.createElement('canvas');
      this.isoStaticContext = this.isoStatic.getContext('2d');
    }
    const cw = this.canvas.width, ch = this.canvas.height, a = g.a;
    this.isoStatic.width = cw; this.isoStatic.height = ch;
    const ctx = this.isoStaticContext;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.imageSmoothingEnabled = false;
    ctx.fillStyle = this.theme().iso.bg; ctx.fillRect(0, 0, cw, ch);
    this.paintIsoSides(ctx, g, r);
    ctx.setTransform(a, g.b, -a, g.b, g.ox, g.oy);
    ctx.drawImage(this.isoGround, 0, 0);
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    if (a >= DETAIL) this.paintIsoGroundDetails(ctx, g, r);
    const d = this.data;
    this.eachIsoTile(r, (x, y, i) => {
      if (d.blocks && d.blocks[i] && !d.owners[i] && !(d.fauna && d.fauna[i])) this.paintIsoBlock(ctx, g, x, y, i);
    });
  };
  /* The two front faces of the land slab: a thin band of the edge tile's
     surface colour over a plain slab in the theme's grey. */
  P.paintIsoSides = function (ctx, g, r) {
    const d = this.data, W = this.width, H = this.height, t = this.theme().iso;
    const slab = X.flat(t.slab), fog = X.flat(t.unseen);
    const wall = (x, y, faces) => {
      const i = y * W + x, seen = d.seen ? d.seen[i] : 1;
      X.box(ctx, g, x, y, x + 1, y + 1, -.35, 0, seen ? X.flat((d.biomes && GROUND[d.biomes[i]]) || GROUND[1]) : fog, {faces});
      X.box(ctx, g, x, y, x + 1, y + 1, -SLAB, -.35, seen ? slab : fog, {faces});
    };
    if (r.yb === H - 1) for (let x = r.xa; x <= r.xb; x++) wall(x, H - 1, 'l');
    if (r.xb === W - 1) for (let y = r.ya; y <= r.yb; y++) wall(W - 1, y, 'r');
  };
  /* Block shadows, thorns and, close up, small sprouts on food tiles. */
  P.paintIsoGroundDetails = function (ctx, g, r) {
    const d = this.data, at = g.at, scale = d.foodScale || 1, close = g.a >= CLOSE;
    ctx.fillStyle = this.theme().iso.shadow; ctx.beginPath();
    this.eachIsoTile(r, (x, y, i) => {
      if (!d.blocks || (d.blocks[i] !== 1 && d.blocks[i] !== 2)) return;
      const s = .4, pts = [at(x + s, y, 0), at(x + 1 + s, y, 0), at(x + 1 + s, y + 1, 0), at(x + s, y + 1, 0)];
      ctx.moveTo(pts[0][0], pts[0][1]); for (const q of pts.slice(1)) ctx.lineTo(q[0], q[1]); ctx.closePath();
    });
    ctx.fill();
    const spike = X.flat(THORN), sprout = X.flat(PLANT), berry = X.flat(BERRY);
    this.eachIsoTile(r, (x, y, i) => {
      const material = d.materials ? d.materials[i] : 0;
      if (d.blocks && d.blocks[i]) return;
      if (material === 3) {
        for (let k = 0; k < 3; k++) {
          const sx = x + .2 + .6 * X.hash(x, y, 40 + k), sy = y + .2 + .6 * X.hash(x, y, 50 + k);
          X.box(ctx, g, sx - .05, sy - .05, sx + .05, sy + .05, 0, .3, spike);
        }
      } else if (close && material !== 2 && d.food[i] > 0 && !d.owners[i]) {
        const amount = Math.min(1, d.food[i] / scale / 15), w = .07 + .05 * amount, h = .08 + .16 * amount;
        const sx = x + .5 + .3 * (X.hash(x, y, 60) - .5), sy = y + .5 + .3 * (X.hash(x, y, 61) - .5);
        X.box(ctx, g, sx - w, sy - w, sx + w, sy + w, 0, h, material === 1 ? berry : sprout);
      }
    });
  };
  P.eachIsoTile = function (r, visit) {
    const d = this.data, W = this.width;
    for (let sum = r.xa + r.ya; sum <= r.xb + r.yb; sum++) {
      for (let x = Math.max(r.xa, sum - r.yb); x <= Math.min(r.xb, sum - r.ya); x++) {
        const y = sum - x, i = y * W + x, seen = d.seen ? d.seen[i] : 1;
        if (seen) visit(x, y, i, seen);
      }
    }
  };
  P.paintIsoBlock = function (ctx, g, x, y, i) {
    const d = this.data, seen = d.seen ? d.seen[i] : 1;
    ctx.globalAlpha = seen === 2 ? .45 : 1;
    X.block(ctx, g, x, y, d.blocks[i], d.biomes ? d.biomes[i] : 1,
            {detail: g.a >= DETAIL, outline: g.a >= CLOSE});
    ctx.globalAlpha = 1;
  };
  /* Cells and animals, back to front, with the blocks that stand in front of
     them drawn again so they still cover what is behind them. */
  P.paintIsoLiving = function (ctx, g, r, hidden, time) {
    const d = this.data, W = this.width, H = this.height;
    const o = {detail: g.a >= DETAIL, outline: g.a >= CLOSE};
    const items = new Map();
    this.eachIsoTile(r, (x, y, i) => {
      const alive = d.owners[i] && !hidden.has(i), animal = !d.owners[i] && d.fauna && d.fauna[i];
      if (!alive && !animal) return;
      items.set(i, [x, y]);
      for (const [dx, dy] of FRONT) {
        const nx = x + dx, ny = y + dy, j = ny * W + nx;
        if (nx < W && ny < H && d.blocks && d.blocks[j] && !d.owners[j] && !(d.fauna && d.fauna[j])) items.set(j, [nx, ny]);
      }
    });
    const order = [...items].sort((u, v) => (u[1][0] + u[1][1]) - (v[1][0] + v[1][1]) || u[1][0] - v[1][0]);
    for (const [i, [x, y]] of order) {
      const seen = d.seen ? d.seen[i] : 1;
      ctx.globalAlpha = seen === 2 ? .45 : 1;
      if (d.owners[i]) this.paintIsoCell(ctx, g, x, y, i, time, o);
      else if (d.fauna && d.fauna[i]) this.paintIsoAnimal(ctx, g, x, y, d.fauna[i], o);
      else this.paintIsoBlock(ctx, g, x, y, i);
    }
    ctx.globalAlpha = 1;
  };
  /* Visible tile bounds, padded so tall objects near the edges still show. */
  P.isoRange = function () {
    const corners = [[0, 0], [this.canvas.width, 0], [0, this.canvas.height], [this.canvas.width, this.canvas.height]]
      .map(([px, py]) => this.isoScreenToWorld(px, py));
    const pad = 3;
    return {
      xa: Math.max(0, Math.floor(Math.min(...corners.map(c => c.x))) - pad),
      xb: Math.min(this.width - 1, Math.ceil(Math.max(...corners.map(c => c.x))) + pad),
      ya: Math.max(0, Math.floor(Math.min(...corners.map(c => c.y))) - pad),
      yb: Math.min(this.height - 1, Math.ceil(Math.max(...corners.map(c => c.y))) + pad),
    };
  };
  /* A breathing cube in the owner's colour; bridges to bonded neighbours at
     +x (bit 4) and +y (bit 6); armour shows a thin ring on top. */
  P.paintIsoCell = function (ctx, g, x, y, i, time, o) {
    const d = this.data, color = V.fromHex(this.colorOf(d.owners[i])), lift = .55 * this.breath(i, time);
    const bridge = X.flat(X.scaled(color, .88));
    const bonded = bit => d.bonds && (d.bonds[i] >> bit) & 1 && d.owners[i + (bit === 4 ? 1 : this.width)] === d.owners[i];
    if (x + 1 < this.width && bonded(4)) X.box(ctx, g, x + .8, y + .32, x + 1.2, y + .68, 0, lift * .7, bridge);
    if (y + 1 < this.height && bonded(6)) X.box(ctx, g, x + .32, y + .8, x + .68, y + 1.2, 0, lift * .7, bridge);
    const x0 = x + .12, y0 = y + .12, x1 = x + .88, y1 = y + .88;
    X.box(ctx, g, x0, y0, x1, y1, 0, lift, X.flat(color), {outline: o.outline});
    if (d.types && d.types[i] === 1) {   // armour
      const k = .14, pts = [g.at(x0 + k, y0 + k, lift), g.at(x1 - k, y0 + k, lift), g.at(x1 - k, y1 - k, lift), g.at(x0 + k, y1 - k, lift)];
      ctx.strokeStyle = this.theme().ink; ctx.lineWidth = Math.max(1, Math.round(g.a / 10));
      ctx.beginPath(); ctx.moveTo(pts[0][0], pts[0][1]); for (const q of pts.slice(1)) ctx.lineTo(q[0], q[1]); ctx.closePath(); ctx.stroke();
    }
  };
  /* Box animals facing +x: legs, body and head; rabbits and wolves get ears,
     wolves a tail. Zoomed out, only the body is drawn. */
  P.paintIsoAnimal = function (ctx, g, x, y, kind, o) {
    const color = V.FAUNA_COLORS[kind];
    if (!color) return;
    const cx = x + .5, cy = y + .5, opts = {outline: o.outline};
    const fur = X.flat(color), head = X.flat(X.scaled(color, 1.05)), leg = X.flat(X.scaled(color, .6));
    const shape = {
      1: {body: [-.17, .12, .12, 0, .24], head: [.08, .24, .08, .14, .32], legs: 0},
      2: {body: [-.26, .18, .12, .28, .5], head: [.14, .32, .07, .46, .66], legs: .28},
      3: {body: [-.28, .16, .13, .2, .44], head: [.12, .32, .09, .3, .5], legs: .2},
    }[kind];
    const [bx0, bx1, bw, bz0, bz1] = shape.body;
    if (!o.detail) { X.box(ctx, g, cx + bx0, cy - bw, cx + bx1, cy + bw, 0, bz1, fur); return; }
    if (shape.legs) {
      for (const [lx, ly] of [[bx0 + .02, -bw + .01], [bx1 - .07, -bw + .01], [bx0 + .02, bw - .06], [bx1 - .07, bw - .06]])
        X.box(ctx, g, cx + lx, cy + ly, cx + lx + .05, cy + ly + .05, 0, shape.legs, leg);
    }
    if (kind === 3) X.box(ctx, g, cx + bx0 - .12, cy - .03, cx + bx0, cy + .03, bz1 - .12, bz1 - .06, fur, opts);   // tail
    X.box(ctx, g, cx + bx0, cy - bw, cx + bx1, cy + bw, bz0, bz1, fur, opts);
    const [hx0, hx1, hw, hz0, hz1] = shape.head;
    X.box(ctx, g, cx + hx0, cy - hw, cx + hx1, cy + hw, hz0, hz1, head, opts);
    if (kind === 1 || kind === 3) {      // ears
      const tall = kind === 1 ? .2 : .08, ear = X.flat(X.scaled(color, .9));
      X.box(ctx, g, cx + hx0 + .04, cy - hw + .01, cx + hx0 + .08, cy - hw + .05, hz1, hz1 + tall, ear);
      X.box(ctx, g, cx + hx0 + .04, cy + hw - .05, cx + hx0 + .08, cy + hw - .01, hz1, hz1 + tall, ear);
    }
  };
})(typeof window === 'undefined' ? globalThis : window);

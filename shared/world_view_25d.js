/* 2.5D (isometric) view for CellWorldView.WorldView; load after world_view.js.
 *
 * The flat terrain is a top-down ground image drawn through an isometric
 * transform, resting on a slab of earth. Blocks, cells and wild animals stand
 * on it as shaded voxel prisms drawn back to front: trees are trunks under
 * leaf cubes, stone is a boulder, sand a low dune; cells are owner-coloured
 * cubes that breathe and join their bonded neighbours; rabbits, deer and
 * wolves are small voxel animals. Purely visual: the world stays a 2D grid.
 */
(function (root) {
  'use strict';
  const V = root.CellWorldView;
  if (!V) return;
  const P = V.WorldView.prototype;
  const SLAB = .9;            // depth of the earth slab under the map, in tiles
  const Z = 1.1;              // screen height of one tile unit, in half-tile widths
  const DETAIL = 4;           // half-tile width (px) before trunks, legs and heads are drawn
  const GRID = 10;            // half-tile width (px) before the tile grid is drawn
  const LEAVES = {1:[70,138,64], 2:[42,112,56], 3:[112,130,64], 4:[78,112,98]};   // by biome
  const TRUNK = [104,70,42], LEG = [58,48,40], EARTH = [58,44,32];
  const FOOD = [51,155,80], BERRY = [205,74,121], LAVA = [222,74,23], SPIKES = [147,94,159];
  const FAR = [11,23,16], UNSEEN = [4,8,6];

  const mix = (c, d, t) => [0, 1, 2].map(k => Math.round(c[k] + (d[k] - c[k]) * t));
  const scaled = (c, k) => c.map(v => Math.max(0, Math.min(255, Math.round(v * k))));
  const tileHash = (x, y) => (((x * 73856093) ^ (y * 19349663)) >>> 0) % 997 / 997;
  const styles = new Map();
  function style(c) {
    const key = c[0] * 65536 + c[1] * 256 + c[2];
    let value = styles.get(key);
    if (!value) { value = 'rgb(' + c[0] + ',' + c[1] + ',' + c[2] + ')'; styles.set(key, value); }
    return value;
  }

  P.isoGeometry = function () {
    const cw = this.canvas.width, ch = this.canvas.height, span = this.width + this.height;
    const fit = Math.min(cw / span, ch / (span / 2 + 2 * SLAB * Z + 4));
    const a = fit * this.zoom * .94;
    this.centerX = Math.max(0, Math.min(this.width, this.centerX));
    this.centerY = Math.max(0, Math.min(this.height, this.centerY));
    return {a, b: a / 2, z: a * Z,
            ox: cw / 2 - (this.centerX - this.centerY) * a,
            oy: ch / 2 - (this.centerX + this.centerY) * a / 2};
  };
  /* Screen pixel to world tile coordinates on the ground plane. */
  P.isoScreenToWorld = function (px, py) {
    const g = this.isoGeometry(), u = (px - g.ox) / g.a, v = (py - g.oy) / g.b;
    return {x: (u + v) / 2, y: (v - u) / 2};
  };
  /* Terrain only (biome, plants, hazards); objects are drawn as prisms. */
  P.updateIsoGround = function () {
    const d = this.data, W = this.width, H = this.height, scale = d.foodScale || 1;
    if (!this.isoGround) {
      this.isoGround = root.document.createElement('canvas');
      this.isoGroundContext = this.isoGround.getContext('2d');
    }
    this.isoGround.width = W; this.isoGround.height = H;
    const image = this.isoGroundContext.createImageData(W, H);
    for (let i = 0; i < W * H; i++) {
      const seen = d.seen ? d.seen[i] : 1, material = d.materials ? d.materials[i] : 0;
      let color = (d.biomes && V.BIOME_GROUND[d.biomes[i]]) || FAR;
      if (!seen) color = UNSEEN;
      else if (material === 2) color = LAVA;
      else if (material === 3) color = mix(color, SPIKES, .7);
      else if (d.food[i] > 0) color = mix(color, material === 1 ? BERRY : FOOD, .25 + .55 * Math.min(1, d.food[i] / scale / 15));
      if (seen === 2) color = scaled(color, .42);
      const k = i * 4;
      image.data[k] = color[0]; image.data[k + 1] = color[1]; image.data[k + 2] = color[2]; image.data[k + 3] = 255;
    }
    this.isoGroundContext.putImageData(image, 0, 0);
  };
  P.renderIso = function (time, hidden) {
    if (!this.isoGround || this.isoGround.width !== this.width || this.isoGround.height !== this.height) this.updateIsoGround();
    const ctx = this.context, cw = this.canvas.width, ch = this.canvas.height, W = this.width, H = this.height;
    const g = this.isoGeometry(), {a, b, z, ox, oy} = g;
    const at = (x, y, h) => [ox + (x - y) * a, oy + (x + y) * b - h * z];
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = this.data.seen ? '#040806' : '#09120e';
    ctx.fillRect(0, 0, cw, ch);
    this.drawIsoSlab(at, W, H);
    ctx.save();
    ctx.setTransform(a, b, -a, b, ox, oy);
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(this.isoGround, 0, 0);
    ctx.restore();
    const range = this.isoRange(g);
    if (a >= GRID) this.drawIsoGrid(at, range);
    this.drawIsoObjects(at, a, range, hidden, time);
    this.drawEffects((x, y) => at(x + .5, y + .5, .3), Math.max(3, a * 1.1), time);
  };
  P.drawIsoSlab = function (at, W, H) {
    const ctx = this.context, quad = (points, color) => {
      ctx.fillStyle = style(color); ctx.beginPath();
      points.forEach(([x, y, h], k) => { const [px, py] = at(x, y, h); if (k) ctx.lineTo(px, py); else ctx.moveTo(px, py); });
      ctx.closePath(); ctx.fill();
    };
    quad([[0, H, 0], [W, H, 0], [W, H, -SLAB], [0, H, -SLAB]], EARTH);
    quad([[W, 0, 0], [W, H, 0], [W, H, -SLAB], [W, 0, -SLAB]], scaled(EARTH, .7));
  };
  /* Visible tile bounds, padded so tall objects near the edges still show. */
  P.isoRange = function (g) {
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
  P.drawIsoGrid = function (at, r) {
    const ctx = this.context;
    ctx.strokeStyle = 'rgba(160,220,180,.06)'; ctx.lineWidth = 1; ctx.beginPath();
    for (let x = r.xa; x <= r.xb + 1; x++) { ctx.moveTo(...at(x, r.ya, 0)); ctx.lineTo(...at(x, r.yb + 1, 0)); }
    for (let y = r.ya; y <= r.yb + 1; y++) { ctx.moveTo(...at(r.xa, y, 0)); ctx.lineTo(...at(r.xb + 1, y, 0)); }
    ctx.stroke();
  };
  /* Back-to-front: rows of constant x + y, so nearer prisms cover farther ones. */
  P.drawIsoObjects = function (at, a, r, hidden, time) {
    const ctx = this.context, d = this.data, W = this.width, detail = a >= DETAIL;
    const box = (x0, y0, x1, y1, z0, z1, color) => {
      const n = at(x0, y0, z1), e = at(x1, y0, z1), s = at(x1, y1, z1), w = at(x0, y1, z1);
      const s0 = at(x1, y1, z0), w0 = at(x0, y1, z0), e0 = at(x1, y0, z0);
      ctx.fillStyle = style(scaled(color, .72));
      ctx.beginPath(); ctx.moveTo(...w); ctx.lineTo(...s); ctx.lineTo(...s0); ctx.lineTo(...w0); ctx.fill();
      ctx.fillStyle = style(scaled(color, .55));
      ctx.beginPath(); ctx.moveTo(...s); ctx.lineTo(...e); ctx.lineTo(...e0); ctx.lineTo(...s0); ctx.fill();
      ctx.fillStyle = style(color);
      ctx.beginPath(); ctx.moveTo(...n); ctx.lineTo(...e); ctx.lineTo(...s); ctx.lineTo(...w); ctx.fill();
      return [n, e, s, w];
    };
    for (let sum = r.xa + r.ya; sum <= r.xb + r.yb; sum++) {
      for (let x = Math.max(r.xa, sum - r.yb); x <= Math.min(r.xb, sum - r.ya); x++) {
        const y = sum - x, i = y * W + x, seen = d.seen ? d.seen[i] : 1;
        if (!seen) continue;
        ctx.globalAlpha = seen === 2 ? .45 : 1;
        if (d.owners[i]) { if (!hidden.has(i)) this.drawIsoCell(box, x, y, i, time, detail); }
        else if (d.fauna && d.fauna[i]) this.drawIsoAnimal(box, at, x, y, d.fauna[i], detail);
        else if (d.blocks && d.blocks[i]) this.drawIsoBlock(box, x, y, d.blocks[i], d.biomes ? d.biomes[i] : 1, detail);
      }
    }
    ctx.globalAlpha = 1;
  };
  P.drawIsoBlock = function (box, x, y, kind, biome, detail) {
    const vary = .9 + .2 * tileHash(x, y);
    if (kind === 1) {          // tree: trunk under a cube of leaves
      if (detail) box(x + .4, y + .4, x + .6, y + .6, 0, .5, TRUNK);
      box(x + .1, y + .1, x + .9, y + .9, detail ? .45 : 0, 1.25, scaled(LEAVES[biome] || LEAVES[1], vary));
    } else if (kind === 2) {   // stone boulder
      box(x + .06, y + .06, x + .94, y + .94, 0, .7 + .15 * tileHash(y, x), scaled(V.BLOCK_COLORS[2], vary));
    } else if (kind === 3) {   // sand dune
      box(x + .02, y + .02, x + .98, y + .98, 0, .28, scaled(V.BLOCK_COLORS[3], vary));
    }
  };
  P.drawIsoCell = function (box, x, y, i, time, detail) {
    const d = this.data, color = V.fromHex(this.colorOf(d.owners[i])), lift = .55 * this.breath(i, time);
    const bonded = bit => d.bonds && (d.bonds[i] >> bit) & 1 && d.owners[i + (bit === 4 ? 1 : this.width)] === d.owners[i];
    // Bridges to bonded neighbours at +x (bit 4) and +y (bit 6); those cubes are drawn later, on top.
    if (x + 1 < this.width && bonded(4)) box(x + .8, y + .3, x + 1.2, y + .7, 0, lift * .7, scaled(color, .9));
    if (y + 1 < this.height && bonded(6)) box(x + .3, y + .8, x + .7, y + 1.2, 0, lift * .7, scaled(color, .9));
    const [n, e, s, w] = box(x + .14, y + .14, x + .86, y + .86, 0, lift, color);
    const ctx = this.context;
    if (d.types && d.types[i] === 1) {   // armour: a bright rim on the top face
      ctx.strokeStyle = 'rgba(255,255,255,.85)'; ctx.lineWidth = Math.max(1, (e[0] - w[0]) * .06);
      ctx.beginPath(); ctx.moveTo(...n); ctx.lineTo(...e); ctx.lineTo(...s); ctx.lineTo(...w); ctx.closePath(); ctx.stroke();
    }
    if (detail) {                        // gloss on the top face
      ctx.fillStyle = 'rgba(255,255,255,.22)';
      ctx.beginPath(); ctx.ellipse((n[0] + w[0]) / 2 + (e[0] - w[0]) * .12, (n[1] + s[1]) / 2 - (s[1] - n[1]) * .12,
        (e[0] - w[0]) * .12, (s[1] - n[1]) * .1, 0, 0, Math.PI * 2); ctx.fill();
    }
  };
  /* Voxel animals facing +x: legs, body and head; rabbits get ears, deer
     antlers, wolves ears and a tail. Zoomed out, only the body is drawn. */
  P.drawIsoAnimal = function (box, at, x, y, kind, detail) {
    const color = V.FAUNA_COLORS[kind];
    if (!color) return;
    const cx = x + .5, cy = y + .5, ctx = this.context;
    const shape = {
      1: {body: [-.17, .12, .12, 0, .24], head: [.08, .24, .08, .14, .32], legs: 0},
      2: {body: [-.26, .18, .12, .28, .5], head: [.14, .32, .07, .46, .66], legs: .28},
      3: {body: [-.28, .16, .13, .2, .44], head: [.12, .32, .09, .3, .5], legs: .2},
    }[kind];
    const [bx0, bx1, bw, bz0, bz1] = shape.body;
    if (!detail) { box(cx + bx0, cy - bw, cx + bx1, cy + bw, 0, bz1, color); return; }
    if (shape.legs) {
      for (const [lx, ly] of [[bx0 + .02, -bw + .01], [bx1 - .07, -bw + .01], [bx0 + .02, bw - .06], [bx1 - .07, bw - .06]])
        box(cx + lx, cy + ly, cx + lx + .05, cy + ly + .05, 0, shape.legs, LEG);
    }
    if (kind === 3) box(cx + bx0 - .12, cy - .03, cx + bx0, cy + .03, bz1 - .12, bz1 - .06, color);   // tail
    box(cx + bx0, cy - bw, cx + bx1, cy + bw, bz0, bz1, color);
    const [hx0, hx1, hw, hz0, hz1] = shape.head;
    box(cx + hx0, cy - hw, cx + hx1, cy + hw, hz0, hz1, scaled(color, 1.06));
    if (kind === 1 || kind === 3) {      // ears
      const tall = kind === 1 ? .2 : .08, ear = scaled(color, kind === 1 ? .95 : .8);
      box(cx + hx0 + .04, cy - hw + .01, cx + hx0 + .08, cy - hw + .05, hz1, hz1 + tall, ear);
      box(cx + hx0 + .04, cy + hw - .05, cx + hx0 + .08, cy + hw - .01, hz1, hz1 + tall, ear);
    } else {                             // antlers
      ctx.strokeStyle = '#e8d6b0'; ctx.lineWidth = Math.max(1, (at(1, 0, 0)[0] - at(0, 0, 0)[0]) * .04); ctx.lineCap = 'round';
      ctx.beginPath();
      for (const side of [-1, 1]) {
        const base = at(cx + hx0 + .06, cy + side * .04, hz1), tip = at(cx + hx0 - .04, cy + side * .2, hz1 + .28);
        const prong = at(cx + hx0 + .06, cy + side * .14, hz1 + .2);
        ctx.moveTo(...base); ctx.lineTo(...tip); ctx.moveTo(...at(cx + hx0 + .01, cy + side * .12, hz1 + .14)); ctx.lineTo(...prong);
      }
      ctx.stroke();
    }
    const eye = at(cx + hx1, cy - hw * .45, (hz0 + hz1) / 2 + .03);
    ctx.fillStyle = '#141414';
    ctx.beginPath(); ctx.arc(eye[0], eye[1], Math.max(.6, (at(1, 0, 0)[0] - at(0, 0, 0)[0]) * .03), 0, Math.PI * 2); ctx.fill();
  };
})(typeof window === 'undefined' ? globalThis : window);

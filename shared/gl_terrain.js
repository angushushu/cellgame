/* The land and everything that stands on it, as numbers for the graphics card.
 * Load after gl_meshes.js. Pure data: runs without a browser.
 *
 * Terrain turns the tile arrays into a height per tile corner and three small
 * textures (biome shares, plants and sight, shade under blocks). Props turns
 * them into instances: trees, rocks, dunes, bushes, thorns and grass. Instances
 * are grouped by chunk so the renderer can skip what is off screen.
 */
(function (root) {
  'use strict';
  const V = root.CellWorldView;
  if (!V || !V.GL) return;
  const CHUNK = 16, PROP_FLOATS = 16, TURF = 4;
  const FOREST = 2, DESERT = 3, TUNDRA = 4;
  const WOOD = 1, STONE = 2, SAND = 3, BERRY = 1, LAVA = 2, THORN = 3;
  const LONG_AGO = -100;
  const TRACKS_LAST = 14, SNOW_TRACKS_LAST = 45;   // seconds until two thirds of a track are gone
  const linear = V.GL.linear;

  function hash(x, y, k) {
    let h = Math.imul(x | 0, 374761393) + Math.imul(y | 0, 668265263) + Math.imul(k | 0, 1274126177);
    h = Math.imul(h ^ (h >>> 13), 1103515245);
    return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
  }
  function smoothNoise(x, y, k) {
    const x0 = Math.floor(x), y0 = Math.floor(y), u = x - x0, v = y - y0, s = u * u * (3 - 2 * u), t = v * v * (3 - 2 * v);
    const top = hash(x0, y0, k) * (1 - s) + hash(x0 + 1, y0, k) * s, low = hash(x0, y0 + 1, k) * (1 - s) + hash(x0 + 1, y0 + 1, k) * s;
    return top * (1 - t) + low * t;
  }
  /* Box blur along rows and columns; edges repeat. */
  function blur(field, w, h, radius) {
    const out = new Float32Array(field.length), n = 2 * radius + 1;
    const pass = (from, to, count, length, step, line) => {
      for (let i = 0; i < count; i++) {
        const base = i * line, at = k => from[base + Math.max(0, Math.min(length - 1, k)) * step];
        let sum = 0;
        for (let k = -radius; k <= radius; k++) sum += at(k);
        for (let k = 0; k < length; k++) { to[base + k * step] = sum / n; sum += at(k + radius + 1) - at(k - radius); }
      }
    };
    pass(field, out, h, w, 1, w);
    const done = new Float32Array(field.length);
    pass(out, done, w, h, w, 1);
    return done;
  }
  const same = (a, b) => { if (a === b) return true; if (!a || !b || a.length !== b.length) return false; for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return false; return true; };

  class Terrain {
    constructor(width, height) {
      this.width = width; this.height = height; this.middle = 0;      // mean height of the land
      this.heights = new Float32Array((width + 1) * (height + 1));
      this.biome = new Uint8Array(width * height * 4);     // shares of forest, desert, tundra, lava
      this.layers = new Uint8Array(width * height * 4);    // plants, berries, thorns, sight
      this.shade = new Uint8Array(width * height).fill(255);
      this.trail = new Uint8Array(width * height); this.worn = new Float32Array(width * height); this.trodAt = 0;   // where something walked, 0..255
      this.biomes = null; this.materials = null; this.seen = null; this.blocks = null;
    }
    /* Which of land (heights and biomes), layers and shade changed. */
    update(d, now = 0) {
      const land = this.shaped === undefined || !same(this.biomes, d.biomes) || !same(this.materials, d.materials) || !same(this.seen, d.seen);
      const shade = land || !same(this.blocks, d.blocks);
      if (land) {
        this.biomes = d.biomes; this.materials = d.materials; this.seen = d.seen;
        this.shapeLand(d); this.shaped = true;
      }
      if (shade) { this.blocks = d.blocks; this.shadeBlocks(d); }
      this.paintLayers(d); this.tread(d, now);
      return {land, shade, layers: true};
    }
    shapeLand(d) {
      const W = this.width, H = this.height, lift = new Float32Array(W * H), pit = new Float32Array(W * H);
      for (let i = 0; i < W * H; i++) {
        const seen = !d.seen || d.seen[i], b = seen && d.biomes ? d.biomes[i] : 0, m = seen && d.materials ? d.materials[i] : 0;
        this.biome.fill(0, i * 4, i * 4 + 4);
        if (b >= FOREST) this.biome[i * 4 + b - FOREST] = 255;
        if (m === LAVA) { this.biome[i * 4 + 3] = 255; pit[i] = 1; }
        lift[i] = b === TUNDRA ? 1.35 : b === FOREST ? .42 : b === DESERT ? -.12 : 0;
      }
      // Where grass can grow, in squares of TURF tiles; the edges of the land wander by up to two tiles.
      const cols = Math.ceil(W / TURF), rows = Math.ceil(H / TURF); this.grown = new Uint8Array(cols * rows); this.columns = cols;
      for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
        const k = (y * W + x) * 4;
        if (this.biome[k + 1] || this.biome[k + 2] || this.biome[k + 3] || (d.seen && !d.seen[y * W + x])) continue;
        for (const i of [Math.max(0, x - 2), Math.min(W - 1, x + 2)]) for (const j of [Math.max(0, y - 2), Math.min(H - 1, y + 2)]) this.grown[Math.floor(j / TURF) * cols + Math.floor(i / TURF)] = 1;
      }
      const raised = blur(blur(lift, W, H, 2), W, H, 2), sunk = blur(pit, W, H, 1);
      for (let y = 0; y <= H; y++) for (let x = 0; x <= W; x++) {
        let r = 0, s = 0, n = 0, dry = 0;
        for (const [i, j] of [[x - 1, y - 1], [x, y - 1], [x - 1, y], [x, y]]) {
          if (i < 0 || j < 0 || i >= W || j >= H) continue;
          const k = j * W + i; r += raised[k]; s += sunk[k]; dry += this.biome[k * 4 + 1] / 255; n++;
        }
        const hills = smoothNoise(x / 25, y / 25, 90) * 4.4 + smoothNoise(x / 11, y / 11, 91) * 1.1 + smoothNoise(x / 5, y / 5, 92) * .2;
        const ripple = dry / n * .15 * Math.sin((x * .8 + y * 1.5 + smoothNoise(x / 6, y / 6, 93) * 6) * .62);
        this.heights[y * (W + 1) + x] = hills + r / n + ripple - .42 * s / n;
      }
      this.middle = this.heights.reduce((sum, h) => sum + h, 0) / this.heights.length;
    }
    /* Whether grass can grow anywhere between two corners. */
    turf(x0, y0, x1, y1) {
      const cell = (v, size) => Math.floor(Math.max(0, Math.min(size - 1, v)) / TURF);
      if (x1 <= 0 || y1 <= 0 || x0 >= this.width || y0 >= this.height) return false;
      for (let j = cell(y0, this.height); j <= cell(y1, this.height); j++) for (let i = cell(x0, this.width); i <= cell(x1, this.width); i++) if (this.grown[j * this.columns + i]) return true;
      return false;
    }
    shadeBlocks(d) {
      const W = this.width, H = this.height, weight = [0, .42, .62, .22];
      const dark = new Float32Array(W * H);
      for (let i = 0; i < W * H; i++) {
        const b = d.blocks ? d.blocks[i] : 0;
        if (!b || (d.seen && !d.seen[i])) continue;
        const x = i % W, y = (i - x) / W;
        for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
          if (x + dx < 0 || y + dy < 0 || x + dx >= W || y + dy >= H) continue;
          dark[i + dy * W + dx] += weight[b] * (dx && dy ? .2 : dx || dy ? .38 : 1);
        }
      }
      for (let i = 0; i < W * H; i++) this.shade[i] = 255 * (1 - Math.min(.72, dark[i]));
    }
    paintLayers(d) {
      const scale = d.foodScale || 1, out = this.layers;
      for (let i = 0, k = 0; i < this.width * this.height; i++, k += 4) {
        const seen = d.seen ? d.seen[i] : 1, m = seen && d.materials ? d.materials[i] : 0, food = seen ? Math.min(1, d.food[i] / scale / 15) : 0;
        out[k] = m === 0 && food > 0 ? 70 + 185 * food : 0; out[k + 1] = m === BERRY ? 255 : 0; out[k + 2] = m === THORN ? 255 : 0;
        out[k + 3] = seen === 1 ? 255 : seen ? 128 : 0;
      }
    }
    /* Whoever stands on a tile treads it down; it recovers with time, snow slowly. */
    tread(d, now) {
      const {worn, trail, biome} = this, gap = Math.max(0, now - this.trodAt), soft = Math.exp(-gap / TRACKS_LAST), snow = Math.exp(-gap / SNOW_TRACKS_LAST);
      this.trodAt = now;
      for (let i = 0; i < worn.length; i++) {
        if ((d.owners && d.owners[i] > 0 || d.fauna && d.fauna[i]) && (!d.seen || d.seen[i] === 1)) worn[i] = Math.min(1, worn[i] + .8);
        else if (worn[i]) worn[i] = worn[i] < .02 ? 0 : worn[i] * (biome[i * 4 + 2] ? snow : soft);
        trail[i] = 255 * worn[i];
      }
    }
    heightAt(x, y) {
      const W = this.width, H = this.height, px = Math.max(0, Math.min(W - .001, x)), py = Math.max(0, Math.min(H - .001, y));
      const i = Math.floor(px), j = Math.floor(py), u = px - i, v = py - j, h = this.heights, k = j * (W + 1) + i;
      return (h[k] * (1 - u) + h[k + 1] * u) * (1 - v) + (h[k + W + 1] * (1 - u) + h[k + W + 2] * u) * v;
    }
  }

  /* A growing list of instances, grouped by chunk. */
  class Batch {
    constructor(chunks) {
      this.data = new Float32Array(PROP_FLOATS * 64); this.starts = new Uint32Array(chunks + 1); this.count = 0; this.version = 0;
      this.before = {data: new Float32Array(PROP_FLOATS * 64), starts: new Uint32Array(chunks + 1)};
    }
    /* Start over; the last content stays at hand for chunks that did not change. */
    reset() {
      const {data, starts} = this.before;
      this.before.data = this.data; this.before.starts = this.starts;
      this.data = data; this.starts = starts; this.count = 0; this.version++;
    }
    keep(chunk) {
      const {data, starts} = this.before, from = starts[chunk] * PROP_FLOATS, to = starts[chunk + 1] * PROP_FLOATS, at = this.count * PROP_FLOATS;
      if (to === from) return;
      if (at + to - from > this.data.length) { const more = new Float32Array(Math.max(this.data.length * 2, at + to - from)); more.set(this.data); this.data = more; }
      this.data.set(data.subarray(from, to), at); this.count += starts[chunk + 1] - starts[chunk];
    }
    /* Thousands of these per tick, so: plain numbers, no arrays. slide is null for a thing at rest. */
    push(x, y, yaw, wide, tall, sway, fresh, snow, color, glow, slide, start, size) {
      let k = this.count++ * PROP_FLOATS;
      if (k + PROP_FLOATS > this.data.length) { const more = new Float32Array(this.data.length * 2); more.set(this.data); this.data = more; }
      const a = this.data;
      a[k++] = x; a[k++] = y; a[k++] = yaw; a[k++] = wide; a[k++] = tall; a[k++] = sway; a[k++] = fresh; a[k++] = snow;
      a[k++] = color[0]; a[k++] = color[1]; a[k++] = color[2]; a[k++] = glow;
      a[k++] = slide ? slide.dx : 0; a[k++] = slide ? slide.dy : 0; a[k++] = slide ? slide.start : start; a[k] = slide ? slide.size : size;
    }
  }

  const LEAF = {1: [[122, 152, 74], [106, 144, 72], [142, 156, 78]], 2: [[82, 126, 72], [96, 136, 72], [72, 114, 74]], 3: [[128, 148, 80]], 4: [[92, 124, 104], [82, 112, 98]]};
  const AUTUMN = [[202, 142, 70], [184, 102, 64], [208, 172, 86]], ROCK = {1: [152, 152, 156], 2: [134, 142, 136], 3: [186, 148, 112], 4: [148, 156, 172]};
  const GRASS = {1: [118, 152, 66], 2: [80, 126, 62], 3: [164, 146, 84], 4: [112, 140, 114]}, SANDY = [228, 200, 142], PURPLE = [164, 104, 204], RED = [226, 62, 104];
  /* A palette colour made lighter or darker, in steps of 5 %, ready for the shaders. */
  const tones = new Map();
  function tone(c, k) {
    let steps = tones.get(c);
    if (!steps) tones.set(c, steps = []);
    const step = Math.round(k * 20);
    return steps[step] || (steps[step] = linear(c.map(v => Math.min(255, v * step / 20))));
  }
  const TUFTS = (B, r) => r < 1 / 3 ? B.tuft0 : r < 2 / 3 ? B.tuft1 : B.tuft2;
  const pick = (list, r) => list[Math.min(list.length - 1, Math.floor(r * list.length))];

  const HARD = ['rock0', 'rock1', 'rock2', 'dune0', 'dune1', 'thorns0'], LEAFY = ['conifer0', 'conifer1', 'conifer2', 'broadleaf0', 'broadleaf1', 'broadleaf2', 'palm0', 'bush0'], SOLID = [...HARD, ...LEAFY];
  const PLANTS = ['tuft0', 'tuft1', 'tuft2', 'tuft3', 'berries0'];
  /* What is rebuilt together: trees and rocks rarely change, plants (and bushes, which cells hide) every tick. */
  const STILL = SOLID.filter(name => name !== 'bush0'), LIVELY = ['bush0', ...PLANTS];

  class Props {
    constructor(width, height) {
      this.width = width; this.height = height;
      this.columns = Math.ceil(width / CHUNK); this.rows = Math.ceil(height / CHUNK);
      this.batches = {};
      for (const name of [...SOLID, ...PLANTS]) this.batches[name] = new Batch(this.columns * this.rows);
      this.look = new Uint32Array(width * height);      // a block keeps its look when it is pushed
      for (let i = 0; i < this.look.length; i++) this.look[i] = i + 1;
      this.slides = new Map(); this.last = null; this.broken = []; this.pushed = [];
    }
    /* Rebuild what changed. Returns {solid, plants}; this.broken and this.pushed list what happened to blocks. */
    update(d, now, animate) {
      const last = this.last, blocksChanged = !last || !same(last.blocks, d.blocks);
      this.broken = []; this.pushed = [];
      if (blocksChanged) this.trackBlocks(last && last.blocks, d, now, animate);
      const dirty = this.changedChunks(last, d), solid = dirty.some(v => v & 1), plants = dirty.some(v => v);
      if (solid) this.fill(STILL, d, v => v & 1, dirty, (x, y, i) => this.placeSolid(d, x, y, i));
      if (plants) this.fill(LIVELY, d, v => v, dirty, (x, y, i) => this.placePlants(d, last, x, y, i, now, animate));
      this.last = {blocks: d.blocks, owners: d.owners, materials: d.materials, biomes: d.biomes, seen: d.seen, food: d.food};
      return {solid, plants};
    }
    /* Per chunk: 1 when its blocks or its ground changed, 2 when its plants or cells did. */
    changedChunks(last, d) {
      const W = this.width, out = new Uint8Array(this.columns * this.rows);
      if (!last || ['blocks', 'materials', 'biomes', 'seen'].some(name => !last[name] !== !d[name])) return out.fill(3);
      const mark = (a, b, what) => {
        if (a === b || !a) return;
        for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) { const x = i % W; out[Math.floor((i - x) / W / CHUNK) * this.columns + Math.floor(x / CHUNK)] |= what; }
      };
      mark(last.owners, d.owners, 2); mark(last.food, d.food, 2);
      for (const name of ['blocks', 'materials', 'biomes', 'seen']) mark(last[name], d[name], 3);
      return out;
    }
    fill(names, d, wanted, dirty, place) {
      const W = this.width, H = this.height;
      for (const name of names) this.batches[name].reset();
      for (let c = 0, cy = 0; cy < this.rows; cy++) for (let cx = 0; cx < this.columns; cx++, c++) {
        for (const name of names) this.batches[name].starts[c] = this.batches[name].count;
        if (!wanted(dirty[c])) { for (const name of names) this.batches[name].keep(c); continue; }
        for (let y = cy * CHUNK; y < Math.min(H, (cy + 1) * CHUNK); y++) for (let x = cx * CHUNK; x < Math.min(W, (cx + 1) * CHUNK); x++) {
          const i = y * W + x;
          if (!d.seen || d.seen[i]) place(x, y, i);
        }
      }
      for (const name of names) this.batches[name].starts[this.columns * this.rows] = this.batches[name].count;
    }
    /* A block that vanished next to one of its kind that appeared was pushed there. */
    trackBlocks(before, d, now, animate) {
      if (!before || !d.blocks) return;
      const W = this.width, H = this.height, gone = new Map(), visible = i => !d.seen || d.seen[i] === 1;
      for (let i = 0; i < before.length; i++) if (before[i] && before[i] !== d.blocks[i]) gone.set(i, before[i]);
      for (const [i, slide] of this.slides) if (now - slide.start > 2 || d.blocks[i] !== slide.kind) this.slides.delete(i);
      const looks = [];
      for (let i = 0; i < d.blocks.length; i++) {
        const kind = d.blocks[i];
        if (!kind || kind === before[i]) continue;
        const x = i % W, y = (i - x) / W;
        let from = -1;
        for (const [dx, dy] of [[0, 1], [0, -1], [1, 0], [-1, 0], [1, 1], [1, -1], [-1, 1], [-1, -1]]) {
          const px = x + dx, py = y + dy, j = py * W + px;
          if (px >= 0 && py >= 0 && px < W && py < H && gone.get(j) === kind) { from = j; break; }
        }
        if (from >= 0) {
          gone.delete(from); looks.push([i, this.look[from]]);
          if (animate) { this.slides.set(i, {dx: from % W - x, dy: Math.floor(from / W) - y, start: now, size: 1, kind}); if (visible(i)) this.pushed.push([x, y, kind]); }
        } else if (animate) this.slides.set(i, {dx: 0, dy: 0, start: now, size: 0, kind});
      }
      for (const [i, look] of looks) this.look[i] = look;
      if (animate) for (const [i, kind] of gone) if (visible(i)) this.broken.push([i % W, Math.floor(i / W), kind]);
    }
    placeSolid(d, x, y, i) {
      const block = d.blocks ? d.blocks[i] : 0, thorn = !block && d.materials && d.materials[i] === THORN;
      if (!block && !thorn) return;
      const B = this.batches, biome = d.biomes ? d.biomes[i] || 1 : 1, fresh = d.seen && d.seen[i] === 2 ? 0 : 1, look = this.look[i], r = k => hash(look, 7, k);
      const slide = this.slides.get(i) || null, cx = x + .5, cy = y + .5, yaw = r(1) * 6.283, light = .88 + .24 * r(2);
      if (thorn) B.thorns0.push(cx, cy, hash(x, y, 1) * 6.283, 1, .85 + .4 * hash(x, y, 2), 0, fresh, 0, tone(PURPLE, 1), .22, null, LONG_AGO, 1);
      else if (block === STONE) B['rock' + Math.floor(r(7) * 3)].push(cx, cy, yaw, 1, .82 + .42 * r(3), 0, fresh, biome === TUNDRA ? 1 : 0, tone(ROCK[biome] || ROCK[1], light), 0, slide, LONG_AGO, 1);
      else if (block === SAND) B['dune' + Math.floor(r(7) * 2)].push(cx, cy, .8 + .65 * r(1), .94 + .16 * r(4), .85 + .3 * r(3), 0, fresh, 0, tone(SANDY, .94 + .1 * r(2)), 0, slide, LONG_AGO, 1);
      else if (block === WOOD) {
        const cold = biome === TUNDRA, tall = .86 + .3 * r(3), ox = (r(4) - .5) * .22, oy = (r(5) - .5) * .22;
        const needles = cold || (biome === FOREST ? r(6) < .74 : r(6) < .12), birch = r(7) < .16;
        if (biome === DESERT) B.palm0.push(cx, cy, yaw, 1, tall, .035, fresh, 0, tone(LEAF[3][0], light), 0, slide, LONG_AGO, 1);
        else if (needles) B['conifer' + Math.floor(r(7) * 3)].push(cx + ox, cy + oy, yaw, .94 + .16 * r(8), tall, .018, fresh, cold ? 1 : 0, tone(pick(LEAF[cold ? 4 : 2], r(9)), light), 0, slide, LONG_AGO, 1);
        else B['broadleaf' + (birch ? 2 : Math.floor(r(8) * 2))].push(cx + ox, cy + oy, yaw, .96 + .18 * r(8), tall, .022, fresh, 0,
          tone(birch ? pick(AUTUMN, r(9)) : pick(LEAF[biome === FOREST ? 2 : 1], r(9)), light * (biome === FOREST ? 1.15 : 1)), 0, slide, LONG_AGO, 1);
      }
    }
    placePlants(d, last, x, y, i, now, animate) {
      const material = d.materials ? d.materials[i] : 0, food = d.food[i], berry = material === BERRY;
      if ((!berry && !(food > 0)) || material >= LAVA || (d.blocks && d.blocks[i]) || d.owners[i]) return;
      const B = this.batches, fresh = d.seen && d.seen[i] === 2 ? 0 : 1, yaw = hash(x, y, 1) * 6.283, wide = .95 + .25 * hash(x, y, 2);
      // Bushes stand a little off the middle of their tile, or a thicket would look like an orchard.
      const bx = x + .5 + (hash(x, y, 4) - .5) * .42, by = y + .5 + (hash(x, y, 5) - .5) * .42, girth = .8 + .55 * hash(x, y, 2), tall = .75 + .55 * hash(x, y, 6);
      if (berry) B.bush0.push(bx, by, yaw, girth, tall, .05, fresh, 0, tone(LEAF[2][Math.floor(hash(x, y, 7) * 3)], .92 + .36 * hash(x, y, 3)), 0, null, LONG_AGO, 1);
      if (!(food > 0)) return;
      // A plant grows from the size it had; one that a cell stood on grows from nothing.
      const full = 15 * (d.foodScale || 1), amount = Math.min(1, food / full), size = 1.05 + .7 * amount;
      const known = animate && last && last.food && (!last.seen || last.seen[i]), old = !known ? food : last.owners[i] ? 0 : last.food[i];
      const from = old > 0 ? (1.05 + .7 * Math.min(1, old / full)) / size : 0, start = Math.abs(from - 1) > .01 ? now : LONG_AGO;
      if (berry) { B.berries0.push(bx, by, yaw, girth, tall, .05, fresh, 0, tone(RED, .85 + .3 * amount), .12, null, start, Math.min(1, from)); return; }
      const biome = d.biomes ? d.biomes[i] || 1 : 1, clumps = 1 + (amount > .3 ? 1 : 0) + (amount > .65 ? 1 : 0), turn = hash(x, y, 60) * 6.283, r = clumps === 1 ? .12 : .23;
      const bloom = amount > .5 && biome <= FOREST && hash(x, y, 64) < .3, green = GRASS[biome] || GRASS[1];
      for (let k = 0; k < clumps; k++) {
        const batch = bloom && k === 0 ? B.tuft3 : TUFTS(B, hash(x, y, 61 + k));
        batch.push(x + .5 + Math.cos(turn + k * 2.2) * r, y + .5 + Math.sin(turn + k * 2.2) * r, hash(x, y, 70 + k) * 6.283, size, size * (.85 + .3 * hash(x, y, 80 + k)),
          .28, fresh, 0, tone(green, .86 + .28 * hash(x, y, 90 + k)), 0, null, start, from);
      }
    }
  }
  Object.assign(V.GL, {CHUNK, PROP_FLOATS, HARD, LEAFY, PLANTS, LONG_AGO, Terrain, Props, hash});
})(typeof window === 'undefined' ? globalThis : window);

/* Procedural models for the WebGL world. Load after world_view.js.
 *
 * Every model is generated here from a few shapes (blobs, tubes, blades), so
 * the game ships no model files. A mesh is a Float32Array of triangles with
 * STRIDE numbers per vertex:
 *   position xyz, normal xyz, colour rgb (linear light), tint, occlusion, part
 * tint: how much of the instance colour is used instead of the vertex colour.
 * occlusion: 1 = open, 0 = fully shaded. part: which limb of an animal moves.
 * x is world x, y is up, z is world y; one unit is one tile, and the origin is
 * the middle of the tile on the ground. Pure data: runs without a browser.
 */
(function (root) {
  'use strict';
  const V = root.CellWorldView;
  if (!V) return;
  const STRIDE = 12;
  const PART = {body: 0, head: 1, frontLeft: 2, frontRight: 3, backLeft: 4, backRight: 5, tail: 6, ears: 7};

  const linear = c => c.map(v => Math.pow(v / 255, 2.2));
  const add = (a, b) => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
  const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
  const times = (a, k) => [a[0] * k, a[1] * k, a[2] * k];
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const unit = a => { const l = Math.hypot(a[0], a[1], a[2]) || 1; return [a[0] / l, a[1] / l, a[2] / l]; };
  /* A small repeatable random generator, so every page builds the same models. */
  function random(seed) {
    let s = seed >>> 0;
    return () => {
      s = (s + 0x6D2B79F5) >>> 0;
      let t = Math.imul(s ^ (s >>> 15), 1 | s);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  const spheres = [];
  /* Triangles of a unit icosphere; detail 0, 1, 2 have 20, 80, 320 faces. */
  function sphere(detail) {
    if (spheres[detail]) return spheres[detail];
    let faces;
    if (detail === 0) {
      const p = (1 + Math.sqrt(5)) / 2;
      const c = [[-1, p, 0], [1, p, 0], [-1, -p, 0], [1, -p, 0], [0, -1, p], [0, 1, p], [0, -1, -p], [0, 1, -p],
                 [p, 0, -1], [p, 0, 1], [-p, 0, -1], [-p, 0, 1]].map(unit);
      faces = [[0, 11, 5], [0, 5, 1], [0, 1, 7], [0, 7, 10], [0, 10, 11], [1, 5, 9], [5, 11, 4], [11, 10, 2], [10, 7, 6], [7, 1, 8],
               [3, 9, 4], [3, 4, 2], [3, 2, 6], [3, 6, 8], [3, 8, 9], [4, 9, 5], [2, 4, 11], [6, 2, 10], [8, 6, 7], [9, 8, 1]]
        .map(f => f.map(i => c[i]));
    } else {
      faces = [];
      for (const [a, b, c] of sphere(detail - 1)) {
        const ab = unit(add(a, b)), bc = unit(add(b, c)), ca = unit(add(c, a));
        faces.push([a, ab, ca], [ab, b, bc], [ca, bc, c], [ab, bc, ca]);
      }
    }
    spheres[detail] = faces;
    return faces;
  }

  class Mesh {
    constructor() { this.data = []; }
    vertex(p, n, color, o) {
      const ao = typeof o.ao === 'function' ? o.ao(p) : o.ao === undefined ? 1 : o.ao;
      this.data.push(p[0], p[1], p[2], n[0], n[1], n[2], color[0], color[1], color[2], o.tint || 0, ao, o.part || 0);
    }
    /* One counter-clockwise triangle; flat-shaded unless normals are given. */
    triangle(a, b, c, color, o = {}, normals) {
      const flat = unit(cross(sub(b, a), sub(c, a)));
      const paint = p => (typeof color === 'function' ? color(p, flat) : color);
      this.vertex(a, normals ? normals[0] : flat, paint(a), o);
      this.vertex(b, normals ? normals[1] : flat, paint(b), o);
      this.vertex(c, normals ? normals[2] : flat, paint(c), o);
    }
    quad(a, b, c, d, color, o, normals) {
      this.triangle(a, b, c, color, o, normals && [normals[0], normals[1], normals[2]]);
      this.triangle(a, c, d, color, o, normals && [normals[0], normals[2], normals[3]]);
    }
    /* An ellipsoid; o.rough pushes its corners in and out, o.smooth rounds the
       shading, o.floor flattens everything below that height, o.lean = [pitch]
       turns it around the sideways axis. */
    blob(center, radii, color, o = {}) {
      const next = random(o.seed || 1), moved = new Map(), rough = o.rough || 0;
      const key = p => p.map(v => Math.round(v * 1e4)).join();
      const place = p => {
        const k = key(p);
        if (!moved.has(k)) {
          const r = 1 + rough * (next() * 2 - 1);
          let q = [p[0] * radii[0] * r, p[1] * radii[1] * r, p[2] * radii[2] * r];
          if (o.lean) { const s = Math.sin(o.lean), t = Math.cos(o.lean); q = [q[0] * t - q[1] * s, q[0] * s + q[1] * t, q[2]]; }
          q = add(q, center);
          if (o.floor !== undefined && q[1] < o.floor) q[1] = o.floor;
          moved.set(k, q);
        }
        return moved.get(k);
      };
      for (const f of sphere(o.detail === undefined ? 1 : o.detail)) {
        const smooth = o.smooth && f.map(p => unit([p[0] / radii[0], p[1] / radii[1], p[2] / radii[2]]));
        this.triangle(place(f[0]), place(f[1]), place(f[2]), color, o, smooth || undefined);
      }
      return this;
    }
    /* A tube through rings [x, y, z, radius]; a last radius of 0 closes it in a
       point. o.star makes every other corner that much shorter. */
    tube(rings, sides, color, o = {}) {
      const corner = (ring, k) => {
        const a = (k + (o.twist || 0)) / sides * Math.PI * 2, r = ring[3] * (o.star && k % 2 ? o.star : 1);
        return [ring[0] + Math.cos(a) * r, ring[1], ring[2] + Math.sin(a) * r];
      };
      for (let i = 0; i + 1 < rings.length; i++) {
        for (let k = 0; k < sides; k++) {
          const a = corner(rings[i], k), b = corner(rings[i], (k + 1) % sides);
          const c = corner(rings[i + 1], (k + 1) % sides), d = corner(rings[i + 1], k);
          if (rings[i + 1][3] === 0) this.triangle(a, d, b, color, o);
          else if (rings[i][3] === 0) this.triangle(a, d, c, color, o);
          else { this.triangle(a, d, b, color, o); this.triangle(b, d, c, color, o); }
        }
      }
      return this;
    }
    build() { return {vertices: new Float32Array(this.data), count: this.data.length / STRIDE}; }
  }

  const BARK = linear([112, 82, 62]), BIRCH = linear([205, 198, 186]);
  /* Leaves use the instance colour; this shades them from deep to light with height. */
  const foliage = (low, high) => p => {
    const t = Math.max(0, Math.min(1, (p[1] - low) / (high - low))), k = .62 + .5 * t;
    return [k, k, k * (1 - .12 * t)];
  };

  /* A spruce: star-shaped skirts of needles on a short trunk. */
  function conifer(seed) {
    const m = new Mesh(), next = random(seed), top = 1.75 + next() * .35, tiers = 4;
    m.tube([[0, -.1, 0, .085], [0, .5, 0, .06]], 6, BARK, {ao: .7});
    for (let i = 0; i < tiers; i++) {
      const t = i / tiers, low = .28 + t * (top - .55), r = .47 * (1 - t * .74), high = i === tiers - 1 ? top : low + .62 - t * .12;
      const twist = next() * 3, sx = (next() - .5) * .05, sz = (next() - .5) * .05, paint = foliage(.2, top);
      const ao = p => .55 + .45 * Math.min(1, Math.hypot(p[0], p[2]) / r) * (.75 + .25 * t);
      m.tube([[sx, low, sz, r], [sx, high, sz, 0]], 10, paint, {star: .72, twist, tint: 1, ao});
      m.tube([[sx, low + .1, sz, 0], [sx, low, sz, r]], 10, p => times(paint(p), .5), {star: .72, twist, tint: 1, ao: .45});
    }
    return m.build();
  }
  /* A leafy tree: a few rounded crowns above a trunk. */
  function broadleaf(seed, bark = BARK, detail = 1) {
    const m = new Mesh(), next = random(seed), paint = foliage(.4, 1.5);
    m.tube([[0, -.1, 0, .1], [.02, .35, 0, .07], [0, .8, 0, .05]], 6, bark, {ao: .75});
    const crowns = [[0, 1.0, 0, .44], [.25, .8, .14, .29], [-.25, .84, -.1, .31], [-.04, .76, .28, .27], [.08, .82, -.28, .26], [.05, 1.3, -.04, .29]];
    crowns.forEach(([x, y, z, r], i) => m.blob([x + (next() - .5) * .07, y, z + (next() - .5) * .07], [r, r * .86, r], paint,
      {rough: .12, seed: seed * 17 + i, detail, tint: 1, ao: p => .5 + .5 * Math.min(1, Math.max(0, (p[1] - .5) / .65))}));
    return m.build();
  }
  /* A palm: a bent trunk with drooping fronds. */
  function palm() {
    const m = new Mesh(), rings = [];
    for (let i = 0; i <= 6; i++) { const t = i / 6; rings.push([.26 * t * t, t * 1.35 - .08, 0, .085 - .035 * t]); }
    m.tube(rings, 6, (p) => times(linear([150, 116, 80]), .8 + .3 * ((p[1] * 7) % 1)), {ao: .9});
    const top = [.26, 1.27, 0];
    for (let k = 0; k < 8; k++) {
      const a = k / 8 * Math.PI * 2 + .2, out = [Math.cos(a), 0, Math.sin(a)], side = [-out[2], 0, out[0]];
      const at = (t, w, drop) => add(add(top, times(out, t * .62)), add(times(side, w), [0, .2 * t - .62 * t * t + drop, 0]));
      const width = [.02, .085, .07, 0];
      for (let i = 0; i < 3; i++) {
        const t0 = i / 3, t1 = (i + 1) / 3;
        for (const s of [1, -1]) {
          const a0 = at(t0, 0, 0), a1 = at(t1, 0, 0), b0 = at(t0, s * width[i], -.03), b1 = at(t1, s * width[i + 1], -.03);
          const leaf = () => [.9, .95, .7];
          if (s > 0) { m.quad(a0, a1, b1, b0, leaf, {tint: 1}); m.quad(b0, b1, a1, a0, leaf, {tint: 1, ao: .6}); }
          else { m.quad(a0, b0, b1, a1, leaf, {tint: 1}); m.quad(a1, b1, b0, a0, leaf, {tint: 1, ao: .6}); }
        }
      }
    }
    m.blob([.24, 1.2, .06], [.05, .05, .05], linear([122, 84, 52]), {detail: 0}).blob([.3, 1.19, -.05], [.05, .05, .05], linear([122, 84, 52]), {detail: 0});
    return m.build();
  }
  /* A boulder that fills its tile; neighbours overlap into walls and cliffs. */
  function rock(seed, detail = 1) {
    const m = new Mesh(), next = random(seed), grey = () => [1, 1, 1];
    const ao = p => .45 + .55 * Math.min(1, Math.max(0, (p[1] + .05) / .6));
    m.blob([(next() - .5) * .08, .3, (next() - .5) * .08], [.56, .62 + next() * .16, .56], grey, {rough: .17, seed: seed * 7, detail, tint: 1, floor: -.12, ao});
    m.blob([.3 - next() * .6, .12, .34 - next() * .1], [.24, .26, .22], grey, {rough: .2, seed: seed * 11, detail, tint: 1, floor: -.1, ao});
    m.blob([.32, .1, -.28 + next() * .1], [.2, .2, .24], grey, {rough: .22, seed: seed * 13, detail: 0, tint: 1, floor: -.1, ao});
    return m.build();
  }
  /* A sand mound with a crest; neighbours run together as dunes. Its foot goes on
     below the ground, so that no edge shows on a slope. */
  function dune(seed, N = 12) {
    const m = new Mesh(), next = random(seed), R = .74, bend = next() * 1.5;
    const height = (x, z) => {
      const r = Math.hypot(x, z) / R, foot = -.05 - .55 * Math.max(0, r - .86);
      if (r >= 1) return foot;
      const crest = Math.cos(Math.atan2(z, x) - bend) * r;
      return foot + .6 * Math.pow(1 - r * r, 1.5) * (1 + .28 * crest);
    };
    const at = (i, j) => { const x = (i / N * 2 - 1) * R * 1.24, z = (j / N * 2 - 1) * R * 1.24; return [x, height(x, z), z]; };
    const normal = p => { const e = .03; return unit([height(p[0] - e, p[2]) - height(p[0] + e, p[2]), 2 * e, height(p[0], p[2] - e) - height(p[0], p[2] + e)]); };
    for (let i = 0; i < N; i++) for (let j = 0; j < N; j++) {
      const a = at(i, j), b = at(i, j + 1), c = at(i + 1, j + 1), d = at(i + 1, j);
      if (Math.max(a[1], b[1], c[1], d[1]) <= -.2) continue;
      m.quad(a, b, c, d, [1, 1, 1], {tint: 1, ao: p => .7 + .3 * Math.min(1, Math.max(0, p[1] / .3))}, [a, b, c, d].map(normal));
    }
    return m.build();
  }
  function bush(detail = 1) {
    const m = new Mesh(), paint = foliage(-.05, .5), ao = p => .45 + .55 * Math.min(1, Math.max(0, p[1] / .4));
    [[0, .2, 0, .24], [.2, .14, .08, .17], [-.17, .15, .1, .18], [.02, .13, -.2, .17]].forEach(([x, y, z, r], i) =>
      m.blob([x, y, z], [r, r * .9, r], paint, {rough: .14, seed: 40 + i, detail, tint: 1, ao, floor: -.05}));
    return m.build();
  }
  /* The fruit on a bush, scaled with the food that is left. */
  function berries(detail = 1) {
    const m = new Mesh(), next = random(77);
    for (let k = 0; k < 8; k++) {
      const a = k / 8 * Math.PI * 2 + next(), r = .13 + next() * .16, y = .4 - r * .75 + next() * .05;
      m.blob([Math.cos(a) * r, y, Math.sin(a) * r], [.052, .052, .052], [1, 1, 1], {detail, smooth: true, tint: 1});
    }
    return m.build();
  }
  /* A cluster of crystal spikes. */
  function thorns() {
    const m = new Mesh(), next = random(5);
    for (let k = 0; k < 8; k++) {
      const a = k * 2.399, r = k ? .1 + .28 * Math.sqrt(k / 8) : 0, x = Math.cos(a) * r, z = Math.sin(a) * r;
      const h = (k ? .22 + next() * .26 : .62), w = .05 + h * .1, lean = r * .55;
      const tip = [x + Math.cos(a) * lean, h, z + Math.sin(a) * lean, 0], waist = [x + Math.cos(a) * lean * .3, h * .3, z + Math.sin(a) * lean * .3, w];
      m.tube([[x, -.08, z, w * .7], waist, tip], 5, p => times([1, 1, 1], .55 + .9 * Math.max(0, p[1]) / .6), {tint: 1, twist: next() * 5, ao: p => .5 + .5 * Math.min(1, Math.max(0, p[1] / .25))});
    }
    return m.build();
  }
  /* A clump of grass; blades bend outwards and are lit like the ground. */
  function tuft(seed, blades, flower) {
    const m = new Mesh(), next = random(seed);
    for (let k = 0; k < blades; k++) {
      const a = k / blades * Math.PI * 2 + next() * .8, r = .03 + next() * .1, h = .2 + next() * .17, bend = .06 + next() * .13, w = .022 + next() * .012;
      const out = [Math.cos(a), 0, Math.sin(a)], side = [-out[2] * w, 0, out[0] * w];
      const base = times(out, r), mid = add(add(base, times(out, bend * .35)), [0, h * .6, 0]), tip = add(add(base, times(out, bend)), [0, h, 0]);
      const n = unit([out[0] * .35, 1, out[2] * .35]), normals = [n, n, n, n], paint = p => times([1, 1, .92], .55 + .75 * p[1] / .36);
      const o = {tint: 1, ao: p => .55 + .45 * Math.min(1, p[1] / .15)};
      m.quad(sub(base, side), add(base, side), add(mid, times(side, .75)), sub(mid, times(side, .75)), paint, o, normals);
      m.triangle(sub(mid, times(side, .75)), add(mid, times(side, .75)), tip, paint, o, [n, n, n]);
    }
    if (flower) {
      for (const [x, z, h] of [[.04, .02, .36], [-.09, .06, .29], [.05, -.1, .31]]) {
        m.tube([[x, 0, z, .009], [x, h, z, .007]], 3, linear([90, 140, 70]));
        m.blob([x, h, z], [.036, .024, .036], flower, {detail: 0}).blob([x, h + .016, z], [.015, .015, .015], linear([250, 205, 90]), {detail: 0});
      }
    }
    return m.build();
  }
  /* The grid a cell is made of: a cube whose rounding and links are shaped in
     the vertex shader (gl_shaders.js), so joined cells become one body. */
  function cell(n) {
    const m = new Mesh(), axes = [[0, 1, 2], [1, 2, 0], [2, 0, 1]];
    for (const [a, b, c] of axes) for (const s of [1, -1]) for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) {
      const at = (u, v) => { const p = [0, 0, 0]; p[a] = s; p[b] = Math.tan((u / n * 2 - 1) * .785398) * s; p[c] = Math.tan((v / n * 2 - 1) * .785398); return p; };
      m.quad(at(i, j), at(i + 1, j), at(i + 1, j + 1), at(i, j + 1), [1, 1, 1], {tint: 1});
    }
    return m.build();
  }
  /* Four horns that mark an armoured cell; the shell itself is a shader effect. */
  function horns() {
    const m = new Mesh();
    for (const [sx, sz] of [[1, 1], [1, -1], [-1, 1], [-1, -1]])
      m.tube([[sx * .23, -.05, sz * .23, .085], [sx * .27, .07, sz * .27, .06], [sx * .36, .22, sz * .36, 0]], 6, [1, 1, 1], {tint: .35});
    return m.build();
  }
  /* A pair of eyes at the front (+x) of the cell that leads its body. */
  function eyes() {
    const m = new Mesh(), ink = linear([22, 22, 30]);
    for (const s of [1, -1]) {
      m.blob([0, 0, s * .15], [.05, .088, .062], ink, {detail: 2, smooth: true});
      m.blob([.04, .035, s * .15 - .018], [.018, .024, .02], [3, 3, 3], {detail: 1, smooth: true});
    }
    return m.build();
  }

  /* Animals face +x. pivots: the point each part turns around. */
  function animal(kind) {
    const m = new Mesh(), P = PART;
    const coat = {1: linear([222, 206, 180]), 2: linear([184, 124, 78]), 3: linear([134, 133, 138])}[kind];
    const pale = {1: linear([246, 238, 226]), 2: linear([236, 212, 180]), 3: linear([216, 212, 206])}[kind];
    const dark = {1: linear([120, 96, 84]), 2: linear([86, 58, 42]), 3: linear([70, 70, 80])}[kind], ink = linear([24, 22, 26]);
    const fur = (p, n) => (n[1] < -.35 ? pale : coat);
    const leg = (x, z, top, r, part, foot) => m.tube([[x, top, z, r * 1.5], [x + .01, top * .45, z, r * .85], [x + .02, 0, z, r * .8]].reverse(), 5,
      p => (p[1] < top * .3 ? foot : coat), {part, ao: .85});
    const pair = fn => { fn(1); fn(-1); };
    if (kind === 1) {
      m.blob([-.05, .17, 0], [.19, .145, .135], fur, {rough: .05, seed: 3, ao: p => .6 + .4 * Math.min(1, p[1] / .2)});
      m.blob([-.12, .19, 0], [.14, .15, .14], fur, {rough: .05, seed: 4});
      m.blob([.15, .27, 0], [.105, .092, .085], coat, {part: P.head}).blob([.235, .25, 0], [.035, .03, .035], pale, {part: P.head, detail: 0});
      m.blob([.268, .262, 0], [.012, .012, .014], linear([226, 140, 140]), {part: P.head, detail: 0});
      pair(s => {
        m.blob([.19, .295, s * .07], [.017, .02, .012], ink, {part: P.head, detail: 1, smooth: true});
        m.blob([.1, .45, s * .04], [.032, .135, .022], coat, {part: P.ears, lean: .22}).blob([.114, .45, s * .044], [.02, .1, .018], linear([232, 176, 168]), {part: P.ears, lean: .22, detail: 0});
        m.blob([.09, .045, s * .07], [.055, .04, .03], coat, {part: s > 0 ? P.frontRight : P.frontLeft, detail: 0});
        m.blob([-.12, .05, s * .1], [.09, .05, .035], coat, {part: s > 0 ? P.backRight : P.backLeft, detail: 0});
      });
      m.blob([-.265, .21, 0], [.055, .055, .055], pale, {part: P.tail, rough: .15, detail: 1});
      return {mesh: m.build(), pivots: [[0, 0, 0], [.1, .24, 0], [.09, .1, 0], [.09, .1, 0], [-.08, .12, 0], [-.08, .12, 0], [-.22, .2, 0], [.13, .34, 0]], hop: 1};
    }
    const deer = kind === 2, hip = deer ? .46 : .36, length = deer ? .27 : .28;
    const wolf = (p, n) => (n[1] < -.3 ? pale : n[1] > .62 ? dark : coat);       // a dark saddle, a pale belly
    m.blob([-.02, hip + .1, 0], [length, deer ? .14 : .13, .12], deer ? fur : wolf, {rough: .04, seed: 9, detail: 2, ao: p => .65 + .35 * Math.min(1, (p[1] - hip + .05) / .15)});
    m.blob([.14, hip + .12, 0], [.13, .15, .12], deer ? fur : wolf, {rough: .05, seed: 10});
    pair(s => {
      leg(.17, s * .075, hip + .06, deer ? .024 : .031, s > 0 ? P.frontRight : P.frontLeft, deer ? dark : pale);
      leg(-.2, s * .075, hip + .06, deer ? .027 : .034, s > 0 ? P.backRight : P.backLeft, deer ? dark : pale);
    });
    if (deer) {
      m.tube([[.2, hip + .1, 0, .07], [.27, hip + .28, 0, .05], [.29, hip + .36, 0, .045]], 6, coat, {part: P.head});
      m.blob([.33, hip + .4, 0], [.1, .062, .055], coat, {part: P.head, lean: -.25}).blob([.42, hip + .37, 0], [.03, .026, .03], ink, {part: P.head, detail: 0});
      pair(s => {
        m.blob([.34, hip + .425, s * .048], [.013, .017, .01], ink, {part: P.head, detail: 1, smooth: true});
        m.blob([.25, hip + .47, s * .085], [.03, .045, .016], coat, {part: P.ears, lean: .3, detail: 0});
        const a = [.28, hip + .45, s * .03], b = [.24, hip + .58, s * .1], c = [.27, hip + .7, s * .13], horn = linear([226, 206, 172]);
        m.tube([[...a, .015], [...b, .012], [...c, 0]], 4, horn, {part: P.head});
        m.tube([[...b, .011], [b[0] + .09, b[1] + .08, b[2] + s * .02, 0]], 4, horn, {part: P.head});
        for (const [x, y] of [[-.1, .19], [0, .21], [-.17, .15], [.06, .18]]) m.blob([x, hip + y - .02, s * .085], [.02, .016, .035], pale, {detail: 0});
      });
      m.blob([-.3, hip + .14, 0], [.03, .055, .03], pale, {part: P.tail, detail: 0});
      return {mesh: m.build(), pivots: [[0, 0, 0], [.2, hip + .12, 0], [.17, hip + .04, 0], [.17, hip + .04, 0], [-.2, hip + .04, 0], [-.2, hip + .04, 0], [-.28, hip + .17, 0], [.26, hip + .44, 0]], hop: 0};
    }
    // Haunches, a thick ruff around the neck, a wedge of a head and a bushy tail.
    pair(s => m.blob([-.2, hip + .07, s * .07], [.095, .13, .055], coat, {rough: .05, seed: 16}).blob([.16, hip + .08, s * .07], [.075, .12, .05], coat, {rough: .05, seed: 17}));
    m.blob([.19, hip + .18, 0], [.135, .155, .135], (p, n) => (n[0] > .45 && n[1] < .3 ? pale : wolf(p, n)), {rough: .16, seed: 12});
    m.blob([.33, hip + .25, 0], [.105, .088, .095], (p, n) => (n[1] > .5 ? dark : coat), {part: P.head, rough: .04});
    m.blob([.35, hip + .215, 0], [.085, .055, .09], pale, {part: P.head, rough: .08, seed: 18}).blob([.435, hip + .215, 0], [.078, .04, .042], (p, n) => (n[1] > .4 ? coat : pale), {part: P.head});
    m.blob([.507, hip + .23, 0], [.02, .018, .022], ink, {part: P.head, detail: 0});
    pair(s => {
      m.blob([.402, hip + .272, s * .054], [.014, .014, .012], linear([250, 196, 80]), {part: P.head, detail: 1, smooth: true});
      m.tube([[.29, hip + .30, s * .058, .042], [.275, hip + .44, s * .07, 0]], 4, dark, {part: P.ears}).tube([[.312, hip + .30, s * .058, .026], [.292, hip + .40, s * .066, 0]], 4, linear([206, 160, 150]), {part: P.ears});
    });
    m.blob([-.36, hip + .07, 0], [.12, .058, .058], (p, n) => (n[1] > .4 ? dark : coat), {part: P.tail, lean: .5, rough: .12, seed: 15}).blob([-.47, hip + .005, 0], [.1, .05, .05], p => (p[0] < -.51 ? dark : coat), {part: P.tail, lean: .7, rough: .14, seed: 19});
    return {mesh: m.build(), pivots: [[0, 0, 0], [.2, hip + .16, 0], [.17, hip + .04, 0], [.17, hip + .04, 0], [-.2, hip + .04, 0], [-.2, hip + .04, 0], [-.27, hip + .12, 0], [.28, hip + .28, 0]], hop: 0};
  }

  /* A crumb of land that floats beside the big one: turf on a hanging rock. */
  function islet(seed, bare = false) {
    const m = new Mesh(), next = random(seed), turf = linear([112, 142, 72]), soil = linear([112, 78, 52]), low = linear([92, 90, 98]), top = bare ? linear([150, 146, 142]) : turf;
    const paint = (p, n) => (p[1] > -.06 ? top : p[1] > -.3 && !bare ? soil : times(low, .8 + .3 * n[1] + .2 * next()));
    m.tube([[.02, -1.6, .02, 0], [.04, -1.3, 0, .18], [-.03, -1, .05, .4], [.05, -.62, -.04, .66], [.02, -.28, .02, .9], [0, -.05, 0, 1], [0, .03, 0, .82], [0, .1, 0, .3], [0, .12, 0, 0]], 9, paint, {star: .84, twist: seed, ao: p => Math.max(.45, 1 + p[1] * .45)});
    for (let k = 0; k < (bare ? 0 : 3); k++) {
      const x = (next() - .5) * .9, z = (next() - .5) * .9, r = .2 + next() * .08;
      m.tube([[x, .02, z, .035], [x, .3, z, .03]], 5, BARK);
      for (const [y, s] of [[.2, 1], [.42, .75], [.62, .5]]) m.tube([[x, y, z, r * s], [x, y + .36, z, 0]], 8, times(linear([78, 132, 70]), .7 + y * .5), {star: .75, twist: y * 9}).tube([[x, y + .04, z, 0], [x, y, z, r * s]], 8, linear([34, 62, 36]), {star: .75, twist: y * 9});
    }
    return m.build();
  }

  /* A droplet for particles and a flat disc for soft contact shadows. */
  function droplet() { return new Mesh().blob([0, 0, 0], [1, 1, 1], [1, 1, 1], {detail: 1, smooth: true, tint: 1}).build(); }
  function disc() {
    const m = new Mesh();
    m.quad([-1, 0, -1], [-1, 0, 1], [1, 0, 1], [1, 0, -1], [1, 1, 1], {tint: 1});
    return m.build();
  }

  /* A flat band cut into short pieces, so that it can follow the ground. */
  function strip() {
    const m = new Mesh(), n = 6;
    for (let k = 0; k < n; k++) { const a = k / n * 2 - 1, b = (k + 1) / n * 2 - 1; for (const [c, d] of [[-1, 0], [0, 1]]) m.quad([a, 0, c], [a, 0, d], [b, 0, d], [b, 0, c], [1, 1, 1], {tint: 1}); }
    return m.build();
  }

  /* Every model by name; animals carry pivots as well. */
  function library() {
    return {
      conifer: [conifer(3), conifer(8), conifer(21)], broadleaf: [broadleaf(5), broadleaf(9), broadleaf(14, BIRCH)], palm: [palm()],
      rock: [rock(2), rock(6), rock(15)], dune: [dune(1), dune(4)], bush: [bush()], berries: [berries()], thorns: [thorns()],
      tuft: [tuft(1, 7), tuft(2, 8), tuft(3, 6), tuft(4, 6, linear([250, 246, 240]))],
      cell: [cell(6), cell(3)], horns: [horns()], eyes: [eyes()], droplet: [droplet()], disc: [disc()], strip: [strip()], islet: [islet(3), islet(8, true)],
      animals: {1: animal(1), 2: animal(2), 3: animal(3)},
      far: {broadleaf: [broadleaf(5, BARK, 0), broadleaf(9, BARK, 0), broadleaf(14, BIRCH, 0)], rock: [rock(2, 0), rock(6, 0), rock(15, 0)],
            dune: [dune(1, 5), dune(4, 5)], bush: [bush(0)], berries: [berries(0)]},
    };
  }
  V.GL = Object.assign(V.GL || {}, {STRIDE, PART, Mesh, library, linear, random});
})(typeof window === 'undefined' ? globalThis : window);

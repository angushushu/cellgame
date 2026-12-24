/* Trees, bushes and rocks for a close look. Load after gl_sculpt.js.
 *
 * Crowns are tufts of leaves around a dark core, lit as if they were one round
 * mass; spruces wear layers of drooping branches; rocks are cut by planes, with
 * worn edges that catch the light. From further away the plainer models of
 * gl_meshes.js take their place, with the same size and colours.
 * On these models the number for the part is how much a leaf trembles in the wind.
 * Pure data: runs without a browser.
 */
(function (root) {
  'use strict';
  const V = root.CellWorldView;
  if (!V || !V.GL || !V.GL.Clay) return;
  const {Mesh, linear, random, soft, blend} = V.GL;
  const BARK = linear([112, 82, 62]), DEEP = linear([74, 54, 44]), BIRCH = linear([214, 208, 198]), GOLDEN = Math.PI * (3 - Math.sqrt(5));
  const add = (a, b, k = 1) => [a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k];
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const unit = a => { const l = Math.hypot(...a) || 1; return a.map(v => v / l); };
  const grey = k => [k, k, k];

  /* A round trunk through rings [x, y, z, radius] that flares into roots. */
  function trunk(m, rings, color, sides = 8, roots = 4) {
    const corner = (k, i) => {
      const [x, y, z, r] = rings[k], a = i / sides * Math.PI * 2, flare = k === 0 ? 1 + .55 * Math.max(0, Math.cos(a * roots)) : 1;
      return [[x + Math.cos(a) * r * flare, y, z + Math.sin(a) * r * flare], [Math.cos(a), k === 0 ? .5 : .1, Math.sin(a)]];
    };
    for (let k = 0; k + 1 < rings.length; k++) for (let i = 0; i < sides; i++) {
      const [a, b, c, d] = [corner(k, i), corner(k, i + 1), corner(k + 1, i + 1), corner(k + 1, i)];
      m.quad(a[0], d[0], c[0], b[0], p => blend(typeof color === 'function' ? color(p) : color, DEEP, .6 * soft(.25, -.05, p[1])), {ao: p => .5 + .4 * soft(0, .3, p[1])}, [a[1], d[1], c[1], b[1]].map(unit));
    }
  }
  /* Tufts of leaves over balls [x, y, z, r]. Each tuft is a ragged leaf cluster that
     faces outwards; its light comes from the shape of the whole crown. */
  function leaves(m, balls, {seed, size, density, low, high, squash = .88}) {
    const next = random(seed), middle = balls.reduce((s, b) => add(s, b, 1 / balls.length), [0, 0, 0]), rise = y => soft(low, high, y);
    for (const [x, y, z, r] of balls) m.blob([x, y, z], [r * .86, r * .86 * squash, r * .86], p => grey(.34 + .3 * rise(p[1])), {detail: 1, tint: 1, rough: .08, seed: seed + 3, ao: .5, smooth: true});
    balls.forEach(([x, y, z, r], b) => {
      const count = Math.round(density * r * r * 40);
      for (let k = 0; k < count; k++) {
        const h = 1 - 2 * (k + .5) / count, a = k * GOLDEN + b, flat = Math.sqrt(1 - h * h), out = unit([Math.cos(a) * flat, h, Math.sin(a) * flat]);
        const p = [x + out[0] * r * .95, y + out[1] * r * .95 * squash, z + out[2] * r * .95];
        if (balls.some(([u, v, w, q], o) => o !== b && Math.hypot(p[0] - u, (p[1] - v) / squash, p[2] - w) < q * .8)) continue;   // inside another ball
        const face = unit(add(out, [next() - .5, next() - .3, next() - .5], .9)), side = unit(cross(face, Math.abs(face[1]) > .9 ? [1, 0, 0] : [0, 1, 0])), up = cross(side, face), turn = next() * 6.28, wide = size * (.75 + .5 * next());
        const n = unit(add(add(out, unit(add(p, middle, -1)), .9), [0, .25, 0])), tone = (.62 + .52 * rise(p[1])) * (.86 + .28 * next()), warm = [tone * (1.02 + .06 * rise(p[1])), tone, tone * (.98 - .14 * rise(p[1]))];
        const ao = .58 + .42 * soft(-.6, .5, out[1] + .5 * (p[1] - middle[1])), heart = add(p, out, size * .2), deep = warm.map(v => v * .74), light = warm.map(v => v * 1.16);
        // Four leaves around the heart of the tuft, folded along the middle, their tips bent inwards.
        const reach = (t, l, sink) => add(add(add(p, side, Math.cos(t) * l), up, Math.sin(t) * l), out, -sink);
        for (let i = 0; i < 4; i++) {
          const t = turn + (i + (next() - .5) * .55) * 1.5708, l = wide * (.8 + .5 * next()), tip = reach(t, l, .34 * l), left = reach(t - .62, l * .56, .14 * l), right = reach(t + .62, l * .56, .14 * l), shine = q => (q === heart ? deep : q === tip ? light : warm);
          m.triangle(heart, tip, left, shine, {tint: 1, ao, part: 1}, [n, n, n]); m.triangle(heart, right, tip, shine, {tint: 1, ao, part: 1}, [n, n, n]);
        }
      }
    });
  }
  function broadleaf(seed, birch) {
    const m = new Mesh(), next = random(seed), wood = birch ? p => (Math.sin(p[1] * 31 + p[0] * 40) > .72 ? DEEP : BIRCH) : BARK;
    trunk(m, [[0, -.12, 0, .115], [.005, .08, 0, .075], [.02, .4, 0, .06], [.01, .72, 0, .05], [0, .98, 0, .035]], wood);
    const crowns = [[0, 1.0, 0, .4], [.27, .8, .14, .26], [-.27, .84, -.1, .28], [-.05, .76, .3, .25], [.08, .82, -.29, .24], [.05, 1.3, -.04, .27]].map(([x, y, z, r]) => [x + (next() - .5) * .07, y, z + (next() - .5) * .07, r]);
    leaves(m, crowns, {seed: seed * 17, size: .118, density: 9.5, low: .55, high: 1.5});
    return m.build();
  }
  function bush() {
    const m = new Mesh();
    leaves(m, [[0, .19, 0, .21], [.2, .13, .08, .15], [-.17, .14, .1, .16], [.02, .12, -.2, .15]], {seed: 41, size: .088, density: 16, low: 0, high: .4});
    return m.build();
  }
  /* Layers of branches, each a drooping, ragged fan of needles. */
  function conifer(seed) {
    const m = new Mesh(), next = random(seed), top = 1.75 + next() * .35, layers = 7;
    trunk(m, [[0, -.12, 0, .1], [0, .1, 0, .065], [0, .5, 0, .055], [0, top * .8, 0, .02]], BARK, 7, 3);
    for (let i = 0; i < layers; i++) {
      const t = i / (layers - 1), y = .36 + t * (top - .62), reach = .5 * Math.pow(1 - t, .82) + .1, count = Math.round(10 - 4 * t), spin = next() * 6;
      m.tube([[0, y - .1, 0, reach * .55], [0, y + .32, 0, 0]], 7, grey(.3 + .2 * t), {tint: 1, ao: .5, twist: spin});       // the dark inside
      for (let k = 0; k < count; k++) {
        const a = spin + k / count * 6.2832 + (next() - .5) * .25, l = reach * (.88 + .24 * next()), out = [Math.cos(a), 0, Math.sin(a)], side = [-out[2], 0, out[0]], drop = .30 + .1 * next(), wide = l * .36 + .03;
        // Along the branch: how far out, how low, how wide; it rises a little at the tip.
        const rib = u => add(add([0, y + .13, 0], out, l * u), [0, 1, 0], -drop * l * (1.75 * u - .75 * u * u * u) - .02), edge = (u, s, w) => add(add(rib(u), side, s * w), [0, 1, 0], -w * .55);
        const tone = (.60 + .42 * t) * (.88 + .24 * next()), paint = u => [tone * (.72 + .55 * u), tone * (.74 + .5 * u), tone * (.8 + .26 * u)];
        for (const s of [1, -1]) {
          const spine = [0, .34, .68, 1].map(rib), teeth = [edge(.12, s, wide * .35), edge(.46, s, wide), edge(.40, s, wide * .62), edge(.76, s, wide * .74), edge(.72, s, wide * .42)];
          const n = unit([out[0] * .75 + side[0] * s * .45, .8, out[2] * .75 + side[2] * s * .45]);
          const put = (p, q, r, u) => { const o = {tint: 1, ao: .62 + .38 * u, part: .7 * u}; if (s > 0) m.triangle(p, r, q, paint(u), o, [n, n, n]); else m.triangle(p, q, r, paint(u), o, [n, n, n]); };
          put(spine[0], spine[1], teeth[0], .15); put(teeth[0], spine[1], teeth[1], .4); put(spine[1], spine[2], teeth[2], .6); put(spine[1], teeth[2], teeth[1], .5); put(teeth[2], spine[2], teeth[3], .8); put(spine[2], spine[3], teeth[4], 1); put(spine[2], teeth[4], teeth[3], .9);
        }
      }
    }
    m.tube([[0, top - .3, 0, .075], [0, top + .02, 0, 0]], 6, grey(1.1), {tint: 1, ao: 1, star: .6});
    return m.build();
  }
  /* A stone cut out of a ball by planes. Where two cuts meet the edge is worn round and pale. */
  function stone(m, center, radii, seed, detail, cuts = 11) {
    const next = random(seed), planes = [], wear = .035;
    for (let k = 0; k < cuts; k++) {
      const h = 1 - 2 * (k + .5) / cuts, a = k * GOLDEN + next() * .9, f = Math.sqrt(1 - h * h);
      planes.push([unit([Math.cos(a) * f + (next() - .5) * .3, h + (next() - .5) * .25, Math.sin(a) * f + (next() - .5) * .3]), .80 + next() * .17]);
    }
    const seen = new Map(), at = u => {
      const key = u.map(v => Math.round(v * 1e4)).join();
      if (seen.has(key)) return seen.get(key);
      // Near a corner the nearest cuts share the point; the weights also bend its normal.
      const far = planes.map(([n, d]) => (dot(n, u) > .05 ? d / dot(n, u) : 9)), least = Math.min(...far), share = far.map(d => Math.exp((least - d) / wear)), sum = share.reduce((s, w) => s + w, 0);
      const r = least - wear * .55 * Math.log(sum), n = unit(planes.reduce((s, [q], k) => add(s, q, share[k]), [0, 0, 0]).map((v, i) => v / radii[i])), worn = 1 - Math.max(...share) / sum;
      const p = [0, 1, 2].map(i => center[i] + u[i] * r * radii[i]);
      seen.set(key, [p, n, worn]);
      return seen.get(key);
    };
    for (const f of V.GL.sphere(detail)) {
      const [a, b, c] = f.map(at);
      if (a[0][1] < -.2 && b[0][1] < -.2 && c[0][1] < -.2) continue;
      const tone = v => { const k = (.86 + .16 * v[1][1]) * (1 + .55 * soft(.12, .6, v[2])); return [k, k, k * (1 - .03 * soft(.1, .6, v[2]))]; };
      for (const v of [a, b, c]) m.vertex(v[0], v[1], tone(v), {tint: 1, ao: .42 + .58 * soft(-.1, .45, v[0][1])});
    }
  }
  function rock(seed) {
    const m = new Mesh(), next = random(seed);
    stone(m, [(next() - .5) * .08, .27, (next() - .5) * .08], [.64, .72 + next() * .16, .64], seed * 7, 3, 12);
    stone(m, [.32 - next() * .64, .09, .36 - next() * .1], [.27, .3, .25], seed * 11, 2, 9);
    stone(m, [.36, .07, -.3 + next() * .1], [.22, .23, .26], seed * 13, 2, 8);
    return m.build();
  }
  /* Fill near with a finer model of everything that has one, in small steps, so that the
     picture need not wait: {rock: [mesh, …], …, animal: {1: rabbit, …}}. */
  function *refine(near) {
    const models = {
      conifer: [() => conifer(3), () => conifer(8), () => conifer(21)], broadleaf: [() => broadleaf(5), () => broadleaf(9), () => broadleaf(14, true)],
      rock: [() => rock(2), () => rock(6), () => rock(15)], bush: [bush],
    };
    for (const [kind, all] of Object.entries(models)) {
      const made = [];
      for (const make of all) { made.push(make()); yield; }
      near[kind] = made;
    }
    near.animal = {};
    for (const kind of [1, 2, 3]) near.animal[kind] = (yield* V.GL.fineAnimal(kind)).mesh;
  }
  Object.assign(V.GL, {refine});
})(typeof window === 'undefined' ? globalThis : window);

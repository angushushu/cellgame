/* Trees, bushes, crystals and rocks for a close look. Load after gl_leaves.js.
 *
 * Leaves are cards with a picture of many (gl_leaves.js) around a dark core, lit
 * as if they were one round mass; spruces wear layers of drooping branches; rocks
 * are cut by planes, with worn edges that catch the light. From further away the
 * plainer models of gl_meshes.js take their place, with the same size and colours.
 * On these models the number for the part says which corner of a picture this is.
 * Pure data: runs without a browser.
 */
(function (root) {
  'use strict';
  const V = root.CellWorldView;
  if (!V || !V.GL || !V.GL.Clay || !V.GL.leaves) return;
  const {Mesh, linear, random, soft, blend, corner, CLUMP, SPRUCE, FROND, ROUND} = V.GL;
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
  /* One face of a card. points: its corners [u, v, place], in quarters of the picture. */
  function card(m, picture, points, light, paint, o) {
    const put = ([u, v, p]) => m.vertex(p, light(p), paint(p, u), {tint: 1, ...o, part: corner(picture, u, v)});
    const [a, b, c, d] = points;
    for (const three of [[a, b, c], [a, c, d]]) three.forEach(put);
  }
  /* Clumps of leaves over balls [x, y, z, r]. The light comes from the shape of the whole
     crown, not from the cards; every fourth one stands out and frays the outline. */
  function leaves(m, balls, {seed, size, density, low, high, picture = CLUMP, squash = .88}) {
    const next = random(seed), middle = balls.reduce((s, b) => add(s, b, 1 / balls.length), [0, 0, 0]), rise = y => soft(low, high, y);
    for (const [x, y, z, r] of balls) m.blob([x, y, z], [r * .76, r * .76 * squash, r * .76], p => grey(.24 + .12 * rise(p[1])), {detail: 1, tint: 1, rough: .08, seed: seed + 3, ao: .5, smooth: true});
    balls.forEach(([x, y, z, r], b) => {
      const count = Math.round(density * r * r / size / size);
      for (let k = 0; k < count; k++) {
        const h = 1 - 2 * (k + .5) / count, a = k * GOLDEN + b, flat = Math.sqrt(1 - h * h), out = [Math.cos(a) * flat, h, Math.sin(a) * flat];
        const p = [x + out[0] * r * .92, y + out[1] * r * .92 * squash, z + out[2] * r * .92];
        if (balls.some(([u, v, w, q], o) => o !== b && Math.hypot(p[0] - u, (p[1] - v) / squash, p[2] - w) < q * .78)) continue;   // inside another ball
        const frays = k % 4 === 3, face = unit(frays ? add(cross(out, [next() - .5, next() + .2, next() - .5]), out, .3) : add(out, [next() - .5, next() - .3, next() - .5], .8));
        const side = unit(cross(face, Math.abs(face[1]) > .9 ? [1, 0, 0] : [0, 1, 0])), up = cross(face, side), turn = next() * 6.28, wide = size * (.8 + .4 * next()) * .5, tone = (.70 + .46 * rise(p[1])) * (.88 + .24 * next());
        const at = (u, v) => { const s = (u - 2) / 2 * wide, t = (v - 2) / 2 * wide, c = Math.cos(turn), n = Math.sin(turn); return [u, v, add(add(add(p, side, s * c - t * n), up, s * n + t * c), out, (frays ? .5 : .12) * wide)]; };
        const light = q => unit(add(add(unit([q[0] - x, (q[1] - y) / squash, q[2] - z]), unit(add(q, middle, -1)), .8), [0, .22, 0]));
        const paint = q => { const t = tone * (.93 + .14 * rise(q[1])); return [t * (1 + .04 * rise(q[1])), t, t * (1.04 - .08 * rise(q[1]))]; };
        card(m, picture, [at(0, 0), at(4, 0), at(4, 4), at(0, 4)], light, paint, {ao: .56 + .44 * soft(-.6, .5, out[1] + .5 * (p[1] - middle[1]))});
      }
    });
  }
  function broadleaf(seed, birch) {
    const m = new Mesh(), next = random(seed), wood = birch ? p => (Math.sin(p[1] * 31 + p[0] * 40) > .72 ? DEEP : BIRCH) : BARK;
    trunk(m, [[0, -.12, 0, .115], [.005, .08, 0, .075], [.02, .4, 0, .06], [.01, .72, 0, .05], [0, .98, 0, .035]], wood);
    const crowns = [[0, 1.0, 0, .4], [.27, .8, .14, .26], [-.27, .84, -.1, .28], [-.05, .76, .3, .25], [.08, .82, -.29, .24], [.05, 1.3, -.04, .27]].map(([x, y, z, r]) => [x + (next() - .5) * .07, y, z + (next() - .5) * .07, r]);
    leaves(m, crowns, {seed: seed * 17, size: .30, density: 38, low: .55, high: 1.5});
    return m.build();
  }
  function bush() {
    const m = new Mesh();
    leaves(m, [[0, .19, 0, .21], [.2, .13, .08, .15], [-.17, .14, .1, .16], [.02, .12, -.2, .15]], {seed: 41, size: .23, density: 42, low: 0, high: .4, picture: ROUND});
    return m.build();
  }
  /* A strip of a picture bent along a rib and folded beside it: a branch, or a frond, which can be seen from below (both).
     rib(t): place at 0..1 of its length; wide(t): half its width; fold: how far the sides hang. */
  function strip(m, picture, rib, side, wide, fold, steps, light, paint, o, both) {
    const at = (i, s) => { const t = i / steps, p = rib(t); return [t * 4, 2 + 2 * s, s ? add(add(p, side, s * wide(t)), [0, 1, 0], -fold * wide(t)) : p]; };
    for (let i = 0; i < steps; i++) for (const s of [1, -1]) {
      const [a, b, c, d] = [at(i, 0), at(i + 1, 0), at(i + 1, s), at(i, s)];
      const front = s > 0 ? [a, d, c, b] : [a, b, c, d];
      for (const points of both ? [front, front.slice().reverse()] : [front]) card(m, picture, points, p => light(p, s), paint, o);
    }
  }
  /* Layers of drooping branches around a dark inside, the youngest at the top standing up. */
  function conifer(seed) {
    const m = new Mesh(), next = random(seed), top = 1.75 + next() * .35, layers = 8;
    trunk(m, [[0, -.12, 0, .1], [0, .1, 0, .065], [0, .5, 0, .055], [0, top * .8, 0, .02]], BARK, 7, 3);
    for (let i = 0; i < layers; i++) {
      const t = i / (layers - 1), y = .34 + t * (top - .56), reach = .52 * Math.pow(1 - t, .85) + .11, count = Math.round(9 - 4 * t), spin = next() * 6;
      m.tube([[0, y - .14, 0, reach * .5], [0, y + .20, 0, reach * .06], [0, y + .28, 0, 0]], 7, grey(.30 + .22 * t), {tint: 1, ao: .5, twist: spin});
      for (let k = 0; k < count; k++) {
        const a = spin + (k + (next() - .5) * .3) / count * 6.2832, l = reach * (.9 + .24 * next()), out = [Math.cos(a), 0, Math.sin(a)], side = [-out[2], 0, out[0]], drop = .34 + .12 * next() - .25 * t, tone = (.62 + .40 * t) * (.86 + .26 * next());
        const rib = u => add(add([0, y + .15, 0], out, l * u), [0, 1, 0], -drop * l * (1.8 * u - .8 * u * u * u));
        const light = (p, s) => unit([out[0] * .8 + side[0] * s * .4, .75, out[2] * .8 + side[2] * s * .4]), paint = (p, u) => { const q = tone * (.70 + .13 * u); return [q, q, q * (1.06 - .07 * u)]; };
        strip(m, SPRUCE, rib, side, () => l * .52 + .02, .42, 2, light, paint, {ao: .72 + .28 * t});
      }
    }
    for (let k = 0; k < 3; k++) { const a = k * 1.05; strip(m, SPRUCE, u => [0, top - .34 + .4 * u, 0], [Math.cos(a), 0, Math.sin(a)], () => .1, 0, 1, () => [0, 1, 0], () => grey(1.05), {ao: 1}); }
    return m.build();
  }
  /* A palm: a ringed, bent trunk, old fronds hanging low and young ones above, and nuts. */
  function palm() {
    const m = new Mesh(), next = random(4), husk = linear([150, 118, 84]), bend = t => [.27 * t * t, t * 1.38 - .1, 0], rings = [];
    for (let i = 0; i < 12; i++) { const [x, y] = bend(i / 12), [u, v] = bend((i + .86) / 12), r = .082 - .036 * i / 12 + (i ? 0 : .02); rings.push([x, y, 0, r], [u, v, 0, r * .84]); }
    trunk(m, rings, p => husk.map(v => v * (.82 + .3 * next())), 8, 3);
    const top = bend(.97);
    for (let k = 0; k < 13; k++) {
      const young = k > 8, a = k * GOLDEN + .3, out = [Math.cos(a), 0, Math.sin(a)], side = [-out[2], 0, out[0]], l = (young ? .52 : .70) * (.9 + .2 * next()), lift = young ? .62 : .30 + .16 * next(), tone = (young ? 1.02 : .80) * (.9 + .2 * next());
      const rib = u => add(add(top, out, l * u * (1 - .12 * u)), [0, 1, 0], lift * u - (young ? .52 : .86) * u * u);
      strip(m, FROND, rib, side, () => l * .34, .55, 4, (p, s) => unit([out[0] * .35 + side[0] * s * .5, 1, out[2] * .35 + side[2] * s * .5]), (p, u) => { const q = tone * (.82 + .07 * u); return [q * (.98 + .03 * u), q, q * .8]; }, {ao: young ? 1 : .8}, true);
    }
    for (const [x, z, r] of [[.05, .05, .05], [-.05, .03, .046], [.02, -.06, .048]]) m.blob([top[0] + x, top[1] - .05, z], [r, r * 1.15, r], linear([104, 70, 42]), {detail: 1, smooth: true, ao: .8});
    return m.build();
  }
  /* Six-sided crystals that grow out of one root, dark below and clear at the tips. */
  function thorns() {
    const m = new Mesh(), next = random(5), paint = p => grey(.42 + 1.05 * soft(0, .62, p[1])), o = {tint: 1, ao: p => .45 + .55 * soft(0, .22, p[1])};
    const prism = (x, z, lean, a, h, w) => {
      const way = [Math.cos(a) * lean, 1, Math.sin(a) * lean], at = t => add([x, -.08, z], way, (h + .08) * t), spin = next() * 6, one = at(.98), shift = [(next() - .5) * w * .7, (next() - .5) * w * .7];
      const [p, q] = [at(0), at(.70)];
      m.tube([[p[0], p[1], p[2], w * .82], [q[0], q[1], q[2], w], [one[0] + shift[0], one[1], one[2] + shift[1], 0]], 6, paint, {...o, twist: spin});
    };
    prism(0, 0, .06, 1, .66, .098);
    for (let k = 0; k < 6; k++) { const a = k * 1.047 + next() * .5, r = .09 + .05 * next(); prism(Math.cos(a) * r, Math.sin(a) * r, .34 + .3 * next(), a, .30 + .24 * next(), .05 + .03 * next()); }
    for (let k = 0; k < 8; k++) { const a = k * .785 + next() * .6, r = .19 + .13 * next(); prism(Math.cos(a) * r, Math.sin(a) * r, .45 + .4 * next(), a, .09 + .10 * next(), .026 + .02 * next()); }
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
  /* Fill near with the picture of leaves and a finer model of everything that has one, in
     small steps, so that the picture need not wait: {leaves: sheet, rock: [mesh, …], …, animal: {1: rabbit, …}}. */
  function *refine(near) {
    near.leaves = yield* V.GL.leaves();
    const models = {
      conifer: [() => conifer(3), () => conifer(8), () => conifer(21)], broadleaf: [() => broadleaf(5), () => broadleaf(9), () => broadleaf(14, true)],
      rock: [() => rock(2), () => rock(6), () => rock(15)], bush: [bush], palm: [palm], thorns: [thorns],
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

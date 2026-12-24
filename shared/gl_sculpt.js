/* A sculptor's clay for the procedural models. Load after gl_meshes.js.
 *
 * A model is a handful of soft shapes (balls and tapering limbs) pressed into
 * one another. Where two meet, the surface, the colour and the bone it hangs on
 * all pass smoothly from one to the other; carve() then walks a grid through
 * the field of distances and returns the skin as triangles.
 *
 * Skin on two bones is packed into the one number a vertex has for its part:
 *   first bone + 16 * second bone + 256 * (0..255, the share of the first)
 * Pure data: runs without a browser.
 */
(function (root) {
  'use strict';
  const V = root.CellWorldView;
  if (!V || !V.GL || !V.GL.Mesh) return;
  const {Mesh} = V.GL;
  const FAR = 1e3, EDGES = [[0, 1], [2, 3], [4, 5], [6, 7], [0, 2], [1, 3], [4, 6], [5, 7], [0, 4], [1, 5], [2, 6], [3, 7]];
  const clamp = (v, low = 0, high = 1) => Math.max(low, Math.min(high, v));
  const soft = (low, high, v) => { const t = clamp((v - low) / (high - low)); return t * t * (3 - 2 * t); };
  const blend = (a, b, t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
  const skin = (first, second = first, share = 1) => first + 16 * second + 256 * Math.round(255 * share);

  /* Run work that is done in small steps to its end. */
  function finish(work) { for (;;) { const {done, value} = work.next(); if (done) return value; } }

  class Clay {
    /* melt: how far apart two shapes begin to flow together. */
    constructor(melt = .02) { this.melt = melt; this.shapes = []; }
    /* An ellipsoid. along: where its x axis points (default +x); its z axis stays level. */
    ball(center, radii, o = {}) {
      const r = typeof radii === 'number' ? [radii, radii, radii] : radii, a = o.along || [1, 0, 0], l = Math.hypot(...a), x = a.map(v => v / l);
      const level = Math.hypot(x[0], x[2]) || 1, z = Math.hypot(x[0], x[2]) < 1e-6 ? [0, 0, 1] : [-x[2] / level, 0, x[0] / level];
      const y = [z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0]], reach = Math.max(...r);
      const away = (px, py, pz) => {
        const dx = px - center[0], dy = py - center[1], dz = pz - center[2];
        const u = (dx * x[0] + dy * x[1] + dz * x[2]) / r[0], v = (dx * y[0] + dy * y[1] + dz * y[2]) / r[1], w = (dx * z[0] + dy * z[1] + dz * z[2]) / r[2];
        const near = Math.sqrt(u * u + v * v + w * w), slope = Math.sqrt(u * u / (r[0] * r[0]) + v * v / (r[1] * r[1]) + w * w / (r[2] * r[2]));
        return slope < 1e-9 ? -Math.min(...r) : near * (near - 1) / slope;
      };
      return this.add(away, center.map(v => v - reach), center.map(v => v + reach), o);
    }
    /* A limb from a to b that is ra thick at one end and rb at the other; flat < 1 squeezes it sideways. */
    limb(a, b, ra, rb, o = {}) {
      const d = [b[0] - a[0], b[1] - a[1], b[2] - a[2]], long = d[0] * d[0] + d[1] * d[1] + d[2] * d[2], thick = Math.max(ra, rb), flat = o.flat || 1;
      const away = (px, py, pz) => {
        const x = px - a[0], y = py - a[1], z = pz - a[2], t = clamp((x * d[0] + y * d[1] + z * d[2]) / long);
        const u = x - d[0] * t, v = y - d[1] * t, w = (z - d[2] * t) / flat;
        return (Math.sqrt(u * u + v * v + w * w) - ra - (rb - ra) * t) * Math.min(1, flat);
      };
      return this.add(away, a.map((v, i) => Math.min(v, b[i]) - thick), a.map((v, i) => Math.max(v, b[i]) + thick), o);
    }
    add(away, low, high, o) {
      const reach = this.melt * 5, [x0, y0, z0] = low.map(v => v - reach), [x1, y1, z1] = high.map(v => v + reach);      // further out it has no say
      this.shapes.push({away, low, high, x0, y0, z0, x1, y1, z1, color: o.color || [1, 1, 1], bone: o.bone || 0}); return this;
    }
    /* The same shape on both sides. */
    both(fn) { fn(1); fn(-1); return this; }

    /* Distance to the skin, negative inside. */
    distance(x, y, z) {
      let sum = 0;
      for (const s of this.shapes) {
        if (x < s.x0 || y < s.y0 || z < s.z0 || x > s.x1 || y > s.y1 || z > s.z1) continue;
        sum += Math.exp(-s.away(x, y, z) / this.melt);
      }
      return sum > 0 ? -this.melt * Math.log(sum) : FAR;
    }
    /* The outermost point of the skin at x, y on one side (+1 or -1). */
    side(x, y, sign) {
      let near = 0, far = .5;
      for (let k = 0; k < 18; k++) { const mid = (near + far) / 2; if (this.distance(x, y, mid * sign) < 0) near = mid; else far = mid; }
      return [x, y, near * sign];
    }
    /* What a point of the skin is made of: its colour and its two strongest bones. */
    touch(x, y, z, spread) {
      const color = [0, 0, 0], bones = new Float64Array(16);
      let sum = 1e-30, held = 1e-30, bone = 0, other = 0;
      for (const s of this.shapes) {
        if (x < s.x0 || y < s.y0 || z < s.z0 || x > s.x1 || y > s.y1 || z > s.z1) continue;
        const d = Math.max(s.away(x, y, z), -.02), w = Math.exp(-d / this.melt), b = Math.exp(-d / spread);
        color[0] += s.color[0] * w; color[1] += s.color[1] * w; color[2] += s.color[2] * w; sum += w; held += b; bones[s.bone] += b;
      }
      for (let b = 1; b < 16; b++) if (bones[b] > bones[bone]) bone = b;
      other = bone ? 0 : 1;
      for (let b = 0; b < 16; b++) if (b !== bone && bones[b] > bones[other]) other = b;
      if (!bones[other]) other = bone;
      return {color: [color[0] / sum, color[1] / sum, color[2] / sum], bone, other, share: other === bone ? 1 : bones[bone] / (bones[bone] + bones[other]),
        on: (...which) => { let t = 0; for (const b of which) t += bones[b]; return t / held; }};
    }
    /* The skin as a mesh. step: the size of one grid cube.
       paint(point, normal, colour, on) may change a colour, where on(bone, …) says how
       much of the point hangs on those bones; shade(point) darkens; fur(point, normal, on)
       is the length of the hair, kept in place of the tint. */
    carve(step, options) { return finish(this.carving(step, options)); }
    /* The same, but with a rest after every few milliseconds of work. */
    *carving(step, {paint, tint = 0, spread = this.melt * 1.4, onto = new Mesh(), shade, floor, fur} = {}) {
      const pad = step * 2, low = [0, 1, 2].map(i => Math.min(...this.shapes.map(s => s.low[i])) - pad), high = [0, 1, 2].map(i => Math.max(...this.shapes.map(s => s.high[i])) + pad);
      const [nx, ny, nz] = low.map((v, i) => Math.ceil((high[i] - v) / step) + 1), row = nx, layer = nx * ny, sums = new Float32Array(layer * nz), melt = this.melt;
      for (const s of this.shapes) {
        const i0 = Math.max(0, Math.floor((s.x0 - low[0]) / step)), i1 = Math.min(nx - 1, Math.ceil((s.x1 - low[0]) / step)), j0 = Math.max(0, Math.floor((s.y0 - low[1]) / step)), j1 = Math.min(ny - 1, Math.ceil((s.y1 - low[1]) / step));
        const k0 = Math.max(0, Math.floor((s.z0 - low[2]) / step)), k1 = Math.min(nz - 1, Math.ceil((s.z1 - low[2]) / step));
        for (let k = k0; k <= k1; k++) for (let j = j0; j <= j1; j++) for (let i = i0, at = k * layer + j * row + i0; i <= i1; i++, at++) {
          const d = s.away(low[0] + i * step, low[1] + j * step, low[2] + k * step);
          if (d < melt * 5) sums[at] += Math.exp(-d / melt);
        }
        yield;
      }
      // One point inside every cube that the skin passes through, in the middle of where it cuts the edges.
      const points = new Map(), corner = new Float64Array(8), steps = [0, 1, row, row + 1, layer, layer + 1, layer + row, layer + row + 1];
      const field = at => (sums[at] > 0 ? -melt * Math.log(sums[at]) : FAR);
      for (let k = 0; k + 1 < nz; k++, yield) for (let j = 0; j + 1 < ny; j++) for (let i = 0, at = k * layer + j * row; i + 1 < nx; i++, at++) {
        let within = 0;
        for (let c = 0; c < 8; c++) if (sums[at + steps[c]] > 1) within++;
        if (within === 0 || within === 8) continue;
        for (let c = 0; c < 8; c++) corner[c] = field(at + steps[c]);
        let x = 0, y = 0, z = 0, cuts = 0;
        for (const [a, b] of EDGES) {
          if ((corner[a] < 0) === (corner[b] < 0)) continue;
          const t = corner[a] / (corner[a] - corner[b]);
          x += (a & 1) + ((b & 1) - (a & 1)) * t; y += (a >> 1 & 1) + ((b >> 1 & 1) - (a >> 1 & 1)) * t; z += (a >> 2) + ((b >> 2) - (a >> 2)) * t; cuts++;
        }
        if (cuts) points.set(at, this.vertex([low[0] + (i + x / cuts) * step, low[1] + (j + y / cuts) * step, low[2] + (k + z / cuts) * step], step, {paint, spread, shade, floor, fur}));
      }
      // Two triangles across every grid edge that the skin cuts.
      const put = v => onto.vertex(v.p, v.n, v.color, {ao: v.ao, part: v.part, tint: v.fur === undefined ? tint : v.fur});
      const face = (a, b, c, d, out) => {
        const q = (out ? [a, b, c, d] : [d, c, b, a]).map(at => points.get(at));
        if (q.some(v => !v)) return;
        for (const v of [q[0], q[1], q[2], q[0], q[2], q[3]]) put(v);
      };
      for (let k = 1; k + 1 < nz; k++, yield) for (let j = 1; j + 1 < ny; j++) for (let i = 1, at = k * layer + j * row + 1; i + 1 < nx; i++, at++) {
        const here = sums[at] > 1;
        if (here !== sums[at + 1] > 1) face(at - row - layer, at - layer, at, at - row, here);
        if (here !== sums[at + row] > 1) face(at - 1 - layer, at - 1, at, at - layer, here);
        if (here !== sums[at + layer] > 1) face(at - 1 - row, at - row, at, at - 1, here);
      }
      return onto;
    }
    vertex(p, step, {paint, spread, shade, floor, fur}) {
      // The slope of the field from four points around this one.
      const e = step * .4, [x, y, z] = p, a = this.distance(x + e, y - e, z - e), b = this.distance(x - e, y - e, z + e), c = this.distance(x - e, y + e, z - e), d = this.distance(x + e, y + e, z + e);
      const g = [a - b - c + d, c + d - a - b, b + d - a - c], l = Math.hypot(...g) || 1, n = g.map(v => v / l), off = (a + b + c + d) / 4;
      p = p.map((v, i) => v - n[i] * clamp(off, -step, step));                     // onto the skin itself
      if (floor !== undefined) p[1] = Math.max(floor, p[1]);
      // Open sky, or a fold? Look a little way out along the normal.
      let open = 0;
      for (const h of [.05, .13]) open += clamp(this.distance(p[0] + n[0] * h, p[1] + n[1] * h, p[2] + n[2] * h) / h) / 2;
      const {color, on, bone, other, share} = this.touch(p[0], p[1], p[2], spread);
      return {p, n, color: paint ? paint(p, n, color, on) : color, ao: (.35 + .65 * open) * (shade ? shade(p, n) : 1), part: skin(bone, other, share), fur: fur && fur(p, n, on)};
    }
  }
  Object.assign(V.GL, {Clay, skin, soft, blend, finish});
})(typeof window === 'undefined' ? globalThis : window);

/* Flat-shaded block models for CellWorldView. Load after world_view.js.
 *
 * The 2.5D view is built from plain boxes: each face is one flat colour,
 * shaded by its direction (light from the upper left), with an optional
 * hairline silhouette close up. Trees, stone and sand are small stacks of
 * such boxes. No textures or noise, so the world reads as a clean, modern
 * low-poly model in both the dark and the light theme. Purely visual.
 */
(function (root) {
  'use strict';
  const V = root.CellWorldView;
  if (!V) return;
  const SHADE = {top: 1, left: .84, right: .68};
  const LEAVES = {1:[104,166,92], 2:[66,128,86], 3:[156,164,96], 4:[84,128,114]};
  const TRUNK = [128,98,74], STONE = [150,154,162], SAND = [224,206,158], SNOW = [238,241,245];

  function hash(x, y, k) {
    let h = Math.imul(x | 0, 374761393) + Math.imul(y | 0, 668265263) + Math.imul(k | 0, 1274126177);
    h = Math.imul(h ^ (h >>> 13), 1103515245);
    return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
  }
  const clamp = v => Math.max(0, Math.min(255, Math.round(v)));
  const scaled = (c, k) => [clamp(c[0] * k), clamp(c[1] * k), clamp(c[2] * k)];
  const mix = (c, d, t) => [clamp(c[0] + (d[0] - c[0]) * t), clamp(c[1] + (d[1] - c[1]) * t), clamp(c[2] + (d[2] - c[2]) * t)];
  const css = c => 'rgb(' + c[0] + ',' + c[1] + ',' + c[2] + ')';

  /* A material is a side colour and a top colour, cached per colour. */
  const materials = new Map();
  function flat(color, top) {
    const key = color.join(',') + (top ? '/' + top.join(',') : '');
    let m = materials.get(key);
    if (!m) {
      const up = top || color;
      m = {color: up, top: css(up), left: css(scaled(color, SHADE.left)), right: css(scaled(color, SHADE.right))};
      materials.set(key, m);
    }
    return m;
  }
  function poly(ctx, points, fill) {
    ctx.fillStyle = fill; ctx.beginPath();
    ctx.moveTo(points[0][0], points[0][1]);
    for (let k = 1; k < points.length; k++) ctx.lineTo(points[k][0], points[k][1]);
    ctx.closePath(); ctx.fill();
  }
  /* A box over [x0,x1]x[y0,y1] from height h0 to h1, seen from +x+y: its
     left (y = y1), right (x = x1) and top faces. g = {at}. o.outline adds a
     hairline silhouette, o.faces picks faces. */
  function box(ctx, g, x0, y0, x1, y1, h0, h1, m, o) {
    const at = g.at, faces = (o && o.faces) || 'lrt';
    const T = at(x0, y0, h1), R = at(x1, y0, h1), B = at(x1, y1, h1), L = at(x0, y1, h1);
    const Rb = at(x1, y0, h0), Bb = at(x1, y1, h0), Lb = at(x0, y1, h0);
    if (faces.includes('l')) poly(ctx, [L, B, Bb, Lb], m.left);
    if (faces.includes('r')) poly(ctx, [B, R, Rb, Bb], m.right);
    if (faces.includes('t')) poly(ctx, [T, R, B, L], m.top);
    if (!(o && o.outline)) return;
    ctx.lineWidth = 1; ctx.lineJoin = 'miter';
    ctx.strokeStyle = 'rgba(0,0,0,.16)'; ctx.beginPath();
    ctx.moveTo(T[0], T[1]); for (const q of [R, Rb, Bb, Lb, L]) ctx.lineTo(q[0], q[1]); ctx.closePath(); ctx.stroke();
  }

  /* Trees: a spruce (three tapering tiers, snow-topped on the tundra) in
     forest and tundra, a broadleaf (one crown) elsewhere. */
  function tree(ctx, g, x, y, biome, o) {
    const t = .16 * hash(x, y, 30), leaf = LEAVES[biome] || LEAVES[1];
    if (!o.detail) { box(ctx, g, x + .15, y + .15, x + .85, y + .85, 0, 1.3 + t, flat(leaf)); return; }
    const opts = {outline: o.outline}, wood = flat(TRUNK);
    if (biome === 2 || biome === 4) {
      const tier = flat(leaf, biome === 4 ? SNOW : null);
      box(ctx, g, x + .42, y + .42, x + .58, y + .58, 0, .5, wood, opts);
      for (const [inset, h0, h1] of [[.1, .4, .95], [.22, .95, 1.4], [.34, 1.4, 1.8]])
        box(ctx, g, x + inset, y + inset, x + 1 - inset, y + 1 - inset, h0 + t, h1 + t, tier, opts);
    } else {
      box(ctx, g, x + .42, y + .42, x + .58, y + .58, 0, .8 + t, wood, opts);
      box(ctx, g, x + .1, y + .1, x + .9, y + .9, .7 + t, 1.5 + t, flat(leaf), opts);
    }
  }
  /* Stone is a full block (snow-topped on the tundra); sand is a half slab. */
  function block(ctx, g, x, y, kind, biome, o) {
    const opts = {outline: o.outline};
    if (kind === 1) tree(ctx, g, x, y, biome, o);
    else if (kind === 2) box(ctx, g, x, y, x + 1, y + 1, 0, 1, flat(STONE, biome === 4 ? SNOW : null), opts);
    else if (kind === 3) box(ctx, g, x, y, x + 1, y + 1, 0, .5, flat(SAND), opts);
  }

  V.Models = {hash, mix, scaled, css, flat, box, block};
})(typeof window === 'undefined' ? globalThis : window);

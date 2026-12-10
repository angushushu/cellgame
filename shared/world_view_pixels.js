/* Pixel textures and voxel models for CellWorldView. Load after world_view.js.
 *
 * Every material is a small pixel texture (8 texels per tile) generated from a
 * seeded hash, pre-shaded for the top, left and right faces of a voxel. The
 * 2.5D view maps them onto box faces with affine transforms and smoothing
 * off, so they stay crisp pixels at any zoom; the 2D view draws the top face
 * of wood, stone and sand blocks when zoomed in. Models (trees, stone, sand)
 * are stacks of such boxes. Purely visual.
 */
(function (root) {
  'use strict';
  const V = root.CellWorldView;
  if (!V) return;
  const N = 8;                                   // texels per tile side
  const SHADE = {top: 1, left: .8, right: .62};  // light from the upper left
  const LEAVES = {1:[82,148,56], 2:[40,100,56], 3:[132,140,64], 4:[50,98,82]};
  const SIDE_TOP = {1:[98,160,64], 2:[70,132,54], 3:[220,194,132], 4:[238,244,250]};

  function hash(x, y, k) {
    let h = Math.imul(x | 0, 374761393) + Math.imul(y | 0, 668265263) + Math.imul(k | 0, 1274126177);
    h = Math.imul(h ^ (h >>> 13), 1103515245);
    return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
  }
  const clamp = v => Math.max(0, Math.min(255, Math.round(v)));
  const scaled = (c, k) => [clamp(c[0] * k), clamp(c[1] * k), clamp(c[2] * k)];
  const mix = (c, d, t) => [clamp(c[0] + (d[0] - c[0]) * t), clamp(c[1] + (d[1] - c[1]) * t), clamp(c[2] + (d[2] - c[2]) * t)];
  const css = c => 'rgb(' + c[0] + ',' + c[1] + ',' + c[2] + ')';

  /* Texel painters: (u, v) -> [r, g, b] or [r, g, b, alpha]. */
  function stone(u, v) {
    const n = hash(u, v, 1), blob = hash(u >> 1, v >> 1, 2);
    const crack = hash(u, v >> 1, 3) < .12 && hash(u >> 2, v, 4) < .5;
    const c = 112 + 26 * blob + 14 * n + (crack ? -36 : n > .92 ? 20 : 0);
    return [c, c + 2, c + 6];
  }
  const mossy = (u, v) => hash(u >> 1, v >> 1, 9) > .62 ? mix(stone(u, v), [76,128,60], .7) : stone(u, v);
  const deep = (u, v) => scaled(stone(u, v), .72);
  function bark(u, v) {
    const groove = hash(u, v >> 2, 5) < .3;
    return scaled(groove ? [70,48,30] : [112,80,48], .9 + .2 * hash(u, v, 6));
  }
  function logTop(u, v) {                         // square growth rings, bark at the rim
    const d = Math.max(Math.abs(u - 3.5), Math.abs(v - 3.5));
    if (d > 3) return scaled([100,70,42], .9 + .2 * hash(u, v, 7));
    return scaled(Math.floor(d) % 2 ? [184,146,96] : [158,118,72], .94 + .12 * hash(u, v, 8));
  }
  function sand(u, v) {
    const n = hash(u, v, 10);
    let c = [220,194,132];
    if (n > .9) c = [238,216,162];
    else if (n < .1) c = [190,160,104];
    else if (v % 4 === 0 && hash(u >> 2, v, 11) > .45) c = [204,176,116];
    return scaled(c, .96 + .08 * hash(u, v, 12));
  }
  const snow = (u, v) => hash(u, v, 13) > .88 ? [206,220,238] : scaled([238,244,250], .96 + .04 * hash(u, v, 14));
  function dirt(u, v) {
    const n = hash(u, v, 15);
    if (n > .9) return [150,118,90];
    if (n < .12) return [88,60,40];
    return scaled([122,86,58], .92 + .16 * hash(u, v, 16));
  }
  function lava(u, v) {
    const n = hash(u, v, 17);
    if (hash(u >> 1, v >> 1, 18) > .72) return [252,200,70];
    return n < .14 ? [150,44,14] : scaled([226,96,28], .9 + .2 * n);
  }
  function leaves(c) {
    return (u, v) => {
      const n = hash(u, v, 19);
      if (n < .08) return scaled(c, .5);
      if (n > .95) return scaled(c, 1.3);
      return scaled(c, .78 + .3 * hash(u >> 1, v >> 1, 20) + .1 * n);
    };
  }
  /* A world-edge side: a jagged top band (grass, sand or snow) over the soil. */
  function side(biome) {
    const top = biome === 3 ? sand : biome === 4 ? snow : leaves(SIDE_TOP[biome] || SIDE_TOP[1]);
    const below = biome === 3 ? (u, v) => scaled(sand(u, v), v % 3 ? .84 : .74) : dirt;
    return (u, v) => v < 2 + (hash(u, 0, 21) > .5 ? 1 : 0) ? top(u, v) : below(u, v);
  }
  /* A cell's face: its owner colour with a one-texel bevel and a faint grain. */
  function cellFace(c) {
    return (u, v) => scaled(c, u === 0 || v === 0 ? 1.18 : u === N - 1 || v === N - 1 ? .78 : .95 + .1 * hash(u, v, 22));
  }
  function grain(u, v) {                         // ground detail, laid over the terrain colours
    const n = hash(u, v, 23);
    return n > .82 ? [255,255,255,30] : n < .18 ? [0,0,0,34] : [0,0,0,0];
  }

  const RECIPES = {
    stone: [16, 16, stone], mossy: [16, 16, mossy], deep: [16, 8, deep], bark: [16, 16, bark],
    logTop: [8, 8, logTop], sand: [16, 16, sand], snow: [16, 16, snow], dirt: [16, 16, dirt],
    lava: [16, 16, lava], grain: [16, 16, grain],
  };
  for (const biome of [1, 2, 3, 4]) {
    RECIPES['leaves' + biome] = [16, 16, leaves(LEAVES[biome])];
    RECIPES['side' + biome] = [16, 8, side(biome)];
  }
  function texture(w, h, paint, k, average) {
    const canvas = root.document.createElement('canvas');
    canvas.width = w; canvas.height = h;
    const ctx = canvas.getContext('2d'), image = ctx.createImageData(w, h), sum = [0, 0, 0];
    for (let v = 0; v < h; v++) for (let u = 0; u < w; u++) {
      const c = paint(u, v), j = (v * w + u) * 4;
      image.data[j] = clamp(c[0] * k); image.data[j + 1] = clamp(c[1] * k); image.data[j + 2] = clamp(c[2] * k);
      image.data[j + 3] = c.length > 3 ? c[3] : 255;
      sum[0] += c[0]; sum[1] += c[1]; sum[2] += c[2];
    }
    ctx.putImageData(image, 0, 0);
    if (average) for (let c = 0; c < 3; c++) average[c] = Math.round(sum[c] / (w * h));
    return canvas;
  }
  const materials = new Map();
  function build(key, w, h, paint) {
    let m = materials.get(key);
    if (!m) {
      m = {color: [0, 0, 0]};
      for (const face of ['top', 'left', 'right']) m[face] = texture(w, h, paint, SHADE[face], face === 'top' ? m.color : null);
      materials.set(key, m);
    }
    return m;
  }
  /* A named material ('stone', 'leaves2', 'side4', ...), built on first use. */
  function mat(name) {
    const recipe = RECIPES[name];
    if (!recipe) throw new Error('unknown material ' + name);
    return build(name, ...recipe);
  }
  const cellMat = color => build('cell' + color.join(','), N, N, cellFace(color));
  /* A plain colour, for animals, bridges and far-away boxes. */
  function flat(color) {
    const key = 'flat' + color.join(',');
    let m = materials.get(key);
    if (!m) materials.set(key, m = {color});
    return m;
  }
  const withTop = (m, top) => ({...m, top: top.top, color: top.color});

  function pattern(ctx, tex) {
    if (!tex.patterns) tex.patterns = new Map();
    let p = tex.patterns.get(ctx);
    if (!p) tex.patterns.set(ctx, p = ctx.createPattern(tex, 'repeat'));
    return p;
  }
  /* Map a texture onto a screen parallelogram: U and W are the screen vectors
     of one tile unit along the texture's u and v axes. World-aligned faces
     repeat the texture (u0, v0 in tiles); fitted faces stretch it once. */
  function face(ctx, tex, origin, U, W, u0, v0, w, h, fit) {
    if (fit) {
      ctx.setTransform(U[0] * w / tex.width, U[1] * w / tex.width, W[0] * h / tex.height, W[1] * h / tex.height, origin[0], origin[1]);
      ctx.drawImage(tex, 0, 0);
      return;
    }
    ctx.setTransform(U[0] / N, U[1] / N, W[0] / N, W[1] / N, origin[0], origin[1]);
    ctx.fillStyle = pattern(ctx, tex);
    ctx.fillRect(u0 * N, v0 * N, w * N, h * N);
  }
  function poly(ctx, points, color) {
    ctx.fillStyle = css(color); ctx.beginPath();
    ctx.moveTo(points[0][0], points[0][1]);
    for (let k = 1; k < points.length; k++) ctx.lineTo(points[k][0], points[k][1]);
    ctx.closePath(); ctx.fill();
  }
  /* A box over [x0,x1]x[y0,y1] from height h0 to h1, seen from +x+y: its
     left (y = y1), right (x = x1) and top faces. g = {at, a, b, z}.
     o.textured maps the material's pixels, o.fit stretches them over each
     face, o.outline adds a dark rim and lit front edges, o.faces picks faces. */
  function box(ctx, g, x0, y0, x1, y1, h0, h1, m, o) {
    const {at, a, b, z} = g, faces = (o && o.faces) || 'lrt';
    const T = at(x0, y0, h1), R = at(x1, y0, h1), B = at(x1, y1, h1), L = at(x0, y1, h1);
    const Rb = at(x1, y0, h0), Bb = at(x1, y1, h0), Lb = at(x0, y1, h0);
    if (o && o.textured && m.top) {
      const fit = !!o.fit;
      if (faces.includes('l')) face(ctx, m.left, fit ? L : at(0, y1, h1), [a, b], [0, z], x0, 0, x1 - x0, h1 - h0, fit);
      if (faces.includes('r')) face(ctx, m.right, fit ? B : at(x1, 0, h1), [a, -b], [0, z], -y1, 0, y1 - y0, h1 - h0, fit);
      if (faces.includes('t')) face(ctx, m.top, fit ? T : at(0, 0, h1), [a, b], [-a, b], x0, y0, x1 - x0, y1 - y0, fit);
      ctx.setTransform(1, 0, 0, 1, 0, 0);
    } else {
      if (faces.includes('l')) poly(ctx, [L, B, Bb, Lb], scaled(m.color, SHADE.left));
      if (faces.includes('r')) poly(ctx, [B, R, Rb, Bb], scaled(m.color, SHADE.right));
      if (faces.includes('t')) poly(ctx, [T, R, B, L], m.color);
    }
    if (!(o && o.outline)) return;
    ctx.lineWidth = 1; ctx.lineJoin = 'round';
    ctx.strokeStyle = 'rgba(14,12,20,.5)'; ctx.beginPath();
    ctx.moveTo(T[0], T[1]); for (const q of [R, Rb, Bb, Lb, L]) ctx.lineTo(q[0], q[1]); ctx.closePath(); ctx.stroke();
    ctx.strokeStyle = 'rgba(255,255,255,.2)'; ctx.beginPath();
    ctx.moveTo(L[0], L[1]); ctx.lineTo(B[0], B[1]); ctx.lineTo(R[0], R[1]); ctx.moveTo(B[0], B[1]); ctx.lineTo(Bb[0], Bb[1]); ctx.stroke();
  }

  /* Trees: spruces (stacked tiers) in forest and tundra, with snow on the
     tundra tiers; round oaks with a crown elsewhere. Heights vary a little. */
  function tree(ctx, g, x, y, biome, o) {
    const t = .18 * hash(x, y, 30), leaf = mat('leaves' + biome), wood = mat('bark');
    if (!o.detail) { box(ctx, g, x + .15, y + .15, x + .85, y + .85, 0, 1.3 + t, leaf); return; }
    const opts = {textured: o.textured, outline: o.outline};
    const tier = biome === 4 ? withTop(leaf, mat('snow')) : leaf;
    if (biome === 2 || biome === 4) {
      box(ctx, g, x + .4, y + .4, x + .6, y + .6, 0, .6, wood, opts);
      for (const [inset, h0, h1] of [[.06, .45, .9], [.2, .9, 1.3], [.32, 1.3, 1.65], [.43, 1.65, 1.9]])
        box(ctx, g, x + inset, y + inset, x + 1 - inset, y + 1 - inset, h0 + t, h1 + t, tier, opts);
    } else {
      box(ctx, g, x + .38, y + .38, x + .62, y + .62, 0, .9 + t, wood, opts);
      box(ctx, g, x + .04, y + .04, x + .96, y + .96, .75 + t, 1.45 + t, leaf, opts);
      box(ctx, g, x + .24, y + .24, x + .76, y + .76, 1.45 + t, 1.72 + t, leaf, opts);
    }
  }
  /* Stone is a full block, snow-capped on the tundra and sometimes mossy in
     green land; sand is a half slab. Neighbours merge into cliffs and beds. */
  function block(ctx, g, x, y, kind, biome, o) {
    const opts = {textured: o.textured, outline: o.outline};
    if (kind === 1) tree(ctx, g, x, y, biome, o);
    else if (kind === 2) {
      let m = (biome === 1 || biome === 2) && hash(x, y, 31) > .55 ? mat('mossy') : mat('stone');
      if (biome === 4) m = withTop(m, mat('snow'));
      box(ctx, g, x, y, x + 1, y + 1, 0, 1, m, opts);
    } else if (kind === 3) box(ctx, g, x, y, x + 1, y + 1, 0, .5, mat('sand'), opts);
  }
  const TOPS_2D = {1: 'logTop', 2: 'stone', 3: 'sand'};
  /* 2D close-up: the block's top texture over its square (px, py, size). */
  function tile2d(ctx, kind, px, py, size, x, y) {
    const name = TOPS_2D[kind];
    if (!name) return;
    const tex = mat(name).top, s = Math.min(N, tex.width);
    ctx.drawImage(tex, (x % (tex.width / s)) * s, (y % (tex.height / s)) * s, s, s, px, py, size, size);
  }

  V.Pixels = {N, hash, mix, scaled, css, mat, cellMat, flat, pattern, box, block, tile2d};
})(typeof window === 'undefined' ? globalThis : window);

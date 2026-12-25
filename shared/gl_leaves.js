/* A picture of leaves for the models of gl_nature.js. Load after gl_sculpt.js.
 *
 * A crown of single leaves would take thousands of faces. Instead a few cards
 * carry one picture each: a clump of leaves, a branch of spruce, the frond of a
 * palm, a clump of small round leaves. The four stand in the quarters of one
 * image: how much a leaf covers (r), how bright it is (g) and which way it
 * leans (b). Everything is painted here, so there is no image file to load.
 * Pure data: runs without a browser.
 */
(function (root) {
  'use strict';
  const V = root.CellWorldView;
  if (!V || !V.GL || !V.GL.random) return;
  const {random} = V.GL, SIDE = 128, CLUMP = 0, SPRUCE = 1, FROND = 2, ROUND = 3;

  class Sheet {
    constructor() { this.size = SIDE * 2; this.data = new Uint8Array(this.size * this.size * 4); for (let i = 0; i < this.data.length; i += 4) { this.data[i + 1] = 150; this.data[i + 2] = 128; this.data[i + 3] = 255; } }
    /* A leaf in one quarter, from (x, y) at an angle; lengths are parts of its side.
       tone: how bright; lean: -1..1; saw: teeth along the edge, for needles. It
       throws a soft shadow on the leaves below. */
    leaf(quarter, x, y, angle, length, width, {tone = 1, lean = 0, saw = 0, point = .8, rib = .12} = {}) {
      const S = SIDE, left = (quarter & 1) * S, top = (quarter >> 1) * S, c = Math.cos(angle), s = Math.sin(angle), reach = length * S, wide = width * S, soft = 3.5;
      const ends = [0, 1].map(u => [x * S + c * reach * u, y * S + s * reach * u]), pad = wide + soft + 1;
      const from = k => Math.max(1, Math.floor(Math.min(ends[0][k], ends[1][k]) - pad)), to = k => Math.min(S - 2, Math.ceil(Math.max(ends[0][k], ends[1][k]) + pad));
      for (let j = from(1); j <= to(1); j++) for (let i = from(0); i <= to(0); i++) {
        const dx = i + .5 - x * S, dy = j + .5 - y * S, u = (dx * c + dy * s) / reach, v = -dx * s + dy * c;
        const part = Math.max(0, Math.min(1, u)), teeth = saw ? 1 - .5 * ((part * saw + Math.abs(v) / wide * .8) % 1) : 1;
        const half = wide * Math.pow(Math.sin(Math.PI * Math.pow(part, point)), .8) * teeth, over = Math.max(0, -u, u - 1) * reach, away = Math.hypot(Math.max(0, Math.abs(v) - half), over);
        if (away > soft) continue;
        const at = ((top + j) * this.size + left + i) * 4, d = this.data, cover = Math.max(0, Math.min(1, half - Math.abs(v) + .5 - over));
        d[at + 1] *= 1 - .42 * (1 - away / soft) * (1 - cover);
        if (!cover) continue;
        const bright = 178 * tone * (.80 + .32 * part) * (v > 0 ? 1.07 : .95) * (1 + rib * Math.exp(-v * v / 1.4));
        d[at] = Math.max(d[at], 255 * cover);
        d[at + 1] += (Math.min(255, bright) - d[at + 1]) * cover;
        d[at + 2] += (128 + 110 * Math.max(-1, Math.min(1, lean + v / wide * .35)) - d[at + 2]) * cover;
      }
    }
  }
  /* Leaves around a middle, the outer ones below. rings: [how many, how far out, length, width]. */
  function *clump(sheet, quarter, rings, seed, look) {
    const next = random(seed);
    for (const [count, out, length, width] of rings) { for (let k = 0; k < count; k++) {
      if (k % 6 === 0) yield;
      const a = (k + (next() - .5) * .7) / count * Math.PI * 2 + out * 9, r = out * (.85 + .3 * next()), size = .82 + .36 * next();
      sheet.leaf(quarter, .5 + Math.cos(a) * r, .5 + Math.sin(a) * r, a + (next() - .5) * 1.1, length * size, width * size, {tone: .74 + .5 * next(), lean: next() * 2 - 1, ...look});
    } }
  }
  /* Paint the four in small steps; the generator returns the sheet. */
  function *leaves() {
    const sheet = new Sheet(), next = random(12);
    yield* clump(sheet, CLUMP, [[17, .245, .195, .058], [15, .19, .19, .058], [12, .115, .19, .056], [8, .04, .19, .055], [3, .01, .13, .046]], 3, {});
    yield* clump(sheet, ROUND, [[21, .30, .125, .054], [19, .24, .125, .055], [15, .16, .125, .053], [9, .08, .12, .052], [4, .01, .11, .05]], 8, {point: 1, rib: .08});
    // A branch along the x axis with twigs on both sides, the longest near its foot.
    for (let k = 15; k >= 0; k--) { if (k % 4 === 3) yield; for (const side of [1, -1]) {
      const u = .05 + k * .054 + (next() - .5) * .012, long = (.46 * Math.pow(1 - u, .75) + .05) * Math.min(1, .45 + u * 4) * (.88 + .24 * next());
      sheet.leaf(SPRUCE, u, .5, side * (.98 - .35 * u) + (next() - .5) * .12, Math.min(long, (.97 - u) * 1.35), .036, {tone: .72 + .34 * next(), lean: side * .5, saw: 9, point: .7, rib: .1});
    } }
    sheet.leaf(SPRUCE, .01, .5, 0, .95, .030, {tone: 1, saw: 16, point: .55});
    for (let k = 25; k >= 0; k--) { if (k % 5 === 0) yield; for (const side of [1, -1]) {
      const u = .06 + k * .034, long = .44 * Math.pow(Math.sin(Math.PI * Math.min(1, .16 + u * .82)), .55), turn = 1.15 - .72 * u;
      sheet.leaf(FROND, u, .5, side * turn + (next() - .5) * .07, Math.min(long, (.97 - u) / Math.cos(turn)), .0165, {tone: .8 + .32 * next(), lean: side * .55 + (next() - .5) * .3, point: .6, rib: .1});
    } }
    sheet.leaf(FROND, .0, .5, 0, .96, .012, {tone: 1.15, point: .3, rib: 0});
    return sheet;
  }
  /* Where a corner of a card lies in a picture, u and v in quarters, 0 to 4: a number of 2 or
     more in the place where other models keep how much a leaf trembles. */
  const corner = (picture, u, v) => 2 + picture * 25 + u * 5 + v;
  Object.assign(V.GL, {leaves, corner, CLUMP, SPRUCE, FROND, ROUND});
})(typeof window === 'undefined' ? globalThis : window);

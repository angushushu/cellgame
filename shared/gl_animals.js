/* Rabbit, deer and wolf, sculpted from soft shapes. Load after gl_sculpt.js.
 *
 * Every animal faces +x, stands on y = 0 and has the same skeleton. A leg has
 * two bones; the shader puts its foot on the ground and bends the joint to fit
 * (ANIMAL_VS in gl_shaders.js), so the pose given here is the one at rest.
 * In place of a tint every point has the length of its hair.
 * Pure data: runs without a browser.
 */
(function (root) {
  'use strict';
  const V = root.CellWorldView;
  if (!V || !V.GL || !V.GL.Clay) return;
  const {Clay, Mesh, linear, skin, soft, blend, finish} = V.GL;
  const BONE = {body: 0, chest: 1, neck: 2, head: 3, legs: 4, tail: 12, ears: 13, tip: 14}, BONES = 15;
  // Legs in order: front left, front right, back left, back right; each an upper and a lower bone.
  const leg = (back, side) => BONE.legs + (back ? 4 : 0) + (side > 0 ? 2 : 0);
  const INK = linear([20, 18, 22]), SHINE = [2.6, 2.6, 2.6], part = bone => ({part: skin(bone)});

  /* An eye set into the skin at x, y; it bulges a little. */
  function eye(m, clay, x, y, side, r, iris) {
    const at = clay.side(x, y, side), head = {...part(BONE.head), smooth: true}, ball = (dx, dy, dz, k, color, detail) => m.blob([at[0] + r * dx, at[1] + r * dy, at[2] + side * r * dz], [r * k, r * k * 1.08, r * k * .8], color, {...head, detail});
    ball(0, 0, -.35, 1, iris || INK, 2);
    if (iris) ball(.18, 0, .12, .56, INK, 1);
    ball(.34, .42, .28, .3, SHINE, 1);
  }
  /* A bent horn through points [x, y, z, radius], smooth around. */
  function horn(m, points, color, bone) {
    const sides = 6, ring = k => {
      const a = points[Math.max(0, k - 1)], b = points[Math.min(points.length - 1, k + 1)], d = [b[0] - a[0], b[1] - a[1], b[2] - a[2]], l = Math.hypot(...d), t = d.map(v => v / l);
      const u = [t[1], -t[0], 0], ul = Math.hypot(...u) || 1, x = u.map(v => v / ul), y = [t[1] * x[2] - t[2] * x[1], t[2] * x[0] - t[0] * x[2], t[0] * x[1] - t[1] * x[0]];
      return i => { const c = Math.cos(i / sides * 2 * Math.PI), s = Math.sin(i / sides * 2 * Math.PI), n = [0, 1, 2].map(q => x[q] * c + y[q] * s); return [points[k].slice(0, 3).map((v, q) => v + n[q] * points[k][3]), n]; };
    };
    for (let k = 0; k + 1 < points.length; k++) for (let i = 0; i < sides; i++) {
      const [a, b, c, d] = [ring(k)(i), ring(k)(i + 1), ring(k + 1)(i + 1), ring(k + 1)(i)];
      m.quad(a[0], d[0], c[0], b[0], color, part(bone), [a[1], d[1], c[1], b[1]]);
    }
  }
  /* pivots: where each bone turns; feet: where the soles rest. */
  const skeleton = joints => {
    const pivots = Array.from({length: BONES}, () => [0, 0, 0]), feet = [];
    for (const name of ['body', 'chest', 'neck', 'head', 'tail', 'ears', 'tip']) pivots[BONE[name]] = joints[name];
    for (const back of [false, true]) for (const side of [-1, 1]) {
      const [hip, knee, foot] = back ? joints.back : joints.front, at = leg(back, side), z = joints.wide * side;
      pivots[at] = [...hip, z]; pivots[at + 1] = [...knee, z]; feet.push([...foot, z]);
    }
    return {pivots, feet};
  };

  function *rabbit(step) {
    const coat = linear([196, 170, 138]), back = linear([158, 128, 98]), pale = linear([246, 238, 226]), pink = linear([232, 164, 158]);
    const c = new Clay(.0125), B = BONE, neck = {color: coat, bone: B.neck}, head = {color: coat, bone: B.head};
    c.ball([-.05, .165, 0], [.165, .12, .108], {color: coat}).ball([-.125, .175, 0], [.115, .125, .108], {color: coat});
    c.ball([.075, .165, 0], [.085, .1, .08], {color: coat, bone: B.chest}).ball([.105, .13, 0], [.05, .07, .056], {color: pale, bone: B.chest});
    c.limb([.09, .2, 0], [.14, .255, 0], .068, .056, neck);
    c.ball([.17, .292, 0], [.082, .072, .064], head).ball([.232, .268, 0], [.036, .032, .036], {color: pale, bone: B.head});
    c.both(s => {
      c.ball([.2, .272, s * .034], [.042, .036, .03], head);
      c.limb([.128, .335, s * .03], [.092, .45, s * .046], .019, .03, {color: coat, bone: B.ears, flat: .66}).limb([.092, .45, s * .046], [.064, .56, s * .054], .03, .014, {color: back, bone: B.ears, flat: .66});
      const f = leg(false, s), h = leg(true, s);
      c.limb([.09, .15, s * .05], [.082, .075, s * .052], .036, .025, {color: coat, bone: f}).limb([.082, .075, s * .052], [.112, .026, s * .052], .021, .02, {color: coat, bone: f + 1}).ball([.128, .018, s * .052], [.032, .017, .02], {color: pale, bone: f + 1});
      c.ball([-.1, .13, s * .08], [.098, .094, .05], {color: coat, bone: h}).limb([-.13, .09, s * .08], [-.155, .042, s * .08], .04, .026, {color: coat, bone: h});
      c.limb([-.155, .036, s * .08], [-.045, .022, s * .08], .026, .022, {color: pale, bone: h + 1});
    });
    c.ball([-.238, .2, 0], [.05, .052, .05], {color: [1, 1, 1].map(v => v * .95), bone: B.tail});
    const paint = (p, n, color, on) => {
      const trunk = on(B.body, B.chest, B.neck, leg(true, 1), leg(true, -1)), face = on(B.head), under = soft(-.2, -.75, n[1]);
      let out = blend(color, back, (.75 * trunk * soft(.16, .27, p[1]) + .5 * face) * soft(.2, .9, n[1]));
      out = blend(out, pale, under * (trunk + face));
      return blend(out, pink, on(B.ears) * soft(.25, .7, n[0]) * soft(.35, .39, p[1]) * (1 - soft(.5, .535, p[1])));      // the inside of an ear looks forwards
    };
    const m = yield* c.carving(step, {paint, shade: p => .72 + .28 * soft(0, .12, p[1]), fur: (p, n, on) => .013 - .009 * on(B.head) - .01 * on(B.ears) + .012 * on(B.tail) - .006 * soft(.07, .02, p[1])});
    m.blob([.267, .278, 0], [.011, .009, .013], pink, {...part(B.head), detail: 1, smooth: true});
    c.both(s => eye(m, c, .2, .308, s, .021));
    return {mesh: m.build(), stride: .62, ...skeleton({body: [-.1, .12, 0], chest: [.02, .16, 0], neck: [.08, .2, 0], head: [.14, .262, 0], tail: [-.2, .19, 0], tip: [-.23, .2, 0], ears: [.125, .34, 0],
      front: [[.09, .15], [.078, .075], [.115, .005]], back: [[-.09, .13], [-.155, .04], [-.06, .005]], wide: .06})};
  }

  function *deer(step) {
    const coat = linear([188, 118, 66]), back = linear([140, 82, 46]), pale = linear([244, 224, 196]), sock = linear([92, 60, 42]), hoof = linear([46, 36, 34]), bone = linear([222, 200, 164]);
    const c = new Clay(.017), B = BONE, chest = {color: coat, bone: B.chest}, neck = {color: coat, bone: B.neck}, head = {color: coat, bone: B.head};
    c.ball([-.04, .565, 0], [.2, .108, .092], {color: coat}).ball([-.19, .585, 0], [.115, .118, .092], {color: coat});
    c.ball([.13, .57, 0], [.125, .13, .092], chest).ball([.2, .585, 0], [.07, .095, .066], chest);
    c.limb([.19, .62, 0], [.275, .76, 0], .076, .052, neck).limb([.275, .76, 0], [.322, .885, 0], .05, .043, neck);
    c.ball([.338, .915, 0], [.066, .054, .048], head).limb([.375, .905, 0], [.462, .868, 0], .036, .024, head).ball([.345, .888, 0], [.05, .036, .04], head);
    c.both(s => {
      c.ball([.292, .952, s * .092], [.062, .012, .03], {color: coat, bone: B.ears, along: [-.25, .42, s]});
      const f = leg(false, s), h = leg(true, s), z = s * .06;
      c.limb([.16, .57, z], [.17, .42, z], .062, .034, {color: coat, bone: f}).limb([.17, .42, z], [.192, .275, z], .032, .021, {color: coat, bone: f});
      c.limb([.192, .275, z], [.18, .075, z], .02, .0145, {color: coat, bone: f + 1}).limb([.178, .07, z], [.19, .038, z], .009, .009, {color: sock, bone: f + 1}).limb([.193, .026, z], [.2, .008, z], .011, .017, {color: hoof, bone: f + 1});
      c.ball([-.185, .53, s * .052], [.092, .13, .05], {color: coat, bone: h}).limb([-.165, .47, z], [-.225, .345, z], .056, .028, {color: coat, bone: h}).limb([-.225, .345, z], [-.262, .275, z], .027, .022, {color: coat, bone: h});
      c.limb([-.262, .275, z], [-.226, .075, z], .021, .0155, {color: coat, bone: h + 1}).limb([-.226, .07, z], [-.214, .038, z], .009, .009, {color: sock, bone: h + 1}).limb([-.211, .026, z], [-.204, .008, z], .011, .017, {color: hoof, bone: h + 1});
    });
    c.limb([-.292, .65, 0], [-.338, .585, 0], .026, .03, {color: coat, bone: B.tail});
    const paint = (p, n, color, on) => {
      // Dark along the spine, pale below, at the throat and around the tail; the dots are in the shader.
      const head = on(B.head), neck = on(B.neck, B.chest), trunk = 1 - head - on(B.ears, B.tail, B.neck), shin = on(...[-1, 1].flatMap(s => [leg(false, s) + 1, leg(true, s) + 1]));
      let out = blend(color, back, .8 * trunk * soft(.35, .95, n[1]) * soft(.56, .66, p[1]));
      out = blend(out, pale, trunk * soft(.42, .46, p[1]) * soft(-.35, -.8, n[1]));
      out = blend(out, pale, trunk * soft(-.265, -.295, p[0]) * soft(-.35, -.8, n[0]) * .9);
      out = blend(out, pale, .92 * neck * soft(.3, .85, n[0]) * soft(.35, -.2, n[1]) * soft(.48, .54, p[1]));
      out = blend(out, pale, head * soft(-.2, -.75, n[1])); out = blend(out, back, .7 * head * soft(.4, .9, n[1]) * soft(.4, .35, p[0])); out = blend(out, sock, .7 * head * soft(.43, .465, p[0]) * soft(-.4, .2, n[1]));
      out = blend(out, pale, .8 * on(B.ears) * soft(.2, .7, n[0]));
      out = blend(blend(out, back, on(B.tail) * soft(.2, .7, n[1])), [.95, .92, .88], on(B.tail) * soft(.1, -.5, n[1]));
      return blend(out, pale, .35 * shin * soft(0, -.8, n[0]));
    };
    const m = yield* c.carving(step, {paint, shade: p => .8 + .2 * soft(0, .3, p[1]), fur: (p, n, on) => .0075 - .0045 * on(B.head) - .004 * soft(.32, .2, p[1]) + .012 * on(B.tail)});
    m.blob([.478, .872, 0], [.0165, .0145, .018], INK, {...part(B.head), detail: 1, smooth: true});
    c.both(s => {
      eye(m, c, .368, .925, s, .018);
      const at = (x, y, z, r) => [x, y, s * z, r];
      horn(m, [at(.318, .955, .024, .0135), at(.292, 1.01, .052, .0125), at(.262, 1.08, .098, .0115), at(.268, 1.155, .13, .0095), at(.31, 1.215, .138, .003)], bone, B.head);
      horn(m, [at(.296, 1.0, .047, .0105), at(.335, 1.035, .058, .008), at(.372, 1.085, .06, .002)], bone, B.head);
      horn(m, [at(.262, 1.08, .098, .0095), at(.226, 1.13, .12, .007), at(.212, 1.19, .125, .002)], bone, B.head);
    });
    return {mesh: m.build(), stride: .6, ...skeleton({body: [-.18, .56, 0], chest: [.02, .58, 0], neck: [.19, .63, 0], head: [.318, .895, 0], tail: [-.285, .65, 0], tip: [-.32, .6, 0], ears: [.318, .94, 0],
      front: [[.16, .555], [.194, .275], [.19, 0]], back: [[-.185, .545], [-.262, .275], [-.212, 0]], wide: .06})};
  }

  function *wolf(step) {
    const coat = linear([146, 144, 150]), back = linear([58, 58, 70]), pale = linear([222, 216, 206]), sand = linear([166, 150, 134]), pink = linear([196, 150, 142]);
    const c = new Clay(.0155), B = BONE, chest = {color: coat, bone: B.chest}, neck = {color: coat, bone: B.neck}, head = {color: coat, bone: B.head};
    c.ball([-.06, .455, 0], [.19, .098, .082], {color: coat}).ball([-.2, .465, 0], [.105, .108, .085], {color: coat});
    c.ball([.12, .45, 0], [.135, .142, .1], chest).ball([.17, .51, 0], [.105, .115, .1], chest).ball([.225, .455, 0], [.055, .1, .068], {color: pale, bone: B.chest});
    c.limb([.19, .53, 0], [.3, .635, 0], .108, .082, neck).ball([.262, .53, 0], [.062, .1, .075], {color: pale, bone: B.neck}).limb([.27, .5, 0], [.262, .375, 0], .05, .004, {color: pale, bone: B.chest}).limb([.2, .68, 0], [.12, .655, 0], .05, .004, {color: back, bone: B.neck});
    c.ball([.345, .668, 0], [.08, .066, .066], head).limb([.39, .652, 0], [.482, .634, 0], .038, .025, {color: sand, bone: B.head}).limb([.38, .628, 0], [.462, .614, 0], .03, .019, {color: pale, bone: B.head});
    c.both(s => {
      c.ball([.328, .637, s * .054], [.05, .056, .034], {color: pale, bone: B.head});
      // Fur in tufts: whiskers of the cheek, the ruff, elbows and breeches.
      for (const [from, to, r, bone, color] of [[[.31, .66, .06], [.245, .655, .098], .03, B.head, pale], [[.31, .625, .056], [.25, .59, .096], .032, B.head, pale], [[.33, .6, .04], [.285, .545, .072], .028, B.head, pale],
        [[.24, .64, .05], [.16, .65, .075], .038, B.neck, coat], [[.23, .58, .07], [.15, .565, .108], .042, B.neck, coat], [[.25, .53, .05], [.2, .465, .092], .04, B.neck, coat], [[.12, .53, .06], [.03, .515, .098], .042, B.chest, coat],
        [[.13, .38, .055], [.075, .325, .07], .03, B.chest, coat], [[-.22, .4, .055], [-.285, .345, .07], .034, leg(true, s), coat]])
        c.limb([from[0], from[1], s * from[2]], [to[0], to[1], s * to[2]], r, .004, {color, bone});
      c.limb([.318, .72, s * .04], [.297, .81, s * .056], .034, .007, {color: back, bone: B.ears, flat: .62});
      const f = leg(false, s), h = leg(true, s), z = s * .062;
      c.limb([.14, .44, z], [.142, .32, z], .062, .038, {color: coat, bone: f}).limb([.142, .32, z], [.176, .215, z], .037, .026, {color: coat, bone: f});
      c.limb([.176, .215, z], [.162, .055, z], .025, .021, {color: pale, bone: f + 1}).ball([.178, .022, z], [.038, .022, .028], {color: pale, bone: f + 1});
      c.ball([-.19, .41, s * .05], [.092, .118, .05], {color: coat, bone: h}).limb([-.165, .35, z], [-.235, .235, z], .05, .027, {color: coat, bone: h}).limb([-.235, .235, z], [-.258, .205, z], .027, .024, {color: coat, bone: h});
      c.limb([-.258, .205, z], [-.222, .055, z], .023, .02, {color: pale, bone: h + 1}).ball([-.202, .022, z], [.038, .022, .027], {color: pale, bone: h + 1});
    });
    c.limb([-.28, .5, 0], [-.37, .425, 0], .036, .058, {color: coat, bone: B.tail}).limb([-.37, .425, 0], [-.44, .33, 0], .06, .054, {color: coat, bone: B.tip}).limb([-.44, .33, 0], [-.485, .215, 0], .05, .006, {color: back, bone: B.tip});
    c.limb([-.36, .4, 0], [-.375, .3, 0], .045, .004, {color: pale, bone: B.tip}).limb([-.41, .43, 0], [-.49, .365, 0], .04, .004, {color: coat, bone: B.tip}).limb([-.42, .34, 0], [-.425, .235, 0], .042, .004, {color: pale, bone: B.tip});
    const paint = (p, n, color, on) => {
      const head = on(B.head), neck = on(B.neck), trunk = on(B.body, B.chest, B.neck), thigh = on(leg(true, 1), leg(true, -1)), tail = on(B.tail, B.tip);
      let out = blend(blend(color, back, .9 * trunk * soft(.3, .8, n[1]) * soft(.47, .54, p[1])), pale, trunk * soft(-.3, -.75, n[1]));
      out = blend(out, pale, .8 * neck * soft(.35, .75, n[0]) * soft(.1, -.3, n[1]));
      // A mask: dark forehead, pale brows and cheeks, dark bridge of the nose.
      out = blend(out, back, .75 * head * soft(.35, .8, n[1]) * soft(.42, .36, p[0])); out = blend(out, back, .55 * head * soft(.5, .9, n[1]) * soft(.4, .44, p[0]));
      out = blend(out, pink, .8 * on(B.ears) * soft(.35, .75, n[0]) * soft(.725, .745, p[1]) * soft(.8, .775, p[1]));
      out = blend(blend(out, back, .8 * tail * soft(.2, .8, n[1])), pale, .5 * tail * soft(-.2, -.7, n[1]));
      return blend(out, pale, .5 * thigh * soft(.32, .22, p[1]));
    };
    const m = yield* c.carving(step, {paint, shade: p => .78 + .22 * soft(0, .25, p[1]), fur: (p, n, on) => .017 + .013 * on(B.neck) + .014 * on(B.tail, B.tip) - .0115 * on(B.head) - .013 * on(B.ears) - .011 * soft(.3, .2, p[1]) * (1 - on(B.tail, B.tip))});
    m.blob([.505, .643, 0], [.0195, .016, .021], INK, {...part(B.head), detail: 1, smooth: true});
    c.both(s => eye(m, c, .396, .69, s, .0165, linear([250, 186, 60])));
    return {mesh: m.build(), stride: .56, ...skeleton({body: [-.18, .45, 0], chest: [.0, .47, 0], neck: [.18, .53, 0], head: [.315, .655, 0], tail: [-.265, .505, 0], tip: [-.37, .425, 0], ears: [.315, .72, 0],
      front: [[.14, .44], [.178, .215], [.17, 0]], back: [[-.185, .42], [-.258, .205], [-.206, 0]], wide: .062})};
  }

  const KINDS = {1: [rabbit, .0145, .036], 2: [deer, .0165, .044], 3: [wolf, .0165, .046]};
  /* {1: rabbit, 2: deer, 3: wolf}, cut from a coarse grid: quick, and all that a wide view needs. */
  const animals = () => Object.fromEntries(Object.entries(KINDS).map(([kind, [make, , coarse]]) => [kind, finish(make(coarse))]));
  /* One animal for a close look, made in small steps. */
  const fineAnimal = kind => KINDS[kind][0](KINDS[kind][1]);
  Object.assign(V.GL, {animals, fineAnimal, BONE, BONES});
})(typeof window === 'undefined' ? globalThis : window);

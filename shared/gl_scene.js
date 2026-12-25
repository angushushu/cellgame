/* What lives in the world, and what just happened to it. Load after gl_terrain.js.
 * Pure data: runs without a browser.
 *
 * The page receives the state of the world once per tick, not how it came about.
 * Scene compares two states and works out who moved, was born, fought or died:
 * from the events the game reports, from bodies that kept their number, and
 * from the neighbours of a new cell. The result is one instance per cell and
 * animal with the start and the end of its movement; the shaders play it.
 */
(function (root) {
  'use strict';
  const V = root.CellWorldView;
  if (!V || !V.GL || !V.GL.Props) return;
  const {Terrain, Props, linear, hash, LONG_AGO} = V.GL;
  const FLOATS = 16, REST = 0, MOVE = 1, BIRTH = 2, STRIKE = 3, DYING = 4, EAT = 5, STRUCK = 6;
  const ARMOURED = 1, OWN = 2, LEADER = 4, NECK = 8;
  const TOWARDS_VIEWER = Math.PI / 4;
  const MAX_PARTICLES = 2048, MAX_RINGS = 256, MAX_BURSTS = 90, MAX_PRINTS = 1500;   // bursts per tick
  const PRINTS_LAST = {3: 26, 4: 60};        // seconds a track stays in sand and in snow; grass only bows
  const BONDS = [[-1, -1], [0, -1], [1, -1], [-1, 0], [1, 0], [-1, 1], [0, 1], [1, 1]];
  const LEAF_GREEN = linear([130, 220, 90]), BERRY_RED = linear([240, 80, 130]), TEAL = linear([80, 230, 205]), SPARK = linear([255, 176, 70]);
  const DEBRIS = {1: linear([140, 102, 74]), 2: linear([150, 154, 164]), 3: linear([228, 200, 142])};

  class List {
    constructor() { this.data = new Float32Array(FLOATS * 64); this.count = 0; this.version = 0; }
    reset() { this.count = 0; this.version++; }
    push(...values) {
      const at = this.count * FLOATS;
      if (at + FLOATS > this.data.length) { const more = new Float32Array(this.data.length * 2); more.set(this.data); this.data = more; }
      this.data.set(values, at); this.count++;
    }
  }
  /* A fixed ring of short-lived things; new ones replace the oldest. */
  class Pool {
    constructor(size) { this.size = size; this.data = new Float32Array(size * FLOATS); this.next = 0; this.version = 0; this.until = 0; this.data.fill(-1000); }
    push(until, ...values) { this.data.set(values, this.next * FLOATS); this.next = (this.next + 1) % this.size; this.version++; this.until = Math.max(this.until, until); }
  }

  class Scene {
    constructor(width, height) {
      this.width = width; this.height = height;
      this.terrain = new Terrain(width, height); this.props = new Props(width, height);
      this.cells = new List(); this.necks = new List(); this.animals = {1: new List(), 2: new List(), 3: new List()};
      this.particles = new Pool(MAX_PARTICLES); this.rings = new Pool(MAX_RINGS); this.prints = new Pool(MAX_PRINTS);
      this.poses = new Map(); this.animalPoses = new Map();
      this.data = null; this.updatedAt = 0; this.interval = 1; this.settled = 0; this.random = V.GL.random(1234);
    }
    /* now: seconds. animate false shows the new state without movement. */
    update(d, events, now, animate, colorOf) {
      const last = this.data, moving = animate && !!last, gap = now - this.updatedAt;
      if (last && gap > .03) this.interval = this.interval * .5 + Math.min(4, gap) * .5;
      this.span = Math.max(.16, Math.min(.62, this.interval * .92));
      this.bursts = 0;
      const land = this.terrain.update(d, now), props = this.props.update(d, now, moving);
      if (moving) for (const [x, y, kind] of this.props.broken.slice(0, 24)) this.burst(x + .5, y + .5, .4, 12, DEBRIS[kind], {speed: 1.5, up: 2.4, size: .075, gravity: 8, life: .9}, now);
      if (moving) for (const [x, y, kind] of this.props.pushed.slice(0, 40)) this.burst(x + .5, y + .5, .05, 5, DEBRIS[kind], {speed: .7, up: .7, size: .05, gravity: 2.4, life: .6}, now);
      this.trackCells(d, last, moving ? events || [] : [], now, moving, colorOf);
      this.trackAnimals(d, last, now, moving);
      this.data = d; this.updatedAt = now; this.settled = now + this.span + .8;
      return {...land, ...props};
    }
    /* Where a cell is drawn right now, so that an early update never makes it jump. */
    shown(pose, now) {
      if (pose.kind !== MOVE && pose.kind !== BIRTH) return [pose.tx, pose.ty];
      const t = Math.max(0, Math.min(1, (now - pose.start) / pose.span)), k = pose.kind === MOVE ? t * t * (3 - 2 * t) : 1 - Math.pow(1 - t, 3);
      return [pose.fx + (pose.tx - pose.fx) * k, pose.fy + (pose.ty - pose.fy) * k];
    }
    /* Bodies that kept their number and size but not their place: number -> [dx, dy]. */
    shifts(before, after, W) {
      const measure = (owners, bodies) => {
        const all = new Map();
        for (let i = 0; i < owners.length; i++) {
          if (owners[i] <= 0 || !bodies[i]) continue;
          const x = i % W, y = (i - x) / W, m = all.get(bodies[i]);
          if (!m) all.set(bodies[i], {n: 1, x, y, sx: x, sy: y});
          else { m.n++; m.x = Math.min(m.x, x); m.y = Math.min(m.y, y); m.sx += x; m.sy += y; }
        }
        return all;
      };
      const out = new Map();
      if (!before.organisms || !after.organisms) return out;
      const old = measure(before.owners, before.organisms);
      for (const [id, m] of measure(after.owners, after.organisms)) {
        const o = old.get(id);
        if (!o || o.n !== m.n) continue;
        const dx = m.x - o.x, dy = m.y - o.y;
        if ((dx || dy) && Math.abs(dx) <= 2 && Math.abs(dy) <= 2 && m.sx - o.sx === dx * m.n && m.sy - o.sy === dy * m.n) out.set(id, [dx, dy]);
      }
      return out;
    }
    trackCells(d, last, events, now, moving, colorOf) {
      const W = this.width, H = this.height, poses = new Map(), left = new Set(), from = new Map(), acts = new Map();
      const at = (x, y) => y * W + x, visible = i => !d.seen || d.seen[i] === 1;
      for (const [kind, x, y, tx, ty] of events) {
        if ((kind === 'move' || kind === 'birth') && (x !== tx || y !== ty)) from.set(at(tx, ty), [at(x, y), kind]);
        else if (kind === 'attack') { acts.set(at(x, y), [STRIKE, tx, ty]); if (x !== tx || y !== ty) acts.set(at(tx, ty), [STRUCK, tx, ty]); }
        else if (kind === 'eat') acts.set(at(x, y), [EAT, x, y]);
        this.eventEffect(kind, x, y, tx, ty, now, d);
      }
      const shifts = moving ? this.shifts(last, d, W) : new Map(), full = this.fullness(d);
      for (let i = 0; i < d.owners.length; i++) {
        const owner = d.owners[i];
        if (owner <= 0 || (d.seen && !d.seen[i])) continue;
        const x = i % W, y = (i - x) / W, body = d.organisms ? d.organisms[i] : 0, tx = x + .5, ty = y + .5;
        let pose = {fx: tx, fy: ty, tx, ty, start: LONG_AGO, span: .1, kind: REST, face: TOWARDS_VIEWER, bonds: d.bonds ? d.bonds[i] : 0, before: 0};
        pose.before = pose.bonds;
        if (moving && visible(i)) {
          const shift = shifts.get(body), told = from.get(i);
          let source = -1, kind = MOVE;
          if (told && last.owners[told[0]] === owner) { source = told[0]; if (told[1] === 'birth') kind = BIRTH; }
          else if (shift && last.owners[at(x - shift[0], y - shift[1])] === owner) source = at(x - shift[0], y - shift[1]);
          else if (last.owners[i] === owner) source = i;
          if (source < 0) { source = this.parentOf(last, x, y, owner, body); kind = BIRTH; }
          const old = source >= 0 ? this.poses.get(source) : null;
          if (source === i && old) {
            left.add(i); pose.face = old.face; pose.before = old.bonds;
            const act = acts.get(i);
            if (act && act[0] === STRIKE) { Object.assign(pose, {fx: act[1] + .5, fy: act[2] + .5, kind: STRIKE}); if (act[1] !== x || act[2] !== y) pose.face = Math.atan2(act[2] - y, act[1] - x); }
            else if (act) pose.kind = act[0];
            else if (old.bonds !== pose.bonds) pose.kind = REST;
            else if (now < old.start + old.span) { pose = {...old, bonds: pose.bonds, before: pose.bonds}; poses.set(i, pose); continue; }
            pose.start = now; pose.span = pose.kind === EAT ? .5 : Math.min(.45, this.span);
          } else {
            const [sx, sy] = old ? this.shown(old, now) : [tx, ty];
            if (kind === MOVE) this.print(d, sx, sy, tx, ty, now, this.span, 0);
            Object.assign(pose, {fx: sx, fy: sy, kind, start: now, span: kind === BIRTH ? Math.min(.6, this.span * 1.2) : this.span, face: old ? old.face : TOWARDS_VIEWER});
            if (kind === MOVE) { left.add(source); pose.before = old ? old.bonds : 0; if (Math.hypot(tx - sx, ty - sy) > .2) pose.face = Math.atan2(ty - sy, tx - sx); } else pose.before = 0;
          }
        }
        poses.set(i, pose);
      }
      this.writeCells(d, poses, full, colorOf, now);
      if (moving) this.writeDeaths(d, last, left, now, colorOf);
      this.poses = poses;
    }
    parentOf(last, x, y, owner, body) {
      let found = -1;
      for (const [dx, dy] of BONDS) {
        const px = x + dx, py = y + dy, j = py * this.width + px;
        if (px < 0 || py < 0 || px >= this.width || py >= this.height || last.owners[j] !== owner) continue;
        if (body && last.organisms && last.organisms[j] === body) return j;
        found = j;
      }
      return found;
    }
    /* 0..1 per body: how well fed it is, or a middle value when unknown. */
    fullness(d) {
      if (!d.energy) return () => .55;
      const sum = new Map(), key = i => (d.organisms && d.organisms[i]) || -i - 1;
      for (let i = 0; i < d.owners.length; i++) if (d.owners[i] > 0) { const m = sum.get(key(i)) || [0, 0]; m[0] += d.energy[i]; m[1]++; sum.set(key(i), m); }
      return i => { const m = sum.get(key(i)); return Math.min(1, m[0] / m[1] / 36); };
    }
    writeCells(d, poses, full, colorOf, now) {
      const W = this.width, tints = new Map(), leaders = new Map();
      const tint = owner => { if (!tints.has(owner)) tints.set(owner, linear(V.fromHex(colorOf(owner)))); return tints.get(owner); };
      const body = i => (d.organisms && d.organisms[i]) || -i - 1;
      // The cell furthest forward carries the eyes of its body; bodies turn as one.
      const faces = new Map();
      for (const [i, p] of poses) if (p.kind === MOVE || p.kind === STRIKE || !faces.has(body(i))) faces.set(body(i), p.face);
      for (const [i, p] of poses) {
        p.face = faces.get(body(i));
        const ahead = p.tx * Math.cos(p.face) + p.ty * Math.sin(p.face) + i * 1e-6, best = leaders.get(body(i));
        if (!best || ahead > best[1]) leaders.set(body(i), [i, ahead]);
      }
      this.cells.reset(); this.necks.reset();
      for (const [i, p] of poses) {
        const id = body(i), [r, g, b] = tint(d.owners[i]), phase = (Math.abs(id) * 2.399963) % 6.283, fresh = d.seen && d.seen[i] === 2 ? 0 : 1, fed = full(i);
        const look = (d.types && d.types[i] === 1 ? ARMOURED : 0) + (d.owners[i] === d.myPlayer ? OWN : 0) + (leaders.get(id)[0] === i ? LEADER : 0);
        this.cells.push(p.fx, p.fy, p.tx, p.ty, p.start, p.span, p.kind, fed, r, g, b, look, (p.bonds || 0) + (p.before || 0) / 256, phase, p.face, fresh);
        // Diagonal links have no shared side, so a neck joins the two cells.
        for (const bit of [2, 7]) {
          if (!((p.bonds >> bit) & 1)) continue;
          const j = i + BONDS[bit][1] * W + BONDS[bit][0], q = poses.get(j);
          if (!q || d.owners[j] !== d.owners[i]) continue;
          this.necks.push((p.fx + q.fx) / 2, (p.fy + q.fy) / 2, (p.tx + q.tx) / 2, (p.ty + q.ty) / 2, p.start, p.span, p.kind === MOVE ? MOVE : REST, fed, r, g, b, NECK, 0, phase, p.face, fresh);
        }
      }
    }
    writeDeaths(d, last, left, now, colorOf) {
      const W = this.width;
      for (let i = 0; i < last.owners.length; i++) {
        const owner = last.owners[i];
        if (owner <= 0 || left.has(i) || d.owners[i] === owner || (d.seen && d.seen[i] !== 1)) continue;
        const x = i % W + .5, y = Math.floor(i / W) + .5, color = linear(V.fromHex(colorOf(owner)));
        this.cells.push(x, y, x, y, now, .4, DYING, .5, ...color, 0, 0, 0, TOWARDS_VIEWER, 1);
        this.burst(x, y, .35, 11, color, {speed: 1.5, up: 2.6, size: .085, gravity: 7.5, life: .95, glow: .25}, now);
        this.ring(x, y, .2, 1.25, color, .8, .6, now);
      }
    }
    eventEffect(kind, x, y, tx, ty, now, d) {
      const X = tx + .5, Y = ty + .5, lift = this.terrain.heightAt(X, Y);
      if (kind === 'birth') this.ring(X, Y, .15, .8, [1, .95, .7], .4, .5, now);
      else if (kind === 'eat') {
        const berry = d.materials && d.materials[ty * this.width + tx] === 1;
        for (let k = 0; k < 4 && this.allowed(); k++) {
          const a = this.random() * 6.283, r = .38 + this.random() * .15;
          this.particle([X + Math.cos(a) * r, lift + .08, Y + Math.sin(a) * r], [0, .9, 0], .42 + this.random() * .2, berry ? BERRY_RED : LEAF_GREEN, .055, {glow: .5, home: [X, Y]}, now + k * .03);
        }
      } else if (kind === 'attack') {
        this.burst(X, Y, .4, 10, SPARK, {speed: 2.4, up: 2, size: .05, gravity: 5, life: .5, glow: 5}, now + .12);
        this.ring(X, Y, .1, .95, SPARK, 2.2, .4, now + .1);
      } else if (kind === 'share') {
        for (let k = 0; k < 4 && this.allowed(); k++) this.particle([x + .5, this.terrain.heightAt(x + .5, y + .5) + .5, y + .5], [(this.random() - .5) * .8, 1.3, (this.random() - .5) * .8], .6, TEAL, .06, {glow: 2.5, home: [X, Y]}, now + k * .07);
      }
    }
    allowed() { return this.bursts++ < MAX_BURSTS * 8; }
    burst(x, y, up, count, color, o, now) {
      const base = this.terrain.heightAt(x, y) + up;
      for (let k = 0; k < count && this.allowed(); k++) {
        const a = this.random() * 6.283, s = o.speed * (.35 + .65 * this.random());
        this.particle([x + Math.cos(a) * .15, base, y + Math.sin(a) * .15], [Math.cos(a) * s, o.up * (.4 + .6 * this.random()), Math.sin(a) * s], o.life * (.6 + .4 * this.random()), color, o.size * (.6 + .7 * this.random()), o, now);
      }
    }
    particle(at, speed, life, color, size, o, now) {
      this.particles.push(now + life, ...at, now, ...speed, life, ...color, size, o.gravity || 0, o.glow || 0, o.home ? o.home[0] : 0, o.home ? o.home[1] : 0);
    }
    /* A track from one tile to another, where the ground keeps one. */
    print(d, x, y, tx, ty, now, span, kind) {
      const i = Math.floor(ty) * this.width + Math.floor(tx), life = d.biomes && PRINTS_LAST[d.biomes[i]];
      if (life && Math.hypot(tx - x, ty - y) < 3) this.prints.push(now + life, x, y, tx, ty, now, span, life, kind, 0, 0, 0, 0, 0, 0, 0, 0);
    }
    ring(x, y, from, to, color, strength, life, now) { this.rings.push(now + life, x, y, now, life, from, to, 0, 0, ...color, strength, 0, 0, 0, 0); }

    /* Animals carry no number: pair each one that vanished with the nearest new one of its kind. */
    trackAnimals(d, last, now, moving) {
      const W = this.width, poses = new Map(), fresh = [];
      for (const kind of [1, 2, 3]) this.animals[kind].reset();
      if (d.fauna) for (let i = 0; i < d.fauna.length; i++) {
        const kind = d.fauna[i];
        if (!kind || d.owners[i] > 0 || (d.seen && !d.seen[i])) continue;
        const x = i % W + .5, y = Math.floor(i / W) + .5, old = moving ? this.animalPoses.get(i) : null;
        if (old && old.kind === kind) poses.set(i, {...old, taken: true});       // still: its last step stays, so that its feet can settle
        else fresh.push([i, kind, x, y]);
      }
      const free = [];
      if (moving) for (const [i, p] of this.animalPoses) if (!poses.has(i) || poses.get(i).kind !== p.kind) free.push(p);
      const span = Math.max(.35, Math.min(1.1, this.interval * .95));
      for (const [i, kind, x, y] of fresh) {
        let best = null, away = 3.01;
        for (const p of free) { const far = Math.max(Math.abs(p.tx - x), Math.abs(p.ty - y)); if (!p.used && p.kind === kind && far < away) { best = p; away = far; } }
        if (best) best.used = true;
        const yaw = best ? Math.atan2(y - best.ty, x - best.tx) : hash(i, 3, 5) * 6.283;
        const walking = best && best.start > LONG_AGO && now - best.start - best.span < .3 ? 1 : 0;      // no pause since its last step
        poses.set(i, {kind, span, walking, fx: best ? best.tx : x, fy: best ? best.ty : y, tx: x, ty: y, before: best ? best.yaw : yaw, yaw, start: best ? now : LONG_AGO, phase: best ? best.phase : hash(i, 1, 9)});
      }
      if (moving) for (const p of free) if (!p.used && (!d.seen || d.seen[Math.floor(p.ty) * W + Math.floor(p.tx)] === 1)) this.burst(p.tx, p.ty, .3, 8, linear(V.FAUNA_COLORS[p.kind]), {speed: 1, up: 1.6, size: .07, gravity: 4, life: .7}, now);
      for (const [i, p] of poses) {
        p.used = false;
        if (p.start === now && (p.fx !== p.tx || p.fy !== p.ty)) this.print(d, p.fx, p.fy, p.tx, p.ty, now, span, p.kind);
        this.animals[p.kind].push(p.fx, p.fy, p.tx, p.ty, p.start, p.span, p.walking, p.phase, p.before, p.yaw, d.seen && d.seen[i] === 2 ? 0 : 1, 1.12 + .22 * p.phase, 0, 0, 0, 0);
      }
      this.animalPoses = poses;
    }
    /* True while something is still in motion. */
    busy(now) { return now < Math.max(this.settled, this.particles.until, this.rings.until); }
  }
  Object.assign(V.GL, {Scene, KINDS: {REST, MOVE, BIRTH, STRIKE, DYING, EAT, STRUCK}, FLOATS});
})(typeof window === 'undefined' ? globalThis : window);

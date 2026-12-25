/* The 3D view without a graphics card: models, land, movement, camera and the
 * way back to the canvas view. Run with node; ui_contract_test.py runs it too. */
'use strict';
const assert = require('assert');
const path = require('path');

const ctx = {drawn: 0, setTransform() {}, save() {}, restore() {}, clearRect() {}, fillRect() {}, beginPath() {}, moveTo() {}, lineTo() {}, stroke() {}, fill() {}, arc() {},
  closePath() {}, ellipse() {}, translate() {}, rotate() {}, scale() {}, rect() {}, clip() {}, quadraticCurveTo() {}, bezierCurveTo() {}, roundRect() {}, strokeRect() {}, fillText() {},
  createImageData(w, h) { return {data: new Uint8ClampedArray(w * h * 4)}; }, putImageData() {}, drawImage() { this.drawn++; },
  createRadialGradient() { return {addColorStop() {}}; }, createLinearGradient() { return {addColorStop() {}}; }};
function canvas() {
  return {width: 0, height: 0, handlers: {}, style: {}, getContext() { return ctx; }, setPointerCapture() {},
    addEventListener(name, callback) { this.handlers[name] = callback; }, getBoundingClientRect() { return {left: 0, top: 0, width: 800, height: 600}; }};
}
const saved = {};
global.document = {createElement() { return canvas(); }};
global.localStorage = {getItem(key) { return saved[key] || null; }};
const load = name => require(path.join(__dirname, '..', 'shared', name + '.js'));
for (const name of ['world_view', 'world_view_models', 'world_view_25d', 'gl_meshes', 'gl_sculpt', 'gl_animals', 'gl_leaves', 'gl_nature', 'gl_shaders', 'gl_terrain', 'gl_scene', 'gl_renderer']) load(name);
const V = global.CellWorldView, G = V.GL;
const {inView} = G.Renderer.prototype;
/* A renderer that only counts, in place of the one that needs WebGL. */
class CountingRenderer {
  constructor() { this.canvas = canvas(); this.quality = 0; this.software = CountingRenderer.software; this.frames = []; this.changes = 0; }
  setScene(scene) { this.scene = scene; }
  changed() { this.changes++; }
  render(camera, w, h, options) { this.frames.push({camera, w, h, ...options}); }
}
G.Renderer = CountingRenderer;
load('world_view_3d');

// -- models: whole triangles, unit normals, a sane size ------------------------
function checkMesh(name, mesh) {
  assert(mesh.count > 0 && mesh.count % 3 === 0 && mesh.vertices.length === mesh.count * G.STRIDE, name);
  for (let i = 0; i < mesh.vertices.length; i += G.STRIDE) {
    const v = mesh.vertices.subarray(i, i + G.STRIDE);
    assert(v.every(Number.isFinite), name + ' has a broken number');
    assert(Math.abs(Math.hypot(v[3], v[4], v[5]) - 1) < 1e-3, name + ' normal length');
    assert(Math.max(...v.subarray(0, 3).map(Math.abs)) < 3, name + ' is too big');
  }
}
const library = G.library(), refining = G.refine(library.near);
assert(!library.near.rock && !refining.next().done, 'finer models come later, in small steps');
G.finish(refining);
for (const [name, entry] of Object.entries(library)) {
  if (name === 'animals' || name === 'animal') for (const kind of [1, 2, 3]) checkMesh(name + ' ' + kind, name === 'animal' ? entry[kind] : entry[kind].mesh);
  else if (name === 'far') for (const [far, meshes] of Object.entries(entry)) meshes.forEach((mesh, k) => { checkMesh('far ' + far, mesh); assert(mesh.count < library[far][k].count, 'far ' + far + ' is simpler'); });
  else if (name === 'near') { for (const [near, meshes] of Object.entries(entry)) if (near !== 'leaves') for (const [k, mesh] of Object.entries(meshes)) { checkMesh('near ' + near, mesh); assert(library[near][k] && mesh.count < 60000, 'near ' + near); } }
  else entry.forEach(mesh => checkMesh(name, mesh));
}

// The mouth moves on its own, and sand is told from stone.
const parts = mesh => new Set(Array.from({length: mesh.count}, (_, i) => mesh.vertices[i * G.STRIDE + 11]));
assert.deepStrictEqual([...parts(library.eyes[0])].sort(), [0, 1]);
assert([...library.dune, ...library.far.dune].every(mesh => [...parts(mesh)].join() === '-1') && [...parts(library.rock[0])].join() === '0');

// Leaves: four pictures in one sheet that do not touch, and cards that lie within one of them.
const sheet = library.near.leaves, cover = (x, y) => sheet.data[(y * sheet.size + x) * 4], half = sheet.size / 2;
assert(sheet.data.length === sheet.size ** 2 * 4);
for (let q = 0; q < 4; q++) {
  let full = 0;
  for (let y = 0; y < half; y++) for (let x = 0; x < half; x++) {
    const c = cover((q & 1) * half + x, (q >> 1) * half + y); full += c > 128;
    assert(!c || Math.min(x, y, half - 1 - x, half - 1 - y) > 0, 'picture ' + q + ' stays off its edge');
  }
  assert(full / half ** 2 > .2 && full / half ** 2 < .8, `picture ${q}: ${full / half ** 2}`);
}
for (const [kind, picture] of [['conifer', G.SPRUCE], ['broadleaf', G.CLUMP], ['palm', G.FROND], ['bush', G.ROUND]]) for (const mesh of library.near[kind]) {
  const v = mesh.vertices; let cards = 0;
  for (let i = 0; i < mesh.count; i += 3) {
    const codes = [0, 1, 2].map(k => v[(i + k) * G.STRIDE + 11] - 2);
    if (codes[0] < 0) { assert(codes.every(c => c < 0)); continue; }
    cards++;
    assert(codes.every(c => Number.isInteger(c) && Math.floor(c / 25) === picture), kind + ' uses its own picture');
    const [a, b, c] = codes.map(code => [Math.floor(code % 25 / 5), code % 5]);
    assert(Math.abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) > 0, kind + ' has a card without a picture');
  }
  assert(cards > 100, kind + ' has leaves');
}

// A dune rises slowly on the wind's side and falls steeply behind its crest.
for (const mesh of library.dune) {
  const middle = Array.from({length: mesh.count}, (_, i) => Array.from(mesh.vertices.subarray(i * G.STRIDE, i * G.STRIDE + 3))).filter(p => Math.abs(p[2]) < .01);
  const top = middle.reduce((a, b) => (b[1] > a[1] ? b : a)), way = side => Math.max(...middle.map(p => side * (p[0] - top[0])));
  assert(top[1] > .4 && way(-1) > 1.5 * way(1), `dune ${way(-1)} up, ${way(1)} down`);
}

// -- clay: closed skins of the right size, bones that share a joint --------------
const count = mesh => mesh.count / 3;
function openEdges(mesh) {
  const edges = new Map(), key = i => Array.from(mesh.vertices.subarray(i * G.STRIDE, i * G.STRIDE + 3), v => Math.round(v * 1e5)).join();
  for (let i = 0; i < mesh.count; i += 3) for (const [a, b] of [[0, 1], [1, 2], [2, 0]]) { const from = key(i + a), to = key(i + b); edges.set(from + '|' + to, (edges.get(from + '|' + to) || 0) + 1); }
  return [...edges].filter(([edge, n]) => edges.get(edge.split('|').reverse().join('|')) !== n).length;
}
const ball = new G.Clay(.02).ball([0, 1, 0], .3).carve(.05).build();
assert.strictEqual(openEdges(ball), 0, 'no holes, and every face looks outwards');
for (let i = 0; i < ball.vertices.length; i += G.STRIDE) {
  const [x, y, z, nx, ny, nz] = ball.vertices.subarray(i, i + 6), r = Math.hypot(x, y - 1, z);
  assert(Math.abs(r - .3) < .004 && (x * nx + (y - 1) * ny + z * nz) / r > .99);
}
const arm = new G.Clay(.02).limb([0, 0, 0], [.4, 0, 0], .08, .08, {bone: 2}).limb([.4, 0, 0], [.8, 0, 0], .08, .08, {bone: 5}), elbow = arm.touch(.4, .08, 0, .03), wrist = arm.touch(.8, .08, 0, .03);
assert(Math.abs(elbow.share - .5) < .01 && wrist.bone === 5 && wrist.share > .99);
assert.strictEqual(openEdges(arm.carve(.04).build()), 0);
for (const kind of [1, 2, 3]) {
  const mesh = library.near.animal[kind], {pivots, feet} = library.animals[kind], reach = [Infinity, -Infinity];
  assert(pivots.length === G.BONES && feet.length === 4 && feet.every(foot => Math.abs(foot[1]) < .02));
  assert(count(mesh) < 14000 && count(library.animal[kind]) < 2600, 'animal ' + kind + ' is not too heavy');
  for (let i = 0; i < mesh.vertices.length; i += G.STRIDE) {
    const part = mesh.vertices[i + 11];
    assert(Number.isInteger(part) && (part & 15) < G.BONES && ((part >> 4) & 15) < G.BONES && part >> 8 <= 255);
    reach[0] = Math.min(reach[0], mesh.vertices[i + 1]); reach[1] = Math.max(reach[1], mesh.vertices[i + 1]);
  }
  assert(Math.abs(reach[0]) < .02 && reach[1] > .5, 'animal ' + kind + ' stands on the ground');
  // Hair on the body, none on the eyes and the nose.
  const hair = Array.from({length: mesh.vertices.length / G.STRIDE}, (_, i) => mesh.vertices[i * G.STRIDE + 9]);
  assert(Math.min(...hair) === 0 && Math.max(...hair) > .005 && Math.max(...hair) < .04, 'the hair of animal ' + kind);
  // A leg is long enough for its foot, and its joint is not straight.
  for (let leg = 0; leg < 4; leg++) { const [hip, knee, foot] = [pivots[4 + 2 * leg], pivots[5 + 2 * leg], feet[leg]], span = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]); assert(span(hip, knee) + span(knee, foot) > span(hip, foot) + .0005);
    const bent = (foot[0] - hip[0]) * (knee[1] - hip[1]) - (foot[1] - hip[1]) * (knee[0] - hip[0]);
    assert(Math.abs(bent) > .003, 'the shader cannot tell which way a straight leg of animal ' + kind + ' bends');
  }
}

// -- worlds to look at ---------------------------------------------------------
const W = 48, H = 40, at = (x, y) => y * W + x;
function world(change = () => {}) {
  const d = {width: W, height: H, owners: new Int32Array(W * H), types: new Int16Array(W * H), bonds: new Uint8Array(W * H), organisms: new Int32Array(W * H), food: new Uint8Array(W * H),
    foodScale: 12, colors: {1: '#FF8800', 2: '#0088FF'}, myPlayer: 1, seen: null, biomes: new Uint8Array(W * H).fill(1), materials: new Uint8Array(W * H), blocks: new Uint8Array(W * H), fauna: new Uint8Array(W * H)};
  for (let i = 0; i < W * H; i++) { d.food[i] = (i * 7) % 11 ? 0 : 40 + i % 100; d.biomes[i] = 1 + Math.floor(i % W / 12); d.blocks[i] = i % 23 === 5 ? 1 + i % 3 : 0; d.materials[i] = i % 31 === 7 ? 1 + i % 3 : 0; }
  change(d);
  return d;
}
const cell = (d, x, y, owner, body) => { const i = at(x, y); d.owners[i] = owner; d.organisms[i] = body; d.blocks[i] = 0; };

// -- land: the edges meet, and rebuilding only what changed gives the same plants --
const first = world(), terrain = new G.Terrain(W, H);
assert.deepStrictEqual(terrain.update(first), {land: true, shade: true, layers: true});
assert(terrain.heights.every(Number.isFinite));
assert(Math.abs(terrain.heightAt(5, 7) - terrain.heights[7 * (W + 1) + 5]) < 1e-6);
assert.deepStrictEqual(terrain.update(world()), {land: false, shade: false, layers: true}, 'equal tiles are no change');
// Whoever stands on a tile treads it down; it recovers, in snow more slowly.
const trodden = new G.Terrain(W, H), walked = [at(3, 3), at(40, 3)];      // grass and tundra
trodden.update(world(d => { cell(d, 3, 3, 1, 7); cell(d, 40, 3, 1, 8); }), 0);
assert(walked.every(i => trodden.trail[i] > 150) && trodden.trail[at(20, 20)] === 0);
trodden.update(world(), 30);
assert(trodden.trail[walked[0]] < trodden.trail[walked[1]] && trodden.trail[walked[1]] > 60);
trodden.update(world(), 400);
assert(walked.every(i => trodden.trail[i] === 0), 'nothing stays for ever');
// Gentle enough to stand on, and no higher than the camera expects.
let steepest = 0;
for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) steepest = Math.max(steepest, Math.abs(terrain.heights[y * (W + 1) + x + 1] - terrain.heights[y * (W + 1) + x]));
assert(steepest < .6 && terrain.middle > 0 && terrain.middle < 5, 'slope ' + steepest);
const props = new G.Props(W, H);
props.update(first, 0, false);
for (const change of [d => { d.food[at(3, 3)] = 90; }, d => { d.blocks[at(20, 20)] = 1; }, d => { cell(d, 30, 30, 1, 9); }, d => { d.materials[at(40, 2)] = 1; }]) {
  const next = world(change), fresh = new G.Props(W, H);
  props.update(next, 1, false); fresh.update(next, 1, false);
  for (const [name, batch] of Object.entries(props.batches)) {
    assert.strictEqual(batch.count, fresh.batches[name].count, name + ' count');
    assert.deepStrictEqual(Array.from(batch.starts), Array.from(fresh.batches[name].starts), name + ' chunks');
    assert.deepStrictEqual(batch.data.slice(0, batch.count * 16), fresh.batches[name].data.slice(0, batch.count * 16), name);
  }
}
// A pushed block slides and keeps its look; a broken one is reported.
const before = world(d => { d.blocks.fill(0); d.blocks[at(10, 10)] = 2; d.blocks[at(20, 10)] = 1; });
const after = world(d => { d.blocks.fill(0); d.blocks[at(11, 10)] = 2; });
const moved = new G.Props(W, H); moved.update(before, 0, true); moved.update(after, 1, true);
assert.deepStrictEqual(moved.pushed, [[11, 10, 2]]);
assert.deepStrictEqual(moved.broken, [[20, 10, 1]]);
assert.strictEqual(moved.look[at(11, 10)], at(10, 10) + 1);

// -- movement: worked out from two states --------------------------------------
const {MOVE, BIRTH, DYING, STRIKE, REST} = G.KINDS, orange = () => '#FF8800';
function play(a, b, events = []) {
  const scene = new G.Scene(W, H);
  scene.update(world(a), [], 0, true, orange); scene.update(world(b), events, 1, true, orange);
  return scene;
}
let scene = play(d => cell(d, 5, 5, 1, 7), d => cell(d, 6, 5, 1, 7));
let pose = scene.poses.get(at(6, 5));
assert.deepStrictEqual([pose.kind, pose.fx, pose.fy, pose.tx], [MOVE, 5.5, 5.5, 6.5], 'a body that kept its number has moved');
assert.strictEqual(pose.face, 0, 'it looks where it goes');
assert.deepStrictEqual(scene.shown(pose, 1), [5.5, 5.5]);
assert.deepStrictEqual(scene.shown(pose, 99), [6.5, 5.5]);
scene = play(d => cell(d, 5, 5, 1, 7), d => { cell(d, 5, 5, 1, 7); cell(d, 5, 6, 1, 8); });
assert.strictEqual(scene.poses.get(at(5, 6)).kind, BIRTH, 'a new cell comes out of its neighbour');
assert.deepStrictEqual([scene.poses.get(at(5, 6)).fx, scene.poses.get(at(5, 6)).fy], [5.5, 5.5]);
scene = play(d => cell(d, 5, 5, 1, 7), () => {});
assert.strictEqual(scene.cells.count, 1, 'a cell that died fades out');
assert.strictEqual(scene.cells.data[6], DYING);
scene = play(d => { cell(d, 5, 5, 1, 7); cell(d, 6, 5, 2, 8); }, d => { cell(d, 5, 5, 1, 7); cell(d, 6, 5, 2, 8); }, [['attack', 5, 5, 6, 5, 1, 0]]);
assert.strictEqual(scene.poses.get(at(5, 5)).kind, STRIKE);
scene = play(d => { d.seen = new Uint8Array(W * H).fill(1); cell(d, 5, 5, 1, 7); cell(d, 9, 9, 2, 8); }, d => { d.seen = new Uint8Array(W * H).fill(1); d.seen[at(9, 9)] = 0; cell(d, 5, 5, 1, 7); cell(d, 9, 9, 2, 8); });
assert.strictEqual(scene.cells.count, 1, 'nothing is drawn where nobody has looked');
assert.strictEqual(scene.poses.get(at(5, 5)).kind, REST);
scene = play(d => { d.fauna[at(8, 8)] = 1; }, d => { d.fauna[at(9, 8)] = 1; });
assert.deepStrictEqual(Array.from(scene.animals[1].data.slice(0, 4)), [8.5, 8.5, 9.5, 8.5], 'an animal walks to its new tile');
// Tracks: in sand and snow, one per step, of the right kind; grass keeps none.
const tracks = (a, b) => { const s = play(a, b).prints, out = []; for (let k = 0; k < s.next; k++) out.push([...s.data.slice(k * 16, k * 16 + 4), s.data[k * 16 + 7]]); return out; };
assert.deepStrictEqual(tracks(d => cell(d, 40, 5, 1, 7), d => cell(d, 41, 5, 1, 7)), [[40.5, 5.5, 41.5, 5.5, 0]], 'a cell slides through snow');
assert.deepStrictEqual(tracks(d => { d.fauna[at(28, 8)] = 3; }, d => { d.fauna[at(29, 8)] = 3; }), [[28.5, 8.5, 29.5, 8.5, 3]], 'a wolf walks over sand');
assert.deepStrictEqual(tracks(d => cell(d, 5, 5, 1, 7), d => cell(d, 6, 5, 1, 7)), []);
// An animal that goes on walking does not stop between two steps; one that halts keeps its last step to settle.
const walk = new G.Scene(W, H), herd = x => world(d => { d.fauna[at(x, 8)] = 2; d.blocks[at(x, 8)] = 0; }), step = () => Array.from(walk.animals[2].data.slice(0, 7));
walk.update(herd(28), [], 0, true, orange); walk.update(herd(29), [], 1, true, orange);
assert.deepStrictEqual([step()[4], step()[6]], [1, 0], 'the first step begins at a stand');
walk.update(herd(30), [], 2, true, orange);
assert.deepStrictEqual([step()[4], step()[6]], [2, 1]);
const last = step(); walk.update(herd(30), [], 3, true, orange);
assert.deepStrictEqual(step(), last);
const still = new G.Scene(W, H);
still.update(world(d => cell(d, 5, 5, 1, 7)), [], 0, false, orange); still.update(world(d => cell(d, 6, 5, 1, 7)), [], 1, false, orange);
assert.strictEqual(still.poses.get(at(6, 5)).kind, REST, 'no movement when effects are off');

// -- camera: there and back again ------------------------------------------------
const camera = new G.Camera([20, 1, 15], 30, .8, .7, 800, 600);
for (const [x, y] of [[20, 15], [14, 12], [25, 22]]) {
  const [px, py] = camera.project(x, 1, y), back = camera.ground(px, py, 1);
  assert(Math.hypot(back.x - x, back.y - y) < 1e-6);
}
assert(camera.sees(20, 1, 15, 1) && !camera.sees(400, 1, 400, 1));
const far = new G.Camera([W / 2, .4, H / 2], G.fitDistance(W, H, Math.PI / 4, .77, 800, 600), Math.PI / 4, .77, 800, 600);
for (const [x, y] of [[0, 0], [W, 0], [0, H], [W, H]]) { const [px, py] = far.project(x, .4, y); assert(px >= 0 && px <= 800 && py >= 0 && py <= 600, 'the whole land fits'); }

// -- only what the camera sees is drawn, and the list is kept while nothing changes --
const crowd = {version: 1, count: 3, data: new Float32Array(48)};
[[20, 15], [400, 400], [21, 14]].forEach(([x, y], k) => crowd.data.set([x, y, x, y, 0, 0, 0, k], k * 16));
const viewer = {scene: {terrain}}, few = inView.call(viewer, 'crowd', crowd, camera, 1), version = few.version;
assert.deepStrictEqual([few.count, few.data[7], few.data[16 + 7]], [2, 0, 2]);
assert.strictEqual(inView.call(viewer, 'crowd', crowd, camera, 1).version, version);
crowd.version++;
assert(inView.call(viewer, 'crowd', crowd, camera, 1, (d, i) => d[i + 7] === 2).count === 1 && few.version > version);

// -- grass: none from afar, never more than the quality allows, always around the view --
assert.strictEqual(G.meadow(far, W, H, 200), null);
const low = new G.Camera([20, 1, 15], 22, .8, .7, 800, 600), field = G.meadow(low, W, H, 200);
assert(field.grown > 0 && field.side <= 200);
[field.x, field.y].forEach((at, k) => assert(Math.abs(at - [20, 15][k]) < field.side * G.TUFT / 2));
assert.strictEqual(G.meadow(low, W, H, 12).side, 12);
for (const [x, y] of [[0, 0], [800, 0], [0, 600], [800, 600]]) {
  const p = low.ground(x, y, 1), on = [Math.max(0, Math.min(W, p.x)), Math.max(0, Math.min(H, p.y))];
  assert(Math.hypot(on[0] - field.x, on[1] - field.y) < .8 * field.side * G.TUFT / 2, 'grass has its full height up to the edge of the picture');
}
const middling = new G.Camera([20, 1, 15], 60, .8, .7, 800, 600);
assert(G.meadow(middling, W, H, 200) && G.meadow(middling, W, H, 200, G.SHORT) === null && G.meadow(low, W, H, 200, G.SHORT).grown > 0, 'short grass fills the gaps only close by');
// Patches of grass: every tuft that can be seen on grassland belongs to one, and there are few others.
const plain = new G.Terrain(W, H), mixed = world(d => { d.biomes.fill(1); for (let y = 0; y < H; y++) for (let x = 24; x < W; x++) d.biomes[at(x, y)] = 3; });
plain.update(mixed);
const near = new G.Camera([22, 1, 15], 14, .8, .7, 800, 600), turf = G.meadow(near, W, H, 200), found = G.patches(turf, near, plain), size = G.PATCH * G.TUFT;
const held = new Set(); for (let k = 0; k < found.length; k += 2) { assert(found[k] % G.PATCH === 0 && found[k + 1] % G.PATCH === 0); held.add(found[k] / G.PATCH + ',' + found[k + 1] / G.PATCH); }
let covered = 0;
for (let px = 0; px <= 800; px += 40) for (let py = 0; py <= 600; py += 40) {
  const p = near.ground(px, py, plain.heightAt(near.target[0], near.target[2]));
  if (p.x < 0 || p.y < 0 || p.x >= 23 || p.y >= H || Math.hypot(p.x - turf.x, p.y - turf.y) > turf.side * G.TUFT / 2) continue;
  covered++; assert(held.has(Math.floor(p.x / size) + ',' + Math.floor(p.y / size)), `no grass at ${p.x}, ${p.y}`);
}
assert(covered > 30 && [...held].every(key => Number(key.split(',')[0]) * size < 28), 'and none is planted in the desert');
assert(held.size * G.PATCH ** 2 < .6 * turf.side ** 2, `${held.size} patches for ${turf.side}`);
assert.strictEqual(G.meadow(low, W, H, 0), null, 'the cheapest qualities have no blades');
assert(G.QUALITY.every((q, k) => !k || (q.grass <= G.QUALITY[k - 1].grass && q.pixels <= G.QUALITY[k - 1].pixels)));
const cheapest = G.QUALITY[G.QUALITY.length - 1];
assert(!cheapest.nooks && !cheapest.fur, 'the cheapest quality has no extra passes');

// -- in the page -------------------------------------------------------------------
function open(options = {}) {
  const view = new V.WorldView(canvas(), null, {effectsEnabled: true, ...options});
  view.time = 0; view.now = () => view.time; view.mode = '2.5d';
  view.update(world(d => cell(d, 5, 5, 1, 7)));
  return view;
}
assert(!open().is3d(), 'without WebGL 2 the canvas view stays');
global.WebGL2RenderingContext = function () {};
CountingRenderer.software = true;
assert(!open().is3d(), 'a processor pretending to be a graphics card is not used');
saved['celltide.renderer'] = 'gl';
assert(open().is3d(), 'unless the player asks for it');
CountingRenderer.software = false; saved['celltide.renderer'] = 'canvas';
assert(!open().is3d(), 'or refuses it');
delete saved['celltide.renderer'];
let view = open();
assert(view.is3d() && view.gl3.renderer.frames.length > 0);
const sight = view.screenToWorld(.5, .5);
assert(Math.hypot(sight.x - W / 2, sight.y - H / 2) < 1.5, 'the middle of the screen is the middle of the land');
// The wheel keeps the land under the pointer; the camera then glides there.
view.effectsEnabled = false; view.render();
const under = view.screenToWorld(.7, .4);
view.wheel({clientX: 560, clientY: 240, deltaY: -240, deltaMode: 0});
const now = view.screenToWorld(.7, .4);
assert.strictEqual(view.zoom, 2);
assert(Math.hypot(now.x - under.x, now.y - under.y) < .05);
// So does dragging, uphill and downhill.
for (const [fx, fy, tx, ty] of [[.5, .5, .62, .58], [.3, .6, .55, .35], [.7, .4, .4, .6]]) {
  view.centerX = W / 2; view.centerY = H / 2; view.setZoom(4); view.render();
  const held = view.screenToWorld(fx, fy), hand = view.canvas.handlers, spot = (x, y) => ({button: 0, clientX: 800 * x, clientY: 600 * y, pointerId: 1, preventDefault() {}});
  hand.pointerdown(spot(fx, fy)); hand.pointermove(spot((fx + tx) / 2, (fy + ty) / 2)); hand.pointermove(spot(tx, ty)); hand.pointerup({});
  const there = view.screenToWorld(tx, ty);
  assert(Math.hypot(there.x - held.x, there.y - held.y) < .05, 'dragged land slips by ' + Math.hypot(there.x - held.x, there.y - held.y));
}
// Turning, and back to the usual side with reset.
view.canvas.handlers.pointerdown({button: 0, shiftKey: true, clientX: 0, clientY: 0, pointerId: 1, preventDefault() {}});
view.canvas.handlers.pointermove({clientX: 100, clientY: 0});
view.canvas.handlers.pointerup({});
assert(Math.abs(view.gl3.yaw - Math.PI / 4 - .5) < 1e-9 && !view.turning);
view.reset();
assert.strictEqual(view.gl3.yaw, Math.PI / 4);
// Two fingers zoom and turn, and the land stays under both of them.
view.centerX = W / 2; view.centerY = H / 2; view.setZoom(4); view.render();
const box = {left: 0, top: 0, width: 800, height: 600}, fingers = (x, y, wide, angle) => ({x, y, wide, angle}), tips = f => [-1, 1].map(s => [f.x + s * Math.cos(f.angle) * f.wide / 2, f.y + s * Math.sin(f.angle) * f.wide / 2]);
const start = fingers(400, 300, 100, 0), end = fingers(430, 320, 150, .4), caught = tips(start).map(([x, y]) => view.screenToWorld(x / 800, y / 600));
view.pinch(start, end, .4, box);
assert.strictEqual(view.zoom, 6);
tips(end).forEach(([x, y], k) => { const p = view.screenToWorld(x / 800, y / 600); assert(Math.hypot(p.x - caught[k].x, p.y - caught[k].y) < .6, `finger ${k} slips by ${Math.hypot(p.x - caught[k].x, p.y - caught[k].y)}`); });
view.reset();
// A touch screen starts with fewer pixels and no fur.
global.matchMedia = query => ({matches: query === '(pointer: coarse)'});
assert.strictEqual(open().gl3.renderer.quality, 2);
delete global.matchMedia;
assert(!open().gl3.renderer.quality);
// Marks laid over the map follow a cell on its way.
view = open();
let marks = [];
view.setOverlay((_, toCanvas) => { marks.push(toCanvas(6, 5)); });
view.time = 1000; view.update(world(d => cell(d, 6, 5, 1, 7))); marks = [];
view.render(); view.time = 5000; view.gl3.view = null; view.render();
assert(Math.hypot(marks[0][0] - marks[1][0], marks[0][1] - marks[1][1]) > 3);
// Late frames lower the quality step by step; a slide show ends in the canvas view.
view = open();
const timers = []; global.setTimeout = fn => timers.push(fn);
view.gl3.scene.busy = () => true;
for (let k = 0; k < 60; k++) { view.time += 50; view.render(); }
assert.strictEqual(view.gl3.renderer.quality, 1);
for (let k = 0; k < 400 && !timers.length; k++) { view.time += 120; view.render(); }
assert.strictEqual(view.gl3.renderer.quality, G.QUALITY.length - 1);
timers[0]();
assert(!view.is3d(), 'too slow for 3D');
view.render();
console.log('WORLD VIEW 3D TEST PASSED');

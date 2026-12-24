/* Pure renderer contract checks with a fake canvas (no browser/network). */
const assert = require('assert');
const path = require('path');

function context() {
  return {
    strokes: 0, rectangles: 0, arcs: 0, segments: [], image: null, imageSmoothingEnabled: true,
    createImageData(w, h) { return {data: new Uint8ClampedArray(w*h*4)}; },
    putImageData(image) { this.image = image; },
    clearRect() {}, drawImage() { this.images = (this.images || 0) + 1; }, createPattern() { this.patterns = (this.patterns || 0) + 1; return {}; }, beginPath() {}, moveTo(x,y) {this.last=[x,y];}, lineTo(x,y) {this.segments.push([this.last,[x,y]]);}, stroke() {}, save() {}, restore() {},
    fillRect() { this.rectangles++; },
    arc() { this.arcs++; }, ellipse() { this.arcs++; }, fill() { this.fills = (this.fills || 0) + 1; }, closePath() {},
    setTransform() {}, translate() {}, scale() {}, quadraticCurveTo() { this.curves = (this.curves || 0) + 1; },
    strokeRect() { this.strokes++; }
  };
}
function canvas() {
  const ctx = context();
  return {width: 512, height: 512, style: {}, context: ctx, handlers: {},
    getContext() { return ctx; },
    addEventListener(name, callback) { this.handlers[name] = callback; },
    getBoundingClientRect() { return {left:0, top:0, width:512, height:512}; },
    setPointerCapture() {}};
}
global.document = {createElement() { return canvas(); }};
require(path.join(__dirname, '..', 'shared', 'world_view.js'));
const {WorldView, readFrame} = global.CellWorldView;
const label = {textContent: ''}, output = canvas(), view = new WorldView(output, label);
const owners = new Int32Array(100), types = new Int16Array(100), food = new Float32Array(100);
owners[44] = 1; owners[45] = 2; types[45] = 1; food[46] = 4;
view.update({width: 10, height: 10, owners, types, food,
             colors: {1:'#FF0000', 2:'#0000FF'}});
assert.deepStrictEqual(Array.from(view.bufferContext.image.data.slice(44*4, 44*4+3)), [255, 0, 0]);
assert.deepStrictEqual(Array.from(view.bufferContext.image.data.slice(45*4, 45*4+3)), [0, 0, 255]);
view.setZoom(4);
assert.strictEqual(label.textContent, '4×');
// Zoomed in, cells and food are drawn as droplets (arcs), not pixels.
assert(output.context.arcs >= 3, 'droplets expected when zoomed in');
const pixelCanvas = canvas(), pixelView = new WorldView(pixelCanvas, null);
// A 256x256 world at 1x is 2 px per tile: pixel mode.
pixelView.update({width: 256, height: 256, owners: new Int32Array(65536), types: new Int16Array(65536),
                  food: new Float32Array(65536), colors: {}});
assert.strictEqual(pixelCanvas.context.arcs, 0, 'pixel mode when zoomed out');
view.centerX = 0; view.centerY = 0; view.render();
assert(view.centerX >= 1.25 && view.centerY >= 1.25);
view.reset();
assert.strictEqual(view.zoom, 1);
let hit = null;
view.setHoverHandler(value => {hit=value;});
output.handlers.pointermove({clientX: 4.5*512/10, clientY: 4.5*512/10});
assert(hit && hit.x === 4 && hit.y === 4, 'hover should map to world cell');
output.handlers.pointerleave();
assert.strictEqual(hit, null);
// A frame of /api/state: length, JSON, then the raw layers (client/state_frame.py writes it).
const header = Buffer.from(JSON.stringify({world_w: 2, world_h: 1, tick: 7, layers: {owner: [0, 'int32'], type: [8, 'int16'], food: [12, 'uint8']}}));
const padded = Buffer.concat([header, Buffer.alloc((4 - header.length % 4) % 4, ' ')]), size = Buffer.alloc(4); size.writeUInt32LE(padded.length);
const frame = Uint8Array.from(Buffer.concat([size, padded, Buffer.from([4,3,2,1, 255,255,255,255, 1,0,254,255, 9,8,32,32])]));
const read = readFrame(frame.buffer);
assert.strictEqual(read.tick, 7);
assert.deepStrictEqual(Object.values(read.layers).map(a => Array.from(a)), [[0x01020304, -1], [1, -2], [9, 8]]);
// A wide viewport expands the visible world horizontally without stretching tiles.
const wideCanvas = canvas();
wideCanvas.getBoundingClientRect = () => ({left:0,top:0,width:800,height:400});
const wide = new WorldView(wideCanvas, null);
const wideOwners = new Int32Array(10000); wideOwners[50*100+50] = 1;
wide.update({width:100,height:100,owners:wideOwners,types:new Int16Array(10000),food:new Float32Array(10000),colors:{}});
wide.setZoom(4);
const v=wide.viewport();
assert.strictEqual(v.w,50); assert.strictEqual(v.h,25);
assert.strictEqual(wideCanvas.width/v.w,wideCanvas.height/v.h);
let wideHit=null; wide.setHoverHandler(hit=>wideHit=hit);
wideCanvas.handlers.pointermove({clientX:400,clientY:200});
assert(wideHit && wideHit.x===50 && wideHit.y===50, 'wide viewport hover must match drawing');
// Adjacent cells of one owner but different entities have a shared Entity edge;
// that edge disappears for the local Unity view.
const boundaryCanvas = canvas(), boundaryView = new WorldView(boundaryCanvas, null);
const twoOwners = new Int32Array([1,1]), twoEntities = new Int32Array([10,11]);
const bd = {width:2,height:1,owners:twoOwners,organisms:twoEntities,types:new Int16Array(2),food:new Float32Array(2),colors:{1:'#ff0000'},myPlayer:1};
boundaryView.update(bd);
function boundaryLines(mode) {
  boundaryView.boundaryMode=mode; boundaryCanvas.context.segments=[];
  boundaryView.drawBoundaries(0,0,2,1,10,10);
  return boundaryCanvas.context.segments.length;
}
assert.strictEqual(boundaryLines('entity'),8);
assert.strictEqual(boundaryLines('unity'),6);
assert.strictEqual(boundaryLines('off'),0);
// Real events animate for a bounded time, and ordinary refreshes do not restart them.
let now = 100, nextFrame = null, frameId = 0;
Object.defineProperty(global, 'performance', {value: {now: () => now}, configurable: true});
global.requestAnimationFrame = callback => { nextFrame = callback; return ++frameId; };
global.cancelAnimationFrame = () => { nextFrame = null; };
const effectsView = new WorldView(canvas(), null);
const state = {width: 10, height: 10, owners, types, food, colors: {1:'#FF0000', 2:'#0000FF'}};
effectsView.update(state, [['move',3,4,4,4,1,0], ['birth',4,4,5,4,2,0], ['eat',4,4,4,4,1,0]]);
assert.strictEqual(effectsView.effects.length, 3);
assert(nextFrame, 'animation frame not scheduled');
const started = effectsView.effects[0].started;
now = 400; effectsView.update(state);
assert.strictEqual(effectsView.effects[0].started, started);
nextFrame();
assert(effectsView.effects.length > 0);
now = 1000; nextFrame();
assert.strictEqual(effectsView.effects.length, 0);
assert.notStrictEqual(effectsView.frame, null, 'living cells keep breathing after event effects end');
assert.notStrictEqual(effectsView.breath(44, 100), effectsView.breath(44, 1300));
effectsView.update(state, [['move',3,4,4,4,1,0]]);
effectsView.setEffectsEnabled(false);
assert.strictEqual(effectsView.effects.length, 0);
assert.strictEqual(effectsView.frame, null);
assert.strictEqual(effectsView.breath(44, 1300), 1);
effectsView.update(state, [['birth',3,4,4,4,1,0]]);
assert.strictEqual(effectsView.effects.length, 0);
// Remembered cells are static and do not keep animation alive.
effectsView.setEffectsEnabled(true);
effectsView.update({...state, seen: new Uint8Array(100).fill(2)});
assert.strictEqual(effectsView.hasLiving, false);
assert.strictEqual(effectsView.breath(44,1300), 1);
effectsView.clearEffects();
assert.strictEqual(effectsView.frame, null);
global.matchMedia = () => ({matches:true});
assert.strictEqual(new WorldView(canvas(), null).effectsEnabled, false);
assert.strictEqual(new WorldView(canvas(), null, {effectsEnabled:true}).effectsEnabled, true);
assert.strictEqual(new WorldView(canvas(), null, {effectsEnabled:false}).effectsEnabled, false);
// Wild animals: a pixel of their own colour zoomed out, a small body zoomed in.
const faunaView = new WorldView(canvas(), null, {effectsEnabled:false});
const faunaLayer = new Uint8Array(100); faunaLayer[12] = 1; faunaLayer[13] = 2; faunaLayer[14] = 3;
faunaView.update({width:10, height:10, owners:new Int32Array(100), types:new Int16Array(100), food:new Float32Array(100),
                  fauna:faunaLayer, colors:{}});
const faunaPixels = faunaView.bufferContext.image.data;
for (const [index, kind] of [[12,1],[13,2],[14,3]])
  assert.deepStrictEqual(Array.from(faunaPixels.slice(index*4, index*4+3)), CellWorldView.FAUNA_COLORS[kind]);
faunaView.canvas.context.arcs = 0; faunaView.centerX = 3.5; faunaView.centerY = 1.5; faunaView.setZoom(2);
assert(faunaView.canvas.context.arcs >= 6, 'animals drawn as bodies and heads when zoomed in');
// The 2.5D view: needs its script, draws prisms, maps the pointer back to tiles.
assert.throws(() => faunaView.setMode('3d'));
faunaView.setMode('2.5d');
assert.strictEqual(faunaView.isIso(), false, '2.5D waits for world_view_25d.js');
require(path.join(__dirname, '..', 'shared', 'world_view_models.js'));
require(path.join(__dirname, '..', 'shared', 'world_view_25d.js'));
const isoCanvas = canvas(), iso = new WorldView(isoCanvas, null, {effectsEnabled:false});
const isoOwners = new Int32Array(100), isoBlocks = new Uint8Array(100), isoBonds = new Uint8Array(100);
isoOwners[55] = 1; isoOwners[56] = 1; isoBonds[55] = 1 << 4; isoBonds[56] = 1 << 3; isoBlocks[22] = 1; isoBlocks[23] = 2; isoBlocks[24] = 3;
iso.setMode('2.5d');
iso.update({width:10, height:10, owners:isoOwners, types:new Int16Array(100), food:new Float32Array(100), bonds:isoBonds,
            blocks:isoBlocks, fauna:faunaLayer, biomes:new Uint8Array(100).fill(2), colors:{1:'#ff0000'}});
assert(iso.isIso() && iso.isoGround, 'terrain image built for 2.5D');
const ops = c => (c.fills || 0) + (c.rectangles || 0) + (c.images || 0);
assert(ops(isoCanvas.context) > 0 && ops(iso.isoStatic.context) > 0, 'living cubes and the landscape layer drawn');
// Blocks are painted into a cached landscape layer: far away one flat-shaded
// box, close up a small stack of flat-shaded boxes (three faces each).
function landscape(kind, zoom, biome) {
  const c = canvas(), view = new WorldView(c, null, {effectsEnabled:false}), blocks = new Uint8Array(65536);
  if (kind) blocks[128 * 256 + 128] = kind;
  view.setMode('2.5d');
  view.update({width:256, height:256, owners:new Int32Array(65536), types:new Int16Array(65536), food:new Float32Array(65536),
               blocks, biomes:new Uint8Array(65536).fill(biome || 2), colors:{}});
  const ctx = view.isoStatic.context;
  ctx.fills = 0; ctx.rectangles = 0;
  view.centerX = 128.5; view.centerY = 128.5; view.setZoom(zoom);
  return {fills: ctx.fills, rectangles: ctx.rectangles};
}
const bare = landscape(0, 1), bareNear = landscape(0, 16);
for (const [kind, biome, boxes] of [[1, 2, 4], [1, 1, 2], [2, 4, 1], [3, 3, 1]]) {
  const far = landscape(kind, 1, biome), near = landscape(kind, 16, biome);
  assert(far.fills - bare.fills >= 1 && far.rectangles === bare.rectangles, 'block ' + kind + ' is flat-shaded far away');
  assert.strictEqual(near.fills - bareNear.fills, 3 * boxes, 'block ' + kind + ' is ' + boxes + ' boxes close up');
  assert.strictEqual(near.rectangles, bareNear.rectangles, 'no textures close up');
}
assert.strictEqual(CellWorldView.Models.flat([10, 20, 30]), CellWorldView.Models.flat([10, 20, 30]), 'materials cached');
// The landscape layer is reused between frames until the view or the world changes.
const cache = iso.isoStatic.context, before = ops(cache);
iso.render();
assert.strictEqual(ops(cache), before, 'cached landscape not repainted for an unchanged frame');
iso.centerX += 1; iso.render();
assert(ops(cache) > before, 'panning repaints the landscape');
// 2D close-ups draw each block as one flat tile over the ground image.
function flatTiles(blocks) {
  const c = canvas(), view = new WorldView(c, null, {effectsEnabled:false});
  view.update({width:10, height:10, owners:new Int32Array(100), types:new Int16Array(100), food:new Float32Array(100), blocks, colors:{}});
  c.context.rectangles = 0; view.setZoom(4);
  return c.context.rectangles;
}
const flatBlocks = new Uint8Array(100); flatBlocks[44] = 1; flatBlocks[45] = 2; flatBlocks[46] = 3;
assert.strictEqual(flatTiles(flatBlocks) - flatTiles(new Uint8Array(100)), 3, '2D blocks are flat tiles when zoomed in');
// The map follows the page theme: light pages get a white canvas and light ground.
global.document.documentElement = {dataset: {theme: 'light'}};
const lightView = new WorldView(canvas(), null, {effectsEnabled:false});
lightView.update({width:2, height:1, owners:new Int32Array(2), types:new Int16Array(2), food:new Float32Array(2), biomes:new Uint8Array([1, 1]), colors:{}});
assert.strictEqual(lightView.theme().bg, '#ffffff');
assert.deepStrictEqual(Array.from(lightView.bufferContext.image.data.slice(0, 3)), CellWorldView.THEMES.light.ground[1]);
global.document.documentElement = {dataset: {theme: 'dark'}};
lightView.refreshTheme();
assert.deepStrictEqual(Array.from(lightView.bufferContext.image.data.slice(0, 3)), CellWorldView.THEMES.dark.ground[1]);
delete global.document.documentElement;
iso.centerX = 6.5; iso.centerY = 3.5; iso.render();
const g = iso.isoGeometry(), back = iso.isoScreenToWorld(g.ox + (6.5 - 3.5) * g.a, g.oy + (6.5 + 3.5) * g.b);
assert(Math.abs(back.x - 6.5) < 1e-9 && Math.abs(back.y - 3.5) < 1e-9, 'iso pointer inverse');
let isoHit = null; iso.setHoverHandler(value => { isoHit = value; });
const center = iso.isoGeometry();
isoCanvas.handlers.pointermove({clientX: (center.ox + (5.5 - 5.5) * center.a) / isoCanvas.width * 512,
                                clientY: (center.oy + (5.5 + 5.5) * center.b) / isoCanvas.height * 512});
assert(isoHit && isoHit.x === 5 && isoHit.y === 5, 'hover picks the tile under the pointer in 2.5D');
iso.setMode('2d');
assert.strictEqual(iso.isIso(), false);
// The view-mode button flips modes and remembers the choice.
const stored = {};
global.localStorage = {getItem: key => stored[key] || null, setItem: (key, value) => { stored[key] = value; }};
const button = {textContent: '', attrs: {}, listeners: {}, setAttribute(k, v) { this.attrs[k] = v; },
                addEventListener(name, fn) { this.listeners[name] = fn; }};
const toggled = new WorldView(canvas(), null, {effectsEnabled:false});
CellWorldView.attachViewModeButton(toggled, button);
assert.strictEqual(button.textContent, '视角：2D');
button.listeners.click();
assert.strictEqual(toggled.mode, '2.5d'); assert.strictEqual(stored['cellgame.viewMode'], '2.5d');
assert.strictEqual(button.attrs['aria-pressed'], 'true');
const restored = new WorldView(canvas(), null, {effectsEnabled:false});
CellWorldView.attachViewModeButton(restored, {...button, listeners: {}});
assert.strictEqual(restored.mode, '2.5d');
// The page can choose the view a newcomer starts with; a stored choice still wins.
delete stored['cellgame.viewMode'];
const fresh = new WorldView(canvas(), null, {effectsEnabled:false});
CellWorldView.attachViewModeButton(fresh, {...button, listeners: {}}, '2.5d');
assert.strictEqual(fresh.mode, '2.5d');
stored['cellgame.viewMode'] = '2d';
CellWorldView.attachViewModeButton(fresh, {...button, listeners: {}}, '2.5d');
assert.strictEqual(fresh.mode, '2d', 'the player\'s own choice beats the default');
// The camera finds your own cells: the middle one of all, or the nearest to the view.
const side = 40, land = new Int32Array(side * side), finder = new WorldView(canvas(), null, {effectsEnabled:false});
for (const [x, y] of [[20, 20], [22, 20], [24, 20], [34, 34]]) land[y * side + x] = 3;
land[5 * side + 5] = 7;
const scene = player => ({width: side, height: side, owners: land, types: new Int32Array(side * side),
                          food: new Uint8Array(side * side), foodScale: 12, colors: {}, myPlayer: player});
finder.update(scene(3));
assert.strictEqual(finder.focusOwn(true), true);
assert.deepStrictEqual([finder.centerX, finder.centerY, finder.zoom], [24.5, 20.5, 4], 'the own cell nearest to the middle of all');
finder.setZoom(8); finder.centerX = 34; finder.centerY = 33;
finder.focusOwn();
assert.deepStrictEqual([finder.centerX, finder.centerY, finder.zoom], [34.5, 34.5, 8], 'nearest to the view, never zooming out');
finder.update(scene(9));
assert.strictEqual(finder.focusOwn(true), false, 'no cells yet');
assert.deepStrictEqual([finder.centerX, finder.centerY], [34.5, 34.5], 'and then the camera stays');
// Two fingers zoom around the point between them; the one that stays goes on dragging.
const listeners = {}, glass = {...canvas(), addEventListener(name, call) { (listeners[name] = listeners[name] || []).push(call); }};
const touchView = new WorldView(glass, null, {effectsEnabled: false});
touchView.update(scene(3)); touchView.setZoom(2);
const touch = (name, id, x, y) => {
  let stopped = false;
  const event = {pointerType: 'touch', pointerId: id, button: 0, buttons: 1, clientX: x, clientY: y, preventDefault() {}, stopImmediatePropagation() { stopped = true; }};
  for (const call of listeners[name]) if (!stopped) call(event);
};
touch('pointerdown', 1, 200, 256); touch('pointerdown', 2, 300, 256);
const between = touchView.screenToWorld(250 / 512, .5);
touch('pointermove', 1, 150, 256); touch('pointermove', 2, 350, 256);
assert(Math.abs(touchView.zoom - 4) < 1e-9, 'twice as far apart, twice as large');
const still = touchView.screenToWorld(250 / 512, .5);
assert(Math.hypot(still.x - between.x, still.y - between.y) < .3, 'the land between the fingers stays there');
touch('pointerup', 2, 350, 256);
const kept = touchView.screenToWorld(150 / 512, .5);
touch('pointermove', 1, 180, 256);
const moved = touchView.screenToWorld(180 / 512, .5);
assert(Math.hypot(moved.x - kept.x, moved.y - kept.y) < 1e-6 && Math.abs(touchView.zoom - 4) < 1e-9);
touch('pointerup', 1, 180, 256);
assert(!touchView.drag && !touchView.turning);
console.log('WORLD VIEW TEST PASSED');

// Flowchart macro graph (shared/flow_model.js): node tests/flow_model_test.js
'use strict';
const assert = require('assert');
const path = require('path');

require(path.join(__dirname, '..', 'shared', 'flow_model.js'));
const M = globalThis.CellFlowModel;

// The built-in "移动" macro as client/macros.py steps_to_flow writes it: arrows meet a lot.
const MOVE = {start: 's1c1', nodes: [
  {id: 's1c1', if: 'at_target', value: 1, yes: 's1', no: 's2c1'},
  {id: 's1', do: 'release'},
  {id: 's2c1', if: 'food_here', yes: 's2c2', no: 's3c1'},
  {id: 's2c2', if: 'energy_below', value: 10, yes: 's2', no: 's3c1'},
  {id: 's2', do: 'eat', else: 's3c1'},
  {id: 's3c1', if: 'energy_at_least', value: 4, yes: 's3', no: 's4c1'},
  {id: 's3', do: 'move_to_target', else: 's4c1'},
  {id: 's4c1', if: 'food_here', yes: 's4', no: 's5'},
  {id: 's4', do: 'eat', else: 's5'},
  {id: 's5', do: 'move_to_food', else: 's6'},
  {id: 's6', do: 'wait'},
  {id: 'loose', do: 'grow'}]};

function overlaps(a, b) {
  return a.x < b.x + M.W && b.x < a.x + M.W && a.y < b.y + M.heightOf(b) && b.y < a.y + M.heightOf(a);
}

// No positions: the whole chart is laid out.
const model = M.fromFlow(JSON.parse(JSON.stringify(MOVE)));
assert.strictEqual(model.nodes[0].id, M.START);
for (const n of model.nodes) assert.ok(Number.isInteger(n.x) && Number.isInteger(n.y), n.id);
for (let i = 0; i < model.nodes.length; i++) {
  for (let j = i + 1; j < model.nodes.length; j++) {
    assert.ok(!overlaps(model.nodes[i], model.nodes[j]), model.nodes[i].id + ' overlaps ' + model.nodes[j].id);
  }
}
// Every arrow points down to a lower row; the loose box sits off to the right.
for (const n of model.nodes) {
  for (const child of M.children(model, n)) assert.ok(M.find(model, child).y > n.y, n.id + ' → ' + child);
}
const loose = M.find(model, 'loose');
assert.ok(model.nodes.filter(n => n.id !== 'loose').every(n => loose.x > n.x + M.W), 'loose box to the right');

// Reachability, loops.
const reach = M.reachableIds(model);
assert.strictEqual(reach.size, 11);
assert.ok(!reach.has('loose'));
assert.ok(M.createsLoop(model, 's5', 's2c1'), 's5 → s2c1 would loop back');
assert.ok(M.createsLoop(model, 's6', 's6'));
assert.ok(!M.createsLoop(model, 's2c1', 's5'), 'a forward arrow is fine');
assert.ok(!M.createsLoop(model, 'loose', 's1c1'));

// Round trip: same structure, positions kept, start position on the flow.
const flow = M.toFlow(model);
assert.strictEqual(flow.start, 's1c1');
assert.ok(Number.isInteger(flow.x) && Number.isInteger(flow.y));
assert.deepStrictEqual(flow.nodes.map(n => [n.id, n.yes, n.no, n.else]), MOVE.nodes.map(n => [n.id, n.yes, n.no, n.else]));
const again = M.fromFlow(flow);
assert.deepStrictEqual(again.nodes.map(n => [n.id, n.x, n.y]), model.nodes.map(n => [n.id, n.x, n.y]), 'positions are kept');

// A box whose action always happens has no 做不到 exit, and loses a stale one.
const wait = {id: 'w', do: 'wait', else: 's1', x: 0, y: 0};
assert.deepStrictEqual(M.portsOf(wait), []);
assert.deepStrictEqual(M.toFlow({nodes: [{id: M.START, next: 'w', x: 0, y: 0}, wait]}).nodes[0],
  {id: 'w', do: 'wait', x: 0, y: 0});
assert.deepStrictEqual(M.portsOf({id: 'q', if: 'food_here'}), ['yes', 'no']);
assert.deepStrictEqual(M.portsOf({id: M.START}), ['next']);

// An empty chart lays out and converts.
assert.deepStrictEqual(M.toFlow(M.fromFlow({start: null, nodes: []})), {start: null, x: 0, y: M.BOX_H - M.START_H, nodes: []});

// Arrows never run through a box they do not start or end at.
function segments(d) {
  const out = [];
  let x, y;
  for (const [, cmd, value] of d.matchAll(/([MVH])(-?\d+(?: -?\d+)?)/g)) {
    if (cmd === 'M') { [x, y] = value.split(' ').map(Number); continue; }
    const next = cmd === 'V' ? [x, Number(value)] : [Number(value), y];
    out.push([x, y, ...next]);
    [x, y] = next;
  }
  return out;
}
let routed = 0;
for (const n of model.nodes) {
  for (const port of M.portsOf(n)) {
    const to = n[port] && M.find(model, n[port]);
    if (!to) continue;
    const d = M.route(model, M.portX(n, port), n.y + M.heightOf(n) + M.PORT_DROP, to.x + M.W / 2, to.y - M.IN_TOP - 6);
    for (const [x0, y0, x1, y1] of segments(d)) {
      for (const box of model.nodes) {
        if (box === n || box === to) continue;
        const inside = Math.max(x0, x1) > box.x && Math.min(x0, x1) < box.x + M.W &&
          Math.max(y0, y1) > box.y && Math.min(y0, y1) < box.y + M.heightOf(box);
        assert.ok(!inside, `${n.id}.${port} → ${to.id} crosses ${box.id}: ${d}`);
      }
    }
    routed++;
  }
}
assert.strictEqual(routed, 15);

// The arrow being drawn: straight segments only, down or around.
assert.match(M.edgePath(10, 0, 50, 100), /^M10 0V\d+H50V100$/);
assert.match(M.edgePath(10, 100, 10, 0), /^M10 100V116H\d+V-24H10V0$/);

console.log('FLOW MODEL TEST PASSED');

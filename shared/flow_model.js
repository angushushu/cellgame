/* Cell Tide flowchart macros: the graph behind /flow-editor.js.
 *
 * The editor's model is {nodes: [start, …boxes]}: the start box has id
 * "@start" and one exit "next"; a question box ({if, value?, not?}) has
 * exits "yes" and "no"; an action box ({do, value?}) has "else" unless its action
 * always happens. Every box has a position (x, y) in canvas pixels.
 * fromFlow/toFlow convert to and from the "flow" form of shared/flowgraph.py.
 * No DOM here, so tests run it under node. Served at /flow-model.js.
 */
(function (root) {
  'use strict';
  const START = '@start';
  const W = 216, BOX_H = 78, START_H = 36, PORT_DROP = 11, IN_TOP = 6;
  const GRID = 8, GAP_X = 40, GAP_Y = 56;
  const TERMINAL = new Set(['wait', 'program', 'release']);   // always happen: no 做不到 exit

  /* ── the model: {nodes: [start, …boxes]}, each box {id, if|do, value?, not?, yes?, no?, else?, x, y} ── */
  function kindOf(node) { return node.id === START ? 'start' : 'if' in node ? 'if' : 'do'; }
  function portsOf(node) {
    const kind = kindOf(node);
    if (kind === 'start') return ['next'];
    if (kind === 'if') return ['yes', 'no'];
    return TERMINAL.has(node.do) ? [] : ['else'];
  }
  function heightOf(node) { return kindOf(node) === 'start' ? START_H : BOX_H; }
  function find(model, id) { return model.nodes.find(n => n.id === id) || null; }
  function children(model, node) { return portsOf(node).map(p => node[p]).filter(id => id && find(model, id)); }
  function portX(node, port) { const ports = portsOf(node); return node.x + W * (ports.indexOf(port) + 1) / (ports.length + 1); }
  function snap(v) { return Math.round(v / GRID) * GRID; }

  function fromFlow(flow) {
    const nodes = [{id: START, next: flow.start || null, x: flow.x, y: flow.y}, ...flow.nodes.map(n => Object.assign({}, n))];
    const model = {nodes};
    if (nodes.some(n => typeof n.x !== 'number' || typeof n.y !== 'number')) arrange(model);
    return model;
  }

  function toFlow(model) {
    const out = {start: null, nodes: []};
    for (const n of model.nodes) {
      if (n.id === START) { out.start = n.next || null; out.x = Math.round(n.x); out.y = Math.round(n.y); continue; }
      const node = {id: n.id};
      if ('if' in n) {
        node.if = n.if;
        if (n.value != null) node.value = n.value;
        if (n.not) node.not = true;
      } else {
        node.do = n.do;
        if (n.value != null) node.value = n.value;
      }
      for (const p of portsOf(n)) if (n[p]) node[p] = n[p];
      node.x = Math.round(n.x);
      node.y = Math.round(n.y);
      out.nodes.push(node);
    }
    return out;
  }

  function reachableIds(model) {
    const seen = new Set(), todo = [START];
    while (todo.length) {
      const id = todo.pop(), node = find(model, id);
      if (!node || seen.has(id)) continue;
      seen.add(id);
      todo.push(...children(model, node));
    }
    seen.delete(START);
    return seen;
  }

  /* True when an arrow from → to would close a loop. */
  function createsLoop(model, from, to) {
    const seen = new Set(), todo = [to];
    while (todo.length) {
      const id = todo.pop();
      if (id === from) return true;
      const node = find(model, id);
      if (!node || seen.has(id)) continue;
      seen.add(id);
      todo.push(...children(model, node));
    }
    return false;
  }

  function topoOrder(model) {
    const out = [], seen = new Set();
    const visit = id => {
      if (seen.has(id)) return;
      seen.add(id);
      for (const child of children(model, find(model, id))) visit(child);
      out.push(id);
    };
    visit(START);
    return out.reverse();
  }

  /* Layered layout: each box one row below the lowest box that points at it,
     placed under the exits that point at it. Boxes nothing reaches go right. */
  function arrange(model) {
    const depth = new Map([[START, 0]]);
    for (const id of topoOrder(model)) {
      for (const child of children(model, find(model, id))) depth.set(child, Math.max(depth.get(child) || 0, depth.get(id) + 1));
    }
    const rows = [];
    for (const [id, d] of depth) (rows[d] = rows[d] || []).push(find(model, id));
    for (let r = 0; r < rows.length; r++) {
      const items = rows[r].map(node => {
        const wants = [];
        for (const parent of model.nodes) for (const port of portsOf(parent)) {
          if (parent[port] === node.id && depth.get(parent.id) < r) wants.push(portX(parent, port) - W / 2);
        }
        return {node, want: wants.length ? wants.reduce((a, b) => a + b, 0) / wants.length : 0};
      }).sort((a, b) => a.want - b.want);
      let edge = -Infinity;
      for (const item of items) { item.x = Math.max(item.want, edge + W + GAP_X); edge = item.x; }
      const shift = items.reduce((s, item) => s + item.want - item.x, 0) / items.length;
      for (const item of items) {
        item.node.x = snap(item.x + shift);
        item.node.y = r * (BOX_H + GAP_Y) + (r === 0 ? BOX_H - START_H : 0);
      }
    }
    const loose = model.nodes.filter(n => !depth.has(n.id));
    const right = Math.max(...model.nodes.filter(n => depth.has(n.id)).map(n => n.x)) + W + 3 * GAP_X;
    loose.forEach((node, i) => { node.x = snap(right); node.y = i * (BOX_H + GAP_Y); });
    return model;
  }

  /* An arrow from an exit (px, py) to an entry (qx, qy) in straight segments:
     down, across just above the entry, down into it; when a box stands in
     the way it goes down a lane beside the boxes in between instead. */
  function route(model, px, py, qx, qy) {
    const m = qy - 2 * GRID, upward = qy - py < 2 * GRID;
    const top = upward ? qy - 3 * GRID : py, bottom = upward ? py + 2 * GRID : m;
    const between = model.nodes.filter(n => n.y - IN_TOP < bottom && n.y + heightOf(n) + PORT_DROP > top);
    const blocks = x => between.some(n => x > n.x - GRID && x < n.x + W + GRID);
    if (!upward && !blocks(px)) return `M${px} ${py}V${m}H${qx}V${qy}`;
    const right = Math.max(px, qx, ...between.map(n => n.x + W)) + 3 * GRID;
    const left = Math.min(px, qx, ...between.map(n => n.x)) - 3 * GRID;
    const lane = Math.abs(right - px) + Math.abs(right - qx) <= Math.abs(left - px) + Math.abs(left - qx) ? right : left;
    const down = py + 2 * GRID, up = upward ? qy - 3 * GRID : m;
    return `M${px} ${py}V${down}H${lane}V${up}H${qx}V${qy}`;
  }

  /* The arrow being drawn, before it has a box at its end. */
  function edgePath(px, py, qx, qy) {
    if (qy - py >= 2 * GRID) {
      const m = snap((py + qy) / 2);
      return `M${px} ${py}V${m}H${qx}V${qy}`;
    }
    const down = py + 2 * GRID, up = qy - 3 * GRID;
    const side = qx >= px ? Math.max(px, qx) + W / 2 + 3 * GRID : Math.min(px, qx) - W / 2 - 3 * GRID;
    return `M${px} ${py}V${down}H${side}V${up}H${qx}V${qy}`;
  }

  root.CellFlowModel = {START, W, BOX_H, START_H, PORT_DROP, IN_TOP, GRID, GAP_X, GAP_Y, TERMINAL,
    kindOf, portsOf, heightOf, find, children, portX, snap, fromFlow, toFlow, reachableIds, createsLoop, topoOrder,
    arrange, route, edgePath};
})(typeof window === 'undefined' ? globalThis : window);

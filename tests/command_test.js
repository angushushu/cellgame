// Lasso geometry for real-time command: node tests/command_test.js
'use strict';
const assert = require('assert');
const path = require('path');

require(path.join(__dirname, '..', 'shared', 'command.js'));
const {pointInPolygon, cellsInLasso} = globalThis.CellCommand;

// A concave "L" outline: the notch must stay unselected.
const ell = [[0, 0], [6, 0], [6, 2], [2, 2], [2, 6], [0, 6]];
assert.ok(pointInPolygon(1, 1, ell));
assert.ok(pointInPolygon(1, 5, ell));
assert.ok(pointInPolygon(5, 1, ell));
assert.ok(!pointInPolygon(4, 4, ell), 'the notch of the L is outside');
assert.ok(!pointInPolygon(7, 1, ell));

const width = 8, height = 8, me = 3;
const owners = new Int32Array(width * height);
for (const [x, y] of [[0, 0], [1, 1], [5, 1], [1, 5], [4, 4], [7, 7]]) owners[y * width + x] = me;
owners[1 * width + 3] = 9;   // someone else's cell inside the outline
const picked = cellsInLasso(owners, width, height, me, ell);
assert.deepStrictEqual(picked, [[0, 0], [1, 1], [5, 1], [1, 5]], 'only own cells whose centres are inside');
assert.deepStrictEqual(cellsInLasso(owners, width, height, me, [[0, 0], [1, 1]]), [], 'a line selects nothing');
assert.deepStrictEqual(cellsInLasso(owners, width, height, 0, ell), [], 'no player, no selection');
// Outlines reaching past the map edge are clipped, not wrapped.
assert.deepStrictEqual(cellsInLasso(owners, width, height, me, [[5, 5], [20, 5], [20, 20], [5, 20]]), [[7, 7]]);

console.log('COMMAND LASSO TEST PASSED');

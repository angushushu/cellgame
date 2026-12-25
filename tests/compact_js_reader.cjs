/* Reads a recorded compact stream (made by compact_js_test.py) and prints what it understood.
 * Usage: node compact_js_reader.cjs stream.json */
const assert = require('assert');
const fs = require('fs');
const path = require('path');

require(path.join(__dirname, '..', 'shared', 'compact_entropy.js'));
require(path.join(__dirname, '..', 'shared', 'compact_map.js'));

function sum(values) {
  let total = 0;
  for (const value of values) total = (Math.imul(total, 31) + value) >>> 0;
  return total;
}

const bytesOf = text => Uint8Array.from(Buffer.from(text, 'base64'));
const {messages, damaged} = JSON.parse(fs.readFileSync(process.argv[2], 'utf-8'));
const receiver = new CompactMap.MapReceiver(), seen = [];
let slowest = 0;
for (const message of messages) {
  const started = process.hrtime.bigint(), {picture, events} = receiver.read(bytesOf(message));
  slowest = Math.max(slowest, Number(process.hrtime.bigint() - started) / 1e6);
  const layers = Object.fromEntries(Object.entries(picture.layers).map(([name, layer]) => [name, sum(layer)]));
  seen.push({tick: picture.tick, layers, food: sum(picture.food), events, organisms: Object.fromEntries(picture.organisms)});
}
const before = receiver.picture;
for (const message of damaged) {
  assert.throws(() => receiver.read(bytesOf(message)));
  assert.strictEqual(receiver.picture, before);
}
process.stdout.write(JSON.stringify({seen, format: CompactMap.FORMAT, slowest}));

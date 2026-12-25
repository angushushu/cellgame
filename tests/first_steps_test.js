// The first-game cards: node tests/first_steps_test.js
'use strict';
const assert = require('assert');
const path = require('path');

class Node {
  constructor(tag) {
    this.tag = tag; this.children = []; this.listeners = {}; this.attrs = {}; this.style = {}; this.hidden = false; this.text = '';
    const classes = new Set();
    this.classList = {toggle: (name, on) => (on ? classes.add(name) : classes.delete(name)), contains: name => classes.has(name)};
  }
  set textContent(value) { this.text = value; }
  get textContent() { return this.text + this.children.map(c => (typeof c === 'string' ? c : c.textContent)).join(''); }
  append(...nodes) { this.children.push(...nodes); }
  replaceChildren(...nodes) { this.children = nodes; }
  setAttribute(name, value) { this.attrs[name] = value; }
  addEventListener(name, fn) { this.listeners[name] = fn; }
  all(tag) { return this.children.flatMap(c => (typeof c === 'string' ? [] : [...(c.tag === tag ? [c] : []), ...c.all(tag)])); }
}
global.document = {createElement: tag => new Node(tag)};
require(path.join(__dirname, '..', 'shared', 'first_steps.js'));
const {FirstSteps, STEPS} = globalThis.CellFirstSteps;

const saved = {}, storage = {getItem: key => saved[key] || null, setItem: (key, value) => { saved[key] = value; }};
const playing = {ready: true, color: '#F4B66A', rival: null};
const make = extra => {
  const card = new Node('div'), presets = new Node('div'), apply = new Node('button');
  return {card, presets, apply, steps: new FirstSteps({card, targets: {design: [presets, apply]}, storage, ...extra})};
};
const press = (card, k) => card.all('button')[k].listeners.click();   // 0 closes, 1 goes on

const first = make();
assert.strictEqual(first.card.hidden, true, 'nothing before the player has cells');
first.steps.update(playing);
assert.ok(!first.card.hidden && first.card.textContent.includes(STEPS[0].title));
assert.strictEqual(first.card.all('i')[0].style.background, '#F4B66A', 'your colour, not the word for it');
const button = first.card.all('button')[1];
first.steps.update({...playing});
assert.strictEqual(first.card.all('button')[1], button, 'a refresh that changes nothing keeps the button (and its focus)');
first.steps.applied();
assert.strictEqual(first.steps.step.id, 'watch', 'applying a species only answers the card that asks for it');
press(first.card, 1);
assert.strictEqual(first.steps.step.id, 'design');
assert.ok(first.presets.classList.contains('nudge') && first.apply.classList.contains('nudge'));
first.steps.applied();
assert.strictEqual(first.steps.step.id, 'rivals');
assert.ok(!first.presets.classList.contains('nudge'));
assert.ok(!first.card.textContent.includes('undefined'));
first.steps.update({...playing, rival: {name: '<b>原住民</b>', color: '#67C9EA'}});
assert.ok(first.card.textContent.includes('<b>原住民</b>'), 'names are text, never markup');
assert.strictEqual(first.card.all('i')[0].style.background, '#67C9EA');
first.steps.update({...playing, ready: false});
assert.strictEqual(first.card.hidden, true, 'out of the way of the extinction notice and the command bar');
first.steps.update(playing);
press(first.card, 1); press(first.card, 1);
assert.strictEqual(first.card.hidden, true);
assert.strictEqual(saved['celltide.firstSteps'], 'done');

const again = make();
again.steps.update(playing);
assert.strictEqual(again.card.hidden, true, 'shown once');
again.steps.restart();
assert.strictEqual(again.steps.step.id, 'watch');
press(again.card, 0);
assert.ok(again.card.hidden && make().steps.step === null, 'closing counts as done');

const refusing = {getItem() { throw new Error('denied'); }, setItem() { throw new Error('denied'); }};
const guest = make({storage: refusing});
guest.steps.update(playing); press(guest.card, 0);
assert.strictEqual(guest.card.hidden, true, 'works without storage');
// On a phone there is no right button, and its client has no preview.
const words = STEPS[STEPS.length - 1].text;
assert.ok(words()[0].includes('右键'));
globalThis.matchMedia = () => ({matches: true});
assert.ok(!words()[0].includes('右键') && !words()[0].includes('预览') && words()[0].includes('手指'));
delete globalThis.matchMedia;
console.log('FIRST STEPS TEST PASSED');

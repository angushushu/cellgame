/* First steps: four short cards over the map for somebody's first game.
 *
 * One card at a time, never in the way of an answer: every card has a button
 * to go on, and the second also goes on by itself once a species is applied.
 * Closing or finishing them is remembered in this browser.
 *
 * new CellFirstSteps.FirstSteps({card, targets?, storage?})
 *   card      the (hidden) element to draw in
 *   targets   {step id: [elements]} outlined while that step is shown
 *   update({ready, color, rival})   on every refresh; rival is {name, color} or null
 *   applied()   the player applied a species
 *   restart()   show them again
 */
(function (root) {
  'use strict';
  const KEY = 'celltide.firstSteps';
  const touch = () => !!root.matchMedia && root.matchMedia('(pointer: coarse)').matches;
  const small = () => !!root.matchMedia && root.matchMedia('(max-width: 1060px)').matches;   // one column: the map comes first (console.html)
  const STEPS = [
    {id: 'watch', title: '这些是你的细胞', next: '下一步',
     text: () => ['own', '这种颜色的都是。它们已经在自己觅食、繁殖：每个细胞都照' + (small() ? '下面' : '左边') + '的流程图行动，不用你操控。']},
    {id: 'design', title: '换一种活法', next: '先不换',
     text: () => ['在' + (small() ? '下面' : '左边') + '选“觅食者”，再点“应用到世界”。细胞不会重来，下一刻就照新的流程图行动。']},
    {id: 'rivals', title: '你不会一直独占这里', next: '下一步',
     text: rival => (rival ? ['rival', '这种颜色的是' + rival.name + '。'] : ['别的物种随时会来。'])
       .concat('大家抢同一片食物，相遇时能量高的可以吃掉低的。右上角比细胞数；全灭了可以重新播种。')},
    {id: 'edit', title: '设计你自己的物种', next: '开始玩',
     text: () => ['点流程图里的任意一步，就能改数字、换方块。' + (touch() ? '想亲自指挥，点地图下面的“地图：拖动”换成圈选，再用手指圈住细胞。' : '拿不准时先“预览 200 步”。想亲自指挥，在地图上按住右键圈住细胞。')]},
  ];

  function el(tag, className, text) {
    const node = root.document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  class FirstSteps {
    constructor(options) {
      this.card = options.card;
      this.targets = options.targets || {};
      this.storage = options.storage || null;
      this.index = this.stored() ? -1 : 0;
      this.world = {ready: false, color: '', rival: null};
      this.drawn = null;
      this.render();
    }

    /* The browser may refuse storage (private mode): then the cards come back next time. */
    stored() { try { return !!this.storage && this.storage.getItem(KEY) === 'done'; } catch (_) { return false; } }
    store(value) { try { if (this.storage) this.storage.setItem(KEY, value); } catch (_) { /* see above */ } }

    get step() { return STEPS[this.index] || null; }

    update(world) { this.world = world; this.render(); }
    applied() { if (this.step && this.step.id === 'design') this.next(); }
    restart() { this.store(''); this.index = 0; this.render(); }
    finish() { this.store('done'); this.index = -1; this.render(); }
    next() {
      if (this.index >= STEPS.length - 1) { this.finish(); return; }
      this.index += 1;
      this.render();
    }

    render() {
      const step = this.world.ready ? this.step : null, rival = this.world.rival;
      for (const [id, elements] of Object.entries(this.targets)) {
        for (const target of elements) target.classList.toggle('nudge', !!step && step.id === id);
      }
      // Redrawing on every refresh would take the focus from the button.
      const drawn = step ? JSON.stringify([step.id, this.world.color, rival]) : '';
      if (drawn === this.drawn) return;
      this.drawn = drawn;
      this.card.hidden = !step;
      if (!step) return;
      const colors = {own: this.world.color, rival: rival && rival.color}, text = el('p');
      for (const part of step.text(rival)) {
        if (part in colors) { const mark = el('i', 'swatch'); mark.style.background = colors[part]; text.append(mark); }
        else text.append(part);
      }
      const head = el('div', 'first-steps-head'), close = el('button', 'first-steps-close', '×'), next = el('button', 'btn small primary', step.next);
      close.type = next.type = 'button';
      close.setAttribute('aria-label', '关闭新手引导');
      close.addEventListener('click', () => this.finish());
      next.addEventListener('click', () => this.next());
      head.append(el('strong', '', step.title), el('span', '', (this.index + 1) + ' / ' + STEPS.length), close);
      this.card.replaceChildren(head, text, next);
    }
  }

  root.CellFirstSteps = {FirstSteps, STEPS};
})(typeof window === 'undefined' ? globalThis : window);

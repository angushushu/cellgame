/* Leaderboard table shared by the species lab and the world observatory.
 *
 * CellLeaderboard.render(container, board, {ownId, colorFor}) replaces the
 * container's children with a ranked table and a records line. `board` is
 * the server's 'leaderboard' message: {tick, entries:[...], records:{...}}.
 * Names come from players, so everything is written with textContent.
 */
(function (root) {
  'use strict';
  const COLUMNS = [['cells', '细胞'], ['peak', '峰值'], ['kills', '击败'], ['alive_ticks', '存活']];
  const RECORDS = [['peak', '最多细胞', ''], ['kills', '最多击败', ''], ['alive_ticks', '最久存活', ' 刻']];

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = String(text);
    return node;
  }

  function header(field) {
    const row = el('tr');
    row.append(el('th', 'rank', '#'), el('th', 'who', '物种'));
    for (const [key, label] of COLUMNS) row.append(el('th', key === field ? 'num objective' : 'num', label));
    const head = el('thead');
    head.append(row);
    return head;
  }

  function entryRow(entry, options) {
    const row = el('tr', entry.player_id === options.ownId ? 'own' : '');
    if (entry.extinct) row.classList.add('extinct');
    const who = el('td', 'who');
    const label = el('span', 'who-label');
    const swatch = el('i', 'swatch');
    swatch.style.background = entry.color || options.colorFor(entry.player_id);
    label.append(swatch, el('span', 'who-name', entry.name));
    if (entry.extinct) label.append(el('span', 'note', '已灭绝'));
    who.append(label);
    // Ranked by cells an extinct species has none; other objectives are totals it keeps.
    row.append(el('td', 'rank', entry.extinct && options.field === 'cells' ? '–' : entry.rank), who);
    for (const [key] of COLUMNS) row.append(el('td', key === options.field ? 'num objective' : 'num', entry[key]));
    return row;
  }

  function records(board) {
    const parts = RECORDS.filter(([key]) => board.records && board.records[key])
      .map(([key, label, unit]) => label + ' ' + board.records[key].name + ' ' + board.records[key].value + unit);
    return parts.length ? el('p', 'board-records', '本服纪录 · ' + parts.join(' · ')) : null;
  }

  function render(container, board, options) {
    const opts = Object.assign({ ownId: null, colorFor: () => '#888', field: board.field || 'cells' }, options || {});
    container.replaceChildren();
    if (!board.entries.length) {
      container.append(el('p', 'empty-text', '等待物种加入。'));
      return;
    }
    const table = el('table', 'board');
    const body = el('tbody');
    for (const entry of board.entries) body.append(entryRow(entry, opts));
    table.append(header(opts.field), body);
    container.append(table);
    const line = records(board);
    if (line) container.append(line);
  }

  root.CellLeaderboard = { render };
})(typeof window !== 'undefined' ? window : globalThis);

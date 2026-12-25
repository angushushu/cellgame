/* The browser's receiver for the compact map stream. shared/compact_map.py,
 * compact_food.py and compact_records.py describe the format; the functions here
 * have the names and the order they have there. tests/compact_js_test.py compares both.
 *
 *   const receiver = new CompactMap.MapReceiver();
 *   const {events} = receiver.read(arrayBuffer);   // throws CompactError when it does not fit:
 *                                                  // send {"type":"resync"} for a new start
 *   receiver.picture.layers.owner, .food (in 1/FOOD_UNIT), .tick ...
 */
(function (root) {
  'use strict';

  const {Decoder, Model, damaged} = root.CompactEntropy;
  const FORMAT = 1, SNAPSHOT = 1, DELTA = 2, CHECK_EVERY = 16, MAX_SIDE = 1024, HEAD = 5;
  const CELL_LAYERS = ['owner', 'species', 'cell_type', 'state', 'energy', 'bonds', 'organism'];
  const LAYERS = [...CELL_LAYERS, 'fauna', 'blocks', 'env_biome', 'env_material'];
  const TYPES = {owner: Int32Array, species: Int16Array, cell_type: Int16Array, state: Uint32Array, energy: Int16Array,
    bonds: Uint8Array, organism: Int32Array, fauna: Uint8Array, blocks: Uint8Array, env_biome: Uint8Array, env_material: Uint8Array};
  const STEPS = [[0, 0], [-1, -1], [0, -1], [1, -1], [-1, 0], [1, 0], [-1, 1], [0, 1], [1, 1]], GONE = STEPS.length;
  const STAYED = 0, MOVED = 1, BORN = 2, OTHER = 3, DEEDS = 5;
  const LAVA = 2, BIOMES = 5, COARSE = 64, SCALES = 6, MAX_CODES = 16, FOOD_LEVELS = 96;

  // -- small tools (compact_tools.py) --------------------------------------------------
  const zeros = count => new Uint8Array(count);

  function where(length, test) {
    const found = [];
    for (let i = 0; i < length; i++) if (test(i)) found.push(i);
    return found;
  }

  function digit(value, bounds) {
    let found = 0;
    while (found < bounds.length && value >= bounds[found]) found++;
    return found;
  }

  function positions(io, size) {
    const [count] = io.numbers(1);
    if (count < 0 || count > size) throw damaged();
    let last = -1;
    const found = Array.from(io.integers(Model.integers(), zeros(count), false), gap => (last += gap + 1));
    if (last >= size) throw damaged();
    return found;
  }

  function patch(io, guess) {
    const at = positions(io, guess.length), values = io.integers(Model.integers(), zeros(at.length)), out = guess.slice();
    at.forEach((i, k) => { out[i] = values[k]; });
    return out;
  }

  function target(tile, step, width, height) {
    const x = tile % width + STEPS[step][0], y = Math.floor(tile / width) + STEPS[step][1];
    if (x < 0 || x >= width || y < 0 || y >= height) throw damaged();
    return y * width + x;
  }

  // -- food (compact_food.py) ----------------------------------------------------------
  const FOOD_UNIT = 32, LEVEL = 8, SPROUT = FOOD_UNIT, VISIBLE = 3, DEGREE = 16;
  const FROST = 2 * DEGREE, SCORCH = 38 * DEGREE, FULL = 10 * DEGREE, GRID = 8, BASE_STEP = DEGREE / 4;
  const FERTILITY = [0, 100, 120, 15, 50], CAPACITY = [0, 15, 20, 6, 10].map(food => food * FOOD_UNIT);
  const CLIMATE_LEVELS = 11, CHANCE_LEVELS = 64;
  const EATEN = 1, HERE = 2, LEFT = 5, DIED = 8, CELL = 11;
  const CHANGE = [0, -5, -1, -2, 0, -1, -2, 0, 2, 4, 3, 0].map(food => food * FOOD_UNIT);
  const clip = (value, low, high) => Math.min(Math.max(value, low), high);

  function growthShare(climate, width, height) {
    const across = Math.ceil(width / GRID), down = Math.ceil(height / GRID), share = new Uint8Array(width * height);
    const grid = climate.base.map(base => clip(base + climate.offset, 0, 40 * DEGREE));
    for (let y = 0; y < height; y++) {
      const py = Math.max(y - GRID / 2, 0), top = Math.min(py >> 3, down - 1), bottom = Math.min(top + 1, down - 1), fy = py & 7;
      for (let x = 0; x < width; x++) {
        const px = Math.max(x - GRID / 2, 0), left = Math.min(px >> 3, across - 1), right = Math.min(left + 1, across - 1), fx = px & 7;
        const west = grid[top * across + left] * (GRID - fy) + grid[bottom * across + left] * fy;
        const east = grid[top * across + right] * (GRID - fy) + grid[bottom * across + right] * fy;
        const warm = Math.floor((west * (GRID - fx) + east * fx) / (GRID * GRID));
        share[y * width + x] = clip(Math.min(warm - FROST, SCORCH - warm), 0, FULL);
      }
    }
    return share;
  }

  function codeClimate(io, old) {
    const [offset] = io.numbers(1), fixes = io.integers(Model.integers(), zeros(old.base.length));
    return {base: old.base.map((base, i) => base + fixes[i]), offset: old.offset + offset};
  }

  function grown(food, biome, rate, share) {
    const room = Math.max(CAPACITY[biome] - food, 0), slowness = 100 * 100 * FULL * Math.max(CAPACITY[biome], 1);
    const speed = rate * FERTILITY[biome] * share * Math.max(food, SPROUT) * room;
    return food + Math.min(Math.floor((speed + slowness / 2) / slowness), room);
  }

  function bites(io, food, happened) {
    const at = where(food.length, i => happened[i] && (food[i] > 0 || (happened[i] >= DIED && happened[i] < CELL)));
    const after = at.map(i => food[i] + CHANGE[happened[i]]);
    const choice = io.symbols(new Model(2 * CHANGE.length, 3), at.map((i, k) => happened[i] * 2 + (after[k] < VISIBLE)));
    const out = food.slice();
    at.forEach((i, k) => { if (choice[k]) out[i] = choice[k] === 1 ? Math.max(after[k], 0) : 0; });
    return out;
  }

  function plantedNeighbours(food, i, width, height) {
    const x = i % width, y = (i - x) / width;
    let found = 0;
    for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
      if ((dx || dy) && x + dx >= 0 && x + dx < width && y + dy >= 0 && y + dy < height) found += food[i + dy * width + dx] >= SPROUT;
    }
    return found;
  }

  function halfOctave(value) {
    const top = 32 - Math.clz32(value);
    return (top - 1) * 2 + (top > 1 ? value >> (top - 2) & 1 : 0);
  }

  function grow(io, food, rate, share, tiles, width, height) {
    const {biome, isOpen} = tiles, out = food.slice();
    const plants = where(food.length, i => food[i] > 0);
    const context = plants.map(i => Math.floor(share[i] * (CLIMATE_LEVELS - 1) / FULL) * 2 + (food[i] < 2 * SPROUT));
    const withers = io.symbols(new Model(2 * CLIMATE_LEVELS, 2), context);
    plants.forEach((i, k) => {
      const half = food[i] >> 1, left = !withers[k] ? food[i] : half >= SPROUT ? half : 0;
      out[i] = isOpen[i] && left > 0 ? grown(left, biome[i], rate, share[i]) : left;
    });
    const chances = [], bare = where(food.length, i => {
      if (!isOpen[i] || out[i]) return false;
      const chance = rate * FERTILITY[biome[i]] * share[i] && rate * FERTILITY[biome[i]] * share[i] * plantedNeighbours(out, i, width, height);
      if (chance) chances.push(halfOctave(chance));
      return chance > 0;
    });
    const sprouts = io.symbols(new Model(CHANCE_LEVELS, 2), chances);
    bare.forEach((i, k) => { out[i] = sprouts[k] * SPROUT; });
    return out;
  }

  function codeFood(io, food, climate, tiles, width, height) {
    const [rate] = io.numbers(1);
    if (rate < 0 || rate > 100) throw damaged();
    if (rate) climate = codeClimate(io, climate);
    let out = bites(io, food, tiles.happened);
    if (rate) out = grow(io, out, rate, growthShare(climate, width, height), tiles, width, height);
    const at = positions(io, out.length), levels = io.integers(Model.integers(), zeros(at.length), false);
    at.forEach((i, k) => { out[i] = levels[k] * LEVEL; });
    return [out, climate];
  }

  function whatHappened(old, now, steps, owner, eaten) {
    const happened = Uint8Array.from(owner, id => (id ? CELL : 0));
    let animal = 0;
    old.forEach((kind, i) => { if (kind) happened[i] = (steps[animal++] === GONE ? DIED : LEFT) + Math.min(kind, 3) - 1; });
    now.forEach((kind, i) => {
      if (kind && !(happened[i] >= DIED && happened[i] < CELL)) happened[i] = HERE + Math.min(kind, 3) - 1;
    });
    for (const i of eaten) happened[i] = EATEN;
    return happened;
  }

  // -- organisms and events (compact_records.py) ---------------------------------------
  const ORIGINS = ['founder', 'birth', 'split'], COLUMNS = 5;
  const KINDS = ['move', 'birth', 'death', 'eat', 'attack', 'share'], BIRTH = 1, EAT = 3, ATTACK = 4, SHARE = 5;
  const NAMES_TYPE = [1, 0, 1, 0, 1, 0], STATES = 4, WIDTH = 7;

  function codeIds(io) {
    const [count] = io.numbers(1);
    if (count < 0) throw damaged();
    let last = -1;
    return Array.from(io.integers(Model.integers(), zeros(count), false), gap => (last += gap + 1));
  }

  function codeMerged(io, ids) {
    const model = Model.integers(2), sizes = io.integers(model, zeros(ids.length), false);
    const near = [];
    sizes.forEach((size, i) => {
      if (near.length + size > io.left) throw damaged();
      for (let k = 0; k < size; k++) near.push(ids[i]);
    });
    const others = io.integers(model, zeros(near.length).fill(1));
    let at = 0;
    return Array.from(sizes, size => near.slice(at, at + size).map(id => id - others[at++]));
  }

  function codeNew(io, owners, parents, tick) {
    const ids = codeIds(io), context = Uint8Array.from({length: ids.length * COLUMNS}, (_, k) => k % COLUMNS);
    const table = io.integers(Model.integers(COLUMNS), context), merged = codeMerged(io, ids);
    return ids.map((id, i) => {
      const [owner, parent, origin, age, children] = table.subarray(i * COLUMNS, (i + 1) * COLUMNS);
      if (!ORIGINS[origin]) throw damaged();
      return {id, owner: owner + (owners.get(id) || 0), parent: parent + (parents.get(id) || 0) || null,
        origin: ORIGINS[origin], birth_tick: tick - age, children, merged_from: merged[i]};
    });
  }

  function codeChanged(io, known) {
    const ids = codeIds(io), old = ids.map(id => known.get(String(id)));
    if (old.some(record => !record)) throw damaged();
    const more = io.integers(Model.integers(), zeros(ids.length));
    const flags = io.symbols(new Model(1, 2), zeros(ids.length)), differs = where(ids.length, i => flags[i]);
    const merged = codeMerged(io, differs.map(i => ids[i]));
    const found = old.map((record, i) => ({...record, children: record.children + more[i]}));
    differs.forEach((i, k) => { found[i].merged_from = merged[k]; });
    return found;
  }

  function codeOrganisms(io, known, vanished, owners, parents, tick) {
    const found = codeChanged(io, known).concat(codeNew(io, owners, parents, tick)).map(record => [String(record.id), record]);
    let gone = vanished.map(String);
    if (io.numbers(1)[0]) {
      const [odd, removed] = JSON.parse(io.text());
      found.push(...Object.entries(odd));
      gone = removed;
    }
    const after = new Map([...known, ...found]);
    for (const key of gone) after.delete(key);
    return after;
  }

  function codeEvents(io, cells, width) {
    const {at, owner, type, steps, children, state} = cells, count = at.length, context = [], usual = [];
    for (let kind = 0; kind < KINDS.length; kind++) for (let i = 0; i < count; i++) {
      const went = steps[i] === GONE ? 2 : Math.min(steps[i], 1);
      context.push((went * 2 + (children[i] > 0)) * STATES + state[i] + kind * 6 * STATES);
    }
    const flags = io.symbols(new Model(KINDS.length * 6 * STATES, 2), context), slots = where(flags.length, i => flags[i]);
    const ways = io.symbols(new Model(KINDS.length * (GONE + 1), GONE), slots.map(slot => {
      const kind = Math.floor(slot / count), i = slot % count;
      return kind * (GONE + 1) + (kind === BIRTH ? children[i] : steps[i]);
    }));
    slots.forEach((slot, k) => {
      const kind = Math.floor(slot / count), i = slot % count, x = at[i] % width, y = Math.floor(at[i] / width);
      usual.push([KINDS[kind], x, y, x + STEPS[ways[k]][0], y + STEPS[ways[k]][1], owner[i], type[i] * NAMES_TYPE[kind]]);
    });
    return {events: usual.concat(codeRows(io)), did: (kind, i) => flags[kind * count + i] === 1};
  }

  function codeRows(io) {
    const [count] = io.numbers(1);
    if (count < 0 || count * WIDTH > io.left) throw damaged();
    const steps = io.integers(Model.integers(WIDTH), Uint8Array.from({length: count * WIDTH}, (_, k) => k % WIDTH));
    const row = new Array(WIDTH).fill(0), found = [];
    for (let i = 0; i < count; i++) {
      for (let k = 0; k < WIDTH; k++) row[k] += steps[i * WIDTH + k];
      if (!KINDS[row[0]]) throw damaged();
      found.push([KINDS[row[0]], ...row.slice(1)]);
    }
    return found;
  }

  // -- animals and cells (compact_map.py) ----------------------------------------------
  const MEALS = [VISIBLE, 2 * FOOD_UNIT, 5 * FOOD_UNIT];

  function codeFauna(io, old, food, width, height) {
    const at = where(old.length, i => old[i]);
    const steps = io.symbols(new Model(16, GONE + 1), at.map(i => Math.min(old[i], 3) * 4 + digit(food[i], MEALS)));
    const guess = new Uint8Array(old.length);
    at.forEach((i, k) => { if (steps[k] !== GONE) guess[target(i, steps[k], width, height)] = old[i]; });
    return [patch(io, guess), steps];
  }

  function cellSteps(io, old, at) {
    const first = new Map(), size = new Map(), found = new Uint8Array(at.length);
    at.forEach((i, k) => {
      const id = old.organism[i];
      if (!first.has(id)) first.set(id, k);
      size.set(id, (size.get(id) || 0) + 1);
    });
    const lead = at.map(i => first.get(old.organism[i])), model = new Model(8 + GONE + 1, GONE + 1);
    const leaders = where(at.length, k => lead[k] === k), others = where(at.length, k => lead[k] !== k);
    io.symbols(model, leaders.map(k => (size.get(old.organism[at[k]]) === 1) * 4 + digit(old.energy[at[k]], [2, 5, 13])))
      .forEach((step, n) => { found[leaders[n]] = step; });
    io.symbols(model, others.map(k => 8 + found[lead[k]])).forEach((step, n) => { found[others[n]] = step; });
    return found;
  }

  function codeChanges(io, name, guess, at, context, contexts) {
    const change = io.integers(Model.integers(contexts), context, name !== 'bonds'), layer = new TYPES[name](guess.length);
    at.forEach((i, k) => { layer[i] = name === 'bonds' ? guess[i] ^ change[k] : guess[i] + change[k]; });
    return layer;
  }

  function codeIdentities(io, guess, at, came) {
    const differs = io.symbols(new Model(4, 2), came), layer = new guess.constructor(guess.length);
    at.forEach(i => { layer[i] = guess[i]; });
    const changed = at.filter((_, k) => differs[k]), steps = io.integers(Model.integers(), zeros(changed.length));
    let last = 0;
    changed.forEach((i, k) => { layer[i] = last += steps[k]; });
    return layer;
  }

  function codeCells(io, picture) {
    const {layers: old, width, height} = picture, tiles = width * height, at = where(tiles, i => old.owner[i]);
    const steps = cellSteps(io, old, at), kept = where(at.length, k => steps[k] !== GONE);
    const places = kept.map(k => target(at[k], steps[k], width, height)), guess = {}, came = new Uint8Array(tiles).fill(OTHER);
    for (const name of CELL_LAYERS) {
      guess[name] = new TYPES[name](tiles);
      kept.forEach((k, n) => { guess[name][places[n]] = old[name][at[k]]; });
    }
    kept.forEach((k, n) => { came[places[n]] = steps[k] ? MOVED : STAYED; });

    const births = io.symbols(new Model(16, GONE), kept.map(k => clip(old.energy[at[k]], 0, 31) >> 1));
    const mothers = where(births.length, n => births[n]), nests = mothers.map(n => target(places[n], births[n], width, height));
    for (const name of ['owner', 'species', 'organism']) {
      const given = mothers.map(n => guess[name][places[n]]);
      nests.forEach((nest, k) => { guess[name][nest] = given[k]; });
    }
    nests.forEach(nest => { came[nest] = BORN; });
    const motherIds = mothers.map(n => guess.organism[places[n]]);

    const children = new Uint8Array(at.length);
    kept.forEach((k, n) => { children[k] = births[n]; });
    const {events, did} = codeEvents(io, {at, steps, children, owner: at.map(i => old.owner[i]), type: at.map(i => old.cell_type[i]),
      state: at.map(i => (picture.food[i] >= VISIBLE) * 2 + (old.energy[i] >= 10))}, width);

    const layers = {owner: patch(io, guess.owner)}, now = where(tiles, i => layers.owner[i]);
    const how = now.map(i => (guess.owner[i] === layers.owner[i] ? came[i] : OTHER)), deeds = new Uint8Array(tiles);
    kept.forEach((k, n) => {
      deeds[places[n]] = did(EAT, k) ? 1 : did(ATTACK, k) ? 2 : did(SHARE, k) ? 3 : children[k] ? 4 : 0;
    });
    for (const name of ['species', 'cell_type', 'state', 'bonds']) layers[name] = codeChanges(io, name, guess[name], now, how, 4);
    layers.energy = codeChanges(io, 'energy', guess.energy, now, now.map((i, k) => how[k] * DEEDS + deeds[i]), 4 * DEEDS);
    layers.organism = codeIdentities(io, guess.organism, now, how);
    const parents = new Map(nests.map((nest, k) => [layers.organism[nest], motherIds[k]]));
    return {layers, events, parents, eaten: at.filter((_, k) => did(EAT, k))};
  }

  // -- messages ------------------------------------------------------------------------
  function checksum(layers, food) {
    let total = 0;
    for (const layer of [...LAYERS.map(name => layers[name]), food]) {
      let sum = 0;
      for (let i = 0; i < layer.length; i++) if (layer[i]) sum = (sum + Math.imul(layer[i], Math.imul(i, 2654435761) | 1)) | 0;
      total = (total * 31 + (sum >>> 0)) % 2 ** 32;
    }
    return total;
  }

  function check(io, picture) {
    if (io.numbers(1)[0] !== checksum(picture.layers, picture.food)) throw damaged("compact map does not match the server's");
  }

  function openTiles(layers) {
    return Uint8Array.from(layers.blocks, (block, i) => (!block && layers.env_material[i] < LAVA ? 1 : 0));
  }

  const biomeOf = layers => layers.env_biome.map(biome => Math.min(biome, BIOMES - 1));

  function codeDelta(io, old) {
    const {width, height} = old, tick = old.tick + io.numbers(1)[0];
    const [fauna, steps] = codeFauna(io, old.layers.fauna, old.food, width, height), blocks = patch(io, old.layers.blocks);
    const {layers: cells, events, parents, eaten} = codeCells(io, old);
    const layers = {...cells, fauna, blocks, env_biome: old.layers.env_biome, env_material: old.layers.env_material};
    const tiles = {biome: biomeOf(layers), isOpen: openTiles(layers), happened: whatHappened(old.layers.fauna, fauna, steps, cells.owner, eaten)};
    const [food, climate] = codeFood(io, old.food, old.climate, tiles, width, height);

    const owners = new Map();
    cells.organism.forEach((id, i) => { if (!owners.has(id)) owners.set(id, cells.owner[i]); });
    const vanished = [...new Set(old.layers.organism)].filter(id => id && !owners.has(id)).sort((a, b) => a - b);
    const organisms = codeOrganisms(io, old.organisms, vanished, owners, parents, tick);
    const picture = {width, height, tick, number: old.number + 1, layers, food, climate, organisms};
    if (picture.number % CHECK_EVERY === 0) check(io, picture);
    return {picture, events};
  }

  // -- snapshots -----------------------------------------------------------------------
  function neighbourRanks(codes) {
    const ranks = new Int32Array(codes ** 4);
    let count = 0;
    for (let a = 0; a < codes; a++) for (let b = a; b < codes; b++) for (let c = b; c < codes; c++) {
      for (let d = c; d < codes; d++) ranks[((a * codes + b) * codes + c) * codes + d] = count++;
    }
    return [ranks, count];
  }

  function codeCoarseFirst(io, beside, besides, width, height) {
    const [codes] = io.numbers(1);
    if (codes < 1 || codes > MAX_CODES) throw damaged();
    const [ranks, combinations] = neighbourRanks(codes + 1), found = new Uint8Array(width * height);
    const wide = width + 2 * COARSE, known = new Uint8Array(wide * (height + 2 * COARSE));
    function code(model, firstY, firstX, step, around, scale) {
      const tiles = [], context = [];
      for (let y = firstY; y < height; y += step) for (let x = firstX; x < width; x += step) {
        const [a, b, c, d] = around.map(([dy, dx]) => known[(y + dy + COARSE) * wide + x + dx + COARSE]).sort((p, q) => p - q);
        const rank = ranks[((a * (codes + 1) + b) * (codes + 1) + c) * (codes + 1) + d];
        tiles.push([x, y]);
        context.push((rank * besides + beside[y * width + x]) * SCALES + scale);
      }
      io.symbols(model, context).forEach((value, k) => {
        const [x, y] = tiles[k];
        found[y * width + x] = value;
        known[(y + COARSE) * wide + x + COARSE] = value + 1;
      });
    }
    const model = new Model(combinations * besides * SCALES, codes);
    code(model, 0, 0, COARSE, [[0, 0], [0, 0], [0, 0], [0, 0]], 0);
    for (let half = COARSE / 2; half; half >>= 1) {
      const scale = Math.min(half >> 1, 2) * 2, sides = [[-half, 0], [0, -half], [0, half], [half, 0]];
      code(model, half, half, 2 * half, [[-half, -half], [-half, half], [half, -half], [half, half]], scale);
      code(model, 0, half, 2 * half, sides, scale + 1);
      code(model, half, 0, 2 * half, sides, scale + 1);
    }
    return found;
  }

  function codeStartFood(io, kind, blocks, biome, share) {
    const context = Array.from(kind, (ground, i) => (ground * 2 + (blocks[i] > 0)) * CLIMATE_LEVELS + Math.floor(share[i] * (CLIMATE_LEVELS - 1) / FULL));
    const some = io.symbols(new Model(BIOMES * 4 * 2 * CLIMATE_LEVELS, 2), context), at = where(some.length, i => some[i]);
    const high = io.symbols(new Model(BIOMES, FOOD_LEVELS), at.map(i => biome[i]));
    const isMore = k => high[k] === FOOD_LEVELS - 1, usual = where(at.length, k => !isMore(k)), more = where(at.length, isMore);
    const food = new Int32Array(some.length);
    io.symbols(new Model(2, LEVEL), usual.map(k => +(high[k] === CAPACITY[biome[at[k]]] / LEVEL)))
      .forEach((low, n) => { food[at[usual[n]]] = high[usual[n]] * LEVEL + low; });
    io.integers(Model.integers(), zeros(more.length), false)
      .forEach((rest, n) => { food[at[more[n]]] = high[more[n]] * LEVEL + rest; });
    return food;
  }

  function codeStartCells(io, tiles) {
    const at = positions(io, tiles), found = {};
    for (const name of CELL_LAYERS) {
      const guess = name === 'species' ? Int16Array.from(found.owner) : new TYPES[name](tiles);
      found[name] = name === 'owner' || name === 'organism' ? codeIdentities(io, guess, at, zeros(at.length).fill(OTHER))
        : codeChanges(io, name, guess, at, zeros(at.length), 1);
    }
    return found;
  }

  function readSnapshot(ground, state) {
    let io = new Decoder(ground);
    const [width, height] = io.numbers(2), tiles = width * height;
    if (!(Math.min(width, height) > 0 && Math.max(width, height) <= MAX_SIDE)) throw damaged();
    const layers = {env_biome: codeCoarseFirst(io, zeros(tiles), 1, width, height)}, biome = biomeOf(layers);
    layers.env_material = codeCoarseFirst(io, biome, BIOMES, width, height);
    io.finish();

    io = new Decoder(state);
    const [tick, number, offset] = io.numbers(3), kind = biome.map((value, i) => value * 4 + Math.min(layers.env_material[i], 3));
    let last = 0;
    const base = Array.from(io.integers(Model.integers(), zeros(Math.ceil(width / GRID) * Math.ceil(height / GRID))), step => (last += step * BASE_STEP));
    const climate = {base, offset};
    layers.blocks = Uint8Array.from(io.integers(Model.integers(BIOMES * 4), kind, false));
    layers.fauna = patch(io, new Uint8Array(tiles));
    const food = codeStartFood(io, kind, layers.blocks, biome, growthShare(climate, width, height));
    Object.assign(layers, codeStartCells(io, tiles));
    const organisms = codeOrganisms(io, new Map(), [], new Map(), new Map(), tick);
    const picture = {width, height, tick, number, layers, food, climate, organisms};
    check(io, picture);
    io.finish();
    return picture;
  }

  class MapReceiver {
    constructor() {
      this.picture = null;
    }

    /* Returns {picture, events}. After an error the picture is what it was. */
    read(message) {
      const bytes = new Uint8Array(message);
      if (bytes.length < HEAD) throw damaged();
      const number = new DataView(bytes.buffer, bytes.byteOffset).getUint32(1, true), body = bytes.subarray(HEAD);
      let update;
      if (bytes[0] === SNAPSHOT) update = {picture: readSnapshot(body.subarray(0, number), body.subarray(number)), events: []};
      else if (bytes[0] === DELTA && this.picture && number === this.picture.number + 1) {
        const io = new Decoder(body);
        update = codeDelta(io, this.picture);
        io.finish();
      } else throw damaged('missed a part of the compact map');
      this.picture = update.picture;
      return update;
    }
  }

  root.CompactMap = {FOOD_UNIT, FORMAT, MapReceiver};
})(typeof window !== 'undefined' ? window : globalThis);

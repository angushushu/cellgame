/* The browser's reader for shared/entropy.py: see there how messages are coded.
 * All arithmetic is on whole numbers below 2^53, so it is the same as in Python.
 */
(function (root) {
  'use strict';

  const TOTAL_BITS = 15, TOTAL = 1 << TOTAL_BITS, LOW = 65536;
  const MAX_SYMBOLS = 1 << 24, EVIDENCE = 24, FIRST_BLOCK = 64;
  const SMALL = 16, INTEGER_SYMBOLS = 48;

  class CompactError extends Error {}

  function damaged(text) {
    return new CompactError(text || 'damaged compact message');
  }

  function lanesFor(symbols) {
    for (const [limit, lanes] of [[16384, 4], [65536, 16], [524288, 64]]) if (symbols < limit) return lanes;
    return 256;
  }

  /* What has followed each context so far. */
  class Model {
    constructor(contexts, size) {
      this.contexts = contexts;
      this.size = size;
      this.counts = new Float64Array(contexts * size);
      this.edges = new Float64Array(contexts * (size + 1));
      this.fresh = new Uint8Array(contexts);     // whether a context's edges fit its counts
    }

    static integers(contexts = 1) {
      const model = new Model(contexts, INTEGER_SYMBOLS);
      for (let c = 0; c < contexts; c++) model.counts[c * INTEGER_SYMBOLS] = 1;
      return model;
    }

    /* Where each symbol's share of TOTAL begins, for one context. */
    prepare(context) {
      const {size, counts, edges} = this, from = context * size, to = context * (size + 1);
      let sum = 0, best = 0;
      for (let k = 0; k < size; k++) {
        sum += counts[from + k] * EVIDENCE + 1;
        if (counts[from + k] > counts[from + best]) best = k;
      }
      let used = 0;
      for (let k = 0; k < size; k++) {
        const share = 1 + Math.floor((counts[from + k] * EVIDENCE + 1) * (TOTAL - size) / sum);
        edges[to + k + 1] = share;
        used += share;
      }
      edges[to + best + 1] += TOTAL - used;
      for (let k = 0; k < size; k++) edges[to + k + 1] += edges[to + k];
      this.fresh[context] = 1;
    }

    learn(context, values, start, end) {
      for (let i = start; i < end; i++) this.counts[context[i] * this.size + values[i]]++;
      this.fresh.fill(0);
    }
  }

  /* Reads a message. Ask for the same parts, in the same order, as shared/entropy.py's Decoder. */
  class Decoder {
    constructor(bytes) {
      this.bytes = bytes;
      this.at = 0;
      this.total = this.left = this.varint();
      if (this.total > MAX_SYMBOLS) throw damaged();
      this.lanes = lanesFor(this.total);
      this.states = this.words = [];
      if (this.total) {
        this.states = Float64Array.from({length: this.lanes}, () => this.number(4));
        if (this.states.some(state => state < LOW)) throw damaged();
        const count = this.varint();
        if (count * 2 > bytes.length - this.at) throw damaged();
        this.words = Float64Array.from({length: count}, () => this.number(2));
      }
      this.word = 0;
      this.bit = this.at * 8;
      this.scalars = Model.integers();
    }

    varint() {
      let value = 0;
      for (let scale = 1; scale <= 2 ** 28 && this.at < this.bytes.length; scale *= 128) {
        const byte = this.bytes[this.at++];
        value += (byte & 127) * scale;
        if (byte < 128) return value;
      }
      throw damaged();
    }

    number(size) {
      if (this.at + size > this.bytes.length) throw damaged();
      let value = 0;
      for (let k = size - 1; k >= 0; k--) value = value * 256 + this.bytes[this.at + k];
      this.at += size;
      return value;
    }

    /* One value below model.size for each context. */
    symbols(model, context) {
      const count = context.length, values = new Float64Array(count);
      if (count > this.left) throw damaged();
      for (let start = 0; start < count;) {
        const end = Math.min(count, start + Math.max(FIRST_BLOCK, start >> 2));
        for (let i = start; i < end; i++) values[i] = this.symbol(model, context[i], (this.total - this.left + i) % this.lanes);
        model.learn(context, values, start, end);
        start = end;
      }
      this.left -= count;
      return values;
    }

    symbol(model, context, lane) {
      if (!model.fresh[context]) model.prepare(context);
      const {edges, size} = model, from = context * (size + 1), state = this.states[lane], place = state % TOTAL;
      let low = 0, high = size;
      while (high - low > 1) {
        const middle = (low + high) >> 1;
        if (edges[from + middle] <= place) low = middle; else high = middle;
      }
      const begin = edges[from + low];
      let next = (edges[from + low + 1] - begin) * Math.floor(state / TOTAL) + place - begin;
      if (next < LOW) {
        if (this.word >= this.words.length) throw damaged();
        next = next * 65536 + this.words[this.word++];
      }
      this.states[lane] = next;
      return low;
    }

    integers(model, context, signed = true) {
      const values = this.symbols(model, context);
      for (let i = 0; i < values.length; i++) {
        let value = values[i];
        if (value >= SMALL) value = 2 ** (value - SMALL + 4) + this.plain(value - SMALL + 4);
        values[i] = !signed ? value : value % 2 ? -(value + 1) / 2 : value / 2;
      }
      return values;
    }

    plain(width) {
      if (this.bit + width > this.bytes.length * 8) throw damaged();
      let value = 0;
      for (let k = 0; k < width; k++, this.bit++) value = value * 2 + (this.bytes[this.bit >> 3] >> (7 - (this.bit & 7)) & 1);
      return value;
    }

    numbers(count) {
      return Array.from(this.integers(this.scalars, new Uint8Array(count)));
    }

    text() {
      const [length] = this.numbers(1);
      if (length < 0 || length > this.bytes.length) throw damaged();
      return new TextDecoder('utf-8', {fatal: true}).decode(Uint8Array.from({length}, () => this.plain(8)));
    }

    finish() {
      const rest = this.bytes.length * 8 - this.bit;
      if (this.left || this.word !== this.words.length || this.states.some(state => state !== LOW)
          || rest > 7 || this.plain(rest)) throw damaged();
    }
  }

  root.CompactEntropy = {CompactError, Decoder, Model, damaged};
})(typeof window !== 'undefined' ? window : globalThis);

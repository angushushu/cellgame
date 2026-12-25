/* Draws a Scene with WebGL 2. Load after gl_shaders.js and gl_scene.js.
 *
 * One frame: a shadow map from the sun, the world into a multisampled
 * half-float image, bloom, then a tone curve. Instances are uploaded only when
 * the world changes; between ticks the shaders animate them on their own.
 */
(function (root) {
  'use strict';
  const V = root.CellWorldView;
  if (!V || !V.GL || !V.GL.Scene) return;
  const {CHUNK, PROP_FLOATS, HARD, LEAFY, PLANTS, STRIDE, FLOATS, SHADERS, hash} = V.GL;
  /* From the finest to the cheapest; the view steps down when frames take too long.
     pixels limits the image, which is then stretched over the canvas; grass is
     the number of tufts along one side of the field around the camera, fur the
     number of shells over an animal that is close. */
  const QUALITY = [
    {pixels: 3.7e6, samples: 4, shadow: 2048, bloom: 5, air: 420, grass: 250, nooks: true, fur: 7}, {pixels: 2.2e6, samples: 4, shadow: 2048, bloom: 5, air: 420, grass: 180, nooks: true, fur: 5},
    {pixels: 1.3e6, samples: 4, shadow: 1024, bloom: 4, air: 260, grass: 110, nooks: true}, {pixels: 1.1e6, samples: 0, shadow: 1024, bloom: 0, air: 0, grass: 0},
    {pixels: .55e6, samples: 0, shadow: 512, bloom: 0, air: 0, grass: 0},
  ];
  // Finer trees and rocks, finer animals and fur: only while no more tiles than this are on screen, however sharp it is.
  const NATURE_VIEW = 6000, ANIMAL_VIEW = 1500, FUR_VIEW = 900;
  const TUFT = .3, SHORT = .2, BLADES = 5, PATCH = 12;      // tiles between tufts of grass, and of the short grass below; blades in each; tufts along a patch
  const FULL_GRASS = .8;      // the grass gets shorter from here to the edge of its field, which has to lie outside the picture
  const UNITS = {uHeight: 0, uShadow: 1, uNoise: 2, uBiome: 3, uLayers: 4, uShade: 5, uImage: 6, uBloom: 7, uTrail: 8, uDepth: 9, uNook: 10, uLeaves: 11};
  /* Light per page theme; the sun stands behind the left shoulder of the land. */
  const LOOKS = {
    dark: {sun: [-.66, .86, .02], sunColor: [3.05, 2.5, 1.8], sky: [.40, .53, .80], bounce: [.27, .21, .15], unknown: [.030, .034, .044], exposure: .72, bloom: .05, back: [0, 0, 0], haze: [.070, .080, .105], air: [.105, .135, .20, .34], cloudLow: [.012, .020, .040], cloudHigh: [.155, .185, .265]},
    light: {sun: [-.66, .95, .02], sunColor: [3.0, 2.6, 2.05], sky: [.52, .62, .82], bounce: [.34, .29, .23], unknown: [.62, .65, .70], exposure: .76, bloom: .035, back: [1, 1, 1], haze: [.90, .925, .955], air: [.62, .74, .92, .30], cloudLow: [.17, .38, .80], cloudHigh: [1.9, 1.9, 1.95]},
  };
  const length3 = a => Math.hypot(a[0], a[1], a[2]);
  const unit = a => { const l = length3(a) || 1; return [a[0] / l, a[1] / l, a[2] / l]; };
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];

  /* Where grass grows for a camera: height 0..1, tufts per side, the first tuft
     and the middle in tiles; null while the camera is too far away to see it.
     The short grass that fills the gaps comes in later, when tiles are larger. */
  function meadow(camera, width, height, most, gap = TUFT) {
    const grown = Math.max(0, Math.min(1, (camera.tile - 5.1 / gap) / 13)), [x, y, radius] = camera.footprint(width, height), side = Math.min(most, Math.ceil(2 * radius / FULL_GRASS / gap));
    return grown && side ? {grown, side, x, y, gap} : null;
  }
  /* The square patches of a field, PATCH tufts long, that can be seen and where grass
     grows: the number of the first tuft of each, one pair after another. */
  function patches({side, x, y, gap}, camera, terrain) {
    const span = PATCH * gap, reach = side * gap / 2, out = [], ends = v => [Math.floor((v - reach) / span), Math.floor((v + reach) / span)], [[i0, i1], [j0, j1]] = [ends(x), ends(y)];
    for (let j = j0; j <= j1; j++) for (let i = i0; i <= i1; i++) {
      const cx = (i + .5) * span, cy = (j + .5) * span, off = v => Math.max(0, Math.abs(v) - span / 2);
      if (Math.hypot(off(cx - x), off(cy - y)) > reach || !terrain.turf(i * span, j * span, (i + 1) * span, (j + 1) * span)) continue;
      if (camera.sees(cx, terrain.heightAt(cx, cy) + .2, cy, span * .75 + 1.5)) out.push(i * PATCH, j * PATCH);
    }
    return out;
  }

  class Renderer {
    /* Throws when the browser cannot draw this; the caller then keeps the canvas view. */
    constructor(canvas) {
      const gl = canvas.getContext('webgl2', {alpha: false, antialias: false, depth: false, powerPreference: 'high-performance'});
      if (!gl) throw new Error('no WebGL 2');
      if (!gl.getExtension('EXT_color_buffer_float') && !gl.getExtension('EXT_color_buffer_half_float')) throw new Error('no half-float targets');
      this.canvas = canvas; this.gl = gl; this.programs = {}; this.textures = {}; this.targets = null; this.versions = new Map(); this.scene = null; this.quality = 0;
      this.stats = {draws: 0, triangles: 0};
      const info = gl.getExtension('WEBGL_debug_renderer_info');
      this.device = String(gl.getParameter(info ? info.UNMASKED_RENDERER_WEBGL : gl.RENDERER));
      this.software = /swiftshader|llvmpipe|softpipe|software|basic render/i.test(this.device);
      // Start every program first, so the driver can compile them side by side.
      const started = Object.entries(SHADERS).map(([name, sources]) => [name, this.compile(sources)]);
      for (const [name, job] of started) this.programs[name] = this.link(name, job);
      this.library = V.GL.library(); this.making = V.GL.refine(this.library.near); this.meshes = {};
      this.empty = gl.createVertexArray();
      this.noise(); this.foliage({size: 1, data: new Uint8Array(4)}, 1); this.shadowMap(QUALITY[0].shadow); this.buildAir();
    }
    compile([vertex, fragment]) {
      const gl = this.gl, program = gl.createProgram(), shaders = [];
      for (const [type, source] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]]) {
        const shader = gl.createShader(type);
        gl.shaderSource(shader, source); gl.compileShader(shader); gl.attachShader(program, shader);
        shaders.push(shader);
      }
      gl.linkProgram(program);
      return {program, shaders};
    }
    link(name, {program, shaders}) {
      const gl = this.gl;
      if (!gl.getProgramParameter(program, gl.LINK_STATUS) && !gl.isContextLost())
        throw new Error(name + ': ' + (shaders.map(s => gl.getShaderInfoLog(s)).join('') || gl.getProgramInfoLog(program)));
      const uniforms = {}, count = gl.getProgramParameter(program, gl.ACTIVE_UNIFORMS) || 0;
      for (let i = 0; i < count; i++) {
        const u = gl.getActiveUniform(program, i);
        uniforms[u.name.replace('[0]', '')] = {at: gl.getUniformLocation(program, u.name), type: u.type};
      }
      return {program, uniforms};
    }
    use(name, extra) {
      const gl = this.gl, {program, uniforms} = this.programs[name];
      gl.useProgram(program);
      for (const [key, {at, type}] of Object.entries(uniforms)) {
        if (key in UNITS) { gl.uniform1i(at, UNITS[key]); continue; }
        const value = extra && key in extra ? extra[key] : this.frame[key];
        if (value === undefined) continue;
        if (type === gl.FLOAT) gl.uniform1f(at, value); else if (type === gl.FLOAT_VEC2) gl.uniform2fv(at, value);
        else if (type === gl.FLOAT_VEC3) gl.uniform3fv(at, value); else if (type === gl.FLOAT_VEC4) gl.uniform4fv(at, value); else if (type === gl.FLOAT_MAT4) gl.uniformMatrix4fv(at, false, value);
      }
    }

    // -- textures and buffers ------------------------------------------------
    texture(name, w, h, data, {internal, format, type, linear, repeat, levels = repeat ? 9 : 1}) {
      const gl = this.gl;
      let t = this.textures[name];
      if (!t || t.w !== w || t.h !== h) {
        if (t) gl.deleteTexture(t.id);
        t = this.textures[name] = {id: gl.createTexture(), w, h};
        gl.activeTexture(gl.TEXTURE0 + UNITS[name]); gl.bindTexture(gl.TEXTURE_2D, t.id);
        gl.texStorage2D(gl.TEXTURE_2D, levels, internal, w, h);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, levels > 1 ? gl.LINEAR_MIPMAP_LINEAR : linear ? gl.LINEAR : gl.NEAREST);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, linear ? gl.LINEAR : gl.NEAREST);
        for (const side of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T]) gl.texParameteri(gl.TEXTURE_2D, side, repeat ? gl.REPEAT : gl.CLAMP_TO_EDGE);
      } else { gl.activeTexture(gl.TEXTURE0 + UNITS[name]); gl.bindTexture(gl.TEXTURE_2D, t.id); }
      gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
      gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, w, h, format, type, data);
      if (levels > 1) gl.generateMipmap(gl.TEXTURE_2D);
    }
    /* The picture of leaves; a dot stands in for it until it is painted. */
    foliage({size, data}, levels) { const gl = this.gl; this.texture('uLeaves', size, size, data, {internal: gl.RGBA8, format: gl.RGBA, type: gl.UNSIGNED_BYTE, linear: true, levels}); }
    /* Four channels of seamless noise, stretched to the full range. */
    noise() {
      const gl = this.gl, N = 256, out = new Uint8Array(N * N * 4), field = new Float32Array(N * N);
      for (let c = 0; c < 4; c++) {
        field.fill(0);
        for (let octave = 0, cells = 8, gain = 1; octave < 4; octave++, cells *= 2, gain *= .55) {
          const size = N / cells, lattice = new Float32Array(cells * cells).map((_, i) => hash(i % cells, Math.floor(i / cells), 300 + c * 10 + octave));
          for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) {
            const gx = x / size, gy = y / size, i = Math.floor(gx), j = Math.floor(gy), u = gx - i, v = gy - j, s = u * u * (3 - 2 * u), t = v * v * (3 - 2 * v);
            const at = (a, b) => lattice[(b % cells) * cells + a % cells];
            field[y * N + x] += gain * ((at(i, j) * (1 - s) + at(i + 1, j) * s) * (1 - t) + (at(i, j + 1) * (1 - s) + at(i + 1, j + 1) * s) * t);
          }
        }
        let low = Infinity, high = -Infinity;
        for (const v of field) { low = Math.min(low, v); high = Math.max(high, v); }
        for (let i = 0; i < N * N; i++) out[i * 4 + c] = 255 * (field[i] - low) / (high - low);
      }
      this.texture('uNoise', N, N, out, {internal: gl.RGBA8, format: gl.RGBA, type: gl.UNSIGNED_BYTE, linear: true, repeat: true});
    }
    /* Go on making the finer models for a few milliseconds. */
    refine(ms) {
      const end = performance.now() + ms;
      while (this.making && performance.now() < end) {
        if (this.making.next().done) this.making = null;
        if (this.library.near.leaves && this.textures.uLeaves.w === 1) this.foliage(this.library.near.leaves, 5);
      }
    }
    /* The name of a model with fewer ('~') or more ('^') faces, where there is one. */
    model(name, look) {
      const [, kind, number] = name.match(/^([a-z]+)(\d+)$/), all = {'~': this.library.far, '^': this.library.near}[look];
      return all && all[kind] && all[kind][number] ? name + look : name;
    }
    mesh(name) {
      if (this.meshes[name]) return this.meshes[name];
      const gl = this.gl, [, kind, number, look] = name.match(/^([a-z]+)(\d+)([~^]?)$/);
      const source = ({'~': this.library.far, '^': this.library.near}[look] || this.library)[kind][number];
      const buffer = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, buffer); gl.bufferData(gl.ARRAY_BUFFER, source.vertices, gl.STATIC_DRAW);
      return (this.meshes[name] = {buffer, count: source.count});
    }
    /* A vertex array that joins a mesh with a buffer of instances. */
    pair(key, meshName, instances) {
      const all = this.pairs || (this.pairs = {});
      if (all[key] && all[key].instances === instances) return all[key];
      const gl = this.gl, mesh = this.mesh(meshName), vao = gl.createVertexArray(), bytes = STRIDE * 4;
      gl.bindVertexArray(vao); gl.bindBuffer(gl.ARRAY_BUFFER, mesh.buffer);
      for (const [slot, size, offset] of [[0, 3, 0], [1, 3, 12], [2, 3, 24], [3, 3, 36]]) { gl.enableVertexAttribArray(slot); gl.vertexAttribPointer(slot, size, gl.FLOAT, false, bytes, offset); }
      for (let k = 0; k < 4; k++) { gl.enableVertexAttribArray(4 + k); gl.vertexAttribDivisor(4 + k, 1); }
      return (all[key] = {vao, mesh, instances, offset: -1});
    }
    draw(pair, count, first = 0) {
      if (count <= 0) return;
      const gl = this.gl;
      gl.bindVertexArray(pair.vao);
      if (pair.offset !== first) {
        gl.bindBuffer(gl.ARRAY_BUFFER, pair.instances.buffer);
        for (let k = 0; k < 4; k++) gl.vertexAttribPointer(4 + k, 4, gl.FLOAT, false, FLOATS * 4, first * FLOATS * 4 + k * 16);
        pair.offset = first;
      }
      gl.drawArraysInstanced(gl.TRIANGLES, 0, pair.mesh.count, count);
      this.stats.draws++; this.stats.triangles += pair.mesh.count / 3 * count;
    }
    /* Send a list to the card if it changed since the last time. */
    instances(key, list, count) {
      const gl = this.gl, all = this.lists || (this.lists = {});
      let entry = all[key];
      if (!entry) entry = all[key] = {buffer: gl.createBuffer(), size: 0, version: -1, source: null};
      if (entry.version !== list.version || entry.source !== list) {
        const used = list.data.subarray(0, count * FLOATS); gl.bindBuffer(gl.ARRAY_BUFFER, entry.buffer);
        if (used.byteLength > entry.size) { entry.size = list.data.byteLength; gl.bufferData(gl.ARRAY_BUFFER, entry.size, gl.DYNAMIC_DRAW); }
        gl.bufferSubData(gl.ARRAY_BUFFER, 0, used); entry.version = list.version; entry.source = list;
      }
      return entry;
    }
    buildAir() {
      const data = new Float32Array(FLOATS * QUALITY[0].air);
      for (let i = 0; i < QUALITY[0].air; i++) data.set([hash(i, 1, 1), hash(i, 2, 1), hash(i, 3, 1), 0], i * FLOATS);
      this.air = {data, version: 0};
    }
    /* Crumbs of land in a loose belt around the big one, below its rim. */
    buildIslets(width, height) {
      const count = 16, data = new Float32Array(FLOATS * count), size = Math.max(width, height), round = 2 * (width + height);
      for (let i = 0; i < count; i++) {
        const at = (i * 5 % count + hash(i, 1, 601) * .8) / count * round, scale = size * (.008 + .022 * hash(i, 2, 601) ** 2), out = scale * 1.6 + size * (.02 + .13 * hash(i, 3, 601)), low = -scale - size * (.01 + .06 * hash(i, 4, 601));
        const [x, y] = at < width ? [at, -out] : at < width + height ? [width + out, at - width] : at < 2 * width + height ? [2 * width + height - at, height + out] : [-out, round - at];
        data.set([x, low, y, scale, hash(i, 5, 601) * 6.28, hash(i, 6, 601) * 6.28], i * FLOATS);
      }
      this.islets = {data, version: 0, count};
    }
    /* Ground patches at two finenesses, and the torn edge of the land. */
    buildLand(width, height) {
      const gl = this.gl; this.land = {};
      for (const [name, n] of [['fine', 32], ['coarse', 16]]) {
        const v = [];
        for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) { const a = x / n, b = y / n, c = (x + 1) / n, d = (y + 1) / n; v.push(a, b, a, d, c, d, a, b, c, d, c, b); }
        const vao = gl.createVertexArray(), buffer = gl.createBuffer(), patches = gl.createBuffer();
        gl.bindVertexArray(vao); gl.bindBuffer(gl.ARRAY_BUFFER, buffer); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(v), gl.STATIC_DRAW);
        gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
        gl.bindBuffer(gl.ARRAY_BUFFER, patches); gl.enableVertexAttribArray(4); gl.vertexAttribPointer(4, 4, gl.FLOAT, false, 0, 0); gl.vertexAttribDivisor(4, 1);
        this.land[name] = {vao, patches, count: v.length / 2};
      }
      const deep = Math.max(5, Math.min(width, height) * .075), levels = [0, .035, .1, .2, .34, .52, .74, 1].map(t => t * deep), step = Math.max(1, Math.round(Math.max(width, height) / 160)), v = [];
      const ring = [];
      for (let x = 0; x < width; x += step) ring.push([x, 0]);
      for (let y = 0; y < height; y += step) ring.push([width, y]);
      for (let x = width; x > 0; x -= step) ring.push([x, height]);
      for (let y = height; y > 0; y -= step) ring.push([0, y]);
      const at = (k, level) => {
        const [x, y] = ring[k % ring.length], z = levels[level], n = hash(k % ring.length, level, 501), wide = hash(Math.floor((k % ring.length) / 5), 0, 502);
        const inset = level ? 1 - (z * (.04 + .24 * wide) + n * Math.min(.6, z * .4)) / (Math.min(width, height) / 2) : 1;
        const drop = level > 1 ? z * (.82 + .36 * hash(k % ring.length, level, 503)) : z;
        return [width / 2 + (x - width / 2) * inset, height / 2 + (y - height / 2) * inset, drop, z / deep];
      };
      const face = (a, b, c) => {
        const p = q => [q[0], -q[2], q[1]], [A, B, C] = [p(a), p(b), p(c)];
        const n = unit(cross([B[0] - A[0], B[1] - A[1], B[2] - A[2]], [C[0] - A[0], C[1] - A[1], C[2] - A[2]]));
        for (const q of [a, b, c]) v.push(...q, ...n);
      };
      for (let k = 0; k < ring.length; k++) for (let l = 0; l + 1 < levels.length; l++) {
        const a = at(k, l), b = at(k + 1, l), c = at(k + 1, l + 1), d = at(k, l + 1);
        face(a, b, c); face(a, c, d);
      }
      const vao = gl.createVertexArray(), buffer = gl.createBuffer(); gl.bindVertexArray(vao); gl.bindBuffer(gl.ARRAY_BUFFER, buffer); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(v), gl.STATIC_DRAW);
      gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 4, gl.FLOAT, false, 28, 0); gl.enableVertexAttribArray(1); gl.vertexAttribPointer(1, 3, gl.FLOAT, false, 28, 16);
      this.land.cliff = {vao, count: v.length / 7, deep};
    }
    shadowMap(size) {
      const gl = this.gl;
      if (this.shadow) { gl.deleteTexture(this.shadow.id); gl.deleteFramebuffer(this.shadow.target); }
      const id = gl.createTexture(), target = gl.createFramebuffer();
      gl.activeTexture(gl.TEXTURE0 + UNITS.uShadow); gl.bindTexture(gl.TEXTURE_2D, id); gl.texStorage2D(gl.TEXTURE_2D, 1, gl.DEPTH_COMPONENT24, size, size);
      for (const [k, value] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE], [gl.TEXTURE_COMPARE_MODE, gl.COMPARE_REF_TO_TEXTURE], [gl.TEXTURE_COMPARE_FUNC, gl.LEQUAL]]) gl.texParameteri(gl.TEXTURE_2D, k, value);
      gl.bindFramebuffer(gl.FRAMEBUFFER, target); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.TEXTURE_2D, id, 0); gl.drawBuffers([gl.NONE]); gl.readBuffer(gl.NONE);
      this.shadow = {id, target, size};
    }
    /* Off-screen images for the current size and quality. */
    prepare(w, h) {
      const q = QUALITY[this.quality], t = this.targets;
      if (t && t.w === w && t.h === h && t.quality === this.quality) return t;
      const gl = this.gl;
      if (t) { for (const r of t.renderbuffers) gl.deleteRenderbuffer(r); for (const x of [t.color, ...t.bloom, ...(t.nook ? [t.nook] : [])]) { gl.deleteTexture(x.id); gl.deleteFramebuffer(x.target); } gl.deleteTexture(t.depth); if (t.scene) gl.deleteFramebuffer(t.scene); }
      if (this.shadow.size !== q.shadow) this.shadowMap(q.shadow);
      const image = (iw, ih) => {
        const id = gl.createTexture(), target = gl.createFramebuffer(); gl.activeTexture(gl.TEXTURE0 + UNITS.uImage); gl.bindTexture(gl.TEXTURE_2D, id); gl.texStorage2D(gl.TEXTURE_2D, 1, gl.RGBA16F, iw, ih);
        for (const [k, value] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, k, value);
        gl.bindFramebuffer(gl.FRAMEBUFFER, target); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, id, 0);
        return {id, target, w: iw, h: ih};
      };
      const depthImage = target => { const id = gl.createTexture(); gl.activeTexture(gl.TEXTURE0 + UNITS.uDepth); gl.bindTexture(gl.TEXTURE_2D, id); gl.texStorage2D(gl.TEXTURE_2D, 1, gl.DEPTH_COMPONENT24, w, h);
        for (const [k, value] of [[gl.TEXTURE_MIN_FILTER, gl.NEAREST], [gl.TEXTURE_MAG_FILTER, gl.NEAREST], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, k, value);
        gl.bindFramebuffer(gl.FRAMEBUFFER, target); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.TEXTURE_2D, id, 0); return id; };
      const next = {w, h, quality: this.quality, renderbuffers: [], bloom: [], color: image(w, h), scene: gl.createFramebuffer()}, samples = Math.min(q.samples, gl.getParameter(gl.MAX_SAMPLES));
      gl.bindFramebuffer(gl.FRAMEBUFFER, next.scene);
      const storage = (format, slot) => { const r = gl.createRenderbuffer(); gl.bindRenderbuffer(gl.RENDERBUFFER, r); gl.renderbufferStorageMultisample(gl.RENDERBUFFER, samples, format, w, h); gl.framebufferRenderbuffer(gl.FRAMEBUFFER, slot, gl.RENDERBUFFER, r); next.renderbuffers.push(r); };
      storage(gl.RGBA16F, gl.COLOR_ATTACHMENT0); storage(gl.DEPTH_COMPONENT24, gl.DEPTH_ATTACHMENT);
      if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE && !gl.isContextLost()) throw new Error('half-float image not supported');
      if (q.nooks) { next.depth = depthImage(next.color.target); next.nook = image(Math.max(1, w >> 1), Math.max(1, h >> 1)); }
      for (let k = 0, bw = w, bh = h; k < q.bloom; k++) { bw = Math.max(1, bw >> 1); bh = Math.max(1, bh >> 1); next.bloom.push(image(bw, bh)); }
      return (this.targets = next);
    }

    // -- a frame ---------------------------------------------------------------
    setScene(scene) { this.scene = scene; this.buildLand(scene.width, scene.height); this.buildIslets(scene.width, scene.height); this.stale = {land: true, shade: true, layers: true}; }
    /* Which textures the last scene update touched. */
    changed(what) { const s = this.stale || {}; this.stale = {land: s.land || what.land, shade: s.shade || what.shade, layers: s.layers || what.layers}; }
    upload() {
      const gl = this.gl, s = this.stale, t = this.scene.terrain, W = t.width, H = t.height;
      if (!s) return;
      const bytes = {internal: gl.RGBA8, format: gl.RGBA, type: gl.UNSIGNED_BYTE, linear: true};
      if (s.land) { this.texture('uHeight', W + 1, H + 1, t.heights, {internal: gl.R32F, format: gl.RED, type: gl.FLOAT}); this.texture('uBiome', W, H, t.biome, bytes); }
      const grey = {internal: gl.R8, format: gl.RED, type: gl.UNSIGNED_BYTE, linear: true};
      if (s.layers) { this.texture('uLayers', W, H, t.layers, bytes); this.texture('uTrail', W, H, t.trail, grey); }
      if (s.shade) this.texture('uShade', W, H, t.shade, grey);
      this.stale = null;
    }
    bind(name, id) { const gl = this.gl; gl.activeTexture(gl.TEXTURE0 + UNITS[name]); gl.bindTexture(gl.TEXTURE_2D, id); }
    /* Runs of neighbouring chunks inside the view, as [first, last + 1]. */
    visibleRuns(camera) {
      const W = this.scene.width, H = this.scene.height, columns = Math.ceil(W / CHUNK), rows = Math.ceil(H / CHUNK), runs = [], tiles = [];
      let start = -1;
      for (let c = 0; c < columns * rows; c++) {
        const cx = c % columns, cy = (c - cx) / columns, seen = camera.sees(Math.min(W, (cx + .5) * CHUNK), 1, Math.min(H, (cy + .5) * CHUNK), CHUNK * .72 + 3.5);
        if (seen) { tiles.push(cx * CHUNK, cy * CHUNK, CHUNK, 0); if (start < 0) start = c; } else if (start >= 0) { runs.push([start, c]); start = -1; }
      }
      if (start >= 0) runs.push([start, columns * rows]);
      return {runs, tiles};
    }
    sunMatrix(camera, sun) {
      const [cx, cy, radius] = camera.footprint(this.scene.width, this.scene.height), forward = [-sun[0], -sun[1], -sun[2]], right = unit(cross(forward, [0, 1, 0])), up = cross(right, forward), size = this.shadow.size;
      const center = [cx, .5, cy], snap = v => Math.round(v / (2 * radius) * size) / size * 2 * radius, x = snap(dot(center, right)), y = snap(dot(center, up)), z = dot(center, forward), far = radius * 1.6 + 8;
      return new Float32Array([right[0] / radius, up[0] / radius, forward[0] / far, 0, right[1] / radius, up[1] / radius, forward[1] / far, 0, right[2] / radius, up[2] / radius, forward[2] / far, 0, -x / radius, -y / radius, -z / far, 1]);
    }
    /* Draw plants and blocks. look: '~' models with fewer faces, '^' models with more, where there are any. */
    props(names, runs, look = '') {
      const s = this.scene.props;
      for (const name of names) {
        const batch = s.batches[name];
        if (!batch.count) continue;
        const model = this.model(name, look), pair = this.pair(model, model, this.instances(name, batch, batch.count));
        for (const [a, b] of runs) this.draw(pair, batch.starts[b] - batch.starts[a], batch.starts[a]);
      }
    }
    /* The part of a list of moving things that the camera sees, as a list of its own.
       keep(data, offset) may leave out more. */
    inView(name, list, camera, margin, keep) {
      const all = this.seen || (this.seen = {}), key = [list.version, camera.tile, ...camera.eye, ...camera.target].join(), old = all[name];
      if (old && old.key === key && old.source === list) return old;
      const heights = this.scene.terrain, out = old || (all[name] = {data: new Float32Array(FLOATS * 64), version: 0});
      Object.assign(out, {key, source: list, count: 0}); out.version++;
      for (let i = 0, from = 0; i < list.count; i++, from += FLOATS) {
        const d = list.data, x = (d[from] + d[from + 2]) / 2, y = (d[from + 1] + d[from + 3]) / 2;
        if ((keep && !keep(d, from)) || !camera.sees(x, heights.heightAt(x, y) + .5, y, margin + Math.hypot(d[from + 2] - d[from], d[from + 3] - d[from + 1]) / 2)) continue;
        if ((out.count + 1) * FLOATS > out.data.length) { const more = new Float32Array(out.data.length * 2); more.set(out.data); out.data = more; }
        out.data.set(d.subarray(from, from + FLOATS), out.count++ * FLOATS);
      }
      return out;
    }
    living(program, close, riders) {
      const s = this.scene, list = close ? this.inView('cells', s.cells, this.camera, 1.5) : s.cells, key = close ? 'cellsInView' : 'cells', cells = this.instances(key, list, list.count), shape = close ? 'cell0' : 'cell1';
      if (list.count) { this.use(program); this.draw(this.pair(key + shape, shape, cells), list.count); }
      if (s.necks.count) { this.use(program, {uGrow: -.13}); this.draw(this.pair('neck', 'cell1', this.instances('necks', s.necks, s.necks.count)), s.necks.count); }
      if (!riders) return;
      const some = (name, model, bit) => {
        const few = this.inView(name, s.cells, this.camera, 1.5, (d, at) => d[at + 11] & bit);
        if (few.count) { this.use('rider', {uRider: bit}); this.draw(this.pair(name, model, this.instances(name, few, few.count)), few.count); }
      };
      some('horns', 'horns0', 1);
      if (close) some('eyes', 'eyes0', 4);
    }
    wildlife(program, close, shells = 0) {
      const gl = this.gl;
      for (const kind of [1, 2, 3]) {
        const name = 'animal' + kind, list = this.inView(name, this.scene.animals[kind], this.camera, 3.5), model = this.model(name, close ? '^' : '');
        if (!list.count) continue;
        const {pivots, feet, stride} = this.library.animals[kind];
        const body = {uPivot: pivots.flat(), uFoot: feet.flat(), uStride: stride, uKind: kind}, pair = this.pair(model, model, this.instances(name, list, list.count));
        this.use(program, {...body, uShell: 0}); this.draw(pair, list.count);
        if (!shells) continue;
        // Shells of fur: every sample of a pixel is covered or not, so that no order is needed.
        gl.enable(gl.SAMPLE_ALPHA_TO_COVERAGE); gl.colorMask(true, true, true, false);
        for (let k = 1; k <= shells; k++) { this.use(program, {...body, uShell: k / shells}); this.draw(pair, list.count); }
        gl.disable(gl.SAMPLE_ALPHA_TO_COVERAGE); gl.colorMask(true, true, true, true);
      }
    }
    render(camera, w, h, {time, motion, theme, tile}) {
      const gl = this.gl, q = QUALITY[this.quality], t = this.prepare(w, h), look = LOOKS[theme], sun = unit(look.sun), s = this.scene, land = this.land;
      this.stats.draws = 0; this.stats.triangles = 0;
      if (this.canvas.width !== w || this.canvas.height !== h) { this.canvas.width = w; this.canvas.height = h; }
      this.upload(); this.camera = camera; this.refine(motion ? 3 : 30);
      const {runs, tiles} = this.visibleRuns(camera), close = tile > 15, wide = camera.width * camera.height / (tile * tile), detailed = tile > 7.5, fine = tile > 18 && wide < NATURE_VIEW && q.nooks ? '^' : '', matrix = this.sunMatrix(camera, sun);
      this.frame = {uView: matrix, uWorld: [s.width, s.height], uTime: time, uMotion: motion ? 1 : 0, uClock: motion ? time : 20, uWind: [.55, .35], uEye: camera.eye, uSun: sun, uSunColor: look.sunColor, uSkyColor: look.sky, uBounce: look.bounce,
        uShadowMatrix: matrix, uShadowTexel: 1 / this.shadow.size, uUnknown: look.unknown, uGrid: Math.max(0, Math.min(.07, (tile - 14) * .004)), uGlow: 1, uNear: Math.max(0, Math.min(1, (tile - 12) / 14)), uDeep: land.cliff.deep, uAir: look.air, uReach: camera.distance, uRelief: 1 + 1.9 * Math.max(0, Math.min(1, (14 - tile) / 7)), uGrow: detailed ? 0 : .09, uRider: 0};
      for (const name of ['uHeight', 'uBiome', 'uLayers', 'uShade', 'uNoise', 'uTrail', 'uLeaves']) this.bind(name, this.textures[name].id);
      gl.disable(gl.BLEND); gl.enable(gl.DEPTH_TEST); gl.depthFunc(gl.LESS); gl.depthMask(true); gl.enable(gl.CULL_FACE);
      // The sun's view.
      this.bind('uShadow', null); gl.bindFramebuffer(gl.FRAMEBUFFER, this.shadow.target); gl.viewport(0, 0, this.shadow.size, this.shadow.size); gl.clear(gl.DEPTH_BUFFER_BIT);
      gl.enable(gl.POLYGON_OFFSET_FILL); gl.polygonOffset(1.5, 3);
      this.use('propShadow'); this.props(HARD, runs, tile < 12 ? '~' : ''); this.props(LEAFY, runs, tile > 20 && fine || (tile < 12 ? '~' : ''));
      if (detailed) { this.living('cellShadow', false, false); this.wildlife('animalShadow', false); }
      gl.disable(gl.POLYGON_OFFSET_FILL);
      // The world.
      this.bind('uShadow', this.shadow.id); this.frame.uView = camera.matrix;
      gl.bindFramebuffer(gl.FRAMEBUFFER, t.scene); gl.viewport(0, 0, w, h); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      this.use('ground'); const patch = detailed ? land.fine : land.coarse; gl.bindVertexArray(patch.vao); gl.bindBuffer(gl.ARRAY_BUFFER, patch.patches); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(tiles), gl.STREAM_DRAW);
      gl.drawArraysInstanced(gl.TRIANGLES, 0, patch.count, tiles.length / 4); this.stats.draws++; this.stats.triangles += patch.count / 3 * tiles.length / 4;
      this.surroundings(camera, look);
      if (detailed) { if (motion && s.prints.until > time) this.tracks(); this.contacts(); }
      this.use('prop');
      this.props(HARD, runs, detailed ? close && fine : '~');
      // Leaves close by are cut out of cards. Every sample of a pixel is covered or not, so that no order is needed.
      if (fine) { gl.enable(gl.SAMPLE_ALPHA_TO_COVERAGE); gl.colorMask(true, true, true, false); }
      this.props(LEAFY, runs, detailed ? fine : '~');
      if (fine) { gl.disable(gl.SAMPLE_ALPHA_TO_COVERAGE); gl.colorMask(true, true, true, true); }
      if (tile > 5) { gl.disable(gl.CULL_FACE); this.props(PLANTS, runs, close ? fine : '~'); gl.enable(gl.CULL_FACE); }
      this.grass(camera, q.grass);
      this.ghosts(close); this.living('cell', close, detailed); this.wildlife('animal', tile > 18 && wide < ANIMAL_VIEW, tile > 45 && wide < FUR_VIEW && q.fur || 0); this.effects(time, motion, camera, q, close);
      this.finish(t, look, theme, w, h, camera);
    }
    blend(source, target) { const gl = this.gl; gl.enable(gl.BLEND); gl.blendFuncSeparate(source, target, gl.ZERO, gl.ONE); gl.depthMask(false); }
    solid() { const gl = this.gl; gl.disable(gl.BLEND); gl.depthMask(true); }
    /* Clouds behind the land, then its torn edge, which fades into them. */
    surroundings(camera, look) {
      const gl = this.gl, cliff = this.land.cliff, wide = 1 / camera.zoomX, high = 1 / camera.zoomY;
      gl.depthFunc(gl.LEQUAL); gl.depthMask(false); gl.bindVertexArray(this.empty);
      this.use('cloud', {uForward: camera.forward, uRight: camera.right.map(v => v * wide), uUp: camera.up.map(v => v * high), uCloudLow: look.cloudLow, uCloudHigh: look.cloudHigh}); gl.drawArrays(gl.TRIANGLES, 0, 3);
      gl.depthFunc(gl.LESS); gl.depthMask(true); gl.enable(gl.BLEND); gl.blendFuncSeparate(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA, gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      this.use('cliff'); gl.bindVertexArray(cliff.vao); gl.drawArrays(gl.TRIANGLES, 0, cliff.count); gl.disable(gl.BLEND);
      this.use('islet'); const {count} = this.islets, crumbs = this.instances('islets', this.islets, count), half = count >> 1;
      this.draw(this.pair('islet0', 'islet0', crumbs), half); this.draw(this.pair('islet1', 'islet1', crumbs), count - half, half);
    }
    /* A field of blades over the grass in view; it grows in as the camera comes close. */
    grass(camera, most) {
      const gl = this.gl; gl.disable(gl.CULL_FACE);
      // One corner for all the tufts of a patch: the attribute moves on after that many.
      if (!this.turf) { this.turf = {vao: gl.createVertexArray(), buffer: gl.createBuffer()}; gl.bindVertexArray(this.turf.vao); gl.bindBuffer(gl.ARRAY_BUFFER, this.turf.buffer); gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0); gl.vertexAttribDivisor(0, PATCH * PATCH); }
      gl.bindVertexArray(this.turf.vao); gl.bindBuffer(gl.ARRAY_BUFFER, this.turf.buffer);
      for (const gap of [TUFT, SHORT]) {
        const field = meadow(camera, this.scene.width, this.scene.height, most, gap);
        if (!field) break;
        const corners = patches(field, camera, this.scene.terrain), count = corners.length / 2 * PATCH * PATCH;
        if (!count) continue;
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(corners), gl.STREAM_DRAW);
        this.use('blade', {uField: [PATCH, field.side * gap / 2, 0, gap], uLook: [field.grown * (gap === SHORT ? .75 : 1), field.x, field.y, 1 / (camera.tile * camera.distance)]});
        gl.drawArraysInstanced(gl.TRIANGLES, 0, 3 * BLADES, count); this.stats.draws++; this.stats.triangles += BLADES * count;
      }
      gl.enable(gl.CULL_FACE);
    }
    tracks() {
      const gl = this.gl, s = this.scene; this.blend(gl.DST_COLOR, gl.ZERO); gl.enable(gl.POLYGON_OFFSET_FILL); gl.polygonOffset(-2, -6);
      this.use('print'); this.draw(this.pair('prints', 'strip0', this.instances('prints', s.prints, s.prints.size)), s.prints.size); gl.disable(gl.POLYGON_OFFSET_FILL); this.solid();
    }
    contacts() {
      const gl = this.gl, s = this.scene; this.blend(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
      this.use('contact', {uSpread: .74, uThrough: 1}); this.draw(this.pair('cellContact', 'disc0', this.instances('cells', s.cells, s.cells.count)), s.cells.count);
      this.use('contact', {uSpread: .5, uThrough: 0});
      for (const kind of [1, 2, 3]) { const name = 'animal' + kind, list = this.inView(name, s.animals[kind], this.camera, 3.5); if (list.count) this.draw(this.pair(name + 'Contact', 'disc0', this.instances(name, list, list.count)), list.count); }
      this.solid();
    }
    /* Cells behind trees and rocks show through; drawn before the cells themselves. */
    ghosts(close) { const gl = this.gl; this.blend(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA); gl.depthFunc(gl.GREATER); this.living('ghost', false, false); gl.depthFunc(gl.LESS); this.solid(); }
    effects(time, motion, camera, q, close) {
      const gl = this.gl, s = this.scene;
      if (!motion) return;
      if (s.particles.until > time) { this.use('particle'); this.draw(this.pair('droplet0', 'droplet0', this.instances('particles', s.particles, s.particles.size)), s.particles.size); }
      this.blend(gl.ONE, gl.ONE);
      if (s.rings.until > time) { this.use('ring'); this.draw(this.pair('ring', 'disc0', this.instances('rings', s.rings, s.rings.size)), s.rings.size); }
      if (close && q.air) { gl.disable(gl.CULL_FACE); this.use('air', {uAround: [camera.target[0], camera.target[2], Math.min(60, Math.max(14, camera.distance * .9))]}); this.draw(this.pair('air', 'disc0', this.instances('air', this.air, q.air)), q.air); gl.enable(gl.CULL_FACE); }
      this.solid();
    }
    finish(t, look, theme, w, h, camera) {
      const gl = this.gl, screen = (target, tw, th) => { gl.bindFramebuffer(gl.FRAMEBUFFER, target); gl.viewport(0, 0, tw, th); gl.drawArrays(gl.TRIANGLES, 0, 3); };
      gl.bindFramebuffer(gl.READ_FRAMEBUFFER, t.scene); gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER, t.color.target); gl.blitFramebuffer(0, 0, w, h, 0, 0, w, h, gl.COLOR_BUFFER_BIT | (t.nook ? gl.DEPTH_BUFFER_BIT : 0), gl.NEAREST);
      gl.bindFramebuffer(gl.READ_FRAMEBUFFER, t.scene); gl.invalidateFramebuffer(gl.READ_FRAMEBUFFER, [gl.COLOR_ATTACHMENT0, gl.DEPTH_ATTACHMENT]);
      gl.disable(gl.DEPTH_TEST); gl.disable(gl.CULL_FACE); gl.bindVertexArray(this.empty); this.bind('uBloom', null); this.bind('uNook', null);
      if (t.nook) { this.bind('uDepth', t.depth); this.use('nook', {uLens: [camera.near, camera.far, 1 / camera.zoomX, 1 / camera.zoomY], uTexel: [1 / w, 1 / h]}); screen(t.nook.target, t.nook.w, t.nook.h); this.bind('uNook', t.nook.id); }
      let from = t.color;
      t.bloom.forEach((level, k) => { this.bind('uImage', from.id); this.use('down', {uTexel: [1 / from.w, 1 / from.h], uKeep: k ? 0 : 1.6}); screen(level.target, level.w, level.h); from = level; });
      gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE);
      for (let k = t.bloom.length - 1; k > 0; k--) { this.bind('uImage', t.bloom[k].id); this.use('up', {uTexel: [1 / t.bloom[k].w, 1 / t.bloom[k].h]}); screen(t.bloom[k - 1].target, t.bloom[k - 1].w, t.bloom[k - 1].h); }
      gl.disable(gl.BLEND); this.bind('uImage', t.color.id); if (t.bloom.length) this.bind('uBloom', t.bloom[0].id);
      const side = Math.max(w, h);
      this.use('composite', {uNooks: t.nook ? 1 : 0, uTexel: t.nook ? [1 / t.nook.w, 1 / t.nook.h] : [0, 0], uBloomAmount: t.bloom.length ? look.bloom : 0, uExposure: look.exposure, uLightPage: theme === 'light' ? 1 : 0, uBack: look.back, uHaze: look.haze, uAspect: [w / side * 1.6, h / side * 1.6]});
      screen(null, w, h);
    }
  }
  Object.assign(V.GL, {Renderer, QUALITY, LOOKS, TUFT, SHORT, PATCH, meadow, patches});
})(typeof window === 'undefined' ? globalThis : window);

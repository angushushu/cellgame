/* The 2.5D view of CellWorldView.WorldView drawn in 3D with WebGL 2.
 * Load last, after world_view_25d.js and the gl_*.js files.
 *
 * It takes over renderIso, picking and the camera when the browser has a real
 * graphics card; otherwise, or when drawing turns out too slow, everything
 * stays with the canvas version in world_view_25d.js. The picture is drawn
 * off screen and copied into the view's canvas, so overlays keep working.
 * Purely visual: the world stays a 2D grid.
 *
 * localStorage 'cellgame.renderer' = 'canvas' turns it off, 'gl' forces it.
 */
(function (root) {
  'use strict';
  const V = root.CellWorldView;
  if (!V || !V.GL || !V.GL.Renderer) return;
  const {Scene, Renderer, QUALITY} = V.GL, P = V.WorldView.prototype;
  const FOV = 26 * Math.PI / 180, YAW = Math.PI / 4;
  const PITCH_FAR = 44 * Math.PI / 180, PITCH_NEAR = 36 * Math.PI / 180;   // looking down from afar, across from close by
  const PITCH_RANGE = [24 * Math.PI / 180, 80 * Math.PI / 180];
  const FIT_LEVEL = 3;              // about the mean height of the land, for the view of the whole map
  const PICK_HEIGHT = .2;           // pointer picks tiles slightly above the ground
  const SLOW_FRAME = 30, SLOW_FRAMES = 45, HOPELESS_FRAME = 90;   // ms, frames in a row, ms
  const PHONE_QUALITY = 2;      // where a touch screen starts: small, and it runs on a battery

  const add = (a, b, k) => [a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k];
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];

  /* A camera that looks at target (x, height, y) from a distance. */
  class Camera {
    constructor(target, distance, yaw, pitch, width, height) {
      const cp = Math.cos(pitch), sp = Math.sin(pitch), cy = Math.cos(yaw), sy = Math.sin(yaw);
      this.target = target; this.distance = distance; this.width = width; this.height = height;
      this.forward = [-cp * cy, -sp, -cp * sy]; this.right = [sy, 0, -cy]; this.up = [-sp * cy, cp, -sp * sy];
      this.eye = add(target, this.forward, -distance);
      this.zoomY = 1 / Math.tan(FOV / 2); this.zoomX = this.zoomY * height / width;
      const near = distance * .12, far = distance * 4 + 60, a = (far + near) / (far - near), b = -2 * far * near / (far - near);
      this.near = near; this.far = far;
      const {right: r, up: u, forward: f, eye: e} = this, x = this.zoomX, y = this.zoomY;
      this.matrix = new Float32Array([x * r[0], y * u[0], a * f[0], f[0], x * r[1], y * u[1], a * f[1], f[1], x * r[2], y * u[2], a * f[2], f[2],
        -x * dot(r, e), -y * dot(u, e), -a * dot(f, e) + b, -dot(f, e)]);
    }
    /* World point to canvas pixel. */
    project(x, h, y) {
      const v = [x - this.eye[0], h - this.eye[1], y - this.eye[2]], depth = Math.max(1e-6, dot(v, this.forward));
      return [(dot(v, this.right) / depth * this.zoomX * .5 + .5) * this.width, (.5 - dot(v, this.up) / depth * this.zoomY * .5) * this.height];
    }
    /* Canvas pixel to the point {x, y} where its ray meets the plane at a height. */
    ground(px, py, h) {
      const nx = (px / this.width * 2 - 1) / this.zoomX, ny = (1 - py / this.height * 2) / this.zoomY;
      const ray = add(add(this.forward, this.right, nx), this.up, ny), t = (h - this.eye[1]) / Math.min(-1e-6, ray[1]);
      return {x: this.eye[0] + ray[0] * t, y: this.eye[2] + ray[2] * t};
    }
    sees(x, h, y, radius) {
      const v = [x - this.eye[0], h - this.eye[1], y - this.eye[2]], depth = dot(v, this.forward);
      return depth > -radius && Math.abs(dot(v, this.right)) * this.zoomX < depth + radius * Math.hypot(1, this.zoomX) &&
        Math.abs(dot(v, this.up)) * this.zoomY < depth + radius * Math.hypot(1, this.zoomY);
    }
    /* Pixels per tile at the target. */
    get tile() { return this.height / 2 * this.zoomY / this.distance; }
    /* Middle and radius of the land on screen, for the shadow map. */
    footprint(width, height) {
      const xs = [], ys = [];
      for (const [px, py] of [[0, 0], [this.width, 0], [0, this.height], [this.width, this.height]]) {
        const p = this.ground(px, py, .5); xs.push(Math.max(0, Math.min(width, p.x))); ys.push(Math.max(0, Math.min(height, p.y)));
      }
      const cx = (Math.min(...xs) + Math.max(...xs)) / 2, cy = (Math.min(...ys) + Math.max(...ys)) / 2;
      return [cx, cy, Math.max(6, ...xs.map((x, k) => Math.hypot(x - cx, ys[k] - cy))) + 3];
    }
  }
  /* The distance from which the whole land just fits. */
  function fitDistance(width, height, yaw, pitch, cw, ch, level = .4) {
    const deep = Math.min(width, height) * .045;
    let distance = width + height;
    for (let step = 0; step < 14; step++) {
      const camera = new Camera([width / 2, level, height / 2], distance, yaw, pitch, cw, ch);
      let need = 0;
      for (const [x, y] of [[0, 0], [width, 0], [0, height], [width, height]]) for (const h of [level + 2.5, -deep]) {
        const [px, py] = camera.project(x, h, y); need = Math.max(need, Math.abs(px / cw * 2 - 1) / .96, Math.abs(py / ch * 2 - 1) / .95);
      }
      distance *= need;
      if (Math.abs(need - 1) < .002) break;
    }
    return distance;
  }

  function preference() { try { return root.localStorage && root.localStorage.getItem('cellgame.renderer'); } catch (_) { return null; } }
  /* The renderer of a view: made on first use, null when this browser cannot. */
  P.renderer3d = function () {
    if (this.gl3 !== undefined) return this.gl3;
    this.gl3 = null;
    const wish = preference();
    if (wish === 'canvas' || !root.WebGL2RenderingContext) return null;
    try {
      const canvas = root.document.createElement('canvas'), renderer = new Renderer(canvas);
      if (renderer.software && wish !== 'gl') return null;       // a processor pretending to be a graphics card
      if (root.matchMedia && root.matchMedia('(pointer: coarse)').matches) renderer.quality = PHONE_QUALITY;
      canvas.addEventListener('webglcontextlost', event => { event.preventDefault(); this.leave3d(); });
      canvas.addEventListener('webglcontextrestored', () => { this.gl3 = undefined; if (this.data) this.update(this.data); });
      this.gl3 = {renderer, scene: null, data: null, yaw: YAW, tilt: 0, view: null, camera: null, times: [], drawn: 0, slow: 0, started: this.now()};
      this.gl3.forced = wish === 'gl';
    } catch (error) {
      if (root.console) root.console.warn('3D view unavailable, using the canvas view:', error.message);
    }
    return this.gl3;
  };
  P.is3d = function () { return this.isIso() && !!this.renderer3d(); };
  /* Give the view back to the canvas version. */
  P.leave3d = function () {
    this.gl3 = null;
    if (this.data) this.update(this.data);
  };

  const canvasView = {render: P.renderIso, ground: P.updateIsoGround, toWorld: P.isoScreenToWorld, refresh: P.refreshTheme, wheel: P.wheel, pinch: P.pinch, dragTo: P.dragTo, addEffects: P.addEffects, alongScreen: P.alongScreen, reset: P.reset};
  P.paintsItself = function () { return this.is3d(); };
  P.alwaysMoving = function () { return this.is3d(); };
  P.addEffects = function (events) { if (this.is3d()) this.scheduleFrame(); else canvasView.addEffects.call(this, events); };
  P.refreshTheme = function () { if (this.data && this.is3d()) this.render(); else canvasView.refresh.call(this); };
  P.updateIsoGround = function (events) {
    const g = this.is3d() && this.gl3;
    if (!g) { canvasView.ground.call(this); return; }
    if (g.data === this.data) return;
    if (!g.scene || g.scene.width !== this.width || g.scene.height !== this.height) {
      g.scene = new Scene(this.width, this.height); g.renderer.setScene(g.scene); g.view = null;
    }
    // After a sleep or a while in the 2D view: show what is there, do not replay what was missed.
    const away = this.clock3d() - g.scene.updatedAt > Math.max(2, 3.5 * g.scene.interval);
    g.renderer.changed(g.scene.update(this.data, events, this.clock3d(), this.effectsEnabled && !away, owner => this.colorOf(owner)));
    g.data = this.data;
  };
  P.clock3d = function () { return (this.now() - this.gl3.started) / 1000; };
  /* Where the camera should be, and where it is on its way there. */
  P.goal3d = function () {
    this.centerX = Math.max(0, Math.min(this.width, this.centerX));
    this.centerY = Math.max(0, Math.min(this.height, this.centerY));
    return {x: this.centerX, y: this.centerY, zoom: Math.log2(this.zoom), yaw: this.gl3.yaw, tilt: this.gl3.tilt};
  };
  P.cameraAt = function (v) {
    const g = this.gl3, w = this.canvas.width, h = this.canvas.height, key = w + 'x' + h, close = Math.max(0, Math.min(1, v.zoom / 3.4));
    const pitch = Math.max(PITCH_RANGE[0], Math.min(PITCH_RANGE[1], PITCH_FAR + (PITCH_NEAR - PITCH_FAR) * close + v.tilt));
    if (g.fitKey !== key) { g.fit = fitDistance(this.width, this.height, YAW, PITCH_FAR, w, h, FIT_LEVEL); g.fitKey = key; }
    const terrain = g.scene && g.scene.terrain, level = terrain ? terrain.middle + (terrain.heightAt(v.x, v.y) - terrain.middle) * close : FIT_LEVEL;
    return new Camera([v.x, level, v.y], g.fit / Math.pow(2, v.zoom), v.yaw, pitch, w, h);
  };
  P.moveCamera3d = function () {
    const g = this.gl3, goal = this.goal3d(), now = this.now();
    if (!g.view || !this.effectsEnabled) g.view = {...goal};
    else {
      const k = 1 - Math.exp(-Math.min(100, now - g.moved) / 95);
      for (const name of Object.keys(goal)) { const pull = this.drag && (name === 'x' || name === 'y') ? (this.drag.land ? 1 : 0) : k; g.view[name] += (goal[name] - g.view[name]) * pull; }
    }
    g.moved = now;
    g.moving = Object.keys(goal).some(name => Math.abs(goal[name] - g.view[name]) > (name === 'x' || name === 'y' ? .01 : .002));
    g.camera = this.cameraAt(g.view);
    return g.camera;
  };
  P.isoScreenToWorld = function (px, py, flat) {
    const g = this.is3d() && this.gl3;
    if (!g || !g.scene) return canvasView.toWorld.call(this, px, py);
    const camera = g.camera || this.moveCamera3d(), base = camera.target[1];
    return flat ? camera.ground(px, py, base) : this.pick3d(camera, px, py);
  };
  /* The land under a canvas pixel. */
  P.pick3d = function (camera, px, py) {
    const terrain = this.gl3.scene.terrain;
    let p = camera.ground(px, py, camera.target[1]);
    for (let k = 0; k < 6; k++) p = camera.ground(px, py, terrain.heightAt(p.x, p.y) + PICK_HEIGHT);
    return p;
  };
  P.canTurn = function () { return this.is3d(); };
  P.turnBy = function (yaw, tilt) {
    const g = this.gl3, base = PITCH_FAR;
    g.yaw += yaw; g.tilt = Math.max(PITCH_RANGE[0] - base, Math.min(PITCH_RANGE[1] - base, g.tilt + tilt));
    this.render();
  };
  P.alongScreen = function (way) { return canvasView.alongScreen.call(this, way, this.is3d() ? this.gl3.yaw : undefined); };
  P.reset = function () {
    if (this.is3d()) { this.gl3.yaw = YAW + 2 * Math.PI * Math.round((this.gl3.yaw - YAW) / (2 * Math.PI)); this.gl3.tilt = 0; }
    canvasView.reset.call(this);
  };
  P.wheel = function (event) {
    if (!this.is3d()) { canvasView.wheel.call(this, event); return; }
    // Zoom in small steps, keeping the land under the pointer where it is.
    const rect = this.canvas.getBoundingClientRect(), px = (event.clientX - rect.left) / rect.width * this.canvas.width, py = (event.clientY - rect.top) / rect.height * this.canvas.height;
    const step = Math.max(-1, Math.min(1, -event.deltaY * (event.deltaMode === 1 ? 20 : 1) / 240)), land = this.pick3d(this.cameraAt(this.goal3d()), px, py);
    const zoom = Math.max(1, Math.min(16, this.zoom * Math.pow(2, step)));
    this.zoom = Math.abs(zoom - 1) < .03 ? 1 : zoom;
    this.hold(land, px, py, () => this.goal3d());
    this.setZoom(this.zoom);
  };
  P.pinch = function (from, to, turn, rect) {
    if (!this.is3d()) { canvasView.pinch.call(this, from, to, turn, rect); return; }
    const place = p => [(p.x - rect.left) / rect.width * this.canvas.width, (p.y - rect.top) / rect.height * this.canvas.height];
    const land = this.pick3d(this.cameraAt(this.goal3d()), ...place(from));
    this.zoom = Math.max(1, Math.min(16, this.zoom * to.wide / from.wide)); this.gl3.yaw -= turn;
    this.hold(land, ...place(to), () => this.goal3d());
    this.setZoom(this.zoom);
  };
  /* Move the view until this point of the land is under a canvas pixel. Repeated,
     because the camera rises and falls with the hills it looks at. */
  P.hold = function (land, px, py, view) {
    for (let k = 0; k < 8; k++) {
      const p = this.pick3d(this.cameraAt(view()), px, py);
      if (!Number.isFinite(p.x + p.y)) return;
      this.centerX += land.x - p.x; this.centerY += land.y - p.y;
    }
  };
  P.dragTo = function (event, rect) {
    if (!this.is3d() || !this.gl3.view) { canvasView.dragTo.call(this, event, rect); return; }
    const g = this.gl3, drag = this.drag, wide = this.canvas.width / rect.width, high = this.canvas.height / rect.height;
    if (!drag.land) {      // take hold of what is on the screen now, even in the middle of a glide
      drag.land = this.pick3d(this.cameraAt(g.view), (drag.x - rect.left) * wide, (drag.y - rect.top) * high);
      this.centerX = g.view.x; this.centerY = g.view.y;
    }
    this.hold(drag.land, (event.clientX - rect.left) * wide, (event.clientY - rect.top) * high, () => ({...g.view, ...this.goal3d(), zoom: g.view.zoom, yaw: g.view.yaw, tilt: g.view.tilt}));
  };
  P.renderIso = function (time, hidden) {
    const g = this.is3d() && this.gl3;
    if (!g) { canvasView.render.call(this, time, hidden); return; }
    if (!g.scene) this.updateIsoGround();
    const ctx = this.context, camera = this.moveCamera3d(), ratio = Math.min(1, Math.sqrt(QUALITY[g.renderer.quality].pixels / (this.canvas.width * this.canvas.height)));
    const w = Math.max(2, Math.round(this.canvas.width * ratio)), h = Math.max(2, Math.round(this.canvas.height * ratio)), clock = this.clock3d();
    g.renderer.render(camera, w, h, {time: clock, motion: this.effectsEnabled, theme: V.themeName(), tile: camera.tile});
    ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.imageSmoothingEnabled = true;
    ctx.drawImage(g.renderer.canvas, 0, 0, this.canvas.width, this.canvas.height);
    const {terrain, poses} = g.scene;
    // Marks on a cell glide along with it.
    this.drawOverlay((x, y) => {
      const pose = Number.isInteger(x) && Number.isInteger(y) ? poses.get(y * this.width + x) : null;
      const [px, py] = pose && this.effectsEnabled ? g.scene.shown(pose, clock) : [x + .5, y + .5];
      return camera.project(px, terrain.heightAt(px, py) + (pose ? .3 : PICK_HEIGHT), py);
    }, camera.tile * .75);
    this.judge3d(g, clock);
  };
  /* Between ticks only wind and clouds move: half the frames are enough. */
  P.ambientPause = function () {
    const g = this.is3d() && this.gl3;
    return !g ? 100 : g.moving || this.drag || (g.scene && g.scene.busy(this.clock3d())) ? 0 : 30;
  };
  /* Step the quality down while frames keep coming late, and give up when even
     the lowest is a slide show. */
  P.judge3d = function (g, clock) {
    const gap = (clock - g.drawn) * 1000, steady = g.flowing;
    g.flowing = this.ambientPause() === 0; g.drawn = clock;
    if (g.forced || !steady || !g.flowing || gap > 1000) return;
    g.slow = gap > SLOW_FRAME ? g.slow + 1 : Math.max(0, g.slow - 2);
    if (g.slow < SLOW_FRAMES) return;
    g.slow = 0;
    if (g.renderer.quality < QUALITY.length - 1) g.renderer.quality++;
    else if (gap > HOPELESS_FRAME) root.setTimeout(() => this.leave3d(), 0);
  };
  V.GL.Camera = Camera; V.GL.fitDistance = fitDistance;
})(typeof window === 'undefined' ? globalThis : window);

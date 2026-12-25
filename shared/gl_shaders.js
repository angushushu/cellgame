/* GLSL programs for the WebGL world. Load after gl_meshes.js.
 *
 * World space: x = tile x, y = up, z = tile y. All motion is a function of the
 * clock (uTime) and of the start and end stored with each instance, so the page
 * uploads an instance once per tick and the graphics card does the rest.
 * Colours are linear light in a half-float target; COMPOSITE tone-maps them.
 */
(function (root) {
  'use strict';
  const V = root.CellWorldView;
  if (!V || !V.GL) return;
  const HEAD = `#version 300 es
precision highp float; precision highp int; precision highp sampler2D; precision highp sampler2DShadow;
`;
  const MESH_IN = `
layout(location=0) in vec3 aPos; layout(location=1) in vec3 aNormal; layout(location=2) in vec3 aColor; layout(location=3) in vec3 aSurface;
layout(location=4) in vec4 iA; layout(location=5) in vec4 iB; layout(location=6) in vec4 iC; layout(location=7) in vec4 iD;`;
  /* The lie of the land: a height per tile corner, blended in between. */
  const GROUND = `
uniform sampler2D uHeight; uniform vec2 uWorld;
float groundAt(vec2 p) {
  vec2 q = clamp(p, vec2(0.), uWorld - .001), f = fract(q); ivec2 i = ivec2(q);
  float a = texelFetch(uHeight, i, 0).r, b = texelFetch(uHeight, i + ivec2(1, 0), 0).r;
  float c = texelFetch(uHeight, i + ivec2(0, 1), 0).r, d = texelFetch(uHeight, i + ivec2(1, 1), 0).r;
  return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}`;
  const CLOCK = `
uniform float uTime, uMotion;   // seconds; uMotion 0 shows every movement finished
float progress(float start, float span) { return uMotion < .5 ? 1. : clamp((uTime - start) / max(span, .001), 0., 1.); }
float glide(float t) { return t * t * (3. - 2. * t); }
float springy(float t) { float k = t - 1.; return 1. + k * k * (2.2 * k + 1.2); }   // overshoots a little; pow() of a negative number is undefined
mat2 turn(float a) { float s = sin(a), c = cos(a); return mat2(c, s, -s, c); }`;
  /* Sun with soft shadows and drifting clouds, sky from above, bounce from below. */
  const LIGHT = `
uniform vec3 uEye, uSun, uSunColor, uSkyColor, uBounce; uniform mat4 uShadowMatrix; uniform sampler2DShadow uShadow;
uniform float uShadowTexel, uClock; uniform sampler2D uNoise;
float shadowAt(vec3 world, vec3 n) {
  vec4 p = uShadowMatrix * vec4(world + n * .06, 1.); vec3 q = p.xyz * .5 + .5;
  if (q.x <= 0. || q.y <= 0. || q.x >= 1. || q.y >= 1. || q.z >= 1.) return 1.;
  float lit = 0.;
  for (int y = -1; y <= 1; y++) for (int x = -1; x <= 1; x++) lit += texture(uShadow, vec3(q.xy + vec2(x, y) * uShadowTexel * 1.25, q.z - .0009));
  return lit / 9.;
}
float clouds(vec2 p) { float n = texture(uNoise, p * .0105 + uClock * vec2(.0021, .0012)).r * .65 + texture(uNoise, p * .027 - uClock * vec2(.0009, -.0016)).g * .35; return mix(1., .62, smoothstep(.5, .68, n)); }
vec3 lit(vec3 albedo, vec3 n, float ao, float sun, float wrap) {
  float d = max(0., (dot(n, uSun) + wrap) / (1. + wrap)), up = n.y * .5 + .5;
  return albedo * (uSunColor * d * sun + mix(uBounce, uSkyColor, up) * ao);
}
uniform vec4 uAir; uniform float uReach;   // colour and strength of the haze, distance to the middle of the picture
vec3 hazy(vec3 c, vec3 world) { return mix(c, uAir.rgb, uAir.a * smoothstep(.95, 2., distance(world, uEye) / uReach)); }`;
  /* The colour of grass and forest floor, shared by the ground and the blades on it. */
  const MEADOW = `
vec3 meadow(float blotch, float forest) {
  vec3 grass = mix(vec3(.105, .205, .045), vec3(.255, .315, .085), smoothstep(.26, .76, blotch));
  return mix(grass, mix(vec3(.040, .100, .036), vec3(.092, .160, .050), smoothstep(.28, .72, blotch)), forest);
}`;
  /* What the wind makes of sand: wide ripples (x), and close by small ones with one steep
     side: their height (y), which side it is (z) and how clear they are (w). */
  const SAND = `
uniform float uNear;
vec4 combed(vec2 p, vec4 n1, vec4 n2, vec4 n3) {
  float wave = fract((p.x * .62 + p.y * 1.3 + n1.g * 2.2 + n2.r * .55 + n3.g * .13) * 3.1);
  return vec4(sin((p.x * .8 + p.y * 1.5 + n1.r * 4.5 + n2.g * 1.1) * 3.1), smoothstep(0., .7, wave) * (1. - smoothstep(.7, 1., wave)) - .5, smoothstep(.6, .74, wave) * (1. - smoothstep(.9, 1., wave)) - .3, uNear * smoothstep(.34, .62, n1.a * .5 + n2.b * .5));
}
vec3 sandy(float blotch, vec4 comb) { return mix(vec3(.47, .300, .145), vec3(.64, .450, .235), smoothstep(.25, .75, blotch)) * (1. + (.06 * comb.x + .24 * comb.y) * comb.w + .02 * comb.x); }
vec3 ruffled(vec4 comb) { return vec3(.04, 0., .075) * comb.x + vec3(.62, 0., 1.3) * comb.z * comb.w * .20; }`;
  /* Land seen before but out of sight now: greyed and dimmed. */
  const MEMORY = `
vec3 remembered(vec3 c, float fresh) { float g = dot(c, vec3(.3, .55, .15)); return mix(mix(vec3(g), c, .25) * .42, c, fresh); }`;

  const GROUND_VS = HEAD + GROUND + `
layout(location=0) in vec2 aPos; layout(location=4) in vec4 iA;   // iA = chunk x, chunk y, size
uniform mat4 uView; out vec3 vWorld; out vec3 vNormal;
void main() {
  vec2 p = min(iA.xy + aPos * iA.z, uWorld); float h = groundAt(p), e = .6;
  vNormal = normalize(vec3(groundAt(p - vec2(e, 0)) - groundAt(p + vec2(e, 0)), 2. * e, groundAt(p - vec2(0, e)) - groundAt(p + vec2(0, e))));
  vWorld = vec3(p.x, h, p.y); gl_Position = uView * vec4(vWorld, 1.);
}`;
  const GROUND_FS = HEAD + LIGHT + MEMORY + MEADOW + SAND + `
uniform vec2 uWorld; uniform sampler2D uBiome, uLayers, uShade, uTrail; uniform float uGrid, uGlow, uRelief; uniform vec3 uUnknown;
in vec3 vWorld; in vec3 vNormal; layout(location=0) out vec4 color;
/* How high the top layer lies: snow over turf over sand. */
float lap(vec2 p) { vec4 b = smoothstep(vec4(.40), vec4(.60), texture(uBiome, p / uWorld)); return b.b + .45 * b.r - .55 * b.g - .8 * b.a; }
/* Long ridges the wind has carved into the snow. */
float drift(vec2 p) { return textureLod(uNoise, vec2(p.x * .012 + p.y * .008, p.y * .041 - p.x * .021), 1.).g * .86 + textureLod(uNoise, vec2(p.x * .05 + p.y * .03, p.y * .15 - p.x * .07), 1.).r * .14; }
void main() {
  vec2 p = vWorld.xz; vec4 n1 = texture(uNoise, p * .037), n2 = texture(uNoise, p * .19), n3 = texture(uNoise, p * .83);
  vec2 warped = p + (vec2(n1.r + n2.g, n1.b + n2.r) - 1.) * 1.25;
  vec4 biome = smoothstep(vec4(.3), vec4(.7), texture(uBiome, warped / uWorld));          // forest, desert, tundra, lava
  vec4 layer = texture(uLayers, (p + (n2.rg - .5) * .5) / uWorld);                           // plants, berries, thorns, seen
  float seen = texture(uLayers, (p + (n1.rg - .5) * .8) / uWorld).a, blotch = n1.g * .6 + n2.r * .4, grain = n3.r - .5;
  vec4 comb = combed(p, n1, n2, n3); vec3 sand = sandy(blotch, comb);
  vec3 snow = mix(vec3(.31, .41, .58), vec3(.60, .665, .755), smoothstep(.22, .74, blotch));
  vec3 base = mix(mix(meadow(blotch, biome.r), sand, biome.g), snow, biome.b);
  float green = (1. - biome.b) * (1. - .6 * biome.g);
  vec2 sunward = normalize(uSun.xz);
  // Where one kind of land laps over another, its rim catches the sun or throws a shade.
  vec2 rim = sunward * .20; float here = lap(warped), rise = lap(warped + rim) - here, fall = here - lap(warped - rim);
  float carved = 0.;
  if (biome.b > .01) { float height = drift(p); float calm = .3 + .7 * uNear;      // from afar the ridges run together
    carved = (height - drift(p + sunward * 1.1)) * biome.b * calm; base = mix(base, vec3(.32, .42, .59), smoothstep(.55, .28, height) * .4 * biome.b * calm); }
  // Trodden turf shows a little earth.
  float worn = smoothstep(.25, .75, texture(uTrail, (p + (n2.rg - .5) * .35) / uWorld).r); base = mix(base, base * vec3(.80, .74, .74) + vec3(.020, .010, .004), worn * .5 * green);
  base *= mix(vec3(.80, .86, .90), vec3(1.12, 1.07, .98), smoothstep(.6, 5.2, vWorld.y));       // damp hollows, sunny tops
  // Blades, leaf litter, pebbles: streaks and dots too small to be worth a model.
  float blade = texture(uNoise, vec2((p.x - p.y) * 1.5, (p.x + p.y) * .42)).a - .5; base *= 1. + blade * .42 * green * (.45 + .25 * uNear);
  vec2 spot = p * 2.4, id = floor(spot); vec4 dice = fract(sin(dot(id, vec2(127.1, 311.7)) + vec4(0., 1.7, 3.1, 5.3)) * 43758.5453); float dots = (1. - smoothstep(.05, .09, length(fract(spot) - .25 - dice.rg * .5))) * step(.8, dice.b) * uNear;
  vec3 dotted = mix(mix(mix(mix(vec3(.62, .60, .50), vec3(.70, .52, .10), step(.5, dice.a)), vec3(.20, .12, .045), biome.r), vec3(.36, .22, .11), biome.g), vec3(.62, .68, .78), biome.b); base = mix(base, dotted, dots * .75);
  vec2 stone = p * 1.15 + n2.rg * .4, nest = floor(stone); vec4 roll = fract(sin(dot(nest, vec2(41.3, 289.1)) + vec4(0., 2.3, 4.1, 6.7)) * 24634.6345); vec2 from = (fract(stone) - .3 - roll.rg * .4) * vec2(1., .8 + .5 * roll.a);
  float bulk = .03 + .07 * roll.a * roll.a, pebble = (1. - smoothstep(bulk * .86, bulk, length(from))) * step(.62, roll.b) * uNear * biome.g, under = (1. - smoothstep(bulk * .7, bulk * 1.7, length(from + sunward * bulk * .8))) * step(.62, roll.b) * uNear * biome.g;
  base *= 1. - .45 * under; base = mix(base, mix(vec3(.30, .19, .11), vec3(.52, .40, .28), roll.r) * (.75 + .55 * clamp(dot(from, sunward) / bulk, -1., 1.)), pebble);
  base = mix(base, mix(vec3(.065, .19, .03), vec3(.13, .27, .045), n2.b), layer.r * .72 * green);
  base = mix(base, vec3(.20, .06, .09), layer.g * .25); base = mix(base, vec3(.12, .075, .17), smoothstep(.2, .8, layer.b) * .6);
  base *= 1. + grain * (.34 - .16 * biome.b);
  vec3 n = normalize(vNormal * vec3(uRelief, 1., uRelief) + vec3(grain, 0., n3.g - .5) * .16 + ruffled(comb) * biome.g);
  float shade = texture(uShade, p / uWorld).r, sun = shadowAt(vWorld, vNormal) * clouds(p);
  vec3 c = lit(base, n, shade, sun * mix(1., shade, .35), .15);
  c *= 1. + clamp(carved * 2.6, -.26, .22) * sun; c *= 1. - .42 * clamp(rise, 0., 1.) * sun + .20 * clamp(-fall, 0., 1.) * sun;
  vec3 toEye = normalize(uEye - vWorld);
  float sparkle = pow(max(0., texture(uNoise, p * 2.3 + toEye.xz * .35).b - .72) * 3.6, 6.) * biome.b; c += sparkle * sun * uSunColor * .5;
  vec2 cell = abs(fract(p) - .5); float line = smoothstep(.47, .5, max(cell.x, cell.y)); c *= 1. - line * uGrid;
  // Lava: a dark crust with bright, slowly flowing cracks.
  float molten = biome.a;
  if (molten > .001) {
    vec2 flow = p * .16 + vec2(uClock * .008, -uClock * .005); float a = texture(uNoise, flow).g, b = texture(uNoise, flow * 1.9 - uClock * .009).r;
    float crack = 1. - smoothstep(.0, .11, abs(a - b)), heat = .55 + .45 * sin(uClock * .9 + a * 14.);
    vec3 crust = lit(vec3(.055, .03, .028), n, shade, sun, 0.), fire = mix(vec3(1.7, .16, .02), vec3(4.2, 1.5, .25), crack * heat);
    c = mix(c, vec3(.05, .025, .02), smoothstep(0., .5, molten)); c = mix(c, crust + fire * (.28 + 1.25 * crack) * uGlow, smoothstep(.35, .75, molten));
  }
  c = remembered(c, smoothstep(.55, .95, seen));
  float mist = texture(uNoise, p * .021 + uClock * vec2(.004, .002)).r * .6 + texture(uNoise, p * .06 - uClock * vec2(.003, .001)).b * .4;
  c = mix(uUnknown * (.75 + .6 * mist), c, smoothstep(.08, .42, seen));
  color = vec4(hazy(c, vWorld), 1.);
}`;

  /* The torn underside of the land. */
  const CLIFF_VS = HEAD + GROUND + `
layout(location=0) in vec4 aPos;   // x, z, depth, 0..1 along the depth
layout(location=1) in vec3 aNormal; uniform mat4 uView; out vec3 vWorld; out vec3 vNormal; out float vDepth;
void main() { float h = groundAt(aPos.xy); vWorld = vec3(aPos.x, h * (1. - aPos.w) - aPos.z, aPos.y); vNormal = aNormal; vDepth = aPos.z; gl_Position = uView * vec4(vWorld, 1.); }`;
  const CLIFF_FS = HEAD + LIGHT + `
uniform vec2 uWorld; uniform sampler2D uBiome, uLayers; uniform vec3 uUnknown; uniform float uDeep;
in vec3 vWorld; in vec3 vNormal; in float vDepth; layout(location=0) out vec4 color;
void main() {
  vec2 p = clamp(vWorld.xz, vec2(.5), uWorld - .5); float along = vWorld.x - vWorld.z;
  vec4 biome = texture(uBiome, p / uWorld), a = texture(uNoise, vec2(along * .045, vDepth * .11)), b = texture(uNoise, vec2(along * .21, vDepth * .3));
  float seen = smoothstep(.08, .42, texture(uLayers, p / uWorld).a), edge = vDepth + (b.r - .5) * .5;
  vec3 top = mix(mix(mix(vec3(.19, .29, .055), vec3(.07, .145, .04), biome.r), vec3(.60, .38, .17), biome.g), vec3(.66, .72, .80), biome.b);
  float layer = sin(vDepth * 5.5 + a.r * 7.) * .5 + .5;
  vec3 soil = mix(vec3(.21, .125, .07), vec3(.30, .19, .11), layer), stone = mix(vec3(.15, .145, .155), vec3(.27, .255, .25), layer * .7 + b.g * .3);
  vec3 base = mix(mix(top, soil, smoothstep(.22, .34, edge)), stone, smoothstep(1.3, 2., edge + (a.g - .5) * 1.6)); base *= .82 + .36 * b.b;
  vec3 n = normalize(vNormal + (b.rgb - .5) * .5);
  vec3 c = lit(base, n, 1. - .5 * smoothstep(0., uDeep, vDepth), 1., .3) * mix(1., .35, smoothstep(.4, uDeep, vDepth));
  color = vec4(hazy(mix(uUnknown * .8, c, seen), vWorld), 1. - smoothstep(uDeep * .55, uDeep * .98, vDepth + (a.b - .5) * 1.5));
}`;

  const CLOUD_VS = HEAD + `out vec2 vUv; void main() { vec2 p = vec2(gl_VertexID == 1 ? 3. : -1., gl_VertexID == 2 ? 3. : -1.); vUv = p * .5 + .5; gl_Position = vec4(p, 1., 1.); }`;
  /* The sea of clouds the land floats on, drawn where nothing else is. */
  const CLOUD_FS = HEAD + `
uniform vec3 uEye, uSun, uForward, uRight, uUp, uCloudLow, uCloudHigh; uniform vec2 uWorld; uniform float uDeep, uClock; uniform sampler2D uNoise; in vec2 vUv; layout(location=0) out vec4 color;
float puff(vec2 p) {
  vec2 q = p + (texture(uNoise, p * .7 + uClock * .0011).rg - .5) * .10, drift = uClock * vec2(.0011, .0007);
  return texture(uNoise, q * .34 + drift).r * .50 + texture(uNoise, q * .93 - drift).g * .30 + texture(uNoise, q * 2.6 + drift * 2.).b * .20;
}
void main() {
  vec2 s = vUv * 2. - 1.; vec3 ray = normalize(uForward + uRight * s.x + uUp * s.y); float level = -uDeep * 1.15;
  if (ray.y > -.02) { color = vec4(0.); return; }
  vec2 at = uEye.xz + ray.xz * ((level - uEye.y) / ray.y); float size = max(uWorld.x, uWorld.y); vec2 p = at / size;
  float n = puff(p), high = smoothstep(.40, .66, n), side = clamp((n - puff(p + normalize(uSun.xz) * .016)) * 6. + .5, 0., 1.);
  // The land's own shadow on the clouds below.
  vec2 under = abs(at + uSun.xz / uSun.y * uDeep * 1.6 - uWorld * .5) - uWorld * .5; float shade = smoothstep(size * .13, -size * .02, max(under.x, under.y));
  vec2 away = max(abs(at - uWorld * .5) - uWorld * .5, 0.); float cover = (.45 + .55 * high) * (1. - smoothstep(.12, .72, length(away) / size));
  color = vec4(mix(uCloudLow, uCloudHigh, high * (.30 + .70 * side)) * (1. - .55 * shade), cover);
}`;

  /* Blades of grass around the camera, grown from the tile coordinates alone: no
     data is sent. uField = first cell x, z, cells per side, size of a cell;
     uLook = height, middle x, z of the field, width of a pixel at distance 1. */
  const BLADE_VS = HEAD + GROUND + CLOCK + MEADOW + LIGHT + `
layout(location=0) in vec2 aPatch;      // the first tuft of a patch; uField = tufts along it, how far the field reaches, -, tiles between tufts
uniform mat4 uView; uniform vec4 uField, uLook; uniform vec2 uWind; uniform sampler2D uBiome, uLayers, uTrail;
flat out float vSun; centroid out vec3 vWorld; centroid out vec3 vColor; centroid out vec3 vNormal; centroid out float vTip;   // centroid: a blade can be thinner than a pixel
void main() {
  gl_Position = vec4(2., 2., 2., 1.); vWorld = vec3(0.); vColor = vec3(0.); vNormal = vec3(0., 1., 0.); vTip = 0.; vSun = 0.;
  int side = int(uField.x), blade = gl_VertexID / 3, corner = gl_VertexID % 3, tuft = gl_InstanceID % (side * side); vec2 cell = aPatch + vec2(tuft % side, tuft / side);
  vec4 dice = fract(sin(vec4(dot(cell, vec2(127.1, 311.7)), dot(cell, vec2(269.5, 183.3)), dot(cell, vec2(113.5, 271.9)), dot(cell, vec2(246.1, 124.6)))) * 43758.5453);
  vec2 at = (cell + dice.xy) * uField.w; float reach = uField.y, edge = 1. - smoothstep(.8, 1., distance(at, uLook.yz) / reach);
  vec4 rough = uView * vec4(at.x, groundAt(at), at.y, 1.); if (max(abs(rough.x), abs(rough.y)) > rough.w * 1.1 + .5) return;      // well outside the picture
  if (edge <= 0. || any(lessThan(at, vec2(.1))) || any(greaterThan(at, uWorld - .1))) return;
  vec4 n1 = texture(uNoise, at * .037), n2 = texture(uNoise, at * .19); vec2 warped = at + (vec2(n1.r + n2.g, n1.b + n2.r) - 1.) * 1.25;
  vec4 biome = smoothstep(vec4(.3), vec4(.7), texture(uBiome, warped / uWorld)), layer = texture(uLayers, at / uWorld);
  float green = (1. - biome.g) * (1. - biome.b) * (1. - biome.a) * (1. - .8 * max(layer.g, layer.b)) * smoothstep(.75, .95, layer.a), tall = smoothstep(.30, .75, n2.b * .6 + n1.a * .4);
  if (green < .35 || (uField.w > .2 && dice.z > .7 + .3 * tall)) return;
  vec4 own = fract(dice * (3.7 + float(blade) * 1.93) + float(blade) * .371); vec2 root = at + (own.xy - .5) * uField.w * 1.2;
  vec3 foot = vec3(root.x, groundAt(root), root.y); vec4 test = uView * vec4(foot, 1.); if (abs(test.x) > test.w * 1.08 || abs(test.y) > test.w * 1.08) return;
  float high = mix(.13, .29, tall) * (.55 + .75 * own.z) * mix(1., .72, biome.r) * (1. + .35 * layer.r) * green * edge * uLook.x, far = distance(foot, uEye);
  vec2 across = normalize(vec2(-(uEye.z - foot.z), uEye.x - foot.x) + (own.wx - .5) * far * .9); float wide = max(.022 + .016 * own.w, far * uLook.w * .6);
  float worn = texture(uTrail, root / uWorld).r; high *= 1. - .62 * worn;
  float gust = texture(uNoise, at * .023 - uTime * uMotion * uWind * .085).r, sway = sin(uTime * 2.6 * uMotion + at.x * 1.3 + at.y * .9 + own.x * 5.) * .10;
  vec2 bend = (own.yz - .5) * (.9 + 2.2 * worn) + uWind * (smoothstep(.35, .8, gust) * 1.5 + sway); vec3 p = foot; vTip = corner == 2 ? 1. : 0.;
  if (corner == 2) { p.xz += bend * high; p.y += high * (1. - .25 * min(1., dot(bend, bend))); } else { p.xz += across * wide * (corner == 0 ? -1. : 1.); p.y -= .015; }
  float e = .6; vNormal = normalize(vec3(foot.y - groundAt(root + vec2(e, 0.)), e, foot.y - groundAt(root + vec2(0., e))));
  vec3 base = meadow(n1.g * .6 + n2.r * .4, biome.r); base = mix(base, mix(vec3(.065, .19, .03), vec3(.13, .27, .045), n2.b), layer.r * .5) * mix(vec3(.80, .86, .90), vec3(1.12, 1.07, .98), smoothstep(.6, 5.2, foot.y));
  vColor = base * (vTip > .5 ? 1.30 + .50 * own.w : .62) * mix(vec3(1.), vec3(1.12, 1.03, .78), step(.8, own.x) * vTip); vWorld = p; gl_Position = uView * vec4(p, 1.);
  vSun = shadowAt(foot + vec3(0., high * .6, 0.), vec3(0., 1., 0.)) * clouds(foot.xz);      // one look at the sun is enough for a blade
}`;
  const BLADE_FS = HEAD + LIGHT + `
centroid in vec3 vWorld; centroid in vec3 vColor; centroid in vec3 vNormal; centroid in float vTip; flat in float vSun; layout(location=0) out vec4 color;
void main() {
  float sun = vSun; vec3 toEye = normalize(uEye - vWorld);
  vec3 c = lit(vColor, normalize(vNormal), .78 + .22 * vTip, sun, .15); c += vColor * uSunColor * pow(max(0., dot(-toEye, uSun)), 2.) * sun * vTip * .5;
  color = vec4(hazy(c, vWorld), 1.);
}`;

  /* Trees, rocks, plants. iA = x, z, yaw, width; iB = height, sway, fresh, snow;
     iC = colour, glow; iD = slide from dx, dz, start, size at the start. */
  const PROP_VS = HEAD + MESH_IN + GROUND + CLOCK + `
uniform mat4 uView; uniform vec2 uWind; out vec3 vWorld; out vec3 vNormal; out vec3 vColor; out vec4 vExtra; out float vAo; out vec3 vLeaf;
void main() {
  // From 2 on the part is a corner of a card with a picture of leaves: where it lies in the sheet.
  float code = aSurface.z - 2., loose = max(0., aSurface.z); vLeaf = vec3(0., 0., -1.);
  if (code >= 0.) { vec2 uv = vec2(floor(mod(code, 25.) / 5.), mod(code, 5.)) * .25; float n = floor(code / 25.); vLeaf = vec3((vec2(mod(n, 2.), floor(n / 2.)) + uv) * .5, n); loose = n == 1. || n == 2. ? uv.x : .9; }
  float t = progress(iD.z, .55), size = mix(iD.w, 1., springy(t)); vec2 at = iA.xy + iD.xy * (1. - glide(t));
  vec3 p = vec3(aPos.x * iA.w, aPos.y * iB.x, aPos.z * iA.w) * size; mat2 r = turn(iA.z); p.xz = r * p.xz;
  float bend = iB.y * p.y * p.y, gust = sin(uTime * 1.7 + at.x * .35 + at.y * .22) * .6 + sin(uTime * 3.1 + at.x * .9 - at.y * .6) * .25 + .55;
  p.xz += uWind * bend * gust * uMotion;
  p += aNormal * sin(uTime * 2.7 + dot(aPos, vec3(23., 17., 29.)) + at.x) * .013 * loose * uMotion * (.6 + .5 * gust);      // leaves tremble
  vec2 q = at + p.xz; bool sand = aSurface.z < 0.; vWorld = vec3(q.x, groundAt(sand ? q : at) + p.y, q.y);
  vNormal = normalize(vec3(r * (aNormal.xz / iA.w), aNormal.y / iB.x).xzy);
  if (sand) vNormal = normalize(vNormal + vNormal.y * vec3(groundAt(q - vec2(.5, 0.)) - groundAt(q + vec2(.5, 0.)), 0., groundAt(q - vec2(0., .5)) - groundAt(q + vec2(0., .5))));      // it lies on the slope
  vAo = aSurface.y;
  vColor = aColor * mix(vec3(1.), iC.rgb, aSurface.x); vExtra = vec4(iB.z, iB.w, iC.a, sand ? -1. : iB.y); gl_Position = uView * vec4(vWorld, 1.);
}`;
  const PROP_FS = HEAD + LIGHT + MEMORY + SAND + `
uniform sampler2D uLeaves; in vec3 vWorld; in vec3 vNormal; in vec3 vColor; in vec4 vExtra; in float vAo; in vec3 vLeaf; layout(location=0) out vec4 color;
void main() {
  vec3 n = normalize(vNormal), base = vColor * (.88 + .24 * texture(uNoise, vWorld.xz * .5 + vWorld.y * .3).r); float cover = 1.;
  if (vLeaf.z >= 0.) {      // a card: single leaves cut out of it, each with its own brightness and tilt
    vec4 leaf = texture(uLeaves, vLeaf.xy); vec3 face = cross(dFdx(vWorld), dFdy(vWorld)); cover = clamp((leaf.r - .45) / max(fwidth(leaf.r), .02) + .5, 0., 1.);
    cover *= smoothstep(.05, .22, abs(dot(face, uEye - vWorld)) / max(1e-9, length(face) * distance(uEye, vWorld))); if (cover < .004) discard;      // seen from its edge a card is only a line
    base *= leaf.g * 1.24; n = normalize(n + (leaf.b - .5) * .9 * normalize(cross(n, vec3(.3, .2, .93))));
  }
  if (vExtra.w < -.5) {      // sand, as on the ground around it
    vec2 p = vWorld.xz; vec4 n1 = texture(uNoise, p * .037), n2 = texture(uNoise, p * .19), n3 = texture(uNoise, p * .83), comb = combed(p, n1, n2, n3); comb *= smoothstep(.70, .90, n.y);      // where it slides down it stays smooth
    base = sandy(n1.g * .6 + n2.r * .4, comb) * (1. + (n3.r - .5) * .34); n = normalize(n + ruffled(comb) + vec3(n3.r - .5, 0., n3.g - .5) * .16);
  } else if (vExtra.w <= 0.) {      // stone and wood: brushed along the face, chipped here and there
    vec3 side = abs(n); vec2 face = side.y > max(side.x, side.z) ? vWorld.xz : side.x > side.z ? vWorld.zy : vWorld.xy; vec4 a = texture(uNoise, face * vec2(.35, .9)), b = texture(uNoise, face * 1.3 + 3.);
    base *= .86 + .22 * a.g + .14 * b.r; n = normalize(n + vec3(a.r - .5, b.g - .5, a.b - .5) * .30);
  }
  float cap = smoothstep(.25, .6, n.y + (texture(uNoise, vWorld.xz * .9).g - .5) * .5) * vExtra.y; base = mix(base, vec3(.86, .90, .96), cap);
  float sun = shadowAt(vWorld, n) * clouds(vWorld.xz); vec3 toEye = normalize(uEye - vWorld);
  vec3 c = lit(base, n, vAo, sun * mix(1., vAo, .5), vExtra.w > 0. ? .45 : .1);
  if (vExtra.w > 0.) c += base * uSunColor * pow(max(0., dot(-toEye, uSun)), 3.) * sun * .5;      // light through leaves
  c += pow(1. - max(0., dot(n, toEye)), 4.) * uSkyColor * .1 * vAo + base * vExtra.z;
  color = vec4(hazy(remembered(c, vExtra.x), vWorld), cover);
}`;

  /* Crumbs of land around the big one. iA = x, y, z, size; iB = yaw, phase. */
  const ISLET_VS = HEAD + MESH_IN + CLOCK + `
uniform mat4 uView; out vec3 vWorld; out vec3 vNormal; out vec3 vColor; out vec4 vExtra; out float vAo; out vec3 vLeaf;
void main() {
  mat2 r = turn(iB.x + sin(uTime * uMotion * .11 + iB.y) * .06); vec3 p = aPos * iA.w, n = aNormal; p.xz = r * p.xz; n.xz = r * n.xz;
  vWorld = iA.xyz + p + vec3(0., sin(uTime * uMotion * .32 + iB.y) * .16 * iA.w, 0.); vNormal = n; vColor = aColor; vAo = aSurface.y; vExtra = vec4(1., 0., 0., 0.); vLeaf = vec3(0., 0., -1.); gl_Position = uView * vec4(vWorld, 1.);
}`;

  /* Cells. iA = from x, from z, to x, to z; iB = start, span, kind, fullness;
     iC = colour, look (1 armoured, 2 own, 4 leads its body); iD = links now + links before / 256, body phase, facing, fresh.
     Kinds: 0 rest, 1 move, 2 birth, 3 strike, 4 dying, 5 eat, 6 struck. */
  const CELL_MOTION = `
struct Pose { vec3 at; float height; float size; float flash; float t; float wide; vec2 lean; };
Pose poseOf(vec4 a, vec4 b, vec4 d) {
  Pose o; float t = progress(b.x, b.y), k = b.z; o.t = t; o.size = 1.; o.flash = 0.; vec2 at = a.zw, way = a.zw - a.xy; float hop = 0., squash = 0.; o.lean = vec2(0.);
  float after = uMotion < .5 ? 9. : max(0., uTime - b.x - b.y), ring = exp(-after * 7.) * sin(after * 24.);
  if (k == 1.) { at = mix(a.xy, a.zw, glide(t)); hop = sin(3.14159 * t) * .13; squash = -.13 * sin(6.2832 * t) - .11 * ring; o.lean = way * (-1.1 * t * (1. - t) * (1. - t) * 2. + .20 * exp(-after * 6.) * sin(after * 21.)); }
  else if (k == 2.) { at = mix(a.xy, a.zw, 1. - pow(1. - t, 3.)); o.size = mix(.3, 1., springy(t)); hop = sin(3.14159 * t) * .2; squash = -.12 * ring; }
  else if (k == 3.) { float reach = sin(3.14159 * pow(t, .55)); at = a.zw + (a.xy - a.zw) * reach * .55; hop = reach * .16; squash = .20 * reach; o.lean = -way * .30 * reach; }
  else if (k == 4.) { o.size = 1. - t; squash = -.6 * t; o.flash = (1. - t) * .7; }
  else if (k == 5.) squash = .16 * sin(9.4 * t) * (1. - t);
  else if (k == 6.) { at += vec2(sin(t * 38.), cos(t * 31.)) * .07 * (1. - t); o.flash = 1. - t; squash = -.20 * sin(3.14159 * t); }
  float breath = sin(uTime * 1.5 + d.y) * .035 * uMotion;
  // What is pressed down bulges out: the volume stays.
  o.wide = inversesqrt(1. + .8 * squash); o.height = mix(.46, .76, b.w) * (1. + breath + squash); o.at = vec3(at.x, groundAt(at) - .07 + hop, at.y); return o;
}
/* Jelly: the higher a point, the later it follows. */
vec2 sway(Pose o, float y) { return o.lean * y * y; }
/* The land under a point of the cell, against that under its middle: a body lies along a slope without steps. */
float lie(Pose o, vec2 p) { return groundAt(o.at.xz + p) - groundAt(o.at.xz); }`;
  const CELL_VS = HEAD + MESH_IN + GROUND + CLOCK + CELL_MOTION + `
uniform mat4 uView; uniform float uGrow; out vec3 vWorld; out vec3 vNormal; out vec3 vCenter; out vec4 vTint; out vec4 vExtra; out vec4 vAt;
float linked(float mask, int bit) { return float((int(mask) >> bit) & 1); }
void main() {
  Pose o = poseOf(iA, iB, iD); float now = floor(iD.x), before = fract(iD.x) * 256., join = glide(min(1., o.t * 1.4));
  // Bond bits are the eight neighbours in reading order: 1 is north, 3 west, 4 east, 6 south.
  vec4 link = vec4(mix(linked(before, 4), linked(now, 4), join), mix(linked(before, 3), linked(now, 3), join), mix(linked(before, 6), linked(now, 6), join), mix(linked(before, 1), linked(now, 1), join));
  float lx = aPos.x > 0. ? link.x : link.y, lz = aPos.z > 0. ? link.z : link.w, r = .25, h = o.height * .5; vec2 free = 1. - vec2(lx, lz);
  vec3 extent = vec3(mix(.40, .505, lx), h, mix(.40, .505, lz)) + uGrow, q = aPos * extent;
  vec3 core = extent - vec3(r * free.x, min(r, h * .85), r * free.y), c = clamp(q, -core, core), d = q - c;
  float l = length(d); vec3 n = l > 1e-4 ? d / l : normalize(aPos * step(vec3(.999), abs(aPos)));
  vec3 p = c + n * vec3(r, min(r, h * .85), r) * step(1e-4, l); float y = clamp(p.y / h * .5 + .5, 0., 1.); p.y += h;
  // A drop: a broad foot, narrower and domed at the top.
  float crown = (1. - aPos.x * aPos.x * free.x) * (1. - aPos.z * aPos.z * free.y); p.y += h * .22 * max(0., n.y) * crown;
  p.xz *= 1. + (mix(.07, -.11, y) + o.wide - 1.) * free; n = normalize(n + vec3(aPos.x * free.x, 0., aPos.z * free.y) * .45 * max(0., n.y) + vec3(0., .14 * (1. - abs(n.y)), 0.));
  // A waist where two cells of a body meet, so that a long one still reads as cells; an inner corner dips further.
  float wx = lx * smoothstep(.25, 1., abs(aPos.x)), wz = lz * smoothstep(.25, 1., abs(aPos.z)); p.y *= 1. - .19 * max(wx * wx, wz * wz) - .34 * wx * wx * wz * wz; p.z *= 1. - .13 * wx * wx * (1. - lz); p.x *= 1. - .13 * wz * wz * (1. - lx);
  n = normalize(n + vec3(sign(aPos.x) * wx, 0., sign(aPos.z) * wz) * .42);
  vec2 world = o.at.xz + p.xz; p.y += .022 * uMotion * (p.y / o.height) * sin(world.x * 2.6 + uTime * 2.1) * sin(world.y * 2.3 - uTime * 1.7);
  vAt = vec4(p.x, p.y / o.height, p.z, iD.y); p.xz += sway(o, p.y / o.height);
  p *= o.size; p.y += lie(o, p.xz); vWorld = o.at + p; vNormal = n; vCenter = o.at + vec3(sway(o, .5), o.height * .5 * o.size).xzy;
  vTint = vec4(iC.rgb, iC.a); vExtra = vec4(o.flash, iD.w, o.size, iB.w); gl_Position = uView * vec4(vWorld, 1.);
}`;
  /* Jelly: the longer the way of light through it, the deeper its colour; a nucleus and
     the food that is stored as grains float inside, and the side away from the sun glows. */
  const CELL_FS = HEAD + LIGHT + MEMORY + `
in vec3 vWorld; in vec3 vNormal; in vec3 vCenter; in vec4 vTint; in vec4 vExtra; in vec4 vAt; layout(location=0) out vec4 color;
/* How far a ray passes from a ball (x) and how far along it is (y). */
vec2 passes(vec3 gap, vec3 ray) { float along = dot(gap, ray); return vec2(length(gap - ray * along), along); }
void main() {
  vec3 n = normalize(vNormal), toEye = normalize(uEye - vWorld), tint = vTint.rgb; int look = int(vTint.a + .5); bool armoured = (look & 1) == 1; float size = vExtra.z, high = clamp(vAt.y, 0., 1.);
  vec4 wave = texture(uNoise, vWorld.xz * .35 + vec2(vWorld.y * .3 + uClock * .012, vAt.w)); n = normalize(n + (wave.rgb - .5) * .16);
  float cloud = clouds(vWorld.xz), sun = shadowAt(vWorld, n) * cloud, day = shadowAt(vCenter + vec3(0., .34 * size, 0.), vec3(0., 1., 0.)) * cloud;
  vec3 ray = refract(-toEye, n, .77), gap = vCenter - vWorld, leave = (vec3(.40, .32, .40) * size * sign(ray) + gap) / ray; float through = clamp(min(min(leave.x, leave.y), leave.z) / (.75 * size), 0., 1.);
  vec3 pure = tint * (.55 + .45 * tint), deep = pure * pure * .55 + pure * .16, body = mix(tint * .84 + .01, deep, through * .9);
  if (look < 8) {
    vec2 core = passes(gap, ray); float wide = .15 * size, inside = (1. - smoothstep(wide * .90, wide, core.x)) * smoothstep(0., .08, core.y);
    vec3 skin = normalize(ray * (core.y - sqrt(max(0., wide * wide - core.x * core.x))) - gap); float round_ = .35 + .65 * max(0., dot(skin, uSun)), spot = smoothstep(.72, .80, dot(skin, normalize(vec3(.35, .75, .5))));
    body = mix(body, deep * .6, (1. - smoothstep(wide * .9, wide * 1.7, core.x)) * .35); body = mix(body, deep * mix(.12, .50, round_) + pure * spot * .55, inside * .88);
    float grains = vExtra.w * 7.;
    for (int k = 0; k < 7; k++) {
      float own = float(k), a = vAt.w * 3. + own * 2.4 + uClock * (.10 + .02 * own), wideness = (.20 + .05 * sin(own * 5.)) * size;
      vec2 far = passes(gap + vec3(cos(a) * wideness, (.11 * sin(own * 1.9 + vAt.w) + .02 * sin(uClock * .7 + own)) * size, sin(a) * wideness), ray); float s = (.030 + .012 * fract(own * .618 + vAt.w)) * size;
      float grain = (1. - smoothstep(s * .72, s, far.x)) * smoothstep(0., .03, far.y) * clamp(grains - own, 0., 1.);
      body = mix(body, mix(tint, vec3(.80, .56, .10), .62) * (.45 + .75 * smoothstep(s, 0., far.x)), grain * .85);
    }
  }
  float shell = 0.;
  if (armoured) {      // a carapace over a soft foot: plates with a seam between them and a bright lip
    float lip = high - .30 - .05 * wave.r, seams = min(abs(abs(vAt.x) - .17), abs(abs(vAt.z) - .17)) + .2 * step(.17, min(abs(vAt.x), abs(vAt.z)));
    shell = smoothstep(-.02, .02, lip); vec3 plate = mix(vec3(dot(tint, vec3(.3, .5, .2))), tint, .62) * .42 + vec3(.045, .05, .06); plate *= .82 + .36 * wave.g; plate = mix(plate * .35, plate, smoothstep(.006, .022, seams)); plate += (tint * .5 + .10) * (1. - smoothstep(.02, .07, lip));
    body = mix(body, plate, shell);
  }
  float soft_ = 1. - shell, facing = max(0., dot(n, toEye)), rim = pow(1. - facing, 3.);
  vec3 c = lit(body, n, .5 + .5 * high, sun, mix(.1, .45, soft_)) * mix(1., .84, soft_);
  c += pure * uSunColor * day * soft_ * (.10 + .34 * pow(max(0., .5 - .5 * dot(n, uSun)), 1.5)) * (1. - .45 * through);      // light that has come through
  c += (uSkyColor * .5 + tint * .4) * rim * .5;
  vec3 half_ = normalize(uSun + toEye), back = reflect(-toEye, n); float shine = max(0., dot(n, half_));
  c += uSunColor * sun * mix(pow(shine, 30.) * .30, smoothstep(.9915, .9965, shine) * .85 + pow(shine, 26.) * .10, soft_);
  c += uSkyColor * smoothstep(.55, 1., back.y) * (.05 + .30 * rim);
  c = mix(c, vec3(2.6, 2.2, 1.9), vExtra.x * .75); c = mix(c * vec3(.72, .74, .8), c, smoothstep(0., .22, vExtra.w));
  color = vec4(hazy(remembered(c, vExtra.y), vWorld), 1.);
}`;
  /* Where scenery hides a cell, its shape shows through: a flat tint with a rim. */
  const GHOST_FS = HEAD + `
in vec3 vWorld; in vec3 vNormal; in vec3 vCenter; in vec4 vTint; in vec4 vExtra; in vec4 vAt; layout(location=0) out vec4 color;
uniform vec3 uEye;
void main() { float edge = 1. - max(0., dot(normalize(vNormal), normalize(uEye - vWorld))); color = vec4(vTint.rgb * .95 + .03, mix(.34, .62, smoothstep(.62, .78, edge)) * vExtra.y); }`;
  /* Horns and eyes ride on a cell: same instance, same motion, other mesh. */
  const RIDER_VS = HEAD + MESH_IN + GROUND + CLOCK + CELL_MOTION + `
uniform mat4 uView; uniform float uRider; out vec3 vWorld; out vec3 vNormal; out vec3 vColor; out vec4 vExtra; out float vAo; out vec3 vLeaf;
void main() {
  Pose o = poseOf(iA, iB, iD); int look = int(iC.a + .5); vec3 p = aPos, n = aNormal; bool shown = (look & int(uRider)) != 0;
  if (uRider > 3.) {
    // A face: eyes that blink, droop with hunger and close when struck; a mouth (part 1) that opens to eat and to bite.
    float busy = o.t < 1. ? iB.z : 0., glance = uMotion * step(.6, fract(uTime * .13 + iD.y * .71)) * sin(floor(uTime * .52 + iD.y) * 2.4) * .035;
    float shut = max(uMotion * step(.965, fract(uTime * .21 + iD.y * .37)) * .88, max(busy == 6. ? .8 : 0., .5 * (1. - smoothstep(.05, .25, iB.w))));
    float open = busy == 5. ? .3 + 2.2 * abs(sin(9.4 * o.t)) : busy == 3. ? .3 + 2.6 * sin(3.14159 * o.t) : busy == 6. ? 1.5 : .42;
    if (aSurface.z > .5) p.y = (p.y + .115) * open - .115; else { p.y *= 1. - shut; p.z += glance; }
    mat2 r = turn(iD.z); p *= 1.32; p += vec3(.318 * o.wide, o.height * .60, 0.); p.xz = r * p.xz; n.xz = r * n.xz;
  } else p.y += o.height * .9;
  p.xz += sway(o, p.y / o.height); p *= o.size * (shown ? 1. : 0.); p.y += lie(o, p.xz); vWorld = o.at + p; vNormal = n; vColor = aColor * mix(uRider > 3. ? vec3(1.) : vec3(.62, .64, .7), iC.rgb, aSurface.x); vAo = 1.;
  vExtra = vec4(iD.w, 0., 0., 0.); vLeaf = vec3(0., 0., -1.); gl_Position = shown ? uView * vec4(vWorld, 1.) : vec4(2., 2., 2., 1.);
}`;

  /* Animals. iA = from x, z, to x, z; iB = start, span, no pause since the last step, phase;
     iC = facing before, facing, fresh, size. A model hangs on 15 bones (gl_animals.js). While
     it walks, each foot stays where it was set down until its turn comes to be lifted; the
     two bones of the leg are bent to reach it, on slopes as well. */
  const ANIMAL_VS = HEAD + MESH_IN + GROUND + CLOCK + `
uniform mat4 uView; uniform vec3 uPivot[15]; uniform vec3 uFoot[4]; uniform float uStride, uKind, uShell;
out vec3 vWorld; out vec3 vNormal; out vec3 vColor; out vec3 vBody; out vec2 vExtra; out float vFur;
float dice(float a) { return fract(sin(a * 12.9898 + iB.w * 78.233) * 43758.5453); }
float hump(float low, float high, float t) { return smoothstep(low, mix(low, high, .3), t) * (1. - smoothstep(mix(low, high, .7), high, t)); }
vec2 shift; float bodyTurn = 0., chestTurn = 0., neckTurn = 0., headTurn = 0., look = 0., tailTurn = 0., wag = 0., earTurn = 0., sitting = 0.;
float going, cycle, stride, trot; vec2 at; mat2 yaw;
void swing(inout vec3 p, inout vec3 n, vec3 pivot, float pitch, float side) {
  mat2 a = turn(pitch), b = turn(side); p -= pivot; p.xy = a * p.xy; n.xy = a * n.xy; p.xz = b * p.xz; n.xz = b * n.xz; p += pivot;
}
vec2 bodyPlace(vec2 p) { return turn(bodyTurn) * (p - uPivot[0].xy) + uPivot[0].xy + shift; }
vec2 bodyBack(vec2 p) { return turn(-bodyTurn) * (p - shift - uPivot[0].xy) + uPivot[0].xy; }
vec2 chestPlace(vec2 p) { return bodyPlace(turn(chestTurn) * (p - uPivot[1].xy) + uPivot[1].xy); }
vec2 chestBack(vec2 p) { return turn(-chestTurn) * (bodyBack(p) - uPivot[1].xy) + uPivot[1].xy; }
/* Where a sole is now, seen from the middle of the animal on level ground. */
vec2 sole(int i) {
  vec2 foot = uFoot[i].xy, step_;
  if (uKind < 1.5) {
    float up = i < 2 ? .16 : .34, u = clamp((cycle - up) / (i < 2 ? .58 : .54), 0., 1.);
    step_ = vec2(stride * (glide(u) - smoothstep(.22, .9, cycle)), .15 * sin(3.14159 * u));
  } else {
    float turn_ = i == 0 ? mix(.25, .5, trot) : i == 1 ? mix(.75, 1., trot) : i == 2 ? 0. : .5, f = fract(cycle + turn_), down = mix(.62, .5, trot), reach = stride * down * .5;
    float u = clamp((f - down) / (1. - down), 0., 1.);
    step_ = f < down ? vec2(mix(reach, -reach, f / down), 0.) : vec2(mix(-reach, reach, glide(u)), sin(3.14159 * u) * mix(.07, .11, trot));
  }
  foot += step_ * going;
  foot.y += (groundAt(at + yaw * vec2(foot.x, uFoot[i].z) * iC.w) - groundAt(at)) / iC.w;
  return i < 2 ? mix(foot, chestPlace(uFoot[i].xy + vec2(.02, .03)), sitting) : foot;
}
void bend(int b, inout vec3 p, inout vec3 n) {
  int i = (b - 4) / 2; vec3 hip = uPivot[4 + 2 * i], knee = uPivot[5 + 2 * i]; vec2 foot = uFoot[i].xy, goal = i < 2 ? chestBack(sole(i)) : bodyBack(sole(i));
  vec2 upper = knee.xy - hip.xy, lower = foot - knee.xy, rest = foot - hip.xy, to = goal - hip.xy; float a = length(upper), c = length(lower), far = clamp(length(to), abs(a - c) + .004, a + c - .002);
  float side = sign(rest.x * upper.y - rest.y * upper.x), open = acos(clamp((a * a + far * far - c * c) / (2. * a * far), -1., 1.));
  float first = atan(to.y, to.x) + side * open - atan(upper.y, upper.x); mat2 r = turn(first); vec2 joint = hip.xy + r * upper;
  if ((b & 1) == 1) { vec2 reach = hip.xy + normalize(to) * far - joint; r = turn(atan(reach.y, reach.x) - atan(lower.y, lower.x)); p.xy = joint + r * (p.xy - knee.xy); }
  else p.xy = hip.xy + r * (p.xy - hip.xy);
  n.xy = r * n.xy;
}
void pose(int b, inout vec3 p, inout vec3 n) {
  if (b == 13) { float side = p.z > 0. ? 1. : -1., twitch = step(.9, dice(floor(iB.w * 9. + uTime * uMotion * 1.3) + side)) * sin(uTime * 34.) * .22; swing(p, n, uPivot[13], earTurn + twitch, 0.); b = 3; }
  if (b == 3) { swing(p, n, uPivot[3], headTurn, look * .6); b = 2; }
  if (b == 2) { swing(p, n, uPivot[2], neckTurn, look * .5); b = 1; }
  if (b == 14) { swing(p, n, uPivot[14], tailTurn * .5, wag * 1.2); b = 12; }
  if (b == 12) { swing(p, n, uPivot[12], tailTurn, wag); b = 0; }
  if (b >= 4) { bend(b, p, n); b = b < 8 ? 1 : 0; }
  if (b == 1) swing(p, n, uPivot[1], chestTurn, 0.);
  swing(p, n, uPivot[0], bodyTurn, 0.); p.xy += shift;
}
void main() {
  float size = iC.w, far = distance(iA.xy, iA.zw), t = progress(iB.x, iB.y), after = uTime - iB.x - iB.y, time = uTime * uMotion + iB.w * 37.;
  going = step(.01, far) * uMotion * max(iB.z, smoothstep(0., .18, uTime - iB.x)) * (1. - smoothstep(.1, .42, after));
  bool hops = uKind < 1.5, wolf = uKind > 2.5; trot = smoothstep(1.3, 2.3, far / max(iB.y, .01));      // the faster, the longer the steps
  float cycles = max(1., floor(far / (uStride * (hops ? 1. : mix(1., 1.7, trot)) * size) + .7)); stride = far / (cycles * size); cycle = fract(cycles * t);
  float gone = hops ? (floor(cycles * t) + smoothstep(.22, .9, cycle)) / cycles : t; at = mix(iA.xy, iA.zw, gone);
  float delta = iC.y - iC.x; delta -= 6.28318 * floor(delta / 6.28318 + .5); yaw = turn(iC.x + delta * glide(min(1., t * 2.5)));
  // The slope under the four feet tips the body.
  vec2 ahead = yaw * vec2(.2, 0.) * size; float slope = atan(groundAt(at + ahead) - groundAt(at - ahead), .4 * size);
  // Resting: every few seconds something else to do.
  float slot = time / 6., choice = dice(floor(slot)), u = fract(slot), rest = 1. - going;
  // Heads go down only after a halt, and come up as the walk begins.
  float calm = far < .01 || uMotion < .5 ? 1. : after > 0. ? smoothstep(.3, 1.5, after) : (1. - iB.z) * (1. - smoothstep(0., .4, uTime - iB.x)), act = hump(0., 1., u) * calm;
  float graze = act * step(choice, wolf ? .25 : .5), gaze = act * step(.5, choice) * step(choice, .82), proud = act * step(.82, choice);
  shift = vec2(0.); bodyTurn = slope * .7; look = gaze * sin(u * 9.4) * 1.1; wag = sin(time * 1.6) * .12; tailTurn = sin(time * .9) * .06;
  if (hops) {
    float air = clamp((cycle - .28) / .56, 0., 1.), low = hump(.02, .36, cycle) + .7 * hump(.8, 1., cycle), fly = sin(3.14159 * air);
    shift.y = going * (4. * air * (1. - air) * .2 - .03 * low); bodyTurn += going * .40 * cos(3.14159 * air) * hump(.18, .98, cycle); chestTurn = going * (.22 * fly - .22 * low); headTurn = going * -.2 * cos(3.14159 * air) * hump(.18, .98, cycle);
    earTurn = going * (.75 * fly - .1) + .25 * graze; sitting = smoothstep(.1, .9, proud); bodyTurn += .82 * sitting; chestTurn += .1 * sitting; neckTurn = -.42 * sitting - .55 * graze; headTurn += -.36 * sitting - .25 * graze + graze * sin(time * 9.) * .05;
    look += sitting * sin(u * 12.) * .5; tailTurn = 0.; wag = 0.;
  } else {
    float beat = cycle * 12.566; shift.y = going * (mix(-.026, -.016, trot) + mix(.004, .026, trot) * cos(beat - .6)); bodyTurn += going * mix(.018, .035, trot) * sin(beat); chestTurn = -going * mix(.02, .05, trot) * sin(beat + .5);
    neckTurn = going * (.05 * sin(beat + 1.2) - (wolf ? .22 : .06)) + graze * (wolf ? -.85 : -1.42) + (wolf ? .34 : .12) * proud; headTurn = going * (.04 * sin(beat) + (wolf ? .2 : .04)) + graze * ((wolf ? .1 : .18) + sin(time * 5.) * .06) + (wolf ? .55 : -.06) * proud - slope * .5;
    chestTurn -= graze * .1; look *= 1. - graze; earTurn = going * trot * .35 + (wolf ? .3 : 0.) * proud;
    if (wolf) { wag = sin(time * 1.9) * .16 + going * sin(cycle * 6.2832) * .22; tailTurn = -going * (.15 + .35 * trot) + sin(time * .8) * .05; }
    else { float flick = step(.72, dice(floor(time * .7))) * sin(time * 22.) * .35; wag = flick * rest; tailTurn = -going * trot * 1.5; }
  }
  int skin = int(aSurface.z + .5), one = skin & 15, two = (skin >> 4) & 15; float share = float(skin >> 8) / 255.;
  // A shell of fur: the skin moved outwards, the hair combed back and down.
  vec3 breath = aNormal * (one < 2 ? .0035 * sin(time * 2.3) : 0.) + (aNormal + vec3(-.75, -.45, 0.) * uShell) * aSurface.x * uShell, p = aPos + breath, n = aNormal; pose(one, p, n);
  if (two != one && share < .996) { vec3 q = aPos + breath, m = aNormal; pose(two, q, m); p = mix(q, p, share); n = normalize(mix(m, n, share)); }
  p.xz = yaw * p.xz; n.xz = yaw * n.xz; vWorld = vec3(at.x, groundAt(at) - .008, at.y) + p * size;
  vNormal = n; vColor = aColor; vBody = aPos; vExtra = vec2(iC.z, aSurface.y); vFur = aSurface.x; gl_Position = uView * vec4(vWorld, 1.);
}`;
  /* Fur: short strokes that lie along the body, soft light that wraps around, a bright fringe.
     On a shell (uShell 0..1 is how far out) only the hairs that are this long are left. */
  const ANIMAL_FS = HEAD + LIGHT + MEMORY + `
in vec3 vWorld; in vec3 vNormal; in vec3 vColor; in vec3 vBody; in vec2 vExtra; in float vFur; uniform float uKind; uniform float uShell; layout(location=0) out vec4 color;
/* How much of a hair there is here (x) and its shade (y). The grid of hairs is turned and bent, so that no rows show. */
vec2 hairs() {
  vec3 q = mat3(.62, .55, -.56, -.23, .81, .54, .75, -.20, .63) * vBody; q = (q + .006 * sin(q.yzx * 61. + q.zxy * 37.)) * 96.; vec3 cell = floor(q), flat_ = normalize(cross(dFdx(q), dFdy(q))), r = fract(sin(vec3(dot(cell, vec3(12.7, 31.1, 7.3)), dot(cell, vec3(26.9, 18.3, 11.9)), dot(cell, vec3(5.3, 23.7, 41.1)))) * 4375.5);
  vec3 off = q - cell - .5 - (r - .5) * .7; off -= flat_ * dot(off, flat_); float wide = .62 * (1. - uShell / (.45 + .55 * r.x)), blur = length(fwidth(q)) * .6;
  return vec2(clamp((wide - length(off)) / max(blur, .02) + .5, 0., 1.) * step(.001, vFur), r.y);
}
/* Rows of pale dots on the flanks of a deer. */
float dots() {
  if (abs(uKind - 2.) > .5) return 0.;
  vec2 q = vec2(vBody.x + .3, vBody.y - .545) / vec2(.066, .045); float row = floor(q.y); q.x += row * .5 + sin(row * 4.7) * .12; vec2 id = vec2(floor(q.x), row), jolt = fract(sin(vec2(dot(id, vec2(12.7, 31.1)), dot(id, vec2(26.9, 18.3)))) * 437.5) - .5;
  float d = length((fract(q) - .5 - jolt * .3) * vec2(.066, .045)), soft_ = max(fwidth(vBody.x) + fwidth(vBody.y), .003);
  return (1. - smoothstep(.0125 - soft_, .0125 + soft_, d)) * step(0., row) * step(row, 2.) * smoothstep(-.29, -.26, vBody.x) * smoothstep(.17, .14, vBody.x) * smoothstep(.025, .045, abs(vBody.z));
}
void main() {
  vec3 n = normalize(vNormal), toEye = normalize(uEye - vWorld); float stroke = texture(uNoise, vec2(vBody.x * .9 + vBody.y * .35, vBody.y * 2.3 + vBody.z * 2.1)).a * .6 + texture(uNoise, vBody.xy * 1.7 + vBody.z).g * .4;
  vec3 base = mix(vColor, vec3(.86, .74, .56), dots() * .92) * (.80 + .40 * stroke); float sun = shadowAt(vWorld, n) * clouds(vWorld.xz), edge = pow(1. - max(0., dot(n, toEye)), 3.); vec2 hair = uShell > 0. ? hairs() : vec2(1., .5);
  if (hair.x < .1) discard;
  base *= vFur > .001 ? mix(.80, 1.14, uShell) * (.88 + .24 * hair.y) : 1.;      // dark between the hairs, bright at the tips
  vec3 c = lit(base, n, vExtra.y, sun * mix(1., vExtra.y, .6), .28);
  c += (base * .6 + .06) * edge * (uSkyColor * .35 * vExtra.y + uSunColor * sun * .5 * max(0., dot(n, uSun) + .35)) + step(1.5, vColor.r) * .4;
  c += pow(max(0., dot(n, normalize(uSun + toEye))), 60.) * uSunColor * sun * .5 * (1. - smoothstep(.02, .05, max(vColor.r, vColor.b)));      // wet eyes and noses
  color = vec4(hazy(remembered(c, vExtra.x), vWorld), hair.x);
}`;

  const SHADOW_FS = HEAD + `void main() {}`;
  const LEAF_SHADOW_FS = HEAD + `uniform sampler2D uLeaves; in vec3 vLeaf; void main() { if (vLeaf.z >= 0. && texture(uLeaves, vLeaf.xy).r < .5) discard; }`;
  /* Soft darkness where things touch the ground: iA..iD as for a cell or an animal. */
  const CONTACT_VS = HEAD + MESH_IN + GROUND + CLOCK + `
uniform mat4 uView; uniform float uSpread; out vec2 vUv; out vec3 vTint;
void main() { float t = progress(iB.x, iB.y); vec2 at = mix(iA.xy, iA.zw, glide(t)), p = at + aPos.xz * uSpread * 1.35; vUv = aPos.xz * 1.35; vTint = iC.rgb; gl_Position = uView * vec4(p.x, groundAt(p) + .03, p.y, 1.); }`;
  /* A cell (uThrough 1) is clear: some of its colour falls into its own shadow. */
  const CONTACT_FS = HEAD + `in vec2 vUv; in vec3 vTint; uniform float uThrough; uniform vec3 uSun; layout(location=0) out vec4 color;
void main() {
  float d = length(max(abs(vUv) - .35, 0.)) / .65, dark = .5 * pow(max(0., 1. - d), 2.); vec2 off = vUv + normalize(uSun.xz) * .60;
  float glow = uThrough * exp(-dot(off, off) * 7.) * (1. - smoothstep(1., 1.3, length(vUv))) * .42; color = vec4(mix(vec3(.01, .015, .03), vTint * .75, glow / (glow + dark + .001)), max(dark, glow));
}`;

  /* What walkers leave in snow and sand, multiplied onto the ground: a cell slides
     and presses a shallow groove, an animal sets its feet. iA = from x, z, to x, z;
     iB = start, span, life, kind (0 cell, 1 rabbit, 2 deer, 3 wolf). */
  const PRINT_VS = HEAD + MESH_IN + GROUND + CLOCK + `
uniform mat4 uView; out vec2 vAt; out vec2 vGround; flat out vec4 vStep; flat out vec2 vWay;
void main() {
  float t = progress(iB.x, iB.y), old = (uTime - iB.x) / iB.z; vec2 way = iA.zw - iA.xy; float far = max(length(way), .001); way /= far;
  vAt = vec2(aPos.x * (far * .5 + .34), aPos.z * .36); vWay = way; vStep = vec4(far * .5, mix(-far * .5, far * .5 + .4, glide(t)), 1. - smoothstep(.45, 1., old), iB.w);
  vGround = (iA.xy + iA.zw) * .5 + way * vAt.x + vec2(-way.y, way.x) * vAt.y;
  gl_Position = old >= 1. || old < 0. ? vec4(2., 2., 2., 1.) : uView * vec4(vGround.x, groundAt(vGround) + .025, vGround.y, 1.);
}`;
  const PRINT_FS = HEAD + `
uniform sampler2D uNoise, uBiome; uniform vec2 uWorld; uniform vec3 uSun; in vec2 vAt; in vec2 vGround; flat in vec4 vStep; flat in vec2 vWay; layout(location=0) out vec4 color;
/* Pressed 0..1 in x, and in yz how the wall leans there, along and across the way. */
vec3 oval(vec2 at, vec2 size) { vec2 q = at / size; float d = length(q); return vec3(1. - smoothstep(.72, 1.05, d), q / max(d, .001) * smoothstep(.45, .9, d) * (1. - smoothstep(.95, 1.35, d))); }
void main() {
  vec2 p = vGround; vec4 n1 = texture(uNoise, p * .037), n2 = texture(uNoise, p * .19); vec2 warped = p + (vec2(n1.r + n2.g, n1.b + n2.r) - 1.) * 1.25;
  vec4 biome = smoothstep(vec4(.42), vec4(.7), texture(uBiome, warped / uWorld)); vec3 mark;
  if (vStep.w < .5) {
    // Grooves of one walk share a round joint: the earlier fills it, the later leaves it out.
    float r = .27 * (1. + (texture(uNoise, p * .9).r - .5) * .22), side = abs(vAt.y), within = 1. - smoothstep(-.02, .02, abs(vAt.x) - vStep.x);
    mark.x = (1. - smoothstep(r * .72, r * 1.05, length(vec2(max(abs(vAt.x) - vStep.x, 0.), side)))) * smoothstep(r * .72, r * 1.05, length(vAt + vec2(vStep.x, 0.)));
    mark.yz = vec2(0., sign(vAt.y) * smoothstep(r * .45, r * .9, side) * (1. - smoothstep(r * .95, r * 1.35, side)) * within);
  } else {
    bool hop = vStep.w < 1.5; float gap = hop ? .5 : .30, x = vAt.x + vStep.x, k = floor(x / gap), u = x - (k + .5) * gap; mark = vec3(0.);
    if (abs(vAt.x) > vStep.x) discard;
    if (hop) { mark = oval(vec2(u - .06, abs(vAt.y) - .055), vec2(.075, .032)); mark = max(mark, oval(vec2(u + .10, vAt.y - .02), vec2(.035, .028))); }
    else { float side = mod(k, 2.) < .5 ? 1. : -1.; mark = oval(vec2(u, vAt.y - side * .075), vStep.w < 2.5 ? vec2(.042, .030) : vec2(.052, .044)); }
  }
  float power = max(biome.b, biome.g * .8) * (1. - biome.a) * vStep.z * step(vAt.x, vStep.y + .1); if (power * mark.x + power * abs(mark.y) + power * abs(mark.z) < .004) discard;
  vec2 wall = vWay * mark.y + vec2(-vWay.y, vWay.x) * mark.z; float light = -dot(wall, normalize(uSun.xz));
  color = vec4(mix(vec3(1.), mix(vec3(.74, .69, .64), vec3(.63, .72, .87), biome.b), mark.x * power * .8) * (1. + light * power * .34), 1.);
}`;

  /* Particles fly on their own from where they were born. iA = position, birth;
     iB = velocity, life; iC = colour, size; iD = gravity, glow, home x, home z (0 = none). */
  const PARTICLE_VS = HEAD + MESH_IN + GROUND + CLOCK + `
uniform mat4 uView; out vec3 vWorld; out vec3 vNormal; out vec3 vColor; out vec2 vLook;
void main() {
  float age = uTime - iA.w, t = age / iB.w; if (t < 0. || t >= 1.) { gl_Position = vec4(2., 2., 2., 1.); return; }
  vec3 at = iA.xyz + iB.xyz * age + vec3(0., -.5 * iD.x * age * age, 0.);
  if (iD.z > 0.) { float k = glide(t); vec3 home = vec3(iD.z, groundAt(iD.zw) + .35, iD.w); at = mix(at, home, k * k); }
  float floor_ = groundAt(at.xz) + iC.a * .5; if (iD.x > 0.) at.y = max(at.y, floor_);
  float size = iC.a * smoothstep(0., .12, t) * (1. - smoothstep(.55, 1., t)); vWorld = at + aPos * size; vNormal = aNormal; vColor = iC.rgb; vLook = vec2(iD.y, 1. - t); gl_Position = uView * vec4(vWorld, 1.);
}`;
  const PARTICLE_FS = HEAD + LIGHT + `in vec3 vWorld; in vec3 vNormal; in vec3 vColor; in vec2 vLook; layout(location=0) out vec4 color;
void main() { vec3 n = normalize(vNormal); color = vec4(lit(vColor, n, 1., 1., .5) + vColor * vLook.x * (.4 + .6 * vLook.y), 1.); }`;
  /* Flat rings that spread over the ground: iA = x, z, birth, life; iB = from, to radius; iC = colour, strength. */
  const RING_VS = HEAD + MESH_IN + GROUND + CLOCK + `
uniform mat4 uView; out vec2 vUv; out vec4 vColor; out float vAge;
void main() { float t = (uTime - iA.z) / iA.w; if (t < 0. || t >= 1.) { gl_Position = vec4(2., 2., 2., 1.); return; }
  float r = mix(iB.x, iB.y, 1. - pow(1. - t, 3.)); vec2 p = iA.xy + aPos.xz * r; vUv = aPos.xz; vColor = iC; vAge = t; gl_Position = uView * vec4(p.x, groundAt(p) + .07, p.y, 1.); }`;
  const RING_FS = HEAD + `in vec2 vUv; in vec4 vColor; in float vAge; layout(location=0) out vec4 color;
void main() { float d = length(vUv), band = smoothstep(.62, .84, d) * (1. - smoothstep(.9, 1., d)); color = vec4(vColor.rgb * vColor.a * band * (1. - vAge), 0.); }`;
  /* Things in the air around the camera: pollen and fireflies over grass and forest,
     snow over the tundra, sand over the desert, embers over lava. */
  const AIR_VS = HEAD + MESH_IN + GROUND + CLOCK + `
uniform mat4 uView; uniform vec3 uAround; uniform vec3 uEye; uniform sampler2D uBiome, uLayers; out vec2 vUv; out vec4 vColor;
void main() {
  vec3 seed = iA.xyz; float box = uAround.z, time = uTime * uMotion; vec2 drift = vec2(.16, .10) * time;
  vec2 at = (seed.xy + floor((uAround.xy - drift) / box - seed.xy + .5)) * box + drift; if (any(lessThan(at, vec2(0.))) || any(greaterThan(at, uWorld))) { gl_Position = vec4(2., 2., 2., 1.); return; }
  vec4 biome = texture(uBiome, at / uWorld); float seen = texture(uLayers, at / uWorld).a, phase = seed.z * 31., h, size, bright; vec3 tint;
  if (biome.a > .3) { float rise = fract(seed.z * 7. + time * .28); h = rise * 2.2; tint = vec3(4.5, 1.3, .2); size = .028 * (1. - rise); bright = 1.; }
  else if (biome.b > .5) { float fall = fract(seed.z * 5. - time * .07); h = fall * 5.; at += vec2(sin(time * .7 + phase), cos(time * .6 + phase)) * .35; tint = vec3(1.5); size = .024; bright = .75 * smoothstep(0., .08, fall); }
  else if (biome.g > .5) { h = .12 + .5 * fract(seed.z * 9.); at += vec2(1.7, .7) * (fract(time * .13 + seed.z) - .5); tint = vec3(1.25, .9, .5); size = .016; bright = .5 * sin(3.14159 * fract(time * .13 + seed.z)); }
  else { h = .5 + 1.2 * fract(seed.z * 3.) + sin(time * .8 + phase) * .25; at += vec2(sin(time * .5 + phase), cos(time * .43 + phase * 1.7)) * .5; float blink = pow(.5 + .5 * sin(time * 1.6 + phase * 3.), 4.); tint = mix(vec3(1.5, 1.4, .9), vec3(1.6, 2.2, .5), biome.r); size = .017; bright = mix(.35, blink, biome.r); }
  vec3 center = vec3(at.x, groundAt(at) + h, at.y), front = normalize(uEye - center), right = normalize(cross(vec3(0., 1., 0.), front)), up = cross(front, right);
  vec3 p = center + (right * aPos.x + up * aPos.z) * size * 2.2; vUv = aPos.xz; vColor = vec4(tint, bright * smoothstep(.6, .95, seen)); gl_Position = uView * vec4(p, 1.);
}`;
  const AIR_FS = HEAD + `in vec2 vUv; in vec4 vColor; layout(location=0) out vec4 color;
void main() { float d = dot(vUv, vUv); color = vec4(vColor.rgb * vColor.a * (exp(-d * 5.) - .0067) , 0.); }`;

  const SCREEN_VS = HEAD + `out vec2 vUv; void main() { vec2 p = vec2(gl_VertexID == 1 ? 3. : -1., gl_VertexID == 2 ? 3. : -1.); vUv = p * .5 + .5; gl_Position = vec4(p, 0., 1.); }`;
  /* Darkness in corners and where things stand, from the depth image alone: ten
     looks around each point, turned by a 4x4 pattern that COMPOSITE smooths out.
     uLens = near, far, half width and half height of the picture at distance 1. */
  const NOOK_FS = HEAD + `uniform sampler2D uDepth; uniform vec4 uLens; uniform vec2 uTexel; in vec2 vUv; layout(location=0) out vec4 color;
float away(vec2 uv) { float z = texture(uDepth, uv).r * 2. - 1.; return 2. * uLens.x * uLens.y / (uLens.y + uLens.x - z * (uLens.y - uLens.x)); }
// Always the middle of a depth pixel: this image is half as fine, so its own middles fall between two.
vec3 spot(vec2 uv) { uv = (floor(uv / uTexel + .01) + .5) * uTexel; float d = away(uv); return vec3((uv * 2. - 1.) * uLens.zw * d, -d); }
void main() {
  color = vec4(1.); if (texture(uDepth, vUv).r > .99999) return; vec3 p = spot(vUv);
  vec3 r = spot(vUv + vec2(uTexel.x, 0.)) - p, l = p - spot(vUv - vec2(uTexel.x, 0.)), u = spot(vUv + vec2(0., uTexel.y)) - p, d = p - spot(vUv - vec2(0., uTexel.y));
  vec3 n = normalize(cross(abs(r.z) < abs(l.z) ? r : l, abs(u.z) < abs(d.z) ? u : d)); ivec2 q = ivec2(gl_FragCoord.xy) & 3; float turn_ = float(((q.x + q.y * 4) * 7) & 15) / 16. * 6.2832, dark = 0.;
  vec2 reach = min(vec2(.62 / -p.z) / uLens.zw * .5, vec2(.09));
  for (int k = 0; k < 10; k++) {
    float a = turn_ + float(k) * 2.39996, s = sqrt((float(k) + .6) / 10.); vec3 v = spot(vUv + vec2(cos(a), sin(a)) * reach * s) - p; float far = dot(v, v);
    dark += max(0., dot(v, n) - .02) / (far + .012) * smoothstep(1., .3, far) * .36;
  }
  color = vec4(vec3(clamp(1. - dark / 10. * 1.9, 0., 1.)), 1.);
}`;
  /* Bloom: halve with a wide filter (the first step keeps only bright light), then add back up. */
  const DOWN_FS = HEAD + `uniform sampler2D uImage; uniform vec2 uTexel; uniform float uKeep; in vec2 vUv; layout(location=0) out vec4 color;
void main() { vec3 c = texture(uImage, vUv).rgb * 4.; for (int k = 0; k < 4; k++) c += texture(uImage, vUv + uTexel * vec2(k < 2 ? -1. : 1., (k & 1) == 0 ? -1. : 1.)).rgb; c /= 8.;
  if (uKeep > 0.) { float l = max(c.r, max(c.g, c.b)); c = min(c * max(0., l - uKeep) / max(l, .001), vec3(6.)); } color = vec4(c, 1.); }`;
  const UP_FS = HEAD + `uniform sampler2D uImage; uniform vec2 uTexel; in vec2 vUv; layout(location=0) out vec4 color;
void main() { vec3 c = vec3(0.); for (int y = -1; y <= 1; y++) for (int x = -1; x <= 1; x++) c += texture(uImage, vUv + uTexel * vec2(x, y)).rgb * float((2 - abs(x)) * (2 - abs(y))); color = vec4(c / 16., 1.); }`;
  /* Tone curve, a gentle grade, and the page's own background behind the land. */
  const COMPOSITE_FS = HEAD + `
uniform sampler2D uImage, uBloom, uNook; uniform float uBloomAmount, uExposure, uLightPage, uNooks; uniform vec2 uTexel; uniform vec3 uBack, uHaze; uniform vec2 uAspect; in vec2 vUv; layout(location=0) out vec4 color;
vec3 curve(vec3 x) { return clamp((x * (2.51 * x + .03)) / (x * (2.43 * x + .59) + .14), 0., 1.); }
void main() {
  vec4 scene = texture(uImage, vUv); vec3 bloom = texture(uBloom, vUv).rgb * uBloomAmount; float cover = clamp(scene.a, 0., 1.);
  if (uNooks > 0.) {
    // The nooks were sampled in a pattern that repeats every 4 pixels: a window of exactly that size removes it.
    vec2 at = vUv / uTexel - 2., low = floor(at), f = at - low, a = (low + .5 + 1. / (2. - f)) * uTexel, b = (low + 2.5) * uTexel, c = (low + 3.5 + f / (1. + f)) * uTexel;
    vec3 wx = vec3(2. - f.x, 1., 1. + f.x), wy = vec3(2. - f.y, 1., 1. + f.y);
    vec3 rows = vec3(dot(wx, vec3(texture(uNook, a).r, texture(uNook, vec2(b.x, a.y)).r, texture(uNook, vec2(c.x, a.y)).r)),
      dot(wx, vec3(texture(uNook, vec2(a.x, b.y)).r, texture(uNook, b).r, texture(uNook, vec2(c.x, b.y)).r)),
      dot(wx, vec3(texture(uNook, vec2(a.x, c.y)).r, texture(uNook, vec2(b.x, c.y)).r, texture(uNook, c).r)));
    float open = dot(rows, wy) / 16.;
    scene.rgb *= mix(vec3(1.), mix(vec3(.16, .17, .25), vec3(1.), open), uNooks);
  }
  vec3 c = curve((scene.rgb + bloom) * uExposure); float g = dot(c, vec3(.3, .59, .11)); c = mix(vec3(g), c, 1.06); c *= mix(vec3(.955, .985, 1.06), vec3(1.025, 1.005, .965), smoothstep(.05, .7, g)); c = pow(clamp(c, 0., 1.), vec3(1. / 2.2));
  vec2 d = (vUv - vec2(.5, .47)) * uAspect; vec3 back = mix(uHaze, uBack, smoothstep(.05, .85, length(d)));
  back += uLightPage > .5 ? vec3(0.) : pow(clamp(bloom * .6, 0., 1.), vec3(1. / 2.2)) * .5; c *= 1. - .16 * smoothstep(.45, 1.05, length(d)) * (1. - uLightPage);
  float dither = fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453) - .5; color = vec4(mix(back, c, cover) + dither / 255., 1.);
}`;

  V.GL.SHADERS = {
    ground: [GROUND_VS, GROUND_FS], cloud: [CLOUD_VS, CLOUD_FS], blade: [BLADE_VS, BLADE_FS], cliff: [CLIFF_VS, CLIFF_FS], prop: [PROP_VS, PROP_FS], cell: [CELL_VS, CELL_FS], ghost: [CELL_VS, GHOST_FS],
    rider: [RIDER_VS, PROP_FS], animal: [ANIMAL_VS, ANIMAL_FS], propShadow: [PROP_VS, LEAF_SHADOW_FS], cellShadow: [CELL_VS, SHADOW_FS], animalShadow: [ANIMAL_VS, SHADOW_FS],
    contact: [CONTACT_VS, CONTACT_FS], print: [PRINT_VS, PRINT_FS], particle: [PARTICLE_VS, PARTICLE_FS], ring: [RING_VS, RING_FS], air: [AIR_VS, AIR_FS],
    islet: [ISLET_VS, PROP_FS], nook: [SCREEN_VS, NOOK_FS], down: [SCREEN_VS, DOWN_FS], up: [SCREEN_VS, UP_FS], composite: [SCREEN_VS, COMPOSITE_FS],
  };
})(typeof window === 'undefined' ? globalThis : window);

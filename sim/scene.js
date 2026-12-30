// The room in 3D and the lamps in it, shared by every page (furniture: pokoj.js). The room's size, where the lamps
// hang and what they do all come from the rig and the 512 DMX values; Hue, Govee and the strips from home().
// How it is drawn:
//   - beams are real volumes of lit haze (a ray through each cone, in a half-size buffer), not painted shells;
//   - lamps light the floor, the walls and the console with an inverse-square law, and their light bounces back;
//   - everything is drawn in high dynamic range and brought to the screen by one exposure / tone curve that keeps
//     the hue of a colour (a red beam stays red), with glow from the bright parts only;
//   - furniture casts shadows and cuts beams; soft shade sits in corners and under things;
//   - lasers draw their picture on the wall and thin sheets of light in the haze; lamps are small models.
// Room coordinates: x along wall A, y into the room, z up.
import { decode, headDirection, headOf } from "./decode.js";
import { AIR, beamIn, turn } from "./ruch.js";
import { roomHit } from "./roomhit.js";
import { furnish } from "./pokoj.js";
import { oakTextures } from "./oak.js";
import { floorGlints } from "./floor-glints.js";
import { floorReflection } from "./floor-reflection.js";
import { lampModels } from "./lampy.js";

const UV_RGB = [0.35, 0.08, 0.95];
// Per kind of lamp: beam widening per metre, lens radius, light on surfaces (candela at full),
// brightness of the beam in haze, how fast that fades along the beam (2 = inverse square), where the beam's soft
// edge starts (0 = all soft, 1 = hard), haze samples per pixel, brightness of the lens itself, share in bounce light.
const KIND = {
  head: { slope: 0.045, r0: 0.038, candela: 250, air: 12, fall: 1.75, edge: 0.35, steps: 10, lens: 160, bounce: 1.0 },
  par: { slope: 0.29, r0: 0.07, candela: 50, air: 2.1, fall: 1.35, edge: 0.15, steps: 12, lens: 16, bounce: 1.0 },
  cob: { slope: 0.47, r0: 0.1, candela: 130, air: 1.6, fall: 1.35, edge: 0.1, steps: 12, lens: 14, bounce: 3 },
};
// Quality steps, best first: screen pixel ratio cap, smoothing samples, haze buffer size, haze steps factor.
const TIERS = [
  { ratio: 2, msaa: 4, vol: 0.5, steps: 1 },
  { ratio: 1, msaa: 4, vol: 0.5, steps: 1 },
  { ratio: 1, msaa: 2, vol: 0.4, steps: 0.7 },
  { ratio: 0.75, msaa: 0, vol: 0.4, steps: 0.5 },
];
// Red, green and blue together on the PARs come out as cream white, not as pure white.
const PAR_WHITE = [1, 0.86, 0.66];
// What a laser draws, by the "beam" of its profile: a green one a star with a plus, an RGB one a diamond in many colours.
// Real ones draw what their look says; this is only a picture. figure: strokes in units of half the picture's size.
// size (metres, half), z (height of its middle on the wall) and turn (degrees) are ASSUMED, nobody has measured them:
// until measured is true the scene says so in words whenever that laser is drawn.
const star = Array.from({ length: 11 }, (_, i) => { const a = Math.PI / 2 + i * Math.PI / 5, r = i & 1 ? 0.52 : 1; return [Math.cos(a) * r, Math.sin(a) * r]; });
const LASER_AT = {
  green: { figure: [star, [[-0.24, 0], [0.24, 0]], [[0, -0.24], [0, 0.24]]], half: 0.2, z: 2.3, turn: 0, colours: [[0, 1, 0.12]], measured: false },
  rgb: { figure: [[[0, 1], [0.8, 0], [0, -1], [-0.8, 0], [0, 1]]], half: 0.2, z: 2.3, turn: 0, colours: [[1, 0.02, 0.06], [0.06, 1, 0.1], [0.1, 0.2, 1]], measured: false },
};
const SLOW_MS = 19, WATCH_FRAMES = 90;      // a run of frames slower than this steps the quality down
const GOBO = { open: 0, dots: 1, rings: 2, split: 3 };
const LASER_SHAPES = {
  star: [star, [[-0.24, 0], [0.24, 0]], [[0, -0.24], [0, 0.24]]],
  diamond: [[[0, 1], [0.8, 0], [0, -1], [-0.8, 0], [0, 1]]],
  fan: [[[-1, -0.3], [0, 0.7], [1, -0.3]], [[-0.66, -0.5], [0, 0.7], [0.66, -0.5]], [[0, -0.7], [0, 0.7]]],
  line: [[[-1, 0], [1, 0]]],
};
const LASER_SHAPE_NAMES = { gwiazda: "star", romb: "diamond", wachlarz: "fan", linia: "line" };

export function goboFor(head, value) {
  if (!Number.isInteger(value)) return "open";
  return Object.keys(GOBO).find(name => Number.isInteger(head?.gobos?.[name]) && head.gobos[name] === value) ?? "open";
}

export function showingLaser(presets, dmx, start) {
  // The simulator can distinguish saved patterns by their complete output. It does not interpret unfamiliar channels.
  const matches = off => presets.find(preset => {
    const channels = Object.entries(preset.channels || {});
    const shutter = Number(preset.off_channel);
    return channels.some(([, value]) => Number(value) > 0) && (!off || Number(preset.channels[shutter]) > 0) && channels.every(([channel, value]) =>
      dmx[start + Number(channel) - 2] === (off && Number(channel) === shutter ? 0 : Number(value)));
  });
  const preset = matches(false);
  return preset ? { preset, on: true } : { preset: matches(true), on: false };
}

export function laserPreviewShape(preset) {
  if (Object.hasOwn(LASER_SHAPES, preset?.preview?.shape)) return preset.preview.shape;
  for (const word of (preset?.name || "").toLowerCase().split(/[^\p{L}]+/u)) {
    if (Object.hasOwn(LASER_SHAPES, word)) return word;
    if (Object.hasOwn(LASER_SHAPE_NAMES, word)) return LASER_SHAPE_NAMES[word];
  }
  return "default";
}

const QUAD_VS = "varying vec2 vUv;void main(){vUv=uv;gl_Position=vec4(position.xy,0.0,1.0);}";
const IGN = "float ign(vec2 p){return fract(52.9829189*fract(dot(p,vec2(0.06711056,0.00583715))));}";
const GOBO_MASK = `float goboMask(vec2 p,float g,float soft){
  if(g>2.5)return smoothstep(0.105-soft,0.145+soft,abs(p.x));
  if(g>1.5){float r=length(p);return max(1.0-smoothstep(0.055,0.092+soft,abs(r-0.29)),1.0-smoothstep(0.055,0.092+soft,abs(r-0.72)));}
  if(g>0.5){vec2 q=vec2(abs(p.x),p.y);float d=min(length(q-vec2(0.37,0.25)),min(length(p-vec2(0.0,-0.43)),length(p-vec2(0.0,0.58))));
    return 1.0-smoothstep(0.13,0.17+soft,d);}
  return 1.0;
}`;

// Haze lit by one lamp. The mesh only marks the pixels the cone can cover; the light along the eye's ray through
// the cone is added up here, up to the first wall or object (scene depth).
const VOL_VS = `uniform vec3 A;uniform vec3 U;uniform vec3 X;uniform vec3 Y;uniform float r0;uniform float slope;uniform float L;
  varying vec3 vw;
  void main(){float r=(r0+slope*position.z*L)*1.12+0.01;vw=A+U*(position.z*L)+(X*position.x+Y*position.y)*r;
    gl_Position=projectionMatrix*viewMatrix*vec4(vw,1.0);}`;
const VOL_FS = `#include <packing>
  uniform sampler2D tDepth;uniform sampler2D tNoise;uniform vec2 res;uniform float near;uniform float far;uniform vec3 fwd;
  uniform vec3 A;uniform vec3 U;uniform vec3 X;uniform vec3 Y;uniform vec3 col;uniform float r0;uniform float slope;uniform float L;uniform float fall;
  uniform float edge;uniform float haze;uniform float T;uniform float steps;uniform float seed;uniform float scatter;
  uniform sampler2D tShade;uniform mat4 shadeM;uniform float shaded;uniform float gobo;
  varying vec3 vw;
  ${IGN}
  ${GOBO_MASK}
  void main(){
    vec3 o=cameraPosition;vec3 d=normalize(vw-o);
    float zv=-perspectiveDepthToViewZ(texture2D(tDepth,gl_FragCoord.xy/res).x,near,far);
    float t0=0.0,t1=zv/max(1e-4,dot(d,fwd));
    float h0=r0/slope;vec3 ap=A-U*h0;vec3 co=o-ap;      // the cone's point lies a little behind the lens
    float c2=1.0/(1.0+slope*slope),du=dot(d,U),cu=dot(co,U);
    float a=du*du-c2,b=2.0*(du*cu-dot(d,co)*c2),c=cu*cu-dot(co,co)*c2;
    float disc=b*b-4.0*a*c;
    if(disc<=0.0){if(a<0.0)discard;}
    else{float sq=sqrt(disc),ta=(-b-sq)/(2.0*a),tb=(-b+sq)/(2.0*a);if(ta>tb){float s=ta;ta=tb;tb=s;}
      if(a<0.0){t0=max(t0,ta);t1=min(t1,tb);}else if(du>0.0)t0=max(t0,tb);else t1=min(t1,ta);}
    if(abs(du)>1e-5){float s0=(h0-cu)/du,s1=(h0+L-cu)/du;t0=max(t0,min(s0,s1));t1=min(t1,max(s0,s1));}
    else if(cu<h0||cu>h0+L)discard;
    if(t1<=t0)discard;
    float dt=(t1-t0)/steps,j=ign(gl_FragCoord.xy+seed),sum=0.0;
    for(int i=0;i<12;i++){if(float(i)>=steps)break;
      vec3 p=o+d*(t0+(float(i)+j)*dt);vec3 q=p-ap;float h=dot(q,U);float x=length(q-U*h)/(slope*h);
      if(shaded>0.5){vec4 q4=shadeM*vec4(p,1.0);vec3 m=q4.xyz/q4.w;                 // furniture cuts the beam
        if(m.x>0.0&&m.x<1.0&&m.y>0.0&&m.y<1.0&&unpackRGBAToDepth(texture2D(tShade,m.xy))<m.z-0.0008)continue;}
      float prof=(1.0-smoothstep(edge,1.0,x))*(0.36+0.64*exp(-3.2*x*x));
      if(gobo>0.5)prof*=goboMask(vec2(dot(q,X),dot(q,Y))/(slope*h),gobo,0.028+0.025*h/L);
      float n=texture2D(tNoise,p.xz*0.19+vec2(p.y*0.13+T*0.011,T*0.007-p.y*0.21)).r;
      n=0.6*n+0.4*texture2D(tNoise,p.zy*0.47+vec2(T*0.017-p.x*0.3,p.x*0.11)).r;
      sum+=prof*pow(h0/h,fall)*mix(1.0,smoothstep(0.18,0.85,n)*1.75,0.4+0.5*haze);}
    float mu=dot(-d,U);
    float ph=pow((1.0+scatter*scatter)/(1.0+scatter*scatter-2.0*scatter*mu),1.5);
    gl_FragColor=vec4(col*(sum*dt*ph),1.0);}`;

const GOBO_VS = `varying vec3 world;
  void main(){vec4 p=modelMatrix*vec4(position,1.0);world=p.xyz;gl_Position=projectionMatrix*viewMatrix*p;}`;
const GOBO_FS = `#include <packing>
  varying vec3 world;uniform vec3 A;uniform vec3 U;uniform vec3 X;uniform vec3 Y;uniform vec3 color;
  uniform vec3 bounds;uniform float r0;uniform float slope;uniform float gobo;uniform float power;uniform float focus;
  uniform sampler2D tShade;uniform mat4 shadeM;uniform float shaded;
  ${GOBO_MASK}
  void main(){
    if(abs(world.x)>bounds.x||abs(world.z)>bounds.z||world.y<0.0||world.y>bounds.y)discard;
    if(shaded>0.5){vec4 clip=shadeM*vec4(world,1.0);vec3 q=clip.xyz/clip.w;
      if(q.x>0.0&&q.x<1.0&&q.y>0.0&&q.y<1.0&&unpackRGBAToDepth(texture2D(tShade,q.xy))<q.z-0.002)discard;}
    vec3 v=world-A;float h=max(0.01,dot(v,U));
    vec2 p=vec2(dot(v,X),dot(v,Y))/max(0.001,r0+slope*h);
    float r=length(p), edge=(1.0-smoothstep(0.83,1.0,r))*(0.78+0.22*exp(-2.0*r*r));
    float distanceFalloff=clamp(focus*focus/max(0.12,h*h),0.50,1.7);
    gl_FragColor=vec4(color*(power*edge*distanceFalloff*goboMask(p,gobo,0.012+0.018*h)),1.0);
  }`;

// A laser line: a ribbon that always faces the eye, never thinner than a pixel and a half.
const LASER_VS = `attribute vec3 other;attribute vec2 side;attribute float power;attribute vec3 tint;varying vec3 vc;uniform float px;uniform float width;
  varying float vx;varying vec3 vw;varying float vk;varying float vp;
  void main(){vec4 p=viewMatrix*vec4(position,1.0);vec4 q=viewMatrix*vec4(other,1.0);
    vec3 ax=normalize(q.xyz-p.xyz)*side.y;vec3 s=normalize(cross(ax,p.xyz));
    float w=max(width,px*-p.z);vk=width/w;vx=side.x;vp=power;vc=tint;vw=position;
    p.xyz+=s*side.x*w;gl_Position=projectionMatrix*p;}`;
const LASER_FS = `varying vec3 vc;uniform float I;uniform float haze;uniform float T;uniform sampler2D tNoise;
  varying float vx;varying vec3 vw;varying float vk;varying float vp;
  void main(){float core=exp(-vx*vx*14.0),halo=exp(-vx*vx*2.6)*0.12;
    float n=texture2D(tNoise,vw.xz*0.9+vec2(vw.y*0.7+T*0.05,-T*0.035)).r;
    float spark=0.55+0.9*n*n+1.6*pow(texture2D(tNoise,vw.zx*3.1+vec2(T*0.21,vw.y*2.0-T*0.13)).r,6.0);
    float air=step(vp,1.0);                              // on the wall the line is steady, in the air it sparkles
    gl_FragColor=vec4(vc*(vp*(core+halo)*mix(1.0,I*mix(1.0,spark,0.3+0.6*haze),air)*mix(0.35,1.0,vk)),1.0);}`;
// The sheet of light that a moving laser point draws in the haze between the lens and one stroke of its picture.
// Seen along the sheet there is more lit haze in the way, so its edge-on parts are the brightest.
const SHEET_VS = `attribute vec3 plane;attribute vec3 tint;varying vec3 vc;varying vec3 vw;varying vec3 vn;void main(){vc=tint;vw=position;vn=plane;gl_Position=projectionMatrix*viewMatrix*vec4(position,1.0);}`;
const SHEET_FS = `varying vec3 vc;uniform float I;uniform float haze;uniform float T;uniform sampler2D tNoise;uniform vec3 from;varying vec3 vw;varying vec3 vn;
  void main(){vec3 d=normalize(vw-cameraPosition);float r=length(vw-from);
    float n=texture2D(tNoise,vw.xz*0.55+vec2(vw.y*0.6+T*0.04,-T*0.03)).r;n=0.55*n+0.45*texture2D(tNoise,vw.zx*2.1+vec2(T*0.09,vw.y*1.7-T*0.07)).r;
    float along=min(7.0,1.0/max(0.02,abs(dot(d,normalize(vn)))));
    gl_FragColor=vec4(vc*(I*0.0075*along*(0.6/(0.25+r))*smoothstep(0.15,0.8,n)*1.8*(0.3+haze)),1.0);}`;

// The bright parts only, at half size: what the glow is made from.
const PRE_FS = `uniform sampler2D tScene;uniform sampler2D tVol;varying vec2 vUv;
  void main(){vec3 c=texture2D(tScene,vUv).rgb+texture2D(tVol,vUv).rgb;float m=max(c.r,max(c.g,c.b));
    gl_FragColor=vec4(min(c,vec3(40.0))*(0.04+0.96*smoothstep(0.7,2.4,m)),1.0);}`;
const DOWN_FS = `uniform sampler2D t;uniform vec2 px;varying vec2 vUv;
  void main(){vec3 c=texture2D(t,vUv).rgb*4.0;c+=texture2D(t,vUv+px).rgb+texture2D(t,vUv-px).rgb;
    c+=texture2D(t,vUv+vec2(px.x,-px.y)).rgb+texture2D(t,vUv-vec2(px.x,-px.y)).rgb;gl_FragColor=vec4(c/8.0,1.0);}`;
const UP_FS = `uniform sampler2D t;uniform sampler2D add;uniform vec2 px;varying vec2 vUv;
  void main(){vec3 c=texture2D(t,vUv+vec2(px.x*2.0,0.0)).rgb+texture2D(t,vUv-vec2(px.x*2.0,0.0)).rgb;
    c+=texture2D(t,vUv+vec2(0.0,px.y*2.0)).rgb+texture2D(t,vUv-vec2(0.0,px.y*2.0)).rgb;
    c+=2.0*(texture2D(t,vUv+px).rgb+texture2D(t,vUv-px).rgb+texture2D(t,vUv+vec2(px.x,-px.y)).rgb+texture2D(t,vUv-vec2(px.x,-px.y)).rgb);
    gl_FragColor=vec4(c/12.0+texture2D(add,vUv).rgb,1.0);}`;
// Everything together, then exposure, the tone curve, the screen's gamma, darker corners and a little grain
// (the grain hides the steps that dark gradients would otherwise show on an 8-bit screen).
const FINAL_FS = `#include <packing>
  uniform sampler2D tScene;uniform sampler2D tVol;uniform sampler2D tBloom;uniform sampler2D tDepth;
  uniform vec3 air;uniform float glow;uniform float exposure;uniform float near;uniform float far;uniform float seed;
  uniform float floorLook;
  varying vec2 vUv;
  ${IGN}
  vec3 tone(vec3 c){float m=max(c.r,max(c.g,c.b));if(m<=1e-5)return vec3(0.0);
    float t=clamp(m*(2.51*m+0.03)/(m*(2.43*m+0.59)+0.14),0.0,1.0);
    return mix(c*(t/m),vec3(t),0.42*smoothstep(3.0,30.0,m));}
  void main(){
    vec3 c=texture2D(tScene,vUv).rgb+texture2D(tVol,vUv).rgb;
    float z=-perspectiveDepthToViewZ(texture2D(tDepth,vUv).x,near,far);
    c+=air*(1.0-exp(-0.2*z));                              // the whole room's haze glows a little
    c+=texture2D(tBloom,vUv).rgb*glow;
    c=tone(c*exposure);
    if(floorLook>0.5){
      float m=max(c.r,max(c.g,c.b)), l=dot(c,vec3(0.2126,0.7152,0.0722));
      float mids=smoothstep(0.07,0.42,l), bright=smoothstep(0.35,0.9,m);
      c=max(vec3(0.0),mix(vec3(l),c,mix(0.87,1.10,mids)));
      c*=mix(0.84,1.07,smoothstep(0.025,0.56,m));
      c*=mix(vec3(0.93,0.98,1.08),vec3(1.055,1.01,0.94),bright);
    }
    vec2 v=vUv-0.5;c*=1.0-mix(0.38,0.53,floorLook)*dot(v,v);
    c=mix(c*12.92,1.055*pow(c,vec3(1.0/2.4))-0.055,step(0.0031308,c));
    gl_FragColor=vec4(c+(ign(gl_FragCoord.xy+seed)-0.5)/255.0,1.0);}`;

function canvasTexture(size, draw) {
  const c = document.createElement("canvas"); c.width = size[0]; c.height = size[1];
  draw(c.getContext("2d"), size[0], size[1]);
  const t = new THREE.CanvasTexture(c); t.encoding = THREE.sRGBEncoding;
  return t;
}

// Smooth noise that repeats at its edges (the drifting unevenness of haze).
function noiseTexture() {
  const N = 256, data = new Uint8Array(N * N * 4), layer = (cells) => {
    const g = Float32Array.from({ length: cells * cells }, () => Math.random()), out = new Float32Array(N * N);
    for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) {
      const fx = x / N * cells, fy = y / N * cells, x0 = Math.floor(fx), y0 = Math.floor(fy);
      const sx = (fx - x0) * (fx - x0) * (3 - 2 * (fx - x0)), sy = (fy - y0) * (fy - y0) * (3 - 2 * (fy - y0));
      const at = (i, j) => g[(j % cells) * cells + (i % cells)];
      out[y * N + x] = (at(x0, y0) * (1 - sx) + at(x0 + 1, y0) * sx) * (1 - sy) + (at(x0, y0 + 1) * (1 - sx) + at(x0 + 1, y0 + 1) * sx) * sy;
    }
    return out;
  };
  const a = layer(8), b = layer(24), c = layer(64);
  for (let i = 0; i < N * N; i++) { const v = 255 * (0.55 * a[i] + 0.3 * b[i] + 0.15 * c[i]); data[i * 4] = data[i * 4 + 1] = data[i * 4 + 2] = v; data[i * 4 + 3] = 255; }
  const t = new THREE.DataTexture(data, N, N, THREE.RGBAFormat);
  t.wrapS = t.wrapT = THREE.RepeatWrapping; t.magFilter = t.minFilter = THREE.LinearFilter; t.needsUpdate = true;
  return t;
}

// The grain of rolled paint on the walls and the ceiling, as heights (0..1); repeats at its edges.
function plasterTexture() {
  const N = 512, data = new Uint8Array(N * N * 4), sum = new Float32Array(N * N);
  for (const [cells, k] of [[40, 0.25], [92, 0.45], [170, 0.3]]) {
    const g = Float32Array.from({ length: cells * cells }, () => Math.random());
    for (let y = 0; y < N; y++) for (let x = 0; x < N; x++) {
      const fx = x / N * cells, fy = y / N * cells, x0 = fx | 0, y0 = fy | 0, x1 = (x0 + 1) % cells, y1 = (y0 + 1) % cells, a = fx - x0, b = fy - y0;
      const sx = a * a * (3 - 2 * a), sy = b * b * (3 - 2 * b);
      sum[y * N + x] += k * ((g[y0 * cells + x0] * (1 - sx) + g[y0 * cells + x1] * sx) * (1 - sy) + (g[y1 * cells + x0] * (1 - sx) + g[y1 * cells + x1] * sx) * sy);
    }
  }
  for (let i = 0; i < N * N; i++) { data[i * 4] = data[i * 4 + 1] = data[i * 4 + 2] = 255 * sum[i]; data[i * 4 + 3] = 255; }
  const t = new THREE.DataTexture(data, N, N, THREE.RGBAFormat);
  t.wrapS = t.wrapT = THREE.RepeatWrapping; t.magFilter = THREE.LinearFilter; t.minFilter = THREE.LinearMipmapLinearFilter; t.generateMipmaps = true; t.anisotropy = 8; t.needsUpdate = true;
  return t;
}

// Where the camera stands and what it looks at, in room metres, worked out from the room's size: always inside the walls.
// all: the whole room, wide: the same for a narrow preview, dj: from behind the desk, top: from above, heads: the pipes.
export const viewsOf = ({ width_m: W, depth_m: D, ceiling_m: H }) => ({
  all: { from: [W - 0.45, D * 0.45, 1.7], at: [W * 0.25, D * 0.5, 1.2] },
  wide: { from: [W - 0.3, D * 0.5, 1.75], at: [W * 0.25, D * 0.5, 1.2], fov: 76 },
  dj: { from: [0.75, D * 0.2, 1.65], at: [W * 0.78, D * 0.68, 1.25] },
  top: { from: [W - 0.6, D - 0.15, H - 0.15], at: [W * 0.42, D * 0.4, 0] },
  floor: { from: [W * 0.78, D * 0.86, Math.min(1.15, H * 0.5)], at: [W * 0.25, D * 0.42, H * 0.56], fov: 66 },
  heads: { from: [W * 0.7, D * 0.4, 0.9], at: [0, D * 0.5, 2.1] },
  out: { from: [W * 0.6, D + 3.0, H + 1.5], at: [W * 0.5, D * 0.4, 0.95] },      // a doll's house: the near wall is not there
});

export function createScene(rig, view, first = "all") {      // first: the view it opens with
  const room = rig.room.room, W = room.width_m, D = room.depth_m, H = room.ceiling_m;
  const P = (x, y, z) => new THREE.Vector3(x - W / 2, z, y - D / 2);
  const V = d => new THREE.Vector3(d[0], d[2], d[1]);

  const R = new THREE.WebGLRenderer({ antialias: false, powerPreference: "high-performance" });
  R.physicallyCorrectLights = true; R.autoClear = true;
  view.appendChild(R.domElement);
  const S = new THREE.Scene(); S.background = new THREE.Color(0x000000);
  const SV = new THREE.Scene();                    // the lit haze, drawn on its own at part size
  const views = viewsOf(room), start = views[first] || views.all;
  const C = new THREE.PerspectiveCamera(start.fov || 64, 1, 0.05, 50);
  C.position.copy(P(...start.from));
  const O = new THREE.OrbitControls(C, R.domElement);
  O.target.copy(P(...start.at)); O.enableDamping = true; O.maxDistance = 14; O.update();
  const GLOW = 1, LASERS = 2;                       // draw these after the depth pass; they never stop another beam
  const noise = noiseTexture();

  // ---- the room -------------------------------------------------------------------------------------------
  const base = new THREE.HemisphereLight(0x8d9ab8, 0x4c4a52, 0.15);        // never pitch black: with nothing playing the room is still there
  const bounce = new THREE.HemisphereLight(0x000000, 0x000000, 1);    // light coming back off floor and walls
  S.add(base, bounce);
  // Every material carries both pictures, a white dot where it has none: so they all share two or three shader programs
  // instead of one each, and the scene opens in half the time.
  const dot = canvasTexture([1, 1], (g) => { g.fillStyle = "#fff"; g.fillRect(0, 0, 1, 1); });
  const std = (o) => new THREE.MeshStandardMaterial({ map: dot, emissiveMap: dot, ...o });
  // Walls and ceiling: light, plain paint with a fine grain that only low light shows. No picture on them: any
  // picture stretched over a whole wall reads as dirt.
  const grain = plasterTexture(), painted = (w, h, bumpScale, o) => { const t = grain.clone(); t.needsUpdate = true; t.repeat.set(w / 0.9, h / 0.9); return std({ ...o, bumpMap: t, bumpScale }); };
  const wall = { color: 0xb4b4b3, roughness: 0.9 };
  const wallM = painted(W, H, 0.0016, wall), sideM = painted(D, H, 0.0016, wall);
  const ceilM = painted(W, D, 0.0034, { color: 0xb8b7b5, roughness: 0.78 });
  const oak = oakTextures(THREE, W, D);
  const floorM = std({ ...oak, normalScale: new THREE.Vector2(.29, .29), roughness: 0.87 });
  const lightFloorM = std({ map: oak.map, roughness: .46 });
  const plane = (w, h, m, pos, rx, ry) => { const p = new THREE.Mesh(new THREE.PlaneGeometry(w, h), m); p.position.copy(pos); p.rotation.set(rx, ry, 0, "YXZ"); S.add(p); return p; };
  const floor = plane(W, D, floorM, P(W / 2, D / 2, 0), -Math.PI / 2, 0);
  plane(W, D, ceilM, P(W / 2, D / 2, H), Math.PI / 2, 0);
  plane(W, H, wallM, P(W / 2, 0, H / 2), 0, 0);                    // wall A
  plane(W, H, wallM, P(W / 2, D, H / 2), 0, Math.PI);              // wall C
  plane(D, H, sideM, P(0, D / 2, H / 2), 0, Math.PI / 2);          // wall D
  plane(D, H, sideM, P(W, D / 2, H / 2), 0, -Math.PI / 2);         // wall B
  const boxAt = (w, h, d, pos, m, parent = S) => { const b = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), m); b.position.copy(pos); parent.add(b); return b; };
  const trim = std({ color: 0xb8b8bc, roughness: 0.6 });
  boxAt(W, 0.08, 0.02, P(W / 2, 0.01, 0.04), trim); boxAt(W, 0.08, 0.02, P(W / 2, D - 0.01, 0.04), trim);
  boxAt(0.02, 0.08, D, P(0.01, D / 2, 0.04), trim); boxAt(0.02, 0.08, D, P(W - 0.01, D / 2, 0.04), trim);

  // Soft shade where things meet (corners, under and behind furniture): one see-through dark sheet per surface.
  // Entries: [middle across, middle up, width, height, softness in metres, darkness]; u to the right seen from the room.
  const SURFACE = { floor: [W, D, (u, v) => P(u, v, 0.004), [-Math.PI / 2, 0]], ceiling: [W, D, (u, v) => P(u, v, H - 0.004), [Math.PI / 2, 0]],
    A: [W, H, (u, v) => P(u, 0.004, v), [0, 0]], B: [D, H, (u, v) => P(W - 0.004, u, v), [0, -Math.PI / 2]],
    C: [W, H, (u, v) => P(W - u, D - 0.004, v), [0, Math.PI]], D: [D, H, (u, v) => P(0.004, D - u, v), [0, Math.PI / 2]] };
  function shade(name, spots) {
    const [w, h, at, [rx, ry]] = SURFACE[name], k = 128, up = name === "floor" ? (v) => v : (v) => h - v;
    const map = canvasTexture([w * k, h * k], (g, cw, ch) => {
      for (const [u, v, bw, bh, soft, dark] of spots) {     // drawn off the sheet: only the blurred shadow lands on it
        g.shadowColor = `rgba(0,0,0,${dark})`; g.shadowBlur = soft * k; g.shadowOffsetX = 4000; g.fillStyle = "#000";
        g.fillRect((u - bw / 2) * k - 4000, (up(v) - bh / 2) * k, bw * k, bh * k);
      }
      g.shadowColor = "transparent";
      for (const [x0, y0, x1, y1] of [[0, 0, 0, 1], [0, ch, 0, -1], [0, 0, 1, 0], [cw, 0, -1, 0]]) for (const [reach, dark] of [[0.55, 0.13], [0.12, 0.16]]) {
        const gr = g.createLinearGradient(x0, y0, x0 + x1 * reach * k, y0 + y1 * reach * k);
        for (let i = 0; i <= 6; i++) gr.addColorStop(i / 6, `rgba(0,0,0,${dark * (1 - i / 6) ** 2})`);
        g.fillStyle = gr; g.fillRect(0, 0, cw, ch);
      }
    });
    const sheet = plane(w, h, new THREE.MeshBasicMaterial({ map, transparent: true, depthWrite: false }), at(w / 2, h / 2), rx, ry); sheet.renderOrder = -1;
  }

  // ---- lamps ----------------------------------------------------------------------------------------------
  const glowTex = canvasTexture([128, 128], (g) => {
    const gr = g.createRadialGradient(64, 64, 0, 64, 64, 64);
    gr.addColorStop(0, "rgba(255,255,255,1)"); gr.addColorStop(0.12, "rgba(255,255,255,0.55)");
    gr.addColorStop(0.4, "rgba(255,255,255,0.1)"); gr.addColorStop(1, "rgba(255,255,255,0)");
    g.fillStyle = gr; g.fillRect(0, 0, 128, 128);
  });
  const additive = (color) => ({ map: glowTex, color, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false });
  const metal = std({ color: 0x26262b, roughness: 0.45, metalness: 0.3, emissive: 0x040405 });   // a trace of self-light: lamps stay findable in the dark
  const mesh = (geometry, material, parent, at) => { const m = new THREE.Mesh(geometry, material); if (at) m.position.set(...at); parent.add(m); return m; };
  // A phone has room for fewer lights in a shader: there the home lamps only glow, they do not light the room.
  const roomy = R.capabilities.maxFragmentUniforms >= 400;
  const bareRoom = S.children.length;
  const touching = furnish({ S, P, W, D, GLOW, std, canvasTexture, mesh, grain, room: rig.room });
  // Walls and ceiling are painted on the inside only, so from outside you look through the near ones. What hangs on a
  // near wall (a door, a window...) steps aside too; what hangs high (pipes, strips) and the lamps stay.
  const hung = [], reach = new THREE.Box3();
  for (const o of S.children.slice(bareRoom)) {
    if (o.isLight || reach.setFromObject(o).isEmpty() || reach.min.y > H - 0.5) continue;
    const near = [reach.max.z < -D / 2 + 0.3, reach.min.z > D / 2 - 0.3, reach.max.x < -W / 2 + 0.3, reach.min.x > W / 2 - 0.3];
    if (near.some(Boolean)) hung.push([o, near, o.visible]);
  }
  for (const name of Object.keys(SURFACE)) shade(name, touching[name] || []);
  // Everything that can stand in the light, baked into one unseen shape: what the lamps cast shadows of. One draw a lamp.
  const caps = R.capabilities, shadows = roomy && caps.isWebGL2 && caps.maxTextures >= 16 && caps.maxVaryings >= 24;
  const shaper = new THREE.Mesh(new THREE.BufferGeometry(), new THREE.MeshBasicMaterial({ colorWrite: false, depthWrite: false }));
  if (shadows) {
    R.shadowMap.enabled = true; R.shadowMap.type = THREE.PCFShadowMap;
    const points = [], v = new THREE.Vector3(); S.updateMatrixWorld(true);
    for (const top of S.children.slice(bareRoom)) top.traverse(o => {
      if (!o.isMesh || o.material.transparent || o.material.blending === THREE.AdditiveBlending) return;
      const g = o.geometry.index ? o.geometry.toNonIndexed() : o.geometry, p = g.attributes.position;
      for (let i = 0; i < p.count; i++) { v.fromBufferAttribute(p, i).applyMatrix4(o.matrixWorld); points.push(v.x, v.y, v.z); }
    });
    shaper.geometry.setAttribute("position", new THREE.Float32BufferAttribute(points, 3));
    shaper.castShadow = true; shaper.frustumCulled = false; S.add(shaper);
  }
  const models = lampModels({ S, P, W, D, H, GLOW, std, canvasTexture });      // how the lamps look and hang on the pipes

  let haze = AIR, hazeTarget = AIR, hazeFixed = null, clock = 0, tier = 0;
  let look = "natural", limitFps = 0, fixedQuality = false, disposed = false, laserDark = false;
  const shared = { tDepth: { value: null }, tNoise: { value: noise }, res: { value: new THREE.Vector2(1, 1) }, near: { value: C.near },
    far: { value: C.far }, fwd: { value: new THREE.Vector3() }, haze: { value: 0 }, T: { value: 0 }, seed: { value: 0 } };
  const volGeometry = new THREE.CylinderGeometry(1, 1, 1, 20, 1, false); volGeometry.rotateX(Math.PI / 2); volGeometry.translate(0, 0, 0.5);
  const maskGeometry = new THREE.PlaneGeometry(2, 2);
  const roomBounds = { value: new THREE.Vector3(W / 2 + 0.008, H + 0.008, D / 2 + 0.008) };
  const beams = [], eye = new THREE.Vector3();
  function makeBeam(kind, model) {
    const k = KIND[kind], rp = model.origin, pos = P(...rp);
    const u = { ...shared, A: { value: new THREE.Vector3() }, U: { value: new THREE.Vector3(0, -1, 0) }, X: { value: new THREE.Vector3() },
      Y: { value: new THREE.Vector3() }, col: { value: new THREE.Color(0) }, r0: { value: k.r0 }, slope: { value: k.slope }, L: { value: 1 },
      fall: { value: k.fall }, edge: { value: k.edge }, steps: { value: k.steps }, gobo: { value: 0 },
      scatter: { value: { head: .34, par: .23, cob: .18 }[kind] },
      tShade: { value: null }, shadeM: { value: new THREE.Matrix4() }, shaded: { value: 0 } };
    const vol = new THREE.Mesh(volGeometry, new THREE.ShaderMaterial({ uniforms: u, vertexShader: VOL_VS, fragmentShader: VOL_FS,
      blending: THREE.AdditiveBlending, transparent: true, depthTest: false, depthWrite: false, side: THREE.BackSide }));
    vol.frustumCulled = false; SV.add(vol);
    const sp = new THREE.SpotLight(0xffffff, 0, 0, Math.min(1.2, Math.atan(k.slope) * 1.3), kind === "head" ? 0.45 : 0.75, 2);
    sp.position.copy(pos); S.add(sp, sp.target);
    let moved = true;                               // the shadow is drawn again only when the lamp turned (a fixed one: once)
    if (shadows) {
      sp.castShadow = true; sp.shadow.mapSize.setScalar(kind === "head" ? 512 : 1024); sp.shadow.camera.near = 0.15; sp.shadow.camera.far = 8;
      sp.shadow.bias = -0.0006; sp.shadow.normalBias = 0.012; sp.shadow.radius = kind === "head" ? 2 : 6; sp.shadow.autoUpdate = false;
      u.shadeM.value = sp.shadow.matrix;
    }
    const fill = kind === "head" ? new THREE.PointLight(0xffffff, 0, 2.6, 2) : null;      // a head's pool lights what is near it
    if (fill) S.add(fill);
    const c = new THREE.Color(), d3 = new THREE.Vector3(0, -1, 0), side = new THREE.Vector3(), lensAt = new THREE.Vector3();
    const power = { value: 0 };
    const mask = kind === "head" ? new THREE.Mesh(maskGeometry, new THREE.ShaderMaterial({
      uniforms: { A: u.A, U: u.U, X: u.X, Y: u.Y, r0: u.r0, slope: u.slope, gobo: u.gobo, bounds: roomBounds,
        color: { value: c }, power, focus: u.L, tShade: u.tShade, shadeM: u.shadeM, shaded: u.shaded },
      vertexShader: GOBO_VS, fragmentShader: GOBO_FS,
      blending: THREE.AdditiveBlending, transparent: true, depthWrite: false,
    })) : null;
    if (mask) { mask.visible = false; mask.layers.set(GLOW); S.add(mask); }
    const beam = {
      level: 0, kind, color: c, weight: k.bounce,
      spot: sp, lensAt, aim: d3,
      aimDir(d) {
        moved = true;
        const hit = roomHit(rp, d, { W, D, H });
        const L = Math.max(0.05, hit.dist), t = P(...hit.point), n = V(hit.normal);
        d3.copy(V(d)).normalize();
        u.U.value.copy(d3); u.A.value.copy(pos).addScaledVector(d3, model.front); u.L.value = Math.max(0.02, L - model.front);
        side.set(1, 0, 0); if (Math.abs(d3.x) > 0.9) side.set(0, 0, 1);
        u.X.value.crossVectors(d3, side).normalize(); u.Y.value.crossVectors(d3, u.X.value);
        sp.target.position.copy(t); model.point(t, d3);
        lensAt.copy(pos).addScaledVector(d3, model.front);
        if (fill) fill.position.copy(t).addScaledVector(n, 0.22);
        if (mask) {
          const stretch = Math.max(0.23, -d3.dot(n));
          const radius = Math.min(1.7, (k.r0 + k.slope * u.L.value) / stretch);
          mask.position.copy(t).addScaledVector(n, 0.006);
          mask.lookAt(mask.position.clone().add(n));
          mask.scale.set(radius, radius, 1);
        }
      },
      set(rgb, i) { c.setRGB(rgb[0], rgb[1], rgb[2]); beam.level = i; },
      setGobo(name) { u.gobo.value = GOBO[name] ?? 0; },
      tick() {
        const i = beam.level;
        vol.visible = i > 0.002;
        u.col.value.copy(c).multiplyScalar(i * k.air * beamIn(haze, 0.22)); u.steps.value = Math.max(4, Math.round(k.steps * TIERS[tier].steps));
        const patterned = mask && u.gobo.value > 0;
        sp.color.copy(c); sp.intensity = k.candela * i * (patterned ? 0.25 : 1);
        if (mask) {
          mask.visible = !!patterned && i > 0.002;
          power.value = Math.min(8, 12 * i / Math.max(0.6, u.L.value * u.L.value));
        }
        if (sp.castShadow && moved && i > 0.002) { sp.shadow.needsUpdate = true; moved = false; }
        u.shaded.value = sp.castShadow && sp.shadow.map ? 1 : 0; u.tShade.value = sp.shadow.map ? sp.shadow.map.texture : null;
        if (fill) { fill.color.copy(c); fill.intensity = 1.1 * i * (patterned ? 0.65 : 1); }
        beam.lensFor(C.position);
      },
      lensFor(viewer) {
        // A reflected view of a lens sees the lamp from below, at a different angle.
        const into = Math.max(0, eye.copy(viewer).sub(lensAt).normalize().dot(d3));
        const see = kind === "head" ? 0.1 + 0.9 * Math.pow(into, 12) : 0.3 + 0.7 * into * into;
        model.lens.color.copy(c).multiplyScalar(beam.level * k.lens * see).addScalar(model.rest || 0.035);
      },
    };
    beams.push(beam);
    return beam;
  }

  // Laser: a picture drawn by a fast point on the opposite wall, above people's heads, and the light sheets that
  // the same strokes leave in the haze, with brighter rays to the picture's corners.
  const lasers = [], guess = document.createElement("div");
  guess.textContent = "Laser: wielkość i wysokość obrazu są przybliżone"; guess.hidden = true;
  Object.assign(guess.style, { position: "absolute", left: "50%", bottom: "4.2rem", transform: "translateX(-50%)", zIndex: 1, background: "rgba(12,13,15,.8)", color: "#d2cfc6", padding: ".4rem .8rem", borderRadius: ".35rem", font: "500 max(12px, .85rem)/1.3 Inter, system-ui, sans-serif", pointerEvents: "none" });
  view.appendChild(guess);
  function makeLaser(pos, box, presets, startAddress) {
    const dir = pos[0] < W / 2 ? 1 : -1, { eye: eyeM, exit: from } = models.laser(pos, box), wallX = pos[0] < W / 2 ? W - 0.09 : 0.09;     // 9 cm off the wall: a window frame, a blind or a pipe there catches the picture too
    const how = LASER_AT[box], turn = how.turn * Math.PI / 180, cos = Math.cos(turn) * how.half, sin = Math.sin(turn) * how.half;
    const rgb = [0, 1, 2].map(k => how.colours.reduce((sum, c) => sum + c[k], 0) / how.colours.length);       // all of it together
    const I = { value: 0 }, air = { I, haze: shared.haze, T: shared.T, tNoise: shared.tNoise };
    const px = { value: 0.001 }, groups = new Map();
    function drawing(figure) {
      const at = [], other = [], side = [], power = [], tint = [], index = [], sheet = [], normal = [], sheetTint = [];
      const ray = (a, b, k, ca, cb = ca) => {
        const n = at.length / 3;
        for (const [p, q, sy, c] of [[a, b, 1, ca], [b, a, -1, cb]]) for (const sx of [-1, 1]) { at.push(p.x, p.y, p.z); other.push(q.x, q.y, q.z); side.push(sx, sy); power.push(k); tint.push(...c); }
        index.push(n, n + 1, n + 2, n + 1, n + 3, n + 2);
      };
      for (const line of figure) {
        const points = line.map(([u, v]) => P(wallX, pos[1] - dir * (u * cos - v * sin), how.z + u * sin + v * cos)), far = Math.max(...line.map(p => Math.hypot(...p)));
        const colour = (i) => how.colours[Math.floor(i / (line.length - 1) * how.colours.length) % how.colours.length];
        line.forEach((p, i) => {
          if (i && far > 0.5 && Math.hypot(...p) > far * 0.75) ray(from, points[i], 0.2, colour(i));         // the outer corners, where the point rests
          if (!i) return;
          const steps = how.colours.length > 1 ? 6 : 1;                 // a stroke changes colour on its way
          for (let k = 0; k < steps; k++) {
            const a = points[i - 1].clone().lerp(points[i], k / steps), b = points[i - 1].clone().lerp(points[i], (k + 1) / steps), n = new THREE.Vector3().crossVectors(a.clone().sub(from), b.clone().sub(from)).normalize();
            const c = colour(i - 1 + k / steps); ray(a, b, 4, c);
            for (const q of [from, a, b]) { sheet.push(q.x, q.y, q.z); normal.push(n.x, n.y, n.z); sheetTint.push(...c); }
          }
        });
      }
      const attribute = (g, name, list, size) => g.setAttribute(name, new THREE.Float32BufferAttribute(list, size));
      const g = new THREE.BufferGeometry(), group = new THREE.Group(); group.visible = false; S.add(group);
      attribute(g, "position", at, 3); attribute(g, "other", other, 3); attribute(g, "side", side, 2); attribute(g, "power", power, 1); attribute(g, "tint", tint, 3); g.setIndex(index);
      const f = new THREE.BufferGeometry(); attribute(f, "position", sheet, 3); attribute(f, "plane", normal, 3); attribute(f, "tint", sheetTint, 3);
      const light = (geometry, uniforms, vertexShader, fragmentShader) => {
        const m = new THREE.Mesh(geometry, new THREE.ShaderMaterial({ uniforms, vertexShader, fragmentShader, blending: THREE.AdditiveBlending, transparent: true, depthWrite: false, side: THREE.DoubleSide }));
        m.frustumCulled = false; m.layers.set(LASERS); group.add(m);
      };
      light(g, { ...air, px, width: { value: 0.005 } }, LASER_VS, LASER_FS); light(f, { ...air, from: { value: from } }, SHEET_VS, SHEET_FS);
      return group;
    }
    let active = drawing(how.figure);
    groups.set("default", active);
    const wash = new THREE.PointLight(new THREE.Color(...rgb), 0, 2.2, 2); wash.position.copy(P(wallX - dir * 0.3, pos[1], how.z)); S.add(wash);
    const laser = {
      on: false, rgb, measured: how.measured, preset: null,
      set(on, dmx) {
        const match = showingLaser(presets, dmx, startAddress), preset = match.preset;
        on = preset ? match.on : on;
        const name = laserPreviewShape(preset);
        active.visible = false;
        if (!groups.has(name)) groups.set(name, drawing(LASER_SHAPES[name]));
        active = groups.get(name);
        laser.preset = preset?.name ?? null;
        laser.on = active.visible = !!on;
        wash.intensity = on ? 0.1 : 0;
        eyeM.color.setRGB(...(on ? rgb.map(v => v * 6 + 0.3) : [0.01, 0.01, 0.01]));
        return on;
      },
      tick(p) { I.value = 3.2 * beamIn(haze, 0.3); px.value = p; },
    };
    lasers.push(laser);
    return laser;
  }

  function makeFogMachine(pos) {
    // A long box with a dark front, the nozzle in the middle and small LED lenses round it.
    const o = P(pos[0], pos[1], pos[2] - 0.05);
    mesh(new THREE.BoxGeometry(0.25, 0.21, 0.36), std({ color: 0x9a9da2, roughness: 0.4, metalness: 0.4 }), S, [o.x, o.y, o.z - 0.07]);
    mesh(new THREE.BoxGeometry(0.256, 0.216, 0.12), metal, S, [o.x, o.y, o.z + 0.17]);
    for (const s of [-1, 1]) mesh(new THREE.BoxGeometry(0.012, 0.06, 0.025), metal, S, [o.x + s * 0.09, o.y + 0.13, o.z - 0.04]);
    mesh(new THREE.BoxGeometry(0.2, 0.014, 0.028), metal, S, [o.x, o.y + 0.163, o.z - 0.04]);
    for (let i = 0; i < 6; i++) { const a = i / 6 * Math.PI * 2; mesh(new THREE.CircleGeometry(0.014, 16), std({ color: 0x6a6a70, roughness: 0.15 }), S, [o.x + Math.cos(a) * 0.066, o.y + Math.sin(a) * 0.066, o.z + 0.231]); }
    const nozzle = mesh(new THREE.CylinderGeometry(0.02, 0.028, 0.05, 12), std({ color: 0x3a3a40, roughness: 0.4, metalness: 0.6, emissive: 0x000000 }), S, [o.x, o.y, o.z + 0.26]);
    nozzle.rotation.x = Math.PI / 2;
    return { set(on) { hazeTarget = on ? 1 : AIR; nozzle.material.emissive.setHex(on ? 0x596070 : 0x000000); } };
  }

  // Fixed-aim lamps point into the room from whichever wall they hang on.
  function fixedTarget(pos, down) {
    const [x, y] = pos;
    const onSideWall = Math.min(x, W - x) < Math.min(y, D - y);
    return onSideWall
      ? P(x + (W / 2 - x) * down, y + (D / 2 - y) * 0.3, 0)
      : P(x + (W / 2 - x) * 0.25, y + (D / 2 - y) * down * 1.2, 0);
  }

  const lamps = {};
  const headGobos = new Map();
  const approvedLasers = rig.calibration?.lasers?.approved || [];
  for (const f of rig.fixtures) {
    const toward = (t, [x, y, z]) => [t.x + W / 2 - x, t.z + D / 2 - y, t.y - z];
    if (f.kind === "par" || f.kind === "par_uv") {
      const model = models.can(f.pos, f.kind); lamps[f.key] = makeBeam("par", model); lamps[f.key].aimDir(toward(fixedTarget(f.pos, 1.0), model.origin));
    } else if (f.kind === "cob") {
      const model = models.can(f.pos, "cob"); lamps[f.key] = makeBeam("cob", model); lamps[f.key].aimDir(toward(fixedTarget(f.pos, 1.1), model.origin));
    } else if (f.kind === "head") {
      lamps[f.key] = makeBeam("head", models.head(f.pos, rig.calibration?.head?.mounts?.[f.key])); lamps[f.key].aimDir([0, 0, -1]);
      if (f.channels?.gobo) headGobos.set(f.key, f.channels.gobo);
    }
    else if (f.kind === "laser") lamps[f.key] = makeLaser(f.pos, f.beam === "green" ? "green" : "rgb",
      approvedLasers.filter(preset => preset.laser === f.key), f.start ?? Math.min(...Object.values(f.channels)));
    else if (f.kind === "fog") lamps[f.key] = makeFogMachine(f.pos);
  }

  // Hue, Govee and the ceiling strips, the room's background: each has a shape, a halo on what is behind it and
  // some light of its own; all of them join the room's bounce light.
  const homeNow = [];
  const fade = canvasTexture([8, 128], (g) => { for (let y = 0; y < 128; y++) { const v = 255 * Math.pow(1 - y / 127, 3.2) | 0; g.fillStyle = `rgb(${v},${v},${v})`; g.fillRect(0, y, 8, 1); } });
  const diodes = canvasTexture([32, 8], (g) => { g.fillStyle = "#2a2a2a"; g.fillRect(0, 0, 32, 8); g.fillStyle = "#fff"; g.fillRect(11, 1, 10, 6); });
  diodes.wrapS = THREE.RepeatWrapping; diodes.anisotropy = 8;
  function makeHome(f) {
    const [x, y, z] = f.pos, c = new THREE.Color(0), panel = f.kind === "hexa" || f.kind === "glide", glow = panel ? std({ color: 0x8c8c8c, roughness: 0.7 }) : new THREE.MeshBasicMaterial({ color: 0x050506 }), then = [];
    const halo = (geometry, k, map = glowTex) => { const m = new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({ ...additive(0x000000), map })); m.layers.set(GLOW); then.push(() => m.material.color.copy(c).multiplyScalar(k)); return m; };
    const group = new THREE.Group(); S.add(group);
    let weight = 0.25;
    if (f.kind === "spot") {
      const d = V(f.aim || [0, 0, -1]).normalize(), at = P(x, y, z - 0.05);
      const can = new THREE.Group(); can.position.copy(at); S.add(can); can.lookAt(at.clone().add(d));
      const tube = new THREE.CylinderGeometry(0.03, 0.03, 0.11, 18); tube.rotateX(Math.PI / 2); mesh(tube, metal, can);
      mesh(new THREE.CylinderGeometry(0.006, 0.006, 0.07, 8), metal, S, [at.x, at.y + 0.05, at.z]);
      mesh(new THREE.CircleGeometry(0.026, 18), glow, can, [0, 0, 0.056]).layers.set(GLOW);
      const light = new THREE.SpotLight(0xffffff, 0, 0, 0.42, 0.8, 2); light.position.copy(at); light.target.position.copy(at).add(d); if (roomy) S.add(light, light.target);
      then.push(() => { light.color.copy(c); light.intensity = 9; });
    } else if (f.kind === "back") {                 // behind the monitor: only its light on the wall is seen
      const light = new THREE.PointLight(0xffffff, 0, 1.6, 2); light.position.copy(P(x, y, z)); if (roomy) S.add(light);
      then.push(() => { light.color.copy(c); light.intensity = 1.6; }); weight = 0.3;
    } else if (f.kind === "strip") {
      weight = 0.6;
      const low = f.pos[2] < 1;                      // along the floor, above the skirting; else under the ceiling
      const lamp = std({ color: 0x9a9a96, roughness: 0.7, emissiveMap: diodes });     // off: a pale tape
      f.path.slice(1).forEach((b, i) => {
        const a = f.path[i], len = Math.hypot(b[0] - a[0], b[1] - a[1]), side = a[1] === b[1];
        const turn = side ? (a[1] > D / 2 ? Math.PI : 0) : (a[0] > W / 2 ? -Math.PI / 2 : Math.PI / 2);
        const wall = new THREE.Group(); wall.position.copy(P((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, low ? 0 : H)); wall.rotation.y = turn; S.add(wall);
        const uv = (g, n) => { for (let k = 0; k < g.attributes.uv.count; k++) g.attributes.uv.setX(k, g.attributes.uv.getX(k) * n); return g; };
        mesh(uv(new THREE.PlaneGeometry(len, 0.011), Math.round(len * 30)), lamp, wall, [0, low ? 0.09 : -0.022, 0.012]).layers.set(GLOW);
        // Where the two strips meet, the glow of one fades out as the other's fades in.
        const along = Math.cos(turn) * (b[0] - a[0]) - Math.sin(turn) * (b[1] - a[1]) > 0 ? 1 : -1, meet = 0.5;
        const from = !low && i === 0 ? meet : 0, to = !low && i === f.path.length - 2 ? meet : 0, whole = len + from + to;
        const sheet = (flip) => {
          const g = new THREE.PlaneGeometry(whole, 0.75, 24, 1), p = g.attributes.position, colours = [];
          for (let k = 0; k < p.count; k++) {
            const x = p.getX(k) + along * (to - from) / 2, d = x * along + len / 2;      // metres from the segment's start
            const v = Math.min(1, from ? Math.max(0, (d + from) / (2 * from)) : 1, to ? Math.max(0, (len + to - d) / (2 * to)) : 1);
            p.setX(k, x); colours.push(v, v, v);
            if (flip) g.attributes.uv.setY(k, 1 - g.attributes.uv.getY(k));
          }
          g.setAttribute("color", new THREE.Float32BufferAttribute(colours, 3)); return g;
        };
        const down = halo(sheet(low), 0.55, fade); down.position.set(0, low ? 0.45 : -0.375, 0.006); wall.add(down);
        const over = halo(sheet(!low), 0.7, fade); over.rotation.x = low ? -Math.PI / 2 : Math.PI / 2; over.position.set(0, low ? 0.006 : -0.006, 0.375); wall.add(over);
        down.material.vertexColors = over.material.vertexColors = true;
      });
      then.push(() => lamp.emissive.copy(c).multiplyScalar(7));
    } else {
      const add = (geometry, a, b, turn = 0) => { const m = mesh(geometry, glow, group, [a, b, 0.025]); m.rotation.z = turn; m.layers.set(GLOW); };
      let size;
      if (f.kind === "hexa") {
        const w = 0.18;                             // seven panels, corners up
        for (const [a, b] of [[0, 0], [-0.5, 1], [1, 0], [1.5, -1], [-0.5, -1], [-1.5, -1], [-2, -2]]) {
          const frame = mesh(new THREE.CylinderGeometry(w * 0.565, w * 0.565, 0.02, 6), std({ color: 0xb9b9bc, roughness: 0.6 }), group, [a * w, b * w * 0.866, 0.012]); frame.rotation.x = Math.PI / 2;
          add(new THREE.CircleGeometry(w * 0.535, 6), a * w, b * w * 0.866, Math.PI / 6);
        }
        size = [1.7, 1.4]; weight = 0.35;
      } else {
        const leg = 1.0, lean = 0.66;               // two arms meeting at the top, like a roof
        for (const s of [-1, 1]) add(new THREE.PlaneGeometry(0.055, leg), s * Math.sin(lean) * leg / 2, -Math.cos(lean) * leg / 2, s * lean);
        for (const s of [-1, 1]) { const h = halo(new THREE.PlaneGeometry(0.75, leg + 0.6), 0.9); h.position.set(s * Math.sin(lean) * leg / 2, -Math.cos(lean) * leg / 2, 0.008); h.rotation.z = s * lean; group.add(h); }
        weight = 0.35;
      }
      group.position.copy(P(x, y, z));
      group.rotation.y = { A: 0, B: -Math.PI / 2, C: Math.PI, D: Math.PI / 2 }[f.wall] ?? 0;
      if (size) { const h = halo(new THREE.PlaneGeometry(...size), 0.8); h.position.set(0, -0.1, 0.006); group.add(h); }
      const light = new THREE.PointLight(0xffffff, 0, 3, 2); light.position.set(0, -0.3, 0.45); if (roomy) group.add(light);
      then.push(() => { light.color.copy(c); light.intensity = 1.2; });
    }
    homeNow.push({ c, weight });
    return rgb => {
      c.setRGB(rgb[0] / 255, rgb[1] / 255, rgb[2] / 255);
      if (panel) glow.emissive.copy(c).multiplyScalar(2.6);       // off, the panels are plain white plastic
      else glow.color.copy(c).multiplyScalar(9).addScalar(0.02); for (const f of then) f();
    };
  }
  const spots = (rig.home || []).filter(f => f.kind === "spot");
  if (spots.length > 1) {                           // the black bar they hang on
    const a = P(...spots[0].pos), b = P(...spots[spots.length - 1].pos); a.y = b.y = H - 0.02;
    const bar = mesh(new THREE.BoxGeometry(0.07, 0.03, a.distanceTo(b) + 0.16), metal, S, a.clone().add(b).multiplyScalar(0.5).toArray()); bar.lookAt(b);
  }
  const homeLamps = Object.fromEntries((rig.home || []).map(f => [f.key, makeHome(f)]));
  function home(colours) { for (const [key, rgb] of Object.entries(colours || {})) homeLamps[key]?.(rgb); }

  if (shadows) S.traverse(o => { if (o.isMesh && o.material.isMeshStandardMaterial) o.receiveShadow = true; });
  const roomEmission = new Map();
  S.traverse(o => {
    for (const material of Array.isArray(o.material) ? o.material : [o.material]) {
      const colour = material?.emissive;
      if (colour && colour.r + colour.g + colour.b > 0) roomEmission.set(material, material.emissiveIntensity);
    }
  });
  let roomDark = false;

  let state = {};
  // Heads turn as fast as the real ones (ruch.js); `still`: a picture of one moment, everything is already there.
  const heads = {};                                 // head -> { at, want } in 16-bit pan and tilt
  function apply(dmx, still = false) {
    if (disposed) return;
    state = decode(dmx, rig);
    for (const [key, s] of Object.entries(state)) {
      const lamp = lamps[key];
      if (!lamp) continue;
      if (s.kind === "laser") {
        s.on = lamp.set(s.on, dmx); s.intensity = Number(s.on); s.preset = lamp.preset;
        continue;
      }
      if (s.kind === "fog") { lamp.set(s.on); continue; }
      if (s.kind === "head") {
        const h = heads[key] ||= { at: null, of: headOf(rig.calibration, key) };
        h.want = s.turned;
        if (still || !h.at) { h.at = h.want; lamp.aimDir(s.dir); }
        s.gobo = goboFor(rig.calibration.head, dmx[(headGobos.get(key) || 0) - 1]);
        lamp.setGobo(s.gobo);
      }
      let rgb = s.color, level = s.kind === "cob" ? s.intensity * 0.45 : s.intensity;
      if (s.kind === "par" || s.kind === "par_uv") { const white = Math.min(...rgb); rgb = rgb.map((c, i) => c - white + white * PAR_WHITE[i]); }
      if (s.uv > 0) {
        // UV reads as a dim violet glow on top of whatever colour the show gives.
        rgb = rgb.map((c, i) => c * s.intensity + UV_RGB[i] * s.uv * 0.5);
        level = Math.min(1, 0.45 + s.intensity * 0.55);
      }
      lamp.set(rgb, level);
    }
    const activeLasers = lasers.filter(laser => laser.on);
    const presets = activeLasers.map(laser => laser.preset).filter(Boolean);
    const note = presets.length ? `Laser: ${presets.join(" · ")} (wizualizacja przybliżona)` : "Laser: wielkość i wysokość obrazu są przybliżone";
    if (guess.textContent !== note) guess.textContent = note;
    guess.hidden = !activeLasers.some(laser => !laser.measured);
  }

  // ---- drawing --------------------------------------------------------------------------------------------
  const quadCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1), quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), null), QS = new THREE.Scene();
  quad.frustumCulled = false; QS.add(quad);
  const shader = (fs, uniforms) => new THREE.ShaderMaterial({ uniforms, vertexShader: QUAD_VS, fragmentShader: fs, depthTest: false, depthWrite: false });
  const pass = (material, target) => { quad.material = material; R.setRenderTarget(target); R.render(QS, quadCam); };
  const depthM = new THREE.MeshBasicMaterial({ colorWrite: false });
  const preM = shader(PRE_FS, { tScene: { value: null }, tVol: { value: null } });
  const downM = shader(DOWN_FS, { t: { value: null }, px: { value: new THREE.Vector2() } });
  const upM = shader(UP_FS, { t: { value: null }, add: { value: null }, px: { value: new THREE.Vector2() } });
  const finalM = shader(FINAL_FS, { tScene: { value: null }, tVol: { value: null }, tBloom: { value: null }, tDepth: { value: null },
    air: { value: new THREE.Color(0) }, glow: { value: 0.1 }, exposure: { value: 1 }, near: shared.near, far: shared.far,
    seed: shared.seed, floorLook: { value: 0 } });
  const hdr = { type: THREE.HalfFloatType, minFilter: THREE.LinearFilter, magFilter: THREE.LinearFilter, depthBuffer: false, stencilBuffer: false };
  const reflection = floorReflection(THREE, R, S, floor, oak, hdr, GLOW);
  const lensFor = eye => { for (const beam of beams) beam.lensFor(eye); };
  const reflectFloor = () => tier === 0 && caps.isWebGL2;
  let rtScene = null, rtDepth = null, rtVol = null, down = [], up = [];
  function releaseTargets() {
    for (const t of [rtScene, rtDepth, rtVol, ...down, ...up]) t?.dispose();
    rtScene = rtDepth = rtVol = null; down = []; up = [];
  }
  function targets(w, h) {
    releaseTargets();
    const q = TIERS[tier];
    floor.material = tier >= 2 ? lightFloorM : floorM;
    reflection.resize(w, h, reflectFloor());
    if (shadows) for (const b of beams) {
      b.spot.castShadow = tier < 2;                                      // the two plain steps draw no shadows
      if (b.spot.castShadow) b.spot.shadow.needsUpdate = true;
    }
    rtScene = q.msaa && R.capabilities.isWebGL2 ? new THREE.WebGLMultisampleRenderTarget(w, h, { ...hdr, depthBuffer: true })
      : new THREE.WebGLRenderTarget(w, h, { ...hdr, depthBuffer: true });
    if (rtScene.isWebGLMultisampleRenderTarget) rtScene.samples = q.msaa;
    rtDepth = new THREE.WebGLRenderTarget(w, h, { minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter, stencilBuffer: false });
    rtDepth.depthTexture = new THREE.DepthTexture(w, h, THREE.UnsignedIntType);
    const vw = Math.max(2, Math.round(w * q.vol)), vh = Math.max(2, Math.round(h * q.vol));
    rtVol = new THREE.WebGLRenderTarget(vw, vh, hdr);
    shared.res.value.set(vw, vh);
    const levels = tier >= 2 ? 3 : 5;
    for (let i = 0, bw = w, bh = h; i < levels; i++) {
      bw = Math.max(2, bw >> 1); bh = Math.max(2, bh >> 1);
      down.push(new THREE.WebGLRenderTarget(bw, bh, hdr)); if (i < levels - 1) up.push(new THREE.WebGLRenderTarget(bw, bh, hdr));
    }
    shared.tDepth.value = finalM.uniforms.tDepth.value = rtDepth.depthTexture;
  }

  const wash = new THREE.Color(), spill = new THREE.Color(), tmp = new THREE.Color();
  const glints = floorGlints(THREE, W, D, beams);
  glints.mesh.layers.set(GLOW);
  glints.mesh.renderOrder = 1;
  S.add(glints.mesh);
  let used = null;                                  // how much light the eye has got used to
  let last = performance.now(), due = null, slow = 0, watched = 0, watchedMs = 0, frames = 0, size = [0, 0];
  function render() {
    if (disposed || document.hidden || !rtScene || !view.clientWidth || !view.clientHeight) return false;
    const now = performance.now(), ms = now - last, dt = Math.min(1, ms / 1000);
    const interval = limitFps ? 1000 / limitFps : 0;
    if (due !== null && now < due - 0.5) return false;
    due = (due === null || now - due > interval ? now : due) + interval;
    last = now;
    // Haze builds over ~3 s while the machine runs and clears over ~25 s (or is set by hand: setHaze).
    if (hazeFixed !== null) haze = hazeFixed;
    else haze += hazeTarget > haze ? (hazeTarget - haze) * Math.min(1, dt / 3) : (hazeTarget - haze) * Math.min(1, dt / 25);
    clock += dt; frames++;
    for (const [key, h] of Object.entries(heads)) {
      if (h.at[0] === h.want[0] && h.at[1] === h.want[1]) continue;
      h.at = turn(h.at, h.want, dt, h.of);
      lamps[key].aimDir(headDirection(rig.calibration, h.at[0], h.at[1], key));
    }
    O.update();
    // The eye may leave the room, like in The Sims; only never under the floor.
    if (C.position.y < 0.12) { C.position.y = 0.12; C.lookAt(O.target); }
    const beyond = [C.position.z < -D / 2, C.position.z > D / 2, C.position.x < -W / 2, C.position.x > W / 2];
    for (const [o, near, shown] of hung) o.visible = shown && !near.some((n, i) => n && beyond[i]);
    C.updateMatrixWorld(); C.getWorldDirection(shared.fwd.value);
    shared.haze.value = haze; shared.T.value = clock; shared.seed.value = (frames % 64) * 7.31;
    wash.setRGB(0, 0, 0); spill.setRGB(0, 0, 0);
    const dark = laserDark && !beams.some(b => b.level > 0) && !homeNow.some(h => h.c.r + h.c.g + h.c.b > 0);
    if (roomDark !== dark) {
      roomDark = dark;
      base.intensity = dark ? 0 : 0.15;
      for (const [material, intensity] of roomEmission) material.emissiveIntensity = dark ? 0 : intensity;
    }
    for (const b of beams) {
      b.tick();
      tmp.copy(b.color).multiplyScalar(b.level * b.weight);
      (b.kind === "head" ? spill : wash).add(tmp);
    }
    glints.update(C.position, !dark && look !== "direction" && tier < 2 && !reflectFloor());
    for (const h of homeNow) wash.add(tmp.copy(h.c).multiplyScalar(h.weight));
    const px = 1.5 * 2 * Math.tan(C.fov * Math.PI / 360) / Math.max(1, size[1]);
    for (const l of lasers) { l.tick(px); if (l.on) spill.add(tmp.setRGB(...l.rgb).multiplyScalar(0.25)); }
    // What the lamps put on the floor and walls comes back as soft light from below and around.
    bounce.groundColor.copy(wash).multiplyScalar(0.042).add(tmp.copy(spill).multiplyScalar(0.022));
    bounce.color.copy(wash).multiplyScalar(0.046).add(tmp.copy(spill).multiplyScalar(0.01));
    finalM.uniforms.air.value.copy(wash).multiplyScalar(0.0035).add(tmp.copy(spill).multiplyScalar(0.005)).multiplyScalar(haze);
    // After a quiet passage the eye is wide open: a drop hits hard, then settles within a second or two.
    const now_ = wash.r + wash.g + wash.b + 0.6 * (spill.r + spill.g + spill.b);
    used = used === null ? now_ : used + (now_ - used) * (1 - Math.exp(-dt / (now_ > used ? 1.3 : 2.5)));
    finalM.uniforms.exposure.value = look === "direction" ? 1.12 : Math.max(0.9, Math.min(1.5, 1.95 / Math.pow(used + 2, 0.25)));
    finalM.uniforms.floorLook.value = look === "floor" ? 1 : 0;
    finalM.uniforms.glow.value = 0.07 + 0.09 * haze;

    C.layers.set(0); S.overrideMaterial = depthM; R.setRenderTarget(rtDepth); R.render(S, C);
    S.overrideMaterial = null; C.layers.enable(LASERS);
    if (!roomDark) C.layers.enable(GLOW);
    if (reflectFloor()) reflection.draw(C, !roomDark && look !== "direction", lensFor);
    R.setRenderTarget(rtScene); R.render(S, C);
    R.setRenderTarget(rtVol); R.render(SV, C);
    preM.uniforms.tScene.value = finalM.uniforms.tScene.value = rtScene.texture;
    preM.uniforms.tVol.value = finalM.uniforms.tVol.value = rtVol.texture;
    pass(preM, down[0]);
    for (let i = 1; i < down.length; i++) { downM.uniforms.t.value = down[i - 1].texture; downM.uniforms.px.value.set(0.5 / down[i - 1].width, 0.5 / down[i - 1].height); pass(downM, down[i]); }
    for (let i = up.length - 1, from = down[down.length - 1]; i >= 0; i--) {
      upM.uniforms.t.value = from.texture; upM.uniforms.add.value = down[i].texture; upM.uniforms.px.value.set(0.5 / from.width, 0.5 / from.height);
      pass(upM, up[i]); from = up[i];
    }
    finalM.uniforms.tBloom.value = up[0].texture;
    pass(finalM, null);

    // Too slow for a while (and not just a hidden tab or a hiccup): draw less finely from now on.
    if (!fixedQuality && frames > 20 && ms < 2000) {
      watched++; watchedMs += ms; if (ms > Math.max(SLOW_MS, interval * 1.15)) slow++;
      if (watched >= WATCH_FRAMES || watchedMs > 2500 && watched >= 4) {
        if (slow > watched * 0.6 && tier < TIERS.length - 1) { tier++; resize(); }
        watched = slow = watchedMs = 0;
      }
    }
    return true;
  }

  function resize(top) {
    if (disposed) return;
    if (top !== undefined) view.style.top = top + "px";
    const w = Math.max(1, view.clientWidth), h = Math.max(1, view.clientHeight);
    R.setPixelRatio(Math.min(TIERS[tier].ratio, devicePixelRatio)); R.setSize(w, h);
    const s = R.getDrawingBufferSize(new THREE.Vector2()); size = [s.x, s.y];
    targets(s.x, s.y); C.aspect = w / h; C.updateProjectionMatrix();
    due = null;
  }

  // lookFrom: put the camera at a room point looking at another (tests and close-ups).
  const lookFrom = (from, at) => { C.position.copy(P(...from)); O.target.copy(P(...at)); O.update(); };
  function show(name) {
    const angle = views[name];
    if (!angle || disposed) return;
    C.fov = angle.fov || 64; C.updateProjectionMatrix();
    lookFrom(angle.from, angle.at);
  }
  let beforeFloor = null;
  function setLook(name) {
    if (disposed || !["direction", "floor", "natural"].includes(name) || name === look) return;
    if (name === "floor") {
      beforeFloor = [C.position.clone(), O.target.clone(), C.fov];
      show("floor");
    } else if (look === "floor" && beforeFloor) {
      C.position.copy(beforeFloor[0]); O.target.copy(beforeFloor[1]); C.fov = beforeFloor[2];
      C.updateProjectionMatrix(); O.update(); beforeFloor = null;
    }
    look = name;
    used = null;
    due = null;
  }
  function setLaserDark(on) {
    if (disposed || !!on === laserDark) return;
    laserDark = !!on;
    due = null;
  }
  function setQuality(n, { limitFps: limit = 0, fixed = false } = {}) {
    if (disposed) return;
    const next = Number.isFinite(n) ? Math.max(0, Math.min(TIERS.length - 1, Math.floor(n))) : tier;
    limitFps = Number.isFinite(limit) ? Math.max(0, Math.min(120, limit)) : 0;
    fixedQuality = !!fixed;
    watched = slow = watchedMs = 0;
    due = null;
    if (next !== tier) { tier = next; resize(); }
  }
  function dispose() {
    if (disposed) return;
    disposed = true;
    O.dispose();
    releaseTargets();
    reflection.dispose();
    const objects = new Set([noise, maskGeometry, volGeometry, shaper.geometry, shaper.material, depthM, preM, downM, upM,
      finalM, floorM, lightFloorM, ...Object.values(oak)]);
    for (const world of [S, SV, QS]) world.traverse(node => {
      if (node.geometry) objects.add(node.geometry);
      if (node.shadow?.map) objects.add(node.shadow.map);
      for (const material of Array.isArray(node.material) ? node.material : [node.material]) {
        if (!material) continue;
        objects.add(material);
        for (const value of Object.values(material)) if (value?.isTexture) objects.add(value);
      }
    });
    for (const item of objects) item.dispose();
    R.dispose(); R.forceContextLoss();
    R.domElement.remove(); guess.remove();
  }
  const back = v => [v.x + W / 2, v.z + D / 2, v.y];
  function fixtureAt(clientX, clientY) {
    const box = R.domElement.getBoundingClientRect();
    C.updateMatrixWorld();
    let best = null, nearest = 24;
    for (const fixture of rig.fixtures) {
      const point = P(...fixture.pos);
      if (point.clone().applyMatrix4(C.matrixWorldInverse).z >= 0) continue;
      point.project(C);
      if (Math.abs(point.x) > 1 || Math.abs(point.y) > 1 || Math.abs(point.z) > 1) continue;
      const x = box.left + (point.x + 1) * box.width / 2;
      const y = box.top + (1 - point.y) * box.height / 2;
      const distance = Math.hypot(clientX - x, clientY - y);
      if (distance < nearest) {
        nearest = distance;
        best = fixture.key;
      }
    }
    return best;
  }
  return {
    apply, home, render, resize, show, lookFrom, setLook, setLaserDark, dispose, fixtureAt, state: () => state, haze: () => haze,
    // The haze: a number (the real smoke in the room, or a test) or null (follow the smoke machine in the picture);
    // for tests and measuring: where the camera is,
    // which quality step is in use (0 = best) and the renderer (for measuring).
    setHaze: v => { hazeFixed = v === null ? null : Math.max(0, Math.min(1, v)); },
    view: () => [back(C.position), back(O.target)], quality: () => tier, setQuality,
    renderer: R,
  };
}

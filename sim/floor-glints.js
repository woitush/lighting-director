// A broad, low-energy approximation of lens reflections on satin wood. It has no mirror camera or render target.
const VERTEX = `attribute vec4 footprint;attribute vec3 gloss;varying vec2 tile;varying vec3 tint;varying vec2 floorAt;
  void main(){
    vec2 major=footprint.zw, side=vec2(-major.y,major.x);
    vec2 p=footprint.xy+major*position.x+side*position.y*0.52;
    tile=position.xy;floorAt=p;tint=gloss;
    gl_Position=projectionMatrix*viewMatrix*vec4(p.x,0.008,p.y,1.0);
  }`;
const FRAGMENT = `uniform vec2 room;varying vec2 tile;varying vec3 tint;varying vec2 floorAt;
  void main(){
    vec2 dist=room-abs(floorAt);
    if(min(dist.x,dist.y)<0.0)discard;
    float falloff=exp(-4.2*dot(tile,tile))*(1.0-smoothstep(0.65,1.0,length(tile)));
    gl_FragColor=vec4(tint*falloff*smoothstep(0.0,0.12,min(dist.x,dist.y)),1.0);
  }`;

export function floorGlints(THREE, width, depth, beams) {
  const geometry = new THREE.InstancedBufferGeometry();
  geometry.setAttribute("position", new THREE.Float32BufferAttribute([-1,-1,0, 1,-1,0, 1,1,0, -1,1,0], 3));
  geometry.setIndex([0, 1, 2, 0, 2, 3]);
  const patches = new THREE.InstancedBufferAttribute(new Float32Array(beams.length * 4), 4).setUsage(THREE.DynamicDrawUsage);
  const colors = new THREE.InstancedBufferAttribute(new Float32Array(beams.length * 3), 3).setUsage(THREE.DynamicDrawUsage);
  geometry.setAttribute("footprint", patches); geometry.setAttribute("gloss", colors);
  const material = new THREE.ShaderMaterial({ vertexShader: VERTEX, fragmentShader: FRAGMENT,
    uniforms: { room: { value: new THREE.Vector2(width / 2, depth / 2) } },
    side: THREE.DoubleSide, blending: THREE.AdditiveBlending, transparent: true, depthWrite: false });
  const mesh = new THREE.Mesh(geometry, material);
  mesh.frustumCulled = false;
  mesh.visible = false;
  function update(eye, enabled) {
    let active = 0;
    if (enabled && eye.y > .05) for (const beam of beams) {
      const { lensAt, aim, level, color, kind } = beam;
      if (level < .012 || lensAt.y < .12) continue;
      const t = eye.y / (eye.y + lensAt.y);
      const x = eye.x + (lensAt.x - eye.x) * t, z = eye.z + (lensAt.z - eye.z) * t;
      if (Math.abs(x) > width / 2 + .12 || Math.abs(z) > depth / 2 + .12) continue;
      const dx = x - lensAt.x, dz = z - lensAt.z, distance = Math.hypot(dx, lensAt.y, dz);
      const incidence = lensAt.y / distance, forward = (dx * aim.x - lensAt.y * aim.y + dz * aim.z) / distance;
      if (forward < (kind === "head" ? .85 : .50)) continue;
      const direction = Math.hypot(dx, dz), size = .19 + .18 * (1 - incidence);
      const power = .13 * level * Math.pow(forward, kind === "head" ? 9 : 3)
        * (.45 + .65 * (1 - incidence) ** 2) / Math.max(1, distance * .38);
      patches.setXYZW(active, x, z, direction ? dx / direction * size : size, direction ? dz / direction * size : 0);
      colors.setXYZ(active++, color.r * power, color.g * power, color.b * power);
    }
    geometry.instanceCount = active;
    mesh.visible = active > 0;
    if (active) patches.needsUpdate = colors.needsUpdate = true;
  }
  return { mesh, update };
}

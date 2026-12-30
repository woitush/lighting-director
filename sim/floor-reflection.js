// The satin oak samples a blurred perspective view from below the floor in linear HDR.
const SIZE = 1 / 3, MAX_WIDTH = 480, MAX_HEIGHT = 320;

export function reflectionSize(width, height) {
  const scale = Math.min(SIZE, MAX_WIDTH / width, MAX_HEIGHT / height);
  return [Math.max(2, Math.round(width * scale)), Math.max(2, Math.round(height * scale))];
}

// For y=0, reflection flips world Y. Flipping local camera Y too keeps a
// proper right-handed view. The floor then samples the reflected image upside down.
function reflectedCamera(camera, mirror, clip, flipY, opposite) {
  mirror.matrix.multiplyMatrices(flipY, camera.matrixWorld).multiply(flipY);
  mirror.position.setFromMatrixPosition(mirror.matrix);
  if (mirror.position.y >= 0) return false;
  mirror.updateMatrixWorld(true);
  mirror.projectionMatrix.copy(camera.projectionMatrix);

  // Use the floor as the virtual camera's near plane. Keep only the room above it.
  clip.setComponents(0, 1, 0, -.002).applyMatrix4(mirror.matrixWorldInverse);
  const p = mirror.projectionMatrix.elements;
  const q = opposite.set((Math.sign(clip.normal.x) + p[8]) / p[0],
    (Math.sign(clip.normal.y) + p[9]) / p[5], -1, (1 + p[10]) / p[14]);
  const n = clip.normal, distance = n.x * q.x + n.y * q.y + n.z * q.z + clip.constant * q.w;
  if (distance <= 1e-5) return false;
  const scale = 2 / distance;
  p[2] = n.x * scale;
  p[6] = n.y * scale;
  p[10] = n.z * scale + 1;
  p[14] = clip.constant * scale;
  mirror.projectionMatrixInverse.copy(mirror.projectionMatrix).invert();
  return true;
}

const VERTEX = `
  varying vec2 floorUV;
  varying vec3 worldAt;
  void main() {
    floorUV = uv;
    vec4 world = modelMatrix * vec4(position, 1.0);
    worldAt = world.xyz;
    gl_Position = projectionMatrix * viewMatrix * world;
  }
`;

const FRAGMENT = `
  uniform sampler2D floorImage, floorNormal, floorRoughness;
  uniform vec2 floorScreen, floorTexel, grainRepeat;
  varying vec2 floorUV;
  varying vec3 worldAt;
  void main() {
    vec2 sampleAt = gl_FragCoord.xy * floorScreen;
    sampleAt.y = 1.0 - sampleAt.y;
    vec2 grainAt = floorUV * grainRepeat;
    vec2 normal = texture2D(floorNormal, grainAt).xy * 2.0 - 1.0;
    float roughness = texture2D(floorRoughness, grainAt).g;
    sampleAt += normal * floorTexel * 1.25;
    vec2 edge = min(sampleAt, 1.0 - sampleAt);
    vec2 blur = floorTexel * mix(1.25, 4.0, roughness);
    vec3 bounced = texture2D(floorImage, sampleAt).rgb * 0.36;
    bounced += texture2D(floorImage, sampleAt + vec2(blur.x, blur.y)).rgb * 0.16;
    bounced += texture2D(floorImage, sampleAt + vec2(-blur.x, blur.y)).rgb * 0.16;
    bounced += texture2D(floorImage, sampleAt + vec2(blur.x, -blur.y)).rgb * 0.16;
    bounced += texture2D(floorImage, sampleAt - blur).rgb * 0.16;
    float incidence = normalize(cameraPosition - worldAt).y;
    float grazing = pow(1.0 - clamp(incidence, 0.0, 1.0), 2.5);
    float keep = mix(0.055, 0.46, grazing) *
      smoothstep(0.0, 0.025, min(edge.x, edge.y)) * (1.0 - 0.45 * roughness);
    gl_FragColor = vec4(min(bounced, vec3(5.5)) * vec3(1.0, 0.93, 0.83) * keep, 1.0);
  }
`;

export function floorReflection(THREE, renderer, world, floor, oak, hdr, layer) {
  const camera = new THREE.PerspectiveCamera();
  camera.matrixAutoUpdate = false;
  const clip = new THREE.Plane(), flipY = new THREE.Matrix4().makeScale(1, -1, 1);
  const opposite = new THREE.Vector4();
  const transform = new THREE.Matrix4(), frustum = new THREE.Frustum(), floorBounds = new THREE.Box3();
  const uniforms = {
    floorImage: { value: null },
    floorNormal: { value: oak.normalMap },
    floorRoughness: { value: oak.roughnessMap },
    grainRepeat: { value: oak.roughnessMap.repeat },
    floorScreen: { value: new THREE.Vector2() },
    floorTexel: { value: new THREE.Vector2() },
  };
  const material = new THREE.ShaderMaterial({ uniforms, vertexShader: VERTEX, fragmentShader: FRAGMENT,
    transparent: true, depthWrite: false, blending: THREE.AdditiveBlending });
  const surface = new THREE.Mesh(floor.geometry, material);
  surface.position.copy(floor.position).y += .002;
  surface.quaternion.copy(floor.quaternion);
  surface.layers.set(layer);
  surface.renderOrder = -2;                            // the contact shade also darkens the reflection
  surface.visible = false;
  world.add(surface);
  let target;
  function resize(width, height, enabled) {
    if (!enabled) {
      target?.dispose();
      target = null;
      uniforms.floorImage.value = null;
      surface.visible = false;
      return;
    }
    const [w, h] = reflectionSize(width, height);
    if (target) target.setSize(w, h);
    else target = new THREE.WebGLRenderTarget(w, h, { ...hdr, depthBuffer: true });
    uniforms.floorScreen.value.set(1 / width, 1 / height);
    uniforms.floorTexel.value.set(1 / w, 1 / h);
    uniforms.floorImage.value = target.texture;
    floorBounds.setFromObject(floor).expandByScalar(.012);
  }
  function draw(viewer, enabled, updateLens) {
    surface.visible = false;
    if (!target || !enabled || viewer.position.y < .12) return false;
    frustum.setFromProjectionMatrix(transform.multiplyMatrices(viewer.projectionMatrix, viewer.matrixWorldInverse));
    if (!frustum.intersectsBox(floorBounds) || !reflectedCamera(viewer, camera, clip, flipY, opposite)) return false;

    camera.layers.mask = viewer.layers.mask;
    const previous = renderer.getRenderTarget(), visible = floor.visible;
    const { autoUpdate, needsUpdate } = renderer.shadowMap;
    floor.visible = false;
    // The main depth pass already refreshed shadow maps for these lights.
    renderer.shadowMap.autoUpdate = renderer.shadowMap.needsUpdate = false;
    try {
      updateLens(camera.position);
      renderer.setRenderTarget(target);
      renderer.render(world, camera);
      surface.visible = true;
    } finally {
      floor.visible = visible;
      renderer.shadowMap.autoUpdate = autoUpdate;
      renderer.shadowMap.needsUpdate = needsUpdate;
      renderer.setRenderTarget(previous);
      updateLens(viewer.position);
    }
    return true;
  }
  return { resize, draw, dispose: () => resize(0, 0, false) };
}

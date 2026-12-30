// One repeat of staggered boards and the finish that follows their grain.
const SIZE = [1024, 512], ROWS = 10;

export function oakTextures(THREE, roomWidth, roomDepth) {
  const [width, height] = SIZE;
  const contexts = Array.from({ length: 3 }, () => {
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    return canvas.getContext("2d");
  });
  const [albedo, relief, finish] = contexts;
  let seed = 7;
  const random = () => (seed = seed * 16807 % 2147483647) / 2147483647;
  const rowHeight = height / ROWS, plankWidth = width / 3;
  for (let row = 0; row < ROWS; row++) {
    const y = row * rowHeight, offset = random() * width;
    for (let board = 0; board < 3; board++) {
      const shade = .91 + random() * .15, warmth = random() * 10, roughness = 111 + random() * 38 | 0;
      const grain = Array.from({ length: 42 }, () => [
        random() * rowHeight, .5 + random() * 1.7, random() * plankWidth,
        plankWidth * (.12 + random() * .78), random() > .38,
      ]);
      const knot = random() < .6 ? [random() * plankWidth, rowHeight * (.23 + random() * .54), 2 + random() * 4] : null;
      for (const x of [offset + board * plankWidth, offset + board * plankWidth - width]) {
        for (const g of contexts) { g.save(); g.beginPath(); g.rect(x, y, plankWidth, rowHeight); g.clip(); }
        albedo.fillStyle = `rgb(${(186 + warmth) * shade | 0},${159 * shade | 0},${(133 - warmth) * shade | 0})`;
        relief.fillStyle = "#808080";
        finish.fillStyle = `rgb(${roughness},${roughness},${roughness})`;
        for (const g of contexts) g.fillRect(x, y, plankWidth, rowHeight);
        for (const [at, size, from, length, dark] of grain) {
          albedo.fillStyle = dark ? "#69452115" : "#ffecd71f";
          relief.fillStyle = dark ? "#1919191e" : "#fafafa20";
          finish.fillStyle = dark ? "#eeeeee20" : "#34343414";
          for (const g of contexts) {
            g.beginPath();
            g.ellipse(x + from, y + at, length / 2, size, -.015, 0, Math.PI * 2);
            g.fill();
          }
        }
        if (knot) for (let ring = 4; ring > 0; ring--) {
          albedo.strokeStyle = "#744b2b34";
          relief.strokeStyle = "#22222228";
          finish.strokeStyle = "#eeeeee20";
          for (const g of contexts) {
            g.beginPath();
            g.ellipse(x + knot[0], y + knot[1], knot[2] * ring * 2.7, knot[2] * ring * .62, -.08, 0, Math.PI * 2);
            g.stroke();
          }
        }
        albedo.fillStyle = "#452f236b"; relief.fillStyle = "#3e3e3e"; finish.fillStyle = "#d4d4d4";
        for (const g of contexts) { g.fillRect(x, y, 1.6, rowHeight); g.fillRect(x, y, plankWidth, 1.6); g.restore(); }
      }
    }
  }
  const pixels = relief.getImageData(0, 0, width, height).data;
  const normal = new Uint8Array(width * height * 4);
  for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) {
    const i = (y * width + x) * 4;
    const dx = (pixels[(y * width + (x + width - 1) % width) * 4] - pixels[(y * width + (x + 1) % width) * 4]) / 255;
    const dy = (pixels[(((y + 1) % height) * width + x) * 4] - pixels[(((y + height - 1) % height) * width + x) * 4]) / 255;
    const len = Math.hypot(dx, dy, 1);
    normal[i] = 128 + dx * 127 / len;
    normal[i + 1] = 128 + dy * 127 / len;
    normal[i + 2] = 128 + 127 / len;
    normal[i + 3] = 255;
  }
  const map = new THREE.CanvasTexture(albedo.canvas); map.encoding = THREE.sRGBEncoding;
  const normalMap = new THREE.DataTexture(normal, width, height, THREE.RGBAFormat);
  normalMap.flipY = true;
  const roughnessMap = new THREE.CanvasTexture(finish.canvas);
  for (const texture of [map, normalMap, roughnessMap]) {
    texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
    texture.repeat.set(roomWidth / 4.2, roomDepth / 1.9);
    texture.magFilter = THREE.LinearFilter; texture.minFilter = THREE.LinearMipmapLinearFilter;
    texture.generateMipmaps = true; texture.anisotropy = 8; texture.needsUpdate = true;
  }
  return { map, normalMap, roughnessMap };
}

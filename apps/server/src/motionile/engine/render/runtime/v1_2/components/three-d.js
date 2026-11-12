(() => {
  "use strict";

  const components = window.Motionile.components;
  const REGION_GAP = 32;
  const ENTRY_SECONDS = 0.9;
  const DEGREE = Math.PI / 180;
  const FIELD_OF_VIEW = 30;
  const FIBONACCI_POINTS = 1800;
  const TEXT_LAYERS = 32;
  const TEXT_PIXELS = 220;
  const ENVIRONMENT_WIDTH = 512;

  const make = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) {
      node.className = className;
    }
    if (text !== undefined) {
      node.textContent = String(text);
    }
    return node;
  };

  const timeOf = (ctx, reference, fallback) => {
    if (reference === undefined || reference === null) {
      return fallback;
    }
    if (typeof reference.seconds === "number") {
      return Math.min(Math.max(reference.seconds, 0), ctx.duration);
    }
    if (typeof reference.word === "number") {
      return ctx.at(reference.word);
    }
    return ctx.at(reference.text, (reference.occurrence ?? 1) - 1);
  };

  const stacked = (ctx) => ctx.stage.width <= ctx.stage.height;

  const regionRect = (ctx, region) => {
    const { x, y, width, height } = ctx.safeArea;
    const halfHeight = (height - REGION_GAP) / 2;
    const halfWidth = (width - REGION_GAP) / 2;
    const top = { x, y, width, height: halfHeight };
    const bottom = { x, y: y + halfHeight + REGION_GAP, width, height: halfHeight };
    if (region === "top") {
      return top;
    }
    if (region === "bottom") {
      return bottom;
    }
    if (region === "left") {
      return stacked(ctx) ? top : { x, y, width: halfWidth, height };
    }
    if (region === "right") {
      return stacked(ctx) ? bottom : { x: x + halfWidth + REGION_GAP, y, width: halfWidth, height };
    }
    return { x, y, width, height };
  };

  const place = (host, ctx, region) => {
    const rect = regionRect(ctx, region);
    host.dataset.moRegion = region ?? "full";
    Object.assign(host.style, {
      inset: "auto",
      left: `${rect.x}px`,
      top: `${rect.y}px`,
      width: `${rect.width}px`,
      height: `${rect.height}px`,
    });
    return rect;
  };

  const minimumFont = () =>
    Number.parseFloat(
      getComputedStyle(document.documentElement).getPropertyValue("--mo-text-small"),
    ) || 28;

  const clamp01 = (value) => Math.min(Math.max(value, 0), 1);

  const easeOut = (value) => 1 - (1 - value) ** 3;

  const entrance = (seconds, at) => easeOut(clamp01((seconds - at) / ENTRY_SECONDS));

  const readToken = (host, name) => getComputedStyle(host).getPropertyValue(name).trim();

  const colorOf = (THREE, host, name) => new THREE.Color(readToken(host, name) || "#ffffff");

  const frameViewport = (three, ctx, rect) => {
    const x = Math.round(rect.x);
    const y = Math.round(ctx.stage.height - rect.y - rect.height);
    const width = Math.round(rect.width);
    const height = Math.round(rect.height);
    three.renderer.setViewport(x, y, width, height);
    three.renderer.setScissor(x, y, width, height);
    three.renderer.setScissorTest(true);
    const { camera } = three;
    if (camera.isPerspectiveCamera) {
      camera.aspect = width / height;
    }
    camera.updateProjectionMatrix();
    return { width, height };
  };

  const fitDistance = (camera, radius) => {
    const vertical = camera.fov * DEGREE;
    const horizontal = 2 * Math.atan(Math.tan(vertical / 2) * camera.aspect);
    return radius / Math.sin(Math.min(vertical, horizontal) / 2);
  };

  const addLights = (THREE, scene, host) => {
    scene.add(new THREE.AmbientLight(0xffffff, 0.9));
    const key = new THREE.DirectionalLight(0xffffff, 2.2);
    key.position.set(3, 4, 5);
    scene.add(key);
    const rim = new THREE.DirectionalLight(colorOf(THREE, host, "--mo-accent"), 1.1);
    rim.position.set(-4, 2, -3);
    scene.add(rim);
  };

  const projectTo = (THREE, camera, point, view) => {
    const projected = new THREE.Vector3().copy(point).project(camera);
    return {
      x: Math.round(((projected.x + 1) / 2) * view.width),
      y: Math.round(((1 - projected.y) / 2) * view.height),
    };
  };

  const roundedShape = (THREE, width, height, radius) => {
    const shape = new THREE.Shape();
    const x = -width / 2;
    const y = -height / 2;
    shape.moveTo(x + radius, y);
    shape.lineTo(x + width - radius, y);
    shape.quadraticCurveTo(x + width, y, x + width, y + radius);
    shape.lineTo(x + width, y + height - radius);
    shape.quadraticCurveTo(x + width, y + height, x + width - radius, y + height);
    shape.lineTo(x + radius, y + height);
    shape.quadraticCurveTo(x, y + height, x, y + height - radius);
    shape.lineTo(x, y + radius);
    shape.quadraticCurveTo(x, y, x + radius, y);
    return shape;
  };

  const normalizedUvs = (THREE, geometry) => {
    geometry.computeBoundingBox();
    const box = geometry.boundingBox;
    const position = geometry.attributes.position;
    const uvs = new Float32Array(position.count * 2);
    for (let index = 0; index < position.count; index += 1) {
      uvs[index * 2] = (position.getX(index) - box.min.x) / (box.max.x - box.min.x || 1);
      uvs[index * 2 + 1] = (position.getY(index) - box.min.y) / (box.max.y - box.min.y || 1);
    }
    geometry.setAttribute("uv", new THREE.BufferAttribute(uvs, 2));
    return geometry;
  };

  const placeholderScreen = (THREE, host, device) => {
    const canvas = document.createElement("canvas");
    canvas.width = device === "laptop" ? 640 : 300;
    canvas.height = device === "laptop" ? 400 : 620;
    const paint = canvas.getContext("2d", { willReadFrequently: true });
    const { width, height } = canvas;
    paint.fillStyle = readToken(host, "--mo-surface");
    paint.fillRect(0, 0, width, height);
    paint.fillStyle = readToken(host, "--mo-accent");
    paint.fillRect(0, 0, width, height * 0.12);
    paint.fillStyle = readToken(host, "--mo-elevated");
    const rows = device === "laptop" ? 4 : 6;
    for (let row = 0; row < rows; row += 1) {
      const top = height * (0.18 + row * (0.78 / rows));
      paint.fillRect(width * 0.08, top, width * 0.84, height * (0.78 / rows) * 0.72);
    }
    paint.fillStyle = readToken(host, "--mo-text-muted");
    for (let row = 0; row < rows; row += 1) {
      const top = height * (0.18 + row * (0.78 / rows));
      paint.fillRect(width * 0.13, top + height * 0.025, width * 0.5, height * 0.018);
    }
    const texture = new THREE.CanvasTexture(canvas);
    texture.colorSpace = THREE.SRGBColorSpace;
    return texture;
  };

  const builtInPhone = (THREE, body, screen) => {
    const group = new THREE.Group();
    const depth = 0.08;
    const shell = new THREE.ExtrudeGeometry(roundedShape(THREE, 0.75, 1.55, 0.12), {
      depth,
      bevelEnabled: true,
      bevelThickness: 0.02,
      bevelSize: 0.02,
      bevelSegments: 3,
      curveSegments: 10,
    });
    shell.translate(0, 0, -depth / 2);
    group.add(new THREE.Mesh(shell, body));
    const glass = normalizedUvs(
      THREE,
      new THREE.ShapeGeometry(roundedShape(THREE, 0.68, 1.46, 0.09), 10),
    );
    const face = new THREE.Mesh(glass, screen);
    face.position.z = depth / 2 + 0.021;
    group.add(face);
    return group;
  };

  const builtInLaptop = (THREE, body, screen, keyboard) => {
    const group = new THREE.Group();
    const base = new THREE.Mesh(new THREE.BoxGeometry(2.2, 0.06, 1.5), body);
    group.add(base);
    const keys = new THREE.Mesh(new THREE.PlaneGeometry(1.9, 0.8), keyboard);
    keys.rotation.x = -Math.PI / 2;
    keys.position.set(0, 0.031, -0.15);
    group.add(keys);
    const hinge = new THREE.Group();
    hinge.position.set(0, 0.03, -0.75);
    hinge.rotation.x = -0.26;
    const lid = new THREE.Mesh(new THREE.BoxGeometry(2.2, 1.42, 0.04), body);
    lid.position.set(0, 0.71, 0);
    hinge.add(lid);
    const face = new THREE.Mesh(new THREE.PlaneGeometry(2.04, 1.28), screen);
    face.position.set(0, 0.72, 0.021);
    hinge.add(face);
    group.add(hinge);
    group.position.y = -0.45;
    return group;
  };

  const centerAndScale = (THREE, object, target, axis) => {
    const box = new THREE.Box3().setFromObject(object);
    const size = box.getSize(new THREE.Vector3());
    const center = box.getCenter(new THREE.Vector3());
    const extent = axis === "x" ? size.x : size.y;
    const scale = extent > 0 ? target / extent : 1;
    object.scale.setScalar(scale);
    object.position.set(-center.x * scale, -center.y * scale, -center.z * scale);
  };

  const shrinkEnvironment = (texture) => {
    const image = texture.image;
    if (!image || !(image.width > ENVIRONMENT_WIDTH)) {
      return;
    }
    const canvas = document.createElement("canvas");
    canvas.width = ENVIRONMENT_WIDTH;
    canvas.height = Math.max(1, Math.round((image.height * ENVIRONMENT_WIDTH) / image.width));
    canvas
      .getContext("2d", { willReadFrequently: true })
      .drawImage(image, 0, 0, canvas.width, canvas.height);
    texture.image = canvas;
    texture.needsUpdate = true;
  };

  const applyScreen = (THREE, object, material) => {
    let found = false;
    object.traverse((node) => {
      const named = /screen/iu.test(node.name ?? "") || /screen/iu.test(node.material?.name ?? "");
      if (node.isMesh && named) {
        node.material = material;
        found = true;
      }
    });
    return found;
  };

  const deviceMotion = (motion, seconds, angle) => {
    if (motion === "orbit") {
      return { yaw: angle + seconds * 25 * DEGREE, pitch: 6 * DEGREE, lift: 0 };
    }
    if (motion === "float") {
      return {
        yaw: angle + Math.sin(seconds * 0.6) * 10 * DEGREE,
        pitch: 5 * DEGREE + Math.sin(seconds * 0.9) * 3 * DEGREE,
        lift: Math.sin(seconds * 1.2) * 0.06,
      };
    }
    return {
      yaw: angle + Math.sin((seconds * 2 * Math.PI) / 8) * 18 * DEGREE,
      pitch: 6 * DEGREE + Math.sin((seconds * 2 * Math.PI) / 11) * 4 * DEGREE,
      lift: 0,
    };
  };

  const deviceMockup3D = (ctx, props, host) => {
    const rect = place(host, ctx, props.region);
    const device = props.device ?? "phone";
    const angle = (props.angle ?? -20) * DEGREE;
    const at = timeOf(ctx, props.at, 0);
    const motion = props.motion ?? "turn";
    let holder = null;
    let model = null;
    let fitted = false;
    let screenMaterial = null;
    let environment = null;
    const three = ctx.three({ fov: FIELD_OF_VIEW, position: [0, 0, 6] }, (timeMs) => {
      const seconds = timeMs / 1000;
      if (environment !== null) {
        shrinkEnvironment(environment);
        environment = null;
      }
      if (model !== null && !fitted) {
        centerAndScale(
          three.THREE,
          model,
          device === "laptop" ? 2.2 : 1.6,
          device === "laptop" ? "x" : "y",
        );
        applyScreen(three.THREE, model, screenMaterial);
        fitted = true;
      }
      const progress = entrance(seconds, at);
      const pose = deviceMotion(motion, seconds, angle);
      holder.visible = progress > 0;
      holder.scale.setScalar(0.85 + 0.15 * progress);
      holder.rotation.set(pose.pitch, pose.yaw, 0);
      holder.position.y = pose.lift - 0.3 * (1 - progress);
    });
    const { THREE, scene, camera } = three;
    frameViewport(three, ctx, rect);
    addLights(THREE, scene, host);
    if (typeof props.environment === "string") {
      environment = three.texture(props.environment);
      scene.environment = environment;
    }
    const screenTexture =
      typeof props.screen === "string"
        ? three.mediaTexture(props.screen)
        : placeholderScreen(THREE, host, device);
    if (typeof props.model === "string") {
      screenTexture.flipY = false;
    }
    screenMaterial = new THREE.MeshBasicMaterial({ map: screenTexture, toneMapped: false });
    holder = new THREE.Group();
    scene.add(holder);
    if (typeof props.model === "string") {
      model = three.gltf(props.model);
      holder.add(model);
    } else {
      const shell = colorOf(THREE, host, "--mo-elevated").lerp(
        colorOf(THREE, host, "--mo-text-muted"),
        0.35,
      );
      const body = new THREE.MeshStandardMaterial({
        color: shell,
        metalness: 0.45,
        roughness: 0.4,
      });
      if (device === "laptop") {
        const keyboard = new THREE.MeshStandardMaterial({
          color: colorOf(THREE, host, "--mo-surface"),
          roughness: 0.8,
        });
        holder.add(builtInLaptop(THREE, body, screenMaterial, keyboard));
      } else {
        holder.add(builtInPhone(THREE, body, screenMaterial));
      }
    }
    const radius = device === "laptop" ? 1.45 : 0.95;
    camera.position.set(0, 0, fitDistance(camera, radius));
    camera.lookAt(0, 0, 0);
    return { element: three.canvas };
  };

  const latLon = (THREE, lat, lon, radius) => {
    const phi = (90 - lat) * DEGREE;
    const theta = (lon + 180) * DEGREE;
    return new THREE.Vector3(
      -radius * Math.sin(phi) * Math.cos(theta),
      radius * Math.cos(phi),
      radius * Math.sin(phi) * Math.sin(theta),
    );
  };

  const fibonacciSphere = (THREE, count, radius) => {
    const positions = new Float32Array(count * 3);
    const golden = Math.PI * (3 - Math.sqrt(5));
    for (let index = 0; index < count; index += 1) {
      const y = 1 - (index / (count - 1)) * 2;
      const ring = Math.sqrt(1 - y * y);
      const theta = golden * index;
      positions[index * 3] = Math.cos(theta) * ring * radius;
      positions[index * 3 + 1] = y * radius;
      positions[index * 3 + 2] = Math.sin(theta) * ring * radius;
    }
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.BufferAttribute(positions, 3));
    return geometry;
  };

  const graticule = (THREE, radius) => {
    const points = [];
    const segments = 72;
    for (let lat = -75; lat <= 75; lat += 15) {
      for (let step = 0; step < segments; step += 1) {
        points.push(latLon(THREE, lat, (step / segments) * 360 - 180, radius));
        points.push(latLon(THREE, lat, ((step + 1) / segments) * 360 - 180, radius));
      }
    }
    for (let lon = -180; lon < 180; lon += 15) {
      for (let step = 0; step < segments / 2; step += 1) {
        points.push(latLon(THREE, -90 + (step / (segments / 2)) * 180, lon, radius));
        points.push(latLon(THREE, -90 + ((step + 1) / (segments / 2)) * 180, lon, radius));
      }
    }
    return new THREE.BufferGeometry().setFromPoints(points);
  };

  const arcCurve = (THREE, from, to) => {
    const start = from.clone().normalize();
    const end = to.clone().normalize();
    const spread = start.angleTo(end);
    const points = [];
    for (let step = 0; step <= 48; step += 1) {
      const fraction = step / 48;
      const point = new THREE.Vector3().copy(start).lerp(end, fraction).normalize();
      const lift = 1.02 + 0.35 * (spread / Math.PI) * Math.sin(Math.PI * fraction);
      points.push(point.multiplyScalar(lift));
    }
    return new THREE.CatmullRomCurve3(points);
  };

  const globeLabel = (host, text) => {
    const label = make("p", "mo-c-globe-label", text);
    host.append(label);
    return label;
  };

  const globe3D = (ctx, props, host) => {
    const rect = place(host, ctx, props.region);
    const at = timeOf(ctx, props.at, 0);
    const markers = props.markers ?? [];
    const turns = props.turns ?? 0.25;
    const style = props.style ?? "dots";
    let globe = null;
    let view = null;
    const markerMeshes = [];
    const arcMeshes = [];
    const labels = [];
    const three = ctx.three({ fov: FIELD_OF_VIEW, position: [0, 0, 6] }, (timeMs, api) => {
      const seconds = timeMs / 1000;
      const progress = entrance(seconds, at);
      globe.visible = progress > 0;
      globe.scale.setScalar(0.88 + 0.12 * progress);
      globe.rotation.y = baseYaw + (turns * 2 * Math.PI * seconds) / Math.max(ctx.duration, 0.1);
      markerMeshes.forEach((mesh, index) => {
        const shown = clamp01((seconds - at - 0.5 - index * 0.15) / 0.4);
        mesh.scale.setScalar(Math.max(0.0001, easeOut(shown)));
      });
      arcMeshes.forEach(({ mesh, total }, index) => {
        const grown = clamp01((seconds - at - 0.9 - index * 0.4) / 1);
        mesh.geometry.setDrawRange(0, Math.floor((easeOut(grown) * total) / 6) * 6);
      });
      globe.updateMatrixWorld(true);
      const facing = new api.THREE.Vector3();
      labels.forEach(({ label, mesh, index }) => {
        const world = mesh.getWorldPosition(new api.THREE.Vector3());
        facing.copy(world).normalize();
        const toward = facing.dot(new api.THREE.Vector3().copy(api.camera.position).normalize());
        const shown =
          clamp01((seconds - at - 0.7 - index * 0.15) / 0.4) * clamp01((toward - 0.15) * 5);
        const spot = projectTo(api.THREE, api.camera, world, view);
        label.style.left = `${spot.x}px`;
        label.style.top = `${spot.y}px`;
        label.style.opacity = shown.toFixed(3);
      });
    });
    const { THREE, scene, camera } = three;
    view = frameViewport(three, ctx, rect);
    addLights(THREE, scene, host);
    globe = new THREE.Group();
    globe.rotation.x = markers.length > 0 ? Math.min(markers[0].lat, 50) * 0.6 * DEGREE : 0.3;
    scene.add(globe);
    const surface = colorOf(THREE, host, "--mo-surface");
    const coreMaterial =
      style === "solid"
        ? new THREE.MeshStandardMaterial({
            color: typeof props.texture === "string" ? 0xffffff : surface,
            map: typeof props.texture === "string" ? three.texture(props.texture) : null,
            roughness: 0.9,
          })
        : new THREE.MeshBasicMaterial({ color: surface });
    globe.add(new THREE.Mesh(new THREE.SphereGeometry(0.99, 64, 48), coreMaterial));
    const muted = colorOf(THREE, host, "--mo-text-muted");
    if (style === "dots") {
      globe.add(
        new THREE.Points(
          fibonacciSphere(THREE, FIBONACCI_POINTS, 1),
          new THREE.PointsMaterial({ color: muted, size: 3, sizeAttenuation: false }),
        ),
      );
    } else {
      globe.add(
        new THREE.LineSegments(
          graticule(THREE, 1.002),
          new THREE.LineBasicMaterial({
            color: muted,
            transparent: true,
            opacity: style === "solid" ? 0.35 : 0.8,
          }),
        ),
      );
    }
    const accent = colorOf(THREE, host, "--mo-accent");
    const markerMaterial = new THREE.MeshBasicMaterial({ color: accent });
    const positions = markers.map((marker) => latLon(THREE, marker.lat, marker.lon, 1.01));
    positions.forEach((position, index) => {
      const mesh = new THREE.Mesh(new THREE.SphereGeometry(0.04, 16, 12), markerMaterial);
      mesh.position.copy(position);
      globe.add(mesh);
      markerMeshes.push(mesh);
      if (typeof markers[index].label === "string" && markers[index].label !== "") {
        labels.push({ label: globeLabel(host, markers[index].label), mesh, index });
      }
    });
    (props.arcs ?? []).forEach((arc) => {
      const from = positions[arc.from];
      const to = positions[arc.to];
      if (from === undefined || to === undefined || arc.from === arc.to) {
        return;
      }
      const geometry = new THREE.TubeGeometry(arcCurve(THREE, from, to), 64, 0.008, 6, false);
      const mesh = new THREE.Mesh(geometry, markerMaterial);
      globe.add(mesh);
      arcMeshes.push({ mesh, total: geometry.index.count });
    });
    const first = positions[0];
    const baseYaw = first === undefined ? 0 : -Math.atan2(first.x, first.z);
    camera.position.set(0, 0, fitDistance(camera, 1.12));
    camera.lookAt(0, 0, 0);
    return { element: three.canvas };
  };

  const textTexture = (THREE, host, text) => {
    const canvas = document.createElement("canvas");
    const paint = canvas.getContext("2d", { willReadFrequently: true });
    const family = readToken(host, "--mo-font-heading") || "sans-serif";
    const font = `700 ${TEXT_PIXELS}px ${family}`;
    paint.font = font;
    const metrics = paint.measureText(text);
    const ascent = Math.ceil(metrics.actualBoundingBoxAscent);
    const descent = Math.ceil(metrics.actualBoundingBoxDescent);
    const pad = Math.ceil(TEXT_PIXELS * 0.08);
    canvas.width = Math.ceil(metrics.width) + pad * 2;
    canvas.height = ascent + descent + pad * 2;
    paint.font = font;
    paint.fillStyle = "#ffffff";
    paint.textBaseline = "alphabetic";
    paint.fillText(text, pad, pad + ascent);
    const texture = new THREE.CanvasTexture(canvas);
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.generateMipmaps = false;
    texture.minFilter = THREE.LinearFilter;
    return { texture, aspect: canvas.width / canvas.height };
  };

  const textMotion = (motion, seconds, duration) => {
    if (motion === "spin") {
      return {
        yaw: (-35 + 70 * clamp01(seconds / Math.max(duration, 0.1))) * DEGREE,
        pitch: 8 * DEGREE,
        lift: 0,
      };
    }
    if (motion === "tilt") {
      return { yaw: -14 * DEGREE, pitch: Math.sin(seconds * 0.9) * 18 * DEGREE, lift: 0 };
    }
    if (motion === "float") {
      return {
        yaw: Math.sin(seconds * 0.7) * 12 * DEGREE,
        pitch: 6 * DEGREE,
        lift: Math.sin(seconds * 1.3) * 0.05,
      };
    }
    return { yaw: Math.sin(seconds * 0.9) * 28 * DEGREE, pitch: 8 * DEGREE, lift: 0 };
  };

  const text3D = (ctx, props, host) => {
    const rect = place(host, ctx, props.region);
    const at = timeOf(ctx, props.at, 0);
    const motion = props.motion ?? "swing";
    let word = null;
    const three = ctx.three({ fov: FIELD_OF_VIEW, position: [0, 0, 6] }, (timeMs) => {
      const seconds = timeMs / 1000;
      const progress = entrance(seconds, at);
      const pose = textMotion(motion, seconds, ctx.duration);
      word.visible = progress > 0;
      word.scale.setScalar(0.8 + 0.2 * progress);
      word.rotation.set(pose.pitch, pose.yaw, 0);
      word.position.y = pose.lift - 0.25 * (1 - progress);
    });
    const { THREE, scene, camera } = three;
    frameViewport(three, ctx, rect);
    const { texture, aspect } = textTexture(THREE, host, props.text);
    const visibleHeight = 2 * 6 * Math.tan((camera.fov * DEGREE) / 2);
    const visibleWidth = visibleHeight * camera.aspect;
    const height = Math.min(visibleHeight * 0.42, (visibleWidth * 0.78) / aspect);
    const width = height * aspect;
    const depth = (props.depth ?? 0.3) * height;
    word = new THREE.Group();
    const plane = new THREE.PlaneGeometry(width, height);
    const front = colorOf(THREE, host, "--mo-text");
    const side = colorOf(THREE, host, "--mo-accent");
    const shade = colorOf(THREE, host, "--mo-bg");
    for (let layer = TEXT_LAYERS; layer >= 0; layer -= 1) {
      const fraction = layer / TEXT_LAYERS;
      const color = layer === 0 ? front : side.clone().lerp(shade, 0.25 + fraction * 0.45);
      const material = new THREE.MeshBasicMaterial({
        map: texture,
        color,
        alphaTest: 0.5,
        side: THREE.DoubleSide,
        depthTest: false,
        depthWrite: false,
      });
      const mesh = new THREE.Mesh(plane, material);
      mesh.position.z = depth / 2 - fraction * depth;
      mesh.renderOrder = TEXT_LAYERS - layer;
      word.add(mesh);
    }
    scene.add(word);
    camera.position.set(0, 0, 6);
    camera.lookAt(0, 0, 0);
    return { element: three.canvas };
  };

  const particleBase = (shape, count, random) => {
    const base = new Float32Array(count * 3);
    const phase = new Float32Array(count);
    const side = Math.ceil(Math.sqrt(count));
    for (let index = 0; index < count; index += 1) {
      let x;
      let y;
      let z;
      if (shape === "cube") {
        x = (random() - 0.5) * 2.4;
        y = (random() - 0.5) * 2.4;
        z = (random() - 0.5) * 2.4;
      } else if (shape === "galaxy") {
        const arm = index % 3;
        const radius = random() ** 0.6 * 1.6;
        const angle = radius * 2.2 + (arm * 2 * Math.PI) / 3 + (random() - 0.5) * 0.5;
        x = Math.cos(angle) * radius;
        z = Math.sin(angle) * radius;
        y = (random() - 0.5) * 0.18 * (1.7 - radius);
      } else if (shape === "wave") {
        x = ((index % side) / (side - 1) - 0.5) * 3.2;
        z = (Math.floor(index / side) / (side - 1) - 0.5) * 3.2;
        y = 0;
      } else {
        const radius = 1.3 * Math.cbrt(random());
        const theta = random() * 2 * Math.PI;
        const cosine = random() * 2 - 1;
        const ring = Math.sqrt(1 - cosine * cosine);
        x = radius * ring * Math.cos(theta);
        y = radius * cosine;
        z = radius * ring * Math.sin(theta);
      }
      base[index * 3] = x;
      base[index * 3 + 1] = y;
      base[index * 3 + 2] = z;
      phase[index] = random() * 2 * Math.PI;
    }
    return { base, phase };
  };

  const roundSprite = (THREE) => {
    const canvas = document.createElement("canvas");
    canvas.width = 64;
    canvas.height = 64;
    const paint = canvas.getContext("2d", { willReadFrequently: true });
    paint.fillStyle = "#ffffff";
    paint.beginPath();
    paint.arc(32, 32, 30, 0, 2 * Math.PI);
    paint.fill();
    return new THREE.CanvasTexture(canvas);
  };

  const moveParticles = (positions, base, phase, props, seconds) => {
    const shape = props.shape ?? "sphere";
    const motion = props.motion ?? "swirl";
    for (let index = 0; index < phase.length; index += 1) {
      const offset = index * 3;
      let x = base[offset];
      let y = base[offset + 1];
      let z = base[offset + 2];
      if (shape === "wave") {
        y = 0.28 * Math.sin(2.2 * x + seconds * 1.6) * Math.cos(1.8 * z + seconds * 1.1);
      }
      if (motion === "swirl") {
        const radius = Math.hypot(x, z);
        const angle = seconds * (0.25 + 0.18 / (radius + 0.3));
        const cosine = Math.cos(angle);
        const sine = Math.sin(angle);
        [x, z] = [x * cosine - z * sine, x * sine + z * cosine];
      } else if (motion === "pulse") {
        const factor = 1 + 0.08 * Math.sin(seconds * 2.2 + phase[index]);
        x *= factor;
        y *= factor;
        z *= factor;
      } else {
        x += 0.05 * Math.sin(seconds * 0.8 + phase[index]);
        y += 0.05 * Math.cos(seconds * 0.7 + phase[index] * 1.3);
        z += 0.05 * Math.sin(seconds * 0.6 + phase[index] * 0.7);
      }
      positions[offset] = x;
      positions[offset + 1] = y;
      positions[offset + 2] = z;
    }
  };

  const particles3D = (ctx, props, host) => {
    const rect = place(host, ctx, props.region);
    const at = timeOf(ctx, props.at, 0);
    const count = props.count ?? 1500;
    const { base, phase } = particleBase(
      props.shape ?? "sphere",
      count,
      ctx.random(props.seed ?? 1),
    );
    let cloud = null;
    let geometry = null;
    let material = null;
    const three = ctx.three({ fov: FIELD_OF_VIEW, position: [0, 0, 6] }, (timeMs) => {
      const seconds = timeMs / 1000;
      const progress = entrance(seconds, at);
      moveParticles(geometry.attributes.position.array, base, phase, props, seconds);
      geometry.attributes.position.needsUpdate = true;
      cloud.visible = progress > 0;
      material.opacity = progress;
      cloud.rotation.set(
        props.shape === "galaxy" || props.shape === "wave" ? 0.6 : 0.35,
        seconds * 0.15,
        0,
      );
    });
    const { THREE, scene, camera } = three;
    frameViewport(three, ctx, rect);
    geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.BufferAttribute(new Float32Array(base), 3));
    const tone = { accent: "--mo-accent", secondary: "--mo-secondary", text: "--mo-text" }[
      props.color ?? "accent"
    ];
    material = new THREE.PointsMaterial({
      color: colorOf(THREE, host, tone),
      size: props.size ?? 4,
      sizeAttenuation: false,
      map: roundSprite(THREE),
      alphaTest: 0.5,
      transparent: true,
    });
    cloud = new THREE.Points(geometry, material);
    scene.add(cloud);
    camera.position.set(0, 0, fitDistance(camera, 1.7));
    camera.lookAt(0, 0, 0);
    return { element: three.canvas };
  };

  const spread = (positions, gap, low, high) => {
    const order = positions
      .map((value, index) => ({ value, index }))
      .sort((a, b) => a.value - b.value);
    for (let index = 1; index < order.length; index += 1) {
      order[index].value = Math.max(order[index].value, order[index - 1].value + gap);
    }
    const overflow = order.length > 0 ? order[order.length - 1].value - high : 0;
    if (overflow > 0) {
      order.forEach((item) => {
        item.value -= overflow;
      });
    }
    const result = new Array(positions.length);
    order.forEach((item) => {
      result[item.index] = Math.max(low, item.value);
    });
    return result;
  };

  const isometricStack = (ctx, props, host) => {
    const rect = place(host, ctx, props.region);
    const at = timeOf(ctx, props.at, 0);
    const layers = props.layers;
    const step = props.stagger ?? 0.5;
    const times = layers.map((layer, index) =>
      timeOf(ctx, layer.at, Math.min(at + index * step, Math.max(0, ctx.duration - 1))),
    );
    const slabHeight = 0.32;
    const pitch = 0.52;
    const slabs = [];
    let stack = null;
    const sceneRect = {
      x: rect.x,
      y: rect.y,
      width: Math.round(rect.width * 0.56),
      height: rect.height,
    };
    const three = ctx.three(
      { orthographic: true, position: [10, 8, 10], lookAt: [0, 0, 0] },
      (timeMs) => {
        const seconds = timeMs / 1000;
        stack.rotation.y = props.spin === false ? 0 : Math.sin(seconds * 0.4) * 12 * DEGREE;
        slabs.forEach(({ mesh, rest }, index) => {
          const progress = easeOut(clamp01((seconds - times[index]) / 0.7));
          mesh.visible = seconds >= times[index];
          mesh.position.y = rest + (1 - progress) * 2.4;
        });
      },
    );
    const { THREE, scene, camera } = three;
    const totalHeight = layers.length * pitch;
    const view = { width: Math.round(sceneRect.width), height: Math.round(sceneRect.height) };
    const extent = Math.max(totalHeight * 0.9 + 1.4, 3.4 / Math.max(0.6, view.width / view.height));
    camera.left = (-extent * view.width) / view.height / 2;
    camera.right = (extent * view.width) / view.height / 2;
    camera.top = extent / 2;
    camera.bottom = -extent / 2;
    camera.near = 0.1;
    camera.far = 100;
    camera.position.set(10, 8, 10);
    camera.lookAt(0, 0, 0);
    frameViewport(three, ctx, sceneRect);
    addLights(THREE, scene, host);
    stack = new THREE.Group();
    stack.position.y = -totalHeight / 2 + pitch / 2;
    scene.add(stack);
    const top = colorOf(THREE, host, "--mo-accent");
    const bottom = colorOf(THREE, host, "--mo-elevated");
    const edge = new THREE.LineBasicMaterial({ color: colorOf(THREE, host, "--mo-bg") });
    const box = new THREE.BoxGeometry(2.2, slabHeight, 2.2);
    const edges = new THREE.EdgesGeometry(box);
    layers.forEach((_, index) => {
      const fraction = layers.length > 1 ? index / (layers.length - 1) : 1;
      const material = new THREE.MeshStandardMaterial({
        color: bottom.clone().lerp(top, 0.25 + 0.75 * fraction),
        roughness: 0.6,
        metalness: 0.1,
      });
      const mesh = new THREE.Mesh(box, material);
      mesh.add(new THREE.LineSegments(edges, edge));
      const rest = index * pitch;
      mesh.position.y = rest;
      stack.add(mesh);
      slabs.push({ mesh, rest });
    });
    stack.updateMatrixWorld(true);
    camera.updateMatrixWorld(true);
    const panel = make("div", "mo-c-stack-labels");
    Object.assign(panel.style, {
      left: `${sceneRect.width}px`,
      width: `${Math.round(rect.width - sceneRect.width)}px`,
    });
    host.append(panel);
    const entries = layers.map((layer) => {
      const entry = make("div", "mo-c-stack-entry");
      entry.append(make("p", "mo-c-stack-label", layer.label));
      if (typeof layer.detail === "string" && layer.detail !== "") {
        entry.append(make("p", "mo-c-stack-detail", layer.detail));
      }
      panel.append(entry);
      return entry;
    });
    const centers = slabs.map(
      ({ mesh }) => projectTo(THREE, camera, mesh.getWorldPosition(new THREE.Vector3()), view).y,
    );
    const height = Math.max(...entries.map((entry) => entry.offsetHeight));
    const placed = spread(
      centers.map((center) => center - height / 2),
      height + minimumFont() * 0.3,
      0,
      rect.height - height,
    );
    entries.forEach((entry, index) => {
      entry.style.top = `${Math.round(placed[index])}px`;
    });
    const timeline = window.gsap.timeline();
    entries.forEach((entry, index) => {
      timeline.from(entry, { opacity: 0, duration: 0.4, ease: "power1.out" }, times[index] + 0.45);
    });
    return { element: panel, timeline };
  };

  Object.assign(components, { deviceMockup3D, globe3D, text3D, particles3D, isometricStack });
})();

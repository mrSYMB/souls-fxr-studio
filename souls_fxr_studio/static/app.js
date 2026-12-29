import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { EffectComposer } from "three/addons/postprocessing/EffectComposer.js";
import { RenderPass } from "three/addons/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/addons/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/addons/postprocessing/OutputPass.js";

const state = {
  catalog: [],
  schema: null,
  bbLayers: [],
  ds3Layers: [],
  rawXml: "",
  ds3Id: 921460,
  selectedIdx: null,
  soloIdx: null,
  mutedIdxs: new Set(),
  layerEdits: {},
  playing: true,
  simTime: 0,
  viewMode: "3d",
  inspect: null,
  fxrJson: null,
  activeTab: "props",
  codeMode: "json",
  graph: { panX: 20, panY: 20, zoom: 1.0, nodes: [], edges: [], selectedId: null, filter: "", dragging: false, lastX: 0, lastY: 0, moved: false },
};

const texLoader = new THREE.TextureLoader();
const texCache = new Map();
function getTexture(texId, gridCols = 1, gridFrames = 1) {
  const key = texId ?? 0;
  if (!texCache.has(key)) {
    const t = texLoader.load(`/api/texture/${key}.png`);
    t.colorSpace = THREE.NoColorSpace;
    texCache.set(key, t);
  }
  const base = texCache.get(key);
  if (gridCols > 1 && gridFrames > 1) {
    const rows = Math.max(1, Math.ceil(gridFrames / gridCols));
    const cloned = base.clone();
    cloned.image = base.image;
    cloned.colorSpace = THREE.NoColorSpace;
    cloned.repeat.set(1 / gridCols, 1 / rows);
    cloned.wrapS = THREE.ClampToEdgeWrapping;
    cloned.wrapT = THREE.ClampToEdgeWrapping;
    cloned.needsUpdate = true;
    return { tex: cloned, base, cols: gridCols, rows, frames: gridFrames };
  }
  return { tex: base, base, cols: 1, rows: 1, frames: 1 };
}

function evalScalarCurve(curve, fallback, age) {
  if (!curve || !curve.length) return fallback;
  if (curve.length === 1) return curve[0].v ?? fallback;
  const maxT = curve[curve.length - 1].t || 1;
  const targetT = age * maxT;
  for (let i = 0; i < curve.length - 1; i++) {
    const a = curve[i], b = curve[i + 1];
    if (targetT <= b.t || i === curve.length - 2) {
      const span = Math.max(1e-5, b.t - a.t);
      const u = Math.max(0, Math.min(1, (targetT - a.t) / span));
      if (a.tan_out !== undefined && b.tan_in !== undefined) {
        const u2 = u * u;
        const u3 = u2 * u;
        return (2 * u3 - 3 * u2 + 1) * a.v
          + (u3 - 2 * u2 + u) * a.tan_out
          + (-2 * u3 + 3 * u2) * b.v
          + (u3 - u2) * b.tan_in;
      }
      return a.v * (1 - u) + b.v * u;
    }
  }
  return curve[0].v ?? fallback;
}

function evalColorCurve(curve, fallback, age) {
  if (!curve || !curve.length) return fallback;
  const maxT = curve[curve.length - 1].t || 1;
  const targetT = age * maxT;
  for (let i = 0; i < curve.length - 1; i++) {
    const a = curve[i], b = curve[i + 1];
    if (targetT <= b.t || i === curve.length - 2) {
      const span = Math.max(1e-5, b.t - a.t);
      const u = Math.max(0, Math.min(1, (targetT - a.t) / span));
      return [0, 1, 2, 3].map((k) => a.rgba[k] * (1 - u) + b.rgba[k] * u);
    }
  }
  return curve[0].rgba || fallback;
}

const _BB_VS = `
  varying vec2 vUv;
  void main() {
    vUv = uv;
    vec4 mvPos = modelViewMatrix * vec4(0.0, 0.0, 0.0, 1.0);
    mvPos.xy += position.xy * vec2(length(modelMatrix[0].xyz), length(modelMatrix[1].xyz));
    gl_Position = projectionMatrix * mvPos;
  }
`;

const _BB_FS = `
  uniform sampler2D uTex1;
  uniform sampler2D uTex2;
  uniform float uHasTex1;
  uniform float uHasTex2;
  uniform float uIsBB;
  uniform vec3 uColor1;
  uniform vec3 uColor3;
  uniform float uAlpha;
  uniform float uRgbMult;
  uniform float uAlphaMult;
  uniform vec3 uBloomColor;
  uniform float uBloomOn;
  uniform float uTexBlendType;
  uniform vec2 uUv1Offset;
  uniform vec2 uUv1Scale;
  uniform vec2 uUv2Offset;
  uniform vec2 uUv2Scale;
  varying vec2 vUv;
  void main() {
    vec2 uv1 = vUv * uUv1Scale + uUv1Offset;
    vec4 t1 = uHasTex1 > 0.5 ? texture2D(uTex1, uv1) : vec4(1.0);
    vec3 c;
    float a = t1.a * uAlpha * uAlphaMult;
    if (uIsBB > 0.5) {
      c = (t1.rgb * t1.rgb) * uColor1;
      if (uHasTex2 > 0.5) {
        vec4 t2 = texture2D(uTex2, fract(vUv * uUv2Scale + uUv2Offset));
        c *= (t2.rgb * t2.rgb);
        a *= t2.a;
      }
      c *= uRgbMult;
    } else {
      vec3 texEff = t1.rgb;
      if (uHasTex2 > 0.5) {
        vec4 t2 = texture2D(uTex2, fract(vUv * uUv2Scale + uUv2Offset));
        if (uTexBlendType < 0.5) {
          texEff = t1.rgb * mix(vec3(1.0), t2.rgb, t2.a);
        } else {
          float l2 = length(t2.rgb);
          vec3 n2 = l2 > 1e-5 ? (t2.rgb / l2) : vec3(0.0);
          texEff = t1.rgb * n2;
        }
      }
      vec3 v0 = uColor1 * uColor3;
      float L = length(v0);
      vec3 u = L > 1e-5 ? (v0 / L) : vec3(0.0);
      vec3 ut = u * texEff;
      c = (ut * ut) * L * uRgbMult;
    }
    if (uBloomOn > 0.5) {
      c *= (vec3(1.0) + uBloomColor * 1.4);
    }
    c = max(c, vec3(0.0));
    gl_FragColor = vec4(c, clamp(a, 0.0, 1.0));
  }
`;

function _getBlendConfig(bm, isDS3) {
  if (bm === 1) return { blending: THREE.NoBlending, transparent: false, depthWrite: true };
  if (bm === 3) return { blending: THREE.MultiplyBlending, transparent: true, depthWrite: false };
  if (bm === 5) {
    return {
      blending: THREE.CustomBlending,
      blendEquation: THREE.ReverseSubtractEquation,
      blendSrc: THREE.SrcAlphaFactor,
      blendDst: THREE.OneFactor,
      transparent: true,
      depthWrite: false,
    };
  }
  if (bm === 4 || bm === 7 || (bm === 0 && !isDS3)) {
    return { blending: THREE.AdditiveBlending, transparent: true, depthWrite: false };
  }
  return { blending: THREE.NormalBlending, transparent: true, depthWrite: false };
}

function _hash01(seed) {
  const x = Math.sin(seed * 12.9898 + 78.233) * 43758.5453;
  return x - Math.floor(x);
}

class FXRViewport {
  constructor(container) {
    this.container = container;
    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color(0x0b0d12);
    this.camera = new THREE.PerspectiveCamera(45, 1, 0.05, 100);
    this.camera.position.set(1.35, 0.95, 1.85);

    this.renderer = new THREE.WebGLRenderer({ antialias: true });
    this.renderer.setPixelRatio(window.devicePixelRatio);
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.15;
    container.appendChild(this.renderer.domElement);

    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.target.set(0, 0.52, 0.25);
    this.controls.enableDamping = true;

    this.composer = null;
    this.bloomPass = null;
    try {
      const rt = new THREE.WebGLRenderTarget(
        Math.max(10, container.clientWidth),
        Math.max(10, container.clientHeight),
        { type: THREE.HalfFloatType }
      );
      this.composer = new EffectComposer(this.renderer, rt);
      this.composer.addPass(new RenderPass(this.scene, this.camera));
      this.bloomPass = new UnrealBloomPass(
        new THREE.Vector2(Math.max(10, container.clientWidth), Math.max(10, container.clientHeight)),
        0.75, 0.55, 0.72
      );
      this.composer.addPass(this.bloomPass);
      this.composer.addPass(new OutputPass());
    } catch {
      this.composer = null;
      this.bloomPass = null;
    }

    const floorGeo = new THREE.PlaneGeometry(8, 8);
    const floorMat = new THREE.MeshStandardMaterial({ color: 0x2b2e36, roughness: 0.85, metalness: 0.05 });
    const floor = new THREE.Mesh(floorGeo, floorMat);
    floor.rotation.x = -Math.PI / 2;
    floor.position.y = -0.005;
    this.scene.add(floor);

    const grid = new THREE.GridHelper(6, 12, 0x334155, 0x1e293b);
    this.scene.add(grid);
    this.scene.add(new THREE.AxesHelper(0.2));
    this.scene.add(new THREE.HemisphereLight(0x3a4052, 0x111318, 0.35));

    this.fxGroup = new THREE.Group();
    this.scene.add(this.fxGroup);
    this.simItems = [];
    this.lightItems = [];
    this.resize();
  }

  resize() {
    const w = Math.max(10, this.container.clientWidth);
    const h = Math.max(10, this.container.clientHeight);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(w, h);
    if (this.composer) this.composer.setSize(w, h);
    if (this.bloomPass) this.bloomPass.resolution.set(w, h);
  }

  setLayers(layers, isDS3, soloIdx, mutedIdxs, selectedIdx) {
    while (this.fxGroup.children.length) {
      this.fxGroup.remove(this.fxGroup.children[0]);
    }
    this.simItems = [];
    this.lightItems = [];

    layers.forEach((lay, i) => {
      if (isDS3) {
        const active = soloIdx !== null ? i === soloIdx : !mutedIdxs.has(i);
        if (!active) return;
      }

      const pos = lay.pos || [0, 0, 0];
      const rot = lay.rot || [0, 0, 0];
      const sx = Array.isArray(lay.scale) ? lay.scale[0] : 1;
      const sy = Array.isArray(lay.scale) ? (lay.scale[1] ?? sx) : sx;
      const bm = lay.bm ?? 4;
      const isAdd = bm === 4;
      const isSub = bm === 3;
      const colArr = lay.color1 || lay.color || [1, 1, 1, 1];
      const col3Arr = lay.color3 || [1, 1, 1, 1];
      const baseAlpha = Math.min(1, Math.max(0.05, isDS3 ? (lay.alpha ?? colArr[3] ?? 1) : (colArr[3] ?? 1)));
      const col = new THREE.Color(
        Math.min(1, colArr[0] || 1),
        Math.min(1, colArr[1] || 1),
        Math.min(1, colArr[2] || 1)
      );

      const bbAid = lay.bb_aid ?? lay.app_aid;
      if (lay.is_sound || bbAid === 75 || lay.render_aid === "75") return;
      const isModel = (isDS3 && lay.render_aid === "605") || (!isDS3 && (bbAid === 108 || bbAid === 61));
      const isDistort = (isDS3 && lay.render_aid === "607") || (!isDS3 && bbAid === 43);
      const isLine = (isDS3 && lay.render_aid === "602") || (!isDS3 && bbAid === 66);
      const isGpu = (isDS3 && (lay.render_aid === "10000" || lay.render_aid === "10003")) || (!isDS3 && (bbAid === 10000 || bbAid === 10003));
      const emitterEuler = new THREE.Euler(
        THREE.MathUtils.degToRad(rot[0] || 0),
        THREE.MathUtils.degToRad(rot[1] || 0),
        THREE.MathUtils.degToRad(rot[2] || 0),
        "YXZ"
      );
      const layerNode = new THREE.Group();
      layerNode.position.set(-(pos[0] || 0), (pos[1] || 0) + 0.35, pos[2] || 0);
      layerNode.rotation.order = "YXZ";
      if (isModel) {
        layerNode.rotation.set(
          THREE.MathUtils.degToRad(-(rot[0] || 0)),
          THREE.MathUtils.degToRad(rot[1] || 0),
          THREE.MathUtils.degToRad(rot[2] || 0)
        );
      }

      if (lay.is_light) {
        const li = lay.light || {};
        const rad = Math.max(0.1, li.radius ?? sx ?? 4.0);
        const off = li.offset_on ? (li.offset_xyz || [0, 0, 0]) : [0, 0, 0];
        const lGroup = new THREE.Group();
        lGroup.position.set(-(off[0] || 0), off[1] || 0, off[2] || 0);

        const ptLight = new THREE.PointLight(
          new THREE.Color((colArr[0] || 1) ** 2, (colArr[1] || 1) ** 2, (colArr[2] || 1) ** 2),
          (colArr[3] ?? 0.03) * 25.5 * 2.0,
          rad,
          li.falloff_mode === 0 ? 2.0 : 1.2
        );
        lGroup.add(ptLight);

        const isSelLight = (isDS3 && selectedIdx === i);
        const bulb = new THREE.Mesh(
          new THREE.SphereGeometry(0.035, 12, 12),
          new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: 0.65, depthWrite: false })
        );
        bulb.visible = isSelLight;
        lGroup.add(bulb);

        const radSphere = new THREE.Mesh(
          new THREE.SphereGeometry(rad, 18, 12),
          new THREE.MeshBasicMaterial({ color: col, wireframe: true, transparent: true, opacity: 0.22 })
        );
        radSphere.visible = isSelLight;
        lGroup.add(radSphere);

        if (li.offset_on && (off[0] || off[1] || off[2])) {
          const lineGeo = new THREE.BufferGeometry().setFromPoints([
            new THREE.Vector3(0, 0, 0),
            new THREE.Vector3(off[0] || 0, -(off[1] || 0), -(off[2] || 0)),
          ]);
          const offsetLine = new THREE.Line(lineGeo, new THREE.LineBasicMaterial({ color: 0xf59e0b }));
          offsetLine.visible = isSelLight;
          lGroup.add(offsetLine);
        }

        layerNode.add(lGroup);
        this.fxGroup.add(layerNode);
        this.lightItems.push({
          ptLight,
          bulb,
          baseCol: colArr,
          colorCurve: lay.color_curve || [],
          flickerOn: !!li.flicker_on,
          flickerMin: li.flicker_min ?? 0.25,
          flickerMax: li.flicker_max ?? 0.5,
          flickerMult: li.flicker_mult ?? 0.875,
        });
        return;
      }

      if (isGpu) {
        const gpuTexId = isDS3 ? (lay.tex1 ?? 807) : (lay.tex1_ds3 ?? lay.tex1 ?? 807);
        const texInfo = getTexture(gpuTexId, 1, 1);
        const quadGeo = new THREE.PlaneGeometry(1, 1);
        const isPureWhite = (colArr[0] ?? 1) > 0.95 && (colArr[1] ?? 1) > 0.95 && (colArr[2] ?? 1) > 0.95;
        const gpuCol = isPureWhite ? new THREE.Color(1.0, 0.72, 0.32) : col.clone();
        const gpuCount = 24;
        const gpuLife = Math.max(1.2, Math.min(3.5, lay.life > 0 ? lay.life : 2.2));
        for (let k = 0; k < gpuCount; k++) {
          const mat = new THREE.ShaderMaterial({
            vertexShader: _BB_VS,
            fragmentShader: _BB_FS,
            blending: THREE.AdditiveBlending,
            transparent: true,
            depthWrite: false,
            uniforms: {
              uTex1: { value: texInfo.tex },
              uTex2: { value: null },
              uHasTex1: { value: 1.0 },
              uHasTex2: { value: 0.0 },
              uIsBB: { value: isDS3 ? 0.0 : 1.0 },
              uColor1: { value: gpuCol.clone() },
              uColor3: { value: new THREE.Color(1, 1, 1) },
              uAlpha: { value: 0.85 },
              uRgbMult: { value: 1.2 },
              uAlphaMult: { value: 1.0 },
              uBloomColor: { value: gpuCol.clone() },
              uBloomOn: { value: 1.0 },
              uTexBlendType: { value: 0.0 },
              uUv1Offset: { value: new THREE.Vector2(0, 0) },
              uUv1Scale: { value: new THREE.Vector2(1, 1) },
              uUv2Offset: { value: new THREE.Vector2(0, 0) },
              uUv2Scale: { value: new THREE.Vector2(1, 1) },
            },
          });
          const mesh = new THREE.Mesh(quadGeo, mat);
          mesh.renderOrder = isDS3 ? (100 + i) : 50;
          layerNode.add(mesh);
          this.simItems.push({
            mesh,
            texInfo,
            isAdd: true,
            isGpuSim: true,
            baseCol: [gpuCol.r, gpuCol.g, gpuCol.b, 1.0],
            colorCurve: [],
            baseCol3: [1, 1, 1, 1],
            color3Curve: [],
            sxCurve: [],
            syCurve: [],
            baseSx: 0.035 + _hash01(i * 19 + k * 7) * 0.025,
            baseSy: 0.035 + _hash01(i * 19 + k * 7) * 0.025,
            baseAlpha: 0.85,
            uv2Offset: [0, 0],
            uv2Scroll: [0, 0],
            emitterAid: null,
            emitterParams: [],
            emitterEuler,
            spreadAngle: 0,
            dirMode: 0,
            emitInside: 1,
            phase: k / gpuCount,
            life: gpuLife,
            speed: 0.35 + _hash01(k * 23 + 3) * 0.25,
            gravity: 0,
            seed: i * 41 + k * 19 + 5,
            isModel: false,
            isShader: true,
          });
        }
        this.fxGroup.add(layerNode);
        return;
      }

      let count;
      if (lay.is_single || lay.max_count === 1) {
        count = 1;
      } else {
        const rawCount = Math.round((lay.rate || 1) * Math.min(lay.life > 0 ? lay.life : 2.0, 5.0));
        const capped = (lay.max_count && lay.max_count > 0) ? Math.min(rawCount, lay.max_count) : rawCount;
        count = Math.min(48, Math.max(1, capped));
      }
      const texId = isDS3 ? lay.tex1 : (lay.tex1_ds3 ?? lay.tex1);
      const tex2Id = isDS3 ? lay.tex2 : (lay.tex2_ds3 ?? lay.tex2);
      const gCols = lay.grid_cols || 1;
      const gFrames = lay.grid_frames || 1;
      const quadGeo = new THREE.PlaneGeometry(1, 1);
      const blendCfg = _getBlendConfig(bm, isDS3);
      const bloomCol = lay.bloom_color || [1, 1, 1, 1];
      const bloomVal = lay.bloom ?? 0.0;
      const isAddLike = (bm === 4 || bm === 7 || bm === 3 || bm === 5 || (bm === 0 && !isDS3)) ? 1 : 0;
      const orderVal = isDS3
        ? (isAddLike ? 100 + i : i)
        : Math.round((-(lay.sort_bias ?? 0)) * 100) + isAddLike;

      for (let p = 0; p < (isModel ? 1 : count); p++) {
        let mesh;
        let texInfo = { tex: null, base: null, cols: 1, rows: 1, frames: 1 };
        let tex2Info = { tex: null, base: null, cols: 1, rows: 1, frames: 1 };
        if (isModel) {
          const geo = new THREE.ConeGeometry(Math.max(0.08, 0.22 * sx), Math.max(0.25, 1.2 * sy), 12, 1, true);
          const mat = new THREE.MeshBasicMaterial({
            color: col, transparent: true, opacity: baseAlpha * 0.45,
            side: THREE.DoubleSide, depthWrite: false,
            blending: blendCfg.blending,
          });
          mesh = new THREE.Mesh(geo, mat);
        } else if (isDistort) {
          const dGeo = new THREE.RingGeometry(0.15 * sx, 0.45 * sx, 20);
          const dMat = new THREE.MeshBasicMaterial({ color: 0x93c5fd, wireframe: true, transparent: true, opacity: 0.35, side: THREE.DoubleSide });
          mesh = new THREE.Mesh(dGeo, dMat);
          mesh.visible = (isDS3 && selectedIdx === i);
        } else {
          if (!isLine) {
            texInfo = getTexture(texId ?? 0, gCols, gFrames);
            tex2Info = tex2Id ? getTexture(tex2Id, 1, 1) : tex2Info;
          }
          const mat = new THREE.ShaderMaterial({
            vertexShader: _BB_VS,
            fragmentShader: _BB_FS,
            ...blendCfg,
            uniforms: {
              uTex1: { value: texInfo.tex },
              uTex2: { value: tex2Info.tex },
              uHasTex1: { value: texInfo.tex ? 1.0 : 0.0 },
              uHasTex2: { value: tex2Info.tex ? 1.0 : 0.0 },
              uIsBB: { value: isDS3 ? 0.0 : 1.0 },
              uColor1: { value: col.clone() },
              uColor3: { value: new THREE.Color(col3Arr[0] ?? 1, col3Arr[1] ?? 1, col3Arr[2] ?? 1) },
              uAlpha: { value: baseAlpha },
              uRgbMult: { value: lay.rgb_mult ?? 1.0 },
              uAlphaMult: { value: lay.alpha_mult ?? 1.0 },
              uBloomColor: { value: new THREE.Color(bloomCol[0] ?? 1, bloomCol[1] ?? 1, bloomCol[2] ?? 1) },
              uBloomOn: { value: bloomVal > 0.0 ? 1.0 : 0.0 },
              uTexBlendType: { value: lay.tex_blend_type ?? 0.0 },
              uUv1Offset: { value: new THREE.Vector2(0, 0) },
              uUv1Scale: { value: new THREE.Vector2(1 / texInfo.cols, 1 / texInfo.rows) },
              uUv2Offset: { value: new THREE.Vector2(lay.uv2_offset?.[0] ?? 0, lay.uv2_offset?.[1] ?? 0) },
              uUv2Scale: { value: new THREE.Vector2(lay.uv2_scale?.[0] ?? 1, lay.uv2_scale?.[1] ?? 1) },
            },
          });
          mesh = new THREE.Mesh(quadGeo, mat);
          mesh.renderOrder = orderVal;
          mesh.scale.set(Math.max(0.05, sx), Math.max(0.05, sy), 1);
        }
        layerNode.add(mesh);
        this.simItems.push({
          mesh,
          texInfo,
          isAdd,
          isLine,
          isGpuSim: false,
          baseCol: colArr,
          colorCurve: lay.color_curve || [],
          baseCol3: col3Arr,
          color3Curve: lay.color3_curve || [],
          sxCurve: lay.scale_x_curve || [{ t: 0, v: sx }],
          syCurve: lay.scale_y_curve || [{ t: 0, v: sy }],
          baseSx: sx,
          baseSy: sy,
          baseAlpha,
          uv2Offset: lay.uv2_offset || [0, 0],
          uv2Scroll: lay.uv2_scroll || [0, 0],
          emitterAid: lay.emitter_aid,
          emitterParams: lay.emitter_params || [],
          emitterEuler,
          spreadAngle: lay.spread_angle || 0,
          dirMode: lay.dir_mode ?? 0,
          emitInside: lay.emit_inside ?? 1,
          phase: (p / Math.max(1, count)),
          life: Math.max(0.2, lay.life > 0 ? lay.life : 2.0),
          speed: lay.speed || 0.0,
          gravity: lay.gravity || 0,
          seed: i * 31 + p * 17 + 1,
          isModel: isModel || isDistort,
          isShader: !isModel && !isDistort,
        });
      }
      this.fxGroup.add(layerNode);
    });
  }

  update(t) {
    for (const li of this.lightItems) {
      const rgba = evalColorCurve(li.colorCurve, li.baseCol, (t % 3.0) / 3.0);
      let fl = 1.0;
      if (li.flickerOn) {
        const period = Math.max(0.1, 0.5 * ((li.flickerMin || 0.25) + (li.flickerMax || 0.5)));
        const tri = 1.0 - Math.abs(((t / period) % 2.0) - 1.0);
        fl = li.flickerMult + (1.0 - li.flickerMult) * tri;
      }
      li.ptLight.color.setRGB((rgba[0] || 1) ** 2, (rgba[1] || 1) ** 2, (rgba[2] || 1) ** 2);
      li.ptLight.intensity = Math.max(0.05, (rgba[3] ?? 0.03) * 25.5 * fl * 2.0);
      li.bulb.material.color.setRGB(rgba[0] || 1, rgba[1] || 1, rgba[2] || 1);
    }
    for (const it of this.simItems) {
      if (it.isModel) continue;
      const age = ((t / it.life) + it.phase) % 1.0;
      const ageSec = age * it.life;
      if (it.isGpuSim) {
        const ang = _hash01(it.seed) * Math.PI * 2;
        const rad = Math.sqrt(_hash01(it.seed + 11)) * 0.35;
        const sway = Math.sin(t * 2.1 + it.seed) * 0.08;
        const px = Math.cos(ang) * rad + sway;
        const pz = Math.sin(ang) * rad + Math.cos(t * 1.7 + it.seed) * 0.08;
        const py = ageSec * it.speed;
        it.mesh.position.set(px, py, pz);
        it.mesh.scale.set(it.baseSx, it.baseSy, 1);
        const fade = Math.sin(age * Math.PI);
        const u = it.mesh.material.uniforms;
        u.uAlpha.value = Math.max(0.0, Math.min(1.0, fade * it.baseAlpha));
        continue;
      }
      const r1 = _hash01(it.seed) - 0.5;
      const r2 = _hash01(it.seed + 13) - 0.5;
      const r3 = _hash01(it.seed + 29) - 0.5;
      let sx0 = 0, sy0 = 0, sz0 = 0;
      const ep = it.emitterParams;
      if (it.emitterAid === 404 || it.emitterAid === 32 || it.emitterAid === 18 || it.emitterAid === 117) {
        sx0 = r1 * (ep[0] ?? 0.2);
        sy0 = r2 * (ep[1] ?? 0.2);
        sz0 = r3 * (ep[2] ?? 0.2);
      } else if (it.emitterAid === 403 || it.emitterAid === 31 || it.emitterAid === 8) {
        const rad = (ep[0] ?? 0.1) * (it.emitInside ? Math.cbrt(_hash01(it.seed + 41)) : 1.0);
        const theta = _hash01(it.seed + 3) * Math.PI * 2;
        const phi = Math.acos(2 * _hash01(it.seed + 7) - 1);
        sx0 = rad * Math.sin(phi) * Math.cos(theta);
        sy0 = rad * Math.cos(phi);
        sz0 = rad * Math.sin(phi) * Math.sin(theta);
      } else if (it.emitterAid === 401 || it.emitterAid === 30 || it.emitterAid === 10) {
        const rad = (ep[0] ?? 0.5) * Math.sqrt(_hash01(it.seed + 41));
        const theta = _hash01(it.seed + 3) * Math.PI * 2;
        sx0 = rad * Math.cos(theta);
        sy0 = rad * Math.sin(theta);
        sz0 = 0;
      }
      const spawnVec = new THREE.Vector3(sx0, sy0, sz0);
      if (it.emitterEuler) spawnVec.applyEuler(it.emitterEuler);

      const spRad = THREE.MathUtils.degToRad(it.spreadAngle || 0) * Math.sqrt(_hash01(it.seed + 59));
      const az = _hash01(it.seed + 67) * Math.PI * 2;
      let vx = Math.sin(spRad) * Math.cos(az);
      let vy = Math.cos(spRad);
      let vz = Math.sin(spRad) * Math.sin(az);
      if (it.dirMode === 2) vy = -vy;
      else if (it.dirMode === 3) { const tmp = vy; vy = vz; vz = tmp; }

      const px = spawnVec.x + vx * it.speed * ageSec;
      const py = spawnVec.y + vy * it.speed * ageSec + 0.5 * (-it.gravity) * ageSec * ageSec;
      const pz = spawnVec.z + vz * it.speed * ageSec;
      it.mesh.position.set(px, py, pz);

      const rawSx = evalScalarCurve(it.sxCurve, it.baseSx, age);
      const rawSy = evalScalarCurve(it.syCurve, it.baseSy, age);
      const sx = it.isLine ? Math.max(0.008, rawSx) : Math.max(0.02, rawSx);
      const sy = it.isLine ? Math.max(0.06, rawSy) : Math.max(0.02, rawSy);
      it.mesh.scale.set(sx, sy, 1);

      const rgba = evalColorCurve(it.colorCurve, it.baseCol, age);
      const rgba3 = evalColorCurve(it.color3Curve, it.baseCol3, age);
      const a = Math.max(0.0, Math.min(1.0, rgba[3] ?? it.baseAlpha));
      if (it.isShader) {
        const u = it.mesh.material.uniforms;
        u.uColor1.value.setRGB(rgba[0] ?? 1, rgba[1] ?? 1, rgba[2] ?? 1);
        u.uColor3.value.setRGB(rgba3[0] ?? 1, rgba3[1] ?? 1, rgba3[2] ?? 1);
        u.uAlpha.value = a;
        u.uUv2Offset.value.set(it.uv2Offset[0] + it.uv2Scroll[0] * t, it.uv2Offset[1] + it.uv2Scroll[1] * t);
        if (it.texInfo.frames > 1) {
          const frame = Math.min(it.texInfo.frames - 1, Math.floor(age * it.texInfo.frames));
          const colIdx = frame % it.texInfo.cols;
          const rowIdx = Math.floor(frame / it.texInfo.cols);
          u.uUv1Offset.value.set(colIdx / it.texInfo.cols, 1 - (rowIdx + 1) / it.texInfo.rows);
        }
      }
    }
    this.controls.update();
    if (this.composer) this.composer.render();
    else this.renderer.render(this.scene, this.camera);
  }
}

const vpBB = new FXRViewport(document.getElementById("vpBB"));
const vpDS3 = new FXRViewport(document.getElementById("vpDS3"));

// Sync camera controls between BB and DS3 viewports
let syncingCam = false;
function syncCameras(src, dst) {
  if (syncingCam) return;
  syncingCam = true;
  dst.camera.position.copy(src.camera.position);
  dst.controls.target.copy(src.controls.target);
  dst.controls.update();
  syncingCam = false;
}
vpBB.controls.addEventListener("change", () => syncCameras(vpBB, vpDS3));
vpDS3.controls.addEventListener("change", () => syncCameras(vpDS3, vpBB));

window.addEventListener("resize", () => { vpBB.resize(); vpDS3.resize(); });

function log(msg) {
  const box = document.getElementById("logBox");
  const ts = new Date().toLocaleTimeString();
  box.textContent = `[${ts}] ${msg}\n` + box.textContent;
}

function rgbToHex(arr) {
  const toHex = (v) => Math.max(0, Math.min(255, Math.round((v || 0) * 255))).toString(16).padStart(2, "0");
  return `#${toHex(arr[0])}${toHex(arr[1])}${toHex(arr[2])}`;
}

function hexToRgb(hex) {
  const h = hex.replace("#", "");
  return [
    parseInt(h.slice(0, 2), 16) / 255,
    parseInt(h.slice(2, 4), 16) / 255,
    parseInt(h.slice(4, 6), 16) / 255,
  ];
}

function renderCatalog(filter = "") {
  const sel = document.getElementById("fxrSelect");
  const q = filter.trim().toLowerCase();
  const filtered = state.catalog.filter(
    (it) => it.filename.toLowerCase().includes(q) || it.description.toLowerCase().includes(q) || String(it.ds3_id).includes(q)
  );
  sel.innerHTML = filtered.map((it) =>
    `<option value="${it.filename}" data-ds3="${it.ds3_id}">${it.filename} → ${it.ds3_id} (${it.description})</option>`
  ).join("");
  if (filtered.length) {
    const opt = sel.selectedOptions[0];
    if (opt) document.getElementById("ds3IdInput").value = opt.dataset.ds3;
  }
}

function renderLayers() {
  document.getElementById("bbLayerCount").textContent = state.bbLayers.length;
  document.getElementById("ds3LayerCount").textContent = state.ds3Layers.length;

  document.getElementById("bbLayers").innerHTML = state.bbLayers.map((l, i) => `
    <div class="layer-row">
      <img class="tex-sm" src="/api/texture/${l.tex1_ds3 ?? l.tex1 ?? 0}.png" />
      <div class="layer-meta">
        <div class="layer-title">L${String(i).padStart(2, "0")} · A${l.bb_aid ?? l.app_aid ?? "?"} · ${l.blend_name}</div>
        <div class="layer-sub">tex:${l.tex1 ?? "-"} flv:${l.flver_id ?? "-"} sc:${(l.scale?.[0] ?? 1).toFixed(2)}</div>
      </div>
    </div>
  `).join("");

  document.getElementById("ds3Layers").innerHTML = state.ds3Layers.map((l, i) => {
    const isSolo = state.soloIdx === i;
    const isMuted = state.mutedIdxs.has(i);
    const isDimmed = (state.soloIdx !== null && !isSolo) || isMuted;
    return `
      <div class="layer-row ${state.selectedIdx === i ? "selected" : ""} ${isDimmed ? "muted-row" : ""}" data-idx="${i}">
        <img class="tex-sm" src="/api/texture/${l.tex1 || 0}.png" />
        <div class="layer-meta">
          <div class="layer-title">L${String(i).padStart(2, "0")} · A${l.render_aid} · ${l.blend_name}</div>
          <div class="layer-sub">tex:${l.tex1 ?? "-"} flv:${l.flver_id ?? "-"} bloom:${(l.bloom ?? 1).toFixed(2)}</div>
        </div>
        <div class="sm-btns">
          <button class="sm-btn ${isSolo ? "solo-on" : ""}" data-solo="${i}">S</button>
          <button class="sm-btn ${isMuted ? "mute-on" : ""}" data-mute="${i}">M</button>
        </div>
      </div>
    `;
  }).join("");

  document.querySelectorAll("#ds3Layers .layer-row").forEach((el) => {
    el.addEventListener("click", (ev) => {
      if (ev.target.dataset.solo !== undefined || ev.target.dataset.mute !== undefined) return;
      selectLayer(Number(el.dataset.idx));
    });
  });
  document.querySelectorAll("[data-solo]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const idx = Number(btn.dataset.solo);
      state.soloIdx = state.soloIdx === idx ? null : idx;
      refreshViewports();
      renderLayers();
      if (document.getElementById("chkAutoPush").checked) applyAndPush(true);
    });
  });
  document.querySelectorAll("[data-mute]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const idx = Number(btn.dataset.mute);
      if (state.mutedIdxs.has(idx)) state.mutedIdxs.delete(idx);
      else state.mutedIdxs.add(idx);
      refreshViewports();
      renderLayers();
      if (document.getElementById("chkAutoPush").checked) applyAndPush(true);
    });
  });
}

function drawCurve(lay) {
  const cv = document.getElementById("curveCanvas");
  const ctx = cv.getContext("2d");
  ctx.clearRect(0, 0, cv.width, cv.height);

  const pts = (lay.color_curve && lay.color_curve.length)
    ? lay.color_curve.map((p) => ({ t: p.t, v: p.rgba?.[3] ?? 1 }))
    : (lay.alpha_curve && lay.alpha_curve.length ? lay.alpha_curve : [{ t: 0, v: lay.alpha ?? 1 }]);

  const maxT = Math.max(0.1, pts[pts.length - 1].t || 1);
  const maxV = Math.max(1, ...pts.map((p) => Math.abs(p.v || 0)));

  ctx.strokeStyle = "#2c313d";
  ctx.lineWidth = 1;
  ctx.beginPath();
  ctx.moveTo(28, 10);
  ctx.lineTo(28, cv.height - 18);
  ctx.lineTo(cv.width - 8, cv.height - 18);
  ctx.stroke();

  ctx.fillStyle = "#8b93a7";
  ctx.font = "10px Consolas, monospace";
  ctx.fillText(maxV.toFixed(1), 2, 16);
  ctx.fillText("0", 16, cv.height - 18);
  ctx.fillText("0s", 28, cv.height - 5);
  ctx.fillText(`${maxT.toFixed(1)}s`, cv.width - 34, cv.height - 5);

  ctx.strokeStyle = "#3b82f6";
  ctx.lineWidth = 2;
  ctx.beginPath();
  pts.forEach((p, idx) => {
    const x = 28 + (p.t / maxT) * (cv.width - 38);
    const y = (cv.height - 18) - ((p.v || 0) / maxV) * (cv.height - 30);
    if (idx === 0) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  ctx.stroke();

  const sPts = lay.scale_x_curve || [];
  if (sPts.length > 1) {
    const sMaxT = Math.max(0.1, sPts[sPts.length - 1].t || 1);
    const sMaxV = Math.max(1, ...sPts.map((p) => Math.abs(p.v || 0)));
    ctx.save();
    ctx.setLineDash([4, 3]);
    ctx.strokeStyle = "#f59e0b";
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    sPts.forEach((p, idx) => {
      const x = 28 + (p.t / sMaxT) * (cv.width - 38);
      const y = (cv.height - 18) - ((p.v || 0) / sMaxV) * (cv.height - 30);
      if (idx === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();
    ctx.restore();
  }
}

function applySchemaTooltips() {
  if (!state.schema?.action_fields) return;
  const byName = new Map();
  for (const row of state.schema.action_fields) {
    if (!byName.has(row.field_name)) byName.set(row.field_name, row);
  }
  document.querySelectorAll("[data-atlas]").forEach((el) => {
    const row = byName.get(el.dataset.atlas);
    if (row) {
      el.title = `${row.bb_action}[${row.bb_arg_idx}] -> ${row.ds3_action} ${row.ds3_section}[${row.ds3_idx}] | ${row.conversion_rule} (${row.proof_level})`;
    }
  });
}

function renderAtlasSpec(lay) {
  const body = document.getElementById("atlasSpecBody");
  if (!body || !state.schema?.action_fields) return;
  const aid = String(lay.render_aid || "");
  const rows = state.schema.action_fields.filter(
    (r) => r.ds3_action.includes(`A${aid}`) || (["603", "604", "605", "606", "608"].includes(aid) && r.bb_action === "FXR2_TAIL")
  );
  if (!rows.length) {
    body.innerHTML = `<div class="muted" style="padding:4px">No Atlas entries for A${aid}</div>`;
    return;
  }
  const f1 = lay.raw_fields?.f1 || [];
  const f2 = lay.raw_fields?.f2 || [];
  const htmlRows = rows.slice(0, 45).map((r) => {
    let liveVal = "";
    const idxNum = Number(r.ds3_idx);
    if (Number.isInteger(idxNum)) {
      if (r.ds3_section === "F1" && idxNum < f1.length) liveVal = f1[idxNum];
      else if (r.ds3_section === "F2" && idxNum < f2.length) liveVal = f2[idxNum];
    }
    const pCls = r.proof_level === "verified-in-game" ? "verified" : (r.proof_level === "shader-proven" ? "shader" : "");
    return `<tr>
      <td title="${r.notes || ""}">${r.field_name}</td>
      <td>${r.ds3_section}[${r.ds3_idx}]</td>
      <td>${liveVal !== "" ? Number(liveVal).toFixed(3).replace(/\.?0+$/, "") : "—"}</td>
      <td><span class="proof-pill ${pCls}">${r.proof_level}</span></td>
    </tr>`;
  }).join("");
  body.innerHTML = `<table class="atlas-table"><thead><tr><th>Field</th><th>DS3</th><th>Value</th><th>Proof</th></tr></thead><tbody>${htmlRows}</tbody></table>`;
}

function selectLayer(idx) {
  state.selectedIdx = idx;
  const lay = state.ds3Layers[idx];
  if (!lay) return;

  document.getElementById("noLayerMsg").classList.add("hidden");
  document.getElementById("layerEditor").classList.remove("hidden");
  document.getElementById("insLayerTitle").textContent = `L${String(idx).padStart(2, "0")} · A${lay.render_aid}`;
  document.getElementById("insTexPreview").src = `/api/texture/${lay.tex1 || 0}.png`;
  document.getElementById("edBlend").value = String(lay.bm ?? 4);
  document.getElementById("edTex1").value = lay.tex1 ?? 0;
  document.getElementById("edTex2").value = lay.tex2 ?? 0;
  document.getElementById("edTexBlendType").value = String(lay.tex_blend_type ?? 0);
  document.getElementById("edColor1").value = rgbToHex(lay.color1 || [1, 1, 1]);
  document.getElementById("edColor3").value = rgbToHex(lay.color3 || [1, 1, 1]);
  document.getElementById("edRgbMult").value = (lay.rgb_mult ?? 1.0).toFixed(2);
  document.getElementById("edAlphaMultP2").value = (lay.alpha_mult ?? 1.0).toFixed(2);
  document.getElementById("edAlphaMult").value = "1.0";
  document.getElementById("edScaleMult").value = "1.0";
  document.getElementById("edBloom").value = (lay.bloom ?? 1).toFixed(2);
  document.getElementById("edPosX").value = lay.pos?.[0] ?? 0;
  document.getElementById("edPosY").value = lay.pos?.[1] ?? 0;
  document.getElementById("edPosZ").value = lay.pos?.[2] ?? 0;
  document.getElementById("edRotX").value = lay.rot?.[0] ?? 0;
  document.getElementById("edRotY").value = lay.rot?.[1] ?? 0;
  document.getElementById("edRotZ").value = lay.rot?.[2] ?? 0;

  const isLight = lay.render_aid === "609" || !!lay.is_light;
  const isMulti = lay.render_aid === "604" || lay.render_aid === "607";
  document.querySelectorAll("#layerEditor .bb-only").forEach((el) => el.classList.toggle("hidden", isLight));
  document.querySelectorAll("#layerEditor .multi-only").forEach((el) => el.classList.toggle("hidden", isLight || !isMulti));
  const lSec = document.getElementById("pointLightSection");
  lSec.classList.toggle("hidden", !isLight);
  if (isLight && lay.light) {
    const li = lay.light;
    document.getElementById("edSpecColor").value = rgbToHex(li.specular || [1, 1, 1]);
    document.getElementById("edLightRadius").value = li.radius ?? 6.0;
    document.getElementById("edLightFalloff").value = String(li.falloff_mode ?? 0);
    document.getElementById("edLightSharpness").value = li.sharpness ?? 1.0;
    document.getElementById("edLightFalloffPow").value = li.falloff_power ?? 1.0;
    document.getElementById("edLightPriority").value = li.priority ?? 100;
    document.getElementById("edLightFlicker").checked = !!li.flicker_on;
    document.getElementById("edLightShadows").checked = !!li.cast_shadows;
    document.getElementById("edLightOffsetOn").checked = !!li.offset_on;
    document.getElementById("edLightMaskBit4").checked = !!li.render_mask_bit4;
    document.getElementById("edLightOffX").value = li.offset_xyz?.[0] ?? 0;
    document.getElementById("edLightOffY").value = li.offset_xyz?.[1] ?? 0;
    document.getElementById("edLightOffZ").value = li.offset_xyz?.[2] ?? 0;
  }

  renderAtlasSpec(lay);
  drawCurve(lay);
  renderLayers();
  refreshViewports();
}

function refreshViewports() {
  vpBB.setLayers(state.bbLayers, false, null, new Set(), null);
  vpDS3.setLayers(state.ds3Layers, true, state.soloIdx, state.mutedIdxs, state.selectedIdx);
}

function _applyLoadedPayload(d) {
  state.ds3Id = d.ds3_id;
  document.getElementById("ds3IdInput").value = String(d.ds3_id);
  state.soloIdx = null;
  state.mutedIdxs.clear();
  state.layerEdits = {};
  state.selectedIdx = null;
  state.bbLayers = d.bb_layers || [];
  state.ds3Layers = d.layers || [];
  state.rawXml = d.raw_xml || "";
  state.inspect = d.inspect || null;
  state.fxrJson = d.fxr_json || null;
  document.getElementById("rawXmlArea").value = state.rawXml;
  document.getElementById("bbTitle").textContent = d.format === "fxr2_translated" ? `${d.filename} (BB FXR2)` : "—";
  document.getElementById("ds3Title").textContent = `f${String(d.ds3_id).padStart(9, "0")}.fxr`;
  renderLayers();
  if (state.ds3Layers.length) selectLayer(0);
  else refreshViewports();
  renderInspectPanels(true);
  vpBB.resize();
  vpDS3.resize();
  log(`Loaded ${d.filename} (${d.format}): BB=${state.bbLayers.length} layers, DS3=${state.ds3Layers.length} layers.`);
}

async function convertCurrent() {
  const filename = document.getElementById("fxrSelect").value;
  const ds3Id = Number(document.getElementById("ds3IdInput").value);
  if (!filename) return;
  const res = await fetch("/api/convert", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ filename, ds3_id: ds3Id }),
  });
  const d = await res.json();
  if (!res.ok) { log(`Error: ${d.detail || res.statusText}`); return; }
  _applyLoadedPayload(d);
}

async function openFxrFile(file) {
  if (!file) return;
  const fd = new FormData();
  fd.append("file", file);
  const res = await fetch("/api/open_fxr", { method: "POST", body: fd });
  const d = await res.json();
  if (!res.ok) { log(`Open error: ${d.detail || res.statusText}`); return; }
  _applyLoadedPayload(d);
}

async function loadDemoFxr() {
  const res = await fetch("/api/new_demo", { method: "POST" });
  const d = await res.json();
  if (!res.ok) return;
  _applyLoadedPayload(d);
}

async function applyAndPush(pushLive = false) {
  if (state.selectedIdx !== null && !document.getElementById("layerEditor").classList.contains("hidden")) {
    const curLay = state.ds3Layers[state.selectedIdx];
    const ed = {
      blend_mode: Number(document.getElementById("edBlend").value),
      tex1: Number(document.getElementById("edTex1").value),
      tex2: Number(document.getElementById("edTex2").value),
      tex_blend_type: Number(document.getElementById("edTexBlendType").value),
      color1: hexToRgb(document.getElementById("edColor1").value),
      color3: hexToRgb(document.getElementById("edColor3").value),
      rgb_mult: Number(document.getElementById("edRgbMult").value),
      alpha_mult_p2: Number(document.getElementById("edAlphaMultP2").value),
      alpha_mult: Number(document.getElementById("edAlphaMult").value),
      scale_mult: Number(document.getElementById("edScaleMult").value),
      bloom: Number(document.getElementById("edBloom").value),
      pos: [
        Number(document.getElementById("edPosX").value),
        Number(document.getElementById("edPosY").value),
        Number(document.getElementById("edPosZ").value),
      ],
      rot: [
        Number(document.getElementById("edRotX").value),
        Number(document.getElementById("edRotY").value),
        Number(document.getElementById("edRotZ").value),
      ],
    };
    if (curLay && (curLay.render_aid === "609" || curLay.is_light)) {
      ed.specular_color = hexToRgb(document.getElementById("edSpecColor").value);
      ed.light_radius = Number(document.getElementById("edLightRadius").value);
      ed.light_falloff = Number(document.getElementById("edLightFalloff").value);
      ed.light_sharpness = Number(document.getElementById("edLightSharpness").value);
      ed.light_falloff_power = Number(document.getElementById("edLightFalloffPow").value);
      ed.light_priority = Number(document.getElementById("edLightPriority").value);
      ed.light_flicker = document.getElementById("edLightFlicker").checked;
      ed.light_shadows = document.getElementById("edLightShadows").checked;
      ed.light_offset_on = document.getElementById("edLightOffsetOn").checked;
      ed.light_mask_bit4 = document.getElementById("edLightMaskBit4").checked;
      ed.light_offset_xyz = [
        Number(document.getElementById("edLightOffX").value),
        Number(document.getElementById("edLightOffY").value),
        Number(document.getElementById("edLightOffZ").value),
      ];
    }
    state.layerEdits[String(state.selectedIdx)] = ed;
  }

  const res = await fetch("/api/apply_and_push", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      ds3_id: state.ds3Id,
      raw_xml: document.getElementById("rawXmlArea").value || state.rawXml,
      solo_idx: state.soloIdx,
      muted_idxs: Array.from(state.mutedIdxs),
      layer_edits: state.layerEdits,
      push_live: pushLive,
    }),
  });
  const data = await res.json();
  if (!res.ok) {
    log(`Error: ${data.detail || res.statusText}`);
    return;
  }
  state.ds3Layers = data.layers || state.ds3Layers;
  renderLayers();
  refreshViewports();
  refreshInspect();
  const wsMsg = data.ws_response ? ` | WS: ${data.ws_response.message}` : "";
  log(`Compiled ${data.compiled_bytes} B for ${data.ds3_id}${wsMsg}`);
  
}

async function pollDs3Status() {
  try {
    const d = await fetch("/api/ds3/status").then((r) => r.json());
    const el = document.getElementById("ds3Status");
    if (d.connected) {
      el.className = "status on";
      el.textContent = `● WS Reloader: v${d.server_info?.version || "?"}`;
    } else {
      el.className = "status off";
      el.textContent = "● WS Reloader: off";
    }
  } catch { /* ignore */ }
}

document.getElementById("fxrSearch").addEventListener("input", (e) => renderCatalog(e.target.value));
document.getElementById("fxrSelect").addEventListener("change", (e) => {
  const opt = e.target.selectedOptions[0];
  if (opt) document.getElementById("ds3IdInput").value = opt.dataset.ds3;
});
document.getElementById("btnConvert").addEventListener("click", convertCurrent);
document.getElementById("btnApply").addEventListener("click", () => applyAndPush(document.getElementById("chkAutoPush").checked));
document.getElementById("btnApplyXml").addEventListener("click", () => applyAndPush(document.getElementById("chkAutoPush").checked));
document.getElementById("btnPushLive").addEventListener("click", () => applyAndPush(true));
document.getElementById("btnClearSolo").addEventListener("click", () => {
  state.soloIdx = null;
  state.mutedIdxs.clear();
  renderLayers();
  refreshViewports();
});

document.getElementById("btnPlayPause").addEventListener("click", (e) => {
  state.playing = !state.playing;
  e.target.textContent = state.playing ? "⏸ Pause" : "▶ Play";
});
document.getElementById("btnStep").addEventListener("click", () => {
  state.playing = false;
  document.getElementById("btnPlayPause").textContent = "▶ Play";
  state.simTime = (state.simTime + 1 / 60) % 5.0;
  document.getElementById("timeSlider").value = state.simTime.toFixed(3);
  document.getElementById("timeLabel").textContent = `${state.simTime.toFixed(2)}s`;
});
document.getElementById("timeSlider").addEventListener("input", (e) => {
  state.playing = false;
  document.getElementById("btnPlayPause").textContent = "▶ Play";
  state.simTime = Number(e.target.value);
  document.getElementById("timeLabel").textContent = `${state.simTime.toFixed(2)}s`;
});
document.getElementById("btnResetCam").addEventListener("click", () => {
  vpBB.camera.position.set(1.35, 0.95, 1.85);
  vpBB.controls.target.set(0, 0.52, 0.25);
  vpBB.controls.update();
  syncCameras(vpBB, vpDS3);
});

document.getElementById("btnOpenFile").addEventListener("click", () => document.getElementById("fileOpenInput").click());
document.getElementById("fileOpenInput").addEventListener("change", (e) => {
  const f = e.target.files?.[0];
  if (f) openFxrFile(f);
  e.target.value = "";
});
document.getElementById("btnNewDemo").addEventListener("click", loadDemoFxr);

let dragDepth = 0;
const dropOverlay = document.getElementById("dropOverlay");
window.addEventListener("dragenter", (e) => { e.preventDefault(); dragDepth++; dropOverlay.classList.remove("hidden"); });
window.addEventListener("dragover", (e) => { e.preventDefault(); });
window.addEventListener("dragleave", () => { dragDepth = Math.max(0, dragDepth - 1); if (!dragDepth) dropOverlay.classList.add("hidden"); });
window.addEventListener("drop", (e) => {
  e.preventDefault();
  dragDepth = 0;
  dropOverlay.classList.add("hidden");
  const f = e.dataTransfer?.files?.[0];
  if (f) openFxrFile(f);
});

function setInspectorTab(tabName) {
  state.activeTab = tabName;
  const map = { dashboard: "tabDashboard", props: "tabProps", graph: "tabGraph", code: "tabCode" };
  document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x.dataset.tab === tabName));
  document.querySelectorAll(".tab-body").forEach((x) => x.classList.remove("active"));
  const body = document.getElementById(map[tabName] || "tabProps");
  if (body) body.classList.add("active");
  if (tabName === "dashboard") renderDashboard();
  else if (tabName === "graph") {
    layoutGraph();
    renderGraphCanvas();
  } else if (tabName === "code") syncCodeAreas();
}

document.querySelectorAll(".tab").forEach((t) => {
  t.addEventListener("click", () => setInspectorTab(t.dataset.tab));
});

function renderInspectPanels(fitGraph = false) {
  renderDashboard();
  layoutGraph(fitGraph);
  if (state.activeTab === "graph") renderGraphCanvas();
  if (state.activeTab === "code") syncCodeAreas();
}

async function refreshInspect() {
  const xml = document.getElementById("rawXmlArea").value || state.rawXml;
  if (!xml) return;
  try {
    const res = await fetch("/api/fxr/inspect", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ raw_xml: xml }),
    });
    if (!res.ok) return;
    const d = await res.json();
    state.inspect = d.inspect || null;
    state.fxrJson = d.fxr_json || null;
    renderInspectPanels(false);
  } catch { /* ignore */ }
}

function renderDashboard() {
  const sumEl = document.getElementById("dashSummary");
  const swEl = document.getElementById("dashSwatches");
  const resEl = document.getElementById("resTableWrap");
  if (!state.inspect) {
    sumEl.textContent = "No FXR3 loaded";
    swEl.innerHTML = "";
    resEl.innerHTML = "";
    return;
  }
  const s = state.inspect.summary || {};
  sumEl.textContent = `ID: ${s.fxr_id} | Ver: v${s.version} | Layers: ${s.render_layer_count} | Nodes: ${s.ea_count} | Actions: ${s.action_count}`;

  swEl.innerHTML = "";
  for (const sw of state.inspect.swatches || []) {
    const dot = document.createElement("button");
    dot.className = "swatch-dot";
    dot.style.background = sw.hex;
    dot.title = `${sw.hex} (L${String(sw.layer_idx).padStart(2, "0")} ${sw.source}) — click to pick for Recolor`;
    dot.addEventListener("click", () => {
      document.getElementById("rcColor").value = sw.hex;
    });
    swEl.appendChild(dot);
  }

  const resources = state.inspect.resources || [];
  if (!resources.length) {
    resEl.innerHTML = '<div class="muted pad">No external resources found</div>';
    return;
  }
  const rows = resources.map((r) => {
    const thumb = r.type === "texture"
      ? `<img class="res-thumb" src="/api/texture/${r.id}.png" onerror="this.style.display='none'" alt="" />`
      : "";
    return `<tr>
      <td>${thumb}<span class="mono">${r.type}</span></td>
      <td class="mono">${r.id}</td>
      <td class="mono muted">${r.uses}×</td>
      <td><input class="res-new-id mono" type="number" data-rtype="${r.type}" data-oldid="${r.id}" value="${r.id}" /></td>
    </tr>`;
  }).join("");
  resEl.innerHTML = `<table class="res-table"><thead><tr><th>Type</th><th>ID</th><th>Uses</th><th>New ID</th></tr></thead><tbody>${rows}</tbody></table>`;
}

async function runGlobalTransform(op, params) {
  const xml = document.getElementById("rawXmlArea").value || state.rawXml;
  if (!xml) {
    log("Convert or load an FXR first");
    return;
  }
  const pushLive = document.getElementById("chkAutoPush").checked;
  const res = await fetch("/api/fxr/transform", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ds3_id: state.ds3Id, raw_xml: xml, op, params, push_live: pushLive }),
  });
  const d = await res.json();
  if (!res.ok) {
    log(`Error ${op}: ${d.detail || res.statusText}`);
    return;
  }
  state.rawXml = d.raw_xml || state.rawXml;
  document.getElementById("rawXmlArea").value = state.rawXml;
  state.ds3Layers = d.layers || state.ds3Layers;
  state.inspect = d.inspect || state.inspect;
  state.fxrJson = d.fxr_json || state.fxrJson;
  state.layerEdits = {};
  renderLayers();
  if (state.selectedIdx !== null && state.selectedIdx < state.ds3Layers.length) selectLayer(state.selectedIdx);
  else refreshViewports();
  renderInspectPanels(false);
  const wsMsg = d.ws_response ? ` | WS: ${d.ws_response.message}` : "";
  log(`Transform [${op}]: updated ${d.changed_count} fields (${d.compiled_bytes} B)${wsMsg}`);
  
}

function setCodeMode(mode) {
  state.codeMode = mode;
  const isJson = mode === "json";
  document.getElementById("btnCodeJson").classList.toggle("primary", isJson);
  document.getElementById("btnCodeXml").classList.toggle("primary", !isJson);
  document.getElementById("codeJsonWrap").classList.toggle("hidden", !isJson);
  document.getElementById("codeXmlWrap").classList.toggle("hidden", isJson);
  syncCodeAreas();
}

function syncCodeAreas() {
  if (state.codeMode === "json" && state.fxrJson) {
    document.getElementById("rawJsonArea").value = JSON.stringify(state.fxrJson, null, 2);
  }
}

async function applyFxrJson() {
  let parsed;
  try {
    parsed = JSON.parse(document.getElementById("rawJsonArea").value);
  } catch (e) {
    log(`JSON syntax error: ${e.message}`);
    return;
  }
  const pushLive = document.getElementById("chkAutoPush").checked;
  const res = await fetch("/api/fxr/from_json", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ds3_id: state.ds3Id, fxr_json: parsed, push_live: pushLive }),
  });
  const d = await res.json();
  if (!res.ok) {
    log(`JSON error: ${d.detail || res.statusText}`);
    return;
  }
  state.rawXml = d.raw_xml || state.rawXml;
  document.getElementById("rawXmlArea").value = state.rawXml;
  state.ds3Layers = d.layers || state.ds3Layers;
  state.inspect = d.inspect || state.inspect;
  state.fxrJson = d.fxr_json || parsed;
  state.layerEdits = {};
  renderLayers();
  refreshViewports();
  renderInspectPanels(false);
  log(`JSON compiled: ${d.compiled_bytes} B`);
  
}

async function exportFxrBinary() {
  const xml = document.getElementById("rawXmlArea").value || state.rawXml;
  if (!xml) return;
  const res = await fetch("/api/fxr/export", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ds3_id: state.ds3Id, raw_xml: xml }),
  });
  if (!res.ok) {
    log("Failed to export .fxr");
    return;
  }
  const blob = await res.blob();
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `f${String(state.ds3Id).padStart(9, "0")}.fxr`;
  a.click();
  URL.revokeObjectURL(url);
  log(`Downloaded f${String(state.ds3Id).padStart(9, "0")}.fxr`);
}

// --- 2D Structure View (Pan/Zoom Canvas Graph) ---

function layoutGraph(fit = false) {
  const g = state.graph;
  g.nodes = [];
  g.edges = [];
  if (!state.inspect || !state.inspect.tree) return;

  const NODE_W = 148;
  const NODE_H = 44;
  const GAP_X = 18;
  const GAP_Y = 74;

  function measure(node) {
    if (!node.children || !node.children.length) {
      node._w = NODE_W;
      return NODE_W;
    }
    const chW = node.children.reduce((acc, c) => acc + measure(c), 0) + GAP_X * (node.children.length - 1);
    node._w = Math.max(NODE_W, chW);
    return node._w;
  }

  function place(node, xCenter, depth, parentObj) {
    const nx = xCenter - NODE_W / 2;
    const ny = depth * GAP_Y;
    const item = { id: node.id, x: nx, y: ny, w: NODE_W, h: NODE_H, data: node };
    g.nodes.push(item);
    if (parentObj) g.edges.push({ from: parentObj, to: item });
    if (node.children && node.children.length) {
      const totalChW = node.children.reduce((acc, c) => acc + c._w, 0) + GAP_X * (node.children.length - 1);
      let curX = xCenter - totalChW / 2;
      for (const c of node.children) {
        place(c, curX + c._w / 2, depth + 1, item);
        curX += c._w + GAP_X;
      }
    }
  }

  const root = structuredClone(state.inspect.tree);
  measure(root);
  place(root, root._w / 2, 0, null);
  if (fit) fitGraphView();
}

function fitGraphView() {
  const canvas = document.getElementById("graphCanvas");
  const g = state.graph;
  if (!canvas || !g.nodes.length) return;
  const rect = canvas.getBoundingClientRect();
  const cw = Math.max(200, rect.width || 350);
  const ch = Math.max(200, rect.height || 340);
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  for (const n of g.nodes) {
    minX = Math.min(minX, n.x);
    minY = Math.min(minY, n.y);
    maxX = Math.max(maxX, n.x + n.w);
    maxY = Math.max(maxY, n.y + n.h);
  }
  const gw = Math.max(1, maxX - minX);
  const gh = Math.max(1, maxY - minY);
  g.zoom = Math.max(0.25, Math.min(1.4, Math.min((cw - 28) / gw, (ch - 28) / gh)));
  g.panX = (cw - gw * g.zoom) / 2 - minX * g.zoom;
  g.panY = 16 - minY * g.zoom;
  document.getElementById("graphZoomLbl").textContent = `${Math.round(g.zoom * 100)}%`;
}

function renderGraphCanvas() {
  const canvas = document.getElementById("graphCanvas");
  if (!canvas) return;
  const rect = canvas.getBoundingClientRect();
  const w = Math.max(200, Math.round(rect.width || 350));
  const h = Math.max(200, Math.round(rect.height || 340));
  if (canvas.width !== w || canvas.height !== h) {
    canvas.width = w;
    canvas.height = h;
  }
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, w, h);

  const g = state.graph;
  const q = (g.filter || "").trim().toLowerCase();
  ctx.save();
  ctx.translate(g.panX, g.panY);
  ctx.scale(g.zoom, g.zoom);

  ctx.strokeStyle = "#334155";
  ctx.lineWidth = 1.5;
  for (const e of g.edges) {
    const x1 = e.from.x + e.from.w / 2;
    const y1 = e.from.y + e.from.h;
    const x2 = e.to.x + e.to.w / 2;
    const y2 = e.to.y;
    const my = (y1 + y2) / 2;
    ctx.beginPath();
    ctx.moveTo(x1, y1);
    ctx.bezierCurveTo(x1, my, x2, my, x2, y2);
    ctx.stroke();
  }

  const palette = {
    root: { bg: "#1e293b", border: "#60a5fa" },
    state_group: { bg: "#2e1065", border: "#a855f7" },
    container: { bg: "#1f232c", border: "#475569" },
    layer: { bg: "#172554", border: "#3b82f6" },
  };

  for (const n of g.nodes) {
    const d = n.data;
    const hit = q && (
      d.label.toLowerCase().includes(q)
      || (d.actions || []).some((a) => `${a.aid} ${a.name}`.toLowerCase().includes(q))
    );
    const pal = palette[d.kind] || palette.container;
    const isSel = g.selectedId === n.id;

    ctx.fillStyle = hit ? "#1e3a8a" : pal.bg;
    ctx.strokeStyle = isSel ? "#f59e0b" : (hit ? "#93c5fd" : pal.border);
    ctx.lineWidth = isSel ? 2.5 : 1.3;
    ctx.beginPath();
    ctx.roundRect(n.x, n.y, n.w, n.h, 6);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = "#e2e6ef";
    ctx.font = "600 11px Segoe UI, sans-serif";
    ctx.fillText(d.label.slice(0, 21), n.x + 8, n.y + 18);

    ctx.fillStyle = "#94a3b8";
    ctx.font = "10px Consolas, monospace";
    const sub = d.layer_idx !== null && d.layer_idx !== undefined
      ? `EB=${d.eb_id} · ${(d.actions || []).length} acts`
      : `EA=${d.effect_id} · ${(d.children || []).length} ch`;
    ctx.fillText(sub, n.x + 8, n.y + 34);
  }
  ctx.restore();
}

function showGraphNodeDetail(nodeData) {
  const box = document.getElementById("graphDetail");
  if (!nodeData) {
    box.innerHTML = '<span class="muted">Click a graph node to inspect its Action slots</span>';
    return;
  }
  const q = (state.graph.filter || "").trim().toLowerCase();
  const pills = (nodeData.actions || []).map((a) => {
    const hit = q && `${a.aid} ${a.name}`.toLowerCase().includes(q);
    return `<span class="act-pill ${hit ? "hit" : ""}">A${a.aid} ${a.name}</span>`;
  }).join("");
  const jumpBtn = nodeData.layer_idx !== null && nodeData.layer_idx !== undefined
    ? `<button id="btnGraphJumpLayer" class="btn mini primary" style="margin-top:6px;">Open L${String(nodeData.layer_idx).padStart(2, "0")} in Inspector</button>`
    : "";
  box.innerHTML = `<div><strong>${nodeData.label}</strong> <span class="mono muted">(${nodeData.id})</span></div><div style="margin-top:5px;">${pills || '<span class="muted">No actions</span>'}</div>${jumpBtn}`;
  const jb = document.getElementById("btnGraphJumpLayer");
  if (jb) {
    jb.addEventListener("click", () => {
      selectLayer(nodeData.layer_idx);
      setInspectorTab("props");
    });
  }
}

function initDashboardAndGraphListeners() {
  document.getElementById("btnExportFxr").addEventListener("click", exportFxrBinary);
  document.getElementById("btnApplyRecolor").addEventListener("click", () => {
    const selOnly = document.getElementById("rcSelOnly").checked && state.selectedIdx !== null;
    runGlobalTransform("recolor", {
      mode: document.getElementById("rcMode").value,
      hex_color: document.getElementById("rcColor").value,
      hue_shift: Number(document.getElementById("rcHue").value),
      sat_mult: Number(document.getElementById("rcSat").value),
      val_mult: Number(document.getElementById("rcVal").value),
      alpha_mult: Number(document.getElementById("rcAlpha").value),
      include_bloom: document.getElementById("rcBloom").checked,
      include_lights: document.getElementById("rcLights").checked,
      layer_idxs: selOnly ? [state.selectedIdx] : null,
    });
  });
  document.querySelectorAll(".sc-preset").forEach((b) => {
    b.addEventListener("click", () => { document.getElementById("scFactor").value = b.dataset.val; });
  });
  document.querySelectorAll(".rt-preset").forEach((b) => {
    b.addEventListener("click", () => { document.getElementById("rtRate").value = b.dataset.val; });
  });
  document.getElementById("btnApplyScale").addEventListener("click", () => {
    const selOnly = document.getElementById("scSelOnly").checked && state.selectedIdx !== null;
    runGlobalTransform("scale", {
      factor: Number(document.getElementById("scFactor").value),
      scale_positions: document.getElementById("scPos").checked,
      scale_emitters: document.getElementById("scEmit").checked,
      scale_speeds: document.getElementById("scSpeed").checked,
      scale_lights: document.getElementById("scLights").checked,
      layer_idxs: selOnly ? [state.selectedIdx] : null,
    });
  });
  document.getElementById("btnApplyRetime").addEventListener("click", () => {
    runGlobalTransform("retime", { rate: Number(document.getElementById("rtRate").value) });
  });
  document.getElementById("btnApplyResources").addEventListener("click", () => {
    const replacements = [];
    document.querySelectorAll(".res-new-id").forEach((inp) => {
      const oldId = Number(inp.dataset.oldid);
      const newId = Number(inp.value);
      if (Number.isFinite(newId) && newId !== oldId) {
        replacements.push({ type: inp.dataset.rtype, old_id: oldId, new_id: newId });
      }
    });
    if (!replacements.length) {
      log("No resource IDs changed");
      return;
    }
    runGlobalTransform("replace_resources", { replacements });
  });
  document.getElementById("btnExportResMap").addEventListener("click", () => {
    const map = {};
    document.querySelectorAll(".res-new-id").forEach((inp) => {
      map[`${inp.dataset.rtype}:${inp.dataset.oldid}`] = Number(inp.value);
    });
    const blob = new Blob([JSON.stringify(map, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `res_map_${state.ds3Id}.json`;
    a.click();
    URL.revokeObjectURL(url);
  });
  document.getElementById("btnImportResMap").addEventListener("click", () => {
    document.getElementById("resMapFile").click();
  });
  document.getElementById("resMapFile").addEventListener("change", async (e) => {
    const f = e.target.files?.[0];
    if (!f) return;
    try {
      const m = JSON.parse(await f.text());
      document.querySelectorAll(".res-new-id").forEach((inp) => {
        const k = `${inp.dataset.rtype}:${inp.dataset.oldid}`;
        if (k in m) inp.value = m[k];
      });
      log(`Imported resource map from ${f.name}`);
    } catch { log("Failed to parse resource map JSON"); }
    e.target.value = "";
  });

  document.getElementById("btnCodeJson").addEventListener("click", () => setCodeMode("json"));
  document.getElementById("btnCodeXml").addEventListener("click", () => setCodeMode("xml"));
  document.getElementById("btnApplyJson").addEventListener("click", applyFxrJson);
  document.getElementById("btnCopyJson").addEventListener("click", async () => {
    const txt = state.codeMode === "json"
      ? document.getElementById("rawJsonArea").value
      : document.getElementById("rawXmlArea").value;
    if (navigator.clipboard && txt) {
      await navigator.clipboard.writeText(txt).catch(() => {});
      log("Copied to clipboard");
    }
  });

  const canvas = document.getElementById("graphCanvas");
  const g = state.graph;
  document.getElementById("graphSearch").addEventListener("input", (e) => {
    g.filter = e.target.value;
    renderGraphCanvas();
    const selNode = g.nodes.find((n) => n.id === g.selectedId);
    if (selNode) showGraphNodeDetail(selNode.data);
  });
  document.getElementById("btnGraphFit").addEventListener("click", () => {
    fitGraphView();
    renderGraphCanvas();
  });
  canvas.addEventListener("mousedown", (e) => {
    g.dragging = true;
    g.moved = false;
    g.lastX = e.clientX;
    g.lastY = e.clientY;
  });
  window.addEventListener("mousemove", (e) => {
    if (!g.dragging) return;
    const dx = e.clientX - g.lastX;
    const dy = e.clientY - g.lastY;
    if (Math.abs(dx) > 2 || Math.abs(dy) > 2) g.moved = true;
    g.panX += dx;
    g.panY += dy;
    g.lastX = e.clientX;
    g.lastY = e.clientY;
    renderGraphCanvas();
  });
  window.addEventListener("mouseup", () => { g.dragging = false; });
  canvas.addEventListener("wheel", (e) => {
    e.preventDefault();
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left;
    const my = e.clientY - rect.top;
    const factor = e.deltaY < 0 ? 1.12 : 0.89;
    const nz = Math.max(0.2, Math.min(2.5, g.zoom * factor));
    g.panX = mx - ((mx - g.panX) / g.zoom) * nz;
    g.panY = my - ((my - g.panY) / g.zoom) * nz;
    g.zoom = nz;
    document.getElementById("graphZoomLbl").textContent = `${Math.round(g.zoom * 100)}%`;
    renderGraphCanvas();
  }, { passive: false });
  canvas.addEventListener("click", (e) => {
    if (g.moved) return;
    const rect = canvas.getBoundingClientRect();
    const gx = (e.clientX - rect.left - g.panX) / g.zoom;
    const gy = (e.clientY - rect.top - g.panY) / g.zoom;
    const hit = g.nodes.find((n) => gx >= n.x && gx <= n.x + n.w && gy >= n.y && gy <= n.y + n.h);
    g.selectedId = hit ? hit.id : null;
    renderGraphCanvas();
    showGraphNodeDetail(hit ? hit.data : null);
  });
  canvas.addEventListener("dblclick", (e) => {
    const rect = canvas.getBoundingClientRect();
    const gx = (e.clientX - rect.left - g.panX) / g.zoom;
    const gy = (e.clientY - rect.top - g.panY) / g.zoom;
    const hit = g.nodes.find((n) => gx >= n.x && gx <= n.x + n.w && gy >= n.y && gy <= n.y + n.h);
    if (hit && hit.data.layer_idx !== null && hit.data.layer_idx !== undefined) {
      selectLayer(hit.data.layer_idx);
      setInspectorTab("props");
    }
  });
}
initDashboardAndGraphListeners();

let lastTs = performance.now();
function animate(now) {
  const dt = (now - lastTs) / 1000;
  lastTs = now;
  if (state.playing) {
    state.simTime = (state.simTime + dt) % 5.0;
    document.getElementById("timeSlider").value = state.simTime.toFixed(3);
    document.getElementById("timeLabel").textContent = `${state.simTime.toFixed(2)}s`;
  }
  vpBB.update(state.simTime);
  vpDS3.update(state.simTime);
  requestAnimationFrame(animate);
}

(async () => {
  const [cat, sch] = await Promise.all([
    fetch("/api/catalog").then((r) => r.json()),
    fetch("/api/schema").then((r) => r.json()).catch(() => ({})),
  ]);
  state.catalog = cat.items || [];
  state.schema = sch || {};
  const badge = document.getElementById("atlasBadge");
  if (badge) {
    badge.textContent = state.schema.schema_version
      ? `Atlas v${state.schema.schema_version}`
      : "Atlas (offline)";
  }
  applySchemaTooltips();
  renderCatalog();
  pollDs3Status();
  setInterval(pollDs3Status, 5000);
  requestAnimationFrame(animate);
  if (state.catalog.length > 0) {
    document.getElementById("fxrSelect").value = state.catalog[0].filename;
    document.getElementById("ds3IdInput").value = String(state.catalog[0].ds3_id);
    await convertCurrent();
  } else {
    await loadDemoFxr();
  }
})();

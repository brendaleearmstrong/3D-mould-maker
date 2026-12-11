import { useEffect, useRef } from 'react';
import * as THREE from 'three';
import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';

interface Props {
  toyUrl?: string;
  topUrl?: string;
  bottomUrl?: string;
  view: 'toy' | 'mould';
  open: number;          // 0 closed .. 1 wide open
  color: string;
}

const loader = new STLLoader();

function load(url: string) {
  return new Promise<THREE.BufferGeometry>((res, rej) => loader.load(url, g => { g.computeVertexNormals(); res(g); }, undefined, rej));
}

/** 3D view of the toy or the two mould halves. The engine works with z up; three.js with y up. */
export default function Viewer({ toyUrl, topUrl, bottomUrl, view, open, color }: Props) {
  const host = useRef<HTMLDivElement>(null);
  const latest = useRef({ view, open });
  latest.current = { view, open };
  const state = useRef<{
    renderer: THREE.WebGLRenderer; scene: THREE.Scene; camera: THREE.PerspectiveCamera; controls: OrbitControls;
    world: THREE.Group; toy?: THREE.Mesh; top?: THREE.Mesh; bottom?: THREE.Mesh; size: number; squash: number;
  }>();

  useEffect(() => {
    const el = host.current!;
    const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    el.appendChild(renderer.domElement);
    const scene = new THREE.Scene();
    scene.background = new THREE.Color('#fdf7ff');
    const camera = new THREE.PerspectiveCamera(35, 1, 1, 5000);
    camera.position.set(140, 110, 170);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    scene.add(new THREE.HemisphereLight('#ffffff', '#c9b8e8', 1.6));
    const sun = new THREE.DirectionalLight('#ffffff', 1.6);
    sun.position.set(80, 160, 120);
    scene.add(sun);
    const world = new THREE.Group();
    world.rotation.x = -Math.PI / 2;
    scene.add(world);
    state.current = { renderer, scene, camera, controls, world, size: 60, squash: 0 };

    const resize = () => {
      const w = el.clientWidth, h = el.clientHeight;
      renderer.setSize(w, h);
      camera.aspect = w / Math.max(h, 1);
      camera.updateProjectionMatrix();
    };
    resize();
    const ro = new ResizeObserver(resize);
    ro.observe(el);
    let raf = 0;
    const tick = () => {
      const s = state.current!;
      // a little squish when the toy is pressed, springing back
      s.squash *= 0.86;
      if (s.toy) s.toy.scale.set(1 + s.squash * 0.25, 1 + s.squash * 0.25, 1 - s.squash * 0.4);
      controls.update();
      renderer.render(scene, camera);
      raf = requestAnimationFrame(tick);
    };
    tick();
    const press = () => { if (state.current) state.current.squash = 1; };
    renderer.domElement.addEventListener('dblclick', press);
    return () => { cancelAnimationFrame(raf); ro.disconnect(); renderer.dispose(); el.innerHTML = ''; };
  }, []);

  useEffect(() => {
    let dead = false;
    const s = state.current!;
    (async () => {
      const [toy, top, bottom] = await Promise.all([toyUrl, topUrl, bottomUrl].map(u => (u ? load(u) : Promise.resolve(null))));
      if (dead) return;
      for (const m of [s.toy, s.top, s.bottom]) if (m) { s.world.remove(m); m.geometry.dispose(); }
      const soft = new THREE.MeshStandardMaterial({ color, roughness: 0.55 });
      const plastic = (c: string) => new THREE.MeshStandardMaterial({ color: c, roughness: 0.4, metalness: 0.05, side: THREE.DoubleSide });
      s.toy = toy ? new THREE.Mesh(toy, soft) : undefined;
      s.top = top ? new THREE.Mesh(top, plastic('#9ad7f5')) : undefined;
      s.bottom = bottom ? new THREE.Mesh(bottom, plastic('#ffc4e1')) : undefined;
      for (const m of [s.toy, s.top, s.bottom]) if (m) s.world.add(m);
      if (toy) {
        toy.computeBoundingBox();
        const b = toy.boundingBox!;
        s.size = Math.max(b.max.x - b.min.x, b.max.y - b.min.y, b.max.z - b.min.z);
        // keep the camera distance in step with the real size, so sizes look different
        const d = Math.max(s.size * 3.6, 120);
        s.camera.position.setLength(d);
      }
      layout();
    })();
    return () => { dead = true; };
  }, [toyUrl, topUrl, bottomUrl, color]);

  const layout = () => {
    const s = state.current;
    if (!s) return;
    const { view, open } = latest.current;
    const gap = open * s.size * 1.1;
    if (s.toy) s.toy.visible = view === 'toy' || open > 0.15;
    if (s.top) { s.top.visible = view === 'mould'; s.top.position.set(0, 0, gap); s.top.rotation.set(0, 0, 0); }
    if (s.bottom) { s.bottom.visible = view === 'mould'; s.bottom.position.set(0, 0, -gap * 0.25); }
    if (s.toy) s.toy.position.set(0, 0, view === 'mould' ? gap * 0.35 : 0);
  };
  useEffect(layout);

  return <div ref={host} className="viewer" data-testid="viewer" title="Drag to turn. Double-click to squish." />;
}

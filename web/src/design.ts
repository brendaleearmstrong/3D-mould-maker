// The design a child is building, in the same format the engine reads.

export type Vec3 = [number, number, number];

export interface Texture { name: string; depth?: number; scale?: number }

export interface Piece {
  shape: string;
  at: Vec3;
  size: Vec3;
  turn: Vec3;
  soft: number;
  mode: 'add' | 'press';
  mirror?: 'x' | null;
  texture?: Texture | null;
  // limbs and drawings carry their own geometry
  points?: Vec3[];
  radii?: number[];
  outline?: [number, number][];
  lines?: [number, number][][];
  puff?: number;
  found?: { outline_points: number; lines: number };
}

export interface Design {
  pieces: Piece[];
  squish: number;
  texture: Texture | null;
}

export const newPiece = (shape = 'ball'): Piece => ({
  shape, at: [0, 0, 0], size: [0.8, 0.8, 0.8], turn: [0, 0, 0], soft: 0.15, mode: 'add', mirror: null, texture: null,
});

export const starter = (): Design => ({ pieces: [newPiece('ball')], squish: 0, texture: null });

/** Strip UI-only fields before saving. */
export function toSpec(d: Design) {
  return {
    squish: d.squish || 0,
    texture: d.texture,
    pieces: d.pieces.map(({ found, ...p }) => { void found; return p; }),
  };
}

// Small seeded generator for "Surprise me" (the engine has its own for the benchmark).
function rng(seed: number) {
  let s = seed >>> 0 || 1;
  return () => { s ^= s << 13; s ^= s >>> 17; s ^= s << 5; return ((s >>> 0) % 1_000_000) / 1_000_000; };
}

const BODY = ['ball', 'egg', 'rounded_box', 'heart', 'star', 'drop', 'dome'];
const EXTRA = ['ball', 'egg', 'capsule', 'cone', 'drop', 'doughnut', 'star', 'heart'];
const TEXTURES = ['fur', 'knit', 'quilt', 'waffle', 'sprinkles', 'scales', 'bumps', 'waves', 'dimples'];

export function surprise(seed = Date.now()): Design {
  const r = rng(seed);
  const pick = <T,>(a: T[]) => a[Math.floor(r() * a.length)];
  const body = newPiece(pick(BODY));
  body.size = [0.7 + r() * 0.2, 0.7 + r() * 0.2, 0.65 + r() * 0.25];
  body.soft = 0.2;
  const pieces: Piece[] = [body];
  // ears or horns on top, mirrored
  const ear = newPiece(pick(EXTRA));
  ear.at = [0.38 + r() * 0.15, 0, 0.55 + r() * 0.15];
  ear.size = [0.22 + r() * 0.12, 0.18, 0.25 + r() * 0.12];
  ear.mirror = 'x';
  ear.soft = 0.12;
  pieces.push(ear);
  // eyes pressed into the front
  const eye = newPiece('ball');
  eye.at = [0.25, -0.62, 0.15];
  eye.size = [0.09, 0.09, 0.09];
  eye.mode = 'press';
  eye.soft = 0.03;
  eye.mirror = 'x';
  pieces.push(eye);
  if (r() < 0.6) {
    const tail = newPiece('limb');
    tail.at = [0, 0.6, -0.1];
    tail.points = [[0, 0, 0], [0, 0.3, 0.15], [0, 0.45, 0.4]];
    tail.radii = [0.13, 0.1, 0.08];
    tail.soft = 0.1;
    pieces.push(tail);
  }
  return { pieces, squish: r() < 0.3 ? 0.3 : 0, texture: r() < 0.5 ? { name: pick(TEXTURES) } : null };
}

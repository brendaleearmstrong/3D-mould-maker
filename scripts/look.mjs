// npm run look -- path/to/file.stl : size, triangles, volume and whether it is watertight.
import { spawnSync } from 'node:child_process';

const file = process.argv[2];
if (!file) { console.error('usage: npm run look -- file.stl'); process.exit(1); }
const r = spawnSync('python3', ['-c', `
import sys, trimesh
m = trimesh.load_mesh(sys.argv[1], file_type="stl")
e = m.extents
print(f"size        {e[0]:.1f} x {e[1]:.1f} x {e[2]:.1f} mm")
print(f"triangles   {len(m.faces)}")
print(f"volume      {m.volume/1000:.2f} ml")
print(f"watertight  {'yes' if m.is_watertight else 'NO'}")
print(f"holes/genus {m.euler_number} (Euler number; 2 = no through-holes)")`, file], { encoding: 'utf8' });
process.stdout.write(r.stdout || r.stderr);
process.exit(r.status || 0);

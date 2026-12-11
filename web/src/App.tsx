import { useEffect, useMemo, useRef, useState } from 'react';
import { api, Catalog, MouldJob, Printer } from './api';
import { Design, newPiece, Piece, starter, surprise, toSpec, Vec3 } from './design';
import Viewer from './Viewer';

const COLORS = ['#ff9ecf', '#a0e7a0', '#ffd479', '#9ad7f5', '#c8a2ff', '#ffb38a'];

function Slider({ label, value, min, max, step = 0.01, onChange, unit = '' }: {
  label: string; value: number; min: number; max: number; step?: number; unit?: string; onChange: (v: number) => void;
}) {
  return (
    <label className="slider">
      <span>{label}</span>
      <input type="range" min={min} max={max} step={step} value={value} aria-label={label}
        onChange={e => onChange(Number(e.target.value))} />
      <output>{step >= 1 ? Math.round(value) : value.toFixed(2)}{unit}</output>
    </label>
  );
}

function TexturePicker({ value, onChange, catalog, label }: {
  value: string; onChange: (v: string) => void; catalog: Catalog | null; label: string;
}) {
  return (
    <label className="row">
      <span>{label}</span>
      <select value={value} aria-label={label} onChange={e => onChange(e.target.value)}>
        <option value="">Smooth</option>
        {catalog && Object.entries(catalog.textures).map(([group, list]) => (
          <optgroup key={group} label={group}>
            {list.map(t => <option key={t} value={t}>{t}</option>)}
          </optgroup>
        ))}
      </select>
    </label>
  );
}

function PieceCard({ piece, index, catalog, onChange, onRemove, canRemove }: {
  piece: Piece; index: number; catalog: Catalog | null; canRemove: boolean;
  onChange: (p: Piece) => void; onRemove: () => void;
}) {
  const set = (k: keyof Piece, v: any) => onChange({ ...piece, [k]: v });
  const setV = (k: 'at' | 'size' | 'turn', i: number, v: number) => {
    const a = [...piece[k]] as Vec3; a[i] = v; set(k, a);
  };
  const special = piece.shape === 'limb' || piece.shape === 'drawing';
  return (
    <div className={`piece ${piece.mode === 'press' ? 'pressed' : ''}`} data-testid="piece">
      <div className="piece-head">
        <strong>{index + 1}.</strong>
        {special ? <span className="tag">{piece.shape === 'drawing' ? 'Your drawing' : 'Bendy limb'}</span> : (
          <select value={piece.shape} aria-label="Shape" onChange={e => set('shape', e.target.value)}>
            {catalog?.shapes.map(s => <option key={s.id} value={s.id}>{s.label}</option>)}
          </select>
        )}
        <label className="chip"><input type="checkbox" checked={piece.mode === 'press'}
          onChange={e => set('mode', e.target.checked ? 'press' : 'add')} /> Press in</label>
        <label className="chip"><input type="checkbox" checked={piece.mirror === 'x'}
          onChange={e => set('mirror', e.target.checked ? 'x' : null)} /> Mirror</label>
        {canRemove && <button className="ghost" onClick={onRemove} aria-label={`Remove piece ${index + 1}`}>✕</button>}
      </div>
      {piece.shape === 'drawing' && piece.found &&
        <p className="hint">Found the outline and {piece.found.lines} line{piece.found.lines === 1 ? '' : 's'} inside it.</p>}
      <details open={index === 0}>
        <summary>Stretch and squash</summary>
        {['Wide', 'Deep', 'Tall'].map((l, i) => (
          <Slider key={l} label={l} value={piece.size[i]} min={0.1} max={1.4} onChange={v => setV('size', i, v)} />
        ))}
      </details>
      <details>
        <summary>Move and turn</summary>
        {['Left–right', 'Back–front', 'Up–down'].map((l, i) => (
          <Slider key={l} label={l} value={piece.at[i]} min={-1.2} max={1.2} onChange={v => setV('at', i, v)} />
        ))}
        <Slider label="Turn" value={piece.turn[2]} min={-180} max={180} step={1} unit="°" onChange={v => setV('turn', 2, v)} />
        <Slider label="Tip" value={piece.turn[0]} min={-90} max={90} step={1} unit="°" onChange={v => setV('turn', 0, v)} />
      </details>
      <Slider label="Melty join" value={piece.soft} min={0} max={0.4} onChange={v => set('soft', v)} />
      {piece.mode === 'add' && (
        <TexturePicker label="Texture" catalog={catalog} value={piece.texture?.name || ''}
          onChange={v => set('texture', v ? { name: v } : null)} />
      )}
    </div>
  );
}

export default function App() {
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [printers, setPrinters] = useState<Printer[]>([]);
  const [printerId, setPrinterId] = useState('');
  const [sizeMm, setSizeMm] = useState(60);
  const [design, setDesign] = useState<Design>(starter);
  const [source, setSource] = useState<'built' | 'drawing' | 'surprise'>('built');
  const [name, setName] = useState('My squishie');
  const [job, setJob] = useState<MouldJob | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [view, setView] = useState<'toy' | 'mould'>('toy');
  const [open, setOpen] = useState(0.4);
  const [color, setColor] = useState(COLORS[0]);
  const ids = useRef<{ maker?: string; design?: string }>({});
  const runId = useRef(0);
  const fileInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    api.catalog().then(setCatalog).catch(e => setError(e.message));
    api.printers().then(p => { setPrinters(p); setPrinterId(p.find(x => x.name.includes('A1 mini'))?.id || p[0]?.id || ''); })
      .catch(e => setError(e.message));
  }, []);

  const printer = printers.find(p => p.id === printerId);
  const spec = useMemo(() => toSpec(design), [design]);

  // Remake the mould after every change (after a short pause, so sliders stay smooth).
  useEffect(() => {
    if (!printerId) return;
    const my = ++runId.current;
    const t = setTimeout(async () => {
      setBusy(true);
      try {
        if (!ids.current.maker) {
          const saved = localStorage.getItem('squishie-maker');
          ids.current.maker = saved || (await api.maker('Maker')).id;
          localStorage.setItem('squishie-maker', ids.current.maker);
        }
        let revisionId: string;
        try {
          if (!ids.current.design) throw new Error('new');
          revisionId = (await api.revise(ids.current.design, spec)).revision.id;
        } catch {
          const made = await api.newDesign(ids.current.maker!, name, source, spec).catch(async e => {
            // the saved maker may have been deleted; start again with a new one
            if (!/does not exist/.test(e.message)) throw e;
            ids.current.maker = (await api.maker('Maker')).id;
            localStorage.setItem('squishie-maker', ids.current.maker);
            return api.newDesign(ids.current.maker, name, source, spec);
          });
          ids.current.design = made.design.id;
          revisionId = made.revision.id;
        }
        const j = await api.mould(revisionId, printerId, sizeMm);
        if (my !== runId.current) return;
        setJob(j);
        setError(j.status === 'failed' ? (j.error || 'The mould could not be made.') : '');
      } catch (e: any) {
        if (my === runId.current) setError(e.message);
      } finally {
        if (my === runId.current) setBusy(false);
      }
    }, 450);
    return () => clearTimeout(t);
  }, [spec, printerId, sizeMm]); // eslint-disable-line react-hooks/exhaustive-deps

  const update = (fn: (d: Design) => Design) => setDesign(d => fn(d));
  const startFresh = (d: Design, src: typeof source, n: string) => {
    ids.current.design = undefined;
    setSource(src); setName(n); setDesign(d); setView('toy');
  };

  const onDrawing = async (f?: File) => {
    if (!f) return;
    setBusy(true); setError('');
    try {
      const { piece } = await api.drawing(f);
      startFresh({ pieces: [{ ...newPiece('drawing'), size: [1, 1, 1], ...piece }], squish: 0, texture: null }, 'drawing', 'My drawing');
    } catch (e: any) { setError(e.message); setBusy(false); }
    if (fileInput.current) fileInput.current.value = '';
  };

  const part = (p: string) => job?.parts.find(x => x.part === p);
  const facts = job?.facts;
  const allChecks = job?.checks ? Object.values(job.checks).every(c => c.ok) : false;

  return (
    <div className="lab">
      <header>
        <h1>Squishie Lab</h1>
        <div className="start">
          <button onClick={() => startFresh(surprise(), 'surprise', 'Surprise squishie')}>🎲 Surprise me</button>
          <button onClick={() => fileInput.current?.click()}>🖍️ Upload a drawing</button>
          <input ref={fileInput} type="file" accept="image/*" hidden data-testid="drawing-input"
            onChange={e => onDrawing(e.target.files?.[0])} />
          <button className="ghost" onClick={() => startFresh(starter(), 'built', 'My squishie')}>Start again</button>
        </div>
      </header>

      <aside className="panel">
        <h2>Build</h2>
        {design.pieces.map((p, i) => (
          <PieceCard key={i} piece={p} index={i} catalog={catalog} canRemove={design.pieces.length > 1}
            onChange={np => update(d => ({ ...d, pieces: d.pieces.map((x, j) => (j === i ? np : x)) }))}
            onRemove={() => update(d => ({ ...d, pieces: d.pieces.filter((_, j) => j !== i) }))} />
        ))}
        <div className="add">
          <button onClick={() => update(d => ({ ...d, pieces: [...d.pieces, { ...newPiece('ball'), at: [0.45, 0, 0.5], size: [0.35, 0.35, 0.35] }] }))}>
            + Add a shape</button>
          <button onClick={() => update(d => ({ ...d, pieces: [...d.pieces, {
            ...newPiece('limb'), at: [0.5, 0, 0], size: [1, 1, 1],
            points: [[0, 0, 0], [0.35, 0, -0.15], [0.55, 0, -0.4]], radii: [0.14, 0.11, 0.09] }] }))}>
            + Add a limb</button>
        </div>
        <h2>Whole squishie</h2>
        <Slider label="Squish" value={design.squish} min={0} max={0.7} onChange={v => update(d => ({ ...d, squish: v }))} />
        <TexturePicker label="Texture all over" catalog={catalog} value={design.texture?.name || ''}
          onChange={v => update(d => ({ ...d, texture: v ? { name: v } : null }))} />
        <div className="colors" aria-label="Colour">
          {COLORS.map(c => <button key={c} className={c === color ? 'on' : ''} style={{ background: c }}
            aria-label={`Colour ${c}`} onClick={() => setColor(c)} />)}
        </div>
      </aside>

      <main>
        <div className="stage">
          <Viewer toyUrl={part('toy')?.url} topUrl={part('top')?.url} bottomUrl={part('bottom')?.url}
            view={view} open={open} color={color} />
          {busy && <div className="busy" data-testid="busy">Making your mould…</div>}
          {facts && (
            <div className="measure" data-testid="measure">
              {facts.toy_mm.map((v: number) => Math.round(v)).join(' × ')} mm toy · mould {facts.halves_mm.top[0].toFixed(0)} × {facts.halves_mm.top[1].toFixed(0)} mm
            </div>
          )}
        </div>
        <div className="viewbar">
          <div className="toggle">
            <button className={view === 'toy' ? 'on' : ''} onClick={() => setView('toy')}>Squishie</button>
            <button className={view === 'mould' ? 'on' : ''} onClick={() => setView('mould')}>Mould</button>
          </div>
          {view === 'mould' && <Slider label="Open the mould" value={open} min={0} max={1} onChange={setOpen} />}
        </div>
        {error && <p className="error" role="alert">{error}</p>}
      </main>

      <aside className="panel right">
        <h2>Mould</h2>
        <label className="row"><span>Printer</span>
          <select value={printerId} onChange={e => setPrinterId(e.target.value)} aria-label="Printer">
            {['filament', 'resin'].map(k => (
              <optgroup key={k} label={k === 'filament' ? 'Filament printers' : 'Resin printers'}>
                {printers.filter(p => p.kind === k).map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
              </optgroup>
            ))}
          </select>
        </label>
        {printer && <p className="hint">Build space {printer.x} × {printer.y} × {printer.z} mm{printer.from_memory ? ' — check this against your printer’s manual' : ''}.</p>}
        <Slider label="Squishie size" value={sizeMm} min={20} max={200} step={1} unit=" mm" onChange={setSizeMm} />
        {job?.status === 'done' && facts && (
          <div className="facts" data-testid="facts">
            <p className={allChecks ? 'ok' : 'error'}>{allChecks ? '✓ Watertight, both halves checked' : 'Some checks failed'}</p>
            <ul>
              <li>Fill with about <b>{facts.fill_ml} ml</b> of squishy mix</li>
              <li>Made in {job.made_in_ms} ms</li>
              <li>{facts.vents} air vent{facts.vents === 1 ? '' : 's'}, a pour funnel, and pins that fit one way</li>
              {facts.fill_added_pct > 1 && <li>We filled in {Math.round(facts.fill_added_pct)}% so it can come out of a two-part mould</li>}
            </ul>
            {job.warnings?.map(w => <p key={w} className="warn">⚠ {w}</p>)}
            <div className="downloads">
              <a href={part('top')?.url} download data-testid="dl-top">Top half (STL)</a>
              <a href={part('bottom')?.url} download data-testid="dl-bottom">Bottom half (STL)</a>
              <a href={part('toy')?.url} download>Squishie (STL)</a>
            </div>
          </div>
        )}
        <p className="hint small">Print a small one first. Nothing made here has been tested on a real printer yet.</p>
      </aside>
    </div>
  );
}

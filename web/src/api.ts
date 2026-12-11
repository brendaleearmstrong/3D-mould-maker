export interface Printer { id: string; name: string; kind: string; x: number; y: number; z: number; from_memory: boolean }
export interface Catalog { shapes: { id: string; label: string }[]; textures: Record<string, string[]> }
export interface Part { part: 'top' | 'bottom' | 'toy'; url: string; triangles: number; volume_mm3: number; watertight: boolean; read_back_ok: boolean }
export interface MouldJob {
  id: string; status: string; size_mm: number; error: string | null; made_in_ms: number | null;
  facts: Record<string, any> | null; checks: Record<string, { ok: boolean }> | null;
  warnings: string[] | null; parts: Part[];
}

async function call<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, init);
  const body = r.status === 204 ? null : await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body?.error || `Request failed (${r.status})`);
  return body as T;
}
const post = <T,>(url: string, data: unknown) =>
  call<T>(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data) });

export const api = {
  catalog: () => call<Catalog>('/api/catalog'),
  printers: () => call<Printer[]>('/api/printers'),
  maker: (nickname: string) => post<{ id: string; nickname: string }>('/api/makers', { nickname }),
  newDesign: (makerId: string, name: string, source: string, spec: unknown) =>
    post<{ design: { id: string }; revision: { id: string; revision: number } }>('/api/designs', { makerId, name, source, spec }),
  revise: (designId: string, spec: unknown) =>
    post<{ revision: { id: string; revision: number } }>(`/api/designs/${designId}/revisions`, { spec }),
  mould: (revisionId: string, printerId: string, sizeMm: number) =>
    post<MouldJob>('/api/moulds', { revisionId, printerId, sizeMm }),
  drawing: (file: File) => {
    const fd = new FormData();
    fd.append('photo', file);
    return call<{ piece: any }>('/api/drawings', { method: 'POST', body: fd });
  },
};

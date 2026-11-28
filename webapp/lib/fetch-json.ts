export class HttpError extends Error {
    constructor(public status: number, message: string) {
        super(message);
        this.name = 'HttpError';
    }
}
export async function jfetch<T = unknown>(url: string, init?: RequestInit): Promise<T> {
    const r = await fetch(url, init);
    if (!r.ok) {
        let msg = `HTTP ${r.status}`;
        try {
            const j = await r.json();
            msg = (j?.erro || j?.error || j?.motivo || msg) as string;
        }
        catch { }
        throw new HttpError(r.status, msg);
    }
    return r.json() as Promise<T>;
}
export const msgErro = (e: unknown, fallback = 'não foi possível carregar'): string => e instanceof Error ? e.message : fallback;

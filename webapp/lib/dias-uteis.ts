const FERIADOS_NACIONAIS: Record<number, string[]> = {
    2026: ['2026-01-01', '2026-02-16', '2026-02-17', '2026-02-18', '2026-04-03', '2026-04-21',
        '2026-05-01', '2026-06-04', '2026-09-07', '2026-10-12', '2026-11-02', '2026-11-15',
        '2026-11-20', '2026-12-25'],
    2027: ['2027-01-01', '2027-02-08', '2027-02-09', '2027-02-10', '2027-03-26', '2027-04-21',
        '2027-05-01', '2027-05-27', '2027-09-07', '2027-10-12', '2027-11-02', '2027-11-15',
        '2027-11-20', '2027-12-25'],
};
const FERIADOS_ESTADUAIS: Record<string, string[]> = {
    RS: ['2026-09-20', '2027-09-20'],
    SP: ['2026-07-09', '2027-07-09'],
    RJ: ['2026-04-23', '2027-04-23'],
    BA: ['2026-07-02', '2027-07-02'],
    MG: [], PR: [], SC: [],
};
function iso(d: Date): string {
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}
export function feriadosDaUf(uf?: string | null): string[] {
    if (!uf)
        return [];
    return FERIADOS_ESTADUAIS[String(uf).trim().toUpperCase()] ?? [];
}
export function ehDiaUtil(d: Date, feriadosExtras: string[] = []): boolean {
    const wd = d.getDay();
    if (wd === 0 || wd === 6)
        return false;
    const s = iso(d);
    if ((FERIADOS_NACIONAIS[d.getFullYear()] ?? []).includes(s))
        return false;
    return !feriadosExtras.includes(s);
}
export function addBusinessDays(base: Date, n: number, feriadosExtras: string[] = []): Date {
    if (n < 0)
        throw new Error('n deve ser >= 0');
    const d = new Date(base.getTime());
    while (!ehDiaUtil(d, feriadosExtras))
        d.setDate(d.getDate() + 1);
    let restante = n;
    while (restante > 0) {
        d.setDate(d.getDate() + 1);
        if (ehDiaUtil(d, feriadosExtras))
            restante--;
    }
    return d;
}
export function subtractBusinessDays(base: Date, n: number, feriadosExtras: string[] = []): Date {
    if (n < 0)
        throw new Error('n deve ser >= 0');
    const d = new Date(base.getTime());
    while (!ehDiaUtil(d, feriadosExtras))
        d.setDate(d.getDate() - 1);
    let restante = n;
    while (restante > 0) {
        d.setDate(d.getDate() - 1);
        if (ehDiaUtil(d, feriadosExtras))
            restante--;
    }
    return d;
}
export function prazoRecursalFim(desde: Date, uf?: string | null, dias = 3): Date {
    const d = addBusinessDays(desde, dias, feriadosDaUf(uf));
    d.setHours(23, 59, 0, 0);
    return d;
}

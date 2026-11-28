import { addBusinessDays, subtractBusinessDays, ehDiaUtil, feriadosDaUf, prazoRecursalFim } from './dias-uteis.ts';
let falhas = 0;
function ok(cond: boolean, msg: string) {
    console.log((cond ? '  OK    ' : '  FALHA ') + msg);
    if (!cond)
        falhas++;
}
const d = (s: string) => { const [y, m, dd] = s.split('-').map(Number); return new Date(y, m - 1, dd); };
const f = (x: Date) => `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, '0')}-${String(x.getDate()).padStart(2, '0')}`;
console.log('1) fim de semana e feriado nacional');
ok(!ehDiaUtil(d('2026-08-22')), 'sabado nao e dia util');
ok(!ehDiaUtil(d('2026-12-25')), 'Natal nao e dia util');
ok(ehDiaUtil(d('2026-08-21')), 'sexta comum e dia util');
console.log('2) os mesmos numeros que o Python (verificados lado a lado)');
ok(f(addBusinessDays(d('2026-09-17'), 3)) === '2026-09-22', '17/09/2026 +3du = 22/09');
ok(f(subtractBusinessDays(d('2027-09-23'), 3)) === '2027-09-20', '23/09/2027 -3du = 20/09 (sem UF)');
console.log('3) feriado ESTADUAL desloca o prazo (o caso que motiva D13)');
ok(f(subtractBusinessDays(d('2027-09-23'), 3, feriadosDaUf('RS'))) === '2027-09-17', 'no RS o limite e 17/09, nao 20/09 (Farroupilha, segunda)');
ok(f(addBusinessDays(d('2026-07-07'), 3, feriadosDaUf('SP'))) === '2026-07-13', 'em SP 07/07/2026 +3du = 13/07 (09/07 e feriado), nao 10/07');
ok(feriadosDaUf('XX').length === 0 && feriadosDaUf(null).length === 0, 'UF desconhecida ou nula nao inventa feriados');
console.log('4) o prazo recursal fecha as 23:59 do ultimo dia util');
const p = prazoRecursalFim(d('2026-08-20'), 'RS');
ok(f(p) === '2026-08-25' && p.getHours() === 23 && p.getMinutes() === 59, '20/08/2026 +3du = 25/08 as 23:59');
console.log('5) a aproximacao antiga (5 dias corridos) ERRAVA — a prova');
const corridos = new Date(d('2026-12-23').getTime() + 5 * 86400000);
const uteis = prazoRecursalFim(d('2026-12-23'));
ok(f(corridos) === '2026-12-28' && f(uteis) === '2026-12-29', 'na semana do Natal: corridos dizia 28/12, o correto e 29/12 (25 e feriado) — a aproximacao encurtava o prazo');
console.log(falhas === 0 ? '\nTODOS OK' : `\n${falhas} FALHA(S)`);
process.exitCode = falhas === 0 ? 0 : 1;

import type { TipoEmpresa, RegimeTributario, SimplesAnexo, EmpresaConfig, MargemCalculada, ProjecaoLimite, PacingResult } from '@/types';
export function getLimiteAnual(tipo: TipoEmpresa): number | null {
    const limites: Record<TipoEmpresa, number | null> = {
        MEI: 81000,
        ME: 360000,
        EPP: 4800000,
        LTDA: null,
        SA: null,
    };
    return limites[tipo];
}
export function getRegimeDefault(tipo: TipoEmpresa): RegimeTributario {
    const regimes: Record<TipoEmpresa, RegimeTributario> = {
        MEI: 'SIMEI',
        ME: 'SIMPLES_NACIONAL',
        EPP: 'SIMPLES_NACIONAL',
        LTDA: 'LUCRO_PRESUMIDO',
        SA: 'LUCRO_REAL',
    };
    return regimes[tipo];
}
export function temPreferencia(tipo: TipoEmpresa): boolean {
    return ['MEI', 'ME', 'EPP'].includes(tipo);
}
const SIMPLES_ALIQUOTAS: Record<SimplesAnexo, Array<{
    ate: number;
    aliquota: number;
}>> = {
    I: [{ ate: 180000, aliquota: 0.04 }, { ate: 360000, aliquota: 0.073 }, { ate: 720000, aliquota: 0.095 }, { ate: 1800000, aliquota: 0.107 }, { ate: 3600000, aliquota: 0.143 }, { ate: 4800000, aliquota: 0.19 }],
    II: [{ ate: 180000, aliquota: 0.045 }, { ate: 360000, aliquota: 0.078 }, { ate: 720000, aliquota: 0.10 }, { ate: 1800000, aliquota: 0.112 }, { ate: 3600000, aliquota: 0.147 }, { ate: 4800000, aliquota: 0.30 }],
    III: [{ ate: 180000, aliquota: 0.06 }, { ate: 360000, aliquota: 0.112 }, { ate: 720000, aliquota: 0.135 }, { ate: 1800000, aliquota: 0.16 }, { ate: 3600000, aliquota: 0.21 }, { ate: 4800000, aliquota: 0.33 }],
    IV: [{ ate: 180000, aliquota: 0.045 }, { ate: 360000, aliquota: 0.09 }, { ate: 720000, aliquota: 0.102 }, { ate: 1800000, aliquota: 0.14 }, { ate: 3600000, aliquota: 0.22 }, { ate: 4800000, aliquota: 0.33 }],
    V: [{ ate: 180000, aliquota: 0.15 }, { ate: 360000, aliquota: 0.18 }, { ate: 720000, aliquota: 0.195 }, { ate: 1800000, aliquota: 0.205 }, { ate: 3600000, aliquota: 0.23 }, { ate: 4800000, aliquota: 0.305 }],
};
export function calcularAliquotaEfetiva(config: EmpresaConfig): number {
    switch (config.regime_tributario) {
        case 'SIMEI':
            return 0.06;
        case 'SIMPLES_NACIONAL': {
            const anexo = config.simples_anexo || 'I';
            const faixas = SIMPLES_ALIQUOTAS[anexo];
            const fatura = config.faturamento_anual_atual;
            const faixa = faixas.find(f => fatura <= f.ate) || faixas[faixas.length - 1];
            return faixa.aliquota;
        }
        case 'LUCRO_PRESUMIDO':
            return 0.1188;
        case 'LUCRO_REAL':
            return 0.14;
        default:
            return 0.06;
    }
}
export function calcularMargemReal(preco_lance: number, custo_fornecedor: number, frete: number, icms_entrada: number, config: EmpresaConfig, margem_minima: number = 0.20): MargemCalculada {
    const receita = preco_lance;
    const custo_total = custo_fornecedor + frete + icms_entrada;
    const margem_bruta = receita > 0 ? (receita - custo_total) / receita : 0;
    const aliquota = calcularAliquotaEfetiva(config);
    const impostos_saida = receita * aliquota;
    const margem_liquida = receita > 0 ? (receita - custo_total - impostos_saida) / receita : 0;
    const semaforo: MargemCalculada['semaforo'] = margem_liquida >= margem_minima ? 'verde' : 'vermelho';
    return { margem_bruta, margem_liquida, impostos_saida, semaforo };
}
export function calcularProjecaoLimite(faturamento_atual: number, semana_atual: number, limite_anual: number | null): ProjecaoLimite {
    if (limite_anual === null || semana_atual === 0) {
        return { projecao_anual: faturamento_atual, semana_estouro: null, percentual: 0, alerta: false };
    }
    const ritmo_semanal = faturamento_atual / semana_atual;
    const projecao_anual = ritmo_semanal * 52;
    const percentual = faturamento_atual / limite_anual;
    let semana_estouro: number | null = null;
    if (ritmo_semanal > 0) {
        const semanas_para_estouro = (limite_anual - faturamento_atual) / ritmo_semanal;
        const semana_calc = semana_atual + semanas_para_estouro;
        semana_estouro = semana_calc <= 52 ? Math.floor(semana_calc) : null;
    }
    return {
        projecao_anual,
        semana_estouro,
        percentual,
        alerta: percentual >= 0.80
    };
}
const ALIQUOTAS_INTERESTADUAIS: Record<string, number> = {
    SP: 0.12, MG: 0.12, RJ: 0.12, PR: 0.12, SC: 0.12,
    RS: 0.17,
    AM: 0.07, PA: 0.07, MA: 0.07, PI: 0.07, CE: 0.07,
    RN: 0.07, PB: 0.07, PE: 0.07, AL: 0.07, SE: 0.07,
    BA: 0.07, MT: 0.07, MS: 0.07, GO: 0.07, DF: 0.07,
    RO: 0.07, AC: 0.07, RR: 0.07, AP: 0.07, TO: 0.07,
    ES: 0.12,
};
const ALIQUOTA_INTERNA_RS = 0.17;
export function calcularDIFAL(uf_origem: string, uf_destino: string, valor: number, tipo_empresa: TipoEmpresa, meiIsento = false): {
    difal: number;
    aliquota_origem: number;
    aliquota_destino: number;
    nota: string;
} {
    if (tipo_empresa === 'MEI' && meiIsento) {
        return {
            difal: 0,
            aliquota_origem: 0,
            aliquota_destino: 0,
            nota: 'MEI isento por decisão do contador (difal_mei_isento=true)'
        };
    }
    if (uf_origem === uf_destino) {
        return {
            difal: 0,
            aliquota_origem: ALIQUOTA_INTERNA_RS,
            aliquota_destino: ALIQUOTA_INTERNA_RS,
            nota: 'Operação interna — sem DIFAL'
        };
    }
    const aliq_origem = ALIQUOTAS_INTERESTADUAIS[uf_origem.toUpperCase()] ?? 0.12;
    const aliq_destino = ALIQUOTAS_INTERESTADUAIS[uf_destino.toUpperCase()] ?? ALIQUOTA_INTERNA_RS;
    const difal = Math.max(0, (aliq_destino - aliq_origem) * valor);
    return {
        difal,
        aliquota_origem: aliq_origem,
        aliquota_destino: aliq_destino,
        nota: `DIFAL = (${(aliq_destino * 100).toFixed(0)}% - ${(aliq_origem * 100).toFixed(0)}%) × R$ ${valor.toLocaleString('pt-BR')}`
    };
}
export function calcularPacing(meta_dia: number, win_rate: number, valor_medio_licitacao: number, margem_media: number): PacingResult {
    if (win_rate <= 0 || valor_medio_licitacao <= 0 || margem_media <= 0) {
        return { licitacoes_necessarias: 0, meta_por_licitacao: 0, viavel: false };
    }
    const lucro_por_licitacao_ganha = valor_medio_licitacao * margem_media;
    const licitacoes_necessarias = Math.ceil(meta_dia / (lucro_por_licitacao_ganha * win_rate));
    return {
        licitacoes_necessarias,
        meta_por_licitacao: lucro_por_licitacao_ganha,
        viavel: licitacoes_necessarias <= 50
    };
}
export function formatBRL(valor: number): string {
    return new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' }).format(valor);
}
export function parseBRL(s: string | number | null | undefined): number {
    if (typeof s === 'number')
        return Number.isFinite(s) ? s : 0;
    const t = String(s ?? '').trim().replace(/[^\d.,-]/g, '');
    if (!t)
        return 0;
    if (/^-?\d{1,3}(\.\d{3})+$/.test(t))
        return Number(t.replace(/\./g, ''));
    if (/^-?\d{1,3}(,\d{3})+$/.test(t))
        return Number(t.replace(/,/g, ''));
    return parseDecimal(t);
}
export function parseDecimal(s: string | number | null | undefined): number {
    if (typeof s === 'number')
        return Number.isFinite(s) ? s : 0;
    const t = String(s ?? '').trim();
    const i = Math.max(t.lastIndexOf('.'), t.lastIndexOf(','));
    const norm = i === -1 ? t
        : t.slice(0, i).replace(/[.,\s]/g, '') + '.' + t.slice(i + 1).replace(/[.,\s]/g, '');
    const n = Number(norm);
    return Number.isFinite(n) ? n : 0;
}
export function formatPct(valor: number): string {
    return `${(valor * 100).toFixed(1)}%`;
}
export function getSemanaAtual(): number {
    const now = new Date();
    const start = new Date(now.getFullYear(), 0, 1);
    return Math.ceil(((now.getTime() - start.getTime()) / 86400000 + start.getDay() + 1) / 7);
}

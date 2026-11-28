const ALIQUOTA_INTERNA_RS = 0.17;
const ALIQUOTA_INTERESTADUAL_SUL_SE = 0.12;
const ALIQUOTA_INTERESTADUAL_OUTROS = 0.07;
const UFS_SUL_SE = new Set(['SP', 'RJ', 'PR', 'SC', 'MG']);
export function calcularDifalRS(valor_compra: number, uf_origem: string): number {
    if (!valor_compra || valor_compra <= 0 || !uf_origem)
        return 0;
    if (uf_origem.toUpperCase() === 'RS')
        return 0;
    const aliq_interest = UFS_SUL_SE.has(uf_origem.toUpperCase())
        ? ALIQUOTA_INTERESTADUAL_SUL_SE
        : ALIQUOTA_INTERESTADUAL_OUTROS;
    if (ALIQUOTA_INTERNA_RS <= aliq_interest)
        return 0;
    return valor_compra * (ALIQUOTA_INTERNA_RS - aliq_interest);
}
export type ImpostosConfig = {
    das_pct: number;
    icms_pct: number;
    pis_pct: number;
    cofins_pct: number;
    ipi_pct: number;
    iss_pct: number;
    garantia_extra_pct: number;
    custo_capital_pct: number;
    frete_b2b_pct: number;
    margem_minima_pct: number;
};
export const IMPOSTOS_MEI_DEFAULT: ImpostosConfig = {
    das_pct: 6,
    icms_pct: 0,
    pis_pct: 0,
    cofins_pct: 0,
    ipi_pct: 0,
    iss_pct: 0,
    garantia_extra_pct: 2,
    custo_capital_pct: 0,
    frete_b2b_pct: 5,
    margem_minima_pct: 20,
};
export function calcularMargemReal(preco_gov: number, preco_distribuidor: number, uf_fornecedor: string, impostos: ImpostosConfig = IMPOSTOS_MEI_DEFAULT): {
    preco_gov: number;
    preco_distribuidor: number;
    frete_b2b: number;
    difal: number;
    impostos_sobre_venda: number;
    garantia_extra: number;
    custo_capital: number;
    custo_total: number;
    margem_abs: number;
    margem_pct: number;
    semaforo: 'verde' | 'amarelo' | 'vermelho';
} {
    const frete_b2b = preco_distribuidor * (impostos.frete_b2b_pct / 100);
    const difal = calcularDifalRS(preco_distribuidor, uf_fornecedor);
    const impostos_venda_pct = (impostos.das_pct + impostos.icms_pct + impostos.pis_pct +
        impostos.cofins_pct + impostos.ipi_pct + impostos.iss_pct);
    const impostos_sobre_venda = preco_gov * (impostos_venda_pct / 100);
    const garantia_extra = preco_gov * (impostos.garantia_extra_pct / 100);
    const custo_capital = preco_gov * (impostos.custo_capital_pct / 100);
    const custo_total = preco_distribuidor + frete_b2b + difal + impostos_sobre_venda + garantia_extra + custo_capital;
    const margem_abs = preco_gov - custo_total;
    const margem_pct = preco_gov > 0 ? (margem_abs / preco_gov) * 100 : 0;
    const semaforo: 'verde' | 'amarelo' | 'vermelho' = margem_pct >= impostos.margem_minima_pct ? 'verde' : 'vermelho';
    return {
        preco_gov,
        preco_distribuidor,
        frete_b2b: Math.round(frete_b2b * 100) / 100,
        difal: Math.round(difal * 100) / 100,
        impostos_sobre_venda: Math.round(impostos_sobre_venda * 100) / 100,
        garantia_extra: Math.round(garantia_extra * 100) / 100,
        custo_capital: Math.round(custo_capital * 100) / 100,
        custo_total: Math.round(custo_total * 100) / 100,
        margem_abs: Math.round(margem_abs * 100) / 100,
        margem_pct: Math.round(margem_pct * 100) / 100,
        semaforo,
    };
}
export function calcularMargemReferencial(preco_gov: number, preco_marketplace_min: number, uf_fornecedor_assumida: string = 'SP', impostos: ImpostosConfig = IMPOSTOS_MEI_DEFAULT, desconto_distribuidor_pct: number = 30): {
    preco_gov: number;
    preco_marketplace_min: number;
    cenario_pessimista: ReturnType<typeof calcularMargemReal>;
    cenario_otimista: ReturnType<typeof calcularMargemReal>;
    semaforo_referencial: 'verde' | 'amarelo' | 'vermelho';
    recomendacao: string;
} {
    const cenario_pessimista = calcularMargemReal(preco_gov, preco_marketplace_min, uf_fornecedor_assumida, impostos);
    const preco_dist_otimista = preco_marketplace_min * (1 - desconto_distribuidor_pct / 100);
    const cenario_otimista = calcularMargemReal(preco_gov, preco_dist_otimista, uf_fornecedor_assumida, impostos);
    const semaforo_referencial = cenario_pessimista.semaforo;
    let recomendacao: string;
    if (cenario_otimista.semaforo === 'vermelho') {
        recomendacao = 'Inviável mesmo no melhor cenário. Distribuidor teria que dar desconto > 30% do retail. Pular esta oportunidade.';
    }
    else if (cenario_pessimista.semaforo === 'verde') {
        recomendacao = 'Viável mesmo no pior cenário (distribuidor = preço marketplace). Negociar fornecedor com confiança.';
    }
    else if (cenario_otimista.semaforo === 'verde') {
        recomendacao = 'Viável SE distribuidor desconto ≥ 30% do retail. Negociar agressivo para validar.';
    }
    else {
        recomendacao = 'Zona de atenção. Pedir cotação distribuidor antes de comprometer.';
    }
    return {
        preco_gov,
        preco_marketplace_min,
        cenario_pessimista,
        cenario_otimista,
        semaforo_referencial,
        recomendacao,
    };
}
export function sugerirPrecoLance(preco_distribuidor_real: number, uf_fornecedor: string, preco_incumbente_historico: number | null, impostos: ImpostosConfig = IMPOSTOS_MEI_DEFAULT, buffer_pct_abaixo_incumbente: number = 1.5): {
    preco_min_viavel: number;
    preco_lance_sugerido: number;
    preco_lance_otimo_sem_competidor: number;
    podemos_competir: boolean;
    motivo: string;
    margem_no_preco_sugerido: ReturnType<typeof calcularMargemReal>;
} {
    const frete = preco_distribuidor_real * (impostos.frete_b2b_pct / 100);
    const difal = calcularDifalRS(preco_distribuidor_real, uf_fornecedor);
    const impostos_pct = impostos.das_pct + impostos.icms_pct + impostos.pis_pct +
        impostos.cofins_pct + impostos.ipi_pct + impostos.iss_pct;
    const soma_pct = impostos_pct + impostos.garantia_extra_pct + impostos.custo_capital_pct + impostos.margem_minima_pct;
    const divisor = 1 - soma_pct / 100;
    const preco_min_viavel = divisor > 0
        ? (preco_distribuidor_real + frete + difal) / divisor
        : Infinity;
    const preco_lance_otimo_sem_competidor = preco_min_viavel * 1.2;
    let preco_lance_sugerido: number;
    let podemos_competir: boolean;
    let motivo: string;
    if (preco_incumbente_historico == null) {
        preco_lance_sugerido = preco_lance_otimo_sem_competidor;
        podemos_competir = true;
        motivo = 'Sem histórico de incumbente. Lance sugerido = preço mínimo viável + 20%.';
    }
    else {
        const preco_para_ganhar = preco_incumbente_historico * (1 - buffer_pct_abaixo_incumbente / 100);
        if (preco_para_ganhar >= preco_min_viavel) {
            preco_lance_sugerido = preco_para_ganhar;
            podemos_competir = true;
            motivo = `Incumbente histórico (R$${preco_incumbente_historico.toFixed(2)}) está acima do nosso mínimo viável (R$${preco_min_viavel.toFixed(2)}). Lance ${buffer_pct_abaixo_incumbente}% abaixo do incumbente.`;
        }
        else {
            preco_lance_sugerido = preco_min_viavel;
            podemos_competir = false;
            motivo = `Incumbente histórico (R$${preco_incumbente_historico.toFixed(2)}) está ABAIXO do nosso mínimo viável (R$${preco_min_viavel.toFixed(2)}). Não-competitivo neste produto/preço. Renegociar fornecedor ou descartar.`;
        }
    }
    const margem_no_preco_sugerido = calcularMargemReal(preco_lance_sugerido, preco_distribuidor_real, uf_fornecedor, impostos);
    return {
        preco_min_viavel: Math.round(preco_min_viavel * 100) / 100,
        preco_lance_sugerido: Math.round(preco_lance_sugerido * 100) / 100,
        preco_lance_otimo_sem_competidor: Math.round(preco_lance_otimo_sem_competidor * 100) / 100,
        podemos_competir,
        motivo,
        margem_no_preco_sugerido,
    };
}

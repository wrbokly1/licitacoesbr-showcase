import fs from 'fs';
import path from 'path';
let _cfgCache: {
    at: number;
    cfg: Record<string, any>;
} | null = null;
const _CFG_TTL_MS = 60000;
function loadCfg(): Record<string, any> {
    const agora = Date.now();
    if (_cfgCache && agora - _cfgCache.at < _CFG_TTL_MS)
        return _cfgCache.cfg;
    try {
        const cfgPath = path.resolve(process.cwd(), '..', 'config.json');
        const cfg = JSON.parse(fs.readFileSync(cfgPath, 'utf-8'));
        _cfgCache = { at: agora, cfg };
        return cfg;
    }
    catch (e) {
        console.error('[llm] falha ao carregar config.json:', e);
        return _cfgCache?.cfg ?? {};
    }
}
function loadDeepSeekKey(): string | null {
    return loadCfg()?.deepseek?.api_key ?? null;
}
export function deepseekModels(): {
    pro: string;
    flash: string;
} {
    const ds = loadCfg()?.deepseek ?? {};
    return { pro: ds.model_pro ?? 'deepseek-v4-pro', flash: ds.model_flash ?? 'deepseek-v4-flash' };
}
export const THINKING_ON = { type: 'enabled' } as const;
export const THINKING_OFF = { type: 'disabled' } as const;
export type ProvedorLLM = 'deepseek' | 'openrouter';
export interface RotaLLM {
    provider: ProvedorLLM;
    url: string;
    key: string;
    model: string;
    free: boolean;
}
export function rotaLLM(tier: 'pro' | 'flash' = 'flash', task?: string): RotaLLM | null {
    const cfg = loadCfg();
    const ov = (task && cfg?.llm?.task_overrides?.[task]) || null;
    const provider: ProvedorLLM = ov?.provider === 'openrouter' ? 'openrouter' : 'deepseek';
    const base = provider === 'openrouter'
        ? (cfg?.openrouter?.base_url || 'https://openrouter.ai/api/v1')
        : (cfg?.deepseek?.base_url || 'https://api.deepseek.com');
    const key = provider === 'openrouter'
        ? (cfg?.openrouter?.api_key || process.env.OPENROUTER_API_KEY || '')
        : (cfg?.deepseek?.api_key || process.env.DEEPSEEK_API_KEY || '');
    if (!key)
        return null;
    const model = ov?.model || (tier === 'pro' ? deepseekModels().pro : deepseekModels().flash);
    return {
        provider,
        url: `${String(base).replace(/\/+$/, '')}/chat/completions`,
        key,
        model,
        free: model.includes(':free'),
    };
}
export function corpoLLM(rota: RotaLLM, messages: Array<{
    role: string;
    content: string;
}>, opts: {
    temperature?: number;
    maxTokens?: number;
    tier?: 'pro' | 'flash';
} = {}): Record<string, unknown> {
    const body: Record<string, unknown> = {
        model: rota.model,
        messages,
        temperature: opts.temperature ?? 0.2,
    };
    if (opts.maxTokens)
        body.max_tokens = opts.maxTokens;
    if (!rota.free)
        body.response_format = { type: 'json_object' };
    if (rota.provider === 'deepseek') {
        body.thinking = opts.tier === 'pro' ? THINKING_ON : THINKING_OFF;
    }
    return body;
}
export function extrairJson<T = unknown>(content: string | undefined | null): T | null {
    const t = (content ?? '').trim();
    if (!t)
        return null;
    try {
        return JSON.parse(t) as T;
    }
    catch {
        const bloco = t.match(/```(?:json)?\s*([\s\S]*?)```/);
        if (bloco) {
            try {
                return JSON.parse(bloco[1]) as T;
            }
            catch { }
        }
        return null;
    }
}
export interface DeepSeekResponse<T = unknown> {
    ok: boolean;
    data?: T;
    error?: string;
}
export async function callDeepSeek<T = unknown>(systemPrompt: string, userInput: string, options: {
    temperature?: number;
    maxTokens?: number;
    timeoutMs?: number;
    tier?: 'pro' | 'flash';
    task?: string;
} = {}): Promise<DeepSeekResponse<T>> {
    const tier = options.tier ?? 'flash';
    const rota = rotaLLM(tier, options.task);
    if (!rota)
        return { ok: false, error: 'deepseek_key_missing' };
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), options.timeoutMs ?? 60000);
    try {
        const r = await fetch(rota.url, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                Authorization: `Bearer ${rota.key}`,
            },
            body: JSON.stringify(corpoLLM(rota, [
                { role: 'system', content: systemPrompt },
                { role: 'user', content: userInput },
            ], {
                temperature: options.temperature ?? 0.1,
                maxTokens: options.maxTokens ?? (tier === 'pro' ? 8000 : 2000),
                tier,
            })),
            signal: controller.signal,
        });
        if (!r.ok) {
            const body = await r.text().catch(() => '');
            if (r.status === 402 || /insufficient balance/i.test(body)) {
                return {
                    ok: false,
                    error: rota.provider === 'openrouter'
                        ? 'OpenRouter sem crédito — verifique openrouter.ai'
                        : 'DeepSeek sem saldo — recarregue em platform.deepseek.com',
                };
            }
            return { ok: false, error: `http ${r.status}: ${body.slice(0, 200)}` };
        }
        const json = (await r.json()) as {
            choices?: Array<{
                message?: {
                    content?: string;
                };
            }>;
        };
        const content = json.choices?.[0]?.message?.content ?? '';
        if (!content)
            return { ok: false, error: 'empty_response' };
        const parsed = extrairJson<T>(content);
        if (parsed === null)
            return { ok: false, error: `invalid_json: ${content.slice(0, 200)}` };
        return { ok: true, data: parsed };
    }
    catch (e) {
        return { ok: false, error: `fetch_error: ${(e as Error).message}` };
    }
    finally {
        clearTimeout(timer);
    }
}
export type TipoDocumentoEmpresa = 'cartao_cnpj' | 'ccmei' | 'cnd_estadual' | 'cnd_municipal' | 'cndt' | 'alvara' | 'inscricao_estadual' | 'inscricao_municipal' | 'outro';
export interface ClassificacaoDocumento {
    tipo: TipoDocumentoEmpresa;
    confianca: number;
    data_vencimento: string | null;
    emissor: string | null;
    cnpj_titular: string | null;
    motivo: string;
}
const CLASSIFICAR_DOC_PROMPT = `Você é especialista em documentos empresariais brasileiros para licitações públicas.

Recebe o TEXTO extraído de um PDF e identifica qual tipo de documento é, entre:

- cartao_cnpj: Cartão CNPJ / Comprovante de Inscrição CNPJ (Receita Federal)
- ccmei: Certificado MEI (CCMEI) ou Contrato Social
- cnd_estadual: Certidão Negativa Estadual (Sefaz/Fazenda Estadual, regularidade ICMS)
- cnd_municipal: Certidão Negativa Municipal (Prefeitura, regularidade ISS)
- inscricao_estadual: Comprovante de Inscrição Estadual / IE — cadastro de contribuinte estadual (NÃO é certidão negativa)
- inscricao_municipal: Comprovante de Inscrição Municipal / CCM — cadastro municipal de contribuinte (NÃO é certidão negativa)
- cndt: Certidão Negativa de Débitos Trabalhistas (TST/TRT)
- alvara: Alvará de Funcionamento Municipal
- outro: se NÃO for nenhum dos acima (inclui CND Federal/PGFN e CRF/FGTS — atualizados automaticamente no SICAF, fora do sistema)

IMPORTANTE — diferença entre INSCRIÇÃO (cadastro) e CND (regularidade negativa):
- Inscrição = documento que confirma que a empresa ESTÁ CADASTRADA no órgão (permanente)
- CND = documento que confirma que a empresa NÃO TEM DÉBITOS (validade 180 dias)
Não confunda: "Comprovante de Inscrição Estadual" ≠ "Certidão Negativa Estadual".

Identifica também:
- data_vencimento (YYYY-MM-DD): se o documento tem prazo de validade explícito. Para Cartão CNPJ e CCMEI use null (permanentes).
- emissor: órgão que emitiu (ex: "Caixa Econômica Federal", "PGFN")
- cnpj_titular: CNPJ da empresa titular do documento, no formato XX.XXX.XXX/XXXX-XX, ou null

confianca: 0.0..1.0 — quão certo você está. Se o texto está incompleto/ilegível, confianca baixa + tipo "outro".

Responde APENAS um JSON com este schema:
{
  "tipo": "cartao_cnpj|ccmei|cnd_estadual|cnd_municipal|cndt|alvara|inscricao_estadual|inscricao_municipal|outro",
  "confianca": 0.0,
  "data_vencimento": null,
  "emissor": null,
  "cnpj_titular": null,
  "motivo": "explicação curta da classificação"
}`;
export async function classificarDocumentoViaDeepSeek(texto: string): Promise<ClassificacaoDocumento | null> {
    const trecho = (texto || '').slice(0, 3500);
    if (trecho.length < 50)
        return null;
    const r = await callDeepSeek<ClassificacaoDocumento>(CLASSIFICAR_DOC_PROMPT, trecho, {
        temperature: 0.0,
        maxTokens: 800,
        timeoutMs: 30000,
        task: 'classificar_documento',
    });
    if (!r.ok || !r.data) {
        console.error(`[deepseek] classificar documento falhou (texto len=${trecho.length}): ${r.error}`);
        return null;
    }
    return r.data;
}

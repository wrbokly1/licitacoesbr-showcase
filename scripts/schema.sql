CREATE TABLE IF NOT EXISTS orgaos (
  id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  cnpj                  TEXT UNIQUE NOT NULL,
  nome                  TEXT NOT NULL,
  uf                    TEXT NOT NULL DEFAULT 'RS',
  paga_em_dias_avg      INTEGER,
  historico_pagos_json  JSONB DEFAULT '[]',
  orcamento_disponivel  NUMERIC(14,2),
  confiabilidade_score  NUMERIC(4,2),
  created_at            TIMESTAMPTZ DEFAULT now(),
  updated_at            TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS fornecedores (
  id                          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  cnpj                        TEXT UNIQUE NOT NULL,
  nome                        TEXT NOT NULL,
  ghl_contact_id              TEXT,
  categorias                  TEXT[] DEFAULT '{}',
  preco_historico_json        JSONB DEFAULT '{}',

  contratos_gov_count         INTEGER DEFAULT 0,
  contratos_gov_valor_total   NUMERIC(14,2) DEFAULT 0,
  ultima_entrega_gov_data     DATE,
  penalidades_registradas     BOOLEAN DEFAULT false,

  entregas_para_nos           INTEGER DEFAULT 0,
  score_qualidade_interno     NUMERIC(3,1),
  tempo_entrega_avg_dias      INTEGER,

  blacklisted                 BOOLEAN DEFAULT false,
  blacklist_motivo            TEXT,
  blacklist_data              TIMESTAMPTZ,
  aprovado_por_admin         BOOLEAN DEFAULT false,
  created_at                  TIMESTAMPTZ DEFAULT now(),
  updated_at                  TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS oportunidades (
  id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  pncp_id               TEXT UNIQUE NOT NULL,
  objeto                TEXT NOT NULL,
  orgao_id              UUID REFERENCES orgaos(id),
  valor                 NUMERIC(14,2),
  valor_referencia_gov  NUMERIC(14,2),
  prazo                 TIMESTAMPTZ,
  modalidade            TEXT NOT NULL DEFAULT 'DISPENSA_ELETRONICA',
  status                TEXT NOT NULL DEFAULT 'detectada',

  score                 NUMERIC(3,1),
  url                   TEXT,
  ghl_deal_id           TEXT,
  created_at            TIMESTAMPTZ DEFAULT now(),
  updated_at            TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS analises (
  id                        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  oportunidade_id           UUID REFERENCES oportunidades(id) NOT NULL,
  score_total               NUMERIC(3,1),
  score_detalhado_json      JSONB DEFAULT '{}',
  vantagem_mei              BOOLEAN DEFAULT false,
  margem_estimada           NUMERIC(5,2),
  margem_com_credito        NUMERIC(5,2),
  custo_credito_estimado    NUMERIC(14,2),
  fornecedor_id             UUID REFERENCES fornecedores(id),
  recomendacao              TEXT,

  created_at                TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS competidores (
  id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  cnpj                    TEXT UNIQUE NOT NULL,
  nome                    TEXT NOT NULL,
  wins                    INTEGER DEFAULT 0,
  losses                  INTEGER DEFAULT 0,
  win_rate                NUMERIC(5,2) DEFAULT 0,
  categorias_preferidas   TEXT[] DEFAULT '{}',
  estrategia_lance_json   JSONB DEFAULT '{}',
  ultimo_update           TIMESTAMPTZ DEFAULT now(),
  created_at              TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS documentos_empresa (
  id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tipo              TEXT NOT NULL,

  numero            TEXT,
  validade          DATE,
  status            TEXT NOT NULL DEFAULT 'ok',

  alerta_dias_antes INTEGER DEFAULT 30,
  arquivo_url       TEXT,
  created_at        TIMESTAMPTZ DEFAULT now(),
  updated_at        TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS lances (
  id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  oportunidade_id       UUID REFERENCES oportunidades(id) NOT NULL,
  valor                 NUMERIC(14,2) NOT NULL,
  momento              TIMESTAMPTZ DEFAULT now(),
  resultado             TEXT,

  competidores_json     JSONB DEFAULT '[]',
  uso_credito           BOOLEAN DEFAULT false,
  custo_credito_real    NUMERIC(14,2),
  margem_real           NUMERIC(5,2),
  created_at            TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS contratos (
  id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tipo            TEXT NOT NULL,

  parte_id        UUID NOT NULL,
  parte_tipo      TEXT NOT NULL,

  valor           NUMERIC(14,2),
  inicio          DATE,
  fim             DATE,
  status          TEXT NOT NULL DEFAULT 'ativo',
  ghl_document_id TEXT,
  objeto          TEXT,
  created_at      TIMESTAMPTZ DEFAULT now(),
  updated_at      TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS financeiro (
  id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tipo            TEXT NOT NULL,

  valor           NUMERIC(14,2) NOT NULL,
  descricao       TEXT,
  oportunidade_id UUID REFERENCES oportunidades(id),
  data            DATE NOT NULL DEFAULT CURRENT_DATE,
  categoria       TEXT,
  status          TEXT NOT NULL DEFAULT 'confirmado',

  created_at      TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS metas (
  id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  ano                   INTEGER NOT NULL,
  mes                   INTEGER NOT NULL CHECK (mes BETWEEN 1 AND 12),
  meta_total            NUMERIC(14,2) NOT NULL,
  meta_semana_1         NUMERIC(14,2),
  meta_semana_2         NUMERIC(14,2),
  meta_semana_3         NUMERIC(14,2),
  meta_semana_4         NUMERIC(14,2),
  realizado_total       NUMERIC(14,2) DEFAULT 0,
  realizado_semana_atual NUMERIC(14,2) DEFAULT 0,
  status                TEXT DEFAULT 'em_andamento',
  created_at            TIMESTAMPTZ DEFAULT now(),
  UNIQUE(ano, mes)
);

CREATE TABLE IF NOT EXISTS aprendizados (
  id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tipo              TEXT NOT NULL,

  contexto_json     JSONB DEFAULT '{}',
  insight           TEXT NOT NULL,
  confianca         NUMERIC(4,2) NOT NULL DEFAULT 0,
  vezes_confirmado  INTEGER DEFAULT 0,
  vezes_refutado    INTEGER DEFAULT 0,
  aplicado          BOOLEAN DEFAULT false,
  created_at        TIMESTAMPTZ DEFAULT now(),
  updated_at        TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS parametros_sistema (
  id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  chave         TEXT UNIQUE NOT NULL,
  valor         TEXT NOT NULL,
  descricao     TEXT,
  historico_json JSONB DEFAULT '[]',
  updated_at    TIMESTAMPTZ DEFAULT now()
);

INSERT INTO parametros_sistema (chave, valor, descricao) VALUES
  ('score_minimo_atual',        '7',      'Score mínimo para considerar uma oportunidade'),
  ('margem_minima_atual',       '15',     'Margem mínima % sem crédito'),
  ('margem_minima_credito',     '12',     'Margem mínima % com crédito bancário'),
  ('intervalo_scan_horas',      '6',      'Horas entre cada scan do Scout'),
  ('operacoes_ativas',          'true',   'Master switch: true = sistema operando'),
  ('pausa_ate_data',            '',       'Data limite de pausa (vazio = não pausado)'),
  ('taxa_credito_mensal',       '2.5',    'Taxa de crédito bancário ao mês (%)'),
  ('modo_autonomia_lance',      'manual', 'manual | semi_auto | autonomo'),
  ('limite_autonomo_valor',     '10000',  'Valor máximo para lance sem aprovação (semi_auto)'),
  ('timeout_aprovacao_min',     '5',      'Minutos de espera por aprovação via Telegram'),
  ('meta_mensal',               '20000',  'Meta mensal de faturamento (R$)'),
  ('meta_busca_min_pct',        '50',     'Porcentagem mínima da meta para busca ampliada'),
  ('score_minimo_alerta',       '8',      'Score mínimo para alerta Telegram'),
  ('score_minimo_fornecedor',   '7',      'Score mínimo para fornecedor sem historial gov')
ON CONFLICT (chave) DO NOTHING;

INSERT INTO metas (ano, mes, meta_total, meta_semana_1, meta_semana_2, meta_semana_3, meta_semana_4)
VALUES (2026, 5, 20000, 5000, 5000, 5000, 5000)
ON CONFLICT (ano, mes) DO NOTHING;

CREATE INDEX IF NOT EXISTS idx_oportunidades_status ON oportunidades(status);
CREATE INDEX IF NOT EXISTS idx_oportunidades_prazo ON oportunidades(prazo);
CREATE INDEX IF NOT EXISTS idx_oportunidades_score ON oportunidades(score);
CREATE INDEX IF NOT EXISTS idx_lances_oportunidade ON lances(oportunidade_id);
CREATE INDEX IF NOT EXISTS idx_financeiro_data ON financeiro(data);
CREATE INDEX IF NOT EXISTS idx_aprendizados_tipo ON aprendizados(tipo);
CREATE INDEX IF NOT EXISTS idx_fornecedores_blacklisted ON fornecedores(blacklisted);

CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS embeddings (
  id        UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  fonte     VARCHAR(100) NOT NULL,

  secao     VARCHAR(200),
  conteudo  TEXT NOT NULL,
  embedding vector(1536),
  created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE OR REPLACE FUNCTION match_embeddings(
  query_embedding vector(1536),
  match_threshold  float   DEFAULT 0.70,
  match_count      integer DEFAULT 5,
  filter_fonte     text    DEFAULT NULL
)
RETURNS TABLE (
  id          UUID,
  fonte       VARCHAR(100),
  secao       VARCHAR(200),
  conteudo    TEXT,
  similarity  float
)
LANGUAGE plpgsql
AS $$
BEGIN
  RETURN QUERY
  SELECT
    e.id,
    e.fonte,
    e.secao,
    e.conteudo,
    1 - (e.embedding <=> query_embedding) AS similarity
  FROM embeddings e
  WHERE
    (filter_fonte IS NULL OR e.fonte = filter_fonte)
    AND 1 - (e.embedding <=> query_embedding) > match_threshold
  ORDER BY e.embedding <=> query_embedding
  LIMIT match_count;
END;
$$;

CREATE INDEX IF NOT EXISTS idx_embeddings_fonte ON embeddings(fonte);
CREATE INDEX IF NOT EXISTS idx_embeddings_vector
  ON embeddings USING ivfflat (embedding vector_cosine_ops)
  WITH (lists = 100);

ALTER TABLE lances ADD COLUMN IF NOT EXISTS inexequibilidade_detectada BOOLEAN DEFAULT FALSE;
ALTER TABLE lances ADD COLUMN IF NOT EXISTS argumento_recurso TEXT;

ALTER TABLE fornecedores ADD COLUMN IF NOT EXISTS origem VARCHAR(50) DEFAULT 'manual';

ALTER TABLE fornecedores ADD COLUMN IF NOT EXISTS score_premium INTEGER DEFAULT 0;

ALTER TABLE financeiro ADD COLUMN IF NOT EXISTS uf_fornecedor VARCHAR(2);
ALTER TABLE financeiro ADD COLUMN IF NOT EXISTS icms_diferencial DECIMAL(5,2);
ALTER TABLE financeiro ADD COLUMN IF NOT EXISTS margem_ajustada_pct DECIMAL(5,2);

INSERT INTO parametros_sistema (chave, valor, descricao) VALUES
  ('mei_limite_anual',   '81000', 'Limite anual de faturamento MEI (R$)'),
  ('alerta_mei_pct',     '80',    'Porcentagem do limite MEI para disparar alerta (%)'),
  ('meta_diaria',        '1000',  'Meta diária de faturamento (R$) para Kill Switch')
ON CONFLICT (chave) DO NOTHING;

CREATE OR REPLACE VIEW v_meta_diaria AS
  SELECT
    DATE(data) AS dia,
    SUM(valor)  AS facturado,
    (SELECT valor::NUMERIC FROM parametros_sistema WHERE chave = 'meta_diaria') AS meta
  FROM financeiro
  WHERE tipo = 'receita'
  GROUP BY DATE(data)
  ORDER BY dia DESC;

CREATE OR REPLACE VIEW v_oportunidades_semana AS
  SELECT *
  FROM oportunidades
  WHERE status IN ('detectada', 'em_analise')
    AND prazo <= NOW() + INTERVAL '7 days'
  ORDER BY score DESC, prazo ASC;

CREATE OR REPLACE VIEW v_mei_faturamento_anual AS
  SELECT
    EXTRACT(YEAR FROM data)::INTEGER           AS ano,
    SUM(valor)                                  AS faturado_ano,
    (SELECT valor::NUMERIC FROM parametros_sistema WHERE chave = 'mei_limite_anual') AS limite_mei,
    ROUND(
      SUM(valor) /
      (SELECT valor::NUMERIC FROM parametros_sistema WHERE chave = 'mei_limite_anual') * 100,
    2) AS pct_limite_usado
  FROM financeiro
  WHERE tipo = 'receita'
  GROUP BY EXTRACT(YEAR FROM data);

CREATE TABLE IF NOT EXISTS entregas (
  id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  contrato_id           UUID REFERENCES contratos(id),
  oportunidade_id       UUID REFERENCES oportunidades(id),
  data_empenho          DATE NOT NULL,
  prazo_entrega_dias    INTEGER NOT NULL,
  data_limite           DATE NOT NULL,
  status                TEXT DEFAULT 'aguardando_entrega',

  fornecedor_id         UUID REFERENCES fornecedores(id),
  guia_transporte       TEXT,
  transportadora        TEXT,
  data_entrega_real     DATE,
  atestado_solicitado   BOOLEAN DEFAULT FALSE,
  atestado_recebido     BOOLEAN DEFAULT FALSE,
  alertas_enviados      INTEGER[] DEFAULT '{}',
  nota_empenho_numero   TEXT,
  nota_empenho_url      TEXT,
  fiscal_nome           TEXT,
  fiscal_email          TEXT,
  created_at            TIMESTAMPTZ DEFAULT now(),
  updated_at            TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS amostras (
  id                    UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  oportunidade_id       UUID REFERENCES oportunidades(id) NOT NULL,
  fornecedor_id         UUID REFERENCES fornecedores(id),
  status                TEXT DEFAULT 'pendente',

  guia_transporte       TEXT,
  transportadora        TEXT DEFAULT 'correios',
  data_solicitacao      DATE,
  data_envio            DATE,
  data_prevista_chegada DATE,
  data_recebimento      DATE,
  prazo_limite          DATE,
  observacoes           TEXT,
  created_at            TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_entregas_status ON entregas(status);
CREATE INDEX IF NOT EXISTS idx_entregas_data_limite ON entregas(data_limite);
CREATE INDEX IF NOT EXISTS idx_amostras_oportunidade ON amostras(oportunidade_id);

INSERT INTO parametros_sistema (chave, valor, descricao) VALUES
  ('alertas_entrega_dias',     '3,5,8', 'Dias D+X para enviar alertas de entrega via Telegram'),
  ('rastreio_intervalo_horas', '4',     'Horas entre cada verificação de status de entrega'),
  ('atestado_auto_solicitar',  'true',  'Solicitar Atestado automaticamente após entrega confirmada')
ON CONFLICT (chave) DO NOTHING;

CREATE OR REPLACE VIEW v_entregas_ativas AS
  SELECT
    e.id,
    o.objeto,
    o.pncp_id,
    e.data_empenho,
    e.prazo_entrega_dias,
    e.data_limite,
    e.status,
    e.guia_transporte,
    e.transportadora,
    (CURRENT_DATE - e.data_empenho)         AS dias_passados,
    (e.data_limite - CURRENT_DATE)           AS dias_restantes,
    e.atestado_solicitado,
    e.atestado_recebido
  FROM entregas e
  JOIN oportunidades o ON o.id = e.oportunidade_id
  WHERE e.status NOT IN ('confirmado', 'atestado_recebido')
  ORDER BY e.data_limite ASC;

INSERT INTO parametros_sistema (chave, valor, descricao) VALUES
  ('monitor_sala_ativo',            'false',  'Flag: true quando uma sessão de lances está ativa'),
  ('monitor_sala_oportunidade_id',  '',       'UUID da oportunidade sendo monitorada em sala'),
  ('modo_agresivo_reducao_pct',     '0.5',    'Porcentagem de redução abaixo do competidor no Modo Agressivo'),
  ('modo_agresivo_margem_minima',   '12.0',   'Margem mínima % para aceitar lance no Modo Agressivo'),
  ('monitor_sala_intervalo_seg',    '20',     'Segundos entre cada polling de lances em sala')
ON CONFLICT (chave) DO NOTHING;

CREATE TABLE IF NOT EXISTS chat_pregao (
  id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  oportunidade_id  UUID REFERENCES oportunidades(id),
  remetente        TEXT NOT NULL,
  mensagem         TEXT NOT NULL,
  urgente          BOOLEAN DEFAULT FALSE,
  keywords_detectadas TEXT[],
  enviado_telegram BOOLEAN DEFAULT FALSE,
  timestamp_portal TIMESTAMPTZ,
  created_at       TIMESTAMPTZ DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_chat_oportunidade ON chat_pregao(oportunidade_id);
CREATE INDEX IF NOT EXISTS idx_chat_urgente ON chat_pregao(urgente) WHERE urgente = TRUE;

INSERT INTO parametros_sistema (chave, valor, descricao) VALUES
  ('chat_keywords_urgentes',   'envie,enviar,anexo,diligência,prazo,encerrado,habilitação,desclassificado,inabilitado,recurso',
   'Palavras-chave no chat do pregoeiro que geram alerta URGENTE no Telegram'),
  ('chat_poll_intervalo_seg',  '15', 'Segundos entre cada polling do chat do pregão')
ON CONFLICT (chave) DO NOTHING;

-- Migração para sincronizar a aba Projeção de Fluxo de Caixa entre computadores e celulares.
-- Execute no Supabase SQL Editor uma única vez.

CREATE TABLE IF NOT EXISTS projecoes_fluxo_caixa (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    chave VARCHAR(100) NOT NULL,
    dados JSONB NOT NULL DEFAULT '{}'::jsonb,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    UNIQUE(user_id, chave)
);

CREATE INDEX IF NOT EXISTS idx_projecoes_fluxo_caixa_user_id
    ON projecoes_fluxo_caixa(user_id);

-- Verificação:
-- SELECT chave, updated_at FROM projecoes_fluxo_caixa WHERE user_id = 'SEU_USER_ID';

import hashlib
import hmac
import json
import os
import re
import uuid

import asyncpg

ADMIN = uuid.UUID(int=1)
EMAIL_ADMIN = 'admin@vinco.dev.br'
ESQUEMA = '''
CREATE TABLE IF NOT EXISTS clientes (
  id uuid PRIMARY KEY, email text NOT NULL UNIQUE, nome text NOT NULL, telefone text NOT NULL DEFAULT '', senha text NOT NULL, versao int NOT NULL DEFAULT 1,
  perfil jsonb NOT NULL DEFAULT '{}', agenda uuid NOT NULL DEFAULT gen_random_uuid(), avisado timestamptz NOT NULL DEFAULT now(),
  teste boolean NOT NULL DEFAULT false, origem text NOT NULL DEFAULT '', criado timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS assinaturas (
  cliente uuid PRIMARY KEY REFERENCES clientes ON DELETE CASCADE, plano text NOT NULL, situacao text NOT NULL, valida_ate date,
  externo text UNIQUE, link text, criado timestamptz NOT NULL DEFAULT now(), mudado timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS pagamentos (
  id text PRIMARY KEY, cliente uuid REFERENCES clientes ON DELETE SET NULL, plano text NOT NULL, centavos int NOT NULL,
  modo text NOT NULL, estornado boolean NOT NULL DEFAULT false, criado timestamptz NOT NULL DEFAULT now());
-- Até quando este pagamento vale: a devolução de um não apaga o período do outro.
ALTER TABLE pagamentos ADD COLUMN IF NOT EXISTS ate date;
CREATE TABLE IF NOT EXISTS compras (
  id text PRIMARY KEY, cnpj text NOT NULL, ano int, sequencial int, orgao text NOT NULL, unidade text NOT NULL, uf text NOT NULL, municipio text NOT NULL, modalidade text NOT NULL,
  srp boolean NOT NULL, objeto text NOT NULL, complemento text NOT NULL, situacao text NOT NULL, publicada timestamp, abertura timestamp, encerramento timestamp,
  criado timestamptz NOT NULL DEFAULT now(), visto timestamptz NOT NULL DEFAULT now());
CREATE INDEX IF NOT EXISTS compras_encerramento ON compras (encerramento);
CREATE TABLE IF NOT EXISTS itens (
  id text PRIMARY KEY, compra text NOT NULL REFERENCES compras ON DELETE CASCADE, numero int NOT NULL, categoria text NOT NULL, servico boolean NOT NULL, descricao text NOT NULL, catalogo text NOT NULL,
  quantidade float NOT NULL, unidade text NOT NULL, unitario bigint, total bigint, exclusivo boolean NOT NULL);
CREATE INDEX IF NOT EXISTS itens_compra ON itens (compra);
CREATE TABLE IF NOT EXISTS precos (
  item text PRIMARY KEY, compra text NOT NULL, catalogo text NOT NULL, unitario bigint NOT NULL, quantidade float NOT NULL, data date NOT NULL);
CREATE INDEX IF NOT EXISTS precos_catalogo ON precos (catalogo);
-- Texto oficial de cada código de material, para as páginas de preço.
CREATE TABLE IF NOT EXISTS catalogo (codigo text PRIMARY KEY, classe int NOT NULL, descricao text NOT NULL, criado timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS marcas (
  cliente uuid REFERENCES clientes ON DELETE CASCADE, compra text REFERENCES compras ON DELETE CASCADE, estado text NOT NULL CHECK (estado IN ('salva', 'descartada')), nota text NOT NULL DEFAULT '',
  criado timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (cliente, compra));
-- Categorias reconhecidas no texto do objeto: valem enquanto a compra não tem item com código de TI.
ALTER TABLE compras ADD COLUMN IF NOT EXISTS pelo_texto text[];
-- Compras de estados e municípios, vindas do PNCP: quem publicou, onde é a disputa e o valor da compra inteira.
ALTER TABLE compras ADD COLUMN IF NOT EXISTS fonte text NOT NULL DEFAULT '';
ALTER TABLE compras ADD COLUMN IF NOT EXISTS link text NOT NULL DEFAULT '';
ALTER TABLE compras ADD COLUMN IF NOT EXISTS estimado bigint;
-- Itens das compras do PNCP, como vieram. Vazio (NULL) quer dizer que ainda não foram buscados.
ALTER TABLE compras ADD COLUMN IF NOT EXISTS itens jsonb;
-- Quando os itens chegaram depois da compra: o aviso diário conta como novidade o que só combina por eles.
ALTER TABLE compras ADD COLUMN IF NOT EXISTS itens_em timestamptz;
CREATE INDEX IF NOT EXISTS compras_cnpj ON compras (cnpj);
-- Dia do último resumo enviado.
ALTER TABLE clientes ADD COLUMN IF NOT EXISTS resumido date;
-- E-mail: só quem confirmou o endereço recebe o resumo. As duas últimas datas limitam quantas mensagens saem para o mesmo endereço.
ALTER TABLE clientes ADD COLUMN IF NOT EXISTS confirmado timestamptz;
ALTER TABLE clientes ADD COLUMN IF NOT EXISTS por_email boolean NOT NULL DEFAULT true;
ALTER TABLE clientes ADD COLUMN IF NOT EXISTS pediu_confirmar timestamptz;
ALTER TABLE clientes ADD COLUMN IF NOT EXISTS pediu_senha timestamptz;
CREATE TABLE IF NOT EXISTS testes (marca text PRIMARY KEY, inicio timestamptz NOT NULL);
CREATE TABLE IF NOT EXISTS aparelhos (
  endereco text PRIMARY KEY, cliente uuid NOT NULL REFERENCES clientes ON DELETE CASCADE, chaves jsonb NOT NULL, criado timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS contatos (
  id bigserial PRIMARY KEY, nome text NOT NULL, contato text NOT NULL, mensagem text NOT NULL DEFAULT '',
  origem text NOT NULL DEFAULT '', teste boolean NOT NULL DEFAULT false, resolvido boolean NOT NULL DEFAULT false, criado timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS tarefas (
  id bigserial PRIMARY KEY, chave text NOT NULL UNIQUE, titulo text NOT NULL, contato text NOT NULL, texto text NOT NULL,
  feita boolean NOT NULL DEFAULT false, criado timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS visitas (
  dia date NOT NULL, pagina text NOT NULL, origem text NOT NULL, n int NOT NULL DEFAULT 1, PRIMARY KEY (dia, pagina, origem));
CREATE TABLE IF NOT EXISTS eventos (
  id bigserial PRIMARY KEY, criado timestamptz NOT NULL DEFAULT now(), tipo text NOT NULL, dados jsonb NOT NULL);
-- Um preço só se compara com outro da mesma unidade. Ao criar a coluna, a próxima coleta busca os preços de novo.
DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'precos' AND column_name = 'unidade') THEN
    ALTER TABLE precos ADD COLUMN unidade text;
    UPDATE eventos SET tipo = 'precos-sem-unidade' WHERE tipo = 'precos';
  END IF;
END $$;
'''


def embaralhar(senha):
    sal = os.urandom(16)
    return f"{sal.hex()}${hashlib.scrypt(senha.encode(), salt=sal, n=2**14, r=8, p=1).hex()}"


def senha_confere(senha, guardada):
    sal, _, certo = guardada.partition('$')
    return hmac.compare_digest(hashlib.scrypt(senha.encode(), salt=bytes.fromhex(sal), n=2**14, r=8, p=1).hex(), certo)


def _texto_json(v):
    """O PostgreSQL não guarda o caractere nulo. Só ele sai: um texto que cite \\u0000 continua inteiro."""
    return re.sub(r'(?<!\\)((?:\\\\)*)\\u0000', r'\1', json.dumps(v, ensure_ascii=False))


async def _json(con):
    await con.set_type_codec('jsonb', encoder=_texto_json, decoder=json.loads, schema='pg_catalog')


async def abrir():
    pool = await asyncpg.create_pool(os.environ['DATABASE_URL'], min_size=1, max_size=8, init=_json)
    async with pool.acquire() as c, c.transaction():
        await c.execute(ESQUEMA)
        await c.execute('INSERT INTO clientes (id, email, nome, senha, teste) VALUES ($1, $2, $3, $4, true) ON CONFLICT DO NOTHING',
                        ADMIN, EMAIL_ADMIN, 'Administrador', embaralhar(os.environ['ACESSO_SENHA']))
    return pool

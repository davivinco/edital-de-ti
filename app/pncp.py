"""Traz as licitações de TI de estados e municípios pela API pública de consulta do PNCP.
O que está no Compras.gov.br fica com coleta.py, que tem os itens. Aqui a compra entra pelo texto do objeto.
A API limita o ritmo: uma consulta por vez, devagar. Se ela recusar, a coleta para e tenta em outra hora."""
import asyncio
import datetime as dt
import logging
import re
from urllib.parse import urlsplit

import httpx

from .coleta import _centavos, _hora
from .objeto import categorias

log = logging.getLogger('edital')
API = 'https://pncp.gov.br/api/consulta/v1/contratacoes/proposta'
ITENS = 'https://pncp.gov.br/api/pncp/v1/orgaos/{}/compras/{}/{}/itens'
QUEM = {'User-Agent': 'EditalDeTI/1.0 (dados abertos)'}
MODALIDADES = (6, 8, 4, 7, 5)  # pregão, dispensa e concorrência
PAUSA, ESPERAS, PRAZO = 12, (120, 300, 600), 90  # segundos, segundos, dias
PORTAIS = {'ECustomize Consultoria em Software S.A': 'Portal de Compras Públicas', 'BLL Compras': 'BLL', 'Licitanet Licitações Eletrônicas LTDA': 'Licitanet', 'Licitações-E BB': 'Licitações-e',
           'Bolsa Nacional De Compras - BNC': 'BNC', 'Novo BBMNET Licitações': 'BBMNET', 'Licitar Digital - Plataforma de Licitações Online': 'Licitar Digital'}


class Recusou(Exception):
    pass


async def _pagina(c, modalidade, n, fim):
    for espera in (*ESPERAS, 0):
        try:
            r = await c.get(API, params={'dataFinal': fim, 'codigoModalidadeContratacao': modalidade, 'pagina': n, 'tamanhoPagina': 50})
            if r.status_code == 204:
                return {}
            if r.status_code in (401, 403):
                raise Recusou(r.status_code)
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError) as e:
            log.info('pncp %s/%s: %s', modalidade, n, getattr(getattr(e, 'response', None), 'status_code', type(e).__name__))
            await asyncio.sleep(espera)
    return None


def _endereco(v):
    try:
        u = urlsplit((v or '').strip())
    except ValueError:
        return ''
    return u.geturl()[:500] if u.scheme in ('http', 'https') and '.' in (u.hostname or '') else ''


def ler(x):
    """Uma compra da API vira uma linha da tabela. None quando não interessa."""
    objeto = re.sub(r'^\s*\[[^\]]{3,40}\]\s*-?\s*', '', ' '.join((x.get('objetoCompra') or '').split()))
    cats, orgao, u = categorias(objeto), x['orgaoEntidade'], x.get('unidadeOrgao') or {}
    if x.get('usuarioNome') == 'Compras.gov.br' or not cats or not orgao['cnpj'].isdigit():
        return None
    total = _centavos(x.get('valorTotalEstimado'))
    return (f"{orgao['cnpj']}{x['anoCompra']}{x['sequencialCompra']:06d}", orgao['cnpj'], x['anoCompra'], x['sequencialCompra'], orgao['razaoSocial'] or '', u.get('nomeUnidade') or '', u.get('ufSigla') or '', u.get('municipioNome') or '',
            x.get('modalidadeNome') or '', bool(x.get('srp')), objeto[:3000], (x.get('informacaoComplementar') or '')[:3000], x.get('situacaoCompraNome') or '', _hora(x.get('dataPublicacaoPncp')), _hora(x.get('dataAberturaProposta')),
            _hora(x.get('dataEncerramentoProposta')), cats, PORTAIS.get(x['usuarioNome'], x['usuarioNome'] or 'PNCP')[:120], _endereco(x.get('linkSistemaOrigem')), total if total and total >= 10000 else None)


async def guardar(b, linhas):
    """Devolve quantas são novas. A mesma compra publicada por dois sistemas entra uma vez só."""
    novas = 0
    for v in linhas:
        novas += bool(await b.fetchval('''INSERT INTO compras (id, cnpj, ano, sequencial, orgao, unidade, uf, municipio, modalidade, srp, objeto, complemento, situacao, publicada, abertura, encerramento, pelo_texto, fonte, link, estimado)
 SELECT $1::text,$2::text,$3::int,$4::int,$5,$6,$7,$8,$9,$10,$11::text,$12,$13,$14,$15,$16::timestamp,$17,$18,$19,$20 WHERE NOT EXISTS (SELECT 1 FROM compras o WHERE o.cnpj = $2 AND o.id <> $1 AND (o.fonte = '' OR o.pelo_texto IS NOT NULL)
  AND (o.ano = $3 AND o.sequencial = $4 OR left(lower(o.objeto), 100) = left(lower($11), 100) AND (o.encerramento = $16 OR o.fonte <> $18 AND abs(extract(epoch FROM o.encerramento - $16)) < 6 * 86400)))
 ON CONFLICT (id) DO UPDATE SET objeto = $11, complemento = $12, situacao = $13, abertura = $15, encerramento = $16, pelo_texto = $17, fonte = $18, link = $19, estimado = $20, visto = now() RETURNING xmax = 0''', *v))
    return novas


async def rever(b):
    """Aplica as regras atuais ao que já está guardado. Compra salva por algum cliente fica, mesmo que saia do filtro."""
    rs = await b.fetch('SELECT id, objeto, pelo_texto, fonte FROM compras c WHERE pelo_texto IS NOT NULL AND NOT EXISTS (SELECT 1 FROM marcas m WHERE m.compra = c.id)')
    novo = [(r['id'], categorias(r['objeto']) or None, r['pelo_texto'], r['fonte']) for r in rs]
    await b.executemany('UPDATE compras SET pelo_texto = $2 WHERE id = $1', [(i, c) for i, c, antes, _ in novo if c != antes])
    # A mesma compra em dois sistemas: fica a que aponta para o portal da disputa.
    portais = [*PORTAIS.values(), 'BLL', 'Licitanet']
    dobradas = await b.fetch('''SELECT a.id FROM compras a JOIN compras o ON o.cnpj = a.cnpj AND o.id <> a.id AND left(lower(o.objeto), 100) = left(lower(a.objeto), 100) AND o.fonte <> a.fonte
 AND abs(extract(epoch FROM o.encerramento - a.encerramento)) < 6 * 86400 WHERE a.fonte <> '' AND a.pelo_texto IS NOT NULL AND (o.fonte = '' OR (o.fonte = ANY ($1), a.id) > (a.fonte = ANY ($1), o.id)) AND NOT EXISTS (SELECT 1 FROM marcas m WHERE m.compra = a.id)''', portais)
    await b.execute('UPDATE compras SET pelo_texto = NULL WHERE id = ANY ($1)', [r['id'] for r in dobradas])
    r = {'fora': sum(c is None for _, c, _, _ in novo), 'dobradas': len({r['id'] for r in dobradas})}
    log.info('pncp revisto: %s', r)
    return r


def _arrumado(t):
    """Tira o hífen de quebra de linha que chega estragado e a descrição colada duas vezes."""
    t = ' '.join(re.sub('Â¬|¬|\xad', '', t or '').split())
    m = re.fullmatch(r'(.{15,}?)[\s.;,-]*\1[\s.;,-]*', t)
    return m[1] if m else t


def ler_itens(dados):
    itens = []
    for n, i in enumerate(dados, 1):
        t = _arrumado(i.get('descricao'))
        itens.append({'numero': i['numeroItem'] if 0 < (i.get('numeroItem') or 0) < 5000 else n, 'descricao': t[:5000], 'quantidade': float(i.get('quantidade') or 0), 'unidade': (i.get('unidadeMedida') or '')[:30], 'unitario': None if i.get('orcamentoSigiloso') else _centavos(i.get('valorUnitarioEstimado')) or None,
                      'total': None if i.get('orcamentoSigiloso') else _centavos(i.get('valorTotal')) or None, 'ti': bool(categorias(t)), 'exclusivo': i.get('tipoBeneficio') == 1})
    return itens


async def buscar_itens(b):
    """Busca os itens das compras abertas, primeiro as que encerram antes. Um pedido por vez, no mesmo ritmo."""
    r = {'lidas': 0, 'sem': 0, 'erros': 0}
    async with httpx.AsyncClient(timeout=60, headers=QUEM) as c:
        for x in await b.fetch("SELECT id, cnpj, ano, sequencial FROM compras WHERE fonte <> '' AND itens IS NULL AND pelo_texto IS NOT NULL AND encerramento > now() AT TIME ZONE 'America/Sao_Paulo' ORDER BY encerramento"):
            try:
                q = await c.get(ITENS.format(x['cnpj'], x['ano'], x['sequencial']), params={'pagina': 1, 'tamanhoPagina': 200})
                if q.status_code in (401, 403):
                    raise Recusou(q.status_code)
                if q.status_code not in (204, 404):
                    q.raise_for_status()
                itens = ler_itens(q.json()) if q.status_code == 200 else []
                await b.execute('UPDATE compras SET itens = $2, itens_em = now() WHERE id = $1', x['id'], itens)
                r['lidas' if itens else 'sem'] += 1
            except Recusou as e:
                log.warning('pncp recusou os itens: %s', e)
                r['erros'] += 1
                break
            except (httpx.HTTPError, ValueError, TypeError, AttributeError, KeyError) as e:
                r['erros'] += 1
                log.info('pncp itens %s: %s', x['id'], getattr(getattr(e, 'response', None), 'status_code', type(e).__name__))
                if r['erros'] == 5:
                    break
                await asyncio.sleep(ESPERAS[0])
            await asyncio.sleep(PAUSA)
    log.info('pncp itens: %s', r)
    return r


async def varrer(b, hoje):
    fim, r = (hoje + dt.timedelta(days=PRAZO)).strftime('%Y%m%d'), {'paginas': 0, 'lidas': 0, 'ti': 0, 'novas': 0, 'erros': 0}
    # Se o serviço reiniciou no meio, continua de onde parou.
    passo = await b.fetchval("SELECT dados FROM eventos WHERE tipo = 'pncp-passo' AND criado > now() - interval '3 hours' AND id > coalesce((SELECT max(id) FROM eventos WHERE tipo = 'pncp'), 0) ORDER BY id DESC LIMIT 1")
    comeco = (MODALIDADES.index(passo['modalidade']), passo['pagina']) if passo else (0, 1)
    r.update((passo or {}).get('r') or {})
    async with httpx.AsyncClient(timeout=90, headers=QUEM) as c:
        try:
            for m in MODALIDADES[comeco[0]:]:
                n = total = comeco[1] if m == MODALIDADES[comeco[0]] else 1
                while n <= total and r['erros'] < 5:
                    d = await _pagina(c, m, n, fim)
                    if d is None:
                        r['erros'] += 1
                    else:
                        total, dados = d.get('totalPaginas') or 0, d.get('data') or []
                        linhas = [v for v in map(ler, dados) if v]
                        r['novas'] += await guardar(b, linhas)
                        r['paginas'] += 1
                        r['lidas'] += len(dados)
                        r['ti'] += len(linhas)
                    n += 1
                    if n % 5 == 0:
                        await b.execute("INSERT INTO eventos (tipo, dados) VALUES ('pncp-passo', $1)", {'modalidade': m, 'pagina': n, 'r': r})
                    await asyncio.sleep(PAUSA)
        except Recusou as e:
            log.warning('pncp recusou: %s', e)
            r['erros'] += 1
    await b.execute("INSERT INTO eventos (tipo, dados) VALUES ('pncp', $1)", r)
    await b.execute("DELETE FROM eventos WHERE tipo = 'pncp-passo'")
    log.info('pncp: %s', r)
    return r

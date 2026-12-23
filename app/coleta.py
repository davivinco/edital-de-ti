"""Traz as compras de TI da API oficial de dados abertos do Compras.gov.br. O que é TI vem do catálogo oficial.
A fonte às vezes publica os itens dias depois da compra: até lá, e quando o código escapa, vale o texto do objeto."""
import asyncio
import datetime as dt
import logging
import re

import httpx

from .objeto import categorias as pelo_texto

log = logging.getLogger('edital')
API = 'https://dadosabertos.compras.gov.br/'
ITENS, COMPRAS, CATALOGO = 'modulo-contratacoes/2_consultarItensContratacoes_PNCP_14133', 'modulo-contratacoes/1_consultarContratacoes_PNCP_14133', 'modulo-material/4_consultarItemMaterial'
MODALIDADES, JANELA = range(1, 15), 60  # dias de publicação revistos a cada coleta
PAUSA = .3  # segundos entre consultas: em rajada, a fonte recusa
# slug: (nome, classes de material, grupos de serviço)
CATEGORIAS = {
    'computadores': ('Computadores e notebooks', (7010, 7021, 7022), ()),
    'impressao': ('Impressoras e suprimentos', (7020, 7070, 7090), ()),
    'redes': ('Redes', (7050, 7080), ()),
    'armazenamento': ('Armazenamento', (7025, 7030), ()),
    'pecas-e-perifericos': ('Peças e periféricos', (7005, 7015, 7035, 7040, 7042, 7045, 7060, 7095, 7099), ()),
    'telefonia-e-radio': ('Telefonia e rádio', (5805, 5895), (141,)),
    'software-e-licencas': ('Software e licenças', (), (111, 112, 113, 114, 115, 116, 117, 182)),
    'nuvem-e-saas': ('Nuvem e SaaS', (), (131, 163)),
    'links-de-internet': ('Links de internet', (), (142, 842)),
    'suporte-e-infraestrutura': ('Suporte e infraestrutura', (), (161, 162, 164, 165, 166, 168, 171, 172, 173, 174, 800)),
}
# O catálogo põe alguns itens de saúde e engenharia dentro das classes de TI.
FORA = re.compile(r'raio.?x|odontol|m[eé]dico|hospitalar|ultrassom|braille|ar.condicionado|mestre de cerim|bucha fixa|fotovoltaic|teleprompter', re.I)
FONTES = [('M', 'codigoClasse', c, k) for k, v in CATEGORIAS.items() for c in v[1]] + [('S', 'codigoGrupo', g, k) for k, v in CATEGORIAS.items() for g in v[2]]


async def _pedir(c, trava, caminho, **p):
    erro = None
    for espera in (3, 15, 40):
        try:
            async with trava:
                r = await c.get(API + caminho, params=p)
                await asyncio.sleep(PAUSA)
            r.raise_for_status()
            return r.json()
        except (httpx.HTTPError, ValueError) as e:
            erro = e
            await asyncio.sleep(espera)
    raise RuntimeError(f'Compras.gov.br {caminho}: {getattr(getattr(erro, "response", None), "status_code", type(erro).__name__)}')


def _centavos(v):
    return round(float(v) * 100) if v else None


def _hora(v):
    return dt.datetime.fromisoformat(v[:19]) if v else None


async def _itens(c, trava, fonte, ini, fim, **extra):
    tipo, filtro, codigo, categoria = fonte
    pagina, r = 1, []
    while True:
        d = await _pedir(c, trava, ITENS, pagina=pagina, tamanhoPagina=500, dataInclusaoPncpInicial=ini, dataInclusaoPncpFinal=fim, materialOuServico=tipo, **{filtro: codigo}, **extra)
        r += [(categoria, i) for i in d.get('resultado') or [] if not FORA.search(i.get('descricaoResumida') or '')]
        if pagina >= (d.get('totalPaginas') or 0):
            return r
        pagina += 1


async def _guardar_itens(b, itens):
    await b.execute('UPDATE compras c SET itens_em = now() WHERE id = ANY ($1) AND NOT EXISTS (SELECT 1 FROM itens i WHERE i.compra = c.id)', list({i['idCompra'] for _, i in itens if i.get('idCompra')}))
    await b.executemany('INSERT INTO itens (id, compra, numero, categoria, servico, descricao, catalogo, quantidade, unidade, unitario, total, exclusivo) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12)'
                        ' ON CONFLICT (id) DO UPDATE SET descricao = $6, quantidade = $8, unitario = $10, total = $11, exclusivo = $12', [
                            (i['idCompraItem'], i['idCompra'], i['numeroItemCompra'] or i['numeroItemPncp'] or 0, k, i['materialOuServico'] == 'S', (i['descricaoResumida'] or '')[:5000], str(i['codItemCatalogo'] or ''),
                             float(i['quantidade'] or 0), (i['unidadeMedida'] or '')[:60], None if i['orcamentoSigiloso'] else _centavos(i['valorUnitarioEstimado']), None if i['orcamentoSigiloso'] else _centavos(i['valorTotal']),
                             i['tipoBeneficio'] == '1') for k, i in itens if i.get('idCompra')])


async def _compras(c, trava, modalidade, ini, fim, quero):
    pagina, r = 1, []
    while True:
        d = await _pedir(c, trava, COMPRAS, pagina=pagina, tamanhoPagina=500, dataPublicacaoPncpInicial=ini, dataPublicacaoPncpFinal=fim, codigoModalidade=modalidade)
        for i in d.get('resultado') or []:
            i['pelo_texto'] = pelo_texto(i.get('objetoCompra') or '')
            if i['idCompra'] in quero or i['pelo_texto'] and (i.get('dataEncerramentoPropostaPncp') or '')[:10] >= fim:
                r.append(i)
        if pagina >= (d.get('totalPaginas') or 0):
            return r
        pagina += 1


async def _guardar_compras(b, compras):
    await b.executemany('INSERT INTO compras (id, cnpj, ano, sequencial, orgao, unidade, uf, municipio, modalidade, srp, objeto, complemento, situacao, publicada, abertura, encerramento, pelo_texto) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13,$14,$15,$16,$17)'
                        ' ON CONFLICT (id) DO UPDATE SET objeto = $11, complemento = $12, situacao = $13, abertura = $15, encerramento = $16, pelo_texto = $17, visto = now()', [
                            (d['idCompra'], d['orgaoEntidadeCnpj'], d['anoCompraPncp'], d['sequencialCompraPncp'], d['orgaoEntidadeRazaoSocial'] or '', d['unidadeOrgaoNomeUnidade'] or '', d['unidadeOrgaoUfSigla'] or '', d['unidadeOrgaoMunicipioNome'] or '',
                             d['modalidadeNome'] or '', bool(d['srp']), (d['objetoCompra'] or '')[:3000], (d['informacaoComplementar'] or '')[:3000], 'Excluída' if d['contratacaoExcluida'] else d['situacaoCompraNomePncp'] or '',
                             _hora(d['dataPublicacaoPncp']), _hora(d['dataAberturaPropostaPncp']), _hora(d['dataEncerramentoPropostaPncp']), d['pelo_texto'] or None) for d in compras])


async def _catalogo(b, c, trava):
    """Descrição oficial dos códigos que têm preços bastantes para uma página. Uma falha aqui só adia a página."""
    for r in await b.fetch('SELECT catalogo FROM precos GROUP BY catalogo HAVING count(*) >= 3 AND NOT EXISTS (SELECT 1 FROM catalogo k WHERE k.codigo = catalogo) ORDER BY count(*) DESC LIMIT 700'):
        try:
            d = (await _pedir(c, trava, CATALOGO, pagina=1, tamanhoPagina=10, codigoItem=r['catalogo'], bps='false')).get('resultado') or []
        except RuntimeError as e:
            log.warning('catálogo parou: %s', e)
            return
        if d:
            await b.execute('INSERT INTO catalogo (codigo, classe, descricao) VALUES ($1, $2, $3) ON CONFLICT DO NOTHING', r['catalogo'], d[0]['codigoClasse'], d[0]['descricaoItem'].strip())


async def _todas(tarefas):
    r = await asyncio.gather(*tarefas, return_exceptions=True)
    erros = [e for e in r if isinstance(e, BaseException)]
    for e in erros[:3]:
        log.warning('coleta parcial: %s', e or type(e).__name__)
    return [x for x in r if not isinstance(x, BaseException)], len(erros)


async def coletar(b, hoje, dias=None):
    """Itens novos, dados de cada compra, situação das que estão abertas e preços vencedores."""
    ultima = await b.fetchval("SELECT max(criado) FROM eventos WHERE tipo = 'coleta' AND (dados->>'erros')::int = 0")
    # A fonte chega a atrasar os itens em vários dias: a janela parte do último item que veio, não da última consulta.
    item = await b.fetchval('SELECT max(c.publicada) FROM compras c WHERE EXISTS (SELECT 1 FROM itens i WHERE i.compra = c.id)')
    dias = dias or (min(max(15, (hoje - ultima.date()).days + 3, (hoje - item.date()).days + 5), JANELA) if ultima and item else JANELA)
    ini, trava, erros = (hoje - dt.timedelta(days=dias)).isoformat(), asyncio.Semaphore(1), 0
    fim = (hoje + dt.timedelta(days=1)).isoformat()  # a fonte não inclui a data final
    async with httpx.AsyncClient(timeout=60, headers={'User-Agent': 'edital-de-ti'}) as c:
        listas, e = await _todas(_itens(c, trava, f, ini, fim) for f in FONTES)
        erros += e
        itens = [i for l in listas for i in l]
        # A compra precisa existir antes do item. A mesma consulta traz as novas e atualiza prazo e situação das antigas.
        ha = {r['id'] for r in await b.fetch("SELECT id FROM compras WHERE fonte = ''")}
        ids = {i['idCompra'] for _, i in itens if i.get('idCompra')}
        # Entram também as abertas que o texto do objeto diz serem de TI.
        listas, e = await _todas(_compras(c, trava, m, (hoje - dt.timedelta(days=JANELA)).isoformat(), fim, ids | ha) for m in MODALIDADES)
        erros += e
        compras = [d for l in listas for d in l]
        await _guardar_compras(b, compras)
        achadas = ha | {d['idCompra'] for d in compras}
        await _guardar_itens(b, [i for i in itens if i[1].get('idCompra') in achadas])
        # Preço vencedor: só material, em que o código do catálogo descreve o mesmo produto.
        velho = await b.fetchval("SELECT max(criado) FROM eventos WHERE tipo = 'precos'")
        if not velho or velho.date() < hoje:
            listas, e = await _todas(_itens(c, trava, f, (hoje - dt.timedelta(days=180)).isoformat(), fim, temResultado='true') for f in FONTES if f[0] == 'M')
            erros += e
            precos = [(i['idCompraItem'], i['idCompra'], str(i['codItemCatalogo']), _centavos(i['valorUnitarioResultado']), float(i['quantidadeResultado'] or i['quantidade'] or 0), _hora(i['dataResultado']).date(), (i['unidadeMedida'] or '')[:60])
                      for l in listas for _, i in l if i.get('codItemCatalogo') and i.get('valorUnitarioResultado') and i.get('dataResultado')]
            await b.executemany('INSERT INTO precos (item, compra, catalogo, unitario, quantidade, data, unidade) VALUES ($1,$2,$3,$4,$5,$6,$7) ON CONFLICT (item) DO UPDATE SET unitario = $4, quantidade = $5, data = $6, unidade = $7', precos)
            await b.execute('DELETE FROM precos WHERE data < $1', hoje - dt.timedelta(days=200))
            if not e:  # com falha, a próxima coleta tenta de novo
                await b.execute("INSERT INTO eventos (tipo, dados) VALUES ('precos', $1)", {'n': len(precos)})
        await _catalogo(b, c, trava)
    r = {'itens': len(itens), 'compras_novas': len(achadas - ha), 'pelo_texto': len(achadas - ha - ids), 'revistas': len(compras), 'sem_dados': len(ids - achadas), 'erros': erros, 'dias': dias}
    await b.execute("INSERT INTO eventos (tipo, dados) VALUES ('coleta', $1)", r)
    log.info('coleta: %s', r)
    return r

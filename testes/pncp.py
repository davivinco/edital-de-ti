"""Confere a leitura e a gravação do PNCP. Roda no contêiner e desfaz tudo no fim."""
import asyncio
import copy

from app import banco, consulta, pncp

X = {'usuarioNome': 'BLL Compras', 'orgaoEntidade': {'cnpj': '00000000000191', 'razaoSocial': 'MUNICIPIO DE TESTE'}, 'unidadeOrgao': {'nomeUnidade': 'PREFEITURA', 'ufSigla': 'SC', 'municipioNome': 'Teste'},
     'anoCompra': 2026, 'sequencialCompra': 987654, 'modalidadeNome': 'Pregão - Eletrônico', 'srp': True, 'objetoCompra': '[LICITANET] - Aquisição de  notebooks e switches', 'situacaoCompraNome': 'Divulgada no PNCP',
     'dataPublicacaoPncp': '2026-12-20T10:00:00', 'dataAberturaProposta': '2026-12-20T10:00:00', 'dataEncerramentoProposta': '2099-01-10T09:00:00', 'valorTotalEstimado': 1234.56, 'linkSistemaOrigem': 'https://bll.org.br/x'}
falhas = 0


def ok(nome, certo, extra=''):
    global falhas
    falhas += not certo
    print('OK    ' if certo else 'FALHA ', nome, '' if certo else extra)


def com(**k):
    return {**copy.deepcopy(X), **k}


async def main():
    v = pncp.ler(X)
    ok('lê objeto, portal, valor e número', v[10] == 'Aquisição de notebooks e switches' and v[17] == 'BLL' and v[19] == 123456 and v[0] == '000000000001912026987654' and v[16] == ['computadores', 'redes'], v)
    ok('deixa de fora o que não é TI e o que já vem do Compras.gov.br', pncp.ler(com(objetoCompra='Merenda escolar')) is None and pncp.ler(com(usuarioNome='Compras.gov.br')) is None)
    ok('recusa link perigoso', all(pncp.ler(com(linkSistemaOrigem=l))[18] == '' for l in ('javascript:alert(1)', 'data:text/html,x', '', None, 'www.semprotocolo.com', 'http://[ruim')))
    ok('valor simbólico não aparece', pncp.ler(com(valorTotalEstimado=3.0))[19] is None and pncp.ler(com(valorTotalEstimado=None))[19] is None)
    b = await banco.abrir()
    async with b.acquire() as c:
        t = c.transaction()
        await t.start()
        ok('grava e depois só atualiza', await pncp.guardar(c, [v]) == 1 and await pncp.guardar(c, [pncp.ler(com(situacaoCompraNome='Suspensa'))]) == 0 and await c.fetchval('SELECT situacao FROM compras WHERE id = $1', v[0]) == 'Suspensa')
        ok('a mesma compra por outro sistema não repete', await pncp.guardar(c, [pncp.ler(com(sequencialCompra=987655, usuarioNome='IPM Sistemas', objetoCompra='Aquisição de notebooks e switches'))]) == 0 and await c.fetchval("SELECT count(*) FROM compras WHERE cnpj = '00000000000191' AND ano = 2026 AND sequencial > 900000") == 1)
        ok('outra compra do mesmo órgão entra', await pncp.guardar(c, [pncp.ler(com(sequencialCompra=987656, objetoCompra='Licença de software'))]) == 1)
        await pncp.guardar(c, [v])
        d = await consulta.uma(c, v[0])
        ok('a consulta traz portal, link e valor da compra', d['portal'] == 'BLL' and d['compras'] == 'https://bll.org.br/x' and d['estimado'] == 123456 and d['valor'] is None and d['pelo_objeto'], d)
        p = lambda **k: consulta.do_perfil(c, '00000000-0000-0000-0000-000000000009', {'categorias': ['redes'], 'ufs': ['SC'], **k})
        ok('a faixa de valor usa o valor da compra', any(x['id'] == v[0] for x in await p(minimo=100000)) and not any(x['id'] == v[0] for x in await p(minimo=200000)) and not any(x['id'] == v[0] for x in await p(maximo=100000)))
        it = pncp.ler_itens([{'numeroItem': 1, 'descricao': 'Cadeira  giratória', 'quantidade': 10, 'unidadeMedida': 'UN', 'valorUnitarioEstimado': 300.5, 'valorTotal': 3005, 'tipoBeneficio': 1, 'orcamentoSigiloso': False},
                             {'numeroItem': 8333729, 'descricao': 'Notebook 14"', 'quantidade': None, 'unidadeMedida': None, 'valorUnitarioEstimado': 9, 'valorTotal': 9, 'tipoBeneficio': 4, 'orcamentoSigiloso': True}])
        ok('lê os itens, marca os de TI e respeita o sigilo', it[0]['unitario'] == 30050 and not it[0]['ti'] and it[0]['exclusivo'] and it[1]['ti'] and it[1]['numero'] == 2 and it[1]['unitario'] is None, it)
        await c.execute("UPDATE compras SET itens = $2, itens_em = now(), criado = now() - interval '2 days' WHERE id = $1", v[0], it)
        q = {k: next((x['surgiu'] - x['criado'] for x in await p(so=[k]) if x['id'] == v[0]), None) for k in ('giratória', 'notebook')}
        ok('o que só combina pelos itens é novidade quando eles chegam', q['giratória'] and q['giratória'].days == 2 and q['notebook'] is not None and not q['notebook'], q)
        d = await consulta.uma(c, v[0])
        ok('limpa a descrição estragada', pncp._arrumado('Presta Â¬cao de servi\xadco continuo.Presta Â¬cao de servi\xadco continuo') == 'Presta cao de servico continuo' and pncp._arrumado('Notebook 14 polegadas, 16 GB') == 'Notebook 14 polegadas, 16 GB')
        ok('o título começa pelo que se compra', consulta.titulo('REGISTRO DE PREÇOS PARA FUTURA E EVENTUAL CONTRATAÇÃO DE EMPRESA ESPECIALIZADA PARA PRESTAÇÃO DE SERVIÇOS DE OUTSOURCING DE IMPRESSÃO') == 'Outsourcing de impressão' and consulta.titulo('Aquisição de SSD') == 'Aquisição de SSD', consulta.titulo('Aquisição de SSD'))
        ok('a cidade volta com acento', consulta._lugar('camara de sao joao', 'São João') == 'camara de São João')
        ok('os de TI vêm na frente', [i['ti'] for i in d['itens_todos']] == [True, False], d['itens_todos'])
        ok('por outro portal, com prazo um pouco diferente, também não repete', await pncp.guardar(c, [pncp.ler(com(sequencialCompra=987657, usuarioNome='Betha Sistemas', objetoCompra='Aquisição de notebooks e switches', dataEncerramentoProposta='2099-01-12T09:00:00'))]) == 0)
        ok('mesmo portal em outro prazo é outra compra', await pncp.guardar(c, [pncp.ler(com(sequencialCompra=987658, objetoCompra='Aquisição de notebooks e switches', dataEncerramentoProposta='2099-01-12T09:00:00'))]) == 1)
        await c.execute("UPDATE compras SET objeto = 'Merenda escolar' WHERE id = $1", v[0])
        await pncp.rever(c)
        ok('o que deixa de ser TI some', await consulta.uma(c, v[0]) is None)
        await t.rollback()
    await b.close()
    print('falhas:', falhas)

asyncio.run(main())
raise SystemExit(bool(falhas))

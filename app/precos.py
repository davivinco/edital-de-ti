"""Páginas públicas com o preço vencedor de cada produto do catálogo. Registra as rotas em paginas.rotas."""
import json

from fastapi import Request
from fastapi.responses import RedirectResponse

from . import consulta
from .coleta import CATEGORIAS
from .paginas import FECHO, ICONES, SITE, cartoes, corta, e, faixa, guardada, ic, moldura, pronta, reais, resposta, rotas

MATERIAIS = {k: v[0] for k, v in CATEGORIAS.items() if v[1]}
NOTA = 'Preços fechados nos últimos 180 dias em compras do Compras.gov.br. O código do catálogo descreve o tipo do produto, não a marca. Garantia, quantidade e frete também mudam o preço.'
por = lambda u: 'por ' + ('unidade' if not u or u == 'UNIDADE' else u.lower())


def lista(produtos, h='h3'):
    return '<ul class="compras">' + ''.join(f'''<li class="cartao"><span class="fichaic">{ic(ICONES[p['categoria']])}</span><div><{h}><a href="{p['caminho']}">{e(p['titulo'])}</a></{h}>
<div class="meta"><span>CATMAT {p['codigo']}</span><span>{p['n']} preços em {p['compras']} compras</span><span>metade entre {reais(p['baixo'])} e {reais(p['alto'])}</span></div></div><p class="v"><b>{reais(p['mediana'])}</b>{e(por(p['unidade']))}</p></li>''' for p in produtos) + '</ul>'


def procurar(q=''):
    return f'<form class="busca curta cartao" action="/precos" role="search"><label>Produto ou código CATMAT<input type="search" name="q" value="{e(q)}" maxlength="80" placeholder="Ex.: notebook, switch, 457752"></label><button class="botao">{ic("search")}Buscar preço</button></form>'


def lateral(cat=''):
    outras = ''.join(f'<a href="/precos/{k}">{v}</a>' for k, v in MATERIAIS.items() if k != cat)
    return f'''<aside class="lateral"><div class="cartao"><h2>O preço junto da licitação</h2><p>No painel, cada item de uma licitação aberta já vem com o preço vencedor do mesmo código.</p><a class="botao" href="/painel">Testar 7 dias grátis</a></div><div><h2>Por categoria</h2><nav class="atalhos" aria-label="Por categoria">{outras}</nav></div><div><h2>Antes do lance</h2><nav class="atalhos" aria-label="Antes do lance"><a href="/guias/preco-para-licitacao-de-ti">Como definir preço</a><a href="/guias/catmat-e-catser-de-ti">Códigos CATMAT de TI</a></nav></div></aside>'''


@rotas.api_route('/precos', methods=['GET', 'HEAD'])
@guardada
async def inicio(req: Request, q: str = ''):
    todos, q = await consulta.produtos(req.app.state.banco), ' '.join(q[:80].split())
    if q:
        palavras = consulta.simples(q).split()
        achados = [p for p in todos if all(w in p['busca'] for w in palavras)]
        miolo = f'<h2>{len(achados)} {"produto" if len(achados) == 1 else "produtos"} para “{e(q)}”</h2>' + (lista(achados[:60]) if achados else '<p>Nenhum produto com preços suficientes para uma referência. Tente uma palavra só, como “monitor”.</p>') + '<p><a href="/precos">Ver todos os produtos</a></p>'
    else:
        grupos = [(k, v, [p for p in todos if p['categoria'] == k]) for k, v in MATERIAIS.items()]
        miolo = ''.join(f'<h2>{v}</h2>{lista(g[:4])}' + (f'<p><a href="/precos/{k}">Ver {len(g)} preços de {v[0].lower() + v[1:]}</a></p>' if len(g) > 4 else '') for k, v, g in grupos if g)
    corpo = faixa('Preços vencedores de TI em licitações', f'Por quanto {len(todos)} produtos de tecnologia já foram fechados com o governo nos últimos 180 dias.', resto=procurar(q)) + f'<div class="miolo lista-pag"><section class="grupos">{miolo}<p class="nota">{NOTA}</p></section>{lateral()}</div>'
    return pronta(moldura('Preços vencedores de TI em licitações', f'Consulte por quanto {len(todos)} produtos de TI saíram em licitações: notebook, monitor, toner, SSD e mais. Dados oficiais, sem cadastro.', corpo, '/precos', indexar=not q and bool(todos)))


@rotas.api_route('/precos/{chave}', methods=['GET', 'HEAD'])
@guardada
async def por_chave(chave: str, req: Request):
    b = req.app.state.banco
    if chave in MATERIAIS:
        g, nome = [p for p in await consulta.produtos(b) if p['categoria'] == chave], MATERIAIS[chave]
        corpo = faixa(f'Preço de {nome[0].lower() + nome[1:]} em licitação', f'{len(g)} produtos com preço fechado em compras públicas dos últimos 180 dias.', volta=('/precos', 'Todos os preços')) + f'<div class="miolo lista-pag"><section class="grupos">{lista(g, 'h2')}<p class="nota">{NOTA}</p></section>{lateral(chave)}</div>'
        return pronta(moldura(f'Preço de {nome[0].lower() + nome[1:]} em licitação', f'Preço vencedor de {len(g)} produtos de {nome[0].lower() + nome[1:]} em compras do governo, com faixa e compras recentes.', corpo, f'/precos/{chave}', indexar=bool(g)))
    codigo = chave.split('-')[0]
    p = await consulta.produto(b, codigo) if codigo.isdigit() and len(codigo) < 10 else None
    if not p:
        return resposta('404', 404)
    if f'/precos/{chave}' != p['caminho']:
        return RedirectResponse(p['caminho'], 301)
    linhas = ''.join(f'''<tr><td>{v['data']:%d/%m/%Y}</td><td><a href="{e(v['endereco'])}" rel="noopener nofollow">{e(v['nome'])}</a>{f"<span>{e(v['quem'])}</span>" if v['quem'] else ''}</td><td class="n">{f"{v['quantidade']:,.0f}".replace(',', '.')}</td><td class="n">{reais(v['unitario'])}</td></tr>''' for v in p['vendas'])
    ficha = ''.join(f'<li><b>{e(k)}:</b> {e(v)}</li>' for k, v in p['atributos'])
    abertas = await consulta.abertas_com(b, codigo)
    cat = p['categoria']
    parecidos = [x for x in await consulta.produtos(b) if x['nome'] == p['nome'] and x['codigo'] != codigo][:4]
    trilha = json.dumps({'@context': 'https://schema.org', '@type': 'BreadcrumbList', 'itemListElement': [{'@type': 'ListItem', 'position': i, 'name': n, 'item': SITE + u} for i, (n, u) in enumerate((('Preços', '/precos'), (MATERIAIS[cat], f'/precos/{cat}'), (p['titulo'], p['caminho'])), 1)]}, ensure_ascii=False).replace('<', '\\u003c')
    corpo = faixa(e(p['titulo']), f'Preço vencedor em licitações, código CATMAT {codigo}.', volta=(f'/precos/{cat}', MATERIAIS[cat]), classe='compra') + f'''<div class="miolo leitura uma"><article class="prosa"><h2>Últimas compras</h2><div class="rola" role="group" aria-label="Tabela" tabindex="0"><table class="vendas"><thead><tr><th>Data</th><th>Compra</th><th class="n">Quantidade</th><th class="n">Preço unitário</th></tr></thead><tbody>{linhas}</tbody></table></div>
{f'<h2>Como o catálogo descreve</h2><ul>{ficha}</ul>' if ficha else ''}<h2>Como usar este preço</h2><p>A mediana é o preço do meio: metade das compras saiu por menos, metade por mais. Compare com o seu custo completo, com frete, imposto, garantia e o prazo até receber.</p><p>{NOTA}</p>
{f'<h2>Abertas agora com este código</h2>{cartoes(abertas)}' if abertas else ''}{f'<h2>Produtos parecidos</h2>{lista(parecidos)}' if parecidos else ''}</article>
<aside class="lateral"><div class="cartao"><div class="fatos"><div>Mediana {e(por(p['unidade']))}<b>{reais(p['mediana'])}</b></div><div>Metade dos preços ficou entre<b>{reais(p['baixo'])} e {reais(p['alto'])}</b></div><div>Amostra<b>{p['n']} {'preço' if p['n'] == 1 else 'preços'} em {p['compras']} {'compra' if p['compras'] == 1 else 'compras'}</b></div></div></div>
<div class="cartao destaque"><h2>Saiba quando abrir a próxima</h2><p>Um aviso por dia com as licitações de TI do seu estado e da sua faixa de valor, já com o preço vencedor ao lado. Sete dias grátis, sem cartão.</p><a class="botao" href="/painel">Testar 7 dias grátis</a></div></aside></div>'''
    return pronta(moldura(f"{corta(p['titulo'], 35)}: preço em licitação, CATMAT {codigo}", corta(f"{p['titulo']} (CATMAT {codigo}): mediana de {reais(p['mediana'])} em {p['n']} preços de licitação, metade entre {reais(p['baixo'])} e {reais(p['alto'])}.", 158), corpo + FECHO, p['caminho'], indexar=p['firme'],
                          extra=f'<script type="application/ld+json">{trilha}</script>'))

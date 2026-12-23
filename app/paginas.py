"""Páginas públicas. As listas saem do banco e ficam prontas por 5 minutos; o painel do cliente mora em tela/app.js."""
import asyncio
import contextlib
import datetime as dt
import functools
import html
import json
import os
import re
import time
from collections import Counter
from pathlib import Path
from urllib.parse import quote, urlencode

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response

from . import consulta, correio
from .coleta import CATEGORIAS
from .pagamento import MODO

TELA = Path(__file__).parent / 'tela'
SITE = os.environ.get('SITE', 'https://edital.vinco.dev.br')
OPERADOR = os.environ.get('OPERADOR', '')
VERSAO = str(int(max(f.stat().st_mtime for f in TELA.iterdir())))
INDEXNOW = 'c5a0e9d27b614e4f9d3a86f1b27c4e18'  # chave pública do IndexNow, só prova que o site é nosso
NOMES = dict(zip(consulta.UFS, ['Acre', 'Alagoas', 'Amapá', 'Amazonas', 'Bahia', 'Ceará', 'Distrito Federal', 'Espírito Santo', 'Goiás', 'Maranhão', 'Mato Grosso', 'Mato Grosso do Sul', 'Minas Gerais', 'Pará', 'Paraíba', 'Paraná', 'Pernambuco', 'Piauí',
                                'Rio de Janeiro', 'Rio Grande do Norte', 'Rio Grande do Sul', 'Rondônia', 'Roraima', 'Santa Catarina', 'São Paulo', 'Sergipe', 'Tocantins'], strict=True))
NO, NA = 'AC AP AM CE DF ES MA PA PR PI RJ RN RS TO'.split(), ('BA', 'PB')
rotas = APIRouter()
e = lambda v: html.escape(str(v or ''))


def reais(c):
    return 'sigiloso' if not c else 'R$ ' + f'{c / 100:,.2f}'.translate(str.maketrans(',.', '.,'))


def curto(c):
    m = c / 100
    return f'R$ {m / 1e9:.1f} bi'.replace('.', ',') if m >= 1e9 else f'R$ {m / 1e6:.0f} mi' if m >= 1e6 else f'R$ {m / 1e3:.0f} mil' if m >= 1e3 else f'R$ {m:.0f}'


def corta(t, n):
    t = ' '.join(t.split())
    return t if len(t) <= n else t[:n].rsplit(' ', 1)[0] + '…'


PAUSA = re.compile(r'[,;.](?=\s)|\s(?=(?:para atend|conforme|visando|destinad|mediante|inclu[ií]|compreend|contempl|a fim de|com o objetivo|com fornecimento|de acordo com|em atendimento|pelo per[ií]odo)\w*)', re.I)


def enxuto(t, n):
    """Título longo termina numa pausa da frase, em vez de ser cortado no meio. O texto inteiro está na página da compra."""
    t = ' '.join(t.split())
    if len(t) <= n:
        return t
    p = [m.start() for m in PAUSA.finditer(t[:n + 1]) if m.start() >= 45 and t[:m.start()].count('(') == t[:m.start()].count(')')]
    return t[:p[-1]].rstrip(' ,;:.–') if p else corta(t, n)


def numero(v):
    return f'{v:,.2f}'.rstrip('0').rstrip('.').replace(',', '_').replace('.', ',').replace('_', '.')


def ic(nome):
    return f'<svg class="ic" aria-hidden="true"><use href="/tela/icones.svg?{VERSAO}#{nome}"/></svg>'


ICONES = {'computadores': 'monitor', 'impressao': 'printer', 'redes': 'network', 'armazenamento': 'hard-drive', 'pecas-e-perifericos': 'keyboard', 'telefonia-e-radio': 'phone', 'software-e-licencas': 'key-round', 'nuvem-e-saas': 'cloud',
          'links-de-internet': 'link', 'suporte-e-infraestrutura': 'wrench'}
MENU = [('/licitacoes', 'Licitações abertas'), ('/precos', 'Preços vencedores'), ('/#como', 'Como funciona'), ('/#preco', 'Plano'), ('/guias', 'Guias')]


def moldura(titulo, descricao, corpo, caminho, app=False, extra='', indexar=True):
    links = ''.join(f'<a href="{u}"{" aria-current=page" if u == caminho or (u == "/licitacoes" and caminho.startswith("/licitac")) or (u == "/precos" and caminho.startswith("/precos")) else ""}>{n}</a>' for u, n in MENU)
    marca = f'<a class="marca" href="/"><img src="/tela/icone.svg?{VERSAO}" width="32" height="32" alt="">Edital de TI</a>'
    rodape = '' if app else f'''<footer class="pe"><div class="miolo"><div class="colunas"><div>{marca}<p>Licitações de tecnologia do governo federal, de estados e de prefeituras, com valor, prazo e o preço que já venceu.</p></div>
<div><h2>Licitações</h2><ul>{"".join(f'<li><a href="/licitacoes/{k}">{CATEGORIAS[k][0]}</a></li>' for k in ("computadores", "redes", "software-e-licencas", "nuvem-e-saas", "suporte-e-infraestrutura"))}</ul></div>
<div><h2>Ajuda</h2><ul><li><a href="/precos">Preços vencedores</a></li><li><a href="/panorama">Panorama</a></li><li><a href="/guias">Guias</a></li><li><a href="/suporte">Suporte</a></li><li><a href="/termos">Termos de uso</a></li><li><a href="/privacidade">Privacidade</a></li></ul></div>
<div><h2>Guias mais úteis</h2><ul><li><a href="/guias/como-vender-ti-para-o-governo">Como vender TI para o governo</a></li><li><a href="/guias/dispensa-eletronica-de-ti">Dispensa eletrônica</a></li><li><a href="/guias/preco-para-licitacao-de-ti">Como definir preço</a></li></ul></div></div>
<p class="nota">Edital de TI é um produto da Vinco. Não é um site do governo. Os dados são públicos e vêm das APIs abertas do Compras.gov.br e do PNCP. {e(OPERADOR)}</p></div></footer>'''
    topo = f'<header class="topo"><div class="miolo">{marca}<nav id="menu" aria-label="Painel"></nav><div class="fimtopo" id="fimtopo"></div></div></header>' if app else f'''<header class="topo"><div class="miolo">{marca}<nav aria-label="Principal">{links}</nav><div class="fimtopo"><a class="entrar some" href="/painel?entrar">Entrar</a><a class="botao" href="/painel">Testar grátis</a><details class="mais"><summary aria-label="Menu">{ic("menu")}</summary><div>{links}<a href="/painel?entrar">Entrar</a></div></details></div></div></header>'''
    return f'''<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(titulo)}</title><meta name="description" content="{e(descricao)}">{'' if indexar and not app else '<meta name="robots" content="noindex">'}
<link rel="canonical" href="{SITE}{caminho}"><meta property="og:title" content="{e(titulo)}"><meta property="og:description" content="{e(descricao)}"><meta property="og:type" content="website"><meta property="og:url" content="{SITE}{caminho}"><meta property="og:image" content="{SITE}/tela/capa.png?{VERSAO}"><meta property="og:locale" content="pt_BR">
<link rel="icon" href="/tela/icone.svg?{VERSAO}"><link rel="apple-touch-icon" href="/tela/icone.png?{VERSAO}"><link rel="manifest" href="/app.webmanifest"><link rel="preload" href="/tela/onest.woff2" as="font" type="font/woff2" crossorigin><link rel="stylesheet" href="/tela/estilo.css?{VERSAO}">{extra}</head>
<body{" class=app" if app else ""}><a class="pular" href="#conteudo">Ir para o conteúdo</a>{topo}<main id="conteudo">{corpo}</main>{rodape}<script src="/tela/{'app' if app else 'site'}.js?{VERSAO}" defer></script></body></html>'''


def faixa(titulo, texto='', volta=None, resto='', classe=''):
    v = f'<a class="volta" href="{volta[0]}">{ic("arrow-right")}{volta[1]}</a>' if volta else ''
    return f'<header class="faixa {classe}"><div class="miolo">{v}<h1>{titulo}</h1>{texto and f"<p>{texto}</p>"}{resto}</div></header>'


FECHO = '<section class="secao"><div class="miolo"><div class="fecho"><div><h2>Só TI, todo dia às 7h</h2><p>Monte o perfil e veja na hora o que já está aberto para a sua empresa.</p></div><a class="botao grande claro" href="/painel">Testar 7 dias grátis</a></div></div></section>'


SELO = '<span class="selo" title="Reconhecida pelo texto do objeto. Confira os itens no edital.">Pelo objeto</span>'


def valor(c):
    if c['valor']:
        return f"<b>{reais(c['valor'])}</b>em itens de TI"
    if c['estimado']:
        return f"<b>{reais(c['estimado'])}</b>valor da compra"
    return '<b>Ver edital</b>valor não separado' if c['pelo_objeto'] else '<b>Sigiloso</b>orçamento'


def cartoes(lista, h='h3'):
    def um(c):
        cats = c['categorias'] or ['']
        return f'''<li class="cartao"><span class="fichaic">{ic(ICONES.get(cats[0], "files"))}</span><div><{h}><a href="/licitacao/{e(c['id'])}">{e(enxuto(c['titulo'], 190))}</a></{h}><p class="orgao">{e(c['quem'])}</p>
<div class="meta"><span>{ic("map-pin")}{e(c['municipio'])}/{e(c['uf'])}</span><span>{ic("landmark")}{e(c['modalidade'])}</span><span>{ic("calendar-clock")}Propostas até {c['encerramento']:%d/%m/%Y}</span>{SELO if c['pelo_objeto'] else ''}</div></div><p class="v">{valor(c)}</p></li>'''
    return '<ul class="compras">' + ''.join(um(c) for c in lista) + '</ul>'


def busca(cat='', uf='', cidade='', ordem='', cidades=None, dispensa=False):
    op = lambda itens, atual: ''.join(f'<option value="{k}"{" selected" if k == atual else ""}>{e(v)}</option>' for k, v in itens)
    filtros = '' if cidades is None else f'''<label>Cidade<input name="cidade" list="cidades" value="{e(cidade)}" maxlength="80" placeholder="Todas" autocomplete="off"></label><datalist id="cidades">{''.join(f'<option value="{e(x)}">' for x in cidades)}</datalist><label>Ordem<select name="ordem">{op(consulta.ORDENS.items(), ordem)}</select></label>{'<input type="hidden" name="dispensa" value="1">' if dispensa else ''}'''
    return f'''<form class="busca cartao{'' if cidades is None else ' completa'}" action="/licitacoes" aria-label="Ver licitações abertas"><label>O que você vende<select name="categoria"><option value="">Tudo de TI</option>{op(((k, v[0]) for k, v in CATEGORIAS.items()), cat)}</select></label><label>{'Onde' if cidades is None else 'Estado'}<select name="uf"><option value="">Brasil todo</option>{op(NOMES.items(), uf)}</select></label>{filtros}<button class="botao">{ic("search")}{"Ver abertas" if cidades is None else "Filtrar"}</button></form>'''


PERGUNTAS = [
    ('De onde vêm as licitações?', 'De duas fontes oficiais. O Compras.gov.br traz as compras federais e parte das estaduais e municipais, com itens e preços. O PNCP, o portal nacional, traz as de prefeituras e estados que disputam em outros sistemas, como BLL, BNC, Licitanet, Licitações-e e Portal de Compras Públicas. Nessas, mostramos o objeto, os itens com preço estimado, o prazo e o link da disputa.'),
    ('Como vocês sabem o que é TI?', 'Pelo código que o próprio órgão dá a cada item no catálogo oficial de materiais e serviços. Não é busca por palavra, então "rede de proteção" não vira rede de computadores. Quando os itens ainda não saíram na fonte, ou o código usado não é de TI, lemos o objeto da compra e marcamos com "Pelo objeto" para você conferir.'),
    ('Dá para receber só o que eu vendo, como firewall ou AutoCAD?', 'Dá. No perfil, escreva as palavras que precisam aparecer, e procuramos no objeto e nos itens. Também dá para escrever as que você não quer ver.'),
    ('O que é o preço vencedor?', 'É o valor pelo qual o mesmo código de produto já foi fechado em outras compras dos últimos 180 dias. Existe só para materiais, e nem todo código tem histórico.'),
    ('Como chega o aviso?', ('Por e-mail, depois que você confirma o endereço, e também como notificação do navegador, se quiser. É uma vez por dia, só se houver novidade.' if correio.LIGADO else 'Como notificação do navegador, no computador ou no celular, uma vez por dia e só se houver novidade.') + ' Para a notificação no iPhone, é preciso adicionar o site à Tela de Início. Também há um endereço de agenda com os prazos das licitações que você salvar.'),
    ('Vocês enviam a proposta por mim?', 'Não. Mostramos a oportunidade e o link do edital. O cadastro, os documentos e o lance continuam com você, no site do governo, que é gratuito.'),
    ('Como eu pago e como cancelo?', ('Por Pix, boleto ou cartão' if MODO == 'asaas' else 'Por Pix. Você faz o pedido, recebe os dados no contato do cadastro e o acesso é liberado quando o pagamento entra') + '. Você cancela na sua conta, sem fidelidade.')]


async def placar(b):
    return await b.fetchrow(f"SELECT count(*)::int AS n, coalesce(sum(t.v), 0)::bigint AS v, count(*) FILTER (WHERE c.publicada > {consulta.AGORA} - interval '7 days')::int AS semana FROM compras c JOIN LATERAL (SELECT sum(total) AS v, count(*) AS n FROM itens i WHERE i.compra = c.id) t ON t.n > 0 OR c.pelo_texto IS NOT NULL WHERE {consulta.ABERTAS}")


_guardadas, _trancas = {}, {}


def guardada(f):
    """Repete a página pronta por 5 minutos. Os dados mudam a cada 3 horas, e montar custa bem mais que servir.
    Com filtro ou busca no endereço, monta na hora. Uma visita monta e as outras esperam por ela."""
    @functools.wraps(f)
    async def nova(*a, req: Request, **k):
        c = req.url.path
        if req.query_params.keys() & {'q', 'categoria', 'uf', 'cidade', 'ordem', 'dispensa'}:
            return await f(*a, req=req, **k)
        async with _trancas.setdefault(c, asyncio.Lock()) if c not in _guardadas or _guardadas[c][0] < time.monotonic() else contextlib.nullcontext():
            if c not in _guardadas or _guardadas[c][0] < time.monotonic():
                r = await f(*a, req=req, **k)
                _trancas.pop(c, None)
                if r.status_code != 200:
                    return r
                if len(_guardadas) >= 400:
                    _guardadas.pop(next(iter(_guardadas)))
                _guardadas.pop(c, None)
                _guardadas[c] = time.monotonic() + 300, r
            r = _guardadas[c][1]
        return Response(r.body, headers={k: v for k, v in r.headers.items() if k != 'content-length'})
    return nova


@rotas.api_route('/', methods=['GET', 'HEAD'])
@guardada
async def inicio(req: Request):
    b = req.app.state.banco
    p, novas = await placar(b), await consulta.abertas(b, limite=300)
    folga = dt.datetime.now() + dt.timedelta(days=4)
    novas = [c for c in novas if c['encerramento'] > folga] or novas
    abre = [c for c in novas if (c['valor'] or 0) >= 5e5][:4]  # com valor de TI acima de R$ 5 mil e tempo para disputar
    novas = abre + [c for c in novas if c not in abre][:4]
    faq = '<div class="perguntas">' + ''.join(f'<details{" open" if i == 0 else ""}><summary>{q}{ic("chevron-down")}</summary><p>{r}</p></details>' for i, (q, r) in enumerate(PERGUNTAS)) + '</div>'
    x = await consulta.exemplo_preco(b)
    preco = f'<a class="preco-real" href="/licitacao/{x["compra"]}"><p>{e(corta(consulta.calmo(x["descricao"]), 70))}</p><b>{reais(x["mediana"])}</b><p>Mediana de {x["n"]} compras, de {reais(x["menor"])} a {reais(x["maior"])}</p></a>' if x else ''
    dia = ''.join(f"<li><a href=\"/licitacao/{e(c['id'])}\"><b>{e(corta(c['titulo'], 120))}</b><strong>{curto(c['valor'] or c['estimado']) if c['valor'] or c['estimado'] else 'Ver edital' if c['pelo_objeto'] else 'Sigiloso'}</strong><span>{e(c['municipio'])}/{e(c['uf'])}</span><span>até {c['encerramento']:%d/%m}</span></a></li>" for c in novas[:4])
    corpo = f'''<section class="abre"><div class="miolo"><div class="frase"><h1>Licitações de&nbsp;TI, sem&nbsp;o&nbsp;resto</h1><p class="apoio">Um aviso por dia só com as compras públicas de tecnologia que combinam com o que a sua empresa vende, onde ela atende.</p>
<div class="acoes"><a class="botao grande" href="/painel">Testar 7 dias grátis</a><a class="leve" href="/licitacoes">Ver licitações abertas</a></div><ul class="garantias"><li>{ic("check")}Sem cartão no teste</li><li>{ic("check")}R$ 39,90 por mês depois</li><li>{ic("check")}Sem fidelidade</li></ul></div>
<div class="resumo-dia"><header><span class="fichaic">{ic("bell")}</span><div><b>Abertas agora</b><span>Compras.gov.br e PNCP</span></div></header><ul>{dia}</ul></div></div></section>
<section class="sobe-busca"><div class="miolo">{busca()}<div class="placar"><p><b>{p['n']}</b>abertas agora</p><p><b>{curto(p['v'])}</b>em itens de TI</p><p><b>{p['semana']}</b>publicadas nesta semana</p></div></div></section>
<section class="secao" id="como"><div class="miolo"><div class="cabeca"><h2>O filtro que a busca por palavra não faz</h2><p>Cada item de uma compra pública tem um código no catálogo oficial. Partimos dele. O texto só entra quando o código falta, e aí avisamos.</p></div><div class="bento">
<article class="cartao"><div><h3>Rede de computador, não de proteção</h3><p>O código separa notebook, switch, link, licença e suporte do que só parece TI.</p></div><ul class="compara"><li>{ic("circle-check")}<b>Switch gerenciável 24 portas</b><span>Equipamento de rede</span></li><li>{ic("circle-check")}<b>Licença de antivírus</b><span>Software</span></li><li class="sai">{ic("x")}<b>Rede de proteção para janela</b><span>Fica de fora</span></li><li class="sai">{ic("x")}<b>Curso para servidor público</b><span>Fica de fora</span></li></ul></article>
<article class="cartao"><div><h3>Só o valor de TI</h3><p>Quando a compra mistura cadeira e computador, você vê e filtra pela parte de TI.</p></div><div class="divide"><div><span>Mobiliário</span><span>não entra</span></div><div><span>Material de escritório</span><span>não entra</span></div><div><span>Computadores</span><span>é o valor que aparece</span></div></div></article>
<article class="cartao"><div><h3>O preço que já venceu</h3><p>Em muitos materiais, mostramos por quanto o mesmo código foi fechado em outros órgãos nos últimos 180 dias. <a href="/precos">Consulte os preços</a>.</p></div>{preco}</article>
<article class="cartao"><div><h3>O prazo na sua agenda</h3><p>Salve uma licitação e o fim das propostas aparece no Google Agenda, no Outlook ou no celular. Às 7h, um resumo chega {'por e-mail ou' if correio.LIGADO else 'como'} notificação.</p></div><div class="bilhete"><span class="folhinha"><i>PRAZO</i>{novas[0]['encerramento']:%d}</span><div><b>Fim das propostas</b><span>{e(corta(novas[0]['titulo'], 70))}</span></div></div></article></div></div></section>
<section class="secao suave"><div class="miolo"><div class="titulo-lista"><h2>As últimas publicadas</h2><a class="leve" href="/licitacoes">Ver todas as abertas{ic("arrow-right")}</a></div>{cartoes(novas[4:])}</div></section>
<section class="secao" id="preco"><div class="miolo"><div class="cabeca"><h2>Um plano, tudo incluído</h2></div><div class="plano cartao"><div><p class="valor">R$ 39,90</p><p>por mês, sem fidelidade. Os primeiros 7 dias são grátis e não pedem cartão.</p><a class="botao grande" href="/painel">Testar 7 dias grátis</a></div><div><h3>O que você recebe</h3><ul class="marcada"><li>{ic("circle-check")}<span>Perfil com categorias, estados, faixa de valor e palavras que devem ou não aparecer</span></li><li>{ic("circle-check")}<span>{'Resumo às 7h, por e-mail e' if correio.LIGADO else 'Aviso diário às 7h,'} em até 10 aparelhos</span></li><li>{ic("circle-check")}<span>Itens, preços estimados e preços vencedores</span></li><li>{ic("circle-check")}<span>Licitações salvas, anotações da equipe e agenda de prazos</span></li></ul></div></div></div></section>
<section class="secao suave"><div class="miolo faq"><div class="cabeca"><h2>Perguntas comuns</h2><p>Ficou alguma dúvida? <a href="/suporte">Fale com o suporte</a>.</p></div>{faq}</div></section>{FECHO}''' if novas else faixa('Licitações de TI, sem o resto', 'Estamos atualizando a lista. Volte em alguns minutos.')
    dados = json.dumps({'@context': 'https://schema.org', '@type': 'FAQPage', 'mainEntity': [{'@type': 'Question', 'name': q, 'acceptedAnswer': {'@type': 'Answer', 'text': r}} for q, r in PERGUNTAS]}, ensure_ascii=False)
    return pronta(moldura('Licitações de TI abertas, com aviso diário', 'Aviso diário só com licitações de tecnologia, federais, estaduais e municipais, por estado e valor. R$ 39,90 por mês, 7 dias grátis.', corpo, '/', extra=f'<script type="application/ld+json">{dados}</script>'))


def pronta(texto, codigo=200):
    return HTMLResponse(texto, codigo, {'Cache-Control': 'no-cache, no-transform'})


async def _lista(req, cat, uf, caminho, dispensa=False):
    # A cidade escolhida vale mais que o estado: 'Recife/PE' acha mesmo com outro estado marcado.
    cidade, ordem = req.query_params.get('cidade', '').strip()[:80], req.query_params.get('ordem', '')
    ordem = ordem if ordem in consulta.ORDENS else ''
    no_estado = await consulta.abertas(req.app.state.banco, cat or None, uf or None, dispensa=dispensa)
    todas = consulta.ajusta(no_estado, uf, cidade, ordem)
    nome = 'Licitações de ' + (CATEGORIAS[cat][0].lower().replace('saas', 'SaaS') if cat else 'TI')
    if dispensa:
        nome = 'Dispensas de licitação de TI'
    onde = f" {'no' if uf in NO else 'na' if uf in NA else 'em'} {NOMES[uf]}" if uf else ''
    if cidade:
        onde = f" em {todas[0]['municipio']}/{todas[0]['uf']}" if todas and len({(c['municipio'], c['uf']) for c in todas}) == 1 else f' em “{cidade}”'
    soma, limite = sum(c['valor'] or 0 for c in todas), 15
    resumo = f'{len(todas)} {"aberta" if len(todas) == 1 else "abertas"} agora' + (f', {curto(soma)} em itens de TI' if soma and 2 * sum(bool(c['valor']) for c in todas) >= len(todas) else '') + '. Federais, estaduais e municipais, com dados do Compras.gov.br e do PNCP.' if todas else 'Nenhuma aberta com este filtro agora. Crie um perfil e avisamos quando sair.'
    resto = len(todas) - limite
    # Dentro de uma categoria, o estado refina a lista, e vice-versa. Só leva a página que tem o que mostrar.
    ha_cat, ha_uf = {k for c in todas for k in c['categorias'] or []}, {c['uf'] for c in todas}
    dentro = lambda k, u: f'/licitacoes/{k}/{u.lower()}'
    cats = ''.join(f'<a href="{dentro(k, uf) if uf and not cat and k in ha_cat else "/licitacoes/" + k}">{v[0]}</a>' for k, v in CATEGORIAS.items() if k != cat or uf)
    ufs = ''.join(f'<a href="{dentro(cat, u) if cat and not uf and u in ha_uf else "/licitacoes/" + u.lower()}" title="{NOMES[u]}">{u}</a>' for u in NOMES if u != uf or cat)
    extra = '<div class="cartao"><h2>Por que começar por aqui</h2><p>A dispensa é a compra de menor valor. O prazo é curto, e a lista de documentos costuma ser menor. Por isso serve bem a quem vai vender ao governo pela primeira vez.</p><p><a href="/guias/dispensa-eletronica-de-ti">Como funciona a dispensa eletrônica</a></p></div>' if dispensa else '<div><h2>Compras menores</h2><nav class="atalhos" aria-label="Compras menores"><a href="/licitacoes/dispensas">Só dispensas de licitação</a></nav></div>'
    mais = f'<div class="resto"><p><b>Mais {resto} {"aberta" if resto == 1 else "abertas"} com este filtro.</b> No teste grátis você filtra pelo seu perfil e vê os itens e os preços vencedores.</p><a class="botao" href="/painel">Testar 7 dias grátis</a></div>' if resto > 0 else ''
    corpo = faixa(e(nome + onde), resumo, resto=busca(cat, uf, cidade, ordem, consulta.lugares(no_estado), dispensa)) + f'''<div class="miolo lista-pag"><section>{cartoes(todas[:limite], 'h2')}{mais}</section><aside class="lateral"><div class="cartao"><h2>Receba as próximas todo dia</h2><p>Às 7h, só o que combina com o seu perfil. Sete dias grátis, sem cartão.</p><a class="botao" href="/painel">Criar meu perfil</a></div>{extra}<div><h2>Por categoria</h2><nav class="atalhos" aria-label="Por categoria">{cats}</nav></div><div><h2>Por estado</h2><nav class="atalhos ufs" aria-label="Por estado">{ufs}</nav></div></aside></div>'''
    return pronta(moldura(nome + onde + (': abertas hoje' if len(nome + onde) <= 55 else ''), f'{nome}{onde} com proposta aberta, valor e prazo. Dados oficiais do Compras.gov.br e do PNCP, com estados e municípios.', corpo, caminho, indexar=not (cidade or ordem) and len(todas) >= (3 if cat and uf else 1)))


def _barras(linhas):
    """Barras horizontais: (nome, endereço ou None, quantidade, complemento)."""
    maior = max((n for _, _, n, _ in linhas), default=1)
    return '<ol class="barras">' + ''.join(f'<li><span>{f"<a href={chr(34)}{u}{chr(34)}>{e(t)}</a>" if u else e(t)}</span><svg aria-hidden="true" height="12"><rect width="{max(100 * n / maior, .8):.1f}%" height="12" rx="3"/></svg><b>{numero(n)}</b>{f"<small>{e(x)}</small>" if x else ""}</li>' for t, u, n, x in linhas) + '</ol>'


async def _panorama(b):
    todas = await consulta.abertas(b)
    uf, cat = Counter(c['uf'] for c in todas if c['uf'] in NOMES), Counter(k for c in todas for k in c['categorias'] or [])
    return todas, uf, cat, Counter(c['portal'] for c in todas), Counter((c['encerramento'].date() - hoje().date()).days for c in todas)


def hoje():
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=-3))).replace(tzinfo=None)


@rotas.api_route('/panorama', methods=['GET', 'HEAD'])
@guardada
async def panorama(req: Request):
    todas, uf, cat, portal, prazo = await _panorama(req.app.state.banco)
    n, agora = len(todas) or 1, hoje()
    fora = sum(v for k, v in portal.items() if k != 'Compras.gov.br')
    lider, topo_cat = uf.most_common(1)[0] if uf else ('SP', 0), cat.most_common(1)[0] if cat else ('redes', 0)
    ate = lambda a, z: sum(v for d, v in prazo.items() if a <= d <= z)
    estados = _barras([(NOMES[u], f'/licitacoes/{u.lower()}', v, '') for u, v in uf.most_common()])
    cats = _barras([(CATEGORIAS[k][0], f'/licitacoes/{k}', v, '') for k, v in cat.most_common()])
    maiores = portal.most_common(12)
    sistemas = _barras([(k, None, v, '') for k, v in maiores])
    prazos = _barras([('Hoje e amanhã', None, ate(0, 1), ''), ('De 2 a 7 dias', None, ate(2, 7), ''), ('De 8 a 14 dias', None, ate(8, 14), ''), ('De 15 a 30 dias', None, ate(15, 30), ''), ('Mais de 30 dias', None, ate(31, 9999), '')])
    resumo = f'{numero(len(todas))} abertas em {agora:%d/%m/%Y}. {NOMES[lider[0]]} lidera, com {numero(lider[1])}, e {round(100 * fora / n)}% foram publicadas fora do Compras.gov.br.'
    corpo = faixa('Panorama das licitações de TI', resumo) + f'''<div class="miolo leitura panorama"><article class="prosa"><h2>Por estado</h2><p>O estado é o de quem compra. Clique para ver as abertas.</p>{estados}
<h2>Pelo que se compra</h2><p>Uma compra pode ter itens de mais de uma categoria, então a soma passa do total. A maior é {CATEGORIAS[topo_cat[0]][0].lower().replace("saas", "SaaS")}, com {numero(topo_cat[1])}.</p>{cats}
<h2>Em que sistema foram publicadas</h2><p>É por isso que acompanhar um portal só não basta. {f'Aparecem os {len(maiores)} maiores, de {len(portal)}.' if len(portal) > len(maiores) else ''}</p>{sistemas}
<h2>Quanto tempo falta para enviar proposta</h2>{prazos}
<h2>De onde vêm os números</h2><p>Contamos as compras com proposta aberta no Compras.gov.br e no PNCP em que o item tem código de TI ou o objeto descreve TI. O reconhecimento pelo texto erra em alguns casos. A página é refeita sozinha com os dados do dia. Pode citar e copiar, com link para esta página.</p></article>
<aside class="lateral"><div class="cartao"><h2>Baixe os números</h2><p>A tabela por estado e categoria, em CSV, pronta para planilha.</p><a class="botao" href="/panorama.csv" download>{ic("download")}Baixar CSV</a></div><div class="cartao destaque"><h2>Só as que servem para você</h2><p>Escolha o que vende e onde atende. Um aviso por dia, às 7h. Sete dias grátis, sem cartão.</p><a class="botao" href="/painel">Testar 7 dias grátis</a></div></aside></div>'''
    dados = json.dumps({'@context': 'https://schema.org', '@type': 'Dataset', 'name': 'Licitações de TI abertas no Brasil, por estado e categoria', 'description': resumo, 'url': SITE + '/panorama', 'dateModified': f'{agora:%Y-%m-%d}', 'creator': {'@type': 'Organization', 'name': 'Edital de TI', 'url': SITE}, 'isAccessibleForFree': True,
                        'distribution': [{'@type': 'DataDownload', 'encodingFormat': 'text/csv', 'contentUrl': SITE + '/panorama.csv'}]}, ensure_ascii=False).replace('<', '\\u003c')
    return pronta(moldura('Panorama das licitações de TI no Brasil', f'{numero(len(todas))} licitações de TI abertas hoje, por estado, categoria, portal e prazo. Números oficiais, refeitos todo dia.', corpo, '/panorama', extra=f'<script type="application/ld+json">{dados}</script>'))


@rotas.get('/panorama.csv')
@guardada
async def panorama_csv(req: Request):
    todas, *_ = await _panorama(req.app.state.banco)
    pares = Counter((c['uf'], k) for c in todas for k in c['categorias'] or [])
    total = Counter(c['uf'] for c in todas)
    linhas = [['uf', 'estado', 'compras_abertas', *CATEGORIAS]] + [[u, NOMES[u], total[u], *(pares[u, k] for k in CATEGORIAS)] for u in NOMES]
    return Response('\ufeff' + ''.join(';'.join(map(str, x)) + '\r\n' for x in linhas), media_type='text/csv; charset=utf-8', headers={'Content-Disposition': f'attachment; filename="licitacoes-de-ti-{hoje():%Y-%m-%d}.csv"', 'Cache-Control': 'no-cache'})


@rotas.api_route('/licitacoes', methods=['GET', 'HEAD'])
@guardada
async def abertas(req: Request, categoria: str = '', uf: str = '', cidade: str = '', ordem: str = '', dispensa: str = ''):
    cat, uf = categoria if categoria in CATEGORIAS else '', uf if uf in NOMES else ''
    if dispensa:
        return await _lista(req, cat, uf, '/licitacoes/dispensas', True)
    sigla = cidade.rpartition('/')[2].strip().upper() if '/' in cidade else ''
    uf = sigla if sigla in NOMES else uf
    if cat or uf:
        mais = urlencode({k: v for k, v in (('cidade', cidade.strip()[:80]), ('ordem', ordem if ordem in consulta.ORDENS else '')) if v})
        return RedirectResponse('/licitacoes/' + '/'.join(x for x in (cat, uf.lower()) if x) + (mais and '?' + mais), 302)
    return await _lista(req, '', '', '/licitacoes')


@rotas.api_route('/licitacoes/{chave}', methods=['GET', 'HEAD'])
@guardada
async def por_chave(chave: str, req: Request):
    if chave == 'dispensas':
        return await _lista(req, '', '', '/licitacoes/dispensas', True)
    if chave in CATEGORIAS:
        return await _lista(req, chave, '', f'/licitacoes/{chave}')
    if chave.upper() in NOMES and chave.islower():
        return await _lista(req, '', chave.upper(), f'/licitacoes/{chave}')
    return resposta('404', 404)


@rotas.api_route('/licitacoes/{cat}/{uf}', methods=['GET', 'HEAD'])
@guardada
async def por_categoria_e_estado(cat: str, uf: str, req: Request):
    if cat in CATEGORIAS and uf.islower() and uf.upper() in NOMES:
        return await _lista(req, cat, uf.upper(), f'/licitacoes/{cat}/{uf}')
    return resposta('404', 404)


def bloco_item(i):
    """Nome, quantidade e preço à vista. O texto longo abre inteiro no próprio item."""
    un, texto = consulta.unidade(i['unidade'], i['quantidade']), i['texto']
    total = i['total'] or (round(i['unitario'] * i['quantidade']) if i['unitario'] else None)
    preco = f"<b>{reais(total)}</b>" + (f"<span>{reais(i['unitario'])} cada</span>" if i['unitario'] and i['quantidade'] != 1 else '') if total else '<b class="sem">Sem preço</b><span>não informado pelo órgão</span>'
    aviso = '<p class="nota">A fonte limita o texto neste ponto. O restante está no edital.</p>' if 2000 <= len(i['descricao']) <= 2048 else ''
    texto = '' if not texto else f'<p class="texto">{e(texto)}</p>' if len(texto) <= 320 else f'<details class="texto"><summary><span class="previa">{e(texto[:400])}</span><span class="abre-texto">Ver descrição completa</span><span class="fecha-texto">Fechar descrição</span></summary><p>{e(texto)}</p>{aviso}</details>'
    return f"""<li><span class="num" title="Item {i['numero']}">{i['numero']}</span><div class="oque"><h3>{e(i['nome'])}</h3><p class="qtd">{numero(i['quantidade'])} {e(un)}</p></div><p class="preco">{preco}</p>{texto}</li>"""


@rotas.api_route('/licitacao/{ident}', methods=['GET', 'HEAD'])
@guardada
async def licitacao(ident: str, req: Request):
    c = await consulta.uma(req.app.state.banco, ident) if ident.isdigit() else None
    if not c:
        return resposta('404', 404)
    agora = dt.datetime.now(dt.timezone(dt.timedelta(hours=-3))).replace(tzinfo=None)
    aberta = c['encerramento'] and c['encerramento'] > agora
    com_preco = sum(bool(i['vencedores']) for i in c['itens'])
    todos = c['itens'] or c['itens_todos']
    itens, resto_itens = ''.join(map(bloco_item, todos[:12])), ''.join(map(bloco_item, todos[12:]))
    so_me = c['exclusivo'] or bool(c['itens_todos']) and all(i['exclusivo'] for i in c['itens_todos'])
    situacao = 'Encerrada para propostas' if not aberta else e(c['situacao']).replace('Divulgada no PNCP', 'Aberta')
    lista = f'''<h2>{'Item' if len(todos) == 1 else 'Itens'} {'de TI' if c['itens'] else 'da compra'}</h2><ol class="itens">{itens}</ol>{f'<details class="outros"><summary>Ver {"o outro item" if len(todos) == 13 else f"os outros {len(todos) - 12} itens"}{ic("chevron-down")}</summary><ol class="itens">{resto_itens}</ol></details>' if resto_itens else ''}''' if todos else '<h2>Itens</h2><p>Reconhecemos esta compra pelo texto do objeto. ' + ('A fonte ainda não trouxe itens com código de TI para ela.' if c['portal'] == 'Compras.gov.br' else f"Ela foi publicada no PNCP por {e(c['portal'])}.") + ' Quantidades e valores de cada item estão no edital.</p>'
    de_ti = [i for i in c['itens_todos'] if i['ti']] if not c['itens'] else []
    if de_ti and len(de_ti) < len(todos) and all(i['total'] for i in de_ti):
        lista += f'<p>Reconhecemos {len(de_ti)} {"item" if len(de_ti) == 1 else "itens"} de TI nesta compra, que {"custa" if len(de_ti) == 1 else "somam"} {reais(sum(i["total"] for i in de_ti))} pela estimativa do órgão.</p>'
    recado = f"{corta(c['titulo'], 110)}. {c['municipio']}/{c['uf']}" + (f", propostas até {c['encerramento']:%d/%m}" if c['encerramento'] else '') + f". https://edital.vinco.dev.br/licitacao/{c['id']}?utm_source=whatsapp"
    corpo = faixa(e(enxuto(c['titulo'], 200)), volta=('/licitacoes', 'Licitações abertas'), classe='compra longo' if len(c['titulo']) > 90 else 'compra', resto=f'''<div class="meta"><span>{ic("landmark")}{e(c['modalidade'])}</span><span>{ic("map-pin")}{e(c['municipio'])}/{e(c['uf'])}</span><span class="selo{' bom' if aberta else ''}">{situacao}</span></div>''') + f'''<div class="miolo leitura uma"><article class="prosa">{f"<h2>Objeto completo</h2><p>{e(c['objeto'])}</p>" if len(c['titulo']) > 200 or c['objeto'].rstrip(' .') != c['titulo'].rstrip(' .') else ""}{f"<h2>Informações do órgão</h2><p>{e(consulta.calmo(c['complemento']))}</p>" if c['complemento'] and len(c['complemento']) > 3 and consulta.simples(c['complemento']) not in consulta.simples(c['objeto']) else ""}
<h2>Quem compra</h2><p>{e(consulta.nome(c['unidade'] or ''))}, {e(consulta.nome(c['orgao'] or ''))}. {e(c['modalidade'])}{', com registro de preços' if c['srp'] else ''}{', exclusiva para ME e EPP' + (' nos itens de TI' if c['itens'] else '') if so_me else ''}.</p>
{lista}</article>
<aside class="lateral"><div class="cartao"><div class="fatos"><div>{'Valor da compra' if c['estimado'] and not c['valor'] else 'Valor em TI'}<b>{reais(c['valor'] or c['estimado']) if c['valor'] or c['estimado'] else 'Ver no edital' if c['pelo_objeto'] else 'Sigiloso'}</b></div><div>Propostas até<b>{f"{c['encerramento']:%d/%m/%Y às %H:%M}" if c['encerramento'] else 'não informado'}</b></div></div><a class="botao" href="{e(c['pncp'])}" rel="noopener nofollow">Abrir o edital no PNCP{ic("external-link")}</a>{f'<a class="leve" href="{e(c["compras"])}" rel="noopener nofollow">{"Ver no Compras.gov.br" if c["portal"] == "Compras.gov.br" else "Abrir o site da disputa"}</a>' if c['compras'] else ''}<a class="leve" href="https://wa.me/?text={quote(recado)}" rel="noopener nofollow">Enviar por WhatsApp</a></div>
<div class="cartao destaque"><h2>{f"Veja por quanto {'este item já saiu' if com_preco == 1 else f'{com_preco} destes itens já saíram'}" if com_preco else 'Receba as próximas como esta'}</h2><p>{'Temos o preço vencedor do mesmo código em outros órgãos. ' if com_preco else ''}Um aviso por dia, só com TI, no seu estado e na sua faixa de valor. Sete dias grátis, sem cartão.</p><a class="botao" href="/painel">Testar 7 dias grátis</a></div></aside></div>'''
    return pronta(moldura(f"{corta(c['titulo'], 63 - min(len(c['municipio']), 30))} | {c['municipio']}/{c['uf']}", corta(f"{c['modalidade']} de {c['unidade'] or c['orgao']}. {reais(c['valor']) + ' em TI. ' if c['valor'] else ''}{c['titulo']}", 155), corpo, f"/licitacao/{c['id']}", indexar=bool(aberta)))


GUIAS = {
    'como-vender-ti-para-o-governo': ('Como vender TI para o governo', 'O caminho para uma empresa de tecnologia disputar compras públicas, do cadastro ao primeiro lance.', '''<p>Vender para órgão público não exige ser grande. Exige documentos em dia, preço que se sustenta e atenção ao edital.</p><h2>Antes do primeiro lance</h2><ol><li>Confira se o CNAE da empresa cobre o que você quer vender.</li><li>Faça o cadastro no Sicaf, o cadastro de fornecedores do governo federal. É gratuito.</li><li>Separe certidões, contrato social e atestados de capacidade técnica.</li><li>Comece por dispensas eletrônicas e itens exclusivos para micro e pequenas empresas.</li></ol><h2>Ao ler o edital</h2><p>Veja, nesta ordem: prazo de entrega, local, garantia exigida, forma de pagamento e atestados pedidos. Se um deles não serve, pare ali e passe para o próximo.</p><h2>O preço</h2><p>Some impostos, frete, garantia e o tempo até receber. Depois compare com o <a href="/precos">preço vencedor</a> de compras parecidas. Ganhar com prejuízo é pior que perder, porque não entregar gera multa e pode impedir novas vendas.</p>'''),
    'dispensa-eletronica-de-ti': ('Dispensa eletrônica de TI', 'O que é a dispensa eletrônica, por que ela é um bom começo para empresas de TI e como não perder o prazo.', '''<p>A dispensa eletrônica é uma compra de menor valor feita sem licitação completa, mas com disputa aberta entre fornecedores. A Lei 14.133/2021 define os limites, atualizados todo ano por decreto.</p><h2>Por que começar por ela</h2><ul><li>O volume é menor e cabe em empresa pequena.</li><li>A lista de documentos costuma ser mais curta.</li><li>A entrega gera atestado para disputar compras maiores.</li></ul><h2>O cuidado</h2><p>O prazo é curto: a lei fala em ao menos três dias úteis de divulgação, de preferência. Quem procura uma vez por semana chega tarde. Procure todo dia ou use um aviso automático.</p><p><a href="/licitacoes/dispensas">Veja as dispensas de TI abertas agora</a>.</p>'''),
    'catmat-e-catser-de-ti': ('CATMAT e CATSER: os códigos de TI', 'Como o catálogo do governo classifica produtos e serviços de TI e como usar os códigos para achar licitações.', '''<p>Cada item de uma compra no Compras.gov.br tem um código. Materiais usam o CATMAT e serviços usam o CATSER. Procurar pelo código encontra o que a palavra não acha.</p><div class="rola" role="group" aria-label="Tabela" tabindex="0"><table><thead><tr><th>Código</th><th>O que é</th></tr></thead><tbody><tr><td>Classe 7010</td><td>Computadores</td></tr><tr><td>Classe 7050</td><td>Equipamentos de rede</td></tr><tr><td>Classe 7030</td><td>Armazenamento de dados</td></tr><tr><td>Grupo 131</td><td>Computação em nuvem</td></tr><tr><td>Grupo 142</td><td>Comunicação de dados</td></tr><tr><td>Grupo 182</td><td>Licenciamento, inclusive de software</td></tr></tbody></table></div><h2>Por que a palavra falha</h2><p>"Rede" aparece em rede elétrica e rede de proteção. "Servidor" aparece em curso para servidor público. O código não tem esse problema.</p><h2>O limite do código</h2><p>Quem classifica é o órgão, e ele erra. Uma licença pode estar num grupo de serviço genérico. Vale combinar código e leitura.</p>'''),
    'preco-para-licitacao-de-ti': ('Como definir preço em licitação de TI', 'Como usar o preço estimado e os preços vencedores para decidir se vale disputar e até onde ir no lance.', '''<p>O preço estimado do edital é o teto na maioria das disputas. O preço vencedor de compras parecidas mostra onde a disputa costuma parar.</p><h2>Decida antes da sessão</h2><ol><li>Calcule seu custo completo: produto, frete, impostos, garantia e capital parado até o pagamento.</li><li>Some a menor margem que você aceita. Esse é o seu limite.</li><li>Compare com os preços vencedores do mesmo código. Se o seu limite está acima da mediana, a chance é menor.</li></ol><h2>Compare o que é igual</h2><p>O mesmo código do catálogo descreve o mesmo tipo de produto, mas o edital pode pedir garantia maior ou instalação. Leia o termo de referência antes de usar o preço de outra compra.</p><h2>Lance não se explica depois</h2><p>O lance vencedor obriga a entregar. Escreva seu limite num papel e pare nele.</p>'''),
    'licitacoes-de-ti-em-prefeituras': ('Licitações de TI em prefeituras', 'Onde as prefeituras publicam as compras de TI, o que muda de um portal para outro e como não perder o prazo.', '''<p>Uma prefeitura pode disputar a compra no Compras.gov.br ou em outro sistema: BLL, BNC, Licitanet, Licitações-e, Portal de Compras Públicas, BBMNET, entre outros. Quem acompanha um só não vê o resto.</p><h2>O ponto em comum é o PNCP</h2><p>A Lei 14.133/2021 criou o Portal Nacional de Contratações Públicas, o PNCP, para reunir os editais de todos os entes. O edital aparece lá, e a disputa acontece no sistema que o órgão escolheu. Municípios pequenos tiveram prazo maior para aderir, então alguns ainda publicam só no próprio site ou diário oficial.</p><h2>O que muda de um portal para outro</h2><ul><li><b>Cadastro:</b> cada sistema tem o seu, com documentos próprios. Faça antes, porque a liberação pode levar dias.</li><li><b>Custo:</b> alguns cobram mensalidade ou taxa do fornecedor. Veja no edital e no site antes de entrar.</li><li><b>Lance:</b> a tela e o tempo da disputa mudam. Leia o manual do sistema antes da primeira sessão.</li></ul><h2>O que as prefeituras mais compram em TI</h2><p>Sistemas de gestão pública, internet para prédios e escolas, computadores para a educação, locação de impressoras e suporte. Sistemas de gestão costumam exigir demonstração do produto: veja se há prova de conceito no edital.</p><h2>Antes de disputar</h2><ol><li>Confira se a entrega e a assistência cabem no seu custo. Distância pesa.</li><li>Veja o prazo de pagamento e a dotação.</li><li>Leia as exigências de atestado. Se restringem demais, dá para pedir esclarecimento ou impugnar no prazo do edital.</li></ol>'''),
    'registro-de-precos-em-ti': ('Registro de preços em TI', 'O que muda para o fornecedor quando a compra de TI é por registro de preços, a ata e a adesão de outros órgãos.', '''<p>No sistema de registro de preços, o órgão registra o preço vencedor numa ata e compra aos poucos, conforme precisa. A ata vale por um ano e pode ser prorrogada por igual período, se o preço continuar vantajoso.</p><h2>O lado bom</h2><p>Uma ata pode render várias vendas. Outros órgãos podem pedir adesão, dentro dos limites da lei e se você aceitar.</p><h2>O risco</h2><p>O órgão não é obrigado a comprar a quantidade registrada. Não compre estoque contando com ela. E o preço em dólar pode subir durante a vigência: a revisão existe, mas exige prova e não é automática.</p><h2>Antes de entrar</h2><p>Veja a quantidade mínima por pedido. Entregar uma unidade por vez, longe, pode custar mais que a margem.</p>''')}


def _guia(k):
    t, d, corpo = GUIAS[k]
    outros = ''.join(f'<li><a href="/guias/{x}">{v[0]}</a></li>' for x, v in GUIAS.items() if x != k)
    return moldura(t, d, faixa(t, d, ('/guias', 'Todos os guias')) + f'<div class="miolo leitura"><article class="prosa">{corpo}</article><aside class="lateral"><div class="cartao"><h2>Veja o que está aberto hoje</h2><p>Licitações de TI separadas pelo código oficial, com valor e prazo.</p><a class="botao" href="/licitacoes">Ver licitações abertas</a></div><div><h2>Outros guias</h2><ul>{outros}</ul></div></aside></div>', '/guias/' + k)


def _guias():
    return moldura('Guias para vender TI ao governo', 'Guias curtos sobre licitação, dispensa, preço e catálogo para empresas de tecnologia.', faixa('Guias para vender TI ao governo', 'Curtos e diretos, para quem vende tecnologia e quer disputar compras públicas.') + '<div class="miolo secao"><ul class="guias">' + ''.join(f'<li><a class="cartao" href="/guias/{k}"><h2>{v[0]}</h2><p>{v[1]}</p><span class="ler">Ler o guia{ic("arrow-right")}</span></a></li>' for k, v in GUIAS.items()) + '</ul></div>' + FECHO, '/guias')


def _termos():
    return moldura('Termos de uso | Edital de TI', 'O que o Edital de TI mostra e não mostra, quanto custa, como cancelar pelo painel e quando o dinheiro volta.', faixa('Termos de uso', 'Atualizados em 23/12/2026.') + f'''<div class="miolo leitura so"><article class="prosa">{OPERADOR and f'<p>{e(OPERADOR)}</p>'}<h2>O serviço</h2><p>O Edital de TI organiza licitações de tecnologia publicadas nos dados abertos do Compras.gov.br e no PNCP e avisa sobre as que combinam com o seu perfil. Não somos órgão público, não representamos o governo e não enviamos propostas.</p>
<h2>Os dados</h2><p>As informações vêm da fonte oficial e podem chegar com atraso, mudar ou ter erro. Sempre confira o edital antes de decidir. Não garantimos que toda licitação de TI apareça, nem resultado em disputas.</p>
<h2>Preço e teste</h2><p>O teste dura 7 dias e não pede cartão. Depois, a assinatura custa R$ 39,90 por mês. Se o preço mudar, avisamos com 30 dias de antecedência.</p>
<h2>Cancelamento e devolução</h2><p>Você cancela na sua conta, a qualquer momento. O acesso pago continua até o fim do período. Quem desiste em até 7 dias da primeira cobrança recebe o valor de volta.</p>
<h2>Seu uso</h2><p>A conta é da sua empresa. Não revenda o acesso nem sobrecarregue o serviço. Nada aqui reduz os direitos previstos no Código de Defesa do Consumidor.</p></article></div>''', '/termos')


def _privacidade():
    return moldura('Privacidade | Edital de TI', 'Que dados o Edital de TI usa, por quanto tempo guarda e como apagar tudo.', faixa('Política de privacidade', 'Atualizada em 23/12/2026.') + f'''<div class="miolo leitura so"><article class="prosa">{OPERADOR and f'<p>{e(OPERADOR)}</p>'}<h2>O que guardamos</h2><ul><li>Nome, e-mail, WhatsApp e senha embaralhada, para a sua conta e a cobrança.</li><li>Perfil, licitações salvas e anotações, para mostrar o que interessa a você.</li><li>O endereço de notificação do navegador, se você ligar os avisos.</li><li>Se o e-mail foi confirmado e se você quer o resumo diário. Usamos o e-mail para a conta e para esse resumo, que pode ser desligado no próprio e-mail ou em Conta.</li><li>Contagem de visitas por página e origem, que não identifica ninguém.</li></ul><p>Guardamos até você apagar a conta. Depois disso, fica por até um ano só um código, que não mostra o seu e-mail, para o teste grátis valer uma vez por pessoa. Mensagens enviadas pelo suporte são apagadas em até 6 meses depois de resolvidas. Registros de pagamento ficam pelo prazo legal, sem o seu nome. Cópias de segurança diárias podem conter os dados por até 8 dias a mais.</p>
<h2>Base legal</h2><p>Tratamos os dados para executar o serviço contratado e cumprir obrigações legais, conforme a LGPD.</p><h2>Com quem compartilhamos</h2><p>Com a Cloudflare, que protege o tráfego do site{", com o Asaas, que processa o pagamento," if MODO == "asaas" else ""} e com o serviço de notificações do seu navegador, que recebe o aviso cifrado. Os e-mails saem do nosso próprio servidor. Não vendemos dados.</p><h2>Cookies</h2><p>Usamos um, necessário para manter a sua sessão. Não há cookie de publicidade.</p><h2>Seus direitos</h2><p>Você pode ver, corrigir e apagar seus dados na conta, na hora. Para outros pedidos, use o <a href="/suporte">suporte</a>.</p></article></div>''', '/privacidade')


def _suporte():
    dicas = ''.join(f'<li><span class="fichaic">{ic(i)}</span><div><h2>{h}</h2><p>{p}</p></div></li>' for i, h, p in [('settings', 'Perfil sem resultado?', 'Diga o que a empresa vende e onde. Ajudamos a escolher as categorias.'), ('key-round', 'Perdeu a senha?', 'Na tela de entrada, clique em Esqueci a senha e receba um link por e-mail. Se não chegar, escreva para cá.' if correio.LIGADO else 'Informe o e-mail da conta. Enviamos uma senha provisória.'), ('landmark', 'Dúvida sobre um edital?', 'Quem responde é o órgão que compra, pelos contatos do próprio edital.')])
    return moldura('Suporte | Edital de TI', 'Fale com o suporte do Edital de TI: perfil de busca, aviso que não chega, licitação que falta, pagamento ou conta.', faixa('Como podemos ajudar?', 'Conte o que aconteceu e deixe um contato para a resposta.') + f'''<div class="miolo ajuda-duas"><form class="contato cartao"><label class="campo">Seu nome<input name="nome" autocomplete="name" required maxlength="120"></label><label class="campo">E-mail ou WhatsApp<input name="contato" required minlength="6" maxlength="200"></label><label class="campo">Mensagem<textarea name="mensagem" rows="5" maxlength="3000"></textarea></label><label class="mel" aria-hidden="true">Não preencha<input name="site" tabindex="-1" autocomplete="off"></label><button class="botao">Enviar mensagem</button><p role="status" class="ok"></p><p class="nota">Usamos o contato só para responder. Veja a <a href="/privacidade">política de privacidade</a>.</p></form><ul class="dicas">{dicas}</ul></div>''', '/suporte')


FIXAS = {'/guias': _guias(), '/termos': _termos(), '/privacidade': _privacidade(), '/suporte': _suporte(), **{'/guias/' + k: _guia(k) for k in GUIAS}}
ENDERECOS = {'/', '/licitacoes', '/licitacoes/dispensas', '/precos', *('/precos/' + k for k, v in CATEGORIAS.items() if v[1]), *FIXAS, *('/licitacoes/' + k for k in CATEGORIAS), *('/licitacoes/' + u.lower() for u in NOMES)}
PRONTAS = {**FIXAS, 'app': moldura('Painel | Edital de TI', 'Suas licitações de TI.', '<p class="carregando">Carregando…</p><noscript>Ative o JavaScript para usar o painel.</noscript>', '/painel', app=True),
           '404': moldura('Página não encontrada', 'Esta página não existe.', faixa('Esta página não existe', 'O endereço mudou, ou a licitação saiu da nossa base.') + '<div class="miolo secao acoes"><a class="botao" href="/licitacoes">Ver licitações abertas</a><a class="leve" href="/">Ir para o início</a></div>', '/', indexar=False)}


def resposta(nome, codigo=200):
    return pronta(PRONTAS[nome], codigo)


for _c in FIXAS:
    rotas.add_api_route(_c, (lambda c: lambda: resposta(c))(_c), methods=['GET', 'HEAD'])


@rotas.get('/painel')
def tela_app():
    return resposta('app')


@rotas.get('/robots.txt')
def robos():
    return Response(f'User-agent: *\nDisallow: /api/\nDisallow: /painel\nDisallow: /agenda/\nSitemap: {SITE}/sitemap.xml\n', media_type='text/plain')


@rotas.get('/sitemap.xml')
@guardada
async def mapa(req: Request):
    abertas = await req.app.state.banco.fetch('SELECT c.id FROM compras c WHERE ' + consulta.ABERTAS + 'AND (c.pelo_texto IS NOT NULL OR EXISTS (SELECT 1 FROM itens i WHERE i.compra = c.id)) ORDER BY c.publicada DESC LIMIT 5000')
    precos = [p['caminho'] for p in await consulta.produtos(req.app.state.banco)]
    pares = Counter(f"/licitacoes/{k}/{c['uf'].lower()}" for c in await consulta.abertas(req.app.state.banco) for k in c['categorias'] or [] if c['uf'] in NOMES)
    return Response('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + ''.join(f'<url><loc>{SITE}{p}</loc></url>' for p in [*sorted([*ENDERECOS, '/panorama']), *precos, *sorted(k for k, n in pares.items() if n >= 3), *(f"/licitacao/{c['id']}" for c in abertas)]) + '</urlset>', media_type='application/xml')


@rotas.get(f'/{INDEXNOW}.txt')
def indexnow():
    return Response(INDEXNOW, media_type='text/plain')


@rotas.get('/sw.js')
def sw():
    return FileResponse(TELA / 'sw.js', headers={'Cache-Control': 'no-cache'})


@rotas.get('/app.webmanifest')
def manifesto():
    return Response(json.dumps({'name': 'Edital de TI', 'short_name': 'Edital de TI', 'start_url': '/painel', 'display': 'standalone', 'background_color': '#ffffff', 'theme_color': '#141b26', 'icons': [{'src': '/tela/icone.png', 'sizes': '192x192', 'type': 'image/png'}]}), media_type='application/manifest+json')


TIPOS = {f.name for f in TELA.iterdir()}


@rotas.get('/tela/{nome}')
def arquivo(nome: str):
    if nome not in TIPOS:
        return Response(status_code=404)
    return FileResponse(TELA / nome, headers={'Cache-Control': 'public, max-age=31536000, immutable' if nome.endswith(('.css', '.js', '.woff2')) else 'public, max-age=86400'})

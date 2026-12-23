import asyncio
import datetime as dt
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import time
import uuid
import weakref
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Annotated
from urllib.parse import urlsplit

import asyncpg
import httpx
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pywebpush import WebPushException, webpush

from . import banco, coleta, consulta, correio, pagamento, paginas, pncp, precos  # noqa: F401  precos registra as rotas dele em paginas
from .pagamento import PLANOS

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
logging.getLogger('httpx').setLevel(logging.ERROR)
log = logging.getLogger('edital')
DURACAO, TESTE = 7 * 86400, 7  # segundos da sessão; dias de teste grátis
# Só os serviços de notificação dos navegadores: o endereço vem do cliente e o servidor vai chamá-lo.
NAVEGADORES = ('fcm.googleapis.com', 'updates.push.services.mozilla.com', 'web.push.apple.com')


async def anunciar(b):
    """Conta ao Bing e aos outros buscadores do IndexNow as páginas que nasceram ou ganharam itens desde o último aviso."""
    agora, desde = await b.fetchval('SELECT now()'), await b.fetchval("SELECT max(criado) FROM eventos WHERE tipo = 'indexnow'")
    novas = await b.fetch('SELECT c.id FROM compras c WHERE ' + consulta.ABERTAS + 'AND (c.pelo_texto IS NOT NULL OR EXISTS (SELECT 1 FROM itens i WHERE i.compra = c.id)) AND greatest(c.criado, c.itens_em) > $1 ORDER BY c.criado DESC LIMIT 5000',
                          (desde or agora - dt.timedelta(days=1)) - dt.timedelta(minutes=10))  # folga para o que estava sendo gravado durante o aviso anterior
    if not novas:
        return 0
    lista = [f'{paginas.SITE}{p}' for p in ('/', '/licitacoes', '/licitacoes/dispensas', '/panorama')] + [f"{paginas.SITE}/licitacao/{c['id']}" for c in novas]
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(os.environ.get('INDEXNOW_URL', 'https://api.indexnow.org/indexnow'), json={'host': urlsplit(paginas.SITE).hostname, 'key': paginas.INDEXNOW, 'keyLocation': f'{paginas.SITE}/{paginas.INDEXNOW}.txt', 'urlList': lista})
    if r.status_code not in (200, 202):
        raise httpx.HTTPError(f'IndexNow respondeu {r.status_code}')
    await b.execute("INSERT INTO eventos (tipo, criado, dados) VALUES ('indexnow', $1, $2)", agora, {'n': len(novas)})
    log.info('indexnow: %s licitações avisadas', len(novas))
    return len(novas)


async def _coletas(app):
    while True:
        try:
            u = await app.state.banco.fetchrow("SELECT criado, (dados->>'erros')::int AS erros FROM eventos WHERE tipo = 'coleta' ORDER BY id DESC LIMIT 1")
            falta = (1200 if u['erros'] else 3 * 3600) - (dt.datetime.now(dt.UTC) - u['criado']).total_seconds() if u else 0
            if falta > 0:
                await asyncio.sleep(falta)
            await coleta.coletar(app.state.banco, pagamento.hoje())
            try:
                await anunciar(app.state.banco)
            except httpx.HTTPError as e:  # o aviso é um extra: sem ele, a próxima coleta avisa tudo de uma vez
                log.warning('indexnow não aceitou: %s', e or type(e).__name__)
        except Exception as e:
            log.exception('coleta falhou: %s', type(e).__name__)
            await asyncio.sleep(900)


async def _varreduras(app):
    """PNCP: a volta leva cerca de uma hora e meia, e os itens novos vêm depois dela. Recomeça 9 horas depois do fim, ou em 3 se falhou."""
    while True:
        try:
            await pncp.rever(app.state.banco)
            await pncp.buscar_itens(app.state.banco)
            u = await app.state.banco.fetchrow("SELECT criado, (dados->>'erros')::int AS erros FROM eventos WHERE tipo = 'pncp' ORDER BY id DESC LIMIT 1")
            falta = (3 if u['erros'] else 9) * 3600 - (dt.datetime.now(dt.UTC) - u['criado']).total_seconds() if u else 0
            if falta > 0:
                await asyncio.sleep(falta)
            await pncp.varrer(app.state.banco, pagamento.hoje())
        except Exception as e:
            log.exception('pncp falhou: %s', type(e).__name__)
            await asyncio.sleep(3600)


@asynccontextmanager
async def vida(app):
    pagamento.conferir()
    app.state.banco = await banco.abrir()
    app.state.avisos = set()
    lacos = [asyncio.create_task(f(app)) for f in (_coletas, _varreduras)] if os.environ.get('COLETAR', 'sim') == 'sim' else []
    yield
    for laco in lacos:
        laco.cancel()
    await app.state.banco.close()


app = FastAPI(lifespan=vida, docs_url=None, redoc_url=None, openapi_url=None)
_tentativas = defaultdict(deque)
_NINGUEM = banco.embaralhar('ninguem')
_travas = weakref.WeakValueDictionary()


@app.middleware('http')
async def cabecalhos(req, seguir):
    r = await seguir(req)
    r.headers.setdefault('Content-Security-Policy', "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self';"
                         " connect-src 'self'; manifest-src 'self'; worker-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
    r.headers['X-Content-Type-Options'] = 'nosniff'
    if req.url.path.startswith('/api'):
        r.headers['Cache-Control'] = 'no-store'
    return r


@app.exception_handler(HTTPException)
async def erro_http(req, e):
    return JSONResponse({'erro': e.detail}, e.status_code)


@app.exception_handler(404)
async def nao_achou(req, e):
    if req.url.path.startswith(('/api', '/interno', '/webhook')):
        return JSONResponse({'erro': getattr(e, 'detail', 'Não encontrado.')}, 404)
    return paginas.resposta('404', 404)


def _assinar(texto):
    return hmac.new(os.environ['SESSAO_SEGREDO'].encode(), texto.encode(), hashlib.sha256).hexdigest()


def _abrir_sessao(res, cliente, versao):
    texto = f'{cliente}.{versao}.{int(time.time()) + DURACAO}'
    res.set_cookie('sessao', f'{texto}.{_assinar(texto)}', max_age=DURACAO, httponly=True, secure=True, samesite='strict')


async def logado(req: Request):
    texto, _, marca = req.cookies.get('sessao', '').rpartition('.')
    if not texto or not hmac.compare_digest(marca.encode(), _assinar(texto).encode()):
        raise HTTPException(401, 'Entre para continuar.')
    cliente, versao, prazo = texto.split('.')
    c = await req.app.state.banco.fetchrow('SELECT * FROM clientes WHERE id = $1 AND versao = $2', uuid.UUID(cliente), int(versao))
    if not c or int(prazo) < time.time():
        raise HTTPException(401, 'Entre para continuar.')
    if req.method != 'GET' and req.headers.get('x-vinco') != '1':
        raise HTTPException(403, 'Pedido recusado.')
    return c


Cliente = Annotated[asyncpg.Record, Depends(logado)]


async def administrador(c: Cliente):
    if c['id'] != banco.ADMIN:
        raise HTTPException(403, 'Só o administrador pode fazer isso.')


def interno(req: Request):
    if not hmac.compare_digest(req.headers.get('x-interno-token', '').encode(), os.environ['TOKEN_INTERNO'].encode()):
        raise HTTPException(403, 'Pedido recusado.')


def _origem(req):
    """Em IPv6, quem ataca tem uma rede inteira à disposição: conta a rede, não o endereço."""
    v = req.headers.get('x-real-ip') or req.client.host
    try:
        return str(ipaddress.ip_network(f'{v}/64', strict=False)) if ':' in v else v
    except ValueError:
        return v


def _limitar(req, assunto, maximo):
    chave = assunto, _origem(req)
    agora, fila = time.time(), _tentativas[chave]
    while fila and fila[0] < agora - 900:
        fila.popleft()
    if len(fila) >= maximo:
        raise HTTPException(429, 'Muitas tentativas. Espere 15 minutos.')
    if len(_tentativas) > 10000:
        for k in [k for k, f in _tentativas.items() if not f or f[-1] < agora - 900]:
            del _tentativas[k]
    fila = _tentativas[chave]
    fila.append(agora)
    return fila


def proprio(req: Request):
    """Outro site consegue enviar um formulário para cá, mas não com este cabeçalho."""
    if req.headers.get('x-vinco') != '1':
        raise HTTPException(403, 'Pedido recusado.')


async def _dados(req):
    corpo = b''
    async for parte in req.stream():
        corpo += parte
        if len(corpo) > 400_000:
            raise HTTPException(413, 'Texto grande demais.')
    try:
        d = json.loads(corpo)
    except ValueError as e:
        raise HTTPException(400, 'Pedido inválido.') from e
    if not isinstance(d, dict):
        raise HTTPException(400, 'Pedido inválido.')
    return d


def _texto(d, campo, maximo=500):
    v = d.get(campo)
    return re.sub(r'[\x00-\x08\x0b-\x1f]', '', v).strip()[:maximo] if isinstance(v, str) else ''


def _uuid(v):
    try:
        return uuid.UUID(str(v))
    except ValueError as e:
        raise HTTPException(404, 'Não encontrado.') from e


def _trava(cliente):
    """Uma contratação por vez em cada conta: duas abas não criam duas cobranças."""
    return _travas.setdefault(cliente, asyncio.Lock())


def _senha_nova(d, campo='senha'):
    s = d.get(campo)
    if not isinstance(s, str) or not 10 <= len(s) <= 200:
        raise HTTPException(400, 'A senha precisa ter de 10 a 200 caracteres.')
    return s


def avisar(app, evento, **dados):
    async def enviar():
        try:
            async with httpx.AsyncClient(timeout=10) as c:
                (await c.post(os.environ.get('N8N_URL', 'http://n8n:5678') + '/webhook/edital', json={'evento': evento, **dados},
                              headers={'X-Vinco-Token': os.environ['TOKEN_WEBHOOK']})).raise_for_status()
        except httpx.HTTPError as e:
            log.warning('n8n não recebeu %s: %s', evento, type(e).__name__)
    t = asyncio.create_task(enviar())
    app.state.avisos.add(t)
    t.add_done_callback(app.state.avisos.discard)


@app.get('/saude')
async def saude(req: Request):
    await req.app.state.banco.fetchval('SELECT 1')
    return {'situacao': 'ok'}


# Contas

@app.post('/api/cadastrar', dependencies=[Depends(proprio)])
async def cadastrar(req: Request, res: Response):
    _limitar(req, 'cadastro', 10)
    d = await _dados(req)
    email, nome = _texto(d, 'email', 200).lower(), _texto(d, 'nome', 120)
    if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email):
        raise HTTPException(400, 'Confira o e-mail.')
    if not nome:
        raise HTTPException(400, 'Informe seu nome.')
    if d.get('aceite') is not True:
        raise HTTPException(400, 'Leia e aceite os termos para criar a conta.')
    senha, ident = await asyncio.to_thread(banco.embaralhar, _senha_nova(d)), uuid.uuid4()
    antes = await req.app.state.banco.fetchval('SELECT inicio FROM testes WHERE marca = $1', _assinar('teste:' + email))
    try:
        await req.app.state.banco.execute('INSERT INTO clientes (id, email, nome, telefone, senha, origem, criado) VALUES ($1, $2, $3, $4, $5, $6, coalesce($7, now()))',
                                          ident, email, nome, _texto(d, 'telefone', 40), senha, _texto(d, 'origem', 60), antes)
    except asyncpg.UniqueViolationError as e:
        raise HTTPException(409, 'Já existe uma conta com este e-mail.') from e
    _abrir_sessao(res, ident, 1)
    avisar(req.app, 'cadastro', cliente=str(ident))
    _depois(req.app, _pedir_confirmacao(req.app.state.banco, ident))
    return {'ok': True}


@app.post('/api/entrar', dependencies=[Depends(proprio)])
async def entrar(req: Request, res: Response):
    # Conta antes de conferir: pedidos simultâneos não escapam do limite. Acertar devolve só a própria tentativa.
    fila, d = _limitar(req, 'entrar', 8), await _dados(req)
    c = await req.app.state.banco.fetchrow('SELECT * FROM clientes WHERE email = $1', _texto(d, 'email', 200).lower())
    certa = await asyncio.to_thread(banco.senha_confere, str(d.get('senha', ''))[:200], c['senha'] if c else _NINGUEM)
    if not c or not certa:
        raise HTTPException(401, 'E-mail ou senha incorretos.')
    if fila:
        fila.pop()
    _abrir_sessao(res, c['id'], c['versao'])
    return {'ok': True}


@app.post('/api/sair', dependencies=[Depends(proprio)])
async def sair(res: Response):
    res.delete_cookie('sessao')
    return {'ok': True}


async def _conferir_senha(req, eu, senha):
    fila = _limitar(req, 'entrar', 8)
    if not await asyncio.to_thread(banco.senha_confere, str(senha or '')[:200], eu['senha']):
        raise HTTPException(400, 'A senha não confere.')
    if fila:
        fila.pop()


@app.post('/api/senha')
async def trocar_senha(req: Request, res: Response, eu: Cliente):
    d = await _dados(req)
    await _conferir_senha(req, eu, d.get('atual'))
    nova = await asyncio.to_thread(banco.embaralhar, _senha_nova(d, 'nova'))
    _abrir_sessao(res, eu['id'], await req.app.state.banco.fetchval('UPDATE clientes SET senha = $2, versao = versao + 1 WHERE id = $1 RETURNING versao', eu['id'], nova))
    return {'ok': True}


# E-mail: confirmar o endereço, trocar a senha perdida e parar de receber

def _depois(app, tarefa):
    t = asyncio.create_task(tarefa)
    app.state.avisos.add(t)
    t.add_done_callback(app.state.avisos.discard)


def _bilhete(tipo, c, segundos):
    """Vai no link do e-mail, depois do #: não passa pelo servidor nem fica em registro de acesso."""
    texto = f"{tipo}.{c['id']}.{c['versao']}.{int(time.time()) + segundos}"
    return f"{texto}.{_assinar('correio:' + texto)}"


async def _do_bilhete(b, tipo, bilhete):
    texto, _, marca = str(bilhete or '')[:300].rpartition('.')
    if not texto.startswith(tipo + '.') or not hmac.compare_digest(marca.encode(), _assinar('correio:' + texto).encode()):
        raise HTTPException(400, 'Este link não vale. Peça outro.')
    _, cliente, versao, prazo = texto.split('.')
    c = await b.fetchrow('SELECT * FROM clientes WHERE id = $1', uuid.UUID(cliente))
    # O link de senha vale uma vez: trocar a senha muda a versão da conta.
    if not c or int(prazo) < time.time() or (tipo == 'senha' and c['versao'] != int(versao)):
        raise HTTPException(400, 'Este link venceu ou já foi usado. Peça outro.')
    return c


async def _pedir_confirmacao(b, cliente):
    if not correio.LIGADO:
        return False
    c = await b.fetchrow("UPDATE clientes SET pediu_confirmar = now() WHERE id = $1 AND confirmado IS NULL AND (pediu_confirmar IS NULL OR pediu_confirmar < now() - interval '5 minutes') RETURNING *", cliente)
    return bool(c) and await correio.enviar(c['email'], 'Confirme seu e-mail', [
        'Falta um passo para receber todo dia, às 7h, as licitações novas do seu perfil.', {'botao': 'Confirmar meu e-mail', 'link': f"{paginas.SITE}/painel#confirmar={_bilhete('confirmar', c, 7 * 86400)}"}, 'O link vale por 7 dias.'],
        ['Alguém criou uma conta no Edital de TI com este endereço. Se não foi você, ignore esta mensagem: sem a confirmação, não enviamos o resumo.'])


@app.post('/api/correio/confirmar', dependencies=[Depends(proprio)])
async def confirmar_email(req: Request):
    _limitar(req, 'bilhete', 30)
    b = req.app.state.banco
    c = await _do_bilhete(b, 'confirmar', (await _dados(req)).get('bilhete'))
    await b.execute('UPDATE clientes SET confirmado = coalesce(confirmado, now()) WHERE id = $1', c['id'])
    return {'ok': True}


@app.post('/api/correio/reenviar')
async def reenviar_confirmacao(req: Request, eu: Cliente):
    if eu['confirmado']:
        return {'ok': True}
    if eu['pediu_confirmar'] and eu['pediu_confirmar'] > dt.datetime.now(dt.UTC) - dt.timedelta(minutes=5):
        raise HTTPException(429, 'Acabamos de enviar. Veja também o spam e, se não chegar, peça de novo em 5 minutos.')
    if not await _pedir_confirmacao(req.app.state.banco, eu['id']):
        raise HTTPException(502, 'O e-mail não saiu agora. Tente de novo em 5 minutos.')
    return {'ok': True}


@app.post('/api/correio/avisos')
async def avisos_por_email(req: Request, eu: Cliente):
    await req.app.state.banco.execute('UPDATE clientes SET por_email = $2 WHERE id = $1', eu['id'], (await _dados(req)).get('ligado') is True)
    return {'ok': True}


@app.post('/api/correio/parar')
async def parar_email(req: Request, bilhete: str = ''):
    """O Gmail e o Outlook chamam este endereço quando a pessoa clica em cancelar inscrição, sem sessão nem cabeçalho nosso."""
    _limitar(req, 'bilhete', 30)
    b = req.app.state.banco
    await b.execute('UPDATE clientes SET por_email = false WHERE id = $1', (await _do_bilhete(b, 'parar', bilhete))['id'])
    return {'ok': True}


async def _mandar_senha(b, email):
    c = await b.fetchrow("UPDATE clientes SET pediu_senha = now() WHERE email = $1 AND id <> $2 AND (pediu_senha IS NULL OR pediu_senha < now() - interval '5 minutes') RETURNING *", email, banco.ADMIN)
    if c:
        await correio.enviar(c['email'], 'Crie uma senha nova', ['Recebemos um pedido para trocar a senha da sua conta no Edital de TI.', {'botao': 'Criar senha nova', 'link': f"{paginas.SITE}/painel#senha={_bilhete('senha', c, 3600)}"}, 'O link vale por 1 hora e funciona uma vez.'],
                             ['Se não foi você, ignore esta mensagem. Sua senha continua a mesma.'])


@app.post('/api/senha/pedir', dependencies=[Depends(proprio)])
async def pedir_senha(req: Request):
    """A resposta é a mesma com ou sem conta, para não revelar quem é cliente."""
    _limitar(req, 'senha', 5)
    if not correio.LIGADO:
        raise HTTPException(503, 'O envio de e-mail está em manutenção. Peça a senha nova pelo suporte, no link abaixo.')
    _depois(req.app, _mandar_senha(req.app.state.banco, _texto(await _dados(req), 'email', 200).lower()))
    return {'ok': True}


@app.post('/api/senha/nova', dependencies=[Depends(proprio)])
async def criar_senha(req: Request, res: Response):
    _limitar(req, 'bilhete', 30)
    d, b = await _dados(req), req.app.state.banco
    c = await _do_bilhete(b, 'senha', d.get('bilhete'))
    nova = await asyncio.to_thread(banco.embaralhar, _senha_nova(d, 'nova'))
    # Quem abriu o link provou que o e-mail é dele.
    versao = await b.fetchval('UPDATE clientes SET senha = $2, versao = versao + 1, confirmado = coalesce(confirmado, now()) WHERE id = $1 AND versao = $3 RETURNING versao', c['id'], nova, c['versao'])
    if not versao:
        raise HTTPException(400, 'Este link venceu ou já foi usado. Peça outro.')
    _abrir_sessao(res, c['id'], versao)
    return {'ok': True}


async def _encerrar(b, cliente):
    a = await b.fetchrow('SELECT * FROM assinaturas WHERE cliente = $1', cliente)
    if a and a['externo'] and a['situacao'] != 'cancelada':
        try:
            await pagamento.cancelar(a['externo'])
        except (httpx.HTTPError, RuntimeError, KeyError) as e:
            log.error('cancelamento falhou: %s', e)
            raise HTTPException(502, 'Não conseguimos cancelar a cobrança agora. Tente de novo em alguns minutos.') from e
        await b.execute("UPDATE assinaturas SET situacao = 'cancelada', link = NULL, mudado = now() WHERE cliente = $1", cliente)
    return a


@app.post('/api/apagar-conta')
async def apagar_conta(req: Request, res: Response, eu: Cliente):
    if eu['id'] == banco.ADMIN:
        raise HTTPException(400, 'A conta do administrador não pode ser apagada.')
    await _conferir_senha(req, eu, (await _dados(req)).get('senha'))
    await _encerrar(req.app.state.banco, eu['id'])
    # Fica só um código que não revela o e-mail, para o teste grátis valer uma vez.
    await req.app.state.banco.execute('INSERT INTO testes (marca, inicio) VALUES ($1, $2) ON CONFLICT DO NOTHING', _assinar('teste:' + eu['email']), eu['criado'])
    await req.app.state.banco.execute('DELETE FROM clientes WHERE id = $1', eu['id'])
    await req.app.state.banco.execute('DELETE FROM tarefas WHERE strpos(chave, $1) > 0', str(eu['id']))
    res.delete_cookie('sessao')
    return {'ok': True}


# Acesso e perfil

async def _acesso(b, eu):
    """Devolve até quando a conta pode usar: teste grátis, assinatura ou, para o administrador, sempre."""
    if eu['id'] == banco.ADMIN:
        return dt.date(2099, 1, 1)
    ate = eu['criado'].astimezone(dt.timezone(dt.timedelta(hours=-3))).date() + dt.timedelta(days=TESTE)
    pago = await b.fetchval('SELECT valida_ate FROM assinaturas WHERE cliente = $1', eu['id'])
    return max(ate, pago or ate)


async def assinante(req: Request, eu: Cliente):
    if await _acesso(req.app.state.banco, eu) < pagamento.hoje():
        raise HTTPException(402, 'Seu teste terminou. Assine para continuar vendo as licitações do seu perfil.')
    return eu


Assinante = Annotated[asyncpg.Record, Depends(assinante)]


@app.get('/api/estado')
async def estado(req: Request, eu: Cliente):
    b = req.app.state.banco
    a, ate = await b.fetchrow('SELECT situacao, valida_ate, link, externo FROM assinaturas WHERE cliente = $1', eu['id']), await _acesso(b, eu)
    return {'nome': eu['nome'], 'email': eu['email'], 'admin': eu['id'] == banco.ADMIN, 'teste': eu['teste'], 'modo': pagamento.MODO, 'perfil': eu['perfil'], 'agenda': eu['agenda'],
            'assinatura': {k: v for k, v in a.items() if k != 'externo'} if a else None, 'renovar': bool(a and a['situacao'] == 'ativa' and _renova(a)), 'ate': ate, 'liberado': ate >= pagamento.hoje(), 'centavos': PLANOS['mensal'][1], 'aparelhos': await b.fetchval('SELECT count(*) FROM aparelhos WHERE cliente = $1', eu['id']),
            'categorias': {k: v[0] for k, v in coleta.CATEGORIAS.items()}, 'ufs': consulta.UFS, 'chave': os.environ.get('PUSH_PUBLICA', ''),
            'correio': correio.LIGADO, 'confirmado': bool(eu['confirmado']), 'por_email': eu['por_email'], 'link_enviado': bool(eu['pediu_confirmar'])}


def _reais(d, campo):
    v = d.get(campo)
    if v in (None, ''):
        return None
    if type(v) is not int or not 0 <= v < 10**13:
        raise HTTPException(400, 'Confira os valores.')
    return v


@app.put('/api/perfil')
async def salvar_perfil(req: Request, eu: Cliente):
    d = await _dados(req)
    palavras = lambda c: [p for p in (t.strip()[:60] for t in _texto(d, c, 600).split(',')) if p][:20]
    lista = lambda c, certos: [v for v in certos if v in (d.get(c) if isinstance(d.get(c), list) else [])]
    perfil = {'categorias': lista('categorias', coleta.CATEGORIAS), 'ufs': lista('ufs', consulta.UFS), 'minimo': _reais(d, 'minimo'), 'maximo': _reais(d, 'maximo'),
              'so': palavras('so'), 'fora': palavras('fora'), 'dispensa': d.get('dispensa') is not False}
    if not perfil['categorias']:
        raise HTTPException(400, 'Escolha pelo menos uma categoria.')
    if perfil['minimo'] and perfil['maximo'] and perfil['minimo'] > perfil['maximo']:
        raise HTTPException(400, 'O valor mínimo está maior que o máximo.')
    b = req.app.state.banco
    await b.execute('UPDATE clientes SET perfil = $2 WHERE id = $1', eu['id'], perfil)
    return {'total': len(await consulta.do_perfil(b, eu['id'], perfil))}


# Licitações do perfil

@app.get('/api/licitacoes')
async def licitacoes(req: Request, eu: Assinante, aba: str = 'novas', uf: str = '', cidade: str = '', ordem: str = ''):
    b = req.app.state.banco
    if aba not in ('novas', 'salva', 'descartada'):
        raise HTTPException(400, 'Aba inválida.')
    r = await (consulta.do_perfil(b, eu['id'], eu['perfil']) if aba == 'novas' else consulta.marcadas(b, eu['id'], aba))
    lugares, r = consulta.lugares(r), consulta.ajusta(r, uf, cidade[:80], ordem)
    return {'total': len(r), 'lista': r[:200], 'lugares': lugares}


@app.get('/api/licitacoes/{ident}')
async def licitacao(ident: str, req: Request, eu: Assinante):
    c = await consulta.uma(req.app.state.banco, ident, eu['id'])
    if not c:
        raise HTTPException(404, 'Licitação não encontrada.')
    return c


@app.post('/api/licitacoes/{ident}/marcar')
async def marcar(ident: str, req: Request, eu: Assinante):
    d, b = await _dados(req), req.app.state.banco
    if d.get('estado') is None:
        await b.execute('DELETE FROM marcas WHERE cliente = $1 AND compra = $2', eu['id'], ident)
    elif d['estado'] in ('salva', 'descartada'):
        if not await b.fetchval('SELECT 1 FROM compras WHERE id = $1', ident):
            raise HTTPException(404, 'Licitação não encontrada.')
        await b.execute('INSERT INTO marcas (cliente, compra, estado, nota) VALUES ($1, $2, $3, $4) ON CONFLICT (cliente, compra) DO UPDATE SET estado = $3, nota = CASE WHEN $5 THEN $4 ELSE marcas.nota END', eu['id'], ident, d['estado'], _texto(d, 'nota', 1000), 'nota' in d)
    else:
        raise HTTPException(400, 'Marca inválida.')
    return {'ok': True}


@app.get('/agenda/{token}.ics')
async def agenda(token: str, req: Request):
    """O endereço secreto alimenta o Google Agenda, o Outlook ou o celular com os prazos das licitações salvas."""
    _limitar(req, 'agenda', 200)
    b = req.app.state.banco
    c = await b.fetchrow('SELECT * FROM clientes WHERE agenda = $1', _uuid(token))
    if not c:
        raise HTTPException(404, 'Agenda não encontrada.')
    salvas = await consulta.marcadas(b, c['id'], 'salva') if await _acesso(b, c) >= pagamento.hoje() else []
    return Response(consulta.calendario(salvas), media_type='text/calendar; charset=utf-8', headers={'Cache-Control': 'private, max-age=900'})


@app.post('/api/agenda')
async def trocar_agenda(req: Request, eu: Cliente):
    return {'agenda': await req.app.state.banco.fetchval('UPDATE clientes SET agenda = gen_random_uuid() WHERE id = $1 RETURNING agenda', eu['id'])}


# Notificações

@app.post('/api/aparelhos')
async def ligar_aparelho(req: Request, eu: Cliente):
    d, b = await _dados(req), req.app.state.banco
    endereco, chaves = _texto(d, 'endpoint', 1000), d.get('keys') if isinstance(d.get('keys'), dict) else {}
    u = urlsplit(endereco)
    if u.scheme != 'https' or u.port or not re.fullmatch(r'https://[a-z0-9.-]+/[A-Za-z0-9._~:/?=&%+-]+', endereco) or not (u.hostname in NAVEGADORES or (u.hostname or '').endswith('.notify.windows.com')) or not all(isinstance(chaves.get(k), str) and len(chaves[k]) < 200 for k in ('p256dh', 'auth')):
        raise HTTPException(400, 'Este navegador não é compatível com o aviso.')
    if await b.fetchval('SELECT count(*) FROM aparelhos WHERE cliente = $1', eu['id']) >= 10:
        raise HTTPException(409, 'Limite de 10 aparelhos. Desligue os avisos em algum deles.')
    await b.execute('INSERT INTO aparelhos (endereco, cliente, chaves) VALUES ($1, $2, $3) ON CONFLICT (endereco) DO UPDATE SET cliente = $2, chaves = $3', endereco, eu['id'], {k: chaves[k] for k in ('p256dh', 'auth')})
    return {'enviados': await _notificar(b, eu['id'], 'Avisos ligados', 'Todo dia às 7h você recebe aqui o resumo do seu perfil.', '/painel')}


@app.post('/api/aparelhos/desligar')
async def desligar_aparelhos(req: Request, eu: Cliente):
    await req.app.state.banco.execute('DELETE FROM aparelhos WHERE cliente = $1', eu['id'])
    return {'ok': True}


async def _notificar(b, cliente, titulo, texto, link):
    n = 0
    for a in await b.fetch('SELECT * FROM aparelhos WHERE cliente = $1', cliente):
        try:
            await asyncio.to_thread(webpush, {'endpoint': a['endereco'], 'keys': a['chaves']}, json.dumps({'titulo': titulo, 'texto': texto, 'link': link}),
                                    vapid_private_key=os.environ['PUSH_PRIVADA'], vapid_claims={'sub': paginas.SITE}, ttl=43200, timeout=10)
            n += 1
        except WebPushException as e:
            if e.response is not None and e.response.status_code in (404, 410):
                await b.execute('DELETE FROM aparelhos WHERE endereco = $1', a['endereco'])
            else:
                log.warning('notificação recusada: %s', e.response.status_code if e.response is not None else type(e).__name__)
        except Exception as e:
            log.warning('notificação falhou: %s', type(e).__name__)
    return n


async def _resumo_por_email(c, novas, prazos, titulo):
    reais = lambda v: f'R$ {v / 100:,.0f}'.replace(',', '.')
    quadro = lambda i: {'titulo': i['titulo'][:180], 'link': f"{paginas.SITE}/licitacao/{i['id']}", 'texto': '. '.join(v for v in (
        f"{i['quem']}, {i['municipio']}/{i['uf']}", f"{reais(i['valor'])} em TI" if i['valor'] else f"{reais(i['estimado'])} na compra inteira" if i['estimado'] else 'Valor no edital',
        f"Propostas até {i['encerramento']:%d/%m às %H:%M}" if i['encerramento'] else '') if v)}
    blocos = [*(['Das que você salvou, vencem até amanhã:', *map(quadro, prazos)] if prazos else []), *(['Novas no seu perfil:'] if prazos and novas else []), *map(quadro, novas[:8])]
    if len(novas) > 8:
        blocos.append(f'E mais {len(novas) - 8} no painel.')
    b = _bilhete('parar', c, 400 * 86400)
    return await correio.enviar(c['email'], titulo, [*blocos, {'botao': 'Abrir meu painel', 'link': f'{paginas.SITE}/painel?entrar'}],
                                ['Você recebe este resumo porque tem conta no Edital de TI. Confira sempre os dados no edital.', ('Parar de receber', f'{paginas.SITE}/painel#parar={b}')], f'{paginas.SITE}/api/correio/parar?bilhete={b}')


async def _avisar_todos(b):
    """Quem não recebeu por falha do serviço de notificações tem mais duas chances no dia."""
    for espera in (900, 3600, 0):
        try:
            enviados, falhas = await resumo_diario(b)
            log.info('resumo diário: %s enviados, %s sem entrega', enviados, falhas)
        except (asyncpg.PostgresError, OSError) as e:
            log.error('resumo diário falhou: %s', type(e).__name__)
            falhas = 1
        if not falhas or not espera:
            return
        await asyncio.sleep(espera)


async def resumo_diario(b):
    """Um aviso por dia, só se houver novidade ou prazo de licitação salva vencendo."""
    enviados, falhas, amanha = 0, 0, pagamento.hoje() + dt.timedelta(days=1)
    for c in await b.fetch('SELECT * FROM clientes c WHERE EXISTS (SELECT 1 FROM aparelhos a WHERE a.cliente = c.id) OR (c.confirmado IS NOT NULL AND c.por_email AND $1)', correio.LIGADO):
        if await _acesso(b, c) < pagamento.hoje():
            continue
        # Marca antes de enviar: se a rotina for chamada duas vezes, ninguém recebe repetido.
        agora = await b.fetchval('UPDATE clientes SET resumido = $2 WHERE id = $1 AND resumido IS DISTINCT FROM $2 RETURNING now()', c['id'], pagamento.hoje())
        if not agora:
            continue
        n, novas = None, [i for i in await consulta.do_perfil(b, c['id'], c['perfil']) if i['surgiu'] > c['avisado']]
        prazos = [i for i in await consulta.marcadas(b, c['id'], 'salva') if i['encerramento'] and pagamento.hoje() <= i['encerramento'].date() <= amanha]
        if novas or prazos:
            titulo = f"{len(novas)} {'nova licitação' if len(novas) == 1 else 'novas licitações'} no seu perfil" if novas else 'Prazo chegando'
            texto = (f"{len(prazos)} {'salva vence' if len(prazos) == 1 else 'salvas vencem'} até amanhã. " if prazos else '') + (novas[0]['titulo'][:110] if novas else prazos[0]['titulo'][:110])
            n = await _notificar(b, c['id'], titulo, texto, '/painel')
            if c['confirmado'] and c['por_email']:
                n += await _resumo_por_email(c, novas, prazos, titulo)
            enviados += n
        if n == 0:
            falhas += 1
            await b.execute('UPDATE clientes SET resumido = NULL WHERE id = $1', c['id'])
        else:
            await b.execute('UPDATE clientes SET avisado = $2 WHERE id = $1', c['id'], agora)
    return enviados, falhas


# Assinatura

def _documento_valido(n):
    if len(n) == 11 and n != n[0] * 11:
        pesos = [range(10, 1, -1), range(11, 1, -1)]
    elif len(n) == 14 and n != n[0] * 14:
        pesos = [[5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2], [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]]
    else:
        return False
    for p in pesos:
        resto = sum(int(a) * b for a, b in zip(n, p)) % 11
        if int(n[len(p)]) != (0 if resto < 2 else 11 - resto):
            return False
    return True


def _renova(a):
    """Pago por Pix e perto do fim: já pode pedir o próximo mês."""
    return not a['externo'] and a['valida_ate'] and a['valida_ate'] <= pagamento.hoje() + dt.timedelta(days=5)


@app.post('/api/assinar')
async def assinar(req: Request, eu: Cliente):
    _limitar(req, 'assinar', 10)
    d = await _dados(req)
    plano = d.get('plano')
    if plano not in PLANOS:
        raise HTTPException(400, 'Plano inválido.')
    async with _trava(eu['id']):
        return await _contratar(req, eu, plano, d)


async def _contratar(req, eu, plano, d):
    b = req.app.state.banco
    atual = await b.fetchrow('SELECT * FROM assinaturas WHERE cliente = $1', eu['id'])
    if atual and atual['situacao'] == 'ativa' and not _renova(atual):
        raise HTTPException(409, 'Você já tem uma assinatura ativa.')
    if pagamento.MODO == 'asaas' and not eu['teste']:
        if atual and atual['situacao'] == 'pendente' and atual['plano'] == plano and atual['link']:
            return {'link': atual['link']}
        documento = re.sub(r'\D', '', _texto(d, 'documento', 30))
        if not _documento_valido(documento):
            raise HTTPException(400, 'Confira o CPF ou o CNPJ de quem vai pagar.')
        await _encerrar(b, eu['id'])
        try:
            externo, link = await pagamento.criar(eu, plano, documento, await _acesso(b, eu))
        except (httpx.HTTPError, RuntimeError, KeyError) as e:
            log.error('assinatura falhou: %s', e)
            raise HTTPException(502, 'O meio de pagamento não respondeu. Tente de novo em alguns minutos.') from e
    else:
        externo = link = None
    await b.execute('INSERT INTO assinaturas (cliente, plano, situacao, externo, link) VALUES ($1, $2, $3, $4, $5) ON CONFLICT (cliente)'
                    ' DO UPDATE SET plano = $2, situacao = $3, externo = $4, link = $5, mudado = now()', eu['id'], plano, 'pendente', externo, link)
    avisar(req.app, 'pedido', cliente=str(eu['id']), plano=plano)
    return {'link': link}


async def _pagar(b, cliente, plano, ident, centavos, modo, ate, solto=False):
    async with b.acquire() as c, c.transaction():
        novo = await c.fetchval('INSERT INTO pagamentos (id, cliente, plano, centavos, modo, ate) VALUES ($1, $2, $3, $4, $5, $6) ON CONFLICT DO NOTHING RETURNING id', ident, cliente, plano, centavos, modo, ate)
        if novo and solto:  # cobrança de uma assinatura já trocada: vale o acesso, sem mexer no pedido atual
            await c.execute('UPDATE assinaturas SET valida_ate = greatest(valida_ate, $2) WHERE cliente = $1', cliente, ate)
        elif novo:
            await c.execute("INSERT INTO assinaturas (cliente, plano, situacao, valida_ate) VALUES ($1, $2, 'ativa', $3) ON CONFLICT (cliente) DO UPDATE SET plano = $2,"
                            " situacao = CASE WHEN assinaturas.situacao = 'cancelada' AND assinaturas.externo IS NOT NULL THEN 'cancelada' ELSE 'ativa' END,"
                            ' valida_ate = greatest(assinaturas.valida_ate, $3), mudado = now()', cliente, plano, ate)
    return bool(novo)


async def _estornar(b, ident):
    """Dinheiro devolvido, período devolvido. Vale o que sobrar de outros pagamentos."""
    cliente = await b.fetchval('UPDATE pagamentos SET estornado = true WHERE id = $1 AND NOT estornado RETURNING cliente', ident)
    if not cliente:
        return False
    resto = await b.fetchrow('SELECT plano, ate FROM pagamentos WHERE cliente = $1 AND NOT estornado AND ate >= $2 ORDER BY ate DESC LIMIT 1', cliente, pagamento.hoje())
    situacao = await b.fetchval('UPDATE assinaturas SET valida_ate = $2, mudado = now() WHERE cliente = $1 RETURNING situacao', cliente,
                                resto['ate'] if resto else pagamento.hoje() - dt.timedelta(days=1))
    if not resto and situacao in ('ativa', 'atrasada'):  # quem recebeu tudo de volta não é cobrado de novo
        try:
            await _encerrar(b, cliente)
            await b.execute("UPDATE assinaturas SET situacao = 'cancelada', link = NULL WHERE cliente = $1", cliente)
        except HTTPException:
            log.error('estorno %s: a assinatura no meio de pagamento precisa ser cancelada à mão', ident)
            await b.execute("INSERT INTO eventos (tipo, dados) VALUES ('estorno_sem_cancelar', $1)", {'cobranca': ident})
    return True


@app.post('/api/simular-pagamento')
async def simular(req: Request, eu: Cliente):
    if not eu['teste']:
        raise HTTPException(403, 'Só contas de teste podem simular pagamento.')
    a = await req.app.state.banco.fetchrow("SELECT * FROM assinaturas WHERE cliente = $1 AND situacao = 'pendente'", eu['id'])
    if not a:
        raise HTTPException(409, 'Não há pedido aguardando pagamento.')
    await _pagar(req.app.state.banco, eu['id'], a['plano'], f'teste-{uuid.uuid4()}', PLANOS[a['plano']][1], 'teste', pagamento.hoje() + dt.timedelta(days=31))
    avisar(req.app, 'pagamento', cliente=str(eu['id']), plano=a['plano'])
    return {'ok': True}


@app.post('/api/cancelar')
async def cancelar(req: Request, eu: Cliente):
    b = req.app.state.banco
    a = await _encerrar(b, eu['id'])
    if not a or a['situacao'] == 'cancelada':
        raise HTTPException(409, 'Não há assinatura para cancelar.')
    await b.execute("UPDATE assinaturas SET situacao = 'cancelada', link = NULL, mudado = now() WHERE cliente = $1", eu['id'])
    avisar(req.app, 'cancelamento', cliente=str(eu['id']))
    return {'valida_ate': a['valida_ate']}


async def _solto(b, p):
    """Boleto pago depois de trocar de plano: a assinatura mudou, mas o dinheiro é do cliente."""
    try:
        cliente = uuid.UUID(str(p.get('externalReference')))
    except ValueError:
        return None
    plano = next((k for k, v in PLANOS.items() if v[1] == round(float(p.get('value') or 0) * 100)), None)
    return {'cliente': cliente, 'plano': plano} if plano and await b.fetchval('SELECT 1 FROM assinaturas WHERE cliente = $1', cliente) else None


@app.post('/webhook/asaas')
async def webhook(req: Request):
    certo = os.environ.get('ASAAS_WEBHOOK_TOKEN', '')
    if pagamento.MODO != 'asaas' or not hmac.compare_digest(req.headers.get('asaas-access-token', '').encode(), certo.encode()):
        raise HTTPException(403, 'Pedido recusado.')
    d, b = await _dados(req), req.app.state.banco
    p, evento = d.get('payment') or {}, d.get('event')
    a = await b.fetchrow('SELECT * FROM assinaturas WHERE externo = $1', str(p.get('subscription') or ''))
    solto = None if a else await _solto(b, p)
    if (a or solto) and evento in pagamento.PAGO:
        a = a or solto
        if await _pagar(b, a['cliente'], a['plano'], str(p['id']), round(float(p['value']) * 100), 'asaas', pagamento.validade(p['dueDate']), bool(solto)):
            avisar(req.app, 'pagamento', cliente=str(a['cliente']), plano=a['plano'])
    elif a and evento == 'PAYMENT_OVERDUE':
        if await b.fetchval("UPDATE assinaturas SET situacao = 'atrasada', link = coalesce($2, link), mudado = now() WHERE cliente = $1 AND situacao IN ('ativa', 'pendente') RETURNING 1", a['cliente'], p.get('invoiceUrl')):
            avisar(req.app, 'atraso', cliente=str(a['cliente']), plano=a['plano'])
    elif evento in pagamento.DESFEITO:
        await _estornar(b, str(p.get('id')))
    await b.execute("INSERT INTO eventos (tipo, dados) VALUES ('asaas', $1)", {'evento': evento, 'cobranca': p.get('id'), 'conhecida': bool(a or solto)})
    return {'ok': True}


# Contatos, visitas e rotinas de venda

@app.post('/api/contato')
async def contato(req: Request):
    _limitar(req, 'contato', 6)
    d = await _dados(req)
    nome, meio = _texto(d, 'nome', 120), _texto(d, 'contato', 200)
    if not nome or len(meio) < 6:
        raise HTTPException(400, 'Informe seu nome e um e-mail ou WhatsApp.')
    if d.get('site'):  # campo invisível, só robôs preenchem
        return {'ok': True}
    ident = await req.app.state.banco.fetchval('INSERT INTO contatos (nome, contato, mensagem, origem) VALUES ($1, $2, $3, $4) RETURNING id',
                                               nome, meio, _texto(d, 'mensagem', 3000), _texto(d, 'origem', 60))
    avisar(req.app, 'contato', contato=ident)
    return {'ok': True}


@app.post('/api/visita')
async def visita(req: Request):
    _limitar(req, 'visita', 200)
    d = await _dados(req)
    pagina = '/licitacoes' if _texto(d, 'pagina', 80).startswith('/licitacao/') else _texto(d, 'pagina', 80)
    origem = re.sub(r'[^a-z0-9._-]', '', _texto(d, 'origem', 60).lower())
    if pagina in paginas.ENDERECOS:
        await req.app.state.banco.execute('INSERT INTO visitas (dia, pagina, origem) VALUES ($1, $2, $3) ON CONFLICT (dia, pagina, origem) DO UPDATE SET n = visitas.n + 1',
                                          pagamento.hoje(), pagina, origem or 'direto')
    return {'ok': True}


MENSAGENS = {
    'cadastro': ('Dar boas-vindas', 'Olá, {nome}. Vi que você criou a conta no Edital de TI. Se me disser o que sua empresa vende e em quais estados, eu ajudo a ajustar o perfil para chegar só o que serve.'),
    'contato': ('Responder contato', 'Olá, {nome}. Recebi sua mensagem pelo site do Edital de TI. Como posso ajudar?'),
    'pedido': ('Enviar o Pix e liberar o acesso', 'Olá, {nome}. Recebi seu pedido do Edital de TI, {valor} por mês. Envio os dados do Pix e libero o acesso assim que o pagamento entrar.'),
    'pagamento': ('Confirmar o pagamento', 'Olá, {nome}. Pagamento confirmado, acesso liberado por 31 dias. Se o perfil estiver trazendo algo que não serve, me diga e eu ajudo a ajustar.'),
    'atraso': ('Recuperar pagamento', 'Olá, {nome}. O pagamento do Edital de TI está em aberto. Seu perfil e as licitações salvas continuam guardados. Quer que eu reenvie a fatura?'),
    'renovacao': ('Renovar antes de vencer', 'Olá, {nome}. Seu acesso ao Edital de TI vai até {dia}. Para continuar sem pausa, são {valor} no Pix. Quer que eu envie os dados?'),
    'cancelamento': ('Perguntar o motivo da saída', 'Olá, {nome}. Sua assinatura foi cancelada e não haverá nova cobrança. Se puder dizer em uma frase o que faltou, isso nos ajuda a melhorar.'),
    'parado': ('Ajudar a montar o perfil', 'Olá, {nome}. Sua conta no Edital de TI está criada, mas falta escolher as categorias e os estados. Quer que eu ajude? Basta me dizer o que sua empresa vende.'),
    'fim-do-teste': ('Convidar para assinar', 'Olá, {nome}. Seu teste do Edital de TI está terminando. Alguma licitação serviu? Se quiser continuar, são {valor} por mês, sem fidelidade.'),
}


async def _tarefa(b, chave, tipo, nome, contato, **extra):
    titulo, texto = MENSAGENS[tipo]
    await b.execute('INSERT INTO tarefas (chave, titulo, contato, texto) VALUES ($1, $2, $3, $4) ON CONFLICT DO NOTHING', chave, titulo, contato, texto.format(nome=nome.split(' ')[0], valor='R$ 39,90', **extra))


@app.post('/interno/evento', dependencies=[Depends(interno)])
async def evento(req: Request):
    d, b = await _dados(req), req.app.state.banco
    tipo = d.get('evento')
    if tipo not in MENSAGENS:
        raise HTTPException(400, 'Evento desconhecido.')
    if tipo == 'contato':
        c = await b.fetchrow('SELECT * FROM contatos WHERE id = $1 AND NOT teste', int(d['contato']))
        if c:
            await _tarefa(b, f"contato-{c['id']}", tipo, c['nome'], c['contato'])
        return {'ok': True}
    c = await b.fetchrow('SELECT * FROM clientes WHERE id = $1 AND NOT teste', _uuid(d.get('cliente')))
    if c and not (tipo == 'pedido' and pagamento.MODO == 'asaas'):
        await _tarefa(b, f"{tipo}-{c['id']}-{pagamento.hoje()}", tipo, c['nome'], ' | '.join(v for v in (c['telefone'], c['email']) if v))
    return {'ok': True}


@app.post('/interno/rotina', dependencies=[Depends(interno)])
async def rotina(req: Request):
    """Chamada todo dia às 7h pelo n8n: manda o resumo e encontra quem parou, quem está no fim do teste e quem deve."""
    b = req.app.state.banco
    # O envio pode demorar mais do que o n8n espera, então segue em paralelo.
    t = asyncio.create_task(_avisar_todos(b))
    req.app.state.avisos.add(t)
    t.add_done_callback(req.app.state.avisos.discard)
    antes = await b.fetchval('SELECT count(*) FROM tarefas')
    base, meio = 'SELECT c.* FROM clientes c LEFT JOIN assinaturas a ON a.cliente = c.id WHERE NOT c.teste AND ', lambda c: ' | '.join(v for v in (c['telefone'], c['email']) if v)
    for c in await b.fetch(base + "c.criado BETWEEN now() - interval '6 days' AND now() - interval '1 day' AND c.perfil = '{}'"):
        await _tarefa(b, f"parado-{c['id']}", 'parado', c['nome'], meio(c))
    for c in await b.fetch(base + "c.criado BETWEEN now() - interval '20 days' AND now() - interval '6 days' AND a.cliente IS NULL"):
        await _tarefa(b, f"fim-do-teste-{c['id']}", 'fim-do-teste', c['nome'], meio(c))
    for c in await b.fetch(base + "a.situacao IN ('atrasada', 'pendente') AND a.mudado < now() - interval '3 days'"):
        await _tarefa(b, f"atraso-{c['id']}-{pagamento.hoje():%G-%V}", 'atraso', c['nome'], meio(c))
    for c in await b.fetch("SELECT c.*, a.valida_ate, a.plano FROM clientes c JOIN assinaturas a ON a.cliente = c.id WHERE NOT c.teste AND a.situacao = 'ativa' AND a.externo IS NULL AND a.valida_ate BETWEEN $1 AND $2", pagamento.hoje(), pagamento.hoje() + dt.timedelta(days=5)):
        await _tarefa(b, f"renovacao-{c['id']}-{c['valida_ate']}", 'renovacao', c['nome'], ' | '.join(v for v in (c['telefone'], c['email']) if v), dia=f"{c['valida_ate']:%d/%m}")
    await b.execute("DELETE FROM testes WHERE inicio < now() - interval '1 year'")
    # Contato resolvido e tarefa feita saem depois de seis meses.
    await b.execute("DELETE FROM contatos WHERE resolvido AND criado < now() - interval '180 days'")
    await b.execute("DELETE FROM tarefas WHERE feita AND criado < now() - interval '180 days'")
    # Acesso liberado à mão que venceu volta a ser pedido em aberto.
    await b.execute("UPDATE assinaturas SET situacao = 'atrasada', mudado = now() WHERE situacao = 'ativa' AND externo IS NULL AND valida_ate < $1", pagamento.hoje())
    return {'novas': await b.fetchval('SELECT count(*) FROM tarefas') - antes}


@app.post('/interno/erro', dependencies=[Depends(interno)])
async def erro_n8n(req: Request):
    await req.app.state.banco.execute("INSERT INTO eventos (tipo, dados) VALUES ('erro_n8n', $1)", await _dados(req))
    return {'ok': True}


@app.get('/api/admin', dependencies=[Depends(administrador)])
async def admin(req: Request):
    b = req.app.state.banco
    n, linhas = b.fetchval, lambda r: [dict(i) for i in r]
    real = "FROM pagamentos WHERE modo <> 'teste' AND NOT estornado"
    return {'numeros': {
        'visitas': await n('SELECT coalesce(sum(n), 0) FROM visitas'), 'contatos': await n('SELECT count(*) FROM contatos WHERE NOT teste'), 'cadastros': await n('SELECT count(*) FROM clientes WHERE NOT teste'),
        'perfis': await n("SELECT count(*) FROM clientes WHERE NOT teste AND perfil <> '{}'"), 'pedidos': await n('SELECT count(*) FROM assinaturas a JOIN clientes c ON c.id = a.cliente WHERE NOT c.teste'),
        'vendas': await n('SELECT count(*) ' + real), 'receita': await n('SELECT coalesce(sum(centavos), 0) ' + real), 'custo': int(os.environ.get('CUSTO_CENTAVOS', '0'))},
        'coletas': linhas(await b.fetch("SELECT criado, dados FROM eventos WHERE tipo = 'coleta' ORDER BY id DESC LIMIT 5")),
        'varreduras': linhas(await b.fetch("SELECT criado, dados FROM eventos WHERE tipo = 'pncp' ORDER BY id DESC LIMIT 3")),
        'origens': linhas(await b.fetch('SELECT origem, pagina, sum(n)::int AS n FROM visitas GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 20')),
        'tarefas': linhas(await b.fetch('SELECT id, titulo, contato, texto, criado FROM tarefas WHERE NOT feita ORDER BY criado DESC LIMIT 100')),
        'contatos': linhas(await b.fetch('SELECT id, nome, contato, mensagem, origem, criado FROM contatos WHERE NOT resolvido ORDER BY criado DESC LIMIT 100')),
        'clientes': linhas(await b.fetch('SELECT c.id, c.nome, c.email, c.telefone, c.teste, c.criado, a.situacao, a.valida_ate FROM clientes c LEFT JOIN assinaturas a ON a.cliente = c.id WHERE c.id <> $1 ORDER BY c.criado DESC LIMIT 200', banco.ADMIN))}


@app.post('/api/admin/liberar', dependencies=[Depends(administrador)])
async def liberar(req: Request):
    """Registra um Pix recebido por fora e libera 31 dias."""
    d, b = await _dados(req), req.app.state.banco
    cliente, plano = _uuid(d.get('cliente')), d.get('plano')
    c = await b.fetchrow('SELECT * FROM clientes WHERE id = $1', cliente)
    if plano not in PLANOS or not c or cliente == banco.ADMIN:
        raise HTTPException(400, 'Escolha o cliente e o plano.')
    # Soma ao que ainda falta usar, do teste grátis ou do mês anterior.
    atual, teste = await _acesso(b, c), c['teste']
    await _pagar(b, cliente, plano, f'manual-{uuid.uuid4()}', PLANOS[plano][1], 'teste' if teste else 'manual', max(atual, pagamento.hoje()) + dt.timedelta(days=31))
    avisar(req.app, 'pagamento', cliente=str(cliente), plano=plano)
    return {'ok': True}


@app.post('/api/admin/devolver', dependencies=[Depends(administrador)])
async def devolver(req: Request):
    """Registra a devolução de um Pix. As cobranças do Asaas avisam sozinhas."""
    b, cliente = req.app.state.banco, _uuid((await _dados(req)).get('cliente'))
    ident = await b.fetchval("SELECT id FROM pagamentos WHERE cliente = $1 AND NOT estornado AND modo <> 'asaas' ORDER BY criado DESC LIMIT 1", cliente)
    if not ident or not await _estornar(b, ident):
        raise HTTPException(409, 'Este cliente não tem Pix registrado para devolver.')
    return {'ok': True}


@app.post('/api/admin/senha', dependencies=[Depends(administrador)])
async def senha_provisoria(req: Request):
    """Sem envio de e-mail configurado, o administrador gera uma senha provisória e a entrega ao cliente."""
    cliente, nova = _uuid((await _dados(req)).get('cliente')), secrets.token_urlsafe(12)
    if cliente == banco.ADMIN or not await req.app.state.banco.fetchval('UPDATE clientes SET senha = $2, versao = versao + 1 WHERE id = $1 RETURNING 1', cliente, await asyncio.to_thread(banco.embaralhar, nova)):
        raise HTTPException(404, 'Cliente não encontrado.')
    return {'senha': nova}


@app.post('/api/admin/teste', dependencies=[Depends(administrador)])
async def marcar_teste(req: Request):
    d = await _dados(req)
    await req.app.state.banco.execute('UPDATE clientes SET teste = $2 WHERE id = $1 AND id <> $3', _uuid(d.get('cliente')), d.get('teste') is True, banco.ADMIN)
    if d.get('teste') is True:
        await req.app.state.banco.execute('UPDATE tarefas SET feita = true WHERE strpos(chave, $1) > 0', str(_uuid(d.get('cliente'))))
    return {'ok': True}


@app.post('/api/admin/feito', dependencies=[Depends(administrador)])
async def feito(req: Request):
    d = await _dados(req)
    q = {'tarefa': 'UPDATE tarefas SET feita = true WHERE id = $1', 'contato': 'UPDATE contatos SET resolvido = true WHERE id = $1', 'contato-teste': 'UPDATE contatos SET teste = true, resolvido = true WHERE id = $1'}.get(d.get('tipo'))
    if not q or not isinstance(d.get('id'), int):
        raise HTTPException(400, 'Pedido inválido.')
    await req.app.state.banco.execute(q, d['id'])
    return {'ok': True}


app.include_router(paginas.rotas)

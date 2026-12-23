"""Teste de ponta a ponta. Uso: ponta.py URL. Roda no servidor, só com a biblioteca padrão."""
import datetime as dt
import hashlib
import hmac
import json
import re
import subprocess
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = sys.argv[1]
env = dict(l.split('=', 1) for l in open('/root/vinco/produtos/edital/.env', encoding='utf-8').read().splitlines() if '=' in l and l[0] != '#')
IP = '' if BASE.startswith('https') else f'192.0.2.{secrets.randbelow(250) + 1}'
falhas = total = 0


def ok(nome, certo, extra=''):
    global falhas, total
    total += 1
    falhas += not certo
    print('OK    ' if certo else 'FALHA ', nome, '' if certo else str(extra)[:300], flush=True)


class Gente:
    def __init__(self):
        self.cookies, self.email, self.senha = {}, f'c-{secrets.token_hex(5)}@teste.vinco.dev.br', secrets.token_hex(8)

    def pede(self, metodo, caminho, corpo=None, cab=None):
        h = {'x-vinco': '1', 'User-Agent': 'teste-vinco', 'X-Real-IP': IP, 'Cookie': '; '.join(f'{k}={v}' for k, v in self.cookies.items())}
        if isinstance(corpo, (dict, list)):
            corpo, h['Content-Type'] = json.dumps(corpo).encode(), 'application/json'
        h.update(cab or {})
        try:
            r = urllib.request.urlopen(urllib.request.Request(BASE + caminho, corpo, {k: v for k, v in h.items() if v}, method=metodo), timeout=90)
        except urllib.error.HTTPError as e:
            r = e
        with r:
            self.cab, t = r.headers, r.read()
            for c in r.headers.get_all('Set-Cookie') or []:
                k, v = c.split(';')[0].split('=', 1)
                self.cookies[k] = v
            return r.status, json.loads(t) if t[:1] in b'{[' and 'json' in (r.headers.get('Content-Type') or '') else t

    def cadastra(self):
        return self.pede('POST', '/api/cadastrar', {'nome': 'Conta de Teste', 'email': self.email, 'senha': self.senha, 'aceite': True})


def sql(q):
    return subprocess.run(['docker', 'exec', 'vinco-postgres', 'psql', '-U', 'postgres', '-d', 'edital', '-qAtc', q], capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout.strip()


a, b, adm = Gente(), Gente(), Gente()
s, _ = adm.pede('POST', '/api/entrar', {'email': 'admin@vinco.dev.br', 'senha': env['ACESSO_SENHA']})
ok('administrador entra', s == 200, s)
antes = adm.pede('GET', '/api/admin')[1]['numeros']
s, t = a.pede('GET', '/')
ok('início abre com licitações reais', s == 200 and t.count(b'/licitacao/') >= 5, s)
ok('política de conteúdo', "script-src 'self'" in (a.cab.get('Content-Security-Policy') or ''))
mapa = re.findall('<loc>(.*?)</loc>', a.pede('GET', '/sitemap.xml')[1].decode())
fixas, compras = [u.split('.br', 1)[1] for u in mapa if '/licitacao/' not in u], [u.split('.br', 1)[1] for u in mapa if '/licitacao/' in u]
ruins = [(u, s) for u in fixas + compras[:15] for s, t in [a.pede('GET', u)] if s != 200 or t.count(b'<h1') != 1]
ok(f'{len(fixas)} páginas fixas e 15 de {len(compras)} licitações abrem', not ruins and len(compras) > 50, ruins)
s, t = a.pede('GET', '/licitacoes/software-e-licencas/sp')
ok('página de categoria e estado', s == 200 and 'Licitações de software e licenças em São Paulo' in (t if isinstance(t, str) else t.decode()))
ok('par inválido dá 404', [a.pede('GET', '/licitacoes/' + p)[0] for p in ('redes/zz', 'xx/sp', 'redes/SP')] == [404] * 3)
ok('filtro inválido e página inexistente', a.pede('GET', '/licitacoes/zz')[0] == 404 and a.pede('GET', '/licitacao/abc')[0] == 404 and a.pede('GET', "/licitacoes?categoria='x&uf=<b>")[0] == 200)
ok('rota interna fechada', a.pede('POST', '/interno/rotina', {})[0] in (403, 404))
texto = lambda c: (lambda r: (r[0], r[1].decode() if isinstance(r[1], bytes) else str(r[1])))(a.pede('GET', c))
s, t = texto('/precos')
um_preco = re.search(r'/precos/\d+-[a-z0-9-]+', t)
ok('lista de preços', s == 200 and um_preco and 'R$' in t, s)
s, t = texto(um_preco[0])
ok('página de um preço', s == 200 and 'Mediana' in t and 'UASG' in t and 'noindex' not in t, s)
ok('preço por categoria', texto('/precos/computadores')[0] == 200)
ok('busca de preço não vai para o Google', 'noindex' in texto('/precos?q=monitor')[1])
ok('busca não injeta HTML', '<script>x' not in texto('/precos?q=%3Cscript%3Ex')[1])
ok('código inexistente dá 404', texto('/precos/999999999')[0] == 404)
ok('preços no mapa', sum('/precos/' in u for u in mapa) > 50, len(mapa))
pelo = sql("SELECT c.id FROM compras c WHERE c.pelo_texto IS NOT NULL AND c.encerramento > now() + interval '1 day' AND coalesce(jsonb_array_length(c.itens), 0) = 0 AND NOT EXISTS (SELECT 1 FROM itens i WHERE i.compra = c.id) LIMIT 1").strip()
com = sql("SELECT c.id FROM compras c WHERE c.pelo_texto IS NOT NULL AND c.fonte <> '' AND jsonb_array_length(c.itens) > 0 LIMIT 1").strip()
ok('compra do PNCP mostra os itens', not com or 'da compra</h2>' in texto('/licitacao/' + com)[1], com)
ident_ = re.compile(r'href="/licitacao/(\d+)"')
precos = lambda t: [float(v.replace('.', '').replace(',', '.')) for v in re.findall(r'<p class="v"><b>R\$ ([\d.,]+)</b>', t)]
maior, menor = precos(texto('/licitacoes?ordem=maior')[1]), precos(texto('/licitacoes?ordem=menor')[1])
ok('ordena pelo maior e pelo menor preço', len(maior) == len(menor) == 15 and maior == sorted(maior, reverse=True) and menor == sorted(menor) and maior[-1] > menor[0], (maior, menor))
cid, est, qts = sql("SELECT municipio, uf, count(*) FROM compras c WHERE encerramento > now() AND (pelo_texto IS NOT NULL OR EXISTS (SELECT 1 FROM itens i WHERE i.compra = c.id)) AND situacao NOT IN ('Suspensa', 'Revogada', 'Anulada', 'Excluída') AND uf <> 'DF' GROUP BY 1, 2 ORDER BY 3 DESC, 1 LIMIT 1").strip().split('|')
s, t = texto('/licitacoes?' + urllib.parse.urlencode({'cidade': f'{cid}/{est}'}))
lug = re.findall(r'#map-pin"/></svg>([^<]+)', t)
ok('filtra por cidade, e a página filtrada não vai para o Google', s == 200 and lug and all(x.lower() == f'{cid}/{est}'.lower() for x in lug) and 'noindex' in t, (cid, est, qts, lug[:4]))
ok('cidade sem compra e código no campo', 'Nenhuma aberta' in texto('/licitacoes?cidade=Xyzlandia')[1] and '<script>x' not in texto('/licitacoes?cidade=%3Cscript%3Ex')[1])
longo = sql("SELECT id FROM compras c WHERE fonte <> '' AND pelo_texto IS NOT NULL AND length(objeto) BETWEEN 1300 AND 1900 AND objeto !~ '[&<>\"'']' LIMIT 1").strip()
fim = ' '.join(sql(f"SELECT right(objeto, 400) FROM compras WHERE id = '{longo}'").split())[-25:].lower()
ok('objeto longo aparece até o fim', longo and fim in ' '.join(texto('/licitacao/' + longo)[1].split()).lower(), (longo, fim))
ok('táxi não é TI', sql("SELECT count(*) FROM compras WHERE pelo_texto IS NOT NULL AND objeto ~* 'por táxi'").strip() == '0')
pano = texto('/panorama')
ok('panorama e CSV abrem', pano[0] == 200 and 'Por estado' in pano[1] and texto('/panorama.csv')[1].count('\n') == 28)
ok('compra sem item se explica', not pelo or 'pelo texto do objeto' in texto('/licitacao/' + pelo)[1], pelo)
ok('painel exige conta', a.pede('GET', '/api/licitacoes')[0] == 401)
ok('cadastro', a.cadastra()[0] == 200 and b.cadastra()[0] == 200)
e = a.pede('GET', '/api/estado')[1]
ok('teste de 7 dias começa na hora', e['liberado'] and not e['assinatura'] and (dt.date.fromisoformat(e['ate']) - dt.datetime.now(dt.timezone(dt.timedelta(hours=-3))).date()).days == 7, e)
ok('perfil sem categoria é recusado', a.pede('PUT', '/api/perfil', {'categorias': ['x']})[0] == 400)
ok('mínimo maior que máximo é recusado', a.pede('PUT', '/api/perfil', {'categorias': ['redes'], 'minimo': 10, 'maximo': 5})[0] == 400)
s, d = a.pede('PUT', '/api/perfil', {'categorias': ['redes', 'computadores'], 'ufs': ['SP', 'RJ', 'MG', 'DF', 'RS', 'PR'], 'minimo': 500000, 'maximo': 50000000, 'fora': 'toner, locação', 'dispensa': True})
s, l = a.pede('GET', '/api/licitacoes')
certo = all(set(c['categorias']) & {'redes', 'computadores'} and c['uf'] in ('SP', 'RJ', 'MG', 'DF', 'RS', 'PR') and (c['valor'] is None or 500000 <= c['valor'] <= 50000000) and 'toner' not in c['objeto'].lower() for c in l['lista'])
ok(f"perfil filtra certo ({l['total']} licitações)", s == 200 and certo and l['total'] == d['total'] > 0, l['total'])
hoje = dt.datetime.now(dt.timezone(dt.timedelta(hours=-3))).replace(tzinfo=None).isoformat()
ok('só mostra prazo em aberto', all(c['encerramento'] > hoje for c in l['lista']))
base = {'categorias': ['redes', 'computadores', 'software-e-licencas'], 'ufs': []}
tudo = a.pede('PUT', '/api/perfil', base)[1]['total']
so = {p: a.pede('PUT', '/api/perfil', {**base, 'so': p})[1]['total'] for p in ('Licença', 'LICENCA', 'switch', 'licenca, switch', 'zzqx', 'icenca', '.*')}
lista = a.pede('GET', '/api/licitacoes')[1]['lista']
ok('só com a palavra pedida, sem ligar para acento', 0 < so['Licença'] == so['LICENCA'] < tudo and so['switch'] > 0 and max(so['Licença'], so['switch']) <= so['licenca, switch'] <= so['Licença'] + so['switch'], (tudo, so))
ok('palavra que não existe, pedaço de palavra e símbolo não acham nada', so['zzqx'] == so['icenca'] == so['.*'] == 0 and lista == [], so)
ok('perfil guarda as palavras', a.pede('PUT', '/api/perfil', {**base, 'so': ' fortinet , ,autocad'})[0] == 200 and a.pede('GET', '/api/estado')[1]['perfil']['so'] == ['fortinet', 'autocad'])
s, disp = texto('/licitacoes/dispensas')
ok('página só de dispensas', s == 200 and 'Dispensas de licitação de TI' in disp and disp.count('landmark') > 3 and '>Pregão' not in disp)
a.pede('PUT', '/api/perfil', {'categorias': ['redes', 'computadores'], 'ufs': [], 'dispensa': False})
l = a.pede('GET', '/api/licitacoes')[1]
ok('sem dispensa quando pedido', l['lista'] and not any(c['modalidade'].lower().startswith('dispensa') for c in l['lista']))
u0 = l['lugares'][0]
f = a.pede('GET', '/api/licitacoes?' + urllib.parse.urlencode({'cidade': u0, 'ordem': 'maior'}))[1]
v = [c['valor'] or c['estimado'] or 0 for c in a.pede('GET', '/api/licitacoes?ordem=maior')[1]['lista']]
ok('painel filtra por cidade e ordena por preço', f['lista'] and {c['municipio'] + '/' + c['uf'] for c in f['lista']} == {u0} and f['lugares'] == l['lugares'] and v == sorted(v, reverse=True), (u0, v[:5]))
um, dois = l['lista'][0], l['lista'][1]
d = a.pede('GET', f"/api/licitacoes/{um['id']}")[1]
ok('detalhe traz itens e soma confere', len(d['itens']) == um['n'] and sum(i['total'] or 0 for i in d['itens']) == (um['valor'] or 0), (len(d['itens']), um['n']))
ok('salva com anotação', a.pede('POST', f"/api/licitacoes/{um['id']}/marcar", {'estado': 'salva', 'nota': 'Ver garantia; ligar, antes'})[0] == 200 and a.pede('GET', '/api/licitacoes?aba=salva')[1]['lista'][0]['nota'].startswith('Ver garantia'))
ok('descarta e sai da lista', a.pede('POST', f"/api/licitacoes/{dois['id']}/marcar", {'estado': 'descartada'})[0] == 200 and not {um['id'], dois['id']} & {c['id'] for c in a.pede('GET', '/api/licitacoes')[1]['lista']})
ok('marca de um cliente não aparece para outro', b.pede('GET', '/api/licitacoes?aba=salva')[1]['total'] == 0)
s, t = a.pede('GET', f"/agenda/{e['agenda']}.ics", cab={'Cookie': ''})
c = t.decode()
ok('agenda sai no padrão', s == 200 and c.count('BEGIN:VEVENT') == 1 and 'garantia\\;' in c.replace('\r\n ', '') and all(len(x.encode()) <= 75 for x in c.split('\r\n')), c[:300])
novo = a.pede('POST', '/api/agenda', {})[1]['agenda']
ok('endereço antigo da agenda deixa de valer', a.pede('GET', f"/agenda/{e['agenda']}.ics")[0] == 404 and a.pede('GET', f'/agenda/{novo}.ics')[0] == 200)
ok('aviso só aceita serviço de navegador', all(a.pede('POST', '/api/aparelhos', {'endpoint': u, 'keys': {'p256dh': 'x', 'auth': 'y'}})[0] == 400 for u in ('http://fcm.googleapis.com/x', 'https://127.0.0.1/x', 'https://fcm.googleapis.com.mal.com/x', 'https://postgres:5432/', 'https://fcm.googleapis.com:99/x')))
ident = {c['email']: c['id'] for c in adm.pede('GET', '/api/admin')[1]['clientes']}
def bilhete(tipo, c, versao=1, prazo=600):
    t = f'{tipo}.{c}.{versao}.{int(time.time()) + prazo}'
    return t + '.' + hmac.new(env['SESSAO_SEGREDO'].encode(), ('correio:' + t).encode(), hashlib.sha256).hexdigest()
f = Gente(); f.cadastra(); fi = sql(f"SELECT id FROM clientes WHERE email = '{f.email}'").strip()
situ = lambda: f.pede('GET', '/api/estado')[1]
ok('conta nova começa sem e-mail confirmado', not situ()['confirmado'] and situ()['por_email'])
ok('link vencido, trocado ou inventado é recusado', all(f.pede('POST', '/api/correio/confirmar', {'bilhete': x})[0] == 400 for x in (bilhete('confirmar', fi, prazo=-5), bilhete('parar', fi), bilhete('confirmar', fi)[:-1] + 'g', 'x', '', None)))
ok('confirma o e-mail', f.pede('POST', '/api/correio/confirmar', {'bilhete': bilhete('confirmar', fi)})[0] == 200 and situ()['confirmado'])
ok('parar funciona sem sessão nem cabeçalho', Gente().pede('POST', '/api/correio/parar?bilhete=' + bilhete('parar', fi), {}, {'x-vinco': ''})[0] == 200 and not situ()['por_email'])
ok('liga de novo na conta', f.pede('POST', '/api/correio/avisos', {'ligado': True})[0] == 200 and situ()['por_email'])
ok('pedido de senha responde igual com e sem conta', [Gente().pede('POST', '/api/senha/pedir', {'email': e}) for e in (f.email, 'ninguem@teste.vinco.dev.br')] in ([(200, {'ok': True})] * 2,) if env.get('CORREIO') == 'sim' else Gente().pede('POST', '/api/senha/pedir', {'email': f.email})[0] == 503)
velha, um_link, outro = dict(f.cookies), bilhete('senha', fi), Gente()
ok('senha nova pelo link entra na conta', outro.pede('POST', '/api/senha/nova', {'bilhete': um_link, 'nova': 'uma-senha-nova-1'})[0] == 200 and outro.pede('GET', '/api/estado')[0] == 200)
ok('link de senha vale uma vez e derruba a sessão antiga', Gente().pede('POST', '/api/senha/nova', {'bilhete': um_link, 'nova': 'uma-senha-nova-2'})[0] == 400 and f.pede('GET', '/api/estado')[0] == 401)
ok('apaga a conta do teste de e-mail', outro.pede('POST', '/api/apagar-conta', {'senha': 'uma-senha-nova-1'})[0] == 200)
sql(f"UPDATE clientes SET criado = now() - interval '9 days' WHERE id = '{ident[b.email]}'")
ok('fim do teste fecha o acesso', b.pede('GET', '/api/licitacoes')[0] == 402 and not b.pede('GET', '/api/estado')[1]['liberado'])
ok('assina', b.pede('POST', '/api/assinar', {'plano': 'mensal'})[0] == 200 and b.pede('GET', '/api/estado')[1]['assinatura']['situacao'] == 'pendente')
ok('cliente real não simula pagamento', b.pede('POST', '/api/simular-pagamento')[0] == 403)
ok('cliente comum não usa o painel de vendas', b.pede('POST', '/api/admin/liberar', {'cliente': ident[b.email], 'plano': 'mensal'})[0] == 403)
for g in (a, b):
    adm.pede('POST', '/api/admin/teste', {'cliente': ident[g.email], 'teste': True})
ok('pagamento libera', b.pede('POST', '/api/simular-pagamento')[0] == 200 and b.pede('GET', '/api/licitacoes')[0] == 200)
ok('cancela e mantém até o fim do período', b.pede('POST', '/api/cancelar')[0] == 200 and b.pede('GET', '/api/estado')[1]['assinatura']['situacao'] == 'cancelada' and b.pede('GET', '/api/licitacoes')[0] == 200)
ok('Pix devolvido tira o acesso', adm.pede('POST', '/api/admin/devolver', {'cliente': ident[b.email]})[0] == 200 and b.pede('GET', '/api/licitacoes')[0] == 402)
a.pede('POST', f"/api/licitacoes/{um['id']}/marcar", {'estado': 'descartada'})
ok('descartar não apaga a anotação', next(c for c in a.pede('GET', '/api/licitacoes?aba=descartada')[1]['lista'] if c['id'] == um['id'])['nota'].startswith('Ver garantia'))
ok('Pix manual soma ao teste grátis', adm.pede('POST', '/api/admin/liberar', {'cliente': ident[a.email], 'plano': 'mensal'})[0] == 200 and a.pede('GET', '/api/estado')[1]['ate'] > (dt.date.today() + dt.timedelta(days=36)).isoformat())
ok('entrada vinda de outro site é recusada', a.pede('POST', '/api/entrar', {}, {'x-vinco': ''})[0] == 403)
for g in (a, b):
    ok('apaga a conta', g.pede('POST', '/api/apagar-conta', {'senha': g.senha})[0] == 200 and g.pede('GET', '/api/estado')[0] == 401)
ok('teste grátis vale uma vez por e-mail', b.cadastra()[0] == 200 and not b.pede('GET', '/api/estado')[1]['liberado'])
adm.pede('POST', '/api/admin/teste', {'cliente': next(c['id'] for c in adm.pede('GET', '/api/admin')[1]['clientes'] if c['email'] == b.email), 'teste': True})
b.pede('POST', '/api/apagar-conta', {'senha': b.senha})
agora = adm.pede('GET', '/api/admin')[1]['numeros']
ok('teste não conta como venda', agora['vendas'] == antes['vendas'] and agora['receita'] == antes['receita'], agora)
print(f'{total} verificações, {falhas} falhas')
raise SystemExit(bool(falhas))

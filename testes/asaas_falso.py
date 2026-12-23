import datetime as dt
import json
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer

pedidos, falha = [], 0


class Falso(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def atende(self):
        corpo = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or '{}')
        pedidos.append((self.command, self.path.split('?')[0], corpo, self.headers.get('access_token')))
        r = {'data': []} if self.command == 'GET' and 'customers' in self.path else {'id': 'cus_1'} if 'customers' in self.path else \
            {'data': [{'id': 'pay_1', 'invoiceUrl': 'https://sandbox.asaas.com/i/1'}]} if self.path.endswith('payments') else {'deleted': True} if self.command == 'DELETE' else {'id': 'sub_1'}
        self.send_response(200); self.end_headers(); self.wfile.write(json.dumps(r).encode())
    do_GET = do_POST = do_PUT = do_DELETE = atende


threading.Thread(target=HTTPServer(('127.0.0.1', 9000), Falso).serve_forever, daemon=True).start()
cookie = ''


def pede(m, c, d=None, **h):
    global cookie
    q = urllib.request.Request('http://127.0.0.1:8000' + c, json.dumps(d).encode() if d is not None else None, {'x-vinco': '1', 'Cookie': cookie, 'Content-Type': 'application/json', **h}, method=m)
    try:
        with urllib.request.urlopen(q) as r:
            if r.headers.get('Set-Cookie'):
                cookie = r.headers['Set-Cookie'].split(';')[0]
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def ok(n, c, x=''):
    global falha
    falha += not c
    print('OK    ' if c else 'FALHA ', n, '' if c else x)


T, hoje = {'asaas-access-token': '0123456789012345678901234567890123'}, dt.date.today()
def aviso(evento, ident='pay_1', venc=hoje, token=T):
    return pede('POST', '/webhook/asaas', {'id': 'evt', 'event': evento, 'payment': {'id': ident, 'subscription': 'sub_1', 'value': 39.9, 'dueDate': venc.isoformat(), 'invoiceUrl': 'https://sandbox.asaas.com/i/2'}}, **token)[0]
def est(): return pede('GET', '/api/estado')[1]


pede('POST', '/api/cadastrar', {'nome': 'Ana', 'email': 'a@b.co', 'senha': '1234567890', 'aceite': True})
ok('documento inválido é recusado', pede('POST', '/api/assinar', {'plano': 'mensal', 'documento': '111.111.111-11'})[0] == 400)
s, d = pede('POST', '/api/assinar', {'plano': 'mensal', 'documento': '529.982.247-25'})
ok('assinar devolve o link da fatura', s == 200 and d['link'].endswith('/i/1'), d)
sub = next(p for p in pedidos if p[:2] == ('POST', '/v3/subscriptions'))
ok('valor, ciclo, forma e chave certos', sub[2]['value'] == 39.9 and sub[2]['cycle'] == 'MONTHLY' and sub[2]['billingType'] == 'UNDEFINED' and sub[3] == 'chave-falsa', sub)
n = len(pedidos)
ok('clicar de novo reusa a mesma cobrança', pede('POST', '/api/assinar', {'plano': 'mensal', 'documento': '529.982.247-25'})[1]['link'] == d['link'] and len(pedidos) == n)
ok('pedido fica pendente antes de pagar', est()['assinatura']['situacao'] == 'pendente')
ok('webhook com token errado é recusado', aviso('PAYMENT_RECEIVED', token={'asaas-access-token': 'x'}) == 403 and est()['assinatura']['situacao'] == 'pendente')
ok('pagamento confirmado libera', aviso('PAYMENT_CONFIRMED') == 200 and est()['assinatura']['situacao'] == 'ativa')
v = est()['assinatura']['valida_ate']
ok('aviso repetido não soma período', aviso('PAYMENT_RECEIVED') == 200 and est()['assinatura']['valida_ate'] == v)
ok('atraso muda a situação e guarda a fatura', aviso('PAYMENT_OVERDUE', 'pay_2') == 200 and est()['assinatura']['situacao'] == 'atrasada' and est()['assinatura']['link'].endswith('/i/2'))
ok('pagamento do mês seguinte reativa', aviso('PAYMENT_RECEIVED', 'pay_2', hoje + dt.timedelta(days=30)) == 200 and est()['assinatura']['situacao'] == 'ativa' and est()['assinatura']['valida_ate'] > v)
ok('cancelar encerra no gateway', pede('POST', '/api/cancelar')[0] == 200 and pedidos[-1][:2] == ('DELETE', '/v3/subscriptions/sub_1') and est()['liberado'])
ok('estorno do segundo mês mantém o primeiro', aviso('PAYMENT_REFUNDED', 'pay_2') == 200 and est()['assinatura']['valida_ate'] == v)
ok('estorno de tudo tira o acesso', aviso('PAYMENT_REFUNDED', 'pay_1') == 200 and est()['assinatura']['valida_ate'] < hoje.isoformat() and est()['assinatura']['situacao'] == 'cancelada')
s, d = pede('POST', '/api/assinar', {'plano': 'mensal', 'documento': '529.982.247-25'})
ok('assina de novo', s == 200 and est()['assinatura']['situacao'] == 'pendente', d)
dono = next(p for p in pedidos if p[:2] == ('POST', '/v3/subscriptions'))[2]['externalReference']
s, _ = pede('POST', '/webhook/asaas', {'id': 'evt', 'event': 'PAYMENT_RECEIVED', 'payment': {'id': 'pay_9', 'subscription': 'sub_velha', 'externalReference': dono, 'value': 39.9, 'dueDate': (hoje - dt.timedelta(days=50)).isoformat()}}, **T)
ok('pagamento atrasado de assinatura trocada ainda vale', s == 200 and est()['liberado'] and est()['assinatura']['valida_ate'] > hoje.isoformat(), est()['assinatura'])
pede('POST', '/api/cancelar')
novas = lambda: [p for p in pedidos if p[:2] == ('POST', '/v3/subscriptions')]
n, ts = len(novas()), [threading.Thread(target=pede, args=('POST', '/api/assinar', {'plano': 'mensal', 'documento': '529.982.247-25'})) for _ in range(4)]
[t.start() for t in ts]; [t.join() for t in ts]
ok('quatro cliques juntos criam uma cobrança só', len(novas()) == n + 1, len(novas()) - n)
ok('a primeira cobrança espera o acesso já pago', novas()[-1][2]['nextDueDate'] == est()['ate'], novas()[-1])
print(f'falhas: {falha}'); raise SystemExit(bool(falha))

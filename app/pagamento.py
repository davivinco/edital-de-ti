"""Cobrança recorrente. MODO_PAGAMENTO=teste não cobra ninguém; =asaas usa a API do Asaas (Pix, boleto e cartão)."""
import datetime as dt
import os
from zoneinfo import ZoneInfo

import httpx

MODO = os.environ.get('MODO_PAGAMENTO', 'teste')
PLANOS = {'mensal': ('Edital de TI', 3990)}
API = os.environ.get('ASAAS_URL', 'https://api.asaas.com/v3')
PAGO = ('PAYMENT_CONFIRMED', 'PAYMENT_RECEIVED')
DESFEITO = ('PAYMENT_REFUNDED', 'PAYMENT_CHARGEBACK_REQUESTED')


def hoje():
    return dt.datetime.now(ZoneInfo('America/Sao_Paulo')).date()


def conferir():
    if MODO not in ('teste', 'asaas'):
        raise RuntimeError('MODO_PAGAMENTO precisa ser teste ou asaas.')
    if MODO == 'asaas' and (not os.environ.get('ASAAS_CHAVE') or len(os.environ.get('ASAAS_WEBHOOK_TOKEN', '')) < 32):
        raise RuntimeError('Faltam ASAAS_CHAVE e ASAAS_WEBHOOK_TOKEN, com pelo menos 32 caracteres.')


def _cliente():
    return httpx.AsyncClient(base_url=API, timeout=20, headers={'access_token': os.environ['ASAAS_CHAVE'], 'User-Agent': 'edital-de-ti'})


async def _pedir(c, metodo, caminho, **k):
    r = await c.request(metodo, API + caminho, **k)
    if metodo == 'DELETE' and r.status_code == 404:  # já não existe: era o que se queria
        return {}
    if r.status_code >= 400:
        raise RuntimeError(f'Asaas {metodo} {caminho}: HTTP {r.status_code}')
    return r.json()


async def criar(cliente, plano, documento, inicio=None):
    """Devolve (id da assinatura, link da fatura). A primeira cobrança espera os dias que o cliente já tem."""
    nome, centavos, *_ = PLANOS[plano]
    async with _cliente() as c:
        ref = str(cliente['id'])
        achados = (await _pedir(c, 'GET', '/customers', params={'externalReference': ref}))['data']
        dados = {'name': cliente['nome'], 'cpfCnpj': documento, 'email': cliente['email'], 'externalReference': ref}
        # Quem já comprou pode pagar agora com outro CPF ou CNPJ.
        pagador = (await (_pedir(c, 'PUT', f"/customers/{achados[0]['id']}", json=dados) if achados else _pedir(c, 'POST', '/customers', json=dados)))['id']
        a = await _pedir(c, 'POST', '/subscriptions', json={
            'customer': pagador, 'billingType': 'UNDEFINED', 'value': centavos / 100, 'cycle': 'MONTHLY',
            'nextDueDate': max(hoje() + dt.timedelta(days=1), inicio or hoje()).isoformat(), 'description': f'{nome}, mensal', 'externalReference': ref})
        try:
            cobrancas = (await _pedir(c, 'GET', f"/subscriptions/{a['id']}/payments"))['data']
        except (httpx.HTTPError, RuntimeError, KeyError):
            await _pedir(c, 'DELETE', f"/subscriptions/{a['id']}")  # sem isso, sobraria uma assinatura cobrando sem dono
            raise
        return a['id'], cobrancas[0]['invoiceUrl'] if cobrancas else None


async def cancelar(externo):
    async with _cliente() as c:
        await _pedir(c, 'DELETE', f'/subscriptions/{externo}')


def validade(vencimento):
    """Um mês a partir do vencimento, com 3 dias de folga. Quem paga atrasado recebe pelo menos 31 dias."""
    return max(dt.date.fromisoformat(vencimento) + dt.timedelta(days=34), hoje() + dt.timedelta(days=31))

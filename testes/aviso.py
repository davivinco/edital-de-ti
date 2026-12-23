"""Prova o aviso de ponta a ponta com o serviço de notificações da Mozilla: registra, recebe e decifra como o Firefox faz. Uso: aviso.py URL"""
import asyncio
import base64
import json
import os
import secrets
import sys
import uuid

import http_ece
import httpx
import websockets
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

U = sys.argv[1]
b = lambda x: base64.urlsafe_b64encode(x).rstrip(b'=').decode()
d = lambda x: base64.urlsafe_b64decode(x + '=' * (-len(x) % 4))
token = next(l.split('=', 1)[1] for l in open('/env').read().splitlines() if l.startswith('TOKEN_INTERNO='))
senha_adm = next(l.split('=', 1)[1] for l in open('/env').read().splitlines() if l.startswith('ACESSO_SENHA='))


async def main():
    chave, segredo = ec.generate_private_key(ec.SECP256R1()), os.urandom(16)
    async with httpx.AsyncClient(base_url=U, headers={'x-vinco': '1'}, timeout=30) as c, httpx.AsyncClient(base_url=U, headers={'x-vinco': '1'}, timeout=30) as adm, websockets.connect('wss://push.services.mozilla.com/', additional_headers={'Origin': 'http://localhost'}) as w:
        email, senha = f'aviso-{secrets.token_hex(4)}@teste.vinco.dev.br', secrets.token_hex(8)
        r = await c.post('/api/cadastrar', json={'nome': 'Teste do aviso', 'email': email, 'senha': senha, 'aceite': True})
        print('cadastro', r.status_code)
        try:
            await adm.post('/api/entrar', json={'email': 'admin@vinco.dev.br', 'senha': senha_adm})
            ident = next(x['id'] for x in (await adm.get('/api/admin')).json()['clientes'] if x['email'] == email)
            await adm.post('/api/admin/teste', json={'cliente': ident, 'teste': True})
            publica = (await c.get('/api/estado')).json()['chave']
            await w.send(json.dumps({'messageType': 'hello', 'use_webpush': True, 'uaid': '', 'broadcasts': {}}))
            print('hello', json.loads(await asyncio.wait_for(w.recv(), 15))['status'])
            await w.send(json.dumps({'messageType': 'register', 'channelID': str(uuid.uuid4()), 'key': publica}))
            fim = json.loads(await asyncio.wait_for(w.recv(), 15))['pushEndpoint']
            ponto = chave.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)

            async def recebe():
                m = json.loads(await asyncio.wait_for(w.recv(), 20))
                await w.send(json.dumps({'messageType': 'ack', 'updates': [{'channelID': m['channelID'], 'version': m['version'], 'code': 100}]}))
                return json.loads(http_ece.decrypt(d(m['data']), private_key=chave, auth_secret=segredo, version='aes128gcm'))
            r = await c.post('/api/aparelhos', json={'endpoint': fim, 'keys': {'p256dh': b(ponto), 'auth': b(segredo)}})
            print('aparelho', r.status_code, r.text[:200]); print('recebido no teste:', await recebe())
            await c.put('/api/perfil', json={'categorias': ['redes', 'computadores'], 'ufs': [], 'dispensa': True})
            um = min((await c.get('/api/licitacoes')).json()['lista'], key=lambda x: x['encerramento'])
            await c.post(f"/api/licitacoes/{um['id']}/marcar", json={'estado': 'salva', 'nota': ''}); print('salva vence', um['encerramento'])
            r = await c.post('http://127.0.0.1:8106/interno/rotina', json={}, headers={'x-interno-token': token})
            print('rotina', r.status_code, r.text[:200]); print('resumo diário:', await recebe())
        finally:
            print('apaga', (await c.post('/api/apagar-conta', json={'senha': senha})).status_code)

asyncio.run(main())

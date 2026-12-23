"""E-mail do produto, pelo servidor próprio. Sem CORREIO=sim e SMTP_SENHA, nada é enviado e o painel esconde as opções de e-mail."""
import asyncio
import html
import logging
import os
import re
import smtplib
import ssl
from email import policy
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

log = logging.getLogger('edital')
LIGADO = os.environ.get('CORREIO') == 'sim' and bool(os.environ.get('SMTP_SENHA'))
# Endereços dos testes automáticos e nomes reservados: ninguém recebe, e o retorno sujaria a reputação do servidor.
NINGUEM = re.compile(r'@(.+\.)?(teste\.vinco\.dev\.br|example\.(com|net|org)|[^.]+\.(test|example|invalid|localhost))$', re.I)
_vez = asyncio.Semaphore(2)


def _corpo(titulo, blocos, rodape):
    p = 'margin:0 0 14px;font-size:16px;line-height:1.5;color:#1c2430'
    partes = []
    for b in blocos:
        if isinstance(b, str):
            partes.append(f'<p style="{p}">{html.escape(b)}</p>')
        elif 'botao' in b:
            partes.append(f'<p style="margin:22px 0"><a href="{html.escape(b["link"])}" style="background:#9a330a;color:#fff;text-decoration:none;font-weight:600;font-size:16px;padding:12px 20px;border-radius:8px;display:inline-block">{html.escape(b["botao"])}</a></p>')
        else:
            partes.append(f'<div style="margin:0 0 16px;padding:14px 16px;background:#f6f5f3;border-radius:8px"><a href="{html.escape(b["link"])}" style="font-size:16px;line-height:1.4;font-weight:600;color:#9a330a">{html.escape(b["titulo"])}</a>'
                          f'<p style="margin:6px 0 0;font-size:14px;line-height:1.5;color:#46525f">{html.escape(b["texto"])}</p></div>')
    fim = html.escape(rodape[0]) + (f' <a href="{html.escape(rodape[1][1])}" style="color:#5b6672">{html.escape(rodape[1][0])}</a>' if len(rodape) > 1 else '')
    return (f'<!doctype html><html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{html.escape(titulo)}</title></head><body style="margin:0;background:#fff;font-family:Arial,Helvetica,sans-serif">'
            f'<div style="max-width:560px;margin:0 auto;padding:28px 20px"><p style="margin:0 0 20px;font-size:15px;font-weight:700;color:#9a330a">Edital de TI</p><h1 style="margin:0 0 16px;font-size:22px;line-height:1.3;color:#1c2430">{html.escape(titulo)}</h1>'
            f'{"".join(partes)}<p style="margin:26px 0 0;font-size:13px;line-height:1.5;color:#5b6672">{fim}</p></div></body></html>')


def _simples(titulo, blocos, rodape):
    linhas = [titulo, '']
    for b in blocos:
        linhas += [b, ''] if isinstance(b, str) else [f"{b['botao']}: {b['link']}", ''] if 'botao' in b else [b['titulo'], b['texto'], b['link'], '']
    return '\n'.join([*linhas, '--', rodape[0], *(f'{t}: {u}' for t, u in rodape[1:])])


def _mandar(m):
    with smtplib.SMTP(os.environ.get('SMTP_HOST', 'mail.vinco.dev.br'), int(os.environ.get('SMTP_PORTA', '587')), timeout=20) as s:
        s.starttls(context=ssl.create_default_context())
        s.login(os.environ['SMTP_USUARIO'], os.environ['SMTP_SENHA'])
        s.send_message(m)


async def enviar(para, titulo, blocos, rodape, parar=None):
    """Devolve se o servidor aceitou. O endereço nunca vai para o registro."""
    if not LIGADO or NINGUEM.search(para):
        return False
    # Linha longa: quebrado, o endereço de cancelar inscrição sai codificado e o Gmail não o reconhece.
    m = EmailMessage(policy=policy.SMTP.clone(max_line_length=900))
    try:
        m['From'], m['To'], m['Subject'] = formataddr(('Edital de TI', os.environ.get('SMTP_DE') or os.environ['SMTP_USUARIO'])), para, titulo
        m['Date'], m['Message-ID'], m['Auto-Submitted'] = formatdate(localtime=True), make_msgid(domain='vinco.dev.br'), 'auto-generated'
        if parar:
            m['List-Unsubscribe'], m['List-Unsubscribe-Post'] = f'<{parar}>', 'List-Unsubscribe=One-Click'
        m.set_content(_simples(titulo, blocos, rodape))
        m.add_alternative(_corpo(titulo, blocos, rodape), subtype='html')
        async with _vez:
            await asyncio.to_thread(_mandar, m)
        return True
    except (smtplib.SMTPException, OSError, ValueError) as e:
        log.warning('e-mail não saiu: %s', type(e).__name__)
        return False

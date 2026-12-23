"""Usa o produto no navegador como um cliente e fotografa. Uso: telas.py URL. Roda no contêiner do Playwright."""
import secrets
import sys

from playwright.sync_api import sync_playwright

U, SAIDA, COMPRA = sys.argv[1], '/saida/', (sys.argv[2:] or [''])[0]
adm = next(l.split('=', 1)[1] for l in open('/cred').read().splitlines() if l.startswith('EDITAL_SENHA='))
ruim, todas = [], []
with sync_playwright() as p:
    b = p.chromium.launch(args=['--lang=pt-BR'], env={'LANGUAGE': 'pt_BR', 'LANG': 'pt_BR.UTF-8'})

    def nova(larg, alt, calmo=False):
        c = b.new_context(viewport={'width': larg, 'height': alt}, locale='pt-BR', timezone_id='America/Sao_Paulo', reduced_motion='reduce' if calmo else 'no-preference')
        g = c.new_page()
        g.erros = []
        todas.append(g)
        g.on('console', lambda m: g.erros.append(m.text) if m.type == 'error' and '401' not in m.text else None)
        g.on('pageerror', lambda e: g.erros.append(str(e)))
        g.on('dialog', lambda d: d.accept())
        return g
    sobra = lambda g: g.evaluate('document.documentElement.scrollWidth - innerWidth')
    solto = lambda g: g.evaluate(r"/\b(null|undefined|NaN)\b/.test(document.body.innerText)")
    email, senha = f'tela-{secrets.token_hex(4)}@teste.vinco.dev.br', secrets.token_hex(8)
    g = nova(1200, 850)
    g.goto(U + '/'); g.select_option('[name=categoria]', 'redes'); g.click('text="Ver abertas"'); g.wait_for_url('**/licitacoes/redes'); print('busca:', g.inner_text('h1'), '|', g.inner_text('h1 + p')[:80])
    g.locator('.compras h2 a').first.click(); g.wait_for_selector('text=Abrir o edital no PNCP'); g.screenshot(path=SAIDA + 'publica.png', full_page=True)
    g.goto(U + '/licitacoes'); g.fill('[name=cidade]', 'São Paulo/SP'); g.select_option('[name=ordem]', 'maior'); g.click('text="Filtrar"'); g.wait_for_url('**/licitacoes/sp?**'); print('cidade:', g.inner_text('h1'), '|', g.input_value('[name=cidade]'), g.input_value('[name=ordem]')); g.screenshot(path=SAIDA + 'filtro.png')
    g.select_option('[name=uf]', 'RJ'); print('trocar o estado limpa a cidade:', g.input_value('[name=cidade]') == '')
    if COMPRA:
        for n, l in (('compra', 1280), ('compra-celular', 390)):
            q = nova(l, 900, True); q.goto(U + '/licitacao/' + COMPRA); q.screenshot(path=SAIDA + n + '.png', full_page=True)
            q.locator('.abre-texto').first.click(); q.wait_for_selector('.fecha-texto'); t = q.locator('.itens .texto > p').first; print(n, 'texto aberto:', len(t.inner_text()), 'cortado:', t.evaluate('e => e.scrollHeight > e.clientHeight + 2'), 'sobra', sobra(q)); q.screenshot(path=SAIDA + n + '-aberta.png')
    g.click('text=Testar 7 dias grátis >> nth=0'); g.wait_for_selector('text=Crie sua conta')
    for n, v in (('nome', 'Conta de Teste'), ('email', email), ('senha', senha)):
        g.fill(f'[name={n}]', v)
    g.locator('[name=telefone]').press_sequentially('11912345678'); print('telefone formatado:', g.input_value('[name=telefone]'))
    g.check('[name=aceite]'); g.click('form button'); g.wait_for_selector('text=O que interessa para você?')
    for v in ('redes', 'computadores', 'software-e-licencas'):
        g.check(f'[value={v}]')
    g.locator('[name=minimo]').press_sequentially('10000'); print('valor formatado:', g.input_value('[name=minimo]')); g.screenshot(path=SAIDA + 'perfil.png', full_page=True); g.click('text=Salvar e ver'); g.wait_for_selector('.edital')
    o = g.locator('.edital:has-text("Ver detalhes")').first
    if o.count():
        o.locator('text=Ver detalhes').click(); g.wait_for_selector('text=/pelo texto do objeto|os de TI primeiro/'); print('explica a compra sem código')
    c = g.locator('.edital:has-text("Itens e preços")').first; c.locator('text=Itens e preços').click(); g.wait_for_selector('.item'); print('solto:', solto(g)); g.screenshot(path=SAIDA + 'painel.png')
    g.locator('.filtros select').nth(2).select_option('maior'); g.wait_for_timeout(1200); uf = g.locator('.filtros select').nth(0).evaluate('s => s.options[1].value'); g.locator('.filtros select').nth(0).select_option(uf); g.wait_for_selector('.filtros >> text=Limpar'); g.wait_for_timeout(600); g.evaluate('scrollTo(0, 0)'); print('painel filtrado:', uf, g.locator('.edital').count(), 'sobra', sobra(g)); g.screenshot(path=SAIDA + 'painel-filtro.png'); g.click('text=Limpar'); g.locator('.filtros select').nth(2).select_option(''); g.wait_for_timeout(1500); c = g.locator('.edital:has-text("Itens e preços")').first; c.locator('text=Itens e preços').click(); g.wait_for_selector('.item')
    achou = False
    for i in range(1, 12):
        e = g.locator('.edital:has-text("Itens e preços")').nth(i)
        if not e.count(): break
        e.locator('text=Itens e preços').click(); g.wait_for_timeout(250)
        if e.locator('.pre').count():
            e.locator('.pre').first.scroll_into_view_if_needed(); g.screenshot(path=SAIDA + 'precos.png'); print('preço vencedor na tela:', e.locator('.pre').first.inner_text()); achou = True; break
    print('achou preço vencedor:', achou)
    c.locator('text="Salvar"').click(); g.wait_for_selector('text=Pronto:'); g.click('text="Salvas"'); g.wait_for_selector('text="1 licitação"'); print('salvou')
    g.click('text="Conta"'); g.wait_for_selector('text=Prazos na sua agenda'); g.screenshot(path=SAIDA + 'conta.png', full_page=True); print('solto na conta:', solto(g)); g.click('text=Assinar por'); g.wait_for_selector('text=Pedido registrado')
    a = nova(1200, 900); a.goto(U + '/painel?entrar'); a.fill('[name=email]', 'admin@vinco.dev.br'); a.fill('[name=senha]', adm); a.click('form button'); a.wait_for_selector('text="Vendas"'); a.click('text="Vendas"'); a.wait_for_selector('text=De onde vêm as visitas'); a.screenshot(path=SAIDA + 'vendas.png', full_page=True)
    a.locator(f'li:has-text("{email}")').last.locator('text=Marcar como teste').click(); a.wait_for_selector('text=conta de teste'); print('solto em vendas:', solto(a))
    g.reload(); g.wait_for_selector('.abas'); g.click('text="Conta"'); g.click('text=Simular pagamento'); g.wait_for_selector('text=Assinatura ativa até'); g.click('text=Cancelar assinatura'); g.wait_for_selector('text=Assinar por'); print('pagou e cancelou')
    print('computador: sobra', sobra(g), g.erros, 'admin', sobra(a), a.erros)
    m = nova(375, 812); m.goto(U + '/painel?entrar'); m.fill('[name=email]', email); m.fill('[name=senha]', senha); m.click('form button'); m.wait_for_selector('.edital'); m.locator('text=Itens e preços').first.click(); m.wait_for_selector('.item'); m.screenshot(path=SAIDA + 'celular-painel.png'); print('celular: sobra', sobra(m), m.erros)
    g.locator('form:has-text("Sua senha") [name=senha]').fill(senha); g.click('text=Apagar minha conta'); g.wait_for_url(U + '/'); print('apagou a conta')
    v = nova(1200, 630, True); v.goto(U + '/'); v.wait_for_timeout(300); v.screenshot(path=SAIDA + 'capa.png')
    for n, l, alt in (('inicio', 1440, 900), ('inicio-celular', 390, 844), *((f'{w} px', w, 800) for w in (320, 360, 768, 834, 1024))):
        v = nova(l, alt, True)
        for c in ('/', '/precos', '/precos/computadores', '/precos/641052-notebook', '/licitacoes', '/licitacoes/sp', '/guias/catmat-e-catser-de-ti', '/termos', '/suporte'):
            v.goto(U + c); s = sobra(v)
            if s > 0 or v.erros:
                print('FALHA', n, c, 'sobra', s, v.erros[:3]); ruim.append(c); v.erros.clear()
            if c in ('/', '/licitacoes/sp') and l in (390, 1440):
                v.wait_for_timeout(300); v.screenshot(path=SAIDA + n + ('' if c == '/' else '-lista') + '.png', full_page=True)
    ruim += [e for g in todas for e in g.erros]
    print('falhas de tela:', len(ruim), ruim[:5])
raise SystemExit(bool(ruim))

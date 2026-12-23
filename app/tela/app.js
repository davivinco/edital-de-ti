'use strict';
const V = new URL(document.currentScript.src).search, menu = document.getElementById('menu'), fimtopo = document.getElementById('fimtopo');
const ic = n => { const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), u = document.createElementNS('http://www.w3.org/2000/svg', 'use'); s.setAttribute('class', 'ic'); s.setAttribute('aria-hidden', 'true'); u.setAttribute('href', '/tela/icones.svg' + V + '#' + n); s.append(u); return s; };
const avisar = t => { document.querySelector('.recadinho')?.remove(); const r = el('p', { className: 'recadinho', role: 'alert' }, t); document.body.append(r); setTimeout(() => r.remove(), 6000); };
const raiz = document.getElementById('conteudo'), busca = new URLSearchParams(location.search);
const el = (t, p = {}, ...f) => { const e = document.createElement(t); for (const [k, v] of Object.entries(p)) if (k.startsWith('on')) e.addEventListener(k.slice(2), v); else if (k in e && k !== 'list') e[k] = v; else e.setAttribute(k, v); e.append(...f.flat().filter(x => x != null && x !== false)); return e; };
const api = async (m, c, d) => {
  let r;
  try { r = await fetch('/api/' + c, { method: m, headers: { 'x-vinco': '1', ...(d && { 'content-type': 'application/json' }) }, body: d && JSON.stringify(d) }); } catch { throw Object.assign(new Error('Sem conexão. Tente de novo.'), { status: 0 }); }
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(j.erro || 'Algo deu errado. Tente de novo.'), { status: r.status });
  return j;
};
const reais = c => c == null ? 'sigiloso' : (c / 100).toLocaleString('pt-BR', { style: 'currency', currency: 'BRL' });
const dia = d => d.slice(0, 10).split('-').reverse().join('/');
const quando = d => new Date(d).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' });
// Formata enquanto a pessoa digita e mantém o cursor depois do mesmo algarismo.
const mascara = f => e => { const c = e.target, fim = c.value.slice(c.selectionEnd).replace(/\D/g, '').length, v = f(c.value); if (v === c.value) return; c.value = v; let p = v.length; for (let n = fim; n > 0 && p > 0; p--) if (/\d/.test(v[p - 1])) n--; while (p > 0 && /\D/.test(v[p - 1])) p--; c.setSelectionRange(p, p); };
const fone = v => { if (/^\s*\+(?!55)/.test(v)) return v; let d = v.replace(/\D/g, ''); if (d.length > 11 && d.startsWith('55') || /^\s*\+55/.test(v)) d = d.slice(2); d = d.replace(/^0+/, '').slice(0, 11); if (d.length < 3) return d; const m = d.length > 10 ? 7 : 6; return `(${d.slice(0, 2)}) ${d.slice(2, m)}${d.length > m ? '-' + d.slice(m) : ''}`; };
const documento = v => { const d = v.replace(/\D/g, '').slice(0, 14); return d.length < 12 ? d.replace(/^(\d{3})(\d)/, '$1.$2').replace(/^(\d{3}\.\d{3})(\d)/, '$1.$2').replace(/^(\d{3}\.\d{3}\.\d{3})(\d)/, '$1-$2') : d.replace(/^(\d\d)(\d{3})(\d{3})(\d{4})(\d*)$/, (_, a, b, c, e, f) => `${a}.${b}.${c}/${e}${f && '-' + f}`); };
const campo = (rotulo, p, ajuda) => el('label', { className: 'campo' }, rotulo, el('input', p), ajuda && el('small', {}, ajuda));
const fazer = (texto, f, classe = 'botao') => el('button', { type: 'button', className: classe, onclick: async e => { const b = e.currentTarget; b.disabled = true; try { await f(); } catch (x) { avisar(x.message); } b.disabled = false; } }, texto);
const ficha = (campos, botao, f) => { const s = el('p', { className: 'erro', role: 'alert' }), b = el('button', { className: botao.startsWith('Apagar') ? 'leve perigo' : 'botao' }, botao); return el('form', { className: 'ficha', onsubmit: async e => { e.preventDefault(); b.disabled = true; s.textContent = ''; try { await f(Object.fromEntries(new FormData(e.target)), e.target); } catch (x) { s.textContent = x.message; } b.disabled = false; } }, campos, b, s); };

const hora = d => { const t = d.slice(0, 16).split('T'); return `${dia(t[0])} às ${t[1]}`; };
let E, aba = 'novas', F = { uf: '', cidade: '', ordem: '' };
const falta = d => Math.ceil((new Date(d + '-03:00') - Date.now()) / 864e5);
const prazo = d => { if (!d) return el('span', { className: 'selo' }, 'sem prazo informado'); const f = falta(d); return el('span', { className: 'selo' + (f <= 3 ? ' pressa' : '') }, f <= 0 ? 'encerrada' : f === 1 ? `até ${hora(d)}, menos de 1 dia` : `até ${hora(d)}, ${f} dias`); };

async function painel() {
  try { E = await api('GET', 'estado'); } catch (x) { if (x.status === 401) porta(!busca.has('entrar')); else raiz.replaceChildren(el('section', { className: 'area' }, el('p', { className: 'erro' }, x.message))); return; }
  if (E.liberado && !E.perfil.categorias && !E.admin) return perfil(true);
  if (!E.liberado) return conta();
  const area = topo(E.admin ? 'Licitações abertas' : 'Suas licitações', 'Licitações'), corpo = el('div', { className: 'painel-lista' }, 'Carregando…');
  const abas = el('div', { className: 'abas' }, [['novas', 'No seu perfil'], ['salva', 'Salvas'], ['descartada', 'Descartadas']].map(([k, t]) => el('button', { type: 'button', ...(aba === k && { 'aria-current': 'true' }), onclick: () => { aba = k; F = { uf: '', cidade: '', ordem: '' }; painel(); } }, t)));
  if (!E.assinatura && !E.admin) area.append(el('div', { className: 'aviso lado sep' }, el('p', {}, `Teste grátis até ${dia(E.ate)}. Depois, ${reais(E.centavos)} por mês.`), el('p', {}, fazer('Assinar', conta, 'leve'))));
  if (E.correio && !E.confirmado && !E.admin) area.append(confirmar());
  else if (!(E.correio && E.por_email && E.confirmado) && (!E.aparelhos || (temAviso && !await ligado()))) area.append(avisos());
  area.append(abas, corpo); raiz.replaceChildren(area);
  const filtros = el('form', { className: 'filtros', hidden: true, onsubmit: e => e.preventDefault() }); corpo.before(filtros);
  await listar(corpo, filtros);
}
let vez = 0;
async function listar(corpo, filtros) {
  const n = ++vez; let r;
  try { r = await api('GET', 'licitacoes?' + new URLSearchParams({ aba, ...F })); } catch (x) { if (n === vez) corpo.replaceChildren(el('p', { className: 'erro' }, x.message), el('p', {}, fazer('Tentar de novo', painel, 'leve'))); return; }
  if (n !== vez) return;
  const filtrado = F.uf || F.cidade, muda = d => { Object.assign(F, d); return listar(corpo, filtros); };
  const lista = (rotulo, valor, itens, aoMudar) => { const s = el('select', { onchange: () => aoMudar(s.value) }, itens.map(([v, t]) => el('option', { value: v }, t))); s.value = valor; return el('label', { className: 'campo' }, rotulo, s); };
  const foco = [...filtros.querySelectorAll('select')].indexOf(document.activeElement);
  filtros.hidden = r.lugares.length < 2 && r.total < 2 && !filtrado;
  filtros.replaceChildren(lista('Estado', F.uf, [['', 'Todos'], ...[...new Set(r.lugares.map(l => l.slice(-2)))].sort().map(u => [u, u])], uf => muda({ uf, cidade: '' })),
    lista('Cidade', F.cidade, [['', 'Todas'], ...r.lugares.filter(l => !F.uf || l.endsWith('/' + F.uf)).map(l => [l, F.uf ? l.slice(0, -3) : l])], cidade => muda({ cidade })),
    lista('Ordem', F.ordem, [['', aba === 'novas' ? 'Mais recentes' : 'Padrão'], ['maior', 'Maior preço'], ['menor', 'Menor preço'], ['prazo', 'Prazo mais próximo']], ordem => muda({ ordem })), filtrado ? fazer('Limpar', () => muda({ uf: '', cidade: '' }), 'link') : '');
  if (foco >= 0) filtros.querySelectorAll('select')[foco].focus();
  const vazio = { novas: E.perfil.categorias ? 'Nada aberto com este perfil agora. Procuramos de novo a cada 3 horas.' : 'Escolha seu perfil para ver as licitações.', salva: 'Você ainda não salvou nenhuma.', descartada: 'Nenhuma descartada.' };
  corpo.replaceChildren(...(r.lista.length ? [el('p', {}, r.total === 1 ? '1 licitação' : `${r.total} licitações${r.total > 200 ? ', as 200 primeiras abaixo' : ''}`), ...r.lista.map(cartao)] : [el('p', {}, filtrado ? 'Nenhuma neste lugar.' : vazio[aba])]));
}
const mudar = (c, estado, nota) => api('POST', `licitacoes/${c.id}/marcar`, { estado, nota });
function cartao(c) {
  const li = el('article', { className: 'edital' }), detalhe = el('div'), some = () => li.replaceWith(el('p', { className: 'nota' }, `Pronto: ${c.titulo.length > 60 ? c.titulo.slice(0, 60) + '…' : c.titulo}`));
  const abrir = async () => { if (detalhe.childNodes.length) { detalhe.replaceChildren(); ver.setAttribute('aria-expanded', 'false'); return; } const d = await api('GET', 'licitacoes/' + c.id), todos = d.itens.length ? d.itens : d.itens_todos, nota = el('textarea', { rows: 2, maxLength: 1000, value: d.marca?.nota || '', placeholder: 'Anotação da sua equipe', 'aria-label': 'Anotação' });
    detalhe.replaceChildren(d.titulo !== d.objeto ? el('p', {}, el('b', {}, 'Objeto completo. '), d.objeto) : '', d.complemento ? el('p', {}, d.complemento) : '', el('p', {}, todos.length ? el('b', {}, `${todos.length} ${todos.length === 1 ? 'item' : 'itens'}${d.itens.length ? ' de TI' : ', os de TI primeiro'}`) : c.portal === 'Compras.gov.br' ? 'Reconhecemos esta compra pelo texto do objeto. A fonte ainda não trouxe itens com código de TI para ela. Confira no edital.' : `Reconhecemos esta compra pelo texto do objeto. Publicada no PNCP por ${c.portal}. Os itens estão no edital.`), el('ol', { className: 'itens' }, todos.map(item)),
      aba === 'salva' ? el('div', { className: 'campo' }, nota, fazer('Salvar anotação', () => mudar(c, 'salva', nota.value).then(() => avisar('Anotação salva.')), 'leve')) : ''); ver.setAttribute('aria-expanded', 'true'); };
  const ver = fazer(c.pelo_objeto ? 'Ver detalhes' : 'Itens e preços', abrir, 'botao'); ver.setAttribute('aria-expanded', 'false');
  li.append(el('h3', {}, c.titulo), el('p', {}, `${c.quem}, ${c.municipio}/${c.uf}. ${c.modalidade}${c.srp ? ', registro de preços' : ''}.`),
    el('p', { className: 'lado' }, el('b', {}, c.valor ? `${reais(c.valor)} em TI` : c.estimado ? `${reais(c.estimado)} na compra inteira` : c.pelo_objeto ? 'Valor no edital' : 'Valor sigiloso'), c.pelo_objeto && el('span', { className: 'selo' }, 'pelo objeto'), prazo(c.encerramento), c.exclusivo && el('span', { className: 'selo' }, 'só ME e EPP'), !/divulgada/i.test(c.situacao) && el('span', { className: 'selo pressa' }, c.situacao)), c.nota ? el('p', { className: 'recado' }, c.nota) : '',
    el('p', { className: 'lado' }, ver, aba !== 'salva' && fazer('Salvar', async () => { await mudar(c, 'salva'); some(); }, 'leve'), aba !== 'descartada' && fazer('Descartar', async () => { await mudar(c, 'descartada'); some(); }, 'link'), aba !== 'novas' && fazer('Voltar para o perfil', async () => { await mudar(c, null); some(); }, 'link'), el('a', { href: c.pncp, target: '_blank', rel: 'noopener' }, 'Edital no PNCP'), c.compras && el('a', { href: c.compras, target: '_blank', rel: 'noopener' }, c.portal === 'Compras.gov.br' ? c.portal : 'Site da disputa')), detalhe);
  return li;
}
const texto = i => !i.texto ? '' : i.texto.length <= 320 ? el('p', { className: 'texto' }, i.texto) : el('details', { className: 'texto' }, el('summary', {}, el('span', { className: 'previa' }, i.texto.slice(0, 400)), el('span', { className: 'abre-texto' }, 'Ver descrição completa'), el('span', { className: 'fecha-texto' }, 'Fechar descrição')), el('p', {}, i.texto),
  i.descricao.length >= 2000 && i.descricao.length <= 2048 && el('p', { className: 'nota' }, 'A fonte limita o texto neste ponto. O restante está no edital.'));
const item = i => el('li', { className: 'item' }, el('span', { className: 'num', title: `Item ${i.numero}` }, i.numero), el('div', { className: 'oque' }, el('h4', {}, i.nome), el('p', { className: 'qtd' }, `${i.quantidade.toLocaleString('pt-BR')} ${i.medida}`)),
  el('p', { className: 'preco' }, i.unitario || i.total ? [el('b', {}, reais(i.total || Math.round(i.unitario * i.quantidade))), i.unitario && i.quantidade !== 1 && el('span', {}, `${reais(i.unitario)} cada`)] : [el('b', { className: 'sem' }, 'Sem preço'), el('span', {}, 'não informado pelo órgão')]), texto(i),
  i.vencedores && el('p', { className: 'pre' }, el('b', {}, `Já saiu por ${reais(i.vencedores.mediana)}`), i.vencedores.n > 1 ? ` (mediana de ${i.vencedores.n} compras do mesmo código, de ${reais(i.vencedores.menor)} a ${reais(i.vencedores.maior)}). ` : ' na única compra do mesmo código que temos. ', 'Última em ', dia(i.vencedores.ultimos[0].data), '.', i.vencedores.maior > 5 * i.vencedores.menor ? ' A faixa é larga: o código reúne produtos bem diferentes, compare com cuidado.' : ''));
const bloco = (...x) => el('div', { className: 'quadro' }, ...x);
function topo(t, onde) {
  menu.replaceChildren(...[['Licitações', () => { aba = 'novas'; return painel(); }], ['Perfil', () => perfil(false)], ['Conta', conta], E.admin && ['Vendas', vendas]].filter(Boolean).map(([n, f]) => { const b = fazer(n, f, ''); if (n === onde) b.setAttribute('aria-current', 'page'); return b; }));
  fimtopo.replaceChildren(fazer('Sair', async () => { await api('POST', 'sair'); location.href = '/'; }, 'leve'));
  const h = el('h1', { tabIndex: -1 }, t); setTimeout(() => h.focus({ preventScroll: true })); // leitor de tela anuncia a página nova
  return el('section', { className: 'area' }, h);
}

const confirmar = () => el('div', { className: 'aviso bom' }, el('h2', {}, 'Confirme seu e-mail'), el('p', {}, E.link_enviado ? 'Enviamos um link para ' : 'Podemos mandar um link para ', el('b', {}, E.email), `. Depois de confirmar, o resumo das 7h chega nos dias em que houver novidade.${E.link_enviado ? ' Não achou? Veja no spam e marque “Não é spam”, para os próximos chegarem na caixa de entrada.' : ''}`), el('p', {}, fazer(E.link_enviado ? 'Enviar de novo' : 'Enviar o link', async () => { await api('POST', 'correio/reenviar'); avisar('Enviado. Pode levar alguns minutos.'); }, 'leve')));
const temAviso = 'serviceWorker' in navigator && 'PushManager' in window;
const inscricao = async () => temAviso ? (await navigator.serviceWorker.getRegistration('/'))?.pushManager.getSubscription() : null;
const ligado = async () => !!await inscricao();
function avisos() {
  const pode = temAviso && E.chave, ios = /iPhone|iPad/.test(navigator.userAgent);
  return el('div', { className: 'aviso bom' }, el('h2', {}, 'Receba o resumo todo dia às 7h'), el('p', {}, pode ? 'O aviso chega como notificação deste aparelho, só quando há novidade ou prazo vencendo.' : ios ? 'No iPhone, toque em Compartilhar e em Adicionar à Tela de Início. Abra por lá e ligue os avisos.' : 'Este navegador não tem notificações. Use Chrome, Edge ou Firefox, ou assine a agenda de prazos em Conta.'), pode && el('p', {}, fazer('Ligar avisos neste aparelho', ligar)));
}
async function ligar() {
  if (await Notification.requestPermission() !== 'granted') throw new Error('O navegador bloqueou os avisos. Libere as notificações deste site e tente de novo.');
  const r = await navigator.serviceWorker.register('/sw.js'); await navigator.serviceWorker.ready;
  const chave = Uint8Array.from(atob(E.chave.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));
  const s = await r.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: chave }), d = await api('POST', 'aparelhos', s.toJSON());
  avisar(d.enviados ? 'Avisos ligados. Uma notificação de teste está chegando.' : 'O aparelho foi salvo, mas o teste não chegou. Tente ligar de novo.'); await painel();
}

function perfil(primeiro) {
  const p = E.perfil, tem = (l, v) => (p[l] || []).includes(v), caixa = (n, v, t) => el('label', { className: 'marcar' }, el('input', { type: 'checkbox', name: n, value: v, checked: tem(n, v) }), el('span', {}, t));
  const real = v => { const t = v.split(',')[0].replace(/\D/g, '').slice(0, 10); return t ? 'R$ ' + Number(t).toLocaleString('pt-BR') : ''; }, dinheiro = v => v == null ? '' : real(String(Math.round(v / 100))), ler = v => { const t = v.split(',')[0].replace(/\D/g, ''); return t ? Number(t) * 100 : null; };
  const f = ficha([el('fieldset', { className: 'opcoes' }, el('legend', {}, 'O que você vende'), Object.entries(E.categorias).map(([k, v]) => caixa('categorias', k, v))), el('fieldset', { className: 'opcoes uf' }, el('legend', {}, 'Estados. Sem marcar nenhum, vale o Brasil todo'), E.ufs.map(u => caixa('ufs', u, u))),
    el('fieldset', { className: 'opcoes dupla' }, el('legend', {}, 'Valor da compra (opcional)'), campo('A partir de', { name: 'minimo', inputMode: 'numeric', placeholder: 'R$ 10.000', value: dinheiro(p.minimo), oninput: mascara(real) }), campo('Até', { name: 'maximo', inputMode: 'numeric', placeholder: 'R$ 500.000', value: dinheiro(p.maximo), oninput: mascara(real) }), el('p', { className: 'nota' }, 'Quando a compra mistura TI com outras coisas, vale só a parte de TI. Compras sem valor publicado aparecem sempre.')),
    el('fieldset', { className: 'opcoes dupla' }, el('legend', {}, 'Filtrar por palavra (opcional)'), campo('Quero só as que falam de', { name: 'so', maxLength: 600, placeholder: 'firewall, autocad', value: (p.so || []).join(', ') }, 'Basta ter uma das palavras. Vazio: mostra tudo o que você marcou acima.'),
    campo('Esconder as que falam de', { name: 'fora', maxLength: 600, placeholder: 'toner, locação', value: (p.fora || []).join(', ') }, 'Se a descrição da compra tiver uma das palavras, ela some da lista.'), el('p', { className: 'nota' }, 'Separe as palavras por vírgula.')),
    el('label', { className: 'marcar' }, el('input', { type: 'checkbox', name: 'dispensa', checked: p.dispensa !== false }), el('span', {}, 'Incluir dispensas eletrônicas', el('small', { className: 'explica' }, 'São compras de menor valor, sem a licitação completa. As empresas também disputam preço pelo site, mas o prazo é curto. É um bom começo para quem nunca vendeu ao governo. ', el('a', { href: '/guias/dispensa-eletronica-de-ti', target: '_blank' }, 'Saiba mais'))))], 'Salvar e ver licitações', async (d, form) => {
    const v = new FormData(form); await api('PUT', 'perfil', { categorias: v.getAll('categorias'), ufs: v.getAll('ufs'), minimo: ler(d.minimo), maximo: ler(d.maximo), so: d.so, fora: d.fora, dispensa: !!d.dispensa }); aba = 'novas'; await painel(); });
  f.classList.add('larga', 'quadro'); const area = topo(primeiro ? 'O que interessa para você?' : 'Seu perfil', 'Perfil'); area.append(f); raiz.replaceChildren(area); scrollTo(0, 0);
}

async function conta() {
  E = await api('GET', 'estado');
  const a = E.assinatura, area = topo('Sua conta', 'Conta'), aberto = a && ['pendente', 'atrasada'].includes(a.situacao), assinar = async () => { const r = await api('POST', 'assinar', { plano: 'mensal', documento: doc?.value }); if (r.link) location.href = r.link; else await conta(); };
  const doc = E.modo === 'asaas' && !E.teste ? el('input', { inputMode: 'numeric', maxLength: 18, autocomplete: 'off', oninput: mascara(documento) }) : null, pedeDoc = doc ? el('label', { className: 'campo porta' }, 'CPF ou CNPJ de quem paga', doc) : '';
  if (!E.admin) {
    if (aberto) area.append(el('div', { className: 'aviso' }, el('h2', {}, a.situacao === 'pendente' ? `Pedido registrado: ${reais(E.centavos)} por mês` : 'Pagamento em aberto'), el('p', {}, a.link ? 'Abra a fatura e pague por Pix, boleto ou cartão.' : doc ? 'Informe o documento de quem paga e peça a fatura.' : E.teste ? 'Conta de teste: simule o pagamento.' : 'Os dados do Pix vão para o contato do seu cadastro. O acesso é liberado quando ele entrar.'), !a.link && pedeDoc, el('p', { className: 'lado' }, a.link && el('a', { className: 'botao', href: a.link, rel: 'noopener' }, 'Abrir a fatura'), !a.link && (a.situacao === 'atrasada' || doc) && fazer('Pedir de novo', assinar), E.teste && a.situacao === 'pendente' && fazer('Simular pagamento', async () => { await api('POST', 'simular-pagamento'); await conta(); }), fazer('Cancelar', sair, 'link perigo'))));
    else if (a?.situacao === 'ativa') area.append(el('div', { className: 'aviso bom' }, el('h2', {}, `Assinatura ativa até ${dia(a.valida_ate)}`), E.renovar && pedeDoc, el('p', { className: 'lado' }, E.renovar && fazer('Renovar por mais um mês', assinar), fazer('Cancelar assinatura', sair, 'link perigo'))));
    else area.append(el('div', { className: 'aviso' }, el('h2', {}, E.liberado ? `Seu acesso vai até ${dia(E.ate)}` : 'Seu teste terminou'), el('p', {}, `Para continuar, são ${reais(E.centavos)} por mês. Cancele quando quiser.`), pedeDoc, el('p', {}, fazer('Assinar por ' + reais(E.centavos), assinar))));
  }
  const url = `${location.origin}/agenda/${E.agenda}.ics`;
  area.append(bloco(el('h2', {}, 'Prazos na sua agenda'), el('p', {}, 'Adicione este endereço no Google Agenda (Outras agendas, Por URL), no Outlook ou no celular. As licitações salvas aparecem com o fim do prazo. Não compartilhe: quem tem o endereço vê suas salvas.'), el('pre', {}, url), el('p', { className: 'lado' }, fazer('Copiar endereço', () => navigator.clipboard.writeText(url), 'leve'), fazer('Trocar endereço', async () => { if (confirm('O endereço atual para de funcionar. Trocar?')) { await api('POST', 'agenda'); await conta(); } }, 'link'))));
  if (E.correio && !E.admin) area.append(!E.confirmado ? confirmar() : el('div', { className: 'quadro lado sep' }, E.por_email ? `Resumo das 7h por e-mail: ligado, para ${E.email}.` : 'Resumo das 7h por e-mail: desligado.', fazer(E.por_email ? 'Desligar' : 'Ligar', async () => { await api('POST', 'correio/avisos', { ligado: !E.por_email }); await conta(); }, E.por_email ? 'link' : 'leve')));
  area.append(E.aparelhos ? el('div', { className: 'quadro lado sep' }, `Avisos ligados em ${E.aparelhos} ${E.aparelhos === 1 ? 'aparelho' : 'aparelhos'}.`, fazer('Desligar todos', async () => { await api('POST', 'aparelhos/desligar'); await (await inscricao())?.unsubscribe(); await conta(); }, 'link')) : avisos());
  if (E.aparelhos && temAviso && !await ligado()) area.append(avisos());
  area.append(bloco(el('h2', {}, 'Senha'), ficha([campo('Senha atual', { type: 'password', name: 'atual', required: true, autocomplete: 'current-password' }), campo('Senha nova', { type: 'password', name: 'nova', required: true, minLength: 10, autocomplete: 'new-password' }, 'Pelo menos 10 caracteres.')], 'Trocar senha', async (d, f) => { await api('POST', 'senha', d); f.reset(); avisar('Senha trocada.'); })));
  if (!E.admin) area.append(bloco(el('h2', {}, 'Apagar a conta'), el('p', {}, 'Cancela a assinatura e apaga na hora o cadastro, o perfil e as anotações.'), ficha([campo('Sua senha', { type: 'password', name: 'senha', required: true, autocomplete: 'current-password' })], 'Apagar minha conta', async d => { if (confirm('Apagar a conta? Não dá para desfazer.')) { await api('POST', 'apagar-conta', d); location.href = '/'; } })));
  raiz.replaceChildren(area); scrollTo(0, 0);
}
const sair = async () => { if (!confirm('Cancelar a assinatura? O acesso pago continua até o fim do período.')) return; await api('POST', 'cancelar'); await conta(); };
function porta(nova) {
  const campos = [nova && campo('Seu nome', { name: 'nome', required: true, maxLength: 120, autocomplete: 'name' }), campo('E-mail', { type: 'email', name: 'email', required: true, autocomplete: 'email' }), nova && campo('WhatsApp', { type: 'tel', name: 'telefone', autocomplete: 'tel', maxLength: 24, placeholder: '(11) 91234-5678', oninput: mascara(fone) }, 'Opcional. Só para falar do seu pedido.'), campo('Senha', { type: 'password', name: 'senha', required: true, minLength: nova ? 10 : 1, autocomplete: nova ? 'new-password' : 'current-password' }, nova && 'Pelo menos 10 caracteres.'),
    nova && el('label', { className: 'marcar' }, el('input', { type: 'checkbox', name: 'aceite', required: true }), el('span', {}, 'Li e aceito os ', el('a', { href: '/termos', target: '_blank' }, 'termos'), ' e a ', el('a', { href: '/privacidade', target: '_blank' }, 'política de privacidade'), '.'))].filter(Boolean);
  menu.replaceChildren(); fimtopo.replaceChildren(el('a', { className: 'entrar', href: '/suporte' }, 'Suporte'));
  raiz.replaceChildren(el('div', { className: 'entrada' }, el('section', { className: 'porta' }, el('h1', {}, nova ? 'Crie sua conta' : 'Entre na sua conta'), nova && el('p', {}, 'Sete dias grátis, sem cartão.'), ficha(campos, nova ? 'Criar conta' : 'Entrar', async d => { if (nova) d = { ...d, aceite: true, origem: sessionStorage.origem || '' }; await api('POST', nova ? 'cadastrar' : 'entrar', d); await painel(); }), el('p', {}, fazer(nova ? 'Já tenho conta' : 'Criar uma conta', () => porta(!nova), 'link')), !nova && el('p', {}, fazer('Esqueci a senha', perdi, 'link'))),
    el('aside', { className: 'motivos' }, el('h2', {}, 'Menos tempo procurando, mais tempo montando proposta'), el('ul', {}, [['tag', 'Só licitações de TI', 'Federais, estaduais e municipais, pelo código do item ou pelo objeto.'], ['bell', 'Aviso às 7h', 'Uma notificação por dia, e só quando há novidade.'], ['chart-column', 'Preço que já venceu', 'Por quanto o mesmo código foi fechado em outros órgãos.']].map(([i, t, d]) => el('li', {}, el('i', { className: 'fichaic' }, ic(i)), el('div', {}, el('b', {}, t), el('span', {}, d))))))));
}
const cartaz = (titulo, ...f) => { menu.replaceChildren(); raiz.replaceChildren(el('div', { className: 'entrada' }, el('section', { className: 'porta' }, el('h1', {}, titulo), f))); };
function perdi() {
  cartaz('Crie uma senha nova', el('p', {}, 'Informe o e-mail da conta. Enviamos um link que vale por 1 hora.'), ficha([campo('E-mail', { type: 'email', name: 'email', required: true, autocomplete: 'email' })], 'Enviar o link', async d => { await api('POST', 'senha/pedir', d);
    cartaz('Veja seu e-mail', el('p', {}, 'Se houver uma conta com ', el('b', {}, d.email), ', o link chega em alguns minutos. Olhe também o spam.'), el('p', { className: 'nota' }, 'Não chegou? Fale com o ', el('a', { href: '/suporte' }, 'suporte'), '.'), el('p', {}, fazer('Voltar para a entrada', () => porta(false), 'link'))); }), el('p', { className: 'nota' }, 'Sem acesso ao e-mail? Fale com o ', el('a', { href: '/suporte' }, 'suporte'), '.'), el('p', {}, fazer('Voltar para a entrada', () => porta(false), 'link')));
}
// Links dos e-mails: o código vem depois do # e sai da barra de endereço assim que é lido.
async function chegada() {
  const [tipo, bilhete] = location.hash.slice(1).split('=');
  if (!bilhete || !['confirmar', 'senha', 'parar'].includes(tipo)) return painel();
  history.replaceState(null, '', location.pathname + '?entrar'); busca.set('entrar', '');
  if (tipo === 'senha') return cartaz('Crie uma senha nova', ficha([campo('Senha nova', { type: 'password', name: 'nova', required: true, minLength: 10, autocomplete: 'new-password' }, 'Pelo menos 10 caracteres.')], 'Salvar e entrar', async d => { await api('POST', 'senha/nova', { ...d, bilhete }); avisar('Senha trocada.'); await painel(); }), el('p', {}, fazer('Pedir outro link', perdi, 'link')));
  const seguir = el('p', {}, fazer('Abrir meu painel', painel));
  if (tipo === 'parar') return cartaz('Parar de receber o resumo?', el('p', {}, 'Os e-mails das 7h param. Sua conta e seu perfil continuam iguais.'), el('p', {}, fazer('Parar os e-mails', async () => { await api('POST', 'correio/parar?bilhete=' + encodeURIComponent(bilhete)); cartaz('Pronto, os e-mails pararam', el('p', {}, 'Para voltar a receber, ligue de novo em Conta.'), seguir); })), seguir);
  try { await api('POST', 'correio/confirmar', { bilhete }); cartaz('E-mail confirmado', el('p', {}, 'O resumo chega às 7h, nos dias em que houver novidade no seu perfil. Se este e-mail caiu no spam, marque “Não é spam” para não perder os próximos.'), seguir); } catch (x) { cartaz('Não deu para confirmar', el('p', { className: 'erro' }, x.message), seguir); }
}
async function vendas() {
  const area = topo('Vendas', 'Vendas');
  const a = await api('GET', 'admin'), r = a.numeros, feito = (tipo, id) => async () => { await api('POST', 'admin/feito', { tipo, id }); await vendas(); };
  const lista = (t, l, f) => area.append(bloco(el('h2', {}, t), l.length ? el('ul', { className: 'linhas' }, l.map(f)) : el('p', { className: 'nota' }, 'Nada por aqui.')));
  area.append(el('div', { className: 'resumo' }, [['Visitas', r.visitas], ['Contatos', r.contatos], ['Cadastros', r.cadastros], ['Montaram perfil', r.perfis], ['Pedidos', r.pedidos], ['Vendas', r.vendas], ['Receita', reais(r.receita)], ['Custo', reais(r.custo)]].map(([k, v]) => el('div', {}, k, el('b', {}, String(v))))));
  lista('Tarefas de venda', a.tarefas, t => el('li', {}, el('h3', {}, t.titulo), el('p', {}, t.contato), el('p', { className: 'recado' }, t.texto), el('p', { className: 'lado' }, fazer('Copiar mensagem', () => navigator.clipboard.writeText(t.texto), 'leve'), fazer('Feito', feito('tarefa', t.id), 'link'))));
  lista('Contatos', a.contatos, c => el('li', {}, el('h3', {}, c.nome), el('p', {}, `${c.contato} | ${quando(c.criado)} | ${c.origem || 'direto'}`), c.mensagem && el('p', { className: 'recado' }, c.mensagem), el('p', { className: 'lado' }, fazer('Resolvido', feito('contato', c.id), 'leve'), fazer('Era teste', feito('contato-teste', c.id), 'link'))));
  lista('Últimas coletas', a.coletas, c => el('li', {}, `${quando(c.criado)}: ${c.dados.itens} itens, ${c.dados.compras_novas} compras novas, ${c.dados.erros} erros`));
  lista('Últimas varreduras do PNCP', a.varreduras, c => el('li', {}, `${quando(c.criado)}: ${c.dados.lidas} lidas, ${c.dados.ti} de TI, ${c.dados.novas} novas, ${c.dados.erros} erros`));
  lista('De onde vêm as visitas', a.origens, o => el('li', {}, `${o.origem} em ${o.pagina}: ${o.n}`));
  lista('Clientes', a.clientes, c => el('li', { className: 'lado sep' }, el('span', {}, `${c.nome}, ${c.email} ${c.telefone}, ${c.situacao || 'em teste grátis'}${c.valida_ate ? ' até ' + dia(c.valida_ate) : ''}${c.teste ? ', conta de teste' : ''}`), el('span', { className: 'lado' }, fazer('Registrar Pix e liberar', async () => { if (confirm(`O Pix de ${c.nome} entrou? Libera 31 dias.`)) { await api('POST', 'admin/liberar', { cliente: c.id, plano: 'mensal' }); await vendas(); } }, 'leve'), c.valida_ate && fazer('Registrar devolução', async () => { if (confirm(`O último Pix de ${c.nome} já foi devolvido? O acesso dele sai.`)) { await api('POST', 'admin/devolver', { cliente: c.id }); await vendas(); } }, 'link'), fazer('Senha provisória', async () => { if (confirm('Gerar uma senha nova para este cliente?')) prompt('Entregue ao cliente:', (await api('POST', 'admin/senha', { cliente: c.id })).senha); }, 'link'), fazer(c.teste ? 'Não é teste' : 'Marcar como teste', async () => { await api('POST', 'admin/teste', { cliente: c.id, teste: !c.teste }); await vendas(); }, 'link'))));
  raiz.replaceChildren(area); scrollTo(0, 0);
}
chegada();

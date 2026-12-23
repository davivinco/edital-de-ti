'use strict';
const $ = s => document.querySelector(s);
let origem = new URLSearchParams(location.search).get('utm_source') || sessionStorage.origem || '';
if (!origem && document.referrer) { const h = new URL(document.referrer).hostname; if (h !== location.hostname) origem = h; }
if (origem) sessionStorage.origem = origem.slice(0, 60);
const enviar = (url, dados) => fetch(url, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(dados), keepalive: true });
if (!sessionStorage['v' + location.pathname] && !navigator.webdriver) {
  sessionStorage['v' + location.pathname] = 1;
  enviar('/api/visita', { pagina: location.pathname, origem }).catch(() => {});
}
addEventListener('click', e => { const m = $('.mais[open]'); if (m && !(m.contains(e.target) && !e.target.closest('a'))) m.open = false; });
$('.busca.completa [name=uf]')?.addEventListener('change', () => { $('[name=cidade]').value = ''; });
const fone = d => `(${d.slice(0, 2)}) ${d.slice(2, -4)}-${d.slice(-4)}`;
for (const c of document.querySelectorAll('[name=contato]')) c.addEventListener('blur', () => { if (/^[\d\s()+.-]+$/.test(c.value)) { const d = c.value.replace(/\D/g, '').replace(/^55(?=\d{10,11}$)/, ''); if (d.length === 10 || d.length === 11) c.value = fone(d); } });
for (const f of document.querySelectorAll('form.contato')) f.addEventListener('submit', async e => {
  e.preventDefault();
  const aviso = f.querySelector('[role=status]'), botao = f.querySelector('button');
  botao.disabled = true;
  try {
    const r = await enviar('/api/contato', { ...Object.fromEntries(new FormData(f)), origem }), d = await r.json();
    aviso.className = r.ok ? 'ok' : 'erro'; aviso.textContent = r.ok ? 'Recebido. A resposta vai para o contato que você deixou.' : d.erro;
    if (r.ok) f.reset();
  } catch { aviso.className = 'erro'; aviso.textContent = 'Sem conexão. Tente de novo.'; }
  botao.disabled = false;
});
if (!matchMedia('(prefers-reduced-motion: reduce)').matches && 'IntersectionObserver' in window) {
  document.documentElement.classList.add('move');
  const io = new IntersectionObserver(l => l.forEach(i => { if (i.isIntersecting) { i.target.classList.add('visto'); io.unobserve(i.target); } }), { threshold: .08 });
  document.querySelectorAll('.compras > li, .cabeca, .bento article, .plano > div, .perguntas details, .fecho > *, .guias li, .dicas li').forEach(e => { if (e.getBoundingClientRect().top < innerHeight) return; e.classList.add('entra'); io.observe(e); });
}

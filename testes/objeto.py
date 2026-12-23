"""Mede as regras de texto contra compras já classificadas. Uso: objeto.py amostra.json [v]
A amostra é uma lista de {o: objeto, k: categorias pelos códigos ou null, v: centavos em TI, t: reais no total, p: publicação, m: modalidade}."""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parents[1]))
from app.objeto import categorias

CORTE = '2026-12-18'  # daqui em diante a fonte não tinha itens quando a amostra foi feita
d = [x for x in json.load(open(sys.argv[1], encoding='utf-8')) if x['m'][:3] in ('Pre', 'Dis', 'Con')]
v = [(x, categorias(x['o'])) for x in d if x['p'] < CORTE]
marcadas = [(x, c) for x, c in v if c]
certas = [(x, c) for x, c in marcadas if x['k']]
principais = [(x, c) for x, c in v if x['k'] and x['t'] and (x['v'] or 0) / 100 >= .5 * x['t']]
print('compras', len(v), '| marcadas', len(marcadas), '| com código de TI', len(certas), f'({len(certas) / len(marcadas):.0%})', '| principais achadas', f'{sum(bool(c) for _, c in principais) / len(principais):.0%} de {len(principais)}',
      '| categoria coincide', f'{sum(bool(set(c) & set(x["k"])) for x, c in certas) / len(certas):.0%}', '| recentes marcadas', sum(bool(categorias(x['o'])) and not x['k'] for x in d if x['p'] >= CORTE))
if len(sys.argv) > 2:
    for x, c in marcadas:
        if not x['k']:
            print('SEM CÓDIGO', c, '|', ' '.join(x['o'].split())[:170])
    for x, c in principais:
        if not c:
            print('PERDIDA', x['k'], '|', ' '.join(x['o'].split())[:150])

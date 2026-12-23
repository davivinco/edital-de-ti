"""Consultas usadas pela API e pelas páginas públicas."""
import datetime as dt
import functools
import re
import statistics
import time
import unicodedata

from .coleta import CATEGORIAS, FORA

UFS = ['AC', 'AL', 'AP', 'AM', 'BA', 'CE', 'DF', 'ES', 'GO', 'MA', 'MT', 'MS', 'MG', 'PA', 'PB', 'PR', 'PE', 'PI', 'RJ', 'RN', 'RS', 'RO', 'RR', 'SC', 'SP', 'SE', 'TO']
AGORA = "now() AT TIME ZONE 'America/Sao_Paulo'"
# O valor é só o da parte de TI. Vazio quer dizer orçamento sigiloso ou não informado.
BASE = '''SELECT c.id, c.orgao, c.unidade, c.uf, c.municipio, c.modalidade, c.srp, c.objeto, c.situacao, c.publicada, c.encerramento, c.criado, c.cnpj, c.ano, c.sequencial,
 coalesce(t.categorias, c.pelo_texto) AS categorias, t.n = 0 AS pelo_objeto, t.n, t.valor::bigint AS valor, t.parcial, c.fonte, c.link, c.estimado, coalesce(t.exclusivo, false) AS exclusivo {campos} FROM compras c
 JOIN LATERAL (SELECT array_agg(DISTINCT categoria) AS categorias, count(*)::int AS n, sum(total) AS valor, sum(total) IS NOT NULL AND bool_or(total IS NULL) AS parcial, bool_and(exclusivo) AS exclusivo FROM itens i WHERE i.compra = c.id) t ON t.n > 0 OR c.pelo_texto IS NOT NULL '''
ABERTAS = f"c.encerramento > {AGORA} AND c.situacao NOT IN ('Suspensa', 'Revogada', 'Anulada', 'Excluída') "


SIGLAS = {*UFS, *'TI TIC TICS IFRS IFSP UFRJ SESC SENAC SENAI SESI INSS IBGE SRP ME EPP USB LED SSD HD RAM IP VPN VOIP WI-FI ERP SAAS IAAS PAAS PABX CFTV DVR NVR UPS PDF RFID GPS LAN WAN CNPJ LTDA S.A. CPU TV HDMI UTP NGFW AWS II III IV VI VII VIII IX'.split()} - {'SE', 'PA', 'AM', 'PE'}
LIGA = {'de', 'da', 'do', 'das', 'dos', 'e', 'em', 'a', 'o', 'para'}


def _gritado(t):
    letras = [c for c in t if c.isalpha()]
    return bool(letras) and sum(c.isupper() for c in letras) >= .8 * len(letras)


def calmo(t):
    """Texto todo em maiúsculas vira frase comum. O que já vem misturado fica como está."""
    t = re.sub(r'^[^\w"\'(\[]+', '', t)
    if not _gritado(t):
        return t
    s = re.sub(r'[^\s,;:()/]+', lambda m: m[0] if m[0].strip('."') in SIGLAS or any(c.isdigit() for c in m[0]) else m[0].lower(), t)
    return re.sub(r'(^\W*|[.!?]\s+)([a-zà-ú])', lambda m: m[1] + m[2].upper(), s)


def nome(t):
    if not _gritado(t):
        return t
    s = re.sub(r'[^\W\d_]+', lambda m: m[0] if m[0] in SIGLAS or m[0] == 'MGI' else m[0].lower() if m.start() and m[0].lower() in LIGA else m[0].capitalize(), t)
    return re.sub(r'([a-zà-ú]{2,})([.,])(?=[^\W\d_])', r'\1\2 ', s)


ACENTOS = {'Municipio': 'Município', 'Camara': 'Câmara', 'Agencia': 'Agência', 'Consorcio': 'Consórcio', 'Fundacao': 'Fundação', 'Servico': 'Serviço', 'Servicos': 'Serviços', 'Saude': 'Saúde', 'Educacao': 'Educação', 'Previdencia': 'Previdência', 'Previdenciario': 'Previdenciário', 'Tribunal De Justica': 'Tribunal de Justiça',
           'Ministerio Publico': 'Ministério Público', 'Autonomo': 'Autônomo', 'Agua': 'Água', 'Publico': 'Público', 'Publica': 'Pública', 'Policia': 'Polícia', 'Superintendencia': 'Superintendência', 'Assistencia': 'Assistência', 'Administracao': 'Administração', 'Tecnico': 'Técnico', 'Goias': 'Goiás', 'Sao': 'São', 'Parana': 'Paraná', 'Ceara': 'Ceará'}
_ACENTOS = re.compile(r'\b(' + '|'.join(sorted(ACENTOS, key=len, reverse=True)) + r')\b')


def _lugar(t, cidade):
    """Devolve ao nome da cidade as maiúsculas e os acentos que a fonte perdeu."""
    s = simples(t)
    if len(cidade) < 4 or len(s) != len(t):
        return t
    for m in reversed(list(re.finditer(r'(?<=\b(?:de|do|da|em) )' + re.escape(simples(cidade)) + r'\b', s))):
        t = t[:m.start()] + cidade + t[m.end():]
    return t


PORTAIS = {'AZ INFORMATICA LTDA': 'AZ Informática', 'E & L PRODUCOES DE SOFTWARE LTDA': 'E&L', 'SMARAPD INFORMATICA LTDA': 'SMARapd', 'BBMNET': 'BBMNET', 'BLL': 'BLL', 'BNC': 'BNC', 'Governançabrasil Tecnologia e Gestão em Serviços': 'GovernançaBrasil', 'STARTGOV SOLUCOES EM TECNOLOGIA LTDA': 'StartGov'}


def portal(t):
    """Nome do sistema de disputa como as pessoas o conhecem, sem a razão social."""
    t = t.strip()
    if t.startswith('PROCERGS'):
        return 'PROCERGS'
    return PORTAIS.get(t) or nome(re.sub(r'\s+(LTDA|S\.?/?A|EIRELI|ME)\.?$', '', t.split(' / ')[0], flags=re.I))


def _linha(r):
    d = dict(r)
    d.update(objeto=calmo(d['objeto']), orgao=nome(d['orgao'] or ''), unidade=nome(d['unidade'] or ''), municipio=nome(d['municipio']), modalidade=d['modalidade'].replace(' - Eletrônico', ' eletrônico').replace(' - Presencial', ' presencial'))
    d['orgao'], d['objeto'] = _lugar(_ACENTOS.sub(lambda m: ACENTOS[m[0]], d['orgao']), d['municipio']), _lugar(d['objeto'], d['municipio'])
    d['titulo'] = titulo(d['objeto'])
    # No PNCP a unidade costuma ser 'Unidade única' ou 'Compras': quem compra é o órgão.
    d['quem'] = d['orgao'] if d['fonte'] else d['unidade'] or d['orgao']
    d['pncp'] = f"https://pncp.gov.br/app/editais/{d['cnpj']}/{d['ano']}/{d['sequencial']}"
    d['portal'] = portal(d.pop('fonte')) or 'Compras.gov.br'
    link = d.pop('link')
    d['compras'] = link if d['portal'] != 'Compras.gov.br' else f"https://cnetmobile.estaleiro.serpro.gov.br/comprasnet-web/public/compras/acompanhamento-compra?compra={d['id']}"
    return d


ORDENS = {'': 'Mais recentes', 'maior': 'Maior preço', 'menor': 'Menor preço', 'prazo': 'Prazo mais próximo'}


def lugares(lista):
    """As cidades que têm compra na lista, como 'Recife/PE'."""
    return sorted({f"{c['municipio']}/{c['uf']}" for c in lista}, key=simples)


def ajusta(lista, uf='', cidade='', ordem=''):
    """Filtra por lugar e põe em ordem. Sem preço informado, a compra vai para o fim nas duas ordens de preço."""
    onde, _, sigla = cidade.partition('/')
    onde, sigla = ' '.join(simples(onde).split()), sigla.strip().upper() or uf
    lista = [c for c in lista if (not sigla or c['uf'] == sigla) and (not onde or simples(c['municipio']).startswith(onde))]
    if onde and any(simples(c['municipio']) == onde for c in lista):  # 'Santos' não traz 'Santos Dumont'
        lista = [c for c in lista if simples(c['municipio']) == onde]
    preco = lambda c: c['valor'] or c['estimado']
    if ordem in ('maior', 'menor'):
        return sorted((c for c in lista if preco(c)), key=preco, reverse=ordem == 'maior') + [c for c in lista if not preco(c)]
    return sorted(lista, key=lambda c: c['encerramento'] or dt.datetime.max) if ordem == 'prazo' else lista


async def abertas(b, categoria=None, uf=None, limite=None, dispensa=False):
    q = BASE.format(campos='') + 'WHERE ' + ABERTAS + 'AND ($1::text IS NULL OR $1 = ANY (coalesce(t.categorias, c.pelo_texto))) AND ($2::text IS NULL OR c.uf = $2) AND (NOT $4 OR c.modalidade ILIKE \'dispensa%\') ORDER BY c.publicada DESC NULLS LAST, c.id LIMIT $3'
    return [_linha(r) for r in await b.fetch(q, categoria, uf, limite, dispensa)]


def _procura(palavras):
    """Acha o começo da palavra, sem ligar para acento nem maiúscula: 'licença' acha 'LICENCAS', e 'rede' não acha 'parede'."""
    return re.compile(r'(?<!\w)(' + '|'.join(re.escape(' '.join(simples(p).split())) for p in palavras) + ')') if palavras else None


async def do_perfil(b, cliente, p):
    if not p.get('categorias'):
        return []
    # Com palavras pedidas, a busca vale para o objeto e para a descrição dos itens.
    so, campos = _procura(p.get('so')), ", concat_ws(' ', c.objeto, (SELECT string_agg(i.descricao, ' ') FROM itens i WHERE i.compra = c.id), (SELECT string_agg(j ->> 'descricao', ' ') FROM jsonb_array_elements(c.itens) j)) AS texto"
    q = BASE.format(campos=', c.itens_em, c.pelo_texto' + (campos if so else '')) + 'LEFT JOIN marcas m ON m.compra = c.id AND m.cliente = $1 WHERE ' + ABERTAS + '''AND m.compra IS NULL
 AND coalesce(t.categorias, c.pelo_texto) && $2 AND (cardinality($3::text[]) = 0 OR c.uf = ANY ($3))
 AND ($4::bigint IS NULL OR coalesce(t.valor, c.estimado) IS NULL OR t.parcial OR coalesce(t.valor, c.estimado) >= $4) AND ($5::bigint IS NULL OR coalesce(t.valor, c.estimado) IS NULL OR coalesce(t.valor, c.estimado) <= $5) AND ($6 OR c.modalidade NOT ILIKE 'dispensa%') ORDER BY c.publicada DESC NULLS LAST, c.id'''
    fora = [simples(f) for f in p.get('fora') or []]
    linhas = [r for r in await b.fetch(q, cliente, p['categorias'], p.get('ufs') or [], p.get('minimo'), p.get('maximo'), p.get('dispensa', True)) if not any(f in simples(r['objeto']) for f in fora)]
    acha = lambda t: not so or so.search(' '.join(simples(t).split()))
    lista = []
    for r in linhas:
        if so and not acha(r['texto']):
            continue
        d = {k: v for k, v in _linha(r).items() if k not in ('texto', 'itens_em', 'pelo_texto')}
        # Se só os itens fazem a compra combinar, ela é novidade quando eles chegam.
        pelos_itens = not acha(r['objeto']) or not set(r['pelo_texto'] or []) & set(p['categorias'])
        d['surgiu'] = max(d['criado'], r['itens_em']) if r['itens_em'] and pelos_itens else d['criado']
        lista.append(d)
    return lista


async def marcadas(b, cliente, estado):
    q = BASE.format(campos=', m.nota') + 'JOIN marcas m ON m.compra = c.id AND m.cliente = $1 AND m.estado = $2 ORDER BY c.encerramento NULLS LAST'
    return [_linha(r) for r in await b.fetch(q, cliente, estado)]


async def uma(b, ident, cliente=None):
    r = await b.fetchrow(BASE.format(campos=', c.complemento, c.abertura, c.itens') + 'WHERE c.id = $1', ident)
    if not r:
        return None
    d = _linha(r)
    # Itens do PNCP não têm código: vêm todos, com os de TI na frente.
    d['itens_todos'] = sorted((dict(i) for i in d.pop('itens') or []), key=lambda i: (not i['ti'], i['numero']))
    itens = [dict(i) for i in await b.fetch('SELECT id, numero, categoria, servico, descricao, catalogo, quantidade, unidade, unitario, total, exclusivo FROM itens WHERE compra = $1 ORDER BY numero LIMIT 300', ident)]
    chave = lambda i: (i['catalogo'], (i['unidade'] or '').strip().upper())
    codigos = list({i['catalogo'] for i in itens if i['catalogo'] and not i['servico']})
    por = {}
    for p in await b.fetch(f'SELECT catalogo, unidade, unitario, data, compra FROM precos WHERE catalogo = ANY ($1) AND compra <> $2 AND data >= ({AGORA})::date - 180 ORDER BY data DESC', codigos, ident):
        por.setdefault(chave(p), []).append(p)
    for i in itens:
        v = por.get(chave(i)) if not i['servico'] else None
        i['vencedores'] = {'n': len(v), 'mediana': round(statistics.median(x['unitario'] for x in v)), 'menor': min(x['unitario'] for x in v), 'maior': max(x['unitario'] for x in v),
                           'ultimos': [{'unitario': x['unitario'], 'data': x['data'], 'compra': x['compra']} for x in v[:3]]} if v else None
    d['itens'] = itens
    for i in (*itens, *d['itens_todos']):
        i['nome'], i['texto'] = partes(i['descricao'])
        i['medida'] = unidade(i['unidade'], i['quantidade'])
    if cliente:
        m = await b.fetchrow('SELECT estado, nota FROM marcas WHERE cliente = $1 AND compra = $2', cliente, ident)
        d['marca'] = dict(m) if m else None
    return d


def simples(t):
    return ''.join(c for c in unicodedata.normalize('NFD', t) if not unicodedata.combining(c)).lower()


PALHA = re.compile(r'''^\W*(?:
 aviso\ de\ (contratacao\ direta|dispensa)\W+(dispensa\ (de\ licitacao|eletronica)\W+)?(n\W{0,3}\s*)?[\d./-]+\W* |
 [a-z]{2,5}-\d[\d/.-]+\s*(?=[^\W\d]) |
 \d+(\.\d+)*[.)\s-]+(?=[^\W\d]) | (o\ |a\ )?(presente|presentes)\ (licitacao|pregao|processo|certame|dispensa|contratacao|termo|edital|instrumento)(\ (eletronico|eletronica|de\ referencia))?\ (tem\ (por|como)|visa|e)\ (objeto|finalidade|objetivo)?\W*(a|o|e\ o|e\ a)?\ + | o\ objeto\ (da|do|desta|deste)\ (presente\ )?\w+(\ eletronic[oa])?\ e\ (a|o)?\ * | (constitui|constituem)\ (o\ )?objeto\ (.{0,40}?(licitacao|pregao|certame|dispensa)|d[aoe]\ (presente|edital|termo\ de\ referencia)),?\ (a|o)\ +
 | (a\ )?(escolha|selecao)\ da\ proposta\ mais\ vantajosa\ (para|visando)\ (a\ |o\ )? | (objeto|protocolo\ da\ solicitacao)\s*[:\-]\s* | protocolo\ da\ solicitacao\ para\ abertura\ de\ processo\ de\ dispensa\ com\ o\ objetivo\ de\  | (o\ )?(sistema\ de\ )?registro\ (formal\ )?de\ precos?\b[\s,:;–-]*(,?\ *(pelo\ prazo|por\ um\ periodo)\ de\ \d+\ (\(\w+\)\ )?meses,?\ *)?(\(srp\)\ *)?((para|visando|objetivando|com\ vistas)\ )?(a\ |as\ |à\ )?
 | (intencao\ de\ )(?=registro) | srp\b[\s–-]* | (pregao|dispensa)\ (eletronic[oa]|presencial)\ (para|visando)\ (a\ |o\ )? | (futuras?|eventua(l|is)|possive(l|is)|parcelad[ao]s?)(\ ?(,|e|/|ou|e/ou)\ ?(futuras?|eventua(l|is)|parcelad[ao]s?))*\ + | (solicitacao\ de\ |processo\ (licitatorio\ )?(para|de)\ )(a\ )?(?=contrat|aquis)
 | contratac(ao|oes)\ (futura\ |eventual\ |direta\ |emergencial\ )*(por\ dispensa\ de\ licitacao\ )?de\ (uma\ )?(empresas?|pessoas?\ juridicas?|firma|fornecedor|prestador)(\(s\))?(\ ou\ (empresa|consorcio)\w*)?(\ (do|no)\ ramo(\ de\ \w+)?)?(\ (especializad[ao]s?|habilitad[ao]s?|legalmente\ habilitad[ao]s?|qualificad[ao]s?)(\(s\))?)?(\ (na|no|em|para|visando)\ (a\ |o\ )?|\ de\ )
 | contratac(ao|oes)\ de\ (?=servic|solu|sistem|softw|licen|plataf|forneci|link|locac|suport) | (futura\ )?(prestacao|execucao)\ (continuada\ |futura\ )?(de|dos|do)\ (?=servic) | servicos?\ (continuad[oa]s?\ |tecnicos?\ |especializad[oa]s?\ |comuns?\ )*(de|para|em)\ (?!ti\b|tic\b|tecnolog|inform|internet|telef)
 | (o\ |a\ )?(futuro\ )?fornecimento\ (parcelado\ |continuo\ |continuado\ )?(de|do|dos|das)\ | aquisic(ao|oes)\ (futura\ |eventual\ |parcelada\ |fracionada\ )*(de|do|dos|da|das)\ (\d+\ (\([^)]{2,40}\)\ )?)?(?=[^\W\d]{4})
)''', re.X)


@functools.lru_cache(8192)
def titulo(objeto):
    """O objeto sem a abertura burocrática, para o que se compra aparecer primeiro. O texto inteiro continua na página."""
    t = calmo(objeto).strip()
    s = simples(t)
    if len(s) != len(t):
        return t
    i = 0
    for _ in range(8):
        m = PALHA.match(s[i:])
        if not m or not m.end() or len(s) - i - m.end() < 12:
            break
        i += m.end()
    r = t[i:].strip(' .,;:-–"“')
    return r[:1].upper() + r[1:] if len(r) >= 12 else t


CLASSES = {c: k for k, v in CATEGORIAS.items() for c in v[1]}
UNIDADES = {'gb': 'GB', 'tb': 'TB', 'mb': 'MB', 'mb/s': 'MB/s', 'gb/s': 'GB/s', 'mhz': 'MHz', 'ghz': 'GHz', 'va': 'VA', 'kva': 'kVA', 'dpi': 'dpi', 'pol': 'pol.', 'ips': 'IPS', 'lcd': 'LCD', 'ddr': 'DDR', 'sata': 'SATA', 'epson': 'Epson', 'brother': 'Brother', 'hp': 'HP',
            'samsung': 'Samsung', 'lexmark': 'Lexmark', 'canon': 'Canon', 'xerox': 'Xerox', 'ricoh': 'Ricoh', 'kyocera': 'Kyocera', 'bluetooth': 'Bluetooth', 'wifi': 'Wi-Fi', 'wi-fi': 'Wi-Fi', 'nvme': 'NVMe', 'ethernet': 'Ethernet', 'intel': 'Intel', 'hd': 'HD', 'ssd': 'SSD', 'ram': 'RAM', 'hdd': 'HDD', 'mm': 'mm', 'cm': 'cm', 'awg': 'AWG', 'mah': 'mAh', 'vga': 'VGA', 'petg': 'PETG', 'pla': 'PLA', 'abs': 'ABS', 'sdxc': 'SDXC', 'seagate': 'Seagate', 'windows': 'Windows', 'linux': 'Linux', 'mac': 'Mac',
            'minimo': 'mínimo', 'multimidia': 'multimídia', 'femea': 'fêmea'}
# No título, só o que distingue um produto do outro. O resto fica na descrição.
CALADOS = ('aliment', 'tensao', 'garantia', 'aplica', 'interativ', 'caracteristicas', 'sistema operacional', 'nucleos', 'bateria', 'componentes adicionais', 'velocidade', 'padrao', 'resolucao', 'ajuste', 'material', 'formato', 'uso', 'capacidade maxima', 'comprimento', 'largura', 'espessura', 'altura', 'dimens')
# O catálogo usa nomes que ninguém procura. (começo do nome oficial, trecho que a descrição precisa ter, nome comum)
COMUNS = [('unidade disco', 'ssd', 'SSD'), ('disco magnetico', 'ssd', 'SSD'), ('disco magnetico', 'extern', 'HD externo'), ('disco magnetico', '', 'HD'), ('disco rigido removivel', '', 'HD externo'), ('memoria portatil', 'pen drive', 'Pen drive'), ('memoria portatil', 'hard disk', 'HD externo'),
          ('memoria flash', 'pen drive', 'Pen drive'), ('memoria em cartao', '', 'Cartão de memória'), ('teclado microcomputador', '', 'Teclado'), ('mouse computador', '', 'Mouse'), ('monitor computador', '', 'Monitor'), ('microcomputador', '', 'Computador'), ('cabo rede computador', '', 'Cabo de rede'),
          ('conjunto manutencao', 'filamento', 'Filamento para impressora 3D'), ('conjunto manutencao', '', 'Kit de manutenção de impressora'), ('conjunto atualizacao', 'mouse', 'Kit teclado e mouse'), ('cartucho toner impressora', '', 'Toner'), ('cartucho tinta impressora', '', 'Cartucho de tinta'), ('cartucho de tinta', '', 'Cartucho de tinta'),
          ('tinta impressora', '', 'Tinta para impressora'), ('aparelho telefonico celular', '', 'Celular'), ('aparelho telefonico', '', 'Telefone'), ('camera web', '', 'Webcam'), ('organizador cabos', '', 'Organizador de cabos'), ('caixa som', '', 'Caixa de som'), ('memoria ram', '', 'Memória RAM')]
CURTOS = {'memoria ram': 'RAM', 'armazenamento ssd': 'SSD', 'tamanho tela': 'tela', 'tela': 'tela', 'referencia cartucho': 'ref.', 'referencia impressora': 'para'}


def _limpo(t):
    t = calmo(' '.join(t.replace(' ,', ',').split()).strip(' ,;'))
    return re.sub(r'[^\W\d_][\w/-]*', lambda m: UNIDADES.get(m[0].lower(), m[0]), t)


def _miudo(t):
    return t if t[:2].isupper() or t.split(' ')[0] in UNIDADES.values() else t[:1].lower() + t[1:]


@functools.lru_cache(4096)
def ler_catalogo(descricao):
    """'MOUSE COMPUTADOR, TAMANHO: PADRÃO , SENSOR: LASER' vira nome, título e atributos."""
    nome_, *resto = re.split(r'\s*,\s+(?=[^:,]{2,60}:)', descricao.strip())
    atributos = [(_limpo(k), _limpo(v)) for k, _, v in (x.partition(':') for x in resto) if v.strip(' ,;')]
    oficial, partes, tudo = simples(nome_), [], simples(descricao)
    nome_ = _limpo(nome_)
    comum = next((n + (' ' + _limpo(nome_)[len(o):].strip() if o.startswith('cartucho t') else '') for o, t, n in COMUNS if oficial.startswith(o) and t in tudo), nome_).strip()
    colorido = oficial.startswith(('cartucho', 'tinta'))
    for k, v in atributos:
        s = simples(k)
        if len(partes) < 4 and not s.startswith(CALADOS) and (colorido or s != 'cor') and not simples(v).startswith(('sem ', 'nao ')) and len(v) <= 40:
            curto = next((c for p, c in CURTOS.items() if s.startswith(p)), '')
            nova = re.sub(r'\b(TB|GB|pol)\.(?=$|,)', lambda m: m[0] if m[1] == 'pol' else m[1], f'{curto} {_miudo(v)}'.strip())
            repete = all(w in simples(comum + ' ' + ' '.join(partes)) for w in simples(nova).replace('disco', '').split())
            if not repete and len(', '.join([comum, *partes, nova])) <= 78:
                partes.append(nova)
    return comum, ', '.join([comum, *partes]), [('Nome no catálogo', nome_), *atributos]


CHAVES = 'Aplicação|Tipo|Material|Características|Capacidade|Tamanho|Velocidade|Interatividade|Quantidade|Tensão|Cor|Padrão|Modelo|Processador|Tela|Interface|Conexão|Frequência|Potência|Formato|Alimentação|Comprimento|Componentes|Resolução|Referência|Armazenamento|Uso|Voltagem|Diâmetro|Largura|Altura|Núcleos'


def unidade(u, n):
    """'UND' e 'Unidade' viram 'unidades'. O que não é conhecido fica como veio, em minúsculas."""
    u = ' '.join((u or '').split())
    s = simples(u).strip(' .')
    if s in ('', 'un', 'und', 'unid', 'unidade', 'unidades', 'uni'):
        return 'unidade' if n == 1 else 'unidades'
    if s in ('mes', 'meses', 'mensal', 'mes / meses'):
        return 'mês' if n == 1 else 'meses'
    if s in ('servico', 'servicos', 'sv', 'serv', 'svc'):
        return 'serviço' if n == 1 else 'serviços'
    return u if u[:2] in ('GB', 'TB', 'MB') else u.lower()


def descolado(t):
    """Alguns sistemas mandam o nome, o começo do texto e o texto inteiro, tudo grudado. Fica uma vez só, com o nome separado."""
    t = ' '.join(t.replace('â?¢', '•').replace('Âª', 'ª').replace('Âº', 'º').replace('Â°', '°').split())
    if m := re.match(r'(.{8,100}?)\s+\1(?:\s+(.*))?$', t):  # 'Acesso à internet Acesso à internet Contratação de...'
        return m[1], m[2] or ''
    k = t.find(t[:40], 40) if len(t) > 80 else -1
    if k > 0 and t[k:].startswith(t[:k].rstrip(' .;,-…')):
        t = t[k:]
    primeira = re.escape(t.split(' ')[0])
    m = re.match(r'(.{8,160}?[a-zà-ú0-9)])(?=[A-ZÀ-Ú]{5,}\b)' + (rf'|(.{{8,160}}?[a-zà-ú)])(?={primeira}\b)' if len(primeira) > 4 else ''), t)
    return (t[:m.end()], t[m.end():]) if m and ' ' in t[:m.end()] and t[m.end() - 1:m.end()].strip() else ('', t)


@functools.lru_cache(8192)
def partes(descricao):
    """Nome curto do item e o texto que explica. Os dois juntos têm tudo o que a fonte mandou."""
    nome_, t = descolado(descricao)
    linhas = lambda x: re.sub(r'\s*[•●▪]\s*(\w?)', lambda m: '\n' + m[1].upper(), calmo(x)).strip()
    if nome_:
        return calmo(nome_), linhas(t)
    if re.match(r'[^,:]{4,80}\s*,\s+[^:,]{2,60}:', t):
        _, titulo_, atributos = ler_catalogo(t)
        return titulo_, '\n'.join(f'{k}: {v}' for k, v in atributos)
    # 'Equipamento wireless Aplicação: controle de rede, Tipo: access point' também é ficha, sem a vírgula depois do nome.
    m = re.match(r'([^:,.;]{4,80}?)\s+((?:' + CHAVES + r')\b[^:,.;]{0,30}:.*)', t, re.I)
    if m and re.search(r',\s+[^:,]{2,60}:', m[2]):
        return calmo(m[1]), '\n'.join(y[:1].upper() + y[1:] for x in re.split(r'\s*,\s+(?=[^:,]{2,60}:)', m[2]) for y in [calmo(x).strip(' ,')])
    if len(t) <= 110:
        return calmo(t), ''
    m = re.match(r'.{10,110}?(?=\s*[:;•]\s|\.\s|\s[-–]\s)', t)
    if m:
        return calmo(m[0]), linhas(re.sub(r'^[\s:;.–-]+', '', t[m.end():]))
    return calmo(t[:90].rsplit(' ', 1)[0]) + '…', linhas(t)


FIRME = 'n >= 4 AND compras >= 3 AND q[3] <= 3 * q[1]'  # abaixo disso o preço não serve de referência
GRUPOS = f'''WITH g AS (SELECT catalogo, upper(trim(unidade)) AS unidade, count(*)::int AS n, count(DISTINCT compra)::int AS compras, percentile_cont(ARRAY[.25, .5, .75]) WITHIN GROUP (ORDER BY unitario) AS q FROM precos WHERE data >= ({AGORA})::date - 180 {{filtro}} GROUP BY 1, 2)
 SELECT DISTINCT ON (g.catalogo) g.*, k.descricao, k.classe, {FIRME} AS firme FROM g JOIN catalogo k ON k.codigo = g.catalogo {{onde}} ORDER BY g.catalogo, {{ordem}} n DESC'''


def _produto(r):
    nome_, titulo, atributos = ler_catalogo(r['descricao'])
    slug = re.sub(r'[^a-z0-9]+', '-', simples(nome_)).strip('-')[:60].strip('-')
    return {'codigo': r['catalogo'], 'categoria': CLASSES.get(r['classe']), 'nome': nome_, 'titulo': titulo, 'atributos': atributos, 'unidade': r['unidade'], 'n': r['n'], 'compras': r['compras'], 'baixo': round(r['q'][0]), 'mediana': round(r['q'][1]), 'alto': round(r['q'][2]),
            'firme': r['firme'], 'busca': simples(f"{r['descricao']} {titulo} {r['catalogo']}"), 'caminho': f"/precos/{r['catalogo']}-{slug}"}


_produtos = (0, [])


async def produtos(b):
    """Produtos com amostra que sirva de referência, os mais comprados primeiro. A lista vale por 5 minutos."""
    global _produtos
    if _produtos[0] < time.monotonic():
        _produtos = time.monotonic() + 300, await _ler_produtos(b)
    return _produtos[1]


async def _ler_produtos(b):
    return sorted((p for p in map(_produto, await b.fetch(GRUPOS.format(filtro='', onde='WHERE ' + FIRME, ordem=''))) if p['categoria'] and not FORA.search(p['busca'])), key=lambda p: -p['n'])


MODALIDADES = {'03': 'Concorrência', '05': 'Pregão', '06': 'Dispensa', '07': 'Inexigibilidade'}


async def produto(b, codigo):
    r = await b.fetchrow(GRUPOS.format(filtro='AND catalogo = $1', onde='', ordem=f'({FIRME}) DESC,'), codigo)
    if not r or r['classe'] not in CLASSES:
        return None
    p = _produto(r)
    # O número da compra no Compras.gov.br reúne a unidade (6), a modalidade (2), o número (5) e o ano (4).
    p['vendas'] = [{'data': v['data'], 'quantidade': v['quantidade'], 'unitario': v['unitario'], 'nome': f"{MODALIDADES.get(v['compra'][6:8], 'Compra')} {int(v['compra'][8:13])}/{v['compra'][13:17]}, UASG {v['compra'][:6]}",
                    'quem': f"{nome(v['unidade'] or v['orgao'])}, {nome(v['municipio'])}/{v['uf']}" if v['uf'] else '', 'endereco': f"https://cnetmobile.estaleiro.serpro.gov.br/comprasnet-web/public/compras/acompanhamento-compra?compra={v['compra']}"}
                   for v in await b.fetch(f'SELECT p.data, p.quantidade, p.unitario, p.compra, c.unidade, c.orgao, c.municipio, c.uf FROM precos p LEFT JOIN compras c ON c.id = p.compra WHERE p.catalogo = $1 AND upper(trim(p.unidade)) IS NOT DISTINCT FROM $2 AND p.data >= ({AGORA})::date - 180 ORDER BY p.data DESC, p.item LIMIT 15', codigo, r['unidade'])]
    return p


async def abertas_com(b, codigo):
    return [_linha(r) for r in await b.fetch(BASE.format(campos='') + 'WHERE ' + ABERTAS + 'AND EXISTS (SELECT 1 FROM itens i WHERE i.compra = c.id AND i.catalogo = $1 AND NOT i.servico) ORDER BY c.encerramento LIMIT 5', codigo)]


async def exemplo_preco(b):
    """Um item aberto com preço vencedor de verdade, para mostrar na página inicial."""
    return await b.fetchrow(f"""SELECT i.compra, i.descricao, p.n, p.mediana::bigint AS mediana, p.menor, p.maior FROM itens i JOIN compras c ON c.id = i.compra
 JOIN (SELECT catalogo, upper(trim(unidade)) AS unidade, count(*)::int AS n, percentile_cont(.5) WITHIN GROUP (ORDER BY unitario) AS mediana, min(unitario) AS menor, max(unitario) AS maior FROM precos WHERE data >= ({AGORA})::date - 180 GROUP BY catalogo, upper(trim(unidade))) p ON p.catalogo = i.catalogo AND p.unidade = upper(trim(i.unidade))
 WHERE NOT i.servico AND i.categoria IN ('computadores', 'redes', 'armazenamento') AND p.n >= 4 AND p.maior < p.menor * 4 AND {ABERTAS} ORDER BY c.publicada DESC NULLS LAST, i.numero LIMIT 1""")


def calendario(salvas):
    limpo = lambda t: ' '.join(t.split()).replace('\\', '\\\\').replace(';', '\\;').replace(',', '\\,')

    def dobrar(l):
        # O padrão limita a linha a 75 bytes; a continuação começa com espaço.
        partes, atual = [], ''
        for c in l:
            if len((atual + c).encode()) > 73:
                partes.append(atual)
                atual = ' '
            atual += c
        return '\r\n'.join([*partes, atual])
    agora, linhas = dt.datetime.now(dt.UTC), ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Vinco//Edital de TI//PT', 'X-WR-CALNAME:Prazos de licitações']
    for s in salvas:
        if s['encerramento']:
            fim = (s['encerramento'] + dt.timedelta(hours=3)).strftime('%Y%m%dT%H%M%SZ')
            linhas += ['BEGIN:VEVENT', f"UID:{s['id']}@edital.vinco.dev.br", f'DTSTAMP:{agora:%Y%m%dT%H%M%SZ}', f'DTSTART:{fim}', f'DTEND:{fim}', dobrar('SUMMARY:' + limpo(f"Fim das propostas: {s['titulo'][:90]}")),
                       dobrar('DESCRIPTION:' + limpo(f"{s['objeto'][:400]} {s['nota']}")), dobrar('URL:' + s['pncp']), 'BEGIN:VALARM', 'ACTION:DISPLAY', 'DESCRIPTION:Fim das propostas amanhã', 'TRIGGER:-P1D', 'END:VALARM', 'END:VEVENT']
    return '\r\n'.join([*linhas, 'END:VCALENDAR', '']).encode()

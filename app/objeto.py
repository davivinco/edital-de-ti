"""Reconhece TI pelo texto do objeto. Serve para o que a fonte ainda não classificou, ou classificou fora dos códigos de TI.
As regras foram medidas contra compras já classificadas: ver edital/testes/objeto.py."""
import re
import unicodedata

REGRAS = {
    'computadores': r'notebook|laptop|\bdesktops?\b|microcomputador|\bcomputador(es)?\b|workstation|\btablets?\b|chromebook|macbook|thin client|servidor(es)? (fisicos?|de (rede|dados|alt|arquiv|virtualiz|alto)|tipo rack|em rack|dell)',
    'impressao': r'\btoners?\b|cartuchos? (de |para )?(tinta|toner|impress)|suprimentos? (de|para) impress|\bimpressoras?\b(?! (de transf|termic|zebra))|filamentos? .{0,20}3d|outsourcing de impress'
                 r'|\bmultifunciona(l|is)\b.{0,30}(laser|impress|mono|jato)|(servicos?|solucao) de (impressao|copia)',
    'redes': r'\bswitch(es)?\b|\broteador|access point|\bfirewalls?\b|\bwi-?fi\b|\bwlan\b|cabeamento (\w+ )?estruturado|transceiver|\bsd-?wan\b|\bpatch (cord|panel)|(equipamentos?|ativos) de rede\b|rede (logica|sem fio)|cabos? de rede|\butp\b',
    'armazenamento': r'\bstorages?\b|\bssd\b|\bhd externo|disco rigido|\bpen ?drives?\b|bibliotecas? de fitas|fitas? lto|armazenamento de dados|solucao de backup',
    'pecas-e-perifericos': r'perifericos|(pecas|componentes|suprimentos|materia(l|is)|equipamentos?|acessorios|itens|insumos|bens)( e \w+| permanentes?| diversos| de consumo)* (de|para) (informatica|microinformatica|hardware|tic\b|ti\b|tecnologia da informacao)'
                           r'|\bteclados?\b(?! musica)|\bmouses?\b(?! anti)|\bwebcams?\b|monitores? (de video|para (comput|os postos)|dock|led|\d)|\bscanners?\b(?! (de corpo|corporal|bag))|placas? de video|memorias? ram|videoconferencia',
    'telefonia-e-radio': r'telefonia|servicos? telefonic|\bstfc\b|servicos? movel pessoal|\bsmp\b|\bpabx\b|\bvoip\b|radio ?comunica|\bradios? (hts?\b|digita|transcep|portat|comunic)|central (privada|telefonica)|\bsmartphones?\b|aparelhos? celular',
    'software-e-licencas': r'licen[cs]as? (\w+ ){0,5}(softwares?|sistemas?|plataforma|microsoft|adobe|autodesk|windows|office|autocad|antivirus)|\bsoftwares?\b|antivirus|\bmicrosoft\b|\badobe\b|autocad|autodesk|\bcanva\b|vmware|red hat|\boracle\b|\bmysql\b|teamviewer'
                           r'|google workspace|certificados? digita|desenvolvimento de sistema|sistemas? (\w+ ){0,3}(informatizad|integrad|web|computaciona)\w*|low-?code|assinatura (\w+ ){0,4}(ferramenta|plataforma|software)',
    'nuvem-e-saas': r'\bsaas\b|\biaas\b|(em|de) nuvem\b|hospedagem de (site|sistema|sitio)|site.hospedagem|\bdata ?center\b|plataforma (digital|web|online|tecnologica)|e-?mail (corporativo|institucional|marketing)|solucao (tecnologica|informatizada)|\bsubscric(ao|oes)\b',
    'links-de-internet': r'(link|acesso|servicos?|conexao|conectividade|provedor)( \w+){0,3} (a |de |a rede mundial |dedicado (a |de )?)?internet|comunicacao multimidia|\bscm\b|internet (banda larga|dedicad|satelit|movel|via|fibra)|link dedicado|starlink',
    'suporte-e-infraestrutura': r'suporte tecnico.{0,60}(informatica|\btic?\b|software|usuarios|sistema)|service desk|help ?desk|atendimento a usuarios|servicos? (\w+ ){0,5}(de|em|na area de) (tecnologia da informacao|\btic?\b|informatica)|fabrica de software|outsourcing de ti\b'
                                r'|manutencao (\w+ ){0,6}(computador|informatica|impressora)|solucao (\w+ )?de (tic\b|tecnologia da informacao)|seguranca (cibernetica|da informacao)|ciberseguranca|\bpentest\b',
}
FORA = re.compile(r'\btaxis?\b|agenciamento (\w+ ){0,4}transporte|raio.?x|instrumentos? musica|sistemas? (\w+ )?de ensino|materia(l|is) didatico|inspecao corporal|microchip|macrodrenagem|mobiliario urbano|telemedicina|refrigeracao|atualizacao cadastral|odontolog|medicament|ultrassom|radiolog|mamograf|laborator|anticorpo|pulseira|etiqueta|\bzebra\b|ar.condicionado|climatiza|fotovoltaic|vigilancia|(locacao|cessao|uso) (\w+ ){0,5}imove|passagens aereas|grupos? gerador|televisor|smart ?tv|\bfrotas?\b|abastecimento|veiculos|manutencao predial|engenharia de manutencao|\bpapel\b|\blivros?\b|cartilha|servicos graficos|impressao de provas|emoldura|mochila|ortese|cateter|fechadura|combustive(l|is)|topografi|geodesic|battery|detector de|\bdrones?\b|aeronave'
                  r'|hospitalar(es)?\b(?!.{0,40}(software|sistema))|exames?\b(?!.{0,60}(software|sistema|aplicativo))'
                  r'|^.{0,70}(\bcursos?\b|capacitac|treinamento|inscric|palestra|congresso|obras?\b|construcao|reforma\b)')
REGRAS = {k: re.compile(v) for k, v in REGRAS.items()}
INICIO = 260  # o que se compra vem no começo; adiante aparecem acessórios e exigências


def categorias(objeto):
    s = ''.join(c for c in unicodedata.normalize('NFD', ' '.join(objeto.split())) if not unicodedata.combining(c)).lower()[:INICIO]
    return [] if FORA.search(s) else [k for k, r in REGRAS.items() if r.search(s)]

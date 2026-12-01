"""Comandos de leitura que o programa pode mandar a cada família de OLT.

Nada fora desta lista chega à OLT: toda linha passa por conferir_linha antes
de ser enviada.
"""

import re

# Cada passo é (tipo, texto):
#   comando  linha de consulta executada como está
#   ajuda    prefixo de consulta seguido de " ?" (lista as opções da OLT)
#   pasta    entra num diretório da CLI ("cd <pasta>"; ".." volta)
FAMILIAS = {
    'zte-c600': {
        'descricao': 'ZTE C600 / C610 / C650',
        'privilegiado': 'enable',
        'consulta': 'show|dir',
        'passos': [
            ('ajuda', 'show'),
            ('ajuda', 'show pon'),
            ('ajuda', 'show pon onu'),
            ('ajuda', 'show gpon'),
            ('ajuda', 'show onu'),
            ('comando', 'show pon onu uncfg'),
            ('comando', 'show onu-type gpon'),
        ],
    },
    'zte-c300': {
        'descricao': 'ZTE C300 / C320',
        'privilegiado': 'enable',
        'consulta': 'show|dir',
        'passos': [
            ('ajuda', 'show'),
            ('ajuda', 'show gpon'),
            ('ajuda', 'show gpon onu'),
            ('ajuda', 'show gpon profile'),
            ('ajuda', 'show onu'),
            ('comando', 'show gpon onu uncfg'),
            ('comando', 'show onu-type gpon'),
            ('comando', 'show gpon profile tcont'),
        ],
    },
    'huawei-ma5800': {
        'descricao': 'Huawei MA5800 / MA5600T',
        'privilegiado': 'enable',
        'consulta': 'display',
        'passos': [
            ('ajuda', 'display'),
            ('ajuda', 'display ont'),
            ('ajuda', 'display service-port'),
            ('comando', 'display ont autofind all'),
            ('comando', 'display ont-lineprofile gpon all'),
            ('comando', 'display ont-srvprofile gpon all'),
        ],
    },
    'fiberhome-an5516': {
        'descricao': 'Fiberhome AN5516 / AN5116',
        'privilegiado': 'enable',
        'consulta': 'show',
        'pastas': True,
        'passos': [
            ('comando', 'show version'),
            ('ajuda', 'show'),
            ('pasta', 'gpononu'),
            ('ajuda', 'show'),
            ('pasta', '..'),
        ],
    },
}

# Segunda barreira: mesmo que alguém acrescente um passo errado à lista,
# linha com verbo de alteração não sai. Palavra ligada por hífen faz parte do
# nome de uma consulta (running-config, onu-authinfo) e não é verbo. "config"
# fica de fora: a linha já precisa começar com show ou display, e nessas a
# palavra é argumento de consulta (show onu running config).
VERBO_DE_ALTERACAO = re.compile(
    r'(?<![\w-])(no|undo|delete|del|remove|reboot|reset|reload|restart|write|save|erase|format|clear|'
    r'set|add|modify|commit|shutdown|apply|upgrade|update|load|copy|'
    r'rename|deactivate|activate|disable|enable|auth|whitelist|white|bind|unbind)(?![\w-])',
    re.IGNORECASE,
)


class ComandoRecusado(Exception):
    pass


def linha_do_passo(tipo, texto):
    if tipo == 'comando':
        return texto
    if tipo == 'ajuda':
        return f'{texto} ?'
    if tipo == 'pasta':
        return f'cd {texto}'
    raise ValueError(f'tipo de passo desconhecido: {tipo}')


def linhas_permitidas(familia):
    dados = FAMILIAS[familia]
    permitidas = {linha_do_passo(tipo, texto) for tipo, texto in dados['passos']}
    if dados.get('privilegiado'):
        permitidas.add(dados['privilegiado'])
    return permitidas


def conferir_linha(linha, familia):
    if familia not in FAMILIAS:
        raise ComandoRecusado(f'família desconhecida: {familia}')
    if linha not in linhas_permitidas(familia):
        raise ComandoRecusado(f'fora da lista de leitura: {linha!r}')
    if linha == FAMILIAS[familia].get('privilegiado'):
        return
    if re.fullmatch(r'cd (\.\.|[\w-]+)', linha):
        return
    if not re.match(r'(show|display)\b', linha) or VERBO_DE_ALTERACAO.search(linha):
        raise ComandoRecusado(f'não é consulta: {linha!r}')


# Linhas que só mudam o contexto da CLI (modo de configuração, PON, ONU), sem
# alterar nada; servem para chegar à ajuda de comandos que só existem lá.
NAVEGACAO = {
    'zte-c600': [r'configure terminal', r'exit', r'interface gpon_olt-\d{1,2}/\d{1,2}/\d{1,2}',
                 r'interface gpon_onu-\d{1,2}/\d{1,2}/\d{1,2}:\d{1,3}', r'pon-onu-mng gpon_onu-\d{1,2}/\d{1,2}/\d{1,2}:\d{1,3}',
                 r'interface vport-\d{1,2}/\d{1,2}/\d{1,2}\.\d{1,3}:\d{1,2}'],
    'zte-c300': [r'configure terminal', r'exit', r'interface gpon-olt_\d{1,2}/\d{1,2}/\d{1,2}',
                 r'interface gpon-onu_\d{1,2}/\d{1,2}/\d{1,2}:\d{1,3}', r'pon-onu-mng gpon-onu_\d{1,2}/\d{1,2}/\d{1,2}:\d{1,3}'],
    'huawei-ma5800': [r'config', r'quit', r'interface gpon \d{1,2}/\d{1,2}'],
    'fiberhome-an5516': [],
}


def conferir_navegacao(linha, familia):
    if not any(re.fullmatch(padrao, linha) for padrao in NAVEGACAO.get(familia, [])):
        raise ComandoRecusado(f'não é linha de navegação permitida: {linha!r}')


def conferir_ajuda_sem_enter(prefixo):
    """O prefixo vai seguido de " ?" e nunca de Enter; só precisa ser uma linha simples."""
    if not re.fullmatch(r'[\x21-\x7e][\x20-\x7e]{0,199}', prefixo) or any(c in prefixo for c in ';?|'):
        raise ComandoRecusado(f'prefixo não permitido para ajuda: {prefixo!r}')


def conferir_consulta(linha, familia):
    """Consulta avulsa: qualquer linha de consulta da família, sem verbo de alteração."""
    if familia not in FAMILIAS:
        raise ComandoRecusado(f'família desconhecida: {familia}')
    dados = FAMILIAS[familia]
    if dados.get('pastas') and re.fullmatch(r'cd (\.\.|[\w-]+)', linha):
        return
    if not re.fullmatch(r'[\x20-\x7e]{1,200}', linha) or ';' in linha:
        raise ComandoRecusado(f'linha com caractere não permitido: {linha!r}')
    if not re.match(rf'({dados["consulta"]})\b', linha) or VERBO_DE_ALTERACAO.search(linha):
        raise ComandoRecusado(f'não é consulta: {linha!r}')

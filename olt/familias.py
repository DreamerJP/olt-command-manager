"""O que cada família de OLT aceita: consultas e navegação entre contextos.

Toda linha de leitura passa por conferir_consulta antes de ser enviada; as de
alteração passam pela trava de alteracoes.py.
"""

import re

FAMILIAS = {
    'zte-c600': {'descricao': 'ZTE C600 / C610 / C650', 'privilegiado': 'enable', 'consulta': 'show|dir'},
    'zte-c300': {'descricao': 'ZTE C300 / C320', 'privilegiado': 'enable', 'consulta': 'show|dir'},
    'huawei-ma5800': {'descricao': 'Huawei MA5800 / MA5600T', 'privilegiado': 'enable', 'consulta': 'display'},
    'fiberhome-an5516': {'descricao': 'Fiberhome AN5516 / AN5116', 'privilegiado': 'enable', 'consulta': 'show'},
}

# Segunda barreira: linha de consulta com verbo de alteração não sai. Palavra
# ligada por hífen faz parte do nome de uma consulta (running-config,
# onu-authinfo) e não é verbo. "config" fica de fora: a linha já precisa
# começar com show ou display, e nessas a palavra é argumento de consulta.
VERBO_DE_ALTERACAO = re.compile(
    r'(?<![\w-])(no|undo|delete|del|remove|reboot|reset|reload|restart|write|save|erase|format|clear|'
    r'set|add|modify|commit|shutdown|apply|upgrade|update|load|copy|'
    r'rename|deactivate|activate|disable|enable|auth|whitelist|white|bind|unbind)(?![\w-])',
    re.IGNORECASE,
)

# Linhas que só mudam o contexto da CLI (modo de configuração, PON, ONU), sem alterar nada.
NAVEGACAO = {
    'zte-c600': [r'configure terminal', r'exit', r'interface gpon_olt-\d{1,2}/\d{1,2}/\d{1,2}',
                 r'interface gpon_onu-\d{1,2}/\d{1,2}/\d{1,2}:\d{1,3}', r'pon-onu-mng gpon_onu-\d{1,2}/\d{1,2}/\d{1,2}:\d{1,3}',
                 r'interface vport-\d{1,2}/\d{1,2}/\d{1,2}\.\d{1,3}:\d{1,2}'],
    'zte-c300': [r'configure terminal', r'exit', r'interface gpon-olt_\d{1,2}/\d{1,2}/\d{1,2}',
                 r'interface gpon-onu_\d{1,2}/\d{1,2}/\d{1,2}:\d{1,3}', r'pon-onu-mng gpon-onu_\d{1,2}/\d{1,2}/\d{1,2}:\d{1,3}'],
    'huawei-ma5800': [r'config', r'quit', r'interface gpon \d{1,2}/\d{1,2}'],
    'fiberhome-an5516': [],
}


class ComandoRecusado(Exception):
    pass


def conferir_navegacao(linha, familia):
    if not any(re.fullmatch(padrao, linha) for padrao in NAVEGACAO.get(familia, [])):
        raise ComandoRecusado(f'não é linha de navegação permitida: {linha!r}')


def conferir_consulta(linha, familia):
    """Qualquer linha de consulta da família, sem verbo de alteração."""
    if familia not in FAMILIAS:
        raise ComandoRecusado(f'família desconhecida: {familia}')
    dados = FAMILIAS[familia]
    if not re.fullmatch(r'[\x20-\x7e]{1,200}', linha) or ';' in linha or '?' in linha:
        raise ComandoRecusado(f'linha com caractere não permitido: {linha!r}')
    if not re.match(rf'({dados["consulta"]})\b', linha) or VERBO_DE_ALTERACAO.search(linha):
        raise ComandoRecusado(f'não é consulta: {linha!r}')

"""Sessão interativa por SSH com uma OLT; toda linha enviada passa por uma trava."""

import re
import time

import paramiko

from .alteracoes import conferir_alteracao
from .familias import FAMILIAS, ComandoRecusado, conferir_consulta, conferir_navegacao

ANSI = re.compile(r'\x1b\[[0-9;?]*[A-Za-z]|\x1b[()][A-Za-z0-9]|\x1b[=>]')
PAGINADOR = re.compile(
    r"-+\s*More\b[^\n-]*-+|--Press any key[^\n]*?--|<--- More --->",
    re.IGNORECASE,
)
PERGUNTA_ENTER_HUAWEI = re.compile(r'\{\s*<cr>[^{}]*\}:')
ESCOLHA = re.compile(r'\(y/n\)|\[y/n\]|\(yes/no\)|\[yes/no\]', re.IGNORECASE)
CONFIRMACAO = re.compile(ESCOLHA.pattern + r'|are you sure', re.IGNORECASE)
PEDE_USUARIO = re.compile(r'(login|username|user name)\s*:\s*$', re.IGNORECASE)
PEDE_SENHA = re.compile(r'password\s*:\s*$', re.IGNORECASE)
PROMPT = re.compile(r'(?:^|\n)[^\n]{1,80}[#>]\s?$')
ERRO_DA_OLT = re.compile(r'%|\berror\b|unknown command|unrecognized|invalid input|failure', re.IGNORECASE)

SILENCIO_PARA_PROMPT = 0.6
SILENCIO_NO_LOGIN = 1.5


class ErroDeSessao(Exception):
    pass


class SenhaPrivilegiadaRecusada(ErroDeSessao):
    pass


class _GuardarChaveNova(paramiko.MissingHostKeyPolicy):
    """Primeira conexão grava a chave do equipamento; troca de chave depois é recusada."""

    def __init__(self, arquivo):
        self.arquivo = arquivo

    def missing_host_key(self, client, hostname, key):
        client.get_host_keys().add(hostname, key.get_name(), key)
        client.save_host_keys(str(self.arquivo))


def _aplicar_retrocesso(texto):
    saida = []
    for caractere in texto:
        if caractere == '\b':
            if saida:
                saida.pop()
        else:
            saida.append(caractere)
    return ''.join(saida)


def _limpar(texto):
    texto = ANSI.sub('', texto).replace('\r\n', '\n').replace('\r', '')
    return _aplicar_retrocesso(texto).replace('\x07', '')


def limpar_tela(linha):
    """Linha como a OLT a deixa na tela: sem o aviso de "mais" e os espaços que o apagam."""
    return re.sub(rf'({PAGINADOR.pattern})( *)', lambda m: ' ' * max(0, len(m.group(2)) - len(m.group(1))),
                  _limpar(linha), flags=re.IGNORECASE)


class SessaoOlt:
    def __init__(self, olt, senha, arquivo_hosts, pedir_senha_privilegiada, so_consulta=False, observador=None):
        """so_consulta: recusa alteração e reconhece o fim da resposta pelo prompt exato,
        sem esperar o silêncio. As ações usam a sessão comum. observador recebe o que
        passa pela sessão depois do login, com enviado(linha) e recebido(texto)."""
        self.so_consulta = so_consulta
        self._observador_depois_do_login = observador
        self.observador = None
        self.prompt = None
        self.olt = olt
        self.familia = olt['familia']
        self.senha = senha
        self.arquivo_hosts = arquivo_hosts
        self.pedir_senha_privilegiada = pedir_senha_privilegiada
        self.cliente = None
        self.canal = None

    def __enter__(self):
        self.cliente = paramiko.SSHClient()
        if self.arquivo_hosts.exists():
            self.cliente.load_host_keys(str(self.arquivo_hosts))
        self.cliente.set_missing_host_key_policy(_GuardarChaveNova(self.arquivo_hosts))
        try:
            self.cliente.connect(
                self.olt['ip'], port=self.olt['porta'], username=self.olt['usuario'], password=self.senha,
                look_for_keys=False, allow_agent=False, timeout=15, banner_timeout=30, auth_timeout=30,
            )
        except paramiko.BadHostKeyException as erro:
            raise ErroDeSessao(
                f'a chave do equipamento em {self.olt["ip"]} mudou desde a primeira conexão; '
                f'conexão recusada (registro em {self.arquivo_hosts})'
            ) from erro
        self.canal = self.cliente.invoke_shell(term='vt100', width=250, height=200)
        self._entrar()
        self.observador = self._observador_depois_do_login
        return self

    def __exit__(self, *_):
        if self.cliente:
            self.cliente.close()

    def _entrar(self):
        """Responde login feito dentro da CLI (Fiberhome) e entra no modo privilegiado."""
        saida = self._ler(exigir_prompt=False, silencio=SILENCIO_NO_LOGIN, limite=30)
        for _ in range(3):
            fim = saida.rstrip('\n')[-80:]
            if PEDE_USUARIO.search(fim):
                self.canal.send(self.olt['usuario'] + '\n')
            elif PEDE_SENHA.search(fim):
                self.canal.send(self.senha + '\n')
            else:
                break
            saida = self._ler(exigir_prompt=False, silencio=SILENCIO_NO_LOGIN, limite=30)
        if not PROMPT.search(saida[-200:]):
            raise ErroDeSessao('a OLT não mostrou o prompt depois do login')

        privilegiado = FAMILIAS[self.familia].get('privilegiado')
        if privilegiado and saida.rstrip().endswith('>'):
            self.canal.send(privilegiado + '\n')
            saida = self._ler(exigir_prompt=False, silencio=SILENCIO_NO_LOGIN, limite=30)
            if PEDE_SENHA.search(saida.rstrip('\n')[-80:]):
                self.canal.send(self.pedir_senha_privilegiada() + '\n')
                saida = self._ler(exigir_prompt=False, silencio=SILENCIO_NO_LOGIN, limite=30)
            if not saida.rstrip().endswith('#'):
                raise SenhaPrivilegiadaRecusada('a OLT não entrou no modo privilegiado')
        ultima = saida.rstrip().rsplit('\n', 1)[-1]
        if self.so_consulta and re.fullmatch(r'\S{2,60}#', ultima):
            self.prompt = ultima

    def _respondeu(self, saida, eco):
        return (eco is not None and self.prompt is not None and eco in saida
                and saida.rsplit('\n', 1)[-1].rstrip(' ') == self.prompt)

    def _ler(self, exigir_prompt=True, silencio=None, limite=90, responder_enter=True,
             confirmacao_aceita=None, eco=None):
        # A OLT apaga o aviso de "mais" com retrocessos depois do espaço, então
        # o aviso fica no texto até ela apagar; cada aviso é respondido uma vez
        # só, contando quantos já chegaram no fluxo bruto.
        # confirmacao_aceita: padrão da única pergunta que pode ser respondida
        # com sim, uma vez; qualquer outra pergunta encerra a sessão.
        if silencio is None:
            silencio = SILENCIO_PARA_PROMPT
        bruto = ''
        paginas_respondidas = perguntas_respondidas = 0
        confirmacoes_vistas = 0
        inicio = ultimo_dado = time.monotonic()
        while True:
            if self.canal.recv_ready():
                pedaco = ANSI.sub('', self.canal.recv(65535).decode('utf-8', 'replace'))
                bruto += pedaco
                if self.observador:
                    self.observador.recebido(pedaco)
                ultimo_dado = time.monotonic()
                escolhas = list(ESCOLHA.finditer(bruto))
                if len(escolhas) > confirmacoes_vistas:
                    # Só a linha da pergunta: o eco do comando ("ont reset ...")
                    # fica na linha de cima e não pode valer como assunto.
                    pergunta = bruto[bruto.rfind('\n', 0, escolhas[-1].start()) + 1:escolhas[-1].end()]
                    if confirmacao_aceita is None or confirmacoes_vistas or not confirmacao_aceita.search(pergunta):
                        raise ErroDeSessao('a OLT pediu uma confirmação; sessão encerrada sem responder')
                    confirmacoes_vistas = len(escolhas)
                    self.canal.send(('yes' if 'yes' in escolhas[-1].group(0).lower() else 'y') + '\n')
                    continue
                if confirmacao_aceita is None and CONFIRMACAO.search(bruto[-300:]):
                    raise ErroDeSessao('a OLT pediu uma confirmação; sessão encerrada sem responder')
                paginas = len(PAGINADOR.findall(bruto))
                perguntas = len(PERGUNTA_ENTER_HUAWEI.findall(bruto))
                if paginas > paginas_respondidas:
                    paginas_respondidas = paginas
                    self.canal.send(' ')
                elif perguntas > perguntas_respondidas:
                    if not responder_enter:
                        raise ErroDeSessao('a OLT pediu Enter ao mudar de contexto; sessão encerrada sem responder')
                    perguntas_respondidas = perguntas
                    self.canal.send('\n')
                continue
            if self.canal.exit_status_ready() or self.canal.closed:
                raise ErroDeSessao('a OLT encerrou a sessão')
            agora = time.monotonic()
            saida = PAGINADOR.sub('', _limpar(bruto))
            if self._respondeu(saida, eco):
                return saida
            if agora - ultimo_dado >= silencio and (not exigir_prompt or PROMPT.search(saida[-200:])):
                return saida
            if agora - inicio > limite:
                raise ErroDeSessao(f'sem resposta completa em {limite} s')
            time.sleep(0.05)

    def alterar(self, linha, acao, confirmacao_aceita=None):
        """Envia uma linha de alteração, conferida pela trava da ação."""
        if self.so_consulta:
            raise ComandoRecusado('sessão só de consulta não envia alteração')
        conferir_alteracao(linha, self.familia, acao)
        self.canal.send(linha + '\n')
        # A Huawei pede um segundo Enter quando o comando aceita parâmetros
        # opcionais; esse Enter executa a linha já conferida, como digitada.
        saida = self._ler(confirmacao_aceita=confirmacao_aceita)
        if ERRO_DA_OLT.search(saida):
            raise ErroDeSessao(f'a OLT recusou "{linha}": {saida.strip()[-200:]}')
        return saida

    def executar_roteiro(self, passos, acao, confirmacao_aceita=None):
        """Roda [(tipo, linha)] já conferidos por classificar_roteiro. Para no
        primeiro erro e devolve quantos passos foram enviados."""
        for posicao, (tipo, linha) in enumerate(passos, 1):
            try:
                if tipo == 'navegar':
                    self.navegar(linha)
                else:
                    self.alterar(linha, acao, confirmacao_aceita)
            except ErroDeSessao as erro:
                raise ErroDeSessao(f'{erro} (parou no passo {posicao} de {len(passos)}: "{linha}")') from erro
        return len(passos)

    def navegar(self, linha):
        """Entra num contexto da CLI (modo de configuração, PON, ONU). Erro da OLT
        encerra tudo, para nunca seguir num contexto diferente do pedido."""
        conferir_navegacao(linha, self.familia)
        self.canal.send(linha + '\n')
        saida = self._ler(responder_enter=False)
        if ERRO_DA_OLT.search(saida):
            raise ErroDeSessao(f'a OLT recusou "{linha}": {saida.strip()[-200:]}')
        return saida

    def executar(self, linha, limite=90):
        """Envia uma consulta conferida e devolve a resposta inteira."""
        conferir_consulta(linha, self.familia)
        # Sobra da resposta anterior: o prompt deixa de ser prova de fim nesta sessão.
        if self.canal.recv_ready():
            self.prompt = None
        if self.observador:
            self.observador.enviado(linha)
        self.canal.send(linha + '\n')
        return self._ler(limite=limite, eco=linha)

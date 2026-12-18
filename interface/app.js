'use strict';

// 1/2/3:10 e também 1-2-3-10, como outros sistemas mostram a posição.
const POSICAO = /^(\d{1,2})[/-](\d{1,2})[/-](\d{1,2})[:-](\d{1,3})$/;
const PON = /^\d{1,2}[/-]\d{1,2}[/-]\d{1,2}$/;
const SERIAL = /^([A-Za-z0-9]{12}|[0-9A-Fa-f]{16})$/;
const LIMITE_DO_LOTE = 10;
const LINHAS_DO_VISOR = 2000;
const ROTULOS_DE_CAMPO = { pppoe_usuario: 'Usuário PPPoE', pppoe_senha: 'Senha PPPoE', nome: 'Nome na OLT' };
const NOMES_DE_ACAO = { reiniciar: 'Reinício', autorizar: 'Autorização', atualizar: 'Firmware' };
const RELATORIOS = { repetidas: 'Seriais repetidos', paradas: 'Fora do ar', ocupacao: 'Ocupação das PONs' };

const estado = {
  olts: [],
  alcance: {},
  telaAtual: 'inicio',
  esperando: null,
  lidoEm: null,
  lendoEsperando: false,
  busca: null,
  relatorio: null,
  tempoReal: { aberto: false, lendo: false, desde: 0, linhas: [] },
  pon: null,
  ordem: {},
  registro: null,
  acompanhamentos: [],
};

const tela = document.getElementById('tela');

// ---------- utilidades ----------

function esc(texto) {
  return String(texto ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function $(seletor, raiz = document) { return raiz.querySelector(seletor); }
function $$(seletor, raiz = document) { return [...raiz.querySelectorAll(seletor)]; }

function numero(valor, casas = 2) {
  return Math.abs(valor).toLocaleString('pt-BR', { minimumFractionDigits: 0, maximumFractionDigits: casas });
}

function dbm(valor) {
  const casas = Math.abs(valor).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return `${valor < 0 ? '−' : '+'}${casas} dBm`;
}

function hora(data) {
  return data.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
}

function diaIso(data) {
  return `${data.getFullYear()}-${String(data.getMonth() + 1).padStart(2, '0')}-${String(data.getDate()).padStart(2, '0')}`;
}

function estadoLegivel(fase) {
  const texto = String(fase || '');
  if (texto.toLowerCase() === 'working') return 'online';
  if (texto.toLowerCase() === 'offline') return 'offline';
  return texto;
}

function ultimaQueda(copia) {
  if (copia.ultima_queda || estadoLegivel(copia.estado) === 'online') return esc(copia.ultima_queda);
  return '<span class="fraco">sem registro na OLT</span>';
}

function normalizarPosicao(texto) {
  const [, a, b, c, n] = String(texto).trim().match(POSICAO) || [];
  return a ? `${a}/${b}/${c}:${n}` : String(texto).trim();
}

const ICONES = {
  copiar: '<path d="M5.5 5.5V3a1 1 0 0 1 1-1H13a1 1 0 0 1 1 1v6.5a1 1 0 0 1-1 1h-2.5"/><rect x="2" y="5.5" width="8.5" height="8.5" rx="1"/>',
  copiado: '<path d="m3 8.5 3.5 3.5L13 4.5"/>',
  falhou: '<path d="m4 4 8 8M12 4l-8 8"/>',
};

function icone(nome) {
  return `<svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true">${ICONES[nome]}</svg>`;
}

function copiavel(texto, posicao = '') {
  const conteudo = posicao ? `<button type="button" class="link neutro mono" data-abrir="${esc(posicao)}">${esc(texto)}</button>` : esc(texto);
  return `${conteudo}<button type="button" class="copiar" data-copiar="${esc(texto)}" title="Copiar" aria-label="Copiar ${esc(texto)}">${icone('copiar')}</button>`;
}

async function copiarTexto(texto) {
  try {
    await navigator.clipboard.writeText(texto);
    return true;
  } catch {
    const area = document.createElement('textarea');
    area.value = texto;
    area.style.position = 'fixed';
    area.style.opacity = '0';
    document.body.appendChild(area);
    area.select();
    const copiou = document.execCommand('copy');
    area.remove();
    return copiou;
  }
}

document.addEventListener('click', async evento => {
  const botao = evento.target.closest('[data-copiar]');
  if (!botao) return;
  evento.stopPropagation();
  const copiou = await copiarTexto(botao.dataset.copiar);
  botao.innerHTML = icone(copiou ? 'copiado' : 'falhou');
  botao.title = copiou ? 'Copiado' : 'Não copiou';
  setTimeout(() => { botao.innerHTML = icone('copiar'); botao.title = 'Copiar'; }, 1500);
}, true);

function quantasOnus(n) {
  return `${n} ${n === 1 ? 'ONU' : 'ONUs'}`;
}

function mensagem(texto, critico = false) {
  return `<div class="mensagem${critico ? ' critico' : ''}">${esc(texto)}</div>`;
}

function progresso(texto, cancelar = false) {
  return `<div class="progresso" data-progresso>
    <div class="trilho indeterminado"><span></span></div>
    <span class="texto">${esc(texto)}</span>
    ${cancelar ? '<button type="button" class="botao" data-cancelar>Cancelar</button>' : ''}
  </div>`;
}

const VER_COMANDOS = '<details class="configuracao" data-comandos><summary>Ver comandos</summary><div></div></details>';

// montar() devolve o texto dos comandos ou { aviso }. Só é chamada com a seção aberta;
// vale a resposta do último pedido, porque parte das leituras passa pela OLT.
function ligarComandos(secao, montar) {
  const destino = $('div', secao);
  let ultimo = 0;
  const atualizar = async () => {
    const pedido = ++ultimo;
    if (!secao.open) return;
    const demora = setTimeout(() => { if (pedido === ultimo) destino.innerHTML = '<p class="legenda">Lendo na OLT</p>'; }, 300);
    const texto = await montar();
    clearTimeout(demora);
    if (pedido !== ultimo) return;
    destino.innerHTML = typeof texto === 'string' ? `<pre class="comandos">${esc(texto)}</pre>` : `<p class="legenda">${esc(texto.aviso)}</p>`;
  };
  secao.ontoggle = atualizar;
  return atualizar;
}

function comandosDeRemocao() {
  const lidos = new Map();
  const chave = i => `${i.olt} ${i.posicao} ${i.serial}`;
  return async itens => {
    if (!itens.length) return { aviso: 'Nenhuma ONU selecionada.' };
    const faltam = itens.filter(i => !lidos.has(chave(i)));
    const r = faltam.length ? await api('remover_lote', faltam, false) : { ok: [] };
    if (r.erro) return { aviso: r.erro };
    const textos = new Map(r.ok.map(i => [chave(i), i.erro || i.linhas.join('\n')]));
    r.ok.filter(i => !i.erro).forEach(i => lidos.set(chave(i), textos.get(chave(i))));
    return itens.map(i => `# ${chave(i)}\n${lidos.get(chave(i)) ?? textos.get(chave(i))}`).join('\n\n');
  };
}

function semRegistro(motivo) {
  return motivo ? mensagem(`Feito na OLT, mas não anotado no registro: ${motivo}`, true) : '';
}

function resultadoDaRemocao(itens) {
  const removidas = itens.filter(i => i.removida).length;
  const comErro = itens.length - removidas;
  return (removidas ? mensagem(`${quantasOnus(removidas)} ${removidas === 1 ? 'removida' : 'removidas'} da OLT.`) : '')
    + semRegistro(itens.find(i => i.sem_registro)?.sem_registro)
    + (comErro ? mensagem(`${quantasOnus(comErro)} sem confirmação de remoção. Motivo na coluna Resultado.`, true) : '');
}

function ligarCancelar(raiz) {
  $$('[data-cancelar]', raiz).forEach(b => b.onclick = () => {
    b.disabled = true;
    b.textContent = 'Cancelando';
    window.pywebview.api.cancelar();
  });
}

// Chamado pelo Python durante leituras longas: texto, ou {texto, atual, total}.
window.mostrarProgresso = function (dado) {
  const caixa = document.querySelector('[data-progresso]');
  if (!caixa) return;
  const texto = typeof dado === 'string' ? dado : `${dado.texto}, ${dado.atual} de ${dado.total}`;
  $('.texto', caixa).textContent = texto;
  if (typeof dado === 'object' && dado.total) {
    const trilho = $('.trilho', caixa);
    trilho.classList.remove('indeterminado');
    $('span', trilho).style.width = `${Math.round(dado.atual / dado.total * 100)}%`;
  }
};

// ---------- ordenação das tabelas ----------

// O que cada coluna compara; vazio fica no fim nos dois sentidos.
const COLUNAS = {
  busca: {
    olt: a => a.olt, posicao: a => a.posicao, serial: a => a.serial,
    estado: a => estadoLegivel(a.estado), queda: a => a.ultima_queda,
  },
  esperando: { olt: o => o.olt, pon: o => o.pon, modelo: o => o.modelo, serial: o => o.serial },
  pon: {
    numero: o => o.numero, serial: o => o.serial, modelo: o => o.modelo, estado: o => estadoLegivel(o.estado),
    onu_rx: o => o.onu_rx, olt_rx: o => o.olt_rx, alarme: o => o.alarme, nome: o => o.nome,
    queda: o => o.online ? '' : o.ultima_queda || '0000',
  },
  paradas: {
    posicao: o => o.posicao, serial: o => o.serial, estado: o => estadoLegivel(o.estado), queda: o => o.ultima_queda,
    resultado: o => resultadoNoRelatorio(o.posicao),
  },
  repetidas: {
    serial: g => g.serial, posicao: g => g.copias[0].posicao, estado: g => g.copias.map(c => estadoLegivel(c.estado)).join(),
    queda: g => g.copias.map(c => c.ultima_queda).sort().at(-1), situacao: g => g.situacao,
    resultado: g => g.copias.map(c => resultadoNoRelatorio(c.posicao)).sort().at(-1),
  },
  ocupacao: { pon: p => p.pon, onus: p => p.ocupadas, ocupacao: p => p.ocupadas / p.limite },
};
const REDESENHAR = {
  busca: () => desenharBusca(),
  esperando: () => desenharEsperando(),
  pon: () => TELAS.pon(),
  paradas: () => desenharLinhasDoRelatorio(),
  repetidas: () => desenharLinhasDoRelatorio(),
  ocupacao: () => desenharRelatorio(),
};
const COMPARADOR = new Intl.Collator('pt-BR');
// Compara os números da posição como número: 1/1/1:9 antes de 1/1/1:10.
const COMPARADOR_DE_POSICAO = new Intl.Collator('pt-BR', { numeric: true });

function resultadoNoRelatorio(posicao) {
  return estado.relatorio.removidas.has(posicao) ? 'removida' : estado.relatorio.erros[posicao] || '';
}

function titulo(tabela, coluna, rotulo) {
  const ordem = estado.ordem[tabela];
  const sentido = ordem?.coluna === coluna ? ordem.sentido : 'none';
  return `<th aria-sort="${sentido}"><button type="button" class="ordenar" data-tabela="${tabela}" data-coluna="${coluna}">${rotulo}</button></th>`;
}

function ordenar(tabela, lista) {
  const ordem = estado.ordem[tabela];
  if (!ordem) return lista;
  const extrair = COLUNAS[tabela][ordem.coluna];
  const texto = ['posicao', 'pon'].includes(ordem.coluna) ? COMPARADOR_DE_POSICAO : COMPARADOR;
  const inverter = ordem.sentido === 'descending' ? -1 : 1;
  const vazio = valor => valor === null || valor === undefined || valor === '';
  return lista.map(item => [extrair(item), item]).sort(([a], [b]) => {
    if (vazio(a) || vazio(b)) return vazio(a) - vazio(b);
    return inverter * (typeof a === 'number' ? a - b : texto.compare(a, b));
  }).map(([, item]) => item);
}

document.addEventListener('click', evento => {
  const botao = evento.target.closest('[data-coluna]');
  if (!botao) return;
  const { tabela, coluna } = botao.dataset;
  const atual = estado.ordem[tabela];
  const sentido = atual?.coluna === coluna && atual.sentido === 'ascending' ? 'descending' : 'ascending';
  estado.ordem[tabela] = { coluna, sentido };
  $$('th[aria-sort]', botao.closest('tr')).forEach(th => th.setAttribute('aria-sort', 'none'));
  botao.closest('th').setAttribute('aria-sort', sentido);
  REDESENHAR[tabela]();
  if (!botao.isConnected) $(`[data-tabela="${tabela}"][data-coluna="${coluna}"]`)?.focus();
});

// ---------- chamadas ao programa ----------

async function api(metodo, ...args) {
  for (let tentativa = 0; tentativa < 2; tentativa++) {
    const resposta = await window.pywebview.api[metodo](...args);
    if (!resposta || !resposta.senha) return resposta;
    const guardou = await pedirSenha(resposta.senha.olt, resposta.senha.tipo);
    if (!guardou) return { erro: resposta.erro };
  }
  return { erro: 'senha não guardada' };
}

function pedirSenha(nomeOlt, tipo) {
  const dialogo = $('#pedir-senha');
  const form = $('#form-senha');
  form.reset();
  $('#senha-titulo').textContent = nomeOlt;
  $('#senha-texto').textContent = tipo === 'privilegiado' ? 'Senha do modo privilegiado não guardada.' : 'Senha não guardada.';
  $('#senha-erro').hidden = true;
  dialogo.showModal();
  return new Promise(resolver => {
    const fechar = guardou => {
      form.onsubmit = null;
      dialogo.close();
      resolver(guardou);
    };
    $('#senha-cancelar').onclick = () => fechar(false);
    dialogo.oncancel = () => fechar(false);
    form.onsubmit = async evento => {
      evento.preventDefault();
      const botao = $('#senha-guardar');
      botao.disabled = true;
      const dados = new FormData(form);
      const r = await window.pywebview.api.guardar_senha(nomeOlt, dados.get('senha'), dados.get('privilegiada') || null);
      botao.disabled = false;
      if (r.erro) {
        $('#senha-erro').textContent = r.senha?.tipo === 'privilegiado' ? 'A OLT pediu a senha do modo privilegiado.' : r.erro;
        $('#senha-erro').hidden = false;
        return;
      }
      await carregarOlts();
      fechar(true);
    };
  });
}

// ---------- lateral: navegação, OLTs e acompanhamentos ----------

const TELAS = {};

function mostrar(nome, ...args) {
  estado.telaAtual = nome;
  $$('.lateral [data-tela], #lista-olts [data-olt]').forEach(b => b.removeAttribute('aria-current'));
  const atual = nome === 'olt' ? $(`#lista-olts [data-olt="${CSS.escape(args[0])}"]`) : $(`.lateral [data-tela="${nome}"]`);
  if (atual) atual.setAttribute('aria-current', 'page');
  tela.scrollTop = 0;
  TELAS[nome](...args);
}

$$('.lateral [data-tela]').forEach(b => b.addEventListener('click', () => mostrar(b.dataset.tela)));

async function carregarOlts() {
  const r = await window.pywebview.api.inicio();
  if (r.destaque) document.documentElement.style.setProperty('--destaque', r.destaque);
  estado.olts = r.erro ? [] : r.ok;
  desenharOlts();
  return r;
}

function situacaoDaOlt(o, classe = 'legenda') {
  if (!o.tem_acoes) return `<span class="${classe} fraco">modelo ainda não suportado</span>`;
  if (!(o.nome in estado.alcance)) return '';
  return estado.alcance[o.nome] ? `<span class="${classe}">online</span>` : `<span class="${classe} critico">sem resposta</span>`;
}

function desenharOlts() {
  const atual = estado.telaAtual === 'olt' ? $('#lista-olts [aria-current]')?.dataset.olt : null;
  $('#lista-olts').innerHTML = estado.olts.map(o => `
    <button class="item-lateral" data-olt="${esc(o.nome)}" ${o.nome === atual ? 'aria-current="page"' : ''}>
      <span>${esc(o.nome)}</span>${situacaoDaOlt(o)}</button>`).join('');
  $$('#lista-olts [data-olt]').forEach(b => b.addEventListener('click', () => mostrar('olt', b.dataset.olt)));
}

async function atualizarAlcance() {
  const r = await window.pywebview.api.alcance();
  if (r.ok) {
    estado.alcance = r.ok;
    desenharOlts();
    const situacao = $('#situacao-olt');
    if (estado.telaAtual === 'olt' && situacao) {
      situacao.innerHTML = situacaoDaOlt(estado.olts.find(o => o.nome === situacao.dataset.olt), '');
    }
  }
}

async function atualizarAcompanhamentos() {
  const r = await window.pywebview.api.acompanhamentos();
  // Lido a cada 2 s: só redesenha quando algo mudou, para não sumir com o cursor sobre um botão.
  const lista = r.ok || [];
  if (JSON.stringify(lista) === JSON.stringify(estado.acompanhamentos)) return;
  estado.acompanhamentos = lista;
  $('#grupo-acompanhamentos').hidden = !estado.acompanhamentos.length;
  $('#lista-acompanhamentos').innerHTML = estado.acompanhamentos.map(a => `
    <div class="item-lateral" data-acompanhamento="${a.id}">
      <span>${esc(NOMES_DE_ACAO[a.acao] || a.acao)} ${esc(a.posicao)}</span>
      <span class="legenda${['falhou', 'erro'].includes(a.fim) ? ' critico' : ''}">${esc(a.olt)}: ${esc(a.situacao)}</span>
      <div class="acompanhamento-acoes">
        <button class="link legenda" data-detalhe>Detalhes</button>
        ${a.fim ? '<button class="link legenda" data-dispensar>Dispensar</button>' : '<button class="link legenda" data-encerrar>Encerrar acompanhamento</button>'}
      </div>
    </div>`).join('');
  $$('[data-acompanhamento]').forEach(item => {
    const a = estado.acompanhamentos.find(x => String(x.id) === item.dataset.acompanhamento);
    $('[data-detalhe]', item).onclick = () => painelOnu(a.olt, a.posicao);
    const encerrar = $('[data-encerrar]', item);
    if (encerrar) encerrar.onclick = async () => { await window.pywebview.api.encerrar_acompanhamento(a.id); atualizarAcompanhamentos(); };
    const dispensar = $('[data-dispensar]', item);
    if (dispensar) dispensar.onclick = async () => { await window.pywebview.api.dispensar_acompanhamento(a.id); atualizarAcompanhamentos(); };
  });
}

function oltsComAcoes(filtro = () => true) {
  return estado.olts.filter(o => o.tem_acoes && filtro(o));
}

function opcoesDeOlt(lista, escolhida = '') {
  return lista.map(o => `<option ${o.nome === escolhida ? 'selected' : ''}>${esc(o.nome)}</option>`).join('');
}

// ---------- painel de detalhe à direita ----------

// Conta cada abertura: resposta que chega depois de o painel mudar de conteúdo é descartada.
let aberturaDoPainel = 0;

function painelMudou(abertura) {
  return abertura !== aberturaDoPainel || $('#painel').hidden;
}

function abrirPainel(conteudo) {
  aberturaDoPainel += 1;
  const painel = $('#painel');
  painel.innerHTML = conteudo;
  painel.hidden = false;
  $('#fundo-painel').hidden = false;
  $('[data-fechar]', painel).onclick = fecharPainel;
  return painel;
}

function fecharPainel() {
  aberturaDoPainel += 1;
  $('#painel').hidden = true;
  $('#painel').innerHTML = '';
  $('#fundo-painel').hidden = true;
}

$('#fundo-painel').onclick = fecharPainel;
document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('#painel').hidden && !$('#pedir-senha').open) fecharPainel(); });

function topoDoPainel(titulo, legenda) {
  return `<div class="painel-topo"><div><h2>${titulo}</h2><p class="legenda">${legenda}</p></div>
    <button class="botao" data-fechar>Fechar</button></div>`;
}

// ---------- painel: ONU ----------

const AO_REMOVER = [];

function faixaDeSinal(valor, de, ate) {
  if (valor === null || valor === undefined) return '<dd class="fraco">sem leitura</dd>';
  const fora = valor > Math.max(de, ate) || valor < Math.min(de, ate);
  return `<dd><span class="${fora ? 'critico' : ''}">${dbm(valor)}</span>
    <span class="legenda">aceitável ${de < 0 ? '−' : '+'}${numero(de)} a ${ate < 0 ? '−' : '+'}${numero(ate)} dBm</span></dd>`;
}

async function painelOnu(nomeOlt, posicao) {
  const painel = abrirPainel(`${topoDoPainel(esc(posicao), esc(nomeOlt))}
    <div class="painel-corpo">${progresso('Lendo a ONU')}</div>`);
  const abertura = aberturaDoPainel;
  const r = await api('onu', nomeOlt, posicao);
  if (painelMudou(abertura)) return;
  if (r.erro) { $('.painel-corpo', painel).innerHTML = mensagem(r.erro, true); return; }
  const d = r.ok;
  const s = d.sinal || {};
  const pon = d.posicao.split(':')[0];
  painel.innerHTML = `${topoDoPainel(`<span class="mono">${copiavel(d.serial)}</span>`,
    `${esc(d.olt)}, posição ${esc(d.posicao)}, <button class="link" data-pon>PON ${esc(pon)}</button>`)}
    <div class="painel-corpo">
      <dl class="fatos">
        <dt>Estado</dt><dd>${d.online ? 'Online' : `<span class="critico">${esc(estadoLegivel(d.estado) || 'offline')}${d.fora_desde ? ` desde ${esc(d.fora_desde)}` : ''}</span>`}</dd>
        <dt>Aparelho</dt><dd>${esc(d.aparelho) || '<span class="fraco">sem leitura</span>'}</dd>
        <dt>Firmware</dt><dd>${esc(d.firmware) || '<span class="fraco">sem leitura</span>'}</dd>
        ${d.tipo_gravado ? `<dt>Tipo gravado na OLT</dt><dd>${esc(d.tipo_gravado)}</dd>` : ''}
        ${d.nome ? `<dt>Nome na OLT</dt><dd>${esc(d.nome)}</dd>` : ''}
        <dt>Distância</dt><dd>${d.distancia_m === null ? '<span class="fraco">sem leitura</span>' : `${numero(d.distancia_m, 0)} m`}</dd>
      </dl>
      <section class="secao"><h3>Sinal</h3>
        <dl class="fatos">
          <dt>Recebido pela ONU</dt>${faixaDeSinal(s.onu_rx, -8, -27)}
          <dt>Recebido pela OLT</dt>${faixaDeSinal(s.olt_rx, -8, -28)}
          <dt>Enviado pela ONU</dt>${faixaDeSinal(s.onu_tx, 0.5, 5)}
        </dl>
      </section>
      <section class="secao"><h3>Ações</h3>
        <div class="barra" id="botoes-acao">
          <button class="botao" data-acao="reiniciar" ${d.online ? '' : 'disabled'}>Reiniciar</button>
          ${d.pode_atualizar ? `<button class="botao" data-acao="atualizar" ${d.online ? '' : 'disabled'}>Atualizar para ${esc(d.firmware_cadastrado)}</button>` : ''}
          <button class="botao" data-acao="remover">Remover</button>
        </div>
        <div id="acao" class="secao"></div>
        ${VER_COMANDOS}
      </section>
      <section class="secao" id="outras-posicoes">${progresso('Procurando o serial nas OLTs')}</section>
      ${d.quedas?.length ? `<section class="secao"><h3>Entradas e quedas</h3><div class="cartao"><table>
        <thead><tr><th>Entrou</th><th>Saiu</th><th>Causa</th></tr></thead><tbody>${d.quedas.map(q => `
        <tr><td>${esc(q.entrou) || '<span class="fraco">sem registro</span>'}</td>
        <td>${esc(q.saiu) || '<span class="fraco">no ar</span>'}</td><td>${esc(q.causa)}</td></tr>`).join('')}</tbody></table></div></section>` : ''}
      ${d.macs?.length ? `<section class="secao"><h3>MACs atrás da ONU</h3><div class="cartao"><table>
        <thead><tr><th>MAC</th><th>VLAN</th></tr></thead><tbody>${d.macs.map(m => `
        <tr><td class="mono">${copiavel(m.mac)}</td><td>${esc(m.vlan)}</td></tr>`).join('')}</tbody></table></div></section>` : ''}
      <details class="configuracao"><summary>Configuração gravada na OLT</summary><pre class="comandos">${esc(d.configuracao)}</pre></details>
    </div>`;
  $('[data-fechar]', painel).onclick = fecharPainel;
  $('[data-pon]', painel).onclick = () => { fecharPainel(); abrirPon(d.olt, pon); };
  $$('[data-acao]', painel).forEach(b => b.onclick = () => executarAcao(b.dataset.acao, d));
  ligarComandos($('#botoes-acao ~ [data-comandos]', painel), async () => {
    const acoes = ['reiniciar', ...(d.pode_atualizar ? ['atualizar'] : []), 'remover'];
    const textos = await Promise.all(acoes.map(async acao => {
      const r = await api(acao, d.olt, d.posicao, d.serial, false);
      return `# ${ACOES[acao].nome}\n${r.erro || r.ok.linhas.join('\n')}`;
    }));
    return textos.join('\n\n');
  });
  procurarOutrasPosicoes(d);
}

async function procurarOutrasPosicoes(d) {
  const area = $('#outras-posicoes');
  const r = await api('posicoes', d.serial);
  if (!area.isConnected) return;
  if (r.erro) { area.innerHTML = mensagem(`Busca do serial nas OLTs: ${r.erro}`, true); return; }
  const falhas = r.ok.falhas.map(f => mensagem(`${f.olt}: ${f.erro}`, true)).join('');
  const copias = r.ok.achadas.map(c => ({ ...c, marcada: c.remover, esta: c.olt === d.olt && c.posicao === d.posicao, resultado: '' }));
  if (!copias.some(c => !c.esta)) { area.innerHTML = falhas; area.hidden = !falhas; return; }
  area.innerHTML = `<h3>Outras posições deste serial</h3>
    <div class="cartao rolagem"><table><thead><tr><th class="selecao"><input type="checkbox" data-todas aria-label="Selecionar todas"></th>
      <th>OLT</th><th>Posição</th><th>Estado</th><th>Última queda</th><th>Resultado</th></tr></thead><tbody></tbody></table></div>
    <div class="barra centro"><button class="botao" data-remover-copias>Remover selecionadas</button>
      <span class="legenda" data-contagem></span></div>
    <div class="secao" data-resultado></div>
    ${VER_COMANDOS}${falhas}`;
  const resultado = $('[data-resultado]', area);
  const marcadas = () => copias.filter(c => c.marcada).slice(0, LIMITE_DO_LOTE).map(({ olt, posicao, serial }) => ({ olt, posicao, serial }));
  const montar = comandosDeRemocao();
  const atualizarComandos = ligarComandos($('[data-comandos]', area), () => montar(marcadas()));
  let ocupado = false;
  const restantes = () => copias.filter(c => c.resultado !== 'removida');
  const desenhar = () => {
    $('tbody', area).innerHTML = copias.map((c, i) => `
      <tr class="${c.resultado === 'removida' ? 'removida' : ''}">
      <td class="selecao"><input type="checkbox" data-i="${i}" ${c.marcada ? 'checked' : ''}
        ${ocupado || c.resultado === 'removida' ? 'disabled' : ''} aria-label="Selecionar ${esc(c.posicao)}"></td>
      <td>${esc(c.olt)}</td><td><span class="mono">${esc(c.posicao)}</span>${c.esta ? ' <span class="legenda">esta</span>' : ''}</td>
      <td>${esc(estadoLegivel(c.estado))}</td><td>${ultimaQueda(c)}</td>
      <td class="quebra ${c.erro ? 'critico' : ''}">${esc(c.resultado)}</td></tr>`).join('');
    const n = copias.filter(c => c.marcada).length;
    $('[data-contagem]', area).textContent = `${n} ${n === 1 ? 'selecionada' : 'selecionadas'}; até ${LIMITE_DO_LOTE} por vez`;
    $('[data-remover-copias]', area).disabled = ocupado || !n;
    const todas = $('[data-todas]', area);
    todas.disabled = ocupado || !restantes().length;
    todas.checked = !!restantes().length && restantes().every(c => c.marcada);
    $$('[data-i]', area).forEach(caixa => caixa.onchange = () => { copias[caixa.dataset.i].marcada = caixa.checked; desenhar(); });
    if (!ocupado) atualizarComandos();
  };
  const anotar = resultados => resultados.forEach(res => {
    const copia = copias.find(c => c.olt === res.olt && c.posicao === res.posicao);
    Object.assign(copia, { resultado: res.erro || 'removida', erro: !!res.erro, marcada: false });
  });
  $('[data-todas]', area).onchange = evento => { restantes().forEach(c => { c.marcada = evento.target.checked; }); desenhar(); };
  $('[data-remover-copias]', area).onclick = async () => {
    const itens = marcadas();
    ocupado = true;
    desenhar();
    resultado.innerHTML = progresso(`Removendo ${quantasOnus(itens.length)}`);
    const fim = await api('remover_lote', itens, true);
    ocupado = false;
    if (fim.erro) { desenhar(); resultado.innerHTML = mensagem(fim.erro, true); return; }
    anotar(fim.ok);
    estado.esperando = null;
    fim.ok.filter(i => i.removida).forEach(i => AO_REMOVER.forEach(funcao => funcao(i.olt, i.posicao)));
    if (!area.isConnected) return;
    if (copias.some(c => c.esta && c.resultado === 'removida')) encerrarAcoes();
    desenhar();
    resultado.innerHTML = resultadoDaRemocao(fim.ok);
  };
  anotarRemocaoNoPainel = (olt, posicao) => {
    const copia = copias.find(c => c.olt === olt && c.posicao === posicao);
    if (!copia || !area.isConnected) return;
    Object.assign(copia, { resultado: 'removida', erro: false, marcada: false });
    desenhar();
  };
  desenhar();
}

let anotarRemocaoNoPainel = () => {};
AO_REMOVER.push((olt, posicao) => anotarRemocaoNoPainel(olt, posicao));
AO_REMOVER.push((olt, posicao) => {
  const achadas = estado.busca?.resposta?.ok?.achadas;
  if (!achadas) return;
  estado.busca.resposta.ok.achadas = achadas.filter(a => a.olt !== olt || a.posicao !== posicao);
  if (estado.telaAtual === 'inicio') desenharBusca();
});

// ---------- PON ----------

function abrirPon(nomeOlt, pon) {
  estado.pon = { olt: nomeOlt, pon, filtro: '' };
  mostrar('pon');
  lerPon();
}

async function lerPon() {
  const p = estado.pon;
  p.lendo = true;
  p.aviso = '';
  if (estado.telaAtual === 'pon') TELAS.pon();
  const r = await api('pon', p.olt, p.pon);
  if (estado.pon !== p) return;
  p.lendo = false;
  if (r.ok) Object.assign(p, { dados: r.ok, marcadas: new Set(), removidas: new Set(), erros: {}, resultado: '' });
  else p.aviso = r.cancelado ? 'Leitura cancelada.' : r.erro;
  if (estado.telaAtual === 'pon') TELAS.pon();
}

function marcadasDaPon() {
  const p = estado.pon;
  return ordenar('pon', p.dados.onus).filter(o => p.marcadas.has(o.posicao)).slice(0, LIMITE_DO_LOTE)
    .map(o => ({ olt: p.olt, posicao: o.posicao, serial: o.serial }));
}

async function removerDaPon() {
  const p = estado.pon;
  const itens = marcadasDaPon();
  p.removendo = true;
  p.resultado = progresso(`Removendo ${quantasOnus(itens.length)}`);
  if (estado.telaAtual === 'pon') TELAS.pon();
  const fim = await api('remover_lote', itens, true);
  p.removendo = false;
  if (fim.ok) {
    fim.ok.forEach(i => {
      p.marcadas.delete(i.posicao);
      if (i.erro) p.erros[i.posicao] = i.erro;
      else AO_REMOVER.forEach(funcao => funcao(i.olt, i.posicao));
    });
    estado.esperando = null;
  }
  p.resultado = fim.erro ? mensagem(fim.erro, true) : resultadoDaRemocao(fim.ok);
  if (estado.pon === p && estado.telaAtual === 'pon') TELAS.pon();
}

AO_REMOVER.push((nomeOlt, posicao) => {
  const p = estado.pon;
  if (!p?.dados || p.olt !== nomeOlt || !p.dados.onus.some(o => o.posicao === posicao)) return;
  p.removidas.add(posicao);
  p.marcadas.delete(posicao);
  delete p.erros[posicao];
  if (!p.removendo && estado.telaAtual === 'pon') TELAS.pon();
});

function sinalNaTabela(valor, de, ate) {
  if (valor === null || valor === undefined) return '';
  const fora = valor > de || valor < ate;
  return `<span class="${fora ? 'critico' : ''}">${dbm(valor)}</span>`;
}

TELAS.pon = function () {
  const p = estado.pon;
  const d = p.dados;
  const porta = d?.porta;
  tela.innerHTML = `
    <div class="pagina">
      <div class="cabecalho-secao">
        <div><h1>PON <span class="mono">${esc(p.pon)}</span></h1><p class="legenda">${esc(p.olt)}</p></div>
        <div class="lado" id="pon-lado">${p.lendo ? progresso('Lendo a PON', true) : '<button class="botao" id="ler-pon">Ler de novo</button>'}</div>
      </div>
      ${p.aviso ? mensagem(p.aviso, true) : ''}
      ${d && !p.lendo ? `
      <dl class="fatos">
        <dt>Porta</dt><dd>${porta.ativa === null ? '<span class="fraco">sem leitura</span>' : porta.ativa ? 'ativa' : '<span class="critico">inativa</span>'}</dd>
        <dt>Potência de saída</dt><dd>${porta.tx === null ? '<span class="fraco">sem leitura</span>' : dbm(porta.tx)}</dd>
        ${porta.ultima_queda ? `<dt>Última queda da porta</dt><dd>${esc(porta.ultima_queda)}${porta.causa ? `, ${esc(porta.causa)}` : ''}</dd>` : ''}
        ${d.alarmes.filter(a => a.numero === null).map(a => `<dt>Alarme da porta</dt>
          <dd class="critico" title="${esc(a.texto)}">${esc(a.alarme)} desde ${esc(a.quando)}</dd>`).join('')}
        <dt>ONUs</dt><dd>${d.online} online de ${d.onus.length - p.removidas.size} autorizadas; limite ${d.limite}</dd>
      </dl>
      <section class="secao">
        <div class="cabecalho-secao"><h2>ONUs</h2>
          <div class="lado">
            <input id="filtro-pon" class="largura-media" placeholder="Filtrar" value="${esc(p.filtro)}" spellcheck="false">
            <span class="legenda" id="marcadas-pon"></span>
            <button class="botao-destaque" id="remover-da-pon">Remover selecionadas</button>
          </div></div>
        <div id="pon-acao" class="secao">${p.resultado}</div>
        ${VER_COMANDOS}
        <div class="cartao rolagem"><table>
          <thead><tr><th class="selecao"></th>${titulo('pon', 'numero', 'Nº')}${titulo('pon', 'serial', 'Serial')}${titulo('pon', 'modelo', 'Modelo')}
            ${titulo('pon', 'estado', 'Estado')}${titulo('pon', 'queda', 'Fora do ar desde')}${titulo('pon', 'onu_rx', 'Recebido pela ONU')}
            ${d.tem_olt_rx ? titulo('pon', 'olt_rx', 'Recebido pela OLT') : ''}${titulo('pon', 'alarme', 'Alarme ativo')}
            ${d.familia === 'huawei-ma5800' ? titulo('pon', 'nome', 'Nome na OLT') : ''}</tr></thead>
          <tbody id="linhas-pon"></tbody></table></div>
        <p class="legenda">Faixa aceitável (GPON classe B+): recebido pela ONU de −8 a −27 dBm; recebido pela OLT de −8 a −28 dBm.</p>
      </section>` : ''}
    </div>`;
  ligarCancelar($('#pon-lado'));
  const ler = $('#ler-pon');
  if (ler) ler.onclick = lerPon;
  if (!d || p.lendo) return;
  // Alarmes chegam do mais recente para o mais antigo: fica o mais recente de cada ONU.
  const alarmeDa = {};
  d.alarmes.filter(a => a.numero !== null).forEach(a => { alarmeDa[a.numero] = alarmeDa[a.numero] || a; });
  const desenharLinhas = () => {
    const filtro = p.filtro.toLowerCase();
    const onus = d.onus.map(o => ({ ...o, alarme: alarmeDa[o.numero]?.alarme }));
    const linhas = ordenar('pon', onus.filter(o => !filtro || [o.posicao, o.serial, o.modelo, o.nome, estadoLegivel(o.estado), o.alarme]
      .some(t => String(t).toLowerCase().includes(filtro))));
    $('#linhas-pon').innerHTML = linhas.map(o => {
      const removida = p.removidas.has(o.posicao);
      const queda = o.online ? '' : o.ultima_queda ? esc(o.ultima_queda) : '<span class="fraco">sem registro de queda</span>';
      return `
      <tr class="${removida ? 'removida' : ''}"><td class="selecao">${o.online ? '' : `<input type="checkbox" data-marcar="${esc(o.posicao)}"
        ${p.marcadas.has(o.posicao) ? 'checked' : ''} ${removida || p.removendo ? 'disabled' : ''} aria-label="Selecionar ${esc(o.posicao)}">`}</td>
      <td><button class="link mono" data-abrir="${esc(o.posicao)}">${o.numero}</button></td>
      <td class="mono">${copiavel(o.serial, o.posicao)}</td><td>${esc(o.modelo)}</td>
      <td class="${o.online ? '' : 'critico'}">${removida ? 'removida' : esc(estadoLegivel(o.estado))}
        ${p.erros[o.posicao] ? `<span class="critico legenda">${esc(p.erros[o.posicao])}</span>` : ''}</td>
      <td>${queda}</td>
      <td>${sinalNaTabela(o.onu_rx, -8, -27)}</td>
      ${d.tem_olt_rx ? `<td>${sinalNaTabela(o.olt_rx, -8, -28)}</td>` : ''}
      <td>${alarmeDa[o.numero] ? `<span title="${esc(alarmeDa[o.numero].texto)}">${esc(alarmeDa[o.numero].alarme)}
        <span class="legenda">desde ${esc(alarmeDa[o.numero].quando.slice(0, 10))}</span></span>` : ''}</td>
      ${d.familia === 'huawei-ma5800' ? `<td>${esc(o.nome)}</td>` : ''}</tr>`;
    }).join('')
      || '<tr><td colspan="10" class="vazio">Nada encontrado.</td></tr>';
    $$('#linhas-pon [data-abrir]').forEach(b => b.onclick = () => painelOnu(p.olt, b.dataset.abrir));
    $$('#linhas-pon [data-marcar]').forEach(c => c.onchange = () => {
      if (c.checked) p.marcadas.add(c.dataset.marcar); else p.marcadas.delete(c.dataset.marcar);
      contar();
    });
    contar();
  };
  const montar = comandosDeRemocao();
  const atualizarComandos = ligarComandos($('[data-comandos]', tela), () => montar(marcadasDaPon()));
  const contar = () => {
    const n = p.marcadas.size;
    $('#marcadas-pon').textContent = `${n} ${n === 1 ? 'selecionada' : 'selecionadas'}; até ${LIMITE_DO_LOTE} por vez`;
    $('#remover-da-pon').disabled = p.removendo || !n;
    if (!p.removendo) atualizarComandos();
  };
  $('#remover-da-pon').onclick = removerDaPon;
  REDESENHAR.pon = desenharLinhas;
  $('#filtro-pon').oninput = () => { p.filtro = $('#filtro-pon').value; desenharLinhas(); };
  $$('[data-abrir]', tela).forEach(b => b.onclick = () => painelOnu(p.olt, b.dataset.abrir));
  desenharLinhas();
};

const ACOES = {
  reiniciar: { nome: 'Reiniciar', enviando: 'Enviando o reinício' },
  atualizar: { nome: 'Atualizar', enviando: 'Enviando a atualização' },
  remover: { nome: 'Remover', enviando: 'Removendo' },
};

async function executarAcao(acao, d) {
  const area = $('#acao');
  const botoes = $$('#botoes-acao button');
  const travar = valor => botoes.forEach(b => { b.disabled = valor || (b.dataset.acao !== 'remover' && !d.online); });
  travar(true);
  area.innerHTML = progresso(ACOES[acao].enviando);
  const r = await api(acao, d.olt, d.posicao, d.serial, true);
  if (r.erro) { area.innerHTML = mensagem(r.erro, true); travar(false); return; }
  if (acao === 'remover') {
    area.innerHTML = mensagem('ONU removida da OLT.') + semRegistro(r.ok.sem_registro);
    AO_REMOVER.forEach(funcao => funcao(d.olt, d.posicao));
    estado.esperando = null;
    if (area.isConnected) encerrarAcoes();
    return;
  }
  area.innerHTML = mensagem('Comando enviado. ONU em acompanhamento.') + semRegistro(r.ok.sem_registro);
  atualizarAcompanhamentos();
}

function encerrarAcoes() {
  $$('#botoes-acao button').forEach(b => { b.disabled = true; });
  $('#botoes-acao ~ [data-comandos]').hidden = true;
}

// ---------- painel: autorizar ----------

function origemDaVlan(s) {
  if (!s.vlan) return `${quantasOnus(s.onus_lidas)} para comparar na PON`;
  const outras = s.por_vlan.slice(1, 3).map(([vlan, n]) => `; ${vlan}: ${n}`).join('');
  return `lida na OLT: ${s.por_vlan[0][1]} de ${quantasOnus(s.onus_lidas)}${outras}`;
}

async function painelAutorizar(item) {
  const legenda = `${esc(item.olt)}, PON ${esc(item.pon)}${item.modelo ? `, ${esc(item.modelo)}` : ''}`;
  const painel = abrirPainel(`${topoDoPainel(`Autorizar <span class="mono">${copiavel(item.serial)}</span>`, legenda)}
    <div class="painel-corpo">${progresso('Lendo a PON')}</div>`);
  const abertura = aberturaDoPainel;
  const r = await api('sugerir', item.olt, item.pon, item.modelo || '', item.serial);
  if (painelMudou(abertura)) return;
  const corpo = $('.painel-corpo', painel);
  if (r.erro) { corpo.innerHTML = mensagem(r.erro, true); return; }
  const s = r.ok;
  if (!s.perfis.length) { corpo.innerHTML = mensagem('Nenhum perfil de autorização para esta família de OLT no arquivo do provedor.', true); return; }
  const huawei = item.familia === 'huawei-ma5800';
  corpo.innerHTML = `
    <section class="secao" id="ja-gravado">${progresso('Procurando o serial nas OLTs')}</section>
    <form id="form-autorizar" class="secao" autocomplete="off">
      <section class="secao"><h3>Tipo de ligação</h3>
        <div class="cartao opcoes">${s.perfis.map((p, i) => `
          <label class="opcao"><input type="radio" name="perfil" value="${i}" ${i === 0 ? 'checked' : ''}>
            <span>${esc(p.ligacao || p.nome)}</span>
            <span class="legenda">${esc(p.nome)}${i === 0 && p.sugerido ? (s.regra_do_modelo ? '; padrão cadastrado para este aparelho' : '; padrão cadastrado para esta OLT') : ''}</span>
          </label>`).join('')}
        </div>
      </section>
      <section class="secao"><h3>Dados</h3>
        <div class="barra topo">
          <label class="campo"><span>Número</span>
            <input class="largura-curta" name="numero" type="number" min="${huawei ? 0 : 1}" max="${huawei ? 127 : 128}" value="${s.numero ?? ''}" required>
            <span class="legenda">${s.numero === null ? 'PON cheia' : `primeiro livre; ${s.ocupadas} de ${s.limite} ocupados`}</span></label>
          <label class="campo" id="campo-vlan"><span>VLAN</span>
            <input class="largura-curta" name="vlan" type="number" min="1" max="4094" value="${s.vlan ?? ''}">
            <span class="legenda">${esc(origemDaVlan(s))}</span></label>
          <span id="campos-do-perfil" class="barra topo"></span>
        </div>
        <p class="legenda" id="vlan-fixa" hidden>VLAN fixa no perfil.</p>
      </section>
      <div class="barra"><button class="botao-destaque" id="autorizar-agora" disabled>Autorizar</button></div>
      <div id="resultado-autorizar" class="secao"></div>
      ${VER_COMANDOS}
    </form>`;

  const form = $('#form-autorizar');
  const escolhido = () => s.perfis[Number(form.perfil.value)];
  // Registro antigo do serial na mesma OLT impede a autorização até ser removido.
  let bloqueado = true;
  let enviada = false;
  const pedido = () => {
    const p = escolhido();
    const campos = Object.fromEntries(p.campos.map(c => [c, form[`campo-${c}`].value.trim()]));
    return [item.olt, item.pon, Number(form.numero.value), item.serial, p.nome, p.usa_vlan ? form.vlan.value : '', campos];
  };
  const faltaPreencher = () => {
    const p = escolhido();
    return !form.numero.value || (p.usa_vlan && !form.vlan.value) || p.campos.some(c => !form[`campo-${c}`].value.trim());
  };
  const atualizarComandos = ligarComandos($('[data-comandos]', form), async () => {
    if (faltaPreencher()) return { aviso: 'Há campos por preencher.' };
    const r = await api('autorizar', ...pedido(), false);
    return r.erro ? { aviso: r.erro } : r.ok.linhas.join('\n');
  });
  const pronto = () => {
    if (enviada) return;
    $('#autorizar-agora').disabled = bloqueado || faltaPreencher();
    $('#resultado-autorizar').innerHTML = '';
    atualizarComandos();
  };
  procurarRegistrosAntigos(item, valor => { bloqueado = valor; pronto(); });
  const desenharCampos = () => {
    const p = escolhido();
    $('#campo-vlan').hidden = !p.usa_vlan;
    $('#vlan-fixa').hidden = p.usa_vlan;
    const ordem = Object.keys(ROTULOS_DE_CAMPO);
    const campos = [...p.campos].sort((a, b) => (ordem.indexOf(a) + 1 || 99) - (ordem.indexOf(b) + 1 || 99));
    $('#campos-do-perfil').innerHTML = campos.map(c => `
      <label class="campo"><span>${esc(ROTULOS_DE_CAMPO[c] || c.replace(/_/g, ' '))}</span>
        <input class="largura-media" name="campo-${esc(c)}" ${c.includes('senha')
          ? 'type="text" spellcheck="false" pattern="[!#-:&lt;-&gt;@-~]{1,64}" title="Sem espaço, acento, aspas, ? ou ;"'
          : 'type="text" pattern="[\\w.@\\-]{1,64}" title="Letras, números e . - _ @"'} required></label>`).join('');
    // O nome gravado na OLT é o login PPPoE: acompanha o usuário até ser trocado à mão.
    const nome = form['campo-nome'];
    const usuario = form['campo-pppoe_usuario'];
    if (nome && usuario) {
      let acompanha = true;
      usuario.addEventListener('input', () => { if (acompanha) nome.value = usuario.value; });
      nome.addEventListener('input', () => { acompanha = !nome.value || nome.value === usuario.value; });
    }
    pronto();
  };
  form.oninput = pronto;
  $$('input[name="perfil"]', form).forEach(r => r.onchange = desenharCampos);
  desenharCampos();

  form.onsubmit = async evento => {
    evento.preventDefault();
    if (enviada || $('#autorizar-agora').disabled || !form.reportValidity()) return;
    const resultado = $('#resultado-autorizar');
    const dados = pedido();
    enviada = true;
    $$('input, button', form).forEach(e => { e.disabled = true; });
    resultado.innerHTML = progresso('Conferindo e enviando o perfil');
    const fim = await api('autorizar', ...dados, true);
    if (fim.erro) {
      if (!form.isConnected) return;
      enviada = false;
      $$('input', form).forEach(e => { e.disabled = false; });
      pronto();
      resultado.innerHTML = mensagem(fim.erro, true);
      return;
    }
    if (estado.esperando) {
      estado.esperando.onus = estado.esperando.onus.filter(o => !(o.olt === item.olt && o.serial === item.serial));
      if (estado.telaAtual === 'inicio') desenharEsperando();
    }
    atualizarAcompanhamentos();
    if (!form.isConnected) return;
    resultado.innerHTML = `${mensagem(`Autorizada em ${fim.ok.posicao}. ONU em acompanhamento.`)}${semRegistro(fim.ok.sem_registro)}
      <div class="barra"><button type="button" class="botao" id="ver-onu">Detalhes da ONU</button></div>`;
    $('#ver-onu').onclick = () => painelOnu(item.olt, fim.ok.posicao);
  };
}

// A ONU está esperando autorização num PON: qualquer posição gravada com o mesmo
// serial é registro antigo, que pode ser removido dali mesmo.
async function procurarRegistrosAntigos(item, bloquear) {
  const area = $('#ja-gravado');
  const r = await api('posicoes', item.serial);
  if (!area.isConnected) return;
  if (r.erro) {
    area.innerHTML = mensagem(`Busca do serial nas OLTs: ${r.erro}`, true);
    bloquear(false);
    return;
  }
  const achadas = r.ok.achadas.map(a => ({ ...a, situacao: '' }));
  const falhas = r.ok.falhas;
  if (!achadas.length && !falhas.length) { area.innerHTML = ''; area.hidden = true; bloquear(false); return; }
  area.innerHTML = `<div class="secao"></div>${achadas.length ? VER_COMANDOS : ''}`;
  const lista = $('.secao', area);
  const montar = comandosDeRemocao();
  const restantes = () => achadas.filter(a => a.situacao !== 'removida').map(({ olt, posicao }) => ({ olt, posicao, serial: item.serial }));
  const atualizarComandos = achadas.length ? ligarComandos($('[data-comandos]', area), () => montar(restantes())) : () => {};
  const desenhar = () => {
    const pendenteNaOlt = achadas.some(a => a.olt === item.olt && a.situacao !== 'removida');
    bloquear(pendenteNaOlt);
    lista.innerHTML = (achadas.length ? `<h3>Serial já gravado</h3>
      <p class="legenda">Registros antigos do mesmo serial; a ONU está esperando autorização em ${esc(item.olt)}, PON ${esc(item.pon)}.
        ${pendenteNaOlt ? 'Autorização bloqueada enquanto houver registro nesta OLT.' : ''}</p>
      <div class="cartao"><table><thead><tr><th>OLT</th><th>Posição</th><th>Estado</th><th>Resultado</th><th class="acao"></th></tr></thead><tbody>${achadas.map((a, i) => `
        <tr class="${a.situacao === 'removida' ? 'removida' : ''}"><td>${esc(a.olt)}</td>
        <td class="mono">${esc(a.posicao)}</td><td>${esc(estadoLegivel(a.estado))}</td>
        <td class="quebra ${a.erro ? 'critico' : ''}">${esc(a.situacao)}${a.semRegistro ? `<span class="critico">, não anotada no registro: ${esc(a.semRegistro)}</span>` : ''}</td>
        <td class="acao">${a.situacao === 'removida' ? '' : `<button class="botao" data-remover="${i}" ${a.situacao === 'removendo' ? 'disabled' : ''}>Remover</button>`}</td></tr>`).join('')}
      </tbody></table></div>` : '') + falhas.map(f => mensagem(`${f.olt}: ${f.erro}`, true)).join('');
    $$('[data-remover]', lista).forEach(b => b.onclick = async () => {
      const a = achadas[b.dataset.remover];
      Object.assign(a, { situacao: 'removendo', erro: false });
      desenhar();
      const fim = await api('remover', a.olt, a.posicao, item.serial, true);
      Object.assign(a, fim.erro ? { situacao: fim.erro, erro: true } : { situacao: 'removida', erro: false, semRegistro: fim.ok.sem_registro });
      if (!fim.erro) AO_REMOVER.forEach(f => f(a.olt, a.posicao));
      if (!area.isConnected) return;
      desenhar();
      atualizarComandos();
    });
  };
  desenhar();
}

// ---------- início ----------

TELAS.inicio = function () {
  const comAcoes = oltsComAcoes();
  tela.innerHTML = `
    <div class="pagina">
      <h1>Início</h1>
      <section class="secao">
        <form class="barra" id="form-busca" autocomplete="off">
          <label class="campo"><span>Serial, posição ou PON</span>
            <input id="busca" class="largura-serial mono" placeholder="ZTEGC0000005, 1/2/1:5 ou 1/2/1" spellcheck="false"></label>
          <label class="campo"><span>OLT</span><select id="busca-olt" disabled>${opcoesDeOlt(comAcoes)}</select></label>
          <button class="botao-destaque" id="buscar" disabled>Buscar</button>
        </form>
        <div id="resultado-busca"></div>
      </section>
      <section class="secao">
        <div class="cabecalho-secao"><h2>Esperando autorização</h2><div class="lado" id="esperando-lado"></div></div>
        <div class="cartao" id="esperando"></div>
      </section>
    </div>`;

  const campo = $('#busca');
  const tipoDaBusca = () => {
    const valor = campo.value.trim();
    if (POSICAO.test(valor)) return 'posicao';
    if (PON.test(valor)) return 'pon';
    return SERIAL.test(valor.replace(/-/g, '')) ? 'serial' : '';
  };
  campo.oninput = () => {
    const tipo = tipoDaBusca();
    $('#busca-olt').disabled = tipo !== 'posicao' && tipo !== 'pon';
    $('#buscar').disabled = !tipo;
    $('#buscar').textContent = { posicao: 'Abrir ONU', pon: 'Abrir PON' }[tipo] || 'Buscar';
  };
  $('#form-busca').onsubmit = async evento => {
    evento.preventDefault();
    const tipo = tipoDaBusca();
    if (tipo === 'posicao') { painelOnu($('#busca-olt').value, normalizarPosicao(campo.value)); return; }
    if (tipo === 'pon') { abrirPon($('#busca-olt').value, campo.value.trim().replace(/-/g, '/')); return; }
    estado.busca = { serial: campo.value.trim(), lendo: true };
    desenharBusca();
    const r = await api('buscar', estado.busca.serial);
    estado.busca = { serial: estado.busca.serial, resposta: r };
    if (estado.telaAtual === 'inicio') desenharBusca();
  };
  if (estado.busca) { campo.value = estado.busca.serial; campo.oninput(); desenharBusca(); }
  if (estado.esperando || estado.lendoEsperando) desenharEsperando(); else lerEsperando();
};

function desenharBusca() {
  const destino = $('#resultado-busca');
  if (!destino) return;
  const b = estado.busca;
  if (b.lendo) { destino.innerHTML = progresso('Procurando o serial nas OLTs', true); ligarCancelar(destino); return; }
  const r = b.resposta;
  if (r.cancelado) { destino.innerHTML = mensagem('Busca cancelada.'); return; }
  if (r.erro) { destino.innerHTML = mensagem(r.erro, true); return; }
  const { falhas } = r.ok;
  const achadas = ordenar('busca', r.ok.achadas);
  destino.innerHTML = (achadas.length ? `<div class="cartao"><table>
      <thead><tr>${titulo('busca', 'olt', 'OLT')}${titulo('busca', 'posicao', 'Posição')}${titulo('busca', 'serial', 'Serial')}
        ${titulo('busca', 'estado', 'Estado')}${titulo('busca', 'queda', 'Última queda')}<th class="acao"></th></tr></thead><tbody>${achadas.map((a, i) => `
      <tr><td>${esc(a.olt)}</td><td class="mono">${esc(a.posicao)}</td><td class="mono">${copiavel(a.serial)}</td>
      <td>${esc(estadoLegivel(a.estado))}</td><td>${ultimaQueda(a)}</td>
      <td class="acao"><button class="botao-sutil" data-i="${i}">Detalhes</button></td></tr>`).join('')}</tbody></table></div>`
    : mensagem(`${b.serial}: não autorizado nas OLTs lidas.`))
    + falhas.map(f => mensagem(`${f.olt}: ${f.erro}`, true)).join('');
  $$('[data-i]', destino).forEach(botao => botao.onclick = () => painelOnu(achadas[botao.dataset.i].olt, achadas[botao.dataset.i].posicao));
}

async function lerEsperando() {
  estado.lendoEsperando = true;
  desenharEsperando();
  const r = await api('esperando');
  estado.lendoEsperando = false;
  if (r.ok) { estado.esperando = r.ok; estado.lidoEm = new Date(); }
  else estado.esperando = { onus: [], falhas: [], aviso: r.cancelado ? 'Leitura cancelada.' : r.erro };
  if (estado.telaAtual === 'inicio') desenharEsperando();
}

function desenharEsperando() {
  const lado = $('#esperando-lado');
  const destino = $('#esperando');
  if (!lado) return;
  if (estado.lendoEsperando) {
    lado.innerHTML = progresso('Lendo as OLTs', true);
    ligarCancelar(lado);
    destino.innerHTML = '';
    destino.hidden = true;
    return;
  }
  destino.hidden = false;
  lado.innerHTML = `${estado.lidoEm ? `<span class="legenda">Lido às ${hora(estado.lidoEm)}</span>` : ''}
    <button class="botao" id="ler-esperando">Ler de novo</button>`;
  $('#ler-esperando').onclick = lerEsperando;
  const { falhas, aviso } = estado.esperando;
  const onus = ordenar('esperando', estado.esperando.onus);
  const semSenha = !oltsComAcoes(o => o.senha_guardada).length;
  destino.innerHTML = (onus.length ? `<div class="rolagem"><table>
      <thead><tr>${titulo('esperando', 'olt', 'OLT')}${titulo('esperando', 'pon', 'PON')}${titulo('esperando', 'modelo', 'Modelo')}
        ${titulo('esperando', 'serial', 'Serial')}<th class="acao"></th></tr></thead><tbody>${onus.map((o, i) => `
      <tr><td>${esc(o.olt)}</td><td class="mono">${esc(o.pon)}</td>
      <td>${o.modelo ? esc(o.modelo) : '<span class="fraco">não informado pela OLT</span>'}</td>
      <td class="mono">${copiavel(o.serial)}</td><td class="acao"><button class="botao" data-i="${i}">Autorizar</button></td></tr>`).join('')}
      </tbody></table></div>`
    : `<div class="vazio">${esc(aviso || (semSenha ? 'Nenhuma OLT com senha guardada.' : 'Nenhuma ONU esperando autorização.'))}</div>`)
    + falhas.map(f => `<div class="vazio critico">${esc(f.olt)}: ${esc(f.erro)}</div>`).join('');
  $$('[data-i]', destino).forEach(b => b.onclick = () => painelAutorizar(onus[b.dataset.i]));
}

// ---------- relatórios ----------

TELAS.relatorios = function () {
  const olts = oltsComAcoes();
  const atual = estado.relatorio || { tipo: 'repetidas', olt: olts[0]?.nome || '', dias: 30 };
  tela.innerHTML = `
    <div class="pagina">
      <h1>Relatórios</h1>
      <form class="barra" id="form-relatorio">
        <label class="campo"><span>Relatório</span><select name="tipo">${Object.entries(RELATORIOS).map(([valor, nome]) =>
          `<option value="${valor}" ${valor === atual.tipo ? 'selected' : ''}>${nome}</option>`).join('')}</select></label>
        <label class="campo"><span>OLT</span><select name="olt" ${olts.length ? '' : 'disabled'}>${opcoesDeOlt(olts, atual.olt)}</select></label>
        <label class="campo" id="campo-dias"><span>Há mais de (dias)</span><input class="largura-curta" name="dias" type="number" min="1" value="${atual.dias}"></label>
        <button class="botao-destaque" id="gerar" ${olts.length ? '' : 'disabled'}>Gerar</button>
      </form>
      <div id="relatorio-estado"></div>
      <details class="configuracao" id="tempo-real" ${estado.tempoReal.aberto ? 'open' : ''} ${estado.relatorio ? '' : 'hidden'}>
        <summary>Ver em tempo real</summary>
        <div class="tempo-real-pausa" hidden><span></span><button type="button" class="botao-sutil">Ir para o fim</button></div>
        <pre class="comandos"></pre></details>
      <section class="secao" id="relatorio"></section>
    </div>`;
  const form = $('#form-relatorio');
  const ajustar = () => { $('#campo-dias').hidden = form.tipo.value !== 'paradas'; };
  form.tipo.onchange = ajustar;
  ajustar();
  form.onsubmit = evento => {
    evento.preventDefault();
    gerarRelatorio(form.tipo.value, form.olt.value, Number(form.dias.value) || 30);
  };
  Object.assign(estado.tempoReal, { desde: 0, linhas: [], pausado: false });
  $('#tempo-real').ontoggle = () => {
    estado.tempoReal.aberto = $('#tempo-real').open;
    acompanharTempoReal();
  };
  $('#tempo-real pre').onscroll = () => {
    const visor = estado.tempoReal;
    const noFim = caixaNoFim($('#tempo-real pre'));
    if (!noFim && !visor.pausado) {
      visor.pausado = true;
      mostrarPausa(0);
    } else if (noFim && visor.pausado) {
      retomarTempoReal();
    }
  };
  $('#tempo-real .tempo-real-pausa button').onclick = retomarTempoReal;
  if (estado.relatorio?.lendo) desenharLendoRelatorio();
  else if (estado.relatorio?.dados) desenharRelatorio();
};

function caixaNoFim(caixa) {
  return caixa.scrollHeight - caixa.scrollTop - caixa.clientHeight < 24;
}

function mostrarPausa(novas, perdidas = false) {
  const aviso = $('#tempo-real .tempo-real-pausa');
  if (!aviso) return;
  aviso.hidden = !estado.tempoReal.pausado;
  $('span', aviso).textContent = perdidas
    ? `Pausado; mais de ${LINHAS_DO_VISOR.toLocaleString('pt-BR')} linhas novas, as mais antigas não ficam guardadas.`
    : `Pausado; ${novas.toLocaleString('pt-BR')} ${novas === 1 ? 'linha nova' : 'linhas novas'}.`;
}

// Uma leitura por vez: duas ao mesmo tempo, com o mesmo ponto de partida, repetiriam linhas.
function lerTempoReal() {
  const visor = estado.tempoReal;
  visor.leitura = (visor.leitura || Promise.resolve()).then(atualizarTempoReal, atualizarTempoReal);
  return visor.leitura;
}

async function atualizarTempoReal() {
  const caixa = $('#tempo-real pre');
  const visor = estado.tempoReal;
  if (!caixa) return;
  const selecao = getSelection();
  // Com a caixa parada (lendo mais acima ou selecionando), o texto não muda: só conta o que chegou.
  const parada = visor.pausado || (!selecao.isCollapsed && caixa.contains(selecao.anchorNode));
  const r = await window.pywebview.api.tempo_real(visor.desde);
  if (!caixa.isConnected) return;
  if (parada) {
    mostrarPausa(r.ate - visor.desde, r.reiniciar);
    return;
  }
  if (!r.linhas.length && !r.reiniciar) return;
  const noFim = r.reiniciar || caixaNoFim(caixa);
  visor.linhas = (r.reiniciar ? r.linhas : visor.linhas.concat(r.linhas)).slice(-LINHAS_DO_VISOR);
  visor.desde = r.ate;
  caixa.textContent = visor.linhas.join('\n');
  if (noFim) caixa.scrollTop = caixa.scrollHeight;
}

async function retomarTempoReal() {
  const visor = estado.tempoReal;
  visor.pausado = false;
  mostrarPausa(0);
  await lerTempoReal();
  const caixa = $('#tempo-real pre');
  if (caixa && !visor.pausado) caixa.scrollTop = caixa.scrollHeight;
}

async function acompanharTempoReal() {
  const visor = estado.tempoReal;
  if (visor.lendo) return;
  visor.lendo = true;
  let continua = true;
  while (continua && $('#tempo-real')?.open) {
    // A última leitura vem depois do fim do relatório, para não perder o final.
    continua = !!estado.relatorio?.lendo;
    await lerTempoReal();
    if (continua) await new Promise(pronto => setTimeout(pronto, 500));
  }
  visor.lendo = false;
}

function desenharLendoRelatorio() {
  const destino = $('#relatorio-estado');
  if (!destino) return;
  destino.innerHTML = progresso(`Lendo ${estado.relatorio.olt}`, true);
  ligarCancelar(destino);
  $('#gerar').disabled = true;
  $('#relatorio').innerHTML = '';
  $('#tempo-real').hidden = false;
  estado.tempoReal.pausado = false;
  mostrarPausa(0);
  acompanharTempoReal();
}

async function gerarRelatorio(tipo, nomeOlt, dias) {
  estado.relatorio = { tipo, olt: nomeOlt, dias, lendo: true };
  desenharLendoRelatorio();
  const r = tipo === 'paradas' ? await api('paradas', nomeOlt, dias) : await api(tipo, nomeOlt);
  const relatorio = estado.relatorio;
  relatorio.lendo = false;
  if (r.ok) {
    relatorio.parcial = r.ok.parcial;
    relatorio.dados = { repetidas: r.ok.grupos, ocupacao: r.ok.pons, paradas: r.ok }[tipo];
    relatorio.marcadas = new Set(tipo === 'repetidas' ? r.ok.grupos.flatMap(g => g.copias.filter(c => c.remover).map(c => c.posicao)) : []);
    relatorio.removidas = new Set();
    relatorio.erros = {};
    relatorio.filtro = '';
  }
  if (estado.telaAtual !== 'relatorios') return;
  $('#gerar').disabled = false;
  $('#relatorio-estado').innerHTML = r.cancelado ? mensagem('Relatório cancelado.') : r.erro ? mensagem(r.erro, true) : '';
  if (r.ok) desenharRelatorio();
}

function linhasDoRelatorio() {
  const rel = estado.relatorio;
  const filtro = (rel.filtro || '').toLowerCase();
  const passa = (...textos) => !filtro || textos.some(t => String(t).toLowerCase().includes(filtro));
  if (rel.tipo === 'repetidas') {
    return ordenar('repetidas', rel.dados.filter(g => passa(g.serial, ...g.copias.map(c => c.posicao))))
      .flatMap(g => g.copias.map((c, i) => ({ ...c, serial: g.serial, situacao: g.situacao, primeira: i === 0, ultima: i === g.copias.length - 1 })));
  }
  // Sem data de queda, o tempo fora do ar não é conhecido: essas ficam num grupo à parte, no fim.
  const visiveis = rel.dados.onus.filter(o => passa(o.serial, o.posicao));
  return [...ordenar('paradas', visiveis.filter(o => o.ultima_queda)), ...ordenar('paradas', visiveis.filter(o => !o.ultima_queda))];
}

function desenharRelatorio() {
  const rel = estado.relatorio;
  const destino = $('#relatorio');
  if (rel.parcial) {
    $('#relatorio-estado').innerHTML = mensagem(
      `Relatório parcial: ${rel.parcial.lidas} de ${rel.parcial.total} ${rel.parcial.assunto} lidas.`);
  }
  if (rel.tipo === 'ocupacao') {
    destino.innerHTML = `<div class="cabecalho-secao"><h2>${esc(RELATORIOS.ocupacao)}, ${esc(rel.olt)}</h2>
        <span class="legenda">${rel.dados.length} ${rel.dados.length === 1 ? 'PON' : 'PONs'} com ONU</span></div>
      <div class="cartao rolagem"><table><thead><tr>${titulo('ocupacao', 'pon', 'PON')}${titulo('ocupacao', 'onus', 'ONUs')}
        ${titulo('ocupacao', 'ocupacao', 'Ocupação')}</tr></thead><tbody>${ordenar('ocupacao', rel.dados).map(p => `
        <tr><td><button class="link mono" data-pon="${esc(p.pon)}">${esc(p.pon)}</button></td><td>${p.ocupadas} de ${p.limite}</td>
        <td><div class="medidor ${p.ocupadas / p.limite > .9 ? 'alto' : ''}"><span style="width:${p.ocupadas / p.limite * 100}%"></span></div></td></tr>`).join('')}
      </tbody></table></div>`;
    $$('[data-pon]', destino).forEach(b => b.onclick = () => abrirPon(rel.olt, b.dataset.pon));
    return;
  }
  const repetidas = rel.tipo === 'repetidas';
  const coluna = (chave, rotulo) => titulo(rel.tipo, chave, rotulo);
  const semData = repetidas ? 0 : rel.dados.onus.filter(o => !o.ultima_queda).length;
  const total = repetidas ? `${rel.dados.length} ${rel.dados.length === 1 ? 'serial' : 'seriais'}, ${rel.dados.reduce((n, g) => n + g.copias.length, 0)} cópias`
    : `${quantasOnus(rel.dados.onus.length - semData)} há mais de ${rel.dias} dias; ${semData} sem data de queda na OLT`;
  destino.innerHTML = `
    <div class="cabecalho-secao">
      <div><h2>${esc(RELATORIOS[rel.tipo])}, ${esc(rel.olt)}</h2><span class="legenda">${total}</span></div>
      <div class="lado">
        <input id="filtro" class="largura-media" placeholder="Filtrar" value="${esc(rel.filtro)}" spellcheck="false">
        <span class="legenda" id="marcadas"></span>
        <button class="botao-destaque" id="remover-marcadas">Remover selecionadas</button>
      </div>
    </div>
    <div id="relatorio-acao" class="secao"></div>
    ${VER_COMANDOS}
    <div class="cartao rolagem"><table>
      <thead><tr><th class="selecao"></th>${repetidas ? coluna('serial', 'Serial') : ''}${coluna('posicao', 'Posição')}
        ${repetidas ? '' : coluna('serial', 'Serial')}${coluna('estado', 'Estado')}${coluna('queda', 'Última queda')}
        ${repetidas ? coluna('situacao', 'Situação') : ''}${coluna('resultado', 'Resultado')}</tr></thead>
      <tbody id="linhas-relatorio"></tbody></table></div>`;
  $('#filtro').oninput = () => { rel.filtro = $('#filtro').value; desenharLinhasDoRelatorio(); };
  $('#remover-marcadas').onclick = removerMarcadas;
  const montar = comandosDeRemocao();
  atualizarComandosDoRelatorio = ligarComandos($('[data-comandos]', destino), () => montar(proximasMarcadas()));
  desenharLinhasDoRelatorio();
}

let atualizarComandosDoRelatorio = () => {};

function desenharLinhasDoRelatorio() {
  if (!$('#linhas-relatorio')) return;
  const rel = estado.relatorio;
  const repetidas = rel.tipo === 'repetidas';
  const linhas = linhasDoRelatorio();
  const semData = repetidas ? 0 : linhas.filter(l => !l.ultima_queda).length;
  $('#linhas-relatorio').innerHTML = linhas.map((l, i) => {
    const removida = rel.removidas.has(l.posicao);
    const classes = [removida ? 'removida' : '', repetidas && !l.ultima ? 'dentro' : ''].join(' ');
    const queda = l.ultima_queda || (repetidas ? '' : '<span class="fraco">sem registro na OLT</span>');
    const grupo = !repetidas && !l.ultima_queda && (i === 0 || linhas[i - 1].ultima_queda)
      ? `<tr class="grupo"><td colspan="8">Sem data de queda na OLT (${semData}): o tempo fora do ar não é conhecido</td></tr>` : '';
    return `${grupo}<tr class="${classes}">
      <td class="selecao"><input type="checkbox" data-posicao="${esc(l.posicao)}" ${rel.marcadas.has(l.posicao) ? 'checked' : ''} ${removida ? 'disabled' : ''}
        aria-label="Selecionar ${esc(l.posicao)}"></td>
      ${repetidas ? `<td class="mono">${l.primeira ? copiavel(l.serial, l.posicao) : ''}</td>` : ''}
      <td><button class="link mono" data-abrir="${esc(l.posicao)}">${esc(l.posicao)}</button></td>
      ${repetidas ? '' : `<td class="mono">${copiavel(l.serial, l.posicao)}</td>`}
      <td>${esc(estadoLegivel(l.estado))}</td><td>${queda}</td>
      ${repetidas ? `<td class="${l.situacao !== 'uma online' ? 'atencao' : ''}">${l.primeira ? esc(l.situacao) : ''}</td>` : ''}
      <td>${removida ? 'removida' : rel.erros[l.posicao] ? `<span class="critico">${esc(rel.erros[l.posicao])}</span>` : ''}</td></tr>`;
  }).join('') || `<tr><td colspan="8" class="vazio">Nada encontrado.</td></tr>`;
  $$('#linhas-relatorio [data-posicao]').forEach(c => c.onchange = () => {
    if (c.checked) rel.marcadas.add(c.dataset.posicao); else rel.marcadas.delete(c.dataset.posicao);
    contarMarcadas();
  });
  $$('#linhas-relatorio [data-abrir]').forEach(b => b.onclick = () => painelOnu(rel.olt, b.dataset.abrir));
  contarMarcadas();
}

function contarMarcadas() {
  const n = estado.relatorio.marcadas.size;
  $('#marcadas').textContent = `${n} ${n === 1 ? 'selecionada' : 'selecionadas'}; até ${LIMITE_DO_LOTE} por vez`;
  $('#remover-marcadas').disabled = estado.relatorio.removendo || !proximasMarcadas().length;
  if (!estado.relatorio.removendo) atualizarComandosDoRelatorio();
}

function proximasMarcadas() {
  const rel = estado.relatorio;
  const serialDe = posicao => rel.tipo === 'repetidas'
    ? rel.dados.find(g => g.copias.some(c => c.posicao === posicao)).serial
    : rel.dados.onus.find(o => o.posicao === posicao).serial;
  return linhasDoRelatorio().map(l => l.posicao).filter(p => rel.marcadas.has(p)).slice(0, LIMITE_DO_LOTE)
    .map(posicao => ({ olt: rel.olt, posicao, serial: serialDe(posicao) }));
}

async function removerMarcadas() {
  const rel = estado.relatorio;
  const itens = proximasMarcadas();
  rel.removendo = true;
  contarMarcadas();
  $('#relatorio-acao').innerHTML = progresso(`Removendo ${quantasOnus(itens.length)}`);
  const fim = await api('remover_lote', itens, true);
  rel.removendo = false;
  if (fim.ok) {
    fim.ok.forEach(i => {
      rel.marcadas.delete(i.posicao);
      if (i.erro) rel.erros[i.posicao] = i.erro; else rel.removidas.add(i.posicao);
    });
    estado.esperando = null;
  }
  if (estado.relatorio !== rel || !$('#relatorio-acao')) return;
  desenharLinhasDoRelatorio();
  $('#relatorio-acao').innerHTML = fim.erro ? mensagem(fim.erro, true) : resultadoDaRemocao(fim.ok);
}

AO_REMOVER.push((nomeOlt, posicao) => {
  const rel = estado.relatorio;
  if (rel?.dados && rel.olt === nomeOlt && rel.removidas) {
    rel.removidas.add(posicao);
    rel.marcadas.delete(posicao);
    if (estado.telaAtual === 'relatorios') desenharLinhasDoRelatorio();
  }
});

// ---------- registro ----------

TELAS.registro = function () {
  const hoje = new Date();
  const semana = new Date(hoje.getTime() - 6 * 86400000);
  estado.registro = estado.registro || { de: diaIso(semana), ate: diaIso(hoje), olt: '', texto: '', pagina: 1 };
  const f = estado.registro;
  tela.innerHTML = `
    <div class="pagina">
      <h1>Registro</h1>
      <form class="barra" id="form-registro">
        <label class="campo"><span>De</span><input type="date" name="de" value="${f.de}"></label>
        <label class="campo"><span>Até</span><input type="date" name="ate" value="${f.ate}"></label>
        <label class="campo"><span>OLT</span><select name="olt"><option value="">Todas</option>${opcoesDeOlt(estado.olts, f.olt)}</select></label>
        <label class="campo"><span>Serial ou posição</span><input class="largura-media mono" name="texto" value="${esc(f.texto)}" spellcheck="false"></label>
        <button class="botao-destaque">Buscar</button>
      </form>
      <div class="cartao"><table>
        <thead><tr><th>Data</th><th>OLT</th><th>Alteração</th></tr></thead><tbody id="linhas-registro"></tbody></table></div>
      <div class="barra centro" id="paginas"></div>
    </div>`;
  const form = $('#form-registro');
  form.onsubmit = evento => {
    evento.preventDefault();
    Object.assign(f, { de: form.de.value, ate: form.ate.value, olt: form.olt.value, texto: form.texto.value.trim(), pagina: 1 });
    lerRegistro();
  };
  lerRegistro();
};

async function lerRegistro() {
  const f = estado.registro;
  $('#linhas-registro').innerHTML = `<tr><td colspan="3">${progresso('Lendo o registro')}</td></tr>`;
  const r = await api('registro', f.de, f.ate, f.olt, f.texto, f.pagina);
  if (estado.telaAtual !== 'registro') return;
  if (r.erro) { $('#linhas-registro').innerHTML = `<tr><td colspan="3" class="critico">${esc(r.erro)}</td></tr>`; return; }
  const { entradas, total, pagina, paginas, por_pagina: porPagina } = r.ok;
  f.pagina = pagina;
  $('#linhas-registro').innerHTML = entradas.map((e, i) => `
    <tr data-i="${i}"><td>${esc(e.data)}</td><td>${esc(e.olt)}</td><td class="quebra">${esc(e.acao)}</td></tr>`).join('')
    || '<tr><td colspan="3" class="vazio">Nenhuma alteração no período.</td></tr>';
  $$('#linhas-registro tr[data-i]').forEach(linha => linha.onclick = () => {
    const aberta = linha.nextElementSibling?.classList.contains('linha-detalhe');
    if (aberta) { linha.nextElementSibling.remove(); return; }
    linha.insertAdjacentHTML('afterend', `<tr class="linha-detalhe"><td colspan="3"><pre class="comandos">${esc(entradas[linha.dataset.i].texto)}</pre></td></tr>`);
  });
  const primeira = total ? (pagina - 1) * porPagina + 1 : 0;
  $('#paginas').innerHTML = `<span class="legenda">${primeira}–${Math.min(pagina * porPagina, total)} de ${total}</span>
    <button class="botao" id="anterior" ${pagina <= 1 ? 'disabled' : ''}>Anterior</button>
    <button class="botao" id="proxima" ${pagina >= paginas ? 'disabled' : ''}>Próxima</button>`;
  $('#anterior').onclick = () => { f.pagina -= 1; lerRegistro(); };
  $('#proxima').onclick = () => { f.pagina += 1; lerRegistro(); };
}

// ---------- OLT ----------

TELAS.olt = function (nome) {
  const olt = estado.olts.find(o => o.nome === nome);
  tela.innerHTML = `
    <div class="pagina">
      <h1>${esc(olt.nome)}</h1>
      <dl class="fatos">
        <dt>Modelo</dt><dd>${esc(olt.descricao)}</dd>
        <dt>Endereço</dt><dd class="mono">${esc(olt.ip)}</dd>
        <dt>Situação</dt><dd id="situacao-olt" data-olt="${esc(olt.nome)}">${situacaoDaOlt(olt, '')}</dd>
        ${olt.tem_acoes ? `<dt>Senha</dt><dd id="senha-olt">${olt.senha_guardada ? 'guardada neste computador' : 'não guardada'}</dd>` : ''}
      </dl>
      ${olt.tem_acoes ? `
      <section class="secao"><h2>${olt.senha_guardada ? 'Trocar senha' : 'Guardar senha'}</h2>
        <form class="barra" id="form-olt" autocomplete="off">
          <label class="campo"><span>Senha de acesso</span><input type="password" name="senha" required></label>
          <label class="campo"><span>Senha do modo privilegiado</span><input type="password" name="privilegiada"></label>
          <button class="botao-destaque" disabled>Conferir e guardar</button>
        </form>
        <div id="resultado-olt"></div>
      </section>` : ''}
    </div>`;
  const form = $('#form-olt');
  if (!form) return;
  form.senha.oninput = () => { $('button', form).disabled = !form.senha.value; };
  form.onsubmit = async evento => {
    evento.preventDefault();
    $('button', form).disabled = true;
    $('#resultado-olt').innerHTML = progresso('Conferindo na OLT');
    const r = await window.pywebview.api.guardar_senha(nome, form.senha.value, form.privilegiada.value || null);
    if (r.erro) {
      $('#resultado-olt').innerHTML = mensagem(r.senha?.tipo === 'privilegiado' ? 'A OLT pediu a senha do modo privilegiado.' : r.erro, true);
      $('button', form).disabled = false;
      return;
    }
    form.reset();
    await carregarOlts();
    $('#senha-olt').textContent = 'guardada neste computador';
    $('#resultado-olt').innerHTML = mensagem('Senha conferida na OLT e guardada.');
  };
};

// ---------- começo ----------

function telaSemProvedor(r) {
  tela.innerHTML = `
    <div class="pagina">
      <h1>Arquivo do provedor</h1>
      ${mensagem(r.erro, true)}
      <dl class="fatos">
        <dt>Local esperado</dt><dd class="mono">${esc(r.arquivo)}</dd>
        <dt>Modelo</dt><dd class="mono">provedor.exemplo.json</dd>
      </dl>
      <div class="barra"><button class="botao" id="abrir-pasta">Abrir a pasta</button></div>
    </div>`;
  $('#abrir-pasta').onclick = () => window.pywebview.api.abrir_pasta();
}

window.addEventListener('pywebviewready', async () => {
  const r = await carregarOlts();
  if (r.erro) { telaSemProvedor(r); return; }
  mostrar('inicio');
  atualizarAlcance();
  setInterval(atualizarAlcance, 60000);
  atualizarAcompanhamentos();
  setInterval(atualizarAcompanhamentos, 2000);
});

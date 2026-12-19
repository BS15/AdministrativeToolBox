// Interface do reinf-sender. Só fala com o próprio programa (127.0.0.1); todo texto
// vindo de arquivos ou da Receita é inserido com textContent (nunca innerHTML).
"use strict";

const $ = (id) => document.getElementById(id);

// Chave de API entregue pelo link de entrada no fragmento da URL (/#chave). Fica no
// sessionStorage desta aba, que é isolado pela origem exata (inclui a porta), ao
// contrário do cookie. O fragmento é apagado da barra de endereço em seguida.
const CHAVE_SESSAO = "reinf-sender-chave";
if (location.hash.length > 1) {
  sessionStorage.setItem(CHAVE_SESSAO, location.hash.slice(1));
  history.replaceState(null, "", location.pathname);
}

function el(tag, texto, classe) {
  const e = document.createElement(tag);
  if (texto !== undefined && texto !== null) e.textContent = String(texto);
  if (classe) e.className = classe;
  return e;
}

function aviso(texto) {
  const a = $("aviso");
  a.textContent = texto;
  a.hidden = false;
  clearTimeout(aviso.t);
  aviso.t = setTimeout(() => { a.hidden = true; }, 6000);
}

async function api(caminho, dados, metodo = "POST") {
  const opcoes = { method: metodo, credentials: "same-origin", headers: { "X-Reinf-Sender": sessionStorage.getItem(CHAVE_SESSAO) || "" } };
  if (metodo === "POST") {
    opcoes.headers["Content-Type"] = "application/json";
    opcoes.body = JSON.stringify(dados || {});
  }
  const resposta = await fetch(caminho, opcoes);
  let corpo = {};
  try { corpo = await resposta.json(); } catch (_) { /* sem corpo */ }
  if (!resposta.ok) throw new Error(corpo.erro || `Erro HTTP ${resposta.status}`);
  return corpo;
}

function base64DeArquivo(arquivo) {
  return new Promise((resolve, reject) => {
    const leitor = new FileReader();
    leitor.onload = () => resolve(String(leitor.result).split(",", 2)[1] || "");
    leitor.onerror = () => reject(new Error("Não foi possível ler o arquivo."));
    leitor.readAsDataURL(arquivo);
  });
}

// "S" = simulação (Receita simulada dentro do programa); 1 = produção; 2 = produção restrita.
function ambiente() {
  const valor = document.querySelector("input[name=ambiente]:checked").value;
  return valor === "S" ? "S" : Number(valor);
}

function simulacao() { return ambiente() === "S"; }

async function ocupado(botao, acao) {
  const botoes = document.querySelectorAll("button");
  botoes.forEach((b) => { b.disabled = true; });
  try { await acao(); } catch (e) { aviso(e.message); } finally {
    botoes.forEach((b) => { b.disabled = false; });
    atualizarEnviar();
  }
}

function mostrar(caixa, conteudo, tipo) {
  const c = $(caixa);
  c.replaceChildren();
  if (typeof conteudo === "string") c.textContent = conteudo; else c.append(conteudo);
  c.className = "resultado" + (tipo ? " " + tipo : "");
  c.hidden = false;
}

// ------------------------------------------------------------ certificado
function mostrarCertificado(cert) {
  $("cert-carregar").hidden = !!cert;
  $("cert-info").hidden = !cert;
  const dl = $("cert-dados");
  dl.replaceChildren();
  if (!cert) return;
  if (cert.teste) {
    const selo = el("span", "CERTIFICADO DE TESTE: só serve no modo simulação", "selo-teste");
    dl.append(el("dt", ""), el("dd"));
    dl.lastChild.append(selo);
  }
  const linhas = [
    ["Titular", cert.titular], ["CNPJ", cert.cnpj || "-"], ["CPF", cert.cpf || "-"],
    ["Emissor", cert.emissor], ["Válido até", new Date(cert.valido_ate).toLocaleString("pt-BR")],
  ];
  for (const [rotulo, valor] of linhas) { dl.append(el("dt", rotulo), el("dd", valor)); }
}

async function carregarCertificado() {
  const arquivo = $("cert-arquivo").files[0];
  if (!arquivo) throw new Error("Escolha o arquivo .pfx.");
  const pfx = await base64DeArquivo(arquivo);
  const r = await api("/api/certificado", { pfx, senha: $("cert-senha").value });
  $("cert-senha").value = "";
  $("cert-arquivo").value = "";
  mostrarCertificado(r.certificado);
}

// --------------------------------------------------------------- conexão
async function testar() {
  try {
    const r = await api("/api/testar", { ambiente: ambiente(), nr_insc: $("nr-insc").value.trim() });
    const quem = r.simulacao ? "a Receita SIMULADA (sem internet)" : "a Receita";
    mostrar("res-testar", `Conexão OK com ${r.url}: ${quem} respondeu HTTP ${r.status_http} (certificado aceito).\n\n${r.corpo || ""}`, "ok");
  } catch (e) {
    mostrar("res-testar", e.message, "erro");
    throw e;
  }
}

// ---------------------------------------------------------------- eventos
async function dadosZip() {
  const arquivo = $("zip-arquivo").files[0];
  if (!arquivo) throw new Error("Escolha o ZIP gerado pelo efd-reinf.html.");
  return {
    nome: arquivo.name, zip: await base64DeArquivo(arquivo), tudo: $("zip-tudo").checked, ambiente: ambiente(),
    retificar: $("zip-retificar").checked, fechar_com_rejeicoes: $("zip-fechar-rejeicoes").checked,
  };
}

function tabelaValidacao(r) {
  const frag = document.createDocumentFragment();
  if (r.aviso) frag.append(el("p", r.aviso));
  const tabela = el("table");
  tabela.append(el("thead"));
  const cab = el("tr");
  ["", "Evento", "Id", "Arquivo / erro"].forEach((t) => cab.append(el("th", t)));
  tabela.tHead.append(cab);
  const corpo = el("tbody");
  for (const item of r.eventos) {
    const linha = el("tr");
    linha.append(el("td", item.ok ? "OK" : "ERRO", item.ok ? "st-ACEITO" : "st-REJEITADO"), el("td", item.tipo),
      el("td", item.id_evento), el("td", item.ok ? item.origem : item.erro));
    corpo.append(linha);
  }
  tabela.append(corpo);
  frag.append(tabela);
  const erros = r.eventos.filter((i) => !i.ok).length;
  frag.append(el("p", `${r.eventos.length - erros} de ${r.eventos.length} eventos prontos. Nada foi enviado.`));
  return frag;
}

// ------------------------------------------------------ conferência de valores
// O botão Enviar só libera depois de validar este ZIP com estas opções e marcar "Conferi".
// Mudar o arquivo, uma opção ou o ambiente exige validar de novo.
const conferencia = { validado: false, temValores: false };

const FORMATO_BRL = new Intl.NumberFormat("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
function brl(valor) { return FORMATO_BRL.format(Number(valor || 0)); }

function formatarPeriodo(per) { return /^\d{4}-\d{2}$/.test(per || "") ? `${per.slice(5)}/${per.slice(0, 4)}` : (per || "-"); }

function formatarInscricao(n) {
  const d = String(n || "");
  if (d.length === 14) return d.replace(/^(\d{2})(\d{3})(\d{3})(\d{4})(\d{2})$/, "$1.$2.$3/$4-$5");
  if (d.length === 11) return d.replace(/^(\d{3})(\d{3})(\d{3})(\d{2})$/, "$1.$2.$3-$4");
  if (d.length === 8) return d.replace(/^(\d{2})(\d{3})(\d{3})$/, "$1.$2.$3");
  return d || "-";
}

const NOMES_TIPO = { "R-2010": "R-2010 · INSS retido de serviços tomados", "R-4020": "R-4020 · Pagamentos a pessoa jurídica",
  "R-4010": "R-4010 · Pagamentos a pessoa física" };

// Só as colunas com algum valor diferente de zero no tipo (as demais ficariam vazias).
function colunasUsadas(campos, linhas) {
  return campos.filter((c) => linhas.some((l) => Number(l.valores[c.campo] || 0) !== 0));
}

// Uma tabela por tipo de evento: uma linha por beneficiário e a linha de total por período.
// extras(linha) devolve células a mais no fim (ex.: recibo no comprovante).
function tabelasDeValores(dados, opcoes = {}) {
  const frag = document.createDocumentFragment();
  for (const tipo of Object.keys(dados.campos)) {
    const linhas = dados.eventos.filter((e) => e.tipo === tipo);
    if (!linhas.length) continue;
    const totais = dados.totais.filter((t) => t.tipo === tipo);
    let colunas = colunasUsadas(dados.campos[tipo], [...linhas, ...totais]);
    if (!colunas.length) colunas = dados.campos[tipo].slice(0, 1);
    frag.append(el("h4", NOMES_TIPO[tipo] || tipo));
    const tabela = el("table", null, "valores");
    tabela.append(el("thead"));
    const cab = el("tr");
    ["Beneficiário", "Período", ...colunas.map((c) => c.rotulo), ...(opcoes.cabecalhosExtras || [])].forEach((t, i) => {
      cab.append(el("th", t, i >= 2 && i < 2 + colunas.length ? "num" : ""));
    });
    tabela.tHead.append(cab);
    const corpo = el("tbody");
    for (const l of linhas) {
      const tr = el("tr", null, l.avisos && l.avisos.length ? "com-aviso" : "");
      const quem = el("td");
      quem.append(el("div", formatarInscricao(l.beneficiario)));
      if (l.nome) quem.append(el("div", l.nome, "nota"));
      if (l.retificacao) quem.append(el("div", "retificação", "selo-retif"));
      for (const a of l.avisos || []) quem.append(el("div", "Atenção: " + a, "aviso-valor"));
      tr.append(quem, el("td", formatarPeriodo(l.per_apur)));
      colunas.forEach((c) => tr.append(el("td", brl(l.valores[c.campo]), "num")));
      (opcoes.extras ? opcoes.extras(l) : []).forEach((td) => tr.append(td));
      corpo.append(tr);
    }
    tabela.append(corpo);
    const rodape = el("tfoot");
    for (const t of totais) {
      const tr = el("tr");
      tr.append(el("td", `Total (${t.eventos} evento${t.eventos === 1 ? "" : "s"})`), el("td", formatarPeriodo(t.per_apur)));
      colunas.forEach((c) => tr.append(el("td", brl(t.valores[c.campo]), "num")));
      (opcoes.cabecalhosExtras || []).forEach(() => tr.append(el("td")));
      rodape.append(tr);
    }
    tabela.append(rodape);
    frag.append(tabela);
  }
  return frag;
}

function mostrarConferencia(valores) {
  const caixa = $("conferencia-tabelas");
  caixa.replaceChildren();
  conferencia.temValores = valores.eventos.length > 0;
  if (!conferencia.temValores) {
    caixa.append(el("p", "Esta etapa não declara valores (tabela do contribuinte ou fechamento). Pode enviar depois de validar."));
  } else {
    if (valores.avisos) {
      caixa.append(el("p", `${valores.avisos} ponto(s) de atenção marcados abaixo. Confira antes de enviar.`, "aviso-valor"));
    }
    caixa.append(tabelasDeValores(valores));
  }
  $("conferi").checked = false;
  $("conferi").parentElement.hidden = !conferencia.temValores;
  $("conferencia").hidden = false;
}

function invalidarConferencia() {
  conferencia.validado = false;
  $("conferencia").hidden = true;
  $("conferi").checked = false;
  atualizarEnviar();
}

function atualizarEnviar() {
  const pronto = conferencia.validado && (!conferencia.temValores || $("conferi").checked);
  $("btn-enviar").disabled = !pronto;
  $("nota-enviar").textContent = !conferencia.validado ? "Valide o ZIP e confira os valores antes de enviar."
    : pronto ? "Valores conferidos. Pode enviar." : "Marque \"Conferi os valores\" para liberar o envio.";
}

async function validar() {
  invalidarConferencia();
  try {
    const r = await api("/api/validar", await dadosZip());
    const tudoOk = r.eventos.every((i) => i.ok);
    mostrar("res-eventos", tabelaValidacao(r), tudoOk ? "ok" : "erro");
    mostrarConferencia(r.valores);
    conferencia.validado = tudoOk;
  } catch (e) { mostrar("res-eventos", e.message, "erro"); throw e; }
}

async function enviar() {
  const dados = await dadosZip();
  dados.confirmacao = $("confirmacao").value;
  const destino = dados.ambiente === "S" ? "a Receita SIMULADA (nada sai deste computador)"
    : dados.ambiente === 1 ? "PRODUÇÃO (declaração real)" : "produção restrita (testes)";
  if (!window.confirm(`Enviar os eventos para ${destino}?`)) return;
  try {
    pararAcompanhamento();
    $("sec-comprovante").hidden = true;
    const r = await api("/api/enviar", dados);
    const texto = (r.aviso ? r.aviso + "\n\n" : "") + r.lotes.map((l) =>
      `Lote ${l.id}: ${l.status}  protocolo ${l.protocolo || "-"}  ${l.descricao || ""}`).join("\n") +
      (r.simulacao ? "\n\nSimulação: consulte em alguns segundos para ver os recibos fictícios."
        : "\n\nConsulte em alguns minutos para obter os recibos.");
    mostrar("res-eventos", texto, r.lotes.every((l) => l.status === "EM_PROCESSAMENTO") ? "ok" : "erro");
    $("confirmacao").value = "";
    invalidarConferencia();
    await listarLotes();
    const emProcessamento = r.lotes.filter((l) => l.status === "EM_PROCESSAMENTO").map((l) => l.id);
    if (emProcessamento.length) acompanhar(emProcessamento, dados.ambiente);
  } catch (e) { mostrar("res-eventos", e.message, "erro"); throw e; }
}

// ------------------------------------------- acompanhamento e comprovante
// Depois do envio a página consulta sozinha até a Receita processar os lotes e então abre o
// comprovante aqui mesmo (nenhuma janela nova, nenhum arquivo gravado: imprimir ou salvar em
// PDF fica com o diálogo do navegador).
const INTERVALO_CONSULTA = { S: 4000, real: 60000 };
const MAXIMO_CONSULTAS = { S: 10, real: 20 };
let acompanhamento = null;

function acompanhar(ids, amb) {
  clearTimeout(acompanhamento && acompanhamento.timer);
  const chave = amb === "S" ? "S" : "real";
  acompanhamento = { ids: new Set(ids), amb, tentativas: 0, timer: null };
  const linha = $("acompanhamento");
  const segundos = INTERVALO_CONSULTA[chave] / 1000;
  linha.textContent = `Acompanhando o processamento (consulta a cada ${segundos} s). O comprovante abre aqui quando a Receita terminar.`;
  linha.hidden = false;
  const atual = acompanhamento;
  const passo = async () => {
    if (acompanhamento !== atual) return;
    atual.tentativas += 1;
    try {
      const r = await api("/api/consultar", { ambiente: amb });
      const prontos = r.lotes.filter((l) => atual.ids.has(l.id) && l.status !== "EM_PROCESSAMENTO").map((l) => l.id);
      const pendentes = [...atual.ids].filter((id) => !prontos.includes(id) && r.lotes.some((l) => l.id === id));
      prontos.forEach((id) => atual.ids.delete(id));
      // Lote que já não aparece entre os em processamento foi consultado por outro caminho: abre também.
      [...atual.ids].filter((id) => !pendentes.includes(id)).forEach((id) => { prontos.push(id); atual.ids.delete(id); });
      if (prontos.length) {
        await listarLotes();
        await abrirComprovante(prontos, amb);
      }
      if (!atual.ids.size) { linha.textContent = "Processamento concluído. O comprovante está abaixo."; return; }
    } catch (e) {
      linha.textContent = `Não foi possível consultar agora (${e.message}). Use "Consultar lotes em processamento".`;
      return;
    }
    if (atual.tentativas >= MAXIMO_CONSULTAS[chave]) {
      linha.textContent = "A Receita ainda não terminou. Use \"Consultar lotes em processamento\" mais tarde; o comprovante fica em cada lote.";
      return;
    }
    atual.timer = setTimeout(passo, INTERVALO_CONSULTA[chave]);
  };
  atual.timer = setTimeout(passo, INTERVALO_CONSULTA[chave]);
}

function pararAcompanhamento() {
  if (acompanhamento) clearTimeout(acompanhamento.timer);
  acompanhamento = null;
  $("acompanhamento").hidden = true;
}

function nomeAmbienteComprovante(c) {
  return c.simulacao ? "SIMULAÇÃO (sem valor fiscal)" : c.lote.ambiente === 1 ? "Produção" : "Produção restrita (testes, sem valor fiscal)";
}

function blocoComprovante(c) {
  const bloco = el("article", null, "comprovante" + (c.simulacao ? " comprovante-simulacao" : ""));
  if (c.simulacao) bloco.append(el("div", "SIMULAÇÃO · SEM VALOR", "marca-simulacao"));
  bloco.append(el("h2", "Comprovante de envio · EFD-Reinf"));
  const dl = el("dl");
  const dataHora = (v) => (v ? new Date(v).toLocaleString("pt-BR") : "-");
  const tipoInsc = c.contribuinte.tp_insc !== "1" ? "CPF " : c.contribuinte.nr_insc.length === 8 ? "CNPJ (raiz) " : "CNPJ ";
  const contribuinte = tipoInsc + formatarInscricao(c.contribuinte.nr_insc);
  [["Contribuinte", contribuinte], ["Ambiente", nomeAmbienteComprovante(c)], ["Lote", `${c.lote.id} · ${c.lote.status}`],
    ["Protocolo", c.lote.protocolo || "-"], ["Enviado em", dataHora(c.lote.enviado_em)],
    ["Consultado em", dataHora(c.lote.consultado_em)]].forEach(([r, v]) => dl.append(el("dt", r), el("dd", v)));
  bloco.append(dl);
  const comValores = c.eventos.filter((e) => e.beneficiario);
  const semValores = c.eventos.filter((e) => !e.beneficiario);
  const recibo = (e) => {
    const td = el("td");
    td.append(el("div", e.recibo || "sem recibo", e.recibo ? "recibo" : "st-REJEITADO"));
    td.append(el("div", `${e.status}${e.processado_em ? " · " + dataHora(e.processado_em) : ""}`, "nota"));
    return [td];
  };
  if (comValores.length) {
    bloco.append(tabelasDeValores({ campos: c.campos, eventos: comValores, totais: c.totais },
      { cabecalhosExtras: ["Recibo"], extras: recibo }));
    bloco.append(el("p", "Os totais somam só os eventos com recibo.", "nota"));
  }
  if (semValores.length) {
    const tabela = el("table");
    tabela.append(el("thead"));
    const cab = el("tr");
    ["Evento", "Id", "Recibo", "Status"].forEach((t) => cab.append(el("th", t)));
    tabela.tHead.append(cab);
    const corpo = el("tbody");
    for (const e of semValores) {
      const tr = el("tr");
      tr.append(el("td", e.tipo), el("td", e.id_evento), el("td", e.recibo || "-", e.recibo ? "recibo" : ""), el("td", e.status, "st-" + e.status));
      corpo.append(tr);
    }
    tabela.append(corpo);
    bloco.append(el("h4", "Tabelas e fechamentos"), tabela);
  }
  return bloco;
}

async function abrirComprovante(ids, amb = ambiente()) {
  const caixa = $("comprovante");
  caixa.replaceChildren();
  for (const id of ids) {
    const c = await api(`/api/comprovante?lote=${encodeURIComponent(id)}&ambiente=${encodeURIComponent(amb)}`, null, "GET");
    caixa.append(blocoComprovante(c));
  }
  $("sec-comprovante").hidden = false;
  $("sec-comprovante").scrollIntoView({ behavior: "smooth", block: "start" });
}

// ------------------------------------------------------------------ lotes
async function listarLotes() {
  const r = await api(`/api/lotes?ambiente=${encodeURIComponent(ambiente())}`, null, "GET");
  const corpo = $("tabela-lotes").tBodies[0];
  corpo.replaceChildren();
  for (const l of r.lotes) {
    const linha = el("tr");
    const ver = el("button", "Detalhes", "secundario");
    ver.addEventListener("click", () => ocupado(ver, () => detalharLote(l.id)));
    const acao = el("td");
    acao.append(ver);
    if (l.status !== "EM_PROCESSAMENTO" && l.protocolo) {
      const comp = el("button", "Comprovante", "secundario");
      comp.addEventListener("click", () => ocupado(comp, () => abrirComprovante([l.id])));
      acao.append(comp);
    }
    const nomeAmbiente = simulacao() ? "Simulação" : l.ambiente === 1 ? "Produção" : "Restrita";
    linha.append(el("td", l.id), el("td", nomeAmbiente), el("td", l.status, "st-" + l.status),
      el("td", l.protocolo || "-"), el("td", l.enviado_em ? new Date(l.enviado_em).toLocaleString("pt-BR") : "-"), acao);
    corpo.append(linha);
  }
}

function blocoLote(l) {
  const frag = document.createDocumentFragment();
  frag.append(el("h3", `Lote ${l.id} · ${l.status} · protocolo ${l.protocolo || "-"}`));
  if (l.descricao) frag.append(el("p", l.descricao));
  for (const o of l.ocorrencias) frag.append(el("p", `[${o.codigo}] ${o.descricao}`, "st-REJEITADO"));
  const tabela = el("table");
  const cab = el("tr");
  ["Status", "Evento", "Id", "Recibo", "Origem / ocorrências"].forEach((t) => cab.append(el("th", t)));
  tabela.append(el("thead"));
  tabela.tHead.append(cab);
  const corpo = el("tbody");
  for (const e of l.eventos || []) {
    const ocorr = e.ocorrencias.map((o) => `[${o.codigo}] ${o.descricao}${o.localizacao ? " (" + o.localizacao + ")" : ""}`);
    const linha = el("tr");
    linha.append(el("td", e.status, "st-" + e.status), el("td", e.tipo), el("td", e.id_evento), el("td", e.recibo || "-"),
      el("td", [e.origem, ...ocorr].join("\n")));
    corpo.append(linha);
  }
  tabela.append(corpo);
  frag.append(tabela);
  return frag;
}

async function detalharLote(id) {
  const r = await api(`/api/lotes?lote=${encodeURIComponent(id)}&ambiente=${encodeURIComponent(ambiente())}`, null, "GET");
  mostrar("detalhe-lote", blocoLote(r.lotes[0]));
}

async function consultar() {
  const r = await api("/api/consultar", { ambiente: ambiente() });
  if (!r.lotes.length) { aviso("Nenhum lote em processamento neste ambiente."); return; }
  const frag = document.createDocumentFragment();
  r.lotes.forEach((l) => frag.append(blocoLote(l)));
  mostrar("detalhe-lote", frag);
  await listarLotes();
}

// ------------------------------------------------------------------ início
const TEXTO_SUB_REAL = "Roda só neste computador. Conecta apenas aos servidores da Receita Federal.";
const TEXTO_SUB_SIMULACAO = "MODO SIMULAÇÃO: roda só neste computador e não conecta a lugar nenhum.";
let caminhos = { registro: "", registro_simulacao: "" };

function aoMudarAmbiente() {
  const producao = ambiente() === 1;
  const sim = simulacao();
  $("confirmar-producao").hidden = !producao;
  document.body.classList.toggle("producao", producao);
  document.body.classList.toggle("simulacao", sim);
  $("faixa-simulacao").hidden = !sim;
  $("btn-cert-teste").hidden = !sim;
  $("sub-texto").textContent = sim ? TEXTO_SUB_SIMULACAO : TEXTO_SUB_REAL;
  $("btn-enviar").textContent = sim ? "Enviar à Receita SIMULADA" : "Enviar à Receita";
  $("caminho-registro").textContent = sim ? caminhos.registro_simulacao + " (só simulação)" : caminhos.registro;
  $("detalhe-lote").hidden = true;
  $("res-testar").hidden = true;
  $("res-eventos").hidden = true;
  $("sec-comprovante").hidden = true;
  pararAcompanhamento();
  invalidarConferencia();
}

document.addEventListener("DOMContentLoaded", async () => {
  $("btn-cert").addEventListener("click", (ev) => ocupado(ev.target, carregarCertificado));
  $("btn-cert-teste").addEventListener("click", (ev) => ocupado(ev.target, async () => {
    const r = await api("/api/certificado-teste", {});
    mostrarCertificado(r.certificado);
  }));
  $("btn-esquecer").addEventListener("click", (ev) => ocupado(ev.target, async () => {
    await api("/api/esquecer", {}); mostrarCertificado(null);
  }));
  $("btn-testar").addEventListener("click", (ev) => ocupado(ev.target, testar));
  $("btn-validar").addEventListener("click", (ev) => ocupado(ev.target, validar));
  $("btn-enviar").addEventListener("click", (ev) => ocupado(ev.target, enviar));
  $("btn-consultar").addEventListener("click", (ev) => ocupado(ev.target, consultar));
  $("btn-atualizar").addEventListener("click", (ev) => ocupado(ev.target, listarLotes));
  $("conferi").addEventListener("change", atualizarEnviar);
  ["zip-arquivo", "zip-tudo", "zip-retificar", "zip-fechar-rejeicoes"].forEach((id) => {
    $(id).addEventListener("change", invalidarConferencia);
  });
  $("btn-imprimir").addEventListener("click", () => window.print());
  $("btn-fechar-comprovante").addEventListener("click", () => { $("sec-comprovante").hidden = true; });
  document.querySelectorAll("input[name=ambiente]").forEach((r) => r.addEventListener("change", () => {
    aoMudarAmbiente();
    ocupado(null, listarLotes);
  }));
  try {
    const estado = await api("/api/estado", null, "GET");
    $("versao").textContent = "Versão " + estado.versao;
    caminhos = { registro: estado.registro, registro_simulacao: estado.registro_simulacao };
    aoMudarAmbiente();
    mostrarCertificado(estado.certificado);
    await listarLotes();
  } catch (e) { aviso(e.message); }
});

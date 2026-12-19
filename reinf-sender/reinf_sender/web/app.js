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
  try { await acao(); } catch (e) { aviso(e.message); } finally { botoes.forEach((b) => { b.disabled = false; }); }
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

async function validar() {
  try {
    const r = await api("/api/validar", await dadosZip());
    mostrar("res-eventos", tabelaValidacao(r), r.eventos.every((i) => i.ok) ? "ok" : "erro");
  } catch (e) { mostrar("res-eventos", e.message, "erro"); throw e; }
}

async function enviar() {
  const dados = await dadosZip();
  dados.confirmacao = $("confirmacao").value;
  const destino = dados.ambiente === "S" ? "a Receita SIMULADA (nada sai deste computador)"
    : dados.ambiente === 1 ? "PRODUÇÃO (declaração real)" : "produção restrita (testes)";
  if (!window.confirm(`Enviar os eventos para ${destino}?`)) return;
  try {
    const r = await api("/api/enviar", dados);
    const texto = (r.aviso ? r.aviso + "\n\n" : "") + r.lotes.map((l) =>
      `Lote ${l.id}: ${l.status}  protocolo ${l.protocolo || "-"}  ${l.descricao || ""}`).join("\n") +
      (r.simulacao ? "\n\nSimulação: consulte em alguns segundos para ver os recibos fictícios."
        : "\n\nConsulte em alguns minutos para obter os recibos.");
    mostrar("res-eventos", texto, r.lotes.every((l) => l.status === "EM_PROCESSAMENTO") ? "ok" : "erro");
    $("confirmacao").value = "";
    await listarLotes();
  } catch (e) { mostrar("res-eventos", e.message, "erro"); throw e; }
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

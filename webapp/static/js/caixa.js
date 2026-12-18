// Caixa do clube (balcão, histórico, fechamento, preços).
// Dinheiro anda em centavos (inteiro). O servidor recalcula tudo a partir
// do cadastro; a conta daqui é só para a tela.
// Usa $, escapeHtml, buscarJson, dataBr, dataHoraBr e USUARIO_PAPEL, do
// index.html. Nada roda ao carregar além de ligar os eventos da tela.

const cx = {
  dados: null,       // itens, comandas abertas, formas
  tela: "abertas",   // abertas | comanda | historico | fechamento | precos
  rascunho: null,    // comanda que está na tela
  sujo: false,
  categoria: "",
  busca: "",
  buscaLista: "",
  periodo: null,     // {inicio, fim}
  relatorio: null,
};

const cxGestor = () => USUARIO_PAPEL === "Gestor";
const cxEl = (id) => document.getElementById(id);
const cxEsc = (s) => escapeHtml(String(s ?? "")).replace(/"/g, "&quot;");
const cxReais = (c) => (c / 100).toLocaleString("pt-BR", { style: "currency", currency: "BRL" });
const cxCampo = (c) => c === null || c === undefined ? "" : (c / 100).toFixed(2).replace(".", ",");

// "1.234,56", "650" e "650.00" -> centavos. Vazio -> null; lixo -> NaN.
function cxCentavos(texto) {
  let t = String(texto || "").replace(/R\$|\s/g, "");
  if (!t) return null;
  if (t.includes(",")) t = t.replace(/\./g, "").replace(",", ".");
  else if (/^\d{1,3}(\.\d{3})+$/.test(t)) t = t.replace(/\./g, "");
  return /^\d+(\.\d{1,2})?$/.test(t) ? Math.round(Number(t) * 100) : NaN;
}

function cxDia(deslocamento) {
  const [a, m, d] = cx.dados.hoje.split("-").map(Number);
  const x = new Date(a, m - 1, d + deslocamento);
  return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`;
}

function cxAvisar(texto, erro) {
  const el = cxEl("cx-aviso");
  el.textContent = texto;
  el.className = "cx-aviso" + (texto ? (erro ? " erro" : " ok") : "");
}

async function cxEnviar(url, corpo) {
  try {
    const r = await fetch(url, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(corpo),
    });
    const d = await r.json();
    return r.ok ? d : { erro: d.erro || "Não foi possível salvar." };
  } catch (e) {
    return { erro: "Sem resposta do sistema. Confira nas comandas antes de repetir." };
  }
}

async function cxBuscarDados() {
  const r = await buscarJson("/api/caixa");
  if (!r.ok) {
    cxAvisar(r.dados.erro || "Não foi possível carregar o caixa.", true);
    return false;
  }
  cx.dados = r.dados;
  cx.dados.formas = Object.fromEntries(r.dados.formas);  // na ordem da planilha
  if (!cx.periodo) cx.periodo = { inicio: cx.dados.hoje, fim: cx.dados.hoje };
  return true;
}

async function carregarCaixa() {
  if (await cxBuscarDados()) await cxIr(cx.tela, true);
}

function cxPodeSair() {
  if (!cx.sujo) return true;
  if (!confirm("A comanda tem alterações não salvas. Descartar?")) return false;
  cx.sujo = false;
  return true;
}

async function cxIr(tela, manter) {
  if (!manter && cx.tela === "comanda" && !cxPodeSair()) return;
  if (!manter) cxAvisar("");
  cx.tela = tela;
  const aba = tela === "comanda" ? "abertas" : tela;
  document.querySelectorAll("#view-caixa [data-tela]").forEach(b =>
    b.setAttribute("aria-current", String(b.dataset.tela === aba)));
  cxEl("cx-n-abertas").textContent = cx.dados.abertas.length;
  cxDesenharGaveta();
  if (tela === "historico" || tela === "fechamento") {
    const r = await buscarJson("/api/caixa/fechamento?" + new URLSearchParams(cx.periodo));
    if (cx.tela !== tela) return;
    if (!r.ok) return cxAvisar(r.dados.erro || "Não foi possível carregar.", true);
    cx.relatorio = r.dados;
  }
  ({ abertas: cxTelaAbertas, comanda: cxTelaComanda, historico: cxTelaHistorico,
     fechamento: cxTelaFechamento, precos: cxTelaPrecos })[tela]();
}

// ---------------------------------------------------------------- gaveta
function cxDesenharGaveta() {
  const g = cx.dados.gaveta;
  const b = cxEl("cx-gaveta");
  b.hidden = !g && !cxGestor();
  b.innerHTML = g
    ? `<span>Dinheiro na gaveta</span><strong>${cxReais(g.saldo)}</strong>`
    : "<span>Gaveta</span><strong>Definir valor</strong>";
}

function cxAbrirGaveta() {
  const g = cx.dados.gaveta;
  const conta = g ? `
    <div class="cx-parcial"><span>Valor definido por ${cxEsc(g.definido_por)}, ${dataHoraBr(g.desde)}</span><span>${cxReais(g.valor_inicial)}</span></div>
    <div class="cx-parcial cx-menos"><span>Dinheiro recebido dos clientes desde então</span><span>+ ${cxReais(g.recebido)}</span></div>
    <div class="cx-parcial"><span>Troco devolvido</span><span>− ${cxReais(g.troco)}</span></div>
    <div class="cx-total"><span>Na gaveta agora</span><span>${cxReais(g.saldo)}</span></div>
    <p class="text-muted">Sobe sozinho a cada venda em dinheiro. Se uma venda for cancelada ou corrigida, o valor acompanha.</p>`
    : '<p>Diga quanto dinheiro você deixou na gaveta (por exemplo, o troco). A partir daí o valor acompanha as vendas em dinheiro.</p>';
  cxDialogo(`<form class="cx-form">
    <h2>Dinheiro na gaveta</h2>${conta}
    ${cxGestor() ? `<label for="cx-resposta">${g ? "Contou o dinheiro e o valor não bate? Informe o que há na gaveta agora" : "Quanto há na gaveta agora"}</label>
    <input id="cx-resposta" class="form-control cx-grande" autocomplete="off" inputmode="decimal" placeholder="0,00">
    <small class="text-danger d-block mt-1" id="cx-erro-dialogo"></small>` : ""}
    <div class="cx-botoes"><button type="button" class="btn btn-outline-secondary" data-acao="fechar">Fechar</button>
    ${cxGestor() ? `<button type="submit" class="btn btn-primary">${g ? "Acertar valor" : "Definir valor"}</button>` : ""}</div></form>`);
  if (!cxGestor()) return;
  cxEl("cx-resposta").focus();
  cxEl("cx-dialogo").querySelector("form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const texto = cxEl("cx-resposta").value.trim();
    const valor = texto === "0" ? 0 : cxCentavos(texto);
    if (valor === null || Number.isNaN(valor)) return cxEl("cx-erro-dialogo").textContent = "Digite um valor, por exemplo 200,00.";
    const d = await cxEnviar("/api/caixa/gaveta", { valor });
    if (d.erro) return cxEl("cx-erro-dialogo").textContent = d.erro;
    cxFechar();
    cx.dados.gaveta = d.gaveta;
    cxDesenharGaveta();
    cxAvisar("Valor da gaveta atualizado.");
  });
}

// --------------------------------------------------------------- abertas
const cxTitulo = (v) => v.comanda ? v.comanda : "–";
const cxQtdItens = (itens) => itens.reduce((s, i) => s + i.quantidade, 0);
const cxSomaTotais = (vendas) => vendas.reduce((s, v) => s + v.total, 0);

function cxTelaAbertas() {
  const abertas = [...cx.dados.abertas].sort((a, b) =>
    (a.comanda || "").localeCompare(b.comanda || "", "pt-BR", { numeric: true }));
  cxEl("cx-corpo").innerHTML = `
    <div class="cx-grade-comandas">
      <button type="button" class="cx-cartao cx-nova" data-acao="nova"><i class="fas fa-plus" aria-hidden="true"></i>Abrir comanda</button>
      ${abertas.map(v => `
        <button type="button" class="cx-cartao" data-acao="abrir" data-venda="${v.venda_id}">
          <span class="cx-numero">${cxEsc(cxTitulo(v))}</span>
          <span class="cx-nome">${cxEsc(v.cliente_nome || "Sem nome")}${v.socio === "Sim" ? ' <span class="badge badge-info">sócio</span>' : ""}</span>
          <span class="text-muted">${cxQtdItens(v.itens)} item(ns)</span>
          ${v.dia !== cx.dados.hoje ? `<span class="badge badge-warning">aberta desde ${dataBr(v.dia)}</span>` : ""}
          <span class="cx-valor">${cxReais(v.total)}</span>
        </button>`).join("")}
    </div>
    ${abertas.length ? `<p class="text-muted mt-3">${abertas.length} comanda(s) aberta(s), somando ${cxReais(cxSomaTotais(abertas))}. Só entram no fechamento depois de pagas.</p>` : ""}`;
}

// --------------------------------------------------------------- comanda
function cxRascunhoDe(v) {
  return {
    venda_id: v.venda_id, versao: v.versao, comanda: v.comanda || "", cliente_nome: v.cliente_nome || "",
    socio: v.socio === "Sim", paga_em: v.paga_em,
    desconto_tipo: v.desconto_tipo, desconto_valor: v.desconto_valor,
    linhas: v.itens.map(i => ({ item_id: i.item_id, nome: i.nome, caixa: i.caixa,
      quantidade: i.quantidade, unitario: i.valor_unitario, socioOriginal: v.socio === "Sim" })),
  };
}

function cxEditar(rascunho) {
  cx.rascunho = rascunho;
  cx.sujo = false;
  cx.busca = cx.categoria = "";
  cxIr("comanda", true);
}

function cxPreco(item) {
  return cx.rascunho.socio && item.preco_socio !== null ? item.preco_socio : item.preco;
}

// Preço de uma linha: o que ela já tinha; se a marca de sócio mudou, o atual.
function cxUnitario(linha) {
  const item = cx.dados.itens.find(i => i.item_id === linha.item_id);
  if (!item || item.preco === null || linha.socioOriginal === cx.rascunho.socio) return linha.unitario;
  return cxPreco(item);
}

function cxSubtotais() {
  const t = Object.fromEntries(cx.dados.lista_caixas.map(c => [c, 0]));
  cx.rascunho.linhas.forEach(l => t[l.caixa] += cxUnitario(l) * l.quantidade);
  return t;
}

const cxSoma = (t) => Object.values(t).reduce((a, b) => a + b, 0);

function cxDesconto(subtotal, tipo, valor) {
  if (!tipo) return 0;
  return tipo === "percentual" ? Math.floor((subtotal * valor + 5000) / 10000) : Math.min(valor, subtotal);
}

// O que cada caixa recebe. Mesma conta de ratear() no motor_caixa.py.
function cxTotais() {
  const t = cxSubtotais();
  const total = cxSoma(t);
  const desconto = cxDesconto(total, cx.rascunho.desconto_tipo, cx.rascunho.desconto_valor);
  if (!total || !desconto) return t;
  const maior = Object.keys(t).reduce((a, b) => t[b] > t[a] ? b : a);
  const partes = Object.fromEntries(Object.entries(t).map(([c, v]) => [c, Math.floor(desconto * v / total)]));
  partes[maior] += desconto - cxSoma(partes);
  return Object.fromEntries(Object.entries(t).map(([c, v]) => [c, v - partes[c]]));
}

const cxPct = (v) => String(v / 100).replace(".", ",") + "%";

function cxAbrirDesconto() {
  const r = cx.rascunho;
  const subtotal = cxSoma(cxSubtotais());
  let tipo = r.desconto_tipo || "valor";
  const d = cxDialogo(`<form class="cx-form">
    <h2>Desconto</h2>
    <div class="cx-alternar">
      <button type="button" data-tipo="valor">Em reais (R$)</button>
      <button type="button" data-tipo="percentual">Em porcentagem (%)</button>
    </div>
    <input id="cx-resposta" class="form-control cx-grande" autocomplete="off" inputmode="decimal" placeholder="0" aria-label="Valor do desconto" value="${r.desconto_tipo ? cxCampo(r.desconto_valor) : ""}">
    <p class="cx-previa" id="cx-previa" aria-live="polite"></p>
    <div class="cx-botoes">
      ${r.desconto_tipo ? '<button type="button" class="btn btn-link mr-auto" id="cx-tirar-desconto">Tirar desconto</button>' : ""}
      <button type="button" class="btn btn-outline-secondary" data-acao="fechar">Voltar</button>
      <button type="submit" class="btn btn-primary">Aplicar</button>
    </div></form>`);
  const campo = cxEl("cx-resposta");
  const ler = () => {
    const v = cxCentavos(campo.value);
    const ok = v > 0 && (tipo === "percentual" ? v <= 10000 : v <= subtotal);
    return ok ? v : null;
  };
  const previa = () => {
    d.querySelectorAll("[data-tipo]").forEach(b => b.setAttribute("aria-pressed", String(b.dataset.tipo === tipo)));
    const v = ler();
    cxEl("cx-previa").textContent = v
      ? `${cxReais(subtotal)} passa para ${cxReais(subtotal - cxDesconto(subtotal, tipo, v))}`
      : campo.value ? (tipo === "percentual" ? "Digite de 1 a 100." : `Digite até ${cxReais(subtotal)}.`) : `Total sem desconto: ${cxReais(subtotal)}`;
  };
  const aplicar = (novoTipo, valor) => {
    r.desconto_tipo = novoTipo;
    r.desconto_valor = valor;
    cxFechar();
    cxMudou();
  };
  d.querySelectorAll("[data-tipo]").forEach(b => b.addEventListener("click", () => { tipo = b.dataset.tipo; previa(); campo.focus(); }));
  campo.addEventListener("input", previa);
  cxEl("cx-tirar-desconto")?.addEventListener("click", () => aplicar(null, 0));
  d.querySelector("form").addEventListener("submit", (e) => {
    e.preventDefault();
    const v = ler();
    if (v) aplicar(tipo, v);
    else previa();
  });
  previa();
  campo.focus();
}

function cxTelaComanda() {
  const r = cx.rascunho;
  const categorias = [...new Set(cx.dados.itens.map(i => i.categoria))];
  if (!categorias.includes(cx.categoria)) cx.categoria = categorias[0];
  cxEl("cx-corpo").innerHTML = `
    <div class="cx-balcao">
      <section aria-label="Itens">
        <input id="cx-busca" class="form-control" type="search" placeholder="Procurar item" aria-label="Procurar item" value="${cxEsc(cx.busca)}">
        <div class="cx-chips">
          ${categorias.map(c => `<button type="button" class="cx-chip" data-acao="categoria" data-categoria="${cxEsc(c)}" aria-pressed="${cx.categoria === c}">${cxEsc(c)}</button>`).join("")}
        </div>
        <div id="cx-produtos"></div>
      </section>
      <aside class="cx-cupom" aria-label="Comanda">
        <div class="cx-cupom-topo">
          <h2 class="cx-titulo">${r.comanda ? "Comanda " + cxEsc(r.comanda) : "Nova comanda"}</h2>
          <input id="cx-cliente" class="form-control" autocomplete="off" placeholder="Nome do cliente (opcional)" aria-label="Nome do cliente" value="${cxEsc(r.cliente_nome)}">
          <label class="cx-socio"><input type="checkbox" id="cx-socio" ${r.socio ? "checked" : ""}> Preço de sócio</label>
        </div>
        <div id="cx-linhas"></div>
        <div class="cx-cupom-pe">
          <div id="cx-total"></div>
          <button type="button" class="btn btn-primary btn-block" data-acao="pagar">Receber pagamento</button>
          <button type="button" class="btn btn-outline-secondary btn-block" data-acao="guardar">Guardar e deixar aberta</button>
          <div class="d-flex justify-content-between mt-2">
            <button type="button" class="btn btn-link btn-sm" data-acao="voltar">Voltar</button>
            ${r.venda_id && (cxGestor() || (!r.linhas.length && !r.paga_em)) ? '<button type="button" class="btn btn-link btn-sm text-danger" data-acao="cancelar">Cancelar comanda</button>' : ""}
          </div>
        </div>
      </aside>
    </div>`;
  cxProdutos();
  cxLinhas();
}

function cxProdutos() {
  const semAcento = (t) => t.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
  const termo = semAcento(cx.busca);
  const lista = cx.dados.itens.filter(i => termo
    ? semAcento(i.nome).includes(termo)
    : i.categoria === cx.categoria);
  const grupos = new Map();
  lista.forEach(i => grupos.set(i.categoria, [...(grupos.get(i.categoria) || []), i]));
  cxEl("cx-produtos").innerHTML = [...grupos].map(([categoria, itens]) => `
    ${termo ? `<h2 class="cx-secao">${cxEsc(categoria)}</h2>` : ""}
    <div class="cx-grade-itens">${itens.map(i => {
      const n = cx.rascunho.linhas.filter(l => l.item_id === i.item_id).reduce((s, l) => s + l.quantidade, 0);
      const preco = cxPreco(i);
      return `<button type="button" class="cx-produto${n ? " marcado" : ""}" data-acao="somar" data-item="${i.item_id}">
        <span>${cxEsc(i.nome)}</span>
        <span class="cx-preco">${preco === null ? "digitar valor" : cxReais(preco)}</span>
        ${n ? `<span class="cx-contador">${n}</span>` : ""}
      </button>`;
    }).join("")}</div>`).join("") || '<p class="text-muted">Nenhum item com esse nome.</p>';
}

function cxLinhas() {
  cxEl("cx-linhas").innerHTML = cx.rascunho.linhas.map((l, n) => `
    <div class="cx-linha">
      <div class="cx-linha-nome">${cxEsc(l.nome)}<small>${cxReais(cxUnitario(l))} cada${l.caixa === "Associação" ? " · Associação" : ""}</small></div>
      <div class="cx-passo">
        <button type="button" data-acao="menos" data-linha="${n}" aria-label="Tirar um ${cxEsc(l.nome)}">−</button>
        <input type="number" min="1" step="1" value="${l.quantidade}" data-qtd="${n}" aria-label="Quantidade de ${cxEsc(l.nome)}">
        <button type="button" data-acao="mais" data-linha="${n}" aria-label="Mais um ${cxEsc(l.nome)}">+</button>
      </div>
      <div class="cx-linha-valor">${cxReais(cxUnitario(l) * l.quantidade)}</div>
      <button type="button" class="cx-tirar" data-acao="tirar" data-linha="${n}" aria-label="Remover ${cxEsc(l.nome)}">×</button>
    </div>`).join("") || '<p class="cx-vazio">Toque nos itens ao lado para lançar.</p>';
  const r = cx.rascunho;
  const subtotal = cxSoma(cxSubtotais());
  const t = cxTotais();
  const desconto = subtotal - cxSoma(t);
  cxEl("cx-total").innerHTML = `
    ${desconto ? `<div class="cx-parcial"><span>Subtotal</span><span>${cxReais(subtotal)}</span></div>
      <div class="cx-parcial cx-menos"><span>Desconto${r.desconto_tipo === "percentual" ? " " + cxPct(r.desconto_valor) : ""}</span><span>− ${cxReais(desconto)}</span></div>` : ""}
    ${t["Associação"] ? Object.entries(t).map(([c, v]) => `<div class="cx-parcial"><span>${cxEsc(c)}</span><span>${cxReais(v)}</span></div>`).join("") : ""}
    ${subtotal ? `<button type="button" class="cx-desconto" data-acao="desconto">${r.desconto_tipo ? "Alterar desconto" : "+ Dar desconto"}</button>` : ""}
    <div class="cx-total"><span>Total</span><span>${cxReais(cxSoma(t))}</span></div>`;
}

function cxMudou() {
  cx.sujo = true;
  cxAvisar("");
  cxLinhas();
  cxProdutos();
}

function cxAdicionar(item, unitario) {
  const linhas = cx.rascunho.linhas;
  const igual = linhas.find(l => l.item_id === item.item_id);
  if (igual && item.preco === null) {
    // Item de valor livre: o servidor guarda um valor por item, então soma.
    igual.unitario = igual.unitario * igual.quantidade + unitario;
    igual.quantidade = 1;
  } else if (igual) {
    igual.quantidade += 1;
  } else {
    linhas.push({ item_id: item.item_id, nome: item.nome, caixa: item.caixa, quantidade: 1,
      unitario, socioOriginal: cx.rascunho.socio });
  }
  cxMudou();
}

async function cxGuardar() {
  const r = cx.rascunho;
  const d = await cxEnviar("/api/caixa/comandas" + (r.venda_id ? "/" + r.venda_id : ""), {
    cliente_nome: r.cliente_nome, socio: r.socio, versao: r.versao,
    desconto_tipo: r.desconto_tipo, desconto_valor: r.desconto_valor,
    itens: r.linhas.map(l => ({ item_id: l.item_id, quantidade: l.quantidade, valor_unitario: cxUnitario(l) })),
  });
  if (d.erro) {
    cxAvisar(d.erro, true);
    window.scrollTo({ top: 0 });
    return false;
  }
  cx.rascunho = cxRascunhoDe(d.comanda);
  cx.sujo = false;
  await cxBuscarDados();
  return true;
}

// ------------------------------------------------------------- diálogos
function cxDialogo(html) {
  const d = cxEl("cx-dialogo");
  d.innerHTML = html;
  if (!d.open) d.showModal();
  return d;
}
const cxFechar = () => cxEl("cx-dialogo").close();

function cxPerguntar(titulo, rotulo, confirmar, aoConfirmar, dinheiro) {
  const d = cxDialogo(`<form class="cx-form">
    <h2>${cxEsc(titulo)}</h2>
    <label for="cx-resposta">${cxEsc(rotulo)}</label>
    <input id="cx-resposta" class="form-control" autocomplete="off" ${dinheiro ? 'inputmode="decimal" placeholder="0,00"' : ""}>
    <small class="text-danger d-block mt-1" id="cx-erro-dialogo"></small>
    <div class="cx-botoes"><button type="button" class="btn btn-outline-secondary" data-acao="fechar">Voltar</button>
    <button type="submit" class="btn btn-primary">${cxEsc(confirmar)}</button></div></form>`);
  d.querySelector("form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const erro = await aoConfirmar(cxEl("cx-resposta").value.trim());
    if (erro) cxEl("cx-erro-dialogo").textContent = erro;
  });
  cxEl("cx-resposta").focus();
}

function cxAbrirPagamento() {
  const t = cxTotais();
  const caixas = cx.dados.lista_caixas.filter(c => t[c]);
  cxDialogo(`<div class="cx-form cx-largo">
    <h2>Receber ${cx.rascunho.comanda ? "comanda " + cxEsc(cx.rascunho.comanda) : cxEsc(cx.rascunho.cliente_nome)}</h2>
    ${caixas.length > 1 ? '<p class="alert alert-warning">Duas empresas: faça uma cobrança para cada.</p>' : ""}
    ${caixas.map(c => `<fieldset class="cx-pagar" data-caixa="${cxEsc(c)}" data-devido="${t[c]}">
      <legend><span>Caixa ${cxEsc(c)}</span><span>${cxReais(t[c])}</span></legend>
      <div class="cx-formas">${Object.entries(cx.dados.formas).map(([k, rot]) => `
        <div><button type="button" class="cx-forma" data-acao="forma" data-forma="${k}">${rot}</button>
        <input class="form-control" data-forma="${k}" inputmode="decimal" placeholder="0,00" aria-label="Valor em ${rot}, caixa ${cxEsc(c)}"></div>`).join("")}</div>
      <div class="cx-situacao" aria-live="polite"></div>
    </fieldset>`).join("")}
    <div class="row">
      <div class="col-sm-6"><label for="cx-recebido">Dinheiro entregue pelo cliente</label><input id="cx-recebido" class="form-control" inputmode="decimal" placeholder="vazio = valor exato"><strong id="cx-troco"></strong></div>
      ${cx.rascunho.paga_em ? "" : `<div class="col-sm-6"><label for="cx-data">Data da venda</label><input id="cx-data" type="date" class="form-control" value="${cx.dados.hoje}" max="${cx.dados.hoje}"></div>`}
    </div>
    <small class="text-danger d-block mt-2" id="cx-erro-dialogo"></small>
    <div class="cx-botoes"><button type="button" class="btn btn-outline-secondary" data-acao="fechar">Voltar</button>
    <button type="button" class="btn btn-primary" id="cx-confirmar" data-acao="confirmar">Confirmar recebimento</button></div>
  </div>`);
  cxConferir();
}

function cxConferir() {
  let tudoCerto = true, dinheiro = 0;
  document.querySelectorAll(".cx-pagar").forEach(bloco => {
    let pago = 0, invalido = false;
    bloco.querySelectorAll("input[data-forma]").forEach(campo => {
      const v = cxCentavos(campo.value);
      if (Number.isNaN(v)) invalido = true;
      else pago += v || 0;
      if (campo.dataset.forma === "dinheiro") dinheiro += v || 0;
      campo.previousElementSibling.setAttribute("aria-pressed", String(Boolean(v)));
    });
    const falta = Number(bloco.dataset.devido) - pago;
    const aviso = bloco.querySelector(".cx-situacao");
    aviso.textContent = invalido ? "Valor digitado errado" : falta > 0 ? "Falta " + cxReais(falta) : falta < 0 ? "Passou " + cxReais(-falta) : "Valor confere";
    aviso.classList.toggle("ok", !invalido && !falta);
    if (invalido || falta) tudoCerto = false;
  });
  const recebido = cxCentavos(cxEl("cx-recebido").value);
  const faltaDinheiro = Boolean(recebido) && recebido < dinheiro;
  cxEl("cx-troco").textContent = !recebido ? "" : !dinheiro ? "Nenhum valor em dinheiro acima." : faltaDinheiro
    ? "Menos que o valor em dinheiro" : "Troco: " + cxReais(recebido - dinheiro);
  cxEl("cx-confirmar").disabled = !tudoCerto || faltaDinheiro;
}

async function cxConfirmarPagamento(botao) {
  botao.disabled = true;
  const pagamentos = [];
  document.querySelectorAll(".cx-pagar input[data-forma]").forEach(campo => {
    const valor = cxCentavos(campo.value);
    if (valor) pagamentos.push({ caixa: campo.closest(".cx-pagar").dataset.caixa, forma: campo.dataset.forma, valor });
  });
  const data = cxEl("cx-data");
  const d = await cxEnviar(`/api/caixa/comandas/${cx.rascunho.venda_id}/pagar`,
    { pagamentos, versao: cx.rascunho.versao, dia: data ? data.value : "",
      dinheiro_entregue: cxCentavos(cxEl("cx-recebido").value) || null });
  if (d.erro) {
    cxEl("cx-erro-dialogo").textContent = d.erro;
    botao.disabled = false;
    return;
  }
  const nome = d.comanda.comanda ? "Comanda " + d.comanda.comanda : d.comanda.cliente_nome;
  cxFechar();
  await cxBuscarDados();
  await cxIr("abertas", true);
  cxAvisar(`${nome} paga: ${cxReais(d.comanda.total)}.${d.comanda.troco ? " Troco: " + cxReais(d.comanda.troco) + "." : ""}`);
}

// ------------------------------------------------- histórico e fechamento
function cxFiltroPeriodo(extra) {
  const atalhos = [["Hoje", 0, 0], ["Ontem", -1, -1]];
  if (cxGestor()) atalhos.push(["7 dias", -6, 0], ["Este mês", 1 - Number(cx.dados.hoje.slice(8)), 0]);
  const p = cx.periodo;
  return `<div class="cx-filtro cx-noprint">
    ${atalhos.map(([rot, a, b]) => `<button type="button" class="cx-chip" data-acao="periodo" data-inicio="${cxDia(a)}" data-fim="${cxDia(b)}" aria-pressed="${p.inicio === cxDia(a) && p.fim === cxDia(b)}">${rot}</button>`).join("")}
    <label class="m-0">${cxGestor() ? "De" : "Dia"} <input type="date" class="form-control" id="cx-inicio" value="${p.inicio}"></label>
    ${cxGestor() ? `<label class="m-0">até <input type="date" class="form-control" id="cx-fim" value="${p.fim}"></label>` : ""}
    ${extra}
  </div>`;
}

const cxFormasDe = (v) => [...new Set(v.pagamentos.map(p => cx.dados.formas[p.forma]))].join(" + ");

function cxTelaHistorico() {
  cxEl("cx-corpo").innerHTML = cxFiltroPeriodo(`<input type="search" class="form-control" id="cx-busca-lista" placeholder="Nº ou nome" aria-label="Procurar por número ou nome" value="${cxEsc(cx.buscaLista)}">`)
    + '<div class="card"><div class="card-body p-0 table-responsive" id="cx-lista"></div></div>';
  cxLista();
}

function cxLista() {
  const termo = cx.buscaLista.trim().toLowerCase();
  const vendas = cx.relatorio.vendas.filter(v => !termo ||
    (v.comanda || "").toLowerCase() === termo || (v.cliente_nome || "").toLowerCase().includes(termo));
  cxEl("cx-lista").innerHTML = vendas.length ? `<table class="table table-hover mb-0">
    <thead><tr><th>Comanda</th><th>Cliente</th><th>Pagamento</th><th class="text-right">Total</th><th></th></tr></thead>
    <tbody>${vendas.map(v => `<tr>
      <td class="cx-mono">${cxEsc(cxTitulo(v))}<small class="d-block text-muted">${dataBr(v.dia)}</small></td>
      <td>${cxEsc(v.cliente_nome || "Sem nome")}<small class="d-block text-muted">${cxQtdItens(v.itens)} item(ns)</small></td>
      <td>${v.status === "Cancelada" ? '<span class="badge badge-danger">Cancelada</span>' : cxEsc(cxFormasDe(v))}</td>
      <td class="text-right">${v.status === "Cancelada" ? `<s class="text-muted">${cxReais(v.total)}</s>` : cxReais(v.total)}</td>
      <td class="text-right"><button type="button" class="btn btn-outline-secondary btn-sm" data-acao="detalhe" data-venda="${v.venda_id}">Ver</button></td>
    </tr>`).join("")}</tbody></table>`
    : '<p class="p-3 mb-0 text-muted">Nenhuma comanda fechada neste período.</p>';
}

function cxDetalhe(vendaId) {
  const v = cx.relatorio.vendas.find(x => x.venda_id === vendaId);
  cxDialogo(`<div class="cx-form cx-largo">
    <h2>Comanda ${cxEsc(cxTitulo(v))} · ${cxEsc(v.cliente_nome || "sem nome")}</h2>
    <p class="text-muted">${dataBr(v.dia)} · aberta por ${cxEsc(v.criado_por)}${v.paga_por ? ` · recebida por ${cxEsc(v.paga_por)}, ${dataHoraBr(v.paga_em)}` : ""}</p>
    ${v.status === "Cancelada" ? `<p class="alert alert-danger">Cancelada por ${cxEsc(v.cancelada_por)}: ${cxEsc(v.motivo_cancelamento)}</p>` : ""}
    <table class="table table-sm"><tbody>${v.itens.map(i => `<tr><td>${i.quantidade}× ${cxEsc(i.nome)}</td><td class="text-right">${cxReais(i.valor)}</td></tr>`).join("")}
      ${v.desconto ? `<tr class="cx-menos"><td>Desconto${v.desconto_tipo === "percentual" ? " " + cxPct(v.desconto_valor) : ""} · dado por ${cxEsc(v.desconto_por)}</td><td class="text-right">− ${cxReais(v.desconto)}</td></tr>` : ""}
      <tr><th>Total</th><th class="text-right">${cxReais(v.total)}</th></tr></tbody></table>
    ${v.pagamentos.map(p => `<div class="cx-parcial"><span>${cxEsc(cx.dados.formas[p.forma])} · ${cxEsc(p.caixa)}</span><span>${cxReais(p.valor)}</span></div>`).join("")}
    ${v.troco ? `<div class="cx-parcial"><span>Cliente entregou ${cxReais(v.dinheiro_entregue)} · troco</span><span>${cxReais(v.troco)}</span></div>` : ""}
    <div class="cx-botoes">
      <button type="button" class="btn btn-outline-secondary" data-acao="fechar">Fechar</button>
      ${cxGestor() && v.status === "Paga" ? `<button type="button" class="btn btn-outline-secondary" data-acao="cancelar-paga" data-venda="${v.venda_id}">Cancelar venda</button>
      <button type="button" class="btn btn-primary" data-acao="reabrir" data-venda="${v.venda_id}">Corrigir comanda</button>` : ""}
    </div></div>`);
}

function cxTelaFechamento() {
  const d = cx.relatorio;
  const [loja, assoc] = cx.dados.lista_caixas;
  const linha = (rotulo, a, b, forte) => `<tr class="${forte ? "cx-forte" : ""}"><th scope="row">${rotulo}</th>
    <td>${cxReais(a)}</td><td>${cxReais(b)}</td><td class="cx-soma">${cxReais(a + b)}</td></tr>`;
  const abertas = cx.dados.abertas;
  const categorias = d.categorias.map(c => {
    const itens = d.produtos.filter(p => p.caixa === c.caixa && p.categoria === c.categoria);
    const bruto = d.total + d.descontos;
    const pct = bruto ? Math.round(c.valor * 100 / bruto) : 0;
    return `<details class="cx-categoria">
      <summary><span>${cxEsc(c.categoria)} <small>${cxEsc(c.caixa)}</small></span>
        <span class="cx-barra"><span style="width:${pct}%"></span></span><span class="cx-cat-valor">${cxReais(c.valor)}</span></summary>
      ${itens.map(p => `<div class="cx-parcial"><span>${p.quantidade}× ${cxEsc(p.nome)}</span><span>${cxReais(p.valor)}</span></div>`).join("")}
    </details>`;
  }).join("");
  const pagas = d.vendas.filter(v => v.status === "Paga").length;
  cxEl("cx-corpo").innerHTML = cxFiltroPeriodo('<button type="button" class="btn btn-outline-secondary ml-auto" data-acao="imprimir">Imprimir</button>') + `
    <h2 class="cx-periodo">${d.inicio === d.fim ? "Fechamento de " + dataBr(d.inicio) : `Fechamento de ${dataBr(d.inicio)} a ${dataBr(d.fim)}`}</h2>
    ${abertas.length ? `<p class="alert alert-warning">${abertas.length} comanda(s) ainda aberta(s), ${cxReais(cxSomaTotais(abertas))} não recebidos. Não entram aqui.</p>` : ""}
    <div class="card"><div class="card-body p-0 table-responsive">
      <table class="table cx-conferencia mb-0">
        <thead><tr><th>Forma de pagamento</th><th>${cxEsc(loja)}</th><th>${cxEsc(assoc)}</th><th>Total</th></tr></thead>
        <tbody>${Object.entries(cx.dados.formas).map(([k, rot]) => linha(rot, d.caixas[loja].formas[k], d.caixas[assoc].formas[k])).join("")}
          ${linha(`Total (${pagas} comandas)`, d.caixas[loja].total, d.caixas[assoc].total, true)}</tbody>
      </table></div></div>
    ${d.troco ? `<p>Troco dado no período: <strong>${cxReais(d.troco)}</strong>. O dinheiro da tabela é o valor das vendas, sem o troco.</p>` : ""}
    ${d.descontos ? `<p class="cx-menos">Descontos dados no período: <strong>${cxReais(d.descontos)}</strong>. A tabela acima já está com eles; a lista abaixo mostra o preço cheio.</p>` : ""}
    <div class="card"><div class="card-header"><h3 class="card-title">O que foi vendido</h3></div>
      <div class="card-body">${categorias || '<p class="text-muted mb-0">Nada vendido neste período.</p>'}</div></div>`;
}

// ---------------------------------------------------------------- preços
function cxTelaPrecos() {
  cxEl("cx-corpo").innerHTML = `<div class="cx-precos-topo">
    <p class="text-muted m-0">Preço vazio = digitado na hora de vender (provas, bar com valor variável).</p>
    <button type="button" class="btn btn-primary" data-acao="novo-item"><i class="fas fa-plus mr-1" aria-hidden="true"></i>Novo item</button>
  </div><div class="card"><div class="card-body p-0 table-responsive">
    <table class="table table-sm mb-0"><thead><tr><th>Item</th><th>Preço</th><th>Preço de sócio</th><th></th></tr></thead>
    <tbody>${cx.dados.itens.map(i => `<tr data-item="${i.item_id}">
      <td>${cxEsc(i.nome)}<small class="d-block text-muted">${cxEsc(i.categoria)} · ${cxEsc(i.caixa)}</small></td>
      <td><input class="form-control preco" inputmode="decimal" value="${cxCampo(i.preco)}" placeholder="digitado na hora" aria-label="Preço de ${cxEsc(i.nome)}"></td>
      <td><input class="form-control preco-socio" inputmode="decimal" value="${cxCampo(i.preco_socio)}" placeholder="igual" aria-label="Preço de sócio de ${cxEsc(i.nome)}"></td>
      <td class="text-nowrap"><button type="button" class="btn btn-outline-secondary btn-sm" data-acao="preco">Salvar</button>
        <button type="button" class="btn btn-link btn-sm text-danger" data-acao="remover-item" data-nome="${cxEsc(i.nome)}">Tirar</button></td></tr>`).join("")}</tbody></table></div></div>`;
}

function cxAbrirNovoItem() {
  const categorias = [...new Set(cx.dados.itens.map(i => i.categoria))];
  const caixaDe = (cat) => (cx.dados.itens.find(i => i.categoria === cat) || {}).caixa || cx.dados.lista_caixas[0];
  const d = cxDialogo(`<form class="cx-form">
    <h2>Novo item</h2>
    <label for="cx-n-nome">Nome</label>
    <input id="cx-n-nome" class="form-control" autocomplete="off" maxlength="80" placeholder="Ex.: Água, Energético, Prova REINIT">
    <label for="cx-n-categoria" class="mt-3">Categoria</label>
    <select id="cx-n-categoria" class="form-control">
      ${categorias.map(c => `<option>${cxEsc(c)}</option>`).join("")}
      <option value="__nova">+ Criar categoria nova…</option>
    </select>
    <input id="cx-n-categoria-nova" class="form-control mt-2" autocomplete="off" maxlength="40" placeholder="Nome da categoria nova" hidden>
    <label for="cx-n-caixa" class="mt-3">Entra no caixa</label>
    <select id="cx-n-caixa" class="form-control">${cx.dados.lista_caixas.map(c => `<option>${cxEsc(c)}</option>`).join("")}</select>
    <div class="row mt-3">
      <div class="col-6"><label for="cx-n-preco">Preço</label><input id="cx-n-preco" class="form-control" inputmode="decimal" placeholder="digitado na hora"></div>
      <div class="col-6"><label for="cx-n-socio">Preço de sócio</label><input id="cx-n-socio" class="form-control" inputmode="decimal" placeholder="igual ao preço"></div>
    </div>
    <small class="text-danger d-block mt-2" id="cx-erro-dialogo"></small>
    <div class="cx-botoes"><button type="button" class="btn btn-outline-secondary" data-acao="fechar">Voltar</button>
    <button type="submit" class="btn btn-primary">Cadastrar item</button></div></form>`);
  const categoria = cxEl("cx-n-categoria"), nova = cxEl("cx-n-categoria-nova"), caixa = cxEl("cx-n-caixa");
  const ajustar = () => {
    nova.hidden = categoria.value !== "__nova";
    if (!nova.hidden) nova.focus();
    else caixa.value = caixaDe(categoria.value);
  };
  categoria.addEventListener("change", ajustar);
  categoria.value = categorias.includes(cx.categoria) ? cx.categoria : categorias[0];
  caixa.value = caixaDe(categoria.value);
  cxEl("cx-n-nome").focus();
  d.querySelector("form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const preco = cxCentavos(cxEl("cx-n-preco").value), socio = cxCentavos(cxEl("cx-n-socio").value);
    if (Number.isNaN(preco) || Number.isNaN(socio)) return cxEl("cx-erro-dialogo").textContent = "Preço inválido. Use por exemplo 12,50.";
    const r = await cxEnviar("/api/caixa/itens", {
      nome: cxEl("cx-n-nome").value, caixa: caixa.value,
      categoria: categoria.value === "__nova" ? nova.value : categoria.value,
      preco: preco || null, preco_socio: socio || null,
    });
    if (r.erro) return cxEl("cx-erro-dialogo").textContent = r.erro;
    cxFechar();
    await cxBuscarDados();
    cxTelaPrecos();
    cxAvisar("Item cadastrado. Já aparece na comanda.");
  });
}

function cxTirarItem(botao) {
  const linha = botao.closest("tr");
  const d = cxDialogo(`<form class="cx-form"><h2>Tirar da lista?</h2>
    <p><strong>${cxEsc(botao.dataset.nome)}</strong> some da comanda. As vendas já feitas continuam no histórico e no fechamento.</p>
    <small class="text-danger d-block" id="cx-erro-dialogo"></small>
    <div class="cx-botoes"><button type="button" class="btn btn-outline-secondary" data-acao="fechar">Voltar</button>
    <button type="submit" class="btn btn-primary">Tirar da lista</button></div></form>`);
  d.querySelector("form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const r = await cxEnviar(`/api/caixa/itens/${linha.dataset.item}/remover`, {});
    if (r.erro) return cxEl("cx-erro-dialogo").textContent = r.erro;
    cxFechar();
    await cxBuscarDados();
    cxTelaPrecos();
  });
}

// --------------------------------------------------------------- eventos
function cxCancelar(vendaId, vazia) {
  const enviar = async (motivo) => {
    const d = await cxEnviar(`/api/caixa/comandas/${vendaId}/cancelar`, { motivo });
    if (d.erro) return d.erro;
    cxFechar();
    cx.sujo = false;
    await cxBuscarDados();
    await cxIr(cx.tela === "comanda" ? "abertas" : cx.tela, true);
    cxAvisar("Comanda cancelada.");
  };
  if (vazia) enviar("").then(erro => erro && cxAvisar(erro, true));
  else cxPerguntar("Cancelar comanda", "Motivo do cancelamento", "Cancelar comanda", enviar);
}

const cxAcoes = {
  nova: () => {
    if (cx.tela === "comanda" && !cxPodeSair()) return;
    cxAvisar("");
    cxEditar({ venda_id: null, comanda: "", cliente_nome: "", socio: false, linhas: [] });
    cxEl("cx-cliente").focus();
  },
  abrir: (b) => {
    cxAvisar("");
    cxEditar(cxRascunhoDe(cx.dados.abertas.find(v => v.venda_id === b.dataset.venda)));
  },
  categoria: (b) => {
    cx.categoria = b.dataset.categoria;
    cx.busca = "";
    cxTelaComanda();
  },
  somar: (b) => {
    const item = cx.dados.itens.find(i => i.item_id === b.dataset.item);
    if (item.preco !== null) return cxAdicionar(item, cxPreco(item));
    cxPerguntar(item.nome, "Valor em reais", "Lançar", (texto) => {
      const v = cxCentavos(texto);
      if (!v) return "Digite um valor, por exemplo 12,50.";
      cxFechar();
      cxAdicionar(item, v);
    }, true);
  },
  mais: (b) => { cx.rascunho.linhas[b.dataset.linha].quantidade += 1; cxMudou(); },
  menos: (b) => {
    const l = cx.rascunho.linhas[b.dataset.linha];
    if (l.quantidade > 1) l.quantidade -= 1;
    else cx.rascunho.linhas.splice(b.dataset.linha, 1);
    cxMudou();
  },
  tirar: (b) => { cx.rascunho.linhas.splice(b.dataset.linha, 1); cxMudou(); },
  voltar: () => cxIr("abertas"),
  desconto: cxAbrirDesconto,
  gaveta: cxAbrirGaveta,
  "novo-item": cxAbrirNovoItem,
  "remover-item": cxTirarItem,
  sair: () => document.querySelector('.nav-link[data-view="inicio"]').click(),
  guardar: async (b) => {
    b.disabled = true;
    if (await cxGuardar()) {
      await cxIr("abertas", true);
      cxAvisar("Comanda guardada em aberto.");
    } else b.disabled = false;
  },
  pagar: async (b) => {
    if (!cx.rascunho.linhas.length) return cxAvisar("Lance pelo menos um item.", true);
    b.disabled = true;
    if (await cxGuardar()) { cxTelaComanda(); cxAbrirPagamento(); }
    else b.disabled = false;
  },
  cancelar: () => cxCancelar(cx.rascunho.venda_id, !cx.rascunho.linhas.length && !cx.rascunho.paga_em),
  "cancelar-paga": (b) => cxCancelar(b.dataset.venda, false),
  forma: (b) => {
    // Um toque põe nesta forma o que falta; o comum é pagar de um jeito só.
    const bloco = b.closest(".cx-pagar");
    const campo = b.nextElementSibling;
    let outros = 0;
    bloco.querySelectorAll("input[data-forma]").forEach(c => { if (c !== campo) outros += cxCentavos(c.value) || 0; });
    const resta = Number(bloco.dataset.devido) - outros;
    if (resta > 0) campo.value = cxCampo(resta);
    else {
      // Já estava tudo em outra forma: o toque troca de forma.
      bloco.querySelectorAll("input[data-forma]").forEach(c => c.value = "");
      campo.value = cxCampo(Number(bloco.dataset.devido));
    }
    cxConferir();
  },
  confirmar: cxConfirmarPagamento,
  fechar: cxFechar,
  periodo: (b) => { cx.periodo = { inicio: b.dataset.inicio, fim: b.dataset.fim }; cxIr(cx.tela, true); },
  detalhe: (b) => cxDetalhe(b.dataset.venda),
  reabrir: (b) => cxPerguntar("Corrigir comanda", "O que está errado? Fica registrado na Auditoria.", "Reabrir", async (motivo) => {
    const d = await cxEnviar(`/api/caixa/comandas/${b.dataset.venda}/reabrir`, { motivo });
    if (d.erro) return d.erro;
    cxFechar();
    await cxBuscarDados();
    cxEditar(cxRascunhoDe(d.comanda));
    cxAvisar("Comanda reaberta. Corrija e receba o pagamento de novo.");
  }),
  imprimir: () => {
    document.querySelectorAll(".cx-categoria").forEach(d => d.open = true);
    window.print();
  },
  preco: async (b) => {
    const linha = b.closest("[data-item]");
    const preco = cxCentavos(linha.querySelector(".preco").value);
    const precoSocio = cxCentavos(linha.querySelector(".preco-socio").value);
    if (Number.isNaN(preco) || Number.isNaN(precoSocio)) return cxAvisar("Preço inválido.", true);
    const d = await cxEnviar(`/api/caixa/itens/${linha.dataset.item}`, { preco, preco_socio: precoSocio });
    if (d.erro) return cxAvisar(d.erro, true);
    b.textContent = "Salvo";
    await cxBuscarDados();
  },
};

(function ligarCaixa() {
  const view = document.getElementById("view-caixa");
  if (!view) return;
  view.addEventListener("click", (e) => {
    if (!cx.dados) return;
    const aba = e.target.closest("[data-tela]");
    if (aba) return cxIr(aba.dataset.tela);
    const botao = e.target.closest("[data-acao]");
    if (botao && cxAcoes[botao.dataset.acao]) cxAcoes[botao.dataset.acao](botao);
  });
  view.addEventListener("input", (e) => {
    const c = e.target;
    if (c.closest(".cx-pagar") || c.id === "cx-recebido") return cxConferir();
    if (c.id === "cx-busca") { cx.busca = c.value; cxProdutos(); }
    if (c.id === "cx-busca-lista") { cx.buscaLista = c.value; cxLista(); }
    if (c.id === "cx-cliente") { cx.rascunho.cliente_nome = c.value; cx.sujo = true; }
  });
  view.addEventListener("change", (e) => {
    const c = e.target;
    if (c.id === "cx-socio") { cx.rascunho.socio = c.checked; cxMudou(); }
    if (c.dataset.qtd !== undefined) {
      const n = Number(c.value);
      if (Number.isInteger(n) && n > 0) cx.rascunho.linhas[c.dataset.qtd].quantidade = n;
      cxMudou();
    }
    if (c.id === "cx-inicio" || c.id === "cx-fim") {
      const inicio = cxEl("cx-inicio").value || cx.dados.hoje;
      const fim = cxEl("cx-fim")?.value || inicio;
      cx.periodo = { inicio, fim: fim < inicio ? inicio : fim };
      cxIr(cx.tela, true);
    }
  });
  window.addEventListener("beforeunload", (e) => { if (cx.sujo) e.preventDefault(); });
})();

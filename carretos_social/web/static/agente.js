/* Conversa com o agente (Fase 3): «Criar com IA» e «Publicar».
   Agente.init(caixa, {url, extra: () => FormData|null, onReply: resposta => …}) */
window.Agente = (function () {
  const esc = t => t.replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
  // só caminhos do próprio Studio («/…»): imagens (pré-visualizações), vídeos curtos e links (ex.: ▶ ouvir)
  const URL = "(\\/[A-Za-z0-9_\\-\\/.?=%;&]+)";
  const media = t => t
    .replace(new RegExp("!\\[([^\\]]*)\\]\\(" + URL + "\\.mp4\\)", "g"),
      '<video class="ag-media" src="$2.mp4" controls playsinline preload="metadata"></video>')
    .replace(new RegExp("!\\[([^\\]]*)\\]\\(" + URL + "\\)", "g"),
      '<a href="$2" target="_blank" rel="noopener"><img class="ag-media" src="$2" alt="" loading="lazy"></a>')
    .replace(new RegExp("\\[([^\\]]+)\\]\\(" + URL + "\\)", "g"), '<a class="gold" href="$2" target="_blank" rel="noopener">$1</a>');
  const inline = t => media(t).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/^#+ (.*)$/, "<b>$1</b>");
  const isRow = l => /^\s*\|.*\|\s*$/.test(l);
  const isSep = l => /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(l);
  const cells = l => l.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map(c => inline(c.trim()));
  function table(rows) {
    // tabela markdown → <table> (1.ª linha = cabeçalho quando há a linha «|---|»); quebra de linha nas células
    let head = null, body = rows;
    if (rows.length > 1 && isSep(rows[1])) { head = cells(rows[0]); body = rows.slice(2); }
    body = body.filter(r => !isSep(r));
    let h = '<div class="ag-tbl"><table>';
    if (head) h += "<thead><tr>" + head.map(c => "<th>" + c + "</th>").join("") + "</tr></thead>";
    const lab = i => head && head[i] ? ' data-h="' + head[i].replace(/<[^>]+>/g, "").replace(/"/g, "&quot;") + '"' : "";
    h += "<tbody>" + body.map(r => "<tr>" + cells(r).map((c, i) => "<td" + lab(i) + ">" + c + "</td>").join("") + "</tr>").join("") + "</tbody>";
    return h + "</table></div>";
  }
  function render(text) {
    const lines = esc(text).split("\n"), out = [];
    for (let i = 0; i < lines.length;) {
      if (isRow(lines[i]) && i + 1 < lines.length && (isRow(lines[i + 1]) || isSep(lines[i + 1]))) {
        const rows = [];
        while (i < lines.length && (isRow(lines[i]) || isSep(lines[i]))) rows.push(lines[i++]);
        out.push({ t: table(rows), tbl: true });
      } else out.push({ t: inline(lines[i++]) });
    }
    // as tabelas são blocos: sem «\n» à volta (a mensagem tem white-space:pre-wrap)
    return out.map((o, k) => o.t + (k < out.length - 1 && !o.tbl && !out[k + 1].tbl ? "\n" : "")).join("");
  }
  // a tabela tem de caber na largura da conversa: se nem com quebra de linha (palavras inteiras) couber,
  // passa a fichas empilhadas (uma por linha, «coluna: valor»)
  function fit(root) {
    (root || document).querySelectorAll(".ag-tbl").forEach(w => {
      if (!w.clientWidth) return;                       // separador escondido: mede-se quando aparecer
      w.classList.remove("stack");
      const t = w.querySelector("table");
      if (t.scrollWidth > w.clientWidth + 1) w.classList.add("stack");
    });
  }
  function md(el) { el.innerHTML = render(el.textContent); fit(el); }
  addEventListener("resize", () => fit());
  function init(box, opt) {
    const list = box.querySelector(".ag-msgs"), f = box.querySelector("form"), ta = f.querySelector("textarea");
    list.querySelectorAll("[data-md]").forEach(md);
    const end = () => { fit(list); list.scrollTop = list.scrollHeight; };
    function add(r, t) { const d = document.createElement("div"); d.className = "msg " + r; d.textContent = t; md(d); list.appendChild(d); end(); return d; }
    f.addEventListener("submit", async e => {
      e.preventDefault(); const t = ta.value.trim(); if (!t) return;
      add("user", t); ta.value = ""; const w = add("assistant", "…");
      const fd = (opt.extra && opt.extra()) || new FormData(); fd.set("mensagem", t);
      try {
        const r = await (await fetch(opt.url, { method: "POST", body: fd })).json();
        w.textContent = r.reply || r.erro || "Sem resposta."; md(w);
        if (opt.onReply) opt.onReply(r);
      } catch (err) { w.textContent = "Erro de ligação. Tente outra vez."; }
      end();
    });
    ta.addEventListener("keydown", e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); f.requestSubmit(); } });
    end();
    return { scroll: end };
  }
  return { init, render, fit };
})();

/* Conversa com o agente (Fase 3): «Criar com IA» e «Publicar».
   Agente.init(caixa, {url, extra: () => FormData|null, onReply: resposta => …}) */
window.Agente = (function () {
  function md(el) {
    const e = el.textContent.replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
    el.innerHTML = e.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/^#+ (.*)$/gm, "<b>$1</b>");
  }
  function init(box, opt) {
    const list = box.querySelector(".ag-msgs"), f = box.querySelector("form"), ta = f.querySelector("textarea");
    list.querySelectorAll("[data-md]").forEach(md);
    const end = () => { list.scrollTop = list.scrollHeight; };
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
  return { init };
})();

/* Cartões de progresso das criações (Fase 3). Progresso.init(elemento, "criar" | "publicar").
   Atualiza sozinho de 5 em 5 s enquanto houver criações a correr; o tempo passado conta ao segundo. */
window.Progresso = (function () {
  const hidden = () => { try { return JSON.parse(localStorage.getItem("pg-fechados") || "[]"); } catch (e) { return []; } };
  const hide = id => { try { const h = hidden(); h.push(id); localStorage.setItem("pg-fechados", JSON.stringify(h.slice(-60))); } catch (e) {} };
  const mmss = s => { s = Math.max(0, Math.round(s)); const m = Math.floor(s / 60); return m ? m + " min " + String(s % 60).padStart(2, "0") + " s" : s + " s"; };
  const esc = t => String(t == null ? "" : t).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  function html(c) {
    const run = c.status === "queued" || c.status === "running", bad = c.status === "failed";
    const steps = c.etapas.map((s, i) => {
      let cls = i < c.etapa || c.status === "done" ? "done" : i === c.etapa ? (bad ? "bad" : run ? "now" : "") : "";
      return `<div class="pg-step ${cls}"><i></i>${esc(s.nome)}</div>`;
    }).join("");
    let time = "";
    if (run) time = `<div class="pg-time" data-t0="${Date.now() / 1000 - c.decorrido}" data-eta="${c.estimado}">${c.na_fila ? "Na fila · " : ""}<span class="el">${mmss(c.decorrido)}</span> passados · faltam <span class="rem">${c.restante > 0 ? "~" + mmss(c.restante) : "só mais um pouco"}</span> <span>(${esc(c.estimado_txt)})</span></div>`;
    else if (c.status === "done") time = `<div class="pg-time">✓ Pronto em ${mmss(c.decorrido)}</div>`;
    let pre = "";
    if (c.pre && c.pre.tipo === "video") pre = `<div class="pg-pre"><video src="${esc(c.pre.url)}" ${c.pre.capa ? `poster="${esc(c.pre.capa)}"` : ""} controls playsinline preload="metadata"></video></div>`;
    else if (c.pre && c.pre.tipo === "imagem") pre = `<div class="pg-pre"><img src="${esc(c.pre.url)}" alt="pré-visualização"></div>`;
    let btns = "";
    if (c.abrir) btns += `<a class="btn primary" href="${esc(c.abrir)}">Abrir</a>`;
    if (c.aprovar) btns += `<form method="post" action="/post/${c.post_id}" data-confirm="${c.sem_musica ? "Vai sem música. Aprovar assim? (Para pôr música: «Para aprovar» → «🎵» ao lado do Aprovar.)" : "Aprovar esta publicação?"}"><input type="hidden" name="action" value="aprovar"><button class="btn">Aprovar</button></form>`;
    if (c.outra) btns += `<form method="post" action="${esc(c.outra)}"${c.outra_aviso ? ` data-confirm="${esc(c.outra_aviso)}"` : ""}><button class="btn">Outra versão</button></form>`;
    const fail = bad ? `<div class="pg-bad">✕ Falhou em «${esc(c.falhou_em)}»: ${esc(c.porque)}</div>` : "";
    return `<div class="pg-card" data-id="${c.id}"><div class="pg-top"><b>${esc(c.label)}</b>${run ? "" : `<button class="pg-x" title="Fechar" aria-label="Fechar">✕</button>`}</div>
      <div class="pg-steps">${steps}</div>${time}${fail}${pre}${btns ? `<div class="pg-btns">${btns}</div>` : ""}</div>`;
  }
  function init(el, onde) {
    let timer = null, sig = "";
    async function load() {
      let data = { cartoes: [] };
      try { data = await (await fetch("/progresso?onde=" + onde, { headers: { accept: "application/json" } })).json(); } catch (e) {}
      const h = hidden(), cards = (data.cartoes || []).filter(c => !h.includes(c.id) || c.status === "queued" || c.status === "running");
      const s = JSON.stringify(cards.map(c => [c.id, c.status, c.etapa]));
      if (s !== sig) {                       // só redesenha quando muda (não interrompe um vídeo a tocar)
        sig = s; el.innerHTML = cards.map(html).join("");
        el.querySelectorAll(".pg-x").forEach(b => b.onclick = () => { const c = b.closest(".pg-card"); hide(+c.dataset.id); c.remove(); });
      } else {
        cards.forEach(c => { const t = el.querySelector(`.pg-card[data-id="${c.id}"] .pg-time[data-eta]`); if (t) { t.dataset.t0 = Date.now() / 1000 - c.decorrido; t.dataset.eta = c.estimado; } });
      }
      clearTimeout(timer);
      if (cards.some(c => c.status === "queued" || c.status === "running")) timer = setTimeout(load, 5000);
    }
    setInterval(() => el.querySelectorAll(".pg-time[data-eta]").forEach(t => {
      const el2 = Date.now() / 1000 - +t.dataset.t0, rem = +t.dataset.eta - el2;
      t.querySelector(".el").textContent = mmss(el2);
      t.querySelector(".rem").textContent = rem > 0 ? "~" + mmss(rem) : "só mais um pouco";
    }), 1000);
    load();
    return { refresh: load };
  }
  return { init };
})();

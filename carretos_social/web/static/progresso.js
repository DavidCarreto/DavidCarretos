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
    let btns = "", ap = "";
    if (c.aprovar) {                       // aprovar aqui mesmo: data (sugerida), música e o motivo se faltar algo
      const story = c.formato === "story";
      let mus = "";
      if (c.sem_musica) mus = `<div class="pg-row"><select name="musica" class="pg-mus" aria-label="Música"><option value="">🎵 Sem música</option>${(c.musicas || []).map(t => `<option value="${esc(t.id)}" data-ouvir="${esc(t.ouvir)}">${esc(t.titulo)}</option>`).join("")}</select>${story ? `<select name="musica_segundos" class="pg-seg" hidden aria-label="Duração"><option value="10">10 s</option><option value="15" selected>15 s</option><option value="30">30 s</option><option value="60">60 s</option></select>` : ""}<audio class="pg-audio" controls preload="none" hidden></audio></div>`;
      ap = `<form class="pg-ap" data-post="${c.post_id}" data-seg="${story ? 15 : 30}">
        <div class="pg-row"><label class="pg-lbl">Publicar em</label><input type="datetime-local" name="quando" value="${esc(c.quando || "")}" required></div>
        ${c.quando_porque ? `<div class="pg-why">${esc(c.quando_porque)}</div>` : ""}${mus}
        ${c.legenda ? `<div class="pg-cap">${esc(c.legenda)}</div>` : ""}
        <div class="pg-msg" role="status"></div>
        <input type="hidden" name="agora" value="">
        <div class="pg-btns"><button class="btn gold pg-ok" data-semmus="${c.sem_musica ? 1 : 0}">✓ Aprovar</button><button type="button" class="btn pg-agora">⚡ Publicar agora</button>${c.abrir ? `<a class="btn" href="${esc(c.abrir)}">Abrir</a>` : ""}${c.outra ? `<button type="button" class="btn pg-outra" data-url="${esc(c.outra)}" data-aviso="${esc(c.outra_aviso || "")}">Outra versão</button>` : ""}</div></form>`;
    } else {
      if (c.ja) btns += `<span class="pg-ja">${esc(c.ja)}</span>`;
      if (c.abrir) btns += `<a class="btn primary" href="${esc(c.abrir)}">Abrir</a>`;
      if (c.outra) btns += `<form method="post" action="${esc(c.outra)}"${c.outra_aviso ? ` data-confirm="${esc(c.outra_aviso)}"` : ""}><button class="btn">Outra versão</button></form>`;
    }
    const fail = bad ? `<div class="pg-bad">✕ Falhou em «${esc(c.falhou_em)}»: ${esc(c.porque)}</div>` : "";
    return `<div class="pg-card" data-id="${c.id}"><div class="pg-top"><b>${esc(c.label)}</b>${run ? "" : `<button class="pg-x" title="Fechar" aria-label="Fechar">✕</button>`}</div>
      <div class="pg-steps">${steps}</div>${time}${fail}${pre}${ap}${btns ? `<div class="pg-btns">${btns}</div>` : ""}</div>`;
  }
  function wire(el, reload) {             // liga os cartões com «Aprovar» (música com leitor, data, envio sem sair)
    el.querySelectorAll("form.pg-ap").forEach(f => {
      const sel = f.querySelector(".pg-mus"), seg = f.querySelector(".pg-seg"), au = f.querySelector(".pg-audio");
      const ok = f.querySelector(".pg-ok"), msg = f.querySelector(".pg-msg");
      const play = () => {
        if (!sel) return;
        const o = sel.selectedOptions[0], on = !!sel.value;
        if (seg) seg.hidden = !on;
        ok.textContent = on ? "✓ Aprovar com música" : "✓ Aprovar";
        delete ok.dataset.armed;
        if (!(o && o.dataset.ouvir)) { au.pause(); au.hidden = true; au.removeAttribute("src"); return; }
        const src = o.dataset.ouvir + "?segundos=" + ((seg && seg.value) || f.dataset.seg);
        if (au.getAttribute("src") !== src) { au.pause(); au.src = src; }
        au.hidden = false;
      };
      if (sel) { sel.onchange = play; if (seg) seg.onchange = play; }
      const outra = f.querySelector(".pg-outra");
      if (outra) outra.onclick = async () => {
        if (outra.dataset.aviso && !outra.dataset.armed) { outra.dataset.armed = "1"; msg.textContent = "⚠ " + outra.dataset.aviso + " Carrega outra vez."; return; }
        outra.disabled = true; outra.textContent = "⏳ A pedir outra versão…";
        await fetch(outra.dataset.url, { method: "POST", headers: { accept: "application/json" } }); reload();
      };
      const agora = f.querySelector(".pg-agora");
      if (agora) agora.onclick = () => {
        if (!agora.dataset.armed) {
          agora.dataset.armed = "1"; agora.textContent = "⚡ Confirmar: publicar já";
          msg.textContent = "Vai sair já (dentro de 1 a 2 minutos), em vez da hora marcada. Carrega outra vez para confirmar.";
          return;
        }
        f.agora.value = "1"; ok.dataset.armed = "1"; f.requestSubmit(ok);
      };
      f.onsubmit = async e => {
        e.preventDefault();
        if (ok.dataset.semmus === "1" && !(sel && sel.value) && !ok.dataset.armed) {
          ok.dataset.armed = "1"; msg.textContent = "⚠ Vai sem música. Carrega outra vez para aprovar assim, ou escolhe a música em «🎵».";
          return;
        }
        ok.disabled = true; msg.textContent = "A aprovar…";
        let r = { ok: false, msg: "Erro de ligação. Tenta outra vez." };
        try { r = await (await fetch("/criar/aprovar/" + f.dataset.post, { method: "POST", body: new FormData(f) })).json(); } catch (err) {}
        msg.textContent = r.msg; msg.className = "pg-msg " + (r.ok ? "ok" : "bad");
        ok.disabled = false; delete ok.dataset.armed; f.agora.value = "";
        if (agora) { delete agora.dataset.armed; agora.textContent = "⚡ Publicar agora"; }
        if (r.ok) setTimeout(reload, 1500);
      };
    });
  }
  function init(el, onde) {
    let timer = null, sig = "";
    async function load() {
      let data = { cartoes: [] };
      try { data = await (await fetch("/progresso?onde=" + onde, { headers: { accept: "application/json" } })).json(); } catch (e) {}
      const h = hidden(), cards = (data.cartoes || []).filter(c => !h.includes(c.id) || c.status === "queued" || c.status === "running");
      const s = JSON.stringify(cards.map(c => [c.id, c.status, c.etapa, c.estado || "", c.formato || "", c.sem_musica || false]));
      if (s !== sig) {                       // só redesenha quando muda (não interrompe um vídeo a tocar)
        sig = s; el.innerHTML = cards.map(html).join(""); wire(el, load);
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

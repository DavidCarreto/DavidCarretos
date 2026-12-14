// «🎵 Música» ao lado do Aprovar (stories de imagem e vídeos sem música) e no «Criar»:
// - escolher uma faixa tira a pergunta «Vai sem música?» e o botão passa a «Aprovar com música»;
// - o leitor ao lado toca já o TRECHO que vai sair (o mesmo início e a mesma duração).
(function () {
  function player(box, sel, seg) {
    const audio = box.querySelector(".musica-audio");
    if (!audio) return;
    const opt = sel.selectedOptions[0];
    if (!(opt && opt.dataset.ouvir)) { audio.pause(); audio.hidden = true; audio.removeAttribute("src"); return; }
    const secs = (seg && seg.value) || box.dataset.seg || 15;
    const src = opt.dataset.ouvir + "?segundos=" + secs;
    if (audio.getAttribute("src") !== src) { audio.pause(); audio.src = src; }
    audio.hidden = false;
  }
  document.querySelectorAll("select.musica-sel").forEach(sel => {
    const box = sel.closest(".musica-box"), form = sel.closest("form");
    const btn = form && form.querySelector("button[data-musica]");
    const seg = box.querySelector(".musica-seg");
    const label = btn ? btn.textContent : "", ask = btn ? btn.dataset.confirm : "";
    const upd = () => {
      const on = !!sel.value;
      if (btn) {
        if (on) { delete btn.dataset.confirm; btn.textContent = label.replace("Aprovar", "Aprovar com música"); }
        else { btn.dataset.confirm = ask; btn.textContent = label; }
      }
      if (seg) seg.hidden = !on;
      player(box, sel, seg);
    };
    sel.addEventListener("change", upd);
    if (seg) seg.addEventListener("change", () => player(box, sel, seg));
    upd();
  });
})();

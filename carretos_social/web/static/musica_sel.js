// «🎵 Música» ao lado do Aprovar (stories de imagem e vídeos sem música): escolher uma faixa tira a pergunta
// «Vai sem música?» e o botão passa a «Aprovar com música»; «▶ ouvir» abre a faixa escolhida.
(function () {
  document.querySelectorAll("select.musica-sel").forEach(sel => {
    const form = sel.closest("form"), box = sel.closest(".musica-box");
    const btn = form && form.querySelector("button[data-musica]");
    const ouvir = box.querySelector(".musica-ouvir"), seg = box.querySelector(".musica-seg");
    if (!btn) return;
    const label = btn.textContent, ask = btn.dataset.confirm;
    sel.addEventListener("change", () => {
      const opt = sel.selectedOptions[0], on = !!sel.value;
      if (on) { delete btn.dataset.confirm; btn.textContent = label.replace("Aprovar", "Aprovar com música"); }
      else { btn.dataset.confirm = ask; btn.textContent = label; }
      if (ouvir) { ouvir.hidden = !(opt && opt.dataset.ouvir); if (!ouvir.hidden) ouvir.href = opt.dataset.ouvir; }
      if (seg) seg.hidden = !on;
    });
  });
})();

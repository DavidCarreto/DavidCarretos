/* Página do editor do Carretos Studio: liga os botões do Studio ao motor (window.EditorAdapter).
   O editor NUNCA publica: «Guardar» exporta, envia ao servidor, que grava uma NOVA VERSÃO e volta a «Para aprovar». */
(function () {
  const cfg = JSON.parse(document.getElementById("editor-config").textContent);
  const $ = (id) => document.getElementById(id);
  const status = (msg, bad) => { const s = $("ed-status"); s.textContent = msg; s.style.color = bad ? "var(--danger-text)" : (/^✓/.test(msg) ? "var(--success-text)" : "var(--text-muted)"); };
  const A = window.EditorAdapter;
  let busy = false;

  function fitWindow() {
    if (document.fullscreenElement || $("ed-wrap").classList.contains("ed-css-full")) {   // ecrã inteiro: o editor ocupa tudo menos as barras do Studio
      const c = $("ed-canvas");
      c.style.height = Math.max(400, Math.round(window.innerHeight - c.getBoundingClientRect().top - 12)) + "px";
      if (A.zoomPage) A.zoomPage();
      return;
    }
    // botões do Studio logo abaixo do cabeçalho e o editor a acabar no fundo da janela (nada fica de fora)
    try {
      for (let i = 0; i < 2; i++) {   // 2.ª volta: a página pode ter encolhido e o scroll mudado
        document.querySelector(".ed-bar").scrollIntoView({ block: "start" });
        const c = $("ed-canvas"), top = c.getBoundingClientRect().top;
        c.style.height = Math.max(460, Math.round(window.innerHeight - top - 10)) + "px";
      }
      if (A.zoomPage) A.zoomPage();   // a página inteira à vista com a altura nova
    } catch (e) { /* opcional */ }
  }
  window.addEventListener("resize", () => { clearTimeout(fitWindow.t); fitWindow.t = setTimeout(fitWindow, 200); });

  document.addEventListener("fullscreenchange", () => {
    $("ed-full").textContent = document.fullscreenElement ? "✕ Sair do ecrã inteiro" : "⛶ Ecrã inteiro";
    setTimeout(fitWindow, 120);
  });
  // ecrã inteiro: o do navegador; se o navegador recusar, a janela inteira por CSS (Esc ou ✕ para sair)
  const cssFull = (on) => {
    $("ed-wrap").classList.toggle("ed-css-full", on);
    $("ed-full").textContent = on ? "✕ Sair do ecrã inteiro" : "⛶ Ecrã inteiro";
    setTimeout(fitWindow, 120);
  };
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && $("ed-wrap").classList.contains("ed-css-full")) cssFull(false); });
  $("ed-full").onclick = async () => {
    if (document.fullscreenElement) return document.exitFullscreen();
    if ($("ed-wrap").classList.contains("ed-css-full")) return cssFull(false);
    try { await $("ed-wrap").requestFullscreen(); } catch (e) { cssFull(true); }
  };
  if ($("ed-voice-toggle")) $("ed-voice-toggle").onclick = () => {
    const r = $("ed-voice-row"); r.style.display = r.style.display === "none" ? "flex" : "none"; fitWindow();
    if (r.style.display !== "none") $("ed-voice-text").focus();
  };

  async function start() {
    if (cfg.kind === "video") {
      const sup = await A.supports();
      if (!sup.video) { status("✕ " + sup.reason, true); $("ed-save").disabled = true; }
    }
    if (cfg.evaluation) $("ed-eval").style.display = "block";
    try {
      status("A abrir o editor…");
      fitWindow();   // logo de início: botões do Studio no topo da janela e o editor inteiro à vista
      await A.open($("ed-canvas"), cfg);
      if (!$("ed-save").disabled) status("Pronto. Edite e carregue em «Guardar como nova versão».");
      fitWindow();
    } catch (e) {
      status("✕ Não foi possível abrir o editor: " + e.message, true);
      console.error(e);
    }
  }

  async function post(url, data) {
    const r = await fetch(url, { method: "POST", body: data, credentials: "same-origin" });
    const j = await r.json().catch(() => ({}));
    if (!r.ok || j.erro) throw new Error(j.erro || ("erro " + r.status));
    return j;
  }

  $("ed-format").onchange = (e) => { const f = cfg.formats.find((x) => x.id === e.target.value); if (f) A.setFormat(f.w, f.h); };
  const safe = async (fn, ok) => { try { await fn(); status(ok); } catch (e) { status("✕ " + e.message, true); } };
  $("ed-logo").onclick = () => safe(() => A.addImage(cfg.logo, { ratio: cfg.logo_ratio || 0.12 }), "✓ Logótipo acrescentado (em cima, durante todo o vídeo).");
  $("ed-intro").onclick = () => safe(() => A.addText(cfg.intro_text, { title: true, at: 0, duration: 2.5 }),
    cfg.kind === "video" ? `✓ Abertura acrescentada: «${cfg.intro_text}» (0–2,5 s).` : `✓ Texto «${cfg.intro_text}» acrescentado.`);
  $("ed-outro").onclick = () => safe(() => A.addText(cfg.outro_text, { title: true, at: Math.max(0, (cfg.duration || 10) - 3), duration: 3 }),
    cfg.kind === "video" ? `✓ Fecho acrescentado: «${cfg.outro_text}» (últimos 3 s).` : `✓ Texto «${cfg.outro_text}» acrescentado.`);

  $("ed-voice").onclick = async () => {
    const text = $("ed-voice-text").value.trim();
    if (!text) return status("Escreva o texto da locução.", true);
    try {
      const sel = $("ed-voice-name"), vname = sel ? sel.options[sel.selectedIndex].text.split(" · ")[0] : "";
      status(`A gerar a locução (${vname || "voz da conta"}, pelo servidor)…`);
      const fd = new FormData(); fd.append("texto", text); fd.append("conta", cfg.account); if (sel) fd.append("voz", sel.value);
      const j = await post("/editor/voz", fd);
      await A.addAudio(j.url);
      status(`✓ Locução acrescentada (${j.seconds}s). Ajuste-a na linha do tempo.`);
    } catch (e) { status("✕ Locução: " + e.message, true); }
  };

  $("ed-captions").onclick = async () => {
    try {
      status("A transcrever o vídeo (no servidor, gratuito; pode demorar 1 a 2 minutos)…");
      const r = await fetch(`/editor/legendas/${cfg.media_id}`, { credentials: "same-origin" });
      const j = await r.json();
      if (!r.ok || j.erro) throw new Error(j.erro || r.status);
      const n = A.addCaptions(j.segmentos);
      status(`✓ ${n} legenda(s) acrescentadas como texto editável.`);
    } catch (e) { status("✕ Legendas: " + e.message, true); }
  };

  let armed = 0;
  $("ed-save").onclick = async () => {
    if (busy) return;
    if (Date.now() - armed > 30000) {           // confirmação dentro da página (sem a janela do navegador)
      armed = Date.now();
      status("⚠ Guardar como nova versão e voltar a «Para aprovar»? Carregue outra vez para confirmar.");
      return;
    }
    armed = 0; busy = true; $("ed-save").disabled = true;
    try {
      status("A exportar…");
      const out = await A.exportFile((p) => status(`A exportar… ${Math.round(p * 100)}%`));
      status("A enviar para o Studio…");
      const fd = new FormData();
      fd.append("ficheiro", out.blob, "editado" + out.ext); fd.append("post", cfg.post_id);
      const j = await post(`/editor/${cfg.media_id}/guardar`, fd);
      status("✓ Guardado como nova versão. A abrir a publicação…");
      location.href = j.url;
    } catch (e) {
      status("✕ Não foi possível guardar: " + e.message, true);
      busy = false; $("ed-save").disabled = false;
    }
  };

  start();
})();

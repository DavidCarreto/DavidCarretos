/* Adaptador IMG.LY CreativeEditor SDK (CE.SDK, web) para o editor do Carretos Studio.
 *
 * Interface comum (igual para qualquer motor; ver studio-editor.js):
 *   EditorAdapter.supports()                       → {video: bool, reason: string}
 *   EditorAdapter.open(el, opts)                   → abre o editor com o ficheiro (opts.url, opts.kind, opts.license…)
 *   EditorAdapter.setFormat(w, h)                  → formato da página (9:16, 1:1, 4:5, 16:9)
 *   EditorAdapter.addImage(url) / addAudio(url) / addText(texto, {at, duration, title})
 *   EditorAdapter.addCaptions(segmentos)           → legendas como texto editável na linha do tempo
 *   EditorAdapter.exportFile(onProgress)           → {blob, ext}
 * A IA da IMG.LY (AI Gateway, paga à parte) NÃO é usada: voz e legendas vêm do servidor do Studio.
 */
(function () {
  let cesdk = null, engine = null, kind = "video";
  // O motor resolve endereços relativos a partir do CDN da IMG.LY: os ficheiros do Studio vão sempre como absolutos.
  const abs = (url) => new URL(url, location.origin).href;
  let mainBlock = null, assetsP = null;
  const roles = new Map();   // bloco → "logo" | "title" | "caption" (para voltar a arrumar ao mudar de formato)
  const alive = (b) => { try { return engine.block.isValid(b); } catch (e) { return false; } };

  function enableUi() {
    // Liga os elementos da interface (linha do tempo, painel de ferramentas, inspetor), se a versão os tiver como
    // funcionalidades que se ligam/desligam. Cada chamada é opcional (versões diferentes do CE.SDK).
    const ids = ["ly.img.video.timeline", "ly.img.timeline", "ly.img.dock", "ly.img.inspector", "ly.img.inspectorBar",
                 "ly.img.navigation.bar", "ly.img.canvas.bar", "ly.img.canvas.menu", "ly.img.video.clip",
                 "ly.img.text", "ly.img.crop", "ly.img.trim", "ly.img.delete", "ly.img.duplicate"];
    try { if (cesdk.feature && cesdk.feature.enable) cesdk.feature.enable(ids, true); } catch (e) { console.info("feature.enable", e.message); }
    try { if (cesdk.ui && cesdk.ui.setPanelPosition) cesdk.ui.setPanelPosition("//ly.img.panel/inspector", "right"); } catch (e) { /* opcional */ }
  }

  function pageDuration() {
    try { return engine.block.getDuration(page()); } catch (e) { return 0; }
  }

  function fitMain() {
    // ajusta o vídeo/imagem original ao formato novo (cobre a página, sem sair para fora)
    if (!mainBlock) return;
    try { if (engine.block.fillParent) { engine.block.fillParent(mainBlock); return; } } catch (e) { /* segue */ }
    try {
      const p = page(), pw = engine.block.getWidth(p), ph = engine.block.getHeight(p);
      const w = engine.block.getWidth(mainBlock), h = engine.block.getHeight(mainBlock);
      const s = Math.max(pw / w, ph / h);
      engine.block.setWidth(mainBlock, w * s); engine.block.setHeight(mainBlock, h * s);
      engine.block.setPositionX(mainBlock, (pw - w * s) / 2); engine.block.setPositionY(mainBlock, (ph - h * s) / 2);
    } catch (e) { console.info("ajustar ao formato", e.message); }
  }

  function fitTime(block, at, duration) {
    // os blocos acrescentados nunca passam do fim do vídeo (senão a exportação fica à espera)
    if (kind !== "video") return;
    const total = pageDuration();
    try {
      const start = Math.max(0, Math.min(at || 0, Math.max(0, total - 0.5)));
      const dur = Math.max(0.3, Math.min(duration || total || 3, (total || 3) - start));
      engine.block.setTimeOffset(block, start);
      engine.block.setDuration(block, dur);
    } catch (e) { /* opcional */ }
  }

  function page() {
    const pages = engine.scene.getPages ? engine.scene.getPages() : [];
    return (engine.scene.getCurrentPage && engine.scene.getCurrentPage()) || pages[0];
  }

  async function supports() {
    if (!("VideoEncoder" in window) || !("AudioEncoder" in window)) {
      return { video: false, reason: "Este navegador não tem WebCodecs (necessário para exportar vídeo). Use o Google Chrome ou o Microsoft Edge atualizados, no computador." };
    }
    try {
      const r = await VideoEncoder.isConfigSupported({ codec: "avc1.640028", width: 1080, height: 1920, bitrate: 8e6, framerate: 30 });
      if (!r.supported) return { video: false, reason: "O navegador não consegue codificar vídeo H.264 em 1080p (WebCodecs). Atualize o Chrome ou use outro computador." };
    } catch (e) {
      return { video: false, reason: "Não foi possível verificar a exportação de vídeo: " + e.message };
    }
    return { video: true, reason: "" };
  }

  async function open(el, opts) {
    kind = opts.kind;
    const base = `https://cdn.img.ly/packages/imgly/cesdk-js/${opts.version}`;
    const mod = await import(`${base}/index.js`);
    const CreativeEditorSDK = mod.default || mod.CreativeEditorSDK;
    const config = {
      license: opts.license || undefined,          // sem licença: modo de avaliação (com marca de água da IMG.LY)
      userId: opts.userId,
      baseURL: `${base}/assets`,
      locale: "pt",
      theme: "dark",
      role: "Creator",
      callbacks: { onUpload: "local" },
      i18n: { pt: opts.translations || {} },     // português de Portugal (o que faltar aparece em inglês)
    };
    cesdk = await CreativeEditorSDK.create(el, config);
    engine = cesdk.engine;
    try { cesdk.i18n && cesdk.i18n.setTranslations && cesdk.i18n.setTranslations({ pt: opts.translations || {} }); } catch (e) { /* versões antigas */ }
    // Interface completa (linha do tempo, painel de ferramentas, inspetor): configuração do Starter Kit oficial.
    // Sem isto, a partir da 1.84 o editor abre só com a tela, sem barras nem painéis.
    if (window.ImglyStarterKit) {
      await cesdk.addPlugin({ name: "carretos-studio-editor", version: opts.version,
                              initialize: ({ cesdk: c }) => window.ImglyStarterKit.setup(c, kind) });
      assetsP = window.ImglyStarterKit.assets(cesdk, base, kind);   // em paralelo com o carregamento do vídeo
    } else {
      try { await cesdk.addDefaultAssetSources(); } catch (e) { console.info("assets", e); }
      try { await cesdk.addDemoAssetSources({ sceneMode: kind === "video" ? "Video" : "Design", withUploadAssetSources: true }); }
      catch (e) { console.info("Recursos de demonstração da IMG.LY: " + e.message); }
      enableUi();
    }
    // pelo EDITOR (cesdk.*) e não só pelo motor: assim a interface fica no modo certo (vídeo: linha do tempo)
    if (kind === "video") {
      if (cesdk.createFromVideo) await cesdk.createFromVideo(abs(opts.url));
      else await engine.scene.createFromVideo(abs(opts.url));
    } else {
      if (cesdk.createFromImage) await cesdk.createFromImage(abs(opts.url));
      else await engine.scene.createFromImage(abs(opts.url));
    }
    mainBlock = (engine.block.getChildren(page()) || [])[0] || null;   // o vídeo/imagem original
    analyzeMedia(opts.url);   // em segundo plano
    capTimeline(el); setTimeout(() => capTimeline(el), 2500);
    if (assetsP) assetsP.catch(() => {});
    document.addEventListener("keydown", onDeleteKey, true);
    if (kind === "video") {   // repetição desligada por omissão
      try { engine.block.setLooping(page(), false); } catch (e) { /* opcional */ }
      try { engine.block.setBool(page(), "playback/looping", false); } catch (e) { /* opcional */ }
    }   // em qualquer sítio da página (também logo após «Dividir clip»)
    watchNewBlocks();
    return cesdk;
  }

  function setFormat(w, h) {
    const p = page();
    // elementos da biblioteca (textos, formas…): guardam a posição relativa e voltam a caber na página nova
    const ow = engine.block.getWidth(p), oh = engine.block.getHeight(p);
    const free = (engine.block.getChildren(p) || []).filter((b) => b !== mainBlock && !roles.has(b) && !auto.has(b) && alive(b)
      && !/audio|track/.test(engine.block.getType(b))).map((b) => ({ b,
        cx: (engine.block.getPositionX(b) + frameW(b) / 2) / ow, cy: (engine.block.getPositionY(b) + frameH(b) / 2) / oh }));
    engine.block.setWidth(p, w);
    engine.block.setHeight(p, h);
    fitMain();
    relayout();
    for (const f of free) {
      try {
        const fw = Math.min(frameW(f.b), w * 0.9);
        if (frameW(f.b) > w * 0.9) engine.block.setWidth(f.b, fw);
        const fh = frameH(f.b);
        engine.block.setPositionX(f.b, Math.round(Math.max(0, Math.min(w - fw, f.cx * w - fw / 2))));
        engine.block.setPositionY(f.b, Math.round(Math.max(0, Math.min(h - fh, f.cy * h - fh / 2))));
      } catch (e) { /* opcional */ }
    }
    // no formato novo, os que ficaram encavalitados noutro elemento vão para um lugar livre
    if (AUTO_ARRANGE) arrangeAll();   // os arrumados automaticamente: disposição nova para este formato (a mesma sempre que se volta a ele)
    zoomPage();
  }

  function frameW(b) {
    try { return engine.block.getFrameWidth(b); } catch (e) { try { return engine.block.getWidth(b); } catch (e2) { return 0; } }
  }

  function frameH(b) {
    try { return engine.block.getFrameHeight(b); } catch (e) { try { return engine.block.getHeight(b); } catch (e2) { return 0; } }
  }

  function relayout() {
    // arruma logótipo (topo), abertura/fecho (logo abaixo do logótipo) e legendas (em baixo, dentro da página)
    // em qualquer formato: 9:16, 1:1, 4:5 ou 16:9
    const p = page(), pw = engine.block.getWidth(p), ph = engine.block.getHeight(p);
    const margin = Math.round(Math.min(pw, ph) * 0.05);
    let top = margin;
    for (const [b, r] of roles) {
      if (!alive(b)) { roles.delete(b); continue; }
      if (r !== "logo") continue;
      const ratio = engine.block.getHeight(b) / Math.max(1, engine.block.getWidth(b));
      const w = Math.round(pw > ph ? Math.min(pw * 0.22, ph * 0.18 / Math.max(ratio, 0.01))
                                   : Math.min(pw * 0.5, ph * 0.35 / Math.max(ratio, 0.01)));
      engine.block.setWidth(b, w); engine.block.setHeight(b, Math.round(w * ratio));
      // 16:9: logótipo no canto de cima à esquerda (o centro do vídeo fica livre)
      engine.block.setPositionX(b, pw > ph ? margin : Math.round((pw - w) / 2)); engine.block.setPositionY(b, margin);
      top = Math.max(top, margin + Math.round(w * ratio) + Math.round(margin * 0.6));
    }
    for (const [b, r] of roles) {
      if (r === "logo" || !alive(b)) continue;
      const landTitle = pw > ph && r === "title";   // 16:9: abertura/fecho no canto de cima à direita, com fundo
      engine.block.setWidth(b, Math.round(pw * (landTitle ? 0.4 : 0.86)));
      engine.block.setPositionX(b, Math.round(landTitle ? pw * 0.6 - margin : pw * 0.07));
      // em 16:9 a página é baixa: letra pela menor dimensão, para não ficar minúscula nem tapar tudo
      const base = r === "title" ? 22 : 14, k = pw > ph ? 0.85 : Math.min(1, ph / pw * 0.9 + 0.1);
      try { engine.block.setTextFontSize(b, Math.round(base * k)); } catch (e) { /* opcional */ }
      // 16:9: o topo do vídeo costuma ter o título do próprio vídeo; a abertura vai para o terço de baixo
      if (r === "title") engine.block.setPositionY(b, pw > ph ? margin + 18 : top + Math.round(margin * 0.6) + 18);
      else engine.block.setPositionY(b, Math.max(top, ph - frameH(b) - margin * 1.5));
    }
  }

  const NAMES = { Title: "Título", Headline: "Título principal", Subtitle: "Subtítulo", Text: "Texto", Paragraph: "Parágrafo",
                  Body: "Texto", Caption: "Legenda", Quote: "Citação", Shape: "Forma", Sticker: "Autocolante", Image: "Imagem",
                  Video: "Vídeo", Audio: "Áudio", Fashion: "Moda", Outlines: "Contornos", Show: "Espetáculo",
                  Colors: "Cores", COLORS: "Cores", TITLE: "Título", Ellipse: "Elipse", Rectangle: "Retângulo",
                  Star: "Estrela", Polygon: "Polígono", Line: "Linha", Triangle: "Triângulo", Circle: "Círculo",
                  Square: "Quadrado", Arrow: "Seta", Heart: "Coração", Group: "Grupo", Graphic: "Gráfico" };

  function clampTime(b) {
    // nada pode passar do fim do vídeo (formas e textos novos entram com 5 s, mesmo num vídeo de 4 s)
    if (kind !== "video" || b === mainBlock) return;
    const total = pageDuration();
    try {
      if (!total || !engine.block.supportsDuration(b)) return;
      const off = engine.block.getTimeOffset(b), dur = engine.block.getDuration(b);
      if (off + dur <= total + 0.01) return;
      // passa do fim: puxa-o para trás para caber inteiro (com o cursor no fim, ficava só com o último segundo)
      const d = Math.min(dur, total);
      engine.block.setTimeOffset(b, Math.max(0, Math.min(off, total - d)));
      engine.block.setDuration(b, Math.max(0.3, Math.min(d, total - engine.block.getTimeOffset(b))));
    } catch (e) { /* opcional */ }
  }

  function fitNewText(b) {
    // textos da biblioteca: tamanho relativo à página e ao estilo, sem sair da página nem partir palavras
    try {
      const p = page(), pw = engine.block.getWidth(p), ph = engine.block.getHeight(p), small = Math.min(pw, ph);
      const fs = () => { try { return Math.max(...engine.block.getTextFontSizes(b)); } catch (e) { return engine.block.getFloat(b, "text/fontSize"); } };
      const setFs = (v) => { try { engine.block.setTextFontSize(b, v); } catch (e) { engine.block.setFloat(b, "text/fontSize", v); } };
      const cur = fs();
      const want = Math.round(small * 0.045);                 // ≈ 49 pt em 1080
      if (cur && cur < want * 0.4) setFs(Math.round(want));   // só os que entram minúsculos (as chamadas seguintes só encolhem)
      // mede o texto sem quebras (largura automática) e encolhe até a palavra mais comprida caber em 84% da página
      let measured = false;
      try {
        engine.block.setWidthMode(b, "Auto");
        for (let i = 0; i < 14; i++) {
          const fw = engine.block.getFrameWidth(b); measured = fw > 0;
          if (!measured || fw <= pw * 0.84) break;
          // cabe noutra linha? só encolhe se a palavra mais comprida não couber sozinha
          const words = (engine.block.getString(b, "text/text") || "").split(/\s+/).filter(Boolean);
          const longest = Math.max(...words.map((w) => w.length), 1), total = Math.max(1, words.join(" ").length);
          if (fw * longest / total <= pw * 0.84 && words.length > 1) break;
          setFs(Math.max(8, Math.round(fs() * 0.88)));
        }
        const fw = engine.block.getFrameWidth(b);
        engine.block.setWidthMode(b, "Absolute");
        engine.block.setWidth(b, Math.round(Math.min(pw * 0.84, Math.max(fw + 4, pw * 0.3))));
      } catch (e) { measured = false; }
      if (!measured) {   // alternativa: estimativa pelo número de letras
        engine.block.setWidth(b, Math.round(pw * 0.84));
        const longest = Math.max(...(engine.block.getString(b, "text/text") || "").split(/\s+/).map((w) => w.length), 1);
        for (let i = 0; i < 12 && longest * fs() * 0.8 > pw * 0.84; i++) setFs(Math.max(8, Math.round(fs() * 0.85)));
      }
      engine.block.setPositionX(b, Math.round((pw - engine.block.getWidth(b)) / 2));
      for (let i = 0; i < 10 && (engine.block.getFrameHeight(b) || 0) > ph * 0.22; i++) setFs(Math.max(8, Math.round(fs() * 0.88)));
      const h = engine.block.getFrameHeight(b) || 0;
      if (engine.block.getPositionY(b) + h > ph) engine.block.setPositionY(b, Math.max(0, Math.round((ph - h) / 2)));
      // texto simples preto em cima de vídeo escuro: passa a branco (os estilos com fundo/caixa ficam como estão)
      try {
        const hasBg = engine.block.getBool(b, "backgroundColor/enabled");
        const c = (engine.block.getTextColors(b) || [])[0];
        if (!hasBg && c && c.r !== undefined && (0.3 * c.r + 0.59 * c.g + 0.11 * c.b) < 0.25) engine.block.setTextColor(b, { r: 1, g: 1, b: 1, a: 1 });
      } catch (e) { /* opcional */ }
    } catch (e) { console.info("tamanho do texto", e.message); }
  }

  function isVideoClip(b) {
    try { const f = engine.block.getFill(b); return /fill\/video/.test(engine.block.getType(f)); } catch (e) { return false; }
  }

  const SHAPES = { ellipse: "Elipse", rect: "Retângulo", star: "Estrela", polygon: "Polígono", line: "Linha", vector_path: "Forma" };

  function rename(b, type) {
    // nome em português na linha do tempo: tradução do nome da biblioteca; sem nome, o próprio texto ou o tipo de forma
    if (!alive(b)) return;
    try {
      const n = (engine.block.getName(b) || "").trim();
      let txt = ""; if (/text/.test(type)) txt = (engine.block.getString(b, "text/text") || "").trim().split(/\n/)[0].slice(0, 30);
      let shape = ""; try { shape = SHAPES[engine.block.getType(engine.block.getShape(b)).split("/").pop()] || ""; } catch (e) { /* sem forma */ }
      const want = NAMES[n] || (!n || n === txt ? (NAMES[txt] || NAMES[txt.charAt(0) + txt.slice(1).toLowerCase()] || "") : "")
                   || (n === "Ellipse" || !n ? shape : "") || (!n ? txt : "");
      if (want && want !== n) engine.block.setName(b, want);
    } catch (e) { /* opcional */ }
  }

  let busy = [];   // faixas (frações da altura do original) com texto do próprio vídeo/imagem

  async function analyzeMedia(url) {
    // procura no original as faixas horizontais com texto (muitas arestas fortes), para os textos novos as evitarem.
    // Filmagens normais (arestas por todo o lado) são ignoradas.
    const W = 192;   // resolução suficiente para apanhar subtítulos finos
    const rowsOf = (src, w, h) => {
      const H = Math.max(8, Math.round(W * h / Math.max(1, w)));
      const c = document.createElement("canvas"); c.width = W; c.height = H;
      const g = c.getContext("2d", { willReadFrequently: true }); g.drawImage(src, 0, 0, W, H);
      const d = g.getImageData(0, 0, W, H).data, rows = [];
      for (let y = 0; y < H; y++) {
        let e = 0;
        for (let x = 1; x < W; x++) {
          const i = (y * W + x) * 4, j = i - 4;
          const a = d[i] * 0.3 + d[i + 1] * 0.59 + d[i + 2] * 0.11, b = d[j] * 0.3 + d[j + 1] * 0.59 + d[j + 2] * 0.11;
          if (Math.abs(a - b) > 50) e++;
        }
        rows.push(e / W);
      }
      return rows;
    };
    const frames = [];
    try {
      if (kind === "video") {
        const v = document.createElement("video"); v.muted = true; v.preload = "auto"; v.src = abs(url);
        await new Promise((ok, ko) => { v.onloadeddata = ok; v.onerror = ko; setTimeout(ko, 8000); });
        for (const t of [0.4, 1.2, v.duration * 0.5, v.duration * 0.85]) {
          v.currentTime = Math.min(t, Math.max(0, v.duration - 0.1));
          await new Promise((ok) => { v.onseeked = ok; setTimeout(ok, 3000); });
          frames.push(rowsOf(v, v.videoWidth, v.videoHeight));
        }
      } else {
        const im = new Image(); im.src = abs(url);
        await new Promise((ok, ko) => { im.onload = ok; im.onerror = ko; setTimeout(ko, 8000); });
        frames.push(rowsOf(im, im.naturalWidth, im.naturalHeight));
      }
    } catch (e) { console.info("análise do original", e && e.message); return; }
    const H = frames[0].length, rows = frames[0].map((_, y) => Math.max(...frames.map((f) => f[y] || 0)));
    const hot = rows.map((r) => r > 0.045);
    if (hot.filter(Boolean).length > H * 0.5) return;   // filmagem com muito detalhe: não dá para adivinhar
    const bands = [];
    for (let y = 0; y < H; y++) {
      if (!hot[y]) continue;
      let z = y; while (z + 1 < H && (hot[z + 1] || (z + 2 < H && hot[z + 2]) || (z + 3 < H && hot[z + 3]))) z++;
      bands.push([Math.max(0, y / H - 0.02), Math.min(1, (z + 1) / H + 0.02)]); y = z;
    }
    busy = bands;
    console.info("faixas com texto no original: " + (bands.map((b) => b.map((x) => Math.round(x * 100) + "%").join("–")).join(" | ") || "nenhuma"));
  }

  function busyBoxes() {
    // as faixas do original no sítio onde o original está agora na página (depois de cortar/ajustar ao formato)
    if (!busy.length || !mainBlock || !alive(mainBlock)) return [];
    const m = box(mainBlock), pw = engine.block.getWidth(page());
    return m ? busy.map(([a, z]) => ({ x: 0, y: m.y + a * m.h, w: pw, h: (z - a) * m.h })) : [];
  }

  function box(b) {
    try { return { x: engine.block.getPositionX(b), y: engine.block.getPositionY(b), w: frameW(b), h: frameH(b) }; }
    catch (e) { return null; }
  }

  function overlaps(b, others) {
    const m = box(b); if (!m) return false;
    return others.some((o) => Math.min(m.x + m.w, o.x + o.w) - Math.max(m.x, o.x) > 4 && Math.min(m.y + m.h, o.y + o.h) - Math.max(m.y, o.y) > 4);
  }

  // Arrumação automática dos elementos da biblioteca (textos, formas, autocolantes): toda de uma vez, do maior para o
  // menor, cada um num lugar livre que não toque nos já arrumados, nos do Studio (logótipo, abertura, legendas) nem no
  // texto do próprio vídeo/imagem. Um elemento que a pessoa arrastou deixa de ser arrumado (fica onde ela o pôs).
  const AUTO_ARRANGE = false;
  const auto = new Set(), placedAt = new Map();
  let arrangeT = null;
  const scheduleArrange = (ms = 1300) => { clearTimeout(arrangeT); arrangeT = setTimeout(arrangeAll, ms); };

  function findSpot(me, obstacles, pw, ph) {
    const gap = Math.round(ph * 0.012);
    const area = (x, y) => {
      let t = 0;
      for (const o of obstacles) {
        const ix = Math.min(x + me.w, o.x + o.w) - Math.max(x, o.x), iy = Math.min(y + me.h + gap, o.y + o.h + gap) - Math.max(y - gap, o.y - gap);
        if (ix > 0 && iy > 0) t += ix * iy * (o.k || 10);
      }
      return t;
    };
    const m = Math.round(pw * 0.05), cx = Math.round(Math.max(0, (pw - me.w) / 2));
    const xs = me.w < pw * 0.7 ? [cx, m, Math.round(Math.max(0, pw - me.w - m))] : [cx];
    const ys = [];
    for (let f = 0.12; f <= 0.34; f += 0.01) ys.push(f);
    for (let f = 0.62; f <= 0.88; f += 0.01) ys.push(f);
    for (let f = 0.35; f <= 0.61; f += 0.02) ys.push(f);   // centro: só se o resto estiver ocupado
    let best = { x: cx, y: Math.round(Math.max(0, (ph - me.h) / 2)) }, bestArea = Infinity;
    for (const fy of ys) {
      const y = Math.round(Math.max(0, Math.min(ph - me.h, ph * fy)));
      for (const x of xs) {
        const a2 = area(x, y);
        if (a2 < bestArea) { bestArea = a2; best = { x, y }; }
        if (a2 === 0) return best;
      }
    }
    return best;
  }

  function keepInside(b) {
    // só garante que o elemento fica dentro da página (com margem); não o muda de sítio se já estiver dentro
    if (!alive(b)) return;
    try {
      const p = page(), pw = engine.block.getWidth(p), ph = engine.block.getHeight(p), m = Math.round(Math.min(pw, ph) * 0.03);
      let { x, y, w, h } = box(b);
      if (w > pw - 2 * m) { const k = (pw - 2 * m) / w; engine.block.setWidth(b, w * k); if (!/text/.test(engine.block.getType(b))) engine.block.setHeight(b, h * k); w = frameW(b); h = frameH(b); }
      const nx = Math.max(m, Math.min(pw - w - m, x)), ny = Math.max(m, Math.min(ph - h - m, y));
      if (nx !== x) engine.block.setPositionX(b, Math.round(nx));
      if (ny !== y) engine.block.setPositionY(b, Math.round(ny));
    } catch (e) { /* opcional */ }
  }

  function arrangeAll() {
    try {
      const p = page(), pw = engine.block.getWidth(p), ph = engine.block.getHeight(p);
      const kids = (engine.block.getChildren(p) || []).filter((b) => b !== mainBlock && alive(b)
        && !/audio|track/.test(engine.block.getType(b)));
      for (const b of [...auto]) {   // arrastado pela pessoa (ou apagado): sai da arrumação
        const at = placedAt.get(b), bx = alive(b) ? box(b) : null;
        if (!bx) { auto.delete(b); continue; }
        if (at && (Math.abs(bx.x - at.x) > 3 || Math.abs(bx.y - at.y) > 3)) auto.delete(b);
      }
      const obstacles = kids.filter((b) => !auto.has(b)).map(box).filter(Boolean).map((o) => ({ ...o, k: 10 }))
        .concat(busyBoxes().map((o) => ({ ...o, k: 1 })));
      const list = kids.filter((b) => auto.has(b)).map((b) => ({ b, me: box(b) })).filter((x) => x.me && x.me.w > 0 && x.me.h > 0)
        .sort((a, b) => b.me.w * b.me.h - a.me.w * a.me.h);
      for (const { b, me } of list) {
        if (me.w > pw * 0.95) {   // mais largo do que a página: encolhe (formas e imagens mantêm a proporção)
          const k = pw * 0.9 / me.w;
          try { engine.block.setWidth(b, me.w * k); if (!/text/.test(engine.block.getType(b))) engine.block.setHeight(b, me.h * k); } catch (e) { /* opcional */ }
          me.w = frameW(b); me.h = frameH(b);
        }
        const spot = findSpot(me, obstacles, pw, ph);
        engine.block.setPositionX(b, spot.x); engine.block.setPositionY(b, spot.y);
        placedAt.set(b, spot);
        obstacles.push({ x: spot.x, y: spot.y, w: me.w, h: me.h, k: 10 });
      }
    } catch (e) { console.info("arrumar", e.message); }
  }

  function onCreated(b) {
    if (!alive(b) || roles.has(b)) return;           // os do Studio (logótipo, abertura, legendas) já vêm arrumados
    let type = ""; try { type = engine.block.getType(b); } catch (e) { return; }
    if (/page|scene|stack|track|fill|shape|effect|blur/.test(type) && !/graphic/.test(type)) return;
    [0, 400, 1200, 3000].forEach((t) => setTimeout(() => rename(b, type), t));   // o nome da biblioteca às vezes chega depois
    if (/text/.test(type)) [0, 300, 1000].forEach((t) => setTimeout(() => fitNewText(b), t));   // depois de o tipo de letra carregar
    // Elementos da biblioteca: ficam onde a IMG.LY os põe (como no CapCut/Canva) e a pessoa arrasta-os.
    // A arrumação automática (AUTO_ARRANGE) ficou desligada: nos testes amontoava e tirava elementos da página.
    if (!AUTO_ARRANGE && !isVideoClip(b) && !/audio/.test(type)) [1300, 3000].forEach((t) => setTimeout(() => keepInside(b), t));
    if (AUTO_ARRANGE && !isVideoClip(b) && !/audio/.test(type)) { auto.add(b); scheduleArrange(1300); setTimeout(() => scheduleArrange(0), 3000); }
    clampTime(b);
    if (kind === "video" && isVideoClip(b)) {   // «Dividir clip»: fica selecionada a parte nova, para o Delete funcionar logo
      try { engine.block.select(b); } catch (e) { /* opcional */ }
    }
  }

  function watchNewBlocks() {
    try {
      engine.event.subscribe([], (events) => {
        for (const ev of events) if (ev.type === "Created") setTimeout(() => onCreated(ev.block), 0);
      });
    } catch (e) { console.info("eventos", e.message); }
  }

  let tlEl = null;
  function capTimeline(el) {
    // a linha do tempo cresce com cada faixa até tapar a pré-visualização: no máximo ~32% do editor, scroll nas faixas
    if (el) tlEl = el;
    if (!tlEl) return;
    const h = Math.round(Math.max(150, tlEl.clientHeight * 0.32));
    const css = `[class*="UBQ_Editor-module__videoTimeline"]{max-height:${h}px!important}` +
      `[class*="UBQ_VideoTimeline-module__scrollContainerWrapper"],[class*="UBQ_VideoTimeline-module__scrollContainer--"]{max-height:${Math.max(70, h - 64)}px!important}`;
    const put = (root) => {
      if (!root) return;
      let st = root.querySelector ? root.querySelector("#studio-timeline-cap") : null;
      if (!st) { st = document.createElement("style"); st.id = "studio-timeline-cap"; (root.head || root).appendChild(st); }
      st.textContent = css;
    };
    put(document);
    [tlEl, ...tlEl.querySelectorAll("*")].map((n) => n.shadowRoot).filter(Boolean).forEach(put);
  }

  function onDeleteKey(ev) {
    // tecla Delete/Backspace apaga o elemento selecionado (clip, texto, imagem), menos a própria página e
    // nunca enquanto se escreve num campo ou se edita um texto
    if (ev.key !== "Delete" && ev.key !== "Backspace") return;
    const t = (ev.composedPath && ev.composedPath()[0]) || ev.target;   // dentro do editor (shadow DOM) o alvo real
    if (t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
    try {
      if (engine.editor.getEditMode && engine.editor.getEditMode() === "Text") return;
      const p = page();
      const sel = (engine.block.findAllSelected() || []).filter((b) => b !== p && alive(b) && engine.block.getType(b) !== "//ly.img.ubq/page");
      if (!sel.length) return;
      ev.preventDefault();
      sel.forEach((b) => { if (alive(b)) engine.block.destroy(b); });
      try { engine.editor.addUndoStep(); } catch (e) { /* opcional */ }
    } catch (e) { console.info("apagar", e.message); }
  }

  function zoomPage() {
    // a página toda à vista (por cima da linha do tempo), depois de a interface se redesenhar
    const go = () => {
      try { cesdk.actions.run("zoom.toPage", { page: "current", padding: 40 }); return; } catch (e) { /* alternativa */ }
      try { engine.scene.zoomToBlock(page(), 40, 40, 40, 40); } catch (e) { /* opcional */ }
    };
    go(); setTimeout(go, 150); setTimeout(go, 600);
  }

  async function addImage(url, opts = {}) {
    const p = page();
    const block = engine.block.create("graphic");
    engine.block.setShape(block, engine.block.createShape("rect"));
    const fill = engine.block.createFill("image");
    engine.block.setString(fill, "fill/image/imageFileURI", abs(url));
    engine.block.setFill(block, fill);
    const pw = engine.block.getWidth(p), ph = engine.block.getHeight(p);
    const w = opts.width || Math.round(pw * 0.5);
    const h = opts.height || Math.round(w * (opts.ratio || 0.25));
    engine.block.setWidth(block, w); engine.block.setHeight(block, h);
    engine.block.setPositionX(block, opts.x ?? Math.round((pw - w) / 2));
    engine.block.setPositionY(block, opts.y ?? Math.round(ph * 0.06));
    engine.block.appendChild(p, block);
    fitTime(block, 0, pageDuration());
    roles.set(block, "logo"); relayout(); if (AUTO_ARRANGE) scheduleArrange(200);
    return block;
  }

  async function addAudio(url) {
    const p = page();
    const audio = engine.block.create("audio");
    engine.block.setString(audio, "audio/fileURI", abs(url));
    engine.block.appendChild(p, audio);
    fitTime(audio, 0, pageDuration());
    return audio;
  }

  function addText(text, opts = {}) {
    const p = page();
    const t = engine.block.create("text");
    if (opts.title) { try { engine.block.setName && engine.block.setName(t, opts.at ? "Fecho" : "Abertura"); } catch (e) { /* opcional */ } }
    engine.block.replaceText(t, text);
    const pw = engine.block.getWidth(p), ph = engine.block.getHeight(p);
    engine.block.setWidth(t, Math.round(pw * 0.86));
    engine.block.setHeightMode && engine.block.setHeightMode(t, "Auto");
    engine.block.setPositionX(t, Math.round(pw * 0.07));
    // abertura/fecho numa faixa no topo (com fundo escuro), para não ficar por cima do texto do vídeo; legendas em baixo
    engine.block.setPositionY(t, Math.round(ph * (opts.title ? 0.16 : 0.78)));
    try { engine.block.setTextFontSize && engine.block.setTextFontSize(t, opts.title ? 22 : 14); } catch (e) { /* opcional */ }
    try { engine.block.setTextColor && engine.block.setTextColor(t, opts.color || { r: 1, g: 1, b: 1, a: 1 }); } catch (e) { /* opcional */ }
    try { engine.block.setEnum(t, "text/horizontalAlignment", "Center"); } catch (e) { /* opcional */ }
    if (opts.title || opts.background) {
      try {
        engine.block.setBool(t, "backgroundColor/enabled", true);
        engine.block.setColor(t, "backgroundColor/color", { r: 0, g: 0, b: 0, a: 0.72 });
        engine.block.setFloat(t, "backgroundColor/paddingTop", 18); engine.block.setFloat(t, "backgroundColor/paddingBottom", 18);
        engine.block.setFloat(t, "backgroundColor/paddingLeft", 24); engine.block.setFloat(t, "backgroundColor/paddingRight", 24);
        engine.block.setFloat(t, "backgroundColor/cornerRadius", 12);
      } catch (e) { console.info("fundo do texto", e.message); }
    }
    engine.block.appendChild(p, t);
    if (kind === "video") fitTime(t, opts.at || 0, opts.duration || pageDuration());
    roles.set(t, opts.title ? "title" : "caption"); relayout(); if (AUTO_ARRANGE) scheduleArrange(200);
    return t;
  }

  function addCaptions(segments) {
    let n = 0;
    for (const s of segments || []) {
      if (!s.text) continue;
      addText(s.text, { at: s.start, duration: Math.max(0.6, s.end - s.start) });
      n++;
    }
    return n;
  }

  async function exportFile(onProgress) {
    const p = page();
    if (kind === "video") {
      try { (engine.block.getChildren(p) || []).forEach(clampTime); } catch (e) { /* opcional */ }
      try {   // diagnóstico na consola (F12): blocos e tempos, para perceber exportações presas
        const rows = (engine.block.getChildren(p) || []).map((b) => ({ id: b, tipo: engine.block.getType(b),
          inicio: engine.block.getTimeOffset ? engine.block.getTimeOffset(b) : "?", duracao: engine.block.getDuration ? engine.block.getDuration(b) : "?" }));
        console.table(rows); console.info("duração da página", pageDuration());
      } catch (e) { /* opcional */ }
      const blob = await engine.block.exportVideo(p, "video/mp4",
        (rendered, encoded, total) => onProgress && onProgress(total ? encoded / total : 0),
        { targetWidth: engine.block.getWidth(p), targetHeight: engine.block.getHeight(p), framerate: 30 });
      return { blob, ext: ".mp4" };
    }
    let blob;
    try { blob = await engine.block.export(p, { mimeType: "image/jpeg", jpegQuality: 0.92 }); }
    catch (e) { blob = await engine.block.export(p, "image/jpeg"); }
    return { blob, ext: ".jpg" };
  }

  window.EditorAdapter = { name: "IMG.LY CE.SDK", zoomPage: () => { try { capTimeline(); zoomPage(); } catch (e) { /* opcional */ } }, supports, open, setFormat, addImage, addAudio, addText, addCaptions, exportFile };
})();

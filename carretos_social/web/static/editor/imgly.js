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
      ui: { elements: { navigation: { action: { export: false, save: false, load: false, download: false, close: false } } } },
      callbacks: { onUpload: "local" },
      i18n: { pt: opts.translations || {} },     // português de Portugal (o que faltar aparece em inglês)
    };
    cesdk = await CreativeEditorSDK.create(el, config);
    engine = cesdk.engine;
    try { cesdk.i18n && cesdk.i18n.setTranslations && cesdk.i18n.setTranslations({ pt: opts.translations || {} }); } catch (e) { /* versões antigas */ }
    try { await cesdk.addDefaultAssetSources(); } catch (e) { console.warn("assets", e); }
    // recursos de demonstração da IMG.LY (exemplos e carregar ficheiros do computador): opcionais; se falharem, segue
    try { await cesdk.addDemoAssetSources({ sceneMode: kind === "video" ? "Video" : "Design", withUploadAssetSources: true }); }
    catch (e) { try { await cesdk.addDemoAssetSources(); } catch (e2) { console.info("Recursos de demonstração da IMG.LY indisponíveis (não é preciso para editar).", e2); } }
    if (kind === "video") {
      if (engine.scene.createFromVideo) await engine.scene.createFromVideo(abs(opts.url));
      else await cesdk.createFromVideo(abs(opts.url));
    } else {
      if (engine.scene.createFromImage) await engine.scene.createFromImage(abs(opts.url));
      else await cesdk.createFromImage(abs(opts.url));
    }
    return cesdk;
  }

  function setFormat(w, h) {
    const p = page();
    engine.block.setWidth(p, w);
    engine.block.setHeight(p, h);
    try { engine.scene.zoomToBlock && engine.scene.zoomToBlock(p, 40, 40, 40, 40); } catch (e) { /* opcional */ }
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
    return block;
  }

  async function addAudio(url) {
    const p = page();
    const audio = engine.block.create("audio");
    engine.block.setString(audio, "audio/fileURI", abs(url));
    engine.block.appendChild(p, audio);
    return audio;
  }

  function addText(text, opts = {}) {
    const p = page();
    const t = engine.block.create("text");
    engine.block.replaceText(t, text);
    const pw = engine.block.getWidth(p), ph = engine.block.getHeight(p);
    engine.block.setWidth(t, Math.round(pw * 0.86));
    engine.block.setHeightMode && engine.block.setHeightMode(t, "Auto");
    engine.block.setPositionX(t, Math.round(pw * 0.07));
    engine.block.setPositionY(t, Math.round(ph * (opts.title ? 0.42 : 0.78)));
    try { engine.block.setTextFontSize && engine.block.setTextFontSize(t, opts.title ? 22 : 14); } catch (e) { /* opcional */ }
    try { engine.block.setTextColor && engine.block.setTextColor(t, opts.color || { r: 1, g: 1, b: 1, a: 1 }); } catch (e) { /* opcional */ }
    try { engine.block.setEnum(t, "text/horizontalAlignment", "Center"); } catch (e) { /* opcional */ }
    engine.block.appendChild(p, t);
    if (kind === "video" && opts.at !== undefined) {
      try { engine.block.setTimeOffset(t, opts.at); engine.block.setDuration(t, opts.duration || 3); } catch (e) { /* opcional */ }
    }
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

  window.EditorAdapter = { name: "IMG.LY CE.SDK", supports, open, setFormat, addImage, addAudio, addText, addCaptions, exportFile };
})();

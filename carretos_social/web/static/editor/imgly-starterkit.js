/* Configuração da interface do editor, adaptada do «Video Editor Starter Kit» oficial da IMG.LY
 * (github.com/imgly/starterkit-video-editor-ts-web, release-1.87.0, licença MIT). Mantém-se próxima do original
 * para ser fácil atualizar; sem o botão «Exportar» da IMG.LY (o Studio tem o seu «Guardar como nova versão») e sem o
 * plugin de remoção de fundo (dependência extra).
 */
window.ImglyStarterKit = {
  COMPAT: "1.87.0",

  async setup(cesdk, kind) {
    const engine = cesdk.engine, ui = cesdk.ui;
    try { cesdk.resetEditor(); cesdk.setEditorCompatibilityVersion(this.COMPAT); } catch (e) { console.info("versão", e.message); }
    const step = (name, fn) => { try { fn(); } catch (e) { console.warn("configuração do editor:", name, e.message); } };
    step("funcionalidades", () => this.features(cesdk, kind));
    step("painéis", () => this.panels(ui));
    step("barra de cima", () => this.navigationBar(ui));
    step("tela", () => this.canvas(ui));
    step("inspetor", () => this.inspectorBar(ui));
    step("dock", () => this.dock(cesdk));
    if (kind === "video") step("linha do tempo", () => this.videoTimeline(ui));
    step("definições", () => this.settings(engine));
    try {
      await cesdk.actions.run("editor.checkBrowserSupport", { videoDecode: kind === "video" ? "block" : "warn",
                                                              videoEncode: "warn" });
    } catch (e) { console.info("checkBrowserSupport", e.message); }
    // volta a aplicar o que veio na configuração (tema, idioma, traduções), limpo pelo resetEditor()
    try { cesdk.reapplyLegacyUserConfiguration(); } catch (e) { /* opcional */ }
  },

  async assets(cesdk, base, kind) {
    let P = null;
    try { P = await import(`${base}/plugins/index.js`); } catch (e) { console.info("plugins da IMG.LY", e.message); return; }
    const add = (p) => cesdk.addPlugin(p).catch((e) => console.info("plugin", e.message));
    const list = [
      P.BlurAssetSource && new P.BlurAssetSource(),
      P.CaptionPresetsAssetSource && new P.CaptionPresetsAssetSource(),
      P.ImageColorsAssetSource && new P.ImageColorsAssetSource(),
      P.ColorPaletteAssetSource && new P.ColorPaletteAssetSource(),
      P.CropPresetsAssetSource && new P.CropPresetsAssetSource(),
      P.UploadAssetSources && new P.UploadAssetSources({ include: ["ly.img.image.upload", "ly.img.video.upload", "ly.img.audio.upload"] }),
      P.DemoAssetSources && new P.DemoAssetSources({ include: ["ly.img.templates.video.*", "ly.img.image.*", "ly.img.audio.*", "ly.img.video.*"] }),
      P.EffectsAssetSource && new P.EffectsAssetSource(),
      P.FiltersAssetSource && new P.FiltersAssetSource(),
      P.PagePresetsAssetSource && new P.PagePresetsAssetSource({ include: [
        "ly.img.page.presets.instagram.*", "ly.img.page.presets.facebook.*", "ly.img.page.presets.linkedin.*",
        "ly.img.page.presets.tiktok.*", "ly.img.page.presets.youtube.*", "ly.img.page.presets.video.*"] }),
      P.StickerAssetSource && new P.StickerAssetSource(),
      P.TextAssetSource && new P.TextAssetSource(),
      P.TextComponentAssetSource && new P.TextComponentAssetSource(),
      P.TypefaceAssetSource && new P.TypefaceAssetSource(),
      P.VectorShapeAssetSource && new P.VectorShapeAssetSource(),
    ].filter(Boolean);
    await Promise.all(list.map(add));
  },

  features(cesdk, kind) {
    const rgb = { options: { picker: { colorMode: "RGB" } } };
    // uma funcionalidade de cada vez: uma opção que a versão não aceite não impede o editor de abrir
    const configure = (all) => {
      for (const [id, conf] of Object.entries(all)) {
        try { cesdk.features.configure({ [id]: conf }); } catch (e) { console.warn("funcionalidade", id, e.message); }
      }
    };
    configure({
      "ly.img.adjustment": { enabled: true }, "ly.img.animations": { enabled: kind === "video" },
      "ly.img.blendMode": { enabled: true }, "ly.img.blur": { enabled: true }, "ly.img.canvas.bar": { enabled: true },
      "ly.img.canvas.menu": { enabled: true }, "ly.img.combine": { enabled: true }, "ly.img.crop": { enabled: true },
      "ly.img.cutout": { enabled: true }, "ly.img.delete": { enabled: true }, "ly.img.dock": { enabled: true },
      "ly.img.documentSettings": { enabled: true }, "ly.img.duplicate": { enabled: true }, "ly.img.effect": { enabled: true },
      "ly.img.fill": { enabled: true, options: { color: rgb } }, "ly.img.filter": { enabled: true },
      "ly.img.group": { enabled: true }, "ly.img.inspector": { enabled: true }, "ly.img.inspector.bar": { enabled: true },
      "ly.img.keyboard.shortcuts": { enabled: true }, "ly.img.library": { enabled: true },
      "ly.img.navigation.bar": { enabled: true }, "ly.img.notifications": { enabled: false }, /* Studio: sem os avisos da IMG.LY (ex.: «Comportamento da moldura…»); os erros aparecem na barra do Studio */ "ly.img.opacity": { enabled: true },
      "ly.img.page": { enabled: true, options: { move: { enabled: false }, add: { enabled: false },
        bleedMargin: { enabled: false, options: { color: { enabled: false } } },
        printMarks: { enabled: false, options: { crop: { enabled: false }, registration: { enabled: false } } },
        safetyMargin: { enabled: false, options: { color: { enabled: false } } },
        layout: { enabled: false, layouts: [], options: { spacing: { enabled: false } } }, fontSizeUnit: { enabled: false } } },
      "ly.img.playbackSpeed": { enabled: kind === "video" }, "ly.img.position": { enabled: true },
      "ly.img.replace": { enabled: true }, "ly.img.shadow": { enabled: true, options: { color: rgb } },
      "ly.img.shape": { enabled: true, options: { lineWidth: { enabled: true }, edit: { enabled: false } } },
      "ly.img.stroke": { enabled: true, options: { color: rgb } },
      "ly.img.text": { enabled: true, options: { color: rgb, background: rgb } },
      "ly.img.timing": { enabled: kind === "video" }, "ly.img.transform": { enabled: true },
      "ly.img.transitions": { enabled: kind === "video" }, "ly.img.trim": { enabled: kind === "video" },
      "ly.img.video.caption": { enabled: kind === "video" },
      "ly.img.video.timeline": { enabled: kind === "video" },
      "ly.img.volume": { enabled: kind === "video" },
    });
    if (kind === "video") {
      // Studio: todas as faixas à vista (o kit oficial mostra só a do elemento selecionado); opções à parte e opcionais
      configure({ "ly.img.video.timeline": { enabled: true, trackVisibility: "all" } });
      configure({ "ly.img.video.timeline": { enabled: true, options: { ruler: { enabled: false } } } });
    }
  },

  panels(ui) {
    ui.setPanelPosition("//ly.img.panel/inspector", "left");
    ui.setPanelFloating("//ly.img.panel/inspector", false);
    ui.setPanelPosition("//ly.img.panel/assetLibrary", "left");
    ui.setPanelFloating("//ly.img.panel/assetLibrary", false);
  },

  navigationBar(ui) {
    ui.setComponentOrder({ in: "ly.img.navigation.bar" }, ["ly.img.documentSettings.navigationBar",
      "ly.img.undoRedo.navigationBar", "ly.img.spacer", "ly.img.title.navigationBar", "ly.img.spacer",
      "ly.img.zoom.navigationBar", "ly.img.preview.navigationBar"]);
  },

  canvas(ui) {
    ui.setComponentOrder({ in: "ly.img.canvas.bar", at: "bottom" }, ["ly.img.settings.canvasBar", "ly.img.spacer",
      "ly.img.page.add.canvasBar", "ly.img.spacer"]);
    ui.setComponentOrder({ in: "ly.img.canvas.menu", when: { editMode: "Transform" } }, ["ly.img.group.enter.canvasMenu",
      "ly.img.group.select.canvasMenu", "ly.img.page.moveUp.canvasMenu", "ly.img.page.moveDown.canvasMenu", "ly.img.separator",
      "ly.img.text.edit.canvasMenu", "ly.img.text.styles.canvasMenu", "ly.img.replace.canvasMenu", "ly.img.separator",
      "ly.img.bringForward.canvasMenu", "ly.img.sendBackward.canvasMenu", "ly.img.separator", "ly.img.duplicate.canvasMenu",
      "ly.img.delete.canvasMenu", "ly.img.separator", "ly.img.options.canvasMenu"]);
    ui.setComponentOrder({ in: "ly.img.canvas.menu", when: { editMode: "Vector" } }, []);
    ui.setComponentOrder({ in: "ly.img.canvas.menu", when: { editMode: "Text" } }, ["ly.img.text.color.canvasMenu",
      "ly.img.separator", "ly.img.text.bold.canvasMenu", "ly.img.text.italic.canvasMenu", "ly.img.text.underline.canvasMenu",
      "ly.img.text.strikethrough.canvasMenu", "ly.img.separator", "ly.img.text.list.unordered.canvasMenu",
      "ly.img.text.list.ordered.canvasMenu", "ly.img.separator", "ly.img.text.variables.canvasMenu"]);
  },

  inspectorBar(ui) {
    ui.setComponentOrder({ in: "ly.img.inspector.bar", when: { editMode: "Transform" } }, ["ly.img.spacer",
      "ly.img.placeholder.inspectorBar", "ly.img.separator", "ly.img.pageResize.inspectorBar", "ly.img.spread.inspectorBar",
      "ly.img.separator", "ly.img.video.caption.inspectorBar", "ly.img.shape.options.inspectorBar",
      "ly.img.cutout.type.inspectorBar", "ly.img.cutout.offset.inspectorBar", "ly.img.cutout.smoothing.inspectorBar",
      "ly.img.group.create.inspectorBar", "ly.img.group.ungroup.inspectorBar", "ly.img.audio.replace.inspectorBar",
      "ly.img.separator", "ly.img.text.typeFace.inspectorBar", "ly.img.text.bold.inspectorBar", "ly.img.text.italic.inspectorBar",
      "ly.img.text.fontSize.inspectorBar", "ly.img.text.alignHorizontal.inspectorBar", "ly.img.text.advanced.inspectorBar",
      "ly.img.combine.inspectorBar", "ly.img.separator", "ly.img.fill.inspectorBar", "ly.img.trim.inspectorBar",
      "ly.img.volume.inspectorBar", "ly.img.playbackSpeed.inspectorBar", "ly.img.crop.inspectorBar", "ly.img.separator",
      "ly.img.stroke.inspectorBar", "ly.img.separator", "ly.img.text.background.inspectorBar", "ly.img.separator",
      "ly.img.text.path.inspectorBar", "ly.img.separator", "ly.img.animations.inspectorBar", "ly.img.transitions.inspectorBar",
      "ly.img.separator", { id: "ly.img.appearance.inspectorBar", children: ["ly.img.adjustment.inspectorBar",
        "ly.img.filter.inspectorBar", "ly.img.effect.inspectorBar", "ly.img.blur.inspectorBar", "ly.img.separator",
        "ly.img.shadow.inspectorBar"] },
      "ly.img.separator", "ly.img.timing.inspectorBar", "ly.img.separator", "ly.img.opacityOptions.inspectorBar",
      "ly.img.separator", "ly.img.position.inspectorBar", "ly.img.spacer", "ly.img.separator",
      "ly.img.inspectorToggle.inspectorBar"]);
    ui.setComponentOrder({ in: "ly.img.inspector.bar", when: { editMode: "Trim" } }, ["ly.img.trimControls.inspectorBar"]);
    ui.setComponentOrder({ in: "ly.img.inspector.bar", when: { editMode: "Crop" } }, ["ly.img.cropControls.inspectorBar"]);
  },

  dock(cesdk) {
    try { cesdk.features.configure({ "ly.img.dock": { hideLabels: false, iconSize: "large" } }); } catch (e) { console.warn("dock", e.message); }
    const lib = (key, icon, label, entries) => ({ id: "ly.img.assetLibrary.dock", key, icon, label, entries });
    cesdk.ui.setComponentOrder({ in: "ly.img.dock" }, [
      lib("ly.img.elements", "@imgly/Library", "component.library.elements",
          ["ly.img.image", "ly.img.video", "ly.img.audio", "ly.img.text", "ly.img.vector.shape", "ly.img.sticker"]),
      lib("ly.img.upload", "@imgly/Upload", "libraries.ly.img.upload.label", ["ly.img.upload"]),
      lib("ly.img.image", "@imgly/Image", "libraries.ly.img.image.label", ["ly.img.image", "ly.img.image.upload"]),
      lib("ly.img.video", "@imgly/Video", "libraries.ly.img.video.label", ["ly.img.video", "ly.img.video.upload"]),
      lib("ly.img.audio", "@imgly/Audio", "libraries.ly.img.audio.label", ["ly.img.audio", "ly.img.audio.upload"]),
      lib("ly.img.text", "@imgly/Text", "libraries.ly.img.text.label", ["ly.img.text"]),
      lib("ly.img.vector.shape", "@imgly/Shapes", "libraries.ly.img.vector.shape.label", ["ly.img.vector.shape"]),
      lib("ly.img.sticker", "@imgly/Sticker", "libraries.ly.img.sticker.label", ["ly.img.sticker"]),
    ]);
  },

  videoTimeline(ui) {
    ui.setComponentOrder({ in: "ly.img.video.timeline.controls.bar" }, ["ly.img.video.timeline.background",
      "ly.img.video.timeline.split", "ly.img.spacer", "ly.img.video.timeline.playbackInfo", "ly.img.video.timeline.playPause",
      "ly.img.video.timeline.loop", "ly.img.spacer", "ly.img.video.timeline.zoom", "ly.img.video.timeline.toggle"]);
  },

  settings(engine) {
    const s = (k, v) => { try { engine.editor.setSetting(k, v); } catch (e) { /* opcional */ } };
    s("clip/defaultTransitionOverlapEnabled", false); s("doubleClickToCropEnabled", true);
    s("doubleClickSelectionMode", "Hierarchical"); s("dragToSwapFills/enabled", true);
    s("page/allowCropInteraction", true); s("page/dimOutOfPageAreas", true);
    s("page/moveChildrenWhenCroppingFill", false); s("page/selectWhenNoBlocksSelected", false);
    try { engine.editor.setSettingColor("page/safetyFillColor", { r: 0, g: 0, b: 0, a: 0 }); } catch (e) { /* opcional */ }
    s("page/title/show", false); s("page/title/showOnSinglePage", true); s("page/title/showPageTitleTemplate", true);
    s("page/title/appendPageName", true); s("page/title/separator", "-");
    s("placeholderControls/showOverlay", true); s("placeholderControls/showButton", true);
  },
};

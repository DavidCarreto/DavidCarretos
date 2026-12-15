// Ditado por microfone: acrescenta um botão 🎤 a cada <textarea data-mic>.
// - Barras que mexem com a voz (nível do microfone), para se ver que está a captar.
// - O texto vai sendo escrito enquanto se fala (a cada ~2,5 s). O servidor guarda as frases já acabadas e só volta a
//   ouvir o resto, por isso ao parar só faltam os últimos segundos (antes voltava a ouvir tudo: 10–15 s de espera).
// - Ao parar, o texto final é acrescentado à caixa para se corrigir antes de enviar.
// A transcrição é feita no próprio servidor (faster-whisper); nada vai para serviços externos.
(function () {
  const MAX_MS = 3 * 60 * 1000;
  const PREVIEW_EVERY_MS = 2500;
  const supported = !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder);

  // Mensagem clara para cada motivo de falha (antes aparecia sempre a mesma).
  function unsupportedMsg() {
    if (!window.isSecureContext) return 'O Studio tem de abrir em https:// para usar o microfone.';
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia)
      return 'Este browser não deixa usar o microfone aqui. Abre o Studio no Safari, no Chrome ou no Edge ' +
             '(não dentro do Instagram, do WhatsApp ou de outra app).';
    return 'Este browser não consegue gravar áudio. Atualiza-o ou usa o Safari, o Chrome ou o Edge.';
  }

  function isIOS() { return /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1); }
  function isAndroid() { return /Android/i.test(navigator.userAgent); }

  function micErrorMsg(e) {
    const name = (e && e.name) || '';
    if (name === 'NotAllowedError' || name === 'PermissionDeniedError') {
      if (isIOS()) return 'O microfone está bloqueado. No iPhone: toca em «aA» na barra do endereço → Definições do site → Microfone → Permitir. ' +
                          'Se não aparecer, vai a Definições → Safari → Microfone → Perguntar ou Permitir.';
      if (isAndroid()) return 'O microfone está bloqueado. No Chrome: toca no cadeado ao lado do endereço → Permissões → Microfone → Permitir. ' +
                              'Confirma também em Definições do telemóvel → Apps → Chrome → Permissões → Microfone.';
      return 'O microfone está bloqueado para o Studio. Clica no cadeado ao lado do endereço → Microfone → Permitir e recarrega a página. ' +
             'No Windows confirma também em Definições → Privacidade e segurança → Microfone (acesso ligado para o browser).';
    }
    if (name === 'NotFoundError' || name === 'DevicesNotFoundError') return 'Não foi encontrado nenhum microfone. Liga um microfone ou uns auscultadores com microfone.';
    if (name === 'NotReadableError' || name === 'TrackStartError' || name === 'AbortError')
      return 'O microfone está a ser usado por outra aplicação (ex.: Teams, Zoom, WhatsApp). Fecha-a e tenta outra vez.';
    if (name === 'SecurityError') return 'O browser bloqueou o microfone por segurança. Confirma que o Studio abre em https:// e não dentro de outra página.';
    if (name === 'OverconstrainedError') return 'O microfone não aceitou as definições pedidas. Tenta outra vez.';
    return 'Não foi possível usar o microfone (' + (name || 'erro desconhecido') + '). Recarrega a página e tenta outra vez.';
  }

  function pickType() {
    // Safari (iPhone/iPad/Mac) grava em mp4; Chrome/Edge/Android em webm.
    const types = isIOS() || (/Safari/.test(navigator.userAgent) && !/Chrome|Chromium|Edg/.test(navigator.userAgent))
      ? ['audio/mp4', 'audio/webm;codecs=opus', 'audio/webm']
      : ['audio/webm;codecs=opus', 'audio/webm', 'audio/mp4', 'audio/ogg;codecs=opus'];
    for (const t of types) { if (MediaRecorder.isTypeSupported && MediaRecorder.isTypeSupported(t)) return t; }
    return '';
  }

  function extFor(type) { return type.includes('mp4') ? '.m4a' : type.includes('ogg') ? '.ogg' : '.webm'; }

  function newSession() {
    const a = new Uint8Array(12);
    (window.crypto || window.msCrypto).getRandomValues(a);
    return Array.from(a, b => b.toString(16).padStart(2, '0')).join('');
  }

  async function transcribe(blob, type, session, isFinal) {
    const fd = new FormData();
    fd.append('audio', blob, 'voz' + extFor(type));
    if (session) { fd.append('sessao', session); fd.append('final', isFinal ? '1' : '0'); }
    const r = await fetch('/transcrever', { method: 'POST', body: fd });
    return r.json();
  }

  function setup(area) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'btn mic';
    btn.title = 'Falar (ditado por microfone)';
    btn.textContent = '🎤';

    const panel = document.createElement('div');            // barras + estado + pré-visualização
    panel.className = 'mic-panel';
    panel.hidden = true;
    panel.innerHTML = '<div class="mic-bars">' + '<i></i>'.repeat(9) + '</div>' +
                      '<div class="mic-info"><span class="mic-status"></span><span class="mic-preview"></span></div>';
    const bars = panel.querySelectorAll('.mic-bars i');
    const status = panel.querySelector('.mic-status');
    const preview = panel.querySelector('.mic-preview');

    const inline = area.dataset.micInline !== undefined;
    const form = area.closest('form');
    if (inline && form) {                                    // Assistente: botão ao lado do enviar, painel por cima
      const send = form.querySelector('button:not(.mic)');
      send.parentNode.insertBefore(btn, send);
      form.parentNode.insertBefore(panel, form);
      panel.classList.add('floating');
    } else {
      const row = document.createElement('div');
      row.className = 'mic-row';
      area.parentNode.insertBefore(row, area.nextSibling);
      row.appendChild(btn);
      row.appendChild(panel);
    }
    if (!supported) {                                        // não desativar em silêncio: explicar o motivo ao tocar
      btn.classList.add('off');
      btn.title = unsupportedMsg();
      btn.addEventListener('click', () => { panel.hidden = false; status.textContent = unsupportedMsg(); });
      return;
    }

    let rec = null, chunks = [], type = '', stream = null, started = 0, clock = null;
    let audioCtx = null, raf = null, previewTimer = null, previewBusy = false, finished = false, session = '';

    function show(msg) { panel.hidden = false; status.textContent = msg; }

    function meter() {
      const src = audioCtx.createMediaStreamSource(stream);
      const an = audioCtx.createAnalyser();
      an.fftSize = 512;
      src.connect(an);
      const data = new Uint8Array(an.fftSize);
      const draw = () => {
        an.getByteTimeDomainData(data);
        let sum = 0;
        for (let i = 0; i < data.length; i++) { const v = (data[i] - 128) / 128; sum += v * v; }
        const level = Math.min(1, Math.sqrt(sum / data.length) * 7);      // 0..1
        bars.forEach((b, i) => {
          const shape = 1 - Math.abs(i - 4) / 5;                           // mais alto ao centro
          const h = 4 + level * 26 * (0.55 + 0.45 * shape) * (0.75 + Math.random() * 0.5);
          b.style.height = h.toFixed(1) + 'px';
        });
        raf = requestAnimationFrame(draw);
      };
      draw();
    }

    function tick() {
      const s = Math.floor((Date.now() - started) / 1000);
      status.textContent = '⏺ a ouvir ' + Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0') + ' · toca ⏹ para parar';
      if (Date.now() - started >= MAX_MS) stop();
    }

    async function livePreview() {                           // texto provisório enquanto se fala
      if (previewBusy || finished || !chunks.length) return;
      previewBusy = true;
      try {
        const j = await transcribe(new Blob(chunks, { type }), type, session, false);
        if (!finished && j.texto) preview.textContent = '“' + j.texto + '”';
      } catch (e) { /* a pré-visualização é opcional */ }
      previewBusy = false;
    }

    async function start() {
      // O AudioContext cria-se já, dentro do toque (o Safari do iPhone só o deixa arrancar assim).
      try { audioCtx = new (window.AudioContext || window.webkitAudioContext)(); } catch (e) { audioCtx = null; }
      try {
        try {
          stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } });
        } catch (e) {
          if (e && (e.name === 'OverconstrainedError' || e.name === 'TypeError')) stream = await navigator.mediaDevices.getUserMedia({ audio: true });
          else throw e;
        }
      } catch (e) {
        if (audioCtx) { audioCtx.close().catch(() => {}); audioCtx = null; }
        console.warn('[mic] getUserMedia falhou:', e && e.name, e && e.message);
        show(micErrorMsg(e));
        return;
      }
      type = pickType();
      try {
        rec = type ? new MediaRecorder(stream, { mimeType: type }) : new MediaRecorder(stream);
      } catch (e) {
        try { rec = new MediaRecorder(stream); type = ''; }   // formato não suportado: deixa o browser escolher
        catch (e2) {
          stream.getTracks().forEach(t => t.stop());
          if (audioCtx) { audioCtx.close().catch(() => {}); audioCtx = null; }
          show('Este browser não consegue gravar áudio neste formato. Atualiza-o ou usa o Safari, o Chrome ou o Edge.');
          return;
        }
      }
      type = rec.mimeType || type || 'audio/webm';
      chunks = []; finished = false; preview.textContent = ''; session = newSession();
      rec.ondataavailable = e => { if (e.data && e.data.size) chunks.push(e.data); };
      rec.onstop = finish;
      rec.start(1000);                                       // um pedaço por segundo (para a pré-visualização)
      started = Date.now();
      btn.classList.add('rec');
      btn.textContent = '⏹';
      panel.classList.add('live');
      show('⏺ a ouvir 0:00 · toca ⏹ para parar');
      clock = setInterval(tick, 500);
      previewTimer = setInterval(livePreview, PREVIEW_EVERY_MS);
      try { if (audioCtx) { if (audioCtx.state === 'suspended') audioCtx.resume().catch(() => {}); meter(); } } catch (e) { /* sem barras */ }
    }

    function stop() {
      clearInterval(clock); clearInterval(previewTimer);
      if (raf) cancelAnimationFrame(raf);
      bars.forEach(b => b.style.height = '4px');
      if (audioCtx) { audioCtx.close().catch(() => {}); audioCtx = null; }
      if (rec && rec.state !== 'inactive') rec.stop();
      if (stream) stream.getTracks().forEach(t => t.stop());
      btn.classList.remove('rec');
      btn.textContent = '🎤';
      panel.classList.remove('live');
    }

    async function finish() {
      finished = true;
      const blob = new Blob(chunks, { type });
      if (!blob.size) { panel.hidden = true; return; }
      btn.disabled = true;
      const t0 = Date.now();
      panel.classList.add('busy');
      const label = preview.textContent ? '⏳ a acabar as últimas palavras… ' : '⏳ a escrever o texto… ';
      show(label + '0s');
      const wait = setInterval(() => { status.textContent = label + Math.round((Date.now() - t0) / 1000) + 's'; }, 500);
      try {
        const j = await transcribe(blob, type, session, true);
        if (j.texto) {
          area.value = (area.value ? area.value.replace(/\s*$/, ' ') : '') + j.texto;
          area.dispatchEvent(new Event('input'));
          area.focus();
          status.textContent = '✓ texto acrescentado — revê e corrige se for preciso';
          preview.textContent = '';
          setTimeout(() => { if (!rec || rec.state === 'inactive') panel.hidden = true; }, 4000);
        } else {
          status.textContent = j.erro || 'Não percebi nada. Tenta outra vez, mais perto do microfone.';
        }
      } catch (e) {
        status.textContent = 'Erro de ligação ao transcrever.';
      }
      clearInterval(wait);
      panel.classList.remove('busy');
      btn.disabled = false;
    }

    btn.addEventListener('click', () => (rec && rec.state === 'recording') ? stop() : start());
  }

  document.querySelectorAll('textarea[data-mic]').forEach(setup);
})();

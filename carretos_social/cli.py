"""Linha de comandos: `carretos <comando>` (ou `python -m carretos_social <comando>`)."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from . import config
from .config import DATA_DIR, account, accounts, strategy
from .db import add_media, add_post, connect, get_post, media_paths, update_post

PLATFORM_KEY = {"instagram": "instagram", "tiktok": "tiktok", "facebook_profile": "facebook_profile",
                "linkedin_member": "linkedin_member", "linkedin_org": "linkedin_org"}


def _render_size(acc, kind: str = "video") -> tuple[int, int]:
    r = strategy()["render"].get(acc.platform, {})
    w, h = r.get(kind) or r.get("video") or [1080, 1920]
    return int(w), int(h)


def _narrator_ready(name: str) -> bool:
    """Há narração? 'nenhum' nunca; a voz da ElevenLabs só quando a chave e o Voice ID estão configurados
    (até lá, as contas pessoais saem sem narração, em vez de uma voz que não é a do David)."""
    import os
    if name == "nenhum":
        return False
    cfg = config.brand().get("narrators", {}).get(name, {})
    if cfg.get("engine") == "elevenlabs":
        return bool(os.environ.get("ELEVENLABS_API_KEY") and (cfg.get("voice_id") or os.environ.get("ELEVENLABS_VOICE_ID")))
    return True


def _when(conn, account_id: str, schedule: str | None) -> str | None:
    """Só a data pedida. Rascunhos novos ficam sem data, salvo pedido (decisão do David, 03/12/2026)."""
    if schedule:
        return _aware(schedule)
    return None


def _next_slot(conn, account_id: str) -> str | None:
    from .content.planner import next_free_slot
    return next_free_slot(conn, account_id)


def _aware(value: str) -> str:
    from .scheduler import parse_dt
    return parse_dt(value).isoformat()


def _out_dir(*parts) -> Path:
    p = DATA_DIR.joinpath("media", *parts)
    p.mkdir(parents=True, exist_ok=True)
    return p


# ------------------------------------------------------------------ comandos
def cmd_init(a):
    with connect():
        pass
    env = config.ROOT / ".env"
    if not env.exists():
        (config.ROOT / ".env.example").exists() and env.write_text(
            (config.ROOT / ".env.example").read_text(encoding="utf-8"), encoding="utf-8")
        print("Criei .env a partir de .env.example — preenche as credenciais.")
    print(f"Base de dados pronta em {DATA_DIR / 'carretos.db'}")
    cmd_status(a)


def cmd_status(a):
    print(f"{'conta':22} {'plataforma':17} {'modo':7} {'credenciais'}")
    for acc in accounts().values():
        creds = acc.credentials
        ok = all(acc.secret(k) for k in creds) if creds else None
        state = "n/a (assistido)" if ok is None else ("✔ ok" if ok else "✘ em falta: " + ", ".join(
            v for k, v in creds.items() if not acc.secret(k)))
        print(f"{acc.id:22} {acc.platform:17} {acc.publish_mode:7} {state}")
    import os
    print("\nIA (SOCIAL_ANTHROPIC_API_KEY):", "✔" if os.environ.get("SOCIAL_ANTHROPIC_API_KEY") else "✘ em falta")
    from . import notify
    print("Telegram:", "✔" if notify.enabled() else "— (opcional)")


def cmd_sync(a):
    from .analytics.analyzer import sync
    with connect() as conn:
        for acc, st in sync(conn, a.accounts).items():
            print(f"{acc:22} {st}")


def cmd_import_csv(a):
    from .analytics.analyzer import import_metrics
    account(a.account)
    with connect() as conn:
        n = import_metrics(conn, a.account, Path(a.file))
    print(f"Importadas {n} linhas para {a.account}")


def cmd_report(a):
    from .analytics.analyzer import full_report
    with connect() as conn:
        report = full_report(conn, a.days)
    for r in report:
        print(f"\n== {accounts()[r['account_id']].name} ==")
        if not r["posts"]:
            print("  sem dados (corre `carretos sync` ou `carretos import-csv`)")
            continue
        print(f"  publicações: {r['posts']} | média views {r['avg_views']} | envolvimento {r['avg_engagement_pct']}%")
        print(f"  melhores horas: {', '.join(r['best_times']) or '—'} | melhores dias: {', '.join(r['best_weekdays'])}")
        print(f"  por formato: {r['engagement_by_format_pct']}")
        print(f"  por tema:    {r['engagement_by_pillar_pct']}")
        for t in r["top_posts"][:3]:
            print(f"   ★ {t['engagement_pct']}% · {t['views']} views · {t['caption']}")
    rec = None
    if a.ai:
        from .content.ai import recommendations
        rec = recommendations(report)
        print("\n### Recomendações\n" + rec["headline"])
        for acc in rec["per_account"]:
            print(f"\n[{acc['account_id']}] {acc['diagnosis']}")
            for c in acc["change"]:
                print(f"  → {c}")
            for i in acc["next_content_ideas"]:
                print(f"  💡 {i}")
    out = DATA_DIR / "relatorio.json"
    out.write_text(json.dumps({"report": report, "recommendations": rec}, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    print(f"\nRelatório guardado em {out}")


def cmd_plan(a):
    from .content.planner import build_plan
    start = date.fromisoformat(a.start) if a.start else date.today() + timedelta(1)
    with connect() as conn:
        plan = build_plan(conn, start, a.days, a.accounts)
    for s in plan:
        print(f"#{s.get('id', '-'):<5} {s['scheduled_at'][:16].replace('T', ' ')}  {s['account_id']:18} "
              f"{s['format']:10} {s['pillar']}")
    print(f"\n{len(plan)} slots criados de {start} a {start + timedelta(a.days - 1)}. "
          f"Gera o conteúdo com: carretos generate")


def cmd_generate(a):
    from . import style
    from .analytics.analyzer import summary
    from .content.ai import generate_posts
    with connect() as conn:
        q = "SELECT * FROM posts WHERE status='idea'"
        params: list = []
        if a.ids:
            q += f" AND id IN ({','.join('?' * len(a.ids))})"
            params += a.ids
        if a.accounts:
            q += f" AND account_id IN ({','.join('?' * len(a.accounts))})"
            params += a.accounts
        rows = conn.execute(q + " ORDER BY scheduled_at", params).fetchall()
        by_acc: dict[str, list] = {}
        for r in rows:
            by_acc.setdefault(r["account_id"], []).append(r)
        for acc_id, items in by_acc.items():
            acc = account(acc_id)
            insights = summary(conn, acc_id)
            for i in range(0, len(items), 5):  # lotes de 5
                batch = items[i:i + 5]
                slots = [{"pillar": r["pillar"], "format": r["format"], "scheduled_at": r["scheduled_at"],
                          **({"grelha": g} if (g := style.grid_of(r["script"])) else {})} for r in batch]
                print(f"A criar {len(batch)} publicações para {acc.name}...")
                posts = generate_posts(acc, slots, insights, a.context or "")
                for r, p, sl in zip(batch, posts, slots):
                    caption, tags = _safe(r["account_id"], p["caption"]), p["hashtags"]
                    extra_g = {}
                    if style.is_dark(r["account_id"]):   # «Escuro premium»: legenda curta e sem texto na imagem
                        caption, tags = style.fit_caption(caption, tags)
                        p = {**p, "cover_text": "", "on_screen_texts": []}
                        extra_g = {"grelha": sl["grelha"]} if sl.get("grelha") else {}
                    update_post(conn, r["id"], title=p["title"], hook=p["hook"], caption=caption,
                                script=json.dumps({**{k: p[k] for k in ("script", "on_screen_texts", "slides",
                                                                        "cover_text", "filming_notes")}, **extra_g},
                                                  ensure_ascii=False),
                                hashtags=tags, status="draft")
                    print(f"  #{r['id']} {p['title']}")
    print("Rascunhos prontos. Vê-os com `carretos show <id>` ou no painel (`carretos dashboard`).")


def cmd_show(a):
    with connect() as conn:
        r = dict(get_post(conn, a.id))
    extra = json.loads(r.pop("script") or "{}")
    for k, v in r.items():
        if v not in (None, "", "[]"):
            print(f"{k:13}: {v}")
    if extra:
        print("\n--- guião ---")
        for scene in extra.get("script", []):
            print(f"[{scene['seconds']}] 🎥 {scene['visual']}\n        🗣 {scene['voice_or_text']}")
        for k in ("on_screen_texts", "slides", "cover_text", "filming_notes"):
            if extra.get(k):
                print(f"{k}: {extra[k]}")


def _post_meta(conn, post_id):
    r = get_post(conn, post_id)
    extra = json.loads(r["script"] or "{}")
    return r, extra


def cmd_edit_video(a):
    from .media import image_gen
    from .media.video_editor import auto_edit
    acc = account(a.account)
    w, h = _render_size(acc)
    max_s = strategy()["render"].get(acc.platform, {}).get("max_seconds")
    hook, goal, cover_text = a.hook or "", a.goal or "", a.cover_text
    with connect() as conn:
        if a.post:
            r, extra = _post_meta(conn, a.post)
            hook = hook or (r["hook"] or "")
            cover_text = cover_text or extra.get("cover_text")
            goal = goal or f"Tema: {r['title']}. {r['hook']}"
        out_dir = _out_dir(acc.id)
        text_style = None
        if getattr(a, "text_style", ""):                 # estilo das legendas escolhido pelo David
            from .media import text_styles as ts
            try:
                text_style = ts.resolve(conn, a.text_style, getattr(a, "text_adjust", "") or None)
            except ts.StyleError as exc:
                raise SystemExit(str(exc)) from exc
        res = auto_edit(a.file, out_dir, width=w, height=h, target_seconds=a.seconds, max_seconds=max_s,
                        hook_text=hook, use_transcription=not a.no_subs, use_ai=not a.no_ai, goal=goal,
                        fill=a.fill, music=None if a.no_music else "auto", speed=a.speed, text_style=text_style)
        cover_text = cover_text or res.get("cover_text") or hook or acc.name
        cover_path = image_gen.cover(res["cover_frame"], cover_text, out_dir / f"{Path(a.file).stem}_capa.jpg",
                                     size=(w, h))
        raw_id = add_media(conn, "raw_video", a.file)
        vid_id = add_media(conn, "video", res["video"], raw_id, {"account": acc.id, **res})
        cov_id = add_media(conn, "cover", cover_path, vid_id)
        if a.post:
            update_post(conn, a.post, media_ids=[vid_id], cover_id=cov_id)
        else:  # cria a publicação (na data pedida ou no próximo horário livre da conta)
            post_id = add_post(conn, account_id=acc.id, format="reel" if acc.platform == "instagram" else "video",
                               title=res.get("title") or Path(a.file).stem, hook=hook,
                               caption=res.get("caption") or "", hashtags=res.get("hashtags") or [],
                               media_ids=[vid_id], cover_id=cov_id, scheduled_at=_when(conn, acc.id, a.schedule),
                               status="draft")
            print(f"Criada publicação #{post_id}")
    for s in res["steps"]:
        print(" •", s)
    for w in res.get("warnings", []):
        print("AVISO: " + w)
    print(f"Vídeo: {res['video']} ({res['duration']} s)\nCapa:  {cover_path}")


def cmd_repurpose(a):
    """Um vídeo → versões para todas as contas de vídeo, nos próximos slots livres de cada uma."""
    from .media import image_gen
    from .media.video_editor import auto_edit
    targets = a.accounts or [i for i, acc in accounts().items()
                             if "video" in strategy()["accounts"].get(i, {}).get("formats", {})
                             or "reel" in strategy()["accounts"].get(i, {}).get("formats", {})]
    done: dict[tuple[int, int], dict] = {}
    with connect() as conn:
        raw_id = add_media(conn, "raw_video", a.file)
        for acc_id in targets:
            acc = account(acc_id)
            w, h = _render_size(acc)
            if (w, h) not in done:  # renderiza cada formato só uma vez
                res = auto_edit(a.file, _out_dir("repurpose"), width=w, height=h, target_seconds=a.seconds,
                                max_seconds=strategy()["render"].get(acc.platform, {}).get("max_seconds"),
                                goal=a.goal or "", use_ai=not a.no_ai, use_transcription=not a.no_subs)
                cover = image_gen.cover(res["cover_frame"], res.get("cover_text") or res.get("hook_text") or "VÊ ISTO",
                                        _out_dir("repurpose") / f"{Path(a.file).stem}_{w}x{h}_capa.jpg", size=(w, h))
                res["vid_id"] = add_media(conn, "video", res["video"], raw_id)
                res["cov_id"] = add_media(conn, "cover", cover, res["vid_id"])
                done[(w, h)] = res
            res = done[(w, h)]
            slot = conn.execute(
                "SELECT * FROM posts WHERE account_id=? AND status IN ('idea','draft') AND media_ids='[]' "
                "AND format IN ('reel','video') AND scheduled_at > ? ORDER BY scheduled_at LIMIT 1",
                (acc_id, datetime.now().isoformat())).fetchone()
            caption = res.get("caption") or ""
            if not a.no_ai and caption:
                try:
                    from .content.ai import rewrite_for_account
                    adapted = rewrite_for_account({"title": res.get("title"), "caption": caption,
                                                   "hashtags": res.get("hashtags")}, acc)
                    caption, tags = adapted["caption"], adapted["hashtags"]
                except Exception as exc:  # noqa: BLE001
                    print(f"  (sem adaptação IA para {acc_id}: {exc})")
                    tags = res.get("hashtags") or []
            else:
                tags = res.get("hashtags") or []
            fields = dict(media_ids=[res["vid_id"]], cover_id=res["cov_id"], caption=caption, hashtags=tags,
                          title=res.get("title") or Path(a.file).stem, status="draft")
            if slot:
                update_post(conn, slot["id"], **fields)
                print(f"{acc_id:20} → slot #{slot['id']} {slot['scheduled_at'][:16]}")
            else:
                pid = add_post(conn, account_id=acc_id, format="reel" if acc.platform == "instagram" else "video",
                               **fields)
                print(f"{acc_id:20} → publicação #{pid} sem data (usa `carretos schedule {pid} <data>`)")


def cmd_cover(a):
    from .media import image_gen
    from .media.video_editor import best_frame
    frame = a.image
    if a.video:
        frame = best_frame(a.video, _out_dir("covers") / f"{Path(a.video).stem}_frame.jpg")
    w, h = map(int, a.size.split("x"))
    out = a.out or _out_dir("covers") / f"capa_{datetime.now():%Y%m%d_%H%M%S}.jpg"
    p = image_gen.cover(frame, a.text, out, size=(w, h), subtitle=a.subtitle or "",
                        highlight=a.highlight.split(",") if a.highlight else None)
    _maybe_attach(a, [p], cover=True)
    print(p)


def cmd_image(a):
    from .media import image_gen
    from . import style
    if a.account:
        account(a.account)  # aplica a identidade visual da conta (ex.: preto e dourado nas pessoais)
    if style.is_dark() and a.kind in ("quote", "photo") and not a.photo:
        # «Escuro premium»: sem imagens só com texto → procura uma fotografia (biblioteca própria e banco de imagens)
        from .media.stock import find_visual
        a.photo = find_visual(style.scene_query(a.text), "image")
        if not a.photo:
            raise style.StyleError(f"o estilo «{style.LABEL}» não usa imagens só com texto e não encontrei uma "
                                   f"fotografia para «{(a.text or '')[:60]}»: carrega uma foto (carro, retrato, "
                                   f"oficina…) no separador ou cria com «🧑 O meu rosto».")
    w, h = map(int, a.size.split("x"))
    out_dir = _out_dir("images")
    stamp = f"{datetime.now():%Y%m%d_%H%M%S_%f}"           # com microssegundos: duas imagens no mesmo segundo
    if a.kind == "quote":
        paths = [image_gen.quote_card(a.text, out_dir / f"frase_{stamp}.jpg", size=(w, h), photo=a.photo)]
    elif a.kind == "photo":
        paths = [image_gen.photo_post(a.photo, a.text, out_dir / f"foto_{stamp}.jpg", size=(w, h), tag=a.tag or "")]
    else:  # carousel
        slides = a.slides
        if a.post and not slides:
            with connect() as conn:
                _, extra = _post_meta(conn, a.post)
            slides = extra.get("slides") or []
        if not slides:
            raise SystemExit("Indica --slides 'Título' 'Ponto 1\\ndetalhe' ... ou --post <id> com slides gerados.")
        handle = account(a.account).handle if a.account else ""
        paths = image_gen.carousel(slides, out_dir / f"carrossel_{stamp}", size=(w, h), cover_photo=a.photo,
                                   handle=handle)
    _maybe_attach(a, paths)
    for p in paths:
        print(p)


STORY_PLATFORMS = ("instagram", "facebook_page")      # onde o Studio publica stories pela API da Meta


def _post_image(conn, post_id: int) -> str:
    """A imagem de uma publicação existente (1.ª imagem; num vídeo, a capa)."""
    from .db import get_post
    row = get_post(conn, post_id)
    if not row:
        raise SystemExit(f"A publicação #{post_id} não existe.")
    ids = json.loads(row["media_ids"] or "[]")
    for p in media_paths(conn, ids) + (media_paths(conn, [row["cover_id"]]) if row["cover_id"] else []):
        if not str(p).lower().endswith((".mp4", ".mov", ".m4v", ".webm")) and Path(p).exists():
            return str(p)
    raise SystemExit(f"A publicação #{post_id} não tem uma imagem que se possa usar.")


def cmd_story(a):
    """Story 9:16 com texto (ou, com --feed, o texto por cima de uma imagem do feed). Fica em rascunho."""
    from .media import story
    from .media.montage_mixed import resolve_upload
    acc = account(a.account)                              # identidade visual e estilo da conta
    if not a.feed and acc.platform not in STORY_PLATFORMS:
        raise SystemExit(f"{acc.name}: o Studio só faz stories para o Instagram e as Páginas de Facebook.")
    extra: dict = {"story": {"texto": a.text, "posicao": story.normalize_position(a.position)}}
    photo, caption = None, ""
    with connect() as conn:
        if a.post:
            photo = _post_image(conn, a.post)
            extra["story"]["fundo"] = f"publicação #{a.post}"
            src = conn.execute("SELECT caption, script FROM posts WHERE id=?", (a.post,)).fetchone()
            caption = (src["caption"] or "") if a.feed else ""
            try:
                if (json.loads(src["script"] or "{}") or {}).get("ai_generated"):
                    extra["ai_generated"] = True
            except (ValueError, AttributeError):
                pass
    if a.photo:
        p = resolve_upload(a.photo)
        if not p or not p.exists():
            raise SystemExit(f"Não encontrei a fotografia «{a.photo}» (usa listar_videos_gravados tipo=fotos).")
        photo = str(p)
        extra["story"]["fundo"] = f"foto {Path(photo).name}"
    if a.scene:                                           # fundo gerado no fal.ai com o rosto do David (pago)
        from .media import rosto
        if not rosto.allowed_account(acc.id, a.explicit):
            raise SystemExit(f"{acc.name} não é uma conta pessoal do David: só gero com o rosto dele lá se ele pedir.")
        stage_dir = _out_dir("stories", "fundos")
        paths, _urls, cost = rosto.generate([a.scene], stage_dir, width=1080, height=1920, kind="fundo de story",
                                            ref=f"story {acc.id}")
        photo = str(paths[0])
        extra["story"]["fundo"] = f"imagem gerada (fal.ai): {a.scene[:80]}"
        extra["ai_generated"] = True
        extra["fal"] = {"cost": cost, "estimate": rosto.image_estimate(1, 1080, 1920)}
        print(f"Custo estimado: {extra['fal']['estimate']:.3f} USD (fundo da story, 1 imagem com o rosto)")
        print(f"Fundo gerado no fal.ai. Custo real: {cost:.4f} USD")
    if not photo:
        extra["story"]["fundo"] = "fundo da marca"
    from .progress import stage
    stage("montagem")
    stamp = f"{datetime.now():%Y%m%d_%H%M%S_%f}"
    try:
        if a.feed:
            if not photo:
                raise story.StoryError("Para pôr texto numa imagem do feed preciso da imagem (--post ou --photo).")
            out = story.render_feed(a.text, photo, _out_dir("images") / f"texto_{stamp}.jpg", a.position)
        else:
            out = story.render(a.text, _out_dir("stories") / f"story_{stamp}.jpg", photo=photo, position=a.position)
    except story.StoryError as exc:
        raise SystemExit(str(exc)) from exc
    video = None
    if a.music and not a.feed:                            # story com música: vídeo 9:16 com a imagem parada
        from .media import music_library as ml
        try:
            track_file, track = ml.resolve(a.music, seed=stamp)
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
        if track_file == "auto":                          # «automática» numa story = uma faixa «Impacto»
            track_file, track = ml.resolve("impacto", seed=stamp)
        if track_file:
            secs = max(story.STORY_SECONDS[0], min(story.STORY_SECONDS[1], a.seconds or 15))
            start = ml.story_start(track, secs)
            try:
                video = story.to_video(out, track_file, Path(out).with_suffix(".mp4"), secs, start)
            except story.StoryError as exc:
                raise SystemExit(str(exc)) from exc
            extra["story"]["musica"] = {"id": (track or {}).get("id"), "titulo": (track or {}).get("title"),
                                        "inicio": start, "segundos": secs}
            print(f"Música: {(track or {}).get('title') or Path(track_file).stem} ({secs} s, a partir de {start} s)")
    with connect() as conn:
        mid = add_media(conn, "image", str(out), None, {"account": acc.id, "story": not a.feed,
                                                       "ai_generated": bool(extra.get("ai_generated"))})
        media, cover = [mid], None
        if video:
            media, cover = [add_media(conn, "video", str(video), mid, {"account": acc.id, "story": True})], mid
        pid = add_post(conn, account_id=acc.id, format="image" if a.feed else "story",
                       title=(("Story: " if not a.feed else "") + " ".join(a.text.split()))[:60],
                       caption=caption, media_ids=media, cover_id=cover,
                       script=json.dumps(extra, ensure_ascii=False),
                       scheduled_at=_when(conn, acc.id, a.schedule), status="draft")
    kind = "imagem com texto" if a.feed else ("story 9:16 com música" if video else "story 9:16")
    print(f"Criada publicação #{pid} ({kind}, {acc.name})")
    print(video or out)


def cmd_musica_post(a):
    """Junta música a uma story de imagem ou a um vídeo «sem música» (escolhida em «Para aprovar») e, com
    --approve, aprova no fim se a publicação estiver pronta."""
    import os
    from .post_music import add_music
    from .scheduler import all_problems
    with connect() as conn:
        try:
            title = add_music(conn, a.post, a.music, a.seconds)
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
        print(f"Publicação #{a.post}: música «{title}» junta")
        if a.approve:
            problems = all_problems(conn, get_post(conn, a.post))
            if problems:
                update_post(conn, a.post, error="; ".join(problems))
                print(f"Publicação #{a.post} não aprovada: {', '.join(problems)}")
            else:
                uid = int(os.environ["CARRETOS_USER_ID"]) if os.environ.get("CARRETOS_USER_ID", "").isdigit() else None
                update_post(conn, a.post, status="approved", error=None, approved_by=uid,
                            _note="aprovada com música («Para aprovar»)")
                print(f"Publicação #{a.post} aprovada")


def cmd_texto_video(a):
    """Texto exato por cima de um vídeo que já existe (rascunho novo; som original; estilo escolhido pelo David)."""
    from .media import text_styles as ts
    from .media import video_text as vt
    from .progress import stage
    stage("montagem")
    with connect() as conn:
        try:
            style = ts.resolve(conn, a.style, a.adjust)
            res = vt.overlay(conn, a.post, a.text, style, a.start, a.end)
        except (ts.StyleError, vt.VideoTextError) as exc:
            raise SystemExit(str(exc)) from exc
    quando = "no vídeo todo" if res["inicio"] == 0 and abs(res["fim"] - res["total"]) < 0.05 else \
        f"dos {res['inicio']:g} s aos {res['fim']:g} s"
    print(f"Criada publicação #{res['post_id']} (texto por cima da #{a.post}, {quando}, estilo «{style['nome']}»)")
    print(res["video"])


def cmd_texto_imagens(a):
    """Texto por cima de cada imagem de uma publicação (imagem do feed ou slides de um carrossel): rascunho novo."""
    from .media import image_text as it
    from .media import text_styles as ts
    from .progress import stage
    stage("montagem")
    with connect() as conn:
        try:
            style = ts.resolve(conn, a.style, a.adjust)
            res = it.apply(conn, a.post, style, a.texts or None)
        except (ts.StyleError, it.ImageTextError) as exc:
            raise SystemExit(str(exc)) from exc
    print(f"Criada publicação #{res['post_id']} (texto em {res['com_texto']} de {res['imagens']} imagem(ns) da "
          f"#{a.post}, estilo «{style['nome']}»)")


def cmd_legendas_video(a):
    """Legendas sincronizadas num vídeo que já existe, com o texto revisto pelo David (rascunho novo)."""
    from .media import text_styles as ts
    from .media import video_text as vt
    from .progress import stage
    stage("montagem")
    with connect() as conn:
        try:
            style = ts.resolve(conn, a.style, a.adjust)
            if a.prepare and not vt.load(conn, a.post):
                vt.prepare(conn, a.post)
            res = vt.subtitle(conn, a.post, style)
        except (ts.StyleError, vt.VideoTextError) as exc:
            raise SystemExit(str(exc)) from exc
    print(f"Criada publicação #{res['post_id']} (legendas na #{a.post}, {res['frases']} frases, "
          f"estilo «{style['nome']}»)")
    print(res["video"])


def _maybe_attach(a, paths, cover=False):
    if not getattr(a, "post", None):
        acc_id = getattr(a, "account", None)
        if acc_id and not cover:  # imagem feita para uma conta: fica como publicação a aprovar
            with connect() as conn:
                ids = [add_media(conn, "image", p) for p in paths]
                fmt = "carousel" if len(paths) > 1 else "image"
                text = getattr(a, "text", "") or ""
                # 16/12/2026 (teste do Muse): a legenda deixa de ser a cópia do pedido: a IA escreve-a (curta nas
                # contas pessoais). Sem IA fica o texto, como antes. Um pedido marcado como teste continua marcado.
                caption, tags = _ai_caption(account(acc_id), "imagem", f"Imagem com esta frase: {text}") \
                    if text else ("", [])
                from .scheduler import test_marker
                if (mark := test_marker(text)) and not test_marker(caption):
                    caption = f"[{mark.upper()}] {caption}".strip()
                pid = add_post(conn, account_id=acc_id, format=fmt, title=(text or fmt)[:60],
                               caption=caption or text, hashtags=tags, media_ids=ids,
                               scheduled_at=_when(conn, acc_id, None), status="draft")
            print(f"Criada publicação #{pid}")
        return
    with connect() as conn:
        ids = [add_media(conn, "cover" if cover else "image", p) for p in paths]
        if cover:
            update_post(conn, a.post, cover_id=ids[0])
        else:
            update_post(conn, a.post, media_ids=ids)
    print(f"Associado à publicação #{a.post}")


def cmd_attach(a):
    with connect() as conn:
        ids = [add_media(conn, "video" if f.endswith(".mp4") else "image", str(Path(f).resolve())) for f in a.files]
        fields = {"media_ids": ids}
        if a.cover:
            fields["cover_id"] = add_media(conn, "cover", str(Path(a.cover).resolve()))
        update_post(conn, a.post, **fields)
    print(f"#{a.post}: {len(ids)} ficheiro(s) associados")


def cmd_edit(a):
    fields = {k: v for k, v in (("caption", a.caption), ("title", a.title),
                                ("scheduled_at", a.when and _aware(a.when))) if v}
    if a.caption_file:
        fields["caption"] = Path(a.caption_file).read_text(encoding="utf-8")
    with connect() as conn:
        update_post(conn, a.id, **fields)
    print(f"#{a.id} atualizado")


def cmd_schedule(a):
    from .scheduler import parse_dt
    dt = parse_dt(a.when)
    with connect() as conn:
        update_post(conn, a.id, scheduled_at=dt.isoformat())
    print(f"#{a.id} agendado para {dt:%Y-%m-%d %H:%M}")


def cmd_approve(a):
    from .scheduler import all_problems
    with connect() as conn:
        for pid in a.ids:
            problems = all_problems(conn, get_post(conn, pid))
            if problems and not a.force:
                print(f"#{pid} não aprovado: {', '.join(problems)} (usa --force para ignorar)")
                continue
            update_post(conn, pid, status="approved", error=None)
            print(f"#{pid} aprovado ✔")


def cmd_fit_format(a):
    """Cria versões dos ficheiros no tamanho certo para a rede, sem cortar nada (fundo desfocado)."""
    from .db import media_paths
    from .media import formats
    from .scheduler import format_report
    with connect() as conn:
        row = get_post(conn, a.post)
        rep = format_report(conn, row)
        if not rep.spec.get("size"):
            print(f"#{a.post}: nada a ajustar ({'; '.join(rep.problems) or 'sem tamanho definido'})")
            return
        ids = json.loads(row["media_ids"] or "[]")
        out_dir = DATA_DIR / "renders" / "ajustados"
        out_dir.mkdir(parents=True, exist_ok=True)
        new_ids = []
        for mid, path, item in zip(ids, media_paths(conn, ids), rep.items):
            fixable = item.width and any(k in " ".join(item.notes) for k in (
                "proporção", "resolução", "pequeno", "largura", "imagens por segundo", "fora do aceite"))
            if item.verdict == "ok" or not fixable:
                new_ids.append(mid)
                continue
            spec = rep.spec if not item.video or rep.kind == "video" else \
                (formats.spec_for(rep.platform, "video") or rep.spec)
            size = tuple(spec["size"])
            stem = f"post{a.post}_{mid}_{size[0]}x{size[1]}"
            if item.video:
                lo, hi = spec.get("fps", (0, 999))
                fps = 30 if item.fps and not (lo - 0.5 <= item.fps <= hi + 0.5) else None
                out = formats.fit_video(path, str(out_dir / f"{stem}.mp4"), size, fps=fps)
            else:
                out = formats.fit_image(path, str(out_dir / f"{stem}.jpg"), size)
            old = conn.execute("SELECT kind, meta FROM media WHERE id=?", (mid,)).fetchone()
            meta = {**json.loads(old["meta"] or "{}"), "ajustado_de": mid}
            new_ids.append(add_media(conn, old["kind"], out, meta=meta))
            print(f"✔ ficheiro {len(new_ids)}: {item.size} → {size[0]}×{size[1]}")
        if new_ids != ids:
            update_post(conn, a.post, media_ids=new_ids, error=None)
        print(f"#{a.post}: {format_report(conn, get_post(conn, a.post)).verdict_label}")


def make_quote_carousel(conn, acc_id: str, frases: list[str], *, title: str = "", caption: str = "",
                        scheduled_at: str | None = None, auto_date: bool = False, use_ai: bool = True,
                        photos: list[str] | None = None, slide_text: str = "") -> int:
    """Uma imagem de frase por linha (estilo da 'Imagem com frase') e UM post do tipo carrossel, 'Para aprovar'.
    No estilo «Escuro premium»: um slide por fotografia (as carregadas ou, em falta, da biblioteca), sem texto."""
    from . import style
    from .media import image_gen
    from .media.formats import spec_for
    frases = [f.strip() for f in frases if f.strip()]
    acc = account(acc_id)                      # aplica a identidade visual da conta (preto e dourado nas pessoais)
    mn, mx = spec_for(acc.platform, "carousel").get("count", (2, 10))
    if not mn <= len(frases) <= mx:
        raise SystemExit(f"Um carrossel em {acc.name} leva {mn} a {mx} frases (recebi {len(frases)}).")
    size = _render_size(acc, "image")
    out = _out_dir("images", f"carrossel_frases_{datetime.now():%Y%m%d_%H%M%S}")
    if style.is_dark():
        pics = [p for p in (photos or []) if p]
        if len(pics) < len(frases):
            from .media.stock import find_visual
            used = {str(p) for p in pics}
            for f in frases[len(pics):]:
                found = find_visual(style.scene_query(f), "image", used)
                if found:
                    used.add(str(found))
                    pics.append(str(found))
        paths = image_gen.carousel([], out, size=size, photos=pics[:mx])
        # 16/12/2026: o «carrossel de frases» é informativo por natureza (as frases são o conteúdo): por omissão cada
        # slide leva a sua frase em letra branca; «Texto nos slides: não» deixa-os limpos. A capa (1.º) fica limpa
        # só quando há mais fotos do que frases.
        with_text = slide_text != "nao"
        if with_text:
            from .media import image_text
            ws = style.white_text_style()
            paths = [image_text.render(p, f, ws, Path(p).with_name(Path(p).stem + "_txt.jpg")) if f else p
                     for p, f in zip(paths, frases + [""] * len(paths))]
        ids = [add_media(conn, "image", str(p), None, {"estilo": style.ESCURO, **({"frase": f} if with_text and f
                                                                                  else {})})
               for p, f in zip(paths, frases + [""] * len(paths))]
        when = scheduled_at if scheduled_at is not None else (_next_slot(conn, acc_id) if auto_date else None)
        hashtags: list[str] = []
        if not caption and use_ai:
            caption, hashtags = _ai_caption(acc, "carrossel", ("Carrossel de fotografias com uma frase curta em cada "
                                            "slide. " if with_text else "Carrossel só de fotografias (sem texto nas "
                                            "imagens). ") + "Ideia, numa legenda curta:\n" + "\n".join(frases))
        return add_post(conn, account_id=acc_id, format="carousel", title=(title or frases[0])[:80],
                        caption=caption or frases[0], hashtags=hashtags, media_ids=ids, scheduled_at=when,
                        status="draft")
    paths = [image_gen.quote_card(f, out / f"{i:02d}.jpg", size=size) for i, f in enumerate(frases, 1)]
    ids = [add_media(conn, "image", str(p), None, {"frase": f}) for p, f in zip(paths, frases)]
    when = scheduled_at if scheduled_at is not None else (_next_slot(conn, acc_id) if auto_date else None)
    hashtags: list[str] = []
    if not caption and use_ai:
        caption, hashtags = _ai_caption(acc, "carrossel", "Uma imagem por frase, por esta ordem:\n"
                                        + "\n".join(f"{i}. {f}" for i, f in enumerate(frases, 1)))
    return add_post(conn, account_id=acc_id, format="carousel", title=(title or frases[0])[:80],
                    caption=caption, hashtags=hashtags, media_ids=ids, scheduled_at=when, status="draft")


def _safe(account_id: str, caption: str) -> str:
    """Legenda escrita pela IA → sem termos proibidos (ex.: AURON nas contas da Carretos), ver content/guard.py."""
    from .content.guard import sanitize
    return sanitize(account_id, caption or "")


def _ai_caption(acc, fmt: str, brief: str) -> tuple[str, list[str]]:
    """Legenda pela IA; sem chave ou com erro devolve vazio (a página pede para escrever ou pedir à IA)."""
    import os
    if not os.environ.get("SOCIAL_ANTHROPIC_API_KEY"):
        print("(sem chave da IA: a legenda fica por escrever)")
        return "", []
    try:
        from .content.ai import write_caption
        from .content.guard import sanitize
        res = write_caption(acc, fmt, brief)
        return sanitize(acc.id, res.get("caption", "").strip()), res.get("hashtags") or []
    except Exception as exc:  # noqa: BLE001
        print(f"(a IA não escreveu a legenda: {exc})")
        return "", []


def cmd_caption_ai(a):
    """Pede à IA a legenda de uma publicação que ainda não a tem (a partir do título, gancho e frases)."""
    with connect() as conn:
        row, extra = _post_meta(conn, a.post)
        if row["format"] == "story":
            raise SystemExit(f"A #{a.post} é uma story: não leva legenda (o texto vai na própria imagem).")
        acc = account(row["account_id"])
        ids = json.loads(row["media_ids"] or "[]")
        frases = [json.loads(m["meta"] or "{}").get("frase") for m in conn.execute(
            f"SELECT meta FROM media WHERE id IN ({','.join('?' * len(ids)) or 'NULL'})", ids)]
        brief = "\n".join(x for x in [f"Título: {row['title'] or ''}", f"Gancho: {row['hook'] or ''}",
                                       *[f"Frase: {f}" for f in frases if f],
                                       *[f"Slide: {s}" for s in extra.get("slides") or []]] if x.split(": ", 1)[1])
        caption, tags = _ai_caption(acc, row["format"] or "imagem", brief or "(sem descrição)")
        if not caption:
            raise SystemExit("Não foi possível gerar a legenda.")
        if (row["title"] or "").startswith("[TESTE]") or (row["caption"] or "").startswith("[TESTE]"):
            caption = "[TESTE] " + caption.removeprefix("[TESTE]").lstrip()   # nunca parecer um post real
        update_post(conn, a.post, caption=caption, hashtags=tags)
    print(f"#{a.post}: legenda escrita pela IA")


def cmd_adapt_caption(a):
    """«⧉ Copiar para outras contas» → «✦ Adaptar legenda com a IA para esta conta» (não aprova nem publica)."""
    from .content.ai import adapt_caption
    with connect() as conn:
        row = get_post(conn, a.post)
        acc = account(row["account_id"])
        origin = accounts().get(a.de) if a.de else None
        if not (row["caption"] or "").strip():
            raise SystemExit("A publicação não tem legenda para adaptar.")
        caption = adapt_caption(acc, row["caption"], origin)
        if not caption:
            raise SystemExit("Não foi possível adaptar a legenda.")
        update_post(conn, a.post, caption=caption)
    print(f"Publicação #{a.post}: legenda adaptada pela IA a {acc.name}")


def cmd_quote_carousel(a):
    frases = list(a.frase or [])
    if a.ficheiro:
        frases += Path(a.ficheiro).read_text(encoding="utf-8").splitlines()
    with connect() as conn:
        pid = make_quote_carousel(conn, a.account, frases, caption=a.legenda or "",
                                  scheduled_at=_aware(a.schedule) if a.schedule else None, photos=a.foto or [],
                                  slide_text=getattr(a, "slide_text", "") or "")
    print(f"Criada publicação #{pid} (carrossel com {len([f for f in frases if f.strip()])} imagens, Para aprovar)")


EXEMPLO_FRASES = ["A consistência vence o talento quando o talento não aparece.",
                  "Cada carro que sai bem reparado é a melhor publicidade.",
                  "Não vendemos peças. Vendemos confiança."]


def cmd_example_carousel(a):
    """Post de TESTE (Instagram pessoal), carrossel de 3 frases, Para aprovar e SEM data (nunca sai sozinho).
    No estilo «Escuro premium» os slides são 3 fotografias de teste (luz prateada num fundo escuro, sem texto)."""
    from . import style
    photos: list[str] = []
    if style.is_dark("ig_davidcarreto"):
        from PIL import Image, ImageDraw, ImageFilter
        out = _out_dir("images", "exemplo_escuro")
        for i in range(3):
            im = Image.new("RGB", (1080, 1350), (14, 14, 16))
            glow = Image.new("RGB", im.size, (0, 0, 0))
            ImageDraw.Draw(glow).ellipse((200 + 120 * i, 300, 880 - 60 * i, 1050), fill=(190, 192, 198))
            im = Image.blend(im, glow.filter(ImageFilter.GaussianBlur(120)), 0.75)
            p = out / f"exemplo_{i + 1}.jpg"
            im.save(p, quality=92)
            photos.append(str(p))
    with connect() as conn:
        pid = make_quote_carousel(conn, "ig_davidcarreto", EXEMPLO_FRASES,
                                  title="[TESTE] Carrossel de exemplo (não publicar)",
                                  caption="[TESTE] Carrossel de exemplo: não publicar.", use_ai=False, photos=photos)
    print(f"Criada publicação de teste #{pid}: carrossel com 3 imagens, Para aprovar, sem data.")


def cmd_youtube_test(a):
    """Envia para o canal de YouTube um Short de TESTE de 5 s, sempre PRIVADO (ninguém o vê; pode ser apagado)."""
    import html as _html
    import subprocess
    from PIL import Image, ImageDraw
    from . import notify
    from .config import save_account_override
    from .media import image_gen
    from .publishers.base import PublishRequest
    from .publishers.youtube import YouTubePublisher
    acc = account(a.account)
    out = _out_dir("teste_youtube", acc.id)
    frames = []
    for i in (1, 2):
        im = Image.new("RGB", (1080, 1920), (17, 17, 17))
        d = ImageDraw.Draw(im)
        d.rectangle([60, 60, 1020, 1860], outline=(212, 175, 55), width=12)
        big, small = image_gen._font(True, 120), image_gen._font(False, 52)
        for text, font, y, fill in ((f"[TESTE] {i}/2", big, 820, (255, 255, 255)),
                                    ("Carretos Studio · YouTube", small, 1000, (212, 175, 55))):
            w = d.textlength(text, font=font)
            d.text(((1080 - w) / 2, y), text, font=font, fill=fill)
        f = out / f"teste_youtube_{i}.jpg"
        im.save(f, quality=92)
        frames.append(str(f))
    video = out / "teste_youtube.mp4"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-t", "2.5", "-i", frames[0], "-loop", "1", "-t", "2.5",
                    "-i", frames[1], "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                    "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0,scale=1080:1920,fps=30,format=yuv420p[v]",
                    "-map", "[v]", "-map", "2:a", "-shortest", "-c:v", "libx264", "-c:a", "aac", str(video)], check=True)
    import time as _time
    from .youtube_connect import public_uploads, video_status
    wants = "unlisted" if public_uploads() else "private"   # com os públicos ligados: testa «não listado» (ninguém o vê)
    res = YouTubePublisher().publish(PublishRequest(
        account=acc, format="reel", media=[str(video)], private=wants == "private", unlisted=wants == "unlisted",
        title="[TESTE] Carretos Studio",
        caption="Teste automático do Carretos Studio (ninguém o vê: privado ou não listado). Pode ser apagado."))
    save_account_override(acc.id, yt_test_video=res.remote_id)
    _time.sleep(5)
    try:
        st = video_status(acc, res.remote_id)
    except Exception:  # noqa: BLE001
        st = {}
    got = st.get("privacyStatus") or "?"
    names = {"private": "PRIVADO", "unlisted": "NÃO LISTADO", "public": "PÚBLICO", "?": "desconhecido"}
    locked = wants == "unlisted" and got == "private"
    verdict = ("✘ A Google BLOQUEOU como privado: os vídeos da API ainda ficam privados (é preciso a auditoria)."
               if locked else "✔ Ficou como pedido: os vídeos públicos já não ficam presos." if wants == "unlisted"
               else "✔ Ficou privado (os vídeos públicos estão desligados no ⚙).")
    print(f"✔ Short de TESTE enviado: pedido {names[wants]}, ficou {names.get(got, got)}: {res.url} (id {res.remote_id})")
    print(verdict)
    try:
        notify.send(f"{'⚠️' if locked else '✅'} <b>Short de teste enviado</b> · <b>{_html.escape(acc.name.split('(')[0].strip())}</b> · "
                    f"<b>YouTube</b>\nPedido: <b>{names[wants]}</b> · ficou: <b>{names.get(got, got)}</b>\n{_html.escape(verdict)}\n"
                    "Ninguém o vê. Depois apague-o (Studio → Contas → «Apagar o Short de teste»).",
                    buttons=[("▶️ Ver no YouTube Studio", f"https://studio.youtube.com/video/{res.remote_id}/edit")],
                    html=True, silent=True)
    except Exception:  # noqa: BLE001
        pass


def cmd_multi(a):
    """Criar para várias contas da mesma marca: corre a criação na 1.ª e reusa o resultado nas outras."""
    import json as _json
    from .multi import run
    inner = [x for x in a.rest if x != "--"]
    raise SystemExit(run(inner, [x for x in a.accounts.split(",") if x], _json.loads(a.when or "{}")))


def cmd_tiktok_test(a):
    """Envia para os rascunhos do TikTok um vídeo curto e um carrossel de 2 fotos de TESTE (nada é publicado)."""
    import subprocess
    from PIL import Image, ImageDraw
    from .media import image_gen
    from .publishers.base import PublishRequest
    from .publishers.tiktok import PRIVACY, TikTokPublisher, _send_caption
    from .tiktok_connect import ensure_fresh
    acc = account(a.account)
    out = _out_dir("teste_tiktok", acc.id)
    video = out / "teste_tiktok.mp4"
    photos = []
    for i in (1, 2):                                   # com texto, no tipo de letra das imagens reais
        im = Image.new("RGB", (1080, 1920), (17, 17, 17))
        d = ImageDraw.Draw(im)
        d.rectangle([60, 60, 1020, 1860], outline=(212, 175, 55), width=12)
        big, small = image_gen._font(True, 120), image_gen._font(False, 52)
        for text, font, y, fill in ((f"[TESTE] {i}/2", big, 820, (255, 255, 255)),
                                    ("Carretos Studio", small, 1000, (212, 175, 55))):
            w = d.textlength(text, font=font)
            d.text(((1080 - w) / 2, y), text, font=font, fill=fill)
        p = out / f"teste_tiktok_{i}.jpg"
        im.save(p, quality=92)
        photos.append(str(p))
    print(f"Tipo de letra usado: {getattr(big, 'path', '?')}")
    # vídeo de teste a partir das mesmas imagens (2,5 s cada), com som silencioso
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-t", "2.5", "-i", photos[0], "-loop", "1", "-t", "2.5",
                    "-i", photos[1], "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                    "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0,scale=1080:1920,fps=30,format=yuv420p[v]",
                    "-map", "[v]", "-map", "2:a", "-shortest", "-c:v", "libx264", "-c:a", "aac", str(video)], check=True)
    from .media.formats import is_blank_video
    if is_blank_video(str(video)):
        raise SystemExit(f"✘ Vídeo de teste: saiu vazio (uma só cor, {video.stat().st_size // 1024} KB). Não enviado.")
    print(f"Vídeo de teste: com texto ✓ ({video.stat().st_size // 1024} KB, 5 s, 1080×1920)")
    # pré-visualização no dashboard: uma publicação [TESTE] com o que foi enviado (sem data: nunca é publicada)
    with connect() as conn:
        ids = [add_media(conn, "image", p) for p in photos]
        vid = add_media(conn, "video", str(video))
        pv_photos = add_post(conn, account_id=acc.id, format="carousel", status="tiktok_draft", media_ids=ids,
                             title="[TESTE] Carrossel enviado para os rascunhos do TikTok",
                             caption="[TESTE] Carrossel de teste do Carretos Studio.")
        pv_video = add_post(conn, account_id=acc.id, format="video", status="tiktok_draft", media_ids=[vid],
                            title="[TESTE] Vídeo enviado para os rascunhos do TikTok",
                            caption="[TESTE] Legenda de teste do vídeo do Carretos Studio.")
    pub = TikTokPublisher()
    pub.h = {"Authorization": f"Bearer {ensure_fresh(acc)}", "Content-Type": "application/json; charset=UTF-8"}
    ok = True
    for label, pv, run in (("Vídeo", pv_video, lambda: pub._video(video)),
                           ("Carrossel de 2 fotos", pv_photos, lambda: pub._photos(photos, PublishRequest(
                               account=acc, format="carousel", caption="[TESTE] Carrossel de teste do Carretos Studio.",
                               media=photos, title="[TESTE] Carrossel de teste")))):
        try:
            pid = run()
            st = pub._wait(pid)
            print(f"✔ {label}: a TikTok confirmou ({' → '.join(st['trace'])}; publish_id {pid}) – está nos rascunhos "
                  f"de @{acc.handle}; pode demorar alguns minutos a aparecer completo na app. Pré-visualização: /post/{pv}")
            if label == "Vídeo":
                for line in _send_caption(PublishRequest(account=acc, format="video", media=[str(video)],
                                                         caption="[TESTE] Legenda de teste do vídeo do Carretos Studio."),
                                          test=True):
                    print(line)
        except Exception as exc:  # noqa: BLE001
            ok = False
            print(f"✘ {label}: {exc}")
    print(PRIVACY)
    if not ok:
        raise SystemExit("Pelo menos um envio foi recusado (ver acima). Os posts desta conta seguem em modo assistido.")


def cmd_restore(a):
    """Repõe a imagem/vídeo de uma publicação: um ficheiro indicado, ou a última versão do histórico."""
    from .db import post_history
    with connect() as conn:
        row = get_post(conn, a.post)
        if a.ficheiro:
            path = str(Path(a.ficheiro).resolve())
            if not Path(path).exists():
                raise SystemExit(f"O ficheiro não existe: {path}")
            found = conn.execute("SELECT id FROM media WHERE path=? ORDER BY id DESC LIMIT 1", (path,)).fetchone()
            kind = "video" if path.lower().endswith((".mp4", ".mov")) else "image"
            ids = [found["id"] if found else add_media(conn, kind, path)]
        else:
            prev = next((h for h in post_history(conn, a.post)
                         if h["field"] == "media_ids" and json.loads(h["old"] or "[]")), None)
            if not prev:
                raise SystemExit("Sem versão anterior no histórico. Indica o ficheiro: --ficheiro CAMINHO")
            ids = json.loads(prev["old"])
        fields = {"media_ids": ids, "error": None}
        if a.estado:
            fields["status"] = a.estado
        elif row["status"] == "idea":
            fields["status"] = "draft"
        update_post(conn, a.post, **fields)
        row = get_post(conn, a.post)
    print(f"#{a.post}: media {json.loads(row['media_ids'])} · estado {row['status']}")


def cmd_backup(a):
    from .db import backup
    dest = backup(a.motivo)
    print(f"Cópia da base de dados: {dest}" if dest else "Ainda não há base de dados.")


def cmd_apagar_publicacoes(a):
    """Apaga DE VEZ publicações que nunca saíram numa rede (cópia de segurança antes; ver apagar.py)."""
    from .apagar import delete_posts, parse_ids, summary
    try:
        ids = parse_ids(" ".join(a.ids))
    except ValueError as exc:
        raise SystemExit(f"Números inválidos: {exc}")
    if not ids:
        raise SystemExit("Indique os números das publicações (ex.: 89,90,91,97-120).")
    print(summary(delete_posts(ids)))


def cmd_ver_aviso(a):
    """Diagnóstico: comentários/mensagens com este texto e o que aconteceu ao aviso de cada um (só lê)."""
    import json as _json
    from . import config as _c, notify
    from .db import connect
    txt = " ".join(a.texto).strip()
    print(f"Telegram do David: {'configurado' if notify.enabled() else 'NÃO configurado'}")
    with connect() as conn:
        rows = conn.execute("SELECT id, account_id, network, kind, author, text, status, note, intent, category, "
                            "created_at FROM inbox WHERE text LIKE ? ORDER BY id DESC LIMIT 10", (f"%{txt}%",)).fetchall()
    if not rows:
        print(f"Nenhum comentário/mensagem com «{txt}».")
        return
    path = _c.DATA_DIR / "avisos_comentarios.jsonl"
    log = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    for r in rows:
        print(f"\n#{r['id']} · {r['created_at']} · {r['account_id']} · {r['network']} · {r['kind']} · {r['author']}")
        print(f"  texto: {(r['text'] or '')[:200]}")
        print(f"  estado: {r['status']} · intenção: {r['intent']} · categoria: {r['category']} · nota: {r['note']}")
        hits = [_json.loads(x) for x in log if f"#{r['id']} (" in x]
        if hits:
            for h in hits:
                print(f"  aviso {h.get('at')}: {h.get('linha')}")
        else:
            print("  aviso: nenhum registado (não chegou a ser enviado; ver journalctl à hora do comentário)")


def cmd_telegram_destino(a):
    """Diagnóstico (só lê, não envia nada): para que chat do Telegram vão os avisos de comentários e o resumo semanal."""
    import json as _json
    from . import config as _c, notify
    info = notify.chat_info()
    if info.get("ok"):
        print(f"Chat do Telegram (TELEGRAM_CHAT_ID): {info['tail']} · nome: {info['nome'] or '(sem nome)'}"
              f" · tipo: {info['tipo']}{' · @' + info['username'] if info.get('username') else ''}")
    else:
        print(f"Chat do Telegram: {info.get('tail', '?')} · não foi possível ler o nome: {info.get('erro')}")
    print("Avisos de comentários (inbox._tg → notify.send) e resumo semanal (routine.weekly_summary → notify.send):"
          " os dois vão para ESTE mesmo chat (TELEGRAM_CHAT_ID).")
    print("Aprovações de publicação dos membros da equipa: chat próprio de cada um (team_telegram); não se mexeu.")
    path = _c.DATA_DIR / "avisos_comentarios.jsonl"
    log = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    for item in a.item or []:
        hits = [_json.loads(x) for x in log if f"#{item} (" in x]
        for h in hits:
            print(f"  #{item}: {h.get('at')} · {h.get('linha')}")
        if not hits:
            print(f"  #{item}: sem linha no registo de avisos")
        elif not any("para o chat" in h.get("linha", "") for h in hits):
            print(f"  #{item}: registado antes de 13/12/2026 (o registo ainda não dizia o chat); nessa altura só havia "
                  f"um destino possível para os avisos de comentários: TELEGRAM_CHAT_ID = {notify.chat_tail()}"
                  " (se não foi mudado em ⚙ entretanto).")


def cmd_aviso_teste(a):
    """Mostra (e, com --enviar, envia ao Telegram do David marcado como TESTE) o aviso de um comentário simulado
    de uma conta da equipa. Não grava nada na base de dados e não responde a ninguém."""
    from . import inbox, notify
    acc = account(a.conta)
    net = {"facebook_page": "facebook", "linkedin_org": "linkedin"}.get(acc.platform, acc.platform)
    row = {"id": 0, "account_id": acc.id, "network": net, "kind": "comment", "author": "Cliente Teste",
           "author_id": "teste", "text": a.texto, "external_id": "", "context": "", "post_text": "",
           "created_at": datetime.now().isoformat(timespec="seconds"), "status": "ignored", "note": "", "reply": "", "intent": "", "category": ""}
    sent: list[str] = []
    real, real_log = notify.send, inbox._log_aviso
    notify.send = lambda text, *x, **k: sent.append(text)
    inbox._log_aviso = lambda *x, **k: None                 # simulação: não fica no registo de avisos
    try:
        inbox._notify_team_ignored(acc, row, 0, a.motivo)
    finally:
        notify.send, inbox._log_aviso = real, real_log
    for t in sent:
        print(notify.PREFIX + t)
        if a.enviar:
            notify.send("🧪 TESTE (comentário simulado, não é real)\n" + t, html=True)
            print(f"\n→ enviado ao chat {notify.chat_tail()} marcado como TESTE")
    if not sent:
        print("(nenhum aviso: esta conta não está nas contas da equipa ou os avisos estão desligados)")


def cmd_frases_proibidas(a):
    """Diagnóstico (só lê): textos públicos com palavras proibidas («assistente», «agente», «bot», «24h», «24 horas»,
    «a qualquer hora», «resposta na hora», 91 030 34 08) nas fichas do Conhecimento, nos textos do ⚙ e nas
    respostas enviadas nos últimos 30 dias. Na marca Carretos Group, também «AURON» e links do AURON."""
    import os as _os
    from .poucos_canais import PUBLIC_FORBIDDEN
    auron = __import__("re").compile(r"auron", __import__("re").I)
    total = 0
    with connect() as conn:
        print("== Conhecimento (fichas) ==")
        for r in conn.execute("SELECT id, brand, section, status, base_key, text, answer, value FROM knowledge ORDER BY brand, id"):
            txt = " · ".join(x for x in (r["text"], r["answer"], r["value"]) if x)
            m = PUBLIC_FORBIDDEN.search(txt) or (auron.search(txt) if r["brand"] == "geral" else None)
            if m:
                total += 1
                print(f"  #{r['id']} [{r['brand']}/{r['section']}/{r['status']}]{' ' + r['base_key'] if r['base_key'] else ''}"
                      f": «{m.group(0)}» em «{txt[:160]}»")
        print("== ⚙ Configurar (textos) ==")
        for k in sorted(_os.environ):
            if not (k.startswith("POUCOS_CANAIS_") or k.endswith(("_TEXTO", "_SAUDACAO", "_LEMBRETE", "_COMENTARIO"))):
                continue
            m = PUBLIC_FORBIDDEN.search(_os.environ[k].replace("\\n", " "))
            if m:
                total += 1
                print(f"  {k}: «{m.group(0)}»")
        print("== Respostas enviadas (últimos 30 dias) ==")
        since = (datetime.now() - timedelta(days=30)).isoformat(timespec="seconds")
        n = 0
        for r in conn.execute("SELECT id, account_id, created_at, reply, private_reply FROM inbox WHERE status='respondido' "
                              "AND created_at >= ? ORDER BY id DESC", (since,)):
            m = PUBLIC_FORBIDDEN.search(" ".join(x for x in (r["reply"], r["private_reply"]) if x))
            if m:
                n += 1
                if n <= 15:
                    print(f"  #{r['id']} {r['account_id']} {r['created_at'][:16]}: «{m.group(0)}»")
        total += n
        if n > 15:
            print(f"  … e mais {n - 15}")
    print(f"\nTotal: {total} ocorrência(s)." if total else "\nNenhuma ocorrência.")
    print("(As fichas «interno»/«em desenvolvimento» nunca se publicam; as respostas já enviadas não se apagam aqui.)")


def cmd_manual_lista(a):
    """Diagnóstico (só lê): publicações em «Publicar à mão» (Enviado p/ telemóvel e rascunhos do TikTok)."""
    with connect() as conn:
        rows = conn.execute("SELECT id, account_id, status, title, scheduled_at FROM posts "
                            "WHERE status IN ('assist_sent','tiktok_draft') ORDER BY id").fetchall()
        wanted = [int(x) for x in (a.ids or [])]
        for pid in wanted:
            r = conn.execute("SELECT id, status FROM posts WHERE id=?", (pid,)).fetchone()
            ok = r and r["status"] in ("assist_sent", "tiktok_draft")
            print(f"#{pid}: " + (f"na lista ({r['status']}) → botão «✕ Retirar» aparece a quem tem «Aprovar»" if ok
                                 else f"NÃO está na lista (estado: {r['status'] if r else 'não existe'})"))
    print(f"\nEm «Publicar à mão»: {len(rows)} publicação(ões)")
    for r in rows:
        print(f"  #{r['id']} · {r['account_id']} · {r['status']} · {(r['scheduled_at'] or 'sem data')[:16]} · {(r['title'] or '')[:60]}")


def cmd_tiktok_diagnostico(a):
    """Diagnóstico dos comentários do TikTok (só lê: pedidos GET à API; não entrega ao inbox, não responde, não apaga).
    Mostra os vídeos lidos, quantos comentários cada um devolve, o que fica de fora e porquê, e procura um texto."""
    import json as _json
    from . import config as _c, tiktok_business as ttb
    from .db import connect as _connect
    try:
        st = _json.loads(ttb._state_path().read_text(encoding="utf-8")) if ttb._state_path().exists() else {}
    except (OSError, ValueError):
        st = {}
    print(f"App TikTok for Business: {'configurada' if ttb.configured() else 'NÃO configurada (TTB_APP_ID/TTB_APP_SECRET)'}")
    for acc_id in ([a.conta] if a.conta else ttb.ALLOWED):
        print(f"\n== {acc_id} ==")
        print("Estado:", ttb.status(acc_id)["text"])
        if not ttb.linked(acc_id):
            continue
        try:
            info = ttb.account_info(acc_id)
            print(f"Conta na API: @{info.get('username', '?')} · {info.get('display_name', '')}")
        except Exception as exc:  # noqa: BLE001
            from .redact import redact
            print("Conta na API: ERRO", redact(str(exc))[:300])
        old_since = (st.get("since") or {}).get(acc_id, "")
        since = ttb.start_of_reading(acc_id, _json.loads(_json.dumps(st)))   # cópia: não grava nada
        print(f"Início da leitura: antes {old_since[:16].replace('T', ' ') or '(nenhum)'} · com a correção "
              f"{since[:16].replace('T', ' ')}")
        try:
            res = ttb.scan(acc_id, since)
        except Exception as exc:  # noqa: BLE001
            from .redact import redact
            print("Leitura: ERRO", redact(str(exc))[:300])
            continue
        print(f"Vídeos lidos: {len(res['videos'])}")
        for v in res["videos"]:
            print(f"  {v['id']} · {v['quando'][:16].replace('T', ' ')} · {v['comentarios']} comentário(s) · {v['legenda']}")
        for e in res["errors"]:
            print("  ERRO", e)
        if res.get("raw_keys"):
            print("Campos de um comentário (API):", ", ".join(res["raw_keys"]))
        print("Ficam de fora:", ", ".join(f"{n} {k}" for k, n in res["skipped"].items()) or "nenhum")
        with _connect() as conn:
            have = {r["external_id"] for r in conn.execute("SELECT external_id FROM inbox WHERE network='tiktok'")}
        pend = [i for i in res["items"] if i["external_id"] not in have]
        print(f"Entrariam no Studio na próxima leitura: {len(pend)} "
              f"({sum(1 for i in pend if i.get('late'))} com atraso → só aprovação, nunca resposta automática)")
        txt = (" ".join(a.texto or [])).strip().lower()
        if txt:
            hits = [x for x in res["seen"] if txt in (x["texto"] or "").lower()]
            print(f"Procura «{txt}»: {len(hits)}")
            for x in hits:
                where = ("já está no Studio" if x["id"] in have else
                         f"FICA DE FORA: {x['fica_de_fora']}" if x["fica_de_fora"] else "entra na próxima leitura")
                print(f"  {x['quando'][:16].replace('T', ' ')} · {x['autor']} · vídeo {x['video']} · «{x['texto']}» → {where}")
        recent = sorted(res["seen"], key=lambda x: x["quando"] or "", reverse=True)[:8]
        if recent:
            print("Comentários mais recentes devolvidos pela API:")
            for x in recent:
                print(f"  {x['quando'][:16].replace('T', ' ')} · {x['autor']} · «{x['texto'][:60]}»"
                      f"{' · de fora: ' + x['fica_de_fora'] if x['fica_de_fora'] else ''}")


def cmd_reject(a):
    with connect() as conn:
        for pid in a.ids:
            update_post(conn, pid, status="idea" if a.regenerate else "rejected")
            print(f"#{pid} {'volta a ideia (será regenerado)' if a.regenerate else 'rejeitado'}")


def cmd_calendar(a):
    from .content.planner import calendar
    start = date.fromisoformat(a.start) if a.start else date.today()
    with connect() as conn:
        rows = calendar(conn, start, a.days)
    icons = {"idea": "💭", "draft": "📝", "approved": "✅", "published": "🚀", "failed": "⚠️",
             "assist_sent": "📲", "rejected": "✖", "withdrawn": "✕"}
    day = None
    for r in rows:
        d = r["scheduled_at"][:10]
        if d != day:
            day = d
            print(f"\n{datetime.fromisoformat(d):%a %d/%m}")
        media = "🎬" if json.loads(r["media_ids"] or "[]") else "  "
        print(f"  {r['scheduled_at'][11:16]} {icons.get(r['status'], '?')} {media} #{r['id']:<4} "
              f"{r['account_id']:18} {r['format']:9} {r['title'] or r['pillar']}")


def cmd_publish_due(a):
    from .scheduler import tick
    lines = tick(dry_run=a.dry_run)
    print("\n".join(lines) if lines else "Nada para publicar agora.")


def cmd_publish(a):
    from .scheduler import publish_post
    with connect() as conn:
        print(publish_post(conn, a.id, a.dry_run))


def cmd_run(a):
    from .scheduler import run_forever
    run_forever(a.interval)


def cmd_correio(a):
    from .mail_receiver import run
    run(port=a.porta)


def cmd_dashboard(a):
    from .dashboard import build
    p = build(a.days)
    print(f"Painel: {p}")



def _library_names(limit: int = 60) -> list[str]:
    from .media.stock import LIBRARY
    if not LIBRARY.exists():
        return []
    import yaml
    tags_file = LIBRARY / "etiquetas.yaml"
    tags = (yaml.safe_load(tags_file.read_text(encoding="utf-8")) or {}) if tags_file.exists() else {}
    names = sorted(p.name for p in LIBRARY.rglob("*") if p.is_file() and p.suffix.lower() in
                   {".jpg", ".jpeg", ".png", ".webp", ".mp4", ".mov"})[:limit]
    # a IA recebe o ficheiro + o que mostra, para escolher o fundo certo em "visual"
    return [f"{n} ({', '.join(tags[n][:8])})" if n in tags else n for n in names]


def _voice_used(narrator: str) -> str:
    """Nome da voz que fica de facto no vídeo (a da conta, ou a genérica se a da conta ainda não estiver aprovada)."""
    from .media import voice
    cfg = voice.narrator(narrator)
    if cfg.get("engine") == "elevenlabs":
        for c in voice.choices():
            if c["id"] == narrator:
                return c["label"]
        return f"{narrator} (ElevenLabs)"
    return "Voz genérica" + ("" if narrator in ("generica", "") else f" (a voz «{narrator}» ainda não está pronta/aprovada)")


def no_own_media_message(acc, seconds: int = 35) -> str:
    """Conta pessoal sem fotos/vídeos reais do David: não se faz um vídeo com cenas sem ele; propõe o rosto IA."""
    from .media import fal_video
    est = fal_video.estimate_narration(min(int(seconds or 35), 30))
    return (f"A conta {acc.name} é pessoal: o vídeo só usa fotos/vídeos reais do David e não há nenhum na biblioteca "
            f"do servidor (assets/library/david) nem em «🧑 O meu rosto». Não criei o vídeo (não faço cenas sem o "
            f"David). Opções: carregar fotos/vídeos do David, ou criar com o rosto do David por IA (fal.ai, "
            f"custo estimado ≈ {est['usd_total']:.2f} USD para {est['clipes']} clipe(s); pede confirmação antes).")


def _require_own_media(acc, seconds: int = 35) -> None:
    from .media import stock
    if not stock.own_media():
        raise SystemExit(no_own_media_message(acc, seconds))


def _create_for(conn, acc, *, topic: str = "", post_id: int | None = None, storyboard_file: str | None = None,
                seconds: int = 35, narration: bool = True, music: bool = True, schedule: str | None = None,
                use_ai: bool = True, music_choice: str = "") -> dict:
    from .media import image_gen
    from .media.creator import create_video, storyboard_from_post
    from .progress import stage
    stage("guiao")
    post = extra = None
    if post_id:
        row, extra = _post_meta(conn, post_id)
        post = dict(row)
    if storyboard_file:
        sb = json.loads(Path(storyboard_file).read_text(encoding="utf-8"))
    elif use_ai:
        from .content.ai import storyboard
        brief = None
        if post:
            brief = {k: post[k] for k in ("title", "hook", "caption", "pillar")} | {
                "guiao": extra.get("script"), "textos_ecra": extra.get("on_screen_texts")}
        sb = storyboard(acc, topic or (post or {}).get("title") or "", seconds, (post or {}).get("pillar") or "",
                        brief, _library_names())
    elif post:
        sb = storyboard_from_post(post, extra)
    else:
        raise SystemExit("Sem IA: indica --storyboard ficheiro.json ou --post <id> com guião gerado.")
    w, h = _render_size(acc)
    out_dir = _out_dir(acc.id, "criados")
    (out_dir / "storyboards").mkdir(exist_ok=True)
    from .media.rosto import PERSONAL
    own_only = acc.id in PERSONAL                 # contas pessoais do David: só fotos/vídeos dele, nunca stock
    if own_only:
        _require_own_media(acc, seconds)
    speaks = narration and _narrator_ready(acc.narrator)
    music_value, track = ("auto" if music else None), None
    if music and music_choice:                     # música escolhida (faixa, categoria ou «nenhuma»)
        from .media import music_library as ml
        try:
            music_value, track = ml.resolve(music_choice)
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
        print(f"Música escolhida: {track['title'] if track else ml.choice_label(music_choice)}")
    res = create_video(sb, out_dir, size=(w, h), handle=acc.handle,
                       narration=speaks, narrator=acc.narrator,
                       music=music_value, own_only=own_only,
                       target_seconds=seconds if (use_ai and not storyboard_file) else None,
                       max_seconds=strategy()["render"].get(acc.platform, {}).get("max_seconds"))
    voice_info = {"locucao": _voice_used(acc.narrator) if speaks else "sem locução",
                  "fundos": {"do_david": res.get("own_scenes", 0), "banco_imagens": len(res.get("stock_sources") or []),
                             "cenas": res.get("scenes", 0), "so_material_do_david": own_only}}
    if music_choice:
        voice_info["musica"] = (track or {}).get("title") or ("sem música" if music_value is None else "automática")
    stem = Path(res["video"]).stem
    (out_dir / "storyboards" / f"{stem}.json").write_text(json.dumps(sb, ensure_ascii=False, indent=1),
                                                          encoding="utf-8")
    cover = image_gen.cover(res["cover_frame"], res.get("cover_text") or sb.get("title") or acc.name,
                            out_dir / f"{stem}_capa.jpg", size=(w, h))
    vid_id = add_media(conn, "video", res["video"], None, {"account": acc.id, "created_from_zero": True,
                                                         "stock": res.get("stock_sources", [])})
    cov_id = add_media(conn, "cover", cover, vid_id)
    res["cover"] = str(cover)
    if post_id:
        fields = {"media_ids": [vid_id], "cover_id": cov_id,
                  "script": json.dumps({**(extra or {}), **voice_info}, ensure_ascii=False)}
        if not post.get("caption") and res.get("caption"):
            fields.update(caption=_safe(acc.id, res["caption"]), hashtags=res.get("hashtags") or [])
        if post["status"] == "idea":
            fields["status"] = "draft"
        update_post(conn, post_id, **fields)
        res["post_id"] = post_id
    else:
        res["post_id"] = add_post(conn, account_id=acc.id, format="reel" if acc.platform == "instagram" else "video",
                                  title=res.get("title") or stem, hook=sb["scenes"][0].get("title", ""),
                                  caption=_safe(acc.id, res.get("caption") or ""), hashtags=res.get("hashtags") or [],
                                  media_ids=[vid_id], cover_id=cov_id,
                                  script=json.dumps(voice_info, ensure_ascii=False),
                                  scheduled_at=_when(conn, acc.id, schedule), status="draft")
    return res


def cmd_create_video(a):
    acc = account(a.account)
    if not (a.topic or a.post or a.storyboard):
        raise SystemExit("Indica --topic \"tema\", --post <id> ou --storyboard ficheiro.json")
    with connect() as conn:
        res = _create_for(conn, acc, topic=a.topic or "", post_id=a.post, storyboard_file=a.storyboard,
                          seconds=a.seconds, narration=not a.no_voice, music=not a.no_music, schedule=a.schedule,
                          use_ai=not a.no_ai, music_choice=getattr(a, "music", "") or "")
    for s in res["steps"]:
        print(" •", s)
    print(f"Vídeo: {res['video']} ({res['duration']} s)\nCapa:  {res['cover']}\nPublicação #{res['post_id']}")


def cmd_produce(a):
    """Piloto automático: cria o vídeo/imagem de todas as publicações planeadas que ainda não têm media."""
    from . import style
    from .media import image_gen
    start = datetime.now().isoformat()
    end = (datetime.now() + timedelta(days=a.days)).isoformat()
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM posts WHERE status IN ('idea','draft') AND media_ids='[]' AND scheduled_at BETWEEN ? AND ? "
            "ORDER BY scheduled_at", (start, end)).fetchall()
        if a.accounts:
            rows = [r for r in rows if r["account_id"] in a.accounts]
        print(f"{len(rows)} publicações sem media nos próximos {a.days} dias.")
        for r in rows:
            acc = account(r["account_id"])
            label = f"#{r['id']} {r['scheduled_at'][:16]} {acc.id} {r['format']}"
            try:
                if r["format"] in ("reel", "video"):
                    if a.only_images:
                        continue
                    res = _create_for(conn, acc, post_id=r["id"], seconds=a.seconds, use_ai=not a.no_ai)
                    print(f"{label} → 🎬 {Path(res['video']).name} ({res['duration']} s)")
                else:
                    _, extra = _post_meta(conn, r["id"])
                    size = _render_size(acc, "image")
                    out = _out_dir(acc.id, "criados")
                    title = extra.get("cover_text") or r["hook"] or r["title"] or r["pillar"]
                    photo_src = None
                    dark = style.is_dark()
                    if dark:                     # «Escuro premium»: fotografias tratadas, sem texto (tema da grelha)
                        from .media.stock import find_visual, source_of
                        query = style.scene_query(r["title"] or "", extra.get("grelha"))
                        n = min(6, len(extra.get("slides") or [])) if r["format"] == "carousel" else 1
                        used: set[str] = set()
                        pics = []
                        for _ in range(max(1, n)):
                            found = find_visual(query, "image", used)
                            if not found:
                                break
                            used.add(str(found))
                            pics.append(found)
                        photo_src = source_of(pics[0]) if pics else None
                        if r["format"] == "carousel" and len(pics) >= 2:
                            paths = image_gen.carousel([], out / f"carrossel_{r['id']}", size=size, photos=pics)
                        else:
                            paths = [image_gen.photo_post(pics[0] if pics else None, "", out / f"imagem_{r['id']}.jpg",
                                                          size=size)]
                    elif r["format"] == "carousel" and extra.get("slides"):
                        paths = image_gen.carousel(extra["slides"], out / f"carrossel_{r['id']}", size=size,
                                                   handle=acc.handle)
                    elif r["pillar"] in ("lideranca", "dificuldades") and r["hook"]:
                        paths = [image_gen.quote_card(r["hook"], out / f"frase_{r['id']}.jpg", size=size)]
                    else:
                        from .media.stock import find_visual
                        from .media.stock import source_of
                        photo = find_visual(r["title"] or r["pillar"] or "mercedes workshop", "image")
                        photo_src = source_of(photo) if photo else None
                        paths = [image_gen.photo_post(photo, title, out / f"imagem_{r['id']}.jpg", size=size,
                                                      tag=(r["pillar"] or "").replace("_", " "))]
                    meta = {"stock": [photo_src]} if photo_src else None
                    ids = [add_media(conn, "image", p, None, meta) for p in paths]
                    update_post(conn, r["id"], media_ids=ids, status="draft" if r["status"] == "idea" else r["status"])
                    print(f"{label} → 🖼  {len(paths)} imagem(ns)")
            except Exception as exc:  # noqa: BLE001
                print(f"{label} → ⚠️ {exc}")



def cmd_voice_setup(a):
    from .config import ROOT, brand
    from .media.voice import prepare_sample
    cfg = brand().get("narrators", {}).get(a.narrator)
    if not cfg or cfg.get("engine") not in ("chatterbox", "conversion"):
        raise SystemExit(f"O narrador '{a.narrator}' não é um clone (ver narrators em config/brand.yaml)")
    out = ROOT / cfg["sample"]
    info = prepare_sample(a.file, out, a.seconds)
    print(f"Referência pronta: {info['sample']} ({info['speech_seconds']} s de fala limpa)")
    if info.get("representativeness"):
        print(f"Escolhido o trecho mais representativo de {info['total_speech_seconds']} s de fala "
              f"(semelhança {info['representativeness']})")
    if info["speech_seconds"] < 8:
        print("⚠️  Pouca fala aproveitável; grava 1–2 minutos num sítio silencioso.")
    print('Testa com: carretos voice-test "Olá, sou o David Carreto."')


def cmd_voice_collect(a):
    from .config import ROOT
    from .media.voice import collect_voice
    rep = collect_voice(a.folder, a.reference, a.out or ROOT / "assets" / "voz" / "dataset", a.threshold)
    total = 0.0
    for name, r in rep.items():
        total += r.get("fala_tua_s", 0) or 0
        print(f"{name[:45]:45} {r}")
    print(f"\nTotal de fala verificada como tua: {total / 60:.1f} min")


def cmd_voice_test(a):
    from .media.voice import speak
    out = Path(a.out or DATA_DIR / f"teste_voz_{a.narrator}.wav")
    secs = speak(a.text, out, a.speed, a.narrator)
    print(f"{out} ({secs:.1f} s)")



def cmd_montage(a):
    """Vários vídeos teus → um vídeo: melhores trechos, imagens a meio, legendas, música, capa."""
    from .media import image_gen
    from .media.montage import montage
    acc = account(a.account)
    w, h = _render_size(acc)
    out_dir = _out_dir(acc.id, "montagens")
    res = montage(a.files, out_dir, acc=acc, width=w, height=h, target_seconds=a.seconds, goal=a.goal or "",
                  use_ai=not a.no_ai, broll=not a.no_broll, fill=a.fill, music=None if a.no_music else "auto",
                  max_seconds=strategy()["render"].get(acc.platform, {}).get("max_seconds"),
                  library=_library_names())
    stem = Path(res["video"]).stem
    cover = image_gen.cover(res["cover_frame"], res.get("cover_text") or res.get("hook_text") or acc.name,
                            out_dir / f"{stem}_capa.jpg", size=(w, h))
    with connect() as conn:
        vid_id = add_media(conn, "video", res["video"], None, {"account": acc.id, "montage": res.get("pieces"),
                                                         "stock": res.get("stock_sources", [])})
        cov_id = add_media(conn, "cover", cover, vid_id)
        pid = add_post(conn, account_id=acc.id, format="reel" if acc.platform == "instagram" else "video",
                       title=res.get("title") or stem, hook=res.get("hook_text") or "",
                       caption=res.get("caption") or "", hashtags=res.get("hashtags") or [], media_ids=[vid_id],
                       cover_id=cov_id, scheduled_at=_when(conn, acc.id, a.schedule), status="draft")
    for s in res["steps"]:
        print(" •", s)
    for w in res.get("warnings", []):
        print("AVISO: " + w)
    print(f"Vídeo: {res['video']} ({res['duration']} s)\nCapa:  {cover}\nPublicação #{pid}")


def cmd_montage_mixed(a):
    """3–8 vídeos e fotos (pela ordem dada) → um Reel/Short/TikTok 9:16: som original, fotos com zoom lento,
    fundidos, legendas onde há voz, música opcional. Fica em rascunho, sem data (a não ser que se peça)."""
    from .media import image_gen
    from .media.montage_mixed import montage_mixed, resolve_upload
    acc = account(a.account)
    files = []
    for f in a.files:
        p = Path(f) if Path(f).exists() else resolve_upload(f)
        if not p:
            raise SystemExit(f"Ficheiro não encontrado: {f}")
        files.append(p)
    w, h = _render_size(acc)
    out_dir = _out_dir(acc.id, "montagens")
    max_s = strategy()["render"].get(acc.platform, {}).get("max_seconds")
    limits = [x for x in (max_s, a.seconds) if x]
    res = montage_mixed(files, out_dir, width=w, height=h, music=None if a.no_music else "auto",
                        subtitles=not a.no_subs, max_seconds=min(limits) if limits else None,
                        clip_max=a.clip_max, photo_seconds=a.photo_seconds)
    meta = {}
    if not a.no_ai:
        try:
            from .content.ai import montage_caption
            meta = montage_caption(acc, [{k: i[k] for k in ("ficheiro", "tipo", "segundos")} for i in res["items"]]
                                   + [{"falado": t} for t in res["transcripts"] if t["texto"]], a.goal or "")
        except Exception as exc:  # noqa: BLE001  (a legenda escreve-se à mão se a IA falhar)
            print(f"AVISO: legenda não escrita pela IA ({str(exc).splitlines()[0][:120] if str(exc) else exc.__class__.__name__}) — escreve-a no rascunho")
    stem = Path(res["video"]).stem
    cover = image_gen.cover(res["cover_frame"], meta.get("cover_text") or acc.name, out_dir / f"{stem}_capa.jpg",
                            size=(w, h))
    with connect() as conn:
        vid_id = add_media(conn, "video", res["video"], None, {"account": acc.id, "montagem_mista": res["items"]})
        cov_id = add_media(conn, "cover", cover, vid_id)
        pid = add_post(conn, account_id=acc.id, format="reel" if acc.platform == "instagram" else "video",
                       title=meta.get("title") or stem, hook=meta.get("hook_text") or "",
                       caption=meta.get("caption") or "", hashtags=meta.get("hashtags") or [], media_ids=[vid_id],
                       cover_id=cov_id, scheduled_at=_when(conn, acc.id, a.schedule), status="draft")
    for s in res["steps"]:
        print(" •", s)
    for w_ in res.get("warnings", []):
        print("AVISO: " + w_)
    print(f"Custo externo: 0 USD (tudo feito no servidor){'; legenda pela IA (Claude)' if meta else ''}")
    print(f"Vídeo: {res['video']} ({res['duration']} s)\nCapa:  {cover}\nPublicação #{pid}")



def _resolve_files(names: list[str]) -> list[Path]:
    from .media.montage_mixed import resolve_upload
    out = []
    for f in names:
        p = Path(f) if Path(f).exists() else resolve_upload(f)
        if not p:
            raise SystemExit(f"Ficheiro não encontrado: {f}")
        out.append(p)
    return out


def cmd_plano_cortes(a):
    """Analisa os vídeos e fotos e faz o PLANO de cortes na batida da música (ainda não cria o vídeo)."""
    from .media import music_library as ml, smart_cuts as sc
    acc = account(a.account)
    files = _resolve_files(a.files)
    track = None
    if not a.no_music:
        track = ml.ensure_analysed(ml.get_track(a.music)) if a.music and ml.get_track(a.music) else \
            sc.default_track(a.seconds, seed="|".join(map(str, files)))
    plan = sc.plan_cuts(files, a.seconds, track, a.som)
    plan.update(conta=acc.id, contas=[x for x in (a.accounts or acc.id).split(",") if x],
                quando=_json_or_empty(a.when), goal=a.goal or "")
    pid = sc.save_plan(plan)
    print(sc.plan_table(plan))
    for w in plan["warnings"]:
        print("AVISO: " + w.lstrip("⚠ "))
    print(f"Plano de cortes #{pid} — vê e confirma em /montagem/plano/{pid} (o vídeo só é criado depois)")


def cmd_musica_impacto(a):
    from .media import music_library as ml
    for t in ml.ensure_impact():
        print(f"{t['title']}: {t['bpm']:.0f} BPM, drop aos {t['drop']:.1f} s, energia aos {t['energy_start']:.1f} s")


def _json_or_empty(txt):
    import json as _j
    try:
        return _j.loads(txt) if txt else {}
    except ValueError:
        return {}


def cmd_montagem_cortes(a):
    """Cria o vídeo a partir de um plano de cortes (ou planeia e cria logo, com ficheiros)."""
    from .media import image_gen, smart_cuts as sc
    acc = account(a.account)
    if a.plan:
        plan = sc.load_plan(a.plan)
        if not plan:
            raise SystemExit(f"Plano de cortes #{a.plan} não encontrado")
    else:
        files = _resolve_files(a.files)
        track = None if a.no_music else sc.default_track(a.seconds, seed="|".join(map(str, files)))
        plan = sc.plan_cuts(files, a.seconds, track, a.som)
        plan["goal"] = a.goal or ""
        print(sc.plan_table(plan))
    w, h = _render_size(acc)
    out_dir = _out_dir(acc.id, "montagens")
    res = sc.render_plan(plan, out_dir, width=w, height=h, music=not a.no_music)
    check = sc.verify_cuts(res["video"], plan)
    meta = {}
    if not a.no_ai:
        try:
            from .content.ai import montage_caption
            meta = montage_caption(acc, [{k: c[k] for k in ("ficheiro", "tipo", "dur")} for c in plan["cuts"]]
                                   + [{"falado": c["frase"]} for c in plan["cuts"] if c.get("frase")],
                                   plan.get("goal", ""))
        except Exception as exc:  # noqa: BLE001
            print(f"AVISO: legenda não escrita pela IA ({str(exc).splitlines()[0][:120] if str(exc) else exc.__class__.__name__}) — escreve-a no rascunho")
    stem = Path(res["video"]).stem
    cover = image_gen.cover(res["cover_frame"], meta.get("cover_text") or acc.name, out_dir / f"{stem}_capa.jpg",
                            size=(w, h))
    cortes = [{k: c.get(k) for k in ("n", "ficheiro", "tipo", "de", "ate", "dur", "batida", "batidas", "voz",
                                     "frase", "motivo", "gancho")} for c in plan["cuts"]]
    tr = plan.get("track") or {}
    extra = {"cortes": cortes, "cortes_total": plan["total"], "cortes_bpm": plan.get("bpm"),
             "cortes_musica": tr.get("title", "") if not a.no_music else "", "cortes_licenca": tr.get("license", ""),
             "cortes_fonte": tr.get("source", ""), "cortes_som": plan.get("som", "musica"),
             "cortes_verificacao": check, "plano_cortes": plan.get("id")}
    with connect() as conn:
        vid_id = add_media(conn, "video", res["video"], None, {"account": acc.id, "cortes": cortes})
        cov_id = add_media(conn, "cover", cover, vid_id)
        pid = add_post(conn, account_id=acc.id, format="reel" if acc.platform == "instagram" else "video",
                       title=meta.get("title") or stem, hook=meta.get("hook_text") or "",
                       caption=meta.get("caption") or "", hashtags=meta.get("hashtags") or [], media_ids=[vid_id],
                       cover_id=cov_id, scheduled_at=_when(conn, acc.id, a.schedule), status="draft",
                       script=json.dumps(extra, ensure_ascii=False))
    for w_ in plan.get("warnings", []):
        print("AVISO: " + w_.lstrip("⚠ "))
    print(f"{len(cortes)} cortes, {res['duration']} s, música: {extra['cortes_musica'] or 'sem'} "
          f"({plan.get('bpm', 0):.0f} BPM), som: {sc.SOUND_MODES[plan.get('som', 'musica')]}, {res['subtitles']} legendas")
    print(f"Verificação: {check['detetados']} mudanças de imagem medidas, erro máx. à batida {check['erro_max_ms']} ms")
    print("Custo externo: 0 USD (tudo feito no servidor)")
    print(f"Vídeo: {res['video']}\nCapa:  {cover}\nPublicação #{pid}")


def cmd_avatar_video(a):
    """Vídeo com o teu avatar a falar (HeyGen, pago) + acabamento do sistema (legendas, música, capa)."""
    from .media import avatar, image_gen
    from .media.video_editor import auto_edit
    acc = account(a.account)
    if not avatar.configured():
        raise SystemExit("O avatar usa o HeyGen (pago) e ainda não está configurado. "
                         "Preenche HEYGEN_API_KEY, HEYGEN_AVATAR_ID e HEYGEN_VOICE_ID no .env depois de aprovares o plano.")
    script = a.text
    if not script:
        from .content.ai import storyboard
        sb = storyboard(acc, a.topic, a.seconds)
        script = " ".join(s["voiceover"] for s in sb["scenes"])
    w, h = _render_size(acc)
    out_dir = _out_dir(acc.id, "avatar")
    raw = avatar.generate(script, out_dir / f"avatar_{datetime.now():%Y%m%d_%H%M%S}.mp4", w, h)
    res = auto_edit(raw, out_dir, width=w, height=h, target_seconds=None, use_ai=False, fill="crop")
    cover = image_gen.cover(res["cover_frame"], a.cover_text or (a.topic or script)[:40], out_dir / f"{raw.stem}_capa.jpg",
                            size=(w, h))
    print(f"Vídeo: {res['video']}\nCapa:  {cover}\n⚠️  Vídeo feito com IA: marca 'conteúdo gerado por IA' ao publicar.")



def cmd_web(a):
    """Arranca o dashboard (e a fila de tarefas)."""
    import uvicorn
    # Vários processos (WEB_WORKERS, 2 por omissão): um pedido preso não para o dashboard todo. Só um deles (o
    # «líder», ver web/app.py) corre a fila de tarefas e o trabalho de arranque.
    # limit_concurrency: acima disto responde logo «ocupado» (503) em vez de acumular pedidos (02/12/2026).
    # timeout_graceful_shutdown: ao reiniciar, não fica à espera de pedidos presos para sempre.
    import os
    try:
        workers = max(1, min(4, int(os.environ.get("WEB_WORKERS", "2"))))
    except ValueError:
        workers = 2
    uvicorn.run("carretos_social.web.app:app", host=a.host, port=a.port, log_level="warning", workers=workers,
                limit_concurrency=150, timeout_keep_alive=5, timeout_graceful_shutdown=10)



CONFIG_KEYS = [
    ("DASHBOARD_PASSWORD", "Palavra-passe para entrar no dashboard (escolhe uma forte)", True),
    ("SOCIAL_ANTHROPIC_API_KEY", "Chave da IA (Claude Console)", True),
    ("ELEVENLABS_API_KEY", "Chave da ElevenLabs", True),
    ("ELEVENLABS_VOICE_ID", "Voice ID da voz 'David Carreto' na ElevenLabs (não é secreto)", False),
    ("PIXABAY_API_KEY", "Chave da Pixabay (imagens e vídeos de stock)", True),
    ("PEXELS_API_KEY", "Chave do Pexels (opcional; tem prioridade sobre a Pixabay)", True),
]


def cmd_configurar(a):
    """Pergunta as chaves uma a uma (sem as mostrar) e grava-as no .env. Enter = manter o valor atual."""
    import getpass
    env = config.ROOT / ".env"
    if not env.exists() and (config.ROOT / ".env.example").exists():
        env.write_text((config.ROOT / ".env.example").read_text(encoding="utf-8"), encoding="utf-8")
    lines = env.read_text(encoding="utf-8").splitlines() if env.exists() else []
    current = {l.split("=", 1)[0].strip(): l.split("=", 1)[1] for l in lines if "=" in l and not l.startswith("#")}
    for key, label, secret in CONFIG_KEYS:
        has = "já definida" if current.get(key) else "vazia"
        prompt = f"{label} [{has}]: "
        value = (getpass.getpass(prompt) if secret else input(prompt)).strip()
        if not value:
            continue
        found = False
        for i, l in enumerate(lines):
            if l.split("=", 1)[0].strip() == key and not l.startswith("#"):
                lines[i] = f"{key}={value}"
                found = True
        if not found:
            lines.append(f"{key}={value}")
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")
    env.chmod(0o600)
    print("Guardado. Reinicia os serviços: sudo systemctl restart carretos-web carretos-agendador")


def cmd_importar_drive(a):
    """Descarrega ficheiros públicos do Google Drive a partir de um CSV (nome,...,download)."""
    import csv
    import io
    import requests as rq
    dest = {"fotos": config.ROOT / "assets" / "library" / "david", "musicas": config.ROOT / "assets" / "music",
            "voz": config.ROOT / "assets" / "voz" / "elevenlabs"}[a.destino]
    dest.mkdir(parents=True, exist_ok=True)
    text = Path(a.csv).read_text(encoding="utf-8-sig") if Path(a.csv).exists() else rq.get(a.csv, timeout=60).text
    ok = 0
    for row in csv.DictReader(io.StringIO(text)):
        name, url = (row.get("nome") or "").strip(), (row.get("download") or "").strip()
        if not name or not url:
            continue
        target = dest / Path(name).name
        if target.exists() and target.stat().st_size > 0:
            continue
        r = rq.get(url, timeout=600)
        if r.ok and not r.content[:200].lstrip().lower().startswith(b"<!doctype html"):
            target.write_bytes(r.content)
            ok += 1
            print(f"✔ {name}")
        else:
            print(f"✘ {name} (não está partilhado com 'Qualquer pessoa com o link'?)")
    print(f"{ok} ficheiro(s) novos em {dest}")


# ------------------------------------------------------------------ rosto do David (fal.ai)
AI_LABEL = "Conteúdo gerado com IA"


def _with_ai_label(text: str) -> str:
    """Junta «Conteúdo gerado com IA» à legenda (imagens/vídeos com o rosto). Antes chamava-se também _ai_caption
    e apagava a função da legenda pela IA (14/12/2026: «Pedir legenda à IA» falhava sempre)."""
    text = (text or "").rstrip()
    return text if AI_LABEL.lower() in text.lower() else f"{text}\n\n{AI_LABEL}".strip()


def cmd_rosto_treinar(a):
    from .media import rosto
    st = rosto.train()
    print(f"✔ Rosto treinado com {st.get('photos')} fotos. Custo: {st.get('train_cost', 0):.2f} USD")


def cmd_rosto_testar(a):
    from .media import rosto
    t = rosto.test_face()
    print(f"✔ {len(t['files'])} imagens de teste ({', '.join(t['labels'])}). Custo: {t['cost']:.4f} USD")


def default_face_mode(account_id: str, mode: str = "") -> str:
    """Vídeos com o rosto: nas contas pessoais o modo por omissão é «Eu a falar» (lip-sync do guião todo);
    «Narração» continua como opção (decisão do David, 03/12/2026)."""
    from .media.rosto import PERSONAL
    if mode in ("falar", "falar_foto", "lipsync", "narracao"):
        return mode
    return "falar" if account_id in PERSONAL else "narracao"


def _toned_slide(photo, text: str, out: Path, size, tone: str, text_style: dict | None) -> Path:
    """Slide/imagem com o tom pedido (escuro = tratamento «Escuro premium»; claro = a foto tal como saiu, em 4:5)
    e, com estilo, o texto do slide por cima."""
    from PIL import Image
    from . import style as st
    from .media import image_text
    t = st.tone_of(tone)
    if t == "escuro":
        base = st.photo(photo, out, size)
    else:
        img = st.fit_45(Image.open(photo).convert("RGB"), size)
        out.parent.mkdir(parents=True, exist_ok=True)
        img.save(out, quality=95, subsampling=0)
        base = out
    if text_style and text.strip():
        return image_text.render(base, text, text_style, out)
    return base


def _scenes_of(conn, row) -> list[str]:
    """As cenas (pedidos ao fal.ai) com que as imagens de uma publicação foram geradas: guardadas na publicação
    ou, nas antigas, as notas do registo de custos do fal.ai feitas nesse momento (primeiros 120 caracteres)."""
    from datetime import timedelta
    sc = json.loads(row["script"] or "{}") or {}
    if sc.get("cenas"):
        return list(sc["cenas"])
    made = datetime.fromisoformat(row["created_at"]).astimezone()
    n = len(json.loads(row["media_ids"] or "[]"))
    rows = conn.execute("SELECT at, note FROM fal_costs WHERE ref=? AND kind IN ('carrossel','imagem') ORDER BY id",
                        (row["account_id"],)).fetchall()
    hits = []
    for r in rows:
        try:
            at = datetime.fromisoformat(r["at"])
        except ValueError:
            continue
        if at.tzinfo is None:
            at = at.astimezone()
        if made - timedelta(minutes=20) <= at <= made + timedelta(minutes=1) and r["note"]:
            hits.append(r["note"])
    return hits[-n:] if len(hits) >= n else []


def cmd_rosto_refazer(a):
    """Gera de novo as imagens de uma publicação com o rosto (mesmas cenas, regras atuais: sem estrela nem
    logótipos), com o tom pedido e, com estilo, o texto de cada slide por cima. Rascunho NOVO; original igual."""
    from .media import rosto
    from .media import text_styles as ts
    from .progress import stage
    stage("rosto")
    with connect() as conn:
        row = get_post(conn, a.post)
        acc = account(row["account_id"])
        sc = json.loads(row["script"] or "{}") or {}
        scenes = _scenes_of(conn, row)
        if not scenes:
            raise SystemExit(f"Não encontrei as cenas com que a #{a.post} foi gerada: não a consigo refazer igual.")
        text_style = None
        if a.text_style:
            try:
                text_style = ts.resolve(conn, a.text_style)
            except ts.StyleError as exc:
                raise SystemExit(str(exc)) from exc
    texts = json.loads(a.texts) if a.texts else (sc.get("slides") or [])
    texts = [str(t or "") for t in texts] + [""] * max(0, len(scenes) - len(texts))
    if not text_style and (sc.get("texto_nas_imagens") or {}).get("estilo"):
        text_style = sc["texto_nas_imagens"]["estilo"]        # só alguns slides: o mesmo estilo dos outros
    only = sorted({int(x) for x in str(a.only or "").replace(" ", "").split(",") if x})
    if any(i < 1 or i > len(scenes) for i in only):
        raise SystemExit(f"A #{a.post} tem {len(scenes)} imagens: não há o slide {only}.")
    redo = [i - 1 for i in only] or list(range(len(scenes)))
    new_scenes = list(scenes)
    if a.scene:
        for i in redo:
            new_scenes[i] = a.scene
    size = _render_size(acc, "image")
    out = _out_dir(acc.id, "rosto")
    kind = "carrossel" if len(scenes) > 1 else "imagem"
    est = rosto.image_estimate(len(redo), *size)
    what = f"slide(s) {', '.join(str(i + 1) for i in redo)}" if only else f"as mesmas cenas da #{a.post}"
    print(f"Custo estimado: {est:.3f} USD ({len(redo)} imagem(ns) com o rosto, {what})")
    raw, _, cost = rosto.generate([new_scenes[i] for i in redo], out / "fotos", width=size[0], height=size[1],
                                  kind=kind, ref=acc.id, framing=sc.get("framing") or rosto.DEFAULT_FRAMING,
                                  tone=a.tone or "")
    stamp = f"{datetime.now():%Y%m%d%H%M%S}"
    with connect() as conn:
        old_paths = media_paths(conn, json.loads(row["media_ids"] or "[]"))
    paths = list(old_paths) if only else [None] * len(scenes)
    for i, p in zip(redo, raw):
        t = texts[i]
        paths[i] = _toned_slide(p, t, out / f"refeito_{stamp}_{i + 1}.jpg", size, a.tone or "",
                                text_style if t.strip() else None)
    scenes = new_scenes
    with connect() as conn:
        ids = [add_media(conn, "image", str(p), None, {"account": acc.id, "ai_generated": True}) for p in paths]
        extra = {**sc, "cenas": scenes, "slides": texts, "refeito_de": a.post, "ai_generated": True,
                 "fal": {"estimate": est, "cost": cost}}
        if text_style:
            extra["texto_nas_imagens"] = {"textos": texts, "estilo": text_style}
        if a.tone:
            extra["tom"] = a.tone
        tags = json.loads(row["hashtags"] or "[]")
        pid = add_post(conn, account_id=acc.id, format=row["format"] or kind, pillar=row["pillar"],
                       title=f"{row['title'] or 'Imagens'} · refeito"[:80], hook=row["hook"] or "",
                       caption=row["caption"] or "", hashtags=tags, media_ids=ids, cover_id=ids[0],
                       script=json.dumps(extra, ensure_ascii=False), scheduled_at=None, status="draft")
    print(f"Criada publicação #{pid} ({len(redo)} imagem(ns) refeitas da #{a.post}). Custo real: {cost:.4f} USD")


def create_face_post(conn, acc, kind: str, topic: str, *, seconds: int = 10, slides: int = 6, phrase: str = "",
                     schedule: str | None = None, explicit: bool = False, mode: str = "",
                     framing: str = "", movimento: str = "misto", tone: str = "",
                     text_style: dict | None = None, slide_text: str = "") -> dict:
    """Cria um rascunho em «Para aprovar» com o rosto do David: imagem, carrossel ou vídeo (narração/lip-sync).
    tone: «escuro» | «claro» (vazio = o da conta). text_style: imagens/carrossel COM o texto de cada slide por cima,
    no estilo escolhido pelo David (também nas contas «Escuro premium», quando ele pede)."""
    from .media import fal_video, image_gen, rosto
    from .progress import stage
    stage("guiao")
    acc = rosto.face_account(acc)          # equipa sem voz: a voz do David por defeito
    if not rosto.allowed_account(acc.id, explicit):
        raise SystemExit(f"A conta {acc.name} não é uma conta pessoal do David: só gero com o rosto dele se o David "
                         f"pedir explicitamente (--explicit).")
    rosto.check_request(topic + " " + phrase)
    out = _out_dir(acc.id, "rosto")
    # enquadramento: corpo inteiro por omissão; no lip-sync, plano americano (a boca tem de se ver bem)
    mode = default_face_mode(acc.id, mode)
    framing = framing or ("americano" if (kind == "video" and mode in ("lipsync", "falar", "falar_foto"))
                          else rosto.DEFAULT_FRAMING)
    extra: dict = {"ai_generated": True, "fal": {}, "framing": framing}
    if kind == "video":
        extra["locucao"] = _voice_used(acc.narrator)            # a voz que fica no vídeo (ElevenLabs da conta)
    if kind in ("imagem", "carrossel"):
        from .content.ai import face_post_plan
        plan = face_post_plan(acc, topic, kind, slides, framing)
        n = len(plan["slides"])
        from . import style as _st
        if kind == "carrossel" and not text_style and _st.is_dark(acc.id) and _st.slide_text_choice(
                slide_text, topic, *[sl.get("texto") or "" for sl in plan["slides"]]):
            # 16/12/2026: carrossel informativo nas contas pessoais → letra branca curta em cada slide
            text_style = _st.white_text_style()
            print("Texto nos slides: sim (carrossel informativo; letra branca)")
        size = _render_size(acc, "image")
        est = rosto.image_estimate(n, *size)
        print(f"Custo estimado: {est:.3f} USD ({n} imagem(ns) com o rosto)")
        raw, _, cost = rosto.generate([sl["cena"] for sl in plan["slides"]], out / "fotos", width=size[0],
                                      height=size[1], kind=kind, ref=acc.id, framing=framing, tone=tone)
        stamp = f"{datetime.now():%Y%m%d%H%M%S}"
        if text_style or tone:
            paths = [_toned_slide(p, sl["texto"], out / f"{kind}_{stamp}_{i + 1}.jpg", size, tone, text_style)
                     for i, (p, sl) in enumerate(zip(raw, plan["slides"]))]
            extra.update(tom=tone or None, estilo_texto=text_style)
        else:
            paths = [image_gen.photo_post(p, sl["texto"], out / f"{kind}_{stamp}_{i + 1}.jpg",
                                          size=size) for i, (p, sl) in enumerate(zip(raw, plan["slides"]))]
        ids = [add_media(conn, "image", str(p), None, {"account": acc.id, "ai_generated": True}) for p in paths]
        extra.update(slides=[sl["texto"] for sl in plan["slides"]], cover_text=plan.get("cover_text"),
                     cenas=[sl["cena"] for sl in plan["slides"]],          # para refazer as mesmas imagens
                     fal={"estimate": est, "cost": cost})
        post_id = add_post(conn, account_id=acc.id, format="carousel" if kind == "carrossel" else "image",
                           title=plan.get("title") or topic[:80], hook=plan["slides"][0]["texto"],
                           caption=_with_ai_label(_safe(acc.id, plan.get("caption") or "")),
                           hashtags=plan.get("hashtags") or [], media_ids=ids, cover_id=ids[0],
                           script=json.dumps(extra, ensure_ascii=False), scheduled_at=_when(conn, acc.id, schedule),
                           pillar="", status="draft")
        print(f"Publicação #{post_id} criada (rascunho). Custo real: {cost:.4f} USD")
        return {"post_id": post_id, "cost": cost, "estimate": est}
    if kind == "video":
        if mode == "falar":
            from .media import base_videos
            if not base_videos.approved():
                raise SystemExit(fal_video.no_base_message(seconds))
            est = fal_video.estimate_base(seconds)
            print(f"Custo estimado: {est['usd_total']:.2f} USD («Eu a falar» sobre os vídeos base, "
                  f"{est['planos']} plano(s), ~{est['segundos']} s)")
            res = fal_video.base_talking_video(acc, topic, seconds, out, phrase=phrase)
            title, caption, tags = res.get("title") or topic[:80], res.get("caption") or "", res.get("hashtags") or []
            extra["planos"] = [{"fala": p["fala"]} for p in res.get("planos", [])]
            mode = "falar_base"
        elif mode == "falar_foto":
            est = fal_video.estimate_talking(seconds, movimento)
            print(f"Custo estimado: {est['usd_total']:.2f} USD («Eu a falar», {est['planos']} plano(s): "
                  f"{', '.join(est['movimentos'])}, ~{est['segundos']} s)")
            res = fal_video.talking_video(acc, topic, seconds, out, movimento=movimento, phrase=phrase,
                                          framing=framing)
            title, caption, tags = res.get("title") or topic[:80], res.get("caption") or "", res.get("hashtags") or []
            extra["planos"] = [{"fala": p["fala"], "movimento": p["movimento"]} for p in res.get("planos", [])]
        elif mode == "lipsync":
            if not phrase:
                raise SystemExit("Indica a frase (--phrase) que o David diz para a câmara.")
            est = fal_video.estimate_lipsync(fal_video.estimate_words(phrase))
            print(f"Custo estimado: {est['usd_total']:.2f} USD (lip-sync, ~{est['segundos']} s)")
            res = fal_video.lipsync_video(acc, phrase, out, framing=framing)
            title, caption, tags = topic[:80] or phrase[:80], phrase, []
        else:
            est = fal_video.estimate_narration(seconds)
            print(f"Custo estimado: {est['usd_total']:.2f} USD ({est['clipes']} clipe(s) de {est['segundos_por_clipe']} s)")
            res = fal_video.narration_video(acc, topic, seconds, out, framing=framing)
            title, caption, tags = res.get("title") or topic[:80], res.get("caption") or "", res.get("hashtags") or []
        cover = image_gen.cover(res.get("cover_frame"), res.get("cover_text") or title, out / f"{Path(res['video']).stem}_capa.jpg",
                                size=(1080, 1920))
        vid = add_media(conn, "video", res["video"], None, {"account": acc.id, "ai_generated": True,
                                                           "fal_cost": res["fal_cost"]})
        cov = add_media(conn, "cover", str(cover), vid)
        extra.update(framing=res.get("framing", framing))
        extra.update(fal={"estimate": est["usd_total"], "cost": res["fal_cost"], "mode": mode,
                          "steps": res.get("fal_steps", [])}, cover_text=res.get("cover_text"))
        post_id = add_post(conn, account_id=acc.id, format="reel" if acc.platform == "instagram" else "video",
                           title=title, hook=title, caption=_with_ai_label(_safe(acc.id, caption)), hashtags=tags,
                           media_ids=[vid], cover_id=cov, script=json.dumps(extra, ensure_ascii=False),
                           scheduled_at=_when(conn, acc.id, schedule), pillar="", status="draft")
        print(f"Publicação #{post_id} criada (rascunho). Custo real: {res['fal_cost']:.4f} USD")
        return {"post_id": post_id, "cost": res["fal_cost"], "estimate": est["usd_total"]}
    raise SystemExit("Tipo desconhecido: imagem, carrossel ou video")


def cmd_carrossel_tema(a):
    """Carrossel de texto (5–7 slides) com a identidade visual da conta, sem fal.ai (custo só da IA de texto)."""
    from .content.ai import face_post_plan
    from .media import image_gen
    from .progress import stage
    stage("guiao")
    acc = account(a.account)
    plan = face_post_plan(acc, a.topic, "carrossel", a.slides)
    texts = [sl["texto"] for sl in plan["slides"]]
    size = _render_size(acc, "image")
    out = _out_dir(acc.id, "criados") / f"carrossel_{datetime.now():%Y%m%d%H%M%S}"
    # o último texto é a conclusão/chamada à ação: vai no slide final (o carrossel acrescenta-o no fim)
    paths = image_gen.carousel(texts[:-1], out, size=size, handle=acc.handle, cta=texts[-1])
    caption = (plan.get("caption") or "").replace("Conteúdo gerado com IA", "").strip()
    with connect() as conn:
        ids = [add_media(conn, "image", str(p)) for p in paths]
        pid = add_post(conn, account_id=acc.id, format="carousel", title=plan.get("title") or a.topic[:80],
                       hook=texts[0], caption=_safe(acc.id, caption), hashtags=plan.get("hashtags") or [],
                       media_ids=ids, cover_id=ids[0], script=json.dumps({"slides": texts}, ensure_ascii=False),
                       scheduled_at=_when(conn, acc.id, a.schedule), status="draft")
    print(f"Criada publicação #{pid} (carrossel de {len(paths)} slides, Para aprovar)")


COMPARE_PHRASE = ("Arriscar faz parte de crescer. Quem nunca arrisca fica sempre no mesmo sítio. "
                  "E tu, estás à espera de quê para dar o primeiro passo?")


def cmd_rosto_comparar(a):
    """Mesmo áudio (voz a 1,0) e mesma imagem em 3 modelos de lip-sync: 3 rascunhos lado a lado, sem data."""
    from .media import fal_video, image_gen, rosto
    acc = account(a.account)
    if not rosto.allowed_account(acc.id, False):
        raise SystemExit("A comparação de lip-sync é feita numa conta pessoal do David.")
    phrase = (a.phrase or COMPARE_PHRASE).strip()
    keys = [k for k in (a.models or fal_video.COMPARE_DEFAULT) if k in fal_video.LIPSYNC_MODELS][:4]
    est = fal_video.estimate_compare(phrase, keys)
    print(f"Custo estimado: {est['usd_total']:.2f} USD ({len(keys)} modelos, ~{est['segundos']} s cada)")
    out = _out_dir(acc.id, "rosto")
    res = fal_video.compare_lipsync(acc, phrase, out, keys=keys)
    share = res["image_cost"] / max(1, len([r for r in res["results"] if r.get("video")]))
    made = []
    with connect() as conn:
        for r in res["results"]:
            if not r.get("video"):
                print(f"{r['label']}: falhou ({r['error']})")
                continue
            cover = image_gen.cover(res["image"], r["label"], out / f"{Path(r['video']).stem}_capa.jpg",
                                    size=(1080, 1920))
            vid = add_media(conn, "video", r["video"], None, {"account": acc.id, "ai_generated": True,
                                                              "fal_cost": r["cost"]})
            cov = add_media(conn, "cover", str(cover), vid)
            extra = {"ai_generated": True, "framing": "americano", "locucao": _voice_used(acc.narrator),
                     "fal": {"estimate": round(r["estimate"] + share, 4), "cost": round(r["cost"] + share, 4),
                             "mode": "comparar", "steps": [f"{r['label']} ({r['model']}), {res['seconds']} s"]},
                     "lipsync": {"key": r["key"], "label": r["label"], "model": r["model"]}}
            caption = (f"Teste de lip-sync: {r['label']}. Mesma imagem e mesmo áudio (voz a 1,0) nos 3 modelos. "
                       f"Escolhe o melhor em «🧑 O meu rosto» → Comparação de lip-sync.\n\n{phrase}")
            pid = add_post(conn, account_id=acc.id, format="reel" if acc.platform == "instagram" else "video",
                           title=f"[TESTE] Lip-sync · {r['label']}"[:80], hook=r["label"],
                           caption=_with_ai_label(caption), hashtags=[], media_ids=[vid], cover_id=cov,
                           script=json.dumps(extra, ensure_ascii=False), scheduled_at=None, pillar="",
                           status="draft")
            made.append({"post_id": pid, "key": r["key"], "label": r["label"], "cost": round(r["cost"] + share, 4),
                         "estimate": round(r["estimate"] + share, 4)})
            print(f"Publicação #{pid} ({r['label']}): custo real {r['cost'] + share:.4f} USD")
    st = rosto.state()
    st["comparacao"] = {"quando": datetime.now().isoformat(timespec="minutes"), "frase": phrase, "posts": made,
                        "falhas": [r for r in res["results"] if not r.get("video")],
                        "audio_10": res["audio_10"], "audio_11": res["audio_11"], "fala_10": res["speech_10"],
                        "fala_11": res["speech_11"]}
    rosto._save(st)
    return made


def cmd_rosto_base_analisar(a):
    """Analisa vídeos base (cortes de 5–15 s para o David aprovar)."""
    from .media import base_videos
    ids = a.video or [v["id"] for v in base_videos.index()["videos"] if v.get("status") == "por analisar"]
    for vid in ids:
        res = base_videos.analyze(vid)
        segs = res.get("segments", [])
        ok = sum(1 for x in segs if x["status"] == "pendente")
        print(f"Vídeo {vid}: {len(segs)} segmento(s), {ok} para aprovar, {len(segs) - ok} excluído(s).")


def cmd_rosto_criar(a):
    acc = account(a.account)
    with connect() as conn:
        text_style = None
        if getattr(a, "text_style", ""):
            from .media import text_styles as ts
            try:
                text_style = ts.resolve(conn, a.text_style)
            except ts.StyleError as exc:
                raise SystemExit(str(exc)) from exc
        res = create_face_post(conn, acc, a.kind, a.topic or "", seconds=a.seconds, slides=a.slides,
                               phrase=a.phrase or "", schedule=None if a.para_equipa else a.schedule,
                               explicit=a.explicit, mode=a.mode or "", framing=a.framing or "",
                               movimento=getattr(a, "movimento", "misto") or "misto",
                               tone=getattr(a, "tone", "") or "", text_style=text_style,
                               slide_text=getattr(a, "slide_text", "") or "")
    if a.para_equipa:
        _to_team_publish(res["post_id"], a.topic or a.phrase or "")


def _to_team_publish(post_id: int, brief: str) -> None:
    """Criado pelo agente do «Publicar» (equipa): o conteúdo vai para o bloco 1 do «Publicar» de quem pediu e o
    rascunho fica com o estado «equipa» (não aparece em «Para aprovar» nem é publicado por esta via)."""
    import os
    from . import equipa
    from .web import users
    user = users.load(int(os.environ.get("CARRETOS_USER_ID") or 0))
    if not user:
        raise SystemExit("Não sei quem pediu esta criação (falta o utilizador da tarefa).")
    with connect() as conn:
        row = conn.execute("SELECT media_ids FROM posts WHERE id=?", (post_id,)).fetchone()
        ids = json.loads(row["media_ids"] or "[]") if row else []
        files = [r["path"] for i in ids for r in conn.execute("SELECT path FROM media WHERE id=?", (i,))]
        if not files:
            raise SystemExit("A criação não deixou ficheiros para o Publicar.")
        lid = equipa.lote_from_files(conn, user, files, brief,
                                     config.DATA_DIR / "uploads" / "equipa" / f"agente_{post_id}" / "capas")
        conn.execute("UPDATE posts SET status='equipa' WHERE id=?", (post_id,))
    print(f"Pronto no Publicar: conteúdo #{lid} (publicação #{post_id} guardada como rascunho da equipa)")


# ------------------------------------------------------------------ parser
def cmd_publicar_lote(a):
    """«Publicar em todas (N)» do espaço da equipa: ajusta o formato de cada rede e cria as publicações já
    agendadas (sem aprovação: quem publica decide). Se falhar, quem publicou recebe o aviso."""
    import html
    from . import equipa
    from .db import connect
    from .web import users
    with connect() as conn:
        lote = equipa.get_lote(conn, a.lote)
        if not lote or lote["status"] != "a_preparar":
            raise SystemExit("Este conteúdo já não está à espera de ser publicado.")
    user = users.load(lote["user_id"])
    try:
        with connect() as conn:
            ids = equipa.publish_lote(conn, lote, user, config.DATA_DIR / "uploads" / "equipa" / f"lote{lote['id']}")
            equipa.save_lote(conn, lote, status="publicado")
    except Exception as exc:  # noqa: BLE001
        with connect() as conn:
            equipa.save_lote(conn, lote, status="aberto")     # volta ao ecrã Publicar, tal como estava
        msg = str(exc)[:600] or type(exc).__name__
        equipa.tell(user, f"⚠️ <b>Não foi possível agendar</b>\n{html.escape(msg)}\nAbra «Publicar» para corrigir.",
                    "Não foi possível agendar", f"Não foi possível agendar: {msg}\nAbra «Publicar» para corrigir.")
        raise SystemExit(f"Não foi possível agendar: {msg}")
    for pid in ids:
        print(f"Publicação #{pid} agendada")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="carretos", description="Gestão automática das redes sociais Carretos")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_):
        sp = sub.add_parser(name, help=help_)
        sp.set_defaults(fn=fn)
        return sp

    add("init", cmd_init, "prepara a base de dados e o .env")
    add("status", cmd_status, "estado das contas e credenciais")
    s = add("sync", cmd_sync, "recolhe métricas de todas as contas")
    s.add_argument("--accounts", nargs="*")
    s = add("import-csv", cmd_import_csv, "importa métricas de um CSV exportado")
    s.add_argument("account"); s.add_argument("file")
    s = add("report", cmd_report, "relatório de desempenho (+ recomendações IA com --ai)")
    s.add_argument("--days", type=int, default=30); s.add_argument("--ai", action="store_true")
    s = add("plan", cmd_plan, "cria a agenda de slots para o período")
    s.add_argument("--start"); s.add_argument("--days", type=int, default=7); s.add_argument("--accounts", nargs="*")
    s = add("generate", cmd_generate, "a IA cria guiões e legendas para os slots")
    s.add_argument("--ids", nargs="*", type=int); s.add_argument("--accounts", nargs="*")
    s.add_argument("--context", help="novidades da semana: carros, conquistas, problemas...")
    s = add("show", cmd_show, "mostra uma publicação"); s.add_argument("id", type=int)

    s = add("edit-video", cmd_edit_video, "edita automaticamente um vídeo teu")
    s.add_argument("file"); s.add_argument("--account", required=True)
    s.add_argument("--post", type=int, help="associa à publicação planeada")
    s.add_argument("--schedule", help="cria nova publicação nesta data (AAAA-MM-DDTHH:MM)")
    s.add_argument("--seconds", type=int, default=45, help="duração alvo")
    s.add_argument("--hook"); s.add_argument("--goal"); s.add_argument("--cover-text")
    s.add_argument("--fill", choices=["blur", "crop"], default="blur")
    s.add_argument("--speed", type=float, default=1.0)
    s.add_argument("--text-style", default="", help="estilo das legendas (id pronto, nome guardado ou JSON)")
    s.add_argument("--text-adjust", default="", help="ajustes ao estilo das legendas, em JSON")
    s.add_argument("--no-ai", action="store_true"); s.add_argument("--no-subs", action="store_true")
    s.add_argument("--no-music", action="store_true")

    s = add("repurpose", cmd_repurpose, "um vídeo → versões para todas as contas de vídeo")
    s.add_argument("file"); s.add_argument("--accounts", nargs="*"); s.add_argument("--seconds", type=int, default=45)
    s.add_argument("--goal"); s.add_argument("--no-ai", action="store_true"); s.add_argument("--no-subs", action="store_true")

    s = add("cover", cmd_cover, "cria uma capa (de um vídeo ou imagem)")
    s.add_argument("text"); s.add_argument("--video"); s.add_argument("--image"); s.add_argument("--subtitle")
    s.add_argument("--highlight", help="palavras a destacar, separadas por vírgula")
    s.add_argument("--size", default="1080x1920"); s.add_argument("--out"); s.add_argument("--post", type=int)

    s = add("image", cmd_image, "cria imagem: quote | photo | carousel")
    s.add_argument("kind", choices=["quote", "photo", "carousel"]); s.add_argument("--text", default="")
    s.add_argument("--photo"); s.add_argument("--tag"); s.add_argument("--slides", nargs="*")
    s.add_argument("--account"); s.add_argument("--size", default="1080x1350"); s.add_argument("--post", type=int)

    s = add("story", cmd_story, "story 9:16 com texto (Instagram/Página de Facebook), em rascunho")
    s.add_argument("--account", required=True); s.add_argument("--text", required=True)
    s.add_argument("--position", default="meio", help="cima | meio | baixo")
    s.add_argument("--photo", help="fotografia da biblioteca (pasta/nome)")
    s.add_argument("--post", type=int, help="usa a imagem de uma publicação existente")
    s.add_argument("--scene", help="fundo gerado no fal.ai com o rosto do David (pago)")
    s.add_argument("--explicit", action="store_true", help="rosto numa conta que não é pessoal (só a pedido)")
    s.add_argument("--feed", action="store_true", help="texto numa imagem do feed (mesmo tamanho), não story")
    s.add_argument("--music", default="", help="story com música: auto | impacto | calma | outras | id da faixa")
    s.add_argument("--seconds", type=int, default=15, help="duração da story com música (5–60 s)")
    s.add_argument("--schedule")

    s = add("musica-post", cmd_musica_post, "junta música a uma story de imagem ou a um vídeo sem música")
    s.add_argument("--post", type=int, required=True); s.add_argument("--music", default="impacto")
    s.add_argument("--seconds", type=int, default=15); s.add_argument("--approve", action="store_true")

    s = add("texto-video", cmd_texto_video, "texto por cima de um vídeo que já existe (rascunho novo)")
    s.add_argument("--post", type=int, required=True); s.add_argument("--text", required=True)
    s.add_argument("--style", required=True, help="id de um estilo pronto, nome de um guardado ou JSON")
    s.add_argument("--adjust", default="", help="ajustes ao estilo, em JSON (ex.: {\"cor\": \"#FFD400\"})")
    s.add_argument("--start", default=""); s.add_argument("--end", default="")

    s = add("rosto-refazer", cmd_rosto_refazer, "refaz as imagens com o rosto de uma publicação (mesmas cenas)")
    s.add_argument("--post", type=int, required=True)
    s.add_argument("--tone", choices=["", "escuro", "claro", "cor"], default="")
    s.add_argument("--text-style", default=""); s.add_argument("--texts", default="")
    s.add_argument("--only", default="", help="só estes slides (ex.: 2 ou 2,5); os outros ficam iguais")
    s.add_argument("--scene", default="", help="cena nova (em inglês) para os slides refeitos")

    s = add("texto-imagens", cmd_texto_imagens, "texto por cima de cada imagem/slide (rascunho novo)")
    s.add_argument("--post", type=int, required=True)
    s.add_argument("--texts", default="", help="JSON: lista com o texto de cada imagem (vazio = os do Studio)")
    s.add_argument("--style", required=True); s.add_argument("--adjust", default="")

    s = add("legendas-video", cmd_legendas_video, "legendas num vídeo que já existe (rascunho novo)")
    s.add_argument("--post", type=int, required=True)
    s.add_argument("--style", required=True, help="id de um estilo pronto, nome de um guardado ou JSON")
    s.add_argument("--adjust", default="")
    s.add_argument("--prepare", action="store_true", help="transcreve primeiro se ainda não houver legendas revistas")

    s = add("attach", cmd_attach, "associa ficheiros a uma publicação")
    s.add_argument("post", type=int); s.add_argument("files", nargs="+"); s.add_argument("--cover")
    s = add("edit", cmd_edit, "altera legenda/título/data de uma publicação")
    s.add_argument("id", type=int); s.add_argument("--caption"); s.add_argument("--caption-file")
    s.add_argument("--title"); s.add_argument("--when")
    s = add("schedule", cmd_schedule, "agenda uma publicação"); s.add_argument("id", type=int); s.add_argument("when")
    s = add("approve", cmd_approve, "aprova publicações para saírem automaticamente")
    s.add_argument("ids", nargs="+", type=int); s.add_argument("--force", action="store_true")
    s = add("ajustar-formato", cmd_fit_format, "ajusta imagens/vídeos ao tamanho da rede, sem cortar")
    s.add_argument("post", type=int)
    s = add("carrossel-frases", cmd_quote_carousel, "uma imagem por frase → um post carrossel (Para aprovar)")
    s.add_argument("--account", required=True); s.add_argument("--frase", action="append")
    s.add_argument("--ficheiro", help="ficheiro de texto com uma frase por linha")
    s.add_argument("--legenda"); s.add_argument("--schedule")
    s.add_argument("--foto", action="append", help="fotografias dos slides (estilo «Escuro premium»)")
    s.add_argument("--slide-text", choices=["", "auto", "sim", "nao"], default="",
                   help="texto nos slides (contas pessoais): auto = decide pelo tema; sim; nao")
    s = add("legenda-ia", cmd_caption_ai, "a IA escreve a legenda de uma publicação"); s.add_argument("post", type=int)
    s = add("adaptar-legenda", cmd_adapt_caption, "a IA adapta a legenda de uma cópia à conta de destino")
    s.add_argument("post", type=int); s.add_argument("--de", default="")
    add("exemplo-carrossel", cmd_example_carousel, "cria um carrossel de TESTE (sem data) para experimentar")
    s = add("tiktok-teste", cmd_tiktok_test, "envia um vídeo e um carrossel de TESTE para os rascunhos do TikTok")
    s.add_argument("--account", required=True)
    s = add("multi", cmd_multi, "cria para várias contas da mesma marca (o conteúdo é feito uma vez)")
    s.add_argument("--accounts", required=True); s.add_argument("--when", default="{}")
    s.add_argument("rest", nargs=argparse.REMAINDER)
    s = add("youtube-teste", cmd_youtube_test, "envia um Short de TESTE (privado) para o canal de YouTube")
    s.add_argument("--account", required=True)
    s = add("repor", cmd_restore, "repõe a imagem/vídeo de uma publicação (ficheiro ou histórico)")
    s.add_argument("post", type=int); s.add_argument("--ficheiro")
    s.add_argument("--estado", choices=["idea", "draft", "approved"], help="por defeito: 'draft' (Para aprovar)")
    s = add("backup", cmd_backup, "cópia de segurança da base de dados (data/backups/)")
    s.add_argument("motivo", nargs="?", default="manual")
    s = add("tiktok-diagnostico", cmd_tiktok_diagnostico,
            "diagnóstico (só lê): o que a API do TikTok devolve (vídeos, comentários, filtros) e procura um texto")
    s.add_argument("--conta", default="")
    s.add_argument("texto", nargs="*")
    s = add("manual-lista", cmd_manual_lista, "diagnóstico (só lê): publicações em «Publicar à mão» e se têm o botão Retirar")
    s.add_argument("ids", nargs="*", help="números a confirmar (ex.: 11 12 13)")
    s = add("frases-proibidas", cmd_frases_proibidas,
            "diagnóstico (só lê): palavras proibidas nos textos públicos (Conhecimento, ⚙, respostas enviadas)")
    s = add("telegram-destino", cmd_telegram_destino,
            "diagnóstico (só lê): nome e últimos 4 dígitos do chat do Telegram dos avisos e do resumo semanal")
    s.add_argument("--item", type=int, action="append", help="n.º do comentário a procurar no registo de avisos")
    s = add("aviso-teste", cmd_aviso_teste, "mostra o aviso de um comentário simulado de uma conta da equipa")
    s.add_argument("--conta", default="fb_carretosgroup"); s.add_argument("--texto", default="Bom trabalho, equipa! 👏")
    s.add_argument("--motivo", default="elogio simples: só aviso")
    s.add_argument("--enviar", action="store_true", help="envia mesmo ao Telegram do David, marcado como TESTE")
    s = add("ver-aviso", cmd_ver_aviso, "diagnóstico: o que aconteceu ao aviso de um comentário (procura pelo texto)")
    s.add_argument("texto", nargs="+")
    s = add("apagar-publicacoes", cmd_apagar_publicacoes,
            "apaga DE VEZ publicações nunca publicadas (ex.: 89,90,91,97-120; cópia de segurança antes)")
    s.add_argument("ids", nargs="+", help="números separados por vírgulas e/ou intervalos com traço")
    s = add("reject", cmd_reject, "rejeita publicações"); s.add_argument("ids", nargs="+", type=int)
    s.add_argument("--regenerate", action="store_true")
    s = add("calendar", cmd_calendar, "agenda de conteúdos")
    s.add_argument("--start"); s.add_argument("--days", type=int, default=14)
    s = add("publish-due", cmd_publish_due, "publica o que está aprovado e na hora (para cron)")
    s.add_argument("--dry-run", action="store_true")
    s = add("publish", cmd_publish, "publica já uma publicação"); s.add_argument("id", type=int)
    s.add_argument("--dry-run", action="store_true")
    s = add("correio", cmd_correio, "recetor de email (porta 25) só para os avisos de mensagens do LinkedIn")
    s.add_argument("--porta", type=int, default=None)
    s = add("run", cmd_run, "agendador contínuo (publica, recolhe métricas, lembra aprovações)")
    s.add_argument("--interval", type=int, default=60)
    s = add("dashboard", cmd_dashboard, "gera o painel HTML (agenda + métricas)")
    s.add_argument("--days", type=int, default=30)
    s = add("create-video", cmd_create_video, "cria um vídeo do zero (guião IA + voz + grafismo + imagens)")
    s.add_argument("--account", required=True); s.add_argument("--topic"); s.add_argument("--post", type=int)
    s.add_argument("--storyboard", help="JSON de cenas escrito à mão (ver exemplos/)")
    s.add_argument("--seconds", type=int, default=35); s.add_argument("--schedule")
    s.add_argument("--no-voice", action="store_true"); s.add_argument("--no-music", action="store_true")
    s.add_argument("--no-ai", action="store_true")
    s.add_argument("--music", default="", help="auto | nenhuma | impacto | calma | outras | id da faixa (🎵 Música)")
    s = add("carrossel-tema", cmd_carrossel_tema, "carrossel de texto (5–7 slides) sobre um tema, com a identidade da conta")
    s.add_argument("--account", required=True); s.add_argument("--topic", required=True)
    s.add_argument("--slides", type=int, default=6); s.add_argument("--schedule")
    add("rosto-treinar", cmd_rosto_treinar, "treina o LoRA do rosto do David no fal.ai (15–25 fotos)")
    add("rosto-testar", cmd_rosto_testar, "4 imagens de teste do rosto (oficina, palco, escritório, Mercedes parado)")
    s = add("rosto-criar", cmd_rosto_criar, "rascunho com o rosto do David: imagem, carrossel ou vídeo (fal.ai)")
    s.add_argument("--slide-text", choices=["", "auto", "sim", "nao"], default="",
                   help="carrossel nas contas pessoais: texto branco nos slides (auto = decide pelo tema)")
    s.add_argument("--account", required=True); s.add_argument("--kind", choices=["imagem", "carrossel", "video"], required=True)
    s.add_argument("--topic", default=""); s.add_argument("--seconds", type=int, default=10)
    s.add_argument("--slides", type=int, default=6); s.add_argument("--phrase", default="")
    s.add_argument("--mode", choices=["falar", "falar_foto", "narracao", "lipsync"], default="",
                   help="falar = «Eu a falar» sobre os vídeos base (por omissão nas contas pessoais); falar_foto = a "
                        "partir de foto; narracao; lipsync = uma frase")
    s.add_argument("--movimento", choices=["misto", "parado", "a caminhar"], default="misto")
    s3 = add("rosto-base-analisar", cmd_rosto_base_analisar, "analisa vídeos base (segmentos para aprovar)")
    s3.add_argument("--video", nargs="*")
    s2 = add("rosto-comparar-lipsync", cmd_rosto_comparar, "mesmo áudio e imagem em 3 modelos de lip-sync")
    s2.add_argument("--account", default="ig_davidcarreto"); s2.add_argument("--phrase", default="")
    s2.add_argument("--models", nargs="*")
    s.add_argument("--schedule")
    s.add_argument("--explicit", action="store_true", help="contas que não são pessoais do David (só se ele pedir)")
    s.add_argument("--tone", choices=["", "escuro", "claro", "cor"], default="", help="tom das imagens (vazio = o da conta)")
    s.add_argument("--text-style", default="", help="imagens/carrossel com o texto de cada slide por cima (estilo)")
    s.add_argument("--para-equipa", action="store_true",
                   help="pedido pelo agente do «Publicar»: o resultado vai para o Publicar de quem pediu")
    s.add_argument("--framing", choices=["rosto", "meio", "americano", "corpo"], default="",
                   help="enquadramento (corpo inteiro por omissão; plano americano no lip-sync)")
    s = add("produce", cmd_produce, "piloto automático: cria vídeos/imagens para as publicações planeadas")
    s.add_argument("--days", type=int, default=7); s.add_argument("--accounts", nargs="*")
    s.add_argument("--seconds", type=int, default=35); s.add_argument("--no-ai", action="store_true")
    s.add_argument("--only-images", action="store_true")
    s = add("montage", cmd_montage, "junta vários vídeos teus num só (trechos, imagens a meio, legendas, música)")
    s.add_argument("files", nargs="+"); s.add_argument("--account", required=True)
    s.add_argument("--seconds", type=int, default=45); s.add_argument("--goal"); s.add_argument("--schedule")
    s.add_argument("--fill", choices=["blur", "crop"], default="crop")
    s.add_argument("--no-ai", action="store_true"); s.add_argument("--no-broll", action="store_true")
    s.add_argument("--no-music", action="store_true")
    s = add("montagem-mista", cmd_montage_mixed,
            "junta 3–8 vídeos e fotos (pela ordem dada) num Reel/Short/TikTok com som original, fundidos e legendas")
    s.add_argument("files", nargs="+"); s.add_argument("--account", required=True)
    s.add_argument("--seconds", type=int, default=None, help="duração máxima (s)")
    s.add_argument("--clip-max", type=float, default=None, help="máximo de segundos por vídeo")
    s.add_argument("--photo-seconds", type=float, default=2.5); s.add_argument("--goal"); s.add_argument("--schedule")
    s.add_argument("--no-ai", action="store_true"); s.add_argument("--no-subs", action="store_true")
    s.add_argument("--no-music", action="store_true")
    s = add("plano-cortes", cmd_plano_cortes, "analisa vídeos/fotos e propõe os cortes ao ritmo da música")
    s.add_argument("files", nargs="+"); s.add_argument("--account", required=True)
    s.add_argument("--accounts", help="contas (vírgulas) para criar depois"); s.add_argument("--when")
    s.add_argument("--seconds", type=float, default=25); s.add_argument("--goal")
    s.add_argument("--no-music", action="store_true"); s.add_argument("--music", help="id da faixa")
    s.add_argument("--som", choices=["musica", "voz"], default="musica")
    s = add("montagem-cortes", cmd_montagem_cortes, "cria o vídeo com cortes (de um plano ou de ficheiros)")
    s.add_argument("files", nargs="*"); s.add_argument("--account", required=True); s.add_argument("--plan", type=int)
    s.add_argument("--seconds", type=float, default=25); s.add_argument("--goal"); s.add_argument("--schedule")
    s.add_argument("--no-music", action="store_true"); s.add_argument("--no-subs", action="store_true")
    s.add_argument("--no-ai", action="store_true"); s.add_argument("--som", choices=["musica", "voz"], default="musica")
    s = add("musica-impacto", cmd_musica_impacto, "gera/analisa as faixas da categoria «Impacto»")
    s = add("avatar-video", cmd_avatar_video, "vídeo com o teu avatar a falar (HeyGen, pago)")
    s.add_argument("--account", required=True); s.add_argument("--text"); s.add_argument("--topic", default="")
    s.add_argument("--seconds", type=int, default=30); s.add_argument("--cover-text")
    s = add("web", cmd_web, "arranca o dashboard no browser (http://localhost:8000)")
    s.add_argument("--host", default="127.0.0.1"); s.add_argument("--port", type=int, default=8000)
    add("configurar", cmd_configurar, "pede as chaves (sem as mostrar) e grava-as no .env")
    s = add("importar-drive", cmd_importar_drive, "descarrega fotos/músicas/voz do Drive a partir de um CSV")
    s.add_argument("destino", choices=["fotos", "musicas", "voz"]); s.add_argument("csv")
    s = add("voice-setup", cmd_voice_setup, "prepara a tua gravação para o clone de voz")
    s.add_argument("file"); s.add_argument("--narrator", default="david"); s.add_argument("--seconds", type=float, default=10)
    s = add("voice-collect", cmd_voice_collect, "extrai de uma pasta de vídeos só os trechos com a tua voz")
    s.add_argument("folder"); s.add_argument("--reference", default="assets/voz/david_referencia.wav")
    s.add_argument("--out"); s.add_argument("--threshold", type=float, default=0.82)
    s = add("voice-test", cmd_voice_test, "gera uma frase de teste com um narrador")
    s.add_argument("text"); s.add_argument("--narrator", default="david"); s.add_argument("--speed", type=float, default=1.0)
    s.add_argument("--out")
    s = add("publicar-lote", cmd_publicar_lote, "espaço da equipa: cria as publicações de um conteúdo carregado")
    s.add_argument("--lote", type=int, required=True)
    return p


def main(argv=None):
    config.load_env()
    args = build_parser().parse_args(argv)
    from .config import UnknownAccount
    from .db import PostNotFound
    from .errors import REASON_PREFIX, explain
    try:
        args.fn(args)
    except KeyboardInterrupt:
        sys.exit(130)
    except (PostNotFound, UnknownAccount) as exc:    # mensagem curta, como antes (sem traceback)
        print(REASON_PREFIX + str(exc), file=sys.stderr)
        sys.exit(str(exc))
    except SystemExit as exc:
        if isinstance(exc.code, str):                 # mensagens já claras (SystemExit("…"))
            print(REASON_PREFIX + exc.code.splitlines()[0], file=sys.stderr)
        raise
    except Exception as exc:  # noqa: BLE001  (registo técnico + motivo numa frase clara)
        import traceback
        traceback.print_exc()
        print(REASON_PREFIX + explain(exc), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()

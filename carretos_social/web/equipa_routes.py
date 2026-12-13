"""Espaço da equipa (Fase 1): «Publicar», «Calendário» (/semana) e «Resultados».

Quem publica carrega o conteúdo JÁ EDITADO, escolhe as contas (todas marcadas), revê as legendas (feitas pela IA) e
escolhe as horas (sugeridas). Sem aprovação: quem publica decide. Nada sai sem hora escolhida.
"""
from __future__ import annotations

import json
import secrets
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import File, Form, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse

from .. import equipa
from .. import config
from ..config import accounts, groups
from ..db import connect
from . import jobs
from .app import _forbidden, _render, app

MAX_UPLOAD_BYTES = 2 * 1024 ** 3            # 2 GB por ficheiro (vídeo já editado)
_EXT = {".mp4", ".mov", ".m4v", ".webm", ".jpg", ".jpeg", ".png", ".webp", ".heic"}
PT_DAYS = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]


def _lote_for(conn, me, lote_id: int):
    """O lote, se for de quem pede (ou do dono)."""
    lote = equipa.get_lote(conn, lote_id)
    if not lote or (lote["user_id"] != me.id and not me.is_owner):
        return None
    return lote


def _label(quando: str) -> str:
    try:
        d = datetime.fromisoformat(quando)
    except (ValueError, TypeError):
        return ""
    return f"{PT_DAYS[d.weekday()]} {d:%d/%m} às {d:%H:%M}"


def _view(lote: dict, me) -> list[dict]:
    """Uma linha por conta para o ecrã (ordem: Carretos Group, depois AURON)."""
    accs = accounts()
    rows = []
    for acc_id in equipa.accounts_for(me):
        c = lote["contas"].get(acc_id)
        if c is None:
            continue
        acc = accs[acc_id]
        if c.get("indisponivel"):
            note, problems = "", [c["indisponivel"]]
        else:
            note, problems = equipa.format_preview(lote, acc.platform)
        _, rule_notes, grave = equipa.apply_rules(acc_id, c.get("legenda") or "") if c.get("legenda") else ("", [], [])
        rows.append({"id": acc_id, "name": acc.name, "platform": acc.platform, "group": acc.group,
                     "marcada": bool(c.get("marcada")) and not problems, "legenda": c.get("legenda") or "",
                     "sugerida": c.get("sugerida") or "", "sugerida_txt": _label(c.get("sugerida") or ""),
                     "porque": c.get("porque") or "", "quando": c.get("quando") or "",
                     "quando_txt": _label(c.get("quando") or ""), "formato": note, "problemas": problems,
                     "regras": rule_notes, "grave": grave, "mode": acc.mode, "connected": acc.connected,
                     "propria": bool(c.get("propria"))})
    rows.sort(key=lambda r: (r["group"] != "carretos", r["name"]))
    return rows


def _brands(lote: dict, rows: list[dict]) -> list[dict]:
    """Uma legenda por marca (Carretos Group, AURON), com as redes dessa marca por baixo («Ver por rede»)."""
    out = []
    for g in groups():
        nets = [r for r in rows if r["group"] == g["id"] and not (r["problemas"] and not r["marcada"])]
        if nets:
            out.append({"id": g["id"], "nome": g.get("short") or g["name"], "redes": nets,
                        "legenda": ((lote.get("marcas") or {}).get(g["id"]) or {}).get("legenda", "")})
    out.sort(key=lambda b: b["id"] != "carretos")
    return out


# ------------------------------------------------------------------ Publicar
@app.get("/publicar", response_class=HTMLResponse)
def publicar_home(request: Request, msg: str = ""):
    me = request.state.user
    with connect() as conn:
        lote = equipa.open_lote(conn, me.id)
    if lote:
        return RedirectResponse(f"/publicar/{lote['id']}", 303)
    return _render(request, "publicar.html", {"page": "publicar", "lote": None, "rows": [], "msg": msg,
                                              "sem_contas": not equipa.accounts_for(me)})


@app.post("/publicar/carregar")
async def publicar_carregar(request: Request, ficheiros: list[UploadFile] = File(default=[]),
                            descricao: str = Form("")):
    me = request.state.user
    mine = equipa.accounts_for(me)
    if not mine:
        return _forbidden("Ainda não tens contas onde publicar. Pede ao David para te dar acesso em Equipa.")
    folder = config.DATA_DIR / "uploads" / "equipa" / f"{datetime.now():%Y%m%d_%H%M%S}_{me.id}_{secrets.token_hex(3)}"
    folder.mkdir(parents=True, exist_ok=True)
    saved: list[str] = []
    for i, f in enumerate(ficheiros):
        if not f.filename:
            continue
        ext = Path(f.filename).suffix.lower()
        if ext not in _EXT:
            shutil.rmtree(folder, ignore_errors=True)
            return _forbidden(f"«{f.filename}»: só vídeo (MP4, MOV) ou imagem (JPG, PNG, WEBP).")
        dest = folder / f"{i + 1:02d}{ext}"
        size = 0
        with open(dest, "wb") as out:
            while chunk := await f.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    out.close()
                    shutil.rmtree(folder, ignore_errors=True)
                    return _forbidden("Ficheiro demasiado grande (máx. 2 GB).")
                out.write(chunk)
        if ext == ".heic":                    # fotos do iPhone: as redes não aceitam HEIC
            try:
                from PIL import Image
                import pillow_heif  # type: ignore
                pillow_heif.register_heif_opener()
                jpg = dest.with_suffix(".jpg")
                Image.open(dest).convert("RGB").save(jpg, "JPEG", quality=92)
                dest = jpg
            except Exception:  # noqa: BLE001
                shutil.rmtree(folder, ignore_errors=True)
                return _forbidden("Fotos HEIC do iPhone: exporte em JPG (ou escolha «Mais compatível» na câmara).")
        saved.append(str(dest))
    if not saved:
        shutil.rmtree(folder, ignore_errors=True)
        return RedirectResponse("/publicar?msg=Escolha+um+v%C3%ADdeo+ou+imagem", 303)
    with connect() as conn:
        lid = equipa.new_lote(conn, me.id, saved, descricao)
        lote = equipa.get_lote(conn, lid)
        if lote["tipo"] == "video":
            lote["capas"] = equipa.cover_candidates(lote["ficheiros"][0], folder / "capas")
            lote["capa"] = lote["capas"][0] if lote["capas"] else ""
        ok = [a for a in mine if equipa.platform_ok(accounts()[a].platform, lote["tipo"])]
        sug = equipa.suggest_times(conn, ok)
        for a in mine:
            if a in ok:
                lote["contas"][a] = {"marcada": True, "legenda": "", "quando": "",
                                     "sugerida": sug.get(a, {}).get("quando", ""),
                                     "porque": sug.get(a, {}).get("porque", "")}
            else:
                lote["contas"][a] = {"marcada": False, "indisponivel": "esta rede só aceita vídeo"
                                     if accounts()[a].platform == "youtube" else "esta rede não aceita este tipo"}
        equipa.save_lote(conn, lote)
    return RedirectResponse(f"/publicar/{lid}", 303)


@app.get("/publicar/{lote_id}", response_class=HTMLResponse)
def publicar_lote(request: Request, lote_id: int, erro: str = ""):
    me = request.state.user
    with connect() as conn:
        lote = _lote_for(conn, me, lote_id)
    if not lote:
        return _forbidden("Este conteúdo não existe ou não é seu.")
    if lote["status"] != "aberto":
        return RedirectResponse("/semana", 303)
    rows = _view(lote, me)
    return _render(request, "publicar.html", {"page": "publicar", "lote": lote, "rows": rows,
                                              "marcas": _brands(lote, rows),
                                              "erros": [e for e in erro.split("\n") if e]})


@app.get("/publicar/{lote_id}/ficheiro/{qual}/{n}")
def publicar_ficheiro(request: Request, lote_id: int, qual: str, n: int):
    me = request.state.user
    with connect() as conn:
        lote = _lote_for(conn, me, lote_id)
    if not lote:
        return _forbidden()
    lst = lote.get("capas" if qual == "capa" else "ficheiros") or []
    if not 0 <= n < len(lst) or not Path(lst[n]).exists():
        return HTMLResponse("não encontrado", 404)
    return FileResponse(lst[n])


def _brand_groups(lote: dict, me) -> dict[str, list]:
    accs = accounts()
    out: dict[str, list] = {}
    for a, c in lote["contas"].items():
        if a in accs and not c.get("indisponivel") and me.can_create(a):
            out.setdefault(accs[a].group, []).append(accs[a])   # carretos / auron: nunca se misturam
    return out


def _avisos(acc_ids_texts: dict[str, str]) -> dict[str, dict]:
    out = {}
    for a, text in acc_ids_texts.items():
        _, notes, grave = equipa.apply_rules(a, text)
        out[a] = {"regras": notes, "grave": grave}
    return out


@app.post("/publicar/{lote_id}/legendas")
def publicar_legendas(request: Request, lote_id: int):
    """Legendas da IA (uma por rede, no tom da marca). Corre ao abrir o ecrã; nunca mistura marcas."""
    from ..content import ai
    me = request.state.user
    with connect() as conn:
        lote = _lote_for(conn, me, lote_id)
        if not lote:
            return JSONResponse({"erro": "sem acesso"}, 403)
        images = equipa.preview_images(lote)
        out, logos, erros = {}, [], []
        marcas = lote.setdefault("marcas", {})
        for gid, accs in _brand_groups(lote, me).items():
            try:
                res = ai.team_captions(accs, lote.get("descricao") or "", images)
            except Exception as exc:  # noqa: BLE001
                erros.append(f"{', '.join(a.name for a in accs)}: {type(exc).__name__}")
                continue
            logos += res["logotipos"]
            if not ((marcas.get(gid) or {}).get("legenda") or "").strip():
                first = next(iter(res["legendas"].values()), {}).get("caption", "")
                marcas[gid] = {"legenda": res.get("geral") or first}
            for a in accs:
                r = res["legendas"].get(a.id) or {}
                tags = " ".join(h if h.startswith("#") else "#" + h for h in r.get("hashtags") or [])
                text = (r.get("caption") or "") + (f"\n\n{tags}" if tags and tags not in (r.get("caption") or "") else "")
                text, _, _ = equipa.apply_rules(a.id, text) if text.strip() else (text, [], [])
                out[a.id] = text
        for a, text in out.items():
            if not (lote["contas"][a].get("legenda") or "").strip():   # nunca apaga o que alguém já escreveu
                lote["contas"][a]["legenda"] = text
        lote["logotipos"] = sorted(set(logos))
        lote["legendas_ok"] = not erros
        equipa.save_lote(conn, lote)
    return JSONResponse({"marcas": {g: m.get("legenda", "") for g, m in marcas.items()},
                         "legendas": {a: lote["contas"][a]["legenda"] for a in out}, "logotipos": lote["logotipos"],
                         "erro": ("A IA não respondeu para " + "; ".join(erros) + ". Escreva a legenda à mão "
                                  "ou carregue «Outra versão».") if erros else ""})


@app.post("/publicar/{lote_id}/marca")
def publicar_marca(request: Request, lote_id: int, marca: str = Form(...), acao: str = Form(""),
                   pedido: str = Form(""), legenda: str = Form("")):
    """Botões rápidos e «Pedir ao agente» na legenda da MARCA: aplicam-se a todas as redes dessa marca (a IA volta
    a adaptar a legenda a cada rede)."""
    from ..content import ai
    me = request.state.user
    with connect() as conn:
        lote = _lote_for(conn, me, lote_id)
        accs = _brand_groups(lote, me).get(marca) if lote else None
        if not accs:
            return JSONResponse({"erro": "sem acesso"}, 403)
        try:
            res = ai.team_rewrite_brand(accs, legenda, acao, pedido, lote.get("descricao") or "")
        except Exception as exc:  # noqa: BLE001
            return JSONResponse({"erro": f"A IA não respondeu ({type(exc).__name__}). Tente outra vez."}, 502)
        if not res["geral"] and not res["legendas"]:
            return JSONResponse({"erro": "A IA não devolveu texto. Tente outra vez."}, 502)
        lote.setdefault("marcas", {})[marca] = {"legenda": res["geral"] or legenda}
        out = {}
        for a in accs:
            text = res["legendas"].get(a.id) or res["geral"]
            if text:
                text, _, _ = equipa.apply_rules(a.id, text)
                lote["contas"][a.id].update(legenda=text, propria=False)
                out[a.id] = text
        equipa.save_lote(conn, lote)
    return JSONResponse({"geral": lote["marcas"][marca]["legenda"], "legendas": out, "avisos": _avisos(out)})


@app.post("/publicar/{lote_id}/verificar")
async def publicar_verificar(request: Request, lote_id: int):
    """Avisos das regras da marca de todas as legendas enquanto se escreve (sem gravar)."""
    me = request.state.user
    form = await request.form()
    texts = {k[8:]: str(v) for k, v in form.items() if k.startswith("legenda_")}
    if any(not me.can_create(a) or not equipa.is_team(a) for a in texts):
        return JSONResponse({"erro": "sem acesso"}, 403)
    return JSONResponse({"avisos": _avisos(texts)})


@app.post("/publicar/{lote_id}/capa")
def publicar_capa(request: Request, lote_id: int, n: int = Form(...)):
    me = request.state.user
    with connect() as conn:
        lote = _lote_for(conn, me, lote_id)
        if not lote:
            return JSONResponse({"erro": "sem acesso"}, 403)
        if 0 <= n < len(lote.get("capas") or []):
            lote["capa"] = lote["capas"][n]
            equipa.save_lote(conn, lote)
    return JSONResponse({"ok": True})


@app.post("/publicar/{lote_id}/descartar")
def publicar_descartar(request: Request, lote_id: int):
    me = request.state.user
    with connect() as conn:
        lote = _lote_for(conn, me, lote_id)
        if lote and lote["status"] == "aberto":
            equipa.discard(conn, lote)
    return RedirectResponse("/publicar", 303)


def _check(lote: dict, me, logos_ok: bool) -> list[str]:
    """Erros que impedem publicar (avisos claros). Só os graves bloqueiam."""
    accs = accounts()
    errs = []
    chosen = [a for a, c in lote["contas"].items() if c.get("marcada")]
    if not chosen:
        errs.append("Marque pelo menos uma conta.")
    tz = equipa._tz()
    now = datetime.now(tz)
    for a in chosen:
        c, acc = lote["contas"][a], accs[a]
        if not me.can_create(a):
            errs.append(f"{acc.name}: sem permissão para publicar nesta conta.")
            continue
        if not c.get("quando"):
            errs.append(f"{acc.name}: escolha a hora («Aceitar todas as sugeridas» ou «Mudar»).")
        else:
            try:
                d = datetime.fromisoformat(c["quando"])
                if (d if d.tzinfo else d.replace(tzinfo=tz)) < now - timedelta(minutes=5):
                    errs.append(f"{acc.name}: a hora escolhida já passou.")
            except ValueError:
                errs.append(f"{acc.name}: hora inválida.")
        _, problems = equipa.format_preview(lote, acc.platform)
        errs += [f"{acc.name}: {p}" for p in problems]
        _, _, grave = equipa.apply_rules(a, c.get("legenda") or "")
        errs += [f"{acc.name}: {g}" for g in grave]
    if chosen and lote.get("logotipos") and not logos_ok:
        errs.append("A IA viu no conteúdo: " + ", ".join(lote["logotipos"]) + ". Os carros não podem mostrar a "
                    "estrela da Mercedes-Benz nem outros logótipos. Corrija o vídeo/imagem ou, se não houver, "
                    "marque «Confirmo que não há estrela nem logótipos».")
    return errs


@app.post("/publicar/{lote_id}")
async def publicar_enviar(request: Request, lote_id: int):
    """«Publicar em todas (N)»: valida, cria as publicações (em segundo plano, por causa dos vídeos) e mostra a
    semana. Sem aprovação: quem publica decide."""
    from urllib.parse import quote
    me = request.state.user
    form = await request.form()
    with connect() as conn:
        lote = _lote_for(conn, me, lote_id)
        if not lote or lote["status"] != "aberto":
            return _forbidden("Este conteúdo já foi enviado ou não é seu.")
        for a, c in lote["contas"].items():
            if c.get("indisponivel"):
                continue
            c["marcada"] = form.get(f"marcar_{a}") == "1"
            if f"legenda_{a}" in form:
                c["legenda"] = str(form.get(f"legenda_{a}") or "")
                c["propria"] = form.get(f"propria_{a}") == "1"
            c["quando"] = str(form.get(f"quando_{a}") or "")
        for g in groups():
            if f"marca_{g['id']}" in form:
                lote.setdefault("marcas", {})[g["id"]] = {"legenda": str(form.get(f"marca_{g['id']}") or "")}
        errs = _check(lote, me, form.get("logos_ok") == "1")
        if errs:
            equipa.save_lote(conn, lote)
            return RedirectResponse(f"/publicar/{lote_id}?erro={quote(chr(10).join(errs)[:3000])}#publicar", 303)
        for a, c in lote["contas"].items():             # as correções automáticas (ex.: WhatsApp) ficam gravadas
            if c.get("marcada"):
                c["legenda"], _, _ = equipa.apply_rules(a, c.get("legenda") or "")
        n = sum(1 for c in lote["contas"].values() if c.get("marcada"))
        equipa.save_lote(conn, lote, status="a_preparar")
        jobs.enqueue("publicar-lote", ["--lote", str(lote_id)], f"Publicar em {n} contas", me.id, conn=conn)
    return RedirectResponse(f"/semana?msg={quote(f'✓ Enviado: {n} publicações agendadas. A preparar o formato de cada rede.')}", 303)


# ------------------------------------------------------------------ Calendário (semana) e Resultados
def _team_visible(me) -> list[str]:
    return [a for a in equipa.team_accounts() if me.can_see(a)]


@app.get("/semana", response_class=HTMLResponse)
def semana(request: Request, s: str = "", msg: str = ""):
    me = request.state.user
    today = datetime.now(equipa._tz()).date()
    try:
        ref = date.fromisoformat(s) if s else today
    except ValueError:
        ref = today
    monday = ref - timedelta(days=ref.weekday())
    with connect() as conn:
        items = equipa.week(conn, _team_visible(me), monday)
        preparing = conn.execute("SELECT COUNT(*) FROM lotes WHERE status='a_preparar' AND user_id=?",
                                 (me.id,)).fetchone()[0]
    days = []
    for i in range(7):
        d = monday + timedelta(days=i)
        days.append({"iso": d.isoformat(), "nome": PT_DAYS[i], "dia": f"{d:%d/%m}", "hoje": d == today,
                     "itens": [x for x in items if x["dia"] == d.isoformat()]})
    return _render(request, "semana.html", {"page": "semana", "days": days, "msg": msg, "preparing": preparing,
                                            "prev": (monday - timedelta(days=7)).isoformat(),
                                            "next": (monday + timedelta(days=7)).isoformat(),
                                            "titulo": f"{monday:%d/%m} a {monday + timedelta(days=6):%d/%m}",
                                            "total": len(items)})


@app.get("/resultados", response_class=HTMLResponse)
def resultados(request: Request):
    me = request.state.user
    with connect() as conn:
        rows = equipa.results(conn, _team_visible(me))
    rows.sort(key=lambda r: (r["group"] != "carretos", r["name"]))
    return _render(request, "resultados.html", {"page": "resultados", "rows": rows})

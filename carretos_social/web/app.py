"""Dashboard web multiutilizador: visão geral, calendário, aprovação, criar, tarefas, assistente e equipa.

Cada pessoa entra com o seu utilizador. Permissões por conta, combináveis: criar e/ou aprovar.
O administrador (David) vê e faz tudo e gere a equipa. Arranque: `carretos web`.
"""
from __future__ import annotations

import calendar as cal
import hmac
import json
import os
import secrets
import shutil
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, File, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from itsdangerous import BadSignature, URLSafeTimedSerializer

from ..config import DATA_DIR, ROOT, accounts, accounts_by_group, group_of, groups, load_env
from ..db import add_media, connect, get_post, media_paths, update_post
from . import jobs, mailer, users

load_env()
HERE = Path(__file__).parent
app = FastAPI(title="Carretos Social")
log = __import__("logging").getLogger("carretos.web")


class _GuardedRoute(__import__("fastapi").routing.APIRoute):
    """Rede de segurança: um SystemExit/KeyboardInterrupt lançado dentro de uma página (ex.: código de linha de
    comando reutilizado) passa a dar erro 500 nessa página, em vez de terminar o servidor web inteiro (02/12/2026)."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def guarded(request):
            try:
                return await handler(request)
            except (SystemExit, KeyboardInterrupt) as exc:
                log.error("pedido %s %s tentou terminar o servidor (%s): convertido em erro 500",
                          request.method, request.url.path, exc)
                from fastapi.responses import HTMLResponse as _H
                return _H("<!doctype html><meta charset='utf-8'><p style='font-family:sans-serif;padding:24px'>"
                          "Ocorreu um erro nesta página. O resto do Carretos Studio continua a funcionar.</p>",
                          status_code=500)
        return guarded


app.router.route_class = _GuardedRoute


def _not_found_page(request, what: str):
    from fastapi.responses import HTMLResponse as _H
    import html as _html
    return _H("<!doctype html><html lang='pt-PT'><meta charset='utf-8'><meta name='viewport' "
              "content='width=device-width,initial-scale=1'><title>Não existe · Carretos Studio</title>"
              "<body style='font-family:sans-serif;padding:24px'><p><a href='/'>‹ Carretos Studio</a></p>"
              f"<p><b>{_html.escape(what)}</b></p><p style='color:#666'>Pode ter sido apagada ou o link é antigo.</p>",
              status_code=404)


@app.exception_handler(__import__("carretos_social.db", fromlist=["PostNotFound"]).PostNotFound)
async def _post_not_found(request, exc):
    return _not_found_page(request, str(exc))


@app.exception_handler(__import__("carretos_social.config", fromlist=["UnknownAccount"]).UnknownAccount)
async def _account_not_found(request, exc):
    return _not_found_page(request, str(exc).split(".")[0] + ".")


def _back_with_error(pid: int, msg: str) -> RedirectResponse:
    from urllib.parse import quote
    return RedirectResponse(f"/post/{pid}?falha={quote(msg[:2000])}", 303)


@app.exception_handler(Exception)
async def friendly_error(request: Request, exc: Exception):
    """Em vez do ecrã branco 'Internal Server Error': regista o erro (journalctl) e explica-o na página."""
    log.exception("Erro em %s %s", request.method, request.url.path)
    import re as _re
    m = _re.match(r"^/post/(\d+)", request.url.path)
    if request.method == "POST" and m:
        return _back_with_error(int(m.group(1)), f"Não foi possível concluir a ação: {exc}")
    return HTMLResponse(f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
                        f"<body style='background:#fff;color:#1D1D1F;font-family:system-ui;padding:24px'>"
                        f"<h2 style='color:#6366F1'>Algo correu mal</h2><p>{_esc(str(exc))[:400]}</p>"
                        f"<p><a style='color:#6366F1' href='javascript:history.back()'>‹ voltar</a></p>", 500)


def _esc(s: str) -> str:
    import html
    return html.escape(s)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
tpl = Jinja2Templates(directory=HERE / "templates")

STATUS = {"idea": ("Ideia", "#98A2B3"), "draft": ("Para aprovar", "#F79009"), "approved": ("Aprovado", "#12B76A"),
          "published": ("Publicado", "#6366F1"), "failed": ("Falhou", "#D92D20"), "publishing": ("A publicar…", "#2E90FA"),
          "assist_sent": ("Enviado p/ telemóvel", "#7A5AF8"),
          "tiktok_draft": ("No TikTok: falta publicar na app", "#06AED4"), "rejected": ("Rejeitado", "#667085"),
          "withdrawn": ("Retirada (não publicada)", "#98A2B3")}
ICON = {"instagram": "IG", "tiktok": "TT", "facebook_profile": "FB", "facebook_page": "FB", "linkedin_member": "in",
        "linkedin_org": "in", "youtube": "YT"}
DIAS = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]
SESSION_DAYS = 30


def _quando(dt) -> str:
    return f"{DIAS[dt.weekday()]} {dt:%d/%m %H:%M}" if dt else "sem data"


def _tema(pillar) -> str:
    from ..config import brand
    names = {p["id"]: p["name"] for p in brand().get("pillars", [])}
    return names.get(pillar or "", pillar or "Sem tema")


import re as _re_mod
_re_posts = _re_mod.compile(r"[Pp]ublica[çc][ãa]o #(\d+)")
tpl.env.globals.update(STATUS=STATUS, ICON=ICON, accounts=accounts, tema=_tema, groups=groups,
                       accounts_by_group=accounts_by_group, group_of=group_of,
                       LEVELS=users.LEVELS, LEVEL_LABELS=users.LEVEL_LABELS,
                       NOTICE_EXAMPLES=__import__("carretos_social.notice_examples", fromlist=["x"]).EXAMPLES)
tpl.env.filters["quando"] = _quando


def _ha(ts: str) -> str:
    """«há 5 min», «há 2 h», «há 3 dias»."""
    try:
        s = (datetime.now() - datetime.fromisoformat(str(ts))).total_seconds()
    except (TypeError, ValueError):
        return ""
    return ("agora mesmo" if s < 60 else f"há {int(s // 60)} min" if s < 3600 else f"há {int(s // 3600)} h"
            if s < 86400 else f"há {int(s // 86400)} dia{'s' if s >= 2 * 86400 else ''}")


tpl.env.filters["ha"] = _ha
from .netbrand import net_icon as _net_icon, net_name as _net_name   # nomes das redes nas cores de cada marca
tpl.env.globals.update(net_icon=_net_icon, net_name=_net_name)


def _asset_version() -> str:
    """Versão dos ficheiros de estilo/JS (muda a cada atualização): obriga o telemóvel e a app instalada a
    descarregar o estilo novo em vez de usar o guardado em cache."""
    import hashlib
    h = hashlib.sha1()
    for f in sorted((HERE / "static").rglob("*")):
        if f.is_file() and f.suffix in (".css", ".js", ".webmanifest"):
            h.update(f"{f.name}{f.stat().st_mtime_ns}{f.stat().st_size}".encode())
    return h.hexdigest()[:10]


tpl.env.globals["asset_v"] = _asset_version()


def _yt_reconnect(acc_id: str) -> str:
    from ..youtube_metrics import need_reconnect
    try:
        return need_reconnect(acc_id)
    except Exception:  # noqa: BLE001
        return ""


tpl.env.globals["yt_reconnect"] = _yt_reconnect
# todas as publicações referidas no registo de uma tarefa (ex.: o teste do editor cria duas)
tpl.env.globals["post_ids_in"] = lambda log: list(dict.fromkeys(int(n) for n in _re_posts.findall(log or "")))

# Fase 2: ecrãs de configuração (arrumados em «Definições»); no topo ganham a ligação «‹ Definições» (só o dono)
CONFIG_PREFIXES = ("/contas", "/equipa", "/mensagens", "/conhecimento", "/rosto", "/vozes", "/configurar", "/tarefas",
                   "/verificacao")


def is_config_path(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") for p in CONFIG_PREFIXES)


tpl.env.globals["is_config_path"] = is_config_path


# ------------------------------------------------------------------ sessão
def _secret() -> str:
    if os.environ.get("DASHBOARD_SECRET"):
        return os.environ["DASHBOARD_SECRET"]
    f = DATA_DIR / ".session_secret"
    if not f.exists():
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        f.write_text(secrets.token_hex(32))
        f.chmod(0o600)
    return f.read_text().strip()


def _signer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(_secret(), salt="carretos-session")


def _set_session(resp, user_id: int) -> None:
    resp.set_cookie("cs", _signer().dumps({"u": user_id}), max_age=SESSION_DAYS * 86400, httponly=True,
                    samesite="lax", secure=os.environ.get("DASHBOARD_HTTPS", "") == "1")


def _current_user(request: Request) -> users.User | None:
    token = request.cookies.get("cs")
    if not token:
        return None
    try:
        data = _signer().loads(token, max_age=SESSION_DAYS * 86400)
    except BadSignature:
        return None
    return users.load(int(data.get("u", 0)))


def _render(request: Request, name: str, ctx: dict):
    ctx.setdefault("page", "")
    ctx["me"] = request.state.user
    if ctx["me"] and not getattr(ctx["me"], "team_mode", False) and "pendentes" not in ctx:
        ctx["pendentes"] = _pending_count(ctx["me"])     # «Criar e aprovar (N)» e o separador «Pendentes (N)»
    if ctx["me"] and getattr(ctx["me"], "is_admin", False) and not getattr(ctx["me"], "team_mode", False):
        from . import system
        from ..expiry import expiring
        ctx.setdefault("reboot", system.reboot_notice())
        ctx.setdefault("expiring", expiring())
        from .. import health
        ctx.setdefault("health_bad", health.failing())
    return tpl.TemplateResponse(request, name, ctx)


@app.middleware("http")
async def auth(request: Request, call_next):
    request.state.user = None
    try:                                   # definições guardadas noutro processo do dashboard (⚙ Configurar)
        from .. import envfile as _envfile
        _envfile.refresh_if_changed(ROOT)
    except Exception:  # noqa: BLE001
        pass
    if request.url.path == "/robots.txt":     # ficheiro robots real (antes caía no redirecionamento para /login)
        return PlainTextResponse(ROBOTS_TXT)
    open_paths = ("/login", "/static", "/configurar", "/recuperar", "/repor", "/publico/", "/privacidade", "/termos",
                  "/webhooks/", "/sobre")
    verify = os.environ.get("TIKTOK_VERIFY_FILE", "")
    if verify and request.url.path == "/" + verify:       # verificação do domínio na TikTok (sem sessão)
        return PlainTextResponse(os.environ.get("TIKTOK_VERIFY_CONTENT", ""))
    gfile = os.environ.get("GOOGLE_VERIFY_FILE", "").strip()
    if gfile and _re.fullmatch(r"google[0-9a-f]{8,32}\.html", gfile) and request.url.path == "/" + gfile:
        # verificação do domínio na Google Search Console (método «ficheiro HTML»; sem sessão)
        return PlainTextResponse(f"google-site-verification: {gfile}")
    users.bootstrap_admin()
    if users.count() == 0:  # ainda não há administrador: 1.ª configuração
        if not request.url.path.startswith(open_paths):
            return RedirectResponse("/configurar", 303)
        return await call_next(request)
    user = _current_user(request)
    request.state.user = user
    if user is None and not request.url.path.startswith(open_paths):
        return RedirectResponse("/login", 303)
    if user and user.must_change and not request.url.path.startswith(("/conta", "/sair", "/static")):
        return RedirectResponse("/conta?primeira=1", 303)   # palavra-passe temporária: tem de a mudar
    return await _maybe_english(request, await call_next(request))


async def _maybe_english(request: Request, response):
    """Modo inglês (só para gravar a revisão da app na Meta): traduz as páginas HTML deste navegador."""
    if request.cookies.get("ui_lang") != "en" or "text/html" not in response.headers.get("content-type", ""):
        return response
    from .i18n_en import translate
    body = b"".join([chunk async for chunk in response.body_iterator])
    html = translate(body.decode("utf-8", errors="replace"))
    headers = {k: v for k, v in response.headers.items() if k.lower() not in ("content-length", "content-encoding")}
    return HTMLResponse(html, status_code=response.status_code, headers=headers)


@app.get("/idioma")
def ui_language(request: Request, l: str = "pt"):
    """/idioma?l=en liga o modo inglês neste navegador (para gravar os vídeos da Meta); /idioma?l=pt desliga."""
    back = request.headers.get("referer") or "/mensagens"
    if not back.startswith(_base_url(request)) and not back.startswith("/"):
        back = "/mensagens"
    r = RedirectResponse(back, 303)
    if l == "en":
        r.set_cookie("ui_lang", "en", max_age=7 * 86400, samesite="lax",
                     secure=os.environ.get("DASHBOARD_HTTPS", "") == "1")
    else:
        r.delete_cookie("ui_lang")
    return r


# Limite de pedidos tratados ao mesmo tempo (02/12/2026: ~110 pedidos simultâneos deixaram o dashboard sem
# responder). Os que passam do limite esperam a sua vez; se esperarem demasiado, recebem «ocupado» (503) em vez de
# deitar o processo abaixo. Os ficheiros estáticos não contam.
import asyncio as _asyncio

_BUSY: dict = {"sem": None}


def _busy_limit() -> int:
    try:
        return max(1, int(os.environ.get("WEB_MAX_PEDIDOS", "12")))
    except ValueError:
        return 12


class _Limiter:
    """Middleware ASGI simples (sem BaseHTTPMiddleware): um pedido cancelado (o cliente fechou a ligação) liberta
    sempre a sua vez no `finally`, e nunca deixa respostas por enviar a meio."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http" or scope.get("path", "").startswith("/static"):
            return await self.app(scope, receive, send)
        loop = _asyncio.get_running_loop()
        if _BUSY["sem"] is None or _BUSY.get("loop") is not loop:
            _BUSY.update(sem=_asyncio.Semaphore(_busy_limit()), loop=loop, per={})
        sem = _BUSY["sem"]
        # por sessão (ou endereço): uma só pessoa/separador não ocupa o dashboard todo
        from http.cookies import SimpleCookie
        cookie = SimpleCookie()
        try:
            cookie.load(dict(scope.get("headers") or []).get(b"cookie", b"").decode("latin-1"))
        except Exception:  # noqa: BLE001
            pass
        key = cookie["cs"].value if "cs" in cookie else ((scope.get("client") or ("?",))[0])
        per = _BUSY.setdefault("per", {})
        if key not in per:
            if len(per) > 500:
                per.clear()
            per[key] = _asyncio.Semaphore(max(1, int(os.environ.get("WEB_MAX_POR_SESSAO", "4") or 4)))
        mine = per[key]
        wait = float(os.environ.get("WEB_ESPERA_SEGUNDOS", "20"))
        try:
            await _asyncio.wait_for(mine.acquire(), timeout=wait)
        except _asyncio.TimeoutError:
            return await _busy_page()(scope, receive, send)
        try:
            try:
                await _asyncio.wait_for(sem.acquire(), timeout=wait)
            except _asyncio.TimeoutError:
                return await _busy_page()(scope, receive, send)
            try:
                await self.app(scope, receive, send)
            finally:
                sem.release()
        finally:
            mine.release()


def _busy_page():
    return HTMLResponse("<!doctype html><meta charset='utf-8'><title>Carretos Studio</title>"
                        "<p style='font-family:sans-serif;padding:24px'>O Carretos Studio está ocupado neste momento. "
                        "Tente outra vez daqui a alguns segundos.</p>", status_code=503,
                        headers={"Retry-After": "10"})


app.add_middleware(_Limiter)


# Ferramenta interna: fora dos motores de pesquisa (12/12/2026 — a página de login apareceu na Pesquisa Google).
# FASE 1 (atual, decisão do David a 12/12/2026): o rastreio fica PERMITIDO («Disallow:» vazio), para o Googlebot
# voltar a ler as páginas, ver o noindex (meta + X-Robots-Tag) e retirá-las dos resultados.
# FASE 2 (só depois de o David confirmar na Search Console que o URL saiu): mudar para
#   "User-agent: *\nDisallow: /\n"
# mantendo o noindex. Nessa altura, deixar os leitores da Meta/LinkedIn ir buscar /publico/ (média das publicações).
ROBOTS_TXT = (
    "User-agent: *\n"
    "Disallow:\n"
)
NOINDEX = "noindex, nofollow"
_NOINDEX_META = b'<meta name="robots" content="noindex, nofollow">'


class _NoIndex:
    """Respostas HTML: cabeçalho «X-Robots-Tag: noindex, nofollow» e meta robots no <head> (quando a página ainda
    não a tem). Middleware ASGI simples: só toca nas respostas text/html; o resto passa tal e qual."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)
        state: dict = {"html": False, "start": None, "body": []}

        async def wrapped(message):
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"x-robots-tag"]
                ctype = next((v for k, v in headers if k.lower() == b"content-type"), b"")
                if ctype.lower().startswith(b"text/html"):
                    headers.append((b"x-robots-tag", NOINDEX.encode()))
                    if not any(k.lower() == b"permissions-policy" for k, _ in headers):
                        # Ditado por voz: o microfone fica explicitamente autorizado para o próprio Studio
                        # (e só para ele), para nenhum proxy/predefinição o bloquear.
                        headers.append((b"permissions-policy", b"microphone=(self)"))
                    state["html"] = True
                    state["start"] = {**message, "headers": headers}
                    return                                   # envia-se com o corpo (o tamanho pode mudar)
                return await send({**message, "headers": headers})
            if message["type"] == "http.response.body" and state["html"]:
                state["body"].append(message.get("body", b""))
                if message.get("more_body"):
                    return
                body = b"".join(state["body"])
                if b'name="robots"' not in body and b"name=robots" not in body:
                    body = _inject_meta(body)
                start = state["start"]
                start["headers"] = [(k, v) for k, v in start["headers"] if k.lower() != b"content-length"]
                start["headers"].append((b"content-length", str(len(body)).encode()))
                await send(start)
                return await send({"type": "http.response.body", "body": body, "more_body": False})
            return await send(message)

        return await self.app(scope, receive, wrapped)


def _inject_meta(body: bytes) -> bytes:
    low = body[:4096].lower()
    i = low.find(b"<head")
    if i >= 0:
        j = low.find(b">", i)
        if j >= 0:
            return body[:j + 1] + _NOINDEX_META + body[j + 1:]
    i = low.find(b"<meta charset")                          # páginas curtas sem <head> explícito
    if i >= 0:
        j = low.find(b">", i)
        if j >= 0:
            return body[:j + 1] + _NOINDEX_META + body[j + 1:]
    if low.startswith(b"<!doctype"):
        j = low.find(b">")
        return body[:j + 1] + _NOINDEX_META + body[j + 1:]
    return _NOINDEX_META + body


app.add_middleware(_NoIndex)                                # o mais exterior: apanha também as páginas «ocupado»


def _forbidden(msg: str = "Não tens permissão para isto.") -> HTMLResponse:
    return HTMLResponse(f"<body style='background:#fff;color:#1D1D1F;font-family:sans-serif;padding:24px'>"
                        f"<h3>{msg}</h3><a style='color:#6366F1' href='/'>Voltar</a></body>", 403)


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, erro: str = ""):
    return tpl.TemplateResponse(request, "login.html", {"erro": erro})


@app.post("/login")
def login(username: str = Form("david"), password: str = Form(...)):
    ident = username.strip()
    if "@" in ident:  # também se pode entrar com o email
        uid = users.find_by_email(ident)
        u = users.load(uid) if uid else None
        ident = u.username if u else ident
    user = users.authenticate(ident, password)
    if not user:
        return RedirectResponse("/login?erro=1", 303)
    r = RedirectResponse("/", 303)
    _set_session(r, user.id)
    return r


# ------------------------------------------------------------------ esqueci-me da palavra-passe
def _base_url(request: Request) -> str:
    f = ROOT / "ENDERECO_DASHBOARD.txt"
    if f.exists() and f.read_text().strip():
        return f.read_text().strip().rstrip("/")
    return str(request.base_url).rstrip("/")


@app.get("/recuperar", response_class=HTMLResponse)
def forgot_page(request: Request, enviado: str = ""):
    return tpl.TemplateResponse(request, "forgot.html", {"enviado": enviado, "email_ok": mailer.configured()})


@app.post("/recuperar")
def forgot(request: Request, email: str = Form(...)):
    uid = users.find_by_email(email)
    if uid and mailer.configured():
        token = users.create_reset_token(uid)
        link = f"{_base_url(request)}/repor?codigo={token}"
        try:
            mailer.send(users.normalize_email(email), "Repor a palavra-passe",
                        f"Olá,\n\nPediste para repor a palavra-passe do dashboard das redes sociais.\n"
                        f"Abre este link (válido durante {users.RESET_MINUTES} minutos, uso único):\n\n{link}\n\n"
                        f"Se não foste tu, ignora este email.")
        except Exception:  # noqa: BLE001 — não revela se o email existe
            pass
    # resposta sempre igual: não revela se o email está registado
    return RedirectResponse("/recuperar?enviado=1", 303)


@app.get("/repor", response_class=HTMLResponse)
def reset_page(request: Request, codigo: str = "", erro: str = ""):
    valido = bool(users.reset_user_for(codigo))
    return tpl.TemplateResponse(request, "reset.html", {"codigo": codigo, "valido": valido, "erro": erro})


@app.post("/repor")
def reset(codigo: str = Form(...), nova: str = Form(...), confirmar: str = Form(...)):
    if nova != confirmar or len(nova) < 8:
        return RedirectResponse(f"/repor?codigo={codigo}&erro=1", 303)
    if not users.use_reset_token(codigo, nova):
        return RedirectResponse("/repor?erro=2", 303)
    return RedirectResponse("/login?reposta=1", 303)


@app.get("/sair")
def logout():
    r = RedirectResponse("/login", 303)
    r.delete_cookie("cs")
    return r


# ------------------------------------------------------------------ helpers
def _post_view(conn, r) -> dict:
    p = dict(r)
    ids = json.loads(p.get("media_ids") or "[]")
    p["media"] = [{"id": i, "video": path.lower().endswith((".mp4", ".mov"))}
                  for i, path in zip(ids, media_paths(conn, ids))]
    from ..post_music import without_music
    p["sem_musica"] = without_music(conn, r)          # story de imagem / vídeo «sem música»: pergunta ao aprovar
    # origem das imagens/vídeos de stock (a Pixabay pede que se mostre a origem)
    sources: list[dict] = []
    if ids:
        for m in conn.execute(f"SELECT meta FROM media WHERE id IN ({','.join('?' * len(ids))})", ids):
            for src in (json.loads(m["meta"] or "{}").get("stock") or []):
                if src and src not in sources:
                    sources.append(src)
    p["stock_sources"] = sources
    # tipo de publicação (o escolhido) e verificação de tamanho/ecrã para a rede (media/formats.py)
    from ..media.formats import KINDS, check, kind_of, kinds_for
    acc_obj = accounts().get(p["account_id"])
    platform = acc_obj.platform if acc_obj else ""
    paths = media_paths(conn, ids)
    p["fmt"] = check(platform, p.get("format"), paths)
    p["type"] = kind_of(p.get("format"))
    p["types"] = kinds_for(platform) or {p["type"]: KINDS.get(p["type"], p["type"])}
    items = p["fmt"].items
    # a etiqueta segue o TIPO escolhido; ✕ quando o conteúdo não bate certo com o tipo/rede
    n = len(p["media"])
    bad = " ✕" if p["fmt"].problems else ""
    if p["type"] == "video":
        secs = next((i.seconds for i in items if i.video), 0)
        p["kind"] = ("video", (f"🎬 Vídeo · {int(secs // 60)}:{int(secs % 60):02d}" if secs else "🎬 Vídeo") + bad)
    elif p["type"] == "carousel":
        p["kind"] = ("carousel", f"📷 Carrossel · {n} {'imagem' if n == 1 else 'imagens'}{bad}")
    elif p["type"] == "text":
        p["kind"] = ("none", "Só texto" + bad)
    elif p["type"] == "story":
        p["kind"] = ("image", f"📱 Story 9:16 · sem legenda{bad}")
    else:
        p["kind"] = ("image", f"📷 Imagem{bad}")
    if not n and p["type"] != "text":
        p["kind"] = (p["kind"][0], p["kind"][1].split(" ·")[0].replace(" ✕", "") + " · sem ficheiro ✕")
    p["is_video"] = p["type"] == "video"
    import re as _re
    p["placeholders"] = _re.findall(r"\[PREENCHER[^\]]*\]?", p.get("caption") or "")
    from ..content.guard import found_terms
    p["forbidden"] = [w for _, w in found_terms(p["account_id"], p.get("caption") or "")]
    from .. import linkcard
    p["card_problems"] = linkcard.text_problems(p, platform)       # palavras proibidas no título/descrição do cartão
    p["card_warn"] = linkcard.warnings(p, platform)
    from ..media.formats import spec_for
    p["carousel_max"] = spec_for(platform, "carousel").get("count", (2, 10))[1]
    p["account"] = accounts().get(p["account_id"])
    p["group"] = group_of(p["account_id"])
    p["when"] = datetime.fromisoformat(p["scheduled_at"][:19]) if p.get("scheduled_at") else None
    p["tags"] = " ".join(json.loads(p.get("hashtags") or "[]"))
    return p


def _group_posts(posts: list[dict]) -> list[tuple[dict, list[dict]]]:
    """[(grupo, publicações)] pela ordem dos grupos; grupos sem publicações são omitidos."""
    return [(g, [p for p in posts if p["group"]["id"] == g["id"]]) for g in groups()
            if any(p["group"]["id"] == g["id"] for p in posts)]


def _pending_count(user) -> int:
    """Rascunhos à espera de aprovação que a pessoa vê (o número do separador «Pendentes»)."""
    try:
        where, params = _visible_clause(user)
        with connect() as conn:
            return conn.execute(f"SELECT COUNT(*) FROM posts WHERE status='draft' AND {where}", params).fetchone()[0]
    except Exception:  # noqa: BLE001
        return 0


def _visible_clause(user: users.User) -> tuple[str, list]:
    acc = user.visible_accounts
    if user.is_admin:
        return "1=1", []
    if not acc:
        return "0=1", []
    return f"account_id IN ({','.join('?' * len(acc))})", acc


# ------------------------------------------------------------------ páginas
@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    me = request.state.user
    if request.query_params.get("perfil") == "1" and getattr(me, "is_owner", False):   # diagnóstico de lentidão
        import cProfile
        import io
        import pstats
        prof = cProfile.Profile()
        prof.enable()
        _home(request)
        prof.disable()
        out = io.StringIO()
        pstats.Stats(prof, stream=out).sort_stats("cumulative").print_stats(45)
        return PlainTextResponse(out.getvalue()[-12000:])
    return _home(request)


def _home(request: Request):
    from ..analytics.analyzer import summary_cached as summary
    me = request.state.user
    if me.team_mode:                       # espaço da equipa (Fase 1): o ecrã principal é «Publicar»
        return RedirectResponse("/publicar", 303)
    where, params = _visible_clause(me)
    with connect() as conn:
        report = []
        for a in me.visible_accounts:
            r = summary(conn, a, 30)
            if not r.get("posts"):                 # sem publicações nos últimos 30 dias: mostra o último ano
                r = {**summary(conn, a, 365), "period": "último ano"}
            report.append(r)
        report_groups = [(g, [r for r in report if accounts()[r["account_id"]].group == g["id"]]) for g in groups()]
        report_groups = [(g, rs) for g, rs in report_groups if rs]
        drafts = conn.execute(f"SELECT account_id FROM posts WHERE status='draft' AND {where}", params).fetchall()
        drafts_n = sum(1 for d in drafts if me.can_approve(d["account_id"]))
        nxt = [_post_view(conn, r) for r in conn.execute(
            f"SELECT * FROM posts WHERE scheduled_at >= ? AND status IN ('approved','draft') AND {where} "
            f"ORDER BY scheduled_at LIMIT 12", [datetime.now().isoformat(), *params])]
        running = conn.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running')").fetchone()[0]
        from ..analytics.connectors import FETCHERS
        compare, no_api = [], []
        for r in report:
            if accounts()[r["account_id"]].platform not in FETCHERS:     # ex.: perfil pessoal do Facebook
                no_api.append(r["account_id"])
                continue
            if r.get("followers") is None:
                f = conn.execute("SELECT followers FROM account_stats WHERE account_id=? ORDER BY day DESC LIMIT 1",
                                 (r["account_id"],)).fetchone()
                r["followers"] = f["followers"] if f else None
            if accounts()[r["account_id"]].platform == "youtube":       # totais do canal (YouTube Analytics, 30 dias)
                from .. import youtube_metrics as _ytm
                r = _ytm.compare_row(r["account_id"], r)
            compare.append(r)
    from ..analytics.analyzer import sync_status
    from .. import youtube_metrics as ytm
    yt_blocks = [{"acc": accounts()[a], "st": ytm.state(a), "reconnect": _yt_reconnect(a)}
                 for a in me.visible_accounts if accounts()[a].platform == "youtube" and accounts()[a].has_credentials]
    return _render(request, "home.html", {"yt_blocks": yt_blocks, "yt_min": ytm.fmt_minutes, "yt_sec": ytm.fmt_seconds,
                                          "report_groups": report_groups, "drafts": drafts_n, "compare": compare, "no_api_profile": any(accounts()[i].platform == "facebook_profile" for i in no_api),
                                          "mstatus": sync_status(), "next_groups": _group_posts(nxt),
                                          "running": running, "page": "home"})


@app.post("/metricas/atualizar/{acc_id}")
def metrics_refresh(request: Request, acc_id: str):
    """«Atualizar agora»: recolhe as métricas só desta conta (lê as redes; não publica nada)."""
    from urllib.parse import quote
    from ..analytics.analyzer import sync
    me = request.state.user
    if acc_id not in accounts() or not me.can_see(acc_id):
        return _forbidden()
    with connect() as conn:
        st = sync(conn, [acc_id]).get(acc_id, "")
    return RedirectResponse(f"/?metricas={quote(accounts()[acc_id].name + ': ' + st[:200])}#metricas", 303)


@app.get("/calendario", response_class=HTMLResponse)
def calendar_page(request: Request, mes: str = "", grupo: str = ""):
    me = request.state.user
    where, params = _visible_clause(me)
    first = date.fromisoformat(mes + "-01") if mes else date.today().replace(day=1)
    weeks = cal.Calendar(firstweekday=0).monthdatescalendar(first.year, first.month)
    start, end = weeks[0][0], weeks[-1][-1] + timedelta(1)
    with connect() as conn:
        rows = [_post_view(conn, r) for r in conn.execute(
            f"SELECT * FROM posts WHERE substr(scheduled_at,1,10) >= ? AND substr(scheduled_at,1,10) < ? "
            f"AND status NOT IN ('rejected','withdrawn') AND {where} ORDER BY scheduled_at", [start.isoformat(), end.isoformat(), *params])]
    if grupo:
        rows = [p for p in rows if p["group"]["id"] == grupo]
    by_day: dict[str, list] = {}
    for p in rows:
        by_day.setdefault(p["scheduled_at"][:10], []).append(p)
    prev_m = (first - timedelta(1)).strftime("%Y-%m")
    next_m = (first + timedelta(32)).replace(day=1).strftime("%Y-%m")
    meses = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro",
             "outubro", "novembro", "dezembro"]
    from .. import style
    grelhas = []
    with connect() as conn:                 # «Escuro premium»: pré-visualização da grelha do Instagram pessoal
        for a in style.dark_accounts():
            acc_o = accounts()[a]
            if acc_o.platform == "instagram" and me.can_see(a) and (not grupo or acc_o.group == grupo):
                grelhas.append({"acc": acc_o, "g": style.grid_preview(conn, a)})
    return _render(request, "calendar.html", {
        "grelhas": grelhas,
        "weeks": weeks, "by_day": by_day, "first": first, "today": date.today(), "prev_m": prev_m,
        "next_m": next_m, "titulo": f"{meses[first.month - 1].capitalize()} {first.year}", "page": "cal",
        "grupo": grupo, "mes": first.strftime("%Y-%m"),
        "grupos_visiveis": [g for g in groups() if any(accounts()[a].group == g["id"] for a in me.visible_accounts)]})


@app.get("/aprovar", response_class=HTMLResponse)
def approve_page(request: Request):
    me = request.state.user
    where, params = _visible_clause(me)
    with connect() as conn:
        rows = [_post_view(conn, r) for r in conn.execute(
            f"SELECT * FROM posts WHERE status='draft' AND {where} ORDER BY scheduled_at IS NULL, scheduled_at", params)]
        from ..scheduler import _story_text, past_date, test_marker
        for r in rows:                       # sem data: hora sugerida (público ativo + envolvimento) já no campo
            r.update(_suggestion(conn, r))
            r["teste"] = test_marker(r.get("title") or "", r.get("caption") or "", _story_text(r))
            r["atrasada"] = past_date(r)
    return _render(request, "approve.html", {"posts": rows, "post_groups": _group_posts(rows), "page": "approve",
                                             "can_delete": _can_delete(me), "music_opts": _music_opts(rows),
                                             "n_sem_musica": sum(1 for r in rows if r["sem_musica"]),
                                             "msg": request.query_params.get("msg", "")})


def _now_local() -> str:
    """Agora, em hora de Lisboa (AAAA-MM-DDTHH:MM), para «⚡ Publicar agora»: o agendador publica no minuto seguinte."""
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo("Europe/Lisbon")).strftime("%Y-%m-%dT%H:%M")


def _suggestion(conn, p: dict) -> dict:
    """{"sug_when": "AAAA-MM-DDTHH:MM", "sug_porque": "…"} para uma publicação sem data (vazio se já tem)."""
    if p.get("scheduled_at"):
        return {}
    from ..content.planner import slot_reason, suggested_slot
    try:
        s = suggested_slot(conn, p["id"], p["account_id"])
    except Exception:  # noqa: BLE001
        s = None
    return {"sug_when": s[:16], "sug_porque": slot_reason(conn, p["account_id"], s)} if s else {}


def _music_opts(rows: list[dict]) -> list[dict]:
    """Faixas para a escolha «🎵 Música» dos cartões sem música (só se houver algum: ler a biblioteca custa)."""
    if not any(r.get("sem_musica") for r in rows):
        return []
    from ..media import music_library as ml
    try:
        return ml.options("", 0)
    except Exception:  # noqa: BLE001
        return []


@app.post("/aprovar/todas")
async def approve_all(request: Request):
    """Aprova de uma vez as publicações «Para aprovar» (de um grupo/marca, ou todas) que a pessoa pode aprovar e
    que estão prontas. As que têm problemas (formato, [PREENCHER], palavras proibidas…) ficam e são indicadas."""
    from urllib.parse import quote
    from ..scheduler import approval_problems
    me = request.state.user
    form = await request.form()
    grupo = str(form.get("grupo", ""))
    ids = {int(x) for x in form.getlist("ids") if str(x).isdigit()}       # «Aprovar as selecionadas»
    if form.get("so_selecionadas") and not ids:
        from urllib.parse import quote as _q
        return RedirectResponse("/aprovar?msg=" + _q("Selecione pelo menos uma publicação (as caixas ☐)."), 303)
    where, params = _visible_clause(me)
    done, blocked = [], []
    confirmado = str(form.get("confirmado", "")) == "1"
    with connect() as conn:
        rows = conn.execute(f"SELECT * FROM posts WHERE status='draft' AND {where}", params).fetchall()
        chosen = []
        for r in rows:
            acc = accounts().get(r["account_id"])
            if not acc or not me.can_approve(acc.id) or (grupo and acc.group != grupo) or (ids and r["id"] not in ids):
                continue
            chosen.append((r, acc, approval_problems(conn, r)))
        if not confirmado:
            # 16/12/2026 (teste do Muse): antes de aprovar em bloco, um resumo com rede, data e o que fica de fora
            return _render(request, "aprovar_confirmar.html", {
                "page": "approve", "grupo": grupo, "ids": sorted(ids), "so_selecionadas": bool(form.get("so_selecionadas")),
                "ok": [_confirm_row(r, a, []) for r, a, p in chosen if not p],
                "fora": [_confirm_row(r, a, p) for r, a, p in chosen if p]})
        for r, acc, problems in chosen:
            if problems:
                update_post(conn, r["id"], error="; ".join(problems))
                blocked.append(r["id"])
            else:
                update_post(conn, r["id"], _by=me.id, status="approved", error=None, approved_by=me.id,
                            _note="aprovada em «Aprovar todas»")
                done.append(r["id"])
    msg = f"✓ Aprovadas {len(done)} publicação(ões)." + (
        f" Ficaram {len(blocked)} por aprovar porque têm problemas a corrigir: " + ", ".join(f"#{i}" for i in blocked)
        if blocked else "")
    return RedirectResponse("/aprovar?msg=" + quote(msg), 303)


def _confirm_row(r, acc, problems: list[str]) -> dict:
    """Uma linha do resumo de «Aprovar todas»: número, rede/conta, data, título e motivos para ficar de fora."""
    from ..scheduler import parse_dt
    when = ""
    if r["scheduled_at"]:
        try:
            when = parse_dt(r["scheduled_at"]).strftime("%d/%m %H:%M")
        except ValueError:
            when = r["scheduled_at"][:16]
    return {"id": r["id"], "conta": acc.name, "platform": acc.platform, "quando": when or "sem data",
            "titulo": (r["title"] or r["caption"] or "")[:70], "problemas": problems,
            "teste": any("teste" in p for p in problems), "atrasada": any(p.startswith("data no passado") for p in problems)}


def _can_delete(me) -> bool:
    """«Apagar de vez»: só o dono (o David), fora do modo equipa."""
    return bool(me and getattr(me, "is_owner", False) and me.is_admin and not getattr(me, "team_mode", False))


def _apagaveis() -> set[str]:
    from ..apagar import APAGAVEIS
    return set(APAGAVEIS)


def _delete_msg(res: dict) -> str:
    msg = f"🗑 Apagadas de vez: {len(res['apagadas'])}" + (
        " (" + ", ".join(f"#{i}" for i in res["apagadas"]) + ")" if res["apagadas"] else "") + "."
    if res["nao"]:
        msg += " Não apagadas: " + "; ".join(f"#{i} ({m})" for i, m in res["nao"]) + "."
    return msg


@app.post("/post/{pid}/apagar")
def post_delete(request: Request, pid: int):
    """Apaga DE VEZ uma publicação nunca publicada (só o dono; cópia de segurança da base de dados antes)."""
    from urllib.parse import quote
    from ..apagar import delete_posts
    me = request.state.user
    if not _can_delete(me):
        return _forbidden("Só o dono pode apagar publicações de vez.")
    res = delete_posts([pid])
    if not res["apagadas"]:
        return RedirectResponse(f"/post/{pid}?falha=" + quote(_delete_msg(res)), 303)
    return RedirectResponse("/aprovar?msg=" + quote(_delete_msg(res)), 303)


@app.post("/aprovar/apagar")
async def approve_delete(request: Request):
    """«Apagar de vez as selecionadas» em «Para aprovar» (só o dono; as mesmas regras)."""
    from urllib.parse import quote
    from ..apagar import delete_posts
    me = request.state.user
    if not _can_delete(me):
        return _forbidden("Só o dono pode apagar publicações de vez.")
    form = await request.form()
    ids = sorted({int(x) for x in form.getlist("ids") if str(x).isdigit()})
    if not ids:
        return RedirectResponse("/aprovar?msg=" + quote("Selecione pelo menos uma publicação (as caixas ☐)."), 303)
    return RedirectResponse("/aprovar?msg=" + quote(_delete_msg(delete_posts(ids))), 303)


def _li_preview(p: dict) -> dict | None:
    """Pré-visualização ao estilo do LinkedIn (só contas LinkedIn). Sem publicar nada."""
    import re as _re2
    a = p.get("account")
    if not a or a.platform not in ("linkedin_member", "linkedin_org"):
        return None
    from . import linkpreview
    from .. import linkedin_connect as lc
    from ..scheduler import caption_with_tags
    text = caption_with_tags(p)                         # o texto que vai mesmo para o LinkedIn (legenda + hashtags)
    org = a.platform == "linkedin_org"
    name = (lc.saved().get("name") if not org else "") or _re2.sub(r"\s*\([^)]*\)\s*$", "", a.name)
    from .. import linkcard
    link = linkpreview.first_url(text)
    card = linkcard.for_post(p, a.platform)
    shown = linkpreview.li_display(text)                # parágrafos como no LinkedIn real
    return {"name": name, "org": org, "text": shown, "short": linkpreview.li_collapsed(text),
            "html": linkpreview.li_html(shown),
            "sub": "" if org else os.environ.get("LINKEDIN_HEADLINE", "").strip(),
            "link": link, "card": bool(card), "c": card or {}, "chars": len(text),
            "ov": linkcard.overrides(p)}


@app.get("/post/{pid}/link-preview")
def post_link_preview(request: Request, pid: int):
    """Dados da pré-visualização do LinkedIn lidos de fora: cartão do link (só sem imagem) e seguidores da página."""
    me = request.state.user
    with connect() as conn:
        p = _post_view(conn, get_post(conn, pid))
    if not me.can_see(p["account_id"]):
        return JSONResponse({}, status_code=403)
    li = _li_preview(p)
    if not li:
        return JSONResponse({})
    from . import linkpreview
    out: dict = {"card": None, "sub": ""}
    if li["card"] and li["c"].get("mode") == "auto":
        fresh = request.query_params.get("fresh") == "1" and me.can_create(p["account_id"])
        out["card"] = {k: v for k, v in linkpreview.preview(li["link"], fresh=fresh).items() if not k.startswith("_")}
    if li["org"]:
        from .. import linkedin_connect as lc
        n = lc.followers(p["account"])
        out["sub"] = f"{n:,} seguidores".replace(",", ".") if n is not None else ""     # como o LinkedIn: 1.517
    return JSONResponse(out)


import threading as _threading
_SAMPLE_LOCK = _threading.Lock()


def _read_card_image(f: UploadFile | None) -> tuple[bytes, str] | None:
    """Imagem do cartão do link: PNG, JPG ou GIF até 5 MB (formatos aceites pelo LinkedIn)."""
    if not f or not f.filename:
        return None
    data = f.file.read(5 * 1024 * 1024 + 1)
    if len(data) > 5 * 1024 * 1024:
        raise ValueError("a imagem tem mais de 5 MB")
    ext = ".png" if data[:8] == b"\x89PNG\r\n\x1a\n" else ".jpg" if data[:3] == b"\xff\xd8\xff" else \
        ".gif" if data[:4] == b"GIF8" else ""
    if not ext:
        raise ValueError("a imagem tem de ser PNG, JPG ou GIF (o LinkedIn não aceita SVG nem WebP)")
    return data, ext


@app.get("/post/{pid}/cartao.png")
def post_card_image(request: Request, pid: int):
    from .. import linkcard
    me = request.state.user
    with connect() as conn:
        row = get_post(conn, pid)
    if not me.can_see(row["account_id"]):
        return _forbidden()
    acc = accounts().get(row["account_id"])
    card = linkcard.for_post(row, acc.platform if acc else "")
    if not card or not card.get("image"):
        return PlainTextResponse("sem imagem", status_code=404)
    return FileResponse(card["image"], headers={"Cache-Control": "no-store"})


@app.post("/post/{pid}/cartao")
def post_card_save(request: Request, pid: int, titulo: str = Form(""), descricao: str = Form(""),
                   repor: str = Form(""), imagem: UploadFile | None = File(None)):
    """Título, descrição e imagem do cartão do link deste rascunho (LinkedIn só texto + link)."""
    from urllib.parse import quote
    from .. import linkcard
    me = request.state.user
    with connect() as conn:
        row = get_post(conn, pid)
        if not me.can_create(row["account_id"]):
            return _forbidden("Nesta conta só tens acesso para ver.")
        extra = json.loads(row["script"] or "{}")
        if repor:
            extra.pop("link_card", None)
            old = linkcard.post_image(pid)
            if old:
                old.unlink()
        else:
            try:
                img = _read_card_image(imagem)
            except ValueError as exc:
                return RedirectResponse(f"/post/{pid}?falha=" + quote(f"Cartão do link: {exc}"), 303)
            extra["link_card"] = {"title": titulo.strip()[:200], "description": descricao.strip()[:300]}
            if img:
                old = linkcard.post_image(pid)
                if old:
                    old.unlink()
                linkcard.post_image_dir().mkdir(parents=True, exist_ok=True)
                (linkcard.post_image_dir() / f"{pid}{img[1]}").write_bytes(img[0])
        update_post(conn, pid, _by=me.id, script=json.dumps(extra, ensure_ascii=False))
    return RedirectResponse(f"/post/{pid}#li-post", 303)


@app.get("/configurar/registos", response_class=HTMLResponse)
def config_logs(request: Request, post: int = 0):
    """Falhas de publicação e últimas linhas do registo do agendador (sem tokens)."""
    from . import system
    from ..scheduler import failures
    me = _current_user(request)
    if not (me and me.is_admin):
        return _forbidden()
    from .. import inbox as _inbox
    return _render(request, "logs.html", {"fails": failures(post or None), "post": post, "avisos": _inbox.avisos_log(),
                                          "journal": system.agendador_log(filtro=f"#{post}" if post else "")})


@app.get("/configurar/marca/{theme}/exemplo.jpg")
def config_brand_sample(request: Request, theme: str):
    """Imagem de exemplo ("Imagem com frase") com o logótipo e a assinatura atuais da marca."""
    import hashlib
    import threading
    from ..config import set_theme
    from ..media import brand_assets, image_gen
    if not _current_user(request):
        return _forbidden()
    ident = brand_assets.get(theme)
    if not ident:
        return PlainTextResponse("marca desconhecida", status_code=404)
    logo = ident["logo"]
    key = hashlib.sha1(json.dumps([theme, str(logo), logo.stat().st_mtime if logo else 0, ident["signature"],
                                   ident.get("accent", "")])
                       .encode()).hexdigest()[:12]
    out = DATA_DIR / "marcas" / "exemplos" / f"{theme}-{key}.jpg"
    if not out.exists():
        with _SAMPLE_LOCK:
            set_theme(theme)
            try:
                image_gen.quote_card("Exemplo de frase: assim fica a imagem com o logótipo e a assinatura desta marca.",
                                     out, size=(1080, 1350))
            finally:
                set_theme(None)
    return FileResponse(out, headers={"Cache-Control": "no-store"})


@app.post("/configurar/marca/{theme}")
def config_brand_save(request: Request, theme: str, assinatura: str = Form(""), sem_logo: str = Form(""),
                      repor: str = Form(""), cor: str = Form(""), repor_cor: str = Form(""),
                      logo: UploadFile | None = File(None)):
    from urllib.parse import quote
    from ..media import brand_assets
    me = _current_user(request)
    if not (me and me.is_admin):
        return _forbidden()
    if theme not in brand_assets.BRANDS:
        return _forbidden("Marca desconhecida.")
    if repor:
        brand_assets.reset_logo(theme)
        return RedirectResponse(f"/configurar?marca=ok#marca-{theme}", 303)
    try:
        img = _read_card_image(logo)
    except ValueError as exc:
        return RedirectResponse(f"/configurar?marca=" + quote(str(exc)) + f"#marca-{theme}", 303)
    if img and img[1] == ".gif":
        return RedirectResponse(f"/configurar?marca=" + quote("o logótipo tem de ser PNG (de preferência com fundo transparente) ou JPG") + f"#marca-{theme}", 303)
    if img:
        brand_assets.save_logo(theme, *img)
    sig = assinatura.strip()[:60]
    if theme != "pessoal" and "carreto" in sig.lower() and "david" in sig.lower():
        return RedirectResponse(f"/configurar?marca=" + quote("o nome do David só pode aparecer nas contas pessoais") + f"#marca-{theme}", 303)
    import re as _re3
    extra = {}
    if repor_cor:
        extra["accent"] = ""
    elif _re3.fullmatch(r"#[0-9A-Fa-f]{6}", cor.strip()):
        extra["accent"] = cor.strip().upper()
    brand_assets.save(theme, signature=sig, no_logo=bool(sem_logo) and not img, **extra)
    return RedirectResponse(f"/configurar?marca=ok#marca-{theme}", 303)


@app.get("/configurar/cartao-link.png")
def config_card_image(request: Request):
    from .. import linkcard
    if not _current_user(request):
        return _forbidden()
    return FileResponse(linkcard.default_image(), headers={"Cache-Control": "no-store"})


@app.post("/configurar/cartao-link")
def config_card_save(request: Request, titulo: str = Form(""), descricao: str = Form(""), repor: str = Form(""),
                     imagem: UploadFile | None = File(None)):
    from urllib.parse import quote
    from .. import linkcard
    me = _current_user(request)
    if not (me and me.is_admin):
        return _forbidden()
    if repor:
        old = linkcard.custom_default_image()
        if old:
            old.unlink()
        return RedirectResponse("/configurar?cartao=ok#cartao-link", 303)
    try:
        img = _read_card_image(imagem)
    except ValueError as exc:
        return RedirectResponse("/configurar?cartao=" + quote(str(exc)) + "#cartao-link", 303)
    if img:
        old = linkcard.custom_default_image()
        if old:
            old.unlink()
        linkcard._cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
        (linkcard._cfg.DATA_DIR / f"link_card{img[1]}").write_bytes(img[0])
    linkcard.save_settings(title=titulo.strip()[:200], description=descricao.strip()[:300])
    return RedirectResponse("/configurar?cartao=ok#cartao-link", 303)


@app.get("/post/{pid}", response_class=HTMLResponse)
def post_page(request: Request, pid: int):
    me = request.state.user
    with connect() as conn:
        p = _post_view(conn, get_post(conn, pid))
        history = _history_view(conn, pid, p)
        suggested, sug_porque = None, ""
        if not p["when"] and p["status"] in ("idea", "draft"):
            from ..content.planner import suggested_slot
            try:
                s = suggested_slot(conn, pid, p["account_id"])
                suggested = datetime.fromisoformat(s[:19]) if s else None
                from ..content.planner import slot_reason
                sug_porque = slot_reason(conn, p["account_id"], s) if s else ""
            except Exception:  # noqa: BLE001
                suggested = None
    if not me.can_see(p["account_id"]):
        return _forbidden()
    extra = json.loads(p.get("script") or "{}")
    acc = p["account_id"]
    with connect() as conn:
        estilo = _style_panel(conn, p, extra)
    # o painel «⧉ Copiar para outras contas» só é calculado quando se abre (verifica o formato em cada conta e
    # procura a melhor hora: pesado demais para cada visita à página; 02/12/2026 deitou o dashboard abaixo)
    return _render(request, "post.html", {"p": p, "extra": extra, "li": _li_preview(p), "can_create": me.can_create(acc),
                                          "copy_ok": bool(me.creatable_accounts),
                                          "copied": request.query_params.get("copiada", ""),
                                          "can_approve": me.can_approve(acc), "history": history,
                                          "can_delete": _can_delete(me) and p["status"] in _apagaveis(),
                                          "suggested": suggested, "fix_hint": _fix_hint(p.get("error") or ""),
                                          "approve_error": request.query_params.get("erro") == "aprovar",
                                          "estilo": estilo, "music_opts": _music_opts([p]), "sug_porque": sug_porque})


def _style_media(conn, p: dict) -> list[str]:
    """Ficheiros a verificar: a capa (vídeos) e as imagens; um vídeo sem capa entra pelo próprio vídeo."""
    ids = json.loads(p.get("media_ids") or "[]")
    paths = media_paths(conn, ([p["cover_id"]] if p.get("cover_id") else []) + ids)
    imgs = [x for x in paths if Path(x).suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")]
    return imgs[:10] or paths[:1]


def _style_panel(conn, p: dict, extra: dict) -> dict:
    """«Escuro premium»: regras da legenda e da imagem + grelha (contas do estilo); aviso nas colaborações em que
    outra conta do Instagram convida @davidcarretos e a imagem não segue o estilo."""
    from .. import style
    out: dict = {}
    acc_id = p["account_id"]
    acc = accounts().get(acc_id)
    try:
        if style.is_dark(acc_id):
            tags = json.loads(p.get("hashtags") or "[]") if isinstance(p.get("hashtags"), str) else (p.get("hashtags") or [])
            warn = style.caption_issues(p.get("caption") or "", tags)
            for path in _style_media(conn, p):
                warn += [f"{Path(path).name}: {w}" for w in style.check_image(path)]
            out.update(dark=True, label=style.LABEL, avisos=warn, grelha_tema=style.GRID_LABELS.get(extra.get("grelha", ""), ""),
                       grelha=style.grid_preview(conn, acc_id, current=p["id"]) if acc and acc.platform == "instagram" else None)
        elif acc and acc.platform == "instagram":
            david = [a for a in style.dark_accounts() if accounts()[a].platform == "instagram"]
            handle = accounts()[david[0]].handle.lstrip("@") if david else ""
            colab = [str(c).lstrip("@") for c in (extra.get("colaboradores") or [])]
            out.update(colab_handle=handle, colab=colab)
            if handle and handle.lower() in [c.lower() for c in colab]:
                warn = []
                for path in _style_media(conn, p):
                    warn += [f"{Path(path).name}: {w}" for w in style.check_image(path)]
                out["colab_avisos"] = warn
    except Exception as exc:  # noqa: BLE001 — a página abre sempre, mesmo que a verificação falhe
        out["erro"] = str(exc)[:200]
    return out


@app.post("/post/{pid}/colaborador")
async def post_collaborator(request: Request, pid: int):
    """Convidar (ou deixar de convidar) @davidcarretos como colaborador numa publicação do Instagram de outra conta.
    Só guarda a escolha na publicação: nada é aprovado nem publicado."""
    from .. import style
    me = request.state.user
    form = await request.form()
    with connect() as conn:
        row = get_post(conn, pid)
        if not me.can_create(row["account_id"]):
            return _forbidden()
        acc = accounts().get(row["account_id"])
        if not acc or acc.platform != "instagram" or style.is_dark(row["account_id"]):
            return RedirectResponse(f"/post/{pid}", 303)
        extra = json.loads(row["script"] or "{}")
        david = [a for a in style.dark_accounts() if accounts()[a].platform == "instagram"]
        handle = accounts()[david[0]].handle.lstrip("@") if david else ""
        colab = [c for c in (extra.get("colaboradores") or []) if str(c).lstrip("@").lower() != handle.lower()]
        if str(form.get("convidar")) == "1" and handle:
            colab.append(handle)
        extra["colaboradores"] = colab
        update_post(conn, pid, script=json.dumps(extra, ensure_ascii=False))
    return RedirectResponse(f"/post/{pid}#estilo", 303)


@app.get("/post/{pid}/copiar", response_class=HTMLResponse)
def post_copy_panel(request: Request, pid: int):
    """Conteúdo do painel «⧉ Copiar para outras contas» (carregado quando a pessoa o abre)."""
    from .. import multi
    me = request.state.user
    with connect() as conn:
        src = get_post(conn, pid)
        if not me.can_see(src["account_id"]):
            return _forbidden()
        opts = multi.copy_options(conn, src, me)
        p = dict(src)
    return _render(request, "_copy_panel.html", {"copy_opts": opts, "p": p})


@app.post("/post/{pid}/copiar")
async def post_copy(request: Request, pid: int):
    """«⧉ Copiar para outras contas»: uma publicação NOVA «Para aprovar» por conta escolhida (mesmo vídeo/imagens e
    mesma legenda). Nunca aprova nem publica; a original só ganha uma linha no histórico."""
    from urllib.parse import quote
    from .. import multi
    from ..scheduler import parse_dt
    me = request.state.user
    form = await request.form()
    chosen = [str(c) for c in form.getlist("contas")]
    adapt = {str(c) for c in form.getlist("adaptar")}
    with connect() as conn:
        src = get_post(conn, pid)
        if not me.can_see(src["account_id"]):
            return _forbidden()
        allowed = {a["id"]: a for g in multi.copy_options(conn, src, me) for a in g["accounts"] if a["ok"]}
        chosen = [c for c in chosen if c in allowed]
        if not chosen:
            return RedirectResponse(f"/post/{pid}?falha=" + quote("Escolha pelo menos uma conta para copiar.")
                                    + "#copiar", 303)
        targets = {}
        for c in chosen:
            when = str(form.get(f"quando_{c}", "")).strip() or allowed[c]["when"]
            try:
                targets[c] = parse_dt(when).isoformat()[:16] if when else ""
            except (TypeError, ValueError):
                targets[c] = allowed[c]["when"]
        made = multi.copy_post(conn, src, targets, me.id)
        for acc_id, new in made:
            if acc_id in adapt and (src["caption"] or "").strip():
                jobs.enqueue("adaptar-legenda", [str(new), "--de", src["account_id"]],
                             f"Adaptar legenda #{new}", user_id=me.id, conn=conn)
    ids = ",".join(str(n) for _, n in made)
    return RedirectResponse(f"/post/{pid}?copiada={ids}#copiar", 303)


HIST_FIELDS = {"status": "Estado", "media_ids": "Imagem/vídeo", "cover_id": "Capa", "format": "Tipo",
               "scheduled_at": "Data", "caption": "Legenda"}


def _fix_hint(error: str) -> str:
    """Frase de ajuda que corresponde aos problemas que impediram a aprovação."""
    e = error.lower()
    steps = []
    if "sem data" in e:
        steps.append('escolha a <a href="#quando" class="gold">data e hora</a>')
    if "preencher" in e:
        steps.append("complete a legenda (substitua os [PREENCHER…])")
    elif "sem legenda" in e:
        steps.append("escreva a legenda (ou peça-a à IA)")
    if "sem vídeo/imagem" in e:
        steps.append("acrescente a imagem/vídeo")
    if "não se usa" in e or "informação interna" in e:
        steps.append("retire da legenda o que não se pode publicar (ver o aviso por baixo da legenda)")
    if "formato:" in e:
        steps.append("corrija o formato (ver o painel \"Formato para publicar\")")
    if not steps:
        return ""
    text = steps[0] if len(steps) == 1 else ", ".join(steps[:-1]) + " e " + steps[-1]
    return text[0].upper() + text[1:] + ' e carregue outra vez em "Guardar e aprovar".'


def _describe_media_change(old: list, new: list) -> str:
    """Descrição legível de uma mudança de imagens quando não ficou nota (ex.: alterações antigas)."""
    parts = []
    removed = [i + 1 for i, m in enumerate(old) if m not in new]
    added = [i + 1 for i, m in enumerate(new) if m not in old]
    if removed:
        parts.append("Retirada" + ("s imagens " if len(removed) > 1 else " imagem ") + ", ".join(map(str, removed)))
    if added:
        parts.append("Acrescentada" + ("s imagens " if len(added) > 1 else " imagem ") + ", ".join(map(str, added)))
    if not parts and set(old) == set(new) and old != new:
        moved = [f"imagem {old.index(m) + 1} → posição {i + 1}" for i, m in enumerate(new) if old.index(m) != i]
        parts.append("Ordem alterada: " + ", ".join(moved))
    if not parts and old and new and len(old) == len(new):
        parts.append("Substituída(s) por nova versão")
    return "; ".join(parts)


def _history_view(conn, pid: int, p: dict) -> list[dict]:
    from ..db import post_history
    from ..media.formats import KINDS, kind_of
    out = []
    for h in post_history(conn, pid):
        def show(v, field=h["field"]):
            if v in (None, ""):
                return "—"
            if field == "status":
                return STATUS.get(v, (v,))[0]
            if field == "media_ids":
                n = len(json.loads(v or "[]"))
                return "nenhum" if not n else f"{n} imagem/vídeo" if n == 1 else f"{n} imagens/vídeos"
            if field == "format":
                return KINDS.get(kind_of(v), v)
            if field == "scheduled_at":
                return v[:16].replace("T", " ")
            if field == "caption":
                return (v[:60] + "…") if len(v) > 60 else v
            return v
        restorable = (h["field"] == "media_ids" and json.loads(h["old"] or "[]")
                      and h["old"] != p.get("media_ids"))
        note = h["note"] if "note" in h.keys() else None
        if h["field"] == "media_ids" and not note:
            note = _describe_media_change(json.loads(h["old"] or "[]"), json.loads(h["new"] or "[]"))
        out.append({"note": note,
                    "id": h["id"], "at": h["at"][:16].replace("T", " "), "who": h["user_name"] or "sistema",
                    "field": HIST_FIELDS.get(h["field"], h["field"]), "old": show(h["old"]), "new": show(h["new"]),
                    "restorable": bool(restorable)})
    return out


@app.post("/post/{pid}")
def post_action(request: Request, pid: int, action: str = Form(...), caption: str = Form(""),
                quando: str = Form(""), tipo: str = Form(""), hist: int = Form(0), idx: int = Form(-1),
                dir: int = Form(0), img: str = Form(""), sem_data: str = Form(""), musica: str = Form(""),
                musica_segundos: int = Form(15)):
    from ..media.formats import format_for, kind_of, kinds_for
    from ..scheduler import all_problems, approval_problems, parse_dt
    me = request.state.user
    if action == "aprovar_agora":                    # «⚡ Publicar agora»: hora = já, e aprova (sai no minuto seguinte)
        quando, action = _now_local(), "aprovar"
    with connect() as conn:
        row = get_post(conn, pid)
        acc = row["account_id"]
        if not me.can_see(acc):
            return _forbidden()
        if action in ("aprovar", "rejeitar", "repetir") and not me.can_approve(acc):
            return _forbidden("Podes criar e editar nesta conta, mas não aprovar. Pede a um aprovador.")
        if not me.can_create(acc):
            return _forbidden("Nesta conta só tens acesso para ver.")
        fields: dict = {}
        if caption.strip() and caption.strip() != (row["caption"] or ""):
            fields["caption"] = caption.strip()
        if sem_data and row["scheduled_at"] and not quando:
            if not me.can_approve(acc):
                return _forbidden("Agendar (mudar a data) é para quem aprova nesta conta.")
            fields["scheduled_at"] = None
        if quando:
            new_when = parse_dt(quando).isoformat()
            if new_when[:16] != (row["scheduled_at"] or "")[:16]:
                if not me.can_approve(acc):
                    return _forbidden("Agendar (mudar a data) é para quem aprova nesta conta.")
                fields["scheduled_at"] = new_when
        platform = accounts()[acc].platform if acc in accounts() else ""
        if tipo and tipo != kind_of(row["format"]):
            if tipo not in kinds_for(platform):
                return _forbidden("Esse tipo de publicação não existe para esta rede.")
            fields["format"] = format_for(tipo, platform)
        if fields:
            update_post(conn, pid, _by=me.id, **fields)
        if action in ("mover", "retirar"):   # gerir as imagens do carrossel (não aprova nada)
            ids = json.loads(get_post(conn, pid)["media_ids"] or "[]")
            if not 0 <= idx < len(ids):
                return _forbidden("Essa imagem já não existe nesta publicação.")
            if action == "mover":
                new = idx + (1 if dir > 0 else -1)
                if 0 <= new < len(ids):
                    ids[idx], ids[new] = ids[new], ids[idx]
                    update_post(conn, pid, _by=me.id, media_ids=ids,
                                _note=f"Imagem {idx + 1} movida para a posição {new + 1}")
                    idx = new
            else:
                if len(ids) == 1:
                    return _forbidden("É a única imagem: acrescente outra antes de retirar esta.")
                ids.pop(idx)                       # sai do post; o ficheiro fica guardado (e no histórico)
                update_post(conn, pid, _by=me.id, media_ids=ids, _note=f"Retirada imagem {idx + 1}")
                idx = min(idx, len(ids) - 1)
            return RedirectResponse(f"/post/{pid}#img={idx + 1}", 303)
        if action == "repor":   # repõe a imagem/vídeo de uma versão anterior (histórico)
            h = conn.execute("SELECT * FROM post_history WHERE id=? AND post_id=? AND field='media_ids'",
                             (hist, pid)).fetchone()
            if not h or not json.loads(h["old"] or "[]"):
                return _forbidden("Essa versão não existe.")
            restore = {"media_ids": h["old"], "error": None}
            if row["status"] == "idea":
                restore["status"] = "draft"
            update_post(conn, pid, _by=me.id, _note="Reposta uma versão anterior das imagens", **restore)
            return RedirectResponse(f"/post/{pid}", 303)
        if action == "legenda_ia":
            try:
                refazer = bool((get_post(conn, pid)["caption"] or "").strip())
                jobs.enqueue("legenda-ia", [str(pid)],
                             f"{'Refazer legenda' if refazer else 'Legenda pela IA'} #{pid}", user_id=me.id, conn=conn)
            except Exception as exc:  # noqa: BLE001
                log.exception("legenda_ia #%s", pid)
                return _back_with_error(pid, f"Não foi possível pedir a legenda à IA: {exc}")
            return RedirectResponse("/tarefas", 303)
        if action == "ajustar":
            jobs.enqueue("ajustar-formato", [str(pid)], f"Ajustar formato #{pid}", user_id=me.id, conn=conn)
            return RedirectResponse("/tarefas", 303)
        if action in ("aprovar", "rejeitar") and row["status"] in ("published", "assist_sent", "tiktok_draft"):
            return _forbidden("Esta publicação já saiu: não se aprova nem rejeita outra vez.")
        if action in ("aprovar", "rejeitar") and row["status"] == "withdrawn":
            return _forbidden("Esta publicação foi retirada de «Publicar à mão»: não se aprova nem rejeita outra vez.")
        from ..media import music_library as _ml
        if action == "aprovar" and musica.strip() and musica.strip().lower() not in _ml.NONE_WORDS:
            from ..post_music import without_music
            if without_music(conn, get_post(conn, pid)):     # «🎵 Música» escolhida: junta e aprova no fim
                problems = approval_problems(conn, get_post(conn, pid))
                if problems:                                  # o que falta (ex.: data) corrige-se antes
                    update_post(conn, pid, error="; ".join(problems))
                    return RedirectResponse(f"/post/{pid}?erro=aprovar", 303)
                jobs.enqueue("musica-post", ["--post", str(pid), "--music", musica.strip(), "--seconds",
                                             str(max(5, min(60, musica_segundos or 15))), "--approve"],
                             f"Música e aprovar #{pid}", user_id=me.id, conn=conn)
                from urllib.parse import quote as _q
                return RedirectResponse("/aprovar?msg=" + _q(f"🎵 A juntar a música à #{pid}: fica aprovada quando "
                                                             "estiver pronta (cerca de 1 minuto)."), 303)
        if action == "aprovar":
            problems = approval_problems(conn, get_post(conn, pid))
            if problems:   # fica (ou vai) para a página da publicação, com o erro em cima
                update_post(conn, pid, error="; ".join(problems))
                return RedirectResponse(f"/post/{pid}?erro=aprovar" + (f"#img={img}" if img.isdigit() else ""), 303)
            else:
                update_post(conn, pid, _by=me.id, status="approved", error=None, approved_by=me.id)
        elif action == "repetir":
            # "Tentar outra vez" depois de "Falhou": volta a aprovado; se a hora já passou, sai daqui a 2 minutos
            cur = get_post(conn, pid)
            if cur["status"] != "failed":
                return _forbidden("Só se pode tentar outra vez uma publicação que falhou.")
            problems = all_problems(conn, cur)
            if problems:
                update_post(conn, pid, error="; ".join(problems))
                return RedirectResponse(f"/post/{pid}?erro=aprovar", 303)
            fields = {"status": "approved", "error": None, "approved_by": me.id}
            from ..scheduler import _tz
            now = datetime.now(_tz())
            if not cur["scheduled_at"] or parse_dt(cur["scheduled_at"]) < now:
                fields["scheduled_at"] = (now + timedelta(minutes=2)).isoformat(timespec="seconds")
            update_post(conn, pid, _by=me.id, _note="tentar outra vez", **fields)
            return RedirectResponse(f"/post/{pid}?repetir=1", 303)
        elif action == "rejeitar":
            update_post(conn, pid, _by=me.id, status="rejected", approved_by=me.id)
        elif action == "refazer":
            # Só para vídeos. O vídeo atual FICA até o novo estar pronto (a tarefa substitui-o no fim;
            # o anterior continua no histórico). Nunca apaga a media nem muda o estado.
            if kind_of(get_post(conn, pid)["format"]) != "video":
                return _forbidden("'Refazer vídeo' só existe para publicações de vídeo.")
            jobs.enqueue("create-video", ["--account", acc, "--post", str(pid)], f"Refazer #{pid}",
                         user_id=me.id, conn=conn)
            return RedirectResponse("/tarefas", 303)
    return RedirectResponse(f"/post/{pid}" if action == "guardar" else "/aprovar", 303)


MAX_IMAGE_BYTES = 30 * 1024 * 1024


@app.post("/post/{pid}/imagens")
def post_add_images(request: Request, pid: int, imagens: list[UploadFile] = File(default=[])):
    """Acrescenta imagens ao carrossel (do computador/telemóvel), até ao máximo da rede."""
    from PIL import Image, ImageOps
    from ..media.formats import spec_for
    me = request.state.user
    with connect() as conn:
        row = get_post(conn, pid)
        acc = row["account_id"]
        if not me.can_create(acc):
            return _forbidden("Nesta conta só tens acesso para ver.")
        platform = accounts()[acc].platform if acc in accounts() else ""
        mx = spec_for(platform, "carousel").get("count", (2, 10))[1]
        ids = json.loads(row["media_ids"] or "[]")
        folder = DATA_DIR / "media" / "uploads" / f"post{pid}"
        folder.mkdir(parents=True, exist_ok=True)
        added = 0
        notes: list[str] = []
        for f in imagens:
            if not f.filename:
                continue
            if len(ids) >= mx:
                return _forbidden(f"O carrossel já tem o máximo desta rede ({mx} imagens).")
            data = f.file.read(MAX_IMAGE_BYTES + 1)
            if len(data) > MAX_IMAGE_BYTES:
                return _forbidden("Imagem demasiado grande (máx. 30 MB).")
            dest = folder / f"{datetime.now():%Y%m%d_%H%M%S}_{len(ids) + 1:02d}.jpg"
            try:
                import io
                with Image.open(io.BytesIO(data)) as im:
                    ImageOps.exif_transpose(im).convert("RGB").save(dest, quality=95)
            except Exception:  # noqa: BLE001
                return _forbidden(f"'{f.filename}' não é uma imagem que eu consiga abrir (JPG, PNG ou WEBP).")
            ids.append(add_media(conn, "image", str(dest), None, {"upload": f.filename}))
            added += 1
            from ..media.formats import _ratio_name, measure
            w, h, *_ = measure(str(dest))
            notes.append(f"Acrescentada imagem {len(ids)} ({w}×{h} · {_ratio_name(w / h)})")
        if added:
            update_post(conn, pid, _by=me.id, media_ids=ids, _note="; ".join(notes))
    return RedirectResponse(f"/post/{pid}#img={len(ids)}", 303)


@app.get("/factos")
def facts_redirect(marca: str = "geral"):
    return RedirectResponse(f"/conhecimento?marca={marca}", 303)


# ------------------------------------------------------------------ base de conhecimento
def _kb_brands() -> list[dict]:
    from ..config import facts_brands
    return [*facts_brands(), {"id": "todas", "name": "Todas as marcas", "groups": []}]


@app.get("/conhecimento", response_class=HTMLResponse)
def knowledge_page(request: Request, marca: str = "geral", ok: str = "", erro: str = "", editar: int = 0):
    from .. import knowledge as kb
    from ..config import facts_brand
    from ..content.facts_check import contradictions, usage
    if not request.state.user.is_admin:
        return _forbidden("Só o administrador edita a base de conhecimento.")
    brands = _kb_brands()
    if marca not in {b["id"] for b in brands}:
        marca = "geral"
    with connect() as conn:
        its = kb.items(conn, marca)
        tone, words = kb.tone(conn, marca), kb.forbidden_words(conn, marca)
        novos = kb.new_base_items(conn, marca)
        hist = kb.history(conn, marca)
        accs = {i: a for i, a in accounts().items() if marca == "todas" or facts_brand(i) == marca}
        caps = [r["caption"] or "" for r in conn.execute("SELECT account_id, caption FROM posts WHERE status NOT IN ('rejected','withdrawn')")
                if r["account_id"] in accs]
    texts = [i["text"] for i in its if i["status"] == "publicavel"]
    used = {u["fact"]: u for u in usage(texts, caps)}
    for i in its:
        u = used.get(i["text"])
        i["used"] = None if not u or not u["terms"] else u["used"]
    by_section = [(sid, label, [i for i in its if i["section"] == sid]) for sid, label in kb.SECTIONS.items()]
    return _render(request, "knowledge.html", {
        "marca": marca, "brands": brands, "marca_nome": next(b["name"] for b in brands if b["id"] == marca),
        "sections": by_section, "tone": tone, "words": words, "novos": novos, "hist": hist,
        "contradicoes": contradictions(texts, accs), "accs": accs, "SECTIONS": kb.SECTIONS, "STATUS": kb.STATUS,
        "ROLES": kb.ROLES, "ok": ok, "erro": erro, "editar": editar, "page": "conhecimento"})


@app.post("/conhecimento/ficha")
async def knowledge_save(request: Request):
    from urllib.parse import quote
    from .. import knowledge as kb
    me = request.state.user
    if not me.is_admin:
        return _forbidden("Só o administrador edita a base de conhecimento.")
    form = await request.form()
    data = {k: str(form.get(k, "")) for k in ("brand", "section", "text", "answer", "status", "role", "value",
                                                "keywords", "valid_until")}
    data["accounts"] = [str(a) for a in form.getlist("accounts")]
    marca = data["brand"] if data["brand"] in {b["id"] for b in _kb_brands()} else "geral"
    data["brand"] = marca
    item_id = int(form.get("id") or 0)
    try:
        with connect() as conn:
            row = kb.clean(data)
            if form.get("acao") == "apagar" and item_id:
                kb.delete(conn, item_id, me.id)
                msg = "Ficha apagada."
            elif item_id:
                kb.update(conn, item_id, row, me.id)
                msg = "Ficha guardada."
            else:
                kb.create(conn, row, me.id)
                msg = "Ficha acrescentada."
    except ValueError as exc:
        return RedirectResponse(f"/conhecimento?marca={marca}&erro={quote(str(exc))}#{data['section']}", 303)
    return RedirectResponse(f"/conhecimento?marca={marca}&ok={quote(msg)}#{data['section']}", 303)


@app.post("/conhecimento/regras")
def knowledge_rules(request: Request, marca: str = Form("geral"), tom: str = Form(""), proibidas: str = Form("")):
    from urllib.parse import quote
    from .. import knowledge as kb
    if not request.state.user.is_admin:
        return _forbidden("Só o administrador edita a base de conhecimento.")
    with connect() as conn:
        kb.save_brand_rules(conn, marca, tom, proibidas.split(","), request.state.user.id)
    return RedirectResponse(f"/conhecimento?marca={marca}&ok={quote('Tom e palavras proibidas guardados.')}", 303)


@app.post("/conhecimento/juntar")
def knowledge_add_base(request: Request, marca: str = Form("geral")):
    from urllib.parse import quote
    from .. import knowledge as kb
    if not request.state.user.is_admin:
        return _forbidden("Só o administrador edita a base de conhecimento.")
    with connect() as conn:
        n = kb.add_base_items(conn, marca, request.state.user.id)
    return RedirectResponse(f"/conhecimento?marca={marca}&ok={quote(f'{n} ficha(s) acrescentada(s).')}", 303)


@app.get("/conhecimento/exportar")
def knowledge_export(request: Request):
    import tempfile
    from .. import knowledge as kb
    if not request.state.user.is_admin:
        return _forbidden("Só o administrador.")
    tmp = Path(tempfile.mkdtemp()) / f"conhecimento_{datetime.now():%Y%m%d}.xlsx"
    with connect() as conn:
        kb.export_xlsx(conn, tmp)
    return FileResponse(tmp, filename=tmp.name,
                        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.post("/conhecimento/importar")
def knowledge_import(request: Request, ficheiro: UploadFile = File(...)):
    import tempfile
    from urllib.parse import quote
    from .. import knowledge as kb
    if not request.state.user.is_admin:
        return _forbidden("Só o administrador.")
    data = ficheiro.file.read(10 * 1024 * 1024 + 1)
    if len(data) > 10 * 1024 * 1024 or not (ficheiro.filename or "").lower().endswith(".xlsx"):
        return RedirectResponse(f"/conhecimento?erro={quote('Envie um ficheiro Excel (.xlsx) até 10 MB.')}", 303)
    tmp = Path(tempfile.mkdtemp()) / "importar.xlsx"
    tmp.write_bytes(data)
    try:
        with connect() as conn:
            created, updated, errors = kb.import_xlsx(conn, tmp, request.state.user.id)
    except Exception as exc:  # noqa: BLE001
        return RedirectResponse(f"/conhecimento?erro={quote('Não consegui ler o Excel: ' + str(exc)[:150])}", 303)
    msg = f"Importação: {created} nova(s), {updated} atualizada(s)."
    err = "; ".join(errors[:8])
    return RedirectResponse(f"/conhecimento?ok={quote(msg)}&erro={quote(err)}", 303)


# ------------------------------------------------------------------ contas (ligar redes)
@app.get("/contas", response_class=HTMLResponse)
def accounts_page(request: Request, msg: str = "", erro: str = ""):
    from .. import meta_connect as mc
    if not request.state.user.is_admin:
        return _forbidden("Só o administrador liga as contas.")
    found = mc.discovered()
    over = __import__("carretos_social.config", fromlist=["account_overrides"]).account_overrides()
    rows = []
    for g, accs in accounts_by_group():
        items = []
        for a in accs:
            meta = a.platform in ("instagram", "facebook_page")
            items.append({"a": a, "meta": meta, "over": over.get(a.id) or {},
                          "options": mc.options_for(a, found) if meta else [],
                          "suggest": mc.suggestion(a, found) if meta and not a.connected else ""})
        rows.append((g, items))
    from .. import linkedin_connect as lc
    from .. import tiktok_connect as tc
    from .. import health
    from ..analytics.analyzer import sync_status as _mst
    from ..tiktok_connect import mark_duplicates as _ttdup, missing_metric_scopes as _ttmiss, wrong_account as _ttwrong
    _ttdup()
    _fbmiss = {a.id for a in accounts().values() if a.platform == "facebook_page" and a.has_credentials and mc.missing_insights(a)}
    return _render(request, "accounts.html", {"rows": rows, "found": found, "configured": mc.configured(),
                                              "fb_insights_missing": _fbmiss,
                                              "tt_wrong": {a.id for a in accounts().values() if a.platform == "tiktok" and _ttwrong(a)},
                                              "mstatus": _mst(), "tt_missing": {a.id: _ttmiss(a.id) for a in accounts().values()
                                                                                if a.platform == "tiktok" and _ttmiss(a.id)},
                                              "voices": __import__("carretos_social.media.voice", fromlist=["x"]).choices(),
                                              "health": health.results(),
                                              "li": {"configured": lc.configured(), "org": lc.org_enabled(),
                                                     "org_app": lc.configured("pagina"),
                                                     "saved": lc.saved(),
                                                     "redirect": _base_url(request) + "/contas/linkedin/callback"},
                                              "tt": {"configured": tc.configured(),
                                                     "business": _ttb_rows(),
                                                     "redirect": _base_url(request) + "/contas/tiktok/callback"},
                                              "yt": {"configured": __import__("carretos_social.youtube_connect",
                                                                              fromlist=["x"]).configured(),
                                                     "public": __import__("carretos_social.youtube_connect",
                                                                          fromlist=["x"]).public_uploads(),
                                                     "redirect": _base_url(request) + "/contas/youtube/callback"},
                                              "redirect": _base_url(request) + "/contas/meta/callback",
                                              "msg": msg, "erro": erro, "page": "contas"})


@app.get("/contas/meta/ligar")
def meta_login(request: Request):
    from .. import meta_connect as mc
    if not request.state.user.is_admin:
        return _forbidden("Só o administrador liga as contas.")
    if not mc.configured():
        return RedirectResponse("/contas?erro=Primeiro+preencha+o+App+ID+e+o+App+Secret+da+Meta+em+⚙+Configurar", 303)
    state = secrets.token_urlsafe(24)
    r = RedirectResponse(mc.login_url(_base_url(request) + "/contas/meta/callback", state), 303)
    r.set_cookie("meta_state", state, max_age=900, httponly=True, samesite="lax",
                 secure=os.environ.get("DASHBOARD_HTTPS", "") == "1")
    return r


@app.get("/contas/meta/callback")
def meta_callback(request: Request, code: str = "", state: str = "", error_description: str = "", error: str = ""):
    from urllib.parse import quote
    from .. import meta_connect as mc
    if not request.state.user.is_admin:
        return _forbidden("Só o administrador liga as contas.")
    if error or not code:
        return RedirectResponse(f"/contas?erro={quote('O Facebook não autorizou: ' + (error_description or error or 'cancelado'))}", 303)
    if not state or not hmac.compare_digest(state, request.cookies.get("meta_state", "")):
        return RedirectResponse("/contas?erro=Pedido+expirado:+carregue+outra+vez+em+Ligar+com+o+Facebook", 303)
    try:
        token = mc.exchange_code(code, _base_url(request) + "/contas/meta/callback")
        found = mc.discover(token)
    except Exception as exc:  # noqa: BLE001
        log.exception("meta callback")
        return RedirectResponse(f"/contas?erro={quote('Não foi possível ligar: ' + str(exc))}", 303)
    n = len(found["pages"])
    n_ig = sum(1 for p in found["pages"] if p.get("ig"))
    text = (f"Autorizado por {found['user']}: {n} Página(s) e {n_ig} Instagram(s). "
            "Confirme abaixo a que conta corresponde cada uma.")
    r = RedirectResponse(f"/contas?msg={quote(text)}", 303)
    r.delete_cookie("meta_state")
    return r


@app.post("/contas/meta/associar")
async def meta_associate(request: Request):
    from urllib.parse import quote
    from .. import envfile
    from .. import meta_connect as mc
    if not request.state.user.is_admin:
        return _forbidden("Só o administrador liga as contas.")
    form = await request.form()
    updates: dict[str, str] = {}
    done, errors = [], []
    for a in mc.meta_accounts():
        choice = str(form.get(f"acc_{a.id}", "")).strip()
        if not choice:
            continue
        try:
            updates.update(mc.link(a, choice))
            done.append(a.name)
        except ValueError as exc:
            errors.append(f"{a.name}: {exc}")
    if updates:
        envfile.set_env(updates, root=ROOT)
    msg = f"Ligadas: {', '.join(done)}." if done else ""
    return RedirectResponse(f"/contas?msg={quote(msg)}&erro={quote('; '.join(errors))}", 303)


VOICE_SAMPLE = ("Olá, sou o David Carreto. Hoje vou explicar-vos uma coisa simples: porque é que a manutenção a "
                "tempo poupa dinheiro. Marquem já a vossa visita pelo WhatsApp.")


def _voice_tests_dir() -> Path:
    from ..media import voice
    return voice.tests_dir()


# ------------------------------------------------------------------ 🧑 O meu rosto (fal.ai)
def _rosto_ctx():
    from ..cli import COMPARE_PHRASE
    from ..media import base_videos
    from ..media import fal, fal_video, rosto
    st = rosto.state()
    with connect() as conn:
        rows = conn.execute("SELECT id, account_id, title, status, media_ids, script, created_at FROM posts "
                            "WHERE script LIKE '%\"ai_generated\": true%' ORDER BY id DESC LIMIT 30").fetchall()
    made = []
    for r in rows:
        try:
            ex = json.loads(r["script"] or "{}")
        except ValueError:
            ex = {}
        mids = json.loads(r["media_ids"] or "[]")
        made.append({"id": r["id"], "account_id": r["account_id"], "title": r["title"], "status": r["status"],
                     "mode": (ex.get("fal") or {}).get("mode", ""), "cost": (ex.get("fal") or {}).get("cost"),
                     "estimate": (ex.get("fal") or {}).get("estimate"), "media": mids[0] if mids else None,
                     "created_at": r["created_at"]})
    last_a = next((m for m in made if m["mode"] == "narracao"), None)
    last_b = next((m for m in made if m["mode"] in ("falar_base", "falar", "falar_foto", "lipsync")), None)
    return {"st": st, "photos": [p.name for p in rosto.photos()], "min": rosto.MIN_PHOTOS, "max": rosto.MAX_PHOTOS,
            "body": [p.name for p in rosto.body_photos()], "min_body": rosto.MIN_BODY_PHOTOS,
            "framings": {k: v[0] for k, v in rosto.FRAMING.items()},
            "train_cost": rosto.train_cost(), "test_cost": rosto.image_estimate(len(rosto.TEST_SCENES), 1024, 1280),
            "est_a": fal_video.estimate_narration(10), "est_b": fal_video.estimate_lipsync(10),
            "est_falar": fal_video.estimate_talking(20), "est_falar_parado": fal_video.estimate_talking(20, "parado"),
            "est_falar_caminhar": fal_video.estimate_talking(20, "a caminhar"),
            "comparacao": rosto.state().get("comparacao"), "lipsync_models": fal_video.LIPSYNC_MODELS,
            "lipsync_escolhido": rosto.chosen_lipsync(), "compare_default": fal_video.COMPARE_DEFAULT,
            "est_compare": fal_video.estimate_compare(COMPARE_PHRASE), "compare_phrase": COMPARE_PHRASE,
            "base": base_videos.index(), "base_approved": len(base_videos.approved()),
            "base_library": base_videos.library_videos(), "est_base": fal_video.estimate_base(15),
            "est_img": rosto.image_estimate(1), "est_car": rosto.image_estimate(6), "fal": fal.status(),
            "personal": rosto.PERSONAL, "made": made, "last_a": last_a, "last_b": last_b,
            "scenes": [lbl for lbl, _ in rosto.TEST_SCENES]}


@app.get("/rosto", response_class=HTMLResponse)
def rosto_page(request: Request, msg: str = "", erro: str = ""):
    if not request.state.user.is_admin:
        return _forbidden("Só o David (administrador) gere o rosto.")
    contas = [a for a in accounts().values() if request.state.user.can_create(a.id)]
    return _render(request, "rosto.html", {**_rosto_ctx(), "msg": msg, "erro": erro, "contas": contas, "page": "rosto"})


@app.get("/rosto/ficheiro/{pasta}/{nome}")
def rosto_file(request: Request, pasta: str, nome: str):
    from ..media import rosto
    if not request.state.user.is_admin:
        return _forbidden()
    base = rosto.photos_dir() if pasta == "fotos" else rosto.base_dir() / "testes" / Path(pasta).name
    f = base / Path(nome).name
    if not f.exists() or f.suffix.lower() not in (".jpg", ".jpeg", ".png"):
        return HTMLResponse("não existe", 404)
    return FileResponse(f)


@app.post("/rosto/fotos")
async def rosto_upload(request: Request, fotos: list[UploadFile] = File(...), tipo: str = Form("rosto")):
    from urllib.parse import quote
    from ..media import rosto
    if not request.state.user.is_admin:
        return _forbidden()
    files = [(f.filename or "foto.jpg", await f.read()) for f in fotos if f.filename]
    n, errors = rosto.add_photos(files, body=tipo == "corpo")
    msg = (f"✓ {n} foto(s) {'de corpo inteiro ' if tipo == 'corpo' else ''}guardada(s). Total: {len(rosto.photos())} "
           f"({len(rosto.body_photos())} de corpo inteiro).")
    return RedirectResponse(f"/rosto?msg={quote(msg)}" + (f"&erro={quote('; '.join(errors)[:600])}" if errors else ""), 303)


@app.post("/rosto/fotos/{nome}/apagar")
def rosto_delete_photo(request: Request, nome: str):
    from ..media import rosto
    if not request.state.user.is_admin:
        return _forbidden()
    rosto.delete_photo(nome)
    return RedirectResponse("/rosto?msg=Foto+retirada#fotos", 303)


@app.post("/rosto/treinar")
def rosto_train(request: Request):
    from urllib.parse import quote
    from ..media import fal, rosto
    me = request.state.user
    if not me.is_admin:
        return _forbidden()
    if len(rosto.photos()) < rosto.MIN_PHOTOS:
        return RedirectResponse(f"/rosto?erro={quote(f'São precisas pelo menos {rosto.MIN_PHOTOS} fotos.')}", 303)
    try:
        fal.check_budget(rosto.train_cost())
    except fal.FalError as exc:
        return RedirectResponse(f"/rosto?erro={quote(str(exc))}", 303)
    job = jobs.enqueue("rosto-treinar", [], "Treinar o rosto do David (fal.ai)", user_id=me.id)
    return RedirectResponse(f"/rosto?msg={quote(f'Treino na fila (tarefa #{job}); demora 5 a 20 minutos.')}", 303)


@app.post("/rosto/testar")
def rosto_test(request: Request):
    from urllib.parse import quote
    from ..media import fal, rosto
    me = request.state.user
    if not me.is_admin:
        return _forbidden()
    if not rosto.ready():
        return RedirectResponse(f"/rosto?erro={quote('Primeiro treina o rosto.')}", 303)
    try:
        fal.check_budget(rosto.image_estimate(len(rosto.TEST_SCENES), 1024, 1280))
    except fal.FalError as exc:
        return RedirectResponse(f"/rosto?erro={quote(str(exc))}", 303)
    n = len(rosto.TEST_SCENES)
    job = jobs.enqueue("rosto-testar", [], f"Testar o meu rosto ({n} imagens)", user_id=me.id)
    return RedirectResponse(f"/rosto?msg={quote(f'{n} imagens de teste na fila (tarefa #{job}).')}#testes", 303)


# ------------------------------------------------------------------ vídeos base (eu a falar)
def _base_job(ids: list[str], user_id) -> int | None:
    if not ids:
        return None
    return jobs.enqueue("rosto-base-analisar", ["--video", *ids], f"Analisar {len(ids)} vídeo(s) base", user_id=user_id)


@app.post("/rosto/base/carregar")
async def rosto_base_upload(request: Request, videos: list[UploadFile] = File(...)):
    import shutil
    import tempfile
    from urllib.parse import quote
    from ..media import base_videos
    me = request.state.user
    if not me.is_admin:
        return _forbidden()
    ids, errors = [], []
    for f in videos:
        if not f.filename:
            continue
        with tempfile.NamedTemporaryFile(suffix=Path(f.filename).suffix, delete=False) as tmp:
            shutil.copyfileobj(f.file, tmp)
        try:
            v = base_videos.add_video(Path(tmp.name), f.filename)
            if v["status"] == "por analisar":
                ids.append(v["id"])
            else:
                errors.append(f"{f.filename}: {v.get('nota')}")
        except base_videos.BaseVideoError as exc:
            errors.append(str(exc))
        finally:
            Path(tmp.name).unlink(missing_ok=True)
    job = _base_job(ids, me.id)
    msg = (f"{len(ids)} vídeo(s) guardado(s); análise na fila (tarefa #{job})." if job else "Nenhum vídeo válido.")
    if errors:
        msg += " " + "; ".join(errors)
    key = "msg" if job else "erro"
    return RedirectResponse(f"/rosto?{key}={quote(msg)}#base", 303)


@app.post("/rosto/base/biblioteca")
def rosto_base_library(request: Request, token: str = Form(...)):
    from urllib.parse import quote
    from ..media import base_videos
    me = request.state.user
    if not me.is_admin:
        return _forbidden()
    try:
        v = base_videos.add_from_library(token)
    except base_videos.BaseVideoError as exc:
        return RedirectResponse(f"/rosto?erro={quote(str(exc))}#base", 303)
    if v["status"] != "por analisar":
        return RedirectResponse(f"/rosto?erro={quote(v['name'] + ': ' + (v.get('nota') or 'recusado'))}#base", 303)
    job = _base_job([v["id"]], me.id)
    msg = f"{v['name']}: análise na fila (tarefa #{job})."
    return RedirectResponse(f"/rosto?msg={quote(msg)}#base", 303)


@app.post("/rosto/base/analisar/{vid}")
def rosto_base_reanalyze(request: Request, vid: str):
    from urllib.parse import quote
    from ..media import base_videos
    me = request.state.user
    if not me.is_admin:
        return _forbidden()
    if not any(v["id"] == vid for v in base_videos.index()["videos"]):
        return RedirectResponse(f"/rosto?erro={quote('Vídeo desconhecido.')}#base", 303)
    job = _base_job([vid], me.id)
    return RedirectResponse(f"/rosto?msg={quote(f'Nova análise na fila (tarefa #{job}).')}#base", 303)


@app.post("/rosto/base/segmento/{sid}")
def rosto_base_segment(request: Request, sid: str, acao: str = Form(...)):
    from urllib.parse import quote
    from ..media import base_videos
    if not request.state.user.is_admin:
        return _forbidden()
    status = {"aprovar": "aprovado", "excluir": "excluido", "repor": "pendente"}.get(acao)
    try:
        if not status:
            raise base_videos.BaseVideoError("ação inválida")
        base_videos.set_status(sid, status)
    except base_videos.BaseVideoError as exc:
        return RedirectResponse(f"/rosto?erro={quote(str(exc))}#base", 303)
    return RedirectResponse("/rosto#base", 303)


@app.get("/rosto/base/ficheiro/{nome}")
def rosto_base_file(request: Request, nome: str):
    from ..media import base_videos
    if not request.state.user.is_admin:
        return _forbidden()
    f = base_videos.base_dir() / "segmentos" / Path(nome).name
    if not f.exists() or f.suffix.lower() not in (".jpg", ".mp4"):
        return HTMLResponse("não existe", 404)
    return FileResponse(f)


@app.post("/rosto/comparar")
def rosto_compare(request: Request, frase: str = Form("")):
    """Mesmo áudio e mesma imagem em 3 modelos de lip-sync → 3 rascunhos lado a lado (sem data)."""
    from urllib.parse import quote
    from ..cli import COMPARE_PHRASE
    from ..media import fal, fal_video, rosto
    me = request.state.user
    if not me.is_admin:
        return _forbidden()
    if not rosto.ready():
        return RedirectResponse(f"/rosto?erro={quote('Primeiro treina o rosto.')}", 303)
    frase = (frase or COMPARE_PHRASE).strip()[:400]
    try:
        rosto.check_request(frase)
        est = fal_video.estimate_compare(frase)["usd_total"]
        fal.check_budget(est)
    except (fal.FalError, rosto.RostoError) as exc:
        return RedirectResponse(f"/rosto?erro={quote(str(exc))}", 303)
    job = jobs.enqueue("rosto-comparar-lipsync", ["--account", "ig_davidcarreto", "--phrase", frase],
                       "Comparar modelos de lip-sync (3 rascunhos)", user_id=me.id)
    return RedirectResponse(f"/rosto?msg={quote(f'Comparação na fila (tarefa #{job}); custo estimado {est:.2f} USD.')}#comparar", 303)


@app.post("/rosto/lipsync/escolher")
def rosto_choose_lipsync(request: Request, modelo: str = Form(...)):
    from urllib.parse import quote
    from ..media import fal_video, rosto
    if not request.state.user.is_admin:
        return _forbidden()
    if modelo not in fal_video.LIPSYNC_MODELS:
        return RedirectResponse(f"/rosto?erro={quote('Modelo desconhecido.')}", 303)
    rosto.set_lipsync(modelo)
    label = fal_video.LIPSYNC_MODELS[modelo]["label"]
    return RedirectResponse(f"/rosto?msg={quote(f'✓ {label} passa a ser o lip-sync por omissão.')}#comparar", 303)


@app.get("/rosto/comparar/audio/{qual}")
def rosto_compare_audio(request: Request, qual: str):
    from ..media import rosto
    if not request.state.user.is_admin:
        return _forbidden()
    cmp_ = rosto.state().get("comparacao") or {}
    f = Path(cmp_.get("audio_10" if qual == "10" else "audio_11" if qual == "11" else "", "") or "/nao/existe")
    if not f.exists() or f.suffix.lower() != ".wav":
        return HTMLResponse("não existe", 404)
    return FileResponse(f, media_type="audio/wav")


@app.post("/rosto/criar")
def rosto_create(request: Request, conta: str = Form(...), tipo: str = Form(...), tema: str = Form(""),
                 segundos: int = Form(20), slides: int = Form(6), frase: str = Form(""), modo: str = Form(""),
                 outra_conta: str = Form(""), enquadramento: str = Form(""), movimento: str = Form("misto")):
    from urllib.parse import quote
    from ..media import fal, fal_video, rosto
    me = request.state.user
    if not me.is_admin or conta not in accounts() or not me.can_create(conta):
        return _forbidden()
    explicit = outra_conta == "sim"
    if not rosto.allowed_account(conta, explicit):
        return RedirectResponse(f"/rosto?erro={quote('Essa conta não é pessoal do David: marca «noutra conta, a meu pedido».')}", 303)
    try:
        rosto.check_request(tema + " " + frase)
        from ..cli import default_face_mode
        modo = default_face_mode(conta, modo)
        movimento = movimento if movimento in ("misto", "parado", "a caminhar") else "misto"
        if tipo == "video" and modo == "falar":
            from ..media import base_videos
            if not base_videos.approved():
                return RedirectResponse(f"/rosto?erro={quote(fal_video.no_base_message(segundos))}#base", 303)
        if tipo == "video":
            est = (fal_video.estimate_base(segundos) if modo == "falar" else
                   fal_video.estimate_talking(segundos, movimento) if modo == "falar_foto" else
                   fal_video.estimate_lipsync(fal_video.estimate_words(frase)) if modo == "lipsync"
                   else fal_video.estimate_narration(segundos))["usd_total"]
        else:
            est = rosto.image_estimate(1 if tipo == "imagem" else max(5, min(7, slides)))
        fal.check_budget(est)
    except (fal.FalError, rosto.RostoError) as exc:
        return RedirectResponse(f"/rosto?erro={quote(str(exc))}", 303)
    args = ["--account", conta, "--kind", tipo, "--topic", tema, "--seconds", str(segundos), "--slides", str(slides),
            "--mode", modo, "--movimento", movimento] + (["--phrase", frase] if frase else []) + (
                ["--explicit"] if explicit else [])
    if enquadramento in rosto.FRAMING:
        args += ["--framing", enquadramento]
    label = {"imagem": "Imagem", "carrossel": "Carrossel", "video": "Vídeo"}.get(tipo, tipo)
    job = jobs.enqueue("rosto-criar", args, f"{label} com o rosto: {(tema or frase)[:50]}", user_id=me.id)
    return RedirectResponse(f"/rosto?msg={quote(f'Na fila (tarefa #{job}); custo estimado {est:.2f} USD. Aparece em «Para aprovar».')}", 303)


@app.get("/vozes", response_class=HTMLResponse)
def voices_page(request: Request, msg: str = "", erro: str = "", v: str = ""):
    """🎙 Vozes: testar, afinar e APROVAR cada voz da ElevenLabs antes de entrar nos vídeos."""
    from ..media import voice
    if not request.state.user.is_admin:
        return _forbidden("Só o administrador testa e aprova as vozes.")
    try:
        for line in voice.migrate_approved():          # uma vez: afinação aprovada fixa (e limpeza pedida pelo David)
            print("vozes:", line)
    except Exception as exc:  # noqa: BLE001
        print("vozes: migração falhou:", exc)
    st = voice.store()
    items = []
    for c in voice.choices():
        if c["id"] == "generica":
            continue
        cfg = voice.narrator(c["id"], test=True)
        t = st.get(c["id"]) or {}
        all_tests = voice.list_tests(c["id"])
        keep = voice.approved_test(c["id"])
        tests = all_tests[:8]
        appr = next((x for x in all_tests if x.get("quando") == keep), None)
        if appr and appr not in tests:
            tests.append(appr)                          # o aprovado aparece sempre
        items.append({"c": c, "cfg": cfg, "t": t, "tests": tests, "approved": appr, "keep": keep,
                      "fixed": t.get("afinacao_aprovada") if t.get("aprovada") else None,
                      "n_unapproved": sum(1 for x in all_tests if x.get("quando") != keep)})
    return _render(request, "vozes.html", {"page": "accounts", "items": items, "models": voice.MODELS_EL,
                                           "sample": VOICE_SAMPLE, "msg": msg, "erro": erro, "sel": v})


@app.post("/vozes/{vid}/testar")
def voices_test(request: Request, vid: str, texto: str = Form(""), model: str = Form(""), stability: float = Form(0.5),
                similarity: float = Form(0.85), style: float = Form(0.2), speed: float = Form(1.0)):
    """Gera um teste com a afinação do formulário (gasta caracteres da ElevenLabs; NÃO aprova nem muda os vídeos)."""
    from urllib.parse import quote
    from ..media import voice
    from ..redact import redact
    import subprocess as _sp
    if not request.state.user.is_admin:
        return _forbidden()
    if vid not in {c["id"] for c in voice.choices()} or not voice.needs_approval(vid):
        return _forbidden("Voz desconhecida.")
    texto = (texto.strip() or VOICE_SAMPLE)[:600]
    if model not in voice.MODELS_EL:          # nunca trocar em silêncio por outro modelo
        return RedirectResponse(f"/vozes?v={vid}&erro={quote('Modelo desconhecido: «' + model[:60] + '». Escolha um da lista.')}"
                                f"#voz-{vid}", 303)
    clamp = lambda x, a, b: max(a, min(b, float(x)))  # noqa: E731
    tune = {"model": model,
            "stability": clamp(stability, 0, 1), "similarity": clamp(similarity, 0, 1), "style": clamp(style, 0, 1),
            "speed": clamp(speed, 0.7, 1.2)}
    st = voice.store()
    old = dict(st.get(vid) or {})
    voice.set_tuning(vid, **tune)             # o teste usa (e guarda) esta afinação; a aprovação não muda
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    base = _voice_tests_dir() / f"{vid}__{stamp}"
    try:
        voice.speak(texto, base.with_suffix(".wav"), narrator_name=vid, test=True)
        _sp.run(["ffmpeg", "-y", "-v", "error", "-i", str(base.with_suffix(".wav")), "-b:a", "160k",
                 str(base.with_suffix(".mp3"))], check=True)
        base.with_suffix(".wav").unlink(missing_ok=True)
    except Exception as exc:  # noqa: BLE001
        if old:
            voice.set_tuning(vid, **{k: old.get(k) for k in tune})
        return RedirectResponse(f"/vozes?v={vid}&erro={quote('O teste falhou: ' + redact(str(exc))[:200])}", 303)
    base.with_suffix(".json").write_text(json.dumps({"file": base.with_suffix(".mp3").name, "texto": texto, "quando": stamp,
                                                     **tune}, ensure_ascii=False), encoding="utf-8")
    return RedirectResponse(f"/vozes?v={vid}&msg={quote('Teste gerado: ouça-o em baixo.')}#voz-{vid}", 303)


@app.get("/vozes/ficheiro/{name}")
def voices_file(request: Request, name: str):
    if not request.state.user.is_admin or "/" in name or not name.endswith(".mp3"):
        return _forbidden()
    f = _voice_tests_dir() / name
    if not f.exists():
        return HTMLResponse("Não existe.", status_code=404)
    return FileResponse(f, media_type="audio/mpeg")


@app.post("/vozes/{vid}/aprovar")
def voices_approve(request: Request, vid: str, ok: str = Form("sim"), teste: str = Form("")):
    """Aprovar um TESTE para os vídeos (a afinação dele fica fixa) ou retirar a aprovação. Só depois de aprovada a voz
    entra nos vídeos gerados por IA e no editor; gerar testes novos não muda a voz dos vídeos."""
    from urllib.parse import quote
    from ..media import voice
    me = request.state.user
    if not me.is_admin or not voice.needs_approval(vid):
        return _forbidden()
    yes = ok == "sim"
    if yes:
        teste = teste or ((voice.list_tests(vid) or [{}])[0].get("quando") or "")
        if not voice.get_test(vid, teste):
            return RedirectResponse(f"/vozes?v={vid}&erro={quote('Teste não encontrado: gere um teste e aprove-o.')}#voz-{vid}", 303)
    voice.set_approved(vid, yes, by=me.name, test=teste if yes else "")
    txt = "Voz aprovada com a afinação deste teste: passa a ser a dos vídeos." if yes else \
          "Aprovação retirada: os vídeos voltam à voz genérica até nova aprovação."
    return RedirectResponse(f"/vozes?v={vid}&msg={quote(txt)}#voz-{vid}", 303)


@app.post("/vozes/{vid}/testes/{stamp}/apagar")
def voices_test_delete(request: Request, vid: str, stamp: str):
    """Apaga um teste (registo e áudio). O teste aprovado não se apaga."""
    from urllib.parse import quote
    from ..media import voice
    if not request.state.user.is_admin or not voice.needs_approval(vid):
        return _forbidden()
    if stamp == voice.approved_test(vid):
        return RedirectResponse(f"/vozes?v={vid}&erro={quote('O teste aprovado não se apaga (aprove outro primeiro).')}#voz-{vid}", 303)
    ok = voice.delete_test(vid, stamp)
    return RedirectResponse(f"/vozes?v={vid}&{'msg=' + quote('Teste apagado.') if ok else 'erro=' + quote('Teste não encontrado.')}#voz-{vid}", 303)


@app.post("/vozes/{vid}/testes/apagar-nao-aprovados")
def voices_tests_delete_all(request: Request, vid: str):
    from urllib.parse import quote
    from ..media import voice
    if not request.state.user.is_admin or not voice.needs_approval(vid):
        return _forbidden()
    n = voice.delete_unapproved(vid)
    return RedirectResponse(f"/vozes?v={vid}&msg={quote(f'{n} teste(s) não aprovados apagados.')}#voz-{vid}", 303)


@app.post("/contas/vozes")
async def account_voices(request: Request):
    """Voz dos vídeos gerados por IA em cada conta (a do David, outras da ElevenLabs ou a genérica)."""
    from urllib.parse import quote
    from ..config import save_account_override
    from ..media import voice
    if not request.state.user.is_admin:
        return _forbidden()
    form = await request.form()
    valid = {c["id"] for c in voice.choices()}
    n = 0
    for acc_id, acc in accounts().items():
        v = str(form.get(f"voz_{acc_id}") or "")
        if v in valid and v != acc.narrator:
            save_account_override(acc_id, narrator=v)
            n += 1
    return RedirectResponse(f"/contas?msg={quote(f'Vozes guardadas ({n} alterada(s)).')}", 303)


@app.post("/contas/{acc_id}/testar")
def account_test(request: Request, acc_id: str):
    from urllib.parse import quote
    from .. import health
    if not request.state.user.is_admin or acc_id not in accounts():
        return _forbidden()
    acc = accounts()[acc_id]
    ok, text = health.test_account(acc)
    key = "msg" if ok else "erro"
    return RedirectResponse(f"/contas?{key}={quote(accounts()[acc_id].name + ': ' + text)}", 303)


@app.post("/contas/verificar")
def accounts_check_all(request: Request):
    from urllib.parse import quote
    from .. import health
    if not request.state.user.is_admin:
        return _forbidden()
    res = health.check_all(alert=False)
    bad = [r["name"] for r in res.values() if not r["ok"]]
    text = f"Verificadas {len(res)} ligações: " + ("todas a funcionar." if not bad else f"com problemas: {', '.join(bad)}.")
    return RedirectResponse(f"/contas?{'msg' if not bad else 'erro'}={quote(text)}", 303)


@app.post("/contas/{acc_id}/desligar")
def account_unlink(request: Request, acc_id: str):
    from urllib.parse import quote
    from .. import envfile
    from .. import meta_connect as mc
    if not request.state.user.is_admin or acc_id not in accounts():
        return _forbidden()
    acc = accounts()[acc_id]
    if acc.platform == "tiktok":
        from .. import tiktok_connect as tc
        envfile.set_env(tc.unlink(acc), root=ROOT)
    elif acc.platform == "youtube":
        from .. import youtube_connect as yc
        envfile.set_env(yc.unlink(acc), root=ROOT)
    else:
        envfile.set_env(mc.unlink(acc), root=ROOT)
    return RedirectResponse(f"/contas?msg={quote(accounts()[acc_id].name + ': desligada.')}", 303)


# ---------------- LinkedIn
@app.get("/contas/linkedin/ligar")
def linkedin_login(request: Request, app_: str = Query("perfil", alias="app")):
    from .. import linkedin_connect as lc
    if not request.state.user.is_admin:
        return _forbidden("Só o administrador liga as contas.")
    app_ = "pagina" if app_ == "pagina" else "perfil"
    if not lc.configured(app_):
        what = "da 2.ª app (página)" if app_ == "pagina" else "do LinkedIn"
        return RedirectResponse(f"/contas?erro=Primeiro+preencha+o+Client+ID+e+o+Client+Secret+{what.replace(' ', '+')}+em+⚙+Configurar", 303)
    state = secrets.token_urlsafe(24)
    r = RedirectResponse(lc.login_url(_base_url(request) + "/contas/linkedin/callback", state, app_), 303)
    r.set_cookie("li_state", f"{state}|{app_}", max_age=900, httponly=True, samesite="lax",
                 secure=os.environ.get("DASHBOARD_HTTPS", "") == "1")
    return r


@app.get("/contas/linkedin/callback")
def linkedin_callback(request: Request, code: str = "", state: str = "", error: str = "", error_description: str = ""):
    from urllib.parse import quote
    from .. import envfile
    from .. import linkedin_connect as lc
    if not request.state.user.is_admin:
        return _forbidden("Só o administrador liga as contas.")
    if error or not code:
        return RedirectResponse(f"/contas?erro={quote('O LinkedIn não autorizou: ' + (error_description or error or 'cancelado'))}", 303)
    saved_state, _, app_ = request.cookies.get("li_state", "").partition("|")
    if not state or not hmac.compare_digest(state, saved_state):
        return RedirectResponse("/contas?erro=Pedido+expirado:+carregue+outra+vez+em+Ligar+com+o+LinkedIn", 303)
    redirect = _base_url(request) + "/contas/linkedin/callback"
    try:
        if app_ == "pagina":
            updates, info = lc.connect_org(lc.exchange(code, redirect, "pagina"))
            text = ("Páginas encontradas: " + ", ".join(o["name"] for o in info["orgs"]) + "."
                    if info["orgs"] else "Não encontrei páginas de que seja administrador.")
            if updates:
                text += " Página da Carretos Group ligada."
        else:
            updates, info = lc.connect_member(lc.exchange(code, redirect, "perfil"))
            text = f"LinkedIn de {info['name']} ligado."
        envfile.set_env(updates, root=ROOT)
    except lc.WrongAccount as exc:                     # outra conta LinkedIn: nada foi guardado
        return RedirectResponse(f"/contas?erro={quote(str(exc))}", 303)
    except Exception as exc:  # noqa: BLE001
        log.exception("linkedin callback")
        return RedirectResponse(f"/contas?erro={quote('Não foi possível ligar o LinkedIn: ' + str(exc))}", 303)
    r = RedirectResponse(f"/contas?msg={quote(text)}", 303)
    r.delete_cookie("li_state")
    return r


@app.post("/contas/linkedin/associar")
def linkedin_associate(request: Request, urn: str = Form("")):
    from urllib.parse import quote
    from .. import envfile
    from .. import linkedin_connect as lc
    if not request.state.user.is_admin:
        return _forbidden("Só o administrador liga as contas.")
    try:
        envfile.set_env(lc.link_org(urn), root=ROOT)
    except ValueError as exc:
        return RedirectResponse(f"/contas?erro={quote(str(exc))}", 303)
    return RedirectResponse("/contas?msg=Página+do+LinkedIn+ligada.", 303)


@app.post("/contas/{acc_id}/tiktok-teste")
def tiktok_test_draft(request: Request, acc_id: str):
    me = request.state.user
    if not me.is_admin or acc_id not in accounts() or accounts()[acc_id].platform != "tiktok":
        return _forbidden()
    jobs.enqueue("tiktok-teste", ["--account", acc_id], f"Teste de rascunho TikTok · {accounts()[acc_id].name}",
                 user_id=me.id)
    return RedirectResponse("/tarefas", 303)


# ---------------- TikTok (cada conta autoriza à parte)
@app.get("/contas/tiktok/ligar")
def tiktok_login(request: Request, conta: str = ""):
    from .. import tiktok_connect as tc
    if not request.state.user.is_admin:
        return _forbidden("Só o administrador liga as contas.")
    if conta not in accounts() or accounts()[conta].platform != "tiktok":
        return _forbidden("Conta TikTok desconhecida.")
    if not tc.configured():
        return RedirectResponse("/contas?erro=Primeiro+preencha+o+Client+key+e+o+Client+secret+da+TikTok+em+⚙+Configurar", 303)
    state = secrets.token_urlsafe(24)
    r = RedirectResponse(tc.login_url(_base_url(request) + "/contas/tiktok/callback", state), 303)
    r.set_cookie("tt_state", f"{state}|{conta}", max_age=900, httponly=True, samesite="lax",
                 secure=os.environ.get("DASHBOARD_HTTPS", "") == "1")
    return r


@app.get("/contas/tiktok/callback")
def tiktok_callback(request: Request, code: str = "", state: str = "", error: str = "", error_description: str = ""):
    from urllib.parse import quote
    from .. import envfile
    from .. import tiktok_connect as tc
    if not request.state.user.is_admin:
        return _forbidden("Só o administrador liga as contas.")
    if error or not code:
        return RedirectResponse(f"/contas?erro={quote('A TikTok não autorizou: ' + (error_description or error or 'cancelado'))}", 303)
    saved_state, _, conta = request.cookies.get("tt_state", "").partition("|")
    if not state or not hmac.compare_digest(state, saved_state) or conta not in accounts():
        return RedirectResponse("/contas?erro=Pedido+expirado:+carregue+outra+vez+em+Ligar+esta+conta", 303)
    acc = accounts()[conta]
    try:
        tok = tc.exchange(code, _base_url(request) + "/contas/tiktok/callback")
        user = tc.user_info(tok["access_token"])
        tc.backfill_identities(skip=acc.id)
        ok, got = tc.check_identity(acc, user)
        if not ok:                                   # NÃO grava o token numa conta errada
            r = RedirectResponse(f"/contas?erro={quote(f'O TikTok autorizou @{got.lstrip(chr(64))}, não @{acc.handle}. Mude de conta em tiktok.com e tente outra vez.')}", 303)
            r.delete_cookie("tt_state")
            return r
        envfile.set_env(tc.link(acc, tok, user), root=ROOT)
        tc.mark_duplicates()
    except Exception as exc:  # noqa: BLE001
        log.exception("tiktok callback")
        from ..redact import redact
        return RedirectResponse(f"/contas?erro={quote('Não foi possível ligar ' + acc.name + ': ' + redact(str(exc))[:300])}", 303)
    who = ("@" + user["username"].lstrip("@")) if user.get("username") else f"«{user.get('display_name') or '?'}»"
    r = RedirectResponse(f"/contas?msg={quote(acc.name + ' ligada (' + who + ', confirmado pelo TikTok).')}", 303)
    r.delete_cookie("tt_state")
    return r


@app.post("/contas/{acc_id}/youtube-teste")
def youtube_test_upload(request: Request, acc_id: str):
    me = request.state.user
    if not me.is_admin or acc_id not in accounts() or accounts()[acc_id].platform != "youtube":
        return _forbidden()
    jobs.enqueue("youtube-teste", ["--account", acc_id], f"Short de teste (privado) · {accounts()[acc_id].name}",
                 user_id=me.id)
    return RedirectResponse("/tarefas", 303)


@app.post("/contas/{acc_id}/youtube-comentarios")
def youtube_comments_now(request: Request, acc_id: str):
    from urllib.parse import quote
    from .. import youtube_inbox
    me = request.state.user
    if not me.can_reply(acc_id) or acc_id not in accounts() or accounts()[acc_id].platform != "youtube":
        return _forbidden()
    try:
        lines = youtube_inbox.poll(force=True)
    except Exception as exc:  # noqa: BLE001
        from ..redact import redact
        return RedirectResponse("/mensagens?erro=" + quote("YouTube: " + redact(str(exc))[:300]), 303)
    return RedirectResponse("/mensagens?ok=" + quote(lines[0] if lines else "YouTube: nada novo."), 303)


@app.post("/contas/{acc_id}/youtube-teste-apagar")
def youtube_test_delete(request: Request, acc_id: str):
    from urllib.parse import quote
    from .. import youtube_connect as yc
    from ..config import account_overrides, save_account_override
    me = request.state.user
    if not me.is_admin or acc_id not in accounts() or accounts()[acc_id].platform != "youtube":
        return _forbidden()
    acc = accounts()[acc_id]
    try:
        ids = yc.test_videos(acc)            # só vídeos «[TESTE] Carretos Studio» e privados, criados pelo Studio
        for vid in ids:
            yc.delete_video(acc, vid)
    except Exception as exc:  # noqa: BLE001
        from ..redact import redact
        return RedirectResponse("/contas?erro=" + quote("Não foi possível apagar o Short de teste: " + redact(str(exc))[:300]), 303)
    save_account_override(acc_id, yt_test_video=None)
    if not ids:
        return RedirectResponse("/contas?msg=" + quote("Não há Shorts de teste no canal (nada apagado)."), 303)
    return RedirectResponse("/contas?msg=" + quote(f"Apagado(s) do YouTube: {len(ids)} Short(s) de teste ({', '.join(ids)})."), 303)


# ---------------- YouTube (projeto Google Cloud próprio: carretos-studio-youtube)
@app.get("/contas/youtube/ligar")
def youtube_login(request: Request, conta: str = "yt_carretosgroup", demo: str = "", email: str = ""):
    from .. import youtube_connect as yc
    if not request.state.user.is_admin:
        return _forbidden("Só o administrador liga as contas.")
    if conta not in accounts() or accounts()[conta].platform != "youtube":
        return _forbidden("Conta YouTube desconhecida.")
    if not yc.configured():
        return RedirectResponse("/contas?erro=Primeiro+preencha+o+Client+ID+e+o+Client+secret+do+YouTube+em+⚙+Configurar", 303)
    state = secrets.token_urlsafe(24)
    hint = email.strip() if users.valid_email(email) else ""
    url = yc.login_url(_base_url(request) + "/contas/youtube/callback", state, english=bool(demo), hint=hint)
    if demo:
        # página de preparação para o vídeo da verificação: mostra o endereço da Google (com o client_id) em letra
        # grande, porque a gravação do browser não apanha a barra de endereço
        r = HTMLResponse(
            "<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
            "<body style='background:#fff;color:#1D1D1F;font:18px/1.6 system-ui;max-width:1100px;margin:0 auto;padding:24px'>"
            "<h2 style='color:#6366F1'>Connect YouTube · Carretos Studio</h2>"
            "<p>Google OAuth request (client ID of the app «Carretos Studio», project carretos-studio-youtube):</p>"
            f"<p style='word-break:break-all;background:#F7F7F8;padding:12px;border:1px solid #ECECEF;font:15px monospace'>{_esc(url)}</p>"
            f"<p><b>client_id</b> = {_esc(os.environ.get('YT_CLIENT_ID', ''))}<br><b>scopes</b> = youtube.upload · "
            "youtube.force-ssl · yt-analytics.readonly</p>"
            f"<p><a href='{_esc(url)}' style='display:inline-block;background:linear-gradient(103deg,#7C4DEB,#5B5BD6 55%,#3A6FD8);color:#fff;padding:12px 20px;"
            "border-radius:8px;text-decoration:none;font-weight:700'>Continue to Google ›</a></p></body>")
    else:
        r = RedirectResponse(url, 303)
    r.set_cookie("yt_state", f"{state}|{conta}", max_age=900, httponly=True, samesite="lax",
                 secure=os.environ.get("DASHBOARD_HTTPS", "") == "1")
    return r


@app.get("/contas/youtube/callback")
def youtube_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    from urllib.parse import quote
    from .. import envfile
    from .. import youtube_connect as yc
    if not request.state.user.is_admin:
        return _forbidden("Só o administrador liga as contas.")
    if error or not code:
        return RedirectResponse(f"/contas?erro={quote('A Google não autorizou: ' + (error or 'cancelado'))}", 303)
    saved_state, _, conta = request.cookies.get("yt_state", "").partition("|")
    if not state or not hmac.compare_digest(state, saved_state) or conta not in accounts():
        return RedirectResponse("/contas?erro=Pedido+expirado:+carregue+outra+vez+em+Ligar+o+YouTube", 303)
    acc = accounts()[conta]
    try:
        envfile.set_env(yc.link(acc, yc.exchange(code, _base_url(request) + "/contas/youtube/callback")), root=ROOT)
    except Exception as exc:  # noqa: BLE001
        log.exception("youtube callback")
        from ..redact import redact
        return RedirectResponse(f"/contas?erro={quote('Não foi possível ligar ' + acc.name + ': ' + redact(str(exc))[:300])}", 303)
    r = RedirectResponse(f"/contas?msg={quote(acc.name + ' ligado. Os comentários seguem as regras das outras redes da Carretos.')}", 303)
    r.delete_cookie("yt_state")
    return r


def _ttb_rows() -> list[dict]:
    """Contas TikTok com comentários pela API for Business: nome e estado (ligada, desde quando, última leitura)."""
    from .. import tiktok_business as ttb
    accs = accounts()
    names = {"tt_carretosgroup": "Carretos Group", "tt_carretoclips": "Carreto Clips"}
    return [{"id": a, "name": names.get(a) or (accs[a].name if a in accs else a), "st": ttb.status(a)}
            for a in ttb.ALLOWED]


@app.get("/contas/tiktok-business/ligar")
def tiktok_business_login(request: Request, conta: str = "tt_carretosgroup"):
    """Ligar a conta TikTok (modo Empresa) à app TikTok for Business, para ler e responder a comentários."""
    from .. import tiktok_business as ttb
    if not request.state.user.is_admin:
        return _forbidden("Só o administrador liga as contas.")
    if not ttb.allowed(conta):
        return _forbidden("Só as contas TikTok da Carretos Group e da Carreto Clips.")
    if not ttb.configured():
        return RedirectResponse("/contas?erro=Primeiro+preencha+o+App+ID+e+o+App+Secret+do+TikTok+for+Business+em+⚙+Configurar", 303)
    state = secrets.token_urlsafe(24)
    r = RedirectResponse(ttb.login_url(_base_url(request) + ttb.CALLBACK_PATH, state), 303)
    r.set_cookie("ttb_state", f"{state}|{conta}", max_age=900, httponly=True, samesite="lax",
                 secure=os.environ.get("DASHBOARD_HTTPS", "") == "1")
    return r


@app.get("/contas/tiktok-business/callback")
def tiktok_business_callback(request: Request, code: str = "", auth_code: str = "", state: str = "", error: str = ""):
    from urllib.parse import quote
    from .. import envfile
    from .. import tiktok_business as ttb
    from ..redact import redact
    if not request.state.user.is_admin:
        return _forbidden("Só o administrador liga as contas.")
    code = auth_code or code
    if error or not code:
        return RedirectResponse(f"/contas?erro={quote('O TikTok não autorizou: ' + (error or 'cancelado'))}", 303)
    saved_state, _, conta = request.cookies.get("ttb_state", "").partition("|")
    if not state or not hmac.compare_digest(state, saved_state) or not ttb.allowed(conta):
        return RedirectResponse("/contas?erro=Pedido+expirado:+volte+a+carregar+em+Ligar+os+comentários+do+TikTok", 303)
    acc = accounts()[conta]
    try:
        envfile.set_env(ttb.exchange(code, _base_url(request) + ttb.CALLBACK_PATH, acc), root=ROOT)
        ok, txt = ttb.test(acc)
    except Exception as exc:  # noqa: BLE001
        log.exception("tiktok business callback")
        return RedirectResponse(f"/contas?erro={quote('Não foi possível ligar ' + acc.name + ': ' + redact(str(exc))[:300])}", 303)
    r = RedirectResponse(f"/contas?{'msg' if ok else 'erro'}={quote(acc.name + ' (comentários): ' + txt)}", 303)
    r.delete_cookie("ttb_state")
    return r


_LEGAL = {
    "privacidade": ("Política de privacidade", [
        "O Carretos Studio é a ferramenta interna da Carretos Group (ANTÓNIO DAVID GROU CARRETO, UNIPESSOAL, LDA) para "
        "criar, agendar e publicar conteúdos nas suas próprias contas de redes sociais e para gerir os comentários e as "
        "mensagens que essas contas recebem.",
        "Que dados tratamos: quando alguém comenta ou envia uma mensagem a uma conta nossa (Facebook, Instagram, "
        "LinkedIn, YouTube), recebemos o texto, o nome público ou nome de utilizador, o identificador da conta e a data. Usamos "
        "estes dados só para mostrar o comentário ou a mensagem à nossa equipa e responder (cada resposta é aprovada por "
        "uma pessoa). Não os vendemos e não os usamos para publicidade.",
        "#Prestadores de serviços",
        "Para funcionar, o Carretos Studio usa estes prestadores, que tratam os dados só por nossa conta e para o fim "
        "indicado: Hetzner Online GmbH (Alemanha e Finlândia), onde está o nosso servidor e são guardados os dados; "
        "Anthropic PBC (EUA), o serviço de inteligência artificial que recebe o texto do comentário ou da mensagem (e, "
        "quando necessário, o nome ou nome de utilizador) para sugerir uma resposta, que é sempre revista por uma pessoa; "
        "segundo os termos comerciais da Anthropic, estes dados não são usados para treinar modelos; Telegram FZ-LLC "
        "(Emirados Árabes Unidos e Países Baixos), que entrega à nossa equipa o aviso de cada comentário ou mensagem novo "
        "(nome ou nome de utilizador, texto e conta); Google LLC (Gmail, EUA), usado para enviar emails internos à nossa "
        "equipa (por exemplo, avisos de pedidos de parceria, com o nome e o texto do comentário) e para ler os avisos de "
        "mensagens do LinkedIn. Não partilhamos estes dados com mais ninguém.",
        "Das nossas próprias contas lemos também a lista de Páginas e contas profissionais que gerimos (incluindo as dos "
        "portefólios empresariais), as nossas publicações e as estatísticas agregadas dessas publicações (alcance, "
        "visualizações, gostos, comentários, partilhas), para planear e avaliar os conteúdos.",
        "As autorizações das redes sociais (chaves de acesso) ficam guardadas só no nosso servidor e não são partilhadas. "
        "O acesso pode ser retirado a qualquer momento no Carretos Studio (Contas → Desligar) ou nas definições de "
        "aplicações de cada rede social; ao desligar, as chaves dessa conta são apagadas do servidor.",
        "Guardamos os comentários e as mensagens enquanto forem úteis para o atendimento e no máximo 12 meses; depois são "
        "apagados automaticamente.",
        "#YouTube",
        "O Carretos Studio usa os Serviços da API do YouTube (YouTube API Services) para publicar vídeos no nosso canal, "
        "ler e responder aos comentários desse canal e ver as estatísticas dos nossos vídeos. Ao interagir com o nosso "
        "canal aplicam-se os Termos de Utilização do YouTube (https://www.youtube.com/t/terms) e a Política de "
        "Privacidade da Google (https://policies.google.com/privacy). Dos comentários guardamos o nome do canal de quem "
        "comenta, o identificador desse canal, o texto e a data, com as mesmas regras e prazos dos outros comentários. "
        "A autorização dada ao Carretos Studio pode ser retirada a qualquer momento em "
        "https://security.google.com/settings/security/permissions. Os comentários obtidos pela API do YouTube são "
        "apagados automaticamente ao fim de 30 dias, e todos os dados obtidos por essa API são apagados no prazo de 30 "
        "dias depois de a autorização ser retirada ou a pedido.",
        "#Eliminação de dados",
        "Pode pedir a eliminação dos seus dados (comentários e mensagens) enviando um email para davidcarreto@carretos.pt "
        "com o assunto \"Eliminar dados\" e a conta ou rede em causa. Apagamos no prazo de 30 dias e confirmamos por "
        "email. Também pode apagar o seu comentário na própria rede social.",
        "Contacto: davidcarreto@carretos.pt · WhatsApp 211 45 46 46.",
        "#Privacy policy (English)",
        "Carretos Studio is the internal tool of Carretos Group (ANTÓNIO DAVID GROU CARRETO, UNIPESSOAL, LDA) to create, "
        "schedule and publish content on its own social media accounts and to manage the comments and messages those "
        "accounts receive.",
        "Data we process: when someone comments on or messages one of our accounts (Facebook, Instagram, LinkedIn, "
        "YouTube), we receive the text, the public name or username, the account ID and the date. We use this data only to show the "
        "comment or message to our team and to reply (every reply is approved by a person). We do not sell it and do not "
        "use it for advertising.",
        "#Service providers",
        "To work, Carretos Studio uses these service providers, which process the data only on our behalf and for the "
        "stated purpose: Hetzner Online GmbH (Germany and Finland), which hosts our server and stores the data; Anthropic "
        "PBC (USA), the artificial intelligence service that receives the text of the comment or message (and, when "
        "needed, the name or username) to suggest a reply, which is always reviewed by a person; under Anthropic's "
        "commercial terms this data is not used to train models; Telegram FZ-LLC (United Arab Emirates and the "
        "Netherlands), which delivers to our team the notification of each new comment or message (name or username, "
        "text and account); Google LLC (Gmail, USA), used to send internal emails to our team (for example, notices of "
        "partnership requests, with the commenter's name and text) and to read LinkedIn message notifications. We do not "
        "share this data with anyone else.",
        "From our own accounts we also read the list of Pages and professional accounts we manage (including those in our "
        "business portfolios), our own posts and their aggregated statistics (reach, views, likes, comments, shares), to "
        "plan and evaluate our content.",
        "Social network access tokens are stored only on our server and are never shared. Access can be removed at any "
        "time in Carretos Studio (Accounts → Disconnect) or in each social network's app settings; tokens are then "
        "deleted from our server.",
        "We keep comments and messages while useful for customer support, for a maximum of 12 months; after that they are "
        "deleted automatically.",
        "#YouTube (English)",
        "Carretos Studio uses YouTube API Services to publish videos on our channel, read and reply to comments on that "
        "channel and view the statistics of our videos. By interacting with our channel you are bound by the YouTube "
        "Terms of Service (https://www.youtube.com/t/terms); see also the Google Privacy Policy "
        "(https://policies.google.com/privacy). From comments we store the commenter's channel name, channel ID, text and "
        "date, under the same rules and retention as other comments. You can revoke Carretos Studio's access at any time "
        "at https://security.google.com/settings/security/permissions. Comments obtained through the YouTube API are "
        "deleted automatically after 30 days, and all data obtained through that API is deleted within 30 days after "
        "access is revoked or upon request.",
        "#Data deletion",
        "You can request deletion of your data by emailing davidcarreto@carretos.pt with the subject \"Delete my data\" "
        "and the account or network concerned. We delete it within 30 days and confirm by email. You can also delete your "
        "comment on the social network itself.",
        "Contact: davidcarreto@carretos.pt · WhatsApp +351 211 45 46 46."]),
    "termos": ("Termos de utilização", [
        "O Carretos Studio é uma ferramenta de uso interno da Carretos Group e só é usada pela sua equipa, com contas "
        "pessoais protegidas por palavra-passe.",
        "Só publica nas contas de redes sociais da própria Carretos Group, do David Carreto e das marcas do grupo, e "
        "apenas depois de aprovação de um responsável.",
        "A utilização das redes sociais através do Carretos Studio respeita os termos de cada rede (Meta, LinkedIn, TikTok e "
        "YouTube: https://www.youtube.com/t/terms).",
        "Contacto: WhatsApp 211 45 46 46."]),
}


@app.get("/sobre", response_class=HTMLResponse)
def about_page(request: Request):
    """Página inicial PÚBLICA (exigida pela Google para a verificação da app): o que é o Carretos Studio."""
    pt = ("O Carretos Studio é a ferramenta interna da Carretos Group (ANTÓNIO DAVID GROU CARRETO, UNIPESSOAL, LDA), "
          "rede de oficinas especialistas Mercedes-Benz em Portugal. A nossa equipa usa-o para preparar, aprovar e "
          "agendar publicações nas nossas próprias contas (Facebook, Instagram, LinkedIn, TikTok e YouTube) e para "
          "responder aos comentários e mensagens que essas contas recebem. Só a nossa equipa tem acesso.")
    en = ("Carretos Studio is the internal tool of Carretos Group (ANTÓNIO DAVID GROU CARRETO, UNIPESSOAL, LDA), a "
          "network of Mercedes-Benz specialist workshops in Portugal. Our team uses it to prepare, approve and schedule "
          "posts on our own accounts (Facebook, Instagram, LinkedIn, TikTok and YouTube) and to reply to the comments "
          "and messages those accounts receive. On YouTube it publishes our videos and Shorts, reads and replies to "
          "comments on our channel and shows our channel statistics. Only our team has access.")
    return HTMLResponse(
        "<!doctype html><html lang=pt-PT><meta charset=utf-8><meta name=viewport content='width=device-width'>"
        "<title>Carretos Studio · Carretos Group</title><body style='background:#fff;color:#1D1D1F;font:16px/1.6 system-ui;"
        "max-width:760px;margin:0 auto;padding:24px'><h1 style='color:#6366F1'>Carretos Studio</h1>"
        f"<p style='color:#6E6E73'>Carretos Group</p><p>{_esc(pt)}</p><h2 style='color:#6366F1;font-size:20px'>English</h2>"
        f"<p>{_esc(en)}</p><p><a style='color:#6366F1' href='/privacidade'>Política de privacidade / Privacy policy</a> · "
        "<a style='color:#6366F1' href='/termos'>Termos / Terms</a> · <a style='color:#6366F1' href='/login'>Entrar / "
        "Sign in (equipa / team)</a></p><p style='color:#6E6E73;font-size:14px'>Contacto / Contact: davidcarreto@carretos.pt"
        "</p></body></html>")


@app.get("/privacidade", response_class=HTMLResponse)
@app.get("/termos", response_class=HTMLResponse)
def legal_page(request: Request):
    title, paras = _LEGAL[request.url.path.strip("/")]
    def _block(p: str) -> str:
        if p.startswith("#"):                       # subtítulo (com âncora: #eliminacao, #data-deletion…)
            t = p[1:]
            anchor = {"Eliminação de dados": "eliminacao", "Data deletion": "data-deletion",
                      "Privacy policy (English)": "english",
                      "Prestadores de serviços": "prestadores", "Service providers": "service-providers",
                      "YouTube": "youtube", "YouTube (English)": "youtube-en"}.get(t, "")
            return f"<h2 id='{anchor}' style='color:#6366F1;font-size:20px;margin-top:28px'>{_esc(t)}</h2>"
        return f"<p>{_esc(p)}</p>"
    body = "".join(_block(p) for p in paras)
    return HTMLResponse(f"<!doctype html><html lang=pt-PT><meta charset=utf-8><meta name=viewport content='width=device-width'>"
                        f"<title>{title} · Carretos Studio</title><body style='background:#fff;color:#1D1D1F;font:16px/1.6 "
                        f"system-ui;max-width:760px;margin:0 auto;padding:24px'><h1 style='color:#6366F1'>{title}</h1>"
                        f"<p style='color:#6E6E73'>Carretos Studio · Carretos Group</p>{body}</body></html>")


@app.get("/publico/{name}")
def public_file(name: str):
    """Ficheiros que o Instagram/Facebook vão buscar ao publicar (nomes de 32 carateres impossíveis de adivinhar)."""
    # zip (fotos do treino do rosto) e wav/mp3 (voz do lip-sync): o fal.ai também vai buscar ficheiros aqui
    if not _re.fullmatch(r"[0-9a-f]{32}\.(jpg|jpeg|png|mp4|mov|zip|wav|mp3)", name):
        return HTMLResponse("não encontrado", 404)
    f = DATA_DIR / "publico" / name
    if not f.exists():
        return HTMLResponse("não encontrado", 404)
    return FileResponse(f)


# ------------------------------------------------------------------ para publicar à mão
@app.get("/manual", response_class=HTMLResponse)
def manual_page(request: Request, ok: str = "", retirada: str = ""):
    """Posts em modo assistido (Facebook pessoal, página LinkedIn, TikTok recusado) e rascunhos do TikTok por
    publicar: legenda para copiar, ficheiros para descarregar e "Já publiquei"."""
    me = request.state.user
    clause, args = _visible_clause(me)
    with connect() as conn:
        rows = [_post_view(conn, r) for r in conn.execute(
            f"SELECT * FROM posts WHERE status IN ('assist_sent','tiktok_draft') AND {clause} "
            "ORDER BY scheduled_at DESC, id DESC LIMIT 60", args)]
    return _render(request, "manual.html", {"posts": rows, "ok": ok, "retirada": retirada, "page": "manual",
                                            "tg_ok": notify_enabled()})


@app.post("/manual/{pid}/publicado")
def manual_done(request: Request, pid: int, link: str = Form("")):
    me = request.state.user
    with connect() as conn:
        row = get_post(conn, pid)
        if not me.can_create(row["account_id"]):
            return _forbidden("Nesta conta só tens acesso para ver.")
        fields = {"status": "published", "error": None}
        if link.strip().startswith("http"):
            fields["remote_url"] = link.strip()
        update_post(conn, pid, _by=me.id, **fields)
    return RedirectResponse("/manual?ok=1", 303)


@app.post("/manual/{pid}/retirar")
def manual_withdraw(request: Request, pid: int):
    """Retira uma publicação de «Publicar à mão» SEM a publicar: estado «retirada» (withdrawn). Não conta como
    publicada (métricas, histórico, resumo semanal) e não apaga ficheiros. Só quem tem «Aprovar» nessa conta."""
    me = request.state.user
    with connect() as conn:
        row = get_post(conn, pid)
        if not row:
            return HTMLResponse("não encontrado", 404)
        if not me.can_approve(row["account_id"]):
            return _forbidden("Para retirar é preciso ter «Aprovar» nesta conta.")
        if row["status"] not in ("assist_sent", "tiktok_draft"):
            return RedirectResponse("/manual", 303)
        update_post(conn, pid, _by=me.id, status="withdrawn")
    return RedirectResponse("/manual?retirada=1", 303)


# ------------------------------------------------------------------ respostas automáticas (webhooks da Meta)
@app.get("/webhooks/meta")
def meta_webhook_verify(request: Request):
    from .. import inbox
    q = request.query_params
    if q.get("hub.mode") == "subscribe" and hmac.compare_digest(q.get("hub.verify_token", ""), inbox.verify_token()):
        return PlainTextResponse(q.get("hub.challenge", ""))
    return PlainTextResponse("token inválido", 403)


@app.post("/webhooks/meta")
async def meta_webhook(request: Request):
    from .. import inbox
    body = await request.body()
    ok = inbox.valid_signature(body, request.headers.get("x-hub-signature-256", ""))
    try:
        payload = json.loads(body or b"{}")
    except ValueError:
        payload = None
    inbox.log_event(payload if ok else None, ok)            # diagnóstico: o que a Meta envia (sem tokens)
    if not ok:
        return PlainTextResponse("assinatura inválida", 403)
    try:
        inbox.receive(payload or {})
    except Exception:  # noqa: BLE001 — responder sempre 200 para a Meta não desativar o webhook
        log.exception("webhook meta")
    return PlainTextResponse("ok")


def _approver_names(rows: list[dict]) -> dict:
    out = {}
    for r in rows:
        if r.get("approved_by") and r["approved_by"] not in out:
            u = users.load(r["approved_by"])
            out[r["approved_by"]] = (u.name or u.username) if u else f"utilizador {r['approved_by']}"
    return out


def _li_calls() -> dict:
    from .. import linkedin_connect as lc, linkedin_inbox as li
    used, budget = li.calls_today(), li.daily_budget()
    # os pedidos dos comentários também passam pelo total; o total nunca é menor (antes desta contagem existir,
    # ou com dois processos a escrever ao mesmo tempo, podia ficar atrás)
    total = max(lc.calls_today_total(), used)
    free = max(0, lc.MEMBER_DAILY_LIMIT - total - max(0, budget - used))
    return {"total": total, "limit": lc.MEMBER_DAILY_LIMIT, "comments": used, "budget": budget, "publish": free,
            "next": li.next_poll_at()}


def _li_mail_addr() -> str:
    try:
        from .. import linkedin_mail
        return linkedin_mail.receive_address(create=True)
    except Exception:  # noqa: BLE001
        return ""


def _service_state(name: str) -> str:
    import subprocess
    try:
        return subprocess.run(["systemctl", "is-active", name], capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def _net_status(accs) -> dict:
    """Estado da ligação dos comentários nas redes que não são da Meta (TikTok e YouTube), por conta."""
    out = {}
    for a in accs:
        try:
            if a.platform == "tiktok":
                out[a.id] = "TikTok for Business: " + __import__("carretos_social.tiktok_business", fromlist=["x"]).status(a)["text"]
            elif a.platform == "youtube":
                out[a.id] = "YouTube: " + __import__("carretos_social.youtube_inbox", fromlist=["x"]).status(a)["text"]
        except Exception as exc:  # noqa: BLE001
            out[a.id] = f"estado indisponível ({type(exc).__name__})"
    return out


@app.get("/mensagens", response_class=HTMLResponse)
def inbox_page(request: Request, ok: str = "", erro: str = ""):
    from .. import inbox
    me = request.state.user
    accs = [a for a in inbox.eligible_accounts() if me.can_see(a.id)]
    with connect() as conn:
        ids = [a.id for a in accounts().values() if me.can_see(a.id)]
        # filtro (ex.: para gravar o vídeo da Meta sem mostrar outros clientes): ?conta=<id>&desde=AAAA-MM-DD
        conta, desde = request.query_params.get("conta", ""), request.query_params.get("desde", "")
        if conta:
            ids = [i for i in ids if i == conta]
        only_auto = " AND approved_via='auto'" if request.query_params.get("auto") else ""
        rows = [dict(r) for r in conn.execute(
            f"SELECT * FROM inbox WHERE account_id IN ({','.join('?' * len(ids)) or 'NULL'}) AND created_at >= ?"
            f"{only_auto} ORDER BY id DESC LIMIT 100", [*ids, desde or "0"])] if ids else []
    names = {a.id: a.name for a in accounts().values()}
    return _render(request, "mensagens.html", {
        "accs": [(a, inbox.account_settings(a.id)) for a in accs], "net_st": _net_status(accs), "rows": rows, "names": names, "ok": ok,
        "erro": erro, "page": "mensagens", "callback": _base_url(request) + "/webhooks/meta",
        "verify": (inbox.verify_token()[:4] + "…") if me.is_admin else "", "test": None,
        "events": inbox.recent_events()[:30] if me.is_admin else [],
        "li_minutes": __import__("carretos_social.linkedin_inbox", fromlist=["x"]).interval_minutes(),
        "li_calls": _li_calls(),
        "li_mail": __import__("carretos_social.linkedin_mail", fromlist=["x"]).enabled(),
        "li_mail_addr": _li_mail_addr() if me.is_admin else "",
        "correio": _service_state("carretos-correio") if me.is_admin else "",
        "imap_user": os.environ.get("IMAP_USER", "") if me.is_admin else "",
        "li_last": __import__("carretos_social.linkedin_inbox", fromlist=["x"]).last_round(),
        "mail_minutes": __import__("carretos_social.linkedin_mail", fromlist=["x"]).interval_minutes(),
        "approvers": _approver_names(rows),
        "meta_diag": inbox.last_meta_diagnose() if me.is_admin else {},
        "meta_sw": inbox.meta_switch(),
        "pc_state": __import__("carretos_social.poucos_canais", fromlist=["x"]).state(),
        "pc_repeat": __import__("carretos_social.poucos_canais", fromlist=["x"]).repeat_label(),
        "pc_welcome": __import__("carretos_social.poucos_canais", fromlist=["x"]).welcome_months(),
        "li_pending": __import__("carretos_social.linkedin_mail", fromlist=["x"]).pending_open(),
        "li_alerts": __import__("carretos_social.linkedin_mail", fromlist=["x"]).alerts_log(20) if me.is_admin else []})


@app.get("/mensagens/poucos-canais", response_class=HTMLResponse)
def poucos_canais_page(request: Request, msg: str = "", erro: str = "", ler: str = "1"):
    """Regra «Poucos canais»: levantamento por conta (lido pela API, só leitura), textos e interruptor."""
    from .. import poucos_canais as pc
    if not request.state.user.is_admin:
        return _forbidden("Só o administrador vê e liga a regra.")
    rows = pc.survey(read_api=ler == "1")
    return _render(request, "poucos_canais.html", {"page": "mensagens", "rows": rows, "st": pc.state(),
                                                   "greeting": pc.greeting_text(), "msg": msg, "erro": erro})


@app.post("/mensagens/poucos-canais/interruptor")
def poucos_canais_switch(request: Request, on: str = Form("")):
    from urllib.parse import quote
    from .. import poucos_canais as pc
    me = request.state.user
    if not me.is_admin:
        return _forbidden()
    n = pc.set_enabled(on == "sim", by=me.name)
    txt = (f"Regra «Poucos canais» LIGADA. {n} proposta(s) de resposta a mensagens privadas substituídas pela resposta "
           "fixa (nada enviado).") if on == "sim" else "Regra «Poucos canais» desligada: volta o funcionamento anterior."
    return RedirectResponse(f"/mensagens/poucos-canais?ler=0&msg={quote(txt)}", 303)


@app.post("/mensagens/poucos-canais/saudacao/{acc_id}")
def poucos_canais_greeting(request: Request, acc_id: str):
    from urllib.parse import quote
    from .. import poucos_canais as pc
    from ..redact import redact
    if not request.state.user.is_admin or acc_id not in accounts():
        return _forbidden()
    try:
        t = pc.apply_greeting(accounts()[acc_id])
        return RedirectResponse(f"/mensagens/poucos-canais?msg={quote(accounts()[acc_id].name + ': saudação aplicada: ' + t)}", 303)
    except Exception as exc:  # noqa: BLE001
        body = getattr(getattr(exc, "response", None), "text", "") or str(exc)
        return RedirectResponse(f"/mensagens/poucos-canais?erro={quote('A saudação falhou: ' + redact(body)[:200])}", 303)


@app.post("/mensagens/meta/interruptor")
def inbox_meta_switch(request: Request, ligar: str = Form("")):
    from urllib.parse import quote
    from .. import inbox
    me = request.state.user
    if not me.is_admin:
        return _forbidden("Ligar e desligar o Facebook/Instagram é só para administradores.")
    inbox.set_meta_on(ligar == "1", by=me.name)
    msg = ("Facebook/Instagram LIGADO: os comentários e mensagens novos voltam a entrar (os de quando esteve desligado "
           "não entram)." if ligar == "1" else
           "Facebook/Instagram DESLIGADO: o Studio não lê, não avisa e não responde a comentários nem mensagens da Meta. "
           "As publicações agendadas continuam.")
    return RedirectResponse(f"/mensagens?ok={quote(msg)}", 303)


@app.post("/mensagens/conta/{acc_id}")
def inbox_toggle(request: Request, acc_id: str, enabled: str = Form(""), private: str = Form(""),
                 modo: str = Form(""), limite: str = Form("")):
    from urllib.parse import quote
    from .. import inbox
    from ..db import now as _now
    me = request.state.user
    if not me.is_admin:
        return _forbidden("O modo das respostas automáticas só é mudado por quem tem acesso total.")
    if acc_id not in accounts():               # conta inexistente: 404 sem gravar nada
        return _not_found_page(request, f"Conta desconhecida: {acc_id}.")
    before = inbox.account_settings(acc_id)
    fields = {"enabled": bool(enabled), "private": bool(private)}
    if modo in ("propor", "simples"):
        fields["mode"] = modo
        if modo == "simples" and enabled:
            inbox.mark_auto_started()
    if limite.strip().isdigit():
        fields["limit"] = min(500, int(limite))
    if enabled and not before.get("enabled"):
        fields["enabled_at"] = _now()           # não responde a comentários anteriores a este momento
    inbox.save_account_settings(acc_id, **fields)
    state = ("ligadas (" + ("propõe e espera pela aprovação" if inbox.account_settings(acc_id)["mode"] == "propor"
                            else "responde sozinho ao simples") + ")") if enabled else "desligadas"
    return RedirectResponse(f"/mensagens?ok={quote(accounts()[acc_id].name + ': respostas automáticas ' + state + '.')}", 303)


@app.post("/mensagens/subscrever/{acc_id}")
def inbox_subscribe(request: Request, acc_id: str):
    from urllib.parse import quote
    from .. import inbox
    if not request.state.user.is_admin or acc_id not in accounts():
        return _forbidden()
    if accounts()[acc_id].platform not in ("facebook_page", "instagram"):
        return RedirectResponse(f"/mensagens?erro={quote(accounts()[acc_id].name + ': esta rede não é da Meta (a ligação faz-se em Contas).')}", 303)
    try:
        pid = inbox.subscribe(accounts()[acc_id])
    except Exception as exc:  # noqa: BLE001
        return RedirectResponse(f"/mensagens?erro={quote(accounts()[acc_id].name + ': ' + str(exc))}", 303)
    return RedirectResponse(f"/mensagens?ok={quote(accounts()[acc_id].name + f': a Meta passa a enviar os comentários e as mensagens (Página {pid}).')}", 303)


@app.post("/mensagens/linkedin/existentes")
def inbox_linkedin_existing(request: Request):
    """Traz os comentários já existentes (últimos 30 dias) da página LinkedIn, só como propostas."""
    from urllib.parse import quote
    from .. import linkedin_inbox
    me = request.state.user
    if not me.can_reply(linkedin_inbox.ORG_ACCOUNT):
        return _forbidden()
    try:
        lines = linkedin_inbox.poll(include_old=True)
    except Exception as exc:  # noqa: BLE001
        from ..redact import redact
        return RedirectResponse("/mensagens?erro=" + quote("LinkedIn: " + redact(str(exc))[:500]), 303)
    return RedirectResponse("/mensagens?ok=" + quote("LinkedIn: " + (lines[0] if lines else "nada a ler")
                                                     + ". Os comentários trazidos ficam à espera de aprovação."), 303)


@app.get("/mensagens/testes", response_class=HTMLResponse)
def inbox_tests_page(request: Request):
    from .. import autoreply
    if not request.state.user.is_admin:
        return _forbidden()
    return _render(request, "testar_respostas.html", {"page": "mensagens", "t": autoreply.test_results(),
                                                      "ai": bool(os.environ.get("SOCIAL_ANTHROPIC_API_KEY"))})


@app.post("/mensagens/testes")
def inbox_tests_run(request: Request):
    import threading as _th
    from .. import autoreply
    if not request.state.user.is_admin:
        return _forbidden()
    cur = autoreply.test_results()
    if not (cur and not cur.get("done") and cur.get("rows") is not None and len(cur["rows"]) < cur.get("total", 0)):
        _th.Thread(target=autoreply.run_tests, daemon=True).start()
    return RedirectResponse("/mensagens/testes", 303)


@app.get("/mensagens/item/{iid}", response_class=HTMLResponse)
def inbox_item(request: Request, iid: int, acao: str = ""):
    me = request.state.user
    with connect() as conn:
        row = conn.execute("SELECT * FROM inbox WHERE id=?", (iid,)).fetchone()
    if not row:
        resp = _render(request, "nao_existe.html", {"page": "mensagens"})
        resp.status_code = 404
        return resp
    if not me.can_see(row["account_id"] or ""):
        return _forbidden()
    from .. import inbox
    if row["kind"] == "message" and not row["author"] and row["network"] in inbox.META_NETWORKS:
        name = inbox.sender_name(accounts().get(row["account_id"]), row["author_id"] or "")   # mensagens antigas
        if name:
            with connect() as conn:
                conn.execute("UPDATE inbox SET author=? WHERE id=?", (name, iid))
                row = conn.execute("SELECT * FROM inbox WHERE id=?", (iid,)).fetchone()
    approver = ""
    if row["approved_by"]:
        u = users.load(row["approved_by"])
        approver = (u.name or u.username) if u else f"utilizador {row['approved_by']}"
    return _render(request, "mensagem_item.html", {"r": dict(row), "acao": acao, "page": "mensagens", "approver": approver,
                                                   "acc": accounts().get(row["account_id"]),
                                                   "link": inbox.post_link(row),
                                                   "can_approve": me.can_reply(row["account_id"] or ""),
                                                   "name_reason": inbox.name_reason(row["author_id"] or "")
                                                   if me.is_admin and row["kind"] == "message" and not row["author"]
                                                   else ""})


@app.post("/mensagens/item/{iid}")
def inbox_item_action(request: Request, iid: int, acao: str = Form(...), texto: str = Form(""),
                      origem: str = Form("dashboard")):
    from urllib.parse import quote
    from .. import inbox
    me = request.state.user
    with connect() as conn:
        row = conn.execute("SELECT * FROM inbox WHERE id=?", (iid,)).fetchone()
    if not row or not me.can_reply(row["account_id"] or ""):
        return _forbidden("Responder a comentários e mensagens é para quem tem a permissão «Responder» nesta conta.")
    try:
        if acao == "ignorar":
            inbox.ignore(iid)
            msg = f"Comentário #{iid}: ignorado (não responde)."
        elif acao == "apagar":
            inbox.delete_reply(iid, me.name)
            msg = f"Comentário #{iid}: a resposta foi apagada da rede social."
        else:
            inbox.approve(iid, texto if texto.strip() else None, user_id=me.id, via=origem)
            msg = f"Comentário #{iid}: resposta enviada."
    except Exception as exc:  # noqa: BLE001
        from ..redact import redact
        return RedirectResponse(f"/mensagens/item/{iid}?erro=" + quote(redact(str(exc))[:500]), 303)
    return RedirectResponse("/mensagens?ok=" + quote(msg), 303)


@app.get("/mensagens/linkedin/tratada/{mid}", response_class=HTMLResponse)
def linkedin_dm_done_page(request: Request, mid: str):
    from .. import linkedin_mail
    m = next((x for x in linkedin_mail.pending_all() if x["id"] == mid), None)
    if not m:
        return RedirectResponse("/mensagens?erro=Essa+mensagem+do+LinkedIn+já+não+existe", 303)
    return _render(request, "linkedin_tratada.html", {"m": m, "page": "mensagens"})


@app.post("/mensagens/linkedin/tratada/{mid}")
def linkedin_dm_done(request: Request, mid: str):
    from urllib.parse import quote
    from .. import linkedin_mail
    me = request.state.user
    if not (me.is_admin or me.can_reply("li_carretosgroup") or me.can_see("li_davidcarreto")):
        return _forbidden()
    ok = linkedin_mail.mark_done(mid, me.name)
    return RedirectResponse("/mensagens?ok=" + quote("Mensagem do LinkedIn marcada como respondida: sem mais lembretes."
                                                     if ok else "Já estava marcada como respondida."), 303)


@app.post("/mensagens/linkedin/emails")
def inbox_linkedin_mail_check(request: Request):
    """Verifica agora a caixa de email (avisos de mensagens do LinkedIn)."""
    from urllib.parse import quote
    from .. import linkedin_mail
    if not request.state.user.is_admin:
        return _forbidden()
    if not linkedin_mail.enabled():
        return RedirectResponse("/mensagens?erro=" + quote("Ligue primeiro em ⚙ Configurar → 'LinkedIn · avisar no Telegram as mensagens privadas' = sim."), 303)
    try:
        lines = linkedin_mail.poll()
    except Exception as exc:  # noqa: BLE001
        from ..redact import redact
        return RedirectResponse("/mensagens?erro=" + quote("Caixa de email: " + redact(str(exc))[:400]), 303)
    return RedirectResponse("/mensagens?ok=" + quote("Caixa de email verificada: " + (lines[0] if lines else "nenhuma mensagem nova do LinkedIn") + "."), 303)


@app.post("/mensagens/meta/diagnostico")
def inbox_meta_diag(request: Request):
    """Só leitura: o que a Meta está configurada para enviar (app e cada Página)."""
    from urllib.parse import quote
    from .. import inbox
    if not request.state.user.is_admin:
        return _forbidden()
    try:
        inbox.meta_diagnose()
    except Exception as exc:  # noqa: BLE001
        from ..redact import redact
        return RedirectResponse("/mensagens?erro=" + quote("Diagnóstico da Meta: " + redact(str(exc))[:400]), 303)
    return RedirectResponse("/mensagens?ok=" + quote("Diagnóstico da Meta atualizado (em baixo).") + "#meta-diag", 303)


@app.post("/mensagens/token-webhook")
def inbox_verify_token_copy(request: Request):
    """Token de verificação do webhook da Meta (só administrador, a pedido, para copiar; não fica na página)."""
    from .. import inbox
    if not request.state.user.is_admin:
        return _forbidden()
    return PlainTextResponse(inbox.verify_token(), headers={"Cache-Control": "no-store"})


@app.post("/mensagens/testar", response_class=HTMLResponse)
def inbox_test(request: Request, conta: str = Form(...), tipo: str = Form("comment"), texto: str = Form(""),
               quem: str = Form(""), situacao: str = Form("primeira"), anexo: str = Form(""), privadas: str = Form("0")):
    """Simulador: mostra o que o Studio faria. NUNCA envia nada."""
    from .. import inbox
    me = request.state.user
    if conta not in accounts() or not me.can_see(conta):
        return _forbidden()
    acc = accounts()[conta]
    quem = quem.strip() or ("cliente_exemplo" if acc.platform == "instagram" else "João Silva")
    from .. import autoreply
    kind = "message" if tipo == "message" else "comment"
    full = " ".join(x for x in (texto.strip(), {"foto": "[📷 foto]", "autocolante": "[autocolante]",
                                                "partilha": "[🔗 partilha]"}.get(anexo, "")) if x)
    n_priv = int(privadas) if privadas in ("0", "1", "5") else 0
    res = inbox.simulate(acc, kind, full, quem, situacao, n_priv)
    cat = res.get("categoria") or ""
    page = inbox_page(request)
    page.context["test"] = {"conta": conta, "tipo": tipo, "texto": texto, "quem": quem, "platform": acc.platform,
                            "situacao": situacao, "anexo": anexo, **res,
                            "cat_name": autoreply.CATEGORIES.get(cat, ("", {"primeira_mensagem": "1.ª mensagem",
                                "primeira_mensagem_ig": "1.ª mensagem (Instagram)", "depois_primeira": "depois da 1.ª mensagem"}
                                .get(cat, cat)))[1]}
    return tpl.TemplateResponse(request, "mensagens.html", page.context)


@app.get("/media/{mid}")
def media(request: Request, mid: int):
    me = request.state.user
    with connect() as conn:
        row = conn.execute("SELECT path FROM media WHERE id=?", (mid,)).fetchone()
        if not (me.is_admin and me.is_owner):  # só media ligada a publicações de contas a que a pessoa tem acesso
            posts = conn.execute("SELECT account_id, media_ids, cover_id FROM posts").fetchall()
            allowed = any(me.can_see(p["account_id"]) and (mid in json.loads(p["media_ids"] or "[]")
                                                            or p["cover_id"] == mid) for p in posts)
            if not allowed:
                return _forbidden()
    if not row or not Path(row["path"]).exists():
        return HTMLResponse("não encontrado", 404)
    return FileResponse(row["path"])


CREATE_TYPES = ("zero", "rosto", "imagem", "carrossel", "texto")   # «Criar com IA» (Fase 3): sem os tipos de edição


_PEDIDO_CUE = re.compile(
    r"^\s*(olha|ol[aá]|ouve|ei|preciso|quero|queria|gostava|podes|podias|consegues|conseguias|cria|crie|criar|"
    r"faz|fa[çc]a|fazer|faz-me|cria-me|ajuda|ajuda-me|tu)\b|\bque tu\b|\bquero que\b|\bpodes\b|\bconsegues\b|"
    r"\b(cria|crie|faz|fa[çc]a)-?me\b", re.I)
_PEDIDO_OBJ = re.compile(r"\b(imagem|imagens|v[íi]deo|v[íi]deos|story|stories|carrossel|publica[çc][ãa]o|post|reel|"
                         r"legenda|foto|fotografia)\b", re.I)


def looks_like_agent_request(text: str) -> bool:
    """O texto do «Tema ou mensagem» parece um pedido ao agente («Olha, quero que tu cries uma imagem para stories»)
    e não o tema/frase da publicação? (14/12/2026: ditado no campo errado criou rascunhos com o pedido literal.)"""
    t = (text or "").strip()
    return bool(t) and bool(_PEDIDO_CUE.search(t)) and bool(_PEDIDO_OBJ.search(t))


def _create_music_opts() -> list[dict]:
    from ..media import music_library as ml
    try:
        return ml.options("", 0)
    except Exception:  # noqa: BLE001 — sem biblioteca, a escolha fica só com «automática», categorias e «sem»
        return []


@app.get("/criar", response_class=HTMLResponse)
def create_page(request: Request, erro: str = "", form: dict | None = None, custo: dict | None = None,
                msg: str = "", pedido_agente: bool = False):
    """«Criar com IA»: formulário à esquerda e o agente à direita (no telemóvel, separadores Criar | Agente).
    Os tipos de edição (Editar vídeo meu, Juntar vídeos, Vídeos + fotos) saíram do ecrã; o código e as rotas ficam."""
    from .assistant import history
    from ..media import rosto
    me = request.state.user
    contas = [accounts()[a] for a in me.creatable_accounts]
    contas_grupos = [(g, [a for a in contas if a.group == g["id"]]) for g in groups()]
    from ..media.montage_mixed import uploads_list
    form = form or {"tipo": "zero"}
    if form.get("tipo") not in CREATE_TYPES:
        form["tipo"] = "zero"
    fotos = uploads_list("image")[:200]          # fotografias já carregadas (imagem e carrossel; opcional)
    return _render(request, "create.html", {"page": "create", "contas": contas, "erro": erro, "msg": msg,
                                            "carregados": fotos,
                                            "form": form, "custo": custo, "msgs": history(me),
                                            "pedido_agente": pedido_agente, "music_opts": _create_music_opts(),
                                            "rosto_pessoais": sorted(rosto.PERSONAL), "rosto_ok": me.is_admin,
                                            "contas_grupos": [(g, cs) for g, cs in contas_grupos if cs]})


def _save_uploads(files: list[UploadFile]) -> list[str]:
    folder = DATA_DIR / "uploads" / datetime.now().strftime("%Y%m%d_%H%M%S")
    paths = []
    for f in files:
        if not getattr(f, "filename", None):
            continue
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / Path(f.filename).name
        with open(dest, "wb") as out:
            shutil.copyfileobj(f.file, out)
        paths.append(str(dest))
    return paths


@app.get("/criar/horas")
def create_best_times(request: Request, contas: str = "", dia: str = ""):
    """Melhor hora de cada conta escolhida (para preencher o formulário de Criar)."""
    from .. import multi
    me = request.state.user
    ids = [c for c in contas.split(",") if c in accounts() and me.can_create(c)]
    return JSONResponse(multi.suggest(ids, dia))


def _inner_args(tipo: str, conta: str, tema: str, segundos: int, texto: str, paths: list[str],
                som: str = "musica", musica: str = "", texto_slides: str = "") -> tuple[str, list[str], str]:
    """(comando, argumentos, nome da tarefa) para criar numa conta."""
    from ..media.montage_mixed import is_image
    if tipo == "zero":
        return ("create-video", ["--account", conta, "--topic", tema, "--seconds", str(segundos),
                                 *(["--music", musica] if musica else [])], f"Vídeo do zero: {tema[:50]}")
    if tipo == "editar" and len(paths) == 1:
        return ("edit-video", [paths[0], "--account", conta, "--seconds", str(segundos), "--fill", "crop",
                               *(["--goal", tema] if tema else [])], f"Editar vídeo: {Path(paths[0]).name}")
    if tipo in ("editar", "montagem", "mista"):     # vários vídeos/fotos: edição com cortes (plano primeiro)
        n_f = sum(is_image(p) for p in paths)
        return ("plano-cortes", [*paths, "--account", conta, "--seconds", str(segundos), "--som", som,
                                 *(["--goal", tema] if tema else [])],
                f"Plano de cortes: {len(paths) - n_f} vídeos" + (f" + {n_f} fotos" if n_f else ""))
    fotos = [p for p in paths if is_image(p)]     # fotografias carregadas (estilo «Escuro premium»: sem texto)
    if tipo == "carrossel":
        frases = [x.strip() for x in (texto or tema).splitlines() if x.strip()]
        return "carrossel-frases", ["--account", conta, *sum((["--frase", x] for x in frases), []),
                                    *sum((["--foto", f] for f in fotos), []),
                                    *(["--slide-text", texto_slides] if texto_slides else [])], f"Carrossel de {len(frases)} frases"
    return ("image", ["quote", "--account", conta, "--text", texto or tema, *(["--photo", fotos[0]] if fotos else [])],
            "Imagem com frase")


@app.post("/criar")
async def create(request: Request):
    import json as _json
    from .. import multi
    me = request.state.user
    form = await request.form()
    tipo = str(form.get("tipo", "zero"))
    tema, texto = str(form.get("tema", "")), str(form.get("texto", ""))
    try:
        segundos = int(form.get("segundos") or 35)
    except ValueError:
        segundos = 35
    contas = [str(c) for c in form.getlist("contas")] or ([str(form.get("conta"))] if form.get("conta") else [])
    contas = [c for c in dict.fromkeys(contas) if c in accounts()]
    keep = {"tipo": tipo, "contas": contas, "tema": texto or tema, "segundos": segundos, "som": str(form.get("som") or "musica"),
            "texto_slides": _slide_text(form),
            "musica": str(form.get("musica") or "")}
    if not contas:
        return create_page(request, "Escolha pelo menos uma conta.", keep)
    bad = [accounts()[c].name for c in contas if not me.can_create(c)]
    if bad:
        return _forbidden("Não tem permissão para criar em: " + ", ".join(bad))
    when = {c: str(form.get(f"quando_{c}") or "").strip() for c in contas}
    # Campo enviado vazio = o utilizador apagou a hora → rascunho SEM data (05/12/2026). Só se sugere a melhor hora
    # quando o campo nem veio no formulário (ex.: página sem JavaScript).
    when.update({c: v for c, v in multi.suggest([c for c in contas if f"quando_{c}" not in form]).items()})
    if form.get("pedido_ok") != "1" and looks_like_agent_request(texto or tema):
        # parece um pedido ao agente escrito/ditado no campo do formulário: não cria nada sem confirmação
        return create_page(request, "", keep, pedido_agente=True)
    if tipo == "rosto":
        return _create_face(request, me, form, contas, keep)
    if tipo == "texto":
        from ..db import add_post
        from ..media.formats import kinds_for
        from ..scheduler import parse_dt
        txt = (texto or tema).strip()
        ok = [c for c in contas if "text" in kinds_for(accounts()[c].platform)]
        if not txt:
            return create_page(request, "Escreva o texto da publicação.", keep)
        if not ok:
            return create_page(request, ("Esta conta não aceita" if len(contas) == 1 else "Nenhuma das contas escolhidas "
                                        "aceita") + " publicações só de texto (use LinkedIn ou Facebook).", keep)
        with connect() as conn:
            ids = [add_post(conn, account_id=c, format="text", caption=txt[:3000], status="draft",
                            title=txt.splitlines()[0][:60], scheduled_at=parse_dt(when[c]).isoformat() if when[c] else None)
                   for c in ok]
        out = [accounts()[c].name for c in contas if c not in ok]
        if out:     # 16/12/2026: nunca deixar contas de fora sem avisar
            from urllib.parse import quote as _q
            return RedirectResponse("/aprovar?msg=" + _q(
                f"Criadas {len(ids)} publicação(ões) só de texto. ⚠ Ficaram de fora (não aceitam publicações só de "
                f"texto): {', '.join(out)}. Para essas, use uma imagem ou um vídeo."), 303)
        return RedirectResponse(f"/post/{ids[0]}" if len(ids) == 1 else "/aprovar", 303)
    paths = []
    if tipo in ("editar", "montagem", "mista"):
        from ..media.montage_mixed import is_image, resolve_upload
        chosen = [x for x in str(form.get("ordem") or "").splitlines() if x.strip()]
        chosen += [str(x) for x in form.getlist("existentes") if str(x) not in chosen]
        keep["existentes"] = chosen
        existing = [resolve_upload(x) for x in chosen]
        if any(p is None for p in existing):
            return create_page(request, "Um dos ficheiros escolhidos já não existe.", keep)
        paths = [str(p) for p in existing] + _save_uploads(form.getlist("ficheiros"))
        if not paths:
            return create_page(request, "Escolha pelo menos um vídeo (ou fotos, em «Vídeos + fotos»).", keep)
        if tipo == "editar" and len(paths) == 1 and is_image(paths[0]):
            return create_page(request, "Para editar escolha um vídeo (fotos: use «Vídeos + fotos» ou «Carrossel»).", keep)
        if (tipo != "editar" or len(paths) > 1) and not 2 <= len(paths) <= 12:
            return create_page(request, f"A montagem com cortes junta 2 a 12 vídeos e fotos (escolheu {len(paths)}).", keep)
        if all(is_image(p) for p in paths):
            return create_page(request, "Junte pelo menos um vídeo às fotos (só fotos: use «Carrossel»).", keep)
    if tipo in ("imagem", "carrossel"):                    # fotografias opcionais (estilo «Escuro premium»)
        from ..media.montage_mixed import is_image, resolve_upload
        chosen = [x for x in str(form.get("ordem") or "").splitlines() if x.strip()]
        chosen += [str(x) for x in form.getlist("existentes") if str(x) not in chosen]
        existing = [resolve_upload(x) for x in chosen]
        paths = [str(p) for p in existing if p is not None and is_image(p)]
        paths += [p for p in _save_uploads(form.getlist("ficheiros")) if is_image(p)]
    if tipo == "carrossel":
        n = len([x for x in (texto or tema).splitlines() if x.strip()])
        if not 2 <= n <= 10:
            return create_page(request, f"Um carrossel de frases leva 2 a 10 frases, uma por linha (escreveu {n}).", keep)
    for grupo in multi.groups_of(contas):                    # cada marca à parte (nunca mistura factos)
        kind, args, label = _inner_args(tipo, grupo[0], tema, segundos, texto, paths,
                                        "voz" if str(form.get("som")) == "voz" else "musica",
                                        str(form.get("musica") or "").strip(), _slide_text(form))
        if kind == "plano-cortes":                           # o plano vê-se antes; as contas e horas seguem com ele
            jobs.enqueue(kind, [*args, "--accounts", ",".join(grupo), "--when",
                                _json.dumps({c: when[c] for c in grupo})], label, user_id=me.id)
            continue
        if len(grupo) == 1 and tipo != "imagem":
            jobs.enqueue(kind, [*args, "--schedule", when[grupo[0]]] if when.get(grupo[0]) else args, label, user_id=me.id)
        else:
            names = ", ".join(accounts()[c].name.split("(")[-1].rstrip(")") for c in grupo)
            jobs.enqueue("multi", ["--accounts", ",".join(grupo), "--when",
                                   _json.dumps({c: when[c] for c in grupo}), "--", kind, *args],
                         f"{label} · {len(grupo)} conta(s): {names}", user_id=me.id)
    if tipo in ("editar", "montagem", "mista"):          # planos de cortes: vêem-se em Tarefas
        return RedirectResponse("/tarefas", 303)
    return RedirectResponse("/criar#progresso", 303)


def _slide_text(form) -> str:
    """«Texto nos slides» do formulário: auto | sim | nao (vazio = auto)."""
    v = str(form.get("texto_slides") or "").strip().lower()
    return v if v in ("sim", "nao") else ""


def _create_face(request: Request, me, form, contas: list[str], keep: dict):
    """«Com o meu rosto» (fal.ai, pago): 1.º envio mostra o custo; só com «Confirmar» entra na fila."""
    from .assistant import RostoRecusa, rosto_quote
    if not me.is_admin:
        return _forbidden("Criar com o rosto do David é só para o administrador.")
    formato = str(form.get("formato") or "video")
    keep.update(formato=formato, outra_conta=str(form.get("outra_conta") or ""), texto_slides=_slide_text(form),
                slides=str(form.get("slides") or "6"), frase=str(form.get("frase") or ""))
    if len(contas) != 1:
        return create_page(request, "Com o meu rosto: escolha uma só conta (cada criação tem o seu custo).", keep)
    tema = str(form.get("tema") or "").strip()
    if not tema and not keep["frase"]:
        return create_page(request, "Escreva o tema (ou a frase que diz para a câmara).", keep)
    try:
        slides = max(5, min(7, int(form.get("slides") or 6)))
    except ValueError:
        slides = 6
    try:
        q = rosto_quote(contas[0], formato, tema, keep["segundos"], slides, "", keep["frase"],
                        keep["outra_conta"] == "sim")
    except RostoRecusa as exc:
        return create_page(request, str(exc), keep)
    if form.get("confirmado") != "1":
        return create_page(request, "", keep, custo=q)
    args = q["args"] + (["--slide-text", _slide_text(form)] if formato == "carrossel" and _slide_text(form) else [])
    jobs.enqueue("rosto-criar", args, q["label"], user_id=me.id)
    return RedirectResponse("/criar#progresso", 303)


MAX_AUDIO_BYTES = 25 * 1024 * 1024  # ~3 minutos de voz chegam e sobram


@app.post("/transcrever")
def transcribe_audio(request: Request, audio: UploadFile = File(...), sessao: str = Form(""),
                     final: str = Form("1")):
    """Ditado por microfone (Assistente e Criar): o áudio é transcrito NO SERVIDOR (faster-whisper),
    não é enviado a serviços externos e é apagado logo a seguir.
    Com `sessao`, o texto vai sendo escrito enquanto se fala e as frases acabadas ficam guardadas: ao parar
    (`final=1`) só se transcrevem os últimos segundos, em vez da gravação inteira."""
    import tempfile
    from .. import dictation
    from ..media.video_editor import dictate, dictate_segments, load_audio
    data = audio.file.read(MAX_AUDIO_BYTES + 1)
    if not data:
        return JSONResponse({"erro": "Não recebi áudio."}, 400)
    if len(data) > MAX_AUDIO_BYTES:
        return JSONResponse({"erro": "Gravação demasiado longa (máx. ~3 minutos)."}, 413)
    suffix = Path(audio.filename or "voz.webm").suffix or ".webm"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=True) as tmp:
        tmp.write(data)
        tmp.flush()
        try:
            if dictation.valid_id(sessao):
                r = dictation.step(sessao, load_audio(tmp.name), final != "0", dictate_segments)
                return JSONResponse({"texto": r["texto"], "final": r["final"]})
            texto = dictate(tmp.name)
        except Exception as exc:  # noqa: BLE001
            if final == "0":
                return JSONResponse({"texto": "", "final": False})
            return JSONResponse({"erro": f"Não consegui transcrever: {exc}"}, 500)
    return JSONResponse({"texto": texto, "final": True})


@app.get("/tarefas", response_class=HTMLResponse)
def jobs_page(request: Request):
    me = request.state.user
    with connect() as conn:
        if me.is_admin:
            rows = conn.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT 30")
        else:
            rows = conn.execute("SELECT * FROM jobs WHERE created_by=? ORDER BY id DESC LIMIT 30", (me.id,))
        rows = [dict(r) for r in rows]
    import re as _re
    for r in rows:
        m = _re.search(r"Plano de cortes #(\d+)", r.get("log") or "")
        r["plano"] = int(m.group(1)) if m and r["status"] == "done" else None
    return _render(request, "jobs.html", {"jobs": rows, "page": "jobs"})


def _plan_for(request: Request, pid: int):
    from ..media import smart_cuts as sc
    plan = sc.load_plan(pid)
    if not plan:
        return _not_found_page(request, f"O plano de cortes #{pid} não existe.")
    if not request.state.user.can_create(plan.get("conta", "")):
        return _forbidden("Não tem permissão para criar nesta conta.")
    return plan


@app.get("/montagem/plano/{pid}", response_class=HTMLResponse)
def cut_plan_page(request: Request, pid: int, erro: str = ""):
    from ..media.smart_cuts import SOUND_MODES
    plan = _plan_for(request, pid)
    if not isinstance(plan, dict):
        return plan
    nomes = [accounts()[c].name for c in plan.get("contas", []) if c in accounts()]
    return _render(request, "plano_cortes.html", {"plan": plan, "nomes": nomes, "page": "create", "erro": erro,
                                                 "track": plan.get("track") or {}, "sons": SOUND_MODES})


def _replan_or_job(request: Request, plan: dict, pid: int, **kw):
    """Recalcula o plano logo (análises em cache); se não der, refaz em segundo plano."""
    import json as _json
    from ..media import smart_cuts as sc
    try:
        new = sc.replan(plan, **kw)
        sc.save_plan(new, pid)
        return RedirectResponse(f"/montagem/plano/{pid}", 303)
    except Exception as exc:  # noqa: BLE001
        tr = kw.get("track") or plan.get("track") or {}
        args = [*plan["items"], "--account", plan["conta"], "--seconds", str(int(kw.get("target") or plan["target"])),
                "--accounts", ",".join(plan.get("contas", [plan["conta"]])), "--when",
                _json.dumps(plan.get("quando") or {}), "--som", kw.get("som") or plan.get("som", "musica")]
        if tr.get("id"):
            args += ["--music", tr["id"]]
        if plan.get("goal"):
            args += ["--goal", plan["goal"]]
        jobs.enqueue("plano-cortes", args, f"Plano de cortes (refeito: {str(exc)[:60]})", user_id=request.state.user.id)
        return RedirectResponse("/tarefas", 303)


@app.post("/montagem/plano/{pid}/criar")
async def cut_plan_create(request: Request, pid: int):
    import json as _json
    plan = _plan_for(request, pid)
    if not isinstance(plan, dict):
        return plan
    me = request.state.user
    contas = [c for c in plan.get("contas", [plan["conta"]]) if c in accounts() and me.can_create(c)] or [plan["conta"]]
    when = plan.get("quando") or {}
    args = ["--plan", str(pid), "--account", contas[0]]
    if not plan.get("track"):
        args.append("--no-music")
    label = f"Montagem com cortes (plano #{pid}, {len(plan['cuts'])} cortes, {plan['total']:.0f} s)"
    if len(contas) == 1:
        jobs.enqueue("montagem-cortes", [*args, "--schedule", when[contas[0]]] if when.get(contas[0]) else args,
                     label, user_id=me.id)
    else:
        jobs.enqueue("multi", ["--accounts", ",".join(contas), "--when", _json.dumps({c: when.get(c, "") for c in contas}),
                               "--", "montagem-cortes", *args], f"{label} · {len(contas)} conta(s)", user_id=me.id)
    return RedirectResponse("/tarefas", 303)


@app.post("/montagem/plano/{pid}/refazer")
async def cut_plan_redo(request: Request, pid: int):
    plan = _plan_for(request, pid)
    if not isinstance(plan, dict):
        return plan
    form = await request.form()
    try:
        secs = max(8, min(90, int(form.get("segundos") or plan["target"])))
    except ValueError:
        secs = int(plan["target"])
    return _replan_or_job(request, plan, pid, target=secs)


@app.post("/montagem/plano/{pid}/som")
async def cut_plan_sound(request: Request, pid: int):
    from ..media.smart_cuts import SOUND_MODES
    plan = _plan_for(request, pid)
    if not isinstance(plan, dict):
        return plan
    form = await request.form()
    som = str(form.get("som") or "musica")
    return _replan_or_job(request, plan, pid, som=som if som in SOUND_MODES else "musica")


@app.get("/montagem/plano/{pid}/musica", response_class=HTMLResponse)
def cut_plan_music(request: Request, pid: int):
    from ..media import music_library as ml
    plan = _plan_for(request, pid)
    if not isinstance(plan, dict):
        return plan
    cur = (plan.get("track") or {}).get("id", "")
    return _render(request, "plano_musica.html", {"plan": plan, "page": "create",
                                                 "alts": ml.alternatives(cur, 3), "track": plan.get("track") or {}})


@app.post("/montagem/plano/{pid}/musica")
async def cut_plan_music_set(request: Request, pid: int):
    from ..media import music_library as ml
    plan = _plan_for(request, pid)
    if not isinstance(plan, dict):
        return plan
    form = await request.form()
    t = ml.get_track(str(form.get("faixa") or ""))
    if not t:
        return RedirectResponse(f"/montagem/plano/{pid}?erro=Faixa+não+encontrada", 303)
    return _replan_or_job(request, plan, pid, track=ml.ensure_analysed(t))


@app.get("/musica/ouvir/{tid}")
def music_listen(request: Request, tid: str, segundos: int = 0):
    """A faixa inteira, ou (com ?segundos=N) o TRECHO que vai para a story/vídeo: começa perto do momento forte,
    com entrada e saída suaves — é o que se ouve no leitor ao lado do Aprovar e no «Criar»."""
    from ..media import music_library as ml
    t = ml.get_track(tid)
    if not t or not Path(t["file"]).exists():
        return PlainTextResponse("faixa desconhecida", status_code=404)
    if segundos <= 0:
        return FileResponse(t["file"], media_type="audio/mpeg" if t["file"].endswith(".mp3") else None)
    try:
        return FileResponse(ml.excerpt(t, max(5, min(60, segundos))), media_type="audio/mpeg")
    except Exception as exc:  # noqa: BLE001
        return PlainTextResponse(f"não consegui preparar o trecho: {exc}", status_code=500)


@app.get("/texto/previa/{name}")
def text_preview(request: Request, name: str):
    """Pré-visualização do texto/legendas por cima de um vídeo (fotograma .jpg ou 3 s .mp4), feita pelo agente."""
    from ..media import text_styles as ts
    if not re.fullmatch(r"[A-Za-z0-9_\-]{1,80}\.(jpg|mp4)", name):
        return PlainTextResponse("pré-visualização desconhecida", status_code=404)
    f = ts.preview_dir() / name
    if not f.is_file():
        return PlainTextResponse("pré-visualização desconhecida (faz outra)", status_code=404)
    return FileResponse(f, media_type="image/jpeg" if name.endswith(".jpg") else "video/mp4")


@app.get("/musica", response_class=HTMLResponse)
def music_page(request: Request, msg: str = ""):
    from ..media import music_library as ml
    tracks = ml.all_tracks()
    cats = [(k, v, [t for t in tracks if t.get("category") == k]) for k, v in ml.CATEGORIES.items()]
    return _render(request, "musica.html", {"page": "create", "cats": cats, "msg": msg,
                                           "pasta": str(ml.music_dir())})


@app.post("/musica/carregar")
async def music_upload(request: Request):
    import tempfile
    from ..media import music_library as ml
    me = request.state.user
    if not me.creatable_accounts:
        return _forbidden()
    form = await request.form()
    f = form.get("ficheiro")
    if not getattr(f, "filename", None):
        return RedirectResponse("/musica?msg=Escolha+um+ficheiro+de+música", 303)
    with tempfile.TemporaryDirectory() as td:
        dest = Path(td) / Path(f.filename).name
        with open(dest, "wb") as out:
            shutil.copyfileobj(f.file, out)
        try:
            t = ml.add_track(dest, str(form.get("titulo") or ""), str(form.get("categoria") or ""),
                             str(form.get("fonte") or ""), str(form.get("licenca") or ""))
        except Exception as exc:  # noqa: BLE001
            from urllib.parse import quote
            return RedirectResponse("/musica?msg=" + quote(f"Não juntei a faixa: {exc}"), 303)
    from urllib.parse import quote
    return RedirectResponse("/musica?msg=" + quote(f"Faixa «{t['title']}» junta à categoria {ml.CATEGORIES[t['category']]} "
                                                    f"({t['bpm']:.0f} BPM, drop aos {t['drop']:.1f} s)"), 303)


@app.post("/musica/gerar-impacto")
def music_generate(request: Request):
    jobs.enqueue("musica-impacto", [], "Gerar faixas «Impacto»", user_id=request.state.user.id)
    return RedirectResponse("/tarefas", 303)


@app.get("/assistente")
def chat_page(request: Request):
    """O «Assistente» passou para dentro de «Criar com IA» (Fase 3): mesma conversa, mesmo histórico."""
    return RedirectResponse("/criar#agente", 303)


@app.post("/assistente")
def chat_send(request: Request, mensagem: str = Form(...)):
    from .assistant import reply
    try:
        text = reply(mensagem, request.state.user)
    except Exception as exc:  # noqa: BLE001
        text = f"Ocorreu um erro: {exc}"
    return JSONResponse({"reply": text})


# ------------------------------------------------------------------ equipa (só administrador)
def _invite(request: Request, uid: int, email: str, name: str, temp: str, novo: bool) -> bool:
    """Envia o convite / a reposição por email, se o envio estiver configurado. Devolve True se enviou."""
    if not (email and mailer.configured()):
        return False
    token = users.create_reset_token(uid)
    link = f"{_base_url(request)}/repor?codigo={token}"
    assunto = "Convite para o dashboard" if novo else "Repor a palavra-passe"
    corpo = (f"Olá {name},\n\n" +
             ("Foste convidado/a para o dashboard das redes sociais.\n" if novo else
              "O administrador pediu a reposição da tua palavra-passe.\n") +
             f"Define a tua palavra-passe neste link (válido {users.RESET_MINUTES} min, uso único):\n\n{link}\n\n"
             f"Endereço do dashboard: {_base_url(request)}\n")
    try:
        mailer.send(email, assunto, corpo)
        return True
    except Exception:  # noqa: BLE001
        return False


@app.get("/equipa", response_class=HTMLResponse)
def team_page(request: Request, msg: str = "", senha: str = "", quem: str = ""):
    me = request.state.user
    if not me.can_manage_team:
        return _forbidden()
    with connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM users ORDER BY is_admin DESC, active DESC, name")]
    people = [{**r, "u": users.load(r["id"]) if r["active"] else None} for r in rows]
    ativos = sum(1 for r in rows if r["active"])
    tabelas = [(g, accs, [p for p in people if p["active"]]) for g, accs in accounts_by_group()]
    for p in people:
        p["resumo"] = users.summary(p["u"]) if p["u"] else "desativado"
    return _render(request, "team.html", {"people": people, "tabelas": tabelas, "msg": msg, "senha": senha,
                                          "quem": quem, "ativos": ativos, "max_users": users.MAX_USERS,
                                          "email_ok": mailer.configured(), "page": "team",
                                          "owner": users.owner_id()})


@app.post("/equipa/novo")
def team_new(request: Request, username: str = Form(...), name: str = Form(...), email: str = Form(...)):
    if not request.state.user.can_manage_team:
        return _forbidden()
    if not users.valid_email(email):
        return RedirectResponse("/equipa?msg=email_invalido", 303)
    temp = secrets.token_urlsafe(9)
    try:
        uid = users.create(username, name, temp, must_change=True, email=email)   # sem acesso a nenhuma conta
    except users.LimitError:
        return RedirectResponse("/equipa?msg=limite", 303)
    except ValueError:
        return RedirectResponse("/equipa?msg=email_repetido", 303)
    except Exception:  # noqa: BLE001 — utilizador repetido
        return RedirectResponse("/equipa?msg=repetido", 303)
    if _invite(request, uid, users.normalize_email(email), name, temp, novo=True):
        return RedirectResponse(f"/equipa?msg=convite_enviado&quem={username}", 303)
    return RedirectResponse(f"/equipa?msg=criado&quem={username}&senha={temp}", 303)


@app.post("/equipa/permissoes/{grupo}")
async def team_levels(request: Request, grupo: str):
    """Grava a tabela de permissões de UM grupo (linhas = utilizadores, colunas = contas do grupo)."""
    if not request.state.user.is_admin:
        return _forbidden()
    form = await request.form()
    contas = [a.id for g, accs in accounts_by_group() if g["id"] == grupo for a in accs]
    with connect() as conn:
        uids = [r["id"] for r in conn.execute("SELECT id FROM users WHERE active=1 AND is_admin=0")]
    for uid in uids:
        levels = {acc: str(form.get(f"lvl_{uid}_{acc}", "nenhum")) for acc in contas}
        users.set_levels(uid, levels, only_accounts=contas)
    return RedirectResponse(f"/equipa?msg=permissoes#grupo-{grupo}", 303)


@app.get("/equipa/{uid}/acessos", response_class=HTMLResponse)
def team_person(request: Request, uid: int, msg: str = ""):
    me = request.state.user
    if not me.can_manage_team:
        return _forbidden()
    if not me.may_edit(users.load(uid)) and uid != me.id:
        return _forbidden("Quem gere a equipa sem acesso total só altera pessoas sem acesso total nem «Gerir a equipa».")
    with connect() as conn:
        r = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not r:
        return RedirectResponse("/equipa", 303)
    return _render(request, "team_person.html", {
        "p": dict(r), "u": users.load(uid) if r["active"] else None, "grupos": accounts_by_group(),
        "PERMS": users.PERMS, "owner": users.owner_id(), "msg": msg, "page": "team",
        "email_ok": mailer.configured(), "tg": request.query_params.get("tg", ""),
        "tg_ready": bool(os.environ.get("TELEGRAM_BOT_TOKEN")),
        "tg_person": users.load(uid) if r["active"] else None, "tg_self": uid == me.id,
        "tg_main": _tg_main(users.load(uid) if r["active"] else None)})


@app.post("/equipa/{uid}/acessos")
async def team_person_save(request: Request, uid: int):
    me = request.state.user
    target = users.load(uid)
    if not me.can_manage_team or not me.may_edit(target):
        return _forbidden()
    if not target or target.is_admin:
        return RedirectResponse(f"/equipa/{uid}/acessos", 303)       # acesso total: não há o que escolher
    form = await request.form()
    perms = {acc: {k for k, _, _ in users.PERMS if form.get(f"p_{acc}_{k}")} for acc in accounts()}
    if not me.is_admin:
        # só pode dar (ou tirar) as permissões que ele próprio tem; as outras ficam como estavam
        perms = {acc: (chosen & me.perms_of(acc)) | (target.perms_of(acc) - me.perms_of(acc))
                 for acc, chosen in perms.items()}
    users.set_account_perms(uid, perms)
    return RedirectResponse(f"/equipa/{uid}/acessos?msg=guardado", 303)


@app.post("/equipa/{uid}")
async def team_update(request: Request, uid: int):
    me = request.state.user
    if not me.can_manage_team:
        return _forbidden()
    form = await request.form()
    action = form.get("action", "")
    target = users.load(uid)
    if not me.is_admin:
        if action in ("total_on", "total_off", "equipa_on", "equipa_off"):
            return _forbidden("Só quem tem acesso total dá o acesso total ou a permissão «Gerir a equipa».")
        with connect() as conn:
            raw = conn.execute("SELECT is_admin, can_manage_team FROM users WHERE id=?", (uid,)).fetchone()
        if not raw or raw["is_admin"] or raw["can_manage_team"] or uid == me.id:
            return _forbidden("Quem gere a equipa sem acesso total só altera pessoas sem acesso total nem «Gerir a equipa».")
    if action in ("equipa_on", "equipa_off"):
        if uid == users.owner_id() or (target and target.is_admin):
            return RedirectResponse(f"/equipa/{uid}/acessos", 303)
        users.set_manage_team(uid, action == "equipa_on")
        return RedirectResponse(f"/equipa/{uid}/acessos?msg={action}", 303)
    if action == "apagar":
        if uid == me.id:
            return _forbidden("Não se pode apagar a si próprio.")
        try:
            name = users.delete(uid)
        except ValueError as exc:
            return _forbidden(str(exc))
        from urllib.parse import quote
        return RedirectResponse(f"/equipa?msg=apagado&quem={quote(name)}", 303)
    if uid == users.owner_id() and uid != me.id and action in ("senha", "desativar", "total_off", "email"):
        return _forbidden("O dono do Carretos Studio só pode ser alterado por ele próprio.")
    if action == "senha":
        temp = secrets.token_urlsafe(9)
        users.set_password(uid, temp, must_change=True)
        if target and _invite(request, uid, target.email, target.name, temp, novo=False):
            return RedirectResponse(f"/equipa?msg=reposicao_enviada&quem={target.username}", 303)
        return RedirectResponse(f"/equipa?msg=senha&quem={target.username if target else ''}&senha={temp}", 303)
    if action in ("desativar", "ativar"):
        if uid == me.id:
            return _forbidden("Não te podes desativar a ti próprio.")
        try:
            users.set_active(uid, action == "ativar")
        except users.LimitError:
            return RedirectResponse("/equipa?msg=limite", 303)
        return RedirectResponse("/equipa", 303)
    if action in ("total_on", "total_off"):
        if uid == me.id:
            return _forbidden("Não podes mudar o teu próprio acesso total.")
        if not target:
            return RedirectResponse("/equipa", 303)
        try:
            users.set_admin(uid, action == "total_on")
        except ValueError:
            return RedirectResponse("/equipa?msg=ultimo_admin", 303)
        return RedirectResponse(f"/equipa/{uid}/acessos?msg={action}", 303)
    if action == "email":
        email = str(form.get("email", ""))
        if not users.valid_email(email):
            return RedirectResponse("/equipa?msg=email_invalido", 303)
        try:
            users.set_email(uid, email)
        except ValueError:
            return RedirectResponse("/equipa?msg=email_repetido", 303)
        return RedirectResponse("/equipa?msg=email_ok", 303)
    return RedirectResponse("/equipa", 303)


@app.get("/conta", response_class=HTMLResponse)
def my_account(request: Request, ok: str = "", primeira: str = "", tg: str = ""):
    return _render(request, "account.html", {"ok": ok, "primeira": primeira or request.state.user.must_change,
                                             "tg": tg, "tg_ready": bool(os.environ.get("TELEGRAM_BOT_TOKEN")),
                                             "tg_person": request.state.user, "tg_self": True,
                                             "tg_main": _tg_main(request.state.user)})


def _tg_main(person) -> bool:
    """O dono (David) recebe tudo no chat principal do Studio (⚙ Configurar → Telegram), sem ligar nada."""
    return bool(person and person.id == users.owner_id() and os.environ.get("TELEGRAM_CHAT_ID")
                and not person.telegram_chat)


def _telegram_action(target, action: str, back: str, allow_link: bool):
    """Ligar (só a própria pessoa), desligar e enviar aviso de teste. O código nunca vai para o endereço nem para
    os registos: o link aparece só nesta resposta."""
    from .. import team_telegram as tt
    if action == "ligar" and allow_link:
        url = tt.new_link(target.id)
        if not url:
            return RedirectResponse(back + "?tg=sem_bot#telegram", 303)
        return _TGLink(url)
    if action == "desligar":
        tt.unlink(target.id)
        return RedirectResponse(back + "?tg=desligado#telegram", 303)
    if action == "teste":
        if _tg_main(target):
            try:
                tt.send_to(tt.owner_chat(), "Teste: o Telegram principal do Carretos Studio está a funcionar.")
            except Exception:  # noqa: BLE001
                return RedirectResponse(back + "?tg=erro_teste#telegram", 303)
            return RedirectResponse(back + "?tg=teste_ok#telegram", 303)
        if not target.telegram_chat:
            return RedirectResponse(back + "?tg=sem_chat#telegram", 303)
        try:
            tt.send_to(target.telegram_chat, f"Teste: o Telegram de <b>{target.name}</b> está ligado ao Carretos Studio. "
                                              "Aqui vão chegar os avisos das publicações das suas contas.")
        except Exception:  # noqa: BLE001
            return RedirectResponse(back + "?tg=erro_teste#telegram", 303)
        return RedirectResponse(back + "?tg=teste_ok#telegram", 303)
    return RedirectResponse(back, 303)


@app.post("/conta/telegram")
def my_telegram(request: Request, action: str = Form("")):
    me = users.load(request.state.user.id)
    resp = _telegram_action(me, action, "/conta", allow_link=True)
    if isinstance(resp, _TGLink):
        return _render(request, "account.html", {"ok": "", "primeira": False, "tg": "link", "tg_link": resp.url,
                                                 "tg_ready": True, "tg_person": me, "tg_self": True, "tg_main": False})
    return resp


@app.post("/equipa/{uid}/telegram")
def team_telegram(request: Request, uid: int, action: str = Form("")):
    me = request.state.user
    target = users.load(uid)
    if not target or not me.can_manage_team or (not me.may_edit(target) and uid != me.id):
        return _forbidden()
    if action == "ligar" and uid != me.id:
        return _forbidden("Cada pessoa liga o seu próprio Telegram (em «A minha conta»).")
    if action == "ligar":
        return RedirectResponse("/conta#telegram", 303)
    return _telegram_action(target, action, f"/equipa/{uid}/acessos", allow_link=False)


class _TGLink:
    def __init__(self, url: str):
        self.url = url



@app.post("/conta")
def my_account_save(request: Request, atual: str = Form(...), nova: str = Form(""), confirmar: str = Form(""),
                    email: str = Form("")):
    me = request.state.user
    if not users.authenticate(me.username, atual):
        return RedirectResponse("/conta?ok=erro", 303)
    if email.strip() and users.normalize_email(email) != me.email:
        if not users.valid_email(email):
            return RedirectResponse("/conta?ok=email_invalido", 303)
        try:
            users.set_email(me.id, email)
        except ValueError:
            return RedirectResponse("/conta?ok=email_repetido", 303)
    if nova or me.must_change:
        if len(nova) < 8 or nova != confirmar or nova == atual:
            return RedirectResponse("/conta?ok=erro", 303)
        users.set_password(me.id, nova, must_change=False)
    if not users.load(me.id).email:
        return RedirectResponse("/conta?ok=falta_email", 303)
    return RedirectResponse("/conta?ok=1", 303)


# ------------------------------------------------------------------ configuração (chaves)
CONFIG_FIELDS = [  # (variável, rótulo, secreta)
    ("SOCIAL_ANTHROPIC_API_KEY", "Chave da IA", True),
    ("ELEVENLABS_API_KEY", "Chave da ElevenLabs", True),
    ("ELEVENLABS_VOICE_ID", "Voice ID da voz 'David Carreto'", False),
    ("ELEVENLABS_VOZES_EXTRA", "Outras vozes da ElevenLabs (Nome = Voice ID; separadas por ;)", False),
    ("FAL_KEY", "fal.ai · chave (FAL_KEY; imagem e vídeo com o rosto do David)", True),
    ("FAL_TETO_USD", "fal.ai · teto mensal em USD (60 por omissão; aviso no Telegram aos 80 %, bloqueio aos 100 %)", False),
    ("PIXABAY_API_KEY", "Chave da Pixabay", True),
    ("PEXELS_API_KEY", "Chave do Pexels (opcional; se existir, tem prioridade sobre a Pixabay)", True),
    # envio de emails (convites e "esqueci-me da palavra-passe"): conta PRÓPRIA deste sistema
    ("SMTP_HOST", "Email · servidor SMTP (ex.: smtp.gmail.com)", False),
    ("SMTP_PORT", "Email · porta (587 ou 465)", False),
    ("SMTP_USER", "Email · utilizador (endereço de envio)", False),
    ("SMTP_PASSWORD", "Email · palavra-passe de aplicação (NÃO usar a 'carretos-avaliacoes')", True),
    ("SMTP_FROM", "Email · remetente (opcional, ex.: Redes Sociais <endereco@…>)", False),
    # Telegram: recebe o modo assistido (posts para publicar à mão), lembretes e alertas
    ("TELEGRAM_BOT_TOKEN", "Telegram · token do bot (dado pelo @BotFather)", True),
    ("TELEGRAM_CHAT_ID", "Telegram · chat (preenche-se sozinho com o botão \"Descobrir o chat\")", False),
    # ligação às Páginas de Facebook e aos Instagrams (app da Meta; ver docs/GUIA_META.md)
    ("META_APP_ID", "Meta · App ID (da app em developers.facebook.com)", False),
    ("META_APP_SECRET", "Meta · App Secret", True),
    ("META_LOGIN_CONFIG_ID", "Meta · Configuration ID (só se a app usar 'Facebook Login for Business')", False),
    # LinkedIn (ver docs/GUIA_LINKEDIN.md)
    ("LINKEDIN_CLIENT_ID", "LinkedIn (perfil pessoal) · Client ID", False),
    ("LINKEDIN_CLIENT_SECRET", "LinkedIn (perfil pessoal) · Client Secret", True),
    ("LINKEDIN_ORG_CLIENT_ID", "LinkedIn (2.ª app, página da empresa) · Client ID", False),
    ("LINKEDIN_ORG_CLIENT_SECRET", "LinkedIn (2.ª app, página da empresa) · Client Secret", True),
    ("LINKEDIN_ORG_API", "LinkedIn · Community Management API aprovada? (sim/não)", False),
    ("LINKEDIN_COMMENTS_MINUTES", "LinkedIn · ler os comentários da página de quantos em quantos minutos (60 por omissão; mínimo 15)", False),
    ("LINKEDIN_COMMENTS_DAILY_CALLS", "LinkedIn · pedidos por dia para os comentários (60 por omissão; o LinkedIn dá 100 por dia no Nível de Desenvolvimento)", False),
    ("CANDIDATURAS_EMAIL", "Respostas · email para candidaturas de emprego (público; rh@carretos.pt por omissão)", False),
    ("PARCERIAS_EMAIL_PUBLICO", "Respostas · email para parcerias (público; davidcarreto@carretos.pt por omissão)", False),
    ("PARCERIAS_AVISOS_EMAILS", "Respostas · avisos de parcerias por email (separados por vírgula; davidcarreto@carretos.pt e marcia.palmeirao@carretos.pt por omissão)", False),
    ("TIKTOK_SEM_METRICAS", "TikTok · ligar só com rascunhos, sem as autorizações novas (métricas e @) — sim enquanto a TikTok não as aprovar", False),
    ("TTB_APP_ID", "TikTok for Business · App ID (app dos comentários, separada da dos rascunhos)", False),
    ("TTB_APP_SECRET", "TikTok for Business · App Secret", True),
    ("TTB_AUTH_URL", "TikTok for Business · endereço de autorização das contas (opcional; vazio = www.tiktok.com/v2/auth/authorize com os scopes da app)", False),
    ("POUCOS_CANAIS_TEXTO", "Poucos canais · texto da 1.ª mensagem privada ({link} = link do WhatsApp da conta e canal; vazio = texto aprovado)", False),
    *[(f"WA_LINK_{a.upper()}", "Poucos canais · link curto do WhatsApp · " + {"carretosgroup": "Carretos Group", "auron": "AURON",
       "carretoclips": "Carreto Clips"}[a.split("_", 1)[1]] + f" ({ {'fb': 'Facebook', 'ig': 'Instagram', 'tt': 'TikTok', 'yt': 'YouTube'}[a[:2]] })", False)
      for a in __import__("carretos_social.poucos_canais", fromlist=["x"]).LINK_ACCOUNTS],
    ("POUCOS_CANAIS_HORAS", "Poucos canais · horas até repetir a 1.ª mensagem (sem mensagens dessa pessoa; por omissão 24)", False),
    ("POUCOS_CANAIS_IA_INSTRUCOES", "Poucos canais · instruções da IA (a frase sobre o pedido, na 1.ª mensagem e nas seguintes; vazio = instruções aprovadas)", False),
    ("POUCOS_CANAIS_MESES_BOAS_VINDAS", "Poucos canais · meses até repetir as boas-vindas a quem volta (por omissão 6)", False),
    ("POUCOS_CANAIS_IG_PRIVADAS", "Comentários do Instagram · enviar mensagem privada (Private Replies) — «sim» só depois de a Meta aprovar instagram_manage_messages", False),
    ("POUCOS_CANAIS_LEMBRETE", "Poucos canais · lembrete da 2.ª mensagem (quando a IA falha ou a resposta é recusada; {link} e {marca})", False),
    ("POUCOS_CANAIS_COMENTARIO", "Poucos canais · resposta-padrão aos comentários ({nome} e {whatsapp}; vazio = texto por omissão)", False),
    ("POUCOS_CANAIS_SAUDACAO", "Poucos canais · saudação do Messenger (máx. 160 caracteres; {{user_first_name}} = nome)", False),
    ("INBOX_SPAM_AUTORES", "Respostas · contas de spam cujos comentários vazios são ignorados (separadas por vírgula)", False),
    ("LINKEDIN_EMAILS_MINUTES", "LinkedIn · ler a caixa dos avisos de mensagens de quantos em quantos minutos (1 por omissão; não gasta pedidos do LinkedIn)", False),
    ("LINKEDIN_EMAILS_ATIVO", "LinkedIn · avisar no Telegram as mensagens privadas (pelos emails do LinkedIn reencaminhados)? (sim/não)", False),
    ("LINKEDIN_EMAILS_CAIXA", "Microsoft 365 · caixa que recebe os emails do LinkedIn (ex.: studio@carretos.pt)", False),
    ("MS_TENANT_ID", "Microsoft 365 · ID do diretório (inquilino) da app \"Carretos Studio\"", False),
    ("MS_CLIENT_ID", "Microsoft 365 · ID da aplicação (cliente) da app \"Carretos Studio\"", False),
    ("MS_CLIENT_SECRET", "Microsoft 365 · segredo do cliente (Valor) da app \"Carretos Studio\"", True),
    ("IMAP_HOST", "Caixa dedicada (alternativa) · servidor de entrada IMAP", False),
    ("IMAP_USER", "Caixa dedicada (alternativa) · email/utilizador da caixa que recebe os avisos do LinkedIn", False),
    ("IMAP_PASSWORD", "Caixa dedicada (alternativa) · palavra-passe de aplicação dessa caixa", True),
    ("LINKEDIN_HEADLINE", "LinkedIn · cargo do perfil, por baixo do nome (só para a pré-visualização; ex.: CEO · Carretos Group)", False),
    # TikTok (ver docs/GUIA_TIKTOK.md)
    ("TIKTOK_CLIENT_KEY", "TikTok · Client key", False),
    ("TIKTOK_CLIENT_SECRET", "TikTok · Client secret", True),
    ("YT_CLIENT_ID", "YouTube · Client ID (projeto Google Cloud «carretos-studio-youtube»)", False),
    ("YT_CLIENT_SECRET", "YouTube · Client secret", True),
    ("YT_PUBLICO", "YouTube · os vídeos saem públicos? (sim só depois de a Google auditar a app; até lá ficam privados)", False),
    ("GOOGLE_VERIFY_FILE", "Google Search Console · nome do ficheiro de verificação (ex.: google1a2b3c4d5e6f7a8b.html)", False),
    ("YT_COMMENTS_MINUTES", "YouTube · ler os comentários de quantos em quantos minutos (por omissão 15)", False),
    ("TIKTOK_CAPTION_EMAIL", "TikTok · email para onde vão as legendas dos vídeos (rascunhos)", False),
    ("TIKTOK_PULL_FROM_URL", "TikTok · domínio verificado na TikTok? (sim/não; com sim, os vídeos vão pelo endereço público)", False),
    ("TIKTOK_VERIFY_FILE", "TikTok · nome do ficheiro de verificação do domínio (ex.: tiktokAbC123.txt)", False),
    ("TIKTOK_VERIFY_CONTENT", "TikTok · conteúdo desse ficheiro (tiktok-developers-site-verification=…)", False),
]


import re as _re

# formato esperado de cada chave: evita guardar por engano um utilizador/palavra-passe preenchido pelo browser
KEY_FORMATS = {
    "SOCIAL_ANTHROPIC_API_KEY": (_re.compile(r"^sk-ant-[A-Za-z0-9_\-]{20,}$"), "começa por sk-ant-"),
    "ELEVENLABS_API_KEY": (_re.compile(r"^(sk_)?[0-9a-fA-F]{32,64}$"), "começa por sk_ seguido de letras/números"),
    "ELEVENLABS_VOICE_ID": (_re.compile(r"^[A-Za-z0-9]{15,40}$"), "só letras e números, sem espaços (~20)"),
    "ELEVENLABS_VOZES_EXTRA": (_re.compile(r"^\s*[^=;:]{1,40}[=:]\s*[A-Za-z0-9]{15,40}\s*(;\s*[^=;:]{1,40}[=:]\s*[A-Za-z0-9]{15,40}\s*)*;?\s*$"),
                               "Nome = VoiceID; Outro nome = VoiceID"),
    "FAL_KEY": (_re.compile(r"^[A-Za-z0-9_\-]{8,80}(:[A-Za-z0-9_\-]{16,120})?$"), "a chave dada pelo fal.ai (id:segredo)"),
    "FAL_TETO_USD": (_re.compile(r"^\d{1,5}([.,]\d{1,2})?$"), "um valor em USD, ex.: 60"),
    "PIXABAY_API_KEY": (_re.compile(r"^\d+-[0-9a-fA-F]{20,}$"), "números, um hífen e letras/números"),
    "TELEGRAM_BOT_TOKEN": (_re.compile(r"^\d{6,12}:[A-Za-z0-9_\-]{30,}$"), "números, dois pontos e letras (ex.: 123456:ABC…)"),
    "TELEGRAM_CHAT_ID": (_re.compile(r"^-?\d{4,20}$"), "só números (pode começar por -)"),
    "META_APP_ID": (_re.compile(r"^\d{10,20}$"), "só números (10 a 20)"),
    "META_APP_SECRET": (_re.compile(r"^[0-9a-fA-F]{32}$"), "32 letras/números (0-9, a-f)"),
    "META_LOGIN_CONFIG_ID": (_re.compile(r"^\d{10,20}$"), "só números (10 a 20)"),
    "LINKEDIN_CLIENT_ID": (_re.compile(r"^[A-Za-z0-9]{8,30}$"), "letras e números, sem espaços"),
    "LINKEDIN_CLIENT_SECRET": (_re.compile(r"^[A-Za-z0-9_.=/+:~\-]{10,200}$"), "letras, números e símbolos (_ . = / + - :), sem espaços"),
    "LINKEDIN_ORG_CLIENT_ID": (_re.compile(r"^[A-Za-z0-9]{8,30}$"), "letras e números, sem espaços"),
    "LINKEDIN_ORG_CLIENT_SECRET": (_re.compile(r"^[A-Za-z0-9_.=/+:~\-]{10,200}$"), "letras, números e símbolos (_ . = / + - :), sem espaços"),
    "LINKEDIN_ORG_API": (_re.compile(r"^(sim|não|nao)$", _re.I), "escreva sim ou não"),
    "LINKEDIN_COMMENTS_MINUTES": (_re.compile(r"^\d{2,3}$"), "um número de minutos (15 ou mais, ex.: 60)"),
    "LINKEDIN_COMMENTS_DAILY_CALLS": (_re.compile(r"^\d{2}$"), "um número entre 10 e 90 (ex.: 60)"),
    "CANDIDATURAS_EMAIL": (_re.compile(r"^[^@\s,]+@[^@\s,]+\.[a-z]{2,}$", _re.I), "um email"),
    "PARCERIAS_EMAIL_PUBLICO": (_re.compile(r"^[^@\s,]+@[^@\s,]+\.[a-z]{2,}$", _re.I), "um email"),
    "POUCOS_CANAIS_TEXTO": (_re.compile(r"^(?=.*(\{link\}|wa\.me/)).{40,900}$", _re.S), "o texto tem de ter {link} (ou um link wa.me)"),
    **{f"WA_LINK_{a.upper()}": (_re.compile(r"^https://wa\.me/message/[A-Za-z0-9]+$"), "um link curto do WhatsApp (https://wa.me/message/…)")
       for a in __import__("carretos_social.poucos_canais", fromlist=["x"]).LINK_ACCOUNTS},
    "POUCOS_CANAIS_LEMBRETE": (_re.compile(r"^(?=.*\{link\}).{20,400}$", _re.S), "o lembrete tem de ter {link} (até 400 caracteres)"),
    "POUCOS_CANAIS_IA_INSTRUCOES": (_re.compile(r"^.{40,3000}$", _re.S), "entre 40 e 3000 caracteres"),
    "POUCOS_CANAIS_MESES_BOAS_VINDAS": (_re.compile(r"^\d{1,2}$"), "um número de meses (ex.: 6)"),
    "POUCOS_CANAIS_IG_PRIVADAS": (_re.compile(r"^(sim|não|nao)$", _re.I), "sim ou não"),
    "POUCOS_CANAIS_HORAS": (_re.compile(r"^\d{1,4}$"), "um número de horas (ex.: 24)"),
    "POUCOS_CANAIS_SAUDACAO": (_re.compile(r"^.{10,160}$", _re.S), "entre 10 e 160 caracteres"),
    "PARCERIAS_AVISOS_EMAILS": (_re.compile(r"^[^@\s,]+@[^@\s,]+\.[a-z]{2,}(\s*,\s*[^@\s,]+@[^@\s,]+\.[a-z]{2,})*$", _re.I),
                                "um ou mais emails separados por vírgula"),
    "LINKEDIN_EMAILS_MINUTES": (_re.compile(r"^\d{1,3}$"), "um número de minutos (1 ou mais)"),
    "LINKEDIN_EMAILS_ATIVO": (_re.compile(r"^(sim|não|nao)$", _re.I), "escreva sim ou não"),
    "LINKEDIN_EMAILS_CAIXA": (_re.compile(r"^[^@\s,]+@[^@\s,]+\.[a-z]{2,}$", _re.I), "um email (ex.: studio@carretos.pt)"),
    "MS_TENANT_ID": (_re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", _re.I), "um ID com o formato 00000000-0000-0000-0000-000000000000"),
    "MS_CLIENT_ID": (_re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", _re.I), "um ID com o formato 00000000-0000-0000-0000-000000000000"),
    "MS_CLIENT_SECRET": (_re.compile(r"^[A-Za-z0-9_.~\-]{20,120}$"), "o Valor do segredo (não o ID do segredo)"),
    "IMAP_USER": (_re.compile(r"^[^@\s,]+@[^@\s,]+\.[a-z]{2,}$", _re.I), "um email"),
    "IMAP_HOST": (_re.compile(r"^[a-z0-9.-]{4,100}$", _re.I), "só o nome do servidor (ex.: imap.exemplo.pt)"),
    "LINKEDIN_HEADLINE": (_re.compile(r"^[^\n\r\"'=#]{2,120}$"), "texto simples, até 120 caracteres, sem aspas"),
    "TIKTOK_CLIENT_KEY": (_re.compile(r"^[A-Za-z0-9]{10,40}$"), "letras e números, sem espaços"),
    "TIKTOK_CLIENT_SECRET": (_re.compile(r"^[A-Za-z0-9_\-]{16,80}$"), "letras e números, sem espaços"),
    "YT_CLIENT_ID": (_re.compile(r"^[0-9]+-[a-z0-9]+\.apps\.googleusercontent\.com$"), "termina em .apps.googleusercontent.com"),
    "YT_CLIENT_SECRET": (_re.compile(r"^[A-Za-z0-9_\-]{20,60}$"), "letras e números, sem espaços"),
    "YT_PUBLICO": (_re.compile(r"^(sim|não|nao)$", _re.I), "escreva sim ou não"),
    "YT_COMMENTS_MINUTES": (_re.compile(r"^[0-9]{1,3}$"), "um número de minutos"),
    "GOOGLE_VERIFY_FILE": (_re.compile(r"^google[0-9a-f]{8,32}\.html$"), "google + letras/números + .html"),
    "TIKTOK_CAPTION_EMAIL": (_re.compile(r"^[^@\s,]+@[^@\s,]+\.[a-z]{2,}(,[^@\s,]+@[^@\s,]+\.[a-z]{2,})*$", _re.I),
                             "um email (ou vários separados por vírgula)"),
    "TIKTOK_PULL_FROM_URL": (_re.compile(r"^(sim|não|nao)$", _re.I), "escreva sim ou não"),
    "TIKTOK_VERIFY_FILE": (_re.compile(r"^tiktok[A-Za-z0-9_\-]{4,80}\.txt$"), "nome do ficheiro .txt dado pela TikTok"),
    "TIKTOK_VERIFY_CONTENT": (_re.compile(r"^tiktok-developers-site-verification=[A-Za-z0-9_\-]{8,200}$"),
                              "o texto completo do ficheiro dado pela TikTok"),
    "PEXELS_API_KEY": (_re.compile(r"^[A-Za-z0-9]{40,64}$"), "~56 letras e números"),
    "SMTP_HOST": (_re.compile(r"^[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$"), "um servidor, ex.: smtp.gmail.com"),
    "SMTP_PORT": (_re.compile(r"^(25|465|587|2525)$"), "587 ou 465"),
    "SMTP_USER": (_re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$"), "um endereço de email"),
    "SMTP_PASSWORD": (_re.compile(r"^\S{8,}$"), "a palavra-passe de aplicação, sem espaços"),
}


def _bad_key(key: str, value: str) -> str | None:
    fmt = KEY_FORMATS.get(key)
    if fmt and not fmt[0].match(value):
        return fmt[1]
    return None


def notify_enabled() -> bool:
    from .. import notify
    return notify.enabled()


@app.get("/configurar", response_class=HTMLResponse)
def config_page(request: Request, ok: str = "", erro: str = "", teste: str = "", motivo: str = "", tg: str = ""):
    first = users.count() == 0
    me = _current_user(request) if not first else None
    if not first and not (me and me.is_admin):
        return RedirectResponse("/login", 303)
    request.state.user = me
    # valores que não são segredos aparecem (só ao administrador); as chaves e palavras-passe nunca
    fields = [(k, label, secret, bool(os.environ.get(k)),
               "" if (secret or first) else os.environ.get(k, "")) for k, label, secret in CONFIG_FIELDS]
    labels = {k: label for k, label, _ in CONFIG_FIELDS}
    erros = [(labels.get(k, k), KEY_FORMATS[k][1]) for k in erro.split(",") if k in KEY_FORMATS]
    from .. import linkcard
    from . import system as _system
    from ..media import brand_assets
    from ..config import set_theme, brand as _brand
    _acc = {}
    for _t in brand_assets.BRANDS:
        set_theme(_t)
        _acc[_t] = _brand()["visual"]["colors"]["accent"]
    set_theme(None)
    from ..config import _brand_base
    _bb = _brand_base()
    _base_cor = {t: ((_bb.get("themes") or {}).get(t) or {}).get("colors", {}).get("accent")
                 or _bb["visual"]["colors"]["accent"] for t in brand_assets.BRANDS}
    from ..media import fal as _fal
    return _render(request, "config.html", {"fal": _fal.status(), "marcas": {t: brand_assets.get(t) for t in brand_assets.BRANDS}, "marca_cor": _acc,
                                            "marca_cor_base": _base_cor,"lcard": linkcard.settings(), "lcard_custom": bool(linkcard.custom_default_image()),
                                            "ag": _system.agendador_status(), "web_rev": _system.git_rev(),
                                            "fields": fields, "first": first, "ok": ok, "erros": erros,
                                            "teste": teste, "motivo": motivo, "email_ok": mailer.configured(),
                                            "tg": tg, "tg_ok": notify_enabled(),
                                            "tg_token": bool(os.environ.get("TELEGRAM_BOT_TOKEN")),
                                            "tg_bot": os.environ.get("TELEGRAM_BOT_USERNAME", "")})


@app.post("/configurar")
async def config_save(request: Request):
    form = await request.form()
    first = users.count() == 0
    if first:
        expected = os.environ.get("SETUP_CODE", "")
        if not expected or not hmac.compare_digest(str(form.get("codigo", "")), expected):
            return HTMLResponse("Código de configuração errado.", 403)
        pw = str(form.get("admin_password", ""))
        if len(pw) < 8:
            return HTMLResponse("A palavra-passe tem de ter pelo menos 8 caracteres.", 400)
        admin_email = str(form.get("admin_email", ""))
        if not users.valid_email(admin_email):
            return HTMLResponse("Indica um email válido para o administrador.", 400)
        admin_id = users.create("david", "David Carreto", pw, is_admin=True, email=admin_email)
    else:
        me = _current_user(request)
        if not (me and me.is_admin):
            return _forbidden()
        admin_id = me.id
    rejected = []
    updates: dict[str, str] = {}
    for key, _, _ in CONFIG_FIELDS:
        value = str(form.get(key, "")).strip()
        if key == "SMTP_PASSWORD":
            value = value.replace(" ", "")                    # o Gmail mostra-a em blocos de 4 com espaços
        multiline = key in __import__("carretos_social.poucos_canais", fromlist=["x"]).MULTILINE
        if multiline:
            value = value.replace("\r\n", "\n").replace("\r", "\n")
        if not value:
            continue                                         # vazio = manter o valor atual
        if _bad_key(key, value):
            rejected.append(key)                              # formato errado: não guarda
            continue
        # o .env é uma linha por variável: as quebras de linha ficam como «\n» e voltam a ser quebras ao ler
        updates[key] = value.replace("\n", "\\n") if multiline else value
    from .. import envfile
    envfile.set_env(updates, root=ROOT)
    if "TELEGRAM_BOT_TOKEN" in updates:
        _telegram_username()
    r = RedirectResponse("/configurar?ok=1" + (f"&erro={','.join(rejected)}" if rejected else ""), 303)
    _set_session(r, admin_id)
    return r


def _admin_only(request: Request):
    me = _current_user(request)
    if not (me and me.is_admin):
        return None
    request.state.user = me
    return me


@app.post("/configurar/testar-fal")
def fal_test(request: Request):
    """Chamada de teste ao fal.ai (1 imagem pequena, ~0,001 USD), sempre por IPv4."""
    from urllib.parse import quote
    from ..media import fal
    from ..redact import redact
    if not _admin_only(request):
        return _forbidden("Só o administrador.")
    try:
        r = fal.test_call()
    except Exception as exc:  # noqa: BLE001
        return RedirectResponse("/configurar?fal=" + quote("✕ " + redact(str(exc))[:300]) + "#fal", 303)
    ip = r.get("ipv4") or "?"
    msg = (f"✓ fal.ai respondeu por IPv4 em {r['seconds']} s (1 imagem de teste, {r['usd']:.4f} USD). "
           f"IPv4 de saída: {ip}" + ("" if ip in ("?", fal.SERVER_IPV4) else
                                     f" (diferente de {fal.SERVER_IPV4}: confirma a lista de IPs da chave)"))
    if r.get("ipv6"):
        msg += (f". O servidor também tem IPv6 ({r['ipv6']}), mas o Studio fala com o fal.ai só por IPv4: "
                f"não é preciso juntar o IPv6 à lista")
    return RedirectResponse("/configurar?fal=" + quote(msg) + "&falimg=" + quote(r.get("image", "")) + "#fal", 303)


@app.post("/configurar/exemplo-aviso/{key}")
def notice_example_send(request: Request, key: str):
    from urllib.parse import quote
    from .. import notice_examples
    if not _admin_only(request):
        return _forbidden("Só o administrador.")
    try:
        label = notice_examples.send_example(key)
    except Exception as exc:  # noqa: BLE001
        from ..redact import redact
        return RedirectResponse("/configurar?aviso=" + quote("✕ " + redact(str(exc))[:200]) + "#exemplos", 303)
    return RedirectResponse("/configurar?aviso=" + quote(f"✓ Enviado ao Telegram: {label}") + "#exemplos", 303)


@app.get("/exemplo-aviso", response_class=HTMLResponse)
def notice_example_page(request: Request, botao: str = ""):
    return HTMLResponse("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
                        "<body style='background:#fff;color:#1D1D1F;font:17px/1.5 system-ui;padding:24px'>"
                        "<h2 style='color:#6366F1'>Isto é um exemplo</h2><p>Este botão (" + _esc(botao) + ") é de um aviso "
                        "de EXEMPLO: não aprova, não apaga e não abre nada. Nos avisos verdadeiros faz a ação "
                        "indicada.</p><p><a style='color:#6366F1' href='/mensagens'>Ir para Mensagens</a></p></body>")


@app.post("/configurar/atualizar")
def update_system(request: Request):
    from . import system
    me = _admin_only(request)
    if not me:
        return _forbidden("Só o administrador pode atualizar o sistema.")
    system.start_update(me.username)
    return RedirectResponse("/configurar/atualizacao", 303)


@app.get("/configurar/atualizacao", response_class=HTMLResponse)
def update_page(request: Request):
    from . import system
    if not _admin_only(request):
        return _forbidden("Só o administrador.")
    return _render(request, "update.html", {"r": system.update_report()})


@app.get("/configurar/atualizacao.json")
def update_json(request: Request):
    from . import system
    if not _admin_only(request):
        return JSONResponse({"erro": "só o administrador"}, 403)
    return JSONResponse(system.update_report())


@app.get("/verificacao", response_class=HTMLResponse)
def duplicates_page(request: Request):
    from .. import duplicates
    if not _admin_only(request):
        return _forbidden("Só o administrador.")
    found = duplicates.find()
    return _render(request, "duplicates.html", {"found": found, "total": duplicates.total(found)})


@app.post("/configurar/post-teste")
def create_test_post(request: Request):
    me = _admin_only(request)
    if not me:
        return _forbidden("Só o administrador.")
    jobs.enqueue("exemplo-carrossel", [], "Post de teste (carrossel)", user_id=me.id)
    return RedirectResponse("/tarefas", 303)


@app.post("/configurar/reinicio-visto")
def reboot_seen(request: Request):
    from . import system
    if _admin_only(request):
        system.dismiss_reboot()
    return RedirectResponse(request.headers.get("referer") or "/", 303)


def _telegram_username() -> str:
    """@ do bot configurado (pedido ao Telegram e guardado em TELEGRAM_BOT_USERNAME)."""
    from .. import envfile
    from ..http import request as http
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        return ""
    try:
        user = http("GET", f"https://api.telegram.org/bot{token}/getMe", retries=1).json().get("result", {}).get("username", "")
    except Exception:  # noqa: BLE001
        return os.environ.get("TELEGRAM_BOT_USERNAME", "")
    if user and user != os.environ.get("TELEGRAM_BOT_USERNAME"):
        envfile.set_env({"TELEGRAM_BOT_USERNAME": user}, root=ROOT)
    return user


@app.post("/configurar/telegram-chat")
def config_telegram_chat(request: Request):
    """Descobre o chat do Telegram: depois de escrever uma mensagem ao bot, lê-a e guarda o número do chat."""
    from urllib.parse import quote
    from .. import envfile
    from ..http import request as http
    me = _current_user(request)
    if not (me and me.is_admin):
        return _forbidden()
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        return RedirectResponse("/configurar?tg=erro&motivo=" + quote("primeiro guarde o token do bot"), 303)
    bot = _telegram_username()
    from ..team_telegram import last_chat
    seen = last_chat()                      # o bot do agendador já lê as mensagens (e regista o último chat)
    if seen:
        envfile.set_env({"TELEGRAM_CHAT_ID": seen}, root=ROOT)
        return RedirectResponse("/configurar?tg=chat", 303)
    try:
        updates = http("GET", f"https://api.telegram.org/bot{token}/getUpdates", retries=1).json().get("result", [])
    except Exception as exc:  # noqa: BLE001
        return RedirectResponse("/configurar?tg=erro&motivo=" + quote(str(exc).replace(token, "***")), 303)
    chats = [u.get("message", u.get("my_chat_member", {})).get("chat", {}) for u in updates]
    chats = [c for c in chats if c.get("id")]
    if not chats:
        where = f"abra @{bot} (https://t.me/{bot})" if bot else "abra o bot no Telegram"
        return RedirectResponse("/configurar?tg=erro&motivo=" + quote(
            f"ainda não há mensagens: {where}, envie /start e tente de novo dentro de alguns segundos"), 303)
    envfile.set_env({"TELEGRAM_CHAT_ID": str(chats[-1]["id"])}, root=ROOT)
    return RedirectResponse("/configurar?tg=chat", 303)


@app.post("/configurar/reiniciar-agendador")
def config_restart_scheduler(request: Request):
    from . import system
    me = _current_user(request)
    if not (me and me.is_admin):
        return _forbidden()
    ok = system.restart_agendador()
    return RedirectResponse("/configurar?ag=" + ("ok" if ok else "erro") + "#manutencao", 303)


@app.post("/configurar/testar-telegram")
def config_test_telegram(request: Request):
    from urllib.parse import quote
    from .. import notify
    me = _current_user(request)
    if not (me and me.is_admin):
        return _forbidden()
    if not notify.enabled():
        return RedirectResponse("/configurar?tg=erro&motivo=" + quote("falta o token do bot ou o chat"), 303)
    try:
        notify.send("Teste: o Telegram do Carretos Studio está a funcionar. Aqui vão chegar os posts para publicar "
                    "à mão, os lembretes e os alertas.")
    except Exception as exc:  # noqa: BLE001
        msg = str(exc).replace(os.environ.get("TELEGRAM_BOT_TOKEN", "\0"), "***")
        return RedirectResponse("/configurar?tg=erro&motivo=" + quote(msg), 303)
    return RedirectResponse("/configurar?tg=ok", 303)


@app.post("/configurar/testar-email")
def config_test_email(request: Request):
    """Envia um email de teste ao administrador (confirma a configuração SMTP)."""
    me = _current_user(request)
    if not (me and me.is_admin):
        return _forbidden()
    if not me.email:
        return RedirectResponse("/configurar?teste=sem_email", 303)
    if not mailer.configured():
        return RedirectResponse("/configurar?teste=nao_configurado", 303)
    try:
        mailer.send(me.email, "Email de teste",
                    "Olá David,\n\nO envio de emails do dashboard das redes sociais está a funcionar.\n"
                    "A partir de agora os convites e o 'esqueci-me da palavra-passe' chegam por email.\n")
    except Exception as exc:  # noqa: BLE001 — mostra o motivo (nunca a palavra-passe)
        motivo = type(exc).__name__ + ": " + str(exc).replace(os.environ.get("SMTP_PASSWORD", "\0"), "***")[:200]
        from urllib.parse import quote
        return RedirectResponse(f"/configurar?teste=erro&motivo={quote(motivo)}", 303)
    return RedirectResponse("/configurar?teste=ok", 303)


_LEADER: dict = {"fh": None, "thread": None}


def _try_leader() -> bool:
    """Com vários processos do dashboard, só UM (o «líder») corre a fila de tarefas e o trabalho de arranque
    (respostas pendentes, avisos de reinício): senão as tarefas e as respostas a clientes podiam sair em dobro.
    O líder segura um ficheiro trancado enquanto vive; se morrer, outro processo fica com ele."""
    if _LEADER["fh"] is not None:
        return True
    try:
        import fcntl
    except ImportError:                    # sem fcntl (não é Linux): um só processo
        _LEADER["fh"] = True
        return True
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    fh = open(DATA_DIR / "dashboard_lider.lock", "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        fh.close()
        return False
    _LEADER["fh"] = fh
    return True


def _leader_loop() -> None:
    import time as _t
    while not _try_leader():
        _t.sleep(15)
    _leader_duties()


@app.on_event("startup")
def _startup():
    import threading
    if _LEADER["thread"] is None:
        _LEADER["thread"] = threading.Thread(target=_leader_loop, name="dashboard-lider", daemon=True)
        _LEADER["thread"].start()
    if os.environ.get("DICTATION_PRELOAD", "1") == "1":  # modelo do ditado já em memória (em cada processo)
        from ..media.video_editor import preload_dictation
        threading.Thread(target=preload_dictation, daemon=True).start()


def _leader_duties() -> None:
    jobs.start_worker()
    try:
        from .. import inbox
        try:                           # Poucos canais: texto antigo do ⚙ → aprovado; links longos pendentes → curtos
            from .. import poucos_canais as _pc
            _pc.migrate_old_text(root=ROOT)
            for _k in _pc.migrate_forbidden_texts(root=ROOT):   # regras de marca: nada de «assistente»/«24 horas»
                log.warning("poucos canais: %s tinha palavras proibidas em textos públicos; passou ao texto aprovado", _k)
            _pc.migrate_parts_rule(root=ROOT)   # regra das peças: os dois tipos (13/12/2026)
            _pc.fix_pending_links()
        except Exception as exc:  # noqa: BLE001
            log.warning("poucos canais (arranque): %s", exc)
        inbox.process_pending()        # respostas que ficaram por enviar (ex.: reinício durante a espera de 60 s)
    except Exception:  # noqa: BLE001
        log.exception("respostas pendentes")
    try:
        from . import system
        system.check_reboot()          # aviso "O servidor reiniciou às HH:MM" (com a causa provável)
        system.finish_update()         # guarda o registo/resultado da atualização que reiniciou o dashboard
    except Exception:  # noqa: BLE001
        log.exception("verificação de reinício")


from . import equipa_routes as _equipa_routes  # noqa: E402,F401  (espaço da equipa: /publicar, /semana, /resultados)
from . import definicoes as _definicoes  # noqa: E402,F401  (Fase 2: /definicoes, só o dono)
from . import agente_routes as _agente_routes  # noqa: E402,F401  (Fase 3/4: cartões de progresso e agente do Publicar)

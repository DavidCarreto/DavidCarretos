"""fal.ai: imagem e vídeo com o rosto do David (LoRA de retrato, Kling image-to-video, lip-sync).

- Chave: FAL_KEY (⚙ Configurar). Nunca aparece no ecrã nem nos registos (redact tira-a das mensagens de erro).
- A chave «carretos-studio» só aceita pedidos do IPv4 do servidor (IP allowlist): TODAS as chamadas ao fal.ai saem
  por IPv4 (a sessão liga-se sempre a partir de 0.0.0.0, o que exclui as ligações IPv6).
- Chaves restritas por IP não chamam a Platform API (api.fal.ai/v1): o gasto do mês é a contagem do próprio Studio
  (custo de cada pedido pela tabela de preços abaixo), guardado na tabela fal_costs.
- Teto mensal FAL_TETO_USD (60 por omissão): aviso no Telegram aos 80 % e bloqueio aos 100 % (nada é pedido ao
  fal.ai se o pedido passar o teto).
"""
from __future__ import annotations

import json
import os
import socket
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from requests.adapters import HTTPAdapter

LISBON = ZoneInfo("Europe/Lisbon")
DEFAULT_CAP = 60.0
WARN_AT = 0.8
SERVER_IPV4 = "2.29.177.117"            # IPv4 do servidor na lista de IPs da chave «carretos-studio»
RUN = "https://fal.run"
QUEUE = "https://queue.fal.run"
HOSTS = ("fal.run", "queue.fal.run", "rest.alpha.fal.ai", "v3.fal.media")

# Preços de tabela do fal.ai em USD (estimativas; o custo «real» é calculado com as unidades efetivamente pedidas:
# megapíxeis, segundos de vídeo, passos de treino). Atualizar aqui se o fal.ai mudar os preços.
PRICES = {
    "fal-ai/flux/schnell": {"per_mp": 0.003},
    "fal-ai/flux-lora": {"per_mp": 0.035},
    "fal-ai/flux-lora-portrait-trainer": {"per_run": 2.40},
}


class FalError(RuntimeError):
    pass


class BudgetError(FalError):
    """O pedido passaria o teto mensal: não é feito."""


# ------------------------------------------------------------------ chave e ligação por IPv4
def key() -> str:
    return os.environ.get("FAL_KEY", "").strip()


def configured() -> bool:
    return bool(key())


class _IPv4Adapter(HTTPAdapter):
    """Liga-se sempre a partir de 0.0.0.0: um socket IPv6 não consegue fazer bind a um endereço IPv4, por isso o
    urllib3 salta os endereços IPv6 e usa só os IPv4 (a chave do fal.ai só aceita o IPv4 do servidor)."""

    def init_poolmanager(self, *args, **kwargs):
        kwargs["source_address"] = ("0.0.0.0", 0)
        return super().init_poolmanager(*args, **kwargs)

    def proxy_manager_for(self, proxy, **kwargs):
        kwargs["source_address"] = ("0.0.0.0", 0)
        return super().proxy_manager_for(proxy, **kwargs)


def session_v4() -> requests.Session:
    s = requests.Session()
    s.mount("https://", _IPv4Adapter())
    s.mount("http://", _IPv4Adapter())
    return s


def _headers() -> dict:
    if not configured():
        raise FalError("fal.ai por configurar: cola a chave em ⚙ Configurar → «fal.ai · chave (FAL_KEY)»")
    return {"Authorization": f"Key {key()}", "Content-Type": "application/json"}


def _explain(status: int, body: str) -> str:
    from ..redact import redact
    low = body.lower()
    if status in (401, 403) and ("ip" in low and ("allow" in low or "not permitted" in low or "whitelist" in low)):
        return (f"o fal.ai recusou o IP de saída do servidor ({status}): junta o IP certo à lista de IPs da chave "
                f"«carretos-studio» (o Studio sai sempre por IPv4; o IPv4 esperado é {SERVER_IPV4})")
    if status == 401:
        return "a chave do fal.ai não é válida (401): confirma a chave em ⚙ Configurar"
    if status == 403:
        return f"o fal.ai recusou o pedido (403): {redact(body)[:300]}"
    if status == 402 or "balance" in low or "credit" in low:
        return "sem saldo na conta do fal.ai: carrega créditos em fal.ai → Billing"
    return f"o fal.ai respondeu com erro {status}: {redact(body)[:300]}"


def call(method: str, url: str, *, json_body: dict | None = None, timeout: int = 300, session=None) -> dict:
    s = session or session_v4()
    try:
        r = s.request(method, url, headers=_headers(), json=json_body, timeout=timeout)
    except requests.RequestException as exc:
        from ..redact import redact
        raise FalError(f"sem ligação ao fal.ai por IPv4: {redact(str(exc))[:200]}") from None
    if r.status_code >= 400:
        raise FalError(_explain(r.status_code, r.text))
    try:
        return r.json()
    except ValueError:
        return {}


def run_sync(endpoint: str, payload: dict, timeout: int = 300, session=None) -> dict:
    """Pedido síncrono (https://fal.run/<modelo>): para pedidos curtos (imagens)."""
    return call("POST", f"{RUN}/{endpoint}", json_body=payload, timeout=timeout, session=session)


def run_queue(endpoint: str, payload: dict, max_wait: int = 1800, poll: float = 5.0, session=None,
              sleep=time.sleep) -> dict:
    """Fila (https://queue.fal.run/<modelo>): para treinos e vídeos. Espera pelo resultado."""
    s = session or session_v4()
    sub = call("POST", f"{QUEUE}/{endpoint}", json_body=payload, session=s)
    status_url = sub.get("status_url") or f"{QUEUE}/{endpoint}/requests/{sub.get('request_id')}/status"
    response_url = sub.get("response_url") or f"{QUEUE}/{endpoint}/requests/{sub.get('request_id')}"
    waited = 0.0
    while waited <= max_wait:
        st = call("GET", status_url, session=s)
        state = (st.get("status") or "").upper()
        if state == "COMPLETED":
            if st.get("error"):
                raise FalError(f"o fal.ai não conseguiu gerar: {str(st.get('error'))[:300]}")
            return call("GET", response_url, session=s)
        if state in ("FAILED", "ERROR", "CANCELLED"):
            raise FalError(f"o fal.ai não conseguiu gerar ({state.lower()})")
        sleep(poll)
        waited += poll
    raise FalError(f"o fal.ai não respondeu em {max_wait // 60} min (pedido {sub.get('request_id', '?')})")


# ------------------------------------------------------------------ envio de ficheiros para o fal.ai
STORAGE_INITIATE = "https://rest.alpha.fal.ai/storage/upload/initiate"
CONTENT_TYPES = {".zip": "application/zip", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
                 ".wav": "audio/wav", ".mp3": "audio/mpeg", ".mp4": "video/mp4"}


def upload_file(path, session=None) -> str:
    """Carrega um ficheiro para o armazenamento do fal.ai (por IPv4) e devolve o URL que os modelos leem.
    Se o armazenamento do fal.ai falhar, usa o endereço público do próprio Studio (/publico/), depois de
    confirmar que esse endereço responde."""
    from pathlib import Path
    path = Path(path)
    ctype = CONTENT_TYPES.get(path.suffix.lower(), "application/octet-stream")
    s = session or session_v4()
    errors = []
    try:
        for url in (f"{STORAGE_INITIATE}?storage_type=fal-cdn-v3", STORAGE_INITIATE):
            try:
                init = call("POST", url, json_body={"content_type": ctype, "file_name": path.name}, timeout=60,
                            session=s)
            except FalError as exc:
                errors.append(str(exc))
                continue
            up, file_url = init.get("upload_url"), init.get("file_url")
            if not (up and file_url):
                errors.append("resposta sem upload_url/file_url")
                continue
            r = s.request("PUT", up, data=path.read_bytes(), headers={"Content-Type": ctype}, timeout=600)
            if r.status_code >= 400:
                errors.append(f"envio do ficheiro recusado ({r.status_code})")
                continue
            return file_url
    except requests.RequestException as exc:
        from ..redact import redact
        errors.append(redact(str(exc))[:200])
    # alternativa: o próprio servidor (o fal.ai vai buscar a https://…/publico/<nome>)
    from ..publishers.media_host import public_url
    url = public_url(path)
    try:
        ok = requests.head(url, timeout=20, allow_redirects=True).status_code < 400
    except requests.RequestException:
        ok = False
    if not ok:
        raise FalError("não consegui pôr o ficheiro num endereço que o fal.ai consiga ler (armazenamento do fal.ai: "
                       f"{'; '.join(errors)[:300] or 'falhou'}; endereço público do Studio não responde)")
    return url


# ------------------------------------------------------------------ IPs de saída
def egress_ips(session=None) -> dict:
    """IPv4 com que o Studio chega ao fal.ai e se o servidor tem saída IPv6 (só informativo)."""
    out = {"ipv4": "", "ipv6": "", "fal_ipv6_dns": False}
    try:
        out["ipv4"] = (session or session_v4()).get("https://api.ipify.org", timeout=10).text.strip()
    except requests.RequestException:
        pass
    try:
        out["ipv6"] = requests.get("https://api6.ipify.org", timeout=6).text.strip()
    except requests.RequestException:
        pass
    try:
        out["fal_ipv6_dns"] = bool(socket.getaddrinfo("fal.run", 443, socket.AF_INET6))
    except OSError:
        pass
    return out


# ------------------------------------------------------------------ custos, teto e avisos
def cap() -> float:
    try:
        return max(0.0, float((os.environ.get("FAL_TETO_USD", "") or str(DEFAULT_CAP)).replace(",", ".")))
    except ValueError:
        return DEFAULT_CAP


def _month(now: datetime | None = None) -> str:
    return (now or datetime.now(LISBON)).strftime("%Y-%m")


def month_spent(now: datetime | None = None) -> float:
    from ..db import connect
    with connect() as conn:
        r = conn.execute("SELECT COALESCE(SUM(usd), 0) FROM fal_costs WHERE month=?", (_month(now),)).fetchone()
    return round(float(r[0] or 0), 4)


def month_rows(now: datetime | None = None, limit: int = 50) -> list[dict]:
    from ..db import connect
    with connect() as conn:
        rows = conn.execute("SELECT * FROM fal_costs WHERE month=? ORDER BY id DESC LIMIT ?",
                            (_month(now), limit)).fetchall()
    return [dict(r) for r in rows]


def check_budget(estimate: float, now: datetime | None = None) -> None:
    """Bloqueia (BudgetError) se o gasto do mês + este pedido passar o teto."""
    spent, c = month_spent(now), cap()
    if spent >= c:
        raise BudgetError(f"Geração bloqueada: o gasto do fal.ai este mês ({spent:.2f} USD) já chegou ao teto de "
                          f"{c:.0f} USD. Sobe o teto em ⚙ Configurar («fal.ai · teto mensal») ou espera pelo próximo mês.")
    if spent + estimate > c:
        raise BudgetError(f"Geração bloqueada: este pedido (~{estimate:.2f} USD) passaria o teto mensal de {c:.0f} USD "
                          f"(já gastos {spent:.2f} USD). Sobe o teto em ⚙ Configurar ou pede algo mais curto.")


def _warn_path():
    from ..config import DATA_DIR
    return DATA_DIR / "fal_avisos.json"


def _maybe_warn(now: datetime | None = None) -> None:
    spent, c = month_spent(now), cap()
    if not c:
        return
    level = "100" if spent >= c else ("80" if spent >= WARN_AT * c else "")
    if not level:
        return
    p, m = _warn_path(), _month(now)
    try:
        sent = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except (OSError, ValueError):
        sent = {}
    if level in sent.get(m, []):
        return
    from .. import notify
    if level == "100":
        text = (f"🛑 fal.ai: o gasto deste mês chegou ao teto ({spent:.2f} de {c:.0f} USD). A geração de imagens e "
                f"vídeos com o rosto do David fica bloqueada até subires o teto em ⚙ Configurar ou até ao próximo mês.")
    else:
        text = (f"⚠ fal.ai: já foram gastos {spent:.2f} de {c:.0f} USD este mês ({spent / c:.0%}). "
                f"Aos 100 % a geração fica bloqueada.")
    try:
        notify.send(text)
    except Exception:  # noqa: BLE001 — o aviso não pode impedir o registo do custo
        return
    sent.setdefault(m, []).append(level)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(sent), encoding="utf-8")


def record(kind: str, model: str, usd: float, *, estimate: float | None = None, ref: str = "", note: str = "",
           now: datetime | None = None) -> float:
    """Regista o custo de um pedido feito ao fal.ai (conta para o gasto do mês) e avisa aos 80 %/100 %."""
    from ..db import connect
    now = now or datetime.now(LISBON)
    with connect() as conn:
        conn.execute("INSERT INTO fal_costs (at, month, kind, model, usd, estimate, ref, note) VALUES (?,?,?,?,?,?,?,?)",
                     (now.isoformat(timespec="seconds"), _month(now), kind, model, round(float(usd), 4),
                      None if estimate is None else round(float(estimate), 4), ref, note[:300]))
    _maybe_warn(now)
    return round(float(usd), 4)


def mp(width: int, height: int) -> float:
    """Megapíxeis cobrados (o fal.ai arredonda para cima ao megapíxel... nos modelos FLUX conta a fração)."""
    return round(width * height / 1_000_000, 3)


def image_cost(model: str, width: int, height: int, n: int = 1) -> float:
    return round(PRICES.get(model, {}).get("per_mp", 0.035) * max(mp(width, height), 0.25) * n, 4)


# ------------------------------------------------------------------ chamada de teste
def test_call(session=None) -> dict:
    """Gera 1 imagem pequena (FLUX schnell, 512×512, ~0,001 USD) por IPv4 e regista o custo."""
    model, w, h = "fal-ai/flux/schnell", 512, 512
    est = image_cost(model, w, h)
    check_budget(est)
    s = session or session_v4()
    t0 = time.time()
    out = run_sync(model, {"prompt": "a clean modern car workshop, soft daylight, photo", "image_size":
                           {"width": w, "height": h}, "num_images": 1, "num_inference_steps": 2,
                           "enable_safety_checker": True}, timeout=120, session=s)
    imgs = out.get("images") or []
    if not imgs:
        raise FalError("o fal.ai respondeu sem imagem")
    usd = record("teste", model, est, estimate=est, note="chamada de teste (⚙ Configurar)")
    ips = egress_ips(s)
    return {"ok": True, "usd": usd, "seconds": round(time.time() - t0, 1), "image": imgs[0].get("url", ""),
            **ips}


def status(now: datetime | None = None) -> dict:
    """Resumo para o ⚙ Configurar (sem a chave)."""
    spent, c = month_spent(now), cap()
    return {"configured": configured(), "cap": c, "spent": spent, "pct": round(spent / c * 100, 1) if c else 0,
            "month": _month(now), "rows": month_rows(now, 15), "blocked": bool(c) and spent >= c,
            "warn": bool(c) and spent >= WARN_AT * c, "server_ipv4": SERVER_IPV4}

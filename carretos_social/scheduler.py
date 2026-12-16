"""Agendador: publica automaticamente o que está aprovado e chegou à hora."""
from __future__ import annotations

import json
import re
import time
import traceback
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from . import notify
from .config import account, strategy
from .db import connect, get_post, media_paths, update_post
from .publishers import PublishRequest, get_publisher


def _tz():
    return ZoneInfo(strategy().get("timezone", "Europe/Lisbon"))


def parse_dt(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=_tz())


def caption_with_tags(row) -> str:
    tags = json.loads(row["hashtags"] or "[]")
    caption = row["caption"] or ""
    missing = [t if t.startswith("#") else f"#{t}" for t in tags if t.lstrip("#").lower() not in caption.lower()]
    return caption + ("\n\n" + " ".join(missing) if missing else "")


# Marcadores de teste (16/12/2026, teste do Muse): uma publicação marcada como teste nunca é aprovada nem publicada.
# «TESTE» só em maiúsculas (não apanha «testes de diagnóstico»); «teste interno» e «não publicar» em qualquer caixa.
TEST_MARK = re.compile(r"\bteste\s+interno\b|\bn[ãa]o\s+publicar\b|\bTESTE\b", re.IGNORECASE)
_TESTE_UPPER = re.compile(r"\bTESTE\b")


def test_marker(*texts: str) -> str:
    """O marcador de teste encontrado (ex.: «NÃO PUBLICAR»), ou ""."""
    for t in texts:
        t = t or ""
        m = TEST_MARK.search(t)
        while m:
            if m.group(0).lower() != "teste" or _TESTE_UPPER.match(m.group(0)):
                return m.group(0)
            m = TEST_MARK.search(t, m.end())
    return ""


def _story_text(row) -> str:
    try:
        return ((json.loads(row["script"] or "{}") or {}).get("story") or {}).get("texto") or ""
    except (ValueError, AttributeError, TypeError):
        return ""


def ready_problems(row) -> list[str]:
    problems = []
    keys = row.keys() if hasattr(row, "keys") else []
    mark = test_marker(row["title"] if "title" in keys else "", row["caption"] or "", _story_text(row))
    if mark:
        problems.append(f"marcada como teste («{mark}»): nunca se aprova nem publica")
    if "title" in keys and "[PREENCHER" in (row["title"] or "") or "[PREENCHER" in _story_text(row):
        problems.append("título ou texto da story por preencher ([PREENCHER…])")
    if not row["scheduled_at"]:
        problems.append("sem data/hora")
    if not row["caption"] and row["format"] != "story":     # a story não leva legenda (o texto vai na imagem)
        problems.append("sem legenda")
    if "[PREENCHER" in (row["caption"] or ""):
        problems.append("legenda por preencher ([PREENCHER…])")
    from .content.guard import found_terms
    for _, warning in found_terms(row["account_id"], row["caption"] or ""):
        problems.append(warning)
    if row["format"] == "story":                  # o texto da story está na imagem: as mesmas regras da legenda
        try:
            st = (json.loads(row["script"] or "{}") or {}).get("story") or {}
        except (ValueError, AttributeError):
            st = {}
        for _, warning in found_terms(row["account_id"], st.get("texto") or ""):
            problems.append(f"texto da story: {warning}")
    if row["format"] not in ("text",) and not json.loads(row["media_ids"] or "[]"):
        problems.append("sem vídeo/imagem associado")
    from . import linkcard
    from .config import accounts
    acc = accounts().get(row["account_id"])
    if acc:
        problems += linkcard.text_problems(row, acc.platform)
    return problems


def format_report(conn, row):
    """Verificação do tipo/tamanho/duração para a rede da publicação (ver media/formats.py)."""
    from .media.formats import check
    paths = media_paths(conn, json.loads(row["media_ids"] or "[]"))
    return check(account(row["account_id"]).platform, row["format"], paths)


def all_problems(conn, row) -> list[str]:
    """Tudo o que impede aprovar/publicar: dados em falta e formato que tem de ser editado."""
    problems = ready_problems(row)
    if "sem vídeo/imagem associado" not in problems:
        problems += [f"formato: {p}" for p in format_report(conn, row).blocking()]
    return problems


PAST_GRACE_MIN = 5     # a hora do «⚡ Publicar agora» (ou a escolhida há pouco) não conta como passada


def past_date(row, now: datetime | None = None) -> str:
    """«data no passado (…)» se a hora marcada já passou há mais de 5 minutos; senão "". Só para APROVAR: uma
    publicação aprovada cuja hora chegou continua a sair normalmente."""
    when = row["scheduled_at"] if row else None
    if not when:
        return ""
    try:
        dt = parse_dt(when)
    except ValueError:
        return "data/hora inválida"
    now = now or datetime.now(_tz())
    if dt < now - timedelta(minutes=PAST_GRACE_MIN):
        return f"data no passado ({dt.astimezone(_tz()).strftime('%d/%m %H:%M')}): escolha uma data futura"
    return ""


def approval_problems(conn, row) -> list[str]:
    """O que impede APROVAR: tudo o que impede publicar + data no passado."""
    problems = all_problems(conn, row)
    if (p := past_date(row)):
        problems.append(p)
    return problems


def publish_post(conn, post_id: int, dry_run: bool = False) -> str:
    row = get_post(conn, post_id)
    acc = account(row["account_id"])
    if not acc.connected:
        update_post(conn, post_id, error="conta por ligar (falta o handle/os tokens): não publicado")
        return f"#{post_id} não publicado: a conta {acc.name} ainda está por ligar"
    problems = all_problems(conn, row)
    if problems:
        update_post(conn, post_id, error="; ".join(problems))
        return f"#{post_id} não publicado: {', '.join(problems)}"
    media = media_paths(conn, json.loads(row["media_ids"] or "[]"))
    cover = media_paths(conn, [row["cover_id"]])[0] if row["cover_id"] else None
    from . import linkcard
    card = linkcard.for_post(row, acc.platform)
    try:
        _extra = json.loads(row["script"] or "{}") or {}
        _ai = bool(_extra.get("ai_generated"))
        _collab = [str(c) for c in (_extra.get("colaboradores") or [])] if acc.platform == "instagram" else []
    except (ValueError, AttributeError):
        _ai, _collab = False, []
    from . import equipa
    team_post = equipa.is_team_post(row)      # espaço da equipa: avisos para quem publicou, não para o David
    req = PublishRequest(account=acc, format=row["format"], caption=caption_with_tags(row), media=media,
                         cover=cover, title=row["title"] or "", ai_generated=_ai, collaborators=_collab,
                         notify_user=equipa.publisher_of(row) if team_post else None)
    if dry_run:
        return f"#{post_id} [simulação] {acc.name}: {row['format']} com {len(media)} ficheiro(s)"
    if not dry_run:
        # "A publicar…" no dashboard enquanto se espera pela rede (o Instagram pode levar 1–3 minutos a processar)
        conn.execute("UPDATE posts SET status='publishing' WHERE id=?", (post_id,))
    conn.commit()                         # nada fica por gravar enquanto se espera pela rede
    try:
        if card and acc.mode == "auto":
            try:
                req.article = linkcard.resolve(card)      # lê o site só na altura de publicar
            except Exception as exc:  # noqa: BLE001
                from .publishers.base import PublishStepError
                raise PublishStepError("preparar o cartão do link", exc) from exc
        res = get_publisher(acc).publish(req)
    except Exception as exc:  # noqa: BLE001
        from .redact import redact
        msg = redact(str(exc) or type(exc).__name__)
        when = datetime.now().strftime("%d/%m %H:%M")
        update_post(conn, post_id, status="failed", error=f"[{when}] {msg}"[:1500])
        _log_failure(post_id, acc.name, msg, redact(traceback.format_exc()))
        if team_post:                         # nova tentativa sozinha; à 2.ª falha, aviso a quem publicou
            print(redact(traceback.format_exc()))
            if equipa.retry_or_fail(conn, get_post(conn, post_id), msg):
                return f"#{post_id} falhou (nova tentativa automática daqui a {equipa.RETRY_MINUTES} min): {msg}"
            return f"#{post_id} FALHOU (2.ª tentativa): {msg}"
        try:
            notify.send(f"⚠️ Falhou a publicação #{post_id} em {acc.name} ({when}).\nMotivo: {msg[:1200]}\n"
                        f"Veja o rascunho no dashboard; depois de corrigir, use \"Tentar outra vez\".")
        except Exception as nexc:  # noqa: BLE001
            print("notificação falhou:", nexc)
        _team(conn, post_id, "falhou", msg)
        print(redact(traceback.format_exc()))
        return f"#{post_id} FALHOU: {msg}"
    status = res.status or "published"
    update_post(conn, post_id, status=status, remote_id=res.remote_id, remote_url=res.url, error=res.note or None)
    if team_post:                             # quem publicou já recebeu o que precisa (TikTok/LinkedIn)
        return f"#{post_id} {status} em {acc.name} {res.url or ''} {res.note}".strip()
    _confirm(acc, row, status, res)
    _team(conn, post_id, {"assist_sent": "manual", "tiktok_draft": "tiktok", "published": "publicado"}.get(status, ""),
          res.url or "")
    return f"#{post_id} {status} em {acc.name} {res.url or ''} {res.note}".strip()


def _team(conn, post_id: int, kind: str, detail: str = "") -> None:
    """Avisos para quem aprova nessa conta (Telegram de cada pessoa, ou email). Nunca trava a publicação."""
    if not kind:
        return
    try:
        from .team_telegram import notify_outcome
        notify_outcome(conn, get_post(conn, post_id), kind, detail)
    except Exception as exc:  # noqa: BLE001
        from .redact import redact
        print("avisos da equipa:", redact(str(exc))[:200])


def _log_failure(post_id: int, account_name: str, msg: str, tb: str) -> None:
    """Registo das falhas de publicação (dashboard → ⚙ Configurar → Registos), já sem tokens."""
    from . import config as _cfg
    path = _cfg.DATA_DIR / "publicacoes_falhadas.jsonl"
    try:
        _cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
        lines = path.read_text(encoding="utf-8").splitlines()[-99:] if path.exists() else []
        lines.append(json.dumps({"at": datetime.now().isoformat(timespec="seconds"), "post": post_id,
                                 "conta": account_name, "erro": msg, "detalhe": tb[-6000:]}, ensure_ascii=False))
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError as exc:
        print("registo de falhas:", exc)


def failures(post_id: int | None = None, limit: int = 20) -> list[dict]:
    from . import config as _cfg
    path = _cfg.DATA_DIR / "publicacoes_falhadas.jsonl"
    try:
        rows = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    except (OSError, ValueError):
        return []
    rows = [r for r in rows if post_id is None or r.get("post") == post_id]
    return rows[-limit:][::-1]


def _confirm(acc, row, status: str, res) -> None:
    """Confirmação pelo Telegram quando uma publicação sai. (O modo assistido e os vídeos do TikTok já têm a sua
    própria mensagem, com a legenda.)"""
    from .media.formats import kind_of
    from .routine import dashboard_url
    title = row["title"] or row["pillar"] or f"#{row['id']}"
    try:
        if status == "published":
            notify.send(f"✅ Publicado em {acc.name}: {title}" + (f"\n{res.url}" if res.url else ""))
        elif status == "tiktok_draft" and kind_of(row["format"]) != "video":
            notify.send(f"♪ Rascunho enviado para o TikTok de @{acc.handle}: {title}\n"
                        "Abra a notificação da TikTok, confirme a privacidade e publique.\n"
                        f"Depois marque \"Já publiquei\" em {dashboard_url('/manual')}")
    except Exception:  # noqa: BLE001
        pass


def due_posts(conn, now: datetime | None = None) -> list:
    now = now or datetime.now(_tz())
    rows = conn.execute("SELECT * FROM posts WHERE status='approved' AND scheduled_at IS NOT NULL").fetchall()
    return [r for r in rows if parse_dt(r["scheduled_at"]) <= now]


def auto_approve(conn) -> None:
    """Contas com auto_approve: rascunhos completos passam a aprovados."""
    for r in conn.execute("SELECT * FROM posts WHERE status='draft'").fetchall():
        if account(r["account_id"]).auto_approve and not all_problems(conn, r):
            update_post(conn, r["id"], status="approved")


def tick(dry_run: bool = False, echo: bool = False) -> list[str]:
    with connect() as conn:
        auto_approve(conn)
        conn.commit()
        out = []
        for r in due_posts(conn):
            line = publish_post(conn, r["id"], dry_run)
            out.append(line)
            if echo:                      # no registo à hora em que cada publicação termina
                print(datetime.now().strftime("%H:%M"), line, flush=True)
            conn.commit()                 # cada publicação gravada logo (não bloqueia o dashboard)
            if not dry_run and get_post(conn, r["id"])["status"] == "published":
                JUST_PUBLISHED.add(r["account_id"])
        return out


JUST_PUBLISHED: set[str] = set()          # contas com publicações novas: métricas recolhidas logo a seguir


def _code_rev() -> str:
    import subprocess
    from .config import ROOT
    try:
        return subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"], capture_output=True,
                              text=True, timeout=10).stdout.strip()
    except Exception:  # noqa: BLE001
        return ""


def _write_status(rev: str) -> None:
    """Versão do código que o agendador tem em memória (o dashboard mostra-a e avisa se for antiga)."""
    import os
    from . import config as _cfg
    try:
        _cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
        (_cfg.DATA_DIR / "agendador_estado.json").write_text(json.dumps(
            {"rev": rev, "pid": os.getpid(), "started": datetime.now().isoformat(timespec="seconds")}), encoding="utf-8")
    except OSError:
        pass


def recover_interrupted(conn) -> int:
    """Publicações que ficaram "A publicar…" porque o agendador foi interrompido a meio (ex.: atualização):
    passam a "Falhou" com a explicação, para o David confirmar na rede antes de tentar outra vez (nunca se
    publica duas vezes sozinho)."""
    rows = conn.execute("SELECT id FROM posts WHERE status='publishing'").fetchall()
    for r in rows:
        update_post(conn, r["id"], status="failed",
                    error="interrompido durante a publicação (ex.: reinício): confirme na rede se saiu antes de usar «Tentar outra vez»")
    return len(rows)


_INSTANCE: dict = {"fh": None}


def hold_single_instance(wait_message_every: int = 60) -> None:
    """Tranca data/agendador.lock enquanto este processo vive. Um 2.º agendador (ex.: `carretos run` à mão na
    consola enquanto o serviço corre) fica à espera aqui, sem publicar nem responder nada, até o 1.º terminar."""
    from . import config as _cfg
    try:
        import fcntl
    except ImportError:
        return
    _cfg.DATA_DIR.mkdir(parents=True, exist_ok=True)
    fh = open(_cfg.DATA_DIR / "agendador.lock", "w")
    waited = 0
    while True:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError:
            if waited % wait_message_every == 0:
                print("Já há outro agendador a correr: este fica à espera (não publica nem responde nada).",
                      flush=True)
            time.sleep(5)
            waited += 5
    fh.write(str(__import__("os").getpid()))
    fh.flush()
    _INSTANCE["fh"] = fh


def run_forever(interval: int = 60, sync_every_hours: int = 6) -> None:
    from .analytics.analyzer import sync

    import sys
    try:                                  # o registo (journalctl) mostra cada linha logo, sem ficar em memória
        sys.stdout.reconfigure(line_buffering=True)
        sys.stderr.reconfigure(line_buffering=True)
    except AttributeError:
        pass
    hold_single_instance()                # só um agendador de cada vez (publicações, bot do Telegram, vigilância)
    print(f"Agendador ativo (verifica a cada {interval}s, versão {_code_rev() or '?'}). Ctrl+C para parar.")
    from .config import ROOT
    rev = _code_rev()
    _write_status(rev)
    with connect() as conn:
        n = recover_interrupted(conn)
        if n:
            print(f"{n} publicação(ões) interrompida(s) a meio passaram a «Falhou» (confirmar na rede).", flush=True)
    env_file = ROOT / ".env"
    env_mtime = env_file.stat().st_mtime if env_file.exists() else 0
    last_sync = 0.0
    last_li_poll = 0.0
    last_purge = ""
    try:                                  # vigia o dashboard e reinicia-o se deixar de responder (3 min)
        from .web_watchdog import start as watch_web
        watch_web()
    except Exception as exc:  # noqa: BLE001
        print("vigilância do dashboard:", exc)
    try:                                  # bot do Telegram: «Ligar o meu Telegram» e botões «✓ Aprovar»
        from .team_telegram import start_poller
        start_poller()
    except Exception as exc:  # noqa: BLE001
        print("Telegram (bot):", exc)
    while True:
        tick(echo=True)
        try:                                            # «Para aprovar»: aviso a quem aprova (e ao David)
            from .team_telegram import sweep_pending
            with connect() as conn:
                n = sweep_pending(conn)
            if n:
                print(datetime.now().strftime("%H:%M"), f"Telegram: {n} aviso(s) «Para aprovar» enviado(s)")
        except Exception as exc:  # noqa: BLE001
            from .redact import redact
            print("avisos «Para aprovar»:", redact(str(exc))[:200])
        today = datetime.now().date().isoformat()
        if today != last_purge:                         # 1 vez por dia: apagar comentários/mensagens com mais de 12 meses
            last_purge = today
            try:
                from .inbox import purge_old
                n = purge_old()
                if n:
                    print(datetime.now().strftime("%H:%M"), f"privacidade: {n} comentário(s)/mensagem(ns) com mais de 12 meses apagados")
            except Exception as exc:  # noqa: BLE001
                print("privacidade (limpeza):", exc)
        try:                                            # resumo das respostas automáticas (primeiras 48 h)
            from .inbox import maybe_send_daily_summary
            if maybe_send_daily_summary(datetime.now(_tz()).replace(tzinfo=None)):
                print(datetime.now().strftime("%H:%M"), "resumo diário das respostas automáticas enviado")
        except Exception as exc:  # noqa: BLE001
            print("resumo das respostas automáticas:", exc)
        try:                                            # regra «Poucos canais»: resumo diário e comentários à espera > 24 h
            from .inbox import maybe_send_poucos_canais_daily
            if maybe_send_poucos_canais_daily(datetime.now(_tz()).replace(tzinfo=None)):
                print(datetime.now().strftime("%H:%M"), "resumo diário «Poucos canais» enviado")
        except Exception as exc:  # noqa: BLE001
            print("resumo Poucos canais:", exc)
        try:                                            # lembrete das mensagens do LinkedIn por responder (24 h)
            from .linkedin_mail import remind_due
            n = remind_due()
            if n:
                print(datetime.now().strftime("%H:%M"), f"LinkedIn: {n} lembrete(s) de mensagens por responder")
        except Exception as exc:  # noqa: BLE001
            print("LinkedIn lembretes:", exc)
        try:                                            # comentários do YouTube (o YouTube não avisa)
            from .youtube_inbox import poll as yt_poll
            for line in yt_poll():
                print(datetime.now().strftime("%H:%M"), line)
        except Exception as exc:  # noqa: BLE001
            print("YouTube comentários:", exc)
        try:                                            # comentários do TikTok (app TikTok for Business, quando ligada)
            from .tiktok_business import poll_all as tt_poll
            for line in tt_poll():
                print(datetime.now().strftime("%H:%M"), line)
        except Exception as exc:  # noqa: BLE001
            print("TikTok comentários:", exc)
        try:                                            # comentários das Páginas de Facebook (além dos webhooks)
            from .inbox import poll_facebook_pages
            for line in poll_facebook_pages():
                print(datetime.now().strftime("%H:%M"), line)
        except Exception as exc:  # noqa: BLE001
            print("Facebook comentários:", exc)
        try:                                            # comentários da página LinkedIn (intervalo guardado)
            from .linkedin_inbox import poll_due
            for line in poll_due():
                print(datetime.now().strftime("%H:%M"), line)
        except Exception as exc:  # noqa: BLE001
            print(datetime.now().strftime("%H:%M"), "LinkedIn comentários: erro —", exc)
        from .linkedin_mail import interval_minutes as mail_minutes, poll_safe as mail_poll
        if time.time() - last_li_poll >= mail_minutes() * 60:     # avisos de mensagens privadas (emails)
            last_li_poll = time.time()
            for line in mail_poll():
                print(datetime.now().strftime("%H:%M"), line)
        if JUST_PUBLISHED and time.time() - last_sync <= sync_every_hours * 3600:
            accs, _ = sorted(JUST_PUBLISHED), JUST_PUBLISHED.clear()
            try:
                with connect() as conn:
                    for acc_id, st in sync(conn, accs).items():
                        print(f"métricas {acc_id} (depois de publicar): {st}")
            except Exception as exc:  # noqa: BLE001
                print("métricas depois de publicar:", exc)
        if time.time() - last_sync > sync_every_hours * 3600:
            JUST_PUBLISHED.clear()
            with connect() as conn:
                for acc, st in sync(conn).items():
                    print(f"métricas {acc}: {st}")
            last_sync = time.time()
        try:                                   # rotinas a horas fixas (08:30 e 09:00), sem repetir no mesmo dia
            from .routine import run_due
            for line in run_due():
                print(datetime.now().strftime("%H:%M"), line)
        except Exception as exc:  # noqa: BLE001
            print("rotinas:", exc)
        new_rev = _code_rev()
        if rev and new_rev and new_rev != rev:
            # código atualizado e este processo ainda tem o antigo em memória: sai e o systemd arranca o novo
            print(f"Código atualizado ({rev} → {new_rev}): o agendador vai reiniciar com a versão nova.")
            raise SystemExit(0)
        if env_file.exists() and env_file.stat().st_mtime != env_mtime:
            # chaves novas (ex.: conta ligada no dashboard, token do TikTok renovado): relê sem reiniciar
            from .envfile import reload_env
            reload_env()
            env_mtime = env_file.stat().st_mtime
            print("Configuração relida.")
        time.sleep(interval)

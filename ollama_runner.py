#!/usr/bin/env python3
"""ollama_runner — движок «ollama» реестра AGENTS: задача через
OpenAI-совместимый chat.completions API локальной Ollama (function
calling: bash/read_file/write_file/list_dir) в DEVIN_WORKDIR — копия
deepseek_runner с адаптациями:

- OLLAMA_BASE_URL обязателен (пусто → ⛔ не настроен); если не
  кончается на /v1 — дописываем. Работает и с любым
  OpenAI-compatible сервером (LM Studio, llama.cpp, vLLM);
- прокси обходим ВСЕГДА (в контейнере HTTP_PROXY ведёт на mihomo,
  а домашний Ollama доступен напрямую); OLLAMA_PROXY=1 — по env;
- Authorization шлём только когда задан OLLAMA_API_KEY;
- options.num_ctx в каждом запросе (OLLAMA_NUM_CTX, дефолт 32768);
  HTTP 400 на поле — выкидываем и повторяем;
- таймаут вызова 600с — локальная модель отвечает десятки секунд;
- HTTP 400 с упоминанием tool — один рестарт цикла без инструментов.

env-контракт как у deepseek_runner:
  DEVIN_TASK_FILE / DEVIN_WORKDIR / DEVIN_MODEL / DEVIN_EXPORT_FILE /
  DEVIN_EXTRA_ARGS / DEVIN_CONTINUE
  OLLAMA_BASE_URL / OLLAMA_API_KEY(опц.) / OLLAMA_SESS_DIR /
  OLLAMA_NUM_CTX / OLLAMA_PROXY

Сессии — свои: <SESS_DIR>/<sid>.jsonl; живой NDJSON-транскрипт
<sid>.json хвостают progress_loop/_digest_new_steps. stdout — маркеры
💬/🔧/└/⛔/🏁 в формате claude-relay → .progress/<stem>.out.
"""

import json
import os
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path

BASE = os.environ.get("OLLAMA_BASE_URL", "").rstrip("/")
if BASE and not BASE.endswith("/v1"):
    BASE += "/v1"     # вписывают корень ollama — апи живёт на /v1
KEY = os.environ.get("OLLAMA_API_KEY", "")
MODEL = os.environ.get("DEVIN_MODEL") or "qwen2.5-coder:32b"
NUM_CTX = int(os.environ.get("OLLAMA_NUM_CTX") or 32768)
WORKDIR = Path(os.environ.get("DEVIN_WORKDIR", "/workspace"))
TASK_FILE = os.environ.get("DEVIN_TASK_FILE", "/task/task.txt")
EXPORT = os.environ.get("DEVIN_EXPORT_FILE", "")
SESS_DIR = Path(os.environ.get(
    "OLLAMA_SESS_DIR", "/tasks/sessions/ollama"))
MAX_TURNS = 512        # ходов цикла function-calling; реальный потолок
                        # по времени — TASK_TIMEOUT воркера (2 ч), у
                        # локальной модели он обычно сработает раньше
OUT_CAP = 4000        # хвост вывода инструмента — контексты короче
HIST_MSGS = 36        # сколько последних сообщений держим при resume/росте

# пустой/обрезанный ход без инструментов — не финал: локальные модели
# так завершаются при переполнении контекста, уходе ответа в reasoning
# или глюке генерации; без подталкивания задача «кончалась» mid-work
# болтовнёй вроде «теперь делаю X» — финального ответа не было никогда
_NUDGE = ("Похоже, твой последний ответ оборвался или вышел пустым. "
          "Продолжи работу над задачей: если остались шаги — выполни "
          "их инструментами; если всё готово — дай финальное резюме "
          "результата.")
_SUMMARY_ASK = ("Работа над задачей завершилась без итогового ответа "
                "(исчерпаны ходы или ответы обрывались). Инструменты "
                "больше недоступны. Дай финальное резюме: что сделано, "
                "что осталось недоделанным, ключевые результаты — "
                "структурированно, по-русски.")

_USAGE_KEYS = ("prompt_tokens", "completion_tokens",
               "prompt_cache_hit_tokens", "prompt_cache_miss_tokens",
               "total_tokens")


def emit(s: str) -> None:
    print(s, flush=True)


def _sanitized(msgs: list) -> list:
    """Валидная для API история: после усечения/резюма могут остаться
    tool-ответы-сироты или assistant.tool_calls без ответов — API их
    отвергает (400). Сироты выкидываем, недостающие ответы добиваем
    заглушками."""
    call_ids = {tc.get("id") for m in msgs
                for tc in (m.get("tool_calls") or [])}
    tool_ids = {m.get("tool_call_id") for m in msgs
                if m.get("role") == "tool"}
    out = []
    for m in msgs:
        if m.get("role") == "tool" \
                and m.get("tool_call_id") not in call_ids:
            continue
        out.append(m)
        if m.get("role") == "assistant":
            for tc in m.get("tool_calls") or []:
                if tc.get("id") and tc.get("id") not in tool_ids:
                    out.append({
                        "role": "tool",
                        "tool_call_id": tc.get("id"),
                        "name": (tc.get("function") or {}).get("name"),
                        "content": "(ответ утерян при усечении истории)"})
    return out


# свой опенер без прокси: в контейнере HTTP_PROXY ведёт на mihomo,
# а ollama-сервер почти всегда доступен только напрямую;
# OLLAMA_PROXY=1 — вернуть поведение по env (endpoint за прокси)
_OPENER = (None if os.environ.get("OLLAMA_PROXY") == "1"
           else urllib.request.build_opener(
               urllib.request.ProxyHandler({})))


def _urlopen(req, timeout):
    if _OPENER is not None:
        return _OPENER.open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


def api_call(messages: list, tools=None, tries: int = 4) -> dict:
    body = {"model": MODEL, "messages": _sanitized(messages),
            # контекст задаём из раннера — ollama поле принимает;
            # сервер перенастраивать не нужно (HTTP 400 → выкинем)
            "options": {"num_ctx": NUM_CTX}}
    if tools:
        body["tools"] = tools
    headers = {"Content-Type": "application/json"}
    if KEY:
        headers["Authorization"] = "Bearer " + KEY
    last = None
    dropped_opts = False
    for i in range(tries):
        try:
            data = json.dumps(body).encode()
            req = urllib.request.Request(
                BASE + "/chat/completions", data=data, headers=headers)
            with _urlopen(req, timeout=600) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            detail = e.read().decode()[:300]
            last = f"HTTP {e.code}: {detail}"
            # сборки без поля options — выкидываем один раз, ретрай
            if e.code == 400 and not dropped_opts and \
                    "options" in detail.lower():
                body.pop("options", None)
                dropped_opts = True
                continue
            if e.code in (400, 401, 403):
                break                      # смысла ретраить нет
        except Exception as e:
            last = str(e)
        time.sleep(min(2 ** i * 5, 60))
    raise RuntimeError(f"ollama API failed after {tries} tries: {last}")


# ---------------------------------------------------------------- tools

def _t_bash(command: str) -> str:
    try:
        p = subprocess.run(command, shell=True, cwd=WORKDIR,
                           capture_output=True, text=True, timeout=180)
        out = (p.stdout + p.stderr).strip() or f"(exit {p.returncode})"
        return f"exit={p.returncode}\n{out[-OUT_CAP:]}"
    except subprocess.TimeoutExpired:
        return "exit=124\ncommand timed out (180s)"
    except Exception as e:
        return f"error: {e}"


def _resolve(path: str) -> Path:
    p = (WORKDIR / path).resolve() if not os.path.isabs(path) \
        else Path(path).resolve()
    try:
        p.relative_to(WORKDIR.resolve())
    except ValueError:
        raise RuntimeError(f"путь вне workdir: {path}")
    return p


def _t_read(path: str, offset: int = 0, limit: int = 400) -> str:
    try:
        lines = _resolve(path).read_text(
            errors="replace").splitlines()
    except Exception as e:
        return f"error: {e}"
    sel = lines[int(offset):int(offset) + int(limit)]
    return "\n".join(f"{int(offset) + i + 1}|{ln}"
                     for i, ln in enumerate(sel))[:12000] \
        or "(пустой файл)"


def _t_write(path: str, content: str) -> str:
    try:
        p = _resolve(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
        return f"written {p} ({len(content)} chars)"
    except Exception as e:
        return f"error: {e}"


def _t_ls(path: str = ".") -> str:
    try:
        ents = sorted(_resolve(path).iterdir(),
                      key=lambda e: e.name)[:300]
        return "\n".join(
            e.name + ("/" if e.is_dir() else "") for e in ents) or "(пусто)"
    except Exception as e:
        return f"error: {e}"


TOOL_IMPL = {
    "bash": lambda a: _t_bash(a.get("command") or ""),
    "read_file": lambda a: _t_read(a.get("path") or "",
                                   a.get("offset") or 0,
                                   a.get("limit") or 400),
    "write_file": lambda a: _t_write(a.get("path") or "",
                                     a.get("content") or ""),
    "list_dir": lambda a: _t_ls(a.get("path") or "."),
}

TOOLS = [
    {"type": "function", "function": {
        "name": "bash", "description":
            "Выполнить shell-команду в каталоге репозитория "
            "(grep/find/git/python и т.п.). Возвращает exit code и "
            "хвост вывода.",
        "parameters": {"type": "object",
                       "properties": {"command": {"type": "string"}},
                       "required": ["command"]}}},
    {"type": "function", "function": {
        "name": "read_file", "description":
            "Прочитать файл из репозитория (нумерованные строки, "
            "смещение+лимит для постраничного чтения).",
        "parameters": {"type": "object",
                       "properties": {
                           "path": {"type": "string"},
                           "offset": {"type": "integer", "default": 0},
                           "limit": {"type": "integer", "default": 400}},
                       "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "write_file", "description":
            "Записать файл в репозиторий (создаёт каталоги).",
        "parameters": {"type": "object",
                       "properties": {
                           "path": {"type": "string"},
                           "content": {"type": "string"}},
                       "required": ["path", "content"]}}},
    {"type": "function", "function": {
        "name": "list_dir", "description": "Список файлов каталога.",
        "parameters": {"type": "object",
                       "properties": {"path": {"type": "string",
                                               "default": "."}}}}},
]


# ---------------------------------------------------------------- session

def _sess_file(sid: str) -> Path:
    return SESS_DIR / f"{sid}.jsonl"


def _load_session(sid: str) -> list:
    try:
        return json.loads(_sess_file(sid).read_text())
    except Exception:
        return []


def _save_session(sid: str, messages: list, tr: Path) -> None:
    try:
        SESS_DIR.mkdir(parents=True, exist_ok=True)
        _sess_file(sid).write_text(
            json.dumps(messages, ensure_ascii=False))
        (SESS_DIR / f"last-{_wd_key()}").write_text(sid)
    except Exception:
        pass


def _wd_key() -> str:
    return str(abs(hash(str(WORKDIR.resolve()))))


def _last_sid() -> str | None:
    try:
        return (SESS_DIR / f"last-{_wd_key()}").read_text().strip() or None
    except Exception:
        return None


def _transcript_write(tr: Path, step: int, source: str,
                      message: str) -> None:
    try:
        with tr.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"step_id": step, "source": source,
                                "message": message},
                               ensure_ascii=False) + "\n")
    except Exception:
        pass


def _truncate(messages: list) -> list:
    """Окно контекста: системное + первый user + последние HIST_MSGS."""
    if len(messages) <= HIST_MSGS + 2:
        return messages
    head = [m for m in messages if m.get("role") == "system"][:1]
    first_u = [m for m in messages if m.get("role") == "user"][:1]
    tail = messages[-HIST_MSGS:]
    return head + first_u + tail


# ---------------------------------------------------------------- main

def main() -> int:
    if not BASE:
        emit("⛔ OLLAMA_BASE_URL не задан — укажи адрес машины с "
             "Ollama в настройках (Движки агентов), напр. "
             "http://home.example.com:11434")
        return 2
    argv = sys.argv[1:]
    resume = None
    if "--resume" in argv:
        i = argv.index("--resume")
        if i + 1 < len(argv):
            resume = argv[i + 1]
    cont = "--continue" in argv or \
        os.environ.get("DEVIN_CONTINUE") == "true"

    sid = resume or (_last_sid() if cont else None) or uuid.uuid4().hex[:12]
    tr = SESS_DIR / f"{sid}.json"
    messages = _load_session(sid) if (resume or cont) else []

    try:
        prompt = Path(TASK_FILE).read_text(errors="replace")
    except Exception as e:
        emit(f"⛔ task file: {e}")
        return 2
    if not messages:
        messages = [{"role": "user", "content": prompt}]
    else:
        messages.append({"role": "user", "content": prompt})
        messages = _truncate(messages)
    if (resume or cont) and not _load_session(sid):
        emit("⚠ session not found — стартую чистую")

    # function calling у главных qwen/llama есть; модель без него
    # отвечает HTTP 400 с упоминанием tool — рестарт без инструментов
    tools = TOOLS
    emit(f"🚀 ollama {MODEL} session {sid}"
         + (" · resumed" if len(messages) > 1 else ""))

    step = 0
    ncalls = 0
    result_text, usage_all = "", {}
    ended_clean, nudges = False, 0
    started = time.time()
    try:
        for _ in range(MAX_TURNS):
            ncalls += 1
            try:
                resp = api_call(messages, tools)
            except RuntimeError as e:
                # модель не умеет function calling — режим чата
                if tools and "tool" in str(e).lower():
                    emit("⚠ модель без function calling — режим чата")
                    tools = None
                    resp = api_call(messages, tools)
                else:
                    raise
            u = resp.get("usage") or {}
            # суммируем по вызовам: у tool-цикла N запросов к API,
            # последний usage описывает лишь финальный — статистика
            # и цена задачи занижались бы в разы
            # у ollama cached лежит вложенно — маппим в плоское поле
            ptd = u.get("prompt_tokens_details") or {}
            if not u.get("prompt_cache_hit_tokens") and \
                    isinstance(ptd.get("cached_tokens"), (int, float)):
                u["prompt_cache_hit_tokens"] = ptd["cached_tokens"]
            for k in _USAGE_KEYS:
                if isinstance(u.get(k), (int, float)):
                    usage_all[k] = usage_all.get(k, 0) + u[k]
            ch = (resp.get("choices") or [{}])[0]
            msg = ch.get("message") or {}
            messages.append(msg)
            text = (msg.get("content") or "").strip()
            calls = msg.get("tool_calls") or []
            fin = ch.get("finish_reason") or ""
            if text:
                result_text = text
                step += 1
                emit("💬 " + " ".join(text.split())[:300])
                _transcript_write(tr, step, "agent", text)
            if not calls:
                # чистый финал — непустой текст и не обрезка лимитом
                if text and fin != "length":
                    ended_clean = True
                    break
                if nudges < 3:
                    nudges += 1
                    emit("⚠ " + ("обрезан лимитом" if fin == "length"
                         else "пустой") + " ответ без инструментов — "
                         f"подталкиваю ({nudges}/3)")
                    messages.append({"role": "user", "content": _NUDGE})
                    continue
                break
            nudges = 0
            for tc in calls:
                fn = (tc.get("function") or {})
                name = fn.get("name") or "tool"
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except ValueError:
                    args = {}
                brief = (args.get("command") or args.get("path") or "")
                brief = " ".join(str(brief).split())[:140]
                emit(f"🔧 {name} {brief}".rstrip())
                step += 1
                _transcript_write(tr, step, "tool", f"{name} {brief}")
                impl = TOOL_IMPL.get(name)
                try:
                    out = impl(args) if impl else f"unknown tool {name}"
                except Exception as e:
                    out = f"error: {e}"
                is_err = str(out).startswith(("error", "unknown"))
                emit(("⛔ " if is_err else "  └ ")
                     + " ".join(str(out).split())[:200])
                messages.append({"role": "tool",
                                 "tool_call_id": tc.get("id"),
                                 "name": name,
                                 "content": str(out)})
        else:
            emit("⛔ max turns reached")
        # работа оборвалась без чистого финала (max turns / пустые
        # ответы) — выпрашиваем резюме отдельным вызовом БЕЗ инструментов,
        # иначе «результатом» задачи остаётся mid-work болтовня
        if not ended_clean:
            try:
                messages.append({"role": "user",
                                 "content": _SUMMARY_ASK})
                resp = api_call(messages, None)
                u = resp.get("usage") or {}
                for k in _USAGE_KEYS:
                    if isinstance(u.get(k), (int, float)):
                        usage_all[k] = usage_all.get(k, 0) + u[k]
                t2 = (((resp.get("choices") or [{}])[0].get("message")
                       or {}).get("content") or "").strip()
                if t2:
                    result_text = t2
                    step += 1
                    emit("💬 " + " ".join(t2.split())[:300])
                    _transcript_write(tr, step, "agent", t2)
            except Exception:
                pass
    except Exception as e:
        emit(f"⛔ {e}")
        result_text = result_text or f"Ошибка ollama: {e}"
        rc = 1
    else:
        rc = 0

    _save_session(sid, messages, tr)
    dur = time.time() - started
    emit(f"🏁 done · {dur:.0f}s · tokens "
         f"{usage_all.get('total_tokens', '?')}")
    if EXPORT:
        try:
            with open(EXPORT, "w", encoding="utf-8") as f:
                json.dump({"type": "result", "result": result_text,
                           "session_id": sid, "model": MODEL,
                           "usage": usage_all,
                           "steps": step, "calls": ncalls,
                           "duration_ms": int(dur * 1000)},
                          f, ensure_ascii=False)
        except OSError:
            pass
    return rc


if __name__ == "__main__":
    sys.exit(main())

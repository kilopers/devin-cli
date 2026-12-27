# --- настройки юзера (API-ключи и пр.) ----------------------------------

# Группы настроек страницы «Настройки»: (ключ, заголовок, подсказка).
# Порядок списка = порядок секций на странице; поле с неизвестной
# группой уедет в конец («Прочее»).
SETTING_GROUPS = [
    ("agents", "🤖 Движки агентов", "ключи движков, выполняющих задачи"),
    ("stt", "🎙 Диктовка (STT)",
     "распознавание речи — провайдеры и ключи"),
    ("telegram", "📨 Telegram",
     "свой бот и адресат уведомлений о задачах"),
    ("repos", "📦 Git и репозитории", "клонирование и подпись коммитов"),
    ("ui", "🖥 Интерфейс", "поведение веб-панели"),
    ("ext", "🔑 Внешний API", "ключ для постановки задач извне"),
]

SETTING_FIELDS = [
    # (key, label, секрет?, подсказка, env-фолбэк, группа, тип)
    # тип: "text" — поле ввода, "bool" — чекбокс 0/1
    ("devin.api_key", "Devin API ключ", True,
     "ключ аккаунта Devin — им задачи кладутся в CLI", "WINDSURF_API_KEY",
     "agents", "text"),
    ("claude.api_key", "Claude API ключ", True,
     "ключ Anthropic для движка Claude — console.anthropic.com",
     "ANTHROPIC_API_KEY", "agents", "text"),
    ("deepseek.api_key", "DeepSeek API ключ", True,
     "ключ DeepSeek для движка DeepSeek — platform.deepseek.com",
     "DEEPSEEK_API_KEY", "agents", "text"),
    ("deepseek.base_url", "DeepSeek base URL", False,
     "пусто = https://api.deepseek.com; для совместимого прокси",
     "DEEPSEEK_BASE_URL", "agents", "text"),
    ("ollama.base_url", "Ollama base URL машины", False,
     "http(s)://адрес машины с GPU, напр. http://home.example.com:11434",
     "OLLAMA_BASE_URL", "agents", "text"),
    ("ollama.api_key", "Ollama API ключ (необяз.)", True,
     "пусто = без авторизации; нужен только если сервер за ключом",
     "OLLAMA_API_KEY", "agents", "text"),
    ("stt.provider", "STT провайдер(ы)", False,
     "gemini / openai / yandex, через запятую — fallback-цепочка",
     "STT_PROVIDER", "stt", "text"),
    ("stt.api_key", "STT API ключ", True,
     "openai-совместимый и yandex делят один ключ", "STT_API_KEY",
     "stt", "text"),
    ("stt.base_url", "STT base URL", True,
     "напр. https://api.groq.com/openai/v1 или api.openai.com",
     "STT_BASE_URL", "stt", "text"),
    ("stt.model", "STT модель", False,
     "whisper-1 / whisper-large-v3-turbo", "STT_MODEL", "stt", "text"),
    ("gemini.api_key", "Gemini API ключ", True, "AIza…", "GEMINI_API_KEY",
     "stt", "text"),
    ("gemini.model", "Gemini модель", False, "gemini-2.5-flash",
     "GEMINI_MODEL", "stt", "text"),
    ("yandex.folder_id", "Yandex folder id", False, "b1g…",
     "YANDEX_FOLDER_ID", "stt", "text"),
    ("yandex.lang", "Yandex язык", False, "ru-RU", "YANDEX_LANG",
     "stt", "text"),
    ("telegram.bot_token", "Telegram bot token", True,
     "свой бот для задач — иначе общий (env)", "TELEGRAM_BOT_TOKEN",
     "telegram", "text"),
    ("telegram.chat_id", "Telegram chat id", False,
     "«дом» для уведомлений — ВСЕ результаты задач идут сюда; "
     "для канала id -100… и бот должен быть админом", "TELEGRAM_CHAT_ID",
     "telegram", "text"),
    ("telegram.thread_id", "Telegram thread id", False,
     "id темы форума (message_thread_id), опционально — у канала нет",
     "TELEGRAM_THREAD_ID", "telegram", "text"),
    ("telegram.allowed", "Кому отвечает бот", False,
     "белый список через запятую: @username, user_id или chat_id; "
     "ПУСТО = бот молчит для всех", "TELEGRAM_ALLOWED",
     "telegram", "text"),
    ("gitlab.base_url", "GitLab base URL", True, "self-hosted домен",
     "GITLAB_BASE_URL", "repos", "text"),
    ("git.name", "Git user.name", False, "подпись коммитов",
     "GIT_USER_NAME", "repos", "text"),
    ("git.email", "Git user.email", False, "email коммитов",
     "GIT_USER_EMAIL", "repos", "text"),
    ("all_projects", "Показывать все проекты", False,
     "проекты из всех пространств на доске", "", "ui", "bool"),
    ("tg.progress", "Живой прогресс задач в telegram", False,
     "«🛠»-сообщение с дайджестом шагов во время прогона (выкл — "
     "только результат)", "", "telegram", "bool"),
]


def _env_masked(env_name: str) -> str:
    """env-значение поля — маской, чтобы UI показывал фолбэк."""
    v = os.environ.get(env_name, "")
    return ("…" + v[-4:]) if len(v) > 4 else v


def _validate_proj_dir(p: str, v: str) -> tuple:
    """Валидация кастомной папки проекта. (ошибка|None, warn|None).
    Требования: абсолютный путь без выхода через .., существующий
    каталог, не системный, не пересекается с папками других проектов
    (иначе два проекта — один workdir: гонки git-lock, общие сессии)."""
    if not v.startswith("/"):
        return "папка должна быть абсолютным путём (начинаться с /)", None
    rp = os.path.realpath(v)
    if rp != v.rstrip("/"):
        # symlink/.. — нормализованный путь не совпал с введённым
        return f"путь нормализуется в {rp} — укажи его явно", None
    if rp == "/" or rp.startswith(("/etc", "/app", "/tasks", "/proc",
                                   "/sys", "/root", "/host-keys",
                                   "/usr", "/bin", "/sbin", "/var",
                                   "/tmp")):
        return "системный путь нельзя делать папкой проекта", None
    if not os.path.isdir(rp):
        return "каталог не существует — создай его на хосте", None
    if PROJECTS_ROOT and rp == os.path.realpath(str(PROJECTS_ROOT)):
        return "корень всех проектов нельзя делать папкой проекта", None
    # пересечение с другими проектами: совпадение или вложенность.
    # учитываем и НЕзарегистрированные папки в PROJECTS_ROOT — сканер
    # автообнаруживает их как проекты, так что любой ребёнок корня занят
    rp_p = rp + "/"
    busy = {}   # realpath → имя проекта
    for q in db_query("SELECT name FROM project_owner WHERE name!=%s",
                      (p,)):
        other = _proj_dir(q["name"])
        if other:
            busy[os.path.realpath(str(other))] = q["name"]
    if PROJECTS_ROOT and PROJECTS_ROOT.is_dir():
        for child in PROJECTS_ROOT.iterdir():
            if child.is_dir() and child.name != p:
                busy.setdefault(os.path.realpath(str(child)),
                                child.name)
    for op, oname in busy.items():
        if op == rp or op.startswith(rp_p) or rp.startswith(op + "/"):
            return (f"пересекается с папкой проекта «{oname}» "
                    f"({op})", None)
    # папка вне bind-mount контейнера исчезнет при пересоздании —
    # не ошибка, но честно предупреждаем
    warn = None
    try:
        mounts = []
        for ln in open("/proc/mounts"):
            parts = ln.split()
            if len(parts) > 1 and parts[1] not in                     ("/", "/proc", "/sys", "/dev") and                     not parts[1].startswith(("/proc", "/sys", "/dev")):
                mounts.append(parts[1])
        if not any(rp == m or rp.startswith(m + "/") for m in mounts):
            warn = ("путь вне примонтированных томов контейнера — "
                    "содержимое пропадёт при пересоздании воркера; "
                    "лучше держать проекты внутри /projects")
    except OSError:
        pass
    return None, warn


@app.get("/api/project/settings")
@login_required
def _api_project_settings_get():
    p = (request.args.get("project") or "").strip()
    if not p or not _owns_project(p):
        return jsonify({"ok": False, "error": "нет доступа"}), 403
    try:
        panel = json.loads(us_get(_current_user(), f"panel:{p}") or "{}")
    except Exception:
        panel = {}
    try:
        colhide = json.loads(
            us_get(_current_user(), f"colhide:{p}") or "[]")
    except Exception:
        colhide = []
    return jsonify({"ok": True,
                    "colhide": colhide,
                    "colfull": us_get(_current_user(),
                                      f"colfull:{p}") or "",
                    "seltopic": us_get(_current_user(),
                                       f"seltopic:{p}") or "",
                    "draft": us_get(_current_user(),
                                    f"draft:{p}") or "",
                    "stt_result": us_get(_current_user(),
                                         f"stt_result:{p}") or "",
                    "model": pj_get(p, "model"),
                    "nogit": pj_get(p, "nogit"),
                    "dir": pj_get(p, "dir"),
                    "eff_dir": str(_proj_dir(p) or ""),
                    "agent": pj_get(p, "agent"),
                    "reply_mode": pj_get(p, "reply_mode"),
                    "auto_commit": pj_get(p, "auto_commit"),
                    "fast": pj_get(p, "fast"),
                    "main_branch": pj_get(p, "main_branch"),
                    "url": pj_get(p, "url"),
                    "icon": pj_get(p, "icon"),
                    "color": pj_get(p, "color"),
                    "title": pj_get(p, "title"),
                    "mcp": pj_get(p, "mcp"),
                    "eff_model": pj_get(p, "model") or current_model("web"),
                    "eff_mode": (pj_get(p, "reply_mode")
                                 or reply_mode("web")),
                    "panel": panel})


@app.post("/api/project/settings")
@login_required
def _api_project_settings_set():
    body = _req_json()
    p = (body.get("project") or "").strip()
    if not p or not _owns_project(p):
        return jsonify({"ok": False, "error": "нет доступа"}), 403
    warn = None   # нефатальное предупреждение — уйдёт в финальном ответе
    for k, ok in (("model", None),
                  ("reply_mode", ("", "ask", "code", "plan")),
                  ("auto_commit", ("", "0", "1")),
                  ("nogit", ("", "1")),
                  ("fast", ("", "0", "1")),
                  ("agent", ("",) + tuple(AGENTS)),
                  ("main_branch", None),
                  ("icon", None),
                  ("color", None),
                  ("title", None)):
        if k not in body:
            continue  # частичное обновление — не трогаем пропущенные ключи
        v = (body.get(k) or "").strip()[:200]
        if ok is None or v in ok:
            pj_set(p, k, v)
    # ссылка проекта — кнопка «Проверить» в баре ветки (v1.8.91);
    # только http(s) — javascript: и прочие схемы не храним
    if "url" in body:
        v = (body.get("url") or "").strip()[:300]
        if v and not v.startswith(("http://", "https://")):
            return jsonify({"ok": False,
                            "error": "ссылка должна начинаться "
                                     "с http:// или https://"}), 400
        pj_set(p, "url", v)
    # кастомная папка проекта (pj:<p>.dir): работа проекта идёт в этом
    # каталоге вместо PROJECTS_ROOT/<имя>. Менять может только владелец
    # проекта/админ — папка общая для всех юзеров проекта
    if "dir" in body:
        v = (body.get("dir") or "").strip()[:300]
        if v:
            u = _current_user()
            if not (_is_admin(u) or _project_owner(p) == u):
                return jsonify({"ok": False,
                                "error": "папку проекта может менять "
                                         "только его владелец"}), 403
            err, w = _validate_proj_dir(p, v)
            if err:
                return jsonify({"ok": False, "error": err}), 400
            pj_set(p, "dir", v)
            warn = warn or w
        else:
            pj_set(p, "dir", "")   # пусто — сброс на дефолтную папку
    if "mcp" in body:
        v = (body.get("mcp") or "").strip()
        try:  # JSON-объект name → def либо пусто
            if v and not isinstance(json.loads(v), dict):
                raise ValueError
            pj_set(p, "mcp", v)
        except ValueError:
            return jsonify({"ok": False,
                            "error": "mcp должен быть JSON-объектом"}), 400
    # раскрытые секции боковой панели — настройка юзера+проекта
    if isinstance(body.get("panel"), dict):
        us_set(_current_user(), f"panel:{p}", json.dumps(
            {k: bool(v) for k, v in body["panel"].items()
             if k in ("files", "changes", "builds", "hooks", "ws", "branches", "instr", "deploy")}))
    # свёрнутые колонки канбана — настройка юзера+проекта (v1.8.86),
    # синхронизируется между устройствами
    if isinstance(body.get("colhide"), list):
        us_set(_current_user(), f"colhide:{p}", json.dumps(
            [str(k)[:20] for k in body["colhide"]
             if isinstance(k, (str, int))][:50]))
    # развёрнутая на всю доску колонка — один ключ (v1.8.88)
    if "colfull" in body:
        us_set(_current_user(), f"colfull:{p}",
               str(body.get("colfull") or "")[:20])
    # целевая колонка канбана — «main» или id темы (v2.0.16),
    # синхронизируется между устройствами
    if "seltopic" in body:
        v = str(body.get("seltopic") or "")[:20]
        if v and v != "main" and not v.isdigit():
            return jsonify({"ok": False,
                            "error": "seltopic: «main» или id темы"}), 400
        us_set(_current_user(), f"seltopic:{p}", v)
    # черновик композера — настройка юзера+проекта (v2.4.20),
    # синхронизируется между устройствами
    if "draft" in body:
        us_set(_current_user(), f"draft:{p}",
               str(body.get("draft") or "")[:20000])
    # «входящее» распознавание: композер забирает текст и чистит
    # ключ пустой строкой (v2.4.23)
    if "stt_result" in body:
        us_set(_current_user(), f"stt_result:{p}",
               str(body.get("stt_result") or "")[:20000])
    resp = {"ok": True}
    if warn:
        resp["warn"] = warn
    return jsonify(resp)


PROTECTED_PROJECTS = {"devin-cli"}   # сам воркер — удалить нельзя


# --- project scoped actions: кнопки-скрипты в интерфейсе проекта -------
#
# Манифест действий — .devin/actions.json в корне репозитория проекта
# (версионируется вместе с кодом, агент может сам дописывать кнопки)
# плюс оверрайд/дополнение из kv pj:<p>.actions (JSON-массив — можно
# держать проектные кнопки без коммита). Элемент массива:
#   {"id":"pull","label":"git pull","icon":"⬇","cmd":"git pull --ff-only",
#    "dir":".",          # подкаталог репа, дефолт корень
#    "timeout":120,      # сек, cap 600
#    "confirm":true,     # диалог «точно?» перед запуском
#    "host":true,        # выполнить на хосте через SSH вместо контейнера
#    "output":true}      # показать хвост вывода (дефолт вкл)
def _proj_actions(p: str) -> list:
    acts = []
    _pd = _proj_dir(p)
    man = _pd and (_pd / ".devin" / "actions.json")
    if man and man.is_file():
        try:
            acts += json.loads(man.read_text(encoding="utf-8"))
        except Exception:
            pass
    try:
        kv = json.loads(pj_get(p, "actions") or "[]")
        if isinstance(kv, list):
            acts += kv
    except Exception:
        pass
    out, seen = [], set()
    for a in acts:
        if not isinstance(a, dict):
            continue
        aid = str(a.get("id") or "")[:40]
        cmd = str(a.get("cmd") or "")[:2000]
        if not aid or not cmd or aid in seen:
            continue
        seen.add(aid)
        try:
            to = min(max(int(a.get("timeout") or 120), 5), 600)
        except (TypeError, ValueError):
            to = 120
        out.append({"id": aid,
                    "label": str(a.get("label") or aid)[:60],
                    "icon": str(a.get("icon") or "⚡")[:8],
                    "cmd": cmd,
                    "dir": str(a.get("dir") or "")[:200],
                    "host": bool(a.get("host")),
                    "confirm": bool(a.get("confirm")),
                    "output": bool(a.get("output", True)),
                    "timeout": to})
    return out[:20]


@app.get("/api/actions")
@login_required
def _api_actions():
    p = (request.args.get("project") or "").strip()
    if not p or not _owns_project(p):
        return jsonify({"ok": False, "error": "нет доступа"}), 403
    acts = [{k: v for k, v in a.items() if k != "cmd"}
            for a in _proj_actions(p)]
    # последний прогон каждой кнопки — бейдж «✓ 5 мин назад»
    last = {}
    for a in acts:
        try:
            last[a["id"]] = json.loads(
                pj_get(p, f"action_last:{a['id']}") or "{}")
        except Exception:
            last[a["id"]] = {}
    return jsonify({"ok": True, "actions": acts, "last": last})


@app.post("/api/action/run")
@login_required
def _api_action_run():
    body = _req_json()
    p = (body.get("project") or "").strip()
    aid = (body.get("id") or "").strip()
    if not p or not _owns_project(p):
        return jsonify({"ok": False, "error": "нет доступа"}), 403
    act = next((a for a in _proj_actions(p) if a["id"] == aid), None)
    if not act:
        return jsonify({"ok": False,
                        "error": "действие не найдено"}), 404
    if act["host"]:
        key = Path("/host-keys/host_key")
        if not key.is_file():
            return jsonify({"ok": False,
                            "error": "нет SSH-ключа к хосту"}), 400
        cmd = ["ssh", "-i", str(key), "-o", "BatchMode=yes",
               "-o", "StrictHostKeyChecking=no",
               "-o", "UserKnownHostsFile=/dev/null",
               "root@host.docker.internal", act["cmd"]]
        cwd = None
    else:
        root = _proj_dir(p)
        d = (root / act["dir"]).resolve() if act["dir"] else root
        if not d.is_dir() or root.resolve() not in \
                (d, *d.parents):
            return jsonify({"ok": False, "error": "плохой dir"}), 400
        cmd = ["bash", "-lc", act["cmd"]]
        cwd = str(d)
    try:
        r = subprocess.run(cmd, cwd=cwd, timeout=act["timeout"],
                           capture_output=True, text=True)
        out = (r.stdout + r.stderr)[-4000:]
        ok = r.returncode == 0
    except subprocess.TimeoutExpired:
        out, ok = f"timeout {act['timeout']}s", False
    except Exception as e:
        out, ok = str(e)[:500], False
    pj_set(p, f"action_last:{aid}", json.dumps(
        {"ts": time.time(), "ok": ok, "tail": out[-1000:]},
        ensure_ascii=False))
    log(f"action {p}/{aid} rc={'ok' if ok else 'fail'}")
    return jsonify({"ok": ok, "output": out if act["output"] else ""})


# --- compose services: статус и логи сервисов проекта на хосте ---------
#
# У проекта в корне может лежать docker-compose.yml — деплой обычно
# происходит на этом же хосте (см. sites/*, aiwebdev.ru и пр.). Панель
# показывает сервисы: жив/лежит + хвост логов. Всё через SSH на хост
# (тот же доступ, что и host-actions): docker-сокет воркеру не нужен.
# yaml-парсера в образе нет — нужны только top-level `name:` и ключи
# `services:`, хватает мини-парсера по индентам.
def _parse_compose_file(path):
    """Мини-парсер compose-файла: (name, [services]). Имена сервисов —
    ключи второго уровня внутри блока services: (индент 2)."""
    name, services = "", []
    in_svc = False
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except Exception:
        return "", []
    for raw in lines:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip())
        if indent == 0:
            in_svc = stripped == "services:" or stripped == "services"
            if stripped.startswith("name:") and not name:
                name = stripped.split(":", 1)[1].strip().strip("\"\'")
            continue
        if in_svc and indent == 2:
            m = re.match(r"^([a-zA-Z0-9_.-]+):\s*(?:#.*)?$", stripped)
            if m:
                services.append(m.group(1))
    return name, services[:30]


def _ssh_host_cmd(cmd, timeout=10):
    """Выполнить команду на хосте; (stdout+stderr, ok). ok=False и при
    отсутствии ключа — UI тогда показывает «хост недоступен»."""
    key = Path("/host-keys/host_key")
    if not key.is_file():
        return "", False
    try:
        r = subprocess.run(
            ["ssh", "-i", str(key), "-o", "BatchMode=yes",
             "-o", "StrictHostKeyChecking=no",
             "-o", "UserKnownHostsFile=/dev/null",
             "-o", "ConnectTimeout=5",
             "root@host.docker.internal", cmd],
            timeout=timeout, capture_output=True, text=True)
        return (r.stdout or "") + (r.stderr or ""), r.returncode == 0
    except Exception:
        return "", False


def _docker_probe(filter_expr, timeout=10):
    """docker ps -a на хосте с фильтром → [{name,state,image,service,
    project,ports}]. Метки compose (service/project) — из .Labels."""
    fmt = ("docker ps -a --filter " + filter_expr +
           " --format \"{{.Names}}\\t{{.State}}\\t{{.Image}}\\t{{.Labels}}\\t{{.Ports}}\"")
    out, ok = _ssh_host_cmd(fmt, timeout)
    rows = []
    if not ok:
        return rows, False
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) < 4:
            continue
        labels = {}
        for piece in parts[3].split(","):
            if "=" in piece:
                k, v = piece.split("=", 1)
                labels[k.strip()] = v.strip()
        rows.append({
            "name": parts[0], "state": parts[1], "image": parts[2],
            "service": labels.get("com.docker.compose.service", ""),
            "project": labels.get("com.docker.compose.project", ""),
            "ports": _norm_ports(parts[4] if len(parts) > 4 else "")})
    return rows, True


def _norm_ports(raw: str) -> str:
    """Порты контейнера из docker ps .Ports → компактная строка через
    запятую. Публикация «0.0.0.0:8080->80/tcp» → «8080→80» (дубли
    ipv4/ipv6 одного маппинга схлопываются), голый expose «3306/tcp» →
    «3306». Ничего не опубликовано/expose — пустая строка."""
    seen = {}   # ключ маппинга → показываемое представление
    for piece in raw.split(","):
        piece = piece.strip()
        if not piece:
            continue
        m = re.match(r"^(?:[\[\w:.%\]]+)?:(\d+)->(\d+)(?:/(\w+))?$",
                     piece)
        if m:   # host:port->port — важен порт хоста, он и есть «открытый»
            host_p, cont_p = m.group(1), m.group(2)
            seen.setdefault((host_p, cont_p),
                            f"{host_p}→{cont_p}" if host_p != cont_p
                            else host_p)
            continue
        m = re.match(r"^(\d+)(?:/(\w+))?$", piece)
        if m:   # expose без публикации — слушает только внутри сети
            seen.setdefault(("", m.group(1)), m.group(1))
    return ", ".join(v for _, v in
                     sorted(seen.items(),
                            key=lambda kv: (int(kv[0][0] or kv[0][1]),
                                            int(kv[0][1]))))


_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]+$")
_compose_cache = {}   # project -> (ts, payload) — не дёргать ssh каждый полл


def _compose_env_project(compose: Path) -> str:
    """COMPOSE_PROJECT_NAME из .env рядом с compose-файлом — сильный
    детерминированный сигнал имени проекта (когда .env есть в папке;
    у гитовых чекаутов его обычно нет — gitignored). Значение
    нормализуется под правила docker compose: lowercase [a-z0-9_-]."""
    try:
        for ln in (compose.parent / ".env").read_text(
                errors="ignore").splitlines():
            ln = ln.strip()
            if ln.startswith("COMPOSE_PROJECT_NAME="):
                v = ln.split("=", 1)[1].strip().strip('"').strip("'")
                return re.sub(r"[^a-z0-9_-]", "", v.lower())
    except OSError:
        pass
    return ""


def _compose_status(p):
    """Статус compose-сервисов проекта. Ответ:
    {services:[{name,state,container,image}], compose_project, host}.
    services пуст — нет compose-файла; host=false — нет доступа по ssh,
    тогда state у всех "unknown"."""
    cached = _compose_cache.get(p)
    if cached and time.time() - cached[0] < 20:
        return dict(cached[1])
    root = _proj_dir(p)
    compose = None
    if root:
        for fn in ("docker-compose.yml", "docker-compose.yaml",
                   "compose.yml", "compose.yaml"):
            if (root / fn).is_file():
                compose = root / fn
                break
    if not compose:
        payload = {"services": [], "compose_project": "", "host": True}
        _compose_cache[p] = (time.time(), payload)
        return dict(payload)
    yname, declared = _parse_compose_file(compose)
    if not declared:
        payload = {"services": [], "compose_project": "", "host": True}
        _compose_cache[p] = (time.time(), payload)
        return dict(payload)
    # имя compose-проекта: оверрайд в kv → name: из yaml →
    # COMPOSE_PROJECT_NAME из .env → ПРЯМОЙ проб по имени проекта панели
    # (почти всегда compose-проект назван так же — детерминированно) →
    # автопоиск по контейнерам с предпочтением имени проекта в голосах
    # (у devin-cli проект на хосте «devin», а папка «devin-cli») →
    # имя папки. Автопоиск по голому имени сервиса НЕНАДЁЖЕН: типовые
    # стеки используют одинаковые имена (app/db/web) — на хосте десятки
    # проектов с service=app, голосование выбирало чужой (mediccrm
    # вместо chat).
    cp = pj_get(p, "compose_project") or yname or \
        _compose_env_project(compose) or ""
    host_ok = True
    rows = []
    if cp and _NAME_RE.match(cp):
        rows, host_ok = _docker_probe(
            "label=com.docker.compose.project=" + cp)
    if not rows and host_ok and _NAME_RE.match(p) and cp != p:
        rows, host_ok = _docker_probe(
            "label=com.docker.compose.project=" + p)
        if rows:
            cp = p
    if not rows and host_ok:
        # автопоиск: контейнер первого сервиса выдаёт реальное имя проекта
        probe_rows, probe_ok = _docker_probe(
            "label=com.docker.compose.service=" + declared[0])
        host_ok = host_ok and probe_ok
        cps = [r["project"] for r in probe_rows if r["project"]]
        if cps:
            # имя проекта панели среди кандидатов — почти наверняка оно;
            # иначе большинство голосов (при ничьей — произвол, но это
            # последний фолбэк перед именем папки)
            cp_disc = p if p in cps else max(set(cps), key=cps.count)
            if _NAME_RE.match(cp_disc):
                rows, host_ok = _docker_probe(
                    "label=com.docker.compose.project=" + cp_disc)
                if rows:
                    cp = cp_disc
    if not cp:
        cp = p
    by_svc = {}
    for r in rows:
        if r["service"]:
            by_svc[r["service"]] = r
    services = []
    for svc in declared:
        r = by_svc.pop(svc, None)
        services.append({
            "name": svc,
            "state": (r["state"] if r else
                      "absent" if host_ok else "unknown"),
            "container": r["name"] if r else "",
            "image": r["image"] if r else "",
            "ports": r["ports"] if r else ""})
    # контейнеры проекта, не объявленные в yaml (переименовали сервис и пр.)
    for svc, r in sorted(by_svc.items()):
        services.append({"name": svc, "state": r["state"],
                         "container": r["name"], "image": r["image"],
                         "ports": r["ports"], "extra": True})
    payload = {"services": services, "compose_project": cp,
               "host": host_ok}
    _compose_cache[p] = (time.time(), payload)
    return dict(payload)


@app.get("/api/compose")
@login_required
def _api_compose():
    p = (request.args.get("project") or "").strip()
    if not p or not _owns_project(p):
        return jsonify({"ok": False, "error": "нет доступа"}), 403
    d = _compose_status(p)
    return jsonify({"ok": True, **d})


_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x07]*\x07")


@app.get("/api/compose/logs")
@login_required
def _api_compose_logs():
    p = (request.args.get("project") or "").strip()
    svc = (request.args.get("service") or "").strip()
    if not p or not _owns_project(p):
        return jsonify({"ok": False, "error": "нет доступа"}), 403
    if not svc or not re.fullmatch(r"[a-zA-Z0-9_.-]+", svc):
        return jsonify({"ok": False, "error": "bad service"}), 400
    try:
        tail = min(max(int(request.args.get("tail") or 15), 1), 200)
    except (TypeError, ValueError):
        tail = 15
    st = _compose_status(p)
    entry = next((s for s in st["services"] if s["name"] == svc), None)
    if not entry:
        return jsonify({"ok": False, "error": "сервис не найден"}), 404
    if not entry["container"]:
        return jsonify({"ok": True, "logs": "",
                        "state": entry["state"]})
    if not re.fullmatch(r"[a-zA-Z0-9_.-]+", entry["container"]):
        return jsonify({"ok": False, "error": "bad container"}), 400
    out, ok = _ssh_host_cmd(
        "docker logs --tail " + str(tail) + " " + entry["container"] +
        " 2>&1", timeout=12)
    out = _ANSI_RE.sub("", out)[-6000:]
    return jsonify({"ok": ok, "logs": out, "state": entry["state"]})



@app.post("/api/project/delete")
@login_required
def _api_project_delete():
    """Удалить проект: каталог PROJECTS_ROOT/<name> и строки в БД
    (owner, ws, acl, instr_attach, kv pj:<name>.*). GitHub не трогаем.
    Защищённые проекты и проект с бегущей задачей — нельзя."""
    p = (_req_json().get("project") or "").strip()
    if not p or not _owns_project(p):
        return jsonify({"ok": False, "error": "нет доступа"}), 403
    if p in PROTECTED_PROJECTS:
        return jsonify({"ok": False,
                        "error": "это проект самого воркера — "
                                 "удалять нельзя"}), 409
    with _run_lock:
        if p in RUNNING_PROJS:
            return jsonify({"ok": False,
                            "error": "по проекту идёт задача — "
                                     "дождись или останови"}), 409
    # кастомная папка (pj:<p>.dir) — НЕ стираем: она вне воркера,
    # пользовательское содержимое остаётся на диске; сносим только
    # дефолтную PROJECTS_ROOT/<имя>
    custom_dir = (pj_get(p, "dir") or "").strip()
    root = PROJECTS_ROOT / p if PROJECTS_ROOT else None
    db_exec("DELETE FROM project_owner WHERE name=%s", (p,))
    db_exec("DELETE FROM project_ws WHERE name=%s", (p,))
    db_exec("DELETE FROM project_acl WHERE name=%s", (p,))
    db_exec("DELETE FROM instr_attach WHERE project=%s", (p,))
    db_exec("DELETE FROM kv WHERE k LIKE %s", (f"pj:{p}.%",))
    if not custom_dir:
        shutil.rmtree(root, ignore_errors=True)
    log(f"project {p} deleted by {_current_user()}")
    return jsonify({"ok": True})


@app.post("/api/attach")
@login_required
def _api_attach():
    """Загрузить файл для прикрепления к задаче. Имя — ?name= или
    заголовок X-Filename; тело — raw bytes (до 50 МБ). Ответ — id
    вложения, передаётся в /api/tasks полем attach."""
    name = (request.args.get("name")
            or request.headers.get("X-Filename") or "file")
    name = re.sub(r"[^A-Za-z0-9а-яА-Я_.() -]+", "_",
                  Path(name).name)[:120] or "file"
    data = request.get_data()
    if not data:
        return jsonify({"ok": False, "error": "пустой файл"}), 400
    if len(data) > 50 * 1024 * 1024:
        return jsonify({"ok": False, "error": "файл > 50 МБ"}), 400
    ATTACH_DIR.mkdir(parents=True, exist_ok=True)
    att_id = f"{_current_user()}-{secrets.token_hex(4)}-{name}"
    (ATTACH_DIR / att_id).write_bytes(data)
    return jsonify({"ok": True, "id": att_id, "name": name})


@app.get("/api/settings")
@login_required
def _api_settings_get():
    """Настройки текущего юзера; секреты уходят маской …хвост.
    `env` — env-фолбэк каждого поля (маской), `effective` — итоговое
    значение, которое реально уйдёт в работу."""
    u = _current_user()
    # поля показывают реальные значения (запрос от юзера) — поэтому
    # отдаём расшифрованные; env тоже в открытом виде
    mine = {}
    for k, v in _us_raw(u).items():
        mine[k] = us_get(u, k) if isinstance(v, str) and             v.startswith("enc:v1:") else v
    fields, eff = [], {}
    for k, l, s, h, e, g, kd in SETTING_FIELDS:
        ev = os.environ.get(e, "")
        fields.append({"key": k, "label": l, "secret": s, "hint": h,
                       "env": ev, "set": k in mine,
                       "group": g, "kind": kd})
        eff[k] = mine.get(k) or ev
    return jsonify({"ok": True, "settings": mine, "effective": eff,
                    "fields": fields,
                    "groups": [{"key": g, "label": t, "hint": h}
                               for g, t, h in SETTING_GROUPS]})


@app.post("/api/settings")
@login_required
def _api_settings_set():
    """Сохранить настройки: непустые значения пишутся (секреты
    шифруются), пустые пропускаются. bool-поля — всегда 0/1.
    Удаление — отдельным списком clear: [key…]."""
    body = _req_json()
    u = _current_user()
    old_tg = us_get(u, "telegram.bot_token")
    old_chat = us_get(u, "telegram.chat_id")
    for k in body.get("clear") or []:
        us_set(u, k, "")
    for k, l, s, h, e, g, kd in SETTING_FIELDS:
        if k not in body:
            continue
        v = body[k]
        if kd == "bool":
            us_set(u, k, "1" if str(v) in ("1", "true", "True") else "0")
        elif isinstance(v, str) and v != "":
            us_set(u, k, v)
    new_tg = us_get(u, "telegram.bot_token")
    new_chat = us_get(u, "telegram.chat_id")
    if new_tg != old_tg:
        if old_tg:
            try:    # снять вебхук со старого токена
                tg_api("deleteWebhook", _token=old_tg)
            except Exception as e:
                log(f"deleteWebhook for old bot of {u}: {e}")
        if new_tg:
            register_bot_webhook(u, new_tg)
    # проверка связки бот+чат: при смене токена или адресата шлём
    # пробное сообщение новым ботом — юзер сразу видит, что его
    # бот+канал живы (и понятная ошибка, если бот не админ канала)
    warn = ""
    if new_tg and new_chat and \
            (new_tg != old_tg or new_chat != old_chat):
        try:
            tg_api("sendMessage", chat_id=int(new_chat),
                   text="✅ Бот подключён — уведомления воркера будут "
                        "приходить сюда.",
                   _token=new_tg)
        except Exception as e:
            warn = (f"бот не смог написать в chat {new_chat}: {e} — "
                    "добавь его участником/админом в чат или канал")
            log(f"tg settings test send for {u} failed: {e}")
    return jsonify({"ok": True, "warn": warn})


@app.post("/api/ws/active")
@login_required
def _api_ws_active():
    wid = int((_req_json().get("id") or 0))
    u = _current_user()
    if wid not in [w["id"] for w in _user_ws(u)]:
        return jsonify({"ok": False, "error": "нет такого"}), 404
    kv_set(f"ws:{u}", str(wid))
    return jsonify({"ok": True})


@app.post("/api/project/ws")
@login_required
def _api_project_ws():
    """Перенести проект в другое своё пространство (точка в селекте)."""
    body = _req_json()
    p = (body.get("project") or "").strip()
    wid = int(body.get("ws") or 0)
    u = _current_user()
    if not _owns_project(p):
        return jsonify({"ok": False, "error": "нет доступа"}), 403
    if wid not in [w["id"] for w in _user_ws(u)]:
        return jsonify({"ok": False, "error": "нет такого"}), 404
    db_exec("INSERT INTO project_ws(user, name, ws_id) VALUES(%s,%s,%s)"
            " ON DUPLICATE KEY UPDATE ws_id=VALUES(ws_id)", (u, p, wid))
    return jsonify({"ok": True})


@app.get("/api/status")
@login_required
def _api_status():
    return jsonify(api_status())


@app.get("/api/projects")
@login_required
def _api_projects():
    return jsonify(api_projects())


@app.get("/api/models")
@login_required
def _api_models():
    return jsonify(api_models(
        fresh=request.args.get("fresh") == "1",
        agent=(request.args.get("agent") or "").strip()))


def _agents_state(user: str) -> dict:
    """Движки для UI: список с флагом авторизации + дефолтный юзера.
    Ничего не настроено → feed показывает пустое состояние."""
    items = [{"key": k, "label": ag["label"],
              "configured": agent_configured(k, user),
              "auth_url": ag.get("auth_url") or "",
              "cred_field": ag.get("cred_key") or ""}
             for k, ag in AGENTS.items()]
    return {"agents": items, "default": agent_default(user),
            "any": any(i["configured"] for i in items)}


@app.get("/api/agents")
@login_required
def _api_agents():
    return jsonify(_agents_state(_current_user()))


@app.post("/api/agents")
@login_required
def _api_agents_set():
    body = _req_json()
    a = (body.get("agent") or "").strip()
    if a and a not in AGENTS:
        return jsonify({"ok": False, "error": "неизвестный движок"}), 400
    # движок «по умолчанию» юзера — выбор в шапке; пусто = сброс
    us_set(_current_user(), "agent", a)
    return jsonify({"ok": True, "default": agent_default(_current_user())})


DISCUSS_PROMPT = """\
Ты — формализатор задач для AI-агента Devin. Пользователь набрасывает \
сырую идею (часто голосом, сбивчиво). Твоя работа — превратить её в \
чёткую постановку задачи для агента-программиста.

В КАЖДОМ ответе выводи ПОЛНУЮ обновлённую постановку (не дельту):
- ## Цель — что должно получиться;
- ## Что сделать — нумерованный план работ по шагам;
- ## Критерии приёмки — как проверить, что готово.

Отвечай по-русски, markdown, без воды. Если пользователь уточняет или \
спорит — учитывай и переписывай постановку целиком. Не задавай встречных \
вопросов простынёй: спорное отражай в плане как открытый пункт.

ВАЖНО: ничего не пиши в файлы, не меняй код; весь ответ — в финальном \
сообщении. Читать код и смотреть репозиторий можно свободно — при \
вопросах о коде изучай его и отвечай по факту, с учётом реального \
состояния репозитория. Не вызывай инструменты, меняющие что-либо \
(запись, установка пакетов, git push и т.п.) — они будут отклонены. \
Не исследуй хост/сервер и ничего вне каталога проекта: доступа нет, \
вызывать такие команды бессмысленно.

ФОРМАТ: в конце сессии выведи строку === ПОСТАНОВКА === (ровно одну) \
и после неё — только полную постановку задачи, без лишних слов. \
Промежуточные рассуждения — до маркера."""


def _devin_discuss(msgs: list, user: str | None = None,
                   proj: str | None = None,
                   job: dict | None = None) -> str:
    """Формализация черновика через сам Devin CLI: одноразовая read-only
    сессия в каталоге проекта (читает код и отвечает на вопросы по нему),
    вся история диалога — в промпте. Ответ — stdout сессии.
    job — живой статус для опроса из GET /api/discuss (tail = последняя
    осмысленная строка вывода сессии)."""
    # Каждая assistant-реплика — накопительная полная постановка, поэтому
    # в промпт идут ВСЕ сообщения пользователя с первого (все правки и
    # уточнения учитываются до «Нового обсуждения») + последняя
    # постановка целиком. Ранние постановки дублируют позднюю — без них
    # контекст не раздувается на длинных обсуждениях.
    last_ai = max((i for i, m in enumerate(msgs)
                   if m["role"] == "assistant"), default=-1)
    parts = [DISCUSS_PROMPT, "", "ДИАЛОГ (полностью, с самого начала):"]
    for i, m in enumerate(msgs):
        if m["role"] == "assistant" and i != last_ai:
            continue
        who = "Пользователь" if m["role"] == "user" \
            else "Постановка (твой прошлый ответ)"
        parts.append(f"{who}:\n{m['text']}")
    parts.append("Выдай актуальную полную постановку задачи, учитывая "
                 "ВЕСЬ диалог с первого сообщения.")
    prompt = "\n\n".join(parts)

    tmpdir = None
    _pd = _proj_dir(proj) if proj else None
    if _pd and _pd.is_dir() and _owns_project(proj):
        workdir = _pd                           # репо проекта — читаем код
    else:
        tmpdir = Path(tempfile.mkdtemp(prefix="discuss-", dir="/tmp"))
        workdir = tmpdir
    env = dict(os.environ)
    key = uset("devin.api_key", user, "WINDSURF_API_KEY")
    if key:
        env["WINDSURF_API_KEY"] = key
    env["DEVIN_WORKDIR"] = str(workdir)
    env["DEVIN_CONTINUE"] = "false"
    # сессии discuss — в сторе проекта, а не в глобальной базе
    env.update(_sess_env(_sess_key(proj), workdir if not tmpdir
                                   else None))
    try:
        p = subprocess.Popen(
            ["devin", "--model", current_model(),
             "--permission-mode", "dangerous",
             "--respect-workspace-trust", "false",
             "-p", prompt],
            env=env, cwd=str(workdir),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, errors="replace")
        lines = []

        def _reader():                       # живой хвост для статуса
            for line in p.stdout:
                lines.append(line)
                t = line.strip()
                if job is not None and t:
                    job["tail"] = re.sub(r"warning:[^\n]*", "", t)[-160:]

        rd = threading.Thread(target=_reader, daemon=True)
        rd.start()
        try:
            p.wait(timeout=600)
        except subprocess.TimeoutExpired:
            p.kill()
            raise RuntimeError("devin не ответил за 10 минут")
        rd.join(timeout=5)
        out = "".join(lines)
        # warning'и CLI об отклонённых вызовах — служебный шум, не ответ.
        # Регексом, не построчно: warning иногда сливается с текстом
        # без перевода строки («...хранилища.warning: rejected…»).
        out = re.sub(r"warning:[^\n]*", "", out)
        out = re.sub(r"[ \t]+(\n|$)", r"\1", out).strip()
        # stdout — весь транскрипт сессии с промежуточными рассуждениями;
        # в диалог идёт только финальная постановка после маркера
        if "=== ПОСТАНОВКА ===" in out:
            out = out.rsplit("=== ПОСТАНОВКА ===", 1)[1].strip()
        if p.returncode != 0 and not out:
            raise RuntimeError(f"devin exit {p.returncode}")
        if not out:
            raise RuntimeError("пустой ответ devin")
        return out
    except subprocess.TimeoutExpired:
        raise RuntimeError("devin не ответил за 10 минут")
    finally:
        if tmpdir:
            shutil.rmtree(tmpdir, ignore_errors=True)


def _discuss_key(u: str, proj: str | None) -> str:
    return f"us:{u}.discuss:{proj or '_'}"


# Фоновые devin-сессии обсуждения: ключ f"{u}|{proj}" → статус задачи.
# Фронт опрашивает GET и показывает, жив ли процесс и что он делает.
DISCUSS_JOBS = {}
DISCUSS_LOCK = threading.Lock()


def _discuss_job(u: str, proj: str | None) -> dict | None:
    j = DISCUSS_JOBS.get(f"{u}|{proj or '_'}")
    if not j:
        return None
    return {"status": j["status"], "tail": j.get("tail", ""),
            "elapsed": int(time.time() - j["t0"]),
            "error": j.get("error", "")}


@app.get("/api/discuss")
@login_required
def _api_discuss_get():
    """История обсуждения проекта — переживает устройства: начал на
    телефоне, продолжил на компьютере. job — статус фоновой сессии."""
    u = _current_user()
    proj = (request.args.get("project") or "").strip()
    if proj and not _owns_project(proj):
        abort(403)
    try:
        msgs = json.loads(kv_get(_discuss_key(u, proj or None)) or "[]")
    except Exception:
        msgs = []
    return jsonify({"ok": True, "history": msgs[-40:],
                    "job": _discuss_job(u, proj or None)})


@app.post("/api/discuss")
@login_required
def _api_discuss():
    """«Обсудить»: Devin формализует сырую идею в постановку задачи.
    Тело: {"history": [...], "project": "..."} — история диалога,
    последнее сообщение — от юзера. action=clear стирает историю.
    История хранится в kv и продолжается на любом устройстве."""
    b = _req_json()
    proj = (b.get("project") or "").strip() or None
    u = _current_user()
    if proj and not _owns_project(proj):
        abort(403)
    key = _discuss_key(u, proj)
    if b.get("action") == "clear":
        kv_set(key, "[]")
        return jsonify({"ok": True})
    hist = b.get("history") or []
    msgs = []
    for m in hist[-40:]:
        t = (m.get("text") or "")[:8000]
        if t:
            msgs.append({"role": "assistant" if m.get("role") == "assistant"
                         else "user", "text": t})
    if not msgs or msgs[-1]["role"] != "user":
        return jsonify({"ok": False, "error": "пустой ввод"}), 400
    # сессия идёт минутами — в фоне; статус смотрит фронт через GET
    jkey = f"{u}|{proj or '_'}"
    with DISCUSS_LOCK:
        j = DISCUSS_JOBS.get(jkey)
        if j and j["status"] == "running":
            return jsonify({"ok": False,
                            "error": "Devin ещё отвечает — дождись "
                                     "конца таймера"}), 409
        j = {"status": "running", "t0": time.time(), "tail": "",
             "error": ""}
        DISCUSS_JOBS[jkey] = j

    def _run():
        try:
            text = _devin_discuss(msgs, u, proj, j)
            kv_set(key, json.dumps(
                (msgs + [{"role": "assistant", "text": text}])[-40:],
                ensure_ascii=False))
            j["status"] = "done"
        except Exception as e:
            log(f"discuss: {e}")
            j["status"] = "error"
            j["error"] = str(e)[:300]

    threading.Thread(target=_run, daemon=True).start()
    return jsonify({"ok": True, "running": True})


@app.get("/api/tasks")
@login_required
def _api_tasks():
    try:
        limit = int(request.args.get("limit", "5"))
    except ValueError:
        limit = 5
    proj = request.args.get("project")
    if proj and not _owns_project(proj):
        abort(403)
    return jsonify(api_tasks(proj,
                             min(max(limit, 1), 50),
                             request.args.get("before"),
                             request.args.get("topic")))


@app.get("/api/topic/stats")
@login_required
def _api_topic_stats():
    """Статистика колонки: строки topic_stats + итоги. Живёт отдельно
    от карточек — удаление задачи статистику не трогает."""
    proj = request.args.get("project")
    if proj and not _owns_project(proj):
        abort(403)
    tid = request.args.get("topic") or "main"
    if tid == "main":
        rows = db_query(
            "SELECT id, stem, created, model, prompt_tok, cached_tok,"
            " completion_tok, cost, duration FROM topic_stats"
            " WHERE project=%s AND topic_id IS NULL"
            " ORDER BY created DESC LIMIT 500", (proj,))
    else:
        rows = db_query(
            "SELECT id, stem, created, model, prompt_tok, cached_tok,"
            " completion_tok, cost, duration FROM topic_stats"
            " WHERE project=%s AND topic_id=%s"
            " ORDER BY created DESC LIMIT 500", (proj, int(tid)))
    return jsonify({"ok": True, "rows": rows, "total": {
        "tasks": len(rows),
        "prompt": sum(r["prompt_tok"] or 0 for r in rows),
        "cached": sum(r["cached_tok"] or 0 for r in rows),
        "completion": sum(r["completion_tok"] or 0 for r in rows),
        "cost": round(sum(r["cost"] or 0 for r in rows), 4),
        "duration": sum(r["duration"] or 0 for r in rows)}})


@app.post("/api/topic/stats/clear")
@login_required
def _api_topic_stats_clear():
    """«Очистить историю» в статистике темы — стирает только записи
    topic_stats, карточки и темы не трогает."""
    d = request.get_json(force=True, silent=True) or {}
    proj = d.get("project")
    if proj and not _owns_project(proj):
        abort(403)
    tid = d.get("topic") or "main"
    if tid == "main":
        db_exec("DELETE FROM topic_stats WHERE project=%s"
                " AND topic_id IS NULL", (proj,))
    else:
        db_exec("DELETE FROM topic_stats WHERE project=%s"
                " AND topic_id=%s", (proj, int(tid)))
    return jsonify({"ok": True})


@app.get("/api/task/<stem>/prompt")
@login_required
def _api_task_prompt(stem: str):
    """Полный текст задачи: на карточке показано превью (2000 символов),
    полный догружается по кнопке «показать весь текст»."""
    rows = db_query("SELECT project, prompt, user FROM tasks WHERE stem=%s",
                    (stem,))
    if not rows:
        abort(404)
    r = rows[0]
    if r["project"] and not _owns_project(r["project"]):
        abort(403)
    if not _vis_owns(r.get("user"), project=r.get("project")):
        abort(403)
    return jsonify({"ok": True, "prompt": r["prompt"] or ""})


@app.get("/api/task/<stem>/attach")
@app.get("/api/task/<stem>/attach/<int:i>")
@login_required
def _api_task_attach(stem: str, i: int = 0):
    """Прикреплённый файл задачи. До запуска живёт в ATTACH_DIR по id
    из opts:<stem>.attach; после — в .progress/<stem>.attach(.N).
    Отдаётся inline: картинки показываются в чат-пузырях «💬 Диалог»,
    остальное открывается/скачивается по ссылке-чипу."""
    import mimetypes
    from flask import send_file
    if not re.match(r"^[A-Za-z0-9_-]+$", stem):
        abort(404)
    rows = db_query("SELECT project, user FROM tasks WHERE stem=%s", (stem,))
    if not rows or (rows[0]["project"]
                    and not _owns_project(rows[0]["project"])) \
            or not _vis_owns(rows[0].get("user"), project=rows[0].get("project")):
        abort(404)
    try:
        o = json.loads(kv_get(f"opts:{stem}") or "{}")
    except ValueError:
        o = {}
    att = o.get("attach")
    atts = att if isinstance(att, list) else ([att] if att else [])
    name = _attach_disp_name(atts[i]) if 0 <= i < len(atts) else ""
    # после запуска задачи файл переезжает рядом с промптом
    cand = TASKS_DIR / ".progress" / (
        f"{stem}.attach" if i == 0 else f"{stem}.attach.{i + 1}")
    if not cand.is_file() and 0 <= i < len(atts) \
            and "/" not in atts[i]:
        queued = ATTACH_DIR / atts[i]
        if queued.is_file():
            cand = queued
    if not cand.is_file():
        abort(404)
    dl = name or cand.name
    mime = mimetypes.guess_type(dl)[0] or "application/octet-stream"
    return send_file(cand, mimetype=mime, as_attachment=False,
                     download_name=dl)


@app.get("/api/files")
@login_required
def _api_files():
    """One directory level of the selected project's file tree. The web
    panel lazy-loads children on each expand — a full recursive listing
    of a big repo would hang the request (and the browser)."""
    proj = (request.args.get("project") or "").strip()
    rel = (request.args.get("path") or "").strip().strip("/")
    root = _proj_root(proj)
    try:
        base = root.resolve()
        target = (base / rel).resolve()
    except OSError:
        return jsonify({"ok": False, "error": "bad path"}), 400
    if not target.is_relative_to(base):   # ../ traversal stays out
        return jsonify({"ok": False, "error": "bad path"}), 400
    if not target.is_dir():
        return jsonify({"ok": False, "error": "not a dir"}), 404
    try:
        items = sorted(
            (p for p in target.iterdir() if p.name != ".git"),
            key=lambda p: (not p.is_dir(), p.name.lower()))
    except OSError as e:
        return jsonify({"ok": False, "error": str(e)[:200]}), 500
    entries = [{"name": it.name,
                "type": "dir" if it.is_dir() else "file"}
               for it in items[:500]]
    return jsonify({"ok": True, "path": rel, "entries": entries,
                    "truncated": len(items) > 500})


def _proj_root(proj: str) -> Path:
    if proj:
        pdir = _proj_dir(proj)
        if pdir and pdir.is_dir():
            if not _owns_project(proj):
                abort(403)
            return pdir
        if pdir is not None:
            # именованный проект без папки — это НЕ workspace: иначе
            # панель показывает чужие изменения/ветки из WORKDIR
            abort(404)
    return WORKDIR


def _main_branch(root: Path, proj: str) -> str:
    """Рабочая ветка проекта: pj:<proj>.main_branch, иначе remote HEAD,
    иначе main/master/первая."""
    mb = pj_get(proj, "main_branch") if proj else ""
    if mb:
        return mb
    rc, out = _git(root, "symbolic-ref", "--short",
                   "refs/remotes/origin/HEAD")
    if rc == 0 and out.strip():
        return out.strip().split("/", 1)[-1]
    for cand in ("main", "master", "develop"):
        rc, _ = _git(root, "rev-parse", "--verify", f"refs/heads/{cand}")
        if rc == 0:
            return cand
    rc, out = _git(root, "branch", "--show-current")
    return out.strip() or "main"


def _stash_count(root: Path, branch: str) -> int:
    """Автостэши воркера для ветки — маркер 'auto:<branch>' в stash list."""
    rc, out = _git(root, "stash", "list")
    if rc != 0:
        return 0
    return sum(1 for ln in out.splitlines()
               if f"auto:{branch}" in ln)


def _proj_busy(proj: str) -> bool:
    """У проекта есть задача в очереди или в работе — гит-операции,
    меняющие дерево/HEAD (switch/new/merge/commit), в это время
    опасны: бегущий агент может писать файлы и коммитить на ту
    ветку, на которой стартовал."""
    with _run_lock:
        if proj in RUNNING_PROJS:
            return True
    return bool(db_query(
        "SELECT 1 FROM tasks WHERE project=%s AND status='queued'"
        " LIMIT 1", (proj,)))


_BRANCH_BUSY_ERR = ("по проекту идёт или ждёт очереди задача — "
                    "операции с ветками заблокированы до её "
                    "завершения")


@app.post("/api/repo/commit")
@login_required
def _api_repo_commit():
    """Ручной коммит+пуш текущего состояния проекта — кнопка в баре
    ветки. Отдельно от /api/commit (тот привязан к задаче)."""
    proj = (_req_json().get("project") or "").strip()
    root = _proj_root(proj)
    if not (root / ".git").exists():
        return jsonify({"ok": False, "error": "нет репо"}), 400
    if _proj_busy(proj):
        return jsonify({"ok": False, "error": _BRANCH_BUSY_ERR}), 409
    out = []
    u = _current_user()
    gname = uset("git.name", u, "GIT_USER_NAME", "") or "webdev"
    gemail = uset("git.email", u, "GIT_USER_EMAIL", "") or "webdev@local"
    _, st = _git(root, "status", "--porcelain")
    if st:
        for args in (("add", "-A"),
                     ("-c", f"user.name={gname}",
                      "-c", f"user.email={gemail}",
                      "commit", "-m", "web: ручной коммит")):
            rc, o = _git(root, *args)
            out.append(o)
            if rc != 0:
                return jsonify({"ok": False, "error": o[:300]})
    rc, o = _git(root, "push")
    if rc != 0 and "no upstream branch" in o:
        # у feature-ветки нет upstream — пушим с установкой -u
        _, br = _git(root, "branch", "--show-current")
        br = br.strip()
        if br:
            rc, o = _git(root, "push", "-u", "origin", br)
    out.append(o)
    return jsonify({"ok": rc == 0,
                    "result": "\n".join(out)[-1500:],
                    "error": None if rc == 0 else o[:300]})


@app.get("/api/branches")
@login_required
def _api_branches():
    """Секция «Ветки»: локальные ветки + признаки remote/ahead/behind/
    автостэшей/грязи текущей."""
    proj = (request.args.get("project") or "").strip()
    root = _proj_root(proj)
    res = {"ok": True, "branches": [], "main": "", "current": ""}
    if proj_nogit(proj, root):
        return jsonify(res)
    rc, cur = _git(root, "branch", "--show-current")
    cur = cur.strip()
    rc, remotes = _git(root, "for-each-ref",
                       "--format=%(refname:short)", "refs/remotes/origin")
    remote_set = {ln.split("/", 1)[-1] for ln in remotes.splitlines()}
    rc, out = _git(root, "for-each-ref",
                   "--format=%(refname:short)|%(upstream:track)",
                   "refs/heads")
    rc2, dirty = _git(root, "status", "--porcelain")
    branches = []
    for ln in out.splitlines():
        name, _, track = ln.partition("|")
        ahead = behind = 0
        m = re.search(r"ahead (\d+)", track)
        if m:
            ahead = int(m.group(1))
        m = re.search(r"behind (\d+)", track)
        if m:
            behind = int(m.group(1))
        branches.append({
            "name": name, "current": name == cur,
            "remote": name in remote_set,
            "ahead": ahead, "behind": behind,
            "stash": _stash_count(root, name),
            "dirty": len(dirty.splitlines()) if name == cur else 0})
    res.update({"branches": branches, "current": cur,
                "main": _main_branch(root, proj),
                "busy": _proj_busy(proj)})
    return jsonify(res)


@app.post("/api/branch/switch")
@login_required
def _api_branch_switch():
    """Переключение ветки с автостэшем: грязное дерево уходит в
    'auto:<ветка>' stash, на целевой ветке её stash достаётся обратно."""
    body = _req_json()
    proj = (body.get("project") or "").strip()
    br = (body.get("branch") or "").strip()
    root = _proj_root(proj)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,80}", br):
        return jsonify({"ok": False, "error": "bad branch"}), 400
    if not (root / ".git").exists():
        return jsonify({"ok": False, "error": "нет репо"}), 400
    if _proj_busy(proj):
        return jsonify({"ok": False, "error": _BRANCH_BUSY_ERR}), 409
    _, cur = _git(root, "branch", "--show-current")
    cur = cur.strip()
    _, dirty = _git(root, "status", "--porcelain")
    stashed = popped = False
    if dirty:
        rc, o = _git(root, "stash", "push", "-u",
                     "-m", f"auto:{cur}")
        if rc != 0:
            return jsonify({"ok": False, "error": f"stash: {o[:300]}"})
        stashed = True
    rc, o = _git(root, "checkout", br)
    if rc != 0:
        # откат: достаём стэш обратно
        if stashed:
            _git(root, "stash", "pop")
        return jsonify({"ok": False, "error": f"checkout: {o[:300]}"})
    # достаём автостэш целевой ветки
    _, lst = _git(root, "stash", "list")
    for i, ln in enumerate(lst.splitlines()):
        if f"auto:{br}" in ln:
            rc2, o2 = _git(root, "stash", "pop", f"stash@{{{i}}}")
            popped = rc2 == 0
            break
    log(f"branch switch {cur} -> {br} in {proj or 'wd'} "
        f"(stashed={stashed} popped={popped})")
    return jsonify({"ok": True, "current": br,
                    "stashed": stashed, "popped": popped})


@app.post("/api/branch/new")
@login_required
def _api_branch_new():
    """Создать ветку от текущей и сразу на неё перейти."""
    body = _req_json()
    proj = (body.get("project") or "").strip()
    br = (body.get("name") or "").strip()
    root = _proj_root(proj)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,80}", br):
        return jsonify({"ok": False, "error": "bad name"}), 400
    if _proj_busy(proj):
        return jsonify({"ok": False, "error": _BRANCH_BUSY_ERR}), 409
    rc, o = _git(root, "checkout", "-b", br)
    if rc != 0:
        return jsonify({"ok": False, "error": o[:300]})
    log(f"branch new {br} in {proj or 'wd'}")
    return jsonify({"ok": True, "current": br})


@app.post("/api/branch/push")
@login_required
def _api_branch_push():
    """Запушить ветку в origin (ветки нет на репо)."""
    body = _req_json()
    proj = (body.get("project") or "").strip()
    br = (body.get("branch") or "").strip()
    root = _proj_root(proj)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,80}", br):
        return jsonify({"ok": False, "error": "bad branch"}), 400
    if _proj_busy(proj):
        return jsonify({"ok": False, "error": _BRANCH_BUSY_ERR}), 409
    rc, o = _git(root, "push", "-u", "origin", br)
    if rc != 0:
        return jsonify({"ok": False, "error": o[:400]})
    return jsonify({"ok": True})


@app.post("/api/branch/merge")
@login_required
def _api_branch_merge():
    """Слить текущую ветку в рабочую (pj.main_branch): checkout main ->
    merge -> push; при конфликте — abort и назад."""
    body = _req_json()
    proj = (body.get("project") or "").strip()
    root = _proj_root(proj)
    if _proj_busy(proj):
        return jsonify({"ok": False, "error": _BRANCH_BUSY_ERR}), 409
    main = _main_branch(root, proj)
    _, cur = _git(root, "branch", "--show-current")
    cur = cur.strip()
    if cur == main:
        return jsonify({"ok": False, "error": "уже на рабочей ветке"})
    _, dirty = _git(root, "status", "--porcelain")
    if dirty:
        return jsonify({"ok": False,
                        "error": "сначала закоммить или стэшнуть "
                                 "незакоммиченные изменения"})
    out = []
    rc, o = _git(root, "checkout", main)
    out.append(o)
    if rc != 0:
        return jsonify({"ok": False, "error": o[:300]})
    rc, o = _git(root, "merge", "--no-edit", cur)
    out.append(o)
    if rc != 0:
        _git(root, "merge", "--abort")
        _git(root, "checkout", cur)
        return jsonify({"ok": False,
                        "error": f"конфликт слияния: {o[:300]}"})
    rc, o = _git(root, "push")
    out.append(o)
    log(f"merged {cur} -> {main} in {proj or 'wd'}")
    return jsonify({"ok": True, "current": main,
                    "result": "\n".join(out)[-2000:]})


def _norm_repo_url(url: str) -> str:
    """URL репо -> 'host/group/repo' (без схемы, токена и .git)."""
    p = _parse_remote(url or "")
    return f"{p[0]}/{p[1]}" if p else ""


@app.get("/api/repos/browse")
@login_required
def _api_repos_browse():
    """«Обзор репозиториев» — список репо со всех git-хостов юзера
    (kv.git_creds + gitlab.base_url/env), added — по совпадению
    remote URL, а не имени папки."""
    u = _current_user()
    creds = _creds()  # с учётом legacy-глобальных ключей админа
    # remote-урлы всех локальных проектов -> 'host/group/repo'
    have = set()
    for d in (PROJECTS_ROOT.iterdir() if PROJECTS_ROOT else []):
        if d.is_dir() and (d / ".git").exists():
            rc, url = _git(d, "remote", "get-url", "origin")
            if rc == 0:
                have.add(_norm_repo_url(url))
    # gitlab: базовый URL из настроек + env-токен в дополнение к creds
    gl_base = urllib.parse.urlparse(uset(
        "gitlab.base_url", u, "GITLAB_BASE_URL",
        "https://gitlab.com")).hostname or "gitlab.com"
    hosts = dict(creds)
    hosts.setdefault("github.com", os.environ.get("GITHUB_TOKEN", ""))
    hosts.setdefault(gl_base, os.environ.get("GITLAB_TOKEN", ""))
    out, errors = [], {}
    for host, tok in hosts.items():
        if not tok:
            continue
        if host == "github.com":
            data, err = _http_json(
                "https://api.github.com/user/repos?per_page=100"
                "&sort=updated&affiliation=owner,collaborator",
                {"Authorization": f"Bearer {tok}"})
            for r in data or []:
                key = f"github.com/{r.get('full_name', '')}"
                out.append({"host": host, "name": r.get("full_name"),
                            "desc": r.get("description") or "",
                            "url": r.get("clone_url") or "",
                            "added": key in have})
        else:
            base = host if host.startswith("http") else "https://" + host
            # membership=true, если пусто — owned, если и тут пусто —
            # просто видимые проекты (self-hosted/админ-токены)
            data = err = None
            for q in ("membership=true&", "owned=true&", ""):
                data, err = _http_json(
                    f"{base}/api/v4/projects?{q}per_page=100"
                    "&order_by=last_activity_at",
                    {"PRIVATE-TOKEN": tok})
                if data:
                    break
            for r in data or []:
                key = _norm_repo_url(r.get("http_url_to_repo") or "")
                out.append({"host": host,
                            "name": r.get("path_with_namespace"),
                            "desc": r.get("description") or "",
                            "url": r.get("http_url_to_repo") or "",
                            "added": key in have})
        if err and not any(r["host"] == host for r in out):
            errors[host] = err
    return jsonify({"ok": True, "repos": out, "errors": errors,
                    "empty": not bool(creds)})


@app.get("/api/diff")
@login_required
def _api_diff():
    """Changed files of the project repo (git status --porcelain) — feeds
    the collapsible «Изменения» section under the web file tree."""
    proj = (request.args.get("project") or "").strip()
    root = _proj_root(proj)
    if proj_nogit(proj, root):
        return jsonify({"ok": True, "entries": [], "total": 0})
    rc, out = _git(root, "status", "--porcelain")
    if rc != 0:
        return jsonify({"ok": False, "error": out[:200]}), 500
    entries = []
    for line in out.splitlines():
        # _git() strips stdout — the leading " " of " M file" is gone, so
        # fixed offsets won't do: split on the first whitespace run
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        status, path = parts
        if " -> " in path:           # rename: "old -> new"
            path = path.split(" -> ", 1)[1]
        entries.append({"path": path.strip(), "status": status.strip()})
    # жёсткий потолок: репо с тысячами изменённых файлов (копия moodle)
    # иначе отдаёт мегабайты JSON каждые 5 секунд поллинга — браузер
    # умирает по памяти. Сверху хвоста — total, фронт пишет «N из total»
    total = len(entries)
    return jsonify({"ok": True, "entries": entries[:500],
                    "total": total})


@app.get("/api/diff/file")
@login_required
def _api_diff_file():
    """Unified diff of one changed file (git diff HEAD — staged+unstaged);
    untracked files get an all-added diff via `git diff --no-index`."""
    proj = (request.args.get("project") or "").strip()
    rel = (request.args.get("path") or "").strip().strip("/")
    try:
        base = _proj_root(proj).resolve()
        target = (base / rel).resolve()
    except OSError:
        return jsonify({"ok": False, "error": "bad path"}), 400
    if not rel or not target.is_relative_to(base):
        return jsonify({"ok": False, "error": "bad path"}), 400
    rc, out = _git(base, "diff", "--no-color", "HEAD", "--", rel)
    if rc == 0 and out.strip():
        return jsonify({"ok": True, "path": rel,
                        "diff": out[:300_000]})
    if target.is_file():
        # untracked — exit code 1 means "differs", that's expected here
        rc, out = _git(base, "diff", "--no-index", "--no-color",
                       "--", "/dev/null", str(target))
        if out.strip():
            return jsonify({"ok": True, "path": rel,
                            "diff": out[:300_000]})
        return jsonify({"ok": True, "path": rel, "diff": "",
                        "error": (out[:200] or "not a file")})
    return jsonify({"ok": True, "path": rel, "diff": ""})


_BUILD_CACHE: dict = {}    # proj -> (timestamp, result) — CI APIs rate-limit
_BUILD_TTL = 60


def _http_json(url: str, headers: dict | None = None, timeout: int = 20,
               method: str = "GET"):
    """GET/POST JSON via TG_OPENER (proxy-aware — GitHub/GitLab may need it)."""
    req = urllib.request.Request(url, headers={
        "Accept": "application/json", "User-Agent": "devin-worker",
        **(headers or {})}, method=method)
    try:
        with TG_OPENER.open(req, timeout=timeout) as r:
            body = r.read()
            # 201/204 на POST часто с пустым телом (GitHub rerun и т.п.)
            return (json.loads(body) if body.strip() else {}), None
    except urllib.error.HTTPError as e:
        # verbose for the UI popover — "404: repo not found / private"
        body = e.read().decode("utf-8", errors="replace")[:300]
        return None, f"HTTP {e.code} {e.reason}: {body.strip()}"
    except urllib.error.URLError as e:
        return None, f"сеть: {e.reason}"
    except Exception as e:
        return None, f"{type(e).__name__}: {str(e)[:120]}"


def _parse_remote(url: str):
    """git remote URL -> (host, 'group/repo', token|None). The token is
    the password part of https user:pass@ remotes (e.g. cloned with
    x-access-token:ghp_…@github.com — reuse it for the CI API)."""
    url = url.strip()
    m = re.match(r"^(?:https?|ssh)://(?:([^@/\s]+)@)?([^/:]+)(?::\d+)?/"
                 r"(.+?)(?:\.git)?/?$", url)
    if m:
        userinfo, host, path = m.groups()
        token = userinfo.split(":", 1)[1] \
            if userinfo and ":" in userinfo else None
        return host.lower(), path.strip("/"), token
    m = re.match(r"^[^@\s]+@([^:\s]+):(.+?)(?:\.git)?/?$", url)
    if not m:
        return None
    return m.group(1).lower(), m.group(2).strip("/"), None


def _gha_run(r: dict) -> dict:
    if r.get("status") != "completed":
        st = "running"
    else:
        st = {"success": "success", "failure": "failed",
              "timed_out": "failed", "startup_failure": "failed",
              "cancelled": "canceled"}.get(r.get("conclusion"), "unknown")
    return {"status": st, "name": r.get("name") or "",
            "ref": r.get("head_branch") or "",
            "num": r.get("run_number"), "id": r.get("id"),
            "url": r.get("html_url"), "when": r.get("created_at") or ""}


def _gha_status(repo: str, token: str | None = None) -> dict:
    tk = token or GITHUB_TOKEN
    headers = {"Authorization": f"Bearer {tk}"} if tk else {}
    data, err = _http_json(
        f"https://api.github.com/repos/{repo}/actions/runs?per_page=6",
        headers)
    if err:
        if err.startswith("HTTP 404"):
            err += " — репо не найден или приватный; " + \
                ("токен из remote не подошёл" if tk
                 else "задай GITHUB_TOKEN в .env")
        return {"ok": False, "error": f"GitHub: {err}"}
    raw = (data or {}).get("workflow_runs") or []
    if not raw:
        return {"ok": True, "provider": "github", "status": "none",
                "runs": []}
    runs = [_gha_run(r) for r in raw]
    top = runs[0]
    return {"ok": True, "provider": "github", "status": top["status"],
            "url": top["url"], "ref": top["ref"], "name": top["name"],
            "runs": runs}


def _gitlab_status(host: str, path: str, token: str | None = None) -> dict:
    tk = token or GITLAB_TOKEN
    headers = {"PRIVATE-TOKEN": tk} if tk else {}
    enc = urllib.parse.quote(path, safe="")
    data, err = _http_json(
        f"https://{host}/api/v4/projects/{enc}/pipelines?per_page=1",
        headers)
    if err:
        if err.startswith("HTTP 404"):
            err += " — проект не найден или приватный; " + \
                ("токен из remote не подошёл" if tk
                 else "задай GITLAB_TOKEN в .env")
        return {"ok": False, "error": f"GitLab: {err}"}
    if not data:
        return {"ok": True, "provider": "gitlab", "status": "none",
                "runs": []}

    def _gl_run(p):
        raw = p.get("status", "")
        st = {"success": "success", "failed": "failed",
              "canceled": "canceled", "skipped": "canceled"}.get(raw)
        if raw == "manual":
            st = "manual"       # пайплайн ждёт ручного запуска джобы
        elif st is None:
            st = "running" if raw in (
                "running", "pending", "preparing", "created",
                "waiting_for_resource", "scheduled") \
                else "unknown"
        return {"status": st, "name": f"pipeline #{p.get('id', '')}",
                "ref": p.get("ref") or "", "num": p.get("id"),
                "id": p.get("id"),
                "url": p.get("web_url"),
                "when": p.get("updated_at") or p.get("created_at") or ""}

    runs = [_gl_run(p) for p in data[:6]]
    top = runs[0]
    return {"ok": True, "provider": "gitlab", "status": top["status"],
            "url": top["url"], "ref": top["ref"], "name": top["name"],
            "runs": runs}


def _build_status(root: Path) -> dict:
    """Last CI run of the project's origin — GitHub Actions or GitLab."""
    if not (root / ".git").exists():
        return {"ok": True, "status": "none"}
    rc, url = _git(root, "remote", "get-url", "origin")
    parsed = _parse_remote(url) if rc == 0 else None
    if not parsed:
        return {"ok": True, "status": "none"}
    host, path, token = parsed
    token = token or _cred_get(host)
    if host == "github.com":
        return _gha_status(path, token)
    gl_host = urllib.parse.urlparse(uset("gitlab.base_url", _current_user(), "GITLAB_BASE_URL", "https://gitlab.com")).hostname or ""
    if "gitlab" in host or host == gl_host:
        return _gitlab_status(host, path, token)
    return {"ok": True, "status": "none", "remote": host}


@app.get("/api/build")
@login_required
def _api_build():
    """CI status icon for the «Изменения» panel. Cached 60 s — the GHA
    rate limit is 60 req/h without a token, and pipeline state is slow."""
    proj = (request.args.get("project") or "").strip()
    hit = _BUILD_CACHE.get(proj)
    if hit and time.time() - hit[0] < _BUILD_TTL:
        return jsonify(hit[1])
    root = _proj_root(proj)
    if proj_nogit(proj, root):
        return jsonify({"ok": True, "status": "none"})
    res = _build_status(root)
    if res.get("ok"):
        _BUILD_CACHE[proj] = (time.time(), res)
    return jsonify(res)


@app.get("/api/build/jobs")
@login_required
def _api_build_jobs():
    """Джобы одного прогона CI — GitHub run jobs / GitLab pipeline jobs.
    project + id (run/pipeline). Кэш 60 с."""
    proj = (request.args.get("project") or "").strip()
    rid = (request.args.get("id") or "").strip()
    if not rid.isdigit():
        return jsonify({"ok": False, "error": "нет id прогона"}), 400
    key = f"{proj}:{rid}"
    hit = _JOBS_CACHE.get(key)
    if hit and time.time() - hit[0] < _BUILD_TTL:
        return jsonify(hit[1])
    root = _proj_root(proj)
    res = {"ok": True, "jobs": []}
    if (root / ".git").exists():
        rc, url = _git(root, "remote", "get-url", "origin")
        parsed = _parse_remote(url) if rc == 0 else None
        if parsed:
            host, path, token = parsed
            token = token or _cred_get(host)
            if host == "github.com":
                tk = token or GITHUB_TOKEN
                headers = {"Authorization": f"Bearer {tk}"} if tk else {}
                d, err = _http_json(
                    f"https://api.github.com/repos/{path}"
                    f"/actions/runs/{rid}/jobs?per_page=30", headers)
                if err:
                    res = {"ok": False, "error": f"GitHub: {err}"}
                else:
                    res["jobs"] = [
                        {"name": j.get("name") or "",
                         "status": {"success": "success",
                                    "failure": "failed",
                                    "cancelled": "canceled"}
                                   .get(j.get("conclusion") or "",
                                        "running"),
                         "job_id": j.get("id"),
                         "url": j.get("html_url"),
                         "when": j.get("started_at") or "",
                         "sec": _sec_between(j.get("started_at"),
                                             j.get("completed_at"))}
                        for j in (d or {}).get("jobs") or []]
            else:
                gl_host = urllib.parse.urlparse(uset(
                    "gitlab.base_url", _current_user(),
                    "GITLAB_BASE_URL", "https://gitlab.com")).hostname or ""
                if "gitlab" in host or host == gl_host:
                    tk = token or GITLAB_TOKEN
                    headers = {"PRIVATE-TOKEN": tk} if tk else {}
                    enc = urllib.parse.quote(path, safe="")
                    d, err = _http_json(
                        f"https://{host}/api/v4/projects/{enc}"
                        f"/pipelines/{rid}/jobs?per_page=30", headers)
                    if err:
                        res = {"ok": False, "error": f"GitLab: {err}"}
                    else:
                        res["jobs"] = [
                            {"name": (j.get("stage") or "") + ": "
                                     + (j.get("name") or ""),
                             "status": {"success": "success",
                                        "failed": "failed",
                                        "canceled": "canceled",
                                        "skipped": "canceled",
                                        "manual": "manual"}
                                       .get(j.get("status") or "",
                                            "running"),
                             "job_id": j.get("id"),
                             "url": j.get("web_url"),
                             "when": j.get("started_at") or "",
                             "sec": j.get("duration")}
                            for j in d or []]
    if res.get("ok"):
        _JOBS_CACHE[key] = (time.time(), res)
    return jsonify(res)


@app.post("/api/build/job/play")
@login_required
def _api_build_job_play():
    """Запуск ручной джобы GitLab — POST /projects/:id/jobs/<job_id>/play.
    Тело: {project, job_id, pid?} — pid = id пайплайна, чтобы сбросить
    кэш джоб и UI увидел свежий статус. GitHub такого не умеет."""
    b = _req_json()
    proj = (b.get("project") or "").strip()
    jid = str(b.get("job_id") or "")
    if not jid.isdigit():
        return jsonify({"ok": False, "error": "нет job_id"}), 400
    root = _proj_root(proj)
    rc, url = _git(root, "remote", "get-url", "origin") \
        if (root / ".git").exists() else (1, "")
    parsed = _parse_remote(url) if rc == 0 else None
    if not parsed:
        return jsonify({"ok": False, "error": "нет remote"}), 400
    host, path, token = parsed
    gl_host = urllib.parse.urlparse(uset(
        "gitlab.base_url", _current_user(),
        "GITLAB_BASE_URL", "https://gitlab.com")).hostname or ""
    if "gitlab" not in host and host != gl_host:
        return jsonify({"ok": False,
                        "error": "play поддержан только для GitLab"}), 400
    token = token or _cred_get(host) or GITLAB_TOKEN
    if not token:
        return jsonify({"ok": False, "error": "нет токена GitLab"}), 403
    enc = urllib.parse.quote(path, safe="")
    data, err = _http_json(
        f"https://{host}/api/v4/projects/{enc}/jobs/{jid}/play",
        headers={"PRIVATE-TOKEN": token}, method="POST")
    if err:
        return jsonify({"ok": False, "error": f"GitLab: {err}"})
    _JOBS_CACHE.pop(f"{proj}:{b.get('pid') or ''}", None)
    return jsonify({"ok": True, "status": (data or {}).get("status")})


@app.post("/api/build/job/retry")
@login_required
def _api_build_job_retry():
    """Перезапуск завершённой джобы: GitLab POST jobs/<id>/retry,
    GitHub POST actions/jobs/<id>/rerun. Тело: {project, job_id, pid?}."""
    b = _req_json()
    proj = (b.get("project") or "").strip()
    jid = str(b.get("job_id") or "")
    if not jid.isdigit():
        return jsonify({"ok": False, "error": "нет job_id"}), 400
    root = _proj_root(proj)
    rc, url = _git(root, "remote", "get-url", "origin") \
        if (root / ".git").exists() else (1, "")
    parsed = _parse_remote(url) if rc == 0 else None
    if not parsed:
        return jsonify({"ok": False, "error": "нет remote"}), 400
    host, path, token = parsed
    if host == "github.com":
        token = token or _cred_get(host) or GITHUB_TOKEN
        if not token:
            return jsonify({"ok": False, "error": "нет токена GitHub"}), 403
        data, err = _http_json(
            f"https://api.github.com/repos/{path}/actions/jobs"
            f"/{jid}/rerun",
            headers={"Authorization": f"Bearer {token}"}, method="POST")
        provider = "GitHub"
    else:
        gl_host = urllib.parse.urlparse(uset(
            "gitlab.base_url", _current_user(),
            "GITLAB_BASE_URL", "https://gitlab.com")).hostname or ""
        if "gitlab" not in host and host != gl_host:
            return jsonify({"ok": False,
                            "error": "не GitLab/GitHub remote"}), 400
        token = token or _cred_get(host) or GITLAB_TOKEN
        if not token:
            return jsonify({"ok": False, "error": "нет токена GitLab"}), 403
        enc = urllib.parse.quote(path, safe="")
        data, err = _http_json(
            f"https://{host}/api/v4/projects/{enc}/jobs/{jid}/retry",
            headers={"PRIVATE-TOKEN": token}, method="POST")
        provider = "GitLab"
    if err:
        return jsonify({"ok": False, "error": f"{provider}: {err}"})
    _JOBS_CACHE.pop(f"{proj}:{b.get('pid') or ''}", None)
    return jsonify({"ok": True,
                    "status": (data or {}).get("status") or "queued"})


def _sec_between(a: str | None, b: str | None):
    """ISO8601 -> секунды длительности (GitHub jobs)."""
    try:
        from datetime import datetime, timezone
        f = lambda s: datetime.fromisoformat(
            (s or "").replace("Z", "+00:00"))
        if a and b:
            return int((f(b) - f(a)).total_seconds())
    except Exception:
        pass
    return None


_JOBS_CACHE: dict = {}


# --- mihomo: текущая нода, переключение, замер задержек -----------------

def _miho(method: str, path: str, body=None, timeout: int = 6):
    """Тонкий прокси в Clash REST API mihomo (external-controller,
    только localhost — secret не нужен). None — API недоступен."""
    req = urllib.request.Request(
        MIHOMO_API + path, method=method,
        data=(json.dumps(body).encode() if body is not None else None),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode()
            return json.loads(raw) if raw.strip() else {}
    except Exception:
        return None


@app.get("/api/mihomo")
@login_required
def _api_mihomo():
    grp = _miho("GET", "/proxies/" + urllib.parse.quote(MIHOMO_GROUP))
    if not grp or "all" not in grp:
        return jsonify({"ok": True, "on": False})
    return jsonify({"ok": True, "on": True, "group": MIHOMO_GROUP,
                    "now": grp.get("now") or "",
                    "nodes": grp.get("all") or []})


@app.post("/api/mihomo/select")
@login_required
def _api_mihomo_select():
    d = request.get_json(silent=True) or {}
    name = (d.get("name") or "").strip()
    if not name:
        return jsonify({"ok": False, "error": "нет имени"}), 400
    if _miho("PUT", "/proxies/" + urllib.parse.quote(MIHOMO_GROUP),
             {"name": name}) is None:
        return jsonify({"ok": False,
                        "error": "mihomo API недоступен"}), 502
    return jsonify({"ok": True, "now": name})


@app.get("/api/mihomo/delay")
@login_required
def _api_mihomo_delay():
    name = (request.args.get("name") or "").strip()
    if not name:
        return jsonify({"ok": False, "error": "нет имени"}), 400
    res = _miho("GET",
                "/proxies/" + urllib.parse.quote(name) +
                "/delay?timeout=3000&url=" +
                urllib.parse.quote(
                    "http://www.gstatic.com/generate_204", safe=""),
                timeout=7)
    # 0 — таймаут/нода не ответила (фронт рисует ✕)
    return jsonify({"ok": True,
                    "delay": int((res or {}).get("delay") or 0)})

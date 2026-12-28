# --- web UI / JSON API -------------------------------------------------------

def api_status() -> dict:
    # текущая ветка веб-проекта — тонкая строка под шапкой на мобильной
    branch = ""
    try:
        p = _web_current(_current_user())
        _pd = _proj_dir(p) if p else None
        if _pd and (_pd / ".git").exists():
            rc, b = _git(_pd, "branch", "--show-current")
            branch = b.strip() if rc == 0 else ""
    except Exception:
        pass
    return {
        "uptime": int(time.time() - _started_at),
        "branch": branch,
        "queue": db_query(
            "SELECT COUNT(*) AS n FROM tasks WHERE status='queued'")[0]["n"],
        "current_task": STATE["current_task"],
        "running_tasks": STATE.get("running_tasks") or [],
        "last_task": STATE["last_task"],
        "last_status": STATE["last_status"],
        "tasks_done": STATE["tasks_done"],
        "model": current_model("web"),
        "project": project_label(),
        "mode": pj_get(_web_current(_current_user()) or "", "reply_mode")
                or reply_mode("web"),
        "fast": pj_get(_web_current(_current_user()) or "", "fast") or "0",
        "stt_status": STATE.get("stt") or "",
        "version": APP_VERSION,
        "env": WORKER_ENV,
        "user": _current_user() if _admin_hash() else "",
        "is_admin": _is_admin(),
    }


def _web_current(user: str) -> str | None:
    """Проект, реально показанный выбранным в вебе: сохранённый, если он в
    активном пространстве, иначе первый из списка (как в api_projects)."""
    wid = _active_ws(user)
    allp = us_get(user, "all_projects") == "1"
    visible = _user_projects(user)
    mine = list(visible) if allp else         [p for p in visible if _project_ws(user, p) == wid]
    cur = current_project("web")[0]
    return cur if cur in mine else (mine[0] if mine else None)


def api_projects() -> dict:
    u = _current_user()
    visible = _user_projects(u)
    wid = _active_ws(u)
    # по умолчанию — проекты активного пространства; опция юзера
    # all_projects=1 показывает все его проекты со всех пространств
    allp = us_get(u, "all_projects") == "1"
    mine = list(visible) if allp else         [p for p in visible if _project_ws(u, p) == wid]
    if allp:
        # группировка по пространствам (порядок ws), внутри — по имени
        order = {w["id"]: i for i, w in enumerate(_user_ws(u))}
        mine.sort(key=lambda p: (order.get(_project_ws(u, p), 999),
                                 p.lower()))
    cur = _web_current(u)
    # при смене ws поднимаем последний открытый в нём проект юзера
    last = us_get(u, f"ws_proj:{wid}")
    cur = cur if cur in mine else         (last if last in mine else (mine[0] if mine else None))
    nogit = {}
    if PROJECTS_ROOT:
        for p in visible:
            try:
                nogit[p] = proj_nogit(p)
            except OSError:
                pass
    return {"projects": mine,
            "wsmap": {p: _project_ws(u, p) for p in visible},
            "titles": {p: pj_get(p, "title") for p in visible},
            "nogit": nogit,
            "current": cur,
            "multi": multi_mode()}


def api_models(fresh: bool = False, agent: str = "") -> dict:
    global _models_cache
    # каталог движка: ?agent=claude → его список и кэш; без параметра —
    # движок по умолчанию юзера (в шапке или первый настроенный)
    key = agent if agent in AGENTS else agent_default(_current_user())
    ag = AGENTS[key]
    if key == "devin":
        # fresh — страница «Модели»: синхронный вызов `devin models
        # list` с полной выдачей; кэш при этом тоже обновляется
        models = devin_models() if fresh else get_models()
        if fresh and models:
            _models_cache = models
        current = current_model("web")
    else:
        # у остальных движков свой источник; в кэше может лежать
        # прошлый снапшот — fresh перезапрашивает у API
        models = ag["models"]() if fresh else _model_cache(key)
        if not models:
            models = ag["models"]()
        current = ag.get("default_model") or ""
    at_key = f"models_cache_at:{key}"
    at = int(kv_get(at_key) or kv_get("models_cache_at") or 0) \
        if key == "devin" else int(kv_get(at_key) or 0)
    return {"models": models, "current": current, "agent": key,
            "agent_label": ag["label"],
            "fresh": bool(fresh), "at": at}


_digest_cache = {}   # stem -> (size, mtime, текст дайджеста)


def _step_epoch(ts: str) -> "float | None":
    """ISO-timestamp шага export (`...+00:00`, до наносекунд) → epoch.
    None — не распарсилось."""
    if not ts:
        return None
    try:
        from datetime import datetime
        return datetime.fromisoformat(ts).timestamp()
    except (ValueError, TypeError):
        return None


def _task_digest(stem: str, started: float, limit: int = 30) -> str:
    """Живой «ход работы» devin-задачи из export-json
    (.progress/<stem>.json): строки шагов как в телеграм-дайджесте
    ($ cmd / читает / правит / 💬 …), отфильтрованные по старту ЭТОЙ
    задачи — export continue-сессии несёт и шаги прошлых задач.
    Кэш по (size, mtime) файла: лента поллится каждые 3с, а json на
    длинной сессии — сотни килобайт."""
    path = TASKS_DIR / ".progress" / f"{stem}.json"
    try:
        stt = path.stat()
    except OSError:
        return ""
    key = (stt.st_size, stt.st_mtime, started)
    hit = _digest_cache.get(stem)
    if hit and hit[:3] == key:
        return hit[3]
    steps = []
    for d in _load_transcript_docs(path):
        if isinstance(d, dict):
            sl = d.get("steps")
            if isinstance(sl, list):
                steps += sl
            elif "step_id" in d:
                steps.append(d)
    if len(steps) > 200:
        steps = steps[-200:]
    lines = []
    for s in steps:
        if s.get("source") != "agent":
            continue
        ep = _step_epoch(s.get("timestamp") or "")
        # шаги прошлых задач continue-сессии — отсекаем по времени;
        # шаг без timestamp — оставляем (редкость, хвост всё равно
        # ограничен limit)
        if started and ep is not None and ep < started - 2:
            continue
        for tc in s.get("tool_calls") or []:
            ln = _tool_line(tc)
            if ln:
                lines.append(ln)
        msg = (s.get("message") or "").strip()
        if msg:
            lines.append("💬 " + msg[:150].replace("\n", " "))
    digest = "\n".join(lines[-limit:])
    _digest_cache[stem] = (stt.st_size, stt.st_mtime, started, digest)
    # дешёвая уборка: не копим стемы завершённых задач бесконечно
    if len(_digest_cache) > 300:
        for k in list(_digest_cache)[:100]:
            _digest_cache.pop(k, None)
    return digest


def _nano_epoch(s: str) -> float:
    """RFC3339-тimestamp sqlite-стора devin с наносекундами
    (`2026-12-27T09:24:29.718912002+00:00`) → epoch. fromisoformat
    не переваривает 9 знаков дробной части — режем до 6."""
    try:
        from datetime import datetime
        s = (s or "").strip()
        if not s:
            return 0.0
        if "." in s:
            head, tail = s.split(".", 1)
            m = re.match(r"(\d+)(.*)$", tail)
            if m:
                s = f"{head}.{m.group(1)[:6]}{m.group(2)}"
        return datetime.fromisoformat(s).timestamp()
    except Exception:
        return 0.0


def _tool_line_sq(kind: str, raw: dict, title: str) -> str:
    """Строка шага дайджеста из tool_call_json sqlite-стора devin:
    kind+rawInput — acp-формат вызова, title — человекочитаемое
    описание от самого CLI (фолбэк для видов без маппинга)."""
    base = lambda p: Path(p or "").name or p
    one = lambda t: " ".join(str(t or "").split())
    if kind == "execute":
        return f"$ {one(raw.get('command'))[:80]}"
    if kind == "read":
        return f"читает {base(raw.get('file_path'))}"
    if kind in ("edit", "write", "create"):
        return f"правит {base(raw.get('file_path'))}"
    if kind == "delete":
        return f"удаляет {base(raw.get('file_path'))}"
    if kind == "search":
        q = raw.get("pattern") or raw.get("query") or ""
        return f"ищет: {one(q)[:60]}"
    return one(title or kind or "")[:90]


def _sess_db_file(tproj, ext=None):
    """sessions.db стора проекта (<SESS_DIR>/<key>/cli/sessions.db);
    None — стор ещё не создан (ни одной задачи не было)."""
    try:
        db = SESS_DIR / _sess_key(tproj, ext) / "cli" / "sessions.db"
        return db if db.is_file() else None
    except Exception:
        return None


_live_digest_cache = {}   # stem -> (at, digest, hb) — полл ленты
                          # частый, а sqlite-чтение с mysql-пинами не
                          # бесплатное; 2.5с свежести за глаза


def _live_digest_uncached(r: dict, limit: int = 30):
    """(digest, heartbeat) живой devin-сессии running-задачи из
    sqlite-стора проекта. CLI пишет sessions.db после КАЖДОГО шага
    (в отличие от export-json, который появляется лишь в конце) —
    лента «хода работы» наконец живая. sid задачи — пин темы/колонки
    в логике run_task; свежая сессия без пина — самая активная в
    окне жизни задачи (--continue берёт ровно её же). heartbeat —
    last_activity_at сессии: фронт рисует «пульс» живости агента."""
    digest, hb = "", 0
    started = float(r.get("started") or 0)
    stem = r.get("stem") or ""
    ext = None
    if r.get("source") == "ext":
        try:
            ext = json.loads(kv_get(f"ext:{stem}") or "{}") or None
        except ValueError:
            ext = None
    dbf = _sess_db_file(r.get("project"), ext)
    if not dbf or not stem:
        return digest, hb
    # пин сессии — зеркало run_task: тема → topics.session_id
    # (own_session/прицепка), «главная» — kv tsess в режиме
    # «продолжать»; оверрайд модели и пин чужого движка отменяют его
    pin = ""
    try:
        o = json.loads(kv_get(f"opts:{stem}") or "{}")
    except ValueError:
        o = {}
    if not o.get("model"):
        tid = r.get("topic_id")
        tproj = r.get("project")
        task_user = r.get("user") or _project_owner(tproj) \
            or WEB_ADMIN_USER
        if tid:
            tr = db_query("SELECT session_id, own_session,"
                          " session_topic_id FROM topics WHERE id=%s",
                          (tid,))
            own = not tr or bool(tr[0]["own_session"])
            ptid = tid if own else ((tr[0]["session_topic_id"] or None)
                                    if tr else None)
            if ptid:
                row = tr if (tr and ptid == tid) else db_query(
                    "SELECT session_id FROM topics WHERE id=%s",
                    (ptid,))
                pin = (row[0]["session_id"] if row else "") or ""
        elif continue_mode():
            pin = kv_get(_tsess_key(tproj, task_user))
        pa, pin = _pin_split(pin)
        if pin and pa and pa != "devin":
            pin = ""
    try:
        con = sqlite3.connect(f"file:{dbf}?mode=ro", uri=True)
    except Exception:
        return digest, hb
    try:
        # кандидаты — сессии с активностью в окне жизни задачи
        rows = con.execute(
            "SELECT id, last_activity_at FROM sessions"
            " WHERE last_activity_at>=? ORDER BY last_activity_at DESC",
            (int(started) - 15,)).fetchall()
        cands = {i: a for i, a in rows}
        if pin:
            sid = pin
        elif rows:
            sid = rows[0][0]
        else:
            sid = ""
        if not sid:
            return digest, hb
        if sid in cands:
            hb = cands[sid]
        else:
            q = con.execute("SELECT last_activity_at FROM sessions"
                            " WHERE id=?", (sid,)).fetchone()
            hb = q[0] if q else 0
        since = max(0.0, started - 2)
        events = []
        # тулколлы: своего времени в tool_call_state нет — оно в
        # live_row_times по ключу `tool:<tool_call_id>`. started_at —
        # RFC3339 в одной зоне (+00:00), лексикографическое сравнение
        # корректно — грубый SQL-фильтр (python точный поверх) не даёт
        # сканировать тысячи строк многодневной continue-сессии
        since_iso = time.strftime("%Y-%m-%dT%H:%M:%S",
                                  time.gmtime(since)) if since else ""
        for ts_s, tcj in con.execute(
                "SELECT l.started_at, t.tool_call_json"
                " FROM live_row_times l JOIN tool_call_state t"
                "  ON t.session_id=l.session_id"
                " AND t.tool_call_id=substr(l.row_key,6)"
                " WHERE l.session_id=?"
                " AND l.row_key LIKE 'tool:%'"
                " AND l.started_at>=?", (sid, since_iso)):
            ep = _nano_epoch(ts_s or "")
            if since and ep and ep < since:
                continue
            try:
                d = json.loads(tcj or "{}")
            except ValueError:
                continue
            raw = d.get("rawInput")
            ln = _tool_line_sq(str(d.get("kind") or ""),
                               raw if isinstance(raw, dict) else {},
                               str(d.get("title") or ""))
            if ln:
                events.append((ep, ln))
        # реплики агента — created_at unix-секунды прямо в таблице.
        # одно message_id живёт в нескольких узлах леса (стриминговые
        # версии) — дедуплицируем, беря самую свежую редакцию. Индекса
        # по created_at нет, а полный скан многодневной сессии — 100+
        # мс: row_id autoincrement монотонен со временем, поэтому
        # читаем лишь хвост окном reverse-scan по PK — дайджест всё
        # равно ограничен последними limit строками
        msgs = {}
        for cat, cm in con.execute(
                "SELECT created_at, chat_message FROM message_nodes"
                " WHERE session_id=? ORDER BY row_id DESC LIMIT 600",
                (sid,)):
            try:
                m = json.loads(cm or "{}")
            except ValueError:
                continue
            if m.get("role") != "assistant":
                continue
            c = m.get("content")
            if isinstance(c, list):
                c = " ".join(str(pp.get("text") or "") for pp in c
                             if isinstance(pp, dict))
            txt = (c if isinstance(c, str) else "").strip()
            if txt and cat >= since:
                key = m.get("message_id") or txt[:60]
                if key not in msgs or cat >= msgs[key][0]:
                    msgs[key] = (float(cat), txt)
        for cat, txt in msgs.values():
            events.append((cat, "💬 " + txt[:150].replace("\n", " ")))
        events.sort(key=lambda e: e[0])
        digest = "\n".join(ln for _, ln in events[-limit:])
    except Exception:
        pass
    finally:
        con.close()
    return digest, hb


def _live_digest(r: dict, limit: int = 30):
    """TTL-обёртка над _live_digest_uncached: лента поллится каждые
    ~3с всеми открытыми вкладками, а чтение sqlite + пины в mysql —
    не бесплатные. Любой сбой проглатывается в пустой digest — лента
    задач критична, дайджест побочен."""
    stem = r.get("stem") or ""
    try:
        hit = _live_digest_cache.get(stem)
        if hit and time.time() - hit[0] < 2.5:
            return hit[1], hit[2]
        digest, hb = _live_digest_uncached(r, limit)
    except Exception as e:
        log(f"live digest {stem}: {e}")
        return "", 0
    _live_digest_cache[stem] = (time.time(), digest, hb)
    if len(_live_digest_cache) > 200:
        for k in list(_live_digest_cache)[:80]:
            _live_digest_cache.pop(k, None)
    return digest, hb



def _tail(path: Path, limit: int = 12000) -> str:
    try:
        data = path.read_bytes()
    except OSError:
        return ""
    return ANSI.sub("", data[-limit:].decode(errors="replace")).strip()


def _chat_tail(path: Path, marker: bytes | None,
               limit: int = 40000) -> str:
    """Живой вывод для чат-пузыря (колонки «💬 Диалог»): всё, что
    агент напечатал после строки start_marker — баннер auth/git-pull
    и [devin-task]-обвязка срезаны, ANSI снят. Пока маркер ещё не
    напечатан, отдаём пусто: иначе в пузырь на пару секунд
    просачивалась запуск-обвязка (WARNING-префикс у [devin-task]
    выживает в _clean_task_output) — пузырь мигал и дёргал высоту
    треда. У движков без маркера чистится просто хвост файла."""
    try:
        data = path.read_bytes()
    except OSError:
        return ""
    if marker:
        pos = data.find(marker)
        if pos == -1:
            return ""
        eol = data.find(b"\n", pos)
        data = data[eol + 1:] if eol != -1 else b""
    if len(data) > limit:
        # хвост обрезан — выравниваем по первой строке, чтобы не
        # показывать оборванное начало
        eol = data.find(b"\n", len(data) - limit)
        data = data[eol + 1:] if eol != -1 else data[-limit:]
    return _clean_task_output(data.decode(errors="replace"))


def api_tasks(project: str | None = None, limit: int = 5,
              before: str | None = None, topic: str | None = None) -> dict:
    """Task feed, oldest -> newest, from the tasks table. The UI loads the
    newest `limit` tasks first and pages upward on scroll — `before` is a
    stem cursor: return up to `limit` items immediately older than that
    task (immune to new arrivals)."""
    with _run_lock:
        running = set(RUNNING_STEMS)
        busy_lanes = set(RUNNING_LANES)
    conds, params = [], []
    if project:
        conds.append("project=%s")
        params.append(project)
        # тема: «all» — вся доска (канбан-колонки на фронте); «main»
        # (или не задана) — задачи без темы; число — своя тема
        if topic == "all":
            pass
        elif not topic or topic == "main":
            conds.append("topic_id IS NULL")
        elif str(topic).isdigit():
            conds.append("topic_id=%s")
            params.append(int(topic))
    # разграничение по владельцу: не-админ видит только свои задачи
    # (при «общих карточках» проекта — все, фильтр не нужен)
    vc, vp = _vis_cond(project=project)
    if vc:
        conds.append(vc)
        params += vp
    sql = "SELECT * FROM tasks" + \
          (" WHERE " + " AND ".join(conds) if conds else "")
    # порядок внутри колонки — tasks.sort (dnd-перестановка);
    # изначально он = created, так что старые задачи не прыгают
    rows = db_query(sql + " ORDER BY sort, created", params)
    tvis, tvp = _vis_cond(project=project)
    trows = (db_query("SELECT id, name, model, reply_mode, auto_commit"
                      " FROM topics WHERE project=%s"
                      + (f" AND {tvis}" if tvis else ""),
                      [project] + tvp)
             if project else [])
    tmap = {r["id"]: r["name"] for r in trows}
    # эффективные дефолты каждой колонки (тема → проект → глобальные):
    # карточка рисует чипы настроек только когда значение задачи
    # отличается от дефолта её колонки (поле ov)
    coldefs = {}
    if project:
        coldefs[None] = _eff_topic_defaults(project, None)
        for tr in trows:
            td = {k: (tr.get(k) or "")
                  for k in ("model", "reply_mode", "auto_commit")}
            coldefs[tr["id"]] = {
                "model": td["model"] or pj_get(project, "model")
                         or current_model("web"),
                "reply_mode": td["reply_mode"]
                              or pj_get(project, "reply_mode")
                              or reply_mode("web"),
                "auto_commit": td["auto_commit"]
                               or pj_get(project, "auto_commit") or "0",
            }
    # карточки-якоря cron-расписаний проекта: stem -> включено ли —
    # колокольчик на карточке (sched/sched_on в ответе)
    anch = {}
    if project:
        for r in db_query("SELECT stem, enabled FROM task_schedules"
                          " WHERE project=%s AND stem IS NOT NULL",
                          (project,)):
            anch[r["stem"]] = bool(r["enabled"])
    items = []
    for r in rows:
        stem = r["stem"]
        st = "running" if stem in running else r["status"]
        out = ""
        cout = ""
        alabel = ""
        starting = False
        digest = ""
        hb = 0
        if st == "running":
            outp = TASKS_DIR / ".progress" / f"{stem}.out"
            out = _tail(outp)
            marker = agent_def(r)["start_marker"]
            alabel = agent_def(r)["label"]
            # «ход работы» для веба — только у devin (его stdout молчит
            # на тулколлах); у claude/deepseek .out и так разговорчивый
            if agent_of(r) == "devin":
                digest, hb = _live_digest(r)
                if not digest:
                    # фолбэк: старый export-json (стор ещё не создан
                    # или сессия не нашлась — первые секунды запуска)
                    digest = _task_digest(stem, r.get("started") or 0)
                # stdout devin в -p почти молчит: тулколлы не печатает,
                # редкие реплики ещё и блочно-буферизуются — вывод после
                # баннера в .out может часами не появляться, и маркерная
                # логика держит «запускается» весь прогон (у задачи в
                # 1:15 он и висел). «Выполняется» — по факту жизни
                # сессии в sqlite: активность в окне ЭТОГО прогона
                # (у резюмированной сессии hb старше started — ждём
                # новую) или первые строки дайджеста
                if starting and ((hb and
                                  hb >= (r.get("started") or 0) - 2)
                                 or digest):
                    starting = False
            # живой текст для чат-пузыря «💬 Диалог»: поток после
            # строки start_marker без баннера и обвязки
            cout = _chat_tail(outp, marker)
            try:
                with open(outp, "rb") as fh:
                    head = fh.read(65536)
                pos = head.find(marker) if marker else -1
                starting = bool(marker)
                if pos != -1:
                    eol = head.find(b"\n", pos)
                    # «выполняется» — только когда ПОСЛЕ строки
                    # «You're all set…» пошёл хоть какой-то вывод
                    # (сам баннер devin печатает ещё при запуске)
                    rest = head[eol + 1:] if eol != -1 else b""
                    if not rest.strip() \
                            and os.path.getsize(outp) > len(head):
                        # баннер у края прочитанного куска — глянем
                        # самый хвост лога
                        with open(outp, "rb") as fh:
                            fh.seek(-4096, os.SEEK_END)
                            rest = fh.read()
                    starting = not rest.strip()
            except OSError:
                starting = True
        elif st == "done":
            # старые записи ещё с тех-обвязкой — чистим при отдаче
            out = _clean_task_output(r["output"] or "")
            # история задач ещё содержит старый diff-блок в output —
            # обрезаем при отдаче, раздел «Изменения» покрывает это
            cut = out.find("### Что изменилось в репо")
            if cut != -1:
                out = out[:cut].rstrip()
        elif st == "note":
            # «✨ оформить» кладёт md-вариант в output заметки —
            # фронт показывает превью-диалог
            out = r["output"] or ""
        # причина ожидания в очереди: пишущие (code) задачи одной
        # КОЛОНКИ сериализуются (это один продолжающийся диалог),
        # разные колонки/сессии проекта идут параллельно (v2.7.14 —
        # задача не всегда про код в общем workdir); read-only
        # (ask/plan) не резервируют вовсе. Свободная колонка +
        # очередь — значит нет свободных воркеров.
        qreason = ""
        if st == "queued":
            rproj = r["project"] or ""
            lane = (rproj, int(r.get("topic_id") or 0))
            if lane in busy_lanes and not _task_ro(r):
                qreason = ("ждёт пишущую задачу главной ленты"
                           if not r.get("topic_id") else
                           "ждёт пишущую задачу этой колонки")
            elif len(running) >= WORKER_THREADS:
                qreason = "все воркеры заняты"
        try:
            o = json.loads(kv_get(f"opts:{stem}") or "{}")
        except ValueError:
            o = {}
        # статистика завершённой задачи (кнопка «инфо» на карточке):
        # сохранённый json + длительность из started/finished — она есть
        # и у старых задач без снапшота
        try:
            st_json = json.loads(r["stats"]) if r.get("stats") else None
        except (TypeError, ValueError):
            st_json = None
        if not isinstance(st_json, dict):
            st_json = None
        dur = int((r.get("finished") or 0) - (r.get("started") or 0)) \
            if r.get("finished") and r.get("started") else 0
        if dur > 0:
            st_json = {**(st_json or {}), "duration": dur}
        # дефолт колонки этой задачи; без темы/проекта — «главная»/пусто
        cd = (coldefs.get(r["topic_id"]) or coldefs.get(None) or {}) \
            if r["project"] == project else {}
        emode = o.get("mode") or r["reply_mode"] or "code"
        emodel = r["model"] or ""
        eac = (o.get("ac") if o.get("ac") is not None
               else (cd.get("auto_commit") or "0"))
        # вложения задачи (opts.attach — id из /api/attach):
        # имена для показа в чат-пузырях «💬 Диалог»
        att = o.get("attach")
        atts = att if isinstance(att, list) else ([att] if att else [])
        items.append({
            "name": _task_name(stem),
            "stem": stem,
            "project": r["project"] or "",
            "model": emodel,
            "mode": emode,
            "ac": eac,
            # чипы настроек на карточке — только отличия от дефолта
            # колонки (опцию меняли разово для этой задачи)
            "ov": {
                "mode": emode != (cd.get("reply_mode") or "code"),
                "model": bool(emodel) and emodel != cd.get("model"),
                "ac": eac != (cd.get("auto_commit") or "0"),
            },
            "source": r["source"],
            "status": st,
            # фаза запуска у running: devin ещё не начал работать —
            # фронт красит бейдж светлее («запускается»)
            "starting": starting,
            # чат-пузырь «💬 Диалог»: чистый живой текст (без
            # баннера/обвязки) и лейбл движка для «… печатает»
            "cout": cout,
            # «🛠 ход работы» running-задачи — дайджест шагов из
            # export-json (devin); у остальных движков/статусов пусто
            "digest": digest,
            # «пульс» агента: unix-время последней активности его
            # сессии в sqlite-сторе — фронт рисует живость на карточке
            "hb": hb,
            "agent": alabel,
            "task_status": r["task_status"] or "",
            "commit_offered": bool(r["commit_offered"]),
            "tag": kv_get(f"tag:{stem}"),
            # «✨ оформить» ещё идёт — фронт держит спиннер даже
            # после перезагрузки страницы
            "fmt": bool(kv_get(f"fmt:{stem}")),
            # колокольчик cron: карточка-якорь с ВКЛ расписанием
            # горит (sched_on); прогоны серии и якорь с выкл — обычный
            "sched": bool(r.get("sched_id") or stem in anch),
            "sched_on": bool(anch.get(stem)),
            # причина «в очереди» — чип на карточке поясняет ожидание
            "qreason": qreason,
            "stats": st_json,
            # «непрочитанный» ответ — фронт тинтует карточку/пузырь;
            # обязан быть в h, иначе снятие флага не доедет поллингом
            "unread": bool(r.get("unread")),
            "tid": r["topic_id"],
            "topic": (tmap.get(r["topic_id"])
                      or (f"тема #{r['topic_id']}" if r["topic_id"]
                          else "")),
            "created": int(r["created"]),
            # время выполнения: started — когда задачу взял Devin
            # (очередь не считается), finished — конец; у старых
            # записей может не быть — тогда время не рисуем
            "started": int(r["started"] or 0),
            "finished": int(r["finished"] or 0),
            # имена прикреплённых файлов — чат-пузырь рисует
            # фото картинкой, файл чипом (GET /api/task/<stem>/attach/<i>)
            "atts": [_attach_disp_name(a) for a in atts],
            # место карточки в колонке канбана (dnd-перестановка)
            "sort": float(r.get("sort") or 0),
            "prompt": (r["prompt"] or "")[:2000],
            "output": out,
            # per-item content hash — the feed re-renders a card only when
            # this changes (no flicker on identical polls)
            "h": hashlib.md5(
                f"{st}|{r['task_status']}|{r['commit_offered']}|{out}"
                # md5 всего prompt: правка «в середине» с той же
                # длиной и хвостом иначе не меняла хэш — карточка
                # не перерисовывалась до перезагрузки страницы
                f"|{hashlib.md5((r['prompt'] or '').encode()).hexdigest()[:16]}"
                f"|{bool(kv_get(f'fmt:{stem}'))}|{r.get('sort') or 0}"
                f"|{bool(r.get('sched_id') or stem in anch)}"
                f"|{bool(anch.get(stem))}"
                f"|{bool(r.get('unread'))}"
                f"|{starting}|{qreason}"
                # у молчаливых devin-задач .out не меняется шагами —
                # без digest в хэше карточка не узнает о прогрессе;
                # hb — чтобы пульс тикал и в длинном одном тулколле,
                # когда digest неподвижен (в простое hb сам замирает
                # и лишних перерисовок нет)
                f"|{hashlib.md5(digest.encode()).hexdigest()[:16]}|{hb}"
                .encode()).hexdigest()[:12],
        })
    if before:
        idx = next((i for i, t in enumerate(items)
                    if t["stem"] == before), len(items))
        page, has_more = items[max(0, idx - limit):idx], idx > limit
    else:
        page, has_more = items[-limit:], len(items) > limit
    return {"tasks": page, "has_more": has_more}


# --- Flask app (replaces the hand-rolled BaseHTTPRequestHandler) -------------
# Same sync/threaded model as before — waitress runs handler threads; the
# blocking urllib/subprocess/PyMySQL code inside is unchanged.

app = Flask(__name__, template_folder=str(TEMPLATES_DIR))


@app.errorhandler(Exception)
def _api_errors(e):
    """API всегда отвечает JSON — фронт парсит ответ как JSON, а дефолтная
    HTML-страница Flask на 500/404 ломала её («Unexpected token '<'»)."""
    from werkzeug.exceptions import HTTPException
    code = e.code if isinstance(e, HTTPException) else 500
    if request.path.startswith("/api/"):
        msg = getattr(e, "description", None) or f"{type(e).__name__}: {e}"
        if code >= 500:
            log(f"API {request.path} {code}: {e!r}")
        return jsonify({"ok": False, "error": str(msg)[:400]}), code
    return e
app.config.update(SESSION_COOKIE_HTTPONLY=True,
                  SESSION_COOKIE_SAMESITE="Lax")

# Reverse-proxy режим (воркер в LAN за nginx/traefik без белого IP):
# Flask доверяет X-Forwarded-Proto/Host/For — правильные scheme/host в
# url building и client-ip в логах. WEB_BEHIND_PROXY=1 — явно вкл,
# 0 — явно выкл, пусто — авто (вкл при заданном env PUBLIC_URL).
# ВНИМАНИЕ: включённый режим при прямом доступе мимо прокси позволяет
# клиенту подделать client-ip/host заголовками — прямой порт в этом
# случае должен быть закрыт или использоваться только в доверенной LAN.
_wbp = os.environ.get("WEB_BEHIND_PROXY", "").strip().lower()
if _wbp in ("1", "true", "yes") or         (not _wbp and bool(os.environ.get("PUBLIC_URL"))):
    from werkzeug.middleware.proxy_fix import ProxyFix
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
# Secure-куки — только по явному opt-in (WEB_BEHIND_PROXY=1) и когда
# публичный адрес https: в авто-режиме вход напрямую по http://<lan-ip>
# продолжает работать параллельно с входом через прокси.
if _wbp in ("1", "true", "yes") and \
        os.environ.get("PUBLIC_URL", "").startswith("https://"):
    app.config["SESSION_COOKIE_SECURE"] = True

_admin_pw_hash: str | None = None  # cached; seeded into kv from env once


def _admin_hash() -> str:
    """Hash of the single admin account from kv.admin_password_hash —
    seeded there from WEB_ADMIN_PASSWORD on first use; /api/password
    rewrites the kv copy afterwards (env is only a bootstrap)."""
    global _admin_pw_hash
    if _admin_pw_hash is None:
        _admin_pw_hash = kv_get("admin_password_hash")
        if not _admin_pw_hash and WEB_ADMIN_PASSWORD:
            _admin_pw_hash = generate_password_hash(WEB_ADMIN_PASSWORD)
            kv_set("admin_password_hash", _admin_pw_hash)
            log(f"web admin password seeded from WEB_ADMIN_PASSWORD "
                f"(user {WEB_ADMIN_USER})")
    return _admin_pw_hash


def _user_hash(user: str) -> str:
    """Password hash for a web account: admin из kv, остальные — users."""
    if user == WEB_ADMIN_USER:
        return _admin_hash()
    r = db_query("SELECT pw_hash FROM users WHERE username=%s", (user,))
    return r[0]["pw_hash"] if r else ""


def _current_user() -> str:
    """uid из сессии; вне request-ctx (телеграм, фон) — админ."""
    try:
        return session.get("uid") or WEB_ADMIN_USER
    except RuntimeError:
        return WEB_ADMIN_USER


def _is_admin(user: str | None = None) -> bool:
    u = user or _current_user()
    if u == WEB_ADMIN_USER:
        return True
    r = db_query("SELECT is_admin FROM users WHERE username=%s", (u,))
    return bool(r and r[0]["is_admin"])


def _project_owner(name: str) -> str:
    """Владелец проекта; не размеченные считаются админскими —
    но БЕЗ записи: ленивый INSERT крал у юзера свежую папку
    в окне между clone и регистрацией в /api/project/add
    (чей-то поллинг успевал пометить её owner=admin, и INSERT
    IGNORE регистрации уже молчал)."""
    r = db_query("SELECT owner FROM project_owner WHERE name=%s", (name,))
    return r[0]["owner"] if r else WEB_ADMIN_USER


def _granted_projects(user: str) -> set:
    """Проекты, к которым юзеру выдан доступ (project_acl) — видит и
    работает в них, но владельцем не становится."""
    r = db_query("SELECT name FROM project_acl WHERE user=%s", (user,))
    return {x["name"] for x in r}


def _user_projects(user: str) -> list:
    """Проекты, видимые пользователю: админ — все, юзер — свои + выданные."""
    allp = list_projects()
    if _is_admin(user):
        return allp
    granted = _granted_projects(user)
    return [p for p in allp
            if _project_owner(p) == user or p in granted]


def _owns_project(name: str) -> bool:
    # «workspace» и прочие несуществующие папки — не проекты, доступны всем
    _pd = _proj_dir(name)
    if not _pd or not _pd.is_dir():
        return True
    u = _current_user()
    return _is_admin(u) or _project_owner(name) == u or \
        name in _granted_projects(u)


def _vis_shared(project: str | None, user: str | None = None) -> bool:
    """«Общие карточки»: юзеру выдан доступ к проекту с флагом shared —
    он видит и трогает все задачи/темы проекта, как владелец/админ
    (но прав владельца проекта это НЕ даёт — только видимость внутри).
    Админу флаг не нужен — он и так всё видит."""
    u = user or _current_user()
    if not u or not project or _is_admin(u):
        return False
    r = db_query("SELECT shared FROM project_acl"
                 " WHERE name=%s AND user=%s", (project, u))
    return bool(r and r[0].get("shared"))


def _vis_cond(col: str = "user", user: str | None = None,
              project: str | None = None) -> tuple:
    """Условие видимости строки по владельцу (tasks/topics) для SQL:
    админ — без фильтра, не-админ — только свои строки (col=<юзер>);
    строки с пустым user считаются админскими/системными и не-админу
    не показываются. При shared-доступе к проекту фильтр не нужен —
    карточки общие. Возвращает (условие без AND, [параметры])."""
    u = user or _current_user()
    if _is_admin(u) or _vis_shared(project, u):
        return "", []
    return f"{col}=%s", [u]


def _vis_owns(row_user, user: str | None = None,
              project: str | None = None) -> bool:
    """Владеет ли юзер строкой (задача/тема): админ — любой; при
    shared-доступе к проекту строки общие — тоже любой."""
    u = user or _current_user()
    return _is_admin(u) or (row_user or "") == u \
        or _vis_shared(project, u)


def _tsess_key(tproj: str | None, user: str = "") -> str:
    """kv-ключ пина сессии «главной» колонки проекта. У не-админа —
    свой персональный: в проекте с несколькими юзерами чужой диалог
    не должен резюмиться (иначе контекст чужой сессии утекает в ответы
    агента). У админа/пустого юзера — общий legacy-ключ; у юзера с
    «общими карточками» — тоже общий: лента одна, диалог один."""
    if user and not _is_admin(user) and not _vis_shared(tproj, user):
        return f"tsess:{user}:{tproj or ''}"
    return f"tsess:{tproj or ''}"

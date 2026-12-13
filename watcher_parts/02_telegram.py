# --- telegram / gemini -------------------------------------------------------

_tg_tls = threading.local()  # токен бота, обслуживающего текущий апдейт


def _chat_token(chat_id) -> str:
    """Токен бота для чата: per-user бот из карты tg_bot:<chat_id>, иначе
    токен из TLS (тред вебхука), иначе основной env-бот."""
    t = getattr(_tg_tls, "token", "")
    if not t and chat_id:
        t = kv_get(f"tg_bot:{chat_id}")
    return t or TG_TOKEN


def tg_api(method: str, **params) -> dict:
    token = params.pop("_token", None) or _chat_token(params.get("chat_id"))
    quiet = params.pop("_quiet", False)
    params = {k: v for k, v in params.items() if v is not None}
    if method == "sendMessage" and "message_thread_id" not in params:
        t = getattr(_tg_tls, "thread", None)
        if t:
            params["message_thread_id"] = t
    shown = {k: ("***" if k == "secret_token" else str(v)[:120])
             for k, v in params.items()}
    if not quiet:
        log(f"tg -> {method} {shown}")
    data = json.dumps(params).encode()
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=data, headers={"Content-Type": "application/json"},
    )
    try:
        with TG_OPENER.open(req, timeout=60) as r:
            res = json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{method} HTTP {e.code}: {e.read().decode()[:300]}")
    if not quiet:
        log(f"tg <- {method}: {json.dumps(res)[:200]}")
    if not res.get("ok"):
        raise RuntimeError(f"{method} api error: {res}")
    return res


def tg_send(chat_id: int, text: str, token: str | None = None,
            thread=None) -> int | None:
    """sendMessage, splitting into <=4000-char chunks, max 5 messages.
    Возвращает message_id первого куска — для последующего
    редактирования (живой прогресс одним сообщением)."""
    chunks = [text[i:i + 4000] for i in range(0, len(text), 4000)][:5]
    if len(text) > 20000:
        chunks[-1] += "\n…[truncated]"
    log(f"reply to chat {chat_id}: {len(chunks)} message(s), {len(text)} chars")
    mid = None
    for chunk in chunks:
        try:
            res = tg_api("sendMessage", chat_id=chat_id, text=chunk,
                         _token=token, message_thread_id=thread)
            if mid is None:
                mid = (res.get("result") or {}).get("message_id")
        except Exception as e:
            log(f"telegram sendMessage error: {e}")
    return mid


def tg_edit(chat_id: int, message_id: int, text: str,
            token: str | None = None) -> bool:
    """editMessageText — переписать уже отправленное сообщение
    (обновление прогресса без новых сообщений). False = не вышло
    (удалили, устарело) — вызывающий шлёт новое."""
    try:
        tg_api("editMessageText", chat_id=chat_id,
               message_id=message_id, text=text[:4000],
               _token=token)
        return True
    except Exception as e:
        log(f"telegram editMessageText error: {e}")
        return False


def tg_download(file_id: str) -> bytes:
    file_path = tg_api("getFile", file_id=file_id)["result"]["file_path"]
    url = f"https://api.telegram.org/file/bot{_chat_token(None)}/{file_path}"
    log(f"downloading voice file {file_path}")
    with TG_OPENER.open(url, timeout=60) as r:
        data = r.read()
    log(f"voice file: {len(data)} bytes")
    return data


def gemini_transcribe(audio: bytes, mime: str = "audio/ogg",
                      user: str | None = None) -> str:
    gm = uset("gemini.model", user, "GEMINI_MODEL", "gemini-2.5-flash")
    gk = uset("gemini.api_key", user, "GEMINI_API_KEY")
    url = (f"https://generativelanguage.googleapis.com/v1beta/models/"
           f"{gm}:generateContent?key={gk}")
    payload = {"contents": [{"parts": [
        {"inline_data": {"mime_type": mime, "data": base64.b64encode(audio).decode()}},
        {"text": "Transcribe this voice message. Reply with only the "
                 "transcription, in its original language."},
    ]}]}
    log(f"gemini -> transcribing {len(audio)} bytes with {gm}")
    started = time.time()
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        with TG_OPENER.open(req, timeout=120) as r:
            res = json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"gemini HTTP {e.code}: {e.read().decode()[:500]}")


def _stt_opener(url: str):
    """Локальный STT-сервер (docker-сервис без точки в имени, localhost,
    приватный IP) — напрямую через DIRECT_OPENER: прокси mihomo не
    резолвит docker-имена и отвечает 502. Внешний API — как раньше
    через TG_OPENER."""
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if not host or host == "localhost" or "." not in host:
        return DIRECT_OPENER
    try:
        import ipaddress
        if ipaddress.ip_address(host).is_private:
            return DIRECT_OPENER
    except ValueError:
        pass
    return TG_OPENER


def _stt_read_sse(r, report, duration: float | None) -> str:
    """SSE-стрим speaches: 'data: {json}' на каждый сегмент по мере
    распознавания. verbose_json несёт duration окна и таймкоды
    сегмента — считаем % обработанного аудио для статуса; текст
    сегментов склеиваем в итог. OpenAI delta-формат тоже собирается
    (delta + transcription.text.done)."""
    chunks = []
    base = 0.0          # длительность уже пройденных 30с-окон
    prev_start = -1.0   # start последнего сегмента в текущем окне
    win_dur = 0.0       # duration текущего окна из события
    for raw in r:
        line = raw.decode("utf-8", "replace").strip()
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            break
        try:
            ev = json.loads(payload)
        except Exception:
            if payload:
                chunks.append(payload)
            continue
        if not isinstance(ev, dict):
            continue
        if ev.get("type") == "transcription.text.done":
            if not chunks and ev.get("text"):
                chunks.append(ev["text"])
            continue
        segs = ev.get("segments") or []
        if segs:
            s = segs[-1]
            st = float(s.get("start") or 0)
            en = float(s.get("end") or 0)
            if st < prev_start - 0.01:      # новое 30с-окно whisper
                base += win_dur
            prev_start = st
            win_dur = float(ev.get("duration") or 0)
            done = base + en
            if duration:
                pct = min(99, int(done / duration * 100))
                report(f"🎙 распознано ~{pct}% "
                       f"({done:.0f}с из {duration:.0f}с)")
            else:
                report(f"🎙 распознано ~{done:.0f}с аудио")
        t = ev.get("delta") or ev.get("text")
        if isinstance(t, str) and t:
            chunks.append(t)
    return "".join(chunks).strip()


def openai_transcribe(audio: bytes, mime: str = "audio/ogg",
                      on_status=None, duration: float | None = None,
                      user: str | None = None) -> str:
    """OpenAI-compatible /audio/transcriptions (OpenAI, Groq, …).
    С on_status просим stream=true + verbose_json: speaches/whisper
    стримит сегменты по SSE — показываем живой прогресс; сервер без
    SSE отвечает обычным JSON. Провайдер, не понимающий stream
    (4xx), получает повтор без него."""
    boundary = "----devincli" + str(int(time.time() * 1000))
    ext = {"audio/ogg": "oga", "audio/mpeg": "mp3", "audio/mp4": "m4a",
           "audio/wav": "wav"}.get(mime, "ogg")

    def _field(name: str, val: str) -> bytes:
        return (f"--{boundary}\r\nContent-Disposition: form-data; "
                f'name="{name}"\r\n\r\n{val}\r\n').encode()

    sb = uset("stt.base_url", user, "STT_BASE_URL",
              "https://api.openai.com/v1")
    sk = uset("stt.api_key", user, "STT_API_KEY")
    sm = uset("stt.model", user, "STT_MODEL", "whisper-1")
    log(f"stt -> transcribing {len(audio)} bytes via {sb} ({sm})")
    started = time.time()

    def _req(stream: bool) -> urllib.request.Request:
        parts = [_field("model", sm)]
        if stream:
            parts += [_field("stream", "true"),
                      _field("response_format", "verbose_json")]
        parts += [
            f"--{boundary}\r\nContent-Disposition: form-data; "
            f'name="file"; filename="voice.{ext}"\r\n'
            f"Content-Type: {mime}\r\n\r\n".encode() + audio + b"\r\n",
            f"--{boundary}--\r\n".encode(),
        ]
        return urllib.request.Request(
            f"{sb}/audio/transcriptions",
            data=b"".join(parts),
            headers={
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Authorization": f"Bearer {sk}",
            })

    # on_status не чаще раза в ~2с — и веб-поллинг каждые 3с ловит,
    # и телеграм не спамится editMessageText
    last_rep = [0.0]
    def _report(msg: str) -> None:
        if on_status and time.time() - last_rep[0] >= 2:
            last_rep[0] = time.time()
            try:
                on_status(msg)
            except Exception:
                pass

    stream = bool(on_status)
    for attempt in range(2):
        try:
            with _stt_opener(sb).open(_req(stream), timeout=300) as r:
                ctype = r.headers.get("Content-Type", "")
                if stream and "text/event-stream" in ctype:
                    text = _stt_read_sse(r, _report, duration)
                else:
                    res = json.load(r)
                    text = res["text"].strip()
            break
        except urllib.error.HTTPError as e:
            body = e.read().decode()[:500]
            if stream and e.code in (400, 404, 422):
                stream = False             # провайдер без stream — заново
                continue
            raise RuntimeError(f"stt HTTP {e.code}: {body}")
    log(f"stt <- {time.time() - started:.1f}s: {text!r}")
    return text


YANDEX_STT_HOST = os.environ.get("YANDEX_STT_URL",
                                 "https://stt.api.cloud.yandex.net")


def _yandex_request(path: str, body: dict | None = None, user: str | None = None) -> str:
    headers = {"Authorization": "Api-Key " + uset("stt.api_key", user,
                                                  "STT_API_KEY"),
               "Content-Type": "application/json"}
    if (fid := uset("yandex.folder_id", user, "YANDEX_FOLDER_ID")):
        headers["x-folder-id"] = fid
    req = urllib.request.Request(
        YANDEX_STT_HOST + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers=headers,
        method="POST" if body is not None else "GET",
    )
    try:
        with DIRECT_OPENER.open(req, timeout=120) as r:
            return r.read().decode()
    except urllib.error.HTTPError as e:
        raise RuntimeError(
            f"yandex {path} HTTP {e.code}: {e.read().decode()[:500]}")


def _extract_texts(obj, finals: list, refined: list) -> None:
    """Recursively find {final|finalRefinement}.alternatives[].text in any
    nesting — getRecognition may wrap chunks in result/response or a list."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in ("final", "finalRefinement") and isinstance(v, dict):
                tgt = refined if k == "finalRefinement" else finals
                for alt in v.get("alternatives") or []:
                    t = (alt.get("text") or "").strip()
                    if t:
                        tgt.append(t)
            else:
                _extract_texts(v, finals, refined)
    elif isinstance(obj, list):
        for v in obj:
            _extract_texts(v, finals, refined)


def _collect_recognition_text(raw: str) -> str:
    """Join final alternatives from a getRecognition response — it may be
    a single JSON object, a {result: ...} wrapper, or NDJSON chunks."""
    blobs = []
    try:
        blobs.append(json.loads(raw))
    except ValueError:
        for line in raw.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                blobs.append(json.loads(line))
            except ValueError:
                pass
    finals, refined = [], []
    for blob in blobs:
        _extract_texts(blob, finals, refined)
    # finalRefinement replaces the plain final — don't concatenate both
    return " ".join(refined or finals).strip()


def yandex_transcribe_sync(audio: bytes, mime: str = "audio/ogg",
                           rate: int = 48000, user=None) -> str:
    """SpeechKit v1 sync recognition — fast path for short clips (≤~30s).
    mime audio/wav / raw PCM -> format=lpcm (browser mic path)."""
    started = time.time()
    fmt = "lpcm" if mime in ("audio/wav", "audio/x-wav", "audio/L16",
                             "application/octet-stream") else "oggopus"
    qs = "?lang=" + uset("yandex.lang", user, "YANDEX_LANG", "ru-RU") \
        + f"&format={fmt}&sampleRateHertz={rate}"
    if (fid := uset("yandex.folder_id", user, "YANDEX_FOLDER_ID")):
        qs += f"&folderId={fid}"
    req = urllib.request.Request(
        YANDEX_STT_HOST + "/speech/v1/stt:recognize" + qs,
        data=audio,
        headers={"Authorization": "Api-Key " + uset(
            "stt.api_key", user, "STT_API_KEY")},
        method="POST")
    log(f"stt -> yandex v1 sync, {len(audio)} bytes")
    try:
        with DIRECT_OPENER.open(req, timeout=60) as r:
            res = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(
            f"yandex stt:recognize HTTP {e.code}: {e.read().decode()[:500]}")
    if res.get("error_code"):
        raise RuntimeError(f"yandex stt: {res.get('error_message')}")
    text = (res.get("result") or "").strip()
    log(f"stt <- {time.time() - started:.1f}s (sync): {text!r}")
    return text


def yandex_transcribe(audio: bytes, mime: str = "audio/ogg",
                      on_status=None, user: str | None = None) -> str:
    """SpeechKit v3 async recognition — audio goes as base64 `content`,
    no Object Storage needed. Polls getRecognition every 10s (≤10 min),
    reporting progress through on_status()."""
    started = time.time()
    body = {
        "content": base64.b64encode(audio).decode(),
        "recognitionModel": {
            "model": "general",
            "audioFormat": {"containerAudio": {"containerAudioType": (
                "WAV" if mime in ("audio/wav", "audio/x-wav", "audio/L16",
                                  "application/octet-stream")
                else "OGG_OPUS")}},
            "textNormalization": {"textNormalization":
                                  "TEXT_NORMALIZATION_ENABLED",
                                  "literatureText": True},
            "languageRestriction": {"restrictionType": "WHITELIST",
                                    "languageCode": [uset("yandex.lang", user, "YANDEX_LANG", "ru-RU")]},
        },
    }
    log(f"stt -> yandex speechkit v3 async, {len(audio)} bytes")
    op = json.loads(_yandex_request("/stt/v3/recognizeFileAsync", body, user=user))
    op_id = op.get("id") or op.get("operationId")
    if not op_id:
        raise RuntimeError(f"yandex stt: no operation id in {op}")
    log(f"stt operation {op_id}, polling every 10s")
    if on_status:
        on_status(f"🔎 Отправлено на распознавание (операция {op_id[:12]}…), "
                  "проверяю каждые 10с")

    for attempt in range(1, 61):
        time.sleep(10)
        try:
            raw = _yandex_request(
                f"/stt/v3/getRecognition?operationId={op_id}",
                user=user)
        except Exception as e:
            log(f"stt poll {attempt}: {e}")
            raw = ""
        text = _collect_recognition_text(raw)
        if text:
            log(f"stt <- {time.time() - started:.1f}s, "
                f"{attempt} polls: {text!r}")
            return text
        log(f"stt poll {attempt}: not ready yet, raw[:200]={raw[:200]!r}")
        if on_status:
            on_status(f"⏳ Пока не готово — проверяю ещё раз через 10с "
                      f"({attempt}/60)")
    raise RuntimeError("yandex stt: recognition did not finish in 10 min")


def _stt_chain(user: str | None = None) -> list[str]:
    """STT providers to try, in order — stt.provider (env STT_PROVIDER)
    может быть цепочкой 'gemini,openai': при падении первого следующий
    всё равно транскрибирует. Пусто → openai-совместимый дефолт."""
    p = uset("stt.provider", user, "STT_PROVIDER") or "openai"
    return [x.strip() for x in p.split(",") if x.strip()] or ["openai"]


def _stt_ready(p: str, user: str | None = None) -> bool:
    """У провайдера есть ключ: openai/yandex делят stt.api_key, у gemini
    свой gemini.api_key — всё из настроек юзера с env-фолбэком."""
    if p == "gemini":
        return bool(uset("gemini.api_key", user, "GEMINI_API_KEY"))
    return bool(uset("stt.api_key", user, "STT_API_KEY"))


def _stt_run(chain: list[str], try_fn, on_status=None) -> str:
    """First success wins; failures are logged and tried against the next
    provider. The combined error of all providers is raised at the end."""
    errs = []
    for i, p in enumerate(chain):
        try:
            return try_fn(p)
        except Exception as e:
            errs.append(f"{p}: {e}")
            log(f"stt provider {p} failed: {e}")
            if on_status and i < len(chain) - 1:
                try:
                    on_status("⚠️ Провайдер не ответил — "
                              "пробую запасной…")
                except Exception:
                    pass
    raise RuntimeError("STT провайдеры упали: " + " | ".join(errs))


def _stt_dispatch(p: str, audio: bytes, mime: str, on_status=None,
                  duration=None, rate: int = 48000, user=None) -> str:
    if p == "yandex":
        if duration is not None and duration < 28:
            return yandex_transcribe_sync(audio, mime, rate, user)
        return yandex_transcribe(audio, mime, on_status, user)
    if p == "gemini":
        return gemini_transcribe(audio, mime, user)
    return openai_transcribe(audio, mime, on_status, duration, user)


def transcribe(audio: bytes, mime: str = "audio/ogg", on_status=None,
               duration=None, user=None) -> str:
    return _stt_run(
        _stt_chain(user),
        lambda p: _stt_dispatch(p, audio, mime, on_status, duration,
                                user=user),
        on_status)


def _wav_rate(wav: bytes) -> int:
    if wav[:4] == b"RIFF" and len(wav) > 28:
        return int.from_bytes(wav[24:28], "little")
    return 16000


def _pcm_stats(pcm: bytes) -> tuple[int, int]:
    """Peak/RMS амплитуды PCM16 mono — диагностика «тишины»: если браузер
    прислал нули (микрофон молчит), Яндекс честно вернёт пустой result,
    и снаружи это неотличимо от ошибки распознавания."""
    a = array.array("h")
    a.frombytes(pcm[:len(pcm) // 2 * 2])
    if not a:
        return 0, 0
    peak = max(max(a), -min(a))
    rms = int((sum(x * x for x in a) / len(a)) ** 0.5)
    return peak, rms


def _pcm_resample(pcm: bytes, src_rate: int, dst_rate: int) -> bytes:
    """Linear-resample mono PCM16 LE — Yandex accepts only 8/16/48 kHz."""
    if src_rate == dst_rate:
        return pcm
    src = array.array("h")
    src.frombytes(pcm[:len(pcm) // 2 * 2])
    n = len(src)
    dst = array.array("h", bytes(max(1, round(n * dst_rate / src_rate)) * 2))
    ratio = src_rate / dst_rate
    for i in range(len(dst)):
        p = i * ratio
        i0 = int(p)
        i1 = min(i0 + 1, n - 1)
        dst[i] = int(src[i0] + (src[i1] - src[i0]) * (p - i0))
    return dst.tobytes()


def _wav_wrap(pcm: bytes, rate: int) -> bytes:
    """Canonical 44-byte RIFF header + PCM16 mono — WAV container for the
    v3 async API."""
    return (b"RIFF" + struct.pack("<I", 36 + len(pcm)) + b"WAVEfmt " +
            struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16) +
            b"data" + struct.pack("<I", len(pcm)) + pcm)


def web_transcribe(wav: bytes) -> str:
    """Browser mic → WAV → STT. Yandex: <28s LPCM sync, longer clips go
    through the v3 async path with progress in STATE["stt"]; gemini/openai
    take the WAV file as-is."""
    def _status(msg: str) -> None:
        STATE["stt"] = msg
        log(f"web stt: {msg}")

    u = _current_user()
    chain = _stt_chain(u)
    if not any(_stt_ready(p, u) for p in chain):
        raise RuntimeError("STT не настроен: нет ключей провайдеров "
                           "(GEMINI_API_KEY / STT_API_KEY)")
    rate = _wav_rate(wav)
    pcm = wav[44:] if wav[:4] == b"RIFF" else wav
    if rate not in (8000, 16000, 48000):   # safety net for odd clients
        pcm, rate = _pcm_resample(pcm, rate, 16000), 16000
    duration = len(pcm) / 2 / rate
    peak, rms = _pcm_stats(pcm)
    log(f"web stt: {len(pcm)} pcm @ {rate}Hz, {duration:.1f}s, "
        f"peak={peak} rms={rms}")
    if peak < 300:
        raise RuntimeError("в записи тишина — проверьте, что микрофон "
                           "выбран системой и не приглушён")

    def _try(p: str) -> str:
        if p != "yandex":
            return _stt_dispatch(p, wav, "audio/wav", on_status=_status,
                                 duration=duration, user=u)
        try:
            if duration < 28:
                return yandex_transcribe_sync(pcm, "audio/L16", rate,
                                              user=u)
            _status(f"Запись {duration:.0f}с — длинная, ушла в асинхронное "
                    "распознавание Яндекса")
            return yandex_transcribe(_wav_wrap(pcm, rate), "audio/wav",
                                     on_status=_status, user=u)
        finally:
            STATE["stt"] = None

    try:
        return _stt_run(chain, _try, _status)
    finally:
        STATE["stt"] = None


def _load_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except Exception:
        return {}


def enqueue_task(text: str, chat_id: int | None = None,
                 project: str | None = None, prefix: str = "tg",
                 override_mode: str | None = None,
                 topic_id: int | None = None,
                 user: str | None = None,
                 sched_id: int | None = None,
                 thread_id=None) -> str:
    source = {"tg": "telegram", "web": "web"}.get(prefix, prefix)
    scope = source if source in ("web", "telegram") else ""
    proj = project or (current_project(scope)[0] if multi_mode() else None)
    pname = re.sub(r"[^a-z0-9_-]+", "-",
                   (proj or "job").lower()).strip("-") or "job"
    if user:
        # явный автор (планировщик: задача идёт от имени создателя
        # расписания — его модель/режим/инструкции)
        author = user
    elif scope == "web":
        author = _current_user()
    elif chat_id:
        author = kv_get(f"tg_user:{chat_id}") or WEB_ADMIN_USER
    else:
        author = WEB_ADMIN_USER
    aname = re.sub(r"[^a-z0-9_-]+", "-",
                   author.lower()).strip("-") or "user"
    stem = f"{prefix}-{pname}-{aname}-{time.strftime('%m%d-%H%M%S')}"
    # дефолты колонки канбана: задачи темы наследуют её настройки,
    # проект (pj) — запасной уровень перед юзерскими/глобальными
    # телеграм: тема из /topic-выбора юзера (us:<u>.tg_topic:<proj>),
    # веб всегда шлёт topic_id явно
    if scope != "web" and topic_id is None:
        topic_id = _tg_topic_sel(author, proj)
    tdef = _topic_defaults(proj, topic_id) if proj else {}
    model = (tdef.get("model")
             or (pj_get(proj, "model") if proj else "")
             or current_model(scope))
    if scope == "web":
        rmode = (tdef.get("reply_mode")
                 or (pj_get(proj, "reply_mode") if proj else "")
                 or reply_mode(scope))
    else:
        # телеграм: /mode — явный выбор юзера, важнее дефолтов темы/проекта
        rmode = (us_get(author, "reply_mode")
                 or tdef.get("reply_mode")
                 or (pj_get(proj, "reply_mode") if proj else "")
                 or reply_mode(scope))
    if override_mode in ("ask", "code", "say", "plan"):
        rmode = override_mode  # кнопка «Кодировать»/«Спросить» важнее настроек
    # «дом» юзера: явно настроенный telegram.chat_id перенаправляет ВСЕ
    # его уведомления (включая результат задач, поставленных из
    # телеграма) в его чат/канал — раньше настройка действовала только
    # на веб/cron-задачи, а тг-задачи отвечали в чат-источник и
    # настройка казалась сломанной. Пусто — как раньше: туда, откуда
    # пришло сообщение, либо env TELEGRAM_CHAT_ID у задач без чата.
    cfg_chat = (us_get(author, "telegram.chat_id") or "").strip()
    if cfg_chat:
        try:
            chat_id = int(cfg_chat) or chat_id
        except ValueError:
            pass
    if not chat_id:
        try:
            chat_id = int(uset("telegram.chat_id", author,
                               "TELEGRAM_CHAT_ID") or 0) or None
        except ValueError:
            chat_id = None
    if cfg_chat:
        # у настроенного чата — ЕГО thread_id (у канала топиков нет:
        # thread_id чужой группы сломал бы отправку)
        tt = (us_get(author, "telegram.thread_id") or "").strip()
        thread_id = int(tt) if tt.isdigit() else None
    elif thread_id is None:
        tt = uset("telegram.thread_id", author, "TELEGRAM_THREAD_ID")
        thread_id = int(tt) if (tt or "").isdigit() else None
    bot = (us_get(author, "telegram.bot_token") if cfg_chat else "") \
        or getattr(_tg_tls, "token", "") \
        or (kv_get(f"tg_bot:{chat_id}") if chat_id else "") \
        or us_get(author, "telegram.bot_token")
    if chat_id:
        kv_set(f"tg_user:{chat_id}", author)
        if bot:
            kv_set(f"tg_bot:{chat_id}", bot)
    _insert_task(stem, text, source, proj, chat_id, time.time(), model,
                 rmode, author, bot,
                 instr=_instr_block(author, proj, topic_id),
                 topic_id=topic_id, sched_id=sched_id,
                 thread_id=thread_id)
    if rmode == "say":
        # дефолт колонки «заметка»: карточка в колонке, но не в
        # очереди — Devin её не получает (как mode=say из веба)
        db_exec("UPDATE tasks SET status='note' WHERE stem=%s", (stem,))
    log(f"task {_task_name(stem)} queued in mysql, chat_id={chat_id}, "
        f"project={proj}, model={model}, mode={rmode}")
    return _task_name(stem)


def _save_pending(entry: dict) -> str:
    pid = str(entry.get("id") or int(time.time() * 1000))
    db_exec("INSERT INTO pending (pid, chat_id, text, project, message_id,"
            " thread_id, created) VALUES (%s,%s,%s,%s,%s,%s,%s)"
            " ON DUPLICATE KEY UPDATE text=VALUES(text),"
            " message_id=VALUES(message_id)",
            (pid, entry.get("chat_id") or 0, entry.get("text") or "",
             entry.get("project"), entry.get("message_id"),
             entry.get("thread_id"), time.time()))
    return pid


def _pop_pending(pid: str) -> dict | None:
    rows = db_query("SELECT * FROM pending WHERE pid=%s", (str(pid),))
    if not rows:
        return None
    db_exec("DELETE FROM pending WHERE pid=%s", (str(pid),))
    return dict(rows[0], id=pid)


def _pending_for_chat(chat_id) -> tuple:
    """Newest open pending entry for this chat, or (None, None)."""
    rows = db_query("SELECT * FROM pending WHERE chat_id=%s"
                    " ORDER BY created DESC LIMIT 1", (chat_id,))
    if not rows:
        return None, None
    return rows[0]["pid"], dict(rows[0], id=rows[0]["pid"])


def _update_pending(pid: str, entry: dict) -> None:
    db_exec("UPDATE pending SET text=%s, project=%s, message_id=%s"
            " WHERE pid=%s",
            (entry.get("text") or "", entry.get("project"),
             entry.get("message_id"), str(pid)))


def _pending_text(entry: dict, chat_id=None) -> str:
    proj = entry.get("project")
    head = ""
    if proj:
        actor = (kv_get(f"tg_user:{chat_id}") if chat_id else "") \
            or WEB_ADMIN_USER
        head = (f"Проект: {proj} · тема "
                f"{_tg_topic_label(actor, proj)}\n\n")
    return f"{head}{entry['text']}"


def _add_to_pending(chat_id, pid: str, entry: dict, extra: str) -> None:
    """Append extra text to an open pending task and refresh its message."""
    entry["text"] = f"{entry['text']}\n{extra}".strip()
    _update_pending(pid, entry)
    try:
        tg_api("editMessageText", chat_id=chat_id,
               message_id=entry.get("message_id"),
               text=_pending_text(entry, chat_id),
               reply_markup=_confirm_keyboard(pid, chat_id))
    except Exception as e:
        log(f"editMessageText failed ({e}), sending a new confirm message")
        res = tg_api("sendMessage", chat_id=chat_id,
                     text=_pending_text(entry, chat_id),
                     reply_markup=_confirm_keyboard(pid, chat_id))
        entry["message_id"] = res["result"]["message_id"]
        _update_pending(pid, entry)
    log(f"pending {pid} appended ({len(entry['text'])} chars total)")


def _confirm_keyboard(pid: str, chat_id=None) -> dict:
    # «Кодировать» — code-режим, «Спросить» — ask, «Заметка» — карточка
    # в колонку без запуска агента (say), «Отмена» — выбросить.
    # ok: оставлен для совместимости со старыми сообщениями
    # (дефолтный режим проекта/юзера).
    cur = ""
    if chat_id:
        actor = kv_get(f"tg_user:{chat_id}") or WEB_ADMIN_USER
        cur = us_get(actor, "reply_mode") or ""

    def _b(txt: str, m: str, cb: str) -> dict:
        return {"text": ("✅ " if cur == m else "") + txt,
                "callback_data": f"{cb}:{pid}"}
    return {"inline_keyboard": [[
        _b("⚙️ Кодировать", "code", "cd"),
        _b("❓ Спросить", "ask", "ask"),
        _b("📋 План", "plan", "pl"),
        _b("📝 Заметка", "say", "note"),
        _b("❌ Отмена", "", "no"),
    ]]}


def list_projects() -> list:
    """Direct subdirectories of PROJECTS_ROOT — non-recursive, auto-scanned."""
    if not PROJECTS_ROOT or not PROJECTS_ROOT.is_dir():
        return []
    return sorted(d.name for d in PROJECTS_ROOT.iterdir()
                  if d.is_dir() and not d.name.startswith("."))


def multi_mode() -> bool:
    """Multi-project mode is on while the projects dir has subfolders."""
    return bool(list_projects())


def _tg_actor() -> str:
    """Юзер, чей бот сейчас обслуживает апдейт (TLS вебхук-потока)."""
    return getattr(_tg_tls, "actor", "") or WEB_ADMIN_USER


def current_project(scope: str = "telegram") -> tuple:
    """(project name or None, workdir Path). Single mode: (None, WORKDIR).

    Скоупы раздельные: у телеграма свой последний выбранный проект
    (per-user tg_proj:<uid>, фолбэк общий kv.project), у веба — свой
    (kv.project_web, fallback на телеграмовский).
    """
    if not multi_mode():
        return None, WORKDIR
    if scope == "web":
        name = kv_get(f"project_web:{_current_user()}")             or kv_get("project_web") or kv_get("project")
    else:
        name = kv_get(f"tg_proj:{_tg_actor()}") or kv_get("project")
    if name and (PROJECTS_ROOT / name).is_dir():
        return name, PROJECTS_ROOT / name
    return None, PROJECTS_ROOT


def set_project(name: str, scope: str = "telegram") -> None:
    if scope == "web":
        kv_set(f"project_web:{_current_user()}", name)
    else:
        kv_set(f"tg_proj:{_tg_actor()}", name)
        if _tg_actor() == WEB_ADMIN_USER:
            kv_set("project", name)   # админский выбор — общий, как раньше
    log(f"project switched to {name} (scope {scope})")


def project_label() -> str:
    return current_project()[0] or "не выбран"


def send_projects(chat_id, msg_id=None) -> None:
    actor = kv_get(f"tg_user:{chat_id}") or WEB_ADMIN_USER
    projects = _user_projects(actor)
    cur = current_project()[0]
    if not projects:
        tg_send(chat_id, "Проектов нет — положи папки с репозиториями "
                f"в {PROJECTS_ROOT} (multi-project mode выключен, "
                "работаю с /workspace).")
        return
    wslist = _user_ws(actor)
    order = {w["id"]: i for i, w in enumerate(wslist)}
    wsname = {w["id"]: w["name"] for w in wslist}
    projects = sorted(
        projects,
        key=lambda p: (order.get(_project_ws(actor, p), 999),
                       p.lower()))
    multi = len(wslist) > 1
    kb = []
    for p in projects[:60]:
        label = ((wsname.get(_project_ws(actor, p)) or "?") + "/"
                 if multi else "") + (pj_get(p, "title") or p)
        kb.append([{"text": ("✅ " if p == cur else "") + label,
                    "callback_data": f"proj:{p}"}])
    more = (f"\n…и ещё {len(projects) - 60}"
            if len(projects) > 60 else "")
    text = f"Текущий проект: {project_label()}\nВыбери проект:{more}"
    if msg_id:
        tg_api("editMessageText", chat_id=chat_id, message_id=msg_id,
               text=text, reply_markup={"inline_keyboard": kb})
    else:
        tg_api("sendMessage", chat_id=chat_id, text=text,
               reply_markup={"inline_keyboard": kb})


def continue_mode() -> bool:
    """Session mode for the next task: UI/telegram override wins over env."""
    m = kv_get("session_mode")
    if m in ("continue", "new"):
        return m == "continue"
    return os.environ.get("DEVIN_CONTINUE", "").lower() == "true"


def set_session_mode(mode: str) -> None:
    kv_set("session_mode", mode)
    log(f"session mode -> {mode}")


def send_session_menu(chat_id, msg_id=None) -> None:
    cont = continue_mode()
    kb = [[{"text": ("✅ " if cont else "") + "🔁 Продолжать сессию проекта",
            "callback_data": "sess:continue"}],
          [{"text": ("✅ " if not cont else "") + "🆕 Каждая задача — новая",
            "callback_data": "sess:new"}]]
    text = ("Режим сессий: каждый проект хранит свои сессии — "
            "'продолжать' резюмит последнюю сессию выбранного проекта.")
    if msg_id:
        tg_api("editMessageText", chat_id=chat_id, message_id=msg_id,
               text=text, reply_markup={"inline_keyboard": kb})
    else:
        tg_api("sendMessage", chat_id=chat_id, text=text,
               reply_markup={"inline_keyboard": kb})


def reply_mode(scope: str = "telegram") -> str:
    """'ask'/'plan' = read-only по репо (вопрос/план); 'code' = работа.
    Web-скоуп — настройка юзера (us:<uid>.reply_mode); telegram — админ."""
    if scope == "web":
        m = us_get(_current_user(), "reply_mode")
        if m in ("ask", "code", "say", "plan"):
            return m
    if scope:
        m = kv_get(f"reply_mode_{scope}")
        if m in ("ask", "code", "say", "plan"):
            return m
    m = kv_get("reply_mode")
    if m in ("ask", "code", "say", "plan"):
        return m
    return os.environ.get("REPLY_MODE", "code")


def set_reply_mode(mode: str, scope: str = "telegram") -> None:
    if scope == "web":
        us_set(_current_user(), "reply_mode", mode)
    else:
        kv_set(f"reply_mode_{scope}", mode)
    log(f"reply mode -> {mode} (scope {scope})")


def send_mode_menu(chat_id, msg_id=None) -> None:
    actor = kv_get(f"tg_user:{chat_id}") or WEB_ADMIN_USER
    cur = us_get(actor, "reply_mode") or reply_mode()
    kb = [[{"text": ("✅ " if cur == "code" else "") + "🛠 Написание кода",
            "callback_data": "mode:code"}],
          [{"text": ("✅ " if cur == "ask" else "") + "💬 Ответ на вопрос",
            "callback_data": "mode:ask"}],
          [{"text": ("✅ " if cur == "plan" else "") + "📋 План",
            "callback_data": "mode:plan"}],
          [{"text": ("✅ " if cur == "say" else "") + "📝 Заметка",
            "callback_data": "mode:say"}]]
    text = ("Режим ответа: «код» — выполняет задачу и меняет репо; "
            "«вопрос» — читает код и отвечает, ничего не трогая; "
            "«план» — изучает репо и выдаёт план реализации, "
            "тоже ничего не меняя (кнопкой «▶ в работу» план "
            "уходит на исполнение); "
            "«заметка» — карточка в колонку темы, агент не запускается.")
    if msg_id:
        tg_api("editMessageText", chat_id=chat_id, message_id=msg_id,
               text=text, reply_markup={"inline_keyboard": kb})
    else:
        tg_api("sendMessage", chat_id=chat_id, text=text,
               reply_markup={"inline_keyboard": kb})


def _tg_topics(proj: str) -> list:
    """Темы проекта для tg-меню — те же колонки, что в веб-канбане."""
    if not proj:
        return []
    return db_query("SELECT id, name FROM topics WHERE project=%s"
                    " ORDER BY sort, id", (proj,))


def _tg_topic_sel(author: str, proj: str) -> int | None:
    """Выбранная в телеграме тема юзера (us:<u>.tg_topic:<proj>);
    битая/чужая ссылка → «Главная» (None)."""
    if not proj:
        return None
    t = us_get(author, f"tg_topic:{proj}")
    if not t.isdigit():
        return None
    tid = int(t)
    if not db_query("SELECT 1 FROM topics WHERE id=%s AND project=%s",
                    (tid, proj)):
        return None
    return tid


def _tg_topic_label(author: str, proj: str) -> str:
    tid = _tg_topic_sel(author, proj)
    if not tid:
        return "Главная"
    r = db_query("SELECT name FROM topics WHERE id=%s", (tid,))
    return (r[0]["name"] if r else "") or f"тема #{tid}"


def send_topic_menu(chat_id, msg_id=None) -> None:
    proj = current_project()[0] if multi_mode() else None
    if not proj:
        tg_send(chat_id, "Сначала выбери проект: /projects")
        return
    actor = kv_get(f"tg_user:{chat_id}") or WEB_ADMIN_USER
    cur = _tg_topic_sel(actor, proj)
    kb = [[{"text": ("✅ " if cur is None else "") + "⭐ Главная",
            "callback_data": "topic:0"}]]
    for t in _tg_topics(proj)[:15]:
        kb.append([{"text": ("✅ " if cur == t["id"] else "")
                            + (t["name"] or f"тема #{t['id']}"),
                    "callback_data": f"topic:{t['id']}"}])
    text = (f"Тема проекта «{proj}»: новые задачи упадут в её "
            "колонку канбана (по умолчанию — «Главная»).")
    if msg_id:
        tg_api("editMessageText", chat_id=chat_id, message_id=msg_id,
               text=text, reply_markup={"inline_keyboard": kb})
    else:
        tg_api("sendMessage", chat_id=chat_id, text=text,
               reply_markup={"inline_keyboard": kb})


def current_model(scope: str = "telegram") -> str:
    """Default model for a scope ('web'|'telegram'): scoped kv wins,
    then the legacy global override, then DEVIN_MODEL env."""
    if scope == "web":
        m = us_get(_current_user(), "model")
        if m:
            return m
    if scope:
        m = kv_get(f"model_{scope}")
        if m:
            return m
    return kv_get("model") or os.environ.get("DEVIN_MODEL", "swe")


def set_model(name: str, scope: str = "telegram") -> None:
    if scope == "web":
        us_set(_current_user(), "model", name.strip())
    else:
        kv_set(f"model_{scope}", name.strip())
    log(f"model switched to {name} (scope {scope})")


def _models_from_json(data) -> list:
    """Normalize `devin models list --format json` to [{id, description}].

    The exact schema isn't documented: families may nest runnable models
    under "models"/"variants" and short names under "aliases". A family
    name itself isn't a runnable model id, so it's never offered."""
    out = []

    def add(mid, desc="", info=None, fam=""):
        if isinstance(mid, str) \
                and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", mid) \
                and all(m["id"] != mid for m in out):
            out.append({"id": mid,
                        "description": desc if isinstance(desc, str) else "",
                        "family": fam,
                        "info": info or {}})

    def walk(x, desc="", fam=""):
        if isinstance(x, dict):
            d = x.get("description") or x.get("display_name") \
                or x.get("label") or desc
            kids = next((x[k] for k in ("models", "variants", "items",
                                        "children")
                         if isinstance(x.get(k), list)), None)
            mid = next((x[k] for k in ("model_uid", "id", "slug", "model")
                        if isinstance(x.get(k), str)), None)
            if mid is None and kids is None:
                v = x.get("name")
                if isinstance(v, str):
                    mid = v  # leaf dict — name is the model id
            if mid and kids is None:
                # всё, что devin отдал по модели — цены, токены, лимиты;
                # из info режем только вложенные дети-моделей
                info = {k: v for k, v in x.items()
                        if k not in ("models", "variants", "items",
                                     "children")}
                add(mid, d, info, fam)
            # имя группы — family_label/label семейства, не runnable id
            fam = (x.get("family_label") or x.get("label") or
                   x.get("name") if kids else None) or fam or \
                  (x.get("name") if isinstance(x.get("name"), str) else "")
            for v in kids or []:
                walk(v, d, fam)
            for a in x.get("aliases") or []:
                if isinstance(a, str):
                    add(a, f"алиас {fam}".strip(), fam=fam)
                else:
                    walk(a, d, fam)
            if mid is None and kids is None:
                for v in x.values():
                    if isinstance(v, (dict, list)):
                        walk(v, d, fam)
        elif isinstance(x, list):
            for v in x:
                walk(v, desc, fam)
        elif isinstance(x, str):
            add(x, desc, fam=fam)

    walk(data)
    return out


def devin_models() -> list:
    """[{id, description}] via `devin models list --format json`.
    Successful results are cached to disk — the catalog survives restarts
    and is still served while the proxy warms up."""
    try:
        res = subprocess.run(
            ["devin", "models", "list", "--format", "json"],
            capture_output=True, text=True, timeout=30,
        )
        models = _models_from_json(json.loads(res.stdout))
    except Exception as e:
        log(f"devin models list failed: {e}")
        return []
    if models:
        try:
            kv_set("models_cache", json.dumps(models, ensure_ascii=False))
            kv_set("models_cache_at", str(int(time.time())))
            # per-agent ключи каталога (рядом с legacy — их читают
            # _model_cache('devin') и /api/models?agent=devin)
            kv_set("models_cache:devin",
                   json.dumps(models, ensure_ascii=False))
            kv_set("models_cache_at:devin", str(int(time.time())))
        except Exception:
            pass
    return models


_models_cache: list | None = None
_models_last_try = 0.0


def get_models() -> list:
    """Cached model catalog for the web UI; empty cache kicks off a
    background `devin models list` refresh at most once a minute."""
    global _models_cache, _models_last_try
    if _models_cache is None:
        try:
            _models_cache = json.loads(kv_get("models_cache") or "[]")
        except Exception:
            _models_cache = []
    if not _models_cache and time.time() - _models_last_try > 60:
        _models_last_try = time.time()
        threading.Thread(target=refresh_models, daemon=True).start()
    return _models_cache


def refresh_models() -> None:
    global _models_cache
    got = devin_models()
    if got:
        _models_cache = got


def models_refresh_cron(interval: int = 3600) -> None:
    """Крон каталогов моделей: раз в час перечитывает списки всех
    настроенных движков AGENTS (devin models list / Anthropic
    /v1/models) — снапшоты лежат в kv models_cache:<agent>."""
    global _models_cache
    while True:
        time.sleep(interval)
        try:
            for k, ag in AGENTS.items():
                if not agent_configured(k):
                    continue
                try:
                    got = ag["models"]()
                    if k == "devin" and got:
                        _models_cache = got
                except Exception as e:
                    log(f"models refresh {k}: {e}")
        except Exception as e:
            log(f"models refresh cron: {e}")


def status_text() -> str:
    uptime = int(time.time() - _started_at)
    h, m = uptime // 3600, uptime % 3600 // 60
    queue = db_query(
        "SELECT COUNT(*) AS n FROM tasks WHERE status='queued'")[0]["n"]
    day, nday, week, nweek = usage_totals()
    sess = "continue" if continue_mode() else "new"
    return ("📊 Статус воркера\n"
            f"▫️ uptime: {h}ч {m}м\n"
            f"▫️ проект: {project_label()}  ·  модель: {current_model()}\n"
            f"▫️ сессии: {sess}  ·  режим: {reply_mode()}\n"
            f"▫️ очередь: {queue} задач  ·  выполняется: "
            f"{STATE['current_task'] or '—'}\n"
            f"▫️ последняя: {STATE['last_task']} ({STATE['last_status']})\n"
            f"▫️ выполнено задач: {STATE['tasks_done']}\n"
            f"▫️ свежие токены (без кэша) — 24ч: {day} ({nday} задач), "
            f"7д: {week} ({nweek} задач)\n"
            f"▫️ репо: {_git_head()}")


def send_models(chat_id, msg_id=None) -> None:
    models = devin_models()
    cur = current_model()
    if not models:
        tg_send(chat_id,
                f"Текущая модель: {cur}\nСписок недоступен — "
                "`devin models list` не ответил. Задай явно: /model <name>")
        return
    kb = [[{"text": ("✅ " if m["id"] == cur else "") + m["id"],
            "callback_data": f"model:{m['id']}"}] for m in models[:15]]
    text = f"Текущая модель: {cur}\nВыбери модель:"
    if msg_id:
        tg_api("editMessageText", chat_id=chat_id, message_id=msg_id,
               text=text, reply_markup={"inline_keyboard": kb})
    else:
        tg_api("sendMessage", chat_id=chat_id, text=text,
               reply_markup={"inline_keyboard": kb})


def _transcript_dirs() -> list:
    """Каталоги транскриптов Devin: глобальный (старьё до v2.2.0) +
    per-проектные сторы SESS_DIR/*/cli/transcripts."""
    dirs = [Path.home() / ".local/share/devin/cli/transcripts"]
    try:
        dirs += [d / "cli" / "transcripts"
                 for d in SESS_DIR.iterdir()
                 if (d / "cli" / "transcripts").is_dir()]
    except Exception:
        pass
    return dirs


def session_stats(since: float) -> dict | None:
    """Metrics of the devin session finished after `since`, from its transcript."""
    try:
        files = [f for td in _transcript_dirs()
                 for f in td.glob("*.json")
                 if f.stat().st_mtime >= since]
        if not files:
            return None
        d = json.loads(max(files, key=lambda f: f.stat().st_mtime).read_text())
    except Exception as e:
        log(f"session stats read failed: {e}")
        return None
    fm = d.get("final_metrics") or {}
    return {
        "session": d.get("session_id"),
        "model": (d.get("agent") or {}).get("model_name"),
        "prompt_tokens": fm.get("total_prompt_tokens"),
        "completion_tokens": fm.get("total_completion_tokens"),
        "cached_tokens": fm.get("total_cached_tokens"),
        "steps": fm.get("total_steps"),
    }


def usage_totals() -> tuple:
    """Свежие токены (без кэша) по всем движкам: (24h токенов,
    24h задач, 7d токенов, 7d задач). Считается по topic_stats — она
    пишется для всех движков (devin/claude/deepseek). cached_tok
    вычитаем из prompt_tok: у deepseek prompt_tok — сумма по всем
    вызовам tool-цикла и на ~90% состоит из повторно пересланного
    кэша, без вычитания «за 24ч/7д» показывал сотни миллионов
    лишних токенов."""
    day = week = nday = nweek = 0
    now = time.time()
    try:
        rows = db_query(
            "SELECT created, prompt_tok, cached_tok, completion_tok"
            " FROM topic_stats WHERE created >= %s",
            (now - 7 * 86400,))
    except Exception:
        rows = []
    for r in rows or []:
        # свежие токены = некэшированный вход + вывод; кэш уже
        # входит в prompt_tok и за него биллит по дешёвому тарифу
        toks = max((r.get("prompt_tok") or 0)
                   - (r.get("cached_tok") or 0), 0) \
            + (r.get("completion_tok") or 0)
        if now - (r.get("created") or 0) <= 86400:
            day += toks
            nday += 1
        week += toks
        nweek += 1
    return day, nday, week, nweek


def _fmt_dur(sec) -> str:
    """Длительность в секундах → «1ч 5м» / «3м 12с» / «40с»."""
    if sec is None:
        return "?"
    sec = int(sec)
    if sec >= 3600:
        return f"{sec // 3600}ч {sec % 3600 // 60}м"
    if sec >= 60:
        return f"{sec // 60}м {sec % 60}с"
    return f"{sec}с"


def send_task_stats(chat_id, st: dict, thread=None) -> None:
    """Метрики завершённой задачи — то же, что кнопка «инфо» в вебе."""
    s = st or {}
    day, nday, week, nweek = usage_totals()
    steps = f"steps: {s.get('steps', '?')}"
    if s.get("calls"):
        # у deepseek prompt — сумма по всем вызовам tool-цикла;
        # число вызовов объясняет большой кумулятивный счётчик
        steps += f" (вызовов API: {s['calls']})"
    lines = [
        f"model: {s.get('model') or current_model()}",
        f"tokens: prompt={s.get('prompt_tokens', '?')} "
        f"(cached={s.get('cached_tokens', '?')}), "
        f"completion={s.get('completion_tokens', '?')}",
        steps + f", session: {s.get('session') or '-'}",
        f"время: {_fmt_dur(s.get('duration'))}",
    ]
    if s.get("cost") is not None:
        lines.append("cost: ≈ $" + (f"{s['cost']:.4f}"
                                    if s["cost"] < 0.01
                                    else f"{s['cost']:.2f}"))
    lines += [
        f"за 24ч: {day} свежих токенов (без кэша, {nday} задач), "
        f"за 7д: {week} свежих токенов (без кэша, {nweek} задач)",
    ]
    tg_send(chat_id, "📊 Статистика задачи:\n" + "\n".join(lines),
            thread=thread)


def _git_clean_locks(workdir, min_age: int = 60) -> int:
    """Удаляет протухшие *.lock в .git (упавший/убитый git оставляет
    index.lock — без него любая git-операция падает). Свежие локи
    (< min_age сек) не трогаем — вдруг git реально работает."""
    gd = Path(workdir) / ".git"
    n = 0
    try:
        for f in gd.glob("*.lock") + gd.glob("**/*.lock"):
            try:
                if time.time() - f.stat().st_mtime > min_age:
                    f.unlink()
                    n += 1
            except OSError:
                pass
    except OSError:
        pass
    return n


def _git(workdir, *args) -> tuple:
    """git in workdir, direct connection (proxy vars stripped).
    Протухшие *.lock чистим и повторяем один раз."""
    env = {k: v for k, v in os.environ.items()
           if k.lower() not in ("http_proxy", "https_proxy", "no_proxy")}

    def run():
        res = subprocess.run(["git", "-C", str(workdir), *args],
                             capture_output=True, text=True,
                             timeout=120, env=env)
        return res.returncode, (res.stdout + res.stderr).strip()

    rc, out = run()
    if rc != 0 and "index.lock" in out or (rc != 0 and ".lock" in out):
        if _git_clean_locks(workdir):
            log(f"removed stale git lock(s) in {workdir}; retrying")
            rc, out = run()
    return rc, out


def offer_commit(task: dict, chat_id, workdir, thread=None) -> None:
    """After a task: flag commit_offered (web buttons) + tg buttons if chat."""
    if not (workdir / ".git").exists():
        return   # nogit-проект — коммитить нечего, git только шумит
    try:
        _, st = _git(workdir, "status", "--porcelain")
        dirty = len(st.splitlines()) if st else 0
        rc, up = _git(workdir, "log", "@{u}..HEAD", "--oneline")
        unpushed = len(up.splitlines()) if rc == 0 and up else 0
    except Exception as e:
        log(f"git state check failed: {e}")
        return
    if not dirty and not unpushed:
        return
    stem = task["stem"]
    db_exec("UPDATE tasks SET commit_offered=1 WHERE stem=%s", (stem,))
    log(f"commit offer for {stem}: dirty={dirty} unpushed={unpushed}")
    if not chat_id or not TG_TOKEN:
        return
    if dirty:
        label = f"✅ Закоммитить и запушить ({dirty} файл(ов))"
    else:
        label = f"⬆ Запушить {unpushed} коммит(ов)"
    tg_api("sendMessage", chat_id=chat_id, message_thread_id=thread,
           text=f"В репо: {dirty} незакоммиченных, {unpushed} незапушенных. Что делаем?",
           reply_markup={"inline_keyboard": [
               [{"text": label, "callback_data": f"commit:{stem}"}],
               [{"text": "⏭ Пропустить", "callback_data": f"skip:{stem}"}],
           ]})


def do_commit(stem: str, workdir) -> str:
    """git add -A && commit && push; or push only when the tree is clean."""
    _, st = _git(workdir, "status", "--porcelain")
    out = []
    if st:
        msg = f"task: {stem}"
        row = task_row(stem)
        if row and row["prompt"]:
            first = row["prompt"].strip().splitlines()[0]
            msg = f"task: {first[:70]}"
        # подпись коммита — git.name/git.email автора задачи
        tu = (row or {}).get("user") or WEB_ADMIN_USER
        gname = uset("git.name", tu, "GIT_USER_NAME", "") or "webdev"
        gemail = uset("git.email", tu, "GIT_USER_EMAIL", "") \
            or "webdev@local"
        for args in (("add", "-A"),
                     ("-c", f"user.name={gname}",
                      "-c", f"user.email={gemail}", "commit", "-m", msg)):
            rc, o = _git(workdir, *args)
            out.append(o)
            if rc != 0:
                return "\n".join(out)
    # у локального репо remote нет — push пропускаем, коммит остаётся
    _, remotes = _git(workdir, "remote")
    if remotes:
        rc, o = _git(workdir, "push")
        out.append(o)
    else:
        out.append("локальный репозиторий — push пропущен")
    return "\n".join(out) or "nothing to do"


def handle_command(chat_id, text: str) -> None:
    cmd, _, arg = text.partition(" ")
    cmd = cmd.lower().lstrip("/").split("@")[0]  # strip /cmd@botname
    if cmd in ("menu", "start", "help"):
        tg_api("sendMessage", chat_id=chat_id, text="Меню:",
               reply_markup={"inline_keyboard": [[
                   {"text": "📁 Проект", "callback_data": "cmd:projects"},
                   {"text": "🧵 Тема", "callback_data": "cmd:topic"},
                   {"text": "🧠 Модели", "callback_data": "cmd:models"},
                   {"text": "🔁 Сессия", "callback_data": "cmd:session"},
                   {"text": "💬 Режим", "callback_data": "cmd:mode"},
                   {"text": "📊 Статус", "callback_data": "cmd:status"},
                   {"text": "⛔ Стоп", "callback_data": "cmd:stop"},
               ]]})
    elif cmd == "models":
        send_models(chat_id)
    elif cmd in ("projects", "project"):
        if arg.strip() and arg.strip() in list_projects():
            set_project(arg.strip())
            tg_send(chat_id, f"Проект: {arg.strip()}")
        else:
            send_projects(chat_id)
    elif cmd == "model":
        if arg.strip():
            set_model(arg.strip())
            tg_send(chat_id, f"Модель: {arg.strip()}")
        else:
            send_models(chat_id)
    elif cmd == "session":
        if arg.strip() in ("new", "continue"):
            set_session_mode(arg.strip())
            tg_send(chat_id, f"Режим сессий: {arg.strip()}")
        else:
            send_session_menu(chat_id)
    elif cmd == "stop":
        n = kill_task()
        if n:
            tg_send(chat_id,
                    f"⛔ Остановлено задач: {n} — воркеры возьмут "
                    "следующие из очереди.")
        else:
            tg_send(chat_id, "Сейчас ничего не выполняется.")
    elif cmd == "mode":
        actor = kv_get(f"tg_user:{chat_id}") or WEB_ADMIN_USER
        if arg.strip() in ("ask", "code", "say", "plan"):
            us_set(actor, "reply_mode", arg.strip())
            log(f"reply mode -> {arg.strip()} (user {actor})")
            tg_send(chat_id, f"Режим ответа: {arg.strip()}.")
        else:
            send_mode_menu(chat_id)
    elif cmd in ("topic", "topics"):
        if arg.strip().isdigit():
            actor = kv_get(f"tg_user:{chat_id}") or WEB_ADMIN_USER
            proj = current_project()[0] if multi_mode() else None
            tid = int(arg.strip())
            if tid == 0 or db_query(
                    "SELECT 1 FROM topics WHERE id=%s AND project=%s",
                    (tid, proj)):
                us_set(actor, f"tg_topic:{proj}",
                       str(tid) if tid else "")
                tg_send(chat_id,
                        f"Тема: {_tg_topic_label(actor, proj)}")
            else:
                tg_send(chat_id, "Тема не найдена — /topic")
        else:
            send_topic_menu(chat_id)
    elif cmd == "status":
        tg_send(chat_id, status_text())
    else:
        tg_send(chat_id,
                "Команды: /menu, /projects, /topic, /models, "
                "/model <name>, /mode, /status.\n"
                "Или пришли задачу текстом/голосовым.")


def handle_callback(cb: dict) -> None:
    cb_id = cb["id"]
    data = cb.get("data", "")
    action, _, pid = data.partition(":")
    msg = cb.get("message") or {}
    chat_id = (msg.get("chat") or {}).get("id")
    msg_id = msg.get("message_id")
    log(f"callback {data!r} from chat {chat_id}")

    if action == "model":
        set_model(pid)
        tg_api("editMessageText", chat_id=chat_id, message_id=msg_id,
               text=f"Модель переключена на {pid}.",
               reply_markup={"inline_keyboard": []})
        tg_api("answerCallbackQuery", callback_query_id=cb_id,
               text=f"Модель: {pid}")
        return
    if data == "cmd:models":
        tg_api("answerCallbackQuery", callback_query_id=cb_id)
        send_models(chat_id, msg_id)
        return
    if data == "cmd:status":
        tg_api("answerCallbackQuery", callback_query_id=cb_id)
        tg_send(chat_id, status_text())
        return
    if data == "cmd:projects":
        tg_api("answerCallbackQuery", callback_query_id=cb_id)
        send_projects(chat_id, msg_id)
        return
    if data == "cmd:stop":
        n = kill_task()
        if n:
            tg_api("answerCallbackQuery", callback_query_id=cb_id,
                   text="Остановлено")
            tg_send(chat_id,
                    f"⛔ Остановлено задач: {n} — воркеры возьмут "
                    "следующие из очереди.")
        else:
            tg_api("answerCallbackQuery", callback_query_id=cb_id,
                   text="Ничего не выполняется")
        return
    if data == "cmd:mode":
        tg_api("answerCallbackQuery", callback_query_id=cb_id)
        send_mode_menu(chat_id, msg_id)
        return
    if data == "cmd:topic":
        tg_api("answerCallbackQuery", callback_query_id=cb_id)
        send_topic_menu(chat_id, msg_id)
        return
    if action == "topic":
        actor = kv_get(f"tg_user:{chat_id}") or WEB_ADMIN_USER
        proj = current_project()[0] if multi_mode() else None
        if not (pid == "0" or db_query(
                "SELECT 1 FROM topics WHERE id=%s AND project=%s",
                (pid, proj))):
            tg_api("answerCallbackQuery", callback_query_id=cb_id,
                   text="Тема не найдена")
            return
        us_set(actor, f"tg_topic:{proj}", "" if pid == "0" else pid)
        name = _tg_topic_label(actor, proj)
        log(f"tg topic -> {name} (user {actor}, project {proj})")
        tg_api("editMessageText", chat_id=chat_id, message_id=msg_id,
               text=f"Тема: {name} — новые задачи в её колонку.",
               reply_markup={"inline_keyboard": []})
        tg_api("answerCallbackQuery", callback_query_id=cb_id,
               text=f"Тема: {name}")
        return
    if action == "mode":
        if pid not in ("ask", "code", "say", "plan"):
            tg_api("answerCallbackQuery", callback_query_id=cb_id,
                   text="Неизвестный режим")
            return
        actor = kv_get(f"tg_user:{chat_id}") or WEB_ADMIN_USER
        us_set(actor, "reply_mode", pid)
        log(f"reply mode -> {pid} (user {actor})")
        label = {"code": "код", "ask": "вопрос", "plan": "план",
                 "say": "заметка"}.get(pid, pid)
        tg_api("editMessageText", chat_id=chat_id, message_id=msg_id,
               text=f"Режим ответа: {label}.",
               reply_markup={"inline_keyboard": []})
        tg_api("answerCallbackQuery", callback_query_id=cb_id)
        return
    if data == "cmd:session":
        tg_api("answerCallbackQuery", callback_query_id=cb_id)
        send_session_menu(chat_id, msg_id)
        return
    if action == "sess":
        if pid not in ("new", "continue"):
            tg_api("answerCallbackQuery", callback_query_id=cb_id,
                   text="Неизвестный режим")
            return
        set_session_mode(pid)
        tg_api("editMessageText", chat_id=chat_id, message_id=msg_id,
               text=f"Режим сессий: {pid}.",
               reply_markup={"inline_keyboard": []})
        tg_api("answerCallbackQuery", callback_query_id=cb_id)
        return
    if action == "proj":
        if pid not in list_projects():
            tg_api("answerCallbackQuery", callback_query_id=cb_id,
                   text="Проект не найден")
            return
        set_project(pid)
        tg_api("editMessageText", chat_id=chat_id, message_id=msg_id,
               text=f"Проект переключён на {pid}.",
               reply_markup={"inline_keyboard": []})
        tg_api("answerCallbackQuery", callback_query_id=cb_id,
               text=f"Проект: {pid}")
        return
    if action in ("commit", "skip"):
        row = task_row(pid)
        if not row or not row.get("commit_offered"):
            tg_api("answerCallbackQuery", callback_query_id=cb_id,
                   text="Уже обработано")
            return
        db_exec("UPDATE tasks SET commit_offered=0 WHERE stem=%s", (pid,))
        proj = row.get("project")
        cworkdir = (PROJECTS_ROOT / proj) \
            if (proj and PROJECTS_ROOT and (PROJECTS_ROOT / proj).is_dir()) \
            else WORKDIR
        if action == "commit":
            tg_api("answerCallbackQuery", callback_query_id=cb_id,
                   text="Коммичу и пушу…")
            result = do_commit(pid, cworkdir)
            tg_api("editMessageText", chat_id=chat_id, message_id=msg_id,
                   text="✅ Закоммичено и запушено.",
                   reply_markup={"inline_keyboard": []})
            tg_send(chat_id, f"git output:\n{result[-3500:]}")
            log(f"commit accepted for {pid}")
        else:
            tg_api("editMessageText", chat_id=chat_id, message_id=msg_id,
                   text="⏭ Изменения оставлены в репо — следующая задача их увидит.",
                   reply_markup={"inline_keyboard": []})
            tg_api("answerCallbackQuery", callback_query_id=cb_id)
            log(f"commit skipped for {pid}")
        return

    entry = _pop_pending(pid)
    if not entry:
        tg_api("answerCallbackQuery", callback_query_id=cb_id,
               text="Уже обработано или устарело")
        return

    if action in ("ok", "cd", "ask", "pl", "note"):
        rmode = {"cd": "code", "ask": "ask", "pl": "plan",
                 "note": "say"}.get(action)
        name = enqueue_task(entry["text"], chat_id, override_mode=rmode,
                            thread_id=entry.get("thread_id"))
        tag = {"cd": " — режим кода", "ask": " — вопрос",
               "pl": " — план",
               "note": " — заметка, агент не запускается"}.get(action, "")
        tg_api("editMessageText", chat_id=chat_id, message_id=msg_id,
               text=f"{entry['text']}\n\n✅ Задача {name} в очереди{tag}.",
               reply_markup={"inline_keyboard": []})
    else:
        tg_api("editMessageText", chat_id=chat_id, message_id=msg_id,
               text=f"{entry['text']}\n\n❌ Отменено.",
               reply_markup={"inline_keyboard": []})
    tg_api("answerCallbackQuery", callback_query_id=cb_id)


def _tg_allowed(username, user_id, chat_id, actor: str) -> bool:
    """Белый список бота владельца: us:<actor>.telegram.allowed (env-
    фолбэк TELEGRAM_ALLOWED) — @username, user_id или chat_id через
    запятую. ПУСТО → бот молчит для всех.
    Канал/анонимный админ (нет from.id) пропускается только из
    настроенного «дома» telegram.chat_id."""
    raw = uset("telegram.allowed", actor)
    ids = {x.strip().lstrip("@").lower()
           for x in raw.split(",") if x.strip()}
    if not ids:
        return False
    if username and str(username).lstrip("@").lower() in ids:
        return True
    if user_id is not None and str(user_id).lower() in ids:
        return True
    if chat_id is not None and str(chat_id).lower() in ids:
        return True
    if user_id is None:
        cfg = (us_get(actor, "telegram.chat_id") or "").strip()
        return bool(cfg) and str(chat_id) == cfg
    return False


def handle_update(upd: dict, actor: str | None = None) -> None:
    actor = actor or WEB_ADMIN_USER
    _tg_tls.actor = actor
    if cb := upd.get("callback_query"):
        fr = cb.get("from") or {}
        cb_chat = ((cb.get("message") or {}).get("chat") or {}).get("id")
        if not _tg_allowed(fr.get("username"), fr.get("id"),
                           cb_chat, actor):
            log(f"callback ignored: @{fr.get('username') or fr.get('id')} "
                f"not in telegram.allowed of {actor}")
            return
        try:
            handle_callback(cb)
        except Exception as e:
            log(f"callback error: {e}")
        return

    msg = upd.get("message") or upd.get("edited_message") or \
          upd.get("channel_post") or upd.get("edited_channel_post") or {}
    chat_id = (msg.get("chat") or {}).get("id")
    thread_id = msg.get("message_thread_id")
    sender = (msg.get("from") or {}).get("username", "?")
    if (msg.get("from") or {}).get("is_bot"):
        log(f"update from bot @{sender} ignored")
        return
    if not chat_id:
        log(f"update ignored (no chat): {json.dumps(upd)[:200]}")
        return
    if not _tg_allowed(sender, (msg.get("from") or {}).get("id"),
                       chat_id, actor):
        log(f"update from @{sender} chat={chat_id} ignored — "
            f"not in telegram.allowed of {actor}")
        return
    kv_set(f"tg_user:{chat_id}", actor)
    kv_set(f"tg_bot:{chat_id}", _tg_tls.token or TG_TOKEN)
    try:
        if voice := msg.get("voice"):
            log(f"voice from @{sender} chat={chat_id}, {voice.get('duration', '?')}s")
            chain = _stt_chain(actor)
            if not any(_stt_ready(p, actor) for p in chain):
                tg_send(chat_id, "voice received, but no STT provider "
                                 "keys are set")
                return
            if multi_mode() and not current_project()[0]:
                tg_send(chat_id, "Сначала выбери проект: /projects")
                send_projects(chat_id)
                return
            dur = voice.get("duration")
            dur_txt = f" ({dur}с)" if dur else ""
            if chain == ["yandex"]:
                mode_txt = "синхронный" if dur is not None and dur < 28 \
                    else "асинхронный"
            else:
                mode_txt = "+".join(chain)
            res = tg_api("sendMessage", chat_id=chat_id,
                         text=f"📤 Аудио{dur_txt} отправлено на распознавание"
                              f" ({mode_txt} режим), жду…")
            status_msg = res["result"]["message_id"]

            def _st(stext: str) -> None:
                try:
                    tg_api("editMessageText", chat_id=chat_id,
                           message_id=status_msg, text=stext)
                except Exception:
                    pass

            text = transcribe(tg_download(voice["file_id"]),
                              on_status=_st, duration=dur, user=actor)
            pid, entry = _pending_for_chat(chat_id)
            if pid:
                _add_to_pending(chat_id, pid, entry, text)
                return
            pid = str(upd.get("update_id") or int(time.time() * 1000))
            tg_api("editMessageText", chat_id=chat_id,
                   message_id=status_msg,
                   text=_pending_text(
                       {"text": f"Распознано:\n{text}",
                        "project": project_label()}, chat_id),
                   reply_markup=_confirm_keyboard(pid, chat_id))
            _save_pending({"chat_id": chat_id, "text": text,
                           "project": project_label(),
                           "message_id": status_msg,
                           "thread_id": thread_id,
                           "id": pid})
            log(f"pending confirm {pid} -> chat {chat_id}")
        elif text := (msg.get("text") or "").strip():
            log(f"text from @{sender} chat={chat_id}: {text[:100]}")
            if text.startswith("/"):
                handle_command(chat_id, text)
                return
            pid, entry = _pending_for_chat(chat_id)
            if pid:
                _add_to_pending(chat_id, pid, entry, text)
                return
            if multi_mode() and not current_project()[0]:
                tg_send(chat_id, "Сначала выбери проект: /projects")
                send_projects(chat_id)
                return
            pid = str(upd.get("update_id") or int(time.time() * 1000))
            res = tg_api("sendMessage", chat_id=chat_id,
                         text=_pending_text(
                             {"text": text, "project": project_label()},
                             chat_id),
                         reply_markup=_confirm_keyboard(pid, chat_id))
            _save_pending({"chat_id": chat_id, "text": text,
                           "project": project_label(),
                           "message_id": res["result"]["message_id"],
                           "thread_id": thread_id,
                           "id": pid})
            log(f"pending confirm {pid} -> chat {chat_id} (text)")
        else:
            log(f"update from @{sender} chat={chat_id}: unsupported content, skipped")
    except Exception as e:
        log(f"telegram update error: {e}")
        try:
            tg_send(chat_id, f"Error: {e}")
        except Exception:
            pass


def notify_chat(task_stem: str, response_text: str) -> None:
    row = task_row(task_stem)
    chat_id = row.get("chat_id") if row else None
    if not chat_id:
        log(f"no chat mapping for {task_stem} — result not sent to telegram")
        return
    log(f"delivering result of {task_stem} to chat {chat_id}")
    tg_send(chat_id, response_text, token=row.get("bot") or None,
            thread=row.get("thread_id"))


_BOT_COMMANDS = [
    {"command": "menu", "description": "меню бота"},
    {"command": "projects", "description": "выбор проекта"},
    {"command": "topic", "description": "выбор темы проекта"},
    {"command": "models", "description": "выбор модели"},
    {"command": "session", "description": "режим сессий"},
    {"command": "stop", "description": "убить текущую задачу"},
    {"command": "mode", "description": "код или ответ на вопрос"},
    {"command": "status", "description": "статус воркера"},
]


def _bot_secret(token: str) -> str:
    """Secret-token вебхука основного бота: env-секрет или хэш токена."""
    return TG_WEBHOOK_SECRET or hashlib.sha256(
        ("wh:" + token).encode()).hexdigest()[:24]


def _user_secret(token: str) -> str:
    """Secret-token вебхука юзер-бота — ВСЕГДА хэш его токена. Прокси может
    резать путь /bot/<uid>, поэтому маршрутизация идёт по secret_token."""
    return hashlib.sha256(("wh:" + token).encode()).hexdigest()[:24]


def _user_bots() -> dict:
    """{uid: token} — per-user TG-боты из настроек, кроме дубля основного."""
    out = {}
    try:
        users = [WEB_ADMIN_USER] + [r["username"] for r in db_query(
            "SELECT username FROM users")]
    except Exception:
        users = [WEB_ADMIN_USER]
    for u in users:
        tok = us_get(u, "telegram.bot_token")
        if tok and tok != TG_TOKEN:
            out[u] = tok
    return out


def register_bot_webhook(uid: str, token: str) -> bool:
    """setWebhook + setMyCommands для бота юзера на /bot/<uid>."""
    if TG_POLLING:
        try:
            tg_api("setMyCommands", commands=_BOT_COMMANDS, _token=token)
        except Exception as e:
            log(f"setMyCommands for {uid}: {e}")
        return ensure_polling(uid, token)
    if not TG_WEBHOOK_URL:
        log("no TELEGRAM_WEBHOOK_URL — user bot webhooks skipped")
        return False
    try:
        tg_api("setWebhook", url=f"{TG_WEBHOOK_URL.rstrip('/')}/bot/{uid}",
               secret_token=_user_secret(token), _token=token)
        tg_api("setMyCommands", commands=_BOT_COMMANDS, _token=token)
        log(f"user bot webhook registered: {TG_WEBHOOK_URL}/bot/{uid}")
        return True
    except Exception as e:
        log(f"user bot webhook for {uid} failed: {e}")
        return False


# --- long-polling (TELEGRAM_POLLING=1) --------------------------------------
# Воркер в LAN без входящих соединений: вебхуки не нужны, апдейты забираем
# сами через getUpdates. Поток на каждый бот-токен (основной + юзерские).

_POLL_THREADS: dict = {}  # token -> thread


def ensure_polling(uid: str | None, token: str) -> bool:
    """getUpdates-поток для бота, идемпотентно (по токену)."""
    if not token:
        return False
    th = _POLL_THREADS.get(token)
    if th and th.is_alive():
        return True
    th = threading.Thread(target=_poll_loop, args=(token, uid), daemon=True,
                          name=f"tg-poll-{uid or 'main'}")
    th.start()
    _POLL_THREADS[token] = th
    return True


def start_polling() -> None:
    """Старт polling-режима из main(): основной бот + все юзерские."""
    if not TG_POLLING:
        return
    if not TG_TOKEN:
        log("TELEGRAM_POLLING=1, но TELEGRAM_BOT_TOKEN пуст — "
            "polling не стартует")
        return
    ensure_polling(None, TG_TOKEN)
    for uid, tok in _user_bots().items():
        ensure_polling(uid, tok)
    log(f"telegram long-polling active ({len(_POLL_THREADS)} bot(s)); "
        "входящие соединения не нужны")


def _poll_alive(token: str, uid: str | None) -> bool:
    """Поток жив, пока его токен актуален: у юзер-бота настройку могли
    сменить/удалить — тогда поток сам завершается (в течение таймаута
    long-poll). У основного бота токен из env не меняется на лету."""
    if uid is None:
        return token == TG_TOKEN
    try:
        return us_get(uid, "telegram.bot_token") == token
    except Exception:
        return True   # база моргнула — не умираем из-за этого


def _poll_loop(token: str, uid: str | None) -> None:
    who = f"bot of {uid}" if uid else "main bot"
    log(f"telegram polling started ({who})")
    offset = 0
    backoff = 1
    dropped = False
    allowed = ["message", "edited_message", "channel_post",
               "edited_channel_post", "callback_query"]
    while _poll_alive(token, uid):
        try:
            res = tg_api("getUpdates", timeout=25, offset=offset,
                         allowed_updates=allowed, _token=token, _quiet=True)
        except Exception as e:
            es = str(e)
            if "409" in es and not dropped:
                # активный вебхук блокирует getUpdates — снимаем однократно;
                # pending-апдейты не теряются, они придут в getUpdates
                try:
                    tg_api("deleteWebhook", drop_pending_updates=False,
                           _token=token, _quiet=True)
                    dropped = True
                    log(f"polling: webhook снят ({who}) после конфликта 409")
                    continue
                except Exception as e2:
                    log(f"polling deleteWebhook ({who}): {e2}")
            log(f"polling error ({who}): {e}")
            time.sleep(backoff)
            backoff = min(backoff * 2, 30)
            continue
        backoff = 1
        for upd in res.get("result") or []:
            offset = max(offset, (upd.get("update_id") or 0) + 1)
            threading.Thread(target=_handle_ctx, args=(upd, uid, token),
                             daemon=True).start()
    log(f"telegram polling stopped ({who}) — токен сменился/снят")


def register_webhook() -> None:
    if TG_POLLING:
        log("TELEGRAM_POLLING=1 — webhook registration skipped")
        return
    if not (TG_TOKEN and TG_WEBHOOK_URL):
        return
    try:
        params = {"url": TG_WEBHOOK_URL}
        if TG_WEBHOOK_SECRET:
            params["secret_token"] = TG_WEBHOOK_SECRET
        tg_api("setWebhook", **params)
        log(f"telegram webhook registered: {TG_WEBHOOK_URL}")
        info = tg_api("getWebhookInfo").get("result") or {}
        if err := info.get("last_error_message"):
            log(f"telegram webhook last error: {err} "
                f"(pending updates: {info.get('pending_update_count', 0)})")
    except Exception as e:
        log(f"setWebhook failed: {e}")
    for uid, tok in _user_bots().items():
        register_bot_webhook(uid, tok)


def register_commands() -> None:
    """Native telegram Menu button next to the input field."""
    if not TG_TOKEN:
        return
    try:
        tg_api("setMyCommands", commands=_BOT_COMMANDS)
        log("telegram commands registered (menu button)")
    except Exception as e:
        log(f"setMyCommands failed: {e}")


def _git_head() -> str:
    try:
        res = subprocess.run(
            ["git", "-C", str(current_project()[1]), "log", "-1", "--oneline"],
            capture_output=True, text=True, timeout=5,
        )
        return res.stdout.strip() or "n/a"
    except Exception:
        return "n/a"

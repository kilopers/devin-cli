#!/usr/bin/env bash
# devin-task — run Devin CLI non-interactively inside Docker.
#
# Flow: (clone | mounted) repo -> git pull -> read repo instructions ->
#       execute task file -> commit & push.
#
# Configuration (env vars):
#   DEVIN_WORKDIR            Repo directory inside the container (default: /workspace)
#   DEVIN_TASK_FILE          Path to the task .txt file    (default: /task/task.txt)
#   DEVIN_MODEL              Model to use                  (default: swe)
#   DEVIN_PERMISSION_MODE    Permission mode               (default: dangerous)
#   DEVIN_INSTRUCTIONS_FILE  Optional extra instructions file appended to the prompt
#   DEVIN_EXTRA_ARGS         Extra flags appended to the devin invocation
#   GIT_AUTO_COMMIT          "false" -> agent leaves changes uncommitted (default: true)
#   DEVIN_CONTINUE           "true" -> resume the workdir's last session when one exists
#   REPLY_MODE               "ask" -> answer a question about the repo; no edits — enforced by prompt only
#                            "plan" -> explore the repo and produce an implementation plan; no edits (default: code)
#   DEVIN_EXPORT_FILE        If set, devin exports the live transcript here each turn
#   GIT_REPO_URL             If set and WORKDIR is empty — clone instead of requiring a mount
#   GIT_BRANCH               Branch for the clone (optional)
#   GIT_USER_NAME            git user.name for commits  (else uses mounted ~/.gitconfig)
#   GIT_USER_EMAIL           git user.email for commits (else uses mounted ~/.gitconfig)
#   GIT_SSH_COMMAND          Overrides the default ssh command used by git
set -euo pipefail

log()  { printf '\033[1;34m[devin-task]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[devin-task] WARNING:\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31m[devin-task] ERROR:\033[0m %s\n' "$*" >&2; exit 1; }

WORKDIR="${DEVIN_WORKDIR:-/workspace}"
TASK_FILE="${DEVIN_TASK_FILE:-/task/task.txt}"
INSTRUCTIONS_FILE="${DEVIN_INSTRUCTIONS_FILE:-}"
MODEL="${DEVIN_MODEL:-swe}"
PERMISSION_MODE="${DEVIN_PERMISSION_MODE:-dangerous}"
AUTO_COMMIT="${GIT_AUTO_COMMIT:-true}"
CONTINUE="${DEVIN_CONTINUE:-false}"
REPLY_MODE="${REPLY_MODE:-code}"

# --- git setup -------------------------------------------------------------
[ -n "${GIT_USER_NAME:-}" ]  && git config --global user.name  "$GIT_USER_NAME"
[ -n "${GIT_USER_EMAIL:-}" ] && git config --global user.email "$GIT_USER_EMAIL"
# Mounted repos are owned by the host uid — never fail on "dubious ownership".
git config --global --add safe.directory '*'
# Git always connects directly — overrides *_proxy env vars (also for the agent's own git calls).
git config --global http.proxy ''
# Accept new host keys without prompting; don't persist them (ssh dir may be read-only).
export GIT_SSH_COMMAND="${GIT_SSH_COMMAND:-ssh -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile=/dev/null}"

# --- proxy ------------------------------------------------------------------
# Applies to the devin API and telegram bot only. Git always goes direct:
# *_proxy vars are stripped per-command via GIT_DIRECT.
PROXY_URL="${HTTPS_PROXY:-${https_proxy:-}}"
if [ -n "$PROXY_URL" ]; then
    MASKED=$(printf '%s' "$PROXY_URL" | sed -E 's|(://)[^@]*@|\1***@|')
    log "proxy enabled: $MASKED (devin + telegram; git stays direct)"
    printf '{ "version": 1, "auto_update": false, "proxy": { "mode": "manual", "url": "%s" } }\n' \
        "$PROXY_URL" > /root/.config/devin/config.json
fi

GIT_DIRECT=(env -u HTTP_PROXY -u HTTPS_PROXY -u http_proxy -u https_proxy -u NO_PROXY -u no_proxy git)

# --- 1. get the repo -------------------------------------------------------
if [ ! -d "$WORKDIR/.git" ]; then
    if [ "${DEVIN_LOCAL_PROJECT:-}" = "1" ]; then
        # воркер ручается за папку проекта (nogit/ext/workspace):
        # никакого clone/die — работаем как с local project, пустую создаём
        mkdir -p "$WORKDIR"
        warn "$WORKDIR is a local project without .git — no clone, pull or push."
    elif [ -n "${GIT_REPO_URL:-}" ] && { [ ! -d "$WORKDIR" ] || [ -z "$(ls -A "$WORKDIR" 2>/dev/null)" ]; }; then
        log "Cloning $GIT_REPO_URL -> $WORKDIR"
        mkdir -p "$WORKDIR"
        "${GIT_DIRECT[@]}" clone ${GIT_BRANCH:+--branch "$GIT_BRANCH"} "$GIT_REPO_URL" "$WORKDIR"
    elif [ -d "$WORKDIR" ] && [ -n "$(ls -A "$WORKDIR" 2>/dev/null)" ]; then
        warn "$WORKDIR is a local project without .git — no clone, pull or push."
    elif [ ! -f "$TASK_FILE" ] && [ -t 0 ]; then
        warn "No repo and no task file — starting an interactive devin session."
        mkdir -p "$WORKDIR" && cd "$WORKDIR"
        exec devin "$@"
    else
        die "$WORKDIR is not a git repository. Mount one with -v /path/to/repo:$WORKDIR or set GIT_REPO_URL."
    fi
fi
cd "$WORKDIR"

# --- 2. pull latest --------------------------------------------------------
git_pull_locked() {
    # read-only задачи одного проекта идут параллельно и тянут разом —
    # pull сериализуем per-project flock'ом (ждём до 120с; сам файл-лок
    # отпускается сразу по выходе из flock, а не в конце задачи)
    if command -v flock >/dev/null 2>&1; then
        flock -w 120 .git/.pull-flock -c "${GIT_DIRECT[*]} pull --ff-only 2>&1"
    else
        "${GIT_DIRECT[@]}" pull --ff-only 2>&1
    fi
}

clean_stale_git_locks() {
    # убитый/крэшнувший git (watchtower рестартит воркер прямо посреди
    # задачи) оставляет .git/*.lock — иначе любая git-операция падает.
    # Локи старше минуты считаем зависшими, свежие не трогаем.
    [ -d .git ] || return 0
    local lk
    while IFS= read -r lk; do
        rm -f "$lk" && warn "removed stale git lock: $lk"
    done < <(find .git -name '*.lock' -mmin +1 2>/dev/null)
}

if [ ! -d .git ]; then
    log "local project without .git — skipping git pull."
elif git rev-parse --abbrev-ref '@{u}' >/dev/null 2>&1; then
    log "Pulling latest changes (ff-only)"
    clean_stale_git_locks
    pullrc=0
    pullout=$(git_pull_locked) || pullrc=$?
    if [ "$pullrc" -ne 0 ] && printf '%s' "$pullout" | grep -q 'index\.lock'; then
        warn "git pull hit index.lock — cleaning stale locks and retrying once"
        clean_stale_git_locks
        sleep 2
        pullrc=0
        pullout=$(git_pull_locked) || pullrc=$?
    fi
    log "pull: $(printf '%s' "$pullout" | tail -1)"
    [ "$pullrc" -eq 0 ] || die "git pull --ff-only failed: $(printf '%s' "$pullout" | tail -2 | tr '\n' ' '). Fix the checkout and retry."
else
    warn "No upstream configured for the current branch — skipping git pull."
fi
[ -d .git ] && log "HEAD: $(git log -1 --oneline)"

# --- 3. auth check ---------------------------------------------------------
if ! devin auth status >/dev/null 2>&1; then
    warn "Not authenticated. Mount ~/.local/share/devin/credentials.toml or set WINDSURF_API_KEY."
fi

# --- 4. build the prompt ---------------------------------------------------
[ -f "$TASK_FILE" ] || die "Task file not found: $TASK_FILE (mount it with -v /path/task.txt:$TASK_FILE:ro)"
TASK="$(cat "$TASK_FILE")"
[ -n "$(printf '%s' "$TASK" | tr -d '[:space:]')" ] || die "Task file is empty: $TASK_FILE"

EXTRA=""
if [ -n "$INSTRUCTIONS_FILE" ] && [ -f "$INSTRUCTIONS_FILE" ]; then
    EXTRA="$(cat "$INSTRUCTIONS_FILE")"
fi

PROMPT_FILE="$(mktemp /tmp/devin-prompt.XXXXXX)"
if [ "$REPLY_MODE" = "ask" ]; then
cat > "$PROMPT_FILE" <<EOF
You are running autonomously inside a Docker container. No human can answer questions — make reasonable decisions on your own.

The repository at $WORKDIR has already been pulled to the latest upstream commit.

Read the code and repo docs as needed, then answer this question:

<question>
$TASK
</question>
${EXTRA:+
Additional instructions:
<instructions>
$EXTRA
</instructions>
}
Answer concisely. Do NOT modify any files, do NOT run git add/commit/push,
do NOT run tests or builds — only read and answer.
EOF
elif [ "$REPLY_MODE" = "plan" ]; then
cat > "$PROMPT_FILE" <<EOF
You are running autonomously inside a Docker container. No human can answer questions — make reasonable decisions on your own.

The repository at $WORKDIR has already been pulled to the latest upstream commit.

Explore the repository — its own instructions and conventions (AGENTS.md, CLAUDE.md, README.md, whatever exists), the relevant code and its dependencies — then produce a detailed implementation plan for this task:

<task>
$TASK
</task>
${EXTRA:+
Additional instructions:
<instructions>
$EXTRA
</instructions>
}
Output a concrete, step-by-step plan in markdown:
- which files/modules to change and what to change in them (with references to existing functions/patterns);
- schema/dependency/config changes if needed;
- edge cases and risks;
- how to verify the result (tests/linters/build).
Do NOT modify any files, do NOT run git add/commit/push,
do NOT run tests or builds — only read and plan.
EOF
else
cat > "$PROMPT_FILE" <<EOF
You are running autonomously inside a Docker container. No human can answer questions — make reasonable decisions on your own.

The repository at $WORKDIR has already been pulled to the latest upstream commit.

First, read and follow the repository's own instructions and conventions (AGENTS.md, CLAUDE.md, CONTRIBUTING.md, .devin/, .windsurf/, .cursor/rules, README.md — whatever exists).

Then complete this task:

<task>
$TASK
</task>
${EXTRA:+
Additional instructions:
<instructions>
$EXTRA
</instructions>
}
When you are done:
1. Verify your work — run the repo's tests/linters/build if they exist.
EOF
if [ ! -d .git ]; then
cat >> "$PROMPT_FILE" <<EOF
2. This project has NO git repository — do NOT run any git commands at all
   (no init, add, commit or push). Just create and modify the files directly.
EOF
elif [ "$AUTO_COMMIT" = "true" ]; then
cat >> "$PROMPT_FILE" <<EOF
2. Stage ALL changes: git add -A
3. Commit with a clear, conventional message.
4. Push to the current branch's upstream with git push. Do not force-push, do not open a PR.
EOF
else
cat >> "$PROMPT_FILE" <<EOF
2. Do NOT run git add, git commit or git push — leave all changes in the
   working tree. A human will review and commit them via Telegram.
EOF
fi
cat >> "$PROMPT_FILE" <<EOF

Finally, print a short summary of what you did.
EOF
fi
# --- 5. run devin ----------------------------------------------------------
# Sessions are scoped to the working directory: -c resumes the last session
# of THIS project. Only pass it when the project actually has one.
CONTINUE_FLAG=""
if [ "$CONTINUE" = "true" ] \
    && devin list --format json 2>/dev/null | jq -e 'length > 0' >/dev/null 2>&1; then
    CONTINUE_FLAG="--continue"
    log "Continue mode: resuming this project's last session"
fi
log "Running devin (model=$MODEL, permission-mode=$PERMISSION_MODE)"
# Промпт НЕ передаём аргументом (-p "$PROMPT"): он попадает в командную
# строку процесса, виден в ps aux, и агент, чистящий левоверы широкими
# pkill/awk-паттернами по словам из своей же задачи, убивал сам себя
# (exit 137). --prompt-file оставляет в cmdline только путь к файлу.
# shellcheck disable=SC2086
devin --model "$MODEL" \
      --permission-mode "$PERMISSION_MODE" \
      --respect-workspace-trust false \
      $CONTINUE_FLAG \
      ${DEVIN_EXPORT_FILE:+--export "$DEVIN_EXPORT_FILE"} \
      --prompt-file "$PROMPT_FILE" -p ${DEVIN_EXTRA_ARGS:-} "$@"

# --- 6. safety net ---------------------------------------------------------
if [ "$AUTO_COMMIT" != "true" ]; then
    log "GIT_AUTO_COMMIT=false — leaving working tree as the agent left it."
    exit 0
fi
if [ -d .git ]; then
    if [ -n "$(git status --porcelain)" ]; then
        warn "Working tree still has uncommitted changes:"
        git status --short >&2
    fi
    if git rev-parse --abbrev-ref '@{u}' >/dev/null 2>&1 \
        && [ -n "$(git log '@{u}..HEAD' --oneline)" ]; then
        warn "Unpushed commits detected — pushing as a fallback."
        "${GIT_DIRECT[@]}" push || warn "Fallback git push failed — push manually."
    fi
fi

log "Done."

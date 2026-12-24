// Настройки конкретного проекта — шестерёнка в селекте проектов.
// Пустая модель/режим = наследовать из настроек юзера;
// автокоммит по умолчанию ВЫКЛ.
import { useEffect, useState } from "react";
import {
  Dialog, DialogTitle, DialogContent, DialogActions, Button,
  Stack, Typography, TextField, MenuItem, Alert, Box,
  FormControlLabel, Checkbox, Tooltip,
} from "@mui/material";
import { apiJson as get, post } from "./api.js";

export default function ProjectSettings({ project, onClose, toast,
                                          onDeleted, onPreview, nogit }) {
  const [model, setModel] = useState("");
  const [agent, setAgent] = useState("");   // движок проекта: devin/claude
  const [agents, setAgents] = useState([]); // настроенные из /api/agents
  const [askDel, setAskDel] = useState(false);
  const [mode, setMode] = useState("");
  const [autoCommit, setAutoCommit] = useState(false);
  const [nogitFlag, setNogitFlag] = useState(false);  // липкий «без git»
  const [fast, setFast] = useState("");
  const [mainBranch, setMainBranch] = useState("");
  const [branches, setBranches] = useState([]);
  const [models, setModels] = useState([]);
  const [busy, setBusy] = useState(false);
  const [mcp, setMcp] = useState("");
  const [icon, setIcon] = useState("");
  const [color, setColor] = useState("");
  const [url, setUrl] = useState("");
  const [title, setTitle] = useState("");
  const [dir, setDir] = useState("");       // кастомная папка (pj:<p>.dir)
  const [savedDir, setSavedDir] = useState("");  // сохранённая — для диалога удаления
  const [effDir, setEffDir] = useState(""); // эффективная (для подсказки)

  useEffect(() => {
    if (!project) return;
    get("/api/project/settings?project=" + encodeURIComponent(project))
      .then(j => { setModel(j.model || ""); setMode(j.reply_mode || "");
                   setAgent(j.agent || "");
                   setAutoCommit(j.auto_commit === "1");
                   setNogitFlag(j.nogit === "1");
                   setFast(j.fast || "");
                   setMainBranch(j.main_branch || "");
                   setMcp(j.mcp || ""); setIcon(j.icon || "");
                   setColor(j.color || ""); setUrl(j.url || "");
                   setTitle(j.title || "");
                   setDir(j.dir || ""); setSavedDir(j.dir || "");
                   setEffDir(j.eff_dir || ""); });
    get("/api/agents").then(j =>
      setAgents((j.agents || []).filter(a => a.configured)))
      .catch(() => {});
    get("/api/branches?project=" + encodeURIComponent(project))
      .then(j => setBranches((j.branches || []).map(b => b.name)));
  }, [project]);

  // каталог моделей — выбранного движка (пусто = движок по умолчанию)
  useEffect(() => {
    if (!project) return;
    get("/api/models" + (agent ? "?agent=" + agent : ""))
      .then(j => setModels(j.models || [])).catch(() => {});
  }, [project, agent]);

  const save = async () => {
    setBusy(true);
    const j = await post("/api/project/settings", {
      project, model, agent, reply_mode: mode,
      auto_commit: autoCommit ? "1" : "0", fast,
      nogit: nogitFlag ? "1" : "",
      main_branch: mainBranch.trim(), mcp: mcp.trim(),
      icon: icon.trim(), color: color.trim(), url: url.trim(),
      title: title.trim(), dir: dir.trim() });
    setBusy(false);
    if (j.ok) {
      toast?.(j.warn ? "Сохранено. Внимание: " + j.warn
                     : "Настройки проекта сохранены");
      onClose(true);
    } else toast?.("Не сохранено: " + (j.error || "?"));
  };

  const del = async () => {
    setBusy(true);
    try {
      const j = await post("/api/project/delete", { project });
      setBusy(false); setAskDel(false);
      if (j.ok) { toast?.("Проект удалён"); onDeleted?.(); onClose(); }
      else toast?.("Ошибка: " + (j.error || "?"));
    } catch (e) { setBusy(false); toast?.("Сеть: " + e); }
  };

  return (
    <Dialog open={!!project} onClose={onClose} fullWidth maxWidth="xs">
      <DialogTitle>Настройки: {project}</DialogTitle>
      <DialogContent>
        <Typography variant="caption" color="text.secondary">
          Пустые значения наследуются из настроек аккаунта.
        </Typography>
        <Stack spacing={2} sx={{ mt: 1.5 }}>
          {agents.length > 0 &&
            <TextField select label="Агент" size="small" fullWidth
                       value={agent}
                       onChange={e => { setAgent(e.target.value);
                                        setModel(""); }}
                       helperText="движок задач проекта; модели — по нему">
              <MenuItem value="">— по умолчанию —</MenuItem>
              {agents.map(a => (
                <MenuItem key={a.key} value={a.key}>
                  {a.key === "claude" ? "🟣 " : "🔷 "}{a.label}
                </MenuItem>))}
            </TextField>}
          <TextField select label="Модель" size="small" fullWidth
                     value={model}
                     onChange={e => setModel(e.target.value)}
                     helperText="пусто — модель из настроек">
            <MenuItem value="">— по умолчанию —</MenuItem>
            {models.map(m => (
              <MenuItem key={m.id} value={m.id}>{m.id}</MenuItem>))}
          </TextField>
          <TextField select label="Режим ответа" size="small" fullWidth
                     value={mode}
                     onChange={e => setMode(e.target.value)}
                     helperText="пусто — режим из настроек">
            <MenuItem value="">— по умолчанию —</MenuItem>
            <MenuItem value="code">🛠 код</MenuItem>
            <MenuItem value="ask">💬 вопрос</MenuItem>
            <MenuItem value="plan">📋 план</MenuItem>
          </TextField>
          {!nogit &&
          <FormControlLabel
            control={<Checkbox checked={autoCommit}
                     onChange={e => setAutoCommit(e.target.checked)} />}
            label="Автокоммит + push после задачи" />}
          <Tooltip title="закрепляет проект безгитовым: изменения, ветки, CI, вебхуки и автокоммит скрываются, git-запросы не выполняются — даже если внутри папки появится .git (скопированный репозиторий). Папка без .git считается безгитовой и без флага"
                   placement="top">
            <FormControlLabel
              control={<Checkbox checked={nogitFlag}
                       onChange={e => setNogitFlag(e.target.checked)} />}
              label="🚫 Проект без git — не следить за изменениями" />
          </Tooltip>
          <TextField select label="Быстрый режим" size="small" fullWidth
                     value={fast}
                     onChange={e => setFast(e.target.value)}
                     helperText="голосовая задача без подтверждения; дефолт для всех колонок — у темы свой">
            <MenuItem value="">— обычный —</MenuItem>
            <MenuItem value="1">⚡ быстрый</MenuItem>
          </TextField>
          <TextField select label="Рабочая ветка" size="small" fullWidth
                     value={mainBranch}
                     onChange={e => setMainBranch(e.target.value)}
                     helperText="куда сливать ветки кнопкой в «Ветки» — пусто: main/master">
            <MenuItem value="">— по умолчанию —</MenuItem>
            {mainBranch && !branches.includes(mainBranch) &&
              <MenuItem value={mainBranch}>{mainBranch}</MenuItem>}
            {branches.map(b => (
              <MenuItem key={b} value={b}>{b}</MenuItem>))}
          </TextField>
          <TextField label="Название проекта" size="small" fullWidth
                     value={title}
                     onChange={e => setTitle(e.target.value)}
                     helperText="показываемое имя — пусто = имя папки" />
          <TextField label="Папка проекта" size="small" fullWidth
                     value={dir}
                     onChange={e => setDir(e.target.value)}
                     helperText={"работа задач идёт в этом каталоге вместо " +
                                 "умолчального; пусто — стандартная папка в /projects" +
                                 (effDir ? "; сейчас: " + effDir : "")}
                     placeholder="/projects/my-custom" />
          <TextField label="Ссылка проекта" size="small" fullWidth
                     value={url}
                     onChange={e => setUrl(e.target.value)}
                     helperText="кнопка «Проверить» в баре ветки — открывает в новой вкладке; пусто — не показывается"
                     placeholder="https://…" />
          <TextField label="Иконка проекта" size="small" fullWidth
                     value={icon}
                     onChange={e => setIcon(e.target.value)}
                     helperText="эмодзи или URL картинки — показывается в шапке рядом с логотипом; пусто — без иконки"
                     placeholder="🚀 или https://…/icon.png" />
          <Box sx={{ display: "flex", gap: 1.2,
                     alignItems: "flex-start" }}>
            <Tooltip title="выбрать цвет">
              <input type="color"
                     value={/^#[0-9a-fA-F]{6}$/.test(color)
                            ? color : "#5e6ad2"}
                     onChange={e => { setColor(e.target.value);
                                      onPreview?.(e.target.value); }}
                     style={{ width: 44, height: 38, marginTop: 1,
                              border: "1px solid rgba(0,0,0,.23)",
                              borderRadius: 8, padding: 2,
                              background: "none", cursor: "pointer" }} />
            </Tooltip>
            <TextField label="Цвет проекта" size="small" fullWidth
                       value={color}
                       onChange={e => { setColor(e.target.value);
                                        onPreview?.(e.target.value); }}
                       helperText="любой CSS-цвет — #rrggbb, rgb(), hsl(); шапка красится сразу (превью); пусто — цвет пространства"
                       placeholder="#5e6ad2" />
          </Box>
          <TextField label="MCP серверы проекта" size="small" fullWidth
                     multiline minRows={2} maxRows={8}
                     value={mcp}
                     onChange={e => setMcp(e.target.value)}
                     helperText='JSON-объект name → def (как mcpServers); применяются только к задачам этого проекта'
                     InputProps={{ sx: { fontFamily: "monospace" } }}
                     placeholder='{"my-db": {"command": "mcp-server", "args": ["--db", "x"]}}' />
        </Stack>
      </DialogContent>
      <DialogActions>
        {project !== "devin-cli" && (
          <Button color="error" disabled={busy}
                  onClick={() => setAskDel(true)}
                  sx={{ mr: "auto", textTransform: "none" }}>
            Удалить</Button>)}
        <Button onClick={onClose}>Отмена</Button>
        <Button variant="contained" onClick={save} disabled={busy}>
          Сохранить</Button>
      </DialogActions>
      <Dialog open={askDel} onClose={() => setAskDel(false)}>
        <DialogTitle>Удалить «{project}»?</DialogTitle>
        <DialogContent>
          <Typography variant="body2">
            {savedDir
              ? <>Проект использует кастомную папку <b>{savedDir}</b> — она
                  <b> останется на диске</b>, удалятся только записи в
                  базе (настройки, привязки инструкций, права).</>
              : <>Будет удалена папка проекта на сервере и его записи в
                  базе (настройки, привязки инструкций, права).</>}
            {" "}Репозиторий на GitHub не трогаем. Действие необратимо.
          </Typography>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setAskDel(false)}>Отмена</Button>
          <Button color="error" variant="contained" disabled={busy}
                  onClick={del}>
            Удалить</Button>
        </DialogActions>
      </Dialog>
    </Dialog>
  );
}

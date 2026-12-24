// «🐳 Сервисы» — статус и логи docker-compose сервисов проекта на хосте.
// Кнопка в баре ветки: «🐳 3/5» — запущено/всего; диалог — строки
// сервисов с точкой статуса, раскрытие строки — хвост логов контейнера
// (GET /api/compose/logs). Данные статуса приходят пропами — их опрашивает
// родитель (webui.jsx) раз в 30с; логи компонент тянет сам при раскрытии.
import { useState } from "react";
import {
  Box, Button, CircularProgress, Collapse, Dialog, DialogActions,
  DialogContent, DialogTitle, IconButton, Tooltip, Typography,
} from "@mui/material";
import CloseIcon from "@mui/icons-material/Close";
import RefreshIcon from "@mui/icons-material/Refresh";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import ExpandLessIcon from "@mui/icons-material/ExpandLess";
import { apiJson } from "./api.js";

const STATE_UI = {
  running: { color: "#2e7d32", label: "запущен" },
  exited:  { color: "#9aa0a6", label: "остановлен" },
  dead:    { color: "#c62828", label: "мёртв" },
  created: { color: "#e6a23c", label: "создан" },
  paused:  { color: "#e6a23c", label: "на паузе" },
  restarting: { color: "#e6a23c", label: "перезапуск" },
  absent:  { color: "#9aa0a6", label: "не развёрнут" },
  unknown: { color: "#e6a23c", label: "неизвестно" },
};

function stateUi(s) {
  return STATE_UI[s] || { color: "#9aa0a6", label: s || "?" };
}

function ServiceRow({ project, svc }) {
  const [open, setOpen] = useState(false);
  const [logs, setLogs] = useState(null);   // null=не грузили, ""=пусто
  const [busy, setBusy] = useState(false);
  const ui = stateUi(svc.state);

  const loadLogs = async () => {
    setBusy(true);
    try {
      const d = await apiJson("/api/compose/logs?project=" +
        encodeURIComponent(project) + "&service=" +
        encodeURIComponent(svc.name) + "&tail=15");
      setLogs(d.ok || d.logs != null ? (d.logs || "(пусто)")
                                     : "ошибка: " + (d.error || "?"));
    } catch (e) {
      setLogs("сеть: " + e);
    }
    setBusy(false);
  };
  const toggle = () => {
    const next = !open;
    setOpen(next);
    if (next && logs == null && svc.container) loadLogs();
  };

  return (
    <Box sx={{ borderBottom: "1px solid", borderColor: "divider" }}>
      <Box onClick={svc.container ? toggle : undefined}
           sx={{ display: "flex", alignItems: "center", gap: 1,
                 px: 1.5, py: 0.8,
                 cursor: svc.container ? "pointer" : "default",
                 "&:hover": svc.container
                   ? { bgcolor: "action.hover" } : {} }}>
        <Box sx={{ width: 9, height: 9, borderRadius: "50%",
                   bgcolor: ui.color, flexShrink: 0 }} />
        <Typography sx={{ fontSize: 13, fontWeight: 600 }}>
          {svc.name}
          {svc.extra &&
            <Typography component="span" variant="caption"
                        sx={{ ml: 0.7, opacity: 0.5 }}>
              (нет в yaml)
            </Typography>}
        </Typography>
        <Typography variant="caption" sx={{ opacity: 0.65 }}>
          {ui.label}
        </Typography>
        <Typography variant="caption" noWrap
                    sx={{ flex: 1, minWidth: 0, opacity: 0.45,
                          fontFamily: "ui-monospace, Menlo, monospace",
                          fontSize: 10.5 }}>
          {svc.image}
        </Typography>
        {svc.ports &&
          <Tooltip title={"открытые порты" +
                          (svc.ports.includes("→")
                            ? ": хост→контейнер" : "")} placement="left">
            <Typography variant="caption" noWrap
                        sx={{ flexShrink: 0, opacity: 0.75,
                              fontFamily: "ui-monospace, Menlo, monospace",
                              fontSize: 11, textAlign: "right",
                              bgcolor: "action.hover", borderRadius: 0.8,
                              px: 0.6, py: 0.1 }}>
              {svc.ports}
            </Typography>
          </Tooltip>}
        {svc.container &&
          (open
            ? <ExpandLessIcon sx={{ fontSize: 16, opacity: 0.5 }} />
            : <ExpandMoreIcon sx={{ fontSize: 16, opacity: 0.5 }} />)}
      </Box>
      <Collapse in={open}>
        <Box sx={{ px: 1.5, pb: 1 }}>
          <Box sx={{ display: "flex", alignItems: "center", gap: 0.5 }}>
            <Typography variant="caption"
                        sx={{ fontFamily: "ui-monospace, Menlo, monospace",
                              opacity: 0.5, flex: 1 }}>
              {svc.container}
            </Typography>
            <Tooltip title="обновить логи">
              <span>
              <IconButton size="small" disabled={busy}
                          onClick={loadLogs} sx={{ p: 0.3 }}>
                {busy ? <CircularProgress size={12} />
                      : <RefreshIcon sx={{ fontSize: 14 }} />}
              </IconButton>
              </span>
            </Tooltip>
          </Box>
          <Box component="pre" sx={{ m: 0, mt: 0.5, p: 1, fontSize: 11,
               fontFamily: "ui-monospace, Menlo, monospace",
               bgcolor: "action.hover", borderRadius: 1,
               whiteSpace: "pre-wrap", wordBreak: "break-word",
               maxHeight: "30vh", overflow: "auto" }}>
            {busy && logs == null ? "загружаю…" : (logs ?? "")}
          </Box>
        </Box>
      </Collapse>
    </Box>
  );
}

export default function ComposeBtn({ project, services, composeProject,
                                      host, onRefresh }) {
  const [open, setOpen] = useState(false);
  if (!services || !services.length) return null;
  const running = services.filter(s => s.state === "running").length;
  return (
    <>
      <Tooltip title={host === false
               ? "compose-сервисы: нет доступа к хосту по ssh"
               : "сервисы docker-compose на хосте" +
                 (composeProject ? " — проект «" + composeProject + "»"
                                 : "")}>
        <Button size="small" variant="outlined" color="secondary"
                onClick={() => { setOpen(true); onRefresh && onRefresh(); }}
                sx={{ fontSize: { xs: 10, md: 11 },
                      px: { xs: 0.8, md: 1.5 }, py: 0,
                      height: { xs: 22, md: 24 },
                      whiteSpace: "nowrap", minWidth: 0 }}>
          🐳 {running}/{services.length}</Button>
      </Tooltip>
      <Dialog open={open} onClose={() => setOpen(false)}
              maxWidth="sm" fullWidth>
        <DialogTitle sx={{ fontSize: 14, py: 1.2,
                           display: "flex", alignItems: "center" }}>
          🐳 Сервисы{composeProject ? " — " + composeProject : ""}
          <Box sx={{ flex: 1 }} />
          <Tooltip title="обновить статусы">
            <IconButton size="small"
                        onClick={() => onRefresh && onRefresh()}>
              <RefreshIcon fontSize="small" />
            </IconButton>
          </Tooltip>
          <IconButton size="small" onClick={() => setOpen(false)}>
            <CloseIcon fontSize="small" />
          </IconButton>
        </DialogTitle>
        <DialogContent sx={{ p: 0 }}>
          {host === false &&
            <Typography variant="caption" sx={{ px: 2, py: 1,
                                                display: "block",
                                                color: "warning.main" }}>
              нет доступа к хосту по ssh — статусы неизвестны
            </Typography>}
          {services.map(s =>
            <ServiceRow key={s.name} project={project} svc={s} />)}
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setOpen(false)}>Закрыть</Button>
        </DialogActions>
      </Dialog>
    </>
  );
}

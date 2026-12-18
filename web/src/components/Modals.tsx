import { useState } from "react";
import { KeyRound, Lock, Plus, Save, X } from "lucide-react";
import { apiFetch, setStoredToken } from "../api";
import type { Language, WorkbenchConfig, WorkbenchSnapshot } from "../types";
import { t } from "../i18n";

export function SettingsModal({
  open,
  lang,
  config,
  onClose,
  onSaved,
}: {
  open: boolean;
  lang: Language;
  config: WorkbenchConfig;
  onClose: () => void;
  onSaved: (cfg: WorkbenchConfig) => void;
}) {
  const [draft, setDraft] = useState<WorkbenchConfig>(config);
  const [modelInput, setModelInput] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [okMsg, setOkMsg] = useState("");

  if (!open) return null;

  function addFavorite() {
    const clean = modelInput.trim();
    setModelInput("");
    if (!clean || draft.default_models.includes(clean)) return;
    setDraft({ ...draft, default_models: [...draft.default_models, clean] });
  }

  async function handleSave() {
    setSaving(true);
    setError("");
    setOkMsg("");
    const res = await apiFetch<WorkbenchConfig>("/api/config", {
      method: "PUT",
      body: draft,
    });
    setSaving(false);
    if (!res.ok) {
      setError(res.error || "Could not save configuration.");
      return;
    }
    setOkMsg(t(lang, "savedOk"));
    onSaved(res.data);
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4 backdrop-blur-[1px]"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
    >
      <div
        className="w-full max-w-lg rounded-2xl border border-border bg-surface p-5 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-2 border-b border-border pb-3">
          <div>
            <h2 className="text-sm font-semibold text-ink">{t(lang, "settingsTitle")}</h2>
            <p className="mt-0.5 text-xs text-ink-muted">{t(lang, "settingsDesc")}</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-border p-1 text-ink-muted hover:text-ink"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-4 space-y-3.5 text-xs">
          <div className="grid grid-cols-2 gap-3">
            <label className="flex flex-col gap-1 text-ink-muted">
              <span>{t(lang, "runnerLabel")}</span>
              <select
                value={draft.default_agent}
                onChange={(e) =>
                  setDraft({
                    ...draft,
                    default_agent: e.target.value as WorkbenchConfig["default_agent"],
                  })
                }
                className="rounded-lg border border-border bg-canvas px-3 py-2 text-ink"
              >
                <option value="codex">Codex CLI</option>
                <option value="claude">Claude CLI</option>
                <option value="api">Direct API</option>
              </select>
            </label>
            <label className="flex flex-col gap-1 text-ink-muted">
              <span>{t(lang, "providerLabel")}</span>
              <select
                value={draft.default_provider}
                onChange={(e) =>
                  setDraft({
                    ...draft,
                    default_provider: e.target.value as WorkbenchConfig["default_provider"],
                  })
                }
                className="rounded-lg border border-border bg-canvas px-3 py-2 text-ink"
              >
                <option value="">{t(lang, "providerAuto")}</option>
                <option value="openai">OpenAI</option>
                <option value="anthropic">Anthropic</option>
                <option value="gemini">Gemini</option>
                <option value="openai-compat">OpenAI-Compatible</option>
              </select>
            </label>
          </div>

          <div className="space-y-1.5">
            <span className="text-ink-muted">{t(lang, "favoriteModels")}</span>
            <div className="flex gap-2">
              <input
                type="text"
                value={modelInput}
                onChange={(e) => setModelInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") {
                    e.preventDefault();
                    addFavorite();
                  }
                }}
                placeholder="gpt-5.4 / anthropic:claude-sonnet-4-5"
                className="flex-1 rounded-lg border border-border bg-canvas px-3 py-1.5 font-mono text-ink"
              />
              <button
                type="button"
                onClick={addFavorite}
                className="inline-flex items-center gap-1 rounded-lg border border-border bg-surface-2 px-3 py-1.5 font-medium text-ink"
              >
                <Plus className="h-3.5 w-3.5" />
                {t(lang, "addModelBtn")}
              </button>
            </div>
            <div className="flex flex-wrap gap-1.5 pt-1">
              {draft.default_models.map((m) => (
                <span
                  key={m}
                  className="inline-flex items-center gap-1 rounded-md border border-border bg-surface-2 px-2 py-0.5 font-mono text-[11px] text-ink"
                >
                  {m}
                  <button
                    type="button"
                    onClick={() =>
                      setDraft({
                        ...draft,
                        default_models: draft.default_models.filter((x) => x !== m),
                      })
                    }
                    className="text-ink-subtle hover:text-bad"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              ))}
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <label className="flex flex-col gap-1 text-ink-muted">
              <span>{t(lang, "judgeModelLabel")}</span>
              <input
                type="text"
                value={draft.default_judge_model}
                onChange={(e) => setDraft({ ...draft, default_judge_model: e.target.value })}
                placeholder="gpt-5.4"
                className="rounded-lg border border-border bg-canvas px-3 py-1.5 font-mono text-ink"
              />
            </label>
            <label className="flex flex-col gap-1 text-ink-muted">
              <span>{t(lang, "generatorModelLabel")}</span>
              <input
                type="text"
                value={draft.default_generator_model}
                onChange={(e) => setDraft({ ...draft, default_generator_model: e.target.value })}
                placeholder="gpt-5.4"
                className="rounded-lg border border-border bg-canvas px-3 py-1.5 font-mono text-ink"
              />
            </label>
          </div>

          <label className="flex flex-col gap-1 text-ink-muted">
            <span>{t(lang, "baseUrlLabel")}</span>
            <input
              type="text"
              value={draft.default_base_url}
              onChange={(e) => setDraft({ ...draft, default_base_url: e.target.value })}
              placeholder="https://api.example.com/v1"
              className="rounded-lg border border-border bg-canvas px-3 py-1.5 font-mono text-ink"
            />
          </label>

          <div className="grid grid-cols-3 gap-3">
            <label className="flex flex-col gap-1 text-ink-muted">
              <span>{t(lang, "repeatsLabel")}</span>
              <input
                type="number"
                min={1}
                max={5}
                value={draft.default_runs}
                onChange={(e) =>
                  setDraft({ ...draft, default_runs: Math.max(1, Math.min(5, Number(e.target.value) || 1)) })
                }
                className="rounded-lg border border-border bg-canvas px-2.5 py-1.5 font-mono text-ink"
              />
            </label>
            <label className="flex flex-col gap-1 text-ink-muted">
              <span>{t(lang, "retriesLabel")}</span>
              <input
                type="number"
                min={0}
                max={5}
                value={draft.default_retries}
                onChange={(e) =>
                  setDraft({ ...draft, default_retries: Math.max(0, Math.min(5, Number(e.target.value) || 0)) })
                }
                className="rounded-lg border border-border bg-canvas px-2.5 py-1.5 font-mono text-ink"
              />
            </label>
            <label className="flex flex-col gap-1 text-ink-muted">
              <span>Language</span>
              <select
                value={draft.language}
                onChange={(e) => setDraft({ ...draft, language: e.target.value as Language })}
                className="rounded-lg border border-border bg-canvas px-2.5 py-1.5 text-ink"
              >
                <option value="zh">中文</option>
                <option value="en">English</option>
              </select>
            </label>
          </div>

          {error && (
            <div className="rounded-lg border border-bad/30 bg-bad-soft px-3 py-2 text-bad">
              {error}
            </div>
          )}
          {okMsg && (
            <div className="rounded-lg border border-good/30 bg-good-soft px-3 py-2 text-good">
              {okMsg}
            </div>
          )}
        </div>

        <div className="mt-5 flex justify-end gap-2 border-t border-border pt-3">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-border px-3.5 py-2 text-xs font-medium text-ink-muted hover:text-ink"
          >
            {t(lang, "close")}
          </button>
          <button
            type="button"
            disabled={saving}
            onClick={handleSave}
            className="inline-flex items-center gap-1.5 rounded-lg bg-ink px-4 py-2 text-xs font-semibold text-surface hover:opacity-90 disabled:opacity-45"
          >
            <Save className="h-3.5 w-3.5" />
            {t(lang, "saveSettings")}
          </button>
        </div>
      </div>
    </div>
  );
}

export function LanUnlockModal({
  open,
  lang,
  onClose,
  onUnlocked,
}: {
  open: boolean;
  lang: Language;
  onClose: () => void;
  onUnlocked: (payload: { config: WorkbenchConfig; snapshot: WorkbenchSnapshot }) => void;
}) {
  const [token, setToken] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  if (!open) return null;

  async function verify() {
    const clean = token.trim();
    if (!clean) return;
    setBusy(true);
    setError("");
    const res = await apiFetch<{
      authorized: boolean;
      config: WorkbenchConfig;
      snapshot: WorkbenchSnapshot;
    }>("/api/auth/verify", { method: "POST", body: { token: clean }, token: "" });
    setBusy(false);
    if (!res.ok || !res.data.authorized) {
      setError(res.error || "Invalid operator token.");
      return;
    }
    setStoredToken(clean);
    onUnlocked({ config: res.data.config, snapshot: res.data.snapshot });
    onClose();
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4 backdrop-blur-[1px]"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
    >
      <div
        className="w-full max-w-md rounded-2xl border border-border bg-surface p-5 shadow-2xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-2">
            <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-warn-soft text-warn">
              <Lock className="h-4 w-4" />
            </span>
            <h2 className="text-sm font-semibold text-ink">{t(lang, "lanLockedTitle")}</h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-border p-1 text-ink-muted hover:text-ink"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <p className="mt-3 text-xs leading-relaxed text-ink-muted">{t(lang, "lanLockedDesc")}</p>

        <div className="mt-4 space-y-2.5">
          <input
            type="password"
            value={token}
            onChange={(e) => setToken(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") void verify();
            }}
            placeholder={t(lang, "tokenPlaceholder")}
            className="w-full rounded-xl border border-border bg-canvas px-3 py-2.5 font-mono text-xs text-ink"
          />
          {error && (
            <div className="rounded-lg border border-bad/30 bg-bad-soft px-3 py-2 text-xs text-bad">
              {error}
            </div>
          )}
          <button
            type="button"
            disabled={busy || !token.trim()}
            onClick={verify}
            className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg bg-ink py-2.5 text-xs font-semibold text-surface hover:opacity-90 disabled:opacity-40"
          >
            <KeyRound className="h-3.5 w-3.5" />
            {t(lang, "verifyTokenBtn")}
          </button>
        </div>
      </div>
    </div>
  );
}

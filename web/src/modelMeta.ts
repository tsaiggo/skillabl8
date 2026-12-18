export interface ModelMeta {
  providerId: string;
  provider: string;
  tier: string | null;
  snapshot: string | null;
  badge: string;
}

const PROVIDER_LABELS: Record<string, string> = {
  openai: "OpenAI",
  anthropic: "Anthropic",
  google: "Google",
  deepseek: "DeepSeek",
  qwen: "Qwen",
  meta: "Meta",
  xai: "xAI",
  mistral: "Mistral",
  atlas: "Atlas",
  orion: "Orion",
  other: "Other",
};

const PROVIDER_ORDER = [
  "anthropic",
  "openai",
  "google",
  "deepseek",
  "qwen",
  "xai",
  "mistral",
  "meta",
  "atlas",
  "orion",
  "other",
];

export const PROVIDER_QUICK_MODELS: Array<{
  providerId: string;
  provider: string;
  models: string[];
}> = [
  {
    providerId: "openai",
    provider: "OpenAI",
    models: ["gpt-5.4", "gpt-5.4-mini", "o3"],
  },
  {
    providerId: "anthropic",
    provider: "Anthropic",
    models: [
      "anthropic:claude-opus-4-5",
      "anthropic:claude-sonnet-4-5",
      "anthropic:claude-haiku-4-5",
    ],
  },
  {
    providerId: "google",
    provider: "Google",
    models: ["gemini:gemini-2.5-pro", "gemini:gemini-2.5-flash"],
  },
  {
    providerId: "deepseek",
    provider: "DeepSeek & Qwen",
    models: ["deepseek-r1", "deepseek-chat", "qwen3-coder"],
  },
];

export function describeModel(raw: string): ModelMeta {
  const lower = raw.toLowerCase();
  const hasPrefix = lower.includes(":");
  const prefix = hasPrefix ? lower.split(":")[0] : "";
  const clean = hasPrefix ? lower.split(":").slice(1).join(":") : lower;

  let providerId = "other";
  if (prefix === "anthropic" || clean.includes("claude")) providerId = "anthropic";
  else if (
    prefix === "openai" ||
    clean.startsWith("gpt-") ||
    /^o[134](-|$)/.test(clean) ||
    clean.includes("codex")
  )
    providerId = "openai";
  else if (prefix === "gemini" || prefix === "google" || clean.includes("gemini"))
    providerId = "google";
  else if (prefix === "deepseek" || clean.includes("deepseek")) providerId = "deepseek";
  else if (prefix === "qwen" || clean.includes("qwen")) providerId = "qwen";
  else if (prefix === "xai" || clean.includes("grok")) providerId = "xai";
  else if (prefix === "mistral" || clean.includes("mistral") || clean.includes("codestral"))
    providerId = "mistral";
  else if (prefix === "meta" || clean.includes("llama")) providerId = "meta";
  else if (clean.startsWith("atlas-")) providerId = "atlas";
  else if (clean.startsWith("orion-")) providerId = "orion";
  else if (prefix) providerId = prefix;

  const provider =
    PROVIDER_LABELS[providerId] ??
    (providerId ? providerId[0].toUpperCase() + providerId.slice(1) : "Other");

  let tier: string | null = null;
  if (
    clean.includes("mini") ||
    clean.includes("haiku") ||
    clean.includes("flash") ||
    clean.includes("nano")
  ) {
    tier = "Mini";
  } else if (
    clean.includes("opus") ||
    clean.includes("pro") ||
    clean.includes("v2") ||
    clean.startsWith("gpt-5") ||
    clean.includes("o3") ||
    clean.includes("r1")
  ) {
    tier = "Frontier";
  } else if (clean.includes("sonnet") || clean.includes("v1") || clean.startsWith("gpt-4")) {
    tier = "Standard";
  }

  let snapshot: string | null = null;
  const isoDate = raw.match(/(20\d{2}-\d{2}-\d{2})/);
  const compactDate = raw.match(/(20\d{2})(\d{2})(\d{2})/);
  if (isoDate) snapshot = isoDate[1].slice(0, 7);
  else if (compactDate) snapshot = `${compactDate[1]}-${compactDate[2]}`;

  const parts = [provider];
  if (tier) parts.push(tier);
  if (snapshot) parts.push(snapshot);
  return {
    providerId,
    provider,
    tier,
    snapshot,
    badge: parts.join(" · "),
  };
}

export interface ProviderGroup {
  providerId: string;
  provider: string;
  models: string[];
}

export function groupModelsByProvider(models: string[]): ProviderGroup[] {
  const byId = new Map<string, ProviderGroup>();
  for (const m of models) {
    const meta = describeModel(m);
    const existing = byId.get(meta.providerId);
    if (existing) {
      existing.models.push(m);
    } else {
      byId.set(meta.providerId, {
        providerId: meta.providerId,
        provider: meta.provider,
        models: [m],
      });
    }
  }
  return Array.from(byId.values()).sort((a, b) => {
    const ia = PROVIDER_ORDER.indexOf(a.providerId);
    const ib = PROVIDER_ORDER.indexOf(b.providerId);
    const ra = ia === -1 ? 999 : ia;
    const rb = ib === -1 ? 999 : ib;
    if (ra !== rb) return ra - rb;
    return a.provider.localeCompare(b.provider);
  });
}

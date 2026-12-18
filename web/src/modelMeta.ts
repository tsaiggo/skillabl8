export interface ModelMeta {
  provider: string;
  tier: string | null;
  snapshot: string | null;
  badge: string;
}

export function describeModel(raw: string): ModelMeta {
  const lower = raw.toLowerCase();
  const clean = lower.includes(":") ? lower.split(":").slice(1).join(":") : lower;
  const prefix = lower.includes(":") ? lower.split(":")[0] : "";

  let provider = "Model";
  if (prefix === "anthropic" || clean.includes("claude")) provider = "Anthropic";
  else if (
    prefix === "openai" ||
    clean.startsWith("gpt-") ||
    /^o[134](-|$)/.test(clean) ||
    clean.includes("codex")
  )
    provider = "OpenAI";
  else if (prefix === "gemini" || clean.includes("gemini")) provider = "Google";
  else if (clean.includes("deepseek")) provider = "DeepSeek";
  else if (clean.includes("qwen")) provider = "Qwen";
  else if (clean.includes("llama")) provider = "Meta";
  else if (clean.startsWith("atlas-")) provider = "Atlas Demo";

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
    clean.includes("o3")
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
    provider,
    tier,
    snapshot,
    badge: parts.join(" · "),
  };
}

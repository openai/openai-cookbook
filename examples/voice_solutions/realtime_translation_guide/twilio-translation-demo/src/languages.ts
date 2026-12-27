export const supportedLanguages = [
  { code: "es", label: "Spanish", aliases: ["spanish"] },
  { code: "pt", label: "Portuguese", aliases: ["portuguese"] },
  { code: "fr", label: "French", aliases: ["french"] },
  { code: "ja", label: "Japanese", aliases: ["japanese"] },
  { code: "ru", label: "Russian", aliases: ["russian"] },
  {
    code: "zh",
    label: "Chinese",
    aliases: ["chinese", "mandarin", "mandarin chinese"],
  },
  { code: "de", label: "German", aliases: ["german"] },
  { code: "ko", label: "Korean", aliases: ["korean"] },
  { code: "hi", label: "Hindi", aliases: ["hindi"] },
  {
    code: "id",
    label: "Indonesian",
    aliases: ["indonesian", "bahasa indonesia"],
  },
  { code: "vi", label: "Vietnamese", aliases: ["vietnamese"] },
  { code: "it", label: "Italian", aliases: ["italian"] },
  { code: "en", label: "English", aliases: ["english"] },
];

const unsupportedLanguageNames = [
  "Afrikaans",
  "Arabic",
  "Armenian",
  "Azerbaijani",
  "Bengali",
  "Bulgarian",
  "Catalan",
  "Croatian",
  "Czech",
  "Danish",
  "Dutch",
  "Finnish",
  "Greek",
  "Hebrew",
  "Hungarian",
  "Malay",
  "Norwegian",
  "Persian",
  "Polish",
  "Romanian",
  "Swahili",
  "Swedish",
  "Tagalog",
  "Tamil",
  "Thai",
  "Turkish",
  "Ukrainian",
  "Urdu",
];

export function languageForDigit(digit: string) {
  const index = Number.parseInt(digit, 10) - 1;
  const language = supportedLanguages[index];
  return language ? publicLanguage(language) : null;
}

export function languageForSpeech(speech: unknown) {
  const selection = classifyLanguageSelection(speech);
  return selection.status === "supported" ? selection.language : null;
}

export function classifyLanguageSelection(speech: unknown) {
  const normalized = normalizeSpeech(speech);
  if (!normalized) {
    return { status: "missing" } as const;
  }

  const match = supportedLanguages.find((language) =>
    language.aliases.some((alias) => includesPhrase(normalized, alias)),
  );
  if (match) {
    return { status: "supported", language: publicLanguage(match) } as const;
  }

  const unsupported = unsupportedLanguageNames.find((language) =>
    includesPhrase(normalized, language),
  );
  if (unsupported) {
    return { status: "unsupported", language: unsupported } as const;
  }

  return { status: "unknown" } as const;
}

export function languageLabelForCode(code: string) {
  return supportedLanguages.find((language) => language.code === code)?.label ?? code;
}

export function languageMenuText() {
  return (
    "Please say the language you want to hear. Supported languages are " +
    supportedLanguageListText() +
    "."
  );
}

export function supportedLanguageListText() {
  const labels = supportedLanguages.map((language) => language.label);
  return labels.slice(0, -1).join(", ") + ", or " + labels[labels.length - 1];
}

function normalizeSpeech(speech: unknown) {
  return String(speech ?? "")
    .toLowerCase()
    .replace(/[^a-z\s]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

function includesPhrase(normalized: string, phrase: string) {
  const normalizedPhrase = normalizeSpeech(phrase);
  return new RegExp("(^|\\s)" + escapeRegExp(normalizedPhrase) + "($|\\s)").test(
    normalized,
  );
}

function publicLanguage(language: (typeof supportedLanguages)[number]) {
  return { code: language.code, label: language.label };
}

function escapeRegExp(value: string) {
  return value.replace(/[.*+?^$(){}|[\]\\]/g, "\\$&");
}

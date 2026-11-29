import React, { useState, useEffect, useRef, useCallback } from "react";
import { createRoot } from "react-dom/client";
import {
  Mic, MicOff, Send, Check, X,
  Search, Terminal, Globe, Folder, Settings,
  Zap, RefreshCw, ChevronRight, Eye, Compass,
  Volume2, VolumeX, Mail, Languages, FileEdit,
  Inbox, AtSign, Clock, AlertTriangle, Radio, Sparkles,
  Sun, Moon, Trash2, Copy, Shield, Sliders, History, Play, Pin,
  CheckCircle2, Paperclip, Save, ChevronDown, Maximize2, Minimize2
} from "lucide-react";
import { Prism as SyntaxHighlighter } from "react-syntax-highlighter";
import vscDarkPlus from "react-syntax-highlighter/dist/esm/styles/prism/vsc-dark-plus";
import "./styles.css";

const API = "http://127.0.0.1:8765";

// ─── IPC bridge (works in Electron via secure preload; safely no-op in browser) ──
const cortexBridge = typeof window !== "undefined" && window.cortexAPI ? window.cortexAPI : null;
const ipc = typeof window !== "undefined" && window.require ? window.require("electron").ipcRenderer : null;

// ─── Universal Secure Clipboard Write ─────────────────────────────────────────
async function writeTextToClipboard(text) {
  if (typeof text !== "string") return false;

  // 1. Electron Preload Bridge (Primary for Desktop App)
  if (cortexBridge && typeof cortexBridge.copyToClipboard === "function") {
    try {
      const ok = await cortexBridge.copyToClipboard(text);
      if (ok) return true;
    } catch (_) { }
  }

  // 2. Direct ipcRenderer fallback if available
  if (ipc && typeof ipc.invoke === "function") {
    try {
      const ok = await ipc.invoke("copy-to-clipboard", text);
      if (ok) return true;
    } catch (_) { }
  }

  // 3. Web Standard Clipboard API
  if (typeof navigator !== "undefined" && navigator?.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (_) { }
  }

  // 4. ExecCommand fallback for restricted browser/iframe contexts
  if (typeof document !== "undefined" && typeof document.createElement === "function") {
    try {
      const textarea = document.createElement("textarea");
      textarea.value = text;
      textarea.style.position = "fixed";
      textarea.style.top = "0";
      textarea.style.left = "0";
      textarea.style.opacity = "0";
      textarea.style.pointerEvents = "none";
      document.body.appendChild(textarea);
      textarea.focus();
      textarea.select();
      const success = document.execCommand("copy");
      document.body.removeChild(textarea);
      if (success) return true;
    } catch (_) { }
  }

  return false;
}

// ─── Language metadata ────────────────────────────────────────────────────────
const LANG_META = {
  kn: { label: "ಕನ್ನಡ", flag: "🇮🇳", name: "Kannada", bcp: "kn-IN" },
  hi: { label: "हिन्दी", flag: "🇮🇳", name: "Hindi", bcp: "hi-IN" },
  ta: { label: "தமிழ்", flag: "🇮🇳", name: "Tamil", bcp: "ta-IN" },
  te: { label: "తెలుగు", flag: "🇮🇳", name: "Telugu", bcp: "te-IN" },
  en: { label: "English", flag: "🌐", name: "English", bcp: "en-US" },
};

// ─── Command Palette Items ───────────────────────────────────────────────────
const PALETTE_COMMANDS = [
  { id: "mail_summary", icon: Inbox, label: "Summarize my emails", hint: "Mail AI" },
  { id: "mail_draft", icon: FileEdit, label: "Draft an email", hint: "Apple Mail" },
  { id: "settings", icon: Settings, label: "Open Settings", hint: "⌘," },
  { id: "clear_history", icon: History, label: "Clear Conversation History", hint: "New Session" },
  { id: "vision", icon: Eye, label: "Look at my screen", hint: "Screen vision" },
  { id: "browse", icon: Compass, label: "Open URL in browser", hint: "Web automate" },
  { id: "search", icon: Globe, label: "Search the web", hint: "Ask Cortex" },
  { id: "run", icon: Terminal, label: "Run terminal command", hint: "Automate" },
  { id: "open", icon: Folder, label: "Open file or app", hint: "Navigate" },
  { id: "automate", icon: Zap, label: "Automate a task", hint: "System control" },
];

// ─── Language Badge ───────────────────────────────────────────────────────────
function LanguageBadge({ lang }) {
  if (!lang || lang === "en" || lang === "auto") return null;
  const meta = LANG_META[lang];
  if (!meta) return null;
  return (
    <div className="titlebar-badge" style={{ display: "inline-flex", alignItems: "center", gap: "4px" }}>
      <Languages size={11} />
      <span>{meta.flag} {meta.name}</span>
    </div>
  );
}

// ─── Code Block Component with Universal Syntax Highlighting & Copy Button ──
const CODE_LANG_MAP = {
  // Python
  py: "python",
  python: "python",
  py3: "python",
  python3: "python",

  // JavaScript / TypeScript / Web Scripting
  js: "javascript",
  javascript: "javascript",
  jsx: "jsx",
  mjs: "javascript",
  cjs: "javascript",
  ts: "typescript",
  typescript: "typescript",
  tsx: "tsx",

  // JVM Languages
  java: "java",
  kotlin: "kotlin",
  kt: "kotlin",
  kts: "kotlin",
  scala: "scala",
  groovy: "groovy",

  // C / C++ / C# / Systems
  c: "c",
  h: "c",
  cpp: "cpp",
  "c++": "cpp",
  cc: "cpp",
  cxx: "cpp",
  hpp: "cpp",
  cs: "csharp",
  csharp: "csharp",
  "c#": "csharp",
  rust: "rust",
  rs: "rust",
  go: "go",
  golang: "go",
  swift: "swift",
  dart: "dart",

  // Dynamic / Scripting Languages
  php: "php",
  phtml: "php",
  ruby: "ruby",
  rb: "ruby",
  perl: "perl",
  pl: "perl",
  lua: "lua",
  r: "r",
  elixir: "elixir",
  ex: "elixir",
  exs: "elixir",
  clojure: "clojure",
  clj: "clojure",

  // Shells & CLI
  sh: "bash",
  bash: "bash",
  shell: "bash",
  zsh: "bash",
  powershell: "powershell",
  ps1: "powershell",
  posh: "powershell",

  // Markup & Data Serialization (Prism uses "markup" for HTML, XML, SVG)
  html: "markup",
  htm: "markup",
  xhtml: "markup",
  xml: "markup",
  svg: "markup",
  markup: "markup",
  rss: "markup",
  atom: "markup",
  css: "css",
  scss: "scss",
  sass: "scss",
  less: "less",
  json: "json",
  jsonc: "json",
  json5: "json",
  yaml: "yaml",
  yml: "yaml",
  toml: "toml",
  ini: "ini",
  sql: "sql",
  mysql: "sql",
  pgsql: "sql",
  postgres: "sql",
  postgresql: "sql",
  plsql: "sql",
  graphql: "graphql",
  gql: "graphql",
  md: "markdown",
  markdown: "markdown",
  docker: "docker",
  dockerfile: "docker",

  // Plaintext fallbacks
  plaintext: "plaintext",
  text: "plaintext",
  txt: "plaintext",
  plain: "plaintext",
  raw: "plaintext",
};

function normalizeLanguage(lang) {
  if (!lang || !lang.trim()) return "plaintext";
  const cleaned = lang.trim().toLowerCase();
  return CODE_LANG_MAP[cleaned] || cleaned;
}

function CodeBlock({ code, language }) {
  // copyState: 'idle' | 'copying' | 'copied' | 'error'
  const [copyState, setCopyState] = useState("idle");
  const copyTimeoutRef = useRef(null);

  useEffect(() => {
    return () => {
      if (copyTimeoutRef.current) clearTimeout(copyTimeoutRef.current);
    };
  }, []);

  const handleCopy = async () => {
    if (copyState === "copying") return;
    setCopyState("copying");

    try {
      const success = await writeTextToClipboard(code);
      if (success) {
        setCopyState("copied");
        if (copyTimeoutRef.current) clearTimeout(copyTimeoutRef.current);
        copyTimeoutRef.current = setTimeout(() => {
          setCopyState("idle");
        }, 1500);
      } else {
        setCopyState("error");
        if (copyTimeoutRef.current) clearTimeout(copyTimeoutRef.current);
        copyTimeoutRef.current = setTimeout(() => {
          setCopyState("idle");
        }, 2000);
      }
    } catch (err) {
      console.error("Failed to copy code to clipboard:", err);
      setCopyState("error");
      if (copyTimeoutRef.current) clearTimeout(copyTimeoutRef.current);
      copyTimeoutRef.current = setTimeout(() => {
        setCopyState("idle");
      }, 2000);
    }
  };

  const normLang = normalizeLanguage(language);
  const displayLang = language && language.trim() ? language.trim() : "Code";

  return (
    <div className="code-block-container">
      <div className="code-block-header">
        <span className="code-block-lang">{displayLang}</span>
        <button
          className={`code-copy-btn ${copyState === "copied" ? "code-copy-success" : ""} ${copyState === "error" ? "code-copy-error" : ""}`}
          onClick={handleCopy}
          type="button"
          disabled={copyState === "copying"}
          aria-label={
            copyState === "copied"
              ? "Code copied to clipboard"
              : copyState === "error"
                ? "Failed to copy code"
                : "Copy code"
          }
          title={
            copyState === "copied"
              ? "Copied!"
              : copyState === "error"
                ? "Failed to copy"
                : "Copy code"
          }
        >
          {copyState === "copied" ? (
            <>
              <Check size={12} className="code-copy-icon-success" />
              <span>Copied</span>
            </>
          ) : copyState === "error" ? (
            <>
              <X size={12} className="code-copy-icon-error" />
              <span>Failed</span>
            </>
          ) : (
            <>
              <Copy size={12} />
              <span>Copy</span>
            </>
          )}
        </button>
      </div>
      <div className="code-block-content">
        <SyntaxHighlighter
          language={normLang}
          style={vscDarkPlus}
          customStyle={{
            margin: 0,
            padding: "12px 14px",
            background: "#1e1e1e",
            fontSize: "12.5px",
            lineHeight: "1.6",
            fontFamily: "var(--font-mono)",
            borderRadius: 0,
            border: "none",
          }}
          codeTagProps={{
            style: {
              fontFamily: "var(--font-mono)",
              fontSize: "12.5px",
              lineHeight: "1.6",
            },
          }}
          wrapLongLines={false}
          PreTag="div"
        >
          {code}
        </SyntaxHighlighter>
      </div>
    </div>
  );
}

// ─── Formatted Markdown & List Message ────────────────────────────────────────
function FormattedMessage({ content }) {
  if (!content) return null;

  let cleanContent = content;
  if (cleanContent.includes("&")) {
    try {
      const doc = new DOMParser().parseFromString(cleanContent, "text/html");
      cleanContent = doc.body.textContent || cleanContent;
    } catch { }
  }

  // Security validation: only allow safe web link protocols (reject javascript:, file:, data:)
  const isSafeUrl = (raw) => {
    if (!raw || typeof raw !== "string") return false;
    try {
      const parsed = new URL(raw.trim());
      return parsed.protocol === "https:" || parsed.protocol === "http:";
    } catch {
      return false;
    }
  };

  const handleOpenLink = (e, url) => {
    e.preventDefault();
    if (!isSafeUrl(url)) return;
    if (typeof window !== "undefined" && window.cortexAPI && typeof window.cortexAPI.openExternal === "function") {
      window.cortexAPI.openExternal(url);
    } else if (typeof window !== "undefined" && window.open) {
      window.open(url, "_blank", "noopener,noreferrer");
    }
  };

  const renderInline = (str, keyPrefix = "") => {
    const parts = [];
    // Tokenizer matching markdown links [label](url), bold **text**, code `code`, and bare URLs
    const regex = /(\[([^\]]+)\]\((https?:\/\/[^\s\)\"\'<>]+)\)|\*\*([^*]+)\*\*|`([^`]+)`|(https?:\/\/[^\s\)\"\'<>,]+))/g;
    let lastIdx = 0;
    let match;

    while ((match = regex.exec(str)) !== null) {
      if (match.index > lastIdx) {
        parts.push(str.substring(lastIdx, match.index));
      }

      if (match[2] && match[3]) {
        // Markdown hyperlink [label](url)
        const label = match[2];
        const rawUrl = match[3];
        if (isSafeUrl(rawUrl)) {
          parts.push(
            <a
              key={`${keyPrefix}-link-${match.index}`}
              href={rawUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="ai-link"
              onClick={(e) => handleOpenLink(e, rawUrl)}
              title={rawUrl}
            >
              {label}
            </a>
          );
        } else {
          parts.push(label);
        }
      } else if (match[4]) {
        // Bold **text**
        parts.push(
          <strong key={`${keyPrefix}-bold-${match.index}`} className="ai-bold">
            {match[4]}
          </strong>
        );
      } else if (match[5]) {
        // Inline code `code`
        parts.push(
          <code key={`${keyPrefix}-code-${match.index}`} className="ai-code">
            {match[5]}
          </code>
        );
      } else if (match[6]) {
        // Bare URL
        const rawUrl = match[6];
        if (isSafeUrl(rawUrl)) {
          parts.push(
            <a
              key={`${keyPrefix}-bare-${match.index}`}
              href={rawUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="ai-link"
              onClick={(e) => handleOpenLink(e, rawUrl)}
              title={rawUrl}
            >
              {rawUrl}
            </a>
          );
        } else {
          parts.push(rawUrl);
        }
      }
      lastIdx = regex.lastIndex;
    }
    if (lastIdx < str.length) {
      parts.push(str.substring(lastIdx));
    }
    return parts;
  };

  const renderTable = (rows, tableKey) => {
    if (!rows || rows.length === 0) return null;
    const headerRow = rows[0];
    const headerCells = headerRow.split("|").slice(1, -1).map((c) => c.trim());
    const bodyRows = rows.slice(1).filter((r) => !/^[|\s\-:]+$/.test(r.trim()));

    return (
      <div key={tableKey} className="ai-table-container">
        <table className="ai-table">
          <thead>
            <tr>
              {headerCells.map((h, hIdx) => (
                <th key={`th-${hIdx}`}>{renderInline(h, `${tableKey}-th-${hIdx}`)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {bodyRows.map((r, rIdx) => {
              const cells = r.split("|").slice(1, -1).map((c) => c.trim());
              return (
                <tr key={`tr-${rIdx}`}>
                  {cells.map((c, cIdx) => (
                    <td key={`td-${rIdx}-${cIdx}`}>{renderInline(c, `${tableKey}-td-${rIdx}-${cIdx}`)}</td>
                  ))}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    );
  };

  const lines = cleanContent.split("\n");
  const elements = [];
  let inCode = false;
  let codeBuffer = [];
  let codeLang = "";
  let tableRows = [];

  const flushTable = (currentIdx) => {
    if (tableRows.length > 0) {
      elements.push(renderTable(tableRows, `table-${currentIdx}`));
      tableRows = [];
    }
  };

  lines.forEach((line, idx) => {
    const trimmed = line.trim();

    // Check code blocks
    if (trimmed.startsWith("```")) {
      flushTable(idx);
      if (inCode) {
        elements.push(
          <CodeBlock
            key={`code-${idx}`}
            code={codeBuffer.join("\n")}
            language={codeLang}
          />
        );
        inCode = false;
        codeBuffer = [];
        codeLang = "";
      } else {
        inCode = true;
        codeLang = trimmed.slice(3).trim();
      }
      return;
    }

    if (inCode) {
      codeBuffer.push(line);
      return;
    }

    // Check markdown table lines
    if (trimmed.startsWith("|") && trimmed.endsWith("|")) {
      tableRows.push(trimmed);
      return;
    } else {
      flushTable(idx);
    }

    if (trimmed.startsWith("# ")) {
      elements.push(<h2 key={idx} className="ai-heading-1">{renderInline(trimmed.substring(2), `h1-${idx}`)}</h2>);
    } else if (trimmed.startsWith("## ")) {
      elements.push(<h3 key={idx} className="ai-heading-2">{renderInline(trimmed.substring(3), `h2-${idx}`)}</h3>);
    } else if (trimmed.startsWith("### ")) {
      elements.push(<h4 key={idx} className="ai-heading-3">{renderInline(trimmed.substring(4), `h3-${idx}`)}</h4>);
    } else if (trimmed.startsWith("• ") || trimmed.startsWith("- ") || trimmed.startsWith("* ")) {
      elements.push(
        <div key={idx} style={{ display: "flex", gap: "8px", margin: "4px 0 4px 12px" }}>
          <span style={{ color: "var(--accent)" }}>•</span>
          <span>{renderInline(trimmed.substring(2), `item-${idx}`)}</span>
        </div>
      );
    } else if (/^\d+\.\s/.test(trimmed)) {
      const match = trimmed.match(/^(\d+)\.\s(.*)/);
      elements.push(
        <div key={idx} style={{ display: "flex", gap: "8px", margin: "4px 0 4px 12px" }}>
          <span style={{ color: "var(--accent)", fontWeight: 600 }}>{match[1]}.</span>
          <span>{renderInline(match[2], `num-${idx}`)}</span>
        </div>
      );
    } else if (trimmed.length > 0) {
      elements.push(<p key={idx}>{renderInline(line, `p-${idx}`)}</p>);
    } else {
      elements.push(<div key={idx} style={{ height: "6px" }} />);
    }
  });

  flushTable(lines.length);

  // If response ended mid-code block (e.g. streaming responses), flush unclosed code block
  if (inCode && codeBuffer.length > 0) {
    elements.push(
      <CodeBlock
        key={`code-streaming-${lines.length}`}
        code={codeBuffer.join("\n")}
        language={codeLang}
      />
    );
  }

  return <div className="ai-formatted-text">{elements}</div>;
}

// ─── Unified Email Field Resolvers ──────────────────────────────────────────
function resolveComposerRecipient(task) {
  const p = task?.params || {};
  const draft = p.draft || task?.draft || (task?.context && task?.context?.draft) || {};
  return (
    task?.recipient_email ||
    task?.recipient ||
    p.recipient_email ||
    p.recipient ||
    draft.recipient ||
    (task?.context && task?.context?.recipient) ||
    ""
  );
}

function resolveComposerSubject(task) {
  const p = task?.params || {};
  const draft = p.draft || task?.draft || (task?.context && task?.context?.draft) || {};
  return (
    task?.subject ||
    p.subject ||
    draft.subject ||
    (task?.context && task?.context?.purpose) ||
    ""
  );
}

function resolveComposerBody(task) {
  const p = task?.params || {};
  const draft = p.draft || task?.draft || (task?.context && task?.context?.draft) || {};
  return (
    task?.formatted_body ||
    task?.body ||
    p.formatted_body ||
    p.body ||
    draft.body ||
    ""
  );
}

function resolveComposerSender(task) {
  const p = task?.params || {};
  const draft = p.draft || task?.draft || (task?.context && task?.context?.draft) || {};
  return (
    task?.sender_account ||
    task?.account ||
    p.sender_account ||
    p.account ||
    draft.sender_account ||
    ""
  );
}

// ─── Response Card (Contextual summaries & outputs) ───────────────────────────
function ResponseCard({ task, message }) {
  const isDraftNotice = message && (
    message.includes("Draft created and saved to your mailbox") ||
    message.includes("Draft prepared (Note: draft could not be saved") ||
    message.includes("Draft updated via structured editor")
  );

  if (!task || !message) {
    if (isDraftNotice) {
      return (
        <div className="email-draft-bubble-notice">
          <div className="email-notice-header">
            <Mail size={15} />
            <span>Email Draft Ready for Review</span>
          </div>
          <p className="email-notice-text">
            I have prepared an email draft. Please review, edit, or approve sending in the composer below.
          </p>
        </div>
      );
    }
    return <div className="ai-response-card">{message ? <FormattedMessage content={message} /> : "…"}</div>;
  }

  const cmd = task.command;
  const lang = task.language || "en";
  const isEmailAction = ["send_mail", "draft_mail", "reply_mail", "forward_mail"].includes(cmd) || isDraftNotice;

  // Email Draft Awaiting Approval — Clean Bubble Notice (Eliminates Duplicate Body)
  if (isEmailAction && (task.status === "waiting_approval" || task.status === "awaiting_approval")) {
    const isEditTurn = (task.stateVersion && task.stateVersion > 1) || (task.state_version && task.state_version > 1);
    if (isEditTurn || !isDraftNotice) {
      return (
        <div className="ai-response-card">
          {message ? <FormattedMessage content={message} /> : "Draft updated."}
        </div>
      );
    }
    const recipient = resolveComposerRecipient(task);
    const subject = resolveComposerSubject(task);
    return (
      <div className="email-draft-bubble-notice">
        <div className="email-notice-header">
          <Mail size={15} />
          <span>Email Draft Ready for Review</span>
          <LanguageBadge lang={lang} />
        </div>
        <p className="email-notice-text">
          I have prepared an email draft{recipient ? <> for <strong>{recipient}</strong></> : ""}{subject ? <> regarding <em>"{subject}"</em></> : ""}.
          Please review the details in the composer card below. You can edit directly, request changes, or click <strong>Approve & Send</strong>.
        </p>
      </div>
    );
  }

  // Email Send Completed Card
  if (cmd === "send_mail" && task.status === "completed") {
    const p = task.params || {};
    return (
      <div className="result-card mail-card mail-sent-card">
        <div className="result-card-header">
          <div className="result-card-icon mail-icon" style={{ background: "rgba(34, 197, 94, 0.15)", color: "var(--good)" }}>
            <Check size={15} />
          </div>
          <span style={{ fontWeight: 600 }}>Email Dispatched</span>
          <LanguageBadge lang={lang} />
          <span className="task-status-badge badge-completed" style={{ marginLeft: "auto", fontSize: "11px", color: "var(--good)" }}>
            ✓ Sent
          </span>
        </div>
        <div className="draft-fields">
          <div className="draft-field">
            <span className="draft-label">To</span>
            <span className="draft-value">{p.recipient || p.recipient_email}</span>
          </div>
          {p.subject && (
            <div className="draft-field">
              <span className="draft-label">Subject</span>
              <span className="draft-value">{p.subject}</span>
            </div>
          )}
        </div>
        <div style={{ marginTop: "8px", fontSize: "11.5px", color: "var(--good)" }}>
          ✓ Safely dispatched via Apple Mail.
        </div>
      </div>
    );
  }

  // Email Cancelled Notice
  if (isEmailAction && (task.status === "canceled" || task.status === "cancelled")) {
    const p = task.params || {};
    return (
      <div className="email-draft-bubble-notice cancelled">
        <div className="email-notice-text" style={{ color: "var(--text-muted)" }}>
          ✕ Email draft to <strong>{p.recipient || p.recipient_email || "the recipient"}</strong> was discarded from your mailbox.
        </div>
      </div>
    );
  }

  // Mail Inbox Read card
  if (cmd === "read_mail" && task.status === "completed") {
    const emails = task.auditTrail?.find(e => e.data?.emails)?.data?.emails || [];
    return (
      <div className="result-card mail-card">
        <div className="result-card-header">
          <div className="result-card-icon mail-icon"><Inbox size={15} /></div>
          <span>Inbox Overview</span>
          <LanguageBadge lang={lang} />
          <span style={{ marginLeft: "auto", fontSize: "11px", color: "var(--text-muted)" }}>{emails.length} messages</span>
        </div>
        {emails.length > 0 ? (
          <div className="mail-list">
            {emails.map((email, i) => (
              <div key={i} className="mail-item">
                <div className="mail-from"><AtSign size={11} /><span>{email.sender}</span></div>
                <div className="mail-subject">{email.subject}</div>
                {email.snippet && <div className="mail-snippet">{email.snippet}</div>}
                <div className="mail-date"><Clock size={10} />{email.date}</div>
              </div>
            ))}
          </div>
        ) : (
          <div className="mail-empty">✓ Your mailbox is completely up to date.</div>
        )}
      </div>
    );
  }

  // Mail Search Results card
  if (cmd === "search_mail" && task.status === "completed") {
    const emails = task.auditTrail?.find(e => e.data?.emails)?.data?.emails || [];
    const q = task.params?.query || task.params?.sender || "";
    return (
      <div className="result-card mail-card">
        <div className="result-card-header">
          <div className="result-card-icon mail-icon"><Search size={15} /></div>
          <span>Email Search Results</span>
          <LanguageBadge lang={lang} />
          {q && <span style={{ marginLeft: "8px", fontSize: "11px", color: "var(--accent)" }}>"{q}"</span>}
          <span style={{ marginLeft: "auto", fontSize: "11px", color: "var(--text-muted)" }}>{emails.length} found</span>
        </div>
        {emails.length > 0 ? (
          <div className="mail-list">
            {emails.map((email, i) => (
              <div key={i} className="mail-item">
                <div style={{ display: "flex", alignItems: "center", gap: "6px", marginBottom: "4px" }}>
                  <span className="badge" style={{ fontSize: "10px", padding: "1px 6px", borderRadius: "4px", background: "rgba(59, 130, 246, 0.12)", color: "var(--brand-accent)" }}>
                    {email.account || "Apple Mail"} · {email.mailbox || "INBOX"}
                  </span>
                  {email.is_read === false && (
                    <span className="badge" style={{ fontSize: "10px", padding: "1px 6px", borderRadius: "4px", background: "rgba(239, 68, 68, 0.12)", color: "#ef4444" }}>
                      UNREAD
                    </span>
                  )}
                </div>
                <div className="mail-from"><AtSign size={11} /><span>{email.sender}</span></div>
                <div className="mail-subject">{email.subject}</div>
                {email.snippet && <div className="mail-snippet">{email.snippet}</div>}
                <div className="mail-date"><Clock size={10} />{email.date}</div>
              </div>
            ))}
          </div>
        ) : (
          <div className="mail-empty">No emails found matching your query.</div>
        )}
      </div>
    );
  }

  // Mail Summarize card
  if (cmd === "summarize_mail" && task.status === "completed") {
    return (
      <div className="result-card mail-card">
        <div className="result-card-header">
          <div className="result-card-icon mail-icon"><Mail size={15} /></div>
          <span>Email Summary</span>
          <LanguageBadge lang={lang} />
        </div>
        <FormattedMessage content={message} />
      </div>
    );
  }

  // Mail Draft Created card
  if (cmd === "draft_mail" && task.status === "completed") {
    const p = task.params || {};
    const toDisplay = p.recipient_email && p.recipient && p.recipient !== p.recipient_email
      ? `${p.recipient} <${p.recipient_email}>`
      : (p.recipient || p.recipient_email);
    const bodyContent = p.formatted_body || p.body;
    return (
      <div className="result-card draft-card">
        <div className="result-card-header">
          <div className="result-card-icon draft-icon"><FileEdit size={15} /></div>
          <span>Draft Prepared</span>
          <LanguageBadge lang={lang} />
        </div>
        <div className="draft-fields">
          {toDisplay && <div className="draft-field"><span className="draft-label">To</span><span className="draft-value">{toDisplay}</span></div>}
          {p.sender_account && <div className="draft-field"><span className="draft-label">From</span><span className="draft-value">{p.sender_account}</span></div>}
          {p.subject && <div className="draft-field"><span className="draft-label">Subject</span><span className="draft-value">{p.subject}</span></div>}
          {p.attachments && p.attachments.length > 0 && <div className="draft-field"><span className="draft-label">Attachments</span><span className="draft-value">{p.attachments.join(", ")}</span></div>}
          {bodyContent && <div className="draft-field"><span className="draft-label">Body</span><span className="draft-value" style={{ whiteSpace: "pre-wrap" }}>{bodyContent}</span></div>}
        </div>
        <div style={{ marginTop: "10px", fontSize: "11.5px", color: "var(--good)" }}>✓ Ready in mailbox. Review or ask Cortex to send when satisfied.</div>
      </div>
    );
  }

  // WhatsApp Card (Draft, Pending Approval, or Sent)
  if (
    (cmd === "send_whatsapp" || cmd === "draft_whatsapp" || cmd === "send_message") &&
    (task.params?.channel === "whatsapp" || task.params?.phone || (task.intent && task.intent.toLowerCase().includes("whatsapp")))
  ) {
    const p = task.params || {};
    const recipientDisplay = p.contact_name
      ? `${p.contact_name}${p.phone ? ` (${p.phone})` : " [Phone not visible in UI]"}`
      : (p.recipient ? `${p.recipient}${p.phone ? ` (${p.phone})` : " [Phone not visible in UI]"}` : p.phone || "Recipient");
    const bodyContent = p.formatted_body || p.body;
    const isCompleted = task.status === "completed";
    const isWaiting = task.status === "waiting_approval" || task.status === "awaiting_approval";
    const isDraftOnly = Boolean(p.draft_only);

    return (
      <div className="result-card whatsapp-card" style={{ borderColor: isCompleted ? "var(--good)" : "var(--brand-accent)" }}>
        <div className="result-card-header">
          <div className="result-card-icon whatsapp-icon" style={{ background: "rgba(37, 211, 102, 0.15)", color: "#25D366" }}>
            <Radio size={15} />
          </div>
          <span style={{ fontWeight: 600 }}>WhatsApp {isCompleted ? "Message Sent" : isDraftOnly ? "Draft Prepared" : isWaiting ? "Review & Approve" : "Message"}</span>
          <LanguageBadge lang={lang} />
          {isCompleted && (
            <span className="task-status-badge badge-completed" style={{ marginLeft: "auto", fontSize: "11px", color: "var(--good)" }}>
              ✓ Sent
            </span>
          )}
          {!isCompleted && isDraftOnly && (
            <span className="task-status-badge badge-draft-only" style={{ marginLeft: "auto", fontSize: "11px", color: "#3B82F6", background: "rgba(59, 130, 246, 0.15)", padding: "2px 8px", borderRadius: "4px" }}>
              Draft only — not sent
            </span>
          )}
          {!isCompleted && !isDraftOnly && isWaiting && (
            <span className="task-status-badge badge-awaiting" style={{ marginLeft: "auto", fontSize: "11px", color: "var(--warn)" }}>
              Awaiting Approval
            </span>
          )}
          {task.status === "paused_model_unavailable" && (
            <span className="task-status-badge badge-paused" style={{ marginLeft: "auto", fontSize: "11px", color: "var(--warn)", background: "rgba(234, 179, 8, 0.15)", padding: "2px 8px", borderRadius: "4px" }}>
              ⏸ Paused (Model Unavailable)
            </span>
          )}
        </div>
        <div className="draft-fields">
          <div className="draft-field">
            <span className="draft-label">To</span>
            <span className="draft-value">
              {recipientDisplay}
              {p.contact_source === "whatsapp_desktop_ui" && p.contact_verified ? (
                <span className="contact-verified-badge" style={{ marginLeft: "8px", fontSize: "10.5px", color: "var(--good)", background: "rgba(34, 197, 94, 0.12)", padding: "2px 6px", borderRadius: "4px" }}>
                  ✓ Visible WhatsApp Identity (Live UI)
                </span>
              ) : p.contact_verified ? (
                <span className="contact-verified-badge" style={{ marginLeft: "8px", fontSize: "10.5px", color: "var(--good)", background: "rgba(34, 197, 94, 0.12)", padding: "2px 6px", borderRadius: "4px" }}>
                  ✓ Verified Contact ({p.contact_source || "saved contacts"})
                </span>
              ) : (
                <span className="contact-unverified-badge" style={{ marginLeft: "8px", fontSize: "10.5px", color: "var(--warn)", background: "rgba(245, 158, 11, 0.12)", padding: "2px 6px", borderRadius: "4px" }}>
                  ⚠ Unverified Identity (Confirmation required)
                </span>
              )}
            </span>
          </div>
          {bodyContent && (
            <div className="draft-field">
              <span className="draft-label">Message</span>
              <span className="draft-value" style={{ whiteSpace: "pre-wrap" }}>{bodyContent}</span>
            </div>
          )}
          {p.approval_hash && (
            <div className="draft-field">
              <span className="draft-label">Security Hash</span>
              <span className="draft-value" style={{ fontFamily: "monospace", fontSize: "11px", opacity: 0.8 }}>
                {p.approval_hash.slice(0, 16)}...
              </span>
            </div>
          )}
        </div>
        {isDraftOnly && (
          <div style={{ marginTop: "10px", fontSize: "11.5px", color: "#3B82F6" }}>
            ℹ Draft only — not sent. Ready in WhatsApp composer for review. Direct send disabled.
          </div>
        )}
        {isCompleted && (
          <div style={{ marginTop: "10px", fontSize: "11.5px", color: "var(--good)" }}>
            ✓ WhatsApp message dispatched and verified.
          </div>
        )}
      </div>
    );
  }

  // Generic card with markdown
  return (
    <div className={`ai-response-card ${task.status === "paused_model_unavailable" ? "paused-model-card" : ""}`}>
      {lang && lang !== "en" && <LanguageBadge lang={lang} />}
      {task.status === "paused_model_unavailable" && (
        <div className="task-status-badge badge-paused" style={{ display: "inline-flex", alignItems: "center", gap: "6px", marginBottom: "8px", fontSize: "11px", color: "var(--warn)", background: "rgba(234, 179, 8, 0.15)", padding: "3px 8px", borderRadius: "4px" }}>
          <span>⏸</span>
          <strong>Paused — Cloud AI Model Unavailable</strong>
        </div>
      )}
      <FormattedMessage content={message} />
    </div>
  );
}

// ─── Audit History — Event Metadata ──────────────────────────────────────────

/** Keys whose values must never be displayed in the audit history UI. */
const REDACTED_KEYS = new Set([
  "body", "formatted_body", "raw_body", "password", "token", "secret",
  "api_key", "approval_hash", "hash", "encryption_key", "private_key",
  "credentials", "auth_token", "access_token", "refresh_token",
]);

/** Maps event type → { icon, title, statusLabel, statusClass, category } */
const EVENT_META = {
  // Email events
  draft_prepared: { icon: "✉️", title: "Email Draft Prepared", statusLabel: "Awaiting Approval", statusClass: "status-waiting", category: "email" },
  draft_ready: { icon: "✉️", title: "Email Draft Ready", statusLabel: "Awaiting Approval", statusClass: "status-waiting", category: "email" },
  draft_edited: { icon: "✏️", title: "Email Draft Updated", statusLabel: "Updated", statusClass: "status-info", category: "email" },
  draft_deleted: { icon: "🗑️", title: "Draft Removed", statusLabel: "Removed", statusClass: "status-cancelled", category: "email" },
  approval_granted: { icon: "✅", title: "Email Approved for Sending", statusLabel: "Approved", statusClass: "status-good", category: "email" },
  approval_rejected: { icon: "❌", title: "Email Approval Rejected", statusLabel: "Rejected", statusClass: "status-bad", category: "email" },
  approval_required: { icon: "🔐", title: "Approval Required", statusLabel: "Blocked", statusClass: "status-waiting", category: "email" },
  approval_replay_rejected: { icon: "⚠️", title: "Duplicate Approval Ignored", statusLabel: "Skipped", statusClass: "status-warn", category: "email" },
  approval_invalidated: { icon: "⚠️", title: "Approval Invalidated", statusLabel: "Invalidated", statusClass: "status-warn", category: "email" },
  approval_expired: { icon: "⏰", title: "Approval Request Expired", statusLabel: "Expired", statusClass: "status-warn", category: "email" },
  mail_fetch_started: { icon: "📥", title: "Fetching Email Inbox", statusLabel: "Running", statusClass: "status-running", category: "email" },
  mail_fetch_completed: { icon: "📬", title: "Email Inbox Fetched", statusLabel: "Completed", statusClass: "status-good", category: "email" },
  // Task lifecycle
  received: { icon: "📨", title: "Request Received", statusLabel: "Received", statusClass: "status-info", category: "system" },
  running: { icon: "⚡", title: "Task Running", statusLabel: "Running", statusClass: "status-running", category: "system" },
  executing: { icon: "⚙️", title: "Executing Plan", statusLabel: "Running", statusClass: "status-running", category: "system" },
  completed: { icon: "✅", title: "Task Completed", statusLabel: "Completed", statusClass: "status-good", category: "system" },
  step_completed: { icon: "✔️", title: "Step Completed", statusLabel: "Completed", statusClass: "status-good", category: "system" },
  failed: { icon: "⛔", title: "Task Failed", statusLabel: "Failed", statusClass: "status-bad", category: "system" },
  cancelled: { icon: "🚫", title: "Task Cancelled", statusLabel: "Cancelled", statusClass: "status-cancelled", category: "system" },
  canceled: { icon: "🚫", title: "Task Cancelled", statusLabel: "Cancelled", statusClass: "status-cancelled", category: "system" },
  execution_blocked: { icon: "🔒", title: "Execution Blocked — Approval Required", statusLabel: "Blocked", statusClass: "status-warn", category: "system" },
  need_info: { icon: "❓", title: "Clarification Requested", statusLabel: "Needs Info", statusClass: "status-waiting", category: "system" },
  paused_model_unavailable: { icon: "⏸️", title: "Task Paused — AI Model Unavailable", statusLabel: "Paused", statusClass: "status-warn", category: "system" },
  blocked: { icon: "🔒", title: "Task Blocked", statusLabel: "Blocked", statusClass: "status-warn", category: "system" },
  sequence_paused: { icon: "⏸️", title: "Sequence Paused", statusLabel: "Paused", statusClass: "status-warn", category: "system" },
  capability_selected: { icon: "🎯", title: "Action Selected", statusLabel: "Running", statusClass: "status-running", category: "system" },
  recovery_failed: { icon: "⛔", title: "Recovery Failed", statusLabel: "Failed", statusClass: "status-bad", category: "system" },
  retrying: { icon: "🔄", title: "Retrying", statusLabel: "Running", statusClass: "status-running", category: "system" },
  observed: { icon: "👁️", title: "State Observed", statusLabel: "Running", statusClass: "status-running", category: "system" },
  step_verified: { icon: "🔍", title: "Step Verified", statusLabel: "Verified", statusClass: "status-good", category: "system" },
  verification_failed: { icon: "⚠️", title: "Verification Failed", statusLabel: "Unverified", statusClass: "status-warn", category: "system" },
  duplicate_prevented: { icon: "🛡️", title: "Duplicate Execution Prevented", statusLabel: "Skipped", statusClass: "status-info", category: "system" },
  cancel_ignored: { icon: "ℹ️", title: "Cancel Ignored — Already Terminal", statusLabel: "Ignored", statusClass: "status-info", category: "system" },
  language_detected: { icon: "🌐", title: "Language Detected", statusLabel: "Info", statusClass: "status-info", category: "system" },
  // Search
  web_search_started: { icon: "🔍", title: "Web Search Started", statusLabel: "Running", statusClass: "status-running", category: "search" },
  web_search_completed: { icon: "🌐", title: "Web Search Completed", statusLabel: "Completed", statusClass: "status-good", category: "search" },
};

function getEventMeta(eventType) {
  return EVENT_META[eventType] || {
    icon: "📋", title: eventType.replace(/_/g, " ").replace(/\b\w/g, c => c.toUpperCase()),
    statusLabel: "Event", statusClass: "status-info", category: "other"
  };
}

function formatAuditTimestamp(isoStr) {
  if (!isoStr) return "Timestamp unavailable";
  try {
    const d = new Date(isoStr);
    if (isNaN(d.getTime())) return "Invalid timestamp";
    return new Intl.DateTimeFormat(undefined, {
      dateStyle: "medium", timeStyle: "short",
    }).format(d);
  } catch {
    return "Timestamp unavailable";
  }
}

function redactData(data) {
  if (!data || typeof data !== "object") return {};
  const out = {};
  for (const [k, v] of Object.entries(data)) {
    if (REDACTED_KEYS.has(k.toLowerCase())) {
      out[k] = "••••••";
    } else if (typeof v === "object" && v !== null) {
      out[k] = redactData(v);
    } else {
      out[k] = v;
    }
  }
  return out;
}

/** Render a memory payload dict as human-readable key-value pairs. */
function MemoryPayloadDisplay({ payload }) {
  if (!payload || typeof payload !== "object") {
    const text = String(payload ?? "—");
    return <span className="memory-item-text">{text}</span>;
  }
  const entries = Object.entries(payload).filter(([k]) => !REDACTED_KEYS.has(k.toLowerCase()));
  if (entries.length === 0) return <span className="memory-item-text" style={{ fontStyle: "italic", color: "var(--text-muted)" }}>No displayable fields</span>;
  if (entries.length === 1) {
    const [, v] = entries[0];
    const display = typeof v === "string" ? v : JSON.stringify(v);
    return <span className="memory-item-text">{display}</span>;
  }
  return (
    <span className="memory-item-text">
      {entries.map(([k, v], i) => (
        <span key={k}>
          <span style={{ color: "var(--text-muted)", fontSize: "11px" }}>{k}:</span>{" "}
          <span>{typeof v === "string" ? v : JSON.stringify(v)}</span>
          {i < entries.length - 1 ? <span style={{ color: "var(--border-2)", margin: "0 4px" }}>·</span> : null}
        </span>
      ))}
    </span>
  );
}

/** Single audit event card — collapsible details section. */
function AuditEventCard({ event }) {
  const [expanded, setExpanded] = useState(false);
  const meta = getEventMeta(event.type);
  const hasData = event.data && Object.keys(event.data).length > 0;
  const redacted = hasData ? redactData(event.data) : {};
  const hasRedactedData = Object.keys(redacted).length > 0;

  return (
    <div className="audit-event-card">
      <div className="audit-event-header">
        <span className="audit-event-icon" aria-hidden="true">{meta.icon}</span>
        <div className="audit-event-main">
          <span className="audit-event-title">{meta.title}</span>
          {event.message && event.message !== meta.title && (
            <span className="audit-event-msg">{event.message}</span>
          )}
        </div>
        <div className="audit-event-right">
          <span className={`audit-status-badge ${meta.statusClass}`}>{meta.statusLabel}</span>
          <span className="audit-event-time">{formatAuditTimestamp(event.createdAt)}</span>
          {hasRedactedData && (
            <button
              className="audit-expand-btn"
              onClick={() => setExpanded(e => !e)}
              aria-label={expanded ? "Collapse details" : "Expand details"}
              title={expanded ? "Collapse details" : "Show technical details"}
            >
              {expanded ? "▲" : "▼"}
            </button>
          )}
        </div>
      </div>
      {expanded && hasRedactedData && (
        <div className="audit-event-details">
          <div className="audit-details-label">Technical Details</div>
          <pre className="audit-details-pre">{JSON.stringify(redacted, null, 2)}</pre>
        </div>
      )}
    </div>
  );
}

/** Flattens all audit events from a list of tasks into a single sorted list. */
function flattenAuditEvents(tasks) {
  const events = [];
  for (const t of tasks) {
    if (!t.auditTrail?.length) continue;
    for (const ev of t.auditTrail) {
      events.push({ ...ev, _taskIntent: t.intent, _taskId: t.id });
    }
  }
  // Newest first
  events.sort((a, b) => {
    const ta = a.createdAt ? new Date(a.createdAt).getTime() : 0;
    const tb = b.createdAt ? new Date(b.createdAt).getTime() : 0;
    return tb - ta;
  });
  return events;
}

const AUDIT_CATEGORY_LABELS = { email: "Email", system: "System", search: "Search", other: "Other" };

/** Full audit history panel used inside the Memory & Trust tab. */
function AuditHistoryPanel() {
  const [events, setEvents] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [filter, setFilter] = useState("all");

  const fetchHistory = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`${API}/tasks?limit=100`);
      if (!res.ok) throw new Error(`Server error ${res.status}`);
      const data = await res.json();
      setEvents(flattenAuditEvents(data.tasks || []));
    } catch (err) {
      setError("Could not load activity history.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { fetchHistory(); }, [fetchHistory]);

  const categories = ["all", "email", "system", "search"];
  const filtered = filter === "all" ? events : events.filter(ev => {
    const meta = getEventMeta(ev.type);
    return meta.category === filter;
  });

  return (
    <div className="audit-history-panel">
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: "8px" }}>
        <div className="setting-info">
          <span className="setting-title">Activity Log</span>
          <span className="setting-desc">All system events, email actions, and task history</span>
        </div>
        <button className="audit-refresh-btn" onClick={fetchHistory} title="Refresh" aria-label="Refresh activity log">
          <RefreshCw size={13} />
        </button>
      </div>

      {/* Category filter pills */}
      <div className="audit-filter-row">
        {categories.map(cat => (
          <button
            key={cat}
            className={`audit-filter-pill ${filter === cat ? "active" : ""}`}
            onClick={() => setFilter(cat)}
          >
            {cat === "all" ? "All" : AUDIT_CATEGORY_LABELS[cat]}
          </button>
        ))}
      </div>

      {loading ? (
        <div className="audit-state-msg">
          <RefreshCw size={16} style={{ animation: "spin 1s linear infinite" }} />
          <span>Loading history…</span>
        </div>
      ) : error ? (
        <div className="audit-state-msg audit-error">
          <AlertTriangle size={15} />
          <span>{error}</span>
          <button className="audit-refresh-btn" onClick={fetchHistory}>Retry</button>
        </div>
      ) : filtered.length === 0 ? (
        <div className="audit-state-msg">
          <History size={16} style={{ opacity: 0.5 }} />
          <span style={{ fontStyle: "italic" }}>
            {filter === "all" ? "No activity yet. Your history will appear here." : `No ${AUDIT_CATEGORY_LABELS[filter] ?? filter} events found.`}
          </span>
        </div>
      ) : (
        <div className="audit-event-list">
          {filtered.map((ev, i) => (
            <AuditEventCard key={`${ev._taskId}-${ev.type}-${ev.createdAt ?? i}`} event={ev} />
          ))}
        </div>
      )}
    </div>
  );
}

// ─── Settings Modal ───────────────────────────────────────────────────────────
function SettingsModal({
  onClose,
  theme,
  setTheme,
  reducedMotion,
  setReducedMotion,
  speakingRate,
  setSpeakingRate,
  chimesEnabled,
  setChimesEnabled,
  wakeWordEnabled,
  setWakeWordEnabled,
  preferredLang,
  setPreferredLang,
  onClearHistory,
}) {
  const [tab, setTab] = useState("voice");
  const [memories, setMemories] = useState([]);
  const [loadingMem, setLoadingMem] = useState(false);

  const fetchMemories = useCallback(async () => {
    setLoadingMem(true);
    try {
      const res = await fetch(`${API}/memory`);
      const data = await res.json();
      setMemories(data.items || []);
    } catch {
      setMemories([]);
    } finally {
      setLoadingMem(false);
    }
  }, []);

  useEffect(() => {
    if (tab === "memory") {
      fetchMemories();
    }
  }, [tab, fetchMemories]);

  async function handleDeleteMemory(id) {
    try {
      await fetch(`${API}/memory/${encodeURIComponent(id)}`, { method: "DELETE" });
      setMemories(mems => mems.filter(m => m.id !== id));
    } catch (err) {
      console.warn("Delete memory failed:", err);
    }
  }

  async function handleClearAllMemories() {
    if (!window.confirm("Are you sure you want to delete all remembered facts and preferences?")) return;
    try {
      await fetch(`${API}/memory`, { method: "DELETE" });
      setMemories([]);
    } catch (err) {
      console.warn("Clear memories failed:", err);
    }
  }

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card" onClick={e => e.stopPropagation()}>
        <div className="modal-header">
          <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
            <Settings size={18} />
            <span>Cortex Settings</span>
          </div>
          <button className="modal-close-btn" onClick={onClose} aria-label="Close settings">
            <X size={15} />
          </button>
        </div>

        <div className="modal-tabs">
          <button className={`modal-tab-btn ${tab === "voice" ? "active" : ""}`} onClick={() => setTab("voice")}>
            Voice & Speech
          </button>
          <button className={`modal-tab-btn ${tab === "appearance" ? "active" : ""}`} onClick={() => setTab("appearance")}>
            Appearance
          </button>
          <button className={`modal-tab-btn ${tab === "memory" ? "active" : ""}`} onClick={() => setTab("memory")}>
            Memory & Trust
          </button>
          <button className={`modal-tab-btn ${tab === "about" ? "active" : ""}`} onClick={() => setTab("about")}>
            About
          </button>
        </div>

        <div className="modal-body">
          {tab === "voice" && (
            <>
              <div className="setting-row">
                <div className="setting-info">
                  <span className="setting-title">Hands-free 'Hey Cortex'</span>
                  <span className="setting-desc">Listen continuously for the wake phrase when mic is active</span>
                </div>
                <input
                  type="checkbox"
                  checked={wakeWordEnabled}
                  onChange={e => setWakeWordEnabled(e.target.checked)}
                />
              </div>

              <div className="setting-row">
                <div className="setting-info">
                  <span className="setting-title">Speaking Rate ({speakingRate}x)</span>
                  <span className="setting-desc">Adjust spoken response velocity</span>
                </div>
                <input
                  type="range"
                  min="0.8"
                  max="1.4"
                  step="0.05"
                  className="setting-range"
                  value={speakingRate}
                  onChange={e => setSpeakingRate(parseFloat(e.target.value))}
                />
              </div>

              <div className="setting-row">
                <div className="setting-info">
                  <span className="setting-title">Primary Response Language</span>
                  <span className="setting-desc">Cortex also automatically detects Kannada, Hindi, Tamil, Telugu, and English</span>
                </div>
                <select
                  className="setting-select"
                  value={preferredLang}
                  onChange={e => setPreferredLang(e.target.value)}
                >
                  <option value="auto">Auto Detect</option>
                  <option value="en">English</option>
                  <option value="kn">ಕನ್ನಡ (Kannada)</option>
                  <option value="hi">हिन्दी (Hindi)</option>
                  <option value="ta">தமிழ் (Tamil)</option>
                  <option value="te">తెలుగు (Telugu)</option>
                </select>
              </div>

              <div className="setting-row">
                <div className="setting-info">
                  <span className="setting-title">Acoustic Audio Chimes</span>
                  <span className="setting-desc">Play melodic tones on activation, wake detection, and approvals</span>
                </div>
                <input
                  type="checkbox"
                  checked={chimesEnabled}
                  onChange={e => setChimesEnabled(e.target.checked)}
                />
              </div>
            </>
          )}

          {tab === "appearance" && (
            <>
              <div className="setting-row">
                <div className="setting-info">
                  <span className="setting-title">Theme Palette</span>
                  <span className="setting-desc">Warm Claude Parchment or Anthropic Near Black</span>
                </div>
                <select
                  className="setting-select"
                  value={theme}
                  onChange={e => setTheme(e.target.value)}
                >
                  <option value="light">Claude Light (Parchment & Terracotta)</option>
                  <option value="dark">Claude Dark (Anthropic Near Black)</option>
                  <option value="system">Follow macOS System</option>
                </select>
              </div>

              <div className="setting-row">
                <div className="setting-info">
                  <span className="setting-title">Reduced Motion</span>
                  <span className="setting-desc">Diminish animations and orbital rotation for sensitive eyes</span>
                </div>
                <input
                  type="checkbox"
                  checked={reducedMotion}
                  onChange={e => setReducedMotion(e.target.checked)}
                />
              </div>

              <div className="setting-row" style={{ marginTop: "10px", paddingTop: "12px", borderTop: "1px solid var(--border)" }}>
                <div className="setting-info">
                  <span className="setting-title">Clear Current Session</span>
                  <span className="setting-desc">Start a fresh conversation without losing persisted memories</span>
                </div>
                <button
                  className="btn-draft-action cancel"
                  onClick={() => {
                    onClearHistory();
                    onClose();
                  }}
                >
                  <Trash2 size={13} /> Clear Session
                </button>
              </div>
            </>
          )}

          {tab === "memory" && (
            <>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                <div className="setting-info">
                  <span className="setting-title">Encrypted Memory Store</span>
                  <span className="setting-desc">Facts, user preferences, and contacts stored locally with AES-256</span>
                </div>
                {memories.length > 0 && (
                  <button
                    className="btn-draft-action cancel"
                    style={{ color: "var(--bad)" }}
                    onClick={handleClearAllMemories}
                  >
                    Clear All
                  </button>
                )}
              </div>

              {loadingMem ? (
                <div style={{ textAlign: "center", color: "var(--text-muted)", padding: "16px" }}>Loading memories…</div>
              ) : memories.length === 0 ? (
                <div style={{ textAlign: "center", color: "var(--text-muted)", padding: "16px", fontStyle: "italic" }}>
                  No stored memories yet. Cortex learns your preferences as you converse.
                </div>
              ) : (
                <div className="memory-list">
                  {memories.map(mem => (
                    <div key={mem.id} className="memory-item">
                      <span className="memory-item-kind">{mem.kind}</span>
                      <MemoryPayloadDisplay payload={mem.payload} />
                      <button
                        className="memory-del-btn"
                        onClick={() => handleDeleteMemory(mem.id)}
                        title="Delete this memory"
                        aria-label="Delete memory"
                      >
                        <Trash2 size={13} />
                      </button>
                    </div>
                  ))}
                </div>
              )}

              <div style={{ marginTop: "14px", padding: "12px", borderRadius: "var(--radius-sm)", background: "rgba(91, 158, 246, 0.08)", border: "1px solid rgba(91, 158, 246, 0.2)", fontSize: "12px", lineHeight: "1.5", color: "var(--text-muted)" }}>
                <Shield size={14} style={{ verticalAlign: "middle", marginRight: "6px", color: "var(--accent)" }} />
                <strong>Security Guarantee:</strong> Consequential actions (such as sending emails or deleting data) always require your deliberate cryptographic authorization. No silent background execution.
              </div>

              {/* ── Activity Log ── */}
              <div style={{ marginTop: "8px", borderTop: "1px solid var(--border)", paddingTop: "16px" }}>
                <AuditHistoryPanel />
              </div>
            </>
          )}

          {tab === "about" && (
            <div style={{ display: "flex", flexDirection: "column", gap: "10px", fontSize: "13px", lineHeight: "1.6", color: "var(--text-muted)" }}>
              <div style={{ fontSize: "16px", fontWeight: 700, color: "var(--text)" }}>Cortex v0.3</div>
              <p>Personal, voice-first AI desktop companion inspired by the elegance, simplicity, and responsiveness of Apple Siri.</p>
              <p>Powered by local speech processing, local Ollama (qwen3.5:9b) reasoning, Apple Mail automation, and zero-trust human-in-the-loop permission verification.</p>
              <div style={{ marginTop: "8px", fontSize: "11.5px", color: "var(--text-subtle)" }}>
                Keyboard shortcuts: <strong>⌘K</strong> Command Palette • <strong>⌘,</strong> Settings • <strong>Esc</strong> Interrupt Speech
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

// ─── Unified Email Composer & Review Card (Executive Personal AI Operator) ───
function EmailComposerReviewCard({ task, onApproveSend, onSave, onCancel }) {
  const p = task?.params || {};
  const draft = p.draft || task?.draft || (task?.context && task?.context?.draft) || {};
  const [recipient, setRecipient] = useState(resolveComposerRecipient(task));
  const [senderAccount, setSenderAccount] = useState(resolveComposerSender(task));
  const [subject, setSubject] = useState(resolveComposerSubject(task));
  const [cc, setCc] = useState(Array.isArray(p.cc) ? p.cc.join(", ") : (p.cc || (Array.isArray(draft.cc) ? draft.cc.join(", ") : (draft.cc || ""))));
  const [bcc, setBcc] = useState(Array.isArray(p.bcc) ? p.bcc.join(", ") : (p.bcc || (Array.isArray(draft.bcc) ? draft.bcc.join(", ") : (draft.bcc || ""))));
  const [body, setBody] = useState(resolveComposerBody(task));
  const [attachments, setAttachments] = useState(Array.isArray(p.attachments) ? p.attachments : (Array.isArray(draft.attachments) ? draft.attachments : []));
  const [showCcBcc, setShowCcBcc] = useState(Boolean((p.cc && (Array.isArray(p.cc) ? p.cc.length > 0 : p.cc)) || (p.bcc && (Array.isArray(p.bcc) ? p.bcc.length > 0 : p.bcc))));
  const [isDirty, setIsDirty] = useState(false);
  const [isSaving, setIsSaving] = useState(false);
  const [saveSuccess, setSaveSuccess] = useState(false);

  // Validation: Recipient and Subject must be non-empty before approval
  const isValid = Boolean(recipient && recipient.trim() && subject && subject.trim());

  // Sync state whenever server task updates (e.g. conversational edits or fresh approvals)
  useEffect(() => {
    if (!task) return;
    const nextRec = resolveComposerRecipient(task);
    setRecipient(nextRec);
    const nextSender = resolveComposerSender(task);
    setSenderAccount(nextSender);
    const nextSubj = resolveComposerSubject(task);
    setSubject(nextSubj);
    const nextBody = resolveComposerBody(task);
    setBody(nextBody);

    const nextP = task?.params || {};
    const nextDraft = nextP.draft || task?.draft || (task?.context && task?.context?.draft) || {};
    const ccVal = Array.isArray(nextP.cc) ? nextP.cc.join(", ") : (nextP.cc || (Array.isArray(nextDraft.cc) ? nextDraft.cc.join(", ") : (nextDraft.cc || "")));
    const bccVal = Array.isArray(nextP.bcc) ? nextP.bcc.join(", ") : (nextP.bcc || (Array.isArray(nextDraft.bcc) ? nextDraft.bcc.join(", ") : (nextDraft.bcc || "")));
    setCc(ccVal);
    setBcc(bccVal);
    if (ccVal || bccVal) setShowCcBcc(true);

    const atts = Array.isArray(nextP.attachments) ? nextP.attachments : (Array.isArray(nextDraft.attachments) ? nextDraft.attachments : []);
    setAttachments(atts);
    setIsDirty(false);
  }, [
    task,
    task?.id,
    task?.stateVersion,
    task?.state_version,
    task?.approvalHash,
    task?.params?.approval_hash,
    task?.params?.formatted_body,
    task?.params?.body,
    task?.params?.subject,
    task?.params?.recipient,
    task?.params?.recipient_email,
  ]);

  async function handleApprove() {
    if (!isValid) return;
    setIsSaving(true);
    try {
      await onApproveSend({
        recipient,
        subject,
        body,
        attachments,
        sender_account: senderAccount,
        cc,
        bcc,
      }, isDirty);
    } finally {
      setIsSaving(false);
    }
  }

  async function handleSaveClick() {
    setIsSaving(true);
    try {
      await onSave({
        recipient,
        subject,
        body,
        attachments,
        sender_account: senderAccount,
        cc,
        bcc,
      });
      setIsDirty(false);
      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 3000);
    } finally {
      setIsSaving(false);
    }
  }

  return (
    <div className="email-composer-card">
      {/* Header */}
      <div className="composer-card-header">
        <div className="composer-header-title">
          <div className="composer-icon-badge">
            <Mail size={16} />
          </div>
          <div>
            <div className="composer-title-text">Review & Approve Email</div>
            <div className="composer-subtitle-text">Personal AI Executive Mail Operator</div>
          </div>
        </div>
        <div className="composer-header-badges">
          <span className="composer-pill composer-pill-saved">
            <CheckCircle2 size={12} />
            <span>Saved in Mailbox</span>
          </span>
          <span className="composer-pill composer-pill-pending">
            <Clock size={12} />
            <span>Awaiting Approval</span>
          </span>
        </div>
      </div>

      {/* Composer Metadata Fields */}
      <div className="composer-meta-section">
        {/* From Row */}
        {senderAccount && (
          <div className="composer-row">
            <span className="composer-label">From</span>
            <div className="composer-readonly-val">{senderAccount}</div>
            {!showCcBcc && (
              <button
                type="button"
                className="composer-toggle-btn"
                onClick={() => setShowCcBcc(true)}
              >
                + CC / BCC
              </button>
            )}
          </div>
        )}

        {/* To Row */}
        <div className="composer-row">
          <span className="composer-label">To</span>
          <input
            type="text"
            className="composer-field-input"
            value={recipient}
            onChange={e => {
              setRecipient(e.target.value);
              setIsDirty(true);
            }}
            placeholder="recipient@example.com"
            aria-label="Recipient"
          />
          {!senderAccount && !showCcBcc && (
            <button
              type="button"
              className="composer-toggle-btn"
              onClick={() => setShowCcBcc(true)}
            >
              + CC / BCC
            </button>
          )}
        </div>

        {/* CC / BCC Rows (expandable) */}
        {showCcBcc && (
          <>
            <div className="composer-row">
              <span className="composer-label">CC</span>
              <input
                type="text"
                className="composer-field-input"
                value={cc}
                onChange={e => {
                  setCc(e.target.value);
                  setIsDirty(true);
                }}
                placeholder="colleague@example.com, team@example.com"
                aria-label="CC"
              />
            </div>
            <div className="composer-row">
              <span className="composer-label">BCC</span>
              <input
                type="text"
                className="composer-field-input"
                value={bcc}
                onChange={e => {
                  setBcc(e.target.value);
                  setIsDirty(true);
                }}
                placeholder="audit@example.com"
                aria-label="BCC"
              />
            </div>
          </>
        )}

        {/* Subject Row */}
        <div className="composer-row">
          <span className="composer-label">Subject</span>
          <input
            type="text"
            className="composer-field-input composer-field-input-subject"
            value={subject}
            onChange={e => {
              setSubject(e.target.value);
              setIsDirty(true);
            }}
            placeholder="Subject of the email"
            aria-label="Subject"
          />
        </div>

        {/* Attachments Row (if any) */}
        {attachments && attachments.length > 0 && (
          <div className="composer-row composer-row-attachments">
            <span className="composer-label">Files</span>
            <div className="composer-attachment-list">
              {attachments.map((att, i) => (
                <span key={i} className="composer-attachment-pill">
                  <Paperclip size={11} />
                  <span>{typeof att === "string" ? att.split("/").pop() : "attachment"}</span>
                </span>
              ))}
            </div>
          </div>
        )}
      </div>

      {/* Distinct Explicit Body Section */}
      <div className="composer-body-section">
        <div className="composer-body-header">
          <span className="composer-label">Body</span>
          <span className="composer-body-hint">Full editable email message</span>
        </div>
        <textarea
          className="composer-body-textarea"
          value={body}
          onChange={e => {
            setBody(e.target.value);
            setIsDirty(true);
          }}
          placeholder="Compose email body…"
          rows={Math.max(7, (body ? body.split("\n").length : 0) + 1)}
          aria-label="Email Body"
        />
      </div>

      {/* Validation Warning if Required Fields Missing */}
      {!isValid && (
        <div className="composer-validation-warning" role="alert">
          <AlertTriangle size={14} />
          <span>
            {!recipient?.trim() && !subject?.trim()
              ? "Recipient and Subject are required before approval."
              : !recipient?.trim()
                ? "Recipient email address is required before approval."
                : "Email subject line is required before approval."}
          </span>
        </div>
      )}

      {/* Footer & Action Bar */}
      <div className="composer-card-footer">
        <div className="composer-footer-info">
          {isDirty ? (
            <span className="composer-dirty-indicator">
              <span className="composer-dirty-dot" />
              Unsaved changes — auto-binds to approval hash on send
            </span>
          ) : saveSuccess ? (
            <span className="composer-success-indicator">
              <Check size={13} /> Saved to Apple Mail draft
            </span>
          ) : (
            <span className="composer-hint-text">
              Directly edit above, chat with Cortex to revise, or approve.
            </span>
          )}
        </div>

        <div className="composer-actions">
          <button
            type="button"
            className="btn-composer-cancel"
            onClick={onCancel}
            disabled={isSaving}
            title="Discard this draft and cancel"
          >
            <X size={14} />
            <span>Cancel</span>
          </button>

          {isDirty && (
            <button
              type="button"
              className="btn-composer-save"
              onClick={handleSaveClick}
              disabled={isSaving}
              title="Save changes to Apple Mail draft"
            >
              <Save size={14} />
              <span>Save Changes</span>
            </button>
          )}

          <button
            type="button"
            className="btn-composer-approve-send"
            onClick={handleApprove}
            disabled={isSaving || !isValid}
            title={!isValid ? "Recipient and Subject are required before approval" : "Approve and dispatch email"}
          >
            <Send size={14} />
            <span>Approve & Send</span>
          </button>
        </div>
      </div>
    </div>
  );
}

// ─── Edit Draft Modal (Server-Verified SHA-256) ───────────────────────────────
function EditDraftModal({ task, onClose, onSave, onSaveAndApprove }) {
  const p = task?.params || {};
  const [recipient, setRecipient] = useState(p.recipient_email || p.recipient || "");
  const [senderAccount, setSenderAccount] = useState(p.sender_account || p.account || "");
  const [subject, setSubject] = useState(p.subject || "");
  const [cc, setCc] = useState(Array.isArray(p.cc) ? p.cc.join(", ") : (p.cc || ""));
  const [bcc, setBcc] = useState(Array.isArray(p.bcc) ? p.bcc.join(", ") : (p.bcc || ""));
  const [body, setBody] = useState(p.formatted_body || p.body || "");
  const [attachments, setAttachments] = useState(
    Array.isArray(p.attachments) ? p.attachments.join(", ") : (p.attachments || "")
  );
  const [isSaving, setIsSaving] = useState(false);

  async function handleSave() {
    setIsSaving(true);
    try {
      await onSave({ recipient, subject, body, attachments, sender_account: senderAccount, cc, bcc });
    } finally {
      setIsSaving(false);
    }
  }

  async function handleApprove() {
    setIsSaving(true);
    try {
      await onSaveAndApprove({ recipient, subject, body, attachments, sender_account: senderAccount, cc, bcc });
    } finally {
      setIsSaving(false);
    }
  }

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-card" onClick={e => e.stopPropagation()}>
        <div className="modal-header">
          <div style={{ display: "flex", alignItems: "center", gap: "8px" }}>
            <FileEdit size={16} />
            <span>Edit Email Draft</span>
          </div>
          <button className="modal-close-btn" onClick={onClose} aria-label="Close edit draft">
            <X size={15} />
          </button>
        </div>

        <div className="draft-modal-fields">
          <div className="draft-modal-row">
            <label>Recipient (To)</label>
            <input value={recipient} onChange={e => setRecipient(e.target.value)} placeholder="recipient@example.com" />
          </div>
          <div className="draft-modal-row">
            <label>From (Sender Account)</label>
            <input value={senderAccount} onChange={e => setSenderAccount(e.target.value)} placeholder="Primary Account" />
          </div>
          <div className="draft-modal-row">
            <label>CC (comma-separated)</label>
            <input value={cc} onChange={e => setCc(e.target.value)} placeholder="colleague@example.com" />
          </div>
          <div className="draft-modal-row">
            <label>BCC (comma-separated)</label>
            <input value={bcc} onChange={e => setBcc(e.target.value)} placeholder="audit@example.com" />
          </div>
          <div className="draft-modal-row">
            <label>Subject</label>
            <input value={subject} onChange={e => setSubject(e.target.value)} placeholder="Email subject" />
          </div>
          <div className="draft-modal-row">
            <label>Attachments (comma-separated file paths)</label>
            <input value={attachments} onChange={e => setAttachments(e.target.value)} placeholder="/path/to/file.pdf" />
          </div>
          <div className="draft-modal-row">
            <label>Body Content</label>
            <textarea rows={7} value={body} onChange={e => setBody(e.target.value)} placeholder="Type email body…" />
          </div>
        </div>

        <div className="draft-modal-actions">
          <button className="btn-draft-action cancel" onClick={onClose} disabled={isSaving}>
            Cancel
          </button>
          <button className="btn-draft-action save" onClick={handleSave} disabled={isSaving}>
            <Check size={14} /> Update Draft
          </button>
          <button className="btn-draft-action send" onClick={handleApprove} disabled={isSaving}>
            <Send size={14} /> Update & Approve Send
          </button>
        </div>
      </div>
    </div>
  );
}

// ─── Command Palette ──────────────────────────────────────────────────────────
function CommandPalette({ onClose, onCommand, onDraftModal, onOpenSettings }) {
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState(0);
  const inputRef = useRef(null);

  useEffect(() => { inputRef.current?.focus(); }, []);

  const filtered = PALETTE_COMMANDS.filter(c =>
    c.label.toLowerCase().includes(query.toLowerCase())
  );

  function handleKey(e) {
    if (e.key === "Escape") { onClose(); return; }
    if (e.key === "ArrowDown") { setSelected(s => Math.min(s + 1, filtered.length - 1)); return; }
    if (e.key === "ArrowUp") { setSelected(s => Math.max(s - 1, 0)); return; }
    if (e.key === "Enter") {
      if (query.trim()) {
        onCommand(query.trim());
        onClose();
      } else if (filtered[selected]) {
        handleCommandClick(filtered[selected]);
      }
    }
  }

  function handleCommandClick(cmd) {
    if (cmd.id === "mail_draft") {
      onDraftModal();
      onClose();
      return;
    }
    if (cmd.id === "settings") {
      onOpenSettings();
      onClose();
      return;
    }
    onCommand(cmd.label);
    onClose();
  }

  return (
    <div className="palette-backdrop" onClick={onClose}>
      <div className="palette" onClick={e => e.stopPropagation()}>
        <div className="palette-input-wrap">
          <Search size={18} />
          <input
            ref={inputRef}
            className="palette-input"
            placeholder="Ask Cortex anything, or pick a command…"
            value={query}
            onChange={e => setQuery(e.target.value)}
            onKeyDown={handleKey}
          />
          <span className="palette-item-kbd">ESC to close</span>
        </div>
        <div className="palette-section-label">Quick Actions</div>
        <div className="palette-items">
          {filtered.map((cmd, i) => (
            <div
              key={cmd.id}
              className={`palette-item ${i === selected ? "selected" : ""}`}
              onClick={() => handleCommandClick(cmd)}
            >
              <div className="palette-item-icon"><cmd.icon size={15} /></div>
              <span className="palette-item-label">{cmd.label}</span>
              <span className="palette-item-kbd">{cmd.hint}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

// ─── Main App Component ───────────────────────────────────────────────────────
function App() {
  const [message, setMessage] = useState("");
  const [turns, setTurns] = useState([]);
  const [task, setTask] = useState(null);
  const [assistant, setAssistant] = useState("Hey — I'm Cortex. What shall we do?");
  const [loading, setLoading] = useState(false);
  const [listening, setListening] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [editModalOpen, setEditModalOpen] = useState(false);
  const [audioEnabled, setAudioEnabled] = useState(false);
  const [detectedLang, setDetectedLang] = useState("en");
  const [voiceState, setVoiceState] = useState("disabled");
  const [wakeWordEnabled, setWakeWordEnabled] = useState(true);
  const [speakingRate, setSpeakingRate] = useState(1.0);
  const [chimesEnabled, setChimesEnabled] = useState(true);
  const [preferredLang, setPreferredLang] = useState("auto");
  const [theme, setTheme] = useState("light");
  const [reducedMotion, setReducedMotion] = useState(false);
  const [isFloating, setIsFloating] = useState(false);
  const [isCompact, setIsCompact] = useState(false);
  const [localAiStatus, setLocalAiStatus] = useState("Connecting to Ollama…");
  const [localAiReady, setLocalAiReady] = useState(false);
  const [localAiError, setLocalAiError] = useState(null);
  const [micBlocked, setMicBlocked] = useState(false);

  const turnsEndRef = useRef(null);
  const wakeRecognizerRef = useRef(null);
  const wakeWordActiveRef = useRef(true);
  const voiceStateRef = useRef("disabled");
  const audioActiveRef = useRef(false);
  const isSpeakingRef = useRef(false);
  const isListeningRef = useRef(false);
  const audioCtxRef = useRef(null);
  const mediaStreamRef = useRef(null);
  const processorRef = useRef(null);
  const userAudioChunksRef = useRef([]);
  const ringBufferRef = useRef([]);
  const isSpottingWakeRef = useRef(false);
  const isRecordingUserRef = useRef(false);
  const lastVoiceTimeRef = useRef(0);
  const sendMessageRef = useRef(null);
  const startWakeWordSpotterRef = useRef(null);
  const startAudioPipelineRef = useRef(null);
  const activeTurnIdRef = useRef(0);
  const activeAbortControllerRef = useRef(null);
  const sentenceQueueRef = useRef([]);
  const bargeInFramesRef = useRef(0);
  const interruptSpeechRef = useRef(null);

  // Sync refs & DOM themes
  useEffect(() => {
    wakeWordActiveRef.current = wakeWordEnabled;
  }, [wakeWordEnabled]);

  // Local AI lifecycle polling
  useEffect(() => {
    let isMounted = true;
    let timer = null;

    async function checkLlmStatus() {
      try {
        const res = await fetch(`${API}/api/llm/status`, { cache: "no-store" });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();
        if (isMounted) {
          setLocalAiStatus(data.status || "Connecting to Ollama…");
          setLocalAiReady(Boolean(data.ready));
          setLocalAiError(data.error || null);
        }
      } catch {
        if (isMounted) {
          setLocalAiStatus("Connecting to Ollama…");
          setLocalAiReady(false);
          setLocalAiError("Connecting to Cortex backend…");
        }
      } finally {
        if (isMounted) {
          const interval = localAiReady ? 5000 : 1500;
          timer = setTimeout(checkLlmStatus, interval);
        }
      }
    }

    checkLlmStatus();
    return () => {
      isMounted = false;
      if (timer) clearTimeout(timer);
    };
  }, [localAiReady]);

  useEffect(() => {
    voiceStateRef.current = voiceState;
  }, [voiceState]);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  useEffect(() => {
    document.documentElement.setAttribute("data-reduced-motion", reducedMotion ? "true" : "false");
  }, [reducedMotion]);

  // Auto-scroll turns
  useEffect(() => {
    turnsEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [turns, task]);

  // IPC: sync HUD window
  useEffect(() => {
    if (!task) return;
    if (["running", "executing"].includes(task.status)) {
      if (cortexBridge) cortexBridge.showHud({ intent: task.intent, steps: task.auditTrail });
      else if (ipc) ipc.send("hud-show", { intent: task.intent, steps: task.auditTrail });
    } else {
      if (cortexBridge) cortexBridge.hideHud();
      else if (ipc) ipc.send("hud-hide");
    }
  }, [task]);

  // IPC: sync window mode (floating assistant vs full workspace) and compact pill
  useEffect(() => {
    if (cortexBridge) {
      const unsubMode = cortexBridge.onWindowModeChanged((mode) => setIsFloating(mode === "floating"));
      const unsubCompact = cortexBridge.onFloatingCompactChanged ? cortexBridge.onFloatingCompactChanged((compact) => setIsCompact(Boolean(compact))) : null;
      cortexBridge.getWindowMode().then(mode => {
        if (mode === "floating") setIsFloating(true);
      }).catch(() => { });
      if (cortexBridge.getFloatingCompact) {
        cortexBridge.getFloatingCompact().then(comp => {
          if (comp) setIsCompact(true);
        }).catch(() => { });
      }
      return () => {
        if (unsubMode) unsubMode();
        if (unsubCompact) unsubCompact();
      };
    }
    if (!ipc) return;
    const onModeChanged = (_, mode) => setIsFloating(mode === "floating");
    const onCompactChanged = (_, comp) => setIsCompact(Boolean(comp));
    ipc.on("window-mode-changed", onModeChanged);
    ipc.on("floating-compact-changed", onCompactChanged);
    ipc.invoke("get-window-mode").then(mode => {
      if (mode === "floating") setIsFloating(true);
    }).catch(() => { });
    return () => {
      ipc.removeListener("window-mode-changed", onModeChanged);
      ipc.removeListener("floating-compact-changed", onCompactChanged);
    };
  }, []);

  function toggleFloatingMode() {
    const next = !isFloating;
    setIsFloating(next);
    if (!next) {
      setIsCompact(false);
      if (cortexBridge?.setFloatingCompact) cortexBridge.setFloatingCompact(false);
      else if (ipc) ipc.send("set-floating-compact", false);
    }
    if (cortexBridge) {
      cortexBridge.setWindowMode(next ? "floating" : "standard");
    } else if (ipc) {
      ipc.send("set-window-mode", next ? "floating" : "standard");
    }
  }

  function toggleCompactMode() {
    if (!isFloating) return;
    const next = !isCompact;
    setIsCompact(next);
    if (cortexBridge?.setFloatingCompact) {
      cortexBridge.setFloatingCompact(next);
    } else if (ipc) {
      ipc.send("set-floating-compact", next);
    }
  }

  // Global keyboard shortcuts (⌘K for palette, ⌘, for settings, Esc to stop speaking)
  useEffect(() => {
    function onKeyDown(e) {
      if ((e.metaKey || e.ctrlKey) && e.key === "k") {
        e.preventDefault();
        setPaletteOpen(p => !p);
      } else if ((e.metaKey || e.ctrlKey) && e.key === ",") {
        e.preventDefault();
        setSettingsOpen(s => !s);
      } else if (e.key === "Escape") {
        if (voiceState === "speaking" || isSpeakingRef.current || voiceState === "thinking" || voiceState === "transcribing") {
          interruptSpeech();
        } else if (paletteOpen) {
          setPaletteOpen(false);
        } else if (settingsOpen) {
          setSettingsOpen(false);
        } else if (editModalOpen) {
          setEditModalOpen(false);
        }
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [voiceState, paletteOpen, settingsOpen, editModalOpen]);

  // ─── Audio Chimes ───────────────────────────────────────────────────────────
  function playChime(type = "activate") {
    if (!chimesEnabled) return;
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;
      const ctx = new AudioCtx();
      const now = ctx.currentTime;
      if (type === "activate") {
        [523.25, 659.25, 783.99].forEach((freq, idx) => {
          const osc = ctx.createOscillator(); const gain = ctx.createGain();
          osc.type = "sine"; osc.frequency.setValueAtTime(freq, now + idx * 0.06);
          gain.gain.setValueAtTime(0, now + idx * 0.06);
          gain.gain.linearRampToValueAtTime(0.12, now + idx * 0.06 + 0.02);
          gain.gain.exponentialRampToValueAtTime(0.001, now + idx * 0.06 + 0.24);
          osc.connect(gain); gain.connect(ctx.destination);
          osc.start(now + idx * 0.06); osc.stop(now + idx * 0.06 + 0.26);
        });
      } else if (type === "deactivate") {
        [659.25, 523.25].forEach((freq, idx) => {
          const osc = ctx.createOscillator(); const gain = ctx.createGain();
          osc.type = "sine"; osc.frequency.setValueAtTime(freq, now + idx * 0.07);
          gain.gain.setValueAtTime(0, now + idx * 0.07);
          gain.gain.linearRampToValueAtTime(0.09, now + idx * 0.07 + 0.02);
          gain.gain.exponentialRampToValueAtTime(0.001, now + idx * 0.07 + 0.20);
          osc.connect(gain); gain.connect(ctx.destination);
          osc.start(now + idx * 0.07); osc.stop(now + idx * 0.07 + 0.22);
        });
      } else if (type === "success") {
        [587.33, 880.00].forEach((freq) => {
          const osc = ctx.createOscillator(); const gain = ctx.createGain();
          osc.type = "sine"; osc.frequency.setValueAtTime(freq, now);
          gain.gain.setValueAtTime(0.1, now);
          gain.gain.exponentialRampToValueAtTime(0.001, now + 0.32);
          osc.connect(gain); gain.connect(ctx.destination);
          osc.start(now); osc.stop(now + 0.34);
        });
      } else if (type === "wake") {
        [783.99, 1046.50].forEach((freq, idx) => {
          const osc = ctx.createOscillator(); const gain = ctx.createGain();
          osc.type = "sine"; osc.frequency.setValueAtTime(freq, now + idx * 0.08);
          gain.gain.setValueAtTime(0, now + idx * 0.08);
          gain.gain.linearRampToValueAtTime(0.12, now + idx * 0.08 + 0.02);
          gain.gain.exponentialRampToValueAtTime(0.001, now + idx * 0.08 + 0.26);
          osc.connect(gain); gain.connect(ctx.destination);
          osc.start(now + idx * 0.08); osc.stop(now + idx * 0.08 + 0.28);
        });
      } else if (type === "alert") {
        [440, 554.37].forEach((freq, idx) => {
          const osc = ctx.createOscillator(); const gain = ctx.createGain();
          osc.type = "triangle"; osc.frequency.setValueAtTime(freq, now + idx * 0.1);
          gain.gain.setValueAtTime(0.08, now + idx * 0.1);
          gain.gain.exponentialRampToValueAtTime(0.001, now + idx * 0.1 + 0.16);
          osc.connect(gain); gain.connect(ctx.destination);
          osc.start(now + idx * 0.1); osc.stop(now + idx * 0.1 + 0.18);
        });
      }
    } catch { }
  }

  // ─── Audio Helpers ──────────────────────────────────────────────────────────
  function downsampleBuffer(buffer, sampleRate, outSampleRate = 16000) {
    if (outSampleRate === sampleRate) return buffer;
    const ratio = sampleRate / outSampleRate;
    const newLen = Math.round(buffer.length / ratio);
    const result = new Float32Array(newLen);
    let rOff = 0, bOff = 0;
    while (rOff < result.length) {
      const nextBOff = Math.round((rOff + 1) * ratio);
      let accum = 0, count = 0;
      for (let i = bOff; i < nextBOff && i < buffer.length; i++) { accum += buffer[i]; count++; }
      result[rOff] = count ? accum / count : buffer[bOff];
      rOff++; bOff = nextBOff;
    }
    return result;
  }

  function encodeWAV(samples, sampleRate = 16000) {
    const buf = new ArrayBuffer(44 + samples.length * 2);
    const view = new DataView(buf);
    const ws = (v, off, str) => { for (let i = 0; i < str.length; i++) v.setUint8(off + i, str.charCodeAt(i)); };
    ws(view, 0, "RIFF"); view.setUint32(4, 36 + samples.length * 2, true);
    ws(view, 8, "WAVE"); ws(view, 12, "fmt ");
    view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
    view.setUint32(24, sampleRate, true); view.setUint32(28, sampleRate * 2, true);
    view.setUint16(32, 2, true); view.setUint16(34, 16, true);
    ws(view, 36, "data"); view.setUint32(40, samples.length * 2, true);
    let off = 44;
    for (let i = 0; i < samples.length; i++, off += 2) {
      const s = Math.max(-1, Math.min(1, samples[i]));
      view.setInt16(off, s < 0 ? s * 0x8000 : s * 0x7FFF, true);
    }
    return new Blob([view], { type: "audio/wav" });
  }

  // ─── Speak Response with Natural Voice & Interruption Support ───────────────
  const interruptSpeech = useCallback(() => {
    activeTurnIdRef.current += 1;
    if (activeAbortControllerRef.current) {
      try { activeAbortControllerRef.current.abort(); } catch { }
      activeAbortControllerRef.current = null;
    }
    if (window._cortexNativeAudio) {
      try { window._cortexNativeAudio.pause(); } catch { }
      window._cortexNativeAudio = null;
    }
    if ("speechSynthesis" in window) {
      try { window.speechSynthesis.cancel(); } catch { }
    }
    if (window._speechSafetyTimeout) clearTimeout(window._speechSafetyTimeout);
    sentenceQueueRef.current = [];
    window._cortexSentenceQueue = [];
    isSpeakingRef.current = false;
    bargeInFramesRef.current = 0;

    // Propagate cancellation to backend to cancel active Ollama generation
    try {
      fetch(`${API}/chat/cancel`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ turn_id: `turn_${activeTurnIdRef.current}` }),
      }).catch(() => { });
    } catch { }

    if (audioActiveRef.current) {
      setVoiceState("standby");
      setAssistant("Listening or tap to speak…");
    } else {
      setVoiceState("disabled");
    }
  }, []);
  interruptSpeechRef.current = interruptSpeech;

  function fallbackWebSpeech(speech, langCode, onDone) {
    if (!("speechSynthesis" in window)) { if (onDone) onDone(); return; }
    try {
      const utterance = new SpeechSynthesisUtterance(speech);
      utterance.rate = speakingRate || 1.0;
      utterance.pitch = 1.02;

      const targetBcp = LANG_META[langCode]?.bcp || "en-US";
      const voices = window.speechSynthesis.getVoices();

      let chosen = null;
      if (langCode !== "en") {
        chosen =
          voices.find(v => v.lang === targetBcp && (v.name.includes("Enhanced") || v.name.includes("Premium"))) ||
          voices.find(v => v.lang === targetBcp) ||
          voices.find(v => v.lang.startsWith(langCode));
      }
      if (!chosen) {
        chosen =
          voices.find(v => v.lang.startsWith("en") && (v.name.includes("Enhanced") || v.name.includes("Premium") || v.name.includes("Natural"))) ||
          voices.find(v => v.lang.startsWith("en") && (v.name.includes("Samantha") || v.name.includes("Ava") || v.name.includes("Daniel") || v.name.includes("Serena"))) ||
          voices.find(v => v.lang.startsWith("en"));
      }

      if (chosen) {
        utterance.voice = chosen;
        utterance.lang = chosen.lang;
      }

      let finished = false;
      const handleEnd = () => {
        if (finished) return;
        finished = true;
        isSpeakingRef.current = false;
        if (window._speechSafetyTimeout) clearTimeout(window._speechSafetyTimeout);
        if (audioActiveRef.current) {
          setVoiceState("standby");
          setAssistant("Listening or tap to speak…");
        } else {
          setVoiceState("disabled");
        }
        if (onDone) onDone();
      };

      utterance.onend = handleEnd;
      utterance.onerror = handleEnd;
      window._cortexUtterance = utterance;
      const maxDur = Math.max(3000, speech.length * 110);
      window._speechSafetyTimeout = setTimeout(handleEnd, maxDur);
      window.speechSynthesis.speak(utterance);
    } catch {
      isSpeakingRef.current = false;
      if (audioActiveRef.current) {
        setVoiceState("standby");
      }
      if (onDone) onDone();
    }
  }

  function speakText(text, langCode = "en", onDone, targetTurnId = null) {
    if (targetTurnId !== null && targetTurnId !== activeTurnIdRef.current) {
      if (onDone) onDone();
      return;
    }
    try {
      if (window._cortexNativeAudio) {
        try { window._cortexNativeAudio.pause(); } catch { }
        window._cortexNativeAudio = null;
      }
      if ("speechSynthesis" in window) {
        try { window.speechSynthesis.cancel(); } catch { }
      }
      isSpeakingRef.current = true;
      setVoiceState("speaking");

      let decoded = text || "";
      if (decoded.includes("&")) {
        try {
          const doc = new DOMParser().parseFromString(decoded, "text/html");
          decoded = doc.body.textContent || decoded;
        } catch { }
      }

      let speech = decoded
        .replace(/```[\s\S]*?```/g, "")
        .replace(/`([^`]+)`/g, "$1")
        .replace(/https?:\/\/\S+/g, "")
        .replace(/[*_#~>[\]]/g, "")
        .replace(/^\s*[-•*]\s+/gm, "")
        .replace(/^\s*\d+\.\s+/gm, "")
        .replace(/\s+/g, " ")
        .trim();

      if (decoded.includes("Draft created and saved to your mailbox") || decoded.includes("Draft prepared")) {
        const toMatch = decoded.match(/To:\s*([^\n]+)/);
        const toName = toMatch ? toMatch[1].trim() : "the recipient";
        speech = `I have prepared an email draft for ${toName}. Please review and approve it below.`;
      }

      if (!speech) {
        isSpeakingRef.current = false;
        if (audioActiveRef.current) {
          setVoiceState("standby");
        }
        if (onDone) onDone();
        return;
      }

      // Route to local backend /tts (100% on-device macOS speech synthesizer)
      try {
        const ttsUrl = `${API}/tts?text=${encodeURIComponent(speech.slice(0, 500))}&lang=${encodeURIComponent(langCode)}`;
        const audio = new Audio(ttsUrl);
        window._cortexNativeAudio = audio;

        let nativeFinished = false;
        const handleNativeDone = () => {
          if (nativeFinished) return;
          nativeFinished = true;
          isSpeakingRef.current = false;
          window._cortexNativeAudio = null;
          if (window._speechSafetyTimeout) clearTimeout(window._speechSafetyTimeout);
          if (audioActiveRef.current) {
            setVoiceState("standby");
            setAssistant("Listening or tap to speak…");
          } else {
            setVoiceState("disabled");
          }
          if (onDone) onDone();
        };

        audio.onended = handleNativeDone;
        audio.onerror = () => fallbackWebSpeech(speech, langCode, onDone);
        const playPromise = audio.play();
        if (playPromise !== undefined) {
          playPromise.catch(() => fallbackWebSpeech(speech, langCode, onDone));
        }
        const maxDur = Math.max(4000, speech.length * 150);
        window._speechSafetyTimeout = setTimeout(handleNativeDone, maxDur);
        return;
      } catch {
        fallbackWebSpeech(speech, langCode, onDone);
        return;
      }
    } catch {
      isSpeakingRef.current = false;
      if (audioActiveRef.current) {
        setVoiceState("standby");
      }
      if (onDone) onDone();
    }
  }

  // ─── Local Voice Spotter (Zero external cloud speech recognition) ───────────
  const stopWakeWordSpotter = useCallback(() => {
    isSpottingWakeRef.current = false;
  }, []);

  const startWakeWordSpotter = useCallback(() => {
    isSpottingWakeRef.current = true;
  }, []);
  startWakeWordSpotterRef.current = startWakeWordSpotter;

  // ─── Send Message (Voice or Text Parity with Sentence-Level Streaming TTS) ──
  const sendMessage = useCallback(async (source = "text", override = "") => {
    const text = (override || message).trim();
    if (!text) return;

    // Increment turn token to invalidate any previous in-flight requests or sentence playback
    activeTurnIdRef.current += 1;
    const currentTurnNumber = activeTurnIdRef.current;

    // Cancel prior network request and reset sentence queue
    if (activeAbortControllerRef.current) {
      try { activeAbortControllerRef.current.abort(); } catch { }
    }
    const abortController = new AbortController();
    activeAbortControllerRef.current = abortController;
    sentenceQueueRef.current = [];

    setVoiceState("thinking");
    setLoading(true);
    setMessage("");
    setAssistant("…");

    const turnId = Date.now();
    const newTurn = {
      id: turnId,
      source,
      query: text,
      response: "…",
      task: null,
      timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
    };

    setTurns(prev => [...prev, newTurn]);

    try {
      let finalMessage = "";
      let finalTask = null;
      let lang = "en";

      const streamRes = await fetch(`${API}/chat/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: text,
          source,
          preferred_language: preferredLang,
          turn_id: `turn_${currentTurnNumber}`,
        }),
        signal: abortController.signal,
      });

      if (streamRes.ok && streamRes.body) {
        const reader = streamRes.body.getReader();
        const decoder = new TextDecoder("utf-8");
        let accumulated = "";
        let buffer = "";

        // Sentence-level incremental TTS accumulator
        let sentenceBuffer = "";
        let isProcessingSentenceQueue = false;

        const processSentenceQueue = async () => {
          if (isProcessingSentenceQueue) return;
          isProcessingSentenceQueue = true;
          while (sentenceQueueRef.current.length > 0) {
            if (currentTurnNumber !== activeTurnIdRef.current) break;
            const nextSentence = sentenceQueueRef.current.shift();
            if (nextSentence) {
              await new Promise((resolve) => {
                if (currentTurnNumber !== activeTurnIdRef.current) {
                  resolve();
                  return;
                }
                speakText(nextSentence, lang, resolve, currentTurnNumber);
              });
            }
          }
          isProcessingSentenceQueue = false;
        };

        while (true) {
          if (currentTurnNumber !== activeTurnIdRef.current) {
            try { await reader.cancel(); } catch { }
            break;
          }
          const { done, value } = await reader.read();
          if (done) break;
          if (currentTurnNumber !== activeTurnIdRef.current) {
            try { await reader.cancel(); } catch { }
            break;
          }
          buffer += decoder.decode(value, { stream: true });
          const lines = buffer.split("\n");
          buffer = lines.pop() || "";

          for (const line of lines) {
            if (currentTurnNumber !== activeTurnIdRef.current) break;
            const trimmed = line.trim();
            if (trimmed.startsWith("data: ")) {
              try {
                const event = JSON.parse(trimmed.slice(6));
                if (event.token) {
                  accumulated += event.token;
                  setAssistant(accumulated);
                  setTurns(prev => prev.map(t => t.id === turnId ? { ...t, response: accumulated } : t));

                  // Incremental sentence chunking for voice responses
                  if (source === "voice" || audioActiveRef.current) {
                    sentenceBuffer += event.token;
                    // Match sentence terminators (.?! or newline) followed by space
                    const sentenceMatch = sentenceBuffer.match(/^(.*?[\.\?\!\n]+)\s+(.*)$/s);
                    if (sentenceMatch) {
                      const completedSentence = sentenceMatch[1].trim();
                      sentenceBuffer = sentenceMatch[2] || "";
                      if (completedSentence.length > 4) {
                        sentenceQueueRef.current.push(completedSentence);
                        processSentenceQueue();
                      }
                    }
                  }
                }
                if (event.done) {
                  finalMessage = event.message || accumulated;
                  finalTask = event.task || null;
                  lang = event.task?.language || "en";

                  // Flush remaining sentence buffer
                  if ((source === "voice" || audioActiveRef.current) && sentenceBuffer.trim()) {
                    sentenceQueueRef.current.push(sentenceBuffer.trim());
                    sentenceBuffer = "";
                    processSentenceQueue();
                  }
                }
              } catch (_) { }
            }
          }
        }
        if (!finalMessage) finalMessage = accumulated;
      } else {
        // Fallback to synchronous /chat endpoint
        const fallbackRes = await fetch(`${API}/chat`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ message: text, source, preferred_language: preferredLang }),
          signal: abortController.signal,
        });
        const data = await fallbackRes.json();
        finalMessage = data.message;
        finalTask = data.task || null;
        lang = data.task?.language || "en";
      }

      // Check if this turn was superseded while processing
      if (currentTurnNumber !== activeTurnIdRef.current) {
        return;
      }

      setDetectedLang(lang);
      setAssistant(finalMessage);
      setTask(finalTask);

      setTurns(prev => prev.map(t => t.id === turnId ? {
        ...t,
        response: finalMessage,
        task: finalTask,
        language: lang,
      } : t));

      if (finalTask?.requiresApproval && (finalTask?.status === "waiting_approval" || finalTask?.status === "awaiting_approval")) {
        setVoiceState("confirming");
        playChime("alert");
      } else if (finalTask?.status === "completed") {
        playChime("success");
      }

      // If text turn or single-shot, ensure full text is spoken if sentence queue did not process
      if (source !== "voice" && !audioActiveRef.current) {
        setVoiceState("speaking");
        speakText(finalMessage, lang, () => {
          if (finalTask?.requiresApproval && (finalTask?.status === "waiting_approval" || finalTask?.status === "awaiting_approval")) {
            setVoiceState("confirming");
          } else {
            setVoiceState("disabled");
          }
        }, currentTurnNumber);
      }
    } catch (err) {
      if (err?.name === "AbortError" || currentTurnNumber !== activeTurnIdRef.current) {
        // Intentional turn cancellation or barge-in: clean return without error toast
        return;
      }
      const errMsg = "Could not connect to Cortex. Please ensure the backend server is running.";
      setAssistant(`⚠ ${errMsg}`);
      setTurns(prev => prev.map(t => t.id === turnId ? { ...t, response: errMsg } : t));
      speakText(errMsg, "en", undefined, currentTurnNumber);
    } finally {
      if (currentTurnNumber === activeTurnIdRef.current) {
        setLoading(false);
      }
    }
  }, [message, audioEnabled]);
  sendMessageRef.current = sendMessage;

  // ─── Audio Recording & VAD (AudioWorklet + Silero VAD Alignment) ────────────
  const workletNodeRef = useRef(null);

  const stopAudioPipeline = useCallback(() => {
    isListeningRef.current = false;
    isRecordingUserRef.current = false;
    setListening(false);
    if (workletNodeRef.current) {
      try { workletNodeRef.current.disconnect(); } catch { }
      workletNodeRef.current = null;
    }
    if (processorRef.current) { try { processorRef.current.disconnect(); } catch { } processorRef.current = null; }
    if (audioCtxRef.current) { try { audioCtxRef.current.close(); } catch { } audioCtxRef.current = null; }
    if (mediaStreamRef.current) { try { mediaStreamRef.current.getTracks().forEach(t => t.stop()); } catch { } mediaStreamRef.current = null; }
  }, []);

  const sendAudioChunk = useCallback(async (chunks, sampleRate) => {
    if (!chunks || chunks.length === 0) return;
    let totalLen = 0;
    for (const c of chunks) totalLen += c.length;
    if (totalLen < 6000) {
      if (voiceStateRef.current === "capturing") {
        setAssistant("Didn't catch that — please speak a bit longer.");
        if (audioActiveRef.current) {
          setVoiceState("standby");
        } else {
          setVoiceState("disabled");
        }
      }
      return;
    }

    const merged = new Float32Array(totalLen);
    let offset = 0;
    for (const c of chunks) { merged.set(c, offset); offset += c.length; }

    const wavBlob = encodeWAV(downsampleBuffer(merged, sampleRate, 16000), 16000);

    // If we were in standby listening for wake phrase, route through /wake_word_detect first
    if (wakeWordActiveRef.current && voiceStateRef.current === "standby") {
      try {
        const spotRes = await fetch(`${API}/wake_word_detect`, {
          method: "POST",
          headers: { "Content-Type": "audio/wav" },
          body: wavBlob,
        });
        if (spotRes.ok) {
          const spotData = await spotRes.json();
          if (spotData.detected) {
            console.log("[cortex] Wake phrase detected locally via Metal Whisper! Confidence:", spotData.confidence);
            playChime("wake");
            setVoiceState("wake_detected");

            if (spotData.has_command && spotData.cleaned_command && sendMessageRef.current) {
              // Seamless single-breath execution: "Hey Cortex, what time is it?"
              setVoiceState("thinking");
              sendMessageRef.current("voice", spotData.cleaned_command);
              return;
            } else {
              // Wake phrase only: "Hey Cortex" -> transition to capturing
              setTimeout(() => {
                if (audioActiveRef.current) {
                  setVoiceState("capturing");
                  setAssistant("Listening — speak your request…");
                }
              }, 400);
              return;
            }
          }
        }
      } catch (spotErr) {
        console.warn("[cortex] Wake spotter check error:", spotErr);
      }
    }

    setVoiceState("transcribing");
    setLoading(true);
    setAssistant("Transcribing audio (whisper.cpp-metal)…");

    try {
      // Step 1: Local on-device STT with Metal-accelerated whisper.cpp
      const res = await fetch(`${API}/audio_chat`, {
        method: "POST",
        headers: { "Content-Type": "audio/wav" },
        body: wavBlob,
      });
      const data = await res.json();
      const transcript = (data.transcript || "").trim();

      if (transcript && sendMessageRef.current) {
        // Step 2: Route confirmed final transcript directly into streaming chat engine
        sendMessageRef.current("voice", transcript);
      } else {
        setAssistant("I didn't catch that — could you say it again?");
        setVoiceState("standby");
        setLoading(false);
      }
    } catch {
      setAssistant("Could not connect to Cortex brain.");
      if (audioActiveRef.current) {
        setVoiceState("standby");
      }
      setLoading(false);
    }
  }, [playChime]);

  const startAudioPipeline = useCallback(async () => {
    if (!audioActiveRef.current) return;
    stopAudioPipeline();
    stopWakeWordSpotter();
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true }
      });
      setMicBlocked(false);
      mediaStreamRef.current = stream;
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      const ctx = new AudioCtx();
      audioCtxRef.current = ctx;
      const source = ctx.createMediaStreamSource(stream);

      const handleAudioSamples = (inputData) => {
        if (!audioActiveRef.current) return;
        const currentSample = new Float32Array(inputData);

        // ── 1-Second Sliding Ring Buffer for Pre-Roll Preservation ──────────
        // Keep up to ctx.sampleRate samples (~1.0s)
        ringBufferRef.current.push(currentSample);
        let ringLen = 0;
        for (let i = ringBufferRef.current.length - 1; i >= 0; i--) {
          ringLen += ringBufferRef.current[i].length;
          if (ringLen > ctx.sampleRate) {
            ringBufferRef.current = ringBufferRef.current.slice(i);
            break;
          }
        }

        let sum = 0;
        for (let i = 0; i < inputData.length; i++) sum += inputData[i] * inputData[i];
        const rms = Math.sqrt(sum / inputData.length);

        // Adaptive Acoustic Gating for Full-Duplex & Anti-Self-Interruption
        // When Cortex speaks, speaker audio leaks into mic at ~0.015-0.028 RMS.
        // During playback, raise threshold to 0.038 and require sustained energy across 2 frames (~60-120ms).
        const isSpeaking = isSpeakingRef.current || voiceStateRef.current === "speaking";
        const threshold = isSpeaking ? 0.038 : 0.014;

        if (rms > threshold) {
          if (isSpeaking) {
            bargeInFramesRef.current += 1;
            if (bargeInFramesRef.current >= 2) {
              console.log("[cortex voice] User barge-in detected! Stopping audio playback & cancelling turn.");
              if (interruptSpeechRef.current) {
                interruptSpeechRef.current();
              }
              isRecordingUserRef.current = true;
              userAudioChunksRef.current = [];
              setListening(true);
              setVoiceState("capturing");
              setAssistant("Listening to your interruption…");
              userAudioChunksRef.current.push(currentSample);
              lastVoiceTimeRef.current = Date.now();
              return;
            }
          } else {
            bargeInFramesRef.current = 0;
            if (!isRecordingUserRef.current) {
              isRecordingUserRef.current = true;
              // Include the 1-second pre-roll ring buffer so speech onset is never clipped
              userAudioChunksRef.current = [...ringBufferRef.current];
              setListening(true);
              setVoiceState("capturing");
              setAssistant("Listening…");
            } else {
              userAudioChunksRef.current.push(currentSample);
            }
            lastVoiceTimeRef.current = Date.now();
          }
        } else {
          bargeInFramesRef.current = 0;
          if (isRecordingUserRef.current) {
            userAudioChunksRef.current.push(currentSample);
            // Configurable endpoint detection timeout (380ms trailing silence for natural responsiveness)
            if (Date.now() - lastVoiceTimeRef.current > 380) {
              isRecordingUserRef.current = false;
              setListening(false);
              const recorded = [...userAudioChunksRef.current];
              userAudioChunksRef.current = [];
              sendAudioChunk(recorded, ctx.sampleRate);
            }
          }
        }
      };

      // Modern AudioWorkletNode implementation
      const WORKLET_PROCESSOR_CODE = `
        class CortexAudioProcessor extends AudioWorkletProcessor {
          process(inputs, outputs, parameters) {
            const input = inputs[0];
            if (input && input.length > 0) {
              this.port.postMessage(input[0]);
            }
            return true;
          }
        }
        registerProcessor('cortex-audio-processor', CortexAudioProcessor);
      `;

      let workletRegistered = false;
      try {
        const blob = new Blob([WORKLET_PROCESSOR_CODE], { type: "application/javascript" });
        const workletUrl = URL.createObjectURL(blob);
        await ctx.audioWorklet.addModule(workletUrl);
        URL.revokeObjectURL(workletUrl);

        const workletNode = new AudioWorkletNode(ctx, "cortex-audio-processor");
        workletNodeRef.current = workletNode;
        workletNode.port.onmessage = (e) => handleAudioSamples(e.data);

        source.connect(workletNode);
        const silentGain = ctx.createGain();
        silentGain.gain.value = 0;
        workletNode.connect(silentGain);
        silentGain.connect(ctx.destination);
        workletRegistered = true;
      } catch (workletErr) {
        console.warn("[cortex] AudioWorklet fallback to ScriptProcessor:", workletErr);
      }

      // Resilient fallback to ScriptProcessorNode if AudioWorklet unavailable
      if (!workletRegistered) {
        const processor = ctx.createScriptProcessor(2048, 1, 1);
        processorRef.current = processor;
        processor.onaudioprocess = (e) => handleAudioSamples(e.inputBuffer.getChannelData(0));
        source.connect(processor);
        const silentGain = ctx.createGain();
        silentGain.gain.value = 0;
        processor.connect(silentGain);
        silentGain.connect(ctx.destination);
      }

      isListeningRef.current = true;
      setVoiceState("capturing");
      setAssistant("Listening — speak your request…");
    } catch (err) {
      console.warn("Microphone access failed:", err);
      audioActiveRef.current = false;
      setAudioEnabled(false);
      setVoiceState("disabled");
      setMicBlocked(true);
      setAssistant("Microphone access blocked. Click mic to retry, or grant permissions in System Settings.");
    }
  }, [stopAudioPipeline, stopWakeWordSpotter, sendAudioChunk]);
  startAudioPipelineRef.current = startAudioPipeline;

  // ─── Toggle Voice Audio ─────────────────────────────────────────────────────
  async function toggleAudio() {
    if (audioEnabled) {
      playChime("deactivate");
      audioActiveRef.current = false;
      setAudioEnabled(false);
      setVoiceState("disabled");
      stopWakeWordSpotter();
      stopAudioPipeline();
      interruptSpeech();
      setAssistant("Voice assistant deactivated.");
    } else {
      playChime("activate");
      audioActiveRef.current = true;
      setAudioEnabled(true);
      setVoiceState("standby");
      setAssistant("Hands-free activated. Speak anytime or tap mic!");
      startAudioPipeline();
      speakText("I'm ready. You can speak anytime.", "en");
    }
  }

  // ─── Voice Mic Handler (Push-to-Talk / Interrupt) ───────────────────────────
  function handleMicClick() {
    if (!audioEnabled || micBlocked) {
      toggleAudio();
      return;
    }
    if (voiceState === "speaking" || isSpeakingRef.current || voiceState === "thinking" || voiceState === "transcribing") {
      interruptSpeech();
      return;
    }
    if (voiceState === "capturing" || isRecordingUserRef.current) {
      stopAudioPipeline();
      return;
    }
    stopWakeWordSpotter();
    playChime("wake");
    setVoiceState("capturing");
    setAssistant("Listening to your request…");
    startAudioPipeline();
  }
  const handleOrbClick = handleMicClick;

  // ─── Cryptographic Action Approval / Rejection ──────────────────────────────
  async function decide(approved, explicitHash = null) {
    if (!task) return;
    approved ? playChime("success") : playChime("deactivate");
    try {
      const hashToSend = explicitHash || task.params?.approval_hash || null;
      const res = await fetch(`${API}/tasks/${task.id}/approve`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          approved,
          approval_hash: hashToSend,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setAssistant(`Approval error: ${data.detail || "Action rejected by security policy."}`);
        playChime("alert");
        return;
      }
      setTask(data);
      const lang = data.language || detectedLang || "en";
      const msg = approved ? "Approved. Executing action now." : "Action rejected.";
      setAssistant(msg);
      speakText(msg, lang, () => {
        setAssistant("Listening — speak anytime…");
      });
    } catch (err) {
      console.error("Approval request failed:", err);
      setAssistant("Error connecting to server for approval.");
      playChime("alert");
    }
  }

  // ─── Server-Verified Draft Editing ──────────────────────────────────────────
  async function handleSaveEdit({ recipient, subject, body, attachments, sender_account, cc, bcc }) {
    if (!task) return;
    const attList = typeof attachments === "string"
      ? attachments.split(",").map(s => s.trim()).filter(Boolean)
      : (attachments || []);
    const ccList = typeof cc === "string"
      ? cc.split(",").map(s => s.trim()).filter(Boolean)
      : (cc || []);
    const bccList = typeof bcc === "string"
      ? bcc.split(",").map(s => s.trim()).filter(Boolean)
      : (bcc || []);
    const res = await fetch(`${API}/tasks/${task.id}/edit`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        recipient,
        subject,
        body,
        attachments: attList,
        sender_account: sender_account || task.params?.sender_account,
        cc: ccList,
        bcc: bccList
      }),
    });
    if (res.ok) {
      const updated = await res.json();
      setTask(updated.task || updated);
      setAssistant("Draft updated! Cryptographic approval hash recalculated. Review the revised draft and approve to send.");
      setEditModalOpen(false);
      playChime("success");
      return updated;
    } else {
      const err = await res.json().catch(() => ({}));
      setAssistant(`Failed to update draft: ${err.detail || "Server error"}`);
      playChime("alert");
      throw new Error(err.detail || "Edit failed");
    }
  }

  async function handleSaveAndApprove(fields) {
    const updated = await handleSaveEdit(fields);
    const newHash = updated?.task?.params?.approval_hash || updated?.params?.approval_hash;
    await decide(true, newHash);
  }

  async function handleComposerApproveSend(fields, isDirty) {
    if (isDirty) {
      await handleSaveAndApprove(fields);
    } else {
      await decide(true);
    }
  }

  async function handleComposerSave(fields) {
    await handleSaveEdit(fields);
  }

  // ─── Clear Session ──────────────────────────────────────────────────────────
  async function clearSession() {
    setTurns([]);
    setTask(null);
    setAssistant("Hey — I'm Cortex. What shall we do?");
    try {
      await fetch(`${API}/session/clear`, { method: "POST" });
    } catch { }
  }

  const currentLang = task?.language || detectedLang || "en";

  const isTaskWaitingApproval = Boolean(
    task?.requiresApproval && (task.status === "waiting_approval" || task.status === "awaiting_approval")
  );

  const getTaskStatusLabel = () => {
    if (!task) return null;
    const cmd = task.command ? String(task.command).replace(/_/g, " ") : "";
    if (isTaskWaitingApproval) {
      if (cmd.includes("mail")) return "Approval: Send Email";
      if (cmd.includes("whatsapp") || cmd.includes("message")) return "Approval: Send Message";
      return cmd ? `Approval: ${cmd}` : "Approval Required";
    }
    const status = task.status ? String(task.status).toLowerCase() : "";
    if (status === "executing" || status === "running") {
      if (cmd.includes("mail")) return "Drafting email…";
      if (cmd.includes("whatsapp") || cmd.includes("message")) return "Preparing message…";
      if (cmd.includes("search")) return "Searching…";
      if (cmd.includes("browser") || cmd.includes("url")) return "Opening browser…";
      return cmd ? `${cmd}…` : "Executing task…";
    }
    if (status === "verifying" || status === "observing") return "Verifying result…";
    if (status === "recovering") return "Recovering…";
    return null;
  };

  const taskStatusLabel = getTaskStatusLabel();

  return (
    <div className={`app ${isFloating ? "floating-mode" : ""} ${isFloating && isCompact ? "compact-mode" : ""}`}>
      {/* ── Mini-Pill Header Bar (Shown exclusively when floating & compact) ── */}
      {isFloating && isCompact ? (
        <div className="mini-pill-bar">
          <div className="mini-pill-drag-region">
            <div
              className={`mini-pill-orb ${voiceState}`}
              onClick={handleOrbClick}
              title={`Voice state: ${voiceState}. Click to toggle speech.`}
              role="button"
              tabIndex={0}
            />
            <div className="mini-pill-status">
              <span className={`mini-pill-status-dot ${isTaskWaitingApproval ? "waiting_approval" : voiceState}`} />
              <span className="mini-pill-status-text">
                {isTaskWaitingApproval
                  ? taskStatusLabel
                  : taskStatusLabel && (voiceState === "standby" || voiceState === "thinking" || voiceState === "disabled")
                    ? taskStatusLabel
                    : voiceState === "wake_detected" ? "Hey Cortex!" :
                      voiceState === "capturing" ? "Listening…" :
                        voiceState === "transcribing" ? "Transcribing…" :
                          voiceState === "thinking" ? "Thinking…" :
                            voiceState === "speaking" ? "Speaking…" :
                              voiceState === "confirming" ? "Action Approval" :
                                voiceState === "standby" ? "Standby" :
                                  "Voice Off"}
              </span>
            </div>
          </div>

          <div className="mini-pill-actions">
            {/* Quick Microphone Toggle */}
            <button
              className={`mini-pill-btn ${voiceState === "capturing" ? "active" : ""} ${audioEnabled && voiceState === "standby" ? "standby" : ""} ${micBlocked ? "mic-blocked" : ""}`}
              onClick={handleMicClick}
              title={
                micBlocked
                  ? "Microphone blocked — click to retry"
                  : voiceState === "capturing"
                    ? "Stop Listening"
                    : voiceState === "speaking"
                      ? "Stop speaking"
                      : voiceState === "thinking" || voiceState === "transcribing"
                        ? "Cancel"
                        : audioEnabled && voiceState === "standby"
                          ? "Push to Talk (standby)"
                          : "Enable audio"
              }
              aria-label="Toggle Microphone"
            >
              {micBlocked ? <MicOff size={14} /> : <Mic size={14} />}
            </button>

            {/* Expand to Full Floating Assistant / Expand to Review */}
            <button
              className={`mini-pill-btn expand-btn ${isTaskWaitingApproval ? "expand-review" : ""}`}
              onClick={toggleCompactMode}
              title={
                isTaskWaitingApproval
                  ? `Expand to Review (${taskStatusLabel || "Action Approval"})`
                  : "Expand Assistant (Chat, History & Tasks)"
              }
              aria-label={isTaskWaitingApproval ? "Expand to Review Action" : "Expand Assistant"}
            >
              <Maximize2 size={13} />
            </button>
          </div>
        </div>
      ) : null}

      {/* ── macOS Titlebar (Hidden in compact-mode) ── */}
      <div className="titlebar">
        <div className="titlebar-brand">
          <div className="titlebar-logo-orb" />
          <span className="titlebar-label">Cortex</span>
          <div className="titlebar-badge" style={{ display: "inline-flex", alignItems: "center", gap: "4px", padding: "2px 8px", background: "rgba(255,255,255,0.06)", borderRadius: "6px" }}>
            <Languages size={12} />
            <select
              value={preferredLang}
              onChange={e => setPreferredLang(e.target.value)}
              className="lang-select-titlebar"
              style={{
                background: "transparent",
                border: "none",
                color: "inherit",
                fontSize: "11px",
                fontWeight: "500",
                cursor: "pointer",
                outline: "none",
              }}
              title="Select preferred response/draft language"
            >
              <option value="auto" style={{ background: "#1e1e24", color: "#fff" }}>🌐 Auto ({LANG_META[currentLang]?.name || "en"})</option>
              <option value="en" style={{ background: "#1e1e24", color: "#fff" }}>English</option>
              <option value="kn" style={{ background: "#1e1e24", color: "#fff" }}>ಕನ್ನಡ (Kannada)</option>
              <option value="hi" style={{ background: "#1e1e24", color: "#fff" }}>हिन्दी (Hindi)</option>
              <option value="ta" style={{ background: "#1e1e24", color: "#fff" }}>தமிழ் (Tamil)</option>
              <option value="te" style={{ background: "#1e1e24", color: "#fff" }}>తెలుగు (Telugu)</option>
            </select>
          </div>
        </div>

        <div className="titlebar-actions">
          {/* Local AI Status Pill */}
          <div
            className={`local-ai-status-pill ${localAiReady ? "ready" : (localAiError ? "unavailable" : "loading")}`}
            title={localAiError ? `${localAiStatus}: ${localAiError}` : localAiStatus}
          >
            <span className="local-ai-status-dot" />
            <span>{localAiStatus}</span>
          </div>

          {/* Voice Status Pill */}
          <div className={`voice-status-pill ${voiceState}`}>
            <span className="voice-status-dot" />
            <span>
              {voiceState === "wake_detected" ? "Hey Cortex detected!" :
                voiceState === "capturing" ? "Listening to command…" :
                  voiceState === "transcribing" ? "Transcribing speech…" :
                    voiceState === "thinking" ? "Thinking…" :
                      voiceState === "speaking" ? "Speaking response…" :
                        voiceState === "confirming" ? "Awaiting your approval…" :
                          voiceState === "standby" ? (wakeWordEnabled ? "Hands-Free ('Hey Cortex')" : "Push-to-Talk Ready") :
                            "Voice Idle"}
            </span>
          </div>

          {/* Compact Mini-Pill Toggle (When in Floating Mode) */}
          {isFloating && (
            <button
              className="titlebar-btn"
              onClick={toggleCompactMode}
              title="Collapse to Mini-Pill"
              aria-label="Collapse to Mini-Pill"
            >
              <Minimize2 size={14} />
            </button>
          )}

          {/* Floating Assistant Mode Toggle */}
          <button
            className={`titlebar-btn ${isFloating ? "active" : ""}`}
            onClick={toggleFloatingMode}
            title={isFloating ? "Restore Standard Window (Full Workspace)" : "Pin as Floating Assistant (Always-on-top, ⌥Space to summon)"}
            aria-label="Toggle floating assistant window"
          >
            <Pin size={14} style={{ transform: isFloating ? "rotate(45deg)" : "none", transition: "transform 0.2s" }} />
          </button>

          {/* Theme Quick Toggle */}
          <button
            className="titlebar-btn"
            onClick={() => setTheme(t => t === "dark" ? "light" : "dark")}
            title={`Switch to ${theme === "dark" ? "Light" : "Dark"} theme`}
            aria-label="Toggle theme"
          >
            {theme === "dark" ? <Sun size={14} /> : <Moon size={14} />}
          </button>

          {/* Clear Session */}
          <button
            className="titlebar-btn"
            onClick={clearSession}
            title="Start new conversation session"
            aria-label="New session"
          >
            <History size={14} />
          </button>

          {/* Settings */}
          <button
            className="titlebar-btn"
            onClick={() => setSettingsOpen(true)}
            title="Open Settings (⌘,)"
            aria-label="Settings"
          >
            <Settings size={14} />
          </button>
        </div>
      </div>

      {/* ── Central Stage ── */}
      <div className="shell">
        <div className="stage">
          {/* Floating Stop Speaking / Cancel Pill when active */}
          {(voiceState === "speaking" || isSpeakingRef.current) && (
            <button className="stop-speaking-pill" onClick={interruptSpeech}>
              <VolumeX size={13} />
              <span>Stop Speaking (Esc)</span>
            </button>
          )}
          {(voiceState === "thinking" || voiceState === "transcribing") && (
            <button className="stop-speaking-pill" onClick={interruptSpeech}>
              <VolumeX size={13} />
              <span>Cancel {voiceState === "transcribing" ? "Transcribing" : "Thinking"} (Esc)</span>
            </button>
          )}

          {/* Conversation History Stream */}
          <div className="conversation-stream">
            {turns.length === 0 ? (
              <div className="empty-stage-container">
                <h1 className="stage-headline">How can I assist you today?</h1>
                {!localAiReady && (
                  <div className={`stage-status-notice ${localAiError ? "unavailable" : "loading"}`}>
                    <span className="stage-status-dot" />
                    <span className="stage-status-text">{localAiStatus}</span>
                    {localAiError && <p className="stage-status-error">{localAiError}</p>}
                  </div>
                )}
              </div>
            ) : (
              turns.map((turn) => (
                <div key={turn.id} style={{ display: "flex", flexDirection: "column", gap: "12px" }}>
                  {/* User Turn */}
                  <div className="turn-bubble turn-user">
                    <div className="turn-user-content">
                      {turn.source === "voice" ? <Mic size={14} style={{ color: "var(--warn)" }} /> : <Terminal size={14} />}
                      <span>{turn.query}</span>
                    </div>
                    <div className="turn-user-meta">
                      <span>{turn.timestamp}</span>
                    </div>
                  </div>

                  {/* Cortex Turn */}
                  <div className="turn-bubble turn-cortex">
                    <div className="turn-cortex-card">
                      <div className="turn-cortex-header">
                        <div className="turn-cortex-avatar">
                          <Sparkles size={14} style={{ color: "var(--accent)" }} />
                          <span>Cortex</span>
                          {turn.language && turn.language !== "en" && <LanguageBadge lang={turn.language} />}
                        </div>
                        <div className="turn-cortex-tools">
                          <button
                            className="turn-tool-btn"
                            onClick={() => speakText(turn.response, turn.language || "en")}
                            title="Read response aloud"
                          >
                            <Volume2 size={12} />
                          </button>
                          <button
                            className="turn-tool-btn"
                            onClick={async () => {
                              await writeTextToClipboard(turn.response);
                            }}
                            title="Copy response"
                          >
                            <Copy size={12} />
                          </button>
                        </div>
                      </div>
                      <ResponseCard task={turn.task} message={turn.response} />
                    </div>
                  </div>
                </div>
              ))
            )}

            {/* Live Approval Card / Unified Email Composer (Cryptographic Security Gate) */}
            {task?.requiresApproval && (task.status === "waiting_approval" || task.status === "awaiting_approval") && (
              ["send_mail", "draft_mail", "reply_mail", "forward_mail"].includes(task.command) ? (
                <EmailComposerReviewCard
                  key={task.id || "active-email-composer"}
                  task={task}
                  onApproveSend={handleComposerApproveSend}
                  onSave={handleComposerSave}
                  onCancel={() => decide(false)}
                />
              ) : (
                <div className="approval-card">
                  <div className="approval-header">
                    <AlertTriangle size={16} />
                    <span>Consequential Action Requires Your Approval</span>
                  </div>
                  <div className="approval-desc">
                    Cortex proposes to execute: <strong>{task.command?.replace(/_/g, " ")}</strong>
                    {task.params?.recipient && <> → <em>{task.params.recipient}</em></>}
                    {task.params?.sender_account && <><br /><small>From: {task.params.sender_account}</small></>}
                    {task.params?.cc && (Array.isArray(task.params.cc) ? task.params.cc.length > 0 : Boolean(task.params.cc)) && (
                      <><br /><small>CC: {Array.isArray(task.params.cc) ? task.params.cc.join(", ") : task.params.cc}</small></>
                    )}
                    {task.params?.bcc && (Array.isArray(task.params.bcc) ? task.params.bcc.length > 0 : Boolean(task.params.bcc)) && (
                      <><br /><small>BCC: {Array.isArray(task.params.bcc) ? task.params.bcc.join(", ") : task.params.bcc}</small></>
                    )}
                    {task.params?.subject && <><br /><small>Subject: {task.params.subject}</small></>}
                    {task.params?.attachments && (Array.isArray(task.params.attachments) ? task.params.attachments.length > 0 : Boolean(task.params.attachments)) && (
                      <><br /><small>Attachments: {Array.isArray(task.params.attachments) ? task.params.attachments.join(", ") : task.params.attachments}</small></>
                    )}
                    <br />
                    <span className="approval-hash-badge">
                      Approval SHA-256: {task.params?.approval_hash?.slice(0, 16)}…
                    </span>
                  </div>
                  <div className="approval-actions">
                    {task.params?.draft_only ? (
                      <div style={{ padding: "6px 12px", background: "rgba(59, 130, 246, 0.12)", color: "var(--brand-accent)", borderRadius: "6px", fontSize: "12px", fontWeight: 500 }}>
                        Draft only — not sent. Direct send disabled.
                      </div>
                    ) : (
                      <button className="btn-approve" onClick={() => decide(true)}>
                        <Check size={14} /> Approve & Send
                      </button>
                    )}
                    <button className="btn-edit" onClick={() => setEditModalOpen(true)}>
                      <FileEdit size={14} /> Edit Draft Details
                    </button>
                    <button className="btn-reject" onClick={() => decide(false)}>
                      <X size={14} /> Reject Action
                    </button>
                  </div>
                </div>
              )
            )}

            <div ref={turnsEndRef} />
          </div>
        </div>

        {/* ── Bottom Floating Dock ── */}
        <div className="dock">
          {/* Composer Input */}
          <div className="composer">
            <input
              className="composer-input"
              value={message}
              onChange={e => setMessage(e.target.value)}
              onKeyDown={e => e.key === "Enter" && localAiReady && sendMessage("text")}
              placeholder={
                !localAiReady
                  ? `Chat unavailable (${localAiStatus})…`
                  : "Ask anything, type a command, or say 'Hey Cortex'…"
              }
              disabled={!localAiReady}
            />
            <button
              className="composer-btn primary"
              onClick={() => sendMessage("text")}
              disabled={loading || !localAiReady || !message.trim()}
              title={!localAiReady ? localAiStatus : "Send text message"}
            >
              <Send size={15} />
            </button>
            <button
              className={`composer-btn ${listening ? "listening" : ""} ${audioEnabled && !listening && voiceState === "standby" ? "standby" : ""} ${micBlocked ? "mic-blocked" : ""}`}
              onClick={handleMicClick}
              disabled={!localAiReady}
              title={
                !localAiReady
                  ? localAiStatus
                  : micBlocked
                    ? "Microphone blocked — click to retry permission"
                    : voiceState === "speaking"
                      ? "Stop speaking (Esc)"
                      : voiceState === "thinking"
                        ? "Cancel thinking (Esc)"
                        : voiceState === "transcribing"
                          ? "Cancel transcribing (Esc)"
                          : voiceState === "capturing" || listening
                            ? "Stop listening"
                            : audioEnabled && voiceState === "standby"
                              ? "Tap to speak (mic standby)"
                              : "Enable audio first"
              }
            >
              {micBlocked ? <MicOff size={15} /> : listening ? <MicOff size={15} /> : <Mic size={15} />}
            </button>
          </div>
        </div>
      </div>

      {/* ── Modals & Drawers ── */}
      {paletteOpen && (
        <CommandPalette
          onClose={() => setPaletteOpen(false)}
          onCommand={(cmd) => sendMessage("text", cmd)}
          onDraftModal={() => sendMessage("text", "draft an email")}
          onOpenSettings={() => setSettingsOpen(true)}
        />
      )}

      {settingsOpen && (
        <SettingsModal
          onClose={() => setSettingsOpen(false)}
          theme={theme}
          setTheme={setTheme}
          reducedMotion={reducedMotion}
          setReducedMotion={setReducedMotion}
          speakingRate={speakingRate}
          setSpeakingRate={setSpeakingRate}
          chimesEnabled={chimesEnabled}
          setChimesEnabled={setChimesEnabled}
          wakeWordEnabled={wakeWordEnabled}
          setWakeWordEnabled={setWakeWordEnabled}
          preferredLang={preferredLang}
          setPreferredLang={setPreferredLang}
          onClearHistory={clearSession}
        />
      )}

      {editModalOpen && (task?.status === "waiting_approval" || task?.status === "awaiting_approval") && (
        <EditDraftModal
          task={task}
          onClose={() => setEditModalOpen(false)}
          onSave={handleSaveEdit}
          onSaveAndApprove={handleSaveAndApprove}
        />
      )}
    </div>
  );
}

createRoot(document.getElementById("root")).render(<App />);

// Text into markup, for the page of `freehand web`: the model's Markdown, language-aware code, and diffs.
// Everything is escaped first and only then given the few tags below, so nothing the model (or a file) writes becomes
// markup of its own; web links are http(s), and local links are buttons whose paths are checked by the server.
"use strict";

const ENTITIES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ENTITIES[c]);

// Local, original line icons. A web link's site icon is the one remote image (see `webIcon`).
const GLYPHS = {
  copy: "M9 9h10v10H9zM5 15V5h10", wrap: "M4 6h16M4 11h12a4 4 0 0 1 0 8h-4m3-3-3 3 3 3M4 16h3",
  text: "M7 3h7l4 4v14H7zM14 3v4h4M10 12h5M10 16h5",
  markdown: "M3 5h18v14H3zM6 15V9l3 3 3-3v6M17 9v6m-2-2 2 2 2-2",
  code: "m8 7-5 5 5 5m8-10 5 5-5 5M14 4l-4 16",
  json: "M9 4H7v6l-3 2 3 2v6h2M15 4h2v6l3 2-3 2v6h-2",
  image: "M3 4h18v16H3zM3 17l6-6 4 4 3-3 5 5M16 8h.01",
  pdf: "M7 3h7l4 4v14H7zM14 3v4h4M10 17v-6h2a2 2 0 0 1 0 4h-2",
  spreadsheet: "M4 3h16v18H4zM4 9h16M4 15h16M10 3v18",
  archive: "M4 4h16v5H4zM5 9v11h14V9M10 13h4",
  file: "M7 3h7l4 4v14H7zM14 3v4h4",
  globe: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM3 12h18M12 3c2.5 2.6 3.5 5.6 3.5 9s-1 6.4-3.5 9c-2.5-2.6-3.5-5.6-3.5-9"
    + "s1-6.4 3.5-9",
};
function glyph(name, cls = "i") {
  return `<svg class="${cls}" viewBox="0 0 24 24" aria-hidden="true"><path d="${GLYPHS[name]}"></path></svg>`;
}
function legacyKind(ext) {
  return /^(md|markdown)$/.test(ext) ? "markdown" : /^(txt|log|csv|tsv|rst)$/.test(ext) ? "text"
    : /^(json|jsonl)$/.test(ext) ? "json" : /^(png|jpg|jpeg|gif|webp|svg|bmp|heic)$/.test(ext) ? "image"
      : /^(xls|xlsx|xlsb|ods|numbers)$/.test(ext) ? "spreadsheet"
        : ext === "pdf" ? "pdf" : /^(zip|gz|tar|7z|rar|bz2|xz)$/.test(ext) ? "archive"
          : /^(js|ts|jsx|tsx|py|rb|rs|go|sh|c|h|cpp|java|swift|css|html|xml|sql|ya?ml|toml|tex|latex|sty|cls|bib)$/
            .test(ext) ? "code"
            : "file";
}
// The coloured icon of file-icons.js when the page has it, chosen as Pierre's file tree chooses: the whole name, then
// the longest extension ("test.ts" before "ts"). `type-<kind>` stays for the places styled by the broad kind.
function fileIcon(path) {
  const name = String(path).split(/[?#]/)[0].replace(/[\\/]+$/, "").split(/[\\/]/).pop();
  const ext = name.split(".").pop().toLowerCase();
  const kind = legacyKind(ext);
  if (typeof FILE_ICONS === "undefined") return glyph(kind, `i file-type type-${kind}`);
  const parts = name.split(".");
  let token = FILE_ICONS.names[name.toLowerCase()] || FILE_ICONS.exts[name];          // "Dockerfile", "AUTHORS"
  for (let i = 1; !token && i < parts.length; i++) {
    const tail = parts.slice(i).join(".");
    token = FILE_ICONS.exts[tail] || FILE_ICONS.exts[tail.toLowerCase()];
  }
  token = token && FILE_ICONS.symbols[token] ? token : "default";
  return `<svg class="i file-type type-${kind} fi-${token}" viewBox="0 0 16 16" aria-hidden="true">`
    + `${FILE_ICONS.symbols[token]}</svg>`;
}

// ---- web links ------------------------------------------------------------------------------------------------------
// A web link starts with its site's icon, so it reads as a link and not as coloured text. Icons come from Google's
// favicon service; a host that names something on this machine or a private network never leaves the page, and gets
// the local globe, as does a site whose icon failed to load (`faviconFailed` is filled by the page).
const faviconFailed = new Set();
const PRIVATE_SUFFIXES = ("localhost local localdomain home.arpa arpa ts.net alt corp example home internal intranet "
  + "invalid lan onion private test").split(" ");
const INTERNAL_LABELS = new Set(["corp", "internal", "intranet"]);

function publicHost(href) {
  const m = /^https?:\/\/(?:[^/?#@]*@)?(\[[^\]]*\]|[^/?#:]*)/i.exec(href);
  const host = m ? m[1].toLowerCase().replace(/\.$/, "") : "";
  // an address by number (IPv4, IPv6) is local or private far more often than not; it is never sent
  if (!host.includes(".") || host.includes(":") || host.includes("..") || /^[\d.]+$/.test(host)) return null;
  if (!/^[a-z0-9.-]+$/.test(host)) return null;
  const labels = host.split(".");
  // a numeric or hex last label is an address in disguise (0x7f.1 is 127.0.0.1); no top-level domain looks like one
  if (/^(?:\d+|0x[0-9a-f]*)$/.test(labels[labels.length - 1])) return null;
  if (PRIVATE_SUFFIXES.some((t) => host === t || host.endsWith("." + t))) return null;
  if (labels.some((l) => INTERNAL_LABELS.has(l))) return null;
  return host;
}

// Code hosts get their own monochrome mark in the link's colour: one colour reads on both themes,
// and no external request is made. Marks from Simple Icons (CC0), https://simpleicons.org.
const BRAND_PATHS = {
  github: "M12 .297c-6.63 0-12 5.373-12 12 0 5.303 3.438 9.8 8.205 11.385.6.113.82-.258.82-.577 0-.285-.01-1.04"
    + "-.015-2.04-3.338.724-4.042-1.61-4.042-1.61C4.422 18.07 3.633 17.7 3.633 17.7c-1.087-.744.084-.729.08"
    + "4-.729 1.205.084 1.838 1.236 1.838 1.236 1.07 1.835 2.809 1.305 3.495.998.108-.776.417-1.305.76-1.60"
    + "5-2.665-.3-5.466-1.332-5.466-5.93 0-1.31.465-2.38 1.235-3.22-.135-.303-.54-1.523.105-3.176 0 0 1.005"
    + "-.322 3.3 1.23.96-.267 1.98-.399 3-.405 1.02.006 2.04.138 3 .405 2.28-1.552 3.285-1.23 3.285-1.23.64"
    + "5 1.653.24 2.873.12 3.176.765.84 1.23 1.91 1.23 3.22 0 4.61-2.805 5.625-5.475 5.92.42.36.81 1.096.81"
    + " 2.22 0 1.606-.015 2.896-.015 3.286 0 .315.21.69.825.57C20.565 22.092 24 17.592 24 12.297c0-6.627-5."
    + "373-12-12-12",
  gitlab: "m23.6004 9.5927-.0337-.0862L20.3.9814a.851.851 0 0 0-.3362-.405.8748.8748 0 0 0-.9997.0539.8748.8748"
    + " 0 0 0-.29.4399l-2.2055 6.748H7.5375l-2.2057-6.748a.8573.8573 0 0 0-.29-.4412.8748.8748 0 0 0-.9997-"
    + ".0537.8585.8585 0 0 0-.3362.4049L.4332 9.5015l-.0325.0862a6.0657 6.0657 0 0 0 2.0119 7.0105l.0113.00"
    + "87.03.0213 4.976 3.7264 2.462 1.8633 1.4995 1.1321a1.0085 1.0085 0 0 0 1.2197 0l1.4995-1.1321 2.4619"
    + "-1.8633 5.006-3.7489.0125-.01a6.0682 6.0682 0 0 0 2.0094-7.003z",
  bitbucket: "M.778 1.213a.768.768 0 00-.768.892l3.263 19.81c.084.5.515.868 1.022.873H19.95a.772.772 0 00.77-.646l"
    + "3.27-20.03a.768.768 0 00-.768-.891zM14.52 15.53H9.522L8.17 8.466h7.561z",
  codeberg: "M11.999.747A11.974 11.974 0 0 0 0 12.75c0 2.254.635 4.465 1.833 6.376L11.837 6.19c.072-.092.251-.092"
    + ".323 0l4.178 5.402h-2.992l.065.239h3.113l.882 1.138h-3.674l.103.374h3.86l.777 1.003h-4.358l.135.483h"
    + "4.593l.695.894h-5.038l.165.589h5.326l.609.785h-5.717l.182.65h6.038l.562.727h-6.397l.183.65h6.717A12."
    + "003 12.003 0 0 0 24 12.75 11.977 11.977 0 0 0 11.999.747zm3.654 19.104.182.65h5.326c.173-.204.353-.4"
    + "33.513-.65zm.385 1.377.18.65h3.563c.233-.198.485-.428.712-.65zm.383 1.377.182.648h1.203c.356-.204.68"
    + "5-.412 1.042-.648zz",
  gitea: "M4.209 4.603c-.247 0-.525.02-.84.088-.333.07-1.28.283-2.054 1.027C-.403 7.25.035 9.685.089 10.052c.0"
    + "65.446.263 1.687 1.21 2.768 1.749 2.141 5.513 2.092 5.513 2.092s.462 1.103 1.168 2.119c.955 1.263 1."
    + "936 2.248 2.89 2.367 2.406 0 7.212-.004 7.212-.004s.458.004 1.08-.394c.535-.324 1.013-.893 1.013-.89"
    + "3s.492-.527 1.18-1.73c.21-.37.385-.729.538-1.068 0 0 2.107-4.471 2.107-8.823-.042-1.318-.367-1.55-.4"
    + "43-1.627-.156-.156-.366-.153-.366-.153s-4.475.252-6.792.306c-.508.011-1.012.023-1.512.027v4.474l-.63"
    + "4-.301c0-1.39-.004-4.17-.004-4.17-1.107.016-3.405-.084-3.405-.084s-5.399-.27-5.987-.324c-.187-.011-."
    + "401-.032-.648-.032zm.354 1.832h.111s.271 2.269.6 3.597C5.549 11.147 6.22 13 6.22 13s-.996-.119-1.641"
    + "-.348c-.99-.324-1.409-.714-1.409-.714s-.73-.511-1.096-1.52C1.444 8.73 2.021 7.7 2.021 7.7s.32-.859 1"
    + ".47-1.145c.395-.106.863-.12 1.072-.12zm8.33 2.554c.26.003.509.127.509.127l.868.422-.529 1.075a.686.6"
    + "86 0 0 0-.614.359.685.685 0 0 0 .072.756l-.939 1.924a.69.69 0 0 0-.66.527.687.687 0 0 0 .347.763.686"
    + ".686 0 0 0 .867-.206.688.688 0 0 0-.069-.882l.916-1.874a.667.667 0 0 0 .237-.02.657.657 0 0 0 .271-."
    + "137 8.826 8.826 0 0 1 1.016.512.761.761 0 0 1 .286.282c.073.21-.073.569-.073.569-.087.29-.702 1.55-."
    + "702 1.55a.692.692 0 0 0-.676.477.681.681 0 1 0 1.157-.252c.073-.141.141-.282.214-.431.19-.397.515-1."
    + "16.515-1.16.035-.066.218-.394.103-.814-.095-.435-.48-.638-.48-.638-.467-.301-1.116-.58-1.116-.58s0-."
    + "156-.042-.27a.688.688 0 0 0-.148-.241l.516-1.062 2.89 1.401s.48.218.583.619c.073.282-.019.534-.069.6"
    + "57-.24.587-2.1 4.317-2.1 4.317s-.232.554-.748.588a1.065 1.065 0 0 1-.393-.045l-.202-.08-4.31-2.1s-.4"
    + "17-.218-.49-.596c-.083-.31.104-.691.104-.691l2.073-4.272s.183-.37.466-.497a.855.855 0 0 1 .35-.077z",
  gitee: "M11.984 0A12 12 0 0 0 0 12a12 12 0 0 0 12 12 12 12 0 0 0 12-12A12 12 0 0 0 12 0a12 12 0 0 0-.016 0zm"
    + "6.09 5.333c.328 0 .593.266.592.593v1.482a.594.594 0 0 1-.593.592H9.777c-.982 0-1.778.796-1.778 1.778"
    + "v5.63c0 .327.266.592.593.592h5.63c.982 0 1.778-.796 1.778-1.778v-.296a.593.593 0 0 0-.592-.593h-4.15"
    + "a.592.592 0 0 1-.592-.592v-1.482a.593.593 0 0 1 .593-.592h6.815c.327 0 .593.265.593.592v3.408a4 4 0 "
    + "0 1-4 4H5.926a.593.593 0 0 1-.593-.593V9.778a4.444 4.444 0 0 1 4.445-4.444h8.296Z",
  sourcehut: "M12 0C5.371 0 0 5.371 0 12s5.371 12 12 12 12-5.371 12-12S18.629 0 12 0Zm0 21.677A9.675 9.675 0 0 1 2"
    + ".323 12 9.675 9.675 0 0 1 12 2.323 9.675 9.675 0 0 1 21.677 12 9.675 9.675 0 0 1 12 21.677Z",
};
// a host and its subdomains (gist.github.com); a user's own site on github.io keeps its own icon
const BRAND_HOSTS = [["github.com", "github"], ["githubusercontent.com", "github"], ["ghe.com", "github"],
  ["gitlab.com", "gitlab"], ["bitbucket.org", "bitbucket"], ["codeberg.org", "codeberg"], ["gitea.com", "gitea"],
  ["gitee.com", "gitee"], ["sr.ht", "sourcehut"]];
function brandOf(host) {
  return BRAND_HOSTS.find(([h]) => host === h || host.endsWith("." + h))?.[1] ?? null;
}

function webIcon(href) {
  const host = publicHost(href);
  const brand = host && brandOf(host);
  if (brand) {
    return `<svg class="web-icon brand-${brand}" viewBox="0 0 24 24" aria-hidden="true">`
      + `<path fill="currentColor" d="${BRAND_PATHS[brand]}"></path></svg>`;
  }
  if (!host || faviconFailed.has(host)) return glyph("globe", "i web-icon");
  const src = `https://www.google.com/s2/favicons?domain=${encodeURIComponent(host)}&amp;sz=32`;
  return `<img class="web-icon web-favicon" src="${src}" data-host="${host}" alt="" loading="lazy"`
    + ` referrerpolicy="no-referrer" draggable="false">`;
}

// The icon and the first character (a bare address's scheme) share a line: an icon alone at a line's end is no link.
function webLink(href, text) {
  const first = /^(?:https?:\/\/|&[#\w]+;|[\uD800-\uDBFF][\uDC00-\uDFFF]|[^<&\u0000-\u0003\s])/.exec(text)?.[0] ?? "";
  return `<a class="web-link" href="${href}" target="_blank" rel="noopener noreferrer" title="${href}">`
    + `<span class="web-lead">${webIcon(href)}${first}</span>${text.slice(first.length)}</a>`;
}

// ---- code -----------------------------------------------------------------------------------------------------------
// Language-specific lexical rules, not a shared bag of keywords: prose in TeX must remain prose.
const CODE_ALIASES = {
  py: "python", python3: "python", js: "javascript", node: "javascript", nodejs: "javascript", jsx: "javascript",
  ts: "typescript", tsx: "typescript", sh: "bash", shell: "bash", zsh: "bash", yml: "yaml", tex: "latex",
  bib: "bibtex", rb: "ruby", rs: "rust", golang: "go", cxx: "cpp", "c++": "cpp", cc: "cpp", h: "c",
  cs: "csharp", "c#": "csharp", kt: "kotlin", html: "markup", xml: "markup", svg: "markup",
  scss: "css", makefile: "make", docker: "dockerfile", conf: "ini", rscript: "r",
};
const CODE_WORDS = {
  python: "and as assert async await break class continue def del elif else except finally for from global if import "
    + "in is lambda nonlocal not or pass raise return try while with yield True False None",
  javascript: "async await break case catch class const continue debugger default delete do else export extends "
    + "finally for from function get if import in instanceof let new of return set static super switch this throw "
    + "try typeof var void while with yield true false null undefined",
  typescript: "abstract any as asserts boolean constructor declare enum implements infer interface is keyof module "
    + "namespace never number override private protected public readonly require satisfies string symbol type "
    + "unknown using",
  bash: "if then else elif fi for while until do done in case esac function select time coproc declare local export "
    + "readonly return break continue source alias unalias unset set shift trap eval exec",
  c: "auto break case char const continue default do double else enum extern float for goto if inline int long "
    + "register restrict return short signed sizeof static struct switch typedef union unsigned void volatile while",
  cpp: "alignas alignof and asm bool catch class concept constexpr consteval constinit decltype delete explicit "
    + "export false friend mutable namespace new noexcept not nullptr operator or private protected public requires "
    + "static_assert template this thread_local throw true try typename using virtual wchar_t",
  java: "abstract assert boolean break byte case catch char class const continue default do double else enum extends "
    + "final finally float for if implements import instanceof int interface long native new package private protected "
    + "public record return sealed short static strictfp super switch synchronized this throw throws transient try "
    + "var void volatile while true false null",
  csharp: "abstract as async await base bool break byte case catch char checked class const continue decimal default "
    + "delegate do double else enum event explicit extern false finally fixed float for foreach get if implicit in int "
    + "interface internal is lock long namespace new null object operator out override params private protected public "
    + "readonly record ref return sbyte sealed set short sizeof stackalloc static string struct switch this throw true "
    + "try typeof uint ulong unchecked unsafe ushort using var virtual void volatile while yield",
  go: "break case chan const continue default defer else fallthrough for func go goto if import interface map package "
    + "range return select struct switch type var true false nil iota",
  rust: "as async await break const continue crate dyn else enum extern false fn for if impl in let loop match "
    + "mod move "
    + "mut pub ref return self Self static struct super trait true type unsafe use where while",
  ruby: "alias and begin break case class def defined do else elsif end ensure false for if in module next nil not or "
    + "redo rescue retry return self super then true undef unless until when while yield",
  swift: "actor any as associatedtype async await break case catch class continue default defer deinit do else enum "
    + "extension fallthrough false fileprivate for func guard if import in init inout internal is let nil open "
    + "operator "
    + "private protocol public repeat rethrows return self some static struct subscript super switch throw throws true "
    + "try typealias var where while",
  kotlin: "abstract actual annotation as break by catch class companion const constructor continue crossinline data "
    + "delegate do dynamic else enum expect external false field final finally for fun get if import in infix init "
    + "inline inner interface internal is lateinit noinline null object open operator out override package private "
    + "protected public reified return sealed set super suspend tailrec this throw true try typealias val var "
    + "when while",
  sql: "select from where join inner left right outer full cross on as and or not null is in exists between like ilike "
    + "union all distinct group by order having limit offset asc desc insert into values update set delete "
    + "create alter "
    + "drop table index view primary foreign key references constraint default case when then else end with recursive "
    + "over partition returning true false begin commit rollback explain",
  lua: "and break do else elseif end false for function goto if in local nil not or repeat return then true "
    + "until while",
  r: "if else repeat while function for in next break TRUE FALSE NULL NA NaN Inf",
  php: "abstract and array as break callable case catch class clone const continue declare default die do echo else "
    + "elseif empty endfor endforeach endif endwhile eval exit extends final finally fn for foreach function global "
    + "goto if implements include instanceof interface isset list namespace new null or print private protected public "
    + "require return static switch throw trait true false try unset use var while xor yield",
  dockerfile: "FROM RUN CMD LABEL MAINTAINER EXPOSE ENV ADD COPY ENTRYPOINT VOLUME USER WORKDIR ARG ONBUILD STOPSIGNAL "
    + "HEALTHCHECK SHELL",
  make: "include ifdef ifndef ifeq ifneq else endif define endef export unexport override private vpath",
  css: "", json: "true false null", yaml: "true false null yes no on off", toml: "true false", ini: "true false",
};
CODE_WORDS.typescript += " " + CODE_WORDS.javascript;
CODE_WORDS.cpp += " " + CODE_WORDS.c;
CODE_WORDS.jsonc = CODE_WORDS.json;
const CODE_SETS = Object.fromEntries(Object.entries(CODE_WORDS).map(([k, v]) => [k, new Set(v.split(" "))]));
const CODE_RULES = new Map();
const tint = (kind, text) => kind ? `<span class="t-${kind}">${esc(text)}</span>` : esc(text);

function codeRules(lang) {
  if (CODE_RULES.has(lang)) return CODE_RULES.get(lang);
  const rules = [];
  const add = (kind, re) => rules.push([kind, new RegExp(re.source, re.flags + "y")]);
  const string = /"(?:\\[\s\S]|[^"\\\n])*(?:"|$)|'(?:\\[\s\S]|[^'\\\n])*(?:'|$)/;
  const blockComment = /\/\*[\s\S]*?(?:\*\/|$)/;
  const commentHash = new Set(["python", "bash", "ruby", "r", "yaml", "toml", "ini", "make", "dockerfile"]);
  if (lang === "latex") {
    add("c", /%[^\n]*/);
    add((m) => tint("k", m[1]) + tint("p", "{") + tint("a", m[2]) + tint("p", "}"),
      /(\\(?:label|ref|eqref|pageref|autoref|cite[a-zA-Z]*|begin|end))\{([^{}\n]*)\}/);
    add("k", /\\(?:[A-Za-z@]+\*?|[^\n])/);
    add("p", /\$\$?|[{}\[\]_^&~]/);
    add("", /[^\\%${}\[\]_^&~]+/);
  } else if (lang === "bibtex") {
    add("c", /%[^\n]*/);
    add("k", /@[A-Za-z]+/);
    add("a", /[\w-]+(?=\s*=)/);
    add("s", string);
    add("p", /[{}=,]/);
  } else if (lang === "markup") {
    add("c", /<!--[\s\S]*?(?:-->|$)/);
    add("k", /<!DOCTYPE[^>]*>|<\/?[\w:.-]+/i);
    add("a", /[\w:.-]+(?=\s*=)/);
    add("s", string);
    add("n", /&(?:#\d+|#x[\da-f]+|[a-z]+);/i);
    add("p", /\/?>/);
    add("", /[^<&>"'\s]+/);
  } else {
    if (commentHash.has(lang)) add("c", /#[^\n]*/);
    else if (lang === "sql") add("c", /--[^\n]*|\/\*[\s\S]*?(?:\*\/|$)/);
    else if (lang === "lua") add("c", /--\[\[[\s\S]*?(?:\]\]|$)|--[^\n]*/);
    else if (lang !== "json" && lang !== "css") add("c", /\/\/[^\n]*|\/\*[\s\S]*?(?:\*\/|$)/);
    if (lang === "css") add("c", blockComment);
    if (lang === "python") {
      add("s", /(?:[rubf]{1,2})?(?:"""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$))/i);
      add("s", /[rubf]{1,2}(?:"(?:\\.|[^"\\\n])*(?:"|$)|'(?:\\.|[^'\\\n])*(?:'|$))/i);
      add("a", /@[\w.]+/);
    }
    if (["javascript", "typescript", "bash", "go"].includes(lang)) add("s", /`(?:\\[\s\S]|[^`\\])*(?:`|$)/);
    if (lang === "toml") add("s", /"""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$)/);
    if (lang === "lua") add("s", /\[\[[\s\S]*?(?:\]\]|$)/);
    if (lang === "rust") add("s", /r(#+)?"[\s\S]*?"\1/);
    if (["bash", "php", "make"].includes(lang)) add("a", /\$(?:\{[^}\n]*\}|\([^)\n]*\)|[\w@#?$*!-]+)/);
    if (["c", "cpp"].includes(lang)) add("k", /#[ \t]*[a-z]+/);
    if (lang === "json" || lang === "jsonc") add("a", /"(?:\\.|[^"\\])*"(?=\s*:)/);
    if (["yaml", "toml", "ini"].includes(lang)) {
      add("a", /[\w.-]+(?=\s*[:=])/);
      if (lang === "yaml") add("a", /[&*!][\w.-]+/);
      else add("a", /\[[^\]\n]+\]/);
    }
    if (lang === "css") {
      add("a", /--[\w-]+|[\w-]+(?=\s*:)/);
      add("n", /#[\da-f]{3,8}\b/i);
      add("k", /@[\w-]+|!important\b/);
      add("f", /[.#][a-z_][\w-]*/i);
    }
    add("s", lang === "sql" ? /'(?:''|[^'])*(?:'|$)|"(?:""|[^"])*(?:"|$)/ : string);
  }
  if (lang !== "latex" && lang !== "markup") {
    add("n", /\b(?:0[xX][\da-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d+)?)\b/);
    add((m, at, code) => {
      const word = m[0], key = ["sql", "yaml"].includes(lang) ? word.toLowerCase() : word;
      if (CODE_SETS[lang]?.has(key)) return tint("k", word);
      if (["json", "jsonc", "yaml", "toml", "ini", "bibtex"].includes(lang)) return esc(word);
      if (/^\s*\(/.test(code.slice(at + word.length))) return tint("f", word);
      if (/^[A-Z][A-Za-z\d]*[a-z][A-Za-z\d]*$/.test(word)) return tint("t", word);
      return esc(word);
    }, /[A-Za-z_$][\w$]*/);
  }
  CODE_RULES.set(lang, rules);
  return rules;
}

function highlight(code, lang) {
  lang = String(lang || "").toLowerCase();
  lang = Object.hasOwn(CODE_ALIASES, lang) ? CODE_ALIASES[lang] : lang;
  if (code.length > 60000 || !(Object.hasOwn(CODE_WORDS, lang) || ["latex", "bibtex", "markup"].includes(lang))) {
    return esc(code);
  }
  const rules = codeRules(lang), out = [];
  for (let at = 0; at < code.length;) {
    let found = false;
    for (const [kind, re] of rules) {
      re.lastIndex = at;
      const m = re.exec(code);
      if (!m) continue;
      out.push(typeof kind === "function" ? kind(m, at, code) : tint(kind, m[0]));
      at += m[0].length;
      found = true;
      break;
    }
    if (!found) out.push(esc(code[at++]));
  }
  return out.join("");
}

function codeBlock(code, lang) {
  return `<div class="code"><div class="code-bar"><span>${esc(lang || "")}</span>`
    + `<span class="code-tools"><button type="button" data-wrap title="Wrap lines" aria-label="Wrap lines"`
    + ` aria-pressed="false">${glyph("wrap")}</button><button type="button" data-copy title="Copy code"`
    + ` aria-label="Copy code">${glyph("copy")}</button></span></div>`
    + `<pre><code>${highlight(code, lang)}</code></pre></div>`;
}

// ---- math -----------------------------------------------------------------------------------------------------------
const SYMBOLS = {
  alpha: "α", beta: "β", gamma: "γ", delta: "δ", epsilon: "ϵ", varepsilon: "ε", zeta: "ζ", eta: "η", theta: "θ",
  vartheta: "ϑ", iota: "ι", kappa: "κ", lambda: "λ", mu: "μ", nu: "ν", xi: "ξ", pi: "π", varpi: "ϖ", rho: "ρ",
  varrho: "ϱ", sigma: "σ", varsigma: "ς", tau: "τ", upsilon: "υ", phi: "ϕ", varphi: "φ", chi: "χ", psi: "ψ",
  omega: "ω", Gamma: "Γ", Delta: "Δ", Theta: "Θ", Lambda: "Λ", Xi: "Ξ", Pi: "Π", Sigma: "Σ", Upsilon: "Υ",
  Phi: "Φ", Psi: "Ψ", Omega: "Ω",
  cdot: "·", times: "×", div: "÷", pm: "±", mp: "∓", le: "≤", leq: "≤", ge: "≥", geq: "≥", neq: "≠", ne: "≠",
  approx: "≈", equiv: "≡", sim: "∼", simeq: "≃", cong: "≅", propto: "∝", ll: "≪", gg: "≫", infty: "∞",
  to: "→", rightarrow: "→", leftarrow: "←", gets: "←", Rightarrow: "⇒", Leftarrow: "⇐", implies: "⇒",
  iff: "⇔", Leftrightarrow: "⇔", leftrightarrow: "↔", mapsto: "↦", uparrow: "↑", downarrow: "↓",
  in: "∈", notin: "∉", ni: "∋", subset: "⊂", supset: "⊃", subseteq: "⊆", supseteq: "⊇", cup: "∪", cap: "∩",
  setminus: "∖", emptyset: "∅", varnothing: "∅", forall: "∀", exists: "∃", neg: "¬", lnot: "¬", land: "∧",
  wedge: "∧", lor: "∨", vee: "∨", oplus: "⊕", otimes: "⊗", circ: "∘", bullet: "•", star: "⋆", ast: "∗",
  partial: "∂", nabla: "∇", sum: "∑", prod: "∏", coprod: "∐", int: "∫", iint: "∬", oint: "∮", sqrt: "√",
  ldots: "…", cdots: "⋯", vdots: "⋮", ddots: "⋱", dots: "…", prime: "′", degree: "°", angle: "∠",
  perp: "⊥", parallel: "∥", mid: "∣", vert: "|", Vert: "‖", langle: "⟨", rangle: "⟩", lfloor: "⌊",
  rfloor: "⌋", lceil: "⌈", rceil: "⌉", hbar: "ℏ", ell: "ℓ", Re: "ℜ", Im: "ℑ", aleph: "ℵ", top: "⊤", bot: "⊥",
  vdash: "⊢", models: "⊨", therefore: "∴", because: "∵", lbrace: "{", rbrace: "}", "{": "{", "}": "}",
  "|": "‖", "%": "%", "$": "$", "&": "&", "#": "#", _: "_", ",": " ", ";": " ", ":": " ", "!": "", " ": " ",
  quad: " ", qquad: "  ", colon: ":", backslash: "\\",
  iiint: "∭", bigcup: "⋃", bigcap: "⋂", bigvee: "⋁", bigwedge: "⋀", bigoplus: "⨁", bigotimes: "⨂",
  Updownarrow: "⇕", updownarrow: "↕", Uparrow: "⇑", Downarrow: "⇓",
};
const NAMES = new Set(("sin cos tan cot sec csc arcsin arccos arctan sinh cosh tanh log ln lg exp lim limsup liminf "
  + "max min sup inf det dim ker gcd lcm deg arg Pr mod bmod").split(" "));
const MATH_ALPHABETS = {
  mathbb: { upper: 0x1d538, lower: 0x1d552, exceptions: { C: "ℂ", H: "ℍ", N: "ℕ", P: "ℙ", Q: "ℚ", R: "ℝ", Z: "ℤ" } },
  mathcal: { upper: 0x1d49c, lower: 0x1d4b6, exceptions: { B: "ℬ", E: "ℰ", F: "ℱ", H: "ℋ", I: "ℐ", L: "ℒ", M: "ℳ",
    R: "ℛ", e: "ℯ", g: "ℊ", o: "ℴ" } },
  mathfrak: { upper: 0x1d504, lower: 0x1d51e, exceptions: { C: "ℭ", H: "ℌ", I: "ℑ", R: "ℜ", Z: "ℨ" } },
};
MATH_ALPHABETS.mathscr = MATH_ALPHABETS.mathcal;
const ACCENTS = { hat: "^", widehat: "^", tilde: "~", widetilde: "~", dot: "˙", ddot: "¨", vec: "→",
  acute: "´", grave: "`", check: "ˇ", breve: "˘", bar: "¯", overline: "¯", overrightarrow: "→",
  overleftarrow: "←", overbrace: "⏞", underbrace: "⏟", underline: "_" };
const MATH_SPACES = { ",": ".167em", ":": ".222em", ";": ".278em", "!": "-.167em", " ": ".333em",
  quad: "1em", qquad: "2em", enspace: ".5em", thinspace: ".167em" };
const MATH_ENVS = new Set(("matrix pmatrix bmatrix Bmatrix vmatrix Vmatrix smallmatrix cases aligned align align* "
  + "gathered gather gather* split equation equation* displaymath array").split(" "));
const MATH_STYLES = { mathrm: "normal", mathit: "italic", mathbf: "bold", boldsymbol: "bold-italic",
  bm: "bold-italic", mathsf: "sans-serif", mathtt: "monospace", mathcal: "script", mathscr: "script",
  mathfrak: "fraktur" };

// Native MathML supplies layout, stretchy fences and accessibility without a font download or a TeX runtime.
// This is a bounded, deliberately non-executable TeX subset. Unknown or unfinished input stays visible as source.
function tex(source, display = false) {
  const src = String(source);
  if (src.length > 12000) return null;
  let at = 0, depth = 0, steps = 0;
  const fail = () => { throw new Error("unsupported math"); };
  const tag = (name, body, attrs = "") => `<${name}${attrs}>${body}</${name}>`;
  const row = (body) => tag("mrow", body);
  const op = (text, attrs = "") => tag("mo", esc(text), attrs);
  const skip = () => {
    while (at < src.length) {
      if (/\s/.test(src[at])) at++;
      else if (src[at] === "%") { while (at < src.length && src[at] !== "\n") at++; }
      else break;
    }
  };
  const readCommand = () => {
    const m = /^\\([a-zA-Z]+|[^\n])/.exec(src.slice(at));
    if (!m) fail();
    at += m[0].length;
    return m[1];
  };
  const raw = () => {
    skip();
    if (src[at++] !== "{") fail();
    const start = at;
    let nested = 1;
    while (at < src.length) {
      const ch = src[at++];
      if (ch === "\\") { at++; continue; }
      if (ch === "{" && ++nested > 64) fail();
      if (ch === "}" && --nested === 0) return src.slice(start, at - 1);
    }
    return fail();
  };
  const group = () => {
    skip();
    if (src[at] !== "{") return atom(true).html;
    at++;
    const html = seq(() => src[at] === "}");
    if (src[at++] !== "}") fail();
    return html;
  };
  const delimiter = () => {
    skip();
    const value = src[at] === "\\" ? readCommand() : src[at++];
    const aliases = { lvert: "|", rvert: "|", lVert: "‖", rVert: "‖", lparen: "(", rparen: ")" };
    const text = Object.hasOwn(aliases, value) ? aliases[value]
      : Object.hasOwn(SYMBOLS, value) ? SYMBOLS[value] : value;
    if (text === ".") return "";
    if (!text || !"()[]{}|‖⟨⟩⌊⌋⌈⌉/\\↑↓↕⇑⇓⇕".includes(text)) fail();
    return op(text, ' stretchy="true" fence="true"');
  };
  const table = (env = "") => {
    const rows = [];
    let alignment = "", cells = [];
    if (env === "array") {
      const spec = raw().replace(/\s/g, "");
      if (!/^[lcr]{1,32}$/.test(spec)) fail();
      alignment = [...spec].map((c) => ({ l: "left", c: "center", r: "right" })[c]).join(" ");
    }
    const ending = () => env === "substack" ? src[at] === "}"
      : env ? src.startsWith("\\end", at) : at === src.length;
    const finish = () => {
      if (env === "substack") at++;
      else if (env && (readCommand() !== "end" || raw() !== env)) fail();
    };
    while (true) {
      if (++steps > 6000 || cells.length >= 32 || rows.length >= 256) fail();
      cells.push(seq(() => ending() || src[at] === "&" || src.startsWith("\\\\", at)));
      skip();
      if (ending()) {
        rows.push(cells);
        finish();
        break;
      }
      if (src[at] === "&") { at++; continue; }
      if (!src.startsWith("\\\\", at)) fail();
      at += 2;
      rows.push(cells);
      cells = [];
      skip();
      if (ending()) {
        finish();
        break;
      }
    }
    if (!env && rows.length === 1 && rows[0].length === 1) return rows[0][0];
    const columns = Math.max(...rows.map((r) => r.length));
    if (columns > 32 || rows.length > 256) fail();
    if (/^(align|split)/.test(env)) {
      alignment = Array.from({ length: columns }, (_, i) => i % 2 ? "left" : "right").join(" ");
    } else if (env === "cases") alignment = "left left";
    const aligned = /^(align|split)/.test(env);
    const attrs = ` columnalign="${alignment || "center"}" class="${aligned ? "m-aligned" : "m-matrix"}"`;
    // MathML Core (Chromium) uses CSS alignment/spacing rather than the legacy mtable attributes.
    const aligns = (alignment || "center").split(" ");
    const html = tag("mtable", rows.map((r) => tag("mtr", r.map((cell, i) => {
      const align = aligns[Math.min(i, aligns.length - 1)];
      return tag("mtd", cell, ` class="m-${align}"`);
    }).join(""))).join(""), attrs);
    const fences = { pmatrix: ["(", ")"], bmatrix: ["[", "]"], Bmatrix: ["{", "}"],
      vmatrix: ["|", "|"], Vmatrix: ["‖", "‖"], cases: ["{", ""] };
    if (!Object.hasOwn(fences, env)) return html;
    const [left, right] = fences[env];
    return row(op(left, ' stretchy="true" fence="true"') + html
      + (right ? op(right, ' stretchy="true" fence="true"') : ""));
  };
  const command = () => {
    const name = readCommand();
    if (["frac", "dfrac", "tfrac", "binom", "dbinom", "tbinom"].includes(name)) {
      const binom = name.endsWith("binom");
      let html = tag("mfrac", group() + group(), binom ? ' linethickness="0"' : "");
      if (binom) html = row(op("(") + html + op(")"));
      if (/^[dt]/.test(name)) html = tag("mstyle", html, ` displaystyle="${name[0] === "d"}"`);
      return { html };
    }
    if (name === "sqrt") {
      skip();
      let index = "";
      if (src[at] === "[") {
        at++;
        index = seq(() => src[at] === "]");
        if (src[at++] !== "]") fail();
      }
      return { html: index ? tag("mroot", group() + index) : tag("msqrt", group()) };
    }
    if (name === "left") {
      const left = delimiter(), body = seq(() => /^\\right\b/.test(src.slice(at)));
      if (readCommand() !== "right") fail();
      return { html: row(left + body + delimiter()) };
    }
    if (name === "middle") return { html: delimiter() };
    if (/^(?:big|Big|bigg|Bigg)[lrm]?$/.test(name)) {
      const size = { big: "1.2em", Big: "1.6em", bigg: "2em", Bigg: "2.4em" }[name.replace(/[lrm]$/, "")];
      return { html: delimiter().replace('<mo ', `<mo minsize="${size}" maxsize="${size}" `) };
    }
    if (name === "substack") {
      skip();
      if (src[at++] !== "{") fail();
      return { html: tag("mstyle", table("substack"), ' displaystyle="false"') };
    }
    if (name === "begin") {
      const env = raw();
      if (!MATH_ENVS.has(env)) fail();
      return { html: table(env) };
    }
    if (["text", "textrm", "textit", "textbf", "mbox", "operatorname"].includes(name)) {
      const limits = name === "operatorname" && src[at] === "*";
      if (limits) at++;
      const text = raw();
      if (/\\(?![{}%$&#_\\ ])/.test(text)) fail();
      const plain = text.replace(/\\([{}%$&#_\\ ])/g, "$1");
      const attrs = name === "textbf" ? ' class="m-textbf"'
        : name === "textit" ? ' class="m-textit"' : "";
      return { html: tag(name === "operatorname" ? "mo" : "mtext", esc(plain), attrs), limits };
    }
    if (Object.hasOwn(MATH_ALPHABETS, name)) {
      const alphabet = MATH_ALPHABETS[name];
      const body = group().replace(/<mi>([A-Za-z])<\/mi>/g, (_, c) => {
        const letter = alphabet.exceptions[c] || String.fromCodePoint(c.charCodeAt(0)
          + (/[A-Z]/.test(c) ? alphabet.upper - 65 : alphabet.lower - 97));
        return tag("mi", letter, ' mathvariant="normal"');
      });
      return { html: body };
    }
    if (Object.hasOwn(MATH_STYLES, name)) {
      return { html: tag("mstyle", group(), ` mathvariant="${MATH_STYLES[name]}" class="m-${name}"`) };
    }
    if (Object.hasOwn(ACCENTS, name)) {
      const below = name === "underline" || name === "underbrace";
      return { html: tag(below ? "munder" : "mover", group() + op(ACCENTS[name], ' stretchy="true"'),
        below ? ' accentunder="true"' : ' accent="true"'), forceLimits: name.endsWith("brace") };
    }
    if (["overset", "underset", "stackrel"].includes(name)) {
      const over = group(), base = group();
      return { html: tag(name === "underset" ? "munder" : "mover", base + over) };
    }
    if (["displaystyle", "textstyle", "scriptstyle", "scriptscriptstyle"].includes(name)) {
      const previous = display;
      display = name === "displaystyle";
      let body;
      try { body = seq(() => src[at] === "}" || src[at] === "&" || /^\\(?:\\|end\b|right\b)/.test(src.slice(at))); }
      finally { display = previous; }
      const size = name === "scriptstyle" ? "1" : name === "scriptscriptstyle" ? "2" : "0";
      return { html: tag("mstyle", body, ` displaystyle="${name === "displaystyle"}" scriptlevel="${size}"`) };
    }
    if (Object.hasOwn(MATH_SPACES, name)) return { html: `<mspace width="${MATH_SPACES[name]}"></mspace>` };
    if (name === "pmod") return { html: row(op("(") + tag("mi", "mod") + group() + op(")")) };
    if (NAMES.has(name)) {
      return { html: tag("mo", name === "bmod" ? "mod" : name, ' form="prefix"'),
        limits: /^(lim|limsup|liminf|max|min|sup|inf)$/.test(name) };
    }
    if (Object.hasOwn(SYMBOLS, name)) {
      const symbol = SYMBOLS[name];
      const large = /^(sum|prod|coprod|int|iint|iiint|oint|bigcup|bigcap|bigvee|bigwedge|bigoplus|bigotimes)$/
        .test(name);
      const identifier = /^[\p{L}]$/u.test(symbol);
      return { html: identifier ? tag("mi", symbol) : op(symbol, large ? ' largeop="true"' : ""),
        limits: large && !/int$/.test(name) };
    }
    return fail();
  };
  const atom = (single = false) => {
    if (++depth > 64 || ++steps > 6000) fail();
    try {
      skip();
      const c = src[at];
      if (c === undefined || /[}_^&]/.test(c)) fail();
      if (c === "\\") return command();
      if (c === "{") return { html: group() };
      const number = (single ? /^\d/ : /^(?:\d+(?:\.\d+)?|\.\d+)/).exec(src.slice(at));
      if (number) { at += number[0].length; return { html: tag("mn", number[0]) }; }
      const ch = String.fromCodePoint(src.codePointAt(at));
      at += ch.length;
      if (/[\p{L}\p{N}]/u.test(ch)) return { html: tag("mi", esc(ch)) };
      if (c === "~") return { html: '<mspace width=".333em"></mspace>' };
      return { html: op(({ "-": "−", "*": "∗", "'": "′" })[c] || ch,
        /[()[\]]/.test(c) ? ' stretchy="false"' : "") };
    } finally { depth--; }
  };
  const scripted = () => {
    const base = atom();
    let sub = "", sup = "";
    let limits = base.forceLimits || (base.limits && display);
    while (true) {
      skip();
      const mode = /^\\(limits|nolimits)(?![A-Za-z])/.exec(src.slice(at));
      if (mode) {
        at += mode[0].length;
        limits = mode[1] === "limits";
        // Explicit limits stay above/below even when the operator dictionary would move them inline.
        if (limits) base.html = base.html.replace(/^<mo(?=[ >])/, '<mo movablelimits="false"');
        continue;
      }
      const kind = src[at];
      if (kind !== "_" && kind !== "^" && kind !== "'") break;
      at++;
      if (kind === "'") {
        if (sup) fail();
        let primes = "′";
        while (src[at] === "'") { primes += "′"; at++; }
        sup = op(primes);
      } else if (kind === "_") { if (sub) fail(); sub = group(); }
      else { if (sup) fail(); sup = group(); }
    }
    if (!sub && !sup) return base.html;
    const name = limits ? sub && sup ? "munderover" : sub ? "munder" : "mover"
      : sub && sup ? "msubsup" : sub ? "msub" : "msup";
    return tag(name, base.html + sub + sup);
  };
  const seq = (stop) => {
    if (++depth > 64) fail();
    try {
      const out = [];
      skip();
      while (at < src.length && !stop()) {
        out.push(scripted());
        skip();
      }
      return row(out.join(""));
    } finally { depth--; }
  };
  try { return table(); } catch { return null; }
}

// Keep the original TeX in semantics for assistive tools; unsupported input is escaped, never silently dropped.
function mathHtml(source, display, block = false) {
  source = source.trim();
  const drawn = tex(source, display), cls = display ? "math display" : "math";
  if (drawn === null) return `<code class="${cls} m-src">${esc(source)}</code>`;
  const tag = block ? "div" : "span";
  return `<${tag} class="${cls}" title="${esc(source)}">`
    + `<math xmlns="http://www.w3.org/1998/Math/MathML" display="${display ? "block" : "inline"}">`
    + `<semantics>${drawn}<annotation encoding="application/x-tex">${esc(source)}</annotation></semantics>`
    + `</math></${tag}>`;
}

// Currency and shell variables are not math. Escaped dollars stay text, including inside an unfinished stream.
const INLINE_MATH = new RegExp([
  /(?<!\\)\\\(([\s\S]+?)\\\)/.source, /(?<!\\)\\\[([\s\S]+?)\\\]/.source,
  /(?<!\\)\$\$([\s\S]+?)(?<!\\)\$\$/.source,
  /(?<![\\$\w])\$(?=\S)((?:\\\$|[^$\n])+?)(?<=\S)(?<!\\)\$(?![\w$({])/.source,
].join("|"), "g");
const looksLikeMath = (s) => /[\\^_=+<>{}|]|^[A-Za-z]{1,2}('*)$|^[A-Za-z]\w?\s*[-*/]\s*\w|\d/.test(s)
  && !/^\d+([.,]\d+)?$/.test(s.trim()) || /^[A-Za-z]$/.test(s);

// ---- Markdown -------------------------------------------------------------------------------------------------------
// Match escaped text without swallowing HTML entities used as quotes or angle brackets, or held inline markup.
function bareWebLinks(source, link) {
  const address = new RegExp(/(?<![\w/@.+-])https?:\/\//.source
    + /(?:(?!&(?:lt|gt|quot|#39);)[^\s<>\u0000-\u0003，。！？；：、“”‘’（）【】《》])+/.source, "gi");
  return source.replace(address, (whole) => {
    let href = whole;
    // Sentence punctuation and unmatched wrappers belong to the prose, not to the destination.
    while (href) {
      const last = href.slice(-1), open = { ")": "(", "]": "[", "}": "{" }[last];
      if (open) {
        if (href.split(last).length <= href.split(open).length) break;
      } else if (!/[.,;:!?*~]/.test(last) || /&(?:amp|lt|gt|quot|#39);$/.test(href)) break;
      href = href.slice(0, -1);
    }
    if (!/^https?:\/\/.+$/i.test(href)) return whole;
    return link(href, href) + whole.slice(href.length);
  });
}

function inline(source) {
  // code first, then math: a $ in `code` is code; both are put back once the rest is marked up
  const codes = [], maths = [];
  let s = String(source).replace(/[\u0000-\u0003]/g, "").replace(/`([^`\n]+)`/g, (_, code) => {
    codes.push(esc(code));
    return `\u0000${codes.length - 1}\u0000`;
  }).replace(INLINE_MATH, (whole, paren, bracket, double, dollar) => {
    const body = paren ?? bracket ?? double ?? dollar;
    if (dollar !== undefined && !looksLikeMath(dollar)) return whole;
    maths.push(mathHtml(body, double !== undefined || bracket !== undefined));
    return `\u0002${maths.length - 1}\u0002`;
  });
  s = esc(s);
  const links = [];
  const hold = (html) => { links.push(html); return `\u0001${links.length - 1}\u0001`; };
  // an image of the machine's own (a path) is shown, fetched through the session; one on the web stays a link
  s = s.replace(/!\[([^\]\n]*)\]\(([^\s)]+)\)/g, (_, alt, src) => hold(/^https?:\/\//.test(src)
    ? webLink(src, alt || src)
    : `<img class="md-img" alt="${alt}" data-path="${src}">`));
  // an address may hold parentheses of its own (Wikipedia's do): a pair inside it is part of it
  const link = (href, text) => hold(webLink(href, text));
  const destination = new RegExp(/\[([^\]\n]+)\]\([ \t]*/.source
    + /(&lt;[^\n]*?&gt;|(?:[^\s()\u0000-\u0003]|\([^\s()\u0000-\u0003]*\))+)/.source
    + /(?:\s+&quot;[^\n]*?&quot;)?[ \t]*\)/.source, "g");
  s = s.replace(destination, (whole, text, raw) => {
    const href = raw.startsWith("&lt;") ? raw.slice(4, -4) : raw;
    if (!href || /[\u0000-\u0003]/.test(href)) return whole;
    if (/^https?:\/\//i.test(href)) return link(href, text);
    if (/^(?:[a-z][a-z0-9+.-]*:|[?#]|\/\/|\\)/i.test(href)
        && !/^file:\/\//i.test(href) && !/^[a-z]:[/\\]/i.test(href)) return whole;
    return hold(`<span class="file-link"><button type="button" class="file-open" data-file="${href}"`
      + ` title="Preview ${href}">${fileIcon(href)}${text}</button>`
      + `<button type="button" class="file-more" data-file="${href}"`
      + ` aria-label="File actions: ${href}" title="File actions" aria-haspopup="menu">⋯</button></span>`);
  }).replace(/&lt;(https?:\/\/(?:(?!&(?:lt|gt);)[^\s\u0000-\u0003])+)&gt;/gi, (_, href) => link(href, href));
  s = bareWebLinks(s, link)
       .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
       .replace(/(^|[^_\w])__([^_\n]+)__(?![_\w])/g, "$1<strong>$2</strong>")
       .replace(/(^|[^*\w])\*([^*\s][^*\n]*)\*(?![*\w])/g, "$1<em>$2</em>")
       .replace(/(^|[^_\w])_([^_\s][^_\n]*)_(?![_\w])/g, "$1<em>$2</em>")
       .replace(/~~([^~\n]+)~~/g, "<del>$1</del>")
       .replace(/\n/g, "<br>")
       .replace(/\u0001(\d+)\u0001/g, (_, i) => links[i])
       .replace(/\u0002(\d+)\u0002/g, (_, i) => maths[i]);
  return s.replace(/\u0000(\d+)\u0000/g, (_, i) => `<code>${codes[i]}</code>`);
}

function markdown(source) {
  const lines = String(source).replace(/\r\n?/g, "\n").split("\n");
  const out = [];
  let para = [];
  // a line break the model wrote stays one, as in the terminal and in other chat interfaces
  const flush = () => { if (para.length) { out.push(`<p>${inline(para.join("\n"))}</p>`); para = []; } };
  const cells = (row) => {                            // a | inside `code` is not a column's edge
    const out = [];
    let cell = "", code = false;
    for (const ch of row.trim().replace(/^\|/, "").replace(/(?<!\\)\|$/, "")) {
      if (ch === "`") code = !code;
      if (ch === "|" && !code && !cell.endsWith("\\")) { out.push(cell.trim()); cell = ""; } else cell += ch;
    }
    out.push(cell.trim());
    return out.map((c) => c.replace(/\\\|/g, "|"));
  };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const fence = line.match(/^\s*(```+|~~~+)\s*([\w+#.-]*)/);
    const display = /^\s*(\$\$|\\\[)/.exec(line);
    if (fence) {
      flush();
      const body = [];
      for (i++; i < lines.length && !lines[i].trim().startsWith(fence[1]); i++) body.push(lines[i]);
      out.push(codeBlock(body.join("\n"), fence[2]));
    } else if (display) {                             // $$ ... $$ or \[ ... \], on one line or several
      const close = display[1] === "$$" ? "$$" : "\\]";
      const rest = line.slice(display.index + display[0].length);
      const body = [];
      let end = rest.indexOf(close), j = i;
      if (end >= 0) body.push(rest.slice(0, end));
      else {
        body.push(rest);
        for (j = i + 1; j < lines.length && lines[j].indexOf(close) < 0; j++) body.push(lines[j]);
        if (j < lines.length) { end = lines[j].indexOf(close); body.push(lines[j].slice(0, end)); }
      }
      const after = end >= 0 ? (j === i ? rest : lines[j]).slice(end + close.length) : "";
      if (end < 0 || after.trim()) { para.push(line); continue; }   // not closed, or more after it: text
      flush();
      out.push(mathHtml(body.join("\n"), true, true));
      i = j;
    } else if (/^#{1,6}\s/.test(line)) {
      flush();
      const tag = `h${line.match(/^#+/)[0].length}`;
      out.push(`<${tag}>${inline(line.replace(/^#+\s+/, "").replace(/\s+#+$/, ""))}</${tag}>`);
    } else if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) {
      flush();
      out.push("<hr>");
    } else if (/^\s*\|.*\|\s*$/.test(line) && /^\s*\|?[\s:|-]*-[\s:|-]*\|?\s*$/.test(lines[i + 1] || "")) {
      flush();
      const head = cells(line);
      const rows = [];
      for (i += 2; i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i]); i++) rows.push(cells(lines[i]));
      i--;
      out.push('<div class="table"><table><thead><tr>' + head.map((c) => `<th>${inline(c)}</th>`).join("")
               + "</tr></thead><tbody>"
               + rows.map((r) => "<tr>" + r.map((c) => `<td>${inline(c)}</td>`).join("") + "</tr>").join("")
               + "</tbody></table></div>");
    } else if (/^\s*([-*+]|\d+[.)])\s+/.test(line)) {
      flush();
      const stack = [];                                 // open lists, by the indent of their items
      let html = "";
      for (; i < lines.length; i++) {
        const item = lines[i].match(/^(\s*)([-*+]|\d+[.)])\s+(.*)$/);
        if (!item) {
          if (!lines[i].trim()) {                     // a blank line between items: the same list goes on
            const next = lines[i + 1] || "";
            if (stack.length && (/^\s*([-*+]|\d+[.)])\s+/.test(next) || /^\s{2,}\S/.test(next))) continue;
            break;
          }
          if (!(/^\s+/.test(lines[i]) && stack.length)) break;
          const inner = lines[i].match(/^(\s*)(```+|~~~+)\s*([\w+#.-]*)/);
          if (inner) {                                // a code block in an item, indented with it
            const body = [];
            for (i++; i < lines.length && !lines[i].trim().startsWith(inner[2]); i++) {
              body.push(lines[i].startsWith(inner[1]) ? lines[i].slice(inner[1].length) : lines[i].trimStart());
            }
            html += codeBlock(body.join("\n"), inner[3]);
            continue;
          }
          html += "<br>" + inline(lines[i].trim());   // an indented line goes on with the item above it
          continue;
        }
        const indent = item[1].length, tag = /\d/.test(item[2]) ? "ol" : "ul";
        while (stack.length && indent < stack[stack.length - 1].indent) html += `</li></${stack.pop().tag}>`;
        if (!stack.length || indent > stack[stack.length - 1].indent) {
          stack.push({ indent, tag });
          const start = tag === "ol" ? parseInt(item[2], 10) : 1;
          html += start !== 1 ? `<ol start="${start}">` : `<${tag}>`;
        } else {
          html += "</li>";
        }
        const box = item[3].match(/^\[( |x|X)\]\s+(.*)$/);
        html += box ? `<li class="task"><span class="box${box[1] === " " ? "" : " on"}"></span>${inline(box[2])}`
          : `<li>${inline(item[3])}`;
      }
      i--;
      while (stack.length) html += `</li></${stack.pop().tag}>`;
      out.push(html);
    } else if (/^\s*>/.test(line)) {
      flush();
      const quote = [];
      for (; i < lines.length && /^\s*>/.test(lines[i]); i++) quote.push(lines[i].replace(/^\s*>\s?/, ""));
      i--;
      out.push(`<blockquote>${markdown(quote.join("\n"))}</blockquote>`);
    } else if (!line.trim()) {
      flush();
    } else {
      para.push(line);
    }
  }
  flush();
  return out.join("\n");
}

// ---- diffs ----------------------------------------------------------------------------------------------------------
// A unified diff as one block per file, each line marked as added, removed, a hunk header or context.
// A file's language by its name, for colouring the lines of its diff as code blocks are coloured.
const EXT_LANG = {
  py: "py", js: "js", mjs: "js", cjs: "js", jsx: "js", ts: "ts", tsx: "ts", sh: "sh", bash: "sh", zsh: "sh",
  rb: "rb", go: "go", rs: "rs", java: "java", kt: "kt", c: "c", h: "c", cc: "cpp", cpp: "cpp", hpp: "cpp",
  cs: "cs", swift: "swift", php: "php", yaml: "yaml", yml: "yaml", toml: "toml", json: "json", jsonl: "json",
  jsonc: "jsonc", css: "css", scss: "css", sql: "sql", lua: "lua", r: "r", ini: "ini", dockerfile: "dockerfile",
  makefile: "make", tex: "latex", latex: "latex", sty: "latex", cls: "latex", bib: "bibtex",
  html: "html", htm: "html", xml: "xml", svg: "xml",
};
const langOf = (path) => {
  const name = path.split("/").pop().toLowerCase();
  return EXT_LANG[name] || EXT_LANG[name.split(".").pop()] || "";
};

function diffHtml(patch, split = false) {
  const files = [];
  let current = null;
  for (const line of String(patch).split("\n")) {
    if (line.startsWith("diff --git ")) {
      const name = line.match(/ b\/(.*)$/);
      current = { path: name ? name[1] : line.slice(11), rows: [] };
      files.push(current);
    } else if (current && !/^(index |--- |\+\+\+ |new file|deleted file|old mode|new mode|similarity)/.test(line)) {
      current.rows.push(line);
    }
  }
  // each line with its number (the new file's, or the old one's for a removed line): a click on the number
  // comments on that line
  const cell = (row, lang) => {
    if (row === undefined) return '<div class="d-empty"></div>';
    const { line, num } = row;
    const cls = line.startsWith("@@") ? "d-hunk" : line.startsWith("+") ? "d-add"
      : line.startsWith("-") ? "d-del" : "d-ctx";
    if (line.startsWith("Binary files")) return '<div class="d-note">Binary file</div>';
    const text = cls === "d-hunk" ? line : line.slice(1);
    const body = cls === "d-hunk" ? esc(text) : lang ? highlight(text, lang) : esc(text);
    const number = cls === "d-hunk" ? "" : `<span class="d-num" data-line="${num}" title="Comment on line ${num}"`
      + ` role="button" tabindex="-1">${num}</span>`;
    return `<div class="${cls}">${number}<span class="d-sign">${cls === "d-add" ? "+" : cls === "d-del" ? "−" : ""}`
      + `</span><span class="d-text">${body || " "}</span></div>`;
  };
  return files.map((f) => {
    const lang = langOf(f.path);
    while (f.rows.length && f.rows[f.rows.length - 1] === "") f.rows.pop();      // the patch's last newline
    let oldNo = 0, newNo = 0;
    const numbered = f.rows.map((line) => {
      const hunk = line.match(/^@@ -(\d+)(?:,\d+)? \+(\d+)/);
      if (hunk) { oldNo = +hunk[1]; newNo = +hunk[2]; return { line, num: 0 }; }
      if (line.startsWith("+")) return { line, num: newNo++ };
      if (line.startsWith("-")) return { line, num: oldNo++ };
      if (line.startsWith(" ")) { oldNo++; return { line, num: newNo++ }; }
      return { line, num: 0 };
    });
    const rows = [];
    for (let i = 0; i < numbered.length; i++) {
      const row = numbered[i], line = row.line;
      if (!split) { rows.push(cell(row, lang)); continue; }
      if (/^[+-]/.test(line)) {
        const removed = [], added = [];
        while (i < numbered.length && numbered[i].line.startsWith("-")) removed.push(numbered[i++]);
        while (i < numbered.length && numbered[i].line.startsWith("+")) added.push(numbered[i++]);
        i--;
        for (let n = 0; n < Math.max(removed.length, added.length); n++) {
          rows.push(`<div class="d-pair">${cell(removed[n], lang)}${cell(added[n], lang)}</div>`);
        }
      } else if (line.startsWith(" ")) rows.push(`<div class="d-pair">${cell(row, lang)}${cell(row, lang)}</div>`);
      else rows.push(cell(row, lang));
    }
    const width = f.rows.reduce((longest, line) => Math.max(longest, [...line.slice(1)]
      .reduce((n, ch) => n + (ch.charCodeAt(0) > 255 ? 2 : 1), 0)), 12) + 10;
    return `<details class="d-file" data-path="${esc(f.path)}" open><summary>${fileIcon(f.path)}${esc(f.path)}`
      + `</summary><div class="d-body${split ? " split" : ""}" style="--split-width:${width}ch">`
      + `${rows.join("")}</div></details>`;
  }).join("");
}

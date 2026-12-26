"""Recognize the language of a piece of code and the file extension it wants.

The engines answer with generated code, often wrapped in a fenced block. This
module tells what language the code is in and what extension the file it should
be saved as. It is pure (no I/O) and unit-tested on its own.

The language is found, in order:
1. a fenced block with a language tag (```python): the tag, if it is known;
2. a shebang line (#!/usr/bin/env python3): the interpreter names the language;
3. the code that parses as JSON: it is JSON;
4. the syntax of the code, scored against every known language;
5. otherwise "text".
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

# A fenced code block: ``` (or ~~~) with an optional language tag on the opening
# line. Group 1 is the fence, 2 the tag, 3 the content.
FENCED = re.compile(r"(```|~~~)[ \t]*([A-Za-z0-9_+#.-]*)[ \t]*\r?\n(.*?)\1", re.DOTALL)

# A fence tag (as written after the ```) -> language id.
FENCE_TAGS = {
    "python": "python", "py": "python",
    "javascript": "javascript", "js": "javascript",
    "typescript": "typescript", "ts": "typescript",
    "c": "c",
    "cpp": "cpp", "c++": "cpp", "cxx": "cpp",
    "csharp": "csharp", "c#": "csharp",
    "java": "java",
    "go": "go", "golang": "go",
    "rust": "rust", "rs": "rust",
    "ruby": "ruby", "rb": "ruby",
    "php": "php",
    "bash": "shell", "sh": "shell", "shell": "shell", "zsh": "shell", "console": "shell",
    "html": "html", "xml": "html",
    "css": "css",
    "sql": "sql",
    "json": "json",
    "yaml": "yaml", "yml": "yaml",
    "swift": "swift",
    "kotlin": "kotlin", "kt": "kotlin",
    "scala": "scala",
    "lua": "lua",
    "perl": "perl", "pl": "perl",
    "r": "r",
    "dart": "dart",
    "haskell": "haskell", "hs": "haskell",
    "elixir": "elixir", "ex": "elixir",
    "clojure": "clojure", "clj": "clojure",
    "matlab": "matlab", "octave": "matlab",
    "text": "text", "txt": "text",
}

# Interpreter named by a shebang -> language id.
_SHEBANG = {
    "python": "python", "python2": "python", "python3": "python",
    "bash": "shell", "sh": "shell", "zsh": "shell", "dash": "shell",
    "node": "javascript", "nodejs": "javascript",
    "perl": "perl", "ruby": "ruby", "php": "php", "lua": "lua",
}


@dataclass(frozen=True)
class Language:
    id: str
    label: str
    extension: str
    # (compiled regex, weight): the score of the language is the sum of the
    # weights of the signals present in the code (each signal counted once).
    signals: tuple[tuple[re.Pattern, float], ...] = ()


def _signals(pairs) -> tuple:
    return tuple((re.compile(p, re.IGNORECASE), w) for p, w in pairs)


_SPECS = {
    "python": Language("python", "Python", "py", _signals([
        (r"\bdef\s+\w+\s*\([^)]*\)\s*:", 5),
        (r"\bclass\s+\w+(\([^)]*\))?\s*:", 3),
        (r"^\s*from\s+[\w.]+\s+import\b", 4),
        (r"\bif\s+__name__\s*==", 5),
        (r"\belif\s", 3),
        (r"^\s*import\s+[\w.]+", 2),
        (r"\blambda\b", 2),
        (r"\bself\.", 2),
        (r"\bdef\s+\w+", 2),
        (r"\bprint\s*\(", 1),
        (r"\bNone\b", 1),
    ])),
    "javascript": Language("javascript", "JavaScript", "js", _signals([
        (r"\bmodule\.exports\b", 5),
        (r"\bfunction\s+\w+\s*\(", 3),
        (r"console\.log\(", 3),
        (r"=>", 3),
        (r"\bconst\s+\w+\s*=", 2),
        (r"\blet\s+\w+\s*=", 2),
        (r"\brequire\(", 2),
        (r"\bdocument\.", 3),
        (r"\bwindow\.", 2),
        (r"\btypeof\b", 2),
        (r"[!=]==", 1),
        (r"\bnew\s+\w+\(", 1),
    ])),
    "typescript": Language("typescript", "TypeScript", "ts", _signals([
        (r"\binterface\s+\w+", 4),
        (r"\btype\s+\w+\s*=", 3),
        (r":\s*(string|number|boolean|void|any|unknown)\b", 3),
        (r"\bas\s+const\b", 2),
        (r"\benum\s+\w+", 2),
        (r"\bimport\s*\{[^}]*\}\s*from\b", 2),
        (r"\bpublic\s+\w+\s*:", 2),
        (r"=>", 2),
    ])),
    "c": Language("c", "C", "c", _signals([
        (r"#include\s*<stdio\.h>", 5),
        (r"#include\s*<stdlib\.h>", 5),
        (r"#include\s*<string\.h>", 4),
        (r"#include\s*<", 3),
        (r"\bint\s+main\s*\(", 4),
        (r"\bprintf\s*\(", 2),
        (r"\bscanf\s*\(", 2),
        (r"\btypedef\s+\w+\s+\w+;", 2),
        (r"\bstruct\s+\w+\s*\{", 2),
        (r"\bmalloc\s*\(", 2),
        (r"\bfree\s*\(", 1),
    ])),
    "cpp": Language("cpp", "C++", "cpp", _signals([
        (r"#include\s*<iostream>", 5),
        (r"#include\s*<(vector|string|map|algorithm)>\b", 4),
        (r"\bstd::", 4),
        (r"\bnamespace\s+\w+", 3),
        (r"\btemplate\s*<", 4),
        (r"\busing\s+namespace\s+std;", 4),
        (r"\bcout\b", 2),
        (r"\bcin\b", 2),
        (r"::", 2),
        (r"\bint\s+main\s*\(", 3),
    ])),
    "csharp": Language("csharp", "C#", "cs", _signals([
        (r"\busing\s+System", 5),
        (r"Console\.WriteLine\(", 4),
        (r"\bstatic\s+void\s+Main\b", 5),
        (r"\bnamespace\s+\w+", 3),
        (r"\bpublic\s+class\s+\w+", 3),
        (r"\bvar\s+\w+\s*=", 1),
        (r"\bstring\s+\w+\s*=", 1),
        (r"\bint\s+\w+\s*=", 1),
    ])),
    "java": Language("java", "Java", "java", _signals([
        (r"System\.out\.println\(", 5),
        (r"\bimport\s+java\.", 5),
        (r"\bpublic\s+static\s+void\s+main\b", 4),
        (r"\bpublic\s+class\s+\w+", 3),
        (r"\bSystem\.err\b", 3),
        (r"\bprivate\s+\w+", 1),
        (r"\bnew\s+\w+\(", 1),
    ])),
    "go": Language("go", "Go", "go", _signals([
        (r"\bpackage\s+main\b", 5),
        (r"\bpackage\s+\w+", 4),
        (r"\bfunc\s+main\s*\(\s*\)", 4),
        (r"fmt\.Print\w*\(", 4),
        (r":=", 3),
        (r"\bfunc\s+\w+\s*\(", 3),
        (r"\bimport\s*\(", 2),
        (r"\bchan\s+\w+", 2),
        (r"\bgo\s+\w+\(", 2),
        (r"\bvar\s+\w+\s+\w+", 1),
    ])),
    "rust": Language("rust", "Rust", "rs", _signals([
        (r"\buse\s+std::", 4),
        (r"\bfn\s+main\s*\(\s*\)", 4),
        (r"\bprintln!\s*\(", 4),
        (r"\blet\s+mut\s+\w+", 3),
        (r"\bpub\s+fn\s+\w+", 3),
        (r"\bimpl\b", 3),
        (r"\bfn\s+\w+\s*\(", 2),
        (r"\bmatch\s+\w+\s*\{", 2),
        (r"\b->\s*\w+", 1),
        (r"\bString\b", 1),
    ])),
    "ruby": Language("ruby", "Ruby", "rb", _signals([
        (r"#\s*frozen_string_literal", 5),
        (r"\bputs\s", 3),
        (r"\bdef\s+\w+\s*;", 3),
        (r"require\s*['\"]", 3),
        (r"\bclass\s+\w+\b", 2),
        (r"\bdo\s*\|", 2),
        (r"\bdef\s+\w+", 2),
        (r"\bRails\b", 2),
        (r"=begin", 4),
        (r"\bend\b", 1),
    ])),
    "php": Language("php", "PHP", "php", _signals([
        (r"<\?php", 5),
        (r"\$\w+\s*=", 3),
        (r"\$_(GET|POST|REQUEST|SERVER)\b", 4),
        (r"\bfunction\s+\w+\s*\(", 2),
        (r"echo\s", 2),
        (r"\bfunction\s+\w+", 2),
        (r"\bprint\s*\(", 1),
    ])),
    "shell": Language("shell", "Shell", "sh", _signals([
        (r"\bif\s+\[", 3),
        (r"^\s*fi\s*$", 2),
        (r"\$\(", 2),
        (r"\bexport\s+\w+", 2),
        (r"\bfor\s+\w+\s+in\b", 2),
        (r"^\s*echo\s", 1),
        (r"\bthen\b", 1),
        (r"\bdone\b", 1),
        (r"\bsudo\s+\w+", 1),
        (r"\bcd\s+", 1),
        (r"--\w+", 1),
        (r"\bdo\b", 1),
    ])),
    "html": Language("html", "HTML", "html", _signals([
        (r"<!DOCTYPE\s+html>", 5),
        (r"<!doctype", 5),
        (r"<html[\s>]", 4),
        (r"<body[\s>]", 3),
        (r"<head[\s>]", 3),
        (r"<div[\s>]", 2),
        (r"<meta[\s>]", 2),
        (r"<script[\s>]", 2),
        (r"</\w+>", 2),
    ])),
    "css": Language("css", "CSS", "css", _signals([
        (r"@media\b", 4),
        (r"@keyframes\b", 4),
        (r":hover\b", 3),
        (r":nth-child\(", 3),
        (r"font-family\s*:", 3),
        (r":focus\b", 2),
        (r"background(-color)?\s*:", 2),
        (r"(margin|padding)\s*:", 2),
        (r"color\s*:\s*#[0-9a-f]{3,6}\b", 2),
        (r"^\s*[\w.#][\w#.-]*\s*\{", 2),
    ])),
    "sql": Language("sql", "SQL", "sql", _signals([
        (r"\bSELECT\b.+\bFROM\b", 5),
        (r"\bINSERT\s+INTO\b", 4),
        (r"\bCREATE\s+TABLE\b", 4),
        (r"\bUPDATE\s+\w+\s+SET\b", 3),
        (r"\bDELETE\s+FROM\b", 3),
        (r"\bGROUP\s+BY\b", 3),
        (r"\bORDER\s+BY\b", 3),
        (r"\bPRIMARY\s+KEY\b", 3),
        (r"\bALTER\s+TABLE\b", 3),
        (r"\bWHERE\b", 2),
        (r"\bJOIN\b", 2),
    ])),
    "json": Language("json", "JSON", "json", _signals([
        (r"^\s*[\{\[]", 2),
        (r"\"\w[\"\\w]*\"\s*:", 3),
        (r"^\s*[\}\]]\s*$", 1),
    ])),
    "yaml": Language("yaml", "YAML", "yml", _signals([
        (r"^\s*---\s*$", 3),
        (r"^\s*[\w.-]+\s*:\s*\S", 2),
        (r"^\s*-\s+\S", 2),
        (r"^\s*[\w.-]+\s*:\s*$", 2),
    ])),
    "swift": Language("swift", "Swift", "swift", _signals([
        (r"\bimport\s+(Foundation|SwiftUI|Combine|UIKit)\b", 4),
        (r"\b@(State|MainActor|Published|App|NSApplicationMain)\b", 4),
        (r"\bguard\s+let\b", 3),
        (r"\bif\s+let\b", 2),
        (r"\blet\s+\w+\s*:\s*\w+", 2),
        (r"\bvar\s+\w+\s*:\s*\w+", 2),
        (r"\bstruct\s+\w+\b", 2),
        (r"\bfunc\s+\w+\s*\(", 2),
        (r"\bprint\s*\(", 1),
    ])),
    "kotlin": Language("kotlin", "Kotlin", "kt", _signals([
        (r"\bfun\s+main\s*\(", 4),
        (r"\bimport\s+kotlin", 4),
        (r"\blateinit\s+var\b", 4),
        (r"\bdata\s+class\s+\w+", 3),
        (r"\bprintln\s*\(", 3),
        (r"\bval\s+\w+\s*=", 2),
        (r"\bvar\s+\w+\s*=", 2),
        (r"\bfun\s+\w+\s*\(", 2),
        (r"\bwhen\b", 1),
        (r"\b::\s*\w+", 1),
    ])),
    "scala": Language("scala", "Scala", "scala", _signals([
        (r"\bimport\s+scala", 4),
        (r"\bcase\s+class\s+\w+", 4),
        (r"\bobject\s+\w+\b", 3),
        (r"\bfor\s+\w+\s+<-\s+", 3),
        (r"\bdef\s+\w+\s*\(", 2),
        (r"\bval\s+\w+\s*=", 2),
        (r"\bextends\b", 2),
        (r"\bcase\s+\w+", 1),
    ])),
    "lua": Language("lua", "Lua", "lua", _signals([
        (r"\blocal\s+\w+\s*=", 3),
        (r"\bfunction\s+\w+\s*\(", 2),
        (r"\brequire\s*\(", 2),
        (r"^\s*--", 1),
        (r"\bend\b", 1),
        (r"\bthen\b", 1),
        (r"\bdo\b", 1),
        (r"\bprint\s*\(", 1),
    ])),
    "perl": Language("perl", "Perl", "pl", _signals([
        (r"\buse\s+strict\b", 4),
        (r"\buse\s+warnings\b", 4),
        (r"\bmy\s+\w+\s*=", 3),
        (r"s///", 3),
        (r"\bwhile\s*\(\s*<", 3),
        (r"\@_", 4),
        (r"\$\w+\s*=", 2),
        (r"\bprint\s", 1),
    ])),
    "r": Language("r", "R", "r", _signals([
        (r"\bggplot\s*\(", 4),
        (r"\bdata\.frame\s*\(", 3),
        (r"\bmodel\.frame\s*\(", 3),
        (r"\blibrary\s*\(", 3),
        (r"<-", 3),
        (r"\bfunction\s*\(", 2),
        (r"\bsummary\s*\(", 2),
        (r"\bprint\s*\(", 1),
    ])),
    "dart": Language("dart", "Dart", "dart", _signals([
        (r"\bvoid\s+main\s*\(\s*\)", 4),
        (r"\bimport\s+['\"]package:", 4),
        (r"\bFuture\s*<", 3),
        (r"\bclass\s+\w+\b", 2),
        (r"\bfinal\s+\w+", 2),
        (r"\bvar\s+\w+\s*=", 1),
        (r"\bconst\s+\w+", 1),
        (r"\bprint\s*\(", 1),
    ])),
    "haskell": Language("haskell", "Haskell", "hs", _signals([
        (r"\bmain\s*::\s*IO\b", 5),
        (r"\bimport\s+qualified\b", 4),
        (r"::", 3),
        (r"\bMaybe\b|\bEither\b", 2),
        (r"\bdo\b", 1),
        (r"\b->\b", 1),
        (r"\blet\b", 1),
        (r"\bwhere\b", 1),
    ])),
    "elixir": Language("elixir", "Elixir", "ex", _signals([
        (r"\bdefmodule\s+\w+", 4),
        (r"\bIO\.puts\b", 4),
        (r"\|>", 3),
        (r"\bdef\s+\w+\s*\(", 2),
        (r"\bend\b", 1),
        (r"\bdo\b", 1),
        (r"\buse\b", 1),
    ])),
    "clojure": Language("clojure", "Clojure", "clj", _signals([
        (r"\(\s*defn\s+\w+", 4),
        (r"\(\s*def\s+\w+", 3),
        (r"\(\s*ns\s+\w+", 3),
        (r"\(\s*println\s", 3),
        (r"\(\s*require\s", 2),
        (r"->", 1),
        (r"\(\s*do\s", 1),
    ])),
    "matlab": Language("matlab", "MATLAB", "m", _signals([
        (r"\bfor\s+\w+\s*=\s*\w+:\w+", 3),
        (r"\bdisp\s*\(", 3),
        (r"\bclc\b|\bclear\s+all\b", 2),
        (r"\bfunction\s+\w+", 2),
        (r"\bfprintf\s*\(", 2),
        (r"^\s*%", 1),
        (r"\bend\b", 1),
    ])),
    "text": Language("text", "Text", "txt"),
}

# In the order scored: a tie goes to the earlier language, so the result is
# deterministic.
LANGUAGES: dict[str, Language] = _SPECS


def _shebang_language(line: str) -> str | None:
    """The language named by a shebang line (#!/usr/bin/env python3), or None."""
    parts = line[2:].strip().split()
    if not parts:
        return None
    interp = parts[-1] if parts[0].endswith("/env") else parts[0]
    interp = interp.rsplit("/", 1)[-1]
    interp = re.sub(r"\d+$", "", interp)      # python3 -> python, node18 -> node
    return _SHEBANG.get(interp)


def extract_code(text: str) -> str:
    """The code in an answer: the content of its longest fenced block, else the text as is."""
    blocks = [m.group(3) for m in FENCED.finditer(text)]
    if blocks:
        return max(blocks, key=len).strip()
    return text.strip()


def _score(code: str) -> str:
    best, best_score = "text", 0
    for language in LANGUAGES.values():
        if not language.signals:
            continue
        score = sum(w for pattern, w in language.signals if pattern.search(code))
        if score > best_score:
            best, best_score = language.id, score
    return best


def detect_language(text: str) -> str:
    """The language id of the code in text: one of LANGUAGES, else "text"."""
    if not text or not text.strip():
        return "text"
    # 1. A fenced block that names its language: trust the tag.
    for m in FENCED.finditer(text):
        if m.group(2) in FENCE_TAGS:
            return FENCE_TAGS[m.group(2)]
    # 2. A shebang names the interpreter.
    first = text.lstrip("\ufeff").splitlines()[0]
    if first.startswith("#!"):
        if lang := _shebang_language(first):
            return lang
    code = extract_code(text)
    # 3. What parses as JSON is JSON (a YAML that is also JSON is called JSON).
    stripped = code.strip()
    if stripped[:1] in "{[":
        try:
            json.loads(stripped)
            return "json"
        except ValueError:
            pass
    # 4. The syntax itself.
    return _score(code)


def _clean_stem(stem: str) -> str:
    """A stem safe to use in a file name: no path, no odd characters, not too long."""
    stem = re.sub(r"[^\w.-]", "_", stem.strip(), flags=re.UNICODE)
    return stem.strip("._")[:64]


def extension_for(language: str) -> str:
    return LANGUAGES.get(language, LANGUAGES["text"]).extension


def label_for(language: str) -> str:
    return LANGUAGES.get(language, LANGUAGES["text"]).label


def filename_for(language: str, stem: str = "code") -> str:
    """The file name the code of `language` should be saved as, from a stem."""
    return f"{_clean_stem(stem) or 'code'}.{extension_for(language)}"


def analyze(text: str, stem: str = "code") -> dict:
    """What the code in text is and the file it should be saved as."""
    language = detect_language(text)
    return {
        "language": language,
        "label": label_for(language),
        "extension": extension_for(language),
        "filename": filename_for(language, stem),
        "code": extract_code(text),
    }

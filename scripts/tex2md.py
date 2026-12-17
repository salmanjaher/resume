#!/usr/bin/env python3
r"""Convert the resume's main.tex into Markdown (used to generate README.md).

This is tailored to the structure main.tex uses rather than being a general
LaTeX converter:

    \name{...}, \address{...}          -> "# Name" and the contact line
    \section{...}, \subsection{...}    -> "##" / "###" headings
    \textbf{A} $|$ B \hfill C          -> "### A" heading, then "B · *C*"
    left \hfill right                  -> "left · right"
    \\                                 -> line break between rows
    itemize / enumerate / \item        -> (nested) bullet lists
    \textbf \textit \emph \href \url   -> Markdown inline formatting

Unknown commands are dropped but their brace arguments are kept, so new
content shows up even if it isn't styled perfectly. If you add a new layout
macro to main.tex, teach it to this script.

Usage: tex2md.py main.tex [--pdf-url URL] > README.md
"""
import argparse
import re
import sys
from pathlib import Path

# ----------------------------------------------------------------------------
# Low-level helpers
# ----------------------------------------------------------------------------


def is_escaped(s, i):
    """True if s[i] is preceded by an odd number of backslashes."""
    n = 0
    while i - n - 1 >= 0 and s[i - n - 1] == "\\":
        n += 1
    return n % 2 == 1


def read_group(s, i):
    """Given s[i] == '{', return (contents, index after the matching '}')."""
    assert s[i] == "{", s[i:]
    depth = 0
    for j in range(i, len(s)):
        if s[j] in "{}" and not is_escaped(s, j):
            depth += 1 if s[j] == "{" else -1
            if depth == 0:
                return s[i + 1 : j], j + 1
    raise ValueError(f"Unbalanced braces near: {s[i:i + 60]!r}")


def brace_depth(s):
    depth = 0
    for j, c in enumerate(s):
        if c in "{}" and not is_escaped(s, j):
            depth += 1 if c == "{" else -1
    return depth


def skip_ws(s, i):
    while i < len(s) and s[i].isspace():
        i += 1
    return i


def skip_optional(s, i):
    """Skip an optional [..] argument starting at (or after whitespace from) i."""
    j = skip_ws(s, i)
    if j < len(s) and s[j] == "[":
        k = s.find("]", j)
        if k != -1:
            return k + 1
    return i


# ----------------------------------------------------------------------------
# URL masking: protects \href / \url targets from comment stripping and from
# text substitutions (~, --, % ...).
# ----------------------------------------------------------------------------

URLS = []
URL_TOKEN = "\x00URL{}\x00"


def unescape_url(u):
    u = re.sub(r"\\([%#_&$~{}])", r"\1", u.strip())
    return u.replace(" ", "%20").replace("(", "%28").replace(")", "%29")


def mask_urls(tex):
    out, i = [], 0
    pat = re.compile(r"\\(href|url)(?![A-Za-z])\s*\{")
    while m := pat.search(tex, i):
        if is_escaped(tex, m.start()):
            out.append(tex[i : m.end()])
            i = m.end()
            continue
        start = m.end() - 1
        # Read the raw URL; % inside it is literal, not a comment.
        depth, j = 0, start
        while j < len(tex):
            if tex[j] == "{" and not is_escaped(tex, j):
                depth += 1
            elif tex[j] == "}" and not is_escaped(tex, j):
                depth -= 1
                if depth == 0:
                    break
            j += 1
        URLS.append(unescape_url(tex[start + 1 : j]))
        out.append(tex[i : start] + "{" + URL_TOKEN.format(len(URLS) - 1) + "}")
        i = j + 1
    out.append(tex[i:])
    return "".join(out)


def url(token):
    m = re.fullmatch("\x00URL(\\d+)\x00", token.strip())
    return URLS[int(m.group(1))] if m else token.strip()


def strip_comments(tex):
    lines = []
    for line in tex.split("\n"):
        for j, c in enumerate(line):
            if c == "%" and not is_escaped(line, j):
                line = line[:j]
                break
        lines.append(line)
    return "\n".join(lines)


# ----------------------------------------------------------------------------
# Inline conversion
# ----------------------------------------------------------------------------

MATH = {
    r"\cdot": "·",
    "|": "|",
    r"\mid": "|",
    r"\vert": "|",
    r"\bullet": "•",
    r"\times": "×",
    r"\to": "→",
    r"\rightarrow": "→",
    r"\leftarrow": "←",
    r"\sim": "~",
    r"\approx": "≈",
    r"\pm": "±",
    r"\geq": "≥",
    r"\leq": "≤",
    r"\%": "%",
    r"\$": "$",
}

ESCAPED_CHARS = {"%": "%", "&": "&", "$": "$", "#": "#", "_": "_", "{": "{", "}": "}",
                 " ": " ", ",": " ", ";": " ", ":": " ", "!": "", "-": "", "/": "",
                 "\\": " "}

DROP_WITH_ARG = {"vspace", "hspace", "phantom", "label", "setlength", "addtolength"}
DROP = {"noindent", "centering", "raggedright", "raggedleft", "par", "newline", "linebreak",
        "smallskip", "medskip", "bigskip", "quad", "qquad", "tiny", "scriptsize",
        "footnotesize", "small", "normalsize", "large", "Large", "LARGE", "huge", "Huge",
        "bfseries", "itshape", "normalfont", "selectfont", "hline", "titlerule", "item",
        "clearpage", "newpage", "pagebreak", "nopagebreak"}
LITERALS = {"LaTeX": "LaTeX", "TeX": "TeX", "ldots": "…", "dots": "…", "textbar": "|",
            "textbullet": "•", "textendash": "–", "textemdash": "—", "&": "&",
            "textasciitilde": "~", "textbackslash": "\\", "copyright": "©", "hfill": " · "}
LITERALS.pop("&")

MD_SPECIAL = re.compile(r"([\\`*_\[\]<>])")


def md_text(s):
    """Plain LaTeX text -> Markdown text (typography + Markdown escaping)."""
    s = s.replace("---", "—").replace("--", "–")
    s = s.replace("``", "“").replace("''", "”").replace("`", "‘")
    s = s.replace("~", " ")
    return MD_SPECIAL.sub(r"\\\1", s)


def wrap(mark, inner):
    """Wrap inner in a Markdown emphasis mark, keeping outer spaces outside."""
    core = inner.strip()
    if not core:
        return inner
    lead = " " if inner[:1].isspace() else ""
    trail = " " if inner[-1:].isspace() else ""
    return f"{lead}{mark}{core}{mark}{trail}"


def inline(s):
    """Convert a run of inline LaTeX to Markdown."""
    out, buf, i = [], [], 0

    def flush():
        if buf:
            out.append(md_text("".join(buf)))
            buf.clear()

    while i < len(s):
        c = s[i]
        if c == "\\":
            m = re.match(r"\\([A-Za-z]+\*?|.)", s[i:])
            name = m.group(1).rstrip("*")
            j = i + m.end()
            if len(name) == 1 and not name.isalpha():  # \% \& \\ ...
                if name in ESCAPED_CHARS:
                    buf.append(ESCAPED_CHARS[name])
                    if name == "\\":
                        j = skip_optional(s, j)
                else:
                    buf.append(name)
                i = j
                continue
            flush()
            args = []

            def arg(j):
                j2 = skip_ws(s, j)
                if j2 < len(s) and s[j2] == "{":
                    return read_group(s, j2)
                return None, j

            if name == "href":
                target, j = arg(j)
                text, j = arg(j)
                label = inline(text or "") or md_text(url(target or ""))
                out.append(f"[{label.strip()}]({url(target or '')})")
            elif name == "url":
                target, j = arg(j)
                out.append(f"<{url(target or '')}>")
            elif name in ("textbf",):
                a, j = arg(j)
                out.append(wrap("**", inline(a or "")))
            elif name in ("textit", "emph", "textsl"):
                a, j = arg(j)
                out.append(wrap("*", inline(a or "")))
            elif name == "texttt":
                a, j = arg(j)
                out.append(f"`{a.strip()}`" if a and a.strip() else "")
            elif name in DROP_WITH_ARG:
                _, j = arg(j)
                if name in ("setlength", "addtolength"):
                    _, j = arg(j)
            elif name in LITERALS:
                buf.append(LITERALS[name])
                if s[j : j + 2] == "{}":
                    j += 2
            elif name in DROP:
                pass
            else:
                # Unknown command: keep the text of its brace arguments.
                while True:
                    j = skip_optional(s, j)
                    a, j2 = arg(j)
                    if a is None:
                        break
                    args.append(inline(a))
                    j = j2
                out.append(" ".join(args))
            i = j
        elif c == "{":
            flush()
            inner, i = read_group(s, i)
            out.append(inline(inner))
        elif c == "}":
            i += 1
        elif c == "$" and not is_escaped(s, i):
            k = s.find("$", i + 1)
            if k == -1:
                buf.append(c)
                i += 1
                continue
            math = s[i + 1 : k].strip()
            buf.append(MATH.get(math, re.sub(r"[\\{}]", "", math)))
            i = k + 1
        elif c == "\x00":  # stray masked URL (e.g. inside an unknown macro)
            k = s.index("\x00", i + 1)
            flush()
            out.append(md_text(url(s[i : k + 1])))
            i = k + 1
        else:
            buf.append(c)
            i += 1
    flush()
    return re.sub(r"[ \t\n]+", " ", "".join(out)).strip()


# ----------------------------------------------------------------------------
# Block structure
# ----------------------------------------------------------------------------

def split_rows(par):
    r"""Split a paragraph on top-level \\ line breaks."""
    rows, depth, start, j = [], 0, 0, 0
    while j < len(par):
        c = par[j]
        if c in "{}" and not is_escaped(par, j):
            depth += 1 if c == "{" else -1
        elif depth == 0 and par.startswith("\\\\", j) and not is_escaped(par, j):
            rows.append(par[start:j])
            j = skip_optional(par, j + 2)
            start = j
            continue
        j += 1
    rows.append(par[start:])
    return [r for r in rows if r.strip()]


def split_hfill(row):
    r"""Split a row on the first top-level \hfill."""
    depth = 0
    for j, c in enumerate(row):
        if c in "{}" and not is_escaped(row, j):
            depth += 1 if c == "{" else -1
        elif depth == 0 and row.startswith("\\hfill", j) and not is_escaped(row, j):
            return row[:j], row[j + len("\\hfill") :]
    return row, ""


def convert_row(row):
    """Return ('entry', title, subline) or ('text', line)."""
    left, right = split_hfill(row.strip())
    left = re.sub(r"^(\\noindent\s*)+", "", left.strip())
    right = inline(right)

    if left.startswith("\\textbf{"):
        title, j = read_group(left, len("\\textbf"))
        rest = left[j:].lstrip()
        m = re.match(r"\$\s*(\||\\mid|\\vert)\s*\$|\\textbar\b|\|", rest)
        if m:
            sub = inline(rest[m.end() :])
            if right:
                sub = f"{sub} · *{right}*" if sub else f"*{right}*"
            return ("entry", inline(title), sub)

    text = inline(left)
    if right:
        text = f"{text} · {right}" if text else right
    return ("text", text)


def logical_lines(body):
    r"""Split into lines, joining lines whose braces don't balance, and putting
    structural commands (\section, \item, \begin/\end{itemize}) on their own lines."""
    body = re.sub(
        r"(?<!\\)(\\(?:section|subsection|name|address)\*?\s*\{|\\item(?![A-Za-z])|"
        r"\\(?:begin|end)\{(?:itemize|enumerate)\})",
        r"\n\1",
        body,
    )
    body = re.sub(r"(\\end\{(?:itemize|enumerate)\})", r"\1\n", body)
    out, pending = [], ""
    for line in body.split("\n"):
        pending = f"{pending} {line.strip()}" if pending else line.strip()
        if brace_depth(pending) <= 0:
            out.append(pending)
            pending = ""
    if pending:
        out.append(pending)
    return out


HEADING = re.compile(r"\\(name|address|section|subsection)(\*?)\s*(?=\{)")


def convert(tex, pdf_url=None):
    URLS.clear()
    tex = strip_comments(mask_urls(tex))
    if "\\begin{document}" in tex:
        tex = tex.split("\\begin{document}", 1)[1]
    tex = tex.split("\\end{document}", 1)[0]

    md = []
    par = []  # text lines of the current paragraph
    depth = 0  # list nesting depth

    def flush_par():
        if not par:
            return
        rows = split_rows(" ".join(par))
        par.clear()
        block = []

        def end_block():
            if block:
                md.extend(l + ("\\" if k < len(block) - 1 else "") for k, l in enumerate(block))
                md.append("")
                block.clear()

        for r in rows:
            kind, *vals = convert_row(r)
            if kind == "entry":
                end_block()
                title, sub = vals
                md.extend([f"### {title}", ""])
                if sub:
                    block.append(sub)
            elif vals[0]:
                block.append(vals[0])
        end_block()

    for line in logical_lines(tex):
        if not line.strip():
            if depth == 0:
                flush_par()
            continue

        if m := HEADING.match(line):
            flush_par()
            arg, j = read_group(line, m.end())
            kind, text = m.group(1), inline(arg)
            if kind == "name":
                md += [f"# {text}", ""]
                if pdf_url:
                    md += [f"**[Download PDF]({pdf_url})**", ""]
            elif kind == "address":
                md += [text, ""]
            elif kind == "section":
                md += [f"## {text}", ""]
            else:
                md += [f"### {text}", ""]
            rest = line[j:]
            if inline(rest):
                par.append(rest)
            continue

        if m := re.match(r"\\begin\{(itemize|enumerate)\}", line):
            flush_par()
            depth += 1
            rest = line[skip_optional(line, m.end()) :]
            if inline(rest) and md and md[-1].lstrip().startswith("- "):
                md[-1] += " " + inline(rest)
            continue

        if line.startswith("\\end{itemize}") or line.startswith("\\end{enumerate}"):
            depth = max(0, depth - 1)
            if depth == 0:
                md.append("")
            continue

        if depth > 0:
            if m := re.match(r"\\item(?![A-Za-z])", line):
                text = inline(line[skip_optional(line, m.end()) :])
                md.append("  " * (depth - 1) + "- " + text)
            elif md and md[-1].lstrip().startswith("- "):
                md[-1] += " " + inline(line)  # continuation of the previous item
            continue

        par.append(line)
    flush_par()

    text = "\n".join(md)
    return re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("tex", type=Path)
    ap.add_argument("--pdf-url", help="link to the published PDF, shown under the name")
    args = ap.parse_args()

    header = (
        f"<!-- Generated from {args.tex.name} by `make readme`. "
        "Edit the .tex file, not this one. -->\n\n"
    )
    sys.stdout.write(header + convert(args.tex.read_text(encoding="utf-8"), args.pdf_url))


if __name__ == "__main__":
    main()

"""Cross-platform LaTeX utilities and resilient JSON extraction for workflow stages."""
from functools import lru_cache
import json
import re
import subprocess

_UNICODE_TEX_MAP = {
    '—': '--',
    '–': '--',
    '“': '``',
    '”': "''",
    '‘': '`',
    '’': "'",
    '…': r'\ldots{}',
    '≥': r'$\ge$',
    '≤': r'$\le$',
    '±': r'$\pm$',
    '×': r'$\times$',
    '≠': r'$\ne$',
    '≈': r'$\approx$',
    '∈': r'$\in$',
    '→': r'$\rightarrow$',
    '←': r'$\leftarrow$',
    'α': r'$\alpha$',
    'β': r'$\beta$',
    'γ': r'$\gamma$',
    'δ': r'$\delta$',
    'Δ': r'$\Delta$',
    'σ': r'$\sigma$',
    'μ': r'$\mu$',
}

_TEX_SPECIAL = {
    '\\': r'\textbackslash{}',
    '&': r'\&',
    '%': r'\%',
    '$': r'\$',
    '#': r'\#',
    '_': r'\_',
    '{': r'\{',
    '}': r'\}',
    '~': r'\textasciitilde{}',
    '^': r'\textasciicircum{}',
}

# Match balanced inline math spans like $\alpha = 0.05$ without crossing '$' or matching currency like $100.
_INLINE_MATH = re.compile(r'(?<!\\)\$(?!\s)([^$\n]+?)(?<!\s)(?<!\\)\$')


def _escape_plain(segment: str) -> str:
    out = []
    for ch in str(segment):
        if ch in _TEX_SPECIAL:
            out.append(_TEX_SPECIAL[ch])
        elif ch in _UNICODE_TEX_MAP:
            out.append(_UNICODE_TEX_MAP[ch])
        else:
            out.append(ch)
    return ''.join(out)


def _looks_like_math(inner: str) -> bool:
    if not inner or '\n' in inner:
        return False
    stripped = inner.strip()
    # Treat currency amounts/ranges like "$100", "$0.50", or "$100-$200" as plain text, not math.
    if re.fullmatch(r'\d+(?:[.,]\d+)?(?:\s*[kKmMbB])?[-–—]?', stripped):
        return False
    return bool(re.search(r'[\\^_=<>+\-*/]|^[a-zA-Z](?:_[a-zA-Z0-9{}]+)?$', stripped))


def tex_escape(text: str, *, preserve_math: bool = False) -> str:
    """Escape text for pdflatex while mapping common Unicode math/punctuation safely."""
    raw = str(text)
    if not preserve_math:
        return _escape_plain(raw)
    parts = []
    cursor = 0
    for match in _INLINE_MATH.finditer(raw):
        inner = match.group(1)
        if not _looks_like_math(inner):
            continue
        parts.append(_escape_plain(raw[cursor:match.start()]))
        sanitized = inner
        for uni, rep in _UNICODE_TEX_MAP.items():
            sanitized = sanitized.replace(uni, rep.strip('$'))
        parts.append('$' + sanitized + '$')
        cursor = match.end()
    parts.append(_escape_plain(raw[cursor:]))
    return ''.join(parts)


def render_citations(escaped_text: str, refs: list) -> str:
    """Link [id], versionless [id], or escaped \\citep{id} tokens to \\bibitem keys."""
    result = escaped_text
    for index, ref in enumerate(refs or ()):
        if not isinstance(ref, dict) or not ref.get('id'):
            continue
        ref_id = str(ref['id'])
        target = r'\citep{ref' + str(index) + '}'
        variants = {ref_id, re.sub(r'v\d+$', '', ref_id)}
        for variant in variants:
            if not variant:
                continue
            result = result.replace(tex_escape('[' + variant + ']'), target)
            result = result.replace(tex_escape(r'\citep{' + variant + '}'), target)
            result = result.replace(tex_escape(r'\cite{' + variant + '}'), target)
    return result


@lru_cache(maxsize=8)
def is_miktex(executable: str = 'pdflatex') -> bool:
    """Detect MiKTeX so -disable-installer is never passed to TeX Live."""
    try:
        proc = subprocess.run([executable, '--version'], capture_output=True, text=True, timeout=10)
        banner = (proc.stdout or '') + (proc.stderr or '')
        return 'miktex' in banner.lower()
    except Exception:
        return False


def pdflatex_command(executable: str = 'pdflatex', tex_file: str = 'paper.tex') -> list:
    """Build a cross-platform pdflatex command safe on both TeX Live and MiKTeX."""
    cmd = [executable, '-no-shell-escape', '-interaction=nonstopmode', '-halt-on-error']
    if is_miktex(executable):
        cmd.append('-disable-installer')
    cmd.append(tex_file)
    return cmd


def extract_json_object(text: str):
    """Parse JSON robustly from raw strings, markdown code fences, or wrapped LLM prose."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError('Empty JSON response')
    cleaned = text.strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    # Try fenced blocks first (```json ... ``` or ``` ... ```)
    fence = re.search(r'```(?:json)?\s*(.*?)\s*```', cleaned, re.S | re.I)
    if fence:
        try:
            return json.loads(fence.group(1).strip())
        except json.JSONDecodeError:
            pass
    # Fall back to scanning for the first valid JSON object or array using raw_decode
    decoder = json.JSONDecoder()
    for index, ch in enumerate(cleaned):
        if ch in ('{', '['):
            try:
                value, _ = decoder.raw_decode(cleaned, index)
                return value
            except json.JSONDecodeError:
                continue
    raise ValueError('Could not extract valid JSON from model response')

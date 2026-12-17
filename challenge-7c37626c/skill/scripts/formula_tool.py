#!/usr/bin/env python3
"""Formula tool: MathML -> LaTeX transcription, XML cross-check, and numeric/unit checks.

Subcommands
-----------
  mathml <file.xml> [--out records.json]
      Convert every formula container of a supplied publisher/source XML into
      structure-preserving LaTeX records with source_id, xml_path, display number,
      MathML/TeX representations, annotations and phantom/invisible-operator notes.
  crosscheck --publisher <file.xml> --formulas <file.xml> [--out report.json]
      Match the derived source-formulas.xml subset against publisher-source.xml by
      source id (never by display number alone), reporting missing/extra ids and
      LaTeX differences.
  check --input <request.json> [--out result.json]
      Substitute supplied values (with units), check domain before simplification,
      propagate units over the original expression tree, convert prefixed units to
      canonical SI, compare the target unit and optional expected value.
  stats --input <request.json> [--out result.json]
      Paired population/sample variance and covariance for supplied equal-length lists.
  matrix --input <request.json> [--out result.json]
      Invertibility and inverse-product order check: (AB)^-1 = B^-1 A^-1, not A^-1 B^-1
      unless A and B commute.

No network, no hidden state. Missing information is reported as missing/unknown and is
never treated as zero. Every JSON output is finite (NaN/Infinity are never emitted).
"""
import argparse
import ast
import json
import math
import re
import sys
from fractions import Fraction
from pathlib import Path

# ---------------------------------------------------------------------------
# JSON helpers
# ---------------------------------------------------------------------------
MAX_FLOAT = 1.7976931348623157e308


def _clean_json(value):
    """Recursively make a value JSON-safe (no NaN/Infinity, numpy scalars ok)."""
    if isinstance(value, dict):
        return {str(k): _clean_json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean_json(v) for v in value]
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return None
        return value
    try:
        import mpmath  # type: ignore
        if isinstance(value, mpmath.mpf):
            f = float(value)
            if math.isnan(f) or math.isinf(f):
                return None
            return f
    except Exception:
        pass
    return value


def write_json(payload, out_path=None):
    text = json.dumps(_clean_json(payload), ensure_ascii=False, indent=2, allow_nan=False)
    if out_path:
        Path(out_path).write_text(text + "\n", encoding="utf-8")
    return text


# ---------------------------------------------------------------------------
# mode 1: MathML -> LaTeX
# ---------------------------------------------------------------------------
MATHML_NS = "http://www.w3.org/1998/Math/MathML"

GREEK = {
    "α": r"\alpha", "β": r"\beta", "γ": r"\gamma", "δ": r"\delta",
    "ε": r"\varepsilon", "ϵ": r"\epsilon", "ζ": r"\zeta", "η": r"\eta",
    "θ": r"\theta", "ϑ": r"\vartheta", "κ": r"\kappa", "λ": r"\lambda",
    "μ": r"\mu", "µ": r"\mu", "ν": r"\nu", "ξ": r"\xi", "ρ": r"\rho",
    "ϱ": r"\varrho", "σ": r"\sigma", "ς": r"\varsigma", "τ": r"\tau",
    "φ": r"\varphi", "ϕ": r"\phi", "χ": r"\chi", "ψ": r"\psi", "ω": r"\omega",
    "Γ": r"\Gamma", "Δ": r"\Delta", "Θ": r"\Theta", "Λ": r"\Lambda",
    "Ξ": r"\Xi", "Π": r"\Pi", "Σ": r"\Sigma", "Υ": r"\Upsilon",
    "Φ": r"\Phi", "Ψ": r"\Psi", "Ω": r"\Omega",
}

FUNCTIONS = {
    "sin": r"\sin", "cos": r"\cos", "tan": r"\tan", "cot": r"\cot",
    "sec": r"\sec", "csc": r"\csc", "arcsin": r"\arcsin", "arccos": r"\arccos",
    "arctan": r"\arctan", "sinh": r"\sinh", "cosh": r"\cosh", "tanh": r"\tanh",
    "log": r"\log", "ln": r"\ln", "exp": r"\exp", "lim": r"\lim",
    "max": r"\max", "min": r"\min", "sup": r"\sup", "inf": r"\inf",
    "det": r"\det", "dim": r"\dim", "ker": r"\ker", "gcd": r"\gcd",
    "arg": r"\arg", "deg": r"\deg",
}

OPERATORS = {
    "<": r"\lt", ">": r"\gt", "≤": r"\le", "≥": r"\ge", "≠": r"\ne",
    "×": r"\times", "÷": r"\div", "·": r"\cdot", "⋅": r"\cdot",
    "−": "-", "–": "-", "—": "-", "±": r"\pm", "∓": r"\mp",
    "∑": r"\sum", "∏": r"\prod", "∮": r"\oint", "∫": r"\int",
    "∂": r"\partial", "∇": r"\nabla", "∞": r"\infty", "≈": r"\approx",
    "≡": r"\equiv", "∼": r"\sim", "≃": r"\simeq", "∝": r"\propto",
    "→": r"\to", "←": r"\leftarrow", "⇒": r"\Rightarrow", "∈": r"\in",
    "∉": r"\notin", "⊂": r"\subset", "⊆": r"\subseteq", "∪": r"\cup",
    "∩": r"\cap", "∅": r"\emptyset", "∀": r"\forall", "∃": r"\exists",
    "∧": r"\wedge", "∨": r"\vee", "¬": r"\neg", "⋯": r"\cdots",
    "…": r"\ldots", "′": "'", "″": "''", "∗": "*", "∘": r"\circ",
    "⊗": r"\otimes", "⊕": r"\oplus", "⟨": r"\langle", "⟩": r"\rangle",
    "‖": r"\|", "∣": "|",
}

# Unicode invisible operators must not be silently dropped or rewritten.
INVISIBLE = {
    "\u2061": "",        # FUNCTION APPLICATION (sin(x), f(x))
    "\u2062": r"\," ,    # INVISIBLE TIMES (2x, m s)
    "\u2063": r"\," ,    # INVISIBLE SEPARATOR
    "\u2064": "+",       # INVISIBLE PLUS
    "\u2060": "",        # WORD JOINER (formatting only)
    "\u200b": "",        # ZERO WIDTH SPACE (formatting only)
    "\ufeff": "",
}


def local(tag):
    if not isinstance(tag, str):
        return ""
    if tag.startswith("{"):
        return tag.rsplit("}", 1)[-1]
    return tag


def children(node):
    return [c for c in node if isinstance(c.tag, str)]


def raw_text(node):
    return "".join(node.itertext()).strip()


def _escape_text(value):
    return value.replace("\\", r"\backslash ").replace("{", r"\{").replace("}", r"\}")


class MathMLConverter:
    """Structure-preserving MathML -> LaTeX conversion with explicit notes."""

    def __init__(self):
        self.notes = []
        self.phantom_ranges = []
        self.invisible_codes = []
        self.unknown_tags = []

    def convert(self, node):
        tag = local(node.tag)
        kids = children(node)

        if tag in {"math", "mrow", "mstyle", "mpadded", "mtd", "merror", "menclose", "maction"}:
            return " ".join(filter(None, (self.convert(k) for k in kids)))
        if tag == "semantics":
            # W3C MathML 3 5.1.1: the first child is the annotated expression;
            # annotation/annotation-xml are secondary representations, not more terms.
            main = ""
            for k in kids:
                if local(k.tag) in {"annotation", "annotation-xml"}:
                    continue
                main = self.convert(k)
                break
            return main
        if tag in {"annotation", "annotation-xml", "mspace", "none", "mprescripts"}:
            return ""
        if tag == "mphantom":
            value = " ".join(filter(None, (self.convert(k) for k in kids)))
            self.phantom_ranges.append({"hidden_latex": value,
                                        "node_id": node.get("id") or node.get("{http://www.w3.org/XML/1998/namespace}id")})
            return ""
        if tag == "mi":
            value = raw_text(node)
            if value in GREEK:
                return GREEK[value]
            if value in FUNCTIONS:
                return FUNCTIONS[value]
            variant = node.get("mathvariant", "")
            if len(value) > 1 or variant in {"normal", "roman", "bold", "italic", "sans-serif", "monospace"}:
                return r"\mathrm{" + _escape_text(value) + "}"
            return value
        if tag == "mn":
            return raw_text(node)
        if tag == "mo":
            value = raw_text(node)
            if value in INVISIBLE:
                if value not in {"\u2060", "\u200b", "\ufeff"}:
                    self.invisible_codes.append("U+%04X" % ord(value))
                return INVISIBLE[value]
            # Split multi-codepoint invisible/operator sequences.
            out = []
            for ch in value:
                if ch in INVISIBLE:
                    if ch not in {"\u2060", "\u200b", "\ufeff"}:
                        self.invisible_codes.append("U+%04X" % ord(ch))
                    out.append(INVISIBLE[ch])
                else:
                    out.append(OPERATORS.get(ch, ch))
            return "".join(out)
        if tag == "mtext":
            value = raw_text(node)
            return r"\text{" + _escape_text(value) + "}" if value else ""
        if tag == "mfrac":
            require(tag, kids, 2)
            num, den = self.convert(kids[0]), self.convert(kids[1])
            if node.get("linethickness") in {"0", "0pt", "0em"}:
                return r"\binom{" + num + "}{" + den + "}"
            return r"\frac{" + num + "}{" + den + "}"
        if tag in {"msub", "msup", "msubsup"}:
            require(tag, kids, 2 if tag != "msubsup" else 3)
            base = "{" + self.convert(kids[0]) + "}"
            if tag == "msub":
                return base + "_{" + self.convert(kids[1]) + "}"
            if tag == "msup":
                return base + "^{" + self.convert(kids[1]) + "}"
            return base + "_{" + self.convert(kids[1]) + "}^{" + self.convert(kids[2]) + "}"
        if tag in {"munder", "mover", "munderover"}:
            require(tag, kids, 2 if tag != "munderover" else 3)
            base = "{" + self.convert(kids[0]) + "}"
            if tag == "munder":
                return base + "_{" + self.convert(kids[1]) + "}"
            if tag == "mover":
                return base + "^{" + self.convert(kids[1]) + "}"
            return base + "_{" + self.convert(kids[1]) + "}^{" + self.convert(kids[2]) + "}"
        if tag == "mmultiscripts":
            require(tag, kids, 1)
            base = "{" + self.convert(kids[0]) + "}"
            out = base
            i = 1
            while i < len(kids):
                if local(kids[i].tag) == "mprescripts":
                    i += 1
                    continue
                sub = self.convert(kids[i])
                sup = self.convert(kids[i + 1]) if i + 1 < len(kids) else ""
                if sub:
                    out += "_{" + sub + "}"
                if sup:
                    out += "^{" + sup + "}"
                i += 2
            return out
        if tag == "msqrt":
            return r"\sqrt{" + " ".join(filter(None, (self.convert(k) for k in kids))) + "}"
        if tag == "mroot":
            require(tag, kids, 2)
            return r"\sqrt[" + self.convert(kids[1]) + "]{" + self.convert(kids[0]) + "}"
        if tag == "mtable":
            rows = []
            for row in kids:
                rtag = local(row.tag)
                if rtag not in {"mtr", "mlabeledtr"}:
                    raise ValueError("mtable contains non-row element %r" % rtag)
                cells = children(row)
                label = None
                if rtag == "mlabeledtr" and cells:
                    label = self.convert(cells[0])
                    cells = cells[1:]
                line = " & ".join(self.convert(c) for c in cells)
                if label:
                    line = line + r" \qquad (" + label + ")"
                rows.append(line)
            return r"\begin{matrix} " + r" \\ ".join(rows) + r" \end{matrix}"
        if tag == "mfenced":
            opening = node.get("open", "(") or ""
            closing = node.get("close", ")") or ""
            seps = node.get("separators", ",")
            sep = seps[0] if seps else ","
            inner = (" " + sep + " ").join(self.convert(k) for k in kids)
            return r"\left" + opening + " " + inner + r" \right" + closing
        if tag == "mglyph":
            self.notes.append("mglyph encountered (glyph image not transcribed)")
            return ""
        if tag == "malignmark":
            return ""
        self.unknown_tags.append(tag)
        self.notes.append("unknown MathML tag %r converted from children only" % tag)
        return " ".join(filter(None, (self.convert(k) for k in kids)))


def require(tag, kids, n):
    if len(kids) != n:
        raise ValueError("<%s> expects %d children, found %d" % (tag, n, len(kids)))


# -- TeX token comparison for annotations ------------------------------------
def _tokenize_tex(text):
    text = str(text or "")
    for token in (r"\left", r"\right", r"\,", r"\;", r"\!", r"\:", r"\quad", r"\qquad"):
        text = text.replace(token, " ")
    text = text.replace(r"\cdot", "*").replace(r"\times", "*")
    text = text.replace(r"\frac", " frac ")
    text = re.sub(r"\\mathrm\s*\{([^{}]*)\}", r"\1", text)
    tokens = re.findall(r"\\[A-Za-z]+|[A-Za-z]+|[0-9]+(?:\.[0-9]+)?|[+\-*/^_=()]|[^\s]", text)
    # Split multi-letter identifiers into characters so "2x" and "x^2" compare
    # as {2,x} vs {2,^,x}; LaTeX command names stay whole.
    out = []
    for t in tokens:
        if t in {"{", "}"}:
            continue
        if t.startswith("\\"):
            out.append(t)
        elif t.isalpha() and len(t) > 1:
            out.extend(list(t))
        else:
            out.append(t)
    return out


def _annotation_relation(primary_latex, annotation_tex):
    primary = _tokenize_tex(primary_latex)
    annotation = _tokenize_tex(annotation_tex)
    if sorted(primary) == sorted(annotation):
        return {"match": "same_tokens", "same_order": primary == annotation}
    return {"match": "different_tokens", "primary_tokens": primary, "annotation_tokens": annotation}


FORMULA_CONTAINER_TAGS = {
    "disp-formula", "inline-formula", "equation", "formula", "eq",
}
FORMULA_TAGS = FORMULA_CONTAINER_TAGS | {"math"}


def _xml_paths(root):
    """Return element -> path string like /article/body/sec[2]/disp-formula[1]."""
    paths = {}

    def walk(node, path):
        tag = local(node.tag)
        if not tag:
            return
        paths[node] = path
        counts = {}
        for child in children(node):
            ctag = local(child.tag)
            counts[ctag] = counts.get(ctag, 0) + 1
            walk(child, path + "/" + ctag + "[%d]" % counts[ctag])

    walk(root, "/" + local(root.tag) + "[1]")
    return paths


def _iter_with_ancestors(root):
    def walk(node, ancestors):
        yield node, ancestors
        for child in children(node):
            yield from walk(child, ancestors + [node])
    yield from walk(root, [])


def _first_attr(node, names):
    for name in names:
        value = node.get(name)
        if value:
            return value
    return None


def _parse_xml_file(path):
    import xml.etree.ElementTree as ET
    raw = Path(path).read_bytes()
    root = ET.fromstring(raw)
    return root


def _formula_record(container, conv, root, path, is_math_container=False):
    # locate descendant math / tex-math representations
    math_nodes = [n for n, _ in _iter_with_ancestors(container) if local(n.tag) == "math"]
    if is_math_container:
        math_nodes = [container]
    tex_nodes = [n for n, _ in _iter_with_ancestors(container) if local(n.tag) == "tex-math"]
    annotations = []
    for m in math_nodes:
        _, ann = _math_annotations(m)
        annotations.extend(ann)
    for t in tex_nodes:
        text = raw_text(t)
        if text:
            annotations.append({"kind": "tex-math", "encoding": "application/x-tex", "text": text})

    representations = []
    local_phantom = []
    local_invisible = []
    for m in math_nodes:
        c = MathMLConverter()
        latex = c.convert(m).strip()
        # merge notes into shared converter collectors
        conv.notes.extend(c.notes)
        conv.phantom_ranges.extend(c.phantom_ranges)
        conv.invisible_codes.extend(c.invisible_codes)
        conv.unknown_tags.extend(c.unknown_tags)
        local_phantom.extend(c.phantom_ranges)
        local_invisible.extend(c.invisible_codes)
        representations.append({"kind": "mathml",
                                "math_id": _first_attr(m, ["id", "{http://www.w3.org/XML/1998/namespace}id", "xref"]),
                                "latex": latex})

    source_id = _first_attr(container, ["id", "{http://www.w3.org/XML/1998/namespace}id", "source_id", "rid"])
    math_id = _first_attr(math_nodes[0], ["id", "{http://www.w3.org/XML/1998/namespace}id"]) if math_nodes else None
    label_node = next((n for n, _ in _iter_with_ancestors(container) if local(n.tag) == "label"), None)
    display_number = raw_text(label_node) if label_node is not None else _first_attr(container, ["number", "label"])

    primary = next((r["latex"] for r in representations if r["latex"]), None)
    if primary is None and tex_nodes:
        primary = raw_text(tex_nodes[0])
    if primary is None:
        # fall back to plain text content (e.g. an <mtext>-free <equation>)
        text = raw_text(container)
        primary = text if text else ""

    annotation_relations = []
    for ann in annotations:
        if ann.get("kind") == "tex-math" or "tex" in str(ann.get("encoding", "")):
            annotation_relations.append(_annotation_relation(primary, ann.get("text", "")))
        else:
            annotation_relations.append({"match": "unparsed_annotation_encoding",
                                         "encoding": ann.get("encoding")})
    conflict = any(r.get("match") == "different_tokens" for r in annotation_relations)

    notes = []
    if not math_nodes:
        notes.append("no MathML node found in container; primary taken from tex-math/text")
    if conflict:
        notes.append("primary MathML and TeX annotation have different token sets; both preserved, conflict kept")
    if local_phantom:
        notes.append("mphantom content is invisible and was excluded from the visible LaTeX")
    if local_invisible:
        notes.append("invisible operator codepoints present: " + ", ".join(sorted(set(local_invisible))))

    return {
        "formula_id": source_id or math_id or ("formula-%d" % conv.next_index()),
        "source_id": source_id,
        "math_id": math_id,
        "display_number": display_number,
        "xml_path": path,
        "latex": primary,
        "formula_status": "present" if primary else "unreadable",
        "representations": representations,
        "annotations": annotations,
        "annotation_relations": annotation_relations,
        "annotation_conflict": conflict,
        "phantom_present": bool(local_phantom),
        "invisible_operator_codes": sorted(set(local_invisible)),
        "notes": "; ".join(dict.fromkeys(notes)),
    }


def _math_annotations(math_node):
    annotations = []
    for n, _ in _iter_with_ancestors(math_node):
        tag = local(n.tag)
        if tag == "annotation":
            annotations.append({"kind": "annotation", "encoding": n.get("encoding"),
                                "text": raw_text(n)})
        elif tag == "annotation-xml":
            annotations.append({"kind": "annotation-xml", "encoding": n.get("encoding"),
                                "text": raw_text(n)})
    return math_node, annotations


def _new_converter():
    conv = MathMLConverter()
    conv._counter = 0

    def next_index():
        conv._counter += 1
        return conv._counter
    conv.next_index = next_index
    return conv


def mathml_records(xml_path):
    root = _parse_xml_file(xml_path)
    paths = _xml_paths(root)
    conv = _new_converter()
    records = []
    seen_containers = set()

    # 1) explicit formula containers (outermost only)
    for node, ancestors in _iter_with_ancestors(root):
        tag = local(node.tag)
        if tag not in FORMULA_CONTAINER_TAGS:
            continue
        if any(local(a.tag) in FORMULA_CONTAINER_TAGS for a in ancestors):
            continue
        if node in seen_containers:
            continue
        seen_containers.add(node)
        rec = _formula_record(node, conv, root, paths.get(node, ""), is_math_container=False)
        records.append(rec)

    # 2) bare <math> elements not inside a formula container
    if not records:
        for node, ancestors in _iter_with_ancestors(root):
            if local(node.tag) != "math":
                continue
            if any(local(a.tag) in FORMULA_CONTAINER_TAGS or local(a.tag) == "math" for a in ancestors):
                continue
            rec = _formula_record(node, conv, root, paths.get(node, ""), is_math_container=True)
            records.append(rec)
    else:
        # math nodes outside any formula container are still formulas (e.g. inline math)
        for node, ancestors in _iter_with_ancestors(root):
            if local(node.tag) != "math":
                continue
            if any(local(a.tag) in FORMULA_CONTAINER_TAGS or a in seen_containers for a in ancestors):
                continue
            if any(local(a.tag) == "math" for a in ancestors):
                continue
            rec = _formula_record(node, conv, root, paths.get(node, ""), is_math_container=True)
            records.append(rec)

    for i, rec in enumerate(records, 1):
        if rec["formula_id"] == "formula-%d" % i:
            pass
    # stable ids for anonymous formulas
    used = set()
    for i, rec in enumerate(records, 1):
        fid = rec["formula_id"]
        if not fid or fid in used:
            base = fid or "formula"
            fid = "%s#%d" % (base, i)
        used.add(fid)
        rec["formula_id"] = fid

    duplicates = {}
    for rec in records:
        sid = rec["source_id"]
        if sid:
            duplicates[sid] = duplicates.get(sid, 0) + 1
    duplicate_ids = sorted(k for k, v in duplicates.items() if v > 1)

    return {
        "status": "ok" if records else "no_formula_found",
        "source_artifact": str(xml_path),
        "formula_count": len(records),
        "formulas": records,
        "duplicate_source_ids": duplicate_ids,
        "phantom_ranges": conv.phantom_ranges,
        "invisible_operator_codes": sorted(set(conv.invisible_codes)),
        "unknown_tags": sorted(set(conv.unknown_tags)),
        "notes": list(dict.fromkeys(conv.notes)),
    }


# -- cross-check two XML files -----------------------------------------------
def _norm_latex(value):
    value = str(value or "")
    value = value.replace(r"\,", "").replace(r"\;", "").replace(r"\!", "")
    value = re.sub(r"\s+", "", value)
    value = value.replace("{", "").replace("}", "")
    return value


def crosscheck(publisher_path, formulas_path):
    pub = mathml_records(publisher_path)
    src = mathml_records(formulas_path)
    pub_by = {}
    for rec in pub["formulas"]:
        key = rec["source_id"] or rec["formula_id"]
        pub_by.setdefault(key, []).append(rec)
    src_by = {}
    for rec in src["formulas"]:
        key = rec["source_id"] or rec["formula_id"]
        src_by.setdefault(key, []).append(rec)
    matched, mismatched, missing, extra = [], [], [], []
    for key in sorted(src_by):
        if key not in pub_by:
            missing.append({"source_id": key, "formula_count": len(src_by[key]),
                            "latex": [r["latex"] for r in src_by[key]]})
            continue
        for a in src_by[key]:
            same_id_pub = pub_by[key]
            a_norm = _norm_latex(a["latex"])
            b_norm = _norm_latex(same_id_pub[0]["latex"])
            if a_norm == b_norm or any(_norm_latex(b["latex"]) == a_norm for b in same_id_pub):
                matched.append({"source_id": key, "xml_path": a["xml_path"],
                                "publisher_path": same_id_pub[0]["xml_path"]})
            else:
                mismatched.append({"source_id": key,
                                   "source_latex": a["latex"],
                                   "publisher_latex": [b["latex"] for b in same_id_pub],
                                   "source_path": a["xml_path"],
                                   "publisher_paths": [b["xml_path"] for b in same_id_pub]})
    for key in sorted(pub_by):
        if key not in src_by:
            extra.append({"source_id": key, "formula_count": len(pub_by[key])})
    status = "ok" if not mismatched and not missing else "mismatch"
    return {
        "status": status,
        "publisher_artifact": str(publisher_path),
        "formulas_artifact": str(formulas_path),
        "publisher_formula_count": pub["formula_count"],
        "source_formulas_count": src["formula_count"],
        "matched": matched,
        "mismatched": mismatched,
        "missing_in_publisher": missing,
        "publisher_only_ids": extra,
        "source_duplicate_ids": src["duplicate_source_ids"],
        "publisher_duplicate_ids": pub["duplicate_source_ids"],
    }


# ---------------------------------------------------------------------------
# mode 2: units
# ---------------------------------------------------------------------------
BASE_DIMS = ("kg", "m", "s", "A", "K", "mol", "cd")
ZERO_DIMS = (0.0,) * 7

_UNIT_DEFS = {
    "kg": ((1, 0, 0, 0, 0, 0, 0), 1.0),
    "g": ((1, 0, 0, 0, 0, 0, 0), 1e-3),
    "m": ((0, 1, 0, 0, 0, 0, 0), 1.0),
    "s": ((0, 0, 1, 0, 0, 0, 0), 1.0),
    "A": ((0, 0, 0, 1, 0, 0, 0), 1.0),
    "K": ((0, 0, 0, 0, 1, 0, 0), 1.0),
    "mol": ((0, 0, 0, 0, 0, 1, 0), 1.0),
    "cd": ((0, 0, 0, 0, 0, 0, 1), 1.0),
    "N": ((1, 1, -2, 0, 0, 0, 0), 1.0),
    "J": ((1, 2, -2, 0, 0, 0, 0), 1.0),
    "W": ((1, 2, -3, 0, 0, 0, 0), 1.0),
    "Pa": ((1, -1, -2, 0, 0, 0, 0), 1.0),
    "Hz": ((0, 0, -1, 0, 0, 0, 0), 1.0),
    "C": ((0, 0, 1, 1, 0, 0, 0), 1.0),
    "V": ((1, 2, -3, -1, 0, 0, 0), 1.0),
    "Ohm": ((1, 2, -3, -2, 0, 0, 0), 1.0),
    "Ω": ((1, 2, -3, -2, 0, 0, 0), 1.0),
    "T": ((1, 0, -2, -1, 0, 0, 0), 1.0),
    "eV": ((1, 2, -2, 0, 0, 0, 0), 1.602176634e-19),
    "rad": (ZERO_DIMS, 1.0),
    "sr": (ZERO_DIMS, 1.0),
    "deg": (ZERO_DIMS, math.pi / 180.0),
    "°": (ZERO_DIMS, math.pi / 180.0),
    "angstrom": ((0, 1, 0, 0, 0, 0, 0), 1e-10),
    "Å": ((0, 1, 0, 0, 0, 0, 0), 1e-10),
    "Aang": ((0, 1, 0, 0, 0, 0, 0), 1e-10),
    "min": ((0, 0, 1, 0, 0, 0, 0), 60.0),
    "h": ((0, 0, 1, 0, 0, 0, 0), 3600.0),
    "day": ((0, 0, 1, 0, 0, 0, 0), 86400.0),
    "L": ((0, 3, 0, 0, 0, 0, 0), 1e-3),
    "l": ((0, 3, 0, 0, 0, 0, 0), 1e-3),
    "%": (ZERO_DIMS, 0.01),
    "ppm": (ZERO_DIMS, 1e-6),
    "1": (ZERO_DIMS, 1.0),
    "": (ZERO_DIMS, 1.0),
}

_PREFIXES = {
    "Y": 1e24, "Z": 1e21, "E": 1e18, "P": 1e15, "T": 1e12, "G": 1e9,
    "M": 1e6, "k": 1e3, "h": 1e2, "da": 1e1, "d": 1e-1, "c": 1e-2,
    "m": 1e-3, "u": 1e-6, "µ": 1e-6, "μ": 1e-6, "n": 1e-9,
    "p": 1e-12, "f": 1e-15, "a": 1e-18,
}

SUPERSCRIPT = {"⁰": "0", "¹": "1", "²": "2", "³": "3", "⁴": "4", "⁵": "5",
               "⁶": "6", "⁷": "7", "⁸": "8", "⁹": "9", "⁻": "-", "⁺": "+"}


class UnknownUnit(ValueError):
    def __init__(self, name):
        self.unit_name = name
        super().__init__("unknown unit %r" % name)


def _normalize_unit_text(text):
    text = str(text or "").strip()
    text = text.replace("·", "*").replace("⋅", "*").replace("•", "*")
    text = text.replace("−", "-").replace("–", "-")
    text = text.replace("µ", "u").replace("μ", "u")
    # unicode superscripts: s⁻¹ -> s^-1
    out = []
    i = 0
    while i < len(text):
        ch = text[i]
        if ch in SUPERSCRIPT:
            j = i
            buf = []
            while j < len(text) and text[j] in SUPERSCRIPT:
                buf.append(SUPERSCRIPT[text[j]])
                j += 1
            out.append("^" + "".join(buf))
            i = j
        else:
            out.append(ch)
            i += 1
    text = "".join(out)
    text = text.replace("**", "^")
    return text.strip()


def _unit_lookup(name):
    if name in _UNIT_DEFS:
        dims, scale = _UNIT_DEFS[name]
        return _make_unit(scale, dims, name)
    # two-character prefix first (da)
    if len(name) > 2 and name[:2] in _PREFIXES and name[2:] in _UNIT_DEFS:
        dims, scale = _UNIT_DEFS[name[2:]]
        return _make_unit(_PREFIXES[name[:2]] * scale, dims, name)
    if len(name) > 1 and name[0] in _PREFIXES and name[1:] in _UNIT_DEFS:
        dims, scale = _UNIT_DEFS[name[1:]]
        return _make_unit(_PREFIXES[name[0]] * scale, dims, name)
    raise UnknownUnit(name)


def _make_unit(scale, dims, text=None):
    return {"scale": float(scale), "dims": tuple(float(d) for d in dims), "text": text}


def _unit_mul(a, b, sign=1):
    return _make_unit(a["scale"] * (b["scale"] ** sign),
                      tuple(x + sign * y for x, y in zip(a["dims"], b["dims"])))


def _unit_pow(a, power):
    return _make_unit(a["scale"] ** power, tuple(x * power for x in a["dims"]))


_UNIT_TOKEN_RE = re.compile(r"\s*(?:(?P<num>[0-9]+(?:\.[0-9]+)?)|(?P<name>[A-Za-z°%ΩÅ][A-Za-z0-9°%ΩÅ_]*)|(?P<op>[()*/^+\-]))")


def _tokenize_unit(text):
    text = _normalize_unit_text(text)
    tokens = []
    pos = 0
    while pos < len(text):
        m = _UNIT_TOKEN_RE.match(text, pos)
        if not m:
            if text[pos].isspace():
                pos += 1
                continue
            raise UnknownUnit(text[pos:].strip() or text)
        pos = m.end()
        if m.group("num"):
            tokens.append(("num", m.group("num")))
        elif m.group("name"):
            tokens.append(("name", m.group("name")))
        else:
            op = m.group("op")
            tokens.append(("op", op))
    # insert implicit multiplication between adjacent values / closing-open groups
    out = []
    for tok in tokens:
        if out:
            prev = out[-1]
            prev_is_value = prev[0] in {"num", "name"} or prev == ("op", ")")
            cur_is_value = tok[0] in {"num", "name"} or tok == ("op", "(")
            if prev_is_value and cur_is_value:
                out.append(("op", "*"))
        out.append(tok)
    return out


class _UnitParser:
    def __init__(self, tokens, raw):
        self.tokens = tokens
        self.pos = 0
        self.raw = raw

    def peek(self):
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def take(self):
        tok = self.peek()
        self.pos += 1
        return tok

    def parse(self):
        if not self.tokens:
            return _make_unit(1.0, ZERO_DIMS, "1")
        value = self.expr()
        if self.peek() is not None:
            raise ValueError("trailing unit token %r in %r" % (self.peek()[1], self.raw))
        return value

    def expr(self):
        value = self.factor()
        while True:
            tok = self.peek()
            if tok in (("op", "*"), ("op", "/")):
                self.take()
                rhs = self.factor()
                value = _unit_mul(value, rhs, 1 if tok[1] == "*" else -1)
            else:
                break
        return value

    def factor(self):
        tok = self.take()
        if tok is None:
            raise ValueError("empty unit expression")
        kind, val = tok
        if kind == "op" and val == "(":
            inner = self.expr()
            close = self.take()
            if close != ("op", ")"):
                raise ValueError("unbalanced '(' in unit %r" % self.raw)
            base = inner
        elif kind == "name":
            base = _unit_lookup(val)
        elif kind == "num":
            base = _make_unit(float(val), ZERO_DIMS, val)
        elif kind == "op" and val == "-":
            # unary minus is only meaningful as a sign in an exponent; here reject
            raise ValueError("unexpected '-' in unit %r" % self.raw)
        else:
            raise ValueError("unexpected unit token %r in %r" % (val, self.raw))
        tok = self.peek()
        if tok in (("op", "^"), ("op", "+"), ("op", "-")):
            if tok == ("op", "+"):
                self.take()
                tok = self.peek()
            exp = self._exponent()
            base = _unit_pow(base, exp)
        return base

    def _exponent(self):
        tok = self.peek()
        if tok == ("op", "^"):
            self.take()
            tok = self.peek()
        sign = 1.0
        if tok == ("op", "-"):
            self.take()
            sign = -1.0
            tok = self.peek()
        elif tok == ("op", "+"):
            self.take()
            tok = self.peek()
        if tok is None:
            raise ValueError("missing exponent in unit %r" % self.raw)
        if tok[0] == "num":
            self.take()
            return sign * float(tok[1])
        if tok[0] == "op" and tok[1] == "(":
            self.take()
            # allow (1/3) as an exponent
            inner = self._exponent_expr()
            close = self.take()
            if close != ("op", ")"):
                raise ValueError("unbalanced exponent in unit %r" % self.raw)
            return sign * inner
        raise ValueError("bad exponent token %r in unit %r" % (tok[1], self.raw))

    def _exponent_expr(self):
        value = float(self.take()[1])
        while self.peek() in (("op", "*"), ("op", "/")):
            op = self.take()[1]
            rhs = float(self.take()[1])
            value = value * rhs if op == "*" else value / rhs
        return value


def parse_unit(text):
    """Parse a unit string into {'scale', 'dims'}; None stays None (unknown)."""
    if text is None:
        return None
    if isinstance(text, dict) and "scale" in text and "dims" in text:
        return text
    text = str(text).strip()
    if text == "":
        return _make_unit(1.0, ZERO_DIMS, "1")
    # Fast path for pure names (also avoids treating 'm s' spaces as product here)
    if re.fullmatch(r"[A-Za-z°%ΩÅ]+", text) and text in _UNIT_DEFS:
        return _unit_lookup(text)
    tokens = _tokenize_unit(text)
    return _UnitParser(tokens, text).parse()


def format_unit(dims):
    num, den = [], []
    for name, power in zip(BASE_DIMS, dims):
        if abs(power) < 1e-12:
            continue
        target = num if power > 0 else den
        mag = abs(power)
        if abs(mag - round(mag)) < 1e-9:
            mag = int(round(mag))
        else:
            mag = round(mag, 6)
        target.append(name if mag == 1 else "%s^%s" % (name, mag))
    if not num and not den:
        return "1"
    top = "*".join(num) if num else "1"
    if not den:
        return top
    return "%s/(%s)" % (top, "*".join(den))


def _dims_equal(a, b, tol=1e-9):
    return all(abs(x - y) <= tol for x, y in zip(a, b))


_DERIVED_ALIASES = {
    "N": (1, 1, -2, 0, 0, 0, 0),
    "J": (1, 2, -2, 0, 0, 0, 0),
    "W": (1, 2, -3, 0, 0, 0, 0),
    "Pa": (1, -1, -2, 0, 0, 0, 0),
    "Hz": (0, 0, -1, 0, 0, 0, 0),
    "C": (0, 0, 1, 1, 0, 0, 0),
    "V": (1, 2, -3, -1, 0, 0, 0),
    "Ohm": (1, 2, -3, -2, 0, 0, 0),
    "T": (1, 0, -2, -1, 0, 0, 0),
}


def derived_aliases(dims):
    return [name for name, target in _DERIVED_ALIASES.items() if _dims_equal(dims, target)]


# ---------------------------------------------------------------------------
# mode 3: expression check
# ---------------------------------------------------------------------------
_ALLOWED_FUNCS = {
    "Abs", "abs", "sqrt", "exp", "log", "ln", "log10", "sin", "cos", "tan",
    "asin", "acos", "atan", "arcsin", "arccos", "arctan", "real_root",
    "sign", "floor", "ceil", "min", "max", "pow", "factorial",
}
_SAFE_CONSTANTS = {"pi": math.pi}


class EvalProblem(Exception):
    def __init__(self, code, detail, node=None):
        self.code = code
        self.detail = detail
        self.node = node
        super().__init__("%s: %s" % (code, detail))


class Checker:
    def __init__(self, request):
        self.request = request
        self.expression = request.get("expression")
        self.warnings = []
        self.dimension_issues = []
        self.domain_issues = []
        self.unit_unknown = []
        self.symbols = {}
        self.implicit_constants = set()
        self._load_symbols()

    # -- symbol preparation -------------------------------------------------
    def _load_symbols(self):
        substitutions = self.request.get("substitutions") or {}
        constants = self.request.get("constants") or {}
        for name, spec in list(constants.items()) + list(substitutions.items()):
            self.symbols[str(name)] = self._prep_symbol(name, spec)

    def _prep_symbol(self, name, spec):
        if isinstance(spec, dict):
            value = spec.get("value")
            has_unit_key = "unit" in spec
            unit_raw = spec.get("unit")
            if value is None:
                return {"value": None, "unit_raw": unit_raw, "unit": None,
                        "missing_value": True, "missing_unit": False, "unit_error": None}
            if not has_unit_key:
                # a dict that states no unit at all: record as missing unit
                return self._symbol_with_unit(name, value, "__missing__", True)
            return self._symbol_with_unit(name, value, unit_raw, False)
        if spec is None:
            return {"value": None, "unit_raw": None, "unit": None,
                    "missing_value": True, "missing_unit": False, "unit_error": None}
        # bare number: task convention says bare numbers are dimensionless
        return {"value": spec, "unit_raw": "1", "unit": _make_unit(1.0, ZERO_DIMS, "1"),
                "missing_value": False, "missing_unit": False, "unit_error": None}

    def _symbol_with_unit(self, name, value, unit_raw, missing_unit):
        if isinstance(value, bool) or not isinstance(value, (int, float, str)):
            return {"value": value, "unit_raw": unit_raw, "unit": None,
                    "missing_value": False, "missing_unit": missing_unit,
                    "unit_error": "non-numeric value"}
        try:
            number = float(value)
            if not math.isfinite(number):
                raise ValueError("non-finite value")
        except Exception as exc:
            return {"value": value, "unit_raw": unit_raw, "unit": None,
                    "missing_value": False, "missing_unit": missing_unit,
                    "unit_error": str(exc)}
        if missing_unit or unit_raw is None:
            return {"value": number, "unit_raw": unit_raw, "unit": None,
                    "missing_value": False, "missing_unit": True, "unit_error": None}
        try:
            unit = parse_unit(unit_raw)
        except Exception as exc:
            return {"value": number, "unit_raw": unit_raw, "unit": None,
                    "missing_value": False, "missing_unit": False, "unit_error": str(exc)}
        return {"value": number, "unit_raw": unit_raw, "unit": unit,
                "missing_value": False, "missing_unit": False, "unit_error": None}

    # -- AST helpers --------------------------------------------------------
    def parse(self):
        if not self.expression:
            raise EvalProblem("missing_expression", "request has no expression")
        try:
            tree = ast.parse(str(self.expression), mode="eval")
        except SyntaxError as exc:
            raise EvalProblem("syntax_error", str(exc))
        self.tree = tree.body
        return self.tree

    def _names(self, node):
        names = set()
        for n in ast.walk(node):
            if isinstance(n, ast.Name):
                if n.id in _ALLOWED_FUNCS or n.id in _SAFE_CONSTANTS:
                    continue
                if n.id in self.symbols:
                    names.add(n.id)
                else:
                    names.add(n.id)
        return names

    def missing_values(self):
        missing = []
        missing_units = []
        unknown_units = []
        for name in sorted(self._names(self.tree)):
            if name in _SAFE_CONSTANTS:
                continue
            if name not in self.symbols:
                missing.append(name)
                continue
            spec = self.symbols[name]
            if spec.get("missing_value") or spec.get("value") is None:
                missing.append(name)
            elif spec.get("unit_error"):
                unknown_units.append({"symbol": name, "unit": spec.get("unit_raw"),
                                      "error": spec.get("unit_error")})
            elif spec.get("missing_unit"):
                missing_units.append(name)
        return missing, missing_units, unknown_units

    # -- exact rational helper ---------------------------------------------
    def exact(self, node):
        try:
            if isinstance(node, ast.Constant):
                if isinstance(node.value, bool):
                    return None
                if isinstance(node.value, int):
                    return Fraction(node.value)
                if isinstance(node.value, float):
                    if not math.isfinite(node.value):
                        return None
                    return Fraction(str(node.value))
                return None
            if isinstance(node, ast.Name):
                if node.id == "pi":
                    return None
                spec = self.symbols.get(node.id)
                if not spec or spec.get("value") is None or spec.get("unit") is None:
                    return None
                dims = spec["unit"]["dims"]
                if any(abs(d) > 1e-12 for d in dims):
                    return None
                scale = Fraction(str(spec["unit"]["scale"]))
                return Fraction(str(spec["value"])) * scale
            if isinstance(node, ast.UnaryOp):
                val = self.exact(node.operand)
                if val is None:
                    return None
                if isinstance(node.op, ast.USub):
                    return -val
                if isinstance(node.op, ast.UAdd):
                    return val
                return None
            if isinstance(node, ast.BinOp):
                left, right = self.exact(node.left), self.exact(node.right)
                if left is None or right is None:
                    return None
                if isinstance(node.op, ast.Add):
                    return left + right
                if isinstance(node.op, ast.Sub):
                    return left - right
                if isinstance(node.op, ast.Mult):
                    return left * right
                if isinstance(node.op, ast.Div):
                    if right == 0:
                        return None
                    return left / right
                if isinstance(node.op, ast.Pow):
                    if right.denominator != 1:
                        return None
                    if abs(right.numerator) > 1000:
                        return None
                    try:
                        if right < 0 and left == 0:
                            return None
                        return left ** right.numerator
                    except Exception:
                        return None
                return None
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id == "real_root" and len(node.args) == 2:
                    base = self.exact(node.args[0])
                    degree = self.exact(node.args[1])
                    if base is None or degree is None or degree.denominator != 1:
                        return None
                    n = degree.numerator
                    if n == 0:
                        return None
                    sign = -1 if base < 0 else 1
                    if sign < 0 and n % 2 == 0:
                        return None
                    return Fraction(sign) * (abs(base) ** Fraction(1, n))
            return None
        except Exception:
            return None

    # -- numeric evaluation (canonical SI units) ----------------------------
    def _mp(self):
        import mpmath
        return mpmath

    def _num_of_symbol(self, name):
        if name == "pi":
            self.implicit_constants.add("pi")
            return self._mp().pi
        spec = self.symbols[name]
        if spec.get("value") is None:
            raise EvalProblem("missing_value", "no supplied value for %s" % name)
        raw = self._mp().mpf(str(spec["value"]))
        unit = spec.get("unit")
        if unit is None:
            return raw
        return raw * self._mp().mpf(repr(float(unit["scale"])))

    def numeric(self, node):
        mp = self._mp()
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                raise EvalProblem("unsupported_literal", repr(node.value))
            if isinstance(node.value, float) and not math.isfinite(node.value):
                raise EvalProblem("non_finite_literal", repr(node.value))
            return mp.mpf(str(node.value))
        if isinstance(node, ast.Name):
            if node.id in self.symbols or node.id == "pi":
                return self._num_of_symbol(node.id)
            raise EvalProblem("missing_value", "no supplied value for %s" % node.id)
        if isinstance(node, ast.UnaryOp):
            val = self.numeric(node.operand)
            if isinstance(node.op, ast.USub):
                return -val
            if isinstance(node.op, ast.UAdd):
                return val
            raise EvalProblem("unsupported_operator", type(node.op).__name__)
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Pow):
                base = self.numeric(node.left)
                exp = self.numeric(node.right)
                frac = self.exact(node.right)
                return self._power(base, exp, frac, node)
            left = self.numeric(node.left)
            right = self.numeric(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                if right == 0:
                    raise EvalProblem("division_by_zero", "denominator is 0")
                return left / right
            if isinstance(node.op, ast.Mod):
                if right == 0:
                    raise EvalProblem("division_by_zero", "modulo by 0")
                return mp.fmod(left, right)
            raise EvalProblem("unsupported_operator", type(node.op).__name__)
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _ALLOWED_FUNCS:
                raise EvalProblem("unsupported_function",
                                  ast.unparse(node.func) if hasattr(ast, "unparse") else "?")
            name = node.func.id
            args = [self.numeric(a) for a in node.args]
            try:
                if name in {"Abs", "abs"}:
                    if len(args) != 1:
                        raise EvalProblem("arity_error", "Abs takes 1 argument")
                    return abs(args[0])
                if name == "sqrt":
                    if len(args) != 1:
                        raise EvalProblem("arity_error", "sqrt takes 1 argument")
                    if args[0] < 0:
                        raise EvalProblem("sqrt_negative", "sqrt of negative value %s" % args[0])
                    return mp.sqrt(args[0])
                if name == "exp":
                    return mp.exp(args[0])
                if name in {"log", "ln"}:
                    if args[0] <= 0:
                        raise EvalProblem("log_nonpositive", "log argument <= 0: %s" % args[0])
                    return mp.log(args[0])
                if name == "log10":
                    if args[0] <= 0:
                        raise EvalProblem("log_nonpositive", "log10 argument <= 0: %s" % args[0])
                    return mp.log(args[0], 10)
                if name == "sin":
                    return mp.sin(args[0])
                if name == "cos":
                    return mp.cos(args[0])
                if name == "tan":
                    return mp.tan(args[0])
                if name in {"asin", "arcsin"}:
                    if abs(args[0]) > 1:
                        raise EvalProblem("domain_error", "asin argument outside [-1,1]")
                    return mp.asin(args[0])
                if name in {"acos", "arccos"}:
                    if abs(args[0]) > 1:
                        raise EvalProblem("domain_error", "acos argument outside [-1,1]")
                    return mp.acos(args[0])
                if name in {"atan", "arctan"}:
                    return mp.atan(args[0])
                if name == "real_root":
                    if len(args) != 2:
                        raise EvalProblem("arity_error", "real_root(x, n) takes 2 arguments")
                    degree = self.exact(node.args[1])
                    n = int(degree) if degree is not None and degree.denominator == 1 else int(args[1])
                    if n == 0:
                        raise EvalProblem("domain_error", "real_root degree 0")
                    if n % 2 == 0 and args[0] < 0:
                        raise EvalProblem("domain_error", "even real_root of negative value")
                    if args[0] >= 0:
                        return mp.power(args[0], mp.mpf(1) / n)
                    return -mp.power(-args[0], mp.mpf(1) / n)
                if name == "sign":
                    return mp.mpf(0) if args[0] == 0 else (mp.mpf(1) if args[0] > 0 else mp.mpf(-1))
                if name == "floor":
                    return mp.floor(args[0])
                if name == "ceil":
                    return mp.ceil(args[0])
                if name == "min":
                    return min(args)
                if name == "max":
                    return max(args)
                if name == "pow":
                    return self._power(args[0], args[1], self.exact(node.args[1]) if len(node.args) > 1 else None, node)
                if name == "factorial":
                    if args[0] < 0 or args[0] != int(args[0]):
                        raise EvalProblem("domain_error", "factorial requires nonnegative integer")
                    return mp.factorial(int(args[0]))
            except EvalProblem:
                raise
            except Exception as exc:
                raise EvalProblem("evaluation_error", str(exc))
            raise EvalProblem("unsupported_function", name)
        raise EvalProblem("unsupported_syntax", type(node).__name__)

    def _power(self, base, exp, frac, node):
        mp = self._mp()
        if frac is not None:
            if frac < 0 and base == 0:
                raise EvalProblem("division_by_zero", "0 raised to a negative power")
            if frac == 0:
                return mp.mpf(1)
            if frac.denominator == 1:
                try:
                    return base ** frac.numerator
                except Exception as exc:
                    raise EvalProblem("evaluation_error", str(exc))
            if base == 0:
                if frac > 0:
                    return mp.mpf(0)
                raise EvalProblem("division_by_zero", "0 raised to a negative power")
            if base < 0:
                if frac.denominator % 2 == 1:
                    mag = mp.power(-base, mp.mpf(frac.numerator) / frac.denominator)
                    return mag if frac.numerator % 2 == 0 else -mag
                raise EvalProblem("negative_base_even_root",
                                  "negative base with even-denominator exponent %s" % frac)
            return mp.power(base, mp.mpf(frac.numerator) / frac.denominator)
        # irrational / non-rational exponent
        if base == 0 and exp < 0:
            raise EvalProblem("division_by_zero", "0 raised to a negative power")
        if base < 0:
            try:
                val = mp.power(base, exp)
                if mp.im(val) != 0:
                    raise EvalProblem("complex_result", "negative base with non-integer exponent")
                return mp.re(val)
            except EvalProblem:
                raise
            except Exception as exc:
                raise EvalProblem("domain_error", str(exc))
        return mp.power(base, exp)

    # -- unit propagation ---------------------------------------------------
    def unit(self, node):
        if isinstance(node, ast.Constant):
            return _make_unit(1.0, ZERO_DIMS, "1")
        if isinstance(node, ast.Name):
            if node.id == "pi":
                self.implicit_constants.add("pi")
                return _make_unit(1.0, ZERO_DIMS, "1")
            spec = self.symbols.get(node.id)
            if not spec:
                return None
            if spec.get("unit") is None:
                if spec.get("missing_value"):
                    return None
                self.unit_unknown.append(node.id)
                return None
            return spec["unit"]
        if isinstance(node, ast.UnaryOp):
            return self.unit(node.operand)
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Pow):
                base = self.unit(node.left)
                exp_unit = self.unit(node.right)
                if exp_unit is not None and any(abs(d) > 1e-9 for d in exp_unit["dims"]):
                    self.dimension_issues.append("exponent has dimension %s (must be dimensionless)"
                                                 % format_unit(exp_unit["dims"]))
                    return None
                if exp_unit is None and self._exp_unit_unknown(node.right):
                    return None
                if base is None:
                    return None
                try:
                    power = float(self.numeric(node.right))
                except Exception:
                    return None
                try:
                    return _unit_pow(base, power)
                except Exception as exc:
                    self.dimension_issues.append("power unit error: %s" % exc)
                    return None
            left = self.unit(node.left)
            right = self.unit(node.right)
            if isinstance(node.op, (ast.Add, ast.Sub)):
                if left is None or right is None:
                    return None
                if not _dims_equal(left["dims"], right["dims"]):
                    self.dimension_issues.append(
                        "add/sub terms have different dimensions: %s vs %s"
                        % (format_unit(left["dims"]), format_unit(right["dims"])))
                    return None
                return left
            if left is None or right is None:
                return None
            if isinstance(node.op, ast.Mult):
                return _unit_mul(left, right, 1)
            if isinstance(node.op, ast.Div):
                return _unit_mul(left, right, -1)
            if isinstance(node.op, ast.Mod):
                if not _dims_equal(left["dims"], right["dims"]):
                    self.dimension_issues.append("modulo operands have different dimensions")
                    return None
                return left
            return None
        if isinstance(node, ast.Call):
            name = node.func.id if isinstance(node.func, ast.Name) else ""
            args = [self.unit(a) for a in node.args]
            if name in {"Abs", "abs"}:
                return args[0] if args else None
            if name == "sqrt":
                if args and args[0] is not None:
                    return _unit_pow(args[0], 0.5)
                return None
            if name == "real_root":
                if args and args[0] is not None:
                    try:
                        degree = self.exact(node.args[1])
                        n = float(degree) if degree is not None else float(self.numeric(node.args[1]))
                        if n == 0:
                            return None
                        return _unit_pow(args[0], 1.0 / n)
                    except Exception:
                        return None
                return None
            if name == "pow" and len(args) == 2:
                if args[0] is None:
                    return None
                if args[1] is not None and any(abs(d) > 1e-9 for d in args[1]["dims"]):
                    self.dimension_issues.append("pow() exponent has a dimension")
                    return None
                try:
                    return _unit_pow(args[0], float(self.numeric(node.args[1])))
                except Exception:
                    return None
            # transcendental functions require dimensionless arguments
            for a in args:
                if a is not None and any(abs(d) > 1e-9 for d in a["dims"]):
                    self.dimension_issues.append(
                        "function %s applied to dimensioned argument %s"
                        % (name, format_unit(a["dims"])))
                    return _make_unit(1.0, ZERO_DIMS, "1")
            # if an argument has unknown dims, the call's input cannot be confirmed
            for arg_node, a in zip(node.args, args):
                if a is None and self._unit_is_unknown(arg_node):
                    return None
            return _make_unit(1.0, ZERO_DIMS, "1")
        return None

    def _node_has_unknown_unit_symbol(self, node):
        for n in ast.walk(node):
            if isinstance(n, ast.Name) and n.id in self.symbols:
                spec = self.symbols[n.id]
                if spec.get("unit") is None and not spec.get("missing_value"):
                    return True
        return False

    def _unit_is_unknown(self, node):
        return self._node_has_unknown_unit_symbol(node)

    def _exp_unit_unknown(self, node):
        for n in ast.walk(node):
            if isinstance(n, ast.Name) and n.id in self.symbols:
                spec = self.symbols[n.id]
                if spec.get("unit") is None and not spec.get("missing_value"):
                    return True
        return False

    # -- domain / intermediate traversal -----------------------------------
    def evaluate_expression(self, node, label="expression"):
        """Return numeric value, unit and per-node issues for one expression tree."""
        mp = self._mp()
        old_dps = mp.mp.dps
        mp.mp.dps = 80
        try:
            # traverse and evaluate every subexpression so an intermediate
            # violation cannot be hidden by algebraic cancellation later
            value = self._eval_with_checks(node)
            # finite / magnitude check
            if not mp.isfinite(value):
                raise EvalProblem("non_finite", "result is not finite")
            if abs(value) > mp.mpf(str(MAX_FLOAT)):
                raise EvalProblem("overflow", "result magnitude exceeds IEEE-754 double range")
            unit = self.unit(node)
            return {"ok": True, "value": value, "unit": unit, "error": None}
        except EvalProblem as exc:
            return {"ok": False, "value": None, "unit": self._safe_unit(node),
                    "error": {"code": exc.code, "detail": exc.detail},
                    "node": type(exc.node).__name__ if exc.node is not None else None}
        except Exception as exc:
            return {"ok": False, "value": None, "unit": self._safe_unit(node),
                    "error": {"code": "evaluation_error", "detail": str(exc)}}
        finally:
            mp.mp.dps = old_dps

    def _safe_unit(self, node):
        try:
            old_issues = len(self.dimension_issues)
            u = self.unit(node)
            del self.dimension_issues[old_issues:]
            return u
        except Exception:
            return None

    def _eval_with_checks(self, node):
        # Evaluate children first (post-order) so the first failing subexpression
        # is reported with its own node context, then combine.
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Pow):
                base = self._eval_with_checks(node.left)
                exp = self._eval_with_checks(node.right)
                frac = self.exact(node.right)
                return self._power(base, exp, frac, node)
            left = self._eval_with_checks(node.left)
            right = self._eval_with_checks(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                if right == 0:
                    raise EvalProblem("division_by_zero", "denominator evaluates to 0", node)
                return left / right
            if isinstance(node.op, ast.Mod):
                if right == 0:
                    raise EvalProblem("division_by_zero", "modulo denominator evaluates to 0", node)
                return self._mp().fmod(left, right)
            raise EvalProblem("unsupported_operator", type(node.op).__name__, node)
        if isinstance(node, ast.UnaryOp):
            val = self._eval_with_checks(node.operand)
            if isinstance(node.op, ast.USub):
                return -val
            if isinstance(node.op, ast.UAdd):
                return val
            raise EvalProblem("unsupported_operator", type(node.op).__name__, node)
        if isinstance(node, ast.Call):
            # evaluate arguments (checking their own subexpressions) then the call
            for arg in node.args:
                self._eval_with_checks(arg)
            return self.numeric(node)
        return self.numeric(node)

    # -- main entry ---------------------------------------------------------
    def run(self):
        try:
            self.parse()
        except EvalProblem as exc:
            return {"status": "error", "expression": self.expression,
                    "error": "%s: %s" % (exc.code, exc.detail),
                    "errors": [{"code": exc.code, "detail": exc.detail}]}

        missing, missing_units, unknown_units = self.missing_values()
        if missing:
            return {
                "status": "not_computable",
                "expression": self.expression,
                "missing_values": missing,
                "missing_units": missing_units,
                "unknown_units": unknown_units,
                "reason": "no supplied value for: %s; unknown is not treated as 0" % ", ".join(missing),
            }

        if unknown_units:
            return {
                "status": "not_computable",
                "expression": self.expression,
                "missing_values": [],
                "missing_units": missing_units,
                "unknown_units": unknown_units,
                "reason": "unit cannot be parsed for: %s; dimension and conversion are not guessed"
                          % ", ".join(u["symbol"] for u in unknown_units),
            }

        if missing_units:
            self.warnings.append("unit not supplied for: %s (treated as unknown, not guessed)"
                                 % ", ".join(sorted(missing_units)))
            self.unit_unknown.extend(missing_units)

        main = self.evaluate_expression(self.tree)
        internal_dimension_issues = list(dict.fromkeys(self.dimension_issues))
        # domain / dimension issues at subexpressions are captured during traversal
        status = "ok"
        errors = []
        if main["error"]:
            code = main["error"]["code"]
            errors.append(main["error"])
            if code in {"overflow", "non_finite", "missing_value", "syntax_error"}:
                status = "error"
            else:
                status = "inconsistent"
        elif self.dimension_issues:
            status = "inconsistent"

        unit_obj = main["unit"]
        computed_unit = format_unit(unit_obj["dims"]) if unit_obj else None
        expected_unit = self.request.get("expected_unit")
        expected_unit_obj = None
        expected_unit_error = None
        if expected_unit is not None:
            try:
                expected_unit_obj = parse_unit(expected_unit)
            except Exception as exc:
                expected_unit_error = str(exc)
                self.warnings.append("expected_unit cannot be parsed: %s" % exc)

        dimension_consistent = None
        if unit_obj is not None and expected_unit_obj is not None:
            dimension_consistent = _dims_equal(unit_obj["dims"], expected_unit_obj["dims"])
            if not dimension_consistent:
                self.dimension_issues.append(
                    "computed unit %s differs from expected %s"
                    % (computed_unit, format_unit(expected_unit_obj["dims"])))
                if status == "ok":
                    status = "inconsistent"
        elif expected_unit is not None and unit_obj is None:
            self.warnings.append("computed unit unknown; cannot compare with expected_unit")

        # value conversion into expected unit
        value_in_expected = None
        value = None
        if internal_dimension_issues:
            errors.append({"code": "dimension_inconsistent",
                           "detail": "; ".join(internal_dimension_issues)})
            if status == "ok":
                status = "inconsistent"
        elif main["ok"]:
            value, value_error = self._finite_float(main["value"])
            if value is None:
                errors.append({"code": "overflow", "detail": value_error})
                status = "error"
            elif unit_obj is not None and expected_unit_obj is not None and dimension_consistent:
                try:
                    value_in_expected, _ = self._finite_float(
                        main["value"] / self._mp().mpf(repr(float(expected_unit_obj["scale"]))))
                except Exception:
                    value_in_expected = None

        if dimension_consistent is False and status == "ok":
            status = "inconsistent"

        # expected value check (in the unit given by expected_unit)
        expected_value = self.request.get("expected_value")
        value_consistent = None
        value_relative_error = None
        if expected_value is not None and main["ok"] and not internal_dimension_issues and \
                unit_obj is not None and expected_unit_obj is not None and dimension_consistent:
            try:
                expected_canonical = self._mp().mpf(str(expected_value)) * \
                    self._mp().mpf(repr(float(expected_unit_obj["scale"])))
                diff = abs(main["value"] - expected_canonical)
                denom = abs(expected_canonical)
                rel = float(diff / denom) if denom != 0 else float(diff)
                tol = float(self.request.get("tolerance", 1e-6))
                value_relative_error = rel
                value_consistent = rel <= tol
                if not value_consistent:
                    self.warnings.append(
                        "numeric value differs from expected_value within tolerance %.3g (relative error %.3g)"
                        % (tol, rel))
                    if status == "ok":
                        status = "inconsistent"
            except Exception as exc:
                self.warnings.append("expected_value check failed: %s" % exc)

        # intermediates -----------------------------------------------------
        intermediate_out = []
        intermediate_errors = []
        for label in self.request.get("intermediates") or []:
            entry = {"label": str(label), "status": "ok", "value": None,
                     "computed_unit": None, "error": None}
            try:
                node = ast.parse(str(label), mode="eval").body
                missing_i, missing_units_i, unknown_units_i = self._missing_for_node(node)
                if missing_i:
                    entry.update(status="not_computable", error="missing values: " + ", ".join(missing_i))
                    intermediate_errors.append("intermediate %s is not computable (missing %s)"
                                               % (label, ", ".join(missing_i)))
                    status = "error" if status == "ok" else status
                elif unknown_units_i:
                    entry.update(status="not_computable",
                                 error="unknown units: " + ", ".join(u["symbol"] for u in unknown_units_i))
                    intermediate_errors.append("intermediate %s has unknown unit" % label)
                    status = "error" if status == "ok" else status
                else:
                    saved_issues = len(self.dimension_issues)
                    res = self.evaluate_expression(node)
                    new_issues = self.dimension_issues[saved_issues:]
                    unit_i = res["unit"]
                    entry["computed_unit"] = format_unit(unit_i["dims"]) if unit_i else None
                    if res["error"]:
                        entry.update(status="error", error="%s: %s" % (res["error"]["code"], res["error"]["detail"]))
                        intermediate_errors.append("intermediate %s: %s" % (label, res["error"]["code"]))
                        if res["error"]["code"] in {"overflow", "non_finite", "evaluation_error"}:
                            status = "error"
                        elif status == "ok":
                            status = "inconsistent"
                    else:
                        val_i, val_err = self._finite_float(res["value"])
                        if val_i is None:
                            entry.update(status="error", error=val_err)
                            intermediate_errors.append("intermediate %s: overflow" % label)
                            status = "error"
                        else:
                            entry["value"] = val_i
                            if new_issues:
                                entry["status"] = "inconsistent"
                                entry["error"] = "; ".join(new_issues)
                                intermediate_errors.append("intermediate %s dimensional issue" % label)
                                if status == "ok":
                                    status = "inconsistent"
                # unit of intermediate independent of numeric failure
                if entry["computed_unit"] is None:
                    try:
                        unit_i = self._safe_unit(node)
                        if unit_i:
                            entry["computed_unit"] = format_unit(unit_i["dims"])
                    except Exception:
                        pass
            except Exception as exc:
                entry.update(status="error", error=str(exc))
                intermediate_errors.append("intermediate %s parse error" % label)
                status = "error"
            intermediate_out.append(entry)

        # build result ------------------------------------------------------
        result = {
            "status": status,
            "expression": self.expression,
            "numeric_value": value,
            "finite": value is not None and math.isfinite(value),
            "computed_unit": computed_unit,
            "derived_unit_equivalents": derived_aliases(unit_obj["dims"]) if unit_obj else [],
            "expected_unit": expected_unit,
            "dimension_consistent": dimension_consistent,
            "value_in_expected_unit": value_in_expected,
            "converted_value": value_in_expected,
            "converted_unit": expected_unit if expected_unit_obj else None,
            "expected_unit_scale": expected_unit_obj["scale"] if expected_unit_obj else None,
            "expected_value": expected_value,
            "value_consistent": value_consistent,
            "value_relative_error": value_relative_error,
            "domain_valid": not any(e.get("code") in {
                "division_by_zero", "log_nonpositive", "sqrt_negative", "domain_error",
                "negative_base_even_root", "complex_result"} for e in errors),
            "domain_issues": [{"code": e["code"], "detail": e["detail"]} for e in errors
                              if e.get("code") not in {"overflow", "non_finite", "evaluation_error"}],
            "dimension_issues": list(dict.fromkeys(self.dimension_issues)),
            "internal_dimension_issues": internal_dimension_issues,
            "numeric_value_suppressed": bool(internal_dimension_issues),
            "unit_unknown": sorted(set(self.unit_unknown)),
            "unit_conversions": self._conversions_used(),
            "implicit_constants": sorted(self.implicit_constants),
            "intermediates": intermediate_out,
            "warnings": self.warnings,
            "missing_values": [],
            "missing_units": sorted(missing_units),
            "unknown_units": unknown_units,
            "errors": errors,
        }
        if intermediate_errors:
            result["intermediate_errors"] = intermediate_errors
        if expected_unit_error:
            result["expected_unit_error"] = expected_unit_error
        if self.unit_unknown and status == "ok":
            result["status"] = "not_computable"
            result["reason"] = ("unit unknown for %s; numeric value uses the raw magnitude and "
                                "dimension cannot be confirmed" % ", ".join(sorted(set(self.unit_unknown))))
        return result

    def _missing_for_node(self, node):
        missing, missing_units, unknown_units = [], [], []
        for n in ast.walk(node):
            if isinstance(n, ast.Name) and n.id not in _SAFE_CONSTANTS:
                if n.id not in self.symbols:
                    if n.id not in _ALLOWED_FUNCS and n.id not in missing:
                        missing.append(n.id)
                else:
                    spec = self.symbols[n.id]
                    if spec.get("missing_value") or spec.get("value") is None:
                        if n.id not in missing:
                            missing.append(n.id)
                    elif spec.get("unit_error"):
                        unknown_units.append({"symbol": n.id, "unit": spec.get("unit_raw"),
                                              "error": spec.get("unit_error")})
                    elif spec.get("missing_unit") and n.id not in missing_units:
                        missing_units.append(n.id)
        return missing, missing_units, unknown_units

    def _conversions_used(self):
        conversions = []
        for name in sorted(self._names(self.tree)):
            spec = self.symbols.get(name)
            if not spec or spec.get("unit") is None or spec.get("value") is None:
                continue
            unit = spec["unit"]
            if abs(unit["scale"] - 1.0) > 1e-12 or unit.get("text"):
                conversions.append({
                    "symbol": name,
                    "input_value": spec["value"],
                    "input_unit": unit.get("text"),
                    "canonical_value": float(self._finite_float(
                        self._mp().mpf(str(spec["value"])) * self._mp().mpf(repr(float(unit["scale"]))))[0] or 0.0),
                    "canonical_unit": format_unit(unit["dims"]),
                    "scale": unit["scale"],
                })
        return conversions

    def _finite_float(self, value):
        mp = self._mp()
        if not mp.isfinite(value):
            return None, "value is not finite"
        try:
            f = float(value)
        except Exception as exc:
            return None, "value cannot be represented as float: %s" % exc
        if math.isnan(f) or math.isinf(f):
            return None, "value is not finite"
        return f, None


def evaluate(request):
    try:
        return Checker(request).run()
    except Exception as exc:
        return {"status": "error", "error": "%s: %s" % (type(exc).__name__, exc),
                "expression": request.get("expression") if isinstance(request, dict) else None}


# ---------------------------------------------------------------------------
# mode 4: paired statistics
# ---------------------------------------------------------------------------
def paired_stats(request):
    x = request.get("x")
    y = request.get("y")
    sign = request.get("sign", 1)
    if sign not in (1, -1):
        return {"status": "error", "error": "sign must be 1 or -1"}
    if not isinstance(x, list) or not isinstance(y, list) or len(x) != len(y) or not x:
        return {"status": "error", "error": "x and y must be non-empty lists of equal length"}
    try:
        xf = [Fraction(str(v)) for v in x]
        yf = [Fraction(str(v)) for v in y]
    except Exception as exc:
        return {"status": "error", "error": "non-numeric input: %s" % exc}
    n = len(xf)
    mean_x = sum(xf) / n
    mean_y = sum(yf) / n
    comb = [a + sign * b for a, b in zip(xf, yf)]
    mean_c = sum(comb) / n
    var_c_pop = sum((v - mean_c) ** 2 for v in comb) / n
    cov_pop = sum((a - mean_x) * (b - mean_y) for a, b in zip(xf, yf)) / n
    var_x_pop = sum((a - mean_x) ** 2 for a in xf) / n
    var_y_pop = sum((b - mean_y) ** 2 for b in yf) / n
    var_c_sample = sum((v - mean_c) ** 2 for v in comb) / (n - 1) if n > 1 else None
    cov_sample = sum((a - mean_x) * (b - mean_y) for a, b in zip(xf, yf)) / (n - 1) if n > 1 else None

    def f(value):
        if value is None:
            return None
        v, _ = Checker({})._finite_float(Checker({})._mp().mpf(value.numerator) /
                                         Checker({})._mp().mpf(value.denominator))
        return v

    # identity Var(X + sign Y) = Var(X) + Var(Y) + 2 sign Cov(X,Y)
    identity_rhs = var_x_pop + var_y_pop + 2 * sign * cov_pop
    return {
        "status": "ok",
        "n": n,
        "sign": sign,
        "paired_values_x_plus_sign_y": [f(v) for v in comb],
        "mean_x": f(mean_x),
        "mean_y": f(mean_y),
        "variance_sum_population": f(var_c_pop),
        "variance_sum_sample": f(var_c_sample),
        "covariance_population": f(cov_pop),
        "covariance_sample": f(cov_sample),
        "variance_x_population": f(var_x_pop),
        "variance_y_population": f(var_y_pop),
        "identity_variance_check": {
            "formula": "Var(X + sign*Y) = Var(X) + Var(Y) + 2*sign*Cov(X,Y)",
            "lhs": f(var_c_pop),
            "rhs": f(identity_rhs),
            "holds": var_c_pop == identity_rhs,
        },
        "notes": ["ddof=0 is the population variance (divide by n); sample values use n-1",
                  "a paired list is one joint sample: repeated/correlated measurements are not independent samples"],
    }


# ---------------------------------------------------------------------------
# mode 5: matrix inverse order
# ---------------------------------------------------------------------------
def matrix_check(request):
    A = request.get("A")
    B = request.get("B")
    if A is None or B is None:
        # also accept a single matrix expression source
        return {"status": "error", "error": "A and B matrices are required"}
    try:
        import sympy as sp
    except Exception as exc:
        return {"status": "error", "error": "sympy unavailable: %s" % exc}

    def mat(value):
        try:
            rows = value if isinstance(value, list) else []
            if not rows or not all(isinstance(r, list) and len(r) == len(rows[0]) for r in rows):
                raise ValueError("not a rectangular matrix")
            return sp.Matrix([[sp.Rational(str(v)) if not isinstance(v, str) else sp.sympify(v)
                               for v in row] for row in rows])
        except Exception as exc:
            raise ValueError("bad matrix: %s" % exc)

    try:
        Am, Bm = mat(A), mat(B)
    except Exception as exc:
        return {"status": "error", "error": str(exc)}
    if Am.rows != Am.cols or Bm.rows != Bm.cols or Am.shape != Bm.shape:
        return {"status": "error", "error": "A and B must be square matrices of the same size"}
    detA, detB = Am.det(), Bm.det()
    if detA == 0 or detB == 0:
        return {"status": "not_computable", "determinant_A": str(detA), "determinant_B": str(detB),
                "error": "a matrix is singular; its inverse does not exist"}
    AB = Am * Bm
    invAB = AB.inv()
    invA, invB = Am.inv(), Bm.inv()
    product_correct_order = invB * invA          # (AB)^-1 = B^-1 A^-1
    product_same_order = invA * invB             # only valid if A and B commute
    commute = (Am * Bm == Bm * Am)
    inverse_equal = (invAB == product_correct_order)
    same_order_equal = (invAB == product_same_order)
    return {
        "status": "ok",
        "A": [[str(v) for v in row] for row in A],
        "B": [[str(v) for v in row] for row in B],
        "determinant_A": str(detA),
        "determinant_B": str(detB),
        "AB": [[str(v) for v in row] for row in AB.tolist()],
        "inverse_AB": [[str(v) for v in row] for row in invAB.tolist()],
        "inverse_B_times_inverse_A": [[str(v) for v in row] for row in product_correct_order.tolist()],
        "inverse_A_times_inverse_B": [[str(v) for v in row] for row in product_same_order.tolist()],
        "inverse_equals_Binv_Ainv": bool(inverse_equal),
        "inverse_equals_Ainv_Binv": bool(same_order_equal),
        "commute": bool(commute),
        "rule": "(AB)^-1 = B^-1 A^-1 always; A^-1 B^-1 equals it only when A and B commute",
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="formula_tool.py",
        description="MathML transcription, XML cross-check, numeric/unit/domain verification")
    sub = parser.add_subparsers(dest="command", required=True)

    p_math = sub.add_parser("mathml", help="convert supplied MathML/XML to LaTeX records")
    p_math.add_argument("input")
    p_math.add_argument("--out", required=True)

    p_cross = sub.add_parser("crosscheck", help="cross-check source-formulas.xml against publisher-source.xml")
    p_cross.add_argument("--publisher", required=True)
    p_cross.add_argument("--formulas", required=True)
    p_cross.add_argument("--out", required=True)

    p_check = sub.add_parser("check", help="substitute values, check domain and units")
    p_check.add_argument("--input", "-i", default=None)
    p_check.add_argument("--out", "-o", default=None)

    p_stats = sub.add_parser("stats", help="paired population/sample variance and covariance")
    p_stats.add_argument("--input", "-i", default=None)
    p_stats.add_argument("--out", "-o", default=None)

    p_matrix = sub.add_parser("matrix", help="inverse and inverse-product order check")
    p_matrix.add_argument("--input", "-i", default=None)
    p_matrix.add_argument("--out", "-o", default=None)

    args = parser.parse_args(argv)

    if args.command == "mathml":
        try:
            payload = mathml_records(args.input)
            code = 0 if payload.get("formula_count") else 2
        except Exception as exc:
            payload = {"status": "error", "error": str(exc), "source_artifact": args.input}
            code = 1
        print(write_json(payload, args.out))
        return code

    if args.command == "crosscheck":
        try:
            payload = crosscheck(args.publisher, args.formulas)
            code = 0 if payload.get("status") == "ok" else 3
        except Exception as exc:
            payload = {"status": "error", "error": str(exc)}
            code = 1
        print(write_json(payload, args.out))
        return code

    if args.command in {"check", "stats", "matrix"}:
        try:
            if args.input:
                request = json.loads(Path(args.input).read_text(encoding="utf-8"))
            else:
                request = json.load(sys.stdin)
        except Exception as exc:
            payload = {"status": "error", "error": "cannot read request JSON: %s" % exc}
            print(write_json(payload, args.out))
            return 1
        try:
            if args.command == "check":
                payload = evaluate(request)
            elif args.command == "stats":
                payload = paired_stats(request)
            else:
                payload = matrix_check(request)
        except Exception as exc:
            payload = {"status": "error", "error": "%s: %s" % (type(exc).__name__, exc)}
        text = write_json(payload, args.out)
        print(text)
        if args.command == "check":
            return 0 if payload.get("status") in ("ok", "inconsistent", "not_computable") else 1
        return 0 if payload.get("status") == "ok" else 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())

"""Generates the final CA lease package (main lease + 6 addenda) directly
as a PDF, using reportlab - no intermediate Word document, no Node.js, no
LibreOffice. This ports the token-filling and document-layout logic that
used to live in lease_pipeline's Node.js scripts (render.js /
generate_combined.js) into pure Python, so the whole pipeline is
pip-installable with zero system binaries - important for a self-contained
deployment (this app runs on AWS).

Once a lease reaches this stage, every field has already gone through the
review form (or the auto-derived defaults), so unlike the old Word-based
pipeline there's no need for interactive fillable fields in the output -
any answer still genuinely blank just renders as a plain underlined blank,
matching how it would print on paper.
"""
import json
import re

import pymupdf
from io import BytesIO
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas as canvas_mod
from reportlab.platypus import (
    HRFlowable,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

PIPELINE_DIR = Path(__file__).resolve().parent.parent.parent / "lease_pipeline"
TEMPLATES_DIR = PIPELINE_DIR / "templates"
FONTS_DIR = PIPELINE_DIR / "fonts"
FIELD_SCHEMA_PATH = PIPELINE_DIR / "field_schema.json"

TEMPLATE_FILES = [
    "main.tpl.txt",
    "bedbug.tpl.txt",
    "flood.tpl.txt",
    "moldvent.tpl.txt",
    "rentcap.tpl.txt",
    "rentalreporting.tpl.txt",
    "fairhousing.tpl.txt",
]

NAVY_HEX = "#1F3864"
GRAY_HEX = "#595959"
NAVY = colors.HexColor(NAVY_HEX)
RULE = colors.HexColor("#BFBFBF")
LIGHT_FILL = colors.HexColor("#EEF2F8")
HEADER_FILL = colors.HexColor("#DCE6F1")
GRAY = colors.HexColor(GRAY_HEX)
BODY_SIZE = 10.5

FONT = "DejaVuSans"
FONT_BOLD = "DejaVuSans-Bold"
FONT_ITALIC = "DejaVuSans-Oblique"

FOOTER_LABEL = "Residential Lease Agreement — Complete Package"

# Fields worth bolding wherever they're substituted - the handful of deal
# terms someone skimming the lease looks for first. Mirrors render.js's
# BOLD_FIELDS exactly.
BOLD_FIELDS = {
    "tenant_names",
    "tenant1_name",
    "tenant2_name",
    "tenant3_name",
    "tenant4_name",
    "housing_provider_name",
    "hp1_name",
    "premises_address",
    "agreement_date",
    "commencement_date",
    "lease_end_date",
    "rent_amount",
    "deposit_amount",
}
BOLD_START = "\x03"
BOLD_END = "\x04"
# Wraps a SignWell text tag so _line_to_markup can render it in white. The
# tag has to be physically present in the PDF for SignWell to find it, and
# SignWell does not strip tags from the document, so the only way to get a
# clean-looking lease is to make the text invisible against the page.
WHITE_START = "\x05"
WHITE_END = "\x06"
# A field with a genuine {{token}} in the template but no answer renders
# this visible flag instead of a silent blank line - so an unresolved fact
# reads as "needs attention" rather than looking like an intentionally
# empty optional field. Plain underscore runs already baked into the
# template text (e.g. a second tenant's address line, the Guarantor block)
# are unaffected - those are genuinely optional slots, not unresolved facts.
DEFAULT_BLANK = "[OWNER TO COMPLETE]"

_fonts_registered = False


def _register_fonts() -> None:
    global _fonts_registered
    if _fonts_registered:
        return
    pdfmetrics.registerFont(TTFont(FONT, str(FONTS_DIR / "DejaVuSans.ttf")))
    pdfmetrics.registerFont(TTFont(FONT_BOLD, str(FONTS_DIR / "DejaVuSans-Bold.ttf")))
    pdfmetrics.registerFont(TTFont(FONT_ITALIC, str(FONTS_DIR / "DejaVuSans-Oblique.ttf")))
    pdfmetrics.registerFontFamily(FONT, normal=FONT, bold=FONT_BOLD, italic=FONT_ITALIC)
    _fonts_registered = True


# ---------------------------------------------------------------------------
# Token filling - ports render.js's fillTemplate/isChecked
# ---------------------------------------------------------------------------

_CB_RE = re.compile(r"\[\[CB:([\w-]+):([\w-]+)\]\]")
_FIELD_RE = re.compile(r"\{\{([\w-]+)\}\}")
# Signature-field anchors baked into the template at each place a party
# actually signs, as @@SIGTAG:<slot>:<blank_width>@@. The slot holds one of
# two things and never both: the plain underline an ordinary draft prints,
# or an invisible SignWell text tag when the lease is going out for
# signature. Swapping rather than appending is what keeps the signing copy
# from reflowing - a tag is far wider than it looks, and a signature line
# with both would wrap onto two lines.
_SIGTAG_RE = re.compile(r"@@SIGTAG:(\w+):(\d+)@@")
# A line that only prints when a field has a value, e.g. the signature block
# for a third tenant: "@@IF:tenant3_name@@(Signature) By ...".
_IF_LINE_RE = re.compile(r"^@@IF:([\w-]+)@@(.*)$", re.MULTILINE)
_DROPPED_LINE = "\x00drop\x00"


SILENT_BLANK = "_" * 20

_field_meta_cache: dict | None = None


def _field_meta() -> dict:
    """id -> {"optional": bool, "dependsOn": dict|None, "has_default": bool},
    loaded once from field_schema.json - the same schema the review form
    renders from, so this stays in sync with it automatically.
    """
    global _field_meta_cache
    if _field_meta_cache is None:
        schema = json.loads(FIELD_SCHEMA_PATH.read_text(encoding="utf-8"))
        meta = {}
        for section in schema["sections"]:
            for field in section["fields"]:
                meta[field["id"]] = {
                    "optional": bool(field.get("optional")),
                    "dependsOn": field.get("dependsOn"),
                    "has_default": "default" in field,
                }
        _field_meta_cache = meta
    return _field_meta_cache


def _depends_on_satisfied(depends_on: dict, answers: dict) -> bool:
    for dep_id, expected in depends_on.items():
        current = answers.get(dep_id)
        if isinstance(current, list):
            if str(expected) not in [str(v) for v in current]:
                return False
        elif isinstance(expected, bool):
            if bool(current) != expected:
                return False
        elif str(current) != str(expected):
            return False
    return True


# Co-signers' contact boxes: filled from their tenant record or Settings,
# and left as a plain blank when that has nothing - like tenant 1's. Not in
# the review form, so the printed email is always the one the invite uses.
OPTIONAL_CONTACT_FIELDS = frozenset(
    {f"tenant{i}_{field}" for i in (2, 3, 4) for field in ("phone", "email")} | {"hp2_email"}
)


def _blank_needs_flag(field_id: str, answers: dict) -> bool:
    """False (render a plain blank) when a missing value isn't actually an
    unresolved fact: the field is marked optional, has a schema "default"
    already stated as fixed text in the template (e.g. "5 (or {{...}})"
    where "5" is already correct), or depends on another answer that
    isn't currently in effect (e.g. a parking fee when parking is included
    in rent, or an HOA name when there's no HOA). True (show
    "[OWNER TO COMPLETE]") only for a field that's actually relevant here
    and still missing.
    """
    if field_id in OPTIONAL_CONTACT_FIELDS:
        return False
    meta = _field_meta().get(field_id)
    if meta is None:
        return True
    if meta["optional"] or meta["has_default"]:
        return False
    depends_on = meta["dependsOn"]
    if depends_on and not _depends_on_satisfied(depends_on, answers):
        return False
    return True


def _is_checked(answers: dict, field_id: str, value: str) -> bool:
    ans = answers.get(field_id)
    if ans is None or ans == "":
        return False
    if isinstance(ans, list):
        return value in [str(v) for v in ans]
    if ans is True:
        return value == "yes"
    if ans is False:
        return False
    return str(ans) == str(value)


def _fill_template(text: str, answers: dict, signing_tags: dict[str, str] | None = None) -> str:
    def if_sub(m: re.Match) -> str:
        value = answers.get(m.group(1))
        return m.group(2) if value not in (None, "", [], False) else _DROPPED_LINE

    text = "\n".join(
        line for line in _IF_LINE_RE.sub(if_sub, text).split("\n") if line != _DROPPED_LINE
    )

    def cb_sub(m: re.Match) -> str:
        return "☑" if _is_checked(answers, m.group(1), m.group(2)) else "☐"

    out = _CB_RE.sub(cb_sub, text)

    def sigtag_sub(m: re.Match) -> str:
        slot, blank_width = m.group(1), int(m.group(2))
        tag = (signing_tags or {}).get(slot)
        if not tag:
            return "_" * blank_width
        return f"{WHITE_START}{tag}{WHITE_END}"

    out = _SIGTAG_RE.sub(sigtag_sub, out)

    def field_sub(m: re.Match) -> str:
        field_id = m.group(1)
        v = answers.get(field_id)
        if v is None or v == "":
            return DEFAULT_BLANK if _blank_needs_flag(field_id, answers) else SILENT_BLANK
        s = str(v)
        # The template already prints "$" before money fields, so an owner
        # who typed "$100" would otherwise get "$$100".
        if m.start() > 0 and m.string[m.start() - 1] == "$":
            s = s.strip().lstrip("$").strip()
        return f"{BOLD_START}{s}{BOLD_END}" if field_id in BOLD_FIELDS else s

    return _FIELD_RE.sub(field_sub, out)


def fill_all_templates(answers: dict, signing_tags: dict[str, str] | None = None) -> dict[str, str]:
    return {
        name: _fill_template(
            (TEMPLATES_DIR / name).read_text(encoding="utf-8"), answers, signing_tags
        )
        for name in TEMPLATE_FILES
    }


def _signature_addendum(answers: dict) -> str | None:
    """The Additional Signature Addendum, in the same template markup as the
    files in TEMPLATES_DIR, for signers beyond the form's two blocks per
    side - or None when everyone fits on the form.

    Built here rather than kept as a template file because its length
    depends on how many people sign. Each signer's slot is the same one
    signwell.plan_signing builds tags for, so on a signing copy their lines
    become real SignWell fields like everyone else's.
    """
    signers = answers.get("additional_signers") or []
    if not signers:
        return None

    def plain(text: str) -> str:
        # A name is printed as-is; strip anything the template filler would
        # otherwise read as markup.
        for token in ("{{", "}}", "[[", "]]", "@@"):
            text = text.replace(token, "")
        return text

    lines = [
        "@@TITLE@@ADDITIONAL SIGNATURE ADDENDUM",
        "@@SUB@@Addendum to the Residential Lease or Month-to-Month Rental Agreement",
        "",
        "This Additional Signature Addendum is part of the Residential Lease or Month-to-Month Rental "
        'Agreement ("Agreement"), dated {{agreement_date}}, on property known as {{premises_address}}, '
        'in which {{tenant_names}} is referred to as "Tenant" and {{housing_provider_name}} is referred '
        'to as "Housing Provider".',
        "",
        "Each person signing below is a party to the Agreement, and to every addendum and disclosure "
        "incorporated in it, in the capacity shown, with the same rights and obligations as if they had "
        "signed each of those documents in its own signature block. Each Tenant signing below is jointly "
        "and severally liable with every other Tenant for all obligations under the Agreement. By signing, "
        "each person acknowledges having received and reviewed every page of the Agreement and its addenda.",
        "",
    ]
    for signer in signers:
        slot, role, printed = signer["slot"], plain(signer["role"]), plain(signer["printed"])
        lines += [
            f"{role} (Signature) @@SIGTAG:{slot}_sig:61@@ Date @@SIGTAG:{slot}_date:21@@",
            f"Printed name of {role}: {printed}",
            "",
        ]
    return "\n".join(lines)


def _patch_additional_provisions(main_txt: str, notes: str) -> str:
    if not notes:
        return main_txt
    blank_line = "☐ Other Terms: " + "_" * 61
    if blank_line not in main_txt:
        return main_txt
    return main_txt.replace(blank_line, f"☑ Other Terms: {notes}", 1)


# ---------------------------------------------------------------------------
# Line classification - ports generate_combined.js's classifyIndent /
# isInstructionLine / runsFromLine
# ---------------------------------------------------------------------------

_RUN_SPLIT_RE = re.compile(r"(_{3,}|☐|☑|\x03[^\x04]*\x04|\x05[^\x06]*\x06)")
_INSTRUCTION_RE = re.compile(r"^\(.*(check|If checked).*\)\s*:?\s*$", re.IGNORECASE)

_INDENT_PT = {
    1: (16, 16),
    2: (31, 15),
    3: (46, 15),
}


def _xml_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# Checkboxes as they print. A ticked box is a solid navy square with a white
# tick, and an unticked one is drawn lighter, so the options that apply can
# be picked out of a page at a glance.
CHECKED_MARKUP = (
    f'<font name="{FONT_BOLD}" color="#FFFFFF" backColor="{NAVY_HEX}">&#160;&#10004;&#160;</font>'
)
UNCHECKED_MARKUP = '<font color="#8C8C8C">&#9744;</font>'

# Where the words of a ticked option end: the next box, a clause break, or
# a sentence end. "☑ money order, ☑ cashier's check" bolds just each option.
_OPTION_END_RE = re.compile(r"[,;:(]|\.(?:\s|$)|\s(?:or|OR)\s|$")
# A leading enumerator ("1. ", "B. ") is the option's number, not its words.
_ENUMERATOR_RE = re.compile(r"^(\s*(?:\d+|[A-Z])\.\s+)")


def _bold_option(text: str) -> str:
    """Markup for the text right after a ticked box, with the option's own
    words in bold and the rest of the sentence as normal copy.
    """
    lead = text[: len(text) - len(text.lstrip())]
    text = text[len(lead):]
    m = _ENUMERATOR_RE.match(text)
    if m:
        lead, text = lead + m.group(1), text[m.end():]
    end = _OPTION_END_RE.search(text).start()
    option, rest = text[:end], text[end:]
    stripped = option.rstrip()
    trailing = option[len(stripped):]
    if not stripped.strip():
        return _xml_escape(lead + text)
    return f"{_xml_escape(lead)}<b>{_xml_escape(stripped)}</b>{_xml_escape(trailing + rest)}"


def _line_to_markup(line: str, after_checked: bool = False) -> str:
    """`after_checked`: the line follows a ticked box (one drawn as the
    line's own prefix), so its opening option words are bolded.
    """
    parts = _RUN_SPLIT_RE.split(line)
    out = []
    for part in parts:
        if part == "":
            continue
        if after_checked and part not in ("☐", "☑") and not re.fullmatch(r"_{3,}", part) and part[0] not in (
            BOLD_START,
            WHITE_START,
        ):
            after_checked = False
            out.append(_bold_option(part))
            continue
        after_checked = False
        if re.fullmatch(r"_{3,}", part):
            n = min(len(part), 30)
            out.append(f"<u>{chr(0xA0) * n}</u>")
        elif part == "☑":
            out.append(CHECKED_MARKUP)
            after_checked = True
        elif part == "☐":
            out.append(UNCHECKED_MARKUP)
        elif part.startswith(BOLD_START) and part.endswith(BOLD_END):
            out.append(f"<b>{_xml_escape(part[1:-1])}</b>")
        elif part.startswith(WHITE_START) and part.endswith(WHITE_END):
            # White-on-white: present in the text layer for SignWell to
            # find, invisible to anyone reading or printing the lease.
            out.append(f'<font color="#FFFFFF">{_xml_escape(part[1:-1])}</font>')
        else:
            out.append(_xml_escape(part))
    return "".join(out)


def _classify_indent(line: str):
    rest = line.lstrip()
    checkbox = None
    if rest.startswith("☐"):
        checkbox = "unchecked"
        rest = rest[1:].lstrip()
    elif rest.startswith("☑"):
        checkbox = "checked"
        rest = rest[1:].lstrip()

    # A combined "A. (1) ..." label - a lettered item introducing its first
    # numbered sub-choice on the same line - must align with its sibling
    # "(2) ..." line below it, which classifies at level 2 below. Matched
    # before the plain single-letter pattern, which would otherwise claim
    # it at level 1 and leave the two checkboxes at different indents.
    m = re.match(r"^([A-Z]\.\s+\(\d+\))\s+(.*)$", rest, re.S)
    if m:
        return {"level": 2, "label": m.group(1), "body": m.group(2), "checkbox": checkbox}

    for level, pattern in ((3, r"^(\([A-Za-z]\))\s+(.*)$"), (2, r"^(\(\d+\))\s+(.*)$"), (1, r"^([A-Z]\.)\s+(.*)$")):
        m = re.match(pattern, rest, re.S)
        if m:
            return {"level": level, "label": m.group(1), "body": m.group(2), "checkbox": checkbox}

    if checkbox:
        return {"level": 1, "label": "", "body": rest, "checkbox": checkbox}
    return None


def _is_instruction_line(line: str) -> bool:
    return bool(_INSTRUCTION_RE.match(line.strip()))


# ---------------------------------------------------------------------------
# Paragraph styles
# ---------------------------------------------------------------------------


def _styles():
    return {
        "title": ParagraphStyle(
            "title", fontName=FONT_BOLD, fontSize=14, alignment=TA_CENTER,
            textColor=NAVY, spaceBefore=8, spaceAfter=4, leading=17,
        ),
        "sub": ParagraphStyle(
            "sub", fontName=FONT_ITALIC, fontSize=9, alignment=TA_CENTER,
            textColor=GRAY, spaceAfter=11, leading=11,
        ),
        "section_line": ParagraphStyle(
            "section_line", fontName=FONT, fontSize=BODY_SIZE,
            spaceBefore=13, spaceAfter=2, leading=14,
        ),
        "field": ParagraphStyle(
            "field", fontName=FONT, fontSize=BODY_SIZE, spaceAfter=6, leading=13,
        ),
        "note": ParagraphStyle(
            "note", fontName=FONT, fontSize=9.5, textColor=NAVY, leading=12.5,
        ),
        "instruction": ParagraphStyle(
            "instruction", fontName=FONT_ITALIC, fontSize=BODY_SIZE - 1,
            textColor=GRAY, spaceBefore=2, spaceAfter=5, leading=12,
        ),
        "body": ParagraphStyle(
            "body", fontName=FONT, fontSize=BODY_SIZE, spaceAfter=6, leading=13,
        ),
    }


def _list_style(styles: dict, level: int) -> ParagraphStyle:
    left, hanging = _INDENT_PT[level]
    return ParagraphStyle(
        f"list{level}",
        parent=styles["body"],
        leftIndent=left,
        firstLineIndent=-hanging,
        spaceAfter=6,
    )


def _parse_money(s: str) -> float:
    try:
        return float(re.sub(r"[^0-9.]", "", s) or 0)
    except ValueError:
        return 0.0


def _move_in_costs_table(answers: dict, styles: dict) -> Table:
    header_style = ParagraphStyle("th", fontName=FONT_BOLD, fontSize=8, textColor=NAVY)
    body_style = ParagraphStyle("td", fontName=FONT, fontSize=8)

    rent = _parse_money(str(answers.get("rent_amount", "")))
    deposit = _parse_money(str(answers.get("deposit_amount", "")))
    total = rent + deposit
    payable_to = str(answers.get("rent_payable_to") or "")
    unknown = "[OWNER TO COMPLETE]"

    rent_received = _parse_money(str(answers.get("rent_payment_received", "")))
    rent_balance = _parse_money(str(answers.get("rent_balance_due", "")))
    deposit_received = _parse_money(str(answers.get("deposit_payment_received", "")))
    deposit_balance = _parse_money(str(answers.get("deposit_balance_due", "")))
    total_received = rent_received + deposit_received
    total_balance = rent_balance + deposit_balance

    def money_or_unknown(value: str, amount: float) -> str:
        return f"${amount:,.2f}" if value else unknown

    def p(text, style=body_style):
        return Paragraph(_xml_escape(text), style)

    headers = ["Category", "Total Due", "Payment Received", "Balance Due", "Due Date", "Payable To"]
    rows = [
        [
            "Rent",
            f"${rent:,.2f}" if rent else "",
            money_or_unknown(answers.get("rent_payment_received"), rent_received),
            money_or_unknown(answers.get("rent_balance_due"), rent_balance),
            "Before move-in",
            payable_to,
        ],
        [
            "Security Deposit",
            f"${deposit:,.2f}" if deposit else "",
            money_or_unknown(answers.get("deposit_payment_received"), deposit_received),
            money_or_unknown(answers.get("deposit_balance_due"), deposit_balance),
            "Before move-in",
            payable_to,
        ],
        ["Other", "", "", "", "", ""],
        ["Other", "", "", "", "", ""],
        [
            "Total",
            f"${total:,.2f}" if total else "",
            f"${total_received:,.2f}" if (answers.get("rent_payment_received") or answers.get("deposit_payment_received")) else "",
            f"${total_balance:,.2f}" if (answers.get("rent_balance_due") or answers.get("deposit_balance_due")) else "",
            "",
            "",
        ],
    ]
    data = [[p(h, header_style) for h in headers]] + [[p(c) for c in row] for row in rows]
    col_widths = [1.1 * inch, 0.75 * inch, 1.3 * inch, 1.3 * inch, 0.85 * inch, 1.2 * inch]
    table = Table(data, colWidths=col_widths)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), HEADER_FILL),
                ("GRID", (0, 0), (-1, -1), 0.5, RULE),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    return table


def _note_box(text: str, styles: dict) -> Table:
    table = Table([[Paragraph(_line_to_markup(text), styles["note"])]], colWidths=[6.5 * inch])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), LIGHT_FILL),
                ("BOX", (0, 0), (-1, -1), 1, NAVY),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ]
        )
    )
    return table


DANGER = colors.HexColor("#B91C1C")
DANGER_FILL = colors.HexColor("#FEF2F2")


def _warning_banner(issues: list[str], styles: dict) -> Table:
    """A visible, hard-to-miss banner listing unresolved items - so an
    incomplete draft (guessed exemptions, missing required fields) can't
    be mistaken for a document that's actually ready to sign.
    """
    heading_style = ParagraphStyle(
        "warn_heading", fontName=FONT_BOLD, fontSize=10.5, textColor=DANGER, spaceAfter=4,
    )
    item_style = ParagraphStyle(
        "warn_item", fontName=FONT, fontSize=9, textColor=DANGER, leftIndent=12,
        firstLineIndent=-12, spaceAfter=2, leading=11,
    )
    cell_content = [Paragraph("NOT READY TO SIGN - unresolved items", heading_style)]
    for issue in issues:
        cell_content.append(Paragraph(f"•  {_xml_escape(issue)}", item_style))

    table = Table([[cell_content]], colWidths=[6.5 * inch])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), DANGER_FILL),
                ("BOX", (0, 0), (-1, -1), 1.2, DANGER),
                ("TOPPADDING", (0, 0), (-1, -1), 9),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
                ("LEFTPADDING", (0, 0), (-1, -1), 12),
                ("RIGHTPADDING", (0, 0), (-1, -1), 12),
            ]
        )
    )
    return table


# A signature block - "Tenant (Signature) ___ Date ___" lines and the
# printed-name/contact lines under a signature - is kept on one page, so
# nobody signs a block that starts at the foot of one page and ends on the
# next.
_SIGNATURE_START = ("Buyer/Tenant", "Seller/Housing Provider")
_SIGNATURE_CONTINUES = ("Printed name of", "☐ Printed Name of Legally", "Address ", "Telephone ")


def _is_signature_line(line: str, in_block: bool) -> bool:
    if "(Signature)" in line or line.startswith(_SIGNATURE_START):
        return True
    return in_block and line.startswith(_SIGNATURE_CONTINUES)


def _keep_signature_blocks_together(flowables: list, marks: list[tuple[int, bool]]) -> list:
    """`marks` is (index of a line's first flowable, is a signature line)
    per source line; runs of signature lines are wrapped in KeepTogether.
    """
    out: list = []
    bounds = [m[0] for m in marks] + [len(flowables)]
    run: list = []
    for i, (_, is_sig) in enumerate(marks):
        chunk = flowables[bounds[i] : bounds[i + 1]]
        if is_sig:
            run.extend(chunk)
            continue
        if run:
            out.append(KeepTogether(run))
            run = []
        out.extend(chunk)
    if run:
        out.append(KeepTogether(run))
    return out


def _build_flowables(text: str, answers: dict, styles: dict) -> list:
    flowables = []
    marks: list[tuple[int, bool]] = []
    in_signature = False
    for raw_line in text.split("\n"):
        line = raw_line
        in_signature = line.strip() != "" and _is_signature_line(line, in_signature)
        marks.append((len(flowables), in_signature))
        if line.strip() == "":
            flowables.append(Spacer(1, 5))
            continue

        if line.startswith("@@TITLE@@"):
            flowables.append(Paragraph(_xml_escape(line[len("@@TITLE@@") :]), styles["title"]))
            continue
        if line.startswith("@@SUB@@"):
            flowables.append(Paragraph(_xml_escape(line[len("@@SUB@@") :]), styles["sub"]))
            continue
        if line.startswith("@@SEC@@"):
            sec_text = line[len("@@SEC@@") :]
            # Only the "N. HEADING:" label gets the bold/navy/larger treatment
            # - any trailing body text on the same line (e.g. "2. TERM: The
            # term begins on...") renders as normal body copy, matching how
            # the original design only emphasizes the label itself.
            m = re.match(r"^([^:]+:)(.*)$", sec_text, re.S)
            label, rest = (m.group(1), m.group(2)) if m else (sec_text, "")
            label_markup = f'<font name="{FONT_BOLD}" color="{NAVY_HEX}" size="11">{_line_to_markup(label)}</font>'
            rest_markup = _line_to_markup(rest) if rest else ""
            flowables.append(Paragraph(label_markup + rest_markup, styles["section_line"]))
            flowables.append(HRFlowable(width="100%", thickness=0.5, color=RULE, spaceBefore=3, spaceAfter=6))
            continue
        if line.startswith("@@FIELD@@"):
            flowables.append(Paragraph(_line_to_markup(line[len("@@FIELD@@") :]), styles["field"]))
            continue
        if line.startswith("@@NOTE@@"):
            flowables.append(Spacer(1, 8))
            flowables.append(_note_box(line[len("@@NOTE@@") :], styles))
            continue
        if line.startswith("@@TABLE5@@"):
            flowables.append(_move_in_costs_table(answers, styles))
            flowables.append(Spacer(1, 10))
            continue

        if _is_instruction_line(line):
            flowables.append(Paragraph(_line_to_markup(line), styles["instruction"]))
            continue

        cls = _classify_indent(line)
        if cls:
            checked = cls["checkbox"] == "checked"
            cb_prefix = (
                f"{CHECKED_MARKUP}  " if checked else f"{UNCHECKED_MARKUP}  " if cls["checkbox"] == "unchecked" else ""
            )
            label = cls["label"]
            if label:
                label = f"<b>{_xml_escape(label)}</b>  " if checked else f"{_xml_escape(label)}  "
            body_markup = _line_to_markup(cls["body"], after_checked=checked)
            markup = f"{cb_prefix}{label}{body_markup}"
            flowables.append(Paragraph(markup, _list_style(styles, cls["level"])))
            continue

        flowables.append(Paragraph(_line_to_markup(line), styles["body"]))

    return _keep_signature_blocks_together(flowables, marks)


# ---------------------------------------------------------------------------
# Page chrome (running header + "Page N of M" footer)
# ---------------------------------------------------------------------------


# More tenants than this and their initials (with the owners') no longer fit
# on one footer line, so tenants and owners each get a row of their own.
ONE_ROW_TENANT_SLOTS = 2


def _initials_rows(
    tenant_tags: list[str], hp_tags: list[str], tenant_slots: int
) -> list[list[tuple[str, bool]]]:
    """The footer initials, as rows of (text, is_invisible_tag) segments.

    On an ordinary draft these are the printed form's blank initial slots. On
    a copy going out for signature each slot becomes a real SignWell initials
    field instead, so every page is actually initialled rather than just
    looking like it should be.
    """
    def slots(label: str, tags: list[str], blanks: int) -> list[tuple[str, bool]]:
        segments: list[tuple[str, bool]] = [(label, False)]
        if tags:
            for tag in tags:
                segments.append((" ", False))
                segments.append((tag, True))
        else:
            segments.append((" ____ " * blanks, False))
        return segments

    tenants = slots("Tenant's Initials", tenant_tags, max(1, tenant_slots))
    owners = slots("Housing Provider's Initials", hp_tags, 2)
    if tenant_slots > ONE_ROW_TENANT_SLOTS:
        return [tenants, owners]
    return [tenants + [("   /   ", False)] + owners]


def _make_canvas_class(
    premises_display: str,
    date_display: str,
    tenant_slots: int = 2,
    tenant_initial_tags: list[str] | None = None,
    hp_initial_tags: list[str] | None = None,
):
    page_w, page_h = LETTER
    margin = 0.75 * inch

    class _NumberedCanvas(canvas_mod.Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved_page_states = []

        def showPage(self):
            self._saved_page_states.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            total = len(self._saved_page_states)
            for state in self._saved_page_states:
                self.__dict__.update(state)
                self._draw_chrome(total)
                canvas_mod.Canvas.showPage(self)
            canvas_mod.Canvas.save(self)

        def _draw_chrome(self, total: int) -> None:
            self.setFont(FONT, 8)
            self.setFillColor(GRAY)
            self.drawString(margin, page_h - 0.55 * inch, f"Premises: {premises_display}     Date: {date_display}")
            self.setStrokeColor(RULE)
            self.setLineWidth(0.5)
            self.line(margin, page_h - 0.62 * inch, page_w - margin, page_h - 0.62 * inch)

            # Per-page initials, as on the printed form: they are how each
            # party evidences that every page was reviewed, not just the
            # one they signed. Without them a signer can later claim they
            # never saw a given page.
            #
            # Drawn segment by segment because a signing copy mixes visible
            # labels with invisible white text tags on the same line, and
            # each segment has to start where the previous one ended.
            self.setFont(FONT, 7)
            rows = _initials_rows(tenant_initial_tags or [], hp_initial_tags or [], tenant_slots)
            # Rows stack upward from the line just above the footer rule.
            for row_index, row in enumerate(rows):
                x = margin
                y = (0.74 + 0.16 * (len(rows) - 1 - row_index)) * inch
                for text, is_tag in row:
                    self.setFillColor(colors.white if is_tag else GRAY)
                    self.drawString(x, y, text)
                    x += pdfmetrics.stringWidth(text, FONT, 7)
            self.setFillColor(GRAY)

            footer_text = f"{FOOTER_LABEL}   |   Page {self._pageNumber} of {total}"
            self.drawCentredString(page_w / 2, 0.5 * inch, footer_text)
            self.line(margin, 0.6 * inch, page_w - margin, 0.6 * inch)

    return _NumberedCanvas


# ---------------------------------------------------------------------------
# Top-level entry point
# ---------------------------------------------------------------------------


def build_pdf(
    answers: dict,
    premises_address: str,
    notes: str,
    agreement_date_display: str,
    issues: list[str] | None = None,
    signing_tags: dict[str, str] | None = None,
    appendix: list[bytes] | None = None,
) -> bytes:
    """`appendix` is finished PDFs (e.g. the CDPH mold booklet) appended
    after the lease and its addenda, so the package is one document.

    `signing_tags` maps a template @@SIGTAG:name@@ anchor to a SignWell
    text tag. Omit it for an ordinary draft; pass it only for the copy being
    uploaded to SignWell.
    """
    _register_fonts()
    filled = fill_all_templates(answers, signing_tags)
    filled["main.tpl.txt"] = _patch_additional_provisions(filled["main.tpl.txt"], notes)
    documents = list(TEMPLATE_FILES)
    addendum = _signature_addendum(answers)
    if addendum:
        filled["signature_addendum"] = _fill_template(addendum, answers, signing_tags)
        documents.append("signature_addendum")

    styles = _styles()
    flowables = []
    if issues:
        flowables.append(_warning_banner(issues, styles))
        flowables.append(Spacer(1, 10))
    for i, name in enumerate(documents):
        if i > 0:
            flowables.append(PageBreak())
        flowables.extend(_build_flowables(filled[name], answers, styles))

    # One initials slot per tenant who actually signs this lease - a slot
    # for a co-tenant who doesn't exist would block completion forever.
    tenant_slots = sum(1 for n in range(1, 5) if str(answers.get(f"tenant{n}_name") or "").strip()) or 1
    two_rows = tenant_slots > ONE_ROW_TENANT_SLOTS

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=LETTER,
        topMargin=0.9 * inch,
        # A second initials row needs room above the footer.
        bottomMargin=(0.96 if two_rows else 0.8) * inch,
        leftMargin=0.75 * inch,
        rightMargin=0.75 * inch,
        title="Residential Lease Agreement",
    )
    tags = signing_tags or {}
    doc.build(
        flowables,
        canvasmaker=_make_canvas_class(
            premises_address,
            agreement_date_display,
            tenant_slots,
            tenant_initial_tags=[
                tags[f"tenant{n}_initial"] for n in range(1, tenant_slots + 1) if f"tenant{n}_initial" in tags
            ],
            hp_initial_tags=[tags[k] for k in ("hp1_initial", "hp2_initial") if k in tags],
        ),
    )
    return _append_pdfs(buffer.getvalue(), appendix or [])


def _append_pdfs(package: bytes, appendix: list[bytes]) -> bytes:
    """The lease package with each appendix PDF's pages added at the end,
    exactly as published - they keep their own page numbering and carry no
    initials or signature fields.
    """
    if not appendix:
        return package
    merged = pymupdf.open(stream=package, filetype="pdf")
    for pdf in appendix:
        with pymupdf.open(stream=pdf, filetype="pdf") as extra:
            merged.insert_pdf(extra)
    try:
        return merged.tobytes(garbage=3, deflate=True)
    finally:
        merged.close()

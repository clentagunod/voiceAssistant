"""Writes simple spreadsheets for LibreOffice Calc. An .ods file is a zip archive with XML in it."""

import zipfile
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import quoteattr

from voiceassist.actions.document import SPACE, as_xml, write_archive

PLAIN, BOLD, CENTER, PERCENT = "plain", "bold", "center", "percent"

_KIND = "application/vnd.oasis.opendocument.spreadsheet"
_WRITER = "Voice Assistant"  # Every other program that saves the file puts its own name there.
_START = '<?xml version="1.0" encoding="UTF-8"?>\n'
_META = f"""{_START}<office:document-meta xmlns:office="{SPACE}:office:1.0"
 xmlns:meta="{SPACE}:meta:1.0" xmlns:dc="http://purl.org/dc/elements/1.1/"
 office:version="1.3"><office:meta>%s</office:meta></office:document-meta>"""
_SIGNED = "<meta:generator>{}</meta:generator><dc:title>{}</dc:title>"
_CONTENT = f"""{_START}<office:document-content xmlns:office="{SPACE}:office:1.0"
 xmlns:table="{SPACE}:table:1.0" xmlns:text="{SPACE}:text:1.0" xmlns:style="{SPACE}:style:1.0"
 xmlns:fo="{SPACE}:xsl-fo-compatible:1.0" xmlns:number="{SPACE}:datastyle:1.0"
 xmlns:of="{SPACE}:of:1.2" office:version="1.3"><office:automatic-styles>
<number:percentage-style style:name="whole"><number:number number:decimal-places="0"
 number:min-integer-digits="1"/><number:text>%</number:text></number:percentage-style>
<style:style style:name="plain" style:family="table-cell"/>
<style:style style:name="bold" style:family="table-cell">
<style:text-properties fo:font-weight="bold"/></style:style>
<style:style style:name="center" style:family="table-cell">
<style:paragraph-properties fo:text-align="center"/></style:style>
<style:style style:name="percent" style:family="table-cell" style:data-style-name="whole"/>
"""
_WIDTH = """<style:style style:name="w{0}" style:family="table-column">
<style:table-column-properties style:column-width="{0}in"/></style:style>
"""
_SETTINGS = f"""{_START}<office:document-settings xmlns:office="{SPACE}:office:1.0"
 xmlns:config="{SPACE}:config:1.0" xmlns:ooo="http://openoffice.org/2004/office"
 office:version="1.3"><office:settings><config:config-item-set config:name="ooo:view-settings">
<config:config-item-map-indexed config:name="Views"><config:config-item-map-entry>
<config:config-item config:name="ViewId" config:type="string">view1</config:config-item>
<config:config-item-map-named config:name="Tables">
%s</config:config-item-map-named></config:config-item-map-entry></config:config-item-map-indexed>
</config:config-item-set></office:settings></office:document-settings>"""


@dataclass(frozen=True)
class Cell:
    value: str | float | None = None  # with a formula: its result, for whoever does not calculate
    style: str = PLAIN
    formula: str = ""  # such as "SUM([.A1:.B1])"


@dataclass(frozen=True)
class Sheet:
    name: str
    rows: Sequence[Sequence[Cell]]
    widths: Sequence[float]  # of the columns in inches; the last one counts for all others too
    fixed: tuple[int, int] = (1, 0)  # how many rows and columns always stay in sight


def write_spreadsheet(path: Path, title: str, sheets: Sequence[Sheet]) -> None:
    widths = {width for sheet in sheets for width in sheet.widths}
    content = [
        _CONTENT,
        *(_WIDTH.format(width) for width in sorted(widths)),
        "</office:automatic-styles><office:body><office:spreadsheet>\n",
        *(part for sheet in sheets for part in _table(sheet)),
        "</office:spreadsheet></office:body></office:document-content>",
    ]
    files = {
        "content.xml": "".join(content),
        "meta.xml": _META % _signature(title),
        "settings.xml": _SETTINGS % "".join(map(_view, sheets)),
    }
    write_archive(path, _KIND, files)


def is_unchanged(path: Path, title: str) -> bool:
    """Whether this app wrote the file, about the same thing, and nobody has saved it since."""
    try:
        with zipfile.ZipFile(path) as archive:
            return _signature(title) in archive.read("meta.xml").decode("utf-8", "replace")
    except (OSError, KeyError, zipfile.BadZipFile):
        return False


def column(index: int) -> str:
    """The letters of a column, counted from 0: A, B, … Z, AA."""
    letters = ""
    while index >= 0:
        index, letter = index // 26 - 1, chr(65 + index % 26)
        letters = letter + letters
    return letters


def _signature(title: str) -> str:
    return _SIGNED.format(_WRITER, as_xml(title))


def _table(sheet: Sheet) -> Iterator[str]:
    yield f"<table:table table:name={quoteattr(sheet.name)}>\n"
    for i in range(max(map(len, sheet.rows))):
        width = sheet.widths[min(i, len(sheet.widths) - 1)]
        yield f'<table:table-column table:style-name="w{width}"/>'
    for row in sheet.rows:
        yield f"\n<table:table-row>{''.join(map(_cell, row))}</table:table-row>"
    yield "\n</table:table>\n"


def _cell(cell: Cell) -> str:
    start = f'<table:table-cell table:style-name="{cell.style}"'
    if cell.formula:
        start += f" table:formula={quoteattr(f'of:={cell.formula}')}"
    if cell.value is None:
        return f"{start}/>"
    if isinstance(cell.value, str):
        kind = 'office:value-type="string"'
    else:
        of = "percentage" if cell.style == PERCENT else "float"
        kind = f'office:value-type="{of}" office:value="{cell.value}"'
    return f"{start} {kind}><text:p>{as_xml(str(cell.value))}</text:p></table:table-cell>"


def _view(sheet: Sheet) -> str:
    rows, columns = sheet.fixed
    items = {
        "HorizontalSplitMode": ("short", 2),
        "VerticalSplitMode": ("short", 2),
        "HorizontalSplitPosition": ("int", columns),
        "VerticalSplitPosition": ("int", rows),
        "PositionRight": ("int", columns),
        "PositionBottom": ("int", rows),
        "ActiveSplitRange": ("short", 3),
    }
    lines = "".join(
        f'<config:config-item config:name="{name}" config:type="{kind}">{value}'
        "</config:config-item>\n"
        for name, (kind, value) in items.items()
    )
    name = quoteattr(sheet.name)
    return (
        f"<config:config-item-map-entry config:name={name}>{lines}</config:config-item-map-entry>"
    )

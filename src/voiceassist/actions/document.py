"""Writes simple documents for LibreOffice Writer. An .odt file is a zip archive with XML in it."""

import os
import re
import zipfile
from collections.abc import Iterable
from pathlib import Path
from xml.sax.saxutils import escape

TITLE, HEADING, TEXT = "Title", "Heading_20_2", "Text_20_body"  # what LibreOffice calls them
NEW_PAGE = "Heading_20_on_20_a_20_new_20_page"
QUESTION, CHOICES = "Question", "Choices"  # of a quiz, always together on a page
SPACE = "urn:oasis:names:tc:opendocument:xmlns"

_KIND = "application/vnd.oasis.opendocument.text"
_STYLES = f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-styles xmlns:office="{SPACE}:office:1.0" xmlns:style="{SPACE}:style:1.0"
 xmlns:fo="{SPACE}:xsl-fo-compatible:1.0" office:version="1.3"><office:styles>
<style:style style:name="Standard" style:family="paragraph">
<style:text-properties fo:font-size="11pt"/></style:style>
<style:style style:name="Title" style:family="paragraph" style:parent-style-name="Standard">
<style:paragraph-properties fo:margin-bottom="0.1in"/>
<style:text-properties fo:font-size="20pt" fo:font-weight="bold"/></style:style>
<style:style style:name="Heading_20_2" style:display-name="Heading 2" style:family="paragraph"
 style:parent-style-name="Standard" style:default-outline-level="2">
<style:paragraph-properties fo:margin-top="0.2in" fo:margin-bottom="0.08in"
 fo:keep-with-next="always"/>
<style:text-properties fo:font-size="14pt" fo:font-weight="bold"/></style:style>
<style:style style:name="Text_20_body" style:display-name="Text body" style:family="paragraph"
 style:parent-style-name="Standard">
<style:paragraph-properties fo:margin-bottom="0.08in" fo:line-height="120%"/></style:style>
<style:style style:name="{NEW_PAGE}" style:display-name="Heading on a new page"
 style:family="paragraph" style:parent-style-name="Heading_20_2" style:default-outline-level="2">
<style:paragraph-properties fo:margin-bottom="0.08in" fo:break-before="page"/>
<style:text-properties fo:font-size="14pt" fo:font-weight="bold"/></style:style>
<style:style style:name="{QUESTION}" style:family="paragraph" style:parent-style-name="Standard">
<style:paragraph-properties fo:margin-top="0.14in" fo:margin-bottom="0.04in"
 fo:keep-together="always" fo:keep-with-next="always"/>
<style:text-properties fo:font-weight="bold"/></style:style>
<style:style style:name="{CHOICES}" style:family="paragraph" style:parent-style-name="Standard">
<style:paragraph-properties fo:margin-left="0.25in" fo:line-height="120%"
 fo:keep-together="always"/></style:style>
</office:styles></office:document-styles>"""
_CONTENT = f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-content xmlns:office="{SPACE}:office:1.0" xmlns:text="{SPACE}:text:1.0"
 office:version="1.3"><office:body><office:text>
%s
</office:text></office:body></office:document-content>"""
_MANIFEST = f"""<?xml version="1.0" encoding="UTF-8"?>
<manifest:manifest xmlns:manifest="{SPACE}:manifest:1.0" manifest:version="1.3">
%s</manifest:manifest>"""
_ENTRY = '<manifest:file-entry manifest:full-path="{}" manifest:media-type="{}"/>\n'
_NOT_IN_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def new_file(folder: Path, name: str) -> Path:
    """Where to save a document. Never one that exists already."""
    names = (name, *(f"{name} ({number})" for number in range(2, 1000)))
    return next(path for n in names if not (path := folder / f"{n}.odt").exists())


def newest_file(folder: Path) -> Path | None:
    return max(folder.glob("*.odt"), key=lambda path: path.stat().st_mtime, default=None)


def write_document(path: Path, parts: Iterable[tuple[str, str]]) -> None:
    """Each part is a style and a text, which may have several lines."""
    content = _CONTENT % "\n".join(_part(*part) for part in parts)
    write_archive(path, _KIND, {"styles.xml": _STYLES, "content.xml": content})


def write_archive(path: Path, kind: str, files: dict[str, str]) -> None:
    """A file for LibreOffice. An older version is replaced in one step."""
    entries = "".join(_ENTRY.format(name, "text/xml") for name in files)
    unfinished = path.with_name(f".{path.name}.part")
    with zipfile.ZipFile(unfinished, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("mimetype", kind, zipfile.ZIP_STORED)  # first, and as it is
        archive.writestr("META-INF/manifest.xml", _MANIFEST % (_ENTRY.format("/", kind) + entries))
        for name, text in files.items():
            archive.writestr(name, text)
    os.replace(unfinished, path)


def as_xml(text: str) -> str:
    return escape(_NOT_IN_XML.sub("", text))


def _part(style: str, text: str) -> str:
    text = as_xml(text).replace("\n", "<text:line-break/>")
    if style in (HEADING, NEW_PAGE):
        return f'<text:h text:style-name="{style}" text:outline-level="2">{text}</text:h>'
    return f'<text:p text:style-name="{style}">{text}</text:p>'

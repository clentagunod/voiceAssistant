"""Writes simple documents for LibreOffice Writer. An .odt file is a zip archive with XML in it."""

import os
import re
import zipfile
from collections.abc import Iterable
from pathlib import Path
from xml.sax.saxutils import escape

TITLE, HEADING, TEXT = "Title", "Heading_20_2", "Text_20_body"  # what LibreOffice calls them

_KIND = "application/vnd.oasis.opendocument.text"
_SPACE = "urn:oasis:names:tc:opendocument:xmlns"
_MANIFEST = f"""<?xml version="1.0" encoding="UTF-8"?>
<manifest:manifest xmlns:manifest="{_SPACE}:manifest:1.0" manifest:version="1.3">
<manifest:file-entry manifest:full-path="/" manifest:media-type="{_KIND}"/>
<manifest:file-entry manifest:full-path="content.xml" manifest:media-type="text/xml"/>
<manifest:file-entry manifest:full-path="styles.xml" manifest:media-type="text/xml"/>
</manifest:manifest>"""
_STYLES = f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-styles xmlns:office="{_SPACE}:office:1.0" xmlns:style="{_SPACE}:style:1.0"
 xmlns:fo="{_SPACE}:xsl-fo-compatible:1.0" office:version="1.3"><office:styles>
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
</office:styles></office:document-styles>"""
_CONTENT = f"""<?xml version="1.0" encoding="UTF-8"?>
<office:document-content xmlns:office="{_SPACE}:office:1.0" xmlns:text="{_SPACE}:text:1.0"
 office:version="1.3"><office:body><office:text>
%s
</office:text></office:body></office:document-content>"""
_NOT_IN_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def write_document(path: Path, parts: Iterable[tuple[str, str]]) -> None:
    """Each part is a style and a text. An older version is replaced in one step."""
    unfinished = path.with_name(f".{path.name}.part")
    with zipfile.ZipFile(unfinished, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("mimetype", _KIND, zipfile.ZIP_STORED)  # first, and as it is
        archive.writestr("META-INF/manifest.xml", _MANIFEST)
        archive.writestr("styles.xml", _STYLES)
        archive.writestr("content.xml", _CONTENT % "\n".join(_part(*part) for part in parts))
    os.replace(unfinished, path)


def _part(style: str, text: str) -> str:
    text = escape(_NOT_IN_XML.sub("", text))
    if style == HEADING:
        return f'<text:h text:style-name="{style}" text:outline-level="2">{text}</text:h>'
    return f'<text:p text:style-name="{style}">{text}</text:p>'

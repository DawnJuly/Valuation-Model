"""Publish exported workbooks with native source hyperlinks and Excel settings."""

from pathlib import Path
from zipfile import ZipFile

from lxml import etree

from ashare_finance import atomic_path


SHEET_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
OFFICE_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PACKAGE_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
OUTPUT_TABS = {"全年同比", "前三季度同比", "年内环比", "年度对比", "前三季度对比"}
FONT = "Microsoft YaHei"


def qualified(namespace, name):
    return f"{{{namespace}}}{name}"


def sheet_tag(name):
    return qualified(SHEET_NS, name)


def insert_before(parent, child, following):
    for index, existing in enumerate(parent):
        if etree.QName(existing).localname in following:
            parent.insert(index, child)
            return
    parent.append(child)


def serialize(xml):
    return etree.tostring(xml, encoding="UTF-8", xml_declaration=True, standalone=True)


def workbook_settings(original):
    root = etree.fromstring(original.read("xl/workbook.xml"))
    properties = root.find(sheet_tag("calcPr"))
    if properties is None:
        properties = etree.Element(sheet_tag("calcPr"))
        insert_before(root, properties, {"oleSize", "customWorkbookViews", "pivotCaches", "extLst"})
    properties.attrib.update({
        "calcMode": "autoNoTable", "iterate": "1", "iterateCount": "100", "iterateDelta": "0.001", "fullCalcOnLoad": "1",
    })
    return root


def print_settings(sheet, name):
    margins = sheet.find(sheet_tag("pageMargins"))
    if margins is None:
        margins = etree.Element(sheet_tag("pageMargins"))
        insert_before(sheet, margins, {"pageSetup", "headerFooter", "rowBreaks", "colBreaks", "drawing", "extLst"})
    margins.attrib.update(dict(left="0.25", right="0.25", top="0.25", bottom="0.25", header="0.12", footer="0.12"))
    setup = sheet.find(sheet_tag("pageSetup"))
    if setup is None:
        setup = etree.Element(sheet_tag("pageSetup"))
        sheet.insert(list(sheet).index(margins) + 1, setup)
    setup.set("orientation", "landscape")
    if name in OUTPUT_TABS:
        setup.attrib.update(dict(fitToWidth="1", fitToHeight="0"))
        props = sheet.find(sheet_tag("sheetPr"))
        if props is None:
            props = etree.Element(sheet_tag("sheetPr"))
            sheet.insert(0, props)
        layout = props.find(sheet_tag("pageSetUpPr"))
        if layout is None:
            layout = etree.SubElement(props, sheet_tag("pageSetUpPr"))
        layout.set("fitToPage", "1")


def add_links(sheet, links, relationships):
    hyperlinks = sheet.find(sheet_tag("hyperlinks"))
    if hyperlinks is None:
        hyperlinks = etree.Element(sheet_tag("hyperlinks"), nsmap={"r": OFFICE_REL_NS})
        insert_before(sheet, hyperlinks, {
            "printOptions", "pageMargins", "pageSetup", "headerFooter", "rowBreaks", "colBreaks",
            "drawing", "legacyDrawing", "extLst",
        })
    ids = {node.get("Id") for node in relationships}
    for index, link in enumerate(links, 1):
        identifier = f"rIdSource{index}"
        if identifier in ids:
            raise ValueError(f"Excel 来源链接重复：{identifier}")
        etree.SubElement(hyperlinks, sheet_tag("hyperlink"), {
            "ref": link["cell"], qualified(OFFICE_REL_NS, "id"): identifier,
        })
        etree.SubElement(
            relationships, qualified(PACKAGE_REL_NS, "Relationship"),
            Id=identifier, Type=OFFICE_REL_NS + "/hyperlink", Target=link["url"], TargetMode="External",
        )


def publish_workbook(source: Path, destination: Path, links: list[dict]):
    with atomic_path(destination) as temporary, ZipFile(source) as original, ZipFile(temporary, "w") as output:
        book = workbook_settings(original)
        changes = {"xl/workbook.xml": serialize(book)}
        styles = etree.fromstring(original.read("xl/styles.xml"))
        normal = styles.find(sheet_tag("fonts")).find(sheet_tag("font"))
        for name, value in (("name", FONT), ("sz", "10")):
            attribute = normal.find(sheet_tag(name))
            if attribute is not None:
                attribute.set("val", value)
        scheme = normal.find(sheet_tag("scheme"))
        if scheme is not None:
            normal.remove(scheme)
        changes["xl/styles.xml"] = serialize(styles)
        for index, entry in enumerate(book.find(sheet_tag("sheets")), 1):
            file = f"xl/worksheets/sheet{index}.xml"
            sheet = etree.fromstring(original.read(file))
            name = entry.get("name")
            if sheet.xpath(".//main:c[@t='e']", namespaces={"main": SHEET_NS}):
                raise ValueError(f"{destination.name} 的 {name} 页含 Excel 错误值。")
            print_settings(sheet, name)
            relevant = [link for link in links if link["sheet"] == name]
            if relevant:
                relname = f"xl/worksheets/_rels/sheet{index}.xml.rels"
                if relname in original.namelist():
                    rels = etree.fromstring(original.read(relname))
                else:
                    rels = etree.Element(qualified(PACKAGE_REL_NS, "Relationships"), nsmap={None: PACKAGE_REL_NS})
                add_links(sheet, relevant, rels)
                changes[relname] = serialize(rels)
            changes[file] = serialize(sheet)
        for entry in original.infolist():
            payload = changes.pop(entry.filename) if entry.filename in changes else original.read(entry)
            output.writestr(entry, payload)
        for file, payload in changes.items():
            output.writestr(file, payload)

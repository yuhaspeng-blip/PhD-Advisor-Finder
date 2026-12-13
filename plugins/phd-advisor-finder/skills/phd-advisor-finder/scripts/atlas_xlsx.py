"""Portable OOXML export for hosts with only a standard Python runtime.

Use inline strings for every external text value. Never emit user formulas or
custom properties. Direct links are confined to the sources sheet.
"""
import io
import math
import unicodedata
from xml.sax.saxutils import escape, quoteattr
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo
from atlas_history import col
from atlas_io import public_url, require

D = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
SS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
OFF = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml."
WIDTHS = {"姓名": 17, "类型": 16, "年度": 14, "状态": 14, "判断": 14, "人员": 15, "说明": 46,
          "来源": 32, "直接链接": 62, "旧值": 50, "新值": 50, "机构": 30, "任务": 46,
          "作品": 52, "研究说明": 50, "如何使用": 76, "数值或口径": 42, "核对项": 23,
          "原因与未核项": 46, "标题": 48, "实际检索词": 58, "注意事项": 42, "建议查找内容": 52}


def width(s):
    return sum(2 if unicodedata.east_asian_width(c) in ("F", "W") else 1 for c in str(s))


def relationships(rows):
    pairs = ['<Relationship Id="rId{}" Type="{}/{}" Target={}{} />'.format(
        i, OFF, kind, quoteattr(target), ' TargetMode="External"' if kind == "hyperlink" else "")
        for i, (kind, target) in enumerate(rows, 1)]
    return '<Relationships xmlns="{}">{}</Relationships>'.format(REL, "".join(pairs))


def styles():
    fonts = ""
    for color, bold, underline in [("FF183444", False, False), ("FFFFFFFF", True, False),
                                    ("FF066A62", False, True), ("FF0F645C", True, False)]:
        fonts += ('<font>' + ('<b/>' if bold else '') + ('<u/>' if underline else '') +
                  '<sz val="10"/><color rgb="{}"/><name val="Calibri"/><family val="2"/></font>'.format(color))
    fills = '<fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
    for bg in ("FF153946", "FFF0F6F5", "FFE3F3EE"):
        fills += '<fill><patternFill patternType="solid"><fgColor rgb="{}"/><bgColor indexed="64"/></patternFill></fill>'.format(bg)
    xfs = ""
    for f, bg in [(0, 0), (1, 2), (0, 3), (2, 0), (2, 3), (3, 4)]:
        xfs += ('<xf numFmtId="0" fontId="{}" fillId="{}" borderId="0" xfId="0" '.format(f, bg)
                + 'applyAlignment="1" applyFill="1" applyFont="1"><alignment wrapText="1" vertical="center" '
                  'horizontal="left" indent="1"/></xf>')
    return ('<styleSheet xmlns="{}">'.format(SS) + '<fonts count="4">' + fonts + '</fonts><fills count="5">' +
            fills + '</fills><borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            '<cellXfs count="6">' + xfs + '</cellXfs><cellStyles count="1">'
            '<cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')


def sheet(name, headers, records):
    require(len(records) < 1048576, "单表记录超过 Excel 限制，请缩小范围")
    last = col(len(headers)) + str(len(records) + 1)
    ws = ['<worksheet xmlns="{}" xmlns:r="{}">'.format(SS, OFF),
          '<sheetPr><tabColor rgb="FF177769"/><pageSetUpPr fitToPage="1"/></sheetPr>',
          '<dimension ref="A1:{}"/>'.format(last),
          '<sheetViews><sheetView showGridLines="0" zoomScale="85" workbookViewId="0">'
          '<pane xSplit="1" ySplit="1" topLeftCell="B2" activePane="bottomRight" state="frozen"/>'
          '<selection pane="bottomRight" activeCell="B2" sqref="B2"/></sheetView></sheetViews>',
          '<sheetFormatPr defaultRowHeight="22"/><cols>']
    widths = []
    for i, header in enumerate(headers, 1):
        w = WIDTHS.get(header, max(15, width(header) + 7,
                                    min(46, max([0] + [width(row[i-1])+6 for row in records[:150]]))))
        widths.append(w)
        ws.append('<col min="{0}" max="{0}" width="{1}" customWidth="1"/>'.format(i, w))
    ws.append("</cols><sheetData>")
    links, targets = [], []
    for ri, row in enumerate([headers] + records, 1):
        require(len(row) == len(headers), name + " 列数不符")
        body = []
        lines = 1
        for ci, value in enumerate(row, 1):
            address = col(ci) + str(ri)
            if isinstance(value, str):
                value = "".join(c for c in value if c in "\n\r\t" or
                                (ord(c) >= 32 and ord(c) not in (65534, 65535)))
                if len(value.encode("utf-16-le")) > 64000:
                    value = value[:15400] + "…（完整内容请查 result.json）"
            style = 1 if ri == 1 else (2 if ri % 2 else 0)
            if name == "来源索引" and ci == 3 and ri > 1 and value:
                require(public_url(value), "来源网址未通过校验")
                targets.append(("hyperlink", value))
                links.append('<hyperlink ref="{}" r:id="rId{}"/>'.format(address, len(targets)))
                style = 4 if ri % 2 else 3
            elif name == "使用说明" and ci == 1 and ri > 1:
                style = 5
            lines = max(lines, sum(max(1, math.ceil(width(s) / (widths[ci-1] - 5) * 1.13))
                                   for s in str(value).splitlines()))
            if isinstance(value, int):
                body.append('<c r="{}" s="{}"><v>{}</v></c>'.format(address, style, value))
            else:
                body.append('<c r="{}" s="{}" t="inlineStr"><is><t xml:space="preserve">{}</t></is></c>'
                            .format(address, style, escape(str(value))))
        ht = 32 if ri == 1 else min(405, max(28, 14.5 * lines + 12))
        ws.append('<row r="{}" ht="{}" customHeight="1">{}</row>'.format(ri, ht, "".join(body)))
    ws.append('</sheetData><autoFilter ref="A1:{}"/>'.format(last))
    if links:
        ws.append('<hyperlinks>' + "".join(links) + '</hyperlinks>')
    ws.append('<pageMargins left="0.3" right="0.3" top="0.5" bottom="0.5" header="0.2" footer="0.2"/>'
              '<pageSetup orientation="landscape" fitToWidth="1" fitToHeight="0"/></worksheet>')
    return "".join(ws), targets


def workbook(tables):
    out = io.BytesIO()
    with ZipFile(out, "w") as z:
        def put(key, data):
            zi = ZipInfo(key, date_time=(1980, 1, 1, 0, 0, 0))
            zi.create_system = 3
            zi.external_attr = 0o100644 << 16
            z.writestr(zi, (D + data).encode("utf-8"), compress_type=ZIP_DEFLATED)

        put("_rels/.rels", relationships([("officeDocument", "xl/workbook.xml")]))
        content = ['<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>']
        book, paths = ['<workbook xmlns="{}" xmlns:r="{}"><sheets>'.format(SS, OFF)], []
        for i, (name, fields, rows) in enumerate(tables, 1):
            xml, hrefs = sheet(name, fields, rows)
            filename = "sheet{}.xml".format(i)
            path = "worksheets/" + filename
            put("xl/" + path, xml)
            if hrefs:
                put("xl/worksheets/_rels/" + filename + ".rels", relationships(hrefs))
            paths.append(("worksheet", path))
            book.append('<sheet name={} sheetId="{}" r:id="rId{}"/>'.format(quoteattr(name), i, i))
        put("xl/workbook.xml", "".join(book) + "</sheets></workbook>")
        paths.append(("styles", "styles.xml"))
        put("xl/_rels/workbook.xml.rels", relationships(paths))
        put("xl/styles.xml", styles())
        for kind, path in paths + [("sheet.main", "workbook.xml")]:
            content.append('<Override PartName="/xl/{}" ContentType="{}{}+xml"/>'.format(path, MIME, kind))
        put("[Content_Types].xml", "".join(content) + "</Types>")
    return out.getvalue()

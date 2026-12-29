"""A macro-free, relative XLSX index. No workbook is opened or edited."""
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import escape, quoteattr
from zipfile import ZipFile, ZIP_DEFLATED
import re

MAIN='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
REL='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PKG='http://schemas.openxmlformats.org/package/2006/relationships'
MIME='application/vnd.openxmlformats-officedocument.spreadsheetml.'


def plain(x):
    return escape(re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]','',str(x))[:16000])


def locator(model,output):
    source=model['original'].get('source') or {}
    if not isinstance(source,dict):return False
    name=re.split(r'[/\\]',str(source.get('original_path') or source.get('file_name') or ''))[-1]
    path=output.with_name('VFL-locations.xlsx')
    if (not re.fullmatch(r'[^<>:"/\\|?*#\x00-\x1f]+\.xlsx',name,re.I)
        or path.name.casefold()==name.casefold() or path.is_symlink()):return False
    # A generated companion is expendable. Never overwrite an existing spreadsheet.
    records={r['record_key']:r for r in model['views']['records'] if r.get('record_key')}
    headings=['问题号','等级','分类','检视意见','工作表','点击定位原表','ID','原文摘录','核对备注']
    titles={'mismatch':'父子不一致','text_anomaly':'明确错误' if (model['original'].get('review_scope') or {}).get('level')=='light' else '文本异常','conflict':'前后矛盾','historical_remnant':'历史遗留','duplicate':'内容重复'}
    rows=[];links=[]
    def row(cells):
        n=len(rows)+1
        values=[]
        for i,v in enumerate(cells):
            style=1 if n<=2 else 2 if i==5 else 0
            values.append(f'<c r="{chr(65+i)}{n}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{plain(v)}</t></is></c>')
        rows.append(f'<row r="{n}" ht="{26 if n<=2 else 62}" customHeight="1">'+''.join(values)+'</row>')
    row(['与 '+name+' 放在同一文件夹，在 Excel 中点击 F 列定位。以生成报告时的行号为准，请先核对 ID。'])
    row(headings)
    for num,p in enumerate(model['problems'],1):
        mapping={}
        for k in p['record_keys']:
            r=records.get(k,{})
            for ref in (r.get('source_refs') or [])+(r.get('text_source_refs') or []):
                mapping[ref.get('sheet'),ref.get('coordinate')]=r
        for ref in p['sources']:
            sheet,coord=ref['sheet'],ref['coordinate']
            if not re.fullmatch(r'[A-Z]{1,3}[1-9]\d{0,6}',coord) or not sheet or re.search(r'[\x00-\x1f]',sheet):continue
            r=mapping.get((sheet,coord),{})
            row([num,p['priority'],titles.get(p['raw_type'],p['category']),p['reason'],sheet,coord,
                 r.get('raw_id') or '',r.get('text') or '',''])
            dest="'"+sheet.replace("'","''")+"'!"+coord
            links.append(f'<hyperlink ref="F{len(rows)}" r:id="rId1" location={quoteattr(dest)} display="{coord}"/>')
    if not links or len(rows)>1048576 or len(links)>65530:return False
    widths=''.join(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>' for i,w in enumerate([10,9,18,44,22,18,25,54,28],1))
    sheet=f'''<worksheet xmlns="{MAIN}" xmlns:r="{REL}"><sheetViews><sheetView workbookViewId="0"><pane ySplit="2" topLeftCell="A3" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols>{widths}</cols><sheetData>{''.join(rows)}</sheetData><autoFilter ref="A2:I{len(rows)}"/><mergeCells count="1"><mergeCell ref="A1:I1"/></mergeCells><hyperlinks>{''.join(links)}</hyperlinks></worksheet>'''
    types=''.join(f'<Override PartName="/xl/{a}.xml" ContentType="{MIME}{b}+xml"/>' for a,b in [('workbook','sheet.main'),('worksheets/sheet1','worksheet'),('styles','styles')])
    styles=f'''<styleSheet xmlns="{MAIN}"><fonts count="3"><font><sz val="11"/><name val="Calibri"/></font><font><b/><color rgb="FFFFFFFF"/><sz val="11"/></font><font><u/><b/><color rgb="FF11665B"/><sz val="12"/></font></fonts><fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF18534F"/></patternFill></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="3">'''+''.join(f'<xf numFmtId="0" fontId="{f}" fillId="{b}" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment wrapText="1" vertical="center"/></xf>' for f,b in [(0,0),(1,2),(2,0)])+'''</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>'''
    try:
        with ZipFile(path,'x',ZIP_DEFLATED) as z:
            z.writestr('[Content_Types].xml',f'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>{types}</Types>')
            z.writestr('_rels/.rels',f'<Relationships xmlns="{PKG}"><Relationship Id="rId1" Type="{REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
            z.writestr('xl/workbook.xml',f'<workbook xmlns="{MAIN}" xmlns:r="{REL}"><sheets><sheet name="问题定位" sheetId="1" r:id="rId1"/></sheets></workbook>')
            z.writestr('xl/_rels/workbook.xml.rels',f'<Relationships xmlns="{PKG}"><Relationship Id="rId1" Type="{REL}/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="{REL}/styles" Target="styles.xml"/></Relationships>')
            z.writestr('xl/styles.xml',styles)
            z.writestr('xl/worksheets/sheet1.xml',sheet)
            z.writestr('xl/worksheets/_rels/sheet1.xml.rels',f'<Relationships xmlns="{PKG}"><Relationship Id="rId1" Type="{REL}/hyperlink" Target="{quote(name,safe="")}" TargetMode="External"/></Relationships>')
    except FileExistsError:
        # Re-link on repeated export only if both the target and every index row match.
        from zipfile import BadZipFile
        try:
            with ZipFile(path) as old:
                target=old.getinfo('xl/worksheets/_rels/sheet1.xml.rels')
                tab=old.getinfo('xl/worksheets/sheet1.xml')
                return (target.file_size<4096 and tab.file_size==len(sheet.encode())
                    and f'Target="{quote(name,safe="")}"'.encode() in old.read(target)
                    and old.read(tab)==sheet.encode())
        except (OSError,BadZipFile,KeyError):
            return False
    return True

"""Bounded file inspection and explicit mappings to the existing import contract."""
import base64
import csv
import hashlib
import io
import unicodedata
from difflib import SequenceMatcher
from pathlib import PurePath
from typing import Literal
from zipfile import ZipFile

from fastapi import HTTPException
from openpyxl import load_workbook
from pydantic import Field

from . import core as c, schemas as m
from .legacy.contracts import TABLES

LIMIT = 10 * 1024 * 1024
EXPANDED_LIMIT = 50 * 1024 * 1024
Table = Literal['service_orders', 'service_order_lines', 'rate_cards', 'wms_operations', 'fee_charges']
TABLE_LABELS = {
    'service_orders': '服务申请', 'service_order_lines': '申请明细',
    'rate_cards': '报价费率', 'wms_operations': '仓库履约', 'fee_charges': '费用明细',
}
ALIASES = {
    'charge_id': ('费用编号', '费用单号', '收费编号'),
    'sho_id': ('申请编号', '申请单号', '服务申请编号', '申请单号 ID'),
    'operation_id': ('作业编号', '作业单号', '履约编号'),
    'fee_qty': ('收费件数', '计费数量', '计费件数', '收费数量', '件数', '数量'),
    'sku_qty': ('商品数量', 'SKU数量', '件数', '数量'),
    'completed_qty': ('实际完成件数', '完成数量', '完工件数', '履约数量', '件数', '数量'),
    'unit_price': ('单价', '计费单价', '费用单价', '报价单价'),
    'amount_ex_tax': ('不含税金额', '未税金额', '净额', '费用净额'),
    'charge_date': ('费用日期', '计费日', '收费日期'),
    'currency': ('币种', '货币'), 'unit': ('单位', '计费单位'),
    'warehouse_id': ('库房编号', '仓库编号', '仓库'),
    'organization_id': ('组织编号', '组织'),
    'fee_type_code': ('费项编码', '费用类型', '收费项目编码'),
    'effective_from': ('有效期起', '生效日期', '生效日'),
    'effective_to': ('有效期止', '失效日期', '截止日期'),
    'completed_at': ('完工时间', '完成时间', '履约时间'),
    'requested_at': ('申请时间', '创建申请时间'),
    'is_invoiced': ('是否开票', '是否已开票'),
    'line_id': ('明细编号', '申请明细编号'), 'rate_id': ('费率编号', '报价编号'),
    'fee_description': ('费用说明',), 'status': ('状态', '作业状态', '申请状态'),
    'note': ('备注', '说明'), 'sku': ('商品编码', '货品编码'),
}


class File(m.Strict):
    filename: str = Field(min_length=1, max_length=160)
    content_base64: str = Field(max_length=14 * 1024 * 1024)


class ColumnMap(m.Strict):
    index: int = Field(ge=1, le=40)
    field: str = Field(min_length=1, max_length=64)


class SheetMap(m.Strict):
    file: str = Field(min_length=1, max_length=160)
    sheet: str = Field(min_length=1, max_length=160)
    table: Table
    columns: list[ColumnMap] = Field(default_factory=list, max_length=40)


class Inspection(m.Strict):
    files: list[File] = Field(min_length=1, max_length=5)


def decode(files):
    names = set()
    result = []
    total = 0
    for file in files:
        name = file.filename
        if '/' in name or '\\' in name:
            c.fail('BASENAME_REQUIRED', 422)
        if name.casefold() in names:
            c.fail('DUPLICATE_IMPORT_FILENAME', 422)
        names.add(name.casefold())
        try:
            content = base64.b64decode(file.content_base64, validate=True)
        except (ValueError, TypeError):
            c.fail('INVALID_FILE_ENCODING', 422)
        total += len(content)
        if total > LIMIT:
            c.fail('IMPORT_TOO_LARGE', 413)
        result.append((name, content))
    return result


def parse(files):
    parsed, issues = {}, []
    expanded = 0
    count = 0
    for name, content in files:
        parsed[name] = {}
        suffix = PurePath(name).suffix.lower()
        try:
            if suffix == '.csv':
                reader = csv.reader(io.StringIO(content.decode('utf-8-sig')), strict=True)
                table = []
                for row in reader:
                    if len(table) >= 6001 or len(row) > 40:
                        c.fail('IMPORT_ROW_OR_COLUMN_LIMIT', 413)
                    table.append(row)
                parsed[name] = {PurePath(name).stem: table}
            elif suffix == '.xlsx':
                with ZipFile(io.BytesIO(content)) as archive:
                    expanded += sum(member.file_size for member in archive.infolist())
                if expanded > EXPANDED_LIMIT:
                    c.fail('IMPORT_WORKBOOK_EXPANDED_LIMIT', 413)
                book = load_workbook(io.BytesIO(content), read_only=True, data_only=False)
                try:
                    if len(book.worksheets) > len(TABLES):
                        c.fail('IMPORT_SHEET_LIMIT', 422)
                    for sheet in book.worksheets:
                        if (sheet.max_row or 0) > 6001 or (sheet.max_column or 0) > 40:
                            c.fail('IMPORT_ROW_OR_COLUMN_LIMIT', 413)
                        table = []
                        for row in sheet.values:
                            if len(table) >= 6001 or len(row) > 40:
                                c.fail('IMPORT_ROW_OR_COLUMN_LIMIT', 413)
                            table.append(row)
                        parsed[name][sheet.title] = table
                finally:
                    book.close()
            else:
                raise ValueError()
        except HTTPException:
            raise
        except Exception:
            parsed[name] = {}
            issues.append(dict(file=name, sheet='', row=0, column='file', message='CANNOT_PARSE_IMPORT_FILE'))
        count += sum(len(rows) for rows in parsed[name].values())
        if count > 6000 + 5:
            c.fail('IMPORT_ROW_LIMIT', 413)
    return parsed, issues


def header(value):
    return '' if value is None else str(value).strip()


def normalized(text):
    return ''.join(ch for ch in unicodedata.normalize('NFKC', text).casefold() if ch.isalnum())


def suggestions(original, fields):
    key = normalized(original)
    if not key or len(key) > 160:
        return []
    scored = []
    for field in fields:
        aliases = [normalized(item) for item in (field, *ALIASES.get(field, ()))]
        score = max(SequenceMatcher(None, key, alias).ratio() for alias in aliases)
        if score >= .78:
            scored.append((score, field))
    return [field for _, field in sorted(scored, key=lambda item: (-item[0], item[1]))[:3]]


def inspect(files):
    parsed, issues = parse(files)
    descriptions = []
    for file, sheets in parsed.items():
        for sheet, rows in sheets.items():
            table = sheet if sheet in TABLES else None
            types = [key for key, title in TABLE_LABELS.items() if normalized(title) == normalized(sheet)]
            # Suggestions are confined to header strings and known field names. Cell values stay server-side.
            columns = []
            for index, value in enumerate(rows[0] if rows else (), 1):
                value = header(value)
                columns.append({'index': index, 'label': value[:160], 'suggestions': {
                    kind: suggestions(value, model.model_fields) for kind, (model, _) in TABLES.items()
                }})
            descriptions.append({'file': file, 'sheet': sheet, 'table': table,
                                 'suggested_table': types[0] if len(types) == 1 else None, 'columns': columns})
    tables = [{'id': kind, 'label': TABLE_LABELS[kind], 'fields': list(model.model_fields),
               'field_labels': {f: ALIASES[f][0] for f in model.model_fields if f in ALIASES},
               'required': [field for field, props in model.model_fields.items() if props.is_required()]}
              for kind, (model, _) in TABLES.items()]
    return {'sheets': descriptions, 'tables': tables, 'errors': issues, 'suggestion_source': 'LOCAL_HEADER_SIMILARITY'}


def prepare(files, parsed, mappings):
    changes = {}
    originals = {(file, sheet) for file, sheets in parsed.items() for sheet in sheets}
    for mapping in mappings:
        key = (mapping.file, mapping.sheet)
        if key not in originals or key in changes:
            c.fail('INVALID_IMPORT_MAPPING', 422)
        changes[key] = mapping

    prepared, issues, provenance = {}, [], []
    tables = set()
    hashes = {name: hashlib.sha256(content).hexdigest() for name, content in files}
    for file, sheets in parsed.items():
        prepared[file] = []
        for sheet, rows in sheets.items():
            change = changes.get((file, sheet))
            if sheet in TABLES and change and change.table != sheet:
                c.fail('INVALID_IMPORT_MAPPING', 422)
            kind = change.table if change else sheet
            if kind in tables:
                issues.append(dict(file=file, sheet=sheet, row=1, column='sheet', message='DUPLICATE_IMPORT_TABLE'))
                continue
            tables.add(kind)
            effective = rows
            if change:
                fields = TABLES[kind][0].model_fields
                names = [header(x) for x in rows[0]] if rows else []
                chosen = {}
                for entry in change.columns:
                    if entry.index > len(names) or entry.index in chosen or entry.field not in fields:
                        c.fail('INVALID_IMPORT_MAPPING', 422)
                    original = names[entry.index - 1]
                    if original in fields and entry.field != original:
                        c.fail('INVALID_IMPORT_MAPPING', 422)
                    chosen[entry.index] = entry.field
                mapped = [chosen.get(i, name) for i, name in enumerate(names, 1)]
                if len(set(mapped)) != len(mapped):
                    c.fail('DUPLICATE_IMPORT_FIELD_MAPPING', 422)
                if rows:
                    effective = [mapped, *rows[1:]]
                if sheet != kind or chosen:
                    provenance.append({'file': file, 'sheet': sheet, 'table': kind, 'sha256': hashes[file],
                                       'columns': [{'index': index, 'source_header': names[index - 1],
                                                    'field': field} for index, field in sorted(chosen.items())]})
            prepared[file].append((sheet, kind, effective))
    return prepared, issues, provenance

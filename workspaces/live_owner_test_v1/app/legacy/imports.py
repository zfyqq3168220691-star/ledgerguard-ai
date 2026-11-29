"""Parse first, collect every error, commit only complete validated datasets."""
import csv
import hashlib
import io
from datetime import date, datetime

from openpyxl import load_workbook
from pydantic import ValidationError

from app.legacy.contracts import TABLES

MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS = 20000


def validate_files(files, scope, *, prepared=None):
    data = {kind: [] for kind in TABLES}
    errors, warnings, manifest = [], [], []
    present = set()

    def issue(target, filename, sheet, row, column, message):
        target.append(dict(file=filename, sheet=sheet, row=row, column=column, message=message))

    for filename, content in files:
        filename = filename.replace("\\", "/").split("/")[-1]
        digest = hashlib.sha256(content).hexdigest()
        manifest.append(dict(filename=filename, sha256=digest, size=len(content)))
        try:
            if len(content) > MAX_BYTES:
                raise ValueError("File exceeds 10 MiB")
            sheets = {}
            if prepared is not None:
                sheets = prepared[filename]
            elif filename.lower().endswith(".csv"):
                kind = filename[:-4]
                rows = list(csv.reader(io.StringIO(content.decode("utf-8-sig")), strict=True))
                sheets[kind] = rows
            elif filename.lower().endswith(".xlsx"):
                # Refuse decompression bombs before handing archive to openpyxl.
                from zipfile import ZipFile
                with ZipFile(io.BytesIO(content)) as archive:
                    if sum(x.file_size for x in archive.infolist()) > 50 * 1024 * 1024:
                        raise ValueError("Expanded workbook exceeds 50 MiB")
                book = load_workbook(io.BytesIO(content), read_only=True, data_only=False)
                try:
                    for sheet in book:
                        if sheet.max_row and sheet.max_row > MAX_ROWS + 1:
                            raise ValueError("Sheet exceeds row limit")
                        sheets[sheet.title] = list(sheet.values)
                finally:
                    book.close()
            else:
                raise ValueError("Only UTF-8 CSV and XLSX are supported")
            source_tables = sheets if prepared is not None else [(kind, kind, rows) for kind, rows in sheets.items()]
            for source_sheet, kind, rows in source_tables:
                if kind not in TABLES:
                    issue(errors, filename, source_sheet, 1, "sheet", "Unknown table name")
                    continue
                model, key = TABLES[kind]
                present.add(kind)
                if not rows:
                    issue(errors, filename, source_sheet, 1, "header", "Missing header")
                    continue
                header = [str(x).strip() if x is not None else "" for x in rows[0]]
                if len(header) != len(set(header)) or any(x not in model.model_fields for x in header):
                    issue(errors, filename, source_sheet, 1, "header", "Duplicate or unknown column")
                    continue
                for name, field in model.model_fields.items():
                    if field.is_required() and name not in header:
                        issue(errors, filename, source_sheet, 1, name, "Missing required column")
                if len(rows) > MAX_ROWS + 1:
                    raise ValueError("Sheet exceeds row limit")
                for index, values in enumerate(rows[1:], 2):
                    if all(x is None or x == "" for x in values):
                        continue
                    if len(values) != len(header):
                        issue(errors, filename, source_sheet, index, "row", "Column count differs from header")
                        continue
                    raw = {}
                    for column, value in zip(header, values):
                        if value is None or value == "":
                            continue
                        if isinstance(value, (date, datetime)):
                            value = value.isoformat()
                        # Excel cells are represented as decimal text before Pydantic parsing.
                        raw[column] = str(value) if not isinstance(value, bool) else value
                    try:
                        row = model.model_validate(raw).model_dump(mode="json")
                    except ValidationError as exc:
                        for error in exc.errors():
                            issue(errors, filename, source_sheet, index, ".".join(map(str, error["loc"])), error["msg"])
                        continue
                    if "organization_id" in row and any(row[k] != scope[k] for k in ("organization_id", "warehouse_id")):
                        issue(errors, filename, source_sheet, index, "organization_id/warehouse_id", "Outside task scope")
                    row["source_ref"] = dict(file=filename, sheet=source_sheet, row=index, sha256=digest,
                                             source_type=kind, source_record_id=row[key])
                    data[kind].append(row)
        except Exception as exc:
            issue(errors, filename, "", 0, "file", f"Cannot parse: {exc}")
    for kind, rows in data.items():
        key = TABLES[kind][1]
        seen = set()
        if kind not in present:
            issue(errors, "", kind, 0, "table", "Required table is missing")
        elif kind == "fee_charges" and not rows:
            issue(errors, "", kind, 0, "table", "At least one valid fee charge is required")
        for row in rows:
            ref = row["source_ref"]
            if row[key] in seen:
                issue(errors, ref["file"], kind, ref["row"], key, f"Duplicate ID: {row[key]}")
            seen.add(row[key])
    orders = {x["sho_id"]: x for x in data["service_orders"]}
    operations = {x["operation_id"] for x in data["wms_operations"]}
    for kind in ("service_order_lines", "wms_operations", "fee_charges"):
        for row in data[kind]:
            ref = row["source_ref"]
            if row.get("sho_id") not in orders:
                # Missing business evidence is a valid audit scenario, not an excuse to drop a charge.
                target = errors if kind == "service_order_lines" else warnings
                issue(target, ref["file"], kind, ref["row"], "sho_id", "Unresolved SHO; retained for evidence review")
            if kind == "fee_charges" and row.get("operation_id") not in operations:
                issue(warnings, ref["file"], kind, ref["row"], "operation_id", "No exact operation; audit will require evidence")
    return dict(data=data, errors=errors, warnings=warnings, files=manifest,
                counts={k: len(v) for k, v in data.items()})

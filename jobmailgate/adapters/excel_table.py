"""Excel reads, independent of Google Sheets."""

import hashlib
from typing import Any

from openpyxl import load_workbook

from jobmailgate import config


def fingerprint() -> str:
    return hashlib.sha256(config.WORKBOOK.read_bytes()).hexdigest()


def rows() -> list[dict[str, Any]]:
    wb = load_workbook(config.WORKBOOK, read_only=True, data_only=True)
    try:
        sheet = wb.worksheets[0]
        headers = [str(x or "").strip().casefold() for x in next(sheet.values)[:4]]
        if headers[:2] != ["firma", "naslov oglasa ili rola"]:
            raise ValueError(
                "First sheet must start with Firma and Naslov oglasa ili rola columns."
            )
        result = []
        for n, row in enumerate(sheet.iter_rows(min_row=2, values_only=True), 2):
            company, title, url, status = (list(row[:4]) + [None] * 4)[:4]
            if company and title:
                result.append(
                    {
                        "row": n,
                        "company": str(company).strip(),
                        "title": str(title).strip(),
                        "url": str(url or "").strip(),
                        "status": str(status or "").strip(),
                    }
                )
        return result
    finally:
        wb.close()


def application_history(job_id: str) -> list[dict[str, Any]]:
    wb = load_workbook(config.WORKBOOK, read_only=True, data_only=True)
    try:
        result = []
        for sheet in wb.worksheets:
            if sheet.title != "Prijave" and not (
                sheet.title.startswith("Faza ") and sheet.title[5:].isdigit()
            ):
                continue
            rows = sheet.iter_rows(values_only=True)
            headers = list(next(rows, []))
            if len(headers) < 2 or headers[:2] != ["ID prijave", "ID oglasa"]:
                raise ValueError(f"Incompatible managed sheet {sheet.title}.")
            for row in rows:
                if len(row) >= 2 and row[1] == job_id:
                    result.append({"sheet": sheet.title, "values": dict(zip(headers, row))})
        return result
    finally:
        wb.close()

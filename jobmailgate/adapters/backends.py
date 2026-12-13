"""Select a backend without exposing Google request representations to Excel."""

from typing import Any, cast

from jobmailgate import config
from jobmailgate.adapters.sheets import status_data
from jobmailgate.domain.ports import Baseline, TableBackend
from jobmailgate.domain.records import (
    ActiveCatalogRow,
    CatalogRow,
    HistoryRow,
    ProposalInput,
    WriteOutcome,
)

Document = dict[str, Any]


class SheetsBackend:
    def read_catalog(self) -> list[CatalogRow]:
        from jobmailgate import sheets

        return cast(list[CatalogRow], sheets.rows())

    def read_history(self, job_id: str) -> list[HistoryRow]:
        from jobmailgate import sheets

        return cast(list[HistoryRow], sheets.application_history(job_id))

    def fingerprint(self) -> str:
        from jobmailgate import sheets

        return sheets.digest(sheets.snapshot())

    def prepare(self, job: ActiveCatalogRow, proposal: ProposalInput, run_id: str = "") -> Baseline:
        from jobmailgate import runs, sheets

        from . import sheets_writer

        client = sheets.service()
        if sheets_writer.status_only(proposal):
            from jobmailgate.application.catalog import CATALOG
            from jobmailgate.application.discovery import repository

            if not run_id or repository.document(run_id) is None:
                try:
                    # Standalone creation has just read a fresh unique catalog.
                    # A run-scoped job may come from an earlier catalog snapshot.
                    if run_id or CATALOG.get() is not None:
                        located = sheets_writer.locate(sheets.catalog_data(client), job)
                        if located["row"] != job["row"]:
                            raise ValueError("Status target moved.")
                    target = status_data(job["row"], client)
                    current = cast(ActiveCatalogRow, sheets_writer.locate(target, job))
                except ValueError:
                    pass
                else:
                    baseline = self.relevant(current, proposal, target)
                    sheets.prepare(target, current, proposal, status_cell_only=True)
                    return {**baseline, "status_row": current["row"]}
        data = runs.document(run_id, client) if run_id else sheets.working_data(client)
        job = cast(ActiveCatalogRow, sheets_writer.locate(data, job))
        baseline = self.relevant(job, proposal, data)
        if not run_id:
            sheets.target_presentation(data, [(job, proposal)], client)
        sheets.prepare(data, job, proposal)
        return baseline

    def prepare_status(
        self, document: Document, job: ActiveCatalogRow, proposal: ProposalInput
    ) -> tuple[str, Baseline]:
        from jobmailgate import sheets
        from jobmailgate.adapters import sheets_writer

        current = cast(ActiveCatalogRow, sheets_writer.locate(document, job))
        baseline = self.relevant(current, proposal, document)
        sheets.prepare(document, current, proposal)
        return current["status"], {**baseline, "status_row": current["row"]}

    def locate(self, document: Document, job: Document) -> Document:
        from . import sheets_writer

        return sheets_writer.locate(document, job)

    def relevant(
        self, job: ActiveCatalogRow, proposal: ProposalInput, document: Baseline | None = None
    ) -> Baseline:
        from jobmailgate import sheets

        from . import sheets_writer

        return sheets_writer.relevant(
            document if document is not None else sheets.working_data(), job, proposal
        )

    def apply(self, proposal_ids: list[str]) -> list[WriteOutcome]:
        from jobmailgate import sheets

        from . import sheets_writer

        with sheets.write_lock():
            return cast(list[WriteOutcome], sheets_writer.apply_sheets(proposal_ids))

    def recover(self) -> None:
        from jobmailgate import sheets

        from . import sheets_writer

        with sheets.write_lock():
            sheets_writer.recover(sheets.service())


class ExcelBackend:
    def prepare(self, job: ActiveCatalogRow, proposal: ProposalInput, run_id: str = "") -> Baseline:
        return self.relevant(job, proposal)

    def read_catalog(self) -> list[CatalogRow]:
        from . import excel_table

        return cast(list[CatalogRow], excel_table.rows())

    def read_history(self, job_id: str) -> list[HistoryRow]:
        from . import excel_table

        return cast(list[HistoryRow], excel_table.application_history(job_id))

    def fingerprint(self) -> str:
        from . import excel_table

        return excel_table.fingerprint()

    def relevant(
        self, job: ActiveCatalogRow, proposal: ProposalInput, document: Baseline | None = None
    ) -> Baseline:
        from . import excel_writer

        return excel_writer.excel_relevant(job, proposal)

    def apply(self, proposal_ids: list[str]) -> list[WriteOutcome]:
        from . import excel_writer

        return cast(list[WriteOutcome], excel_writer.apply_excel(proposal_ids))

    def recover(self) -> None:
        from filelock import FileLock

        from . import excel_writer

        config.STATE.mkdir(parents=True, exist_ok=True)
        with FileLock(str(config.STATE / "excel-write.lock"), timeout=30):
            excel_writer.recover_excel()


def backend() -> TableBackend:
    from jobmailgate.runtime import CURRENT

    app = CURRENT.get()
    if app is not None and app.settings.backend == config.BACKEND:
        return app.table
    return SheetsBackend() if config.BACKEND == "sheets" else ExcelBackend()

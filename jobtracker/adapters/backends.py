"""Select a backend without exposing Google request representations to Excel."""

from jobtracker import config
from jobtracker.domain.ports import Document, TableBackend


class SheetsBackend:
    def read_catalog(self) -> list[Document]:
        from jobtracker import sheets

        return sheets.rows()

    def read_history(self, job_id: str) -> list[Document]:
        from jobtracker import sheets

        return sheets.application_history(job_id)

    def fingerprint(self) -> str:
        from jobtracker import sheets

        return sheets.digest(sheets.snapshot())

    def prepare(self, job: Document, proposal: Document, run_id: str = "") -> Document:
        from jobtracker import runs, sheets

        from . import sheets_writer

        client = sheets.service()
        data = runs.document(run_id, client) if run_id else sheets.working_data(client)
        job = sheets_writer.locate(data, job)
        baseline = self.relevant(job, proposal, data)
        if not run_id:
            sheets.target_presentation(data, [(job, proposal)], client)
        sheets.prepare(data, job, proposal)
        return baseline

    def locate(self, document: Document, job: Document) -> Document:
        from . import sheets_writer

        return sheets_writer.locate(document, job)

    def relevant(
        self, job: Document, proposal: Document, document: Document | None = None
    ) -> Document:
        from jobtracker import sheets

        from . import sheets_writer

        return sheets_writer.relevant(
            document if document is not None else sheets.working_data(), job, proposal
        )

    def apply(self, proposal_ids: list[str]) -> list[Document]:
        from jobtracker import sheets

        from . import sheets_writer

        with sheets.write_lock():
            return sheets_writer.apply_sheets(proposal_ids)

    def recover(self) -> None:
        from jobtracker import sheets

        from . import sheets_writer

        with sheets.write_lock():
            sheets_writer.recover(sheets.service())


class ExcelBackend:
    def prepare(self, job: Document, proposal: Document, run_id: str = "") -> Document:
        return self.relevant(job, proposal)

    def read_catalog(self) -> list[Document]:
        from . import excel_table

        return excel_table.rows()

    def read_history(self, job_id: str) -> list[Document]:
        from . import excel_table

        return excel_table.application_history(job_id)

    def fingerprint(self) -> str:
        from . import excel_table

        return excel_table.fingerprint()

    def relevant(
        self, job: Document, proposal: Document, document: Document | None = None
    ) -> Document:
        from . import excel_writer

        return excel_writer.excel_relevant(job, proposal)

    def apply(self, proposal_ids: list[str]) -> list[Document]:
        from . import excel_writer

        return excel_writer.apply_excel(proposal_ids)

    def recover(self) -> None:
        from filelock import FileLock

        from . import excel_writer

        config.STATE.mkdir(parents=True, exist_ok=True)
        with FileLock(str(config.STATE / "excel-write.lock"), timeout=30):
            excel_writer.recover_excel()


def backend() -> TableBackend:
    from jobtracker.runtime import CURRENT

    app = CURRENT.get()
    if app is not None and app.settings.backend == config.BACKEND:
        return app.table
    return SheetsBackend() if config.BACKEND == "sheets" else ExcelBackend()

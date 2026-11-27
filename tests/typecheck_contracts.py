"""Compile-time contracts for catalog and analysis data; checked with mypy."""

from typing import assert_type

from jobmailgate.application import catalog, evidence, proposals
from jobmailgate.domain.records import (
    ActiveCatalogRow,
    AnalysisFactsInput,
    CatalogRow,
    HistoryRow,
    InactiveCatalogRow,
    ProposalInput,
)


def catalog_and_evidence_contracts(proposal: ProposalInput, history: list[HistoryRow]) -> None:
    assert_type(catalog.rows(), list[CatalogRow])
    active, inactive = catalog.refresh()
    assert_type(active, list[ActiveCatalogRow])
    assert_type(inactive, list[InactiveCatalogRow])
    assert_type(catalog.job("job"), ActiveCatalogRow)
    assert_type(proposals.validate("job", proposal), ActiveCatalogRow)
    assert_type(evidence.validate("job", ["message"], "{}", history), AnalysisFactsInput)

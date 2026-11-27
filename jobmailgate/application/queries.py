from typing import Any

from jobmailgate import workbook


def list_jobs(
    companies: Any = None,
    status: Any = None,
    title: str = "",
    offset: int = 0,
    limit: int = 50,
    include_urls: bool = False,
    include_inactive: bool = False,
) -> dict[str, Any]:
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise ValueError("offset must be a nonnegative integer")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    if companies is not None and (
        not isinstance(companies, list)
        or not 1 <= len(companies) <= 100
        or any(not isinstance(company, str) or not company.strip() for company in companies)
    ):
        raise ValueError("companies must be a nonempty list of up to 100 company names")
    if status is not None and not isinstance(status, str):
        raise ValueError("status must be a string or null")
    if (
        not isinstance(title, str)
        or not isinstance(include_urls, bool)
        or not isinstance(include_inactive, bool)
    ):
        raise ValueError("Invalid title or inclusion flags")
    company_names = (
        {workbook.norm(company) for company in companies} if companies is not None else None
    )
    normalized_title = workbook.norm(title)

    def matches(job: Any) -> Any:
        return (company_names is None or workbook.norm(job["company"]) in company_names) and (
            not normalized_title or normalized_title in workbook.norm(job["title"])
        )

    jobs, inactive = workbook.refresh()
    selected = [
        job
        for job in jobs
        if matches(job)
        and (status is None or workbook.norm(job["status"]) == workbook.norm(status))
    ]
    inactive = [job for job in inactive if matches(job)]

    def page(entries: Any) -> Any:
        return [
            {key: value for key, value in job.items() if include_urls or key != "url"}
            for job in entries[offset : offset + limit]
        ]

    return {
        "jobs": page(selected),
        "total": len(selected),
        "next_offset": offset + limit if offset + limit < len(selected) else None,
        "inactive_identities": page(inactive) if include_inactive else [],
        "inactive_identities_count": len(inactive),
        "inactive_next_offset": offset + limit
        if include_inactive and offset + limit < len(inactive)
        else None,
    }

"""Existing table conventions shared by both storage adapters."""


def managed_name(name: str) -> bool:
    return name == "Prijave" or (name.startswith("Faza ") and name[5:].isdigit())

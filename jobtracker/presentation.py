from typing import Any, Literal

from .header_search import HEADERS

MessageView = Literal["clean", "full"]


def validate_view(view: Any) -> Any:
    if view not in ("clean", "full"):
        raise ValueError("view must be clean or full")


def message_response(response: Any, view: str = "clean") -> dict[str, Any]:
    validate_view(view)
    if view == "full":
        return {**response, "view": view}
    allowed = {header.casefold() for header in HEADERS}
    messages = []
    for message in response["messages"]:
        compact = {key: value for key, value in message.items() if key not in ("headers", "bodies")}
        compact["headers"] = [
            header
            for header in message.get("headers", [])
            if header.get("name", "").casefold() in allowed
        ]
        if not message.get("clean_body", "").strip() and any(
            body.get("text", "").strip() for body in message.get("bodies", [])
        ):
            compact["original_body_requires_review"] = True
        messages.append(compact)
    return {**response, "messages": messages, "view": view, "original_available": True}

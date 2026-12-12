"""Desktop Picker OAuth; never shares the Gmail token or exposes tokens to MCP."""

import json
import os
import secrets
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httplib2
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_httplib2 import AuthorizedHttp
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

from jobmailgate import config
from jobmailgate.domain.errors import AuthorizationError


def token_path() -> Any:
    return config.AUTH / "sheets-token.json"


def pending_path() -> Any:
    # Separate from the active token: a failed schema check never enables MCP access.
    return config.AUTH / ("sheets-pending-" + config.SPREADSHEET_ID + ".json")


def save_credentials(creds: Any, destination: Any = None) -> Any:
    config.AUTH.mkdir(parents=True, exist_ok=True)
    temporary = config.AUTH / ("sheets-token." + uuid.uuid4().hex + ".tmp")
    try:
        temporary.write_text(creds.to_json(), encoding="utf-8")
        temporary.replace(destination or token_path())
    finally:
        temporary.unlink(missing_ok=True)


def credentials(*, persist_credentials: bool = True) -> Any:
    if not token_path().exists():
        raise AuthorizationError(
            "Sheets authorization required: uv run python -m jobmailgate sheets-auth"
        )
    creds = Credentials.from_authorized_user_file(str(token_path()))  # type: ignore[no-untyped-call]  # Google Credentials has no typed factory.
    if set(creds.scopes or []) != set(config.SHEETS_SCOPES):
        raise AuthorizationError("Sheets token must use only drive.file; run sheets-auth again.")
    if creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            if persist_credentials:
                save_credentials(creds)
        except RefreshError:
            raise AuthorizationError(
                "Sheets authorization revoked or expired; run sheets-auth again."
            ) from None
    if not creds.valid:
        raise AuthorizationError("Sheets authorization invalid; run sheets-auth again.")
    return creds


def api(name: Any, version: Any, creds: Any = None) -> Any:
    return build(
        name,
        version,
        http=AuthorizedHttp(creds or credentials(), http=httplib2.Http(timeout=30)),
        cache_discovery=False,
    )


def validate_selection(picked: Any) -> Any:
    if picked != [config.SPREADSHEET_ID]:
        raise ValueError(
            "Select only the configured Job Search document; another file is not accepted."
        )


def authorize() -> Any:
    from jobmailgate import sheets

    sheets.check_document_id()
    if pending_path().exists():
        creds = Credentials.from_authorized_user_file(str(pending_path()))  # type: ignore[no-untyped-call]  # Google Credentials has no typed factory.
        if set(creds.scopes or []) != set(config.SHEETS_SCOPES):
            raise AuthorizationError("Pending Sheets authorization has unexpected scopes.")
        if creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
                save_credentials(creds, pending_path())
            except RefreshError:
                pending_path().unlink()
                creds = None
        if creds and creds.valid:
            print("Reusing saved document approval; checking setup without another Google consent.")
            complete_setup(creds)
            return
        pending_path().unlink(missing_ok=True)
    secret = Path(
        os.environ.get(
            "GOOGLE_SHEETS_CLIENT_SECRET",
            os.environ.get("GOOGLE_CLIENT_SECRET", str(config.AUTH / "credentials.json")),
        )
    )
    try:
        secret_exists = secret.is_file()
    except OSError:
        secret_exists = False
    if not secret_exists:
        raise ValueError(
            "Set GOOGLE_SHEETS_CLIENT_SECRET to the path of the downloaded OAuth JSON file, not a client-secret value."
        )
    flow = InstalledAppFlow.from_client_secrets_file(
        str(secret), config.SHEETS_SCOPES, autogenerate_code_verifier=True
    )
    callback: dict[str, Any] = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> Any:
            pass  # callback contains an authorization code

        def do_GET(self) -> Any:
            params = parse_qs(urlsplit(self.path).query)
            expected_host = f"127.0.0.1:{getattr(self.server, 'server_port')}"
            if (
                self.headers.get("Host") != expected_host
                or urlsplit(self.path).path != "/"
                or not secrets.compare_digest(params.get("state", [""])[0], callback["state"])
            ):
                self.send_error(400)
                return
            callback["params"] = params
            callback["url"] = "https://" + expected_host + self.path
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(b"Selection received. Return to the terminal for validation results.")

    class CallbackServer(HTTPServer):
        allow_reuse_address = False

    with CallbackServer(("127.0.0.1", 0), Handler) as server:
        flow.redirect_uri = f"http://127.0.0.1:{server.server_port}/"
        url, state = flow.authorization_url(
            access_type="offline",
            prompt="consent",
            trigger_onepick="true",
            include_granted_scopes="false",
            allow_multiple="false",
            mimetypes="application/vnd.google-apps.spreadsheet",
            file_ids=config.SPREADSHEET_ID,
        )
        callback["state"] = state
        print("Opening Google Picker. Select the configured Job Search document.")
        print("If the browser does not open, visit: " + url)
        webbrowser.open(url)
        deadline = time.monotonic() + 300
        server.timeout = 1
        while "params" not in callback and time.monotonic() < deadline:
            server.handle_request()
    if "params" not in callback:
        raise AuthorizationError("Sheets authorization timed out. Run sheets-auth again.")
    params = callback["params"]
    if "error" in params:
        code = params["error"][0]
        known = {
            "access_denied",
            "invalid_request",
            "invalid_scope",
            "unauthorized_client",
            "disallowed_useragent",
        }
        raise AuthorizationError(
            "Sheets authorization failed: "
            + (code if code in known else "cancelled or denied")
            + "."
        )
    validate_selection(params.get("picked_file_ids", [""])[0].split(","))
    flow.fetch_token(authorization_response=callback["url"], timeout=30)
    creds = flow.credentials
    if set(creds.granted_scopes or creds.scopes or []) != set(config.SHEETS_SCOPES):
        raise ValueError(
            "Unexpected OAuth scopes. A separate drive.file-only authorization is required."
        )
    save_credentials(creds, pending_path())
    complete_setup(creds)


def complete_setup(creds: Any) -> Any:
    from jobmailgate import sheets

    drive = api("drive", "v3", creds)
    info = sheets.execute(
        drive.files().get(
            fileId=config.SPREADSHEET_ID,
            fields="id,mimeType,capabilities(canEdit)",
            supportsAllDrives=True,
        )
    )
    if info.get("mimeType") != "application/vnd.google-apps.spreadsheet" or not info.get(
        "capabilities", {}
    ).get("canEdit"):
        raise ValueError("The configured document must be a native Google Sheet with edit access.")
    data = sheets.fetch(api("sheets", "v4", creds))
    layout = [
        {
            "sheet_id": s["properties"]["sheetId"],
            "title": s["properties"]["title"],
            "headers": [sheets.value(sheets.cell_map(s).get((0, c), {})) for c in range(8)],
        }
        for s in data.get("sheets", [])
    ]
    config.STATE.mkdir(parents=True, exist_ok=True)
    (config.STATE / "sheets-setup.json").write_text(
        json.dumps(layout, ensure_ascii=False), encoding="utf-8"
    )
    # Reauthorization must preserve the pinned sheet identity, including after a rename.
    binding = sheets.binding() if sheets.binding_path().exists() else sheets.discover_binding(data)
    sheets.validate_document(data, binding)
    # Persist only after both the selected identity and the actual structure have passed.
    with sheets.write_lock():
        sheets.save_binding(binding)
        save_credentials(creds)
        pending_path().unlink(missing_ok=True)
    print("Sheets authorization succeeded. Document structure validated; no cells were changed.")

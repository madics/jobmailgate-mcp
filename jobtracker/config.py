import os
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_settings_path = ROOT / 'job-status.json'
_settings = json.loads(_settings_path.read_text(encoding='utf-8')) if _settings_path.exists() else {}
BACKEND = os.environ.get('JOB_STATUS_BACKEND', _settings.get('backend', 'xlsx'))
if BACKEND not in ('xlsx', 'sheets'):
    raise ValueError('JOB_STATUS_BACKEND must be xlsx or sheets.')
SPREADSHEET_ID = os.environ.get('JOB_STATUS_SPREADSHEET_ID', _settings.get('spreadsheet_id', ''))
WORKBOOK = Path(os.environ.get('JOB_STATUS_WORKBOOK', Path.cwd() / '1- Job search.xlsx')).expanduser().resolve()
def workspace_id(backend, workbook, spreadsheet_id):
    identity = 'sheets:' + spreadsheet_id if backend == 'sheets' else str(workbook).casefold()
    return hashlib.sha256(identity.encode('utf-8')).hexdigest()[:16]
_workspace_id = workspace_id(BACKEND, WORKBOOK, SPREADSHEET_ID)
# Keep the existing local data directory across the project rename so saved
# authorizations, application history and review journals remain available.
STATE = Path(os.environ.get('JOB_STATUS_STATE', Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'job-status-mcp' / _workspace_id)).expanduser().resolve()
AUTH = Path(os.environ.get('JOB_STATUS_AUTH', Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'job-status-mcp' / 'auth')).expanduser().resolve()
LOG = Path(os.environ.get('JOB_STATUS_LOG', ROOT / '.job-status')).expanduser().resolve()
START_DATE = os.environ.get('JOB_STATUS_START_DATE', '')
SCOPES = ['https://www.googleapis.com/auth/gmail.readonly']
SHEETS_SCOPES = ['https://www.googleapis.com/auth/drive.file']

import argparse
from . import gmail

parser = argparse.ArgumentParser()
parser.add_argument('command', choices=['auth', 'sheets-auth', 'sheets-check', 'sheets-verify', 'review'])
args = parser.parse_args()
if args.command == 'auth':
    gmail.service(interactive=True)
    print('Authorization succeeded.')
elif args.command == 'sheets-auth':
    from . import sheets_auth
    sheets_auth.authorize()
elif args.command == 'sheets-check':
    from . import sheets
    data = sheets.snapshot()
    main = sheets.main_sheet(data)
    print(f"Document validated: {data['spreadsheetId']}; job sheet ID: {main['properties']['sheetId']}; jobs: {len(sheets.rows(data))}. No cells changed.")
elif args.command == 'sheets-verify':
    from . import sheets_verify
    sheets_verify.run()
else:
    from . import ui
    ui.run()

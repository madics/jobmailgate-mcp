"""Run the user-approved pilot against the configured workbook."""
import json
from jobtracker import gmail, workbook

ROWS = {2, 4, 5, 61, 63, 123, 251, 270, 277, 23, 344, 95, 361, 230, 365}
EXPECTED = {2:'Argo 34', 4:'Adaptify SEO', 5:'Alpaca', 61:'BlueCat', 63:'Nutanix',
            123:'AutoUncle', 251:'Sparengine', 270:'Dobby', 277:'Beeglantee',
            23:'Huspy', 344:'Huspy', 95:'Bending Spoons', 361:'Bending Spoons',
            230:'FunnelFox', 365:'FunnelFox'}
EXPECTED_TITLES = {2:'Full Stack AI Engineer', 4:'Software Engineer', 5:'Software Engineer - Market Data',
                   61:'Software Developer', 63:'AI Agent Engineer', 123:'Senior Product Manager',
                   251:'AI / Document Intelligence Engineer', 270:'AI Engineer', 277:'AI Engineer',
                   23:'Backend Software Engineer', 344:'Backend Software Engineer',
                   95:'Graduate Software Engineer', 361:'Graduate Software Engineer',
                   230:'Fullstack Engineer', 365:'Fullstack Engineer'}

def main():
    jobs = [j for j in workbook.refresh()[0] if j['row'] in ROWS]
    if len(jobs) != len(ROWS):
        raise RuntimeError('Pilot rows do not match the workbook; review the test plan again.')
    if any(job['company'] != EXPECTED[job['row']] or job['title'] != EXPECTED_TITLES[job['row']] for job in jobs):
        raise RuntimeError('Pilot companies or roles have changed; review the test plan again.')
    for job in jobs:
        try:
            result = gmail.search(job['id'])
            summary = {key: value for key, value in result.items() if key not in ('candidates', 'next_offset')}
            print(json.dumps({'row': job['row'], 'company': job['company'], **summary}, ensure_ascii=False), flush=True)
        except Exception as exc:
            print(json.dumps({'row': job['row'], 'company': job['company'], 'error': type(exc).__name__, 'detail': str(exc)[:500]}, ensure_ascii=False), flush=True)

if __name__ == '__main__':
    main()

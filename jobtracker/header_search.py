"""Header-only Gmail discovery. Functions in this module never read message bodies."""
import re
from datetime import date, datetime, timezone
from email.utils import getaddresses
from . import matching

HEADERS = ['From', 'To', 'Cc', 'Subject', 'Date', 'Message-ID', 'In-Reply-To', 'References']


def _phrase(value):
    # Gmail query syntax cannot be supplied by the agent or by workbook text.
    return re.sub(r'\s+', ' ', re.sub(r'[^\w\s.\-]', ' ', value or '', flags=re.UNICODE)).strip()


def queries(job, start_date=''):
    """Build header-scoped Gmail searches from the workbook, never role-only."""
    company = _phrase(job.get('company', ''))
    role = _phrase(job.get('title', ''))
    if len(company) < 3:
        raise ValueError('Company name is too short for scoped header discovery.')
    if start_date:
        date.fromisoformat(start_date)
    suffix = (' after:' + start_date.replace('-', '/') if start_date else '')
    result = []
    if len(role) >= 3:
        result.append(f'subject:"{role}" from:"{company}"{suffix}')
    result += [f'subject:"{company}"{suffix}', f'from:"{company}"{suffix}', f'to:"{company}"{suffix}']
    compact = re.sub(r'[^a-z0-9]', '', company.casefold())
    if len(compact) >= 4 and compact != company.casefold():
        result += [f'from:"{compact}"{suffix}', f'to:"{compact}"{suffix}']
    result += [f'subject:"{identifier}"{suffix}' for identifier in matching.job_identifiers(job.get('url', ''))]
    return list(dict.fromkeys(result))


def metadata(message):
    """Allow-list metadata; ignore Gmail snippet and any accidental body payload."""
    allowed = {name.casefold() for name in HEADERS}
    headers = [{'name': h['name'], 'value': h['value']} for h in message.get('payload', {}).get('headers', [])
               if h.get('name', '').casefold() in allowed and 'value' in h]
    return {'id': message['id'], 'thread_id': message.get('threadId', ''),
            'internal_date': message.get('internalDate'), 'label_ids': message.get('labelIds', []), 'headers': headers}


def classify(job, message, other_jobs=(), approved_threads=()):
    """Rank header-only evidence. A potential match never means proof of relevance."""
    fields = {}
    for header in message.get('headers', []):
        fields.setdefault(header.get('name', '').casefold(), []).append(header.get('value', ''))
    subject = ' '.join(fields.get('subject', []))
    correspondents = ' '.join(sum((fields.get(k, []) for k in ('from', 'to', 'cc')), []))
    company = matching.contains_phrase(subject + ' ' + correspondents, job.get('company', ''))
    # Allow a company like "Argo 34" to match the domain argo34.com.
    compact = re.sub(r'[^a-z0-9]', '', job.get('company', '').casefold())
    addresses = getaddresses([correspondents])
    domains = [address.rsplit('@', 1)[-1].casefold() for _, address in addresses if '@' in address]
    corporate_domain = len(compact) >= 4 and any(
        compact == re.sub(r'[^a-z0-9]', '', domain.split('.')[0]) for domain in domains)
    company = company or corporate_domain
    role = matching.contains_phrase(subject, job.get('title', ''))
    ids = matching.job_identifiers(job.get('url', ''))
    identifier = any(re.search(r'(?<!\d)' + re.escape(value) + r'(?!\d)', subject) for value in ids)
    thread = bool(message.get('thread_id') and message['thread_id'] in approved_threads)
    other_role = False
    same_title_ad = False
    for other in other_jobs:
        if other.get('id') == job.get('id') or matching.normalized(other.get('company', '')) != matching.normalized(job.get('company', '')):
            continue
        other_title = other.get('title', '')
        if matching.normalized(other_title) == matching.normalized(job.get('title', '')):
            same_title_ad = True
        elif len(matching.normalized(other_title)) >= 10 and matching.contains_phrase(subject, other_title):
            other_role = True
    promotional = bool(matching._PROMOTIONAL_SUBJECT.search(subject))
    signals = {'company': company, 'role': role, 'ad_identifier': identifier,
               'approved_thread': thread, 'other_role': other_role,
               'same_title_other_ads': same_title_ad, 'promotional_subject': promotional}
    if promotional:
        verdict = 'ambiguous' if company and re.search(r'\b(?:application|applied|interview|prijav[aeiou])\b', subject, re.I) else 'excluded'
    elif thread or identifier or (company and role):
        verdict = 'ambiguous' if other_role or (same_title_ad and not identifier) else 'matched'
    elif company:
        verdict = 'ambiguous'
    else:
        verdict = 'excluded'
    return verdict, signals


def discover(users_api, job, other_jobs=(), approved_threads=(), start_date=''):
    """Find candidates using metadata only; callers decide how/when to expose them."""
    planned = queries(job, start_date)
    known = set()
    candidates = []
    low_confidence = 0

    def consider(raw, source):
        nonlocal low_confidence
        if raw['id'] in known:
            return
        known.add(raw['id'])
        item = metadata(raw)
        if any(label in item['label_ids'] for label in ('DRAFT', 'SPAM', 'TRASH')):
            return
        if start_date and item.get('internal_date'):
            actual = datetime.fromtimestamp(int(item['internal_date']) / 1000, timezone.utc).date()
            if actual < date.fromisoformat(start_date):
                return
        verdict, signals = classify(job, item, other_jobs, approved_threads)
        if verdict == 'excluded':
            # The query is still scoped to the workbook job. Let the agent decide
            # whether a weak or promotional-looking header is actually relevant.
            low_confidence += 1
            verdict = 'low_confidence'
        candidates.append({'metadata': item, 'classification': verdict, 'signals': signals, 'source': source})

    for query in planned:
        page = None
        while True:
            result = users_api.messages().list(userId='me', q=query, includeSpamTrash=False,
                                               pageToken=page, maxResults=100).execute()
            for msg in result.get('messages', []):
                if msg['id'] in known:
                    continue
                raw = users_api.messages().get(userId='me', id=msg['id'], format='metadata',
                                                metadataHeaders=HEADERS).execute()
                consider(raw, 'header_query')
            page = result.get('nextPageToken')
            if not page:
                break
    for thread_id in approved_threads:
        thread = users_api.threads().get(userId='me', id=thread_id, format='metadata',
                                          metadataHeaders=HEADERS).execute()
        for msg in thread.get('messages', []):
            consider(msg, 'approved_thread')
    candidates.sort(key=lambda item: int(item['metadata'].get('internal_date') or 0))
    return {'candidates': candidates, 'low_confidence_count': low_confidence, 'queries': planned}

"""Conservative, explainable matching of messages to one workbook advertisement.

Classification is a review aid, never a grant of access. No model reads pending
messages; only the local review interface can display their contents.
"""

import html
import re
import unicodedata
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

VERSION = 3


def normalized(value: Any) -> str:
    value = unicodedata.normalize("NFKC", html.unescape(str(value or ""))).casefold()
    return re.sub(r"[^\w]+", " ", value, flags=re.UNICODE).strip()


def contains_phrase(haystack: Any, needle: Any) -> bool:
    needle = normalized(needle)
    return bool(needle) and f" {needle} " in f" {normalized(haystack)} "


def job_identifiers(url: Any) -> Any:
    parsed = urlparse(str(url or ""))
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return []
    path = unquote(parsed.path)
    found = []
    for value in re.findall(r"(?<!\d)\d{8,}(?!\d)", path):
        if value not in found:
            found.append(value)
    for name, values in parse_qs(parsed.query).items():
        if name.casefold() in ("jobid", "job_id", "currentjobid", "job", "gh_jid"):
            for value in values:
                if re.fullmatch(r"\d{8,}", value) and value not in found:
                    found.append(value)
    return found[:3]


_PROMOTIONAL_SECTION = re.compile(
    r"^(?:recommended (?:jobs|positions)(?: for you)?|jobs (?:you (?:may|might) (?:be interested in|like)|for you)|"
    r"(?:other|new|similar|more) jobs(?: you (?:may|might) (?:be interested in|like)| for you| on linkedin)?|"
    r"other opportunities|job recommendations|view similar jobs you may be interested in|"
    r"now, take these next steps for more success|preporučeni poslovi|slični poslovi|poslovi za vas)\s*(?:[:.!—-].*|$)",
    re.I,
)
_PROMOTIONAL_SUBJECT = re.compile(
    r"\b(?:job alerts?|jobs for you|recommended jobs|jobs you (?:may|might) (?:like|be interested in)|"
    r"similar jobs|preporučeni poslovi|slični poslovi)\b",
    re.I,
)
_URL = re.compile(r'https?://[^\s<>\]\["\']+', re.I)


class TextExtractor(HTMLParser):
    def __init__(self, allowed_ids: Any = ()) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip_depth = 0
        self.allowed_ids = set(allowed_ids)

    def handle_starttag(self, tag: Any, attrs: Any) -> Any:
        if self.skip_depth:
            if tag not in ("br", "img", "meta", "link", "hr", "input"):
                self.skip_depth += 1
            return
        attributes = dict(attrs)
        descriptor = " ".join(
            str(attributes.get(k, "")) for k in ("class", "id", "role")
        ).casefold()
        style = str(attributes.get("style", "")).replace(" ", "").casefold()
        if (
            tag in ("script", "style", "footer", "nav")
            or re.search(
                r"(?:recommend|similar.jobs|related.jobs|sponsor|promo|advert|footer)", descriptor
            )
            or "display:none" in style
            or attributes.get("aria-hidden") == "true"
        ):
            if tag not in ("br", "img", "meta", "link", "hr", "input"):
                self.skip_depth = 1
            return
        href = str(attributes.get("href", ""))
        if tag == "a" and re.search(r"/jobs/view/\d+", href, re.I):
            linked_ids = set(re.findall(r"(?<!\d)\d{8,}(?!\d)", href))
            if not (linked_ids & self.allowed_ids):
                self.skip_depth = 1
                return
        if tag in ("p", "div", "br", "tr", "li", "h1", "h2", "h3"):
            self.parts.append("\n")
        if tag == "a" and attributes.get("href"):
            # Preserve only an ID belonging to this ad; other URLs are not evidence.
            for identifier in job_identifiers(attributes["href"]):
                if identifier in self.allowed_ids:
                    self.parts.append(" " + identifier + " ")

    def handle_endtag(self, tag: Any) -> Any:
        if self.skip_depth:
            if tag not in ("br", "img", "meta", "link", "hr", "input"):
                self.skip_depth -= 1
            return
        if tag in ("p", "div", "tr", "li", "h1", "h2", "h3"):
            self.parts.append("\n")

    def handle_data(self, data: Any) -> Any:
        if not self.skip_depth:
            self.parts.append(data)


def _body_variant(message: Any, job: Any = None) -> str:
    """Human-readable body for review/matching; raw originals remain untouched."""
    bodies = message.get("bodies", [])
    plain = [
        b.get("text", "")
        for b in bodies
        if b.get("mimeType") == "text/plain" and b.get("text", "").strip()
    ]
    if plain:
        text = "\n".join(plain)
        if re.search(r"<(?:html|body|div|p|table|tr|td|br|script|style)(?:\s|>|/)", text, re.I):
            parser = TextExtractor(job_identifiers((job or {}).get("url", "")))
            parser.feed(text)
            text = " ".join(parser.parts).replace(" \n ", "\n")
    else:
        parts = []
        for body in bodies:
            if body.get("mimeType") == "text/html":
                parser = TextExtractor(job_identifiers((job or {}).get("url", "")))
                parser.feed(body.get("text", ""))
                parts.append(" ".join(parser.parts).replace(" \n ", "\n"))
        text = "\n".join(parts)
    allowed_ids = set(job_identifiers((job or {}).get("url", "")))
    cleaned: list[str] = []
    for line in text.splitlines():
        line = html.unescape(line).strip()
        if _PROMOTIONAL_SECTION.match(line):
            break
        foreign_job_link = False
        for url in _URL.findall(line):
            if re.search(r"/jobs/view/\d+", url, re.I):
                if not (set(job_identifiers(url)) & allowed_ids):
                    foreign_job_link = True
        if foreign_job_link:
            continue

        def clean_url(match: Any) -> Any:
            ids = job_identifiers(match.group(0))
            return " ".join(i for i in ids if i in allowed_ids)

        line = _URL.sub(clean_url, line)
        line = re.sub(r"[ \t]+", " ", line).strip()
        if line or (cleaned and cleaned[-1]):
            cleaned.append(line)
    return "\n".join(cleaned).strip()


def body_text(message: Any, job: Any = None) -> str:
    """Keep unique plain AND HTML content, including HTML-only decisions."""
    seen, lines = set(), []
    for body in message.get("bodies", []):
        if body.get("mimeType") not in ("text/plain", "text/html"):
            continue
        text = _body_variant({"bodies": [body]}, job)
        for line in text.splitlines():
            key = " ".join(line.split()).casefold()
            if key and key not in seen:
                seen.add(key)
                lines.append(line)
    return "\n".join(lines).strip()


def message_text(message: Any, job: Any = None) -> str:
    headers = "\n".join(
        h.get("value", "")
        for h in message.get("headers", [])
        if h.get("name", "").casefold() in ("subject", "from", "to", "cc")
    )
    return headers + "\n" + body_text(message, job)


def classify(job: Any, message: Any, other_jobs: Any = ()) -> Any:
    text = message_text(message, job)
    subject = next(
        (
            h.get("value", "")
            for h in message.get("headers", [])
            if h.get("name", "").casefold() == "subject"
        ),
        "",
    )
    promotional_subject = bool(_PROMOTIONAL_SUBJECT.search(subject))
    company = contains_phrase(text, job.get("company", ""))
    role = contains_phrase(text, job.get("title", ""))
    identifiers = job_identifiers(job.get("url", ""))
    identifier = any(re.search(r"(?<!\d)" + re.escape(i) + r"(?!\d)", text) for i in identifiers)
    conflicting = []
    conflicting_ad = False
    same_title_ads = False
    for other in other_jobs:
        if other.get("id") == job.get("id"):
            continue
        if normalized(other.get("company", "")) != normalized(job.get("company", "")):
            continue
        other_title = other.get("title", "")
        if normalized(other_title) == normalized(job.get("title", "")):
            same_title_ads = True
        other_ids = job_identifiers(other.get("url", ""))
        if any(
            i not in identifiers and re.search(r"(?<!\d)" + re.escape(i) + r"(?!\d)", text)
            for i in other_ids
        ):
            conflicting_ad = True
        if (
            normalized(other_title) != normalized(job.get("title", ""))
            and len(normalized(other_title)) >= 10
            and contains_phrase(text, other_title)
        ):
            conflicting.append(other_title)
    signals = {
        "company": company,
        "role": role,
        "ad_identifier": identifier,
        "other_roles": sorted(set(conflicting)),
        "different_ad_id": conflicting_ad,
        "same_title_other_ads": same_title_ads,
        "promotional_subject": promotional_subject,
    }
    if identifier or (company and role):
        classification = (
            "ambiguous"
            if conflicting or conflicting_ad or (same_title_ads and not identifier)
            else "matched"
        )
    elif company:
        classification = "ambiguous"
    else:
        classification = "excluded"
    if promotional_subject:
        # A digest may mention the ad without being correspondence about an application.
        has_application_context = bool(
            re.search(r"\b(?:application|applied|interview|prijav[aeiou])\b", text, re.I)
        )
        classification = "ambiguous" if company and has_application_context else "excluded"
    return classification, signals

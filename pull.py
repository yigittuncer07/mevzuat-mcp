#!/usr/bin/env python3
"""
Downloads every document on mevzuat.gov.tr into a local folder.

    python3 pull_mevzuat.py --out ./mevzuat_data --contact you@example.com [--relist]

Safe to stop and restart: finished documents are skipped.
Exit codes: 0 finished or stopped, 2 bad arguments, 3 another copy is already running.
"""

import argparse
import errno
import fcntl
import hashlib
import http.client
import json
import logging
import logging.handlers
import os
import random
import re
import shutil
import signal
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

VERSION = "0.2.2"

BASE_URL = "https://www.mevzuat.gov.tr"
LISTING_URL = BASE_URL + "/anasayfa/MevzuatDatatable"
SECONDS_BETWEEN_REQUESTS = 1.5
REQUEST_TIMEOUT_SECONDS = 60
PAGE_SIZE = 100
FIRST_YEAR = 1920
MIN_FREE_DISK_BYTES = 2 * 1024**3

DOCUMENT_TYPES = {
    1: "Kanun",
    4: "Kanun Hükmünde Kararname",
    19: "Cumhurbaşkanlığı Kararnamesi",
    2: "Tüzük",
    21: "Cumhurbaşkanlığı Yönetmeliği",
    3: "Bakanlar Kurulu Yönetmeliği",
    9: "Tebliğ",
    7: "Kurum ve Kuruluş Yönetmeliği",
    8: "Üniversite Yönetmeliği",
    20: "Cumhurbaşkanı Kararı",
    22: "Cumhurbaşkanlığı Genelgesi",
    5: "Mülga Mevzuat",
}
PRESIDENTIAL_DECISION = 20
PRESIDENTIAL_CIRCULAR = 22

# mevzuat.gov.tr does not send this intermediate certificate, so Python can't verify the site without it.
GEOTRUST_INTERMEDIATE_CERTIFICATE = """-----BEGIN CERTIFICATE-----
MIIEjTCCA3WgAwIBAgIQDQd4KhM/xvmlcpbhMf/ReTANBgkqhkiG9w0BAQsFADBh
MQswCQYDVQQGEwJVUzEVMBMGA1UEChMMRGlnaUNlcnQgSW5jMRkwFwYDVQQLExB3
d3cuZGlnaWNlcnQuY29tMSAwHgYDVQQDExdEaWdpQ2VydCBHbG9iYWwgUm9vdCBH
MjAeFw0xNzExMDIxMjIzMzdaFw0yNzExMDIxMjIzMzdaMGAxCzAJBgNVBAYTAlVT
MRUwEwYDVQQKEwxEaWdpQ2VydCBJbmMxGTAXBgNVBAsTEHd3dy5kaWdpY2VydC5j
b20xHzAdBgNVBAMTFkdlb1RydXN0IFRMUyBSU0EgQ0EgRzEwggEiMA0GCSqGSIb3
DQEBAQUAA4IBDwAwggEKAoIBAQC+F+jsvikKy/65LWEx/TMkCDIuWegh1Ngwvm4Q
yISgP7oU5d79eoySG3vOhC3w/3jEMuipoH1fBtp7m0tTpsYbAhch4XA7rfuD6whU
gajeErLVxoiWMPkC/DnUvbgi74BJmdBiuGHQSd7LwsuXpTEGG9fYXcbTVN5SATYq
DfbexbYxTMwVJWoVb6lrBEgM3gBBqiiAiy800xu1Nq07JdCIQkBsNpFtZbIZhsDS
fzlGWP4wEmBQ3O67c+ZXkFr2DcrXBEtHam80Gp2SNhou2U5U7UesDL/xgLK6/0d7
6TnEVMSUVJkZ8VeZr+IUIlvoLrtjLbqugb0T3OYXW+CQU0kBAgMBAAGjggFAMIIB
PDAdBgNVHQ4EFgQUlE/UXYvkpOKmgP792PkA76O+AlcwHwYDVR0jBBgwFoAUTiJU
IBiV5uNu5g/6+rkS7QYXjzkwDgYDVR0PAQH/BAQDAgGGMB0GA1UdJQQWMBQGCCsG
AQUFBwMBBggrBgEFBQcDAjASBgNVHRMBAf8ECDAGAQH/AgEAMDQGCCsGAQUFBwEB
BCgwJjAkBggrBgEFBQcwAYYYaHR0cDovL29jc3AuZGlnaWNlcnQuY29tMEIGA1Ud
HwQ7MDkwN6A1oDOGMWh0dHA6Ly9jcmwzLmRpZ2ljZXJ0LmNvbS9EaWdpQ2VydEds
b2JhbFJvb3RHMi5jcmwwPQYDVR0gBDYwNDAyBgRVHSAAMCowKAYIKwYBBQUHAgEW
HGh0dHBzOi8vd3d3LmRpZ2ljZXJ0LmNvbS9DUFMwDQYJKoZIhvcNAQELBQADggEB
AIIcBDqC6cWpyGUSXAjjAcYwsK4iiGF7KweG97i1RJz1kwZhRoo6orU1JtBYnjzB
c4+/sXmnHJk3mlPyL1xuIAt9sMeC7+vreRIF5wFBC0MCN5sbHwhNN1JzKbifNeP5
ozpZdQFmkCo+neBiKR6HqIA+LMTMCMMuv2khGGuPHmtDze4GmEGZtYLyF8EQpa5Y
jPuV6k2Cr/N3XxFpT3hRpt/3usU/Zb9wfKPtWpoznZ4/44c1p9rzFcZYrWkj3A+7
TNBJE0GmP2fhXhP1D/XVfIW/h0yCJGEiV9Glm/uGOa3DXHlmbAcxSyCRraG+ZBkA
7h4SeM6Y8l/7MBRpPCz6l8Y=
-----END CERTIFICATE-----
"""

log = logging.getLogger("pull_mevzuat")
stop_requested = False


def sleep_unless_stopped(seconds):
    wake_up_at = time.monotonic() + max(0, seconds)
    while not stop_requested and time.monotonic() < wake_up_at:
        time.sleep(min(1, wake_up_at - time.monotonic()))


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clock_time_after(seconds):
    return datetime.fromtimestamp(time.time() + seconds).strftime("%H:%M")


def human_duration(seconds):
    seconds = max(0, round(seconds))
    if seconds < 90:
        return f"{seconds} s"
    if seconds < 90 * 60:
        return f"{round(seconds / 60)} min"
    return f"{seconds / 3600:.1f} h"


def human_size(byte_count):
    if byte_count < 1024**2:
        return f"{byte_count / 1024:.0f} KB"
    return f"{byte_count / 1024**2:.1f} MB"


def type_name(document_type):
    return DOCUMENT_TYPES.get(document_type, f"type {document_type}")


def describe(document):
    title = document.get("title") or "(no title)"
    if len(title) > 70:
        title = title[:67] + "..."
    return f'{document["id"]} [{type_name(document["tur"])}] "{title}"'


def write_atomically(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_name(f"{path.name}.tmp{os.getpid()}")
    with open(temporary_path, "wb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
    os.replace(temporary_path, path)


def write_json(path, value):
    write_atomically(
        path, json.dumps(value, ensure_ascii=False, indent=1).encode("utf-8")
    )


def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default
    except ValueError:
        log.warning(
            "The file %s is damaged and can't be read. Starting it over from empty.",
            path,
        )
        return default


def to_int(value):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def strip_tags(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def visible_text(html_bytes):
    html = html_bytes.decode("utf-8", "replace")
    html_without_code = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", html)
    return strip_tags(html_without_code)


def gazette_date_as_yyyymmdd(date_text):
    match = re.match(
        r"^(\d{1,2})[./-](\d{1,2})[./-](\d{4})", str(date_text or "").strip()
    )
    if not match:
        return None
    day, month, year = match.groups()
    return f"{year}{int(month):02d}{int(day):02d}"


class Blocked(Exception):
    def __init__(self, message, retry_after_seconds=0):
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class NetworkError(Exception):
    pass


@dataclass
class Response:
    status: int
    url: str
    body: bytes


class HttpClient:
    def __init__(self, user_agent):
        tls = ssl.create_default_context()
        tls.load_verify_locations(cadata=GEOTRUST_INTERMEDIATE_CERTIFICATE)
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=tls)
        )
        self.user_agent = user_agent
        self.last_request_at = 0.0

    def get(self, url):
        return self.send(urllib.request.Request(url, headers=self.headers()))

    def post_json(self, url, payload):
        headers = self.headers()
        headers["Content-Type"] = "application/json; charset=UTF-8"
        headers["Accept"] = "application/json"
        request = urllib.request.Request(
            url, data=json.dumps(payload).encode("utf-8"), headers=headers
        )
        return self.send(request)

    def headers(self):
        return {"User-Agent": self.user_agent, "Accept-Language": "tr-TR,tr;q=0.9"}

    def send(self, request):
        self.wait_politely()
        try:
            try:
                raw_response = self.opener.open(
                    request, timeout=REQUEST_TIMEOUT_SECONDS
                )
            except urllib.error.HTTPError as error_response:
                raw_response = error_response
            response = Response(
                raw_response.getcode(), raw_response.geturl(), raw_response.read()
            )
            retry_after = to_int(raw_response.headers.get("Retry-After")) or 0
        except (OSError, http.client.HTTPException) as error:
            raise NetworkError(f"{type(error).__name__}: {error}") from None
        finally:
            self.last_request_at = time.monotonic()

        if response.status in (403, 429):
            raise Blocked(f"HTTP {response.status}", retry_after)
        if response.status >= 500:
            raise NetworkError(
                f"the site answered with a server error, HTTP {response.status}"
            )
        if re.search(rb'"isDisplayCaptcha"\s*:\s*true', response.body[:20000]):
            raise Blocked("the site asked for a captcha")
        return response

    def wait_politely(self):
        wanted_gap = SECONDS_BETWEEN_REQUESTS * random.uniform(0.8, 1.4)
        elapsed = time.monotonic() - self.last_request_at
        sleep_unless_stopped(wanted_gap - elapsed)


class ProgressFile:
    def __init__(self, path):
        self.path = path
        self.fields = {"version": VERSION, "started": utc_now()}

    def update(self, **fields):
        self.fields.update(fields, updated=utc_now())
        try:
            write_json(self.path, self.fields)
        except OSError as error:
            log.warning("Could not write the progress file %s: %s", self.path, error)


class Pauser:
    PAUSES_WHEN_BLOCKED = [120, 300, 900, 1800, 3600, 7200]
    PAUSES_WHEN_OFFLINE = [60, 300, 900, 1800]
    NETWORK_ERRORS_BEFORE_LONG_PAUSE = 8

    def __init__(self, progress):
        self.progress = progress
        self.times_blocked = 0
        self.network_errors_in_a_row = 0

    def after_success(self):
        self.times_blocked = 0
        self.network_errors_in_a_row = 0

    def after_blocked(self, error):
        step = min(self.times_blocked, len(self.PAUSES_WHEN_BLOCKED) - 1)
        seconds = max(
            self.PAUSES_WHEN_BLOCKED[step], min(error.retry_after_seconds, 7200)
        )
        self.times_blocked += 1
        log.warning(
            "The site refused our request (%s). Refusal number %d in a row. "
            "The crawler pauses for longer each time (2 min, 5 min, 15 min ... up to 2 h) "
            "and goes back to normal after the next request that works.",
            error,
            self.times_blocked,
        )
        self.pause(seconds, f"the site refused our requests ({error})")

    def after_network_error(self, error):
        self.network_errors_in_a_row += 1
        errors_over_limit = (
            self.network_errors_in_a_row - self.NETWORK_ERRORS_BEFORE_LONG_PAUSE
        )
        if errors_over_limit < 0:
            seconds = 5 * self.network_errors_in_a_row
            log.info(
                "Waiting %s before the next request (%d network errors in a row; after %d in a row "
                "the crawler assumes the network or the site is down and pauses longer).",
                human_duration(seconds),
                self.network_errors_in_a_row,
                self.NETWORK_ERRORS_BEFORE_LONG_PAUSE,
            )
            sleep_unless_stopped(seconds)
            return
        step = min(
            errors_over_limit // self.NETWORK_ERRORS_BEFORE_LONG_PAUSE,
            len(self.PAUSES_WHEN_OFFLINE) - 1,
        )
        self.pause(
            self.PAUSES_WHEN_OFFLINE[step],
            f"{self.network_errors_in_a_row} network errors in a row, so the network or the site seems down",
        )

    def pause(self, seconds, reason):
        log.warning(
            "Pausing for %s, until about %s. Reason: %s.",
            human_duration(seconds),
            clock_time_after(seconds),
            reason,
        )
        self.progress.update(
            state=f"paused until {clock_time_after(seconds)}: {reason}"
        )
        sleep_unless_stopped(seconds)
        if not stop_requested:
            log.info("Pause over; continuing.")
        self.progress.update(state="running")

    def call_with_retries(self, action, description, attempts=6):
        for attempt in range(1, attempts + 1):
            if stop_requested:
                return None
            try:
                result = action()
                self.after_success()
                return result
            except Blocked as error:
                self.after_blocked(error)
            except NetworkError as error:
                log.warning(
                    "%s: network problem (%s), try %d of %d.",
                    description,
                    error,
                    attempt,
                    attempts,
                )
                self.after_network_error(error)
        log.error(
            "%s: still failing after %d tries; giving up on this request.",
            description,
            attempts,
        )
        return None


class Inventory:
    def __init__(self, folder):
        self.folder = folder

    def path(self, document_type):
        return self.folder / f"{document_type}.jsonl"

    def is_complete(self):
        return all(
            self.path(document_type).exists() for document_type in DOCUMENT_TYPES
        )

    def load(self, document_type):
        documents = {}
        if not self.path(document_type).exists():
            return documents
        for line in self.path(document_type).read_text(encoding="utf-8").splitlines():
            try:
                document = json.loads(line)
                documents[document["id"]] = document
            except (ValueError, KeyError):
                log.warning(
                    "Skipping a damaged line in the document list %s.",
                    self.path(document_type),
                )
        return documents

    def save(self, document_type, documents):
        ordered = sorted(documents.values(), key=lambda document: document["id"])
        lines = "".join(
            json.dumps(document, ensure_ascii=False) + "\n" for document in ordered
        )
        write_atomically(self.path(document_type), lines.encode("utf-8"))

    def all_documents(self):
        documents = {}
        for document_type in DOCUMENT_TYPES:
            documents.update(self.load(document_type))
        return list(documents.values())


def document_from_listing_row(row):
    document_type = to_int(row.get("mevzuatTur"))
    series = str(row.get("mevzuatTertip") or "").strip()
    number = str(row.get("mevzuatNo") or "").strip()
    if document_type is None or not re.fullmatch(r"[\w-]+", series + number):
        return None
    return {
        "id": f"{document_type}.{series}.{number}",
        "tur": document_type,
        "tertip": series,
        "no": number,
        "title": strip_tags(str(row.get("mevAdi") or "")),
        "rg_date": row.get("resmiGazeteTarihi"),
        "rg_no": row.get("resmiGazeteSayisi"),
        "kabul": row.get("kabulTarih"),
        "source": "mevzuat.gov.tr",
    }


def listing_request(document_type, start, year=None):
    year_filter = str(year) if year else ""
    column = {
        "data": None,
        "name": "",
        "searchable": True,
        "orderable": False,
        "search": {"value": "", "regex": False},
    }
    return {
        "draw": 1,
        "columns": [column, column, column],
        "order": [],
        "start": start,
        "length": PAGE_SIZE,
        "search": {"value": "", "regex": False},
        "parameters": {
            "MevzuatTur": document_type,
            "AranacakIfade": "",
            "AranacakYer": "Baslik",
            "TamCumle": False,
            "GenelArama": True,
            "MevzuatNo": "",
            "BaslangicTarihi": year_filter,
            "BitisTarihi": year_filter,
        },
    }


@dataclass
class ListingPage:
    total: int = None
    rows_returned: int = PAGE_SIZE
    new_documents: dict = field(default_factory=dict)
    is_last: bool = False


class Lister:
    ATTEMPTS_PER_PAGE = 4
    BAD_PAGES_BEFORE_GIVING_UP = 10

    def __init__(self, http, pauser, inventory):
        self.http = http
        self.pauser = pauser
        self.inventory = inventory

    def list_everything(self):
        started_at = time.monotonic()
        log.info(
            "STEP 1 OF 2: LISTING DOCUMENTS. For each of the %d document types, the crawler asks "
            "mevzuat.gov.tr's search for every document of that type, %d per page, and writes what it finds "
            "to %s. The list only ever grows: documents seen in earlier listings are kept.",
            len(DOCUMENT_TYPES),
            PAGE_SIZE,
            self.inventory.folder,
        )
        for number, (document_type, name) in enumerate(DOCUMENT_TYPES.items(), start=1):
            if stop_requested:
                return
            log.info(
                "Listing type %d of %d: %s (type id %s).",
                number,
                len(DOCUMENT_TYPES),
                name,
                document_type,
            )
            found, total_reported = self.list_type(document_type)
            documents = self.inventory.load(document_type)
            new_count = sum(1 for document_id in found if document_id not in documents)
            for document_id, document in found.items():
                documents[document_id] = {
                    **documents.get(document_id, {}),
                    **document,
                    "last_seen": utc_now(),
                }
            self.inventory.save(document_type, documents)
            log.info(
                "Done listing %s: %d documents found this time (the site reports %s). "
                "The list for this type now holds %d documents, %d of them new since the last listing.",
                name,
                len(found),
                total_reported or "no total",
                len(documents),
                new_count,
            )
        unique_documents = len(self.inventory.all_documents())
        log.info(
            "Listing finished in %s. The list holds %d unique documents across all types.",
            human_duration(time.monotonic() - started_at),
            unique_documents,
        )

    def list_type(self, document_type):
        name = type_name(document_type)
        found, total = self.page_through(document_type)
        if total and len(found) < 0.98 * total:
            log.warning(
                "%s: found %d documents, but the site says there are %d. Listing again one year at a time "
                "(%d back to %d) to catch documents the normal listing missed. This takes a few minutes.",
                name,
                len(found),
                total,
                datetime.now().year,
                FIRST_YEAR,
            )
            found_before = len(found)
            for year in range(datetime.now().year, FIRST_YEAR - 1, -1):
                if stop_requested:
                    break
                found_this_year, _ = self.page_through(document_type, year)
                newly_found = sum(
                    1 for document_id in found_this_year if document_id not in found
                )
                found.update(found_this_year)
                if found_this_year:
                    log.info(
                        "%s, year %d: %d documents, %d of them not seen before.",
                        name,
                        year,
                        len(found_this_year),
                        newly_found,
                    )
            log.info(
                "%s: the year-by-year listing added %d documents.",
                name,
                len(found) - found_before,
            )
        return found, total

    def page_through(self, document_type, year=None):
        label = type_name(document_type) + (f", year {year}" if year else "")
        found, start, total, bad_pages_in_a_row = {}, 0, None, 0
        while not stop_requested:
            page = self.read_page(document_type, start, year, found, label)
            total = total or page.total
            if page.is_last:
                break
            if page.new_documents:
                found.update(page.new_documents)
                bad_pages_in_a_row = 0
                if year is None:
                    log.info(
                        "%s: page starting at row %d gave %d new documents; %d found so far of %s the site reports.",
                        label,
                        start,
                        len(page.new_documents),
                        len(found),
                        total or "?",
                    )
            else:
                bad_pages_in_a_row += 1
                log.warning(
                    "%s: giving up on the page starting at row %d after %d tries and moving on to the next page. "
                    "%d unusable pages in a row; this listing stops after %d.",
                    label,
                    start,
                    self.ATTEMPTS_PER_PAGE,
                    bad_pages_in_a_row,
                    self.BAD_PAGES_BEFORE_GIVING_UP,
                )
                if bad_pages_in_a_row >= self.BAD_PAGES_BEFORE_GIVING_UP:
                    log.error(
                        "%s: %d unusable pages in a row; stopping this listing early with %d documents.",
                        label,
                        bad_pages_in_a_row,
                        len(found),
                    )
                    break
            start += page.rows_returned
            if total and start >= total:
                break
        return found, total or 0

    def read_page(self, document_type, start, year, already_found, label):
        for attempt in range(1, self.ATTEMPTS_PER_PAGE + 1):
            response = self.pauser.call_with_retries(
                lambda: self.http.post_json(
                    LISTING_URL, listing_request(document_type, start, year)
                ),
                f"{label}, page starting at row {start}",
            )
            reply = self.parse_listing_reply(response, label, start)
            if reply is not None:
                rows, total = reply
                if not rows:
                    return ListingPage(total=total, is_last=True)
                documents = [document_from_listing_row(row) for row in rows]
                new_documents = {
                    document["id"]: document
                    for document in documents
                    if document and document["id"] not in already_found
                }
                if new_documents:
                    return ListingPage(
                        total=total,
                        rows_returned=len(rows),
                        new_documents=new_documents,
                    )
                log.warning(
                    "%s: the page starting at row %d only had documents we already have (try %d of %d). "
                    "The site does this now and then, and also when its reported total is higher than "
                    "what it really has.",
                    label,
                    start,
                    attempt,
                    self.ATTEMPTS_PER_PAGE,
                )
            if attempt < self.ATTEMPTS_PER_PAGE:
                wait = 5 * (attempt + 1)
                log.info(
                    "%s: asking for the page starting at row %d again in %s.",
                    label,
                    start,
                    human_duration(wait),
                )
                sleep_unless_stopped(wait)
        return ListingPage()

    @staticmethod
    def parse_listing_reply(response, label, start):
        if response is None:
            return None
        if response.status != 200:
            log.warning(
                "%s: the page starting at row %d came back with HTTP %d instead of a list.",
                label,
                start,
                response.status,
            )
            return None
        try:
            reply = json.loads(response.body.decode("utf-8", "replace"))
        except ValueError:
            log.warning(
                "%s: the page starting at row %d came back as something other than JSON "
                "(the site does this for some year filters).",
                label,
                start,
            )
            return None
        if not isinstance(reply, dict) or not isinstance(reply.get("data"), list):
            log.warning(
                "%s: the page starting at row %d is JSON but has no list of documents in it.",
                label,
                start,
            )
            return None
        return reply["data"], to_int(reply.get("recordsFiltered")) or to_int(
            reply.get("recordsTotal")
        )


class FailureLog:
    DELAY_AFTER_MISSING_SECONDS = 24 * 3600
    MAX_DELAY_SECONDS = 6 * 3600
    MISSING_TIMES_BEFORE_GIVING_UP = 3
    ATTEMPTS_BEFORE_GIVING_UP = 10

    def __init__(self, path):
        self.path = path
        self.entries = read_json(path, {})

    def record(self, document_id, was_missing, error):
        entry = self.entries.setdefault(document_id, {"attempts": 0, "missing": 0})
        entry["attempts"] += 1
        entry["last_was_missing"] = was_missing
        entry["last_error"] = error[:300]
        entry["last_try"] = utc_now()
        if was_missing:
            entry["missing"] += 1
            delay = self.DELAY_AFTER_MISSING_SECONDS
        else:
            delay = min(60 * 2 ** entry["attempts"], self.MAX_DELAY_SECONDS)
        entry["next_try"] = time.time() + delay
        if (
            entry["missing"] >= self.MISSING_TIMES_BEFORE_GIVING_UP
            or entry["attempts"] >= self.ATTEMPTS_BEFORE_GIVING_UP
        ):
            entry["gave_up"] = True
        self.save()
        return entry

    def clear(self, document_id):
        if self.entries.pop(document_id, None) is not None:
            self.save()

    def gave_up(self, document_id):
        return self.entries.get(document_id, {}).get("gave_up", False)

    def is_due(self, document_id):
        entry = self.entries.get(document_id)
        if entry is None:
            return True
        return not entry.get("gave_up") and time.time() >= entry.get("next_try", 0)

    def last_try_found_nothing(self, document_id):
        entry = self.entries[document_id]
        return entry.get(
            "last_was_missing", "no usable file" in entry.get("last_error", "")
        )

    def next_try(self, document_id):
        return self.entries[document_id].get("next_try", time.time())

    def save(self):
        try:
            write_json(self.path, self.entries)
        except OSError as error:
            log.warning("Could not write the failures file %s: %s", self.path, error)


ADDRESS_NAMES = {"iframe": "viewer page", "pdf": "PDF", "iframe-short": "viewer page"}


@dataclass
class DownloadResult:
    saved_as: str = None
    size: int = 0
    tried: list = field(default_factory=list)

    def tried_summary(self):
        return "; ".join(
            f"{ADDRESS_NAMES[kind]}: {verdict}" for kind, verdict in self.tried
        )


class Downloader:
    MIN_TEXT_CHARACTERS = 300
    PROGRESS_LOG_EVERY = 100

    def __init__(self, http, pauser, progress, documents_folder, failures):
        self.http = http
        self.pauser = pauser
        self.progress = progress
        self.documents_folder = documents_folder
        self.documents_folder.mkdir(parents=True, exist_ok=True)
        self.failures = failures

    def download_everything(self, documents):
        log.info(
            "STEP 2 OF 2: DOWNLOADING. For each document not yet downloaded, the crawler tries the site's "
            "viewer page first (the page the website shows when you open a document), then the PDF. "
            "Presidential decisions and circulars only exist as PDF. Files go to %s, one folder per type.",
            self.documents_folder,
        )
        started_at = time.monotonic()
        downloaded_this_run = 0
        while not stop_requested:
            not_done = [
                document for document in documents if not self.is_done(document)
            ]
            due = [
                document
                for document in not_done
                if self.failures.is_due(document["id"])
            ]
            waiting = [
                document
                for document in not_done
                if not self.failures.gave_up(document["id"])
                and not self.failures.is_due(document["id"])
            ]
            done = len(documents) - len(not_done)
            given_up = len(not_done) - len(due) - len(waiting)
            log.info(
                "%d documents in the list: %d already downloaded, %d to fetch now, %d waiting for a later retry, "
                "%d given up.",
                len(documents),
                done,
                len(due),
                len(waiting),
                given_up,
            )

            if not due and not waiting:
                log.info("Nothing left to fetch.")
                return True
            if not due and all(
                self.failures.last_try_found_nothing(document["id"])
                for document in waiting
            ):
                log.info(
                    "The only documents left are %d that the site did not have at any address on the last try: "
                    "%s. Rather than wait a day, the crawler stops here; running it again later retries them "
                    "(each gets %d tries, a day apart, before it is given up).",
                    len(waiting),
                    ", ".join(document["id"] for document in waiting),
                    FailureLog.MISSING_TIMES_BEFORE_GIVING_UP,
                )
                return True
            if not due:
                seconds = min(
                    max(
                        min(
                            self.failures.next_try(document["id"])
                            for document in waiting
                        )
                        - time.time(),
                        30,
                    ),
                    3600,
                )
                log.info(
                    "Nothing to fetch right now. %d documents are waiting for a retry after a temporary problem. "
                    "Sleeping %s, until about %s, then checking again.",
                    len(waiting),
                    human_duration(seconds),
                    clock_time_after(seconds),
                )
                self.progress.update(state=f"waiting for {len(waiting)} retries")
                sleep_unless_stopped(seconds)
                continue

            self.progress.update(state="downloading")
            for position, document in enumerate(due, start=1):
                if stop_requested:
                    break
                self.wait_for_disk_space()
                if self.download_with_error_handling(
                    document, f"[{position}/{len(due)}]"
                ):
                    done += 1
                    downloaded_this_run += 1
                if position % 25 == 0:
                    self.report_progress(
                        len(documents), done, downloaded_this_run, started_at
                    )
                if position % self.PROGRESS_LOG_EVERY == 0:
                    self.log_progress(
                        len(documents), done, downloaded_this_run, started_at
                    )
        return False

    def download_with_error_handling(self, document, counter):
        try:
            result = self.download(document)
            self.pauser.after_success()
        except Blocked as error:
            entry = self.failures.record(
                document["id"], was_missing=False, error=str(error)
            )
            log.warning(
                "%s %s: the site refused the request (%s). %s",
                counter,
                describe(document),
                error,
                self.retry_note(entry),
            )
            self.pauser.after_blocked(error)
            return False
        except NetworkError as error:
            entry = self.failures.record(
                document["id"], was_missing=False, error=str(error)
            )
            log.warning(
                "%s %s: network problem (%s). %s",
                counter,
                describe(document),
                error,
                self.retry_note(entry),
            )
            self.pauser.after_network_error(error)
            return False
        except Exception as error:
            entry = self.failures.record(
                document["id"],
                was_missing=False,
                error=f"{type(error).__name__}: {error}",
            )
            log.exception(
                "%s %s: unexpected error, which means a bug in the crawler. %s",
                counter,
                describe(document),
                self.retry_note(entry),
            )
            sleep_unless_stopped(10)
            return False

        if result.saved_as:
            self.failures.clear(document["id"])
            if result.saved_as == "iframe-short":
                log.info(
                    "%s Saved %s from the viewer page (%s), but it holds only a little text, usually a "
                    "'click here' link to an attachment. Kept because no PDF exists.",
                    counter,
                    describe(document),
                    human_size(result.size),
                )
            else:
                log.info(
                    "%s Saved %s from the %s (%s).",
                    counter,
                    describe(document),
                    ADDRESS_NAMES[result.saved_as],
                    human_size(result.size),
                )
            return True

        entry = self.failures.record(
            document["id"], was_missing=True, error="no usable file at any address"
        )
        log.warning(
            "%s Not found: %s. The site had no usable file at any address (%s). %s",
            counter,
            describe(document),
            result.tried_summary(),
            self.retry_note(entry),
        )
        return False

    @staticmethod
    def retry_note(entry):
        if entry.get("gave_up"):
            return f"Giving up on it after {entry['attempts']} tries; it stays listed in state/failures.json."
        return f"Try {entry['attempts']}; next try in {human_duration(entry['next_try'] - time.time())}."

    def download(self, document):
        result = DownloadResult()
        page_with_little_text = None
        for kind, url in self.addresses(document):
            response = self.http.get(url)
            verdict = self.judge(kind, response, document)
            result.tried.append((kind, verdict))
            if verdict == "ok":
                self.save(document, kind, url, response.body)
                result.saved_as, result.size = kind, len(response.body)
                return result
            if verdict == "only a little text":
                page_with_little_text = (url, response.body)
        if page_with_little_text:
            self.save(document, "iframe-short", *page_with_little_text)
            result.saved_as, result.size = "iframe-short", len(page_with_little_text[1])
        return result

    @staticmethod
    def addresses(document):
        document_type, series, number = (
            document["tur"],
            document["tertip"],
            document["no"],
        )
        pdf_address = (
            "pdf",
            f"{BASE_URL}/MevzuatMetin/{document_type}.{series}.{number}.pdf",
        )
        if document_type == PRESIDENTIAL_DECISION:
            return [pdf_address]
        if document_type == PRESIDENTIAL_CIRCULAR:
            date = gazette_date_as_yyyymmdd(document.get("rg_date"))
            if not date:
                return [pdf_address]
            return [
                (
                    "pdf",
                    f"{BASE_URL}/MevzuatMetin/CumhurbaskanligiGenelgeleri/{date}-{number}.pdf",
                ),
                pdf_address,
            ]
        query = urllib.parse.urlencode(
            {"MevzuatTur": document_type, "MevzuatNo": number, "MevzuatTertip": series}
        )
        return [
            ("iframe", f"{BASE_URL}/anasayfa/MevzuatFihristDetayIframe?{query}"),
            pdf_address,
        ]

    def judge(self, kind, response, document):
        if response.status != 200 or "errorpage" in response.url.lower():
            return "not found"
        if kind == "pdf":
            return "ok" if response.body.lstrip().startswith(b"%PDF-") else "not a PDF"
        if not (
            b"madde" in response.body.lower()
            or document["no"].encode() in response.body
        ):
            return "a page that is not about this document"
        text = visible_text(response.body)
        if not text:
            return "an empty page"
        return "ok" if len(text) >= self.MIN_TEXT_CHARACTERS else "only a little text"

    def save(self, document, kind, url, body):
        folder = self.documents_folder / str(document["tur"])
        file_name = f"{document['id']}.{'pdf' if kind == 'pdf' else 'html'}"
        write_atomically(folder / file_name, body)
        write_json(
            self.metadata_path(document),
            {
                "id": document["id"],
                "file": file_name,
                "variant": kind,
                "url": url,
                "size": len(body),
                "sha256": hashlib.sha256(body).hexdigest(),
                "fetched_at": utc_now(),
                "title": document.get("title"),
            },
        )

    def metadata_path(self, document):
        return (
            self.documents_folder / str(document["tur"]) / f"{document['id']}.meta.json"
        )

    def is_done(self, document):
        metadata = read_json(self.metadata_path(document), None)
        if not metadata:
            return False
        saved_file = self.metadata_path(document).parent / metadata.get("file", "")
        return saved_file.is_file() and saved_file.stat().st_size == metadata.get(
            "size"
        )

    def wait_for_disk_space(self):
        while not stop_requested:
            free = shutil.disk_usage(self.documents_folder).free
            if free >= MIN_FREE_DISK_BYTES:
                return
            log.error(
                "Only %s free on the disk, below the %s safety margin. Waiting 30 min and checking again, "
                "so the disk doesn't fill up. Free some space and the crawler continues by itself.",
                human_size(free),
                human_size(MIN_FREE_DISK_BYTES),
            )
            self.progress.update(state="waiting for disk space")
            sleep_unless_stopped(1800)

    @staticmethod
    def download_rate(downloaded_this_run, started_at):
        hours = max((time.monotonic() - started_at) / 3600, 1e-6)
        return downloaded_this_run / hours

    def report_progress(self, total, done, downloaded_this_run, started_at):
        per_hour = self.download_rate(downloaded_this_run, started_at)
        self.progress.update(
            documents_total=total,
            documents_done=done,
            rate_per_hour=round(per_hour),
            eta_hours=round((total - done) / per_hour, 1) if per_hour else None,
        )

    def log_progress(self, total, done, downloaded_this_run, started_at):
        per_hour = self.download_rate(downloaded_this_run, started_at)
        time_left = (
            f"about {human_duration((total - done) / per_hour * 3600)} to go"
            if per_hour
            else "no estimate yet"
        )
        log.info(
            "PROGRESS: %d of %d documents downloaded (%.1f%%). This run: %d at about %d per hour; %s.",
            done,
            total,
            100 * done / total,
            downloaded_this_run,
            per_hour,
            time_left,
        )


def set_up_logging(output_folder):
    (output_folder / "logs").mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter(
        "%(asctime)s %(levelname)-7s %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
    )
    file_handler = logging.handlers.RotatingFileHandler(
        output_folder / "logs" / "crawler.log",
        maxBytes=10 * 1024**2,
        backupCount=10,
        encoding="utf-8",
    )
    console_handler = logging.StreamHandler()
    for handler in (file_handler, console_handler):
        handler.setFormatter(formatter)
        log.addHandler(handler)
    log.setLevel(logging.INFO)


def acquire_run_lock(output_folder):
    lock_path = output_folder / "state" / "crawler.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    lock_file = open(lock_path, "a+")
    try:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        if error.errno in (errno.EAGAIN, errno.EACCES):
            lock_file.seek(0)
            other_process = lock_file.read().strip() or "unknown"
            log.error(
                "Another copy of the crawler is already running on %s (process %s). "
                "Exiting so the two don't work on the same files.",
                output_folder,
                other_process,
            )
            return None
        raise
    lock_file.seek(0)
    lock_file.truncate()
    lock_file.write(str(os.getpid()))
    lock_file.flush()
    return lock_file


def stop_on_signals():
    def request_stop(signal_number, _frame):
        global stop_requested
        log.info(
            "Stop requested (signal %s, for example Ctrl+C). Finishing the current request, then saving and "
            "exiting. Run the same command again to continue where it left off.",
            signal_number,
        )
        stop_requested = True

    signal.signal(signal.SIGINT, request_stop)
    signal.signal(signal.SIGTERM, request_stop)


def parse_arguments():
    parser = argparse.ArgumentParser(
        description="Download every document on mevzuat.gov.tr."
    )
    parser.add_argument("--out", default="mevzuat_data", help="output folder")
    parser.add_argument(
        "--contact",
        default="no-contact-given",
        help="email or URL sent in the User-Agent",
    )
    parser.add_argument(
        "--relist",
        action="store_true",
        help="list the documents again before downloading",
    )
    return parser.parse_args()


def main():
    arguments = parse_arguments()
    output_folder = Path(arguments.out).resolve()
    set_up_logging(output_folder)
    lock = acquire_run_lock(output_folder)
    if lock is None:
        return 3
    stop_on_signals()

    user_agent = f"mevzuat-mcp-crawler/{VERSION} (+{arguments.contact})"
    log.info("pull_mevzuat %s starting (process %d).", VERSION, os.getpid())
    log.info(
        "Output folder: %s. Inside it: docs/ holds the downloaded files, inventory/ the list of documents, "
        "state/ the progress and failure records, logs/ this log.",
        output_folder,
    )
    log.info(
        "Requests go to %s one at a time, about %s s apart, identified as '%s'.",
        BASE_URL,
        SECONDS_BETWEEN_REQUESTS,
        user_agent,
    )

    http = HttpClient(user_agent)
    progress = ProgressFile(output_folder / "state" / "progress.json")
    pauser = Pauser(progress)
    inventory = Inventory(output_folder / "inventory")

    if arguments.relist or not inventory.is_complete():
        progress.update(state="listing documents")
        Lister(http, pauser, inventory).list_everything()
    else:
        log.info(
            "STEP 1 OF 2 SKIPPED: a document list from an earlier run exists (%d documents). "
            "Start with --relist to list again.",
            len(inventory.all_documents()),
        )
    if stop_requested:
        progress.update(state="stopped")
        log.info("Stopped during listing. Run the same command again to continue.")
        return 0

    failures = FailureLog(output_folder / "state" / "failures.json")
    downloader = Downloader(http, pauser, progress, output_folder / "docs", failures)
    finished = downloader.download_everything(inventory.all_documents())
    if finished:
        progress.update(state="finished")
        log.info(
            "FINISHED. Documents that could not be downloaded are listed in %s.",
            output_folder / "state" / "failures.json",
        )
    else:
        progress.update(state="stopped")
        log.info("STOPPED. Progress is saved; run the same command again to continue.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

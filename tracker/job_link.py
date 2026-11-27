"""Best-effort company/title lookup from a pasted job posting URL."""
import ipaddress
import re
import socket
import urllib.request
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urlparse

MAX_BYTES = 500_000
TIMEOUT = 5
PATH_COMPANY_HOSTS = ['boards.greenhouse.io', 'job-boards.greenhouse.io', 'jobs.lever.co', 'jobs.ashbyhq.com']


class _MetaParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta, self.title, self._in_title = {}, '', False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'meta' and attrs.get('content'):
            key = attrs.get('property') or attrs.get('name')
            if key:
                self.meta.setdefault(key.lower(), attrs['content'].strip())
        elif tag == 'title':
            self._in_title = True

    def handle_endtag(self, tag):
        if tag == 'title':
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


def _clean(text):
    return re.sub(r'\s+', ' ', unescape(text or '')).strip()


def company_from_url(url):
    parts = urlparse(url)
    host = (parts.hostname or '').lower()
    segments = [s for s in parts.path.split('/') if s]
    if host in PATH_COMPANY_HOSTS and segments:
        return segments[0].replace('-', ' ').title()
    if host.endswith('.myworkdayjobs.com'):
        return host.split('.')[0].replace('-', ' ').title()
    return ''


def parse_posting(html, url):
    parser = _MetaParser()
    parser.feed(html)
    title = _clean(parser.meta.get('og:title') or parser.title)
    company = _clean(parser.meta.get('og:site_name')) or company_from_url(url)
    match = re.match(r'^(?:job application for )?(.+?) at (.+)$', title, re.I)
    if match:
        title, company = match.group(1).strip(), match.group(2).strip()
    elif company:
        for sep in [' - ', ' | ', ' – ']:
            pieces = [p.strip() for p in title.split(sep)]
            if len(pieces) > 1 and company.lower() in pieces[0].lower():
                title = sep.join(pieces[1:])
                break
            if len(pieces) > 1 and company.lower() in pieces[-1].lower():
                title = sep.join(pieces[:-1])
                break
    return {'company': company[:160], 'job_title': title[:200]}


def _is_public_host(host):
    try:
        infos = socket.getaddrinfo(host, None)
    except (socket.gaierror, UnicodeError):
        return False
    return bool(infos) and all(ipaddress.ip_address(info[4][0]).is_global for info in infos)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch_posting(url):
    """Return {'company', 'job_title'}; values are blank when they can't be found."""
    parts = urlparse(url)
    if parts.scheme not in ('http', 'https') or not parts.hostname or not _is_public_host(parts.hostname):
        return {'company': '', 'job_title': ''}
    try:
        opener = urllib.request.build_opener(_NoRedirect)
        request = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (application tracker link preview)'})
        with opener.open(request, timeout=TIMEOUT) as response:
            if 'html' not in response.headers.get('Content-Type', ''):
                raise ValueError('not html')
            html = response.read(MAX_BYTES).decode(response.headers.get_content_charset() or 'utf-8', 'replace')
    except Exception:
        return {'company': company_from_url(url), 'job_title': ''}
    return parse_posting(html, url)

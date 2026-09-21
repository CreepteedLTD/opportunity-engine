import hashlib
import re
import unicodedata
from html.parser import HTMLParser
from urllib.parse import unquote_plus, urlsplit, urlunsplit


class TextExtractor(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style"}:
            self.hidden += 1
        if tag in {"p", "br", "div", "li"}:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in {"script", "style"}:
            self.hidden = max(0, self.hidden - 1)
        self.parts.append(" ")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def plain_text(html: str) -> str:
    parser = TextExtractor()
    parser.feed(html)
    return " ".join("".join(parser.parts).split())


def canonical_url(value: str) -> str:
    url = urlsplit(value.strip())
    if url.scheme.lower() not in {"http", "https"} or not url.hostname:
        raise ValueError("Expected an absolute HTTP(S) URL")
    if url.username or url.password:
        raise ValueError("URLs must not contain credentials")
    host = url.hostname.lower().encode("idna").decode("ascii")
    if ":" in host:
        host = f"[{host}]"
    port = url.port
    scheme = url.scheme.lower()
    if port is not None and (scheme, port) not in {("http", 80), ("https", 443)}:
        host += f":{port}"
    # Preserve meaningful parameters, their order/encoding, path case and trailing slashes.
    query = "&".join(
        part
        for part in url.query.split("&")
        if part
        and not (
            unquote_plus(part.split("=", 1)[0]).lower().startswith("utm_")
            or unquote_plus(part.split("=", 1)[0]).lower() in {"fbclid", "gclid"}
        )
    )
    return urlunsplit((scheme, host, url.path or "/", query, ""))


def content_hash(title: str, content: str, url: str) -> str:
    def normalized(value):
        return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value)).strip()

    # Empty-body link posts must not all collide, or collide just on a generic title.
    material = normalized(content) or f"{normalized(title)}\n{canonical_url(url)}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()

import feedparser
import re
import time
from datetime import datetime, timezone, timedelta

import httpx

from src.schemas.RawItem import RawItem

# Fallback feeds used when a topic profile provides no blog URLs.
# Primary source is always topic_profile.sources[].urls.
DEFAULT_FEEDS: list[str] = [
    "https://huggingface.co/blog/feed.xml",
    "https://blog.langchain.dev/rss/",
    "https://thegradient.pub/rss/",
    "https://towardsdatascience.com/feed",
    "https://lilianweng.github.io/index.xml",
]

CUTOFF_HOURS = 24
FEED_PARSE_ATTEMPTS = 3


def _repair_xml(content: bytes) -> bytes:
    """Remove illegal XML code points and escape bare ampersands in feed text."""
    text = content.decode("utf-8", errors="replace")
    text = re.sub(r"[^\x09\x0A\x0D\x20-\uD7FF\uE000-\uFFFD\U00010000-\U0010FFFF]", "", text)
    text = re.sub(r"&(?!#(?:\d+|x[0-9A-Fa-F]+);|[A-Za-z][A-Za-z0-9]+;)", "&amp;", text)
    return text.encode("utf-8")


def _parse_feed(feed_url: str):
    """Retry transient feed failures and retain entries parsed before bad XML."""
    for attempt in range(FEED_PARSE_ATTEMPTS):
        try:
            feed = feedparser.parse(feed_url)
        except Exception as exc:
            if attempt == FEED_PARSE_ATTEMPTS - 1:
                print(f"[blog] Failed to fetch/parse feed {feed_url}: {exc}")
                return None
            time.sleep(0.5 * (2 ** attempt))
            continue

        if not feed.bozo:
            return feed
        if feed.entries:
            print(f"[blog] Feed {feed_url} has malformed XML; using {len(feed.entries)} parsed entr(y/ies).")
            return feed
        if attempt == FEED_PARSE_ATTEMPTS - 1:
            try:
                response = httpx.get(feed_url, timeout=15, follow_redirects=True)
                response.raise_for_status()
                repaired = feedparser.parse(_repair_xml(response.content))
                if repaired.entries:
                    print(f"[blog] Repaired malformed XML from {feed_url}; using {len(repaired.entries)} parsed entr(y/ies).")
                    return repaired
            except Exception as exc:
                print(f"[blog] Repair fetch failed for {feed_url}: {exc}")
            print(f"[blog] Skipping malformed feed {feed_url} after {FEED_PARSE_ATTEMPTS} attempts: {feed.bozo_exception}")
            return None
        time.sleep(0.5 * (2 ** attempt))
    return None


def _get_cutoff() -> datetime:
    return datetime.now(timezone.utc) - timedelta(hours=CUTOFF_HOURS)


def _parse_entry_date(entry) -> datetime | None:
    for attr in ("published_parsed", "updated_parsed"):
        parsed = getattr(entry, attr, None)
        if parsed:
            try:
                return datetime(*parsed[:6], tzinfo=timezone.utc)
            except (TypeError, ValueError):
                continue
    return None


def fetch_blogs(feed_urls: list[str], keywords: list[str]) -> list[RawItem]:
    """
    Parses RSS feeds and returns posts from the last 24h matching any keyword.

    Args:
        feed_urls: RSS feed URLs from the topic profile. Falls back to DEFAULT_FEEDS
                   if empty.
        keywords: Filter terms; a post is included if any keyword appears in its
                  title or summary (case-insensitive).

    Returns:
        List of RawItem dicts.
    """
    cutoff = _get_cutoff()
    feeds_to_parse = feed_urls if feed_urls else DEFAULT_FEEDS
    items: list[RawItem] = []

    for feed_url in feeds_to_parse:
        try:
            feed = _parse_feed(feed_url)
        except Exception as exc:
            print(f"[blog] Skipping feed {feed_url} after unexpected parser error: {exc}")
            continue
        if feed is None:
            continue

        for entry in feed.entries:
            try:
                published = _parse_entry_date(entry)
                if published is None or published < cutoff:
                    continue

                title = entry.get("title", "").strip()
                url = entry.get("link", "").strip()
                if not title or not url:
                    continue
                summary = entry.get("summary", "")
                text = f"{title} {summary}".lower()
                if keywords and not any(kw.lower() in text for kw in keywords):
                    continue

                items.append(
                    RawItem(
                        title=title,
                        url=url,
                        source_type="blog",
                        excerpt=summary[:500],
                        published_at=published.isoformat(),
                        content_hash=None,
                        full_content=None,
                    )
                )
            except Exception as exc:
                print(f"[blog] Skipping malformed entry from {feed_url}: {exc}")

    return items

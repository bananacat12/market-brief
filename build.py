from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import escape, unescape
from pathlib import Path
from urllib.parse import quote, urlsplit, urlunsplit
from urllib.request import Request, urlopen
from xml.etree import ElementTree
import json
import re
from summarize import summarize_articles
from tickers import load_registry, tag_articles


SITE = Path(__file__).parent / "site"
STATE = SITE / "bulletin.json"
TICKERS_STATE = SITE / "tickers.json"
SUMMARY_CACHE = SITE.parent / "summary-cache.json"
LOCAL_TIME = timezone(timedelta(hours=7))
FEEDS = (
    ("VnEconomy", "https://vneconomy.vn/chung-khoan.rss", "stocks"),
    ("VnEconomy", "https://vneconomy.vn/kinh-te-the-gioi.rss", "world"),
    ("VnExpress", "https://vnexpress.net/rss/kinh-doanh.rss", "business"),
)
PUBLISHERS = {"VnEconomy": "vneconomy.vn", "VnExpress": "vnexpress.net"}
US_MARKET = re.compile(
    r"\b(?:chứng khoán mỹ|cổ phiếu mỹ|thị trường mỹ|phố wall|wall street|nasdaq|dow jones|s\s*&\s*p\s*500|"
    r"nyse|nvidia|apple|tesla|microsoft|alphabet|amazon|meta platforms|broadcom|intel|micron|amd|oracle|palantir|berkshire)\b",
    re.I,
)
VN_MARKET = re.compile(
    r"\b(?:vn[ -]?index|vn30|hose|hnx|upcom|chứng khoán việt nam|thị trường việt nam|"
    r"khối ngoại|thanh khoản|cổ phiếu|cổ đông|cổ tức|niêm yết|chứng khoán)\b",
    re.I,
)
OTHER_MARKETS = re.compile(
    r"\b(?:(?:chứng khoán|cổ phiếu|thị trường) (?:châu|nhật|trung quốc|hàn quốc|đài loan|ấn độ|hồng kông)|"
    r"nikkei|hang seng|kospi|stoxx|shanghai composite|ftse)\b", re.I,
)
STOCK_CONTEXT = re.compile(r"\b(?:cổ phiếu|chứng khoán|cổ đông|thanh khoản|vốn hóa|phiên giao dịch|niêm yết|ipo|lợi nhuận|doanh thu|báo cáo tài chính)\b", re.I)
US_INDEX = re.compile(r"\b(?:chứng khoán mỹ|cổ phiếu mỹ|phố wall|wall street|nasdaq|dow jones|s\s*&\s*p\s*500|nyse)\b", re.I)


def market_for(title, section):
    if US_INDEX.search(title) or (US_MARKET.search(title) and STOCK_CONTEXT.search(title)):
        return "us"
    if section != "world" and VN_MARKET.search(title) and not OTHER_MARKETS.search(title):
        return "vn"
    return None


def canonical_url(raw, publisher):
    try:
        parts = urlsplit(raw.strip())
    except ValueError:
        return None
    host = PUBLISHERS[publisher]
    if parts.scheme != "https" or parts.netloc not in (host, f"www.{host}") or not parts.path.endswith((".htm", ".html")):
        return None
    return urlunsplit(("https", host, parts.path, "", ""))


def read_feed(feed):
    publisher, url, section = feed
    request = Request(url, headers={"User-Agent": "VN-US Market Brief (public RSS reader)"})
    try:
        with urlopen(request, timeout=15) as response:
            body = response.read(2_000_001)
        if len(body) > 2_000_000 or b"<!DOCTYPE" in body.upper():
            raise ValueError("Unexpected RSS document")
        root = ElementTree.fromstring(body)
        items = root.findall("./channel/item")
        if not items:
            raise ValueError("RSS has no items")
    except (OSError, ValueError, ElementTree.ParseError) as error:
        print(f"Feed unavailable: {url} ({error})")
        return url, None

    articles = []
    for entry in items:
        title = " ".join(unescape(entry.findtext("title", "")).split())
        link = canonical_url(entry.findtext("link", ""), publisher)
        market = market_for(title, section)
        if not title or not link or not market:
            continue
        try:
            published = parsedate_to_datetime(entry.findtext("pubDate", ""))
            if published.tzinfo is None:
                continue
            published = published.astimezone(timezone.utc)
        except (TypeError, ValueError, OverflowError):
            continue
        articles.append({
            "title": title, "url": link, "publisher": publisher,
            "market": market, "published_at": published.isoformat(),
        })
    return url, articles


def select_articles(articles, now):
    active = {"vn": [], "us": []}
    urls = set()
    titles = set()
    for article in sorted(articles, key=lambda item: item["published_at"], reverse=True):
        market = article["market"]
        date = datetime.fromisoformat(article["published_at"])
        title_key = re.sub(r"[^\w]+", " ", article["title"].casefold()).strip()
        if (not now - timedelta(days=7) <= date <= now + timedelta(minutes=15)
                or article["url"] in urls or title_key in titles or len(active[market]) >= 16):
            continue
        urls.add(article["url"])
        titles.add(title_key)
        active[market].append(article)
    return active


def render_ticker_chips(item, registry_by_key):
    keys = item.get("tickers")
    if not isinstance(keys, list) or not keys:
        return ""
    chips = []
    seen = set()
    for key in keys:
        if not isinstance(key, str) or key in seen:
            continue
        seen.add(key)
        entry = registry_by_key.get(key)
        if not entry:
            continue
        market = quote(str(entry["market"]), safe="")
        symbol = quote(str(entry["symbol"]), safe="")
        label = f'{entry["symbol"]} · {entry["exchange"]}'
        chips.append(
            f'<a class="ticker-chip" href="ticker.html?market={market}&amp;symbol={symbol}">{escape(label)}</a>'
        )
    if not chips:
        return ""
    return '\n            <div class="story-tickers" aria-label="Mã cổ phiếu liên quan">' + "".join(chips) + "</div>"


def render_group(name, short, articles, registry_by_key=None):
    registry_by_key = registry_by_key or {}
    cards = []
    for item in articles:
        stamp = datetime.fromisoformat(item["published_at"]).astimezone(LOCAL_TIME)
        summary = (
            '\n            <p class="verified-summary"><strong>Tóm tắt BARTpho</strong>'
            f'<span>{escape(item["summary"])}</span></p>'
            if item.get("summary") else ""
        )
        chips = render_ticker_chips(item, registry_by_key)
        cards.append(f"""
          <li class="story">
            <p class="byline"><span>{escape(item["publisher"])}</span><time datetime="{stamp.isoformat()}">{stamp:%d/%m · %H:%M}</time></p>
            <a href="{escape(item["url"], quote=True)}" rel="noopener noreferrer" target="_blank">{escape(item["title"])}<span aria-hidden="true">↗</span></a>{chips}{summary}
          </li>""")
    body = (
        '<ul class="stories">' + "".join(cards) + '</ul>'
        if cards else '<p class="empty">Chưa có bài phù hợp trong bảy ngày gần nhất.</p>'
    )
    return f"""
      <section class="market" id="{short}" aria-labelledby="{short}-title">
        <header class="market-header"><h2 id="{short}-title">{name}</h2><span>{len(cards)} tin</span></header>
        {body}
      </section>"""


def render(state, registry=None):
    stamp = datetime.fromisoformat(state["updated_at"]).astimezone(LOCAL_TIME)
    status = "Một số nguồn đang gián đoạn. Trang giữ các tin còn trong thời hạn hiển thị." if state["unavailable"] else ""
    registry_by_key = {entry["key"]: entry for entry in registry} if registry else {}
    markets = (
        render_group("Việt Nam", "viet-nam", state["articles"]["vn"], registry_by_key)
        + render_group("Hoa Kỳ", "hoa-ky", state["articles"]["us"], registry_by_key)
    )
    note = f'<p class="notice">{status}</p>' if status else ""
    template = (SITE.parent / "template.html").read_text(encoding="utf-8")
    for key, value in {
        "{{UPDATED_ISO}}": stamp.isoformat(), "{{UPDATED}}": f"{stamp:%H:%M · %d/%m/%Y}",
        "{{STATUS}}": note, "{{MARKETS}}": markets,
    }.items():
        template = template.replace(key, value)
    (SITE / "index.html").write_text(template, encoding="utf-8")


def main():
    now = datetime.now(timezone.utc).replace(microsecond=0)
    prior = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {"articles": {}}
    with ThreadPoolExecutor(max_workers=len(FEEDS)) as pool:
        fetched = list(pool.map(read_feed, FEEDS))
    unavailable = [url for url, articles in fetched if articles is None]
    if len(unavailable) == len(FEEDS):
        raise SystemExit("All feeds unavailable; previous publication stays live.")
    current = [item for _, articles in fetched if articles is not None for item in articles]
    previous = [item for stories in prior["articles"].values() for item in stories]
    cached = json.loads(SUMMARY_CACHE.read_text(encoding="utf-8")) if SUMMARY_CACHE.exists() else {}
    for item in previous:
        cached.setdefault(item["url"], item)
    cutoff = now - timedelta(days=8)
    cached = {url: item for url, item in cached.items() if datetime.fromisoformat(item["published_at"]) >= cutoff}
    selected = select_articles(current + previous, now)
    if not any(selected.values()):
        raise SystemExit("No articles matched; previous publication stays live.")
    try:
        summarize_articles(selected, cached, now)
    except Exception as error:
        # Hub and inference failures must never prevent the feed from publishing.
        print(f"BARTpho unavailable ({type(error).__name__}); publishing verified excerpts and title links.")
    for items in selected.values():
        cached.update((item["url"], item) for item in items)
    SUMMARY_CACHE.write_text(json.dumps(cached, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    registry = load_registry()
    public_articles = {
        market: [{key: item[key] for key in ("title", "url", "publisher", "market", "published_at", "summary") if key in item}
                 for item in items]
        for market, items in selected.items()
    }
    articles = tag_articles(public_articles, registry)
    state = {"updated_at": now.isoformat(), "unavailable": unavailable, "articles": articles}
    render(state, registry)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    TICKERS_STATE.write_text(json.dumps(registry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("Built bulletin:", " ".join(f"{key}={len(items)}" for key, items in selected.items()))


if __name__ == "__main__":
    main()

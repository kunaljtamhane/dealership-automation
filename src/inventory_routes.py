"""Additional routes for model grids and vehicle cards with nonstandard links."""
import logging
import re
from urllib.parse import urlsplit

logger = logging.getLogger("dealership_automation")


def model_routes(candidates, links):
    """Keep same-origin model links in reserve for grouped new inventory."""
    for item in candidates:
        base = urlsplit(item["href"])
        if base.path.rstrip("/").lower() != "/inventory/new":
            continue
        routes = {}
        for link in links:
            url = urlsplit(link["href"])
            if (url.scheme, url.netloc) != (base.scheme, base.netloc) or url.query or url.fragment:
                continue
            match = re.fullmatch(r"/inventory/new/([a-z0-9-]+)/([a-z0-9-]+)/?", url.path, re.I)
            if not match or re.search(r"\b(used|certified|pre-owned|cpo)\b", url.path, re.I):
                continue
            routes[link["href"]] = " ".join(match.groups()).replace("-", " ")
        if routes:
            item["model_routes"] = routes


def expand_models(candidate, evidence, attempts, limit):
    if evidence["vins"] or evidence["stock_numbers"] or evidence["detail_links"]:
        return
    headings = evidence["headings"].lower().replace("-", " ")
    seen = {item["href"] for item in attempts}
    for url, model in candidate.get("model_routes", {}).items():
        if len(attempts) >= limit:
            break
        if url in seen or not re.search(r"\bavailable\s+20\d\d\s+" + re.escape(model.lower()) + r"\b", headings):
            continue
        logger.info("Queueing matching new model inventory: %s", model)
        attempts.append(dict(href=url, text="New " + model, score=candidate["score"]))
        seen.add(url)


def extra_details(page):
    """Find same-origin, year-specific dealer links with unique vehicle identifiers."""
    return page.locator("a[href],[data-href],[data-url]").evaluate_all(r"""
    els => {
        const found = new Map();
        const visible = e => e.getClientRects().length && e.getBoundingClientRect().width > 0
            && e.getBoundingClientRect().height > 0 && getComputedStyle(e).visibility === 'visible';
        for (const el of els) {
            if (el.closest('nav,header,footer,form,[hidden],[aria-hidden=true]')) continue;
            if (!visible(el) && !Array.from(el.children).some(visible)) continue;
            for (const raw of [el.getAttribute('href'), el.dataset.href, el.dataset.url]) {
                if (!raw) continue;
                let u;
                try { u = new URL(raw, location.href); } catch { continue; }
                if (u.origin !== location.origin || u.username || u.password || !/^https?:$/.test(u.protocol)) continue;
                if (!/^\/(?:new|new-inventory|wholesale-new)\/[^/]+\/20[23]\d[-+_][^/]+-[a-f0-9]{32}\.html?$/i.test(u.pathname)) continue;
                const label = el.innerText || el.getAttribute('aria-label') || '';
                if (/\b(used|pre-owned|certified|cpo|compare|print|share|finance|credit|trade|submit)\b/i.test(u.href+' '+label)) continue;
                u.hash = '';
                found.set(u.pathname, {url:u.href, label, text:label});
            }
        }
        return [...found.values()];
    }""")


def log_listing_samples(page):
    samples = page.locator("h2,h3,h4,[role=heading]").evaluate_all(r"""
        els => els.filter(e=> /\b20[23]\d\b/.test(e.innerText)).slice(0,4).map(e=>{
            const a = e.closest('a') || e.querySelector('a') || e.parentElement.querySelector('a');
            return {heading:e.innerText.slice(0,70), path:a?.pathname?.slice(0,140),
                    attributes:[...e.getAttributeNames(), ...e.parentElement.getAttributeNames()]};
        })
    """)
    logger.info("Inventory heading link samples: %s", samples)


def grouped_links(page):
    """Follow actual model links with a visible, positive availability count."""
    return page.locator('a[href]:visible').evaluate_all(r"""
        links => {
            const base = location.pathname.replace(/\/+$/, '') + '/';
            if (base === '/') return [];
            const found = new Map();
            for (const a of links) {
                if (a.closest('header,footer,nav,form,[aria-hidden=true]')) continue;
                const text = a.innerText.trim().replace(/\s+/g, ' ');
                // Some cards put a separate availability badge between count and model.
                const priced = text.match(/^[1-9]\d*\s+(?:available\s+)?(.+?)\s+starting at\s*\$[\d,]+\b/i);
                if (!priced && !/^[1-9]\d* available\s+\S/i.test(text)) continue;
                const url = new URL(a.href);
                if (url.origin !== location.origin || url.username || url.password ||
                    !url.pathname.startsWith(base) || url.hash) continue;
                const suffix = url.pathname.slice(base.length);
                if (!/^[\w-]+(?:\/[\w-]+)?\/?$/.test(suffix)) continue;
                if (priced) {
                    const key = s => s.toLowerCase().replace(/[^a-z0-9]/g, '');
                    if (!suffix.includes('/') || key(priced[1]) !== key(suffix)) continue;
                }
                if ([...url.searchParams.keys()].some(k =>
                    !/^(paymenttype|instock|intransit|inproduction|year|model|make|trim|sort|condition)$/i.test(k))) continue;
                if (/\b(used|cpo|certified|pre[- ]?owned|service|parts|trade|apply|login|finance|credit|reserve)\b/i.test(
                    text + ' ' + suffix + ' ' + [...url.searchParams.values()].join(' '))) continue;
                found.set(url.href, text.slice(0, 80));
            }
            return [...found].map(([href, text]) => ({href, text}));
        }
    """)


def queue_grouped_links(page, candidate, attempts, limit):
    if candidate.get("grouped"):
        return
    seen = {item["href"] for item in attempts}
    for link in grouped_links(page):
        if len(attempts) >= limit:
            break
        if link["href"] not in seen:
            logger.info("Following available model group: %s", link["text"])
            attempts.append(dict(**link, score=candidate["score"], grouped=True))
            seen.add(link["href"])

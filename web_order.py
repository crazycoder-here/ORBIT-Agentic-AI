"""web_order.py - Site-general web ordering tool on top of Playwright."""
import asyncio
import json
import os
import re
import time
import urllib.parse
from pathlib import Path
try:
    from playwright.async_api import async_playwright
except Exception:
    async_playwright = None


BASE_DIR = Path(__file__).resolve().parent
from core.paths import PROFILES_DIR
PROFILE_DIR = PROFILES_DIR / "browser_profile_shopping"


def _normalize_site(site: str) -> str:
    s = (site or "").strip()
    if not s:
        return s
    if "://" in s:
        return s
    slug = s.lower().replace(" ", "").replace(".", "")
    return f"https://{slug}.com"


async def _first_visible(page, selectors, timeout=2500):
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            await loc.wait_for(state="visible", timeout=timeout)
            return loc
        except Exception:
            continue
    return None


SEARCH_INPUT_SELECTORS = [
    'input[type="search"]',
    'input[placeholder*="search" i]',
    'input[aria-label*="search" i]',
    'input[name*="search" i]',
    'input[placeholder*="what are you looking" i]',
    'input[placeholder*="find" i]',
]


SEARCH_URL_PATTERNS = [
    "{base}/s/?q={q}",
    "{base}/search?q={q}",
    "{base}/search?query={q}",
    "{base}/s?q={q}",
]


async def _do_search(page, item_name: str, base_url: str) -> bool:
    # try deep links first (fast, no UI browsing)
    for pat in SEARCH_URL_PATTERNS:
        url = pat.format(base=base_url.rstrip("/"), q=urllib.parse.quote(item_name))
        try:
            await page.goto(url, timeout=15000, wait_until="domcontentloaded")
            await asyncio.sleep(0.8)
            body = ""
            try:
                body = (await page.inner_text("body")).lower()
            except Exception:
                pass
            if item_name.lower().split()[0] in body or "add" in body:
                return True
        except Exception:
            continue
    # fallback: search input
    si = await _first_visible(page, SEARCH_INPUT_SELECTORS, timeout=3000)
    if si is not None:
        try:
            await si.click()
            await si.fill("")
            await si.press_sequentially(item_name, delay=40)
            await si.press("Enter")
            await page.wait_for_load_state("domcontentloaded", timeout=15000)
            await asyncio.sleep(0.8)
            return True
        except Exception:
            pass
    return False


async def _skip_sponsored(el) -> bool:
    try:
        txt = (await el.inner_text()).lower()
    except Exception:
        txt = ""
    if any(b in txt for b in ("sponsored", "ad", "promoted", "advertisement")):
        return True
    try:
        parent = await el.evaluate_handle("el => el.closest('li,article,div,section')")
        ptext = (await parent.inner_text()).lower() if parent else ""
        if any(b in ptext[:200] for b in ("sponsored", "promoted")):
            return True
    except Exception:
        pass
    return False


async def _pick_product(page, item_name: str):
    await asyncio.sleep(0.6)
    tokens = [t for t in re.split(r"\s+", item_name.lower()) if len(t) >= 3]
    anchors = await page.query_selector_all("a")
    cands = []
    for a in anchors:
        try:
            href = await a.get_attribute("href") or ""
            text = (await a.inner_text()).strip()
        except Exception:
            continue
        if not href:
            continue
        if href.startswith("/"):
            href = page.url.split("/")[0] + "//" + page.url.split("/")[2] + href
        if not href.startswith("http"):
            continue
        if "javascript:" in href:
            continue
        low = (text + " " + href).lower()
        if await _skip_sponsored(a):
            continue
        if any(b in low for b in ("sponsored", "promoted", "advertisement")):
            continue
        if tokens and not any(t in low for t in tokens):
            continue
        # prefer product-like urls
        score = 0
        if any(k in href.lower() for k in ("/product", "/p/", "/dp/", "/item", "/sku")):
            score += 2
        if tokens:
            score += sum(1 for t in tokens if t in low)
        cands.append((score, a, text, href))
    if not cands:
        return False
    cands.sort(key=lambda x: x[0], reverse=True)
    try:
        await cands[0][1].click()
        await page.wait_for_load_state("domcontentloaded", timeout=15000)
        await asyncio.sleep(0.6)
        return True
    except Exception:
        return False


async def _adjust_qty(page, qty: int) -> None:
    qty = max(1, int(qty))
    if qty <= 1:
        return
    for _ in range(qty - 1):
        clicked = False
        for sel in ['button:has(.icon-plus)', 'button:has-text("+")', 'button[aria-label*="increase" i]', 'button[aria-label*="plus" i]']:
            try:
                loc = page.locator(sel).first
                await loc.click(timeout=1500)
                clicked = True
                break
            except Exception:
                continue
        if not clicked:
            # generic plus button
            try:
                plus = page.get_by_role("button", name=re.compile(r"^\s*\+\s*$|plus|increase", re.I)).first
                await plus.click(timeout=1500)
            except Exception:
                pass
        await asyncio.sleep(0.3)


async def _out_of_stock(page) -> bool:
    try:
        txt = (await page.content() or "").lower()
    except Exception:
        txt = ""
    return ("out of stock" in txt) or ("currently unavailable" in txt)


async def _add_item(page, name: str, qty: int) -> bool:
    # if product page has Add to cart, use it
    atc = page.get_by_role("button", name=re.compile(r"add to cart|add to bag|add to basket", re.I))
    if await atc.count() > 0:
        if await _out_of_stock(page):
            return False
        try:
            await atc.first.click()
            await asyncio.sleep(1.5)
        except Exception:
            return False
        await _adjust_qty(page, qty)
        return True
    # search-results page with ADD buttons
    adds = page.get_by_role("button", name=re.compile(r"^\s*add\s*$", re.I))
    cnt = await adds.count()
    if cnt > 0:
        clicked = False
        for i in range(cnt):
            btn = adds.nth(i)
            try:
                parent_text = await btn.evaluate("e => (e.closest('div,li,article')||e.parentElement).innerText")
            except Exception:
                parent_text = ""
            if "sponsored" in (parent_text or "").lower() or "promoted" in (parent_text or "").lower():
                continue
            try:
                await btn.click()
                clicked = True
                break
            except Exception:
                continue
        if not clicked:
            return False
        await asyncio.sleep(2.0)
        if await _out_of_stock(page):
            return False
        atc2 = page.get_by_role("button", name=re.compile(r"add to cart|add to bag|add to basket", re.I))
        if await atc2.count() > 0:
            try:
                await atc2.first.click()
                await asyncio.sleep(1.5)
            except Exception:
                pass
        await _adjust_qty(page, qty)
        return True
    return False


async def _ensure_login(page, base_url: str) -> bool:
    try:
        await page.goto(base_url, timeout=20000, wait_until="domcontentloaded")
    except Exception:
        pass
    await asyncio.sleep(1.0)
    body = ""
    try:
        body = await page.inner_text("body")
    except Exception:
        pass
    low = body.lower()
    if "log in or sign up" not in low and "login" not in low.split():
        return True
    # try common login pages
    for path in ("/account", "/login", "/signin", "/auth"):
        try:
            await page.goto(base_url.rstrip("/") + path, timeout=15000, wait_until="domcontentloaded")
            await asyncio.sleep(1.0)
            break
        except Exception:
            continue
    # wait for owner to complete login (no OTP/PIN entry by tool)
    deadline = time.time() + 180
    while time.time() < deadline:
        await asyncio.sleep(3)
        try:
            body = await page.inner_text("body")
        except Exception:
            body = ""
        low = body.lower()
        if "log in or sign up" not in low and "login" not in low.split():
            return True
    return False


async def _set_quantity(page, qty: int) -> None:
    qty = max(1, int(qty))
    # try input/select
    locs = page.locator('input[type="number"], input[aria-label*="quantity" i], input[aria-label*="qty" i], select[aria-label*="quantity" i], select[aria-label*="qty" i]')
    try:
        if await locs.count() > 0:
            el = locs.first
            tag = await el.evaluate("e => e.tagName.toLowerCase()")
            if tag == "select":
                try:
                    await el.select_option(str(qty))
                    return
                except Exception:
                    pass
            else:
                await el.fill(str(qty))
                return
    except Exception:
        pass
    # plus buttons
    plus = page.get_by_role("button", name=re.compile(r"^\s*\+\s*$|increase|plus", re.I))
    try:
        if await plus.count() > 0 and qty > 1:
            for _ in range(qty - 1):
                await plus.first.click()
                await asyncio.sleep(0.25)
    except Exception:
        pass


async def _add_to_cart(page) -> bool:
    btn_selectors = [
        'button:has-text("Add to cart")',
        'button:has-text("Add to bag")',
        'button:has-text("Add to basket")',
        'button:has-text("ADD")',
        'button[aria-label*="add to cart" i]',
        'button[aria-label*="add to bag" i]',
    ]
    btn = await _first_visible(page, btn_selectors, timeout=4000)
    if btn is None:
        # generic: button containing 'add'
        try:
            cand = page.get_by_role("button", name=re.compile(r"add", re.I)).first
            await cand.wait_for(state="visible", timeout=2000)
            btn = cand
        except Exception:
            btn = None
    if btn is None:
        return False
    try:
        await btn.click()
        await asyncio.sleep(1.0)
        return True
    except Exception:
        return False


PAYMENT_KEYWORDS = ["upi", "cvv", "card number", "pay now", "enter pin", "otp", "net banking", "credit card", "debit card"]


def _is_payment_page_text(text: str) -> bool:
    t = text.lower()
    return any(k in t for k in PAYMENT_KEYWORDS)


async def _is_payment_page(page) -> bool:
    try:
        body = (await page.inner_text("body")).lower()
    except Exception:
        body = ""
    url = page.url.lower()
    if any(k in url for k in ("payment", "pay")):
        return True
    return _is_payment_page_text(body)


CONFIRM_KEYWORDS = ["order confirmed", "order placed", "thank you", "success", "order id", "order number", "delivered by", "estimated delivery"]


async def _is_confirmation_page(page) -> bool:
    try:
        body = (await page.inner_text("body")).lower()
    except Exception:
        body = ""
    url = page.url.lower()
    if any(k in url for k in ("success", "confirmation", "order-confirm", "thank")):
        return True
    return any(k in body for k in CONFIRM_KEYWORDS)


async def _goto_cart(page) -> bool:
    cart_selectors = [
        'a[aria-label*="cart" i]',
        'button[aria-label*="cart" i]',
        'a[href*="cart"]',
        'button:has-text("Cart")',
        'a:has-text("Cart")',
    ]
    btn = await _first_visible(page, cart_selectors, timeout=3000)
    if btn is not None:
        try:
            await btn.click()
            await page.wait_for_load_state("domcontentloaded", timeout=15000)
            await asyncio.sleep(0.6)
            return True
        except Exception:
            pass
    base = page.url.split("?")[0]
    # try base origin + /cart
    try:
        origin = page.url.split("/")[0] + "//" + page.url.split("/")[2]
        await page.goto(origin + "/cart", timeout=15000, wait_until="domcontentloaded")
        await asyncio.sleep(0.6)
        return True
    except Exception:
        return False


async def _click_checkout(page) -> bool:
    # click proceed/checkout/address-continue but never pay
    for _ in range(6):
        if await _is_payment_page(page):
            return True
        selectors = [
            'button:has-text("Proceed to pay")',
            'button:has-text("Proceed to checkout")',
            'button:has-text("Proceed to payment")',
            'button:has-text("Checkout")',
            'button:has-text("Place order")',
            'button:has-text("Continue")',
            'button:has-text("Deliver here")',
            'button:has-text("Use this address")',
            'button:has-text("Save and continue")',
            'a:has-text("Checkout")',
        ]
        btn = await _first_visible(page, selectors, timeout=2500)
        if btn is None:
            return await _is_payment_page(page)
        try:
            label = (await btn.inner_text()).strip().lower()
        except Exception:
            label = ""
        if "pay" in label and "proceed" not in label:
            # don't click pure pay buttons
            return await _is_payment_page(page)
        try:
            await btn.click()
            await page.wait_for_load_state("domcontentloaded", timeout=15000)
            await asyncio.sleep(0.8)
        except Exception:
            return await _is_payment_page(page)
    return await _is_payment_page(page)


async def _select_saved_address(page) -> str | None:
    body = ""
    try:
        body = (await page.inner_text("body")).lower()
    except Exception:
        pass
    if any(k in body for k in ("add new address", "add address", "save address")) and "saved" not in body:
        # maybe no saved address
        pass
    # try clicking first saved address radio/card
    addr_selectors = [
        'input[type="radio"]',
        '[data-testid*="address"]',
        'div[class*="address"]',
    ]
    # click deliver/select if present
    for sel in ['button:has-text("Deliver here")', 'button:has-text("Deliver to this address")', 'button:has-text("Select")', 'button:has-text("Use this address")']:
        btn = await _first_visible(page, [sel], timeout=1500)
        if btn is not None:
            try:
                await btn.click()
                await asyncio.sleep(0.6)
                return None
            except Exception:
                pass
    return None


async def _ensure_online_payment(page) -> None:
    # prefer UPI/online if a selector exists; never select COD
    try:
        for sel in ['label:has-text("UPI")', 'label:has-text("Online")', 'label:has-text("Pay online")', 'input[value*="upi" i]']:
            loc = page.locator(sel).first
            await loc.wait_for(state="visible", timeout=1200)
            await loc.click()
            await asyncio.sleep(0.3)
            return
    except Exception:
        pass


async def _place_web_order_async(site: str, items, log_times: dict):
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    url = _normalize_site(site)
    missing = []
    ordered = []
    t0 = time.perf_counter()
    payment_page_time = None

    async with async_playwright() as p:
        context = await p.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            headless=False,
            args=["--start-maximized", "--disable-blink-features=AutomationControlled"],
            viewport={"width": 1280, "height": 800},
        )
        page = await context.new_page()
        await page.goto(url, timeout=20000, wait_until="domcontentloaded")
        await asyncio.sleep(1.0)

        # ensure logged in (owner may need to enter OTP first time)
        logged_in = await _ensure_login(page, url)
        if not logged_in:
            await context.close()
            return {"status": "blocked", "reason": "login", "ordered": ordered, "missing": missing, "payment_page_seconds": None}

        # normalize items
        if isinstance(items, str):
            try:
                items = json.loads(items)
            except Exception:
                items = []
        if not isinstance(items, list):
            items = [items]

        for it in items:
            if isinstance(it, dict):
                name = str(it.get("name") or it.get("item") or it.get("product") or "").strip()
                qty = it.get("quantity") or it.get("qty") or 1
            else:
                s = str(it).strip()
                m = re.search(r"(.+?)\s*[xX*]\s*(\d+)", s)
                if m:
                    name = m.group(1).strip()
                    qty = int(m.group(2))
                else:
                    parts = s.rsplit(" ", 1)
                    if len(parts) == 2 and parts[1].isdigit():
                        name = parts[0].strip()
                        qty = int(parts[1])
                    else:
                        name = s
                        qty = 1
            if not name:
                continue
            try:
                qty = int(qty)
            except Exception:
                qty = 1
            if qty < 1:
                qty = 1

            await page.goto(url, timeout=20000, wait_until="domcontentloaded")
            await asyncio.sleep(0.6)
            ok = await _do_search(page, name, url)
            if not ok:
                missing.append(f"{name} (search failed)")
                continue
            added = await _add_item(page, name, qty)
            if not added:
                if await _out_of_stock(page):
                    missing.append(f"{name} (out of stock)")
                else:
                    missing.append(f"{name} (not found)")
                continue
            ordered.append({"name": name, "quantity": qty})

        # cart -> checkout -> payment
        await _goto_cart(page)
        # address selection attempt
        await _select_saved_address(page)
        # checkout steps until payment page
        await _click_checkout(page)
        # if address page appears again
        await _select_saved_address(page)
        await _click_checkout(page)

        # address check
        try:
            body = (await page.inner_text("body")).lower()
        except Exception:
            body = ""
        if any(k in body for k in ("add new address", "add address", "no saved address", "add delivery address")) and "saved" not in body:
            # blocker
            await context.close()
            return {"status": "blocked", "reason": "address", "ordered": ordered, "missing": missing, "payment_page_seconds": None}

        # ensure online payment route
        await _ensure_online_payment(page)

        if not await _is_payment_page(page):
            # try one more checkout
            await _click_checkout(page)
            await asyncio.sleep(1.0)

        payment_page_time = round(time.perf_counter() - t0, 2)
        log_times["payment_page_seconds"] = payment_page_time

        # wait for owner to pay and confirmation
        deadline = time.time() + 300
        while time.time() < deadline:
            if await _is_confirmation_page(page):
                break
            await asyncio.sleep(2)
        # read confirmation
        try:
            body = await page.inner_text("body")
        except Exception:
            body = ""
        await asyncio.sleep(2)
        await context.close()
        return {
            "status": "done",
            "ordered": ordered,
            "missing": missing,
            "payment_page_seconds": payment_page_time,
            "confirmation_text": body[:4000],
        }


def place_web_order(site: str, items: str) -> str:
    """Place an order on a website using a persistent shopping browser profile.

    site: website name or URL.
    items: list of {name, quantity} or strings like "Kurkure x 2", or a single string.
    Returns a summary including ordered items, missing items, payment-page timing, and confirmation text.
    """
    if isinstance(items, str):
        try:
            import json as _json
            parsed = _json.loads(items)
            if isinstance(parsed, list):
                items = parsed
            else:
                items = [items]
        except Exception:
            items = [x.strip() for x in items.split(",") if x.strip()] or [items]
    if items is None:
        items = []
    log_times = {}
    try:
        result = asyncio.run(_place_web_order_async(site, items, log_times))
    except Exception as e:
        return f"Web order failed: {e}"
    if result.get("status") == "blocked":
        if result.get("reason") == "address":
            return "RUKAWAT: saved address nahi mila site par; address invent nahi kiya. Ordered so far: " + str(result.get("ordered")) + " | Missing: " + str(result.get("missing"))
        if result.get("reason") == "login":
            return "RUKAWAT: login nahi hua; pehle login (OTP owner dale) kar ke session persist karo. Ordered so far: " + str(result.get("ordered")) + " | Missing: " + str(result.get("missing"))
        return "RUKAWAT: " + str(result)
    lines = []
    lines.append(f"site={site}")
    lines.append(f"ordered={result.get('ordered')}")
    lines.append(f"missing={result.get('missing')}")
    lines.append(f"payment_page_seconds={result.get('payment_page_seconds')}")
    lines.append("confirmation_text:")
    lines.append(result.get("confirmation_text", ""))
    return "\n".join(lines)

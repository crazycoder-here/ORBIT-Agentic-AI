"""
web_crawler.py
Autonomous Multi-Tab Chromium Swarm Engine for ORBIT.
Built by Mukul Yadav.
"""

import os
import asyncio
import urllib.parse
from datetime import datetime
from bs4 import BeautifulSoup
from playwright.async_api import async_playwright

RESEARCH_DIR = os.path.join(os.path.expanduser("~"), "Desktop", "ORBIT_Research")
SCREENSHOTS_DIR = os.path.join(RESEARCH_DIR, "Screenshots")
os.makedirs(SCREENSHOTS_DIR, exist_ok=True)


async def _scrape_and_capture(context, url: str, index: int, topic_safe: str) -> dict:
    """Navigates to an article, takes screenshot evidence, and cleans body text."""
    page = await context.new_page()
    intel = {"url": url, "title": "", "text": "", "screenshot": None}

    try:
        print(f"[WEB_SWARM] Agent {index + 1} penetrating: {url}")
        await page.goto(url, timeout=12000, wait_until="domcontentloaded")

        # CINEMATIC EFFECT: Add a slight delay and scroll down to simulate the AI "reading"
        await asyncio.sleep(1.0)
        await page.evaluate("window.scrollBy(0, 800)")
        await asyncio.sleep(1.5)

        # Capture screenshot evidence
        screenshot_filename = f"{topic_safe}_evidence_{index + 1}.png"
        screenshot_path = os.path.join(SCREENSHOTS_DIR, screenshot_filename)
        await page.screenshot(path=screenshot_path, full_page=False)
        intel["screenshot"] = screenshot_path

        # Extract title and scrubbed content
        intel["title"] = await page.title()
        html = await page.content()
        soup = BeautifulSoup(html, "html.parser")

        # Purge clutter, scripts, and navigation chrome
        for noise in soup(["script", "style", "nav", "footer", "header", "aside", "form", "svg"]):
            noise.extract()

        clean_text = soup.get_text(separator=" ", strip=True)
        intel["text"] = clean_text[:4000]

    except Exception as e:
        print(f"[WEB_SWARM] ■■ Agent {index + 1} encountered resistance on {url}: {e}")

    # Notice we DO NOT close the page here anymore.
    # The tabs will stay open on screen until the entire swarm finishes.
    return intel


async def run_autonomous_swarm(query: str, max_tabs: int = 4) -> str:
    """
    Main swarm orchestrator:
    Launches visual Chromium, executes search, harvests multi-source data,
    and writes the dossier to your Desktop.
    """
    topic_safe = "".join(c for c in query if c.isalnum() or c in (" ", "_")).rstrip().replace(" ", "_")
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    print(f"\n[WEB_SWARM] ■ Deploying Autonomous Swarm for: '{query}'")

    async with async_playwright() as p:
        # headless=False shows the browser on screen during testing and filming
        browser = await p.chromium.launch(
            headless=False,
            args=["--start-maximized", "--disable-blink-features=AutomationControlled"]
        )
        context = await browser.new_context(
            viewport={"width": 1280, "height": 720},
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        )

        search_page = await context.new_page()
        encoded_query = urllib.parse.quote(query)
        search_url = f"https://duckduckgo.com/?q={encoded_query}&ia=web"

        print(f"[WEB_SWARM] Opening search grid: {search_url}")
        await search_page.goto(search_url, timeout=15000, wait_until="domcontentloaded")

        # CINEMATIC EFFECT: Scroll down the search page before opening links
        await asyncio.sleep(1.0)
        await search_page.evaluate("window.scrollBy(0, 400)")
        await asyncio.sleep(1.0)

        # Extract top result anchor URLs
        anchors = await search_page.query_selector_all('a[data-testid="result-title-a"], h2 a')
        target_urls = []
        for a in anchors:
            href = await a.get_attribute("href")
            if href and href.startswith("http") and "duckduckgo.com" not in href:
                if href not in target_urls:
                    target_urls.append(href)
                if len(target_urls) >= max_tabs:
                    break

        print(f"[WEB_SWARM] Isolated {len(target_urls)} tier-1 sources. Infiltrating targets...")

        # Process targets sequentially to keep visual tabs on screen during the Short
        harvested_records = []
        for idx, url in enumerate(target_urls):
            record = await _scrape_and_capture(context, url, idx, topic_safe)
            if record["text"]:
                harvested_records.append(record)

        # CINEMATIC EFFECT: Pause for 3 seconds at the very end so the viewer
        # can see all the open tabs at the top of the browser before it closes.
        await asyncio.sleep(3.0)
        await browser.close()

        # Compile the Master Dossier file on Desktop
        dossier_path = os.path.join(RESEARCH_DIR, f"{topic_safe}_Dossier_{timestamp}.txt")
        with open(dossier_path, "w", encoding="utf-8") as f:
            f.write(f"=====================================================\n")
            f.write(f"ORBIT AUTONOMOUS INTELLIGENCE DOSSIER\n")
            f.write(f"TARGET: {query.upper()}\n")
            f.write(f"DATE: {datetime.now().strftime('%B %d, %Y - %H:%M:%S')}\n")
            f.write(f"HARVESTED SOURCES: {len(harvested_records)}\n")
            f.write(f"SCREENSHOT EVIDENCE DIRECTORY: {SCREENSHOTS_DIR}\n")
            f.write(f"=====================================================\n\n")

            for i, rec in enumerate(harvested_records):
                f.write(f"--- [SOURCE {i + 1}]: {rec['title']} ---\n")
                f.write(f"URL: {rec['url']}\n")
                f.write(f"EVIDENCE: {rec['screenshot']}\n\n")
                f.write(f"{rec['text']}\n\n")
                f.write(f"{'=' * 50}\n\n")

        print(f"\n[WEB_SWARM] ✔ Intelligence harvest complete.")
        print(f"[WEB_SWARM] Dossier saved: {dossier_path}")
        print(f"[WEB_SWARM] Screenshots stored: {SCREENSHOTS_DIR}")

    return f"Autonomous web swarm successfully harvested intelligence from {len(harvested_records)} sources and captured screenshot evidence on '{query}', sir."


if __name__ == "__main__":
    # Direct terminal test runner
    test_query = "Quantum Computing Breakthroughs 2026"
    summary = asyncio.run(run_autonomous_swarm(test_query, max_tabs=3))
    print("\nSummary:", summary)
# Fast research helper (re-export for compatibility)
from research_fast import search_fast, fast_research, research_fast as research_fast_fn

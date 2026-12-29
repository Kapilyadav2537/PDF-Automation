#!/usr/bin/env python3
"""Download filtered PYQs from fresources.tech using an authenticated browser session.

Why this approach:
- fresources now hides paper links behind authenticated pages.
- Subject pages expose paper cards as /file/?fileId=... links.
- Each file page exposes the real downloadable URL in __NEXT_DATA__.props.pageProps.url.

The script opens a browser, lets you log in, reads paper names first, and only
downloads resources that match the requested branch/subject filters.
"""

import os
import re
import sys
import json
import time
import importlib
import logging
import argparse
import urllib.parse
from dataclasses import dataclass
from typing import List, Optional

requests = None
BeautifulSoup = None


def ensure_http_dependencies():
    """Load requests + beautifulsoup4 at runtime, installing if missing."""
    global requests, BeautifulSoup
    if requests is not None and BeautifulSoup is not None:
        return

    try:
        requests = importlib.import_module("requests")
        bs4 = importlib.import_module("bs4")
        BeautifulSoup = bs4.BeautifulSoup
        return
    except ModuleNotFoundError:
        pass

    print("[!] Required modules not found. Installing requests and beautifulsoup4...")
    import subprocess
    subprocess.check_call([sys.executable, "-m", "pip", "install", "requests", "beautifulsoup4"])

    requests = importlib.import_module("requests")
    bs4 = importlib.import_module("bs4")
    BeautifulSoup = bs4.BeautifulSoup

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - [%(levelname)s] - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout)
    ]
)
logger = logging.getLogger("fresources_downloader")

# Constants
BASE_URL = "https://fresources.tech"
DEFAULT_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
    "Connection": "keep-alive"
}

def save_response_content(response, destination):
    """Write binary stream response to destination file with a simple console progress indicator."""
    CHUNK_SIZE = 32768
    total_size = int(response.headers.get('content-length', 0))
    bytes_downloaded = 0
    
    with open(destination, "wb") as f:
        for chunk in response.iter_content(CHUNK_SIZE):
            if chunk:  # filter out keep-alive new chunks
                f.write(chunk)
                bytes_downloaded += len(chunk)
                if total_size > 0:
                    percent = (bytes_downloaded / total_size) * 100
                    print(f"\rDownloading: {percent:.1f}% ({bytes_downloaded}/{total_size} bytes)", end="")
                else:
                    print(f"\rDownloading: {bytes_downloaded} bytes...", end="")
        print() # Newline after completion

def sanitize_filename(name):
    """Remove special characters and convert spaces to underscores for clean filenames."""
    name = re.sub(r'[\\/*?:"<>|]', "", name)
    name = re.sub(r'\s+', "_", name.strip())
    return name


def normalize_spaces(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


@dataclass
class PaperCard:
    title: str
    file_page_url: str


@dataclass
class DownloadablePaper:
    title: str
    direct_url: str
    resource_type: str

class FresourcesDownloader:
    def __init__(
        self,
        subject_url: str,
        output_dir: str,
        branch_keyword: str,
        subject_keywords: List[str],
        headless: bool,
        list_only: bool,
        wait_seconds: int,
    ):
        self.subject_url = subject_url
        self.output_dir = output_dir
        self.branch_keyword = branch_keyword.strip().lower()
        self.subject_keywords = [k.strip().lower() for k in subject_keywords if k.strip()]
        self.headless = headless
        self.list_only = list_only
        self.wait_seconds = wait_seconds

        ensure_http_dependencies()
        self.session = requests.Session()
        self.session.headers.update(DEFAULT_HEADERS)

    def download_direct_resource(self, resource_url: str, subject_name: str, file_name: str) -> bool:
        """Download one resolved direct file URL (usually Azure blob PDF)."""
        subject_dir = os.path.join(self.output_dir, sanitize_filename(subject_name))
        os.makedirs(subject_dir, exist_ok=True)

        clean_file_name = sanitize_filename(file_name)
        if not clean_file_name.lower().endswith(".pdf"):
            clean_file_name += ".pdf"

        file_path = os.path.join(subject_dir, clean_file_name)

        if os.path.exists(file_path):
            logger.info(f"File already exists, skipping: {clean_file_name}")
            return True

        logger.info(f"Downloading '{clean_file_name}' for subject '{subject_name}'...")
        
        try:
            response = self.session.get(resource_url, stream=True, timeout=15)
            if response.status_code == 200:
                save_response_content(response, file_path)
                logger.info(f"Successfully downloaded to {file_path}")
                time.sleep(1)
                return True
            else:
                logger.warning(f"Failed download with status code {response.status_code} for URL: {resource_url}")

        except Exception as e:
            logger.error(f"Error downloading {resource_url}: {e}")

        return False

    def _title_matches_filters(self, title: str) -> bool:
        """Keep only papers relevant to target branch + subject based on card title."""
        title_norm = normalize_spaces(title).lower()

        if not title_norm:
            return False

        # Reject explicit other-branch tags if present in title.
        known_branch_tags = {"it", "se", "ece", "me", "ee", "ce", "ep", "bt"}
        for tag in known_branch_tags:
            if tag == self.branch_keyword:
                continue
            if re.search(rf"\b{re.escape(tag)}\b", title_norm):
                return False

        branch_match = bool(re.search(rf"\b{re.escape(self.branch_keyword)}\b", title_norm))
        subject_match = any(k in title_norm for k in self.subject_keywords)

        # Strict: must match branch or subject keyword.
        return branch_match or subject_match

    def _extract_nav_subject_label(self, html: str) -> str:
        soup = BeautifulSoup(html, "html.parser")
        text = soup.get_text(" ", strip=True)
        # Best-effort extraction of labels like: COE - OOP
        match = re.search(r"\b([A-Z]{2,5}\s*-\s*[A-Za-z0-9+ .&-]{2,40})\b", text)
        return normalize_spaces(match.group(1)) if match else "COE"

    def _collect_cards_and_urls_with_playwright(self) -> tuple[str, List[DownloadablePaper]]:
        """Open authenticated pages via Playwright and resolve direct URLs for matching paper cards."""
        try:
            playwright_sync_api = importlib.import_module("playwright.sync_api")
            sync_playwright = playwright_sync_api.sync_playwright
        except ModuleNotFoundError:
            logger.error("Playwright is not installed. Run: pip install playwright && playwright install chromium")
            return "COE", []

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=self.headless)
            context = browser.new_context()
            page = context.new_page()

            logger.info("Opening subject page...")
            page.goto(self.subject_url, wait_until="domcontentloaded", timeout=60000)

            def fetch_cards_raw() -> List[dict]:
                page.evaluate(
                    """
                    () => {
                        const btns = Array.from(document.querySelectorAll('button'));
                        const papersBtn = btns.find(b => (b.textContent || '').trim().toLowerCase() === 'papers');
                        if (papersBtn) papersBtn.click();
                    }
                    """
                )
                page.wait_for_timeout(self.wait_seconds * 1000)
                return page.evaluate(
                    """
                    () => Array.from(document.querySelectorAll('a[href^="/file/"]')).map(a => ({
                        title: (a.querySelector('h3')?.textContent || a.textContent || '').trim(),
                        href: a.getAttribute('href')
                    }))
                    """
                )

            cards_raw = fetch_cards_raw()

            if ("/auth" in page.url or len(cards_raw) == 0) and not self.headless:
                logger.info("No paper cards found yet. Please ensure you are logged in, then press ENTER.")
                input("Press ENTER after login to continue...")
                page.goto(self.subject_url, wait_until="domcontentloaded", timeout=60000)
                cards_raw = fetch_cards_raw()

            subject_label = self._extract_nav_subject_label(page.content())

            cards: List[PaperCard] = []
            for item in cards_raw:
                title = normalize_spaces(item.get("title", ""))
                href = item.get("href", "")
                if not href.startswith("/file/"):
                    continue
                cards.append(PaperCard(title=title, file_page_url=urllib.parse.urljoin(BASE_URL, href)))

            filtered_cards = [c for c in cards if self._title_matches_filters(c.title)]
            logger.info(f"Found {len(cards)} papers on page, {len(filtered_cards)} matched your filters.")

            resolved: List[DownloadablePaper] = []
            for idx, card in enumerate(filtered_cards, 1):
                logger.info(f"Resolving direct URL [{idx}/{len(filtered_cards)}]: {card.title}")
                page.goto(card.file_page_url, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(500)

                next_data_text: Optional[str] = page.evaluate(
                    """
                    () => {
                        const el = document.querySelector('#__NEXT_DATA__');
                        return el ? el.textContent : null;
                    }
                    """
                )

                if not next_data_text:
                    logger.warning(f"Skipping '{card.title}': __NEXT_DATA__ not found.")
                    continue

                try:
                    next_data = json.loads(next_data_text)
                except json.JSONDecodeError:
                    logger.warning(f"Skipping '{card.title}': invalid __NEXT_DATA__ JSON.")
                    continue

                page_props = next_data.get("props", {}).get("pageProps", {})
                direct_url = page_props.get("url")
                res_type = page_props.get("type", "Unknown")

                if not direct_url:
                    logger.warning(f"Skipping '{card.title}': no direct download URL found.")
                    continue

                resolved.append(
                    DownloadablePaper(
                        title=card.title,
                        direct_url=direct_url,
                        resource_type=res_type,
                    )
                )

            context.close()
            browser.close()

            return subject_label, resolved

    def start(self):
        """Main routine: collect filtered paper links from browser, then download files."""
        logger.info("Starting authenticated paper scrape...")
        subject_label, papers = self._collect_cards_and_urls_with_playwright()

        if not papers:
            logger.warning("No matching downloadable papers found.")
            return

        logger.info(f"Resolved {len(papers)} direct downloadable URLs.")

        if self.list_only:
            logger.info("List-only mode enabled. No files will be downloaded.")
            for i, p in enumerate(papers, 1):
                logger.info(f"[{i}] {p.title} ({p.resource_type}) -> {p.direct_url}")
            return

        success_count = 0
        for idx, paper in enumerate(papers, 1):
            logger.info(f"[{idx}/{len(papers)}] Processing '{paper.title}'...")
            success = self.download_direct_resource(
                resource_url=paper.direct_url,
                subject_name=subject_label,
                file_name=paper.title,
            )
            if success:
                success_count += 1

        logger.info(f"Download complete! Successfully downloaded {success_count}/{len(papers)} papers.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Download filtered COE/CSE sem-3 PYQs from fresources subject pages."
    )
    parser.add_argument(
        "--subject-url",
        default="https://fresources.tech/subject?branchId=63066b909cbab109372b82b0&courseId=",
        help="Authenticated subject page URL on fresources."
    )
    parser.add_argument(
        "--branch-keyword",
        default="co",
        help="Branch token to match in titles (e.g. co for COE)."
    )
    parser.add_argument(
        "--subject-keywords",
        default="oop,oops,object oriented",
        help="Comma-separated subject keywords used for title matching."
    )
    parser.add_argument(
        "-o", "--output-dir",
        default="./fresources_pyqs",
        help="Output directory path. Default: ./fresources_pyqs"
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run browser headless (not recommended for first run/login)."
    )
    parser.add_argument(
        "--list-only",
        action="store_true",
        help="Only list matched papers and direct URLs, do not download files."
    )
    parser.add_argument(
        "--wait-seconds",
        type=int,
        default=2,
        help="Wait time after switching to Papers tab."
    )

    args = parser.parse_args()

    subject_keywords = [x.strip() for x in args.subject_keywords.split(",") if x.strip()]

    downloader = FresourcesDownloader(
        subject_url=args.subject_url,
        output_dir=args.output_dir,
        branch_keyword=args.branch_keyword,
        subject_keywords=subject_keywords,
        headless=args.headless,
        list_only=args.list_only,
        wait_seconds=args.wait_seconds,
    )
    downloader.start()

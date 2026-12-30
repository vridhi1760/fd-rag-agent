"""
FD Rate Scraper
----------------
Scrapes fixed deposit rates from multiple Indian banks, normalizes tenure
periods into day ranges, saves a local backup (CSV + JSON), and upserts
into Supabase.

Database structure:

banks
-----
id
name

fd_rates
--------
id
bank_id
tenure_label
tenure_days_min
tenure_days_max
general_rate
senior_rate
scraped_at

Unique constraint:
(bank_id, tenure_label)

Run manually:
    python scrape_fd_rates.py
"""

import os
import re
import csv
import json
import time
import logging
from collections import Counter
from datetime import datetime, timezone

from dotenv import load_dotenv
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from webdriver_manager.chrome import ChromeDriverManager

from supabase import create_client


# ============================================================================
# CONFIG
# ============================================================================

load_dotenv()

SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")

if not SUPABASE_URL:
    raise RuntimeError("SUPABASE_URL is missing from .env")

if not SUPABASE_KEY:
    raise RuntimeError("SUPABASE_KEY is missing from .env")


BACKUP_DIR = "backups"

# Every bank here offers FDs from 7 days to 10 years. A scrape counts as
# complete only if its slabs cover that whole range.
MIN_TENURE_DAYS = 7
MAX_TENURE_DAYS = 3650
os.makedirs(BACKUP_DIR, exist_ok=True)


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[
        logging.FileHandler("scrape.log"),
        logging.StreamHandler()
    ]
)

log = logging.getLogger("fd_scraper")


# ============================================================================
# TENURE NORMALIZATION
# ============================================================================
def normalize_tenure(tenure_str):
    """
    Convert messy tenure labels into approximate day ranges.

    We use:
        1 year  = 365 days
        1 month = 30 days

    This is for normalized database searching, not financial calculation.
    """

    if not tenure_str:
        return None, None

    text = str(tenure_str).lower().strip()

    text = text.replace("–", "-")
    text = text.replace("—", "-")

    # Strip parenthetical content entirely. Labels like
    # "2 Years 11 Months (35 months)" restate the SAME duration inside
    # the parentheses rather than adding to it — parsing both would
    # double-count. The parenthetical is redundant, so just drop it.
    text = re.sub(r"\([^)]*\)", " ", text)

    text = re.sub(r"\bmonths?\b", "month", text)
    text = re.sub(r"\bmths?\b", "month", text)
    text = re.sub(r"\byears?\b", "year", text)
    text = re.sub(r"\byrs?\b", "year", text)
    text = re.sub(r"\bdays?\b", "day", text)

    # FIX: detect EXCLUSIVE boundaries before they get collapsed into a
    # generic "to" separator below. "less than" / a lone "<" mean the
    # upper bound is exclusive (e.g. "less than 1 year" excludes day
    # 365, so max_days must end up at 364, not 365). A lone ">" means
    # the lower bound is exclusive (e.g. ">2 Years" excludes day 730,
    # so min_days must end up at 731). "<=", "=<", ">=", "=>" are
    # INCLUSIVE and must NOT be flagged — the negative lookarounds below
    # keep those two-character forms from tripping the single-char check.
    upper_exclusive = bool(re.search(r"less\s+than", text)) or \
        bool(re.search(r"(?<![<=])<(?!=)", text))
    lower_exclusive = bool(re.search(r"(?<![>=])>(?!=)", text))

    text = re.sub(r"\bup\s*to\b", "to", text)
    text = re.sub(r"\bupto\b", "to", text)
    text = re.sub(r"\bless\s+than\b", "to", text)

    if "and above" in text:
        text = text.replace("and above", "to 100 year")
    if "above" in text:
        text = text.replace("above", "to 100 year")

    # Comparison symbols become a "to" separator instead of being
    # deleted outright. Deleting them (old behavior) merges both sides
    # into one unsplit blob — e.g. "90 days <= 6 months" became
    # "90 day 6 month" with no separator at all, so the parser silently
    # picked only one number. Turning "<=" into "to" preserves it as an
    # actual range boundary. (Exclusivity was already captured above,
    # before this collapse — this step only fixes up the separator.)
    text = text.replace("<=", " to ")
    text = text.replace("=<", " to ")
    text = text.replace(">=", " to ")
    text = text.replace("=>", " to ")
    text = text.replace("<", " to ")
    text = text.replace(">", " to ")
    text = text.replace("=", "")

    text = re.sub(r"\s+", " ", text).strip()

    # Collapse any run of repeated "to" separators into one. This
    # commonly happens now that both words ("less than") and symbols
    # ("<", ">=") get converted to "to" — e.g. an original "to <" becomes
    # "to to", or "to less than" becomes "to to". A single generic
    # collapse handles every such combination instead of needing a
    # separate special-case regex per phrase.
    text = re.sub(r"(?:\bto\b\s*){2,}", "to ", text).strip()

    raw_parts = re.split(r"\s*(?:to|-)\s*", text)

    # Remember whether the range was "upper-bound only" (e.g. original
    # "less than 1 year" -> "to 1 year" -> raw_parts = ["", "1 year"])
    # BEFORE filtering out empty fragments, so we don't lose that
    # min=0 semantic once the empty string is dropped. This only
    # matters when exactly one real fragment remains after filtering.
    leading_empty = len(raw_parts) > 0 and raw_parts[0].strip() == ""
    parts = [p for p in raw_parts if p.strip()]

    def parse_fragment(fragment):
        """
        Parse a single fragment which may contain MULTIPLE unit words
        (e.g. "2 year 11 month") — all matching year/month/day values
        are summed, not just the first one found.

        Returns (explicit_days, units_found, bare_number):
          - explicit_days: summed day-equivalent if any unit word was
            found in the fragment, else None
          - units_found: set of unit types found, e.g. {'year'},
            {'year', 'month'}, or empty set if none
          - bare_number: the raw numeric value if NO unit word was
            found at all (a genuinely unit-less number), else None
        """
        fragment = fragment.strip()

        years = re.findall(r"(\d+(?:\.\d+)?)\s*year", fragment)
        months = re.findall(r"(\d+(?:\.\d+)?)\s*month", fragment)
        days = re.findall(r"(\d+(?:\.\d+)?)\s*day", fragment)

        units_found = set()
        total = 0.0

        if years:
            units_found.add("year")
            total += sum(float(y) for y in years) * 365
        if months:
            units_found.add("month")
            total += sum(float(m) for m in months) * 30
        if days:
            units_found.add("day")
            total += sum(float(d) for d in days)

        if units_found:
            return total, units_found, None

        number_match = re.search(r"\d+(?:\.\d+)?", fragment)
        if number_match:
            return None, set(), float(number_match.group())

        return None, set(), None

    def resolve(explicit_days, units_found, bare_number, sibling_units):
        """Turn a parsed fragment into a concrete day count."""
        if explicit_days is not None:
            return int(explicit_days)

        if bare_number is None:
            return None

        # A unit-less bare number needs a sensible interpretation.
        # Large bare numbers (roughly > 31) in an FD-tenure context are
        # almost always already expressed in days — e.g. "185 to < 1
        # Year", where 185 clearly means 185 days, not 185 years.
        # Small bare numbers (<= 31) are plausibly meant in the same
        # unit as the sibling fragment — e.g. ">2 to 3 Years", where
        # the "2" means 2 years, matching the sibling's "year" unit.
        if bare_number > 31:
            return int(bare_number)

        if len(sibling_units) == 1:
            unit = next(iter(sibling_units))
            if unit == "year":
                return int(bare_number * 365)
            if unit == "month":
                return int(bare_number * 30)
            return int(bare_number)  # sibling unit is 'day'

        # No reliable signal to borrow from — safest default is to
        # treat the bare number as already being in days.
        return int(bare_number)

    if len(parts) == 0:
        min_days = max_days = None

    elif len(parts) == 1:
        explicit_days, units_found, bare_number = parse_fragment(parts[0])
        d = resolve(explicit_days, units_found, bare_number, set())
        if leading_empty:
            # "less than X" style — no explicit lower bound.
            min_days, max_days = 0, d
        else:
            min_days, max_days = d, d

    else:
        d0, u0, b0 = parse_fragment(parts[0])
        d1, u1, b1 = parse_fragment(parts[-1])

        min_days = resolve(d0, u0, b0, u1)
        max_days = resolve(d1, u1, b1, u0)

    if min_days is None and max_days is not None:
        min_days = 0
    if max_days is None and min_days is not None:
        max_days = min_days

    # FIX: apply the exclusivity adjustments detected earlier, now that
    # both boundaries have been resolved to concrete integer days.
    # "less than Y" / "< Y"  -> max_days should be Y - 1
    # "> X"                  -> min_days should be X + 1
    if upper_exclusive and max_days is not None:
        max_days -= 1
    if lower_exclusive and min_days is not None:
        min_days += 1

    return min_days, max_days
def normalize_pnb_tenure(tenure_str):
    """
    PNB-specific FD tenure normalization.

    PNB uses exact day boundaries mixed with years/months.

    Examples:
        1 Year
            -> 365, 365

        > 1 Year to 389 Days
            -> 366, 389

        390 Days
            -> 390, 390

        391 Days to 443 Days
            -> 391, 443

        667 Days to 2 Years
            -> 667, 730

        >2 Years to 3 Years
            -> 731, 1095

        >3 Years to 1203 Days
            -> 1096, 1203

        >5 Years to 10 Years
            -> 1826, 3650

    Assumption:
        1 year = 365 days
        1 month = 30 days
    """

    if not tenure_str:
        return None, None

    text = str(tenure_str).strip().lower()

    text = text.replace("–", "-")
    text = text.replace("—", "-")

    text = re.sub(r"\s+", " ", text).strip()

    # Normalize units
    text = re.sub(
        r"\byears?\b",
        "year",
        text
    )

    text = re.sub(
        r"\bmonths?\b",
        "month",
        text
    )

    text = re.sub(
        r"\bdays?\b",
        "day",
        text
    )

    # Normalize spacing around >
    text = re.sub(
        r">\s*",
        ">",
        text
    )

    # "7 to 14 Days" writes the unit once, for both sides. Copy it onto
    # the lower bound. Numbers above 31 are already days ("180 to 1 Year").
    def add_lower_unit(match):
        number, upper, unit = match.groups()
        lower_unit = "day" if float(number) > 31 else unit
        return f"{number} {lower_unit} to {upper}"

    text = re.sub(
        r"(\d+(?:\.\d+)?) to ([<>]?\s*\d+(?:\.\d+)?\s*(year|month|day)\b)",
        add_lower_unit,
        text
    )

    # ------------------------------------------------------------
    # Convert one duration into days
    # ------------------------------------------------------------

    def to_days(value):

        value = value.strip()

        total = 0

        year_match = re.search(
            r"(\d+(?:\.\d+)?)\s*year",
            value
        )

        month_match = re.search(
            r"(\d+(?:\.\d+)?)\s*month",
            value
        )

        day_match = re.search(
            r"(\d+(?:\.\d+)?)\s*day",
            value
        )

        if year_match:
            total += (
                float(year_match.group(1))
                * 365
            )

        if month_match:
            total += (
                float(month_match.group(1))
                * 30
            )

        if day_match:
            total += float(
                day_match.group(1)
            )

        if total:
            return int(total)

        return None

    # ------------------------------------------------------------
    # > X to Y
    #
    # Example:
    # >2 Years to 3 Years
    # ------------------------------------------------------------

    match = re.match(
        r"^>\s*(.*?)\s+to\s+(.*?)$",
        text
    )
    if match:
        lower_text = match.group(1).strip()
        upper_text = match.group(2).strip()

    # --------------------------------------------------------
    # PNB sometimes writes:
    #
    # >2 to 3 Years
    #
    # The unit "Years" belongs to BOTH sides.
    #
    # Convert:
    # >2
    # to:
    # >2 Years
    # --------------------------------------------------------

        if not re.search(
            r"\b(year|month|day)\b",
            lower_text
        ):

            unit_match = re.search(
                r"\b(year|month|day)\b",
                upper_text
            )

            if unit_match:

                lower_text = (
                    lower_text
                    + " "
                    + unit_match.group(1)
                )

        lower_days = to_days(
            lower_text
        )
    
        upper_days = to_days(
            upper_text
        )
    
        if (
            lower_days is None
            or upper_days is None
        ):
    
            log.warning(
                f"PNB: could not normalize "
                f"tenure '{tenure_str}' "
                f"(lower='{lower_text}', "
                f"upper='{upper_text}')"
            )
    
            return None, None
    
        return (
            lower_days + 1,
            upper_days
        )

    # ------------------------------------------------------------
    # X to < Y
    # ------------------------------------------------------------

    match = re.match(
        r"^(.*?)\s+to\s+<\s*(.*?)$",
        text
    )

    if match:

        lower_days = to_days(
            match.group(1)
        )

        upper_days = to_days(
            match.group(2)
        )

        if (
            lower_days is None
            or upper_days is None
        ):
            return None, None

        return (
            lower_days,
            upper_days - 1
        )
    # ------------------------------------------------------------
    # X to > Y   (exclusive UPPER bound written on the right side)
    #
    # Example:
    # 304 Days to >1 Year
    #   -> lower = 304, upper = 365 - 1 = 364
    #
    # Must come before the generic "X to Y" branch below, or that
    # branch will match first and swallow the ">" without adjusting.
    # ------------------------------------------------------------
 
    match = re.match(
        r"^(.*?)\s+to\s+>\s*(.*?)$",
        text
    )
 
    if match:
 
        lower_days = to_days(
            match.group(1)
        )
 
        upper_days = to_days(
            match.group(2)
        )
 
        if (
            lower_days is None
            or upper_days is None
        ):
            return None, None
 
        return (
            lower_days,
            upper_days - 1
        )

    # ------------------------------------------------------------
    # X to Y
    #
    # Example:
    # 391 Days to 443 Days
    # ------------------------------------------------------------

    match = re.match(
        r"^(.*?)\s+to\s+(.*?)$",
        text
    )

    if match:

        lower_days = to_days(
            match.group(1)
        )

        upper_days = to_days(
            match.group(2)
        )

        if (
            lower_days is None
            or upper_days is None
        ):
            return None, None

        return (
            lower_days,
            upper_days
        )

    # ------------------------------------------------------------
    # Single duration
    # ------------------------------------------------------------

    days = to_days(text)

    if days is not None:
        return days, days

    log.warning(
        f"PNB: unable to normalize tenure "
        f"'{tenure_str}'"
    )

    return None, None
# ============================================================================
# RATE PARSING
# ============================================================================

def safe_float(text, field_name="rate"):
    """
    Safely extract a numeric interest rate.

    Examples:

        "6.50%"           -> 6.5
        "6.5%*"           -> 6.5
        "6.5% HIGHEST"   -> 6.5
        "7.25"            -> 7.25

    Returns None if no numeric value can be found.
    """

    if text is None:
        return None

    text = str(text).strip()

    # Find first decimal number.
    match = re.search(
        r"\d+(?:\.\d+)?",
        text
    )

    if not match:
        log.warning(
            f"Could not parse {field_name} from '{text}'"
        )
        return None

    try:
        value = float(match.group())

        # Basic sanity check.
        # FD rates above this are almost certainly malformed extraction.
        if value < 0 or value > 100:
            log.warning(
                f"Suspicious {field_name}: {value} from '{text}'"
            )
            return None

        return value

    except ValueError:
        log.warning(
            f"Could not parse {field_name} from '{text}'"
        )
        return None
# ============================================================================
# SELENIUM DRIVER
# ============================================================================

def get_driver():

    options = Options()

    options.add_argument("--headless=new")  # newer headless mode, less detectable than old --headless
    options.add_argument("--disable-gpu")
    options.add_argument("--window-size=1920,1080")

    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")

    # --------------------------------------------------------------
    # Anti-bot-detection hardening.
    #
    # HDFC's site sits behind CloudFront/WAF and returns a 403 for the
    # default Selenium fingerprint (navigator.webdriver=true, missing
    # real-browser headers, headless rendering signature). These flags
    # plus a realistic user-agent make headless Chrome much harder to
    # distinguish from a normal browser.
    # --------------------------------------------------------------
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)
    options.add_argument(
        "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    )

    service = Service(
        ChromeDriverManager().install()
    )

    driver = webdriver.Chrome(
        service=service,
        options=options
    )

    # Hide the navigator.webdriver flag before any page JS can check it.
    driver.execute_cdp_cmd(
        "Page.addScriptToEvaluateOnNewDocument",
        {
            "source": (
                "Object.defineProperty(navigator, 'webdriver', "
                "{get: () => undefined})"
            )
        }
    )

    return driver


# ============================================================================
# ICICI BANK
# ============================================================================

def scrape_icici(driver):

    bank = "ICICI Bank"

    url = (
        "https://www.icicibank.com/"
        "personal-banking/deposits/fixed-deposit/"
        "fd-interest-rates"
    )

    driver.get(url)

    time.sleep(5)

    driver.execute_script(
        "window.scrollTo(0, 500);"
    )

    time.sleep(2)

    # --------------------------------------------------------
    # Retail scope:
    # Select "Less than 3 Cr"
    # --------------------------------------------------------

    try:

        tab_button = WebDriverWait(
            driver,
            10
        ).until(
            EC.element_to_be_clickable(
                (
                    By.XPATH,
                    "//*[contains(text(), 'Less than') "
                    "and contains(text(), 'Cr')]"
                )
            )
        )

        # A normal click fails when the sticky page header covers the button.
        driver.execute_script("arguments[0].click();", tab_button)

        time.sleep(2)

    except Exception as e:

        log.warning(
            f"{bank}: could not click "
            f"'Less than 3 Cr' tab. "
            f"Using currently visible table. Error: {e}"
        )

    # --------------------------------------------------------
    # Find visible table
    # --------------------------------------------------------

    tables = driver.find_elements(
        By.CSS_SELECTOR,
        "div.table table"
    )

    target_table = next(
        (
            table
            for table in tables
            if table.is_displayed()
        ),
        None
    )

    if target_table is None:

        raise ValueError(
            f"{bank}: could not find "
            "a visible FD rate table"
        )

    rows = target_table.find_elements(
        By.TAG_NAME,
        "tr"
    )

    results = []

    for row in rows:

        try:

            cells = row.find_elements(
                By.TAG_NAME,
                "td"
            )

            if len(cells) < 3:
                continue

            tenure = " ".join(
                cells[0].text.split()
            )

            general_rate = cells[1].text.strip()
            senior_rate = cells[2].text.strip()

            if (
                tenure
                and general_rate
                and senior_rate
            ):
                if "tax saver" in tenure.lower():
                    log.info(f"{bank}: skipping out-of-scope row '{tenure}' (Tax Saver FD)")
                    continue  # or `pass`/skip-append, depending on where you insert this

                results.append({
                    "bank": bank,
                    "tenure_label": tenure,
                    "general_rate": general_rate,
                    "senior_rate": senior_rate
                })

        except Exception as e:

            log.debug(
                f"{bank}: skipped row: {e}"
            )

    return results


# ============================================================================
# KOTAK MAHINDRA BANK
# ============================================================================

def scrape_kotak(driver):

    bank = "Kotak Mahindra Bank"

    url = (
        "https://www.kotak.com/en/"
        "personal-banking/deposits/fixed-deposit/"
        "fixed-deposit-interest-rate.html"
    )

    driver.get(url)

    time.sleep(3)

    driver.execute_script(
        "window.scrollTo("
        "0, document.body.scrollHeight/3"
        ");"
    )

    time.sleep(1)

    table = WebDriverWait(
        driver,
        15
    ).until(
        EC.presence_of_element_located(
            (
                By.CSS_SELECTOR,
                "table.table_1"
            )
        )
    )

    rows = table.find_elements(
        By.TAG_NAME,
        "tr"
    )

    results = []

    for row in rows[3:]:

        try:

            cells = row.find_elements(
                By.CLASS_NAME,
                "td_wht"
            )

            if len(cells) < 5:
                continue

            tenure = cells[0].text.strip()
            general_rate = cells[1].text.strip()
            senior_rate = cells[3].text.strip()

            if any(
                unit in tenure.lower()
                for unit in [
                    "day",
                    "month",
                    "year"
                ]
            ):

                results.append({
                    "bank": bank,
                    "tenure_label": tenure,
                    "general_rate": general_rate,
                    "senior_rate": senior_rate
                })

        except Exception as e:

            log.debug(
                f"{bank}: skipped row: {e}"
            )

    return results


# ============================================================================
# SBI
# ============================================================================

def parse_sbi_cells(cells):
    """
    Return (tenure, general rate, senior rate) from one SBI table row.

    SBI shows 3 columns normally, and 5 when a rate change is announced:
        tenure | general | senior
        tenure | old general | new general | old senior | new senior
    Returns None for any other shape, such as a title row.
    """

    rate_columns = {3: (1, 2), 5: (2, 4)}.get(len(cells))

    if rate_columns is None:
        return None

    cells = [" ".join(cell.replace("*", "").split()) for cell in cells]
    general, senior = rate_columns

    return cells[0], cells[general], cells[senior]


def scrape_sbi(driver):

    bank = "SBI"

    url = (
        "https://sbi.bank.in/web/"
        "interest-rates/deposit-rates/"
        "retail-domestic-term-deposits"
    )

    driver.get(url)

    time.sleep(3)

    driver.execute_script(
        "window.scrollTo("
        "0, document.body.scrollHeight/3"
        ");"
    )

    time.sleep(1)

    table = WebDriverWait(
        driver,
        10
    ).until(
        EC.presence_of_element_located(
            (
                By.CSS_SELECTOR,
                ".table-responsive table"
            )
        )
    )

    rows = table.find_elements(
        By.TAG_NAME,
        "tr"
    )

    results = []

    for row in rows[1:]:

        try:

            cells = row.find_elements(
                By.TAG_NAME,
                "td"
            )

            parsed = parse_sbi_cells([cell.text for cell in cells])

            if parsed is None:
                continue

            tenure, general_rate, senior_rate = parsed

            if any(
                unit in tenure.lower()
                for unit in [
                    "day",
                    "month",
                    "year"
                ]
            ):

                results.append({
                    "bank": bank,
                    "tenure_label": tenure,
                    "general_rate": general_rate,
                    "senior_rate": senior_rate
                })

        except Exception as e:

            log.debug(
                f"{bank}: skipped row: {e}"
            )

    return results


# ============================================================================
# PUNJAB NATIONAL BANK
# ============================================================================

def scrape_pnb(driver):

    bank = "Punjab National Bank"

    url = (
        "https://pnb.bank.in/"
        "Interest-Rates-Deposit.html"
    )

    driver.get(url)

    time.sleep(5)

    driver.execute_script(
        "window.scrollTo(0, 500);"
    )

    time.sleep(2)

    table = driver.find_element(
        By.CSS_SELECTOR,
        "#fa-tab132 .responsive-table"
    )

    rows_data = driver.execute_script(
        """
        var table = arguments[0];

        var rows =
            table.getElementsByTagName('tr');

        var result = [];

        for (
            var i = 0;
            i < rows.length;
            i++
        ) {

            var cells =
                rows[i].getElementsByTagName('td');

            if (cells.length >= 5) {

                result.push({
                    tenure:
                        cells[1].textContent.trim(),

                    general_rate:
                        cells[2].textContent.trim(),

                    senior_rate:
                        cells[3].textContent.trim()
                });

            }
        }

        return result;
        """,
        table
    )

    results = []

    for row in rows_data:

        tenure = (
            row["tenure"]
            .replace("**", "")
            .replace("*", "")
            .strip()
        )

        if any(
            unit in tenure.lower()
            for unit in [
                "day",
                "month",
                "year"
            ]
        ):

            results.append({
                "bank": bank,
                "tenure_label": tenure,
                "general_rate":
                    row["general_rate"],
                "senior_rate":
                    row["senior_rate"],
                "tenure_normalizer": "pnb"
            })

    return results


# ============================================================================
# HDFC BANK
# ============================================================================
def scrape_hdfc(driver):

    bank = "HDFC Bank"

    url = "https://www.hdfc.bank.in/fixed-deposit/fd-interest-rate"

    log.info(f"{bank}: opening {url}")

    driver.get(url)

    try:
        WebDriverWait(driver, 25).until(
            EC.presence_of_element_located(
                (
                    By.XPATH,
                    "//th[contains(translate(@aria-label, "
                    "'ABCDEFGHIJKLMNOPQRSTUVWXYZ', "
                    "'abcdefghijklmnopqrstuvwxyz'), 'crore')]"
                )
            )
        )
        log.info(f"{bank}: rate table header detected, proceeding")
    except Exception as e:
        log.error(f"{bank}: rate table header never appeared within 25s: {e}")
        raise ValueError(f"{bank}: FD rate table did not load in time")


    # Scroll through the page so lazy-loaded content is rendered.
    driver.execute_script(
        "window.scrollTo(0, document.body.scrollHeight / 3);"
    )

    time.sleep(3)

    # ============================================================
    # FIND THE HDFC < 3 CRORE TABLE
    # ============================================================

    tables = driver.find_elements(
        By.TAG_NAME,
        "table"
    )

    log.info(
        f"{bank}: found {len(tables)} HTML tables"
    )

    target_table = None

    for index, table in enumerate(tables):

        try:

            # Look specifically at TH elements.
            headers = table.find_elements(
                By.CSS_SELECTOR,
                "thead th"
            )

            header_values = []

            for header in headers:

                text = header.text.strip()

                aria = header.get_attribute(
                    "aria-label"
                )

                if text:
                    header_values.append(text)

                if aria:
                    header_values.append(aria)

            log.info(
                f"{bank}: table {index} headers: "
                f"{header_values}"
            )

            # ----------------------------------------------------
            # Identify the exact table from the HTML structure
            # shown in your DevTools screenshot.
            # ----------------------------------------------------

            has_tenure_bucket = any(
                "tenure bucket"
                in value.lower()
                for value in header_values
            )

            has_less_than_3_crore = any(
                "< 3 crore"
                in value.lower()
                for value in header_values
            )

            if (
                has_tenure_bucket
                and has_less_than_3_crore
            ):

                target_table = table

                log.info(
                    f"{bank}: FOUND < 3 CRORE TABLE "
                    f"at index {index}"
                )

                break

        except Exception as e:

            log.warning(
                f"{bank}: error inspecting "
                f"table {index}: {e}"
            )

    # ============================================================
    # SAFETY CHECK
    # ============================================================

    if target_table is None:

        log.error(
            f"{bank}: could not find < 3 Crore table"
        )

        # Very useful debugging output:
        # print the headers of every table.
        log.error(
            f"{bank}: dumping table headers "
            "for debugging..."
        )

        for index, table in enumerate(tables):

            try:

                headers = table.find_elements(
                    By.CSS_SELECTOR,
                    "th"
                )

                header_texts = [
                    h.text.strip()
                    for h in headers
                    if h.text.strip()
                ]

                log.error(
                    f"TABLE {index}: "
                    f"{header_texts}"
                )

            except Exception:
                pass

        raise ValueError(
            f"{bank}: could not find "
            "< 3 Crore FD table"
        )

    # ============================================================
    # EXTRACT TBODY ROWS
    # ============================================================

    rows = target_table.find_elements(
        By.CSS_SELECTOR,
        "tbody tr"
    )

    log.info(
        f"{bank}: found {len(rows)} data rows "
        "inside < 3 Crore table"
    )

    results = []

    for row_index, row in enumerate(rows):

        try:

            cells = row.find_elements(
                By.TAG_NAME,
                "td"
            )

            # We expect:
            #
            # td[0] = tenure
            # td[1] = regular rate
            # td[2] = senior citizen rate
            #

            if len(cells) < 3:

                log.warning(
                    f"{bank}: row {row_index} "
                    f"has only {len(cells)} cells"
                )

                continue

            tenure = " ".join(
                cells[0].text.split()
            )

            general_rate = " ".join(
                cells[1].text.split()
            )

            senior_rate = " ".join(
                cells[2].text.split()
            )

            # ----------------------------------------------------
            # Ignore non-tenure rows
            # ----------------------------------------------------

            if not any(
                unit in tenure.lower()
                for unit in [
                    "day",
                    "days",
                    "month",
                    "months",
                    "year",
                    "years"
                ]
            ):

                continue

            # ----------------------------------------------------
            # Parse rates
            # ----------------------------------------------------

            general_value = safe_float(
                general_rate,
                "HDFC general rate"
            )

            senior_value = safe_float(
                senior_rate,
                "HDFC senior rate"
            )

            if general_value is None:

                log.warning(
                    f"{bank}: skipping row "
                    f"{row_index}: invalid general "
                    f"rate '{general_rate}'"
                )

                continue

            if senior_value is None:

                log.warning(
                    f"{bank}: skipping row "
                    f"{row_index}: invalid senior "
                    f"rate '{senior_rate}'"
                )

                continue

            # ----------------------------------------------------
            # Store
            # ----------------------------------------------------

            results.append({

                "bank": bank,

                "tenure_label": tenure,

                "general_rate": general_rate,

                "senior_rate": senior_rate,

            })

        except Exception as e:

            log.warning(
                f"{bank}: failed parsing row "
                f"{row_index}: {e}"
            )

    # ============================================================
    # FINAL VALIDATION
    # ============================================================

    if not results:

        raise ValueError(
            f"{bank}: found the < 3 Crore table "
            "but extracted zero valid rows"
        )

    log.info(
        f"{bank}: SUCCESS — extracted "
        f"{len(results)} FD rate rows"
    )

    # Print first few rows for verification.
    for row in results[:10]:

        log.info(
            f"{bank}: "
            f"{row['tenure_label']} | "
            f"{row['general_rate']} | "
            f"{row['senior_rate']}"
        )

    return results
# ============================================================================
# SCRAPER REGISTRY
# ============================================================================

SCRAPERS = {

    "ICICI Bank":
        scrape_icici,

    "Kotak Mahindra Bank":
        scrape_kotak,

    "SBI":
        scrape_sbi,

    "Punjab National Bank":
        scrape_pnb,

    "HDFC Bank":
        scrape_hdfc,
}


# ============================================================================
# RUN ALL SCRAPERS
# ============================================================================

def run_all_scrapers():

    driver = get_driver()

    all_rows = []
    failed_banks = []

    try:

        for bank_name, scraper_fn in SCRAPERS.items():

            try:

                log.info(
                    f"Scraping {bank_name}..."
                )

                rows = scraper_fn(driver)

                if not rows:

                    log.warning(
                        f"{bank_name}: scraper "
                        "returned 0 rows"
                    )

                    failed_banks.append(
                        bank_name
                    )

                else:

                    log.info(
                        f"{bank_name}: "
                        f"{len(rows)} rows scraped"
                    )

                    all_rows.extend(rows)

            except Exception as e:

                log.error(
                    f"{bank_name}: FAILED — {e}"
                )

                failed_banks.append(
                    bank_name
                )

    finally:

        driver.quit()

    if failed_banks:

        log.warning(
            "Banks that failed or returned "
            f"no data: {failed_banks}"
        )

    return all_rows


# ============================================================================
# PROCESS RAW ROWS
# ============================================================================

def process_rows(raw_rows):

    """
    Normalize tenure and rates.

    IMPORTANT:
    We keep 'bank' here because it is useful for the
    local JSON/CSV backup.

    During Supabase upload, 'bank' is converted into
    'bank_id'.
    """

    scraped_at = (
        datetime.now(timezone.utc)
        .isoformat()
    )

    processed = []

    for row in raw_rows:
        
        if row.get("tenure_normalizer") == "pnb":
            min_days, max_days = normalize_pnb_tenure(
                row["tenure_label"]
                )
        else:
            min_days, max_days = normalize_tenure(
                row["tenure_label"]
                )

        general_rate = safe_float(
            row["general_rate"],
            "general_rate"
        )

        senior_rate = safe_float(
            row["senior_rate"],
            "senior_rate"
        )

        if (
            min_days is None
            or general_rate is None
        ):

            log.warning(
                f"Skipping unparsable row: {row}"
            )

            continue

        processed.append({

            # Used for local backup.
            "bank":
                row["bank"],

            "tenure_label":
                row["tenure_label"],

            "tenure_days_min":
                min_days,

            "tenure_days_max":
                max_days,

            "general_rate":
                general_rate,

            "senior_rate":
                senior_rate,

            "scraped_at":
                scraped_at,
        })

    return processed


# ============================================================================
# LOCAL BACKUP
# ============================================================================

def save_local_backup(rows):

    """
    Always write a local copy before touching the DB.
    """

    timestamp = datetime.now().strftime(
        "%Y%m%d_%H%M%S"
    )

    json_path = os.path.join(
        BACKUP_DIR,
        f"fd_rates_{timestamp}.json"
    )

    csv_path = os.path.join(
        BACKUP_DIR,
        f"fd_rates_{timestamp}.csv"
    )

    # JSON
    with open(
        json_path,
        "w",
        encoding="utf-8"
    ) as f:

        json.dump(
            rows,
            f,
            indent=2,
            ensure_ascii=False
        )

    # CSV
    if rows:

        with open(
            csv_path,
            "w",
            newline="",
            encoding="utf-8"
        ) as f:

            writer = csv.DictWriter(
                f,
                fieldnames=rows[0].keys()
            )

            writer.writeheader()
            writer.writerows(rows)

    log.info(
        f"Local backup saved: "
        f"{json_path}, {csv_path}"
    )


# ============================================================================
# GET BANK ID
# ============================================================================

def get_bank_id(supabase, bank_name):
    """
    Find the bank's ID from the banks table.

    Expected banks table:

        id
        name
    """

    result = (
        supabase
        .table("banks")
        .select("id")
        .eq("name", bank_name)
        .limit(1)
        .execute()
    )

    if result.data:

        return result.data[0]["id"]

    # Bank doesn't exist yet.
    # Create it.
    log.info(
        f"Bank '{bank_name}' "
        "not found. Creating it..."
    )

    insert_result = (
        supabase
        .table("banks")
        .insert({
            "name": bank_name
        })
        .execute()
    )

    if not insert_result.data:

        raise RuntimeError(
            f"Could not create bank: "
            f"{bank_name}"
        )

    return insert_result.data[0]["id"]


# ============================================================================
# UPLOAD TO SUPABASE
# ============================================================================

def is_complete_scrape(rows):
    """True if the slabs cover 7 days to 10 years with no gap or overlap."""

    slabs = sorted((row["tenure_days_min"], row["tenure_days_max"]) for row in rows)

    return (
        bool(slabs)
        and slabs[0][0] == MIN_TENURE_DAYS
        and slabs[-1][1] == MAX_TENURE_DAYS
        and all(
            start == previous_end + 1
            for (_, previous_end), (start, _) in zip(slabs, slabs[1:])
        )
    )


def prune_stale_rates(supabase, bank_id, bank_name, scraped_at, fresh_rows):
    """
    Delete a bank's rows that this run did not refresh (slabs the bank has
    renamed or withdrawn), so the agent never quotes them.

    Skipped if the fresh slabs have gaps or overlaps. Comparing row counts
    does not work: banks do merge slabs (PNB went from 23 to 19).
    """

    if not is_complete_scrape(fresh_rows):
        log.warning(
            f"{bank_name}: the scraped slabs do not cover 7 days to 10 "
            "years exactly once. Keeping the old rows; check the scraper."
        )
        return

    deleted = (
        supabase
        .table("fd_rates")
        .delete()
        .eq("bank_id", bank_id)
        .lt("scraped_at", scraped_at)
        .execute()
        .data
    )

    for row in deleted:
        log.info(f"{bank_name}: removed stale slab '{row['tenure_label']}'")


def banks_with_skipped_rows(raw_rows, processed_rows):
    """Banks where at least one scraped row could not be parsed."""

    raw = Counter(row["bank"] for row in raw_rows)
    processed = Counter(row["bank"] for row in processed_rows)

    return {bank for bank in raw if processed[bank] < raw[bank]}


def upload_to_supabase(rows, no_prune=frozenset()):

    """
    Upload processed FD rates, then remove each bank's stale rows.

    Banks in no_prune, and banks with a failed upload, keep their old rows.

    IMPORTANT:

    Python backup:
        bank

    Supabase fd_rates:
        bank_id

    This matches the actual database schema.
    """

    supabase = create_client(
        SUPABASE_URL,
        SUPABASE_KEY
    )

    success = 0
    failed = 0

    # Cache bank IDs so we don't query the banks
    # table for every single FD rate.
    bank_ids = {}
    saved = {}
    failed_banks = set()

    for row in rows:

        try:

            bank_name = row["bank"]

            # ------------------------------------------------
            # Get bank ID
            # ------------------------------------------------

            if bank_name not in bank_ids:

                bank_ids[bank_name] = get_bank_id(
                    supabase,
                    bank_name
                )

            bank_id = bank_ids[
                bank_name
            ]

            # ------------------------------------------------
            # Prepare database row
            # ------------------------------------------------

            db_row = {

                "bank_id":
                    bank_id,

                "tenure_label":
                    row["tenure_label"],

                "tenure_days_min":
                    row["tenure_days_min"],

                "tenure_days_max":
                    row["tenure_days_max"],

                "general_rate":
                    row["general_rate"],

                "senior_rate":
                    row["senior_rate"],

                "scraped_at":
                    row["scraped_at"],
            }

            # ------------------------------------------------
            # Upsert
            # ------------------------------------------------

            (
                supabase
                .table("fd_rates")
                .upsert(
                    db_row,
                    on_conflict=(
                        "bank_id,tenure_label"
                    )
                )
                .execute()
            )

            success += 1
            saved.setdefault(bank_name, []).append(row)

            log.info(
                f"Saved: "
                f"{bank_name} / "
                f"{row['tenure_label']}"
            )

        except Exception as e:

            failed += 1
            failed_banks.add(row.get("bank"))

            log.error(
                f"Supabase upload failed for "
                f"{row.get('bank')} / "
                f"{row.get('tenure_label')}: "
                f"{e}"
            )

    for bank_name, fresh_rows in saved.items():

        if bank_name in failed_banks or bank_name in no_prune:
            log.warning(
                f"{bank_name}: some rows were not saved, "
                "so stale rows were kept"
            )
            continue

        try:
            prune_stale_rates(
                supabase,
                bank_ids[bank_name],
                bank_name,
                rows[0]["scraped_at"],
                fresh_rows
            )
        except Exception as e:
            log.error(f"{bank_name}: could not remove stale rows: {e}")

    log.info(
        "Supabase upload complete: "
        f"{success} succeeded, "
        f"{failed} failed"
    )


# ============================================================================
# MAIN
# ============================================================================

def main():

    log.info(
        "Starting FD rate scrape run"
    )

    # --------------------------------------------------------
    # 1. Scrape
    # --------------------------------------------------------

    raw_rows = run_all_scrapers()

    if not raw_rows:

        log.error(
            "No raw rows were scraped. "
            "Aborting."
        )

        return

    # --------------------------------------------------------
    # 2. Process
    # --------------------------------------------------------

    processed_rows = process_rows(
        raw_rows
    )

    if not processed_rows:

        log.error(
            "No rows were successfully "
            "parsed. Aborting upload."
        )

        return

    # --------------------------------------------------------
    # 3. Save local backup
    # --------------------------------------------------------

    save_local_backup(
        processed_rows
    )

    # --------------------------------------------------------
    # 4. Upload to Supabase
    # --------------------------------------------------------

    upload_to_supabase(
        processed_rows,
        no_prune=banks_with_skipped_rows(raw_rows, processed_rows)
    )

    # --------------------------------------------------------
    # 5. Done
    # --------------------------------------------------------

    log.info(
        "Run complete: "
        f"{len(processed_rows)} rows processed."
    )


# ============================================================================
# ENTRY POINT
# ============================================================================

if __name__ == "__main__":
    main()
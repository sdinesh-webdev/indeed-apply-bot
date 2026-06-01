import asyncio
import sqlite3
import random
import time
from playwright.async_api import async_playwright
from playwright_stealth import Stealth
from dotenv import load_dotenv
import os

load_dotenv()

# ============================================================
# CONFIGURE YOUR SEARCH HERE
# ============================================================
SEARCH_QUERY = "javascript developer"  # Job title to search for
SEARCH_LOCATIONS = [
    "Raipur, Chhattisgarh",
    "Remote",
    "Hyderabad, Telangana",
    "Bengaluru, Karnataka",
    "Bhilai, Chhattisgarh",
   
]
MAX_APPLICATIONS = 10  # Max jobs to apply per session (across all locations)
# ============================================================


# --- DB Setup ---
def init_db():
    conn = sqlite3.connect("jobs.db")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS applied_jobs (
            id TEXT PRIMARY KEY,
            title TEXT,
            company TEXT,
            applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()
    return conn


def already_applied(conn, job_id):
    return conn.execute(
        "SELECT 1 FROM applied_jobs WHERE id = ?", (job_id,)
    ).fetchone() is not None


def mark_applied(conn, job_id, title, company):
    conn.execute(
        "INSERT INTO applied_jobs VALUES (?, ?, ?, CURRENT_TIMESTAMP)",
        (job_id, title, company)
    )
    conn.commit()


# --- Human-like delays ---
def human_delay(min_s=1.5, max_s=4.0):
    time.sleep(random.uniform(min_s, max_s))


async def human_delay_async(min_s=1.5, max_s=4.0):
    await asyncio.sleep(random.uniform(min_s, max_s))


async def wait_for_cloudflare(page, label=""):
    """
    Wait for Cloudflare to resolve.
    - JS challenge ("Just a moment..."): waits automatically.
    - Interactive checkbox ("Verify you are human"): pauses for manual solve.
    """
    notified = False
    for _ in range(60):  # up to 2 minutes
        title = await page.title()
        url = page.url

        # Detect by URL token or page title
        is_cf = "__cf_chl" in url or "moment" in title.lower()

        # Also check for the Turnstile iframe element
        if not is_cf:
            try:
                turnstile = await page.query_selector('iframe[src*="challenges.cloudflare.com"]')
                is_cf = turnstile is not None
            except Exception:
                pass

        if not is_cf:
            return  # Page is clean

        if not notified:
            loc = f" on {label}" if label else ""
            print(f"\n[ACTION REQUIRED] Cloudflare challenge detected{loc}.")
            print("[ACTION REQUIRED] Please click 'Verify you are human' in the browser.")
            print("[ACTION REQUIRED] Bot will continue automatically once solved...\n")
            notified = True
        else:
            print("[WAIT] Still waiting for Cloudflare to clear...")

        await asyncio.sleep(2)

    print("[WARN] Cloudflare did not resolve in 2 minutes. Attempting to continue...")


# --- Main Bot ---
async def run_bot():
    conn = init_db()

    async with async_playwright() as p:
        # Persistent context: saves cookies/session across runs
        USER_DATA_DIR = os.path.join(os.getcwd(), "indeed_user_data")

        context = await p.chromium.launch_persistent_context(
            user_data_dir=USER_DATA_DIR,
            headless=False,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
            ],
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1366, "height": 768},
            locale="en-US",
        )

        page = context.pages[0] if context.pages else await context.new_page()
        await Stealth().apply_stealth_async(page)

        # --- Login Check ---
        await page.goto("https://secure.indeed.com/auth", wait_until="domcontentloaded")
        await asyncio.sleep(4)

        def is_on_auth_page(url):
            return (
                "secure.indeed.com/auth" in url
                or "accounts.google.com" in url
                or "oauth" in url
            )

        if is_on_auth_page(page.url):
            print("\n--- MANUAL LOGIN REQUIRED ---")
            print("Please log in using Google (or any method) in the browser window.")
            print("You have up to 5 minutes. The bot will continue automatically after login.\n")
            for _ in range(150):
                await asyncio.sleep(2)
                if not is_on_auth_page(page.url):
                    break
            else:
                print("Warning: Login timed out. Attempting to continue anyway...")
            print("Login detected! Proceeding...\n")
        else:
            print("\n[OK] Already logged in (saved session). Skipping login.\n")

        await human_delay_async(2, 3)

        applied_count = 0  # Shared counter across all locations

        # ---- Loop over every location ----
        for location_idx, location in enumerate(SEARCH_LOCATIONS):
            if applied_count >= MAX_APPLICATIONS:
                print(f"\n[DONE] Reached session limit of {MAX_APPLICATIONS}. Stopping.")
                break

            print(f"\n{'='*55}")
            print(f"[LOCATION {location_idx+1}/{len(SEARCH_LOCATIONS)}] {location}")
            print(f"{'='*55}")

            # Navigate to Indeed (use in.indeed.com for India-based users)
            print("Going to Indeed homepage...")
            try:
                if page.is_closed():
                    raise Exception("Page is closed")
                await page.goto("https://in.indeed.com", wait_until="domcontentloaded")
            except Exception:
                alive = [p for p in context.pages if not p.is_closed()]
                if alive:
                    page = alive[0]
                else:
                    page = await context.new_page()
                    await Stealth().apply_stealth_async(page)
                await page.goto("https://in.indeed.com", wait_until="domcontentloaded")
            
            await wait_for_cloudflare(page, "homepage")
            await human_delay_async(2, 4)

            # Type into search boxes like a human
            try:
                what_box = page.locator('#text-input-what, input[name="q"]').first
                await what_box.wait_for(state="visible", timeout=10000)
                await what_box.click()
                await what_box.fill("")
                await what_box.type(SEARCH_QUERY, delay=80)
                await human_delay_async(0.5, 1.2)

                where_box = page.locator('#text-input-where, input[name="l"]').first
                await where_box.wait_for(state="visible", timeout=5000)
                await where_box.click()
                await where_box.fill("")
                await where_box.type(location, delay=80)
                await human_delay_async(0.5, 1.2)

                await page.keyboard.press("Enter")
                print(f"[SEARCH] '{SEARCH_QUERY}' in '{location}'...")
            except Exception as e:
                # Fallback to direct URL on in.indeed.com
                print(f"Search box not found ({e}), using URL fallback...")
                search_url = (
                    f"https://in.indeed.com/jobs"
                    f"?q={SEARCH_QUERY.replace(' ', '+')}"
                    f"&l={location.replace(' ', '+')}&filter=0"
                )
                await page.goto(search_url, wait_until="domcontentloaded")

            await wait_for_cloudflare(page, "results page")
            print(f"URL: {page.url}")

            # Wait for job cards to appear
            try:
                await page.wait_for_selector('[data-jk]', timeout=25000)
            except Exception:
                print(f"[WARN] No job cards found for '{location}'. Saving screenshot...")
                await page.screenshot(path=f"no_jobs_{location_idx}.png")
                print(f"  Page title: {await page.title()}")
                continue

            # Collect visible job IDs via JavaScript
            job_ids = await page.evaluate("""
                () => {
                    const cards = document.querySelectorAll('[data-jk]');
                    return Array.from(cards)
                        .filter(c => c.offsetParent !== null)
                        .map(c => c.getAttribute('data-jk'))
                        .filter(Boolean);
                }
            """)
            print(f"Found {len(job_ids)} job cards.\n")

            # Save URL so we can recover if main page gets lost
            job_list_url = page.url

            # ---- Apply to each job ----
            for job_id in job_ids:
                if applied_count >= MAX_APPLICATIONS:
                    print("Reached session limit. Stopping.")
                    break

                if already_applied(conn, job_id):
                    print(f"  Skipping {job_id} -- already applied")
                    continue

                # --- Verify main page is still alive before each job ---
                try:
                    _ = page.url
                except Exception:
                    # Main page was lost — try to recover from context
                    print("  [WARN] Main page lost, attempting recovery...")
                    await asyncio.sleep(2)
                    try:
                        if page.is_closed():
                            raise Exception("Closed")
                        await page.goto(job_list_url, wait_until="domcontentloaded")
                    except Exception:
                        alive = [p for p in context.pages if not p.is_closed()]
                        if alive:
                            page = alive[0]
                        else:
                            page = await context.new_page()
                            await Stealth().apply_stealth_async(page)
                        await page.goto(job_list_url, wait_until="domcontentloaded")
                        
                    await wait_for_cloudflare(page, "recovery")
                    await human_delay_async(2, 3)

                # Click the job card
                try:
                    card = page.locator(f'[data-jk="{job_id}"]').first
                    await card.scroll_into_view_if_needed()
                    await card.click()
                    await human_delay_async(2, 4)
                except Exception as e:
                    print(f"  [WARN] Could not click job {job_id}: {e}")
                    continue

                # Read title and company from the detail pane
                try:
                    title = await page.locator(
                        'h2[data-testid="jobsearch-JobInfoHeader-title"], '
                        'h1.jobsearch-JobInfoHeader-title'
                    ).first.inner_text(timeout=5000)
                except Exception:
                    title = "Unknown"

                try:
                    company = await page.locator(
                        '[data-testid="inlineHeader-companyName"], '
                        '[data-testid="company-name"]'
                    ).first.inner_text(timeout=5000)
                except Exception:
                    company = "Unknown"

                print(f"Checking: {title.strip()} @ {company.strip()}")

                # Check if job is hidden
                try:
                    is_hidden = await page.locator('button:has-text("Job hidden")').locator("visible=true").count()
                    if is_hidden > 0:
                        print("  Skipping -- job is marked as hidden")
                        continue
                except Exception:
                    pass

                # Look for Easy Apply button
                try:
                    apply_btn = page.locator(
                        '#indeedApplyButton, button:has-text("Apply now"), '
                        'button:has-text("Easy Apply")'
                    ).first
                    await apply_btn.wait_for(state="visible", timeout=5000)
                except Exception:
                    print("  Skipping -- no Easy Apply button")
                    continue

                # The apply form may open as a popup/new tab OR as an iframe.
                # We wait briefly for a popup; if none comes, fall back to iframe/page.
                apply_page = None
                try:
                    async with page.expect_popup(timeout=4000) as popup_info:
                        await apply_btn.click()
                    apply_page = await popup_info.value
                    await apply_page.wait_for_load_state("domcontentloaded")
                    print("  [INFO] Apply form opened in a new popup/tab.")
                except Exception:
                    # No popup — click normally and work with the current page
                    try:
                        await apply_btn.click()
                    except Exception:
                        pass
                    apply_page = None
                    print("  [INFO] Apply form is embedded (iframe/modal) on this page.")

                await human_delay_async(2, 3)

                # Determine working page for apply form
                active_page = apply_page if apply_page else page

                def get_apply_frame(pg):
                    """Return the smartapply iframe frame inside a given page, or None."""
                    for frame in pg.frames:
                        if "smartapply.indeed.com" in frame.url or "indeedapply" in frame.url:
                            return frame
                    return None

                # Handle multi-step apply modal (up to 15 steps)
                applied_this_job = False
                for _step in range(15):
                    await human_delay_async(1.5, 2.5)

                    # Check if active_page is still open
                    try:
                        _ = active_page.url
                    except Exception:
                        print("  [WARN] Apply page was closed unexpectedly. Stopping.")
                        break

                    # Find the apply iframe inside the active page
                    apply_frame = get_apply_frame(active_page)

                    # Build targets: check all frames in the active_page, plus the active_page itself
                    targets_to_try = []
                    for i, frame in enumerate(active_page.frames):
                        targets_to_try.append((f"frame-{i}", frame))
                    targets_to_try.append(("active_page", active_page))

                    if apply_page:
                        for i, frame in enumerate(page.frames):
                            targets_to_try.append((f"main_page_frame-{i}", frame))

                    btn_found = False
                    for target_name, target in targets_to_try:
                        try:
                            # Broad locator to catch Continue/Submit/Review buttons
                            next_btn = target.locator(
                                'button[data-testid="inline-apply-submit-button"], '
                                'button:has-text("Continue"), '
                                'button:has-text("Review your application"), '
                                'button:has-text("Submit your application"), '
                                'button:has-text("Submit"), '
                                'button:has-text("Save and continue"), '
                                'a.ia-continueButton, '
                                'button.ia-continueButton, '
                                'div[role="button"]:has-text("Continue")'
                            ).locator("visible=true").first

                            await next_btn.wait_for(state="visible", timeout=3000)
                            
                            # --- Auto-fill Experience Questions ---
                            try:
                                # Give form a moment to render after button appears
                                await asyncio.sleep(1.0)
                                inputs = await target.locator('input, textarea, select').all()
                                for inp in inputs:
                                    is_hidden = await inp.evaluate("el => el.type === 'hidden' || el.style.display === 'none' || el.style.opacity === '0' || el.disabled")
                                    if is_hidden: continue
                                    
                                    val = await inp.evaluate("el => el.value")
                                    if not val:
                                        text = await inp.evaluate('''el => {
                                            let parent = el.parentElement;
                                            for(let i=0; i<8; i++) {
                                                if (parent && parent.innerText && parent.innerText.length > 10) {
                                                    return parent.innerText.toLowerCase();
                                                }
                                                if (parent) parent = parent.parentElement;
                                            }
                                            return "";
                                        }''')
                                        if 'experience' in text or 'years' in text or 'how many' in text:
                                            print(f"  [Auto-Fill] Entering '1' for experience question (in {target_name}). Text matched: {repr(text[:30])}...")
                                            await inp.scroll_into_view_if_needed()
                                            await inp.fill("1", force=True)
                                            await human_delay_async(0.5, 1.0)
                            except Exception as e:
                                print(f"  [Auto-Fill Error] {e}")

                            btn_text = await next_btn.inner_text()
                            if not btn_text:
                                btn_text = "Continue"

                            print(f"  [Step {_step+1}] Clicking '{btn_text.strip()}' (in {target_name})")
                            await next_btn.scroll_into_view_if_needed()
                            await next_btn.click(force=True)
                            await human_delay_async(2.0, 3.5)
                            btn_found = True

                            if "Submit" in btn_text or "submit" in btn_text.lower():
                                mark_applied(conn, job_id, title.strip(), company.strip())
                                applied_count += 1
                                applied_this_job = True
                                print(f"  [APPLIED] ({applied_count}/{MAX_APPLICATIONS} total)")
                            break  # Button clicked — move to next step
                        except Exception:
                            continue  # Try next target

                    if applied_this_job:
                        break

                    if not btn_found:
                        print(f"  [Step {_step+1}] No action button found. Stopping modal loop.")
                        break

                # ---- Handle popup teardown safely ----
                # Navigate popup to blank first so closing it doesn't affect main page
                if apply_page:
                    try:
                        await apply_page.goto("about:blank", wait_until="commit", timeout=3000)
                    except Exception:
                        pass
                    try:
                        await apply_page.close()
                    except Exception:
                        pass
                    # Give browser a moment to settle after popup close
                    await asyncio.sleep(1)

                # Bring main search-results page back to front / verify it's alive
                try:
                    await page.bring_to_front()
                except Exception:
                    # Main page gone — recover
                    print("  [WARN] Main page closed after popup. Recovering...")
                    await asyncio.sleep(2)
                    try:
                        if page.is_closed():
                            raise Exception("Closed")
                        await page.goto(job_list_url, wait_until="domcontentloaded")
                    except Exception:
                        alive = [p for p in context.pages if not p.is_closed()]
                        if alive:
                            page = alive[0]
                        else:
                            page = await context.new_page()
                            await Stealth().apply_stealth_async(page)
                        await page.goto(job_list_url, wait_until="domcontentloaded")
                        
                    await human_delay_async(2, 3)

                print("  Waiting before next application...")
                await human_delay_async(5, 12)

        await context.close()
        print(f"\n[DONE] Session complete. Applied to {applied_count} jobs.")


if __name__ == "__main__":
    asyncio.run(run_bot())
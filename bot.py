"""Bot Playwright untuk presensi otomatis di SPADA UPNYK."""

import argparse
import json
import logging
import os
import re
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import Page, TimeoutError as PlaywrightTimeout, sync_playwright

BASE_DIR = Path(__file__).resolve().parent
SESSIONS_DIR = BASE_DIR / "sessions"
LOGS_DIR = BASE_DIR / "logs"
STATE_FILE = SESSIONS_DIR / "state.json"
DONE_FILE = LOGS_DIR / "done_today.json"
JADWAL_FILE = BASE_DIR / "jadwal.json"

SESSIONS_DIR.mkdir(exist_ok=True)
LOGS_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOGS_DIR / "presensi.log", encoding="utf-8"),
        logging.StreamHandler(),
    ],
)
log = logging.getLogger("spada-bot")


def load_config() -> tuple[str, str, str, bool]:
    """Muat konfigurasi kredensial dan mode headless dari .env."""
    load_dotenv(BASE_DIR / ".env")
    base_url = os.getenv("SPADA_BASE_URL", "https://spada.upnyk.ac.id").rstrip("/")
    email = os.getenv("SPADA_EMAIL", "").strip()
    password = os.getenv("SPADA_PASSWORD", "").strip()
    headless = os.getenv("HEADLESS", "true").strip().lower() in ("1", "true", "yes")
    if not email or not password:
        raise RuntimeError("SPADA_EMAIL dan SPADA_PASSWORD wajib diisi di file .env")
    return base_url, email, password, headless


def load_schedules() -> list[dict]:
    """Baca daftar jadwal kuliah dari jadwal.json."""
    with JADWAL_FILE.open("r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get("schedules", [])


def save_screenshot(page: Page, tag: str) -> Path:
    """Simpan screenshot bukti ke folder logs/."""
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_tag = re.sub(r"[^A-Za-z0-9_-]+", "_", tag)
    path = LOGS_DIR / f"{safe_tag}_{ts}.png"
    page.screenshot(path=str(path), full_page=True)
    log.info("Screenshot disimpan: %s", path.name)
    return path


def is_logged_in(page: Page) -> bool:
    """Periksa apakah sesi browser saat ini sudah login ke SPADA."""
    url = page.url.lower()
    if "/login/" in url:
        return False
    body_text = page.locator("body").inner_text(timeout=5000)
    if "web page blocked" in body_text.lower():
        raise RuntimeError("Akses ke SPADA diblokir oleh firewall/WAF server (Web Page Blocked).")
    if page.locator("input[name='username'], #username").count() > 0:
        return False
    return page.locator(".usermenu, a[href*='logout.php'], #page-my-index").count() > 0


def ensure_login(page: Page, base_url: str, email: str, password: str) -> None:
    """Buka dashboard SPADA dan login ulang jika sesi belum aktif."""
    page.goto(f"{base_url}/my/", wait_until="domcontentloaded", timeout=30000)
    if is_logged_in(page):
        log.info("Sesi login masih aktif.")
        return

    log.info("Melakukan login ke %s ...", base_url)
    page.goto(f"{base_url}/login/index.php", wait_until="domcontentloaded", timeout=30000)
    page.locator("input[name='username'], #username").first.fill(email)
    page.locator("input[name='password'], #password").first.fill(password)
    page.locator("#loginbtn, button[type='submit'], input[type='submit']").first.click()
    page.wait_for_load_state("domcontentloaded", timeout=30000)

    if not is_logged_in(page):
        save_screenshot(page, "login_failed")
        raise RuntimeError("Login gagal. Periksa kembali SPADA_EMAIL dan SPADA_PASSWORD di .env.")
    log.info("Login berhasil.")


def open_attendance_page(page: Page, base_url: str, item: dict) -> None:
    """Arahkan browser ke halaman modul presensi mata kuliah."""
    direct_url = (item.get("url_presensi") or "").strip()
    if direct_url:
        log.info("Membuka URL presensi langsung: %s", direct_url)
        page.goto(direct_url, wait_until="domcontentloaded", timeout=30000)
        return

    kode = item["kode"]
    kelas = item["kelas"]
    matkul = item["matkul"]
    log.info("Mencari course %s (%s)...", matkul, kelas)
    if "/my/" not in page.url.lower():
        page.goto(f"{base_url}/my/", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(1000)

    candidates = page.locator(f"a:has-text('{matkul}')")
    if candidates.count() == 0:
        candidates = page.locator(f"a:has-text('{kode}')")

    if candidates.count() == 0:
        raise RuntimeError(f"Course {matkul} ({kode}) tidak ditemukan di dashboard.")

    chosen = candidates.first
    for idx in range(candidates.count()):
        txt = candidates.nth(idx).inner_text()
        if kelas.lower() in txt.lower():
            chosen = candidates.nth(idx)
            break

    chosen.click()
    page.wait_for_load_state("domcontentloaded", timeout=30000)

    att_link = page.locator(
        "a[href*='mod/attendance/view.php'], a:has-text('Presensi'), a:has-text('Attendance')"
    ).first
    if att_link.count() == 0:
        raise RuntimeError(f"Aktivitas Presensi tidak ditemukan di course {matkul}.")
    att_link.click()
    page.wait_for_load_state("domcontentloaded", timeout=30000)


def skip_if_already_attended() -> bool:
    """Baca pengaturan SKIP_IF_ALREADY_ATTENDED dari .env."""
    load_dotenv(BASE_DIR / ".env")
    return os.getenv("SKIP_IF_ALREADY_ATTENDED", "true").strip().lower() in ("1", "true", "yes")


def already_attended_today(kode: str) -> bool:
    """Periksa apakah mata kuliah ini sudah tercatat presensi hari ini."""
    if not DONE_FILE.exists():
        return False
    try:
        data = json.loads(DONE_FILE.read_text(encoding="utf-8"))
        today = datetime.now().strftime("%Y-%m-%d")
        return kode in data.get(today, [])
    except Exception:
        return False


def mark_attended_today(kode: str) -> None:
    """Simpan catatan bahwa mata kuliah ini sudah presensi hari ini."""
    today = datetime.now().strftime("%Y-%m-%d")
    try:
        data = json.loads(DONE_FILE.read_text(encoding="utf-8")) if DONE_FILE.exists() else {}
    except Exception:
        data = {}
    items = set(data.get(today, []))
    items.add(kode)
    data = {today: sorted(items)}
    DONE_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def submit_attendance(page: Page, kode: str) -> bool:
    """Klik tombol Submit attendance, pilih Hadir/Present, dan simpan.

    Mengembalikan True jika presensi berhasil dikirim atau sudah tercatat hari ini,
    False jika tombol presensi belum dibuka.
    """
    submit_link = page.locator(
        "a:has-text('Submit attendance'), a:has-text('Ajukan kehadiran'), a[href*='attendance.php']"
    ).first
    if submit_link.count() == 0:
        # Cek apakah di baris tanggal hari ini sudah ada status presensi (Present/Hadir/Self-recorded)
        today_num = str(datetime.now().day)
        rows = page.locator("table.generaltable tr")
        for idx in range(rows.count()):
            row_text = rows.nth(idx).inner_text()
            if re.search(rf"\b{today_num}\b", row_text) and re.search(
                r"\b(present|hadir|self-recorded|recorded|terekam|late|terlambat)\b",
                row_text,
                re.IGNORECASE,
            ):
                log.info("[%s] Presensi hari ini sudah tercatat di SPADA, tidak perlu mengulang.", kode)
                mark_attended_today(kode)
                return True
        log.info("[%s] Tombol submit presensi belum tersedia.", kode)
        return False

    submit_link.click()
    page.wait_for_load_state("domcontentloaded", timeout=30000)

    # Pilih radio button Present / Hadir
    present_label = page.locator("label:has-text('Present'), label:has-text('Hadir')").first
    if present_label.count() > 0:
        present_label.click()
    else:
        first_radio = page.locator("input[type='radio'][name='status']").first
        if first_radio.count() == 0:
            save_screenshot(page, f"{kode}_no_status")
            raise RuntimeError(f"[{kode}] Pilihan status presensi tidak ditemukan.")
        first_radio.check()

    save_btn = page.locator(
        "#id_submitbutton, input[type='submit'][value*='Save'], button:has-text('Save'), button:has-text('Simpan')"
    ).first
    save_btn.click()
    page.wait_for_load_state("domcontentloaded", timeout=30000)
    save_screenshot(page, f"{kode}_success")
    mark_attended_today(kode)
    log.info("[%s] Presensi berhasil dikirim.", kode)
    return True


def run_for_course(kode: str, headless_override: bool | None = None) -> bool:
    """Jalankan alur presensi untuk satu kode mata kuliah."""
    if skip_if_already_attended() and already_attended_today(kode):
        log.info("[%s] Sudah presensi hari ini (SKIP_IF_ALREADY_ATTENDED=true), dilewati.", kode)
        return True

    base_url, email, password, env_headless = load_config()
    headless = env_headless if headless_override is None else headless_override

    schedules = load_schedules()
    item = next((s for s in schedules if s["kode"] == kode), None)
    if not item:
        raise ValueError(f"Kode mata kuliah {kode} tidak ada di jadwal.json")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        ctx_kwargs = {"storage_state": str(STATE_FILE)} if STATE_FILE.exists() else {}
        context = browser.new_context(**ctx_kwargs)
        page = context.new_page()
        try:
            ensure_login(page, base_url, email, password)
            context.storage_state(path=str(STATE_FILE))
            open_attendance_page(page, base_url, item)
            ok = submit_attendance(page, kode)
            return ok
        except PlaywrightTimeout as exc:
            save_screenshot(page, f"{kode}_timeout")
            log.error("[%s] Timeout saat mengakses SPADA: %s", kode, exc)
            return False
        except Exception as exc:
            save_screenshot(page, f"{kode}_error")
            log.error("[%s] Error: %s", kode, exc)
            return False
        finally:
            context.close()
            browser.close()


def test_login(headless_override: bool | None = None) -> None:
    """Uji login ke SPADA dan simpan state sesi."""
    base_url, email, password, env_headless = load_config()
    headless = env_headless if headless_override is None else headless_override
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        ctx_kwargs = {"storage_state": str(STATE_FILE)} if STATE_FILE.exists() else {}
        context = browser.new_context(**ctx_kwargs)
        page = context.new_page()
        try:
            ensure_login(page, base_url, email, password)
            context.storage_state(path=str(STATE_FILE))
            save_screenshot(page, "test_login_ok")
        finally:
            context.close()
            browser.close()


def main() -> None:
    ap = argparse.ArgumentParser(description="Bot Presensi Otomatis SPADA UPNYK")
    ap.add_argument("--kode", help="Kode mata kuliah dari jadwal.json untuk dijalankan langsung")
    ap.add_argument("--test-login", action="store_true", help="Uji login ke SPADA saja")
    ap.add_argument("--headed", action="store_true", help="Tampilkan jendela browser")
    ap.add_argument("--headless", action="store_true", help="Jalankan tanpa tampilan browser")
    args = ap.parse_args()

    headless_override = False if args.headed else (True if args.headless else None)

    if args.test_login:
        test_login(headless_override=headless_override)
        return
    if args.kode:
        run_for_course(args.kode, headless_override=headless_override)
        return
    ap.print_help()


if __name__ == "__main__":
    main()

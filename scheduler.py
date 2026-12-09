"""Scheduler otomatis untuk menjalankan bot presensi sesuai jadwal.json."""

import logging
import threading
import time
from datetime import datetime

import schedule

from bot import load_schedules, run_for_course

log = logging.getLogger("spada-scheduler")

DAY_MAP = {
    "monday": schedule.every().monday,
    "tuesday": schedule.every().tuesday,
    "wednesday": schedule.every().wednesday,
    "thursday": schedule.every().thursday,
    "friday": schedule.every().friday,
    "saturday": schedule.every().saturday,
    "sunday": schedule.every().sunday,
}


def attempt_with_retry(item: dict, retry_minutes: int = 1) -> None:
    """Coba presensi berkala selama jendela jam kuliah sampai berhasil atau kelas selesai."""
    kode = item["kode"]
    matkul = item["matkul"]
    jam_selesai = item["jam_selesai"]
    log.info("Jadwal dimulai: %s (%s) - batas %s", matkul, kode, jam_selesai)

    while True:
        now_hhmm = datetime.now().strftime("%H:%M")
        if run_for_course(kode):
            log.info("Selesai presensi untuk %s (%s).", matkul, kode)
            return
        if now_hhmm >= jam_selesai:
            log.warning("Waktu kuliah %s (%s) berakhir tanpa presensi berhasil.", matkul, kode)
            return
        log.info("Presensi %s belum tersedia, coba lagi %d menit lagi...", kode, retry_minutes)
        time.sleep(retry_minutes * 60)


def register_jobs() -> int:
    """Daftarkan semua jadwal aktif dari jadwal.json ke scheduler."""
    count = 0
    for item in load_schedules():
        if not item.get("enabled", True):
            continue
        day_fn = DAY_MAP.get(item["hari"].strip().lower())
        if not day_fn:
            log.warning("Hari tidak valid pada jadwal %s: %s", item["kode"], item["hari"])
            continue
        day_fn.at(item["jam_mulai"]).do(attempt_with_retry, item=item)
        log.info(
            "Terjadwal: %-9s %s-%s | %s (%s)",
            item["hari"],
            item["jam_mulai"],
            item["jam_selesai"],
            item["matkul"],
            item["kode"],
        )
        count += 1
    return count


def start_ongoing_jobs() -> None:
    """Jalankan langsung jadwal hari ini yang sedang berlangsung saat scheduler dinyalakan."""
    now = datetime.now()
    today = now.strftime("%A").lower()
    now_hhmm = now.strftime("%H:%M")
    for item in load_schedules():
        if not item.get("enabled", True):
            continue
        if item["hari"].strip().lower() == today and item["jam_mulai"] <= now_hhmm < item["jam_selesai"]:
            log.info("Kelas sedang berlangsung saat startup: %s (%s)", item["matkul"], item["kode"])
            threading.Thread(target=attempt_with_retry, args=(item,), daemon=True).start()


def main() -> None:
    total = register_jobs()
    log.info("Scheduler aktif dengan %d jadwal mata kuliah. Tekan Ctrl+C untuk berhenti.", total)
    start_ongoing_jobs()
    while True:
        schedule.run_pending()
        time.sleep(20)


if __name__ == "__main__":
    main()

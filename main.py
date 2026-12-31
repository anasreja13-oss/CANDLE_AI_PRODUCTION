"""SHAM3A AI PRODUCTION. Commands: check | run [--now]"""
import argparse
import sys
from datetime import date

import config
from core import orchestrator, pipeline
from core.logger import get_logger, redact
from core.settings import load_settings
from core.state_store import StateStore
from database.database import Database
from youtube.uploader import YouTube
from youtube.authentication import access_token, missing_secrets


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["check", "trial", "run"])
    parser.add_argument("--now", action="store_true", help="انشر فوراً دون جدولة")
    args = parser.parse_args(argv)
    log = get_logger(config.LOGS)
    report = config.OUTPUT / "report.md"
    try:
        settings = load_settings()
        pipeline.check_tools()
        missing = missing_secrets()
        if missing:
            raise RuntimeError("أضف هذه القيم في GitHub Secrets: " + ", ".join(missing))
        if args.command == "check":
            access_token()
            log.info("الإعدادات والمفاتيح سليمة (لم يُرفع أي شيء)")
            orchestrator.write_report(report, "فحص ناجح", ["الإعدادات سليمة", "OAuth يعمل", "لم يُرفع أي فيديو"])
            return 0
        if args.command == "trial":  # one Short uploaded PRIVATE: proves the whole chain without publishing
            db = Database(config.OUTPUT / "trial.sqlite3")
            made = pipeline.produce(settings, db, "trial", date.today().isoformat(), config.OUTPUT, log, "short", "words")
            video_id = YouTube(access_token(), settings).upload(made["video"], made["metadata"], False, private=True)
            orchestrator.write_report(report, "تجربة خاصة ناجحة", [
                f"https://youtu.be/{video_id} (خاص، لا يراه غيرك)", f"الصوت: {made['voice_engine']}",
                f"أسئلة Gemini: {made['ai_questions']}"])
            return 0
        store = StateStore(config.ROOT, config.STATE_DB)
        result = orchestrator.run_daily(settings, store, config.OUTPUT, log, wait=not args.now)
        lines = [f"الحالة: {result['status']}", f"الفيديو: https://youtu.be/{result['video_id']}"]
        if "checks" in result:
            c = result["checks"]
            lines += [f"القالب: {result['template']} ({result['type']}، {result['format']})",
                      f"العنوان: {result['title']}", f"المدة: {c['seconds']}ث، المقدمة: {c['intro_seconds']}ث",
                      f"الجودة: {c['quality']}", f"الصوت: {result['voice_engine']}", f"أسئلة Gemini: {result.get('ai_questions', 0)}"]
        if result.get("short"):
            lines.append(f"الفيديو القصير: https://youtu.be/{result['short']}")
        orchestrator.write_report(report, "نجاح", lines)
        return 0
    except Exception as exc:
        log.error("فشل: %s", exc)
        orchestrator.write_report(report, "فشل", [redact(f"{type(exc).__name__}: {exc}")])
        return 1


if __name__ == "__main__":
    sys.exit(main())

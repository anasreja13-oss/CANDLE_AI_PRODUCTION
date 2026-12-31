"""Daily production run: claim the day, produce, upload once, record everything."""
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from core import pipeline, timeutil
from database.database import Database, dump_json
from youtube import analytics
from youtube.authentication import access_token
from youtube.uploader import YouTube


class Deps:
    """Injection points so tests can run the whole flow without YouTube."""
    token = staticmethod(access_token)
    client = staticmethod(YouTube)
    produce = staticmethod(pipeline.produce)
    sleep = staticmethod(time.sleep)


def retry(action, attempts, log, sleep):
    for attempt in range(1, attempts + 1):
        try:
            return action()
        except Exception as exc:
            log.warning("المحاولة %d فشلت: %s", attempt, exc)
            if attempt == attempts:
                raise
            sleep(10 * attempt)


SHORT_TEMPLATES = ("words", "riddles", "knowledge", "detective")  # challenges are always long


def publish_time(settings, now_utc=None):
    """Today's publish time, or 15 minutes from now when production finished too late."""
    now = now_utc or datetime.now(timezone.utc)
    return max(timeutil.publish_moment(settings, now), now + timedelta(minutes=15))


def short_template(settings, day):
    """The extra Short due on this day, or None."""
    n, ordinal = settings.get("short_every_n_days", 0), date.fromisoformat(day).toordinal()
    return SHORT_TEMPLATES[(ordinal // n) % len(SHORT_TEMPLATES)] if n and ordinal % n == 0 else None


def run_daily(settings, store, out_dir, log, deps=Deps, wait=True, now_utc=None):
    """One long video a day, plus a Short every few days. wait=False publishes immediately."""
    day = timeutil.local_now(settings, now_utc).date().isoformat()
    result = run_slot(settings, store, out_dir, log, deps, wait, now_utc, day, None)
    name = short_template(settings, day)
    if name:
        try:  # the long video is already safe; a failed Short never fails the day
            short = run_slot(settings, store, out_dir, log, deps, wait, now_utc, day, name)
            result = {**result, "short": short.get("video_id")}
        except Exception as exc:
            log.warning("تعذر إنتاج الفيديو القصير: %s", exc)
    return result


def run_slot(settings, store, out_dir, log, deps, wait, now_utc, day, short):
    key = f"{day}-short" if short else day
    marker = f"{'SS' if short else 'SH'}-{day.replace('-', '')}"
    store.load()
    db = Database(store.db_path)

    def persist(label):
        db.conn.commit()
        store.save(f"state {day}: {label}")

    stage = "preflight"
    try:
        previous = db.video(key)
        if previous and previous["status"] == "published":
            log.info("فيديو اليوم منشور مسبقاً: %s", previous["video_id"])
            return {"status": "already_published", "video_id": previous["video_id"]}
        client = deps.client(deps.token(), settings)
        if previous and previous["status"] in ("uploading", "upload_unknown"):
            stage = "reconcile"
            found = client.find_by_marker(marker)
            if found:
                db.set_video(key, day, "published", video_id=found)
                persist("reconciled")
                return {"status": "published", "video_id": found, "reconciled": True}
            log.info("لا يوجد رفع سابق بهذا الرمز؛ إعادة المحاولة")
        stage = "claim"
        db.set_video(key, day, "claimed")
        persist("claimed")
        stage = "produce"
        if short:
            result = deps.produce(settings, db, key, day, out_dir, log, "short", short)
            meta = result["metadata"]
            if "description" in meta:
                meta["description"] = meta["description"].replace(f"SH-{day.replace('-', '')}", marker)
        else:
            try:
                result = retry(lambda: deps.produce(settings, db, key, day, out_dir, log), 2, log, deps.sleep)
            except Exception as exc:  # do not lose the day: try templates that need the least
                db.log_error(key, stage, f"fallback after {type(exc).__name__}: {exc}")
                result = None
                for fmt, name in (("long", "challenges"), ("long", "knowledge"), ("short", "riddles")):
                    try:
                        result = deps.produce(settings, db, key, day, out_dir, log, fmt, name)
                        break
                    except Exception as other:
                        log.warning("الخطة البديلة %s فشلت: %s", name, other)
                if result is None:
                    raise exc
        if result["voice_engine"] != "edge-tts" and not settings["allow_offline_voice_publish"]:
            raise RuntimeError("استُعمل الصوت البديل؛ النشر متوقف (allow_offline_voice_publish=false)")
        stage = "upload"
        client = deps.client(deps.token(), settings)  # fresh token after rendering
        publish_at = publish_time(settings, now_utc) if wait else None
        db.set_video(key, day, "uploading")
        persist("uploading")
        try:
            video_id = client.upload(result["video"], result["metadata"], settings["youtube"]["notify_subscribers"],
                                     publish_at=publish_at)
        except Exception:
            db.set_video(key, day, "upload_unknown")
            raise
        db.set_video(key, day, "published", video_id=video_id, result=dump_json(result["checks"]))
        retry(lambda: persist("published"), 3, log, deps.sleep)
        stage = "thumbnail"
        try:
            client.set_thumbnail(video_id, result["thumbnail"])
        except Exception as exc:  # the video is already public; report only
            log.warning("%s", exc)
            db.log_error(key, stage, str(exc))
            persist("thumbnail-failed")
        try:  # statistics of earlier videos; never fails the run
            analytics.collect(db, client)
            log.info("إحصاءات حسب النوع: %s", analytics.by_type(db))
            persist("stats")
        except Exception as exc:
            log.warning("تعذر جمع الإحصاءات: %s", exc)
        log.info("نُشر الفيديو: https://youtu.be/%s", video_id)
        return {**result, "status": "published", "video_id": video_id}
    except Exception as exc:
        db.log_error(key, stage, f"{type(exc).__name__}: {exc}")
        row = db.video(key)
        if row and row["status"] not in ("published", "uploading", "upload_unknown"):
            db.set_video(key, day, "failed")
        try:
            persist(f"failed at {stage}")
        except Exception as save_error:
            log.error("تعذر حفظ الحالة: %s", save_error)
        raise
    finally:
        db.close()


def write_report(path, title, lines):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# {title}\n\n" + "\n".join(f"- {line}" for line in lines) + "\n", encoding="utf-8")

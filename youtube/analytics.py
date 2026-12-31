"""Reads real public statistics of published videos (videos.list, 1 quota unit per 50 ids)."""
from database.database import now

SCHEMA = "CREATE TABLE IF NOT EXISTS stats(video_id TEXT, at TEXT, views INT, likes INT, comments INT)"


def collect(db, client):
    db.conn.execute(SCHEMA)
    ids = [r["video_id"] for r in db.conn.execute(
        "SELECT video_id FROM videos WHERE status='published' ORDER BY day DESC LIMIT 50")]
    if not ids:
        return 0
    items = client._get("videos", part="statistics", id=",".join(ids)).get("items", [])
    with db.conn:
        for item in items:
            s = item["statistics"]
            db.conn.execute("INSERT INTO stats VALUES(?,?,?,?,?)", (item["id"], now(), int(s.get("viewCount", 0)),
                            int(s.get("likeCount", 0)), int(s.get("commentCount", 0))))
    return len(items)


def by_type(db):
    """Average latest views per challenge format. Descriptive only, not an A/B test."""
    db.conn.execute(SCHEMA)
    rows = db.conn.execute(
        "SELECT v.type AS type, COUNT(*) AS videos, AVG(s.views) AS views FROM videos v JOIN stats s "
        "ON s.video_id=v.video_id AND s.at=(SELECT MAX(at) FROM stats WHERE video_id=v.video_id) GROUP BY v.type")
    return [dict(r) for r in rows]

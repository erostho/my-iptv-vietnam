#!/usr/bin/env python3
"""Read-only health audit for playlist-checked.m3u. Never removes or edits channels."""
import csv, re, sys, time, urllib.request, urllib.error
from collections import defaultdict
from pathlib import Path

PLAYLIST = Path("playlist-checked.m3u")
OUT = Path("audit")
OUT.mkdir(exist_ok=True)
text = PLAYLIST.read_text(encoding="utf-8-sig")
lines = text.splitlines()
items = []
for i, line in enumerate(lines):
    if line.startswith("#EXTINF:"):
        url = ""
        for candidate in lines[i + 1:]:
            if candidate.strip() and not candidate.startswith("#"):
                url = candidate.strip()
                break
        items.append({"name": line.split(",", 1)[-1].strip(), "meta": line, "url": url})

duplicates = defaultdict(list)
for item in items:
    duplicates[item["url"]].append(item["name"])

rows = []
for n, item in enumerate(items, 1):
    url = item["url"]
    status, detail = "INVALID", "Missing URL"
    if url.startswith(("http://", "https://")):
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 IPTV-Playlist-Audit/1.0", "Range": "bytes=0-4095"})
        try:
            with urllib.request.urlopen(req, timeout=12) as response:
                body = response.read(4096)
                ctype = response.headers.get("Content-Type", "")
                code = response.status
                if ".m3u8" in url.lower() and b"#EXTM3U" not in body:
                    status, detail = "REVIEW", f"HTTP {code}; body is not a recognizable HLS manifest; {ctype}"
                else:
                    status, detail = "REACHABLE", f"HTTP {code}; {ctype}"
        except urllib.error.HTTPError as e:
            status, detail = "HTTP_ERROR", f"HTTP {e.code}"
        except Exception as e:
            status, detail = "NETWORK_ERROR", str(e)[:240]
    rows.append({**item, "status": status, "detail": detail, "duplicate_url": "YES" if len(duplicates[url]) > 1 else "NO"})

with (OUT / "playlist-audit.csv").open("w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=["name", "url", "status", "detail", "duplicate_url", "meta"])
    w.writeheader(); w.writerows(rows)

summary = {
    "entries": len(items),
    "unique_urls": len(duplicates),
    "duplicate_url_groups": sum(1 for v in duplicates.values() if len(v) > 1),
    "reachable": sum(r["status"] == "REACHABLE" for r in rows),
    "review": sum(r["status"] == "REVIEW" for r in rows),
    "http_errors": sum(r["status"] == "HTTP_ERROR" for r in rows),
    "network_errors": sum(r["status"] == "NETWORK_ERROR" for r in rows),
    "invalid": sum(r["status"] == "INVALID" for r in rows),
}
(OUT / "summary.txt").write_text("\n".join(f"{k}: {v}" for k, v in summary.items()) + "\n\nNote: HTTP reachability is not proof of playback in APTV.", encoding="utf-8")
print("\n".join(f"{k}: {v}" for k, v in summary.items()))

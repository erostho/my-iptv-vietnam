#!/usr/bin/env python3
"""Probe M3U8 streams and produce a conservative, classified playlist."""
import csv, re, time
from urllib.parse import urljoin
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError

SOURCE = "playlist-public-merged.m3u"
OUT_OK = "playlist-checked.m3u"
OUT_REVIEW = "playlist-review.m3u"
REPORT = "playlist-check-report.csv"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; IPTVPlaylistChecker/1.0)",
    "Accept": "*/*",
    "Connection": "close",
}

def fetch(url, byte_range=False):
    headers = dict(HEADERS)
    if byte_range:
        headers["Range"] = "bytes=0-1023"
    req = Request(url, headers=headers)
    try:
        with urlopen(req, timeout=12) as r:
            data = r.read(2 * 1024 * 1024)
            return r.status, r.headers.get("Content-Type", ""), data, r.geturl()
    except HTTPError as e:
        return e.code, e.headers.get("Content-Type", "") if e.headers else "", b"", url
    except Exception as e:
        return 0, "", str(e).encode("utf-8", "replace"), url

def get_text(url):
    for attempt in range(2):
        status, ctype, data, final_url = fetch(url)
        if status in (200, 206):
            return status, data.decode("utf-8", "replace"), final_url, ""
        if status in (401, 403):
            return status, "", final_url, "Access denied / possibly region restricted"
        if attempt == 0:
            time.sleep(1)
    return status, "", final_url, "HTTP/network failure"

def resolve_uri(base, line):
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    return urljoin(base, line)

def probe(url):
    status, body, final_url, err = get_text(url)
    if status not in (200, 206):
        return ("REVIEW" if status in (0, 401, 403, 429, 500, 502, 503, 504) else "BAD",
                status, err or "Playlist request failed")
    if "#EXTM3U" not in body[:2000]:
        return "BAD", status, "Response is not an HLS playlist"

    lines = [x.strip() for x in body.splitlines() if x.strip()]
    # If master playlist, probe its first variant playlist.
    variant = None
    for i, line in enumerate(lines[:-1]):
        if line.startswith("#EXT-X-STREAM-INF"):
            variant = resolve_uri(final_url, lines[i + 1])
            if variant:
                break
    media_url = variant or final_url
    if variant:
        s2, media_body, media_final, err2 = get_text(variant)
        if s2 not in (200, 206) or "#EXTM3U" not in media_body[:2000]:
            return ("REVIEW" if s2 in (0, 401, 403, 429, 500, 502, 503, 504) else "BAD",
                    s2, "Master playlist OK; variant failed: " + (err2 or str(s2)))
        lines = [x.strip() for x in media_body.splitlines() if x.strip()]
        media_url = media_final

    segment = None
    for line in lines:
        if line.startswith("#EXT-X-KEY"):
            m = re.search(r'URI="([^"]+)"', line)
            if m:
                key_url = urljoin(media_url, m.group(1))
                ks, _, _, _ = fetch(key_url, True)
                if ks not in (200, 206):
                    return ("REVIEW" if ks in (0, 401, 403, 429, 500, 502, 503, 504) else "BAD",
                            ks, "Encryption key unavailable")
        if not line.startswith("#"):
            segment = resolve_uri(media_url, line)
            break
    if not segment:
        return "REVIEW", status, "Playlist loaded but no media segment found"
    ss, _, _, _ = fetch(segment, True)
    if ss not in (200, 206):
        return ("REVIEW" if ss in (0, 401, 403, 429, 500, 502, 503, 504) else "BAD",
                ss, "Playlist loaded but sample segment failed")
    return "OK", status, "Playlist and sample segment responded"

def parse_entries(text):
    lines = text.splitlines()
    entries, block = [], []
    for line in lines:
        if line.startswith("#EXTINF"):
            if block:
                entries.append(block)
            block = [line]
        elif block:
            block.append(line)
            if line.strip() and not line.lstrip().startswith("#"):
                entries.append(block)
                block = []
    if block:
        entries.append(block)
    return entries

def main():
    with open(SOURCE, encoding="utf-8-sig") as f:
        source = f.read()
    entries = parse_entries(source)
    ok_blocks, review_blocks, rows = [], [], []
    for n, block in enumerate(entries, 1):
        urls = [x.strip() for x in block if x.strip() and not x.lstrip().startswith("#")]
        if not urls:
            rows.append([n, "", "BAD", 0, "No stream URL"])
            continue
        url = urls[-1]
        state, status, note = probe(url)
        label = next((x.split(",", 1)[-1].strip() for x in block if x.startswith("#EXTINF")), f"Entry {n}")
        rows.append([n, label, state, status, note, url])
        if state == "OK":
            ok_blocks.append(block)
        elif state == "REVIEW":
            review_blocks.append(block)
        print(f"[{state}] {n}/{len(entries)} {label[:65]} HTTP={status} {note}")

    header = "#EXTM3U\n# Playlist filtered by automated HTTP/HLS probe. OK means playlist and one sample segment responded; not a guarantee of playback in APTV or in every region.\n"
    for path, blocks in ((OUT_OK, ok_blocks), (OUT_REVIEW, review_blocks)):
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(header)
            for block in blocks:
                f.write("\n".join(block).rstrip() + "\n")
    with open(REPORT, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["index", "channel", "result", "http_status", "note", "url"])
        w.writerows(rows)
    counts = {k: sum(1 for r in rows if r[2] == k) for k in ("OK", "REVIEW", "BAD")}
    with open("check-summary.txt", "w", encoding="utf-8") as f:
        f.write(f"Total: {len(entries)}\nOK: {counts['OK']}\nREVIEW: {counts['REVIEW']}\nBAD: {counts['BAD']}\n")
    print("SUMMARY", counts)

if __name__ == "__main__":
    main()

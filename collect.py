"""Yes24 bestseller rank collector (personal portfolio project).

Reads the public Yes24 bestseller list pages (overall + categories), finds our
books, and appends the ranks to data/ranks.csv. Respects robots.txt and waits
3 seconds between requests.
"""
import csv
import datetime as dt
import html as htmllib
import json
import os
import re
import sys
import time
import urllib.robotparser as rp

import requests

BASE = "https://www.yes24.com"
UA = {"User-Agent": "book-rank-portfolio/1.0 (personal portfolio project; https://github.com/yjjhlv/book-rank-tracker)"}
# (name, Yes24 category number, number of pages of 24 books)
CATEGORIES = [
    ("종합", "001", 10),
    ("소설/시/희곡", "001001046", 5),
    ("에세이", "001001047", 5),
    ("인문", "001001019", 5),
    ("자기계발", "001001026", 5),
    ("어린이", "001001016", 5),
    ("청소년", "001001005", 5),
    ("만화", "001001008", 5),
]
DELAY = 3
KST = dt.timezone(dt.timedelta(hours=9))

robots = rp.RobotFileParser()


def load_robots():
    r = requests.get(BASE + "/robots.txt", headers=UA, timeout=30)
    robots.parse(r.text.splitlines())


def get(url):
    if not robots.can_fetch("*", url):
        print("SKIP (robots.txt):", url)
        return None
    time.sleep(DELAY)
    r = requests.get(url, headers=UA, timeout=30)
    if r.status_code != 200:
        print("HTTP", r.status_code, url)
        return None
    r.encoding = r.apparent_encoding
    return r.text


def load_books():
    with open("books.csv", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def key_match(title, books):
    out = []
    for b in books:
        k = b["key"]
        if len(k) <= 3:
            ok = title == k or title.startswith(k + " ")
        else:
            ok = k in title
        if ok:
            out.append(b)
    return out


def parse(page):
    starts = [m.start() for m in re.finditer(r'data-goods-no="\d+"', page)]
    items = []
    seen = set()
    for i, s in enumerate(starts):
        e = starts[i + 1] if i + 1 < len(starts) else len(page)
        blk = page[s:e]
        gid = re.match(r'data-goods-no="(\d+)"', blk).group(1)
        rk = re.search(r'class="ico rank">\s*(\d+)\s*<', blk)
        tt = re.search(r'goods/%s/L"[^>]*?alt="([^"]*)"' % gid, blk)
        if rk and tt and gid not in seen:
            seen.add(gid)
            items.append((int(rk.group(1)), gid, htmllib.unescape(tt.group(1))))
    return items


def confirm(gid, candidates):
    """Open the product page once and check which of our ISBNs it contains.
    Returns the ISBN, "" if it is not ours, or None if it could not be checked."""
    page = get("%s/product/goods/%s" % (BASE, gid))
    if page is None:
        return None
    for b in candidates:
        if b["isbn"] in page:
            return b["isbn"]
    return ""


def append_csv(path, header, rows):
    new = not os.path.exists(path)
    with open(path, "a", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(header)
        w.writerows(rows)


def main():
    os.makedirs("data", exist_ok=True)
    load_robots()
    books = load_books()
    by_isbn = {b["isbn"]: b for b in books}
    cache_path = "data/ids.json"
    cache = json.load(open(cache_path, encoding="utf-8")) if os.path.exists(cache_path) else {}
    now = dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M")
    found_rows, run_rows = [], []
    total_scanned = 0

    for cname, cnum, pages in CATEGORIES:
        scanned = 0
        for p in range(1, pages + 1):
            url = "%s/product/category/bestseller?categoryNumber=%s&pageNumber=%d&pageSize=24" % (BASE, cnum, p)
            page = get(url)
            if page is None:
                break
            items = parse(page)
            if not items:
                break
            scanned += len(items)
            for rank, gid, title in items:
                if gid in cache:
                    isbn = cache[gid]
                else:
                    cands = key_match(title, books)
                    if not cands:
                        continue
                    isbn = confirm(gid, cands)
                    if isbn is None:
                        continue
                    cache[gid] = isbn
                    print("checked:", title, "->", isbn or "not ours")
                if isbn:
                    print("FOUND:", cname, rank, by_isbn[isbn]["title"])
                    found_rows.append([now, cname, rank, isbn, by_isbn[isbn]["title"], gid])
        print("category", cname, "| scanned", scanned)
        run_rows.append([now, cname, scanned])
        total_scanned += scanned

    if total_scanned == 0:
        print("ERROR: no items could be read. The page layout may have changed.")
        sys.exit(1)

    append_csv("data/ranks.csv", ["time", "category", "rank", "isbn", "title", "yes24_id"], found_rows)
    append_csv("data/runs.csv", ["time", "category", "scanned"], run_rows)
    with open(cache_path, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=1)
    print("done. scanned", total_scanned, "| our books found", len(found_rows))


if __name__ == "__main__":
    main()

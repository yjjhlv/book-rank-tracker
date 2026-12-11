"""Yes24 tracker (personal portfolio project).

Every run it (1) looks up each of our books on Yes24 by ISBN and records the
public sales index, price and review counts, and (2) reads the overall
bestseller list to record ranks when our books are in it. Respects robots.txt
and waits 3 seconds between requests.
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
CATEGORIES = [("종합", "001", 10)]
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


def to_text(page):
    t = re.sub(r"<script.*?</script>|<style.*?</style>", " ", page, flags=re.S)
    t = re.sub(r"<[^>]+>", " ", t)
    t = htmllib.unescape(t)
    return re.sub(r"\s+", " ", t)


def num(pattern, text):
    m = re.search(pattern, text)
    return int(m.group(1).replace(",", "")) if m else ""


def read_metrics(page):
    t = to_text(page)
    return {
        "sales_index": num(r"판매지수\s*([\d,]+)\s*판매지수란", t),
        "price": num(r"판매가\s*([\d,]+)\s*원", t),
        "oneline_reviews": num(r"한줄평\s*\((\d+)건\)", t),
        "sarak_reviews": num(r"종이책 사락 별점\s*\((\d+)건\)", t),
    }


def find_goods(isbn):
    """Search Yes24 by ISBN and return (goods id, product page) if the page contains the ISBN."""
    page = get(BASE + "/Product/Search?domain=ALL&query=" + isbn)
    if not page:
        return None, None
    ids = []
    for x in re.findall(r"/product/goods/(\d+)", page, flags=re.I):
        if x not in ids:
            ids.append(x)
    for gid in ids[:3]:
        p = get("%s/product/goods/%s" % (BASE, gid))
        if p and isbn in p:
            return gid, p
    return None, None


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
    goods_path = "data/goods.json"
    goods = json.load(open(goods_path, encoding="utf-8")) if os.path.exists(goods_path) else {}
    now = dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M")

    # Part 1: sales index and other public numbers for every book
    metric_rows = []
    for b in books:
        isbn = b["isbn"]
        gid = goods.get(isbn)
        page = None
        if gid:
            page = get("%s/product/goods/%s" % (BASE, gid))
        else:
            gid, page = find_goods(isbn)
            if gid:
                goods[isbn] = gid
                print("matched:", b["title"], "->", gid)
        if not gid or not page:
            print("could not read:", b["title"])
            continue
        m = read_metrics(page)
        print("metrics:", b["title"], "| sales index", m["sales_index"])
        metric_rows.append([now, isbn, b["title"], gid, m["sales_index"], m["price"],
                            m["oneline_reviews"], m["sarak_reviews"]])

    # Part 2: ranks from the bestseller list, matched by Yes24 product number
    rev = {gid: isbn for isbn, gid in goods.items()}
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
                isbn = rev.get(gid)
                if isbn:
                    print("FOUND:", cname, rank, by_isbn[isbn]["title"])
                    found_rows.append([now, cname, rank, isbn, by_isbn[isbn]["title"], gid])
        print("category", cname, "| scanned", scanned)
        run_rows.append([now, cname, scanned])
        total_scanned += scanned

    with open(goods_path, "w", encoding="utf-8") as f:
        json.dump(goods, f, ensure_ascii=False, indent=1)

    if total_scanned == 0 and not metric_rows:
        print("ERROR: nothing could be read. The page layout may have changed.")
        sys.exit(1)

    append_csv("data/metrics.csv",
               ["time", "isbn", "title", "yes24_id", "sales_index", "price", "oneline_reviews", "sarak_reviews"],
               metric_rows)
    append_csv("data/ranks.csv", ["time", "category", "rank", "isbn", "title", "yes24_id"], found_rows)
    append_csv("data/runs.csv", ["time", "category", "scanned"], run_rows)
    print("done. metrics for", len(metric_rows), "books | list scanned", total_scanned,
          "| our books in list", len(found_rows))


if __name__ == "__main__":
    main()

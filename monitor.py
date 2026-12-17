import json
import os
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

# --- KONFIGURACJA ---
# Wpisz unikalną, trudną do zgadnięcia nazwę kanału (tę samą wpiszesz w apce ntfy)
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "moj-tajny-kanal-aml-aqp-9482")
SEEN_FILE = "seen.json"
FEED_FILE = "feed.xml"

QUERIES = [
    {
        "tag": "PubMed: AML+AQP",
        "db": "pubmed",
        "term": '("acute myeloid leukemia"[tiab] OR "AML"[tiab]) AND (aquaporin*[tiab] OR peroxiporin*[tiab] OR AQP*[tiab])',
        "retmax": 5,
    },
    {
        "tag": "PubMed: Endo+AQP",
        "db": "pubmed",
        "term": '(endometriosis[tiab]) AND (aquaporin*[tiab] OR peroxiporin*[tiab] OR AQP*[tiab])',
        "retmax": 5,
    },
    {
        "tag": "GEO RNA-seq: AML",
        "db": "gds",
        "term": '("acute myeloid leukemia" OR "AML") AND "Expression profiling by high throughput sequencing"[DataSet Type] AND "gse"[Entry Type] AND "Homo sapiens"[Organism]',
        "retmax": 5,
    },
    {
        "tag": "GEO RNA-seq: Endo",
        "db": "gds",
        "term": '"endometriosis" AND "Expression profiling by high throughput sequencing"[DataSet Type] AND "gse"[Entry Type] AND "Homo sapiens"[Organism]',
        "retmax": 5,
    },
]


def fetch_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "ScientificMonitor/1.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def query_ncbi(q):
    base = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
    params = urllib.parse.urlencode({
        "db": q["db"],
        "term": q["term"],
        "retmax": q["retmax"],
        "sort": "pub+date" if q["db"] == "pubmed" else "date",
        "retmode": "json",
    })
    search_data = fetch_json(f"{base}/esearch.fcgi?{params}")
    ids = search_data.get("esearchresult", {}).get("idlist", [])
    if not ids:
        return []

    time.sleep(0.5)  # Szanujemy limit zapytań NCBI (max 3/s)
    sum_params = urllib.parse.urlencode({
        "db": q["db"],
        "id": ",".join(ids),
        "retmode": "json",
    })
    sum_data = fetch_json(f"{base}/esummary.fcgi?{sum_params}").get("result", {})

    items = []
    for uid in ids:
        entry = sum_data.get(uid)
        if not entry:
            continue
        if q["db"] == "pubmed":
            item_id = f"PMID:{uid}"
            title = entry.get("title", "Brak tytułu")
            date_str = entry.get("pubdate", "")
            meta = f"{entry.get('source', '')} ({date_str})"
            link = f"https://pubmed.ncbi.nlm.nih.gov/{uid}/"
        else:
            acc = entry.get("accession", uid)
            item_id = f"GEO:{acc}"
            title = f"{acc}: {entry.get('title', 'Brak tytułu')}"
            date_str = entry.get("pdat", "")
            samples = entry.get("n_samples", "?")
            meta = f"Próbek: {samples} | Data: {date_str}"
            link = f"https://www.ncbi.nlm.nih.gov/geo/query/acc.cgi?acc={acc}"

        items.append({
            "id": item_id,
            "tag": q["tag"],
            "title": title,
            "meta": meta,
            "link": link,
        })
    return items


def send_ntfy(item):
    url = f"https://ntfy.sh/{NTFY_TOPIC}"
    data = f"{item['title']}\n{item['meta']}".encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Title": f"Nowosc [{item['tag']}]",
            "Click": item["link"],
            "Tags": "microscope" if "PubMed" in item["tag"] else "dna",
        },
        method="POST",
    )
    urllib.request.urlopen(req, timeout=10)


def build_rss(all_items):
    rss = ET.Element("rss", version="2.0")
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = "AML & Endometrioza (AQP / RNA-seq)"
    ET.SubElement(channel, "link").text = "https://pubmed.ncbi.nlm.nih.gov/"
    ET.SubElement(channel, "description").text = "Automatyczny monitor PubMed i GEO"
    ET.SubElement(channel, "lastBuildDate").text = datetime.now(timezone.utc).strftime(
        "%a, %d %b %Y %H:%M:%S +0000"
    )

    for it in all_items:
        el = ET.SubElement(channel, "item")
        ET.SubElement(el, "title").text = f"[{it['tag']}] {it['title']}"
        ET.SubElement(el, "link").text = it["link"]
        ET.SubElement(el, "guid").text = it["id"]
        ET.SubElement(el, "description").text = it["meta"]

    ET.ElementTree(rss).write(FEED_FILE, encoding="utf-8", xml_declaration=True)


def main():
    first_run = not os.path.exists(SEEN_FILE)
    seen = set(json.load(open(SEEN_FILE, "r", encoding="utf-8"))) if not first_run else set()

    all_items = []
    new_items = []

    for q in QUERIES:
        items = query_ncbi(q)
        all_items.extend(items)
        for it in items:
            if it["id"] not in seen:
                seen.add(it["id"])
                new_items.append(it)
        time.sleep(0.5)

    # Przy pierwszym uruchomieniu nie spamujemy starymi wynikami — tylko zapisujemy bazę
    if not first_run:
        for it in new_items:
            send_ntfy(it)
            time.sleep(0.3)

    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(list(seen)), f, indent=2)

    build_rss(all_items)


if __name__ == "__main__":
    main()

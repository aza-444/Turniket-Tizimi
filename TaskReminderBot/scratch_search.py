import urllib.request, re

def search_doc(doc_id, url):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    html = urllib.request.urlopen(req).read().decode('utf-8')
    print(f"{doc_id} results:")
    for line in html.split('\n'):
        if doc_id in line or '5349' in line or '167' in line:
            print(line.strip())

search_doc('PF-5349', 'https://president.uz/uz/search/index?SearchForm%5Btext%5D=%D0%9F%D0%A4-5349')

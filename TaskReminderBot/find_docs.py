import urllib.request, re
from concurrent.futures import ThreadPoolExecutor
import sys

def check_page(cat, p, search_strs):
    try:
        url = f'https://president.uz/uz/lists/category/{cat}?page={p}'
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        html = urllib.request.urlopen(req, timeout=10).read().decode('utf-8')
        for s in search_strs:
            if s in html:
                items = re.findall(r'<a href="(/uz/lists/view/\d+)"[^>]*>(.*?)</a>', html)
                for item in items:
                    if s in item[1] or s in html:
                        return (s, f"https://president.uz{item[0]}")
    except Exception as e:
        pass
    return None

def find_docs(cat, search_strs):
    found = {}
    with ThreadPoolExecutor(max_workers=20) as executor:
        futures = [executor.submit(check_page, cat, p, search_strs) for p in range(1, 300)]
        for future in futures:
            res = future.result()
            if res:
                found[res[0]] = res[1]
                print(f"Found {res[0]}: {res[1]}")
    return found

print("Searching Farmonlar...")
find_docs(1, ['5349'])
print("Searching Qarorlar...")
find_docs(2, ['167'])

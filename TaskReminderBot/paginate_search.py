import urllib.request, re

def get_documents(category, search_str, max_pages=100):
    for page in range(1, max_pages):
        url = f'https://president.uz/uz/lists/category/{category}?page={page}'
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        try:
            html = urllib.request.urlopen(req).read().decode('utf-8')
        except Exception as e:
            print(f"Error on page {page}: {e}")
            break
        if search_str in html or '5349' in html or '167' in html:
            print(f"Found something on {url}")
            # Extract titles and links
            items = re.findall(r'<a href="(/uz/lists/view/\d+)">(.*?)</a>', html)
            for item in items:
                if '5349' in item[1] or '167' in item[1] or '19-fevral' in html:
                    print(f"MATCH: https://president.uz{item[0]} -> {item[1].strip()}")
            return url
    return None

print("Searching Category 2 for PF-5349 (Farmonlar):")
get_documents(2, '5349', max_pages=100)
print("Searching Category 3 for PQ-167 (Qarorlar):")
get_documents(3, '167', max_pages=100)

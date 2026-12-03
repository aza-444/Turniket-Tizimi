import urllib.request, re

with open('titles.txt', 'w', encoding='utf-8') as f:
    for i in range(1, 21):
        req = urllib.request.Request(f'https://president.uz/uz/lists/category/{i}', headers={'User-Agent': 'Mozilla/5.0'})
        try:
            html = urllib.request.urlopen(req).read().decode('utf-8')
            title_match = re.search(r'<title>(.*?)</title>', html)
            if title_match:
                title = title_match.group(1).strip()
                f.write(f"Category {i}: {title}\n")
        except Exception as e:
            f.write(f"Category {i}: Error\n")

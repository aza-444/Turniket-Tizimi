import urllib.request, re
req = urllib.request.Request('https://president.uz/uz', headers={'User-Agent': 'Mozilla/5.0'})
html = urllib.request.urlopen(req).read().decode('utf-8')
cats = re.findall(r'<a href="(/uz/lists/category/\d+.*?)">(.*?)</a>', html)
with open('cats.txt', 'w', encoding='utf-8') as f:
    for c in cats:
        f.write(c[0] + ' ' + c[1] + '\n')

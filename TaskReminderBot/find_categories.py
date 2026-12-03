import urllib.request, re

html = urllib.request.urlopen('https://president.uz/uz/lists/category/2').read().decode('utf-8')
print(re.findall(r'<a href="(/uz/lists/category/\d+)">(.*?)</a>', html))

import urllib.request, re

print("Starting to parse...")
found = False
# President.uz API yoki HTML parsing
for cat, doc_num, target_date in [(1, '5349', '2018'), (2, '167', '2023')]:
    for page in range(1, 400):  # 400 sahifagacha
        url = f'https://president.uz/uz/lists/category/{cat}?page={page}'
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            html = urllib.request.urlopen(req, timeout=5).read().decode('utf-8')
            
            # Matndan hujjat raqamini qidiramiz (masalan, PF-5349, -5349, yoki shunchaki 5349)
            if doc_num in html:
                items = re.findall(r'<a href="(/uz/lists/view/\d+)"[^>]*>(.*?)</a>', html, flags=re.DOTALL)
                for item in items:
                    link, title = item[0], item[1].strip()
                    if doc_num in title:
                        print(f"BINGO! Topildi: https://president.uz{link} -> {title}")
                        found = True
            
            # Sahifada qaysi sanalar borligini tekshiramiz
            if target_date not in html and '2015' in html and cat == 1: 
                break # Agar 2015 yilga tushib ketsak va topmasak, to'xtatamiz.
                
        except Exception as e:
            # print(f"Error {page}: {e}")
            pass

if not found:
    print("Hujjatlar president.uz saytida prezidentning shaxsiy sahifasida (category 1 va 2) mavjud emas ekan.")

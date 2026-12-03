import urllib.request, re, urllib.parse

def search_ddg(query):
    url = 'https://html.duckduckgo.com/html/'
    data = urllib.parse.urlencode({'q': query}).encode('utf-8')
    req = urllib.request.Request(url, data=data, headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'})
    try:
        html = urllib.request.urlopen(req).read().decode('utf-8')
        links = re.findall(r'href="(https://lex\.uz/docs/\d+)"', html)
        if links:
            return links[0]
    except Exception as e:
        pass
    return None

pf_url = search_ddg('PF-5349 site:lex.uz')
pq_url = search_ddg('PQ-167 2023 site:lex.uz')
print("PF:", pf_url)
print("PQ:", pq_url)

def download_pdf(url, filename):
    if url:
        try:
            pdf_url = url + '?type=pdf'
            req = urllib.request.Request(pdf_url, headers={'User-Agent': 'Mozilla/5.0'})
            data = urllib.request.urlopen(req).read()
            with open(filename, 'wb') as f:
                f.write(data)
            print(f"Saved {filename}")
        except Exception as e:
            print(f"Failed to download {filename}: {e}")

download_pdf(pf_url, 'PF-5349.pdf')
download_pdf(pq_url, 'PQ-167.pdf')

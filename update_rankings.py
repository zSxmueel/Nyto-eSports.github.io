import json
import urllib.request
from bs4 import BeautifulSoup

URLS = {
    "ecl": "https://eafcstats.es/competitions/271",
    "vpcl": "https://eafcstats.es/competitions/267",
    "afj": "https://eafcstats.es/competitions/256"
}

def fetch_ranking(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    try:
        html = urllib.request.urlopen(req).read().decode('utf-8')
        soup = BeautifulSoup(html, 'html.parser')
        teams = []
        rows = soup.find_all('tr')
        pos = 1
        for row in rows:
            cols = row.find_all('td')
            # Verificamos que tenga al menos las 10 columnas de la tabla oficial
            if len(cols) >= 10:
                name = cols[1].text.strip()
                pj = int(cols[2].text.strip() or 0)
                dg = int(cols[8].text.strip() or 0)  # Columna DG real
                pts = int(cols[9].text.strip() or 0) # Columna PTS real
                is_nyto = "nyto" in name.lower()
                teams.append({"pos": pos, "name": name, "pj": pj, "dg": dg, "pts": pts, "isNyto": is_nyto})
                pos += 1
        return teams
    except Exception as e:
        print(f"Error cargando {url}: {e}")
        return []

# Se parte del archivo actual para NO perder lo que no se descarga aquí (p. ej. la clasificación "vpg"
# o la etiqueta "actualizado", que se editan a mano) ni pisar una liga si la web falla.
try:
    with open('clasificaciones.json', 'r', encoding='utf-8') as f:
        data = json.load(f)
    if not isinstance(data, dict):
        data = {}
except Exception:
    data = {}

before = json.dumps(data, ensure_ascii=False, sort_keys=True)
for league, url in URLS.items():
    teams = fetch_ranking(url)
    if teams:
        data[league] = teams

if json.dumps(data, ensure_ascii=False, sort_keys=True) != before:
    with open('clasificaciones.json', 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print("Clasificaciones actualizadas con éxito.")
else:
    print("Sin cambios en las clasificaciones.")

import json
import time
import urllib.error
import urllib.request
from bs4 import BeautifulSoup

URLS = {
    "ecl": "https://eafcstats.es/competitions/271",
    "vpcl": "https://eafcstats.es/competitions/267",
    "afj": "https://eafcstats.es/competitions/256"
}

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml',
    'Accept-Language': 'es-ES,es;q=0.9',
}

def to_int(text):
    t = text.strip().replace('\u2212', '-').replace('+', '')
    try:
        return int(t)
    except ValueError:
        return None

def fetch_ranking(url):
    """Devuelve la clasificación o [] si algo no cuadra (así nunca se publican datos a cero)."""
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        html = None
        for n in range(4):   # si la web responde 429 (demasiadas peticiones) se espera y se reintenta
            try:
                html = urllib.request.urlopen(req, timeout=30).read().decode('utf-8')
                break
            except urllib.error.HTTPError as e:
                if e.code != 429 or n == 3:
                    raise
                time.sleep(min(max(int(e.headers.get('Retry-After', '') or 0), 20 * (n + 1)), 90))
        soup = BeautifulSoup(html, 'html.parser')
        table = soup.find('table')
        if table is None:
            raise ValueError('no se encontró la tabla de clasificación')
        # Columnas localizadas por el nombre de la cabecera (con respaldo a las posiciones habituales)
        heads = [th.get_text(strip=True).lower() for th in table.find_all('th')]
        idx = {h: n for n, h in enumerate(heads)}
        i_name, i_pj, i_dg, i_pts = idx.get('equipo', 1), idx.get('pj', 2), idx.get('dg', 8), idx.get('pts', 9)
        teams = []
        for row in table.find_all('tr'):
            cols = row.find_all('td')
            if len(cols) <= max(i_name, i_pj, i_dg, i_pts):
                continue
            name = cols[i_name].get_text(strip=True)
            pj, dg, pts = to_int(cols[i_pj].get_text()), to_int(cols[i_dg].get_text()), to_int(cols[i_pts].get_text())
            if not name or pj is None or dg is None or pts is None:
                raise ValueError('fila no válida: %r' % [c.get_text(strip=True) for c in cols])
            teams.append({"pos": len(teams) + 1, "name": name, "pj": pj, "dg": dg, "pts": pts, "isNyto": "nyto" in name.lower()})
        if len(teams) < 4:
            raise ValueError('solo %d filas: la página parece vacía o ha cambiado' % len(teams))
        if sum(t['pj'] for t in teams) == 0 or all(t['pts'] == 0 for t in teams):
            raise ValueError('todos los valores son 0: se descarta para no pisar datos buenos')
        return teams
    except Exception as e:
        print(f"::warning::No se pudo actualizar {url}: {e}")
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
    time.sleep(3)
    teams = fetch_ranking(url)
    if teams:
        data[league] = teams

if json.dumps(data, ensure_ascii=False, sort_keys=True) != before:
    with open('clasificaciones.json', 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print("Clasificaciones actualizadas con éxito.")
else:
    print("Sin cambios en las clasificaciones.")

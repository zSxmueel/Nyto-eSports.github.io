#!/usr/bin/env python3
"""
Actualiza datos_nyto.json con los partidos, las estadísticas de los jugadores y el palmarés
de NYTO eSports leyendo EA FC Stats (https://eafcstats.es/team/76).

- La página del equipo y las de cada partido traen los datos dentro del propio HTML
  (los "self.__next_f.push" de Next.js), así que no hace falta ninguna API ni login.
- Los detalles de cada partido (goles, asistencias, nota y MVP de cada jugador) se guardan en
  datos_cache.json para no volver a descargarlos en cada ejecución.
- Si algo falla (web caída, estructura distinta, datos raros) NO se toca nada y se avisa en
  la pestaña Actions con un aviso amarillo. La web sigue enseñando lo último que había.

Al empezar una temporada nueva hay que actualizar COMPETICIONES (los números de competición
cambian) y TEMPORADA_INICIO.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    MADRID = ZoneInfo('Europe/Madrid')
except Exception:  # pragma: no cover
    MADRID = None

TEAM_ID = 76
TEAM_URL = 'https://eafcstats.es/team/%d' % TEAM_ID
MATCH_URL = 'https://eafcstats.es/match/%d'

# competición de EA FC Stats -> clave que usa la web
COMPETICIONES = {296: 'vpg', 267: 'vpcl', 256: 'afj', 271: 'ecl'}
TEMPORADA_INICIO = '2026-10-19'
# En estas ligas EA FC Stats guarda la hora en UTC; en el resto ya viene en hora de España
HORA_EN_UTC = {'afj', 'ecl'}
# Textos del palmarés
NOMBRE_PALMARES = {'ecl': 'ECL DIV 2', 'afj': 'AFJ DIV 2', 'vpcl': 'VPCL One', 'vpg': 'VPG DIV 4B'}
PREFIJO_PALMARES = {'afj': 'Ganador de'}
PREFIJO_PALMARES_DEFECTO = 'Ganadores de'

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36',
    'Accept': 'text/html,application/xhtml+xml',
    'Accept-Language': 'es-ES,es;q=0.9',
}

PUSH = re.compile(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)')
DEC = json.JSONDecoder()


# ---------------------------------------------------------------- lectura de EA FC Stats
def descargar(url, intentos=4):
    """Descarga con reintentos. Si la web responde 429 (demasiadas peticiones) espera y vuelve a probar."""
    ultimo = None
    for n in range(intentos):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            return urllib.request.urlopen(req, timeout=40).read().decode('utf-8')
        except urllib.error.HTTPError as e:
            ultimo = e
            if e.code == 429:
                try:
                    espera = int(e.headers.get('Retry-After', '') or 0)
                except ValueError:
                    espera = 0
                time.sleep(min(max(espera, 20 * (n + 1)), 90))
            else:
                time.sleep(2 * (n + 1))
        except Exception as e:  # noqa: BLE001
            ultimo = e
            time.sleep(2 * (n + 1))
    raise RuntimeError('no se pudo descargar %s: %s' % (url, ultimo))


def flight(html):
    """Une todos los fragmentos de datos que Next.js mete en el HTML."""
    partes = []
    for m in PUSH.findall(html):
        try:
            partes.append(json.loads('"' + m + '"'))
        except ValueError:
            continue
    return ''.join(partes)


def array_tras(texto, clave):
    i = texto.find('"%s":[' % clave)
    if i < 0:
        return None
    ini = texto.index('[', i)
    return DEC.raw_decode(texto[ini:])[0]


def objeto_partido(texto):
    """Devuelve {"match": ..., "details": ...} de la página de un partido."""
    pos = 0
    while True:
        i = texto.find('{"match":', pos)
        if i < 0:
            return None
        try:
            obj = DEC.raw_decode(texto[i:])[0]
            if isinstance(obj, dict) and 'details' in obj:
                return obj
        except ValueError:
            pass
        pos = i + 1


def hora_local(liga, fecha, hhmm):
    """Hora de España (HH:MM) y etiqueta CET/CEST de un partido."""
    h, m = [int(x) for x in hhmm.split(':')[:2]]
    y, mo, d = [int(x) for x in fecha.split('-')]
    if MADRID is None:
        return '%02d:%02d' % (h, m), 'CET'
    if liga in HORA_EN_UTC:
        dt = datetime(y, mo, d, h, m, tzinfo=timezone.utc).astimezone(MADRID)
    else:
        dt = datetime(y, mo, d, h, m, tzinfo=MADRID)
    return dt.strftime('%H:%M'), (dt.tzname() or 'CET')


# ---------------------------------------------------------------- construcción de datos
def construir_partidos(jugados, programados):
    por_liga = {k: [] for k in COMPETICIONES.values()}
    ids = set()
    for m in jugados:
        liga = COMPETICIONES.get(m['competition_id'])
        if not liga or m['match_date'] < TEMPORADA_INICIO:
            continue
        ids.add(m['id'])
        por_liga[liga].append(('j', m))
    for m in programados:
        liga = COMPETICIONES.get(m['competition_id'])
        if not liga or m['id'] in ids:
            continue
        por_liga[liga].append(('p', m))

    salida = {}
    for liga, items in por_liga.items():
        fila = []
        for tipo, m in items:
            hora, tz = hora_local(liga, m['match_date'], m['match_time'])
            fila.append((m['match_date'], hora, m['id'], tipo, m, tz))
        fila.sort(key=lambda x: (x[0], x[1], x[2]))
        lista = []
        for n, (f, hora, _id, tipo, m, tz) in enumerate(fila, 1):
            local, visit = m['home_team']['name'], m['away_team']['name']
            e = {'j': n, 'fecha': '%s/%s' % (f[8:10], f[5:7]), 'hora': hora, 'tz': tz,
                 'local': local, 'visitante': visit}
            if tipo == 'j':
                gl, gv = int(m['home_goals']), int(m['away_goals'])
                nyto_local = m['home_team']['id'] == TEAM_ID
                gf, gc = (gl, gv) if nyto_local else (gv, gl)
                e.update({'gl': gl, 'gv': gv, 'r': 'V' if gf > gc else 'D' if gf < gc else 'E'})
            else:
                e['r'] = 'P'
            lista.append(e)
        salida[liga] = lista
    return salida


def agregar_jugadores(jugados, cache):
    """Goles, asistencias, notas (una por partido) y MVPs por jugador y liga."""
    orden = sorted([m for m in jugados if COMPETICIONES.get(m['competition_id']) and m['match_date'] >= TEMPORADA_INICIO],
                   key=lambda m: (m['match_date'], m['match_time'], m['id']))
    jug = {}
    for m in orden:
        det = cache.get(str(m['id']))
        if not det:
            continue
        liga = COMPETICIONES[m['competition_id']]
        for nombre, g, a, r, mom, dnf in det['p']:
            j = jug.setdefault(nombre.lower(), {'nombre': nombre, 'goles': {}, 'asistencias': {}, 'notas': {}, 'mvps': 0})
            j['nombre'] = nombre
            j['goles'][liga] = j['goles'].get(liga, 0) + int(g or 0)
            j['asistencias'][liga] = j['asistencias'].get(liga, 0) + int(a or 0)
            if r and r > 0 and not dnf:
                j['notas'].setdefault(liga, []).append(round(float(r), 1))
            if mom:
                j['mvps'] += 1
    return jug


def calcular_palmares(competiciones, clasif):
    """Un título solo cuando la liga está terminada (todos han jugado ida y vuelta) y NYTO es 1º."""
    temporada = {c['competition_id']: str(c.get('season', '')) for c in competiciones or []}
    inv = {v: k for k, v in COMPETICIONES.items()}
    res = []
    for liga, filas in (clasif or {}).items():
        if liga not in inv or not isinstance(filas, list) or len(filas) < 4:
            continue
        n = len(filas)
        if not all(f.get('pj') == 2 * (n - 1) for f in filas):
            continue
        if not filas[0].get('isNyto'):
            continue
        ts = temporada.get(inv[liga])
        res.append({
            'liga': liga,
            'titulo': '%s %s' % (PREFIJO_PALMARES.get(liga, PREFIJO_PALMARES_DEFECTO), NOMBRE_PALMARES.get(liga, liga.upper())),
            'temporada': ('Temporada ' + ts) if ts else '',
            'detalle': 'Nyto eSports • Temporada 2026',
        })
    return res


# ---------------------------------------------------------------- programa principal
def cargar_json(ruta, defecto):
    try:
        with open(ruta, 'r', encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, type(defecto)) else defecto
    except Exception:  # noqa: BLE001
        return defecto


def guardar_json(ruta, datos):
    with open(ruta, 'w', encoding='utf-8') as f:
        json.dump(datos, f, ensure_ascii=False, indent=1)
        f.write('\n')


def aviso(texto):
    print('::warning::' + texto)


# Un jugador que ha cambiado de nombre en EA FC Stats (alias -> nombre actual, en minúsculas)
ALIAS_JUGADORES = {'djrioam': 'm4riiette'}


def unir_alias(jugadores):
    """Suma en un solo jugador las cuentas con nombres distintos (djrioam = m4riiette)."""
    for viejo, actual in ALIAS_JUGADORES.items():
        v = jugadores.pop(viejo, None)
        if not v:
            continue
        a = jugadores.setdefault(actual, {'nombre': v['nombre'], 'goles': {}, 'asistencias': {}, 'notas': {}, 'mvps': 0})
        for campo in ('goles', 'asistencias'):
            for liga, n in v[campo].items():
                a[campo][liga] = a[campo].get(liga, 0) + n
        for liga, lst in v['notas'].items():
            a['notas'].setdefault(liga, []).extend(lst)
        a['mvps'] += v['mvps']
    return jugadores


def conservar_extras(nuevo, anterior):
    """Campos que se rellenan a mano (con 'actualiza todo') y que este script no calcula:
    la Copa VPCL, los partidos jugados reales por jugador, el detalle de cada partido ('jug')
    y los partidos de VPG, que salen de la web oficial de VPG España. Así una ejecución
    automática no los borra."""
    if 'copa' in anterior:
        nuevo['copa'] = anterior['copa']
    for k, v in anterior.get('jugadores', {}).items():
        if k in nuevo['jugadores'] and 'partidos' in v:
            nuevo['jugadores'][k]['partidos'] = v['partidos']
    if anterior.get('partidos', {}).get('vpg'):
        nuevo['partidos']['vpg'] = anterior['partidos']['vpg']
    for liga, lista in nuevo['partidos'].items():
        previos = {(m.get('local'), m.get('visitante'), m.get('fecha')): m for m in anterior.get('partidos', {}).get(liga, [])}
        for m in lista:
            q = previos.get((m.get('local'), m.get('visitante'), m.get('fecha')))
            if q and 'jug' in q and 'jug' not in m:
                m['jug'] = q['jug']



def main(directorio='.'):
    ruta_datos = os.path.join(directorio, 'datos_nyto.json')
    ruta_cache = os.path.join(directorio, 'datos_cache.json')
    ruta_clasif = os.path.join(directorio, 'clasificaciones.json')
    anterior = cargar_json(ruta_datos, {})
    cache = cargar_json(ruta_cache, {})

    try:
        equipo = flight(descargar(TEAM_URL))
        jugados = array_tras(equipo, 'matches')
        programados = array_tras(equipo, 'scheduledMatches') or []
        competiciones = array_tras(equipo, 'competitions') or []
        if not jugados:
            raise ValueError('la página del equipo no trae la lista de partidos')
        partidos = construir_partidos(jugados, programados)
    except Exception as e:  # noqa: BLE001
        aviso('EA FC Stats: no se pudieron leer los partidos (%s). No se cambia nada.' % e)
        return 0

    # No aceptar datos que tengan MENOS partidos jugados que los que ya teníamos
    previos = anterior.get('partidos', {})
    for liga, lista in partidos.items():
        antes = sum(1 for p in previos.get(liga, []) if p.get('r') != 'P')
        ahora = sum(1 for p in lista if p.get('r') != 'P')
        if ahora < antes:
            aviso('EA FC Stats trae menos partidos de %s (%d < %d). No se cambia nada.' % (liga.upper(), ahora, antes))
            return 0

    # Detalles por partido (jugadores): solo los que faltan o los de los últimos 2 días
    hoy = date.today()
    pendientes = []
    for m in jugados:
        if m['id'] <= 0 or not COMPETICIONES.get(m['competition_id']) or m['match_date'] < TEMPORADA_INICIO:
            continue
        c = cache.get(str(m['id']))
        reciente = (hoy - date.fromisoformat(m['match_date'])) <= timedelta(days=2)
        if c is None or reciente:
            pendientes.append(m)
    fallos = 0
    for m in pendientes:
        try:
            obj = objeto_partido(flight(descargar(MATCH_URL % m['id'], intentos=2)))
            if not obj:
                raise ValueError('sin detalles')
            jug = [[p['playername'], p.get('goals', 0), p.get('assists', 0), p.get('rating'), p.get('mom', 0), bool(p.get('dnf'))]
                   for p in obj['details']['players'] if p.get('team_id') == TEAM_ID]
            if not jug:
                raise ValueError('sin jugadores de NYTO')
            cache[str(m['id'])] = {'f': m['match_date'], 'p': jug}
        except Exception as e:  # noqa: BLE001
            fallos += 1
            print('Partido %s: %s' % (m['id'], e))
        time.sleep(0.4)
    if fallos:
        aviso('No se pudieron leer los detalles de %d partido(s); las estadísticas pueden estar incompletas.' % fallos)

    jugadores = agregar_jugadores(jugados, cache)
    palmares = calcular_palmares(competiciones, cargar_json(ruta_clasif, {}))

    jugadores = unir_alias(jugadores)
    nuevo = {'fuente': TEAM_URL, 'partidos': partidos, 'jugadores': jugadores, 'palmares': palmares}
    conservar_extras(nuevo, anterior)
    base = {k: v for k, v in anterior.items() if k != 'actualizado'}
    if base != nuevo:
        nuevo['actualizado'] = datetime.now(MADRID or timezone.utc).strftime('%d/%m/%Y %H:%M')
        guardar_json(ruta_datos, nuevo)
        print('datos_nyto.json actualizado (%d partidos jugados, %d jugadores).' % (
            sum(1 for l in partidos.values() for p in l if p['r'] != 'P'), len(jugadores)))
    else:
        print('Sin cambios en los datos de NYTO.')
    if cache != cargar_json(ruta_cache, {}):
        guardar_json(ruta_cache, cache)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else '.'))

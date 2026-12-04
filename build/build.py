#!/usr/bin/env python3
"""Build listings.json for Cindy Glatt's link page.

Usage: python3 build.py <site_dir> <team.json>
- Reads Cindy's listings from https://cindyglattre.com/real_estate_listings/active/
  (that page lists all of her listings, active, in contract and sold).
- team.json: The Behfar Team's active listings (gathered with WebFetch from
  https://www.thebehfarteam.com/idx/?idx-q-ListingOfficeID%3C0%3E=117960).
- Downloads any missing photo to <site_dir>/l/<id>.jpg and writes
  <site_dir>/listings.json. Prints a summary of changes. Exits 2 without
  writing anything if Cindy's site returns no listings.
"""
import html, io, json, os, re, subprocess, sys, datetime
from zoneinfo import ZoneInfo
from PIL import Image

SITE, TEAM = sys.argv[1], sys.argv[2]

def get(url, binary=False, tries=3):
    for _ in range(tries):
        r = subprocess.run(['curl', '-s', '-L', '-m', '40', '-w', '\n%{http_code}', url], capture_output=True)
        body, _, code = r.stdout.rpartition(b'\n')
        if code != b'200':
            continue
        if binary and body.lstrip()[:15].lower().startswith(b'<!doctype'):
            continue  # got a web page instead of an image; try again
        return body if binary else body.decode('utf-8', 'ignore')
    return None

def clean_addr(a):
    a = re.sub(r'\bStrete\b', 'Street', a, flags=re.I)
    a = re.sub(r',?\s*Brooklyn,?\s*NY,?\s*\d{5}\s*$', '', a, flags=re.I).strip(' ,')
    if a.isupper():
        a = a.title()
    a = re.sub(r'\b(\d+)(St|Nd|Rd|Th)\b', lambda m: m.group(1) + m.group(2).lower(), a)
    a = re.sub(r'\bE\b\.?', 'East', a)
    a = re.sub(r'\bSt\b\.?$', 'Street', a)
    a = re.sub(r'\bAve\b\.?$', 'Avenue', a)
    a = re.sub(r'\bstreet\b', 'Street', a)
    return a

def key(a):
    a = clean_addr(a).lower().replace('east ', '')
    a = re.sub(r'\b(street|avenue|st|ave)\b', '', a)
    return re.sub(r'[^a-z0-9]', '', a)

def money(n):
    return '${:,.0f}'.format(n)

def photo(pid, url):
    os.makedirs(f'{SITE}/l', exist_ok=True)
    path = f'{SITE}/l/{pid}.jpg'
    if os.path.exists(path):
        return f'l/{pid}.jpg', False
    if not url or url.lower().endswith(('.heic', '.heif')):
        return None, False
    data = get(url, binary=True)
    if not data:
        return None, False
    try:
        im = Image.open(io.BytesIO(data)).convert('RGB')
    except Exception:
        return None, False
    im.thumbnail((800, 800))
    im.save(path, 'JPEG', quality=78, optimize=True)
    return f'l/{pid}.jpg', True

# ---------- Cindy's listings ----------
page = get('https://cindyglattre.com/real_estate_listings/active/')
cards = re.split(r'<div class="grid-col dmach-grid-item', page or '')[1:]
if not cards:
    print('ERROR: no listings found on cindyglattre.com; nothing written.')
    sys.exit(2)

rows = []
for it in cards:
    head = it[:300]
    pid = int(re.search(r'data-id="(\d+)"', head).group(1))
    cats = re.findall(r'real_estate_listings_category-([\w-]+)', head)
    img = re.search(r'data-src="([^"]+)"', it)
    body = it.split('data-posttype="real_estate_listings">', 1)[-1]
    txt = re.sub(r'<[^>]+>', '|', body.split('View Listing')[0])
    parts = [html.unescape(p).strip() for p in txt.split('|') if p.strip()]
    link = re.findall(r'href="([^"]+)"', it)
    if len(parts) < 2:
        continue
    specs = parts[4:7]
    rows.append(dict(pid=pid, cats=cats, label=parts[0], addr=clean_addr(parts[1]), type=parts[2] if len(parts) > 2 else '',
                     desc=parts[3] if len(parts) > 3 else '', sqft=specs[0] if len(specs) > 0 else '',
                     beds=specs[1] if len(specs) > 1 else '', baths=specs[2] if len(specs) > 2 else '',
                     img=img.group(1) if img else '', url=link[0] if link else ''))

# newest post wins for each address
best = {}
for r in sorted(rows, key=lambda r: r['pid']):
    best[key(r['addr'])] = r
rows = sorted(best.values(), key=lambda r: -r['pid'])

def nice_spec(v, unit):
    v = (v or '').strip()
    if not v or v.lower() in ('na', 'n/a') or re.fullmatch(r'0+', v):
        return None
    v = re.sub(r'\s*(sq\s?ft|sqft|soft)\s*$', '', v, flags=re.I).replace('Bsmt', '').strip()
    v = re.sub(r'\s*\+\s*', '+', v)
    if unit == 'sq ft':
        if re.fullmatch(r'[\d,]+', v):
            return '{:,} sq ft'.format(int(v.replace(',', '')))
        if 'x' in v:
            return v.replace(' ', '') .replace('x', ' × ') + ' lot'
        return None
    return f'{v} {unit}'

OV_PATH = sys.argv[3] if len(sys.argv) > 3 else f'{SITE}/build/overrides.json'
OV = json.load(open(OV_PATH)) if os.path.exists(OV_PATH) else {}
for r in rows:
    r['addr'] = OV.get('rename', {}).get(r['addr'], r['addr'])
OVF = {key(a): v for a, v in OV.get('featured', {}).items()}

def mon(d):
    try: return datetime.date.fromisoformat(d).strftime('%b %Y')
    except Exception: return ''

featured, sold, new_photos, unverified = [], [], [], []
for r in rows:
    active = r['label'] in ('For Sale', 'For Rent', 'In Contract') and r['cats'] != ['sold']
    specs = [s for s in (nice_spec(r['beds'], 'bd'), nice_spec(r['baths'], 'ba'), nice_spec(r['sqft'], 'sq ft')) if s]
    ov = OVF.get(key(r['addr']))
    if active and ov and ov.get('status') == 'off market':
        continue
    if active and ov and ov.get('status') == 'sold':
        ph, new = photo(f"c{r['pid']}", r['img'])
        if not ph:
            continue
        if new: new_photos.append(ph)
        sold.append(dict(addr=r['addr'], specs=specs[:2], url=r['url'], photo=ph,
                         price=money(ov['sold_price']) if ov.get('sold_price') else '', date=ov.get('sold_date', ''),
                         when=mon(ov.get('sold_date', ''))))
        continue
    if active:
        detail = get(r['url']) if r['url'].startswith('https://cindyglattre.com') else None
        if not detail:
            continue  # page gone: listing is no longer live
        body = re.sub(r'<script.*?</script>|<style.*?</style>', '', detail, flags=re.S)
        t = re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', body)))
        m = re.search(r'\$\s?([\d,]{5,})', t)
        price = int(m.group(1).replace(',', '')) if m else None
        if ov and ov.get('price'):
            price = ov['price']
        rent = r['label'] == 'For Rent' and (price is None or price < 50000)
        ph, new = photo(f"c{r['pid']}", r['img'])
        if not ph:
            continue
        if new: new_photos.append(ph)
        if ov:
            status = 'In contract' if ov.get('status') == 'in contract' else ''
        else:
            unverified.append(r['addr'])
            status = 'In contract' if r['label'] == 'In Contract' else ('For rent' if rent else '')
        featured.append(dict(addr=r['addr'], price=(money(price) + ('/mo' if rent else '')) if price else 'Price on request',
                             price_n=price or 0, status=status, type=r['type'].title(),
                             specs=specs, desc=r['desc'], url=r['url'], photo=ph))
    elif r['label'] == 'Sold' or r['cats'] == ['sold']:
        ph, new = photo(f"c{r['pid']}", r['img'])
        if not ph:
            continue
        if new: new_photos.append(ph)
        sold.append(dict(addr=r['addr'], specs=specs[:2], url=r['url'], photo=ph, price='', date='', when=''))

# Cindy's listings that appear only on the team site (e.g. 2997 Avenue R)
team_raw = json.load(open(TEAM))
by_mls = {str(t['mls']): t for t in team_raw}
missing_team_featured = []
for mls in OV.get('add_from_team', []):
    t = by_mls.get(str(mls))
    if not t:
        missing_team_featured.append(mls)  # no longer active on the team site
        continue
    x = OV.get('team_extra', {}).get(str(mls), {})
    ph, new = photo(f"t{mls}", t['photo'])
    if not ph:
        continue
    if new: new_photos.append(ph)
    featured.append(dict(addr=x.get('addr', t['addr']), price=money(t['price']), price_n=t['price'], status='',
                         type=x.get('type', ''), specs=x.get('specs', []), desc=x.get('desc', ''), url=t['url'], photo=ph))

# active first, then in contract; higher price first within each
featured.sort(key=lambda f: (f['status'] == 'In contract', -f['price_n']))
for f in featured: f.pop('price_n')
# verified sales (with a date) first, newest first; then the rest in site order
sold.sort(key=lambda s: (s['date'] == '', ''.join(chr(255 - ord(c)) for c in s['date'])))

# ---------- Behfar Team listings ----------
mine = {key(f['addr']) for f in featured}
team = []
for t in team_raw:
    if key(t['addr']) in mine or str(t['mls']) in {str(m) for m in OV.get('add_from_team', [])}:
        continue
    bits = []
    if t.get('beds'): bits.append(f"{t['beds']:g} bd")
    if t.get('baths'): bits.append(f"{t['baths']:g} ba")
    if t.get('sqft'): bits.append('{:,} sq ft'.format(int(t['sqft'])))
    ph, new = photo(f"t{t['mls']}", t['photo'])
    if not ph:
        continue
    if new: new_photos.append(ph)
    team.append(dict(addr=t['addr'], price=money(t['price']), price_n=t['price'],
                     details=' · '.join(bits) or 'Multi-family / mixed use', url=t['url'], photo=ph))
team.sort(key=lambda x: -x['price_n'])
for t in team: t.pop('price_n')

now = datetime.datetime.now(ZoneInfo('America/New_York'))
out = dict(updated=now.strftime('%B %-d, %Y at %-I:%M %p'), featured=featured, sold=sold, team=team)

# ---------- summary vs previous ----------
old_path = f'{SITE}/listings.json'
old = json.load(open(old_path)) if os.path.exists(old_path) else {}
def idx(lst, f): return {x['addr']: x.get(f, '') for x in lst}
lines = []
for sec, f in (('featured', 'price'), ('sold', 'addr'), ('team', 'price')):
    o, n = idx(old.get(sec, []), f), idx(out[sec], f)
    for a in n.keys() - o.keys(): lines.append(f'{sec}: added {a}')
    for a in o.keys() - n.keys(): lines.append(f'{sec}: removed {a}')
    for a in n.keys() & o.keys():
        if n[a] != o[a]: lines.append(f'{sec}: {a} {o[a]} -> {n[a]}')
for sec in ('featured',):
    o, n = idx(old.get(sec, []), 'status'), idx(out[sec], 'status')
    for a in n.keys() & o.keys():
        if n[a] != o[a]: lines.append(f'{sec}: {a} status "{o[a]}" -> "{n[a]}"')
used = {x['photo'] for s in ('featured', 'sold', 'team') for x in out[s]}
unused = sorted(f'l/{f}' for f in os.listdir(f'{SITE}/l') if f'l/{f}' not in used)

json.dump(out, open(old_path, 'w'), indent=1, ensure_ascii=False)
print(json.dumps(dict(changes=lines, new_photos=new_photos, unused_photos=unused,
                      unverified_featured=unverified, team_featured_no_longer_active=missing_team_featured,
                      counts={k: len(out[k]) for k in ('featured', 'sold', 'team')}), indent=1))

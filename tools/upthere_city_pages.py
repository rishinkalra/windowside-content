#!/usr/bin/env python3
"""Up There city pages: "When can I see the space station from <city>?", rebuilt every day.

    pip install skyfield
    python3 tools/upthere_city_pages.py            # writes docs/upthere/tonight/*.html and docs/upthere/sitemap.xml

Uses the same rules as the app (UpThere/Orbit/PassFinder.swift and VisibilityScore): a pass counts while the
station is at least 10 degrees up, in sunlight, and the sun is at least 6 degrees below your horizon. Brightness
uses the app's standard magnitudes and phase law, and the 0-100 score uses the app's weights (no cloud forecast
here, so the page says to check the weather). Orbits come from CelesTrak, fetched fresh on every run.
"""
import datetime as dt, html, math, pathlib, urllib.request
from zoneinfo import ZoneInfo
from skyfield.api import load, wgs84, EarthSatellite

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "upthere" / "tonight"
BASE = "https://rishinkalra.github.io/windowside-content/upthere/"
STORE = "https://apps.apple.com/app/apple-store/id6835134454?pt=129732472&ct=web-city&mt=8"
DAYS = 7

# (name, slug, lat, lon, time zone, country)
CITIES = [
    ("Delhi", "delhi", 28.61, 77.21, "Asia/Kolkata", "India"),
    ("Mumbai", "mumbai", 19.08, 72.88, "Asia/Kolkata", "India"),
    ("Bengaluru", "bengaluru", 12.97, 77.59, "Asia/Kolkata", "India"),
    ("Hyderabad", "hyderabad", 17.39, 78.49, "Asia/Kolkata", "India"),
    ("Chennai", "chennai", 13.08, 80.27, "Asia/Kolkata", "India"),
    ("Kolkata", "kolkata", 22.57, 88.36, "Asia/Kolkata", "India"),
    ("Pune", "pune", 18.52, 73.86, "Asia/Kolkata", "India"),
    ("Ahmedabad", "ahmedabad", 23.02, 72.57, "Asia/Kolkata", "India"),
    ("Jaipur", "jaipur", 26.91, 75.79, "Asia/Kolkata", "India"),
    ("Lucknow", "lucknow", 26.85, 80.95, "Asia/Kolkata", "India"),
    ("Kota", "kota", 25.21, 75.86, "Asia/Kolkata", "India"),
    ("Chandigarh", "chandigarh", 30.73, 76.78, "Asia/Kolkata", "India"),
    ("Indore", "indore", 22.72, 75.86, "Asia/Kolkata", "India"),
    ("Bhopal", "bhopal", 23.26, 77.41, "Asia/Kolkata", "India"),
    ("Nagpur", "nagpur", 21.15, 79.09, "Asia/Kolkata", "India"),
    ("Surat", "surat", 21.17, 72.83, "Asia/Kolkata", "India"),
    ("Patna", "patna", 25.59, 85.14, "Asia/Kolkata", "India"),
    ("Varanasi", "varanasi", 25.32, 82.97, "Asia/Kolkata", "India"),
    ("Dehradun", "dehradun", 30.32, 78.03, "Asia/Kolkata", "India"),
    ("Guwahati", "guwahati", 26.14, 91.74, "Asia/Kolkata", "India"),
    ("Bhubaneswar", "bhubaneswar", 20.30, 85.82, "Asia/Kolkata", "India"),
    ("Kochi", "kochi", 9.93, 76.27, "Asia/Kolkata", "India"),
    ("Thiruvananthapuram", "thiruvananthapuram", 8.52, 76.94, "Asia/Kolkata", "India"),
    ("Coimbatore", "coimbatore", 11.02, 76.96, "Asia/Kolkata", "India"),
    ("Goa", "goa", 15.50, 73.83, "Asia/Kolkata", "India"),
    ("London", "london", 51.51, -0.13, "Europe/London", "UK"),
    ("Manchester", "manchester", 53.48, -2.24, "Europe/London", "UK"),
    ("Dublin", "dublin", 53.35, -6.26, "Europe/Dublin", "Ireland"),
    ("Paris", "paris", 48.86, 2.35, "Europe/Paris", "France"),
    ("Berlin", "berlin", 52.52, 13.40, "Europe/Berlin", "Germany"),
    ("Amsterdam", "amsterdam", 52.37, 4.90, "Europe/Amsterdam", "Netherlands"),
    ("New York", "new-york", 40.71, -74.01, "America/New_York", "USA"),
    ("Chicago", "chicago", 41.88, -87.63, "America/Chicago", "USA"),
    ("Houston", "houston", 29.76, -95.37, "America/Chicago", "USA"),
    ("Los Angeles", "los-angeles", 34.05, -118.24, "America/Los_Angeles", "USA"),
    ("San Francisco", "san-francisco", 37.77, -122.42, "America/Los_Angeles", "USA"),
    ("Toronto", "toronto", 43.65, -79.38, "America/Toronto", "Canada"),
    ("Dubai", "dubai", 25.20, 55.27, "Asia/Dubai", "UAE"),
    ("Singapore", "singapore", 1.35, 103.82, "Asia/Singapore", "Singapore"),
    ("Sydney", "sydney", -33.87, 151.21, "Australia/Sydney", "Australia"),
    ("Melbourne", "melbourne", -37.81, 144.96, "Australia/Melbourne", "Australia"),
    ("Auckland", "auckland", -36.85, 174.76, "Pacific/Auckland", "New Zealand"),
]

# NORAD id, name on the page, standard magnitude (same as the app's OrbitDataService)
STATIONS = [(25544, "International Space Station", "Space Station", -1.8),
            (48274, "Tiangong (China's space station)", "Tiangong", -0.9)]

COMPASS = ["north", "north-east", "east", "south-east", "south", "south-west", "west", "north-west"]


def compass(az):
    return COMPASS[int(((az % 360) + 22.5) // 45) % 8]


def height_words(el):
    return "almost overhead" if el >= 75 else "high up" if el >= 50 else "halfway up" if el >= 30 else "low"


def verdict(score):
    return ("Great view" if score >= 80 else "Good view" if score >= 60 else "Fair view" if score >= 40
            else "Hard to spot" if score >= 20 else "Unlikely to see")


def fetch_tle(norad):
    url = f"https://celestrak.org/NORAD/elements/gp.php?CATNR={norad}&FORMAT=tle"
    req = urllib.request.Request(url, headers={"User-Agent": "UpThere-city-pages/1.0"})
    lines = urllib.request.urlopen(req, timeout=30).read().decode().strip().splitlines()
    return [l.strip() for l in lines if l.strip()][-2:]


def passes(sat, std_mag, city, ts, eph, start, end):
    """Visible passes between start and end (UTC datetimes), sampled every 10 seconds."""
    _, _, lat, lon, *_ = city
    topos = wgs84.latlon(lat, lon)
    earth, sun = eph["earth"], eph["sun"]
    t0, t1 = ts.from_datetime(start), ts.from_datetime(end)
    times, events = sat.find_events(topos, t0, t1, altitude_degrees=10.0)
    out, rise = [], None
    for t, e in zip(times, events):
        if e == 0:
            rise = t
        elif e == 2 and rise is not None:
            n = max(2, int((t.tt - rise.tt) * 86400 / 10))
            tt = ts.tt_jd([rise.tt + (t.tt - rise.tt) * i / n for i in range(n + 1)])
            diff = sat - topos
            alt, az, dist = diff.at(tt).altaz()
            lit = sat.at(tt).is_sunlit(eph)
            sun_alt = (earth + topos).at(tt).observe(sun).apparent().altaz()[0].degrees
            ok = [i for i in range(n + 1) if lit[i] and sun_alt[i] <= -6.0 and alt.degrees[i] >= 10.0]
            rise = None
            if not ok:
                continue
            i0, i1 = ok[0], ok[-1]
            seg = [i for i in range(i0, i1 + 1) if i in set(ok)]
            ip = max(seg, key=lambda i: alt.degrees[i])
            # brightness at the highest point: the app's phase law
            sat_pos = sat.at(tt[ip]).position.km
            sun_pos = earth.at(tt[ip]).observe(sun).position.km
            obs_pos = topos.at(tt[ip]).position.km
            def unit(v):
                m = math.sqrt(sum(x * x for x in v)); return [x / m for x in v]
            to_sun = unit([sun_pos[k] - sat_pos[k] for k in range(3)])
            to_obs = unit([obs_pos[k] - sat_pos[k] for k in range(3)])
            ph = math.acos(max(-1, min(1, sum(a * b for a, b in zip(to_sun, to_obs)))))
            f = max((math.sin(ph) + (math.pi - ph) * math.cos(ph)) / math.pi, 1e-4)
            mag = std_mag + 5 * math.log10(dist.km[ip] / 1000) - 2.5 * math.log10(f)
            dur = (tt[i1].tt - tt[i0].tt) * 86400
            peak = alt.degrees[ip]
            s = (35 * min(1, max(0, (peak - 10) / 50)) + 35 * min(1, max(0, (0.5 - mag) / 4))
                 + 15 * min(1, max(0, (-sun_alt[ip] - 6) / 8)) + 15 * min(1, dur / 360))
            out.append(dict(start=tt[i0].utc_datetime(), end=tt[i1].utc_datetime(), peak_el=peak,
                            from_az=az.degrees[i0], peak_az=az.degrees[ip], to_az=az.degrees[i1],
                            minutes=max(1, round(dur / 60)), mag=mag, score=round(s)))
    return out


CSS = """
  :root { color-scheme: dark; --ink: #f5f5f2; --muted: #a9adb5; --bg: #000; --line: #1f2125; --accent: #ff6b2c; }
  body { margin: 0; background: var(--bg); color: var(--ink); font: 17px/1.6 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }
  main { max-width: 720px; margin: 0 auto; padding: 36px 16px 64px; }
  h1 { font-size: 30px; line-height: 1.2; margin: 0 0 6px; }
  h2 { font-size: 20px; margin: 32px 0 8px; }
  p { margin: 0 0 12px; } a { color: inherit; }
  .lead, .small { color: var(--muted); } .small { font-size: 14px; }
  .bar { height: 6px; width: 64px; background: var(--accent); border-radius: 3px; margin-bottom: 20px; }
  .pass { border-top: 1px solid var(--line); padding: 14px 0; }
  .when { font-weight: 650; } .verdict { color: var(--accent); font-weight: 600; }
  .cta { display: inline-block; margin: 8px 0 4px; padding: 12px 18px; background: var(--accent); color: #000;
         border-radius: 999px; font-weight: 650; text-decoration: none; }
  .cities a { display: inline-block; margin: 0 14px 8px 0; }
"""


def page(title, description, canonical, body):
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<meta name="description" content="{html.escape(description)}">
<link rel="canonical" href="{canonical}">
<meta property="og:title" content="{html.escape(title)}">
<meta property="og:description" content="{html.escape(description)}">
<meta name="apple-itunes-app" content="app-id=6835134454">
<style>{CSS}</style>
</head>
<body>
<main>
<div class="bar"></div>
{body}
</main>
</body>
</html>
"""


def city_page(city, found, now):
    name, slug, lat, lon, tzname, country = city
    tz = ZoneInfo(tzname)
    zone = dt.datetime.now(tz).strftime("%Z")
    good = [p for p in found if p["score"] >= 20]
    rows = []
    for p in good:
        st = p["start"].astimezone(tz)
        when = st.strftime("%a %-d %b, %-I:%M %p")
        rise = "stays low" if p["peak_el"] < 30 else "climbs " + height_words(p["peak_el"])
        look = (f"Look {compass(p['from_az'])}. It {rise} ({round(p['peak_el'])}°) in the {compass(p['peak_az'])} "
                f"and leaves to the {compass(p['to_az'])}.")
        rows.append(f"""<div class="pass" data-end="{int(p['end'].timestamp() * 1000)}"><div class="when">{when} · {html.escape(p['station'])}</div>
<div>{look} Visible for about {p['minutes']} minute{'s' if p['minutes'] != 1 else ''}.</div>
<div class="small"><span class="verdict">{verdict(p['score'])}</span> · score {p['score']}/100 before clouds</div></div>""")
    best = max(good, key=lambda p: p["score"]) if good else None
    if best:
        b = best["start"].astimezone(tz)
        summary = (f"The best chance this week: {b.strftime('%A %-d %B at %-I:%M %p')}, "
                   f"{best['station']} looking {compass(best['from_az'])}.")
    else:
        summary = ("No easy passes over {} in the next seven days. Stations come in runs around dusk and dawn, "
                   "with quiet spells of a week or more between. Check back in a few days.").format(name)
    updated = now.astimezone(tz).strftime("%-d %B %Y, %-I:%M %p")
    title = f"When can I see the space station from {name}? Passes this week"
    desc = (f"Every visible pass of the International Space Station and Tiangong over {name} in the next 7 days: "
            f"time, direction and how bright. Updated daily.")
    body = f"""<h1>See the space station from {html.escape(name)}</h1>
<p class="lead">{html.escape(summary)}</p>
<p class="small">Times are {zone}, for the centre of {html.escape(name)}. Worked out from the latest orbit data on {updated}. Times can shift by a minute as orbits are updated.</p>
<a class="cta" href="{STORE}">Get an alert before each pass</a>
<p class="small">Up There is free on iPhone. It works this out for exactly where you are, adds the cloud forecast, and buzzes you before the station comes over.</p>
<h2>Passes over {html.escape(name)} in the next 7 days</h2>
{''.join(rows) if rows else '<p>None bright enough to spot this week.</p>'}
<script>document.querySelectorAll(".pass[data-end]").forEach(function (e) {{ if (+e.dataset.end < Date.now()) e.remove(); }});</script>
<h2>How to spot it</h2>
<p>Go out a few minutes early and face the direction above. The station looks like a bright, steady star sliding across the sky: no blinking lights, no sound. It takes a few minutes to cross. Sometimes it fades out before the horizon, as it moves into Earth's shadow.</p>
<p>You can only see it when your sky is dark but the station, 400 km up, is still in sunlight. That's why passes come around dusk and dawn.</p>
<h2>Other cities</h2>
<p class="cities"><a href="./">All cities</a></p>
<p class="small"><a href="../what-is-that-line-of-lights.html">What's that line of lights in the sky?</a> · <a href="../plane-satellite-or-space-station.html">Plane, satellite or space station?</a></p>
"""
    return page(title, desc, f"{BASE}tonight/{slug}.html", body)


def index_page(now):
    by = {}
    for c in CITIES:
        by.setdefault(c[5], []).append(c)
    parts = []
    for country, cs in by.items():
        links = " ".join(f'<a href="{c[1]}.html">{html.escape(c[0])}</a>' for c in cs)
        parts.append(f"<h2>{html.escape(country)}</h2><p class=\"cities\">{links}</p>")
    body = f"""<h1>When can I see the space station?</h1>
<p class="lead">Pick your city to see every pass of the International Space Station and China's Tiangong station in the next seven days: what time, which way to look, and how bright.</p>
<a class="cta" href="{STORE}">Get it for exactly where you are</a>
{''.join(parts)}
<p class="small">Updated {now.strftime('%-d %B %Y')}.</p>
"""
    return page("When can I see the space station? Passes over your city this week",
                "Space station passes this week for cities in India and around the world: time, direction and brightness.",
                f"{BASE}tonight/", body)


def main():
    ts = load.timescale()
    eph = load("de421.bsp")
    sats = []
    for norad, name, short, std in STATIONS:
        l1, l2 = fetch_tle(norad)
        sats.append((EarthSatellite(l1, l2, name, ts), short, std))
    now = dt.datetime.now(dt.timezone.utc).replace(second=0, microsecond=0)
    OUT.mkdir(parents=True, exist_ok=True)
    for city in CITIES:
        found = []
        for sat, short, std in sats:
            for p in passes(sat, std, city, ts, eph, now, now + dt.timedelta(days=DAYS)):
                p["station"] = short
                found.append(p)
        found.sort(key=lambda p: p["start"])
        (OUT / f"{city[1]}.html").write_text(city_page(city, found, now))
        print(city[0], len([p for p in found if p["score"] >= 20]), "passes")
    (OUT / "index.html").write_text(index_page(now))
    urls = [f"{BASE}tonight/", f"{BASE}what-is-that-line-of-lights.html", f"{BASE}plane-satellite-or-space-station.html"]
    urls += [f"{BASE}tonight/{c[1]}.html" for c in CITIES]
    day = now.strftime("%Y-%m-%d")
    (ROOT / "docs" / "upthere" / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + "".join(f"  <url><loc>{u}</loc><lastmod>{day}</lastmod></url>\n" for u in urls) + "</urlset>\n")


if __name__ == "__main__":
    main()

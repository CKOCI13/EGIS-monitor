#!/usr/bin/env python3
"""EGIS monitor: watch an Egis XD relay (chassis batteries <-> rear busbar) on a Victron GX device.

Monitor only. The Egis relay's yellow wire is grounded while the relay is closed; wired to a Cerbo GX
digital input, Venus OS (dbus-digitalinputs) publishes it on D-Bus. This script reads that input and adds
what the GX doesn't keep on its own:

  * the relay state as Connected / Isolated, with a debounce so a contact bounce isn't counted
  * a log of every switch, with the 12 V and 48 V voltages and the D1 converter's state at that moment
    (when the Nomadic D1/D2 monitor is installed)
  * switch counts (today, last hour, total), time connected / isolated, and a "cycling" warning when the
    relay switches back and forth too often
  * a 24-hour timeline and a small read-only web page: http://<gx-ip>:8089

It never writes anything to the relay or the digital input.

Usage:
  egis_monitor.py              run as a service (reads D-Bus, serves the web page)
  egis_monitor.py --monitor    print the input state and switches in the terminal
  egis_monitor.py --simulate   pretend relay that switches every 20-60 s (no D-Bus needed)
"""

import argparse
import configparser
import json
import logging
import os
import random
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = '0.1.0'
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
log = logging.getLogger('egis-monitor')

CONNECTED, ISOLATED, UNKNOWN = 'Connected', 'Isolated', 'Unknown'

DEFAULTS = {
    'input': {
        # auto = the digital input whose name contains "egis"; otherwise its device instance number
        'service': 'auto',
        # Raw /InputState value that means "relay closed" (yellow wire grounded). See README, "Check it".
        'closed_state': '0',
        'poll_interval': '0.5',
        # A new state must hold this long before it counts (contact bounce, LED flash patterns)
        'debounce': '2.0',
    },
    'cycling': {
        # Warn when the relay switches more than this many times within window_minutes
        'max_switches': '6',
        'window_minutes': '60',
    },
    'context': {
        # yes = record the 12 V / 48 V voltages and D1 state from the Nomadic D1/D2 monitor at each switch
        'nomadic': 'yes',
    },
    'web': {
        'port': '8089',
        'bind': '0.0.0.0',
    },
}

HISTORY_SECONDS = 24 * 3600
MAX_EVENTS = 500


def load_config(path):
    cfg = configparser.ConfigParser(inline_comment_prefixes=(';', '#'))
    cfg.read_dict(DEFAULTS)
    if os.path.exists(path):
        cfg.read(path)
    return cfg


# --------------------------------------------------------------------------- state machine
class RelayTracker:
    """Turns raw input samples into debounced relay states, switch events and running totals.

    Pure logic: no D-Bus, no clock of its own (every call passes the time), so it is easy to test.
    """

    def __init__(self, debounce=2.0, max_switches=6, window=3600.0, totals=None):
        self.debounce = debounce
        self.max_switches = max_switches
        self.window = window
        self.state = UNKNOWN
        self.since = None              # time the current state started
        self._candidate = None         # (state, first time seen) while waiting out the debounce
        self.events = []               # newest last: {'time', 'state', 'context'}
        t = totals or {}
        self.total_switches = int(t.get('total_switches', 0))
        self.seconds = {CONNECTED: float(t.get('connected_s', 0.0)), ISOLATED: float(t.get('isolated_s', 0.0))}
        self.events = list(t.get('events', []))[-MAX_EVENTS:]
        self._last_time = None

    def sample(self, now, raw_state, context=None):
        """Feed one reading (CONNECTED / ISOLATED / UNKNOWN). Returns the event dict if the state changed."""
        if self._last_time is not None and self.state in self.seconds:
            gap = now - self._last_time
            if 0 < gap < 60:           # don't count a long outage (script stopped) as time in a state
                self.seconds[self.state] += gap
        self._last_time = now

        if raw_state == self.state:
            self._candidate = None
            return None
        if self._candidate is None or self._candidate[0] != raw_state:
            self._candidate = (raw_state, now)
        if self.state != UNKNOWN and now - self._candidate[1] < self.debounce:
            return None

        previous = self.state
        self.state, self.since = raw_state, self._candidate[1]
        self._candidate = None
        if previous == UNKNOWN or raw_state == UNKNOWN:
            return None                # start-up or lost input: not a switch
        self.total_switches += 1
        event = {'time': self.since, 'state': raw_state, 'context': context or {}}
        self.events.append(event)
        del self.events[:-MAX_EVENTS]
        return event

    def switches_since(self, start):
        return sum(1 for e in self.events if e['time'] >= start)

    def cycling(self, now):
        return self.switches_since(now - self.window) > self.max_switches

    def summary(self, now):
        midnight = time.mktime(time.localtime(now)[:3] + (0, 0, 0, 0, 0, -1))
        return {
            'state': self.state,
            'since': self.since,
            'switches_last_hour': self.switches_since(now - 3600),
            'switches_today': self.switches_since(midnight),
            'switches_total': self.total_switches,
            'connected_hours': round(self.seconds[CONNECTED] / 3600, 2),
            'isolated_hours': round(self.seconds[ISOLATED] / 3600, 2),
            'cycling': self.cycling(now),
            'events': self.events[-50:][::-1],
        }

    def totals(self):
        return {'total_switches': self.total_switches, 'connected_s': self.seconds[CONNECTED],
                'isolated_s': self.seconds[ISOLATED], 'events': self.events}


def timeline(events, now, current_state, since):
    """Segments (start, end, state) covering the last 24 h, for the web page's bar."""
    start = now - HISTORY_SECONDS
    points = [(e['time'], e['state']) for e in events if e['time'] >= start]
    segs, t, state = [], start, None
    before = [e for e in events if e['time'] < start]
    if before:
        state = before[-1]['state']
    for when, new in points:
        if state is not None:
            segs.append((t, when, state))
        t, state = when, new
    if state is None:
        state, t = current_state, (since or start)
    segs.append((max(t, start), now, state))
    return segs


# --------------------------------------------------------------------------- D-Bus (Venus OS)
class DbusReader:
    """Reads the digital input and, if present, the Nomadic D1/D2 monitor. Read-only."""

    def __init__(self, cfg):
        import dbus                    # only needed on the GX
        self.dbus = dbus
        self.bus = dbus.SystemBus()
        self.want = cfg.get('input', 'service').strip().lower()
        self.closed_state = cfg.getint('input', 'closed_state')
        self.use_nomadic = cfg.getboolean('context', 'nomadic')
        self.service = None
        self.nomadic = None
        self._next_scan = 0

    def _value(self, service, path):
        try:
            return self.bus.get_object(service, path, introspect=False).GetValue(
                dbus_interface='com.victronenergy.BusItem')
        except Exception:
            return None

    def _scan(self):
        names = [str(n) for n in self.bus.list_names()]
        inputs = [n for n in names if n.startswith('com.victronenergy.digitalinput.')]
        found = None
        for name in inputs:
            label = '%s %s' % (self._value(name, '/CustomName') or '', self._value(name, '/ProductName') or '')
            instance = self._value(name, '/DeviceInstance')
            if self.want == 'auto' and 'egis' in label.lower():
                found = name
            elif self.want != 'auto' and str(instance) == self.want:
                found = name
        if found != self.service:
            log.info('Digital input: %s', found or 'not found (name one "Egis relay" on the GX, see README)')
        self.service = found
        if self.use_nomadic:
            self.nomadic = next((n for n in names if n.startswith(('com.victronenergy.alternator.',
                                 'com.victronenergy.dcdc.'))
                                 and 'nomadic' in str(self._value(n, '/ProductName') or '').lower()), None)

    def read(self):
        now = time.time()
        if self.service is None or now >= self._next_scan:
            self._scan()
            self._next_scan = now + 30
        if self.service is None:
            return UNKNOWN
        raw = self._value(self.service, '/InputState')
        if raw is None:
            self.service = None
            return UNKNOWN
        return CONNECTED if int(raw) == self.closed_state else ISOLATED

    def context(self):
        if not self.nomadic:
            return {}
        out = {}
        for key, path in (('v12', '/GenericInput/lv_voltage/Value'), ('v48', '/GenericInput/hv_voltage/Value'),
                          ('a12', '/GenericInput/lv_current/Value')):
            v = self._value(self.nomadic, path)
            if v is not None and v != []:
                out[key] = round(float(v), 1)
        status = self._value(self.nomadic, '/GenericInput/status/Value')
        if status is not None and status != []:
            labels = self._value(self.nomadic, '/GenericInput/status/Settings/Labels')
            try:
                out['d1'] = str(labels[int(status)]) if labels else int(status)
            except (IndexError, TypeError, ValueError):
                out['d1'] = int(status)
        return out


class SimReader:
    def __init__(self):
        self.state, self.next_flip = CONNECTED, time.time() + 20

    def read(self):
        if time.time() >= self.next_flip:
            self.state = ISOLATED if self.state == CONNECTED else CONNECTED
            self.next_flip = time.time() + random.uniform(20, 60)
        return self.state

    def context(self):
        return {'v12': round(random.uniform(12.4, 13.5), 1), 'v48': 53.2, 'd1': 'Standby'}


# --------------------------------------------------------------------------- web page
PAGE = """<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>EGIS monitor</title><style>
body{font-family:system-ui,sans-serif;background:#0d1b2a;color:#e0e6ee;margin:0;padding:16px}
.card{background:#1b2b3d;border-radius:10px;padding:14px;margin-bottom:12px}
.big{font-size:2.2em;font-weight:600}.Connected{color:#4cc38a}.Isolated{color:#f2a541}.Unknown{color:#999}
.warn{background:#7a2e2e}table{width:100%;border-collapse:collapse}td,th{padding:4px 6px;text-align:left;
border-bottom:1px solid #2c3e52}#bar{display:flex;height:22px;border-radius:4px;overflow:hidden}
#bar div{height:100%}.lbl{color:#9fb0c3;font-size:.85em}</style></head><body>
<div class="card"><div class="lbl">Egis relay (chassis batteries &harr; rear busbar)</div>
<div id="state" class="big">&hellip;</div><div id="since" class="lbl"></div></div>
<div id="cyc" class="card warn" style="display:none">The relay is switching often: <span id="cycn"></span>
switches in the last hour. See README, "Cycling".</div>
<div class="card"><div class="lbl">Last 24 hours (green = connected, orange = isolated)</div><div id="bar"></div></div>
<div class="card"><table><tr><td>Switches last hour</td><td id="h"></td></tr><tr><td>Switches today</td>
<td id="d"></td></tr><tr><td>Switches total</td><td id="t"></td></tr><tr><td>Hours connected / isolated</td>
<td id="hrs"></td></tr></table></div>
<div class="card"><div class="lbl">Switch log (newest first)</div><table id="log"></table></div>
<div class="lbl">EGIS monitor v__VERSION__ &middot; read only</div>
<script>
function ago(s){s=Math.max(0,Math.round(s));if(s<120)return s+' s';if(s<7200)return Math.round(s/60)+' min';
return (s/3600).toFixed(1)+' h'}
async function tick(){try{const r=await fetch('api/status');const j=await r.json();const now=j.now;
const st=document.getElementById('state');st.textContent=j.state;st.className='big '+j.state;
document.getElementById('since').textContent=j.since?('for '+ago(now-j.since)):'';
document.getElementById('cyc').style.display=j.cycling?'block':'none';
document.getElementById('cycn').textContent=j.switches_last_hour;
h.textContent=j.switches_last_hour;d.textContent=j.switches_today;t.textContent=j.switches_total;
hrs.textContent=j.connected_hours+' / '+j.isolated_hours;
const bar=document.getElementById('bar');bar.innerHTML='';const span=86400;
for(const [a,b,s] of j.timeline){const e=document.createElement('div');e.style.width=((b-a)/span*100)+'%';
e.style.background=s=='Connected'?'#4cc38a':s=='Isolated'?'#f2a541':'#555';e.title=s;bar.appendChild(e)}
let rows='<tr><th>Time</th><th>Relay</th><th>12 V</th><th>48 V</th><th>D1</th></tr>';
for(const e of j.events){const c=e.context||{};rows+='<tr><td>'+new Date(e.time*1000).toLocaleString()+
'</td><td class="'+e.state+'">'+e.state+'</td><td>'+(c.v12??'')+'</td><td>'+(c.v48??'')+'</td><td>'+
(c.d1??'')+'</td></tr>'}document.getElementById('log').innerHTML=rows}catch(e){}}
tick();setInterval(tick,2000);
</script></body></html>"""


def make_handler(monitor):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, body, ctype):
            data = body.encode()
            self.send_response(200)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path.split('?')[0].rstrip('/') in ('', '/index.html'):
                self._send(PAGE.replace('__VERSION__', VERSION), 'text/html; charset=utf-8')
            elif self.path.startswith('/api/status'):
                self._send(json.dumps(monitor.status()), 'application/json')
            else:
                self.send_error(404)
    return Handler


# --------------------------------------------------------------------------- main loop
class Monitor:
    def __init__(self, cfg, reader, totals_path):
        self.cfg, self.reader, self.totals_path = cfg, reader, totals_path
        totals = {}
        try:
            with open(totals_path) as f:
                totals = json.load(f)
        except (OSError, ValueError):
            pass
        self.tracker = RelayTracker(cfg.getfloat('input', 'debounce'), cfg.getint('cycling', 'max_switches'),
                                    cfg.getfloat('cycling', 'window_minutes') * 60, totals)
        self.lock = threading.Lock()
        self._warned = False

    def save(self):
        tmp = self.totals_path + '.tmp'
        try:
            with self.lock, open(tmp, 'w') as f:
                json.dump(self.tracker.totals(), f)
            os.replace(tmp, self.totals_path)
        except OSError as e:
            log.warning('Could not save %s: %s', self.totals_path, e)

    def status(self):
        now = time.time()
        with self.lock:
            s = self.tracker.summary(now)
            s['timeline'] = timeline(self.tracker.events, now, self.tracker.state, self.tracker.since)
        s['now'], s['version'] = now, VERSION
        return s

    def step(self, quiet=False):
        raw = self.reader.read()
        now = time.time()
        context = self.reader.context() if raw != self.tracker.state else None
        with self.lock:
            event = self.tracker.sample(now, raw, context)
            cycling = self.tracker.cycling(now)
        if event:
            self.save()
            c = event['context']
            msg = 'Relay %s  12V=%s 48V=%s D1=%s' % (event['state'], c.get('v12', '?'), c.get('v48', '?'),
                                                     c.get('d1', '?'))
            print(time.strftime('%H:%M:%S ') + msg) if quiet else log.info(msg)
        if cycling and not self._warned:
            log.warning('Relay is cycling: more than %s switches in %s min',
                        self.cfg.get('cycling', 'max_switches'), self.cfg.get('cycling', 'window_minutes'))
        self._warned = cycling


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--monitor', action='store_true', help='print state changes in the terminal (no web page)')
    ap.add_argument('--simulate', action='store_true', help='pretend relay, no D-Bus needed')
    ap.add_argument('--config', default=os.path.join(BASE_DIR, 'config.ini'))
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(levelname)s %(message)s')
    cfg = load_config(args.config)

    reader = SimReader() if args.simulate else DbusReader(cfg)
    totals = os.path.join(BASE_DIR, 'totals-sim.json' if args.simulate else 'totals.json')
    mon = Monitor(cfg, reader, totals)
    log.info('EGIS monitor %s started (read only)', VERSION)

    port = cfg.getint('web', 'port')
    if port and not args.monitor:
        server = ThreadingHTTPServer((cfg.get('web', 'bind'), port), make_handler(mon))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        log.info('Web page on port %d', port)

    interval = cfg.getfloat('input', 'poll_interval')
    last_save = time.time()
    try:
        while True:
            mon.step(quiet=args.monitor)
            if time.time() - last_save > 300:
                mon.save()
                last_save = time.time()
            time.sleep(interval)
    except KeyboardInterrupt:
        pass
    finally:
        mon.save()


if __name__ == '__main__':
    main()

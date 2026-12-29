"""What the sandbox script gets so that the gate can act as the product's operator (design part 1, section 5 seam 5, and
part 2, section 15): write a ticket into the data folder, start the product again, start it with an empty folder and read
everything it printed. Added only for a product whose contract keeps visitors' records private; otherwise the script is
the bytes it was. Every anchor must be found exactly once, or the build says so instead of running a check it cannot run.
"""
from __future__ import annotations

_HOOKS = r'''
import hashlib


class _Hooks:
    def ticket(self, ticket, seconds):
        folder = os.path.join(data_dir, "owner-access", "tickets")
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, hashlib.sha256(ticket.encode()).hexdigest() + ".json"), "w") as f:
            json.dump({"v": 1, "expires": int(time.time() + seconds)}, f)

    def _stop(self):
        global p
        if p.poll() is None:
            p.terminate()
        try:
            p.wait(timeout=3)
        except Exception:
            p.kill()
            p.wait(timeout=3)

    def _start(self):
        global p
        log.seek(0, 2)
        p = subprocess.Popen(c["start"], env=env, stdout=log, stderr=subprocess.STDOUT)
        until = time.time() + 20
        while time.time() < until and p.poll() is None:
            try:
                urllib.request.urlopen("http://127.0.0.1:%d%s" % (port, path), timeout=2)
                return "http://127.0.0.1:%d" % port
            except urllib.error.HTTPError:
                return "http://127.0.0.1:%d" % port
            except Exception:
                time.sleep(0.4)
        raise RuntimeError("the app did not answer on its health path after it was started again")

    def restart(self):
        self._stop()
        return self._start()

    def fresh(self):
        global data_dir
        self._stop()
        data_dir = tempfile.mkdtemp(prefix="behavior-empty-", dir=scratch)
        env["DATA_DIR"] = data_dir
        return self._start()

    def output(self):
        self._stop()
        log.seek(0)
        return log.read().decode("utf-8", "replace")


_HOOKS = _Hooks()
'''

_RUNNER = 'build_contract=cfg["scope"])'
_BEFORE = 'ok, deadline = False, time.time() + 20\n'
# A product that logs each request fills a pipe nobody reads, and stops: its output goes to a file (web_saas_tenant_isolation
# does the same when it is in the script, and then this is already done).
_TO_FILE = (('stdout=subprocess.PIPE', 'stdout=log'),
            ('p.communicate(timeout=3)[0] or b""', '(p.wait(timeout=3), log.seek(0), log.read())[2]'),
            ('p = subprocess.Popen(', 'log = tempfile.TemporaryFile()\np = subprocess.Popen('))


def _once(text: str, anchor: str, new: str) -> str:
    if text.count(anchor) != 1:
        raise RuntimeError(f'the owner gate cannot be added to the acceptance script: {anchor!r} stands in it '
                           f'{text.count(anchor)} times')
    return text.replace(anchor, new)


def ship(script: str) -> str:
    if 'log = tempfile.TemporaryFile()' not in script:
        for old, new in _TO_FILE:
            script = _once(script, old, new)
    script = _once(script, _BEFORE, _HOOKS + _BEFORE)
    return _once(script, _RUNNER, 'build_contract=cfg["scope"], hooks=_HOOKS)')

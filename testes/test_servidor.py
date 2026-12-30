import threading
import urllib.request
from functools import partial
from http.server import ThreadingHTTPServer

from mesa.servidor import Painel


def test_navegador_sempre_confere_versao_nova(tmp_path):
    (tmp_path / "placar.js").write_text("// ação"); s = ThreadingHTTPServer(("127.0.0.1", 0), partial(Painel, directory=str(tmp_path)))
    threading.Thread(target=s.serve_forever, daemon=True).start(); u = f"http://127.0.0.1:{s.server_port}/placar.js?v=3"
    r = urllib.request.urlopen(u); assert r.headers["Cache-Control"] == "no-cache" and "javascript" in r.headers["Content-Type"] and r.read().decode() == "// ação"
    try: urllib.request.urlopen(urllib.request.Request(u, headers={"If-Modified-Since": r.headers["Last-Modified"]})); assert False
    except urllib.error.HTTPError as e: assert e.code == 304
    s.shutdown()

"""Servidor do painel. Igual ao http.server, mas manda o navegador conferir se há versão nova antes de usar a que guardou."""
import sys
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer


class Painel(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript; charset=utf-8", ".json": "application/json; charset=utf-8"}

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache"); super().end_headers()

    def log_message(self, *a): pass


if __name__ == "__main__":
    ThreadingHTTPServer(("", int(sys.argv[1])), partial(Painel, directory=sys.argv[2])).serve_forever()

"""Un serveur HTTP local, dans un thread, dont chaque test règle les réponses.

Aucun accès à Internet : le serveur écoute sur 127.0.0.1, sur un port libre choisi par le système.
"""

import threading
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


@dataclass
class ServeurTest:
    # (statut, corps, en-têtes) ; une fois la liste épuisée, la dernière réponse se répète
    reponses: list[tuple[int, bytes, dict[str, str]]] = field(
        default_factory=lambda: [(200, b"", {})]
    )
    # si renseigné : le serveur envoie cet ETag et répond 304 quand on le lui renvoie
    etag: str | None = None
    requetes: list[dict[str, str]] = field(default_factory=list)
    corps_recus: list[bytes] = field(default_factory=list)  # corps des POST (alerte Discord)
    url: str = ""

    def reponse_suivante(self) -> tuple[int, bytes, dict[str, str]]:
        index = min(len(self.requetes) - 1, len(self.reponses) - 1)
        return self.reponses[index]


def demarrer(serveur: ServeurTest) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802 (nom imposé par http.server)
            longueur = int(self.headers.get("Content-Length", 0))
            serveur.corps_recus.append(self.rfile.read(longueur))
            self.do_GET()  # même réponse qu'un GET

        def do_GET(self) -> None:  # noqa: N802 (nom imposé par http.server)
            serveur.requetes.append(dict(self.headers))
            if serveur.etag and self.headers.get("If-None-Match") == serveur.etag:
                self.send_response(304)
                self.send_header("ETag", serveur.etag)
                self.end_headers()
                return
            statut, corps, entetes = serveur.reponse_suivante()
            self.send_response(statut)
            for nom, valeur in entetes.items():
                self.send_header(nom, valeur)
            if serveur.etag:
                self.send_header("ETag", serveur.etag)
            self.send_header("Content-Length", str(len(corps)))
            self.end_headers()
            self.wfile.write(corps)

        def log_message(self, *args) -> None:  # pas de bruit dans la sortie de pytest
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    serveur.url = f"http://127.0.0.1:{httpd.server_address[1]}/flux.xml"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd

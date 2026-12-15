"""Serve a deterministic Nominatim response for the temple capture scenario."""

import json
import threading
import unicodedata
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit


class TempleLookup(BaseHTTPRequestHandler):
    """Return a single synthetic temple result for the expected lookup."""

    def do_POST(self):
        if self.path != "/v1/forward":
            self.send_error(404)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4096:
                raise ValueError("invalid fixture request size")
            payload = json.loads(self.rfile.read(size))
            request = urlsplit(payload["url"])
            if (
                request.scheme != "https"
                or request.netloc != "nominatim.openstreetmap.org"
                or request.path != "/search"
                or payload["json"] is not None
            ):
                raise ValueError("unexpected fixture target")
        except (KeyError, TypeError, ValueError):
            self.send_error(400)
            return
        params = parse_qs(request.query)
        name = params.get("q", [""])[0].partition(",")[0]
        normalized = unicodedata.normalize("NFKD", name.casefold())
        normalized = "".join(character for character in normalized if character.isalnum())
        result = []
        temple_names = {"zenkoji", "zenkojitemple", "zenkojibuddhisttemple", "善光寺"}
        if normalized in temple_names and params.get("countrycodes") == ["jp"]:
            result = [
                {
                    "name": "Zenkōji Temple",
                    "display_name": "Zenkōji Temple, Nagano, Japan",
                    "address": {"city": "Nagano", "country_code": "jp"},
                    "addresstype": "place_of_worship",
                    "lat": "36.6616",
                    "lon": "138.1877",
                    "osm_type": "way",
                    "osm_id": 10001,
                }
            ]
        if self.server.onsen and params.get("countrycodes") == ["jp"]:
            ryokan = None
            property_name = normalized.removesuffix("onsen").removesuffix("ryokan")
            if property_name == "otarukourakuen":
                ryokan = ("Otaru Kourakuen", "Otaru", "43.174", "141.045", 10002)
            elif property_name == "akantsurugabessohinanoza":
                ryokan = ("Akan Tsuruga Besso Hinanoza", "Kushiro", "43.434", "144.097", 10003)
            if ryokan:
                title, city, latitude, longitude, provider_id = ryokan
                result = [
                    {
                        "name": title,
                        "display_name": f"{title}, {city}, Hokkaido, Japan",
                        "namedetails": {"name": title, "alt_name": f"{title} Ryokan"},
                        "address": {"city": city, "state": "Hokkaido", "country_code": "jp"},
                        "addresstype": "hotel",
                        "lat": latitude,
                        "lon": longitude,
                        "osm_type": "node",
                        "osm_id": provider_id,
                    }
                ]
        body = json.dumps(result).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, _format, *_args):
        """Keep request contents out of UAT output."""


@contextmanager
def nominatim_fixture(*, onsen=False):
    """Run the fixture on a disposable loopback port."""
    with ThreadingHTTPServer(("127.0.0.1", 0), TempleLookup) as server:
        server.onsen = onsen
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join()

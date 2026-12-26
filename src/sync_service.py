import io
import json
import secrets
import socket
import threading
import urllib.request
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import qrcode
from qrcode.image.pil import PilImage

import database


def get_local_ip() -> str:
    """Return the device's LAN IPv4 address."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(1.0)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    try:
        return socket.gethostbyname(socket.gethostname())
    except Exception:
        return "127.0.0.1"


def make_qr_png_bytes(data: str) -> bytes:
    """Generate a high-contrast PNG QR code in memory."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(image_factory=PilImage, fill_color="#0f172a", back_color="#ffffff")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def start_sync_server(on_peer_sync=None) -> tuple[ThreadingHTTPServer, str, bytes]:
    """Start a temporary bidirectional LAN HTTP server for 2-way QR sync."""
    token = secrets.token_urlsafe(6)
    expected_path = f"/sync?t={token}"

    class SyncHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != expected_path:
                self.send_response(403)
                self.end_headers()
                return
            payload_bytes = json.dumps(
                {
                    "app": "PharmaSave",
                    "inventory_date": datetime.now().strftime("%Y-%m-%d"),
                    "medications": database.export_data(),
                },
                ensure_ascii=False,
            ).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload_bytes)))
            self.end_headers()
            self.wfile.write(payload_bytes)

        def do_POST(self):
            if self.path != expected_path:
                self.send_response(403)
                self.end_headers()
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length).decode("utf-8")
                parsed = json.loads(raw)
                peer_meds = parsed.get("medications", []) if isinstance(parsed, dict) else parsed
                inv_date = parsed.get("inventory_date") if isinstance(parsed, dict) else None
                added, updated, kept = database.merge_data(peer_meds, inv_date)
                resp = json.dumps({"ok": True, "added": added, "updated": updated, "kept": kept}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
                if on_peer_sync is not None:
                    on_peer_sync(added, updated, kept)
            except Exception as ex:
                err = json.dumps({"ok": False, "error": str(ex)}).encode("utf-8")
                self.send_response(400)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(err)))
                self.end_headers()
                self.wfile.write(err)

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("0.0.0.0", 0), SyncHandler)
    port = server.server_address[1]
    ip = get_local_ip()
    url = f"http://{ip}:{port}/sync?t={token}"
    qr_png = make_qr_png_bytes(url)

    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    return server, url, qr_png


def fetch_sync_payload(url_or_json: str) -> tuple[list[dict], str]:
    """Fetch medications list and inventory_date from a sync URL or raw JSON."""
    text = (url_or_json or "").strip()
    if text.startswith("http://") or text.startswith("https://"):
        req = urllib.request.Request(text, headers={"User-Agent": "PharmaSave"})
        with urllib.request.urlopen(req, timeout=8) as resp:
            raw = resp.read().decode("utf-8")
    else:
        raw = text

    parsed = json.loads(raw)
    if isinstance(parsed, dict) and "medications" in parsed:
        return parsed["medications"], parsed.get("inventory_date") or datetime.now().strftime("%Y-%m-%d")
    if isinstance(parsed, list):
        return parsed, datetime.now().strftime("%Y-%m-%d")
    raise ValueError("Μη αναγνωρίσιμη μορφή δεδομένων συγχρονισμού.")


def push_sync_payload(url: str) -> dict:
    """Send this device's merged medications back to the host server for 2-way sync."""
    body = json.dumps(
        {
            "app": "PharmaSave",
            "inventory_date": datetime.now().strftime("%Y-%m-%d"),
            "medications": database.export_data(),
        },
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "PharmaSave"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=8) as resp:
        return json.loads(resp.read().decode("utf-8"))


def create_scan_bridge_socket() -> tuple[socket.socket, int]:
    """Bind a localhost TCP socket to receive the Android ZXing scan result."""
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    srv.settimeout(120.0)
    return srv, srv.getsockname()[1]


def wait_for_scan_result(srv: socket.socket) -> str:
    """Block in a worker thread until Android sends the scanned QR string."""
    try:
        conn, _ = srv.accept()
        with conn:
            data = conn.recv(8192).decode("utf-8", errors="replace").strip()
            return data
    except Exception:
        return ""
    finally:
        try:
            srv.close()
        except Exception:
            pass

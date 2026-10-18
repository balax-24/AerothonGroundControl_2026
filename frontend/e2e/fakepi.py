"""Fake Pi for browser tests: SSH banner on one port, /api/health on another."""
import http.server, socket, sys, threading
ssh_port, gcs_port = int(sys.argv[1]), int(sys.argv[2])
srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); srv.bind(("127.0.0.1", ssh_port)); srv.listen(8)
def ssh():
    while True:
        c, _ = srv.accept(); c.sendall(b"SSH-2.0-OpenSSH_9.2p1 Debian\r\n"); c.close()
threading.Thread(target=ssh, daemon=True).start()
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        b = b'{"ok": true, "version": "1.1.0", "mode": "LIVE", "role": "pi"}'
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("127.0.0.1", gcs_port), H).serve_forever()

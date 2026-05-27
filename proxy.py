#!/usr/bin/env python3
"""
Lumos Learning – Ticketing Portal Proxy Server
Runs on http://localhost:8000 and forwards /webservice.php
requests to https://llcrm.lumoslearning.com/webservice.php
SSL certificate verification is disabled for self-signed certs.
"""

from http.server import HTTPServer, BaseHTTPRequestHandler
import urllib.request
import urllib.error
import ssl
import os
import webbrowser
import threading

PORT       = 8000
HTML_FILE  = 'ticketing-portal.html'
VTIGER_URL = 'https://llcrm.lumoslearning.com'

# SSL context that skips certificate verification
# (needed because llcrm.lumoslearning.com uses a self-signed certificate)
SSL_CTX = ssl.create_default_context()
SSL_CTX.check_hostname = False
SSL_CTX.verify_mode    = ssl.CERT_NONE


class Handler(BaseHTTPRequestHandler):

    def _proxy(self, url, method='GET', body=None):
        headers = {
            'Content-Type': 'application/x-www-form-urlencoded',
            'User-Agent':   'LumosPortal/1.0',
        }
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, context=SSL_CTX, timeout=30) as resp:
                data = resp.read()
            self.send_response(200)
            self._cors()
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(data)
        except urllib.error.HTTPError as e:
            data = e.read()
            self.send_response(e.code)
            self._cors()
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(data)
        except Exception as e:
            msg = f'{{"success":false,"error":{{"message":"{str(e)}"}}}}'
            self.send_response(502)
            self._cors()
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(msg.encode())

    def _cors(self):
        self.send_header('Access-Control-Allow-Origin',  '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Content-Type')

    def _serve_html(self, filename):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), filename)
        if not os.path.exists(path):
            self.send_response(404)
            self.end_headers()
            self.wfile.write(b'File not found')
            return
        with open(path, 'rb') as f:
            content = f.read()
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        if self.path.startswith('/webservice.php'):
            self._proxy(VTIGER_URL + self.path)
        elif self.path == '/' or self.path == '/index.html':
            self._serve_html(HTML_FILE)
        elif self.path.endswith('.html'):
            self._serve_html(self.path.lstrip('/'))
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        if self.path.startswith('/webservice.php'):
            length = int(self.headers.get('Content-Length', 0))
            body   = self.rfile.read(length) if length else None
            self._proxy(VTIGER_URL + self.path, method='POST', body=body)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, fmt, *args):
        pass   # suppress request logs


if __name__ == '__main__':
    os.chdir(os.path.dirname(os.path.abspath(__file__)))

    server = HTTPServer(('localhost', PORT), Handler)
    url    = f'http://localhost:{PORT}/'

    print()
    print('╔══════════════════════════════════════════════╗')
    print('║   Lumos Learning – Ticketing Portal          ║')
    print('╠══════════════════════════════════════════════╣')
    print(f'║  ✅  Server running at {url:<23}║')
    print(f'║  🔗  Proxying  →  {VTIGER_URL:<27}║')
    print('║  🔓  SSL cert check disabled (self-signed)   ║')
    print('╠══════════════════════════════════════════════╣')
    print('║  Opening portal in your browser…             ║')
    print('║  Press  Ctrl + C  to stop the server.        ║')
    print('╚══════════════════════════════════════════════╝')
    print()

    threading.Timer(1.0, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\n✋  Server stopped. Goodbye!')

from http.server import BaseHTTPRequestHandler, HTTPServer
import json


class SlackReceiver(BaseHTTPRequestHandler):
    event = None

    def do_POST(self):
        if self.path != '/incoming':
            self.send_error(404)
            return
        length = int(self.headers['Content-Length'])
        SlackReceiver.event = json.loads(self.rfile.read(length))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'ok')

    def do_GET(self):
        if self.path != '/observed' or SlackReceiver.event is None:
            self.send_error(404)
            return
        content = json.dumps(SlackReceiver.event).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(content)))
        self.end_headers()
        self.wfile.write(content)


if __name__ == '__main__':
    HTTPServer(('0.0.0.0', 8080), SlackReceiver).serve_forever()

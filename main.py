import threading
import http.server
import socketserver
import webbrowser
from kivy.app import App
from kivy.uix.boxlayout import BoxLayout

PORT = 8080

def start_server():
    handler = http.server.SimpleHTTPRequestHandler
    with socketserver.TCPServer(("", PORT), handler) as httpd:
        httpd.serve_forever()

class ThanaMobileApp(App):
    def build(self):
        threading.Thread(target=start_server, daemon=True).start()
        webbrowser.open(f"http://localhost:{PORT}/index.html")
        return BoxLayout()

if __name__ == "__main__":
    ThanaMobileApp().run()

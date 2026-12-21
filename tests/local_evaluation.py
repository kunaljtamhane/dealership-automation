"""Run from the project root with python tests/local_evaluation.py."""
from contextlib import ExitStack
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import sys
from threading import Thread
from urllib.parse import parse_qs

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from test_submission import FORM, DETAIL, LISTINGS


def variants():
    yield FORM
    yield FORM.replace('id="vehicle"', '')
    yield FORM.replace("<button>Submit</button>", '<input type="submit" value="Send Message">')
    yield FORM.replace("</form>", '<input type="checkbox" name="consent"></form>')
    yield FORM.replace("<button>", '<label>ZIP Code<input name="zip_code" required></label><button>')
    yield FORM.replace("<button>", '<label>Preferred Method of Contact<select name="contact_method"><option>Phone</option><option>Email</option></select></label><button>')
    yield '<iframe src="/widget" width="600" height="500"></iframe>'
    yield """<button onclick="document.querySelector('dialog').showModal()">Check Availability</button>
        <dialog>""" + FORM + "</dialog>"
    yield FORM.replace('<button>', '<button type="submit">').replace("Submit", "Request a Quote")
    yield FORM.replace('<label>First Name<input required name="first_name"></label>\n<label>Last Name<input required name="last_name"></label>',
                       '<label>Full Name<input required name="full_name"></label>')


class Store(BaseHTTPRequestHandler):
    def reply(self, body, status=200):
        self.send_response(status)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        if self.path == "/":
            self.reply('<h1>Local Motors</h1><nav><a href="/showroom/">Shop New Vehicles</a></nav>')
        elif self.path == "/showroom/":
            self.reply(LISTINGS)
        elif self.path.startswith("/inventory/new-"):
            self.reply(DETAIL.replace(FORM, self.server.form))
        elif self.path == "/widget":
            self.reply(FORM)
        else:
            self.reply("missing", 404)

    def do_POST(self):
        data = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        self.server.posts.append(data)
        name = data.get("full_name", [" ".join(data.get("first_name", []) + data.get("last_name", []))])
        if (self.path != "/receive" or name != ["Test Lead"]
                or data.get("email") != ["test.lead@example.com"]
                or data.get("phone") != ["3125550142"] or "consent" in data
                or data.get("zip_code", ["60540"]) != ["60540"]
                or data.get("contact_method", ["Email"]) != ["Email"]):
            self.reply("Invalid request", 422)
        else:
            self.reply("<h1>Thank you for your inquiry!</h1>")

    def log_message(self, *args):
        pass


def main():
    with ExitStack() as cleanup:
        servers = []
        for form in variants():
            server = cleanup.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), Store))
            server.form, server.posts = form, []
            Thread(target=server.serve_forever, daemon=True).start()
            servers.append(server)
        urls = [f"http://127.0.0.1:{s.server_port}/" for s in servers]
        run = subprocess.run(
            [sys.executable, "evaluate_sites.py", "--submit", "--headless", *urls],
            cwd=ROOT, stdout=subprocess.PIPE, text=True,
        )
        print(run.stdout, end="")
        report_path = next((line.removeprefix("Report: ") for line in run.stdout.splitlines()
                            if line.startswith("Report: ")), None)
        if not report_path:
            return 1
        report = json.loads(Path(report_path).read_text())
        # The public batch accepts 7/10. Every local fixture must confirm exactly once.
        expected = [(url, "CONFIRMED") for url in urls]
        actual = [(row["homepage"], row["status"]) for row in report["results"]]
        counts = [len(s.posts) for s in servers]
        print("Local POST counts", counts)
        return int(run.returncode != 0 or actual != expected or counts != [1] * 10)


if __name__ == "__main__":
    sys.exit(main())

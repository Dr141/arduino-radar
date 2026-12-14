#!/usr/bin/env python3
"""
RADAR MILITAR SONAR 180° — Servidor Web em Tempo Real + Modo Terminal (Zero dependencias!)

Recursos:
  - Conecta e reconecta automaticamente ao Arduino Uno (/dev/ttyACM* ou /dev/ttyUSB*) a 115200 baud.
  - Serve a interface tatica HTML5 Canvas em http://localhost:8765 com stream SSE a ~35 FPS.
  - Envia comandos ao vivo do navegador para o Arduino (Trava de Mira ao clicar, Setor, Velocidade, Alerta).
  - Tambem possui modo Radar no Terminal (--cli) e verificacao rapida (--check).
"""

import argparse
import curses
import glob
import json
import math
import os
import queue
import select
import sys
import termios
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

WEB_DIR = Path(__file__).resolve().parent / "web"


def autodetect_port() -> str | None:
    ports = sorted(glob.glob("/dev/ttyACM*") + glob.glob("/dev/ttyUSB*"))
    return ports[0] if ports else None


def open_serial(port: str) -> int:
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    attrs = termios.tcgetattr(fd)
    attrs[0] = 0
    attrs[1] = 0
    attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
    attrs[3] = 0
    attrs[4] = termios.B115200
    attrs[5] = termios.B115200
    attrs[6][termios.VMIN] = 0
    attrs[6][termios.VTIME] = 0
    termios.tcsetattr(fd, termios.TCSANOW, attrs)
    termios.tcflush(fd, termios.TCIOFLUSH)
    return fd


class RadarBridge:
    """Gerencia a comunicacao serial bidirecional com reconexao automatica e broadcast SSE."""

    def __init__(self, preferred_port: str | None = None) -> None:
        self.preferred_port = preferred_port
        self.fd: int | None = None
        self.active_port: str = ""
        self.lock = threading.Lock()
        self.running = True
        self.clients: list[queue.Queue[str]] = []

        self.state = {
            "connected": False,
            "port": "",
            "angle": 90,
            "dist": -1.0,
            "min": 10,
            "max": 170,
            "dir": 1,
            "mode": "AUTO",
            "alert": 35,
            "speed": 28,
            "ts": 0.0,
        }

    def start(self) -> None:
        threading.Thread(target=self._serial_loop, daemon=True).start()

    def subscribe(self) -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue(maxsize=40)
        with self.lock:
            self.clients.append(q)
            q.put_nowait(json.dumps(self.state))
        return q

    def unsubscribe(self, q: queue.Queue[str]) -> None:
        with self.lock:
            if q in self.clients:
                self.clients.remove(q)

    def _broadcast(self) -> None:
        payload = json.dumps(self.state)
        with self.lock:
            for q in list(self.clients):
                try:
                    q.put_nowait(payload)
                except queue.Full:
                    try:
                        q.get_nowait()
                        q.put_nowait(payload)
                    except queue.Empty:
                        pass

    def send_command(self, cmd: str) -> bool:
        cmd = cmd.strip()
        if not cmd:
            return False
        with self.lock:
            if self.fd is None:
                return False
            try:
                os.write(self.fd, (cmd + "\n").encode("ascii", errors="ignore"))
                return True
            except OSError:
                return False

    def _parse_line(self, line: str) -> None:
        line = line.strip()
        if not line.startswith("@RADAR "):
            return
        kv = {}
        for part in line[7:].split():
            if "=" in part:
                k, v = part.split("=", 1)
                kv[k] = v
        try:
            self.state.update({
                "connected": True,
                "port": self.active_port,
                "angle": int(kv.get("angle", self.state["angle"])),
                "dist": float(kv.get("dist", self.state["dist"])),
                "min": int(kv.get("min", self.state["min"])),
                "max": int(kv.get("max", self.state["max"])),
                "dir": int(kv.get("dir", self.state["dir"])),
                "mode": kv.get("mode", self.state["mode"]),
                "alert": int(kv.get("alert", self.state["alert"])),
                "speed": int(kv.get("speed", self.state["speed"])),
                "ts": time.time(),
            })
            self._broadcast()
        except ValueError:
            pass

    def _serial_loop(self) -> None:
        buf = b""
        while self.running:
            if self.fd is None:
                port = (
                    self.preferred_port
                    if (self.preferred_port and os.path.exists(self.preferred_port))
                    else autodetect_port()
                )
                if not port or not os.path.exists(port):
                    if self.state["connected"]:
                        self.state["connected"] = False
                        self._broadcast()
                    time.sleep(0.8)
                    continue
                try:
                    self.fd = open_serial(port)
                    self.active_port = port
                    buf = b""
                except OSError:
                    time.sleep(1.0)
                    continue

            try:
                r, _, _ = select.select([self.fd], [], [], 0.25)
                if r:
                    chunk = os.read(self.fd, 1024)
                    if not chunk:
                        raise OSError("EOF")
                    buf += chunk
                    while b"\n" in buf:
                        raw, buf = buf.split(b"\n", 1)
                        self._parse_line(raw.decode("utf-8", errors="ignore"))
            except OSError:
                with self.lock:
                    if self.fd is not None:
                        try:
                            os.close(self.fd)
                        except OSError:
                            pass
                        self.fd = None
                self.state["connected"] = False
                self._broadcast()
                time.sleep(0.8)


def make_handler(bridge: RadarBridge):
    class RadarHTTPHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args) -> None:
            return  # Mantem o terminal limpo

        def do_GET(self) -> None:
            if self.path in ("/", "/index.html"):
                html = (WEB_DIR / "index.html").read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)
                return

            if self.path == "/api/stream":
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()

                q = bridge.subscribe()
                try:
                    while True:
                        try:
                            data = q.get(timeout=2.0)
                            self.wfile.write(f"data: {data}\n\n".encode("utf-8"))
                            self.wfile.flush()
                        except queue.Empty:
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    bridge.unsubscribe(q)
                return

            self.send_error(HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            if self.path == "/api/cmd":
                length = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(length)
                try:
                    payload = json.loads(body.decode("utf-8"))
                    ok = bridge.send_command(str(payload.get("cmd", "")))
                except Exception:
                    ok = False
                resp = json.dumps({"ok": ok}).encode("utf-8")
                self.send_response(HTTPStatus.OK)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)
                return

            self.send_error(HTTPStatus.NOT_FOUND)

    return RadarHTTPHandler


def run_cli_radar(stdscr: curses.window, bridge: RadarBridge) -> None:
    """Radar Sonar semicircular no proprio terminal!"""
    curses.curs_set(0)
    stdscr.nodelay(True)
    if curses.has_colors():
        curses.start_color()
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_GREEN, -1)
        curses.init_pair(2, curses.COLOR_RED, -1)
        curses.init_pair(3, curses.COLOR_YELLOW, -1)

    c_green = curses.color_pair(1) | curses.A_BOLD
    c_red = curses.color_pair(2) | curses.A_BOLD
    c_yellow = curses.color_pair(3) | curses.A_BOLD

    echoes: dict[int, tuple[float, float]] = {}
    max_range = 100.0

    while True:
        key = stdscr.getch()
        if key in (ord("q"), ord("Q"), 27):
            break
        elif key == ord(" "):
            bridge.send_command("PAUSE" if bridge.state["mode"] == "AUTO" else "AUTO")
        elif key in (ord("+"), ord("=")):
            max_range = max(40.0, max_range - 20.0)
        elif key == ord("-"):
            max_range = min(300.0, max_range + 20.0)

        st = dict(bridge.state)
        now = time.time()
        if st["connected"] and st["dist"] > 0:
            echoes[st["angle"]] = (st["dist"], now)

        stdscr.erase()
        h, w = stdscr.getmaxyx()
        cx = w // 2
        cy = h - 4
        ry = max(6, cy - 3)
        rx = min(cx - 4, ry * 2)

        title = f" SONAR TATICO 180° [Porta: {st['port'] or 'aguardando'}] | Alcance: {int(max_range)}cm (+/-) | Espaco: Trava | Q: Sair "
        try:
            stdscr.addstr(0, max(0, (w - len(title)) // 2), title[: w - 1], c_green)
        except curses.error:
            pass

        # Arco externo
        for deg in range(0, 181, 2):
            rad = math.radians(deg)
            px = int(round(cx + rx * math.cos(rad)))
            py = int(round(cy - ry * math.sin(rad)))
            if 1 <= py < h - 1 and 0 <= px < w - 1:
                try:
                    stdscr.addstr(py, px, "·", curses.A_DIM)
                except curses.error:
                    pass

        # Feixe atual
        brad = math.radians(st["angle"])
        for step in range(1, ry + 1):
            frac = step / ry
            bx = int(round(cx + rx * frac * math.cos(brad)))
            by = int(round(cy - ry * frac * math.sin(brad)))
            if 1 <= by < h - 1 and 0 <= bx < w - 1:
                try:
                    stdscr.addstr(by, bx, "/", c_yellow if st["mode"] == "LOCK" else c_green)
                except curses.error:
                    pass

        # Alvos
        for deg, (dist, ts) in list(echoes.items()):
            if now - ts > 4.0:
                del echoes[deg]
                continue
            if dist > max_range:
                continue
            frac = dist / max_range
            rad = math.radians(deg)
            tx = int(round(cx + rx * frac * math.cos(rad)))
            ty = int(round(cy - ry * frac * math.sin(rad)))
            if 1 <= ty < h - 1 and 0 <= tx < w - 1:
                try:
                    stdscr.addstr(ty, tx, "█", c_red if dist <= st["alert"] else c_green)
                except curses.error:
                    pass

        dist_txt = f"{st['dist']:.1f} cm" if st["dist"] > 0 else "LIVRE"
        hud = f"Angulo: {st['angle']:03d}°  |  Distancia: {dist_txt}  |  Modo: {st['mode']}"
        col = c_red if (0 < st["dist"] <= st["alert"]) else c_yellow
        try:
            stdscr.addstr(h - 2, max(0, (w - len(hud)) // 2), hud[: w - 1], col)
        except curses.error:
            pass

        stdscr.refresh()
        time.sleep(0.03)


def run_check(bridge: RadarBridge, timeout_s: float = 3.5) -> int:
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        if bridge.state["connected"] and bridge.state["ts"] > 0:
            st = bridge.state
            print(
                f"OK: Radar conectado em {st['port']} | angulo={st['angle']}° "
                f"dist={st['dist']}cm modo={st['mode']} alerta={st['alert']}cm"
            )
            return 0
        time.sleep(0.1)
    print("ERRO: Sem telemetria @RADAR recebida do Arduino.", file=sys.stderr)
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Interface Sonar Militar 180° para Arduino Radar")
    parser.add_argument("-p", "--port", help="Porta serial (ex: /dev/ttyACM0)")
    parser.add_argument("--host", default="127.0.0.1", help="Host HTTP local (padrao: 127.0.0.1)")
    parser.add_argument("--http-port", type=int, default=8765, help="Porta HTTP (padrao: 8765)")
    parser.add_argument("--no-browser", action="store_true", help="Nao abre o navegador automaticamente")
    parser.add_argument("--cli", action="store_true", help="Roda o radar semicircular direto no terminal")
    parser.add_argument("--check", action="store_true", help="Testa recebimento de telemetria e sai")
    args = parser.parse_args()

    bridge = RadarBridge(args.port)
    bridge.start()

    if args.check:
        return run_check(bridge)

    if args.cli:
        curses.wrapper(run_cli_radar, bridge)
        return 0

    server = ThreadingHTTPServer((args.host, args.http_port), make_handler(bridge))
    url = f"http://{args.host}:{args.http_port}"
    print(f"⌖ SONAR TÁTICO 180° ativo em: {url}")
    print("  (Pressione Ctrl+C para encerrar)")

    if not args.no_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nEncerrando Sonar Tático...")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

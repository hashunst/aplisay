#!/usr/bin/env python3
"""
WebSocket tunnel relay: bridges a LiveKit worker (on the Docker host, which has
no LAN routing) to the STT shim running on jefbox (192.168.1.110:8103).

  worker  --ws-->  0.0.0.0:8106 (this relay, Windows host)  --ws-->  192.168.1.110:8103 (jefbox STT shim)

Frames are piped bidirectionally; the relay does not inspect payloads. Stdlib only.

Run: python stt-relay.py   (env: RELAY_PORT, STT_SHIM_HOST, STT_SHIM_PORT)
"""
import base64
import hashlib
import socket
import struct
import threading

LISTEN_HOST = "0.0.0.0"
LISTEN_PORT = int(__import__("os").environ.get("STT_RELAY_PORT", "8106"))
UP_HOST = __import__("os").environ.get("STT_SHIM_HOST", "192.168.1.110")
UP_PORT = int(__import__("os").environ.get("STT_SHIM_PORT", "8103"))
GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def log(msg):
    print(f"[stt-relay {__import__('time').strftime('%H:%M:%S')}] {msg}", flush=True)


def recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        c = sock.recv(n - len(buf))
        if not c:
            raise ConnectionError("closed")
        buf += c
    return buf


def send_frame(sock, opcode, payload):
    # first byte = FIN (0x80) | opcode; server-to-client frames are unmasked
    if len(payload) < 126:
        hdr = bytes([0x80 | opcode, len(payload)])
    elif len(payload) < 65536:
        hdr = bytes([0x80 | opcode, 126]) + struct.pack(">H", len(payload))
    else:
        hdr = bytes([0x80 | opcode, 127]) + struct.pack(">Q", len(payload))
    sock.sendall(hdr + payload)


def read_frame(sock, mask_required):
    b0, b1 = recv_exact(sock, 2)
    if not (b0 & 0x80):
        raise ConnectionError("non-final")
    opcode = b0 & 0x0F
    masked = bool(b1 & 0x80)
    ln = b1 & 0x7F
    if ln == 126:
        ln = struct.unpack(">H", recv_exact(sock, 2))[0]
    elif ln == 127:
        ln = struct.unpack(">Q", recv_exact(sock, 8))[0]
    mask = recv_exact(sock, 4) if masked else b""
    payload = recv_exact(sock, ln) if ln else b""
    if masked:
        payload = bytes(c ^ mask[i % 4] for i, c in enumerate(payload))
    return opcode, payload


def send_frame_masked(sock, opcode, payload):
    mask = __import__("os").urandom(4)
    if len(payload) < 126:
        hdr = bytes([0x80 | opcode, 0x80 | len(payload)])
    elif len(payload) < 65536:
        hdr = bytes([0x80 | opcode, 0x80 | 126]) + struct.pack(">H", len(payload))
    else:
        hdr = bytes([0x80 | opcode, 0x80 | 127]) + struct.pack(">Q", len(payload))
    hdr += mask
    sock.sendall(hdr + bytes(c ^ mask[i % 4] for i, c in enumerate(payload)))


def ws_handshake_server(sock):
    data = b""
    while b"\r\n\r\n" not in data:
        c = sock.recv(4096)
        if not c:
            return None
        data += c
        if len(data) > 65536:
            return None
    head = data.split(b"\r\n\r\n", 1)[0].decode(errors="replace")
    lines = head.split("\r\n")
    path = lines[0].split(" ")[1] if len(lines[0].split(" ")) > 1 else ""
    key = ""
    for line in lines[1:]:
        if line.lower().startswith("sec-websocket-key:"):
            key = line.split(":", 1)[1].strip()
    accept = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
    resp = ("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept}\r\n\r\n").encode()
    sock.sendall(resp)
    return path


def ws_handshake_client(sock, path):
    key = base64.b64encode(__import__("os").urandom(16)).decode()
    req = (f"GET {path} HTTP/1.1\r\nHost: {UP_HOST}:{UP_PORT}\r\nUpgrade: websocket\r\n"
           f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n\r\n").encode()
    sock.sendall(req)
    resp = b""
    while b"\r\n\r\n" not in resp:
        c = sock.recv(4096)
        if not c:
            raise ConnectionError("no handshake")
        resp += c
    if b" 101" not in resp.split(b"\r\n")[0]:
        raise ConnectionError("bad handshake status")
    return True


def pump(src, dst, mask, stop, tag):
    """Copy frames from src to dst until EOF/close or stop is set."""
    try:
        while not stop.is_set():
            opcode, payload = read_frame(src, mask)
            if __import__("os").environ.get("RELAY_DEBUG"):
                print(f"  [{tag}] op={opcode} len={len(payload)}", flush=True)
            if opcode == 0x8:  # close
                break
            if opcode in (0x1, 0x2):  # text / binary
                if mask:
                    send_frame_masked(dst, opcode, payload)
                else:
                    send_frame(dst, opcode, payload)
            # ignore ping/pong/continuation (relay doesn't use them)
    except (ConnectionError, OSError):
        pass
    except (ConnectionError, OSError):
        pass
    finally:
        try:
            send_frame(dst, 0x8, b"")
        except Exception:
            pass


def handle_client(sock, addr):
    path = ws_handshake_server(sock)
    if path is None:
        sock.close()
        return
    log(f"client {addr} {path} -> upstream {UP_HOST}:{UP_PORT}")
    try:
        up = socket.create_connection((UP_HOST, UP_PORT), timeout=10)
        up.settimeout(None)  # connect timeout must not become the recv timeout
    except Exception as e:
        log(f"upstream connect failed: {e!r}")
        try:
            send_frame(sock, 0x8, b"")
        except Exception:
            pass
        sock.close()
        return
    try:
        ws_handshake_client(up, path)
    except Exception as e:
        log(f"upstream handshake failed: {e!r}")
        up.close()
        try:
            send_frame(sock, 0x8, b"")
        except Exception:
            pass
        sock.close()
        return
    stop = threading.Event()
    t1 = threading.Thread(target=pump, args=(sock, up, True, stop, "client->up"), daemon=True)
    t2 = threading.Thread(target=pump, args=(up, sock, False, stop, "up->client"), daemon=True)
    t1.start(); t2.start()
    t1.join(); t2.join()
    stop.set()
    try:
        sock.close(); up.close()
    except Exception:
        pass
    log(f"connection {addr} closed")


def main():
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((LISTEN_HOST, LISTEN_PORT))
    srv.listen(16)
    log(f"listening on {LISTEN_HOST}:{LISTEN_PORT} -> {UP_HOST}:{UP_PORT}")
    while True:
        conn, addr = srv.accept()
        threading.Thread(target=handle_client, args=(conn, addr), daemon=True).start()


if __name__ == "__main__":
    main()

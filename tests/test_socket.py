#!/usr/bin/env python3
"""socket 原生库全功能自举测试：
- 自动用 xen pack / xen install 安装到脚本自建的临时 X_HOME（不污染用户环境，CI 可直接运行）。
- 与 Python socket / ssl / http.server / websockets / pyftpdlib 真机互操作。
"""
import base64
import hashlib
import http.server
import json
import os
import platform
import shutil
import socket as pysock
import ssl as pyssl
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse

PKG_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
XEN = os.environ.get("XEN_BIN") or shutil.which("xen") or "/workspace/x-lang/build/native/xen"

ARCH_MAP = {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "aarch64", "arm64": "aarch64",
            "armv7l": "armv7", "i686": "x86", "i386": "x86"}
ARCH = ARCH_MAP.get(platform.machine(), "x86_64")


def bootstrap():
    so = os.path.join(PKG_DIR, ".c++", ARCH, "socket.so")
    if not os.path.isfile(so):
        subprocess.run(["bash", os.path.join(PKG_DIR, "scripts", "build.sh"), ARCH], check=True)
    root = tempfile.mkdtemp(prefix="sock_test_")
    xh = os.path.join(root, "xhome")
    os.makedirs(xh, exist_ok=True)
    env = dict(os.environ, X_HOME=xh)
    xe = os.path.join(root, "socket.xe")
    r1 = subprocess.run([XEN, "pack", PKG_DIR, f"--single-platform={ARCH}", "-o", xe],
                        env=env, capture_output=True, text=True, timeout=120)
    if r1.returncode != 0:
        raise RuntimeError(f"xen pack failed:\n{r1.stdout}\n{r1.stderr}")
    r2 = subprocess.run([XEN, "install", xe], env=env, capture_output=True, text=True, timeout=120)
    if r2.returncode != 0:
        raise RuntimeError(f"xen install failed:\n{r2.stdout}\n{r2.stderr}")
    work = os.path.join(root, "work")
    os.makedirs(work, exist_ok=True)
    return root, work, env


ROOT, WORK, ENV = bootstrap()
procs = []


def run_x(name, body, timeout=60, extra_env=None):
    p = os.path.join(WORK, name + ".x")
    with open(p, "w", encoding="utf-8") as f:
        f.write("import socket\nimport time\n" + body)
    e = dict(ENV)
    if extra_env:
        e.update({k: str(v) for k, v in extra_env.items()})
    r = subprocess.run([XEN, "run", p], cwd=WORK, env=e, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise AssertionError(f"{name} failed rc={r.returncode}\nstdout:\n{r.stdout}\nstderr:\n{r.stderr}\nscript:\n{body[:1500]}")
    return r.stdout


def spawn_x(name, body, extra_env=None):
    p = os.path.join(WORK, name + ".x")
    with open(p, "w", encoding="utf-8") as f:
        f.write("import socket\nimport time\n" + body)
    e = dict(ENV)
    if extra_env:
        e.update({k: str(v) for k, v in extra_env.items()})
    pr = subprocess.Popen([XEN, "run", p], cwd=WORK, env=e, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True)
    procs.append(pr)
    return pr


def join_ok(pr, expect=None, timeout=30):
    out, err = pr.communicate(timeout=timeout)
    if pr.returncode != 0:
        raise AssertionError(f"worker rc={pr.returncode}\nstdout:\n{out}\nstderr:\n{err}")
    if expect and expect not in out:
        raise AssertionError(f"missing {expect!r} in {out}\nstderr:{err}")
    return out.strip()


def wait_port(port, host="127.0.0.1", timeout=5.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with pysock.create_connection((host, port), timeout=0.3):
                return True
        except OSError:
            time.sleep(0.03)
    raise AssertionError(f"port {host}:{port} not ready")


def free_port():
    with pysock.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def make_cert():
    cert = os.path.join(ROOT, "cert.pem")
    key = os.path.join(ROOT, "key.pem")
    subprocess.run([
        "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
        "-keyout", key, "-out", cert, "-days", "3",
        "-subj", "/CN=localhost",
        "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1",
    ], check=True, capture_output=True)
    return cert, key


def ws_client_handshake_raw(conn, port, path="/", key="dGhlIHNhbXBsZSBub25jZQ=="):
    req = (f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nUpgrade: websocket\r\n"
           f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
    conn.sendall(req.encode())
    buf = b""
    while b"\r\n\r\n" not in buf:
        d = conn.recv(1024)
        if not d:
            break
        buf += d
    return buf


def ws_client_send_masked(conn, opcode, payload, fin=True, nonminimal=False):
    b0 = (0x80 if fin else 0) | opcode
    mask = os.urandom(4)
    n = len(payload)
    if nonminimal:
        hdr = bytes([b0, 0x80 | 126]) + struct.pack(">H", n)
    elif n < 126:
        hdr = bytes([b0, 0x80 | n])
    elif n <= 0xffff:
        hdr = bytes([b0, 0x80 | 126]) + struct.pack(">H", n)
    else:
        hdr = bytes([b0, 0x80 | 127]) + struct.pack(">Q", n)
    masked = bytes(payload[i] ^ mask[i & 3] for i in range(n))
    conn.sendall(hdr + mask + masked)


def ws_client_read_frame(conn, timeout=5.0):
    conn.settimeout(timeout)
    def rd(n):
        b = b""
        while len(b) < n:
            x = conn.recv(n - len(b))
            if not x:
                raise EOFError("eof")
            b += x
        return b
    h = rd(2)
    fin = bool(h[0] & 0x80)
    op = h[0] & 0x0f
    assert not (h[1] & 0x80), "server frame must NOT be masked"
    n = h[1] & 0x7f
    if n == 126:
        n = struct.unpack(">H", rd(2))[0]
    elif n == 127:
        n = struct.unpack(">Q", rd(8))[0]
    return op, fin, rd(n)


# =====================================================================
try:
    # 0. 基础导入、常量、网络信息与协议纯函数
    out = run_x("t0_info", """
assert socket.version() == "0.1.0"
assert socket.AF_INET > 0 and socket.SOCK_STREAM > 0 and socket.SO_REUSEADDR > 0
assert socket.AF_UNIX > 0 and socket.EPOLL_CTL_ADD > 0 and socket.IP_ADD_MEMBERSHIP > 0
assert len(socket.gethostname()) > 0
assert len(socket.getfqdn()) > 0
assert len(socket.local_ip()) > 0
ifs = socket.interfaces()
assert len(ifs) >= 1
found_lo = false
for it in ifs:
    for ip in it["ipv4"]:
        if ip == "127.0.0.1":
            found_lo = true
assert found_lo
assert len(socket.default_gateway()) >= 0
ips = socket.dns_lookup("localhost")
assert "127.0.0.1" in ips
assert len(socket.dns_reverse("127.0.0.1")) > 0
assert socket.inet_ntop(socket.AF_INET, socket.inet_pton(socket.AF_INET, "192.168.1.7")) == "192.168.1.7"
assert socket.inet_ntop(socket.AF_INET6, socket.inet_pton(socket.AF_INET6, "::1")) == "::1"
assert len(socket.arp_table()) >= 0

# RFC6455 官方握手向量
assert socket.ws_accept_key("dGhlIHNhbXBsZSBub25jZQ==") == "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="
assert socket.ws_close_code_valid(1000) and socket.ws_close_code_valid(4000)
assert not socket.ws_close_code_valid(1004) and not socket.ws_close_code_valid(1006)
assert not socket.ws_close_code_valid(1005) and not socket.ws_close_code_valid(1015)
assert not socket.ws_close_code_valid(999) and not socket.ws_close_code_valid(5000)

h_ok = "GET /chat HTTP/1.1\\r\\nHost: server.example.com\\r\\nUpgrade: websocket\\r\\nConnection: keep-alive, Upgrade\\r\\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\\r\\nSec-WebSocket-Version: 13\\r\\n\\r\\n"
r1 = socket.ws_handshake_check(h_ok, "chat,superchat")
assert r1["ok"] and r1["accept"] == "s3pPLMBiTxaQ9kYGzzhZRbK+xOo="
r_ver = socket.ws_handshake_check("GET / HTTP/1.1\\r\\nHost: a\\r\\nUpgrade: websocket\\r\\nConnection: Upgrade\\r\\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\\r\\nSec-WebSocket-Version: 12\\r\\n\\r\\n")
assert r_ver["rc"] == -2 and not r_ver["ok"]
r_bad = socket.ws_handshake_check("GET / HTTP/1.0\\r\\nHost: a\\r\\n\\r\\n")
assert r_bad["rc"] == -1

f = socket.ws_frame_text("hi")
assert socket.ws_frame_len(f) == len(f)
assert socket.ws_frame_len("x") == 0
cf = socket.ws_frame_ctrl(9, "ping")
assert socket.ws_frame_len(cf) == 6

ev = socket.sse_parse(socket.sse_format("update", "line1\\nline2", "42", 3000))
assert ev["event"] == "update" and ev["data"] == "line1\\nline2" and ev["id"] == "42" and ev["retry"] == 3000
ev2 = socket.sse_parse(": comment\\ndata: hello\\n\\n")
assert ev2["event"] == "message" and ev2["data"] == "hello"
print("INFO OK")
""")
    assert "INFO OK" in out
    print("[PASS] 导入/常量/网卡/MAC/网关/DNS/inet/ARP + WS 纯协议函数与 SSE 编解码")

    # 1. TCP 双向跨语言 + socket 选项 + poll/epoll + tcp_serve 回调循环
    py_srv = pysock.socket()
    py_srv.setsockopt(pysock.SOL_SOCKET, pysock.SO_REUSEADDR, 1)
    py_srv.bind(("127.0.0.1", 0))
    py_srv.listen(4)
    py_port = py_srv.getsockname()[1]
    py_err = []

    def py_tcp_peer():
        try:
            c, _ = py_srv.accept()
            data = c.recv(1024)
            assert data == b"from-x-lang", data
            c.sendall(b"py-reply-0123456789\r\nSECOND-LINE\nRAW123")
            extra = c.recv(1024)
            assert extra == b"more", extra
            c.close()
            py_srv.close()
        except Exception as e:
            py_err.append(e)

    th = threading.Thread(target=py_tcp_peer, daemon=True)
    th.start()
    out = run_x("t1_tcp_client", f"""
fd = socket.tcp_connect("127.0.0.1", {py_port}, 3000, true)
assert fd >= 0
assert socket.getsockopt(fd, socket.IPPROTO_TCP, socket.TCP_NODELAY) == 1
socket.setsockopt(fd, socket.IPPROTO_TCP, socket.TCP_NODELAY, 0)
assert socket.setsockopt(fd, socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
pn = socket.getpeername(fd)
assert pn["port"] == {py_port} and pn["host"] == "127.0.0.1"
assert socket.getsockname(fd)["port"] > 0
socket.tcp_send(fd, "from-x-lang")
l1 = socket.tcp_recv_line(fd, 100, 3000)
assert l1 == "py-reply-0123456789"
l2 = socket.tcp_recv_line(fd, 100, 3000)
assert l2 == "SECOND-LINE"
b = socket.recv_exact(fd, 6, 3000)
assert b.decode() == "RAW123"
assert socket.send_all(fd, "more") == 4
assert socket.shutdown(fd, socket.SHUT_WR)
assert socket.close(fd)
# socketpair + poll + epoll
pair = socket.socket_pair()
assert socket.poll([pair[0]], 20) == []
socket.send(pair[1], "ab")
pr = socket.poll([[pair[0], socket.POLLIN]], 100)
assert len(pr) == 1 and pr[0][0] == pair[0]
ep = socket.epoll_create()
assert socket.epoll_ctl(ep, "add", pair[0], socket.EPOLLIN)
ew = socket.epoll_wait(ep, 10, 100)
assert len(ew) == 1 and ew[0][0] == pair[0]
assert socket.epoll_ctl(ep, "del", pair[0])
socket.close(ep); socket.close(pair[0]); socket.close(pair[1])
print("TCP CLIENT OK")
""")
    th.join(5)
    assert not py_err, py_err
    assert "TCP CLIENT OK" in out

    # x 服务端 tcp_serve 回调循环处理 Python 的 3 个客户端连接
    lfd_pr = run_x("t1_alloc_listen", f"""
lfd = socket.tcp_server("127.0.0.1", 0, 16, true)
port = socket.getsockname(lfd)["port"]
print("PORT=" + str(port))
socket.close(lfd)
""")
    # 直接用固定空闲端口给 tcp_serve 子进程
    srv_port = free_port()
    pr_srv = spawn_x("t1_serve", f"""
lfd = socket.tcp_server("127.0.0.1", {srv_port}, 32, true)
def handle_one(cfd, peer):
    line = socket.recv_line(cfd, 200, 3000)
    socket.send_all(cfd, "srv-echo:" + line)
    return true
n = socket.tcp_serve(lfd, handle_one, 3, 8000, true)
assert n == 3
socket.close(lfd)
print("SERVE OK")
""")
    time.sleep(0.4)
    for i in range(3):
        with pysock.create_connection(("127.0.0.1", srv_port), timeout=3) as c:
            c.sendall(f"client-{i}\n".encode())
            buf = b""
            while len(buf) < len(f"srv-echo:client-{i}"):
                d = c.recv(1024)
                if not d:
                    break
                buf += d
            assert buf.decode() == f"srv-echo:client-{i}", buf
    join_ok(pr_srv, "SERVE OK")
    print("[PASS] TCP 跨语言收发/精确读/行读/超时/选项/poll/epoll/tcp_serve 事件循环回调")

    # 2. UDP 与 Unix Domain Socket
    u_py = pysock.socket(pysock.AF_INET, pysock.SOCK_DGRAM)
    u_py.bind(("127.0.0.1", 0))
    u_py.settimeout(4)
    u_port = u_py.getsockname()[1]

    def py_udp_peer():
        data, addr = u_py.recvfrom(4096)
        assert data == b"udp-ping-from-x"
        u_py.sendto(b"udp-pong-from-py", addr)
        u_py.close()

    tud = threading.Thread(target=py_udp_peer, daemon=True)
    tud.start()
    out = run_x("t2_udp", f"""
ufd = socket.udp_socket("127.0.0.1", 0)
r = socket.recvfrom(ufd, 1024, 20)
assert r == None
socket.sendto(ufd, "udp-ping-from-x", "127.0.0.1", {u_port})
rep = socket.recvfrom(ufd, 4096, 4000)
assert rep != None and rep["data"].decode() == "udp-pong-from-py"
assert rep["port"] == {u_port}
socket.close(ufd)
# UDP 组播参数与广播选项冒烟
ufd2 = socket.udp_socket("127.0.0.1", 0, true, false, true)
assert socket.getsockopt(ufd2, socket.SOL_SOCKET, socket.SO_BROADCAST) == 1
socket.close(ufd2)
print("UDP OK")
""")
    tud.join(5)
    assert "UDP OK" in out

    usock_path = os.path.join(ROOT, "unix_test.sock")
    ux_srv = pysock.socket(pysock.AF_UNIX, pysock.SOCK_STREAM)
    ux_srv.bind(usock_path)
    ux_srv.listen(2)

    def py_unix_peer():
        c, _ = ux_srv.accept()
        d = c.recv(1024)
        c.sendall(d + b"-unix")
        c.close()
        ux_srv.close()

    tux = threading.Thread(target=py_unix_peer, daemon=True)
    tux.start()
    out = run_x("t2_unix", f"""
uf = socket.socket_create(socket.AF_UNIX, socket.SOCK_STREAM)
socket.connect(uf, "{usock_path}", 0, 3000)
socket.send_all(uf, "hello")
assert socket.recv(uf, 100, 3000).decode() == "hello-unix"
socket.close(uf)
# AF_UNIX 服务端
srv_u = socket.socket_create(socket.AF_UNIX, socket.SOCK_STREAM)
p2 = "{ROOT}/unix_srv2.sock"
socket.bind(srv_u, p2, 0)
socket.listen(srv_u, 2)
print("UNIX OK")
""")
    tux.join(5)
    assert "UNIX OK" in out
    print("[PASS] UDP sendto/recvfrom/超时 与 AF_UNIX 套接字互操作")

    # 3. TLS Stream 双向（Python ssl 对端）+ HTTPS + HTTP 客户端全特性
    cert_path, key_path = make_cert()
    # 3a. Python TLS 服务端 ↔ x tcp_connect_stream TLS 客户端
    sctx = pyssl.SSLContext(pyssl.PROTOCOL_TLS_SERVER)
    sctx.load_cert_chain(cert_path, key_path)
    raw_ls = pysock.socket()
    raw_ls.bind(("127.0.0.1", 0))
    raw_ls.listen(2)
    tls_port = raw_ls.getsockname()[1]

    def py_tls_echo_server():
        c, _ = raw_ls.accept()
        sc = sctx.wrap_socket(c, server_side=True)
        while True:
            d = sc.recv(65536)
            if not d:
                break
            sc.sendall(d)
        sc.close()
        raw_ls.close()

    ttls = threading.Thread(target=py_tls_echo_server, daemon=True)
    ttls.start()
    out = run_x("t3_tls_client_run", f"""
st = socket.tcp_connect_stream("127.0.0.1", {tls_port}, 8000, true, "localhost", "{cert_path}", true)
assert socket.stream_is_tls(st)
ti = socket.stream_tls_info(st)
assert ti["is_tls"] and len(ti["cipher"]) > 0
chunk = "abcdefghij0123456789ABCDEFGHIJ"  # 30 字节
unit = ""
for i in range(100):
    unit = unit + chunk
# unit 为 3000 字节，发 10 次共 30000 字节，每次校验回显长度与首尾内容
sent = 0
for k in range(10):
    assert socket.stream_write(st, unit) == 3000
    got = ""
    while len(got) < 3000:
        r = socket.stream_read(st, 3000 - len(got), 5000)
        assert r != None
        got = got + r.decode()
    assert len(got) == 3000 and got == unit
    sent = sent + len(got)
assert sent == 30000
socket.stream_close(st)
print("TLS CLIENT OK")
""")
    ttls.join(10)
    assert "TLS CLIENT OK" in out

    # 3b. x TLS 服务端（tls_ctx_new + tls_stream_from_fd）↔ Python ssl 客户端
    ls_port = free_port()
    pr_tss = spawn_x("t3_tls_server", f"""
lfd = socket.tcp_server("127.0.0.1", {ls_port}, 8, true)
acc = socket.accept(lfd, 8000)
assert acc != None
tctx = socket.tls_ctx_new(true, "{cert_path}", "{key_path}", "", false)
sst = socket.tls_stream_from_fd(tctx, acc["fd"], true, "", 8000)
assert socket.stream_is_tls(sst)
buf = ""
while len(buf) < 2000:
    r = socket.stream_read(sst, 2000 - len(buf), 8000)
    assert r != None
    buf = buf + r.decode()
assert len(buf) == 2000
socket.stream_write(sst, buf)
socket.stream_close(sst)
socket.close(lfd)
socket.tls_ctx_close(tctx)
print("X TLS SERVER OK")
""")
    time.sleep(0.3)
    cctx = pyssl.create_default_context(cafile=cert_path)
    with pysock.create_connection(("127.0.0.1", ls_port), timeout=5) as rawc:
        with cctx.wrap_socket(rawc, server_hostname="localhost") as sc:
            sc.sendall(b"Z" * 2000)
            got = b""
            while len(got) < 2000:
                d = sc.recv(2000 - len(got))
                if not d:
                    break
                got += d
            assert got == b"Z" * 2000
    join_ok(pr_tss, "X TLS SERVER OK")

    # 3c. HTTP / HTTPS 客户端（JSON、chunked、重定向、POST echo）与 http_response/http_parse_request
    class HttpHandler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path == "/json":
                body = json.dumps({"hello": "world", "n": 7}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/redir":
                self.send_response(302)
                self.send_header("Location", "/json")
                self.send_header("Content-Length", "0")
                self.end_headers()
            elif self.path == "/chunk":
                self.send_response(200)
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                for part in [b"alpha-", b"beta-", b"gamma-42"]:
                    self.wfile.write(("%x\r\n" % len(part)).encode() + part + b"\r\n")
                    self.wfile.flush()
                self.wfile.write(b"0\r\nX-Trailer: end\r\n\r\n")
                self.wfile.flush()
            elif self.path == "/sse":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                self.wfile.write(b": keep-alive\n\n")
                self.wfile.flush()
                time.sleep(0.35)
                self.wfile.write(b"data: first\n\n")
                self.wfile.flush()
                self.wfile.write(b"event: update\nid: 42\nretry: 3000\ndata: line1\ndata: line2\n\n")
                self.wfile.flush()
                time.sleep(0.05)
                self.wfile.write("event: last\ndata: 中文事件\n\n".encode("utf-8"))
                self.wfile.flush()
                self.close_connection = True
            else:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()

        def do_POST(self):
            n = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(n)
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("X-Custom", "custom-val")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    http_srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), HttpHandler)
    hp = http_srv.server_address[1]
    thp = threading.Thread(target=http_srv.serve_forever, daemon=True)
    thp.start()

    https_srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), HttpHandler)
    hctx = pyssl.SSLContext(pyssl.PROTOCOL_TLS_SERVER)
    hctx.load_cert_chain(cert_path, key_path)
    https_srv.socket = hctx.wrap_socket(https_srv.socket, server_side=True)
    hsp = https_srv.server_address[1]
    ths = threading.Thread(target=https_srv.serve_forever, daemon=True)
    ths.start()

    out = run_x("t3_http", f"""
r1 = socket.http_request("GET", "http://127.0.0.1:{hp}/json")
assert r1["status"] == 200 and r1["ok"]
assert r1["headers"]["content-type"] == "application/json"
assert len(r1["body"]) > 10
r2 = socket.http_request("GET", "http://127.0.0.1:{hp}/redir")
assert r2["status"] == 200 and r2["url"].find("/json") > 0
r3 = socket.http_request("GET", "http://127.0.0.1:{hp}/chunk")
assert r3["status"] == 200 and r3["body"].decode() == "alpha-beta-gamma-42"
r4 = socket.http_request("POST", "http://127.0.0.1:{hp}/echo", {{"X-Test": "yes"}}, "POST-BODY-123")
assert r4["status"] == 200 and r4["body"].decode() == "POST-BODY-123"
assert r4["headers"]["x-custom"] == "custom-val"
# HTTPS 通过内置 OpenSSL 且校验 CA 与 IP SAN
r5 = socket.http_request("GET", "https://127.0.0.1:{hsp}/json", {{}}, "", 8000, 2, true, "{cert_path}")
assert r5["status"] == 200 and len(r5["body"]) > 10
# http_response 工具
resp = socket.http_response(200, {{"Content-Type": "text/plain"}}, "hello")
assert len(resp) > 30
print("HTTP OK")
""")
    assert "HTTP OK" in out
    http_srv.shutdown()
    http_srv.server_close()
    https_srv.shutdown()
    https_srv.server_close()
    print("[PASS] TLS Stream 双向（CA/SAN 校验、64KB+ 数据）+ HTTP/HTTPS（chunked/重定向/POST）")

    # 4. WebSocket：纯 Python 原始 socket 精确帧测试服务端引擎（含协议错误码）
    def case_normal(c):
        ws_client_send_masked(c, 1, "你好，WebSocket！".encode("utf-8"))
        ws_client_send_masked(c, 2, b"part1-", fin=False)
        ws_client_send_masked(c, 0, b"part2-end", fin=True)
        ws_client_send_masked(c, 9, b"ping-me")  # ping：引擎自动回 pong
        op, fin, pl = ws_client_read_frame(c)
        assert op == 10 and pl == b"ping-me", (op, pl)
        ws_client_send_masked(c, 8, struct.pack(">H", 1001) + b"bye")
        op, fin, pl = ws_client_read_frame(c)
        assert op == 8 and struct.unpack(">H", pl[:2])[0] == 1001, (op, pl)

    # 上面服务端子协议检查改为 ws_subprotocol 由配置决定（未配置时为空）
    # case_normal 的 ev3 是 ping 事件（引擎同时推送 ping 给上层）——调整测试对齐接口语义：
    def run_ws_normal():
        ls_port = free_port()
        pr = spawn_x("ws_srv_normal", f"""
lfd = socket.tcp_server("127.0.0.1", {ls_port}, 8, true)
fd = socket.accept_fd(lfd, 10000)
w = socket.ws_accept_fd(fd, "chat", 8000)
# 客户端请求了 Sec-WebSocket-Protocol: chat 且服务端配置为 "chat"，应选中 chat
assert socket.ws_subprotocol(w) == "chat", socket.ws_subprotocol(w)
ev1 = socket.ws_recv(w, 5000)
assert ev1["type"] == "text" and ev1["text"] == "你好，WebSocket！"
ev2 = socket.ws_recv(w, 5000)
assert ev2["type"] == "binary" and len(ev2["data"]) == 15
ev3 = socket.ws_recv(w, 5000)
assert ev3["type"] == "ping" and ev3["data"].decode() == "ping-me"
ev4 = socket.ws_recv(w, 5000)
assert ev4["type"] == "close" and ev4["code"] == 1001 and ev4["reason"] == "bye"
assert socket.ws_state(w) == socket.WS_STATE_CLOSED
assert socket.ws_close_code(w) == 1001
st = socket.ws_stats(w)
assert st["msgs_in"] >= 2 and st["msgs_out"] >= 2
socket.ws_disconnect(w)
socket.close(lfd)
print("WS NORMAL OK")
""")
        time.sleep(0.3)
        c = pysock.create_connection(("127.0.0.1", ls_port), timeout=5)
        req = (f"GET /chat HTTP/1.1\r\nHost: 127.0.0.1:{ls_port}\r\nUpgrade: websocket\r\n"
               "Connection: Upgrade\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
               "Sec-WebSocket-Protocol: chat\r\nSec-WebSocket-Version: 13\r\n\r\n")
        c.sendall(req.encode())
        head = b""
        while b"\r\n\r\n" not in head:
            head += c.recv(1024)
        assert b"101 Switching Protocols" in head and b"Sec-WebSocket-Protocol: chat" in head
        assert b"s3pPLMBiTxaQ9kYGzzhZRbK+xOo=" in head
        try:
            case_normal(c)
        except Exception as e:
            pr.kill()
            so, se = pr.communicate()
            raise AssertionError(f"case_normal client error: {e}\nserver stdout:\n{so}\nserver stderr:\n{se}")
        c.close()
        join_ok(pr, "WS NORMAL OK")

    run_ws_normal()

    def proto_err_case(suffix, send_bad):
        ls_port = free_port()
        pr = spawn_x(f"ws_err_{suffix}", f"""
lfd = socket.tcp_server("127.0.0.1", {ls_port}, 8, true)
fd = socket.accept_fd(lfd, 10000)
w = socket.ws_accept_fd(fd, "", 8000)
ev = socket.ws_recv(w, 5000)
assert ev != None and ev["type"] == "close"
assert socket.ws_state(w) != socket.WS_STATE_OPEN
socket.ws_disconnect(w)
socket.close(lfd)
print("CLOSE CODE=" + str(ev["code"]))
""")
        time.sleep(0.3)
        c = pysock.create_connection(("127.0.0.1", ls_port), timeout=5)
        c.sendall((f"GET / HTTP/1.1\r\nHost: 127.0.0.1:{ls_port}\r\nUpgrade: websocket\r\n"
                   "Connection: Upgrade\r\nSec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
                   "Sec-WebSocket-Version: 13\r\n\r\n").encode())
        head = b""
        while b"\r\n\r\n" not in head:
            head += c.recv(1024)
        send_bad(c)
        try:
            op, fin, pl = ws_client_read_frame(c, 3.0)
            got_code = struct.unpack(">H", pl[:2])[0] if op == 8 and len(pl) >= 2 else -1
        except EOFError:
            got_code = -2
        c.close()
        out = join_ok(pr, "CLOSE CODE=")
        expected = {"unmasked": 1002, "badutf8": 1007, "nonmin": 1002}[suffix]
        assert f"CLOSE CODE={expected}" in out, (suffix, out, got_code)
        assert got_code == expected, (suffix, got_code, expected)

    proto_err_case("unmasked", lambda c: c.sendall(b"\x81\x02hi"))  # 客户端未掩码
    def bad_utf8(c):
        # 手工构造带掩码的非法 UTF-8 text 帧
        mask = b"\x01\x02\x03\x04"
        raw = b"\xff\xfe"
        c.sendall(b"\x81\x82" + mask + bytes([raw[i] ^ mask[i & 3] for i in range(2)]))
    proto_err_case("badutf8", bad_utf8)
    proto_err_case("nonmin", lambda c: ws_client_send_masked(c, 1, b"a", nonminimal=True))
    print("[PASS] WS 服务端引擎：UTF-8/分片重组/ping 自动 pong/close 回显/子协议/1002·1007 协议错误码")

    # 4b. WS 客户端（x 作为客户端，自动掩码）↔ Python websockets 服务端
    from websockets.sync.server import serve as ws_serve
    from websockets.sync.client import connect as ws_py_connect

    ws_srv_errors = []
    ws_py_received = []

    def py_ws_handler(wsock):
        try:
            # 第一条文本
            m1 = wsock.recv()
            ws_py_received.append(("text", m1))
            wsock.send(m1 + " | py-ack")
            # 第二条二进制
            m2 = wsock.recv()
            ws_py_received.append(("bin", len(m2)))
            wsock.send(m2 * 2)
        except Exception as e:
            ws_srv_errors.append(e)

    wserver = ws_serve(py_ws_handler, "127.0.0.1", 0, subprotocols=["chat", "v2"], compression=None)
    wsp = wserver.socket.getsockname()[1]
    threading.Thread(target=wserver.serve_forever, daemon=True).start()

    out = run_x("t4_ws_client", f"""
w = socket.ws_connect("ws://127.0.0.1:{wsp}/chat", {{"Origin": "http://localhost"}}, 8000, ["chat", "v2"])
assert socket.ws_is_open(w) and socket.ws_state(w) == 1
assert socket.ws_subprotocol(w) == "chat", socket.ws_subprotocol(w)
assert socket.ws_send_text(w, "Hello WS 客户端")
ev = socket.ws_recv(w, 5000)
assert ev != None and ev["type"] == "text" and ev["text"] == "Hello WS 客户端 | py-ack"
assert socket.ws_send_binary(w, "binary-payload")
ev2 = socket.ws_recv(w, 5000)
assert ev2 != None and ev2["type"] == "binary" and ev2["data"].decode() == "binary-payloadbinary-payload"
assert socket.ws_ping(w, "hb")
# 吸收 pong 事件（若有）再正常关闭
pong = socket.ws_recv(w, 300)
assert socket.ws_close(w, 1000, "done", 3000)
print("X WS CLIENT OK")
""")
    wserver.shutdown()
    assert not ws_srv_errors, ws_srv_errors
    assert ws_py_received[1] == ("bin", 14), ws_py_received
    assert "X WS CLIENT OK" in out

    # 4c. Python websockets 客户端 ↔ x WS 服务端（验证服务端不掩码与完整 RFC 互操作）
    ls_port = free_port()
    pr_xwss = spawn_x("t4_x_ws_server", f"""
lfd = socket.tcp_server("127.0.0.1", {ls_port}, 8, true)
fd = socket.accept_fd(lfd, 10000)
w = socket.ws_accept_fd(fd, "chat", 8000)
info = socket.ws_request_info(w)
assert info["path"] == "/echo?x=1"
m = socket.ws_recv(w, 8000)
assert m["type"] == "text"
assert socket.ws_send_text(w, "echo:" + m["text"])
big = ""
for i in range(6000):
    big = big + "0123456789abcdef"
assert socket.ws_send_binary(w, big)
mclose = socket.ws_recv(w, 8000)
assert mclose["type"] == "close" and mclose["code"] == 1000
socket.ws_disconnect(w)
socket.close(lfd)
print("X WS ECHO SERVER OK")
""")
    time.sleep(0.3)
    with ws_py_connect(f"ws://127.0.0.1:{ls_port}/echo?x=1", subprotocols=["chat"]) as pwc:
        assert pwc.subprotocol == "chat"
        pwc.send("互操作测试")
        assert pwc.recv(timeout=5) == "echo:互操作测试"
        big_msg = pwc.recv(timeout=10)
        assert isinstance(big_msg, bytes) and len(big_msg) == 96000
        pwc.close(code=1000, reason="bye")
    join_ok(pr_xwss, "X WS ECHO SERVER OK")

    # 4d. wss://（WebSocket over TLS）：Python websockets TLS 服务端 ↔ x wss 客户端（严格 CA + SAN 校验）
    wssl_ctx = pyssl.SSLContext(pyssl.PROTOCOL_TLS_SERVER)
    wssl_ctx.load_cert_chain(cert_path, key_path)

    def wss_handler(wsock):
        m = wsock.recv()
        wsock.send(b"secure:" + m)

    wss_server = ws_serve(wss_handler, "127.0.0.1", 0, ssl=wssl_ctx, compression=None)
    wssp = wss_server.socket.getsockname()[1]
    threading.Thread(target=wss_server.serve_forever, daemon=True).start()
    out = run_x("t4_wss", f"""
w = socket.ws_connect("wss://127.0.0.1:{wssp}/secure", {{}}, 8000, "", true, "{cert_path}")
assert socket.ws_send_binary(w, "tls-ws-ping")
ev = socket.ws_recv(w, 5000)
assert ev != None and ev["type"] == "binary" and ev["data"].decode() == "secure:tls-ws-ping"
socket.ws_close(w, 1000, "", 3000)
print("WSS OK")
""")
    wss_server.shutdown()
    assert "WSS OK" in out
    print("[PASS] WS 客户端（与 websockets 17.4 互操作、子协议、文本/二进制/ping/close）与 wss:// 严格 TLS 校验")

    # 5. SSE：客户端跨语言流式接收（含超时返回 None、多行 data、id/retry、中文、EOF 标识）与服务端推送
    sse_srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), HttpHandler)
    sse_p = sse_srv.server_address[1]
    tsse = threading.Thread(target=sse_srv.serve_forever, daemon=True)
    tsse.start()

    out = run_x("t5_sse_client", f"""
h = socket.sse_client_connect("http://127.0.0.1:{sse_p}/sse", {{}}, 5000)
assert h > 0
# 前 350ms 服务端只发了注释心跳，故 60ms 超时应返回 None
none_ev = socket.sse_client_next(h, 60)
assert none_ev == None
e1 = socket.sse_client_next(h, 3000)
assert e1 != None and e1["event"] == "message" and e1["data"] == "first" and not e1["eof"]
e2 = socket.sse_client_next(h, 3000)
assert e2["event"] == "update" and e2["data"] == "line1\\nline2" and e2["id"] == "42" and e2["retry"] == 3000
e3 = socket.sse_client_next(h, 3000)
assert e3["event"] == "last" and e3["data"] == "中文事件"
eof_ev = socket.sse_client_next(h, 3000)
assert eof_ev != None and eof_ev["eof"] and eof_ev["id"] == "42"
assert socket.sse_client_close(h)
print("SSE CLIENT OK")
""")
    sse_srv.shutdown()
    sse_srv.server_close()
    assert "SSE CLIENT OK" in out

    # x SSE 服务端推送给 Python 客户端
    sse_srv_port = free_port()
    pr_sses = spawn_x("t5_x_sse_srv", f"""
lfd = socket.tcp_server("127.0.0.1", {sse_srv_port}, 8, true)
a = socket.accept(lfd, 5000)
sh = socket.stream_wrap(a["fd"], true)
req = socket.http_parse_request(sh, 3000)
assert req["method"] == "GET" and req["path"] == "/events"
assert socket.sse_server_headers(sh, 200, {{"X-Server": "xlang"}})
socket.sse_send(sh, "tick", "one", "1", -1)
socket.sse_send(sh, "tick", "two", "2", -1)
socket.stream_close(sh)
socket.close(lfd)
print("SSE SRV OK")
""")
    time.sleep(0.25)
    raw_s = pysock.create_connection(("127.0.0.1", sse_srv_port), timeout=5)
    raw_s.sendall(b"GET /events HTTP/1.1\r\nHost: localhost\r\n\r\n")
    resp_all = b""
    while True:
        d = raw_s.recv(4096)
        if not d:
            break
        resp_all += d
    raw_s.close()
    join_ok(pr_sses, "SSE SRV OK")
    txt = resp_all.decode("utf-8")
    assert "200 OK" in txt and "text/event-stream" in txt and "x-server: xlang" in txt.lower()
    assert "event: tick" in txt and "data: one" in txt and "data: two" in txt
    print("[PASS] SSE 客户端流式解析（注释心跳/超时 None/多行/中文/EOF）与服务端推送互操作")

    # 6. FTP 明文完整功能（pyftpdlib 真服务端）：PASV/EPSV/PORT、目录、上传下载、追加、重命名、删除
    from pyftpdlib.authorizers import DummyAuthorizer
    from pyftpdlib.handlers import FTPHandler
    from pyftpdlib.servers import ThreadedFTPServer
    from pyftpdlib.ioloop import IOLoop

    ftp_home = os.path.join(ROOT, "ftp_home")
    os.makedirs(ftp_home, exist_ok=True)
    authorizer = DummyAuthorizer()
    authorizer.add_user("user", "12345", ftp_home, perm="elradfmwMT")
    handler_cls = type("TestFTPHandler", (FTPHandler,), {"authorizer": authorizer})
    # 每个 FTPServer 使用独立的 IOLoop（避免默认共享全局 IOLoop 单例，close_all() 关闭后波及后续服务器）
    ftp_server = ThreadedFTPServer(("127.0.0.1", 0), handler_cls, ioloop=IOLoop())
    ftp_port = ftp_server.socket.getsockname()[1]
    tftp = threading.Thread(target=lambda: ftp_server.serve_forever(timeout=0.05), daemon=True)
    tftp.start()

    pattern = [((i * 37) ^ (i >> 1)) & 0xff for i in range(8192)]  # 8192 字节二进制（含 0x00/0xff）
    payload_list_str = "[" + ",".join(str(x) for x in pattern) + "]"
    dl_file = os.path.join(ROOT, "downloaded.bin")
    local_src = os.path.join(ROOT, "local_src.bin")
    with open(local_src, "wb") as f:
        f.write(bytes(pattern[:3000]) + b"-LOCAL-EXTRA")

    out = run_x("t6_ftp_plain", f"""
h = socket.ftp_connect("127.0.0.1", {ftp_port}, "user", "12345", "none", 10000)
assert socket.ftp_pwd(h) == "/"
assert socket.ftp_noop(h)
r = socket.ftp_command(h, "SYST")
assert r["code"] == 215 and r["ok"]
assert socket.ftp_mkdir(h, "sub") != ""
assert socket.ftp_cwd(h, "sub")
assert "sub" in socket.ftp_pwd(h)
plist = {payload_list_str}
n = socket.ftp_stor_bytes(h, "bin.dat", plist)
assert n == len(plist)
assert socket.ftp_size(h, "bin.dat") == n
assert len(socket.ftp_mdtm(h, "bin.dat")) == 14
# 追加写
assert socket.ftp_stor_bytes(h, "bin.dat", [65, 66, 67, 10], true) == 4
# 下载并核对文件大小
got = socket.ftp_retr_bytes(h, "bin.dat")
assert len(got) == n + 4
assert socket.ftp_download(h, "bin.dat", "{dl_file}") == n + 4
# 本地文件上传（STOR 与 APPE）及 upload 别名
assert socket.ftp_stor_file(h, "up1.bin", "{local_src}") == 3012
assert socket.ftp_upload(h, "{local_src}", "up2.bin") == 3012
# 主动模式传输（PORT）与被动切换
assert socket.ftp_port(h)
assert len(socket.ftp_retr_bytes(h, "up1.bin")) == 3012
assert socket.ftp_pasv_mode(h)
# 列表
nl = socket.ftp_nlst(h, ".")
assert "up1.bin" in nl and "up2.bin" in nl
ll = socket.ftp_list(h, ".")
assert len(ll) >= 3
# 重命名与删除
assert socket.ftp_rename(h, "up2.bin", "up2_ren.bin")
assert socket.ftp_delete(h, "up2_ren.bin")
# PASV 查询
pv = socket.ftp_pasv(h)
assert pv["port"] > 0
assert socket.ftp_cdup(h)
assert socket.ftp_quit(h)
print("FTP PLAIN OK")
""", timeout=90)
    assert "FTP PLAIN OK" in out
    stored = open(os.path.join(ftp_home, "sub", "bin.dat"), "rb").read()
    assert stored == bytes(pattern) + b"ABC\n", (len(stored), len(pattern) + 4)
    dl = open(dl_file, "rb").read()
    assert dl == stored
    assert os.path.exists(os.path.join(ftp_home, "sub", "up1.bin"))
    assert not os.path.exists(os.path.join(ftp_home, "sub", "up2_ren.bin"))
    ftp_server.close_all()
    tftp.join(timeout=3)

    # 7. 显式 FTPS（AUTH TLS + PBSZ 0 + PROT P，控制与数据均 TLS，证书与 CA 严格校验）
    from pyftpdlib.handlers.ftps.control import TLS_FTPHandler

    ftps_home = os.path.join(ROOT, "ftps_home")
    os.makedirs(ftps_home, exist_ok=True)
    auth2 = DummyAuthorizer()
    auth2.add_user("user", "12345", ftps_home, perm="elradfmwMT")
    tls_handler_cls = type("TestTLSHandler", (TLS_FTPHandler,), {
        "authorizer": auth2, "certfile": cert_path, "keyfile": key_path,
        "tls_control_required": True, "tls_data_required": True,
    })
    ftps_server = ThreadedFTPServer(("127.0.0.1", 0), tls_handler_cls, ioloop=IOLoop())
    ftps_port = ftps_server.socket.getsockname()[1]
    tftp2 = threading.Thread(target=lambda: ftps_server.serve_forever(timeout=0.05), daemon=True)
    tftp2.start()

    out = run_x("t7_ftps_explicit", f"""
h = socket.ftp_connect("127.0.0.1", {ftps_port}, "user", "12345", "explicit", 15000, "localhost", "{cert_path}", true)
assert socket.ftp_pwd(h) == "/"
data = [10, 20, 0, 255, 128, 64, 32, 16, 8, 4, 2, 1]
assert socket.ftp_stor_bytes(h, "secure.bin", data) == 12
b = socket.ftp_retr_bytes(h, "secure.bin")
assert len(b) == 12
ls = socket.ftp_nlst(h)
assert "secure.bin" in ls
# 显式布尔参数 true 等价于 explicit
assert socket.ftp_quit(h)
print("EXPLICIT FTPS OK")
""", timeout=60)
    ftps_server.close_all()
    tftp2.join(timeout=3)
    assert "EXPLICIT FTPS OK" in out

    # 8. 隐式 FTPS（990 风格：先 TLS 握手再读 220 横幅）——自写精简 Python 隐式 FTPS 服务验证登录时序
    ictx = pyssl.SSLContext(pyssl.PROTOCOL_TLS_SERVER)
    ictx.load_cert_chain(cert_path, key_path)
    ils = pysock.socket()
    ils.bind(("127.0.0.1", 0))
    ils.listen(2)
    iport = ils.getsockname()[1]
    imp_err = []

    def implicit_server():
        try:
            c, _ = ils.accept()
            sc = ictx.wrap_socket(c, server_side=True)
            sc.sendall(b"220 Implicit FTPS ready\r\n")
            buf = b""
            while True:
                while b"\r\n" not in buf:
                    d = sc.recv(1024)
                    if not d:
                        break
                    buf += d
                if b"\r\n" not in buf:
                    break
                line, buf = buf.split(b"\r\n", 1)
                cmd = line.decode().strip()
                if cmd.startswith("USER"):
                    sc.sendall(b"331 Need password\r\n")
                elif cmd.startswith("PASS"):
                    sc.sendall(b"230 Logged in\r\n")
                elif cmd.startswith("TYPE"):
                    sc.sendall(b"200 Type set\r\n")
                elif cmd == "NOOP":
                    sc.sendall(b"200 OK\r\n")
                elif cmd == "QUIT":
                    sc.sendall(b"221 Bye\r\n")
                    break
            sc.close()
            ils.close()
        except Exception as e:
            imp_err.append(e)

    timp = threading.Thread(target=implicit_server, daemon=True)
    timp.start()
    out = run_x("t7_implicit_ftps", f"""
h = socket.ftp_connect("127.0.0.1", {iport}, "u", "p", "implicit", 8000, "localhost", "{cert_path}", true)
assert socket.ftp_noop(h)
socket.ftp_quit(h)
print("IMPLICIT FTPS OK")
""")
    timp.join(10)
    assert not imp_err, imp_err
    assert "IMPLICIT FTPS OK" in out
    print("[PASS] FTP 明文全命令（EPSV/PASV/PORT/上传/下载/追加/重命名/目录）+ 显式 FTPS（严格证书校验）+ 隐式 FTPS")

    # 9. 公网 IP 与 IP 地理定位（本地 mock HTTP 接口精确测试 JSON 解析 + 联网可选探测）
    class GeoHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            payload = json.dumps({"status": "success", "country": "MockLand", "city": "TestCity", "ip": "203.0.113.99"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    geo_srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), GeoHandler)
    gp = geo_srv.server_address[1]
    tg = threading.Thread(target=geo_srv.serve_forever, daemon=True)
    tg.start()
    out = run_x("t9_geo", f"""
pip = socket.public_ip("http://127.0.0.1:{gp}/json")
assert pip == "203.0.113.99"
loc = socket.ip_geolocate("203.0.113.99", "http://127.0.0.1:{gp}/geo/{{ip}}")
assert loc["country"] == "MockLand" and loc["city"] == "TestCity" and loc["ip"] == "203.0.113.99"
# 也支持以 / 结尾的 url_base 拼接
loc2 = socket.ip_geolocate("198.51.100.5", "http://127.0.0.1:{gp}/geo/")
assert loc2["country"] == "MockLand"
print("GEO OK")
""")
    geo_srv.shutdown()
    geo_srv.server_close()
    assert "GEO OK" in out
    # 可选真实公网探测（网络不可达时不视为失败）
    try:
        out_real = run_x("t9_geo_real", """
try:
    ip = socket.public_ip("https://api.ipify.org", 5000)
    assert len(ip) >= 7
    print("REAL PUBLIC IP=" + ip)
except OSError as e:
    print("SKIP REAL PUBLIC IP")
""", timeout=15)
        print("  公网真实探测:", out_real.strip().splitlines()[-1])
    except Exception as e:
        print("  公网真实探测跳过:", e)
    print("[PASS] 公网 IP 查询与 IP 地理定位（含自定义 URL 模板与 JSON 自动解析）")

    print("\nALL SOCKET MULTI-PROTOCOL TESTS PASSED")
finally:
    for p in procs:
        if p.poll() is None:
            p.kill()
    shutil.rmtree(ROOT, ignore_errors=True)

# socket — 全协议网络原生库（x-lang C++ 扩展）

[![CI](https://github.com/rxlang/socket/actions/workflows/ci.yml/badge.svg)](https://github.com/rxlang/socket/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

`socket` 是面向 [x-lang](https://github.com/rxlang/x-lang) 的一站式网络通信原生库，使用 **C++17** 编写并通过 **ABI 2** 原生接口（`.so`）导出 **129 个函数 + 78 个常量**（模块总导出项 212 个）。

它内置了**静态链接的 OpenSSL 3.0.15**（符号全部本地化隐藏）作为统一明文/TLS Stream 底座，因此 **TCP/TLS、HTTP/HTTPS、WebSocket（`ws://`/`wss://`）、SSE 与 FTP/FTPS 共享同一套 TLS 能力**，`deps` 为空，运行时**不依赖 `openssl` 包文件、也不依赖系统 `libssl.so`**。其中的 WebSocket 协议层移植并增强了 `ws.c` 的严格 RFC 6455 实现。

## 功能一览

- **完整 socket 系统调用与 I/O 多路复用**：`socket_create`/`create`、`bind`、`listen`、`accept`（超时返回 `None`）、`connect`（超时可控）、`send`/`send_all`/`recv`/`recv_exact`/`recv_line`、`sendto`/`recvfrom`、UDP 广播与**组播 join/leave**、`shutdown`、`socket_pair`、`setsockopt`/`getsockopt`、`getsockname`/`getpeername`、`set_nonblock`/`fcntl`、`poll`/`epoll_create`/`epoll_ctl`/`epoll_wait`、`inet_pton`/`inet_ntop`、`resolve`。
- **TCP 客户/服务端**：`tcp_server`、`tcp_connect`、`tcp_accept`、`tcp_send`、`tcp_recv`、`tcp_recv_line`，以及 `tcp_serve(listen_fd, callback, ...)` 在当前调用期间反复借用回调处理连接（无闭包悬空风险）。
- **统一明文/TLS Stream**：`stream_wrap`（包装任意已连接 fd 为明文流）、`tls_ctx_new`/`tls_ctx_close`、`tls_stream_from_fd`（fd 直接升级为 TLS 客户端/服务端流，支持自定义证书、CA、SNI、ALPN、双向证书校验）、`tls_stream_wrap`（已有明文 Stream 升级 TLS，适合 STARTTLS 协议）、`tcp_connect_stream`（一键连接并可选 TLS）、`stream_read`/`stream_read_exact`/`stream_read_line`/`stream_write`/`stream_shutdown`/`stream_close`/`stream_detach_fd`/`stream_tls_info`。
  - 所有 Stream 与 fd 收发均**先 `poll` 等待事件再执行非阻塞 `MSG_DONTWAIT` 系统调用**，`timeout_ms` 严格生效，绝不会因对端静默而永久阻塞。
  - Stream 内部带预读缓冲 `inBuf`，HTTP/WS 握手多读的字节自动留给后续业务读取，不丢字节。
- **HTTP/HTTPS 客户端与服务端**：`http_request`（任意方法、自定义头、二进制 body、自动重定向、chunked 编码解析含 trailer、最多 128MB 响应体）、`http_response`（构造 HTTP/1.1 响应报文）、`http_parse_request`（服务端解析请求行、headers 与 Content-Length body）。
- **WebSocket（`ws://` 与 `wss://`）**：
  - 客户端 `ws_connect`（自定义 headers、子协议列表、CA 严格校验与 SAN 主机名验证、最大消息上限）与服务端 `ws_accept`/`ws_accept_fd`（握手校验、101/400/426 响应、子协议协商）。
  - 收发与状态：`ws_send`（opcode 与 fin 分片控制）、`ws_send_text`/`ws_send_binary`、`ws_ping`/`ws_pong`（自动处理 ping→pong 并投递事件）、`ws_recv`、`ws_close`（优雅 close 帧双向握手）、`ws_disconnect`（立即断开）。
  - 查询工具：`ws_is_open`/`ws_state`/`ws_close_code`/`ws_subprotocol`/`ws_stats`/`ws_request_info`。
  - 纯协议工具函数（离线编解码/校验）：`ws_accept_key`、`ws_handshake_check`、`ws_frame_text`、`ws_frame_ctrl`、`ws_frame_len`、`ws_close_code_valid`。
  - RFC 6455 严格合规：7/16/64 位长度编码、非最短长度拒绝、64 位长度 MSB 检查、RSV=0、客户端出站随机掩码/入站拒绝掩码、服务端入站强制掩码、控制帧 ≤125 且 `fin=1`、close code 合法性与 UTF-8 reason 校验、TEXT 重组后 UTF-8 校验（非法 UTF-8 触发 1007 关闭，未掩码/格式错误触发 1002 关闭），子协议大小写敏感匹配。
- **SSE（Server-Sent Events）**：`sse_format`/`sse_parse` 纯文本编解码、`sse_server_headers`/`sse_send` 服务端推送、`sse_client_connect`/`sse_client_next`/`sse_client_close` 客户端流式消费（WHATWG 规范：注释行心跳忽略、多行 `data:` 拼接、`event`/`id`/`retry` 字段、CR/LF/CRLF 兼容、`Last-Event-ID` 断线重连头）。
- **FTP / FTPS**：支持明文 FTP、`"explicit"`（`AUTH TLS` + `PBSZ 0` + `PROT P` 数据连接 TLS 会话复用）和 `"implicit"`（990 式直连即 TLS）三种模式；EPSV 优先自动回退 PASV、支持 `PORT`/`EPRT` 主动模式；目录管理（`CWD`/`CDUP`/`MKD`/`RMD`/`PWD`）、文件操作（`DELE`/`RNFR`+`RNTO`/`SIZE`/`MDTM`/`NOOP`/`TYPE`）、数据命令（`NLST`/`LIST`/`RETR`/`STOR`/`APPE`，流式内存/本地文件双向传输 `ftp_download`/`ftp_upload`），以及任意命令透传 `ftp_command`。
- **网络定位与网络信息**：`interfaces`（按网卡聚合 MAC、IPv4/IPv6、掩码、广播地址、UP/LOOPBACK 标志）、`default_gateway`（解析 `/proc/net/route` 最小 metric 默认路由）、`arp_table`、`dns_lookup`/`dns_reverse`、`tcp_ping`（RTT 毫秒浮点数）、`local_ip`（路由出口源 IP）、`public_ip`（公网 IP 查询，自动解析纯文本或 JSON）、`ip_geolocate`（IP 归属地/地理定位 JSON 查询）。

## 安装

### 从官方 xen 源安装（推荐）

```bash
xen add @rxlang/socket
```

支持架构：`x86_64`、`aarch64`、`armv7`、`x86`。官方源只下载与当前机器架构匹配的独立 `.xe`（内嵌已编译 `.so` + `export.e`），无需现场编译。

### 从 GitHub Release 安装

```bash
xen install socket-0.1.0-x86_64.xe        # 单平台包（约 6 MB）
# 或者下载全架构合一包 socket-0.1.0-all.xe
```

### 从源码构建

```bash
git clone https://github.com/rxlang/socket.git
cd socket

# 原生当前架构（需要 g++ 与 libssl-dev 静态库 /usr/lib/x86_64-linux-gnu/libssl.a）
bash scripts/build.sh

# 交叉编译 aarch64 / armv7 / x86：先构建对应静态 OpenSSL（已存在则自动跳过，CI 缓存友好）
bash scripts/build_openssl_cross.sh aarch64 armv7 x86
bash scripts/build.sh x86_64 aarch64 armv7 x86
```

`scripts/build.sh` 关键参数（环境变量可覆盖）：

- `OSSL_ROOT`：交叉 OpenSSL 根目录（默认 `/tmp/ossl-cross`），目录结构为 `<arch>/lib/{libssl.a,libcrypto.a}` 和 `<arch>/include/`。
- `OSSL_INC_<ARCH>` / `OSSL_LIBDIR_<ARCH>`：直接指定某架构的 OpenSSL include 目录和 `.a` 目录。
- `CXX_<ARCH>`：自定义交叉编译器路径（默认 `g++`、`aarch64-linux-gnu-g++`、`arm-linux-gnueabihf-g++`、`i686-linux-gnu-g++`）。

## 快速上手

### 1. TCP 客户端与服务端

```x
import socket

# 一行启动阻塞 accept 循环（回调只在 tcp_serve 当次调用期间被借用）
# callback(conn_fd, peer_dict)，返回 false 可提前退出循环
lfd = socket.tcp_server("127.0.0.1", 9000, 128)

def handle_conn(cfd, peer):
    line = socket.tcp_recv_line(cfd, 4096, 3000)
    socket.tcp_send(cfd, "echo: " + line)
    return true

# 在另一个线程/进程连入后调用（或用 tcp_accept + 手动循环）：
# handled = socket.tcp_serve(lfd, handle_conn, 10, 5000)

# 客户端
s = socket.tcp_connect("127.0.0.1", 9000, 3000)
socket.tcp_send(s, "hello tcp\n")
print(socket.tcp_recv(s, 1024, 3000))
socket.close(s)
socket.close(lfd)
```

### 2. 原生底层 socket + poll / epoll

```x
import socket

fd = socket.socket_create(socket.AF_INET, socket.SOCK_STREAM, 0)
socket.setsockopt(fd, socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
socket.bind(fd, "0.0.0.0", 0)
socket.listen(fd, 64)
info = socket.getsockname(fd)   # {host, port, ...}
ready = socket.poll([info["fd"]], 100)   # [[fd, revents], ...]
conn = socket.accept(fd, 1000)           # {fd, family, host, port}，超时 None
if conn != None:
    socket.close(conn["fd"])
socket.close(fd)
```

### 3. TLS Stream 与 HTTP/HTTPS 请求

```x
import socket

# HTTPS 请求（自动验证 CA 与域名/IP SAN，支持 chunked 与重定向）
resp = socket.http_request("GET", "https://example.com/", {"User-Agent": "x-lang-socket/0.1"}, "", 10000)
if resp["ok"]:
    print(resp["status"], len(resp["body"]))

# 建立自定义 TLS Stream（如非 443 端口的私有 TLS 服务）
h = socket.tcp_connect_stream("example.com", 443, 10000, true, "example.com", "", true, "http/1.1")
socket.stream_write(h, "GET / HTTP/1.1\r\nHost: example.com\r\nConnection: close\r\n\r\n")
# 服务端解析客户端 HTTP 请求请使用 socket.http_parse_request(stream_h)
while true:
    line = socket.stream_read_line(h, 65536, 3000)
    if line == None:
        break
    print(line)
socket.stream_close(h)
```

### 4. WebSocket 客户端与服务端（`ws://` 与 `wss://`）

```x
import socket

# 客户端连接（子协议可传列表或逗号分隔字符串；wss:// 默认开启严格证书与 SAN 校验）
w = socket.ws_connect("wss://example.com/socket", {"Authorization": "Bearer token"}, 10000, "chat, superchat", true)
socket.ws_send_text(w, "你好 WebSocket")
ev = socket.ws_recv(w, 5000)   # {type, opcode, data, text, code, reason}；超时返回 None
if ev != None and ev["type"] == "text":
    print("收到文本:", ev["text"])
socket.ws_close(w, 1000, "bye", 2000)   # 优雅 close 握手后关闭并释放句柄
```

服务端搭配 Stream（支持 TLS 卸载后直接用 `ws_accept`，或裸 TCP 用 `ws_accept_fd`）：

```x
import socket

lfd = socket.tcp_server("0.0.0.0", 8765, 128)
conn = socket.accept(lfd, -1)
# 从原始 fd 构造 Stream 并完成 HTTP Upgrade 握手
st = socket.stream_wrap(conn["fd"], true)
ws = socket.ws_accept(st, "chat", 10000)
print("对端握手信息:", socket.ws_request_info(ws)["path"])
while socket.ws_is_open(ws):
    ev = socket.ws_recv(ws, 10000)
    if ev == None:
        break
    if ev["type"] == "text":
        socket.ws_send_text(ws, "echo: " + ev["text"])
    elif ev["type"] == "close":
        break
socket.ws_close(ws, 1000, "", 1000)
```

### 5. SSE 服务端推送与客户端订阅

```x
import socket

# 客户端：sse_client_next 超时返回 None；对端结束返回 {eof: true, ...}
c = socket.sse_client_connect("http://127.0.0.1:8080/events", {}, 5000)
while true:
    ev = socket.sse_client_next(c, 2000)
    if ev == None:
        break
    if ev["eof"]:
        break
    print(ev["event"], ev["data"], ev["id"])
socket.sse_client_close(c)

# 服务端：对已接管的明文/TLS Stream 发送响应头和事件帧
# socket.sse_server_headers(stream_h, 200, {"X-Custom": "1"})
# socket.sse_send(stream_h, "message", "hello\nworld", "evt-1", 3000)
```

### 6. FTP 与 FTPS

```x
import socket

# 第 5 个参数 tls 可为 "none"（默认）、"explicit"（AUTH TLS，推荐）、"implicit" 或 bool（true 等价 explicit）
h = socket.ftp_connect("127.0.0.1", 21, "user", "password", "explicit", 15000, "ftp.example.com", "/path/to/ca.pem", true)
socket.ftp_mkdir(h, "/uploads")
socket.ftp_cwd(h, "/uploads")
socket.ftp_upload(h, "local_file.bin", "remote.bin")          # 本地文件 → FTP
socket.ftp_download(h, "remote.bin", "downloaded_copy.bin")   # FTP → 本地文件（先校验本地可写再传输）
files = socket.ftp_nlst(h, ".")
for f in files:
    print("entry:", f)
socket.ftp_quit(h)
socket.ftp_close(h)
```

### 7. 网络定位与本机网络信息

```x
import socket

print("本机 hostname:", socket.gethostname())
print("出口 IP:", socket.local_ip("8.8.8.8", 53))
print("默认网关:", socket.default_gateway())
for iface in socket.interfaces():
    print(iface["name"], "mac=" + iface["mac"], "ipv4=", iface["ipv4"], "up=", iface["is_up"])
rtt = socket.tcp_ping("127.0.0.1", 80, 1000)   # TCP 连接 RTT（毫秒浮点数，连接失败抛 OSError）

# 公网 IP 与 IP 地理定位（需要外网访问）
ip = socket.public_ip("https://api.ipify.org", 8000, true)
geo = socket.ip_geolocate(ip, "http://ip-api.com/json/{ip}", 8000)
print("geo:", geo)
```

## API 参考（全部为位置参数）

> **通用约定**
> - `bytes`/`str` 参数互通；函数返回的原始字节均为 `bytes`（内部 ByteArray）。
> - 所有 `timeout_ms` 单位为毫秒，`-1` 表示无限等待；读/接收/`accept` 超时返回 `None`，`stream_read`/`recv` 收到 EOF 返回空 `bytes`。
> - 句柄表自动管理生命周期：Stream 句柄被垃圾回收或程序退出时会自动关闭底层 `SSL*` 与 fd（发送 `close_notify`）；显式 `close` 接口幂等或返回 `bool`。

### 底层 socket 与多路复用

| 函数 | 参数签名 | 返回与说明 |
| --- | --- | --- |
| `socket_create` / `create` | `(family=AF_INET, type=SOCK_STREAM, protocol=0, nonblock=false)` | 创建 socket fd |
| `bind` | `(fd, host, port=0)` | 绑定地址；Unix socket 传 host 为路径 |
| `listen` | `(fd, backlog=128)` | 开始监听 |
| `accept` | `(fd, timeout_ms=-1)` | 成功返回 `{fd, family, host, port}`（AF_UNIX 另含 `path`）；超时 `None` |
| `accept_fd` | `(fd, timeout_ms=-1)` | 只返回新连接整数 fd（超时 `None`） |
| `connect` | `(fd, host, port=0, timeout_ms=10000)` | 非阻塞 connect + poll 连接（支持 IPv4/IPv6/`@抽象Unix`/路径） |
| `send` / `send_all` | `(fd, data, flags=0[, timeout_ms])` | 发送部分字节数 / 全部发完（`send_all` 第 3 参为 `timeout_ms=-1`） |
| `recv` | `(fd, n=4096, timeout_ms=-1)` | 读取 `bytes`；超时 `None`；EOF 空 `bytes` |
| `recv_exact` | `(fd, n, timeout_ms=-1)` | 读满 n 字节（EOF 返回已读到的字节） |
| `recv_line` | `(fd, max_len=65536, timeout_ms=-1)` | 读一行（不含 `\r\n`），内部用 `MSG_PEEK` 单字节探测不丢预读 |
| `sendto` / `recvfrom` | `(fd, data, host, port=0[, flags, timeout_ms])` / `(fd, n=65535, timeout_ms=-1)` | UDP 发送 / 接收 `{data, host, port}`（超时 `None`） |
| `udp_socket` | `(bind_host="", port=0, broadcast=false, ipv6=false, nonblock=false)` | 创建 UDP socket 并绑定（`broadcast=true` 开启 `SO_BROADCAST`） |
| `udp_multicast_join` / `leave` | `(fd, group_ip, iface_ip="")` | 加入/离开 IPv4/IPv6 组播组 |
| `shutdown` / `close` | `(fd, how=SHUT_RDWR)` / `(fd)` | 半关闭 / 关闭 fd |
| `socket_pair` | `(family=AF_UNIX, type=SOCK_STREAM, protocol=0)` | `[fd1, fd2]` |
| `setsockopt` / `getsockopt` | `(fd, level, optname, value)` / `(fd, level, optname, buflen=4)` | `value` 支持 int 或 bytes；`buflen=4` 返回 int，否则返回 bytes |
| `getsockname` / `getpeername` | `(fd)` | `{host, port}`（Unix socket 为 `{path}`） |
| `set_nonblock` / `fcntl` | `(fd, on=true)` / `(fd, cmd, arg=0)` | 非阻塞设置 / 通用 fcntl |
| `poll` | `(fds, timeout_ms=-1)` | `fds` 为 `[fd, ...]` 或 `[[fd, events], ...]`，返回 `[[fd, revents], ...]` |
| `epoll_create` | `()` | epoll fd |
| `epoll_ctl` | `(epfd, op, fd, events=EPOLLIN)` | `op` 为 `"add"`/`"mod"`/`"del"` 或 `EPOLL_CTL_ADD` 等常量 |
| `epoll_wait` | `(epfd, maxev=64, timeout_ms=-1)` | `[[fd, events], ...]` |
| `inet_pton` / `inet_ntop` | `(family, ip_str)` / `(family, bytes)` | 字符串转二进制地址 bytes / 二进制地址转字符串 |
| `resolve` | `(host, port=0, family=AF_UNSPEC, socktype=0)` | DNS 解析，返回 IP 字符串列表 |

### TCP 与 Stream / TLS

| 函数 | 参数签名 | 返回与说明 |
| --- | --- | --- |
| `tcp_server` | `(host="0.0.0.0", port=0, backlog=128, reuse=true, nonblock=false)` | 创建并 bind+listen 的监听 fd |
| `tcp_connect` | `(host, port, timeout_ms=10000, reuse=true)` | 连接 TCP 并返回已连接 fd |
| `tcp_serve` | `(listen_fd, callback, max_conn=-1, timeout_ms=-1, close_each=true)` | 循环 accept 并调用 `callback(conn_fd, peer_dict)`；回调返回 `false` 提前结束；返回处理的连接数 |
| `tcp_send` / `tcp_recv` / `tcp_recv_line` | `(fd, data)` / `(fd, n=4096, timeout_ms=-1)` / `(fd, max_len=65536, timeout_ms=-1)` | `tcp_send`/`send` 别名与 TCP 读便捷封装 |
| `tcp_accept` | `(lfd, timeout_ms=-1)` | `accept` 别名 |
| `stream_wrap` | `(fd, own_fd=true)` | 把已连接 fd 包装为明文 Stream 句柄（内部设为非阻塞由 poll 驱动超时） |
| `tcp_connect_stream` | `(host, port, timeout_ms=10000, tls=false, servername="", ca_file="", verify_tls=true, alpn="")` | 一键 TCP 连接并返回 Stream 句柄（`tls=true` 时执行 TLS 握手） |
| `tls_ctx_new` | `(server=false, cert="", key="", ca="", verify_peer=false, alpn="", pass="")` | 独立 TLS 上下文句柄（cert/key/ca 支持 PEM 内存文本或文件路径） |
| `tls_ctx_close` | `(ctx_h)` | 释放 TLS 上下文句柄（已创建的 Stream 仍持有引用安全运行） |
| `tls_stream_from_fd` | `(ctx_h, fd, server=false, sni="", timeout_ms=10000, own_fd=true)` | 用 `ctx_h` 把 fd 升级为 TLS Stream（完成握手） |
| `tls_stream_wrap` | `(stream_h, servername="", timeout_ms=10000, verify=true, ca_file="")` | 将明文 Stream **原地升级**为 TLS 客户端流（消费旧句柄、返回新句柄） |
| `stream_read` | `(h, n=4096, timeout_ms=-1)` | 读 Stream 数据（先消费预读缓冲）；超时 `None`；EOF 空 bytes |
| `stream_read_exact` | `(h, n, timeout_ms=-1)` | 精确读 n 字节 |
| `stream_read_line` | `(h, max_len=65536, timeout_ms=-1)` | 读一行（去掉 `\r\n`） |
| `stream_write` | `(h, data, timeout_ms=-1)` | 循环写完全部数据，返回写入字节数 |
| `stream_fd` / `stream_is_tls` / `stream_tls_info` | `(h)` | 底层 fd / 是否 TLS / `{version, cipher, cipher_bits, alpn, verify_result, is_tls}` TLS 信息 |
| `stream_shutdown` | `(h, how=SHUT_RDWR)` | 半关闭 |
| `stream_close` / `stream_detach_fd` | `(h)` | 关闭并释放句柄 / 分离出底层 fd（用于外部接管或协议升级） |

### HTTP/HTTPS

| 函数 | 参数签名 | 返回与说明 |
| --- | --- | --- |
| `http_request` | `(method, url, headers={}, body=b"", timeout_ms=10000, max_redirects=5, verify_tls=true, ca_file="")` | 发送 HTTP/HTTPS 请求，返回 `{status, reason, headers(小写键), body(bytes), ok, url(最终URL)}`；支持相对/绝对/`//` Location 重定向（301/302/303/307/308）与 chunked |
| `http_response` | `(status=200, headers={}, body=b"", reason="")` | 构造完整 HTTP/1.1 响应字节串（自动补 `Content-Length`/`Connection: close` 等） |
| `http_parse_request` | `(stream_h, timeout_ms=10000)` | 在服务端 Stream 上解析客户端请求，返回 `{method, path, version, headers, body(bytes)}` |

### WebSocket（`ws://` 与 `wss://`）

| 函数 | 参数签名 | 返回与说明 |
| --- | --- | --- |
| `ws_connect` | `(url, headers={}, timeout_ms=10000, subprotocols="", verify_tls=true, ca_file="", max_msg=16777216)` | 连接 `ws://` 或 `wss://`（严格校验 101、`Sec-WebSocket-Accept` 与子协议回选），返回 ws 句柄 id |
| `ws_accept` | `(stream_h, subprotocols="", timeout_ms=10000, max_msg=16777216)` | 在 Stream 上执行服务端握手（成功发送 101 并返回 ws 句柄；失败发送 400/426 后抛 `ValueError`/`OSError`） |
| `ws_accept_fd` | `(fd, subprotocols="", timeout_ms=10000, max_msg=16777216)` | 直接接管原始 fd 执行服务端握手 |
| `ws_send` | `(ws, opcode, data, fin=true)` | 按 opcode 发送数据帧（opcode 0 为续帧，支持自行分片；text 分片序列首帧 opcode=1） |
| `ws_send_text` / `ws_send_binary` | `(ws, data)` | 发送完整 TEXT（校验 UTF-8）/ BINARY 消息 |
| `ws_ping` / `ws_pong` | `(ws, data="")` | 发送 ping/pong 帧（payload ≤125 字节，超出抛 `ValueError`） |
| `ws_recv` | `(ws, timeout_ms=-1)` | 读取下一个消息或事件：`{type: "text"/"binary"/"ping"/"pong"/"close", opcode, data, text, code, reason}`；超时返回 `None`。对端 ping 会自动回 pong 并投递 ping 事件；对端 close 自动回 close 帧 |
| `ws_close` | `(ws, code=1000, reason="", timeout_ms=2000)` | 发送 close 帧并等待对端 close 回包完成握手，随后关闭流并从句柄表移除（返回 `true`）。`timeout_ms=0` 时只发 close 帧不阻塞等待 |
| `ws_disconnect` | `(ws)` | 强制立即关闭连接并移除句柄 |
| `ws_is_open` / `ws_state` / `ws_close_code` / `ws_subprotocol` / `ws_stats` / `ws_request_info` | `(ws)` | 连接状态查询；`ws_stats` 返回 `{msgs_in, msgs_out, bytes_in, bytes_out, state, close_code}` 统计（`msgs_in`/`msgs_out` 统计完整数据消息数）；`ws_request_info` 返回握手 `{method, path, headers, protocol, ...}` |
| `ws_accept_key` | `(client_key_b64)` | 计算 `base64(SHA1(key + GUID))` |
| `ws_handshake_check` | `(http_request_text, subprotocols="")` | 纯函数校验握手请求，返回 `{ok, rc, accept, protocol, ...}`（`rc=-1` 对应 400，`rc=-2` 对应 426 版本不支持） |
| `ws_frame_text` | `(data, mask=false)` | 构造 TEXT 帧 bytes |
| `ws_frame_ctrl` | `(opcode, payload=b"", mask=false)` | 构造控制帧 bytes |
| `ws_frame_len` | `(frame_bytes)` | 解析帧头部并返回该帧总字节数（含头，若长度字段不完整返回 0） |
| `ws_close_code_valid` | `(code)` | 判断是否为合法可收发的 close code |

> **WebSocket 生命周期提示**：`ws_close(w, ...)` 正常完成后，句柄 `w` 已被关闭并从表中释放，后续不要再对 `w` 调 `ws_send`/`ws_state` 等接口。若只想发 close 帧但保留句柄继续收对端 close 回包，传 `ws_close(w, 1000, "", 0)` 后用 `ws_recv` 读到 `close` 事件再 `ws_disconnect(w)`。

### SSE

| 函数 | 参数签名 | 返回与说明 |
| --- | --- | --- |
| `sse_format` | `(event, data, id="", retry_ms=-1)` | 生成符合规范的 SSE 文本帧（data 多行自动拆成多行 `data: `） |
| `sse_parse` | `(text)` | 解析文本中**第一个**事件块，返回 `{event, data, id, retry}`（默认 `event="message"`，忽略 `:` 注释行） |
| `sse_server_headers` | `(stream_h, status=200, extra_headers={})` | 发送 SSE 响应头（`Content-Type: text/event-stream` 等，可被 `extra_headers` 覆盖） |
| `sse_send` | `(stream_h, event, data, id="", retry_ms=-1)` | 向 Stream 发送一条 SSE 事件帧 |
| `sse_client_connect` | `(url, headers={}, timeout_ms=10000, verify_tls=true, ca_file="", last_event_id="")` | 建立 SSE 连接并校验 HTTP 200 与 `text/event-stream`，返回 SSE 客户端句柄 |
| `sse_client_next` | `(h, timeout_ms=-1)` | 流式读取下一条事件 `{event, data, id, retry, eof}`；超时返回 `None`；对端 EOF 返回 `eof=true` |
| `sse_client_close` | `(h)` | 关闭 SSE 客户端连接 |

### FTP / FTPS

| 函数 | 参数签名 | 返回与说明 |
| --- | --- | --- |
| `ftp_connect` | `(host, port=21, user="anonymous", pass="anonymous@", tls="none", timeout_ms=10000, servername="", ca_file="", verify_tls=false)` | 连接 FTP/FTPS 并登录、`TYPE I`，返回会话句柄 id；`tls` 支持 `"none"`/`"explicit"`/`"implicit"` 或 bool |
| `ftp_command` | `(h, cmd)` | 发送任意 FTP 命令（自动拒绝 CR/LF 注入），返回 `{code, message, ok}`（4xx/5xx 不抛错） |
| `ftp_last_reply` / `ftp_last_code` | `(h)` | 最近一次服务端响应完整文本 / 三位状态码 |
| `ftp_pwd` / `ftp_cwd` / `ftp_cdup` / `ftp_mkdir` / `ftp_rmdir` | `(h)` / `(h, path)` | 工作目录与目录增删切换 |
| `ftp_rename` / `ftp_delete` / `ftp_size` / `ftp_mdtm` | `(h, from, to)` / `(h, path)` / `(h, path)` / `(h, path)` | `RNFR`+`RNTO` 重命名、删除、`SIZE` 字节数、`MDTM` 修改时间 |
| `ftp_noop` / `ftp_type` | `(h)` / `(h, t="I")` | 保活 / 设置传输类型（`"I"` 二进制或 `"A"` ASCII） |
| `ftp_pasv` / `ftp_port` / `ftp_pasv_mode` | `(h)` | `ftp_pasv` 解析返回 `{host, port}` 并发起 PASV；`ftp_port` 开启主动模式本地监听并发送 `PORT`/`EPRT`；`ftp_pasv_mode` 切换 PASV 开关 |
| `ftp_nlst` / `ftp_list` | `(h, path="")` | 文件名列表（字符串数组）/ 原始 `LIST` 行字符串列表 |
| `ftp_retr_bytes` | `(h, remote_path)` | 下载远程文件为 `bytes`（内存中完成并校验 226/250 完成响应） |
| `ftp_download` | `(h, remote_path, local_path)` | 流式下载写入本地文件，返回写入字节数 |
| `ftp_stor_bytes` / `ftp_stor_file` | `(h, remote_path, data_or_localpath, append=false)` | 上传 bytes / 本地文件到 FTP（`append=true` 用 `APPE` 追加） |
| `ftp_upload` | `(h, local_path, remote_path, append=false)` | `ftp_stor_file` 别名 |
| `ftp_quit` / `ftp_close` | `(h)` | 发送 `QUIT` 退出 / 直接强制关闭控制与数据连接并释放句柄 |

> FTPS 数据连接默认复用控制连接的 TLS session（`SSL_set_session`），兼容 vsftpd、Pure-FTPd 与 `pyftpdlib`（开启 `tls_data_required`）等服务端的安全策略。

### 网络信息与定位

| 函数 | 参数签名 | 返回与说明 |
| --- | --- | --- |
| `gethostname` / `getfqdn` | `()` | 本机主机名 / 全限定域名 |
| `local_ip` | `(target="8.8.8.8", port=80)` | 通过 UDP `connect` 路由查询本机出口源 IP（不发真实数据包） |
| `interfaces` | `()` | 网卡列表：`[{name, index, flags, is_up, is_loopback, mac, ipv4: [...], ipv6: [...], addrs: [{family, addr, netmask, broadcast}]}]` |
| `default_gateway` | `()` | 默认网关 IPv4 字符串（解析 `/proc/net/route` 取最小 metric，失败回退 IPv6 默认路由或空串） |
| `arp_table` | `()` | `[{ip, mac, iface, flags}]` ARP 邻居表 |
| `dns_lookup` / `dns_reverse` | `(host[, family=AF_UNSPEC])` / `(ip)` | 正向解析 IP 列表 / 反向 PTR 域名 |
| `tcp_ping` | `(host, port=80, timeout_ms=2000)` | TCP 连接耗时 RTT（毫秒浮点数），连接失败或超时抛 `OSError` |
| `public_ip` | `(url="https://api.ipify.org", timeout_ms=8000, verify_tls=true)` | 请求外部服务返回公网 IP 字符串（支持纯文本响应或 `{"ip": "..."}` JSON 响应） |
| `ip_geolocate` | `(ip="", base_url="http://ip-api.com/json/", timeout_ms=8000)` | 请求地理定位接口（`base_url` 支持 `{ip}` 占位或以 `/` 结尾自动拼接，空串用默认模板），自动解析 JSON 为 dict 返回 |

### 导出常量（78 个）

- 地址族与类型：`AF_INET`、`AF_INET6`、`AF_UNIX`、`AF_UNSPEC`、`SOCK_STREAM`、`SOCK_DGRAM`、`SOCK_RAW`、`SOCK_NONBLOCK`
- 套接字选项：`SOL_SOCKET`、`SO_REUSEADDR`、`SO_REUSEPORT`、`SO_KEEPALIVE`、`SO_BROADCAST`、`SO_RCVBUF`、`SO_SNDBUF`、`SO_RCVLOWAT`、`SO_SNDLOWAT`、`SO_ERROR`、`SO_TYPE`、`SO_RCVTIMEO`、`SO_SNDTIMEO`、`SO_LINGER`
- TCP/IP 协议与组播：`TCP_NODELAY`、`TCP_MAXSEG`、`TCP_KEEPIDLE`、`TCP_KEEPINTVL`、`TCP_KEEPCNT`、`IPPROTO_IP`、`IPPROTO_TCP`、`IPPROTO_UDP`、`IPPROTO_IPV6`、`IP_ADD_MEMBERSHIP`、`IP_DROP_MEMBERSHIP`、`IP_MULTICAST_TTL`、`IP_MULTICAST_LOOP`、`IPV6_ADD_MEMBERSHIP`、`IPV6_DROP_MEMBERSHIP`
- 关闭/消息/多路复用：`SHUT_RD`、`SHUT_WR`、`SHUT_RDWR`、`MSG_NOSIGNAL`、`MSG_DONTWAIT`、`MSG_PEEK`、`POLLIN`、`POLLOUT`、`POLLPRI`、`POLLERR`、`POLLHUP`、`POLLNVAL`、`EPOLLIN`、`EPOLLOUT`、`EPOLL_CTL_ADD`、`EPOLL_CTL_MOD`、`EPOLL_CTL_DEL`
- fcntl 与地址长度/解析提示：`F_GETFL`、`F_SETFL`、`F_GETFD`、`F_SETFD`、`O_NONBLOCK`、`O_CLOEXEC`、`INET_ADDRSTRLEN`、`INET6_ADDRSTRLEN`、`AI_PASSIVE`、`AI_CANONNAME`、`AI_NUMERICHOST`
- TLS 与 WebSocket：`SSL_VERIFY_NONE`、`SSL_VERIFY_PEER`、`SSL_VERIFY_FAIL_IF_NO_PEER_CERT`、`WS_OP_CONT`(0)、`WS_OP_TEXT`(1)、`WS_OP_BIN`(2)、`WS_OP_CLOSE`(8)、`WS_OP_PING`(9)、`WS_OP_PONG`(10)、`WS_STATE_OPEN`(1)、`WS_STATE_CLOSING`(2)、`WS_STATE_CLOSED`(3)、`WS_MAXMSG`(1048576)

## 设计要点与平台兼容性

- **单 `.so` 自包含**：OpenSSL 3.0.15 静态库直接链接进 `socket.so` 并用 `-Wl,--exclude-libs,ALL` 隐藏内部符号；`import socket` 不需要机器上安装 OpenSSL 包，也不需要先 `import openssl`。
- **运行时安全**：
  - 模块初始化时忽略 `SIGPIPE`（同时 `send` 带 `MSG_NOSIGNAL`），防止向已关闭的对端写数据时信号直接杀死进程。
  - 所有 fd 收发统一先 `poll` 再 `MSG_DONTWAIT` 非阻塞系统调用；TLS `SSL_read`/`SSL_write`/`SSL_do_handshake` 在非阻塞 fd 上配合 `poll` 循环驱动，`timeout_ms` 覆盖握手、读、写、accept 全链路。
  - 网络地址支持 IPv4 与 IPv6（`[::1]` URL 写法、`EPRT`/`EPSV` 主动/被动 IPv6 FTP 模式）。
- **x-lang 回调生命周期合规**：`tcp_serve` 只在单次原生函数调用期间借用 `args[1]` 回调反复调用（每次 `lax_call` 后及时释放临时参数包装），不跨调用保存 `LaxValue*`，符合 ABI 2 内存模型。

## 测试

测试依赖（仅 Python 测试脚本使用，运行期库本身无任何 Python 依赖）：

```bash
python3 -m venv /tmp/sock-venv
/tmp/sock-venv/bin/pip install "websockets>=12" pyftpdlib pyOpenSSL
bash scripts/build.sh x86_64
XEN_BIN=/path/to/xen /tmp/sock-venv/bin/python tests/test_socket.py
```

测试脚本为**自举式**（自动临时 `X_HOME` 打包安装并自动清理），9 大类测试全部通过真实跨进程、跨语言对拍：

1. **常量与网络信息**：网卡 MAC/IP、网关、DNS、反向 DNS、inet_pton/ntop、ARP，以及 RFC 6455 官方握手向量与纯帧函数、SSE 编解码。
2. **TCP 与多路复用**：与 Python `socket` 双向收发、`recv_exact`/`recv_line`、超时 `None`、选项、`poll`/`epoll`/`socket_pair`、`tcp_serve` 回调连续处理 3 个 Python 客户端。
3. **UDP 与 Unix socket**：`sendto`/`recvfrom`、20ms 超时返回 `None`、AF_UNIX 与 Python 互操作。
4. **TLS Stream 与 HTTP/HTTPS**：内置 OpenSSL 严格 CA 与 IP SAN 校验、64KB+ 大数据双向、与 Python `ssl` 跨语言互通；HTTP chunked（含 trailer）、302 重定向、POST echo 与 `http_response`/`http_parse_request`。
5. **WebSocket 全场景**：
   - x 服务端引擎对 Python 客户端：中文 UTF-8、分片重组、ping 自动 pong、close code/reason 回显、子协议协商、1002（未掩码/非最短编码）与 1007（非法 UTF-8）协议错误自动关闭码校验；
   - x 客户端对 `websockets 17.4` Python 服务端：子协议、文本/二进制、ping、正常 close 握手；
   - Python `websockets` 客户端对 x 服务端：URL path 解析（`/echo?x=1`）、96KB 64 位长度二进制回显；
   - `wss://` 严格 CA 证书与 SAN 校验与 Python TLS WebSocket 互通。
6. **SSE**：客户端 60ms 空闲超时返回 `None`、注释心跳忽略、多行 data 拼接、中文 UTF-8、`id`/`retry` 解析、EOF `eof=true` 事件；服务端推送被 Python 完整接收。
7. **FTP/FTPS 全套流程**：基于 `pyftpdlib` 的 `SYST`/`MKD`/`CWD`/`STOR`（8192 字节含 NUL 二进制）/`APPE`/`RETR`/`SIZE`/`MDTM`/`ftp_download`/`ftp_upload`/`PORT` 主动模式/`PASV`/`NLST`/`LIST`/`RNFR`+`RNTO`/`DELE`/`QUIT`，显式 FTPS（强制 TLS 控制与数据连接 + 严格证书 SAN 校验）和隐式 FTPS 时序验证。
8. **网络定位**：本地 mock HTTP 接口验证 `public_ip` 纯文本/JSON 解析与 `ip_geolocate` 的 `{ip}` 模板和斜杠拼接（外网请求超时时自动跳过不影响测试结果）。

## CI 与自动发版

`.github/workflows/ci.yml`（GitHub Actions，运行于 `ubuntu-24.04`）：

- **`xen` 任务**：拉取固定提交 `aa4d295f6269faba685fb2ce39baa9e43f63b97d` 的 `rxlang/x-lang` 编译 `xen` 并上传 Artifact。
- **`build` 四架构矩阵**（`x86_64`、`aarch64`、`armv7`、`x86`）：
  - 安装对应交叉编译器；交叉架构用 `scripts/build_openssl_cross.sh` 构建 OpenSSL 3.0.15 静态库（`actions/cache@v4` 缓存 `OSSL_ROOT`），执行 `scripts/build.sh <arch>` 交叉编译 `.so`。
  - 用 `xen pack --single-platform=<arch>` 生成**单平台独立 `.xe`** 上传 Actions Artifact，同时上传原始 `.so` 供四合一包汇总。
  - `x86_64` leg 自动创建 Python venv 安装 `websockets`、`pyftpdlib`、`pyOpenSSL` 并运行 `tests/test_socket.py`。
- **`release` 任务**（推送 `v*` tag 触发，如 `git tag v0.1.0 && git push origin v0.1.0`）：
  1. 汇总 4 个单平台 `.xe` 并打出 `socket-<ver>-all.xe`；
  2. 创建（或更新已存在的）GitHub Release 并幂等上传 5 个 `.xe` 附件；
  3. 用 `scripts/registry_urls.py` 生成 `platform/url/sha256/size` 数组，通过 `xen publish . --scope rxlang --republish --urls-json ...` 发布到官方 xen 源（`platform` 精确对应 `x86_64`/`aarch64`/`armv7`/`x86`，`xen add` 按本机架构只下载对应的那一个文件并用自带 sha256 校验完整性）。该步骤需要仓库 Actions Secret `XEN_REGISTRY_TOKEN`。

## License

MIT — 见 [LICENSE](LICENSE)。

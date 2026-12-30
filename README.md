# socket — 纯 C++17 网络库

[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

`socket` 是完整的网络编程静态库，使用 **C++17** 编写，底层基于 POSIX socket + OpenSSL 3，无其它第三方运行时依赖（仅随仓库附带单头文件 `nlohmann/json`）。

## 功能一览

- **底层 socket**：TCP / UDP / Unix domain socket / `socketpair`、`bind`/`listen`/`accept`/`connect`、`poll` / `epoll`、非阻塞与超时控制。
- **TLS**：TLS 客户端/服务端 Stream、内存 BIO 会话、证书校验与 SNI。
- **WebSocket**：完整 `ws://` 与 `wss://` 握手、帧编解码、分片与关闭帧。
- **HTTP / HTTPS**：`http_request` 及流式请求/响应处理、自定义 Header 与超时。
- **SSE**：Server-Sent Events 事件流解析。
- **FTP / FTPS**：登录、目录列举、上传/下载与被动模式。
- **网络信息**：网络接口枚举、IP/DNS 解析与公网定位辅助。
- 共 **78 个平台常量**（`get_const(name)` 可按名查询）。

## 构建

要求：C++17 编译器、Linux glibc、OpenSSL 3 开发库（`libssl-dev` / `openssl-devel`）。

```bash
make              # 生成 build/libsocket.a
make test         # 编译并运行 tests/test.cpp
make examples     # 编译 examples/cpp_demo.cpp 并可用 ./build/demo_socket 运行
make clean
```

链接时加上 `-lssl -lcrypto -lpthread`：

```bash
g++ -std=c++17 -Iinclude -Ithird_party your_app.cpp build/libsocket.a -lssl -lcrypto -lpthread -o your_app
```

## C++ 用法

只需包含门面头文件 `socket.hpp`：

```cpp
#include "socket.hpp"
#include <cassert>

int main() {
    socket_cpp::init();  // 忽略 SIGPIPE，初始化 OpenSSL
    auto pair = socket_cpp::call("socket_pair",
        {socket_cpp::Value((int64_t)1), socket_cpp::Value((int64_t)1)});
    int64_t a = (*pair.arr)[0].i, b = (*pair.arr)[1].i;

    socket_cpp::call("send_all", {socket_cpp::Value(a), socket_cpp::Value(std::string("ping\n"))});
    auto line = socket_cpp::call("recv_line",
        {socket_cpp::Value(b), socket_cpp::Value((int64_t)4096), socket_cpp::Value((int64_t)3000)});
    assert(line.s == "ping");

    socket_cpp::call("close", {socket_cpp::Value(a)});
    socket_cpp::call("close", {socket_cpp::Value(b)});
}
```

| API | 说明 |
| --- | --- |
| `socket_cpp::call(name, args)` | 按函数名调用导出函数，返回 `xw::Val`；未知函数抛 `xw::NativeError("ValueError", ...)` |
| `socket_cpp::entries()` | 全部 `(函数名, 函数指针)` 导出表 |
| `socket_cpp::consts()` | 全部 `(常量名, int64_t 值)` 平台常量表，首次调用时通过 `get_const` 解析并缓存 |
| `socket_cpp::init()` | 库初始化（幂等：忽略 SIGPIPE、调用 `OPENSSL_init_ssl`） |

`xw::Val` 支持 `none` / `bool` / `int` / `float` / `str` / `list` / `dict` / `tuple` / `bytes`，容器使用 `shared_ptr` 共享；系统调用失败抛 `xw::NativeError`（`type` 为 `OSError` / `TypeError` / `ValueError` 等）。所有函数均为**位置参数**，可选参数需从前往后连续传入；超时参数默认 `-1` 表示无限等待。

## 与 x-lang 的关系

这三个原生库（`fiso` / `socket` / `openssl`）的同一份 C++ 实现也已直接编入 [x-lang](https://github.com/rxlang/x-lang) 的 `xen` 内置标准库，在 x 代码中可直接 `import socket` 使用，无需安装 xen 包。本仓库则把实现独立出来，作为纯 C++17 库供其它 C++ 项目直接静态链接使用。

## License

MIT

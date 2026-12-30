#pragma once
// socket.hpp - socket 纯 C++17 库的门面头文件
#include "xwrap.hpp"

#include <cstdint>
#include <string>
#include <utility>
#include <vector>

// 核心库入口（由 src/socket.cpp 实现）
const std::vector<std::pair<const char*, XwNativeFn>>& socketNativeEntries();
void socketNativeInit();

namespace socket_cpp {

using Value = xw::Val;
using NativeFn = XwNativeFn;
using EntryList = std::vector<std::pair<const char*, NativeFn>>;

// 导出函数表
inline const EntryList& entries() { return ::socketNativeEntries(); }

// 库初始化（忽略 SIGPIPE、初始化 OpenSSL 等；可重复调用）
inline void init() {
    ::socketNativeInit();
}

// 按函数名调用；未知函数抛 xw::NativeError("ValueError", ...)
inline Value call(const char* fnName, std::vector<Value> args) {
    NativeFn fn = nullptr;
    for (auto& [n, f] : entries()) {
        if (n && std::string(n) == fnName) { fn = f; break; }
    }
    if (!fn) throw xw::NativeError("ValueError", std::string("未知函数: ") + (fnName ? fnName : ""));
    std::vector<XwVal*> ptrs;
    ptrs.reserve(args.size());
    for (auto& a : args) ptrs.push_back(new xw::Val(std::move(a)));
    XwVal* ret = fn(nullptr, ptrs.data(), (int)ptrs.size(), nullptr);
    for (auto* p : ptrs) delete p;
    Value out = ret ? std::move(*ret) : Value();
    delete ret;
    return out;
}

// 平台常量表（共 78 项），通过 get_const 延迟解析并缓存
inline const std::vector<std::pair<const char*, int64_t>>& consts() {
    static std::vector<std::pair<const char*, int64_t>> table = {
        {"AF_INET", 0},
        {"AF_INET6", 0},
        {"AF_UNIX", 0},
        {"AF_UNSPEC", 0},
        {"SOCK_STREAM", 0},
        {"SOCK_DGRAM", 0},
        {"SOCK_RAW", 0},
        {"SOCK_NONBLOCK", 0},
        {"SOL_SOCKET", 0},
        {"SO_REUSEADDR", 0},
        {"SO_REUSEPORT", 0},
        {"SO_KEEPALIVE", 0},
        {"SO_BROADCAST", 0},
        {"SO_RCVBUF", 0},
        {"SO_SNDBUF", 0},
        {"SO_RCVLOWAT", 0},
        {"SO_SNDLOWAT", 0},
        {"SO_ERROR", 0},
        {"SO_TYPE", 0},
        {"SO_RCVTIMEO", 0},
        {"SO_SNDTIMEO", 0},
        {"SO_LINGER", 0},
        {"TCP_NODELAY", 0},
        {"TCP_MAXSEG", 0},
        {"TCP_KEEPIDLE", 0},
        {"TCP_KEEPINTVL", 0},
        {"TCP_KEEPCNT", 0},
        {"IPPROTO_IP", 0},
        {"IPPROTO_TCP", 0},
        {"IPPROTO_UDP", 0},
        {"IPPROTO_IPV6", 0},
        {"IP_ADD_MEMBERSHIP", 0},
        {"IP_DROP_MEMBERSHIP", 0},
        {"IP_MULTICAST_TTL", 0},
        {"IP_MULTICAST_LOOP", 0},
        {"IPV6_ADD_MEMBERSHIP", 0},
        {"IPV6_DROP_MEMBERSHIP", 0},
        {"SHUT_RD", 0},
        {"SHUT_WR", 0},
        {"SHUT_RDWR", 0},
        {"MSG_NOSIGNAL", 0},
        {"MSG_DONTWAIT", 0},
        {"MSG_PEEK", 0},
        {"POLLIN", 0},
        {"POLLOUT", 0},
        {"POLLPRI", 0},
        {"POLLERR", 0},
        {"POLLHUP", 0},
        {"POLLNVAL", 0},
        {"EPOLLIN", 0},
        {"EPOLLOUT", 0},
        {"EPOLL_CTL_ADD", 0},
        {"EPOLL_CTL_MOD", 0},
        {"EPOLL_CTL_DEL", 0},
        {"F_GETFL", 0},
        {"F_SETFL", 0},
        {"F_GETFD", 0},
        {"F_SETFD", 0},
        {"O_NONBLOCK", 0},
        {"O_CLOEXEC", 0},
        {"INET_ADDRSTRLEN", 0},
        {"INET6_ADDRSTRLEN", 0},
        {"AI_PASSIVE", 0},
        {"AI_CANONNAME", 0},
        {"AI_NUMERICHOST", 0},
        {"SSL_VERIFY_NONE", 0},
        {"SSL_VERIFY_PEER", 0},
        {"SSL_VERIFY_FAIL_IF_NO_PEER_CERT", 0},
        {"WS_OP_CONT", 0},
        {"WS_OP_TEXT", 0},
        {"WS_OP_BIN", 0},
        {"WS_OP_CLOSE", 0},
        {"WS_OP_PING", 0},
        {"WS_OP_PONG", 0},
        {"WS_STATE_OPEN", 0},
        {"WS_STATE_CLOSING", 0},
        {"WS_STATE_CLOSED", 0},
        {"WS_MAXMSG", 0},
    };
    static bool resolved = false;
    if (!resolved) {
        init();
        resolved = true;
        for (auto& [k, v] : table) {
            Value r = call("get_const", {Value(std::string(k))});
            if (r.isInt()) v = r.i;
        }
    }
    return table;
}

} // namespace socket_cpp

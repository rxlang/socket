// socket 纯 C++17 示例：无需 x-lang，直接链接 libsocket.a
#include "socket.hpp"
#include <cassert>
#include <iostream>

int main() {
    socket_cpp::init();
    std::cout << "socket version: " << socket_cpp::call("version", {}).s << "\n";
    std::cout << "consts: " << socket_cpp::consts().size()
              << ", AF_INET=" << socket_cpp::call("get_const", {socket_cpp::Value(std::string("AF_INET"))}).i << "\n";

    // socketpair 双工通信
    auto pair = socket_cpp::call("socket_pair", {socket_cpp::Value((int64_t)1), socket_cpp::Value((int64_t)1)});
    assert(pair.tag == socket_cpp::Value::LIST && pair.arr->size() == 2);
    int64_t a = (*pair.arr)[0].i, b = (*pair.arr)[1].i;
    assert(socket_cpp::call("send_all", {socket_cpp::Value(a), socket_cpp::Value(std::string("hello from C++ socket\n"))}).i == 22);
    auto got = socket_cpp::call("recv_line", {socket_cpp::Value(b), socket_cpp::Value((int64_t)4096), socket_cpp::Value((int64_t)3000)});
    assert(got.tag == socket_cpp::Value::STR && got.s == "hello from C++ socket");
    socket_cpp::call("close", {socket_cpp::Value(a)});
    socket_cpp::call("close", {socket_cpp::Value(b)});

    std::cout << "CPP-SOCKET-OK\n";
    return 0;
}

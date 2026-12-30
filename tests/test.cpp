// socket 纯 C++17 单元测试
#include "socket.hpp"
#include <cassert>
#include <iostream>

int main() {
    socket_cpp::init();
    assert(socket_cpp::call("version", {}).s == "0.1.0");
    assert(socket_cpp::call("get_const", {socket_cpp::Value(std::string("AF_INET"))}).i == 2);
    assert(socket_cpp::call("get_const", {socket_cpp::Value(std::string("SOCK_STREAM"))}).i == 1);
    assert(socket_cpp::consts().size() == 78);

    auto pair = socket_cpp::call("socket_pair", {socket_cpp::Value((int64_t)1), socket_cpp::Value((int64_t)1)});
    int64_t a = (*pair.arr)[0].i, b = (*pair.arr)[1].i;
    assert(socket_cpp::call("send_all", {socket_cpp::Value(a), socket_cpp::Value(std::string("native sock\n"))}).i == 12);
    auto got = socket_cpp::call("recv_line", {socket_cpp::Value(b), socket_cpp::Value((int64_t)4096), socket_cpp::Value((int64_t)3000)});
    assert(got.tag == socket_cpp::Value::STR && got.s == "native sock");
    socket_cpp::call("close", {socket_cpp::Value(a)});
    socket_cpp::call("close", {socket_cpp::Value(b)});

    std::cout << "SOCKET TEST PASSED\n";
    return 0;
}

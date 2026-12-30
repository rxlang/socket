// xwrap.hpp - 纯 C++17 动态值与系统调用适配层（自包含，无外部运行时依赖）
//
// 提供 xw::Val（支持 none/bool/int/float/str/list/dict/tuple/bytes）、结构化异常
// xw::NativeError、句柄表、fd/超时工具，以及对 nlohmann::json 的转换。
// 库实现函数使用统一的 XwVal* / XwVM* / XwNativeFn 签名，C++ 调用方建议通过
// 各库门面头文件（fiso.hpp / socket.hpp / openssl.hpp）使用，无需直接操作这些类型。
#pragma once

#include <cerrno>
#include <chrono>
#include <cstdint>
#include <cstring>
#include <fcntl.h>
#include <functional>
#include <memory>
#include <mutex>
#include <poll.h>
#include <stdexcept>
#include <string>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <unistd.h>
#include <unordered_map>
#include <utility>
#include <vector>
#include <nlohmann/json.hpp>

// ===================== 独立 C++ 模式：宿主无关的值类型 =====================
namespace xw {

// 原生库抛出的结构化错误，C++ 调用方可 catch 并按 type 区分（OSError / ValueError 等）。
struct NativeError : std::runtime_error {
    std::string type;
    NativeError(const std::string& t, const std::string& m)
        : std::runtime_error(t + ": " + m), type(t) {}
};

// 轻量动态值：支持 none / bool / int / float / str / bytes / list / dict / tuple。
// 容器用 shared_ptr 共享，按值拷贝廉价；与 x-lang 的 Value 语义对齐。
struct Val {
    enum Tag { NONE, BOOL, INT, FLOAT, STR, LIST, DICT, TUPLE, BYTES } tag = NONE;
    bool b = false;
    int64_t i = 0;
    double d = 0;
    std::string s;
    std::shared_ptr<std::vector<Val>> arr;
    std::shared_ptr<std::vector<std::pair<Val, Val>>> map;
    std::shared_ptr<std::vector<uint8_t>> bytes;

    Val() = default;
    explicit Val(bool v) : tag(BOOL), b(v) {}
    explicit Val(int64_t v) : tag(INT), i(v) {}
    explicit Val(double v) : tag(FLOAT), d(v) {}
    explicit Val(std::string v) : tag(STR), s(std::move(v)) {}
    static Val list() { Val v; v.tag = LIST; v.arr = std::make_shared<std::vector<Val>>(); return v; }
    static Val tuple() { Val v; v.tag = TUPLE; v.arr = std::make_shared<std::vector<Val>>(); return v; }
    static Val dict() { Val v; v.tag = DICT; v.map = std::make_shared<std::vector<std::pair<Val, Val>>>(); return v; }
    static Val bytesVal(const uint8_t* p, size_t n) {
        Val v; v.tag = BYTES; v.bytes = std::make_shared<std::vector<uint8_t>>();
        if (p && n) v.bytes->assign(p, p + n);
        return v;
    }
    bool isNone() const { return tag == NONE; }
    bool isBool() const { return tag == BOOL; }
    bool isInt() const { return tag == INT; }
    bool isFloat() const { return tag == FLOAT; }
    bool isTrue() const {
        switch (tag) {
            case NONE: return false;
            case BOOL: return b;
            case INT: return i != 0;
            case FLOAT: return d != 0;
            case STR: return !s.empty();
            case LIST: case TUPLE: return arr && !arr->empty();
            case DICT: return map && !map->empty();
            case BYTES: return bytes && !bytes->empty();
        }
        return false;
    }
    const char* typeName() const {
        switch (tag) {
            case NONE: return "none";
            case BOOL: return "bool";
            case INT: return "int";
            case FLOAT: return "float";
            case STR: return "str";
            case LIST: return "list";
            case TUPLE: return "tuple";
            case DICT: return "dict";
            case BYTES: return "bytearray";
        }
        return "none";
    }
    bool dictGet(const std::string& key, Val& out) const {
        if (tag != DICT || !map) return false;
        for (auto& [k, v] : *map) if (k.tag == STR && k.s == key) { out = v; return true; }
        return false;
    }
    void dictSet(const std::string& key, Val v) {
        if (tag != DICT || !map) return;
        for (auto& kv : *map) if (kv.first.tag == STR && kv.first.s == key) { kv.second = std::move(v); return; }
        map->emplace_back(Val(key), std::move(v));
    }
};

// 独立模式下调用 x 回调的钩子：默认不支持，用户可自行注入桥接函数。
using CallbackFn = std::function<Val(void*, const std::vector<Val>&)>;
inline CallbackFn& standaloneCallback() { static CallbackFn cb; return cb; }

} // namespace xw

using XwVM = void*;
using XwVal = xw::Val;
using XwNativeFn = XwVal* (*)(XwVM*, XwVal**, int, void*);

inline XwVal* xw_value_none(void) { return new xw::Val(); }
inline XwVal* xw_value_int(int64_t v) { return new xw::Val((int64_t)v); }
inline XwVal* xw_value_float(double v) { return new xw::Val((double)v); }
inline XwVal* xw_value_bool(int v) { return new xw::Val((bool)(v != 0)); }
inline XwVal* xw_value_string(const char* s) { return new xw::Val(std::string(s ? s : "")); }
inline XwVal* xw_value_string_len(const char* s, int len) {
    return new xw::Val(std::string(s ? s : "", len > 0 ? (size_t)len : 0));
}
inline int xw_value_type(XwVal* v) { return v ? (int)v->tag : 0; }
inline int64_t xw_value_as_int(XwVal* v) {
    if (!v) return 0;
    if (v->tag == xw::Val::BOOL) return v->b ? 1 : 0;
    if (v->tag == xw::Val::INT) return v->i;
    if (v->tag == xw::Val::FLOAT) return (int64_t)v->d;
    return 0;
}
inline double xw_value_as_float(XwVal* v) {
    if (!v) return 0;
    if (v->tag == xw::Val::INT) return (double)v->i;
    if (v->tag == xw::Val::FLOAT) return v->d;
    if (v->tag == xw::Val::BOOL) return v->b ? 1.0 : 0.0;
    return 0;
}
inline int xw_value_truthy(XwVal* v) { return v && v->isTrue() ? 1 : 0; }
inline const char* xw_value_string_data(XwVal* v, int* len) {
    if (len) *len = 0;
    if (!v || v->tag != xw::Val::STR) return "";
    if (len) *len = (int)v->s.size();
    return v->s.c_str();
}
inline const char* xw_value_type_name(XwVal* v) { return v ? v->typeName() : "none"; }
inline XwVal* xw_value_list(void) { return new xw::Val(xw::Val::list()); }
inline XwVal* xw_value_dict(void) { return new xw::Val(xw::Val::dict()); }
inline XwVal* xw_value_bytes(const uint8_t* data, int len) {
    return new xw::Val(xw::Val::bytesVal(data, len > 0 ? (size_t)len : 0));
}
inline int xw_list_len(XwVal* v) {
    return (v && (v->tag == xw::Val::LIST || v->tag == xw::Val::TUPLE) && v->arr) ? (int)v->arr->size() : 0;
}
inline XwVal* xw_list_get(XwVal* v, int i) {
    if (!xw_list_len(v) || i < 0 || (size_t)i >= v->arr->size()) return nullptr;
    return new xw::Val((*v->arr)[(size_t)i]);
}
inline void xw_list_append(XwVal* v, XwVal* item) {
    if (v && v->tag == xw::Val::LIST && v->arr) {
        xw::Val x = item ? std::move(*item) : xw::Val();
        delete item;
        v->arr->push_back(std::move(x));
    }
}
inline int xw_dict_len(XwVal* v) {
    return (v && v->tag == xw::Val::DICT && v->map) ? (int)v->map->size() : 0;
}
inline XwVal* xw_dict_get(XwVal* v, const char* key) {
    if (!v || v->tag != xw::Val::DICT || !key) return nullptr;
    xw::Val out;
    return v->dictGet(key, out) ? new xw::Val(std::move(out)) : nullptr;
}
inline void xw_dict_set(XwVal* v, const char* key, XwVal* val) {
    if (v && v->tag == xw::Val::DICT && key) {
        xw::Val x = val ? std::move(*val) : xw::Val();
        delete val;
        v->dictSet(key, std::move(x));
    }
}
inline XwVal* xw_dict_keys(XwVal* v) {
    xw::Val l = xw::Val::list();
    if (v && v->tag == xw::Val::DICT && v->map)
        for (auto& [k, _] : *v->map) l.arr->push_back(k);
    return new xw::Val(std::move(l));
}
inline int xw_tuple_len(XwVal* v) {
    return (v && v->tag == xw::Val::TUPLE && v->arr) ? (int)v->arr->size() : 0;
}
inline XwVal* xw_tuple_get(XwVal* v, int i) {
    if (!xw_tuple_len(v) || i < 0 || (size_t)i >= v->arr->size()) return nullptr;
    return new xw::Val((*v->arr)[(size_t)i]);
}
inline int xw_bytes_len(XwVal* v) {
    return (v && v->tag == xw::Val::BYTES && v->bytes) ? (int)v->bytes->size() : 0;
}
inline const uint8_t* xw_bytes_data(XwVal* v, int* len) {
    if (!v || v->tag != xw::Val::BYTES || !v->bytes) { if (len) *len = 0; return nullptr; }
    if (len) *len = (int)v->bytes->size();
    return v->bytes->empty() ? nullptr : v->bytes->data();
}
inline int xw_is_none(XwVal* v) { return !v || v->isNone() ? 1 : 0; }
inline int xw_is_bool(XwVal* v) { return v && v->isBool() ? 1 : 0; }
inline int xw_is_int(XwVal* v) { return v && v->isInt() ? 1 : 0; }
inline int xw_is_float(XwVal* v) { return v && v->isFloat() ? 1 : 0; }
inline int xw_is_string(XwVal* v) { return v && v->tag == xw::Val::STR ? 1 : 0; }
inline int xw_is_callable(XwVal* v) {
    (void)v;
    return xw::standaloneCallback() ? 1 : 0;
}
inline void xw_value_incref(XwVal*) {}   // xw::Val 内部由 shared_ptr 管理
inline void xw_value_release(XwVal* v) { delete v; }
inline void xw_raise(XwVM*, const char* type, const char* message) {
    throw xw::NativeError(type && *type ? type : "RuntimeError", message ? message : "");
}
inline XwVal* xw_call(XwVM* vm, XwVal* fn, XwVal** args, int argc, const char** err) {
    auto& cb = xw::standaloneCallback();
    if (!cb || !fn) { if (err) *err = "standalone: 未注入回调钩子"; return nullptr; }
    try {
        std::vector<xw::Val> in;
        for (int i = 0; i < argc; i++) in.push_back(args[i] ? *args[i] : xw::Val());
        return new xw::Val(cb(vm, in));
    } catch (const std::exception& e) {
        if (err) { static thread_local std::string eb; eb = e.what(); *err = eb.c_str(); }
        return nullptr;
    }
}
inline xw::Val xwJsonToVal(const nlohmann::json& j, int depth = 0) {
    using nlohmann::json;
    if (depth > 128) return xw::Val();
    if (j.is_null()) return xw::Val();
    if (j.is_boolean()) return xw::Val(j.get<bool>());
    if (j.is_number_integer()) return xw::Val((int64_t)j.get<int64_t>());
    if (j.is_number_unsigned()) return xw::Val((int64_t)j.get<uint64_t>());
    if (j.is_number_float()) return xw::Val(j.get<double>());
    if (j.is_string()) return xw::Val(j.get<std::string>());
    if (j.is_array()) { auto v = xw::Val::list(); for (auto& x : j) v.arr->push_back(xwJsonToVal(x, depth + 1)); return v; }
    if (j.is_object()) { auto v = xw::Val::dict(); for (auto it = j.begin(); it != j.end(); ++it) v.dictSet(it.key(), xwJsonToVal(it.value(), depth + 1)); return v; }
    return xw::Val();
}
inline XwVal* xw_value_from_json(const char* s, int len) {
    try {
        std::string text = s ? (len >= 0 ? std::string(s, (size_t)len) : std::string(s)) : "null";
        return new xw::Val(xwJsonToVal(nlohmann::json::parse(text)));
    } catch (...) { return new xw::Val(); }
}

namespace xw {

// 期望中的错误：guarded 捕获后调用 xw_raise，转为 x 侧对应异常类实例。
struct XFail {
    std::string type;
    std::string msg;
};

[[noreturn]] inline void fail(const std::string& type, const std::string& msg) {
    throw XFail{type, msg};
}

[[noreturn]] inline void failOSError(const std::string& prefix, int errNo = errno) {
    fail("OSError", prefix + ": " + std::strerror(errNo) + " (errno=" + std::to_string(errNo) + ")");
}

template <class F>
XwVal* guarded(XwVM* vm, F&& fn) {
    try {
        return fn();
    } catch (const XFail& f) {
        // 在 catch 块内抛出宿主异常，不会被下面其它 catch 捕获。
        xw_raise(vm, f.type.c_str(), f.msg.c_str());
        return nullptr;
    } catch (const std::exception& e) {
        xw_raise(vm, "RuntimeError", e.what());
        return nullptr;
    } catch (...) {
        xw_raise(vm, "RuntimeError", "native unknown exception");
        return nullptr;
    }
}

#define XW_FN(fnName) \
    static XwVal* fnName(XwVM* vm, XwVal** args, int argc, void*) { \
        return ::xw::guarded(vm, [&]() -> XwVal* {

#define XW_END } ); }

// ---------------- 参数读取 ----------------
inline void need(int argc, int n, const char* fnName) {
    if (argc < n) fail("TypeError", std::string(fnName) + " 参数不足：需要至少 " + std::to_string(n) + " 个");
}

inline bool isNone(XwVal* v) { return !v || xw_is_none(v); }

inline bool typeIs(XwVal* v, const char* name) {
    if (!v) return false;
    const char* tn = xw_value_type_name(v);
    return tn && std::strcmp(tn, name) == 0;
}
inline bool isBytesVal(XwVal* v) {
    return typeIs(v, "bytes") || typeIs(v, "bytearray");
}
inline bool isListVal(XwVal* v) {
    return typeIs(v, "list") || typeIs(v, "tuple");
}

inline int64_t toInt(XwVal* v, const char* what = "int") {
    if (!v) fail("TypeError", std::string("参数应为整数 (") + what + ")");
    if (xw_is_int(v) || xw_is_bool(v)) return xw_value_as_int(v);
    if (xw_is_float(v)) return (int64_t)xw_value_as_float(v);
    fail("TypeError", std::string("参数应为整数 (") + what + ")，实际为 " + xw_value_type_name(v));
}

inline double toFloat(XwVal* v) {
    if (!v) fail("TypeError", "参数应为数字");
    return xw_value_as_float(v);
}

inline int64_t optInt(XwVal** args, int argc, int idx, int64_t def) {
    if (idx >= argc || isNone(args[idx])) return def;
    return toInt(args[idx]);
}

inline bool optBool(XwVal** args, int argc, int idx, bool def) {
    if (idx >= argc || isNone(args[idx])) return def;
    return xw_value_truthy(args[idx]) != 0;
}

inline double optFloat(XwVal** args, int argc, int idx, double def) {
    if (idx >= argc || isNone(args[idx])) return def;
    return toFloat(args[idx]);
}

// 字符串参数（String 原样；Bytes 按字节构造）
inline std::string toStr(XwVal* v) {
    if (!v) return "";
    if (xw_is_string(v)) {
        int len = 0;
        const char* p = xw_value_string_data(v, &len);
        return std::string(p ? p : "", len > 0 ? (size_t)len : 0);
    }
    if (isBytesVal(v)) {
        int len = 0;
        const uint8_t* p = xw_bytes_data(v, &len);
        return std::string((const char*)p, len > 0 ? (size_t)len : 0);
    }
    fail("TypeError", std::string("参数应为字符串，实际为 ") + xw_value_type_name(v));
}

inline std::string optStr(XwVal** args, int argc, int idx, const std::string& def) {
    if (idx >= argc || isNone(args[idx])) return def;
    return toStr(args[idx]);
}

// 二进制数据参数：接受 bytes / str / list(int) / tuple(int)
inline std::string toBytes(XwVal* v) {
    if (!v || xw_is_none(v)) return "";
    if (xw_is_string(v)) {
        int len = 0;
        const char* p = xw_value_string_data(v, &len);
        return std::string(p ? p : "", len > 0 ? (size_t)len : 0);
    }
    if (isBytesVal(v)) {
        int len = 0;
        const uint8_t* p = xw_bytes_data(v, &len);
        return std::string((const char*)(p ? p : (const uint8_t*)""), len > 0 ? (size_t)len : 0);
    }
    if (isListVal(v)) {
        int t = xw_value_type(v); (void)t;
        int n = typeIs(v, "list") ? xw_list_len(v) : xw_tuple_len(v);
        std::string out;
        out.reserve((size_t)n);
        for (int i = 0; i < n; i++) {
            XwVal* it = typeIs(v, "list") ? xw_list_get(v, i) : xw_tuple_get(v, i);
            int64_t x = it ? toInt(it) : 0;
            if (it) xw_value_release(it);
            out.push_back((char)(x & 0xff));
        }
        return out;
    }
    fail("TypeError", std::string("参数应为 bytes/str/list[int]，实际为 ") + xw_value_type_name(v));
}

inline std::vector<int64_t> toIntList(XwVal* v) {
    std::vector<int64_t> out;
    if (!v || xw_is_none(v)) return out;
    bool isL = typeIs(v, "list"), isT = typeIs(v, "tuple");
    if (!isL && !isT) fail("TypeError", "参数应为列表/元组");
    int n = isL ? xw_list_len(v) : xw_tuple_len(v);
    for (int i = 0; i < n; i++) {
        XwVal* it = isL ? xw_list_get(v, i) : xw_tuple_get(v, i);
        int64_t x = it ? toInt(it) : 0;
        if (it) xw_value_release(it);
        out.push_back(x);
    }
    return out;
}

inline std::vector<std::string> toStrList(XwVal* v) {
    std::vector<std::string> out;
    if (!v || xw_is_none(v)) return out;
    bool isL = typeIs(v, "list"), isT = typeIs(v, "tuple");
    if (!isL && !isT) fail("TypeError", "参数应为字符串列表");
    int n = isL ? xw_list_len(v) : xw_tuple_len(v);
    for (int i = 0; i < n; i++) {
        XwVal* it = isL ? xw_list_get(v, i) : xw_tuple_get(v, i);
        if (it) { out.push_back(toStr(it)); xw_value_release(it); }
        else out.push_back("");
    }
    return out;
}

// ---------------- 返回值构造 ----------------
inline XwVal* retInt(int64_t v) { return xw_value_int(v); }
inline XwVal* retBool(bool v) { return xw_value_bool(v ? 1 : 0); }
inline XwVal* retFloat(double v) { return xw_value_float(v); }
inline XwVal* retStr(const std::string& s) { return xw_value_string_len(s.data(), (int)s.size()); }
inline XwVal* retBytes(const void* p, size_t n) { return xw_value_bytes((const uint8_t*)p, (int)n); }
inline XwVal* retBytes(const std::string& s) { return retBytes(s.data(), s.size()); }

// RAII dict 构造器：析构自动释放（若已移交所有权则不再释放）
class DictB {
    XwVal* d_ = nullptr;
public:
    DictB() : d_(xw_value_dict()) {}
    ~DictB() { if (d_) xw_value_release(d_); }
    DictB(const DictB&) = delete;
    DictB& operator=(const DictB&) = delete;
    DictB(DictB&& o) noexcept : d_(o.d_) { o.d_ = nullptr; }
    DictB& operator=(DictB&& o) noexcept { if (this != &o) { if (d_) xw_value_release(d_); d_ = o.d_; o.d_ = nullptr; } return *this; }
    void set(const char* k, XwVal* v) { xw_dict_set(d_, k, v ? v : xw_value_none()); }
    void setI(const char* k, int64_t v) { set(k, xw_value_int(v)); }
    void setB(const char* k, bool v) { set(k, xw_value_bool(v ? 1 : 0)); }
    void setF(const char* k, double v) { set(k, xw_value_float(v)); }
    void setS(const char* k, const std::string& v) { set(k, xw_value_string_len(v.data(), (int)v.size())); }
    void setBytes(const char* k, const void* p, size_t n) { set(k, xw_value_bytes((const uint8_t*)p, (int)n)); }
    XwVal* raw() { XwVal* r = d_; d_ = nullptr; return r; }
};

class ListB {
    XwVal* l_ = nullptr;
public:
    ListB() : l_(xw_value_list()) {}
    ~ListB() { if (l_) xw_value_release(l_); }
    ListB(const ListB&) = delete;
    ListB& operator=(const ListB&) = delete;
    ListB(ListB&& o) noexcept : l_(o.l_) { o.l_ = nullptr; }
    ListB& operator=(ListB&& o) noexcept { if (this != &o) { if (l_) xw_value_release(l_); l_ = o.l_; o.l_ = nullptr; } return *this; }
    void add(XwVal* v) { xw_list_append(l_, v ? v : xw_value_none()); }
    void addI(int64_t v) { add(xw_value_int(v)); }
    void addB(bool v) { add(xw_value_bool(v ? 1 : 0)); }
    void addF(double v) { add(xw_value_float(v)); }
    void addS(const std::string& v) { add(xw_value_string_len(v.data(), (int)v.size())); }
    void addBytes(const void* p, size_t n) { add(xw_value_bytes((const uint8_t*)p, (int)n)); }
    void addBytes(const std::string& s) { addBytes(s.data(), s.size()); }
    XwVal* raw() { XwVal* r = l_; l_ = nullptr; return r; }
};

// 从 dict 读取整型字段（带默认值，缺省字段释放临时值）
inline int64_t dictGetInt(XwVal* d, const char* key, int64_t def = 0) {
    XwVal* v = xw_dict_get(d, key);
    int64_t r = (v && !xw_is_none(v)) ? xw_value_as_int(v) : def;
    if (v) xw_value_release(v);
    return r;
}

inline std::string dictGetStr(XwVal* d, const char* key, const std::string& def = "") {
    XwVal* v = xw_dict_get(d, key);
    std::string r = (v && !xw_is_none(v)) ? toStr(v) : def;
    if (v) xw_value_release(v);
    return r;
}

// ---------------- 句柄表（shared_ptr 生命周期 + 类型安全 + 并发安全） ----------------
struct HandleBase {
    virtual ~HandleBase() = default;
};

class HandleTable {
    mutable std::mutex mu_;
    std::unordered_map<int64_t, std::shared_ptr<HandleBase>> map_;
    int64_t next_ = 1;
public:
    int64_t add(const std::shared_ptr<HandleBase>& p) {
        std::lock_guard<std::mutex> lk(mu_);
        int64_t id = next_++;
        map_.emplace(id, p);
        return id;
    }
    std::shared_ptr<HandleBase> get(int64_t id) {
        std::lock_guard<std::mutex> lk(mu_);
        auto it = map_.find(id);
        if (it == map_.end()) return nullptr;
        return it->second;
    }
    bool remove(int64_t id) {
        std::lock_guard<std::mutex> lk(mu_);
        return map_.erase(id) > 0;
    }
    size_t size() const {
        std::lock_guard<std::mutex> lk(mu_);
        return map_.size();
    }
    template <class T>
    std::shared_ptr<T> getAs(int64_t id, const char* kind) {
        auto p = std::dynamic_pointer_cast<T>(get(id));
        if (!p) fail("ValueError", std::string("无效的") + kind + "句柄: " + std::to_string(id));
        return p;
    }
};

// ---------------- fd / 超时工具 ----------------
inline void setNonblockFd(int fd, bool nb) {
    int fl = fcntl(fd, F_GETFL, 0);
    if (fl < 0) failOSError("fcntl(F_GETFL)");
    if (fcntl(fd, F_SETFL, nb ? (fl | O_NONBLOCK) : (fl & ~O_NONBLOCK)) < 0) failOSError("fcntl(F_SETFL)");
}

inline void setCloexecFd(int fd) {
    int fl = fcntl(fd, F_GETFD, 0);
    if (fl >= 0) fcntl(fd, F_SETFD, fl | FD_CLOEXEC);
}

// 等待 fd 事件（POLLIN/POLLOUT 等）。返回 revents 掩码；超时返回 0；EINTR 内按截止时间续等。
inline int waitFdEvents(int fd, short events, int timeoutMs) {
    auto t0 = std::chrono::steady_clock::now();
    for (;;) {
        struct pollfd pfd{};
        pfd.fd = fd;
        pfd.events = events;
        int remain = -1;
        if (timeoutMs >= 0) {
            auto elapsed = std::chrono::duration_cast<std::chrono::milliseconds>(
                               std::chrono::steady_clock::now() - t0).count();
            int64_t r = (int64_t)timeoutMs - elapsed;
            if (r < 0) r = 0;
            remain = (int)(r > 2147483647 ? 2147483647 : r);
        }
        int rc = poll(&pfd, 1, remain);
        if (rc < 0) {
            if (errno == EINTR) continue;
            failOSError("poll");
        }
        if (rc == 0) return 0;
        return pfd.revents;
    }
}

// 判断 dict/list 类型
inline bool isDict(XwVal* v) { return typeIs(v, "dict"); }
inline bool isList(XwVal* v) { return isListVal(v); }

// 调用 x 回调：errMsg 非空表示 x 侧抛了异常
inline XwVal* callCallback(XwVM* vm, XwVal* fn, XwVal** args, int argc, std::string& errMsg) {
    const char* err = nullptr;
    XwVal* r = xw_call(vm, fn, args, argc, &err);
    if (!r && err && *err) errMsg = err;
    return r;
}

} // namespace xw

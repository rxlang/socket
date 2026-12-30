# socket — 纯 C++17 库 Makefile
CXX ?= g++
AR ?= ar
CXXFLAGS ?= -std=c++17 -O2 -Wall -Wextra -Wno-unused-parameter -Iinclude -Isrc -Ithird_party
LDLIBS = -lssl -lcrypto -lpthread

BUILD := build
LIB := $(BUILD)/libsocket.a
OBJS := build/socket.o
TEST_BIN := $(BUILD)/test_socket
DEMO_BIN := $(BUILD)/demo_socket

.PHONY: all examples test clean

all: $(LIB)

$(BUILD):
	mkdir -p $@

$(LIB): $(OBJS) | $(BUILD)
	$(AR) rcs $@ $^

$(BUILD)/%.o: src/%.cpp | $(BUILD)
	$(CXX) $(CXXFLAGS) -c -o $@ $<

examples: $(DEMO_BIN)

$(DEMO_BIN): examples/cpp_demo.cpp $(LIB) | $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $< $(LIB) $(LDLIBS)

test: $(TEST_BIN)
	./$(TEST_BIN)

$(TEST_BIN): tests/test.cpp $(LIB) | $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ $< $(LIB) $(LDLIBS)

clean:
	rm -rf $(BUILD)

CXX ?= c++
CXXFLAGS ?= -O2 -std=c++17 -Wall -Wextra

.PHONY: all clean

all: build/retrieve_loop

build/retrieve_loop: src/main.cpp src/json.hpp
	mkdir -p build
	$(CXX) $(CXXFLAGS) -o $@ src/main.cpp

clean:
	rm -rf build

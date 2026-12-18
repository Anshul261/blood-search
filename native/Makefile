CXX ?= g++
PKG_CONFIG ?= pkg-config
BUILD := ../build/native
VERSION := $(shell cat ../VERSION)
CPPFLAGS += -DBLOOD_VERSION=\"$(VERSION)\" $(shell $(PKG_CONFIG) --cflags glib-2.0 sqlite3)
CXXFLAGS ?= -O2 -DNDEBUG
CXXFLAGS += -std=c++17 -Wall -Wextra -Wpedantic -pthread
CORE_LIBS = $(shell $(PKG_CONFIG) --libs glib-2.0 sqlite3)
GSF_FLAGS = $(shell $(PKG_CONFIG) --cflags libgsf-1)
GSF_LIBS = $(shell $(PKG_CONFIG) --libs libgsf-1)
GTK_FLAGS = $(shell $(PKG_CONFIG) --cflags gtk+-3.0 fontconfig)
GTK_LIBS = $(shell $(PKG_CONFIG) --libs gtk+-3.0 fontconfig)

.PHONY: all clean
all: $(BUILD)/blood-search $(BUILD)/blood-search-ui $(BUILD)/blood-search-office

$(BUILD):
	mkdir -p $@

$(BUILD)/core.o: core.cpp core.hpp ../VERSION | $(BUILD)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) -c $< -o $@

$(BUILD)/options.o: options.cpp core.hpp ../VERSION | $(BUILD)
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) -c $< -o $@

$(BUILD)/labels.o: labels.cpp core.hpp | $(BUILD)
	$(CXX) $(CPPFLAGS) $(GSF_FLAGS) $(CXXFLAGS) -c $< -o $@

$(BUILD)/blood-search: cli.cpp $(BUILD)/core.o $(BUILD)/options.o core.hpp
	$(CXX) $(CPPFLAGS) $(CXXFLAGS) cli.cpp $(BUILD)/core.o $(BUILD)/options.o $(CORE_LIBS) -o $@
	strip $@

$(BUILD)/blood-search-ui: gui.cpp $(BUILD)/core.o $(BUILD)/options.o core.hpp
	$(CXX) $(CPPFLAGS) $(GTK_FLAGS) $(CXXFLAGS) gui.cpp $(BUILD)/core.o $(BUILD)/options.o $(GTK_LIBS) $(CORE_LIBS) -o $@
	strip $@

$(BUILD)/blood-search-office: office.cpp $(BUILD)/labels.o core.hpp
	$(CXX) $(CPPFLAGS) $(GSF_FLAGS) $(CXXFLAGS) office.cpp $(BUILD)/labels.o $(GSF_LIBS) -o $@
	strip $@

clean:
	rm -f $(BUILD)/core.o $(BUILD)/options.o $(BUILD)/labels.o $(BUILD)/blood-search $(BUILD)/blood-search-ui $(BUILD)/blood-search-office

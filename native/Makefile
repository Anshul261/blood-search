CXX ?= g++
PKG_CONFIG ?= pkg-config
BLOOD ?= blood
# Portable x86-64, so packages also run on CPUs without AVX2.
BLOOD_CPU ?= generic
BUILD := ../build/native
VERSION := $(shell cat ../VERSION)
CPPFLAGS += -DBLOOD_VERSION=\"$(VERSION)\" $(shell $(PKG_CONFIG) --cflags glib-2.0 sqlite3)
CXXFLAGS ?= -O2 -DNDEBUG
CXXFLAGS += -std=c++17 -Wall -Wextra -Wpedantic -pthread
CORE_LIBS = $(shell $(PKG_CONFIG) --libs glib-2.0 sqlite3)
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

$(BUILD)/blood-search: $(wildcard ../blood/cli/*.blood ../blood/engine/*.blood) ../VERSION | $(BUILD)
	@grep -qF '"$(VERSION)"' ../blood/cli/version.blood || { echo "blood/cli/version.blood does not say $(VERSION)" >&2; exit 1; }
	cd ../blood && BLOOD_CPU=$(BLOOD_CPU) $(BLOOD) build search.main -o $(abspath $@)
	strip $@

$(BUILD)/blood-search-ui: gui.cpp $(BUILD)/core.o $(BUILD)/options.o core.hpp
	$(CXX) $(CPPFLAGS) $(GTK_FLAGS) $(CXXFLAGS) gui.cpp $(BUILD)/core.o $(BUILD)/options.o $(GTK_LIBS) $(CORE_LIBS) -o $@
	strip $@

$(BUILD)/blood-search-office: $(wildcard ../blood/office/*.blood) | $(BUILD)
	cd ../blood && BLOOD_CPU=$(BLOOD_CPU) $(BLOOD) build office.main -o $(abspath $@)
	strip $@

clean:
	rm -f $(BUILD)/core.o $(BUILD)/options.o $(BUILD)/blood-search $(BUILD)/blood-search-ui $(BUILD)/blood-search-office

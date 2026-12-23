BLOOD ?= blood
# Portable x86-64, so packages also run on CPUs without AVX2.
BLOOD_CPU ?= generic
# Compact relocations would need glibc 2.36; Ubuntu 22.04 has 2.35.
BLOOD_NO_RELR ?= 1
export BLOOD_CPU BLOOD_NO_RELR
BUILD := ../build/native
VERSION := $(shell cat ../VERSION)
ENGINE := $(wildcard ../blood/engine/*.blood)

.PHONY: all clean
all: $(BUILD)/blood-search $(BUILD)/blood-search-ui $(BUILD)/blood-search-office

$(BUILD):
	mkdir -p $@

define compile
cd ../blood && $(BLOOD) build $(1) -o $(abspath $@)
strip $@
endef

$(BUILD)/blood-search: $(wildcard ../blood/cli/*.blood) $(ENGINE) ../VERSION | $(BUILD)
	@grep -qF '"$(VERSION)"' ../blood/cli/version.blood || { echo "blood/cli/version.blood does not say $(VERSION)" >&2; exit 1; }
	$(call compile,search.main)

$(BUILD)/blood-search-ui: $(wildcard ../blood/launcher/*.blood) $(ENGINE) | $(BUILD)
	$(call compile,launcher.main)

$(BUILD)/blood-search-office: $(wildcard ../blood/office/*.blood) | $(BUILD)
	$(call compile,office.main)

clean:
	rm -f $(BUILD)/blood-search $(BUILD)/blood-search-ui $(BUILD)/blood-search-office

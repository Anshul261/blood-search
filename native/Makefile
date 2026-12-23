BLOOD ?= blood
# Portable x86-64, so packages also run on CPUs without AVX2.
BLOOD_CPU ?= generic
# Compact relocations would need glibc 2.36; Ubuntu 22.04 has 2.35.
BLOOD_NO_RELR ?= 1
export BLOOD_CPU BLOOD_NO_RELR
BUILD := ../build/native
VERSION := $(shell cat ../VERSION)
ENGINE := $(wildcard ../blood/engine/*.blood)

# Downloads the packages in package.lock and checks their hashes.
PACKAGES := ../blood/.blood/fetched

# Blood uses all cores by itself, and a second build in the same folder cancels the first.
.NOTPARALLEL:
.PHONY: all clean
all: $(BUILD)/blood-search $(BUILD)/blood-search-ui $(BUILD)/blood-search-office

$(BUILD):
	mkdir -p $@

$(PACKAGES): ../blood/package.lock
	cd ../blood && $(BLOOD) pkg fetch
	touch $@

define compile
cd ../blood && $(BLOOD) build $(1) -o $(abspath $@)
strip $@
endef

$(BUILD)/blood-search: $(wildcard ../blood/cli/*.blood) $(ENGINE) ../VERSION | $(BUILD) $(PACKAGES)
	@grep -qF '"$(VERSION)"' ../blood/cli/version.blood || { echo "blood/cli/version.blood does not say $(VERSION)" >&2; exit 1; }
	$(call compile,search.main)

$(BUILD)/blood-search-ui: $(wildcard ../blood/launcher/*.blood) $(ENGINE) | $(BUILD) $(PACKAGES)
	$(call compile,launcher.main)

$(BUILD)/blood-search-office: $(wildcard ../blood/office/*.blood) | $(BUILD) $(PACKAGES)
	$(call compile,office.main)

clean:
	rm -f $(BUILD)/blood-search $(BUILD)/blood-search-ui $(BUILD)/blood-search-office

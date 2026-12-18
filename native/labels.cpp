// Reads Microsoft sensitivity label metadata from Office files without opening document content.
// Locations follow [MS-OFFCRYPTO] 2.6: LabelInfo.xml in the OPC package, the LabelInfo stream in
// \x06DataSpaces\TransformInfo for encrypted files, and MSIP_Label_* custom document properties.
#include "core.hpp"

#include <glib.h>
#include <gsf/gsf-doc-meta-data.h>
#include <gsf/gsf-infile-msole.h>
#include <gsf/gsf-infile-zip.h>
#include <gsf/gsf-infile.h>
#include <gsf/gsf-input-stdio.h>
#include <gsf/gsf-msole-utils.h>
#include <gsf/gsf-utils.h>

#include <algorithm>
#include <cstring>
#include <map>
#include <mutex>
#include <set>

namespace blood {
namespace {
constexpr gsf_off_t metadata_limit = 1 << 20;

template <typename T> struct Ref {
    T* value;
    explicit Ref(T* pointer = nullptr) : value(pointer) {}
    ~Ref() { if (value) g_object_unref(value); }
    Ref(const Ref&) = delete;
    explicit operator bool() const { return value != nullptr; }
};

std::string read_all(GsfInput* input) {
    auto size = gsf_input_size(input);
    if (size <= 0 || size > metadata_limit) return "";
    std::string result(size_t(size), '\0');
    if (!gsf_input_read(input, size, reinterpret_cast<guint8*>(result.data()))) return "";
    return result;
}

GsfInput* child(GsfInfile* parent, std::initializer_list<const char*> names) {
    GsfInput* current = nullptr;
    GsfInfile* directory = parent;
    for (auto name : names) {
        if (!directory) { if (current) g_object_unref(current); return nullptr; }
        auto next = gsf_infile_child_by_name(directory, name);
        if (current) g_object_unref(current);
        current = next;
        if (!current) return nullptr;
        directory = GSF_IS_INFILE(current) ? GSF_INFILE(current) : nullptr;
    }
    return current;
}

// The spec does not state the stream encoding, so accept UTF-8 and UTF-16 with or without a BOM.
std::string utf8_xml(std::string raw) {
    if (raw.size() >= 2 && ((raw[0] == '\xff' && raw[1] == '\xfe') || (raw[0] == '\xfe' && raw[1] == '\xff') ||
                            raw.find('\0') != std::string::npos)) {
        bool big = raw[0] == '\xfe';
        gsize written = 0;
        gchar* converted = g_convert(raw.data(), gssize(raw.size()), "UTF-8",
                                     raw[0] == '\xff' || raw[0] == '\xfe' ? "UTF-16" : big ? "UTF-16BE" : "UTF-16LE",
                                     nullptr, &written, nullptr);
        if (!converted) return "";
        raw.assign(converted, written);
        g_free(converted);
    }
    auto start = raw.find('<');
    return start == std::string::npos ? "" : raw.substr(start);
}

bool truthy(const std::string& value) {
    return g_ascii_strcasecmp(value.c_str(), "1") == 0 || g_ascii_strcasecmp(value.c_str(), "true") == 0;
}

std::string guid(std::string value) {
    value.erase(std::remove_if(value.begin(), value.end(), [](char c) { return c == '{' || c == '}'; }), value.end());
    for (auto& c : value) c = g_ascii_tolower(c);
    if (value.size() != 36) return "";
    for (size_t i = 0; i < value.size(); ++i) {
        bool dash = i == 8 || i == 13 || i == 18 || i == 23;
        if (dash ? value[i] != '-' : !g_ascii_isxdigit(value[i])) return "";
    }
    return value;
}

const char* local_name(const char* name) {
    auto colon = strrchr(name, ':');
    return colon ? colon+1 : name;
}

struct LabelInfo { std::set<std::string> labels, sites; };

LabelInfo parse_label_info(const std::string& raw) {
    LabelInfo result;
    auto xml = utf8_xml(raw);
    if (xml.empty()) return result;
    GMarkupParser parser{};
    parser.start_element = [](GMarkupParseContext*, const gchar* element, const gchar** names,
                              const gchar** values, gpointer data, GError**) {
        if (strcmp(local_name(element), "label") != 0) return;
        std::string id, site, enabled, removed;
        for (int i = 0; names[i]; ++i) {
            std::string name = names[i];
            if (name == "id") id = values[i];
            else if (name == "siteId") site = values[i];
            else if (name == "enabled") enabled = values[i];
            else if (name == "removed") removed = values[i];
        }
        auto& info = *static_cast<LabelInfo*>(data);
        if (!guid(site).empty()) info.sites.insert(guid(site));
        if (truthy(enabled) && !truthy(removed) && !guid(id).empty()) info.labels.insert(guid(id));
    };
    auto context = g_markup_parse_context_new(&parser, GMarkupParseFlags(0), &result, nullptr);
    g_markup_parse_context_parse(context, xml.data(), gssize(xml.size()), nullptr);
    g_markup_parse_context_free(context);
    return result;
}

using Properties = std::map<std::string, std::string>;

Properties parse_custom_xml(const std::string& raw) {
    struct Parse { Properties properties; std::string name, text; bool inside = false; } state;
    auto xml = utf8_xml(raw);
    if (xml.empty()) return {};
    GMarkupParser parser{};
    parser.start_element = [](GMarkupParseContext*, const gchar* element, const gchar** names,
                              const gchar** values, gpointer data, GError**) {
        auto& parse = *static_cast<Parse*>(data);
        if (strcmp(local_name(element), "property") != 0) return;
        parse.inside = true; parse.name.clear(); parse.text.clear();
        for (int i = 0; names[i]; ++i) if (strcmp(names[i], "name") == 0) parse.name = values[i];
    };
    parser.end_element = [](GMarkupParseContext*, const gchar* element, gpointer data, GError**) {
        auto& parse = *static_cast<Parse*>(data);
        if (strcmp(local_name(element), "property") != 0) return;
        if (parse.inside && !parse.name.empty()) parse.properties[parse.name] = parse.text;
        parse.inside = false;
    };
    parser.text = [](GMarkupParseContext*, const gchar* text, gsize length, gpointer data, GError**) {
        auto& parse = *static_cast<Parse*>(data);
        if (parse.inside) parse.text.append(text, length);
    };
    auto context = g_markup_parse_context_new(&parser, GMarkupParseFlags(0), &state, nullptr);
    g_markup_parse_context_parse(context, xml.data(), gssize(xml.size()), nullptr);
    g_markup_parse_context_free(context);
    return state.properties;
}

Properties read_summary_properties(GsfInput* stream) {
    Properties result;
    Ref<GsfDocMetaData> meta(gsf_doc_meta_data_new());
    if (GError* error = gsf_doc_meta_data_read_from_msole(meta.value, stream)) {
        g_error_free(error);
        return result;
    }
    gsf_doc_meta_data_foreach(meta.value, [](gpointer key, gpointer value, gpointer data) {
        auto name = static_cast<const char*>(key);
        auto property = static_cast<GsfDocProp*>(value);
        auto held = gsf_doc_prop_get_val(property);
        if (name && held && G_VALUE_HOLDS_STRING(held) && g_value_get_string(held))
            (*static_cast<Properties*>(data))[name] = g_value_get_string(held);
        else if (name && held && G_VALUE_HOLDS_BOOLEAN(held))
            (*static_cast<Properties*>(data))[name] = g_value_get_boolean(held) ? "true" : "false";
    }, &result);
    return result;
}

// Custom properties only count for tenants that have no LabelInfo label element, as [MS-OFFCRYPTO] 2.6.3 requires.
void add_custom_labels(const Properties& properties, const std::set<std::string>& label_info_sites,
                       std::set<std::string>& labels) {
    const std::string prefix = "MSIP_Label_", suffix = "_Enabled";
    for (const auto& [name, value] : properties) {
        if (name.size() != prefix.size()+36+suffix.size() || name.rfind(prefix, 0) != 0 ||
            name.compare(name.size()-suffix.size(), suffix.size(), suffix) != 0 || !truthy(value)) continue;
        auto id = guid(name.substr(prefix.size(), 36));
        if (id.empty()) continue;
        auto site = properties.find(prefix + name.substr(prefix.size(), 36) + "_SiteId");
        if (site != properties.end() && label_info_sites.count(guid(site->second))) continue;
        labels.insert(id);
    }
}
} // namespace

OfficeLabels read_office_labels(const std::string& path) {
    static std::once_flag initialized;
    std::call_once(initialized, [] { gsf_init(); });
    OfficeLabels result;
    auto open = [&]() { return gsf_input_stdio_new(path.c_str(), nullptr); };
    Ref<GsfInput> input(open());
    if (!input) { result.readable = false; return result; }
    std::set<std::string> labels;
    if (Ref<GsfInfile> zip(gsf_infile_zip_new(input.value, nullptr)); zip) {
        LabelInfo info;
        if (Ref<GsfInput> part(child(zip.value, {"docMetadata", "LabelInfo.xml"})); part)
            info = parse_label_info(read_all(part.value));
        labels = info.labels;
        if (Ref<GsfInput> part(child(zip.value, {"docProps", "custom.xml"})); part)
            add_custom_labels(parse_custom_xml(read_all(part.value)), info.sites, labels);
    } else {
        Ref<GsfInput> again(open());
        Ref<GsfInfile> ole(again ? gsf_infile_msole_new(again.value, nullptr) : nullptr);
        if (!ole) { result.readable = false; return result; }
        if (Ref<GsfInput> package(child(ole.value, {"EncryptedPackage"})); package) result.encrypted = true;
        LabelInfo info;
        if (Ref<GsfInput> stream(child(ole.value, {"\x06" "DataSpaces", "TransformInfo", "LabelInfo"})); stream)
            info = parse_label_info(read_all(stream.value));
        labels = info.labels;
        if (Ref<GsfInput> stream(child(ole.value, {"\x05" "DocumentSummaryInformation"})); stream)
            add_custom_labels(read_summary_properties(stream.value), info.sites, labels);
    }
    result.ids.assign(labels.begin(), labels.end());
    return result;
}

} // namespace blood

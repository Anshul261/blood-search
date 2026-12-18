#pragma once

#include <atomic>
#include <filesystem>
#include <functional>
#include <optional>
#include <stdexcept>
#include <string>
#include <vector>

namespace blood {
namespace fs = std::filesystem;

constexpr int schema = 2;

struct Options {
    std::string command, query, action;
    fs::path database, under;
    std::vector<std::string> roots, exclude, globs;
    std::optional<bool> follow;
    bool exclusions_set = false, clear_excludes = false;
    bool name_only = false, json = false, null_output = false;
    bool regex = false, case_sensitive = false, binary = false, breakdown = false;
    std::string label;                        // find: label ID or ID prefix
    bool labeled = false, protected_only = false, all = false;
    int threads = 0, limit = 0, minutes = 5;
};

struct Info {
    std::vector<std::string> roots, exclude;
    std::string built_at, checked_at, fingerprint;
    long long files = 0, bytes = 0;
    bool follow = false, warnings = false, hide_restricted = false;
};

// Sensitivity labels read from an Office file's metadata. The document body is never read.
struct OfficeLabels {
    std::vector<std::string> ids;             // lowercase label GUIDs without braces
    bool encrypted = false, readable = true;
};

struct LabelCount { std::string id; long long files = 0; };
struct LabelSummary {
    std::vector<LabelCount> labels;
    long long office = 0, labeled = 0, encrypted = 0, unreadable = 0;
    bool available = false;
};

struct ProcessResult {
    int code;
    std::string output, error;
};

struct Schedule {
    bool available = false, enabled = false, active = false;
    std::string unit, state = "unavailable", error;
};

std::string executable();
fs::path assets_directory();
fs::path default_database();
std::string tool(const std::string& name);
std::string valid_utf8(const std::string& value);
std::string fold(const std::string& value);
std::string json_string(const std::string& bytes);
fs::path absolute_path(const std::string& path, bool resolve = false);
Options parse(int argc, char** argv);
void usage(const std::string& command = "");
void install_signals();
void check_interrupted();
int failure_code();
ProcessResult run(const std::vector<std::string>& arguments, bool checked = true,
                  int timeout_ms = 30000, const std::atomic<bool>* cancelled = nullptr,
                  std::atomic<int>* child_pid = nullptr);
Info read_info(const fs::path& database, bool legacy = false);
std::string status_json(const Options& options);
int index(const Options& options);
void find(const Options& options, const std::function<bool(const std::string&)>& result,
          const std::atomic<bool>* cancelled = nullptr);
void live(const Options& options, const std::function<bool(const std::string&)>& result,
          const std::atomic<bool>* cancelled = nullptr);
[[noreturn]] void text_search(const Options& options);
bool is_office(const std::string& path);
OfficeLabels read_office_labels(const std::string& path);
LabelSummary label_summary(const fs::path& database);
std::string label_summary_json(const LabelSummary& summary);
std::vector<std::string> office_notes(const fs::path& database, const std::vector<std::string>& paths);
void set_hide_restricted(const fs::path& database, bool hide);
int doctor();
Schedule schedule_status(const fs::path& database);
void enable_schedule(const fs::path& database, int minutes);
void disable_schedule(const fs::path& database);
void migrate_schedule(const fs::path& database);
std::string schedule_json(const Schedule& status);

} // namespace blood

#include "core.hpp"

#include <charconv>
#include <iostream>
#include <set>

namespace blood {
namespace {
int integer(const std::string& value) {
    int result;
    auto parsed = std::from_chars(value.data(), value.data()+value.size(), result);
    if (parsed.ec != std::errc{} || parsed.ptr != value.data()+value.size() || result < 0)
        throw std::runtime_error("Expected an integer zero or greater: " + value);
    return result;
}
}

Options parse(int argc, char** argv) {
    Options options;
    options.database = default_database();
    bool literal = false, query_set = false;
    for (int i = 1; i < argc; ++i) {
        std::string arg = argv[i], value;
        auto equals = arg.find('=');
        bool inline_value = !literal && arg.rfind("--", 0) == 0 && equals != std::string::npos;
        if (inline_value) { value = arg.substr(equals+1); arg.resize(equals); }
        auto parameter = [&]() {
            if (inline_value) return value;
            if (++i >= argc) throw std::runtime_error("Missing argument for " + arg);
            return std::string(argv[i]);
        };
        if (!literal && (arg == "-h" || arg == "--help")) {
            options.action = options.command; options.command = "help"; return options;
        }
        if (options.command.empty()) {
            if (arg == "--db") { options.database = absolute_path(parameter()); continue; }
            if (arg == "--version") { options.command = "version"; continue; }
            static const std::set<std::string> commands{"index", "find", "live", "text", "status", "doctor", "auto-refresh", "app",
                                                        "labels", "hide-labeled"};
            if (!commands.count(arg)) throw std::runtime_error("Unknown command: " + arg);
            options.command = arg;
            continue;
        }
        if (!literal && arg == "--") { literal = true; continue; }
        const auto& command = options.command;
        if (!literal && arg.rfind("-", 0) == 0) {
            if (arg == "--threads" && (command == "index" || command == "text" || command == "live"))
                options.threads = integer(parameter());
            else if (arg == "--follow" && (command == "index" || command == "text" || command == "live"))
                options.follow = true;
            else if (arg == "--no-follow" && command == "index") options.follow = false;
            else if (arg == "--exclude" && (command == "index" || command == "live")) {
                options.exclusions_set = true; options.exclude.push_back(parameter());
            } else if (arg == "--clear-excludes" && command == "index") options.clear_excludes = true;
            else if (arg == "--limit" && (command == "find" || command == "live")) options.limit = integer(parameter());
            else if (arg == "--under" && command == "find") options.under = parameter();
            else if (arg == "--label" && command == "find") options.label = parameter();
            else if (arg == "--labeled" && command == "find") options.labeled = true;
            else if (arg == "--protected" && command == "find") options.protected_only = true;
            else if (arg == "--all" && command == "find") options.all = true;
            else if (arg == "--name" && (command == "find" || command == "live")) options.name_only = true;
            else if ((arg == "-0" || arg == "--null") && (command == "find" || command == "live")) options.null_output = true;
            else if (arg == "--json" && (command == "find" || command == "text" || command == "live" ||
                                         command == "labels")) options.json = true;
            else if (arg == "--regex" && (command == "text" || command == "live")) options.regex = true;
            else if (arg == "--case-sensitive" && (command == "text" || command == "live")) options.case_sensitive = true;
            else if (arg == "--binary" && command == "text") options.binary = true;
            else if (arg == "--glob" && command == "text") options.globs.push_back(parameter());
            else if (arg == "--breakdown" && command == "status") options.breakdown = true;
            else if (arg == "--minutes" && command == "auto-refresh") options.minutes = integer(parameter());
            else throw std::runtime_error("Unknown option for " + command + ": " + arg);
            static const std::set<std::string> valued{"--threads", "--exclude", "--limit", "--under", "--glob", "--minutes", "--label"};
            if (inline_value && !valued.count(arg))
                throw std::runtime_error(arg + " does not accept a value.");
        } else if ((command == "find" || command == "text" || command == "live") && !query_set) {
            options.query = arg; query_set = true;
        } else if (command == "index" || command == "text" || command == "live") options.roots.push_back(arg);
        else if ((command == "auto-refresh" || command == "hide-labeled") && options.action.empty()) options.action = arg;
        else throw std::runtime_error("Unexpected argument: " + arg);
    }
    if (options.command.empty()) throw std::runtime_error("Choose a command. Run blood-search --help.");
    bool filtered = !options.label.empty() || options.labeled || options.protected_only;
    if ((options.command == "text" || options.command == "live" || (options.command == "find" && !filtered)) &&
        !query_set)
        throw std::runtime_error("A query is required.");
    if (options.command == "find" && filtered && options.all)
        throw std::runtime_error("--all only applies to normal searches.");
    if (options.command == "hide-labeled" && options.action != "on" && options.action != "off" &&
        options.action != "status")
        throw std::runtime_error("Choose hide-labeled on, off or status.");
    if (options.command == "auto-refresh" && options.action != "enable" &&
        options.action != "disable" && options.action != "status")
        throw std::runtime_error("Choose auto-refresh enable, disable or status.");
    if (options.exclusions_set && options.clear_excludes)
        throw std::runtime_error("--exclude and --clear-excludes cannot be combined.");
    if (options.json && options.null_output)
        throw std::runtime_error("--json and --null cannot be combined.");
    options.database = absolute_path(options.database.string());
    return options;
}

void usage(const std::string& command) {
    std::cout << "Blood Search " BLOOD_VERSION " native\n"
        "Usage: blood-search [--db FILE] COMMAND [OPTIONS]\n"
        "  index [ROOT...]       Build or refresh the filename index with Blood bfd\n"
        "  find QUERY            Search indexed paths by literal substring\n"
        "  live QUERY [ROOT...]  Search the filesystem directly with Blood bfd\n"
        "  text QUERY [ROOT...]  Search contents directly with Blood bgrep\n"
        "  app                   Open the native GTK launcher\n"
        "  status [--breakdown]   Show roots, freshness and index size\n"
        "  labels [--json]       List sensitivity labels found in indexed Office files\n"
        "  hide-labeled on|off|status  Keep labeled and encrypted files out of normal results\n"
        "  doctor                Check SQLite and Blood tools\n"
        "  auto-refresh enable|disable|status [--minutes N]\n";
    if (command == "index") std::cout <<
        "\nOptions: --threads N, --follow, --no-follow, --exclude GLOB, --clear-excludes\n"
        "No roots reuses the saved configuration, or home on the first run.\n";
    if (command == "find") std::cout <<
        "\nOptions: --name, --under DIR, --limit N, -0/--null, --json\n"
        "         --label ID, --labeled, --protected (Office sensitivity labels; QUERY optional)\n"
        "         --all (include files hidden by hide-labeled)\n"
        "Default limit is 0, meaning all matches. Hidden and ignored files are included.\n"
        "ID matches the start of a label GUID, such as the 8-character ID from blood-search labels.\n";
    if (command == "text") std::cout <<
        "\nOptions: --regex, --case-sensitive, --binary, --follow, --json, --glob GLOB, --threads N\n"
        "No roots searches the current directory. Default matching is literal and case-insensitive.\n";
    if (command == "live") std::cout <<
        "\nOptions: --name, --regex, --case-sensitive, --follow, --exclude GLOB, --threads N,\n"
        "         --limit N, -0/--null, --json\n"
        "No index needed. Blood bfd performs discovery and matching. No roots means current directory.\n";
}
} // namespace blood

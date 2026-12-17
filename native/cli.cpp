#include "core.hpp"

#include <glib.h>
#include <iostream>
#include <unistd.h>

int main(int argc, char** argv) {
    blood::install_signals();
    try {
        auto options = blood::parse(argc, argv);
        const auto& command = options.command;
        if (command == "version") { std::cout << BLOOD_VERSION "\n"; return 0; }
        if (command == "help") { blood::usage(options.action); return 0; }
        if (command == "index") {
            int result = blood::index(options);
            blood::migrate_schedule(options.database);
            return result;
        }
        if (command == "find" || command == "live") {
            bool found = false;
            auto emit = [&](const std::string& path) {
                found = true;
                if (options.json) std::cout << "{\"path\":" << blood::json_string(path) << "}\n";
                else if (options.null_output) std::cout << path << '\0';
                else if (isatty(STDOUT_FILENO)) {
                    auto display = blood::valid_utf8(path);
                    bool printable = display == path;
                    for (const char* p = display.c_str(); *p; p = g_utf8_next_char(p))
                        if (!g_unichar_isprint(g_utf8_get_char(p))) printable = false;
                    std::cout << (printable ? path : blood::json_string(path)) << '\n';
                } else std::cout << path << '\n';
                return true;
            };
            if (command == "live") blood::live(options, emit);
            else blood::find(options, emit);
            return found ? 0 : 1;
        }
        if (command == "text") blood::text_search(options);
        if (command == "status") { std::cout << blood::status_json(options) << "\n"; return 0; }
        if (command == "doctor") return blood::doctor();
        if (command == "auto-refresh") {
            if (options.action == "enable") {
                blood::enable_schedule(options.database, options.minutes);
                std::cout << "Auto-refresh enabled every " << options.minutes << " minutes.\n";
            } else if (options.action == "disable") {
                blood::disable_schedule(options.database);
                std::cout << "Auto-refresh disabled.\n";
            } else std::cout << blood::schedule_json(blood::schedule_status(options.database)) << "\n";
            return 0;
        }
        if (command == "app") {
            auto binary = (blood::fs::path(blood::executable()).parent_path() / "blood-search-ui").string();
            std::string database = options.database.string();
            execl(binary.c_str(), binary.c_str(), "--db", database.c_str(), "app", nullptr);
            throw std::runtime_error("The native desktop executable is missing: " + binary);
        }
        return 2;
    } catch (const std::exception& error) {
        std::cerr << "blood-search: " << error.what() << "\n";
        return blood::failure_code();
    }
}

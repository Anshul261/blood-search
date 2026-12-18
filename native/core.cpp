#include "core.hpp"

#include <glib.h>
#include <sqlite3.h>

#include <algorithm>
#include <cerrno>
#include <charconv>
#include <csignal>
#include <cstdio>
#include <cstring>
#include <fcntl.h>
#include <iomanip>
#include <iostream>
#include <memory>
#include <poll.h>
#include <set>
#include <unordered_set>
#include <spawn.h>
#include <sstream>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

extern char** environ;

namespace blood {
namespace {
volatile sig_atomic_t interrupted = 0;

std::string take(gchar* value) {
    std::string result = value ? value : "";
    g_free(value);
    return result;
}

[[noreturn]] void fail_errno(const std::string& what) {
    throw std::runtime_error(what + ": " + std::strerror(errno));
}

struct Database {
    sqlite3* handle = nullptr;
    Database(const std::string& path, int flags) {
        int code = sqlite3_open_v2(path.c_str(), &handle, flags, nullptr);
        if (code != SQLITE_OK) {
            std::string error = handle ? sqlite3_errmsg(handle) : "Cannot open SQLite database.";
            if (handle) sqlite3_close(handle);
            handle = nullptr;
            throw std::runtime_error(error);
        }
        sqlite3_busy_timeout(handle, 5000);
        sqlite3_progress_handler(handle, 1000, [](void*) { return int(interrupted != 0); }, nullptr);
    }
    ~Database() { if (handle) sqlite3_close(handle); }
    Database(const Database&) = delete;
    void exec(const std::string& sql) {
        char* error = nullptr;
        if (sqlite3_exec(handle, sql.c_str(), nullptr, nullptr, &error) != SQLITE_OK) {
            std::string message = error ? error : sqlite3_errmsg(handle);
            sqlite3_free(error);
            throw std::runtime_error(message);
        }
    }
};

struct Statement {
    sqlite3_stmt* handle = nullptr;
    explicit Statement(Database& db, const std::string& sql) {
        if (sqlite3_prepare_v2(db.handle, sql.c_str(), -1, &handle, nullptr) != SQLITE_OK)
            throw std::runtime_error(sqlite3_errmsg(db.handle));
    }
    ~Statement() { sqlite3_finalize(handle); }
    Statement(const Statement&) = delete;
    void text(int i, const std::string& value) {
        if (sqlite3_bind_text(handle, i, value.data(), int(value.size()), SQLITE_TRANSIENT) != SQLITE_OK)
            throw std::runtime_error("Cannot bind SQLite text.");
    }
    void blob(int i, const std::string& value) {
        if (sqlite3_bind_blob(handle, i, value.data(), int(value.size()), SQLITE_TRANSIENT) != SQLITE_OK)
            throw std::runtime_error("Cannot bind SQLite path.");
    }
    void number(int i, long long value) { sqlite3_bind_int64(handle, i, value); }
    bool step() {
        int code = sqlite3_step(handle);
        if (code == SQLITE_ROW) return true;
        if (code == SQLITE_DONE) return false;
        throw std::runtime_error(sqlite3_errmsg(sqlite3_db_handle(handle)));
    }
    std::string bytes(int column) {
        const void* data = sqlite3_column_blob(handle, column);
        int length = sqlite3_column_bytes(handle, column);
        return data ? std::string(static_cast<const char*>(data), length) : "";
    }
    long long integer(int column) { return sqlite3_column_int64(handle, column); }
    void reset() { sqlite3_reset(handle); sqlite3_clear_bindings(handle); }
};

struct File {
    FILE* value;
    File() : value(tmpfile()) { if (!value) fail_errno("Cannot create temporary error log"); }
    ~File() { fclose(value); }
    std::string read(size_t maximum = 4 * 1024 * 1024) {
        rewind(value);
        std::string result;
        char buffer[8192];
        size_t n;
        while ((n = fread(buffer, 1, sizeof buffer, value))) {
            result.append(buffer, n);
            if (result.size() > maximum) result.erase(0, result.size()-maximum);
        }
        return result;
    }
};

struct Child {
    pid_t pid = -1;
    int output = -1;
    gint64 started = g_get_monotonic_time();
    File errors;
    explicit Child(const std::vector<std::string>& args) {
        int pipes[2];
        if (pipe2(pipes, O_CLOEXEC)) fail_errno("Cannot create process pipe");
        std::vector<char*> argv;
        for (const auto& arg : args) argv.push_back(const_cast<char*>(arg.c_str()));
        argv.push_back(nullptr);
        posix_spawn_file_actions_t actions;
        posix_spawn_file_actions_init(&actions);
        posix_spawn_file_actions_adddup2(&actions, pipes[1], STDOUT_FILENO);
        posix_spawn_file_actions_adddup2(&actions, fileno(errors.value), STDERR_FILENO);
        posix_spawn_file_actions_addclose(&actions, pipes[0]);
        posix_spawn_file_actions_addclose(&actions, pipes[1]);
        posix_spawnattr_t attr;
        posix_spawnattr_init(&attr);
        posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETPGROUP | POSIX_SPAWN_SETSIGMASK);
        posix_spawnattr_setpgroup(&attr, 0);
        sigset_t mask;
        sigemptyset(&mask);
        posix_spawnattr_setsigmask(&attr, &mask);
        int code = posix_spawnp(&pid, argv[0], &actions, &attr, argv.data(), environ);
        posix_spawnattr_destroy(&attr);
        posix_spawn_file_actions_destroy(&actions);
        close(pipes[1]);
        if (code) {
            close(pipes[0]);
            pid = -1;
            throw std::runtime_error(args[0] + ": " + std::strerror(code));
        }
        output = pipes[0];
    }
    ~Child() {
        if (output >= 0) close(output);
        if (pid > 0) {
            kill(-pid, SIGKILL);
            while (waitpid(pid, nullptr, 0) < 0 && errno == EINTR) {}
        }
    }
    void stream(const std::function<void(const char*, size_t)>& callback,
                int timeout_ms = 0, const std::atomic<bool>* cancelled = nullptr) {
        char buffer[65536];
        auto started = g_get_monotonic_time();
        for (;;) {
            check_interrupted();
            if (cancelled && cancelled->load()) throw std::runtime_error("Cancelled");
            if (timeout_ms && (g_get_monotonic_time()-started)/1000 > timeout_ms)
                throw std::runtime_error("Process timed out.");
            pollfd descriptor{output, POLLIN, 0};
            int ready = poll(&descriptor, 1, timeout_ms || cancelled ? 100 : -1);
            if (ready == 0) continue;
            if (ready < 0) {
                if (errno == EINTR) continue;
                fail_errno("Cannot poll process output");
            }
            ssize_t n = ::read(output, buffer, sizeof buffer);
            if (n == 0) break;
            if (n < 0) {
                if (errno == EINTR) continue;
                fail_errno("Cannot read Blood process output");
            }
            callback(buffer, size_t(n));
        }
        close(output);
        output = -1;
    }
    int wait(int timeout_ms = 0, const std::atomic<bool>* cancelled = nullptr) {
        int status;
        for (;;) {
            check_interrupted();
            if (cancelled && cancelled->load()) throw std::runtime_error("Cancelled");
            if (timeout_ms && (g_get_monotonic_time()-started)/1000 > timeout_ms)
                throw std::runtime_error("Process timed out.");
            auto result = waitpid(pid, &status, WNOHANG);
            if (result == pid) break;
            if (result < 0 && errno != EINTR) fail_errno("Cannot wait for Blood process");
            poll(nullptr, 0, 5);
        }
        pid = -1;
        return WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
    }
};

struct Lock {
    int fd = -1;
    explicit Lock(const fs::path& path) {
        fd = open(path.c_str(), O_CREAT | O_RDWR | O_CLOEXEC, 0600);
        if (fd < 0) fail_errno("Cannot open index lock");
        if (flock(fd, LOCK_EX | LOCK_NB)) {
            close(fd); fd = -1;
            throw std::runtime_error("Another index refresh is already running.");
        }
    }
    ~Lock() { if (fd >= 0) close(fd); }
};

struct Temporary {
    fs::path path;
    explicit Temporary(const fs::path& directory, const std::string& prefix = ".index-") {
        std::string pattern = (directory / (prefix + "XXXXXX.tmp")).string();
        std::vector<char> name(pattern.begin(), pattern.end());
        name.push_back(0);
        int fd = mkstemps(name.data(), 4);
        if (fd < 0) fail_errno("Cannot create staging file");
        close(fd);
        path = name.data();
    }
    ~Temporary() { if (!path.empty()) { std::error_code error; fs::remove(path, error); } }
};

std::string home() {
    const char* value = g_get_home_dir();
    if (!value || !*value) throw std::runtime_error("Home directory is unavailable.");
    return value;
}

// SQLite JSON preserves Python's surrogate-escaped filesystem bytes as CESU-8.
std::string filesystem_json_value(const std::string& text) {
    std::string result;
    for (size_t i = 0; i < text.size(); ++i) {
        unsigned char a = text[i];
        if (i+2 < text.size() && a == 0xed) {
            unsigned char b = text[i+1], c = text[i+2];
            if ((b == 0xb2 || b == 0xb3) && c >= 0x80 && c <= 0xbf) {
                unsigned value = ((a & 15) << 12) | ((b & 63) << 6) | (c & 63);
                if (value >= 0xdc80 && value <= 0xdcff) {
                    result.push_back(char(value - 0xdc00)); i += 2; continue;
                }
            }
        }
        result.push_back(char(a));
    }
    return result;
}

void validate_schema(Database& db, bool legacy) {
    Statement statement(db, "PRAGMA user_version");
    statement.step();
    auto version = statement.integer(0);
    if (version != schema && !(legacy && version == 1))
        throw std::runtime_error("Unsupported index version. Use a new --db location or restore a supported index.");
}

std::string metadata(Database& db) {
    Statement statement(db, "SELECT value FROM metadata");
    if (!statement.step()) throw std::runtime_error("Index metadata is missing.");
    std::string raw = statement.bytes(0);
    Statement valid(db, "SELECT json_type(?)");
    valid.text(1, raw); valid.step();
    if (valid.bytes(0) != "object") throw std::runtime_error("Invalid index metadata.");
    return raw;
}

Info parse_info(Database& db, const std::string& raw) {
    Info result;
    Statement fields(db, "SELECT json_extract(?,'$.files'),json_extract(?,'$.built_at'),"
                         "json_extract(?,'$.checked_at'),json_extract(?,'$.fingerprint'),"
                         "json_extract(?,'$.follow'),json_extract(?,'$.scan_warnings'),"
                         "json_extract(?,'$.hide_restricted')");
    for (int i = 1; i <= 7; ++i) fields.text(i, raw);
    fields.step();
    result.files = fields.integer(0);
    result.built_at = fields.bytes(1);
    result.checked_at = fields.bytes(2);
    result.fingerprint = fields.bytes(3);
    result.follow = fields.integer(4);
    result.warnings = fields.integer(5);
    result.hide_restricted = fields.integer(6);
    for (const auto& property : {"roots", "exclude"}) {
        Statement array(db, std::string("SELECT value FROM json_each(?, '$.") + property + "')");
        array.text(1, raw);
        auto& destination = std::string(property) == "roots" ? result.roots : result.exclude;
        while (array.step()) destination.push_back(filesystem_json_value(array.bytes(0)));
    }
    return result;
}

std::string json_array(const std::vector<std::string>& values) {
    std::string result = "[";
    for (size_t i = 0; i < values.size(); ++i) {
        if (i) result += ",";
        result += json_string(values[i]);
    }
    return result + "]";
}

std::string timestamp() {
    GDateTime* now = g_date_time_new_now_utc();
    auto value = take(g_date_time_format(now, "%Y-%m-%dT%H:%M:%S.%f+00:00"));
    g_date_time_unref(now);
    return value;
}

std::string encode_info(const Info& info) {
    return "{\"roots\":" + json_array(info.roots) +
        ",\"files\":" + std::to_string(info.files) +
        ",\"built_at\":" + json_string(info.built_at) +
        ",\"checked_at\":" + json_string(info.checked_at) +
        ",\"fingerprint\":" + json_string(info.fingerprint) +
        ",\"follow\":" + (info.follow ? "true" : "false") +
        ",\"exclude\":" + json_array(info.exclude) +
        ",\"scan_warnings\":" + (info.warnings ? "true" : "false") +
        ",\"hide_restricted\":" + (info.hide_restricted ? "true" : "false") + "}";
}

std::string checksum(const std::string& value) {
    return take(g_compute_checksum_for_data(G_CHECKSUM_SHA256,
                reinterpret_cast<const guchar*>(value.data()), value.size()));
}

std::string unit_name(const fs::path& database) {
    return "super-search-refresh-" + checksum(database.string()).substr(0, 16);
}

fs::path unit_directory() {
    const char* env = g_getenv("XDG_CONFIG_HOME");
    return (env && *env ? fs::path(env) : fs::path(home()) / ".config") / "systemd/user";
}

std::string systemd_arg(const std::string& value) {
    std::string result = "\"";
    for (unsigned char c : value) {
        if (c < 32 || c == 127) throw std::runtime_error("Systemd paths cannot contain control characters.");
        if (c == '\\' || c == '"') result += '\\';
        if (c == '%' || c == '$') result += c;
        result += c;
    }
    return result + "\"";
}

void atomic_write(const fs::path& path, const std::string& content) {
    Temporary temporary(path.parent_path(), ".unit-");
    int fd = open(temporary.path.c_str(), O_WRONLY | O_TRUNC | O_CLOEXEC);
    if (fd < 0) fail_errno("Cannot write user unit");
    size_t offset = 0;
    while (offset < content.size()) {
        ssize_t n = write(fd, content.data()+offset, content.size()-offset);
        if (n < 0) { int error = errno; close(fd); errno = error; fail_errno("Cannot write user unit"); }
        offset += size_t(n);
    }
    if (fsync(fd)) { close(fd); fail_errno("Cannot sync user unit"); }
    close(fd);
    fs::rename(temporary.path, path);
}

std::vector<std::string> candidate_grams(const std::string& query) {
    std::vector<size_t> characters;
    for (size_t i = 0; i < query.size();) {
        characters.push_back(i);
        i = size_t(g_utf8_next_char(query.data()+i) - query.data());
    }
    characters.push_back(query.size());
    std::vector<std::string> grams;
    std::set<std::string> seen;
    for (size_t i = 0; i+3 < characters.size(); ++i) {
        auto gram = query.substr(characters[i], characters[i+3]-characters[i]);
        if (seen.insert(gram).second) grams.push_back(gram);
    }
    if (grams.size() > 16) {
        std::vector<std::string> sample;
        for (size_t i = 0; i < 16; ++i) sample.push_back(grams[i*(grams.size()-1)/15]);
        grams = std::move(sample);
    }
    return grams;
}

bool has_gram_counts(Database& db) {
    Statement table(db, "SELECT 1 FROM sqlite_master WHERE type='table' AND name='path_grams'");
    return table.step();
}

void add_gram_counts(Database& db) {
    if (has_gram_counts(db)) return;
    db.exec("CREATE VIRTUAL TABLE temp.blood_vocab USING fts5vocab(main,paths,'row');"
            "CREATE TABLE path_grams(term TEXT PRIMARY KEY,docs INTEGER NOT NULL) WITHOUT ROWID;"
            "INSERT INTO path_grams SELECT term,doc FROM temp.blood_vocab;"
            "DROP TABLE temp.blood_vocab;");
}

std::string candidates(Database& db, const std::string& query) {
    auto grams = candidate_grams(query);
    if (has_gram_counts(db)) {
        // Frequencies affect candidate order only. Every result still gets a full substring check.
        std::vector<std::pair<long long, std::string>> ranked;
        Statement count(db, "SELECT docs FROM path_grams WHERE term=?");
        for (const auto& gram : grams) {
            count.text(1, gram);
            ranked.emplace_back(count.step() ? count.integer(0) : 0, gram);
            count.reset();
        }
        std::sort(ranked.begin(), ranked.end());
        if (!ranked.empty()) {
            grams = {ranked[0].second};
            if (ranked.size() > 1 && ranked[0].first > 32) grams.push_back(ranked[1].second);
        }
    }
    std::string result;
    for (const auto& gram : grams) {
        if (!result.empty()) result += " AND ";
        result += '"';
        for (char c : gram) { if (c == '"') result += '"'; result += c; }
        result += '"';
    }
    return result;
}

bool has_table(Database& db, const char* name) {
    Statement table(db, "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?");
    table.text(1, name);
    return table.step();
}

struct Cached { long long size, mtime; std::string labels; bool encrypted, readable; };

// Label metadata for every indexed Office file. Unchanged files (same size and mtime) reuse the cache.
std::string refresh_labels(Database& db, Database* cache) {
    db.exec("CREATE TABLE IF NOT EXISTS office(path BLOB PRIMARY KEY,size INTEGER NOT NULL,"
            "mtime INTEGER NOT NULL,labels TEXT NOT NULL,encrypted INTEGER NOT NULL,"
            "readable INTEGER NOT NULL) WITHOUT ROWID");
    std::unordered_map<std::string, Cached> previous;
    if (cache && has_table(*cache, "office")) {
        Statement rows(*cache, "SELECT path,size,mtime,labels,encrypted,readable FROM office");
        while (rows.step())
            previous[rows.bytes(0)] = {rows.integer(1), rows.integer(2), rows.bytes(3),
                                       rows.integer(4) != 0, rows.integer(5) != 0};
    }
    db.exec("DELETE FROM office");
    Statement paths(db, "SELECT path FROM files");
    Statement insert(db, "INSERT OR REPLACE INTO office VALUES(?,?,?,?,?,?)");
    long long office = 0, labeled = 0, encrypted = 0, read = 0;
    std::vector<std::pair<std::string, Cached>> found;
    std::vector<size_t> pending;
    while (paths.step()) {
        check_interrupted();
        auto path = paths.bytes(0);
        if (!is_office(path)) continue;
        struct stat value{};
        if (stat(path.c_str(), &value) || !S_ISREG(value.st_mode)) continue;
        long long mtime = value.st_mtim.tv_sec * 1000000000LL + value.st_mtim.tv_nsec;
        auto hit = previous.find(path);
        if (hit != previous.end() && hit->second.size == value.st_size && hit->second.mtime == mtime)
            found.emplace_back(path, hit->second);
        else {
            found.emplace_back(path, Cached{value.st_size, mtime, "", false, false});
            pending.push_back(found.size()-1);
        }
    }
    // The reader runs in its own process so search startup never loads libgsf, and a crash on one
    // malformed file only marks its batch unreadable.
    auto reader = (fs::path(executable()).parent_path() / "blood-search-office").string();
    for (size_t begin = 0; begin < pending.size(); begin += 256) {
        check_interrupted();
        size_t end = std::min(pending.size(), begin+256);
        std::vector<std::string> args{reader};
        for (size_t i = begin; i < end; ++i) args.push_back(found[pending[i]].first);
        if (access(reader.c_str(), X_OK)) throw std::runtime_error("Office label reader is missing: " + reader);
        auto result = run(args, false, 120000);
        std::istringstream lines(result.output);
        std::string line;
        size_t i = begin;
        for (; result.code == 0 && i < end && std::getline(lines, line); ++i) {
            auto& entry = found[pending[i]].second;
            std::istringstream fields(line);
            int is_encrypted = 0, is_readable = 0;
            fields >> is_encrypted >> is_readable;
            entry.encrypted = is_encrypted; entry.readable = is_readable;
            for (std::string id; fields >> id;) entry.labels += (entry.labels.empty() ? "" : " ") + id;
        }
        if (i != end) std::cerr << "Office label reader failed on " << end-begin << " files; marked unreadable.\n";
        read += end-begin;
    }
    for (const auto& [path, entry] : found) {
        insert.blob(1, path); insert.number(2, entry.size); insert.number(3, entry.mtime);
        insert.text(4, entry.labels); insert.number(5, entry.encrypted); insert.number(6, entry.readable);
        insert.step(); insert.reset();
        labeled += !entry.labels.empty();
        encrypted += entry.encrypted;
        ++office;
    }
    if (!office) return "";
    return "Office files: " + std::to_string(office) + " (" + std::to_string(labeled) + " labeled, " +
           std::to_string(encrypted) + " encrypted, " + std::to_string(read) + " read).\n";
}
} // namespace

bool is_office(const std::string& path) {
    // Legacy .dot and .pot are left out: on most machines they are Graphviz and gettext files.
    static const std::set<std::string> extensions{
        "doc", "docm", "docx", "dotm", "dotx", "potm", "potx", "pps", "ppsm", "ppsx",
        "ppt", "pptm", "pptx", "xls", "xlsb", "xlsm", "xlsx", "xlt", "xltm", "xltx"};
    auto slash = path.find_last_of('/');
    auto dot = path.find_last_of('.');
    if (dot == std::string::npos || (slash != std::string::npos && dot < slash)) return false;
    std::string extension = path.substr(dot+1);
    if (extension.size() > 4) return false;
    for (auto& c : extension) c = g_ascii_tolower(c);
    return extensions.count(extension) > 0;
}

void install_signals() {
    struct sigaction action{};
    action.sa_handler = [](int signal) { interrupted = signal; };
    sigemptyset(&action.sa_mask);
    sigaction(SIGINT, &action, nullptr);
    sigaction(SIGTERM, &action, nullptr);
    signal(SIGPIPE, SIG_DFL);
    umask(0077);
}

void check_interrupted() {
    if (interrupted) throw std::runtime_error("Interrupted");
}

int failure_code() { return interrupted ? 130 : 2; }

std::string executable() {
    std::vector<char> buffer(4096);
    ssize_t length = readlink("/proc/self/exe", buffer.data(), buffer.size()-1);
    if (length < 0) fail_errno("Cannot locate executable");
    return std::string(buffer.data(), size_t(length));
}

fs::path assets_directory() {
    auto parent = fs::path(executable()).parent_path();
    if (fs::exists(parent / "assets/desktop.css")) return parent / "assets";
    auto source = parent.parent_path().parent_path() / "assets";
    if (fs::exists(source / "desktop.css")) return source;
    throw std::runtime_error("Application assets are missing.");
}

fs::path default_database() {
    const char* env = g_getenv("XDG_CACHE_HOME");
    return (env && *env ? fs::path(env) : fs::path(home()) / ".cache") / "super-search/index.sqlite3";
}

std::string tool(const std::string& name) {
    auto bundled = fs::path(executable()).parent_path() / "bin" / name;
    if (access(bundled.c_str(), X_OK) == 0) return bundled.string();
    gchar* found = g_find_program_in_path(name.c_str());
    if (found) return take(found);
    auto local = fs::path(home()) / ".local/bin" / name;
    if (access(local.c_str(), X_OK) == 0) return local.string();
    throw std::runtime_error(name + " is missing. Install it from https://blood-lang.org/" + name);
}

fs::path absolute_path(const std::string& value, bool resolve) {
    std::string path = value;
    if (path == "~") path = home();
    else if (path.rfind("~/", 0) == 0) path = home() + path.substr(1);
    auto result = fs::absolute(path).lexically_normal();
    return resolve ? fs::weakly_canonical(result) : result;
}

std::string valid_utf8(const std::string& value) {
    std::string result;
    for (size_t i = 0; i < value.size();) {
        unsigned char lead = value[i];
        size_t wanted = lead < 0x80 ? 1 : lead >= 0xc2 && lead <= 0xdf ? 2 :
                        lead >= 0xe0 && lead <= 0xef ? 3 : lead >= 0xf0 && lead <= 0xf4 ? 4 : 0;
        if (wanted == 1) { result += value[i++]; continue; }
        size_t prefix = 1;
        bool valid = wanted != 0;
        for (size_t j = 1; valid && j < wanted; ++j) {
            if (i+j >= value.size()) { valid = false; break; }
            unsigned char c = value[i+j];
            if (c < 0x80 || c > 0xbf ||
                (j == 1 && ((lead == 0xe0 && c < 0xa0) || (lead == 0xed && c > 0x9f) ||
                            (lead == 0xf0 && c < 0x90) || (lead == 0xf4 && c > 0x8f)))) {
                valid = false; break;
            }
            ++prefix;
        }
        if (valid) { result.append(value, i, wanted); i += wanted; }
        else { result += "\xef\xbf\xbd"; i += prefix; }
    }
    return result;
}

std::string fold(const std::string& value) {
    auto valid = valid_utf8(value);
    return take(g_utf8_casefold(valid.data(), valid.size()));
}

std::string json_string(const std::string& bytes) {
    std::string result = "\"";
    for (size_t i = 0; i < bytes.size();) {
        unsigned char c = bytes[i];
        if (c == '"' || c == '\\') { result += '\\'; result += c; ++i; }
        else if (c < 32 || c == 127) {
            char escaped[8]; snprintf(escaped, sizeof escaped, "\\u%04x", c);
            result += escaped; ++i;
        } else if (c < 128) { result += c; ++i; }
        else {
            gunichar code = g_utf8_get_char_validated(bytes.data()+i, bytes.size()-i);
            if (code == gunichar(-1) || code == gunichar(-2)) {
                char escaped[8]; snprintf(escaped, sizeof escaped, "\\udc%02x", c);
                result += escaped; ++i;
            } else {
                size_t length = size_t(g_utf8_next_char(bytes.data()+i)-(bytes.data()+i));
                char escaped[16];
                if (code <= 0xffff) snprintf(escaped, sizeof escaped, "\\u%04x", code);
                else {
                    auto value = code - 0x10000;
                    snprintf(escaped, sizeof escaped, "\\u%04x\\u%04x",
                             0xd800+(value >> 10), 0xdc00+(value & 1023));
                }
                result += escaped; i += length;
            }
        }
    }
    return result + "\"";
}

ProcessResult run(const std::vector<std::string>& arguments, bool checked,
                  int timeout_ms, const std::atomic<bool>* cancelled, std::atomic<int>* child_pid) {
    if (cancelled && cancelled->load()) throw std::runtime_error("Cancelled");
    Child child(arguments);
    struct Reset {
        std::atomic<int>* pid;
        ~Reset() { if (pid) pid->store(0); }
    } reset{child_pid};
    if (child_pid) child_pid->store(child.pid);
    std::string output;
    child.stream([&](const char* data, size_t length) {
        output.append(data, length);
        if (output.size() > 4*1024*1024) throw std::runtime_error("Process output exceeded 4 MiB.");
    }, timeout_ms, cancelled);
    ProcessResult result{child.wait(timeout_ms, cancelled), output, child.errors.read()};
    if (checked && result.code)
        throw std::runtime_error(result.error.empty() ? arguments[0] + " failed." : result.error);
    return result;
}

Info read_info(const fs::path& path, bool legacy) {
    if (!fs::is_regular_file(path))
        throw std::runtime_error("No index yet. Run: blood-search index /path/to/files");
    Database db(path.string(), SQLITE_OPEN_READONLY);
    validate_schema(db, legacy);
    auto result = parse_info(db, metadata(db));
    result.bytes = fs::file_size(path);
    return result;
}

std::string status_json(const Options& options) {
    Info info = read_info(options.database);
    std::string result = encode_info(info);
    result.pop_back();
    std::ostringstream size;
    size << std::fixed << std::setprecision(2) << (info.files ? double(info.bytes)/info.files : 0);
    result += ",\"database\":" + json_string(options.database.string()) +
              ",\"bytes\":" + std::to_string(info.bytes) +
              ",\"bytes_per_path\":" + size.str() + ",\"schema\":2";
    if (options.breakdown) {
        try {
            Database db(options.database.string(), SQLITE_OPEN_READONLY);
            Statement table(db, "SELECT name,sum(pgsize) FROM dbstat GROUP BY name");
            std::string parts;
            while (table.step()) {
                if (!parts.empty()) parts += ",";
                parts += json_string(table.bytes(0)) + ":" + std::to_string(table.integer(1));
            }
            result += ",\"storage_bytes\":{" + parts + "}";
        } catch (const std::exception&) { result += ",\"storage_bytes\":null"; }
    }
    return result + "}";
}

int index(const Options& options) {
    auto started = g_get_monotonic_time();
    Info saved;
    if (fs::exists(options.database)) saved = read_info(options.database, true);
    Info info;
    info.roots = options.roots.empty() ? saved.roots : options.roots;
    info.hide_restricted = saved.hide_restricted;
    if (info.roots.empty()) info.roots.push_back(home());
    std::set<std::string> seen;
    std::vector<std::string> roots;
    for (const auto& value : info.roots) {
        auto root = absolute_path(value, true);
        if (!fs::is_directory(root)) throw std::runtime_error("Not a readable directory: " + root.string());
        if (seen.insert(root.string()).second) roots.push_back(root.string());
    }
    info.roots = std::move(roots);
    info.follow = options.follow.value_or(options.roots.empty() ? saved.follow : false);
    info.exclude = options.exclusions_set ? options.exclude :
                   options.roots.empty() ? saved.exclude : std::vector<std::string>{};
    if (options.clear_excludes) info.exclude.clear();
    std::vector<std::string> command{tool("bfd"), "-H", "-I", "-a", "-0", "-t", "f", "-t", "l",
                                     "--show-errors", "-c", "never", "-j", std::to_string(options.threads)};
    if (info.follow) command.push_back("--follow");
    for (const auto& pattern : info.exclude) { command.push_back("--exclude"); command.push_back(pattern); }
    command.insert(command.end(), {"--", ""});
    command.insert(command.end(), info.roots.begin(), info.roots.end());
    fs::create_directories(options.database.parent_path());
    auto lock_path = options.database.string() + ".lock";
    Lock lock(lock_path);
    Temporary staging(options.database.parent_path());
    std::string office;
    {
        Database db(staging.path.string(), SQLITE_OPEN_READWRITE);
        db.exec("PRAGMA journal_mode=OFF;PRAGMA synchronous=OFF;PRAGMA cache_size=-8192;"
                "PRAGMA temp_store=FILE;CREATE TABLE files(id INTEGER PRIMARY KEY,path BLOB NOT NULL);"
                "CREATE TEMP TABLE scanned(path BLOB PRIMARY KEY) WITHOUT ROWID;"
                "CREATE TABLE metadata(value TEXT NOT NULL);"
                "CREATE VIRTUAL TABLE paths USING fts5(search_path,content='',columnsize=0,"
                "tokenize='trigram case_sensitive 1',detail=none);BEGIN");
        std::set<std::string> own{options.database.string(), staging.path.string(), lock_path};
        {
            Statement insert(db, "INSERT OR IGNORE INTO scanned(path) VALUES(?)");
            Child child(command);
            std::string pending;
            child.stream([&](const char* bytes, size_t length) {
                pending.append(bytes, length);
                size_t start = 0, end;
                while ((end = pending.find('\0', start)) != std::string::npos) {
                    std::string path = pending.substr(start, end-start);
                    if (!path.empty() && !own.count(path)) {
                        insert.blob(1, path); insert.step(); insert.reset();
                    }
                    start = end+1;
                }
                pending.erase(0, start);
            });
            int code = child.wait();
            auto errors = child.errors.read();
            info.warnings = !errors.empty();
            std::cerr << errors;
            if (code) throw std::runtime_error("bfd exited with " + std::to_string(code) + ". Previous index kept.");
            if (!pending.empty()) throw std::runtime_error("bfd returned an incomplete path record.");
        }
        std::unique_ptr<GChecksum, decltype(&g_checksum_free)> digest(
            g_checksum_new(G_CHECKSUM_SHA256), g_checksum_free);
        {
            Statement rows(db, "SELECT path FROM scanned ORDER BY path");
            while (rows.step()) {
                check_interrupted();
                auto raw = rows.bytes(0);
                unsigned char length[8];
                auto size = uint64_t(raw.size());
                for (int i = 7; i >= 0; --i) { length[i] = size & 255; size >>= 8; }
                g_checksum_update(digest.get(), length, 8);
                g_checksum_update(digest.get(), reinterpret_cast<const guchar*>(raw.data()), raw.size());
                ++info.files;
            }
        }
        info.fingerprint = g_checksum_get_string(digest.get());
        info.built_at = info.checked_at = timestamp();
        if (info.fingerprint == saved.fingerprint) {
            info.built_at = saved.built_at;
            Database old(options.database.string(), SQLITE_OPEN_READWRITE);
            old.exec("BEGIN");
            add_gram_counts(old);
            office = refresh_labels(old, &old);
            {
                Statement update(old, "UPDATE metadata SET value=?");
                update.text(1, encode_info(info)); update.step();
            }
            old.exec("COMMIT");
            std::cout << "Checked " << info.files << " paths in " <<
                double(g_get_monotonic_time()-started)/1e6 << "s. No path changes.\n" << office;
            return 0;
        }
        db.exec("INSERT INTO files(path) SELECT path FROM scanned ORDER BY path");
        {
            std::unique_ptr<Database> cache;
            if (fs::is_regular_file(options.database))
                cache = std::make_unique<Database>(options.database.string(), SQLITE_OPEN_READONLY);
            office = refresh_labels(db, cache.get());
        }
        {
            Statement rows(db, "SELECT id,path FROM files");
            Statement insert(db, "INSERT INTO paths(rowid,search_path) VALUES(?,?)");
            while (rows.step()) {
                check_interrupted();
                insert.number(1, rows.integer(0));
                insert.text(2, fold(rows.bytes(1)));
                insert.step(); insert.reset();
            }
            Statement insert_meta(db, "INSERT INTO metadata VALUES(?)");
            insert_meta.text(1, encode_info(info)); insert_meta.step();
        }
        db.exec("INSERT INTO paths(paths) VALUES('optimize')");
        add_gram_counts(db);
        db.exec("PRAGMA user_version=2;COMMIT;VACUUM");
    }
    check_interrupted();
    int fd = open(staging.path.c_str(), O_RDONLY | O_CLOEXEC);
    if (fd < 0) fail_errno("Cannot sync index");
    if (fsync(fd)) { close(fd); fail_errno("Cannot sync index"); }
    close(fd);
    fs::rename(staging.path, options.database);
    fd = open(options.database.parent_path().c_str(), O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (fd < 0) fail_errno("Cannot sync index directory");
    if (fsync(fd)) { close(fd); fail_errno("Cannot sync index directory"); }
    close(fd);
    std::cout << "Indexed " << info.files << " paths in " <<
        double(g_get_monotonic_time()-started)/1e6 << "s. " <<
        double(fs::file_size(options.database))/1048576 << " MiB.\n" << office;
    if (info.warnings) std::cerr << "Some entries could not be scanned; see bfd's warnings above.\n";
    return 0;
}

void find(const Options& options, const std::function<bool(const std::string&)>& result,
          const std::atomic<bool>* cancelled) {
    bool filtered = !options.label.empty() || options.labeled || options.protected_only;
    auto query = fold(options.query);
    if ((query.empty() && !filtered) || query.find('\0') != std::string::npos)
        throw std::runtime_error("Query must be nonempty and contain no NUL bytes.");
    if (!fs::is_regular_file(options.database))
        throw std::runtime_error("No index yet. Run: blood-search index /path/to/files");
    Database db(options.database.string(), SQLITE_OPEN_READONLY);
    validate_schema(db, false);
    db.exec("PRAGMA cache_size=-4096");
    bool office = has_table(db, "office");
    if (filtered && !office) throw std::runtime_error("No label data yet. Run: blood-search index");
    std::string label;
    for (char c : options.label) if (c != '{' && c != '}') label += g_ascii_tolower(c);
    std::unordered_set<std::string> hidden;
    if (!filtered && !options.all && office) {
        Statement setting(db, "SELECT json_extract(value,'$.hide_restricted') FROM metadata");
        if (setting.step() && setting.integer(0)) {
            Statement restricted(db, "SELECT path FROM office WHERE labels<>'' OR encrypted");
            while (restricted.step()) hidden.insert(restricted.bytes(0));
        }
    }
    sqlite3_progress_handler(db.handle, 1000, [](void* pointer) {
        auto flag = static_cast<const std::atomic<bool>*>(pointer);
        return int(interrupted || (flag && flag->load()));
    }, const_cast<std::atomic<bool>*>(cancelled));
    bool indexed = !filtered && g_utf8_strlen(query.c_str(), query.size()) >= 3;
    Statement rows(db, filtered ? "SELECT path,labels,encrypted FROM office ORDER BY path" : indexed ?
        "SELECT f.path FROM paths JOIN files f ON f.id=paths.rowid WHERE paths MATCH ?" :
        "SELECT path FROM files");
    if (indexed) rows.text(1, candidates(db, query));
    std::string prefix;
    if (!options.under.empty()) {
        prefix = absolute_path(options.under.string(), true).string();
        if (prefix.back() != '/') prefix += '/';
    }
    int count = 0;
    while (rows.step()) {
        check_interrupted();
        if (cancelled && cancelled->load()) return;
        auto raw = rows.bytes(0);
        if (filtered) {
            auto labels = rows.bytes(1);
            if (options.labeled && labels.empty()) continue;
            if (options.protected_only && !rows.integer(2)) continue;
            if (!label.empty() && (" " + labels).find(" " + label) == std::string::npos) continue;
        } else if (hidden.count(raw)) continue;
        if (!query.empty() && fold(raw).find(query) == std::string::npos) continue;
        if (!prefix.empty() && raw.compare(0, prefix.size(), prefix) != 0) continue;
        if (options.name_only && !query.empty() &&
            fold(raw.substr(raw.find_last_of('/')+1)).find(query) == std::string::npos)
            continue;
        if (!result(raw)) return;
        if (options.limit && ++count >= options.limit) return;
    }
}

void live(const Options& options, const std::function<bool(const std::string&)>& result,
          const std::atomic<bool>* cancelled) {
    if (options.query.empty()) throw std::runtime_error("A nonempty query is required.");
    std::vector<std::string> command{tool("bfd"), "-H", "-I", "-a", "-0", "-t", "f", "-t", "l",
        "--show-errors", "-c", "never", "-j", std::to_string(options.threads)};
    if (!options.name_only) command.push_back("-p");
    if (!options.regex) command.push_back("-F");
    command.push_back(options.case_sensitive ? "-s" : "-i");
    if (options.follow.value_or(false)) command.push_back("--follow");
    for (const auto& pattern : options.exclude) { command.push_back("--exclude"); command.push_back(pattern); }
    command.insert(command.end(), {"--", options.query});
    if (options.roots.empty()) command.push_back(fs::current_path().string());
    else for (const auto& root : options.roots) command.push_back(absolute_path(root).string());
    struct Limit {};
    try {
        Child child(command);
        std::string pending;
        std::unordered_set<std::string> seen;
        int count = 0;
        child.stream([&](const char* data, size_t length) {
            pending.append(data, length);
            size_t start = 0, end;
            while ((end = pending.find('\0', start)) != std::string::npos) {
                auto path = pending.substr(start, end-start);
                start = end+1;
                if (path.empty()) continue;
                if (options.roots.size() > 1 && !seen.insert(path).second) continue;
                if (!result(path) || (options.limit && ++count >= options.limit)) throw Limit{};
            }
            pending.erase(0, start);
        }, 0, cancelled);
        int code = child.wait(0, cancelled);
        auto errors = child.errors.read();
        if (!errors.empty()) std::cerr << errors;
        if (code) throw std::runtime_error("bfd exited with " + std::to_string(code));
        if (!pending.empty()) throw std::runtime_error("bfd returned an incomplete path record.");
    } catch (const Limit&) {}
}

[[noreturn]] void text_search(const Options& options) {
    std::vector<std::string> command{tool("bgrep"), "--no-config", "--hidden", "--no-ignore",
        "--line-number", "--with-filename", "--no-heading", "--color", "never",
        "-j", std::to_string(options.threads)};
    if (!options.regex) command.push_back("--fixed-strings");
    if (!options.case_sensitive) command.push_back("--ignore-case");
    if (options.follow.value_or(false)) command.push_back("--follow");
    if (options.binary) command.push_back("--text");
    if (options.json) command.push_back("--json");
    for (const auto& pattern : options.globs) { command.push_back("--glob"); command.push_back(pattern); }
    command.insert(command.end(), {"-e", options.query, "--"});
    if (options.roots.empty()) command.push_back(fs::current_path().string());
    else for (const auto& root : options.roots) command.push_back(absolute_path(root).string());
    std::vector<char*> argv;
    for (auto& arg : command) argv.push_back(arg.data());
    argv.push_back(nullptr);
    execv(argv[0], argv.data());
    fail_errno("Cannot start bgrep");
}

LabelSummary label_summary(const fs::path& database) {
    LabelSummary summary;
    if (!fs::is_regular_file(database)) return summary;
    Database db(database.string(), SQLITE_OPEN_READONLY);
    validate_schema(db, false);
    if (!has_table(db, "office")) return summary;
    summary.available = true;
    std::unordered_map<std::string, long long> counts;
    Statement rows(db, "SELECT labels,encrypted,readable FROM office");
    while (rows.step()) {
        ++summary.office;
        std::istringstream ids(rows.bytes(0));
        bool any = false;
        for (std::string id; ids >> id; any = true) ++counts[id];
        summary.labeled += any;
        summary.encrypted += rows.integer(1) != 0;
        summary.unreadable += rows.integer(2) == 0;
    }
    for (const auto& [id, files] : counts) summary.labels.push_back({id, files});
    std::sort(summary.labels.begin(), summary.labels.end(), [](const LabelCount& a, const LabelCount& b) {
        return a.files != b.files ? a.files > b.files : a.id < b.id;
    });
    return summary;
}

std::string label_summary_json(const LabelSummary& summary) {
    std::string labels;
    for (const auto& label : summary.labels) {
        if (!labels.empty()) labels += ",";
        labels += "{\"id\":" + json_string(label.id) + ",\"short\":" + json_string(label.id.substr(0, 8)) +
                  ",\"files\":" + std::to_string(label.files) + "}";
    }
    return "{\"available\":" + std::string(summary.available ? "true" : "false") +
           ",\"office_files\":" + std::to_string(summary.office) + ",\"labeled\":" + std::to_string(summary.labeled) +
           ",\"encrypted\":" + std::to_string(summary.encrypted) + ",\"unreadable\":" +
           std::to_string(summary.unreadable) + ",\"labels\":[" + labels + "]}";
}

std::vector<std::string> office_notes(const fs::path& database, const std::vector<std::string>& paths) {
    std::vector<std::string> notes(paths.size());
    Database db(database.string(), SQLITE_OPEN_READONLY);
    if (!has_table(db, "office")) return notes;
    Statement row(db, "SELECT labels,encrypted FROM office WHERE path=?");
    for (size_t i = 0; i < paths.size(); ++i) {
        if (!is_office(paths[i])) continue;
        row.blob(1, paths[i]);
        if (row.step()) {
            std::string note = row.integer(1) ? "Encrypted" : "";
            std::istringstream ids(row.bytes(0));
            for (std::string id; ids >> id;) note += (note.empty() ? "Label " : " · Label ") + id.substr(0, 8);
            notes[i] = note;
        }
        row.reset();
    }
    return notes;
}

void set_hide_restricted(const fs::path& database, bool hide) {
    if (!fs::is_regular_file(database))
        throw std::runtime_error("No index yet. Run: blood-search index /path/to/files");
    Lock lock(database.string() + ".lock");
    Database db(database.string(), SQLITE_OPEN_READWRITE);
    validate_schema(db, false);
    auto info = parse_info(db, metadata(db));
    info.hide_restricted = hide;
    Statement update(db, "UPDATE metadata SET value=?");
    update.text(1, encode_info(info));
    update.step();
}

int doctor() {
    std::cout << "Blood Search " BLOOD_VERSION " native; SQLite " << sqlite3_libversion() << "\n";
    Database db(":memory:", SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE);
    db.exec("CREATE VIRTUAL TABLE probe USING fts5(path,tokenize='trigram')");
    db.exec("SELECT json_valid('{}')");
    bool ok = true;
    for (const auto& name : {"bfd", "bgrep"}) {
        try {
            auto path = tool(name);
            auto result = run({path, "--version"});
            std::cout << result.output << "  " << path << "\n";
        } catch (const std::exception& error) { std::cerr << error.what() << "\n"; ok = false; }
    }
    return ok ? 0 : 2;
}

Schedule schedule_status(const fs::path& database) {
    Schedule status;
    status.unit = unit_name(database) + ".timer";
    try {
        auto result = run({"systemctl", "--user", "show", status.unit,
                          "--property=ActiveState,UnitFileState"}, false);
        status.available = result.code == 0;
        status.enabled = result.output.find("UnitFileState=enabled\n") != std::string::npos;
        status.active = result.output.find("ActiveState=active\n") != std::string::npos;
        std::istringstream lines(result.output);
        std::string line;
        while (std::getline(lines, line))
            if (line.rfind("ActiveState=", 0) == 0) status.state = line.substr(12);
        if (result.code) status.error = result.error;
    } catch (const std::exception& error) { status.error = error.what(); }
    return status;
}

std::string schedule_json(const Schedule& s) {
    return "{\"unit\":" + json_string(s.unit) + ",\"available\":" + (s.available ? "true" : "false") +
        ",\"enabled\":" + (s.enabled ? "true" : "false") + ",\"active\":" + (s.active ? "true" : "false") +
        ",\"state\":" + json_string(s.state) + ",\"error\":" + (s.error.empty() ? "null" : json_string(s.error)) + "}";
}

void enable_schedule(const fs::path& database, int minutes) {
    if (minutes < 1 || minutes > 1440) throw std::runtime_error("--minutes must be between 1 and 1440.");
    read_info(database);
    run({"systemctl", "--user", "show", "--property=Version"});
    std::string binary = executable();
    if (fs::path(binary).filename() == "blood-search-ui")
        binary = (fs::path(binary).parent_path() / "blood-search").string();
    std::string command;
    for (const auto& arg : {binary, std::string("--db"), database.string(), std::string("index"),
                           std::string("--threads"), std::string("2")}) {
        if (!command.empty()) command += ' ';
        command += systemd_arg(arg);
    }
    auto directory = unit_directory();
    fs::create_directories(directory);
    auto name = unit_name(database);
    atomic_write(directory / (name+".service"),
        "[Unit]\nDescription=Refresh the Blood Search filename index\n\n[Service]\nType=oneshot\n"
        "ExecStart=" + command + "\nNice=10\nIOSchedulingClass=idle\nUMask=0077\nTimeoutStartSec=infinity\n");
    atomic_write(directory / (name+".timer"),
        "[Unit]\nDescription=Refresh Blood Search every " + std::to_string(minutes) +
        " minutes\n\n[Timer]\nOnStartupSec=2min\nOnUnitInactiveSec=" + std::to_string(minutes) +
        "min\nUnit=" + name + ".service\nAccuracySec=15s\nRandomizedDelaySec=15s\n\n[Install]\nWantedBy=timers.target\n");
    run({"systemctl", "--user", "daemon-reload"});
    run({"systemctl", "--user", "enable", "--now", name+".timer"});
    run({"systemctl", "--user", "restart", name+".timer"});
}

void disable_schedule(const fs::path& database) {
    auto name = unit_name(database);
    run({"systemctl", "--user", "disable", "--now", name+".timer"});
    run({"systemctl", "--user", "stop", name+".service"});
    fs::remove(unit_directory() / (name+".timer"));
    fs::remove(unit_directory() / (name+".service"));
    run({"systemctl", "--user", "daemon-reload"});
}

void migrate_schedule(const fs::path& database) {
    auto name = unit_name(database);
    gchar* contents = nullptr;
    gsize length;
    auto service = unit_directory() / (name+".service");
    if (!g_file_get_contents(service.c_str(), &contents, &length, nullptr)) return;
    auto body = take(contents);
    if (body.find("super_search.py") == std::string::npos) return;
    auto status = schedule_status(database);
    if (!status.enabled && !status.active) return;
    int minutes = 5;
    if (g_file_get_contents((unit_directory() / (name+".timer")).c_str(), &contents, &length, nullptr)) {
        auto timer = take(contents);
        auto position = timer.find("OnUnitInactiveSec=");
        if (position != std::string::npos) {
            position += 18;
            auto end = timer.find("min", position);
            if (end != std::string::npos)
                std::from_chars(timer.data()+position, timer.data()+end, minutes);
        }
    }
    enable_schedule(database, minutes);
}

} // namespace blood

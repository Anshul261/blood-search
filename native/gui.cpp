#include "core.hpp"

#include <gtk/gtk.h>
#include <glib-unix.h>
#include <fontconfig/fontconfig.h>

#include <algorithm>
#include <cmath>
#include <csignal>
#include <fstream>
#include <fcntl.h>
#include <iomanip>
#include <iostream>
#include <memory>
#include <sstream>
#include <sys/stat.h>
#include <unistd.h>

namespace {
using namespace blood;

struct Command { const char* token; const char* description; const char* completion; };
const Command commands[] = {
    {"/name", "Search filenames only", "/name "},
    {"/path", "Search anywhere in a full path", "/path "},
    {"/live", "Search the filesystem directly with Blood bfd", "/live "},
    {"/refresh", "Refresh the filename index now", "/refresh"},
    {"/folders", "Choose which folders to index", "/folders"},
    {"/auto", "Turn scheduled refresh on or off", "/auto "},
    {"/label", "Find Office files with a sensitivity label ID", "/label "},
    {"/labeled", "Show Office files with any sensitivity label", "/labeled "},
    {"/protected", "Show encrypted Office files", "/protected "},
    {"/hide", "Hide labeled and encrypted files from results", "/hide "},
    {"/help", "Show all commands", "/help"}
};
const Command auto_commands[] = {
    {"/auto on", "Refresh every 5 minutes while logged in", "/auto on"},
    {"/auto off", "Stop scheduled refresh", "/auto off"}
};
const Command hide_commands[] = {
    {"/hide on", "Leave labeled and encrypted Office files out of results", "/hide on"},
    {"/hide off", "Show labeled and encrypted Office files in results", "/hide off"}
};

// Commands that take text after them complete with a trailing space.
bool takes_argument(const std::string& token) {
    for (auto name : {"/name", "/path", "/live", "/auto", "/label", "/labeled", "/protected", "/hide"})
        if (token == name) return true;
    return false;
}

struct Mode {
    std::string text, label;
    bool named = false, path = false, live = false, labeled = false, protected_only = false, menu = false;
    bool filtered() const { return !label.empty() || labeled || protected_only; }
};

Mode parse_mode(const std::string& query) {
    Mode mode;
    if (query.rfind("//", 0) == 0) { mode.text = query.substr(1); return mode; }
    if (query.rfind("/", 0) != 0) { mode.text = query; return mode; }
    auto argument = [&](const std::string& prefix, bool& flag, bool required) {
        if (query == prefix && !required) { flag = true; return true; }
        if (query.rfind(prefix + " ", 0) != 0) return false;
        auto rest = query.substr(prefix.size()+1);
        if (required && rest.empty()) return false;
        flag = true; mode.text = rest; return true;
    };
    if (argument("/name", mode.named, true) || argument("/path", mode.path, true) ||
        argument("/live", mode.live, true) || argument("/labeled", mode.labeled, false) ||
        argument("/protected", mode.protected_only, false)) return mode;
    if (query.rfind("/label ", 0) == 0 && query.size() > 7 && query.find(' ', 7) == std::string::npos) {
        mode.label = query.substr(7); return mode;
    }
    mode.menu = true;
    return mode;
}

GtkWidget* label(const std::string& text = "", const char* style = nullptr) {
    auto widget = gtk_label_new(text.c_str());
    gtk_label_set_xalign(GTK_LABEL(widget), 0);
    if (style) gtk_style_context_add_class(gtk_widget_get_style_context(widget), style);
    return widget;
}

void pack(GtkWidget* box, GtkWidget* child, bool expand = false) {
    gtk_box_pack_start(GTK_BOX(box), child, expand, expand, 0);
}

std::string number(long long n) {
    auto value = std::to_string(n);
    for (int i = int(value.size())-3; i > 0; i -= 3) value.insert(size_t(i), ",");
    return value;
}

struct State;
struct Work {
    std::shared_ptr<State> state;
    std::function<void()> operation;
    std::function<void(const std::string&)> done;
    std::string error;
};

struct State : std::enable_shared_from_this<State> {
    Options base;
    GtkApplication* app;
    GtkWidget *window = nullptr, *entry, *tree, *scroll, *message, *keys, *summary;
    GtkWidget *popover, *scope, *details, *auto_button, *folders_button, *refresh_button, *more;
    GtkListStore* model = nullptr;
    std::optional<Info> info;
    std::shared_ptr<std::atomic<bool>> cancel = std::make_shared<std::atomic<bool>>(false);
    std::atomic<bool> index_cancel{false};
    std::atomic<int> index_pid{0};
    bool closed = false, busy = false, command_mode = false, mute_auto = false;
    unsigned pending = 0, monitor = 0;
    unsigned schedule_revision = 0;
    int limit = 300;
    std::string signature;

    State(Options options, GtkApplication* application) : base(std::move(options)), app(application) {}

    void work(std::function<void()> operation, std::function<void(const std::string&)> done) {
        auto job = new Work{shared_from_this(), std::move(operation), std::move(done), ""};
        g_application_hold(G_APPLICATION(app));
        auto task = g_task_new(nullptr, nullptr,
            [](GObject*, GAsyncResult* result, gpointer) {
                auto job = static_cast<Work*>(g_task_get_task_data(G_TASK(result)));
                if (!job->state->closed) {
                    try { job->done(job->error); }
                    catch (const std::exception& error) { job->state->say(error.what()); }
                }
                g_application_release(G_APPLICATION(job->state->app));
            }, nullptr);
        g_task_set_task_data(task, job, [](gpointer data) { delete static_cast<Work*>(data); });
        g_task_run_in_thread(task, [](GTask* task, gpointer, gpointer data, GCancellable*) {
            auto job = static_cast<Work*>(data);
            try { job->operation(); }
            catch (const std::exception& error) { job->error = error.what(); }
            g_task_return_boolean(task, true);
        });
        g_object_unref(task);
    }

    void say(const std::string& text) { gtk_label_set_text(GTK_LABEL(message), valid_utf8(text).c_str()); }
    int rows() { return model ? gtk_tree_model_iter_n_children(GTK_TREE_MODEL(model), nullptr) : 0; }
    std::string input() { return gtk_entry_get_text(GTK_ENTRY(entry)); }

    void set_busy(bool value) {
        busy = value;
        gtk_widget_set_sensitive(folders_button, !busy);
        gtk_widget_set_sensitive(refresh_button, !busy && info.has_value());
        gtk_widget_set_sensitive(auto_button, !busy && info.has_value());
    }

    void complete(const std::string& text) {
        gtk_widget_grab_focus(entry);
        gtk_entry_set_text(GTK_ENTRY(entry), text.c_str());
        gtk_editable_set_position(GTK_EDITABLE(entry), -1);
        gtk_editable_select_region(GTK_EDITABLE(entry), -1, -1);
    }

    void fit() {
        if (closed) return;
        gtk_widget_set_visible(scroll, rows() > 0);
        gtk_scrolled_window_set_min_content_height(GTK_SCROLLED_WINDOW(scroll), std::min(rows(), 6)*48);
        int width, height;
        gtk_window_get_size(GTK_WINDOW(window), &width, &height);
        gtk_window_resize(GTK_WINDOW(window), width, 1);
    }

    void select(int index) {
        if (!rows()) return;
        auto path = gtk_tree_path_new_from_indices(std::clamp(index, 0, rows()-1), -1);
        gtk_tree_selection_select_path(gtk_tree_view_get_selection(GTK_TREE_VIEW(tree)), path);
        gtk_tree_view_scroll_to_cell(GTK_TREE_VIEW(tree), path, nullptr, false, 0, 0);
        gtk_tree_path_free(path);
    }

    std::pair<std::string, std::string> selected() {
        GtkTreeIter row;
        GtkTreeModel* source;
        auto selection = gtk_tree_view_get_selection(GTK_TREE_VIEW(tree));
        if (!gtk_tree_selection_get_selected(selection, &source, &row)) return {};
        GBytes* raw = nullptr;
        gchar* command = nullptr;
        gtk_tree_model_get(source, &row, 2, &raw, 3, &command, -1);
        std::string path;
        if (raw) {
            gsize length;
            auto bytes = static_cast<const char*>(g_bytes_get_data(raw, &length));
            path.assign(bytes, length);
            g_bytes_unref(raw);
        }
        std::string token = command ? command : "";
        g_free(command);
        return {path, token};
    }

    void load_info() {
        try {
            info = read_info(base.database);
            struct stat value{};
            if (!stat(base.database.c_str(), &value))
                signature = std::to_string(value.st_ino) + ":" + std::to_string(value.st_mtim.tv_sec) +
                            ":" + std::to_string(value.st_mtim.tv_nsec);
            std::string roots;
            for (const auto& root : info->roots) {
                if (!roots.empty()) roots += " · ";
                roots += valid_utf8(root);
            }
            gtk_label_set_text(GTK_LABEL(scope), roots.c_str());
            gtk_widget_set_tooltip_text(scope, roots.c_str());
            std::ostringstream size;
            size << std::fixed << std::setprecision(1)
                 << double(info->bytes)/(info->bytes < 1048576 ? 1024 : 1048576)
                 << (info->bytes < 1048576 ? " KiB" : " MiB");
            auto text = number(info->files) + " indexed files · " + size.str() + " · Native";
            gtk_label_set_text(GTK_LABEL(summary), text.c_str());
            auto checked = info->checked_at.empty() ? info->built_at : info->checked_at;
            auto detail = text + "\nChecked " + checked + (info->warnings ? "\nScan reported unreadable entries." : "");
            gtk_label_set_text(GTK_LABEL(details), detail.c_str());
            gtk_widget_set_tooltip_text(summary, detail.c_str());
        } catch (const std::exception& error) {
            info.reset();
            say(fs::exists(base.database) ? std::string(error.what()) + " Use /folders to rebuild." :
                "Choose folders with /folders to create an index.");
        }
        set_busy(busy);
        if (info && input().empty()) say("Type to find a file. Use / for commands.");
    }

    void show_commands(const std::string& query) {
        command_mode = true;
        if (query == "/label ") { show_labels(); return; }
        bool automatic = query.rfind("/auto ", 0) == 0, hiding = query.rfind("/hide ", 0) == 0;
        auto begin = automatic ? std::begin(auto_commands) : hiding ? std::begin(hide_commands) : std::begin(commands);
        auto end = automatic ? std::end(auto_commands) : hiding ? std::end(hide_commands) : std::end(commands);
        auto prefix = query;
        while (!prefix.empty() && prefix.back() == ' ') prefix.pop_back();
        for (auto it = begin; it != end; ++it) {
            if (std::string(it->token).rfind(prefix, 0) != 0) continue;
            GtkTreeIter row;
            gtk_list_store_append(model, &row);
            gtk_list_store_set(model, &row, 0, it->token, 1, it->description, 3, it->token, -1);
        }
        say(rows() ? "Commands · " + std::to_string(rows()) + " available" :
            "Unknown command. Type / for help, or // to search a path starting with /.");
        gtk_label_set_text(GTK_LABEL(keys), "↑↓ Select    Tab Complete    Enter Run    Esc Close");
        select(0); fit();
    }

    void show_labels() {
        LabelSummary summary;
        try { summary = label_summary(base.database); } catch (const std::exception&) {}
        for (const auto& label : summary.labels) {
            auto token = "/label " + label.id.substr(0, 8);
            auto description = number(label.files) + (label.files == 1 ? " file · " : " files · ") + label.id;
            GtkTreeIter row;
            gtk_list_store_append(model, &row);
            gtk_list_store_set(model, &row, 0, token.c_str(), 1, description.c_str(), 3, token.c_str(), -1);
        }
        say(!summary.available ? "No label data yet. Refresh the index with /refresh." :
            rows() ? "Labels · " + std::to_string(rows()) + " found in " + number(summary.office) + " Office files" :
            "No labeled files in " + number(summary.office) + " indexed Office files.");
        gtk_label_set_text(GTK_LABEL(keys), "↑↓ Select    Enter Show files    Esc Close");
        select(0); fit();
    }

    void changed() {
        if (closed) return;
        limit = 300;
        cancel->store(true);
        if (pending) { g_source_remove(pending); pending = 0; }
        gtk_list_store_clear(model);
        gtk_widget_hide(more);
        auto query = input();
        if (parse_mode(query).menu) { show_commands(query); return; }
        command_mode = false;
        gtk_label_set_text(GTK_LABEL(keys), "↑↓ Select    Enter Open    Shift+Enter Folder    Ctrl+Shift+C Copy");
        pending = g_timeout_add(35, [](gpointer pointer) -> gboolean {
            auto self = static_cast<State*>(pointer);
            self->pending = 0;
            self->search();
            return G_SOURCE_REMOVE;
        }, this);
    }

    void search() {
        cancel->store(true);
        auto cancelled = cancel = std::make_shared<std::atomic<bool>>(false);
        Options options = base;
        auto mode = parse_mode(input());
        options.name_only = mode.named;
        options.label = mode.label;
        options.labeled = mode.labeled;
        options.protected_only = mode.protected_only;
        bool live = mode.live, filtered = mode.filtered();
        bool hidden = !filtered && !live && info && info->hide_restricted;
        auto query = mode.text;
        if ((query.empty() && !filtered) || !info) {
            gtk_list_store_clear(model);
            say(busy ? "Refreshing the index..." : info ? "Type to search." :
                "Choose folders with /folders to create an index.");
            fit(); return;
        }
        options.query = query;
        if (live) {
            options.roots = info->roots;
            options.follow = info->follow;
            options.exclude = info->exclude;
        }
        options.limit = limit+1;
        int requested = limit;
        say("Searching...");
        struct Result { std::vector<std::string> paths, notes; double elapsed = 0; };
        auto result = std::make_shared<Result>();
        auto self = shared_from_this();
        work([options, result, cancelled, live, requested] {
            auto started = g_get_monotonic_time();
            auto emit = [&](const std::string& path) { result->paths.push_back(path); return true; };
            if (live) blood::live(options, emit, cancelled.get());
            else find(options, emit, cancelled.get());
            result->elapsed = double(g_get_monotonic_time()-started)/1000;
            std::vector<std::string> shown(result->paths.begin(),
                result->paths.begin() + std::min(result->paths.size(), size_t(requested)));
            try { result->notes = office_notes(options.database, shown); } catch (const std::exception&) {}
        }, [self, result, cancelled, requested, live, hidden](const std::string& error) {
            if (cancelled->load()) return;
            gtk_list_store_clear(self->model);
            if (!error.empty()) { self->say("Search failed: " + error); self->fit(); return; }
            for (size_t i = 0; i < result->paths.size() && int(i) < requested; ++i) {
                const auto& raw = result->paths[i];
                auto path = fs::path(raw);
                auto title = valid_utf8(path.filename().string());
                auto detail = valid_utf8(path.parent_path().string());
                if (i < result->notes.size() && !result->notes[i].empty()) detail = result->notes[i] + " · " + detail;
                auto bytes = g_bytes_new(raw.data(), raw.size());
                GtkTreeIter row;
                gtk_list_store_append(self->model, &row);
                gtk_list_store_set(self->model, &row, 0, title.c_str(), 1, detail.c_str(), 2, bytes, -1);
                g_bytes_unref(bytes);
            }
            bool truncated = int(result->paths.size()) > requested;
            std::ostringstream duration;
            if (result->elapsed < .1) duration << "<0.1";
            else duration << std::fixed << std::setprecision(1) << result->elapsed;
            self->say((truncated ? "Showing " + number(requested) : number(result->paths.size())) +
                      " matches · " + duration.str() + " ms" + (live ? " · Blood bfd live" : "") +
                      (hidden ? " · labeled files hidden" : ""));
            gtk_widget_set_visible(self->more, truncated);
            self->select(0); self->fit();
        });
    }

    void reload_schedule() {
        auto self = shared_from_this();
        auto result = std::make_shared<Schedule>();
        auto revision = schedule_revision;
        work([self, result] {
            migrate_schedule(self->base.database);
            *result = schedule_status(self->base.database);
        }, [self, result, revision](const std::string& error) {
            if (revision != self->schedule_revision) return;
            self->mute_auto = true;
            gtk_toggle_button_set_active(GTK_TOGGLE_BUTTON(self->auto_button), result->enabled && result->active);
            self->mute_auto = false;
            if (!error.empty()) gtk_widget_set_tooltip_text(self->auto_button, error.c_str());
            else if (!result->available) gtk_widget_set_tooltip_text(self->auto_button, "Requires a running systemd user session.");
        });
    }

    void change_auto(bool enabled) {
        if (busy || !info) return;
        ++schedule_revision;
        set_busy(true);
        auto self = shared_from_this();
        work([self, enabled] {
            if (enabled) enable_schedule(self->base.database, 5);
            else disable_schedule(self->base.database);
        }, [self, enabled](const std::string& error) {
            self->set_busy(false);
            if (!error.empty()) {
                self->say("Could not change auto-refresh: " + error);
                self->reload_schedule();
            } else {
                self->mute_auto = true;
                gtk_toggle_button_set_active(GTK_TOGGLE_BUTTON(self->auto_button), enabled);
                self->mute_auto = false;
                self->say(enabled ? "Auto-refresh runs every 5 minutes while you are logged in." :
                                   "Auto-refresh disabled.");
            }
        });
    }

    void change_hide(bool hide) {
        if (busy || !info) return;
        set_busy(true);
        auto self = shared_from_this();
        work([self, hide] { set_hide_restricted(self->base.database, hide); },
             [self, hide](const std::string& error) {
            self->set_busy(false);
            if (!error.empty()) { self->say("Could not change the setting: " + error); return; }
            self->load_info();
            self->complete("");
            self->say(hide ? "Labeled and encrypted Office files are hidden. Use /labeled or /protected to find them." :
                             "Labeled and encrypted Office files are shown in results.");
        });
    }

    void rebuild(const std::vector<std::string>& roots = {}) {
        if (busy) return;
        set_busy(true);
        index_cancel.store(false);
        say("Refreshing the filename index. You can keep searching.");
        std::vector<std::string> args{
            (fs::path(executable()).parent_path()/"blood-search").string(),
            "--db", base.database.string(), "index", "--threads", "2"
        };
        args.insert(args.end(), roots.begin(), roots.end());
        auto self = shared_from_this();
        auto output = std::make_shared<std::string>();
        work([self, args, output] {
            *output = run(args, true, 0, &self->index_cancel, &self->index_pid).output;
        }, [self, output](const std::string& error) {
            self->set_busy(false);
            self->load_info();
            if (!error.empty()) self->say("Refresh failed: " + error);
            else { self->say(*output); self->changed(); }
        });
    }

    void choose_folders() {
        if (busy) { say("Wait for the current operation to finish."); return; }
        gtk_popover_popdown(GTK_POPOVER(popover));
        auto dialog = gtk_file_chooser_dialog_new("Choose folders to search", GTK_WINDOW(window),
            GTK_FILE_CHOOSER_ACTION_SELECT_FOLDER, "Cancel", GTK_RESPONSE_CANCEL,
            "Index folders", GTK_RESPONSE_OK, nullptr);
        gtk_file_chooser_set_select_multiple(GTK_FILE_CHOOSER(dialog), true);
        gtk_file_chooser_set_show_hidden(GTK_FILE_CHOOSER(dialog), true);
        gtk_file_chooser_set_current_folder(GTK_FILE_CHOOSER(dialog), g_get_home_dir());
        std::vector<std::string> roots;
        if (gtk_dialog_run(GTK_DIALOG(dialog)) == GTK_RESPONSE_OK) {
            GSList* files = gtk_file_chooser_get_filenames(GTK_FILE_CHOOSER(dialog));
            for (auto node = files; node; node = node->next) roots.emplace_back(static_cast<char*>(node->data));
            g_slist_free_full(files, g_free);
        }
        gtk_widget_destroy(dialog);
        if (!roots.empty()) { complete(""); rebuild(roots); }
    }

    void open_file(bool folder = false) {
        auto selection = selected();
        if (selection.first.empty()) return;
        auto path = folder ? fs::path(selection.first).parent_path() : fs::path(selection.first);
        auto file = g_file_new_for_path(path.c_str());
        gchar* uri = g_file_get_uri(file);
        GError* error = nullptr;
        if (!g_app_info_launch_default_for_uri(uri, nullptr, &error)) {
            say(std::string("Could not open file: ") + error->message);
            g_error_free(error);
        } else gtk_window_close(GTK_WINDOW(window));
        g_free(uri); g_object_unref(file);
    }

    void copy_path() {
        auto path = selected().first;
        if (path.empty()) return;
        gtk_clipboard_set_text(gtk_clipboard_get(GDK_SELECTION_CLIPBOARD), valid_utf8(path).c_str(), -1);
        say("Path copied.");
    }

    void activate() {
        auto selection = selected();
        auto token = selection.second;
        if (token.empty()) { open_file(); return; }
        if (takes_argument(token) || token.rfind("/label ", 0) == 0) complete(token + (takes_argument(token) ? " " : ""));
        else if (token == "/help") complete("/");
        else if (token == "/folders") choose_folders();
        else if (!info) say("Choose folders with /folders first.");
        else if (token == "/refresh") rebuild();
        else if (token == "/auto on" || token == "/auto off") change_auto(token == "/auto on");
        else if (token == "/hide on" || token == "/hide off") change_hide(token == "/hide on");
    }

    bool key(guint value, GdkModifierType state) {
        if (gtk_widget_get_visible(popover)) {
            if (value == GDK_KEY_Escape) {
                gtk_popover_popdown(GTK_POPOVER(popover)); gtk_widget_grab_focus(entry); return true;
            }
            return false;
        }
        if ((state & GDK_CONTROL_MASK) && (value == GDK_KEY_l || value == GDK_KEY_L)) {
            gtk_widget_grab_focus(entry); return true;
        }
        if ((state & GDK_CONTROL_MASK) && (state & GDK_SHIFT_MASK) &&
            (value == GDK_KEY_c || value == GDK_KEY_C)) { copy_path(); return true; }
        if (value == GDK_KEY_Escape) { gtk_window_close(GTK_WINDOW(window)); return true; }
        auto focus = gtk_window_get_focus(GTK_WINDOW(window));
        if (focus != entry && focus != tree) return false;
        if (value == GDK_KEY_Up || value == GDK_KEY_Down) {
            GtkTreeModel* source;
            GtkTreeIter row;
            auto selection = gtk_tree_view_get_selection(GTK_TREE_VIEW(tree));
            int current = -1;
            if (gtk_tree_selection_get_selected(selection, &source, &row)) {
                auto path = gtk_tree_model_get_path(source, &row);
                current = gtk_tree_path_get_indices(path)[0];
                gtk_tree_path_free(path);
            }
            select(current + (value == GDK_KEY_Down ? 1 : -1)); return true;
        }
        if (value == GDK_KEY_Return || value == GDK_KEY_KP_Enter) {
            if (state & GDK_SHIFT_MASK) open_file(true); else activate();
            return true;
        }
        if (value == GDK_KEY_Tab && command_mode) {
            auto token = selected().second;
            if (!token.empty()) {
                complete(token + (takes_argument(token) ? " " : ""));
                return true;
            }
        }
        return false;
    }

    void shutdown() {
        if (closed) return;
        closed = true; cancel->store(true); index_cancel.store(true);
        if (pending) { g_source_remove(pending); pending = 0; }
        if (monitor) { g_source_remove(monitor); monitor = 0; }
        auto pid = index_pid.load();
        if (pid > 0) kill(-pid, SIGTERM);
        if (model) { g_object_unref(model); model = nullptr; }
    }

    void create() {
        window = gtk_application_window_new(app);
        gtk_window_set_title(GTK_WINDOW(window), "Blood Search");
        gtk_window_set_default_size(GTK_WINDOW(window), 740, 560);
        gtk_widget_set_size_request(window, 480, 0);
        gtk_window_set_position(GTK_WINDOW(window), GTK_WIN_POS_CENTER);
        gtk_window_set_decorated(GTK_WINDOW(window), false);
        gtk_window_set_type_hint(GTK_WINDOW(window), GDK_WINDOW_TYPE_HINT_DIALOG);
        gtk_window_set_keep_above(GTK_WINDOW(window), true);
        gtk_window_set_icon_name(GTK_WINDOW(window), "system-search");
        gtk_style_context_add_class(gtk_widget_get_style_context(window), "launcher");
        g_signal_connect(window, "delete-event", G_CALLBACK(+[](GtkWidget*, GdkEvent*, gpointer p) -> gboolean {
            static_cast<State*>(p)->shutdown(); return false;
        }), this);
        g_signal_connect(window, "key-press-event", G_CALLBACK(+[](GtkWidget*, GdkEventKey* event, gpointer p) -> gboolean {
            return static_cast<State*>(p)->key(event->keyval, GdkModifierType(event->state));
        }), this);
        auto body = gtk_box_new(GTK_ORIENTATION_VERTICAL, 12);
        gtk_container_set_border_width(GTK_CONTAINER(body), 20);
        gtk_container_add(GTK_CONTAINER(window), body);
        auto header = gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 8);
        pack(header, label("Blood Search", "title"), true);
        auto command_button = gtk_button_new_with_label("Commands  /");
        auto settings_button = gtk_button_new_with_label("Settings");
        auto close_button = gtk_button_new_with_label("Esc");
        pack(header, command_button); pack(header, settings_button); pack(header, close_button);
        pack(body, header);
        g_signal_connect(command_button, "clicked", G_CALLBACK(+[](GtkButton*, gpointer p) {
            static_cast<State*>(p)->complete("/");
        }), this);
        g_signal_connect(close_button, "clicked", G_CALLBACK(+[](GtkButton*, gpointer p) {
            gtk_window_close(GTK_WINDOW(static_cast<State*>(p)->window));
        }), this);
        popover = gtk_popover_new(settings_button);
        auto settings = gtk_box_new(GTK_ORIENTATION_VERTICAL, 12);
        gtk_container_set_border_width(GTK_CONTAINER(settings), 16);
        gtk_container_add(GTK_CONTAINER(popover), settings);
        pack(settings, label("Search settings", "field-label"));
        scope = label("Choose folders to create your first index.", "secondary");
        gtk_label_set_max_width_chars(GTK_LABEL(scope), 48);
        gtk_label_set_ellipsize(GTK_LABEL(scope), PANGO_ELLIPSIZE_MIDDLE);
        pack(settings, scope);
        folders_button = gtk_button_new_with_label("Choose folders");
        refresh_button = gtk_button_new_with_label("Refresh now");
        auto_button = gtk_check_button_new_with_label("Auto-refresh every 5 minutes");
        details = label("No index yet.", "secondary");
        gtk_label_set_line_wrap(GTK_LABEL(details), true);
        gtk_label_set_max_width_chars(GTK_LABEL(details), 48);
        for (auto widget : {folders_button, refresh_button, auto_button, details}) pack(settings, widget);
        gtk_widget_show_all(settings);
        g_signal_connect(settings_button, "clicked", G_CALLBACK(+[](GtkButton*, gpointer p) {
            auto self = static_cast<State*>(p); self->reload_schedule(); gtk_popover_popup(GTK_POPOVER(self->popover));
        }), this);
        g_signal_connect(folders_button, "clicked", G_CALLBACK(+[](GtkButton*, gpointer p) {
            static_cast<State*>(p)->choose_folders();
        }), this);
        g_signal_connect(refresh_button, "clicked", G_CALLBACK(+[](GtkButton*, gpointer p) {
            static_cast<State*>(p)->rebuild();
        }), this);
        g_signal_connect(auto_button, "toggled", G_CALLBACK(+[](GtkToggleButton* button, gpointer p) {
            auto self = static_cast<State*>(p);
            if (!self->mute_auto) self->change_auto(gtk_toggle_button_get_active(button));
        }), this);
        entry = gtk_search_entry_new();
        gtk_entry_set_placeholder_text(GTK_ENTRY(entry), "Search files or type /");
        gtk_style_context_add_class(gtk_widget_get_style_context(entry), "launcher-search");
        atk_object_set_name(gtk_widget_get_accessible(entry), "Search files or slash commands");
        pack(body, entry);
        g_signal_connect(entry, "changed", G_CALLBACK(+[](GtkEditable*, gpointer p) { static_cast<State*>(p)->changed(); }), this);
        g_signal_connect(entry, "activate", G_CALLBACK(+[](GtkEntry*, gpointer p) { static_cast<State*>(p)->activate(); }), this);
        message = label("Choose folders with /folders to get started.", "secondary");
        gtk_label_set_line_wrap(GTK_LABEL(message), true);
        pack(body, message);
        model = gtk_list_store_new(4, G_TYPE_STRING, G_TYPE_STRING, G_TYPE_BYTES, G_TYPE_STRING);
        tree = gtk_tree_view_new_with_model(GTK_TREE_MODEL(model));
        gtk_tree_view_set_enable_search(GTK_TREE_VIEW(tree), false);
        gtk_tree_view_set_headers_visible(GTK_TREE_VIEW(tree), false);
        atk_object_set_name(gtk_widget_get_accessible(tree), "Search results and commands");
        auto cell = gtk_cell_renderer_text_new();
        g_object_set(cell, "ellipsize", PANGO_ELLIPSIZE_MIDDLE, "ypad", 4u, "xpad", 12u, nullptr);
        auto column = gtk_tree_view_column_new();
        gtk_tree_view_column_pack_start(column, cell, true);
        gtk_tree_view_column_set_cell_data_func(column, cell,
            [](GtkTreeViewColumn*, GtkCellRenderer* renderer, GtkTreeModel* model, GtkTreeIter* row, gpointer) {
                gchar *title = nullptr, *detail = nullptr;
                gtk_tree_model_get(model, row, 0, &title, 1, &detail, -1);
                auto markup = g_markup_printf_escaped("<span weight='500'>%s</span>\n<span size='10240' alpha='80%%'>%s</span>",
                                                     title ? title : "", detail ? detail : "");
                g_object_set(renderer, "markup", markup, nullptr);
                g_free(markup); g_free(title); g_free(detail);
            }, nullptr, nullptr);
        gtk_tree_view_column_set_expand(column, true);
        gtk_tree_view_column_set_sizing(column, GTK_TREE_VIEW_COLUMN_FIXED);
        gtk_tree_view_append_column(GTK_TREE_VIEW(tree), column);
        g_signal_connect(tree, "row-activated", G_CALLBACK(+[](GtkTreeView*, GtkTreePath*, GtkTreeViewColumn*, gpointer p) {
            static_cast<State*>(p)->activate();
        }), this);
        scroll = gtk_scrolled_window_new(nullptr, nullptr);
        gtk_scrolled_window_set_policy(GTK_SCROLLED_WINDOW(scroll), GTK_POLICY_NEVER, GTK_POLICY_AUTOMATIC);
        gtk_container_add(GTK_CONTAINER(scroll), tree);
        pack(body, scroll, true);
        keys = label("↑↓ Select    Enter Open    Shift+Enter Folder    Ctrl+Shift+C Copy", "secondary");
        gtk_label_set_line_wrap(GTK_LABEL(keys), true);
        pack(body, keys);
        auto footer = gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 8);
        summary = label("Local files · No index yet", "secondary");
        gtk_label_set_ellipsize(GTK_LABEL(summary), PANGO_ELLIPSIZE_END);
        pack(footer, summary, true);
        more = gtk_button_new_with_label("Load more");
        gtk_widget_set_no_show_all(more, true);
        pack(footer, more);
        pack(body, footer);
        g_signal_connect(more, "clicked", G_CALLBACK(+[](GtkButton*, gpointer p) {
            auto self = static_cast<State*>(p); self->limit += 300; self->search();
        }), this);
        gtk_widget_show_all(window);
        gtk_widget_grab_focus(entry);
        load_info(); fit(); reload_schedule();
        monitor = g_timeout_add_seconds(30, [](gpointer p) -> gboolean {
            auto self = static_cast<State*>(p);
            struct stat value{};
            if (!stat(self->base.database.c_str(), &value)) {
                auto signature = std::to_string(value.st_ino) + ":" + std::to_string(value.st_mtim.tv_sec) +
                                 ":" + std::to_string(value.st_mtim.tv_nsec);
                if (signature != self->signature) { self->load_info(); self->changed(); }
            }
            return G_SOURCE_CONTINUE;
        }, this);
    }
};

std::shared_ptr<State> current;
bool test_mode = false;
int test_result = 0;
int test_phase = 0;
gint64 test_started;
std::string capture_path, capture_query;

gboolean capture_frame(gpointer) {
    auto self = current;
    if (!self || self->closed) return G_SOURCE_REMOVE;
    auto status = std::string(gtk_label_get_text(GTK_LABEL(self->message)));
    if (self->pending || status == "Searching...") return G_SOURCE_CONTINUE;
    auto pixels = gdk_pixbuf_get_from_window(gtk_widget_get_window(self->window), 0, 0,
        gtk_widget_get_allocated_width(self->window), gtk_widget_get_allocated_height(self->window));
    GError* error = nullptr;
    if (!pixels || !gdk_pixbuf_save(pixels, capture_path.c_str(), "png", &error, nullptr)) {
        std::cerr << (error ? error->message : "Cannot capture the native window.") << "\n";
        test_result = 2;
    }
    if (error) g_error_free(error);
    if (pixels) g_object_unref(pixels);
    gtk_window_close(GTK_WINDOW(self->window));
    return G_SOURCE_REMOVE;
}

gboolean self_test(gpointer) {
    try {
        auto self = current;
        if (self->closed) return G_SOURCE_REMOVE;
        if (g_get_monotonic_time()-test_started > 15000000)
            throw std::runtime_error("Native GUI self-test timed out.");
        auto require = [](bool condition, const char* message) {
            if (!condition) throw std::runtime_error(message);
        };
        switch (test_phase) {
        case 0: {
            require(self->info.has_value(), "Fixture index is missing.");
            require(self->info->roots.size() == 1 &&
                    fs::exists(fs::path(self->info->roots[0])/".blood-native-self-test"),
                    "Native GUI self-test requires a generated fixture marker.");
            self->complete("/");
            require(self->rows() == 11, "Slash menu must contain eleven commands.");
            self->key(GDK_KEY_Tab, GdkModifierType(0));
            require(self->input() == "/name ", "Tab completion failed.");
            int a, b;
            require(!gtk_editable_get_selection_bounds(GTK_EDITABLE(self->entry), &a, &b),
                    "Tab must not select the completed prefix.");
            self->complete("/name invoice");
            ++test_phase; break;
        }
        case 1:
            if (self->rows() != 1) break;
            require(fs::path(self->selected().first).filename() == "invoice.txt", "Wrong filename result.");
            self->complete("notes");
            require(self->rows() == 0, "Stale results must be cleared immediately.");
            self->complete("does-not-exist");
            ++test_phase; break;
        case 2:
            if (std::string(gtk_label_get_text(GTK_LABEL(self->message))).rfind("0 matches", 0) != 0) break;
            self->complete("/refresh unexpected");
            require(self->rows() == 0, "An invalid action must not match a command.");
            self->complete("/help"); self->activate();
            require(self->input() == "/", "Help must display commands.");
            {
                auto path = fs::path(self->info->roots[0])/"fresh.txt";
                int file = open(path.c_str(), O_CREAT | O_EXCL | O_WRONLY, 0600);
                require(file >= 0, "Self-test will not overwrite an existing file.");
                const char contents[] = "Native GUI fixture\n";
                auto written = write(file, contents, sizeof contents-1);
                close(file);
                require(written == sizeof contents-1, "Cannot write GUI fixture.");
            }
            self->rebuild();
            ++test_phase; break;
        case 3:
            if (self->busy) break;
            self->complete("fresh");
            ++test_phase; break;
        case 4: {
            if (self->rows() != 1) break;
            require(fs::path(self->selected().first).filename() == "fresh.txt", "Refresh missed new file.");
            self->copy_path();
            gchar* copied = gtk_clipboard_wait_for_text(gtk_clipboard_get(GDK_SELECTION_CLIPBOARD));
            std::string clipboard = copied ? copied : "";
            g_free(copied);
            require(clipboard == self->selected().first, "Clipboard path differs from selected file.");
            self->complete("/labeled");
            ++test_phase; break;
        }
        case 5: {
            if (self->rows() != 1) break;
            require(fs::path(self->selected().first).filename() == "labeled.docx", "Wrong labeled result.");
            GtkTreeIter row;
            gtk_tree_model_get_iter_first(GTK_TREE_MODEL(self->model), &row);
            gchar* detail = nullptr;
            gtk_tree_model_get(GTK_TREE_MODEL(self->model), &row, 1, &detail, -1);
            std::string note = detail ? detail : "";
            g_free(detail);
            require(note.rfind("Label a1a1a1a1 · ", 0) == 0, "Labeled result must show its label ID.");
            self->complete("/label ");
            require(self->rows() == 1 && self->selected().second == "/label a1a1a1a1", "Label list is wrong.");
            self->activate();
            require(self->input() == "/label a1a1a1a1", "Choosing a label must search for it.");
            self->complete("/hide on"); self->activate();
            ++test_phase; break;
        }
        case 6:
            if (self->busy || !self->info->hide_restricted) break;
            self->complete("labeled");
            ++test_phase; break;
        case 7: {
            std::string status = gtk_label_get_text(GTK_LABEL(self->message));
            if (status.rfind("0 matches", 0) != 0) break;
            require(status.find("labeled files hidden") != std::string::npos, "Hidden results must be reported.");
            std::cout << "{\"native_gui_checks\":17,\"passed\":true}\n";
            gtk_window_close(GTK_WINDOW(self->window));
            return G_SOURCE_REMOVE;
        }
        }
    } catch (const std::exception& error) {
        std::cerr << error.what() << "\n";
        test_result = 1;
        gtk_window_close(GTK_WINDOW(current->window));
        return G_SOURCE_REMOVE;
    }
    return G_SOURCE_CONTINUE;
}

void style() {
    auto assets = blood::assets_directory();
    auto font = assets / "Geist.ttf";
    FcConfigAppFontAddFile(nullptr, reinterpret_cast<const FcChar8*>(font.c_str()));
    auto provider = gtk_css_provider_new();
    GError* error = nullptr;
    if (!gtk_css_provider_load_from_path(provider, (assets/"desktop.css").c_str(), &error)) {
        std::string message = error->message;
        g_error_free(error); g_object_unref(provider);
        throw std::runtime_error(message);
    }
    gtk_style_context_add_provider_for_screen(gdk_screen_get_default(), GTK_STYLE_PROVIDER(provider),
                                              GTK_STYLE_PROVIDER_PRIORITY_APPLICATION);
    g_object_unref(provider);
}
} // namespace

int main(int argc, char** argv) {
    blood::install_signals();
    try {
        std::vector<char*> arguments;
        for (int i = 0; i < argc; ++i) {
            if (std::string(argv[i]) == "--self-test") test_mode = true;
            else if (std::string(argv[i]) == "--capture" || std::string(argv[i]) == "--query") {
                std::string option = argv[i];
                if (++i >= argc) throw std::runtime_error("Missing value for " + option);
                (option == "--capture" ? capture_path : capture_query) = argv[i];
            }
            else arguments.push_back(argv[i]);
        }
        auto options = blood::parse(arguments.size(), arguments.data());
        auto identity = absolute_path(options.database.string(), true).string();
        gchar* digest = g_compute_checksum_for_string(G_CHECKSUM_SHA256, identity.c_str(), -1);
        std::string id = "io.github.Anshul261.BloodSearch.n" + std::string(digest, 16);
        g_free(digest);
        auto app = gtk_application_new(id.c_str(),
            test_mode || !capture_path.empty() ? G_APPLICATION_NON_UNIQUE : GApplicationFlags(0));
        g_set_application_name("Blood Search");
        g_signal_connect(app, "activate", G_CALLBACK(+[](GtkApplication* app, gpointer data) {
            try {
                if (current && !current->closed) {
                    gtk_window_present(GTK_WINDOW(current->window)); return;
                }
                style();
                current = std::make_shared<State>(*static_cast<Options*>(data), app);
                current->create();
                if (!capture_path.empty()) {
                    current->complete(capture_query);
                    g_timeout_add(200, capture_frame, nullptr);
                }
                if (test_mode) {
                    test_started = g_get_monotonic_time();
                    g_timeout_add(10, self_test, nullptr);
                }
            } catch (const std::exception& error) {
                std::cerr << error.what() << "\n"; test_result = 2;
                g_application_quit(G_APPLICATION(app));
            }
        }), &options);
        auto interrupt = [](gpointer) -> gboolean {
            if (current && !current->closed) gtk_window_close(GTK_WINDOW(current->window));
            return G_SOURCE_CONTINUE;
        };
        guint sigint = g_unix_signal_add(SIGINT, interrupt, nullptr);
        guint sigterm = g_unix_signal_add(SIGTERM, interrupt, nullptr);
        char name[] = "blood-search-ui";
        char* application_args[] = {name, nullptr};
        int code = g_application_run(G_APPLICATION(app), 1, application_args);
        g_source_remove(sigint); g_source_remove(sigterm);
        current.reset(); g_object_unref(app);
        return test_result ? test_result : code;
    } catch (const std::exception& error) {
        std::cerr << "blood-search: " << error.what() << "\n";
        return blood::failure_code();
    }
}

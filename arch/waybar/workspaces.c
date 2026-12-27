#define _POSIX_C_SOURCE 200809L

#include <ctype.h>
#include <errno.h>
#include <glob.h>
#include <gtk/gtk.h>
#include <limits.h>
#include <poll.h>
#include <pthread.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

typedef struct wbcffi_module wbcffi_module;

typedef struct {
    wbcffi_module *obj;
    const char *waybar_version;
    GtkWidget *(*get_root_widget)(wbcffi_module *obj);
    void (*queue_update)(wbcffi_module *obj);
} wbcffi_init_info;

typedef struct {
    const char *key;
    const char *value;
} wbcffi_config_entry;

const size_t wbcffi_version = 2;

#define MAX_WS 64
#define PERSISTENT_COUNT 3

typedef struct {
    int id;
    int windows;
    char name[32];
} ws_item_t;

typedef struct {
    int id;
    char name[32];
    GtkWidget *btn;
} ws_btn_t;

typedef struct {
    wbcffi_init_info init;
    char sock_dir[256];

    GtkWidget *root;
    GtkWidget *box;

    pthread_mutex_t lock;
    ws_item_t items[MAX_WS];
    size_t item_count;
    int active_id;
    int urgent_id;

    ws_btn_t btns[MAX_WS];
    size_t btn_count;

    pthread_t thread;
    int thread_started;
    int wake_pipe[2];
    volatile int stop;
    double scroll_acc;
} ws_state_t;

static int resolve_sock_dir(char *out, size_t out_sz) {
    const char *rt = getenv("XDG_RUNTIME_DIR");
    char rt_buf[64];
    if (!rt || !*rt) {
        snprintf(rt_buf, sizeof(rt_buf), "/run/user/%u", (unsigned)getuid());
        rt = rt_buf;
    }

    const char *sig = getenv("HYPRLAND_INSTANCE_SIGNATURE");
    if (sig && *sig) {
        snprintf(out, out_sz, "%s/hypr/%s", rt, sig);
        return 0;
    }

    char pattern[512];
    snprintf(pattern, sizeof(pattern), "%s/hypr/*/.socket.sock", rt);
    glob_t g;
    if (glob(pattern, 0, NULL, &g) == 0 && g.gl_pathc > 0) {
        char *slash = strrchr(g.gl_pathv[0], '/');
        if (slash) {
            size_t len = (size_t)(slash - g.gl_pathv[0]);
            if (len < out_sz) {
                memcpy(out, g.gl_pathv[0], len);
                out[len] = '\0';
                globfree(&g);
                return 0;
            }
        }
        globfree(&g);
    }
    return -1;
}

static int connect_unix(const char *path) {
    int fd = socket(AF_UNIX, SOCK_STREAM, 0);
    if (fd < 0)
        return -1;

    struct sockaddr_un addr;
    memset(&addr, 0, sizeof(addr));
    addr.sun_family = AF_UNIX;
    if (strlen(path) >= sizeof(addr.sun_path)) {
        close(fd);
        return -1;
    }
    strcpy(addr.sun_path, path);

    if (connect(fd, (struct sockaddr *)&addr, sizeof(addr)) < 0) {
        close(fd);
        return -1;
    }
    return fd;
}

static char *hypr_ipc(const char *sock_dir, const char *cmd) {
    char path[512];
    snprintf(path, sizeof(path), "%s/.socket.sock", sock_dir);
    int fd = connect_unix(path);
    if (fd < 0)
        return NULL;

    size_t cmd_len = strlen(cmd);
    size_t sent = 0;
    while (sent < cmd_len) {
        ssize_t n = write(fd, cmd + sent, cmd_len - sent);
        if (n <= 0) {
            if (n < 0 && errno == EINTR)
                continue;
            close(fd);
            return NULL;
        }
        sent += (size_t)n;
    }

    size_t cap = 4096;
    size_t len = 0;
    char *buf = malloc(cap);
    if (!buf) {
        close(fd);
        return NULL;
    }

    for (;;) {
        if (len + 1024 >= cap) {
            cap *= 2;
            char *nb = realloc(buf, cap);
            if (!nb) {
                free(buf);
                close(fd);
                return NULL;
            }
            buf = nb;
        }
        ssize_t n = read(fd, buf + len, cap - len - 1);
        if (n == 0)
            break;
        if (n < 0) {
            if (errno == EINTR)
                continue;
            break;
        }
        len += (size_t)n;
    }
    buf[len] = '\0';
    close(fd);
    return buf;
}

static void hypr_dispatch_ws(const char *sock_dir, int ws_id, const char *rel) {
    char cmd[128];
    if (rel)
        snprintf(cmd, sizeof(cmd), "/dispatch hl.dsp.focus({ workspace = \"%s\" })", rel);
    else
        snprintf(cmd, sizeof(cmd), "/dispatch hl.dsp.focus({ workspace = %d })", ws_id);
    char *reply = hypr_ipc(sock_dir, cmd);
    free(reply);
}

static const char *skip_ws(const char *p) {
    while (*p && isspace((unsigned char)*p))
        p++;
    return p;
}

static const char *skip_string(const char *p) {
    if (*p != '"')
        return p;
    p++;
    while (*p) {
        if (*p == '\\' && p[1]) {
            p += 2;
            continue;
        }
        if (*p == '"')
            return p + 1;
        p++;
    }
    return p;
}

static const char *skip_value(const char *p) {
    p = skip_ws(p);
    if (*p == '"')
        return skip_string(p);
    if (*p == '{' || *p == '[') {
        char open = *p;
        char close = (open == '{') ? '}' : ']';
        int depth = 1;
        p++;
        while (*p && depth > 0) {
            if (*p == '"') {
                p = skip_string(p);
                continue;
            }
            if (*p == open)
                depth++;
            else if (*p == close)
                depth--;
            p++;
        }
        return p;
    }
    while (*p && *p != ',' && *p != '}' && *p != ']' && !isspace((unsigned char)*p))
        p++;
    return p;
}

static const char *read_string(const char *p, char *out, size_t out_sz) {
    if (*p != '"')
        return p;
    p++;
    size_t i = 0;
    while (*p) {
        if (*p == '\\' && p[1]) {
            p++;
            if (i + 1 < out_sz)
                out[i++] = *p;
            p++;
            continue;
        }
        if (*p == '"') {
            p++;
            break;
        }
        if (i + 1 < out_sz)
            out[i++] = *p;
        p++;
    }
    out[i] = '\0';
    return p;
}

static const char *parse_ws_object(const char *p, ws_item_t *item) {
    memset(item, 0, sizeof(*item));
    p = skip_ws(p);
    if (*p != '{')
        return skip_value(p);
    p++;

    while (*p) {
        p = skip_ws(p);
        if (*p == '}')
            return p + 1;
        if (*p == ',') {
            p++;
            continue;
        }
        if (*p != '"') {
            p++;
            continue;
        }

        char key[32];
        p = read_string(p, key, sizeof(key));
        p = skip_ws(p);
        if (*p == ':')
            p++;
        p = skip_ws(p);

        if (strcmp(key, "id") == 0) {
            item->id = (int)strtol(p, (char **)&p, 10);
        } else if (strcmp(key, "windows") == 0) {
            item->windows = (int)strtol(p, (char **)&p, 10);
        } else if (strcmp(key, "name") == 0 && *p == '"') {
            p = read_string(p, item->name, sizeof(item->name));
        } else {
            p = skip_value(p);
        }
    }
    return p;
}

static int cmp_ws(const void *a, const void *b) {
    const ws_item_t *wa = (const ws_item_t *)a;
    const ws_item_t *wb = (const ws_item_t *)b;
    return (wa->id > wb->id) - (wa->id < wb->id);
}

static void parse_workspaces_json(const char *json, ws_item_t *out, size_t *out_count) {
    *out_count = 0;
    for (int i = 1; i <= PERSISTENT_COUNT; i++) {
        out[*out_count].id = i;
        out[*out_count].windows = 0;
        snprintf(out[*out_count].name, sizeof(out[*out_count].name), "%d", i);
        (*out_count)++;
    }

    if (!json)
        return;

    const char *p = skip_ws(json);
    if (*p != '[')
        return;
    p++;

    while (*p) {
        p = skip_ws(p);
        if (*p == ']')
            break;
        if (*p == ',') {
            p++;
            continue;
        }
        if (*p != '{') {
            p = skip_value(p);
            continue;
        }

        ws_item_t parsed;
        p = parse_ws_object(p, &parsed);
        if (parsed.id <= 0)
            continue;
        if (!parsed.name[0])
            snprintf(parsed.name, sizeof(parsed.name), "%d", parsed.id);

        int replaced = 0;
        for (size_t i = 0; i < *out_count; i++) {
            if (out[i].id == parsed.id) {
                out[i] = parsed;
                replaced = 1;
                break;
            }
        }
        if (!replaced && *out_count < MAX_WS) {
            out[(*out_count)++] = parsed;
        }
    }

    qsort(out, *out_count, sizeof(ws_item_t), cmp_ws);
}

static int parse_active_ws_id(const char *json) {
    if (!json)
        return 0;
    ws_item_t active;
    parse_ws_object(json, &active);
    return active.id;
}

static int find_client_ws_id(const char *clients_json, const char *target_addr) {
    if (!clients_json || !target_addr || !*target_addr)
        return 0;
    const char *p = skip_ws(clients_json);
    if (*p != '[')
        return 0;
    p++;

    while (*p) {
        p = skip_ws(p);
        if (*p == ']')
            break;
        if (*p == ',') {
            p++;
            continue;
        }
        if (*p != '{') {
            p = skip_value(p);
            continue;
        }

        p++;
        char addr[64] = "";
        int ws_id = 0;
        while (*p) {
            p = skip_ws(p);
            if (*p == '}') {
                p++;
                break;
            }
            if (*p == ',') {
                p++;
                continue;
            }
            if (*p != '"') {
                p++;
                continue;
            }

            char key[32];
            p = read_string(p, key, sizeof(key));
            p = skip_ws(p);
            if (*p == ':')
                p++;
            p = skip_ws(p);

            if (strcmp(key, "address") == 0 && *p == '"') {
                p = read_string(p, addr, sizeof(addr));
            } else if (strcmp(key, "workspace") == 0 && *p == '{') {
                ws_item_t ws;
                p = parse_ws_object(p, &ws);
                ws_id = ws.id;
            } else {
                p = skip_value(p);
            }
        }

        const char *cmp_addr = (strncmp(addr, "0x", 2) == 0) ? addr + 2 : addr;
        const char *cmp_target = (strncmp(target_addr, "0x", 2) == 0) ? target_addr + 2 : target_addr;
        if (*cmp_addr && strcmp(cmp_addr, cmp_target) == 0 && ws_id > 0)
            return ws_id;
    }
    return 0;
}

static void refresh_state(ws_state_t *st, const char *urgent_addr) {
    char *ws_json = hypr_ipc(st->sock_dir, "j/workspaces");
    char *act_json = hypr_ipc(st->sock_dir, "j/activeworkspace");

    ws_item_t next_items[MAX_WS];
    size_t next_count = 0;
    parse_workspaces_json(ws_json, next_items, &next_count);
    int next_active = parse_active_ws_id(act_json);

    int next_urgent = -1;
    if (urgent_addr && *urgent_addr) {
        char *clients_json = hypr_ipc(st->sock_dir, "j/clients");
        int u_id = find_client_ws_id(clients_json, urgent_addr);
        free(clients_json);
        if (u_id > 0 && u_id != next_active)
            next_urgent = u_id;
    }

    free(ws_json);
    free(act_json);

    pthread_mutex_lock(&st->lock);
    memcpy(st->items, next_items, next_count * sizeof(ws_item_t));
    st->item_count = next_count;
    if (next_active > 0)
        st->active_id = next_active;
    if (next_urgent > 0)
        st->urgent_id = next_urgent;
    else if (st->urgent_id == st->active_id)
        st->urgent_id = 0;
    pthread_mutex_unlock(&st->lock);

    st->init.queue_update(st->init.obj);
}

static int is_relevant_event(const char *line, char *urgent_addr, size_t addr_sz) {
    static const char *const prefixes[] = {
        "workspacev2>>",
        "focusedmonv2>>",
        "createworkspacev2>>",
        "destroyworkspacev2>>",
        "openwindow>>",
        "closewindow>>",
        "movewindowv2>>",
        "configreloaded>>",
    };

    if (strncmp(line, "urgent>>", 8) == 0) {
        snprintf(urgent_addr, addr_sz, "%s", line + 8);
        return 1;
    }
    for (size_t i = 0; i < sizeof(prefixes) / sizeof(prefixes[0]); i++) {
        if (strncmp(line, prefixes[i], strlen(prefixes[i])) == 0)
            return 1;
    }
    return 0;
}

static void *listener_main(void *arg) {
    ws_state_t *st = (ws_state_t *)arg;
    char sock2_path[512];
    snprintf(sock2_path, sizeof(sock2_path), "%s/.socket2.sock", st->sock_dir);

    while (!st->stop) {
        int sfd = connect_unix(sock2_path);
        refresh_state(st, NULL);
        if (sfd < 0) {
            struct pollfd pfd = {.fd = st->wake_pipe[0], .events = POLLIN};
            poll(&pfd, 1, 250);
            continue;
        }

        char buf[8192];
        size_t used = 0;
        while (!st->stop) {
            struct pollfd pfds[2] = {
                {.fd = sfd, .events = POLLIN},
                {.fd = st->wake_pipe[0], .events = POLLIN},
            };
            int rc = poll(pfds, 2, -1);
            if (rc < 0) {
                if (errno == EINTR)
                    continue;
                break;
            }
            if (pfds[1].revents & POLLIN)
                break;
            if (!(pfds[0].revents & POLLIN))
                continue;

            ssize_t n = read(sfd, buf + used, sizeof(buf) - used - 1);
            if (n <= 0)
                break;
            used += (size_t)n;
            buf[used] = '\0';

            int need_refresh = 0;
            char urgent_addr[64] = "";
            char *start = buf;
            char *nl;
            while ((nl = strchr(start, '\n')) != NULL) {
                *nl = '\0';
                if (is_relevant_event(start, urgent_addr, sizeof(urgent_addr)))
                    need_refresh = 1;
                start = nl + 1;
            }
            size_t rem = strlen(start);
            if (rem > 0 && start != buf)
                memmove(buf, start, rem);
            used = rem;
            if (used >= sizeof(buf) - 1)
                used = 0;

            if (need_refresh)
                refresh_state(st, urgent_addr);
        }
        close(sfd);
    }
    return NULL;
}

static gboolean on_button_press(GtkWidget *widget, GdkEventButton *event, gpointer data) {
    if (event->type != GDK_BUTTON_PRESS || event->button != 1)
        return FALSE;

    ws_state_t *st = (ws_state_t *)data;
    int ws_id = GPOINTER_TO_INT(g_object_get_data(G_OBJECT(widget), "ws-id"));
    if (ws_id > 0)
        hypr_dispatch_ws(st->sock_dir, ws_id, NULL);
    return TRUE;
}

static gboolean on_scroll(GtkWidget *widget, GdkEventScroll *event, gpointer data) {
    (void)widget;
    ws_state_t *st = (ws_state_t *)data;

    if (event->direction == GDK_SCROLL_UP || event->direction == GDK_SCROLL_LEFT) {
        hypr_dispatch_ws(st->sock_dir, 0, "e-1");
        return TRUE;
    }
    if (event->direction == GDK_SCROLL_DOWN || event->direction == GDK_SCROLL_RIGHT) {
        hypr_dispatch_ws(st->sock_dir, 0, "e+1");
        return TRUE;
    }
    if (event->direction == GDK_SCROLL_SMOOTH) {
        double d = (event->delta_y != 0.0) ? event->delta_y : event->delta_x;
        st->scroll_acc += d;
        if (st->scroll_acc <= -1.0) {
            st->scroll_acc = 0.0;
            hypr_dispatch_ws(st->sock_dir, 0, "e-1");
        } else if (st->scroll_acc >= 1.0) {
            st->scroll_acc = 0.0;
            hypr_dispatch_ws(st->sock_dir, 0, "e+1");
        }
        return TRUE;
    }
    return FALSE;
}

static void sync_class(GtkStyleContext *ctx, const char *cls, int enabled) {
    if (enabled)
        gtk_style_context_add_class(ctx, cls);
    else
        gtk_style_context_remove_class(ctx, cls);
}

void wbcffi_update(void *instance);

void *wbcffi_init(const wbcffi_init_info *init_info,
                  const wbcffi_config_entry *config_entries,
                  size_t config_entries_len) {
    (void)config_entries;
    (void)config_entries_len;

    ws_state_t *st = calloc(1, sizeof(*st));
    if (!st)
        return NULL;

    st->init = *init_info;
    st->wake_pipe[0] = -1;
    st->wake_pipe[1] = -1;
    pthread_mutex_init(&st->lock, NULL);

    if (resolve_sock_dir(st->sock_dir, sizeof(st->sock_dir)) < 0) {
        pthread_mutex_destroy(&st->lock);
        free(st);
        return NULL;
    }

    if (pipe(st->wake_pipe) < 0) {
        pthread_mutex_destroy(&st->lock);
        free(st);
        return NULL;
    }

    st->root = init_info->get_root_widget(init_info->obj);
    st->box = gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 0);
    gtk_widget_set_name(st->box, "workspaces");
    gtk_container_add(GTK_CONTAINER(st->root), st->box);

    gtk_widget_add_events(st->root, GDK_SCROLL_MASK | GDK_SMOOTH_SCROLL_MASK);
    g_signal_connect(st->root, "scroll-event", G_CALLBACK(on_scroll), st);

    /* Populate initial buttons synchronously on startup so the first frame shows workspaces. */
    char *ws_json = hypr_ipc(st->sock_dir, "j/workspaces");
    char *act_json = hypr_ipc(st->sock_dir, "j/activeworkspace");
    parse_workspaces_json(ws_json, st->items, &st->item_count);
    st->active_id = parse_active_ws_id(act_json);
    free(ws_json);
    free(act_json);

    wbcffi_update(st);
    gtk_widget_show_all(st->root);

    if (pthread_create(&st->thread, NULL, listener_main, st) == 0)
        st->thread_started = 1;

    return st;
}

void wbcffi_update(void *instance) {
    ws_state_t *st = (ws_state_t *)instance;

    ws_item_t snap[MAX_WS];
    size_t count = 0;
    int active_id = 0;
    int urgent_id = 0;

    pthread_mutex_lock(&st->lock);
    count = st->item_count;
    if (count > MAX_WS)
        count = MAX_WS;
    memcpy(snap, st->items, count * sizeof(ws_item_t));
    active_id = st->active_id;
    urgent_id = st->urgent_id;
    pthread_mutex_unlock(&st->lock);

    int rebuild = (count != st->btn_count);
    if (!rebuild) {
        for (size_t i = 0; i < count; i++) {
            if (snap[i].id != st->btns[i].id || strcmp(snap[i].name, st->btns[i].name) != 0) {
                rebuild = 1;
                break;
            }
        }
    }

    if (rebuild) {
        GList *children = gtk_container_get_children(GTK_CONTAINER(st->box));
        for (GList *l = children; l != NULL; l = l->next)
            gtk_widget_destroy(GTK_WIDGET(l->data));
        g_list_free(children);

        st->btn_count = 0;
        for (size_t i = 0; i < count; i++) {
            GtkWidget *btn = gtk_button_new();
            GtkWidget *lbl = gtk_label_new(snap[i].name);
            gtk_container_add(GTK_CONTAINER(btn), lbl);
            gtk_widget_set_can_focus(btn, FALSE);
            gtk_button_set_relief(GTK_BUTTON(btn), GTK_RELIEF_NONE);
            gtk_widget_add_events(btn, GDK_BUTTON_PRESS_MASK);
            g_object_set_data(G_OBJECT(btn), "ws-id", GINT_TO_POINTER(snap[i].id));
            g_signal_connect(btn, "button-press-event", G_CALLBACK(on_button_press), st);
            gtk_box_pack_start(GTK_BOX(st->box), btn, FALSE, FALSE, 0);

            st->btns[i].id = snap[i].id;
            snprintf(st->btns[i].name, sizeof(st->btns[i].name), "%s", snap[i].name);
            st->btns[i].btn = btn;
            st->btn_count++;
        }
        gtk_widget_show_all(st->box);
    }

    for (size_t i = 0; i < count; i++) {
        GtkStyleContext *ctx = gtk_widget_get_style_context(st->btns[i].btn);
        int is_active = (snap[i].id == active_id);
        int is_empty = (snap[i].windows == 0);
        int is_urgent = (!is_active && snap[i].id == urgent_id);

        sync_class(ctx, "active", is_active);
        sync_class(ctx, "empty", is_empty);
        sync_class(ctx, "urgent", is_urgent);
    }
}

void wbcffi_deinit(void *instance) {
    ws_state_t *st = (ws_state_t *)instance;
    if (!st)
        return;

    st->stop = 1;
    if (st->wake_pipe[1] >= 0) {
        char b = 1;
        ssize_t unused = write(st->wake_pipe[1], &b, 1);
        (void)unused;
    }
    if (st->thread_started)
        pthread_join(st->thread, NULL);

    if (st->wake_pipe[0] >= 0)
        close(st->wake_pipe[0]);
    if (st->wake_pipe[1] >= 0)
        close(st->wake_pipe[1]);

    pthread_mutex_destroy(&st->lock);
    free(st);
}

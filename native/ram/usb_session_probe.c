/* W300 R4EA031: test the MMI/USB boundary with a bounded scalar round-trip.
 * No downloaded code runs in this diagnostic. Only the UI owns a Book or GUI.
 */
#include "api.h"
typedef struct Book Book;
typedef struct Page Page;
struct Book { void *xbook; void (*close)(Book *); int id; const Page *page, *base; void *guis; };
typedef struct { int event; int (*handler)(void *, Book *); } Event;
struct Page { const char *name; void *sub; const Event *events; };
#include "firmware.h"

#define CURRENT_PROCESS FN(0x4418fdf0, u32 (*)(void))
#define GET_BLOCK FN(0x4418fe28, u32 (*)(u32))
#define GET_ENV FN(0x44149d27, u32 (*)(u32,const char *))
#define SET_ENV FN(0x44149d3b, u32 (*)(u32,const char *,u32))
#define PARSE FN(0x44926339, u32 (*)(void *,u32 *,u32,u32))
#define AT_END FN(0x44926185, u32 (*)(void *))
#define CHANNEL FN(0x449263d5, u32 (*)(void *))
#define SEND FN(0x4492cad9, u32 (*)(const char *,u16,u32,u32))

static const char key[] = "codex_link2";
const char codex_at_name[] = "*ECODEX=";
const u16 conversation_menu_id[] = L"CodexLoop";
enum { READY = 1, REQUEST = 0x10000, ACK = 0x20000, MAX_TOKEN = 9999 };
typedef struct { Book book; void *gui; u32 block; u16 timer, polls; } Screen;

static void title(Screen *s, const u16 *text) {
    TITLE(s->gui, TEXT(text, 0, 65535));
}
static void show_token(Screen *s, u32 token) {
    u16 label[9];
    label[0] = 'U'; label[1] = 'S'; label[2] = 'B'; label[3] = ' ';
    label[8] = 0;
    for (int i = 7; i >= 4; --i) {
        label[i] = '0' + token % 10;
        token /= 10;
    }
    title(s, label);
}
static void poll(u16 timer, void *data) {
    Screen *s = data;
    (void)timer;
    s->timer = 0;
    if (!s->block) {
        u32 block = GET_BLOCK(CURRENT_PROCESS());
        if (!block || block == ~0u || !SET_ENV(block, key, READY)) {
            title(s, L"USB session unavailable");
            return;
        }
        s->block = block;
        title(s, L"Waiting for Mac");
    }
    u32 value = GET_ENV(s->block, key);
    if (value > REQUEST && value <= REQUEST + MAX_TOKEN) {
        u32 token = value - REQUEST;
        show_token(s, token);
        if (!SET_ENV(s->block, key, ACK + token))
            title(s, L"USB reply unavailable");
        return;
    }
    if (++s->polls < 120)
        s->timer = TIMER(500, poll, s);
    if (!s->timer) {
        SET_ENV(s->block, key, 0);
        title(s, L"USB session ended");
    }
}
static void close_screen(Book *book) {
    Screen *s = (Screen *)book;
    if (s->timer) KILL(&s->timer);
    if (s->block) SET_ENV(s->block, key, 0);
    if (s->gui) GUI_FREE(s->gui);
    s->block = 0;
    s->gui = 0;
}
static void back(Book *book, void *gui) { (void)gui; CLOSE_BOOK(book); }
static int leave(void *event, Book *book) { (void)event; CLOSE_BOOK(book); return 1; }
static int enter(void *event, Book *book) {
    Screen *s = (Screen *)book;
    (void)event;
    if (s->gui) return 1;
    s->gui = LIST(book, 0);
    if (!s->gui) return leave(0, book);
    LIST_COUNT(s->gui, 0);
    KEY(s->gui, 0xfc0, back);
    KEY(s->gui, 0xfaf, back);
    title(s, L"USB conversation");
    SHOW(s->gui);
    s->timer = TIMER(1500, poll, s);
    if (!s->timer) title(s, L"USB timer unavailable");
    return 1;
}
static const Event base_events[] = {{0x7b2, leave}, {17, leave}, {0, 0}};
static const Event main_events[] = {{5, enter}, {0, 0}};
static const Page base_page = {"CodexUSBBase", 0, base_events};
static const Page main_page = {"CodexUSBMain", 0, main_events};
static int is_ours(Book *book) { return book && book->close == close_screen; }

__attribute__((section(".text.host_entry")))
int conversation_entry(void *menu) {
    u8 *item = menu;
    if (!item) return 0;
    if (item[10] == 2) item[20] = 1;
    if (item[10] != 0) return 0;
    Book *existing = FIND_BOOK(is_ours);
    if (existing) { FOCUS(existing, 0); return 0; }
    Screen *s = ALLOC(sizeof(*s), 1, 5);
    if (!s) return 0;
    for (u32 i = 0; i < sizeof(*s); ++i) ((u8 *)s)[i] = 0;
    if (CREATE_BOOK(&s->book, close_screen, &base_page, "CodexUSB", -1, 0))
        GOTO(&s->book, &main_page);
    else FREE(s);
    return 0;
}

/* A different block yields a closed link. Never follow a value as a pointer. */
__attribute__((section(".text.at_entry")))
u32 codex_at_entry(void *parser, u8 *dispatch, u8 *result) {
    u32 op = 0, token = 0;
    const char *reply = "+ELINK:2";
    if (!parser || !dispatch || !result) return 1;
    *dispatch = 0; *result = 4;
    if (PARSE(parser, &op, 0, 1) != 1 || op > 2) return 1;
    if (op && (PARSE(parser, &token, 0, 1) != 1 || !token || token > MAX_TOKEN)) return 1;
    if (!AT_END(*(void **)parser)) return 1;
    if (op) {
        u32 block = GET_BLOCK(CURRENT_PROCESS());
        if (!block || block == ~0u) return 1;
        u32 value = GET_ENV(block, key);
        if (op == 1 && value == READY && SET_ENV(block, key, REQUEST + token))
            reply = "+ELINK:QUEUED";
        else if (op == 2 && value == ACK + token) reply = "+ELINK:ACK";
        else reply = "+ELINK:UNAVAILABLE";
    }
    u16 length = 0;
    while (reply[length]) ++length;
    if (SEND(reply, length, CHANNEL(parser), 16)) *result = 0;
    return 2;
}

#include <cstdint>
#include <cstdio>
#include <cstring>
#include <iostream>
#include <string>

struct LeafNode {
    uint64_t pad = 0x1122334455667788ULL;
    int32_t gold = 54321;
    float hp = 98.5f;
};

struct MidNode {
    uint64_t padA = 0;
    LeafNode *leaf = nullptr;
};

struct HeroStruct {
    int32_t hp = 750;
    float stamina = 42.25f;
    double xp = 12345.6789;
    LeafNode *ptr = nullptr;
};

static MidNode *g_rootPtr = nullptr;
static int32_t g_i32 = 1337001;
static int64_t g_i64 = 9876543210123LL;
static float g_f32 = 123.45f;
static double g_f64 = 98765.4321;
static char g_utf8[64] = "MigakiMemScanTestUTF8";
static char16_t g_utf16[64] = u"MigakiWideStrTest";
// Shift-JIS bytes for "テスト" (0x83 0x65 0x83 0x58 0x83 0x67)
static unsigned char g_sjis[16] = {0x83, 0x65, 0x83, 0x58, 0x83, 0x67, 0x00};
static unsigned char g_aob[12] = {0xDE, 0xAD, 0xBE, 0xEF, 0x13, 0x37, 0xCA, 0xFE, 0x42, 0x99, 0x00, 0x11};

int main() {
    auto *leaf = new LeafNode();
    auto *mid = new MidNode();
    mid->leaf = leaf;
    g_rootPtr = mid;

    HeroStruct hero;
    hero.ptr = leaf;

    std::printf("ADDR_ROOT=%p\n", static_cast<void *>(&g_rootPtr));
    std::printf("ADDR_GOLD=%p\n", static_cast<void *>(&leaf->gold));
    std::printf("ADDR_I32=%p\n", static_cast<void *>(&g_i32));
    std::printf("ADDR_I64=%p\n", static_cast<void *>(&g_i64));
    std::printf("ADDR_F32=%p\n", static_cast<void *>(&g_f32));
    std::printf("ADDR_F64=%p\n", static_cast<void *>(&g_f64));
    std::printf("ADDR_UTF8=%p\n", static_cast<void *>(g_utf8));
    std::printf("ADDR_UTF16=%p\n", static_cast<void *>(g_utf16));
    std::printf("ADDR_SJIS=%p\n", static_cast<void *>(g_sjis));
    std::printf("ADDR_AOB=%p\n", static_cast<void *>(g_aob));
    std::printf("ADDR_HERO=%p\n", static_cast<void *>(&hero));
    std::printf("READY\n");
    std::fflush(stdout);

    std::string cmd;
    while (std::cin >> cmd) {
        if (cmd == "set_i32") {
            int32_t v = 0;
            std::cin >> v;
            g_i32 = v;
            std::printf("OK %d\n", g_i32);
        } else if (cmd == "inc_i32") {
            int32_t d = 0;
            std::cin >> d;
            g_i32 += d;
            std::printf("OK %d\n", g_i32);
        } else if (cmd == "get_i32") {
            std::printf("VAL %d\n", g_i32);
        } else if (cmd == "set_gold") {
            int32_t v = 0;
            std::cin >> v;
            leaf->gold = v;
            std::printf("OK %d\n", leaf->gold);
        } else if (cmd == "get_gold") {
            std::printf("VAL %d\n", leaf->gold);
        } else if (cmd == "ping") {
            std::printf("PONG\n");
        } else if (cmd == "quit") {
            std::printf("BYE\n");
            std::fflush(stdout);
            break;
        }
        std::fflush(stdout);
    }

    delete mid;
    delete leaf;
    return 0;
}

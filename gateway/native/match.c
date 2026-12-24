// Encode local proof ranges only. The receiver always uses the bounded Python decoder.
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <arpa/inet.h>
typedef unsigned char byte;

static inline int equal32(const byte *a, const byte *b) { return !memcmp(a, b, 32); }

static inline uint32_t bucket(const byte *p, unsigned size, unsigned mask) {
    uint32_t a, b, c;
    memcpy(&a, p, 4);
    memcpy(&b, p + 16, 4);
    memcpy(&c, p + size - 4, 4);
    uint32_t k = a * 0x9e3779b1u ^ b * 0x85ebca6bu ^ c * 0xc2b2ae35u;
    return (k ^ (k >> 16)) & mask;
}
static inline void instruction(byte *p, uint32_t offset, uint32_t n) {
    uint32_t fields[2] = {htonl(offset), htonl(n)};
    memcpy(p, fields, 8);
}
int encode_ranges(const byte *data, unsigned len, const byte *src, unsigned n,
                  unsigned width, unsigned step, byte *out, unsigned cap) {
    if (len > 524288 || n > 524288 || cap < len + 8 || (width != 32 && width != 64) ||
        !(step == 1 || step == 8 || step == 16 || step == width) || n / step > 65536)
        return -1;
    unsigned slots = 64;
    while (slots < 4 * (n / step))
        slots *= 2;
    uint32_t *table = calloc(slots, sizeof(*table));
    if (!table)
        return -1;
    unsigned mask = slots - 1;
    int result = -1;
    // On duplicate anchors retain the last offset, as in the reference dict.
    for (unsigned i = 0; i + width <= n; i += step) {
        unsigned h = bucket(src + i, width, mask);
        for (unsigned probe = 0; table[h]; probe++, h = (h + 1) & mask) {
            if (probe >= 32)
                goto done;
            if (!memcmp(src + i, src + table[h] - 1, width))
                break;
        }
        table[h] = i + 1;
    }
    unsigned pos = 0, last = 0, w = 0;
    while (pos + width <= len) {
        unsigned h = bucket(data + pos, width, mask);
        unsigned offset = 0;
        for (unsigned probe = 0; table[h]; probe++, h = (h + 1) & mask) {
            if (probe >= 32)
                goto done;
            unsigned i = table[h] - 1;
            if (!equal32(data + pos, src + i))
                continue;
            if (width == 64 && !equal32(data + pos + 32, src + i + 32))
                continue;
            offset = i + 1;
            break;
        }
        if (!offset) {
            pos++;
            continue;
        }
        unsigned start = pos, left = offset - 1, end = pos + width, right = left + width;
        while (start > last && left && data[start - 1] == src[left - 1]) {
            start--;
            left--;
        }
        while (end + 32 <= len && right + 32 <= n && equal32(data + end, src + right)) {
            end += 32;
            right += 32;
        }
        while (end < len && right < n && data[end] == src[right]) {
            end++;
            right++;
        }
        if (start > last) {
            unsigned literal = start - last;
            if (w + 8 + literal > cap)
                goto done;
            instruction(out + w, UINT32_MAX, literal);
            memcpy(out + w + 8, data + last, literal);
            w += 8 + literal;
        }
        if (w + 8 > cap)
            goto done;
        instruction(out + w, left, end - start);
        w += 8;
        pos = last = end;
    }
    if (last < len) {
        if (w + 8 + len - last > cap)
            goto done;
        instruction(out + w, UINT32_MAX, len - last);
        memcpy(out + w + 8, data + last, len - last);
        w += 8 + len - last;
    }
    result = (int)w;
done:
    free(table);
    return result;
}
// The keys are unique 32-byte words from unmatched literals. Scan once,
// retaining the last occurrence exactly as the Python dictionary does.
int locate_words(const byte *src, unsigned n, const byte *keys, unsigned count, int *offsets) {
    if (n > 262144 || !count || count > 16384)
        return -1;
    unsigned slots = 64;
    while (slots < 4 * count)
        slots *= 2;
    uint32_t *table = calloc(slots, sizeof(*table));
    if (!table)
        return -1;
    unsigned mask = slots - 1;
    int result = -1;
    for (unsigned i = 0; i < count; ++i) {
        offsets[i] = -1;
        unsigned h = bucket(keys + 32 * i, 32, mask);
        for (unsigned probe = 0; table[h]; probe++, h = (h + 1) & mask)
            if (probe >= 32)
                goto done;
        table[h] = i + 1;
    }
    for (unsigned i = 0; i + 32 <= n; ++i) {
        unsigned h = bucket(src + i, 32, mask);
        for (unsigned probe = 0; table[h]; probe++, h = (h + 1) & mask) {
            if (probe >= 32)
                goto done;
            unsigned index = table[h] - 1;
            if (equal32(src + i, keys + 32 * index)) {
                offsets[index] = (int)i;
                break;
            }
        }
    }
    result = 0;
done:
    free(table);
    return result;
}

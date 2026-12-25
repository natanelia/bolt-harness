// Isolated C++23 counterpart of Screen::words::<true> for prevalidated
// ASCII inputs. Never linked into bh. No marker, UTF-8 or egress policy here.
#include <array>
#include <bit>
#include <cstddef>
#include <cstdint>
#include <span>
#include <string_view>
#ifdef AVX2_CLASSIFIER
#include <immintrin.h>
#endif

namespace {
using Byte = std::uint8_t;
using Bytes = std::span<const Byte>;
using Block = std::array<Byte, 16>;
using Mask = std::array<std::uint64_t, 2>;
static_assert(std::endian::native == std::endian::little);

constexpr bool within(Byte b, Byte a, Byte count) {
    return static_cast<Byte>(b - a) < count;
}

constexpr bool digit(Byte b) { return within(b, '0', 10); }
constexpr bool letter(Byte b) { return within(b | 32, 'a', 26); }
constexpr bool part(Byte b) {
#ifdef MASK_DELIMITERS
    // Mask bit 1 for '-' or '/', and bit 2 for '+' or '/'. A four-way
    // equality chain became a scalar bit-table lookup with GCC 14.
    return digit(b) | letter(b) | ((b & 0xfd) == '-') | ((b & 0xfb) == '+') | (b == '_');
#else
    return digit(b) | letter(b) | (b == '-') | (b == '_') | (b == '/') | (b == '+');
#endif
}

constexpr bool plain(Byte b) {
    return within(b, 32, 95) | within(b, 9, 2) | (b == 13);
}

// Let the matching CPU target specialize the inner counting loops.
#ifdef AVX2_CLASSIFIER
__attribute__((always_inline)) inline
#endif
bool prefix(Bytes s, std::string_view prefix) {
    for (std::size_t i = 0; i < prefix.size(); ++i) {
        if ((s[i] | 32) != static_cast<Byte>(prefix[i])) return false;
    }
    return true;
}

#ifdef AVX2_CLASSIFIER
__attribute__((always_inline)) inline
#endif
bool token(Bytes s) {
    if (s.size() < 20) return false;
    if (prefix(s, "sk-") || prefix(s, "akia") || prefix(s, "absk")) return true;
    if (s.size() < 44) return false;
    std::size_t digits = 0;
    for (Byte b : s) digits += digit(b);
    if (digits < 6) return false;
    std::size_t letters = 0;
    for (Byte b : s) letters += letter(b);
    if (letters < 8) return false;
    for (Byte b : s) if (!digit(b) && !within(b | 32, 'a', 6)) return true;
    return false;
}
#ifdef AVX2_CLASSIFIER
using Lanes = std::array<Byte, 32>;

consteval Lanes classes(bool word) {
    Lanes table{};
    for (Byte b = 0; b < 128; ++b) {
        if (word ? part(b) : plain(b)) {
            const auto i = b & 15;
            table[i] |= 1u << (b >> 4);
            table[i + 16] = table[i];
        }
    }
    return table;
}

struct Progress {
    std::size_t start;
    bool credential;
    bool needs_check;
};

// Match the production algorithm and feature guard, including the two
// independent 16-byte boundaries. Avoid aligned reads of the input buffer.
__attribute__((target("avx2")))
Progress wide(Bytes s) {
    constexpr Lanes words = classes(true), display = classes(false);
    constexpr Lanes high = {
        1, 2, 4, 8, 16, 32, 64, 128, 0, 0, 0, 0, 0, 0, 0, 0,
        1, 2, 4, 8, 16, 32, 64, 128, 0, 0, 0, 0, 0, 0, 0, 0
    };
    const auto w = _mm256_loadu_si256(reinterpret_cast<const __m256i*>(words.data()));
    const auto d = _mm256_loadu_si256(reinterpret_cast<const __m256i*>(display.data()));
    const auto h = _mm256_loadu_si256(reinterpret_cast<const __m256i*>(high.data()));
    const auto zero = _mm256_setzero_si256();
    const auto low = _mm256_set1_epi8(15);
    auto suspect = zero;
    std::size_t start = 0;
    bool credential = false;
    for (std::size_t i = 0; s.size() - i >= 32; i += 32) {
        const auto x = _mm256_loadu_si256(reinterpret_cast<const __m256i*>(s.data() + i));
        const auto top = _mm256_and_si256(_mm256_srli_epi16(x, 4), low);
        const auto bits = _mm256_shuffle_epi8(h, top);
        const auto valid = _mm256_and_si256(_mm256_shuffle_epi8(d, x), bits);
        const auto chars = _mm256_and_si256(_mm256_shuffle_epi8(w, x), bits);
        suspect = _mm256_or_si256(suspect, _mm256_cmpeq_epi8(valid, zero));
        const auto mask = static_cast<std::uint32_t>(_mm256_movemask_epi8(_mm256_cmpeq_epi8(chars, zero)));
        for (unsigned shift : {0, 16}) {
            const auto separators = static_cast<std::uint16_t>(mask >> shift);
            if (!separators) continue;
            const std::size_t offset = i + shift;
            const auto end = offset + std::countr_zero(separators);
            if (end - start >= 20) credential |= token(s.subspan(start, end - start));
            start = offset + 16 - std::countl_zero(separators);
        }
    }
    return {start, credential, _mm256_movemask_epi8(suspect) != 0};
}
#endif
} // namespace

extern "C" int words(const Byte* data, std::size_t n) {
    const Bytes s(data, n);
    std::size_t start = 0;
    bool credential = false, needs_check = false;
    std::size_t offset = 0;
#ifdef AVX2_CLASSIFIER
    if (n >= 96 && __builtin_cpu_supports("avx2")) {
        const auto state = wide(s);
        offset = n / 32 * 32;
        start = state.start;
        credential = state.credential;
        needs_check = state.needs_check;
    } else
#endif
    for (; n - offset >= 16; offset += 16) {
        Block separators{}, valid{};
        for (std::size_t i = 0; i < 16; ++i) {
            const Byte b = s[offset + i];
            valid[i] = plain(b);
            separators[i] = !part(b);
        }
        const auto [p, q] = std::bit_cast<Mask>(valid);
        needs_check |= (p & q) != 0x0101010101010101ULL;
        const auto [lo, hi] = std::bit_cast<Mask>(separators);
        if ((lo | hi) == 0) continue;
        const auto leading = hi ? std::countl_zero(hi) : 64 + std::countl_zero(lo);
        const auto trailing = lo ? std::countr_zero(lo) : 64 + std::countr_zero(hi);
        const auto end = offset + static_cast<std::size_t>(trailing / 8);
        if (end - start >= 20) credential |= token(s.subspan(start, end - start));
        start = offset + 16 - static_cast<std::size_t>(leading / 8);
    }
    for (; offset < n; ++offset) {
        const Byte b = s[offset];
        if (part(b)) continue;
        if (!plain(b)) return 1;
        if (offset - start >= 20) credential |= token(s.subspan(start, offset - start));
        start = offset + 1;
    }
    if (needs_check) {
        for (Byte b : s) if (!plain(b)) return 1;
    }
    return (credential || token(s.subspan(start))) ? 2 : 0;
}

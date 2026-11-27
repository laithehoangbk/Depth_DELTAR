/* Small transfer helper for Tina images without base64/gzip shell applets. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <zlib.h>

static const char alphabet[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

static int encode(const char *path, long offset, long remaining)
{
    FILE *in = fopen(path, "rb");
    if (!in) return 1;
    if (offset < 0 || remaining < 0 || fseek(in, offset, SEEK_SET)) { fclose(in); return 1; }
    unsigned char data[3];
    size_t n;
    unsigned column = 0;
    while (remaining > 0 && (n = fread(data, 1, remaining < 3 ? (size_t)remaining : 3, in))) {
        remaining -= (long)n;
        unsigned value = (unsigned)data[0] << 16;
        if (n > 1) value |= (unsigned)data[1] << 8;
        if (n > 2) value |= data[2];
        putchar(alphabet[value >> 18]);
        putchar(alphabet[(value >> 12) & 63]);
        putchar(n > 1 ? alphabet[(value >> 6) & 63] : '=');
        putchar(n > 2 ? alphabet[value & 63] : '=');
        if ((column += 4) == 76) { putchar('\n'); column = 0; }
    }
    int failed = ferror(in);
    if (column) putchar('\n');
    fclose(in);
    if (fflush(stdout) || ferror(stdout)) failed = 1;
    return failed;
}

static int pack(const char *path, const char *output)
{
    FILE *in = fopen(path, "rb");
    if (!in) return 1;
    gzFile out = gzopen(output, "wb1");
    if (!out) { fclose(in); return 1; }
    unsigned char data[4096];
    size_t n;
    int failed = 0;
    while ((n = fread(data, 1, sizeof(data), in)))
        if (gzwrite(out, data, (unsigned)n) != (int)n) { failed = 1; break; }
    if (ferror(in)) failed = 1;
    fclose(in);
    if (gzclose(out) != Z_OK) failed = 1;
    struct stat info;
    if (failed || stat(output, &info)) return 1;
    printf("__CAM_FILE_SIZE__=%ld\n", (long)info.st_size);
    return 0;
}

static int unpack(const char *path, const char *output)
{
    char temporary[512];
    if (snprintf(temporary, sizeof(temporary), "%s.gz", output) >= (int)sizeof(temporary)) return 1;
    FILE *in = fopen(path, "rb");
    if (!in) return 1;
    FILE *out = fopen(temporary, "wb");
    if (!out) { fclose(in); return 1; }
    unsigned accumulator = 0, bits = 0;
    int c, failed = 0;
    while ((c = fgetc(in)) != EOF) {
        if (c == '=') break;
        if (c == '\n' || c == '\r') continue;
        const char *found = strchr(alphabet, c);
        if (!found || c == 0) { failed = 1; break; }
        accumulator = (accumulator << 6) | (unsigned)(found - alphabet);
        bits += 6;
        if (bits >= 8) { bits -= 8; if (fputc((accumulator >> bits) & 255, out) == EOF) failed = 1; }
    }
    if (ferror(in)) failed = 1;
    fclose(in);
    if (fclose(out)) failed = 1;
    if (failed) { remove(temporary); return 1; }
    gzFile compressed = gzopen(temporary, "rb");
    if (!compressed) { remove(temporary); return 1; }
    out = fopen(output, "wb");
    if (!out) { gzclose(compressed); remove(temporary); return 1; }
    unsigned char buffer[4096];
    int length;
    while ((length = gzread(compressed, buffer, sizeof(buffer))) > 0)
        if (fwrite(buffer, 1, (size_t)length, out) != (size_t)length) { failed = 1; break; }
    if (length < 0) failed = 1;
    if (gzclose(compressed) != Z_OK) failed = 1;
    if (fclose(out)) failed = 1;
    remove(temporary);
    return failed;
}

int main(int argc, char **argv)
{
    if (argc == 3 && !strcmp(argv[1], "encode")) return encode(argv[2], 0, 2147483647L);
    if (argc == 5 && !strcmp(argv[1], "encode")) return encode(argv[2], atol(argv[3]), atol(argv[4]));
    if (argc == 4 && !strcmp(argv[1], "pack")) return pack(argv[2], argv[3]);
    if (argc == 4 && !strcmp(argv[1], "unpack")) return unpack(argv[2], argv[3]);
    fprintf(stderr, "Usage: uart_file encode FILE [OFFSET LENGTH] | pack INPUT GZIP | unpack BASE64_GZIP OUTPUT\n");
    return 2;
}

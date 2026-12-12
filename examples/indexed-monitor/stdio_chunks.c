#include <moonbit.h>
#include <stdio.h>

/* Borrow only for the duration of this call. Keep wire encoding in MoonBit. */
MOONBIT_FFI_EXPORT
int32_t mf_write_chunk(moonbit_bytes_t bytes) {
    size_t n = Moonbit_array_length(bytes);
    return fwrite(bytes, 1, n, stdout) == n;
}

MOONBIT_FFI_EXPORT
int32_t mf_read_chunk(moonbit_bytes_t bytes) {
    size_t n = fread(bytes, 1, Moonbit_array_length(bytes), stdin);
    return ferror(stdin) ? -1 : (int32_t)n;
}

MOONBIT_FFI_EXPORT
int32_t mf_finish_output(void) {
    return putchar('\n') != EOF && fflush(stdout) == 0;
}

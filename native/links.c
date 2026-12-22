#include <moonbit.h>

/* The file is already open. Query that handle rather than reopening a path.
 * Fd has the OS handle ABI. No ownership is transferred across this call. */
#ifdef _WIN32
#include <windows.h>
MOONBIT_FFI_EXPORT
int32_t mf_single_link(HANDLE handle) {
    BY_HANDLE_FILE_INFORMATION info;
    return GetFileInformationByHandle(handle, &info)
        && (info.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT) == 0
        && info.nNumberOfLinks == 1;
}
#else
#include <sys/stat.h>
MOONBIT_FFI_EXPORT
int32_t mf_single_link(int fd) {
    struct stat info;
    return fstat(fd, &info) == 0 && S_ISREG(info.st_mode) && info.st_nlink == 1;
}
#endif

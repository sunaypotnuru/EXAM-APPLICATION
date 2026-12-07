/**
 * Offline C & C++ IntelliSense Data (100% Separated):
 * - C Standard Library Headers, Functions, Types, Macros, Keywords, Snippets
 * - C++ Standard Library Headers (38+), Container-Specific Members, std:: Namespace, Keywords, Snippets
 * - Signature & Header Lookup Maps for SignatureHelp, Hover, and Diagnostics
 */

// =============================================================================
// C STANDARD LIBRARY (Zero C++ STL contamination)
// =============================================================================
export const C_HEADERS = [
  { name: 'stdio.h', doc: 'Standard Input/Output functions (printf, scanf, fopen, FILE)' },
  { name: 'stdlib.h', doc: 'General utilities (malloc, calloc, realloc, free, atoi, qsort, rand, exit)' },
  { name: 'string.h', doc: 'String and memory manipulation (strlen, strcpy, strcmp, memcpy, memset)' },
  { name: 'math.h', doc: 'Mathematical functions (sqrt, pow, sin, cos, log, floor, ceil, fabs)' },
  { name: 'ctype.h', doc: 'Character classification and conversion (isalpha, isdigit, tolower, toupper)' },
  { name: 'stdbool.h', doc: 'Boolean type and values (bool, true, false)' },
  { name: 'stdint.h', doc: 'Fixed-width integer types (int32_t, int64_t, uint8_t, uint64_t)' },
  { name: 'limits.h', doc: 'Sizes of integral types (INT_MAX, INT_MIN, LLONG_MAX, CHAR_BIT)' },
  { name: 'float.h', doc: 'Characteristics of floating-point types (FLT_MAX, DBL_MAX, DBL_EPSILON)' },
  { name: 'time.h', doc: 'Date and time utilities (time, clock, difftime, localtime, strftime)' },
  { name: 'errno.h', doc: 'Macros reporting error conditions (errno, EINVAL, ENOMEM)' },
  { name: 'assert.h', doc: 'Diagnostics assertion macro (assert)' },
  { name: 'stddef.h', doc: 'Common macro definitions and types (NULL, size_t, ptrdiff_t, offsetof)' },
  { name: 'stdarg.h', doc: 'Variable arguments handling (va_list, va_start, va_arg, va_end)' },
  { name: 'signal.h', doc: 'Signal handling (signal, raise, SIGINT, SIGTERM)' },
  { name: 'unistd.h', doc: 'POSIX operating system API (read, write, close, fork, sleep, usleep)' },
  { name: 'fcntl.h', doc: 'File control options (open, O_RDONLY, O_WRONLY, O_CREAT)' },
  { name: 'pthread.h', doc: 'POSIX threads (pthread_create, pthread_join, pthread_mutex_lock)' }
];

export const C_FUNCTIONS = [
  // <stdio.h>
  { label: 'printf', header: 'stdio.h', kind: 'Function', signature: 'int printf(const char *format, ...)', doc: 'Write formatted output to stdout.' },
  { label: 'fprintf', header: 'stdio.h', kind: 'Function', signature: 'int fprintf(FILE *stream, const char *format, ...)', doc: 'Write formatted output to a FILE stream.' },
  { label: 'sprintf', header: 'stdio.h', kind: 'Function', signature: 'int sprintf(char *str, const char *format, ...)', doc: 'Write formatted output to string buffer.' },
  { label: 'snprintf', header: 'stdio.h', kind: 'Function', signature: 'int snprintf(char *str, size_t size, const char *format, ...)', doc: 'Safely write formatted output of at most size bytes to str.' },
  { label: 'scanf', header: 'stdio.h', kind: 'Function', signature: 'int scanf(const char *format, ...)', doc: 'Read formatted input from stdin.' },
  { label: 'fscanf', header: 'stdio.h', kind: 'Function', signature: 'int fscanf(FILE *stream, const char *format, ...)', doc: 'Read formatted input from FILE stream.' },
  { label: 'sscanf', header: 'stdio.h', kind: 'Function', signature: 'int sscanf(const char *str, const char *format, ...)', doc: 'Read formatted input from a string.' },
  { label: 'fgets', header: 'stdio.h', kind: 'Function', signature: 'char *fgets(char *s, int size, FILE *stream)', doc: 'Safely read a line from stream into s.' },
  { label: 'fputs', header: 'stdio.h', kind: 'Function', signature: 'int fputs(const char *s, FILE *stream)', doc: 'Write string s to stream without trailing newline.' },
  { label: 'puts', header: 'stdio.h', kind: 'Function', signature: 'int puts(const char *s)', doc: 'Write string s and trailing newline to stdout.' },
  { label: 'getchar', header: 'stdio.h', kind: 'Function', signature: 'int getchar(void)', doc: 'Read next character from stdin.' },
  { label: 'putchar', header: 'stdio.h', kind: 'Function', signature: 'int putchar(int c)', doc: 'Write character c to stdout.' },
  { label: 'fopen', header: 'stdio.h', kind: 'Function', signature: 'FILE *fopen(const char *pathname, const char *mode)', doc: 'Open a file and return a FILE stream pointer.' },
  { label: 'fclose', header: 'stdio.h', kind: 'Function', signature: 'int fclose(FILE *stream)', doc: 'Flush and close a FILE stream.' },
  { label: 'fread', header: 'stdio.h', kind: 'Function', signature: 'size_t fread(void *ptr, size_t size, size_t nmemb, FILE *stream)', doc: 'Read binary data from stream.' },
  { label: 'fwrite', header: 'stdio.h', kind: 'Function', signature: 'size_t fwrite(const void *ptr, size_t size, size_t nmemb, FILE *stream)', doc: 'Write binary data to stream.' },
  { label: 'fseek', header: 'stdio.h', kind: 'Function', signature: 'int fseek(FILE *stream, long offset, int whence)', doc: 'Reposition stream file position indicator.' },
  { label: 'ftell', header: 'stdio.h', kind: 'Function', signature: 'long ftell(FILE *stream)', doc: 'Obtain current value of file position indicator.' },
  { label: 'feof', header: 'stdio.h', kind: 'Function', signature: 'int feof(FILE *stream)', doc: 'Test end-of-file indicator on stream.' },
  { label: 'fflush', header: 'stdio.h', kind: 'Function', signature: 'int fflush(FILE *stream)', doc: 'Flush a stream.' },
  { label: 'perror', header: 'stdio.h', kind: 'Function', signature: 'void perror(const char *s)', doc: 'Print system error message to stderr.' },
  // <stdlib.h>
  { label: 'malloc', header: 'stdlib.h', kind: 'Function', signature: 'void *malloc(size_t size)', doc: 'Allocate size bytes of uninitialized dynamic memory.' },
  { label: 'calloc', header: 'stdlib.h', kind: 'Function', signature: 'void *calloc(size_t nmemb, size_t size)', doc: 'Allocate zero-initialized memory for an array of nmemb elements.' },
  { label: 'realloc', header: 'stdlib.h', kind: 'Function', signature: 'void *realloc(void *ptr, size_t size)', doc: 'Resize previously allocated memory block.' },
  { label: 'free', header: 'stdlib.h', kind: 'Function', signature: 'void free(void *ptr)', doc: 'Deallocate dynamic memory block.' },
  { label: 'atoi', header: 'stdlib.h', kind: 'Function', signature: 'int atoi(const char *nptr)', doc: 'Convert string to int.' },
  { label: 'atol', header: 'stdlib.h', kind: 'Function', signature: 'long atol(const char *nptr)', doc: 'Convert string to long.' },
  { label: 'atof', header: 'stdlib.h', kind: 'Function', signature: 'double atof(const char *nptr)', doc: 'Convert string to double.' },
  { label: 'strtol', header: 'stdlib.h', kind: 'Function', signature: 'long strtol(const char *nptr, char **endptr, int base)', doc: 'Convert string to long integer with base and error checking.' },
  { label: 'strtod', header: 'stdlib.h', kind: 'Function', signature: 'double strtod(const char *nptr, char **endptr)', doc: 'Convert string to double.' },
  { label: 'qsort', header: 'stdlib.h', kind: 'Function', signature: 'void qsort(void *base, size_t nmemb, size_t size, int (*compar)(const void *, const void *))', doc: 'Sort an array using Quicksort.' },
  { label: 'bsearch', header: 'stdlib.h', kind: 'Function', signature: 'void *bsearch(const void *key, const void *base, size_t nmemb, size_t size, int (*compar)(const void *, const void *))', doc: 'Binary search of a sorted array.' },
  { label: 'abs', header: 'stdlib.h', kind: 'Function', signature: 'int abs(int j)', doc: 'Compute absolute value of integer.' },
  { label: 'rand', header: 'stdlib.h', kind: 'Function', signature: 'int rand(void)', doc: 'Generate pseudo-random integer in [0, RAND_MAX].' },
  { label: 'srand', header: 'stdlib.h', kind: 'Function', signature: 'void srand(unsigned int seed)', doc: 'Seed the pseudo-random number generator.' },
  { label: 'exit', header: 'stdlib.h', kind: 'Function', signature: 'void exit(int status)', doc: 'Terminate the calling process normally.' },
  // <string.h>
  { label: 'strlen', header: 'string.h', kind: 'Function', signature: 'size_t strlen(const char *s)', doc: 'Calculate the length of a string (excluding null byte).' },
  { label: 'strcpy', header: 'string.h', kind: 'Function', signature: 'char *strcpy(char *dest, const char *src)', doc: 'Copy string src to dest.' },
  { label: 'strncpy', header: 'string.h', kind: 'Function', signature: 'char *strncpy(char *dest, const char *src, size_t n)', doc: 'Copy up to n bytes of string src to dest.' },
  { label: 'strcat', header: 'string.h', kind: 'Function', signature: 'char *strcat(char *dest, const char *src)', doc: 'Concatenate two strings.' },
  { label: 'strncat', header: 'string.h', kind: 'Function', signature: 'char *strncat(char *dest, const char *src, size_t n)', doc: 'Concatenate at most n bytes from src to dest.' },
  { label: 'strcmp', header: 'string.h', kind: 'Function', signature: 'int strcmp(const char *s1, const char *s2)', doc: 'Compare two strings lexicographically.' },
  { label: 'strncmp', header: 'string.h', kind: 'Function', signature: 'int strncmp(const char *s1, const char *s2, size_t n)', doc: 'Compare at most n bytes of two strings.' },
  { label: 'strchr', header: 'string.h', kind: 'Function', signature: 'char *strchr(const char *s, int c)', doc: 'Locate first occurrence of character c in string s.' },
  { label: 'strrchr', header: 'string.h', kind: 'Function', signature: 'char *strrchr(const char *s, int c)', doc: 'Locate last occurrence of character c in string s.' },
  { label: 'strstr', header: 'string.h', kind: 'Function', signature: 'char *strstr(const char *haystack, const char *needle)', doc: 'Locate substring needle in haystack.' },
  { label: 'strtok', header: 'string.h', kind: 'Function', signature: 'char *strtok(char *str, const char *delim)', doc: 'Extract tokens from strings.' },
  { label: 'memcpy', header: 'string.h', kind: 'Function', signature: 'void *memcpy(void *dest, const void *src, size_t n)', doc: 'Copy n bytes from memory area src to dest (non-overlapping).' },
  { label: 'memmove', header: 'string.h', kind: 'Function', signature: 'void *memmove(void *dest, const void *src, size_t n)', doc: 'Copy n bytes from src to dest (handles overlapping memory).' },
  { label: 'memset', header: 'string.h', kind: 'Function', signature: 'void *memset(void *s, int c, size_t n)', doc: 'Fill memory with a constant byte.' },
  { label: 'memcmp', header: 'string.h', kind: 'Function', signature: 'int memcmp(const void *s1, const void *s2, size_t n)', doc: 'Compare memory areas.' },
  // <math.h>
  { label: 'sqrt', header: 'math.h', kind: 'Function', signature: 'double sqrt(double x)', doc: 'Non-negative square root of x.' },
  { label: 'cbrt', header: 'math.h', kind: 'Function', signature: 'double cbrt(double x)', doc: 'Cube root of x.' },
  { label: 'pow', header: 'math.h', kind: 'Function', signature: 'double pow(double x, double y)', doc: 'Return x raised to the power y.' },
  { label: 'exp', header: 'math.h', kind: 'Function', signature: 'double exp(double x)', doc: 'Base-e exponential function.' },
  { label: 'log', header: 'math.h', kind: 'Function', signature: 'double log(double x)', doc: 'Natural logarithm of x.' },
  { label: 'log10', header: 'math.h', kind: 'Function', signature: 'double log10(double x)', doc: 'Base-10 logarithm of x.' },
  { label: 'log2', header: 'math.h', kind: 'Function', signature: 'double log2(double x)', doc: 'Base-2 logarithm of x.' },
  { label: 'sin', header: 'math.h', kind: 'Function', signature: 'double sin(double x)', doc: 'Sine of x (radians).' },
  { label: 'cos', header: 'math.h', kind: 'Function', signature: 'double cos(double x)', doc: 'Cosine of x (radians).' },
  { label: 'tan', header: 'math.h', kind: 'Function', signature: 'double tan(double x)', doc: 'Tangent of x (radians).' },
  { label: 'atan2', header: 'math.h', kind: 'Function', signature: 'double atan2(double y, double x)', doc: 'Arc tangent of y/x.' },
  { label: 'floor', header: 'math.h', kind: 'Function', signature: 'double floor(double x)', doc: 'Largest integral value not greater than x.' },
  { label: 'ceil', header: 'math.h', kind: 'Function', signature: 'double ceil(double x)', doc: 'Smallest integral value not less than x.' },
  { label: 'round', header: 'math.h', kind: 'Function', signature: 'double round(double x)', doc: 'Round to nearest integer, away from zero.' },
  { label: 'fabs', header: 'math.h', kind: 'Function', signature: 'double fabs(double x)', doc: 'Absolute value of floating-point number.' },
  { label: 'fmod', header: 'math.h', kind: 'Function', signature: 'double fmod(double x, double y)', doc: 'Floating-point remainder function.' },
  // <ctype.h>
  { label: 'isalpha', header: 'ctype.h', kind: 'Function', signature: 'int isalpha(int c)', doc: 'Check if character is alphabetic.' },
  { label: 'isdigit', header: 'ctype.h', kind: 'Function', signature: 'int isdigit(int c)', doc: 'Check if character is a decimal digit.' },
  { label: 'isalnum', header: 'ctype.h', kind: 'Function', signature: 'int isalnum(int c)', doc: 'Check if character is alphanumeric.' },
  { label: 'isspace', header: 'ctype.h', kind: 'Function', signature: 'int isspace(int c)', doc: 'Check if character is whitespace.' },
  { label: 'isupper', header: 'ctype.h', kind: 'Function', signature: 'int isupper(int c)', doc: 'Check if character is uppercase.' },
  { label: 'islower', header: 'ctype.h', kind: 'Function', signature: 'int islower(int c)', doc: 'Check if character is lowercase.' },
  { label: 'toupper', header: 'ctype.h', kind: 'Function', signature: 'int toupper(int c)', doc: 'Convert character to uppercase.' },
  { label: 'tolower', header: 'ctype.h', kind: 'Function', signature: 'int tolower(int c)', doc: 'Convert character to lowercase.' },
  // <time.h>, <assert.h>, <unistd.h>, <pthread.h>
  { label: 'time', header: 'time.h', kind: 'Function', signature: 'time_t time(time_t *tloc)', doc: 'Get time in seconds since Epoch.' },
  { label: 'clock', header: 'time.h', kind: 'Function', signature: 'clock_t clock(void)', doc: 'Determine processor time used.' },
  { label: 'difftime', header: 'time.h', kind: 'Function', signature: 'double difftime(time_t time1, time_t time0)', doc: 'Calculate time difference in seconds.' },
  { label: 'assert', header: 'assert.h', kind: 'Function', signature: 'void assert(scalar expression)', doc: 'Abort program if expression is false.' },
  { label: 'sleep', header: 'unistd.h', kind: 'Function', signature: 'unsigned int sleep(unsigned int seconds)', doc: 'Sleep for a specified number of seconds.' },
  { label: 'fork', header: 'unistd.h', kind: 'Function', signature: 'pid_t fork(void)', doc: 'Create a child process.' },
  { label: 'pthread_create', header: 'pthread.h', kind: 'Function', signature: 'int pthread_create(pthread_t *thread, const pthread_attr_t *attr, void *(*start_routine)(void *), void *arg)', doc: 'Start a new POSIX thread.' },
  { label: 'pthread_join', header: 'pthread.h', kind: 'Function', signature: 'int pthread_join(pthread_t thread, void **retval)', doc: 'Wait for thread termination.' }
];

export const C_TYPES_AND_MACROS = [
  { label: 'FILE', kind: 'Struct', doc: 'Object type identifying a stream (stdio.h).' },
  { label: 'NULL', kind: 'Constant', doc: 'Null pointer constant (stddef.h / stdio.h).' },
  { label: 'EOF', kind: 'Constant', doc: 'End-of-file negative integer constant (stdio.h).' },
  { label: 'size_t', kind: 'Type', doc: 'Unsigned integer type of the result of sizeof.' },
  { label: 'ssize_t', kind: 'Type', doc: 'Signed size type for POSIX I/O functions.' },
  { label: 'ptrdiff_t', kind: 'Type', doc: 'Signed integer type of the result of subtracting two pointers.' },
  { label: 'int8_t', kind: 'Type', doc: 'Signed 8-bit integer (stdint.h).' },
  { label: 'int16_t', kind: 'Type', doc: 'Signed 16-bit integer (stdint.h).' },
  { label: 'int32_t', kind: 'Type', doc: 'Signed 32-bit integer (stdint.h).' },
  { label: 'int64_t', kind: 'Type', doc: 'Signed 64-bit integer (stdint.h).' },
  { label: 'uint8_t', kind: 'Type', doc: 'Unsigned 8-bit integer (stdint.h).' },
  { label: 'uint16_t', kind: 'Type', doc: 'Unsigned 16-bit integer (stdint.h).' },
  { label: 'uint32_t', kind: 'Type', doc: 'Unsigned 32-bit integer (stdint.h).' },
  { label: 'uint64_t', kind: 'Type', doc: 'Unsigned 64-bit integer (stdint.h).' },
  { label: 'bool', kind: 'Type', doc: 'Boolean type (stdbool.h).' },
  { label: 'true', kind: 'Constant', doc: 'Boolean true (stdbool.h).' },
  { label: 'false', kind: 'Constant', doc: 'Boolean false (stdbool.h).' },
  { label: 'INT_MAX', kind: 'Constant', doc: 'Maximum value for an object of type int (limits.h).' },
  { label: 'INT_MIN', kind: 'Constant', doc: 'Minimum value for an object of type int (limits.h).' },
  { label: 'LLONG_MAX', kind: 'Constant', doc: 'Maximum value for long long int (limits.h).' },
  { label: 'LLONG_MIN', kind: 'Constant', doc: 'Minimum value for long long int (limits.h).' },
  { label: 'UINT_MAX', kind: 'Constant', doc: 'Maximum value for unsigned int (limits.h).' },
  { label: 'FLT_MAX', kind: 'Constant', doc: 'Maximum finite representable float (float.h).' },
  { label: 'DBL_MAX', kind: 'Constant', doc: 'Maximum finite representable double (float.h).' },
  { label: 'RAND_MAX', kind: 'Constant', doc: 'Maximum value returned by rand() (stdlib.h).' },
  { label: 'EXIT_SUCCESS', kind: 'Constant', doc: 'Successful termination status (0) (stdlib.h).' },
  { label: 'EXIT_FAILURE', kind: 'Constant', doc: 'Unsuccessful termination status (1) (stdlib.h).' },
  { label: 'SEEK_SET', kind: 'Constant', doc: 'Seek from beginning of file.' },
  { label: 'SEEK_CUR', kind: 'Constant', doc: 'Seek from current position.' },
  { label: 'SEEK_END', kind: 'Constant', doc: 'Seek from end of file.' },
  { label: 'stdin', kind: 'Variable', doc: 'Standard input stream.' },
  { label: 'stdout', kind: 'Variable', doc: 'Standard output stream.' },
  { label: 'stderr', kind: 'Variable', doc: 'Standard error stream.' },
  { label: 'errno', kind: 'Variable', doc: 'Last error number (errno.h).' }
];

export const C_KEYWORDS = [
  'auto', 'break', 'case', 'char', 'const', 'continue', 'default', 'do',
  'double', 'else', 'enum', 'extern', 'float', 'for', 'goto', 'if', 'inline',
  'int', 'long', 'register', 'restrict', 'return', 'short', 'signed', 'sizeof',
  'static', 'struct', 'switch', 'typedef', 'union', 'unsigned', 'void',
  'volatile', 'while'
];

export const C_SNIPPETS = [];

// =============================================================================
// C++ STANDARD LIBRARY
// =============================================================================
export const CPP_HEADERS = [
  'iostream', 'vector', 'string', 'algorithm', 'map', 'unordered_map',
  'set', 'unordered_set', 'queue', 'stack', 'deque', 'list', 'array',
  'tuple', 'utility', 'memory', 'functional', 'numeric', 'cmath', 'iomanip',
  'sstream', 'fstream', 'bitset', 'climits', 'cctype', 'cstdint', 'cstring',
  'cstdlib', 'cstdio', 'cassert', 'chrono', 'thread', 'mutex', 'random',
  'optional', 'variant', 'string_view', 'iterator', 'stdexcept'
];

export const CPP_CONTAINER_MEMBERS = {
  vector: [
    { label: 'push_back', kind: 'Method', signature: 'void push_back(const T& value)', doc: 'Appends the given element value to the end of the vector.' },
    { label: 'emplace_back', kind: 'Method', signature: 'reference emplace_back(Args&&... args)', doc: 'Constructs element in-place at the end.' },
    { label: 'pop_back', kind: 'Method', doc: 'Removes the last element of the container.' },
    { label: 'size', kind: 'Method', doc: 'Returns the number of elements in the container.' },
    { label: 'empty', kind: 'Method', doc: 'Checks whether the container has no elements.' },
    { label: 'clear', kind: 'Method', doc: 'Erases all elements from the container.' },
    { label: 'resize', kind: 'Method', doc: 'Resizes the container to contain count elements.' },
    { label: 'assign', kind: 'Method', doc: 'Replaces the contents with count copies of value.' },
    { label: 'begin', kind: 'Method', doc: 'Returns an iterator to the first element.' },
    { label: 'end', kind: 'Method', doc: 'Returns an iterator to the element following the last element.' },
    { label: 'rbegin', kind: 'Method', doc: 'Returns a reverse iterator to the first element of the reversed vector.' },
    { label: 'rend', kind: 'Method', doc: 'Returns a reverse iterator to the element following the last element of the reversed vector.' },
    { label: 'front', kind: 'Method', doc: 'Returns a reference to the first element.' },
    { label: 'back', kind: 'Method', doc: 'Returns a reference to the last element.' },
    { label: 'at', kind: 'Method', doc: 'Returns a reference to element at pos with bounds checking.' },
    { label: 'insert', kind: 'Method', doc: 'Inserts elements at the specified location.' },
    { label: 'erase', kind: 'Method', doc: 'Erases the specified elements from the container.' },
    { label: 'reserve', kind: 'Method', doc: 'Increase the capacity of the vector.' },
    { label: 'capacity', kind: 'Method', doc: 'Returns the number of elements that can be held in currently allocated storage.' },
    { label: 'shrink_to_fit', kind: 'Method', doc: 'Requests the removal of unused capacity.' },
    { label: 'data', kind: 'Method', doc: 'Direct access to the underlying contiguous storage.' }
  ],
  string: [
    { label: 'length', kind: 'Method', doc: 'Returns the number of CharT elements in the string.' },
    { label: 'size', kind: 'Method', doc: 'Returns the number of CharT elements in the string.' },
    { label: 'substr', kind: 'Method', signature: 'string substr(size_t pos = 0, size_t count = npos) const', doc: 'Returns a substring [pos, pos+count).' },
    { label: 'find', kind: 'Method', signature: 'size_t find(const string& str, size_t pos = 0) const', doc: 'Finds the first occurrence of the given substring.' },
    { label: 'rfind', kind: 'Method', doc: 'Finds the last occurrence of the given substring.' },
    { label: 'find_first_of', kind: 'Method', doc: 'Finds the first character equal to any of the characters in the given sequence.' },
    { label: 'c_str', kind: 'Method', doc: 'Returns a pointer to a null-terminated character array.' },
    { label: 'data', kind: 'Method', doc: 'Returns a pointer to the first character of a string.' },
    { label: 'empty', kind: 'Method', doc: 'Checks whether the string is empty.' },
    { label: 'clear', kind: 'Method', doc: 'Removes all characters from the string.' },
    { label: 'append', kind: 'Method', doc: 'Appends additional characters to the string.' },
    { label: 'push_back', kind: 'Method', doc: 'Appends the given character to the end of the string.' },
    { label: 'pop_back', kind: 'Method', doc: 'Removes the last character from the string.' },
    { label: 'replace', kind: 'Method', doc: 'Replaces the part of the string indicated by [pos, pos+count).' },
    { label: 'erase', kind: 'Method', doc: 'Removes specified characters from the string.' },
    { label: 'insert', kind: 'Method', doc: 'Inserts characters into the string.' },
    { label: 'compare', kind: 'Method', doc: 'Compares two character sequences.' },
    { label: 'starts_with', kind: 'Method', doc: 'Checks if the string begins with the given prefix (C++20).' },
    { label: 'ends_with', kind: 'Method', doc: 'Checks if the string ends with the given suffix (C++20).' },
    { label: 'begin', kind: 'Method', doc: 'Returns an iterator to the beginning.' },
    { label: 'end', kind: 'Method', doc: 'Returns an iterator to the end.' }
  ],
  map: [
    { label: 'insert', kind: 'Method', doc: 'Inserts element(s) into the container.' },
    { label: 'emplace', kind: 'Method', doc: 'Inserts a new element constructed in-place.' },
    { label: 'try_emplace', kind: 'Method', doc: 'Inserts in-place if the key does not exist.' },
    { label: 'find', kind: 'Method', doc: 'Finds an element with specific key (returns iterator).' },
    { label: 'count', kind: 'Method', doc: 'Returns the number of elements matching specific key (0 or 1).' },
    { label: 'contains', kind: 'Method', doc: 'Checks if the container contains element with specific key (C++20).' },
    { label: 'erase', kind: 'Method', doc: 'Removes specified elements from the container.' },
    { label: 'clear', kind: 'Method', doc: 'Erases all elements from the container.' },
    { label: 'size', kind: 'Method', doc: 'Returns the number of elements.' },
    { label: 'empty', kind: 'Method', doc: 'Checks whether the container is empty.' },
    { label: 'at', kind: 'Method', doc: 'Access specified element with bounds checking.' },
    { label: 'begin', kind: 'Method', doc: 'Returns an iterator to the beginning.' },
    { label: 'end', kind: 'Method', doc: 'Returns an iterator to the end.' },
    { label: 'lower_bound', kind: 'Method', doc: 'Returns an iterator to the first element not less than the given key.' },
    { label: 'upper_bound', kind: 'Method', doc: 'Returns an iterator to the first element greater than the given key.' }
  ],
  unordered_map: [
    { label: 'insert', kind: 'Method', doc: 'Inserts element(s) into the hash map.' },
    { label: 'emplace', kind: 'Method', doc: 'Inserts element constructed in-place.' },
    { label: 'try_emplace', kind: 'Method', doc: 'Inserts in-place if key does not exist.' },
    { label: 'find', kind: 'Method', doc: 'Finds an element with specific key in O(1) average.' },
    { label: 'count', kind: 'Method', doc: 'Returns 1 if key exists, 0 otherwise.' },
    { label: 'contains', kind: 'Method', doc: 'Checks if key exists (C++20).' },
    { label: 'erase', kind: 'Method', doc: 'Removes element with key.' },
    { label: 'clear', kind: 'Method', doc: 'Erases all elements.' },
    { label: 'size', kind: 'Method', doc: 'Returns number of elements.' },
    { label: 'empty', kind: 'Method', doc: 'Checks whether container is empty.' },
    { label: 'at', kind: 'Method', doc: 'Access specified element with bounds checking.' },
    { label: 'begin', kind: 'Method', doc: 'Returns an iterator to the beginning.' },
    { label: 'end', kind: 'Method', doc: 'Returns an iterator to the end.' },
    { label: 'reserve', kind: 'Method', doc: 'Reserves space for at least count elements.' },
    { label: 'bucket_count', kind: 'Method', doc: 'Returns the number of buckets.' }
  ],
  set: [
    { label: 'insert', kind: 'Method', doc: 'Inserts element into the set.' },
    { label: 'emplace', kind: 'Method', doc: 'Constructs element in-place.' },
    { label: 'find', kind: 'Method', doc: 'Finds element with specific key.' },
    { label: 'count', kind: 'Method', doc: 'Returns number of elements matching specific key.' },
    { label: 'contains', kind: 'Method', doc: 'Checks if element exists (C++20).' },
    { label: 'erase', kind: 'Method', doc: 'Erases element from set.' },
    { label: 'clear', kind: 'Method', doc: 'Erases all elements.' },
    { label: 'size', kind: 'Method', doc: 'Returns number of elements.' },
    { label: 'empty', kind: 'Method', doc: 'Checks whether set is empty.' },
    { label: 'begin', kind: 'Method', doc: 'Returns iterator to beginning.' },
    { label: 'end', kind: 'Method', doc: 'Returns iterator to end.' },
    { label: 'lower_bound', kind: 'Method', doc: 'Returns iterator to first element >= key.' },
    { label: 'upper_bound', kind: 'Method', doc: 'Returns iterator to first element > key.' },
    { label: 'extract', kind: 'Method', doc: 'Extracts a node from the container.' }
  ],
  queue: [
    { label: 'push', kind: 'Method', doc: 'Inserts element at the back of the queue.' },
    { label: 'emplace', kind: 'Method', doc: 'Constructs element in-place at the back.' },
    { label: 'pop', kind: 'Method', doc: 'Removes the front element.' },
    { label: 'front', kind: 'Method', doc: 'Access the first element.' },
    { label: 'back', kind: 'Method', doc: 'Access the last element.' },
    { label: 'size', kind: 'Method', doc: 'Returns the number of elements.' },
    { label: 'empty', kind: 'Method', doc: 'Checks whether the underlying container is empty.' }
  ],
  priority_queue: [
    { label: 'push', kind: 'Method', doc: 'Inserts element and sorts the underlying heap.' },
    { label: 'emplace', kind: 'Method', doc: 'Constructs element in-place and sorts heap.' },
    { label: 'pop', kind: 'Method', doc: 'Removes the top element.' },
    { label: 'top', kind: 'Method', doc: 'Accesses the top element (largest by default).' },
    { label: 'size', kind: 'Method', doc: 'Returns the number of elements.' },
    { label: 'empty', kind: 'Method', doc: 'Checks whether the underlying container is empty.' }
  ],
  stack: [
    { label: 'push', kind: 'Method', doc: 'Inserts element at the top of the stack.' },
    { label: 'emplace', kind: 'Method', doc: 'Constructs element in-place at the top.' },
    { label: 'pop', kind: 'Method', doc: 'Removes the top element.' },
    { label: 'top', kind: 'Method', doc: 'Accesses the top element.' },
    { label: 'size', kind: 'Method', doc: 'Returns the number of elements.' },
    { label: 'empty', kind: 'Method', doc: 'Checks whether the underlying container is empty.' }
  ],
  deque: [
    { label: 'push_back', kind: 'Method', doc: 'Adds an element to the end.' },
    { label: 'push_front', kind: 'Method', doc: 'Inserts an element to the beginning.' },
    { label: 'pop_back', kind: 'Method', doc: 'Removes the last element.' },
    { label: 'pop_front', kind: 'Method', doc: 'Removes the first element.' },
    { label: 'front', kind: 'Method', doc: 'Access the first element.' },
    { label: 'back', kind: 'Method', doc: 'Access the last element.' },
    { label: 'at', kind: 'Method', doc: 'Access specified element with bounds checking.' },
    { label: 'size', kind: 'Method', doc: 'Returns the number of elements.' },
    { label: 'empty', kind: 'Method', doc: 'Checks whether the container is empty.' },
    { label: 'clear', kind: 'Method', doc: 'Erases all elements.' },
    { label: 'begin', kind: 'Method', doc: 'Returns iterator to beginning.' },
    { label: 'end', kind: 'Method', doc: 'Returns iterator to end.' }
  ],
  pair: [
    { label: 'first', kind: 'Field', doc: 'First element of the pair.' },
    { label: 'second', kind: 'Field', doc: 'Second element of the pair.' }
  ],
  smart_ptr: [
    { label: 'get', kind: 'Method', doc: 'Returns a pointer to the managed object.' },
    { label: 'reset', kind: 'Method', doc: 'Replaces the managed object.' },
    { label: 'release', kind: 'Method', doc: 'Releases ownership of the managed object.' },
    { label: 'swap', kind: 'Method', doc: 'Swaps the managed objects.' }
  ],
  stream: [
    { label: 'str', kind: 'Method', doc: 'Gets or sets the contents of underlying string device.' },
    { label: 'open', kind: 'Method', doc: 'Opens a file and associates it with the stream.' },
    { label: 'close', kind: 'Method', doc: 'Closes the associated file.' },
    { label: 'is_open', kind: 'Method', doc: 'Checks if the stream has an associated file.' },
    { label: 'eof', kind: 'Method', doc: 'Checks if end-of-file has been reached.' },
    { label: 'good', kind: 'Method', doc: 'Checks if no error has occurred.' },
    { label: 'fail', kind: 'Method', doc: 'Checks if an error has occurred.' },
    { label: 'getline', kind: 'Method', doc: 'Extracts characters until delimiter.' },
    { label: 'clear', kind: 'Method', doc: 'Modifies state flags (resets error flags).' }
  ],
  bitset: [
    { label: 'count', kind: 'Method', doc: 'Returns the number of bits set to true.' },
    { label: 'size', kind: 'Method', doc: 'Returns the number of bits.' },
    { label: 'test', kind: 'Method', doc: 'Accesses specific bit.' },
    { label: 'set', kind: 'Method', doc: 'Sets bits to true.' },
    { label: 'reset', kind: 'Method', doc: 'Sets bits to false.' },
    { label: 'flip', kind: 'Method', doc: 'Toggles the values of bits.' },
    { label: 'any', kind: 'Method', doc: 'Checks if any bit is set to true.' },
    { label: 'none', kind: 'Method', doc: 'Checks if none of the bits are set to true.' },
    { label: 'to_ulong', kind: 'Method', doc: 'Converts the contents to unsigned long.' },
    { label: 'to_string', kind: 'Method', doc: 'Converts the contents to a string.' }
  ],
  optional: [
    { label: 'has_value', kind: 'Method', doc: 'Checks whether *this contains a value.' },
    { label: 'value', kind: 'Method', doc: 'Returns the contained value.' },
    { label: 'value_or', kind: 'Method', doc: 'Returns the contained value if available, another value otherwise.' },
    { label: 'reset', kind: 'Method', doc: 'Destroys any contained value.' }
  ],
  array: [
    { label: 'size', kind: 'Method', doc: 'Returns the number of elements.' },
    { label: 'empty', kind: 'Method', doc: 'Checks whether the container is empty.' },
    { label: 'fill', kind: 'Method', doc: 'Fill the container with specified value.' },
    { label: 'front', kind: 'Method', doc: 'Access the first element.' },
    { label: 'back', kind: 'Method', doc: 'Access the last element.' },
    { label: 'at', kind: 'Method', doc: 'Access element with bounds checking.' },
    { label: 'begin', kind: 'Method', doc: 'Returns iterator to beginning.' },
    { label: 'end', kind: 'Method', doc: 'Returns iterator to end.' },
    { label: 'data', kind: 'Method', doc: 'Direct access to underlying array.' }
  ]
};

CPP_CONTAINER_MEMBERS.string_view = CPP_CONTAINER_MEMBERS.string;
CPP_CONTAINER_MEMBERS.unordered_set = CPP_CONTAINER_MEMBERS.set;
CPP_CONTAINER_MEMBERS.multiset = CPP_CONTAINER_MEMBERS.set;
CPP_CONTAINER_MEMBERS.multimap = CPP_CONTAINER_MEMBERS.map;
CPP_CONTAINER_MEMBERS.list = CPP_CONTAINER_MEMBERS.deque;

export const CPP_STD_ITEMS = [
  { label: 'cout', kind: 'Variable', doc: 'std::cout standard character output stream' },
  { label: 'cin', kind: 'Variable', doc: 'std::cin standard character input stream' },
  { label: 'cerr', kind: 'Variable', doc: 'std::cerr standard error output stream' },
  { label: 'endl', kind: 'Variable', doc: 'Insert newline and flush output stream' },
  { label: 'vector', kind: 'Class', doc: 'std::vector<T> contiguous dynamic array' },
  { label: 'string', kind: 'Class', doc: 'std::string character string class' },
  { label: 'string_view', kind: 'Class', doc: 'std::string_view non-owning string view (C++17)' },
  { label: 'map', kind: 'Class', doc: 'std::map<K, V> ordered key-value map (Red-Black Tree)' },
  { label: 'unordered_map', kind: 'Class', doc: 'std::unordered_map<K, V> hash table map' },
  { label: 'multimap', kind: 'Class', doc: 'std::multimap<K, V> ordered map allowing duplicate keys' },
  { label: 'set', kind: 'Class', doc: 'std::set<T> ordered unique set' },
  { label: 'unordered_set', kind: 'Class', doc: 'std::unordered_set<T> hash set' },
  { label: 'multiset', kind: 'Class', doc: 'std::multiset<T> ordered multiset allowing duplicates' },
  { label: 'queue', kind: 'Class', doc: 'std::queue<T> FIFO queue adapter' },
  { label: 'priority_queue', kind: 'Class', doc: 'std::priority_queue<T> max-heap priority queue' },
  { label: 'stack', kind: 'Class', doc: 'std::stack<T> LIFO stack adapter' },
  { label: 'deque', kind: 'Class', doc: 'std::deque<T> double-ended queue' },
  { label: 'list', kind: 'Class', doc: 'std::list<T> doubly-linked list' },
  { label: 'array', kind: 'Class', doc: 'std::array<T, N> fixed-size array container' },
  { label: 'pair', kind: 'Class', doc: 'std::pair<T1, T2> two-element tuple' },
  { label: 'tuple', kind: 'Class', doc: 'std::tuple<Types...> fixed-size heterogeneous collection' },
  { label: 'bitset', kind: 'Class', doc: 'std::bitset<N> fixed-size sequence of N bits' },
  { label: 'optional', kind: 'Class', doc: 'std::optional<T> optional contained value (C++17)' },
  { label: 'variant', kind: 'Class', doc: 'std::variant<Types...> type-safe union (C++17)' },
  { label: 'unique_ptr', kind: 'Class', doc: 'std::unique_ptr<T> exclusive-ownership smart pointer' },
  { label: 'shared_ptr', kind: 'Class', doc: 'std::shared_ptr<T> reference-counted smart pointer' },
  { label: 'stringstream', kind: 'Class', doc: 'std::stringstream input/output string stream' },
  { label: 'ifstream', kind: 'Class', doc: 'std::ifstream input file stream' },
  { label: 'ofstream', kind: 'Class', doc: 'std::ofstream output file stream' },
  { label: 'function', kind: 'Class', doc: 'std::function polymorphic function wrapper' },
  { label: 'make_pair', kind: 'Function', doc: 'Creates a std::pair deducing the target types.' },
  { label: 'make_tuple', kind: 'Function', doc: 'Creates a std::tuple deducing types.' },
  { label: 'make_unique', kind: 'Function', doc: 'Creates a unique_ptr managing a new object.' },
  { label: 'make_shared', kind: 'Function', doc: 'Creates a shared_ptr managing a new object.' },
  { label: 'sort', kind: 'Function', signature: 'void sort(RandomIt first, RandomIt last[, Compare comp])', doc: 'Sorts elements in range [first, last) in ascending order.' },
  { label: 'stable_sort', kind: 'Function', doc: 'Sorts range while preserving relative order of equivalent elements.' },
  { label: 'reverse', kind: 'Function', doc: 'Reverses the order of elements in range [first, last).' },
  { label: 'lower_bound', kind: 'Function', signature: 'ForwardIt lower_bound(ForwardIt first, ForwardIt last, const T& value)', doc: 'Returns iterator to first element >= value.' },
  { label: 'upper_bound', kind: 'Function', signature: 'ForwardIt upper_bound(ForwardIt first, ForwardIt last, const T& value)', doc: 'Returns iterator to first element > value.' },
  { label: 'binary_search', kind: 'Function', doc: 'Checks if an element equivalent to value appears in sorted range.' },
  { label: 'accumulate', kind: 'Function', signature: 'T accumulate(InputIt first, InputIt last, T init)', doc: 'Computes sum of init and elements in [first, last) (<numeric>).' },
  { label: 'iota', kind: 'Function', doc: 'Fills range with sequentially increasing values (<numeric>).' },
  { label: 'max_element', kind: 'Function', doc: 'Returns iterator to the largest element in range.' },
  { label: 'min_element', kind: 'Function', doc: 'Returns iterator to the smallest element in range.' },
  { label: 'next_permutation', kind: 'Function', doc: 'Transforms range into next lexicographical permutation.' },
  { label: 'find', kind: 'Function', doc: 'Returns iterator to first element equal to value.' },
  { label: 'count', kind: 'Function', doc: 'Returns number of elements satisfying value.' },
  { label: 'fill', kind: 'Function', doc: 'Assigns given value to elements in [first, last).' },
  { label: 'unique', kind: 'Function', doc: 'Removes consecutive duplicate elements from range.' },
  { label: 'min', kind: 'Function', doc: 'Returns the smaller of a and b.' },
  { label: 'max', kind: 'Function', doc: 'Returns the greater of a and b.' },
  { label: 'swap', kind: 'Function', doc: 'Swaps the values of a and b.' },
  { label: 'gcd', kind: 'Function', doc: 'Computes greatest common divisor of a and b (<numeric>, C++17).' },
  { label: 'lcm', kind: 'Function', doc: 'Computes least common multiple of a and b (<numeric>, C++17).' },
  { label: 'getline', kind: 'Function', signature: 'istream& getline(istream& input, string& str)', doc: 'Extracts characters from input into str until newline.' },
  { label: 'to_string', kind: 'Function', signature: 'string to_string(int/long/double value)', doc: 'Converts a numeric value to std::string.' },
  { label: 'stoi', kind: 'Function', doc: 'Converts string to signed int.' },
  { label: 'stoll', kind: 'Function', doc: 'Converts string to signed long long.' },
  { label: 'stod', kind: 'Function', doc: 'Converts string to double.' },
  { label: 'fixed', kind: 'Variable', doc: 'Use fixed floating-point notation (<iomanip>).' },
  { label: 'setprecision', kind: 'Function', doc: 'Sets decimal precision for floating-point output (<iomanip>).' },
  { label: 'setw', kind: 'Function', doc: 'Sets field width (<iomanip>).' },
  { label: 'move', kind: 'Function', doc: 'Obtains an rvalue reference to its argument (<utility>).' },
  { label: 'numeric_limits', kind: 'Class', doc: 'Provides standardized way to query properties of arithmetic types (<limits>).' }
];

export const CPP_KEYWORDS = [
  'alignas', 'alignof', 'auto', 'bool', 'break', 'case', 'catch', 'char',
  'class', 'const', 'constexpr', 'continue', 'decltype', 'default', 'delete',
  'do', 'double', 'else', 'enum', 'explicit', 'export', 'extern', 'false',
  'float', 'for', 'friend', 'goto', 'if', 'inline', 'int', 'long', 'mutable',
  'namespace', 'new', 'noexcept', 'nullptr', 'operator', 'override', 'private',
  'protected', 'public', 'return', 'short', 'signed', 'sizeof', 'static',
  'static_cast', 'struct', 'switch', 'template', 'this', 'throw', 'true',
  'try', 'typedef', 'typename', 'union', 'unsigned', 'using', 'virtual',
  'void', 'volatile', 'while', 'size_t', 'int64_t', 'uint64_t'
];

export const CPP_SNIPPETS = [];

// Header requirements mapping for diagnostics & quick fixes
export const C_REQUIRED_HEADER_MAP = (() => {
  const m = {};
  for (const fn of C_FUNCTIONS) {
    m[fn.label] = fn.header;
  }
  m.FILE = 'stdio.h';
  m.stdin = 'stdio.h';
  m.stdout = 'stdio.h';
  m.stderr = 'stdio.h';
  m.EOF = 'stdio.h';
  m.INT_MAX = 'limits.h';
  m.INT_MIN = 'limits.h';
  m.LLONG_MAX = 'limits.h';
  m.int64_t = 'stdint.h';
  m.uint64_t = 'stdint.h';
  m.int32_t = 'stdint.h';
  m.uint8_t = 'stdint.h';
  m.bool = 'stdbool.h';
  return m;
})();

export const CPP_REQUIRED_HEADER_MAP = {
  cout: 'iostream',
  cin: 'iostream',
  cerr: 'iostream',
  endl: 'iostream',
  vector: 'vector',
  string: 'string',
  getline: 'string',
  to_string: 'string',
  stoi: 'string',
  stoll: 'string',
  stod: 'string',
  string_view: 'string_view',
  map: 'map',
  multimap: 'map',
  unordered_map: 'unordered_map',
  set: 'set',
  multiset: 'set',
  unordered_set: 'unordered_set',
  queue: 'queue',
  priority_queue: 'queue',
  stack: 'stack',
  deque: 'deque',
  list: 'list',
  array: 'array',
  pair: 'utility',
  make_pair: 'utility',
  move: 'utility',
  tuple: 'tuple',
  make_tuple: 'tuple',
  sort: 'algorithm',
  stable_sort: 'algorithm',
  reverse: 'algorithm',
  lower_bound: 'algorithm',
  upper_bound: 'algorithm',
  binary_search: 'algorithm',
  max_element: 'algorithm',
  min_element: 'algorithm',
  next_permutation: 'algorithm',
  accumulate: 'numeric',
  iota: 'numeric',
  gcd: 'numeric',
  lcm: 'numeric',
  unique_ptr: 'memory',
  shared_ptr: 'memory',
  make_unique: 'memory',
  make_shared: 'memory',
  stringstream: 'sstream',
  istringstream: 'sstream',
  ostringstream: 'sstream',
  ifstream: 'fstream',
  ofstream: 'fstream',
  bitset: 'bitset',
  setprecision: 'iomanip',
  setw: 'iomanip',
  fixed: 'iomanip',
  numeric_limits: 'limits',
  optional: 'optional',
  variant: 'variant',
  function: 'functional',
  sqrt: 'cmath',
  pow: 'cmath',
  abs: 'cmath',
  floor: 'cmath',
  ceil: 'cmath',
  printf: 'cstdio',
  scanf: 'cstdio',
  malloc: 'cstdlib',
  free: 'cstdlib',
  strlen: 'cstring',
  memset: 'cstring',
  memcpy: 'cstring'
};

export const C_SIGNATURES = (() => {
  const m = {};
  for (const fn of C_FUNCTIONS) {
    m[fn.label] = { signature: fn.signature, doc: `${fn.doc} (<${fn.header}>)` };
  }
  return m;
})();

export const CPP_SIGNATURES = (() => {
  const m = { ...C_SIGNATURES };
  for (const item of CPP_STD_ITEMS) {
    if (item.signature) {
      m[item.label] = { signature: item.signature, doc: item.doc };
      m[`std::${item.label}`] = { signature: item.signature, doc: item.doc };
    }
  }
  for (const members of Object.values(CPP_CONTAINER_MEMBERS)) {
    for (const mem of members) {
      if (mem.signature && !m[mem.label]) {
        m[mem.label] = { signature: mem.signature, doc: mem.doc };
      }
    }
  }
  return m;
})();

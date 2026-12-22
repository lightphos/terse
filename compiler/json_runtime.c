typedef enum {
    TERSE_JSON_NULL,
    TERSE_JSON_BOOL,
    TERSE_JSON_NUMBER,
    TERSE_JSON_STRING,
    TERSE_JSON_ARRAY,
    TERSE_JSON_OBJECT,
    TERSE_JSON_ERROR
} TerseJsonKind;

typedef struct TerseJson TerseJson;

struct TerseJson {
    TerseJsonKind kind;
    const char* text;
    const char* error;
    int boolean;
    TerseJson** items;
    const char** keys;
    int64_t len;
    int64_t cap;
};

typedef struct {
    char* data;
    size_t len;
    size_t cap;
} TerseJsonBuffer;

typedef struct {
    const unsigned char* source;
    size_t len;
    size_t pos;
    size_t error_pos;
    const char* error;
} TerseJsonParser;

static TerseJson* terse_json_new(TerseJsonKind kind) {
    TerseJson* value = (TerseJson*)arena_calloc(1, sizeof(TerseJson));
    value->kind = kind;
    return value;
}

static int64_t terse_json_handle(TerseJson* value) {
    return (int64_t)(intptr_t)value;
}

static TerseJson* terse_json_value(int64_t handle) {
    return (TerseJson*)(intptr_t)handle;
}

static TerseJson* terse_json_error_value(const char* message) {
    TerseJson* value = terse_json_new(TERSE_JSON_ERROR);
    value->error = arena_strdup(message ? message : "invalid JSON value");
    return value;
}

static int terse_json_buffer_reserve(TerseJsonBuffer* buffer, size_t extra) {
    if (extra > SIZE_MAX - buffer->len - 1) return 0;
    size_t needed = buffer->len + extra + 1;
    if (needed <= buffer->cap) return 1;
    size_t capacity = buffer->cap ? buffer->cap : 64;
    while (capacity < needed) {
        if (capacity > SIZE_MAX / 2) {
            capacity = needed;
            break;
        }
        capacity *= 2;
    }
    buffer->data = (char*)arena_realloc(buffer->data, capacity);
    buffer->cap = capacity;
    return 1;
}

static int terse_json_buffer_append(TerseJsonBuffer* buffer, const char* text, size_t len) {
    if (!terse_json_buffer_reserve(buffer, len)) return 0;
    if (len) memcpy(buffer->data + buffer->len, text, len);
    buffer->len += len;
    buffer->data[buffer->len] = 0;
    return 1;
}

static int terse_json_buffer_char(TerseJsonBuffer* buffer, char ch) {
    return terse_json_buffer_append(buffer, &ch, 1);
}

static const char* terse_json_buffer_text(TerseJsonBuffer* buffer) {
    if (!buffer->data) return "";
    buffer->data[buffer->len] = 0;
    return buffer->data;
}

static void terse_json_parser_fail(TerseJsonParser* parser, const char* message) {
    if (!parser->error) {
        parser->error = message;
        parser->error_pos = parser->pos;
    }
}

static void terse_json_skip_space(TerseJsonParser* parser) {
    while (parser->pos < parser->len) {
        unsigned char ch = parser->source[parser->pos];
        if (ch != ' ' && ch != '\t' && ch != '\r' && ch != '\n') break;
        parser->pos++;
    }
}

static TerseJson* terse_json_append_item(TerseJson* parent, TerseJson* item) {
    if (parent->len >= parent->cap) {
        if (parent->cap > INT64_MAX / 2) return NULL;
        parent->cap = parent->cap ? parent->cap * 2 : 8;
        parent->items = (TerseJson**)arena_realloc(
            parent->items, (size_t)parent->cap * sizeof(TerseJson*)
        );
        if (parent->kind == TERSE_JSON_OBJECT) {
            parent->keys = (const char**)arena_realloc(
                (void*)parent->keys, (size_t)parent->cap * sizeof(const char*)
            );
        }
    }
    parent->items[parent->len++] = item;
    return parent;
}

static int terse_json_append_pair(TerseJson* object, const char* key, TerseJson* value) {
    int64_t old_len = object->len;
    if (!terse_json_append_item(object, value)) return 0;
    object->keys[old_len] = key;
    return 1;
}

static int terse_json_hex(unsigned char ch) {
    if (ch >= '0' && ch <= '9') return ch - '0';
    if (ch >= 'a' && ch <= 'f') return ch - 'a' + 10;
    if (ch >= 'A' && ch <= 'F') return ch - 'A' + 10;
    return -1;
}

static int terse_json_read_u16(TerseJsonParser* parser, uint32_t* codepoint) {
    if (parser->len - parser->pos < 4) {
        terse_json_parser_fail(parser, "incomplete unicode escape");
        return 0;
    }
    uint32_t value = 0;
    for (int i = 0; i < 4; i++) {
        int digit = terse_json_hex(parser->source[parser->pos++]);
        if (digit < 0) {
            terse_json_parser_fail(parser, "invalid unicode escape");
            return 0;
        }
        value = (value << 4) | (uint32_t)digit;
    }
    *codepoint = value;
    return 1;
}

static int terse_json_append_codepoint(TerseJsonBuffer* buffer, uint32_t cp) {
    char bytes[4];
    size_t len;
    if (cp <= 0x7f) {
        bytes[0] = (char)cp;
        len = 1;
    } else if (cp <= 0x7ff) {
        bytes[0] = (char)(0xc0 | (cp >> 6));
        bytes[1] = (char)(0x80 | (cp & 0x3f));
        len = 2;
    } else if (cp <= 0xffff && !(cp >= 0xd800 && cp <= 0xdfff)) {
        bytes[0] = (char)(0xe0 | (cp >> 12));
        bytes[1] = (char)(0x80 | ((cp >> 6) & 0x3f));
        bytes[2] = (char)(0x80 | (cp & 0x3f));
        len = 3;
    } else if (cp <= 0x10ffff) {
        bytes[0] = (char)(0xf0 | (cp >> 18));
        bytes[1] = (char)(0x80 | ((cp >> 12) & 0x3f));
        bytes[2] = (char)(0x80 | ((cp >> 6) & 0x3f));
        bytes[3] = (char)(0x80 | (cp & 0x3f));
        len = 4;
    } else {
        return 0;
    }
    return terse_json_buffer_append(buffer, bytes, len);
}

static size_t terse_json_utf8_width(const unsigned char* text, size_t remaining) {
    unsigned char first = text[0];
    size_t width;
    uint32_t cp;
    uint32_t minimum;
    if (first >= 0xc2 && first <= 0xdf) {
        width = 2;
        cp = first & 0x1f;
        minimum = 0x80;
    } else if (first >= 0xe0 && first <= 0xef) {
        width = 3;
        cp = first & 0x0f;
        minimum = 0x800;
    } else if (first >= 0xf0 && first <= 0xf4) {
        width = 4;
        cp = first & 0x07;
        minimum = 0x10000;
    } else {
        return 0;
    }
    if (remaining < width) return 0;
    for (size_t i = 1; i < width; i++) {
        if ((text[i] & 0xc0) != 0x80) return 0;
        cp = (cp << 6) | (text[i] & 0x3f);
    }
    if (cp < minimum || cp > 0x10ffff || (cp >= 0xd800 && cp <= 0xdfff)) return 0;
    return width;
}

static TerseJson* terse_json_parse_value(TerseJsonParser* parser, int depth);

static TerseJson* terse_json_parse_string(TerseJsonParser* parser) {
    if (parser->pos >= parser->len || parser->source[parser->pos] != '"') {
        terse_json_parser_fail(parser, "expected string");
        return NULL;
    }
    parser->pos++;
    TerseJsonBuffer buffer = {0};
    while (parser->pos < parser->len) {
        unsigned char ch = parser->source[parser->pos++];
        if (ch == '"') {
            TerseJson* value = terse_json_new(TERSE_JSON_STRING);
            value->text = arena_strdup(terse_json_buffer_text(&buffer));
            return value;
        }
        if (ch < 0x20) {
            terse_json_parser_fail(parser, "unescaped control character in string");
            return NULL;
        }
        if (ch != '\\') {
            if (ch >= 0x80) {
                size_t start = parser->pos - 1;
                size_t width = terse_json_utf8_width(
                    parser->source + start, parser->len - start
                );
                if (!width) {
                    parser->pos = start;
                    terse_json_parser_fail(parser, "invalid UTF-8 in string");
                    return NULL;
                }
                if (!terse_json_buffer_append(
                        &buffer, (const char*)parser->source + start, width)) {
                    terse_json_parser_fail(parser, "JSON string is too large");
                    return NULL;
                }
                parser->pos += width - 1;
                continue;
            }
            if (!terse_json_buffer_char(&buffer, (char)ch)) {
                terse_json_parser_fail(parser, "JSON string is too large");
                return NULL;
            }
            continue;
        }
        if (parser->pos >= parser->len) {
            terse_json_parser_fail(parser, "incomplete escape sequence");
            return NULL;
        }
        ch = parser->source[parser->pos++];
        switch (ch) {
            case '"': case '\\': case '/':
                terse_json_buffer_char(&buffer, (char)ch);
                break;
            case 'b': terse_json_buffer_char(&buffer, '\b'); break;
            case 'f': terse_json_buffer_char(&buffer, '\f'); break;
            case 'n': terse_json_buffer_char(&buffer, '\n'); break;
            case 'r': terse_json_buffer_char(&buffer, '\r'); break;
            case 't': terse_json_buffer_char(&buffer, '\t'); break;
            case 'u': {
                uint32_t cp;
                if (!terse_json_read_u16(parser, &cp)) return NULL;
                if (cp >= 0xd800 && cp <= 0xdbff) {
                    if (parser->len - parser->pos < 6
                            || parser->source[parser->pos] != '\\'
                            || parser->source[parser->pos + 1] != 'u') {
                        terse_json_parser_fail(parser, "missing low surrogate");
                        return NULL;
                    }
                    parser->pos += 2;
                    uint32_t low;
                    if (!terse_json_read_u16(parser, &low)) return NULL;
                    if (low < 0xdc00 || low > 0xdfff) {
                        terse_json_parser_fail(parser, "invalid low surrogate");
                        return NULL;
                    }
                    cp = 0x10000 + ((cp - 0xd800) << 10) + (low - 0xdc00);
                } else if (cp >= 0xdc00 && cp <= 0xdfff) {
                    terse_json_parser_fail(parser, "unpaired low surrogate");
                    return NULL;
                }
                if (!terse_json_append_codepoint(&buffer, cp)) {
                    terse_json_parser_fail(parser, "invalid unicode codepoint");
                    return NULL;
                }
                break;
            }
            default:
                terse_json_parser_fail(parser, "invalid escape sequence");
                return NULL;
        }
    }
    terse_json_parser_fail(parser, "unterminated string");
    return NULL;
}

static int terse_json_digit(unsigned char ch) {
    return ch >= '0' && ch <= '9';
}

static TerseJson* terse_json_parse_number(TerseJsonParser* parser) {
    size_t start = parser->pos;
    if (parser->pos < parser->len && parser->source[parser->pos] == '-') parser->pos++;
    if (parser->pos >= parser->len) {
        terse_json_parser_fail(parser, "incomplete number");
        return NULL;
    }
    if (parser->source[parser->pos] == '0') {
        parser->pos++;
        if (parser->pos < parser->len && terse_json_digit(parser->source[parser->pos])) {
            terse_json_parser_fail(parser, "leading zero in number");
            return NULL;
        }
    } else if (parser->source[parser->pos] >= '1' && parser->source[parser->pos] <= '9') {
        do {
            parser->pos++;
        } while (parser->pos < parser->len && terse_json_digit(parser->source[parser->pos]));
    } else {
        terse_json_parser_fail(parser, "invalid number");
        return NULL;
    }
    if (parser->pos < parser->len && parser->source[parser->pos] == '.') {
        parser->pos++;
        if (parser->pos >= parser->len || !terse_json_digit(parser->source[parser->pos])) {
            terse_json_parser_fail(parser, "fraction requires a digit");
            return NULL;
        }
        while (parser->pos < parser->len && terse_json_digit(parser->source[parser->pos])) {
            parser->pos++;
        }
    }
    if (parser->pos < parser->len
            && (parser->source[parser->pos] == 'e' || parser->source[parser->pos] == 'E')) {
        parser->pos++;
        if (parser->pos < parser->len
                && (parser->source[parser->pos] == '+' || parser->source[parser->pos] == '-')) {
            parser->pos++;
        }
        if (parser->pos >= parser->len || !terse_json_digit(parser->source[parser->pos])) {
            terse_json_parser_fail(parser, "exponent requires a digit");
            return NULL;
        }
        while (parser->pos < parser->len && terse_json_digit(parser->source[parser->pos])) {
            parser->pos++;
        }
    }
    TerseJson* value = terse_json_new(TERSE_JSON_NUMBER);
    value->text = arena_alloc(parser->pos - start + 1);
    memcpy((char*)value->text, parser->source + start, parser->pos - start);
    ((char*)value->text)[parser->pos - start] = 0;
    return value;
}

static int terse_json_match(TerseJsonParser* parser, const char* word) {
    size_t len = strlen(word);
    if (parser->len - parser->pos < len
            || memcmp(parser->source + parser->pos, word, len) != 0) {
        return 0;
    }
    parser->pos += len;
    return 1;
}

static TerseJson* terse_json_parse_array(TerseJsonParser* parser, int depth) {
    parser->pos++;
    TerseJson* value = terse_json_new(TERSE_JSON_ARRAY);
    terse_json_skip_space(parser);
    if (parser->pos < parser->len && parser->source[parser->pos] == ']') {
        parser->pos++;
        return value;
    }
    while (!parser->error) {
        TerseJson* item = terse_json_parse_value(parser, depth + 1);
        if (parser->error) return NULL;
        if (!terse_json_append_item(value, item)) {
            terse_json_parser_fail(parser, "JSON array is too large");
            return NULL;
        }
        terse_json_skip_space(parser);
        if (parser->pos >= parser->len) {
            terse_json_parser_fail(parser, "unterminated array");
            return NULL;
        }
        unsigned char ch = parser->source[parser->pos++];
        if (ch == ']') return value;
        if (ch != ',') {
            terse_json_parser_fail(parser, "expected ',' or ']' in array");
            return NULL;
        }
        terse_json_skip_space(parser);
    }
    return NULL;
}

static TerseJson* terse_json_parse_object(TerseJsonParser* parser, int depth) {
    parser->pos++;
    TerseJson* value = terse_json_new(TERSE_JSON_OBJECT);
    terse_json_skip_space(parser);
    if (parser->pos < parser->len && parser->source[parser->pos] == '}') {
        parser->pos++;
        return value;
    }
    while (!parser->error) {
        TerseJson* key = terse_json_parse_string(parser);
        if (parser->error) return NULL;
        terse_json_skip_space(parser);
        if (parser->pos >= parser->len || parser->source[parser->pos++] != ':') {
            terse_json_parser_fail(parser, "expected ':' after object key");
            return NULL;
        }
        terse_json_skip_space(parser);
        TerseJson* item = terse_json_parse_value(parser, depth + 1);
        if (parser->error) return NULL;
        if (!terse_json_append_pair(value, key->text, item)) {
            terse_json_parser_fail(parser, "JSON object is too large");
            return NULL;
        }
        terse_json_skip_space(parser);
        if (parser->pos >= parser->len) {
            terse_json_parser_fail(parser, "unterminated object");
            return NULL;
        }
        unsigned char ch = parser->source[parser->pos++];
        if (ch == '}') return value;
        if (ch != ',') {
            terse_json_parser_fail(parser, "expected ',' or '}' in object");
            return NULL;
        }
        terse_json_skip_space(parser);
    }
    return NULL;
}

static TerseJson* terse_json_parse_value(TerseJsonParser* parser, int depth) {
    if (depth > 512) {
        terse_json_parser_fail(parser, "maximum nesting depth exceeded");
        return NULL;
    }
    terse_json_skip_space(parser);
    if (parser->pos >= parser->len) {
        terse_json_parser_fail(parser, "expected a JSON value");
        return NULL;
    }
    unsigned char ch = parser->source[parser->pos];
    if (ch == '"') return terse_json_parse_string(parser);
    if (ch == '[') return terse_json_parse_array(parser, depth);
    if (ch == '{') return terse_json_parse_object(parser, depth);
    if (ch == '-' || terse_json_digit(ch)) return terse_json_parse_number(parser);
    if (terse_json_match(parser, "null")) return terse_json_new(TERSE_JSON_NULL);
    if (terse_json_match(parser, "true")) {
        TerseJson* value = terse_json_new(TERSE_JSON_BOOL);
        value->boolean = 1;
        return value;
    }
    if (terse_json_match(parser, "false")) return terse_json_new(TERSE_JSON_BOOL);
    terse_json_parser_fail(parser, "unexpected character");
    return NULL;
}

static int64_t terse_json_parse(const char* text) {
    if (!text) return terse_json_handle(terse_json_error_value("JSON input is null"));
    TerseJsonParser parser = {
        (const unsigned char*)text, strlen(text), 0, 0, NULL
    };
    TerseJson* value = terse_json_parse_value(&parser, 0);
    terse_json_skip_space(&parser);
    if (!parser.error && parser.pos != parser.len) {
        terse_json_parser_fail(&parser, "trailing data after JSON value");
    }
    if (parser.error) {
        char message[192];
        snprintf(
            message, sizeof(message), "JSON error at byte %zu: %s",
            parser.error_pos, parser.error
        );
        return terse_json_handle(terse_json_error_value(message));
    }
    return terse_json_handle(value);
}

static int terse_json_buffer_string(TerseJsonBuffer* buffer, const char* text) {
    if (!terse_json_buffer_char(buffer, '"')) return 0;
    const unsigned char* p = (const unsigned char*)(text ? text : "");
    size_t len = strlen((const char*)p);
    static const char hex[] = "0123456789abcdef";
    for (size_t i = 0; i < len;) {
        unsigned char ch = p[i];
        if (ch == '"' || ch == '\\') {
            char escaped[2] = {'\\', (char)ch};
            if (!terse_json_buffer_append(buffer, escaped, sizeof(escaped))) return 0;
            i++;
        } else if (ch == '\b' || ch == '\f' || ch == '\n' || ch == '\r' || ch == '\t') {
            char escaped[2] = {'\\', ch == '\b' ? 'b' : ch == '\f' ? 'f' :
                                    ch == '\n' ? 'n' : ch == '\r' ? 'r' : 't'};
            if (!terse_json_buffer_append(buffer, escaped, sizeof(escaped))) return 0;
            i++;
        } else if (ch < 0x20) {
            char escaped[6] = {'\\', 'u', '0', '0', hex[ch >> 4], hex[ch & 0xf]};
            if (!terse_json_buffer_append(buffer, escaped, sizeof(escaped))) return 0;
            i++;
        } else if (ch < 0x80) {
            if (!terse_json_buffer_char(buffer, (char)ch)) return 0;
            i++;
        } else {
            size_t width = terse_json_utf8_width(p + i, len - i);
            if (!width || !terse_json_buffer_append(buffer, (const char*)p + i, width)) {
                return 0;
            }
            i += width;
        }
    }
    return terse_json_buffer_char(buffer, '"');
}

static int terse_json_write_value(TerseJsonBuffer* buffer, TerseJson* value, int depth) {
    if (!value || value->kind == TERSE_JSON_ERROR || depth > 512) return 0;
    switch (value->kind) {
        case TERSE_JSON_NULL:
            return terse_json_buffer_append(buffer, "null", 4);
        case TERSE_JSON_BOOL:
            return terse_json_buffer_append(
                buffer, value->boolean ? "true" : "false", value->boolean ? 4 : 5
            );
        case TERSE_JSON_NUMBER:
            return terse_json_buffer_append(buffer, value->text, strlen(value->text));
        case TERSE_JSON_STRING:
            return terse_json_buffer_string(buffer, value->text);
        case TERSE_JSON_ARRAY:
            if (!terse_json_buffer_char(buffer, '[')) return 0;
            for (int64_t i = 0; i < value->len; i++) {
                if (i && !terse_json_buffer_char(buffer, ',')) return 0;
                if (!terse_json_write_value(buffer, value->items[i], depth + 1)) return 0;
            }
            return terse_json_buffer_char(buffer, ']');
        case TERSE_JSON_OBJECT:
            if (!terse_json_buffer_char(buffer, '{')) return 0;
            for (int64_t i = 0; i < value->len; i++) {
                if (i && !terse_json_buffer_char(buffer, ',')) return 0;
                if (!terse_json_buffer_string(buffer, value->keys[i])
                        || !terse_json_buffer_char(buffer, ':')
                        || !terse_json_write_value(buffer, value->items[i], depth + 1)) {
                    return 0;
                }
            }
            return terse_json_buffer_char(buffer, '}');
        default:
            return 0;
    }
}

static TerseJson* terse_json_expect(int64_t handle, TerseJsonKind kind, const char* expected) {
    TerseJson* value = terse_json_value(handle);
    if (!value) {
        terse_err("json: invalid value handle");
        return NULL;
    }
    if (value->kind == TERSE_JSON_ERROR) {
        terse_err(value->error);
        return NULL;
    }
    if (value->kind != kind) {
        char message[96];
        snprintf(message, sizeof(message), "json: expected %s", expected);
        terse_err(message);
        return NULL;
    }
    return value;
}

static const char* terse_json_stringify(int64_t handle) {
    TerseJson* value = terse_json_value(handle);
    if (!value) {
        terse_err("json: invalid value handle");
        return "";
    }
    if (value->kind == TERSE_JSON_ERROR) {
        terse_err(value->error);
        return "";
    }
    TerseJsonBuffer buffer = {0};
    if (!terse_json_write_value(&buffer, value, 0)) {
        terse_err("json: value cannot be serialized");
        return "";
    }
    return terse_json_buffer_text(&buffer);
}

static const char* terse_json_kind(int64_t handle) {
    TerseJson* value = terse_json_value(handle);
    if (!value) return "error";
    switch (value->kind) {
        case TERSE_JSON_NULL: return "null";
        case TERSE_JSON_BOOL: return "bool";
        case TERSE_JSON_NUMBER: return "number";
        case TERSE_JSON_STRING: return "string";
        case TERSE_JSON_ARRAY: return "array";
        case TERSE_JSON_OBJECT: return "object";
        default: return "error";
    }
}

static bool terse_json_valid(int64_t handle) {
    TerseJson* value = terse_json_value(handle);
    return value && value->kind != TERSE_JSON_ERROR;
}

static const char* terse_json_error(int64_t handle) {
    TerseJson* value = terse_json_value(handle);
    if (!value) return "json: invalid value handle";
    return value->kind == TERSE_JSON_ERROR ? value->error : "";
}

static int64_t terse_json_len(int64_t handle) {
    TerseJson* value = terse_json_value(handle);
    if (!value) {
        terse_err("json: invalid value handle");
        return 0;
    }
    if (value->kind == TERSE_JSON_ARRAY || value->kind == TERSE_JSON_OBJECT) return value->len;
    if (value->kind == TERSE_JSON_STRING) return (int64_t)strlen(value->text);
    terse_err("json.len expects an array, object, or string");
    return 0;
}

static int64_t terse_json_at(int64_t handle, int64_t index) {
    TerseJson* value = terse_json_value(handle);
    if (!value) return terse_json_handle(terse_json_error_value("json: invalid value handle"));
    if (value->kind != TERSE_JSON_ARRAY) {
        return terse_json_handle(terse_json_error_value("json.at expects an array"));
    }
    if (index < 0 || index >= value->len) {
        return terse_json_handle(terse_json_error_value("json.at index out of bounds"));
    }
    return terse_json_handle(value->items[index]);
}

static int64_t terse_json_get(int64_t handle, const char* key) {
    TerseJson* value = terse_json_value(handle);
    if (!value) return terse_json_handle(terse_json_error_value("json: invalid value handle"));
    if (value->kind != TERSE_JSON_OBJECT) {
        return terse_json_handle(terse_json_error_value("json.get expects an object"));
    }
    const char* wanted = key ? key : "";
    for (int64_t i = value->len; i > 0; i--) {
        if (strcmp(value->keys[i - 1], wanted) == 0) {
            return terse_json_handle(value->items[i - 1]);
        }
    }
    char message[192];
    snprintf(message, sizeof(message), "json.get missing key '%s'", wanted);
    return terse_json_handle(terse_json_error_value(message));
}

static bool terse_json_has(int64_t handle, const char* key) {
    TerseJson* value = terse_json_expect(handle, TERSE_JSON_OBJECT, "object");
    if (!value) return false;
    const char* wanted = key ? key : "";
    for (int64_t i = 0; i < value->len; i++) {
        if (strcmp(value->keys[i], wanted) == 0) return true;
    }
    return false;
}

static List_str terse_json_keys(int64_t handle) {
    TerseJson* value = terse_json_expect(handle, TERSE_JSON_OBJECT, "object");
    if (!value) return list_new_str(0);
    List_str keys = list_new_str(0);
    for (int64_t i = 0; i < value->len; i++) {
        keys = list_push_str(keys, value->keys[i]);
    }
    return keys;
}

static const char* terse_json_as_string(int64_t handle) {
    TerseJson* value = terse_json_expect(handle, TERSE_JSON_STRING, "string");
    return value ? value->text : "";
}

static const char* terse_json_as_number(int64_t handle) {
    TerseJson* value = terse_json_expect(handle, TERSE_JSON_NUMBER, "number");
    return value ? value->text : "";
}

static bool terse_json_as_bool(int64_t handle) {
    TerseJson* value = terse_json_expect(handle, TERSE_JSON_BOOL, "boolean");
    return value && value->boolean;
}

static int64_t terse_json_null(void) {
    return terse_json_handle(terse_json_new(TERSE_JSON_NULL));
}

static int64_t terse_json_from_bool(bool boolean) {
    TerseJson* value = terse_json_new(TERSE_JSON_BOOL);
    value->boolean = boolean;
    return terse_json_handle(value);
}

static int64_t terse_json_from_number(const char* text) {
    if (!text) return terse_json_handle(terse_json_error_value("json.from_number received null"));
    TerseJsonParser parser = {
        (const unsigned char*)text, strlen(text), 0, 0, NULL
    };
    TerseJson* value = terse_json_parse_number(&parser);
    terse_json_skip_space(&parser);
    if (parser.error || !value || parser.pos != parser.len) {
        return terse_json_handle(terse_json_error_value("json.from_number expects a JSON number"));
    }
    return terse_json_handle(value);
}

static int64_t terse_json_from_string(const char* text) {
    TerseJson* value = terse_json_new(TERSE_JSON_STRING);
    value->text = arena_strdup(text ? text : "");
    return terse_json_handle(value);
}

static int64_t terse_json_array(List_i64 items) {
    TerseJson* value = terse_json_new(TERSE_JSON_ARRAY);
    for (int64_t i = 0; i < items.n; i++) {
        TerseJson* item = terse_json_value(items.d[i]);
        if (!item || !terse_json_append_item(value, item)) {
            return terse_json_handle(terse_json_error_value("json.array received an invalid value"));
        }
    }
    return terse_json_handle(value);
}

static int64_t terse_json_object(List_str keys, List_i64 items) {
    if (keys.n != items.n) {
        return terse_json_handle(terse_json_error_value("json.object keys and values differ in length"));
    }
    TerseJson* value = terse_json_new(TERSE_JSON_OBJECT);
    for (int64_t i = 0; i < items.n; i++) {
        TerseJson* item = terse_json_value(items.d[i]);
        if (!item || !terse_json_append_pair(value, keys.d[i], item)) {
            return terse_json_handle(terse_json_error_value("json.object received an invalid value"));
        }
    }
    return terse_json_handle(value);
}
